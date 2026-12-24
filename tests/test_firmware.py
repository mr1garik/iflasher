import hashlib
import plistlib
import threading
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from iflasher import restore
from iflasher.catalog import latest_signed, parse_device_response, signed_builds
from iflasher.download import download, verify
from iflasher.ipsw import IpswError, for_device, inspect_ipsw, scan_library, version_tuple
from iflasher.restore import DeviceState, Mode, parse_irecovery_query, parse_progress_line, preflight
from iflasher.storage import parse_mac_mount


def make_ipsw(path: Path, version="18.1", build="22B83", types=("iPhone14,5",),
              behaviors=("Erase", "Update"), os_stored=True) -> Path:
    os_name = "090-12345-001.dmg"
    manifest = {
        "ProductVersion": version, "ProductBuildVersion": build, "SupportedProductTypes": list(types),
        "BuildIdentities": [{"Info": {"RestoreBehavior": b}, "Manifest": {"OS": {"Info": {"Path": os_name}}}}
                            for b in behaviors],
    }
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("BuildManifest.plist", plistlib.dumps(manifest), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr(os_name, b"\0" * 50_000,
                    compress_type=zipfile.ZIP_STORED if os_stored else zipfile.ZIP_DEFLATED)
    return path


# ---------- ipsw ----------

def test_inspect_ipsw(tmp_path):
    info = inspect_ipsw(make_ipsw(tmp_path / "a.ipsw"))
    assert (info.version, info.build) == ("18.1", "22B83")
    assert info.supports_update and info.supports_erase
    assert info.os_size == 50_000 and not info.os_needs_extraction
    assert inspect_ipsw(make_ipsw(tmp_path / "b.ipsw", os_stored=False)).os_needs_extraction


def test_inspect_broken_file(tmp_path):
    bad = tmp_path / "bad.ipsw"
    bad.write_bytes(b"not a zip")
    with pytest.raises(IpswError, match="повреждён"):
        inspect_ipsw(bad)


def test_scan_library_and_filter(tmp_path):
    make_ipsw(tmp_path / "old.ipsw", version="17.6.1", build="21G93")
    sub = tmp_path / "sub"
    sub.mkdir()
    make_ipsw(sub / "new.ipsw", version="18.1", build="22B83")
    make_ipsw(tmp_path / "other.ipsw", types=("iPhone16,1",))
    (tmp_path / "._new.ipsw").write_bytes(b"x")  # мусор macOS — пропускается
    (tmp_path / "broken.ipsw").write_bytes(b"x")
    items, errors = scan_library(tmp_path)
    assert len(items) == 3 and len(errors) == 1
    mine = for_device(items, "iPhone14,5")
    assert [i.version for i in mine] == ["18.1", "17.6.1"]


def test_scan_missing_folder(tmp_path):
    with pytest.raises(IpswError, match="внешний диск"):
        scan_library(tmp_path / "nope")


def test_version_tuple():
    assert version_tuple("18.1") < version_tuple("18.1.1") < version_tuple("18.10")
    assert version_tuple("17.6") == (17, 6, 0)


# ---------- preflight ----------

@pytest.fixture
def tools(monkeypatch):
    monkeypatch.setattr(restore, "find_tool", lambda name: f"/fake/{name}")


def normal(**kw):
    base = dict(mode="Normal", product_type="iPhone14,5", ios_version="17.6.1", battery_level=80, ecid=1)
    base.update(kw)
    return DeviceState(**base)


def test_preflight_update_ok(tmp_path, tools):
    fw = inspect_ipsw(make_ipsw(tmp_path / "a.ipsw"))
    p = preflight(normal(), fw, Mode.UPDATE, tmp_path, {"22B83"})
    assert p.ok, p.errors


def test_preflight_blocks_downgrade_with_data(tmp_path, tools):
    fw = inspect_ipsw(make_ipsw(tmp_path / "a.ipsw", version="17.5", build="21F79"))
    p = preflight(normal(), fw, Mode.UPDATE, tmp_path, {"21F79"})
    assert any("Откат" in e for e in p.errors)


def test_preflight_blocks_update_without_update_identity(tmp_path, tools):
    # Иначе idevicerestore молча сделал бы полный сброс.
    fw = inspect_ipsw(make_ipsw(tmp_path / "a.ipsw", behaviors=("Erase",)))
    p = preflight(normal(), fw, Mode.UPDATE, tmp_path, {"22B83"})
    assert any("сохранением данных" in e for e in p.errors)
    assert preflight(normal(), fw, Mode.ERASE, tmp_path, {"22B83"}).ok


def test_preflight_other_errors(tmp_path, tools):
    fw = inspect_ipsw(make_ipsw(tmp_path / "a.ipsw"))
    assert not preflight(normal(battery_level=10), fw, Mode.UPDATE, tmp_path, {"22B83"}).ok
    assert not preflight(normal(product_type="iPhone16,1"), fw, Mode.UPDATE, tmp_path, {"22B83"}).ok
    assert any("не подписывает" in e for e in preflight(normal(), fw, Mode.UPDATE, tmp_path, {"X"}).errors)
    unknown = preflight(normal(), fw, Mode.UPDATE, tmp_path, None)
    assert unknown.ok and any("подписи" in w for w in unknown.warnings)


def test_preflight_disk_space(tmp_path, tools, monkeypatch):
    fw = inspect_ipsw(make_ipsw(tmp_path / "a.ipsw", os_stored=False))
    from iflasher.storage import VolumeInfo

    monkeypatch.setattr(restore, "volume_info", lambda _p: VolumeInfo("/", "apfs", 100))
    p = preflight(normal(), fw, Mode.ERASE, tmp_path, {"22B83"})
    assert any("Мало места" in e for e in p.errors)


def test_preflight_without_idevicerestore(tmp_path, monkeypatch):
    monkeypatch.setattr(restore, "find_tool", lambda name: None)
    fw = inspect_ipsw(make_ipsw(tmp_path / "a.ipsw"))
    assert any("idevicerestore" in e for e in preflight(normal(), fw, Mode.UPDATE, tmp_path, {"22B83"}).errors)


# ---------- вывод утилит ----------

def test_progress_parsing():
    ev = parse_progress_line("progress: 2 0.500000")
    assert ev.step_name == "Передача системы" and ev.step_fraction == 0.5
    assert 0.0 < ev.overall < 1.0
    assert parse_progress_line("Uploading filesystem:  45.0") is None
    assert parse_progress_line("progress: 4 1.000000").overall > ev.overall


def test_irecovery_query():
    out = "CPID: 0x8030\nECID: 0x001a2b3c4d5e6f70\nMODE: Recovery\nPRODUCT: iPhone12,1\nMODEL: n104ap\n"
    d = parse_irecovery_query(out)
    assert d.mode == "Recovery" and d.product_type == "iPhone12,1" and d.ecid == 0x001A2B3C4D5E6F70
    assert parse_irecovery_query("MODE: DFU via Debug USB (KIS)").mode == "DFU"
    assert parse_irecovery_query("ERROR: Unable to connect to device") is None


def test_explain_failure():
    assert "кабель" in restore.explain_failure(["ERROR: Unable to discover device mode. Please ..."])
    assert "подписать" in restore.explain_failure(["ERROR: Unable to get SHSH blobs for this device"])


def test_mac_mount_parse():
    out = ("/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)\n"
           "/dev/disk4s1 on /Volumes/My Disk (ntfs, local, nodev, nosuid, read-only, noowners)\n"
           "/dev/disk5s1 on /Volumes/FLASH (msdos, local, nodev, nosuid, noowners)\n")
    assert parse_mac_mount(out) == [("/", "apfs", True), ("/Volumes/My Disk", "ntfs", True),
                                    ("/Volumes/FLASH", "msdos", False)]


# ---------- каталог и скачивание ----------

def test_catalog_parse():
    data = {"identifier": "iPhone14,5", "firmwares": [
        {"version": "17.6.1", "buildid": "21G93", "url": "https://x/a.ipsw", "filesize": 1, "signed": False},
        {"version": "18.1", "buildid": "22B83", "url": "https://x/b.ipsw", "filesize": 2, "signed": True,
         "sha1sum": "abc"},
    ]}
    fws = parse_device_response(data)
    assert fws[0].version == "18.1" and fws[0].file_name == "b.ipsw"
    assert signed_builds(fws) == {"22B83"} and latest_signed(fws).build == "22B83"


class RangeHandler(SimpleHTTPRequestHandler):
    """Мини-сервер с поддержкой Range и обрывом связи на первом запросе."""
    drop_first = True

    def log_message(self, *a):
        pass

    def do_GET(self):
        data = (Path(self.directory) / self.path.lstrip("/")).read_bytes()
        start = 0
        rng = self.headers.get("Range")
        if rng:
            start = int(rng.split("=")[1].split("-")[0])
            self.send_response(206)
        else:
            self.send_response(200)
        body = data[start:]
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if RangeHandler.drop_first and not rng:
            RangeHandler.drop_first = False
            self.wfile.write(body[: len(body) // 3])  # «обрыв» на трети файла
            self.close_connection = True
            return
        self.wfile.write(body)


def test_download_resumes_and_verifies(tmp_path, monkeypatch):
    monkeypatch.setattr("iflasher.download.time.sleep", lambda s: None)
    src = tmp_path / "srv"
    src.mkdir()
    payload = bytes(range(256)) * 20_000  # ~5 МБ
    (src / "fw.ipsw").write_bytes(payload)
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(RangeHandler, directory=str(src)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/fw.ipsw"
        dest = download(url, tmp_path / "lib" / "fw.ipsw", len(payload))
    finally:
        server.shutdown()
    assert dest.read_bytes() == payload
    assert not (tmp_path / "lib" / "fw.ipsw.part").exists()
    assert verify(dest, sha1=hashlib.sha1(payload).hexdigest()) is True
    assert verify(dest, sha1="0" * 40) is False
    assert verify(dest) is None


# ---------- запуск прошивки с поддельным idevicerestore ----------

FAKE_TOOL = """#!/bin/sh
echo "$@" > "$(dirname "$0")/args.txt"
echo "Found device in Normal mode"
echo "progress: 0 1.000000"
echo "progress: 2 0.500000"
echo "Uploading filesystem:  50.0"
if [ -n "$FAIL" ]; then echo "ERROR: Unable to get SHSH blobs for this device"; exit 255; fi
echo "progress: 4 1.000000"
echo "DONE"
"""


@pytest.mark.skipif(restore.sys.platform == "win32", reason="shell-скрипт")
def test_run_flash_with_fake_tool(tmp_path, monkeypatch):
    tool = tmp_path / "idevicerestore"
    tool.write_text(FAKE_TOOL)
    tool.chmod(0o755)
    monkeypatch.setattr(restore, "find_tool", lambda name: str(tool))
    fw = inspect_ipsw(make_ipsw(tmp_path / "fw.ipsw"))
    events, logs = [], []
    restore.run_flash(fw, Mode.UPDATE, normal(ecid=0x1A2B), events.append, logs.append, tmp_path / "cache")
    assert [e.step for e in events] == [0, 2, 4]
    assert events[-1].overall > events[0].overall
    args = (tmp_path / "args.txt").read_text().split()
    assert "-y" in args and "-P" in args and "-e" not in args and "0x1a2b" in args

    restore.run_flash(fw, Mode.ERASE, normal(), events.append, logs.append, tmp_path / "cache")
    assert "-e" in (tmp_path / "args.txt").read_text().split()

    monkeypatch.setenv("FAIL", "1")
    with pytest.raises(restore.FlashError, match="подписать"):
        restore.run_flash(fw, Mode.UPDATE, normal(), events.append, logs.append, tmp_path / "cache")


# ---------- кэш / быстрый режим ----------

def test_choose_cache_dir_prefers_local(tmp_path, monkeypatch):
    from iflasher.storage import VolumeInfo

    fw = inspect_ipsw(make_ipsw(tmp_path / "fw.ipsw", os_stored=False))  # нужна распаковка
    local = tmp_path / "local-temp"
    monkeypatch.setattr(restore, "default_cache_dir", lambda: local / "iflasher-cache")
    monkeypatch.setattr(restore, "volume_info", lambda _p: VolumeInfo("/", "apfs", 10 * 1024**3))
    assert restore.choose_cache_dir(fw) == local / "iflasher-cache"
    monkeypatch.setattr(restore, "volume_info", lambda _p: VolumeInfo("/", "apfs", 100))
    assert restore.choose_cache_dir(fw) == tmp_path / "iflasher-cache"


def test_choose_cache_dir_no_extraction_needed(tmp_path, monkeypatch):
    fw = inspect_ipsw(make_ipsw(tmp_path / "fw.ipsw", os_stored=True))  # распаковка не нужна
    monkeypatch.setattr(restore, "default_cache_dir", lambda: tmp_path / "c")
    assert restore.choose_cache_dir(fw) == tmp_path / "c"


def test_keep_cache_controls_cleanup(tmp_path, monkeypatch):
    tool = tmp_path / "idevicerestore"
    tool.write_text("#!/bin/sh\necho 'progress: 4 1.000000'\n")
    tool.chmod(0o755)
    monkeypatch.setattr(restore, "find_tool", lambda name: str(tool))
    fw = inspect_ipsw(make_ipsw(tmp_path / "fw.ipsw"))
    cache = tmp_path / "cache"
    extracted = cache / fw.path.stem
    dev = DeviceState(mode="Normal", product_type="iPhone14,5", ios_version="18.1", ecid=1)

    extracted.mkdir(parents=True)
    (extracted / "os.dmg").write_bytes(b"x" * 10)
    restore.run_flash(fw, Mode.UPDATE, dev, lambda e: None, lambda l: None, cache, keep_cache=True)
    assert extracted.exists()  # быстрый режим — кэш сохранён

    restore.run_flash(fw, Mode.UPDATE, dev, lambda e: None, lambda l: None, cache, keep_cache=False)
    assert not extracted.exists()  # обычный режим — кэш удалён


def test_is_cached_and_listing(tmp_path):
    fw = inspect_ipsw(make_ipsw(tmp_path / "fw.ipsw", os_stored=False))  # нужна распаковка
    cache = tmp_path / "cache"
    assert not restore.is_cached(fw, cache)
    extracted = cache / fw.path.stem
    extracted.mkdir(parents=True)
    (extracted / "os.dmg").write_bytes(b"x" * 2048)
    assert restore.is_cached(fw, cache)
    names = [n for n, _ in restore.cached_firmwares(cache)]
    assert fw.path.stem in names
    assert restore.is_cached(inspect_ipsw(make_ipsw(tmp_path / "stored.ipsw", os_stored=True)), tmp_path / "empty")


# ---------- прошивка нескольких телефонов ----------

def test_run_multi_flash_parallel(tmp_path, monkeypatch):
    tool = tmp_path / "idevicerestore"
    tool.write_text("#!/bin/sh\necho \"$@\" >> \"$(dirname \"$0\")/calls.txt\"\necho 'progress: 4 1.000000'\n")
    tool.chmod(0o755)
    monkeypatch.setattr(restore, "find_tool", lambda name: str(tool))
    fw = inspect_ipsw(make_ipsw(tmp_path / "fw.ipsw"))  # os_stored → is_cached сразу True
    devs = [DeviceState(mode="Normal", product_type="iPhone14,5", ecid=0x11),
            DeviceState(mode="Normal", product_type="iPhone14,5", ecid=0x22),
            DeviceState(mode="Normal", product_type="iPhone16,1", ecid=0x33)]  # другая модель → skip
    events = []
    restore.run_multi_flash(fw, Mode.UPDATE, devs, lambda e, k, d: events.append((e, k)),
                            cache_dir=tmp_path / "cache", max_parallel=2)
    done = {e for e, k in events if k == "done"}
    skip = {e for e, k in events if k == "skip"}
    assert done == {0x11, 0x22}        # оба подходящих прошиты
    assert skip == {0x33}              # неподходящая модель пропущена
    calls = (tmp_path / "cache" if False else tmp_path).glob("**/calls.txt")
    text = next(calls).read_text()
    assert "0x11" in text and "0x22" in text and "0x33" not in text


def test_run_multi_flash_skips_no_ecid(tmp_path, monkeypatch):
    monkeypatch.setattr(restore, "find_tool", lambda name: "/fake/idevicerestore")
    fw = inspect_ipsw(make_ipsw(tmp_path / "fw.ipsw"))
    devs = [DeviceState(mode="Recovery", product_type="iPhone14,5", ecid=None)]
    events = []
    restore.run_multi_flash(fw, Mode.UPDATE, devs, lambda e, k, d: events.append(k),
                            cache_dir=tmp_path / "cache")
    assert events == ["skip"]


def test_progress_never_false_100():
    """Парсер прогресса никогда не выдаёт ровно 100% — честные 100% ставит
    только успешное завершение процесса."""
    for step in range(0, 8):
        for frac in (0.0, 0.5, 1.0, 1.5):
            ov = restore.overall_progress(step, frac)
            assert 0.0 <= ov <= 0.99


def test_upload_img_no_midflash_jump():
    """UPLOAD_IMG (код 7) идёт ВНУТРИ передачи данных: на половине он не должен
    выбрасывать полосу к ~100% (прежний баг numeric-order давал ~0.96)."""
    assert restore.overall_progress(7, 0.5) < 0.8
    # и он идёт раньше проверки/записи системы по времени
    assert restore.overall_progress(7, 1.0) <= restore.overall_progress(3, 0.0)


def test_progress_phase_order_and_within_phase():
    # внутри одного шага доля растёт
    assert restore.overall_progress(2, 0.1) < restore.overall_progress(2, 0.9)
    # конец передачи ОС (2) не позже начала проверки (3) по шкале
    assert restore.overall_progress(2, 1.0) <= restore.overall_progress(3, 0.0)


def test_progress_monotonic_with_ui_guard():
    """Сымитировать реальный поток событий в порядке по времени и проверить,
    что с UI-защитой (только-вверх) полоса не откатывается назад."""
    seq = [(0, 0.0), (0, 0.8), (1, 0.0), (1, 1.0), (2, 0.0), (2, 1.0),
           (7, 0.0), (7, 1.0), (3, 0.0), (3, 1.0), (4, 0.0), (4, 1.0),
           (5, 1.0), (6, 1.0)]
    shown = 0.0
    for step, frac in seq:
        ov = max(shown, restore.overall_progress(step, frac))
        assert ov >= shown           # никогда не назад
        assert ov <= 0.99
        shown = ov


def test_parse_progress_line_caps():
    ev = parse_progress_line("progress: 7 0.5")
    assert ev is not None and ev.step == 7
    assert ev.overall < 0.9

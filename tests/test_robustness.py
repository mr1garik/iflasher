"""Проверки устойчивости к плохим/краевым данным — чтобы программа не падала."""
import zipfile

from iflasher import catalog, download, storage
from iflasher.battery import parse_battery
from iflasher.ipsw import scan_library, version_tuple


def test_storage_human_size():
    assert storage.human_size(0) == "0 Б"
    assert storage.human_size(1536).endswith("КБ")
    assert "ГБ" in storage.human_size(5 * 1024**3)


def test_volume_info_missing_path_ok(tmp_path):
    # Несуществующий путь не должен падать — берём родителя.
    v = storage.volume_info(tmp_path / "нет" / "такой")
    assert v.free_bytes >= 0


def test_library_warnings_missing_folder():
    # Не кидает исключение даже на несуществующей папке.
    assert isinstance(storage.library_warnings("/нет/такой/папки"), list)


def test_catalog_empty_and_malformed():
    assert catalog.parse_device_response({}) == []
    assert catalog.parse_device_response({"firmwares": []}) == []
    fws = catalog.parse_device_response({"firmwares": [{"version": "18.1"}]})
    assert fws[0].build == "" and fws[0].signed is False
    assert catalog.latest_signed(fws) is None


def test_version_tuple_weird():
    assert version_tuple("") == (0, 0, 0)
    assert version_tuple("26") == (26, 0, 0)
    assert version_tuple("18.6.2") > version_tuple("18.6.1")


def test_verify_no_hashes_returns_none(tmp_path):
    f = tmp_path / "x.bin"
    f.write_bytes(b"data")
    assert download.verify(f) is None


def test_scan_ignores_directory_named_ipsw(tmp_path):
    (tmp_path / "folder.ipsw").mkdir()
    good = tmp_path / "ok.ipsw"
    with zipfile.ZipFile(good, "w") as zf:
        import plistlib
        zf.writestr("BuildManifest.plist", plistlib.dumps(
            {"ProductVersion": "18.1", "ProductBuildVersion": "22B83",
             "SupportedProductTypes": ["iPhone14,5"],
             "BuildIdentities": [{"Info": {"RestoreBehavior": "Erase"}}]}))
    items, errors = scan_library(tmp_path)
    assert len(items) == 1


def test_parse_battery_empty_dict_no_crash():
    r = parse_battery({}, {})
    assert r.findings
    assert r.health_percent is None

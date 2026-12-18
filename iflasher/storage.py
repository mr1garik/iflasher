"""Проверки дисков: файловая система, свободное место, «будильник» для засыпающих HDD."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from iflasher.i18n import get_lang, tr

FAT32_MAX_FILE = 4 * 1024**3 - 1


@dataclass
class VolumeInfo:
    mount_point: str
    fs_type: Optional[str]  # нормализовано: fat32, exfat, ntfs, apfs, hfs, ext4, ...
    free_bytes: int
    read_only: bool = False


_FS_ALIASES = {"msdos": "fat32", "vfat": "fat32", "fat": "fat32", "fat32": "fat32",
               "exfat": "exfat", "ntfs": "ntfs", "ntfs3": "ntfs", "fuseblk": "ntfs",
               "apfs": "apfs", "hfs": "hfs"}


def _normalize(fs: Optional[str]) -> Optional[str]:
    if not fs:
        return None
    fs = fs.lower()
    return _FS_ALIASES.get(fs, fs)


def _windows_volume(path: Path) -> tuple[str, Optional[str]]:
    import ctypes

    root = ctypes.create_unicode_buffer(260)
    ctypes.windll.kernel32.GetVolumePathNameW(str(path), root, 260)
    fs_name = ctypes.create_unicode_buffer(64)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(root.value, None, 0, None, None, None, fs_name, 64)
    return root.value, (fs_name.value if ok else None)


def parse_mac_mount(output: str) -> list[tuple[str, str, bool]]:
    """Строки `mount` на macOS: '/dev/disk4s1 on /Volumes/X (msdos, local, read-only)'."""
    result = []
    for line in output.splitlines():
        if " on " not in line or "(" not in line:
            continue
        mp = line.split(" on ", 1)[1].rsplit(" (", 1)[0]
        opts = [o.strip() for o in line.rsplit("(", 1)[1].rstrip(")").split(",")]
        result.append((mp, opts[0], "read-only" in opts))
    return result


def _unix_mounts() -> list[tuple[str, str, bool]]:
    if sys.platform == "darwin":
        out = subprocess.run(["/sbin/mount"], capture_output=True, text=True).stdout
        return parse_mac_mount(out)
    mounts = []
    try:
        with open("/proc/mounts") as f:
            for line in f:
                dev, mp, fs, opts, *_ = line.split()
                mounts.append((mp.replace("\\040", " "), fs, "ro" in opts.split(",")))
    except OSError:
        pass
    return mounts


def volume_info(path: str | Path) -> VolumeInfo:
    path = Path(path).resolve()
    # Ищем ближайшую существующую папку вверх по дереву: путь или его родители
    # могут отсутствовать (например, отключённый внешний диск).
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        free = shutil.disk_usage(probe).free
    except OSError:
        return VolumeInfo(str(probe), None, 0, read_only=True)
    if sys.platform == "win32":
        root, fs = _windows_volume(probe)
        return VolumeInfo(root, _normalize(fs), free)
    best = ("/", None, False)
    for mp, fs, ro in _unix_mounts():
        if str(probe) == mp or str(probe).startswith(mp.rstrip("/") + "/"):
            if len(mp) >= len(best[0]):
                best = (mp, fs, ro)
    return VolumeInfo(best[0], _normalize(best[1]), free, best[2])


def library_warnings(folder: str | Path, need_write: bool = True) -> list[str]:
    """Предупреждения для папки с прошивками."""
    v = volume_info(folder)
    warns = []
    if v.fs_type == "fat32":
        warns.append(tr("Диск в формате FAT32: файлы больше 4 ГБ (почти все прошивки) на нём не помещаются. "
                        "Отформатируйте его в exFAT — он работает и на Windows, и на Mac.",
                        "The drive is FAT32: files over 4 GB (almost all firmware) do not fit on it. "
                        "Format it as exFAT — it works on both Windows and Mac."))
    if need_write and (v.read_only or (sys.platform == "darwin" and v.fs_type == "ntfs")):
        warns.append(tr("Диск доступен только для чтения (NTFS на Mac). Прошивать с него можно, "
                        "а скачивать прошивки нельзя. Для обеих систем лучше exFAT.",
                        "The drive is read-only (NTFS on Mac). You can flash from it, "
                        "but you cannot download firmware to it. exFAT is better for both systems."))
    return warns


def human_size(n: float) -> str:
    units = ("B", "KB", "MB", "GB", "TB") if get_lang() == "en" else ("Б", "КБ", "МБ", "ГБ", "ТБ")
    small = units[:2]
    for unit in units:
        if n < 1024 or unit == units[-1]:
            return f"{n:.1f} {unit}" if unit not in small else f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} {units[-1]}"


class DiskKeepAlive:
    """Раз в N секунд читает кусок файла, чтобы внешний HDD не засыпал посреди прошивки."""

    def __init__(self, file_path: str | Path, interval: float = 30.0) -> None:
        self.file_path = Path(file_path)
        self.interval = interval
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.lost = False  # диск пропал (отключили кабель)

    def _loop(self) -> None:
        offset = 0
        while not self._stop.wait(self.interval):
            try:
                size = self.file_path.stat().st_size
                with open(self.file_path, "rb") as f:
                    f.seek(offset % max(size, 1))
                    f.read(4096)
                offset += 64 * 1024 * 1024  # каждый раз другое место, мимо кеша ОС
            except OSError:
                self.lost = True

    def __enter__(self) -> "DiskKeepAlive":
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()


class KeepAwake:
    """Запрещает компьютеру засыпать: Windows — SetThreadExecutionState, macOS — caffeinate."""

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None

    def __enter__(self) -> "KeepAwake":
        if sys.platform == "win32":
            import ctypes

            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        elif sys.platform == "darwin":
            # -i: не засыпать в простое, -m: не останавливать диски, -s: не спать от сети,
            # -w: само завершится вместе с нашей программой.
            self._proc = subprocess.Popen(["caffeinate", "-ims", "-w", str(os.getpid())])
        return self

    def __exit__(self, *exc) -> None:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        elif self._proc:
            self._proc.terminate()

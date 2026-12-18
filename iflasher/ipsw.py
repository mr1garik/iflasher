"""Анализ файлов .ipsw и библиотеки прошивок (папка, в том числе на внешнем диске).

Читается только BuildManifest.plist (несколько сотен КБ) и оглавление zip-архива,
поэтому сканирование быстрое даже на медленном HDD и не требует много памяти.
"""
from __future__ import annotations

import plistlib
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from iflasher.i18n import tr


class IpswError(Exception):
    pass


@dataclass
class IpswInfo:
    path: Path
    size: int
    version: str
    build: str
    product_types: list[str]
    # Есть ли сценарии с сохранением данных (Update) и со сбросом (Erase).
    supports_update: bool
    supports_erase: bool
    # Системный образ (OS) внутри архива. Если он сжат, idevicerestore распакует его
    # во временную папку, и на диске понадобится os_size свободного места.
    os_path: Optional[str] = None
    os_size: int = 0
    os_needs_extraction: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def version_tuple(self) -> tuple[int, ...]:
        return version_tuple(self.version)

    def fits(self, product_type: str) -> bool:
        return product_type in self.product_types


def version_tuple(version: str) -> tuple[int, ...]:
    parts = []
    for p in version.split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def inspect_ipsw(path: str | Path) -> IpswInfo:
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as zf:
            try:
                manifest = plistlib.loads(zf.read("BuildManifest.plist"))
            except KeyError:
                raise IpswError(tr(f"{path.name}: внутри нет BuildManifest.plist — это не прошивка iOS",
                                   f"{path.name}: no BuildManifest.plist inside — this is not iOS firmware"))
            entries = {i.filename: i for i in zf.infolist()}
    except zipfile.BadZipFile:
        raise IpswError(tr(f"{path.name}: файл повреждён или не докачан (не zip-архив)",
                           f"{path.name}: file is corrupted or not fully downloaded (not a zip archive)"))
    except OSError as e:
        raise IpswError(tr(f"{path.name}: не удалось прочитать файл ({e})",
                           f"{path.name}: could not read the file ({e})"))

    identities = manifest.get("BuildIdentities") or []
    behaviors = {(bi.get("Info") or {}).get("RestoreBehavior") for bi in identities}

    info = IpswInfo(
        path=path,
        size=path.stat().st_size,
        version=str(manifest.get("ProductVersion", "?")),
        build=str(manifest.get("ProductBuildVersion", "?")),
        product_types=list(manifest.get("SupportedProductTypes") or []),
        supports_update="Update" in behaviors,
        supports_erase="Erase" in behaviors,
    )

    # Ищем системный образ и проверяем, хранится ли он без сжатия.
    for bi in identities:
        os_path = (((bi.get("Manifest") or {}).get("OS") or {}).get("Info") or {}).get("Path")
        if os_path and os_path in entries:
            entry = entries[os_path]
            info.os_path = os_path
            info.os_size = entry.file_size
            info.os_needs_extraction = entry.compress_type != zipfile.ZIP_STORED
            break

    if not info.product_types:
        info.warnings.append(tr("В манифесте не указаны модели устройств",
                                "The manifest lists no device models"))
    if info.os_path is None:
        info.warnings.append(tr("Системный образ не найден в архиве — файл может быть неполным",
                                "OS image not found in the archive — the file may be incomplete"))
    return info


def scan_library(folder: str | Path, recursive: bool = True) -> tuple[list[IpswInfo], list[str]]:
    """Возвращает (найденные прошивки, ошибки по отдельным файлам)."""
    folder = Path(folder)
    if not folder.is_dir():
        raise IpswError(tr(f"Папка не найдена: {folder} (внешний диск отключён?)",
                           f"Folder not found: {folder} (external drive disconnected?)"))
    pattern = "**/*.ipsw" if recursive else "*.ipsw"
    found: list[IpswInfo] = []
    errors: list[str] = []
    for p in sorted(folder.glob(pattern)):
        if p.name.startswith("._"):  # служебные файлы macOS на дисках FAT/exFAT
            continue
        try:
            found.append(inspect_ipsw(p))
        except IpswError as e:
            errors.append(str(e))
    return found, errors


def for_device(items: Iterable[IpswInfo], product_type: str) -> list[IpswInfo]:
    """Прошивки для модели, новые сверху."""
    return sorted((i for i in items if i.fits(product_type)), key=lambda i: i.version_tuple, reverse=True)

"""Проверка обновлений приложения через GitHub Releases.

Никаких данных о пользователе не отправляется: только анонимный GET к
публичному GitHub API с обобщённым User-Agent."""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from dataclasses import dataclass
from typing import Optional

from iflasher import __version__
from iflasher.i18n import tr

REPO = "mr1garik/iflasher"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
ISSUES_NEW = f"https://github.com/{REPO}/issues/new"


@dataclass
class UpdateInfo:
    version: str                   # "0.11.12" (без префикса v)
    page_url: str                  # страница релиза на GitHub
    asset_url: Optional[str]       # установщик под текущую ОС, если найден
    asset_size: int = 0            # размер файла в байтах (для проверки докачки)
    asset_digest: Optional[str] = None  # "sha256:…" из GitHub, если есть


def _parse(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums) if nums else (0,)


def is_newer(latest: str, current: str) -> bool:
    return _parse(latest) > _parse(current)


def _platform_asset(assets: list[dict]) -> Optional[dict]:
    for a in assets:
        name = (a.get("name") or "").lower()
        if sys.platform == "win32" and name.endswith(".exe"):
            return a
        if sys.platform == "darwin" and name.endswith(".dmg"):
            return a
    return None


def check_for_update(timeout: float = 8.0) -> Optional[UpdateInfo]:
    """Вернуть UpdateInfo, если на GitHub есть версия новее текущей, иначе None.

    При сетевой ошибке бросает исключение — для ручной проверки его показываем,
    для фоновой при запуске тихо игнорируем."""
    req = urllib.request.Request(RELEASES_API, headers={
        "User-Agent": "iFlasher-update-check",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    tag = (data.get("tag_name") or "").lstrip("vV")
    if not tag or not is_newer(tag, __version__):
        return None
    asset = _platform_asset(data.get("assets") or [])
    return UpdateInfo(version=tag,
                      page_url=data.get("html_url") or RELEASES_PAGE,
                      asset_url=(asset or {}).get("browser_download_url"),
                      asset_size=int((asset or {}).get("size") or 0),
                      asset_digest=(asset or {}).get("digest"))


# ---------- Самообновление: скачать установщик и заменить программу на месте ----------
# Безопасность: ставим только файл с этого же релиза (проверяем размер, сигнатуру и, если
# GitHub отдал, sha256). Старую версию на Mac сохраняем во временную папку и откатываем,
# если замена не удалась. Ничего не трогаем, если программа запущена из исходников.
import os
import subprocess
import tempfile
from pathlib import Path

from iflasher.download import download, file_hash

MIN_UPDATE_BYTES = 5 * 1024 * 1024  # меньше — это ошибка/обрыв, а не программа


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _current_app_macos() -> Optional[Path]:
    """Запущенный бандл …/iFlasher.app, если программа упакована."""
    for anc in Path(sys.executable).resolve().parents:
        if anc.suffix == ".app":
            return anc
    return None


def installed_windows(exe: Optional[Path] = None) -> bool:
    """Установлена инсталлятором (рядом лежит деинсталлятор), а не портативная распаковка."""
    exe = exe or Path(sys.executable)
    return (exe.resolve().parent / "unins000.exe").exists()


def can_self_update() -> bool:
    """Упакованное приложение: .app на macOS или установленная версия на Windows."""
    if not _frozen():
        return False
    if sys.platform == "darwin":
        return _current_app_macos() is not None
    if sys.platform == "win32":
        return installed_windows()
    return False


class UpdateError(Exception):
    """Понятная пользователю ошибка обновления."""


def _verify(path: Path, size: int, digest: Optional[str]) -> None:
    actual = path.stat().st_size
    if size and actual != size:
        raise UpdateError(tr(f"Загрузка оборвалась ({actual} из {size} байт). Повторите позже.",
                             f"Download was cut off ({actual} of {size} bytes). Try again later."))
    if actual < MIN_UPDATE_BYTES:
        raise UpdateError(tr("Скачанный файл слишком мал и не похож на программу.",
                             "The downloaded file is too small to be the program."))
    if digest and digest.lower().startswith("sha256:"):
        got = file_hash(path, "sha256")
        if got.lower() != digest.split(":", 1)[1].strip().lower():
            raise UpdateError(tr("Скачанный файл повреждён (контрольная сумма не совпала).",
                                 "The downloaded file is corrupted (checksum mismatch)."))
    if sys.platform == "win32":
        with open(path, "rb") as f:
            if f.read(2) != b"MZ":
                raise UpdateError(tr("Скачанный файл не является программой Windows.",
                                     "The downloaded file is not a Windows program."))


# Пути передаются аргументами, а не внутрь текста скрипта: пробелы, кавычки и кириллица
# в имени папки не сломают замену.
_MAC_HELPER = r"""#!/bin/bash
# args: pid dmg app backup
PID="$1"; DMG="$2"; APP="$3"; BAK="$4"
while kill -0 "$PID" 2>/dev/null; do sleep 0.3; done
MNT="$(mktemp -d)"
if hdiutil attach "$DMG" -nobrowse -readonly -mountpoint "$MNT" >/dev/null 2>&1; then
  NEW="$(ls -d "$MNT"/*.app 2>/dev/null | head -1)"
  if [ -n "$NEW" ] && ditto "$NEW" "$APP.new"; then
    rm -rf "$BAK"
    if mv "$APP" "$BAK" 2>/dev/null || { ditto "$APP" "$BAK" && rm -rf "$APP"; }; then
      if mv "$APP.new" "$APP"; then
        xattr -dr com.apple.quarantine "$APP" 2>/dev/null
      else
        rm -rf "$APP"; mv "$BAK" "$APP" 2>/dev/null || ditto "$BAK" "$APP"
      fi
    else
      rm -rf "$APP.new"
    fi
  fi
  hdiutil detach "$MNT" >/dev/null 2>&1 || true
fi
rmdir "$MNT" 2>/dev/null || true
open "$APP"
"""

# Тихая установка: инсталлятор закрывает запущенную программу, заменяет файлы, сохраняет
# папку установки и ярлыки и снова запускает приложение ([Run] с Check: WizardSilent).
_SETUP_ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG"]


def _install_windows(setup: Path) -> None:
    # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB — установщик
    # продолжает работать после того, как программа через миг завершится (и файлы освободятся).
    flags = 0x08000000 | 0x00000200 | 0x01000000
    try:
        subprocess.Popen([str(setup), *_SETUP_ARGS], creationflags=flags, close_fds=True)
    except OSError:
        subprocess.Popen([str(setup), *_SETUP_ARGS], creationflags=0x08000000 | 0x00000200, close_fds=True)


def _install_macos(dmg: Path) -> None:
    app = _current_app_macos()
    if app is None:
        raise UpdateError(tr("Не удалось найти установленную программу для замены.",
                             "Could not find the installed app to replace."))
    backup = dmg.parent / "previous" / app.name
    backup.parent.mkdir(parents=True, exist_ok=True)
    helper = dmg.parent / "update.sh"
    helper.write_text(_MAC_HELPER, encoding="utf-8")
    helper.chmod(0o755)
    subprocess.Popen(["/bin/bash", str(helper), str(os.getpid()), str(dmg), str(app), str(backup)],
                     start_new_session=True)


def install_update(info: UpdateInfo, progress=None, cancel=None) -> None:
    """Скачать установщик релиза, проверить и запустить замену. После вызова программу
    нужно закрыть (helper/инсталлятор ждёт выхода и ставит новую версию).

    progress(done, total) — для шкалы загрузки; cancel() -> bool — прерывание.
    Бросает UpdateError с понятным текстом при проблеме."""
    if not info.asset_url:
        raise UpdateError(tr("Для вашей системы нет готового установщика в релизе.",
                             "The release has no installer for your system."))
    if not can_self_update():
        raise UpdateError(tr("Автоматическое обновление доступно только для установленной программы.",
                             "Automatic update is available only for the installed app."))
    tmp = Path(tempfile.mkdtemp(prefix="iflasher-update-"))
    name = "iFlasher-Setup-Windows.exe" if sys.platform == "win32" else "iFlasher.dmg"
    dest = download(info.asset_url, tmp / name, info.asset_size, progress, cancel)
    _verify(dest, info.asset_size, info.asset_digest)
    if sys.platform == "win32":
        _install_windows(dest)
    elif sys.platform == "darwin":
        _install_macos(dest)
    else:
        raise UpdateError(tr("Эта система не поддерживает автообновление.",
                             "This platform does not support auto-update."))

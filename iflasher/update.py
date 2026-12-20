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

REPO = "mr1garik/iflasher"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"


@dataclass
class UpdateInfo:
    version: str                   # "0.11.12" (без префикса v)
    page_url: str                  # страница релиза на GitHub
    asset_url: Optional[str]       # установщик под текущую ОС, если найден


def _parse(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums) if nums else (0,)


def is_newer(latest: str, current: str) -> bool:
    return _parse(latest) > _parse(current)


def _platform_asset(assets: list[dict]) -> Optional[str]:
    for a in assets:
        name = (a.get("name") or "").lower()
        url = a.get("browser_download_url")
        if sys.platform == "win32" and name.endswith(".exe"):
            return url
        if sys.platform == "darwin" and name.endswith(".dmg"):
            return url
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
    return UpdateInfo(version=tag,
                      page_url=data.get("html_url") or RELEASES_PAGE,
                      asset_url=_platform_asset(data.get("assets") or []))

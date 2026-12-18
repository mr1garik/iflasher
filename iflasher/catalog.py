"""Каталог прошивок и статус подписи Apple (публичный API ipsw.me)."""
from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional

from iflasher.i18n import tr
from iflasher.ipsw import version_tuple

API = "https://api.ipsw.me/v4/device/{identifier}?type=ipsw"
USER_AGENT = "iFlasher/0.2"


class CatalogError(Exception):
    pass


@dataclass
class RemoteFirmware:
    identifier: str
    version: str
    build: str
    url: str
    size: int
    signed: bool
    sha1: Optional[str] = None
    sha256: Optional[str] = None

    @property
    def file_name(self) -> str:
        return self.url.rsplit("/", 1)[-1]


def parse_device_response(data: dict[str, Any]) -> list[RemoteFirmware]:
    result = []
    for fw in data.get("firmwares") or []:
        result.append(RemoteFirmware(
            identifier=fw.get("identifier") or data.get("identifier", ""),
            version=str(fw.get("version", "")),
            build=str(fw.get("buildid", "")),
            url=fw.get("url", ""),
            size=int(fw.get("filesize") or 0),
            signed=bool(fw.get("signed")),
            sha1=fw.get("sha1sum") or None,
            sha256=fw.get("sha256sum") or None,
        ))
    return sorted(result, key=lambda f: version_tuple(f.version), reverse=True)


def fetch_firmwares(product_type: str, timeout: float = 20) -> list[RemoteFirmware]:
    req = urllib.request.Request(API.format(identifier=product_type), headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except Exception as e:
        raise CatalogError(tr(f"Не удалось получить список прошивок (нет интернета?): {e}",
                              f"Could not fetch the firmware list (no internet?): {e}")) from e
    return parse_device_response(data)


def signed_builds(firmwares: list[RemoteFirmware]) -> set[str]:
    return {f.build for f in firmwares if f.signed}


def latest_signed(firmwares: list[RemoteFirmware]) -> Optional[RemoteFirmware]:
    return next((f for f in firmwares if f.signed), None)

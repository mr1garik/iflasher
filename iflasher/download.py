"""Скачивание прошивок: докачка после обрыва, проверка контрольной суммы по частям."""
from __future__ import annotations

import hashlib
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from iflasher.catalog import USER_AGENT
from iflasher.i18n import tr

CHUNK = 1024 * 1024  # 1 МБ — мало памяти, нормально и для HDD
ProgressCb = Callable[[int, int], None]  # (скачано, всего)


class DownloadError(Exception):
    pass


class Cancelled(Exception):
    pass


def file_hash(path: Path, algo: str, progress: Optional[ProgressCb] = None,
              cancel: Optional[Callable[[], bool]] = None) -> str:
    h = hashlib.new(algo)
    total = path.stat().st_size
    done = 0
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            if cancel and cancel():
                raise Cancelled()
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return h.hexdigest()


def verify(path: Path, sha1: Optional[str] = None, sha256: Optional[str] = None,
           progress: Optional[ProgressCb] = None, cancel: Optional[Callable[[], bool]] = None) -> Optional[bool]:
    """True/False — совпала ли сумма, None — проверять не с чем."""
    if sha256:
        return file_hash(path, "sha256", progress, cancel) == sha256.lower()
    if sha1:
        return file_hash(path, "sha1", progress, cancel) == sha1.lower()
    return None


def download(url: str, dest: Path, expected_size: int = 0, progress: Optional[ProgressCb] = None,
             cancel: Optional[Callable[[], bool]] = None, retries: int = 20) -> Path:
    """Качает в dest.part, при обрыве продолжает с того же места. Возвращает dest."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    attempt = 0
    while True:
        have = part.stat().st_size if part.exists() else 0
        if expected_size and have == expected_size:
            break
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                if have and resp.status != 206:  # сервер не умеет докачку — начинаем заново
                    have = 0
                total = expected_size or (have + int(resp.headers.get("Content-Length", 0)))
                with open(part, "ab" if have else "wb") as f:
                    while chunk := resp.read(CHUNK):
                        if cancel and cancel():
                            raise Cancelled()
                        f.write(chunk)
                        have += len(chunk)
                        if progress:
                            progress(have, total)
            if not expected_size or have >= expected_size:
                break
        except Cancelled:
            raise
        except urllib.error.HTTPError as e:
            if e.code == 416:  # уже всё скачано
                break
            if e.code in (403, 404):
                raise DownloadError(tr(f"Сервер Apple не отдаёт файл (HTTP {e.code})",
                                       f"Apple's server is not serving the file (HTTP {e.code})")) from e
            attempt += 1
        except (OSError, TimeoutError):
            attempt += 1
        if attempt > retries:
            raise DownloadError(tr("Связь постоянно обрывается. Скачанная часть сохранена — "
                                   "нажмите «Скачать» ещё раз, загрузка продолжится.",
                                   "The connection keeps dropping. The downloaded part is saved — "
                                   "press \u00abDownload\u00bb again to resume."))
        time.sleep(min(5 * attempt, 60))

    part.replace(dest)
    return dest

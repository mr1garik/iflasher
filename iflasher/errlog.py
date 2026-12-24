"""Журнал ошибок iFlasher.

Пишет необработанные сбои программы и ошибки во время прошивки/загрузки в
файл ``~/.iflasher.log`` вместе с полной трассировкой — чтобы потом можно было
понять, с чем связана проблема (и приложить к обращению в поддержку).
"""
from __future__ import annotations

import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Optional

LOG = Path.home() / ".iflasher.log"
_MAX = 256 * 1024  # держим файл небольшим (~256 КБ)


def _trim() -> None:
    try:
        if LOG.exists() and LOG.stat().st_size > _MAX:
            txt = LOG.read_text(encoding="utf-8", errors="replace")
            LOG.write_text("…(начало журнала обрезано)…\n" + txt[-_MAX // 2:],
                           encoding="utf-8")
    except OSError:
        pass


def record(context: str, exc: Optional[BaseException] = None, detail: str = "") -> None:
    """Добавить запись: время, контекст, при наличии — текст и трассировку."""
    try:
        parts = [f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} · {context} ====="]
        if detail:
            parts.append(detail)
        if exc is not None:
            parts.append("".join(
                traceback.format_exception(type(exc), exc, exc.__traceback__)).rstrip())
        _trim()
        with LOG.open("a", encoding="utf-8") as f:
            f.write("\n".join(parts) + "\n")
    except OSError:
        pass


def tail(max_chars: int = 8000) -> str:
    """Хвост журнала ошибок (для отчёта поддержки)."""
    try:
        if not LOG.exists():
            return ""
        return LOG.read_text(encoding="utf-8", errors="replace")[-max_chars:]
    except OSError:
        return ""


def install(root=None) -> None:
    """Перехватить необработанные исключения (и ошибки Tk-колбэков) в журнал."""
    prev = sys.excepthook

    def hook(et, ev, tb):
        record("Необработанная ошибка", ev)
        if prev:
            prev(et, ev, tb)

    sys.excepthook = hook

    if root is not None:
        def tk_hook(exc, val, tb):          # сигнатура Tk report_callback_exception
            record("Ошибка в интерфейсе", val)
        try:
            root.report_callback_exception = tk_hook
        except Exception:  # noqa: BLE001
            pass

"""Журнал выполненных прошивок: простое хранилище в домашней папке.

Запись ведётся по факту завершения операции (успех/ошибка). Формат — список
записей, новые сверху, с ограничением длины. Любые ошибки ввода-вывода
подавляются: журнал не должен мешать основной работе.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

HISTORY = Path.home() / ".iflasher_history.json"
MAX_ENTRIES = 200


def load() -> list[dict[str, Any]]:
    """Возвращает список записей (новые первыми). Пустой — если файла нет/битый."""
    try:
        data = json.loads(HISTORY.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [e for e in data if isinstance(e, dict)]
    except (OSError, ValueError):
        pass
    return []


def record(*, device: str, identifier: str = "", version: str = "", build: str = "",
           mode: str = "", result: str = "ok", detail: str = "") -> None:
    """Добавляет запись в журнал. result: 'ok' | 'error' | 'skip'."""
    entry = {
        "ts": int(time.time()),
        "device": device or "",
        "identifier": identifier or "",
        "version": version or "",
        "build": build or "",
        "mode": mode or "",
        "result": result or "ok",
        "detail": detail or "",
    }
    items = load()
    items.insert(0, entry)
    del items[MAX_ENTRIES:]
    try:
        HISTORY.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def clear() -> None:
    """Удаляет файл журнала."""
    try:
        HISTORY.unlink()
    except OSError:
        pass

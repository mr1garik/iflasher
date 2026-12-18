"""Простая двуязычность (русский / английский).

Строки хранятся прямо в коде парами: tr("рус", "eng"). Так не нужно держать
отдельный словарь ключей, а перевод виден рядом с оригиналом. Текущий язык —
глобальный; интерфейс при переключении пересобирается заново.

Simple bilingual support (Russian / English). Strings are kept inline as
tr("ru", "en") pairs; the current language is global and the UI is rebuilt
when it changes.
"""
from __future__ import annotations

_LANG = "ru"


def set_lang(lang: str) -> None:
    global _LANG
    _LANG = "en" if str(lang).lower().startswith("en") else "ru"


def get_lang() -> str:
    return _LANG


def tr(ru: str, en: str) -> str:
    """Возвращает строку на текущем языке."""
    return en if _LANG == "en" else ru

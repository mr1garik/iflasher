"""Проверка USB-драйвера Apple на Windows.

Для связи с iPhone по USB нужен драйвер Apple (служба «Apple Mobile Device»),
который ставится вместе с приложением «Apple Devices» (Microsoft Store) или iTunes.
На macOS драйвер встроен — проверять нечего. Сам драйвер вшить в установщик нельзя
(лицензия Apple), поэтому задача — honestly определить его отсутствие и привести
пользователя к установке, а не оставлять с непонятным «Телефон не найден».
"""
from __future__ import annotations

import os
import socket
import sys
import webbrowser

# «Apple Devices» в Microsoft Store (ProductId подтверждён, пакет AppleInc.AppleDevices)
STORE_PROTOCOL = "ms-windows-store://pdp/?ProductId=9NP83LWLPZ9K"
STORE_WEB = "https://apps.microsoft.com/detail/9NP83LWLPZ9K"

# Служба Apple Mobile Device (usbmux на Windows) слушает локально этот порт
_AMD_HOST = "127.0.0.1"
_AMD_PORT = 27015


def is_windows() -> bool:
    return sys.platform.startswith("win")


def driver_status(timeout: float = 0.4) -> str:
    """Состояние драйвера Apple:

    * ``"ok"``      — служба на месте (или это не Windows — драйвер не нужен);
    * ``"missing"`` — служба не отвечает (драйвер не установлен или остановлен);
    * ``"unknown"`` — определить не удалось (временная ошибка) — не пугаем пользователя.
    """
    if not is_windows():
        return "ok"
    try:
        with socket.create_connection((_AMD_HOST, _AMD_PORT), timeout=timeout):
            return "ok"
    except ConnectionRefusedError:
        return "missing"
    except OSError:
        return "unknown"


def open_store() -> None:
    """Открыть страницу «Apple Devices» в Microsoft Store (с запасным веб-адресом)."""
    if is_windows():
        try:
            os.startfile(STORE_PROTOCOL)  # type: ignore[attr-defined]
            return
        except OSError:
            pass
    try:
        webbrowser.open(STORE_WEB)
    except Exception:  # noqa: BLE001
        pass

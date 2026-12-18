"""Подключение к iPhone по USB через pymobiledevice3 (API асинхронный)."""
from __future__ import annotations

import asyncio
from typing import Any

from iflasher.battery import BatteryReport, parse_battery


class DeviceError(RuntimeError):
    pass


async def read_battery_raw(udid: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Возвращает (ioregistry IOPMPowerSource, значения lockdown)."""
    try:
        from pymobiledevice3.lockdown import create_using_usbmux
        from pymobiledevice3.services.diagnostics import DiagnosticsService
    except ImportError as e:  # pragma: no cover
        raise DeviceError("Не установлен pymobiledevice3: pip install -r requirements.txt") from e

    try:
        lockdown = await create_using_usbmux(serial=udid)
    except Exception as e:
        raise DeviceError(
            "iPhone не найден. Проверьте кабель, разблокируйте телефон и нажмите «Доверять». "
            "На Windows должна быть установлена программа Apple Devices или iTunes. "
            f"({type(e).__name__}: {e})"
        ) from e

    try:
        values = dict(lockdown.all_values)
        async with DiagnosticsService(lockdown) as diag:
            ioreg = await diag.get_battery()
        if not ioreg:
            raise DeviceError("Устройство не отдало данные аккумулятора (IOPMPowerSource).")
        return ioreg, values
    finally:
        await lockdown.close()


def read_battery_report(udid: str | None = None) -> tuple[BatteryReport, dict[str, Any]]:
    ioreg, values = asyncio.run(read_battery_raw(udid))
    return parse_battery(ioreg, values), ioreg

"""Командная строка: python -m iflasher battery [...]"""
from __future__ import annotations

import argparse
import json
import plistlib
from pathlib import Path

from iflasher.battery import BatteryReport, Level, parse_battery, repair_guide

ICONS = {Level.OK: "[OK]", Level.INFO: "[i] ", Level.WARNING: "[!] ", Level.PROBLEM: "[X] "}


def _fmt(value, suffix: str = "") -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "да" if value else "нет"
    return f"{value}{suffix}"


def print_report(r: BatteryReport) -> None:
    rows = [
        ("Устройство", f"{_fmt(r.device_name)} ({_fmt(r.product_type)}, iOS {_fmt(r.ios_version)})"),
        ("Серийный номер АКБ", _fmt(r.battery_serial)),
        ("Здоровье", _fmt(r.health_percent, "%") + (f"  [{r.health_source}]" if r.health_source else "")),
        ("Циклы", _fmt(r.cycle_count)),
        ("Заводская ёмкость", _fmt(r.design_capacity, " мА·ч")),
        ("Фактическая ёмкость", _fmt(r.full_charge_capacity, " мА·ч")),
        ("Заряд", _fmt(r.level_percent, "%")),
        ("Температура", _fmt(r.temperature_c, " °C")),
        ("Напряжение", _fmt(r.voltage_mv, " мВ")),
        ("Заряжается", _fmt(r.is_charging)),
    ]
    width = max(len(k) for k, _ in rows)
    for k, v in rows:
        print(f"{k:<{width}} : {v}")
    print("\nДиагностика:")
    for f in r.findings:
        print(f"  {ICONS[f.level]} {f.title}\n       {f.details}")


def _load_dump(path: Path) -> dict:
    data = path.read_bytes()
    try:
        return json.loads(data)
    except ValueError:
        return plistlib.loads(data)


def cmd_battery(args: argparse.Namespace) -> int:
    if args.from_file:
        dump = _load_dump(Path(args.from_file))
        ioreg, values = dump.get("ioregistry", dump), dump.get("device", {})
        report = parse_battery(ioreg, values)
    else:
        from iflasher.device import DeviceError, read_battery_report

        try:
            report, ioreg = read_battery_report(args.udid)
        except DeviceError as e:
            print(f"Ошибка: {e}")
            return 1
        if args.save_raw:
            Path(args.save_raw).write_text(
                json.dumps({"ioregistry": ioreg}, ensure_ascii=False, indent=2, default=repr),
                encoding="utf-8",
            )
            print(f"Сырые данные сохранены в {args.save_raw}\n")

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print_report(report)
        if any(f.level == Level.PROBLEM for f in report.findings):
            print("\nПодробнее: python -m iflasher battery-guide")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="iflasher", description="Утилита обслуживания iPhone")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("battery", help="диагностика аккумулятора")
    p.add_argument("--udid", help="UDID, если подключено несколько устройств")
    p.add_argument("--json", action="store_true", help="вывести отчёт в JSON")
    p.add_argument("--save-raw", metavar="FILE", help="сохранить сырые данные IORegistry")
    p.add_argument("--from-file", metavar="FILE", help="разобрать сохранённый дамп (JSON/plist) без телефона")
    p.set_defaults(func=cmd_battery)

    g = sub.add_parser("battery-guide", help="как убрать «Важное сообщение об аккумуляторе»")
    g.set_defaults(func=lambda _a: print(repair_guide()) or 0)

    bs = sub.add_parser("battery-save", help="сохранить данные старой батареи в файл (до замены)")
    bs.add_argument("file", help="куда сохранить, например battery.json")
    bs.set_defaults(func=cmd_battery_save)

    lib = sub.add_parser("library", help="показать прошивки в папке (в том числе на внешнем диске)")
    lib.add_argument("folder")
    lib.set_defaults(func=cmd_library)

    fl = sub.add_parser("flash", help="обновить iOS (по умолчанию) или восстановить со сбросом")
    fl.add_argument("ipsw", help="путь к файлу .ipsw")
    fl.add_argument("--erase", action="store_true", help="полный сброс вместо обновления")
    fl.add_argument("--fast", action="store_true",
                    help="быстрый режим: хранить распакованное для быстрых повторных прошивок")
    fl.set_defaults(func=cmd_flash)

    sub.add_parser("exit-recovery", help="вывести телефон из режима Recovery").set_defaults(func=cmd_exit_recovery)

    sub.add_parser("gui", help="графический интерфейс").set_defaults(func=_run_gui)

    args = parser.parse_args(argv)
    return args.func(args)


def _run_gui(_args) -> int:
    from iflasher.gui import run

    return run()


def cmd_library(args: argparse.Namespace) -> int:
    from iflasher.ipsw import IpswError, scan_library
    from iflasher.storage import human_size, library_warnings

    try:
        items, errors = scan_library(args.folder)
    except IpswError as e:
        print(f"Ошибка: {e}")
        return 1
    for w in library_warnings(args.folder):
        print(f"[!] {w}")
    for e in errors:
        print(f"[X] {e}")
    for i in sorted(items, key=lambda x: x.version_tuple, reverse=True):
        print(f"iOS {i.version:<8} {i.build:<10} {human_size(i.size):>9}  {', '.join(i.product_types)}  {i.path.name}")
    print(f"Всего: {len(items)}")
    return 0


def cmd_flash(args: argparse.Namespace) -> int:
    from iflasher.catalog import CatalogError, fetch_firmwares, signed_builds
    from iflasher.ipsw import IpswError, inspect_ipsw
    from iflasher.restore import FlashError, Mode, choose_cache_dir, detect_device, preflight, run_flash

    try:
        fw = inspect_ipsw(args.ipsw)
    except IpswError as e:
        print(f"Ошибка: {e}")
        return 1
    device = detect_device()
    if not device:
        print("iPhone не найден.")
        return 1
    print(f"Устройство: {device.product_type}, режим {device.mode}, iOS {device.ios_version or '?'}")
    try:
        signed = signed_builds(fetch_firmwares(device.product_type)) if device.product_type else None
    except CatalogError:
        signed = None
    mode = Mode.ERASE if args.erase else Mode.UPDATE
    cache = choose_cache_dir(fw)
    check = preflight(device, fw, mode, cache, signed)
    for w in check.warnings:
        print(f"[!] {w}")
    if not check.ok:
        for e in check.errors:
            print(f"[X] {e}")
        return 1
    word = "СТЕРЕТЬ" if mode is Mode.ERASE else "да"
    if input(f"Начать {'восстановление со сбросом' if args.erase else 'обновление'} до iOS {fw.version}? "
             f"Введите «{word}»: ").strip() != word:
        print("Отменено.")
        return 1

    def on_progress(ev):
        print(f"\r{ev.step_name:<24} {ev.step_fraction * 100:5.1f}%   всего {ev.overall * 100:5.1f}%", end="", flush=True)

    try:
        run_flash(fw, mode, device, on_progress, lambda line: print(f"\n{line}"), cache, keep_cache=args.fast)
    except FlashError as e:
        print(f"\nОшибка: {e}")
        return 1
    print("\nГотово! Дождитесь включения телефона.")
    return 0


def cmd_battery_save(args: argparse.Namespace) -> int:
    from iflasher.battery import battery_profile
    from iflasher.device import DeviceError, read_battery_report

    try:
        report, ioreg = read_battery_report()
    except DeviceError as e:
        print(f"Ошибка: {e}")
        return 1
    profile = battery_profile(ioreg, report)
    Path(args.file).write_text(json.dumps(profile, ensure_ascii=False, indent=2, default=repr), encoding="utf-8")
    print(f"Данные батареи сохранены в {args.file}")
    print(f"  серийный номер: {report.battery_serial or '—'}, циклы: {report.cycle_count}")
    print("Передайте этот файл в программатор (JCID, i2C) при записи новой батареи.")
    return 0


def cmd_exit_recovery(_args) -> int:
    from iflasher.restore import FlashError, exit_recovery

    try:
        exit_recovery()
    except FlashError as e:
        print(f"Ошибка: {e}")
        return 1
    print("Телефон перезагружается в обычный режим.")
    return 0

"""Разбор и диагностика данных аккумулятора iPhone.

Модуль не зависит от подключения к устройству: на вход идут «сырые» данные
IORegistry (класс IOPMPowerSource), которые отдаёт diagnostics_relay.
Так логику можно тестировать и анализировать сохранённые дампы офлайн.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Optional

from iflasher.i18n import tr

# Порог, ниже которого iOS пишет «Рекомендуется обслуживание».
SERVICE_HEALTH_THRESHOLD = 80
# Apple: iPhone 14 и старше — 80% ёмкости после 500 циклов, iPhone 15 и новее — после 1000.
CYCLE_LIMIT_LEGACY = 500
CYCLE_LIMIT_MODERN = 1000
HOT_TEMPERATURE_C = 40.0


class Level(str, Enum):
    OK = "ok"
    INFO = "info"
    WARNING = "warning"
    PROBLEM = "problem"


@dataclass
class Finding:
    level: Level
    title: str
    details: str


@dataclass
class BatteryReport:
    # Устройство
    device_name: Optional[str] = None
    product_type: Optional[str] = None
    ios_version: Optional[str] = None
    # Аккумулятор
    battery_serial: Optional[str] = None
    cycle_count: Optional[int] = None
    design_capacity: Optional[int] = None  # мА·ч
    full_charge_capacity: Optional[int] = None  # мА·ч (фактическая ёмкость)
    health_percent: Optional[float] = None
    health_source: Optional[str] = None  # откуда взято значение здоровья
    level_percent: Optional[int] = None
    temperature_c: Optional[float] = None
    voltage_mv: Optional[int] = None
    is_charging: Optional[bool] = None
    external_connected: Optional[bool] = None
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["findings"] = [
            {"level": f.level.value, "title": f.title, "details": f.details} for f in self.findings
        ]
        return data


def _lookup(info: dict[str, Any], *keys: str) -> Any:
    """Ищет ключ в корне записи, затем в BatteryData (в разных iOS ключи переезжают)."""
    battery_data = info.get("BatteryData") or {}
    for key in keys:
        if info.get(key) is not None:
            return info[key]
        if battery_data.get(key) is not None:
            return battery_data[key]
    return None


def _as_int(value: Any) -> Optional[int]:
    try:
        return None if value is None else int(value)
    except (TypeError, ValueError):
        return None


def _as_bool(value: Any) -> Optional[bool]:
    return None if value is None else bool(value)


def _clean_serial(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("ascii", errors="ignore")
    return str(value).strip().strip("\x00") or None


def _product_generation(product_type: Optional[str]) -> Optional[int]:
    """'iPhone15,4' -> 15. Внутренний номер, а не маркетинговое название."""
    if not product_type or not product_type.startswith("iPhone"):
        return None
    try:
        return int(product_type[len("iPhone"):].split(",")[0])
    except ValueError:
        return None


def cycle_limit(product_type: Optional[str]) -> int:
    # iPhone15,4/15,5 и iPhone16,x — линейка iPhone 15 (идентификаторы iPhone15,2/15,3 — это 14 Pro).
    gen = _product_generation(product_type)
    if gen is None:
        return CYCLE_LIMIT_LEGACY
    if gen >= 16 or product_type in ("iPhone15,4", "iPhone15,5"):
        return CYCLE_LIMIT_MODERN
    return CYCLE_LIMIT_LEGACY


def parse_battery(ioreg: dict[str, Any], device_values: Optional[dict[str, Any]] = None) -> BatteryReport:
    """Собирает отчёт из IORegistry (IOPMPowerSource) и значений lockdown."""
    device_values = device_values or {}
    report = BatteryReport(
        device_name=device_values.get("DeviceName"),
        product_type=device_values.get("ProductType"),
        ios_version=device_values.get("ProductVersion"),
    )

    report.battery_serial = _clean_serial(_lookup(ioreg, "Serial", "BatterySerialNumber"))
    report.cycle_count = _as_int(_lookup(ioreg, "CycleCount"))
    report.design_capacity = _as_int(_lookup(ioreg, "DesignCapacity"))
    report.full_charge_capacity = _as_int(
        _lookup(ioreg, "AppleRawMaxCapacity", "NominalChargeCapacity", "FullChargeCapacity")
    )
    report.level_percent = _as_int(_lookup(ioreg, "CurrentCapacity"))
    temperature = _lookup(ioreg, "Temperature")
    report.temperature_c = None if temperature is None else round(temperature / 100, 1)
    report.voltage_mv = _as_int(_lookup(ioreg, "Voltage", "AppleRawBatteryVoltage"))
    report.is_charging = _as_bool(ioreg.get("IsCharging"))
    report.external_connected = _as_bool(ioreg.get("ExternalConnected"))

    # Новые iOS сами считают процент, который показывают в Настройках.
    reported = _as_int(_lookup(ioreg, "MaximumCapacityPercent"))
    if reported is not None:
        report.health_percent = float(reported)
        report.health_source = "iOS (MaximumCapacityPercent)"
    elif report.design_capacity and report.full_charge_capacity:
        report.health_percent = round(report.full_charge_capacity / report.design_capacity * 100, 1)
        report.health_source = tr("расчёт: фактическая / заводская ёмкость",
                                   "computed: full-charge / design capacity")

    report.findings = diagnose(report)
    return report


def diagnose(r: BatteryReport) -> list[Finding]:
    findings: list[Finding] = []

    if r.battery_serial is None or set(r.battery_serial) <= {"0", "F", "f"}:
        findings.append(Finding(
            Level.PROBLEM,
            tr("Серийный номер АКБ не читается", "Battery serial number cannot be read"),
            tr("Контроллер аккумулятора не отдаёт серийный номер или отдаёт пустой. Так обычно бывает "
               "с неоригинальной АКБ или с платой контроллера без прошивки. iOS в этом случае "
               "показывает «Неизвестная деталь» и скрывает процент здоровья.",
               "The battery controller returns no serial number, or an empty one. This usually happens "
               "with a non-genuine battery or an unprogrammed controller board. In this case iOS shows "
               "\u00abUnknown Part\u00bb and hides the health percentage."),
        ))

    if r.health_percent is not None:
        if r.health_percent > 105:
            findings.append(Finding(
                Level.WARNING,
                tr(f"Подозрительное здоровье: {r.health_percent:.0f}%",
                   f"Suspicious health: {r.health_percent:.0f}%"),
                tr("Значение заметно больше 100%. Так бывает, когда в контроллере неоригинальной АКБ "
                   "прописана завышенная или чужая заводская ёмкость.",
                   "The value is well above 100%. This happens when a non-genuine battery's controller "
                   "has an inflated or foreign design capacity written to it."),
            ))
        elif r.health_percent < SERVICE_HEALTH_THRESHOLD:
            findings.append(Finding(
                Level.PROBLEM,
                tr(f"Износ: {r.health_percent:.0f}% (ниже {SERVICE_HEALTH_THRESHOLD}%)",
                   f"Worn out: {r.health_percent:.0f}% (below {SERVICE_HEALTH_THRESHOLD}%)"),
                tr("Ёмкость ниже порога Apple. iOS показывает «Рекомендуется обслуживание» и может "
                   "ограничивать производительность. Нужна замена аккумулятора.",
                   "Capacity is below Apple's threshold. iOS shows \u00abService Recommended\u00bb and may "
                   "throttle performance. The battery needs to be replaced."),
            ))
        else:
            findings.append(Finding(Level.OK, tr(f"Здоровье: {r.health_percent:.0f}%",
                                                  f"Health: {r.health_percent:.0f}%"),
                                    tr("В пределах нормы.", "Within normal range.")))
    else:
        findings.append(Finding(
            Level.INFO, tr("Здоровье не определено", "Health could not be determined"),
            tr("Устройство не отдало ни процент, ни заводскую и фактическую ёмкость.",
               "The device returned neither a percentage nor design and full-charge capacity."),
        ))

    limit = cycle_limit(r.product_type)
    if r.cycle_count is not None:
        if r.cycle_count == 0 and r.health_percent is not None and r.health_percent < 95:
            findings.append(Finding(
                Level.WARNING, tr("0 циклов при заметном износе", "0 cycles despite noticeable wear"),
                tr("Счётчик циклов, вероятно, сброшен программатором. Возможно, АКБ б/у.",
                   "The cycle counter was probably reset with a programmer. The battery may be used."),
            ))
        elif r.cycle_count >= limit:
            findings.append(Finding(
                Level.WARNING, tr(f"Циклов: {r.cycle_count} (ресурс по Apple — {limit})",
                                  f"Cycles: {r.cycle_count} (Apple's rated limit is {limit})"),
                tr("Аккумулятор выработал расчётный ресурс, скоро износ будет заметен.",
                   "The battery has reached its rated service life; wear will soon become noticeable."),
            ))

    if r.temperature_c is not None and r.temperature_c >= HOT_TEMPERATURE_C:
        findings.append(Finding(
            Level.WARNING, tr(f"Высокая температура: {r.temperature_c} °C",
                              f"High temperature: {r.temperature_c} °C"),
            tr("АКБ перегрета. Отключите зарядку и дайте ей остыть. Если нагрев повторяется в покое, "
               "проверьте АКБ и цепь питания.",
               "The battery is overheating. Unplug the charger and let it cool. If it heats up again at "
               "rest, check the battery and the power circuit."),
        ))

    return findings


class PairingState(str, Enum):
    PAIRED = "paired"        # серийник читается, iOS показывает здоровье
    UNKNOWN_PART = "unknown"  # «Неизвестная деталь»: серийник не читается
    UNCERTAIN = "uncertain"   # не удалось определить


def pairing_state(r: "BatteryReport") -> PairingState:
    """Грубое определение состояния привязки АКБ по данным, доступным через USB.

    Надёжного флага «Неизвестная деталь» в IORegistry нет, поэтому судим по косвенным
    признакам: пустой серийный номер почти всегда означает неоригинальную/непрошитую АКБ.
    """
    serial = r.battery_serial
    if serial is None or set(serial) <= {"0", "F", "f"}:
        return PairingState.UNKNOWN_PART
    if r.health_percent is not None:
        return PairingState.PAIRED
    return PairingState.UNCERTAIN


# Поля чипа контроллера (BMS), которые имеет смысл сохранить ПЕРЕД заменой,
# чтобы потом залить их на новую АКБ программатором.
PROFILE_KEYS = [
    "Serial", "BatterySerialNumber", "DeviceName", "ManufactureDate", "ManufacturerData",
    "CycleCount", "DesignCapacity", "AppleRawMaxCapacity", "NominalChargeCapacity",
    "FullChargeCapacity", "AppleRawCurrentCapacity", "Voltage", "AppleRawBatteryVoltage",
    "BatteryCellSerialNumber", "QmaxCell0", "ChemID", "DailyMaxSoc", "DailyMinSoc",
]


def battery_profile(ioreg: dict[str, Any], report: "BatteryReport") -> dict[str, Any]:
    """«Паспорт» старой батареи для переноса на новую программатором.

    Сохраняем и разобранные поля, и сырые значения чипа — программатор может попросить
    любое из них. Это чтение, ничего в телефон и батарею не пишется.
    """
    battery_data = ioreg.get("BatteryData") or {}
    raw: dict[str, Any] = {}
    for key in PROFILE_KEYS:
        value = ioreg.get(key, battery_data.get(key))
        if value is not None:
            raw[key] = value.hex() if isinstance(value, (bytes, bytearray)) else value
    return {
        "note": tr("Данные старой батареи для переноса программатором (JCID, i2C и т.п.). "
                   "Снято через USB, это только чтение.",
                   "Old battery data for transfer with a programmer (JCID, i2C, etc.). "
                   "Read over USB, read-only."),
        "device": {"name": report.device_name, "product_type": report.product_type,
                   "ios_version": report.ios_version},
        "battery": {
            "serial": report.battery_serial,
            "cycle_count": report.cycle_count,
            "design_capacity_mah": report.design_capacity,
            "full_charge_capacity_mah": report.full_charge_capacity,
            "health_percent": report.health_percent,
        },
        "raw_ioregistry": raw,
    }


_REPAIR_GUIDE_RU = """\
Как убрать сообщение «Важное сообщение об аккумуляторе» / «Неизвестная деталь»

Программно, через USB, это сообщение не убрать — ни в этой программе, ни в 3uTools,
ни в любой другой. Его выводит iOS, сверяя серийный номер контроллера АКБ с записью,
привязанной к плате телефона. Сам серийник и счётчик циклов хранятся в чипе батареи,
а не в iOS, поэтому переписать их можно только с доступом к этому чипу.

Рабочие способы:

1. Оригинальная АКБ Apple + «Ассистент ремонта» (iOS 18 и новее):
   Настройки → Основные → Об этом устройстве → Детали и история обслуживания
   → «Перезапустить и завершить ремонт». Нужен интернет. Работает только
   с оригинальными деталями Apple.
2. Перенос платы контроллера (BMS) со старой оригинальной АКБ на новую ячейку.
   Серийный номер остаётся «родным», сообщение уходит. Нужна пайка или точечная сварка.
3. Программатор АКБ (JCID, i2C и аналоги) с переходным шлейфом (tag-on flex):
   по шине I2C переписывает серийный номер и данные износа в контроллере новой АКБ.
   Это отдельная железка, подключается к самой батарее, а не к телефону через USB.
4. Если сообщение говорит только об износе (здоровье ниже 80%), поможет
   только замена аккумулятора.
"""

_REPAIR_GUIDE_EN = """\
How to clear the "Important Battery Message" / "Unknown Part" notice

This message cannot be removed in software over USB — not in this program, not in
3uTools, not in any other tool. iOS shows it by comparing the battery controller's
serial number with a record tied to the phone's logic board. The serial number and
cycle count live in the battery chip, not in iOS, so they can only be rewritten with
access to that chip.

What actually works:

1. Genuine Apple battery + Repair Assistant (iOS 18 and later):
   Settings -> General -> About -> Parts and Service History
   -> "Restart & Complete Repair". Requires internet. Works only with genuine Apple parts.
2. Move the controller board (BMS) from the old genuine battery to the new cell.
   The serial number stays "original" and the message disappears. Requires soldering
   or spot welding.
3. A battery programmer (JCID, i2C and similar) with a tag-on flex cable: rewrites the
   serial number and wear data into the new battery's controller over the I2C bus.
   It is a separate device that connects to the battery itself, not to the phone over USB.
4. If the message is only about wear (health below 80%), only replacing the battery helps.
"""

_REPLACEMENT_GUIDE_RU = """\
Замена батареи без сообщения «Неизвестная деталь» — порядок действий

Через USB переписать чип батареи нельзя. Но программа помогает на тех шагах, где это
возможно, а саму перепайку/запись делает программатор. Порядок такой:

ДО замены (телефон ещё со старой батареей):
1. Подключите телефон и нажмите «Сохранить данные старой батареи».
   Программа считает серийный номер, циклы и ёмкости и сохранит их в файл.
2. Эти данные понадобятся, чтобы новая батарея выглядела для iOS как родная.

Замена и перенос данных (нужен программатор):
3. Способ А — перенос платы: снимите плату контроллера (BMS) со старой оригинальной
   батареи и перенесите на новую ячейку. Серийник остаётся родным, сообщение не появится.
4. Способ Б — программатор (JCID, i2C): через переходный шлейф запишите на контроллер
   новой батареи серийник и данные из сохранённого файла. Сообщение уйдёт.
5. Способ В — оригинальная батарея Apple: поставьте оригинал и завершите привязку через
   «Ассистент ремонта» (iOS 18+): Настройки → Основные → Об этом устройстве →
   Детали и история обслуживания.

ПОСЛЕ замены:
6. Подключите телефон и нажмите «Проверить». Если серийник читается и показывается
   здоровье — привязка удалась, сообщения не будет.
"""

_REPLACEMENT_GUIDE_EN = """\
Replacing the battery without the "Unknown Part" message — step by step

The battery chip cannot be rewritten over USB. But the program helps with the steps
where it can, while a programmer does the actual soldering/writing. The order is:

BEFORE the replacement (phone still has the old battery):
1. Connect the phone and press "Save old battery data".
   The program reads the serial number, cycles and capacities and saves them to a file.
2. This data is needed so the new battery looks original to iOS.

Replacement and data transfer (a programmer is required):
3. Method A — board transfer: remove the controller board (BMS) from the old genuine
   battery and move it to the new cell. The serial stays original, the message won't appear.
4. Method B — programmer (JCID, i2C): using a tag-on flex, write the serial number and
   the data from the saved file onto the new battery's controller. The message goes away.
5. Method C — genuine Apple battery: install the original and finish pairing via
   Repair Assistant (iOS 18+): Settings -> General -> About -> Parts and Service History.

AFTER the replacement:
6. Connect the phone and press "Check". If the serial reads and health is shown,
   pairing succeeded and there will be no message.
"""


def repair_guide() -> str:
    return tr(_REPAIR_GUIDE_RU, _REPAIR_GUIDE_EN)


def replacement_guide() -> str:
    return tr(_REPLACEMENT_GUIDE_RU, _REPLACEMENT_GUIDE_EN)

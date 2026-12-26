"""Обновление и восстановление iOS через idevicerestore, вход и выход из Recovery.

Прошивку выполняет idevicerestore — лёгкая программа на C. Мы только готовим
проверки, запускаем её и переводим прогресс и ошибки на понятный язык.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

from iflasher.i18n import tr
from iflasher.ipsw import IpswInfo, version_tuple
from iflasher.storage import DiskKeepAlive, KeepAwake, human_size, library_warnings, volume_info

MIN_BATTERY_UPDATE = 30
SPARE_BYTES = 2 * 1024**3  # запас на диске сверх распаковки


class Mode(str, Enum):
    UPDATE = "update"   # с сохранением данных
    ERASE = "erase"     # полный сброс


class FlashError(Exception):
    pass


# ---------- поиск утилит ----------

def _bin_dirs() -> list[Path]:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    plat = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    return [base / "bin" / plat, base / "bin"]


def find_tool(name: str) -> Optional[str]:
    exe = name + (".exe" if sys.platform == "win32" else "")
    for d in _bin_dirs():
        path = d / exe
        if path.is_file():
            if sys.platform != "win32" and not os.access(path, os.X_OK):
                try:  # после распаковки из сборки может пропасть флаг запуска
                    path.chmod(path.stat().st_mode | 0o111)
                except OSError:
                    pass
            return str(path)
    extra = ["/usr/local/bin", "/opt/homebrew/bin"] if sys.platform == "darwin" else []
    return shutil.which(name) or next((str(Path(d) / name) for d in extra if (Path(d) / name).is_file()), None)


def driver_status() -> tuple[bool, bool, str]:
    """Состояние USB-драйвера для связи с iPhone.

    Возвращает (needed, ok, detail):
      needed — нужен ли отдельный драйвер на этой ОС;
      ok     — найден ли он;
      detail — короткое пояснение для пользователя.
    macOS: драйвер встроен. Windows: Apple Mobile Device USB Driver.
    Linux: usbmuxd (libimobiledevice).
    """
    if sys.platform == "darwin":
        return (False, True, "встроен в macOS")
    if sys.platform == "win32":
        candidates = []
        for var in ("CommonProgramFiles", "CommonProgramFiles(x86)", "ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(var)
            if base:
                candidates.append(Path(base) / "Apple" / "Mobile Device Support")
                candidates.append(Path(base) / "Apple" / "Apple Application Support")
        ok = any(p.exists() for p in candidates)
        return (True, ok, "Apple Mobile Device USB Driver")
    # Linux: usbmuxd должен быть установлен и доступен
    ok = bool(shutil.which("usbmuxd")) or Path("/var/run/usbmuxd").exists() \
        or Path("/run/usbmuxd").exists()
    return (True, ok, "usbmuxd (libimobiledevice)")


def _no_window() -> dict:
    # На Windows не показывать чёрное окно консоли у дочерних процессов.
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}


# ---------- определение устройства ----------

@dataclass
class DeviceState:
    mode: str                       # Normal / Recovery / DFU / WTF
    product_type: Optional[str] = None
    ecid: Optional[int] = None
    ios_version: Optional[str] = None
    name: Optional[str] = None
    battery_level: Optional[int] = None
    serial: Optional[str] = None
    udid: Optional[str] = None
    build: Optional[str] = None
    model_number: Optional[str] = None
    region: Optional[str] = None
    disk_capacity: Optional[int] = None    # всего места, байт
    disk_available: Optional[int] = None   # свободно, байт
    activation: Optional[str] = None       # Activated / Unactivated

    @property
    def ecid_hex(self) -> Optional[str]:
        return hex(self.ecid).upper().replace("0X", "0x") if self.ecid else None


def parse_irecovery_query(output: str) -> Optional[DeviceState]:
    values = {}
    for line in output.splitlines():
        if ": " in line:
            k, v = line.split(": ", 1)
            values[k.strip()] = v.strip()
    if "MODE" not in values:
        return None
    mode = "DFU" if values["MODE"].startswith("DFU") else values["MODE"]
    ecid = int(values["ECID"], 16) if values.get("ECID", "").startswith("0x") else None
    return DeviceState(mode=mode, product_type=values.get("PRODUCT"), ecid=ecid, name=values.get("NAME"))


async def _normal_mode_state(serial: Optional[str] = None) -> Optional[DeviceState]:
    try:
        from pymobiledevice3.lockdown import create_using_usbmux
    except ImportError:
        return None
    try:
        lockdown = await create_using_usbmux(serial=serial)
    except Exception:
        return None
    try:
        v = lockdown.all_values
        try:
            level = await lockdown.get_value("com.apple.mobile.battery", "BatteryCurrentCapacity")
        except Exception:
            level = None
        disk = v.get("TotalDiskCapacity")
        try:
            avail = await lockdown.get_value("com.apple.disk_usage", "AmountDataAvailable")
        except Exception:
            avail = None
        return DeviceState(mode="Normal", product_type=v.get("ProductType"), ecid=v.get("UniqueChipID"),
                           ios_version=v.get("ProductVersion"), name=v.get("DeviceName"),
                           battery_level=level if isinstance(level, int) else None,
                           serial=v.get("SerialNumber"), udid=v.get("UniqueDeviceID"),
                           build=v.get("BuildVersion"), model_number=v.get("ModelNumber"),
                           region=v.get("RegionInfo"), disk_capacity=disk if isinstance(disk, int) else None,
                           disk_available=avail if isinstance(avail, int) else None,
                           activation=v.get("ActivationState"))
    finally:
        await lockdown.close()


def detect_device() -> Optional[DeviceState]:
    state = asyncio.run(_normal_mode_state())
    if state:
        return state
    tool = find_tool("irecovery")
    if tool:
        try:
            out = subprocess.run([tool, "-q"], capture_output=True, text=True, timeout=15, **_no_window()).stdout
            return parse_irecovery_query(out)
        except (subprocess.TimeoutExpired, OSError):
            return None
    return None


async def _list_all() -> list[DeviceState]:
    try:
        from pymobiledevice3.usbmux import list_devices as usbmux_list
    except ImportError:
        return []
    try:
        muxs = usbmux_list()
    except Exception:
        return []
    serials = []
    for m in muxs:
        s = getattr(m, "serial", None) or getattr(m, "udid", None)
        if s and s not in serials:
            serials.append(s)
    states = []
    for s in serials:
        st = await _normal_mode_state(s)
        if st:
            states.append(st)
    return states


def list_devices() -> list[DeviceState]:
    """Все подключённые по USB iPhone в обычном режиме (для прошивки нескольких сразу)."""
    try:
        return asyncio.run(_list_all())
    except Exception:
        return []


# ---------- проверки перед прошивкой ----------

@dataclass
class Preflight:
    errors: list[str] = field(default_factory=list)    # блокируют запуск
    warnings: list[str] = field(default_factory=list)  # пользователь должен прочитать

    @property
    def ok(self) -> bool:
        return not self.errors


def preflight(device: DeviceState, fw: IpswInfo, mode: Mode, cache_dir: Path,
              signed_builds: Optional[set[str]] = None) -> Preflight:
    p = Preflight()

    if not find_tool("idevicerestore"):
        p.errors.append(tr("Не найден idevicerestore. Положите его в папку bin рядом с программой "
                           "(см. README).",
                           "idevicerestore not found. Put it in the bin folder next to the program "
                           "(see README)."))

    if device.product_type and not fw.fits(device.product_type):
        p.errors.append(tr(f"Прошивка {fw.version} не подходит для {device.product_type}.",
                           f"Firmware {fw.version} does not fit {device.product_type}."))

    if mode is Mode.UPDATE:
        if not fw.supports_update:
            # idevicerestore в этом случае молча сделал бы полный сброс!
            p.errors.append(tr("В этой прошивке нет сценария обновления с сохранением данных. "
                               "Возможно только восстановление со сбросом.",
                               "This firmware has no data-preserving update path. "
                               "Only a restore with erase is possible."))
        if device.ios_version and version_tuple(fw.version) < version_tuple(device.ios_version):
            p.errors.append(tr(f"На телефоне iOS {device.ios_version}, а прошивка {fw.version} — старее. "
                               "Откат с сохранением данных приводит к потере данных, поэтому запрещён.",
                               f"The phone has iOS {device.ios_version}, but firmware {fw.version} is older. "
                               "Downgrading while keeping data causes data loss, so it is blocked."))
        if device.mode != "Normal":
            p.warnings.append(tr(f"Телефон в режиме {device.mode}. Обновление попробует сохранить данные, "
                                 "но если система повреждена, может понадобиться восстановление.",
                                 f"The phone is in {device.mode} mode. The update will try to keep data, "
                                 "but if the system is damaged a restore may be required."))
        if device.battery_level is not None and device.battery_level < MIN_BATTERY_UPDATE:
            p.errors.append(tr(f"Заряд {device.battery_level}%. Подключите зарядку и дождитесь "
                               f"хотя бы {MIN_BATTERY_UPDATE}%.",
                               f"Battery is at {device.battery_level}%. Plug in the charger and wait for "
                               f"at least {MIN_BATTERY_UPDATE}%."))
        p.warnings.append(tr("Перед обновлением рекомендуется сделать резервную копию.",
                             "A backup is recommended before updating."))
    else:
        p.warnings.append(tr("ВСЕ ДАННЫЕ НА ТЕЛЕФОНЕ БУДУТ УДАЛЕНЫ. Для входа после сброса понадобится "
                             "пароль Apple ID владельца (блокировка активации).",
                             "ALL DATA ON THE PHONE WILL BE ERASED. After the reset you will need the "
                             "owner's Apple ID password (Activation Lock)."))
        # сброс дольше и прерывать его опаснее — тоже требуем заряд
        if device.battery_level is not None and device.battery_level < MIN_BATTERY_UPDATE:
            p.errors.append(tr(f"Заряд {device.battery_level}%. Сброс длится дольше — подключите зарядку "
                               f"и дождитесь хотя бы {MIN_BATTERY_UPDATE}%.",
                               f"Battery is at {device.battery_level}%. A restore takes longer — plug in the "
                               f"charger and wait for at least {MIN_BATTERY_UPDATE}%."))

    if signed_builds is not None and fw.build not in signed_builds:
        p.errors.append(tr(f"Apple больше не подписывает iOS {fw.version} ({fw.build}) — установить её нельзя.",
                           f"Apple no longer signs iOS {fw.version} ({fw.build}) — it cannot be installed."))
    elif signed_builds is None:
        p.warnings.append(tr("Нет интернета для проверки подписи. Если Apple не подписывает эту версию, "
                             "прошивка остановится с ошибкой, телефон останется в Recovery.",
                             "No internet to check the signature. If Apple does not sign this version, "
                             "flashing will stop with an error and the phone will stay in Recovery."))

    if not fw.path.exists():
        p.errors.append(tr("Файл прошивки недоступен — внешний диск отключён?",
                           "The firmware file is unavailable — is the external drive disconnected?"))
    else:
        p.warnings.extend(library_warnings(fw.path.parent, need_write=False))

    if fw.os_needs_extraction:
        need = fw.os_size + SPARE_BYTES
        free = volume_info(cache_dir).free_bytes
        if free < need:
            p.errors.append(tr(f"Мало места для временных файлов ({cache_dir}): нужно {human_size(need)}, "
                               f"свободно {human_size(free)}.",
                               f"Not enough space for temporary files ({cache_dir}): need {human_size(need)}, "
                               f"free {human_size(free)}."))
    return p


# ---------- запуск ----------

def _step_names() -> dict:
    return {
        0: tr("Поиск устройства", "Finding device"), 1: tr("Подготовка", "Preparing"),
        2: tr("Передача системы", "Sending OS"), 3: tr("Проверка системы", "Verifying OS"),
        4: tr("Запись прошивки", "Flashing firmware"), 5: tr("Прошивка модема", "Flashing baseband"),
        6: tr("Обновление компонентов", "Updating components"), 7: tr("Загрузка образов", "Loading images"),
    }


# Доли шагов в общей полосе прогресса (примерно по времени).
# ВАЖНО: числовой код шага idevicerestore ≠ порядку во времени.
# Коды (src/idevicerestore.h): 0 detect, 1 prepare, 2 upload_fs, 3 verify_fs,
# 4 flash_fw, 5 flash_bb, 6 fud, 7 upload_img. Но upload_img(7) по факту идёт
# ВНУТРИ передачи данных (restore.c), а не после всего, — если считать «готово»
# как сумму кодов < 7, полоса прыгает к 100% в середине прошивки. Поэтому порядок
# задаём явно, по времени, а не по номеру кода.
STEP_ORDER = [0, 1, 2, 7, 3, 4, 5, 6]
STEP_WEIGHTS = {0: 3, 1: 7, 2: 40, 7: 10, 3: 18, 4: 12, 5: 6, 6: 4}

_PROGRESS_RE = re.compile(r"^progress:\s+(\d+)\s+([0-9.]+)")

# (признак в логе idevicerestore, подсказка по-русски, по-английски)
# Подсказки по тексту журнала. Порядок важен: более конкретные needle — выше,
# иначе общий «Unable to send» перехватит «Unable to send iBEC».
ERROR_HINTS = [
    # --- подпись / серверы Apple ---
    ("Unable to get SHSH blobs",
     "Apple отказалась подписать прошивку: эта версия больше не подписывается или нет связи с серверами Apple. "
     "Выберите версию с пометкой «подписывается» и проверьте интернет.",
     "Apple refused to sign the firmware: this version is no longer signed, or there is no connection "
     "to Apple's servers. Pick a version marked \u00absigned\u00bb and check your internet."),
    ("not eligible for the requested build",
     "Эта версия iOS больше не подписывается Apple — установить её нельзя. Выберите версию с пометкой «подписывается».",
     "This iOS version is no longer signed by Apple and cannot be installed. Pick a version marked \u00absigned\u00bb."),
    ("APTicket",
     "Не удалось получить разрешение Apple на установку (APTicket). Версия не подписывается или нет связи с Apple. "
     "Выберите подписываемую версию и проверьте интернет.",
     "Could not get Apple's install ticket (APTicket). The version is unsigned or Apple is unreachable. "
     "Pick a signed version and check your internet."),
    # --- режимы Recovery/DFU ---
    ("Please put the device into DFU mode",
     "Для этой операции телефон нужно перевести в режим DFU. Откройте «DFU» на вкладке «Прошивка» и следуйте инструкции.",
     "This operation needs the phone in DFU mode. Open \u00abDFU\u00bb on the \u00abFirmware\u00bb tab and follow the steps."),
    ("device is not in recovery mode",
     "Телефон не в режиме Recovery. Нажмите «Войти в Recovery» на вкладке «Прошивка» и повторите.",
     "The phone is not in Recovery mode. Press \u00abEnter Recovery\u00bb on the \u00abFirmware\u00bb tab and try again."),
    ("Unable to place device into recovery mode",
     "Не удалось перевести телефон в Recovery. Разблокируйте телефон, нажмите «Доверять» и повторите.",
     "Could not put the phone into Recovery. Unlock the phone, tap \u00abTrust\u00bb and try again."),
    ("Unable to send iBEC",
     "Телефон перестал отвечать на старте (iBEC). Смените кабель и USB-порт (лучше задний, без хаба), затем повторите.",
     "The phone stopped responding at start (iBEC). Change the cable and USB port (rear, no hub), then retry."),
    ("Unable to send iBSS",
     "Телефон перестал отвечать на старте (iBSS). Смените кабель и USB-порт (лучше задний, без хаба), затем повторите.",
     "The phone stopped responding at start (iBSS). Change the cable and USB port (rear, no hub), then retry."),
    # --- место на диске ---
    ("No space left on device",
     "Закончилось место на диске для временных файлов. Освободите место или выберите папку на другом диске.",
     "Ran out of disk space for temporary files. Free up space or choose a folder on another drive."),
    ("Unable to extract filesystem",
     "Не удалось распаковать систему: мало места на диске или файл прошивки повреждён. "
     "Освободите место или скачайте прошивку заново.",
     "Could not extract the filesystem: not enough disk space or the firmware file is corrupted. "
     "Free up space or re-download the firmware."),
    # --- связь по USB ---
    ("Unable to discover device mode",
     "Телефон не найден. Проверьте кабель и порт (лучше задний USB, без хаба), разблокируйте телефон.",
     "Device not found. Check the cable and port (prefer a rear USB port, no hub), unlock the phone."),
    ("No device found",
     "Телефон не найден. Проверьте кабель и порт (лучше задний USB, без хаба), разблокируйте телефон.",
     "No device found. Check the cable and port (prefer a rear USB port, no hub), unlock the phone."),
    ("Could not receive",
     "Связь с телефоном оборвалась во время обмена данными. Смените кабель или порт и повторите.",
     "The connection to the phone dropped during data transfer. Change the cable or port and try again."),
    ("Unable to send",
     "Связь с телефоном оборвалась. Смените кабель или порт (лучше задний, без хаба) и повторите.",
     "The connection to the phone dropped. Change the cable or port (rear, no hub) and try again."),
    ("Unable to connect",
     "Связь с телефоном оборвалась. Смените кабель или порт (лучше задний, без хаба) и повторите.",
     "The connection to the phone dropped. Change the cable or port (rear, no hub) and try again."),
]

# Числовые коды ошибок iTunes/idevicerestore → понятная причина и совет.
ERROR_CODES = {
    (14, 9, 4005, 4013, 4014): (
        "Код {n}: обрыв связи по USB во время прошивки. Смените кабель и порт (оригинальный кабель, "
        "задний USB без хаба), не трогайте телефон во время прошивки и повторите.",
        "Error {n}: the USB connection dropped during the restore. Change the cable and port "
        "(a genuine cable, a rear USB port without a hub), don't touch the phone while flashing, then retry."),
    (4000, 4010, 4011, 4012): (
        "Код {n}: проблема с USB-подключением. Смените кабель и порт, по возможности — режим DFU, и повторите.",
        "Error {n}: a USB connection problem. Change the cable and port, use DFU mode if possible, and retry."),
    (3194, 3004, 3000, 3014, 17): (
        "Код {n}: нет связи с серверами подписи Apple или версия не подписывается. "
        "Проверьте интернет и выберите подписываемую версию.",
        "Error {n}: no connection to Apple's signing servers, or the version is not signed. "
        "Check your internet and pick a signed version."),
    (21, 1, 2, 3, 11, 10, 12, 1015): (
        "Код {n}: прошивку не удалось установить (часто — попытка понижения версии или несовместимый файл). "
        "Выберите подписываемую версию той же или новее, при необходимости — режим DFU.",
        "Error {n}: the firmware could not be installed (often a downgrade attempt or an incompatible file). "
        "Pick a signed version of the same or newer iOS, and use DFU mode if needed."),
    (53, 56, 40, -1, 1011, 1012, 1013, 1667): (
        "Код {n}: похоже на аппаратную проблему (модем, Touch ID/Face ID или питание). "
        "Прошивка может не помочь — возможен ремонт.",
        "Error {n}: looks like a hardware problem (modem, Touch ID/Face ID or power). "
        "Flashing may not help — repair may be needed."),
}


@dataclass
class ProgressEvent:
    step: int
    step_name: str
    step_fraction: float
    overall: float  # 0..1


def overall_progress(step: int, fraction: float) -> float:
    """Доля общей полосы (0..0.99) по шагу и его внутренней доле.
    Считаем «пройдено» по порядку во времени (STEP_ORDER), а не по номеру кода,
    и НИКОГДА не возвращаем ровно 1.0 из парсера — честные 100% ставит только
    успешное завершение процесса (иначе полоса ложно упирается в конец)."""
    total = sum(STEP_WEIGHTS.values())
    frac = max(0.0, min(fraction, 1.0))
    if step in STEP_ORDER:
        pos = STEP_ORDER.index(step)
        done = sum(STEP_WEIGHTS[s] for s in STEP_ORDER[:pos])
        cur = STEP_WEIGHTS[step]
    else:  # неизвестный код — не прыгаем в конец
        done = min(sum(w for s, w in STEP_WEIGHTS.items() if s < step), total - 1)
        cur = 0
    return max(0.0, min(0.99, (done + cur * frac) / total))


def parse_progress_line(line: str) -> Optional[ProgressEvent]:
    m = _PROGRESS_RE.match(line.strip())
    if not m:
        return None
    step, frac = int(m.group(1)), float(m.group(2))
    name = _step_names().get(step, tr(f"Шаг {step}", f"Step {step}"))
    return ProgressEvent(step, name, frac, overall_progress(step, frac))


_CODE_RE = re.compile(r"(?:error|код)\D{0,8}(-?\d{1,4})", re.IGNORECASE)


def explain_failure(log_lines: list[str]) -> str:
    text = "\n".join(log_lines[-200:])
    # 1) по характерным фразам в журнале
    for needle, ru, en in ERROR_HINTS:
        if needle in text:
            return tr(ru, en)
    # 2) по числовому коду ошибки (iTunes/idevicerestore)
    for m in _CODE_RE.finditer(text):
        try:
            code = int(m.group(1))
        except ValueError:
            continue
        for codes, (ru, en) in ERROR_CODES.items():
            if code in codes:
                return tr(ru.format(n=code), en.format(n=code))
    return tr("Прошивка завершилась с ошибкой. Подробности — в журнале.",
              "Flashing failed. See the log for details.")


def recovery_hint() -> str:
    return tr("Если телефон остался в режиме Recovery (на экране кабель и компьютер), "
              "нажмите «Выйти из Recovery» или повторите прошивку.",
              "If the phone stayed in Recovery mode (cable and computer on the screen), "
              "press \u00abExit Recovery\u00bb or flash again.")


def build_command(fw: IpswInfo, mode: Mode, cache_dir: Path, ecid: Optional[int] = None,
                  log_file: Optional[Path] = None) -> list[str]:
    tool = find_tool("idevicerestore")
    if not tool:
        raise FlashError(tr("Не найден idevicerestore", "idevicerestore not found"))
    cmd = [tool, "-y", "-P", "-C", str(cache_dir)]
    if mode is Mode.ERASE:
        cmd.append("-e")
    if ecid:
        cmd += ["-i", hex(ecid)]
    if log_file:
        cmd.append(f"--logfile={log_file}")
    cmd.append(str(fw.path))
    return cmd


def default_cache_dir() -> Path:
    return Path(tempfile.gettempdir()) / "iflasher-cache"


def choose_cache_dir(fw: IpswInfo, base: Optional[Path] = None) -> Path:
    """Куда распаковывать прошивку, чтобы было быстрее.

    Распаковка на быстрый локальный диск (системный temp, обычно SSD) значительно
    быстрее, чем на медленный внешний HDD, где лежит сам .ipsw. Если на локальном
    диске не хватает места — откатываемся в папку рядом с .ipsw.
    """
    if base is not None:
        return Path(base)
    local = default_cache_dir()
    if not fw.os_needs_extraction:
        return local  # распаковка не нужна — важно только наличие папки
    need = fw.os_size + SPARE_BYTES
    try:
        probe = local if local.exists() else local.parent
        if volume_info(probe).free_bytes >= need:
            return local
    except OSError:
        pass
    return fw.path.parent / "iflasher-cache"  # медленнее, зато места хватит


def _extracted_dir(cache_dir: Path, fw: IpswInfo) -> Path:
    # idevicerestore распаковывает систему в <cache>/<имя_ipsw_без_расширения>/
    return cache_dir / fw.path.stem


def cached_firmwares(cache_dir: Optional[Path] = None) -> list[tuple[str, int]]:
    """Список уже распакованных прошивок в кэше: (имя, размер в байтах)."""
    cache_dir = cache_dir or default_cache_dir()
    if not cache_dir.is_dir():
        return []
    result = []
    for d in cache_dir.iterdir():
        if d.is_dir():
            size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            result.append((d.name, size))
    return result


def clear_cache(cache_dir: Optional[Path] = None) -> None:
    shutil.rmtree(cache_dir or default_cache_dir(), ignore_errors=True)


def is_cached(fw: IpswInfo, cache_dir: Optional[Path] = None) -> bool:
    """Есть ли уже распакованная система для этой прошивки — тогда повторная прошивка быстрее."""
    if not fw.os_needs_extraction:
        return True
    cache_dir = cache_dir or default_cache_dir()
    d = _extracted_dir(cache_dir, fw)
    return d.is_dir() and any(d.rglob("*"))


def run_flash(fw: IpswInfo, mode: Mode, device: DeviceState,
              on_progress: Callable[[ProgressEvent], None],
              on_log: Callable[[str], None],
              cache_dir: Optional[Path] = None,
              should_cancel: Callable[[], bool] = lambda: False,
              keep_cache: bool = False) -> None:
    """Блокирующий запуск (вызывать из фонового потока). Бросает FlashError при неудаче.

    keep_cache=True оставляет распакованную систему, чтобы следующая прошивка той же
    версии не тратила время на распаковку (быстрый режим). Стоит места на диске.
    """
    cache_dir = cache_dir or choose_cache_dir(fw)
    cache_dir.mkdir(parents=True, exist_ok=True)
    if is_cached(fw, cache_dir):
        on_log(tr("Прошивка уже распакована в кэше — шаг распаковки пропускается.",
                  "Firmware is already extracted in the cache — skipping the extraction step."))
    cmd = build_command(fw, mode, cache_dir, device.ecid)
    on_log(tr("Запуск: ", "Running: ") + " ".join(cmd))
    log: list[str] = []
    env = dict(os.environ, PYTHONUNBUFFERED="1")

    with KeepAwake(), DiskKeepAlive(fw.path) as keepalive:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", bufsize=1, env=env, **_no_window())
        assert proc.stdout
        warned_lost = False
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            log.append(line)
            ev = parse_progress_line(line)
            if ev:
                on_progress(ev)
            else:
                on_log(line)
            if keepalive.lost and not warned_lost:
                warned_lost = True
                on_log(tr("ВНИМАНИЕ: диск с прошивкой не отвечает!",
                          "WARNING: the drive with the firmware is not responding!"))
            if should_cancel():
                # Прерывать можно только до записи — иначе телефон останется в Recovery.
                proc.terminate()
                raise FlashError(tr("Отменено пользователем. ", "Cancelled by the user. ") + recovery_hint())
        code = proc.wait()

    if not keep_cache:
        # Удаляем распакованную систему: место на слабых ПК дорого.
        shutil.rmtree(_extracted_dir(cache_dir, fw), ignore_errors=True)

    if code != 0:
        hint = explain_failure(log)
        if keepalive.lost:
            hint = tr("Пропал доступ к диску с прошивкой (отключился внешний диск?). ",
                      "Lost access to the drive with the firmware (external drive disconnected?). ") + hint
        raise FlashError(f"{hint}\n{recovery_hint()}")


# ---------- прошивка нескольких телефонов сразу ----------

MultiEvent = Callable[[int, str, object], None]  # (ecid, kind, data): kind = progress|log|done|error|skip


def run_multi_flash(fw: IpswInfo, mode: Mode, devices: list[DeviceState], on_event: MultiEvent,
                    cache_dir: Optional[Path] = None, max_parallel: int = 2,
                    should_cancel: Callable[[], bool] = lambda: False,
                    extract_timeout: float = 1800.0) -> None:
    """Шьёт несколько телефонов параллельно одной прошивкой.

    Экономит время и диск: прошивка распаковывается один раз (общий кэш), первый телефон
    её распаковывает, остальные стартуют уже на готовом кэше. Одновременно работает не
    больше max_parallel телефонов — чтобы не перегрузить USB и процессор на слабом ПК.
    Каждый телефон адресуется по своему ECID (-i), поэтому процессы не мешают друг другу.
    """
    cache_dir = cache_dir or choose_cache_dir(fw)
    cache_dir.mkdir(parents=True, exist_ok=True)
    targets = [d for d in devices if not (d.product_type and not fw.fits(d.product_type)) and d.ecid]
    for d in devices:
        if d not in targets:
            on_event(d.ecid or 0, "skip",
                     tr("Прошивка не подходит для этой модели", "Firmware does not fit this model")
                     if d.product_type else tr("У телефона не определён ECID", "Phone has no detected ECID"))
    if not targets:
        return

    sem = threading.Semaphore(max(1, max_parallel))
    threads: list[threading.Thread] = []

    def worker(dev: DeviceState) -> None:
        with sem:
            if should_cancel():
                return
            try:
                run_flash(fw, mode, dev,
                          lambda ev, e=dev.ecid: on_event(e, "progress", ev),
                          lambda line, e=dev.ecid: on_event(e, "log", line),
                          cache_dir, should_cancel, keep_cache=True)
                on_event(dev.ecid, "done", None)
            except FlashError as err:
                on_event(dev.ecid, "error", str(err))
            except Exception as err:  # noqa: BLE001
                on_event(dev.ecid, "error", str(err))

    # первый телефон распаковывает прошивку; остальные ждут готового кэша
    first, rest = targets[0], targets[1:]
    t0 = threading.Thread(target=worker, args=(first,), daemon=True)
    t0.start()
    threads.append(t0)
    deadline = time.monotonic() + extract_timeout
    while rest and not is_cached(fw, cache_dir) and not should_cancel() and time.monotonic() < deadline:
        time.sleep(1.0)
    for dev in rest:
        if should_cancel():
            break
        t = threading.Thread(target=worker, args=(dev,), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join()


# ---------- прошивка с индивидуальным планом на каждый телефон ----------

# План на один телефон: (устройство, прошивка, режим). Режим None — пропустить.
FlashPlan = tuple[DeviceState, IpswInfo, Mode]


def run_flash_plans(plans: list[FlashPlan], on_event: MultiEvent,
                    max_parallel: int = 2, should_cancel: Callable[[], bool] = lambda: False,
                    extract_timeout: float = 1800.0) -> None:
    """Шьёт несколько телефонов, у каждого — своя прошивка и свой режим.

    Телефоны с одинаковой прошивкой делят общий кэш: первый её распаковывает,
    остальные той же версии стартуют на готовом кэше. Разные прошивки — разные
    кэши. Одновременно работает не больше max_parallel телефонов.
    """
    targets: list[FlashPlan] = []
    for dev, fw, mode in plans:
        if not dev.ecid:
            on_event(dev.ecid or 0, "skip", tr("У телефона не определён ECID", "Phone has no detected ECID"))
            continue
        if dev.product_type and not fw.fits(dev.product_type):
            on_event(dev.ecid, "skip", tr("Прошивка не подходит для этой модели",
                                          "Firmware does not fit this model"))
            continue
        targets.append((dev, fw, mode))
    if not targets:
        return

    sem = threading.Semaphore(max(1, max_parallel))
    caches: dict[str, Path] = {}

    def cache_for(fw: IpswInfo) -> Path:
        cd = caches.get(str(fw.path))
        if cd is None:
            cd = choose_cache_dir(fw)
            cd.mkdir(parents=True, exist_ok=True)
            caches[str(fw.path)] = cd
        return cd

    threads: list[threading.Thread] = []

    def worker(dev: DeviceState, fw: IpswInfo, mode: Mode) -> None:
        with sem:
            if should_cancel():
                return
            try:
                run_flash(fw, mode, dev,
                          lambda ev, e=dev.ecid: on_event(e, "progress", ev),
                          lambda line, e=dev.ecid: on_event(e, "log", line),
                          cache_for(fw), should_cancel, keep_cache=True)
                on_event(dev.ecid, "done", None)
            except Exception as err:  # noqa: BLE001  (FlashError и прочее — показываем текст)
                on_event(dev.ecid, "error", str(err))

    # По одной прошивке: первый телефон распаковывает, остальные ждут готового кэша.
    groups: dict[str, list[FlashPlan]] = {}
    for item in targets:
        groups.setdefault(str(item[1].path), []).append(item)

    rest: list[FlashPlan] = []
    for grp in groups.values():
        d0, f0, m0 = grp[0]
        t = threading.Thread(target=worker, args=(d0, f0, m0), daemon=True)
        t.start()
        threads.append(t)
        rest.extend(grp[1:])

    deadline = time.monotonic() + extract_timeout
    while rest and not should_cancel() and time.monotonic() < deadline:
        ready = [p for p in rest if is_cached(p[1], cache_for(p[1]))]
        for dev, fw, mode in ready:
            t = threading.Thread(target=worker, args=(dev, fw, mode), daemon=True)
            t.start()
            threads.append(t)
            rest.remove((dev, fw, mode))
        if rest:
            time.sleep(1.0)
    # Если кэш так и не готов (таймаут) — всё равно запускаем: распакуют сами.
    for dev, fw, mode in rest:
        if should_cancel():
            break
        t = threading.Thread(target=worker, args=(dev, fw, mode), daemon=True)
        t.start()
        threads.append(t)

    for t in threads:
        t.join()


# ---------- Recovery ----------

def enter_recovery() -> None:
    async def _go():
        from pymobiledevice3.lockdown import create_using_usbmux

        lockdown = await create_using_usbmux()
        try:
            await lockdown.enter_recovery()
        finally:
            await lockdown.close()

    try:
        asyncio.run(_go())
    except Exception as e:
        raise FlashError(tr(f"Не удалось перевести в Recovery: {e}",
                            f"Could not enter Recovery: {e}")) from e


def exit_recovery() -> None:
    tool = find_tool("irecovery")
    if not tool:
        raise FlashError(tr("Не найден irecovery (см. README).", "irecovery not found (see README)."))
    r = subprocess.run([tool, "-n"], capture_output=True, text=True, timeout=60, **_no_window())
    if r.returncode != 0:
        raise FlashError(tr("Не удалось вывести из Recovery: ", "Could not exit Recovery: ")
                         + (r.stderr or r.stdout).strip())


_DFU_GUIDE_RU = """\
РЕЖИМ RECOVERY (значок кабеля и компьютера на экране) — проще; подходит для прошивки.
Часто iFlasher переводит в него сам кнопкой «Войти в Recovery». Вручную:
  iPhone 8 и новее: быстро нажать «Громкость +», потом «Громкость −»,
    затем зажать боковую кнопку, пока не появится экран подключения к компьютеру.
  iPhone 7 / 7 Plus: зажать боковую кнопку и «Громкость −», пока не появится этот экран.
  iPhone 6s и старее (с кнопкой «Домой»): зажать «Домой» и верхнюю/боковую кнопку.
Выйти из Recovery без прошивки — кнопка «Выйти из Recovery» в программе.

РЕЖИМ DFU (экран полностью ЧЁРНЫЙ) — для сложных случаев, когда Recovery не помогает.
Главное — точный тайминг; если появилось яблоко или экран подключения, начните заново.

  iPhone 8 и новее:
    1. Подключите к компьютеру.
    2. Быстро нажмите и отпустите «Громкость +», затем «Громкость −».
    3. Зажмите боковую кнопку на 10 секунд (экран погаснет).
    4. Не отпуская боковую, зажмите «Громкость −» на 5 секунд.
    5. Отпустите боковую, держите «Громкость −» ещё 10 секунд.
    Экран должен остаться ЧЁРНЫМ.

  iPhone 7 / 7 Plus:
    1. Подключите к компьютеру.
    2. Зажмите боковую кнопку и «Громкость −» вместе на 8 секунд.
    3. Отпустите боковую, держите «Громкость −» ещё 10 секунд.

  iPhone 6s / SE (1-го поколения) и старее (с кнопкой «Домой»):
    1. Подключите к компьютеру.
    2. Зажмите «Домой» и верхнюю/боковую кнопку вместе на 8 секунд.
    3. Отпустите верхнюю/боковую, держите «Домой» ещё 8 секунд.

Выйти из DFU: зажмите кнопки как при обычной перезагрузке, пока не появится яблоко.
"""

_DFU_GUIDE_EN = """\
RECOVERY MODE (cable-and-computer icon on screen) — the easier one; fine for flashing.
iFlasher often enters it for you with \u00abEnter Recovery\u00bb. Manually:
  iPhone 8 and later: quickly press Volume Up, then Volume Down,
    then hold the side button until the connect-to-computer screen appears.
  iPhone 7 / 7 Plus: hold the side button and Volume Down until that screen appears.
  iPhone 6s and earlier (with a Home button): hold Home and the top/side button.
To leave Recovery without flashing, use \u00abExit Recovery\u00bb in the app.

DFU MODE (screen fully BLACK) — for hard cases when Recovery isn't enough.
Timing is everything; if the Apple logo or the connect screen appears, start over.

  iPhone 8 and later:
    1. Connect it to the computer.
    2. Quickly press and release Volume Up, then Volume Down.
    3. Hold the side button for 10 seconds (the screen goes dark).
    4. Keeping the side button held, also hold Volume Down for 5 seconds.
    5. Release the side button, keep holding Volume Down for another 10 seconds.
    The screen must stay BLACK.

  iPhone 7 / 7 Plus:
    1. Connect it to the computer.
    2. Hold the side button and Volume Down together for 8 seconds.
    3. Release the side button, keep holding Volume Down for another 10 seconds.

  iPhone 6s / SE (1st gen) and earlier (with a Home button):
    1. Connect it to the computer.
    2. Hold Home and the top/side button together for 8 seconds.
    3. Release the top/side button, keep holding Home for another 8 seconds.

To leave DFU: hold the buttons as for a normal restart until the Apple logo appears.
"""


def dfu_guide() -> str:
    return tr(_DFU_GUIDE_RU, _DFU_GUIDE_EN)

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
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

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


async def _normal_mode_state() -> Optional[DeviceState]:
    try:
        from pymobiledevice3.lockdown import create_using_usbmux
    except ImportError:
        return None
    try:
        lockdown = await create_using_usbmux()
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
        p.errors.append("Не найден idevicerestore. Положите его в папку bin рядом с программой "
                        "(см. README).")

    if device.product_type and not fw.fits(device.product_type):
        p.errors.append(f"Прошивка {fw.version} не подходит для {device.product_type}.")

    if mode is Mode.UPDATE:
        if not fw.supports_update:
            # idevicerestore в этом случае молча сделал бы полный сброс!
            p.errors.append("В этой прошивке нет сценария обновления с сохранением данных. "
                            "Возможно только восстановление со сбросом.")
        if device.ios_version and version_tuple(fw.version) < version_tuple(device.ios_version):
            p.errors.append(f"На телефоне iOS {device.ios_version}, а прошивка {fw.version} — старее. "
                            "Откат с сохранением данных приводит к потере данных, поэтому запрещён.")
        if device.mode != "Normal":
            p.warnings.append(f"Телефон в режиме {device.mode}. Обновление попробует сохранить данные, "
                              "но если система повреждена, может понадобиться восстановление.")
        if device.battery_level is not None and device.battery_level < MIN_BATTERY_UPDATE:
            p.errors.append(f"Заряд {device.battery_level}%. Подключите зарядку и дождитесь "
                            f"хотя бы {MIN_BATTERY_UPDATE}%.")
        p.warnings.append("Перед обновлением рекомендуется сделать резервную копию.")
    else:
        p.warnings.append("ВСЕ ДАННЫЕ НА ТЕЛЕФОНЕ БУДУТ УДАЛЕНЫ. Для входа после сброса понадобится "
                          "пароль Apple ID владельца (блокировка активации).")

    if signed_builds is not None and fw.build not in signed_builds:
        p.errors.append(f"Apple больше не подписывает iOS {fw.version} ({fw.build}) — установить её нельзя.")
    elif signed_builds is None:
        p.warnings.append("Нет интернета для проверки подписи. Если Apple не подписывает эту версию, "
                          "прошивка остановится с ошибкой, телефон останется в Recovery.")

    if not fw.path.exists():
        p.errors.append("Файл прошивки недоступен — внешний диск отключён?")
    else:
        p.warnings.extend(library_warnings(fw.path.parent, need_write=False))

    if fw.os_needs_extraction:
        need = fw.os_size + SPARE_BYTES
        free = volume_info(cache_dir).free_bytes
        if free < need:
            p.errors.append(f"Мало места для временных файлов ({cache_dir}): нужно {human_size(need)}, "
                            f"свободно {human_size(free)}.")
    return p


# ---------- запуск ----------

STEP_NAMES = {
    0: "Поиск устройства", 1: "Подготовка", 2: "Передача системы", 3: "Проверка системы",
    4: "Запись прошивки", 5: "Прошивка модема", 6: "Обновление компонентов", 7: "Загрузка образов",
}
# Доли шагов в общей полосе прогресса (примерно по времени).
STEP_WEIGHTS = {0: 3, 1: 7, 2: 45, 3: 20, 4: 15, 5: 7, 6: 3}

_PROGRESS_RE = re.compile(r"^progress:\s+(\d+)\s+([0-9.]+)")

ERROR_HINTS = [
    ("Unable to discover device mode", "Телефон не найден. Проверьте кабель и порт (лучше задний USB, без хаба)."),
    ("Unable to get SHSH blobs", "Apple отказалась подписать прошивку: версия больше не подписывается "
                                 "или нет связи с серверами Apple."),
    ("Unable to extract filesystem", "Не удалось распаковать систему: мало места на диске или файл повреждён."),
    ("Unable to send", "Связь с телефоном оборвалась. Смените кабель или порт и повторите."),
    ("Unable to connect", "Связь с телефоном оборвалась. Смените кабель или порт и повторите."),
]


@dataclass
class ProgressEvent:
    step: int
    step_name: str
    step_fraction: float
    overall: float  # 0..1


def overall_progress(step: int, fraction: float) -> float:
    total = sum(STEP_WEIGHTS.values())
    done = sum(w for s, w in STEP_WEIGHTS.items() if s < step)
    return min(1.0, (done + STEP_WEIGHTS.get(step, 0) * max(0.0, min(fraction, 1.0))) / total)


def parse_progress_line(line: str) -> Optional[ProgressEvent]:
    m = _PROGRESS_RE.match(line.strip())
    if not m:
        return None
    step, frac = int(m.group(1)), float(m.group(2))
    return ProgressEvent(step, STEP_NAMES.get(step, f"Шаг {step}"), frac, overall_progress(step, frac))


def explain_failure(log_lines: list[str]) -> str:
    text = "\n".join(log_lines[-200:])
    for needle, hint in ERROR_HINTS:
        if needle in text:
            return hint
    return "Прошивка завершилась с ошибкой. Подробности — в журнале."


RECOVERY_HINT = ("Если телефон остался в режиме Recovery (на экране кабель и компьютер), "
                 "нажмите «Выйти из Recovery» или повторите прошивку.")


def build_command(fw: IpswInfo, mode: Mode, cache_dir: Path, ecid: Optional[int] = None,
                  log_file: Optional[Path] = None) -> list[str]:
    tool = find_tool("idevicerestore")
    if not tool:
        raise FlashError("Не найден idevicerestore")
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
        on_log("Прошивка уже распакована в кэше — шаг распаковки пропускается.")
    cmd = build_command(fw, mode, cache_dir, device.ecid)
    on_log("Запуск: " + " ".join(cmd))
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
                on_log("ВНИМАНИЕ: диск с прошивкой не отвечает!")
            if should_cancel():
                # Прерывать можно только до записи — иначе телефон останется в Recovery.
                proc.terminate()
                raise FlashError("Отменено пользователем. " + RECOVERY_HINT)
        code = proc.wait()

    if not keep_cache:
        # Удаляем распакованную систему: место на слабых ПК дорого.
        shutil.rmtree(_extracted_dir(cache_dir, fw), ignore_errors=True)

    if code != 0:
        hint = explain_failure(log)
        if keepalive.lost:
            hint = "Пропал доступ к диску с прошивкой (отключился внешний диск?). " + hint
        raise FlashError(f"{hint}\n{RECOVERY_HINT}")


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
        raise FlashError(f"Не удалось перевести в Recovery: {e}") from e


def exit_recovery() -> None:
    tool = find_tool("irecovery")
    if not tool:
        raise FlashError("Не найден irecovery (см. README).")
    r = subprocess.run([tool, "-n"], capture_output=True, text=True, timeout=60, **_no_window())
    if r.returncode != 0:
        raise FlashError("Не удалось вывести из Recovery: " + (r.stderr or r.stdout).strip())


DFU_GUIDE = """\
Как ввести iPhone в режим DFU (если телефон не определяется даже в Recovery):

iPhone 8 и новее:
  1. Подключите к компьютеру.
  2. Быстро нажмите и отпустите «Громкость +», затем «Громкость −».
  3. Зажмите боковую кнопку на 10 секунд (экран погаснет).
  4. Не отпуская боковую, зажмите «Громкость −» на 5 секунд.
  5. Отпустите боковую, держите «Громкость −» ещё 10 секунд.
  Экран должен остаться ЧЁРНЫМ. Если появилось яблоко — начните заново.

iPhone 7 / 7 Plus:
  1. Подключите к компьютеру.
  2. Зажмите боковую кнопку и «Громкость −» вместе на 8 секунд.
  3. Отпустите боковую, держите «Громкость −» ещё 10 секунд.
  Экран должен остаться ЧЁРНЫМ.
"""

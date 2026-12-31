"""Графический интерфейс: плотная раскладка в духе 3uTools — верхние вкладки,
панель устройства и таблицы. На CustomTkinter, лёгкий для слабых ПК.

Двуязычный (RU/EN): строки обёрнуты в tr("рус", "eng"); при смене языка
интерфейс пересобирается заново."""
from __future__ import annotations

import json
import math
import os
import platform
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable, Optional

import customtkinter as ctk

try:  # перетаскивание файлов — необязательная зависимость
    from tkinterdnd2 import DND_FILES, TkinterDnD
    HAVE_DND = True
except Exception:  # noqa: BLE001 — без tkdnd просто нет drag&drop
    DND_FILES = None
    TkinterDnD = None
    HAVE_DND = False

from iflasher import __version__
from iflasher import icons as _icons

try:  # Pillow для «прорисованной» медузы (сглаживание, мягкий блик)
    from PIL import Image as _PILImage, ImageDraw as _PILDraw, ImageFilter as _PILFilter, ImageTk as _PILImageTk
    _HAVE_JELLY_PIL = bool(_icons.HAVE_PIL)
except Exception:  # noqa: BLE001
    _HAVE_JELLY_PIL = False
from iflasher.battery import (BatteryReport, Finding, HEALTH_MISMATCH_THRESHOLD, Level, PairingState,
                              battery_profile, calibration_guide, compare_replacement, pairing_state,
                              repair_guide, replacement_guide)
from iflasher import history
from iflasher import errlog
from iflasher.i18n import get_lang, set_lang, tr
from iflasher.ipsw import IpswError, IpswInfo, for_device, inspect_ipsw, scan_library, version_tuple
from iflasher.catalog import fetch_firmwares, latest_signed
from iflasher.download import Cancelled
from iflasher.models import IPHONE_NAMES, model_name, phone_art_id, phone_asset_id
from iflasher.restore import (DeviceState, Mode, ProgressEvent, cached_firmwares, choose_cache_dir,
                              clear_cache, detect_device, dfu_guide, driver_status, enter_recovery,
                              exit_recovery, find_tool, is_cached, list_devices, preflight, run_flash,
                              run_flash_plans)
from iflasher.storage import human_size, library_warnings
from iflasher.update import (ISSUES_NEW, RELEASES_PAGE, UpdateError, UpdateInfo, can_self_update, check_for_update,
                             install_update)

CONFIG = Path.home() / ".iflasher.json"


def asset_path(name: str) -> str:
    """Путь к файлу из iflasher/assets — работает и в dev, и в собранном приложении."""
    here = Path(__file__).resolve().parent / "assets" / name
    if here.exists():
        return str(here)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return str(Path(meipass) / "iflasher" / "assets" / name)
    return str(here)


def about_intro() -> str:
    return tr(
        "Утилита для обслуживания iPhone: прошивка iOS (обновление с сохранением данных "
        "и восстановление со сбросом), прошивка нескольких телефонов сразу, Recovery/DFU, "
        "диагностика и замена аккумулятора. Для Windows и Mac.\n\n"
        "Прошивку выполняют открытые утилиты проекта libimobiledevice "
        "(idevicerestore, irecovery).",
        "A utility for iPhone servicing: iOS flashing (update keeping data and restore with "
        "erase), flashing several phones at once, Recovery/DFU, battery diagnostics and "
        "replacement. For Windows and Mac.\n\n"
        "Flashing is performed by the open-source libimobiledevice tools "
        "(idevicerestore, irecovery).")


def about_legal() -> str:
    return tr("iFlasher — независимый проект, не связан с Apple Inc. "
              "iPhone и iOS — товарные знаки Apple Inc.",
              "iFlasher is an independent project, not affiliated with Apple Inc. "
              "iPhone and iOS are trademarks of Apple Inc.")


# Другие проекты автора: (название, подзаголовок RU, подзаголовок EN, ссылка)
OTHER_PROJECTS = [
    ("iActivator",
     "Активация и обслуживание iPhone",
     "iPhone activation & servicing",
     "https://github.com/mr1garik/iActivator",
     "proj_iactivator.png"),
    ("iOS Panic Reader",
     "Чтение и разбор panic-логов iOS",
     "Read & decode iOS panic logs",
     "https://github.com/mr1garik/ios-panic-reader",
     "proj_panicreader.png"),
]


# ---------- оформление: тёплая «бумажная» палитра с оранжевым акцентом (как в iActivator) ----------
BG = ("#F4F1EC", "#17130F")               # фон чуть теплее/глубже — белые карточки заметнее
SIDEBAR = ("#ECE6DD", "#201B16")
CARD = ("#FFFFFF", "#28231E")             # карточка в тёмной теме чуть светлее — отделяется от фона
BORDER = ("#DCD1C0", "#423931")            # контур чётче — карточки не сливаются с фоном
SHADOW = ("#D2C4B0", "#000000")            # тень глубже — карточки заметнее приподняты
DIVIDER = ("#D9CDBB", "#453B33")           # разделитель на карточке — заметнее BORDER
TEXT = ("#211C18", "#F3EEE9")
MUTED = ("#5F574F", "#A69B90")            # вторичный текст, контрастнее для читаемости
ACCENT = ("#E06231", "#F4784A")           # тёплый оранжевый — акцент
ACCENT_HOVER = ("#B84F22", "#F98A5E")
ACCENT_TEXT = ("#FFFFFF", "#FFFFFF")
ACCENT_SOFT = ("#F4E9E2", "#452E24")      # мягкий персиковый для выделения
DANGER = ("#C9372E", "#FF6B5E")
DANGER_SOFT = ("#F7E4E2", "#2E1D1B")
HOVER = ("#F3EFE9", "#2E2823")
STRIPE = ("#EFEAE3", "#221D19")           # фон чётных строк таблицы

BADGE = {
    "ok": (("#E7F1EA", "#1E2B22"), ("#1A8F4C", "#30D158")),
    "warn": (("#F6ECDB", "#2C2416"), ("#B26A00", "#FF9F0A")),
    "bad": (("#F7E4E2", "#2E1D1B"), ("#C9372E", "#FF6B5E")),
    "info": (("#EFEAE3", "#2E2823"), ("#8C8178", "#A69B90")),
    "accent": (ACCENT_SOFT, ACCENT),
}
LEVEL_BADGE = {Level.OK: "ok", Level.INFO: "info", Level.WARNING: "warn", Level.PROBLEM: "bad"}


# ---------- анимация: только осмысленная (статус, загрузка, появление, прогресс) ----------
def _resolve(color) -> str:
    """Берёт из пары (светлая, тёмная) цвет под текущую тему."""
    if isinstance(color, (tuple, list)):
        return color[1] if ctk.get_appearance_mode() == "Dark" else color[0]
    return color


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = _resolve(hex_color).lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _pair(color) -> tuple[str, str]:
    """Пара (светлый, тёмный) hex из токена-пары или одиночного цвета."""
    if isinstance(color, (tuple, list)):
        return color[0], color[1]
    return color, color


def _mix(a, b, t: float) -> str:
    """Смешивает два цвета (t=0 → a, t=1 → b) и возвращает hex под текущую тему."""
    ar, ag, ab = _rgb(a)
    br, bg_, bb = _rgb(b)
    t = max(0.0, min(1.0, t))
    return f"#{round(ar + (br - ar) * t):02x}{round(ag + (bg_ - ag) * t):02x}{round(ab + (bb - ab) * t):02x}"


def ease_out(t: float) -> float:
    """Плавное замедление к концу (ease-out cubic) — естественно для появления."""
    return 1 - (1 - t) ** 3


# Глобальный тумблер «уменьшить движение»: когда включён, все твины
# мгновенно прыгают к финалу (App держит его в актуальном состоянии).
REDUCE_MOTION = False

# Пауза непрерывных анимаций (медуза), когда окно свёрнуто/неактивно —
# чтобы не грузить слабые ПК вхолостую.
ANIM_PAUSED = False


def set_reduce_motion(on: bool) -> None:
    global REDUCE_MOTION
    REDUCE_MOTION = bool(on)


def set_anim_paused(on: bool) -> None:
    global ANIM_PAUSED
    ANIM_PAUSED = bool(on)


def tween(widget, ms: int, apply, *, done=None, ease=ease_out) -> None:
    """Прокручивает значение 0→1 за ms миллисекунд, вызывая apply(p) на каждом кадре.

    Прерываемо: достаточно перестать планировать новый кадр (виджет исчез — стоп).
    ~60 кадров/с, щадяще для слабых ПК.
    """
    if REDUCE_MOTION:
        try:
            apply(1.0)
        finally:
            if done:
                done()
        return
    start = time.perf_counter()

    def frame():
        try:
            if not widget.winfo_exists():
                return
        except tk.TclError:
            return
        p = min(1.0, (time.perf_counter() - start) * 1000.0 / ms)
        apply(ease(p))
        if p < 1.0:
            widget.after(16, frame)
        elif done:
            done()

    frame()


def ease_bar(bar, target: float, ms: int = 240) -> None:
    """Плавно подводит CTkProgressBar к цели, чтобы шкала не прыгала между шагами.

    Прерываемо: новый вызов перехватывает управление у предыдущего.
    """
    try:
        cur = bar.get()
    except Exception:
        cur = 0.0
    target = max(0.0, min(1.0, target))
    if abs(target - cur) < 0.004:
        bar.set(target)
        return
    token = object()
    bar._anim_tok = token

    def apply(p):
        if getattr(bar, "_anim_tok", None) is not token:
            return  # перехвачено более свежим вызовом
        bar.set(cur + (target - cur) * p)

    tween(bar, ms, apply)


def reveal(card, top: int, bottom: int = 0, drop: int = 16, ms: int = 220) -> None:
    """Карточка мягко «оседает» на место при появлении (сверху вниз).

    Нечастое событие (старт прошивки/загрузки) — уместный переход, не мешает скорости.
    """
    card.grid_configure(pady=(top + drop, bottom))
    tween(card, ms, lambda p: card.grid_configure(pady=(round(top + drop * (1 - p)), bottom)))


def ease_pct(label, cur: float, target: float, ms: int = 240) -> None:
    """Плавно «докручивает» число процентов, чтобы оно не прыгало рывком. Прерываемо."""
    if abs(target - cur) < 0.5:
        label.configure(text=f"{round(target)}%")
        return
    token = object()
    label._pct_tok = token

    def apply(p):
        if getattr(label, "_pct_tok", None) is not token:
            return
        label.configure(text=f"{round(cur + (target - cur) * p)}%")

    tween(label, ms, apply)


def tint(widget, bg_from, bg_to, bd_from, bd_to, ms: int = 130) -> None:
    """Плавно перекрашивает фон и рамку карточки (для hover/нажатия). Прерываемо."""
    token = object()
    widget._tint_tok = token

    def apply(p):
        if getattr(widget, "_tint_tok", None) is not token:
            return
        try:
            widget.configure(fg_color=_mix(bg_from, bg_to, p), border_color=_mix(bd_from, bd_to, p))
        except tk.TclError:
            return

    tween(widget, ms, apply, ease=lambda t: t)


def press_pulse(widget, settle_bg, border=None) -> None:
    """Короткий отклик на нажатие: вспышка насыщенности и возврат к settle_bg."""
    bd = border or ACCENT
    tint(widget, _mix(settle_bg, ACCENT, 0.22), settle_bg, bd, bd, ms=200)


_NUM_RE = re.compile(r"^(\d+(?:\.\d+)?)(.*)$")


def _split_num(v: str):
    """Разбить «82%», «128 ГБ», «17.6» на (число, суффикс, знаков_после_точки) или None."""
    if not isinstance(v, str):
        return None
    m = _NUM_RE.match(v.strip())
    if not m:
        return None
    numtxt, suf = m.group(1), m.group(2)
    dec = len(numtxt.split(".")[1]) if "." in numtxt else 0
    return float(numtxt), suf, dec


class Spinner(ctk.CTkCanvas):
    """Крутящаяся дуга — честный индикатор ожидания вместо статичного «Загрузка…»."""

    def __init__(self, master, size: int = 16, color=ACCENT, bg=CARD) -> None:
        self._bg = bg
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0)
        self.size, self.color = size, color
        self._angle = 0
        self._run = False
        self._sync_bg()

    def _sync_bg(self) -> None:
        try:
            self.configure(bg=_resolve(self._bg))
        except tk.TclError:
            pass

    def set_bg(self, bg) -> None:
        self._bg = bg
        self._sync_bg()

    def start(self) -> None:
        if self._run:
            return
        self._run = True
        self._spin()

    def stop(self) -> None:
        self._run = False
        self.delete("all")

    def _spin(self) -> None:
        if not self._run:
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._sync_bg()
        self.delete("all")
        p = 2
        self.create_arc(p, p, self.size - p, self.size - p, start=self._angle, extent=270,
                        style="arc", outline=_resolve(self.color), width=2)
        self._angle = (self._angle - 20) % 360
        self.after(28, self._spin)


class JellyfishVisual(ctk.CTkCanvas):
    """Медуза-маскот: пульсирующий купол + волнистые щупальца.

    Ритм «плавания» зависит от «энергии» (0..1): чем выше — тем быстрее и
    размашистее. Энергия затухает к спокойному базовому уровню, а bump() её
    подкидывает — поэтому на активных событиях прошивки медуза ускоряется, а
    на паузах затихает. Уважает режим «Уменьшить движение» (рисуется статично).
    """

    def __init__(self, master, size: int = 48, color=ACCENT, bg=ACCENT_SOFT) -> None:
        self._bg = bg
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0)
        self.size = size
        self.color = color
        self._phase = 0.0
        self._energy = 0.18        # текущая «энергия» (скорость пульса)
        self._base = 0.18          # спокойный базовый уровень
        self._run = False
        self._mood = "swim"        # цель: swim | ok (успех) | bad (ошибка)
        self._mood_t = 0.0         # 0..1 — насколько «проявлено» настроение (для плавных переходов)
        self._fade_kind = None     # какое настроение показываем во время перехода (ok/bad)
        self._hop = 0.0            # затухающий «подскок» радости
        self._photo = None         # ссылка на кадр PIL (чтобы не собрал GC)
        self._sync_bg()

    def _sync_bg(self) -> None:
        try:
            self.configure(bg=_resolve(self._bg))
        except tk.TclError:
            pass

    def set_bg(self, bg) -> None:
        self._bg = bg
        self._sync_bg()

    def bump(self, amount: float = 0.4) -> None:
        """Подкинуть энергии — медуза ускоряется (вызывать на событиях прогресса)."""
        self._energy = min(1.0, self._energy + amount)

    def set_calm(self, calm: float) -> None:
        """Базовый ритм покоя: 0 — почти замирает, 1 — бодро плавает."""
        self._base = max(0.05, min(1.0, calm))

    def celebrate(self) -> None:
        """Успех: медуза радостно подскакивает и бодро плавает (плавно зеленеет)."""
        self._mood = "ok"
        self._fade_kind = "ok"
        self._energy = 1.0
        self._base = 0.5
        self._hop = 1.0
        if not self._run:
            self.start()
        elif REDUCE_MOTION:          # без анимации — проявить сразу
            self._mood_t = 1.0
            self._draw()

    def droop(self) -> None:
        """Ошибка: медуза плавно поникает — щупальца обвисают, ритм затихает."""
        self._mood = "bad"
        self._fade_kind = "bad"
        self._energy = 0.0
        self._base = 0.06
        self._hop = 0.0
        if not self._run:
            self.start()
        elif REDUCE_MOTION:
            self._mood_t = 1.0
            self._draw()

    def reset_mood(self) -> None:
        # возврат к обычному виду — цвет/форма плавно «стекают» обратно (_fade_kind
        # сохраняем до конца перехода, его снимет _tick)
        self._mood = "swim"
        self._hop = 0.0
        if REDUCE_MOTION:
            self._mood_t = 0.0
            self._fade_kind = None

    def start(self) -> None:
        if self._run:
            return
        self._run = True
        if REDUCE_MOTION:
            self._draw()          # статичный кадр, без цикла
            return
        self._tick()

    def stop(self) -> None:
        self._run = False
        self.delete("all")

    def _tick(self) -> None:
        if not self._run:
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if ANIM_PAUSED:            # окно свёрнуто/неактивно — спим, не рисуя
            self.after(250, self._tick)
            return
        # энергия тянется к базовому уровню (затухание)
        self._energy += (self._base - self._energy) * 0.04
        self._hop *= 0.90          # «подскок» радости плавно гаснет
        # плавный переход в настроение и обратно
        target_t = 0.0 if self._mood == "swim" else 1.0
        self._mood_t += (target_t - self._mood_t) * 0.12
        if self._mood == "swim" and self._mood_t < 0.02:
            self._mood_t = 0.0
            self._fade_kind = None
        bad_t = self._mood_t if self._fade_kind == "bad" else 0.0
        speed_fast = 0.10 + 0.55 * self._energy
        speed_slow = 0.05 + 0.08 * self._energy
        speed = speed_fast * (1 - bad_t) + speed_slow * bad_t
        self._phase += speed
        self._draw()
        self.after(40 if _HAVE_JELLY_PIL else 33, self._tick)

    def _draw(self) -> None:
        if _HAVE_JELLY_PIL:
            try:
                self._draw_pil()
                return
            except Exception:  # noqa: BLE001 — откат на векторную отрисовку
                pass
        self._draw_vector()

    # --- параметры «настроения» с плавным переходом (общие для вектора и PIL) ---
    def _mood_params(self):
        mt = self._mood_t
        kind = self._fade_kind
        swim = _resolve(self.color)
        soft0, bright0 = "#F0A98C", "#FDE7DA"
        if kind == "ok":                          # успех — плавно зеленеет
            col = _mix(swim, _resolve(("#2CA866", "#52C98A")), mt)
            soft = _mix(soft0, "#8ED4AC", mt)
            bright = _mix(bright0, "#E4F5EC", mt)
        elif kind == "bad":                        # ошибка — плавно тускнеет
            col = _mix(swim, _resolve(("#C06B55", "#D08A76")), mt)
            soft = _mix(soft0, "#D2A594", mt)
            bright = _mix(bright0, "#EFD8CD", mt)
        else:
            col, soft, bright = swim, soft0, bright0
        bad_t = mt if kind == "bad" else 0.0
        return col, soft, bright, bad_t

    def _draw_vector(self) -> None:
        self._sync_bg()
        self.delete("all")
        S = self.size
        cx = S / 2
        e = self._energy
        ph = self._phase
        col, gloss_soft, gloss_bright, bad_t = self._mood_params()
        pulse = math.sin(ph) * (1 - 0.70 * bad_t)      # при ошибке еле «дышит»
        # горизонтальный дрейф — чуть сильнее при высокой энергии
        drift = math.sin(ph * 0.33) * S * (0.04 + 0.06 * e) * (1 - 0.70 * bad_t)
        cx = cx + drift
        # реактивный ход гаснет к ошибке; плюс лёгкое медленное покачивание
        swim_full = -math.cos(ph) * S * 0.04 + math.sin(ph * 0.5) * S * 0.02
        swim_calm = math.sin(ph * 0.5) * S * 0.01
        swim = swim_full * (1 - bad_t) + swim_calm * bad_t
        hop_lift = -self._hop * S * 0.18           # «подскок» радости вверх
        sink = S * 0.05 * bad_t                     # поникла — плавно опускается
        base_w = S * 0.56
        base_h = S * 0.40
        w = base_w * (1 + 0.11 * pulse)           # толчок: уже+выше -> шире+ниже
        h = base_h * (1 - 0.11 * pulse)
        dome_top = S * 0.17 + swim + hop_lift + sink
        bell_bottom = dome_top + h
        # купол (верхняя половина эллипса)
        self.create_arc(cx - w / 2, dome_top, cx + w / 2, dome_top + 2 * h,
                        start=0, extent=180, style="chord", fill=col, outline=col)
        # глянцевый блик «гуляет» по куполу — будто свет играет на желе
        gph = ph * 0.6
        gx = math.sin(gph) * w * 0.07
        gy = math.cos(gph * 0.9) * h * 0.08
        gcx, gcy = cx - w * 0.15 + gx, dome_top + h * 0.46 + gy
        gw, gh = w * 0.24, h * 0.62
        self.create_oval(gcx - gw / 2, gcy - gh / 2, gcx + gw / 2, gcy + gh / 2,
                         fill=gloss_soft, outline=gloss_soft)
        iw, ih = gw * 0.52, gh * 0.60
        icx, icy = gcx - gw * 0.08, gcy - gh * 0.14
        self.create_oval(icx - iw / 2, icy - ih / 2, icx + iw / 2, icy + ih / 2,
                         fill=gloss_bright, outline=gloss_bright)
        # искорка мерцает и слегка смещается — отдельная «жизнь»
        tw = 0.30 + 0.70 * abs(math.sin(ph * 1.2 + 0.7))
        sr = max(0.8, w * 0.05 * tw)
        scx = cx + w * 0.10 + math.sin(gph + 1.0) * w * 0.05
        scy = dome_top + h * 0.26 + math.cos(gph) * h * 0.06
        self.create_oval(scx - sr, scy - sr, scx + sr, scy + sr,
                         fill=gloss_bright, outline=gloss_bright)
        # оборка-кромка купола (4 фестона)
        frill_r = w / 8
        for k in range(4):
            fx = cx - w / 2 + frill_r * (2 * k + 1)
            self.create_arc(fx - frill_r, bell_bottom - frill_r,
                            fx + frill_r, bell_bottom + frill_r,
                            start=180, extent=180, style="chord", fill=col, outline=col)
        # щупальца тянутся за телом (lean против дрейфа — как в воде)
        lean = -drift * 0.7 * (1 - bad_t)
        amp = S * (0.03 + 0.08 * e) * (1 - 0.90 * bad_t)   # к ошибке — почти без волны
        length_k = 1.0 + 0.20 * bad_t                       # и чуть длиннее/прямее
        lw = max(2, int(S * 0.042))
        # длинные волнистые щупальца
        n = 7
        for i in range(n):
            bx = cx - w * 0.34 + i * (w * 0.68 / (n - 1))
            lag = i * 0.6
            length = S * (0.30 + 0.08 * math.sin(i * 1.7)) * length_k   # разная длина
            pts = []
            seg = 8
            for j in range(seg + 1):
                t = j / seg
                yy = bell_bottom - frill_r * 0.3 + t * length
                wave = (math.sin(ph * 1.1 + lag + t * 3.0) * 0.7
                        + math.sin(ph * 0.6 + lag * 1.3 + t * 1.7) * 0.3)
                xx = bx + wave * amp * t + lean * t
                pts.extend((xx, yy))
            self.create_line(*pts, smooth=True, width=lw, fill=col, capstyle="round")
        # пара коротких «оральных рук» по центру — чуть толще и живее
        for i in range(2):
            bx = cx + (i - 0.5) * w * 0.18
            pts = []
            for j in range(6):
                t = j / 5
                yy = bell_bottom + t * S * 0.40
                xx = bx + math.sin(ph * 1.3 + i * 1.6 + t * 2.4) * amp * 1.4 * t + lean * t
                pts.extend((xx, yy))
            self.create_line(*pts, smooth=True, width=max(2, lw), fill=col, capstyle="round")

    def _draw_pil(self) -> None:
        """Прорисованная медуза через Pillow: сглаживание, мягкое свечение-блик,
        сужающиеся щупальца. Кадр рисуется с запасом (supersampling) и ужимается."""
        S = self.size
        SS = 3 if S <= 140 else 2
        IS = S * SS
        e = self._energy
        ph = self._phase
        col, gloss_soft, gloss_bright, bad_t = self._mood_params()

        def h2(hx):
            hx = hx.lstrip("#")
            return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))

        def toward(rgb, tgt, t):
            return tuple(int(rgb[k] + (tgt[k] - rgb[k]) * t) for k in range(3))

        col_rgb = h2(col)
        cap_rgb = toward(col_rgb, (255, 255, 255), 0.16)
        rim_rgb = toward(col_rgb, (0, 0, 0), 0.16)

        bg = _resolve(self._bg)
        im = _PILImage.new("RGB", (IS, IS), h2(bg))
        d = _PILDraw.Draw(im, "RGBA")

        def box(x0, y0, x1, y1):
            return [x0 * SS, y0 * SS, x1 * SS, y1 * SS]

        cx = S / 2
        pulse = math.sin(ph) * (1 - 0.70 * bad_t)
        drift = math.sin(ph * 0.33) * S * (0.04 + 0.06 * e) * (1 - 0.70 * bad_t)
        cx += drift
        swim_full = -math.cos(ph) * S * 0.04 + math.sin(ph * 0.5) * S * 0.02
        swim_calm = math.sin(ph * 0.5) * S * 0.01
        swim = swim_full * (1 - bad_t) + swim_calm * bad_t
        hop_lift = -self._hop * S * 0.18
        sink = S * 0.05 * bad_t
        base_w, base_h = S * 0.56, S * 0.40
        w = base_w * (1 + 0.11 * pulse)
        h = base_h * (1 - 0.11 * pulse)
        dome_top = S * 0.17 + swim + hop_lift + sink
        bell_bottom = dome_top + h

        lean = -drift * 0.7 * (1 - bad_t)
        amp = S * (0.03 + 0.08 * e) * (1 - 0.90 * bad_t)
        length_k = 1.0 + 0.20 * bad_t
        lw = max(2.0, S * 0.045)

        def tentacle(bx, length, wave_fn, wbase, wtip):
            seg = 22
            prev = None
            for j in range(seg + 1):
                t = j / seg
                yy = bell_bottom - (w / 8) * 0.3 + t * length
                xx = bx + wave_fn(t)
                r = (wbase * (1 - t) + wtip * t) * SS
                d.ellipse([xx * SS - r, yy * SS - r, xx * SS + r, yy * SS + r], fill=col)
                if prev is not None:   # залить стык, чтобы линия была гладкой
                    px, py = prev
                    d.line([px * SS, py * SS, xx * SS, yy * SS], fill=col, width=int(2 * r))
                prev = (xx, yy)

        n = 7
        for i in range(n):
            bx = cx - w * 0.34 + i * (w * 0.68 / (n - 1))
            lag = i * 0.6
            length = S * (0.30 + 0.08 * math.sin(i * 1.7)) * length_k

            def wave(t, lag=lag):
                return (math.sin(ph * 1.1 + lag + t * 3.0) * 0.7
                        + math.sin(ph * 0.6 + lag * 1.3 + t * 1.7) * 0.3) * amp * t + lean * t
            tentacle(bx, length, wave, lw * 0.55, lw * 0.14)

        for i in range(2):
            bx = cx + (i - 0.5) * w * 0.18

            def wave(t, i=i):
                return math.sin(ph * 1.3 + i * 1.6 + t * 2.4) * amp * 1.4 * t + lean * t
            tentacle(bx, S * 0.40, wave, lw * 0.62, lw * 0.18)

        # купол + объём (светлее сверху, тень по нижней кромке)
        d.chord(box(cx - w / 2, dome_top, cx + w / 2, dome_top + 2 * h), 180, 360, fill=col)
        d.chord(box(cx - w * 0.40, dome_top + h * 0.05, cx + w * 0.40, dome_top + h * 1.5),
                180, 360, fill=(*cap_rgb, 150))
        d.arc(box(cx - w / 2, dome_top, cx + w / 2, dome_top + 2 * h), 150, 210,
              fill=(*rim_rgb, 170), width=max(1, int(lw * 0.5 * SS)))

        # оборка-кромка (4 фестона)
        fr = w / 8
        for k in range(4):
            fx = cx - w / 2 + fr * (2 * k + 1)
            d.pieslice(box(fx - fr, bell_bottom - fr, fx + fr, bell_bottom + fr), 0, 180, fill=col)

        # мягкое свечение-блик (отдельный слой с размытием) + искорка
        gl = _PILImage.new("RGBA", (IS, IS), (0, 0, 0, 0))
        gd = _PILDraw.Draw(gl)
        gph = ph * 0.6
        gx = math.sin(gph) * w * 0.07
        gy = math.cos(gph * 0.9) * h * 0.08
        gcx, gcy = cx - w * 0.15 + gx, dome_top + h * 0.46 + gy
        gw, gh = w * 0.24, h * 0.62
        gd.ellipse(box(gcx - gw / 2, gcy - gh / 2, gcx + gw / 2, gcy + gh / 2),
                   fill=(*h2(gloss_soft), 150))
        iw, ih = gw * 0.52, gh * 0.60
        icx, icy = gcx - gw * 0.08, gcy - gh * 0.14
        gd.ellipse(box(icx - iw / 2, icy - ih / 2, icx + iw / 2, icy + ih / 2),
                   fill=(*h2(gloss_bright), 220))
        gl = gl.filter(_PILFilter.GaussianBlur(SS * 1.6))
        im.paste(gl, (0, 0), gl)

        tw = 0.30 + 0.70 * abs(math.sin(ph * 1.2 + 0.7))
        sr = max(0.8, w * 0.05 * tw) * SS
        scx = (cx + w * 0.10 + math.sin(gph + 1.0) * w * 0.05) * SS
        scy = (dome_top + h * 0.26 + math.cos(gph) * h * 0.06) * SS
        d2 = _PILDraw.Draw(im)
        d2.ellipse([scx - sr, scy - sr, scx + sr, scy + sr], fill=h2(gloss_bright))

        im = im.resize((S, S), _PILImage.LANCZOS)
        self._photo = _PILImageTk.PhotoImage(im)
        self._sync_bg()
        self.delete("all")
        self.create_image(S / 2, S / 2, image=self._photo)


# ---------- сцена «Погружение Кусто» (фон экрана прошивки) ----------
_DIVE_TOP = (150, 206, 210)
_DIVE_BOT = (5, 17, 38)
_SA_ACC = (226, 99, 50)
_SA_DK = (168, 62, 26)
_SA_HI = (247, 163, 108)
_SA_YEL = (236, 178, 74)
_STEEL = (208, 212, 216)
_STEEL_DK = (150, 156, 162)
_DIVE_BASE_FULL = None   # кэш фоновой сцены (рисуется один раз)
_DIVE_SAUCER = None      # кэш спрайта блюдца: (PIL, cx, cy)


def _dive_lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


def _dive_vgrad(w, h, top, bot, power=1.0):
    col = _PILImage.new("RGB", (1, h))
    px = col.load()
    for y in range(h):
        px[0, y] = _dive_lerp(top, bot, (y / max(1, h - 1)) ** power)
    return col.resize((w, h))


def _dive_shape_grad(size, top, bot, drawshape):
    g = _dive_vgrad(size[0], size[1], top, bot).convert("RGBA")
    m = _PILImage.new("L", size, 0)
    drawshape(_PILDraw.Draw(m))
    g.putalpha(m)
    return g


def _dive_fish(img, cx, cy, flip, a=130, col=(70, 100, 120)):
    ov = _PILImage.new("RGBA", img.size, (0, 0, 0, 0))
    d = _PILDraw.Draw(ov)
    s = -1 if flip else 1
    bl = 11
    d.ellipse([cx - bl, cy - bl * 0.42, cx + bl, cy + bl * 0.42], fill=(*col, a))
    d.polygon([(cx - s * bl, cy), (cx - s * bl * 1.7, cy - bl * 0.55),
               (cx - s * bl * 1.7, cy + bl * 0.55)], fill=(*col, a))
    d.polygon([(cx + s * bl * 0.1, cy - bl * 0.3), (cx + s * bl * 0.4, cy - bl * 0.8),
               (cx + s * bl * 0.5, cy - bl * 0.3)], fill=(*col, a))
    ex0, ex1 = sorted([cx + s * bl * 0.45, cx + s * bl * 0.62])
    d.ellipse([ex0, cy - bl * 0.14, ex1, cy + bl * 0.03], fill=(240, 244, 248, a))
    return _PILImage.alpha_composite(img, ov)


def _dive_jelly(img, cx, cy):
    ov = _PILImage.new("RGBA", img.size, (0, 0, 0, 0))
    d = _PILDraw.Draw(ov)
    rx, ry = 17, 15
    dome = _dive_shape_grad((rx * 2, ry * 2 + 4), (255, 226, 214, 235), (226, 150, 122, 180),
                            lambda dd: dd.pieslice([0, 0, rx * 2, ry * 2], 180, 360, fill=235))
    ov.alpha_composite(dome, (cx - rx, cy - ry))
    d.arc([cx - rx + 2, cy - ry, cx + rx - 2, cy + ry - 2], 185, 355, fill=(255, 240, 232, 150), width=1)
    for k in range(6):
        tx = cx - rx + int((k + 0.5) / 6 * 2 * rx)
        pts = [(tx, cy)]
        for seg in range(1, 7):
            pts.append((tx + int(math.sin(k + seg * 0.5) * 2.6), cy + seg * 5))
        d.line(pts, fill=(240, 176, 156, 190), width=1, joint="curve")
    return _PILImage.alpha_composite(img, ov)


def _dive_calypso(img, sy):
    ov = _PILImage.new("RGBA", img.size, (0, 0, 0, 0))
    d = _PILDraw.Draw(ov)
    cx = int(img.size[0] * 0.52)
    y = sy
    hull = _dive_shape_grad((92, 16), (250, 250, 248), (214, 216, 218),
                            lambda dd: dd.polygon([(2, 0), (88, 0), (78, 13), (10, 13)], fill=255))
    ov.alpha_composite(hull, (cx - 46, y - 2))
    d.rectangle([cx - 46, y - 5, cx + 42, y - 2], fill=_SA_ACC)
    d.rounded_rectangle([cx - 24, y - 16, cx + 2, y - 5], 3, fill=(252, 252, 252))
    for ix in (-20, -13):
        d.rectangle([cx + ix, y - 13, cx + ix + 4, y - 9], fill=(198, 235, 246))
    d.line([(cx + 16, y - 5), (cx + 10, y - 28)], fill=_STEEL_DK, width=2)
    d.line([(cx + 28, y - 5), (cx + 10, y - 28)], fill=_STEEL_DK, width=2)
    d.line([(cx + 10, y - 28), (cx + 34, y - 10)], fill=_STEEL_DK, width=1)
    d.line([(cx - 24, y - 16), (cx - 24, y - 30)], fill=(205, 205, 205), width=1)
    d.polygon([(cx - 24, y - 30), (cx - 24, y - 22), (cx - 13, y - 26)], fill=_SA_ACC)
    return _PILImage.alpha_composite(img, ov)


def _dive_render_base(w=1120, h=150):
    import random as _r
    W, H = w, h
    base = _dive_vgrad(W, H, _DIVE_TOP, _DIVE_BOT, 1.3).convert("RGBA")
    sy = 40   # поверхность ниже верха — мачта корабля и флаг помещаются в кадр
    rays = _PILImage.new("RGBA", base.size, (0, 0, 0, 0))
    rd = _PILDraw.Draw(rays)
    for x, ww, a in ((0.22, 26, 26), (0.40, 40, 34), (0.58, 22, 22), (0.72, 34, 30), (0.88, 18, 18)):
        cx = int(W * x)
        sk = int(W * 0.07)
        rd.polygon([(cx - ww, sy), (cx + ww, sy), (cx + sk + int(ww * 0.3), int(H * 0.95)),
                    (cx + sk - int(ww * 0.8), int(H * 0.95))], fill=(255, 252, 235, a))
    base = _PILImage.alpha_composite(base, rays.filter(_PILFilter.GaussianBlur(24)))
    cst = _PILImage.new("RGBA", base.size, (0, 0, 0, 0))
    cd = _PILDraw.Draw(cst)
    for i in range(30):
        x = int(W * i / 29)
        yy = sy + 8 + int(math.sin(i * 0.8) * 4)
        cd.line([(x, yy), (x + 16, yy + 3)], fill=(232, 250, 250, 120), width=2)
    base = _PILImage.alpha_composite(base, cst.filter(_PILFilter.GaussianBlur(1.4)))
    wl = _PILImage.new("RGBA", base.size, (0, 0, 0, 0))
    _PILDraw.Draw(wl).line([(x, sy + int(math.sin(x / 11) * 2.2)) for x in range(0, W + 1, 3)],
                           fill=(226, 248, 248), width=2, joint="curve")
    base = _PILImage.alpha_composite(base, wl)
    sn = _PILImage.new("RGBA", base.size, (0, 0, 0, 0))
    sd = _PILDraw.Draw(sn)
    rnd = _r.Random(7)
    for _ in range(150):
        px_ = int(rnd.random() * W)
        py_ = int(rnd.random() * H)
        rr = rnd.choice([0.8, 1.2, 1.6])
        sd.ellipse([px_ - rr, py_ - rr, px_ + rr, py_ + rr], fill=(220, 236, 240, rnd.randint(25, 70)))
    base = _PILImage.alpha_composite(base, sn)
    sb = _PILImage.new("RGBA", base.size, (0, 0, 0, 0))
    bd = _PILDraw.Draw(sb)
    byy = H - 26
    poly = [(0, H), (0, byy)] + [(x, byy + int(math.sin(x / 40) * 7)) for x in range(0, W + 1, 24)] + [(W, byy), (W, H)]
    bd.polygon(poly, fill=(30, 46, 52, 210))
    for rx in (0.2, 0.5, 0.78):
        cx = int(W * rx)
        bd.ellipse([cx - 16, byy + 6, cx + 16, byy + 20], fill=(22, 36, 42, 210))
    base = _PILImage.alpha_composite(base, sb.filter(_PILFilter.GaussianBlur(1.2)))
    base = _dive_calypso(base, sy)
    base = _dive_fish(base, int(W * 0.12), int(H * 0.52), False, 130)
    base = _dive_fish(base, int(W * 0.18), int(H * 0.62), True, 95)
    base = _dive_fish(base, int(W * 0.90), int(H * 0.70), True, 110, (84, 112, 132))
    base = _dive_fish(base, int(W * 0.84), int(H * 0.78), False, 75)
    base = _dive_jelly(base, int(W * 0.75), int(H * 0.26))
    base = _dive_jelly(base, int(W * 0.20), int(H * 0.66))
    return base.convert("RGB")


def _dive_render_saucer():
    S = 2
    SW, SH, CX, CY = 260, 96, 96, 48
    img = _PILImage.new("RGBA", (SW * S, SH * S), (0, 0, 0, 0))
    cx, cy = CX * S, CY * S
    rx, ry = 34 * S, 15 * S
    sh = _PILImage.new("RGBA", img.size, (0, 0, 0, 0))
    _PILDraw.Draw(sh).ellipse([cx - rx, cy + 7 * S, cx + rx, cy + ry + 13 * S], fill=(0, 6, 20, 110))
    img = _PILImage.alpha_composite(img, sh.filter(_PILFilter.GaussianBlur(6 * S)))
    d = _PILDraw.Draw(img)
    ax = cx + int(rx * 0.7)
    d.line([(cx + 18 * S, cy + 4 * S), (ax + 14 * S, cy + 16 * S)], fill=_STEEL_DK, width=2 * S)
    d.line([(ax + 14 * S, cy + 16 * S), (ax + 24 * S, cy + 12 * S)], fill=_STEEL_DK, width=2 * S)
    d.line([(ax + 24 * S, cy + 12 * S), (ax + 30 * S, cy + 16 * S)], fill=_STEEL, width=S)
    d.line([(ax + 24 * S, cy + 12 * S), (ax + 30 * S, cy + 8 * S)], fill=_STEEL, width=S)
    bx = cx - int(rx * 0.86)
    for oy in (-5, 5):
        d.ellipse([bx - 7 * S, cy + oy * S - 5 * S, bx + 7 * S, cy + oy * S + 5 * S], fill=_STEEL_DK)
        d.ellipse([bx - 4 * S, cy + oy * S - 3 * S, bx + 4 * S, cy + oy * S + 3 * S], fill=(40, 44, 48))
    hull = _dive_shape_grad((rx * 2 + 4 * S, ry * 2 + 4 * S), _SA_HI, _SA_DK,
                            lambda dd: dd.ellipse([2 * S, 2 * S, rx * 2 + 2 * S, ry * 2 + 2 * S], fill=255))
    img.alpha_composite(hull, (cx - rx - 2 * S, cy - ry - 2 * S))
    d = _PILDraw.Draw(img)
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=_SA_DK, width=S)
    d.arc([cx - rx, cy - ry + 2 * S, cx + rx, cy + ry + 4 * S], 20, 160, fill=_SA_DK, width=2 * S)
    d.line([(cx - rx + 4 * S, cy), (cx + rx - 4 * S, cy)], fill=_SA_YEL, width=max(1, int(S * 1.4)))
    for k in range(-2, 3):
        d.ellipse([cx + k * 10 * S - S, cy - int(ry * 0.3) - S, cx + k * 10 * S + S, cy - int(ry * 0.3) + S],
                  fill=(255, 220, 190, 180))
    dome = _dive_shape_grad((46 * S, 24 * S), (236, 250, 255), (150, 205, 225),
                            lambda dd: dd.pieslice([0, 0, 46 * S, 28 * S], 180, 360, fill=255))
    img.alpha_composite(dome, (cx - 23 * S, cy - 19 * S))
    d = _PILDraw.Draw(img)
    d.arc([cx - 23 * S, cy - 19 * S, cx + 23 * S, cy + 9 * S], 180, 360, fill=(230, 244, 250), width=S)
    for ox in (-7, 8):
        d.ellipse([cx + ox * S - 5 * S, cy - 10 * S, cx + ox * S + 5 * S, cy], fill=(64, 142, 174),
                  outline=(240, 246, 248), width=S)
        d.ellipse([cx + ox * S - 3 * S, cy - 9 * S, cx + ox * S - S, cy - 6 * S], fill=(200, 230, 240))
    gl = _PILImage.new("RGBA", img.size, (0, 0, 0, 0))
    _PILDraw.Draw(gl).ellipse([cx - 16 * S, cy - 16 * S, cx - 4 * S, cy - 8 * S], fill=(255, 255, 255, 210))
    img = _PILImage.alpha_composite(img, gl.filter(_PILFilter.GaussianBlur(1.6 * S)))
    hl = _PILImage.new("RGBA", img.size, (0, 0, 0, 0))
    hd = _PILDraw.Draw(hl)
    hd.polygon([(cx + 24 * S, cy - 3 * S), (cx + 96 * S, cy - 26 * S), (cx + 96 * S, cy + 26 * S),
                (cx + 24 * S, cy + 7 * S)], fill=(255, 240, 175, 40))
    hd.polygon([(cx + 24 * S, cy), (cx + 84 * S, cy - 11 * S), (cx + 84 * S, cy + 12 * S)], fill=(255, 246, 205, 55))
    img = _PILImage.alpha_composite(hl.filter(_PILFilter.GaussianBlur(5 * S)), img)
    return img.resize((SW, SH), _PILImage.LANCZOS), CX, CY


def _dive_base_full():
    global _DIVE_BASE_FULL
    if _DIVE_BASE_FULL is None:
        _DIVE_BASE_FULL = _dive_render_base()
    return _DIVE_BASE_FULL


def _dive_saucer():
    global _DIVE_SAUCER
    if _DIVE_SAUCER is None:
        _DIVE_SAUCER = _dive_render_saucer()
    return _DIVE_SAUCER


class DiveVisual(ctk.CTkCanvas):
    """Полноэкранная сцена погружения: блюдце «Дениз» медленно идёт по
    диагонали, глубина = прогресс прошивки. Поверх — заголовок, %, ETA,
    шкала, предупреждение и кнопки. Уважает «Уменьшить движение»."""

    def __init__(self, master, page) -> None:
        super().__init__(master, highlightthickness=0, bd=0, bg="#0b1c30")
        self.page = page
        self._run = False
        self._depth = 0.0
        self._target = 0.0
        self._phase = 0.0
        self._bubbles = []
        self._base_photo = None
        self._base_size = (0, 0)
        self._saucer_photo = None
        self._sprite_cx = 0
        self._sprite_cy = 0
        self._outcome = None
        self._title_text = ""
        self._sub_text = ""
        self._pct_text = ""
        self._ids = {}
        self._cancel_btn = None
        self._details_btn = None
        self._log_box = None
        self._log_shown = False
        self._building = False
        self._built_size = None
        self._resize_job = None
        self.bind("<Configure>", self._on_resize)

    # --- жизненный цикл ---
    def begin(self, title: str) -> None:
        self._outcome = None
        self._depth = 0.0
        self._target = 0.0
        self._phase = 0.0
        self._bubbles = []
        self._title_text = title
        self._sub_text = tr("подготовка…", "preparing…")
        self._pct_text = ""
        self._built_size = None
        self._run = True
        # первый кадр — после простоя, чтобы страница успела получить размеры и
        # не возникал каскад <Configure> (иначе цикл перерисовки подвисает)
        self.after(30, self._kickoff)

    def _kickoff(self) -> None:
        if not self._run:
            return
        self._ensure_assets()
        self._build()
        if REDUCE_MOTION:
            self._depth = self._target
            self._redraw_dynamic()
        else:
            self._tick()

    def hide(self) -> None:
        self._run = False
        self._log_shown = False
        try:
            self.delete("all")
        except tk.TclError:
            pass
        self._cancel_btn = self._details_btn = self._log_box = None

    def update_progress(self, overall: float, sub: str = "", pct: str = "") -> None:
        self._target = max(self._target, max(0.0, min(1.0, overall)))
        if sub:
            self._sub_text = sub
        self._pct_text = pct
        self._apply_text()
        if REDUCE_MOTION and self._run:
            self._depth = self._target
            self._redraw_dynamic()

    def finish(self, outcome: str, title: str, sub: str) -> None:
        self._outcome = outcome
        self._title_text = title
        self._sub_text = sub
        self._pct_text = "100%" if outcome == "ok" else self._pct_text
        if outcome == "ok":
            self._target = 1.0
        self._apply_text()
        if self._run:
            # предупреждение «не отключайте» после завершения неуместно
            self._set_text("warn", "")
            if self._cancel_btn is not None:
                try:
                    self._cancel_btn.configure(text=tr("Закрыть", "Close"), command=self.page._hide_dive)
                except tk.TclError:
                    pass
            self._apply_veil()
            if REDUCE_MOTION:
                self._depth = self._target
                self._redraw_dynamic()

    # --- геометрия: чистые полосы сверху/снизу, картинка-сцена в середине ---
    _HEAD_H = 46   # полоса с заголовком и процентом
    _FOOT_H = 40   # полоса со шкалой, подписью/предупреждением и кнопками

    def _scene_rect(self):
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        y0 = self._HEAD_H
        sh = max(2, h - self._HEAD_H - self._FOOT_H)
        return 0, y0, w, sh

    # --- ресурсы и верстка ---
    def _ensure_assets(self) -> None:
        _, y0, sw, sh = self._scene_rect()
        if (sw, sh) != self._base_size or self._base_photo is None:
            self._base_size = (sw, sh)
            # чистая сцена без надписей: скруглённые углы + рамка, фон карточки под углами
            scaled = _dive_base_full().resize((sw, sh), _PILImage.LANCZOS).convert("RGBA")
            rad = 12
            mask = _PILImage.new("L", (sw, sh), 0)
            _PILDraw.Draw(mask).rounded_rectangle([0, 0, sw - 1, sh - 1], radius=rad, fill=255)
            bg = _PILImage.new("RGBA", (sw, sh), _rgb(CARD) + (255,))
            out = _PILImage.composite(scaled, bg, mask)
            _PILDraw.Draw(out).rounded_rectangle([0, 0, sw - 1, sh - 1], radius=rad,
                                                 outline=_rgb(BORDER), width=1)
            self._base_photo = _PILImageTk.PhotoImage(out.convert("RGB"))
        try:
            self.configure(bg=_resolve(CARD))
        except tk.TclError:
            pass
        if self._saucer_photo is None:
            spr, cx, cy = _dive_saucer()
            self._saucer_photo = _PILImageTk.PhotoImage(spr)
            self._sprite_cx, self._sprite_cy = cx, cy

    def _font(self, size, bold=True):
        return (UI_FONT, size, "bold" if bold else "normal")

    def _text(self, key, x, y, size, anchor, bold=True, fill=None):
        """Текст на фоне карточки (вне картинки)."""
        f = self._font(size, bold)
        col = fill if fill is not None else _resolve(TEXT)
        self._ids[key] = (self.create_text(x, y, text="", anchor=anchor, font=f, fill=col),)

    def _build(self) -> None:
        self._building = True
        self.delete("all")
        self._ids = {}
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        self._built_size = (w, h)
        _, y0, sw, sh = self._scene_rect()
        pad = 20
        warm = _resolve(("#9A6A1E", "#D8A24A"))
        # --- картинка-сцена (середина) ---
        self.create_image(0, y0, image=self._base_photo, anchor="nw", tags=("base",))
        self.create_image(-999, -999, image=self._saucer_photo, anchor="center", tags=("saucer",))
        # --- верхняя полоса ---
        self._text("title", pad, 9, 16, "nw", fill=_resolve(TEXT))
        self._text("sub", pad, 30, 11, "nw", bold=False, fill=_resolve(MUTED))
        self._text("pct", w - pad, 11, 22, "ne", fill=_resolve(ACCENT))
        # --- нижняя полоса ---
        by = h - self._FOOT_H + 6
        self._bar_y = by
        self.create_rectangle(pad, by, w - pad, by + 6, fill=_resolve(BORDER),
                              outline="", tags=("track",))
        self._bar_fill = self.create_rectangle(pad, by, pad, by + 6, fill=_resolve(ACCENT),
                                               outline="", tags=("fill",))
        self._text("warn", pad, h - 15, 10, "w", bold=False, fill=warm)
        self._apply_text()
        self._set_text("warn", tr("⚠  Не отключайте телефон и не выключайте компьютер до конца.",
                                  "⚠  Do not disconnect the phone or turn off the computer until it finishes."))
        # кнопки
        self._cancel_btn = link_button(self, tr("Отмена", "Cancel"), self.page.request_cancel)
        self.create_window(w - pad, h - 15, window=self._cancel_btn, anchor="e")
        self._details_btn = link_button(self, tr("Подробности ▾", "Details ▾"), self._toggle_log)
        self.create_window(w - pad - 104, h - 15, window=self._details_btn, anchor="e")
        self._log_shown = False
        self._building = False

    def _apply_text(self) -> None:
        if not self._ids:
            return
        self._set_text("title", self._title_text)
        self._set_text("sub", self._sub_text)
        self._set_text("pct", self._pct_text)

    def _set_text(self, key, text) -> None:
        pair = self._ids.get(key)
        if not pair:
            return
        for i in pair:
            try:
                self.itemconfigure(i, text=text)
            except tk.TclError:
                pass

    def _apply_veil(self) -> None:
        if self._outcome != "bad":
            return
        # затемняем только картинку-сцену, надписи на полосах остаются чистыми
        _, y0, sw, sh = self._scene_rect()
        self.create_rectangle(1, y0 + 1, sw - 1, y0 + sh - 1, fill="#0A1420", outline="",
                              stipple="gray50", tags=("veil",))

    # --- анимация ---
    def _tick(self) -> None:
        if not self._run:
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if ANIM_PAUSED:
            self.after(250, self._tick)
            return
        self._depth += (self._target - self._depth) * 0.08
        self._phase += 0.12
        self._redraw_dynamic()
        self.after(45, self._tick)

    def _redraw_dynamic(self) -> None:
        w = max(2, self.winfo_width())
        _, y0, sw, sh = self._scene_rect()
        d = self._depth
        x0, x1 = 0.14, 0.86
        top, bot = y0 + 26.0, y0 + sh - 26.0
        sway = math.sin(self._phase * 1.3) * 6 if not REDUCE_MOTION else 0
        bob = math.sin(self._phase * 1.0) * 4 if not REDUCE_MOTION else 0
        sx = sw * (x0 + (x1 - x0) * d) + sway
        sy = top + (bot - top) * d + bob
        try:
            self.coords("saucer", sx, sy)
            # шкала
            pad = 20
            fx = pad + (w - 2 * pad) * d
            self.coords(self._bar_fill, pad, self._bar_y, max(pad, fx), self._bar_y + 6)
        except (tk.TclError, AttributeError):
            return
        # пузырьки из сопла (сзади блюдца), в пределах картинки
        self.delete("bub")
        if not REDUCE_MOTION:
            bsx = sx - 30
            if self._phase % 0.6 < 0.12:
                self._bubbles.append([bsx, sy, 0.0, 1.0])
            alive = []
            for b in self._bubbles:
                b[2] += 1
                yy = b[1] - b[2] * 2.4
                xx = b[0] + math.sin(b[2] * 0.3) * 3
                a = max(0, 1 - b[2] / 40.0)
                if a <= 0.02:
                    continue
                if yy <= y0 + 3:          # не вылезать за картинку в верхнюю полосу
                    continue
                r = 1.4 + (b[2] % 3) * 0.7
                self.create_oval(xx - r, yy - r, xx + r, yy + r, outline="#DEF4FC", width=1, tags=("bub",))
                alive.append(b)
            self._bubbles = alive
        self.tag_raise("veil")

    def _toggle_log(self) -> None:
        self._log_shown = not self._log_shown
        if self._log_shown:
            w = max(2, self.winfo_width())
            h = max(2, self.winfo_height())
            if self._log_box is None:
                self._log_box = ctk.CTkTextbox(self, font=mono(11), fg_color="#101c28",
                                               text_color="#D6E2EA", corner_radius=8, border_width=0)
            self._log_win = self.create_window(28, int(h * 0.44), window=self._log_box, anchor="nw",
                                               width=w - 56, height=int(h * 0.34), tags=("ov",))
            self._details_btn.configure(text=tr("Скрыть ▴", "Hide ▴"))
        else:
            if getattr(self, "_log_win", None) is not None:
                self.delete(self._log_win)
                self._log_win = None
            self._details_btn.configure(text=tr("Подробности ▾", "Details ▾"))

    def log_line(self, line: str) -> None:
        if self._log_box is None:
            return
        try:
            self._log_box.configure(state="normal")
            self._log_box.insert("end", line + "\n")
            self._log_box.see("end")
        except tk.TclError:
            pass

    def _on_resize(self, _evt=None) -> None:
        if not self._run or self._building:
            return
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        if (w, h) == self._built_size:
            return
        # устаканиваем размеры: перестраиваем один раз после паузы, а не на
        # каждое промежуточное событие <Configure>
        if self._resize_job is not None:
            try:
                self.after_cancel(self._resize_job)
            except tk.TclError:
                pass
        self._resize_job = self.after(120, self._do_resize)

    def _do_resize(self) -> None:
        self._resize_job = None
        if not self._run:
            return
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        if (w, h) == self._built_size:
            return
        self._ensure_assets()
        self._build()
        self._redraw_dynamic()


def fmt_eta(sec: float) -> str:
    """Человекочитаемая оценка оставшегося времени: «~2 мин 10 с», «~45 с», «~1 ч 05 мин»."""
    sec = int(max(0, sec))
    if sec >= 3600:
        h, m = sec // 3600, (sec % 3600) // 60
        return tr(f"~{h} ч {m:02d} мин", f"~{h} h {m:02d} min")
    if sec >= 60:
        m, s = sec // 60, sec % 60
        return tr(f"~{m} мин {s:02d} с", f"~{m} min {s:02d} s")
    sec = max(5, (sec + 2) // 5 * 5)  # округляем к 5 с, чтобы не дёргалось
    return tr(f"~{sec} с", f"~{sec} s")


def loading_row(parent, text: str, *, bg=CARD):
    """Строка ожидания: крутящийся индикатор + подпись. Сам останавливается при удалении."""
    fr = ctk.CTkFrame(parent, fg_color="transparent")
    sp = Spinner(fr, size=16, color=ACCENT, bg=bg)
    sp.grid(row=0, column=0, padx=(2, 8))
    ctk.CTkLabel(fr, text=text, font=font(12), text_color=MUTED).grid(row=0, column=1, sticky="w")
    sp.start()
    return fr


def _load_bundled_fonts() -> set[str]:
    """Подгружает вшитые шрифты (читаемые, с кириллицей). Работает на Windows и Linux;
    на macOS CustomTkinter не умеет грузить шрифт из файла. Возвращает набор семейств,
    которые удалось загрузить («DejaVu Sans», «Inter»)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    fdir = base / "iflasher" / "assets" / "fonts"
    loaded: set[str] = set()
    families = {
        "Noto Sans": ("NotoSans-Regular.ttf", "NotoSans-Medium.ttf", "NotoSans-Bold.ttf"),
        "Inter": ("Inter-Regular.otf", "Inter-Medium.otf", "Inter-Bold.otf"),
    }
    for fam, files in families.items():
        for name in files:
            p = fdir / name
            if p.exists():
                try:
                    if ctk.FontManager.load_font(str(p)):
                        loaded.add(fam)
                except Exception:
                    pass
    return loaded


def _ui_font_family() -> str:
    """Шрифт интерфейса: читаемый Noto Sans (с кириллицей), иначе Inter, иначе системный."""
    loaded = _load_bundled_fonts()
    if "Noto Sans" in loaded:
        return "Noto Sans"
    if "Inter" in loaded:
        return "Inter"
    if sys.platform.startswith("win"):
        return "Segoe UI"
    if sys.platform == "darwin":
        return "SF Pro Text"
    return "Roboto"  # запасной (CustomTkinter поставляет его на Linux)


def _mono_family() -> str:
    if sys.platform.startswith("win"):
        return "Consolas"
    if sys.platform == "darwin":
        return "Menlo"
    return "DejaVu Sans Mono"


UI_FONT = _ui_font_family()
MONO_FONT = _mono_family()


def font(size: int = 13, bold: bool = False) -> ctk.CTkFont:
    # +1px к базовым размерам — крупнее и читаемее
    return ctk.CTkFont(family=UI_FONT, size=size + 1, weight="bold" if bold else "normal")


def mono(size: int = 12) -> ctk.CTkFont:
    return ctk.CTkFont(family=MONO_FONT, size=size)


# ---------- линейные иконки на холсте (без PIL/ImageTk — надёжно в сборке) ----------

_ICON_TONES = {"text": TEXT, "muted": MUTED, "accent": ACCENT, "on_accent": ACCENT_TEXT}


class _IconCanvas(ctk.CTkCanvas):
    """Линейная иконка, нарисованная примитивами Tk. bg подгоняется под фон родителя."""

    def __init__(self, master, name: str, size: int = 18, tone: str = "text", bg=CARD) -> None:
        self._bg = bg
        super().__init__(master, width=size, height=size, highlightthickness=0, bd=0)
        self.name, self.size, self.tone = name, size, tone
        self.after(0, self.draw)

    def _scale(self) -> float:
        try:
            return ctk.ScalingTracker.get_widget_scaling(self)
        except Exception:
            return 1.0

    def set_tone(self, tone: str) -> None:
        self.tone = tone
        self.draw()

    def set_bg(self, bg) -> None:
        self._bg = bg
        self.draw()

    def draw(self) -> None:
        if not self.winfo_exists():
            return
        i = 0 if ctk.get_appearance_mode() == "Light" else 1
        s = self._scale()
        S = int(self.size * s)
        try:
            self.delete("all")
        except tk.TclError:
            return
        bg = self._bg[i] if isinstance(self._bg, (list, tuple)) else self._bg
        self.configure(width=S, height=S, bg=bg)
        col = _ICON_TONES[self.tone][i]
        w = max(2, int(round(S * 0.09)))
        p = S * 0.2
        c = self

        def L(*pts):
            c.create_line(*pts, fill=col, width=w, capstyle="round", joinstyle="round")

        def O(x1, y1, x2, y2):
            c.create_oval(x1, y1, x2, y2, outline=col, width=w)

        def RR(x1, y1, x2, y2, r):
            c.create_polygon(_rr_pts(x1, y1, x2, y2, r), outline=col, fill="", width=w, smooth=True)

        n = self.name
        if n == "phone":
            # Корпус телефона со скруглением и чёрточкой-«домой».
            RR(S * 0.31, S * 0.12, S * 0.69, S * 0.88, S * 0.12)
            L(S * 0.44, S * 0.78, S * 0.56, S * 0.78)
        elif n == "download":
            L(S / 2, S * 0.17, S / 2, S * 0.60)
            L(S * 0.33, S * 0.44, S / 2, S * 0.61, S * 0.67, S * 0.44)
            L(S * 0.26, S * 0.82, S * 0.74, S * 0.82)
        elif n == "layers":
            L(S / 2, p * 0.75, S - p * 0.7, S * 0.4, S / 2, S * 0.56, p * 0.7, S * 0.4, S / 2, p * 0.75)
            L(p * 0.7, S * 0.58, S / 2, S * 0.74, S - p * 0.7, S * 0.58)
            L(p * 0.7, S * 0.74, S / 2, S * 0.9, S - p * 0.7, S * 0.74)
        elif n == "battery":
            # Корпус из прямых линий (Tk рисует их ровно) + клемма + уровень заряда.
            RR(S * 0.12, S * 0.34, S * 0.80, S * 0.66, S * 0.07)
            c.create_rectangle(S * 0.83, S * 0.44, S * 0.90, S * 0.56, fill=col, outline="")
            c.create_rectangle(S * 0.19, S * 0.41, S * 0.52, S * 0.59, fill=col, outline="")
        elif n == "refresh":
            c.create_arc(p, p, S - p, S - p, start=55, extent=250, outline=col, width=w, style="arc")
            # Наконечник стрелки на конце дуги (вверху справа).
            ex, ey = S * 0.73, S * 0.19
            L(ex - S * 0.14, ey, ex, ey, ex, ey + S * 0.14)
        elif n == "info":
            O(p, p, S - p, S - p)
            c.create_oval(S / 2 - w * 0.7, S * 0.33 - w * 0.7, S / 2 + w * 0.7, S * 0.33 + w * 0.7,
                          fill=col, outline="")
            L(S / 2, S * 0.46, S / 2, S * 0.7)
        elif n == "arrow":
            L(p, S / 2, S - p, S / 2)
            L(S * 0.58, S * 0.32, S - p, S / 2, S * 0.58, S * 0.68)
        elif n == "plus":
            L(S / 2, p, S / 2, S - p)
            L(p, S / 2, S - p, S / 2)
        elif n == "chip":
            # Процессор (iOS): квадрат с ножками и ядром по центру.
            RR(S * 0.30, S * 0.30, S * 0.70, S * 0.70, S * 0.06)
            c.create_rectangle(S * 0.43, S * 0.43, S * 0.57, S * 0.57, fill=col, outline="")
            for t in (0.40, 0.50, 0.60):
                L(S * t, S * 0.18, S * t, S * 0.30)        # верх
                L(S * t, S * 0.70, S * t, S * 0.82)        # низ
                L(S * 0.18, S * t, S * 0.30, S * t)        # слева
                L(S * 0.70, S * t, S * 0.82, S * t)        # справа
        elif n == "disk":
            # Накопитель: прямоугольник с двумя линиями и индикатором.
            RR(S * 0.20, S * 0.30, S * 0.80, S * 0.70, S * 0.08)
            L(S * 0.30, S * 0.45, S * 0.70, S * 0.45)
            L(S * 0.30, S * 0.57, S * 0.60, S * 0.57)
            c.create_oval(S * 0.64, S * 0.53, S * 0.72, S * 0.61, fill=col, outline="")
        elif n == "check":
            O(p, p, S - p, S - p)
            L(S * 0.33, S * 0.52, S * 0.45, S * 0.64, S * 0.68, S * 0.38)
        elif n == "health":
            # Здоровье: крест в скруглённом квадрате.
            RR(S * 0.26, S * 0.26, S * 0.74, S * 0.74, S * 0.10)
            c.create_rectangle(S * 0.46, S * 0.36, S * 0.54, S * 0.64, fill=col, outline="")
            c.create_rectangle(S * 0.36, S * 0.46, S * 0.64, S * 0.54, fill=col, outline="")
        elif n == "thermo":
            # Термометр: трубка + колба + столбик.
            RR(S * 0.43, S * 0.16, S * 0.57, S * 0.58, S * 0.07)
            c.create_oval(S * 0.37, S * 0.54, S * 0.63, S * 0.80, outline=col, width=w, fill=bg)
            c.create_oval(S * 0.42, S * 0.59, S * 0.58, S * 0.75, fill=col, outline="")
            c.create_rectangle(S * 0.47, S * 0.34, S * 0.53, S * 0.66, fill=col, outline="")
        elif n == "lock":
            # Замок (привязка): дужка + корпус + скважина.
            c.create_arc(S * 0.34, S * 0.24, S * 0.66, S * 0.56, start=0, extent=180,
                         outline=col, width=w, style="arc")
            RR(S * 0.28, S * 0.46, S * 0.72, S * 0.80, S * 0.08)
            c.create_oval(S * 0.46, S * 0.57, S * 0.54, S * 0.65, fill=col, outline="")
        elif n == "gear":
            # Шестерёнка: 6 зубцов + кольцо + залитый центр.
            cx = cy = S / 2
            R, r = S * 0.26, S * 0.12
            tw = max(2, int(round(S * 0.16)))
            for k in range(6):
                a = math.pi * 2 * k / 6
                c.create_line(cx + math.cos(a) * R, cy + math.sin(a) * R,
                              cx + math.cos(a) * (R + S * 0.14), cy + math.sin(a) * (R + S * 0.14),
                              fill=col, width=tw, capstyle="butt")
            c.create_oval(cx - R, cy - R, cx + R, cy + R, outline=col, width=w, fill=bg)
            c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col, outline="")


def _rr_pts(x1, y1, x2, y2, r):
    return [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
            x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]


class _IconLabel(ctk.CTkLabel):
    """Сглаженная иконка-картинка (Pillow + CTkImage) — чёткая на любом экране."""

    def __init__(self, master, name: str, size: int = 18, tone: str = "text", bg=CARD) -> None:
        self._bg = bg
        self.name, self.size, self.tone = name, size, tone
        super().__init__(master, text="", width=size, height=size, fg_color=self._resolved_bg())
        self._render()

    def _resolved_bg(self):
        i = 0 if ctk.get_appearance_mode() == "Light" else 1
        return self._bg[i] if isinstance(self._bg, (list, tuple)) else self._bg

    def _render(self) -> None:
        light, dark = _ICON_TONES[self.tone]
        img_l = _icons.render(self.name, self.size, light)
        img_d = _icons.render(self.name, self.size, dark)
        if img_l is None or img_d is None:
            return
        self._img = ctk.CTkImage(light_image=img_l, dark_image=img_d, size=(self.size, self.size))
        self.configure(image=self._img, fg_color=self._resolved_bg())

    def set_tone(self, tone: str) -> None:
        self.tone = tone
        self._render()

    def set_bg(self, bg) -> None:
        self._bg = bg
        self.configure(fg_color=self._resolved_bg())

    def draw(self) -> None:
        # вызывается при смене темы: обновить фон (картинка light/dark меняется сама)
        if self.winfo_exists():
            self.configure(fg_color=self._resolved_bg())


# Чёткие PNG-иконки, если доступен Pillow; иначе — рисование на Canvas.
Icon = _IconLabel if _icons.HAVE_PIL else _IconCanvas


class Ring(ctk.CTkFrame):
    """Кольцевой индикатор (gauge): цветная дуга доли + крупное число в центре.

    Для «hero»-показателя одной величины 0..100% со статусом (здоровье АКБ).
    Если Pillow недоступен — показывает только число (без кольца)."""

    def __init__(self, master, size: int = 132) -> None:
        super().__init__(master, fg_color="transparent", width=size, height=size)
        self.grid_propagate(False)
        self.pack_propagate(False)
        self._size = size
        self._img_lbl = ctk.CTkLabel(self, text="", fg_color="transparent")
        self._img_lbl.place(relx=0.5, rely=0.5, anchor="center")
        self.big = ctk.CTkLabel(self, text="—", font=font(int(size * 0.2), True),
                                text_color=MUTED, fg_color="transparent")
        self.big.place(relx=0.5, rely=0.44, anchor="center")
        self.cap = ctk.CTkLabel(self, text="", font=font(max(9, int(size * 0.082))),
                                text_color=MUTED, fg_color="transparent")
        self.cap.place(relx=0.5, rely=0.64, anchor="center")

    def set(self, frac: float, color, big_text: str, cap_text: str = "") -> None:
        cl, cd = _pair(color)
        tl, td = _pair(BORDER)
        img_l = _icons.ring(self._size, frac, cl, tl)
        img_d = _icons.ring(self._size, frac, cd, td)
        if img_l is not None and img_d is not None:
            self._ck = ctk.CTkImage(light_image=img_l, dark_image=img_d,
                                    size=(self._size, self._size))
            self._img_lbl.configure(image=self._ck)
        self.big.configure(text=big_text, text_color=color)
        self.cap.configure(text=cap_text)


def load_config() -> dict[str, Any]:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict[str, Any]) -> None:
    try:
        CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


# Допустимые масштабы интерфейса: подпись → множитель
UI_SCALES: list[tuple[str, str, float]] = [
    ("Компактный", "Compact", 0.9),
    ("Обычный", "Normal", 1.0),
    ("Крупный", "Large", 1.15),
    ("Очень крупный", "Extra large", 1.3),
]


def _apply_ui_scale(value: Any) -> float:
    """Применить масштаб виджетов и окна. Возвращает использованный множитель."""
    try:
        scale = float(value or 1.0)
    except (TypeError, ValueError):
        scale = 1.0
    scale = min(1.3, max(0.9, scale))
    try:
        ctk.set_widget_scaling(scale)
        ctk.set_window_scaling(scale)
    except Exception:  # noqa: BLE001
        pass
    return scale


class Background:
    def __init__(self, root) -> None:
        self.root = root
        self.q: queue.Queue[Callable[[], None]] = queue.Queue()
        self._poll()

    def _poll(self) -> None:
        try:
            while True:
                cb = self.q.get_nowait()
                try:
                    cb()
                except tk.TclError:
                    pass  # виджет мог быть уничтожен при смене языка
                except Exception as e:  # noqa: BLE001
                    # любая иная ошибка в UI-колбэке не должна рвать цикл опроса,
                    # иначе обновления из потоков (прогресс и т.п.) замрут навсегда
                    errlog.record("UI-колбэк из потока", e)
        except queue.Empty:
            pass
        finally:
            # цикл опроса обязан перезапуститься при любом исходе
            self.root.after(100, self._poll)

    def ui(self, fn: Callable, *args) -> None:
        self.q.put(lambda: fn(*args))

    def run(self, work, done, fail=None) -> None:
        def target():
            try:
                result = work()
            except Exception as e:  # noqa: BLE001
                errlog.record("Фоновая задача", e)   # полная трассировка в журнал ошибок
                self.ui(fail or (lambda err: messagebox.showerror(tr("Ошибка", "Error"), str(err))), e)
            else:
                self.ui(done, result)

        threading.Thread(target=target, daemon=True).start()


# ---------- базовые элементы ----------

SHADOWS = True  # мягкие тени под карточками (имитация, можно отключить)


class Card(ctk.CTkFrame):
    def __init__(self, master, elevate: bool = True, radius: int = 14, **kw) -> None:
        super().__init__(master, **{"fg_color": CARD, "corner_radius": radius, "border_width": 1,
                                    "border_color": BORDER, **kw})
        self._shadow = None
        if elevate and SHADOWS and not getattr(master, "_no_shadow", False):
            try:
                self._shadow = ctk.CTkFrame(master, fg_color=SHADOW, corner_radius=radius,
                                            border_width=0)
                self._shadow.lower(self)
                self.bind("<Configure>", self._sync_shadow, add="+")
                self.bind("<Unmap>", self._hide_shadow, add="+")  # прятать тень вместе с карточкой
                self.bind("<Map>", self._sync_shadow, add="+")
            except Exception:  # noqa: BLE001
                self._shadow = None

    def _sync_shadow(self, _e=None) -> None:
        s = self._shadow
        if s is None:
            return
        try:
            s.place(x=self.winfo_x() - 1, y=self.winfo_y() + 4,
                    width=self.winfo_width() + 2, height=self.winfo_height())
            s.lower(self)
        except tk.TclError:
            pass

    def _hide_shadow(self, _e=None) -> None:
        if self._shadow is not None:
            try:
                self._shadow.place_forget()
            except tk.TclError:
                pass


class Badge(ctk.CTkLabel):
    def __init__(self, master, text: str = "", kind: str = "info") -> None:
        bg, fg = BADGE[kind]
        super().__init__(master, text=text, fg_color=bg, text_color=fg, corner_radius=6,
                         font=font(11, True), height=22, padx=7)

    def set(self, text: str, kind: str) -> None:
        bg, fg = BADGE[kind]
        self.configure(text=text, fg_color=bg, text_color=fg)


def primary_button(master, text, command, **kw):
    return ctk.CTkButton(master, text=text, command=command, height=42, corner_radius=11, font=font(13, True),
                         fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=ACCENT_TEXT,
                         text_color_disabled=MUTED, **kw)


def secondary_button(master, text, command, danger=False, **kw):
    kw.setdefault("height", 42)
    kw.setdefault("corner_radius", 11)
    kw.setdefault("font", font(12))
    return ctk.CTkButton(master, text=text, command=command,
                         fg_color="transparent", border_width=1, border_color=BORDER,
                         hover_color=DANGER_SOFT if danger else HOVER,
                         text_color=DANGER if danger else TEXT, **kw)


def link_button(master, text, command):
    return ctk.CTkButton(master, text=text, command=command, height=28, corner_radius=6, font=font(12),
                         fg_color="transparent", hover_color=HOVER, text_color=MUTED, width=10)


def _center_on_parent(win, parent) -> None:
    """Ставим окно по центру родителя (чуть выше середины — так приятнее)."""
    try:
        top = parent.winfo_toplevel()
        pw, ph = top.winfo_width(), top.winfo_height()
        px, py = top.winfo_rootx(), top.winfo_rooty()
        ww, wh = win.winfo_width(), win.winfo_height()
        if ww <= 1:                       # геометрия ещё не применилась
            ww, wh = win.winfo_reqwidth(), win.winfo_reqheight()
        x = px + max(0, (pw - ww) // 2)
        y = py + max(0, (ph - wh) // 3)
        win.geometry(f"+{x}+{y}")
    except tk.TclError:
        pass


def setup_dialog(win, parent, *, on_enter=None, on_escape=None) -> None:
    """Единая логика всплывающих окон: модальность, центрирование по родителю,
    клавиши Esc (закрыть) и Enter (главное действие), фокус на окне.

    Раньше окна лишь вызывали grab_set и открывались где попало — теперь
    они центрируются, перехватывают клавиатуру и ведут себя предсказуемо."""
    close = on_escape or win.destroy
    win.bind("<Escape>", lambda _e: close())
    if on_enter is not None:
        def _enter(_e=None):
            w = win.focus_get()
            # не перехватываем Enter в многострочном поле ввода
            if isinstance(w, (ctk.CTkTextbox, tk.Text)):
                return
            on_enter()
        win.bind("<Return>", _enter)
        win.bind("<KP_Enter>", _enter)

    def _ready():
        try:
            win.update_idletasks()
            _center_on_parent(win, parent)
            win.grab_set()
            win.lift()
            win.focus_force()
        except tk.TclError:
            pass

    try:
        win.transient(parent.winfo_toplevel())
    except (tk.TclError, AttributeError):
        pass
    win.after(50, _ready)


def section_head(master, text: str, **kw):
    """Единый заголовок раздела: маленькие ПРОПИСНЫЕ приглушённые буквы (как в iActivator)."""
    return ctk.CTkLabel(master, text=text.upper(), font=font(11, True), text_color=MUTED,
                        anchor="w", **kw)


def add_row_hover(row, base, hover=HOVER):
    """Подсветка строки при наведении (craft-floor: состояние hover). base — обычный фон."""
    def enter(_e=None):
        try:
            row.configure(fg_color=hover)
        except tk.TclError:
            pass

    def leave(_e=None):
        try:
            row.configure(fg_color=base)
        except tk.TclError:
            pass

    def bind_all(w):
        try:
            w.bind("<Enter>", enter, add="+")
            w.bind("<Leave>", leave, add="+")
        except tk.TclError:
            return
        for ch in w.winfo_children():
            bind_all(ch)

    bind_all(row)
    return row


class StatusDot(ctk.CTkLabel):
    """Единый кружок статуса: ● в цвете уровня (зелёный/жёлтый/красный/серый)."""

    def __init__(self, master, kind: str = "info") -> None:
        super().__init__(master, text="●", font=font(12), width=14,
                         text_color=BADGE.get(kind, BADGE["info"])[1])

    def set(self, kind: str) -> None:
        self.configure(text_color=BADGE.get(kind, BADGE["info"])[1])


class StatTile(ctk.CTkFrame):
    """Плитка-показатель: мелкая подпись сверху, крупное значение снизу."""

    def __init__(self, master, label: str = "", value: str = "—", icon: Optional[str] = None) -> None:
        super().__init__(master, fg_color=CARD, corner_radius=14, border_width=1, border_color=BORDER)
        self.grid_columnconfigure(1, weight=1)
        tcol = 1
        if icon:
            box = ctk.CTkFrame(self, width=32, height=32, corner_radius=9, fg_color=ACCENT_SOFT)
            box.grid(row=0, column=0, rowspan=2, padx=(13, 12), pady=12)
            box.grid_propagate(False)
            Icon(box, icon, 18, "accent", bg=ACCENT_SOFT).place(relx=0.5, rely=0.5, anchor="center")
        else:
            tcol = 0
            self.grid_columnconfigure(0, weight=1)
        self.lbl = ctk.CTkLabel(self, text=label, font=font(11), text_color=MUTED, anchor="w")
        self.lbl.grid(row=0, column=tcol, sticky="w", padx=(0 if icon else 14, 14), pady=(14, 1))
        self.val = ctk.CTkLabel(self, text=value, font=font(20, True), text_color=TEXT, anchor="w")
        self.val.grid(row=1, column=tcol, sticky="w", padx=(0 if icon else 14, 14), pady=(0, 14))
        self._raw = value
        for w in (self, self.lbl, self.val):
            w.bind("<Enter>", lambda _e: self._hover(True))
            w.bind("<Leave>", lambda _e: self._hover(False))

    def _hover(self, on: bool) -> None:
        hl = _mix(BORDER, ACCENT, 0.55)
        tint(self, CARD, CARD, BORDER, hl) if on else tint(self, CARD, CARD, hl, BORDER)

    def _settle(self, value: str, color: str) -> None:
        try:
            self.val.configure(text=value, text_color=color)
        except tk.TclError:
            pass

    def set(self, label: str, value: str, kind: Optional[str] = None, animate: bool = True) -> None:
        self.lbl.configure(text=label)
        color = BADGE.get(kind, BADGE["info"])[1] if kind else TEXT
        old, self._raw = self._raw, value
        if old == value:
            self.val.configure(text_color=color)
            return
        s1 = _split_num(value)
        # анимируем «отсчёт» только для чистых чисел без цифр в суффиксе (проценты, ГБ, iOS X.Y)
        if animate and s1 is not None and not any(c.isdigit() for c in s1[1]):
            num, suf, dec = s1
            s0 = _split_num(old)
            start = s0[0] if (s0 and s0[1] == suf) else 0.0
            token = object()
            self.val._num_tok = token

            def apply(p):
                if getattr(self.val, "_num_tok", None) is not token:
                    return
                try:
                    self.val.configure(text=f"{start + (num - start) * p:.{dec}f}{suf}", text_color=color)
                except tk.TclError:
                    return

            tween(self.val, 460, apply, done=lambda: self._settle(value, color))
        else:
            self.val.configure(text=value, text_color=color)


class InfoDialog(ctk.CTkToplevel):
    def __init__(self, master, title: str, text: str) -> None:
        super().__init__(master)
        self.title(title)
        self.geometry("580x480")
        self.configure(fg_color=BG)
        ctk.CTkLabel(self, text=title, font=font(17, True), text_color=TEXT).pack(anchor="w", padx=20, pady=(18, 8))
        box = ctk.CTkTextbox(self, wrap="word", font=font(13), fg_color=CARD, border_width=1, border_color=BORDER,
                             corner_radius=10, text_color=TEXT)
        box.pack(fill="both", expand=True, padx=20)
        box.insert("1.0", text)
        box.configure(state="disabled")
        primary_button(self, tr("Понятно", "OK"), self.destroy, width=140).pack(anchor="e", padx=20, pady=16)
        setup_dialog(self, master, on_enter=self.destroy)


class ProjectCard(ctk.CTkFrame):
    """Кликабельная карточка проекта: название, подзаголовок и стрелка «открыть»."""

    def __init__(self, master, name: str, subtitle: str, url: str,
                 logo: Optional[str] = None) -> None:
        super().__init__(master, fg_color=CARD, corner_radius=12, border_width=1, border_color=BORDER)
        self.url = url
        self.grid_columnconfigure(1, weight=1)
        self._logo_img = None
        img = None
        if logo and _HAVE_JELLY_PIL:
            try:
                src = _PILImage.open(asset_path(logo)).convert("RGBA")
                self._logo_img = ctk.CTkImage(light_image=src, dark_image=src, size=(40, 40))
                img = ctk.CTkLabel(self, text="", image=self._logo_img)
            except Exception:  # noqa: BLE001
                img = None
        if img is not None:
            # настоящий логотип проекта
            img.grid(row=0, column=0, rowspan=2, padx=(12, 12), pady=12)
        else:
            # запасной вариант — квадратный значок-инициал
            icon = ctk.CTkFrame(self, width=40, height=40, corner_radius=10, fg_color=ACCENT)
            icon.grid(row=0, column=0, rowspan=2, padx=(12, 12), pady=12)
            icon.grid_propagate(False)
            ctk.CTkLabel(icon, text=(name[:1] or "•").upper(), font=font(18, True),
                         text_color=ACCENT_TEXT).place(relx=0.5, rely=0.46, anchor="center")
        ctk.CTkLabel(self, text=name, font=font(14, True), text_color=TEXT, anchor="w").grid(
            row=0, column=1, sticky="sw", pady=(12, 0))
        ctk.CTkLabel(self, text=subtitle, font=font(11), text_color=MUTED, anchor="w").grid(
            row=1, column=1, sticky="nw", pady=(0, 12))
        self.arrow = ctk.CTkLabel(self, text="↗", font=font(18, True), text_color=MUTED)
        self.arrow.grid(row=0, column=2, rowspan=2, padx=16)
        for w in (self, *self.winfo_children()):
            w.bind("<Button-1>", lambda _e: self.open())
            w.bind("<Enter>", lambda _e: self._hover(True))
            w.bind("<Leave>", lambda _e: self._hover(False))
            try:
                w.configure(cursor="hand2")
            except tk.TclError:
                pass

    def _hover(self, on: bool) -> None:
        if on:
            tint(self, CARD, ACCENT_SOFT, BORDER, ACCENT)
        else:
            tint(self, ACCENT_SOFT, CARD, ACCENT, BORDER)
        self.arrow.configure(text_color=ACCENT if on else MUTED)

    def open(self) -> None:
        press_pulse(self, ACCENT_SOFT)
        try:
            webbrowser.open(self.url)
        except Exception:  # noqa: BLE001
            pass


class ActionTile(ctk.CTkFrame):
    """Кликабельная плитка действия: линейная иконка, название, подпись и стрелка."""

    def __init__(self, master, icon_name: str, title: str, subtitle: str, command: Callable[[], None]) -> None:
        super().__init__(master, fg_color=CARD, corner_radius=12, border_width=1, border_color=BORDER)
        self.command = command
        self.grid_columnconfigure(1, weight=1)
        box = ctk.CTkFrame(self, width=40, height=40, corner_radius=10, fg_color=ACCENT_SOFT)
        box.grid(row=0, column=0, rowspan=2, padx=(12, 12), pady=12)
        box.grid_propagate(False)
        Icon(box, icon_name, 20, "accent", bg=ACCENT_SOFT).place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(self, text=title, font=font(14, True), text_color=TEXT, anchor="w").grid(
            row=0, column=1, sticky="sw", pady=(13, 0))
        ctk.CTkLabel(self, text=subtitle, font=font(11), text_color=MUTED, anchor="w", justify="left").grid(
            row=1, column=1, sticky="nw", pady=(2, 13), padx=(0, 8))
        self.arrow = ctk.CTkLabel(self, text="→", font=font(16, True), text_color=MUTED)
        self.arrow.grid(row=0, column=2, rowspan=2, padx=14)
        for w in (self, *self.winfo_children()):
            w.bind("<Button-1>", lambda _e: self._go())
            w.bind("<Enter>", lambda _e: self._hover(True))
            w.bind("<Leave>", lambda _e: self._hover(False))
            try:
                w.configure(cursor="hand2")
            except tk.TclError:
                pass

    def _hover(self, on: bool) -> None:
        if on:
            tint(self, CARD, ACCENT_SOFT, BORDER, ACCENT)
        else:
            tint(self, ACCENT_SOFT, CARD, ACCENT, BORDER)
        self.arrow.configure(text_color=ACCENT if on else MUTED)

    def _go(self) -> None:
        press_pulse(self, ACCENT_SOFT)
        try:
            self.command()
        except Exception:  # noqa: BLE001
            pass


class TabButton(ctk.CTkFrame):
    """Вкладка верхнего меню: линейная иконка + подпись. Активная — белая плашка
    с рамкой и оранжевым текстом; неактивная — приглушённая. Ширина не меняется
    при переключении (нет жирного шрифта), поэтому соседние вкладки не «прыгают»."""

    _TRACK = BORDER  # фон дорожки, на которой лежат вкладки

    def __init__(self, master, icon_name: str, text: str, command: Callable[[], None],
                 base_bg=_TRACK) -> None:
        super().__init__(master, fg_color="transparent", corner_radius=9)
        self.command = command
        self.base_bg = base_bg
        self.active = False
        self.ic = Icon(self, icon_name, 18, "muted", bg=base_bg)
        self.ic.grid(row=0, column=0, padx=(12, 6), pady=7)
        self.lbl = ctk.CTkLabel(self, text=text, font=font(13), text_color=MUTED)
        self.lbl.grid(row=0, column=1, padx=(0, 14))
        for w in (self, self.ic, self.lbl):
            w.bind("<Button-1>", lambda _e: self.command())
            w.bind("<Enter>", lambda _e: self._hover(True))
            w.bind("<Leave>", lambda _e: self._hover(False))
            try:
                w.configure(cursor="hand2")
            except tk.TclError:
                pass

    def set_active(self, on: bool) -> None:
        self.active = on
        # активная — залитая оранжевая плашка с белым текстом: чётко «выбрана»,
        # ярко выделяется на светлой дорожке и оживляет верхнюю панель
        self.configure(fg_color=ACCENT if on else "transparent", border_width=0)
        self.lbl.configure(text_color=ACCENT_TEXT if on else MUTED)
        self.ic.set_tone("on_accent" if on else "muted")
        self.ic.set_bg(ACCENT if on else self.base_bg)

    def _hover(self, on: bool) -> None:
        if self.active:
            return
        # наведение даёт мягкую подсветку плашки — вкладка ощущается нажимаемой
        self.configure(fg_color=HOVER if on else "transparent")
        self.lbl.configure(text_color=TEXT if on else MUTED)
        self.ic.set_tone("text" if on else "muted")
        self.ic.set_bg(HOVER if on else self.base_bg)


class Tooltip:
    """Всплывающая подсказка при наведении — чтобы значки без текста были понятны."""

    def __init__(self, widget, text: str, delay: int = 450) -> None:
        self.widget = widget
        self.text = text
        self.delay = delay
        self._id: Optional[str] = None
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<Button-1>", self._hide, add="+")

    def _schedule(self, _e=None) -> None:
        self._cancel()
        self._id = self.widget.after(self.delay, self._show)

    def _show(self) -> None:
        if self._tip or not self.text:
            return
        try:
            x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2 - 30
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        except tk.TclError:
            return
        self._tip = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{max(0, x)}+{y}")
        tk.Label(tw, text=self.text, bg="#201B17", fg="#F3EEE9",
                 font=(UI_FONT, 9), padx=8, pady=3, bd=0).pack()

    def _hide(self, _e=None) -> None:
        self._cancel()
        if self._tip:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None

    def _cancel(self) -> None:
        if self._id:
            try:
                self.widget.after_cancel(self._id)
            except tk.TclError:
                pass
            self._id = None


class IconSegment(ctk.CTkFrame):
    """Компактный переключатель из одних значков (без текста), например тема
    оформления: авто / светлая / тёмная. Активный значок — белая плашка."""

    def __init__(self, master, options, command: Callable[[str], None], value: str = "",
                 track=BORDER) -> None:
        super().__init__(master, fg_color=track, corner_radius=10)
        self.command = command
        self._track = track
        self.cells: dict[str, tuple] = {}
        for key, icon_name, tip in options:
            cell = ctk.CTkFrame(self, fg_color="transparent", corner_radius=8)
            cell.pack(side="left", padx=2, pady=2)
            ic = Icon(cell, icon_name, 16, "muted", bg=track)
            ic.pack(padx=8, pady=5)
            Tooltip(cell, tip)
            for w in (cell, ic):
                w.bind("<Button-1>", lambda _e, k=key: self._pick(k))
                try:
                    w.configure(cursor="hand2")
                except tk.TclError:
                    pass
            self.cells[key] = (cell, ic)
        self.value = ""
        if value:
            self.set(value)

    def _pick(self, key: str) -> None:
        self.set(key)
        self.command(key)

    def set(self, key: str) -> None:
        self.value = key
        for k, (cell, ic) in self.cells.items():
            on = k == key
            cell.configure(fg_color=CARD if on else "transparent",
                           border_width=1 if on else 0, border_color=BORDER)
            ic.set_tone("accent" if on else "muted")
            ic.set_bg(CARD if on else self._track)


# Блок камер на задней панели: 1 камера (7/8/SE, 6s), 3 камеры (Pro / Pro Max),
# остальное — 2 камеры (X/XS/11/12/13/14/15/16 и Plus-модели с двумя камерами).
_SINGLE_CAM = {"iPhone8,1", "iPhone8,2", "iPhone8,4",                         # 6s / 6s Plus / SE 1
               "iPhone9,1", "iPhone9,3",                                      # 7
               "iPhone10,1", "iPhone10,4",                                    # 8
               "iPhone12,8", "iPhone14,6"}                                     # SE 2 / SE 3
_TRIPLE_CAM = {"iPhone12,3", "iPhone12,5",                                    # 11 Pro / Pro Max
               "iPhone13,3", "iPhone13,4",                                    # 12 Pro / Pro Max
               "iPhone14,2", "iPhone14,3",                                    # 13 Pro / Pro Max
               "iPhone15,2", "iPhone15,3",                                    # 14 Pro / Pro Max
               "iPhone16,1", "iPhone16,2",                                    # 15 Pro / Pro Max
               "iPhone17,1", "iPhone17,2"}                                     # 16 Pro / Pro Max


def camera_layout(product_type: Optional[str]) -> str:
    if product_type in _TRIPLE_CAM:
        return "triple"
    if product_type in _SINGLE_CAM:
        return "single"
    return "dual"


def _round_rect(c: tk.Canvas, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


class PhoneVisual(ctk.CTkCanvas):
    """Векторная задняя панель iPhone: блок камер меняется под модель (1 / 2 / 3 камеры)."""

    _art_cache: dict = {}   # (art_id, theme) -> tk.PhotoImage

    def __init__(self, master, w: int = 132, h: int = 268) -> None:
        bg = ACCENT_SOFT[0 if ctk.get_appearance_mode() == "Light" else 1]
        super().__init__(master, highlightthickness=0, bd=0, bg=bg, width=w, height=h)
        self.base_w, self.base_h = w, h
        self.product: Optional[str] = None
        self.title = ""
        self.connected = False
        self.side = "back"      # сторона iActivator-арта: back / front (можно перевернуть)
        self._has_asset = False  # показывается ли сейчас реалистичный арт (его можно вертеть)
        self._art_ref = None    # держим ссылку на картинку, иначе Tk её соберёт
        self._fit_h = -1        # последняя высота, под которую вписан арт
        self.after(0, self.draw)  # нарисовать силуэт сразу, не показывать белый холст
        self.bind("<Button-1>", lambda _e: self.flip())
        self.bind("<Configure>", self._on_configure)
        try:
            self.configure(cursor="hand2")
        except tk.TclError:
            pass

    def flip(self) -> None:
        """Перевернуть телефон перёд ↔ зад (работает, когда показан реалистичный арт)."""
        if not self._has_asset:
            return
        self.side = "front" if self.side == "back" else "back"
        self.draw()

    def _on_configure(self, ev) -> None:
        """Карточка сжимает строку телефона — перевписываем арт по новой высоте,
        чтобы он уменьшался целиком, а не обрезался."""
        if not self._has_asset or ev.height <= 4:
            return
        if abs(ev.height - self._fit_h) <= 3:
            return
        self._render_asset(ev.width, ev.height)

    _ASSET_H = 300   # желаемая высота телефона в карточке (просторное окно)

    def _load_asset(self, asset_id: str, side: str, target_h: int):
        """Реалистичный iActivator-арт модели (PNG, сторона back/front).

        Исходник крупный (400×800); через PIL ужимаем ровно под target_h —
        телефон всегда виден целиком и чётко, без обрезки.
        """
        target_h = max(24, int(target_h))
        key = ("iact", asset_id, side, target_h)
        img = PhoneVisual._art_cache.get(key)
        if img is None:
            img = False
            path = asset_path(f"phones/{asset_id}_{side}.png")
            try:
                if _HAVE_JELLY_PIL:
                    im = _PILImage.open(path)
                    w, h = im.size
                    target_w = max(1, round(target_h * w / h))
                    im = im.resize((target_w, target_h), _PILImage.LANCZOS)
                    img = _PILImageTk.PhotoImage(im)
                else:  # запасной путь без PIL — приблизительная подвыборка
                    raw = tk.PhotoImage(file=path)
                    factor = max(1, int(round(raw.height() / target_h)))
                    img = raw.subsample(factor, factor) if factor > 1 else raw
            except Exception:  # noqa: BLE001
                img = False
            PhoneVisual._art_cache[key] = img
        return img or None

    def _render_asset(self, w: int, h: int) -> bool:
        """Нарисовать реалистичный арт, вписав его по высоте доступной области."""
        asid = phone_asset_id(self.product)
        if not asid:
            return False
        s = self._scale()
        cap = int(round(self._ASSET_H * s))          # не крупнее желаемого
        th = max(24, min(h - 6, cap))                # и не выше, чем доступно
        img = self._load_asset(asid, self.side, th)
        if img is None:
            return False
        try:
            self.delete("all")
        except tk.TclError:
            return False
        self._art_ref = img
        self.create_image(max(w, img.width()) // 2, h // 2, image=img)
        self._fit_h = h
        return True

    def _load_art(self, art_id: str, theme: str):
        """Картинка задней панели модели (PNG, без PIL — Tk читает PNG), ~230px."""
        key = (art_id, theme)
        img = PhoneVisual._art_cache.get(key)
        if img is None:
            try:
                raw = tk.PhotoImage(file=asset_path(f"phones/{art_id}-{theme}.png"))
                img = raw.subsample(2, 2)   # 460px → 230px
            except Exception:
                img = False                 # нет файла — не пытаться снова
            PhoneVisual._art_cache[key] = img
        return img or None

    def _scale(self) -> float:
        try:
            return ctk.ScalingTracker.get_widget_scaling(self)
        except Exception:
            return 1.0

    def render(self, product_type: Optional[str], title: str, connected: bool = True) -> None:
        self.product, self.title, self.connected = product_type, title or "", connected
        self.draw()

    def draw(self) -> None:
        if not self.winfo_exists():  # холст мог быть уничтожен (смена языка/темы)
            return
        i = 0 if ctk.get_appearance_mode() == "Light" else 1
        s = self._scale()
        W, H = int(self.base_w * s), int(self.base_h * s)
        c = self
        try:
            c.delete("all")
        except tk.TclError:
            return
        c.configure(width=W, height=H, bg=ACCENT_SOFT[i])

        # Если подключена известная модель — показать её реалистичный iActivator-арт
        # (перёд/зад, цвет устройства). Это приоритетнее старого ч/б каталога.
        self._has_asset = False
        if self.connected and phone_asset_id(self.product):
            dh = int(round(self._ASSET_H * s))
            dw = max(1, round(dh * 0.52))            # телефон узкий (≈1:2)
            probe = self._load_asset(phone_asset_id(self.product), self.side, dh)
            if probe is not None:
                self._has_asset = True
                c.configure(width=dw, height=dh)     # запрашиваем просторный слот
                ah = self.winfo_height()
                self._render_asset(self.winfo_width() or dw, ah if ah > 4 else dh)
                return

        # Запасной путь: прежняя векторная картинка из каталога (ч/б, по теме).
        if self.connected:
            aid = phone_art_id(self.product)
            img = self._load_art(aid, "light" if i == 0 else "dark") if aid else None
            if img is not None:
                iw, ih = img.width(), img.height()
                c.configure(width=iw, height=ih)
                self._art_ref = img
                c.create_image(iw // 2, ih // 2, image=img)
                return

        # Задняя панель в ч/б: титановая рамка, стеклянная спинка, блок камер под модель.
        on = self.connected
        rail = ("#B9B9BF", "#45454C")[i]
        rail_in = ("#9C9CA4", "#2A2A2E")[i]
        back = (("#E7E7EB", "#1D1D20")[i] if on else ("#E0E0E3", "#161618")[i])
        bump = (("#DADADE", "#242428")[i] if on else ("#D6D6DA", "#1E1E21")[i])
        glass = ("#17171C", "#070709")[i]      # стекло объектива
        ring = (("#8E8E95", "#54545B")[i] if on else ("#AEAEB4", "#3A3A40")[i])
        inner = ("#2C2C34", "#101014")[i]
        dot = ("#C6C6CC", "#3C3C42")[i]        # вспышка / LiDAR

        def R(x1, y1, x2, y2, r, **kw):
            _round_rect(c, int(x1), int(y1), int(x2), int(y2), int(r), **kw)

        def lens(lx, ly, r):
            c.create_oval(int(lx - r), int(ly - r), int(lx + r), int(ly + r),
                          fill=glass, outline=ring, width=max(1, int(1.5 * s)))
            ir = int(r * 0.42)
            c.create_oval(int(lx - ir), int(ly - ir), int(lx + ir), int(ly + ir), fill=inner, outline="")

        bw = max(2, int(3 * s))     # толщина боковых кнопок
        m = int(9 * s)              # отступ корпуса (есть место под кнопки)

        # боковые кнопки
        R(m - bw, H * 0.29, m + s, H * 0.29 + 13 * s, 2 * s, fill=rail_in)              # действие/бесшумный
        R(m - bw, H * 0.40, m + s, H * 0.40 + 25 * s, 2 * s, fill=rail_in)              # громкость +
        R(m - bw, H * 0.40 + 31 * s, m + s, H * 0.40 + 55 * s, 2 * s, fill=rail_in)     # громкость −
        R(W - m - s, H * 0.35, W - m + bw, H * 0.35 + 40 * s, 2 * s, fill=rail_in)      # питание

        # корпус (рамка) и стеклянная спинка
        R(m, m, W - m, H - m, 30 * s, fill=rail, outline=rail_in, width=max(1, int(s)))
        gp = int(3 * s)
        R(m + gp, m + gp, W - m - gp, H - m - gp, 27 * s, fill=back)

        # блок камер в левом верхнем углу
        layout = camera_layout(self.product) if on else "dual"
        ox, oy = m + gp + int(10 * s), m + gp + int(10 * s)
        if layout == "triple":
            sq = int(52 * s)
            R(ox, oy, ox + sq, oy + sq, 14 * s, fill=bump, outline=rail_in, width=max(1, int(s)))
            lr = int(10 * s)
            lens(ox + 16 * s, oy + 16 * s, lr)
            lens(ox + 16 * s, oy + 36 * s, lr)
            lens(ox + 36 * s, oy + 26 * s, lr)
            c.create_oval(int(ox + sq + 5 * s), int(oy + 8 * s), int(ox + sq + 12 * s), int(oy + 15 * s),
                          fill=dot, outline="")                                          # вспышка
            lens(ox + sq + int(9 * s), oy + int(28 * s), int(5 * s))                     # LiDAR
        elif layout == "dual":
            sq = int(46 * s)
            R(ox, oy, ox + sq, oy + sq, 13 * s, fill=bump, outline=rail_in, width=max(1, int(s)))
            lr = int(10 * s)
            lens(ox + 16 * s, oy + 16 * s, lr)
            lens(ox + 30 * s, oy + 30 * s, lr)
            c.create_oval(int(ox + 30 * s), int(oy + 11 * s), int(ox + 37 * s), int(oy + 18 * s),
                          fill=dot, outline="")                                          # вспышка
        else:  # single
            lr = int(12 * s)
            lx, ly = ox + int(15 * s), oy + int(15 * s)
            R(lx - lr - 6 * s, ly - lr - 6 * s, lx + lr + 6 * s, ly + lr + 6 * s, 12 * s,
              fill=bump, outline=rail_in, width=max(1, int(s)))
            lens(lx, ly, lr)
            c.create_oval(int(lx + lr + 10 * s), int(ly - 3 * s), int(lx + lr + 17 * s), int(ly + 4 * s),
                          fill=dot, outline="")                                          # вспышка


class KVTable(Card):
    """Плотная таблица «параметр: значение» в две колонки пар — как в 3uTools."""

    def __init__(self, master, title: Optional[str] = None) -> None:
        super().__init__(master)
        self.grid_columnconfigure((1, 3), weight=1, uniform="v")
        self.row = 0
        if title:
            ctk.CTkLabel(self, text=title, font=font(13, True), text_color=TEXT, anchor="w").grid(
                row=0, column=0, columnspan=4, sticky="w", padx=16, pady=(15, 12))
            self.row = 1

    def set_rows(self, rows: list[tuple[str, str]]) -> None:
        for w in self.grid_slaves():
            if int(w.grid_info()["row"]) >= self.row:
                w.destroy()
        # группируем по две пары в визуальную строку и ставим тонкую линию между строками
        visual = [rows[i:i + 2] for i in range(0, len(rows), 2)]
        g = self.row
        for vi, pair in enumerate(visual):
            if vi > 0:
                ctk.CTkFrame(self, height=2, corner_radius=0, fg_color=DIVIDER).grid(
                    row=g, column=0, columnspan=4, sticky="ew", padx=16)
                g += 1
            for j, (label, value) in enumerate(pair):
                col = 0 if j == 0 else 2
                ctk.CTkLabel(self, text=label, font=font(12), text_color=MUTED, anchor="w").grid(
                    row=g, column=col, sticky="w", padx=(16, 12), pady=7)
                ctk.CTkLabel(self, text=value, font=font(12, True), text_color=TEXT, anchor="w").grid(
                    row=g, column=col + 1, sticky="w", padx=(0, 16), pady=7)
            g += 1


# ---------- страница «Устройство» (дашборд) ----------

class DevicePage(ctk.CTkFrame):
    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color=BG)
        self.app = app
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # левая панель устройства
        left = Card(self)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_columnconfigure(0, weight=1)
        # Строка-распорка снизу забирает лишнюю высоту окна, поэтому карточка
        # телефона сжимается по содержимому, а кнопки остаются сразу под телефоном
        # (не уезжают к низу и не прячутся на маленьком окне).
        left.grid_rowconfigure(0, weight=1)
        # карточка телефона: устройство, память и кнопки действий — всё вместе,
        # чтобы кнопки были прямо у телефона, а не отрывались вниз
        hero = ctk.CTkFrame(left, fg_color=ACCENT_SOFT, corner_radius=12)
        hero.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        hero.grid_columnconfigure(0, weight=1)
        # телефон — по центру верхней части, описание и кнопки — внизу карточки
        hero.grid_rowconfigure(0, weight=1)
        self.phone = PhoneVisual(hero)
        self.phone.grid(row=0, column=0, sticky="nsew", pady=(10, 4))
        self.name = ctk.CTkLabel(hero, text=tr("Нет устройства", "No device"), font=font(18, True), text_color=TEXT)
        self.name.grid(row=1, column=0, padx=16)
        self.model = ctk.CTkLabel(hero, text="", font=font(12), text_color=MUTED)
        self.model.grid(row=2, column=0, padx=16, pady=(2, 8))
        self.badges = ctk.CTkFrame(hero, fg_color="transparent")
        self.badges.grid(row=3, column=0, pady=(0, 8))
        # полоса заполнения памяти (внутри карточки телефона)
        self.storage = ctk.CTkFrame(hero, fg_color="transparent")
        self.storage.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 8))
        self.storage.grid_columnconfigure(0, weight=1)
        self.storage_lbl = ctk.CTkLabel(self.storage, text="", font=font(11, True), text_color=TEXT, anchor="w")
        self.storage_lbl.grid(row=0, column=0, sticky="ew")
        self.storage_bar = ctk.CTkProgressBar(self.storage, height=10, corner_radius=5,
                                              fg_color=BORDER, progress_color=ACCENT)
        self.storage_bar.grid(row=1, column=0, sticky="ew", pady=(5, 4))
        self.storage_sub = ctk.CTkLabel(self.storage, text="", font=font(10), text_color=MUTED,
                                        anchor="w", justify="left")
        self.storage_sub.grid(row=2, column=0, sticky="w")
        self.storage.grid_remove()
        # кнопки действий — внутри карточки, сразу под устройством
        self.quick = ctk.CTkFrame(hero, fg_color="transparent")
        self.quick.grid(row=5, column=0, sticky="ew", padx=12, pady=(0, 12))
        self.quick.grid_columnconfigure(0, weight=1)
        primary_button(self.quick, tr("Прошить", "Flash"), lambda: app.show_page("fw")).grid(
            row=0, column=0, sticky="ew", pady=3)
        secondary_button(self.quick, tr("Аккумулятор", "Battery"), lambda: app.show_page("battery")).grid(
            row=1, column=0, sticky="ew", pady=3)
        # пустая строка-распорка: сюда уходит лишняя высота, карточка не растягивается
        ctk.CTkFrame(left, fg_color="transparent", height=0).grid(row=1, column=0, sticky="nsew")
        left.configure(width=280)
        left.grid_propagate(False)

        # правая часть: ряд плиток-показателей + плотная таблица.
        # Прокручиваемая — чтобы таблица и карточки (обновление, устранение
        # проблем, режим) помещались при любом размере окна.
        right = ctk.CTkScrollableFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)

        self.tiles = ctk.CTkFrame(right, fg_color="transparent")
        self.tiles.grid(row=0, column=0, sticky="new", pady=(0, 12))
        self.tiles.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="t")
        self.tile_ios = StatTile(self.tiles, "iOS", icon="chip")
        self.tile_ios.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.tile_disk = StatTile(self.tiles, tr("Память", "Storage"), icon="disk")
        self.tile_disk.grid(row=0, column=1, sticky="ew", padx=6)
        self.tile_batt = StatTile(self.tiles, tr("Заряд", "Battery"), icon="battery")
        self.tile_batt.grid(row=0, column=2, sticky="ew", padx=6)
        self.tile_mode = StatTile(self.tiles, tr("Режим", "Mode"), icon="check")
        self.tile_mode.grid(row=0, column=3, sticky="ew", padx=(6, 0))

        # карточка «Доступно обновление iOS» (скрыта, если версия уже свежая)
        self.upd = ctk.CTkFrame(right, fg_color=ACCENT_SOFT, corner_radius=12,
                                border_width=1, border_color=ACCENT)
        self.upd.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        self.upd.grid_columnconfigure(1, weight=1)
        self._upd_iconbox = ctk.CTkFrame(self.upd, width=38, height=38, corner_radius=11, fg_color=CARD)
        self._upd_iconbox.grid(row=0, column=0, rowspan=2, padx=(16, 12), pady=14)
        self._upd_iconbox.grid_propagate(False)
        Icon(self._upd_iconbox, "download", 20, "accent", bg=CARD).place(relx=0.5, rely=0.5, anchor="center")
        self.upd_title = ctk.CTkLabel(self.upd, text="", font=font(15, True), text_color=TEXT, anchor="w")
        self.upd_title.grid(row=0, column=1, sticky="sw", pady=(14, 0))
        self.upd_body = ctk.CTkLabel(self.upd, text="", font=font(12), text_color=MUTED,
                                     anchor="w", justify="left", wraplength=430)
        self.upd_body.grid(row=1, column=1, sticky="nw", pady=(2, 12))
        ufoot = ctk.CTkFrame(self.upd, fg_color="transparent")
        ufoot.grid(row=2, column=1, sticky="w", pady=(0, 14))
        self.upd_btn = primary_button(ufoot, tr("Обновить iOS", "Update iOS"),
                                      lambda: app.fw_page.start_update(), width=200)
        self.upd_btn.pack(side="left")
        link_button(ufoot, tr("Подробнее", "Details"), lambda: app.show_page("fw")).pack(
            side="left", padx=(10, 0))
        self.upd.grid_remove()

        # уведомление о режиме Recovery/DFU (скрыто в обычном режиме)
        self.mode_notice = ctk.CTkFrame(right, fg_color=BADGE["warn"][0], corner_radius=12,
                                        border_width=1, border_color=BORDER)
        self.mode_notice.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        self.mode_notice.grid_columnconfigure(1, weight=1)
        self._mode_icon = Icon(self.mode_notice, "lock", 22, "accent", bg=BADGE["warn"][0])
        self._mode_icon.grid(row=0, column=0, rowspan=2, padx=(16, 12), pady=14)
        self.mode_title = ctk.CTkLabel(self.mode_notice, text="", font=font(15, True),
                                       text_color=TEXT, anchor="w")
        self.mode_title.grid(row=0, column=1, sticky="sw", pady=(14, 0))
        self.mode_body = ctk.CTkLabel(self.mode_notice, text="", font=font(12), text_color=MUTED,
                                      anchor="w", justify="left", wraplength=520)
        self.mode_body.grid(row=1, column=1, sticky="nw", pady=(2, 10))
        mfoot = ctk.CTkFrame(self.mode_notice, fg_color="transparent")
        mfoot.grid(row=2, column=1, sticky="w", pady=(0, 14))
        self.mode_exit_btn = primary_button(mfoot, tr("Вывести из Recovery", "Exit Recovery"),
                                            self._exit_mode, width=190)
        self.mode_exit_btn.pack(side="left")
        link_button(mfoot, tr("Recovery и DFU — как войти", "Recovery & DFU — how to enter"),
                    lambda: InfoDialog(self, tr("Recovery и DFU", "Recovery & DFU"), dfu_guide())).pack(
            side="left", padx=(10, 0))
        self.mode_notice.grid_remove()

        self.info = KVTable(right, tr("Информация об устройстве", "Device information"))
        self.info.grid(row=3, column=0, sticky="new")
        self.hint = ctk.CTkLabel(right, text="", font=font(12), text_color=MUTED, anchor="w",
                                 wraplength=560, justify="left")
        self.hint.grid(row=4, column=0, sticky="nw", pady=10)

        # карточка «Устранение проблем»: сбои/зависания/не включается чинятся прошивкой
        self.fix = Card(right)
        self.fix.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        self.fix.grid_columnconfigure(1, weight=1)
        fbox = ctk.CTkFrame(self.fix, width=38, height=38, corner_radius=11, fg_color=ACCENT_SOFT)
        fbox.grid(row=0, column=0, rowspan=2, padx=(16, 12), pady=(16, 0))
        fbox.grid_propagate(False)
        Icon(fbox, "refresh", 20, "accent", bg=ACCENT_SOFT).place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(self.fix, text=tr("Телефон глючит, зависает или не включается?",
                                       "Phone glitching, freezing or won't turn on?"),
                     font=font(14, True), text_color=TEXT, anchor="w").grid(
            row=0, column=1, sticky="sw", pady=(16, 0))
        ctk.CTkLabel(self.fix, text=tr(
            "Переустановка iOS чинит большинство сбоев: зависания, ошибки, петля загрузки, чёрный экран.",
            "Reinstalling iOS fixes most issues: freezes, errors, boot loop, black screen."),
            font=font(12), text_color=MUTED, anchor="w", justify="left", wraplength=560).grid(
            row=1, column=1, sticky="nw", pady=(1, 10))
        ffoot = ctk.CTkFrame(self.fix, fg_color="transparent")
        ffoot.grid(row=2, column=1, sticky="w", pady=(0, 16))
        primary_button(ffoot, tr("Переустановить iOS", "Reinstall iOS"),
                       lambda: app.fw_page.start_update(), width=210).pack(side="left")
        link_button(ffoot, tr("Чистая прошивка (сброс)", "Clean flash (erase)"),
                    lambda: app.show_page("fw")).pack(side="left", padx=(10, 0))
        self.fix.grid_remove()

        # экран-приветствие виден, пока телефон не подключён
        self.welcome = self._build_welcome(right)
        self.welcome.grid(row=0, column=0, rowspan=6, sticky="nsew")

    def _build_welcome(self, master) -> ctk.CTkFrame:
        w = ctk.CTkFrame(master, fg_color="transparent")
        w.grid_columnconfigure(0, weight=1)
        w.grid_rowconfigure(2, weight=1)

        # приветственный баннер первого запуска — показывается один раз
        self.intro = ctk.CTkFrame(w, fg_color=ACCENT_SOFT, corner_radius=12,
                                  border_width=1, border_color=ACCENT)
        self.intro.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        self.intro.grid_columnconfigure(1, weight=1)
        ibox = ctk.CTkFrame(self.intro, width=42, height=42, corner_radius=12, fg_color=CARD)
        ibox.grid(row=0, column=0, rowspan=2, padx=(16, 12), pady=16)
        ibox.grid_propagate(False)
        Icon(ibox, "phone", 22, "accent", bg=CARD).place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(self.intro, text=tr("Добро пожаловать в iFlasher",
                                         "Welcome to iFlasher"),
                     font=font(16, True), text_color=TEXT, anchor="w").grid(
            row=0, column=1, sticky="sw", pady=(16, 0))
        ctk.CTkLabel(self.intro, text=tr(
            "Обновляет и восстанавливает iOS, шьёт несколько телефонов сразу и проверяет аккумулятор. "
            "Всё — на русском и бесплатно. Подключите iPhone кабелем и нажмите «Обновить».",
            "Updates and restores iOS, flashes several phones at once and checks the battery. "
            "Free and simple. Connect your iPhone with a cable and press \u00abRefresh\u00bb."),
            font=font(12), text_color=MUTED, anchor="w", justify="left", wraplength=560).grid(
            row=1, column=1, sticky="nw", pady=(2, 10))
        ifoot = ctk.CTkFrame(self.intro, fg_color="transparent")
        ifoot.grid(row=2, column=1, sticky="w", pady=(0, 16))
        primary_button(ifoot, tr("Понятно, начать", "Got it, start"), self._dismiss_intro, width=180).pack(side="left")
        link_button(ifoot, tr("Не виден iPhone?", "iPhone not showing up?"),
                    lambda: self.app.show_page("device")).pack(side="left", padx=(10, 0))
        if self.app.cfg.get("seen_intro"):
            self.intro.grid_remove()

        # баннер «другие проекты» — показывается один раз на версию (после обновления)
        self.projects_banner = self._build_projects_banner(w)
        self.projects_banner.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        if self.app.cfg.get("projects_seen") == __version__:
            self.projects_banner.grid_remove()
        else:
            self.app.cfg["projects_seen"] = __version__
            save_config(self.app.cfg)

        inner = ctk.CTkFrame(w, fg_color="transparent")
        inner.grid(row=2, column=0, sticky="nsew")
        inner.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(inner, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 2))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(head, text=tr("С чего начать", "Getting started"), font=font(20, True),
                     text_color=TEXT, anchor="w").grid(row=0, column=0, sticky="w")
        # спокойная медуза-маскот: пустой экран «дышит», пока телефон не подключён
        self.welcome_jelly = JellyfishVisual(head, size=48, bg=BG)
        self.welcome_jelly.grid(row=0, column=1, sticky="e", padx=(8, 2))
        self.welcome_jelly.set_calm(True)
        self.welcome_jelly.start()
        ctk.CTkLabel(inner, text=tr("Подключите iPhone кабелем — или сразу выберите задачу ниже.",
                                    "Connect the iPhone with a cable — or pick a task below."),
                     font=font(12), text_color=MUTED, anchor="w").grid(row=1, column=0, sticky="w", pady=(0, 14))
        steps = Card(inner)
        steps.grid(row=2, column=0, sticky="ew", pady=(0, 16))
        steps.grid_columnconfigure(1, weight=1)
        data = [tr("Подключите iPhone кабелем к компьютеру.", "Connect the iPhone to the computer with a cable."),
                tr("Разблокируйте телефон и нажмите «Доверять».", "Unlock the phone and tap \u00abTrust\u00bb."),
                tr("Нажмите «Обновить» вверху — появится вся информация.",
                   "Press \u00abRefresh\u00bb above — all the info will appear.")]
        for i, t in enumerate(data):
            num = ctk.CTkFrame(steps, width=26, height=26, corner_radius=13, fg_color=ACCENT_SOFT)
            num.grid(row=i, column=0, padx=(14, 10),
                     pady=(14 if i == 0 else 4, 14 if i == len(data) - 1 else 4))
            num.grid_propagate(False)
            ctk.CTkLabel(num, text=str(i + 1), font=font(12, True), text_color=ACCENT).place(
                relx=0.5, rely=0.46, anchor="center")
            ctk.CTkLabel(steps, text=t, font=font(12), text_color=TEXT, anchor="w", justify="left").grid(
                row=i, column=1, sticky="w", padx=(0, 14))
        section_head(inner, tr("Или сразу к задаче", "Or jump to a task")).grid(
            row=3, column=0, sticky="w", pady=(0, 8))
        tiles = ctk.CTkFrame(inner, fg_color="transparent")
        tiles.grid(row=4, column=0, sticky="ew")
        tiles.grid_columnconfigure(0, weight=1)
        items = [("download", tr("Прошить iPhone", "Flash iPhone"),
                  tr("Обновить или восстановить iOS", "Update or restore iOS"), "fw"),
                 ("layers", tr("Несколько устройств", "Several devices"),
                  tr("Прошить партию телефонов сразу", "Flash a batch of phones at once"), "multi"),
                 ("battery", tr("Аккумулятор", "Battery"),
                  tr("Состояние, износ и замена", "Health, wear and replacement"), "battery")]
        for i, (ic, title, sub, key) in enumerate(items):
            ActionTile(tiles, ic, title, sub, lambda k=key: self.app.show_page(k)).grid(
                row=i, column=0, sticky="ew", pady=4)

        # диагностика «не виден iPhone?»
        section_head(inner, tr("Не виден iPhone?", "iPhone not showing up?")).grid(
            row=5, column=0, sticky="w", pady=(18, 8))
        diag = Card(inner)
        diag.grid(row=6, column=0, sticky="ew")
        diag.grid_columnconfigure(1, weight=1)
        checks = [
            tr("Кабель исправен и оригинальный; лучше задний USB-порт, без хаба.",
               "Cable is good and genuine; prefer a rear USB port, no hub."),
            tr("Телефон включён, разблокирован и на нём нажато «Доверять».",
               "Phone is on, unlocked, and \u00abTrust\u00bb was tapped on it."),
            tr("Windows: установлен драйвер Apple (приложение «Apple Devices»).",
               "Windows: the Apple driver is installed (the \u00abApple Devices\u00bb app)."),
            tr("Попробуйте другой кабель и другой порт, затем «Проверить снова».",
               "Try another cable and another port, then \u00abCheck again\u00bb."),
        ]
        for i, t in enumerate(checks):
            Icon(diag, "check", 15, "accent", bg=CARD).grid(
                row=i, column=0, padx=(14, 10), pady=(12 if i == 0 else 4, 4))
            ctk.CTkLabel(diag, text=t, font=font(12), text_color=TEXT, anchor="w", justify="left",
                         wraplength=620).grid(row=i, column=1, sticky="w", padx=(0, 14),
                                              pady=(12 if i == 0 else 4, 4))
        foot = ctk.CTkFrame(diag, fg_color="transparent")
        foot.grid(row=len(checks), column=0, columnspan=2, sticky="w", padx=14, pady=(6, 14))
        primary_button(foot, tr("Проверить снова", "Check again"), self.app.refresh_device,
                       width=170).pack(side="left")
        link_button(foot, tr("Драйверы Apple", "Apple drivers"), self._open_apple_drivers).pack(
            side="left", padx=(10, 0))
        return w

    def _dismiss_intro(self) -> None:
        """Скрыть приветственный баннер и больше не показывать его при запуске."""
        self.app.cfg["seen_intro"] = True
        save_config(self.app.cfg)
        try:
            self.intro.grid_remove()
        except tk.TclError:
            pass

    def _build_projects_banner(self, master) -> ctk.CTkFrame:
        """Баннер со ссылками на другие проекты автора (iActivator и др.).

        Показывается один раз на версию — чтобы напомнить после обновления,
        но не мозолить глаза при каждом запуске."""
        b = ctk.CTkFrame(master, fg_color=ACCENT_SOFT, corner_radius=12,
                         border_width=1, border_color=ACCENT)
        b.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(b, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 2))
        top.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(top, text=tr("Другие наши проекты", "Our other projects"),
                     font=font(15, True), text_color=TEXT, anchor="w").grid(row=0, column=0, sticky="w")
        ctk.CTkButton(top, text="\u2715", width=28, height=28, corner_radius=14,
                      fg_color="transparent", hover_color=CARD, text_color=MUTED,
                      command=self._dismiss_projects).grid(row=0, column=1, sticky="e")
        ctk.CTkLabel(b, text=tr("Возможно, пригодятся — нажмите, чтобы открыть:",
                                "You might find these useful — click to open:"),
                     font=font(11), text_color=MUTED, anchor="w").grid(
            row=1, column=0, sticky="w", padx=14, pady=(0, 8))
        cards = ctk.CTkFrame(b, fg_color="transparent")
        cards.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 12))
        cards.grid_columnconfigure(0, weight=1)
        for i, (name, sub_ru, sub_en, url, logo) in enumerate(OTHER_PROJECTS):
            ProjectCard(cards, name, tr(sub_ru, sub_en), url, logo).grid(
                row=i, column=0, sticky="ew", pady=4)
        return b

    def _dismiss_projects(self) -> None:
        """Скрыть баннер проектов и не показывать до следующего обновления."""
        self.app.cfg["projects_seen"] = __version__
        save_config(self.app.cfg)
        try:
            self.projects_banner.grid_remove()
        except tk.TclError:
            pass

    def _open_apple_drivers(self) -> None:
        from iflasher import drivers
        drivers.open_store()

    def _update_mode_notice(self, d: DeviceState) -> None:
        """Показать понятное пояснение, когда телефон в Recovery или DFU."""
        if d.mode == "Normal":
            self.mode_notice.grid_remove()
            return
        if d.mode == "DFU":
            self.mode_title.configure(text=tr("Телефон в режиме DFU", "Phone is in DFU mode"))
            self.mode_body.configure(text=tr(
                "Экран чёрный — это нормально. В DFU телефон готов к прошивке «с нуля». Выберите "
                "прошивку на вкладке «Прошивка». Чтобы просто выйти из DFU — нажмите кнопку ниже или "
                "зажмите кнопки как при перезагрузке.",
                "The black screen is normal. In DFU the phone is ready for a clean flash. Pick firmware "
                "on the \u00abFirmware\u00bb tab. To simply leave DFU, press the button below or hold the "
                "buttons as for a restart."))
            self.mode_exit_btn.configure(text=tr("Выйти из DFU", "Exit DFU"))
        else:  # Recovery
            self.mode_title.configure(text=tr("Телефон в режиме Recovery", "Phone is in Recovery mode"))
            self.mode_body.configure(text=tr(
                "Виден кабель и значок компьютера. Отсюда можно прошить телефон на вкладке «Прошивка». "
                "Чтобы вернуть обычную загрузку без прошивки — нажмите «Вывести из Recovery».",
                "You see a cable and a computer icon. From here you can flash the phone on the "
                "\u00abFirmware\u00bb tab. To boot normally without flashing, press \u00abExit Recovery\u00bb."))
            self.mode_exit_btn.configure(text=tr("Вывести из Recovery", "Exit Recovery"))
        self.mode_notice.grid()

    def _exit_mode(self) -> None:
        self.mode_exit_btn.configure(state="disabled")
        self.app.bg.run(exit_recovery,
                        lambda _r: (self.app.after(1500, self.app.refresh_device),
                                    self.mode_exit_btn.configure(state="normal")),
                        lambda _e: self.mode_exit_btn.configure(state="normal"))

    def _update_upgrade_card(self, d: DeviceState) -> None:
        """Показать «Доступно обновление iOS», если есть более свежая версия.

        Основной источник — онлайн-каталог ipsw.me (новейшая подписанная версия).
        Если каталог недоступен (нет сети) — офлайн-резерв: самая свежая уже
        СКАЧАННАЯ прошивка для этой модели, новее текущей iOS.
        """
        cur = d.ios_version or ""
        new_ver = None
        rfw = latest_signed(self.app.remote) if self.app.remote else None
        if rfw is not None:
            new_ver = rfw.version
        else:
            try:
                locals_ = [f for f in self.app.fw_page.firmware_pool() if f.fits(d.product_type)]
                if locals_:
                    new_ver = max(locals_, key=lambda f: f.version_tuple).version
            except Exception:
                new_ver = None
        show = bool(d.mode == "Normal" and new_ver and cur
                    and version_tuple(new_ver) > version_tuple(cur))
        if not show:
            self.upd.grid_remove()
            self._upd_ready = False
            return
        self.upd_title.configure(text=tr("Доступно обновление iOS", "iOS update available"))
        self.upd_body.configure(text=tr(
            f"Сейчас iOS {cur} — доступна iOS {new_ver}. Обновление сохранит ваши данные.",
            f"Current iOS {cur} — iOS {new_ver} is available. The update keeps your data."))
        self.upd_btn.configure(text=tr(f"Обновить до iOS {new_ver}", f"Update to iOS {new_ver}"))
        first = not getattr(self, "_upd_ready", False)
        self.upd.grid()
        self._upd_ready = True
        if first:
            reveal(self.upd, top=0, bottom=12, drop=14)
            self._pulse_upd_icon()

    def _pulse_upd_icon(self) -> None:
        """Мягкий «вдох» значка обновления — привлекает внимание без навязчивости."""
        box = self._upd_iconbox
        hot = _mix(CARD, ACCENT, 0.28)

        def pulse(n: int) -> None:
            try:
                if n <= 0 or not box.winfo_exists():
                    box.configure(fg_color=CARD)
                    return
            except tk.TclError:
                return
            tween(box, 380, lambda p: box.configure(fg_color=_mix(CARD, hot, p)),
                  done=lambda: tween(box, 380, lambda p: box.configure(fg_color=_mix(hot, CARD, p)),
                                     done=lambda: box.after(140, lambda: pulse(n - 1))))

        pulse(2)

    def update_device(self, d: Optional[DeviceState]) -> None:
        for w in self.badges.winfo_children():
            w.destroy()
        if not d:
            self.phone.render(None, "", connected=False)
            self.name.configure(text=tr("Нет устройства", "No device"))
            self.model.configure(text="")
            self.info.set_rows([])
            self.badges.grid_remove()   # пустой фрейм иначе занимает 200px и отрывает кнопки вниз
            self.storage.grid_remove()
            self.info.grid_remove()
            self.hint.grid_remove()
            self.tiles.grid_remove()
            self.mode_notice.grid_remove()
            self.upd.grid_remove()
            self.fix.grid_remove()
            self._upd_ready = False
            self._dev_shown = False
            self.welcome.grid()
            if hasattr(self, "welcome_jelly"):
                self.welcome_jelly.start()   # экран снова виден — оживляем медузу
            return
        first = not getattr(self, "_dev_shown", False)   # первое появление после «не подключено»
        self._dev_shown = True
        self.welcome.grid_remove()
        if hasattr(self, "welcome_jelly"):
            self.welcome_jelly.stop()        # экран скрыт — не тратим CPU
        self.badges.grid()
        self.tiles.grid()
        self.info.grid()
        self.hint.grid()
        self.fix.grid()
        if first and not REDUCE_MOTION:
            # карточки устройства мягко «въезжают» при подключении телефона
            reveal(self.tiles, top=0, bottom=12, drop=16)
            reveal(self.info, top=0, bottom=0, drop=18)
        self._update_mode_notice(d)
        self._update_upgrade_card(d)
        # плитки-показатели
        self.tile_ios.set("iOS", d.ios_version or "—")
        self.tile_disk.set(tr("Память", "Storage"),
                           human_size(d.disk_capacity) if d.disk_capacity else "—")
        if d.battery_level is not None:
            self.tile_batt.set(tr("Заряд", "Battery"), f"{d.battery_level}%",
                               "ok" if d.battery_level >= 30 else "bad")
        else:
            self.tile_batt.set(tr("Заряд", "Battery"), "—")
        self.tile_mode.set(tr("Режим", "Mode"),
                           tr("Обычный", "Normal") if d.mode == "Normal" else d.mode,
                           "ok" if d.mode == "Normal" else "warn")
        self.phone.render(d.product_type, f"iOS {d.ios_version}" if d.ios_version else "", connected=True)
        mname = model_name(d.product_type)
        title = d.name or mname
        self.name.configure(text=title)
        # не дублируем: подпись с моделью показываем, только если она отличается от названия
        self.model.configure(text="" if title == mname else mname)
        Badge(self.badges, tr("Обычный режим", "Normal mode") if d.mode == "Normal"
              else tr(f"Режим {d.mode}", f"{d.mode} mode"),
              "ok" if d.mode == "Normal" else "warn").pack(side="left", padx=3)
        if d.battery_level is not None:
            Badge(self.badges, tr(f"Заряд {d.battery_level}%", f"Battery {d.battery_level}%"),
                  "ok" if d.battery_level >= 30 else "bad").pack(side="left", padx=3)
        self.hint.configure(text="")
        # полоса памяти
        if d.disk_capacity and d.disk_available is not None:
            used = d.disk_capacity - d.disk_available
            frac = max(0.0, min(1.0, used / d.disk_capacity))
            scol = BADGE["bad"][1] if frac >= 0.9 else BADGE["warn"][1] if frac >= 0.75 else ACCENT
            pct = round(frac * 100)
            self.storage_lbl.configure(text=tr(f"Память iPhone — {pct}% занято",
                                               f"iPhone storage — {pct}% used"))
            self.storage_bar.configure(progress_color=scol)
            self.storage_bar.set(frac)
            self.storage_sub.configure(text=tr(
                f"{human_size(used)} из {human_size(d.disk_capacity)} · свободно {human_size(d.disk_available)}",
                f"{human_size(used)} of {human_size(d.disk_capacity)} · {human_size(d.disk_available)} free"))
            self.storage.grid()
        else:
            self.storage.grid_remove()
        disk = human_size(d.disk_capacity) if d.disk_capacity else "—"
        activation = {"Activated": tr("Активирован", "Activated"),
                      "Unactivated": tr("Не активирован", "Not activated")}.get(d.activation, d.activation or "—")
        self.info.set_rows([
            (tr("Модель", "Model"), model_name(d.product_type)),
            (tr("Идентификатор", "Identifier"), d.product_type or "—"),
            (tr("Номер модели", "Model number"), d.model_number or "—"),
            ("iOS", d.ios_version or "—"),
            (tr("Сборка", "Build"), d.build or "—"),
            (tr("Режим", "Mode"), d.mode),
            (tr("Активация", "Activation"), activation),
            (tr("Серийный номер", "Serial number"), d.serial or "—"),
            ("ECID", d.ecid_hex or "—"),
            (tr("Регион", "Region"), d.region or "—"),
            (tr("Накопитель", "Storage"), disk),
            (tr("Свободно", "Free"), human_size(d.disk_available) if d.disk_available is not None else "—"),
            ("UDID", d.udid or "—"),
            (tr("Заряд", "Battery"), f"{d.battery_level}%" if d.battery_level is not None else "—"),
        ])


# ---------- страница «Прошивка» (таблица) ----------

TABLE_COL_WIDTHS = [26, 90, 90, 80, 0, 170]


def _col_titles() -> list[str]:
    return ["", tr("Версия", "Version"), tr("Сборка", "Build"), tr("Размер", "Size"),
            tr("Модели", "Models"), tr("Статус", "Status")]


def _smooth_byte_rate(owner, what: str, done: int) -> float:
    """Сглаженная скорость (байт/с) по приращению за время.

    Таймер сбрасывается на новом этапе (what меняется) или новом файле
    (счётчик байт пошёл назад). Состояние хранится на объекте owner."""
    now = time.perf_counter()
    if what != getattr(owner, "_db_what", None) or done < getattr(owner, "_db_done", 0):
        owner._db_what = what
        owner._db_rate = 0.0
        owner._db_lt = now
        owner._db_lb = done
    owner._db_done = done
    dt = now - getattr(owner, "_db_lt", now)
    if dt >= 0.4:
        inst = (done - getattr(owner, "_db_lb", done)) / dt
        prev = getattr(owner, "_db_rate", 0.0)
        owner._db_rate = inst if prev <= 0 else prev * 0.7 + inst * 0.3
        owner._db_lt = now
        owner._db_lb = done
    return getattr(owner, "_db_rate", 0.0)


class FirmwarePage(ctk.CTkFrame):
    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color=BG)
        self.app = app
        self.cfg = app.cfg
        self.library: list[IpswInfo] = []
        self.manual: list[IpswInfo] = []  # файлы, выбранные вручную (разовые)
        self.rows: list[ctk.CTkFrame] = []
        self.selected: Optional[IpswInfo] = None
        self.filter_text = ""
        self.busy = False
        self.cancel_requested = False
        self._dive = None            # сцена погружения (создаётся при первой прошивке)
        self._dive_active = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # единый тулбар: заголовок · поиск · «Добавить ▾» · папка · обновить
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(bar, text=tr("Доступные прошивки", "Available firmware"), font=font(15, True),
                     text_color=TEXT).grid(row=0, column=0, sticky="w")
        self.search = ctk.CTkEntry(bar, placeholder_text=tr("Поиск версии…", "Search version…"),
                                   font=font(12), width=190, height=32, corner_radius=8,
                                   fg_color=CARD, border_color=BORDER)
        self.search.grid(row=0, column=1, sticky="w", padx=(12, 0))
        self.search.bind("<KeyRelease>", self._on_search)
        # правая группа: «Добавить ▾» + папка (путь · ссылка) + обновить — тесно сгруппированы
        right = ctk.CTkFrame(bar, fg_color="transparent")
        right.grid(row=0, column=3, sticky="e")
        add_label = tr("＋ Добавить прошивку  ▾", "＋ Add firmware  ▾")
        self._add_btn = secondary_button(right, add_label, self._open_add_menu, width=210)
        self._add_btn.pack(side="left", padx=(0, 18))
        if getattr(app, "_dnd_ok", False):
            Tooltip(self._add_btn, tr("Добавить .ipsw — или просто перетащите файл в окно.",
                                      "Add an .ipsw — or just drag a file into the window."))
        self.folder_lbl = ctk.CTkLabel(right, text="", font=font(11), text_color=MUTED, anchor="e")
        self.folder_lbl.pack(side="left", padx=(0, 8))
        self._folder_link = link_button(right, tr("Папка", "Folder"), self.choose_folder)
        self._folder_link.pack(side="left", padx=(0, 8))
        self._folder_tip = Tooltip(self._folder_link, "")
        link_button(right, tr("Обновить", "Refresh"), self.scan).pack(side="left")
        self.app.enable_ipsw_drop(self, self._on_drop_ipsw)

        # таблица
        table = Card(self)
        table.grid(row=2, column=0, sticky="nsew")
        table.grid_columnconfigure(0, weight=1)
        table.grid_rowconfigure(1, weight=1)
        header = ctk.CTkFrame(table, fg_color="transparent", height=30)
        header.grid(row=0, column=0, sticky="ew", padx=4, pady=(6, 0))
        for i, (title, w) in enumerate(zip(_col_titles(), TABLE_COL_WIDTHS)):
            header.grid_columnconfigure(i, weight=1 if w == 0 else 0, minsize=w)
            ctk.CTkLabel(header, text=title, font=font(11, True), text_color=MUTED, anchor="w").grid(
                row=0, column=i, sticky="w", padx=10)
        self.banner = ctk.CTkLabel(table, text="", font=font(11), corner_radius=6, anchor="w", justify="left",
                                   fg_color=BADGE["warn"][0], text_color=BADGE["warn"][1], wraplength=680)
        self.list = ctk.CTkScrollableFrame(table, fg_color="transparent")
        self.list.grid(row=1, column=0, sticky="nsew", padx=4, pady=4)
        self.list.grid_columnconfigure(0, weight=1)

        # нижняя панель: «К установке» (что ставим) + кнопки действий в одной строке
        self.hero = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14,
                                 border_width=1, border_color=BORDER)
        self.hero.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        self.hero.grid_columnconfigure(1, weight=1)
        hbox = ctk.CTkFrame(self.hero, width=44, height=44, corner_radius=11, fg_color=ACCENT)
        hbox.grid(row=0, column=0, padx=(14, 12), pady=12)
        hbox.grid_propagate(False)
        Icon(hbox, "download", 22, "on_accent", bg=ACCENT).place(relx=0.5, rely=0.5, anchor="center")
        info = ctk.CTkFrame(self.hero, fg_color="transparent")
        info.grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(info, text=tr("К установке", "To install"), font=font(10, True),
                     text_color=MUTED, anchor="w").pack(anchor="w")
        line = ctk.CTkFrame(info, fg_color="transparent")
        line.pack(anchor="w", pady=(1, 0))
        self.hero_line = ctk.CTkLabel(line, text="—", font=font(13, True), text_color=TEXT, anchor="w")
        self.hero_line.pack(side="left")
        self.hero_badges = ctk.CTkFrame(line, fg_color="transparent")
        self.hero_badges.pack(side="left", padx=(8, 0))
        btns = ctk.CTkFrame(self.hero, fg_color="transparent")
        btns.grid(row=0, column=2, padx=12, pady=10)
        self.update_btn = primary_button(btns, tr("Обновить iOS — данные сохранятся", "Update iOS — data is kept"),
                                         lambda: self.flash(Mode.UPDATE), width=300)
        self.update_btn.pack(side="left", padx=(0, 8))
        self.erase_btn = secondary_button(btns, tr("Восстановить со сбросом", "Restore with erase"),
                                          lambda: self.flash(Mode.ERASE), danger=True, width=210)
        self.erase_btn.pack(side="left")
        row2 = ctk.CTkFrame(self, fg_color="transparent")
        row2.grid(row=5, column=0, sticky="ew", pady=(4, 0))
        link_button(row2, tr("Войти в Recovery", "Enter Recovery"), self.do_enter_recovery).pack(side="left")
        link_button(row2, tr("Выйти из Recovery", "Exit Recovery"), self.do_exit_recovery).pack(side="left")
        link_button(row2, tr("Recovery / DFU — помощь", "Recovery / DFU — help"),
                    lambda: InfoDialog(self, tr("Recovery и DFU", "Recovery & DFU"), dfu_guide())).pack(side="left")
        self.fast_var = ctk.BooleanVar(value=bool(self.cfg.get("fast_mode", False)))
        ctk.CTkCheckBox(row2, text=tr("Быстрый режим", "Fast mode"), variable=self.fast_var, command=self.toggle_fast,
                        font=font(12), checkbox_width=18, checkbox_height=18, corner_radius=4,
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT).pack(side="right")
        self.status = ctk.CTkLabel(self, text="", font=font(11), text_color=MUTED, anchor="w")
        self.status.grid(row=6, column=0, sticky="ew")

        # прогресс
        self.prog = Card(self)
        self.prog.grid_columnconfigure(1, weight=1)
        pbox = self._pbox = ctk.CTkFrame(self.prog, width=60, height=60, corner_radius=15, fg_color=ACCENT_SOFT)
        pbox.grid(row=0, column=0, rowspan=2, padx=(16, 14), pady=(16, 0))
        pbox.grid_propagate(False)
        # медуза-маскот: плавает во время прошивки, ускоряется на событиях прогресса
        self.prog_jelly = JellyfishVisual(pbox, size=54, color=ACCENT, bg=ACCENT_SOFT)
        self.prog_jelly.place(relx=0.5, rely=0.5, anchor="center")
        self.prog_title = ctk.CTkLabel(self.prog, text="", font=font(15, True), text_color=TEXT, anchor="w")
        self.prog_title.grid(row=0, column=1, sticky="sw", pady=(16, 0))
        self.prog_pct = ctk.CTkLabel(self.prog, text="", font=font(26, True), text_color=ACCENT)
        self.prog_pct.grid(row=0, column=2, rowspan=2, padx=16)
        self.prog_sub = ctk.CTkLabel(self.prog, text="", font=font(12), text_color=MUTED, anchor="w")
        self.prog_sub.grid(row=1, column=1, sticky="nw", pady=(0, 2))
        self.prog_bar = ctk.CTkProgressBar(self.prog, height=10, corner_radius=5, progress_color=ACCENT)
        self.prog_bar.grid(row=2, column=0, columnspan=3, sticky="ew", padx=16, pady=10)
        # постоянное предупреждение во время прошивки
        warn = ctk.CTkFrame(self.prog, fg_color=BADGE["warn"][0], corner_radius=8)
        warn.grid(row=3, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 8))
        warn.grid_columnconfigure(1, weight=1)
        Icon(warn, "info", 15, "text", bg=BADGE["warn"][0]).grid(row=0, column=0, padx=(10, 8), pady=7)
        ctk.CTkLabel(warn, text=tr("Не отключайте телефон и не выключайте компьютер до конца.",
                                   "Do not disconnect the phone or turn off the computer until it finishes."),
                     font=font(11, True), text_color=BADGE["warn"][1], anchor="w", justify="left").grid(
            row=0, column=1, sticky="w", pady=7, padx=(0, 10))
        pb = ctk.CTkFrame(self.prog, fg_color="transparent")
        pb.grid(row=4, column=0, columnspan=3, sticky="ew", padx=10, pady=(0, 8))
        self.log_btn = link_button(pb, tr("Подробности ▾", "Details ▾"), self.toggle_log)
        self.log_btn.pack(side="left")
        self.cancel_btn = link_button(pb, tr("Отмена", "Cancel"), self.request_cancel)
        self.cancel_btn.pack(side="right")
        self.log = ctk.CTkTextbox(self.prog, height=130, font=mono(11), fg_color=BG, corner_radius=8,
                                  state="disabled")
        self.log_visible = False

        self.set_folder_label(self.cfg.get("library", ""))
        if self.cfg.get("library"):
            self.after(300, self.scan)
        self.render_list()

    # --- служебное ---
    def set_folder_label(self, folder: str) -> None:
        if not folder:
            self.folder_lbl.configure(text=tr("папка не выбрана", "no folder selected"),
                                      text_color=BADGE["warn"][1])
            self._folder_tip.text = tr("Папка с прошивками не выбрана — нажмите, чтобы указать.",
                                       "No firmware folder selected — click to choose one.")
        else:
            short = os.path.basename(folder.rstrip("/\\")) or folder
            self.folder_lbl.configure(text=short if len(short) <= 28 else "…" + short[-27:],
                                      text_color=MUTED)
            self._folder_tip.text = folder

    def _open_add_menu(self) -> None:
        """Выпадающее меню кнопки «＋ Добавить прошивку ▾»."""
        def c(col):
            i = 0 if ctk.get_appearance_mode() == "Light" else 1
            return col[i] if isinstance(col, (list, tuple)) else col
        m = tk.Menu(self, tearoff=0, bd=0, relief="flat",
                    bg=c(CARD), fg=c(TEXT), activebackground=c(ACCENT), activeforeground=c(ACCENT_TEXT))
        m.add_command(label=tr("  Выбрать файл .ipsw…", "  Choose .ipsw file…"), command=self.open_file)
        m.add_command(label=tr("  Скачать новейшую для телефона", "  Download latest for phone"),
                      command=self.download_latest)
        m.add_separator()
        m.add_command(label=tr("  Каталог загрузок…", "  Download catalog…"), command=self.open_download_center)
        b = self._add_btn
        try:
            m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + 2)
        finally:
            m.grab_release()

    def show_banner(self, text: str) -> None:
        if text:
            self.banner.configure(text="  " + text.replace("\n", "\n  "))
            self.banner.grid(row=2, column=0, sticky="ew", padx=6, pady=(0, 6), ipady=6)
        else:
            self.banner.grid_remove()

    def write_log(self, line: str) -> None:
        if self._dive_active and self._dive is not None:
            self._dive.log_line(line)
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 2000:
            self.log.delete("1.0", "500.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def toggle_log(self) -> None:
        self.log_visible = not self.log_visible
        if self.log_visible:
            self.log.grid(row=5, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 14))
            self.log_btn.configure(text=tr("Скрыть ▴", "Hide ▴"))
        else:
            self.log.grid_remove()
            self.log_btn.configure(text=tr("Подробности ▾", "Details ▾"))

    def _hide_prog(self) -> None:
        if self.busy:
            return
        self.prog_jelly.stop()
        self.prog_jelly.reset_mood()
        self.prog.grid_remove()

    # --- сцена погружения (фон во время прошивки) ---
    def _use_dive(self) -> bool:
        """Сцену «Кусто» показываем только если выбрана в настройках; иначе — медуза."""
        return self.app.cfg.get("mascot") == "cousteau"

    def _start_dive(self, title: str) -> None:
        if self._dive is None:
            self._dive = DiveVisual(self, self)
        # компактная карточка снизу (не на всё окно) — список прошивок остаётся виден
        self._dive.configure(height=180)
        self._dive.grid(row=7, column=0, sticky="ew", pady=(10, 14))
        self._dive.begin(title)
        self._dive_active = True

    def _hide_dive(self) -> None:
        if self.busy:
            return
        if self._dive is not None:
            self._dive.hide()
            self._dive.grid_remove()
        self._dive_active = False

    def set_busy(self, busy: bool, title: str = "", outcome: str = "") -> None:
        self.busy = busy
        self.cancel_requested = False
        self.update_btn.configure(state="disabled" if busy else "normal")
        self.erase_btn.configure(state="disabled" if busy else "normal")
        if busy:
            self._flash_t0 = time.perf_counter()
            self._eta = None
            self._eta_samples = []
            self._pct_shown = 0.0
            self._overall_shown = 0.0
            self._last_step = None
            if _HAVE_JELLY_PIL and self._use_dive():
                self._start_dive(title)
                return
            # по умолчанию (и без Pillow) — карточка прогресса с медузой-маскотом
            self.prog_title.configure(text=title)
            self.prog_sub.configure(text="")
            self.prog_pct.configure(text="")
            self.prog_bar.set(0)
            self.log.configure(state="normal")
            self.log.delete("1.0", "end")
            self.log.configure(state="disabled")
            self.prog.grid(row=7, column=0, sticky="ew", pady=(10, 0))
            reveal(self.prog, 10, 0)
            self.prog_jelly.start()
            return
        if self._dive_active and self._dive is not None:
            # завершение на сцене погружения
            if outcome == "ok":
                self._dive.finish("ok", tr("Готово — iOS установлена", "Done — iOS installed"),
                                  tr("Можно отключать устройство.", "You can disconnect the device."))
                self.after(4500, self._hide_dive)
            elif outcome == "bad":
                self._dive.finish("bad", tr("Прошивка прервана", "Flashing interrupted"),
                                  tr("Не удалось завершить — смотрите журнал.",
                                     "Could not finish — see the log."))
                self.after(6000, self._hide_dive)
            else:
                self._hide_dive()
            return
        if outcome == "ok":
            self.prog_bar.set(1.0)
            self.prog_pct.configure(text="100%")
            self.prog_jelly.celebrate()
            self.after(4500, self._hide_prog)
        elif outcome == "bad":
            self.prog_jelly.droop()
            self.after(5000, self._hide_prog)
        else:
            self.prog_jelly.stop()
            self.prog.grid_remove()

    def request_cancel(self) -> None:
        if messagebox.askyesno(tr("Отмена", "Cancel"),
                               tr("Прервать? Если запись уже началась, телефон останется в режиме "
                                  "Recovery и прошивку нужно будет повторить.",
                                  "Abort? If writing has already started, the phone will stay in "
                                  "Recovery mode and flashing will have to be repeated.")):
            self.cancel_requested = True

    # --- устройство (обновляется из App) ---
    def on_device(self) -> None:
        self.render_list()

    @property
    def bg(self) -> Background:
        return self.app.bg

    # --- ручной выбор одного файла ---
    def open_file(self) -> None:
        path = filedialog.askopenfilename(title=tr("Выберите файл прошивки", "Choose a firmware file"),
                                          filetypes=[(tr("Прошивка iOS", "iOS firmware"), "*.ipsw")])
        if path:
            self.add_ipsw(path)

    def _on_drop_ipsw(self, event) -> None:
        """Обработка перетаскивания файлов в окно: берём первый .ipsw."""
        try:
            paths = list(self.tk.splitlist(event.data))
        except tk.TclError:
            paths = [event.data]
        for p in paths:
            if str(p).lower().endswith(".ipsw"):
                self.app.show_page("fw")
                self.add_ipsw(p)
                return
        messagebox.showinfo(tr("Файл прошивки", "Firmware file"),
                            tr("Перетащите файл .ipsw.", "Drag an .ipsw file."))

    def add_ipsw(self, path: str) -> None:
        """Добавляет файл .ipsw в список (из диалога или перетаскиванием)."""
        if not str(path).lower().endswith(".ipsw"):
            messagebox.showerror(tr("Файл прошивки", "Firmware file"),
                                 tr("Нужен файл .ipsw.", "An .ipsw file is required."))
            return
        try:
            fw = inspect_ipsw(path)
        except IpswError as e:
            messagebox.showerror(tr("Файл прошивки", "Firmware file"), str(e))
            return
        d = self.app.device
        if d and d.product_type and not fw.fits(d.product_type):
            if not messagebox.askyesno(tr("Другая модель", "Different model"),
                                       tr(f"Эта прошивка для {', '.join(fw.product_types)}, "
                                          f"а подключён {d.product_type}. Всё равно добавить?",
                                          f"This firmware is for {', '.join(fw.product_types)}, "
                                          f"but {d.product_type} is connected. Add it anyway?")):
                return
        self.manual = [f for f in self.manual if f.path != fw.path] + [fw]
        self.render_list()
        for row in self.rows:
            if getattr(row, "fw", None) is fw:
                self.select_row(row, fw)
        self.status.configure(text=tr(f"Добавлен файл: {fw.path.name} (iOS {fw.version})",
                                      f"Added file: {fw.path.name} (iOS {fw.version})"))

    # --- библиотека ---
    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(title=tr("Папка с прошивками .ipsw", "Folder with .ipsw firmware"))
        if folder:
            self.cfg["library"] = folder
            save_config(self.cfg)
            self.set_folder_label(folder)
            self.scan()

    def scan(self) -> None:
        folder = self.cfg.get("library", "")
        if not folder:
            self.choose_folder()
            return
        self.status.configure(text=tr("Поиск прошивок…", "Searching for firmware…"))

        def work():
            items, errors = scan_library(folder)
            return items, errors, library_warnings(folder)

        def done(res):
            self.library, errors, warns = res
            self.show_banner("\n".join(warns + errors))
            self.status.configure(text=tr(f"В папке прошивок: {len(self.library)}",
                                          f"Firmware in folder: {len(self.library)}"))
            self.render_list()

        self.bg.run(work, done, lambda e: (self.status.configure(text=""), self.show_banner(str(e))))

    def _on_search(self, _e=None) -> None:
        q = self.search.get().strip().lower()
        if q == self.filter_text:
            return
        self.filter_text = q
        self.render_list()

    def _clear_search(self) -> None:
        self.search.delete(0, "end")
        self.filter_text = ""
        self.render_list()

    def _match_filter(self, fw: IpswInfo) -> bool:
        q = self.filter_text
        if not q:
            return True
        hay = f"ios {fw.version} {fw.build} " + " ".join(model_name(t) for t in fw.product_types)
        return q in hay.lower()

    def visible_firmwares(self) -> list[IpswInfo]:
        d = self.app.device
        if d and d.product_type:
            items = for_device(self.library, d.product_type)
        else:
            items = sorted(self.library, key=lambda i: i.version_tuple, reverse=True)
        # добавленные вручную файлы показываем всегда (даже если не из папки / другой модели)
        paths = {i.path for i in items}
        extra = [f for f in self.manual if f.path not in paths]
        allf = sorted(items + extra, key=lambda i: i.version_tuple, reverse=True)
        return [f for f in allf if self._match_filter(f)]

    def firmware_pool(self) -> list[IpswInfo]:
        """Все известные прошивки (библиотека + добавленные вручную), без привязки к модели.
        Нужно вкладке «Несколько», чтобы подобрать список под каждый телефон отдельно."""
        paths: set = set()
        pool: list[IpswInfo] = []
        for f in list(self.library) + list(self.manual):
            if f.path not in paths:
                paths.add(f.path)
                pool.append(f)
        return sorted(pool, key=lambda i: i.version_tuple, reverse=True)

    def render_list(self) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = []
        items = self.visible_firmwares()
        signed = self.app.signed
        if not items:
            empty = ctk.CTkFrame(self.list, fg_color="transparent")
            empty.grid(row=0, column=0, pady=30)
            if self.filter_text:
                ctk.CTkLabel(empty, text=tr("Ничего не найдено", "Nothing found"),
                             font=font(14, True), text_color=TEXT).pack()
                ctk.CTkLabel(empty, text=tr(f"По запросу «{self.filter_text}» прошивок нет. Измените запрос.",
                                            f"No firmware for \u00ab{self.filter_text}\u00bb. Change the query."),
                             font=font(12), text_color=MUTED).pack(pady=(4, 12))
                link_button(empty, tr("Сбросить поиск", "Clear search"), self._clear_search).pack()
                self.selected = None
                self.hero.grid_remove()
                return
            ctk.CTkLabel(empty, text=tr("Подходящих прошивок нет", "No matching firmware"),
                         font=font(14, True), text_color=TEXT).pack()
            hint = (tr("Выберите папку с .ipsw (можно на внешнем диске).",
                       "Choose a folder with .ipsw files (an external drive is fine).")
                    if not self.cfg.get("library")
                    else tr("Скачайте новейшую iOS для этого iPhone.", "Download the latest iOS for this iPhone."))
            ctk.CTkLabel(empty, text=hint, font=font(12), text_color=MUTED).pack(pady=(4, 12))
            (primary_button(empty, tr("Выбрать папку", "Choose folder"), self.choose_folder, width=180)
             if not self.cfg.get("library") else
             primary_button(empty, tr("Скачать новейшую", "Download latest"), self.download_latest, width=200)).pack()
            self.selected = None
            self.hero.grid_remove()
            return
        self.hero.grid()
        newest = next((f for f in items if signed and f.build in signed), None)
        self._newest = newest
        for i, fw in enumerate(items):
            row = self._make_row(fw, None if signed is None else fw.build in signed, fw is newest, i)
            row.grid(row=i, column=0, sticky="ew", pady=1)
            self.rows.append(row)
        self.select_row(self.rows[0], items[0])

    def _make_row(self, fw: IpswInfo, signed: Optional[bool], newest: bool, idx: int) -> ctk.CTkFrame:
        row = ctk.CTkFrame(self.list, fg_color=STRIPE if idx % 2 else CARD, corner_radius=6, height=40)
        row.fw = fw  # type: ignore[attr-defined]
        models = sorted({model_name(t) for t in fw.product_types})
        models_text = ", ".join(models[:2]) + (f" +{len(models) - 2}" if len(models) > 2 else "")
        cells = ["", f"iOS {fw.version}", fw.build, human_size(fw.size), models_text, ""]
        for i, (text, w) in enumerate(zip(cells, TABLE_COL_WIDTHS)):
            row.grid_columnconfigure(i, weight=1 if w == 0 else 0, minsize=w)
            if i == 0:
                dot = ctk.CTkFrame(row, width=15, height=15, corner_radius=8, fg_color="transparent",
                                   border_width=1, border_color=DIVIDER)
                dot.grid(row=0, column=0, padx=(10, 0), pady=12)
                dot.grid_propagate(False)
                chk = ctk.CTkLabel(dot, text="", font=font(10, True), text_color=ACCENT_TEXT)
                chk.place(relx=0.5, rely=0.5, anchor="center")
                row._dot, row._chk = dot, chk  # type: ignore[attr-defined]
            elif i == 5:
                status = ctk.CTkFrame(row, fg_color="transparent")
                status.grid(row=0, column=5, sticky="w", padx=8)
                if newest:
                    Badge(status, tr("Новейшая", "Latest"), "accent").pack(side="left", padx=1)
                if signed is None:
                    d = ctk.CTkLabel(status, text="—", font=font(12), text_color=MUTED)
                    d.pack(side="left", padx=3)
                    Tooltip(d, tr("Подпись не проверена — нажмите «Обновить» или подключите iPhone.",
                                  "Signing not checked — press “Refresh” or connect the iPhone."))
                elif signed:
                    b = Badge(status, tr("✓ подписывается", "✓ signed"), "ok")
                    b.pack(side="left", padx=1)
                    Tooltip(b, tr("Apple сейчас подписывает эту версию — её можно установить.",
                                  "Apple is currently signing this version — it can be installed."))
                else:
                    b = Badge(status, tr("✕ не подписывается", "✕ not signed"), "bad")
                    b.pack(side="left", padx=1)
                    Tooltip(b, tr("Apple больше не подписывает эту версию — установить нельзя.",
                                  "Apple no longer signs this version — it can't be installed."))
            else:
                bold = i == 1
                ctk.CTkLabel(row, text=text, font=font(12, bold), text_color=TEXT if bold else MUTED,
                             anchor="w").grid(row=0, column=i, sticky="w", padx=10, pady=8)
        for w in [row, *row.winfo_children()]:
            w.bind("<Button-1>", lambda _e, r=row, f=fw: self.select_row(r, f))
        return row

    def select_row(self, row: ctk.CTkFrame, fw: IpswInfo) -> None:
        for i, r in enumerate(self.rows):
            base = STRIPE if i % 2 else CARD
            on = r is row
            r.configure(fg_color=ACCENT_SOFT if on else base,
                        border_width=1 if on else 0, border_color=ACCENT)
            dot, chk = getattr(r, "_dot", None), getattr(r, "_chk", None)
            if dot is not None:
                dot.configure(fg_color=ACCENT if on else "transparent",
                              border_width=0 if on else 1, border_color=ACCENT if on else DIVIDER)
                chk.configure(text="✓" if on else "")
        self.selected = fw
        self._update_hero(fw)

    def _update_hero(self, fw: IpswInfo) -> None:
        models = sorted({model_name(t) for t in fw.product_types})
        models_text = ", ".join(models[:2]) + (f" +{len(models) - 2}" if len(models) > 2 else "")
        parts = [f"iOS {fw.version}", fw.build, human_size(fw.size)]
        if models_text:
            parts.append(models_text)
        self.hero_line.configure(text="   ·   ".join(parts))
        for w in self.hero_badges.winfo_children():
            w.destroy()
        signed = self.app.signed
        sg = None if signed is None else fw.build in signed
        if is_cached(fw):
            Badge(self.hero_badges, tr("⚡ скачана", "⚡ cached"), "ok").pack(side="left", padx=2)
        if fw is getattr(self, "_newest", None):
            Badge(self.hero_badges, tr("Новейшая", "Latest"), "accent").pack(side="left", padx=2)
        if sg is None:
            pass  # подпись не проверена — не шумим бейджем в нижней панели
        elif sg:
            b = Badge(self.hero_badges, tr("✓ подписывается", "✓ signed"), "ok")
            b.pack(side="left", padx=2)
            Tooltip(b, tr("Apple сейчас подписывает эту версию — её можно установить.",
                          "Apple is currently signing this version — it can be installed."))
        else:
            b = Badge(self.hero_badges, tr("✕ не подписывается", "✕ not signed"), "bad")
            b.pack(side="left", padx=2)
            Tooltip(b, tr("Apple больше не подписывает эту версию — установить нельзя.",
                          "Apple no longer signs this version — it can't be installed."))

    # --- скачивание ---
    def start_update(self) -> None:
        """Обновление iOS одной кнопкой (с карточки устройства): если новейшая
        подписанная версия уже скачана — сразу прошить без стирания; иначе скачать."""
        self.app.show_page("fw")
        if self.busy:
            return
        d = self.app.device
        if not d or not d.product_type:
            messagebox.showinfo(tr("Обновление", "Update"), tr("Сначала подключите iPhone.",
                                                               "Connect an iPhone first."))
            return
        rfw = latest_signed(self.app.remote) if self.app.remote else None
        if rfw is None:
            messagebox.showinfo(tr("Обновление", "Update"),
                                tr("Нет данных о прошивках. Проверьте интернет и нажмите «Обновить».",
                                   "No firmware data. Check your internet and press \u00abRefresh\u00bb."))
            return
        local = next((i for i in self.library if i.build == rfw.build and i.fits(d.product_type)), None)
        if local is not None:
            # уже скачана — выбрать в таблице и прошить с сохранением данных
            for r in self.rows:
                if getattr(r, "fw", None) is local:
                    self.select_row(r, local)
                    break
            else:
                self.selected = local
            self.flash(Mode.UPDATE)
        else:
            # ещё не скачана — запустить загрузку новейшей; прошивку пользователь подтвердит после
            self.download_latest()

    def download_latest(self) -> None:
        if self.busy:
            return
        d = self.app.device
        if not d or not d.product_type:
            messagebox.showinfo(tr("Скачать", "Download"), tr("Сначала подключите iPhone.",
                                                              "Connect an iPhone first."))
            return
        folder = self.cfg.get("library", "")
        if not folder:
            messagebox.showinfo(tr("Скачать", "Download"), tr("Сначала выберите папку для прошивок.",
                                                              "Choose a firmware folder first."))
            return
        warns = library_warnings(folder, need_write=True)
        if warns:
            messagebox.showerror(tr("Папка", "Folder"), "\n".join(warns))
            return
        from iflasher.catalog import latest_signed

        fw = latest_signed(self.app.remote)
        if not fw:
            messagebox.showerror(tr("Скачать", "Download"), tr("Нет данных о прошивках. Проверьте интернет.",
                                                               "No firmware data. Check your internet."))
            return
        if any(i.build == fw.build and i.fits(d.product_type) for i in self.library):
            messagebox.showinfo(tr("Скачать", "Download"), tr(f"iOS {fw.version} уже есть в папке.",
                                                              f"iOS {fw.version} is already in the folder."))
            return
        dest = Path(folder) / fw.file_name
        if not messagebox.askyesno(tr("Скачать", "Download"),
                                   tr(f"Скачать iOS {fw.version} ({human_size(fw.size)})?\n\nВ папку: {folder}",
                                      f"Download iOS {fw.version} ({human_size(fw.size)})?\n\nTo folder: {folder}")):
            return
        self.set_busy(True, tr(f"Скачивание iOS {fw.version}", f"Downloading iOS {fw.version}"))
        from iflasher.download import download, verify

        def prog(what):
            return lambda done, total: self.bg.ui(self._show_bytes, what, done, total)

        def work():
            path = download(fw.url, dest, fw.size, prog(tr("Скачано", "Downloaded")),
                            lambda: self.cancel_requested)
            self.bg.ui(self.prog_title.configure, {"text": tr("Проверка файла", "Verifying file")})
            ok = verify(path, fw.sha1, fw.sha256, prog(tr("Проверено", "Verified")), lambda: self.cancel_requested)
            if ok is False:
                path.unlink(missing_ok=True)
                raise RuntimeError(tr("Файл скачался с ошибкой и удалён. Скачайте снова.",
                                      "The file downloaded with an error and was deleted. Download again."))
            return path

        def done(path):
            self.set_busy(False, outcome="ok")
            self.status.configure(text=tr(f"Скачано: {path.name}", f"Downloaded: {path.name}"))
            self.app.notify_done(tr("Загрузка завершена", "Download complete"),
                                 tr(f"iOS {fw.version} скачана и проверена.",
                                    f"iOS {fw.version} downloaded and verified."))
            self.scan()

        def fail(e):
            self.set_busy(False, outcome="bad")
            messagebox.showerror(tr("Скачивание", "Download"),
                                 str(e) or tr("Отменено. Часть сохранена — можно продолжить.",
                                              "Cancelled. The downloaded part is saved — you can resume."))

        self.bg.run(work, done, fail)

    def _show_bytes(self, what: str, done: int, total: int) -> None:
        if total:
            self.prog_bar.set(done / total)
            self.prog_jelly.bump(0.06)
            self.prog_pct.configure(text=f"{done * 100 // total}%")
            sub = f"{what} {human_size(done)} " + tr("из", "of") + f" {human_size(total)}"
            rate = _smooth_byte_rate(self, what, done)
            if rate > 0:
                sub += "   ·   " + human_size(int(rate)) + "/" + tr("с", "s")
                sub += "   ·   " + tr("осталось ", "") + fmt_eta((total - done) / rate) + tr("", " left")
            self.prog_sub.configure(text=sub)

    def _offer_backup(self) -> bool:
        """Перед стиранием предлагаем сделать резервную копию.

        Возвращает True — продолжать стирание, False — остановиться
        (пользователь пойдёт делать копию или передумал)."""
        ans = messagebox.askyesnocancel(
            tr("Резервная копия", "Backup"),
            tr("Стирание удалит ВСЕ данные (фото, сообщения, приложения). "
               "Есть свежая резервная копия этого iPhone?\n\n"
               "«Да» — копия есть, продолжить стирание.\n"
               "«Нет» — покажу, как сделать копию (стирание отменится).\n"
               "«Отмена» — не стирать.",
               "Erasing will delete ALL data (photos, messages, apps). "
               "Do you have a recent backup of this iPhone?\n\n"
               "\u00abYes\u00bb — I have a backup, continue erasing.\n"
               "\u00abNo\u00bb — show me how to make one (erase is cancelled).\n"
               "\u00abCancel\u00bb — don't erase."),
            icon="warning")
        if ans is None:
            return False          # Отмена
        if ans:
            return True           # копия есть — продолжаем
        # копии нет — показываем инструкцию штатного механизма Apple
        if sys.platform == "darwin":
            steps = tr(
                "Как сделать резервную копию на Mac:\n"
                "1. Откройте Finder и выберите iPhone в боковой панели.\n"
                "2. На вкладке «Основные» нажмите «Создать резервную копию сейчас».\n"
                "3. Для сохранности паролей и «Здоровья» включите «Зашифровать "
                "локальную копию» и задайте пароль.\n\n"
                "После копии снова запустите стирание.",
                "How to back up on a Mac:\n"
                "1. Open Finder and select the iPhone in the sidebar.\n"
                "2. On the General tab click \u00abBack Up Now\u00bb.\n"
                "3. To keep passwords and Health data, enable \u00abEncrypt local "
                "backup\u00bb and set a password.\n\n"
                "After the backup, start erasing again.")
        else:
            steps = tr(
                "Как сделать резервную копию на Windows:\n"
                "1. Установите приложение «Apple Devices» (Microsoft Store) или iTunes.\n"
                "2. Подключите iPhone, откройте приложение и выберите устройство.\n"
                "3. Нажмите «Создать резервную копию сейчас». Для паролей и «Здоровья» "
                "включите шифрование копии и задайте пароль.\n\n"
                "После копии снова запустите стирание.",
                "How to back up on Windows:\n"
                "1. Install the \u00abApple Devices\u00bb app (Microsoft Store) or iTunes.\n"
                "2. Connect the iPhone, open the app and select the device.\n"
                "3. Click \u00abBack Up Now\u00bb. For passwords and Health data enable "
                "backup encryption and set a password.\n\n"
                "After the backup, start erasing again.")
        messagebox.showinfo(tr("Как сделать резервную копию", "How to back up"), steps)
        return False              # останавливаемся — пусть сделают копию

    # --- прошивка ---
    def flash(self, mode: Mode) -> None:
        if self.busy:
            return
        d = self.app.device
        if not d:
            messagebox.showinfo(tr("Прошивка", "Flashing"), tr("Сначала подключите iPhone.",
                                                               "Connect an iPhone first."))
            return
        fw = self.selected
        if not fw:
            messagebox.showinfo(tr("Прошивка", "Flashing"), tr("Нет подходящей прошивки. Скачайте новейшую.",
                                                               "No suitable firmware. Download the latest."))
            return
        cache = choose_cache_dir(fw)
        check = preflight(d, fw, mode, cache, self.app.signed)
        if not check.ok:
            messagebox.showerror(tr("Нельзя начать", "Cannot start"), "\n\n".join(check.errors))
            return
        title = tr("Обновление iOS", "iOS update") if mode is Mode.UPDATE \
            else tr("Восстановление со сбросом", "Restore with erase")
        text = tr(f"{title} до iOS {fw.version}.\n\n", f"{title} to iOS {fw.version}.\n\n") \
            + "\n\n".join(check.warnings) \
            + tr("\n\nНе отключайте телефон и не выключайте компьютер до конца. Начать?",
                 "\n\nDo not disconnect the phone or turn off the computer until it finishes. Start?")
        if not messagebox.askyesno(title, text, icon="warning"):
            return
        if mode is Mode.ERASE:
            if not self._offer_backup():     # предложить резервную копию перед стиранием
                return
            if not messagebox.askyesno(tr("Подтверждение", "Confirmation"),
                                       tr("Точно стереть ВСЕ данные?",
                                          "Really erase ALL data?"), icon="warning"):
                return
        self.set_busy(True, tr(f"{title} до iOS {fw.version}", f"{title} to iOS {fw.version}"))
        self.prog_sub.configure(text=tr("Обычно занимает 10–30 минут", "Usually takes 10–30 minutes"))
        keep = self.fast_var.get()

        def work():
            run_flash(fw, mode, d, lambda ev: self.bg.ui(self._show_flash, ev),
                      lambda line: self.bg.ui(self.write_log, line), cache, lambda: self.cancel_requested,
                      keep_cache=keep)

        dev_name = d.name or model_name(d.product_type)
        mode_key = "erase" if mode is Mode.ERASE else "update"

        def done(_):
            self.set_busy(False, outcome="ok")
            self.status.configure(text=tr("Готово! Телефон перезагружается.", "Done! The phone is restarting."))
            self.render_list()
            history.record(device=dev_name, identifier=d.product_type or "", version=fw.version or "",
                           build=fw.build or "", mode=mode_key, result="ok")
            self.app.notify_done(tr("Прошивка завершена", "Flashing complete"),
                                 tr("iPhone перезагружается — дождитесь включения.",
                                    "The iPhone is restarting — wait for it to turn on."))
            messagebox.showinfo(tr("Готово", "Done"), tr("Прошивка завершена. Дождитесь включения телефона.",
                                                         "Flashing complete. Wait for the phone to turn on."))

        def fail(e):
            self.set_busy(False, outcome="bad")
            self.status.configure(text=tr("Прошивка завершилась с ошибкой", "Flashing failed"))
            history.record(device=dev_name, identifier=d.product_type or "", version=fw.version or "",
                           build=fw.build or "", mode=mode_key, result="error", detail=str(e)[:200])
            # подробный контекст ошибки прошивки — в журнал ошибок, с хвостом лога
            try:
                log_tail = self.log.get("end-40l", "end").strip()
            except tk.TclError:
                log_tail = ""
            errlog.record(f"Прошивка {fw.version} ({mode_key}) на {d.product_type or '?'}",
                          detail=(str(e) + ("\n--- хвост лога ---\n" + log_tail if log_tail else "")))
            self.app.notify_done(tr("Прошивка не удалась", "Flashing failed"),
                                 tr("Произошла ошибка. Откройте программу для подробностей.",
                                    "An error occurred. Open the app for details."))
            messagebox.showerror(tr("Ошибка", "Error"),
                                 str(e) + tr("\n\nПричину можно посмотреть в «Журнал → Журнал ошибок».",
                                             "\n\nSee the cause in \u00abLog → Error log\u00bb."))
            # после неудачной прошивки телефон часто остаётся в Recovery —
            # предлагаем сразу вывести его обратно в обычный режим
            if messagebox.askyesno(
                    tr("Телефон в Recovery?", "Phone in Recovery?"),
                    tr("Если телефон остался в режиме Recovery (экран с кабелем), его нужно вывести "
                       "обратно. Сделать это сейчас?\n\nПозже это доступно кнопкой «Выйти из Recovery».",
                       "If the phone is stuck in Recovery mode (cable screen), it needs to be brought "
                       "back. Do it now?\n\nLater this is available via the \u00abExit Recovery\u00bb button.")):
                self.do_exit_recovery()

        self.bg.run(work, done, fail)

    def _show_flash(self, ev: ProgressEvent) -> None:
        # полоса только растёт: внеочередные/повторные события не дёргают её назад;
        # вход ограничиваем 0–100% — счётчик не покажет «103%» при кривом событии
        shown = max(getattr(self, "_overall_shown", 0.0), min(1.0, max(0.0, ev.overall)))
        self._overall_shown = shown
        step_changed = ev.step_name != getattr(self, "_last_step", None)
        if step_changed:
            self._last_step = ev.step_name
        sub = f"{ev.step_name} — {ev.step_fraction * 100:.0f}%"
        eta = self._eta_text(ev.overall)
        if eta:
            sub += "   ·   " + eta
        if self._dive_active and self._dive is not None:
            self._dive.update_progress(shown, sub, f"{shown * 100:.0f}%")
            return
        self.prog_jelly.bump(0.3)   # есть движение прогресса — медуза оживляется
        ease_bar(self.prog_bar, shown)
        target = shown * 100
        ease_pct(self.prog_pct, getattr(self, "_pct_shown", 0.0), target)
        self._pct_shown = target
        # при переходе к новому этапу — лёгкий «вдох» кружка со спиннером
        if step_changed:
            self.prog_jelly.bump(0.6)   # новый этап — рывок поэнергичнее
            box, hot = self._pbox, _mix(ACCENT_SOFT, ACCENT, 0.22)
            tween(box, 220, lambda p: box.configure(fg_color=_mix(ACCENT_SOFT, hot, p)),
                  done=lambda: tween(box, 300, lambda p: box.configure(fg_color=_mix(hot, ACCENT_SOFT, p))))
        self.prog_sub.configure(text=sub)

    def _eta_text(self, overall: float) -> str:
        """Оценка «осталось ~…» по НЕДАВНЕЙ скорости прогресса, а не по среднему
        за всю прошивку. Этапы (передача, запись, проверка) идут с очень разной
        скоростью, поэтому глобальное среднее сильно прыгало; скользящее окно
        последних ~20 с подстраивается под текущий этап."""
        t0 = getattr(self, "_flash_t0", None)
        if t0 is None:
            return ""
        now = time.perf_counter()
        elapsed = now - t0
        samples = getattr(self, "_eta_samples", None)
        if samples is None:
            samples = self._eta_samples = []
        samples.append((now, overall))
        cutoff = now - 20.0                      # окно последних ~20 секунд
        while len(samples) > 2 and samples[0][0] < cutoff:
            samples.pop(0)

        prev = getattr(self, "_eta", None)
        if overall <= 0.01 or elapsed < 4 or len(samples) < 2:
            return tr("оцениваю время…", "estimating…")
        t_old, ov_old = samples[0]
        dt, dov = now - t_old, overall - ov_old
        if dt < 1.5 or dov <= 1e-4:               # прогресс стоит — держим прошлую оценку
            if prev is None:
                return tr("оцениваю время…", "estimating…")
            return tr("осталось ", "") + fmt_eta(prev) + tr("", " left")
        raw = (1.0 - overall) / (dov / dt)        # по недавнему темпу (доля/сек)
        # сглаживание; ближе к концу не даём оценке расти рывками
        if prev is None:
            self._eta = raw
        elif raw < prev:
            self._eta = prev * 0.6 + raw * 0.4
        else:
            self._eta = prev * 0.75 + raw * 0.25
        return tr("осталось ", "") + fmt_eta(self._eta) + tr("", " left")

    def toggle_fast(self) -> None:
        on = self.fast_var.get()
        self.cfg["fast_mode"] = on
        save_config(self.cfg)
        if on:
            messagebox.showinfo(tr("Быстрый режим", "Fast mode"),
                                tr("Распакованная прошивка будет сохраняться, чтобы повторная "
                                   "прошивка той же версии шла без распаковки. Занимает несколько ГБ на диске.",
                                   "The extracted firmware will be kept so that re-flashing the same version "
                                   "skips extraction. Takes a few GB of disk space."))
        else:
            items = cached_firmwares()
            total = sum(s for _, s in items)
            if items and messagebox.askyesno(tr("Очистить кэш", "Clear cache"),
                                             tr(f"Удалить распакованные прошивки и освободить {human_size(total)}?",
                                                f"Delete extracted firmware and free {human_size(total)}?")):
                clear_cache()
                self.render_list()

    def do_enter_recovery(self) -> None:
        if messagebox.askyesno("Recovery", tr("Перевести телефон в режим Recovery?",
                                              "Put the phone into Recovery mode?")):
            self.bg.run(enter_recovery, lambda _: self.status.configure(
                text=tr("Телефон переходит в Recovery…", "The phone is entering Recovery…")))

    def do_exit_recovery(self) -> None:
        self.bg.run(exit_recovery, lambda _: self.status.configure(
            text=tr("Телефон перезагружается…", "The phone is restarting…")))

    def open_download_center(self) -> None:
        DownloadCenter(self.app)


# ---------- центр загрузки прошивок (несколько сразу) ----------

def _model_choices() -> list[tuple[str, str]]:
    """Список (подпись, идентификатор) моделей iPhone, новые сверху."""
    def key(identifier: str) -> tuple[int, int]:
        m = re.match(r"iPhone(\d+),(\d+)", identifier)
        return (int(m.group(1)), int(m.group(2))) if m else (0, 0)

    ids = sorted(IPHONE_NAMES, key=key, reverse=True)
    name_counts: dict[str, int] = {}
    for i in ids:
        name_counts[model_name(i)] = name_counts.get(model_name(i), 0) + 1
    out = []
    for i in ids:
        name = model_name(i)
        label = f"{name} ({i})" if name_counts[name] > 1 else name
        out.append((label, i))
    return out


def _ios_key(version: str) -> tuple:
    """Ключ для сортировки версий iOS: «18.2» → (18, 2), новые выше."""
    return tuple(int(p) for p in version.replace("-", ".").split(".") if p.isdigit()) or (0,)


class ModelMultiPicker(ctk.CTkToplevel):
    """Два режима: «по моделям» (плитки, последняя iOS каждой) и «по версии iOS» (одна версия на выбранные модели)."""

    COLS = 3
    MODE_MODELS = "models"
    MODE_VERSION = "version"

    def __init__(self, master: "DownloadCenter", choices: list, on_add) -> None:
        super().__init__(master)
        self.dc = master
        self.on_add = on_add
        self.title(tr("Несколько моделей", "Several models"))
        self.geometry("740x640")
        self.minsize(560, 480)
        self.configure(fg_color=BG)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # уникальные модели
        self._models: list[tuple[str, str]] = []
        seen: set[str] = set()
        for label, ident in choices:
            if ident in seen:
                continue
            seen.add(ident)
            self._models.append((label, ident))

        # состояние
        self.mode = self.MODE_MODELS
        self.selected: set[str] = set()          # режим «по моделям»
        self.tiles: dict[str, dict] = {}
        self.ver_selected: set[str] = set()       # режим «по версии»
        self.ver_rows: dict[str, dict] = {}
        self._ver_index: dict[str, dict] = {}     # version -> {ident: fw}
        self._ver_signed: dict[str, bool] = {}
        self._ver_order: list[str] = []
        self._cur_version: str = ""
        self._ver_loaded = False

        # шапка + переключатель режима
        ctk.CTkLabel(self, text=tr("Несколько моделей", "Several models"), font=font(20, True),
                     text_color=TEXT, anchor="w").grid(row=0, column=0, sticky="w", padx=24, pady=(20, 6))
        topbar = ctk.CTkFrame(self, fg_color="transparent")
        topbar.grid(row=1, column=0, sticky="ew", padx=24)
        topbar.grid_columnconfigure(1, weight=1)
        self.mode_seg = ctk.CTkSegmentedButton(
            topbar, values=[tr("По моделям", "By model"), tr("По версии iOS", "By iOS version")],
            command=self._switch_mode, font=font(12), fg_color=BORDER, unselected_color=BORDER,
            text_color=TEXT, selected_color=CARD, selected_hover_color=CARD, height=32)
        self.mode_seg.set(tr("По моделям", "By model"))
        self.mode_seg.grid(row=0, column=0, sticky="w")
        link_button(topbar, tr("Отметить все", "Select all"), lambda: self._select_all(True)).grid(row=0, column=2)
        link_button(topbar, tr("Снять", "Clear"), lambda: self._select_all(False)).grid(row=0, column=3, padx=(6, 0))

        self.subtitle = ctk.CTkLabel(self, text="", font=font(12), text_color=MUTED, anchor="w",
                                     justify="left", wraplength=640)
        self.subtitle.grid(row=2, column=0, sticky="w", padx=24, pady=(8, 8))

        # контент: две панели, поднимаем нужную
        holder = ctk.CTkFrame(self, fg_color="transparent")
        holder.grid(row=3, column=0, sticky="nsew", padx=0)
        holder.grid_columnconfigure(0, weight=1)
        holder.grid_rowconfigure(0, weight=1)

        # --- режим «по моделям»: плитки ---
        self.models_frame = ctk.CTkScrollableFrame(holder, fg_color="transparent")
        self.models_frame.grid(row=0, column=0, sticky="nsew", padx=18)
        for c in range(self.COLS):
            self.models_frame.grid_columnconfigure(c, weight=1, uniform="tile")
        for i, (label, ident) in enumerate(self._models):
            self._make_tile(self.models_frame, i, label, ident)

        # --- режим «по версии iOS» ---
        self.version_frame = ctk.CTkFrame(holder, fg_color="transparent")
        self.version_frame.grid(row=0, column=0, sticky="nsew", padx=18)
        self.version_frame.grid_columnconfigure(0, weight=1)
        self.version_frame.grid_rowconfigure(1, weight=1)
        selrow = ctk.CTkFrame(self.version_frame, fg_color="transparent")
        selrow.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ctk.CTkLabel(selrow, text=tr("Версия iOS:", "iOS version:"), font=font(13, True),
                     text_color=TEXT).grid(row=0, column=0, padx=(6, 10))
        self.ver_menu = ctk.CTkOptionMenu(selrow, values=["—"], command=self._on_version_change,
                                          width=150, font=font(12), fg_color=CARD, button_color=BORDER,
                                          button_hover_color=HOVER, text_color=TEXT, dropdown_font=font(12))
        self.ver_menu.grid(row=0, column=1)
        self.ver_badge = ctk.CTkLabel(selrow, text="", font=font(11, True), corner_radius=6)
        self.ver_badge.grid(row=0, column=2, padx=10)
        self.ver_scroll = ctk.CTkScrollableFrame(self.version_frame, fg_color="transparent")
        self.ver_scroll.grid(row=1, column=0, sticky="nsew")
        self.ver_scroll.grid_columnconfigure(1, weight=1)
        self.ver_hint = ctk.CTkLabel(self.ver_scroll, text="", font=font(12), text_color=MUTED)

        # низ: сводка + кнопка
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.grid(row=4, column=0, sticky="ew", padx=24, pady=16)
        foot.grid_columnconfigure(0, weight=1)
        self.sel_lbl = ctk.CTkLabel(foot, text="", font=font(13, True), text_color=TEXT, anchor="w")
        self.sel_lbl.grid(row=0, column=0, sticky="w")
        self.add_btn = primary_button(foot, tr("Добавить в список", "Add to list"), self._confirm, width=210)
        self.add_btn.grid(row=0, column=1)

        self._show_mode(self.MODE_MODELS)
        setup_dialog(self, master, on_enter=self._confirm_if_ready)
        self.after(150, self._load_tile_versions)

    # ---------- переключение режимов ----------
    def _switch_mode(self, value: str) -> None:
        mode = self.MODE_VERSION if value == tr("По версии iOS", "By iOS version") else self.MODE_MODELS
        self._show_mode(mode)
        if mode == self.MODE_VERSION:
            self._ensure_versions()

    def _show_mode(self, mode: str) -> None:
        self.mode = mode
        if mode == self.MODE_MODELS:
            self.version_frame.grid_remove()
            self.models_frame.grid()
            self.subtitle.configure(text=tr(
                "Нажмите на модели — для каждой возьмём актуальную подписанную iOS.",
                "Tap models — for each we'll take the latest signed iOS."))
        else:
            self.models_frame.grid_remove()
            self.version_frame.grid()
            self.subtitle.configure(text=tr(
                "Выберите версию iOS, затем отметьте модели, на которые её скачать.",
                "Pick an iOS version, then tick the models to download it for."))
        self._update_summary()

    def _select_all(self, value: bool) -> None:
        if self.mode == self.MODE_MODELS:
            self.selected = {i for _l, i in self._models} if value else set()
            for _l, ident in self._models:
                self._paint(ident)
        else:
            avail = set(self._ver_index.get(self._cur_version, {}))
            self.ver_selected = set(avail) if value else set()
            self._render_version_list(self._cur_version)
        self._update_summary()

    # ---------- режим «по моделям» (плитки) ----------
    def _make_tile(self, parent, i: int, label: str, ident: str) -> None:
        r, c = divmod(i, self.COLS)
        fr = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12, border_width=1, border_color=BORDER)
        fr.grid(row=r, column=c, sticky="ew", padx=6, pady=6)
        fr.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(fr, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 2))
        top.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(top, text=label, font=font(14, True), text_color=TEXT, anchor="w").grid(
            row=0, column=0, sticky="w")
        mark = ctk.CTkLabel(top, text="○", font=font(14, True), text_color=MUTED)
        mark.grid(row=0, column=1, sticky="e")
        bot = ctk.CTkFrame(fr, fg_color="transparent")
        bot.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 12))
        bot.grid_columnconfigure(0, weight=1)
        badge = ctk.CTkLabel(bot, text=tr("ищем…", "loading…"), font=font(11, True), text_color=ACCENT,
                             fg_color=ACCENT_SOFT, corner_radius=6)
        badge.grid(row=0, column=0, sticky="w", ipadx=8, ipady=2)
        size = ctk.CTkLabel(bot, text="", font=font(12), text_color=MUTED)
        size.grid(row=0, column=1, sticky="e")
        self.tiles[ident] = {"frame": fr, "mark": mark, "badge": badge, "size": size, "sz": 0}
        for w in (fr, top, bot, mark, badge, size, *top.winfo_children(), *bot.winfo_children()):
            w.bind("<Button-1>", lambda _e, idn=ident: self._toggle(idn))

    def _toggle(self, ident: str) -> None:
        self.selected.discard(ident) if ident in self.selected else self.selected.add(ident)
        self._paint(ident)
        self._update_summary()

    def _paint(self, ident: str) -> None:
        t = self.tiles.get(ident)
        if not t:
            return
        on = ident in self.selected
        try:
            t["frame"].configure(fg_color=ACCENT_SOFT if on else CARD,
                                 border_width=2 if on else 1, border_color=ACCENT if on else BORDER)
            t["mark"].configure(text="✓" if on else "○", text_color=ACCENT if on else MUTED)
        except tk.TclError:
            pass

    def _load_tile_versions(self) -> None:
        """Фоном подтягиваем актуальную подписанную iOS и размер для каждой плитки."""
        idents = [i for _l, i in self._models]

        def work():
            for ident in idents:
                if not self.winfo_exists():
                    return None
                items = self.dc._catalog.get(ident)
                if items is None:
                    try:
                        items = fetch_firmwares(ident)
                    except Exception:  # noqa: BLE001
                        items = []
                    self.dc._catalog[ident] = items
                self.dc.bg.ui(self._fill_tile, ident, latest_signed(items))
            return None

        self.dc.bg.run(work, lambda _r: None, lambda _e: None)

    def _fill_tile(self, ident: str, fw) -> None:
        t = self.tiles.get(ident)
        if not t:
            return
        try:
            if fw is not None:
                t["sz"] = fw.size
                t["badge"].configure(text=f"iOS {fw.version}")
                t["size"].configure(text=human_size(fw.size))
            else:
                t["badge"].configure(text=tr("нет подписи", "no signature"),
                                     text_color=BADGE["warn"][1], fg_color=BADGE["warn"][0])
                t["size"].configure(text="")
        except tk.TclError:
            return
        if self.mode == self.MODE_MODELS and ident in self.selected:
            self._update_summary()

    # ---------- режим «по версии iOS» ----------
    def _ensure_versions(self) -> None:
        if self._ver_loaded:
            return
        self.ver_menu.configure(state="disabled")
        self.ver_hint.configure(text=tr("Загружаем список версий…", "Loading versions…"))
        self.ver_hint.grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=8)
        models = list(self._models)

        def work():
            index: dict[str, dict] = {}
            signed: dict[str, bool] = {}
            for _label, ident in models:
                items = self.dc._catalog.get(ident)
                if items is None:
                    try:
                        items = fetch_firmwares(ident)
                    except Exception:  # noqa: BLE001
                        items = []
                    self.dc._catalog[ident] = items
                for fw in items:
                    d = index.setdefault(fw.version, {})
                    cur = d.get(ident)
                    if cur is None or (fw.signed and not cur.signed):
                        d[ident] = fw
                    if fw.signed:
                        signed[fw.version] = True
            order = sorted(index, key=_ios_key, reverse=True)
            return index, signed, order

        def done(res):
            if not self.winfo_exists():
                return
            self._ver_index, self._ver_signed, self._ver_order = res
            self._ver_loaded = True
            if not self._ver_order:
                self.ver_hint.configure(text=tr("Версии не найдены.", "No versions found."))
                return
            self.ver_menu.configure(state="normal", values=self._ver_order)
            self._cur_version = self._ver_order[0]
            self.ver_menu.set(self._cur_version)
            self._render_version_list(self._cur_version)

        def fail(e):
            if self.winfo_exists():
                self.ver_hint.configure(text=tr(f"Не удалось получить списки: {e}",
                                                f"Could not fetch lists: {e}"),
                                        text_color=BADGE["bad"][1])

        self.dc.bg.run(work, done, fail)

    def _on_version_change(self, version: str) -> None:
        self._cur_version = version
        self.ver_selected &= set(self._ver_index.get(version, {}))   # оставляем только доступные
        self._render_version_list(version)
        self._update_summary()

    def _render_version_list(self, version: str) -> None:
        for w in self.ver_scroll.winfo_children():
            w.destroy()
        self.ver_rows = {}
        d = self._ver_index.get(version, {})
        if self._ver_signed.get(version):
            self.ver_badge.configure(text=tr("● подписывается", "● signed"),
                                     text_color=BADGE["ok"][1], fg_color=BADGE["ok"][0])
        else:
            self.ver_badge.configure(text=tr("● не подписывается (архив)", "● not signed (archive)"),
                                     text_color=BADGE["warn"][1], fg_color=BADGE["warn"][0])
        for r, (label, ident) in enumerate(self._models):
            fw = d.get(ident)
            row = ctk.CTkFrame(self.ver_scroll, fg_color=STRIPE if r % 2 else "transparent", corner_radius=8)
            row.grid(row=r, column=0, columnspan=3, sticky="ew", pady=1)
            row.grid_columnconfigure(1, weight=1)
            var = ctk.BooleanVar(value=ident in self.ver_selected)
            box = ctk.CTkCheckBox(row, text="", variable=var, width=22, checkbox_width=20, checkbox_height=20,
                                  corner_radius=5, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                  checkmark_color=ACCENT_TEXT, border_color=BORDER,
                                  command=lambda idn=ident, v=var: self._toggle_ver(idn, v))
            box.grid(row=0, column=0, padx=(10, 8), pady=8)
            ctk.CTkLabel(row, text=label, font=font(13, True),
                         text_color=TEXT if fw else MUTED, anchor="w").grid(row=0, column=1, sticky="w")
            if fw is not None:
                ctk.CTkLabel(row, text=human_size(fw.size), font=font(12), text_color=MUTED,
                             width=74, anchor="e").grid(row=0, column=2, padx=(0, 14))
            else:
                box.configure(state="disabled")
                ctk.CTkLabel(row, text=tr("недоступна", "unavailable"), font=font(11),
                             text_color=BADGE["warn"][1], fg_color=BADGE["warn"][0], corner_radius=6).grid(
                    row=0, column=2, padx=(0, 12), ipadx=7, ipady=2)
            self.ver_rows[ident] = {"var": var, "box": box}

    def _toggle_ver(self, ident: str, var) -> None:
        if var.get():
            self.ver_selected.add(ident)
        else:
            self.ver_selected.discard(ident)
        self._update_summary()

    # ---------- общее ----------
    def _update_summary(self) -> None:
        if self.mode == self.MODE_MODELS:
            n = len(self.selected)
            total = sum(self.tiles[i]["sz"] for i in self.selected if i in self.tiles)
            size = f" · ~{human_size(total)}" if total else ""
            text = tr(f"Выбрано моделей: {n}{size}", f"Selected: {n}{size}") if n \
                else tr("Ничего не выбрано", "Nothing selected")
        else:
            n = len(self.ver_selected)
            d = self._ver_index.get(self._cur_version, {})
            total = sum(d[i].size for i in self.ver_selected if i in d)
            size = f" · ~{human_size(total)}" if total else ""
            ver = f" · iOS {self._cur_version}" if self._cur_version else ""
            text = tr(f"Выбрано: {n}{ver}{size}", f"Selected: {n}{ver}{size}") if n \
                else tr("Ничего не выбрано", "Nothing selected")
        self.sel_lbl.configure(text=text)
        self.add_btn.configure(state="disabled" if not n else "normal")

    def _confirm_if_ready(self) -> None:
        # Enter подтверждает, только когда есть выбор (кнопка активна)
        try:
            if str(self.add_btn.cget("state")) != "disabled":
                self._confirm()
        except tk.TclError:
            pass

    def _confirm(self) -> None:
        if self.mode == self.MODE_MODELS:
            idents = list(self.selected)
            if not idents:
                return
            self.on_add(idents)
            self.destroy()
            return
        # режим «по версии»
        d = self._ver_index.get(self._cur_version, {})
        fws = [d[i] for i in self.ver_selected if i in d]
        if not fws:
            return
        added, skipped = self.dc.add_firmwares(fws)
        self.destroy()
        parts = [tr(f"Добавлено версий: {added}. Теперь нажмите «Скачать выбранные».",
                    f"Added versions: {added}. Now press “Download selected”.")]
        if skipped:
            parts.append(tr(f"Уже есть в папке: {skipped}.", f"Already in folder: {skipped}."))
        messagebox.showinfo(tr("Несколько моделей", "Several models"), " ".join(parts))


class DownloadCenter(ctk.CTkToplevel):
    """Удобная загрузка нескольких прошивок сразу: выбрать модель, отметить версии, скачать очередью."""

    def __init__(self, app: "App") -> None:
        super().__init__(app)
        self.app = app
        self.cfg = app.cfg
        self.title(tr("Загрузка прошивок", "Firmware downloads"))
        self.geometry("720x640")
        self.minsize(640, 520)
        self.configure(fg_color=BG)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._choices = _model_choices()
        self._by_label = {lbl: ident for lbl, ident in self._choices}
        self._catalog: dict[str, list] = {}           # identifier -> list[RemoteFirmware]
        self.selected: dict[tuple, Any] = {}          # (identifier, build) -> RemoteFirmware
        self.cancel_requested = False
        self.busy = False

        # шапка
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=20, pady=(18, 6))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(head, text=tr("Загрузка прошивок", "Firmware downloads"), font=font(20, True),
                     text_color=TEXT, anchor="w").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(head, text=tr(
                         "1. Выберите модель (или «Несколько моделей»)   2. Отметьте версии   3. «Скачать выбранные»",
                         "1. Pick a model (or “Several models”)   2. Tick versions   3. “Download selected”"),
                     font=font(12), text_color=MUTED, anchor="w").grid(row=1, column=0, sticky="w", pady=(2, 0))

        # выбор модели + папка
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", padx=20, pady=(8, 6))
        bar.grid_columnconfigure(2, weight=1)
        default = app.device.product_type if (app.device and app.device.product_type) else None
        default_label = next((l for l, i in self._choices if i == default), self._choices[0][0])
        self.model_var = ctk.StringVar(value=default_label)
        self.model_menu = ctk.CTkOptionMenu(bar, variable=self.model_var, values=[l for l, _ in self._choices],
                                            command=lambda _: self.load_model(), width=240, font=font(12),
                                            fg_color=CARD, button_color=BORDER, button_hover_color=HOVER,
                                            text_color=TEXT, dropdown_font=font(12))
        self.model_menu.grid(row=0, column=0, sticky="w")
        self.multi_btn = secondary_button(bar, tr("＋ Несколько моделей", "＋ Several models"),
                                          self.open_multi_models, height=32, width=180)
        self.multi_btn.grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.folder_lbl = ctk.CTkLabel(bar, text="", font=font(11), text_color=MUTED, anchor="e")
        self.folder_lbl.grid(row=0, column=2, sticky="e", padx=8)
        link_button(bar, tr("Папка", "Folder"), self.choose_folder).grid(row=0, column=3)

        # список прошивок модели
        card = Card(self)
        card.grid(row=2, column=0, sticky="nsew", padx=20)
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(1, weight=1)
        ctrl = ctk.CTkFrame(card, fg_color="transparent", height=30)
        ctrl.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 0))
        ctrl.grid_columnconfigure(0, weight=1)
        section_head(ctrl, tr("Доступные прошивки", "Available firmware")).grid(row=0, column=0, sticky="w")
        link_button(ctrl, tr("Выбрать все", "Select all"), self.select_all_current).grid(row=0, column=1)
        link_button(ctrl, tr("Снять", "Clear"), self.clear_current).grid(row=0, column=2)
        self.list = ctk.CTkScrollableFrame(card, fg_color="transparent")
        self.list.grid(row=1, column=0, sticky="nsew", padx=6, pady=(2, 6))
        self.list.grid_columnconfigure(0, weight=1)
        self.hint = loading_row(self.list, tr("Загрузка списка…", "Loading list…"))
        self.hint.grid(row=0, column=0, sticky="w", padx=8, pady=8)

        # низ: сводка + кнопки + прогресс
        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", padx=20, pady=(8, 16))
        foot.grid_columnconfigure(0, weight=1)
        self.summary = ctk.CTkLabel(foot, text="", font=font(12), text_color=TEXT, anchor="w")
        self.summary.grid(row=0, column=0, sticky="w")
        self.dl_btn = primary_button(foot, tr("Скачать выбранные", "Download selected"),
                                     self.download_selected, width=210)
        self.dl_btn.grid(row=0, column=1, padx=(8, 0))

        self.prog = Card(self)
        self.prog.grid_columnconfigure(1, weight=1)
        dlbox = ctk.CTkFrame(self.prog, width=50, height=50, corner_radius=13, fg_color=ACCENT_SOFT)
        dlbox.grid(row=0, column=0, rowspan=4, padx=(14, 2), pady=12)
        dlbox.grid_propagate(False)
        # медуза-маскот: плавает во время загрузки, ускоряется на прогрессе
        self.dl_jelly = JellyfishVisual(dlbox, size=44, color=ACCENT, bg=ACCENT_SOFT)
        self.dl_jelly.place(relx=0.5, rely=0.5, anchor="center")
        self.prog_title = ctk.CTkLabel(self.prog, text="", font=font(13, True), text_color=TEXT, anchor="w")
        self.prog_title.grid(row=0, column=1, sticky="sw", padx=(2, 16), pady=(12, 0))
        self.prog_pct = ctk.CTkLabel(self.prog, text="", font=font(18, True), text_color=ACCENT)
        self.prog_pct.grid(row=0, column=2, rowspan=2, padx=16)
        self.prog_sub = ctk.CTkLabel(self.prog, text="", font=font(11), text_color=MUTED, anchor="w")
        self.prog_sub.grid(row=1, column=1, sticky="nw", padx=(2, 16))
        self.prog_bar = ctk.CTkProgressBar(self.prog, height=8, corner_radius=4, progress_color=ACCENT)
        self.prog_bar.grid(row=2, column=1, columnspan=2, sticky="ew", padx=16, pady=(8, 4))
        self.overall = ctk.CTkLabel(self.prog, text="", font=font(11), text_color=MUTED, anchor="w")
        self.overall.grid(row=3, column=1, sticky="w", padx=16)
        self.cancel_btn = link_button(self.prog, tr("Отмена", "Cancel"), self.request_cancel)
        self.cancel_btn.grid(row=3, column=2, sticky="e", padx=16, pady=(0, 10))

        self._set_folder_label()
        self.update_summary()
        setup_dialog(self, app, on_escape=self._esc_close)
        self.after(120, self.load_model)

    # ---- служебное ----
    @property
    def bg(self) -> Background:
        return self.app.bg

    def _set_folder_label(self) -> None:
        folder = self.cfg.get("library", "")
        if not folder:
            self.folder_lbl.configure(text=tr("папка не выбрана", "no folder selected"), text_color=BADGE["warn"][1])
        else:
            self.folder_lbl.configure(text=(folder if len(folder) <= 46 else "…" + folder[-45:]), text_color=MUTED)

    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(title=tr("Папка с прошивками .ipsw", "Folder with .ipsw firmware"))
        if folder:
            self.cfg["library"] = folder
            save_config(self.cfg)
            self._set_folder_label()
            self.load_model()

    # ---- добавить сразу несколько моделей ----
    def open_multi_models(self) -> None:
        if self.busy:
            return
        ModelMultiPicker(self, self._choices, self._add_latest_for)

    def _add_latest_for(self, idents: list[str]) -> None:
        """Фоном берём последнюю подписанную iOS для каждой выбранной модели и кладём в корзину."""
        if self.busy or not idents:
            return
        self.busy = True
        self.model_menu.configure(state="disabled")
        self.multi_btn.configure(state="disabled")
        self.dl_btn.configure(state="disabled")
        self.summary.configure(text=tr("Получаем последние версии…", "Fetching latest versions…"))

        def work():
            added, missing = [], []
            for ident in idents:
                items = self._catalog.get(ident)
                if items is None:
                    items = fetch_firmwares(ident)
                    self._catalog[ident] = items
                fw = latest_signed(items)
                if fw is None:
                    missing.append(ident)
                    continue
                if fw.build in self._present_builds(ident):
                    continue
                self.selected[(fw.identifier, fw.build)] = fw
                added.append(fw)
            return added, missing

        def done(res):
            added, missing = res
            self.busy = False
            self.model_menu.configure(state="normal")
            self.multi_btn.configure(state="normal")
            ident = self._by_label.get(self.model_var.get())
            if ident:
                self.render_firmwares(ident)
            self.update_summary()
            parts = [tr(f"Добавлено версий: {len(added)}. Теперь нажмите «Скачать выбранные».",
                        f"Added versions: {len(added)}. Now press “Download selected”.")]
            if missing:
                names = ", ".join(model_name(i) for i in missing)
                parts.append(tr(f"Без подписанных прошивок: {names}.",
                                f"No signed firmware: {names}."))
            messagebox.showinfo(tr("Несколько моделей", "Several models"), " ".join(parts))

        def fail(e):
            self.busy = False
            self.model_menu.configure(state="normal")
            self.multi_btn.configure(state="normal")
            self.update_summary()
            messagebox.showerror(tr("Ошибка", "Error"),
                                 tr(f"Не удалось получить списки: {e}", f"Could not fetch lists: {e}"))

        self.bg.run(work, done, fail)

    def add_firmwares(self, fws: list) -> tuple[int, int]:
        """Положить конкретные прошивки в корзину (режим «по версии»). Возвращает (добавлено, пропущено)."""
        added = skipped = 0
        for fw in fws:
            if fw.build in self._present_builds(fw.identifier):
                skipped += 1
                continue
            key = (fw.identifier, fw.build)
            if key in self.selected:
                continue
            self.selected[key] = fw
            added += 1
        ident = self._by_label.get(self.model_var.get())
        if ident:
            self.render_firmwares(ident)
        self.update_summary()
        return added, skipped

    def _present_builds(self, identifier: str) -> set[str]:
        return {i.build for i in self.app.fw_page.library if i.fits(identifier)}

    # ---- загрузка каталога модели ----
    def load_model(self) -> None:
        ident = self._by_label.get(self.model_var.get())
        if not ident:
            return
        if ident in self._catalog:
            self.render_firmwares(ident)
            return
        for w in self.list.winfo_children():
            w.destroy()
        self.hint = loading_row(self.list, tr("Загрузка списка…", "Loading list…"))
        self.hint.grid(row=0, column=0, sticky="w", padx=8, pady=8)

        def work():
            return fetch_firmwares(ident)

        def done(items):
            self._catalog[ident] = items
            if self.model_var.get() and self._by_label.get(self.model_var.get()) == ident:
                self.render_firmwares(ident)

        def fail(e):
            for w in self.list.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.list, text=tr(f"Не удалось получить список: {e}", f"Could not fetch the list: {e}"),
                         font=font(12), text_color=BADGE["bad"][1], anchor="w", justify="left",
                         wraplength=560).grid(row=0, column=0, sticky="w", padx=8, pady=8)

        self.bg.run(work, done, fail)

    def render_firmwares(self, identifier: str) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        items = self._catalog.get(identifier, [])
        present = self._present_builds(identifier)
        if not items:
            ctk.CTkLabel(self.list, text=tr("Для этой модели прошивок не найдено.",
                                            "No firmware found for this model."),
                         font=font(12), text_color=MUTED).grid(row=0, column=0, sticky="w", padx=8, pady=8)
            return
        for r, fw in enumerate(items):
            self._fw_row(r, fw, in_library=fw.build in present)

    def _fw_row(self, r: int, fw, in_library: bool) -> None:
        # компактная строка в одну линию — чтобы влезало больше версий
        row = ctk.CTkFrame(self.list, fg_color=STRIPE if r % 2 else "transparent", corner_radius=4)
        row.grid(row=r, column=0, sticky="ew")
        row.grid_columnconfigure(2, weight=1)
        key = (fw.identifier, fw.build)
        var = ctk.BooleanVar(value=key in self.selected)
        state = "normal"
        if in_library:
            var.set(False)
            state = "disabled"
        cb = ctk.CTkCheckBox(row, text="", variable=var, width=18, checkbox_width=16, checkbox_height=16,
                             corner_radius=4, fg_color=ACCENT, hover_color=ACCENT_HOVER, checkmark_color=ACCENT_TEXT,
                             border_color=BORDER, state=state, command=lambda: self._toggle(key, fw, var))
        cb.grid(row=0, column=0, padx=(10, 8), pady=3)
        ctk.CTkLabel(row, text=f"iOS {fw.version}", font=font(12, True), text_color=TEXT, width=86,
                     anchor="w").grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(row, text=f"{fw.build} · {human_size(fw.size)}", font=font(10), text_color=MUTED,
                     anchor="w").grid(row=0, column=2, sticky="w", padx=(6, 0))
        if in_library:
            txt, kind = tr("в папке", "in folder"), "ok"
        elif fw.signed:
            txt, kind = tr("подписывается", "signed"), "ok"
        else:
            txt, kind = tr("не подписывается", "unsigned"), "info"
        dot = ctk.CTkFrame(row, fg_color="transparent")
        dot.grid(row=0, column=3, sticky="e", padx=(6, 10))
        StatusDot(dot, kind).pack(side="left", padx=(0, 4))
        ctk.CTkLabel(dot, text=txt, font=font(10), text_color=MUTED).pack(side="left")
        add_row_hover(row, base=STRIPE if r % 2 else "transparent", hover=HOVER)

    def _toggle(self, key, fw, var) -> None:
        if var.get():
            self.selected[key] = fw
        else:
            self.selected.pop(key, None)
        self.update_summary()

    def select_all_current(self) -> None:
        ident = self._by_label.get(self.model_var.get())
        if not ident:
            return
        present = self._present_builds(ident)
        for fw in self._catalog.get(ident, []):
            if fw.build not in present:
                self.selected[(fw.identifier, fw.build)] = fw
        self.render_firmwares(ident)
        self.update_summary()

    def clear_current(self) -> None:
        ident = self._by_label.get(self.model_var.get())
        if not ident:
            return
        for fw in self._catalog.get(ident, []):
            self.selected.pop((fw.identifier, fw.build), None)
        self.render_firmwares(ident)
        self.update_summary()

    def update_summary(self) -> None:
        n = len(self.selected)
        total = sum(f.size for f in self.selected.values())
        if n:
            self.summary.configure(text=tr(f"В списке на загрузку: {n} · ~{human_size(total)}",
                                           f"In download list: {n} · ~{human_size(total)}"))
        else:
            self.summary.configure(text=tr("Список пуст — отметьте версии выше",
                                           "List is empty — tick versions above"))
        self.dl_btn.configure(text=tr(f"Скачать выбранные ({n})", f"Download selected ({n})") if n
                              else tr("Скачать выбранные", "Download selected"),
                              state="disabled" if (self.busy or not n) else "normal")

    # ---- очередь загрузки ----
    def request_cancel(self) -> None:
        self.cancel_requested = True
        self.prog_title.configure(text=tr("Останавливаем…", "Stopping…"))

    def _esc_close(self) -> None:
        # во время загрузки Esc не закрывает окно резко, а останавливает загрузку
        if self.busy:
            self.request_cancel()
        else:
            self.destroy()

    def set_busy(self, busy: bool, outcome: str = "") -> None:
        self.busy = busy
        self.cancel_requested = False
        self.model_menu.configure(state="disabled" if busy else "normal")
        self.multi_btn.configure(state="disabled" if busy else "normal")
        self.update_summary()
        if busy:
            self.prog.grid(row=4, column=0, sticky="ew", padx=20, pady=(0, 16))
            reveal(self.prog, 0, 16)
            self.dl_jelly.start()
        elif outcome == "ok":
            self.prog_bar.set(1.0)
            self.dl_jelly.celebrate()
            self.after(4500, self._hide_prog)
        elif outcome == "bad":
            self.dl_jelly.droop()
            self.after(5000, self._hide_prog)
        else:
            self.dl_jelly.stop()
            self.prog.grid_remove()

    def _hide_prog(self) -> None:
        if self.busy:
            return
        self.dl_jelly.stop()
        self.dl_jelly.reset_mood()
        self.prog.grid_remove()

    def download_selected(self) -> None:
        if self.busy or not self.selected:
            return
        folder = self.cfg.get("library", "")
        if not folder:
            messagebox.showinfo(tr("Папка", "Folder"), tr("Сначала выберите папку для прошивок.",
                                                          "Choose a firmware folder first."))
            self.choose_folder()
            return
        warns = library_warnings(folder, need_write=True)
        if warns:
            messagebox.showerror(tr("Папка", "Folder"), "\n".join(warns))
            return
        queue_items = list(self.selected.values())
        n = len(queue_items)
        if not messagebox.askyesno(tr("Загрузка прошивок", "Firmware downloads"),
                                   tr(f"Скачать {n} шт. в папку:\n{folder}?",
                                      f"Download {n} file(s) to:\n{folder}?")):
            return
        self.set_busy(True)
        from iflasher.download import download, verify
        dest_dir = Path(folder)

        def ui(fn, *a):
            self.bg.ui(fn, *a)

        def file_prog(what):
            def cb(done, total):
                if total:
                    ui(self.prog_bar.set, done / total)
                    ui(self.dl_jelly.bump, 0.06)
                    ui(self.prog_pct.configure, {"text": f"{done * 100 // total}%"})
                    sub = f"{what} {human_size(done)} " + tr("из", "of") + f" {human_size(total)}"
                    rate = _smooth_byte_rate(self, what, done)
                    if rate > 0:
                        sub += "   ·   " + human_size(int(rate)) + "/" + tr("с", "s")
                        sub += "   ·   " + tr("осталось ", "") + fmt_eta((total - done) / rate) + tr("", " left")
                    ui(self.prog_sub.configure, {"text": sub})
            return cb

        def work():
            done_ok, failed = [], []
            for idx, fw in enumerate(queue_items, 1):
                if self.cancel_requested:
                    break
                ui(self.prog_title.configure, {"text": tr(
                    f"iOS {fw.version} · {model_name(fw.identifier)}",
                    f"iOS {fw.version} · {model_name(fw.identifier)}")})
                ui(self.overall.configure, {"text": tr(f"Файл {idx} из {n}", f"File {idx} of {n}")})
                ui(self.dl_jelly.bump, 0.5)
                ui(self.prog_bar.set, 0)
                dest = dest_dir / fw.file_name
                if dest.exists():
                    done_ok.append(fw)
                    continue
                try:
                    path = download(fw.url, dest, fw.size, file_prog(tr("Скачано", "Downloaded")),
                                    lambda: self.cancel_requested)
                    ui(self.prog_sub.configure, {"text": tr("Проверка файла…", "Verifying file…")})
                    ok = verify(path, fw.sha1, fw.sha256, file_prog(tr("Проверено", "Verified")),
                                lambda: self.cancel_requested)
                    if ok is False:
                        path.unlink(missing_ok=True)
                        failed.append((fw, tr("ошибка контрольной суммы", "checksum error")))
                    else:
                        done_ok.append(fw)
                except Cancelled:
                    break
                except Exception as e:  # noqa: BLE001
                    failed.append((fw, str(e)))
            return done_ok, failed

        def done(res):
            ok, failed = res
            outcome = "bad" if failed else ("ok" if ok else "")
            self.set_busy(False, outcome=outcome)
            for fw in ok:
                self.selected.pop((fw.identifier, fw.build), None)
            self.app.fw_page.scan()
            self.load_model()
            self.update_summary()
            msg = tr(f"Скачано: {len(ok)}.", f"Downloaded: {len(ok)}.")
            if failed:
                msg += "\n" + tr("Не удалось:", "Failed:") + "\n" + "\n".join(
                    f"• iOS {fw.version} — {err}" for fw, err in failed)
            if self.cancel_requested or (not ok and not failed):
                msg = tr(f"Остановлено. Скачано: {len(ok)}. Недокачанные части сохранены.",
                         f"Stopped. Downloaded: {len(ok)}. Partial files are kept.")
            messagebox.showinfo(tr("Загрузка прошивок", "Firmware downloads"), msg)

        def fail(e):
            self.set_busy(False, outcome="bad")
            messagebox.showerror(tr("Загрузка прошивок", "Firmware downloads"), str(e))

        self.bg.run(work, done, fail)


# ---------- страница «Аккумулятор» (плотная) ----------

class BatteryPage(ctk.CTkFrame):
    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color=BG)
        self.app = app
        self.bg = app.bg
        self.last_report: Optional[BatteryReport] = None
        self.last_ioreg: dict = {}
        self._before: Optional[BatteryReport] = None  # «старая» АКБ для сравнения при замене
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text=tr("Аккумулятор", "Battery"), font=font(15, True), text_color=TEXT).grid(
            row=0, column=0, sticky="w")
        self.status_dot = StatusDot(bar, "info")
        self.status_dot.grid(row=0, column=1, padx=(0, 4))
        self.verdict = Badge(bar, tr("не проверено", "not checked"), "info")
        self.verdict.grid(row=0, column=2, padx=(0, 8))
        # эти действия имеют смысл только после проверки — прячем их, пока отчёта нет
        self.calib_link = link_button(bar, tr("Калибровка здоровья", "Calibrate health"),
                                      lambda: InfoDialog(self, tr("Калибровка здоровья", "Battery health calibration"),
                                                         calibration_guide()))
        self.calib_link.grid(row=0, column=3)
        self.msg_link = link_button(bar, tr("Сообщение об АКБ", "Battery message"),
                                    lambda: InfoDialog(self, tr("Сообщение об аккумуляторе", "Battery message"),
                                                       repair_guide()))
        self.msg_link.grid(row=0, column=4)
        self.export_link = link_button(bar, tr("Экспорт отчёта", "Export report"), self.export_report)
        self.export_link.grid(row=0, column=5)
        self.check_btn = primary_button(bar, tr("Проверить", "Check"), self.refresh, width=130)
        self.check_btn.grid(row=0, column=6, padx=(8, 0))
        self._bar_actions = (self.calib_link, self.msg_link, self.export_link, self.check_btn)

        # прокручиваемое тело — чтобы плитки, карточка здоровья, таблица, блок
        # замены и находки помещались при любом размере окна
        self.body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew")
        self.body.grid_columnconfigure(0, weight=1)

        # ряд плиток-показателей (как на «Устройстве»)
        self.tiles = ctk.CTkFrame(self.body, fg_color="transparent")
        self.tiles.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.tiles.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="bt")
        self.tile_health = StatTile(self.tiles, tr("Здоровье", "Health"), icon="health")
        self.tile_health.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.tile_cycles = StatTile(self.tiles, tr("Циклы", "Cycles"), icon="refresh")
        self.tile_cycles.grid(row=0, column=1, sticky="ew", padx=6)
        self.tile_temp = StatTile(self.tiles, tr("Температура", "Temperature"), icon="thermo")
        self.tile_temp.grid(row=0, column=2, sticky="ew", padx=6)
        self.tile_pair = StatTile(self.tiles, tr("Привязка", "Pairing"), icon="lock")
        self.tile_pair.grid(row=0, column=3, sticky="ew", padx=(6, 0))

        # наглядная карточка здоровья: кольцевой индикатор (gauge) + детали
        self.health_card = Card(self.body)
        self.health_card.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        self.health_card.grid_columnconfigure(1, weight=1)
        self.health_ring = Ring(self.health_card, 140)
        self.health_ring.grid(row=0, column=0, rowspan=3, padx=(18, 20), pady=18)
        ctk.CTkLabel(self.health_card, text=tr("Здоровье аккумулятора", "Battery health"),
                     font=font(14, True), text_color=TEXT, anchor="w").grid(
            row=0, column=1, sticky="sw", pady=(18, 0), padx=(0, 16))
        self.health_verdict = Badge(self.health_card, tr("не проверено", "not checked"), "info")
        self.health_verdict.grid(row=0, column=2, sticky="se", pady=(18, 0), padx=(0, 16))
        self.health_sub = ctk.CTkLabel(self.health_card, text="", font=font(12), text_color=MUTED,
                                       anchor="w", justify="left", wraplength=480)
        self.health_sub.grid(row=1, column=1, columnspan=2, sticky="nw", pady=(7, 0), padx=(0, 16))
        self.health_detail = ctk.CTkLabel(self.health_card, text="", font=font(11), text_color=MUTED,
                                          anchor="w", justify="left", wraplength=480)
        self.health_detail.grid(row=2, column=1, columnspan=2, sticky="nw", pady=(5, 18), padx=(0, 16))

        self.table = KVTable(self.body, tr("Показатели", "Readings"))
        self.table.grid(row=2, column=0, sticky="ew")

        # пустое состояние — пока не нажали «Проверить» (оверлей поверх тела)
        self.empty = self._build_empty(self)
        self.empty.grid(row=1, column=0, sticky="nsew")

        # блок замены
        repl = Card(self.body)
        repl.grid(row=3, column=0, sticky="ew", pady=10)
        repl.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(repl, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 0))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(head, text=tr("Замена батареи", "Battery replacement"), font=font(13, True), text_color=TEXT,
                     anchor="w").grid(row=0, column=0, sticky="w")
        self.pairing_badge = Badge(head, "", "info")
        ctk.CTkLabel(repl, anchor="w", justify="left", font=font(11), text_color=MUTED, wraplength=680,
                     text=tr("Серийный номер и циклы хранятся в чипе батареи, а не в iOS. По USB их не переписать — "
                             "это делает программатор. Сохраните данные старой батареи ДО замены.",
                             "The serial number and cycles live in the battery chip, not in iOS. They cannot be "
                             "rewritten over USB — a programmer does that. Save the old battery's data BEFORE "
                             "replacing it.")).grid(row=1, column=0, sticky="ew", padx=14, pady=(2, 8))
        btns = ctk.CTkFrame(repl, fg_color="transparent")
        btns.grid(row=2, column=0, sticky="w", padx=10, pady=(0, 8))
        secondary_button(btns, tr("Сохранить данные старой батареи", "Save old battery data"), self.save_profile,
                         width=270).pack(side="left", padx=4)
        link_button(btns, tr("Инструкция по замене", "Replacement guide"),
                    lambda: InfoDialog(self, tr("Замена батареи", "Battery replacement"),
                                       replacement_guide())).pack(side="left", padx=4)

        # мастер проверки: «запомнить старую» → заменить АКБ → «проверить новую» (сравнение)
        ctk.CTkFrame(repl, height=2, corner_radius=0, fg_color=DIVIDER).grid(row=3, column=0, sticky="ew", padx=14, pady=(2, 8))
        wiz = ctk.CTkFrame(repl, fg_color="transparent")
        wiz.grid(row=4, column=0, sticky="ew", padx=10, pady=(0, 6))
        wiz.grid_columnconfigure(2, weight=1)
        secondary_button(wiz, tr("① Запомнить старую", "① Remember old"), self.snapshot_old,
                         width=190).grid(row=0, column=0, padx=4)
        self.check_new_btn = primary_button(wiz, tr("② Проверить новую", "② Check new"), self.check_new, width=190)
        self.check_new_btn.grid(row=0, column=1, padx=4)
        self.before_chip = ctk.CTkLabel(wiz, text=tr("старая не запомнена", "old not saved"),
                                        font=font(11), text_color=MUTED, anchor="w")
        self.before_chip.grid(row=0, column=2, sticky="w", padx=10)

        self.findings = ctk.CTkFrame(self.body, fg_color="transparent")
        self.findings.grid(row=4, column=0, sticky="ew", pady=(4, 0))
        self.findings.grid_columnconfigure(0, weight=1)

        self._show_empty(True)

    def _build_empty(self, master) -> ctk.CTkFrame:
        w = ctk.CTkFrame(master, fg_color="transparent")
        inner = ctk.CTkFrame(w, fg_color="transparent")
        inner.place(relx=0.5, rely=0.42, anchor="center")
        box = ctk.CTkFrame(inner, width=72, height=72, corner_radius=20, fg_color=ACCENT_SOFT)
        box.grid(row=0, column=0, pady=(0, 14))
        box.grid_propagate(False)
        Icon(box, "battery", 34, "accent", bg=ACCENT_SOFT).place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(inner, text=tr("Проверьте аккумулятор", "Check the battery"),
                     font=font(18, True), text_color=TEXT).grid(row=1, column=0)
        ctk.CTkLabel(inner, text=tr("Подключите iPhone и нажмите «Проверить» — покажем здоровье,\n"
                                    "циклы, ёмкость и привязку батареи.",
                                    "Connect an iPhone and press \u00abCheck\u00bb — we'll show health,\n"
                                    "cycles, capacity and battery pairing."),
                     font=font(12), text_color=MUTED, justify="center").grid(row=2, column=0, pady=(6, 16))
        primary_button(inner, tr("Проверить", "Check"), self.refresh, width=160).grid(row=3, column=0)
        return w

    def _show_empty(self, empty: bool) -> None:
        if empty:
            self.body.grid_remove()
            self.empty.grid()
        else:
            self.empty.grid_remove()
            self.body.grid()
        # пока нет отчёта — верхние действия (ссылки + «Проверить») скрыты:
        # проверку запускает центральная кнопка пустого состояния, без дубля
        for w in getattr(self, "_bar_actions", ()):
            try:
                w.grid_remove() if empty else w.grid()
            except tk.TclError:
                pass

    def refresh(self) -> None:
        from iflasher.device import read_battery_report

        self.check_btn.configure(state="disabled", text=tr("Читаем…", "Reading…"))

        def done(res):
            self.check_btn.configure(state="normal", text=tr("Проверить", "Check"))
            self.last_report, self.last_ioreg = res
            self.show(res[0])

        def fail(e):
            self.check_btn.configure(state="normal", text=tr("Проверить", "Check"))
            messagebox.showerror(tr("Аккумулятор", "Battery"), str(e))

        self.bg.run(read_battery_report, done, fail)

    def save_profile(self) -> None:
        if not self.last_report:
            messagebox.showinfo(tr("Данные батареи", "Battery data"), tr("Сначала нажмите «Проверить».",
                                                                         "Press \u00abCheck\u00bb first."))
            return
        default = f"battery-{self.last_report.battery_serial or 'unknown'}.json"
        path = filedialog.asksaveasfilename(title=tr("Сохранить данные старой батареи", "Save old battery data"),
                                            defaultextension=".json", initialfile=default,
                                            filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(battery_profile(self.last_ioreg, self.last_report),
                                             ensure_ascii=False, indent=2, default=repr), encoding="utf-8")
        except OSError as e:
            messagebox.showerror(tr("Данные батареи", "Battery data"), str(e))
            return
        messagebox.showinfo(tr("Готово", "Done"),
                            tr(f"Данные сохранены:\n{path}\n\nПередайте файл в программатор при записи "
                               "новой батареи.",
                               f"Data saved:\n{path}\n\nGive the file to the programmer when writing "
                               "the new battery."))

    # ---------- экспорт отчёта по устройству и аккумулятору ----------
    def _report_sections(self, d, r):
        """Список секций отчёта: [(заголовок, [(ключ, значение), ...]), ...]."""
        mah = tr(" мА·ч", " mAh")
        secs = []
        if d:
            title = d.name or model_name(d.product_type)
            dev = [(tr("Название", "Name"), title),
                   (tr("Модель", "Model"), model_name(d.product_type)),
                   (tr("Идентификатор", "Identifier"), d.product_type or "—"),
                   ("iOS", f"{d.ios_version or '—'}" + (f" ({d.build})" if d.build else "")),
                   (tr("Режим", "Mode"), tr("Обычный", "Normal") if d.mode == "Normal" else (d.mode or "—")),
                   (tr("Серийный номер", "Serial"), d.serial or "—"),
                   ("ECID", str(d.ecid) if d.ecid else "—"),
                   ("UDID", d.udid or "—"),
                   (tr("Номер модели", "Model number"), d.model_number or "—"),
                   (tr("Регион", "Region"), d.region or "—"),
                   (tr("Активация", "Activation"),
                    {"Activated": tr("Активирован", "Activated"),
                     "Unactivated": tr("Не активирован", "Not activated")}.get(d.activation, d.activation or "—"))]
            if d.disk_capacity and d.disk_available is not None:
                used = d.disk_capacity - d.disk_available
                dev.append((tr("Память", "Storage"), tr(
                    f"занято {human_size(used)}, свободно {human_size(d.disk_available)} из {human_size(d.disk_capacity)}",
                    f"used {human_size(used)}, free {human_size(d.disk_available)} of {human_size(d.disk_capacity)}")))
            if d.battery_level is not None:
                dev.append((tr("Заряд", "Charge"), f"{d.battery_level}%"))
            secs.append((tr("Устройство", "Device"), dev))
        if r:
            hv = r.health_percent
            hk = None if hv is None else ("ok" if hv >= 90 else "warn" if hv >= 80 else "bad")
            verdict = {"ok": tr("хорошее", "good"), "warn": tr("среднее", "fair"),
                       "bad": tr("требует замены", "replace soon")}.get(hk, tr("нет данных", "no data"))
            bat = [(tr("Здоровье", "Health"),
                    (f"{hv:.0f}% — {verdict}" if hv is not None else f"— ({verdict})"))]
            if r.health_ios is not None and r.health_computed is not None:
                bat.append((tr("iOS / расчёт", "iOS / estimate"),
                            f"{r.health_ios:.0f}% / {r.health_computed:.0f}%"))
            if r.full_charge_capacity and r.design_capacity:
                bat.append((tr("Ёмкость", "Capacity"),
                            f"{r.full_charge_capacity} / {r.design_capacity}{mah}"))
            bat += [(tr("Циклы зарядки", "Charge cycles"),
                     "—" if r.cycle_count is None else str(r.cycle_count)),
                    (tr("Температура", "Temperature"),
                     "—" if r.temperature_c is None else f"{r.temperature_c:.1f} °C"),
                    (tr("Напряжение", "Voltage"),
                     "—" if r.voltage_mv is None else f"{r.voltage_mv} {tr('мВ', 'mV')}"),
                    (tr("Текущий заряд", "Level"),
                     "—" if r.level_percent is None else f"{r.level_percent}%"),
                    (tr("Серийный номер АКБ", "Battery serial"), r.battery_serial or "—")]
            secs.append((tr("Аккумулятор", "Battery"), bat, hk))
        return secs

    def _report_text(self, d, r) -> str:
        from datetime import datetime
        lines = ["iFlasher — " + tr("отчёт по устройству", "device report"),
                 datetime.now().strftime("%Y-%m-%d %H:%M"), ""]
        for sec in self._report_sections(d, r):
            lines.append(sec[0].upper())
            lines.append("-" * len(sec[0]))
            w = max((len(k) for k, _ in sec[1]), default=0)
            for k, v in sec[1]:
                lines.append(f"{k.ljust(w)}  {v}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def _report_html(self, d, r) -> str:
        from datetime import datetime
        from html import escape
        colmap = {"ok": "#1A8F4C", "warn": "#B26A00", "bad": "#C9372E"}
        blocks = []
        for sec in self._report_sections(d, r):
            hk = sec[2] if len(sec) > 2 else None
            accent = colmap.get(hk, "#E06231")
            rows = "".join(
                f'<tr><td class="k">{escape(str(k))}</td><td class="v">{escape(str(v))}</td></tr>'
                for k, v in sec[1])
            blocks.append(
                f'<section><h2 style="border-color:{accent}">{escape(sec[0])}</h2>'
                f'<table>{rows}</table></section>')
        title = tr("Отчёт iFlasher", "iFlasher report")
        gen = tr("Создано", "Generated")
        return (
            "<!DOCTYPE html><html lang=\"" + tr("ru", "en") + "\"><head>"
            "<meta charset=\"utf-8\"><title>" + escape(title) + "</title>"
            "<style>"
            "body{font-family:'Noto Sans',system-ui,sans-serif;background:#F6F4F1;color:#211C18;"
            "margin:0;padding:32px;line-height:1.5}"
            ".wrap{max-width:720px;margin:0 auto}"
            "h1{font-size:22px;margin:0 0 2px}.meta{color:#5F574F;font-size:13px;margin-bottom:24px}"
            "section{background:#fff;border:1px solid #ECE6DE;border-radius:14px;padding:18px 20px;margin-bottom:16px}"
            "h2{font-size:15px;margin:0 0 12px;padding-left:10px;border-left:3px solid #E06231}"
            "table{width:100%;border-collapse:collapse;font-size:14px}"
            "td{padding:5px 0;vertical-align:top;border-bottom:1px solid #F2EDE6}"
            "tr:last-child td{border-bottom:0}"
            ".k{color:#5F574F;width:42%}.v{font-weight:600}"
            "footer{color:#9b9188;font-size:12px;margin-top:8px;text-align:center}"
            "</style></head><body><div class=\"wrap\">"
            "<h1>" + escape(title) + "</h1>"
            "<div class=\"meta\">" + gen + ": " + datetime.now().strftime("%Y-%m-%d %H:%M") + "</div>"
            + "".join(blocks) +
            "<footer>iFlasher · github.com/mr1garik/iflasher</footer>"
            "</div></body></html>")

    def export_report(self) -> None:
        d = getattr(self.app, "device", None)
        r = self.last_report
        if not d and not r:
            messagebox.showinfo(tr("Отчёт", "Report"),
                                tr("Сначала подключите устройство или нажмите «Проверить».",
                                   "Connect a device or press \u00abCheck\u00bb first."))
            return
        base = (d.name if d and d.name else (model_name(d.product_type) if d else "iflasher"))
        safe = re.sub(r"[^\w.-]+", "_", base).strip("_") or "iflasher"
        default = f"iflasher-report-{safe}.html"
        path = filedialog.asksaveasfilename(
            title=tr("Сохранить отчёт", "Save report"), defaultextension=".html", initialfile=default,
            filetypes=[("HTML", "*.html"), (tr("Текст", "Text"), "*.txt")])
        if not path:
            return
        try:
            text = self._report_text(d, r) if path.lower().endswith(".txt") else self._report_html(d, r)
            Path(path).write_text(text, encoding="utf-8")
        except OSError as e:
            messagebox.showerror(tr("Отчёт", "Report"), str(e))
            return
        messagebox.showinfo(tr("Готово", "Done"), tr(f"Отчёт сохранён:\n{path}", f"Report saved:\n{path}"))

    def _before_summary(self, r: BatteryReport) -> str:
        cyc = "—" if r.cycle_count is None else str(r.cycle_count)
        hp = "—" if r.health_percent is None else f"{r.health_percent:.0f}%"
        return tr(f"старая: {cyc} циклов · {hp}", f"old: {cyc} cycles · {hp}")

    def snapshot_old(self) -> None:
        """Шаг ①: запоминаем показатели текущей (старой) батареи для сравнения."""
        if not self.last_report:
            messagebox.showinfo(tr("Замена батареи", "Battery replacement"),
                                tr("Сначала нажмите «Проверить», чтобы прочитать старую батарею.",
                                   "Press \u00abCheck\u00bb first to read the old battery."))
            return
        self._before = self.last_report
        self.before_chip.configure(text=self._before_summary(self._before) + tr("  ·  замените АКБ и жмите ②",
                                                                                "  ·  swap the battery, then ②"),
                                   text_color=ACCENT)

    def check_new(self) -> None:
        """Шаг ②: читаем новую батарею и сравниваем со «старой»."""
        from iflasher.device import read_battery_report

        self.check_new_btn.configure(state="disabled", text=tr("Читаем…", "Reading…"))

        def done(res):
            self.check_new_btn.configure(state="normal", text=tr("② Проверить новую", "② Check new"))
            self.last_report, self.last_ioreg = res
            extra = compare_replacement(self._before, res[0]) if self._before else None
            if extra is None:
                messagebox.showinfo(tr("Замена батареи", "Battery replacement"),
                                    tr("«Старая» не запомнена — показываю только новую. Для сравнения "
                                       "сначала нажмите ① на старой батарее.",
                                       "No \u00abold\u00bb snapshot — showing the new battery only. For a "
                                       "comparison, press ① on the old battery first."))
            self.show(res[0], extra=extra)

        def fail(e):
            self.check_new_btn.configure(state="normal", text=tr("② Проверить новую", "② Check new"))
            messagebox.showerror(tr("Аккумулятор", "Battery"), str(e))

        self.bg.run(read_battery_report, done, fail)

    def show(self, r: BatteryReport, extra: Optional[list["Finding"]] = None) -> None:
        all_findings = (extra or []) + r.findings
        worst = max((f.level for f in all_findings),
                    key=[Level.OK, Level.INFO, Level.WARNING, Level.PROBLEM].index, default=Level.INFO)
        verdict = {Level.OK: (tr("Аккумулятор в порядке", "Battery is fine"), "ok"),
                   Level.INFO: (tr("Проверено", "Checked"), "info"),
                   Level.WARNING: (tr("Обратите внимание", "Take note"), "warn"),
                   Level.PROBLEM: (tr("Найдены проблемы", "Problems found"), "bad")}[worst]
        self.verdict.set(*verdict)
        self.status_dot.set(verdict[1])
        self._show_empty(False)

        def f(v, s=""):
            if v is None:
                return "—"
            if isinstance(v, bool):
                return tr("да", "yes") if v else tr("нет", "no")
            return f"{v}{s}"

        state = pairing_state(r)
        pairing_text = {PairingState.PAIRED: tr("привязана", "paired"),
                        PairingState.UNKNOWN_PART: tr("Неизвестная деталь", "Unknown Part"),
                        PairingState.UNCERTAIN: tr("не определено", "undetermined")}[state]
        mah = tr(" мА·ч", " mAh")
        # здоровье двумя способами: как показывает iOS и расчёт по ёмкостям
        if r.health_ios is not None and r.health_computed is not None:
            diff = abs(r.health_ios - r.health_computed)
            mark = tr("  ⚠ расхождение", "  ⚠ mismatch") if diff > HEALTH_MISMATCH_THRESHOLD else ""
            health_rows = [
                (tr("Здоровье (iOS)", "Health (iOS)"), f(r.health_ios, "%")),
                (tr("Здоровье (расчёт)", "Health (computed)"), f(r.health_computed, "%") + mark),
            ]
        else:
            src = tr(" (iOS)", " (iOS)") if r.health_source and r.health_source.startswith("iOS") \
                else tr(" (расчёт)", " (computed)") if r.health_percent is not None else ""
            health_rows = [(tr("Здоровье", "Health") + src, f(r.health_percent, "%"))]
        self.table.set_rows(health_rows + [
            (tr("Циклы зарядки", "Charge cycles"), f(r.cycle_count)),
            (tr("Заводская ёмкость", "Design capacity"), f(r.design_capacity, mah)),
            (tr("Фактическая ёмкость", "Full-charge capacity"), f(r.full_charge_capacity, mah)),
            (tr("Текущий заряд", "Current charge"), f(r.level_percent, "%")),
            (tr("Температура", "Temperature"), f(r.temperature_c, " °C")),
            (tr("Напряжение", "Voltage"), f(r.voltage_mv, tr(" мВ", " mV"))),
            (tr("Заряжается", "Charging"), f(r.is_charging)),
            (tr("Серийный номер АКБ", "Battery serial"), f(r.battery_serial)),
            (tr("Привязка", "Pairing"), pairing_text),
        ])
        badge = {PairingState.PAIRED: (tr("Батарея привязана", "Battery paired"), "ok"),
                 PairingState.UNKNOWN_PART: (tr("Неизвестная деталь", "Unknown Part"), "bad"),
                 PairingState.UNCERTAIN: (tr("Привязка не определена", "Pairing undetermined"), "info")}[state]
        self.pairing_badge.set(*badge)
        self.pairing_badge.grid(row=0, column=1, sticky="e")

        # плитки-показатели
        hv = r.health_percent
        hkind = None if hv is None else ("ok" if hv >= 90 else "warn" if hv >= 80 else "bad")
        self.tile_health.set(tr("Здоровье", "Health"), f(hv, "%"), hkind)

        # наглядная карточка здоровья — кольцевой индикатор
        hcol = BADGE[hkind][1] if hkind else MUTED
        self.health_ring.set((hv or 0) / 100.0, hcol, f(hv, "%"))
        hverdict = {"ok": (tr("Хорошее", "Good"), "ok"),
                    "warn": (tr("Среднее", "Fair"), "warn"),
                    "bad": (tr("Требует замены", "Replace soon"), "bad")}.get(
            hkind, (tr("нет данных", "no data"), "info"))
        self.health_verdict.set(*hverdict)
        cap = ""
        if r.full_charge_capacity and r.design_capacity:
            cap = tr(f"Фактическая ёмкость {r.full_charge_capacity} из {r.design_capacity}{mah}",
                     f"Full-charge capacity {r.full_charge_capacity} of {r.design_capacity}{mah}")
        cyc = tr(f"{r.cycle_count} циклов зарядки", f"{r.cycle_count} charge cycles") \
            if r.cycle_count is not None else ""
        self.health_sub.configure(text="  ·  ".join(p for p in (cap, cyc) if p) or
                                  tr("Подробные показатели — в таблице ниже.", "Detailed readings below."))
        # вторая строка: сравнение двух способов оценки здоровья, если есть оба
        hi, hcmp = r.health_ios, r.health_computed
        if hi is not None and hcmp is not None:
            self.health_detail.configure(text=tr(
                f"iOS показывает {hi:.0f}%, расчёт по ёмкости — {hcmp:.0f}%.",
                f"iOS reports {hi:.0f}%, capacity-based estimate — {hcmp:.0f}%."))
        else:
            self.health_detail.configure(text="")
        self.tile_cycles.set(tr("Циклы", "Cycles"), f(r.cycle_count))
        self.tile_temp.set(tr("Температура", "Temperature"), f(r.temperature_c, " °C"))
        self.tile_pair.set(tr("Привязка", "Pairing"), pairing_text, badge[1])

        for w in self.findings.winfo_children():
            w.destroy()
        for i, fnd in enumerate(all_findings):
            kind = LEVEL_BADGE[fnd.level]
            card = Card(self.findings)
            card.grid(row=i, column=0, sticky="ew", pady=3)
            card.grid_columnconfigure(1, weight=1)
            ctk.CTkFrame(card, width=4, height=10, corner_radius=2, fg_color=BADGE[kind][1]).grid(
                row=0, column=0, rowspan=2, sticky="ns", padx=(10, 10), pady=10)
            ctk.CTkLabel(card, text=fnd.title, font=font(13, True), text_color=TEXT, anchor="w").grid(
                row=0, column=1, sticky="w", pady=(10, 0))
            ctk.CTkLabel(card, text=fnd.details, font=font(11), text_color=MUTED, anchor="w", justify="left",
                         wraplength=660).grid(row=1, column=1, sticky="w", pady=(2, 10), padx=(0, 14))


# ---------- страница «Несколько телефонов» ----------

class MultiRow(Card):
    """Телефон в мультипрошивке: отметка + СВОЯ прошивка + СВОЁ действие на каждый."""

    def __init__(self, master, dev: DeviceState, firmwares: list[IpswInfo],
                 on_change: Callable[[], None]) -> None:
        super().__init__(master, corner_radius=10, elevate=False)  # в плотном списке тень лишняя
        self.dev = dev
        self.firmwares = firmwares
        self._on_change = on_change
        self.grid_columnconfigure(2, weight=1)

        # отметка «участвует»
        self.include = ctk.BooleanVar(value=bool(firmwares))
        self.cb = ctk.CTkCheckBox(self, text="", variable=self.include, width=24,
                                  checkbox_width=20, checkbox_height=20, corner_radius=5,
                                  fg_color=ACCENT, hover_color=ACCENT_HOVER, checkmark_color=ACCENT_TEXT,
                                  border_color=BORDER, command=self._changed)
        self.cb.grid(row=0, column=0, rowspan=4, padx=(14, 4), pady=12)

        # аватар-иконка телефона
        avatar = ctk.CTkFrame(self, width=38, height=38, corner_radius=10, fg_color=ACCENT_SOFT)
        avatar.grid(row=0, column=1, rowspan=4, padx=(4, 12), pady=12)
        avatar.grid_propagate(False)
        Icon(avatar, "phone", 20, "accent", bg=ACCENT_SOFT).place(relx=0.5, rely=0.5, anchor="center")

        # модель + ECID + прогресс + статус (левая колонка)
        ctk.CTkLabel(self, text=model_name(dev.product_type), font=font(13, True), text_color=TEXT,
                     anchor="w").grid(row=0, column=2, sticky="w", padx=(0, 10), pady=(12, 0))
        ctk.CTkLabel(self, text=f"ECID {dev.ecid_hex}" if dev.ecid_hex else tr("без ECID", "no ECID"),
                     font=font(10), text_color=MUTED, anchor="w").grid(row=1, column=2, sticky="w", padx=(0, 10))
        self.bar = ctk.CTkProgressBar(self, height=6, corner_radius=3, progress_color=ACCENT)
        self.bar.set(0)
        self.bar.grid(row=2, column=2, sticky="ew", padx=(0, 10), pady=(6, 2))
        self.status = ctk.CTkLabel(self, text=tr("Готов", "Ready"), font=font(11), text_color=MUTED, anchor="w")
        self.status.grid(row=3, column=2, sticky="w", padx=(0, 10), pady=(0, 12))

        # СВОЯ прошивка
        self.fw_by_label: dict[str, IpswInfo] = {self._label(f): f for f in firmwares}
        labels = list(self.fw_by_label.keys()) or [tr("нет прошивки", "no firmware")]
        self.fw_menu = ctk.CTkOptionMenu(self, values=labels, width=200, font=font(12),
                                         fg_color=CARD, button_color=CARD, text_color=TEXT,
                                         dropdown_fg_color=CARD, dropdown_text_color=TEXT,
                                         command=lambda _v: self._changed())
        self.fw_menu.grid(row=0, column=3, rowspan=4, padx=6)

        # СВОЁ действие
        self.act_by_label: dict[str, Mode] = {tr("Обновить", "Update"): Mode.UPDATE,
                                              tr("Сброс", "Erase"): Mode.ERASE}
        self.act_menu = ctk.CTkOptionMenu(self, values=list(self.act_by_label.keys()), width=130, font=font(12),
                                          fg_color=CARD, button_color=CARD, text_color=TEXT,
                                          dropdown_fg_color=CARD, dropdown_text_color=TEXT,
                                          command=lambda _v: self._changed())
        self.act_menu.set(tr("Обновить", "Update"))
        self.act_menu.grid(row=0, column=4, rowspan=4, padx=6)

        self.badge = Badge(self, tr("готов", "ready") if firmwares else tr("нет прошивки", "no firmware"),
                           "info" if firmwares else "warn")
        self.badge.grid(row=0, column=5, rowspan=4, padx=(6, 14))

        if not firmwares:
            self.cb.configure(state="disabled")
            self.fw_menu.configure(state="disabled")
            self.act_menu.configure(state="disabled")

        add_row_hover(self, base=CARD, hover=HOVER)

    @staticmethod
    def _label(fw: IpswInfo) -> str:
        return f"iOS {fw.version} ({fw.build})"

    def _changed(self) -> None:
        try:
            self._on_change()
        except Exception:  # noqa: BLE001
            pass

    def selected_fw(self) -> Optional[IpswInfo]:
        return self.fw_by_label.get(self.fw_menu.get()) if self.firmwares else None

    def selected_mode(self) -> Mode:
        return self.act_by_label.get(self.act_menu.get(), Mode.UPDATE)

    def active(self) -> bool:
        return bool(self.include.get()) and self.selected_fw() is not None

    def set_enabled(self, enabled: bool) -> None:
        if not self.firmwares:
            return
        state = "normal" if enabled else "disabled"
        self.cb.configure(state=state)
        self.fw_menu.configure(state=state)
        self.act_menu.configure(state=state)

    def on(self, kind: str, data) -> None:
        if kind == "progress":
            ease_bar(self.bar, data.overall)
            self.status.configure(text=f"{data.step_name} — {data.overall * 100:.0f}%", text_color=TEXT)
        elif kind == "log":
            pass
        elif kind == "done":
            ease_bar(self.bar, 1.0)
            self.status.configure(text=tr("Готово", "Done"), text_color=BADGE["ok"][1])
            self.badge.set(tr("✓ готово", "✓ done"), "ok")
        elif kind == "error":
            self.status.configure(text=str(data), text_color=BADGE["bad"][1])
            self.badge.set(tr("ошибка", "error"), "bad")
        elif kind == "skip":
            self.status.configure(text=str(data), text_color=MUTED)
            self.badge.set(tr("пропущен", "skipped"), "warn")


class MultiPage(ctk.CTkFrame):
    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color=BG)
        self.app = app
        self.bg = app.bg
        self.devices: list[DeviceState] = []
        self.rows: dict[int, MultiRow] = {}
        self.busy = False
        self.dl_mode = False          # идёт докачка прошивок (а не прошивка)
        self.cancel_requested = False
        self._auto_id = None          # таймер авто-обнаружения новых телефонов
        self._scanning = False        # идёт фоновый опрос списка устройств
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(0, weight=1)
        titlebox = ctk.CTkFrame(bar, fg_color="transparent")
        titlebox.grid(row=0, column=0, sticky="w")
        mjbox = ctk.CTkFrame(titlebox, width=34, height=34, corner_radius=9, fg_color=ACCENT_SOFT)
        mjbox.grid(row=0, column=0, padx=(0, 8))
        mjbox.grid_propagate(False)
        # медуза-маскот: плавает, пока идёт прошивка/докачка нескольких телефонов
        self.multi_jelly = JellyfishVisual(mjbox, size=30, color=ACCENT, bg=ACCENT_SOFT)
        self.multi_jelly.place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(titlebox, text=tr("Несколько телефонов сразу", "Several phones at once"), font=font(15, True),
                     text_color=TEXT).grid(row=0, column=1, sticky="w")
        self.toggle_btn = link_button(bar, tr("Снять все", "Unselect all"), self.toggle_all)
        self.toggle_btn.grid(row=0, column=1, padx=(8, 4))
        self.parallel_label = ctk.CTkLabel(bar, text=tr("Одновременно:", "At once:"), font=font(11),
                                           text_color=MUTED)
        self.parallel_label.grid(row=0, column=2, padx=(8, 4))
        self.parallel = ctk.CTkOptionMenu(bar, values=["1", "2", "3", "4"], width=60, font=font(12),
                                          fg_color=CARD, button_color=CARD, text_color=TEXT,
                                          dropdown_fg_color=CARD, dropdown_text_color=TEXT)
        self.parallel.set("2")
        self.parallel.grid(row=0, column=3)
        self.find_btn = secondary_button(bar, tr("Найти телефоны", "Find phones"), self.refresh, width=140)
        self.find_btn.grid(row=0, column=4, padx=(8, 0))

        self.info = ctk.CTkLabel(self, text="", font=font(12), text_color=MUTED, anchor="w", justify="left",
                                 wraplength=900)
        self.info.grid(row=1, column=0, sticky="ew", pady=(0, 6))

        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.grid(row=2, column=0, sticky="nsew")
        self.list.grid_columnconfigure(0, weight=1)

        # пустое состояние — когда телефонов нет
        self.empty = Card(self)
        self.empty.grid(row=2, column=0, sticky="nsew")
        self.empty.grid_columnconfigure(0, weight=1)
        self.empty.grid_rowconfigure((0, 5), weight=1)
        ebox = ctk.CTkFrame(self.empty, width=84, height=84, corner_radius=42, fg_color=ACCENT_SOFT)
        ebox.grid(row=1, column=0, pady=(0, 4))
        ebox.grid_propagate(False)
        Icon(ebox, "phone", 40, "accent", bg=ACCENT_SOFT).place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(self.empty, text=tr("Телефоны не найдены", "No phones found"),
                     font=font(16, True), text_color=TEXT).grid(row=2, column=0)
        ctk.CTkLabel(self.empty, text=tr("Подключите несколько iPhone — лучше через USB-хаб с питанием, "
                                         "разблокированные, с ответом «Доверять».",
                                         "Connect several iPhones — ideally via a powered USB hub, "
                                         "unlocked, with \u00abTrust\u00bb tapped."),
                     font=font(12), text_color=MUTED, justify="center", wraplength=420).grid(
            row=3, column=0, pady=(4, 14))
        primary_button(self.empty, tr("Найти телефоны", "Find phones"), self.refresh, width=180).grid(row=4, column=0)
        self.empty.grid_remove()

        self.act_bar = act = ctk.CTkFrame(self, fg_color="transparent")
        act.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        act.grid_columnconfigure(1, weight=1)
        self.fetch_btn = secondary_button(act, tr("Докачать прошивки", "Get firmware"),
                                          self.fetch_firmware, width=210)
        self.fetch_btn.grid(row=0, column=0, padx=(0, 8))
        self.flash_btn = primary_button(act, tr("Прошить выбранные", "Flash selected"), self.flash)
        self.flash_btn.grid(row=0, column=1, sticky="ew")
        self.cancel_btn = link_button(self, tr("Отмена", "Cancel"), self.request_cancel)
        self.cancel_btn.grid(row=4, column=0, sticky="e", pady=(4, 0))
        self.cancel_btn.grid_remove()
        # по умолчанию телефонов нет — показываем пустое состояние без лишних контролов
        self.list.grid_remove()
        self.empty.grid()
        self._show_phone_controls(False)

    def on_show(self) -> None:
        if not self.devices and not self.busy:
            self.refresh()
        else:
            self.show_devices(self.devices)  # пересобрать списки прошивок (могли добавить новые)
        self.update_info()
        self._schedule_auto()

    def refresh(self) -> None:
        self.info.configure(text=tr("Поиск подключённых телефонов…", "Searching for connected phones…"))
        self.bg.run(list_devices, self.show_devices)

    # ---------- авто-обнаружение «горячо» подключённых телефонов ----------
    def _schedule_auto(self) -> None:
        if self._auto_id is not None:
            return
        self._auto_id = self.after(2500, self._auto_poll)

    def _auto_poll(self) -> None:
        self._auto_id = None
        try:
            alive = self.winfo_exists()
        except tk.TclError:
            return
        if not alive:
            return
        # опрашиваем только когда открыта именно вкладка «Прошивка» в режиме партии
        on_multi = (getattr(self.app, "current_page", None) == "fw"
                    and getattr(self.app.flash_page, "current", None) == FlashPage.MULTI)
        if on_multi and not self.busy and not self.dl_mode and not self._scanning:
            self._scanning = True

            def done(devs):
                self._scanning = False
                try:
                    self._merge_devices(devs)
                except tk.TclError:
                    pass

            def fail(_e):
                self._scanning = False

            self.bg.run(list_devices, done, fail)
        if alive:
            self._schedule_auto()

    def _merge_devices(self, devs: list[DeviceState]) -> None:
        """Обновляет список при изменении набора телефонов, сохраняя выбор пользователя."""
        if self.busy or self.dl_mode:
            return
        new_ecids = {d.ecid for d in devs if d.ecid}
        cur_ecids = {d.ecid for d in self.devices if d.ecid}
        if new_ecids == cur_ecids and len(devs) == len(self.devices):
            return  # ничего не изменилось — не трогаем строки
        # снимок выбора по ECID, чтобы не сбросить то, что пользователь уже настроил
        snap = {}
        for ecid, row in self.rows.items():
            try:
                snap[ecid] = (bool(row.include.get()), row.fw_menu.get(), row.act_menu.get())
            except tk.TclError:
                pass
        self.show_devices(devs)
        for ecid, row in self.rows.items():
            if ecid in snap:
                inc, fwl, actl = snap[ecid]
                try:
                    if fwl in row.fw_by_label:
                        row.fw_menu.set(fwl)
                    if actl in row.act_by_label:
                        row.act_menu.set(actl)
                    if row.firmwares:
                        row.include.set(inc)
                except tk.TclError:
                    pass
        self.update_info()

    def show_devices(self, devs: list[DeviceState]) -> None:
        self.devices = devs
        pool = self.app.fw_page.firmware_pool()
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = {}
        if not devs and not self.busy:
            self.list.grid_remove()
            self.empty.grid()
            self._show_phone_controls(False)
        else:
            self.empty.grid_remove()
            self.list.grid()
            self._show_phone_controls(True)
        for i, d in enumerate(devs):
            fits = for_device(pool, d.product_type) if d.product_type else list(pool)
            row = MultiRow(self.list, d, fits, on_change=self.update_info)
            row.grid(row=i, column=0, sticky="ew", pady=3)
            if d.ecid:
                self.rows[d.ecid] = row
        self.update_info()

    def _show_phone_controls(self, on: bool) -> None:
        """Пока телефонов нет — прячем контролы, которым нужны телефоны
        (выбор, «одновременно», «Найти телефоны» сверху и нижнюю панель).
        Ищет телефоны одна кнопка в центре пустого состояния — без дубля."""
        for w in (getattr(self, "toggle_btn", None), getattr(self, "parallel_label", None),
                  getattr(self, "parallel", None), getattr(self, "find_btn", None),
                  getattr(self, "act_bar", None)):
            if w is None:
                continue
            try:
                w.grid() if on else w.grid_remove()
            except tk.TclError:
                pass

    def _selected_count(self) -> int:
        return sum(1 for r in self.rows.values() if r.active())

    def toggle_all(self) -> None:
        rows = [r for r in self.rows.values() if r.firmwares]
        turn_on = any(not r.include.get() for r in rows)
        for r in rows:
            r.include.set(turn_on)
        self.update_info()

    def update_info(self) -> None:
        n = len(self.devices)
        k = self._selected_count()
        pool = self.app.fw_page.firmware_pool()
        self.flash_btn.configure(text=tr(f"Прошить выбранные ({k})", f"Flash selected ({k})"),
                                 state="normal" if (k and not self.busy) else "disabled")
        self.toggle_btn.configure(text=tr("Снять все", "Unselect all") if k else tr("Выбрать все", "Select all"))
        miss = len(self._missing_devices())
        self.fetch_btn.configure(
            text=tr(f"Докачать прошивки ({miss})", f"Get firmware ({miss})") if miss
            else tr("Докачать прошивки", "Get firmware"),
            state="normal" if (miss and not self.busy) else "disabled")
        if n == 0:
            # пустое состояние показывает карточка self.empty — текст тут не нужен
            self.info.configure(text="")
        elif not pool:
            self.info.configure(text=tr(f"Найдено телефонов: {n}. Нет доступных прошивок — добавьте .ipsw или "
                                        "скачайте iOS на вкладке «Прошивка», затем вернитесь сюда.",
                                        f"Phones found: {n}. No firmware available — add an .ipsw or download iOS "
                                        "on the \u00abFirmware\u00bb tab, then come back here."))
        else:
            self.info.configure(text=tr(f"Найдено телефонов: {n}, отмечено: {k}. Для каждого телефона выберите свою "
                                        "прошивку и действие (Обновить — с сохранением данных, Сброс — с удалением). "
                                        "Снимите отметку, чтобы пропустить телефон.",
                                        f"Phones found: {n}, selected: {k}. For each phone choose its own firmware and "
                                        "action (Update keeps data, Erase wipes it). Uncheck a phone to skip it."))

    def _missing_devices(self) -> list[DeviceState]:
        """Подключённые телефоны, для которых в папке нет подходящей прошивки."""
        out = []
        for d in self.devices:
            if not d.product_type:
                continue
            row = self.rows.get(d.ecid) if d.ecid else None
            if not (row and row.firmwares):
                out.append(d)
        return out

    def fetch_firmware(self) -> None:
        """Докачать последнюю подписанную iOS для подключённых телефонов без прошивки."""
        if self.busy:
            return
        if not self.devices:
            messagebox.showinfo(tr("Несколько", "Several"),
                                tr("Сначала нажмите «Найти телефоны».", "Press \u00abFind phones\u00bb first."))
            return
        missing = self._missing_devices()
        if not missing:
            messagebox.showinfo(tr("Прошивки", "Firmware"),
                                tr("Для всех подключённых телефонов прошивки уже есть.",
                                   "All connected phones already have firmware."))
            return
        folder = self.app.cfg.get("library", "")
        if not folder:
            folder = filedialog.askdirectory(title=tr("Папка с прошивками .ipsw", "Folder with .ipsw firmware"))
            if not folder:
                return
            self.app.cfg["library"] = folder
            save_config(self.app.cfg)
        warns = library_warnings(folder, need_write=True)
        if warns:
            messagebox.showerror(tr("Папка", "Folder"), "\n".join(warns))
            return
        # один телефон на каждую модель — не качаем один и тот же файл дважды
        seen, targets = set(), []
        for d in missing:
            if d.product_type in seen:
                continue
            seen.add(d.product_type)
            targets.append(d)
        names = ", ".join(model_name(d.product_type) for d in targets)
        if not messagebox.askyesno(
                tr("Докачать прошивки", "Get firmware"),
                tr(f"Скачать последнюю подписанную iOS для: {names}?\nПапка:\n{folder}",
                   f"Download the latest signed iOS for: {names}?\nFolder:\n{folder}")):
            return

        self.set_busy(True)
        self.dl_mode = True
        for d in missing:
            row = self.rows.get(d.ecid) if d.ecid else None
            if row:
                row.bar.set(0)
                row.status.configure(text=tr("В очереди на загрузку…", "Queued for download…"), text_color=MUTED)
                row.badge.set(tr("в очереди", "queued"), "info")
        from iflasher.download import download, verify
        dest_dir = Path(folder)
        total = len(targets)

        def ui(fn, *a):
            self.bg.ui(fn, *a)

        def row_of(d):
            return self.rows.get(d.ecid) if d.ecid else None

        def prog_cb(d):
            row = row_of(d)
            if not row:
                return lambda done, tot: None

            def cb(done, tot):
                if tot:
                    ui(row.bar.set, done / tot)
                    ui(row.status.configure, {"text": tr(f"Скачивание… {done * 100 // tot}%",
                                                         f"Downloading… {done * 100 // tot}%"),
                                              "text_color": TEXT})
            return cb

        def work():
            ok, failed = [], []
            for idx, d in enumerate(targets, 1):
                if self.cancel_requested:
                    break
                row = row_of(d)
                ui(self.info.configure, {"text": tr(
                    f"Загрузка {idx} из {total}: {model_name(d.product_type)}",
                    f"Downloading {idx} of {total}: {model_name(d.product_type)}")})
                try:
                    fw = latest_signed(fetch_firmwares(d.product_type))
                    if fw is None:
                        failed.append((d, tr("нет подписанной iOS", "no signed iOS")))
                        if row:
                            ui(row.badge.set, tr("нет подписи", "unsigned"), "warn")
                            ui(row.status.configure, {"text": tr("Нет подписанной iOS", "No signed iOS"),
                                                      "text_color": MUTED})
                        continue
                    dest = dest_dir / fw.file_name
                    if dest.exists():
                        ok.append((d, fw))
                        if row:
                            ui(row.bar.set, 1.0)
                            ui(row.badge.set, tr("✓ есть", "✓ ready"), "ok")
                            ui(row.status.configure, {"text": tr("Уже в папке", "Already in folder"),
                                                      "text_color": BADGE["ok"][1]})
                        continue
                    path = download(fw.url, dest, fw.size, prog_cb(d), lambda: self.cancel_requested)
                    if row:
                        ui(row.status.configure, {"text": tr("Проверка файла…", "Verifying file…"),
                                                  "text_color": MUTED})
                    res = verify(path, fw.sha1, fw.sha256, prog_cb(d), lambda: self.cancel_requested)
                    if res is False:
                        path.unlink(missing_ok=True)
                        failed.append((d, tr("ошибка контрольной суммы", "checksum error")))
                        if row:
                            ui(row.badge.set, tr("ошибка", "error"), "bad")
                            ui(row.status.configure, {"text": tr("Ошибка проверки", "Checksum error"),
                                                      "text_color": BADGE["bad"][1]})
                        continue
                    ok.append((d, fw))
                    if row:
                        ui(row.bar.set, 1.0)
                        ui(row.badge.set, tr("✓ скачано", "✓ done"), "ok")
                        ui(row.status.configure, {"text": tr(f"Скачано iOS {fw.version}", f"Downloaded iOS {fw.version}"),
                                                  "text_color": BADGE["ok"][1]})
                except Cancelled:
                    break
                except Exception as e:  # noqa: BLE001
                    failed.append((d, str(e)))
                    if row:
                        ui(row.badge.set, tr("ошибка", "error"), "bad")
                        ui(row.status.configure, {"text": str(e)[:60], "text_color": BADGE["bad"][1]})
            return ok, failed

        def done(res):
            ok, failed = res
            self.app.fw_page.scan()
            self.set_busy(False, outcome="bad" if failed else ("ok" if ok else ""))
            self.show_devices(self.devices)   # пересобрать строки — у телефонов появилась прошивка
            msg = tr(f"Скачано прошивок: {len(ok)}.", f"Firmware downloaded: {len(ok)}.")
            if failed:
                msg += "\n" + tr("Не удалось:", "Failed:") + "\n" + "\n".join(
                    f"• {model_name(d.product_type)} — {err}" for d, err in failed)
            if self.cancel_requested:
                msg = tr(f"Остановлено. Скачано: {len(ok)}. Недокачанные части сохранены.",
                         f"Stopped. Downloaded: {len(ok)}. Partial files are kept.")
            messagebox.showinfo(tr("Докачать прошивки", "Get firmware"), msg)

        def fail(e):
            self.set_busy(False, outcome="bad")
            messagebox.showerror(tr("Докачать прошивки", "Get firmware"), str(e))

        self.bg.run(work, done, fail)

    def request_cancel(self) -> None:
        if self.dl_mode:            # докачка прошивок — безопасно прервать
            self.cancel_requested = True
            return
        if messagebox.askyesno(tr("Отмена", "Cancel"),
                               tr("Прервать? Телефоны, где запись уже началась, останутся в Recovery.",
                                  "Abort? Phones where writing has already started will stay in Recovery.")):
            self.cancel_requested = True

    def _rest_jelly(self) -> None:
        if self.busy:
            return
        self.multi_jelly.stop()
        self.multi_jelly.reset_mood()

    def set_busy(self, busy: bool, outcome: str = "") -> None:
        self.busy = busy
        self.cancel_requested = False
        self.flash_btn.configure(state="disabled" if busy else "normal")
        self.fetch_btn.configure(state="disabled" if busy else "normal")
        self.find_btn.configure(state="disabled" if busy else "normal")
        for r in self.rows.values():
            r.set_enabled(not busy)
        if busy:
            self.multi_jelly.start()
            self.cancel_btn.grid()
        else:
            self.dl_mode = False
            self.cancel_btn.grid_remove()
            self.update_info()
            if outcome == "ok":
                self.multi_jelly.celebrate()
                self.after(4500, self._rest_jelly)
            elif outcome == "bad":
                self.multi_jelly.droop()
                self.after(5000, self._rest_jelly)
            else:
                self.multi_jelly.stop()

    def flash(self) -> None:
        if self.busy:
            return
        if not self.devices:
            messagebox.showinfo(tr("Несколько", "Several"), tr("Телефоны не найдены. Нажмите «Найти телефоны».",
                                                               "No phones found. Press \u00abFind phones\u00bb."))
            return
        plans = []  # (row, dev, fw, mode)
        for row in self.rows.values():
            if row.active():
                plans.append((row, row.dev, row.selected_fw(), row.selected_mode()))
        if not plans:
            messagebox.showinfo(tr("Несколько", "Several"),
                                tr("Отметьте хотя бы один телефон и выберите ему прошивку.",
                                   "Select at least one phone and choose its firmware."))
            return
        erase = [p for p in plans if p[3] is Mode.ERASE]
        lines = [tr(f"Будет прошито телефонов: {len(plans)}.",
                    f"Phones to flash: {len(plans)}.")]
        for _row, dev, fw, mode in plans:
            verb = tr("обновление", "update") if mode is Mode.UPDATE else tr("СБРОС", "ERASE")
            lines.append(f"  · {model_name(dev.product_type)} — iOS {fw.version} ({verb})")
        if erase:
            lines.append(tr(f"\nНа {len(erase)} телефон(ах) ВСЕ ДАННЫЕ будут удалены.",
                            f"\nALL DATA will be erased on {len(erase)} phone(s)."))
        lines.append(tr("\nНе отключайте телефоны и компьютер до конца. Начать?",
                        "\nDo not disconnect the phones or the computer until it finishes. Start?"))
        if not messagebox.askyesno(tr("Прошивка нескольких", "Flash several"), "\n".join(lines), icon="warning"):
            return
        if erase and not messagebox.askyesno(
                tr("Подтверждение", "Confirmation"),
                tr(f"Точно стереть ВСЕ данные на {len(erase)} телефон(ах)?",
                   f"Really erase ALL data on {len(erase)} phone(s)?"), icon="warning"):
            return

        self.set_busy(True)
        for row in self.rows.values():
            if row.active():
                row.bar.set(0)
                row.status.configure(text=tr("Ожидание…", "Waiting…"), text_color=MUTED)
                row.badge.set(tr("в очереди", "queued"), "info")
            else:
                row.status.configure(text=tr("Пропущен", "Skipped"), text_color=MUTED)
        flash_plans = [(dev, fw, mode) for _row, dev, fw, mode in plans]
        total = len(flash_plans)
        self._batch_total = total
        # для журнала: ecid → (устройство, прошивка, режим); запись по факту завершения
        self._batch_plans = {dev.ecid: (dev, fw, mode) for _row, dev, fw, mode in plans if dev.ecid}
        parallel = int(self.parallel.get())
        self._update_batch_summary()

        def on_event(ecid, kind, data):
            self.bg.ui(self._event, ecid, kind, data)

        def work():
            run_flash_plans(flash_plans, on_event, max_parallel=parallel,
                            should_cancel=lambda: self.cancel_requested)

        def done(_):
            ok = sum(1 for r in self.rows.values() if "✓" in r.badge.cget("text"))
            self.set_busy(False, outcome="ok" if ok >= total else "bad")
            self.app.notify_done(tr("Пакетная прошивка завершена", "Batch flashing complete"),
                                 tr(f"Успешно: {ok} из {total}.", f"Succeeded: {ok} of {total}."))
            messagebox.showinfo(tr("Готово", "Done"),
                                tr(f"Прошивка завершена. Успешно: {ok} из {total}.",
                                   f"Flashing complete. Succeeded: {ok} of {total}."))

        self.bg.run(work, done, lambda e: (self.set_busy(False, outcome="bad"),
                                           messagebox.showerror(tr("Ошибка", "Error"), str(e))))

    def _event(self, ecid, kind, data) -> None:
        row = self.rows.get(ecid)
        if row:
            row.on(kind, data)
        # медуза оживляется от активности телефонов
        if kind == "progress":
            self.multi_jelly.bump(0.05)
        elif kind in ("step", "done"):
            self.multi_jelly.bump(0.5)
        if kind in ("done", "error", "skip"):
            pl = getattr(self, "_batch_plans", {}).pop(ecid, None)
            if pl:
                dev, fw, mode = pl
                history.record(device=dev.name or model_name(dev.product_type),
                               identifier=dev.product_type or "", version=fw.version or "",
                               build=fw.build or "", mode="erase" if mode is Mode.ERASE else "update",
                               result="ok" if kind == "done" else kind,
                               detail=str(data)[:200] if kind == "error" else "")
        if kind in ("progress", "done", "error", "skip"):
            self._update_batch_summary()

    def _update_batch_summary(self) -> None:
        """Живая сводка во время пакетной прошивки: сколько готово/осталось/с ошибкой."""
        if not self.busy or self.dl_mode:
            return
        total = getattr(self, "_batch_total", 0)
        if not total:
            return
        done = fail = 0
        for r in self.rows.values():
            t = r.badge.cget("text")
            if "✓" in t:
                done += 1
            elif t in (tr("ошибка", "error"),):
                fail += 1
        running = max(0, total - done - fail)
        extra_ru = f", ошибки: {fail}" if fail else ""
        extra_en = f", failed: {fail}" if fail else ""
        self.info.configure(text=tr(
            f"Прошивка идёт… Готово: {done}, осталось: {running}{extra_ru} (всего {total}). "
            "Не отключайте телефоны и компьютер.",
            f"Flashing… Done: {done}, left: {running}{extra_en} (of {total}). "
            "Keep the phones and computer connected."))


# ---------- вкладка «Прошивка»: один телефон или партия в одном месте ----------

class FlashPage(ctk.CTkFrame):
    """Единая вкладка «Прошивка». Переключатель «Один телефон / Несколько телефонов»
    держит оба режима в одном месте, чтобы не было двух отдельных вкладок."""

    SINGLE = "single"
    MULTI = "multi"

    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color=BG)
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._one = tr("Один телефон", "One phone")
        self._many = tr("Несколько телефонов", "Several phones")
        self.mode = ctk.CTkSegmentedButton(bar, values=[self._one, self._many], command=self._switch,
                                           font=font(12), fg_color=BORDER, unselected_color=BORDER,
                                           text_color=TEXT, selected_color=CARD, selected_hover_color=CARD,
                                           height=30)
        self.mode.set(self._one)
        self.mode.pack(side="left")

        holder = ctk.CTkFrame(self, fg_color="transparent")
        holder.grid(row=1, column=0, sticky="nsew")
        holder.grid_columnconfigure(0, weight=1)
        holder.grid_rowconfigure(0, weight=1)
        # оба режима переиспользуют прежние страницы; ссылки app.fw_page/app.multi_page сохраняются
        app.fw_page = FirmwarePage(holder, app)
        app.multi_page = MultiPage(holder, app)
        app.fw_page.grid(row=0, column=0, sticky="nsew")
        app.multi_page.grid(row=0, column=0, sticky="nsew")

        self.current = self.SINGLE
        self.show_mode(self.SINGLE)

    def _switch(self, value: str) -> None:
        which = self.MULTI if value == self._many else self.SINGLE
        self.show_mode(which)
        # направленный слайд: «Несколько» въезжает справа, «Один» — слева
        page = self.app.multi_page if which == self.MULTI else self.app.fw_page
        self.app._animate_page_in(page, 1 if which == self.MULTI else -1)

    def show_mode(self, which: str) -> None:
        self.current = which
        if which == self.MULTI:
            self.mode.set(self._many)
            self.app.multi_page.tkraise()
            self.app.multi_page.on_show()
        else:
            self.mode.set(self._one)
            self.app.fw_page.tkraise()

    def on_show(self) -> None:
        self.show_mode(self.current)


class SettingsPage(ctk.CTkFrame):
    """Вкладка «Настройки»: параметры программы + блок «О программе»."""

    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color=BG)
        self.app = app
        self.cfg = app.cfg
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.grid(row=0, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(body, text=tr("Настройки", "Settings"), font=font(22, True),
                     text_color=TEXT, anchor="w").grid(row=0, column=0, sticky="w", pady=(2, 3))
        ctk.CTkLabel(body, text=tr("Параметры программы и сведения о приложении.",
                                   "Program options and information about the app."),
                     font=font(12), text_color=MUTED, anchor="w").grid(row=1, column=0, sticky="w", pady=(0, 8))

        self._build_status_card(body).grid(row=2, column=0, sticky="ew", pady=(10, 2))

        row = 3  # сквозной счётчик строк в body

        # ============ Оформление ============
        section_head(body, tr("Оформление", "Appearance")).grid(row=row, column=0, sticky="w", pady=(16, 8))
        row += 1
        look = Card(body)
        look.grid(row=row, column=0, sticky="ew")
        look.grid_columnconfigure(0, weight=1)
        row += 1

        # язык
        _fr, left, right = self._row(look, tr("Язык", "Language"),
                                     tr("Язык интерфейса программы.", "Interface language."),
                                     first=True, icon="globe")
        self.lang_seg = ctk.CTkSegmentedButton(right, values=["RU", "EN"], command=self.app.set_language,
                                               font=font(12), fg_color=BORDER, unselected_color=BORDER,
                                               text_color=TEXT, selected_color=CARD, selected_hover_color=CARD,
                                               width=120, height=32)
        self.lang_seg.set("EN" if get_lang() == "en" else "RU")
        self.lang_seg.pack()

        # тема
        _fr, left, right = self._row(look, tr("Тема оформления", "Theme"),
                                     tr("Светлая, тёмная или как в системе.",
                                        "Light, dark or follow the system."), icon="theme")
        self.theme_seg = ctk.CTkSegmentedButton(
            right, values=[tr("Авто", "Auto"), tr("Светлая", "Light"), tr("Тёмная", "Dark")],
            command=self.app.set_theme, font=font(12), fg_color=BORDER, unselected_color=BORDER,
            text_color=TEXT, selected_color=CARD, selected_hover_color=CARD, height=32)
        self.theme_seg.set(self.app._theme_labels.get(self.cfg.get("theme"), self.app._theme_labels["system"]))
        self.theme_seg.pack()

        # размер интерфейса (масштаб виджетов)
        _fr, left, right = self._row(look, tr("Размер интерфейса", "Interface size"),
                                     tr("Крупнее — удобнее читать; компактнее — больше помещается на экране.",
                                        "Larger is easier to read; compact fits more on screen."), icon="layers")
        self.scale_seg = ctk.CTkSegmentedButton(
            right, values=[tr(ru, en) for ru, en, _ in UI_SCALES], command=self.set_ui_scale,
            font=font(12), fg_color=BORDER, unselected_color=BORDER,
            text_color=TEXT, selected_color=CARD, selected_hover_color=CARD, height=32)
        self.scale_seg.set(self._scale_label())
        self.scale_seg.pack()

        # уменьшить движение (отключить анимации для слабых ПК)
        _fr, left, right = self._row(look, tr("Уменьшить движение", "Reduce motion"),
                                     tr("Отключить плавные переходы и анимации — для слабых ПК.",
                                        "Turn off smooth transitions and animations — for slow PCs."),
                                     icon="arrow")
        self.motion_var = ctk.BooleanVar(value=bool(self.cfg.get("reduce_motion", False)))
        self._switch(right, self.motion_var, self.toggle_reduce_motion)

        # маскот на экране прошивки: медуза (по умолчанию) или сцена «Кусто»
        _fr, left, right = self._row(
            look, tr("Маскот на прошивке", "Flashing mascot"),
            tr("Медуза — по умолчанию. «Кусто» включает сцену погружения во время прошивки.",
               "Jellyfish by default. “Cousteau” turns on the dive scene while flashing."),
            icon="info")
        self.mascot_seg = ctk.CTkSegmentedButton(
            right, values=[tr("Медуза", "Jellyfish"), tr("Кусто", "Cousteau")],
            command=self.set_mascot, font=font(12), fg_color=BORDER, unselected_color=BORDER,
            text_color=TEXT, selected_color=CARD, selected_hover_color=CARD, height=32)
        self.mascot_seg.set(tr("Кусто", "Cousteau") if self.cfg.get("mascot") == "cousteau"
                            else tr("Медуза", "Jellyfish"))
        self.mascot_seg.pack()

        # ============ Прошивки ============
        section_head(body, tr("Прошивки", "Firmware")).grid(row=row, column=0, sticky="w", pady=(20, 8))
        row += 1
        fwc = Card(body)
        fwc.grid(row=row, column=0, sticky="ew")
        fwc.grid_columnconfigure(0, weight=1)
        row += 1

        # папка для прошивок
        _fr, left, right = self._row(fwc, tr("Папка для прошивок", "Firmware folder"),
                                     tr("Куда скачивать и где искать файлы .ipsw.",
                                        "Where .ipsw files are downloaded and looked up."),
                                     first=True, icon="disk")
        secondary_button(right, tr("Выбрать", "Choose"), self.choose_folder, width=120).pack()
        self.folder_chip = ctk.CTkFrame(left, fg_color=ACCENT_SOFT, corner_radius=8)
        self.folder_chip.pack(anchor="w", fill="x", pady=(10, 0))
        self.folder_val = ctk.CTkLabel(self.folder_chip, text="", font=font(11), text_color=MUTED,
                                       anchor="w", justify="left", wraplength=360)
        self.folder_val.pack(anchor="w", fill="x", padx=10, pady=6)
        self.folder_open = link_button(left, tr("Открыть папку", "Open folder"), self._open_folder)
        self.folder_open.pack(anchor="w", pady=(6, 0))

        # источник прошивок (откуда берутся файлы)
        _fr, left, right = self._row(fwc, tr("Источник прошивок", "Firmware source"),
                                     tr("Список версий — из каталога ipsw.me; сами файлы .ipsw "
                                        "скачиваются напрямую с серверов Apple и подписаны Apple. "
                                        "Можно и просто положить свои .ipsw в папку выше — "
                                        "программа их найдёт.",
                                        "The version list comes from the ipsw.me catalog; the .ipsw "
                                        "files themselves are downloaded straight from Apple's servers "
                                        "and signed by Apple. You can also drop your own .ipsw files "
                                        "into the folder above — the app will find them."),
                                     icon="download")
        Badge(right, tr("Apple + ipsw.me", "Apple + ipsw.me"), "info").pack()

        # ============ Обновления и уведомления ============
        section_head(body, tr("Обновления и уведомления", "Updates & notifications")).grid(
            row=row, column=0, sticky="w", pady=(20, 8))
        row += 1
        upc = Card(body)
        upc.grid(row=row, column=0, sticky="ew")
        upc.grid_columnconfigure(0, weight=1)
        row += 1

        # автообновление
        _fr, left, right = self._row(upc, tr("Проверять обновления", "Check for updates"),
                                     tr("Искать новую версию программы при запуске.",
                                        "Look for a new version when the program starts."),
                                     first=True, icon="refresh")
        self.auto_var = ctk.BooleanVar(value=bool(self.cfg.get("auto_update", True)))
        self._switch(right, self.auto_var, self.toggle_auto_update)

        # уведомлять о завершении длительных операций
        _fr, left, right = self._row(upc, tr("Уведомлять о завершении", "Notify when done"),
                                     tr("Звук и системное уведомление, когда прошивка или загрузка завершилась.",
                                        "Sound and a system notification when flashing or a download finishes."),
                                     icon="check")
        self.notify_var = ctk.BooleanVar(value=bool(self.cfg.get("notify_done", True)))
        self._switch(right, self.notify_var, self.toggle_notify_done)

        # ============ Дополнительно ============
        section_head(body, tr("Дополнительно", "Advanced")).grid(row=row, column=0, sticky="w", pady=(20, 8))
        row += 1
        adv = Card(body)
        adv.grid(row=row, column=0, sticky="ew")
        adv.grid_columnconfigure(0, weight=1)
        row += 1

        # горячие клавиши (справка)
        _fr, left, right = self._row(adv, tr("Горячие клавиши", "Keyboard shortcuts"),
                                     tr("1–4 — вкладки · F5 — обновить устройство · Esc — назад.",
                                        "1–4 — tabs · F5 — refresh device · Esc — back."),
                                     first=True, icon="chip")
        Badge(right, tr("Всегда включены", "Always on"), "info").pack()

        # файл настроек
        _fr, left, right = self._row(adv, tr("Файл настроек", "Settings file"),
                                     tr("Все параметры хранятся в одном файле JSON.",
                                        "All options are stored in a single JSON file."), icon="gear")
        secondary_button(right, tr("Открыть", "Open"), self._open_config, width=120).pack()
        chip = ctk.CTkFrame(left, fg_color=ACCENT_SOFT, corner_radius=8)
        chip.pack(anchor="w", fill="x", pady=(10, 0))
        ctk.CTkLabel(chip, text=str(CONFIG), font=mono(11), text_color=MUTED,
                     anchor="w", justify="left", wraplength=360).pack(anchor="w", fill="x", padx=10, pady=6)

        # сброс настроек
        _fr, left, right = self._row(adv, tr("Сбросить настройки", "Reset settings"),
                                     tr("Вернуть все параметры к значениям по умолчанию. Скачанные прошивки не трогаем.",
                                        "Restore all options to defaults. Downloaded firmware is left untouched."),
                                     icon="refresh")
        secondary_button(right, tr("Сбросить", "Reset"), self.reset_settings, danger=True, width=120).pack()

        # ============ О программе ============
        section_head(body, tr("О программе", "About")).grid(row=row, column=0, sticky="w", pady=(20, 8))
        row += 1
        about = Card(body)
        about.grid(row=row, column=0, sticky="ew")
        row += 1
        about.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(about, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 6))
        head.grid_columnconfigure(1, weight=1)
        try:
            self._logo_img = tk.PhotoImage(file=asset_path("icon_256.png")).subsample(5, 5)  # 256 → ~51
            tk.Label(head, image=self._logo_img, bd=0, highlightthickness=0,
                     bg=CARD[0] if ctk.get_appearance_mode().lower() == "light" else CARD[1]).grid(
                row=0, column=0, rowspan=2, padx=(0, 14))
        except Exception:
            pass
        ctk.CTkLabel(head, text="iFlasher", font=font(20, True), text_color=TEXT, anchor="w").grid(
            row=0, column=1, sticky="sw")
        ctk.CTkLabel(head, text=tr(f"Версия {__version__}", f"Version {__version__}"),
                     font=font(12), text_color=MUTED, anchor="w").grid(row=1, column=1, sticky="nw")

        ctk.CTkLabel(about, text=about_intro(), font=font(13), text_color=TEXT, anchor="w",
                     justify="left", wraplength=560).grid(row=1, column=0, sticky="ew", padx=18, pady=(6, 8))
        ctk.CTkLabel(about, text=about_legal(), font=font(11), text_color=MUTED, anchor="w",
                     justify="left", wraplength=560).grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 14))
        ctk.CTkFrame(about, height=2, corner_radius=0, fg_color=DIVIDER).grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 14))
        section_head(about, tr("Другие проекты", "Other projects")).grid(
            row=4, column=0, sticky="w", padx=18, pady=(0, 8))
        cards = ctk.CTkFrame(about, fg_color="transparent")
        cards.grid(row=5, column=0, sticky="ew", padx=14, pady=(0, 16))
        cards.grid_columnconfigure(0, weight=1)
        for i, (name, sub_ru, sub_en, url, logo) in enumerate(OTHER_PROJECTS):
            ProjectCard(cards, name, tr(sub_ru, sub_en), url, logo).grid(
                row=i, column=0, sticky="ew", pady=4)

        self._set_folder_label()

    def _row(self, parent, title: str, subtitle: str = "", first: bool = False, icon: Optional[str] = None):
        """Одна строка настройки: иконка + подпись (+пояснение) слева, контрол справа."""
        if not first:
            ctk.CTkFrame(parent, height=2, corner_radius=0, fg_color=DIVIDER).pack(fill="x", padx=18)
        fr = ctk.CTkFrame(parent, fg_color="transparent")
        fr.pack(fill="x", padx=18, pady=11)
        fr.grid_columnconfigure(1, weight=1)
        if icon:
            box = ctk.CTkFrame(fr, width=34, height=34, corner_radius=9, fg_color=ACCENT_SOFT)
            box.grid(row=0, column=0, sticky="n", padx=(0, 12), pady=(1, 0))
            box.grid_propagate(False)
            Icon(box, icon, 18, "accent", bg=ACCENT_SOFT).place(relx=0.5, rely=0.5, anchor="center")
        left = ctk.CTkFrame(fr, fg_color="transparent")
        left.grid(row=0, column=1, sticky="ew")
        ctk.CTkLabel(left, text=title, font=font(13, True), text_color=TEXT, anchor="w").pack(anchor="w")
        if subtitle:
            ctk.CTkLabel(left, text=subtitle, font=font(11), text_color=MUTED, anchor="w",
                         justify="left", wraplength=560).pack(anchor="w", pady=(4, 0))
        right = ctk.CTkFrame(fr, fg_color="transparent")
        right.grid(row=0, column=2, sticky="e", padx=(16, 0))
        return fr, left, right

    def _build_status_card(self, parent):
        """Шапка «Готовность»: логотип, версия/платформа, быстрые кнопки и
        пилюли готовности (найдены ли инструменты прошивки, выбрана ли папка)."""
        card = Card(parent)
        card.grid_columnconfigure(1, weight=1)

        # логотип
        try:
            self._st_logo = tk.PhotoImage(file=asset_path("icon_256.png")).subsample(6, 6)
            tk.Label(card, image=self._st_logo, bd=0, highlightthickness=0,
                     bg=CARD[0] if ctk.get_appearance_mode().lower() == "light" else CARD[1]).grid(
                row=0, column=0, rowspan=2, padx=(16, 12), pady=(16, 0), sticky="n")
        except Exception:  # noqa: BLE001
            pass

        ctk.CTkLabel(card, text="iFlasher", font=font(18, True), text_color=TEXT,
                     anchor="w").grid(row=0, column=1, sticky="sw", pady=(16, 0))
        plat = f"{platform.system()} · Python {platform.python_version()}"
        ctk.CTkLabel(card, text=f"v{__version__} · {plat}", font=font(11), text_color=MUTED,
                     anchor="w").grid(row=1, column=1, sticky="nw", pady=(0, 2))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=0, column=2, rowspan=2, sticky="e", padx=(12, 16), pady=(14, 0))
        secondary_button(btns, tr("Проверить обновления", "Check updates"),
                         lambda: self.app._check_update(silent=False), width=170).pack(pady=(0, 6))
        secondary_button(btns, tr("Журнал ошибок", "Error log"),
                         self._open_errlog, width=170).pack()

        # пошаговый чек-лист готовности к прошивке
        ctk.CTkFrame(card, height=2, corner_radius=0, fg_color=DIVIDER).grid(
            row=2, column=0, columnspan=3, sticky="ew", padx=16, pady=(14, 0))
        ctk.CTkLabel(card, text=tr("Готовность к прошивке", "Ready to flash"),
                     font=font(12, True), text_color=MUTED, anchor="w").grid(
            row=3, column=0, columnspan=3, sticky="w", padx=16, pady=(12, 2))
        self._steps_box = ctk.CTkFrame(card, fg_color="transparent")
        self._steps_box.grid(row=4, column=0, columnspan=3, sticky="ew", padx=16, pady=(0, 14))
        self._steps_box.grid_columnconfigure(0, weight=1)
        self._refresh_checklist()
        return card

    def _refresh_checklist(self) -> None:
        """Перестроить чек-лист готовности (папка → инструменты → телефон)."""
        box = getattr(self, "_steps_box", None)
        if box is None:
            return
        try:
            for w in box.winfo_children():
                w.destroy()
        except tk.TclError:
            return

        has_folder = bool(self.cfg.get("library"))
        has_tools = bool(find_tool("idevicerestore")) and bool(find_tool("irecovery"))
        has_device = getattr(self.app, "device", None) is not None
        drv_needed, drv_ok, drv_detail = driver_status()

        steps = [
            (tr("Папка для прошивок выбрана", "Firmware folder is set"), has_folder,
             "" if has_folder else tr("куда скачивать .ipsw", "where .ipsw files go"),
             tr("Выбрать", "Choose"), self.choose_folder),
            (tr("Инструменты прошивки найдены", "Flashing tools found"), has_tools,
             "idevicerestore · irecovery" if has_tools
             else tr("не найдены в системе", "not found on the system"), None, None),
        ]
        if drv_needed:
            steps.append((
                tr("Драйвер Apple USB установлен", "Apple USB driver installed"), drv_ok,
                drv_detail if drv_ok else tr("без него телефон не определится",
                                             "the phone won't be detected without it"),
                None if drv_ok else tr("Установить", "Install"),
                None if drv_ok else self._install_driver))
        steps.append((
            tr("iPhone подключён по USB", "iPhone connected over USB"), has_device,
            "" if has_device else tr("подключите кабелем", "plug it in with a cable"),
            tr("Обновить", "Refresh"), self.app.refresh_device))
        # «текущий» шаг — первый незавершённый, его подсвечиваем
        current = next((i for i, s in enumerate(steps) if not s[1]), -1)
        for i, (label, done, hint, act, cmd) in enumerate(steps):
            self._step_row(box, i, i + 1, label, done, hint, act, cmd, current == i)

    def _install_driver(self) -> None:
        """Помочь установить USB-драйвер: открыть официальную установку (Windows)
        или показать команду установки usbmuxd (Linux)."""
        if sys.platform == "win32":
            if messagebox.askyesno(
                    tr("Драйвер Apple USB", "Apple USB driver"),
                    tr("Драйвер ставится вместе с приложением «Apple Devices» (или iTunes) от Apple. "
                       "Открыть страницу установки сейчас?\n\nПосле установки переподключите телефон "
                       "и нажмите «Обновить».",
                       "The driver is installed together with Apple's \u00abApple Devices\u00bb app "
                       "(or iTunes). Open the install page now?\n\nAfter installing, reconnect the "
                       "phone and press \u00abRefresh\u00bb.")):
                # официальная страница «Apple Devices» в Microsoft Store
                try:
                    os.startfile("ms-windows-store://pdp/?productid=9NP83LWLPZ9K")  # type: ignore[attr-defined]
                except Exception:  # noqa: BLE001
                    webbrowser.open("https://support.apple.com/118525")
        elif sys.platform.startswith("linux"):
            messagebox.showinfo(
                tr("Установка usbmuxd", "Install usbmuxd"),
                tr("Нужен пакет usbmuxd (libimobiledevice). Установите его командой для вашего "
                   "дистрибутива, затем переподключите телефон:\n\n"
                   "  Ubuntu/Debian:  sudo apt install usbmuxd libimobiledevice6\n"
                   "  Fedora:         sudo dnf install usbmuxd libimobiledevice\n"
                   "  Arch:           sudo pacman -S usbmuxd libimobiledevice",
                   "You need the usbmuxd package (libimobiledevice). Install it with your "
                   "distro's command, then reconnect the phone:\n\n"
                   "  Ubuntu/Debian:  sudo apt install usbmuxd libimobiledevice6\n"
                   "  Fedora:         sudo dnf install usbmuxd libimobiledevice\n"
                   "  Arch:           sudo pacman -S usbmuxd libimobiledevice"))

    def _step_row(self, parent, idx: int, num: int, label: str, done: bool,
                  hint: str = "", action: Optional[str] = None,
                  action_cmd=None, current: bool = False) -> None:
        fr = ctk.CTkFrame(parent, fg_color=HOVER if current else "transparent", corner_radius=9)
        fr.grid(row=idx, column=0, sticky="ew", pady=2)
        fr.grid_columnconfigure(1, weight=1)
        # кружок с номером/галочкой
        badge_bg = BADGE["ok"][0] if done else (ACCENT_SOFT if current else BORDER)
        badge_fg = BADGE["ok"][1] if done else (ACCENT if current else MUTED)
        dot = ctk.CTkFrame(fr, width=24, height=24, corner_radius=12, fg_color=badge_bg)
        dot.grid(row=0, column=0, padx=(8, 10), pady=7)
        dot.grid_propagate(False)
        ctk.CTkLabel(dot, text="✓" if done else str(num), font=font(12, True),
                     text_color=badge_fg).place(relx=0.5, rely=0.5, anchor="center")
        # текст + подсказка
        txt = ctk.CTkFrame(fr, fg_color="transparent")
        txt.grid(row=0, column=1, sticky="w")
        ctk.CTkLabel(txt, text=label, font=font(12, True),
                     text_color=TEXT if (done or current) else MUTED, anchor="w").pack(anchor="w")
        if hint:
            ctk.CTkLabel(txt, text=hint, font=font(10), text_color=MUTED, anchor="w").pack(anchor="w")
        # действие (только для незавершённого шага, у которого оно есть)
        if action and action_cmd and not done:
            link_button(fr, action, action_cmd).grid(row=0, column=2, sticky="e", padx=(10, 10))

    def _open_errlog(self) -> None:
        if not errlog.LOG.exists():
            messagebox.showinfo(tr("Журнал ошибок", "Error log"),
                                tr("Ошибок пока не записано — это хорошо.",
                                   "No errors logged yet — that's good."))
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(errlog.LOG))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(errlog.LOG)])
            else:
                subprocess.Popen(["xdg-open", str(errlog.LOG)])
        except OSError as e:
            messagebox.showerror(tr("Журнал ошибок", "Error log"), str(e))

    def _switch(self, right, var, command):
        """Единый стиль переключателя-тумблера."""
        return ctk.CTkSwitch(right, text="", variable=var, command=command,
                             onvalue=True, offvalue=False, width=44, progress_color=ACCENT,
                             button_color=CARD, button_hover_color=CARD, fg_color=BORDER).pack()

    def _scale_label(self) -> str:
        try:
            val = float(self.cfg.get("ui_scale", 1.0) or 1.0)
        except (TypeError, ValueError):
            val = 1.0
        best = min(UI_SCALES, key=lambda s: abs(s[2] - val))
        return tr(best[0], best[1])

    def set_ui_scale(self, label: str) -> None:
        mult = next((m for ru, en, m in UI_SCALES if tr(ru, en) == label), 1.0)
        self.cfg["ui_scale"] = mult
        save_config(self.cfg)
        _apply_ui_scale(mult)

    def _open_config(self) -> None:
        """Открыть файл настроек в системном приложении (создаём, если его ещё нет)."""
        try:
            if not CONFIG.exists():
                save_config(self.cfg)
            if sys.platform.startswith("win"):
                os.startfile(str(CONFIG))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(CONFIG)])
            else:
                subprocess.Popen(["xdg-open", str(CONFIG)])
        except Exception:  # noqa: BLE001
            messagebox.showinfo(tr("Файл настроек", "Settings file"), str(CONFIG))

    def reset_settings(self) -> None:
        """Сбросить все параметры к значениям по умолчанию (скачанные прошивки не трогаем)."""
        if not messagebox.askyesno(
                tr("Сбросить настройки", "Reset settings"),
                tr("Вернуть все параметры к значениям по умолчанию? "
                   "Скачанные прошивки останутся на месте.",
                   "Restore all options to defaults? Downloaded firmware will stay.")):
            return
        try:
            CONFIG.unlink(missing_ok=True)
        except OSError:
            pass
        self.cfg.clear()
        self.app.cfg = self.cfg
        messagebox.showinfo(
            tr("Готово", "Done"),
            tr("Настройки сброшены. Перезапустите программу, чтобы изменения вступили в силу полностью.",
               "Settings have been reset. Restart the app to apply everything."))

    def _set_folder_label(self) -> None:
        folder = self.cfg.get("library", "")
        if not folder:
            self.folder_chip.configure(fg_color=BADGE["warn"][0])
            self.folder_val.configure(text=tr("папка не выбрана", "no folder selected"),
                                      text_color=BADGE["warn"][1])
            self.folder_open.pack_forget()
        else:
            self.folder_chip.configure(fg_color=ACCENT_SOFT)
            self.folder_val.configure(text=folder, text_color=MUTED)
            self.folder_open.pack(anchor="w", pady=(6, 0))

    def _open_folder(self) -> None:
        folder = self.cfg.get("library", "")
        if not folder:
            return self.choose_folder()
        try:
            if sys.platform.startswith("win"):
                os.startfile(folder)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception:  # noqa: BLE001
            pass

    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(title=tr("Папка с прошивками .ipsw", "Folder with .ipsw firmware"))
        if folder:
            self.cfg["library"] = folder
            save_config(self.cfg)
            self._set_folder_label()
            self._refresh_checklist()
            # подхватим папку на вкладке «Прошивка», если она уже построена
            fw = getattr(self.app, "fw_page", None)
            if fw is not None and hasattr(fw, "set_folder_label"):
                try:
                    fw.set_folder_label(folder)
                except tk.TclError:
                    pass

    def toggle_auto_update(self) -> None:
        self.cfg["auto_update"] = bool(self.auto_var.get())
        save_config(self.cfg)

    def toggle_notify_done(self) -> None:
        self.cfg["notify_done"] = bool(self.notify_var.get())
        save_config(self.cfg)

    def set_mascot(self, label: str) -> None:
        """Маскот экрана прошивки: медуза (по умолчанию) или сцена «Кусто»."""
        self.cfg["mascot"] = "cousteau" if label == tr("Кусто", "Cousteau") else "jelly"
        save_config(self.cfg)

    def toggle_reduce_motion(self) -> None:
        on = bool(self.motion_var.get())
        self.cfg["reduce_motion"] = on
        self.app._reduce_motion = on
        set_reduce_motion(on)
        save_config(self.cfg)

    def on_show(self) -> None:
        self._set_folder_label()
        self._refresh_checklist()
        try:
            self.lang_seg.set("EN" if get_lang() == "en" else "RU")
            self.theme_seg.set(self.app._theme_labels.get(self.cfg.get("theme"),
                                                          self.app._theme_labels["system"]))
            self.scale_seg.set(self._scale_label())
        except tk.TclError:
            pass


class HistoryPage(ctk.CTkFrame):
    """Журнал выполненных прошивок: дата, устройство, версия, режим, результат."""

    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color=BG)
        self.app = app
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text=tr("Журнал прошивок", "Flashing log"),
                     font=font(15, True), text_color=TEXT).grid(row=0, column=0, sticky="w")
        link_button(bar, tr("Журнал ошибок", "Error log"),
                    self._open_errlog).grid(row=0, column=1, padx=(0, 10))
        link_button(bar, tr("Сохранить в файл", "Save to file"),
                    self._save_report).grid(row=0, column=2, padx=(0, 10))
        primary_button(bar, tr("Отправить разработчику", "Send to developer"),
                       self._send_to_dev, width=185).grid(row=0, column=3, padx=(0, 8))
        self.clear_btn = secondary_button(bar, tr("Очистить", "Clear"), self._clear, danger=True, width=100)
        self.clear_btn.grid(row=0, column=4)

        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.grid(row=1, column=0, sticky="nsew")
        self.list.grid_columnconfigure(0, weight=1)

    def _open_errlog(self) -> None:
        if not errlog.LOG.exists():
            messagebox.showinfo(tr("Журнал ошибок", "Error log"),
                                tr("Ошибок пока не записано — это хорошо.",
                                   "No errors logged yet — that's good."))
            return
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(errlog.LOG))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(errlog.LOG)])
            else:
                subprocess.Popen(["xdg-open", str(errlog.LOG)])
        except OSError as e:
            messagebox.showerror(tr("Журнал ошибок", "Error log"), str(e))

    def _build_report(self) -> str:
        """Диагностический отчёт для поддержки: версия, система, инструменты,
        устройство, журнал прошивок и подробный лог последней прошивки."""
        L: list[str] = []
        L.append(f"iFlasher {__version__}")
        L.append(f"OS: {platform.platform()}")
        L.append(f"Python: {platform.python_version()} ({sys.platform})")
        L.append("")
        L.append("== Инструменты / Tools ==")
        for t in ("idevicerestore", "irecovery"):
            L.append(f"{t}: {find_tool(t) or '— не найден / not found'}")
        L.append("")
        L.append("== Устройство / Device ==")
        d = getattr(self.app, "device", None)
        if d:
            for k in ("product_type", "ios_version", "build", "mode", "ecid",
                      "serial", "model_number", "region", "battery_level", "activation"):
                v = getattr(d, k, None)
                if v not in (None, ""):
                    L.append(f"{k}: {v}")
        else:
            L.append(tr("нет подключённого устройства", "no device connected"))
        L.append("")
        L.append("== Журнал прошивок / Flashing log ==")
        try:
            if history.HISTORY.exists():
                L.append(history.HISTORY.read_text(encoding="utf-8", errors="replace").strip())
            else:
                L.append(tr("пусто", "empty"))
        except OSError as e:
            L.append(f"(не удалось прочитать: {e})")
        L.append("")
        L.append("== Подробный лог прошивки / Flash output ==")
        try:
            fw_log = self.app.fw_page.log.get("1.0", "end").strip()
            L.append(fw_log or tr("пусто", "empty"))
        except (AttributeError, tk.TclError):
            L.append(tr("недоступно", "unavailable"))
        L.append("")
        L.append("== Журнал ошибок / Error log ==")
        L.append(errlog.tail().strip() or tr("пусто", "empty"))
        return "\n".join(L) + "\n"

    def _save_report(self) -> None:
        from datetime import datetime
        default = f"iflasher-report-{datetime.now():%Y%m%d-%H%M}.txt"
        path = filedialog.asksaveasfilename(
            title=tr("Сохранить отчёт для поддержки", "Save support report"),
            defaultextension=".txt", initialfile=default,
            filetypes=[("Text", "*.txt"), ("All files", "*.*")])
        if not path:
            return
        try:
            Path(path).write_text(self._build_report(), encoding="utf-8")
        except OSError as e:
            messagebox.showerror(tr("Отчёт", "Report"), str(e))
            return
        messagebox.showinfo(tr("Отчёт сохранён", "Report saved"),
                            tr(f"Отчёт сохранён:\n{path}\n\nПрикрепите этот файл к сообщению в поддержку.",
                               f"Report saved:\n{path}\n\nAttach this file to your support message."))

    def _send_to_dev(self) -> None:
        """Отправить ошибки разработчику: копируем отчёт в буфер и открываем
        заранее заполненную страницу нового issue на GitHub проекта."""
        from urllib.parse import urlencode
        report = self._build_report()
        # копируем полный отчёт в буфер обмена — его вставят в issue или письмо
        copied = False
        try:
            self.clipboard_clear()
            self.clipboard_append(report)
            self.update_idletasks()
            copied = True
        except tk.TclError:
            copied = False
        title = f"iFlasher {__version__}: "
        body = tr(
            "**Что произошло:**\n(опишите, что делали и что пошло не так)\n\n"
            f"**Версия:** {__version__}\n**Система:** {platform.platform()}\n\n"
            "**Отчёт:** вставьте его сюда (Ctrl+V / ⌘V) — он уже скопирован в буфер обмена, "
            "или приложите файл, сохранённый кнопкой «Сохранить в файл».",
            "**What happened:**\n(describe what you did and what went wrong)\n\n"
            f"**Version:** {__version__}\n**System:** {platform.platform()}\n\n"
            "**Report:** paste it here (Ctrl+V / ⌘V) — it's already copied to the clipboard, "
            "or attach the file saved with the “Save to file” button.")
        url = ISSUES_NEW + "?" + urlencode({"title": title, "body": body})
        if len(url) > 7500:   # на всякий случай — не раздуваем ссылку
            url = ISSUES_NEW
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass
        messagebox.showinfo(
            tr("Отправить разработчику", "Send to developer"),
            tr(("Отчёт " + ("скопирован в буфер обмена. " if copied else "")) +
               "Откроется страница GitHub — вставьте отчёт в описание (Ctrl+V) и нажмите "
               "«Submit new issue».\n\nНужен бесплатный аккаунт GitHub. Если его нет — "
               "нажмите «Сохранить в файл» и пришлите файл разработчику.",
               ("The report " + ("is copied to the clipboard. " if copied else "")) +
               "A GitHub page will open — paste the report into the description (Ctrl+V) and "
               "press “Submit new issue”.\n\nA free GitHub account is required. If you don't have "
               "one — press “Save to file” and send the file to the developer."))

    def _clear(self) -> None:
        if not messagebox.askyesno(tr("Очистить журнал", "Clear log"),
                                   tr("Удалить все записи журнала?", "Delete all log entries?")):
            return
        history.clear()
        self._rebuild()

    def _rebuild(self) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        entries = history.load()
        self.clear_btn.configure(state="normal" if entries else "disabled")
        if not entries:
            empty = Card(self.list)
            empty.grid(row=0, column=0, sticky="ew", pady=4)
            ctk.CTkLabel(empty, text=tr("Здесь появятся выполненные прошивки.",
                                        "Completed flashes will appear here."),
                         font=font(13), text_color=MUTED).pack(padx=18, pady=22)
            return
        mode_lbl = {"update": tr("Обновление", "Update"), "erase": tr("Сброс", "Erase")}
        res_badge = {"ok": (tr("Готово", "Done"), "ok"),
                     "error": (tr("Ошибка", "Error"), "bad"),
                     "skip": (tr("Пропущено", "Skipped"), "info")}
        for i, e in enumerate(entries):
            self._row(i, e, mode_lbl, res_badge)

    def _row(self, i, e, mode_lbl, res_badge) -> None:
        from datetime import datetime
        card = Card(self.list)
        card.grid(row=i, column=0, sticky="ew", pady=4)
        card.grid_columnconfigure(1, weight=1)
        when = ""
        try:
            when = datetime.fromtimestamp(int(e.get("ts", 0))).strftime("%d.%m.%Y %H:%M")
        except (ValueError, OSError, OverflowError):
            when = "—"
        dev = e.get("device") or e.get("identifier") or "—"
        ver = e.get("version") or ""
        build = e.get("build") or ""
        verline = ver + (f" ({build})" if build else "")
        mode = mode_lbl.get(e.get("mode", ""), e.get("mode", ""))
        txt, kind = res_badge.get(e.get("result", "ok"), (e.get("result", ""), "info"))

        left = ctk.CTkFrame(card, fg_color="transparent")
        left.grid(row=0, column=0, columnspan=2, sticky="ew", padx=16, pady=(12, 2))
        left.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(left, text=dev, font=font(14, True), text_color=TEXT, anchor="w").grid(
            row=0, column=0, sticky="w")
        Badge(left, txt, kind).grid(row=0, column=1, sticky="e")

        sub = "  ·  ".join(p for p in (
            when, verline, mode,
            (e.get("detail") or "") if e.get("result") == "error" else "") if p)
        ctk.CTkLabel(card, text=sub, font=font(12), text_color=MUTED, anchor="w",
                     justify="left", wraplength=640).grid(
            row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 12))

    def on_show(self) -> None:
        self._rebuild()


# ---------- окно ----------

TAB_KEYS = ["device", "fw", "battery", "log", "settings"]
TAB_ICONS = {"device": "phone", "fw": "download", "multi": "layers", "battery": "battery",
             "log": "check", "settings": "gear"}


def _tab_label(key: str) -> str:
    return {"device": tr("Устройство", "Device"), "fw": tr("Прошивка", "Firmware"),
            "multi": tr("Несколько", "Several"), "battery": tr("Аккумулятор", "Battery"),
            "log": tr("Журнал", "Log"), "settings": tr("Настройки", "Settings")}[key]


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__(fg_color=BG)
        self.cfg = load_config()
        set_lang(self.cfg.get("lang", "ru"))
        ctk.set_appearance_mode({"light": "light", "dark": "dark"}.get(self.cfg.get("theme"), "system"))
        _apply_ui_scale(self.cfg.get("ui_scale", 1.0))
        # перетаскивание .ipsw в окно — если установлен tkdnd (необязательно)
        self._dnd_ok = False
        if HAVE_DND:
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self._dnd_ok = True
            except Exception:  # noqa: BLE001
                self._dnd_ok = False
        self.title("iFlasher")
        self._set_window_icon()
        self.geometry("1040x700")
        self.minsize(900, 600)
        self._restore_geometry()
        self.bg = Background(self)
        self.device: Optional[DeviceState] = None
        self.signed: Optional[set[str]] = None
        self.remote: list = []
        self._reduce_motion = bool(self.cfg.get("reduce_motion", False))
        set_reduce_motion(self._reduce_motion)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        errlog.install(self)   # записывать необработанные сбои и ошибки интерфейса в журнал
        self._focused = True
        self.bind("<FocusIn>", self._on_focus_in, add="+")
        self.bind("<FocusOut>", self._on_focus_out, add="+")
        # пауза анимаций, когда окно свёрнуто — не грузим слабый ПК вхолостую
        self.bind("<Unmap>", self._on_window_state, add="+")
        self.bind("<Map>", self._on_window_state, add="+")
        # macOS: чиним прокрутку трекпадом/колёсиком в CTkScrollableFrame.
        # Биндим ДО build_ui, чтобы наш обработчик в теге "all" шёл первым и
        # перехватывал событие раньше штатного (у которого мелкая дельта
        # трекпада округляется в 0 и прокрутка стоит на месте).
        if sys.platform == "darwin":
            self.bind_all("<MouseWheel>", self._mac_wheel, add=True)
        self.build_ui()
        self._mac_unified = False
        self.after(120, self._tune_titlebar_mac)  # macOS: слить заголовок с панелью

    def _on_focus_in(self, _e=None) -> None:
        if _e is None or _e.widget is self:
            self._focused = True

    def _on_focus_out(self, _e=None) -> None:
        if _e is None or _e.widget is self:
            self._focused = False

    def _on_window_state(self, _e=None) -> None:
        if _e is not None and _e.widget is not self:
            return
        try:
            set_anim_paused(self.wm_state() in ("iconic", "withdrawn"))
        except tk.TclError:
            pass

    def _mac_wheel(self, event) -> Optional[str]:
        """macOS: прокрутка колёсиком/трекпадом в CTkScrollableFrame.

        Находим ближайший прокручиваемый фрейм под курсором и крутим его канвас.
        Если дельта трекпада округлилась в 0 — делаем минимальный шаг, иначе
        прокрутка стоит на месте. Возвращаем «break», чтобы штатный обработчик
        не сработал следом (двойной прокрутки не будет)."""
        if sys.platform != "darwin":
            return None
        w = event.widget
        canvas = None
        while w is not None:
            if isinstance(w, ctk.CTkScrollableFrame):
                canvas = getattr(w, "_parent_canvas", None)
                break
            w = getattr(w, "master", None)
        if canvas is None:
            return None
        try:
            if canvas.yview() == (0.0, 1.0):
                return None  # прокручивать нечего
            step = -int(event.delta)
            if step == 0:
                step = -1 if event.delta > 0 else 1
            canvas.yview_scroll(step, "units")
        except tk.TclError:
            return None
        return "break"

    def enable_ipsw_drop(self, widget, handler) -> None:
        """Регистрирует виджет как цель перетаскивания файлов (если доступен tkdnd)."""
        if not self._dnd_ok:
            return
        try:
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", handler)
        except Exception:  # noqa: BLE001
            pass

    def notify_done(self, title: str, body: str) -> None:
        """Сообщить о завершении длительной операции: если окно не активно —
        системное уведомление со звуком; если активно — только короткий звук."""
        if not self.cfg.get("notify_done", True):
            return
        try:
            from iflasher import notify as _notify
            if self._focused:
                _notify.beep()
            else:
                _notify.notify(title, body)
        except Exception:
            pass

    def build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        # верхняя панель: логотип + вкладки + язык + тема
        top = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, height=50)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_propagate(False)
        self._load_marks()
        self.logo = tk.Label(top, bd=0, highlightthickness=0, takefocus=0)
        self.logo.pack(side="left", padx=(14, 6))
        self._apply_logo()
        ctk.CTkLabel(top, text="iFlasher", font=font(16, True), text_color=TEXT).pack(side="left", padx=(0, 5))
        ctk.CTkLabel(top, text=f"v{__version__}", font=font(10), text_color=MUTED).pack(side="left", padx=(0, 18))
        # вкладки на единой «дорожке» — читаются как один сегментированный блок
        nav_wrap = ctk.CTkFrame(top, fg_color=BORDER, corner_radius=12)
        nav_wrap.pack(side="left", pady=6)
        self.nav = {}
        for key in TAB_KEYS:
            b = TabButton(nav_wrap, TAB_ICONS[key], _tab_label(key), lambda k=key: self.show_page(k))
            b.pack(side="left", padx=3, pady=3)
            self.nav[key] = b
        self._theme_labels = {"system": tr("Авто", "Auto"), "light": tr("Светлая", "Light"),
                              "dark": tr("Тёмная", "Dark")}
        theme = IconSegment(top, [("system", "theme", tr("Авто", "Auto")),
                                  ("light", "sun", tr("Светлая", "Light")),
                                  ("dark", "moon", tr("Тёмная", "Dark"))],
                            command=self.set_theme,
                            value=self.cfg.get("theme") if self.cfg.get("theme") in ("light", "dark") else "system")
        theme.pack(side="right", padx=16)
        self.theme_switch = theme
        self.lang_switch = ctk.CTkSegmentedButton(top, values=["RU", "EN"], command=self.set_language,
                                                  font=font(11), fg_color=BORDER, unselected_color=BORDER,
                                                  text_color=TEXT, selected_color=CARD, selected_hover_color=CARD,
                                                  height=30, width=90)
        self.lang_switch.set("EN" if get_lang() == "en" else "RU")
        self.lang_switch.pack(side="right", padx=(0, 4))

        # плашка «доступно обновление» (скрыта, пока не найдём новую версию)
        self.update_bar = ctk.CTkFrame(self, fg_color=ACCENT_SOFT, corner_radius=0, height=40)
        self.update_bar.grid(row=1, column=0, sticky="ew")
        self.update_bar.grid_columnconfigure(1, weight=1)
        self.update_bar.grid_propagate(False)
        Icon(self.update_bar, "download", 16, "accent", bg=ACCENT_SOFT).grid(row=0, column=0, padx=(20, 8), pady=8)
        self.update_text = ctk.CTkLabel(self.update_bar, text="", font=font(12, True), text_color=TEXT, anchor="w")
        self.update_text.grid(row=0, column=1, sticky="w")
        self.update_btn = ctk.CTkButton(self.update_bar, text=tr("Скачать", "Download"),
                                        command=self._open_download, width=120, height=28, corner_radius=8,
                                        font=font(12, True), fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                        text_color=ACCENT_TEXT)
        self.update_btn.grid(row=0, column=2, padx=6, pady=6)
        link_button(self.update_bar, "✕", self._dismiss_update_bar).grid(row=0, column=3, padx=(0, 12))
        self.update_bar.grid_remove()
        self._update_info: Optional[UpdateInfo] = None

        # плашка «нет драйвера Apple» (Windows; скрыта, пока драйвер на месте)
        self.driver_bar = ctk.CTkFrame(self, fg_color=BADGE["warn"][0], corner_radius=0, height=42)
        self.driver_bar.grid(row=2, column=0, sticky="ew")
        self.driver_bar.grid_columnconfigure(1, weight=1)
        self.driver_bar.grid_propagate(False)
        Icon(self.driver_bar, "info", 16, "text", bg=BADGE["warn"][0]).grid(row=0, column=0, padx=(20, 8), pady=8)
        self.driver_text = ctk.CTkLabel(
            self.driver_bar,
            text=tr("Драйвер Apple не найден — iPhone по USB не подключится. Установите «Apple Devices».",
                    "Apple driver not found — iPhone won't connect over USB. Install \u00abApple Devices\u00bb."),
            font=font(12, True), text_color=BADGE["warn"][1], anchor="w")
        self.driver_text.grid(row=0, column=1, sticky="w")
        ctk.CTkButton(self.driver_bar, text=tr("Установить Apple Devices", "Install Apple Devices"),
                      command=self._install_driver, width=190, height=28, corner_radius=8,
                      font=font(12, True), fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      text_color=ACCENT_TEXT).grid(row=0, column=2, padx=6, pady=6)
        link_button(self.driver_bar, "✕", lambda: self.driver_bar.grid_remove()).grid(row=0, column=3, padx=(0, 12))
        self.driver_bar.grid_remove()

        # полоса устройства (видна всегда)
        strip = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, height=38, border_width=0)
        strip.grid(row=3, column=0, sticky="ew")
        strip.grid_propagate(False)
        self.dot = ctk.CTkLabel(strip, text="●", font=font(13), text_color=MUTED)
        self.dot.pack(side="left", padx=(20, 8))
        self.strip_text = ctk.CTkLabel(strip, text=tr("Поиск устройства…", "Searching for device…"),
                                       font=font(12), text_color=TEXT)
        self.strip_text.pack(side="left")
        secondary_button(strip, tr("Обновить", "Refresh"), self.refresh_device, width=110).pack(
            side="right", padx=16, pady=4)

        # контент
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.grid(row=4, column=0, sticky="nsew", padx=20, pady=16)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)
        self.device_page = DevicePage(content, self)
        self.flash_page = FlashPage(content, self)   # создаёт self.fw_page и self.multi_page
        self.battery_page = BatteryPage(content, self)
        self.log_page = HistoryPage(content, self)
        self.settings_page = SettingsPage(content, self)
        self.pages = {"device": self.device_page, "fw": self.flash_page,
                      "battery": self.battery_page, "log": self.log_page,
                      "settings": self.settings_page}
        self.current_page = "device"
        for p in self.pages.values():
            p.grid(row=0, column=0, sticky="nsew")

        self.show_page("device")
        self._bind_shortcuts()
        self.after(500, self.refresh_device)
        if self.cfg.get("auto_update", True):
            self.after(1500, lambda: self._check_update(silent=True))

    def _bind_shortcuts(self) -> None:
        """Горячие клавиши: 1–4 — вкладки, F5/Ctrl+R — обновить, Esc — выход."""
        for i, key in enumerate(TAB_KEYS, start=1):
            self.bind_all(f"<Key-{i}>", lambda _e, k=key: self._shortcut_tab(k))
            self.bind_all(f"<KP_{i}>", lambda _e, k=key: self._shortcut_tab(k))
        self.bind_all("<F5>", lambda _e: self.refresh_device())
        self.bind_all("<Control-r>", lambda _e: self.refresh_device())
        self.bind_all("<Escape>", lambda _e: self.on_close())

    def _shortcut_tab(self, key: str) -> None:
        # не мешаем вводу текста (поле ввода/текстовое поле в фокусе)
        try:
            w = self.focus_get()
        except Exception:  # noqa: BLE001
            w = None
        if w is not None and w.__class__.__name__ in ("CTkEntry", "Entry", "CTkTextbox", "Text"):
            return
        self.show_page(key)

    def set_language(self, value: str) -> None:
        lang = "en" if value == "EN" else "ru"
        if lang == get_lang():
            return
        if self.fw_page.busy or self.multi_page.busy:
            messagebox.showinfo(tr("Язык", "Language"),
                                tr("Идёт прошивка или скачивание. Смените язык после завершения.",
                                   "Flashing or downloading is in progress. Change the language after it finishes."))
            self.lang_switch.set("EN" if get_lang() == "en" else "RU")
            return
        set_lang(lang)
        self.cfg["lang"] = lang
        save_config(self.cfg)
        self.rebuild()

    def rebuild(self) -> None:
        for w in self.winfo_children():
            w.destroy()
        self.build_ui()

    def show_page(self, key: str) -> None:
        prev = getattr(self, "current_page", None)
        # «multi» приходит с плитки на главной — открываем вкладку «Прошивка» в режиме партии
        if key == "multi":
            self.current_page = "fw"
            self.flash_page.tkraise()
            self.flash_page.show_mode(FlashPage.MULTI)
            self._animate_page_in(self.flash_page, self._nav_dir(prev, "fw"))
            for k, b in self.nav.items():
                b.set_active(k == "fw")
            return
        self.current_page = key
        page = self.pages[key]
        page.tkraise()
        self._animate_page_in(page, self._nav_dir(prev, key))
        if key == "fw":
            self.flash_page.on_show()
        elif key == "settings":
            self.settings_page.on_show()
        elif key == "log":
            self.log_page.on_show()
        for k, b in self.nav.items():
            b.set_active(k == key)

    def _nav_dir(self, prev, key) -> int:
        """Направление перехода по порядку вкладок: +1 вправо, -1 влево, 0 — неизвестно."""
        if prev not in TAB_KEYS or key not in TAB_KEYS or prev == key:
            return 0
        return 1 if TAB_KEYS.index(key) > TAB_KEYS.index(prev) else -1

    def _animate_page_in(self, page, direction: int = 0) -> None:
        """Направленный «въезд» страницы: лёгкий слайд в сторону перехода + оседание."""
        if getattr(self, "_reduce_motion", False) or REDUCE_MOTION:
            try:
                page.grid_configure(padx=0, pady=0)
            except tk.TclError:
                pass
            return
        off = 34 * (direction if direction else 1)   # неизвестно → мягко справа
        start_l = off if off > 0 else 0              # вход справа → старт сдвинут вправо
        start_r = -off if off < 0 else 0             # вход слева → старт сдвинут влево
        drop = 8
        try:
            page.grid_configure(padx=(start_l, start_r), pady=(drop, 0))
        except tk.TclError:
            return
        page._anim_tok = tok = object()

        def apply(p):
            if getattr(page, "_anim_tok", None) is not tok:
                return  # перехвачено более свежим переключением
            try:
                page.grid_configure(padx=(round(start_l * (1 - p)), round(start_r * (1 - p))),
                                    pady=(round(drop * (1 - p)), 0))
            except tk.TclError:
                pass

        tween(page, 210, apply)

    def _set_window_icon(self) -> None:
        """Иконка окна/панели задач из фирменного набора (без PIL — Tk читает PNG)."""
        try:
            if sys.platform == "win32":
                self.iconbitmap(asset_path("icon.ico"))
        except Exception:
            pass
        try:
            self._icon_img = tk.PhotoImage(file=asset_path("icon_256.png"))
            self.iconphoto(True, self._icon_img)
        except Exception:
            pass

    def _load_marks(self) -> None:
        """Логотип-знак для шапки, отдельно для светлой и тёмной темы."""
        self._marks = {}
        for mode in ("light", "dark"):
            try:
                img = tk.PhotoImage(file=asset_path(f"mark_{mode}.png"))
                self._marks[mode] = img.subsample(3, 3)  # 96px → 32px
            except Exception:
                self._marks[mode] = None

    def _apply_logo(self) -> None:
        if not getattr(self, "logo", None):
            return
        mode = ctk.get_appearance_mode().lower()
        bg = SIDEBAR[0] if mode == "light" else SIDEBAR[1]
        img = self._marks.get(mode)
        try:
            if img is not None:
                self.logo.configure(image=img, bg=bg)
            else:
                self.logo.configure(bg=bg)
        except tk.TclError:
            pass

    def _check_update(self, silent: bool = True) -> None:
        """Проверить, есть ли на GitHub версия новее. silent=True — тихо при запуске."""
        def done(info):
            if info:
                self._show_update_bar(info)
                if not silent:
                    messagebox.showinfo(tr("Обновление", "Update"),
                                        tr(f"Доступна новая версия {info.version}. Нажмите «Скачать».",
                                           f"A new version {info.version} is available. Click \u00abDownload\u00bb."))
            elif not silent:
                messagebox.showinfo(tr("Обновление", "Update"),
                                    tr("У вас последняя версия.", "You have the latest version."))

        def fail(e):
            if not silent:
                messagebox.showwarning(tr("Обновление", "Update"),
                                       tr("Не удалось проверить обновления. Проверьте подключение к интернету.",
                                          "Could not check for updates. Check your internet connection."))

        self.bg.run(check_for_update, done, fail)

    def _show_update_bar(self, info: UpdateInfo) -> None:
        self._update_info = info
        self._updating = False
        try:
            self.update_text.configure(text=tr(
                f"Доступна новая версия {info.version} — у вас {__version__}",
                f"New version {info.version} available — you have {__version__}"))
            # Если программа установлена — предлагаем обновиться прямо здесь; иначе открываем страницу.
            if can_self_update() and info.asset_url:
                self.update_btn.configure(text=tr("Обновить сейчас", "Update now"), command=self._update_now)
            else:
                self.update_btn.configure(text=tr("Скачать", "Download"), command=self._open_download)
            self.update_bar.grid()
        except tk.TclError:
            pass

    def _dismiss_update_bar(self) -> None:
        try:
            self.update_bar.grid_remove()
        except tk.TclError:
            pass

    def _open_download(self) -> None:
        info = getattr(self, "_update_info", None)
        webbrowser.open((info.asset_url or info.page_url) if info else RELEASES_PAGE)

    def _update_now(self) -> None:
        """Скачать и установить обновление на месте, затем перезапустить программу."""
        info = getattr(self, "_update_info", None)
        if not info or getattr(self, "_updating", False):
            return
        if not messagebox.askyesno(
                tr("Обновление", "Update"),
                tr(f"Скачать и установить версию {info.version}? Программа закроется и откроется заново.",
                   f"Download and install version {info.version}? The app will close and reopen.")):
            return
        self._updating = True
        self.update_btn.configure(state="disabled")

        def on_prog(done, total):
            pct = f" {done * 100 // total}%" if total else ""
            self.bg.ui(self.update_text.configure,
                       {"text": tr(f"Загрузка обновления…{pct}", f"Downloading update…{pct}")})

        def work():
            install_update(info, progress=lambda d, t: on_prog(d, t))
            return True

        def done(_res):
            self.update_text.configure(text=tr("Устанавливаю и перезапускаю…", "Installing and restarting…"))
            # Даём помощнику/установщику отцепиться, затем выходим, чтобы файлы освободились.
            self.after(500, lambda: os._exit(0))

        def fail(e):
            self._updating = False
            self.update_btn.configure(state="normal")
            self._show_update_bar(info)  # вернуть обычный текст/кнопку
            msg = str(e) if isinstance(e, UpdateError) else tr(
                "Не удалось установить обновление. Попробуйте скачать вручную.",
                "Could not install the update. Try downloading it manually.")
            if messagebox.askyesno(tr("Обновление", "Update"),
                                   msg + "\n\n" + tr("Открыть страницу загрузки?", "Open the download page?")):
                self._open_download()

        self.bg.run(work, done, fail)

    def set_theme(self, value: str) -> None:
        mode = {"light": "light", "dark": "dark", "system": "system",
                self._theme_labels["light"]: "light",
                self._theme_labels["dark"]: "dark"}.get(value, "system")
        ctk.set_appearance_mode(mode)
        self.cfg["theme"] = mode
        save_config(self.cfg)
        # синхронизируем оба переключателя темы: верхний — значками (по ключу),
        # вкладка «Настройки» — текстом (по подписи)
        if getattr(self, "theme_switch", None) is not None:
            try:
                self.theme_switch.set(mode)
            except Exception:  # noqa: BLE001
                pass
        seg = getattr(getattr(self, "settings_page", None), "theme_seg", None)
        if seg is not None:
            label = self._theme_labels.get(mode, self._theme_labels["system"])
            try:
                if seg.get() != label:
                    seg.set(label)
            except tk.TclError:
                pass
        self.after(50, self._refresh_canvases)  # канвас-иконки/телефон не слышат смену темы
        self.after(50, self._apply_logo)
        self.after(60, self._tune_titlebar_mac)

    def _tune_titlebar_mac(self) -> None:
        """macOS: оставляем обычный нативный заголовок.

        Раньше здесь через Cocoa включался «единый» прозрачный заголовок
        (NSWindow.setStyleMask с FullSizeContentView). На свежих macOS это
        приводило к фатальному падению: смена стиля окна синхронно меняет размер
        контента и из обработчика таймера `after` повторно входит в Tcl/Tk
        (setStyleMask → setFrameSize → <Configure> → PythonCmd), а интерпретатор
        Python при этом падает с abort. Косметическая фича того не стоит —
        оставляем стандартный заголовок, окно работает стабильно.
        """
        self._mac_unified = False

    def _refresh_canvases(self, widget=None) -> None:
        widget = widget or self
        for ch in widget.winfo_children():
            if isinstance(ch, (Icon, PhoneVisual)):
                try:
                    ch.draw()
                except tk.TclError:
                    pass
            self._refresh_canvases(ch)

    def _start_dot_pulse(self) -> None:
        """Точка «дышит» оранжевым, пока идёт поиск устройства."""
        self._dot_pulse = True
        self._dot_phase = 0.0
        self._pulse_dot()

    def _pulse_dot(self) -> None:
        if not getattr(self, "_dot_pulse", False):
            return
        try:
            if not self.dot.winfo_exists():
                return
        except tk.TclError:
            return
        self._dot_phase = (self._dot_phase + 0.055) % 1.0
        k = (math.sin(self._dot_phase * 2 * math.pi) + 1) / 2  # 0..1
        self.dot.configure(text_color=_mix(MUTED, ACCENT, k))
        self.after(40, self._pulse_dot)

    def _stop_dot_pulse(self) -> None:
        self._dot_pulse = False

    def refresh_device(self) -> None:
        self.strip_text.configure(text=tr("Поиск устройства…", "Searching for device…"))
        self.dot.configure(text_color=MUTED)
        self._start_dot_pulse()

        def work():
            d = detect_device()
            signed, remote = None, []
            if d and d.product_type:
                try:
                    from iflasher.catalog import fetch_firmwares, signed_builds

                    remote = fetch_firmwares(d.product_type)
                    signed = signed_builds(remote)
                except Exception:
                    pass
            return d, signed, remote

        self.bg.run(work, self.apply_device)

    def apply_device(self, res) -> None:
        self._stop_dot_pulse()
        self.device, self.signed, self.remote = res
        d = self.device
        if d:
            # мягкий переход точки к зелёному «подключено»
            tween(self.dot, 260, lambda p: self.dot.configure(
                text_color=_mix(ACCENT, BADGE["ok"][1], p)))
            parts = [d.name or model_name(d.product_type), model_name(d.product_type)]
            if d.ios_version:
                parts.append(f"iOS {d.ios_version}")
            parts.append(tr("Обычный режим", "Normal mode") if d.mode == "Normal"
                         else tr(f"Режим {d.mode}", f"{d.mode} mode"))
            if d.battery_level is not None:
                parts.append(tr(f"заряд {d.battery_level}%", f"battery {d.battery_level}%"))
            self.strip_text.configure(text="   ·   ".join(parts))
            self.driver_bar.grid_remove()  # телефон виден — драйвер точно на месте
        else:
            self.dot.configure(text_color=MUTED)
            self.strip_text.configure(text=tr("Устройство не подключено", "No device connected"))
            self._check_driver()
        self.device_page.update_device(d)
        self.fw_page.on_device()

    def _check_driver(self) -> None:
        """На Windows проверить службу Apple и показать баннер, если драйвера нет."""
        from iflasher import drivers
        if not drivers.is_windows():
            return

        def done(status: str) -> None:
            if status == "missing":
                self.driver_bar.grid()
            else:
                self.driver_bar.grid_remove()

        self.bg.run(drivers.driver_status, done, lambda _e: None)

    def _install_driver(self) -> None:
        from iflasher import drivers
        drivers.open_store()

    def _restore_geometry(self) -> None:
        """Восстановить размер/положение окна с прошлого запуска (если влезает на экран)."""
        geo = self.cfg.get("win_geometry")
        if not geo or not isinstance(geo, str):
            return
        m = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", geo)
        if not m:
            return
        w, h = int(m.group(1)), int(m.group(2))
        x, y = int(m.group(3)), int(m.group(4))
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        except tk.TclError:
            return
        # не меньше минимума и чтобы заголовок окна оставался видимым на экране
        w, h = max(900, min(w, sw)), max(600, min(h, sh))
        if x < -40 or y < 0 or x > sw - 120 or y > sh - 80:
            self.geometry(f"{w}x{h}")  # положение «уехало» — только размер, по центру ОС
        else:
            self.geometry(f"{w}x{h}+{x}+{y}")

    def _save_geometry(self) -> None:
        try:
            if self.state() != "normal":   # не сохраняем свёрнутое/развёрнутое
                return
            self.cfg["win_geometry"] = self.geometry()
            save_config(self.cfg)
        except Exception:  # noqa: BLE001
            pass

    def on_close(self) -> None:
        if self.fw_page.busy and not messagebox.askyesno(
                tr("Выход", "Exit"),
                tr("Идёт прошивка или скачивание. Если закрыть сейчас, телефон может остаться в "
                   "режиме Recovery. Всё равно выйти?",
                   "Flashing or downloading is in progress. If you close now, the phone may stay in "
                   "Recovery mode. Exit anyway?"), icon="warning"):
            return
        self._save_geometry()
        self.destroy()


def run() -> int:
    App().mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())

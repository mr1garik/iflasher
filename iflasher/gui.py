"""Графический интерфейс: плотная раскладка в духе 3uTools — верхние вкладки,
панель устройства и таблицы. На CustomTkinter, лёгкий для слабых ПК."""
from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable, Optional

import customtkinter as ctk

from iflasher import __version__
from iflasher.battery import (REPAIR_GUIDE, REPLACEMENT_GUIDE, BatteryReport, Level, PairingState,
                              battery_profile, pairing_state)
from iflasher.ipsw import IpswError, IpswInfo, for_device, inspect_ipsw, scan_library
from iflasher.models import model_name
from iflasher.restore import (DFU_GUIDE, DeviceState, Mode, ProgressEvent, cached_firmwares, choose_cache_dir,
                              clear_cache, detect_device, enter_recovery, exit_recovery, is_cached, list_devices,
                              preflight, run_flash, run_multi_flash)
from iflasher.storage import human_size, library_warnings

CONFIG = Path.home() / ".iflasher.json"

ABOUT_TEXT = f"""\
iFlasher {__version__}

Утилита для обслуживания iPhone: прошивка iOS (обновление с сохранением данных и
восстановление со сбросом), прошивка нескольких телефонов сразу, Recovery/DFU,
диагностика и замена аккумулятора. Для Windows и Mac.

Прошивку выполняют открытые утилиты проекта libimobiledevice
(idevicerestore, irecovery).

iFlasher — независимый проект, не связан с Apple Inc.
iPhone и iOS — товарные знаки Apple Inc.

Другие проекты:
  • (укажите здесь названия и ссылки на ваши другие проекты)
"""

# ---------- оформление: простой чёрно-белый, (светлая тема, тёмная тема) ----------
BG = ("#FAFAFA", "#121212")
SIDEBAR = ("#FFFFFF", "#171717")
CARD = ("#FFFFFF", "#1C1C1C")
BORDER = ("#E4E4E7", "#2B2B2B")
TEXT = ("#111111", "#F2F2F2")
MUTED = ("#767680", "#9A9AA0")
ACCENT = ("#111111", "#F2F2F2")           # чёрный / белый — акцент
ACCENT_HOVER = ("#000000", "#E2E2E2")
ACCENT_TEXT = ("#FFFFFF", "#111111")
ACCENT_SOFT = ("#F0F0F2", "#262626")      # мягкий серый для выделения
DANGER = ("#C23B3B", "#E06A6A")
DANGER_SOFT = ("#F6E9E9", "#2C1E1E")
HOVER = ("#F0F0F2", "#242424")
STRIPE = ("#FAFAFA", "#1F1F1F")           # фон чётных строк таблицы

BADGE = {
    "ok": (("#EAF3EC", "#1B2A1F"), ("#3E7A4E", "#8FC79C")),
    "warn": (("#F5EEE1", "#2A2417"), ("#8A6B2E", "#D8BE8A")),
    "bad": (("#F6E9E9", "#2C1E1E"), ("#B4504F", "#E29A99")),
    "info": (("#F0F0F2", "#242424"), ("#767680", "#9A9AA0")),
    "accent": (ACCENT_SOFT, ACCENT),
}
LEVEL_BADGE = {Level.OK: "ok", Level.INFO: "info", Level.WARNING: "warn", Level.PROBLEM: "bad"}


def font(size: int = 13, bold: bool = False) -> ctk.CTkFont:
    return ctk.CTkFont(size=size, weight="bold" if bold else "normal")


def mono(size: int = 12) -> ctk.CTkFont:
    return ctk.CTkFont(family="Courier", size=size)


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


class Background:
    def __init__(self, root) -> None:
        self.root = root
        self.q: queue.Queue[Callable[[], None]] = queue.Queue()
        self._poll()

    def _poll(self) -> None:
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def ui(self, fn: Callable, *args) -> None:
        self.q.put(lambda: fn(*args))

    def run(self, work, done, fail=None) -> None:
        def target():
            try:
                result = work()
            except Exception as e:  # noqa: BLE001
                self.ui(fail or (lambda err: messagebox.showerror("Ошибка", str(err))), e)
            else:
                self.ui(done, result)

        threading.Thread(target=target, daemon=True).start()


# ---------- базовые элементы ----------

class Card(ctk.CTkFrame):
    def __init__(self, master, **kw) -> None:
        super().__init__(master, **{"fg_color": CARD, "corner_radius": 14, "border_width": 1,
                                    "border_color": BORDER, **kw})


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
    return ctk.CTkButton(master, text=text, command=command, height=42, corner_radius=11, font=font(12),
                         fg_color="transparent", border_width=1, border_color=BORDER,
                         hover_color=DANGER_SOFT if danger else HOVER,
                         text_color=DANGER if danger else TEXT, **kw)


def link_button(master, text, command):
    return ctk.CTkButton(master, text=text, command=command, height=28, corner_radius=6, font=font(12),
                         fg_color="transparent", hover_color=HOVER, text_color=MUTED, width=10)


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
        primary_button(self, "Понятно", self.destroy, width=140).pack(anchor="e", padx=20, pady=16)
        self.after(50, self.grab_set)


class PhoneIcon(ctk.CTkFrame):
    def __init__(self, master, size: int = 56) -> None:
        super().__init__(master, width=size, height=size, corner_radius=12, fg_color=ACCENT_SOFT)
        self.grid_propagate(False)
        self.body = ctk.CTkFrame(self, width=size // 2 - 2, height=int(size * 0.62), corner_radius=6,
                                 border_width=3, fg_color="transparent", border_color=ACCENT)
        self.body.place(relx=0.5, rely=0.5, anchor="center")

    def set_active(self, active: bool) -> None:
        self.configure(fg_color=ACCENT_SOFT if active else HOVER)
        self.body.configure(border_color=ACCENT if active else MUTED)


# Модели с кнопкой «Домой» (Touch ID) и с «Динамическим островом»; остальное — чёлка.
_HOME_BUTTON = {"iPhone9,1", "iPhone9,2", "iPhone9,3", "iPhone9,4",          # 7 / 7 Plus
                "iPhone10,1", "iPhone10,2", "iPhone10,4", "iPhone10,5",      # 8 / 8 Plus
                "iPhone12,8", "iPhone14,6"}                                   # SE 2 / SE 3
_DYNAMIC_ISLAND = {"iPhone15,2", "iPhone15,3",                               # 14 Pro / Pro Max
                   "iPhone15,4", "iPhone15,5",                               # 15 / 15 Plus
                   "iPhone16,1", "iPhone16,2",                               # 15 Pro / Pro Max
                   "iPhone17,1", "iPhone17,2", "iPhone17,3", "iPhone17,4", "iPhone17,5"}


def phone_face(product_type: Optional[str]) -> str:
    if product_type in _HOME_BUTTON:
        return "home"
    if product_type in _DYNAMIC_ISLAND:
        return "island"
    return "notch"


def _round_rect(c: tk.Canvas, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


class PhoneVisual(ctk.CTkCanvas):
    """Нарисованный силуэт iPhone, меняется под модель (Домой / чёлка / остров)."""

    def __init__(self, master, w: int = 132, h: int = 268) -> None:
        super().__init__(master, highlightthickness=0, bd=0)
        self.base_w, self.base_h = w, h
        self.product: Optional[str] = None
        self.title = ""
        self.connected = False

    def _scale(self) -> float:
        try:
            return ctk.ScalingTracker.get_widget_scaling(self)
        except Exception:
            return 1.0

    def render(self, product_type: Optional[str], title: str, connected: bool = True) -> None:
        self.product, self.title, self.connected = product_type, title or "", connected
        self.draw()

    def draw(self) -> None:
        i = 0 if ctk.get_appearance_mode() == "Light" else 1
        s = self._scale()
        W, H = int(self.base_w * s), int(self.base_h * s)
        c = self
        c.delete("all")
        c.configure(width=W, height=H, bg=ACCENT_SOFT[i])
        frame = TEXT[i] if self.connected else MUTED[i]
        screen = ("#F3F3F5", "#0E0E0E")[i]
        on_screen = TEXT[i] if self.connected else MUTED[i]
        m = int(3 * s)
        _round_rect(c, m, m, W - m, H - m, int(26 * s), fill=frame)                 # корпус
        pad = int(7 * s)
        _round_rect(c, m + pad, m + pad, W - m - pad, H - m - pad, int(20 * s), fill=screen)  # экран
        cx = W // 2
        face = phone_face(self.product)
        if face == "home":
            c.create_oval(cx - int(13 * s), H - int(26 * s), cx + int(13 * s), H - int(2 * s),
                          outline=frame, width=int(2 * s))
        elif face == "island":
            _round_rect(c, cx - int(22 * s), m + pad + int(10 * s), cx + int(22 * s), m + pad + int(24 * s),
                        int(7 * s), fill=frame)  # динамический остров
        else:
            _round_rect(c, cx - int(26 * s), m, cx + int(26 * s), m + pad + int(13 * s),
                        int(9 * s), fill=frame)  # чёлка
        name = model_name(self.product) if self.connected else "Нет устройства"
        c.create_text(cx, H // 2 - int(8 * s), text=name, fill=on_screen,
                      font=("", max(9, int(11 * s)), "bold"), width=W - int(30 * s), justify="center")
        if self.connected and self.title:
            c.create_text(cx, H // 2 + int(14 * s), text=self.title, fill=MUTED[i],
                          font=("", max(7, int(9 * s))), width=W - int(30 * s), justify="center")


class KVTable(Card):
    """Плотная таблица «параметр: значение» в две колонки пар — как в 3uTools."""

    def __init__(self, master, title: Optional[str] = None) -> None:
        super().__init__(master)
        self.grid_columnconfigure((1, 3), weight=1, uniform="v")
        self.row = 0
        if title:
            ctk.CTkLabel(self, text=title, font=font(13, True), text_color=TEXT, anchor="w").grid(
                row=0, column=0, columnspan=4, sticky="w", padx=14, pady=(12, 6))
            self.row = 1

    def set_rows(self, rows: list[tuple[str, str]]) -> None:
        for w in self.grid_slaves():
            if int(w.grid_info()["row"]) >= self.row:
                w.destroy()
        r = self.row
        for i, (label, value) in enumerate(rows):
            col = 0 if i % 2 == 0 else 2
            ctk.CTkLabel(self, text=label, font=font(12), text_color=MUTED, anchor="w").grid(
                row=r, column=col, sticky="w", padx=(14, 6), pady=3)
            ctk.CTkLabel(self, text=value, font=font(12, True), text_color=TEXT, anchor="w").grid(
                row=r, column=col + 1, sticky="w", padx=(0, 14), pady=3)
            if col == 2 or i == len(rows) - 1:
                r += 1


# ---------- страница «Устройство» (дашборд) ----------

class DevicePage(ctk.CTkFrame):
    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # левая панель устройства
        left = Card(self)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_columnconfigure(0, weight=1)
        hero = ctk.CTkFrame(left, fg_color=ACCENT_SOFT, corner_radius=12)
        hero.grid(row=0, column=0, sticky="ew", padx=10, pady=10)
        hero.grid_columnconfigure(0, weight=1)
        self.phone = PhoneVisual(hero)
        self.phone.grid(row=0, column=0, pady=(18, 10))
        self.name = ctk.CTkLabel(hero, text="—", font=font(18, True), text_color=TEXT)
        self.name.grid(row=1, column=0, padx=16)
        self.model = ctk.CTkLabel(hero, text="", font=font(12), text_color=MUTED)
        self.model.grid(row=2, column=0, padx=16, pady=(2, 10))
        self.badges = ctk.CTkFrame(hero, fg_color="transparent")
        self.badges.grid(row=3, column=0, pady=(0, 16))
        # полоса заполнения памяти
        self.storage = ctk.CTkFrame(left, fg_color="transparent")
        self.storage.grid(row=4, column=0, sticky="ew", padx=16, pady=(4, 8))
        self.storage.grid_columnconfigure(0, weight=1)
        self.storage_lbl = ctk.CTkLabel(self.storage, text="", font=font(11), text_color=MUTED, anchor="w")
        self.storage_lbl.grid(row=0, column=0, sticky="w")
        self.storage_bar = ctk.CTkProgressBar(self.storage, height=6, corner_radius=3, progress_color=ACCENT)
        self.storage_bar.set(0)
        self.storage_bar.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        self.storage_sub = ctk.CTkLabel(self.storage, text="", font=font(10), text_color=MUTED, anchor="w")
        self.storage_sub.grid(row=2, column=0, sticky="w", pady=(2, 0))
        self.storage.grid_remove()

        self.quick = ctk.CTkFrame(left, fg_color="transparent")
        self.quick.grid(row=5, column=0, sticky="ew", padx=14, pady=(6, 14))
        self.quick.grid_columnconfigure(0, weight=1)
        primary_button(self.quick, "Прошить", lambda: app.show_page("fw")).grid(row=0, column=0, sticky="ew", pady=3)
        secondary_button(self.quick, "Аккумулятор", lambda: app.show_page("battery")).grid(
            row=1, column=0, sticky="ew", pady=3)
        left.configure(width=280)
        left.grid_propagate(False)

        # правая плотная таблица
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        self.info = KVTable(right, "Информация об устройстве")
        self.info.grid(row=0, column=0, sticky="new")
        self.hint = ctk.CTkLabel(right, text="Подключите iPhone кабелем и нажмите «Обновить» вверху.",
                                 font=font(12), text_color=MUTED, anchor="w")
        self.hint.grid(row=1, column=0, sticky="w", pady=10)

    def update_device(self, d: Optional[DeviceState]) -> None:
        for w in self.badges.winfo_children():
            w.destroy()
        if not d:
            self.phone.render(None, "", connected=False)
            self.name.configure(text="Нет устройства")
            self.model.configure(text="")
            self.info.set_rows([])
            self.storage.grid_remove()
            self.hint.configure(text="iPhone не найден. Разблокируйте телефон, нажмите «Доверять». "
                                     "На Windows нужна программа Apple Devices или iTunes.")
            return
        self.phone.render(d.product_type, f"iOS {d.ios_version}" if d.ios_version else "", connected=True)
        self.name.configure(text=d.name or model_name(d.product_type))
        self.model.configure(text=model_name(d.product_type))
        Badge(self.badges, "Обычный режим" if d.mode == "Normal" else f"Режим {d.mode}",
              "ok" if d.mode == "Normal" else "warn").pack(side="left", padx=3)
        if d.battery_level is not None:
            Badge(self.badges, f"Заряд {d.battery_level}%", "ok" if d.battery_level >= 30 else "bad").pack(
                side="left", padx=3)
        self.hint.configure(text="")
        # полоса памяти
        if d.disk_capacity and d.disk_available is not None:
            used = d.disk_capacity - d.disk_available
            self.storage_bar.set(max(0.0, min(1.0, used / d.disk_capacity)))
            self.storage_lbl.configure(text="Память iPhone")
            self.storage_sub.configure(text=f"Занято {human_size(used)} · свободно {human_size(d.disk_available)} "
                                            f"из {human_size(d.disk_capacity)}")
            self.storage.grid()
        else:
            self.storage.grid_remove()
        disk = human_size(d.disk_capacity) if d.disk_capacity else "—"
        activation = {"Activated": "Активирован", "Unactivated": "Не активирован"}.get(d.activation, d.activation or "—")
        self.info.set_rows([
            ("Модель", model_name(d.product_type)),
            ("Идентификатор", d.product_type or "—"),
            ("Номер модели", d.model_number or "—"),
            ("iOS", d.ios_version or "—"),
            ("Сборка", d.build or "—"),
            ("Режим", d.mode),
            ("Активация", activation),
            ("Серийный номер", d.serial or "—"),
            ("ECID", d.ecid_hex or "—"),
            ("Регион", d.region or "—"),
            ("Накопитель", disk),
            ("Свободно", human_size(d.disk_available) if d.disk_available is not None else "—"),
            ("UDID", d.udid or "—"),
            ("Заряд", f"{d.battery_level}%" if d.battery_level is not None else "—"),
        ])


# ---------- страница «Прошивка» (таблица) ----------

TABLE_COLS = [("Версия", 90), ("Сборка", 90), ("Размер", 80), ("Модели", 0), ("Статус", 170)]


class FirmwarePage(ctk.CTkFrame):
    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.cfg = app.cfg
        self.library: list[IpswInfo] = []
        self.manual: list[IpswInfo] = []  # файлы, выбранные вручную (разовые)
        self.rows: list[ctk.CTkFrame] = []
        self.selected: Optional[IpswInfo] = None
        self.busy = False
        self.cancel_requested = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # ВЫДЕЛЕННЫЙ блок «Добавить прошивку» — сразу видно, куда добавлять файл
        add = ctk.CTkFrame(self, fg_color=ACCENT_SOFT, corner_radius=14, border_width=1, border_color=BORDER)
        add.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        add.grid_columnconfigure(1, weight=1)
        badge = ctk.CTkFrame(add, width=48, height=48, corner_radius=24, fg_color=ACCENT)
        badge.grid(row=0, column=0, rowspan=2, padx=(16, 14), pady=16)
        badge.grid_propagate(False)
        ctk.CTkLabel(badge, text="+", font=font(26, True), text_color=ACCENT_TEXT).place(relx=0.5, rely=0.46,
                                                                                          anchor="center")
        ctk.CTkLabel(add, text="Добавить прошивку", font=font(16, True), text_color=TEXT, anchor="w").grid(
            row=0, column=1, sticky="sw", pady=(16, 0))
        ctk.CTkLabel(add, text="Выберите свой файл .ipsw на компьютере или скачайте новейшую iOS для телефона.",
                     font=font(12), text_color=MUTED, anchor="w").grid(row=1, column=1, sticky="nw", pady=(2, 16))
        actions = ctk.CTkFrame(add, fg_color="transparent")
        actions.grid(row=0, column=2, rowspan=2, padx=16)
        primary_button(actions, "Выбрать файл .ipsw", self.open_file, width=180).pack(side="left", padx=4)
        secondary_button(actions, "Скачать новейшую", self.download_latest, width=170).pack(side="left", padx=4)

        # панель над таблицей
        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(bar, text="Доступные прошивки", font=font(15, True), text_color=TEXT).grid(
            row=0, column=0, sticky="w")
        self.folder_lbl = ctk.CTkLabel(bar, text="", font=font(11), text_color=MUTED, anchor="e")
        self.folder_lbl.grid(row=0, column=1, sticky="e", padx=8)
        link_button(bar, "Папка с прошивками", self.choose_folder).grid(row=0, column=2)
        link_button(bar, "Обновить список", self.scan).grid(row=0, column=3)

        # таблица
        table = Card(self)
        table.grid(row=2, column=0, sticky="nsew")
        table.grid_columnconfigure(0, weight=1)
        table.grid_rowconfigure(1, weight=1)
        header = ctk.CTkFrame(table, fg_color="transparent", height=30)
        header.grid(row=0, column=0, sticky="ew", padx=4, pady=(6, 0))
        for i, (title, w) in enumerate(TABLE_COLS):
            header.grid_columnconfigure(i, weight=1 if w == 0 else 0, minsize=w)
            ctk.CTkLabel(header, text=title, font=font(11, True), text_color=MUTED, anchor="w").grid(
                row=0, column=i, sticky="w", padx=10)
        self.banner = ctk.CTkLabel(table, text="", font=font(11), corner_radius=6, anchor="w", justify="left",
                                   fg_color=BADGE["warn"][0], text_color=BADGE["warn"][1], wraplength=680)
        self.list = ctk.CTkScrollableFrame(table, fg_color="transparent")
        self.list.grid(row=1, column=0, sticky="nsew", padx=4, pady=4)
        self.list.grid_columnconfigure(0, weight=1)

        # действия
        act = ctk.CTkFrame(self, fg_color="transparent")
        act.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        act.grid_columnconfigure(0, weight=1)
        self.update_btn = primary_button(act, "Обновить iOS — данные сохранятся", lambda: self.flash(Mode.UPDATE))
        self.update_btn.grid(row=0, column=0, sticky="ew")
        self.erase_btn = secondary_button(act, "Восстановить со сбросом", lambda: self.flash(Mode.ERASE),
                                          danger=True, width=210)
        self.erase_btn.grid(row=0, column=1, padx=(8, 0))
        row2 = ctk.CTkFrame(self, fg_color="transparent")
        row2.grid(row=4, column=0, sticky="ew", pady=(4, 0))
        link_button(row2, "Войти в Recovery", self.do_enter_recovery).pack(side="left")
        link_button(row2, "Выйти из Recovery", self.do_exit_recovery).pack(side="left")
        link_button(row2, "DFU", lambda: InfoDialog(self, "Режим DFU", DFU_GUIDE)).pack(side="left")
        self.fast_var = ctk.BooleanVar(value=bool(self.cfg.get("fast_mode", False)))
        ctk.CTkCheckBox(row2, text="Быстрый режим", variable=self.fast_var, command=self.toggle_fast,
                        font=font(12), checkbox_width=18, checkbox_height=18, corner_radius=4,
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT).pack(side="right")
        self.status = ctk.CTkLabel(self, text="", font=font(11), text_color=MUTED, anchor="w")
        self.status.grid(row=5, column=0, sticky="ew")

        # прогресс
        self.prog = Card(self)
        self.prog.grid_columnconfigure(0, weight=1)
        self.prog_title = ctk.CTkLabel(self.prog, text="", font=font(14, True), text_color=TEXT, anchor="w")
        self.prog_title.grid(row=0, column=0, sticky="w", padx=16, pady=(14, 0))
        self.prog_pct = ctk.CTkLabel(self.prog, text="", font=font(20, True), text_color=ACCENT)
        self.prog_pct.grid(row=0, column=1, rowspan=2, padx=16)
        self.prog_sub = ctk.CTkLabel(self.prog, text="", font=font(11), text_color=MUTED, anchor="w")
        self.prog_sub.grid(row=1, column=0, sticky="w", padx=16)
        self.prog_bar = ctk.CTkProgressBar(self.prog, height=8, corner_radius=4, progress_color=ACCENT)
        self.prog_bar.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=10)
        pb = ctk.CTkFrame(self.prog, fg_color="transparent")
        pb.grid(row=3, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 8))
        self.log_btn = link_button(pb, "Подробности ▾", self.toggle_log)
        self.log_btn.pack(side="left")
        self.cancel_btn = link_button(pb, "Отмена", self.request_cancel)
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
            self.folder_lbl.configure(text="папка не выбрана")
        else:
            self.folder_lbl.configure(text=folder if len(folder) <= 42 else "…" + folder[-41:])

    def show_banner(self, text: str) -> None:
        if text:
            self.banner.configure(text="  " + text.replace("\n", "\n  "))
            self.banner.grid(row=2, column=0, sticky="ew", padx=6, pady=(0, 6), ipady=6)
        else:
            self.banner.grid_remove()

    def write_log(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 2000:
            self.log.delete("1.0", "500.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def toggle_log(self) -> None:
        self.log_visible = not self.log_visible
        if self.log_visible:
            self.log.grid(row=4, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 14))
            self.log_btn.configure(text="Скрыть ▴")
        else:
            self.log.grid_remove()
            self.log_btn.configure(text="Подробности ▾")

    def set_busy(self, busy: bool, title: str = "") -> None:
        self.busy = busy
        self.cancel_requested = False
        self.update_btn.configure(state="disabled" if busy else "normal")
        self.erase_btn.configure(state="disabled" if busy else "normal")
        if busy:
            self.prog_title.configure(text=title)
            self.prog_sub.configure(text="")
            self.prog_pct.configure(text="")
            self.prog_bar.set(0)
            self.log.configure(state="normal")
            self.log.delete("1.0", "end")
            self.log.configure(state="disabled")
            self.prog.grid(row=6, column=0, sticky="ew", pady=(10, 0))
        else:
            self.prog.grid_remove()

    def request_cancel(self) -> None:
        if messagebox.askyesno("Отмена", "Прервать? Если запись уже началась, телефон останется в режиме "
                                         "Recovery и прошивку нужно будет повторить."):
            self.cancel_requested = True

    # --- устройство (обновляется из App) ---
    def on_device(self) -> None:
        self.render_list()

    @property
    def bg(self) -> Background:
        return self.app.bg

    # --- ручной выбор одного файла ---
    def open_file(self) -> None:
        path = filedialog.askopenfilename(title="Выберите файл прошивки", filetypes=[("Прошивка iOS", "*.ipsw")])
        if not path:
            return
        try:
            fw = inspect_ipsw(path)
        except IpswError as e:
            messagebox.showerror("Файл прошивки", str(e))
            return
        d = self.app.device
        if d and d.product_type and not fw.fits(d.product_type):
            if not messagebox.askyesno("Другая модель", f"Эта прошивка для {', '.join(fw.product_types)}, "
                    f"а подключён {d.product_type}. Всё равно добавить?"):
                return
        self.manual = [f for f in self.manual if f.path != fw.path] + [fw]
        self.render_list()
        for row in self.rows:
            if getattr(row, "fw", None) is fw:
                self.select_row(row, fw)
        self.status.configure(text=f"Добавлен файл: {fw.path.name} (iOS {fw.version})")

    # --- библиотека ---
    def choose_folder(self) -> None:
        folder = filedialog.askdirectory(title="Папка с прошивками .ipsw")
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
        self.status.configure(text="Поиск прошивок…")

        def work():
            items, errors = scan_library(folder)
            return items, errors, library_warnings(folder)

        def done(res):
            self.library, errors, warns = res
            self.show_banner("\n".join(warns + errors))
            self.status.configure(text=f"В папке прошивок: {len(self.library)}")
            self.render_list()

        self.bg.run(work, done, lambda e: (self.status.configure(text=""), self.show_banner(str(e))))

    def visible_firmwares(self) -> list[IpswInfo]:
        d = self.app.device
        if d and d.product_type:
            items = for_device(self.library, d.product_type)
        else:
            items = sorted(self.library, key=lambda i: i.version_tuple, reverse=True)
        # добавленные вручную файлы показываем всегда (даже если не из папки / другой модели)
        paths = {i.path for i in items}
        extra = [f for f in self.manual if f.path not in paths]
        return sorted(items + extra, key=lambda i: i.version_tuple, reverse=True)

    def render_list(self) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = []
        items = self.visible_firmwares()
        signed = self.app.signed
        if not items:
            empty = ctk.CTkFrame(self.list, fg_color="transparent")
            empty.grid(row=0, column=0, pady=30)
            ctk.CTkLabel(empty, text="Подходящих прошивок нет", font=font(14, True), text_color=TEXT).pack()
            hint = ("Выберите папку с .ipsw (можно на внешнем диске)."
                    if not self.cfg.get("library") else "Скачайте новейшую iOS для этого iPhone.")
            ctk.CTkLabel(empty, text=hint, font=font(12), text_color=MUTED).pack(pady=(4, 12))
            (primary_button(empty, "Выбрать папку", self.choose_folder, width=180)
             if not self.cfg.get("library") else
             primary_button(empty, "Скачать новейшую", self.download_latest, width=200)).pack()
            self.selected = None
            return
        newest = next((f for f in items if signed and f.build in signed), None)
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
        cells = [f"iOS {fw.version}", fw.build, human_size(fw.size), models_text, ""]
        for i, (text, (_, w)) in enumerate(zip(cells, TABLE_COLS)):
            row.grid_columnconfigure(i, weight=1 if w == 0 else 0, minsize=w)
            if i == 4:
                status = ctk.CTkFrame(row, fg_color="transparent")
                status.grid(row=0, column=4, sticky="w", padx=8)
                if is_cached(fw):
                    Badge(status, "⚡", "ok").pack(side="left", padx=1)
                if newest:
                    Badge(status, "Новейшая", "accent").pack(side="left", padx=1)
                if signed is None:
                    Badge(status, "подпись ?", "info").pack(side="left", padx=1)
                elif signed:
                    Badge(status, "✓ можно", "ok").pack(side="left", padx=1)
                else:
                    Badge(status, "не подписана", "bad").pack(side="left", padx=1)
            else:
                bold = i == 0
                ctk.CTkLabel(row, text=text, font=font(12, bold), text_color=TEXT if bold else MUTED,
                             anchor="w").grid(row=0, column=i, sticky="w", padx=10, pady=8)
        for w in [row, *row.winfo_children()]:
            w.bind("<Button-1>", lambda _e, r=row, f=fw: self.select_row(r, f))
        return row

    def select_row(self, row: ctk.CTkFrame, fw: IpswInfo) -> None:
        for i, r in enumerate(self.rows):
            base = STRIPE if i % 2 else CARD
            r.configure(fg_color=ACCENT_SOFT if r is row else base,
                        border_width=1 if r is row else 0, border_color=ACCENT)
        self.selected = fw

    # --- скачивание ---
    def download_latest(self) -> None:
        if self.busy:
            return
        d = self.app.device
        if not d or not d.product_type:
            messagebox.showinfo("Скачать", "Сначала подключите iPhone.")
            return
        folder = self.cfg.get("library", "")
        if not folder:
            messagebox.showinfo("Скачать", "Сначала выберите папку для прошивок.")
            return
        warns = library_warnings(folder, need_write=True)
        if warns:
            messagebox.showerror("Папка", "\n".join(warns))
            return
        from iflasher.catalog import latest_signed

        fw = latest_signed(self.app.remote)
        if not fw:
            messagebox.showerror("Скачать", "Нет данных о прошивках. Проверьте интернет.")
            return
        if any(i.build == fw.build and i.fits(d.product_type) for i in self.library):
            messagebox.showinfo("Скачать", f"iOS {fw.version} уже есть в папке.")
            return
        dest = Path(folder) / fw.file_name
        if not messagebox.askyesno("Скачать", f"Скачать iOS {fw.version} ({human_size(fw.size)})?\n\nВ папку: {folder}"):
            return
        self.set_busy(True, f"Скачивание iOS {fw.version}")
        from iflasher.download import download, verify

        def prog(what):
            return lambda done, total: self.bg.ui(self._show_bytes, what, done, total)

        def work():
            path = download(fw.url, dest, fw.size, prog("Скачано"), lambda: self.cancel_requested)
            self.bg.ui(self.prog_title.configure, {"text": "Проверка файла"})
            ok = verify(path, fw.sha1, fw.sha256, prog("Проверено"), lambda: self.cancel_requested)
            if ok is False:
                path.unlink(missing_ok=True)
                raise RuntimeError("Файл скачался с ошибкой и удалён. Скачайте снова.")
            return path

        def done(path):
            self.set_busy(False)
            self.status.configure(text=f"Скачано: {path.name}")
            self.scan()

        def fail(e):
            self.set_busy(False)
            messagebox.showerror("Скачивание", str(e) or "Отменено. Часть сохранена — можно продолжить.")

        self.bg.run(work, done, fail)

    def _show_bytes(self, what: str, done: int, total: int) -> None:
        if total:
            self.prog_bar.set(done / total)
            self.prog_pct.configure(text=f"{done * 100 // total}%")
            self.prog_sub.configure(text=f"{what} {human_size(done)} из {human_size(total)}")

    # --- прошивка ---
    def flash(self, mode: Mode) -> None:
        if self.busy:
            return
        d = self.app.device
        if not d:
            messagebox.showinfo("Прошивка", "Сначала подключите iPhone.")
            return
        fw = self.selected
        if not fw:
            messagebox.showinfo("Прошивка", "Нет подходящей прошивки. Скачайте новейшую.")
            return
        cache = choose_cache_dir(fw)
        check = preflight(d, fw, mode, cache, self.app.signed)
        if not check.ok:
            messagebox.showerror("Нельзя начать", "\n\n".join(check.errors))
            return
        title = "Обновление iOS" if mode is Mode.UPDATE else "Восстановление со сбросом"
        text = f"{title} до iOS {fw.version}.\n\n" + "\n\n".join(check.warnings) + \
               "\n\nНе отключайте телефон и не выключайте компьютер до конца. Начать?"
        if not messagebox.askyesno(title, text, icon="warning"):
            return
        if mode is Mode.ERASE and not messagebox.askyesno("Подтверждение", "Точно стереть ВСЕ данные?",
                                                          icon="warning"):
            return
        self.set_busy(True, f"{title} до iOS {fw.version}")
        self.prog_sub.configure(text="Обычно занимает 10–30 минут")
        keep = self.fast_var.get()

        def work():
            run_flash(fw, mode, d, lambda ev: self.bg.ui(self._show_flash, ev),
                      lambda line: self.bg.ui(self.write_log, line), cache, lambda: self.cancel_requested,
                      keep_cache=keep)

        def done(_):
            self.set_busy(False)
            self.status.configure(text="Готово! Телефон перезагружается.")
            self.render_list()
            messagebox.showinfo("Готово", "Прошивка завершена. Дождитесь включения телефона.")

        def fail(e):
            self.set_busy(False)
            self.status.configure(text="Прошивка завершилась с ошибкой")
            messagebox.showerror("Ошибка", str(e))

        self.bg.run(work, done, fail)

    def _show_flash(self, ev: ProgressEvent) -> None:
        self.prog_bar.set(ev.overall)
        self.prog_pct.configure(text=f"{ev.overall * 100:.0f}%")
        self.prog_sub.configure(text=f"{ev.step_name} — {ev.step_fraction * 100:.0f}%")

    def toggle_fast(self) -> None:
        on = self.fast_var.get()
        self.cfg["fast_mode"] = on
        save_config(self.cfg)
        if on:
            messagebox.showinfo("Быстрый режим", "Распакованная прошивка будет сохраняться, чтобы повторная "
                "прошивка той же версии шла без распаковки. Занимает несколько ГБ на диске.")
        else:
            items = cached_firmwares()
            total = sum(s for _, s in items)
            if items and messagebox.askyesno("Очистить кэш", f"Удалить распакованные прошивки и освободить "
                                                            f"{human_size(total)}?"):
                clear_cache()
                self.render_list()

    def do_enter_recovery(self) -> None:
        if messagebox.askyesno("Recovery", "Перевести телефон в режим Recovery?"):
            self.bg.run(enter_recovery, lambda _: self.status.configure(text="Телефон переходит в Recovery…"))

    def do_exit_recovery(self) -> None:
        self.bg.run(exit_recovery, lambda _: self.status.configure(text="Телефон перезагружается…"))


# ---------- страница «Аккумулятор» (плотная) ----------

class BatteryPage(ctk.CTkFrame):
    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.bg = app.bg
        self.last_report: Optional[BatteryReport] = None
        self.last_ioreg: dict = {}
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text="Аккумулятор", font=font(15, True), text_color=TEXT).grid(row=0, column=0, sticky="w")
        self.verdict = Badge(bar, "не проверено", "info")
        self.verdict.grid(row=0, column=1, padx=8)
        link_button(bar, "Сообщение об АКБ", lambda: InfoDialog(self, "Сообщение об аккумуляторе",
                                                                REPAIR_GUIDE)).grid(row=0, column=2)
        self.check_btn = primary_button(bar, "Проверить", self.refresh, width=130)
        self.check_btn.grid(row=0, column=3, padx=(8, 0))

        self.table = KVTable(self, "Показатели")
        self.table.grid(row=1, column=0, sticky="ew")

        # блок замены
        repl = Card(self)
        repl.grid(row=2, column=0, sticky="ew", pady=10)
        repl.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(repl, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 0))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(head, text="Замена батареи", font=font(13, True), text_color=TEXT, anchor="w").grid(
            row=0, column=0, sticky="w")
        self.pairing_badge = Badge(head, "", "info")
        ctk.CTkLabel(repl, anchor="w", justify="left", font=font(11), text_color=MUTED, wraplength=680,
                     text="Серийный номер и циклы хранятся в чипе батареи, а не в iOS. По USB их не переписать — "
                          "это делает программатор. Сохраните данные старой батареи ДО замены.").grid(
            row=1, column=0, sticky="ew", padx=14, pady=(2, 8))
        btns = ctk.CTkFrame(repl, fg_color="transparent")
        btns.grid(row=2, column=0, sticky="w", padx=10, pady=(0, 10))
        secondary_button(btns, "Сохранить данные старой батареи", self.save_profile, width=270).pack(
            side="left", padx=4)
        link_button(btns, "Инструкция по замене",
                    lambda: InfoDialog(self, "Замена батареи", REPLACEMENT_GUIDE)).pack(side="left", padx=4)

        self.findings = ctk.CTkScrollableFrame(self, fg_color="transparent", label_text="")
        self.findings.grid(row=3, column=0, sticky="nsew")
        self.findings.grid_columnconfigure(0, weight=1)

    def refresh(self) -> None:
        from iflasher.device import read_battery_report

        self.check_btn.configure(state="disabled", text="Читаем…")

        def done(res):
            self.check_btn.configure(state="normal", text="Проверить")
            self.last_report, self.last_ioreg = res
            self.show(res[0])

        def fail(e):
            self.check_btn.configure(state="normal", text="Проверить")
            messagebox.showerror("Аккумулятор", str(e))

        self.bg.run(read_battery_report, done, fail)

    def save_profile(self) -> None:
        if not self.last_report:
            messagebox.showinfo("Данные батареи", "Сначала нажмите «Проверить».")
            return
        default = f"battery-{self.last_report.battery_serial or 'unknown'}.json"
        path = filedialog.asksaveasfilename(title="Сохранить данные старой батареи", defaultextension=".json",
                                            initialfile=default, filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            Path(path).write_text(json.dumps(battery_profile(self.last_ioreg, self.last_report),
                                             ensure_ascii=False, indent=2, default=repr), encoding="utf-8")
        except OSError as e:
            messagebox.showerror("Данные батареи", str(e))
            return
        messagebox.showinfo("Готово", f"Данные сохранены:\n{path}\n\nПередайте файл в программатор при записи "
                                      "новой батареи.")

    def show(self, r: BatteryReport) -> None:
        worst = max((f.level for f in r.findings),
                    key=[Level.OK, Level.INFO, Level.WARNING, Level.PROBLEM].index, default=Level.INFO)
        verdict = {Level.OK: ("Аккумулятор в порядке", "ok"), Level.INFO: ("Проверено", "info"),
                   Level.WARNING: ("Обратите внимание", "warn"), Level.PROBLEM: ("Найдены проблемы", "bad")}[worst]
        self.verdict.set(*verdict)

        def f(v, s=""):
            return "—" if v is None else (("да" if v else "нет") if isinstance(v, bool) else f"{v}{s}")

        state = pairing_state(r)
        pairing_text = {PairingState.PAIRED: "привязана", PairingState.UNKNOWN_PART: "Неизвестная деталь",
                        PairingState.UNCERTAIN: "не определено"}[state]
        self.table.set_rows([
            ("Здоровье", f(r.health_percent, "%")),
            ("Циклы зарядки", f(r.cycle_count)),
            ("Заводская ёмкость", f(r.design_capacity, " мА·ч")),
            ("Фактическая ёмкость", f(r.full_charge_capacity, " мА·ч")),
            ("Текущий заряд", f(r.level_percent, "%")),
            ("Температура", f(r.temperature_c, " °C")),
            ("Напряжение", f(r.voltage_mv, " мВ")),
            ("Заряжается", f(r.is_charging)),
            ("Серийный номер АКБ", f(r.battery_serial)),
            ("Привязка", pairing_text),
        ])
        badge = {PairingState.PAIRED: ("Батарея привязана", "ok"),
                 PairingState.UNKNOWN_PART: ("Неизвестная деталь", "bad"),
                 PairingState.UNCERTAIN: ("Привязка не определена", "info")}[state]
        self.pairing_badge.set(*badge)
        self.pairing_badge.grid(row=0, column=1, sticky="e")

        for w in self.findings.winfo_children():
            w.destroy()
        for i, fnd in enumerate(r.findings):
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
    def __init__(self, master, dev: DeviceState) -> None:
        super().__init__(master, corner_radius=10)
        self.dev = dev
        self.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(self, text=model_name(dev.product_type), font=font(13, True), text_color=TEXT,
                     width=150, anchor="w").grid(row=0, column=0, rowspan=2, padx=14, pady=10, sticky="w")
        self.status = ctk.CTkLabel(self, text="Готов", font=font(11), text_color=MUTED, anchor="w")
        self.status.grid(row=0, column=1, sticky="w", pady=(10, 0))
        self.bar = ctk.CTkProgressBar(self, height=6, corner_radius=3, progress_color=ACCENT)
        self.bar.set(0)
        self.bar.grid(row=1, column=1, sticky="ew", padx=(0, 14), pady=(2, 10))
        self.badge = Badge(self, dev.ecid_hex or "—", "info")
        self.badge.grid(row=0, column=2, rowspan=2, padx=14)

    def on(self, kind: str, data) -> None:
        if kind == "progress":
            self.bar.set(data.overall)
            self.status.configure(text=f"{data.step_name} — {data.overall * 100:.0f}%", text_color=TEXT)
        elif kind == "log":
            pass
        elif kind == "done":
            self.bar.set(1.0)
            self.status.configure(text="Готово", text_color=BADGE["ok"][1])
            self.badge.set("✓ готово", "ok")
        elif kind == "error":
            self.status.configure(text=str(data), text_color=BADGE["bad"][1])
            self.badge.set("ошибка", "bad")
        elif kind == "skip":
            self.status.configure(text=str(data), text_color=MUTED)
            self.badge.set("пропущен", "warn")


class MultiPage(ctk.CTkFrame):
    def __init__(self, master, app: "App") -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.bg = app.bg
        self.devices: list[DeviceState] = []
        self.rows: dict[int, MultiRow] = {}
        self.busy = False
        self.cancel_requested = False
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text="Несколько телефонов сразу", font=font(15, True), text_color=TEXT).grid(
            row=0, column=0, sticky="w")
        ctk.CTkLabel(bar, text="Одновременно:", font=font(11), text_color=MUTED).grid(row=0, column=1, padx=(8, 4))
        self.parallel = ctk.CTkOptionMenu(bar, values=["1", "2", "3", "4"], width=60, font=font(12),
                                          fg_color=CARD, button_color=CARD, text_color=TEXT,
                                          dropdown_fg_color=CARD, dropdown_text_color=TEXT)
        self.parallel.set("2")
        self.parallel.grid(row=0, column=2)
        secondary_button(bar, "Найти телефоны", self.refresh, width=140).grid(row=0, column=3, padx=(8, 0))

        self.info = ctk.CTkLabel(self, text="", font=font(12), text_color=MUTED, anchor="w", justify="left",
                                 wraplength=760)
        self.info.grid(row=1, column=0, sticky="ew", pady=(0, 6))

        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.grid(row=2, column=0, sticky="nsew")
        self.list.grid_columnconfigure(0, weight=1)

        act = ctk.CTkFrame(self, fg_color="transparent")
        act.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        act.grid_columnconfigure(0, weight=1)
        self.flash_btn = primary_button(act, "Прошить все", lambda: self.flash(Mode.UPDATE))
        self.flash_btn.grid(row=0, column=0, sticky="ew")
        self.erase_btn = secondary_button(act, "Восстановить все со сбросом", lambda: self.flash(Mode.ERASE),
                                          danger=True, width=240)
        self.erase_btn.grid(row=0, column=1, padx=(8, 0))
        self.cancel_btn = link_button(self, "Отмена", self.request_cancel)
        self.cancel_btn.grid(row=4, column=0, sticky="e", pady=(4, 0))
        self.cancel_btn.grid_remove()

    def on_show(self) -> None:
        if not self.devices and not self.busy:
            self.refresh()
        self.update_info()

    def refresh(self) -> None:
        self.info.configure(text="Поиск подключённых телефонов…")
        self.bg.run(list_devices, self.show_devices)

    def show_devices(self, devs: list[DeviceState]) -> None:
        self.devices = devs
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = {}
        for i, d in enumerate(devs):
            row = MultiRow(self.list, d)
            row.grid(row=i, column=0, sticky="ew", pady=3)
            if d.ecid:
                self.rows[d.ecid] = row
        self.update_info()

    def update_info(self) -> None:
        n = len(self.devices)
        fw = self.app.fw_page.selected
        self.flash_btn.configure(text=f"Прошить все ({n})" if n else "Прошить все")
        if n == 0:
            self.info.configure(text="Телефоны не найдены. Подключите несколько iPhone (лучше через USB-хаб "
                                     "с питанием, разблокированные, с ответом «Доверять») и нажмите «Найти телефоны».")
        elif not fw:
            self.info.configure(text=f"Найдено телефонов: {n}. Сначала выберите прошивку на вкладке «Прошивка» — "
                                     "она будет установлена на все подходящие телефоны.")
        else:
            self.info.configure(text=f"Найдено телефонов: {n}. Будет установлена iOS {fw.version} на все, "
                                     "кому она подходит. Первый телефон распакует прошивку, остальные — быстрее.")

    def request_cancel(self) -> None:
        if messagebox.askyesno("Отмена", "Прервать? Телефоны, где запись уже началась, останутся в Recovery."):
            self.cancel_requested = True

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.cancel_requested = False
        state = "disabled" if busy else "normal"
        self.flash_btn.configure(state=state)
        self.erase_btn.configure(state=state)
        if busy:
            self.cancel_btn.grid()
        else:
            self.cancel_btn.grid_remove()

    def flash(self, mode: Mode) -> None:
        if self.busy:
            return
        fw = self.app.fw_page.selected
        if not fw:
            messagebox.showinfo("Несколько", "Сначала выберите прошивку на вкладке «Прошивка».")
            self.app.show_page("fw")
            return
        if not self.devices:
            messagebox.showinfo("Несколько", "Телефоны не найдены. Нажмите «Найти телефоны».")
            return
        fit = [d for d in self.devices if not (d.product_type and not fw.fits(d.product_type)) and d.ecid]
        if not fit:
            messagebox.showerror("Несколько", f"Прошивка iOS {fw.version} не подходит ни одному из подключённых.")
            return
        signed = self.app.signed
        if signed is not None and fw.build not in signed:
            messagebox.showerror("Несколько", f"Apple больше не подписывает iOS {fw.version} — установить нельзя.")
            return
        word = "Обновление" if mode is Mode.UPDATE else "ВОССТАНОВЛЕНИЕ СО СБРОСОМ"
        text = (f"{word} до iOS {fw.version} на {len(fit)} телефон(ах) сразу.\n\n"
                + ("ВСЕ ДАННЫЕ на этих телефонах будут удалены.\n\n" if mode is Mode.ERASE else "")
                + "Не отключайте телефоны и компьютер до конца. Начать?")
        if not messagebox.askyesno(word, text, icon="warning"):
            return
        if mode is Mode.ERASE and not messagebox.askyesno("Подтверждение",
                                                          f"Точно стереть ВСЕ данные на {len(fit)} телефонах?",
                                                          icon="warning"):
            return
        self.set_busy(True)
        for row in self.rows.values():
            row.bar.set(0)
            row.status.configure(text="Ожидание…", text_color=MUTED)
        devices = list(self.devices)
        parallel = int(self.parallel.get())

        def on_event(ecid, kind, data):
            self.bg.ui(self._event, ecid, kind, data)

        def work():
            run_multi_flash(fw, mode, devices, on_event, max_parallel=parallel,
                            should_cancel=lambda: self.cancel_requested)

        def done(_):
            self.set_busy(False)
            ok = sum(1 for r in self.rows.values() if "готово" in r.badge.cget("text"))
            messagebox.showinfo("Готово", f"Прошивка завершена. Успешно: {ok} из {len(self.rows)}.")

        self.bg.run(work, done, lambda e: (self.set_busy(False), messagebox.showerror("Ошибка", str(e))))

    def _event(self, ecid, kind, data) -> None:
        row = self.rows.get(ecid)
        if row:
            row.on(kind, data)


# ---------- окно ----------

class App(ctk.CTk):
    TABS = [("device", "Устройство"), ("fw", "Прошивка"), ("multi", "Несколько"), ("battery", "Аккумулятор")]

    def __init__(self) -> None:
        super().__init__(fg_color=BG)
        self.cfg = load_config()
        ctk.set_appearance_mode({"light": "light", "dark": "dark"}.get(self.cfg.get("theme"), "system"))
        self.title("iFlasher")
        self.geometry("1040x700")
        self.minsize(900, 600)
        self.bg = Background(self)
        self.device: Optional[DeviceState] = None
        self.signed: Optional[set[str]] = None
        self.remote: list = []
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # верхняя панель: логотип + вкладки + тема
        top = ctk.CTkFrame(self, fg_color=SIDEBAR, corner_radius=0, height=52)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_propagate(False)
        ctk.CTkLabel(top, text="iFlasher", font=font(17, True), text_color=TEXT).pack(side="left", padx=(20, 6))
        ctk.CTkLabel(top, text=f"v{__version__}", font=font(10), text_color=MUTED).pack(side="left", padx=(0, 20))
        self.nav = {}
        for key, label in self.TABS:
            b = ctk.CTkButton(top, text=label, height=34, corner_radius=8, font=font(13),
                              fg_color="transparent", hover_color=HOVER, text_color=TEXT,
                              command=lambda k=key: self.show_page(k), width=10)
            b.pack(side="left", padx=2, pady=9)
            self.nav[key] = b
        theme = ctk.CTkSegmentedButton(top, values=["Авто", "Светлая", "Тёмная"], command=self.set_theme,
                                       font=font(11), fg_color=BORDER, unselected_color=BORDER, text_color=TEXT,
                                       selected_color=CARD, selected_hover_color=CARD, height=30)
        theme.set({"light": "Светлая", "dark": "Тёмная"}.get(self.cfg.get("theme"), "Авто"))
        theme.pack(side="right", padx=16)
        link_button(top, "О программе", lambda: InfoDialog(self, "О программе", ABOUT_TEXT)).pack(
            side="right", padx=(0, 4))

        # полоса устройства (видна всегда)
        strip = ctk.CTkFrame(self, fg_color=CARD, corner_radius=0, height=44, border_width=0)
        strip.grid(row=1, column=0, sticky="ew")
        strip.grid_propagate(False)
        self.dot = ctk.CTkLabel(strip, text="●", font=font(14), text_color=MUTED)
        self.dot.pack(side="left", padx=(20, 8))
        self.strip_text = ctk.CTkLabel(strip, text="Поиск устройства…", font=font(12), text_color=TEXT)
        self.strip_text.pack(side="left")
        secondary_button(strip, "Обновить", self.refresh_device, width=110).pack(side="right", padx=16, pady=6)

        # контент
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.grid(row=2, column=0, sticky="nsew", padx=20, pady=16)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)
        self.device_page = DevicePage(content, self)
        self.fw_page = FirmwarePage(content, self)
        self.multi_page = MultiPage(content, self)
        self.battery_page = BatteryPage(content, self)
        self.pages = {"device": self.device_page, "fw": self.fw_page, "multi": self.multi_page,
                      "battery": self.battery_page}
        for p in self.pages.values():
            p.grid(row=0, column=0, sticky="nsew")

        self.show_page("device")
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(500, self.refresh_device)

    def show_page(self, key: str) -> None:
        self.pages[key].tkraise()
        if key == "multi":
            self.multi_page.on_show()
        for k, b in self.nav.items():
            active = k == key
            b.configure(fg_color=ACCENT_SOFT if active else "transparent", font=font(13, active),
                        text_color=ACCENT if active else TEXT)

    def set_theme(self, value: str) -> None:
        mode = {"Светлая": "light", "Тёмная": "dark"}.get(value, "system")
        ctk.set_appearance_mode(mode)
        self.cfg["theme"] = mode
        save_config(self.cfg)
        self.after(50, self.device_page.phone.draw)  # перерисовать телефон под новую тему

    def refresh_device(self) -> None:
        self.strip_text.configure(text="Поиск устройства…")
        self.dot.configure(text_color=MUTED)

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
        self.device, self.signed, self.remote = res
        d = self.device
        if d:
            self.dot.configure(text_color=BADGE["ok"][1])
            parts = [d.name or model_name(d.product_type), model_name(d.product_type)]
            if d.ios_version:
                parts.append(f"iOS {d.ios_version}")
            parts.append("Обычный режим" if d.mode == "Normal" else f"Режим {d.mode}")
            if d.battery_level is not None:
                parts.append(f"заряд {d.battery_level}%")
            self.strip_text.configure(text="   ·   ".join(parts))
        else:
            self.dot.configure(text_color=MUTED)
            self.strip_text.configure(text="Устройство не подключено")
        self.device_page.update_device(d)
        self.fw_page.on_device()

    def on_close(self) -> None:
        if self.fw_page.busy and not messagebox.askyesno(
                "Выход", "Идёт прошивка или скачивание. Если закрыть сейчас, телефон может остаться в "
                         "режиме Recovery. Всё равно выйти?", icon="warning"):
            return
        self.destroy()


def run() -> int:
    App().mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())

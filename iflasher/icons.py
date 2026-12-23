"""Отрисовка линейных иконок в сглаженный PNG через Pillow.

Canvas в Tk не сглаживает линии, поэтому мелкие значки «мылятся». Здесь мы
рисуем тот же глиф в изображение с большим разрешением и уменьшаем с
интерполяцией — получается чётко на любом экране. Если Pillow недоступен,
gui.py откатывается на рисование примитивами Canvas.
"""
from __future__ import annotations

import math
from typing import Optional, Tuple

try:
    from PIL import Image, ImageDraw
    HAVE_PIL = True
except Exception:  # noqa: BLE001
    HAVE_PIL = False

_SS = 4  # внутреннее увеличение для сглаживания
_cache: dict = {}


def hex_to_rgb(h: str) -> Tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _cap_line(d, pts, col, w):
    """Линия с круглыми концами и стыками."""
    if len(pts) >= 4:
        d.line(pts, fill=col, width=w, joint="curve")
    r = w / 2
    for i in range(0, len(pts), 2):
        x, y = pts[i], pts[i + 1]
        d.ellipse([x - r, y - r, x + r, y + r], fill=col)


def render(name: str, size: int, hex_color: str) -> Optional["Image.Image"]:
    """Вернуть RGBA-изображение глифа `name` размером 2×size (для чёткости на
    HiDPI), окрашенное в hex_color, или None если Pillow нет / имя неизвестно."""
    if not HAVE_PIL:
        return None
    key = (name, size, hex_color)
    if key in _cache:
        return _cache[key]
    col = hex_to_rgb(hex_color) + (255,)
    R = max(16, size * 2)          # итоговое разрешение
    S = R * _SS                    # холст с запасом
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = max(_SS * 2, int(round(S * 0.085)))

    def L(*f):
        _cap_line(d, [S * v for v in f], col, w)

    def OVAL(x1, y1, x2, y2):
        d.ellipse([S * x1, S * y1, S * x2, S * y2], outline=col, width=w)

    def FOVAL(x1, y1, x2, y2):
        d.ellipse([S * x1, S * y1, S * x2, S * y2], fill=col)

    def FRECT(x1, y1, x2, y2):
        d.rectangle([S * x1, S * y1, S * x2, S * y2], fill=col)

    def RR(x1, y1, x2, y2, r):
        d.rounded_rectangle([S * x1, S * y1, S * x2, S * y2], radius=S * r, outline=col, width=w)

    def ARC(x1, y1, x2, y2, a0, a1):
        d.arc([S * x1, S * y1, S * x2, S * y2], a0, a1, fill=col, width=w)

    if name == "phone":
        RR(0.31, 0.12, 0.69, 0.88, 0.12)
        L(0.44, 0.78, 0.56, 0.78)
    elif name == "download":
        L(0.5, 0.17, 0.5, 0.60)
        L(0.33, 0.44, 0.5, 0.61, 0.67, 0.44)
        L(0.26, 0.82, 0.74, 0.82)
    elif name == "layers":
        L(0.5, 0.15, 0.86, 0.40, 0.5, 0.56, 0.14, 0.40, 0.5, 0.15)
        L(0.16, 0.58, 0.5, 0.74, 0.84, 0.58)
        L(0.16, 0.74, 0.5, 0.90, 0.84, 0.74)
    elif name == "battery":
        RR(0.10, 0.33, 0.78, 0.67, 0.08)
        d.rounded_rectangle([S * 0.80, S * 0.43, S * 0.90, S * 0.57], radius=S * 0.03, fill=col)
        d.rounded_rectangle([S * 0.17, S * 0.40, S * 0.52, S * 0.60], radius=S * 0.03, fill=col)
    elif name == "refresh":
        ARC(0.16, 0.16, 0.84, 0.84, 300, 240)
        ex, ey = 0.74, 0.22
        L(ex - 0.14, ey, ex, ey - 0.02, ex + 0.02, ey + 0.14)
    elif name == "info":
        OVAL(0.14, 0.14, 0.86, 0.86)
        FOVAL(0.44, 0.27, 0.56, 0.39)
        L(0.5, 0.46, 0.5, 0.70)
    elif name == "arrow":
        L(0.18, 0.5, 0.82, 0.5)
        L(0.58, 0.32, 0.82, 0.5, 0.58, 0.68)
    elif name == "plus":
        L(0.5, 0.2, 0.5, 0.8)
        L(0.2, 0.5, 0.8, 0.5)
    elif name == "chip":
        RR(0.30, 0.30, 0.70, 0.70, 0.06)
        FRECT(0.43, 0.43, 0.57, 0.57)
        for t in (0.40, 0.50, 0.60):
            L(t, 0.18, t, 0.30)
            L(t, 0.70, t, 0.82)
            L(0.18, t, 0.30, t)
            L(0.70, t, 0.82, t)
    elif name == "disk":
        RR(0.20, 0.30, 0.80, 0.70, 0.08)
        L(0.30, 0.45, 0.70, 0.45)
        L(0.30, 0.57, 0.60, 0.57)
        FOVAL(0.64, 0.53, 0.72, 0.61)
    elif name == "check":
        OVAL(0.14, 0.14, 0.86, 0.86)
        L(0.33, 0.52, 0.45, 0.64, 0.68, 0.38)
    elif name == "health":
        RR(0.26, 0.26, 0.74, 0.74, 0.10)
        FRECT(0.46, 0.36, 0.54, 0.64)
        FRECT(0.36, 0.46, 0.64, 0.54)
    elif name == "thermo":
        RR(0.43, 0.16, 0.57, 0.58, 0.07)
        OVAL(0.37, 0.54, 0.63, 0.80)
        FOVAL(0.42, 0.59, 0.58, 0.75)
        FRECT(0.47, 0.34, 0.53, 0.66)
    elif name == "lock":
        ARC(0.34, 0.24, 0.66, 0.56, 180, 360)
        RR(0.28, 0.46, 0.72, 0.80, 0.08)
        FOVAL(0.46, 0.57, 0.54, 0.65)
    elif name == "sun":
        OVAL(0.39, 0.39, 0.61, 0.61)
        for k in range(8):
            a = math.pi * 2 * k / 8
            x1, y1 = 0.5 + math.cos(a) * 0.30, 0.5 + math.sin(a) * 0.30
            x2, y2 = 0.5 + math.cos(a) * 0.47, 0.5 + math.sin(a) * 0.47
            _cap_line(d, [S * x1, S * y1, S * x2, S * y2], col, w)
    elif name == "moon":
        d.ellipse([S * 0.24, S * 0.16, S * 0.80, S * 0.84], fill=col)       # диск
        d.ellipse([S * 0.40, S * 0.06, S * 0.98, S * 0.74], fill=(0, 0, 0, 0))  # вырез → полумесяц
    elif name == "globe":
        OVAL(0.16, 0.16, 0.84, 0.84)
        OVAL(0.37, 0.16, 0.63, 0.84)   # меридиан (узкий овал)
        L(0.16, 0.5, 0.84, 0.5)        # экватор
    elif name == "theme":
        OVAL(0.18, 0.18, 0.82, 0.82)
        d.pieslice([S * 0.18, S * 0.18, S * 0.82, S * 0.82], -90, 90, fill=col)  # правая половина
    elif name == "gear":
        cx = cy = 0.5
        Rr, rr = 0.26, 0.12
        tw = max(_SS * 2, int(round(S * 0.14)))
        for k in range(6):
            a = math.pi * 2 * k / 6
            x1, y1 = cx + math.cos(a) * Rr, cy + math.sin(a) * Rr
            x2, y2 = cx + math.cos(a) * (Rr + 0.14), cy + math.sin(a) * (Rr + 0.14)
            d.line([S * x1, S * y1, S * x2, S * y2], fill=col, width=tw)
        d.ellipse([S * (cx - Rr), S * (cy - Rr), S * (cx + Rr), S * (cy + Rr)], outline=col, width=w)
        FOVAL(cx - rr, cy - rr, cx + rr, cy + rr)
    else:
        return None

    out = im.resize((R, R), Image.LANCZOS)
    _cache[key] = out
    return out


_ring_cache: dict = {}


def ring(size: int, frac: float, color_hex: str, track_hex: str,
         thickness: float = 0.13) -> Optional["Image.Image"]:
    """Кольцевой индикатор (gauge): серая дорожка + цветная дуга от 12 часов по
    часовой стрелке на долю frac (0..1), с круглыми концами. Для «hero»-показателя
    вроде здоровья аккумулятора. Возвращает RGBA-изображение размером 2×size.
    """
    if not HAVE_PIL:
        return None
    frac = max(0.0, min(1.0, frac))
    key = ("ring", size, round(frac, 4), color_hex, track_hex, thickness)
    if key in _ring_cache:
        return _ring_cache[key]
    R = max(48, size * 2)
    S = R * _SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    w = max(_SS * 3, int(round(S * thickness)))
    pad = w // 2 + _SS * 2
    box = [pad, pad, S - pad, S - pad]
    track = hex_to_rgb(track_hex) + (255,)
    col = hex_to_rgb(color_hex) + (255,)
    d.arc(box, 0, 360, fill=track, width=w)
    if frac > 0:
        start, end = -90.0, -90.0 + frac * 360.0
        d.arc(box, start, end, fill=col, width=w)
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        # PIL рисует дугу шириной w ВНУТРЬ рамки, поэтому центральная линия дуги
        # лежит на радиусе (половина рамки − w/2). Круглые концы ставим туда же,
        # иначе они съезжают наружу «шариками» и дают зазор.
        rr = (box[2] - box[0]) / 2 - w / 2
        for ang in (start, end):   # круглые концы дуги
            a = math.radians(ang)
            x, y = cx + rr * math.cos(a), cy + rr * math.sin(a)
            d.ellipse([x - w / 2, y - w / 2, x + w / 2, y + w / 2], fill=col)
    out = im.resize((R, R), Image.LANCZOS)
    _ring_cache[key] = out
    return out

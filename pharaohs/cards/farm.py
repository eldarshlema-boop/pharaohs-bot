"""كارت المزرعة 🌾 (نسخة احترافية): ترويسة زجاجية بحلقة خبرة، شرايح معلومات، وشبكة أحواض خشبية بمحاصيل مرسومة بدقة مضاعفة."""
from __future__ import annotations

import io
import math
import random

from pharaohs.cards.base import (
    _circle_avatar,
    _fit_font,
    _lerp_color,
    _ProgressRing,
    clean_name,
    get_font,
    get_theme,
    shape,
)
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter

FARM_W = 1000
HEAD_H = 184
TILE_W, TILE_H, GAP = 224, 136, 14
COLS = 4
MARGIN = 28

_GREEN = (110, 205, 100)
_GOLD = (255, 214, 110)
_WOOD_TOP, _WOOD_BOT = (150, 100, 56), (96, 62, 34)


# ═════════════════════════════ أدوات الرسم ═════════════════════════════
class _SS:
    """غلاف على ImageDraw بيضرب الإحداثيات في معامل الدقة (للرسم بدقة مضاعفة ثم التصغير)."""

    def __init__(self, draw: ImageDraw.ImageDraw, k: int) -> None:
        self.d, self.k = draw, k

    def _p(self, pts):
        return [(x * self.k, y * self.k) for x, y in pts]

    def polygon(self, pts, fill=None, outline=None, width=1):
        self.d.polygon(self._p(pts), fill=fill)
        if outline:
            self.d.line(self._p(list(pts) + [pts[0]]), fill=outline, width=max(1, int(width * self.k)), joint="curve")

    def ellipse(self, box, fill=None, outline=None, width=1):
        x0, y0, x1, y1 = box
        k = self.k
        self.d.ellipse((x0 * k, y0 * k, x1 * k, y1 * k), fill=fill, outline=outline, width=max(1, int(width * k)) if outline else 0)

    def line(self, pts, fill=None, width=1, joint=None):
        self.d.line(self._p(pts), fill=fill, width=max(1, int(width * self.k)), joint=joint)

    def rrect(self, box, radius, fill=None, outline=None, width=1):
        x0, y0, x1, y1 = box
        k = self.k
        self.d.rounded_rectangle((x0 * k, y0 * k, x1 * k, y1 * k), radius=radius * k, fill=fill, outline=outline,
                                 width=max(1, int(width * k)) if outline else 0)


def _sprite(size: tuple[int, int], fn, ss: int = 3) -> "Image.Image":
    w, h = size
    im = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    fn(_SS(ImageDraw.Draw(im), ss))
    return im.resize((w, h), Image.Resampling.LANCZOS)


def _fmt_time(sec: float) -> str:
    sec = max(0, int(sec))
    if sec >= 3600:
        h, m = divmod(sec // 60, 60)
        return f"{h}س {m}د" if m else f"{h}س"
    if sec >= 60:
        return f"{sec // 60}د"
    return f"{sec}ث"


def _vgrad(w: int, h: int, top: tuple, bot: tuple) -> "Image.Image":
    g = Image.linear_gradient("L").resize((max(1, w), max(1, h)))
    lut = [[int(top[c] + (bot[c] - top[c]) * i / 255) for i in range(256)] for c in range(3)]
    return Image.merge("RGB", [g.point(lut[0]), g.point(lut[1]), g.point(lut[2])])


def _rr_mask(size: tuple[int, int], box: tuple, r: int, ss: int = 3) -> "Image.Image":
    w, h = size
    m = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(m).rounded_rectangle([v * ss for v in box], radius=r * ss, fill=255)
    return m.resize((w, h), Image.Resampling.LANCZOS)


# ═════════════════════════════ المحاصيل ═════════════════════════════
def _leaf(S: _SS, x: float, y: float, w: float, h: float, ang: float, col: tuple, vein: tuple | None = None) -> None:
    pts = []
    for i in range(28):
        t = i / 28 * 2 * math.pi
        px, py = math.cos(t) * w, math.sin(t) * h
        pts.append((x + px * math.cos(ang) - py * math.sin(ang) + math.cos(ang) * w,
                    y + px * math.sin(ang) + py * math.cos(ang) + math.sin(ang) * w))
    S.polygon(pts, fill=col)
    if vein:
        S.line([(x, y), (x + math.cos(ang) * w * 1.9, y + math.sin(ang) * w * 1.9)], fill=vein, width=1)


# ── محاصيل إضافية (بتتضاف في _ART تحت) ──
_G1, _G2, _G3 = (118, 214, 100), (62, 150, 62), (34, 100, 44)


def _tops(S: _SS, x: float, y: float, n: int = 3, w: float = 13, col: tuple = _G1) -> None:
    for a in (-2.35, -1.57, -0.8)[:n] if n <= 3 else (-2.6, -2.0, -1.57, -1.1, -0.55):
        _leaf(S, x, y, w, 4.5, a, col, _G3)


def _art_radish(S, cx, by):
    for dx in (-18, 0, 18):
        _tops(S, cx + dx, by - 12)
        S.polygon([(cx + dx - 2.5, by + 3), (cx + dx + 2.5, by + 3), (cx + dx, by + 13)], fill=(246, 236, 236), outline=(190, 170, 170), width=1)
        S.ellipse((cx + dx - 10, by - 14, cx + dx + 10, by + 6), fill=(226, 48, 72), outline=(150, 20, 40), width=1)
        S.ellipse((cx + dx - 6, by - 11, cx + dx - 2, by - 6), fill=(255, 150, 160))


def _art_lettuce(S, cx, by):
    shades = ((92, 182, 84), (122, 206, 104), (168, 228, 130))
    for ring, (w, col) in enumerate(((22, shades[0]), (17, shades[1]), (12, shades[2]))):
        for k in range(7 - ring):
            a = -3.0 + k * (2.9 / max(1, 6 - ring))
            _leaf(S, cx, by - 4 - ring * 4, w, 8 - ring, a, col, _G2)
    S.ellipse((cx - 8, by - 24, cx + 8, by - 8), fill=(196, 240, 150), outline=(130, 196, 90), width=1)


def _art_potato(S, cx, by):
    for dx, dy, r in ((-14, -4, 12), (12, -3, 13), (0, 4, 11)):
        S.ellipse((cx + dx - r, by + dy - r * 0.75, cx + dx + r, by + dy + r * 0.75), fill=(196, 150, 96), outline=(122, 84, 44), width=1)
        for ex, ey in ((-4, -2), (3, 1), (-1, 3)):
            S.ellipse((cx + dx + ex - 1, by + dy + ey - 1, cx + dx + ex + 1, by + dy + ey + 1), fill=(128, 90, 50))
    for a, ox in ((-2.5, -6), (-1.9, 0), (-1.2, 0), (-0.6, 6)):
        _leaf(S, cx + ox, by - 12, 17, 6, a, _G1, _G3)


def _art_onion(S, cx, by):
    for dx in (-17, 0, 17):
        for a in (-1.95, -1.57, -1.2):
            S.line([(cx + dx, by - 12), (cx + dx + math.cos(a) * 34, by - 12 + math.sin(a) * 34)], fill=_G2, width=3)
        S.polygon([(cx + dx - 3, by - 22), (cx + dx + 3, by - 22), (cx + dx + 1, by - 34), (cx + dx - 1, by - 34)], fill=(214, 168, 90))
        S.ellipse((cx + dx - 11, by - 22, cx + dx + 11, by + 6), fill=(232, 176, 74), outline=(164, 106, 28), width=1)
        S.line([(cx + dx - 5, by - 18), (cx + dx - 6, by + 2)], fill=(190, 130, 40), width=1)
        S.line([(cx + dx + 4, by - 18), (cx + dx + 5, by + 2)], fill=(190, 130, 40), width=1)


def _art_garlic(S, cx, by):
    for dx in (-16, 0, 16):
        S.line([(cx + dx, by - 18), (cx + dx + 1, by - 52)], fill=_G2, width=3)
        _leaf(S, cx + dx, by - 40, 14, 3.5, -2.4, _G1, _G3)
        S.polygon([(cx + dx - 3, by - 20), (cx + dx + 3, by - 20), (cx + dx + 1, by - 30), (cx + dx - 1, by - 30)], fill=(236, 228, 210))
        S.ellipse((cx + dx - 11, by - 20, cx + dx + 11, by + 6), fill=(250, 246, 236), outline=(176, 164, 142), width=1)
        for k in (-5, 0, 5):
            S.line([(cx + dx + k * 0.4, by - 19), (cx + dx + k, by + 5)], fill=(200, 188, 166), width=1)


def _art_cucumber(S, cx, by):
    S.line([(cx, by), (cx, by - 56)], fill=_G2, width=4)
    for yy, a in ((-18, -2.6), (-26, -0.55), (-42, -2.4), (-48, -0.75)):
        _leaf(S, cx, by + yy, 14, 6, a, _G1, _G3)
    for dx, dy in ((-16, -10), (14, -22), (0, -2)):
        S.rrect((cx + dx - 5.5, by + dy - 14, cx + dx + 5.5, by + dy + 18), 5, fill=(74, 156, 62), outline=(36, 100, 36), width=1)
        for ey in (-8, 0, 8):
            S.ellipse((cx + dx - 1.2, by + dy + ey - 1, cx + dx + 1.2, by + dy + ey + 1), fill=(150, 210, 120))


def _art_eggplant(S, cx, by):
    S.line([(cx, by), (cx, by - 50)], fill=_G2, width=4)
    for yy, a in ((-30, -2.6), (-36, -0.5), (-46, -2.0)):
        _leaf(S, cx, by + yy, 14, 6, a, _G1, _G3)
    for dx, dy in ((-17, -22), (15, -28), (0, -10)):
        S.ellipse((cx + dx - 9, by + dy - 2, cx + dx + 9, by + dy + 26), fill=(96, 42, 124), outline=(52, 20, 74), width=1)
        S.ellipse((cx + dx - 5, by + dy + 3, cx + dx - 2, by + dy + 12), fill=(170, 110, 200))
        S.polygon([(cx + dx - 8, by + dy), (cx + dx, by + dy + 4), (cx + dx + 8, by + dy), (cx + dx, by + dy - 5)], fill=_G2)


def _art_pepper(S, cx, by):
    S.line([(cx, by), (cx, by - 46)], fill=_G2, width=4)
    for yy, a in ((-28, -2.6), (-34, -0.5), (-44, -2.1), (-44, -1.0)):
        _leaf(S, cx, by + yy, 13, 5.5, a, _G1, _G3)
    for (dx, dy), col in zip(((-17, -16), (15, -22), (-3, -4), (7, -34)), ((220, 36, 40), (240, 110, 30), (220, 36, 40), (250, 190, 40))):
        S.polygon([(cx + dx - 6.5, by + dy), (cx + dx + 6.5, by + dy), (cx + dx + 1, by + dy + 24)], fill=col, outline=tuple(max(0, c - 70) for c in col), width=1)
        S.ellipse((cx + dx - 7, by + dy - 4, cx + dx + 7, by + dy + 4), fill=col)
        S.line([(cx + dx, by + dy - 3), (cx + dx + 2, by + dy - 9)], fill=_G3, width=2)


def _art_molokhia(S, cx, by):
    for dx, lean in ((-18, -4), (0, 0), (18, 4)):
        S.line([(cx + dx, by), (cx + dx + lean, by - 50)], fill=(70, 140, 60), width=3)
        for k, yy in enumerate((-14, -28, -42)):
            x = cx + dx + lean * (-yy) / 50
            col = _G1 if k % 2 == 0 else (84, 180, 76)
            _leaf(S, x, by + yy, 10, 4.2, -2.75, col, _G3)
            _leaf(S, x, by + yy, 10, 4.2, -0.4, col, _G3)
        _leaf(S, cx + dx + lean, by - 50, 9, 4, -1.57, _G1, _G3)


def _art_fava(S, cx, by):
    S.line([(cx, by), (cx, by - 50)], fill=_G2, width=4)
    for yy, a in ((-22, -2.6), (-30, -0.5), (-42, -2.2), (-46, -0.9)):
        _leaf(S, cx, by + yy, 13, 5.5, a, _G1, _G3)
    for dx, dy, lean in ((-12, -14, -2), (11, -22, 2), (-6, -34, -1), (8, -4, 2)):
        S.polygon([(cx + dx - 4, by + dy), (cx + dx + 4, by + dy), (cx + dx + 4 + lean, by + dy + 26), (cx + dx + lean, by + dy + 31), (cx + dx - 4 + lean, by + dy + 26)],
                  fill=(132, 196, 84), outline=(70, 130, 46), width=1)
        for k in (6, 13, 20):
            S.ellipse((cx + dx - 1.6 + lean * k / 26, by + dy + k - 1.6, cx + dx + 1.6 + lean * k / 26, by + dy + k + 1.6), fill=(186, 230, 140))


def _art_pumpkin(S, cx, by):
    for dx, dy, w, h in ((-14, 0, 24, 20), (16, 4, 17, 15)):
        x0, y0, x1, y1 = cx + dx - w, by + dy - h * 1.6, cx + dx + w, by + dy + 4
        S.ellipse((x0, y0, x1, y1), fill=(240, 134, 32), outline=(176, 84, 12), width=1.5)
        for k in (0.55, 0.28):
            S.ellipse((cx + dx - w * k, y0 + 1, cx + dx + w * k, y1 - 1), outline=(190, 96, 14), width=1.2)
        S.line([(cx + dx, y0 + 1), (cx + dx, y1 - 1)], fill=(190, 96, 14), width=1.2)
        S.line([(cx + dx, y0 + 1), (cx + dx + 2, y0 - 7)], fill=(96, 120, 40), width=4)
    _leaf(S, cx + 2, by - 4, 16, 7, -2.8, _G1, _G3)
    _leaf(S, cx + 30, by - 2, 12, 5.5, -0.4, _G1, _G3)


def _art_sweetpotato(S, cx, by):
    for dx, dy, rot in ((-16, -2, 0), (12, 2, 0), (-2, 8, 0)):
        S.polygon([(cx + dx - 20, by + dy), (cx + dx - 10, by + dy - 8), (cx + dx + 10, by + dy - 8), (cx + dx + 22, by + dy + 1),
                   (cx + dx + 10, by + dy + 8), (cx + dx - 10, by + dy + 8)], fill=(184, 72, 108), outline=(118, 34, 64), width=1)
        S.line([(cx + dx - 8, by + dy - 3), (cx + dx + 8, by + dy - 4)], fill=(150, 50, 84), width=1)
    for a, ox in ((-2.6, -10), (-2.0, -2), (-1.1, 6), (-0.45, 14)):
        _leaf(S, cx + ox, by - 8, 16, 7, a, _G1, _G3)


def _art_grapes(S, cx, by):
    S.line([(cx - 40, by - 62), (cx + 40, by - 62)], fill=(130, 90, 50), width=3)
    S.line([(cx, by), (cx, by - 62)], fill=(120, 84, 46), width=4)
    for ox, a in ((-26, -2.8), (26, -0.35), (-12, -2.3), (12, -0.85)):
        _leaf(S, cx + ox * 0.5, by - 58, 15, 7, a, _G1, _G3)
    for ox in (-17, 14):
        top = by - 56
        for r in range(5):
            n = 5 - r
            for i in range(n):
                x = cx + ox + (i - (n - 1) / 2) * 11
                y = top + r * 9.5 + 4
                S.ellipse((x - 5.6, y - 5.6, x + 5.6, y + 5.6), fill=(112, 52, 152), outline=(66, 24, 98), width=1)
                S.ellipse((x - 3.5, y - 3.8, x - 1, y - 1.3), fill=(176, 130, 214))


def _canopy(S, cx, by, fruit, edge, round_fruit=True):
    S.polygon([(cx - 5, by), (cx + 5, by), (cx + 3, by - 38), (cx - 3, by - 38)], fill=(120, 80, 44), outline=(78, 48, 24), width=1)
    for dx, dy, rx, ry in ((-18, -48, 24, 17), (18, -48, 24, 17), (0, -58, 26, 19), (-6, -42, 22, 14), (10, -40, 20, 13)):
        S.ellipse((cx + dx - rx, by + dy - ry, cx + dx + rx, by + dy + ry), fill=_G2 if (dx + dy) % 2 else (74, 168, 70), outline=_G3, width=1)
    for dx, dy in ((-22, -40), (-2, -36), (20, -42), (-10, -58), (12, -56)):
        if round_fruit:
            S.ellipse((cx + dx - 6, by + dy - 6, cx + dx + 6, by + dy + 6), fill=fruit, outline=edge, width=1)
            S.ellipse((cx + dx - 3.5, by + dy - 4, cx + dx - 1, by + dy - 1.5), fill=tuple(min(255, c + 70) for c in fruit))
        else:
            S.ellipse((cx + dx - 5.5, by + dy - 7.5, cx + dx + 5.5, by + dy + 7.5), fill=fruit, outline=edge, width=1)
            S.ellipse((cx + dx + 0.5, by + dy - 1, cx + dx + 4.5, by + dy + 6), fill=(236, 90, 60))


def _art_mango(S, cx, by):
    _canopy(S, cx, by + 2, (255, 178, 46), (190, 110, 14), round_fruit=False)


def _art_orange(S, cx, by):
    _canopy(S, cx, by + 2, (255, 148, 28), (196, 90, 8))


def _art_banana(S, cx, by):
    S.polygon([(cx - 6, by), (cx + 6, by), (cx + 4, by - 44), (cx - 4, by - 44)], fill=(150, 200, 100), outline=(86, 140, 60), width=1)
    for a, w in ((-2.9, 22), (-2.35, 20), (-0.75, 20), (-0.25, 22), (-1.57, 17)):
        _leaf(S, cx, by - 46, w, 7.5, a, (84, 178, 78), (44, 112, 48))
    S.line([(cx + 4, by - 40), (cx + 14, by - 34)], fill=(110, 140, 60), width=3)
    for k, a in enumerate((1.0, 1.25, 1.5, 1.75, 2.0)):
        _leaf(S, cx + 14 + (k - 2) * 2.2, by - 34, 15, 4.4, a, (252, 216, 58), (176, 136, 20))
    S.ellipse((cx + 10, by - 38, cx + 18, by - 31), fill=(120, 60, 90))


def _art_sugarcane(S, cx, by):
    for dx, h, lean in ((-20, 48, -3), (-7, 58, -1), (7, 54, 2), (20, 46, 4)):
        top = (cx + dx + lean, by - h)
        S.line([(cx + dx, by), top], fill=(150, 190, 92), width=6)
        for k in range(1, 6):
            t = k / 6
            x, y = cx + dx + lean * t, by - h * t
            S.line([(x - 3.5, y), (x + 3.5, y)], fill=(96, 136, 56), width=1.5)
        for a in (-2.5, -1.57, -0.65):
            _leaf(S, top[0], top[1], 11, 3.4, a, _G1, _G3)


def _art_date(S, cx, by):
    S.polygon([(cx - 6, by), (cx + 6, by), (cx + 3.5, by - 44), (cx - 3.5, by - 44)], fill=(150, 104, 60), outline=(96, 62, 30), width=1)
    for k in range(1, 7):
        S.line([(cx - 5 + k * 0.3, by - k * 6.5), (cx + 5 - k * 0.3, by - k * 6.5)], fill=(104, 68, 34), width=1)
    top = by - 44
    for a, w in ((-3.05, 22), (-2.55, 20), (-2.05, 17), (-1.57, 14), (-1.1, 17), (-0.6, 20), (-0.1, 22)):
        _leaf(S, cx, top, w, 5, a, (66, 160, 70), (30, 100, 40))
    for dx, dy in ((-6, 7), (0, 10), (6, 7), (-3, 16), (3, 15), (0, 21)):
        S.ellipse((cx + dx - 3.8, top + dy - 3.8, cx + dx + 3.8, top + dy + 3.8), fill=(176, 90, 24), outline=(112, 52, 10), width=1)


_ART = {
    "radish": _art_radish, "lettuce": _art_lettuce, "potato": _art_potato, "onion": _art_onion, "garlic": _art_garlic,
    "cucumber": _art_cucumber, "eggplant": _art_eggplant, "pepper": _art_pepper, "molokhia": _art_molokhia, "fava": _art_fava,
    "pumpkin": _art_pumpkin, "sweetpotato": _art_sweetpotato, "grapes": _art_grapes, "mango": _art_mango, "orange": _art_orange,
    "banana": _art_banana, "sugarcane": _art_sugarcane, "date": _art_date,
}


def _plant(S: _SS, cx: float, by: float, crop: str, stage: int) -> None:
    """stage 1 = برعم، 2 = نبتة نامية، 3 = ناضج (شكل المحصول)."""
    g1, g2, g3 = (118, 214, 100), (62, 150, 62), (34, 100, 44)
    if stage == 1:
        S.line([(cx, by), (cx, by - 15)], fill=g2, width=3)
        _leaf(S, cx, by - 15, 9, 4.5, -2.5, g1, g3)
        _leaf(S, cx, by - 15, 9, 4.5, -0.6, g1, g3)
        return
    if stage == 2:
        S.line([(cx, by), (cx, by - 34)], fill=g2, width=4)
        for k, (yy, a) in enumerate(((-12, -2.75), (-12, -0.4), (-25, -2.4), (-25, -0.75), (-34, -1.57))):
            _leaf(S, cx, by + yy, 12, 5.5, a, g1 if k % 2 == 0 else _lerp_color(g1, g2, 0.45), g3)
        return
    if crop == "wheat":
        for dx, lean in ((-18, -3), (-7, -1), (5, 1), (17, 3)):
            S.line([(cx + dx, by), (cx + dx + lean, by - 48)], fill=(196, 162, 62), width=3)
            for j in range(6):
                yy = by - 50 + j * 6
                xx = cx + dx + lean * (1 - j / 14)
                S.ellipse((xx - 4.5, yy - 3.5, xx + 4.5, yy + 3.5), fill=(244, 206, 84), outline=(184, 140, 36))
            S.line([(cx + dx + lean, by - 52), (cx + dx + lean * 1.2, by - 64)], fill=(220, 180, 70), width=2)
    elif crop == "carrot":
        for dx in (-17, 0, 17):
            S.polygon([(cx + dx - 10, by - 20), (cx + dx + 10, by - 20), (cx + dx, by + 8)], fill=(246, 130, 32), outline=(190, 84, 14), width=1)
            for yy in (-14, -6):
                S.line([(cx + dx - 6, by + yy), (cx + dx + 2, by + yy)], fill=(200, 92, 18), width=1)
            for a in (-2.35, -1.57, -0.8):
                _leaf(S, cx + dx, by - 20, 13, 4.5, a, g1, g3)
    elif crop == "tomato":
        S.line([(cx, by), (cx, by - 44)], fill=g2, width=4)
        _leaf(S, cx, by - 24, 12, 5, -2.6, g1, g3)
        _leaf(S, cx, by - 30, 12, 5, -0.5, g1, g3)
        for dx, dy in ((-16, -12), (15, -22), (-6, -36), (11, -4)):
            S.ellipse((cx + dx - 10.5, by + dy - 9.5, cx + dx + 10.5, by + dy + 9.5), fill=(232, 52, 46), outline=(150, 24, 24), width=1)
            S.ellipse((cx + dx - 5, by + dy - 7, cx + dx - 1.5, by + dy - 3.5), fill=(255, 196, 188))
            S.polygon([(cx + dx - 5, by + dy - 9), (cx + dx, by + dy - 6), (cx + dx + 5, by + dy - 9), (cx + dx, by + dy - 12)], fill=g2)
    elif crop == "corn":
        S.line([(cx, by), (cx, by - 52)], fill=g2, width=5)
        for a in (-2.6, -0.55):
            _leaf(S, cx, by - 12, 22, 5.5, a, g1, g3)
        for dx, dy in ((-13, -22), (13, -30)):
            S.polygon([(cx + dx - 11, by + dy + 4), (cx + dx, by + dy - 24), (cx + dx + 11, by + dy + 4)], fill=(120, 200, 92), outline=(60, 140, 60), width=1)
            S.ellipse((cx + dx - 8, by + dy - 20, cx + dx + 8, by + dy + 16), fill=(252, 214, 64), outline=(196, 148, 24), width=1)
            for r in range(5):
                for c in (-3, 3):
                    S.ellipse((cx + dx + c - 1.2, by + dy - 14 + r * 6 - 1.2, cx + dx + c + 1.2, by + dy - 14 + r * 6 + 1.2), fill=(226, 172, 30))
    elif crop == "strawberry":
        for dx, a in ((-22, -2.9), (-8, -2.2), (8, -0.95), (22, -0.25)):
            _leaf(S, cx + dx * 0.6, by - 10, 14, 6, a, g2, g3)
        for dx, dy in ((-16, -8), (2, -17), (17, -6), (-3, 3)):
            S.ellipse((cx + dx - 10, by + dy - 11, cx + dx + 10, by + dy + 5), fill=(228, 38, 62), outline=(150, 14, 34), width=1)
            S.polygon([(cx + dx - 9, by + dy), (cx + dx + 9, by + dy), (cx + dx, by + dy + 15)], fill=(228, 38, 62), outline=(150, 14, 34), width=1)
            for sx, sy in ((-4, -4), (3, -4), (0, 1), (-3, 5), (3, 6)):
                S.ellipse((cx + dx + sx - 1, by + dy + sy - 1, cx + dx + sx + 1, by + dy + sy + 1), fill=(255, 232, 150))
            S.polygon([(cx + dx - 6, by + dy - 10), (cx + dx, by + dy - 14), (cx + dx + 6, by + dy - 10), (cx + dx, by + dy - 7)], fill=g2)
    elif crop == "watermelon":
        S.ellipse((cx - 36, by - 40, cx + 36, by + 10), fill=(44, 138, 64), outline=(20, 84, 36), width=2)
        for dx in (-24, -12, 0, 12, 24):
            S.line([(cx + dx * 1.1, by - 38), (cx + dx * 0.95, by + 8)], fill=(24, 96, 44), width=3)
        S.ellipse((cx - 20, by - 34, cx - 6, by - 24), fill=(150, 220, 150))
        S.line([(cx + 30, by - 36), (cx + 38, by - 46)], fill=g2, width=3)
    elif crop in _ART:
        _ART[crop](S, cx, by)
    else:
        S.ellipse((cx - 13, by - 30, cx + 13, by - 4), fill=g1)


def _sparkle(S: _SS, x: float, y: float, r: float, col: tuple) -> None:
    S.polygon([(x, y - r), (x + r * 0.28, y - r * 0.28), (x + r, y), (x + r * 0.28, y + r * 0.28),
               (x, y + r), (x - r * 0.28, y + r * 0.28), (x - r, y), (x - r * 0.28, y - r * 0.28)], fill=col)


def _badge_drop(S: _SS, x: float, y: float, r: float = 11) -> None:
    S.ellipse((x - r, y - r, x + r, y + r), fill=(28, 70, 130, 235), outline=(120, 190, 255, 255), width=1.5)
    S.polygon([(x, y - 6.5), (x - 4.5, y + 0.5), (x + 4.5, y + 0.5)], fill=(150, 210, 255, 255))
    S.ellipse((x - 4.5, y - 3, x + 4.5, y + 6), fill=(150, 210, 255, 255))


def _badge_bug(S: _SS, x: float, y: float, r: float = 11) -> None:
    S.ellipse((x - r, y - r, x + r, y + r), fill=(110, 24, 24, 235), outline=(255, 130, 120, 255), width=1.5)
    S.ellipse((x - 4.5, y - 3.5, x + 4.5, y + 5.5), fill=(255, 90, 80, 255))
    S.line([(x, y - 3.5), (x, y + 5.5)], fill=(110, 24, 24, 255), width=1)
    for dy in (-1, 2.5):
        S.line([(x - 4.5, y + dy), (x - 8, y + dy - 2)], fill=(255, 150, 140, 255), width=1)
        S.line([(x + 4.5, y + dy), (x + 8, y + dy - 2)], fill=(255, 150, 140, 255), width=1)


def _weather_icon(key: str, size: int = 26) -> "Image.Image":
    def draw(S: _SS) -> None:
        c = size / 2
        if key in ("sunny", "drought"):
            col = (255, 210, 70, 255) if key == "sunny" else (255, 120, 50, 255)
            for i in range(8):
                a = i * math.pi / 4
                S.line([(c + math.cos(a) * 8.5, c + math.sin(a) * 8.5), (c + math.cos(a) * 12, c + math.sin(a) * 12)], fill=col, width=2)
            S.ellipse((c - 6.5, c - 6.5, c + 6.5, c + 6.5), fill=col)
        else:
            cl = (232, 240, 248, 255)
            if key == "cloudy":
                S.ellipse((c - 2, c - 11, c + 9, c), fill=(255, 210, 70, 255))
            S.ellipse((c - 11, c - 3, c - 1, c + 7), fill=cl)
            S.ellipse((c - 6, c - 8, c + 6, c + 6), fill=cl)
            S.ellipse((c + 1, c - 4, c + 12, c + 7), fill=cl)
            S.rrect((c - 11, c, c + 12, c + 7), 3, fill=cl)
            if key == "rainy":
                for dx in (-6, 0, 6):
                    S.line([(c + dx, c + 9), (c + dx - 2, c + 13)], fill=(110, 180, 255, 255), width=2)
    return _sprite((size, size), draw)


# ═════════════════════════════ الكارت ═════════════════════════════
def render_farm_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """كارت المزرعة (PNG).

    d: name, theme, level, xp, xp_floor, xp_next, coins, currency, weather{key, name, growth, price},
       plots: list of {idx, crop(key|None), crop_name, progress(0..1), ready, remaining, watered, pest}, max_plots
    """
    theme = get_theme(d.get("theme"))
    LIGHT = theme.light
    plots = d.get("plots", [])
    rows = max(1, math.ceil(len(plots) / COLS))
    W = FARM_W
    GRID_H = rows * TILE_H + (rows - 1) * GAP
    H = HEAD_H + 28 + GRID_H + 58
    white = (255, 255, 255)

    # ───── الخلفية: تدرج + إضاءة + نمط أوراق + فينييت ─────
    img = _vgrad(W, H, (22, 62, 46), (9, 26, 22)).convert("RGBA")
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((W - 520, -300, W + 160, 260), fill=(255, 224, 140, 80))
    gd.ellipse((-260, H - 260, 380, H + 180), fill=(80, 220, 140, 60))
    gd.ellipse((W // 2 - 260, 40, W // 2 + 260, 300), fill=LIGHT + (22,))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(80)))
    rnd = random.Random(11)
    leaves = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    S_l = _SS(ImageDraw.Draw(leaves), 1)
    for _ in range(34):
        x, y = rnd.randint(0, W), rnd.randint(0, H)
        _leaf(S_l, x, y, rnd.randint(7, 12), 3, rnd.uniform(0, 6.28), (150, 225, 130, 28))
    img.alpha_composite(leaves)
    vig = Image.new("L", (W, H), 120)
    ImageDraw.Draw(vig).ellipse((-W * 0.25, -H * 0.3, W * 1.25, H * 1.3), fill=0)
    img.paste(Image.new("RGBA", (W, H), (0, 0, 0, 255)), (0, 0), vig.filter(ImageFilter.GaussianBlur(60)))

    # إطار خارجي بتدرج
    outer = _rr_mask((W, H), (5, 5, W - 6, H - 6), 26)
    inner = _rr_mask((W, H), (8, 8, W - 9, H - 9), 23)
    ring_m = Image.composite(Image.new("L", (W, H), 0), outer, inner)
    fgrad = _vgrad(W, H, _lerp_color(LIGHT, white, 0.4), _GREEN).convert("RGBA")
    img.paste(fgrad, (0, 0), ring_m.point(lambda v: int(v * 0.8)))

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    post: list[tuple] = []
    tmp = ImageDraw.Draw(img)

    # ───── الترويسة (لوح زجاجي) ─────
    hx0, hy0, hx1, hy1 = MARGIN - 6, 26, W - MARGIN + 6, HEAD_H
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((hx0, hy0 + 6, hx1, hy1 + 6), radius=24, fill=(0, 0, 0, 120))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(10)))
    gm = _rr_mask((W, H), (hx0, hy0, hx1, hy1), 24)
    img.paste(Image.new("RGBA", (W, H), (8, 30, 24, 255)), (0, 0), gm.point(lambda v: int(v * 0.72)))
    top_hl = Image.new("L", (W, H), 0)
    ImageDraw.Draw(top_hl).line((hx0 + 30, hy0 + 1, hx1 - 30, hy0 + 1), fill=140, width=1)
    img.paste(Image.new("RGBA", (W, H), white + (255,)), (0, 0), top_hl.filter(ImageFilter.GaussianBlur(1)))
    od.rounded_rectangle((hx0, hy0, hx1, hy1), radius=24, outline=_GREEN + (110,), width=2)

    # صورة العضو + حلقة الخبرة
    xp, lo, hi = d.get("xp", 0), d.get("xp_floor", 0), d.get("xp_next", 1)
    ratio = max(0.0, min(1.0, (xp - lo) / max(hi - lo, 1)))
    AX, AY, R = hx1 - 78, (hy0 + hy1) // 2, 46
    pr = _ProgressRing(AX, AY, R + 5, R + 13, max(0.03, ratio), dark=(30, 120, 64), light=(150, 235, 140), hilite=(210, 255, 190),
                       track=(14, 50, 34), rim=(150, 235, 140), outer=None, outer_r=R + 20)
    img.alpha_composite(pr.frame(0, shimmer=False), pr.box)
    img.alpha_composite(_circle_avatar(avatar_bytes, R * 2), (AX - R, AY - R))

    # الاسم
    title = shape("مزرعة " + clean_name(d.get("name") or "عضو"))
    TXR = AX - R - 26
    post.append(("text", (TXR, hy0 + 44), title, _fit_font(tmp, title, 520, 40), white, "rs"))

    # شرايح المعلومات (من اليمين لليسار)
    wt = d.get("weather") or {}
    chips = [
        ("weather", shape(f"{wt.get('name', 'مشمس')}  نمو ×{wt.get('growth', 1.0):g}  أرباح ×{wt.get('price', 1.0):g}"), (255, 226, 140)),
        ("plots", shape(f"القطع {len(plots)}/{d.get('max_plots', 12)}"), (170, 230, 180)),
        ("coin", shape(f"{d.get('coins', 0):,} {d.get('currency', 'جنيه')}"), _GOLD),
    ]
    cx_right = TXR
    CY0 = hy0 + 58
    cf = get_font(17, "bold")
    icons: list[tuple] = []
    for kind, text, col in chips:
        tw = tmp.textlength(text, font=cf)
        w = tw + 46
        box = (cx_right - w, CY0, cx_right, CY0 + 32)
        od.rounded_rectangle(box, radius=16, fill=(255, 255, 255, 22), outline=col + (120,), width=1)
        post.append(("text", (cx_right - 14, CY0 + 17), text, cf, white, "rm"))
        icons.append((kind, box[0] + 6, CY0 + 3, col))
        cx_right = box[0] - 10
    for kind, x, y, col in icons:   # أيقونات الشرايح
        if kind == "weather":
            img.alpha_composite(_weather_icon(wt.get("key", "sunny"), 26), (int(x), int(y)))
        elif kind == "coin":
            sp = _sprite((26, 26), lambda S: (S.ellipse((3, 3, 23, 23), fill=_GOLD + (255,), outline=(190, 140, 30, 255), width=1.5),
                                              S.ellipse((7, 7, 19, 19), outline=(220, 170, 50, 255), width=1.5)))
            img.alpha_composite(sp, (int(x), int(y)))
        else:
            sp = _sprite((26, 26), lambda S: [S.rrect((4 + 10 * (i % 2), 4 + 10 * (i // 2), 12 + 10 * (i % 2), 12 + 10 * (i // 2)), 2, fill=(150, 215, 150, 255)) for i in range(4)])
            img.alpha_composite(sp, (int(x), int(y)))

    # شارة المستوى (سداسية)
    HXc, HYc, HR = hx0 + 74, AY, 50
    pad = 6
    hexpts = [(HR + pad + HR * math.cos(math.radians(60 * k - 30)), HR + pad + HR * math.sin(math.radians(60 * k - 30))) for k in range(6)]
    c0 = HR + pad
    hex_sp = _sprite((HR * 2 + pad * 2, HR * 2 + pad * 2), lambda S: (
        S.polygon(hexpts, fill=(24, 92, 56, 255), outline=(150, 235, 140, 255), width=3),
        S.polygon([(c0 + (x - c0) * 0.82, c0 + (y - c0) * 0.82) for x, y in hexpts], fill=(34, 130, 74, 255), outline=(90, 190, 110, 255), width=1.5)))
    img.alpha_composite(hex_sp, (int(HXc - HR - pad), int(HYc - HR - pad)))
    post.append(("text", (HXc, HYc - 5), str(d.get("level", 1)), get_font(42, "bold"), white, "mm"))
    post.append(("text", (HXc, HYc + 24), shape("مستوى"), get_font(14, "bold"), (190, 245, 190), "mm"))

    # شريط الخبرة + عدّادات الحالة
    XB0, XB1, XY = hx0 + 160, TXR - 250, hy0 + 126
    XB1 = max(XB1, XB0 + 220)
    post.append(("text", (XB1, XY - 14), shape("خبرة المزرعة"), get_font(16, "regular"), (170, 230, 180), "rs"))
    post.append(("text", (XB0, XY - 14), f"{xp:,} / {hi:,} XP", get_font(16, "bold"), white, "ls"))
    od.rounded_rectangle((XB0, XY, XB1, XY + 14), radius=7, fill=(0, 0, 0, 130), outline=_GREEN + (90,), width=1)
    fw = max(14, int((XB1 - XB0) * ratio))
    bar = _vgrad(fw, 14, (160, 240, 150), (70, 170, 80)).convert("RGBA")
    bm = _rr_mask((fw, 14), (0, 0, fw - 1, 13), 7)
    img.paste(bar, (int(XB1 - fw), XY), bm)

    ready_n = sum(1 for p in plots if p.get("ready"))
    grow_n = sum(1 for p in plots if p.get("crop") and not p.get("ready"))
    empty_n = sum(1 for p in plots if not p.get("crop"))
    stats = [("جاهز", ready_n, _GOLD), ("بينمو", grow_n, _GREEN), ("فاضي", empty_n, (200, 170, 130))]
    sx = TXR
    for lab, n, col in stats:
        t = shape(f"{lab} {n}")
        tw = tmp.textlength(t, font=get_font(16, "bold"))
        od.ellipse((sx - 10, XY + 2, sx, XY + 12), fill=col + (255,))
        post.append(("text", (sx - 16, XY + 7), t, get_font(16, "bold"), (225, 240, 225), "rm"))
        sx -= tw + 48

    # ───── شبكة الأحواض ─────
    x_right = W - (W - (COLS * TILE_W + (COLS - 1) * GAP)) / 2
    y0 = HEAD_H + 28
    shadows = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sdd = ImageDraw.Draw(shadows)
    for i in range(len(plots)):
        r, c = divmod(i, COLS)
        x1 = x_right - c * (TILE_W + GAP)
        ty0 = y0 + r * (TILE_H + GAP)
        sdd.rounded_rectangle((x1 - TILE_W + 4, ty0 + 8, x1 - 4, ty0 + TILE_H + 8), radius=20, fill=(0, 0, 0, 150))
    img.alpha_composite(shadows.filter(ImageFilter.GaussianBlur(9)))

    for i, p in enumerate(plots):
        r, c = divmod(i, COLS)
        x1 = int(x_right - c * (TILE_W + GAP))
        x0 = x1 - TILE_W
        ty0 = int(y0 + r * (TILE_H + GAP))
        ty1 = ty0 + TILE_H
        ready = bool(p.get("ready"))
        crop = p.get("crop")

        # حوض خشبي: إطار + تربة بعمق
        tile = Image.new("RGBA", (TILE_W, TILE_H), (0, 0, 0, 0))
        wood = _vgrad(TILE_W, TILE_H, _WOOD_TOP, _WOOD_BOT).convert("RGBA")
        wd = ImageDraw.Draw(wood)
        for gy in range(10, TILE_H, 14):   # عروق الخشب
            wd.line([(0, gy), (TILE_W, gy + 2)], fill=(70, 44, 24, 60), width=1)
        tile.paste(wood, (0, 0), _rr_mask((TILE_W, TILE_H), (0, 0, TILE_W - 1, TILE_H - 1), 18))
        sw, sh_ = TILE_W - 16, TILE_H - 16
        soil = _vgrad(sw, sh_, (118, 78, 46), (74, 48, 28)).convert("RGBA")
        sdw = ImageDraw.Draw(soil)
        srnd = random.Random(i * 31 + 5)
        for _ in range(70):
            gx, gy = srnd.randint(4, sw - 6), srnd.randint(4, sh_ - 6)
            sdw.ellipse((gx, gy, gx + srnd.randint(1, 3), gy + srnd.randint(1, 2)), fill=(56, 34, 18, 140))
        for k in range(1, 4):   # خطوط الحرث
            yy = int(sh_ * k / 4)
            sdw.line([(10, yy), (sw - 10, yy)], fill=(58, 36, 20, 120), width=2)
            sdw.line([(10, yy + 2), (sw - 10, yy + 2)], fill=(150, 108, 66, 70), width=1)
        shade = Image.linear_gradient("L").transpose(Image.FLIP_TOP_BOTTOM).resize((sw, 34)).point(lambda v: int(v * 0.4))
        soil.paste(Image.new("RGBA", shade.size, (0, 0, 0, 255)), (0, 0), shade)   # ظل علوي (عمق)
        tile.paste(soil, (8, 8), _rr_mask((sw, sh_), (0, 0, sw - 1, sh_ - 1), 13))
        img.alpha_composite(tile, (x0, ty0))

        if ready:   # توهج ذهبي حوالين الحوض الجاهز
            gl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(gl).rounded_rectangle((x0 - 2, ty0 - 2, x1 + 2, ty1 + 2), radius=20, outline=_GOLD + (255,), width=4)
            img.alpha_composite(gl.filter(ImageFilter.GaussianBlur(5)))
            od.rounded_rectangle((x0, ty0, x1, ty1), radius=18, outline=_GOLD + (255,), width=3)
        else:
            od.rounded_rectangle((x0, ty0, x1, ty1), radius=18, outline=(190, 140, 84, 150), width=2)

        cx = (x0 + x1) // 2
        if crop:
            prog = float(p.get("progress", 0.0))
            stage = 3 if ready else (2 if prog >= 0.45 else 1)
            shd = Image.new("RGBA", (W, H), (0, 0, 0, 0))   # ظل ناعم تحت النبتة
            ImageDraw.Draw(shd).ellipse((cx - 30, ty0 + 78, cx + 30, ty0 + 90), fill=(0, 0, 0, 110))
            img.alpha_composite(shd.filter(ImageFilter.GaussianBlur(4)))
            spr = _sprite((140, 100), lambda S, crop=crop, stage=stage: _plant(S, 70, 84, crop, stage))
            img.alpha_composite(spr, (cx - 70, ty0 + 6))
            if ready:
                spk = _sprite((TILE_W, 70), lambda S: (_sparkle(S, 48, 22, 7, _GOLD + (255,)), _sparkle(S, 176, 16, 5, white + (230,)),
                                                      _sparkle(S, 152, 44, 4.5, _GOLD + (230,)), _sparkle(S, 70, 50, 3.5, white + (220,))))
                img.alpha_composite(spk, (x0, ty0 + 4))
            # شريط الحالة السفلي
            bar_y = ty1 - 34
            od.rounded_rectangle((x0 + 8, bar_y, x1 - 8, ty1 - 8), radius=11, fill=(10, 24, 18, 175))
            label = shape(f"{p.get('crop_name', '')}  •  " + ("جاهز للحصاد" if ready else _fmt_time(p.get("remaining", 0))))
            post.append(("text", (cx, bar_y + 14), label, get_font(16, "bold"), _GOLD if ready else white, "mm"))
            pbx0, pbx1, pby = x0 + 22, x1 - 22, ty1 - 14
            od.rounded_rectangle((pbx0, pby, pbx1, pby + 3), radius=2, fill=(255, 255, 255, 40))
            od.rounded_rectangle((pbx1 - (pbx1 - pbx0) * (1.0 if ready else max(prog, 0.02)), pby, pbx1, pby + 3), radius=2,
                                 fill=(_GOLD if ready else _GREEN) + (255,))
            watered, pest = bool(p.get("watered")), bool(p.get("pest"))
            if watered or pest:
                bsp = _sprite((70, 26), lambda S: ((_badge_drop(S, 13, 13) if watered else None),
                                                   (_badge_bug(S, 40 if watered else 13, 13) if pest else None)))
                img.alpha_composite(bsp, (x0 + 8, ty0 + 10))
        else:
            ring_sp = _sprite((60, 60), lambda S: (S.ellipse((6, 6, 54, 54), outline=(235, 205, 160, 150), width=2),
                                                   S.line([(30, 18), (30, 42)], fill=(235, 205, 160, 200), width=3),
                                                   S.line([(18, 30), (42, 30)], fill=(235, 205, 160, 200), width=3)))
            img.alpha_composite(ring_sp, (cx - 30, ty0 + 18))
            post.append(("text", (cx, ty0 + 92), shape("حوض فاضي"), get_font(18, "bold"), (245, 225, 195), "mm"))
            post.append(("text", (cx, ty0 + 113), shape("اختاره وازرع"), get_font(14, "regular"), (205, 175, 135), "mm"))

        # رقم الحوض
        nsp = _sprite((30, 30), lambda S: S.ellipse((2, 2, 28, 28), fill=(40, 24, 12, 215), outline=(230, 180, 110, 255), width=1.5))
        img.alpha_composite(nsp, (x1 - 38, ty0 + 8))
        post.append(("text", (x1 - 23, ty0 + 23), str(p.get("idx", i + 1)), get_font(15, "bold"), (255, 235, 200), "mm"))

    # ───── الفوتر: مفتاح الرموز (من اليمين لليسار بمسافات محسوبة) ─────
    fy = H - 30
    lf = get_font(15, "regular")
    items = [("spark", shape("جاهز للحصاد")), ("bug", shape("آفة محتاجة مبيد")), ("drop", shape("مسقية"))]
    widths = [tmp.textlength(t, font=lf) for _, t in items]
    total = sum(widths) + len(items) * 34 + (len(items) - 1) * 26
    x = W / 2 + total / 2
    leg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ls = _SS(ImageDraw.Draw(leg), 1)
    for (kind, text), tw in zip(items, widths):
        post.append(("text", (x, fy), text, lf, (200, 225, 200), "rm"))
        ix = x - tw - 18
        {"spark": lambda: _sparkle(ls, ix, fy, 8, _GOLD + (255,)), "bug": lambda: _badge_bug(ls, ix, fy, 10),
         "drop": lambda: _badge_drop(ls, ix, fy, 10)}[kind]()
        x -= tw + 34 + 26
    img.alpha_composite(leg)

    img.alpha_composite(ov)
    for item in post:
        _, xy, text, font, fill, anchor = item
        ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()

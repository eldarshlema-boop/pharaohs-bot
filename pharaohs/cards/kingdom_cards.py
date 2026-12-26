"""صور نظام الممالك: كارت المملكة، تقرير المعركة، وقائمة العظماء — طابع فرعوني ذهبي فخم (كله مرسوم بالكود).

كل الرسم بيتم بدقة 2× وبعدين بينزّل لحجم الإخراج (حواف ناعمة). الدوال متزامنة: شغّلها عن طريق render_limited.
"""
from __future__ import annotations

import colorsys
import math
import random
from functools import lru_cache
from pathlib import Path

from pharaohs.cards.base import clean_name, shape
from pharaohs.cards.cairo import _fit_font, get_font
from pharaohs.cards.ticket_cards import _mix, _png
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter

# ═════════════════════════════ ألوان ═════════════════════════════
GOLD_HI = (255, 240, 176)
GOLD = (236, 192, 74)
GOLD_LO = (170, 118, 28)
TEXT = (246, 242, 232)
MUTED = (176, 170, 150)
GREEN = (110, 220, 140)
RED = (240, 100, 100)
INK = (7, 9, 22)

PALETTES: list[tuple[str, tuple[int, int, int]]] = [
    ("ذهبي", (214, 168, 48)), ("لازوردي", (48, 110, 232)), ("زمردي", (30, 172, 120)), ("قرمزي", (206, 44, 66)),
    ("بنفسجي", (142, 84, 224)), ("فيروزي", (30, 192, 204)), ("برتقالي", (242, 132, 44)), ("فضي", (190, 202, 220)),
]
EMBLEMS = ["عنخ", "هرم", "قرص الشمس", "التاج", "نجمة", "هلال"]

RES_COLORS = {"gold": (255, 205, 70), "food": (238, 196, 90), "wood": (176, 118, 70), "stone": (150, 164, 190), "iron": (120, 150, 190)}
RES_AR = {"gold": "ذهب", "food": "قمح", "wood": "خشب", "stone": "حجر", "iron": "حديد"}
BUILD_AR = {"farm": "المزرعة", "lumber": "المخشبة", "quarry": "المحجر", "mine": "المنجم", "market": "السوق",
            "house": "البيوت", "storage": "المخزن", "barracks": "الثكنة", "wall": "السور", "temple": "المعبد"}
UNIT_AR = {"infantry": "مشاة", "archers": "رماة", "cavalry": "فرسان", "siege": "حصار"}


def _accent(idx: int) -> tuple[int, int, int]:
    return PALETTES[idx % len(PALETTES)][1]


FLAG_DIR = Path(__file__).resolve().parent.parent / "assets" / "flags"


@lru_cache(maxsize=128)
def load_flag(code: str) -> Image.Image | None:
    """علم الدولة (480×360) من assets/flags، أو None لو مش موجود."""
    f = FLAG_DIR / f"{(code or '').lower()}.png"
    try:
        return Image.open(f).convert("RGB") if f.is_file() else None
    except OSError:
        return None


@lru_cache(maxsize=128)
def flag_accent(code: str) -> tuple[int, int, int] | None:
    """أبرز لون مشبع في العلم (بيتحدد بيه لون الكارت)."""
    fl = load_flag(code)
    if fl is None:
        return None
    q = fl.resize((64, 48)).quantize(8).convert("RGB")
    best, score = None, 0.0
    for cnt, col in q.getcolors(64 * 48) or []:
        _h, sat, val = colorsys.rgb_to_hsv(*(c / 255 for c in col))
        if val < 0.22 or sat < 0.3:
            continue
        sc = cnt * (0.4 + sat) * (0.6 + val)
        if sc > score:
            best, score = col, sc
    return best or (214, 168, 48)


def accent_of(code: str | None, color_idx: int = 0) -> tuple[int, int, int]:
    return (flag_accent(code) if code else None) or _accent(color_idx)


def _num(n: float) -> str:
    n = int(n)
    if abs(n) >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if abs(n) >= 100_000:
        return f"{n / 1000:.0f}K"
    return f"{n:,}"


# ═════════════════════════════ أساسيات الرسم ═════════════════════════════
def _vgrad(w: int, h: int, top: tuple, bottom: tuple, mid: tuple | None = None) -> Image.Image:
    img = Image.new("RGB", (w, max(1, h)))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        if mid is None:
            c = _mix(top, bottom, t)
        else:
            c = _mix(top, mid, t * 2) if t < 0.5 else _mix(mid, bottom, (t - 0.5) * 2)
        d.line([(0, y), (w, y)], fill=c)
    return img


def _layer(canvas: Image.Image, box: tuple[int, int, int, int], draw_fn) -> None:
    """بيرسم على طبقة شفافة بحجم الصندوق وبيدمجها (عشان الشفافية تشتغل صح)."""
    x0, y0, x1, y1 = box
    layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(layer), layer)
    canvas.alpha_composite(layer, (x0, y0))


def _glow(canvas: Image.Image, cx: int, cy: int, r: int, color: tuple, alpha: int) -> None:
    layer = Image.new("RGBA", (r * 4, r * 4), (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse((r, r, r * 3, r * 3), fill=tuple(color) + (alpha,))
    layer = layer.filter(ImageFilter.GaussianBlur(r * 0.45))
    canvas.alpha_composite(layer, (cx - r * 2, cy - r * 2))


def _stars(canvas: Image.Image, seed: int, n: int, max_y: int | None = None) -> None:
    rnd = random.Random(seed)
    w, h = canvas.size
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(n):
        x, y = rnd.randrange(w), rnd.randrange(max_y or h)
        s = rnd.choice((2, 3, 3, 4, 6))
        d.ellipse((x, y, x + s, y + s), fill=(255, 244, 214, rnd.randrange(50, 190)))
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(0.8)))


def _gold_text(canvas: Image.Image, pos: tuple[int, int], text: str, font, anchor: str = "la", shadow: bool = True) -> None:
    """نص بتدرّج ذهبي معدني + ظل."""
    d = ImageDraw.Draw(canvas)
    bb = d.textbbox(pos, text, font=font, anchor=anchor)
    pad = 14
    box = (bb[0] - pad, bb[1] - pad, bb[2] + pad, bb[3] + pad)
    w, h = box[2] - box[0], box[3] - box[1]
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text((pos[0] - box[0], pos[1] - box[1]), text, font=font, fill=255, anchor=anchor)
    if shadow:
        sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        sh.putalpha(mask.filter(ImageFilter.GaussianBlur(5)).point(lambda v: int(v * 0.8)))
        canvas.alpha_composite(sh, (box[0], box[1] + 6))
    canvas.paste(_vgrad(w, h, GOLD_HI, GOLD_LO, GOLD), (box[0], box[1]), mask)


def _text(canvas: Image.Image, pos: tuple[int, int], text: str, font, color: tuple, anchor: str = "rm") -> None:
    ImageDraw.Draw(canvas).text(pos, text, font=font, fill=tuple(color) + (255,), anchor=anchor)


def _panel(canvas: Image.Image, box: tuple[int, int, int, int], radius: int = 36, alpha: int = 150, border: tuple = GOLD, border_alpha: int = 120, tint: tuple | None = None) -> None:
    x0, y0, x1, y1 = box
    base = tint or (9, 12, 30)

    def paint(d: ImageDraw.ImageDraw, _l: Image.Image) -> None:
        w, h = x1 - x0, y1 - y0
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=base + (alpha,), outline=border + (border_alpha,), width=3)
        d.rounded_rectangle((8, 8, w - 9, h - 9), radius=max(4, radius - 8), outline=(255, 255, 255, 14), width=2)
        d.line([(radius, 4), (w - radius, 4)], fill=(255, 240, 190, 55), width=3)   # لمعة علوية

    _layer(canvas, box, paint)


def _chamfer_poly(x0: int, y0: int, x1: int, y1: int, c: int) -> list[tuple[int, int]]:
    return [(x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c), (x1 - c, y1), (x0 + c, y1), (x0, y1 - c), (x0, y0 + c)]


def _diamond(d: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: tuple) -> None:
    d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)


def _frame(canvas: Image.Image, color: tuple = GOLD) -> None:
    """إطار ذهبي بزوايا مقطوعة (شكل الأوكتاجون الفرعوني) + معينات زينة."""
    W, H = canvas.size
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    m, c = 30, 70
    outer = _chamfer_poly(m, m, W - m, H - m, c)
    d.line(outer + [outer[0]], fill=GOLD_HI + (255,), width=3)
    d.line(_chamfer_poly(m + 5, m + 5, W - m - 5, H - m - 5, c), fill=color + (255,), width=8)
    d.line(_chamfer_poly(m + 24, m + 24, W - m - 24, H - m - 24, c - 12), fill=color + (150,), width=2)
    for cx, cy in [(m + c // 2, m + c // 2), (W - m - c // 2, m + c // 2), (m + c // 2, H - m - c // 2), (W - m - c // 2, H - m - c // 2)]:
        _diamond(d, cx, cy, 16, GOLD_HI + (255,))
        _diamond(d, cx, cy, 8, INK + (255,))
    for cx in (W // 2, ):
        for cy in (m + 5, H - m - 5):
            _diamond(d, cx, cy, 20, color + (255,))
            _diamond(d, cx, cy, 9, GOLD_HI + (255,))
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(0.6)))
    canvas.alpha_composite(layer)


def _background(W: int, H: int, acc: tuple, seed: int, pyramids: bool = True, sun_x: float = 0.5) -> Image.Image:
    canvas = _vgrad(W, H, _mix(acc, (4, 6, 18), 0.90), _mix(acc, (18, 12, 22), 0.82), (7, 9, 26)).convert("RGBA")
    _stars(canvas, seed, 130, int(H * 0.7))
    _glow(canvas, int(W * sun_x), int(H * 0.92), int(H * 0.42), GOLD, 105)
    _glow(canvas, int(W * 0.12), int(H * 0.15), int(H * 0.38), acc, 70)
    hh = int(H * 0.46)
    mask = Image.linear_gradient("L").resize((W, hh)).point(lambda v: int(v * 0.3))
    canvas.paste(_vgrad(W, hh, (0, 0, 0), (170, 98, 26)), (0, H - hh), mask)   # توهّج الأفق
    if pyramids:
        _pyramids(canvas, acc, sun_x)
    # ظل خفيف على الأطراف
    vig = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(vig).rectangle((0, 0, W, H), outline=(0, 0, 0, 170), width=int(min(W, H) * 0.09))
    canvas.alpha_composite(vig.filter(ImageFilter.GaussianBlur(min(W, H) * 0.07)))
    return canvas


def _pyramids(canvas: Image.Image, acc: tuple, sun_x: float) -> None:
    W, H = canvas.size
    base = H - 6
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    # قرص الشمس
    sx, sy, sr = int(W * sun_x), int(H * 0.80), int(H * 0.13)
    d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=(255, 214, 120, 70))
    d.ellipse((sx - sr * 0.78, sy - sr * 0.78, sx + sr * 0.78, sy + sr * 0.78), fill=(255, 226, 150, 60))
    dark, side = _mix(acc, (4, 4, 10), 0.86), _mix(acc, (0, 0, 0), 0.72)
    specs = [(0.22, 0.30, 0.16), (0.5, 0.40, 0.20), (0.78, 0.26, 0.14), (0.93, 0.18, 0.1), (0.07, 0.17, 0.09)]
    for cx, hh, hw in specs:
        x, top, half = int(W * cx), int(base - H * hh), int(W * hw)
        d.polygon([(x, top), (x + half, base), (x - half, base)], fill=dark + (255,))
        d.polygon([(x, top), (x + half, base), (x + int(half * 0.12), base)], fill=side + (255,))
        d.line([(x, top), (x - half, base)], fill=GOLD_HI + (170,), width=3)
    d.rectangle((0, base - 14, W, H), fill=_mix(acc, (0, 0, 0), 0.93) + (255,))
    canvas.alpha_composite(layer)


def _cartouche(canvas: Image.Image, box: tuple[int, int, int, int], acc: tuple) -> None:
    """خرطوش ملكي: كبسولة ذهبية بخط الربط في الطرف (زي أسماء الفراعنة)."""
    x0, y0, x1, y1 = box
    h = y1 - y0
    glow = Image.new("RGBA", (x1 - x0 + 160, h + 160), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle((80, 80, x1 - x0 + 80, h + 80), radius=h // 2, fill=GOLD + (95,))
    canvas.alpha_composite(glow.filter(ImageFilter.GaussianBlur(26)), (x0 - 80, y0 - 80))

    def paint(d: ImageDraw.ImageDraw, _l: Image.Image) -> None:
        w = x1 - x0
        d.rounded_rectangle((0, 0, w, h), radius=h // 2, fill=_mix(acc, (6, 8, 20), 0.84) + (250,), outline=GOLD + (255,), width=9)
        d.rounded_rectangle((16, 16, w - 16, h - 16), radius=h // 2 - 16, outline=GOLD_HI + (200,), width=3)

    _layer(canvas, (x0, y0, x1 + 1, y1 + 1), paint)


# ═════════════════════════════ أيقونات ═════════════════════════════
def _poly_ellipse(cx: float, cy: float, rx: float, ry: float, ang: float, n: int = 28) -> list[tuple[float, float]]:
    ca, sa = math.cos(ang), math.sin(ang)
    return [(cx + rx * math.cos(t) * ca - ry * math.sin(t) * sa, cy + rx * math.cos(t) * sa + ry * math.sin(t) * ca)
            for t in (2 * math.pi * i / n for i in range(n))]


def icon(kind: str, px: int) -> Image.Image:
    """أيقونة مرسومة بالكود: gold food wood stone iron pop sword shield smile."""
    S = px * 4
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = S / 2
    if kind == "gold":
        d.ellipse((S * .06, S * .06, S * .94, S * .94), fill=GOLD_LO + (255,))
        d.ellipse((S * .09, S * .09, S * .91, S * .91), fill=GOLD + (255,))
        d.ellipse((S * .2, S * .2, S * .8, S * .8), outline=GOLD_LO + (255,), width=int(S * .035))
        d.polygon(_star_pts(c, c, S * .22, S * .09, 8), fill=GOLD_HI + (255,))
        d.arc((S * .14, S * .14, S * .86, S * .86), 200, 290, fill=(255, 255, 255, 190), width=int(S * .03))
    elif kind == "food":
        d.line([(c, S * .92), (c, S * .16)], fill=(200, 160, 60, 255), width=int(S * .04))
        for i in range(5):
            y = S * (.30 + i * .13)
            for sgn in (-1, 1):
                d.polygon(_poly_ellipse(c + sgn * S * .13, y, S * .13, S * .055, sgn * -0.7, 20), fill=(244, 206, 96, 255))
        d.polygon(_poly_ellipse(c, S * .13, S * .05, S * .1, 0, 20), fill=(250, 216, 110, 255))
    elif kind == "wood":
        d.rounded_rectangle((S * .08, S * .26, S * .78, S * .76), radius=int(S * .08), fill=(128, 82, 46, 255))
        d.rounded_rectangle((S * .08, S * .26, S * .78, S * .40), radius=int(S * .08), fill=(158, 106, 62, 255))
        d.ellipse((S * .52, S * .18, S * .94, S * .84), fill=(214, 160, 100, 255), outline=(110, 70, 40, 255), width=int(S * .03))
        for k in (.34, .22, .10):
            d.ellipse((c + S * .2 - S * k, S * .51 - S * k * 1.3, c + S * .2 + S * k, S * .51 + S * k * 1.3), outline=(150, 100, 60, 255), width=int(S * .02))
    elif kind == "stone":
        d.polygon([(S * .10, S * .66), (S * .22, S * .28), (S * .52, S * .14), (S * .82, S * .30), (S * .92, S * .66), (S * .62, S * .86), (S * .28, S * .84)], fill=(110, 122, 148, 255))
        d.polygon([(S * .22, S * .28), (S * .52, S * .14), (S * .82, S * .30), (S * .50, S * .46)], fill=(176, 188, 212, 255))
        d.polygon([(S * .50, S * .46), (S * .82, S * .30), (S * .92, S * .66), (S * .62, S * .86)], fill=(88, 98, 124, 255))
    elif kind == "iron":
        d.polygon([(S * .18, S * .40), (S * .84, S * .40), (S * .96, S * .74), (S * .06, S * .74)], fill=(96, 120, 160, 255))
        d.polygon([(S * .18, S * .40), (S * .84, S * .40), (S * .78, S * .26), (S * .26, S * .26)], fill=(190, 208, 236, 255))
        d.polygon([(S * .26, S * .26), (S * .5, S * .26), (S * .36, S * .40), (S * .18, S * .40)], fill=(236, 244, 255, 255))
        d.rectangle((S * .06, S * .74, S * .96, S * .80), fill=(60, 78, 110, 255))
    elif kind == "pop":
        d.ellipse((c - S * .17, S * .12, c + S * .17, S * .46), fill=(236, 214, 170, 255))
        d.pieslice((c - S * .34, S * .50, c + S * .34, S * 1.12), 180, 360, fill=(236, 214, 170, 255))
    elif kind == "sword":
        for sg in (-1, 1):
            d.polygon([(c + sg * S * .40, S * .08), (c + sg * S * .46, S * .16), (c - sg * S * .26, S * .78), (c - sg * S * .34, S * .72)], fill=(214, 224, 240, 255))
            d.polygon([(c - sg * S * .38, S * .64), (c - sg * S * .22, S * .80), (c - sg * S * .30, S * .86), (c - sg * S * .46, S * .70)], fill=GOLD + (255,))
        d.ellipse((c - S * .06, c - S * .06, c + S * .06, c + S * .06), fill=GOLD_HI + (255,))
    elif kind == "shield":
        d.polygon(_shield_pts(S * .12, S * .06, S * .88, S * .94), fill=GOLD + (255,))
        d.polygon(_shield_pts(S * .22, S * .15, S * .78, S * .85), fill=(30, 60, 120, 255))
        d.polygon([(c, S * .26), (S * .64, S * .56), (c, S * .74), (S * .36, S * .56)], fill=GOLD_HI + (255,))
    elif kind == "smile":
        d.ellipse((S * .08, S * .08, S * .92, S * .92), fill=(255, 205, 80, 255))
        d.ellipse((S * .32, S * .34, S * .43, S * .48), fill=(80, 50, 10, 255))
        d.ellipse((S * .57, S * .34, S * .68, S * .48), fill=(80, 50, 10, 255))
        d.arc((S * .26, S * .30, S * .74, S * .74), 20, 160, fill=(80, 50, 10, 255), width=int(S * .06))
    elif kind == "hourglass":
        d.polygon([(S * .2, S * .1), (S * .8, S * .1), (c, S * .5)], fill=GOLD + (255,))
        d.polygon([(S * .2, S * .9), (S * .8, S * .9), (c, S * .5)], fill=GOLD_LO + (255,))
    return im.resize((px, px), Image.Resampling.LANCZOS)


def _star_pts(cx: float, cy: float, R: float, r: float, n: int) -> list[tuple[float, float]]:
    return [(cx + (R if k % 2 == 0 else r) * math.cos(-math.pi / 2 + k * math.pi / n), cy + (R if k % 2 == 0 else r) * math.sin(-math.pi / 2 + k * math.pi / n)) for k in range(n * 2)]


def _shield_pts(x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    w, h = x1 - x0, y1 - y0
    cx = x0 + w / 2
    pts = [(x0, y0 + h * .08), (cx, y0), (x1, y0 + h * .08)]
    n = 26
    for i in range(n + 1):   # الجنب الأيمن لحد سنّ الدرع
        t = i / n
        yy = .52 + .48 * t
        off = 0.5 * math.sqrt(max(0.0, 1 - ((yy - .52) / .48) ** 1.7))
        pts.append((cx + w * off, y0 + h * yy))
    for i in range(n, -1, -1):
        t = i / n
        yy = .52 + .48 * t
        off = 0.5 * math.sqrt(max(0.0, 1 - ((yy - .52) / .48) ** 1.7))
        pts.append((cx - w * off, y0 + h * yy))
    return pts


def _paste_icon(canvas: Image.Image, kind: str, cx: int, cy: int, px: int) -> None:
    ic = icon(kind, px)
    canvas.alpha_composite(ic, (cx - px // 2, cy - px // 2))


# ═════════════════════════════ الشعار (الدرع) ═════════════════════════════
def _symbol_mask(idx: int, s: int) -> Image.Image:
    B = s * 2
    m = Image.new("L", (B, B), 0)
    d = ImageDraw.Draw(m)
    c = B / 2
    if idx == 0:    # عنخ
        d.ellipse((c - B * .20, B * .08, c + B * .20, B * .50), outline=255, width=int(B * .075))
        d.rectangle((c - B * .045, B * .46, c + B * .045, B * .94), fill=255)
        d.rectangle((B * .24, B * .53, B * .76, B * .62), fill=255)
    elif idx == 1:  # هرم
        d.polygon([(c, B * .10), (B * .94, B * .88), (B * .06, B * .88)], fill=255)
        d.line([(c, B * .10), (c, B * .88)], fill=0, width=int(B * .02))
        for yy in (.38, .56, .74):
            d.line([(B * .06, B * yy), (B * .94, B * yy)], fill=0, width=int(B * .018))
        d.ellipse((c - B * .06, B * .46, c + B * .06, B * .58), fill=0)
    elif idx == 2:  # قرص الشمس
        d.ellipse((c - B * .20, c - B * .20, c + B * .20, c + B * .20), fill=255)
        d.ellipse((c - B * .30, c - B * .30, c + B * .30, c + B * .30), outline=255, width=int(B * .03))
        for k in range(16):
            a = k * math.pi / 8
            r0, r1 = B * .36, B * (.48 if k % 2 == 0 else .43)
            w = .08
            d.polygon([(c + r0 * math.cos(a - w), c + r0 * math.sin(a - w)), (c + r1 * math.cos(a), c + r1 * math.sin(a)), (c + r0 * math.cos(a + w), c + r0 * math.sin(a + w))], fill=255)
    elif idx == 3:  # تاج
        d.polygon([(B * .12, B * .72), (B * .12, B * .30), (B * .31, B * .52), (c, B * .20), (B * .69, B * .52), (B * .88, B * .30), (B * .88, B * .72)], fill=255)
        d.rounded_rectangle((B * .12, B * .74, B * .88, B * .86), radius=int(B * .03), fill=255)
        for x, y in ((.12, .28), (.5, .18), (.88, .28)):
            d.ellipse((B * x - B * .05, B * y - B * .05, B * x + B * .05, B * y + B * .05), fill=255)
        d.line([(B * .2, B * .80), (B * .8, B * .80)], fill=0, width=int(B * .012))
    elif idx == 4:  # نجمة
        d.polygon(_star_pts(c, c, B * .46, B * .17, 8), fill=255)
        d.ellipse((c - B * .07, c - B * .07, c + B * .07, c + B * .07), fill=0)
    else:           # هلال
        d.ellipse((c - B * .38, c - B * .38, c + B * .38, c + B * .38), fill=255)
        d.ellipse((c - B * .30 + B * .13, c - B * .32 - B * .04, c + B * .30 + B * .13, c + B * .28 - B * .04), fill=0)
        d.polygon(_star_pts(c + B * .20, c, B * .10, B * .04, 5), fill=255)
    return m.resize((s, s), Image.Resampling.LANCZOS)


def emblem(size: int, acc: tuple, idx: int, flag: Image.Image | None = None) -> Image.Image:
    """درع ملكي: جسم بلون المملكة + إطار ذهبي مزدوج + رمز ذهبي معدني + لمعة."""
    B = size * 2
    w = int(B * .86)
    out = Image.new("RGBA", (w + 40, B + 40), (0, 0, 0, 0))
    pts = [(x + 20, y + 20) for x, y in _shield_pts(0, 0, w, B)]
    mask = Image.new("L", out.size, 0)
    ImageDraw.Draw(mask).polygon(pts, fill=255)
    body = _vgrad(*out.size, _mix(acc, (255, 255, 255), 0.30), _mix(acc, (0, 0, 0), 0.62), acc).convert("RGBA")
    out.paste(body, (0, 0), mask)
    d = ImageDraw.Draw(out)
    # لمعة قطرية
    sheen = Image.new("RGBA", out.size, (0, 0, 0, 0))
    ImageDraw.Draw(sheen).polygon([(0, 0), (out.width * .55, 0), (out.width * .15, out.height * .7), (0, out.height * .7)], fill=(255, 255, 255, 34))
    clipped = Image.new("RGBA", out.size, (0, 0, 0, 0))
    clipped.paste(sheen, (0, 0), mask)   # اللمعة جوه حدود الدرع بس
    out.alpha_composite(clipped)
    d.line(pts + [pts[0]], fill=GOLD_LO + (255,), width=int(B * .05), joint="curve")
    d.line(pts + [pts[0]], fill=GOLD + (255,), width=int(B * .034), joint="curve")
    inner = [(out.width / 2 + (x - out.width / 2) * .86, out.height / 2 + (y - out.height / 2) * .87 - B * .005) for x, y in pts]
    d.line(inner + [inner[0]], fill=GOLD_HI + (235,), width=int(B * .012), joint="curve")
    if flag is not None:
        _draw_flag(out, flag, B)
        return out.resize((out.width // 2, out.height // 2), Image.Resampling.LANCZOS)
    # الرمز
    s = int(B * .52)
    sym = _symbol_mask(idx, s)
    pos = ((out.width - s) // 2, int(B * .26))
    sh = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    sh.putalpha(sym.filter(ImageFilter.GaussianBlur(s * .02)).point(lambda v: int(v * .75)))
    out.alpha_composite(sh, (pos[0] + 5, pos[1] + 14))
    out.paste(_vgrad(s, s, GOLD_HI, GOLD_LO, GOLD), pos, sym)
    return out.resize((out.width // 2, out.height // 2), Image.Resampling.LANCZOS)


def _rays(canvas: Image.Image, cx: int, cy: int, r0: int, r1: int, n: int = 36, alpha: int = 22) -> None:
    """أشعة شمس ذهبية بتطلع من ورا الشعار."""
    size = r1 * 2 + 4
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    c = size / 2
    for k in range(n):
        a = k * 2 * math.pi / n
        w = math.pi / n * (0.34 if k % 2 else 0.22)
        d.polygon([(c + r0 * math.cos(a - w * .4), c + r0 * math.sin(a - w * .4)), (c + r1 * math.cos(a - w), c + r1 * math.sin(a - w)),
                   (c + r1 * math.cos(a + w), c + r1 * math.sin(a + w)), (c + r0 * math.cos(a + w * .4), c + r0 * math.sin(a + w * .4))], fill=GOLD_HI + (alpha,))
    d.ellipse((c - r0 * 1.12, c - r0 * 1.12, c + r0 * 1.12, c + r0 * 1.12), outline=GOLD + (120,), width=4)
    d.ellipse((c - r0 * 1.22, c - r0 * 1.22, c + r0 * 1.22, c + r0 * 1.22), outline=GOLD + (60,), width=2)
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(1.2)), (cx - size // 2, cy - size // 2))


def _draw_flag(out: Image.Image, flag: Image.Image, B: int) -> None:
    """بيحط علم الدولة في نص الدرع بإطار ذهبي ولمعة، ونجمة صغيرة تحته."""
    fw = int(B * .60)
    fh = int(fw * 3 / 4)
    x0, y0 = (out.width - fw) // 2, int(B * .24)
    fl = flag.resize((fw, fh), Image.Resampling.LANCZOS).convert("RGBA")
    gloss = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
    ImageDraw.Draw(gloss).polygon([(0, 0), (fw * .7, 0), (fw * .2, fh), (0, fh)], fill=(255, 255, 255, 40))
    fl.alpha_composite(gloss)
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rectangle((x0 - 6, y0 + 10, x0 + fw + 6, y0 + fh + 18), fill=(0, 0, 0, 150))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))
    d = ImageDraw.Draw(out)
    pad = int(B * .018)
    d.rectangle((x0 - pad, y0 - pad, x0 + fw + pad, y0 + fh + pad), fill=GOLD_LO + (255,))
    d.rectangle((x0 - pad + 4, y0 - pad + 4, x0 + fw + pad - 4, y0 + fh + pad - 4), fill=GOLD_HI + (255,))
    d.rectangle((x0 - pad + 10, y0 - pad + 10, x0 + fw + pad - 10, y0 + fh + pad - 10), fill=GOLD + (255,))
    out.alpha_composite(fl, (x0, y0))
    cx, cy = out.width / 2, int(B * .80)
    d.polygon(_star_pts(cx, cy, B * .06, B * .025, 5), fill=GOLD_HI + (255,))


def _paste_emblem(canvas: Image.Image, cx: int, cy: int, size: int, acc: tuple, idx: int, glow: int = 120, gray: bool = False, rays: bool = False, code: str | None = None) -> None:
    if glow:
        _glow(canvas, cx, cy, int(size * .62), acc, glow)
    if rays:
        _rays(canvas, cx, cy, int(size * .56), int(size * 1.15))
    em = emblem(size, acc, idx, load_flag(code) if code else None)
    if gray:
        a = em.getchannel("A")
        g = em.convert("L").convert("RGBA")
        g.putalpha(a.point(lambda v: int(v * .55)))
        em = g
    canvas.alpha_composite(em, (cx - em.width // 2, cy - em.height // 2))


# ═════════════════════════════ كارت المملكة ═════════════════════════════
def render_kingdom_card(info: dict) -> bytes:
    """1280×550: الاسم في خرطوش، الشعار، الموارد في لوح واحد، وسطر إحصائيات واحد. (تفاصيل المباني في لوحة التحكم)"""
    W, H = 2560, 1100
    acc = accent_of(info.get("code"), info["color"])
    canvas = _background(W, H, acc, seed=info.get("seed", 5))
    _frame(canvas, acc)
    d = ImageDraw.Draw(canvas)
    # الاسم + الحاكم
    _cartouche(canvas, (640, 100, 1920, 300), acc)
    name = shape(clean_name(info["name"]))
    _gold_text(canvas, (1280, 200), name, _fit_font(d, name, 900, 150, "bold"), "mm")
    owner = shape(f"الحاكم: {clean_name(info['owner'])}")
    _text(canvas, (1280, 352), owner, _fit_font(d, owner, 800, 52, "regular"), MUTED, "mm")
    if info.get("shield_left", 0) > 0:
        _pill(canvas, (1060, 392, 1500, 454), shape(f"تحت الحماية {info['shield_left_txt']}"), (90, 160, 255))
    # الموارد: لوح واحد بخمس أعمدة
    px0, px1, py0, py1 = 140, 1560, 480, 780
    _panel(canvas, (px0, py0, px1, py1), 40, 165)
    cw = (px1 - px0) // 5
    for i, r in enumerate(("gold", "food", "wood", "stone", "iron")):
        cx = px1 - cw // 2 - i * cw
        if i:
            ImageDraw.Draw(canvas).line([(px1 - i * cw, py0 + 50), (px1 - i * cw, py1 - 50)], fill=GOLD + (60,), width=2)
        _paste_icon(canvas, r, cx, py0 + 84, 84)
        _text(canvas, (cx, py0 + 178), _num(info["res"][r]), get_font(68, "bold"), TEXT, "mm")
        rate = info["rates"][r]
        _text(canvas, (cx, py0 + 246), f"{'+' if rate >= 0 else '-'}{_num(abs(rate))}/h", get_font(38, "bold"), GREEN if rate >= 0 else RED, "mm")
    # سطر إحصائيات واحد
    _panel(canvas, (px0, 820, px1, 960), 36, 150)
    stats = [("pop", _num(info["pop"])), ("sword", _num(info["army"])), ("shield", _num(info["power"]))]
    sw = (px1 - px0) // 3
    for i, (ic, val) in enumerate(stats):
        cx = px1 - sw // 2 - i * sw
        _paste_icon(canvas, ic, cx + 110, 890, 66)
        _text(canvas, (cx + 60, 890), shape(val), get_font(66, "bold"), TEXT, "rm")
    # الشعار + الهيبة
    _paste_emblem(canvas, 2000, 560, 520, acc, info["emblem"], 120, code=info.get("code"))
    _text(canvas, (2000, 900), shape(f"الهيبة {_num(info['prestige'])}"), get_font(56, "bold"), GOLD, "mm")
    return _png(canvas, (1280, 550))


def _chip(canvas: Image.Image, box: tuple, label: str, value: str, acc: tuple, ic: str | None) -> None:
    _panel(canvas, box, 40, 170, GOLD, 170)
    x0, y0, x1, y1 = box
    _text(canvas, (x1 - 36, y0 + 44), shape(label), get_font(36, "regular"), MUTED, "rm")
    _gold_text(canvas, (x1 - 36, y0 + 98), value, get_font(64, "bold"), "rm")
    if ic:
        _paste_icon(canvas, ic, x0 + 62, (y0 + y1) // 2, 70)


def _pill(canvas: Image.Image, box: tuple, text: str, color: tuple) -> None:
    """كبسولة بنص: العرض بيتمدّد على حسب طول الجملة (من نفس المركز) عشان النص مايطلعش بره."""
    x0, y0, x1, y1 = box
    font = get_font(36, "bold")
    tw = ImageDraw.Draw(canvas).textbbox((0, 0), text, font=font)[2]
    half = max((x1 - x0) // 2, tw // 2 + 56)
    cx = (x0 + x1) // 2
    x0, x1 = cx - half, cx + half

    def paint(d: ImageDraw.ImageDraw, _l: Image.Image) -> None:
        d.rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), radius=(y1 - y0) // 2, fill=_mix(color, INK, 0.7) + (230,), outline=color + (255,), width=4)

    _layer(canvas, (x0, y0, x1, y1), paint)
    _text(canvas, ((x0 + x1) // 2, (y0 + y1) // 2 - 2), text, font, TEXT, "mm")


def _bar(canvas: Image.Image, box: tuple, frac: float, color: tuple) -> None:
    x0, y0, x1, y1 = box

    def paint(d: ImageDraw.ImageDraw, _l: Image.Image) -> None:
        w, h = x1 - x0, y1 - y0
        d.rounded_rectangle((0, 0, w, h), radius=h // 2, fill=(255, 255, 255, 28))
        fw = int(w * max(0.0, min(1.0, frac)))
        if fw > h:
            d.rounded_rectangle((w - fw, 0, w, h), radius=h // 2, fill=color + (235,))   # بتتملي من اليمين (RTL)

    _layer(canvas, (x0, y0, x1 + 1, y1 + 1), paint)


def _pips(canvas: Image.Image, cx: int, cy: int, level: int, upgrading: int | None, acc: tuple) -> None:
    d = ImageDraw.Draw(canvas)
    n, step, r = 10, 21, 8
    x = cx + (n - 1) * step / 2   # أول نقطة على اليمين
    for i in range(n):
        px = x - i * step
        if i < level:
            d.ellipse((px - r, cy - r, px + r, cy + r), fill=GOLD + (255,))
        elif upgrading and i == level:
            d.ellipse((px - r, cy - r, px + r, cy + r), fill=(120, 190, 255, 255))
        else:
            d.ellipse((px - r, cy - r, px + r, cy + r), outline=(255, 255, 255, 70), width=2)


# ═════════════════════════════ تقرير المعركة ═════════════════════════════
def render_battle_card(rep: dict) -> bytes:
    """1280×600: النتيجة، الدرعين (المنتصر مضيء والخاسر رمادي)، سيوف في النص، وصف خسائر، وصف غنايم."""
    W, H = 2560, 1200
    win = rep["win"]
    a_acc, d_acc = accent_of(rep.get("a_code"), rep["a_color"]), accent_of(rep.get("d_code"), rep["d_color"])
    canvas = _background(W, H, _mix(a_acc, d_acc, .5), seed=rep.get("seed", 9))
    _frame(canvas, GOLD if win else (200, 90, 100))
    d = ImageDraw.Draw(canvas)
    _cartouche(canvas, (810, 100, 1750, 270), a_acc)
    if win:
        _gold_text(canvas, (1280, 185), shape("نصر مظفّر"), get_font(116, "bold"), "mm")
    else:
        _text(canvas, (1280, 185), shape("هزيمة الغزاة"), get_font(116, "bold"), (255, 160, 170), "mm")
    for cx, name, emb, col, lost, victor, code in (
        (2000, rep["a_name"], rep["a_emblem"], a_acc, rep["a_lost"], win, rep.get("a_code")),
        (560, rep["d_name"], rep["d_emblem"], d_acc, rep["d_lost"], not win, rep.get("d_code")),
    ):
        _paste_emblem(canvas, cx, 540, 400, col, emb, 130 if victor else 0, gray=not victor, code=code)
        nm = shape(clean_name(name))
        _gold_text(canvas, (cx, 820), nm, _fit_font(d, nm, 640, 78, "bold"), "mm") if victor else _text(canvas, (cx, 820), nm, _fit_font(d, nm, 640, 78, "bold"), MUTED, "mm")
        _text(canvas, (cx, 892), shape(f"الخسائر {_num(lost)}"), get_font(44, "regular"), (255, 140, 140) if lost else MUTED, "mm")
    _swords(canvas, 1280, 530, 400)
    items = [(r, v) for r, v in rep["loot"].items() if v > 0][:5] if win else []
    if items:
        step = 190
        x = 1280 + (len(items) - 1) * step // 2
        for r, v in items:
            _paste_icon(canvas, r, x, 1020, 70)
            _text(canvas, (x, 1090), _num(v), get_font(46, "bold"), TEXT, "mm")
            x -= step
    else:
        _text(canvas, (1280, 1040), shape("بدون غنايم"), get_font(50, "bold"), MUTED, "mm")
    return _png(canvas, (1280, 600))


def _sword_tile(h: int) -> Image.Image:
    """سيف واحد واقف (الحد الأعلى للأعلى) بمعدن متدرّج وحارس ذهبي ومقبض ملفوف."""
    S = 2
    w = int(h * .34) * S
    H = h * S
    c = w // 2
    im = Image.new("RGBA", (w, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    gy, bw = int(H * .70), int(H * .05)
    d.polygon([(c - bw, gy), (c, int(H * .02)), (c, gy)], fill=(236, 242, 252, 255))        # نص النصل المضيء
    d.polygon([(c + bw, gy), (c, int(H * .02)), (c, gy)], fill=(138, 154, 186, 255))        # نص النصل المظلل
    d.line([(c, int(H * .08)), (c, gy - 6)], fill=(90, 104, 134, 255), width=max(2, int(H * .006)))   # المجرى
    d.polygon([(c - bw, gy), (c - bw * .5, gy - int(H * .30)), (c - bw * .5 - 3, gy - int(H * .30)), (c - bw - 3, gy)], fill=(255, 255, 255, 120))
    gw = int(H * .15)
    d.rounded_rectangle((c - gw, gy, c + gw, gy + int(H * .042)), radius=int(H * .02), fill=GOLD + (255,), outline=GOLD_LO + (255,), width=3)
    d.rounded_rectangle((c - gw + 6, gy + 5, c + gw - 6, gy + int(H * .016)), radius=4, fill=GOLD_HI + (255,))
    gx0, gx1 = c - int(H * .02), c + int(H * .02)
    d.rectangle((gx0, gy + int(H * .042), gx1, int(H * .92)), fill=(74, 40, 30, 255))
    for yy in range(gy + int(H * .05), int(H * .92), int(H * .028)):
        d.line([(gx0, yy), (gx1, yy + int(H * .014))], fill=GOLD + (230,), width=3)
    pr = int(H * .036)
    d.ellipse((c - pr, int(H * .93) - pr, c + pr, int(H * .93) + pr), fill=GOLD + (255,), outline=GOLD_LO + (255,), width=3)
    d.ellipse((c - pr * .4, int(H * .93) - pr * .5, c + pr * .1, int(H * .93) - pr * .1), fill=GOLD_HI + (255,))
    return im.resize((w // S, H // S), Image.Resampling.LANCZOS)


def _swords(canvas: Image.Image, cx: int, cy: int, h: int) -> None:
    _glow(canvas, cx, cy, int(h * .45), GOLD, 80)
    tile = _sword_tile(h)
    sh = Image.new("RGBA", tile.size, (0, 0, 0, 0))
    sh.putalpha(tile.getchannel("A").point(lambda v: int(v * .6)))
    for ang in (38, -38):
        rot = tile.rotate(ang, resample=Image.Resampling.BICUBIC, expand=True)
        srot = sh.rotate(ang, resample=Image.Resampling.BICUBIC, expand=True).filter(ImageFilter.GaussianBlur(10))
        canvas.alpha_composite(srot, (cx - rot.width // 2 + 8, cy - rot.height // 2 + 14))
        canvas.alpha_composite(rot, (cx - rot.width // 2, cy - rot.height // 2))


def _laurel(canvas: Image.Image, cx: int, cy: int, R: int) -> None:
    """إكليل غار ذهبي حوالين الشعار (من تحت لحد فوق على الجانبين)."""
    d = ImageDraw.Draw(canvas)
    for sg in (-1, 1):
        for k in range(11):
            deg = 118 + k * 12
            th = math.radians(deg if sg < 0 else 180 - deg)
            x, y = cx + R * math.cos(th), cy + R * math.sin(th)
            tangent = th + math.pi / 2
            col = GOLD if k % 2 == 0 else GOLD_HI
            d.polygon(_poly_ellipse(x, y, 42 - k * 1.4, 15, tangent + sg * 0.55, 18), fill=col + (235,), outline=GOLD_LO + (255,))
            d.polygon(_poly_ellipse(x + sg * 14, y - 6, 26 - k, 9, tangent - sg * 0.5, 14), fill=col + (200,))


# ═════════════════════════════ قائمة العظماء ═════════════════════════════
_MEDAL = [((255, 214, 90), (176, 122, 28)), ((226, 232, 242), (128, 140, 160)), ((226, 150, 92), (130, 70, 30))]


def render_top_card(title: str, metric_label: str, rows: list[dict]) -> bytes:
    """أعلى الممالك: الترتيب، الشعار، الاسم، والقيمة. من غير أشرطة ولا سطور زيادة."""
    rows = rows[:10]
    rh = 130
    W = 1800
    H = 380 + rh * max(1, len(rows)) + 70
    canvas = _background(W, H, (214, 168, 48), seed=21)
    _frame(canvas, GOLD)
    d = ImageDraw.Draw(canvas)
    _cartouche(canvas, (460, 100, 1340, 280), (214, 168, 48))
    _gold_text(canvas, (900, 190), shape(title), get_font(108, "bold"), "mm")
    _text(canvas, (900, 326), shape(metric_label), get_font(44, "regular"), MUTED, "mm")
    for i, r in enumerate(rows):
        y0 = 370 + i * rh
        acc = accent_of(r.get("code"), r["color"])
        medal = _MEDAL[i] if i < 3 else None
        _panel(canvas, (130, y0, W - 130, y0 + rh - 14), 34, 170, medal[0] if medal else GOLD, 220 if medal else 80)
        cy = y0 + (rh - 14) // 2
        rx = W - 130 - 76
        if medal:
            d.ellipse((rx - 44, cy - 44, rx + 44, cy + 44), fill=medal[1] + (255,))
            d.ellipse((rx - 38, cy - 38, rx + 38, cy + 38), fill=medal[0] + (255,))
            _text(canvas, (rx, cy - 2), str(i + 1), get_font(54, "bold"), (60, 36, 6), "mm")
        else:
            _text(canvas, (rx, cy - 2), str(i + 1), get_font(52, "bold"), MUTED, "mm")
        em = emblem(88, acc, r["emblem"], load_flag(r["code"]) if r.get("code") else None)
        canvas.alpha_composite(em, (rx - 76 - em.width // 2 - 44, cy - em.height // 2))
        nm = shape(clean_name(r["name"]))
        _text(canvas, (rx - 76 - 100, cy), nm, _fit_font(d, nm, 760, 60, "bold"), TEXT, "rm")
        _gold_text(canvas, (260, cy), shape(str(r["value_text"])), get_font(66, "bold"), "lm")
    return _png(canvas, (W // 2, H // 2))

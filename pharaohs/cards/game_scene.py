"""خلفيات ومشاهد كروت الألعاب وثيماتها."""
from __future__ import annotations

import math
import random

from pharaohs.cards.bank import _bglow, _fit_cairo, _has_ar, _lux_diag_gradient, get_cairo
from pharaohs.cards.base import shape
from pharaohs.cards.game_glyphs import _GP, _draw_rocket, _game_glyph, _gp_layer, _gp_rot, _gp_star
from pharaohs.cards.levelup import _draw_ankh
from pharaohs.logsetup import log
from pharaohs.pil_compat import Image, ImageDraw
from pharaohs.utils.embeds import compact_number


# ───────── أدوات الرسم المشتركة لكروت الألعاب ─────────
_GOUT = {
    "win": {"col": (52, 232, 150), "head": "فزت!"},
    "lose": {"col": (255, 92, 116), "head": "خسرت"},
    "push": {"col": (255, 205, 90), "head": "تعادل"},
}


def _sh(text: str) -> str:
    return shape(text) if _has_ar(text) else text


def _fmt_coins(n: int) -> str:
    n = int(n)
    return compact_number(n) if abs(n) >= 100_000 else f"{n:,}"


def _gt(d, text: str, font, fill, *, cy: float, right: float | None = None, cx: float | None = None,
        left: float | None = None) -> float:
    """بيرسم نص بحيث حافته (يمين/نص/شمال) ومنتصفه الرأسي عند النقطة المطلوبة. بيرجّع عرض النص."""
    b = d.textbbox((0, 0), text, font=font)
    w, h = b[2] - b[0], b[3] - b[1]
    if right is not None:
        x = right - w - b[0]
    elif cx is not None:
        x = cx - w / 2 - b[0]
    else:
        x = (left or 0) - b[0]
    d.text((x, cy - h / 2 - b[1]), text, font=font, fill=fill)
    return w


def _gc_hex(W: int, H: int, k: int, r: float = 34, alpha: int = 15) -> "Image.Image":
    """شبكة سداسيات خفيفة في الخلفية."""
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    r *= k
    dx, dy = r * math.sqrt(3), r * 1.5
    row, y = 0, -r
    while y < H + r:
        x = -dx + (dx / 2 if row % 2 else 0)
        while x < W + dx:
            pts = [(x + r * math.cos(math.radians(60 * i - 30)), y + r * math.sin(math.radians(60 * i - 30))) for i in range(6)]
            od.line(pts + [pts[0]], fill=(197, 95, 255, alpha), width=max(1, k))
            x += dx
        y += dy
        row += 1
    return ov


def _gc_brackets(img: "Image.Image", k: int, color: tuple, inset: int = 18, length: int = 56, width: int = 4) -> None:
    W, H = img.size
    d = ImageDraw.Draw(img)
    i, L, w = inset * k, length * k, width * k
    col = tuple(color) + (255,)
    for (x, y, sx, sy) in ((i, i, 1, 1), (W - i, i, -1, 1), (i, H - i, 1, -1), (W - i, H - i, -1, -1)):
        d.line((x, y, x + sx * L, y), fill=col, width=w)
        d.line((x, y, x, y + sy * L), fill=col, width=w)
        d.ellipse((x - w, y - w, x + w, y + w), fill=col)


def _gc_round_mask(W: int, H: int, radius: int) -> "Image.Image":
    m = Image.new("L", (W * 2, H * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, W * 2 - 1, H * 2 - 1), radius=radius * 2, fill=255)
    return m.resize((W, H), Image.Resampling.LANCZOS)


# ───────── 🎨 ثيمات الألعاب: لكل لعبة خلفية مرسومة بالكود (Pillow) + ألوان تناسبها ─────────
# كل رسّام (_gb_*) بياخد (W, H, k, th) ويرجّع طبقة شفافة فيها الصورة. المواضع بنسب من W و H،
# فنفس الرسّام بيشتغل على كارت النتيجة (1000×500) وعلى مربعات صالة الألعاب الصغيرة.
GAME_BG_ALPHA = 255                # الخلفية الأساسية للكروت والصالة: 255 = معتمة (زي الأول)


GAME_ART_OPACITY = 0.42            # شفافية الصور المرسومة في الخلفية: أقل = أشفّ وأخف (0..1)


GAME_THEMES_ENABLED = True         # False = ترجع الألعاب للخلفية البنفسجي الموحّدة


def _gbl(W, H):
    L = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    return L, ImageDraw.Draw(L)


def _gb_c(d, cx, cy, r, fill, outline=None, w=0):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill, outline=outline, width=max(1, int(w)) if outline else 0)


def _gb_rr(d, x0, y0, x1, y1, r, fill, outline=None, w=0):
    d.rounded_rectangle((x0, y0, x1, y1), radius=r, fill=fill, outline=outline, width=max(1, int(w)) if outline else 0)


def _gb_over(L, piece, x, y):
    """alpha_composite آمن حتى لو القطعة طالعة برّه حدود الصورة."""
    x, y = int(x), int(y)
    W, H = L.size
    sx, sy = max(0, -x), max(0, -y)
    ex, ey = min(piece.width, W - x), min(piece.height, H - y)
    if ex <= sx or ey <= sy:
        return
    L.alpha_composite(piece.crop((sx, sy, ex, ey)), (x + sx, y + sy))


def _gb_text(L, text, cx, cy, size, fill, deg=0, weight="bold", stroke=0, stroke_fill=None):
    size = max(8, int(size))
    f = get_cairo(size, weight)
    tmp = Image.new("RGBA", (int(size * max(len(text), 1) * 0.95 + size * 1.5), int(size * 2.0)), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)
    td.text((tmp.width / 2, tmp.height / 2), text, font=f, fill=fill, anchor="mm",
            stroke_width=int(stroke), stroke_fill=stroke_fill or fill)
    if deg:
        tmp = tmp.rotate(deg, expand=True, resample=Image.Resampling.BICUBIC)
    _gb_over(L, tmp, cx - tmp.width / 2, cy - tmp.height / 2)


def _gb_stars(d, W, H, n, seed, col=(255, 255, 255), rmax=2.0, k=2, ymax=1.0):
    rnd = random.Random(seed)
    for _ in range(n):
        x, y = rnd.random() * W, rnd.random() * H * ymax
        r = (0.5 + rnd.random() * rmax) * k
        d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(col) + (rnd.randint(110, 255),))


def _gb_spark(d, cx, cy, r, fill):
    d.polygon(_gp_star(cx, cy, r, 0.22, 4, -90), fill=fill)


def _gb_poly_wedge(d, cx, cy, r0, r1, a0, a1, fill):
    pts = [(cx + r0 * math.cos(math.radians(a0)), cy + r0 * math.sin(math.radians(a0))),
           (cx + r1 * math.cos(math.radians(a0)), cy + r1 * math.sin(math.radians(a0))),
           (cx + r1 * math.cos(math.radians(a1)), cy + r1 * math.sin(math.radians(a1))),
           (cx + r0 * math.cos(math.radians(a1)), cy + r0 * math.sin(math.radians(a1)))]
    d.polygon(pts, fill=fill)


def _gb_suit(d, suit, cx, cy, s, fill):
    """كوتشينة: s=h/d/s/c (قلب/ديناري/بستوني/سباتي) بالرسم المباشر من غير خطوط."""
    if suit == "d":
        d.polygon([(cx, cy - s), (cx + s * 0.72, cy), (cx, cy + s), (cx - s * 0.72, cy)], fill=fill)
    elif suit == "h":
        r = s * 0.55
        _gb_c(d, cx - s * 0.5, cy - s * 0.33, r, fill)
        _gb_c(d, cx + s * 0.5, cy - s * 0.33, r, fill)
        d.polygon([(cx - s * 1.03, cy - s * 0.08), (cx + s * 1.03, cy - s * 0.08), (cx, cy + s * 0.98)], fill=fill)
    elif suit == "s":
        r = s * 0.55
        _gb_c(d, cx - s * 0.5, cy + s * 0.2, r, fill)
        _gb_c(d, cx + s * 0.5, cy + s * 0.2, r, fill)
        d.polygon([(cx, cy - s * 0.98), (cx - s * 1.03, cy + s * 0.04), (cx + s * 1.03, cy + s * 0.04)], fill=fill)
        d.polygon([(cx, cy + s * 0.2), (cx - s * 0.3, cy + s * 0.98), (cx + s * 0.3, cy + s * 0.98)], fill=fill)
    else:
        r = s * 0.46
        for ox, oy in ((0, -0.5), (-0.55, 0.28), (0.55, 0.28)):
            _gb_c(d, cx + ox * s, cy + oy * s, r, fill)
        d.polygon([(cx, cy), (cx - s * 0.3, cy + s * 0.98), (cx + s * 0.3, cy + s * 0.98)], fill=fill)


def _gb_chip(d, cx, cy, r, col):
    _gb_c(d, cx, cy, r, tuple(col) + (255,))
    for i in range(8):
        a = math.radians(i * 45)
        d.line((cx + 0.8 * r * math.cos(a), cy + 0.8 * r * math.sin(a), cx + 0.97 * r * math.cos(a), cy + 0.97 * r * math.sin(a)),
               fill=(255, 255, 255, 255), width=max(2, int(r * 0.2)))
    _gb_c(d, cx, cy, r * 0.62, tuple(col) + (255,), (255, 255, 255, 255), max(1, r * 0.06))
    _gb_c(d, cx, cy, r * 0.44, tuple(int(c * 0.66) for c in col) + (255,))


# ───────── الرسّامين ─────────
_WHEEL_ORDER = [0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26]


_WHEEL_RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def _gb_wheel(W, H, k, th):
    L, d = _gbl(W, H)
    # ترابيزة: أرقام خفيفة على اللباد
    for i in range(12):
        x0 = W * 0.02 + i * W * 0.085
        _gb_rr(d, x0, H * 0.84, x0 + W * 0.075, H * 0.97, H * 0.012,
               (190, 30, 48, 255) if i % 2 == 0 else (18, 16, 22, 255), (230, 190, 90, 255), max(1, k))
    cx, cy, R = W * 0.60, H * 0.50, H * 0.74
    _gb_c(d, cx, cy, R * 1.07, (84, 48, 14, 255))
    _gb_c(d, cx, cy, R * 1.0, (222, 168, 64, 255))
    n = len(_WHEEL_ORDER)
    for i, num in enumerate(_WHEEL_ORDER):
        a0 = -90 + i * 360 / n
        col = (14, 150, 72) if num == 0 else ((202, 30, 50) if num in _WHEEL_RED else (18, 16, 22))
        d.pieslice((cx - R * 0.95, cy - R * 0.95, cx + R * 0.95, cy + R * 0.95), a0, a0 + 360 / n, fill=col + (255,))
    for i in range(n):
        a = math.radians(-90 + i * 360 / n)
        d.line((cx + R * 0.68 * math.cos(a), cy + R * 0.68 * math.sin(a), cx + R * 0.95 * math.cos(a), cy + R * 0.95 * math.sin(a)),
               fill=(222, 168, 64, 255), width=max(1, int(R * 0.008)))
    _gb_c(d, cx, cy, R * 0.68, (222, 168, 64, 255))
    _gb_c(d, cx, cy, R * 0.64, (22, 70, 50, 255))
    for j in range(8):
        a = math.radians(j * 45 + 22)
        d.line((cx, cy, cx + R * 0.6 * math.cos(a), cy + R * 0.6 * math.sin(a)), fill=(240, 170, 60, 255), width=max(2, int(R * 0.035)))
    _gb_c(d, cx, cy, R * 0.16, (240, 190, 80, 255), (150, 100, 20, 255), max(1, R * 0.02))
    _gb_c(d, cx + R * 0.8 * math.cos(math.radians(-50)), cy + R * 0.8 * math.sin(math.radians(-50)), R * 0.03, (255, 255, 255, 255))
    # فيشات
    _gb_chip(d, W * 0.12, H * 0.70, H * 0.075, (214, 40, 60))
    _gb_chip(d, W * 0.17, H * 0.76, H * 0.075, (30, 30, 40))
    _gb_chip(d, W * 0.10, H * 0.80, H * 0.075, (240, 190, 60))
    return L


def _gb_slots(W, H, k, th):
    L, d = _gbl(W, H)
    gold = (255, 205, 80)
    rw, rh, gap = H * 0.27, H * 0.72, H * 0.035
    cx, cy = W * 0.60, H * 0.50
    tot = 3 * rw + 2 * gap
    fx0, fx1 = cx - tot / 2 - gap * 1.4, cx + tot / 2 + gap * 1.4
    fy0, fy1 = cy - rh / 2 - gap * 1.4, cy + rh / 2 + gap * 1.4
    _gb_rr(d, fx0, fy0, fx1, fy1, H * 0.06, (88, 22, 120, 255), gold + (255,), max(2, H * 0.012))
    nb = 13
    for i in range(nb):
        t = i / (nb - 1)
        x = fx0 + (fx1 - fx0) * t
        for y in (fy0, fy1):
            _gb_c(d, x, y, H * 0.015, gold + (255,) if i % 2 == 0 else (255, 110, 170, 255))
    syms = [["cherry", "bar", "diamond"], ["seven", "seven", "seven"], ["diamond", "cherry", "bar"]]
    ch = rh / 3
    for i in range(3):
        x0 = cx - tot / 2 + i * (rw + gap)
        _gb_rr(d, x0, cy - rh / 2, x0 + rw, cy + rh / 2, H * 0.03, (252, 246, 232, 255))
        for j, s in enumerate(syms[i]):
            sx, sy = x0 + rw / 2, cy - rh / 2 + (j + 0.5) * ch
            if s == "seven":
                _gb_text(L, "7", sx, sy, ch * 0.95, (214, 30, 50, 255), 0, "bold", max(2, int(ch * 0.04)), (255, 210, 100, 255))
            elif s == "cherry":
                r = ch * 0.17
                _gb_c(d, sx - r * 1.1, sy + r * 0.7, r, (212, 24, 52, 255))
                _gb_c(d, sx + r * 1.1, sy + r * 0.9, r, (212, 24, 52, 255))
                d.line((sx - r * 1.1, sy + r * 0.7 - r, sx + r * 0.2, sy - r * 1.8), fill=(40, 120, 50, 255), width=max(2, int(r * 0.22)))
                d.line((sx + r * 1.1, sy + r * 0.9 - r, sx + r * 0.2, sy - r * 1.8), fill=(40, 120, 50, 255), width=max(2, int(r * 0.22)))
            elif s == "bar":
                _gb_rr(d, sx - rw * 0.36, sy - ch * 0.17, sx + rw * 0.36, sy + ch * 0.17, ch * 0.05, (24, 24, 34, 255), gold + (255,), max(1, ch * 0.02))
                _gb_text(L, "BAR", sx, sy, ch * 0.2, gold + (255,))
            else:
                s2 = ch * 0.3
                d.polygon([(sx, sy - s2), (sx + s2 * 0.8, sy), (sx, sy + s2), (sx - s2 * 0.8, sy)], fill=(70, 200, 255, 255))
                d.polygon([(sx, sy - s2), (sx + s2 * 0.8, sy), (sx, sy)], fill=(160, 235, 255, 255))
    for yy in (cy - rh / 6, cy + rh / 6):
        d.line((fx0 + gap, yy, fx1 - gap, yy), fill=(255, 60, 90, 255), width=max(1, int(H * 0.004)))
    _gb_spark(d, W * 0.15, H * 0.3, H * 0.06, gold + (255,))
    _gb_spark(d, W * 0.25, H * 0.75, H * 0.04, (255, 130, 190, 255))
    return L


def _gb_card_img(w, h, rank, suit):
    im = Image.new("RGBA", (int(w), int(h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    red = suit in ("h", "d")
    col = (208, 36, 58, 255) if red else (24, 24, 34, 255)
    _gb_rr(d, 0, 0, w - 1, h - 1, w * 0.09, (250, 248, 242, 255), (160, 150, 140, 255), max(2, w * 0.014))
    _gb_suit(d, suit, w / 2, h * 0.55, w * 0.27, col)
    d.text((w * 0.11, h * 0.04), rank, font=get_cairo(max(8, int(w * 0.27)), "bold"), fill=col)
    _gb_suit(d, suit, w * 0.2, h * 0.285, w * 0.07, col)
    return im


def _gb_cards(W, H, k, th):
    L, d = _gbl(W, H)
    ch = H * 0.62
    cw = ch * 0.68
    px, py = W * 0.60, H * 0.98
    cards = [("A", "s"), ("K", "h"), ("10", "d"), ("J", "c"), ("Q", "h")]
    for i, (rk, st) in enumerate(cards):
        ang = -34 + i * 17
        S = int(ch * 2.1)
        can = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        can.alpha_composite(_gb_card_img(cw, ch, rk, st), (int(S / 2 - cw / 2), int(S / 2 - ch)))
        can = can.rotate(-ang, center=(S / 2, S / 2), resample=Image.Resampling.BICUBIC)
        _gb_over(L, can, px - S / 2, py - S / 2)
    for i, c in enumerate(((20, 120, 200), (214, 40, 60), (40, 40, 52))):
        _gb_chip(d, W * 0.10 + i * W * 0.045, H * 0.86 - i * H * 0.06, H * 0.075, c)
    for sx, sy, s, st in ((0.12, 0.18, 0.07, "s"), (0.26, 0.30, 0.05, "h"), (0.08, 0.45, 0.045, "d"), (0.9, 0.12, 0.05, "c")):
        _gb_suit(d, st, W * sx, H * sy, H * s, (230, 236, 232, 255))
    return L


def _gb_math(W, H, k, th):
    L, d = _gbl(W, H)
    st = H * 0.1
    x = 0.0
    while x < W:
        d.line((x, 0, x, H), fill=(120, 190, 255, 70), width=max(1, k // 2 + 1))
        x += st
    y = 0.0
    while y < H:
        d.line((0, y, W, y), fill=(120, 190, 255, 70), width=max(1, k // 2 + 1))
        y += st
    chalk = (226, 242, 255, 255)
    lw = max(3, int(H * 0.018))

    def plus(cx, cy, s, c=chalk):
        d.line((cx - s, cy, cx + s, cy), fill=c, width=lw)
        d.line((cx, cy - s, cx, cy + s), fill=c, width=lw)

    def times(cx, cy, s, c=chalk):
        d.line((cx - s, cy - s, cx + s, cy + s), fill=c, width=lw)
        d.line((cx - s, cy + s, cx + s, cy - s), fill=c, width=lw)

    def minus(cx, cy, s, c=chalk):
        d.line((cx - s, cy, cx + s, cy), fill=c, width=lw)

    def divide(cx, cy, s, c=chalk):
        d.line((cx - s, cy, cx + s, cy), fill=c, width=lw)
        _gb_c(d, cx, cy - s * 0.65, lw * 0.9, c)
        _gb_c(d, cx, cy + s * 0.65, lw * 0.9, c)

    def equals(cx, cy, s, c=chalk):
        d.line((cx - s, cy - s * 0.3, cx + s, cy - s * 0.3), fill=c, width=lw)
        d.line((cx - s, cy + s * 0.3, cx + s, cy + s * 0.3), fill=c, width=lw)

    # معادلة كبيرة: 12 + 7 = 19
    fy, fs = H * 0.50, H * 0.26
    _gb_text(L, "12", W * 0.40, fy, fs, (255, 214, 90, 255))
    plus(W * 0.52, fy, H * 0.07)
    _gb_text(L, "7", W * 0.61, fy, fs, (255, 214, 90, 255))
    equals(W * 0.70, fy, H * 0.07)
    _gb_text(L, "19", W * 0.82, fy, fs, (120, 255, 190, 255))
    for fn, x, y, s in ((times, 0.45, 0.14, 0.05), (divide, 0.72, 0.16, 0.05), (minus, 0.9, 0.2, 0.05), (plus, 0.34, 0.82, 0.05),
                        (times, 0.62, 0.86, 0.06), (equals, 0.86, 0.82, 0.05), (divide, 0.14, 0.2, 0.06), (minus, 0.1, 0.7, 0.05)):
        fn(W * x, H * y, H * s, (150, 205, 255, 255))
    _gb_text(L, "x²", W * 0.18, H * 0.5, H * 0.16, (150, 205, 255, 255), 12)
    return L


def _gb_pyramids(d, W, H, base_y, cols, xs, sizes):
    for x, s, in zip(xs, sizes):
        w, h = s, s * 0.78
        d.polygon([(x - w / 2, base_y), (x, base_y - h), (x, base_y)], fill=cols[0])
        d.polygon([(x, base_y - h), (x + w / 2, base_y), (x, base_y)], fill=cols[1])


def _gb_riddle(W, H, k, th):
    L, d = _gbl(W, H)
    _gb_stars(d, W, H, 70, 11, (255, 236, 170), 1.6, k, 0.75)
    # هلال
    mx, my, mr = W * 0.86, H * 0.2, H * 0.12
    _gb_c(d, mx, my, mr, (255, 220, 130, 255))
    _gb_c(d, mx + mr * 0.45, my - mr * 0.15, mr * 0.9, (0, 0, 0, 0))
    _gb_text(L, "?", W * 0.62, H * 0.44, H * 0.95, (255, 200, 90, 255), 0, "bold", max(2, int(H * 0.01)), (255, 236, 160, 255))
    _gb_pyramids(d, W, H, H * 0.86, ((200, 140, 60, 255), (140, 92, 36, 255)), (W * 0.30, W * 0.46, W * 0.80), (H * 0.62, H * 0.42, H * 0.5))
    pts = [(x, H * 0.90 + math.sin(x / W * 9) * H * 0.025) for x in range(0, int(W) + 1, max(4, int(W / 100)))] + [(W, H), (0, H)]
    d.polygon(pts, fill=(96, 62, 30, 255))
    return L


def _gb_sequence(W, H, k, th):
    L, d = _gbl(W, H)
    vals = ["2", "4", "8", "16", "?"]
    t = H * 0.25
    gap = H * 0.06
    tot = 5 * t + 4 * gap
    x0 = W * 0.50 - tot / 2
    for i, v in enumerate(vals):
        y = H * 0.55 + (2 - i) * H * 0.06
        x = x0 + i * (t + gap)
        last = i == 4
        _gb_rr(d, x, y - t / 2, x + t, y + t / 2, t * 0.18, (255, 190, 70, 255) if last else (28, 120, 150, 255),
               (140, 235, 255, 255), max(2, H * 0.01))
        _gb_text(L, v, x + t / 2, y, t * 0.55, (30, 14, 0, 255) if last else (230, 252, 255, 255))
        if i < 4:
            ax, ay = x + t + gap / 2, y - H * 0.03
            d.polygon([(ax - gap * 0.3, ay - gap * 0.35), (ax + gap * 0.3, ay), (ax - gap * 0.3, ay + gap * 0.35)], fill=(140, 235, 255, 255))
    for i in range(14):
        _gb_c(d, W * 0.05 + i * W * 0.012, H * 0.9 - i * H * 0.03, H * 0.008, (140, 235, 255, 255))
    return L


def _gb_memory(W, H, k, th):
    L, d = _gbl(W, H)
    cw, chh, gap = H * 0.2, H * 0.28, H * 0.04
    cols, rows = 4, 3
    x0 = W * 0.62 - (cols * cw + (cols - 1) * gap) / 2
    y0 = H * 0.5 - (rows * chh + (rows - 1) * gap) / 2
    faces = {1: "star", 4: "moon", 6: "star", 9: "moon", 10: "heart"}
    for r in range(rows):
        for c in range(cols):
            i = r * cols + c
            x, y = x0 + c * (cw + gap), y0 + r * (chh + gap)
            if i in faces:
                _gb_rr(d, x, y, x + cw, y + chh, cw * 0.14, (252, 242, 255, 255), (255, 150, 210, 255), max(2, H * 0.008))
                cx, cy = x + cw / 2, y + chh / 2
                if faces[i] == "star":
                    d.polygon(_gp_star(cx, cy, cw * 0.34, 0.45, 5), fill=(255, 190, 40, 255))
                elif faces[i] == "moon":
                    _gb_c(d, cx, cy, cw * 0.3, (150, 110, 255, 255))
                    _gb_c(d, cx + cw * 0.14, cy - cw * 0.06, cw * 0.27, (252, 242, 255, 255))
                else:
                    _gb_suit(d, "h", cx, cy, cw * 0.3, (240, 60, 130, 255))
            else:
                _gb_rr(d, x, y, x + cw, y + chh, cw * 0.14, (96, 38, 170, 255), (190, 130, 255, 255), max(2, H * 0.008))
                cx, cy = x + cw / 2, y + chh / 2
                s = cw * 0.26
                d.polygon([(cx, cy - s), (cx + s, cy), (cx, cy + s), (cx - s, cy)], outline=(220, 180, 255, 255), width=max(2, int(H * 0.006)))
                _gb_c(d, cx, cy, s * 0.22, (255, 150, 210, 255))
    return L


def _gb_lock(W, H, k, th):
    L, d = _gbl(W, H)
    cx, cy, R = W * 0.64, H * 0.52, H * 0.60
    _gb_c(d, cx, cy, R * 1.04, (255, 150, 50, 255))
    _gb_c(d, cx, cy, R, (116, 122, 140, 255))
    _gb_c(d, cx, cy, R * 0.9, (74, 80, 98, 255), (170, 176, 194, 255), max(2, R * 0.02))
    for i in range(12):
        a = math.radians(i * 30 + 15)
        _gb_c(d, cx + R * 0.8 * math.cos(a), cy + R * 0.8 * math.sin(a), R * 0.035, (190, 196, 214, 255))
    _gb_c(d, cx, cy, R * 0.58, (36, 38, 50, 255), (255, 170, 70, 255), max(2, R * 0.025))
    for i in range(60):
        a = math.radians(i * 6)
        r1 = R * (0.58 if i % 5 else 0.52)
        d.line((cx + r1 * math.cos(a), cy + r1 * math.sin(a), cx + R * 0.5 * math.cos(a), cy + R * 0.5 * math.sin(a)),
               fill=(255, 190, 100, 255), width=max(1, int(R * 0.008)))
    for j in range(6):
        a = math.radians(j * 60 + 20)
        d.line((cx, cy, cx + R * 0.42 * math.cos(a), cy + R * 0.42 * math.sin(a)), fill=(190, 196, 214, 255), width=max(3, int(R * 0.06)))
        _gb_c(d, cx + R * 0.42 * math.cos(a), cy + R * 0.42 * math.sin(a), R * 0.05, (230, 234, 246, 255))
    _gb_c(d, cx, cy, R * 0.12, (255, 170, 70, 255), (120, 70, 10, 255), max(1, R * 0.02))
    # قفل صغير
    lx, ly, ls = W * 0.2, H * 0.62, H * 0.12
    d.arc((lx - ls * 0.6, ly - ls * 1.3, lx + ls * 0.6, ly + ls * 0.1), 180, 360, fill=(190, 196, 214, 255), width=max(3, int(ls * 0.2)))
    _gb_rr(d, lx - ls * 0.9, ly - ls * 0.2, lx + ls * 0.9, ly + ls * 1.1, ls * 0.15, (255, 170, 70, 255))
    _gb_c(d, lx, ly + ls * 0.4, ls * 0.15, (60, 30, 4, 255))
    return L


def _gb_sword(S, length):
    can = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(can)
    c = S / 2
    bw = length * 0.045
    top = c - length * 0.55
    mid = c + length * 0.1
    d.polygon([(c, top), (c + bw, top + bw * 3.2), (c + bw, mid), (c - bw, mid), (c - bw, top + bw * 3.2)], fill=(224, 230, 244, 255))
    d.polygon([(c, top), (c + bw, top + bw * 3.2), (c + bw, mid), (c, mid)], fill=(170, 180, 204, 255))
    d.line((c, top + bw * 4, c, mid), fill=(120, 130, 156, 255), width=max(2, int(bw * 0.35)))
    d.rounded_rectangle((c - length * 0.17, mid, c + length * 0.17, mid + length * 0.055), radius=length * 0.02, fill=(255, 200, 70, 255))
    d.rectangle((c - bw * 0.6, mid + length * 0.05, c + bw * 0.6, mid + length * 0.2), fill=(90, 40, 30, 255))
    d.ellipse((c - bw * 1.1, mid + length * 0.19, c + bw * 1.1, mid + length * 0.19 + bw * 2.2), fill=(255, 200, 70, 255))
    return can


def _gb_duel(W, H, k, th):
    L, d = _gbl(W, H)
    d.polygon([(0, 0), (W * 0.60, 0), (W * 0.46, H), (0, H)], fill=(210, 36, 56, 170))
    d.polygon([(W * 0.60, 0), (W, 0), (W, H), (W * 0.46, H)], fill=(40, 100, 230, 170))
    _gb_text(L, "VS", W * 0.60, H * 0.50, H * 0.62, (255, 240, 230, 150), 0, "bold", max(2, int(H * 0.008)))
    S = int(H * 1.5)
    sw = _gb_sword(S, H * 1.15)
    for ang in (38, -38):
        r = sw.rotate(ang, resample=Image.Resampling.BICUBIC)
        _gb_over(L, r, W * 0.60 - S / 2, H * 0.50 - S / 2)
    _gb_spark(d, W * 0.60, H * 0.36, H * 0.1, (255, 240, 170, 255))
    for i in range(10):
        _gb_spark(d, W * (0.35 + i * 0.055), H * (0.15 + (i * 37 % 70) / 100), H * 0.02, (255, 230, 150, 255))
    return L


def _gb_camel(W, H, k, th):
    L, d = _gbl(W, H)
    sx, sy, sr = W * 0.62, H * 0.46, H * 0.30
    for r, a in ((1.5, 60), (1.25, 100), (1.0, 255)):
        _gb_c(d, sx, sy, sr * r, (255, 176, 60, a))
    _gb_pyramids(d, W, H, H * 0.78, ((176, 96, 36, 255), (120, 62, 24, 255)), (W * 0.80, W * 0.92, W * 0.34), (H * 0.50, H * 0.32, H * 0.28))

    def dune(y0, amp, freq, ph, col):
        pts = [(x, y0 + amp * math.sin(x * freq + ph)) for x in range(0, int(W) + 1, max(4, int(W / 120)))] + [(W, H), (0, H)]
        d.polygon(pts, fill=col)

    dune(H * 0.74, H * 0.035, 6.5 / W * 3.14, 0.4, (206, 122, 44, 255))
    dune(H * 0.84, H * 0.04, 5.0 / W * 3.14, 2.0, (150, 82, 28, 255))
    # جمل (صورة ظلية)
    s = H * 0.075
    cx, cy = W * 0.47, H * 0.20
    dark = (50, 20, 10, 255)
    lw = max(3, int(s * 0.2))

    def ln(x0, y0, x1, y1, w=lw):
        d.line((cx + x0 * s, cy + y0 * s, cx + x1 * s, cy + y1 * s), fill=dark, width=int(w))
        _gb_c(d, cx + x0 * s, cy + y0 * s, w / 2, dark)
        _gb_c(d, cx + x1 * s, cy + y1 * s, w / 2, dark)

    d.ellipse((cx - 1.5 * s, cy - 0.7 * s, cx + 1.5 * s, cy + 0.7 * s), fill=dark)
    d.ellipse((cx - 0.25 * s, cy - 1.5 * s, cx + 0.75 * s, cy - 0.3 * s), fill=dark)
    ln(1.15, -0.3, 1.8, -1.35, s * 0.5)
    d.ellipse((cx + 1.7 * s, cy - 1.6 * s, cx + 2.5 * s, cy - 1.15 * s), fill=dark)
    ln(-1.1, 0.4, -1.45, 1.7)
    ln(-0.6, 0.4, -0.2, 1.7)
    ln(0.6, 0.4, 1.2, 1.5)
    ln(1.1, 0.4, 1.75, 1.35)
    ln(-1.5, -0.2, -1.9, 0.6, s * 0.12)
    for i in range(6):
        yy = H * (0.52 + i * 0.05)
        d.line((W * 0.12, yy, W * (0.3 + (i % 3) * 0.05), yy), fill=(255, 220, 160, 200), width=max(2, int(H * 0.006)))
    return L


def _gb_typing(W, H, k, th):
    L, d = _gbl(W, H)
    can_w, can_h = int(W), int(H)
    can = Image.new("RGBA", (can_w, can_h), (0, 0, 0, 0))
    cd = ImageDraw.Draw(can)
    ks, kg = H * 0.125, H * 0.02
    rows = ["QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"]
    hot = {(0, 2), (0, 3), (1, 4), (1, 5), (2, 1)}
    cx0 = W * 0.62
    for r, row in enumerate(rows):
        rw = len(row) * (ks + kg) - kg
        x0 = cx0 - rw / 2 + (r - 1) * ks * 0.25
        y = H * 0.30 + r * (ks + kg) * 1.12
        for i, ch in enumerate(row):
            x = x0 + i * (ks + kg)
            on = (r, i) in hot
            _gb_rr(cd, x, y, x + ks, y + ks, ks * 0.2, (60, 255, 190, 255) if on else (30, 70, 78, 255),
                   (140, 255, 220, 255), max(1, H * 0.005))
            cd.text((x + ks / 2, y + ks / 2), ch, font=get_cairo(max(8, int(ks * 0.5)), "bold"), fill=(4, 30, 24, 255) if on else (170, 240, 230, 255), anchor="mm")
    _gb_rr(cd, cx0 - ks * 3.4, H * 0.30 + 3 * (ks + kg) * 1.12, cx0 + ks * 3.4, H * 0.30 + 3 * (ks + kg) * 1.12 + ks, ks * 0.2, (30, 70, 78, 255), (140, 255, 220, 255), max(1, H * 0.005))
    can = can.rotate(5, center=(W * 0.62, H * 0.5), resample=Image.Resampling.BICUBIC)
    L.alpha_composite(can)
    # مؤشر كتابة وخطوط سرعة
    _gb_rr(d, W * 0.20, H * 0.18, W * 0.205, H * 0.30, 2, (60, 255, 190, 255))
    for i in range(5):
        yy = H * (0.5 + i * 0.06)
        d.line((W * 0.05, yy, W * (0.18 + (i % 2) * 0.05), yy), fill=(60, 255, 190, 220), width=max(2, int(H * 0.007)))
    return L


def _gb_piece(s, col, tabs):
    pad = int(s * 0.32)
    size = int(s + 2 * pad)
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((pad, pad, pad + s, pad + s), fill=col)
    r = s * 0.17
    anchors = {"t": (pad + s / 2, pad, 0, -1), "b": (pad + s / 2, pad + s, 0, 1), "l": (pad, pad + s / 2, -1, 0), "r": (pad + s, pad + s / 2, 1, 0)}
    for side, t in tabs.items():
        if t > 0:
            ax, ay, ox, oy = anchors[side]
            _gb_c(d, ax + ox * r * 0.95, ay + oy * r * 0.95, r, col)
    for side, t in tabs.items():
        if t < 0:
            ax, ay, ox, oy = anchors[side]
            _gb_c(d, ax - ox * r * 0.95, ay - oy * r * 0.95, r, (0, 0, 0, 0))
    return im


def _gb_puzzle(W, H, k, th):
    L, d = _gbl(W, H)
    s = H * 0.25
    pal = [(255, 170, 60, 255), (50, 200, 190, 255), (255, 110, 100, 255), (120, 160, 255, 255), (250, 220, 90, 255), (150, 230, 120, 255)]
    cols, rows = 3, 2
    gap = H * 0.04
    x0 = W * 0.62 - (cols * s + (cols - 1) * gap) / 2
    y0 = H * 0.5 - (rows * s + (rows - 1) * gap) / 2
    for r in range(rows):
        for c in range(cols):
            tabs = {}
            if c < cols - 1:
                tabs["r"] = 1 if (c + r) % 2 == 0 else -1
            if c > 0:
                tabs["l"] = -1 if (c - 1 + r) % 2 == 0 else 1
            if r < rows - 1:
                tabs["b"] = 1 if (c + r) % 2 == 1 else -1
            if r > 0:
                tabs["t"] = -1 if (c + r - 1) % 2 == 1 else 1
            pc = _gb_piece(int(s), pal[(r * cols + c) % len(pal)], tabs)
            off = (-1) ** (r + c) * H * 0.01
            _gb_over(L, pc, x0 + c * (s + gap) - (pc.width - s) / 2, y0 + r * (s + gap) - (pc.height - s) / 2 + off)
    float_p = _gb_piece(int(s * 0.7), (255, 200, 80, 255), {"r": 1, "b": -1, "l": -1, "t": 1}).rotate(24, expand=True, resample=Image.Resampling.BICUBIC)
    _gb_over(L, float_p, W * 0.13, H * 0.18)
    _gb_text(L, "?", W * 0.20, H * 0.72, H * 0.22, (255, 214, 120, 255), -10)
    return L


def _gb_scramble(W, H, k, th):
    L, d = _gbl(W, H)
    letters = "ابتثجحخدذرزسشصضطظعغفقكلمنهوي"
    rnd = random.Random(7)
    pal = [(255, 120, 190, 255), (190, 130, 255, 255), (255, 214, 120, 255), (255, 255, 255, 255)]
    n = 22
    for i in range(n):
        ch = letters[rnd.randrange(len(letters))]
        x = W * (0.12 + (i % 6) * 0.15 + rnd.random() * 0.05)
        y = H * (0.12 + (i // 6) * 0.26 + rnd.random() * 0.08)
        _gb_text(L, shape(ch), x, y, H * (0.14 + rnd.random() * 0.2), pal[i % 4], rnd.randint(-40, 40))
    return L


def _gb_trivia(W, H, k, th):
    L, d = _gbl(W, H)
    cx, cy = W * 0.62, -H * 0.1
    for i in range(10):
        a0 = 55 + i * 7
        if i % 2 == 0:
            d.polygon([(cx, cy), (cx + H * 1.6 * math.cos(math.radians(a0)), cy + H * 1.6 * math.sin(math.radians(a0))),
                       (cx + H * 1.6 * math.cos(math.radians(a0 + 7)), cy + H * 1.6 * math.sin(math.radians(a0 + 7)))], fill=(255, 226, 140, 130))
    qx, qy, qr = W * 0.62, H * 0.52, H * 0.31
    _gb_c(d, qx, qy, qr * 1.1, (255, 204, 80, 255))
    _gb_c(d, qx, qy, qr, (22, 52, 150, 255), (255, 236, 160, 255), max(2, H * 0.01))
    _gb_text(L, "?", qx, qy, qr * 1.5, (255, 226, 130, 255))
    for sx, sy, s in ((0.30, 0.22, 0.07), (0.92, 0.3, 0.06), (0.36, 0.78, 0.05), (0.88, 0.8, 0.07), (0.12, 0.5, 0.05), (0.5, 0.1, 0.04)):
        d.polygon(_gp_star(W * sx, H * sy, H * s, 0.45, 5), fill=(255, 214, 90, 255))
    return L


def _gb_bomb(W, H, k, th):
    L, d = _gbl(W, H)
    cx, cy = W * 0.62, H * 0.56
    pts = []
    n = 18
    for i in range(n * 2):
        r = H * (0.58 if i % 2 == 0 else 0.36)
        a = math.radians(i * 180 / n - 90)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    d.polygon(pts, fill=(255, 120, 30, 255))
    pts2 = [(cx + (p[0] - cx) * 0.66, cy + (p[1] - cy) * 0.66) for p in pts]
    d.polygon(pts2, fill=(255, 210, 70, 255))
    br = H * 0.25
    _gb_c(d, cx, cy + H * 0.04, br, (28, 28, 38, 255))
    d.arc((cx - br * 0.8, cy + H * 0.04 - br * 0.8, cx + br * 0.8, cy + H * 0.04 + br * 0.8), 200, 260, fill=(120, 126, 150, 255), width=max(3, int(br * 0.1)))
    _gb_rr(d, cx - br * 0.22, cy + H * 0.04 - br * 1.18, cx + br * 0.22, cy + H * 0.04 - br * 0.8, br * 0.05, (90, 94, 112, 255))
    fx, fy = cx, cy + H * 0.04 - br * 1.18
    fuse = [(fx, fy), (fx + br * 0.15, fy - br * 0.3), (fx + br * 0.45, fy - br * 0.42), (fx + br * 0.7, fy - br * 0.8)]
    d.line(fuse, fill=(210, 170, 90, 255), width=max(3, int(br * 0.07)), joint="curve")
    _gb_spark(d, fuse[-1][0], fuse[-1][1], br * 0.32, (255, 236, 120, 255))
    # شريط تحذير
    hh = H * 0.07
    d.rectangle((0, H - hh, W, H), fill=(255, 200, 40, 255))
    step = hh * 1.6
    x = -hh
    while x < W + hh:
        d.polygon([(x, H), (x + step / 2, H), (x + step / 2 + hh, H - hh), (x + hh, H - hh)], fill=(20, 16, 12, 255))
        x += step
    return L


def _gb_revolver(W, H, k, th):
    L, d = _gbl(W, H)
    cx, cy, R = W * 0.64, H * 0.52, H * 0.50
    _gb_c(d, cx, cy, R, (150, 156, 172, 255), (80, 86, 104, 255), max(3, R * 0.04))
    _gb_c(d, cx, cy, R * 0.9, (104, 110, 128, 255))
    for i in range(6):
        a = math.radians(i * 60 - 90)
        px, py = cx + R * 0.58 * math.cos(a), cy + R * 0.58 * math.sin(a)
        _gb_c(d, px, py, R * 0.2, (22, 22, 30, 255), (200, 206, 222, 255), max(2, R * 0.02))
        if i == 0:
            _gb_c(d, px, py, R * 0.14, (232, 176, 60, 255))
            _gb_c(d, px, py, R * 0.06, (150, 100, 20, 255))
    _gb_c(d, cx, cy, R * 0.18, (190, 196, 212, 255), (70, 74, 90, 255), max(2, R * 0.02))
    for i in range(6):
        a = math.radians(i * 60)
        d.line((cx + R * 0.18 * math.cos(a), cy + R * 0.18 * math.sin(a), cx + R * 0.9 * math.cos(a + 0.5), cy + R * 0.9 * math.sin(a + 0.5)),
               fill=(80, 86, 104, 255), width=max(1, int(R * 0.015)))
    rr = H * 0.46
    _gb_c(d, cx, cy, rr * 1.18, (0, 0, 0, 0), (255, 70, 70, 255), max(2, H * 0.008))
    for i in range(4):
        a = math.radians(i * 90)
        d.line((cx + rr * 1.05 * math.cos(a), cy + rr * 1.05 * math.sin(a), cx + rr * 1.4 * math.cos(a), cy + rr * 1.4 * math.sin(a)), fill=(255, 70, 70, 255), width=max(2, int(H * 0.008)))
    return L


def _gb_mafia(W, H, k, th):
    L, d = _gbl(W, H)
    d.polygon([(W * 0.08, H), (W * 0.46, 0), (W * 0.72, 0), (W * 0.30, H)], fill=(250, 240, 200, 90))
    _gb_c(d, W * 0.86, H * 0.2, H * 0.11, (246, 240, 220, 255))
    rnd = random.Random(5)
    x = 0.0
    while x < W:
        bw = W * (0.045 + rnd.random() * 0.05)
        bh = H * (0.28 + rnd.random() * 0.35)
        d.rectangle((x, H - bh, x + bw, H), fill=(18, 10, 18, 255))
        for wy in range(int(H - bh + H * 0.03), int(H - H * 0.04), int(H * 0.06)):
            for wx in range(int(x + bw * 0.15), int(x + bw * 0.85), int(max(6, bw * 0.28))):
                if rnd.random() < 0.35:
                    d.rectangle((wx, wy, wx + max(3, bw * 0.12), wy + H * 0.028), fill=(255, 210, 90, 255))
        x += bw + W * 0.004
    # فيدورا
    hx, hy = W * 0.62, H * 0.62
    hw = H * 0.30
    d.ellipse((hx - hw, hy - hw * 0.26, hx + hw, hy + hw * 0.26), fill=(52, 46, 58, 255), outline=(150, 140, 160, 255), width=max(2, int(H * 0.006)))
    _gb_rr(d, hx - hw * 0.56, hy - hw * 0.74, hx + hw * 0.56, hy, hw * 0.22, (52, 46, 58, 255), (150, 140, 160, 255), max(2, H * 0.006))
    d.rectangle((hx - hw * 0.56, hy - hw * 0.27, hx + hw * 0.56, hy - hw * 0.07), fill=(186, 28, 44, 255))
    d.line((hx - hw * 0.3, hy - hw * 0.72, hx, hy - hw * 0.6, hx + hw * 0.3, hy - hw * 0.72), fill=(26, 22, 30, 255), width=max(2, int(H * 0.012)))
    return L


def _gb_spy(W, H, k, th):
    L, d = _gbl(W, H)
    cx, cy, R = W * 0.64, H * 0.52, H * 0.48
    g = (60, 255, 170, 255)
    d.pieslice((cx - R, cy - R, cx + R, cy + R), -75, -20, fill=(60, 255, 170, 130))
    for f in (0.25, 0.5, 0.75, 1.0):
        _gb_c(d, cx, cy, R * f, (0, 0, 0, 0), g, max(2, H * 0.006))
    d.line((cx - R, cy, cx + R, cy), fill=g, width=max(2, int(H * 0.005)))
    d.line((cx, cy - R, cx, cy + R), fill=g, width=max(2, int(H * 0.005)))
    d.line((cx, cy, cx + R * math.cos(math.radians(-20)), cy + R * math.sin(math.radians(-20))), fill=(190, 255, 225, 255), width=max(3, int(H * 0.01)))
    for ax, ay, r in ((0.3, -0.45, 0.04), (-0.4, 0.2, 0.035), (0.55, 0.15, 0.03), (-0.1, -0.7, 0.03)):
        _gb_c(d, cx + R * ax, cy + R * ay, R * r, (255, 90, 90, 255))
    # عدسة مكبّرة
    mx, my, mr = W * 0.22, H * 0.62, H * 0.15
    _gb_c(d, mx, my, mr, (0, 0, 0, 0), (220, 230, 240, 255), max(4, mr * 0.16))
    _gb_c(d, mx, my, mr * 0.9, (60, 255, 170, 60))
    d.line((mx + mr * 0.75, my + mr * 0.75, mx + mr * 1.6, my + mr * 1.6), fill=(220, 230, 240, 255), width=max(5, int(mr * 0.28)))
    return L


def _gb_gear(d, cx, cy, r, col, teeth=10):
    for i in range(teeth):
        a = math.radians(i * 360 / teeth)
        d.line((cx + r * 0.8 * math.cos(a), cy + r * 0.8 * math.sin(a), cx + r * 1.15 * math.cos(a), cy + r * 1.15 * math.sin(a)), fill=col, width=max(3, int(r * 0.28)))
    _gb_c(d, cx, cy, r, col)
    _gb_c(d, cx, cy, r * 0.4, (0, 0, 0, 0))


def _gb_bulb(W, H, k, th):
    L, d = _gbl(W, H)
    cx, cy, r = W * 0.62, H * 0.44, H * 0.27
    for i in range(14):
        a = math.radians(i * 360 / 14 - 90)
        if -150 < (i * 360 / 14 - 90) < 100 or True:
            d.line((cx + r * 1.28 * math.cos(a), cy + r * 1.28 * math.sin(a), cx + r * 1.62 * math.cos(a), cy + r * 1.62 * math.sin(a)),
                   fill=(255, 226, 110, 255), width=max(3, int(H * 0.012)))
    _gb_c(d, cx, cy, r, (255, 218, 90, 255))
    _gb_c(d, cx - r * 0.3, cy - r * 0.3, r * 0.3, (255, 244, 180, 255))
    d.polygon([(cx - r * 0.55, cy + r * 0.82), (cx + r * 0.55, cy + r * 0.82), (cx + r * 0.42, cy + r * 1.3), (cx - r * 0.42, cy + r * 1.3)], fill=(255, 218, 90, 255))
    for i in range(3):
        y = cy + r * 1.3 + i * r * 0.17
        _gb_rr(d, cx - r * 0.45, y, cx + r * 0.45, y + r * 0.12, r * 0.05, (170, 176, 196, 255))
    d.line((cx - r * 0.25, cy + r * 0.9, cx - r * 0.25, cy + r * 0.1, cx, cy - r * 0.1, cx + r * 0.25, cy + r * 0.1, cx + r * 0.25, cy + r * 0.9),
           fill=(200, 110, 20, 255), width=max(2, int(H * 0.008)))
    _gb_gear(d, W * 0.22, H * 0.7, H * 0.1, (120, 150, 255, 255))
    _gb_gear(d, W * 0.31, H * 0.84, H * 0.07, (255, 170, 90, 255), 8)
    _gb_gear(d, W * 0.93, H * 0.25, H * 0.07, (120, 150, 255, 255), 8)
    return L


def _gb_ankh(W, H, k, th):
    L, d = _gbl(W, H)
    _gb_stars(d, W, H, 50, 3, (236, 210, 255), 1.5, k, 0.7)
    _gb_c(d, W * 0.62, H * 0.50, H * 0.40, (176, 70, 255, 255))
    _gb_pyramids(d, W, H, H * 0.88, ((90, 30, 150, 255), (58, 16, 100, 255)), (W * 0.30, W * 0.84), (H * 0.5, H * 0.42))
    try:
        _draw_ankh(d, int(W * 0.62), int(H * 0.54), int(H * 0.78), (255, 205, 90, 255))
    except Exception:
        pass
    return L


def _gb_numbers(W, H, k, th):
    L, d = _gbl(W, H)
    rnd = random.Random(2)
    pal = [(130, 190, 255, 255), (255, 255, 255, 255), (255, 214, 110, 255)]
    for i in range(14):
        _gb_text(L, str(1 + i % 9), W * (0.1 + (i % 7) * 0.13 + rnd.random() * 0.04), H * (0.25 + (i // 7) * 0.5 + rnd.random() * 0.1),
                 H * (0.2 + rnd.random() * 0.25), pal[i % 3], rnd.randint(-25, 25))
    return L


def _gb_chain(W, H, k, th):
    L, d = _gbl(W, H)
    lw = max(4, int(H * 0.035))
    n = 6
    lk_w, lk_h = H * 0.34, H * 0.2
    for i in range(n):
        cx = W * 0.14 + i * lk_w * 0.72
        cy = H * 0.5 + (i - 2.5) * H * 0.035
        if i % 2 == 0:
            _gb_rr(d, cx - lk_w / 2, cy - lk_h / 2, cx + lk_w / 2, cy + lk_h / 2, lk_h / 2, None, (255, 120, 200, 255), lw)
        else:
            _gb_rr(d, cx - lk_h / 2, cy - lk_w * 0.35, cx + lk_h / 2, cy + lk_w * 0.35, lk_h / 2, None, (190, 130, 255, 255), lw)
    return L


def _gb_confetti(d, W, H, k, seed, pal, n=36):
    rnd = random.Random(seed)
    for _ in range(n):
        x, y, s = rnd.random() * W, rnd.random() * H, H * (0.015 + rnd.random() * 0.03)
        col = pal[rnd.randrange(len(pal))] + (255,)
        if rnd.random() < 0.5:
            _gb_c(d, x, y, s, col)
        else:
            d.polygon([(x, y - s), (x + s, y + s), (x - s, y + s)], fill=col)


def _gb_mark(kind, pal):
    """رسّام عام: أيقونة اللعبة الكبيرة كعلامة مائية + قصاصات ملونة (للألعاب اللي ملهاش مشهد خاص)."""
    def paint(W, H, k, th):
        L, d = _gbl(W, H)
        _gb_confetti(d, W, H, k, hash(kind) % 997, pal)
        px = max(32, int(H * 1.0))
        gl = _game_glyph(kind, min(px, 520))
        if gl.width != px:
            gl = gl.resize((px, px), Image.Resampling.LANCZOS)
        _gb_over(L, gl, W * 0.62 - px / 2, H * 0.5 - px / 2)
        return L
    return paint


def _gb_flip(W, H, k, th):
    L, d = _gbl(W, H)
    _gb_stars(d, W, H, 40, 9, (255, 226, 150), 1.4, k, 0.8)

    def coin(cx, cy, r, sq=1.0):
        rx, ry = r * sq, r
        d.ellipse((cx - rx, cy - ry + r * 0.09, cx + rx, cy + ry + r * 0.09), fill=(120, 78, 14, 255))
        d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=(222, 164, 48, 255))
        d.ellipse((cx - rx * 0.84, cy - ry * 0.84, cx + rx * 0.84, cy + ry * 0.84), fill=(250, 205, 90, 255))
        d.ellipse((cx - rx * 0.68, cy - ry * 0.68, cx + rx * 0.68, cy + ry * 0.68), outline=(176, 120, 28, 255), width=max(2, int(r * 0.04)))
        d.polygon([(cx + (x - cx) * sq, y) for x, y in _gp_star(cx, cy, r * 0.36, 0.45, 5)], fill=(176, 120, 28, 255))

    coin(W * 0.62, H * 0.52, H * 0.38)
    coin(W * 0.30, H * 0.26, H * 0.13, 0.45)
    coin(W * 0.88, H * 0.86, H * 0.10, 0.7)
    cx, cy, r = W * 0.62, H * 0.52, H * 0.38 * 1.22
    d.arc((cx - r, cy - r, cx + r, cy + r), 200, 250, fill=(255, 236, 160, 255), width=max(3, int(H * 0.012)))
    d.arc((cx - r, cy - r, cx + r, cy + r), 20, 70, fill=(255, 236, 160, 255), width=max(3, int(H * 0.012)))
    _gb_spark(d, W * 0.40, H * 0.12, H * 0.05, (255, 240, 170, 255))
    _gb_spark(d, W * 0.12, H * 0.62, H * 0.04, (255, 214, 90, 255))
    return L


def _gb_hilo(W, H, k, th):
    L, d = _gbl(W, H)
    ch = H * 0.62
    cw = ch * 0.68

    def card(cx, cy, deg, rank, col, up):
        S = int(ch * 1.5)
        can = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        cd = ImageDraw.Draw(can)
        x0, y0 = S / 2 - cw / 2, S / 2 - ch / 2
        _gb_rr(cd, x0, y0, x0 + cw, y0 + ch, cw * 0.09, (250, 248, 242, 255), (160, 150, 140, 255), max(2, cw * 0.014))
        cd.text((S / 2, S / 2 - ch * 0.08), rank, font=get_cairo(max(8, int(cw * 0.6)), "bold"), fill=(24, 24, 34, 255), anchor="mm")
        ay, a = S / 2 + ch * 0.28, cw * 0.2
        pts = [(S / 2, ay - a), (S / 2 + a * 1.2, ay + a * 0.7), (S / 2 - a * 1.2, ay + a * 0.7)] if up else \
              [(S / 2, ay + a), (S / 2 + a * 1.2, ay - a * 0.7), (S / 2 - a * 1.2, ay - a * 0.7)]
        cd.polygon(pts, fill=col)
        can = can.rotate(deg, resample=Image.Resampling.BICUBIC)
        _gb_over(L, can, cx - S / 2, cy - S / 2)

    card(W * 0.50, H * 0.52, 12, "J", (40, 190, 110, 255), True)
    card(W * 0.73, H * 0.52, -10, "5", (220, 50, 70, 255), False)
    a = H * 0.09
    d.polygon([(W * 0.14, H * 0.2 - a), (W * 0.14 + a, H * 0.2 + a), (W * 0.14 - a, H * 0.2 + a)], fill=(60, 220, 140, 255))
    d.polygon([(W * 0.14, H * 0.78 + a), (W * 0.14 + a, H * 0.78 - a), (W * 0.14 - a, H * 0.78 - a)], fill=(255, 90, 110, 255))
    return L


def _gb_rocket(W, H, k, th):
    L, d = _gbl(W, H)
    _gb_stars(d, W, H, 80, 4, (255, 255, 255), 1.8, k, 1.0)
    st = H * 0.1
    x = 0.0
    while x < W:
        d.line((x, 0, x, H), fill=(150, 130, 255, 45), width=max(1, k // 2 + 1))
        x += st
    y = 0.0
    while y < H:
        d.line((0, y, W, y), fill=(150, 130, 255, 45), width=max(1, k // 2 + 1))
        y += st
    pts = [(W * 0.05 + t * W * 0.70, H * 0.92 - H * 0.78 * ((math.exp(3.2 * t) - 1) / (math.exp(3.2) - 1))) for t in [i / 60 for i in range(61)]]
    d.polygon(pts + [(W * 0.75, H * 0.92), (W * 0.05, H * 0.92)], fill=(255, 120, 50, 80))
    d.line(pts, fill=(255, 160, 80, 255), width=max(3, int(H * 0.014)), joint="curve")
    _gb_c(d, W * 0.12, H * 0.2, H * 0.1, (120, 90, 220, 255))
    _gb_c(d, W * 0.12 + H * 0.03, H * 0.2 - H * 0.02, H * 0.085, (150, 120, 245, 255))
    S = int(H * 0.62)
    lay, dd = _gp_layer(S)
    _draw_rocket(dd, S / 100, _GP)
    tmp = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    _gp_rot(tmp, lay, S, -32)
    ex, ey = pts[-1]
    _gb_over(L, tmp, ex - S / 2 + S * 0.05, ey - S / 2 + S * 0.12)
    return L


def _gb_door(W, H, k, th):
    """خلفية الدهليز: 3 أبواب مقوّسة بضوء دافي + شعلتين."""
    L, d = _gbl(W, H)
    _gb_stars(d, W, H, 40, 9, (255, 226, 170), 1.4, k, 0.8)
    for fx in (0.2, 0.5, 0.8):
        cx, w, top, by = W * fx, H * 0.46, H * 0.16, H * 0.94
        d.pieslice((cx - w / 2, top, cx + w / 2, top + w), 180, 360, fill=(255, 190, 80, 120))
        d.rectangle((cx - w / 2, top + w / 2, cx + w / 2, by), fill=(255, 190, 80, 120))
        d.pieslice((cx - w * 0.4, top + w * 0.1, cx + w * 0.4, top + w * 0.9), 180, 360, fill=(255, 236, 170, 150))
        d.rectangle((cx - w * 0.4, top + w / 2, cx + w * 0.4, by), fill=(255, 236, 170, 150))
    for fx in (0.35, 0.65):
        _gb_c(d, W * fx, H * 0.34, H * 0.05, (255, 150, 50, 200))
    return L


_GP2 = [(255, 214, 90), (255, 120, 170), (120, 200, 255), (150, 235, 150)]


# bg = تدرج الخلفية | acc = لون التمييز (إطار/عناوين) | glow = هالة الميدالية | inner = داخل الميدالية | aa = شفافية الصورة
_GT = {
    "wheel": dict(bg=[(0, (4, 30, 20)), (.55, (30, 8, 14)), (1, (6, 2, 6))], acc=(255, 96, 104), glow=(220, 40, 60), inner=(8, 40, 28), art=_gb_wheel, aa=.70),
    "slots": dict(bg=[(0, (30, 4, 52)), (.55, (62, 8, 56)), (1, (16, 2, 30))], acc=(255, 120, 200), glow=(255, 60, 170), inner=(50, 8, 70), art=_gb_slots, aa=.66),
    "cards": dict(bg=[(0, (4, 46, 30)), (.55, (3, 28, 20)), (1, (2, 12, 10))], acc=(90, 235, 160), glow=(30, 190, 110), inner=(6, 44, 30), art=_gb_cards, aa=.68),
    "math": dict(bg=[(0, (6, 28, 52)), (.55, (8, 22, 62)), (1, (4, 10, 30))], acc=(110, 190, 255), glow=(60, 140, 255), inner=(8, 30, 66), art=_gb_math, aa=.62),
    "riddle": dict(bg=[(0, (22, 8, 56)), (.55, (46, 18, 50)), (1, (60, 28, 14))], acc=(255, 190, 90), glow=(255, 150, 50), inner=(34, 12, 60), art=_gb_riddle, aa=.62),
    "sequence": dict(bg=[(0, (4, 36, 48)), (.55, (6, 24, 52)), (1, (4, 10, 28))], acc=(80, 220, 255), glow=(30, 180, 230), inner=(6, 40, 56), art=_gb_sequence, aa=.66),
    "memory": dict(bg=[(0, (40, 8, 66)), (.55, (62, 12, 78)), (1, (16, 6, 40))], acc=(255, 140, 220), glow=(220, 70, 220), inner=(50, 10, 80), art=_gb_memory, aa=.66),
    "lock": dict(bg=[(0, (30, 30, 40)), (.55, (46, 24, 14)), (1, (12, 10, 16))], acc=(255, 160, 70), glow=(255, 130, 30), inner=(40, 34, 40), art=_gb_lock, aa=.66),
    "duel": dict(bg=[(0, (50, 6, 16)), (.55, (30, 8, 36)), (1, (8, 14, 50))], acc=(255, 110, 120), glow=(220, 50, 90), inner=(40, 8, 40), art=_gb_duel, aa=.62),
    "camel": dict(bg=[(0, (92, 36, 12)), (.55, (62, 18, 26)), (1, (24, 8, 28))], acc=(255, 180, 70), glow=(255, 140, 40), inner=(62, 24, 14), art=_gb_camel, aa=.90),
    "typing": dict(bg=[(0, (2, 28, 26)), (.55, (4, 16, 32)), (1, (2, 8, 18))], acc=(70, 255, 200), glow=(30, 220, 170), inner=(4, 36, 36), art=_gb_typing, aa=.66),
    "puzzle": dict(bg=[(0, (62, 30, 6)), (.55, (14, 40, 52)), (1, (8, 14, 30))], acc=(255, 180, 80), glow=(60, 200, 190), inner=(30, 30, 40), art=_gb_puzzle, aa=.66),
    "scramble": dict(bg=[(0, (52, 8, 70)), (.55, (70, 12, 70)), (1, (20, 6, 42))], acc=(255, 130, 210), glow=(200, 80, 255), inner=(50, 10, 76), art=_gb_scramble, aa=.50),
    "trivia": dict(bg=[(0, (10, 28, 100)), (.55, (14, 22, 80)), (1, (6, 8, 36))], acc=(255, 214, 90), glow=(80, 130, 255), inner=(12, 30, 110), art=_gb_trivia, aa=.62),
    "bomb": dict(bg=[(0, (44, 8, 4)), (.55, (26, 6, 6)), (1, (8, 4, 4))], acc=(255, 150, 50), glow=(255, 90, 20), inner=(40, 10, 6), art=_gb_bomb, aa=.78),
    "revolver": dict(bg=[(0, (28, 28, 36)), (.55, (46, 8, 12)), (1, (10, 8, 12))], acc=(255, 84, 84), glow=(230, 40, 40), inner=(32, 30, 38), art=_gb_revolver, aa=.66),
    "mafia": dict(bg=[(0, (22, 12, 30)), (.55, (40, 8, 20)), (1, (8, 4, 10))], acc=(230, 70, 90), glow=(190, 30, 60), inner=(30, 10, 24), art=_gb_mafia, aa=.82),
    "spy": dict(bg=[(0, (2, 34, 28)), (.55, (4, 22, 30)), (1, (2, 10, 14))], acc=(70, 255, 170), glow=(30, 220, 140), inner=(4, 40, 34), art=_gb_spy, aa=.66),
    "bulb": dict(bg=[(0, (10, 20, 70)), (.55, (30, 22, 60)), (1, (50, 36, 10))], acc=(255, 220, 90), glow=(255, 200, 50), inner=(16, 26, 80), art=_gb_bulb, aa=.64),
    "ankh": dict(bg=[(0, (10, 2, 20)), (.55, (30, 7, 54)), (1, (8, 1, 16))], acc=(197, 95, 255), glow=(165, 45, 238), inner=(34, 10, 62), art=_gb_ankh, aa=.55),
    "flip": dict(bg=[(0, (56, 34, 6)), (.55, (30, 16, 26)), (1, (10, 8, 26))], acc=(255, 205, 90), glow=(255, 180, 40), inner=(60, 36, 8), art=_gb_flip, aa=.70),
    "hilo": dict(bg=[(0, (6, 40, 48)), (.55, (10, 24, 56)), (1, (14, 8, 36))], acc=(110, 235, 180), glow=(40, 200, 150), inner=(8, 44, 50), art=_gb_hilo, aa=.66),
    "door": dict(bg=[(0, (40, 22, 8)), (.55, (26, 14, 6)), (1, (10, 6, 3))], acc=(255, 196, 84), glow=(255, 160, 50), inner=(40, 24, 8), art=_gb_door, aa=.70),
    "rocket": dict(bg=[(0, (12, 8, 52)), (.55, (40, 10, 56)), (1, (10, 4, 26))], acc=(255, 150, 80), glow=(255, 110, 50), inner=(24, 12, 64), art=_gb_rocket, aa=.70),
    "counting": dict(bg=[(0, (8, 30, 70)), (1, (6, 12, 40))], acc=(120, 190, 255), glow=(60, 140, 255), inner=(10, 32, 76), art=_gb_numbers, aa=.45),
    "chain": dict(bg=[(0, (50, 10, 62)), (1, (18, 8, 44))], acc=(255, 130, 210), glow=(200, 80, 255), inner=(46, 10, 70), art=_gb_chain, aa=.58),
    "shop": dict(bg=[(0, (62, 22, 16)), (1, (26, 8, 28))], acc=(255, 150, 110), glow=(255, 110, 70), inner=(60, 20, 20), art=_gb_mark("shop", _GP2), aa=.28),
    "gift": dict(bg=[(0, (66, 10, 50)), (1, (24, 8, 46))], acc=(255, 130, 170), glow=(255, 80, 150), inner=(62, 10, 54), art=_gb_mark("gift", _GP2), aa=.30),
    "bank": dict(bg=[(0, (8, 40, 34)), (1, (6, 16, 28))], acc=(100, 235, 180), glow=(40, 200, 140), inner=(8, 44, 38), art=_gb_mark("bank", [(255, 214, 90), (120, 240, 190)]), aa=.28),
    "trophy": dict(bg=[(0, (66, 44, 8)), (1, (30, 14, 24))], acc=(255, 210, 90), glow=(255, 180, 40), inner=(64, 40, 8), art=_gb_mark("trophy", [(255, 214, 90), (255, 240, 170)]), aa=.30),
    "ticket": dict(bg=[(0, (58, 12, 60)), (1, (20, 8, 40))], acc=(255, 140, 230), glow=(240, 80, 220), inner=(56, 12, 62), art=_gb_mark("ticket", _GP2), aa=.30),
    "transfer": dict(bg=[(0, (8, 38, 60)), (1, (6, 14, 40))], acc=(100, 210, 255), glow=(50, 170, 255), inner=(8, 40, 66), art=_gb_mark("transfer", [(120, 210, 255), (255, 214, 90)]), aa=.28),
}


def _game_theme(kind: str) -> dict:
    th = _GT.get(kind) or _GT["ankh"]
    return th


def _lerp_rgb(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _game_scene(W: int, H: int, k: int, kind: str, scrim: tuple = (20, 150), bg_alpha: int | None = None) -> "Image.Image":
    """خلفية اللعبة كاملة (RGBA): تدرج ألوان + صورة اللعبة + تعتيم بيزيد ناحية النص (scrim = شفافية الشمال/اليمين 0..255)."""
    th = _game_theme(kind)
    ba = GAME_BG_ALPHA if bg_alpha is None else bg_alpha
    f = ba / 255
    img = _lux_diag_gradient((W, H), th["bg"]).convert("RGBA")
    img.putalpha(Image.new("L", (W, H), ba))
    try:
        art = th["art"](W, H, k, th)
        art.putalpha(art.getchannel("A").point(lambda v, a=th.get("aa", .55) * GAME_ART_OPACITY: int(v * a)))
        img.alpha_composite(art)
    except Exception:
        log.exception("Game theme art failed: %s", kind)
    a_l, a_r = int(scrim[0] * f), int(scrim[1] * f)
    grad = Image.linear_gradient("L").rotate(90).resize((W, H))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ov.putalpha(grad.point(lambda v: int(a_l + (a_r - a_l) * v / 255)))
    img.alpha_composite(ov)
    return img


def _gc_medal(img: "Image.Image", cx: int, cy: int, R: int, kind: str, k: int, inner: tuple = (34, 10, 62), glow: tuple = (165, 45, 238)) -> None:
    """ميدالية دهب بإطار مسنّن، وجواها أيقونة اللعبة على خلفية بنفسجي غامق."""
    W, H = img.size
    c = R + 2
    layer = Image.new("RGBA", (2 * c, 2 * c), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.ellipse((c - R, c - R, c + R, c + R), fill=(120, 78, 14, 255))
    ld.ellipse((c - R + 5 * k, c - R + 5 * k, c + R - 5 * k, c + R - 5 * k), fill=(176, 120, 28, 255))
    fr = R - 13 * k
    grad = Image.radial_gradient("L").resize((2 * fr, 2 * fr), Image.Resampling.BICUBIC)
    face = Image.composite(Image.new("RGB", (2 * fr, 2 * fr), (214, 150, 40)), Image.new("RGB", (2 * fr, 2 * fr), (255, 226, 130)), grad)
    m = Image.new("L", (4 * fr, 4 * fr), 0)
    ImageDraw.Draw(m).ellipse((0, 0, 4 * fr - 1, 4 * fr - 1), fill=255)
    layer.paste(face, (c - fr, c - fr), m.resize((2 * fr, 2 * fr), Image.Resampling.LANCZOS))
    for i in range(72):
        a = math.radians(i * 5)
        r0, r1 = R - 9 * k, R - 5.5 * k
        ld.line((c + r0 * math.cos(a), c + r0 * math.sin(a), c + r1 * math.cos(a), c + r1 * math.sin(a)),
                fill=(120, 78, 14, 170), width=max(1, k))
    ri = R - 34 * k
    ld.ellipse((c - ri - 4 * k, c - ri - 4 * k, c + ri + 4 * k, c + ri + 4 * k), fill=(150, 104, 20, 255))
    ld.ellipse((c - ri, c - ri, c + ri, c + ri), fill=tuple(inner) + (255,))
    img.alpha_composite(layer, (cx - c, cy - c))
    img.alpha_composite(_bglow((W, H), (cx, cy), int(ri * 0.85), tuple(glow), 110, ri * 0.55))
    # لمعة خفيفة على الدايرة الجوانية
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).arc((cx - ri + 6 * k, cy - ri + 6 * k, cx + ri - 6 * k, cy + ri - 6 * k), 200, 250,
                           fill=(255, 255, 255, 60), width=3 * k)
    img.alpha_composite(sh)
    gpx = int(ri * 1.45)
    img.alpha_composite(_game_glyph(kind, gpx), (cx - gpx // 2, cy - gpx // 2))


def _gc_plaque(img: "Image.Image", cx: int, cy: int, text: str, k: int) -> None:
    """لافتة دهب صغيرة تحت الميدالية (المضاعف أو النتيجة)."""
    d0 = ImageDraw.Draw(img)
    t = _sh(text)
    font = _fit_cairo(d0, t, 200 * k, 28 * k, "bold")
    tw = d0.textlength(t, font=font)
    w, h = int(max(150 * k, tw + 64 * k)), 44 * k
    plate = _lux_diag_gradient((w, h), [(0, (255, 236, 160)), (0.5, (236, 190, 70)), (1, (176, 120, 28))]).convert("RGBA")
    m = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), radius=h, fill=255)
    plate.putalpha(m.resize((w, h), Image.Resampling.LANCZOS))
    img.alpha_composite(plate, (cx - w // 2, cy - h // 2))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2), radius=h // 2, outline=(120, 78, 14, 255), width=2 * k)
    _gt(d, t, font, (46, 22, 4, 255), cy=cy, cx=cx)


def _signed(n: int) -> str:
    return f"+{_fmt_coins(n)}" if n > 0 else (_fmt_coins(n) if n < 0 else "0")

"""كروت الفعاليات (خزنة الفراعنة): كارت الفعالية الشغالة + كارت كشف الفايزين. ذهبي فاخر وبسيط، ومن غير صناديق."""
from __future__ import annotations

import io
import math
import random

from pharaohs.cards.base import _fit_font, _lerp_color, clean_name, get_font, render_limited, shape
from pharaohs.cards.podium import _ring_avatar
from pharaohs.pil_compat import CARD_AVAILABLE, Image, ImageDraw, ImageFilter

EVENT_TITLE = "خزنة الفراعنة"

GOLD = (255, 205, 72)
GOLD_DEEP = (176, 118, 10)
GOLD_PALE = (255, 238, 186)
CREAM = (255, 247, 226)

W, H = 1000, 500
S = 2   # الرسم بالضعف وبعدين بيتصغّر عشان الحواف تطلع ناعمة


def _layer(w: int, h: int) -> "Image.Image":
    return Image.new("RGBA", (w, h), (0, 0, 0, 0))


def _background(w: int, h: int, glow_y: int, seed: int) -> "Image.Image":
    """خلفية سودا بدفا دهبي في النص + أشعة + أهرامات خفيفة تحت + نجوم."""
    cx = w // 2
    edge = Image.new("RGB", (w, h), (3, 2, 0))
    mid = Image.new("RGB", (w, h), (84, 52, 4))
    radial = Image.radial_gradient("L").resize((w, h), Image.Resampling.BICUBIC).point(lambda v: min(255, int(v * 1.3)))
    img = Image.composite(edge, mid, radial).convert("RGBA")

    rays = _layer(w, h)
    rd = ImageDraw.Draw(rays)
    n = 40
    for i in range(n):
        a0 = math.radians(i * 360 / n)
        a1 = a0 + math.radians(360 / n * 0.4)
        R = w
        rd.polygon([(cx, glow_y), (cx + R * math.cos(a0), glow_y + R * math.sin(a0)), (cx + R * math.cos(a1), glow_y + R * math.sin(a1))],
                   fill=GOLD + ((30 if i % 2 else 14),))
    rays = rays.filter(ImageFilter.GaussianBlur(3 * S))
    fade = Image.radial_gradient("L").resize((w, h), Image.Resampling.BICUBIC).point(lambda v: max(0, 255 - int(v * 1.4)))
    rays.putalpha(Image.composite(rays.getchannel("A"), Image.new("L", (w, h), 0), fade))
    img = Image.alpha_composite(img, rays)

    py = _layer(w, h)                                   # أهرامات بعيدة تحت
    pd = ImageDraw.Draw(py)
    for px, bw, bh, a in ((0.14, 420, 190, 38), (0.86, 460, 215, 44), (0.5, 560, 120, 26), (0.30, 250, 100, 30), (0.70, 280, 110, 30)):
        x = int(w * px)
        pd.polygon([(x, h - bh * S // 2 * 1), (x + bw * S // 2, h), (x - bw * S // 2, h)], fill=GOLD_DEEP + (a,))
    img = Image.alpha_composite(img, py)

    rnd = random.Random(seed)
    sp = _layer(w, h)
    sd = ImageDraw.Draw(sp)
    for _ in range(60):
        x, y = rnd.randint(40 * S, w - 40 * S), rnd.randint(30 * S, h - 30 * S)
        r = rnd.choice((2, 2, 3, 4)) * S // 2 + 1
        sd.ellipse((x - r, y - r, x + r, y + r), fill=GOLD_PALE + (rnd.randint(60, 170),))
    for _ in range(9):
        x, y, r = rnd.randint(60 * S, w - 60 * S), rnd.randint(40 * S, h - 40 * S), rnd.randint(8, 15) * S
        sd.line((x - r, y, x + r, y), fill=GOLD_PALE + (170,), width=S)
        sd.line((x, y - r, x, y + r), fill=GOLD_PALE + (170,), width=S)
    return Image.alpha_composite(img, sp.filter(ImageFilter.GaussianBlur(0.5 * S)))


def _frame(img: "Image.Image") -> None:
    """إطار مزدوج رفيع بزوايا معينات."""
    w, h = img.size
    d = ImageDraw.Draw(img)
    for inset, a, wd in ((18 * S, 200, 2 * S), (30 * S, 90, S)):
        d.rounded_rectangle((inset, inset, w - inset, h - inset), radius=22 * S, outline=GOLD + (a,), width=wd)
    for x, y in ((18 * S, 18 * S), (w - 18 * S, 18 * S), (18 * S, h - 18 * S), (w - 18 * S, h - 18 * S)):
        r = 9 * S
        d.polygon([(x, y - r), (x + r, y), (x, y + r), (x - r, y)], fill=GOLD_PALE + (255,))


def _divider(img: "Image.Image", cx: int, y: int, half: int) -> None:
    """خط ذهبي بيتلاشى للطرفين وفي نصه معين."""
    d = ImageDraw.Draw(img)
    for sign in (-1, 1):
        for i in range(half):
            t = i / half
            d.line((cx + sign * (14 * S + i), y, cx + sign * (14 * S + i), y + S - 1), fill=GOLD + (int(210 * (1 - t)),))
    r = 7 * S
    d.polygon([(cx, y - r), (cx + r, y), (cx, y + r), (cx - r, y)], fill=GOLD_PALE + (255,))


def _gold_text(img: "Image.Image", xy: tuple, text: str, font, *, glow: int = 16) -> None:
    """نص دهبي معدني (تدرّج رأسي) بهالة وظل."""
    d = ImageDraw.Draw(img)
    bb = d.textbbox(xy, text, font=font, anchor="mm")
    layer = _layer(*img.size)
    ImageDraw.Draw(layer).text(xy, text, font=font, fill=GOLD + (255,), anchor="mm")
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(glow * S)))
    sh = _layer(*img.size)
    ImageDraw.Draw(sh).text((xy[0], xy[1] + 5 * S), text, font=font, fill=(0, 0, 0, 230), anchor="mm")
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(4 * S)))
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).text(xy, text, font=font, fill=255, anchor="mm")
    top, bot = bb[1], max(bb[3], bb[1] + 1)
    grad = _layer(*img.size)
    gd = ImageDraw.Draw(grad)
    for y in range(top, bot + 1):
        t = (y - top) / (bot - top)
        col = _lerp_color(CREAM, GOLD, t * 1.6) if t < 0.62 else _lerp_color(GOLD, GOLD_DEEP, (t - 0.62) / 0.38)
        gd.line((bb[0], y, bb[2], y), fill=col + (255,))
    grad.putalpha(mask)
    img.alpha_composite(grad)


def _label(img: "Image.Image", cx: int, y: int, text: str, size: int, color: tuple, max_w: int, weight: str = "bold") -> None:
    d = ImageDraw.Draw(img)
    t = shape(clean_name(text) or "-")
    font = _fit_font(d, t, max_w, size, weight)
    sh = _layer(*img.size)
    ImageDraw.Draw(sh).text((cx, y + 3 * S), t, font=font, fill=(0, 0, 0, 200), anchor="mm")
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(3 * S)))
    d.text((cx, y), t, font=font, fill=color + (255,), anchor="mm")


def _finish(img: "Image.Image", size: tuple[int, int]) -> bytes:
    w, h = img.size
    vig = Image.radial_gradient("L").resize((w, h), Image.Resampling.BICUBIC).point(lambda v: max(0, int((v - 150) * 1.1)))
    dark = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    dark.putalpha(vig)
    img = Image.alpha_composite(img, dark)
    out = img.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()


# ═════════════════════════════ كارت الفعالية الشغالة ═════════════════════════════
def render_event_card(name: str, prize: int, winners: int) -> bytes:
    """الجايزة بخط دهبي كبير في النص، واسم الفعالية تحتها، وعدد الفايزين."""
    w, h = W * S, H * S
    cx = w // 2
    img = _background(w, h, 215 * S, seed=prize % 97 + 3)

    glow = _layer(w, h)
    ImageDraw.Draw(glow).ellipse((cx - 330 * S, 215 * S - 120 * S, cx + 330 * S, 215 * S + 120 * S), fill=GOLD + (70,))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(60 * S)))

    _label(img, cx, 70 * S, EVENT_TITLE, 36 * S, GOLD_PALE, 520 * S)
    d = ImageDraw.Draw(img)
    for sign in (-1, 1):                                  # خطين زخرفيين جنب العنوان
        d.line((cx + sign * 190 * S, 70 * S, cx + sign * 330 * S, 70 * S), fill=GOLD + (190,), width=2 * S)
        r = 6 * S
        x = cx + sign * 340 * S
        d.polygon([(x, 70 * S - r), (x + r, 70 * S), (x, 70 * S + r), (x - r, 70 * S)], fill=GOLD_PALE + (255,))

    num = f"{prize:,}"
    font = _fit_font(d, num, 760 * S, 168 * S, "bold")
    _gold_text(img, (cx, 205 * S), num, font, glow=18)
    _label(img, cx, 298 * S, "جنيه", 38 * S, GOLD_PALE, 300 * S)

    _divider(img, cx, 352 * S, 300 * S)
    _label(img, cx, 402 * S, name, 50 * S, (255, 255, 255), 800 * S)
    sub = "الفايز واحد وياخد الجايزة كلها" if winners == 1 else f"{winners} فايزين والجايزة بتتقسم بينهم"
    _label(img, cx, 452 * S, sub, 27 * S, GOLD_PALE, 800 * S, "regular")
    _frame(img)
    return _finish(img, (W, H))


# ═════════════════════════════ كارت كشف الفايزين ═════════════════════════════
def render_winners_card(name: str, each: int, winners: list[dict]) -> bytes:
    """الخزنة اتفتحت: الفايزين بصورهم وأسمائهم. winners = [{"name", "avatar": bytes|None}]."""
    n = len(winners)
    two_rows = n > 5
    h0 = 640 if two_rows else 500
    w, h = W * S, h0 * S
    cx = w // 2
    img = _background(w, h, 150 * S, seed=n * 7 + 5)

    glow = _layer(w, h)
    ImageDraw.Draw(glow).ellipse((cx - 300 * S, 40 * S, cx + 300 * S, 220 * S), fill=GOLD + (60,))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(55 * S)))

    d = ImageDraw.Draw(img)
    title = shape("الخزنة اتفتحت")
    _gold_text(img, (cx, 82 * S), title, _fit_font(d, title, 700 * S, 86 * S, "bold"), glow=14)
    _label(img, cx, 150 * S, f"لكل فايز  {each:,}  جنيه", 36 * S, GOLD_PALE, 800 * S)
    _divider(img, cx, 192 * S, 300 * S)

    rows = [winners[:5], winners[5:]] if two_rows else [winners]
    size = 112 if two_rows else (178 if n <= 3 else 142)
    row_h = 190 if two_rows else 250
    y0 = 235 + (size // 2 if not two_rows else size // 2)
    for r_i, row in enumerate(rows):
        if not row:
            continue
        gap = size + 38
        start = cx - (len(row) - 1) * gap * S // 2
        cy = (y0 + r_i * row_h) * S
        for i, wn in enumerate(row):
            x = start + i * gap * S
            av = _ring_avatar(wn.get("avatar"), size * S, GOLD, 6 * S)
            halo = _layer(w, h)
            ImageDraw.Draw(halo).ellipse((x - av.width // 2 - 8 * S, cy - av.height // 2 - 8 * S, x + av.width // 2 + 8 * S, cy + av.height // 2 + 8 * S), fill=GOLD + (90,))
            img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(14 * S)))
            img.alpha_composite(av, (x - av.width // 2, cy - av.height // 2))
            _label(img, x, cy + av.height // 2 + 30 * S, wn["name"] or "عضو", (24 if two_rows else 28) * S, CREAM, (gap - 6) * S)
    _frame(img)
    return _finish(img, (W, h0))


# ═════════════════════════════ واجهة الكوج ═════════════════════════════
async def event_card_png(name: str, prize: int, winners: int) -> bytes | None:
    """None لو مكتبات الرسم مش متثبتة أو الرسم فشل (الفعالية بتشتغل من غير صورة)."""
    if not CARD_AVAILABLE:
        return None
    try:
        return await render_limited(render_event_card, name, prize, winners)
    except Exception:
        from pharaohs.logsetup import log
        log.exception("Event card failed to render")
        return None


async def winners_card_png(name: str, each: int, winners: list[dict]) -> bytes | None:
    if not CARD_AVAILABLE or not winners:
        return None
    try:
        return await render_limited(render_winners_card, name, each, winners)
    except Exception:
        from pharaohs.logsetup import log
        log.exception("Winners card failed to render")
        return None

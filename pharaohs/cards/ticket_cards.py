"""صور نظام التذاكر: بانر اللوحة التلقائي + كارت الترحيب جوه كل تذكرة (بلون التذاكر اللي الإدارة حددته)."""
from __future__ import annotations

import io
import random

from pharaohs.cards.base import _fit_font, clean_name, get_font, shape
from pharaohs.cards.podium import _ring_avatar, _vgradient
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter

GOLD = (255, 213, 74)
TEXT = (244, 240, 255)
MUTED = (170, 164, 205)


def _rgb(color: int) -> tuple[int, int, int]:
    return (color >> 16) & 255, (color >> 8) & 255, color & 255


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def _glow(canvas: "Image.Image", cx: int, cy: int, r: int, color: tuple[int, int, int], alpha: int) -> None:
    layer = Image.new("RGBA", (r * 4, r * 4), (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse((r, r, r * 3, r * 3), fill=color + (alpha,))
    layer = layer.filter(ImageFilter.GaussianBlur(r * 0.5))
    canvas.alpha_composite(layer, (cx - r * 2, cy - r * 2))


def _outline(canvas: "Image.Image", box: tuple[int, int, int, int], radius: int, color: tuple[int, int, int], alpha: int, width: int) -> None:
    x0, y0, x1, y1 = box
    layer = Image.new("RGBA", (x1 - x0 + 2, y1 - y0 + 2), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle((0, 0, x1 - x0, y1 - y0), radius=radius, outline=color + (alpha,), width=width)
    canvas.alpha_composite(layer, (x0, y0))


def _ticket_icon(h: int, color: tuple[int, int, int]) -> "Image.Image":
    """أيقونة تذكرة مرسومة (بحواف مقطوعة وخط تثقيب ونجمة)، مايلة شوية."""
    w = int(h * 1.55)
    big = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    top = _mix(color, (255, 255, 255), 0.25)
    for y in range(h):   # تدرّج رأسي جوه الجسم
        t = y / h
        d.line([(0, y), (w, y)], fill=_mix(top, _mix(color, (0, 0, 0), 0.35), t) + (255,))
    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(h * 0.16), fill=255)
    r = int(h * 0.17)
    for cx in (0, w):   # قطع نصف دايرة من الجانبين
        md.ellipse((cx - r, h // 2 - r, cx + r, h // 2 + r), fill=0)
    big.putalpha(mask)
    d = ImageDraw.Draw(big)
    px = int(w * 0.70)
    for y in range(int(h * 0.12), int(h * 0.90), int(h * 0.11)):   # خط التثقيب
        d.rounded_rectangle((px - 5, y, px + 5, y + int(h * 0.055)), radius=4, fill=(255, 255, 255, 190))
    cx, cy, R = int(w * 0.34), h // 2, int(h * 0.27)   # نجمة
    pts = []
    import math
    for k in range(10):
        ang = -math.pi / 2 + k * math.pi / 5
        rad = R if k % 2 == 0 else R * 0.42
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    d.polygon(pts, fill=(255, 255, 255, 235))
    return big.rotate(10, resample=Image.Resampling.BICUBIC, expand=True)


def _stars(canvas: "Image.Image", seed: int, n: int) -> None:
    rnd = random.Random(seed)
    d = ImageDraw.Draw(canvas)
    w, h = canvas.size
    for _ in range(n):
        x, y, s = rnd.randrange(w), rnd.randrange(h), rnd.choice((2, 2, 3, 4))
        a = rnd.randrange(40, 140)
        d.ellipse((x, y, x + s, y + s), fill=(255, 255, 255, a))


def _png(img: "Image.Image", size: tuple[int, int]) -> bytes:
    out = img.convert("RGB").resize(size, Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()


def render_panel_banner(title: str, subtitle: str, labels: list[str], color: int) -> bytes:
    """بانر 1280×400 للوحة التذاكر: أيقونة، العنوان، اسم السيرفر، وأنواع التذاكر كشرايح."""
    W, H = 2560, 800
    acc = _rgb(color)
    canvas = _vgradient(W, H, _mix(acc, (10, 8, 30), 0.82), (7, 7, 20)).convert("RGBA")
    _glow(canvas, 520, 400, 520, acc, 120)
    _glow(canvas, W - 300, 150, 420, _mix(acc, (255, 255, 255), 0.3), 55)
    _stars(canvas, 11, 90)
    icon = _ticket_icon(380, acc)
    _glow(canvas, 560, 410, 260, _mix(acc, (255, 255, 255), 0.25), 130)
    canvas.alpha_composite(icon, (560 - icon.width // 2, 400 - icon.height // 2))
    _outline(canvas, (24, 24, W - 25, H - 25), 80, acc, 230, 6)
    _outline(canvas, (46, 46, W - 47, H - 47), 66, _mix(acc, (255, 255, 255), 0.4), 60, 2)
    d = ImageDraw.Draw(canvas)
    rx = W - 150
    t = shape(clean_name(title)) or shape("مركز التذاكر")
    f = _fit_font(d, t, 1250, 170, "bold")
    d.text((rx, 250), t, font=f, fill=TEXT + (255,), anchor="rm")
    st = shape(clean_name(subtitle))
    if st:
        d.text((rx, 395), st, font=_fit_font(d, st, 1250, 72, "regular"), fill=GOLD + (255,), anchor="rm")
    d.rounded_rectangle((rx - 360, 450, rx, 458), radius=4, fill=acc + (255,))
    x = rx
    for lab in labels[:5]:   # شرايح أنواع التذاكر من اليمين لليسار
        txt = shape(clean_name(lab))
        if not txt:
            continue
        font = get_font(52, "regular")
        tw = d.textbbox((0, 0), txt, font=font)[2]
        wchip = tw + 90
        if x - wchip < 1050:
            break
        d.rounded_rectangle((x - wchip, 520, x, 610), radius=45, fill=_mix(acc, (10, 8, 30), 0.6) + (255,), outline=acc + (255,), width=4)
        d.text((x - wchip / 2, 565), txt, font=font, fill=TEXT + (255,), anchor="mm")
        x -= wchip + 24
    return _png(canvas, (1280, 400))


def render_ticket_card(number: int, type_label: str, user_name: str, avatar: bytes | None, server: str, color: int) -> bytes:
    """كارت ترحيب 900×260 جوه التذكرة: صورة العضو، رقم التذكرة، نوعها، واسم السيرفر."""
    W, H = 1800, 520
    acc = _rgb(color)
    canvas = _vgradient(W, H, _mix(acc, (10, 8, 30), 0.84), (8, 8, 22)).convert("RGBA")
    _glow(canvas, 300, 260, 360, acc, 100)
    _stars(canvas, number, 45)
    icon = _ticket_icon(250, acc)
    canvas.alpha_composite(_faded(icon, 0.55), (270 - icon.width // 2, 270 - icon.height // 2))
    _outline(canvas, (18, 18, W - 19, H - 19), 64, acc, 220, 5)
    av = _ring_avatar(avatar, 250, acc, 10)
    canvas.alpha_composite(av, (W - 120 - av.width, H // 2 - av.height // 2))
    d = ImageDraw.Draw(canvas)
    rx = W - 120 - av.width - 60
    big = get_font(118, "bold")
    word = shape("تذكرة")
    d.text((rx, 170), word, font=big, fill=TEXT + (255,), anchor="rm")
    wlen = d.textbbox((0, 0), word, font=big)[2]
    d.text((rx - wlen - 28, 170), f"#{number:04d}", font=big, fill=GOLD + (255,), anchor="rm")   # الرقم اتجاهه شمال→يمين لوحده
    lab = shape(clean_name(type_label)) or shape("تذكرة")
    font = get_font(54, "bold")
    tw = d.textbbox((0, 0), lab, font=font)[2]
    d.rounded_rectangle((rx - tw - 80, 245, rx, 330), radius=42, fill=acc + (255,))
    d.text((rx - (tw + 80) / 2, 288), lab, font=font, fill=(255, 255, 255, 255), anchor="mm")
    nm = shape(clean_name(user_name) or "عضو")
    d.text((rx, 395), nm, font=_fit_font(d, nm, 900, 58, "regular"), fill=GOLD + (255,), anchor="rm")
    sv = shape(clean_name(server))
    if sv:
        d.text((rx, 458), sv, font=_fit_font(d, sv, 900, 40, "regular"), fill=MUTED + (255,), anchor="rm")
    return _png(canvas, (900, 260))


def _faded(img: "Image.Image", k: float) -> "Image.Image":
    r, g, b, a = img.split()
    return Image.merge("RGBA", (r, g, b, a.point(lambda v: int(v * k))))

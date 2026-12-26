"""كارت لوحة الشرف الأسبوعية: 3 أقسام (XP / ألعاب / ثروة) وأفضل 3 في كل قسم."""
from __future__ import annotations

import io

from pharaohs.cards.base import _fit_font, clean_name, get_font, shape
from pharaohs.cards.podium import PODIUM_RINGS, _ring_avatar, _text_center, _vgradient
from pharaohs.config.core import FOOTER
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter

GOLD = (255, 213, 74)
INK = (10, 10, 26)
TEXT = (244, 240, 255)
MUTED = (160, 154, 196)
ACCENTS = [(139, 92, 246), (56, 189, 248), (250, 176, 5)]   # لون كل قسم: بنفسجي / أزرق / دهبي

W, H = 3200, 1800   # بنرسم بالضعف وبعدين نصغّر (حواف ناعمة)


def _crown(d: ImageDraw.ImageDraw, cx: int, y: int, w: int, color: tuple) -> None:
    h = int(w * 0.62)
    x0, x1 = cx - w // 2, cx + w // 2
    pts = [(x0, y + h), (x0, y + h * 0.2), (x0 + w * 0.25, y + h * 0.55), (cx, y), (x1 - w * 0.25, y + h * 0.55),
           (x1, y + h * 0.2), (x1, y + h)]
    d.polygon(pts, fill=color + (255,))
    for px, py in ((x0, y + h * 0.2), (cx, y), (x1, y + h * 0.2)):
        d.ellipse((px - w * 0.05, py - w * 0.05, px + w * 0.05, py + w * 0.05), fill=color + (255,))


def _rr(canvas: "Image.Image", box: tuple, radius: int, fill: tuple | None = None, outline: tuple | None = None, width: int = 0) -> None:
    """مستطيل مدوّر شفاف (alpha) بيتدمج فوق الكانفس بدل ما يمسح اللي تحته."""
    x0, y0, x1, y1 = (int(v) for v in box)
    layer = Image.new("RGBA", (x1 - x0 + 2, y1 - y0 + 2), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle((0, 0, x1 - x0, y1 - y0), radius=radius, fill=fill, outline=outline, width=width)
    canvas.alpha_composite(layer, (x0, y0))


def _glow(canvas: "Image.Image", cx: int, cy: int, r: int, color: tuple, alpha: int) -> None:
    layer = Image.new("RGBA", (r * 4, r * 4), (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse((r, r, r * 3, r * 3), fill=color + (alpha,))
    layer = layer.filter(ImageFilter.GaussianBlur(r * 0.55))
    canvas.alpha_composite(layer, (cx - r * 2, cy - r * 2))


def render_weekly_board(title: str, subtitle: str, panels: list[dict]) -> bytes:
    """panels = [{"title", "unit", "entries": [{"name","value","avatar"} ×≤3 بالترتيب]}] (لحد 3 أقسام). بترجع PNG."""
    canvas = _vgradient(W, H, (22, 18, 52), (8, 8, 20)).convert("RGBA")
    _glow(canvas, W // 2, 260, 700, (120, 80, 255), 70)
    _glow(canvas, 380, 1500, 600, (56, 189, 248), 40)
    _glow(canvas, W - 380, 1500, 600, (250, 176, 5), 40)
    _rr(canvas, (28, 28, W - 29, H - 29), 90, outline=GOLD + (210,), width=6)
    _rr(canvas, (52, 52, W - 53, H - 53), 74, outline=GOLD + (70,), width=2)
    d = ImageDraw.Draw(canvas)

    # الهيدر
    t = shape(clean_name(title))
    _text_center(d, W / 2, 150, t, _fit_font(d, t, W - 500, 120, "bold"), GOLD + (255,))
    st = shape(clean_name(subtitle))
    _text_center(d, W / 2, 262, st, _fit_font(d, st, W - 700, 52, "regular"), MUTED + (255,))
    d.rounded_rectangle((W / 2 - 160, 318, W / 2 + 160, 326), radius=4, fill=GOLD + (255,))

    n = max(1, len(panels))
    gap, margin = 70, 130
    pw = (W - 2 * margin - gap * (n - 1)) // n
    top = 370
    bottom = top + 1260
    for pi, panel in enumerate(panels):
        x0 = margin + pi * (pw + gap)
        cx = x0 + pw // 2
        accent = ACCENTS[pi % len(ACCENTS)]
        _rr(canvas, (x0, top, x0 + pw, bottom), 60, fill=(255, 255, 255, 14), outline=accent + (160,), width=4)
        # عنوان القسم
        _rr(canvas, (x0 + 120, top + 50, x0 + pw - 120, top + 150), 50, fill=accent + (60,), outline=accent + (200,), width=3)
        d = ImageDraw.Draw(canvas)
        pt = shape(clean_name(panel["title"]))
        _text_center(d, cx, top + 100, pt, _fit_font(d, pt, pw - 300, 62, "bold"), TEXT + (255,))

        entries = panel.get("entries") or []
        if not entries:
            msg = shape("لا يوجد نشاط هذا الأسبوع")
            _text_center(d, cx, (top + bottom) / 2, msg, _fit_font(d, msg, pw - 160, 54, "regular"), MUTED + (255,))
            continue

        # المركز الأول (كبير)
        e = entries[0]
        _glow(canvas, cx, top + 455, 250, PODIUM_RINGS[0], 90)
        av = _ring_avatar(e.get("avatar"), 300, PODIUM_RINGS[0], 14)
        canvas.alpha_composite(av, (cx - av.width // 2, top + 290))
        d = ImageDraw.Draw(canvas)
        _crown(d, cx, top + 178, 160, GOLD)
        nm = shape(clean_name(e["name"]) or "عضو")
        _text_center(d, cx, top + 690, nm, _fit_font(d, nm, pw - 160, 76, "bold"), TEXT + (255,))
        val = shape(str(e["value"]))
        _text_center(d, cx, top + 775, val, _fit_font(d, val, pw - 200, 60, "bold"), GOLD + (255,))

        # المركزين التاني والتالت (صفوف)
        for k in (1, 2):
            y = top + 860 + (k - 1) * 195
            _rr(canvas, (x0 + 50, y, x0 + pw - 50, y + 170), 44, fill=(255, 255, 255, 14))
            if k >= len(entries):
                continue
            d = ImageDraw.Draw(canvas)
            e = entries[k]
            ring = PODIUM_RINGS[k]
            av = _ring_avatar(e.get("avatar"), 120, ring, 8)
            canvas.alpha_composite(av, (x0 + 80, y + 85 - av.height // 2))
            d = ImageDraw.Draw(canvas)
            d.ellipse((x0 + 66, y + 6, x0 + 66 + 60, y + 6 + 60), fill=ring + (255,))
            _text_center(d, x0 + 96, y + 36, str(k + 1), get_font(38, "bold"), INK + (255,))
            tx0 = x0 + 80 + av.width + 30
            tcx = (tx0 + x0 + pw - 70) / 2
            tw = x0 + pw - 70 - tx0
            nm = shape(clean_name(e["name"]) or "عضو")
            _text_center(d, tcx, y + 62, nm, _fit_font(d, nm, tw, 54, "bold"), TEXT + (255,))
            val = shape(str(e["value"]))
            _text_center(d, tcx, y + 122, val, _fit_font(d, val, tw, 46, "regular"), ring + (255,))

    ft = shape(clean_name(FOOTER.replace("𓂀", "")).strip() or "الفراعنة")
    _text_center(d, W / 2, H - 100, ft, get_font(40, "regular"), MUTED + (255,))
    out = canvas.resize((W // 2, H // 2), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()

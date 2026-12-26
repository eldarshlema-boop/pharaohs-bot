"""كارت المتصدرين (البوديوم) ومساعدات الأفاتار."""
from __future__ import annotations

import io

from pharaohs.cards.base import _fit_font, clean_name, get_font, shape
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter


# ═════════════════════════════ لوحة الشرف (صورة البوديوم) ═════════════════════════════
PODIUM_RINGS = [(255, 213, 74), (207, 216, 220), (227, 154, 91)]   # ذهبي / فضي / برونزي


def _round_avatar_plain(data: bytes | None, size: int) -> "Image.Image":
    av = None
    if data:
        try:
            av = Image.open(io.BytesIO(data)).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
        except Exception:
            av = None
    if av is None:
        av = Image.new("RGBA", (size, size), (58, 30, 110, 255))
        d = ImageDraw.Draw(av)
        d.ellipse((size * 0.33, size * 0.18, size * 0.67, size * 0.52), fill=(150, 120, 220, 255))
        d.ellipse((size * 0.18, size * 0.56, size * 0.82, size * 1.15), fill=(150, 120, 220, 255))
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    av.putalpha(mask.resize((size, size), Image.Resampling.LANCZOS))
    return av


def _ring_avatar(data: bytes | None, size: int, ring: tuple[int, int, int], ring_w: int) -> "Image.Image":
    total = size + ring_w * 2
    ss = 4
    big = Image.new("RGBA", (total * ss, total * ss), (0, 0, 0, 0))
    ImageDraw.Draw(big).ellipse((0, 0, total * ss - 1, total * ss - 1), fill=ring + (255,))
    out = big.resize((total, total), Image.Resampling.LANCZOS)
    out.alpha_composite(_round_avatar_plain(data, size), (ring_w, ring_w))
    return out


def _vgradient(w: int, h: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> "Image.Image":
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(h - 1, 1)
        d.line([(0, y), (w, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return img


def _text_center(draw, cx: float, cy: float, text: str, font, fill) -> None:
    box = draw.textbbox((0, 0), text, font=font)
    draw.text((cx - (box[2] - box[0]) / 2 - box[0], cy - (box[3] - box[1]) / 2 - box[1]), text, font=font, fill=fill)


def render_podium_card(panels: list[dict]) -> bytes:
    """بترسم بوديوم (لوحة شرف) لكل قسم: panels = [{"title", "entries": [{"name","value","avatar"} ×≤3 مرتبين بالمركز]}].
    بترجع PNG. الرسم بيتم بالضعف وبعدين بيتصغّر عشان الحواف تطلع ناعمة."""
    pw, height = 1120, 1100
    width = pw * len(panels)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    # خلفية داكنة بحواف مدوّرة
    bg = _vgradient(width, height, (36, 32, 54), (22, 20, 34)).convert("RGBA")
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius=70, fill=255)
    canvas.paste(bg, (0, 0), mask)

    bw, gap, depth, base_y = 300, 16, 56, 1020
    heights = {1: 490, 2: 380, 3: 300}
    order = [3, 1, 2]                      # 3 شمال، 1 النص، 2 يمين (زي الصورة)
    for pi, panel in enumerate(panels):
        x0 = pi * pw
        draw = ImageDraw.Draw(canvas)
        if pi:   # فاصل بين القسمين
            draw.line([(x0, 120), (x0, height - 120)], fill=(70, 64, 100, 255), width=3)
        title = shape(clean_name(panel["title"]) or "-")
        _text_center(draw, x0 + pw / 2, 78, title, _fit_font(draw, title, pw - 200, 66, "bold"), (232, 226, 255, 255))
        draw.rounded_rectangle((x0 + pw / 2 - 90, 128, x0 + pw / 2 + 90, 136), radius=4, fill=(139, 92, 246, 255))

        group_w = 3 * bw + 2 * gap + depth
        start = x0 + (pw - group_w) / 2
        entries = panel["entries"]
        for col, rank in enumerate(order):
            x = int(start + col * (bw + gap))
            h = heights[rank]
            top_y = base_y - h
            e = entries[rank - 1] if rank - 1 < len(entries) else None
            if e:
                top_c, bot_c, face, side = (136, 66, 248), (72, 28, 146), (178, 150, 255), (52, 20, 108)
            else:   # مركز فاضي
                top_c, bot_c, face, side = (74, 68, 98), (46, 42, 66), (96, 90, 122), (36, 33, 52)
            canvas.paste(_vgradient(bw, h, top_c, bot_c), (x, top_y))
            draw = ImageDraw.Draw(canvas)
            draw.polygon([(x, top_y), (x + bw, top_y), (x + bw + depth, top_y - depth), (x + depth, top_y - depth)], fill=face)
            draw.polygon([(x + bw, top_y), (x + bw + depth, top_y - depth), (x + bw + depth, base_y - depth), (x + bw, base_y)], fill=side)
            cx = x + bw / 2
            _text_center(draw, cx, top_y + (h + 13) / 2, str(rank), get_font(130, "bold"), (255, 255, 255, 255))
            if not e:
                continue
            name = shape(clean_name(e["name"]) or "عضو")
            _text_center(draw, cx, top_y + 44, name, _fit_font(draw, name, bw - 36, 46, "bold"), (240, 236, 255, 255))
            val = shape(str(e["value"]))
            _text_center(draw, cx, base_y - 40, val, _fit_font(draw, val, bw - 30, 40, "regular"), (214, 198, 255, 255))
            # الأفاتار فوق البلوك
            size = 220 if rank == 1 else 170
            ring_w = 10 if rank == 1 else 8
            av = _ring_avatar(e.get("avatar"), size, PODIUM_RINGS[rank - 1], ring_w)
            ax = int(cx + depth / 2 - av.width / 2)
            ay = top_y - depth - 14 - av.height
            if rank == 1:   # هالة ذهبية ورا الأول
                glow = Image.new("RGBA", (av.width + 160, av.height + 160), (0, 0, 0, 0))
                ImageDraw.Draw(glow).ellipse((40, 40, glow.width - 40, glow.height - 40), fill=(255, 213, 74, 90))
                glow = glow.filter(ImageFilter.GaussianBlur(34))
                canvas.alpha_composite(glow, (ax - 80, ay - 80))
            canvas.alpha_composite(av, (ax, ay))

    out = canvas.resize((width // 2, height // 2), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()

"""كارت المتجر وبانر المتجر."""
from __future__ import annotations

import io
import math
import random

from pharaohs.config.core import CARD_SUPERSAMPLE
from pharaohs.cards.base import (
    CARD_H,
    CARD_W,
    _diamond,
    _fade_hline,
    _fit_font,
    _grad_text,
    _lerp_color,
    get_font,
    get_logo,
    get_theme,
    shape,
)
from pharaohs.cards.game_glyphs import _game_glyph
from pharaohs.cards.levelup import _soft_glow
from pharaohs.cards.profile import _lux_over, _lux_under
from pharaohs.cards.server import _srv_icon
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter


# ═════════════════════════════ 🛒 كارت المتجر ═════════════════════════════
_SHOP_ICONS = {"xp": "bolt", "luck": "shield", "role": "crown", "style": "palette", "item": "gift"}


def render_shop_card(d: dict) -> bytes:
    """كارت المتجر (PNG جوه إيمبد): هيدر (لوجو + اسم المتجر + شعار) + رصيدك/عدد المنتجات + بلاطة لكل قسم (أيقونة، اسم، عدد، أقل سعر)
    + سطر إرشاد + سطر الإهداء والضريبة. d: groups=[{key,name,count,min}], coins (أو None), total, tax, gift."""
    theme = get_theme(SHOP_BANNER_THEME)
    LIGHT, ACCENT, DARK = theme.light, theme.accent, theme.dark
    LABEL = _lerp_color(theme.label, theme.bg_left, 0.22)
    white = (255, 255, 255)
    W, H = CARD_W, CARD_H
    img = Image.alpha_composite(_lux_under(theme.key).copy(), _lux_over(theme.key, W, H))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    tmp = ImageDraw.Draw(img)
    post: list[tuple] = []

    # ───── الهيدر ─────
    img.alpha_composite(_soft_glow((W, H), (894, 90), 62, ACCENT, 120, 20))
    img.alpha_composite(get_logo(84, 1.0, DARK, LIGHT), (852, 48))
    title = shape(SHOP_BANNER_TEXT)
    post.append(("name", (830, 88), title, _fit_font(tmp, title, 520, 58), "rs"))
    post.append(("text", (830, 128), shape("سوق الملوك.. فخامة تليق بالفراعنة"), get_font(22, "regular"), LIGHT, "rs"))
    # شارة الرصيد (أو عدد المنتجات لو الكارت عام)
    PILL_CX = (50 + 310) // 2 + 14   # منتصف الشارة بعد مساحة الأيقونة اللي على الشمال
    od.rounded_rectangle((50, 58, 310, 122), radius=32, fill=(4, 8, 28, 110), outline=LIGHT + (110,), width=2)
    if d.get("coins") is not None:
        label, value = "رصيدك", f"{d['coins']:,}"
        img.alpha_composite(_game_glyph("coin", 34), (66, 73))
    else:
        label, value = "المنتجات المتاحة", f"{d['total']:,}"
        post.append(("icon", "gift", 70, 76, 28))
    post.append(("text", (PILL_CX, 78), shape(label), get_font(17, "regular"), LABEL, "mm"))   # في منتصف الشارة
    post.append(("text", (PILL_CX, 104), shape(value), _fit_font(tmp, shape(value), 150, 30), white, "mm"))
    _fade_hline(ov, 50, 950, 158, LIGHT, 130, "bell")
    _diamond(od, W // 2, 159, 5, LIGHT + (240,))

    # ───── بلاطات الأقسام ─────
    groups = d["groups"][:5]
    n = max(len(groups), 1)
    gap = 16
    tw = min(int((900 - gap * (n - 1)) / n), 190)
    total_w = tw * n + gap * (n - 1)
    x_right = (W + total_w) // 2
    TY0, TY1 = 178, 378
    nf = get_font(21, "bold")
    for i, g in enumerate(groups):
        x1 = x_right - i * (tw + gap)
        x0 = x1 - tw
        cx = (x0 + x1) // 2
        od.rounded_rectangle((x0, TY0, x1, TY1), radius=26, fill=(4, 8, 28, 96), outline=LIGHT + (80,), width=2)
        od.rounded_rectangle((cx - 20, TY0 - 1, cx + 20, TY0 + 2), radius=2, fill=ACCENT + (255,))
        od.ellipse((cx - 33, TY0 + 16, cx + 33, TY0 + 82), fill=(0, 4, 18, 150), outline=LIGHT + (120,), width=2)
        post.append(("icon", _SHOP_ICONS.get(g["key"], "gift"), cx - 18, TY0 + 31, 36))
        words, lines, cur = g["name"].split(), [], ""
        for wd in words:
            t = (cur + " " + wd).strip()
            if cur and tmp.textlength(shape(t), font=nf) > tw - 18:
                lines.append(cur)
                cur = wd
            else:
                cur = t
        lines.append(cur)
        if len(lines) > 2:   # أكتر من سطرين: الباقي بيتدمج في التاني ويتصغّر لحد ما يركب
            lines = [lines[0], " ".join(lines[1:])]
        ys = [TY0 + 108] if len(lines) == 1 else [TY0 + 102, TY0 + 126]
        for y, ln in zip(ys, lines):
            t = shape(ln)
            post.append(("text", (cx, y), t, _fit_font(tmp, t, tw - 18, 21), white, "mm"))
        post.append(("text", (cx, TY0 + 158), shape(f"{g['count']} منتج"), get_font(19, "regular"), LIGHT, "mm"))
        pt = shape(f"من {g['min']:,}")
        pf = get_font(17, "regular")
        pw = tmp.textlength(pt, font=pf)
        gx = cx - (pw + 24) / 2
        post.append(("coin", int(gx), TY0 + 169, 20))
        post.append(("text", (gx + 24 + pw, TY0 + 179), pt, pf, LABEL, "rm"))

    # ───── سطر الإرشاد + سطر الإهداء والضريبة ─────
    od.rounded_rectangle((50, 394, 950, 442), radius=24, fill=(4, 8, 28, 110), outline=LIGHT + (90,), width=2)
    guide = shape("اختار القسم من القوايم تحت ثم المنتج اللي يناسبك")
    gf = get_font(22, "bold")
    gw = tmp.textlength(guide, font=gf)
    post.append(("text", (W // 2 + gw / 2 + 4, 418), guide, gf, white, "rm"))
    post.append(("icon", "chevron", int(W // 2 - gw / 2 - 40), 406, 24))
    post.append(("icon", "chevron", int(W // 2 + gw / 2 + 16), 406, 24))
    foot = f"للإهداء: {d['gift']} @صاحبك كود_المنتج"
    if d.get("tax"):
        foot += f"   •   الأسعار شاملة الضريبة {d['tax']}%"
    post.append(("text", (W // 2, 464), shape(foot), get_font(18, "regular"), LABEL, "mm"))

    img.alpha_composite(ov)
    for item in post:
        k = item[0]
        if k == "text":
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
        elif k == "name":
            _, xy, text, font, anchor = item
            _grad_text(img, xy, text, font, anchor, white, _lerp_color(white, LIGHT, 0.5))
        elif k == "icon":
            _, ic, x, y, sz = item
            img.alpha_composite(_srv_icon(ic, sz, LIGHT), (int(x), int(y)))
        elif k == "coin":
            _, x, y, sz = item
            img.alpha_composite(_game_glyph("coin", sz), (x, y))
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()


SHOP_BANNER_TEXT = "متجر الفراعنة"   # النص اللي بيتكتب تحت اللوجو في صورة المتجر


SHOP_BANNER_THEME = "default"        # default = بنفسجي البوت. ممكن: gold / nile / desert / emerald / ruby / lapis


_SHOP_BANNER_CACHE: dict[str, bytes] = {}


def render_shop_banner(title: str = SHOP_BANNER_TEXT, subtitle: str = "", theme_key: str = SHOP_BANNER_THEME) -> bytes:
    """صورة المتجر الفخمة بألوان البوت (بنفسجي ملكي): أشعة + هالة + حلقة زخرفية حوالين اللوجو، وتحته متجر الفراعنة.
    الرسم بيتم بالضعف وبعدين بيتصغّر للنعومة. بترجع PNG."""
    S = CARD_SUPERSAMPLE
    W, H = CARD_W * S, CARD_H * S
    theme = get_theme(theme_key)
    cx, cy = W // 2, 200 * S
    rnd = random.Random(77)
    L, A, D = theme.light, theme.accent, theme.dark
    white = tuple(min(255, int(c + (255 - c) * 0.82)) for c in L)
    soft = tuple(min(255, int(c + (255 - c) * 0.45)) for c in L)

    def layer() -> "Image.Image":
        return Image.new("RGBA", (W, H), (0, 0, 0, 0))

    # خلفية: تدرج دائري من بنفسجي غامق في النص لأسود في الأطراف
    edge = Image.new("RGB", (W, H), (2, 0, 6))
    mid = tuple(min(255, int(c * 2.1) + 10) for c in theme.bg_right)
    radial = Image.radial_gradient("L").resize((W, H), Image.Resampling.BICUBIC)
    radial = radial.point(lambda v: min(255, int(v * 1.25)))
    img = Image.composite(edge, Image.new("RGB", (W, H), mid), radial).convert("RGBA")

    # أشعة ضوء طالعة من اللوجو
    rays = layer()
    rd = ImageDraw.Draw(rays)
    n = 36
    for i in range(n):
        a0 = math.radians(i * 360 / n)
        a1 = a0 + math.radians(360 / n * 0.42)
        R = 900 * S
        rd.polygon([(cx, cy), (cx + R * math.cos(a0), cy + R * math.sin(a0)), (cx + R * math.cos(a1), cy + R * math.sin(a1))],
                   fill=L + ((26 if i % 2 else 14),))
    rays = rays.filter(ImageFilter.GaussianBlur(3 * S))
    fade = Image.radial_gradient("L").resize((W, H), Image.Resampling.BICUBIC).point(lambda v: max(0, 255 - int(v * 1.35)))
    rays.putalpha(Image.composite(rays.getchannel("A"), Image.new("L", (W, H), 0), fade))
    img = Image.alpha_composite(img, rays)

    # شبكة معينات خفيفة
    ov = layer()
    od = ImageDraw.Draw(ov)
    step = 84 * S
    for gx in range(-step, W + step, step):
        for gy in range(-step, H + step, step):
            off = step // 2 if (gx // step) % 2 else 0
            x, y, r = gx, gy + off, 17 * S
            od.polygon([(x, y - r), (x + r, y), (x, y + r), (x - r, y)], outline=L + (20,), width=S)
    img = Image.alpha_composite(img, ov)

    # هالات ملونة
    def glow(r: int, alpha: int, blur: int, y: int, col: tuple) -> "Image.Image":
        g = Image.new("RGBA", (W, H), col + (0,))
        ImageDraw.Draw(g).ellipse((cx - r, y - r, cx + r, y + r), fill=col + (alpha,))
        return g.filter(ImageFilter.GaussianBlur(blur))

    img = Image.alpha_composite(img, glow(230 * S, 120, 80 * S, cy, A))
    img = Image.alpha_composite(img, glow(120 * S, 130, 40 * S, cy, L))

    # حلقة زخرفية حوالين اللوجو (دايرتين + علامات + معينات)
    ring = layer()
    gd = ImageDraw.Draw(ring)
    R1, R2 = 150 * S, 164 * S
    gd.ellipse((cx - R1, cy - R1, cx + R1, cy + R1), outline=soft + (210,), width=2 * S)
    gd.ellipse((cx - R2, cy - R2, cx + R2, cy + R2), outline=L + (90,), width=S)
    for i in range(72):
        a = math.radians(i * 5)
        r0, r1 = R2 + 3 * S, R2 + (11 * S if i % 6 == 0 else 6 * S)
        gd.line((cx + r0 * math.cos(a), cy + r0 * math.sin(a), cx + r1 * math.cos(a), cy + r1 * math.sin(a)),
                fill=soft + ((200 if i % 6 == 0 else 110),), width=S)
    for i in range(4):
        a = math.radians(i * 90 + 90)
        px, py = cx + (R1 - 1) * math.cos(a), cy + (R1 - 1) * math.sin(a)
        r = 8 * S
        gd.polygon([(px, py - r), (px + r, py), (px, py + r), (px - r, py)], fill=white + (255,))
    img = Image.alpha_composite(img, ring.filter(ImageFilter.GaussianBlur(0.4 * S)))

    # اللوجو (بنفسجي البوت) + لمعة
    size = 232 * S
    logo = get_logo(size, 1.0, L, white)
    sh = Image.new("RGBA", logo.size, (0, 0, 0, 200))
    sh.putalpha(logo.getchannel("A").point(lambda v: int(v * 0.7)))
    shl = layer()
    shl.paste(sh, (cx - size // 2, cy - size // 2 + 9 * S), sh)
    img = Image.alpha_composite(img, shl.filter(ImageFilter.GaussianBlur(11 * S)))
    img.alpha_composite(logo, (cx - size // 2, cy - size // 2))

    # نجوم/لمعات متفرقة
    sp = layer()
    sd = ImageDraw.Draw(sp)
    for _ in range(46):
        x, y = rnd.randint(70 * S, W - 70 * S), rnd.randint(60 * S, H - 60 * S)
        if abs(x - cx) < 190 * S and abs(y - cy) < 190 * S:
            continue
        r = rnd.choice((2, 2, 3, 4)) * S
        sd.ellipse((x - r, y - r, x + r, y + r), fill=white + (rnd.randint(70, 190),))
    for _ in range(8):
        x, y = rnd.randint(90 * S, W - 90 * S), rnd.randint(70 * S, H - 70 * S)
        if abs(x - cx) < 210 * S:
            continue
        r = rnd.randint(9, 16) * S
        col = white + (200,)
        sd.line((x - r, y, x + r, y), fill=col, width=S)
        sd.line((x, y - r, x, y + r), fill=col, width=S)
    img = Image.alpha_composite(img, sp.filter(ImageFilter.GaussianBlur(0.5 * S)))

    # النص: متجر الفراعنة (تدرج أبيض-بنفسجي + هالة بنفسجية + ظل)
    d = ImageDraw.Draw(img)
    text = shape(title)
    font = _fit_font(d, text, W - 380 * S, 80 * S, "bold")
    ty = 412 * S
    tw = int(d.textlength(text, font=font))
    tglow = layer()
    ImageDraw.Draw(tglow).text((cx, ty), text, font=font, fill=A + (255,), anchor="mm")
    img = Image.alpha_composite(img, tglow.filter(ImageFilter.GaussianBlur(14 * S)))
    tsh = layer()
    ImageDraw.Draw(tsh).text((cx, ty + 6 * S), text, font=font, fill=(0, 0, 0, 220), anchor="mm")
    img = Image.alpha_composite(img, tsh.filter(ImageFilter.GaussianBlur(5 * S)))
    tmask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(tmask).text((cx, ty), text, font=font, fill=255, anchor="mm")
    sh_h = 120 * S
    strip = Image.composite(
        Image.new("RGB", (W, sh_h), soft), Image.new("RGB", (W, sh_h), (255, 255, 255)),
        Image.linear_gradient("L").resize((W, sh_h)),
    )
    fill = Image.new("RGB", (W, H), soft)
    fill.paste(strip, (0, ty - sh_h // 2))
    img.paste(fill, (0, 0), tmask)

    # خطوط زخرفية على جنب النص
    d = ImageDraw.Draw(img)
    gap = 36 * S
    line_len = max(40 * S, min(170 * S, W // 2 - (tw // 2 + gap) - 30 * S))   # الخطوط تقصر لو العنوان طويل ومتتقصّش من الصورة
    for sign in (-1, 1):
        x0 = cx + sign * (tw // 2 + gap)
        x1 = x0 + sign * line_len
        d.line((x0, ty, x1, ty), fill=soft + (210,), width=2 * S)
        d.line((x0, ty + 8 * S, x1 - sign * 40 * S, ty + 8 * S), fill=L + (110,), width=S)
        r = 7 * S
        d.polygon([(x1, ty - r), (x1 + r, ty), (x1, ty + r), (x1 - r, ty)], fill=white)

    if subtitle:   # سطر صغير تحت العنوان
        sub_font = get_font(27 * S, "regular")
        d.text((cx, ty + 58 * S), shape(subtitle), font=sub_font, fill=soft + (235,), anchor="mm")

    # فينييت خفيف
    vig = Image.radial_gradient("L").resize((W, H), Image.Resampling.BICUBIC).point(lambda v: max(0, int((v - 150) * 1.2)))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    dark.putalpha(vig)
    img = Image.alpha_composite(img, dark)

    out = img.convert("RGB").resize((CARD_W, CARD_H), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()

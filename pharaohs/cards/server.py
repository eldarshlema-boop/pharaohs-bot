"""بطاقة السيرفر."""
from __future__ import annotations

import io
import math
import random
from functools import lru_cache

from pharaohs.cards.base import (
    _circle_avatar,
    _diamond,
    _fade_vline,
    _fit_font,
    _grad_text,
    _lerp_color,
    get_font,
    get_logo,
    get_theme,
    shape,
)
from pharaohs.cards.levelup import _soft_glow
from pharaohs.config.core import SERVER_CARD_THEME
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter, ImageOps


# ═════════════════════════════ 🏛️ بطاقة السيرفر (سيرفر) ═════════════════════════════
SRV_W, SRV_H = 1000, 560


@lru_cache(maxsize=8)
def _srv_background(theme_key: str) -> "Image.Image":
    """خلفية فضائية مرسومة بالكود: سديم ملوّن + شبكة سداسيات خفيفة + نجوم (بتتحسب مرة لكل ثيم)."""
    theme = get_theme(theme_key)
    W, H = SRV_W, SRV_H
    rnd = random.Random(theme.seed)
    base = Image.new("RGB", (W, H), theme.bg_left)
    other = Image.new("RGB", (W, H), _lerp_color(theme.bg_right, theme.bg_left, 0.35))
    img = Image.composite(other, base, Image.linear_gradient("L").resize((W, H))).convert("RGBA")
    for color, alpha in ((theme.dark, 190), (theme.accent, 120), (theme.light, 46)):   # طبقات السديم
        nw, nh = 10, 6
        noise = Image.frombytes("L", (nw, nh), bytes(rnd.randrange(256) for _ in range(nw * nh)))
        mask = noise.resize((W, H), Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(70))
        mask = ImageOps.autocontrast(mask).point(lambda v, al=alpha: int(max(0, min(255, (v - 90) * 2.0)) * al / 255))
        layer = Image.new("RGBA", (W, H), color + (0,))
        layer.putalpha(mask)
        img.alpha_composite(layer)
    hexl = Image.new("RGBA", (W, H), (0, 0, 0, 0))                                      # شبكة سداسيات
    hd = ImageDraw.Draw(hexl)
    r = 34
    hw, vs = math.sqrt(3) * r, 1.5 * r
    for row in range(-1, int(H / vs) + 2):
        for col in range(-1, int(W / hw) + 2):
            cx, cy = col * hw + (hw / 2 if row % 2 else 0), row * vs
            pts = [(cx + r * math.cos(math.radians(60 * k - 30)), cy + r * math.sin(math.radians(60 * k - 30))) for k in range(6)]
            hd.polygon(pts, outline=theme.light + (16,))
    img.alpha_composite(hexl)
    stars = Image.new("RGBA", (W, H), (0, 0, 0, 0))                                     # نجوم
    sd = ImageDraw.Draw(stars)
    for _ in range(110):
        x, y = rnd.randrange(W), rnd.randrange(H)
        sd.ellipse((x - 1, y - 1, x + 1, y + 1), fill=(255, 255, 255, rnd.randrange(50, 190)))
    for _ in range(9):
        x, y, rr = rnd.randrange(60, W - 60), rnd.randrange(30, H - 30), rnd.randrange(5, 9)
        sd.polygon([(x, y - rr), (x + rr * 0.28, y - rr * 0.28), (x + rr, y), (x + rr * 0.28, y + rr * 0.28),
                    (x, y + rr), (x - rr * 0.28, y + rr * 0.28), (x - rr, y), (x - rr * 0.28, y - rr * 0.28)],
                   fill=theme.light + (200,))
    img.alpha_composite(stars)
    rg = Image.radial_gradient("L").resize((W, H), Image.Resampling.BILINEAR)           # تعتيم الأطراف
    vig = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    vig.putalpha(rg.point(lambda v: int(v * v / 255 * 0.55)))
    img.alpha_composite(vig)
    return img


def _srv_icon(kind: str, size: int, color: tuple) -> "Image.Image":
    """أيقونات صغيرة مرسومة بالكود (بدون ملفات): members / channels / roles / emoji / boost / date."""
    ss = 4
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = tuple(color) + (255,)
    w = max(int(S * 0.09), 2)
    if kind == "members":
        for cx, cy, rr, al in ((0.62, 0.30, 0.14, 140), (0.38, 0.34, 0.17, 255)):
            col = tuple(color) + (al,)
            d.ellipse(((cx - rr) * S, (cy - rr) * S, (cx + rr) * S, (cy + rr) * S), fill=col)
            d.pieslice(((cx - rr * 1.8) * S, (cy + rr * 1.2) * S, (cx + rr * 1.8) * S, (cy + rr * 1.2 + rr * 3.6) * S), 180, 360, fill=col)
    elif kind == "channels":
        for (x0, y0, x1, y1) in ((0.40, 0.14, 0.32, 0.86), (0.70, 0.14, 0.62, 0.86), (0.14, 0.38, 0.88, 0.38), (0.12, 0.64, 0.86, 0.64)):
            d.line((x0 * S, y0 * S, x1 * S, y1 * S), fill=c, width=w)
    elif kind == "roles":
        pts = []
        for k in range(10):
            rad = 0.44 if k % 2 == 0 else 0.19
            ang = math.radians(-90 + 36 * k)
            pts.append((S * (0.5 + rad * math.cos(ang)), S * (0.54 + rad * math.sin(ang))))
        d.polygon(pts, fill=c)
    elif kind == "emoji":
        d.ellipse((0.10 * S, 0.10 * S, 0.90 * S, 0.90 * S), outline=c, width=w)
        for ex in (0.36, 0.64):
            d.ellipse(((ex - 0.06) * S, 0.34 * S, (ex + 0.06) * S, 0.46 * S), fill=c)
        d.arc((0.28 * S, 0.30 * S, 0.72 * S, 0.76 * S), 25, 155, fill=c, width=w)
    elif kind == "boost":
        d.polygon([(0.24 * S, 0.18 * S), (0.76 * S, 0.18 * S), (0.92 * S, 0.42 * S), (0.08 * S, 0.42 * S)], outline=c, width=w)
        d.polygon([(0.08 * S, 0.42 * S), (0.92 * S, 0.42 * S), (0.5 * S, 0.90 * S)], fill=c)
    elif kind == "date":
        d.rounded_rectangle((0.12 * S, 0.20 * S, 0.88 * S, 0.88 * S), radius=int(0.1 * S), outline=c, width=w)
        d.rectangle((0.12 * S, 0.20 * S, 0.88 * S, 0.40 * S), fill=c)
        for tx in (0.32, 0.68):
            d.line((tx * S, 0.08 * S, tx * S, 0.30 * S), fill=c, width=w)
        for ry in (0.55, 0.72):
            for rx in (0.26, 0.46, 0.66):
                d.rectangle((rx * S, ry * S, (rx + 0.10) * S, (ry + 0.10) * S), fill=c)
    elif kind == "moon":
        d.ellipse((0.16 * S, 0.12 * S, 0.88 * S, 0.84 * S), fill=c)
        cut = Image.new("L", (S, S), 0)
        ImageDraw.Draw(cut).ellipse((0.38 * S, 0.0, 1.06 * S, 0.68 * S), fill=255)
        im.paste((0, 0, 0, 0), (0, 0), cut)
    elif kind == "clock":
        d.ellipse((0.10 * S, 0.10 * S, 0.90 * S, 0.90 * S), outline=c, width=w)
        d.line((0.5 * S, 0.28 * S, 0.5 * S, 0.52 * S), fill=c, width=w)
        d.line((0.5 * S, 0.52 * S, 0.68 * S, 0.62 * S), fill=c, width=w)
    elif kind == "mail":
        d.rounded_rectangle((0.08 * S, 0.22 * S, 0.92 * S, 0.80 * S), radius=int(0.08 * S), outline=c, width=w)
        d.line((0.12 * S, 0.30 * S, 0.5 * S, 0.58 * S), fill=c, width=w)
        d.line((0.5 * S, 0.58 * S, 0.88 * S, 0.30 * S), fill=c, width=w)
    elif kind == "block":
        d.ellipse((0.10 * S, 0.10 * S, 0.90 * S, 0.90 * S), outline=c, width=w)
        d.line((0.24 * S, 0.76 * S, 0.76 * S, 0.24 * S), fill=c, width=w)
    elif kind == "tag":
        d.polygon([(0.10 * S, 0.12 * S), (0.54 * S, 0.12 * S), (0.90 * S, 0.48 * S), (0.52 * S, 0.90 * S), (0.10 * S, 0.50 * S)], outline=c, width=w)
        d.ellipse((0.24 * S, 0.24 * S, 0.38 * S, 0.38 * S), fill=c)
    elif kind == "bolt":
        d.polygon([(0.60 * S, 0.04 * S), (0.20 * S, 0.54 * S), (0.45 * S, 0.54 * S), (0.36 * S, 0.96 * S), (0.82 * S, 0.40 * S), (0.55 * S, 0.40 * S)], fill=c)
    elif kind == "shield":
        d.polygon([(0.50 * S, 0.05 * S), (0.88 * S, 0.19 * S), (0.85 * S, 0.52 * S), (0.72 * S, 0.76 * S), (0.50 * S, 0.95 * S),
                   (0.28 * S, 0.76 * S), (0.15 * S, 0.52 * S), (0.12 * S, 0.19 * S)], fill=c)
        d.line((0.32 * S, 0.50 * S, 0.45 * S, 0.64 * S), fill=(0, 0, 0, 0), width=w)
        d.line((0.45 * S, 0.64 * S, 0.70 * S, 0.34 * S), fill=(0, 0, 0, 0), width=w)
    elif kind == "crown":
        d.polygon([(0.06 * S, 0.78 * S), (0.12 * S, 0.28 * S), (0.34 * S, 0.52 * S), (0.50 * S, 0.14 * S), (0.66 * S, 0.52 * S),
                   (0.88 * S, 0.28 * S), (0.94 * S, 0.78 * S)], fill=c)
        d.rectangle((0.06 * S, 0.84 * S, 0.94 * S, 0.94 * S), fill=c)
    elif kind == "palette":
        d.ellipse((0.08 * S, 0.12 * S, 0.92 * S, 0.88 * S), outline=c, width=w)
        for dx, dy in ((0.30, 0.40), (0.50, 0.28), (0.70, 0.40), (0.34, 0.64)):
            d.ellipse(((dx - 0.07) * S, (dy - 0.07) * S, (dx + 0.07) * S, (dy + 0.07) * S), fill=c)
    elif kind == "gift":
        d.rectangle((0.16 * S, 0.44 * S, 0.84 * S, 0.92 * S), outline=c, width=w)
        d.rectangle((0.08 * S, 0.30 * S, 0.92 * S, 0.46 * S), fill=c)
        d.line((0.5 * S, 0.30 * S, 0.5 * S, 0.92 * S), fill=c, width=w)
        d.ellipse((0.26 * S, 0.08 * S, 0.50 * S, 0.30 * S), outline=c, width=w)
        d.ellipse((0.50 * S, 0.08 * S, 0.74 * S, 0.30 * S), outline=c, width=w)
    elif kind == "chevron":
        d.line((0.14 * S, 0.34 * S, 0.50 * S, 0.70 * S), fill=c, width=w)
        d.line((0.50 * S, 0.70 * S, 0.86 * S, 0.34 * S), fill=c, width=w)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def render_server_card(d: dict, icon_bytes: bytes | None) -> bytes:
    """بطاقة السيرفر (PNG): هيدر بأيقونة السيرفر والاسم والآيدي، لوحة الأونرز (واحد أو اتنين)، و6 مربعات معلومات بأيقونات."""
    W, H = SRV_W, SRV_H
    theme = get_theme(SERVER_CARD_THEME)
    LIGHT, ACCENT, DARK = theme.light, theme.accent, theme.dark
    LABEL = _lerp_color(theme.label, theme.bg_left, 0.1)
    white = (255, 255, 255)
    img = _srv_background(theme.key).copy()
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    post: list[tuple] = []

    # ───── خط لامع فوق + إطار ─────
    for x in range(80, W - 80):
        t = abs((x - W / 2) / (W / 2 - 80))
        od.line((x, 0, x, 3), fill=ACCENT + (int(255 * (1 - t ** 2.2)),))
    od.rounded_rectangle((3, 3, W - 4, H - 4), radius=34, outline=LIGHT + (120,), width=2)

    # ───── الهيدر: أيقونة السيرفر + الاسم + الآيدي ─────
    IX1, IY0, IS = 950, 52, 64
    mask = Image.new("L", (IS * 4, IS * 4), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, IS * 4 - 1, IS * 4 - 1), radius=18 * 4, fill=255)
    mask = mask.resize((IS, IS), Image.Resampling.LANCZOS)
    tile = Image.new("RGBA", (IS, IS), tuple(int(c * 0.25) for c in ACCENT) + (255,))
    if icon_bytes:
        try:
            tile = Image.open(io.BytesIO(icon_bytes)).convert("RGBA").resize((IS, IS), Image.Resampling.LANCZOS)
        except Exception:
            pass
    else:
        tile.alpha_composite(get_logo(44, 1.0, DARK, LIGHT), (10, 10))
    tile.putalpha(mask)
    img.alpha_composite(_soft_glow((W, H), (IX1 - IS // 2, IY0 + IS // 2), 50, ACCENT, 90, 22))
    img.alpha_composite(tile, (IX1 - IS, IY0))
    od.rounded_rectangle((IX1 - IS, IY0, IX1, IY0 + IS), radius=18, outline=LIGHT + (200,), width=2)
    tmp = ImageDraw.Draw(img)
    name = shape(d["name"])
    nf = _fit_font(tmp, name, 560, 46)
    NR = IX1 - IS - 20
    post.append(("name", (NR, IY0 + 36), name, nf, "rs"))
    nw = tmp.textlength(name, font=nf)
    _diamond(od, NR - nw - 18, IY0 + 21, 6, LIGHT + (240,))
    post.append(("text", (NR, IY0 + 66), shape(f"آيدي السيرفر: {d['id']}"), get_font(19, "regular"), LABEL, "rs"))

    # ───── لوحة الأونرز ─────
    PY0, PY1 = 172, 284
    od.rounded_rectangle((50, PY0, 950, PY1), radius=28, fill=(4, 8, 28, 96), outline=LIGHT + (70, ), width=2)
    owners = d["owners"][:2]
    slot_w = 900 // max(len(owners), 1)
    if len(owners) == 2:
        _fade_vline(ov, 500, PY0 + 14, PY1 - 14, LIGHT, 90)
    OR_ = 40
    for i, o in enumerate(owners):
        x_right = 950 - i * slot_w
        acx, acy = x_right - 30 - OR_ - 4, (PY0 + PY1) // 2
        img.alpha_composite(_soft_glow((W, H), (acx, acy), 46, ACCENT, 110, 16))
        od.ellipse((acx - OR_ - 6, acy - OR_ - 6, acx + OR_ + 6, acy + OR_ + 6), outline=LIGHT + (255,), width=3)
        img.alpha_composite(_circle_avatar(o.get("avatar"), OR_ * 2), (acx - OR_, acy - OR_))
        tx = acx - OR_ - 22
        post.append(("text", (tx, acy - 18), shape("المالك"), get_font(19, "regular"), LABEL, "rm"))
        on = shape(o["name"])
        post.append(("text", (tx, acy + 16), on, _fit_font(tmp, on, slot_w - 190, 32), white, "rm"))

    # ───── 6 مربعات معلومات ─────
    cells = [
        [("members", "الأعضاء", f"{d['members']:,}"), ("channels", "القنوات", f"{d['channels']:,}"), ("roles", "الرتب", f"{d['roles']:,}")],
        [("emoji", "الإيموجي", f"{d['emojis']:,}"), ("boost", "البوست", f"مستوى {d['tier']} · {d['boosts']}"), ("date", "الإنشاء", d["created"])],
    ]
    TW, TH, GX, GY = 285, 88, 22, 14
    TY0 = 308
    for r, row in enumerate(cells):
        for c, (kind, label, value) in enumerate(row):
            x1 = 950 - c * (TW + GX)
            x0 = x1 - TW
            y0 = TY0 + r * (TH + GY)
            y1 = y0 + TH
            cy = (y0 + y1) // 2
            od.rounded_rectangle((x0, y0, x1, y1), radius=22, fill=(4, 8, 28, 96), outline=LIGHT + (70,), width=2)
            od.line((x1 - 7, y0 + 20, x1 - 7, y1 - 20), fill=ACCENT + (255,), width=3)
            bx1 = x1 - 24
            od.rounded_rectangle((bx1 - 56, cy - 28, bx1, cy + 28), radius=16, fill=(0, 4, 18, 150), outline=LIGHT + (50,), width=1)
            post.append(("icon", kind, bx1 - 56 + 11, cy - 17))
            tx = bx1 - 56 - 14
            post.append(("text", (tx, cy - 17), shape(label), get_font(18, "regular"), LABEL, "rm"))
            v = shape(value)
            post.append(("text", (tx, cy + 16), v, _fit_font(tmp, v, TW - 24 - 56 - 14 - 18, 34), white, "rm"))

    # ───── رابط الدعوة ─────
    if d.get("invite"):
        inv = d["invite"].replace("https://", "").replace("http://", "")
        f = get_font(17, "regular")
        post.append(("text", (W // 2, 530), inv, f, LABEL, "mm"))
        iw = tmp.textlength(inv, font=f)
        _diamond(od, W / 2 - iw / 2 - 16, 530, 4, LIGHT + (230,))
        _diamond(od, W / 2 + iw / 2 + 16, 530, 4, LIGHT + (230,))

    img.alpha_composite(ov)
    for item in post:
        kind = item[0]
        if kind == "text":
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
        elif kind == "name":
            _, xy, text, font, anchor = item
            _grad_text(img, xy, text, font, anchor, white, _lerp_color(white, LIGHT, 0.45))
        elif kind == "icon":
            _, k, x, y = item
            img.alpha_composite(_srv_icon(k, 34, LIGHT), (int(x), int(y)))
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()

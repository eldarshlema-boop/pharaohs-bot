"""كارت التحويل المتحرك."""
from __future__ import annotations

import base64
import io
import math
from functools import lru_cache

from pharaohs.assets import TRANSFER_BG_B64
from pharaohs.cards.bank import _fit_cairo, _lux_diag_gradient, _money_photo, get_cairo
from pharaohs.cards.base import (
    _ProgressRing,
    _PulseGlow,
    _circle_avatar,
    _diamond,
    _frames_to_gif,
    _grad_text,
    _lerp_color,
    clean_name,
    get_theme,
    shape,
)
from pharaohs.cards.daily_level import GIFT_H, GIFT_W, _gift_background
from pharaohs.cards.levelup import GOLD, GOLD_DARK, GOLD_LIGHT, _soft_glow
from pharaohs.cards.profile import _lux_over
from pharaohs.config.economy import CURRENCY_NAME, TRANSFER_TAX
from pharaohs.logsetup import log
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter


# ═════════════════════════════ 💸 كارت التحويل (GIF) ═════════════════════════════
TRANSFER_FRAMES = 24


TRANSFER_FRAME_MS = 60


@lru_cache(maxsize=1)
def _coin_sprite() -> "Image.Image":
    """عملة دهب صغيرة (40×40) مرسومة بدقة 4x ومصغّرة."""
    S = 160
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    G, G_D, G_L, EDGE = (255, 205, 90), (176, 120, 28), (255, 236, 160), (120, 78, 14)
    d.ellipse((2, 2, S - 2, S - 2), fill=EDGE)
    d.ellipse((8, 8, S - 8, S - 8), fill=G_D)
    d.ellipse((16, 16, S - 16, S - 16), fill=G)
    d.ellipse((38, 38, S - 38, S - 38), outline=G_D, width=7)
    d.arc((24, 24, S - 24, S - 24), 200, 290, fill=G_L, width=9)
    k, c = 24, S // 2
    d.polygon([(c, c - k), (c + k, c), (c, c + k), (c - k, c)], fill=G_D)
    return im.resize((40, 40), Image.Resampling.LANCZOS)


@lru_cache(maxsize=1)
def _check_badge(size: int = 34) -> "Image.Image":
    """شارة ✓ دهبية بتدرّج (مرسومة بدقة 6x)."""
    ss = 6
    S = size * ss
    big = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    grad = _lux_diag_gradient((S, S), [(0, (255, 240, 180)), (0.5, (236, 190, 70)), (1, (160, 108, 22))])
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).ellipse((0, 0, S - 1, S - 1), fill=255)
    big.paste(grad, (0, 0), m)
    d = ImageDraw.Draw(big)
    d.ellipse((S * .08, S * .08, S * .92, S * .92), outline=(255, 248, 215, 150), width=max(1, ss))
    d.line([(S * .29, S * .53), (S * .44, S * .67), (S * .72, S * .36)], fill=(52, 30, 4, 255), width=int(S * .115), joint="curve")
    return big.resize((size, size), Image.Resampling.LANCZOS)


@lru_cache(maxsize=1)
def _transfer_photo() -> "Image.Image | None":
    """صورة فلوس الدولار (مدمجة في الملف) بمقاس 1000×400. لو فشل فكّها بترجع لصورة الفلوس القديمة."""
    try:
        return Image.open(io.BytesIO(base64.b64decode(TRANSFER_BG_B64))).convert("RGBA").resize((GIFT_W, GIFT_H))
    except Exception:
        log.exception("Transfer background failed to load")
        return _money_photo()


@lru_cache(maxsize=8)
def _transfer_bg(theme_key: str) -> "Image.Image":
    """خلفية كارت التحويل: صورة الفلوس مغبّشة + تعتيم عميق + إضاءة من النص + إطار مزدوج (بتتحسب مرة لكل ثيم)."""
    theme = get_theme(theme_key)
    W, H = GIFT_W, GIFT_H
    photo = _transfer_photo()
    img = photo.filter(ImageFilter.GaussianBlur(1.1)) if photo is not None else _gift_background(theme, None, 0.0)
    img = Image.alpha_composite(img, Image.new("RGBA", (W, H), (5, 2, 12, 92)))
    img = Image.alpha_composite(img, Image.new("RGBA", (W, H), tuple(theme.dark) + (52,)))
    img = Image.alpha_composite(img, _soft_glow((W, H), (W // 2, 112), 230, theme.accent, 64, 80))
    img = Image.alpha_composite(img, _soft_glow((W, H), (W // 2, 112), 120, GOLD, 26, 60))
    vig = Image.radial_gradient("L").resize((W, H), Image.Resampling.BILINEAR)
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shade.putalpha(vig.point(lambda v: int(max(0, v - 90) * 1.05)))
    img = Image.alpha_composite(img, shade)
    return Image.alpha_composite(img, _lux_over(theme.key, W, H))


def _fade_out_line(od, x_from: float, x_to: float, y: float, color: tuple, peak: int) -> None:
    """خط أفقي رفيع بيبدأ قوي عند x_from وبيتلاشى لحد x_to (أي اتجاه)."""
    step = 1 if x_to >= x_from else -1
    span = max(abs(x_to - x_from), 1)
    for i in range(int(span)):
        x = x_from + step * i
        od.line((x, y, x, y + 1), fill=color + (int(peak * (1 - i / span) ** 1.4),))


def render_transfer_card(d: dict, sender_av: bytes | None, receiver_av: bytes | None) -> bytes:
    """كارت تحويل فاخر متحرك (GIF): عملات دهب بتطير من المُرسِل للمستلم + نبضة وصول، بخط Cairo وتفاصيل دهبية."""
    W, H = GIFT_W, GIFT_H
    theme = get_theme(d.get("theme"))
    LIGHT, ACCENT, DARK = theme.light, theme.accent, theme.dark
    LABEL = _lerp_color(theme.label, (255, 255, 255), 0.18)
    white = (255, 255, 255)
    img = _transfer_bg(theme.key).copy()
    MID = W // 2

    # ───── الصورتين بحلقة دهبية + هالة ─────
    SX, RX_, CY, R = 150, 850, 152, 60
    for cx, av in ((SX, sender_av), (RX_, receiver_av)):
        _PulseGlow((cx, CY), R + 26, ACCENT, 140, 16).paste(img, 0.85)
        ring = _ProgressRing(cx, CY, R + 3, R + 11, 1.0, dark=GOLD_DARK, light=GOLD_LIGHT, hilite=(255, 246, 214),
                             track=(40, 28, 8), rim=LIGHT, rim_gap=4, rim_w=2)
        img.alpha_composite(ring.frame(0, shimmer=False), ring.box)
        img.alpha_composite(_circle_avatar(av, R * 2), (cx - R, CY - R))

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    tmp = ImageDraw.Draw(img)
    post: list[tuple] = []

    # ───── العنوان: شارة ✓ + «تم التحويل» + زخرفة بتتلاشى على الجنبين ─────
    title = shape("تم التحويل")
    tf = get_cairo(33, "bold")
    tw = tmp.textlength(title, font=tf)
    TY = 44
    badge = _check_badge(34)
    grp_l = MID - (tw + 12 + 34) / 2
    ov.alpha_composite(badge, (int(grp_l), TY - 17))
    post.append(("text", (grp_l + 34 + 12, TY + 1), title, tf, white, "lm"))
    _fade_out_line(od, grp_l - 22, grp_l - 260, TY, GOLD, 235)
    _fade_out_line(od, grp_l + tw + 46 + 22, grp_l + tw + 46 + 260, TY, GOLD, 235)
    _diamond(od, grp_l - 22, TY + 0.5, 4, GOLD + (255,))
    _diamond(od, grp_l + tw + 46 + 22, TY + 0.5, 4, GOLD + (255,))

    # ───── المبلغ: دهبي بتدرّج، و«جنيه» على شمال الرقم (زي ما بنقرأها عربي) ─────
    amount = f"{d['amount']:,}"
    af = _fit_cairo(tmp, amount, 320, 78)
    unit = shape(CURRENCY_NAME)
    uf = get_cairo(30, "regular")
    aw, uw = tmp.textlength(amount, font=af), tmp.textlength(unit, font=uf)
    gap = 16
    x0 = MID - (aw + gap + uw) / 2
    AMT_BASE = 134
    glow_l = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow_l).text((x0 + uw + gap, AMT_BASE), amount, font=af, fill=GOLD + (120,), anchor="ls")
    img.alpha_composite(glow_l.filter(ImageFilter.GaussianBlur(12)))
    post.append(("unit", (x0, AMT_BASE - 6), unit, uf, _lerp_color(GOLD_LIGHT, white, 0.2)))
    post.append(("amount", (x0 + uw + gap, AMT_BASE), amount, af))

    # ───── مسار منقّط متدرّج + سهم دهبي ─────
    PX0, PX1, ARC = SX + R + 30, RX_ - R - 34, 22
    def path(u: float) -> tuple[float, float]:
        return PX0 + (PX1 - PX0) * u, CY + 46 - ARC * math.sin(math.pi * u)
    n_dots = 30
    for k in range(n_dots + 1):
        u = k / n_dots
        px, py = path(u)
        a, r = int(45 + 150 * u), 1.8 + 1.6 * u
        if k % 6 == 0:
            _diamond(od, px, py, r + 2.2, GOLD + (min(255, a + 40),))
        else:
            od.ellipse((px - r, py - r, px + r, py + r), fill=LIGHT + (a,))
    ax, ay = path(1.0)
    od.polygon([(ax + 7, ay), (ax - 9, ay - 9), (ax - 4, ay), (ax - 9, ay + 9)], fill=GOLD + (255,))

    # ───── الأسماء: كبسولة الدور + الاسم ─────
    for cx, role, nm in ((SX, "المرسل", d["sender"]), (RX_, "المستلم", d["receiver"])):
        rl = shape(role)
        rf = get_cairo(15, "regular")
        pw = tmp.textlength(rl, font=rf) + 30
        py = CY + R + 34
        od.rounded_rectangle((cx - pw / 2, py - 13, cx + pw / 2, py + 13), radius=13, fill=(0, 0, 0, 96), outline=GOLD + (150,), width=1)
        post.append(("text", (cx, py + 1), rl, rf, _lerp_color(GOLD_LIGHT, white, 0.25), "mm"))
        raw = clean_name(nm) or "—"
        n = shape(raw)
        while len(raw) > 3 and tmp.textlength(n, font=get_cairo(22, "bold")) > 250:   # اسم طويل أوي: نقصّه بدل ما الخط يصغر
            raw = raw[:-1].rstrip()
            n = shape(raw + "…")
        post.append(("name", (cx, py + 38), n, _fit_cairo(tmp, n, 250, 28)))

    # ───── التلات بطاقات (زجاج غامق + لمعة علوية) ─────
    tax_pct = f"{TRANSFER_TAX * 100:g}%"
    tiles = [
        ("وصل للمستلم", None, f"{d['received']:,}", True),
        ("ضريبة", tax_pct, f"{d['tax']:,}", False),
        ("رصيدك بعد التحويل", None, f"{d['balance']:,}", False),
    ]
    tgap, tw_ = 14, 178
    start = MID - (tw_ * 3 + tgap * 2) / 2
    ty0, ty1 = 308, 362
    for i, (lab, suffix, val, hot) in enumerate(tiles):
        x = start + i * (tw_ + tgap)
        edge = GOLD if hot else LIGHT
        od.rounded_rectangle((x, ty0, x + tw_, ty1), radius=15, fill=(255, 255, 255, 16 if not hot else 30),
                             outline=edge + (150 if hot else 74,), width=2 if hot else 1)
        _fade_out_line(od, x + tw_ / 2, x + 22, ty0 + 1, white, 90)
        _fade_out_line(od, x + tw_ / 2, x + tw_ - 22, ty0 + 1, white, 90)
        cx = x + tw_ / 2
        lab_s, lf = shape(lab), get_cairo(15, "regular")
        if suffix:    # «5%» بتتحط جنب الكلمة العربي بدل ما bidi يقلبها
            lw, sw = tmp.textlength(lab_s, font=lf), tmp.textlength(suffix, font=lf)
            lx = cx - (lw + 7 + sw) / 2
            post.append(("text", (lx, ty0 + 18), suffix, lf, LABEL, "lm"))
            post.append(("text", (lx + sw + 7, ty0 + 18), lab_s, lf, LABEL, "lm"))
        else:
            post.append(("text", (cx, ty0 + 18), lab_s, lf, LABEL, "mm"))
        vf = _fit_cairo(tmp, val, tw_ - 24, 26)
        if hot:
            post.append(("gold", (cx, ty0 + 40), val, vf))
        else:
            post.append(("text", (cx, ty0 + 40), val, vf, white, "mm"))

    img.alpha_composite(ov)
    for item in post:
        k = item[0]
        if k == "text":
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
        elif k == "unit":
            _, xy, text, font, fill = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor="ls")
        elif k == "amount":
            _grad_text(img, item[1], item[2], item[3], "ls", (255, 246, 214), GOLD)
        elif k == "gold":
            _grad_text(img, item[1], item[2], item[3], "mm", (255, 246, 214), GOLD)
        elif k == "name":
            _grad_text(img, item[1], item[2], item[3], "mm", white, _lerp_color(white, LIGHT, 0.35))

    static = img.convert("RGB")
    coin = _coin_sprite()
    N = TRANSFER_FRAMES
    frames: list = []
    for i in range(N):
        fr = img.copy()
        fx = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        fd = ImageDraw.Draw(fx)
        for k in range(3):   # تلات عملات بينهم مسافات متساوية
            u = (i / N + k / 3) % 1.0
            env = min(1.0, u / 0.12, (1 - u) / 0.12)   # بتظهر وتختفي بنعومة
            for t in (0.05, 0.10, 0.15):               # ديل لامع ورا كل عملة
                if u - t > 0:
                    tx, ty = path(u - t)
                    ta = int(110 * env * (1 - t / 0.17))
                    fd.ellipse((tx - 3, ty - 3, tx + 3, ty + 3), fill=GOLD_LIGHT + (ta,))
            px, py = path(u)
            spin = max(0.28, abs(math.cos(u * math.pi * 4)))
            w = max(8, int(40 * spin))
            c = coin.resize((w, 40), Image.Resampling.LANCZOS)
            c.putalpha(c.getchannel("A").point(lambda v, e=env: int(v * e)))
            fd.ellipse((px - 27, py - 27, px + 27, py + 27), fill=GOLD + (int(46 * env),))   # توهج
            fx.alpha_composite(c, (int(px - w / 2), int(py - 20)))
        ph = (i / N * 3) % 1.0          # نبضة عند المستلم مع وصول كل عملة
        rr = R + 18 + ph * 26
        fd.ellipse((RX_ - rr, CY - rr, RX_ + rr, CY + rr), outline=GOLD + (int(170 * (1 - ph)),), width=3)
        fr.alpha_composite(fx)
        frames.append(fr.convert("RGB"))
    focus = [(SX - R - 20, CY - R - 20, SX + R + 20, CY + R + 20), (RX_ - R - 44, CY - R - 44, RX_ + R + 44, CY + R + 44),
             (MID - 190, 22, MID + 190, 150)]
    return _frames_to_gif(frames, [TRANSFER_FRAME_MS] * N, static=static, focus=focus)

"""كروت البنك (إيداع/سحب) وكارت البنك الفخم والكلاسيك."""
from __future__ import annotations

from typing import TYPE_CHECKING

import base64
import io
import math
from functools import lru_cache

from pharaohs.assets import MONEY_BG_B64
from pharaohs.cards.base import (
    CARD_ANIM_FRAMES,
    CARD_ANIM_FRAME_MS,
    CARD_H,
    CARD_W,
    FONT_DIR,
    FRAMES,
    _ProgressRing,
    _PulseGlow,
    _Sparkles,
    _circle_avatar,
    _diamond,
    _fade_hline,
    _frames_to_gif,
    _grad_text,
    _lerp_color,
    _wave,
    clean_name,
    get_font,
    get_logo,
    get_theme,
    shape,
)
from pharaohs.cards.daily_level import GIFT_H, GIFT_W, _gift_background
from pharaohs.cards.profile import _lux_over, _theme_hilite
from pharaohs.config.economy import BANK_INTEREST_RATE, BANK_MAX_BALANCE, CURRENCY_NAME
from pharaohs.logsetup import log
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter, ImageFont
from pharaohs.utils.embeds import compact_number

if TYPE_CHECKING:
    from pharaohs.cards.base import CardTheme


# ═════════════════════════════ 🏦 كارت الإيداع / السحب ═════════════════════════════
def _money_decor(W: int, H: int, ss: int = 2) -> "Image.Image":
    """زخرفة فلوس مرسومة بالكود (عملات دهب: عمود فوق بعض + عملات كبيرة باهتة) من غير أي ملف صورة."""
    L = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(L)
    GOLD, GOLD_D, GOLD_L, EDGE = (255, 205, 90), (176, 120, 28), (255, 236, 160), (120, 78, 14)

    def face(cx, cy, r, alpha):
        cx, cy, r = cx * ss, cy * ss, r * ss
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=EDGE + (alpha,))
        d.ellipse((cx - r * .94, cy - r * .94, cx + r * .94, cy + r * .94), fill=GOLD_D + (alpha,))
        d.ellipse((cx - r * .86, cy - r * .86, cx + r * .86, cy + r * .86), fill=GOLD + (alpha,))
        d.ellipse((cx - r * .66, cy - r * .66, cx + r * .66, cy + r * .66), outline=GOLD_D + (alpha,), width=max(1, int(r * .07)))
        d.arc((cx - r * .8, cy - r * .8, cx + r * .8, cy + r * .8), 200, 290, fill=GOLD_L + (alpha,), width=max(1, int(r * .09)))
        k = r * .26   # معين صغير في نص العملة
        d.polygon([(cx, cy - k), (cx + k, cy), (cx, cy + k), (cx - k, cy)], fill=GOLD_D + (alpha,))

    def stack(cx, base_y, rx, ry, n, alpha):
        cx, base_y, rx, ry = cx * ss, base_y * ss, rx * ss, ry * ss
        h = ry * 1.15
        for i in range(n):
            y = base_y - i * h
            d.rectangle((cx - rx, y - h, cx + rx, y), fill=GOLD_D + (alpha,))
            d.ellipse((cx - rx, y - ry, cx + rx, y + ry), fill=GOLD_D + (alpha,))
            d.line((cx - rx, y - h, cx - rx, y), fill=EDGE + (alpha,), width=ss)
            d.line((cx + rx, y - h, cx + rx, y), fill=EDGE + (alpha,), width=ss)
        top = base_y - (n - 1) * h - h
        d.ellipse((cx - rx, top - ry, cx + rx, top + ry), fill=EDGE + (alpha,))
        d.ellipse((cx - rx * .9, top - ry * .85, cx + rx * .9, top + ry * .85), fill=GOLD + (alpha,))
        d.ellipse((cx - rx * .55, top - ry * .5, cx + rx * .55, top + ry * .5), outline=GOLD_D + (alpha,), width=ss)

    # عملات كبيرة باهتة ورا المبلغ (يمين)
    face(850, 150, 58, 120)
    face(925, 105, 34, 105)
    face(790, 215, 30, 95)
    # عمودين عملات تحت صورة العضو
    stack(112, 372, 34, 10, 3, 235)
    stack(190, 372, 34, 10, 5, 235)
    L = L.resize((W, H), Image.Resampling.LANCZOS)
    glow = L.filter(ImageFilter.GaussianBlur(14))
    glow.putalpha(glow.getchannel("A").point(lambda v: int(v * 0.55)))
    return Image.alpha_composite(glow, L)


@lru_cache(maxsize=1)
def _money_photo() -> "Image.Image | None":
    """صورة الفلوس (مدمجة في الملف) بمقاس الكارت 1000×400. لو فشل فكّها بترجع None."""
    try:
        return Image.open(io.BytesIO(base64.b64decode(MONEY_BG_B64))).convert("RGBA").resize((GIFT_W, GIFT_H))
    except Exception:
        log.exception("Money background failed to load")
        return None


def _money_background(theme: "CardTheme") -> "Image.Image":
    """خلفية كارت الإيداع/السحب: صورة الفلوس + تعتيم متدرّج (الكلام يفضل مقروء) + لمسة من لون الثيم."""
    photo = _money_photo()
    base = _gift_background(theme, None, 0.0)
    if photo is None:
        return base
    img = photo.copy()
    # تعتيم: أخف على الشمال (عند صورة العضو) وأقوى ورا الكلام
    ramp = Image.linear_gradient("L").rotate(90, expand=True).resize((GIFT_W, GIFT_H))   # 0→255 من اليمين للشمال
    ramp = ramp.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    alpha = ramp.point(lambda v: int(70 + 95 * min(1.0, v / 255 * 2.2)))
    scrim = Image.new("RGBA", (GIFT_W, GIFT_H), (6, 4, 12, 255))
    scrim.putalpha(alpha)
    img = Image.alpha_composite(img, scrim)
    tint = Image.new("RGBA", (GIFT_W, GIFT_H), tuple(theme.dark) + (40,))
    img = Image.alpha_composite(img, tint)
    return Image.alpha_composite(img, _lux_over(theme.key, GIFT_W, GIFT_H))


@lru_cache(maxsize=64)
def get_cairo(size: int, weight: str = "bold"):
    """خط Cairo (متغيّر الوزن). لو الملف مش موجود أو الوزن مش اتظبط بنرجع لخط تجوال."""
    path = FONT_DIR / "Cairo.ttf"
    if path.exists():
        try:
            font = ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.BASIC)
            want = 800 if weight == "bold" else 600
            vals = []
            for ax in font.get_variation_axes():
                nm = ax["name"].decode() if isinstance(ax["name"], bytes) else str(ax["name"])
                vals.append(want if "eight" in nm or nm.lower().startswith("w") else ax.get("default", 0))
            font.set_variation_by_axes(vals)
            return font
        except Exception:
            log.warning("Cairo font could not be set up, falling back to Tajawal")
    return get_font(size, weight)


def _fit_cairo(draw, text: str, max_w: int, size: int, weight: str = "bold"):
    while size > 12:
        font = get_cairo(size, weight)
        if draw.textlength(text, font=font) <= max_w:
            return font
        size -= 2
    return get_cairo(12, weight)


def render_bank_txn_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """كارت بسيط واحترافي لعملية إيداع أو سحب (PNG): صورة العضو، المبلغ بخط كبير، وتلات بطاقات (البنك • المحفظة • الفايدة)."""
    W, H = GIFT_W, GIFT_H
    theme = get_theme(d.get("theme"))
    frame = FRAMES.get(d.get("frame") or "")
    LIGHT, ACCENT, DARK = theme.light, theme.accent, theme.dark
    LABEL = _lerp_color(theme.label, theme.bg_left, 0.22)
    white = (255, 255, 255)
    deposit = d.get("kind", "deposit") == "deposit"
    img = _money_background(theme)   # 💵 صورة فلوس في الخلفية

    # ───── صورة العضو بحلقة + لوجو ─────
    CX, CY, R = 150, 150, 74
    _PulseGlow((CX, CY), 92, frame.glow if frame else ACCENT, 140, 16).paste(img, 0.8)
    ring = _ProgressRing(CX, CY, 77, 86, 1.0, dark=DARK, light=LIGHT, hilite=_theme_hilite(theme),
                         track=tuple(int(c * 0.16) for c in ACCENT), rim=frame.ring if frame else LIGHT,
                         outer=frame.outer if frame else None, outer_r=94)
    img.alpha_composite(ring.frame(0, shimmer=False), ring.box)
    img.alpha_composite(_circle_avatar(avatar_bytes, R * 2), (CX - R, CY - R))
    img.alpha_composite(get_logo(48, 1.0, DARK, LIGHT), (930 - 24, 50 - 24))

    RX0, RX1 = 290, 940
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    tmp = ImageDraw.Draw(img)
    post: list[tuple] = []

    # ───── العنوان + علامة ✓ / ↓ ─────
    title = "تم الإيداع" if deposit else "تم السحب"
    tag = (110, 231, 160) if deposit else (255, 196, 110)
    od.ellipse((RX0, 48, RX0 + 30, 78), fill=tag + (255,))
    if deposit:   # علامة صح
        od.line([(RX0 + 8, 63), (RX0 + 13, 68), (RX0 + 23, 57)], fill=(18, 40, 30, 255), width=4, joint="curve")
    else:         # سهم لتحت-برّه
        od.line([(RX0 + 9, 70), (RX0 + 21, 58)], fill=(60, 36, 8, 255), width=4)
        od.line([(RX0 + 12, 57), (RX0 + 22, 57), (RX0 + 22, 67)], fill=(60, 36, 8, 255), width=4, joint="curve")
    post.append(("text", (RX0 + 44, 64), shape(title), get_cairo(30, "bold"), white, "lm"))
    _fade_hline(ov, RX0, RX1, 98, LIGHT, 150, "right")
    _diamond(od, RX0, 99, 5, LIGHT + (240,))

    # ───── المبلغ ─────
    amount = f"{'+' if deposit else '-'}{d['amount']:,}"
    af = _fit_cairo(tmp, amount, 400, 92)
    aw = tmp.textlength(amount, font=af)
    AMT_BASE = 188
    post.append(("amount", amount, af, AMT_BASE))
    post.append(("text", (RX0 + aw + 16, AMT_BASE), shape(CURRENCY_NAME), get_cairo(36, "regular"), LIGHT, "ls"))
    sub = "اتودّعت في البنك" if deposit else "اتسحبت لمحفظتك"
    post.append(("text", (RX0, 226), shape(sub), get_cairo(20, "regular"), LABEL, "lm"))

    # ───── التلات بطاقات ─────
    tiles = [
        ("في البنك", f"{d['bank']:,}"),
        ("في المحفظة", f"{d['coins']:,}"),
        ("الفايدة", d.get("interest", "")),
    ]
    gap = 14
    tw = (RX1 - RX0 - gap * 2) // 3
    ty0, ty1 = 268, 356
    for i, (lab, val) in enumerate(tiles):
        x0 = RX0 + i * (tw + gap)
        od.rounded_rectangle((x0, ty0, x0 + tw, ty1), radius=18, fill=(255, 255, 255, 22), outline=LIGHT + (80,), width=2)
        cx = x0 + tw // 2
        post.append(("text", (cx, ty0 + 26), shape(lab), get_cairo(19, "regular"), LABEL, "mm"))
        vtxt = shape(val) if i == 2 else val
        vf = _fit_cairo(tmp, vtxt, tw - 24, 30, "bold" if i < 2 else "regular")
        post.append(("text", (cx, ty0 + 60), vtxt, vf, white if i < 2 else LIGHT, "mm"))

    img.alpha_composite(ov)
    for item in post:
        if item[0] == "text":
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
        else:
            _grad_text(img, (RX0, item[3]), item[1], item[2], "ls", white, _lerp_color(white, LIGHT, 0.5))
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()


# ═════════════════════════════ 🏦 كارت الرصيد (بنك الفراعنة) ═════════════════════════════
BANK_SCALE = 1          # دقة الكارت: 2 = 2000×1000 بكسل (أوضح بكتير). 1 = الحجم العادي 1000×500


BANK_ANIMATED = False   # True = GIF متحرك (أقل جودة لأن الـ GIF محدود بـ 256 لون). False = PNG بأعلى دقة


# أدوار الخطوط في كارت الرصيد: عنوان (أميري كلاسيكي) · اسم (المسيري) · أرقام (IBM Plex) · نصوص (المراعي)
BANK_FONTS = {
    "title": ("Amiri-Bold.ttf", None, "bold"),
    "name": ("ElMessiri.ttf", 700, "bold"),
    "num": ("IBMPlexSansArabic-Bold.ttf", None, "bold"),
    "label": ("Almarai-Regular.ttf", None, "regular"),
    "value": ("Almarai-Bold.ttf", None, "bold"),
}


@lru_cache(maxsize=64)
def get_bank_font(role: str, size: int):
    """خط الدور المطلوب؛ لو الملف مش موجود بنرجع لخط تجوال العادي."""
    file, weight, fallback = BANK_FONTS[role]
    path = FONT_DIR / file
    if path.exists():
        try:
            font = ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.BASIC)
            if weight:   # خط متغيّر الوزن
                try:
                    font.set_variation_by_axes([weight])
                except Exception:
                    pass
            return font
        except OSError:
            pass
    return get_font(size, fallback)


def _fit_role(draw, text: str, max_w: float, size: int, role: str):
    while size > 12:
        font = get_bank_font(role, size)
        if draw.textlength(text, font=font) <= max_w:
            return font
        size -= 2
    return get_bank_font(role, 12)


class _SSDraw:
    """رسم أشكال بدقة مضاعفة ثم تصغيرها (حواف ناعمة). الإحداثيات بمقاس التصميم 1000×500 وبتتكبّر تلقائي."""

    def __init__(self, k: int, ss: int | None = None) -> None:
        ss = ss or (1 if k >= 2 else 2)   # الدقة المضاعفة موجودة أصلاً لما k=2
        self.k, self.ss = k, ss
        self.size = (CARD_W * k, CARD_H * k)
        self.img = Image.new("RGBA", (self.size[0] * ss, self.size[1] * ss), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)

    def rrect(self, xy, radius, fill=None, outline=None, width=1):
        m = self.k * self.ss
        self.d.rounded_rectangle([v * m for v in xy], radius=radius * m, fill=fill, outline=outline, width=max(1, int(width * m)))

    def line(self, xy, fill, width=1):
        m = self.k * self.ss
        self.d.line([v * m for v in xy], fill=fill, width=max(1, int(width * m)))

    def result(self) -> "Image.Image":
        return self.img.resize(self.size, Image.Resampling.LANCZOS)


def _bglow(size: tuple, center: tuple, radius: float, color: tuple, alpha: int, blur: float) -> "Image.Image":
    """هالة ناعمة: بنرسمها ونبلّرها بربع الدقة ونكبّرها (الشكل نفسه، أسرع بكتير)."""
    q = 4
    small = (max(size[0] // q, 1), max(size[1] // q, 1))
    layer = Image.new("RGBA", small, color + (0,))
    x, y = center[0] / q, center[1] / q
    r = radius / q
    ImageDraw.Draw(layer).ellipse((x - r, y - r, x + r, y + r), fill=color + (alpha,))
    layer = layer.filter(ImageFilter.GaussianBlur(blur / q))
    return layer.resize(size, Image.Resampling.BILINEAR)


def _has_ar(t: str) -> bool:
    return any("\u0600" <= ch <= "\u06ff" for ch in t)


@lru_cache(maxsize=8)
def _bank_static(theme_key: str, k: int) -> "Image.Image":
    """الخلفية + الإطار + لوحة الإحصائيات (مش بتتغير غير بالثيم) — بتتحسب مرة وتتخزّن."""
    W, H = CARD_W * k, CARD_H * k
    theme = get_theme(theme_key)
    accent, light = theme.accent, theme.light

    def P(*v):
        return tuple(x * k for x in v)

    base = Image.new("RGB", (W, H), theme.bg_left)
    mid = tuple(int(c * 0.8) for c in theme.bg_right)
    mask = Image.linear_gradient("L").rotate(90).resize((W, H))
    img = Image.composite(Image.new("RGB", (W, H), mid), base, mask).convert("RGBA")
    img = Image.alpha_composite(img, _bglow((W, H), P(930, 40), 210 * k, accent, 80, 90 * k))
    img = Image.alpha_composite(img, _bglow((W, H), P(40, 500), 200 * k, accent, 55, 90 * k))
    img = Image.alpha_composite(img, _bglow((W, H), P(190, 256), 130 * k, accent, 40, 60 * k))

    g = _SSDraw(k)
    g.rrect((5, 5, CARD_W - 6, CARD_H - 6), 30, outline=light + (120,), width=2)           # إطار رفيع
    g.line([340, 178, 960, 178], light + (55,), 1)                                         # فاصل تحت الهيدر
    g.rrect((340, 340, 960, 436), 26, fill=accent + (26,), outline=light + (60,), width=1)   # لوحة الإحصائيات
    for x in (547, 753):
        g.line([x, 358, x, 418], light + (55,), 1)
    return Image.alpha_composite(img, g.result())


def _bank_base(d: dict, k: int = BANK_SCALE) -> "Image.Image":
    """الجزء الثابت من كارت الرصيد: تصميم هادي وبسيط بدقة k×. الحلقات واللوجو والصورة بتتضاف من _BankFx."""
    W, H = CARD_W * k, CARD_H * k
    theme = get_theme(d.get("theme"))
    light, label = theme.light, theme.label
    hilite = _theme_hilite(theme)
    white = (255, 255, 255)

    def P(*v):
        return tuple(x * k for x in v)

    img = _bank_static(theme.key, k).copy()
    draw = ImageDraw.Draw(img)

    # ───── الهيدر ─────
    draw.text(P(846, 54), shape("بنك الفراعنة"), font=get_bank_font("title", 28 * k), fill=light, anchor="rs")
    name = shape(clean_name(d.get("name") or "") or clean_name(d.get("username") or "") or "عضو")
    draw.text(P(846, 108), name, font=_fit_role(draw, name, 420 * k, 48 * k, "name"), fill=white, anchor="rs")
    draw.text(P(846, 146), shape(f"مرحلة {d['stage_name']}"), font=get_bank_font("label", 22 * k), fill=label, anchor="rs")

    # ───── الرصيد (العنصر الأساسي) ─────
    draw.text(P(960, 216), shape("الرصيد"), font=get_bank_font("label", 21 * k), fill=label, anchor="rs")
    bal = f"{int(d['coins']):,}"
    draw.text(P(960, 296), bal, font=_fit_role(draw, bal, 600 * k, 70 * k, "num"), fill=white, anchor="rs")

    # ───── الإحصائيات ─────
    reward = d.get("daily_reward")
    if reward is None:
        gift_label, gift_val = "الهدية اليومية", "—"
    elif d.get("daily_ready"):
        gift_label, gift_val = "الهدية اليومية", "جاهزة الآن"
    else:
        short = (d.get("reset_in") or "").replace(" ساعة و", "س ").replace(" دقيقة", "د").replace(" ساعة", "س")
        gift_label = f"الهدية بعد {short}" if (d.get("daily_ready") is False and short) else "الهدية اليومية"
        gift_val = f"+{reward:,}"
    cols = [(856, "السمعة", f"+{d['rep']}", white),
            (650, "الاستمرارية", f"{d['streak']} يوم", white),
            (443, gift_label, gift_val, hilite)]
    for cx, lab, val, col in cols:
        # الأرقام بس من غير bidi عشان علامة + تفضل قبل الرقم
        lab, val = (shape(lab) if _has_ar(lab) else lab), (shape(val) if _has_ar(val) else val)
        draw.text(P(cx, 366), lab, font=_fit_role(draw, lab, 180 * k, 19 * k, "label"), fill=label, anchor="mm")
        draw.text(P(cx, 404), val, font=_fit_role(draw, val, 180 * k, 30 * k, "value"), fill=col, anchor="mm")

    foot = shape("اكتب daily لهدية النهارده")
    draw.text(P(190, 440), foot, font=_fit_role(draw, foot, 280 * k, 17 * k, "label"), fill=label, anchor="mm")
    return img


def _bank_progress(d: dict) -> tuple[float, str, str, str]:
    """(النسبة, النص فوق, الرقم الكبير, النص تحت) لحلقة تقدم المرحلة في وسط الكارت."""
    xp = int(d["xp"])
    if d.get("is_bot") or not d.get("next_name"):
        return 1.0, "100.0%", compact_number(xp), shape("أعلى مرحلة")
    span = max(d["next_xp"] - d["stage_min"], 1)
    ratio = min(max((xp - d["stage_min"]) / span, 0), 1)
    return ratio, f"{ratio * 100:.1f}%", compact_number(xp), shape(f"من {compact_number(d['next_xp'])} XP")


@lru_cache(maxsize=8)
def _bank_logo(theme_key: str, k: int, lx: int, ly: int, size: int):
    theme = get_theme(theme_key)
    return (get_logo(size * k, 1.0, theme.dark, theme.light),
            _PulseGlow((lx * k, ly * k), 50 * k, theme.accent, 150, 22 * k))


class _BankFx:
    """العناصر فوق الخلفية: لوجو السيرفر + حلقة التقدم + صورة العضو + نص الحلقة + اللمعات."""
    CX, CY = 190, 256
    LX, LY, LOGO = 190, 66, 88
    AX, AY, R_AV = 904, 86, 40

    def __init__(self, d: dict, avatar_bytes: bytes | None, k: int = BANK_SCALE) -> None:
        self.k = k
        theme = get_theme(d.get("theme"))
        frame = FRAMES.get(d.get("frame") or "")
        accent, light, dark = theme.accent, theme.light, theme.dark
        hil = _theme_hilite(theme)
        ratio, pct, big, sub = _bank_progress(d)
        cx, cy = self.CX * k, self.CY * k
        self.ring = _ProgressRing(
            cx, cy, 108 * k, 118 * k, ratio, dark=dark, light=light, hilite=hil,
            track=tuple(int(c * 0.2) for c in accent), ss=2 if k >= 2 else None,
        )
        self.glow = _PulseGlow((cx, cy), 118 * k, accent, 110, 26 * k)
        self.av_ring = _ProgressRing(
            self.AX * k, self.AY * k, self.R_AV * k, (self.R_AV + 4) * k, 1.0, dark=dark, light=light, hilite=hil,
            track=tuple(int(c * 0.2) for c in accent), rim=frame.ring if frame else None,
            rim_gap=2 * k, rim_w=3 * k, ss=2 if k >= 2 else None,
        )
        self.avatar = _circle_avatar(avatar_bytes, self.R_AV * 2 * k)
        # لوجو السيرفر (بألوان الثيم) بهالة بتنبض
        self.logo, self.logo_glow = _bank_logo(theme.key, k, self.LX, self.LY, self.LOGO)
        # نص وسط الحلقة (ثابت)
        self.center = Image.new("RGBA", (CARD_W * k, CARD_H * k), (0, 0, 0, 0))
        cd = ImageDraw.Draw(self.center)
        cd.text((cx, cy - 52 * k), pct, font=get_bank_font("label", 20 * k), fill=light, anchor="mm")
        cd.text((cx, cy - 6 * k), big, font=_fit_role(cd, big, 150 * k, 58 * k, "num"), fill=(255, 255, 255), anchor="mm")
        cd.text((cx, cy + 46 * k), sub, font=_fit_role(cd, sub, 140 * k, 20 * k, "label"), fill=theme.label, anchor="mm")
        star = _lerp_color(light, (255, 255, 255), 0.55)
        self.sparkles = _Sparkles(
            [(x * k, y * k, s * k, o) for x, y, s, o in ((60, 60, 7, 0.0), (318, 96, 5, 0.45), (318, 380, 5, 0.7), (92, 430, 5, 0.25))],
            star,
        )

    def apply(self, base: "Image.Image", phase: float, still: bool = False) -> "Image.Image":
        k = self.k
        img = base.copy()
        self.glow.paste(img, 1.0 if still else 0.5 + 0.5 * _wave(phase))
        self.logo_glow.paste(img, 1.0 if still else 0.45 + 0.55 * _wave(phase, 0.5))
        img.alpha_composite(self.ring.frame(phase, shimmer=not still), self.ring.box)
        img.alpha_composite(self.av_ring.frame(phase, shimmer=not still), self.av_ring.box)
        img.alpha_composite(self.avatar, ((self.AX - self.R_AV) * k, (self.AY - self.R_AV) * k))
        img.alpha_composite(self.logo, ((self.LX - self.LOGO // 2) * k, (self.LY - self.LOGO // 2) * k))
        img.alpha_composite(self.center)
        self.sparkles.paste(img, phase)
        return img.convert("RGB")


def render_bank_card_classic(d: dict, avatar_bytes: bytes | None) -> tuple[bytes, str]:
    """كارت الرصيد بدقة BANK_SCALE× بثيم السيرفر/العضو. افتراضيًا PNG بأعلى جودة، ولو BANK_ANIMATED=True بيطلع GIF متحرك. بترجع (البايتات, الامتداد)."""
    fx = _BankFx(d, avatar_bytes)
    base = _bank_base(d)
    if BANK_ANIMATED:
        try:
            rendered = [fx.apply(base, i / CARD_ANIM_FRAMES) for i in range(CARD_ANIM_FRAMES)]
            return _frames_to_gif(rendered, [CARD_ANIM_FRAME_MS] * CARD_ANIM_FRAMES, static=base.convert("RGB"), focus=fx.focus_box), "gif"
        except Exception:
            log.exception("Animated bank card failed, falling back to a still image")
    out = io.BytesIO()
    fx.apply(base, 0.0, still=True).save(out, format="PNG", compress_level=3)
    return out.getvalue(), "png"


# ═════════════════════════════ 💎 كارت الرصيد الفاخر (النسخة الجديدة) ═════════════════════════════
# بيستخدم نفس الدوال الموجودة في الملف (shape / get_bank_font / get_theme / _circle_avatar ...) ومفيش أي داتا جديدة مطلوبة.
LUX_SCALE = 1   # 1 = 1000×500 (يشتغل على استضافة 256MB). لو عندك رام كفاية خليها 2 للدقة الأعلى (2000×1000) — بياخد حوالي 4 أضعاف الذاكرة


def _lux_rr_mask(size: tuple, box: tuple, radius: float, k: int, ss: int = 3) -> "Image.Image":
    """ماسك مستطيل بحواف دايرية ناعمة. بنرسمه بدقة مضاعفة على مساحة المستطيل بس (توفير ذاكرة)، ومقاس التصميم 1000×500."""
    W, H = size
    x0, y0, x1, y1 = [int(v * k) for v in box]
    pad = 2
    lw, lh = x1 - x0 + pad * 2, y1 - y0 + pad * 2
    loc = Image.new("L", (lw * ss, lh * ss), 0)
    ImageDraw.Draw(loc).rounded_rectangle((pad * ss, pad * ss, (pad + x1 - x0) * ss, (pad + y1 - y0) * ss),
                                          radius=radius * k * ss, fill=255)
    loc = loc.resize((lw, lh), Image.Resampling.LANCZOS)
    out = Image.new("L", (W, H), 0)
    out.paste(loc, (x0 - pad, y0 - pad))
    return out


def _lux_fill(img: "Image.Image", mask: "Image.Image", layer: "Image.Image") -> None:
    img.paste(layer, (0, 0), mask)


def _lux_diag_gradient(size: tuple, stops: list) -> "Image.Image":
    """تدرج قطري (من فوق شمال لتحت يمين) بعدة ألوان. stops = [(pos 0..1, (r,g,b)), ...]"""
    W, H = size
    g = Image.linear_gradient("L").rotate(90).resize((W, H))   # أفقي 0→255
    v = Image.linear_gradient("L").resize((W, H))              # رأسي 0→255
    diag = Image.blend(g, v, 0.5)
    lut_r, lut_g, lut_b = [], [], []
    for i in range(256):
        t = i / 255
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if p0 <= t <= p1:
                c = _lerp_color(c0, c1, (t - p0) / max(p1 - p0, 1e-6))
                break
        else:
            c = stops[-1][1] if t > stops[-1][0] else stops[0][1]
        lut_r.append(c[0]); lut_g.append(c[1]); lut_b.append(c[2])
    return Image.merge("RGB", [diag.point(lut_r), diag.point(lut_g), diag.point(lut_b)])


def _lux_star(draw, cx, cy, r, fill, points=5, inner=0.45):
    pts = []
    for i in range(points * 2):
        ang = -math.pi / 2 + i * math.pi / points
        rr = r if i % 2 == 0 else r * inner
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    draw.polygon(pts, fill=fill)


def _lux_diamond(layer_size: tuple, cx: float, cy: float, s: float, light: tuple, ss: int = 4) -> "Image.Image":
    """جوهرة بأوجه (زي اللي في التصميم) — مرسومة بدقة مضاعفة."""
    W, H = layer_size
    big = Image.new("RGBA", (W * ss, H * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)

    def P(x, y):
        return (cx * ss + x * s * ss, cy * ss + y * s * ss)

    top_l, top_r = P(-0.55, -0.25), P(0.55, -0.25)
    crown_l, crown_r = P(-0.30, -0.62), P(0.30, -0.62)
    tip = P(0, 0.72)
    mid_l, mid_r = P(-0.18, -0.25), P(0.18, -0.25)
    white = (255, 255, 255)
    d.polygon([crown_l, crown_r, top_r, top_l], fill=_lerp_color(light, white, 0.55) + (235,))
    d.polygon([top_l, mid_l, tip], fill=_lerp_color(light, white, 0.25) + (235,))
    d.polygon([mid_l, mid_r, tip], fill=_lerp_color(light, white, 0.7) + (240,))
    d.polygon([mid_r, top_r, tip], fill=light + (235,))
    d.polygon([crown_l, P(0, -0.25), top_l], fill=white + (120,))
    d.polygon([crown_r, P(0, -0.25), top_r], fill=_lerp_color(light, (0, 0, 0), 0.2) + (110,))
    for a, b in ((top_l, top_r), (crown_l, top_l), (crown_r, top_r), (top_l, tip), (top_r, tip), (mid_l, tip), (mid_r, tip)):
        d.line([a, b], fill=white + (200,), width=max(1, int(0.03 * s * ss)))
    return big.resize((W, H), Image.Resampling.LANCZOS)


def _lux_chip(layer_size: tuple, box: tuple, k: int, ss: int = 4) -> "Image.Image":
    W, H = layer_size
    px0, py0, px1, py1 = [int(v * k) for v in box]
    lw, lh = px1 - px0, py1 - py0
    big = Image.new("RGBA", (lw * ss, lh * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    grad = _lux_diag_gradient((lw * ss, lh * ss), [(0, (255, 232, 160)), (0.5, (222, 170, 70)), (1, (150, 104, 30))])
    mk = Image.new("L", grad.size, 0)
    ImageDraw.Draw(mk).rounded_rectangle((0, 0, grad.width - 1, grad.height - 1), radius=9 * k * ss, fill=255)
    big.paste(grad, (0, 0), mk)
    line = (120, 80, 14, 200)
    w = max(1, int(1.4 * k * ss))
    x0, y0, x1, y1 = 0, 0, lw * ss, lh * ss
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    d.line([x0, cy, x1, cy], fill=line, width=w)
    d.line([x0 + (x1 - x0) * 0.33, y0, x0 + (x1 - x0) * 0.33, y1], fill=line, width=w)
    d.line([x0 + (x1 - x0) * 0.67, y0, x0 + (x1 - x0) * 0.67, y1], fill=line, width=w)
    d.rounded_rectangle((cx - 12 * k * ss, cy - 9 * k * ss, cx + 12 * k * ss, cy + 9 * k * ss), radius=5 * k * ss,
                        outline=line, width=w)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.paste(big.resize((lw, lh), Image.Resampling.LANCZOS), (px0, py0))
    return out


def _lux_contactless(layer_size: tuple, cx: float, cy: float, k: int, color: tuple, ss: int = 4) -> "Image.Image":
    W, H = layer_size
    half = int(24 * k)
    ox, oy = int(cx * k) - half, int(cy * k) - half
    big = Image.new("RGBA", (half * 2 * ss, half * 2 * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    c = half * ss
    for i, r in enumerate((7, 13, 19)):
        rr = r * k * ss
        d.arc((c - rr, c - rr, c + rr, c + rr), -50, 50, fill=color + (230 - i * 45,), width=max(2, int(2.4 * k * ss)))
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.paste(big.resize((half * 2, half * 2), Image.Resampling.LANCZOS), (ox, oy))
    return out


def _lux_ring(size: tuple, cx: float, cy: float, r: float, width: float, ratio: float, k: int,
              track: tuple, c0: tuple, c1: tuple, ss: int = 3) -> "Image.Image":
    """حلقة تقدم بتدرج لوني + طرف دايري (بتترسم على مربع صغير حوالين الحلقة بس)."""
    W, H = size
    half = int((r + width + 3) * k)
    ox, oy = int(cx * k) - half, int(cy * k) - half
    S = half * 2
    c = half * ss
    box = [c - r * k * ss, c - r * k * ss, c + r * k * ss, c + r * k * ss]
    w = int(width * k * ss)
    track_l = Image.new("RGBA", (S * ss, S * ss), (0, 0, 0, 0))
    ImageDraw.Draw(track_l).ellipse(box, outline=track + (255,), width=w)
    arc_mask = Image.new("L", (S * ss, S * ss), 0)
    am = ImageDraw.Draw(arc_mask)
    ratio = min(max(ratio, 0.0), 1.0)
    if ratio > 0.002:
        am.arc(box, -90, -90 + 360 * ratio, fill=255, width=w)
        for a in (-90, -90 + 360 * ratio):   # أطراف دايرية
            ax = c + r * k * ss * math.cos(math.radians(a))
            ay = c + r * k * ss * math.sin(math.radians(a))
            am.ellipse((ax - w / 2, ay - w / 2, ax + w / 2, ay + w / 2), fill=255)
    grad = _lux_diag_gradient((S * ss, S * ss), [(0, c0), (1, c1)])
    track_l.paste(grad, (0, 0), arc_mask)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.paste(track_l.resize((S, S), Image.Resampling.LANCZOS), (ox, oy))
    return out


def _lux_text_shadow(img, xy, text, font, fill, anchor, blur=4, offset=3, alpha=150):
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).text((xy[0], xy[1] + offset), text, font=font, fill=(0, 0, 0, alpha), anchor=anchor)
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)))
    ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)


def _lux_icon(draw, kind: str, cx: float, cy: float, s: float, color: tuple) -> None:
    """أيقونات بسيطة مرسومة بالكود (نجمة / نار / هدية)."""
    if kind == "star":
        _lux_star(draw, cx, cy + s * 0.04, s * 0.95, color)
    elif kind == "flame":
        draw.ellipse((cx - s * 0.6, cy - s * 0.1, cx + s * 0.6, cy + s * 0.95), fill=color)
        draw.polygon([(cx - s * 0.55, cy + s * 0.25), (cx + s * 0.05, cy - s * 1.0), (cx + s * 0.55, cy + s * 0.25)], fill=color)
        draw.ellipse((cx - s * 0.25, cy + s * 0.3, cx + s * 0.25, cy + s * 0.85), fill=(255, 255, 255, 190))
    elif kind == "wallet":
        draw.rounded_rectangle((cx - s * 0.95, cy - s * 0.55, cx + s * 0.95, cy + s * 0.75), radius=s * 0.22, fill=color)
        draw.rounded_rectangle((cx + s * 0.15, cy - s * 0.15, cx + s * 1.0, cy + s * 0.35), radius=s * 0.15, fill=(0, 0, 0, 90))
        draw.ellipse((cx + s * 0.42, cy - s * 0.02, cx + s * 0.7, cy + s * 0.22), fill=(255, 255, 255, 230))
    elif kind == "bank":
        draw.polygon([(cx - s, cy - s * 0.3), (cx, cy - s * 0.95), (cx + s, cy - s * 0.3)], fill=color)
        for dx in (-0.7, -0.23, 0.23, 0.7):
            draw.rectangle((cx + s * dx - s * 0.1, cy - s * 0.15, cx + s * dx + s * 0.1, cy + s * 0.55), fill=color)
        draw.rectangle((cx - s * 0.95, cy + s * 0.68, cx + s * 0.95, cy + s * 0.88), fill=color)
    elif kind == "growth":
        w = max(2, int(s * 0.22))
        draw.line([(cx - s * 0.85, cy + s * 0.6), (cx - s * 0.2, cy - s * 0.05), (cx + s * 0.2, cy + s * 0.3), (cx + s * 0.8, cy - s * 0.5)], fill=color, width=w, joint="curve")
        draw.polygon([(cx + s * 0.95, cy - s * 0.75), (cx + s * 0.95, cy - s * 0.15), (cx + s * 0.35, cy - s * 0.45)], fill=color)
    elif kind == "gift":
        draw.rounded_rectangle((cx - s * 0.8, cy - s * 0.15, cx + s * 0.8, cy + s * 0.85), radius=s * 0.12, fill=color)
        draw.rounded_rectangle((cx - s * 0.9, cy - s * 0.5, cx + s * 0.9, cy - s * 0.05), radius=s * 0.1, fill=color)
        draw.rectangle((cx - s * 0.1, cy - s * 0.5, cx + s * 0.1, cy + s * 0.85), fill=(255, 255, 255, 200))
        draw.ellipse((cx - s * 0.5, cy - s * 0.95, cx - s * 0.05, cy - s * 0.45), outline=color, width=max(2, int(s * 0.14)))
        draw.ellipse((cx + s * 0.05, cy - s * 0.95, cx + s * 0.5, cy - s * 0.45), outline=color, width=max(2, int(s * 0.14)))


def _lux_card_digits(d: dict) -> str:
    """رقم كارت شكلي ثابت لكل عضو (مش حقيقي): 4 أرقام آخر من الـ hash."""
    seed = sum(ord(c) * (i + 7) for i, c in enumerate((d.get("username") or "") + str(d.get("xp", 0) // 1000000)))
    return f"{(seed * 7919) % 10000:04d}"


def render_bank_card(d: dict, avatar_bytes: bytes | None) -> tuple[bytes, str]:
    """كارت الرصيد الفاخر: كارت بلاتيني ثلاثي الأبعاد + حلقة تقدم + بطاقات زجاجية. بترجع (البايتات, "png")."""
    k = LUX_SCALE
    W, H = CARD_W * k, CARD_H * k
    theme = get_theme(d.get("theme"))
    accent, light, dark, label = theme.accent, theme.light, theme.dark, theme.label
    hil = _theme_hilite(theme)
    white = (255, 255, 255)
    gold = (255, 214, 120)
    is_bot = bool(d.get("is_bot"))   # 🤖 حساب البوت (خزنة الضرايب): كلام مخصوص بدل كلام الأعضاء

    def P(*v):
        return tuple(x * k for x in v)

    # ───── الخلفية: تدرج + هالات + خطوط ناعمة + حبيبات ─────
    base = Image.new("RGB", (W, H), theme.bg_left)
    mask = _lux_diag_gradient((W, H), [(0, (0, 0, 0)), (1, (255, 255, 255))]).convert("L")
    mid = tuple(int(c * 0.85) for c in theme.bg_right)
    img = Image.composite(Image.new("RGB", (W, H), mid), base, mask).convert("RGBA")
    img = Image.alpha_composite(img, _bglow((W, H), P(210, 170), 260 * k, accent, 90, 110 * k))
    img = Image.alpha_composite(img, _bglow((W, H), P(900, 70), 200 * k, light, 55, 100 * k))
    img = Image.alpha_composite(img, _bglow((W, H), P(760, 470), 240 * k, accent, 45, 110 * k))

    lines = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lines)
    for i in range(-H, W, 22 * k):   # خطوط قطرية رفيعة جدًا (ملمس فاخر)
        ld.line([(i, H), (i + H, 0)], fill=light + (9,), width=1)
    img = Image.alpha_composite(img, lines)

    # ───── إطار ذهبي رفيع بتدرج ─────
    frame_m = Image.new("L", (W, H), 0)
    fd = ImageDraw.Draw(frame_m)
    fd.rounded_rectangle(P(4, 4, CARD_W - 5, CARD_H - 5), radius=30 * k, outline=255, width=2 * k)
    frame_g = _lux_diag_gradient((W, H), [(0, _lerp_color(light, white, 0.5)), (0.5, _lerp_color(light, dark, 0.35)), (1, light)])
    frame_l = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    frame_l.paste(frame_g, (0, 0), frame_m.point([int(v * 0.75) for v in range(256)]))
    img = Image.alpha_composite(img, frame_l)

    # ───── الكارت البلاتيني (يسار) ─────
    CX0, CY0, CX1, CY1 = 40, 40, 470, 306
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(P(CX0 + 6, CY0 + 18, CX1 - 6, CY1 + 18), radius=34 * k, fill=(0, 0, 0, 190))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(16 * k)))
    img.alpha_composite(_bglow((W, H), P((CX0 + CX1) / 2, CY1 + 6), 190 * k, accent, 70, 50 * k))

    cm = _lux_rr_mask((W, H), (CX0, CY0, CX1, CY1), 30, k)
    card_grad = _lux_diag_gradient((W, H), [(0, _lerp_color(dark, (0, 0, 0), 0.30)), (1, _lerp_color(dark, (0, 0, 0), 0.72))])   # كارت غامق وبسيط
    card = card_grad.convert("RGBA")
    cd = ImageDraw.Draw(card)
    sheen = Image.new("L", (W, H), 0)   # لمعة قطرية
    sd = ImageDraw.Draw(sheen)
    sd.polygon([P(CX0 + 40, CY0 - 10), P(CX0 + 150, CY0 - 10), P(CX0 + 10, CY1 + 10), P(CX0 - 100, CY1 + 10)], fill=22)
    sheen = sheen.filter(ImageFilter.GaussianBlur(26 * k))
    card.paste(Image.new("RGBA", (W, H), white + (255,)), (0, 0), sheen)
    top_glow = Image.linear_gradient("L").resize((W, int(70 * k)))   # حافة علوية لامعة
    glow_mask = Image.new("L", (W, H), 0)
    glow_mask.paste(top_glow.transpose(Image.FLIP_TOP_BOTTOM).point(lambda v: v // 4), (0, CY0 * k))
    card.paste(Image.new("RGBA", (W, H), white + (255,)), (0, 0), glow_mask)
    img.paste(card, (0, 0), cm)
    rim = Image.new("RGBA", (W, H), (0, 0, 0, 0))   # حد داخلي رفيع
    ImageDraw.Draw(rim).rounded_rectangle(P(CX0, CY0, CX1, CY1), radius=30 * k, outline=light + (90,), width=max(1, k))
    img = Image.alpha_composite(img, rim)

    img = Image.alpha_composite(img, _lux_chip((W, H), (CX0 + 28, CY0 + 30, CX0 + 90, CY0 + 76), k))
    img = Image.alpha_composite(img, _lux_contactless((W, H), CX0 + 118, CY0 + 53, k, white))
    LG = 64   # لوجو الفراعنة بدل الجوهرة
    lcx, lcy = CX1 - 56, CY0 + 54
    img = Image.alpha_composite(img, _bglow((W, H), P(lcx, lcy), 46 * k, light, 70, 22 * k))
    logo = get_logo(LG * k, 1.0, light, _lerp_color(light, white, 0.8))
    img.alpha_composite(logo, (int((lcx - LG / 2) * k), int((lcy - LG / 2) * k)))

    draw = ImageDraw.Draw(img)
    lab = shape("إجمالي الخزنة" if is_bot else "إجمالي الثروة")
    draw.text(P(CX1 - 30, CY0 + 118), lab, font=get_bank_font("label", 20 * k), fill=white + (220,), anchor="rs")
    draw.text(P(CX0 + 30, CY0 + 118), shape(CURRENCY_NAME), font=get_bank_font("value", 20 * k), fill=white + (235,), anchor="ls")
    wallet, bank = int(d["coins"]), int(d.get("bank") or 0)
    coins = wallet + bank   # إجمالي الثروة = المحفظة + البنك
    bal = f"{coins:,}"
    if len(bal) > 11:
        bal = compact_number(coins)
    bal_font = _fit_role(draw, bal, (CX1 - CX0 - 60) * k, 72 * k, "num")
    _lux_text_shadow(img, P(CX1 - 30, CY0 + 186), bal, bal_font, white, "rs", blur=4 * k, offset=2 * k, alpha=110)

    draw = ImageDraw.Draw(img)
    digits = _lux_card_digits(d)
    draw.text(P(CX1 - 30, CY1 - 22), f"•••• •••• {digits}", font=get_bank_font("num", 17 * k), fill=white + (190,), anchor="rs")
    tier = shape("الخزنة الرسمية" if is_bot else f"{d['stage_name']}")
    draw.text(P(CX0 + 30, CY1 - 22), tier, font=_fit_role(draw, tier, 190 * k, 24 * k, "value"), fill=white, anchor="ls")

    # ───── اللوجو + الصورة + الاسم (يمين) ─────
    AX, AY, R_AV = 898, 100, 52
    ratio, pct, _big, _sub = _bank_progress(d)
    img = Image.alpha_composite(img, _bglow((W, H), P(AX, AY), 90 * k, accent, 120, 28 * k))
    ring = _lux_ring((W, H), AX, AY, R_AV + 7, 5, ratio, k, tuple(int(c * 0.22) for c in accent),
                     _lerp_color(light, white, 0.4), hil)
    img = Image.alpha_composite(img, ring)
    frame = FRAMES.get(d.get("frame") or "")
    if frame:
        fr = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(fr).ellipse(P(AX - R_AV - 13, AY - R_AV - 13, AX + R_AV + 13, AY + R_AV + 13), outline=frame.ring + (255,), width=3 * k)
        img = Image.alpha_composite(img, fr)
    av = _circle_avatar(avatar_bytes, R_AV * 2 * k)
    img.alpha_composite(av, ((AX - R_AV) * k, (AY - R_AV) * k))

    draw = ImageDraw.Draw(img)
    name = shape(clean_name(d.get("name") or "") or clean_name(d.get("username") or "") or "عضو")
    draw.text(P(AX - R_AV - 22, AY - 6), name, font=_fit_role(draw, name, 330 * k, 46 * k, "name"), fill=white, anchor="rs")
    draw.text(P(AX - R_AV - 22, AY + 26), shape("بنك الفراعنة"), font=get_bank_font("title", 24 * k), fill=gold, anchor="rs")

    # ───── حبات (pills): المرحلة + الاستمرارية ─────
    def pill(x_right: float, y: float, text: str, tint: tuple, star: bool = False) -> float:
        f = get_bank_font("value", 15 * k)
        tw = draw.textlength(text, font=f) / k
        w = tw + 30 + (18 if star else 0)
        box = (x_right - w, y, x_right, y + 30)
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(lay).rounded_rectangle(P(*box), radius=15 * k, fill=tint + (46,), outline=tint + (150,), width=max(1, k))
        img.alpha_composite(lay)
        dd = ImageDraw.Draw(img)
        tx = x_right - 15
        dd.text(P(tx, y + 16), text, font=f, fill=white, anchor="rm")
        if star:
            _lux_star(dd, (x_right - 15 - tw - 11) * k, (y + 15.5) * k, 6.5 * k, gold + (255,))
        return w

    stage_txt = shape("حارس الخزنة" if is_bot else f"مرحلة {d['stage_name']}")
    w1 = pill(AX - R_AV - 22, AY + 46, stage_txt, light, star=True)
    if is_bot:
        streak_txt = shape("صاحي 24/7 من غير نوم")
    else:
        streak_txt = shape(f"{d['streak']} يوم استمرارية") if d["streak"] else shape("ابدأ استمراريتك")
    pill(AX - R_AV - 22 - w1 - 10, AY + 46, streak_txt, hil)
    draw = ImageDraw.Draw(img)

    # ───── شريط التقدم نحو المرحلة التالية ─────
    BX0, BX1, BY = 505, 960, 262
    safe = 1.0 if is_bot else ((bank / coins) if coins > 0 else 0.0)
    cap = shape("الخزنة مفتوحة للجوايز والفعاليات" if is_bot else f"{safe * 100:.0f}% من ثروتك آمنة في البنك")
    draw.text(P(BX1, BY - 14), cap, font=get_bank_font("label", 18 * k), fill=label, anchor="rs")
    draw.text(P(BX0, BY - 14), shape("الجوايز بتطلع من هنا" if is_bot else f"فايدة {BANK_INTEREST_RATE * 100:g}% يوميًا"), font=get_bank_font("value", 16 * k), fill=hil, anchor="ls")
    bar = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bar)
    bd.rounded_rectangle(P(BX0, BY, BX1, BY + 12), radius=6 * k, fill=white + (24,), outline=white + (30,), width=max(1, k))
    img.alpha_composite(bar)
    fill_w = max((BX1 - BX0) * safe, 12)
    fm = _lux_rr_mask((W, H), (BX1 - fill_w, BY, BX1, BY + 12), 6, k)
    fg = _lux_diag_gradient((W, H), [(0, hil), (1, _lerp_color(light, white, 0.35))]).convert("RGBA")
    img.paste(fg, (0, 0), fm)
    img = Image.alpha_composite(img, _bglow((W, H), P(BX1 - fill_w, BY + 6), 16 * k, hil, 190, 8 * k))
    kx, ky = (BX1 - fill_w) * k, (BY + 6) * k
    kd = ImageDraw.Draw(img)
    kd.ellipse((kx - 9 * k, ky - 9 * k, kx + 9 * k, ky + 9 * k), fill=white + (255,))
    kd.ellipse((kx - 5 * k, ky - 5 * k, kx + 5 * k, ky + 5 * k), fill=hil + (255,))

    # ───── البطاقات الزجاجية (3) ─────
    next_int = min(int(bank * BANK_INTEREST_RATE), max(BANK_MAX_BALANCE - bank, 0))
    tiles = [
        (670, "في الخزنة" if is_bot else "في المحفظة", f"{wallet:,}", white, "wallet", gold),
        (355, "في البنك", f"{bank:,}", white, "bank", (130, 205, 255)),
        (40, "الفعاليات" if is_bot else "الفايدة القادمة", "شغّالة" if is_bot else f"+{next_int:,}", hil, "growth", hil),
    ]
    TY0, TY1, TW = 340, 452, 290
    for x0, lab_t, val_t, col, icon, icol in tiles:
        tm = _lux_rr_mask((W, H), (x0, TY0, x0 + TW, TY1), 24, k)
        glass = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        gl = _lux_diag_gradient((W, H), [(0, _lerp_color(light, white, 0.5)), (1, accent)]).convert("RGBA")
        glass.paste(gl, (0, 0), tm.point(lambda v: int(v * 0.16)))
        ImageDraw.Draw(glass).rounded_rectangle(P(x0, TY0, x0 + TW, TY1), radius=24 * k, outline=white + (46,), width=max(1, k))
        hl = Image.new("L", (W, H), 0)   # لمعة الحافة العلوية
        ImageDraw.Draw(hl).line(P(x0 + 30, TY0 + 1, x0 + TW - 30, TY0 + 1), fill=150, width=max(1, k))
        glass.paste(Image.new("RGBA", (W, H), white + (255,)), (0, 0), hl.filter(ImageFilter.GaussianBlur(1)))
        img.alpha_composite(glass)

        ix, iy = x0 + TW - 50, (TY0 + TY1) / 2   # أيقونة داخل مربع ملوّن
        sq = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sq).rounded_rectangle(P(ix - 28, iy - 28, ix + 28, iy + 28), radius=16 * k, fill=icol + (52,), outline=icol + (120,), width=max(1, k))
        img.alpha_composite(sq)
        ic = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        _lux_icon(ImageDraw.Draw(ic), icon, ix * k, iy * k, 13 * k, icol + (255,))
        img.alpha_composite(ic)

        dd = ImageDraw.Draw(img)
        lab_s = shape(lab_t) if _has_ar(lab_t) else lab_t
        val_s = shape(val_t) if _has_ar(val_t) else val_t
        tx = ix - 44
        dd.text(P(tx, iy - 12), lab_s, font=_fit_role(dd, lab_s, (TW - 120) * k, 18 * k, "label"), fill=label, anchor="rs")
        dd.text(P(tx, iy + 30), val_s, font=_fit_role(dd, val_s, (TW - 120) * k, 34 * k, "value"), fill=col, anchor="rs")

    foot = shape("ضرايب السيرفر بتتجمع هنا وبتتوزّع جوايز على الفعاليات" if is_bot else "اكتب  ايداع  أو  سحب  لإدارة فلوسك في البنك")
    ImageDraw.Draw(img).text(P(CARD_W / 2, 478), foot, font=get_bank_font("label", 15 * k), fill=label + (170,), anchor="mm")

    # ───── حبيبات خفيفة جدًا (إحساس خامة فاخرة) ─────
    noise = Image.effect_noise((W // 2, H // 2), 28).resize((W, H), Image.Resampling.BILINEAR)
    img.paste(Image.new("RGBA", (W, H), white + (255,)), (0, 0), noise.point(lambda v: 9 if v > 140 else 0))

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue(), "png"

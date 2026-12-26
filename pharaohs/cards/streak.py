"""كارت الستريك (سلسلة الأيام المتتالية): شعلة، متتبع 7 أيام، جليد الاستمرارية، وشريط الشارة الجاية."""
from __future__ import annotations

import io
import math
from typing import TYPE_CHECKING

from pharaohs.cards.base import (
    CARD_W,
    FRAMES,
    _circle_avatar,
    _diamond,
    _fade_hline,
    _fit_font,
    _grad_text,
    _lerp_color,
    _PulseGlow,
    _ProgressRing,
    clean_name,
    get_font,
    get_logo,
    get_theme,
    shape,
)
from pharaohs.cards.profile import _lux_over, _lux_under, _theme_hilite
from pharaohs.logsetup import log
from pharaohs.pil_compat import Image, ImageDraw
from pharaohs.utils.helpers import now

STREAK_W, STREAK_H = 1000, 440
_WEEKDAYS = ["الاتنين", "التلات", "الأربع", "الخميس", "الجمعة", "السبت", "الأحد"]   # weekday(): الاتنين = 0

# ألوان الشعلة حسب قوة السلسلة: (الخارجي, الأوسط, الداخلي)
_FLAME_TIERS = [
    (0, ((120, 120, 130), (160, 160, 170), (205, 205, 212))),        # مفيش سلسلة: شعلة رماديّة
    (1, ((235, 70, 25), (255, 140, 30), (255, 215, 90))),             # برتقالي
    (7, ((235, 40, 40), (255, 105, 30), (255, 205, 70))),             # أحمر-برتقالي (أسبوع)
    (30, ((40, 120, 255), (80, 190, 255), (200, 240, 255))),          # أزرق (شعلة رع)
    (100, ((200, 140, 20), (255, 200, 60), (255, 244, 190))),         # ذهبي
]


def _flame_colors(streak: int) -> tuple:
    out = _FLAME_TIERS[0][1]
    for floor, cols in _FLAME_TIERS:
        if streak >= floor:
            out = cols
    return out


def _chaikin(points: list[tuple[float, float]], rounds: int = 4) -> list[tuple[float, float]]:
    """تنعيم منحنى مقفول (Chaikin) عشان الشعلة تطلع ناعمة من نقط قليلة."""
    for _ in range(rounds):
        out = []
        for i in range(len(points)):
            (x0, y0), (x1, y1) = points[i], points[(i + 1) % len(points)]
            out.append((0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1))
            out.append((0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1))
        points = out
    return points


_FLAME_PTS = [
    (0.05, -1.0), (0.18, -0.72), (0.38, -0.48), (0.52, -0.18), (0.55, 0.15), (0.45, 0.50), (0.22, 0.78), (0.0, 0.88),
    (-0.25, 0.80), (-0.48, 0.55), (-0.56, 0.20), (-0.48, -0.12), (-0.32, -0.30), (-0.30, -0.05), (-0.18, -0.28), (-0.08, -0.62),
]


def _flame(cx: float, cy: float, size: float, cols: tuple, lit: bool = True, ss: int = 3) -> tuple["Image.Image", tuple[int, int]]:
    """بيرسم شعلة (3 طبقات) على مربع صغير بدقة مضاعفة، ويرجّع (الصورة, مكان اللصق)."""
    half = int(size * 1.15)
    S = half * 2
    patch = Image.new("RGBA", (S * ss, S * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(patch)
    smooth = _chaikin(_FLAME_PTS)
    outer, mid, inner = cols
    for scale, dy, col, alpha in ((1.0, 0.0, outer, 255), (0.72, 0.16, mid, 255), (0.40, 0.34, inner, 255)):
        pts = [((half + x * size * scale) * ss, (half + (y * scale + dy) * size) * ss) for x, y in smooth]
        d.polygon(pts, fill=col + (alpha,))
    return patch.resize((S, S), Image.Resampling.LANCZOS), (int(cx) - half, int(cy) - half)


def render_streak_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """كارت الستريك (PNG) بثيم العضو.

    d: name, theme, frame, bg_image, bg_opacity, streak, best, state (active/at_risk/frozen/broken/none), week (7 قيم bool من الأقدم لليوم),
       freeze, freeze_max, bonus_coins, bonus_xp, next_label, next_remaining, next_ratio, currency
    """
    W, H = STREAK_W, STREAK_H
    theme = get_theme(d.get("theme"))
    frame = FRAMES.get(d.get("frame") or "")
    LIGHT, ACCENT, DARK = theme.light, theme.accent, theme.dark
    LABEL = _lerp_color(theme.label, theme.bg_left, 0.22)
    HIL = _theme_hilite(theme)
    white = (255, 255, 255)
    streak = int(d.get("streak", 0))
    state = d.get("state", "none")
    fcols = _flame_colors(streak if state != "broken" else 0)

    # ───── الخلفية ─────
    img = _lux_under(theme.key).crop((0, 50, CARD_W, 50 + H))
    custom = d.get("bg_image")
    if custom:
        try:
            pic = Image.open(io.BytesIO(custom)).convert("RGBA").resize((W, H), Image.Resampling.LANCZOS)
            op = max(0.0, min(1.0, d.get("bg_opacity", 0.35)))
            pic.putalpha(pic.getchannel("A").point(lambda v: int(v * op)))
            img = Image.alpha_composite(img, pic)
            img = Image.alpha_composite(img, Image.new("RGBA", (W, H), (0, 0, 0, int(min(150, 40 + 120 * op)))))
        except Exception:
            log.exception("Custom card image failed on the streak card, skipping it")
    img = Image.alpha_composite(img, _lux_over(theme.key, W, H))

    # ───── الشعلة (يسار) ─────
    FX, FY = 168, 150
    if state != "broken" and streak > 0:
        _PulseGlow((FX, FY + 8), 120, fcols[1], 120, 26).paste(img, 0.85)
    fl, pos = _flame(FX, FY, 92, fcols)
    img.alpha_composite(fl, pos)

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    tmp = ImageDraw.Draw(img)
    post: list[tuple] = []

    # عدد الأيام
    num = str(streak)
    nf = _fit_font(tmp, num, 190, 104)
    post.append(("grad", (FX, 318), num, nf, fcols))
    post.append(("text", (FX, 352), shape("يوم متتالي"), get_font(26, "bold"), LABEL, "mm"))
    _fade_hline(ov, 48, 288, 384, LIGHT, 110, "right")
    best = d.get("best", 0)
    post.append(("text", (FX, 408), shape(f"أطول سلسلة  {best} يوم"), get_font(20, "regular"), LABEL, "mm"))

    # ───── صورة العضو + حلقة التقدم نحو الشارة الجاية (يمين) ─────
    AX, AY, R = 868, 112, 62
    _PulseGlow((AX, AY), 82, frame.glow if frame else ACCENT, 130, 16).paste(img, 0.8)
    ring = _ProgressRing(AX, AY, 65, 74, max(0.02, min(1.0, d.get("next_ratio", 0.0))), dark=DARK, light=LIGHT, hilite=HIL,
                         track=tuple(int(c * 0.16) for c in ACCENT), rim=frame.ring if frame else LIGHT,
                         outer=frame.outer if frame else None, outer_r=82)
    img.alpha_composite(ring.frame(0, shimmer=False), ring.box)
    img.alpha_composite(_circle_avatar(avatar_bytes, R * 2), (AX - R, AY - R))
    img.alpha_composite(get_logo(44, 1.0, DARK, LIGHT), (330 - 22, 56 - 22))

    # ───── الاسم + حالة السلسلة ─────
    RX1, RX0 = 770, 340
    name = shape(clean_name(d.get("name") or "عضو"))
    post.append(("text", (RX1, 88), name, _fit_font(tmp, name, 400, 40), white, "rs"))
    status_map = {
        "active": ("نشطت النهارده", (110, 230, 150)),
        "at_risk": ("اتحرّك النهارده عشان سلسلتك متتكسرش", (255, 190, 90)),
        "frozen": ("الجليد هينقذ سلسلتك لو نشطت النهارده", (120, 200, 255)),
        "broken": ("السلسلة اتكسرت، ابدأ من النهارده", (255, 120, 110)),
        "none": ("ابدأ سلسلتك النهارده", LABEL),
    }
    st_text, st_col = status_map.get(state, status_map["none"])
    pill_f = get_font(19, "bold")
    st_s = shape(st_text)
    pw = tmp.textlength(st_s, font=pill_f)
    od.rounded_rectangle((RX1 - pw - 28, 104, RX1, 138), radius=17, fill=st_col + (40,), outline=st_col + (150,), width=2)
    post.append(("text", (RX1 - 14, 121), st_s, pill_f, st_col if st_col != LABEL else white, "rm"))

    # ───── متتبع 7 أيام ─────
    week = list(d.get("week") or [False] * 7)[-7:]
    TY = 196
    _fade_hline(ov, RX0, 940, 170, LIGHT, 110, "right")
    _diamond(od, RX0, 171, 5, LIGHT + (240,))
    post.append(("text", (RX0 + 18, 152), shape("آخر 7 أيام"), get_font(21, "bold"), LIGHT, "lm"))
    for i in range(7):
        x = 905 - i * 94   # اليوم الأحدث على اليمين
        idx = 6 - i
        done = bool(week[idx]) if idx < len(week) else False
        is_today = idx == len(week) - 1
        r = 24
        if done:
            od.ellipse((x - r, TY + 18 - r, x + r, TY + 18 + r), fill=fcols[1] + (230,), outline=fcols[2] + (255,), width=3)
            # علامة صح
            od.line([(x - 10, TY + 18), (x - 3, TY + 26), (x + 11, TY + 8)], fill=(255, 255, 255, 255), width=5, joint="curve")
        else:
            od.ellipse((x - r, TY + 18 - r, x + r, TY + 18 + r), fill=(0, 0, 0, 90), outline=LIGHT + (80,), width=2)
        if is_today:
            od.ellipse((x - r - 6, TY + 18 - r - 6, x + r + 6, TY + 18 + r + 6), outline=HIL + (230,), width=2)
        wd = _WEEKDAYS[(now().weekday() - (len(week) - 1 - idx)) % 7]
        post.append(("text", (x, TY + 58), shape("النهارده" if is_today else wd), get_font(16, "regular"), HIL if is_today else LABEL, "mm"))

    # ───── 3 بطاقات: الجليد / بونص اليومية / مكافأة XP ─────
    cur = d.get("currency", "جنيه")
    tiles = [
        ("🧊 جليد الاستمرارية", f"{d.get('freeze', 0)}/{d.get('freeze_max', 3)}", (120, 200, 255)),
        ("بونص اليومية", f"+{d.get('bonus_coins', 0):,} {cur}", (255, 214, 120)),
        ("مكافأة النشاط", f"+{d.get('bonus_xp', 0)} XP", (150, 235, 160)),
    ]
    TX1, TW, GAP, TY0, TY1 = 940, 188, 14, 286, 350
    for i, (lab, val, col) in enumerate(tiles):
        x1 = TX1 - i * (TW + GAP)
        x0 = x1 - TW
        od.rounded_rectangle((x0, TY0, x1, TY1), radius=14, fill=(0, 0, 0, 70), outline=LIGHT + (70,), width=1)
        od.rounded_rectangle((x1 - 5, TY0 + 12, x1 - 2, TY1 - 12), radius=2, fill=col + (230,))
        lab_s = lab if lab.startswith("🧊") is False else lab[2:].strip()
        post.append(("text", (x1 - 16, TY0 + 20), shape(lab_s), get_font(16, "regular"), LABEL, "rm"))
        vs = shape(val) if any("\u0600" <= c <= "\u06ff" for c in val) else val
        post.append(("text", (x1 - 16, TY0 + 46), vs, _fit_font(tmp, vs, TW - 30, 25), white, "rm"))

    # ───── شريط الشارة الجاية ─────
    BY = 396
    BX0, BX1 = 340, 940
    next_label = d.get("next_label")
    if next_label:
        rem = d.get("next_remaining", 0)
        txt = shape(f"{next_label} • باقي {rem} يوم")
    else:
        txt = shape("وصلت لأعلى هدف! أنت أسطورة 👑".replace(" 👑", ""))
    post.append(("text", (BX1, BY - 18), txt, get_font(20, "regular"), LABEL, "rs"))
    ratio = max(0.0, min(1.0, d.get("next_ratio", 1.0 if not next_label else 0.0)))
    od.rounded_rectangle((BX0, BY, BX1, BY + 14), radius=7, fill=(0, 0, 0, 100), outline=LIGHT + (60,), width=1)
    fw = max(14, (BX1 - BX0) * ratio)
    od.rounded_rectangle((BX1 - fw, BY, BX1, BY + 14), radius=7, fill=fcols[1] + (255,))
    od.rounded_rectangle((BX1 - fw + 4, BY + 2, BX1 - 4, BY + 5), radius=2, fill=fcols[2] + (150,))
    post.append(("text", (BX0, BY - 18), f"{ratio * 100:.0f}%", get_font(20, "bold"), HIL, "ls"))

    img.alpha_composite(ov)
    for item in post:
        if item[0] == "text":
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
        else:
            _, xy, text, font, cols = item
            _grad_text(img, xy, text, font, "ms", _lerp_color(cols[2], white, 0.6), cols[1])
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()

"""كارت الستريك (سلسلة الأيام المتتالية): شعلة، متتبع 7 أيام، جليد الاستمرارية، وشريط الشارة الجاية."""
from __future__ import annotations

from pharaohs.cards.base import _PulseGlow, clean_name
from pharaohs.cards.clean import CHAMPAGNE, S, WHITE, CleanCard
from pharaohs.pil_compat import Image, ImageDraw
from pharaohs.utils.helpers import now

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
    """كارت الستريك (PNG): الصورة والاسم، الشعلة وعدد الأيام، آخر 7 أيام، الشارة الجاية، وصف إحصائيات.

    d: name, theme, frame, bg_image, bg_opacity, streak, best, state (active/at_risk/frozen/broken/none), week (7 قيم bool من الأقدم لليوم),
       freeze, freeze_max, bonus_coins, bonus_xp, next_label, next_remaining, next_ratio, currency, has_room
    """
    c = CleanCard(d, 440)
    streak = int(d.get("streak", 0))
    state = d.get("state", "none")
    cols = _flame_colors(streak if state != "broken" else 0)

    c.avatar(avatar_bytes, 878, 112, 66)
    c.title(774, 88, clean_name(d.get("name") or "") or "عضو", 48, "rm", max_w=430)
    text, color = {
        "active": ("نشطت النهارده", (110, 230, 150)),
        "at_risk": ("ابعت في روم الستريك عشان متتكسرش" if d.get("has_room") else "اتحرّك النهارده عشان سلسلتك متتكسرش",
                    (255, 190, 90)),
        "frozen": ("الجليد هينقذ سلسلتك لو نشطت النهارده", (120, 200, 255)),
        "broken": ("السلسلة اتكسرت، ابدأ من النهارده", (255, 130, 120)),
    }.get(state, ("ابدأ سلسلتك النهارده", c.muted))
    c.circle(768, 140, 6, fill=color + (255,))
    c.text(752, 140, text, 21, color, "rm", "regular", max_w=420)

    # الشعلة + عدد الأيام (شمال)
    if streak > 0 and state != "broken":
        _PulseGlow((88 * S, 112 * S), 60 * S, cols[1], 90, 24 * S).paste(c.img, 0.8)
    flame, pos = _flame(88 * S, 104 * S, 58 * S, cols)
    c.img.alpha_composite(flame, pos)
    c.title(214, 100, str(streak), 100, max_w=150)
    c.text(214, 170, "يوم متتالي", 21, c.muted, weight="regular")

    # آخر 7 أيام: النهارده على أقصى اليمين
    week = list(d.get("week") or [False] * 7)[-7:]
    week = [False] * (7 - len(week)) + week
    for i in range(7):
        x, idx = 916 - i * 138.7, 6 - i
        today = idx == 6
        if week[idx]:
            c.circle(x, 226, 23, fill=cols[1] + (255,), outline=CHAMPAGNE + (230,), width=2)
            c.line([(x - 9, 227), (x - 3, 233), (x + 10, 219)], WHITE + (255,), 4)
        else:
            c.circle(x, 226, 23, fill=WHITE + (18,), outline=c.soft + (60,), width=1.5)
        if today:
            c.circle(x, 226, 29, outline=c.soft + (230,), width=2)
        day = "النهارده" if today else _WEEKDAYS[(now().weekday() - (6 - idx)) % 7]
        c.text(x, 271, day, 16, WHITE if today else c.muted, weight="regular")

    # الشارة الجاية
    label = d.get("next_label")
    ratio = d.get("next_ratio", 0.0) if label else 1.0
    c.text(960, 304, f"{label}: باقي {d.get('next_remaining', 0)} يوم" if label else "وصلت لأعلى هدف", 18,
           c.soft, "rm", "regular")
    c.text(40, 304, f"{ratio * 100:.0f}%", 18, c.muted, "lm")
    c.bar(40, 960, 320, ratio, cols[1], 8)

    c.stats(344, 416, [
        ("أطول سلسلة", f"{d.get('best', 0)} يوم"),
        ("جليد الاستمرارية", f"{d.get('freeze', 0)} من {d.get('freeze_max', 3)}"),
        ("بونص اليومية", f"+{d.get('bonus_coins', 0):,} {d.get('currency', 'جنيه')}"),
        ("مكافأة النشاط", f"+{d.get('bonus_xp', 0)} XP"),
    ])
    return c.png()

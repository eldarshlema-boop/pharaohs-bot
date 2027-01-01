"""كروت روم الستريك: «يوم جديد» وتنبيه اللي سلسلتهم هتقع."""
from __future__ import annotations

from pharaohs.cards.base import _PulseGlow, clean_name
from pharaohs.cards.clean import CHAMPAGNE, GOLD, S, WHITE, CleanCard
from pharaohs.cards.streak import _flame, _flame_colors


def _put_flame(c: CleanCard, cx: int, cy: int, size: int, streak: int, glow: bool = False) -> None:
    cols = _flame_colors(streak)
    if glow:
        _PulseGlow((cx * S, cy * S), int(size * 1.05) * S, cols[1], 90, 24 * S).paste(c.img, 0.8)
    flame, pos = _flame(cx * S, cy * S, size * S, cols)
    c.img.alpha_composite(flame, pos)


def count_word(n: int, one: str, two: str, few: str, many: str) -> str:
    """العدد بالعربي: عضو واحد، عضوين، 3 أعضاء، 11 عضو."""
    if n == 1:
        return one
    if n == 2:
        return two
    return f"{n} {few if 3 <= n <= 10 else many}"


def render_new_day_card(d: dict) -> bytes:
    """d: date_text, guild_name, report_day, total, active, new, shields, failed, longest, top=[(name, streak, avatar_bytes)]"""
    top = d.get("top") or []
    c = CleanCard(d, 690 if top else 450)
    c.title(954, 96, "يوم جديد", 82, "rm")
    c.text(954, 164, d["date_text"], 26, c.soft, "rm", "regular", max_w=520)
    c.text(954, 200, clean_name(d.get("guild_name") or ""), 20, GOLD, "rm", max_w=520)
    _put_flame(c, 102, 118, 62, max(d.get("longest", 0), 1), glow=True)
    c.title(250, 106, str(d.get("longest", 0)), 88, max_w=170)
    c.text(250, 176, "أطول سلسلة شغالة", 19, c.muted, weight="regular")

    c.stats(234, 318, [("المشاركين", f"{d['total']:,}"), ("سجلوا امبارح", f"{d['active']:,}"), ("جداد", f"{d['new']:,}")])
    c.stats(330, 414, [("جليد اتستخدم", f"{d['shields']:,}"), ("سلاسل وقعت", f"{d['failed']:,}"), ("يوم التقرير", d["report_day"])])

    if top:
        c.divider(452, "أقوى السلاسل")
        # الأول في النص، التاني يمينه، التالت شماله
        for place, ((name, streak, avatar), x) in enumerate(zip(top, (500, 790, 210)), start=1):
            r, cy = (52, 540) if place == 1 else (42, 546)
            c.avatar(avatar, x, cy, r)
            c.circle(x, cy + r + 6, 13, fill=GOLD + (255,), outline=CHAMPAGNE + (255,), width=1.5)
            c.text(x, cy + r + 6, str(place), 16, c.ink)
            c.title(x, 630, clean_name(name) or "عضو", 27, max_w=250)
            c.text(x, 660, f"{streak} يوم", 19, _flame_colors(streak)[2], max_w=200)
    return c.png()


def render_reminder_card(d: dict) -> bytes:
    """d: final (bool), hours_left, pending (العدد الكلي), members=[(name, streak, avatar_bytes)] أول 8 بس"""
    members = d["members"][:8]
    rows = (len(members) + 1) // 2
    extra = d["pending"] - len(members)
    c = CleanCard(d, 212 + rows * 92 + 66)
    final = d.get("final")
    accent = (255, 118, 96) if final else (255, 186, 84)

    c.title(954, 92, "آخر تنبيه" if final else "سلسلتك في خطر", 70, "rm", max_w=560,
            bottom=(255, 170, 140) if final else CHAMPAGNE)
    left = count_word(d["hours_left"], "ساعة واحدة", "ساعتين", "ساعات", "ساعة")
    c.text(954, 158, f"باقي {left} على نهاية اليوم", 25, accent, "rm", max_w=560)
    c.title(160, 88, str(d["pending"]), 92, max_w=200)
    c.text(160, 158, "لسه ما سجلوش", 20, c.muted, weight="regular")

    for i, (name, streak, avatar) in enumerate(members):
        x1 = 960 - (i % 2) * 466
        x0 = x1 - 454
        y = 198 + (i // 2) * 92
        c.rect((x0, y, x1, y + 80), 20, fill=WHITE + (14,), outline=GOLD + (80,))
        c.avatar(avatar, x1 - 46, y + 40, 25)
        c.title(x1 - 96, y + 40, clean_name(name) or "عضو", 28, "rm", max_w=220)
        _put_flame(c, x0 + 38, y + 40, 24, streak)
        c.title(x0 + 88, y + 40, str(streak), 36, max_w=62)

    foot = "صورة أو ستيكر في روم الستريك تنقذ سلسلتك"
    if extra > 0:
        foot += f"، وفيه {count_word(extra, 'عضو كمان', 'عضوين كمان', 'أعضاء كمان', 'عضو كمان')}"
    c.text(500, c.H - 42, foot, 21, c.soft, weight="regular", max_w=900)
    return c.png()

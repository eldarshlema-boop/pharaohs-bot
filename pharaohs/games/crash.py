"""أدوات لعبة الصاروخ (تحليل السحب التلقائي وشريط المضاعف)."""
from __future__ import annotations

import math

from pharaohs.config.games import CRASH_MAX
from pharaohs.games.lobby import _ARABIC_DIGITS


CRASH_MIN_AUTO = 1.1                 # أقل مضاعف مسموح للسحب التلقائي (صاروخ 100 1.5)


def parse_crash_auto(raw: str) -> float | None:
    """سحب تلقائي: 2 • 2.5 • x2 • ×2 • 2x (من CRASH_MIN_AUTO لحد CRASH_MAX). بيرجّع None لو مش مقبول."""
    t = raw.strip().lower().translate(_ARABIC_DIGITS).replace("×", "x").replace("٫", ".").strip("x")
    try:
        v = float(t)
    except ValueError:
        return None
    return round(v, 2) if CRASH_MIN_AUTO <= v <= CRASH_MAX else None


_CRASH_BAR_PAL = ["🟩"] * 4 + ["🟨"] * 3 + ["🟧"] * 3 + ["🟥"] * 2


def crash_bar(m: float, cells: int = 12) -> str:
    """شريط الطيران: بيملا مع المضاعف (الشريط كله = ×10) والصاروخ على راسه، واللون بيسخن كل ما تعلى."""
    frac = min(1.0, math.log(max(m, 1.0)) / math.log(10))
    filled = max(1, round(frac * cells))
    return "".join((("🚀" if i == filled - 1 else _CRASH_BAR_PAL[i]) if i < filled else "⬛") for i in range(cells))


def crash_color(m: float) -> int:
    return 0x2ECC71 if m < 1.5 else (0xF1C40F if m < 2.5 else (0xE67E22 if m < 5 else 0xE74C3C))

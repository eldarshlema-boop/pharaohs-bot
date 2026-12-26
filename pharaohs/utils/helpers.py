"""دوال مساعدة: الوقت والأسبوع (القاهرة)، المراحل، شريط التقدم."""
from __future__ import annotations

from typing import TYPE_CHECKING

import bisect
import math
from datetime import datetime, timedelta

from pharaohs.config.core import TZ
from pharaohs.config.progression import (
    MAX_WEEKLY_LEVEL,
    WEEKLY_LEVEL_BASE,
    WEEKLY_LEVEL_HARD_FROM,
    WEEKLY_LEVEL_HARD_RATE,
    WEEKLY_LEVEL_MULT,
)
from pharaohs.data.journey import STAGES

if TYPE_CHECKING:
    from pharaohs.data.journey import Stage


# ═════════════════════════════ دوال مساعدة ═════════════════════════════
def now() -> datetime:
    return datetime.now(TZ)


def day_key(offset_days: int = 0) -> str:
    return (now() - timedelta(days=offset_days)).strftime("%Y-%m-%d")


WEEK_START_DAY = 4   # اليوم اللي الأسبوع بيبدأ فيه (الاتنين=0 ... الجمعة=4): الأسبوع من الجمعة 00:00 للجمعة اللي بعدها بتوقيت القاهرة


def week_start(dt: datetime | None = None) -> datetime:
    """بداية الأسبوع الحالي = آخر جمعة 00:00 (بتوقيت القاهرة)."""
    n = dt or now()
    back = (n.weekday() - WEEK_START_DAY) % 7
    return (n - timedelta(days=back)).replace(hour=0, minute=0, second=0, microsecond=0)


def week_key() -> str:
    """مفتاح الأسبوع الحالي = تاريخ الجمعة اللي بدأ فيها (مثلًا F2026-11-06)."""
    return "F" + week_start().strftime("%Y-%m-%d")


def prev_week_key() -> str:
    """مفتاح الأسبوع اللي فات (لتوزيع الجوايز)."""
    return "F" + (week_start() - timedelta(days=7)).strftime("%Y-%m-%d")


def progress_bar(current: int, total: int, length: int = 10) -> str:
    ratio = 1.0 if total <= 0 else min(max(current / total, 0), 1)
    filled = round(ratio * length)
    return "▰" * filled + "▱" * (length - filled)


def stage_index(xp: int) -> int:
    idx = 0
    for i, stage in enumerate(STAGES):
        if xp >= stage.min_xp:
            idx = i
    return idx


def get_stage(xp: int) -> Stage:
    return STAGES[stage_index(xp)]


def _weekly_step(n: int) -> int:
    """XP المطلوب للانتقال من المستوى n-1 للمستوى n: بيكبر مع n، وبعد WEEKLY_LEVEL_HARD_FROM بيكبر أسرع."""
    return round(WEEKLY_LEVEL_BASE * n * (1 + max(0, n - WEEKLY_LEVEL_HARD_FROM) * WEEKLY_LEVEL_HARD_RATE) * WEEKLY_LEVEL_MULT)


def _build_weekly_table() -> list[int]:
    table = [0]
    for n in range(1, MAX_WEEKLY_LEVEL + 1):
        table.append(table[-1] + _weekly_step(n))
    return table


_WEEKLY_TABLE = _build_weekly_table()   # _WEEKLY_TABLE[N] = إجمالي XP الأسبوع للمستوى N


def weekly_level_xp(level: int) -> int:
    """إجمالي XP الأسبوع المطلوب عشان توصل للمستوى ده."""
    if level <= 0:
        return 0
    if level < len(_WEEKLY_TABLE):
        return _WEEKLY_TABLE[level]
    return _WEEKLY_TABLE[-1] + sum(_weekly_step(n) for n in range(len(_WEEKLY_TABLE), level + 1))


def weekly_level(xp: int) -> int:
    return min(bisect.bisect_right(_WEEKLY_TABLE, max(xp, 0)) - 1, MAX_WEEKLY_LEVEL)


def next_week_start() -> datetime:
    """أول لحظة في الأسبوع الجاي (الجمعة 00:00 بتوقيت القاهرة) = وقت تصفير المستوى وتوزيع الجوايز."""
    return week_start() + timedelta(days=7)


def get_next_stage(xp: int) -> Stage | None:
    idx = stage_index(xp)
    return STAGES[idx + 1] if idx + 1 < len(STAGES) else None


# ═════════════════════════════ AFK (غايب) ═════════════════════════════
def format_duration(seconds: float) -> str:
    """مدة بالعربي (أكبر وحدتين): 2 ساعة و 5 دقيقة."""
    seconds = max(int(seconds), 0)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, sec = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d} يوم")
    if h:
        parts.append(f"{h} ساعة")
    if m:
        parts.append(f"{m} دقيقة")
    if not parts:
        parts.append(f"{sec} ثانية")
    return " و ".join(parts[:2])

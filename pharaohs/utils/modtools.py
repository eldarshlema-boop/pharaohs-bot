"""أدوات نظام الإدارة: تحليل المدد، فحص الصلاحيات وتسلسل الرتب، وبناء الإيمبدات."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

import discord

from pharaohs.config.moderation import ACTIONS, STATEFUL_ACTIONS
from pharaohs.utils.permissions import is_power_admin

_UNITS: dict[str, int] = {}
for _names, _size in (
    (("s", "sec", "secs", "second", "seconds", "ث", "ثانية", "ثواني"), 1),
    (("m", "min", "mins", "minute", "minutes", "د", "دقيقة", "دقايق", "دقائق"), 60),
    (("h", "hr", "hrs", "hour", "hours", "س", "ساعة", "ساعات"), 3600),
    (("d", "day", "days", "ي", "يوم", "ايام", "أيام"), 86400),
    (("w", "week", "weeks", "اسبوع", "أسبوع", "اسابيع", "أسابيع"), 604800),
):
    for _n in _names:
        _UNITS[_n] = _size

_DUR_RE = re.compile(r"(\d+)\s*([a-zA-Z\u0621-\u064A]+)")


def parse_duration(text: str | None) -> int | None:
    """'10m' / '2h' / '1d' / '1h30m' / '45' (دقايق) -> ثواني. None لو الصيغة غلط."""
    text = (text or "").strip()
    if not text:
        return None
    if text.isdigit():
        return int(text) * 60 or None
    matches = list(_DUR_RE.finditer(text))
    if not matches:
        return None
    if re.sub(r"\s+", "", "".join(m.group(0) for m in matches)) != re.sub(r"\s+", "", text):
        return None
    total = 0
    for m in matches:
        unit = _UNITS.get(m.group(2).lower())
        if unit is None:
            return None
        total += int(m.group(1)) * unit
    return total or None


def fmt_duration(seconds: int | None) -> str:
    seconds = int(seconds or 0)
    parts: list[str] = []
    for name, size in (("يوم", 86400), ("ساعة", 3600), ("دقيقة", 60), ("ثانية", 1)):
        n, seconds = divmod(seconds, size)
        if n:
            parts.append(f"{n} {name}")
    return " و".join(parts[:3]) or "0 ثانية"


def ts(value: datetime | int | float, style: str = "R") -> str:
    if isinstance(value, datetime):
        value = value.timestamp()
    return f"<t:{int(value)}:{style}>"


def short(text: str | None, limit: int = 100) -> str:
    text = (text or "—").replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ───── صلاحيات ─────
def has_staff_access(member: discord.Member, perm: str | None, settings: dict | None, *,
                     allow_mod_role: bool = True) -> bool:
    """أونر البوت / أدمن / صاحب الصلاحية المطلوبة / صاحب رتبة إدارة (لو allow_mod_role)."""
    if is_power_admin(member):
        return True
    gp = member.guild_permissions
    if gp.administrator or (perm and getattr(gp, perm, False)):
        return True
    if allow_mod_role and settings:
        ids = set(settings.get("mod_roles", []))
        if ids and any(r.id in ids for r in member.roles):
            return True
    return False


def hierarchy_error(guild: discord.Guild, moderator: discord.abc.User, target: discord.Member | None,
                    target_id: int) -> str | None:
    me = guild.me
    if target_id == moderator.id:
        return "مينفعش تنفّذ الأمر ده على نفسك."
    if me is not None and target_id == me.id:
        return "مش هنفّذ ده عليّ أنا 😅"
    if target_id == guild.owner_id:
        return "ده صاحب السيرفر، مينفعش."
    if target is None:
        return None
    bypass = moderator.id == guild.owner_id or (me is not None and moderator.id == me.id) or is_power_admin(moderator)
    top = getattr(moderator, "top_role", None)
    if not bypass and top is not None and target.top_role >= top:
        return "رتبته أعلى منك أو زي رتبتك."
    if me is not None and target.top_role >= me.top_role:
        return "رتبته أعلى من رتبة البوت. ارفع رتبة البوت فوق الرتبة دي الأول."
    return None


# ───── إيمبدات ─────
def error_embed(text: str) -> discord.Embed:
    return discord.Embed(description=f"❌ {text}", color=0xE74C3C)


def ok_embed(text: str) -> discord.Embed:
    return discord.Embed(description=f"✅ {text}", color=0x2ECC71)


def info_embed(text: str, title: str | None = None) -> discord.Embed:
    return discord.Embed(title=title, description=text, color=0x3498DB)


def case_embed(case: dict[str, Any]) -> discord.Embed:
    icon, label, color = ACTIONS.get(case["action"], ("📌", case["action"], 0x3498DB))
    e = discord.Embed(title=f"{icon} {label} • حالة #{case['case_id']}", color=color,
                      timestamp=datetime.fromtimestamp(case["created_at"], timezone.utc))
    extra = case.get("extra") or {}
    who = f"<@{case['user_id']}>"
    if extra.get("name"):
        who += f"\n`{extra['name']}`"
    e.add_field(name="👤 العضو", value=f"{who}\n`{case['user_id']}`", inline=True)
    e.add_field(name="🛡️ المشرف", value=f"<@{case['mod_id']}>", inline=True)
    if case.get("duration"):
        e.add_field(name="⏱️ المدة", value=fmt_duration(case["duration"]), inline=True)
    if case.get("expires_at") and case["action"] in ("timeout", "tempban", "warn"):
        e.add_field(name="⌛ بينتهي", value=ts(case["expires_at"]), inline=True)
    e.add_field(name="📄 السبب", value=short(case.get("reason"), 1000), inline=False)
    if extra.get("evidence"):
        e.add_field(name="🧾 الرسالة", value=f"```{short(extra['evidence'], 500)}```", inline=False)
    if not case.get("active", True) and case["action"] in STATEFUL_ACTIONS:
        e.set_footer(text="الحالة دي منتهية أو ملغية")
    return e


def dm_embed(guild: discord.Guild, case: dict[str, Any]) -> discord.Embed:
    icon, label, color = ACTIONS.get(case["action"], ("📌", case["action"], 0x3498DB))
    e = discord.Embed(title=f"{icon} {label} في سيرفر {guild.name}", color=color,
                      description=f"**السبب:** {short(case.get('reason'), 900)}",
                      timestamp=datetime.fromtimestamp(case["created_at"], timezone.utc))
    if case.get("duration"):
        e.add_field(name="⏱️ المدة", value=fmt_duration(case["duration"]))
    e.set_footer(text=f"حالة #{case['case_id']}")
    if guild.icon:
        e.set_thumbnail(url=guild.icon.url)
    return e

"""رقم الستريك اللي بيتضاف على اسم العضو، وقاعدة «السلسلة لسه عايشة؟»."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

import discord

from pharaohs.logsetup import log

if TYPE_CHECKING:
    from pharaohs.db.database import Database

STREAK_SUFFIX = " 🔥 {n}"   # شكل الإضافة على الاسم. لو غيّرت الإيموجي غيّره في _SUFFIX_RE كمان
_SUFFIX_RE = re.compile(r"\s*🔥\s*\d+$")


def strip_streak(name: str) -> str:
    return _SUFFIX_RE.sub("", name)


def with_streak(name: str, n: int) -> str:
    suffix = STREAK_SUFFIX.format(n=n)
    return strip_streak(name)[: 32 - len(suffix)].rstrip() + suffix   # ديسكورد آخره 32 حرف


async def apply_streak_nick(member: discord.Member, n: int) -> bool:
    """n > 0 بيحط الرقم على الاسم، و n = 0 بيشيله. بيرجع False لو البوت ميقدرش يغيّر اسم العضو."""
    me = member.guild.me
    if member.id == member.guild.owner_id or not me.guild_permissions.manage_nicknames or member.top_role >= me.top_role:
        return False
    current = member.nick
    plain = member.global_name or member.name
    if n > 0:
        new: str | None = with_streak(current or plain, n)
    elif current and _SUFFIX_RE.search(current):
        base = strip_streak(current)
        new = None if base == plain else base
    else:
        return True
    if new != current:
        try:
            await member.edit(nick=new, reason="ستريك")
        except discord.HTTPException:
            log.warning("Could not set streak nickname for %s in %s", member.id, member.guild.id)
            return False
    return True


async def expire_streaks(db: "Database", today: str, yesterday: str, day_before: str) -> None:
    """بيسجّل السلاسل اللي وقعت ويصفّرها. السلسلة عايشة لو اتسجلت النهارده أو امبارح، أو أول امبارح ومعاه جليد."""
    dead = (
        "streak>0 AND streak_day<? AND NOT (streak_day=? AND streak>=2 AND EXISTS (SELECT 1 FROM member_perks p "
        "WHERE p.guild_id=members.guild_id AND p.user_id=members.user_id AND p.perk='freeze' AND p.charges>0))"
    )
    await db.execute(
        f"INSERT OR IGNORE INTO streak_breaks (guild_id, user_id, day, lost) "
        f"SELECT guild_id, user_id, ?, streak FROM members WHERE {dead}",
        (today, yesterday, day_before),
    )
    await db.execute(f"UPDATE members SET streak=0 WHERE {dead}", (yesterday, day_before))

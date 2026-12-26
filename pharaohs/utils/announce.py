"""إرسال إعلانات البوت (الترقيات والمهام والشارات)."""
from __future__ import annotations

from typing import Any, Iterable

import discord

from pharaohs.logsetup import log
from pharaohs.utils.guild_settings import announce_channel


# ═════════════════════════════ إعلانات عامة (جوايز الأسبوع وأعياد الميلاد) ═════════════════════════════
async def announce(
    guild: discord.Guild,
    embed: discord.Embed,
    content: str | None = None,
    users: Iterable[discord.abc.Snowflake] = (),
) -> bool:
    """بيبعت إعلان في روم الإعلانات بتاعة السيرفر (/setup channel)، ولو مش متحددة مبيبعتش حاجة."""
    target: Any = announce_channel(guild)
    if target is None:
        return False
    perms = target.permissions_for(guild.me)
    if not (perms.send_messages and perms.embed_links):
        log.warning("Missing send permission in announcement channel (guild %s)", guild.id)
        return False
    try:
        await target.send(
            content=content, embed=embed, allowed_mentions=discord.AllowedMentions(users=list(users))
        )
        return True
    except discord.HTTPException:
        log.warning("Failed to send announcement in guild %s", guild.id)
        return False

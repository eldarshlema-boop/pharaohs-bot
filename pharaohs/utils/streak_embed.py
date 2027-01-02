"""الإيمبد البسيط للستريك (روم الستريك وأمر ستريك)."""
from __future__ import annotations

import discord

PURPLE = 0x7B2CBF


def streak_embed(member: discord.Member, *, title: str, streak: int, emoji: str, note: str = "") -> discord.Embed:
    name = discord.utils.escape_markdown(member.display_name)
    return discord.Embed(
        title=title, description=f"**{name}** {emoji} **{streak}**" + (f"\n{note}" if note else ""), color=PURPLE,
    )

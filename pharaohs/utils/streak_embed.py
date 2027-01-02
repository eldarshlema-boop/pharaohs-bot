"""الإيمبد الموحّد للستريك (روم الستريك وأمر ستريك)."""
from __future__ import annotations

import discord

GOLD, GREEN, RED, GREY = 0xD4AF37, 0x2ECC71, 0xE74C3C, 0x2B2D31
GOALS = (3, 7, 14, 30, 60, 100, 365)


def streak_embed(
    member: discord.Member, *, title: str, streak: int, best: int, color: int = GOLD,
    note: str = "", xp: int = 0, freeze: str = "", emojis: str = "",
) -> discord.Embed:
    goal = next((g for g in GOALS if g > streak), streak + 100)
    filled = min(12, int(streak / goal * 12))
    bar = "▰" * filled + "▱" * (12 - filled)
    emb = discord.Embed(
        description=f"## {streak} يوم متتالي {emojis}\n{member.mention}" + (f"\n{note}" if note else ""),
        color=color, timestamp=discord.utils.utcnow(),
    )
    emb.set_author(name=title, icon_url=member.display_avatar.url)
    emb.set_thumbnail(url=member.display_avatar.url)
    emb.add_field(name="🏆 أطول سلسلة", value=f"`{best} يوم`")
    emb.add_field(name="🎯 الهدف الجاي", value=f"`{goal} يوم`")
    if xp:
        emb.add_field(name="✨ المكافأة", value=f"`+{xp} XP`")
    if freeze:
        emb.add_field(name="🧊 الجليد", value=f"`{freeze}`")
    emb.add_field(name=f"التقدم  •  باقي {goal - streak} يوم", value=f"`{bar}`  **{streak}/{goal}**", inline=False)
    icon = member.guild.icon.url if member.guild.icon else None
    emb.set_footer(text=member.guild.name, icon_url=icon)
    return emb

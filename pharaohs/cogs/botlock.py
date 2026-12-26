"""قفل رومات البوتات."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import discord
from discord.ext import commands

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ قفل الروم على البوتات ═════════════════════════════
BOTLOCK_DENY = ("send_messages", "send_messages_in_threads", "create_public_threads", "create_private_threads")


class BotLock(commands.Cog):
    """يمنع أي بوت تاني (غير بوت الفراعنة) من الكلام في روم معيّن."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.locked: set[int] = set()

    async def cog_load(self) -> None:
        rows = await self.db.fetchall("SELECT channel_id FROM bot_locked_channels")
        self.locked = {r["channel_id"] for r in rows}

    @staticmethod
    def _target(channel: Any) -> discord.TextChannel | None:
        if isinstance(channel, discord.Thread):
            channel = channel.parent
        return channel if isinstance(channel, discord.TextChannel) else None

    @staticmethod
    def _other_bots(guild: discord.Guild) -> list[discord.Member]:
        return [m for m in guild.members if m.bot and m.id != guild.me.id]

    async def _deny(self, channel: discord.TextChannel, member: discord.Member) -> bool:
        ow = channel.overwrites_for(member)
        for perm in BOTLOCK_DENY:
            setattr(ow, perm, False)
        try:
            await channel.set_permissions(member, overwrite=ow, reason="قفل الروم على البوتات")
            return True
        except discord.HTTPException:
            return False

    async def _reset(self, channel: discord.TextChannel, member: discord.Member) -> None:
        ow = channel.overwrites_for(member)
        for perm in BOTLOCK_DENY:
            if getattr(ow, perm) is False:  # بنشيل اللي إحنا حطيناه بس
                setattr(ow, perm, None)
        try:
            await channel.set_permissions(
                member, overwrite=None if ow.is_empty() else ow, reason="فتح الروم للبوتات"
            )
        except discord.HTTPException:
            pass

    async def lock(self, channel: discord.TextChannel) -> tuple[int, int]:
        """بيقفل الروم. بيرجع (عدد البوتات اللي اتقفلت، عدد اللي فشل)."""
        await self.db.execute(
            "INSERT OR IGNORE INTO bot_locked_channels (guild_id, channel_id) VALUES (?, ?)",
            (channel.guild.id, channel.id),
        )
        self.locked.add(channel.id)
        ok = failed = 0
        for member in self._other_bots(channel.guild):
            if await self._deny(channel, member):
                ok += 1
            else:
                failed += 1
        return ok, failed

    async def unlock(self, channel: discord.TextChannel) -> int:
        await self.db.execute("DELETE FROM bot_locked_channels WHERE channel_id=?", (channel.id,))
        self.locked.discard(channel.id)
        bots = self._other_bots(channel.guild)
        for member in bots:
            await self._reset(channel, member)
        return len(bots)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        """بوت جديد دخل السيرفر → نقفله في الرومات المقفولة."""
        if not member.bot or member.id == self.bot.user.id:  # type: ignore[union-attr]
            return
        for cid in list(self.locked):
            channel = member.guild.get_channel(cid)
            if isinstance(channel, discord.TextChannel):
                await self._deny(channel, member)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """شبكة أمان: البوتات اللي معاها Administrator بتتخطى الصلاحيات، فبنمسح رسايلها."""
        if not message.author.bot or message.guild is None or message.author.id == self.bot.user.id:  # type: ignore[union-attr]
            return
        if message.webhook_id:  # الويب هوكس مش بوتات
            return
        ch = message.channel
        parent_id = getattr(ch, "parent_id", None)
        if ch.id not in self.locked and (parent_id is None or parent_id not in self.locked):
            return
        try:
            await message.delete()
        except discord.HTTPException:
            pass

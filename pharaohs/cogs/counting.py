"""روم العدّ."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ البوت ═════════════════════════════
# ═════════════════════════════ روم العداد ═════════════════════════════
COUNTING_NOTICE_SECONDS = 6          # التنبيه اللي بيظهر لصاحب الرقم الغلط بيتمسح بعد كام ثانية


COUNTING_MILESTONE = 100             # البوت بيحتفل كل كام رقم


_COUNT_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


class Counting(commands.Cog):
    """روم العداد: كل واحد يكتب الرقم اللي بعده بالدور، ومينفعش نفس الشخص يعد مرتين ورا بعض."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.state: dict[int, dict[str, int]] = {}   # channel_id → {guild_id, current, last_user, record}
        self.locks: dict[int, asyncio.Lock] = {}

    async def cog_load(self) -> None:
        rows = await self.db.fetchall("SELECT guild_id, channel_id, current, last_user_id, record FROM counting")
        self.state = {
            r["channel_id"]: {
                "guild_id": r["guild_id"], "current": r["current"],
                "last_user": r["last_user_id"], "record": r["record"],
            }
            for r in rows
        }

    # ───── إدارة الروم (بتتندهي من أوامر /admin) ─────
    def channel_of(self, guild_id: int) -> int | None:
        for cid, st in self.state.items():
            if st["guild_id"] == guild_id:
                return cid
        return None

    async def set_channel(self, guild_id: int, channel_id: int) -> None:
        old = self.channel_of(guild_id)
        record = self.state[old]["record"] if old else 0
        if old:
            self.state.pop(old, None)
        await self.db.execute(
            "INSERT INTO counting (guild_id, channel_id, current, last_user_id, record) VALUES (?,?,0,0,?) "
            "ON CONFLICT(guild_id) DO UPDATE SET channel_id=excluded.channel_id, current=0, last_user_id=0",
            (guild_id, channel_id, record),
        )
        self.state[channel_id] = {"guild_id": guild_id, "current": 0, "last_user": 0, "record": record}

    async def disable(self, guild_id: int) -> bool:
        cid = self.channel_of(guild_id)
        if cid is None:
            return False
        self.state.pop(cid, None)
        await self.db.execute("DELETE FROM counting WHERE guild_id=?", (guild_id,))
        return True

    async def reset(self, guild_id: int) -> bool:
        cid = self.channel_of(guild_id)
        if cid is None:
            return False
        st = self.state[cid]
        st["current"], st["last_user"] = 0, 0
        await self._save(st)
        return True

    async def _save(self, st: dict[str, int]) -> None:
        await self.db.execute(
            "UPDATE counting SET current=?, last_user_id=?, record=? WHERE guild_id=?",
            (st["current"], st["last_user"], st["record"], st["guild_id"]),
        )

    # ───── العدّ ─────
    @staticmethod
    async def _react(message: discord.Message, emoji: str) -> None:
        try:
            await message.add_reaction(emoji)
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or message.channel.id not in self.state:
            return
        raw = message.content.strip().translate(_COUNT_DIGITS)
        # أي رسالة مش رقم صافي بتعدّي عادي (الناس تقدر تتكلم) — والأرقام اللي بأصفار زيادة (007) مش بتتحسب
        if not (raw.isascii() and raw.isdigit()) or len(raw) > 15 or str(int(raw)) != raw:
            return
        number = int(raw)
        async with self.locks.setdefault(message.channel.id, asyncio.Lock()):
            st = self.state.get(message.channel.id)
            if st is not None:
                await self._process(message, st, number)

    async def _process(self, message: discord.Message, st: dict[str, int], number: int) -> None:
        uid = message.author.id
        expected = st["current"] + 1
        same_user = st["current"] > 0 and st["last_user"] == uid

        if number == expected and not same_user:
            st["current"], st["last_user"] = number, uid
            new_record = number > st["record"]
            if new_record:
                st["record"] = number
            await self._save(st)
            await self._react(message, "☑️" if new_record else "✅")
            if number % COUNTING_MILESTONE == 0:
                await message.channel.send(
                    embed=make_embed("🎉 إنجاز!", f"وصلتوا للرقم **{number:,}**! كمّلوا يا أبطال 💪")
                )
            return

        # رقم غلط: الرسالة بتتمسح وصاحبها بيتنبّه، والعداد بيكمّل زي ما هو (مفيش كسر)
        if same_user and number == expected:
            reason = "مينفعش تعد مرتين ورا بعض ❌ استنى حد تاني يعد الأول."
        elif number == st["current"] and st["current"] > 0 and not same_user:
            reason = f"حد سبقك بالرقم ده 😅 الرقم الجاي **{expected:,}**."
        else:
            reason = f"الرقم اللي كتبته **{number:,}** غلط ❌ الرقم الجاي **{expected:,}**."
        try:
            await message.delete()
        except discord.HTTPException:   # مفيش صلاحية مسح: على الأقل نعلّم الرسالة
            await self._react(message, "❌")
        try:
            await message.channel.send(
                f"{message.author.mention} {reason}",
                delete_after=COUNTING_NOTICE_SECONDS,
                allowed_mentions=discord.AllowedMentions(users=[message.author]),
            )
        except discord.HTTPException:
            pass

    @app_commands.command(name="counting", description="شوف حالة روم العداد")
    @app_commands.guild_only()
    async def counting(self, interaction: discord.Interaction) -> None:
        cid = self.channel_of(interaction.guild_id)  # type: ignore[arg-type]
        if cid is None:
            await interaction.response.send_message("مفيش روم عداد متحدد في السيرفر ده لسه.", ephemeral=True)
            return
        st = self.state[cid]
        last = f"<@{st['last_user']}>" if st["last_user"] else "—"
        await interaction.response.send_message(
            embed=make_embed(
                "🔢 روم العداد",
                f"الروم: <#{cid}>\n"
                f"العدد الحالي: **{st['current']:,}**\n"
                f"الرقم الجاي: **{st['current'] + 1:,}**\n"
                f"آخر واحد عدّ: {last}\n"
                f"الرقم القياسي: **{st['record']:,}** 🏆",
            ),
            allowed_mentions=discord.AllowedMentions.none(),
        )

"""«@البوت inv @عضو» — إحصائيات الدعوات من غير اشتراك ولا AI.

assistant.py بيستدعي InviteStats.try_text(message, text) قبل أي حاجة تانية.
البيانات من جدول member_invites اللي logs.py بيملّيه (مين دخل بدعوة مين).

التركيب في bot.py (جنب باقي الكوجات):
    from pharaohs.cogs.invite_stats import InviteStats
    await bot.add_cog(InviteStats(bot))
"""
from __future__ import annotations

import re

import discord
from discord.ext import commands

from pharaohs.logsetup import log

COLOR = 0x00B0F4
# «inv» أو invites أو دعوات/دعواتي، وبعدها (اختياري) منشن أو ID العضو
CMD = re.compile(r"^\s*(?:inv(?:ites)?|دعوات(?:ي)?|دعوتي)\b\s*(.*)$", re.I | re.S)
MENTION = re.compile(r"<@!?(\d{15,22})>")
BARE_ID = re.compile(r"\b(\d{15,22})\b")


class InviteStats(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def cog_load(self) -> None:
        await self.bot.db.execute(
            "CREATE TABLE IF NOT EXISTS member_invites (guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,"
            " code TEXT, inviter_id INTEGER, kind TEXT NOT NULL, joined_at INTEGER NOT NULL,"
            " PRIMARY KEY (guild_id, user_id))")

    def _target(self, message: discord.Message, rest: str) -> int:
        """العضو المطلوب: أول منشن (غير البوت) ثم ID ثم صاحب الرسالة نفسه."""
        me = self.bot.user.id if self.bot.user else 0
        for m in message.mentions:
            if m.id != me:
                return m.id
        for rx in (MENTION, BARE_ID):
            for found in rx.findall(rest):
                if int(found) != me:
                    return int(found)
        return message.author.id

    async def try_text(self, message: discord.Message, text: str) -> bool:
        """True لو الرسالة كانت أمر inv واتعامل معاه."""
        if message.guild is None:
            return False
        clean = re.sub(r"<@!?%d>" % (self.bot.user.id if self.bot.user else 0), "", text or "").strip()
        m = CMD.match(clean)
        if not m:
            return False
        guild = message.guild
        uid = self._target(message, m.group(1))
        db = self.bot.db

        rows = await db.fetchall(
            "SELECT user_id, joined_at FROM member_invites WHERE guild_id=? AND inviter_id=? ORDER BY joined_at DESC",
            (guild.id, uid))
        total = len(rows)
        here = sum(1 for r in rows if guild.get_member(int(r["user_id"])) is not None)
        left = total - here
        mine = await db.fetchone(
            "SELECT code, inviter_id, kind, joined_at FROM member_invites WHERE guild_id=? AND user_id=?",
            (guild.id, uid))

        member = guild.get_member(uid)
        who = member.display_name if member else f"{uid}"
        e = discord.Embed(title=f"🔗 دعوات {who}", color=COLOR)
        if member is not None:
            e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name="📨 دعا", value=f"**{total}** عضو")
        e.add_field(name="✅ لسه في السيرفر", value=str(here))
        e.add_field(name="🚪 خرجوا", value=str(left))
        if total:
            last = " • ".join(f"<@{r['user_id']}>" for r in rows[:5])
            e.add_field(name="🆕 آخر اللي دخلوا بدعوته", value=last, inline=False)
        if mine is None:
            by = "غير معروف (دخل قبل تشغيل تتبع الدعوات)"
        elif mine["kind"] == "vanity":
            by = "🌟 الرابط المخصص للسيرفر"
        elif mine["kind"] == "bot":
            by = "🤖 اتضاف من الأدمن"
        elif mine["inviter_id"]:
            by = f"<@{mine['inviter_id']}> • `{mine['code']}`"
        else:
            by = "❔ غير معروف"
        e.add_field(name="👤 اتدعى بواسطة", value=by, inline=False)

        e.set_footer(text="الإحصائيات من وقت تشغيل تتبع الدعوات")
        await message.reply(embed=e, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
        return True


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(InviteStats(bot))

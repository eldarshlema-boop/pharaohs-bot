"""روم الستريك: أول صورة أو ستيكر في اليوم بتسجّل الستريك، والرقم بيظهر جنب اسم العضو.

وكل يوم بتوقيت القاهرة: «يوم جديد» بمنشن everyone، وبعدين تنبيه للي سلسلتهم هتقع (المواعيد في config/progression.py).
الروم بيتحدد بـ /setup channel (روم الستريك). من غير روم، الستريك بيتحسب من أي نشاط زي الأول ومفيش رسايل.
"""
from __future__ import annotations

import io
import re
from typing import TYPE_CHECKING

import discord
from discord.ext import commands, tasks

from pharaohs.cards.base import render_limited
from pharaohs.cards.streak_cards import render_new_day_card, render_reminder_card
from pharaohs.cogs.guild_approval import is_approved
from pharaohs.config.progression import STREAK_EMOJI, STREAK_NEW_DAY_HOUR, STREAK_REMINDER_HOURS
from pharaohs.logsetup import log
from pharaohs.utils import guild_settings as gs
from pharaohs.utils.helpers import day_key, now
from pharaohs.utils.streak import apply_streak_nick, expire_streaks

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

SEND_WINDOW_HOURS = 3   # لو البوت كان واقف وقت الميعاد، يبعت لو رجع خلال المدة دي بس
_DAYS = ["الاتنين", "التلات", "الأربع", "الخميس", "الجمعة", "السبت", "الأحد"]
_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


async def _avatar(member: discord.Member) -> bytes | None:
    try:
        return await member.display_avatar.replace(size=128, format="png").read()
    except discord.HTTPException:
        return None


def _mention_chunks(members: list[discord.Member], limit: int = 1800) -> list[str]:
    """المنشنات مقسومة على رسايل عشان حد ديسكورد (2000 حرف)."""
    chunks = [""]
    for m in members:
        if len(chunks[-1]) + len(m.mention) + 1 > limit:
            chunks.append("")
        chunks[-1] += m.mention + " "
    return [c.strip() for c in chunks if c]

_GIF_LINK_RE = re.compile(r"https?://(?:[\w-]+\.)?(?:tenor\.com|giphy\.com)/\S+", re.IGNORECASE)
_IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp")


def _has_media(message: discord.Message) -> bool:
    """ستيكر، أو صورة مرفوعة، أو GIF من زرار الـ GIF."""
    if message.stickers or _GIF_LINK_RE.search(message.content):
        return True
    return any(
        (a.content_type or "").startswith("image/") or a.filename.lower().endswith(_IMAGE_EXT)
        for a in message.attachments
    )


def _server_emoji(guild: discord.Guild) -> discord.Emoji | str:
    """STREAK_EMOJI لو موجود، وإلا أي إيموجي سيرفر اسمه فيه streak أو fire، وإلا 🔥."""
    usable = [e for e in guild.emojis if e.is_usable()]
    wanted = STREAK_EMOJI.lower()
    for e in usable:
        if wanted and wanted in (e.name.lower(), str(e.id)):
            return e
    return next((e for e in usable if "streak" in e.name.lower() or "fire" in e.name.lower()), "🔥")


def _streak_embed(member: discord.Member, streak: int, best: int, xp: int, emoji: discord.Emoji | str) -> discord.Embed:
    goal = next((g for g in (7, 30, 100, 365) if g > streak), streak + 100)
    filled = int(streak / goal * 12)
    emb = discord.Embed(
        title="تم تسجيل الستريك!",
        description=f"## {emoji} {streak} يوم\n{member.mention}\n`{'▰' * filled}{'▱' * (12 - filled)}` {streak}/{goal}",
        color=0xF5A623,
        timestamp=discord.utils.utcnow(),
    )
    emb.set_author(name=member.display_name, icon_url=member.display_avatar.url)
    emb.set_thumbnail(url=member.display_avatar.url)
    emb.add_field(name="⏮️ السابق", value=f"**{streak - 1}**")
    emb.add_field(name="🔥 الحالي", value=f"**{streak}**")
    emb.add_field(name="🏆 الأفضل", value=f"**{best}**")
    if xp:
        emb.add_field(name="✨ المكافأة", value=f"**+{xp} XP**", inline=False)
    emb.set_footer(text="ارجع بكرة بصورة أو ستيكر عشان سلسلتك تكمل", icon_url=member.guild.icon.url if member.guild.icon else None)
    return emb


class StreakRoom(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.sync_loop.start()
        self.schedule_loop.start()

    def cog_unload(self) -> None:
        self.sync_loop.cancel()
        self.schedule_loop.cancel()

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        member, guild = message.author, message.guild
        if guild is None or member.bot or not isinstance(member, discord.Member):
            return
        room = gs.channel(guild, "streak")
        if room is None or message.channel.id != room.id:
            return
        journey = self.bot.get_cog("Journey")
        if journey is None:
            return
        if not _has_media(message):   # الكلام العادي مبيسجلش يوم
            return
        counted, streak, bonus = await journey.touch_streak(member)  # type: ignore[attr-defined]

        # بنظبط الاسم مع كل صورة/ستيكر (مش أول مرة بس) عشان لو حد غيّره يرجع
        if streak > 0 and await apply_streak_nick(member, streak):
            await self.db.execute(
                "INSERT OR IGNORE INTO streak_nicks (guild_id, user_id) VALUES (?,?)", (guild.id, member.id)
            )
        emoji = _server_emoji(guild)
        if not counted:   # متسجل النهارده: نقوله بدل ما نسكت
            done = discord.Embed(
                title="استريكك متسجل بالفعل ✅",
                description=f"{member.mention} سجّلت يومك النهارده خلاص.\n## {emoji} {streak} يوم\nارجع بكرة عشان تزوّدها.",
                color=0x5865F2,
            )
            done.set_thumbnail(url=member.display_avatar.url)
            try:
                await message.add_reaction(emoji)
                await message.reply(
                    embed=done, mention_author=False, delete_after=30,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.HTTPException:
                log.warning("Could not answer repeated streak in %s", message.channel.id)
            return
        try:
            await message.add_reaction(emoji)
        except discord.HTTPException:
            log.warning("Could not react to streak message in %s", message.channel.id)
        best = (await self.db.get_member(guild.id, member.id))["best_streak"]
        try:
            await message.reply(
                embed=_streak_embed(member, streak, best, bonus, emoji),
                mention_author=False, allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.warning("Could not confirm streak in %s", message.channel.id)
        if bonus:
            await journey.add_xp(member, bonus, message.channel)  # type: ignore[attr-defined]
        await journey.check_badges(member, message.channel)  # type: ignore[attr-defined]

    # ═════════════════════════════ بيانات الكروت ═════════════════════════════
    async def _expire(self) -> None:
        await expire_streaks(self.db, day_key(), day_key(1), day_key(2))

    async def _alive(self, guild: discord.Guild) -> list[tuple[discord.Member, int, str]]:
        """أصحاب السلاسل الشغالة اللي لسه في السيرفر، الأطول الأول."""
        rows = await self.db.fetchall(
            "SELECT user_id, streak, streak_day FROM members WHERE guild_id=? AND streak>0 ORDER BY streak DESC", (guild.id,)
        )
        out = []
        for r in rows:
            member = guild.get_member(r["user_id"])
            if member is not None and not member.bot:
                out.append((member, r["streak"], r["streak_day"]))
        return out

    async def _new_day(self, guild: discord.Guild) -> bytes:
        await self._expire()
        today, yesterday = day_key(), day_key(1)
        log_row = await self.db.fetchone(
            "SELECT COUNT(*) AS active, COALESCE(SUM(is_new),0) AS new, COALESCE(SUM(froze),0) AS shields "
            "FROM streak_log WHERE guild_id=? AND day=?", (guild.id, yesterday),
        )
        failed = await self.db.fetchone(
            "SELECT COUNT(*) AS n FROM streak_breaks WHERE guild_id=? AND day=?", (guild.id, today)
        )
        total = await self.db.fetchone(
            "SELECT COUNT(*) AS n FROM members WHERE guild_id=? AND best_streak>0", (guild.id,)
        )
        alive = await self._alive(guild)
        d = now()
        data = {
            "date_text": f"{_DAYS[d.weekday()]} {d.day} {_MONTHS[d.month - 1]} {d.year}", "guild_name": guild.name,
            "report_day": yesterday, "total": total["n"], "active": log_row["active"], "new": log_row["new"],
            "shields": log_row["shields"], "failed": failed["n"], "longest": alive[0][1] if alive else 0,
            "top": [(m.display_name, s, await _avatar(m)) for m, s, _ in alive[:3]],
        }
        return await render_limited(render_new_day_card, data)

    async def _pending(self, guild: discord.Guild) -> list[tuple[discord.Member, int, str]]:
        await self._expire()
        today = day_key()
        return [x for x in await self._alive(guild) if x[2] < today]

    async def _reminder(self, pending: list, final: bool) -> bytes:
        d = now()
        data = {
            "final": final, "pending": len(pending),
            "hours_left": max(1, 24 - d.hour - (1 if d.minute else 0)),
            "members": [(m.display_name, s, await _avatar(m)) for m, s, _ in pending[:8]],
        }
        return await render_limited(render_reminder_card, data)

    async def preview(self, guild: discord.Guild, viewer: discord.Member, kind: str) -> tuple[str, discord.File]:
        note = "معاينة ليك بس، من غير منشن."
        if kind == "new":
            png = await self._new_day(guild)
        else:
            pending = await self._pending(guild)
            if not pending:
                pending, note = [(viewer, 7, "")], "مفيش حد سلسلته في خطر دلوقتي، فده مثال بيك."
            png = await self._reminder(pending, kind == "final")
        return note, discord.File(io.BytesIO(png), filename="streak.png")

    # ═════════════════════════════ المواعيد اليومية ═════════════════════════════
    async def _post_new_day(self, guild: discord.Guild, room: discord.TextChannel) -> None:
        png = await self._new_day(guild)
        await room.send(
            f"@everyone\n**يوم جديد في الستريك 🔥** ابعت صورة أو ستيكر في {room.mention} وسجّل يومك.",
            file=discord.File(io.BytesIO(png), filename="new-day.png"),
            allowed_mentions=discord.AllowedMentions(everyone=True),
        )

    async def _post_reminder(self, guild: discord.Guild, room: discord.TextChannel, final: bool) -> None:
        pending = await self._pending(guild)
        if not pending:
            return
        png = await self._reminder(pending, final)
        head = "**آخر تنبيه ⏳** سلسلتكم هتقع الساعة 12." if final else "**سلسلتكم في خطر 🔥** سجّلوا قبل الساعة 12."
        pings = discord.AllowedMentions(users=True)
        chunks = _mention_chunks([m for m, _, _ in pending])
        await room.send(
            f"{chunks[0]}\n{head}", file=discord.File(io.BytesIO(png), filename="reminder.png"), allowed_mentions=pings
        )
        for chunk in chunks[1:]:
            await room.send(chunk, allowed_mentions=pings)

    async def run_due(self, guild: discord.Guild) -> None:
        room = gs.channel(guild, "streak")
        if room is None:
            return
        hour, today = now().hour, day_key()
        slots = [("new", STREAK_NEW_DAY_HOUR)] + [(f"r{i}", h) for i, h in enumerate(STREAK_REMINDER_HOURS)]
        for slot, at in slots:
            key = f"streak:sent:{slot}"
            if not at <= hour < at + SEND_WINDOW_HOURS or gs.get(guild.id, key) == today:
                continue
            # بنعلّم قبل الإرسال: لو حصل خطأ في النص منكررش المنشن كل دقيقة
            await gs.set_value(self.db, guild.id, key, today)
            try:
                if slot == "new":
                    await self._post_new_day(guild, room)
                else:
                    await self._post_reminder(guild, room, final=at == STREAK_REMINDER_HOURS[-1])
            except Exception:
                log.exception("Streak %s post failed in guild %s", slot, guild.id)

    @tasks.loop(minutes=1)
    async def schedule_loop(self) -> None:
        if not self.bot.powered:
            return
        primary = self.bot.primary
        for guild in list(self.bot.guilds):
            if not is_approved(guild.id) or (primary is not None and primary.get_guild(guild.id) is not None):
                continue
            try:
                await self.run_due(guild)
            except Exception:
                log.exception("Streak schedule failed for guild %s", guild.id)

    # ───── كل نص ساعة: صفّر السلاسل المكسورة وظبّط الأسماء ─────
    @tasks.loop(minutes=30)
    async def sync_loop(self) -> None:
        try:
            await self._expire()
            for row in await self.db.fetchall("SELECT guild_id, user_id FROM streak_nicks"):
                guild = self.bot.get_guild(row["guild_id"])
                if guild is None:
                    continue
                member = guild.get_member(row["user_id"])
                n = 0
                if member is not None and gs.channel(guild, "streak") is not None:
                    n = (await self.db.get_member(guild.id, member.id))["streak"]
                if member is None or (await apply_streak_nick(member, n) and n == 0):
                    await self.db.execute(
                        "DELETE FROM streak_nicks WHERE guild_id=? AND user_id=?", (row["guild_id"], row["user_id"])
                    )
        except Exception:
            log.exception("Streak sync failed")

    @sync_loop.before_loop
    @schedule_loop.before_loop
    async def _before_loops(self) -> None:
        await self.bot.wait_until_ready()

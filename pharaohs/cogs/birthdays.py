"""أعياد الميلاد."""
from __future__ import annotations

from typing import TYPE_CHECKING

import calendar
from datetime import date, datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.config.progression import BIRTHDAY_COINS, BIRTHDAY_HOUR
from pharaohs.logsetup import log
from pharaohs.utils.announce import announce
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.helpers import now

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ أعياد الميلاد ═════════════════════════════
MONTHS_AR = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


MONTH_CHOICES = [app_commands.Choice(name=name, value=i + 1) for i, name in enumerate(MONTHS_AR)]


def valid_birthday(month: int, day: int) -> bool:
    try:
        date(2000, month, day)  # 2000 سنة كبيسة، فـ 29 فبراير مقبول
        return True
    except ValueError:
        return False


def next_birthday(month: int, day: int, today: date) -> date:
    """أقرب عيد ميلاد جاي (29 فبراير بيتحسب 28 فبراير في السنين العادية)."""
    for year in (today.year, today.year + 1):
        d = 28 if (month, day) == (2, 29) and not calendar.isleap(year) else day
        candidate = date(year, month, d)
        if candidate >= today:
            return candidate
    return date(today.year + 1, month, day if valid_birthday(month, day) else 28)


class Birthdays(commands.Cog):
    """سجّل عيد ميلادك والبوت يهنّيك ويديك هدية عملات."""

    birthday = app_commands.Group(name="birthday", description="أعياد الميلاد", guild_only=True)
    birthdayadmin = app_commands.Group(
        name="birthdayadmin",
        description="إدارة أعياد الميلاد",
        default_permissions=discord.Permissions(administrator=True),
        guild_only=True,
    )

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.check_loop.start()

    def cog_unload(self) -> None:
        self.check_loop.cancel()

    # ───── التهنئة التلقائية ─────
    @tasks.loop(minutes=10)
    async def check_loop(self) -> None:
        n = now()
        if n.hour < BIRTHDAY_HOUR:
            return
        for guild in list(self.bot.guilds):
            try:
                await self.process_guild(guild, n)
            except Exception:
                log.exception("Birthday check failed for guild %s", guild.id)

    @check_loop.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    async def process_guild(self, guild: discord.Guild, n: datetime) -> None:
        dates = {(n.month, n.day)}
        if (n.month, n.day) == (2, 28) and not calendar.isleap(n.year):
            dates.add((2, 29))  # اللي مولود 29 فبراير بيتهنّى 28 في السنين العادية
        for month, day in dates:
            rows = await self.db.fetchall(
                "SELECT user_id FROM birthdays WHERE guild_id=? AND month=? AND day=? AND last_gift_year<?",
                (guild.id, month, day, n.year),
            )
            for r in rows:
                member = guild.get_member(r["user_id"])
                if member is None or member.bot:
                    continue
                claimed = await self.db.execute(  # ذري: الهدية مرة واحدة في السنة
                    "UPDATE birthdays SET last_gift_year=? WHERE guild_id=? AND user_id=? AND last_gift_year<?",
                    (n.year, guild.id, member.id, n.year),
                )
                if claimed == 0:
                    continue
                await self.db.credit(guild.id, member.id, BIRTHDAY_COINS, reason="birthday")
                embed = make_embed(
                    "🎂 عيد ميلاد سعيد!",
                    f"كل سنة وإنت طيب يا {member.mention}! 🎉\n"
                    f"الفراعنة كلهم بيتمنولك سنة مليانة إنجازات، وهديتك: **+{money(BIRTHDAY_COINS)}** 🎁",
                    0xE91E63,
                )
                embed.set_thumbnail(url=member.display_avatar.url)
                await announce(guild, embed, content=member.mention, users=[member])

    # ───── أوامر الأعضاء ─────
    @birthday.command(name="set", description="سجّل عيد ميلادك (مرة واحدة بس)")
    @app_commands.describe(day="اليوم", month="الشهر")
    @app_commands.choices(month=MONTH_CHOICES)
    async def b_set(
        self,
        interaction: discord.Interaction,
        day: app_commands.Range[int, 1, 31],
        month: app_commands.Choice[int],
    ) -> None:
        assert interaction.guild
        if not valid_birthday(month.value, day):
            await interaction.response.send_message("التاريخ ده مش موجود في التقويم 🤔", ephemeral=True)
            return
        inserted = await self.db.execute(
            "INSERT OR IGNORE INTO birthdays (guild_id, user_id, month, day) VALUES (?,?,?,?)",
            (interaction.guild.id, interaction.user.id, month.value, day),
        )
        if inserted == 0:
            row = await self.db.fetchone(
                "SELECT month, day FROM birthdays WHERE guild_id=? AND user_id=?",
                (interaction.guild.id, interaction.user.id),
            )
            await interaction.response.send_message(
                f"عيد ميلادك متسجّل قبل كده: **{row['day']} {MONTHS_AR[row['month'] - 1]}** 🎂\n"
                "لو عايز تغيّره كلّم الإدارة.",  # type: ignore[index]
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            f"✅ اتسجّل عيد ميلادك: **{day} {month.name}** 🎂\n"
            f"هنهنّيك في الشات وهتاخد **{money(BIRTHDAY_COINS)}** هدية. (التاريخ بيتسجل مرة واحدة بس)",
            ephemeral=True,
        )

    @birthday.command(name="view", description="شوف عيد ميلادك أو عيد ميلاد عضو")
    @app_commands.describe(member="العضو (اختياري)")
    async def b_view(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        assert interaction.guild
        member = member or interaction.user  # type: ignore[assignment]
        assert member
        row = await self.db.fetchone(
            "SELECT month, day FROM birthdays WHERE guild_id=? AND user_id=?", (interaction.guild.id, member.id)
        )
        if row is None:
            await interaction.response.send_message(
                f"{member.display_name} لسه مسجّلش عيد ميلاده. سجّله بـ `/birthday set` 🎂", ephemeral=True
            )
            return
        days = (next_birthday(row["month"], row["day"], now().date()) - now().date()).days
        when = "النهارده! 🎉" if days == 0 else f"بعد **{days}** يوم"
        await interaction.response.send_message(
            embed=make_embed(
                f"🎂 عيد ميلاد {member.display_name}",
                f"**{row['day']} {MONTHS_AR[row['month'] - 1]}** • {when}",
            )
        )

    @birthday.command(name="upcoming", description="أقرب أعياد ميلاد في السيرفر")
    async def b_upcoming(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        today = now().date()
        rows = await self.db.fetchall(
            "SELECT user_id, month, day FROM birthdays WHERE guild_id=?", (interaction.guild.id,)
        )
        items = []
        for r in rows:
            if interaction.guild.get_member(r["user_id"]) is None:
                continue
            nxt = next_birthday(r["month"], r["day"], today)
            items.append(((nxt - today).days, r))
        items.sort(key=lambda x: x[0])
        if not items:
            await interaction.response.send_message("مفيش أعياد ميلاد متسجّلة لسه. سجّل ميلادك بـ `/birthday set` 🎂", ephemeral=True)
            return
        lines = [
            f"{'🎉' if d == 0 else '🎂'} <@{r['user_id']}> — {r['day']} {MONTHS_AR[r['month'] - 1]} "
            f"({'النهارده' if d == 0 else f'بعد {d} يوم'})"
            for d, r in items[:10]
        ]
        await interaction.response.send_message(
            embed=make_embed("🎂 أعياد الميلاد الجاية", "\n".join(lines)),
            allowed_mentions=discord.AllowedMentions.none(),
        )

    # ───── أوامر الإدارة ─────
    @birthdayadmin.command(name="set", description="تسجيل أو تعديل عيد ميلاد عضو")
    @app_commands.describe(member="العضو", day="اليوم", month="الشهر")
    @app_commands.choices(month=MONTH_CHOICES)
    async def ba_set(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        day: app_commands.Range[int, 1, 31],
        month: app_commands.Choice[int],
    ) -> None:
        assert interaction.guild
        if not valid_birthday(month.value, day):
            await interaction.response.send_message("التاريخ ده مش موجود في التقويم 🤔", ephemeral=True)
            return
        await self.db.execute(
            "INSERT INTO birthdays (guild_id, user_id, month, day) VALUES (?,?,?,?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET month=excluded.month, day=excluded.day",
            (interaction.guild.id, member.id, month.value, day),
        )
        await interaction.response.send_message(
            f"✅ عيد ميلاد {member.mention} بقى **{day} {month.name}**.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

    @birthdayadmin.command(name="remove", description="مسح عيد ميلاد عضو (عشان يسجله من جديد)")
    @app_commands.describe(member="العضو")
    async def ba_remove(self, interaction: discord.Interaction, member: discord.Member) -> None:
        assert interaction.guild
        n = await self.db.execute(
            "DELETE FROM birthdays WHERE guild_id=? AND user_id=?", (interaction.guild.id, member.id)
        )
        await interaction.response.send_message(
            f"🗑️ اتمسح عيد ميلاد {member.mention}." if n else "العضو ده معندوش عيد ميلاد متسجّل.",
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )

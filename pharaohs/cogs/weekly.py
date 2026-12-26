"""جوايز الأسبوع والسحب الأسبوعي."""
from __future__ import annotations

from typing import TYPE_CHECKING

import random

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.config.core import FOOTER
from pharaohs.config.economy import CURRENCY_EMOJI, CURRENCY_NAME
from pharaohs.config.progression import WEEKLY_MIN_XP, WEEKLY_REWARDS
from pharaohs.data.journey import MEDALS
from pharaohs.logsetup import log
from pharaohs.shop.config import (
    DRAW_MAX_TICKETS,
    DRAW_MIN_ENTRANTS,
    DRAW_PRIZE_BASE,
    DRAW_PRIZE_MAX,
    DRAW_PRIZE_MIN,
    DRAW_TICKET_PRICE,
    SHOP_COLOR,
)
from pharaohs.utils.announce import announce
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.helpers import next_week_start, prev_week_key, week_key

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ جوايز الصدارة الأسبوعية ═════════════════════════════
class WeeklyRewards(commands.Cog):
    """كل أسبوع (بعد ما بيخلص بتوقيت القاهرة) أول 3 في XP الأسبوع بياخدوا عملات وشارة مؤقتة على الكارت."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.check_loop.start()

    def cog_unload(self) -> None:
        self.check_loop.cancel()

    @tasks.loop(minutes=10)
    async def check_loop(self) -> None:
        for guild in list(self.bot.guilds):
            try:
                await self.process_guild(guild)
            except Exception:
                log.exception("Weekly rewards failed for guild %s", guild.id)

    @check_loop.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    async def process_guild(self, guild: discord.Guild) -> None:
        wk = prev_week_key()
        # بنسجّل الأسبوع الأول (مرة واحدة بس حتى لو البوت اتعمله ريستارت)
        claimed = await self.db.execute(
            "INSERT OR IGNORE INTO weekly_awards (guild_id, week_key) VALUES (?, ?)", (guild.id, wk)
        )
        if claimed == 0:
            return
        rows = await self.db.fetchall(
            "SELECT user_id, xp FROM weekly_xp WHERE guild_id=? AND week_key=? AND xp>=? ORDER BY xp DESC LIMIT 15",
            (guild.id, wk, WEEKLY_MIN_XP),
        )
        winners: list[tuple[discord.Member, int]] = []
        for r in rows:
            member = guild.get_member(r["user_id"])
            if member is None or member.bot:
                continue
            winners.append((member, r["xp"]))
            if len(winners) == len(WEEKLY_REWARDS):
                break
        if not winners:
            return

        lines = []
        for place, (member, xp) in enumerate(winners, start=1):
            coins = WEEKLY_REWARDS[place - 1]
            await self.db.credit(guild.id, member.id, coins, reason="weekly_reward")
            await self.db.execute(
                "INSERT OR REPLACE INTO weekly_winners (guild_id, week_key, user_id, place, xp) VALUES (?,?,?,?,?)",
                (guild.id, wk, member.id, place, xp),
            )
            lines.append(f"{MEDALS[place - 1]} {member.mention} — **{xp:,} XP** • **+{coins:,}** {CURRENCY_NAME} {CURRENCY_EMOJI}")
        embed = make_embed(
            "🏆 متصدرين الأسبوع في رحلة الفراعنة",
            "\n".join(lines)
            + "\n\nشارة **متصدر الأسبوع** ظهرت على كروتهم لمدة أسبوع 🏅\nسباق الأسبوع الجديد بدأ، كل XP بتكسبه بيتحسب! 🔥",
            0xF1C40F,
        )
        await announce(guild, embed, users=[m for m, _ in winners])


# ═════════════════════════════ 🎰 السحب الأسبوعي ═════════════════════════════
class WeeklyDraw(commands.Cog):
    """سحب أسبوعي على جايزة فلوس (بتتغير كل أسبوع حوالين DRAW_PRIZE_BASE). التذاكر بتتشترى من المتجر، والسحب بيتم مع بداية الأسبوع."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.draw_loop.start()

    def cog_unload(self) -> None:
        self.draw_loop.cancel()

    # ───── الجايزة والتذاكر ─────
    @staticmethod
    def _roll_prize() -> int:
        raw = random.triangular(DRAW_PRIZE_MIN, DRAW_PRIZE_MAX, DRAW_PRIZE_BASE)
        return min(DRAW_PRIZE_MAX, max(DRAW_PRIZE_MIN, int(round(raw / 500) * 500)))

    async def week_prize(self, gid: int, wk: str | None = None) -> int:
        """جايزة الأسبوع (بتتحدد مرة واحدة عشوائي وبتفضل ثابتة طول الأسبوع حتى لو البوت اتعمله ريستارت)."""
        wk = wk or week_key()
        await self.db.execute(
            "INSERT OR IGNORE INTO weekly_draws (guild_id, week_key, prize) VALUES (?,?,?)", (gid, wk, self._roll_prize())
        )
        row = await self.db.fetchone("SELECT prize FROM weekly_draws WHERE guild_id=? AND week_key=?", (gid, wk))
        return row["prize"]  # type: ignore[index]

    async def tickets_of(self, gid: int, uid: int, wk: str | None = None) -> int:
        row = await self.db.fetchone(
            "SELECT tickets FROM draw_tickets WHERE guild_id=? AND week_key=? AND user_id=?", (gid, wk or week_key(), uid)
        )
        return row["tickets"] if row else 0

    async def add_ticket(self, gid: int, uid: int, spent: int) -> int:
        wk = week_key()
        await self.week_prize(gid, wk)   # نتأكد إن جايزة الأسبوع اتحددت
        await self.db.execute(
            "INSERT INTO draw_tickets (guild_id, week_key, user_id, tickets, spent) VALUES (?,?,?,1,?) "
            "ON CONFLICT(guild_id, week_key, user_id) DO UPDATE SET tickets=tickets+1, spent=spent+excluded.spent",
            (gid, wk, uid, spent),
        )
        return await self.tickets_of(gid, uid, wk)

    async def totals(self, gid: int, wk: str | None = None) -> tuple[int, int]:
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS e, COALESCE(SUM(tickets),0) AS t FROM draw_tickets WHERE guild_id=? AND week_key=? AND tickets>0",
            (gid, wk or week_key()),
        )
        return row["e"], row["t"]  # type: ignore[index]

    # ───── /draw ─────
    @app_commands.command(name="draw", description="السحب الأسبوعي على فلوس: الجايزة وتذاكرك")
    @app_commands.guild_only()
    async def draw(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        gid, uid = interaction.guild.id, interaction.user.id
        prize = await self.week_prize(gid)
        mine = await self.tickets_of(gid, uid)
        entrants, total = await self.totals(gid)
        end_ts = int(next_week_start().timestamp())
        chance = f"{mine / total * 100:.1f}%" if total and mine else "—"
        last = await self.db.fetchone(
            "SELECT prize, winner_id FROM weekly_draws WHERE guild_id=? AND winner_id IS NOT NULL ORDER BY week_key DESC LIMIT 1",
            (gid,),
        )
        embed = make_embed(
            "🎰 السحب الأسبوعي",
            f"جايزة الأسبوع ده: **{money(prize)}** 💰\n"
            f"الجايزة بتتغير كل أسبوع (ممكن تقل وممكن تزيد) والسحب <t:{end_ts}:R> (<t:{end_ts}:f>).\n"
            f"اشتري تذكرتك من `/shop` (قسم 🛡️ حماية وحظ) • السعر **{money(DRAW_TICKET_PRICE)}** • لحد {DRAW_MAX_TICKETS} تذاكر.",
            SHOP_COLOR,
            fields=[
                ("🎟️ تذاكرك", f"`{mine}/{DRAW_MAX_TICKETS}`", True),
                ("🎯 فرصتك", chance, True),
                ("👥 المشتركين", f"{entrants} ({total} تذكرة)", True),
                *((("🏆 فايز الأسبوع اللي فات", f"<@{last['winner_id']}> — {money(last['prize'])}", False),) if last else ()),
            ],
            footer=f"{FOOTER} • لازم {DRAW_MIN_ENTRANTS} مشتركين على الأقل وإلا السحب بيتلغي وبترجعلك فلوسك",
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ───── السحب ─────
    @tasks.loop(minutes=10)
    async def draw_loop(self) -> None:
        for guild in list(self.bot.guilds):
            try:
                await self.process_guild(guild)
            except Exception:
                log.exception("Weekly draw failed for guild %s", guild.id)

    @draw_loop.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    async def process_guild(self, guild: discord.Guild) -> None:
        gid, wk = guild.id, prev_week_key()
        claimed = await self.db.execute(   # ذري: السحب بيتم مرة واحدة بس (ومفيش سحب لو محدش اشترى ولا فتح /draw)
            "UPDATE weekly_draws SET drawn=1 WHERE guild_id=? AND week_key=? AND drawn=0", (gid, wk)
        )
        if claimed == 0:
            return
        prize = await self.week_prize(gid, wk)
        rows = await self.db.fetchall(
            "SELECT user_id, tickets, spent FROM draw_tickets WHERE guild_id=? AND week_key=? AND tickets>0", (gid, wk)
        )
        if not rows:
            return
        # فرز المشتركين: اللي خرج من السيرفر أو بقى بوت بيتشال وتذاكره بترجع فلوس
        valid: list[tuple[discord.Member, int, int]] = []
        for r in rows:
            m = guild.get_member(r["user_id"])
            if m is None or m.bot:
                await self.db.credit(gid, r["user_id"], r["spent"], reason="draw_refund")
            else:
                valid.append((m, r["tickets"], r["spent"]))
        total = sum(t for _, t, _ in valid)
        next_prize = await self.week_prize(gid)
        if len(valid) < DRAW_MIN_ENTRANTS:
            for m, _, spent in valid:
                await self.db.credit(gid, m.id, spent, reason="draw_refund")
            await self.db.execute("UPDATE weekly_draws SET entrants=?, tickets=? WHERE guild_id=? AND week_key=?", (len(valid), total, gid, wk))
            await announce(
                guild,
                make_embed(
                    "🎰 السحب الأسبوعي اتلغى",
                    f"المشتركين مكملوش **{DRAW_MIN_ENTRANTS}**، فاتلغى السحب ورجعنا فلوس التذاكر لأصحابها ✅\n\n"
                    f"🎟️ سحب الأسبوع الجديد: الجايزة **{money(next_prize)}** • اشتري تذكرتك من `/shop`",
                    0x95A5A6,
                ),
                users=[m for m, _, _ in valid],
            )
            return
        winner, wt, _ = random.choices(valid, weights=[t for _, t, _ in valid])[0]
        await self.db.credit(gid, winner.id, prize, reason="draw_win")
        await self.db.execute(
            "UPDATE weekly_draws SET winner_id=?, entrants=?, tickets=? WHERE guild_id=? AND week_key=?",
            (winner.id, len(valid), total, gid, wk),
        )
        ranking = sorted(valid, key=lambda x: (-x[1], x[0].display_name))[:10]   # فرز بعدد التذاكر
        board = "\n".join(f"{'🏆' if m.id == winner.id else '▫️'} {m.mention} — {t} تذكرة" for m, t, _ in ranking)
        await announce(
            guild,
            make_embed(
                "🎰 فايز السحب الأسبوعي!",
                f"مبروك {winner.mention}! كسبت **{money(prize)}** 🎉💰\n"
                f"(فرصته كانت {wt / total * 100:.1f}% من {total} تذكرة و{len(valid)} مشترك)\n\n"
                f"**المشتركين:**\n{board}\n\n"
                f"🎟️ سحب الأسبوع الجديد: الجايزة **{money(next_prize)}** • اشتري تذكرتك من `/shop`",
                0xF1C40F,
            ),
            users=[winner],
        )

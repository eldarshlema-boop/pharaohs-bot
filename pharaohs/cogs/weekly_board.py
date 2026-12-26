"""لوحة الشرف الأسبوعية: كارت صورة بأفضل 3 في (XP / ألعاب / ثروة) بيتنشر لوحده أول ما الأسبوع يخلص.

- XP: من جدول weekly_xp للأسبوع اللي فات.   - ألعاب: عدد الانتصارات (دويلو/جماعي/سولو) في الأسبوع من ledger.
- ثروة: رصيد العضو (محفظة + بنك) لحظة نهاية الأسبوع.   - بيتنشر في روم الإعلانات المحدد للسيرفر (/setup) أو روم النظام.
- /honor : معاينة لوحة الأسبوع الحالي لحد دلوقتي (لمن معاه Manage Server).
بيتنشر مرة واحدة لكل سيرفر في الأسبوع (حتى لو البوت اتعمله ريستارت)، ومش بينشر لوحات قديمة لو البوت اشتغل متأخر.
"""
from __future__ import annotations

import io
from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.cards.base import render_limited
from pharaohs.cards.weekly_board_card import render_weekly_board
from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.logsetup import log
from pharaohs.utils.guild_settings import announce_channel
from pharaohs.utils.helpers import week_key, week_start
from pharaohs.utils.permissions import is_power_admin

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

WIN_REASONS = ("duel_win", "group_win", "solo_win")
POST_WINDOW = timedelta(hours=36)   # بننشر بس في أول 36 ساعة من الأسبوع الجديد
_AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
_AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def _ar_date(dt) -> str:
    return f"{dt.day} {_AR_MONTHS[dt.month - 1]} {dt.year}".translate(_AR_DIGITS)


class WeeklyHonorBoard(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.check_loop.start()

    def cog_unload(self) -> None:
        self.check_loop.cancel()

    # ───── جمع البيانات ─────
    async def _top(self, guild: discord.Guild, rows, value_key: str, limit: int = 3) -> list[tuple[discord.Member, int]]:
        out: list[tuple[discord.Member, int]] = []
        for r in rows:
            m = guild.get_member(r["user_id"])
            if m is None or m.bot:
                continue
            out.append((m, int(r[value_key])))
            if len(out) == limit:
                break
        return out

    async def build_panels(self, guild: discord.Guild, wk: str, start_ts: int, end_ts: int, *, live_wealth: bool = True) -> list[dict]:
        db = self.db
        xp_rows = await db.fetchall(
            "SELECT user_id, xp FROM weekly_xp WHERE guild_id=? AND week_key=? AND xp>0 ORDER BY xp DESC LIMIT 30", (guild.id, wk))
        game_rows = await db.fetchall(
            f"SELECT user_id, COUNT(*) AS wins, SUM(amount) AS won FROM ledger WHERE guild_id=? AND created_ts>=? AND created_ts<? "
            f"AND reason IN ({','.join('?' * len(WIN_REASONS))}) GROUP BY user_id ORDER BY wins DESC, won DESC LIMIT 30",
            (guild.id, start_ts, end_ts, *WIN_REASONS))
        wealth_rows = await db.fetchall(
            "SELECT user_id, coins + bank AS w FROM members WHERE guild_id=? ORDER BY w DESC LIMIT 40", (guild.id,))
        sections = [
            ("أعلى نقاط خبرة", await self._top(guild, xp_rows, "xp"), lambda v: f"{v:,} XP"),
            ("ملوك الألعاب", await self._top(guild, game_rows, "wins"), lambda v: f"{v:,} فوز"),
            ("أغنى الفراعنة", [t for t in await self._top(guild, wealth_rows, "w") if t[1] > 0], lambda v: f"{v:,} {CURRENCY_NAME}"),
        ]
        panels = []
        for title, tops, fmt in sections:
            entries = []
            for m, v in tops:
                try:
                    data = await m.display_avatar.replace(size=256, format="png").read()
                except discord.HTTPException:
                    data = None
                entries.append({"name": m.display_name, "value": fmt(v), "avatar": data})
            panels.append({"title": title, "entries": entries})
        return panels

    async def render(self, guild: discord.Guild, wk: str, start, end) -> discord.File | None:
        panels = await self.build_panels(guild, wk, int(start.timestamp()), int(end.timestamp()))
        if not any(p["entries"] for p in panels):
            return None
        subtitle = f"من {_ar_date(start)} إلى {_ar_date(end - timedelta(seconds=1))}"
        png = await render_limited(render_weekly_board, "لوحة شرف الأسبوع", subtitle, panels)
        return discord.File(io.BytesIO(png), filename="weekly_honor.png")

    # ───── النشر التلقائي ─────
    @tasks.loop(minutes=10)
    async def check_loop(self) -> None:
        cur = week_start()
        if self.bot.powered is False or discord.utils.utcnow().astimezone(cur.tzinfo) - cur > POST_WINDOW:
            return
        prev = cur - timedelta(days=7)
        wk = "F" + prev.strftime("%Y-%m-%d")
        for guild in list(self.bot.guilds):
            try:
                await self._post(guild, wk, prev, cur)
            except Exception:
                log.exception("Weekly honor board failed for guild %s", guild.id)

    @check_loop.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    async def _post(self, guild: discord.Guild, wk: str, start, end) -> None:
        claimed = await self.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES (?)", (f"honor:{guild.id}:{wk}",))
        if claimed == 0:
            return
        target = announce_channel(guild)
        if target is None or not target.permissions_for(guild.me).send_messages or not target.permissions_for(guild.me).attach_files:
            log.warning("Honor board: no usable channel in guild %s (حدد روم الإعلانات من /setup)", guild.id)
            return
        file = await self.render(guild, wk, start, end)
        if file is None:
            return
        embed = discord.Embed(title="🏛️ لوحة شرف الأسبوع", description="أبطال الأسبوع اللي فات في الفراعنة 👑\nسباق الأسبوع الجديد بدأ، يلا نشوف مين هيتصدر!", color=0xF1C40F)
        embed.set_image(url="attachment://weekly_honor.png")
        await target.send(embed=embed, file=file)
        log.info("Weekly honor board posted in guild %s (%s)", guild.id, wk)

    # ───── معاينة ─────
    @app_commands.command(name="honor", description="معاينة لوحة شرف الأسبوع الحالي لحد دلوقتي")
    @app_commands.guild_only()
    async def honor(self, interaction: discord.Interaction) -> None:
        perms = getattr(interaction.user, "guild_permissions", None)
        if not ((perms and (perms.manage_guild or perms.administrator)) or is_power_admin(interaction.user)):
            return await interaction.response.send_message("الأمر ده لمن معاه صلاحية **Manage Server**.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        assert interaction.guild is not None
        cur = week_start()
        try:
            file = await self.render(interaction.guild, week_key(), cur, discord.utils.utcnow().astimezone(cur.tzinfo))
        except Exception:
            log.exception("honor preview failed")
            return await interaction.followup.send("حصل خطأ وأنا برسم اللوحة.", ephemeral=True)
        if file is None:
            return await interaction.followup.send("لسه مفيش نشاط كفاية الأسبوع ده عشان أعمل لوحة.", ephemeral=True)
        await interaction.followup.send("معاينة الأسبوع الحالي (لوحة الأسبوع بتتنشر لوحدها لما يخلص):", file=file, ephemeral=True)

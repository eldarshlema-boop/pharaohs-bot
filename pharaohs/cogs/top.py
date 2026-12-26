"""لوحات المتصدرين."""
from __future__ import annotations

from typing import TYPE_CHECKING

import io
import time

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cards.base import render_limited
from pharaohs.cards.podium import render_podium_card
from pharaohs.config.core import FOOTER, SHORTCUT_COOLDOWN, THEME
from pharaohs.config.economy import CURRENCY_EMOJI, CURRENCY_NAME
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.utils.embeds import compact_number, format_minutes
from pharaohs.utils.helpers import get_stage, next_week_start, week_key, weekly_level

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ التوب (لوحة الصدارة الايمبد) ═════════════════════════════
TOP_SHORTCUT = "توب"          # بتتكتب في الشات كرسالة عادية (توب أو .توب)


TOP_VIEW_TIMEOUT = 180


TOP_FETCH = 60                 # بنجيب أكتر من اللازم عشان نشيل اللي سابوا السيرفر والبوتات


# key: (الاسم, الإيموجي, العمود في members, الوحدة)
TOP_CATEGORIES: dict[str, tuple[str, str, str, str]] = {
    "overview": ("نظرة عامة", "🏆", "", ""),
    "xp": ("نقاط الخبرة", "⭐", "xp", "XP"),
    "weekly": ("XP الأسبوع ده", "🔥", "", "XP"),
    "messages": ("الرسائل", "💬", "messages", "رسالة"),
    "voice_minutes": ("الفويس", "🎙️", "voice_minutes", ""),
    "coins": ("العملات", CURRENCY_EMOJI, "coins", CURRENCY_NAME),
    "helps": ("المساعدة", "🤝", "helps", "مساعدة"),
    "best_streak": ("أطول Streak", "⚡", "best_streak", "يوم"),
    "invites": ("الدعوات", "📨", "invites", "دعوة"),
}


TOP_RANK_EMOJI = ["🥇", "🥈", "🥉"]


class TopSelect(discord.ui.Select):
    def __init__(self, current: str) -> None:
        super().__init__(
            placeholder="اختار نوع الترتيب 👇",
            options=[
                discord.SelectOption(label=v[0], value=k, emoji=v[1], default=(k == current))
                for k, v in TOP_CATEGORIES.items()
            ],
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        view: TopView = self.view  # type: ignore[assignment]
        view.key = self.values[0]
        await interaction.response.defer()
        view.rebuild()
        embed = await view.cog.build_top_embed(view.guild, view.key, view.viewer)
        file = await view.cog.build_podium_file(view.guild, view.key)
        if file:
            embed.set_image(url="attachment://podium.png")
        await interaction.edit_original_response(embed=embed, view=view, attachments=[file] if file else [])


class TopView(discord.ui.View):
    def __init__(self, cog: "TopCommand", guild: discord.Guild, viewer: discord.Member, key: str = "overview") -> None:
        super().__init__(timeout=TOP_VIEW_TIMEOUT)
        self.cog, self.guild, self.viewer, self.key = cog, guild, viewer, key
        self.message: discord.Message | None = None
        self.rebuild()

    def rebuild(self) -> None:
        self.clear_items()
        self.add_item(TopSelect(self.key))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.viewer.id:
            await interaction.response.send_message(
                "القائمة دي لصاحب الأمر، اكتب `/top` وجرّب بنفسك 🏺", ephemeral=True
            )
            return False
        return True

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True  # type: ignore[union-attr]
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class TopCommand(commands.Cog):
    """/top  أو  .توب  → لوحة صدارة ايمبد مع قائمة اختيار وترتيبك الشخصي."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self._last: dict[int, float] = {}
        self._cur_key = "xp"

    # ───── جلب الداتا ─────
    async def _rows(self, guild: discord.Guild, key: str, limit: int) -> list[dict]:
        if key == "weekly":
            rows = await self.db.fetchall(
                "SELECT w.user_id AS user_id, w.xp AS value, COALESCE(m.xp, 0) AS total_xp, "
                "COALESCE(m.messages, 0) AS messages "
                "FROM weekly_xp w LEFT JOIN members m ON m.guild_id=w.guild_id AND m.user_id=w.user_id "
                "WHERE w.guild_id=? AND w.week_key=? AND w.xp>0 ORDER BY w.xp DESC LIMIT ?",
                (guild.id, week_key(), TOP_FETCH),
            )
        else:
            column = TOP_CATEGORIES[key][2]  # من قاموس ثابت، آمن من SQL injection
            rows = await self.db.fetchall(
                f"SELECT user_id, {column} AS value, xp AS total_xp, messages FROM members "
                f"WHERE guild_id=? AND {column}>0 ORDER BY {column} DESC, xp DESC LIMIT ?",
                (guild.id, TOP_FETCH),
            )
        out: list[dict] = []
        for r in rows:
            member = guild.get_member(r["user_id"])
            if member is None or member.bot:
                continue
            out.append({"member": member, "value": r["value"], "xp": r["total_xp"], "messages": r["messages"]})
            if len(out) >= limit:
                break
        return out

    async def _my_rank(self, guild: discord.Guild, key: str, user_id: int) -> tuple[int, int] | None:
        """(الترتيب، القيمة) للعضو، أو None لو معندوش حاجة."""
        if key == "weekly":
            row = await self.db.fetchone(
                "SELECT xp AS v FROM weekly_xp WHERE guild_id=? AND user_id=? AND week_key=?",
                (guild.id, user_id, week_key()),
            )
            if not row or row["v"] <= 0:
                return None
            r = await self.db.fetchone(
                "SELECT COUNT(*) + 1 AS r FROM weekly_xp WHERE guild_id=? AND week_key=? AND xp>?",
                (guild.id, week_key(), row["v"]),
            )
        else:
            column = TOP_CATEGORIES[key][2]
            row = await self.db.fetchone(
                f"SELECT {column} AS v FROM members WHERE guild_id=? AND user_id=?", (guild.id, user_id)
            )
            if not row or row["v"] <= 0:
                return None
            r = await self.db.fetchone(
                f"SELECT COUNT(*) + 1 AS r FROM members WHERE guild_id=? AND user_id<>? AND {column}>?",
                (guild.id, self.db.treasury_id or 0, row["v"]),
            )
        return (r["r"], row["v"]) if r else None

    # ───── التنسيق ─────
    @staticmethod
    def _fmt_value(key: str, value: int) -> str:
        unit = TOP_CATEGORIES[key][3]
        if key == "voice_minutes":
            return format_minutes(value)
        if key == "coins":
            return f"{compact_number(value)} {unit}".strip()
        return f"{value:,} {unit}".strip()

    def _line(self, i: int, row: dict, key: str, compact: bool = False) -> str:
        medal = TOP_RANK_EMOJI[i] if i < 3 else f"`#{i + 1}`"
        stage = get_stage(row["xp"])
        line = f"{medal} {stage.emoji} {row['member'].mention} — **{self._fmt_value(key, row['value'])}**"
        if key in ("xp", "weekly") and row["messages"]:
            line += f" ┊ 💬 {row['messages']:,}"
        if key == "weekly":
            line += f" ┊ مستوى {weekly_level(row['value'])}"
        return line

    async def build_top_embed(self, guild: discord.Guild, key: str, viewer: discord.Member) -> discord.Embed:
        name, emoji, _, _ = TOP_CATEGORIES[key]
        embed = discord.Embed(color=THEME, timestamp=discord.utils.utcnow())
        embed.set_author(name=f"{guild.name} • لوحة الصدارة", icon_url=guild.icon.url if guild.icon else None)

        if key == "overview":
            xp_rows = await self._rows(guild, "xp", 5)
            voice_rows = await self._rows(guild, "voice_minutes", 5)
            week_rows = await self._rows(guild, "weekly", 5)
            coin_rows = await self._rows(guild, "coins", 3)
            if not (xp_rows or voice_rows or week_rows):
                embed.description = "لسه مفيش حد في اللوحة، كن أول واحد! 🏺"
                embed.set_footer(text=FOOTER)
                return embed
            if xp_rows:
                top = xp_rows[0]["member"]
                embed.description = f"👑 **فرعون السيرفر دلوقتي:** {top.mention}\n{get_stage(xp_rows[0]['xp']).emoji} مرحلة **{get_stage(xp_rows[0]['xp']).name}**"
                embed.set_thumbnail(url=top.display_avatar.url)
            sections = [
                ("⭐ أعلى نقاط خبرة", xp_rows, "xp"),
                ("🔥 أنشط الأسبوع ده", week_rows, "weekly"),
                ("🎙️ ملوك الفويس", voice_rows, "voice_minutes"),
                (f"{CURRENCY_EMOJI} أغنى الفراعنة", coin_rows, "coins"),
            ]
            for title, rows, k in sections:
                if rows:
                    embed.add_field(
                        name=title, value="\n".join(self._line(i, r, k) for i, r in enumerate(rows)), inline=False
                    )
            embed.add_field(
                name="​", value="📂 اختار من القائمة تحت عشان تشوف أي ترتيب بالتفصيل (توب 10)", inline=False
            )
            await self._add_rank_footer(embed, guild, "xp", viewer)
            return embed

        rows = await self._rows(guild, key, 10)
        embed.title = f"{emoji} توب 10 • {name}"
        if not rows:
            embed.description = "لسه مفيش حد في الترتيب ده، كن أول واحد! 🏺"
            embed.set_footer(text=FOOTER)
            return embed
        embed.description = "\n".join(self._line(i, r, key) for i, r in enumerate(rows))
        embed.set_thumbnail(url=rows[0]["member"].display_avatar.url)
        if key == "weekly":
            embed.add_field(name="⏳ بيتصفر بعد", value=f"<t:{int(next_week_start().timestamp())}:R>", inline=False)
        await self._add_rank_footer(embed, guild, key, viewer, shown=[r["member"].id for r in rows])
        return embed

    async def _add_rank_footer(
        self, embed: discord.Embed, guild: discord.Guild, key: str, viewer: discord.Member,
        shown: list[int] | None = None,
    ) -> None:
        mine = await self._my_rank(guild, key, viewer.id)
        label = TOP_CATEGORIES[key][0]
        if mine is None:
            text = f"{FOOTER}  |  لسه معندكش ترتيب في «{label}»"
        else:
            rank, value = mine
            text = f"{FOOTER}  |  ترتيبك في «{label}»: #{rank} • {self._fmt_value(key, value)}"
        embed.set_footer(text=text, icon_url=viewer.display_avatar.url)

    # ───── صورة لوحة الشرف (البوديوم) ─────
    async def _podium_entry(self, row: dict) -> dict:
        try:
            data = await row["member"].display_avatar.replace(size=256, format="png").read()
        except discord.HTTPException:
            data = None
        return {"name": row["member"].display_name, "value": self._fmt_value(self._cur_key, row["value"]), "avatar": data}

    async def build_podium_file(self, guild: discord.Guild, key: str) -> "discord.File | None":
        if not CARD_AVAILABLE:
            return None
        try:
            keys = ["xp", "weekly"] if key == "overview" else [key]
            panels = []
            for k in keys:
                rows = await self._rows(guild, k, 3)
                if not rows:
                    continue
                self._cur_key = k
                entries = [await self._podium_entry(r) for r in rows]
                title = "أعلى نقاط خبرة" if k == "xp" else TOP_CATEGORIES[k][0]
                panels.append({"title": title, "entries": entries})
            if not panels:
                return None
            png = await render_limited(render_podium_card, panels)
            return discord.File(io.BytesIO(png), filename="podium.png")
        except Exception:
            log.exception("Podium render failed")
            return None

    # ───── الأمر والاختصار ─────
    @app_commands.command(name="top", description="لوحة صدارة الفراعنة (XP، فويس، عملات، أسبوعي والمزيد)")
    @app_commands.guild_only()
    @app_commands.describe(category="نوع الترتيب (الافتراضي: نظرة عامة)")
    @app_commands.choices(
        category=[app_commands.Choice(name=v[0], value=k) for k, v in TOP_CATEGORIES.items()]
    )
    async def top(self, interaction: discord.Interaction, category: app_commands.Choice[str] | None = None) -> None:
        assert interaction.guild and isinstance(interaction.user, discord.Member)
        await interaction.response.defer()
        key = category.value if category else "overview"
        view = TopView(self, interaction.guild, interaction.user, key)
        embed = await self.build_top_embed(interaction.guild, key, interaction.user)
        file = await self.build_podium_file(interaction.guild, key)
        if file:
            embed.set_image(url="attachment://podium.png")
            view.message = await interaction.followup.send(embed=embed, view=view, file=file, wait=True)
        else:
            view.message = await interaction.followup.send(embed=embed, view=view, wait=True)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        if message.content.strip() not in (TOP_SHORTCUT, "." + TOP_SHORTCUT):
            return
        t = time.monotonic()
        if t - self._last.get(message.author.id, 0.0) < SHORTCUT_COOLDOWN:
            return
        self._last[message.author.id] = t
        try:
            view = TopView(self, message.guild, message.author)
            embed = await self.build_top_embed(message.guild, "overview", message.author)
            file = await self.build_podium_file(message.guild, "overview")
            if file:
                embed.set_image(url="attachment://podium.png")
                view.message = await message.reply(embed=embed, view=view, file=file, mention_author=False)
            else:
                view.message = await message.reply(embed=embed, view=view, mention_author=False)
        except discord.HTTPException:
            log.warning("Failed to send top shortcut reply")
        except Exception:
            log.exception("Top shortcut failed")

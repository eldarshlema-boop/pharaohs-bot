"""أوامر العضو (بروفايل، مستوى، مهام، سيرفر...)."""
from __future__ import annotations

import io
import re
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cards.base import clean_name, get_active_title, render_limited
from pharaohs.cards.daily_level import render_level_card
from pharaohs.cards.missions import render_missions_card
from pharaohs.cards.profile import render_profile_card
from pharaohs.cards.streak import render_streak_card
from pharaohs.cards.server import render_server_card
from pharaohs.cogs.invites import INVITE_XP
from pharaohs.cogs.journey import SkipTasksView
from pharaohs.config.core import (
    BOT_BIO_INVITE,
    SERVER_OWNER_IDS,
    SERVER_OWNER_ROLE_ID,
    SERVER_OWNER_ROLE_WORDS,
)
from pharaohs.config.economy import CURRENCY_EMOJI, CURRENCY_NAME, DAILY_STREAK_BONUS
from pharaohs.config.progression import (
    CAREER_DAILY_POINTS,
    CAREER_NEGLECT_DAYS,
    CAREER_PROMO_TASKS,
    CAREER_SKIP_PRICE,
    CAREER_WEEKLY_POINTS,
    MAX_STREAK_BONUS_DAYS,
    MAX_WEEKLY_LEVEL,
)
from pharaohs.data.journey import BADGES, BOT_STAGE, LEADERBOARDS, MEDALS, STAGES, career_skip_price
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.shop.config import FREEZE_MAX, FREEZE_PRICE
from pharaohs.shop.helpers import get_active_shield, get_card_image, get_perk, set_perk
from pharaohs.utils import guild_settings as gs
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import compact_number, format_minutes, make_embed
from pharaohs.utils.helpers import (
    day_key,
    get_next_stage,
    get_stage,
    next_week_start,
    now,
    prev_week_key,
    progress_bar,
    stage_index,
    week_key,
    weekly_level,
    weekly_level_xp,
)

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.cogs.journey import Journey


# ═════════════════════════════ 🔥 كارت الستريك ═════════════════════════════
# أهداف السلسلة: الأولين ليهم شارات فعلية (BADGES streak_7 / streak_30)، والباقي أهداف رقم قياسي بس
STREAK_GOALS: list[tuple[int, str]] = [
    (3, "هدف 3 أيام"), (7, "شارة أسبوع من الولاء"), (14, "هدف أسبوعين"), (30, "شارة شعلة رع"),
    (60, "هدف 60 يوم"), (100, "هدف 100 يوم"), (365, "هدف سنة كاملة"),
]


class StreakView(discord.ui.View):
    """أزرار كارت الستريك: شراء جليد + شرح بسيط. لصاحب الرسالة بس."""

    def __init__(self, cog: "MemberCommands", owner_id: int) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.owner_id = owner_id
        self.buy.label = f"شراء جليد ({FREEZE_PRICE:,})"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("دي سلسلة حد تاني، اكتب `ستريك` تشوف سلسلتك 🔥", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="شراء جليد", emoji="🧊", style=discord.ButtonStyle.success)
    async def buy(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        gid, uid = interaction.guild_id, interaction.user.id
        assert gid
        db = self.cog.db
        fz = await get_perk(db, gid, uid, "freeze")
        have = fz[1] if fz else 0
        if have >= FREEZE_MAX:
            await interaction.response.send_message(f"🧊 معاك الحد الأقصى من الجليد ({have}/{FREEZE_MAX}).", ephemeral=True)
            return
        paid = await db.execute(
            "UPDATE members SET coins = coins - ? WHERE guild_id=? AND user_id=? AND coins >= ?", (FREEZE_PRICE, gid, uid, FREEZE_PRICE)
        )
        if not paid:
            row = await db.get_member(gid, uid)
            await interaction.response.send_message(
                f"❌ محتاج **{money(FREEZE_PRICE)}** وفي محفظتك **{money(row['coins'])}** بس.", ephemeral=True
            )
            return
        await set_perk(db, gid, uid, "freeze", 0, have + 1)
        await interaction.response.send_message(
            f"🧊 اشتريت جليد الاستمرارية بـ **{money(FREEZE_PRICE)}**. معاك دلوقتي **{have + 1}/{FREEZE_MAX}**، "
            "وهينقذ سلسلتك تلقائي لو فوّتّ يوم.", ephemeral=True,
        )

    @discord.ui.button(label="كيف يعمل؟", emoji="📖", style=discord.ButtonStyle.secondary)
    async def how(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        room = gs.channel(interaction.guild, "streak") if interaction.guild else None
        rule = f"ابعت صورة أو ستيكر في {room.mention} كل يوم عشان سلسلتك تزيد." if room else "أي نشاط في اليوم بيزوّد سلسلتك يوم."
        await interaction.response.send_message(
            f"🔥 **الستريك** = أيام ورا بعض. {rule}\n"
            f"• كل يوم متتالي بيزوّد بونص الهدية اليومية (+{DAILY_STREAK_BONUS} لكل يوم) ومكافأة XP، لحد **{MAX_STREAK_BONUS_DAYS}** يوم.\n"
            "• لو فوّتّ يوم واحد ومعاك 🧊 **جليد**، بيتصرف جليد واحد وسلسلتك مبتتكسرش.\n"
            "• لو فوّتّ أكتر من كده وملقاش جليد، السلسلة بترجع من 1.\n"
            "• شارة **أسبوع من الولاء** على 7 أيام، وشارة **شعلة رع** على 30 يوم.",
            ephemeral=True,
        )



class MemberCommands(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db

    @property
    def journey(self) -> Journey:
        return self.bot.get_cog("Journey")  # type: ignore[return-value]

    @app_commands.command(name="profile", description="شوف كارت بروفايلك أو بروفايل عضو في رحلة الفراعنة")
    @app_commands.guild_only()
    @app_commands.describe(member="العضو (اختياري)")
    async def profile(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        member = member or interaction.user  # type: ignore[assignment]
        assert member and interaction.guild
        await interaction.response.defer()
        await interaction.followup.send(**await self.build_profile(interaction.guild, member))

    async def build_profile(self, guild: discord.Guild, member: discord.Member) -> dict:
        """بتجهّز كارت البروفايل (صورة أو Embed) وترجع kwargs جاهزة لـ send()."""
        row = await self.db.get_member(guild.id, member.id)
        xp = row["xp"]
        stage, nxt = get_stage(xp), get_next_stage(xp)
        is_bot = bool(self.db.treasury_id) and member.id == self.db.treasury_id
        rank_row = await self.db.fetchone(
            "SELECT COUNT(*) + 1 AS r FROM members WHERE guild_id=? AND xp>? AND user_id!=?",
            (guild.id, xp, self.db.treasury_id or 0),
        )
        rank = rank_row["r"]  # type: ignore[index]
        if is_bot:   # البوت له مرحلته الخاصة وبره الترتيب
            stage, nxt, rank = BOT_STAGE, None, "—"
        badge_rows = await self.db.fetchall(
            "SELECT badge_key FROM badges WHERE guild_id=? AND user_id=?",
            (guild.id, member.id),
        )
        owned = {b["badge_key"] for b in badge_rows}
        wk = await self.db.fetchone(
            "SELECT place FROM weekly_winners WHERE guild_id=? AND user_id=? AND week_key=?",
            (guild.id, member.id, prev_week_key()),
        )
        weekly_place = wk["place"] if wk else None
        theme_key = row["active_theme"] or "default"
        frame_key = row["active_frame"]
        title_text = await get_active_title(self.db, guild.id, member.id)
        wrow = await self.db.fetchone(
            "SELECT xp FROM weekly_xp WHERE guild_id=? AND user_id=? AND week_key=?",
            (guild.id, member.id, week_key()),
        )
        w_xp = wrow["xp"] if wrow else 0
        w_lvl = weekly_level(w_xp)
        w_next = weekly_level_xp(w_lvl + 1) if w_lvl < MAX_WEEKLY_LEVEL else None

        # ───── الكارت (صورة) ─────
        if CARD_AVAILABLE:
            try:
                try:
                    avatar_bytes = await member.display_avatar.replace(size=256, format="png").read()
                except discord.HTTPException:
                    avatar_bytes = None
                bg_image, bg_opacity = await get_card_image(self.db, guild.id, member.id)
                data = {
                    "bg_image": bg_image,
                    "bg_opacity": bg_opacity,
                    "name": member.display_name,
                    "username": member.name,
                    "is_bot": is_bot,
                    "stage_name": stage.name,
                    "stage_color": stage.color,
                    "stage_min": stage.min_xp,
                    "next_name": nxt.name if nxt else None,
                    "next_xp": nxt.min_xp if nxt else 0,
                    "xp": xp,
                    "rank": rank,
                    "streak": row["streak"],
                    "missions": row["missions_completed"],
                    "messages": row["messages"],
                    "voice": row["voice_minutes"],
                    "helps": row["helps"],
                    "welcomes": row["welcomes"],
                    "coins": row["coins"],
                    "rep": row["rep"],
                    "badge_flags": [b.key in owned for b in BADGES],
                    "theme": theme_key,
                    "frame": frame_key,
                    "title": title_text,
                    "weekly_place": weekly_place,
                    "weekly_level": w_lvl,
                    "weekly_xp": w_xp,
                    "weekly_next_xp": w_next,
                }
                card_bytes, ext = await render_limited(render_profile_card, data, avatar_bytes)
                return {"file": discord.File(io.BytesIO(card_bytes), filename=f"profile.{ext}")}
            except Exception:
                log.exception("Profile card rendering failed, falling back to embed")

        # ───── البديل: Embed عادي ─────
        badge_line = " ".join(b.emoji for b in BADGES if b.key in owned) or "لسه مفيش شارات"
        embed = make_embed(
            f"{stage.emoji} {member.display_name}",
            f"**المرحلة:** {stage.name}" + (f"\n**اللقب:** {title_text}" if title_text else ""),
            stage.color,
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        if is_bot:
            embed.add_field(name="🏦 الخزنة", value="ضرايب كل السيرفر بتروح لحسابي، ومنها بدفع جوايز الفعاليات 🎉", inline=False)
        elif nxt:
            span = nxt.min_xp - stage.min_xp
            embed.add_field(
                name="التقدم للمرحلة الجاية",
                value=f"{progress_bar(xp - stage.min_xp, span)}\n`{xp:,} / {nxt.min_xp:,} XP` → {nxt.emoji} {nxt.name}",
                inline=False,
            )
        else:
            embed.add_field(name="التقدم", value="☀️ وصلت لأعلى مرحلة، أنت سلطان الشمس!", inline=False)
        if w_next:
            w_span = w_next - weekly_level_xp(w_lvl)
            embed.add_field(
                name=f"⚡ مستوى الأسبوع: {w_lvl}",
                value=f"{progress_bar(w_xp - weekly_level_xp(w_lvl), w_span)}\n`{w_xp:,} / {w_next:,} XP` (بيتصفّر <t:{int(next_week_start().timestamp())}:R>)",
                inline=False,
            )
        else:
            embed.add_field(name=f"⚡ مستوى الأسبوع: {w_lvl}", value="👑 أعلى مستوى أسبوعي!", inline=False)
        embed.add_field(name="🏆 الترتيب", value=f"#{rank}", inline=True)
        embed.add_field(name="🔥 Streak", value=f"{row['streak']} يوم (أفضل: {row['best_streak']})", inline=True)
        embed.add_field(name="💬 الرسائل", value=f"{row['messages']:,}", inline=True)
        embed.add_field(name="🎙️ الفويس", value=format_minutes(row["voice_minutes"]), inline=True)
        embed.add_field(name="🤝 مساعدات", value=str(row["helps"]), inline=True)
        embed.add_field(name="🏺 سفير", value=str(row["welcomes"]), inline=True)
        embed.add_field(name="📜 مهام مكتملة", value=str(row["missions_completed"]), inline=True)
        embed.add_field(name=f"{CURRENCY_EMOJI} {CURRENCY_NAME}", value=compact_number(row["coins"]), inline=True)
        embed.add_field(name="⭐ السمعة", value=f"+{row['rep']}", inline=True)
        embed.add_field(name="🎖️ الشارات", value=badge_line, inline=False)
        if weekly_place:
            embed.add_field(name="🏅 متصدر الأسبوع", value=f"{MEDALS[weekly_place - 1]} المركز {weekly_place} الأسبوع اللي فات", inline=False)
        return {"embed": embed}

    @app_commands.command(name="level", description="مستواك الأسبوعي (بيتصفّر كل جمعة)")
    @app_commands.guild_only()
    @app_commands.describe(member="العضو (اختياري)")
    async def level(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        member = member or interaction.user  # type: ignore[assignment]
        assert member and interaction.guild
        await interaction.response.defer()
        await interaction.followup.send(**await self.build_level(interaction.guild, member))

    async def build_level(self, guild: discord.Guild, member: discord.Member) -> dict:
        """كارت المستوى الأسبوعي (صورة بثيم السيرفر)، ولو الرسم فشل بيرجع Embed. kwargs جاهزة لـ send()."""
        row = await self.db.get_member(guild.id, member.id)
        wrow = await self.db.fetchone(
            "SELECT xp FROM weekly_xp WHERE guild_id=? AND user_id=? AND week_key=?",
            (guild.id, member.id, week_key()),
        )
        w_xp = wrow["xp"] if wrow else 0
        lvl = weekly_level(w_xp)
        rank_row = await self.db.fetchone(
            "SELECT COUNT(*) + 1 AS r FROM weekly_xp WHERE guild_id=? AND week_key=? AND xp>?",
            (guild.id, week_key(), w_xp),
        )
        total_row = await self.db.fetchone(
            "SELECT COUNT(*) AS c FROM weekly_xp WHERE guild_id=? AND week_key=? AND xp>0",
            (guild.id, week_key()),
        )
        rank = rank_row["r"] if (rank_row and w_xp > 0) else None
        total = max(total_row["c"] if total_row else 0, rank or 0)
        w_next = weekly_level_xp(lvl + 1) if lvl < MAX_WEEKLY_LEVEL else None

        if CARD_AVAILABLE:
            try:
                try:
                    avatar_bytes = await member.display_avatar.replace(size=256, format="png").read()
                except discord.HTTPException:
                    avatar_bytes = None
                bg_image, bg_opacity = await get_card_image(self.db, guild.id, member.id)
                secs = max(int((next_week_start() - now()).total_seconds()), 0)
                days, rem = divmod(secs, 86400)
                hrs, rem = divmod(rem, 3600)
                reset_text = f"{days} يوم {hrs} س" if days else f"{hrs} س {rem // 60} د"
                data = {
                    "bg_image": bg_image,
                    "bg_opacity": bg_opacity,
                    "name": member.display_name,
                    "theme": row["active_theme"] or "default",
                    "frame": row["active_frame"],
                    "stage_name": get_stage(row["xp"]).name,
                    "level": lvl,
                    "xp_week": w_xp,
                    "next_xp": w_next,
                    "rank": rank,
                    "total": total,
                    "streak": row["streak"],
                    "xp_total": row["xp"],
                    "coins": row["coins"],
                    "reset_text": reset_text,
                }
                png = await render_limited(render_level_card, data, avatar_bytes)
                return {"file": discord.File(io.BytesIO(png), filename="level.png")}
            except Exception:
                log.exception("Level card rendering failed, falling back to embed")

        reset_ts = int(next_week_start().timestamp())
        embed = make_embed(f"⚡ المستوى الأسبوعي • {member.display_name}", f"## المستوى {lvl}")
        embed.set_thumbnail(url=member.display_avatar.url)
        if w_next:
            base = weekly_level_xp(lvl)
            embed.add_field(
                name="التقدم للمستوى الجاي",
                value=f"{progress_bar(w_xp - base, w_next - base)}\n`{w_xp:,} / {w_next:,} XP` (باقي {w_next - w_xp:,})",
                inline=False,
            )
        else:
            embed.add_field(name="التقدم", value="👑 وصلت لأعلى مستوى أسبوعي!", inline=False)
        embed.add_field(name="🏅 ترتيبك الأسبوع ده", value=f"#{rank}" if rank else "—", inline=True)
        embed.add_field(name="🔄 التصفير", value=f"<t:{reset_ts}:R>", inline=True)
        embed.set_footer(text="المستوى بيتصفّر كل جمعة بعد توزيع الجوايز والشارة • الفلوس والمرحلة مبيتصفّروش")
        return {"embed": embed}

    @app_commands.command(name="server", description="بطاقة السيرفر: أهم المعلومات في صورة")
    @app_commands.guild_only()
    async def server(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        await interaction.response.defer()
        await interaction.followup.send(**await self.build_server_card(interaction.guild))

    @staticmethod
    def _owner_roles(guild: discord.Guild) -> list[discord.Role]:
        """رتب الأونر: بالايدي لو متحدد، وإلا أي رتبة اسمها فيه «اونر» أو «owner» (بيتجاهل الزخرفة والهمزات)."""
        if SERVER_OWNER_ROLE_ID:
            r = guild.get_role(SERVER_OWNER_ROLE_ID)
            return [r] if r else []
        found = []
        for r in sorted(guild.roles, key=lambda r: -r.position):
            if r.is_default():
                continue
            n = re.sub("[\u064B-\u065F\u0670\u0640]", "", clean_name(r.name)).lower()   # من غير تشكيل ولا مدّة
            n = n.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
            if any(w in n for w in SERVER_OWNER_ROLE_WORDS):
                found.append(r)
        return found

    async def _server_owners(self, guild: discord.Guild) -> list[discord.Member]:
        """الأونرز اللي في بطاقة السيرفر (لحد 2): أعضاء رتبة الأونر، وصاحب السيرفر الفعلي الأول. لو مفيش رتبة بيرجع لصاحب السيرفر + SERVER_OWNER_IDS."""
        async def get(uid: int | None) -> discord.Member | None:
            if not uid:
                return None
            m = guild.get_member(uid)
            if m is None:
                try:
                    m = await guild.fetch_member(uid)
                except discord.HTTPException:
                    m = None
            return m

        role_members: list[discord.Member] = []
        for r in self._owner_roles(guild):
            for m in r.members:
                if m not in role_members and not m.bot:
                    role_members.append(m)
        out: list[discord.Member] = []
        if role_members:
            priority = [guild.owner_id, *SERVER_OWNER_IDS]
            role_members.sort(key=lambda m: priority.index(m.id) if m.id in priority else len(priority))
            out = role_members
        else:
            for uid in [guild.owner_id, *SERVER_OWNER_IDS]:
                m = await get(uid)
                if m is not None and m not in out:
                    out.append(m)
        if not out and guild.owner is not None:
            out.append(guild.owner)
        out = out[:2]
        # اللي اسمه عربي يبقى على اليمين (أول واحد في البطاقة)، والباقي بترتيبه
        out.sort(key=lambda m: 0 if re.search("[\u0600-\u06FF]", clean_name(m.display_name)) else 1)
        return out

    async def build_server_card(self, guild: discord.Guild) -> dict:
        """بطاقة السيرفر (صورة)، ولو الرسم فشل بيرجع Embed. kwargs جاهزة لـ send()."""
        channels = len([c for c in guild.channels if not isinstance(c, discord.CategoryChannel)])
        owner_members = await self._server_owners(guild)
        info = {
            "name": clean_name(guild.name) or guild.name,
            "id": guild.id,
            "owners": [{"name": clean_name(m.display_name) or m.name, "avatar": None} for m in owner_members[:2]],
            "members": guild.member_count or len(guild.members),
            "channels": channels,
            "roles": max(len(guild.roles) - 1, 0),
            "boosts": guild.premium_subscription_count or 0,
            "tier": guild.premium_tier,
            "emojis": len(guild.emojis),
            "created": guild.created_at.strftime("%Y/%m/%d"),
            "invite": BOT_BIO_INVITE.strip(),
        }
        if CARD_AVAILABLE:
            try:
                for o, m in zip(info["owners"], owner_members):
                    try:
                        o["avatar"] = await m.display_avatar.replace(size=128, format="png").read()
                    except discord.HTTPException:
                        o["avatar"] = None
                icon = await guild.icon.replace(size=256, format="png").read() if guild.icon else None
                png = await render_limited(render_server_card, info, icon)
                return {"file": discord.File(io.BytesIO(png), filename="server.png")}
            except Exception:
                log.exception("Server card rendering failed, falling back to embed")
        owners_txt = "، ".join(m.mention for m in owner_members[:2]) or "—"
        embed = make_embed(f"🏛️ {guild.name}", f"**المالك:** {owners_txt}\n**الآيدي:** `{guild.id}`")
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.add_field(name="👥 الأعضاء", value=f"{info['members']:,}", inline=True)
        embed.add_field(name="💬 القنوات", value=str(channels), inline=True)
        embed.add_field(name="🎖️ الرتب", value=str(info["roles"]), inline=True)
        embed.add_field(name="😀 الإيموجي", value=str(info["emojis"]), inline=True)
        embed.add_field(name="🚀 البوست", value=f"مستوى {info['tier']} · {info['boosts']}", inline=True)
        embed.add_field(name="📅 الإنشاء", value=info["created"], inline=True)
        return {"embed": embed}

    def _skip_view(self, row: Any) -> discord.ui.View | None:
        """زرار تخطّي المهام: بيظهر بس لو لسه مهام الترقية مخلصتش ولسه فيه مرحلة جاية."""
        idx = stage_index(row["xp"])
        if idx >= len(STAGES) - 1 or row["career_points"] >= CAREER_PROMO_TASKS[idx]:
            return None
        return SkipTasksView(self.journey, career_skip_price(idx, row["career_points"]))

    async def _missions_embed(self, guild: discord.Guild, user_id: int) -> tuple[discord.Embed, discord.ui.View | None]:
        """بديل الكارت: إيمبد المهام (لو الرسم مش متاح أو فشل) + زرار التخطّي لو متاح."""
        await self.journey.ensure_missions(guild.id, user_id)
        mrow = await self.db.get_member(guild.id, user_id)
        mstage = get_stage(mrow["xp"])
        embed = make_embed(
            "📜 مهامك في الرحلة",
            f"مهنتك: **{mstage.emoji} {mstage.name}**\nكل مهمة بتخلصها بتقرّبك من الترقية (يومية = {CAREER_DAILY_POINTS} نقطة، أسبوعية = {CAREER_WEEKLY_POINTS}) • اكتب `/career` تشوف تقدّمك",
            mstage.color,
        )
        for period, pkey, title in (
            ("daily", day_key(), "☀️ المهام اليومية (بتتجدد كل يوم)"),
            ("weekly", week_key(), "🌙 المهام الأسبوعية"),
        ):
            rows = await self.db.fetchall(
                "SELECT * FROM missions WHERE guild_id=? AND user_id=? AND period=? AND period_key=?",
                (guild.id, user_id, period, pkey),
            )
            if not rows:
                value = "مفيش مهام متاحة دلوقتي. اطلب من الإدارة تظبط قنوات المساعدة والإبداع."
            else:
                value = "\n\n".join(
                    f"{'✅' if r['done'] else '🔸'} **{r['text']}**\n"
                    f"{progress_bar(r['progress'], r['target'])} `{r['progress']}/{r['target']}` • +{r['reward']} XP"
                    for r in rows
                )
            embed.add_field(name=title, value=value, inline=False)
        embed.add_field(
            name="📨 XP زيادة",
            value=f"ادعو أصحابك للسيرفر وخد **+{INVITE_XP} XP** عن كل واحد! اكتب `/invite` تاخد لينكك الخاص.",
            inline=False,
        )
        skip_view = self._skip_view(mrow)
        if skip_view:
            embed.add_field(
                name="⏩ مش فاضي للمهام؟",
                value=f"اتخطّى باقي مهام الترقية بـ **{money(career_skip_price(stage_index(mrow['xp']), mrow['career_points']))}** (بيقل كل ما تخلّص مهام أكتر) من الزرار تحت. التخطّي للمهام بس، والـ XP لسه مطلوب ⭐",
                inline=False,
            )
        return embed, skip_view


    @staticmethod
    def _left_text(secs: int) -> str:
        secs = max(secs, 0)
        days, rem = divmod(secs, 86400)
        hrs, rem = divmod(rem, 3600)
        return f"{days} يوم {hrs} س" if days else f"{hrs} س {rem // 60} د"

    async def build_missions(self, guild: discord.Guild, member: discord.Member) -> tuple[dict, discord.ui.View | None]:
        """رسالة المهام (كارت صورة بثيم العضو + زرار التخطّي لو متاح) — مشتركة بين /missions واختصار «مهمات».
        بترجع (kwargs لـ send، view). لو الرسم فشل بتتبعت إيمبد عادي."""
        embed, skip_view = await self._missions_embed(guild, member.id)
        if CARD_AVAILABLE:
            try:
                row = await self.db.get_member(guild.id, member.id)
                rows = {}
                for period, pkey in (("daily", day_key()), ("weekly", week_key())):
                    rows[period] = [
                        {"text": r["text"], "progress": r["progress"], "target": r["target"], "reward": r["reward"], "done": bool(r["done"])}
                        for r in await self.db.fetchall(
                            "SELECT * FROM missions WHERE guild_id=? AND user_id=? AND period=? AND period_key=? ORDER BY id",
                            (guild.id, member.id, period, pkey),
                        )
                    ]
                try:
                    avatar_bytes = await member.display_avatar.replace(size=256, format="png").read()
                except discord.HTTPException:
                    avatar_bytes = None
                bg_image, bg_opacity = await get_card_image(self.db, guild.id, member.id)
                t = now()
                midnight = (t + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                data = {
                    "bg_image": bg_image, "bg_opacity": bg_opacity,
                    "name": member.display_name,
                    "theme": row["active_theme"] or "default",
                    "frame": row["active_frame"],
                    "stage_name": get_stage(row["xp"]).name,
                    "daily": rows["daily"], "weekly": rows["weekly"],
                    "daily_reset": self._left_text(int((midnight - t).total_seconds())),
                    "weekly_reset": self._left_text(int((next_week_start() - t).total_seconds())),
                    "daily_pts": CAREER_DAILY_POINTS, "weekly_pts": CAREER_WEEKLY_POINTS,
                }
                png = await render_limited(render_missions_card, data, avatar_bytes)
                return {"file": discord.File(io.BytesIO(png), filename="missions.png")}, skip_view
            except Exception:
                log.exception("Missions card rendering failed, falling back to embed")
        return {"embed": embed}, skip_view

    @app_commands.command(name="streak", description="سلسلة أيام نشاطك المتتالية (الستريك) 🔥")
    @app_commands.guild_only()
    @app_commands.describe(member="العضو (اختياري)")
    async def streak(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        member = member or interaction.user  # type: ignore[assignment]
        assert member and interaction.guild
        await interaction.response.defer()
        await interaction.followup.send(**await self.build_streak(interaction.guild, member, interaction.user.id))

    async def build_streak(self, guild: discord.Guild, member: discord.Member, viewer_id: int | None = None) -> dict:
        """كارت الستريك (صورة) + أزرار لصاحبه، ولو الرسم فشل بيرجع Embed. kwargs جاهزة لـ send()."""
        row = await self.db.get_member(guild.id, member.id)
        today, yday, d2 = day_key(), day_key(1), day_key(2)
        la, raw = row["streak_day"], row["streak"]
        fz = await get_perk(self.db, guild.id, member.id, "freeze")
        freeze = fz[1] if fz else 0
        if la == today:
            state, alive, start = "active", raw, 0
        elif la == yday:
            state, alive, start = "at_risk", raw, 1
        elif la == d2 and raw >= 2 and freeze > 0:
            state, alive, start = "frozen", raw, 2
        elif la:
            state, alive, start = "broken", 0, 0
        else:
            state, alive, start = "none", 0, 0
        week = [(start <= (6 - i) < start + alive) or (state == "frozen" and (6 - i) == 1) for i in range(7)]   # الأقدم → النهارده
        eff = min(alive, MAX_STREAK_BONUS_DAYS)
        nxt = next(((n, lab) for n, lab in STREAK_GOALS if n > alive), None)
        prev = max([n for n, _ in STREAK_GOALS if n <= alive], default=0)
        ratio = ((alive - prev) / (nxt[0] - prev)) if nxt else 1.0
        best = max(row["best_streak"], alive)

        if CARD_AVAILABLE:
            try:
                try:
                    avatar_bytes = await member.display_avatar.replace(size=256, format="png").read()
                except discord.HTTPException:
                    avatar_bytes = None
                bg_image, bg_opacity = await get_card_image(self.db, guild.id, member.id)
                data = {
                    "bg_image": bg_image, "bg_opacity": bg_opacity, "name": member.display_name,
                    "theme": row["active_theme"] or "default", "frame": row["active_frame"],
                    "streak": alive, "best": best, "state": state, "week": week,
                    "has_room": gs.channel(guild, "streak") is not None,
                    "freeze": freeze, "freeze_max": FREEZE_MAX,
                    "bonus_coins": eff * DAILY_STREAK_BONUS, "bonus_xp": eff * 10,
                    "next_label": nxt[1] if nxt else None, "next_remaining": (nxt[0] - alive) if nxt else 0, "next_ratio": ratio,
                    "currency": CURRENCY_NAME,
                }
                png = await render_limited(render_streak_card, data, avatar_bytes)
                out: dict = {"file": discord.File(io.BytesIO(png), filename="streak.png")}
                if viewer_id == member.id:
                    out["view"] = StreakView(self, member.id)
                return out
            except Exception:
                log.exception("Streak card rendering failed, falling back to embed")

        embed = make_embed(f"🔥 ستريك {member.display_name}", f"## {alive} يوم متتالي")
        embed.set_thumbnail(url=member.display_avatar.url)
        embed.add_field(name="🏆 أطول سلسلة", value=f"{best} يوم")
        embed.add_field(name="🧊 جليد", value=f"{freeze}/{FREEZE_MAX}")
        if nxt:
            embed.add_field(name="🎯 الهدف الجاي", value=f"{nxt[1]} • باقي {nxt[0] - alive} يوم", inline=False)
        return {"embed": embed}

    @app_commands.command(name="missions", description="مهامك اليومية والأسبوعية")
    @app_commands.guild_only()
    async def missions(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        await interaction.response.defer(ephemeral=True)   # الرسم بياخد ثواني
        payload, view = await self.build_missions(interaction.guild, interaction.user)  # type: ignore[arg-type]
        if view:
            payload["view"] = view
        await interaction.followup.send(ephemeral=True, **payload)

    @app_commands.command(name="career", description="مهنتك الحالية وشروط الترقية ليها")
    @app_commands.guild_only()
    async def career(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        row = await self.db.get_member(interaction.guild.id, interaction.user.id)
        xp = row["xp"]
        idx = stage_index(xp)
        stage = STAGES[idx]
        embed = make_embed(f"{stage.emoji} مهنتك: {stage.name}", "", stage.color)
        if idx + 1 < len(STAGES):
            nxt = STAGES[idx + 1]
            need = CAREER_PROMO_TASKS[idx]
            pts = min(row["career_points"], need)
            xp_have = xp + row["xp_bank"]
            embed.add_field(
                name=f"🎯 الترقية لـ {nxt.emoji} {nxt.name}",
                value=(
                    f"📜 مهام المهنة: {progress_bar(pts, need)} `{pts}/{need}`\n"
                    f"⭐ الخبرة: {progress_bar(xp_have - stage.min_xp, nxt.min_xp - stage.min_xp)} `{min(xp_have, nxt.min_xp):,}/{nxt.min_xp:,}`"
                    + (f"\n🏦 XP محجوز لحد ما تخلّص المهام: **{row['xp_bank']:,}**" if row["xp_bank"] else "")
                ),
                inline=False,
            )
            if pts >= need and xp_have >= nxt.min_xp:
                embed.add_field(name="✅ جاهز", value="هتترقى مع أول نشاط ليك!", inline=False)
            elif pts >= need:
                embed.add_field(name="✅ المهام خلصت", value="فاضلك XP بس عشان تترقى.", inline=False)
        else:
            embed.add_field(name="👑 القمة", value="وصلت أعلى مهنة! حافظ عليها بإنك تكمّل مهامك.", inline=False)
        # التحذير من النزول (أو حالة الدرع)
        last = row["last_career_done"]
        shield_ts = await get_active_shield(self.db, interaction.guild.id, interaction.user.id)
        if idx >= 1 and shield_ts:
            embed.add_field(
                name="🛡️ درع التقصير شغّال",
                value=f"مهنتك محمية من النزول بسبب التقصير لحد <t:{shield_ts}:f> (<t:{shield_ts}:R>).",
                inline=False,
            )
        elif idx >= 1 and last:
            try:
                idle = (now().date() - date.fromisoformat(last)).days
            except ValueError:
                idle = 0
            left = CAREER_NEGLECT_DAYS - idle
            if left <= 0:
                embed.add_field(name="🚨 بتنزل مرتبة!", value="قصّرت في مهام مهنتك أيام كتير. خلّص مهمة دلوقتي توقّف النزول.", inline=False)
            elif left <= 2:
                embed.add_field(name="⚠️ تحذير", value=f"لو مخلّصتش مهمة خلال **{left}** يوم هتبدأ تنزل مرتبة.", inline=False)
        embed.set_footer(text="اكتب /missions تشوف مهام مهنتك دلوقتي • الفلوس والشارات عمرها ما بتقل")
        skip_view = self._skip_view(row)
        kwargs: dict[str, Any] = {"view": skip_view} if skip_view else {}
        if skip_view:
            embed.add_field(
                name="⏩ تخطّي المهام",
                value=f"مش فاضي للمهام؟ ادفع **{money(career_skip_price(idx, row['career_points']))}** واتخطّى الباقي (بيقل كل ما تخلّص مهام أكتر، وأقصاه {money(CAREER_SKIP_PRICE)}). التخطّي للمهام بس، والـ XP لسه مطلوب ⭐\n"
                      f"رصيدك: **{money(row['coins'])}**",
                inline=False,
            )
        await interaction.response.send_message(embed=embed, ephemeral=True, **kwargs)

    @app_commands.command(name="badges", description="كل الشارات وإنت وصلت لأنهي واحدة")
    @app_commands.guild_only()
    async def badges(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        rows = await self.db.fetchall(
            "SELECT badge_key FROM badges WHERE guild_id=? AND user_id=?",
            (interaction.guild.id, interaction.user.id),
        )
        owned = {r["badge_key"] for r in rows}
        lines = [
            f"{b.emoji} **{b.name}** — {b.description}" if b.key in owned else f"🔒 ~~{b.name}~~ — {b.description}"
            for b in BADGES
        ]
        embed = make_embed(f"🎖️ الشارات ({len(owned)}/{len(BADGES)})", "\n".join(lines))
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="leaderboard", description="لوحة صدارة الفراعنة")
    @app_commands.guild_only()
    @app_commands.describe(category="نوع الترتيب")
    @app_commands.choices(
        category=[app_commands.Choice(name=v[0], value=k) for k, v in LEADERBOARDS.items()]
        + [app_commands.Choice(name="XP الأسبوع ده 🏅", value="weekly")]
    )
    async def leaderboard(
        self, interaction: discord.Interaction, category: app_commands.Choice[str] | None = None
    ) -> None:
        assert interaction.guild
        key = category.value if category else "xp"
        if key == "weekly":
            title, unit = "XP الأسبوع ده", "XP"
            rows = await self.db.fetchall(
                "SELECT user_id, xp AS value FROM weekly_xp WHERE guild_id=? AND week_key=? AND xp>0 "
                "ORDER BY xp DESC LIMIT 10",
                (interaction.guild.id, week_key()),
            )
        else:
            title, column, unit = LEADERBOARDS[key]  # column من قاموس ثابت، آمن من SQL injection
            rows = await self.db.fetchall(
                f"SELECT user_id, {column} AS value FROM members WHERE guild_id=? AND user_id<>? AND {column}>0 "
                f"ORDER BY {column} DESC LIMIT 10",
                (interaction.guild.id, self.db.treasury_id or 0),
            )
        if not rows:
            await interaction.response.send_message("لسه مفيش حد في اللوحة، كن أول واحد! 🏺", ephemeral=True)
            return
        lines = []
        for i, r in enumerate(rows):
            medal = MEDALS[i] if i < 3 else f"`{i + 1}.`"
            value = format_minutes(r["value"]) if key == "voice_minutes" else f"{r['value']:,} {unit}".strip()
            if key == "weekly":
                value += f" • مستوى {weekly_level(r['value'])}"
            lines.append(f"{medal} <@{r['user_id']}> — **{value}**")
        await interaction.response.send_message(
            embed=make_embed(f"🏆 لوحة الصدارة • {title}", "\n".join(lines))
        )

    @app_commands.command(name="stages", description="مراحل الرحلة وكل مرحلة محتاجة كام XP")
    async def stages(self, interaction: discord.Interaction) -> None:
        lines = [f"{s.emoji} **{s.name}** — `{s.min_xp:,} XP`" for s in STAGES]
        await interaction.response.send_message(
            embed=make_embed("🏛️ مراحل رحلة الفراعنة", "\n".join(lines)), ephemeral=True
        )

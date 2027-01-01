"""محرك الرحلة: XP، المراحل، المهام، الشارات، تخطي المهام."""
from __future__ import annotations

import asyncio
import io
import random
import time
from datetime import date
from typing import TYPE_CHECKING, Any

import discord
from discord.ext import commands, tasks

from pharaohs.utils import guild_settings as gs
from pharaohs.utils import live_settings
from pharaohs.cards.base import render_limited
from pharaohs.cards.levelup import render_levelup_card
from pharaohs.config.core import NOTIFY_DELETE_AFTER
from pharaohs.config.economy import CURRENCY_EMOJI, CURRENCY_NAME, MAX_COIN_REWARD
from pharaohs.config.progression import (
    AMBASSADOR_XP,
    BADGE_COIN_BONUS,
    CAREER_DAILY_POINTS,
    CAREER_NEGLECT_ANNOUNCE,
    CAREER_NEGLECT_DAYS,
    CAREER_NEGLECT_MIN_PER_DAY,
    CAREER_NEGLECT_PERCENT,
    CAREER_PROMO_TASKS,
    CAREER_SKIP_PRICE,
    CAREER_WEEKLY_POINTS,
    HELP_COOLDOWN,
    HELP_XP,
    MAX_STREAK_BONUS_DAYS,
    MAX_WEEKLY_LEVEL,
    MESSAGE_COOLDOWN,
    MESSAGE_XP,
    MISSION_COIN_RATIO,
    NEWCOMER_DAYS,
    PROMOTION_COIN_BONUS,
    REACTION_COOLDOWN,
    REACTION_XP,
    SHOWCASE_COOLDOWN,
    SHOWCASE_XP,
    STATS,
    VOICE_XP_PER_MIN,
    WEEKLY_LEVEL_ANNOUNCE,
    XP_DECAY_ANNOUNCE,
    XP_DECAY_ENABLED,
    XP_DECAY_GRACE_DAYS,
    XP_DECAY_MIN_PER_DAY,
    XP_DECAY_PERCENT,
)
from pharaohs.data.journey import (
    BADGES,
    STAGES,
    career_skip_price,
    mission_available,
    profession_missions,
)
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.shop.config import SHIELD_BLOCKS_DECAY, SHIELD_EXCLUDE_SQL
from pharaohs.shop.helpers import get_active_boost, get_card_image
from pharaohs.utils.guild_settings import announce_channel
from pharaohs.utils.guild_settings import ids as guild_ids
from pharaohs.utils.economy import money, send_receipt
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.helpers import (
    day_key,
    get_stage,
    now,
    progress_bar,
    stage_index,
    week_key,
    weekly_level,
    weekly_level_xp,
)

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.data.journey import Stage


_MONTHLY_LOCK = asyncio.Lock()   # البوتين بيشاركوا نفس الداتابيز: التصفير مايتعملش مرتين
_SKIP_LOCKS: dict[tuple[int, int], asyncio.Lock] = {}   # عشان ضغطتين ورا بعض مايخصموش مرتين


# ═════════════════════════════ المحرك (Journey) ═════════════════════════════
class Journey(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self._cooldowns: dict[tuple[str, int], float] = {}
        self._streak_lock = asyncio.Lock()
        self.voice_loop.start()
        self.monthly_loop.start()
        if XP_DECAY_ENABLED:
            self.decay_loop.start()

    def cog_unload(self) -> None:
        self.voice_loop.cancel()
        self.decay_loop.cancel()
        self.monthly_loop.cancel()

    # ───── أدوات داخلية ─────
    def on_cooldown(self, key: str, user_id: int, seconds: float) -> bool:
        t = time.monotonic()
        k = (key, user_id)
        last = self._cooldowns.get(k)
        if last is not None and t - last < seconds:
            return True
        self._cooldowns[k] = t
        return False

    @staticmethod
    def _in_channels(channel: Any, ids: set[int]) -> bool:
        if not ids:
            return False
        parent_id = getattr(channel, "parent_id", None)
        return channel.id in ids or (parent_id in ids if parent_id else False)

    async def notify(
        self,
        guild: discord.Guild,
        channel: discord.abc.Messageable | None,
        embed: discord.Embed | None = None,
        ping: discord.Member | None = None,
        *,
        file: discord.File | None = None,
        text: str | None = None,
    ) -> None:
        target: Any = announce_channel(guild)
        if target is None:   # من غير روم متحدد: مفيش إرسال
            return
        try:
            await target.send(
                content=text or (ping.mention if ping else None),
                embed=embed,
                file=file,
                delete_after=NOTIFY_DELETE_AFTER,
                allowed_mentions=discord.AllowedMentions(users=[ping] if ping else []),
            )
        except discord.HTTPException:
            log.warning("Failed to send notification in channel %s", getattr(target, "id", "?"))

    # ───── الأدوار ─────
    async def get_stage_roles(self, guild: discord.Guild) -> dict[str, discord.Role]:
        roles: dict[str, discord.Role] = {}
        for stage in STAGES:
            role = discord.utils.get(guild.roles, name=stage.role_name)
            if role is None:
                role = await guild.create_role(
                    name=stage.role_name,
                    colour=discord.Colour(stage.color),
                    reason="الفراعنة: إنشاء أدوار المراحل",
                )
            roles[stage.key] = role
        return roles

    async def sync_roles(self, member: discord.Member, stage: Stage) -> None:
        try:
            roles = await self.get_stage_roles(member.guild)
            target = roles[stage.key]
            remove = [r for k, r in roles.items() if k != stage.key and r in member.roles]
            if remove:
                await member.remove_roles(*remove, reason="الفراعنة: تحديث المرحلة")
            if target not in member.roles:
                await member.add_roles(target, reason="الفراعنة: تحديث المرحلة")
        except discord.Forbidden:
            log.warning("Missing permission or bot role is below stage roles (guild %s)", member.guild.id)
        except discord.HTTPException as e:
            log.warning("Failed to update roles: %s", e)

    # ───── الستريك ─────
    async def touch_streak(self, member: discord.Member) -> tuple[bool, int, int]:
        """بيسجّل يوم الستريك (مرة واحدة في اليوم). بيرجع (اتسجل دلوقتي؟, السلسلة, مكافأة XP)."""
        gid, uid = member.guild.id, member.id
        async with self._streak_lock:   # رسالتين ورا بعض ميخصموش جليد مرتين
            row = await self.db.get_member(gid, uid)
            today, last = day_key(), row["streak_day"]
            if last == today:
                return False, row["streak"], 0
            froze = False
            broke = False
            if last == day_key(1):
                streak = row["streak"] + 1
            elif last == day_key(2) and row["streak"] >= 2 and await self.db.execute(
                "UPDATE member_perks SET charges=charges-1 WHERE guild_id=? AND user_id=? AND perk='freeze' AND charges>0",
                (gid, uid),
            ):
                streak = row["streak"] + 1   # 🧊 جليد الاستمرارية أنقذ السلسلة
                froze = True
            else:
                streak = 1
                broke = row["streak"] > 0
            if broke:
                await self.db.execute(
                    "INSERT OR IGNORE INTO streak_breaks (guild_id, user_id, day, lost) VALUES (?,?,?,?)",
                    (gid, uid, today, row["streak"]),
                )
            await self.db.execute(
                "INSERT OR IGNORE INTO streak_log (guild_id, user_id, day, froze, is_new) VALUES (?,?,?,?,?)",
                (gid, uid, today, int(froze), int(row["best_streak"] == 0)),
            )
            await self.db.execute(
                "UPDATE members SET streak=?, best_streak=?, streak_day=? WHERE guild_id=? AND user_id=?",
                (streak, max(row["best_streak"], streak), today, gid, uid),
            )
        if froze:
            await send_receipt(
                member, "🧊 جليد الاستمرارية", f"فوّتّ امبارح، والجليد أنقذ سلسلتك. سلسلتك دلوقتي {streak} يوم",
                member.guild, color=0x5DADE2,
            )
        return True, streak, min(streak, MAX_STREAK_BONUS_DAYS) * 10

    # ───── النقاط والمراحل ─────
    async def add_xp(
        self,
        member: discord.Member,
        amount: int,
        channel: discord.abc.Messageable | None = None,
        weekly: bool = True,
    ) -> None:
        gid, uid = member.guild.id, member.id
        row = await self.db.get_member(gid, uid)
        old_xp = row["xp"]

        today = day_key()
        if row["last_active"] != today:   # آخر نشاط (بيستخدمه نظام التراجع) منفصل عن يوم الستريك
            await self.db.execute(
                "UPDATE members SET last_active=? WHERE guild_id=? AND user_id=?", (today, gid, uid)
            )
        bonus = 0
        if gs.channel(member.guild, "streak") is None:   # لو فيه روم ستريك، التسجيل من الروم بس
            bonus = (await self.touch_streak(member))[2]

        boosted = amount
        if weekly and amount > 0:   # المضاعف على XP الشات والمهام بس
            boost = await get_active_boost(self.db, gid, uid)
            if boost:
                boosted = max(amount, round(amount * boost[0] / 100))
        total = boosted + bonus
        weekly_total = amount + bonus   # سباق الأسبوع بيفضل من غير مضاعف عشان يبقى عادل
        if total <= 0:
            return

        # ───── بوابة الترقية: مفيش ترقية من غير اجتهاد (مهام المهنة) ─────
        idx = stage_index(old_xp)
        bank = row["xp_bank"]
        last_idx = len(STAGES) - 1
        need_tasks = CAREER_PROMO_TASKS[idx] if idx < last_idx else 0
        qualified = idx >= last_idx or row["career_points"] >= need_tasks
        allowed = idx + 1 if qualified else idx
        cap = STAGES[allowed + 1].min_xp - 1 if allowed + 1 < len(STAGES) else None
        new_xp = old_xp + total + (bank if qualified else 0)
        new_bank = 0 if qualified else bank
        if cap is not None:
            limit = max(cap, old_xp)
            if new_xp > limit:
                new_bank += new_xp - limit
                new_xp = limit
        await self.db.execute(
            "UPDATE members SET xp = xp + ?, xp_bank = MAX(0, xp_bank + ?) WHERE guild_id=? AND user_id=?",
            (new_xp - old_xp, new_bank - bank, gid, uid),
        )
        if new_bank > 0 and bank == 0 and not qualified:
            left = max(need_tasks - row["career_points"], 0)
            await self.notify(
                member.guild, channel,
                make_embed(
                    "⏳ جاهز للترقية.. بس لسه!",
                    f"{member.mention} جمعت XP كفاية لمرحلة **{STAGES[idx + 1].emoji} {STAGES[idx + 1].name}**،\n"
                    f"بس لازم تثبت اجتهادك: خلّص مهام مهنة **{STAGES[idx].name}** (باقي **{left}** نقطة) 📜\n"
                    f"أو تخطّى الباقي بـ **{career_skip_price(idx, row['career_points']):,} {CURRENCY_NAME}** من `/career` ⏩\n"
                    "اكتب `/career` تشوف التفاصيل. الـ XP الزيادة محفوظ ليك ✅",
                    STAGES[idx].color,
                ),
                ping=member,
            )
        if weekly:  # XP المشتري من المتجر أو اللي الأدمن بيضيفه مبيدخلش في سباق الأسبوع
            await self.db.execute(
                "INSERT INTO weekly_xp (guild_id, user_id, week_key, xp) VALUES (?,?,?,?) "
                "ON CONFLICT(guild_id, user_id, week_key) DO UPDATE SET xp = xp + excluded.xp",
                (gid, uid, week_key(), weekly_total),
            )

        if weekly and WEEKLY_LEVEL_ANNOUNCE:
            wrow = await self.db.fetchone(
                "SELECT xp FROM weekly_xp WHERE guild_id=? AND user_id=? AND week_key=?", (gid, uid, week_key())
            )
            new_w = wrow["xp"] if wrow else weekly_total
            old_lvl, new_lvl = weekly_level(new_w - weekly_total), weekly_level(new_w)
            if new_lvl > old_lvl:
                if new_lvl < MAX_WEEKLY_LEVEL:
                    need = weekly_level_xp(new_lvl + 1)
                    nxt_line = f"المستوى الجاي عند **{need:,} XP** (باقي {need - new_w:,})"
                else:
                    nxt_line = "وصلت لأعلى مستوى أسبوعي! 🔥"
                text = f"🎉 مبروك {member.mention}! وصلت **المستوى {new_lvl}** الأسبوع ده 🏺"
                sent = False
                if CARD_AVAILABLE:
                    try:
                        try:
                            avatar_bytes = await member.display_avatar.replace(size=256, format="png").read()
                        except discord.HTTPException:
                            avatar_bytes = None
                        rank_row = await self.db.fetchone(
                            "SELECT COUNT(*) + 1 AS r FROM weekly_xp WHERE guild_id=? AND week_key=? AND xp>?",
                            (gid, week_key(), new_w),
                        )
                        bg_image, bg_opacity = await get_card_image(self.db, gid, uid)
                        card_bytes, card_ext = await render_limited(render_levelup_card,
                            {
                                "bg_image": bg_image,
                                "bg_opacity": bg_opacity,
                                "name": member.display_name,
                                "level": new_lvl,
                                "xp": new_w,
                                "base_xp": weekly_level_xp(new_lvl),
                                "next_xp": weekly_level_xp(new_lvl + 1) if new_lvl < MAX_WEEKLY_LEVEL else None,
                                "rank": rank_row["r"] if rank_row else None,
                                "theme": row["active_theme"] or "default",
                            },
                            avatar_bytes,
                        )
                        await self.notify(
                            member.guild, channel, ping=member, text=text,
                            file=discord.File(io.BytesIO(card_bytes), filename=f"levelup.{card_ext}"),
                        )
                        sent = True
                    except Exception:
                        log.exception("Level-up card rendering failed, falling back to embed")
                if not sent:
                    lvl_embed = make_embed(
                        "⚡ مستوى أسبوعي جديد!",
                        f"{member.mention} وصل **المستوى {new_lvl}** الأسبوع ده\n{nxt_line}\nالمستوى بيتصفّر كل جمعة 🏅",
                        0xF1C40F,
                    )
                    await self.notify(member.guild, channel, lvl_embed, ping=member)

        old_idx, new_idx = stage_index(old_xp), stage_index(new_xp)
        if new_idx > old_idx or old_xp == 0:
            await self.sync_roles(member, get_stage(new_xp))
        if new_idx > old_idx:
            stage = STAGES[new_idx]
            await self.db.execute(
                "UPDATE members SET career_points=0, last_career_done=? WHERE guild_id=? AND user_id=?",
                (day_key(), gid, uid),
            )
            # مكافأة الترقية مرة واحدة لكل مرحلة (عشان نزول الـ XP وطلوعه تاني ميتحولش لمزرعة فلوس)
            promo_coins = min(PROMOTION_COIN_BONUS * new_idx, MAX_COIN_REWARD) if new_idx > row["max_stage"] else 0
            if promo_coins:
                await self.db.credit(gid, uid, promo_coins, reason="promotion")
                await self.db.execute(
                    "UPDATE members SET max_stage=? WHERE guild_id=? AND user_id=?", (new_idx, gid, uid)
                )
            embed = make_embed(
                "👑 ترقية جديدة في الرحلة!",
                f"{member.mention} وصل لمرحلة **{stage.emoji} {stage.name}**\n"
                + (f"مكافأة الترقية: **+{promo_coins:,} {CURRENCY_NAME}** {CURRENCY_EMOJI}\n" if promo_coins else "")
                + "كمّل يا بطل، الطريق لسه طويل 🏺",
                stage.color,
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            await self.notify(member.guild, channel, embed, ping=member)

    # ───── تخطّي مهام الترقية بالفلوس ─────
    async def skip_career_tasks(
        self, member: discord.Member, channel: discord.abc.Messageable | None = None
    ) -> tuple[bool, discord.Embed]:
        """بيخصم سعر التخطّي (بيقل كل ما العضو خلّص مهام أكتر) ويكمّل نقاط مهام المهنة الحالية (يومية + أسبوعية) عشان بوابة الترقية تتفتح."""
        gid, uid = member.guild.id, member.id
        async with _SKIP_LOCKS.setdefault((gid, uid), asyncio.Lock()):
            row = await self.db.get_member(gid, uid)
            idx = stage_index(row["xp"])
            if idx >= len(STAGES) - 1:
                return False, make_embed("👑 إنت على القمة", "مفيش مهام ترقية تتخطاها.", 0xE74C3C)
            need = CAREER_PROMO_TASKS[idx]
            if row["career_points"] >= need:
                return False, make_embed(
                    "✅ مهامك خلصانة أصلًا",
                    "مفيش داعي تدفع، مهام الترقية مكتملة. فاضلك الـ XP بس! (محدش اتخصم منه حاجة)",
                    0x2ECC71,
                )
            price = career_skip_price(idx, row["career_points"])
            if row["coins"] < price:
                return False, make_embed(
                    "❌ رصيدك مش كفاية",
                    f"التخطّي بـ **{money(price)}** ورصيدك **{money(row['coins'])}**.\n"
                    f"ناقصك **{money(price - row['coins'])}**.",
                    0xE74C3C,
                )
            if not await self.db.debit(gid, uid, price, reason="career_skip"):
                return False, make_embed("❌ رصيدك مش كفاية", "حاول تاني بعد ما رصيدك يكفي.", 0xE74C3C)
            await self.db.execute(
                "UPDATE members SET career_points=?, last_career_done=? WHERE guild_id=? AND user_id=?",
                (need, day_key(), gid, uid),
            )
            had_bank = row["xp_bank"] > 0
        if had_bank:   # فيه XP محجوز كان مستني المهام: نفتحه فورًا فتحصل الترقية
            try:
                await self.add_xp(member, 1, channel, weekly=False)
            except Exception:
                log.exception("Releasing xp bank after task skip failed")
        row = await self.db.get_member(gid, uid)
        now_idx = stage_index(row["xp"])
        if now_idx > idx:
            tail = f"وترقّيت فعلًا لـ **{STAGES[now_idx].emoji} {STAGES[now_idx].name}** 🎉"
        else:
            nxt = STAGES[idx + 1]
            left = max(nxt.min_xp - (row["xp"] + row["xp_bank"]), 0)
            tail = (
                f"⭐ الـ XP لسه مطلوب: فاضلك **{left:,} XP** وتترقى لـ **{nxt.emoji} {nxt.name}**" if left
                else f"هتترقى لـ **{nxt.emoji} {nxt.name}** مع أول نشاط ليك 🏺"
            )
        embed = make_embed(
            "⏩ اتخطّيت مهام الترقية!",
            f"اتخصم **{money(price)}** واتحسبت مهام **{STAGES[idx].name}** مكتملة (**{need}/{need}**) — المهام بس، مش الـ XP.\n{tail}",
            0x2ECC71,
            fields=[("👛 رصيدك دلوقتي", money(row["coins"]), True)],
        )
        return True, embed

    # ───── المهام ─────
    async def ensure_missions(self, guild_id: int, user_id: int) -> None:
        member_row = await self.db.get_member(guild_id, user_id)
        stage = get_stage(member_row["xp"])
        plans = (
            ("daily", day_key(), profession_missions(stage, "daily")),
            ("weekly", week_key(), profession_missions(stage, "weekly")),
        )
        for period, pkey, pool in plans:
            exists = await self.db.fetchone(
                "SELECT 1 FROM missions WHERE guild_id=? AND user_id=? AND period=? AND period_key=? LIMIT 1",
                (guild_id, user_id, period, pkey),
            )
            if exists:
                continue
            available = [m for m in pool if mission_available(m, guild_id)]
            for m in random.sample(available, k=min(3, len(available))):
                n = random.randint(*m.target)
                await self.db.execute(
                    "INSERT INTO missions (guild_id, user_id, period, period_key, stat, text, target, reward) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (guild_id, user_id, period, pkey, m.stat, m.text.format(n=n), n, m.reward),
                )

    async def _progress_missions(
        self, member: discord.Member, stat: str, amount: int, channel: discord.abc.Messageable | None
    ) -> int:
        rows = await self.db.fetchall(
            "SELECT * FROM missions WHERE guild_id=? AND user_id=? AND done=0 AND stat=? "
            "AND ((period='daily' AND period_key=?) OR (period='weekly' AND period_key=?))",
            (member.guild.id, member.id, stat, day_key(), week_key()),
        )
        reward_total = 0
        for m in rows:
            progress = min(m["progress"] + amount, m["target"])
            done = progress >= m["target"]
            await self.db.execute(
                "UPDATE missions SET progress=?, done=? WHERE id=?", (progress, int(done), m["id"])
            )
            if done:
                reward_total += m["reward"]
                coin_reward = min(int(m["reward"] * MISSION_COIN_RATIO), MAX_COIN_REWARD)
                paid = await self.db.execute_returning(
                    "UPDATE members SET missions_completed = missions_completed + 1, coins = coins + ?, "
                    "career_points = career_points + ?, last_career_done = ? "
                    "WHERE guild_id=? AND user_id=? RETURNING coins",
                    (
                        coin_reward,
                        CAREER_WEEKLY_POINTS if m["period"] == "weekly" else CAREER_DAILY_POINTS,
                        day_key(),
                        member.guild.id,
                        member.id,
                    ),
                )
                if paid is not None:
                    await self.db.record(member.guild.id, member.id, coin_reward, paid["coins"], "mission")
                kind = "يومية" if m["period"] == "daily" else "أسبوعية"
                embed = make_embed(
                    f"✅ مهمة {kind} اتكملت!",
                    f"{member.mention} خلّص: **{m['text']}**\nالمكافأة: **+{m['reward']} XP** و **+{coin_reward:,} {CURRENCY_NAME}** {CURRENCY_EMOJI}",
                )
                await self.notify(member.guild, channel, embed)
        return reward_total

    # ───── الشارات ─────
    async def check_badges(
        self, member: discord.Member, channel: discord.abc.Messageable | None = None
    ) -> None:
        row = await self.db.get_member(member.guild.id, member.id)
        owned = {
            r["badge_key"]
            for r in await self.db.fetchall(
                "SELECT badge_key FROM badges WHERE guild_id=? AND user_id=?",
                (member.guild.id, member.id),
            )
        }
        for badge in BADGES:
            if badge.key in owned or row[badge.stat] < badge.threshold:
                continue
            await self.db.execute(
                "INSERT OR IGNORE INTO badges (guild_id, user_id, badge_key) VALUES (?,?,?)",
                (member.guild.id, member.id, badge.key),
            )
            await self.db.credit(member.guild.id, member.id, BADGE_COIN_BONUS, reason="badge")
            embed = make_embed(
                f"{badge.emoji} شارة جديدة: {badge.name}",
                f"مبروك {member.mention}! فتحت شارة **{badge.name}**\n_{badge.description}_\nمكافأة: **+{BADGE_COIN_BONUS} {CURRENCY_NAME}** {CURRENCY_EMOJI}",
            )
            await self.notify(member.guild, channel, embed)

    # ───── الدالة الأساسية ─────
    async def add_stat(
        self,
        member: discord.Member,
        stat: str,
        amount: int = 1,
        xp: int = 0,
        channel: discord.abc.Messageable | None = None,
    ) -> None:
        if stat not in STATS:
            raise ValueError(f"stat غير مدعوم: {stat}")
        gid, uid = member.guild.id, member.id
        await self.db.get_member(gid, uid)
        await self.db.execute(
            f"UPDATE members SET {stat} = {stat} + ? WHERE guild_id=? AND user_id=?",
            (amount, gid, uid),
        )
        await self.ensure_missions(gid, uid)
        mission_xp = await self._progress_missions(member, stat, amount, channel)
        await self.add_xp(member, xp + mission_xp, channel)
        await self.check_badges(member, channel)

    # ───── الأحداث ─────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        author = message.author

        if not self.on_cooldown("msg", author.id, MESSAGE_COOLDOWN):
            await self.add_stat(
                author, "messages", 1, xp=random.randint(*MESSAGE_XP), channel=message.channel
            )

        try:
            await self._handle_help(message)
            await self._handle_showcase(message)
            await self._handle_ambassador(message)
        except Exception:
            log.exception("Error while processing a message")

    async def _handle_help(self, message: discord.Message) -> None:
        if not self._in_channels(message.channel, guild_ids(message.guild.id if message.guild else None, "help")) or not message.reference:
            return
        ref = message.reference.resolved
        if not isinstance(ref, discord.Message) or ref.author.bot or ref.author.id == message.author.id:
            return
        if self.on_cooldown("help", message.author.id, HELP_COOLDOWN):
            return
        await self.add_stat(message.author, "helps", 1, xp=HELP_XP, channel=message.channel)  # type: ignore[arg-type]

    async def _handle_showcase(self, message: discord.Message) -> None:
        if not self._in_channels(message.channel, guild_ids(message.guild.id if message.guild else None, "showcase")):
            return
        has_media = any(
            (a.content_type or "").startswith(("image/", "video/")) for a in message.attachments
        )
        if not has_media or self.on_cooldown("showcase", message.author.id, SHOWCASE_COOLDOWN):
            return
        await self.add_stat(message.author, "showcases", 1, xp=SHOWCASE_XP, channel=message.channel)  # type: ignore[arg-type]

    async def _handle_ambassador(self, message: discord.Message) -> None:
        """السفير: الرد على عضو جديد أو منشنه (من غير ما نحتاج رسالة ترحيب)."""
        if len(message.content.strip()) < 5:
            return
        targets: dict[int, discord.Member] = {
            m.id: m for m in message.mentions if isinstance(m, discord.Member)
        }
        ref = message.reference.resolved if message.reference else None
        if isinstance(ref, discord.Message) and isinstance(ref.author, discord.Member):
            targets[ref.author.id] = ref.author

        for newcomer in targets.values():
            if newcomer.bot or newcomer.id == message.author.id or newcomer.joined_at is None:
                continue
            if (discord.utils.utcnow() - newcomer.joined_at).days >= NEWCOMER_DAYS:
                continue
            inserted = await self.db.execute(
                "INSERT OR IGNORE INTO ambassador_log (guild_id, helper_id, newcomer_id) VALUES (?,?,?)",
                (message.guild.id, message.author.id, newcomer.id),  # type: ignore[union-attr]
            )
            if inserted > 0:
                await self.add_stat(
                    message.author, "welcomes", 1, xp=AMBASSADOR_XP, channel=message.channel  # type: ignore[arg-type]
                )

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        member = payload.member
        if member is None or member.bot or payload.guild_id is None:
            return
        if self.on_cooldown("react", member.id, REACTION_COOLDOWN):
            return
        await self.add_stat(member, "reactions", 1, xp=REACTION_XP)

    # ───── نزول الـ XP مع عدم التفاعل (الفلوس مبتتلمسش) ─────
    @tasks.loop(hours=1)
    async def decay_loop(self) -> None:
        for guild in list(self.bot.guilds):
            try:
                await self.decay_guild(guild)
            except Exception:
                log.exception("XP decay failed for guild %s", guild.id)
            try:
                await self.career_neglect_guild(guild)
            except Exception:
                log.exception("Career neglect check failed for guild %s", guild.id)

    async def _reset_career_after_demotion(self, gid: int, uid: int, new_idx: int) -> None:
        """بعد النزول العضو بيرجع لمهنة سبق واتأهّل ليها، فنقاطه تتحسب مكتملة (يطلع تاني بالـ XP) والمحجوز يتصفّر."""
        done = CAREER_PROMO_TASKS[new_idx] if new_idx < len(CAREER_PROMO_TASKS) else 0
        await self.db.execute(
            "UPDATE members SET career_points=?, xp_bank=0, last_career_done=? WHERE guild_id=? AND user_id=?",
            (done, day_key(), gid, uid),
        )

    async def career_neglect_guild(self, guild: discord.Guild) -> None:
        """اللي يقصّر في مهام مهنته أيام كتير ينزل مرتبة (الفلوس والشارات مبتتلمسش)."""
        today = day_key()
        floor_xp = STAGES[1].min_xp
        # أول مرة: كل واحد من كاتب وفوق ياخد مهلة جديدة بدل ما ينزل فجأة
        await self.db.execute(
            "UPDATE members SET last_career_done=? WHERE guild_id=? AND last_career_done IS NULL AND xp>=?",
            (today, guild.id, floor_xp),
        )
        rows = await self.db.fetchall(
            "SELECT user_id, xp FROM members WHERE guild_id=? AND xp>=? AND last_career_done<? "
            "AND (last_neglect IS NULL OR last_neglect<>?) AND (last_decay IS NULL OR last_decay<>?) "
            + SHIELD_EXCLUDE_SQL,   # 🛡️ اللي معاه درع شغّال مبينزلش
            (guild.id, floor_xp, day_key(CAREER_NEGLECT_DAYS), today, today, guild.id, int(time.time())),
        )
        for r in rows:
            member = guild.get_member(r["user_id"])
            if member is None or member.bot:
                continue
            old_xp = r["xp"]
            idx = stage_index(old_xp)
            loss = min(old_xp, max(CAREER_NEGLECT_MIN_PER_DAY, old_xp * CAREER_NEGLECT_PERCENT // 100))
            new_xp = max(old_xp - loss, STAGES[max(idx - 1, 0)].min_xp)   # مبينزلش أكتر من مرتبة واحدة في المرة
            await self.db.execute(
                "UPDATE members SET xp=?, last_neglect=? WHERE guild_id=? AND user_id=?",
                (new_xp, today, guild.id, member.id),
            )
            new_idx = stage_index(new_xp)
            if new_idx != idx:
                await self._reset_career_after_demotion(guild.id, member.id, new_idx)
                await self.sync_roles(member, STAGES[new_idx])
                if CAREER_NEGLECT_ANNOUNCE:
                    await self.notify(
                        guild, None,
                        make_embed(
                            "📉 نزول مهنة بسبب التقصير",
                            f"{member.mention} قصّر في مهام مهنته وسابها أيام، فنزل من **{STAGES[idx].emoji} {STAGES[idx].name}** "
                            f"لـ **{STAGES[new_idx].emoji} {STAGES[new_idx].name}**.\n"
                            "اشتغل وخلّص مهامك ورجّع مرتبتك! (فلوسك زي ما هي ✅)",
                            0xE74C3C,
                        ),
                    )

    @decay_loop.before_loop
    async def _before_decay(self) -> None:
        await self.bot.wait_until_ready()

    async def decay_guild(self, guild: discord.Guild) -> None:
        today = day_key()
        today_date = now().date()
        cutoff = day_key(XP_DECAY_GRACE_DAYS)  # آخر تفاعل قبل أو في اليوم ده = عدّى المهلة
        shield_sql, shield_args = ("", ())
        if SHIELD_BLOCKS_DECAY:
            shield_sql, shield_args = " " + SHIELD_EXCLUDE_SQL, (guild.id, int(time.time()))
        rows = await self.db.fetchall(
            "SELECT user_id, xp, last_active FROM members "
            "WHERE guild_id=? AND xp>0 AND last_active IS NOT NULL AND last_active<? "
            "AND (last_decay IS NULL OR last_decay<>?)" + shield_sql,
            (guild.id, cutoff, today, *shield_args),
        )
        for r in rows:
            member = guild.get_member(r["user_id"])
            if member is None or member.bot:
                continue
            try:
                inactive_days = (today_date - date.fromisoformat(r["last_active"])).days
            except ValueError:
                continue
            if inactive_days <= XP_DECAY_GRACE_DAYS:
                continue
            old_xp = r["xp"]
            loss = min(old_xp, max(XP_DECAY_MIN_PER_DAY, old_xp * XP_DECAY_PERCENT // 100))
            new_xp = old_xp - loss
            # بنخصم XP بس: عمود coins مبتتلمسش، ومبنحدّثش last_active (النزول مش تفاعل)
            await self.db.execute(
                "UPDATE members SET xp=?, last_decay=? WHERE guild_id=? AND user_id=?",
                (new_xp, today, guild.id, member.id),
            )
            old_stage, new_stage = get_stage(old_xp), get_stage(new_xp)
            if old_stage.key != new_stage.key:
                await self._reset_career_after_demotion(guild.id, member.id, stage_index(new_xp))
                await self.sync_roles(member, new_stage)
                if XP_DECAY_ANNOUNCE:
                    embed = make_embed(
                        "📉 نزول مرحلة",
                        f"{member.mention} نزل من **{old_stage.name}** لـ **{new_stage.name}** بسبب قلة التفاعل.\n"
                        f"تفاعل تاني ورجّع مرحلتك! (فلوسك زي ما هي ✅)",
                        0xE74C3C,
                    )
                    await self.notify(guild, None, embed)

    # ───── التصفير الشهري للـ XP والمراحل ─────
    @tasks.loop(minutes=5)
    async def monthly_loop(self) -> None:
        for guild in list(self.bot.guilds):
            primary = self.bot.primary
            if primary is not None and primary.get_guild(guild.id) is not None:
                continue   # السيرفر اللي فيه البوتين: الأساسي بس هو اللي يصفّر
            try:
                await self.monthly_reset_guild(guild)
            except Exception:
                log.exception("Monthly XP reset failed for guild %s", guild.id)

    @monthly_loop.before_loop
    async def _before_monthly(self) -> None:
        await self.bot.wait_until_ready()
        await self.db.execute(
            "CREATE TABLE IF NOT EXISTS monthly_xp_history ("
            "guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL, month TEXT NOT NULL, xp INTEGER NOT NULL, "
            "PRIMARY KEY (guild_id, user_id, month))"
        )

    async def monthly_reset_guild(self, guild: discord.Guild) -> None:
        enabled = live_settings.get()["monthly_reset"]
        gid = int(guild.id)
        month = now().strftime("%Y-%m")
        prefix = f"xp_month:{gid}:"
        async with _MONTHLY_LOCK:
            row = await self.db.fetchone(
                "SELECT MAX(name) AS n FROM meta_flags WHERE name LIKE ?", (prefix + "%",)
            )
            if row is None or row["n"] is None:   # أول تشغيل: نسجّل الشهر الحالي من غير تصفير
                await self.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES (?)", (prefix + month,))
                return
            old_month = row["n"][len(prefix):]
            if old_month >= month:
                return
            if not enabled:   # متقفل من الداشبورد: نعدّي الشهر من غير تصفير، عشان مايصفّرش فجأة لما يتفتح
                await self.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES (?)", (prefix + month,))
                return
            today = day_key()
            assert self.db.conn
            # سكريبت واحد في transaction واحدة: يا الأرشفة والتصفير والتسجيل كلهم يتموا، يا ولا حاجة
            try:
                await self.db.conn.executescript(f"""
                    BEGIN;
                    INSERT OR REPLACE INTO monthly_xp_history (guild_id, user_id, month, xp)
                        SELECT guild_id, user_id, '{old_month}', xp + xp_bank FROM members
                        WHERE guild_id={gid} AND xp + xp_bank > 0;
                    UPDATE members SET xp=0, xp_bank=0, career_points=0, last_career_done='{today}'
                        WHERE guild_id={gid};
                    INSERT OR IGNORE INTO meta_flags (name) VALUES ('{prefix}{month}');
                    COMMIT;
                """)
            except Exception:
                await self.db.conn.rollback()
                raise
        log.info("Monthly XP reset done for guild %s (%s)", gid, old_month)
        # الإعلان والرولات بعد التصفير، ولو واحد فيهم فشل التاني يكمّل
        try:
            await self._announce_month(guild, old_month)
        except Exception:
            log.exception("Monthly announcement failed for guild %s", gid)
        await self._reset_stage_roles(guild)

    async def _announce_month(self, guild: discord.Guild, month: str) -> None:
        target: Any = announce_channel(guild)
        if target is None:
            return
        rows = await self.db.fetchall(
            "SELECT user_id, xp FROM monthly_xp_history WHERE guild_id=? AND month=? ORDER BY xp DESC",
            (guild.id, month),
        )
        top: list[str] = []
        for r in rows:
            member = guild.get_member(r["user_id"])
            if member is None or member.bot:
                continue
            top.append(f"{('🥇', '🥈', '🥉')[len(top)]} {member.mention}: **{r['xp']:,} XP**")
            if len(top) == 3:
                break
        if not top:
            return
        embed = make_embed(
            f"🏆 أبطال شهر {month}",
            "\n".join(top) + "\n\nبدأ شهر جديد والمستويات اتصفّرت. فلوسك وشاراتك زي ما هي ✅",
            0xF1C40F,
        )
        await target.send(embed=embed)   # من غير delete_after: إعلان الشهر يفضل موجود

    async def _reset_stage_roles(self, guild: discord.Guild) -> None:
        """بيرجّع كل اللي معاه رول مرحلة أعلى لرول المرحلة الأولى (من غير ما ينشئ رولات)."""
        names = {stage.role_name for stage in STAGES[1:]}
        members: set[discord.Member] = set()
        for role in guild.roles:
            if role.name in names:
                members.update(role.members)
        for member in members:
            if not member.bot:
                await self.sync_roles(member, STAGES[0])   # sync_roles بيتعامل مع أخطاء الصلاحيات

    # ───── الفويس ─────
    @tasks.loop(minutes=1)
    async def voice_loop(self) -> None:
        for guild in self.bot.guilds:
            for vc in guild.voice_channels:
                if vc == guild.afk_channel:
                    continue
                humans = [m for m in vc.members if not m.bot]
                if len(humans) < 2:
                    continue
                for m in humans:
                    if m.voice and (m.voice.self_deaf or m.voice.deaf):
                        continue
                    try:
                        await self.add_stat(m, "voice_minutes", 1, xp=VOICE_XP_PER_MIN)
                    except Exception:
                        log.exception("Error while counting voice time")

    @voice_loop.before_loop
    async def _before_voice(self) -> None:
        await self.bot.wait_until_ready()


# ═════════════════════════════ أوامر الأعضاء ═════════════════════════════
class SkipTasksConfirm(discord.ui.View):
    """تأكيد دفع تخطّي مهام الترقية."""

    def __init__(self, journey: "Journey", buyer_id: int) -> None:
        super().__init__(timeout=60)
        self.journey, self.buyer_id = journey, buyer_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.buyer_id

    @discord.ui.button(label="تأكيد الدفع", emoji="✅", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.defer()
        self.stop()
        _, embed = await self.journey.skip_career_tasks(interaction.user, interaction.channel)  # type: ignore[arg-type]
        await interaction.edit_original_response(embed=embed, view=None)

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(content="اتلغى التخطّي.", embed=None, view=None)


class SkipTasksButton(discord.ui.Button):
    """زرار \"تخطّي المهام\": بيظهر في /career و /missions بس."""

    def __init__(self, journey: "Journey", price: int | None = None) -> None:
        label = f"تخطّي المهام • {price:,} {CURRENCY_NAME}" if price else "تخطّي مهام الترقية"
        super().__init__(label=label, emoji="⏩", style=discord.ButtonStyle.primary)
        self.journey = journey

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return
        row = await self.journey.db.get_member(interaction.guild.id, interaction.user.id)
        idx = stage_index(row["xp"])
        if idx >= len(STAGES) - 1:
            await interaction.response.send_message(
                embed=make_embed("👑 إنت على القمة", "مفيش مهام ترقية تتخطاها.", 0xE74C3C), ephemeral=True
            )
            return
        need, pts = CAREER_PROMO_TASKS[idx], min(row["career_points"], CAREER_PROMO_TASKS[idx])
        if pts >= need:
            await interaction.response.send_message(
                embed=make_embed("✅ مهامك خلصانة أصلًا", "مفيش داعي تدفع، فاضلك الـ XP بس!", 0x2ECC71), ephemeral=True
            )
            return
        stage, nxt = STAGES[idx], STAGES[idx + 1]
        price = career_skip_price(idx, pts)
        after = row["coins"] - price
        embed = make_embed(
            "⏩ تخطّي مهام الترقية",
            f"هتدفع **{money(price)}** وتتحسب باقي مهام مهنة **{stage.emoji} {stage.name}** مكتملة "
            f"من غير ما تخلّص مهام يومية ولا أسبوعية.\n"
            f"⭐ **التخطّي للمهام بس، والـ XP المطلوب للمرحلة الجاية لسه لازم تجمعه.**\n"
            f"_كل ما خلّصت مهام أكتر السعر بيقل (أقصاه {money(CAREER_SKIP_PRICE)}). التخطّي بيشمل ترقية واحدة بس._",
            stage.color,
            fields=[
                ("📜 مهامك دلوقتي", f"{progress_bar(pts, need)} `{pts}/{need}`", False),
                (
                    "⭐ الخبرة (لسه مطلوبة)",
                    f"{progress_bar(row['xp'] + row['xp_bank'] - stage.min_xp, nxt.min_xp - stage.min_xp)} "
                    f"`{min(row['xp'] + row['xp_bank'], nxt.min_xp):,}/{nxt.min_xp:,}`",
                    False,
                ),
                ("🎯 الترقية لـ", f"{nxt.emoji} {nxt.name}", True),
                ("👛 رصيدك", money(row["coins"]), True),
                ("💰 السعر", money(price), True),
                ("🧾 بعد الدفع", money(after) if after >= 0 else f"❌ ناقصك {money(-after)}", True),
            ],
        )
        await interaction.response.send_message(
            embed=embed, view=SkipTasksConfirm(self.journey, interaction.user.id), ephemeral=True
        )


class SkipTasksView(discord.ui.View):
    def __init__(self, journey: "Journey", price: int | None = None) -> None:
        super().__init__(timeout=180)
        self.add_item(SkipTasksButton(journey, price))

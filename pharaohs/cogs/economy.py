"""الاقتصاد: اليومية، التحويل، السمعة."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import io
import time

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cards.bank import (
    BANK_FONTS,
    BANK_SCALE,
    _BankFx,
    _bank_logo,
    _bank_static,
    get_bank_font,
    render_bank_card,
)
from pharaohs.cards.base import render_limited
from pharaohs.cards.daily_level import render_daily_card
from pharaohs.cards.transfer import render_transfer_card
from pharaohs.config.economy import (
    CURRENCY_EMOJI,
    CURRENCY_NAME,
    DAILY_BASE,
    DAILY_STREAK_BONUS,
    MAX_COIN_REWARD,
    TRANSFER_MIN,
    TRANSFER_TAX,
)
from pharaohs.config.progression import MAX_STREAK_BONUS_DAYS
from pharaohs.data.journey import BOT_STAGE
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.shop.config import FREEZE_MAX
from pharaohs.shop.helpers import get_card_image, get_perk
from pharaohs.utils.economy import money, send_receipt, time_until_reset
from pharaohs.utils.stickers import send_event_sticker
from pharaohs.utils.embeds import EMBED_GOLD, err_embed, make_embed, warn_embed
from pharaohs.utils.helpers import day_key, get_next_stage, get_stage

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


class DailyView(discord.ui.View):
    """أزرار تحت كارت الهدية اليومية: لوحة الصدارة • الستريك • الرصيد • المهام. كل واحد بيشوف بياناته هو في رسالة ليه بس."""

    def __init__(self, bot: "PharaohsBot") -> None:
        super().__init__(timeout=900)
        self.bot = bot

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True  # type: ignore[union-attr]

    async def _run(self, interaction: discord.Interaction, make) -> None:
        """بيأجّل الرد (الرسم بياخد ثواني) وبعدين بيبعت النتيجة رسالة خاصة للي داس."""
        try:
            await interaction.response.defer(ephemeral=True)
            payload = await make(interaction.guild, interaction.user)
            await interaction.followup.send(ephemeral=True, **payload)
        except discord.HTTPException:
            log.warning("Daily button reply failed")
        except Exception:
            log.exception("Daily button failed")
            try:
                await interaction.followup.send("⚠️ حصلت مشكلة، جرّب تاني بعد شوية.", ephemeral=True)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="اللوحة", emoji="🏆", style=discord.ButtonStyle.primary)
    async def board(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        async def make(guild, user):
            top = self.bot.get_cog("TopCommand")
            from pharaohs.cogs.top import TopView   # import متأخر عشان نتجنب الدايرة بين الملفات
            embed = await top.build_top_embed(guild, "overview", user)
            file = await top.build_podium_file(guild, "overview")
            view = TopView(top, guild, user)
            if file:
                embed.set_image(url="attachment://podium.png")
                return {"embed": embed, "view": view, "file": file}
            return {"embed": embed, "view": view}
        await self._run(interaction, make)

    @discord.ui.button(label="الستريك", emoji="🔥", style=discord.ButtonStyle.secondary)
    async def streak(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._run(interaction, lambda g, u: self.bot.get_cog("MemberCommands").build_streak(g, u, u.id))

    @discord.ui.button(label="الرصيد", emoji="💎", style=discord.ButtonStyle.secondary)
    async def balance(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._run(interaction, lambda g, u: self.bot.get_cog("Economy").build_balance(g, u, u.id))

    @discord.ui.button(label="المهام", emoji="📜", style=discord.ButtonStyle.secondary)
    async def missions(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        async def make(guild, user):
            payload, view = await self.bot.get_cog("MemberCommands").build_missions(guild, user)
            if view is not None:
                payload["view"] = view
            return payload
        await self._run(interaction, make)



class Economy(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db

    async def cog_load(self) -> None:
        if CARD_AVAILABLE:   # تسخين: أول كارت رصيد ما ياخدش وقت (الخلفية والخطوط بتتجهّز قبل ما حد يطلبها)
            pass   # التسخين القديم اتشال (كان بيحجز ذاكرة من غير فايدة مع الكارت الجديد)

    async def _warm_bank_card(self) -> None:
        try:
            await asyncio.sleep(8)   # نستنى تحميل الخطوط عند التشغيل
            def warm() -> None:
                _bank_static("default", BANK_SCALE)
                _bank_logo("default", BANK_SCALE, _BankFx.LX, _BankFx.LY, _BankFx.LOGO)
                for role in BANK_FONTS:
                    get_bank_font(role, 20 * BANK_SCALE)
            await asyncio.to_thread(warm)
        except Exception:
            log.exception("Bank card warm-up failed")

    @app_commands.command(name="credits", description="شوف رصيدك من عملة الفراعنة")
    @app_commands.guild_only()
    @app_commands.describe(member="العضو (اختياري)")
    async def credits(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        member = member or interaction.user  # type: ignore[assignment]
        assert member and interaction.guild
        await interaction.response.defer()
        await interaction.followup.send(**await self.build_balance(interaction.guild, member, interaction.user.id))

    async def build_balance(self, guild: discord.Guild, member: discord.Member, viewer_id: int) -> dict:
        """بتجهّز كارت الرصيد (صورة أو Embed) وترجع kwargs جاهزة لـ send() — مشتركة بين /credits واختصار رصيد."""
        row = await self.db.get_member(guild.id, member.id)

        # ───── كارت الرصيد (صورة بثيم السيرفر) ─────
        if CARD_AVAILABLE:
            try:
                xp = row["xp"]
                is_bot = bool(self.db.treasury_id) and member.id == self.db.treasury_id
                stage, nxt = (BOT_STAGE, None) if is_bot else (get_stage(xp), get_next_stage(xp))
                is_self = member.id == viewer_id
                reward = None if is_bot else min(
                    DAILY_BASE + min(row["streak"], MAX_STREAK_BONUS_DAYS) * DAILY_STREAK_BONUS, MAX_COIN_REWARD
                )
                try:
                    avatar_bytes = await member.display_avatar.replace(size=512, format="png").read()
                except discord.HTTPException:
                    avatar_bytes = None
                data = {
                    "name": member.display_name,
                    "username": member.name,
                    "is_bot": is_bot,
                    "coins": row["coins"],
                    "bank": row["bank"],
                    "rep": row["rep"],
                    "streak": row["streak"],
                    "xp": xp,
                    "stage_name": stage.name,
                    "stage_min": stage.min_xp,
                    "next_name": nxt.name if nxt else None,
                    "next_xp": nxt.min_xp if nxt else 0,
                    "daily_reward": reward,
                    "daily_ready": (row["last_daily"] != day_key()) if (is_self and not is_bot) else None,
                    "reset_in": time_until_reset(),
                    "theme": row["active_theme"] or "default",
                    "frame": row["active_frame"],
                }
                card_bytes, ext = await render_limited(render_bank_card, data, avatar_bytes)
                return {"file": discord.File(io.BytesIO(card_bytes), filename=f"bank.{ext}")}
            except Exception:
                log.exception("Bank card rendering failed, falling back to embed")

        # ───── البديل: Embed عادي ─────
        embed = make_embed(
            f"{CURRENCY_EMOJI} رصيد {member.display_name}", f"## {money(row['coins'])}", EMBED_GOLD,
            thumbnail=member.display_avatar.url,
        )
        embed.add_field(name="⭐ السمعة", value=f"+{row['rep']}")
        embed.add_field(name="🏦 في البنك", value=money(row["bank"]))
        if member.id == viewer_id:
            ready = row["last_daily"] != day_key()
            embed.add_field(
                name="🎁 الهدية اليومية",
                value="جاهزة! اكتب `/daily`" if ready else f"اتاخدت ✅ الجاية بعد **{time_until_reset()}**",
            )
        return {"embed": embed}

    @app_commands.command(name="daily", description="خد هدية العملات اليومية")
    @app_commands.guild_only()
    async def daily(self, interaction: discord.Interaction) -> None:
        gid, uid = interaction.guild_id, interaction.user.id
        row = await self.db.get_member(gid, uid)  # type: ignore[arg-type]
        today = day_key()
        streak_days = min(row["streak"], MAX_STREAK_BONUS_DAYS)
        reward = min(DAILY_BASE + streak_days * DAILY_STREAK_BONUS, MAX_COIN_REWARD)
        claimed_row = await self.db.execute_returning(
            "UPDATE members SET last_daily=?, coins = coins + ? "
            "WHERE guild_id=? AND user_id=? AND (last_daily IS NULL OR last_daily != ?) RETURNING coins",
            (today, reward, gid, uid, today),
        )
        if claimed_row is not None:
            await self.db.record(gid, uid, reward, claimed_row["coins"], "daily")  # type: ignore[arg-type]
        if claimed_row is None:
            await interaction.response.send_message(
                embed=warn_embed("⏳ خدت هديتك النهارده", f"الجاية بعد **{time_until_reset()}**."), ephemeral=True
            )
            return
        row = await self.db.get_member(gid, uid)  # type: ignore[arg-type]
        fz = await get_perk(self.db, gid, uid, "freeze")  # type: ignore[arg-type]
        desc = f"## +{money(reward)}"
        if streak_days:
            desc += f"\n🔥 منهم **{streak_days * DAILY_STREAK_BONUS}** مكافأة نشاط **{streak_days}** يوم"
        desc += f"\n\n💰 رصيدك الحالي: **{money(row['coins'])}**"
        embed = make_embed("🎁 الهدية اليومية", desc, EMBED_GOLD, thumbnail=interaction.user.display_avatar.url)

        # ───── الكارت (صورة)؛ لو فشل بنرجع للـ Embed ─────
        if not CARD_AVAILABLE:
            await interaction.response.send_message(embed=embed, view=DailyView(self.bot))
            return
        await interaction.response.defer()
        try:
            try:
                avatar_bytes = await interaction.user.display_avatar.replace(size=256, format="png").read()
            except discord.HTTPException:
                avatar_bytes = None
            bg_image, bg_opacity = await get_card_image(self.db, gid, uid)  # type: ignore[arg-type]
            card = await render_limited(render_daily_card, {
                "reward": reward,
                "name": interaction.user.display_name,
                "base": DAILY_BASE,
                "bonus": max(reward - DAILY_BASE, 0),
                "best_streak": max(row["best_streak"], row["streak"]),
                "freeze": fz[1] if fz else 0,
                "freeze_max": FREEZE_MAX,
                "streak_days": streak_days,
                "max_days": MAX_STREAK_BONUS_DAYS,
                "coins": row["coins"],
                "theme": row["active_theme"] or "default",
                "frame": row["active_frame"],
                "bg_image": bg_image,
                "bg_opacity": bg_opacity,
                "next_in": time_until_reset(),
            }, avatar_bytes)
            await interaction.followup.send(file=discord.File(io.BytesIO(card), filename="daily.png"), view=DailyView(self.bot))
        except Exception:
            log.exception("Daily gift card failed, falling back to embed")
            await interaction.followup.send(embed=embed, view=DailyView(self.bot))

    @app_commands.command(name="transfer", description="حوّل عملات لعضو (فيه ضريبة)")
    @app_commands.guild_only()
    @app_commands.describe(member="المستلم", amount="الكمية")
    async def transfer(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        amount: app_commands.Range[int, TRANSFER_MIN, 1_000_000],
    ) -> None:
        text, error = await self.perform_transfer(interaction.guild_id, interaction.user, member, amount)  # type: ignore[arg-type]
        if error:
            await interaction.response.send_message(embed=err_embed("❌ التحويل مرفوض", error), ephemeral=True)
            return
        await interaction.response.defer()
        kw = await self.transfer_reply(interaction.guild_id, interaction.user, member, amount, text)  # type: ignore[arg-type]
        await interaction.followup.send(**kw, allowed_mentions=discord.AllowedMentions(users=[member]))
        if interaction.channel is not None:   # استيكر فلوس من استيكرات السيرفر (لو موجود)
            await send_event_sticker(interaction.channel, self.db, "transfer", interaction.guild)

    async def transfer_reply(self, gid: int, sender: discord.abc.User, member: discord.Member, amount: int, text: str) -> dict:
        """كارت GIF للتحويل (عملات بتطير من المُرسِل للمستلم)؛ لو فشل بنرجع للسطر النصي. بترجع kwargs لـ send()/reply()."""
        if CARD_AVAILABLE:
            try:
                async def av(u: discord.abc.User) -> bytes | None:
                    try:
                        return await u.display_avatar.replace(size=256, format="png").read()
                    except discord.HTTPException:
                        return None
                sav, rav = await av(sender), await av(member)
                row = await self.db.get_member(gid, sender.id)
                tax = int(amount * TRANSFER_TAX)
                data = {
                    "amount": amount, "tax": tax, "received": amount - tax, "balance": row["coins"],
                    "sender": sender.display_name, "receiver": member.display_name,
                    "theme": row["active_theme"] or "default",
                }
                gif = await render_limited(render_transfer_card, data, sav, rav)
                return {"content": member.mention, "file": discord.File(io.BytesIO(gif), filename="transfer.gif")}
            except Exception:
                log.exception("Transfer card failed, falling back to text")
        return {"content": text}

    async def perform_transfer(
        self, gid: int, sender: discord.abc.User, member: discord.Member, amount: int
    ) -> tuple[str | None, str | None]:
        """منطق التحويل (مشترك بين /transfer واختصار t). بترجع (رسالة_التحويل, None) أو (None, رسالة_خطأ)."""
        if member.bot or member.id == sender.id:
            return None, "مينفعش تحوّل لنفسك أو لبوت."
        if not TRANSFER_MIN <= amount <= 1_000_000:
            return None, f"المبلغ لازم يكون من {TRANSFER_MIN:,} لـ 1,000,000."
        await self.db.get_member(gid, sender.id)
        await self.db.get_member(gid, member.id)
        if not await self.db.debit(gid, sender.id, amount, reason="transfer_out", ref_user=member.id):
            return None, "رصيدك مش كفاية 😅"
        tax = int(amount * TRANSFER_TAX)
        received = amount - tax
        await self.db.credit(gid, member.id, received, reason="transfer_in", ref_user=sender.id)
        await self.db.credit_treasury(gid, tax, reason="tax", note="transfer")
        assert self.db.conn
        cur = await self.db.conn.execute(
            "INSERT INTO transfer_log (guild_id, sender_id, receiver_id, amount, tax, created_ts) VALUES (?,?,?,?,?,?)",
            (gid, sender.id, member.id, amount, tax, int(time.time())),
        )
        await self.db.conn.commit()
        ref = f"TX-{cur.lastrowid:06d}"
        await send_receipt(
            member, "🏧 إشعار استلام تحويل",
            f"تم استلام {received:,} {CURRENCY_NAME} {CURRENCY_EMOJI} من المستخدم {sender.name} (المعرّف: {sender.id})",
            self.bot.get_guild(gid), ref=ref, thumbnail=sender.display_avatar.url,
        )
        # رسالة السيرفر: سطر واحد بسيط (اسم المُرسِل من غير منشن، والمستلم منشن، والمبلغ في كود)
        name = discord.utils.escape_markdown(discord.utils.escape_mentions(sender.name))
        return f"\u200f💰 | {name}، قام بتحويل `{received} {CURRENCY_NAME}` لـ {member.mention}", None

    @app_commands.command(name="rep", description="اعطي نقطة سمعة لعضو (مرة كل يوم)")
    @app_commands.guild_only()
    @app_commands.describe(member="العضو")
    async def rep(self, interaction: discord.Interaction, member: discord.Member) -> None:
        gid, uid = interaction.guild_id, interaction.user.id
        if member.bot or member.id == uid:
            await interaction.response.send_message("مينفعش تدي سمعة لنفسك أو لبوت.", ephemeral=True)
            return
        await self.db.get_member(gid, uid)  # type: ignore[arg-type]
        await self.db.get_member(gid, member.id)  # type: ignore[arg-type]
        today = day_key()
        ok = await self.db.execute(
            "UPDATE members SET last_rep=? WHERE guild_id=? AND user_id=? AND (last_rep IS NULL OR last_rep != ?)",
            (today, gid, uid, today),
        )
        if ok == 0:
            await interaction.response.send_message(
                embed=warn_embed("⏳ اديت سمعة النهارده", f"الجاية بعد **{time_until_reset()}**."), ephemeral=True
            )
            return
        await self.db.execute(
            "UPDATE members SET rep = rep + 1 WHERE guild_id=? AND user_id=?", (gid, member.id)
        )
        await interaction.response.send_message(
            embed=make_embed(
                "⭐ سمعة جديدة", f"{interaction.user.mention} اداك نقطة سمعة يا {member.mention}! 💫",
                thumbnail=member.display_avatar.url,
            ),
            allowed_mentions=discord.AllowedMentions(users=[member]),
        )

"""سرقة الفلوس."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import random
import re
import time

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.config.economy import (
    ROB_COOLDOWN,
    ROB_FINE_PERCENT,
    ROB_LUCK_CHANCE,
    ROB_MAX_FINE,
    ROB_MAX_STEAL,
    ROB_MIN_ROBBER,
    ROB_MIN_VICTIM,
    ROB_NEWBIE_DAYS,
    ROB_PUZZLES,
    ROB_PUZZLE_SECONDS,
    ROB_STEAL_PERCENT,
    ROB_VICTIM_SHIELD,
)
from pharaohs.games.brain_views import make_choice_options, make_math_question
from pharaohs.games.duel import LOSE_COLOR
from pharaohs.logsetup import log
from pharaohs.shop.helpers import get_perk
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.helpers import format_duration

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ السرقة (/rob) ═════════════════════════════
class _SoloChoiceView(discord.ui.View):
    """سؤال باختيارات: بس اللاعب المحدد يقدر يجاوب. correct = True/False/None (الوقت خلص)."""

    def __init__(self, player: discord.abc.User, answer: int, options: list[int], seconds: float) -> None:
        super().__init__(timeout=seconds)
        self.player_id = player.id
        self.answer = answer
        self.correct: bool | None = None
        for opt in options:
            btn = discord.ui.Button(label=str(opt), style=discord.ButtonStyle.secondary)
            btn.callback = self._make_callback(opt)  # type: ignore[assignment]
            self.add_item(btn)

    def _make_callback(self, opt: int):
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.player_id:
                await interaction.response.send_message("المحاولة دي مش بتاعتك 😅", ephemeral=True)
                return
            self.correct = opt == self.answer
            await interaction.response.defer()
            self.stop()
        return callback


class Heist(commands.Cog):
    """سرقة عملات بالمهارة: لازم تحل مسائل صح عشان تنجح، غرامة لو فشلت، وحماية للأعضاء الجداد."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self._locks: dict[tuple[int, int], asyncio.Lock] = {}

    @staticmethod
    def _is_newbie(member: discord.abc.User) -> bool:
        joined = getattr(member, "joined_at", None)
        return joined is not None and (discord.utils.utcnow() - joined).days < ROB_NEWBIE_DAYS

    @app_commands.command(name="rob", description="حل مسائل فك القفل عشان تسرق عملات من عضو (لو فشلت هتدفع غرامة!)")
    @app_commands.guild_only()
    @app_commands.describe(member="الضحية")
    async def rob(self, interaction: discord.Interaction, member: discord.Member) -> None:
        assert interaction.guild
        gid, thief = interaction.guild.id, interaction.user
        if member.bot or member.id == thief.id:
            await interaction.response.send_message("مينفعش تسرق نفسك ولا بوت 😅", ephemeral=True)
            return
        if self._is_newbie(thief):
            await interaction.response.send_message(
                f"إنت لسه جديد في السيرفر. السرقة بتفتح بعد **{ROB_NEWBIE_DAYS} أيام** من انضمامك 🏺", ephemeral=True
            )
            return
        if self._is_newbie(member):
            await interaction.response.send_message(
                f"{member.display_name} لسه جديد في السيرفر وفي حماية الفراعنة 🛡️", ephemeral=True
            )
            return

        if await get_perk(self.db, gid, member.id, "vault"):
            await interaction.response.send_message(
                f"{member.display_name} عنده **خزنة محصّنة** 🔒 محدش يقدر يسرقه دلوقتي.", ephemeral=True
            )
            return

        lock = self._locks.setdefault((gid, member.id), asyncio.Lock())  # بنقفل على الضحية عشان محدش يسرقها مرتين مع بعض
        async with lock:
            t = int(time.time())
            trow = await self.db.get_member(gid, thief.id)
            vrow = await self.db.get_member(gid, member.id)

            cooldown_left = ROB_COOLDOWN - (t - trow["last_rob_ts"])
            if cooldown_left > 0:
                await interaction.response.send_message(
                    f"⏳ لسه بتهدّى الحرس. جرب تاني بعد **{format_duration(cooldown_left)}**.", ephemeral=True
                )
                return
            if trow["coins"] < ROB_MIN_ROBBER:
                await interaction.response.send_message(
                    f"محتاج **{money(ROB_MIN_ROBBER)}** على الأقل عشان تحاول (الغرامة بتتخصم منك) 😬", ephemeral=True
                )
                return
            if vrow["coins"] < ROB_MIN_VICTIM:
                await interaction.response.send_message(
                    f"{member.display_name} مفلس، مفيش حاجة تتسرق 🪹", ephemeral=True
                )
                return
            shield_left = ROB_VICTIM_SHIELD - (t - vrow["last_robbed_ts"])
            if shield_left > 0:
                await interaction.response.send_message(
                    f"{member.display_name} اتسرق من شوية وفي حماية مؤقتة لمدة **{format_duration(shield_left)}** 🛡️",
                    ephemeral=True,
                )
                return

            claimed = await self.db.execute(  # ذري: بيحجز الكولداون قبل ما تبدأ المحاولة
                "UPDATE members SET last_rob_ts=? WHERE guild_id=? AND user_id=? AND last_rob_ts <= ?",
                (t, gid, thief.id, t - ROB_COOLDOWN),
            )
            if claimed == 0:  # حماية من محاولتين في نفس اللحظة
                await interaction.response.send_message("⏳ لسه بتهدّى الحرس. جرب تاني بعد شوية.", ephemeral=True)
                return

            await interaction.response.defer()
            if await self._lockpick(interaction, thief):
                pct = random.randint(*ROB_STEAL_PERCENT)
                amount = min(max(vrow["coins"] * pct // 100, 1), ROB_MAX_STEAL)
                if not await self.db.debit(gid, member.id, amount, reason="rob_victim", ref_user=thief.id):  # صرفها قبل ما نلحقها
                    await interaction.followup.send(f"{member.display_name} لحق صرف فلوسه قبل ما توصله 😂")
                    return
                await self.db.credit(gid, thief.id, amount, reason="rob_thief", ref_user=member.id)
                await self.db.execute(
                    "UPDATE members SET last_robbed_ts=? WHERE guild_id=? AND user_id=?", (t, gid, member.id)
                )
                embed = make_embed(
                    "🗡️ سرقة ناجحة!",
                    f"{thief.mention} اتسلل بين الأهرامات وسرق **{money(amount)}** من {member.mention}! 🏺",
                    0x2ECC71,
                )
            else:
                fresh = await self.db.get_member(gid, thief.id)
                pct = random.randint(*ROB_FINE_PERCENT)
                fine = min(max(fresh["coins"] * pct // 100, 25), ROB_MAX_FINE, fresh["coins"])
                if fine > 0 and not await self.db.debit(gid, thief.id, fine, reason="rob_fine_out", ref_user=member.id):
                    fine = 0
                if fine > 0:
                    await self.db.credit(gid, member.id, fine, reason="rob_fine_in", ref_user=thief.id)
                embed = make_embed(
                    "🚨 اتقفشت!",
                    f"حرس الفرعون مسك {thief.mention} وهو بيحاول يسرق {member.mention}!\n"
                    f"الغرامة: **{money(fine)}** راحت لـ {member.mention} كتعويض ⚖️",
                    0xE74C3C,
                )
        await interaction.followup.send(
            embed=embed, allowed_mentions=discord.AllowedMentions(users=[member, thief])
        )

    async def _lockpick(self, interaction: discord.Interaction, thief: discord.abc.User) -> bool:
        """فك القفل: لازم تحل ROB_PUZZLES مسائل صح (اختيار من 4) كل واحدة في ROB_PUZZLE_SECONDS. مفيش حظ."""
        msg: discord.WebhookMessage | None = None
        for n in range(1, ROB_PUZZLES + 1):
            expr, ans = make_math_question()
            view = _SoloChoiceView(thief, int(ans), make_choice_options(int(ans)), ROB_PUZZLE_SECONDS)
            embed = make_embed(
                f"🔐 فك القفل {n}/{ROB_PUZZLES}",
                f"{thief.mention} لازم تحل **كل** المسائل صح عشان السرقة تنجح!\n## `{expr}`\n⏱️ {ROB_PUZZLE_SECONDS} ثانية",
            )
            if msg is None:
                msg = await interaction.followup.send(embed=embed, view=view, wait=True)
            else:
                await msg.edit(embed=embed, view=view)
            await view.wait()
            if not view.correct:
                try:
                    await msg.edit(
                        embed=make_embed("🔒 القفل فشل", f"الإجابة الصح كانت **{ans}**", LOSE_COLOR), view=None
                    )
                except discord.HTTPException:
                    pass
                return False
        if msg is not None:
            try:
                await msg.edit(embed=make_embed("🔓 القفل اتفتح!", "حليت كل المسائل 🗝️"), view=None)
            except discord.HTTPException:
                pass
        return True


    # ───── اختصار الشات: سرقه @عضو (بالحظ) ─────
    _rob_re = re.compile(r"^(?:سرقه|سرقة)\s+<@!?(\d+)>$")

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        text = message.content.strip()
        if len(text) > 40:
            return
        m = self._rob_re.match(text)
        if not m:
            return
        victim = message.guild.get_member(int(m.group(1)))
        if victim is None:
            return
        try:
            await self._rob_by_luck(message, message.author, victim)
        except Exception:
            log.exception("Rob shortcut failed")

    async def _rob_by_luck(self, message: discord.Message, thief: discord.Member, member: discord.Member) -> None:
        gid = message.guild.id  # type: ignore[union-attr]

        async def say(text: str) -> None:
            await message.reply(text, mention_author=False)

        if member.bot or member.id == thief.id:
            return await say("مينفعش تسرق نفسك ولا بوت 😅")
        if self._is_newbie(thief):
            return await say(f"إنت لسه جديد في السيرفر. السرقة بتفتح بعد **{ROB_NEWBIE_DAYS} أيام** من انضمامك 🏺")
        if self._is_newbie(member):
            return await say(f"{member.display_name} لسه جديد في السيرفر وفي حماية الفراعنة 🛡️")
        if await get_perk(self.db, gid, member.id, "vault"):
            return await say(f"{member.display_name} عنده **خزنة محصّنة** 🔒 محدش يقدر يسرقه دلوقتي.")

        lock = self._locks.setdefault((gid, member.id), asyncio.Lock())
        async with lock:
            t = int(time.time())
            trow = await self.db.get_member(gid, thief.id)
            vrow = await self.db.get_member(gid, member.id)
            left = ROB_COOLDOWN - (t - trow["last_rob_ts"])
            if left > 0:
                return await say(f"⏳ لسه بتهدّى الحرس. جرب تاني بعد **{format_duration(left)}**.")
            if trow["coins"] < ROB_MIN_ROBBER:
                return await say(f"محتاج **{money(ROB_MIN_ROBBER)}** على الأقل في المحفظة عشان تحاول (الغرامة بتتخصم منك) 😬")
            if vrow["coins"] < ROB_MIN_VICTIM:
                return await say(f"{member.display_name} مفلس، مفيش حاجة تتسرق 🪹")
            shield = ROB_VICTIM_SHIELD - (t - vrow["last_robbed_ts"])
            if shield > 0:
                return await say(f"{member.display_name} اتسرق من شوية وفي حماية مؤقتة لمدة **{format_duration(shield)}** 🛡️")
            claimed = await self.db.execute(
                "UPDATE members SET last_rob_ts=? WHERE guild_id=? AND user_id=? AND last_rob_ts <= ?",
                (t, gid, thief.id, t - ROB_COOLDOWN),
            )
            if claimed == 0:
                return await say("⏳ لسه بتهدّى الحرس. جرب تاني بعد شوية.")

            if random.random() < ROB_LUCK_CHANCE:
                pct = random.randint(*ROB_STEAL_PERCENT)
                amount = min(max(vrow["coins"] * pct // 100, 1), ROB_MAX_STEAL)
                if not await self.db.debit(gid, member.id, amount, reason="rob_victim", ref_user=thief.id):
                    return await say(f"{member.display_name} لحق صرف فلوسه قبل ما توصله 😂")
                await self.db.credit(gid, thief.id, amount, reason="rob_thief", ref_user=member.id)
                await self.db.execute(
                    "UPDATE members SET last_robbed_ts=? WHERE guild_id=? AND user_id=?", (t, gid, member.id)
                )
                embed = make_embed(
                    "🗡️ سرقة ناجحة!",
                    f"{thief.mention} اتسلل بين الأهرامات وسرق **{money(amount)}** من {member.mention}! 🏺",
                    0x2ECC71,
                )
            else:
                fresh = await self.db.get_member(gid, thief.id)
                pct = random.randint(*ROB_FINE_PERCENT)
                fine = min(max(fresh["coins"] * pct // 100, 25), ROB_MAX_FINE, fresh["coins"])
                if fine > 0 and not await self.db.debit(gid, thief.id, fine, reason="rob_fine_out", ref_user=member.id):
                    fine = 0
                if fine > 0:
                    await self.db.credit(gid, member.id, fine, reason="rob_fine_in", ref_user=thief.id)
                embed = make_embed(
                    "🚨 اتقفشت!",
                    f"حرس الفرعون مسك {thief.mention} وهو بيحاول يسرق {member.mention}!\n"
                    f"الغرامة: **{money(fine)}** راحت لـ {member.mention} كتعويض ⚖️",
                    0xE74C3C,
                )
        await message.reply(embed=embed, mention_author=False,
                            allowed_mentions=discord.AllowedMentions(users=[member, thief]))

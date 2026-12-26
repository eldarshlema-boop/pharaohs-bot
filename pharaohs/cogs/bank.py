"""بنك الفراعنة: إيداع وسحب وفايدة."""
from __future__ import annotations

import io
import re
import time
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.cards.bank import render_bank_txn_card
from pharaohs.cards.base import render_limited
from pharaohs.config.economy import (
    BANK_INTEREST_PERIOD,
    BANK_INTEREST_RATE,
    BANK_MAX_BALANCE,
    BANK_MIN_HOLD_HOURS,
)
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.shop.helpers import get_card_image
from pharaohs.utils.economy import money, parse_amount
from pharaohs.utils.embeds import EMBED_GOLD, err_embed, make_embed, ok_embed
from pharaohs.utils.helpers import day_key

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ الاختصارات (رسائل سريعة) ═════════════════════════════
# ═════════════════════════════ 🏦 البنك: إيداع وسحب وفايدة ═════════════════════════════
_BANK_AMOUNT_RE = re.compile(r"^(\d[\d,٬]*(?:\.\d+)?)\s*(k|m|b|ك|م|ب|الف|ألف|مليون)?$", re.IGNORECASE)


_BANK_ALL = {"all", "max", "الكل", "كل", "كله", "كلها"}


class Bank(commands.Cog):
    """بنك الفراعنة: /bank أو اختصارات (ايداع 500 • سحب 500 • بنك). فايدة BANK_INTEREST_RATE كل يوم على اللي في البنك،
    والفلوس اللي في البنك محدش يقدر يسرقها."""

    bank = app_commands.Group(name="bank", description="بنك الفراعنة: إيداع وسحب وفايدة", guild_only=True)

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self._last: dict[int, float] = {}
        self._dep_re = re.compile(r"^(?:ايداع|إيداع|ادخار|deposit|dep)\s+(.+)$", re.IGNORECASE)
        self._wd_re = re.compile(r"^(?:سحب|withdraw|wd)\s+(.+)$", re.IGNORECASE)
        self.interest_loop.start()

    def cog_unload(self) -> None:
        self.interest_loop.cancel()

    # ───── الفايدة: مرة كل يوم لكل عضو ─────
    @tasks.loop(minutes=10)
    async def interest_loop(self) -> None:
        try:
            today = day_key()
            cutoff = int(time.time()) - BANK_MIN_HOLD_HOURS * 3600
            rows = await self.db.fetchall(
                "SELECT guild_id, user_id, bank FROM members "
                "WHERE bank > 0 AND bank < ? AND (last_interest IS NULL OR last_interest != ?) AND bank_dep_ts <= ?",
                (BANK_MAX_BALANCE, today, cutoff),
            )
            conn = self.db.conn
            assert conn
            paid = 0
            for r in rows:   # فايدة كل عضو بتتسجّل في سجل البنك؛ شرط bank=? بيمنع التعارض لو العضو ودّع/سحب في نفس اللحظة
                gain = min(int(r["bank"] * BANK_INTEREST_RATE), max(BANK_MAX_BALANCE - r["bank"], 0))
                async with conn.execute(
                    "UPDATE members SET bank = bank + ?, last_interest = ? WHERE guild_id=? AND user_id=? AND bank=? RETURNING bank",
                    (gain, today, r["guild_id"], r["user_id"], r["bank"]),
                ) as cur:
                    got = await cur.fetchall()
                if got:
                    paid += 1
                    if gain > 0:
                        await self.db._bank_ledger_insert(r["guild_id"], r["user_id"], gain, got[0]["bank"], "interest")
            await conn.commit()
            if paid > 0:
                log.info("Bank interest paid to %d member(s)", paid)
        except Exception:
            log.exception("Bank interest loop failed")

    @interest_loop.before_loop
    async def _interest_wait(self) -> None:
        await self.bot.wait_until_ready()

    # ───── مساعدات ─────
    @staticmethod
    def _parse(text: str) -> "int | str | None":
        """رقم (يقبل 1k / 1.5m) أو "all" للكل، أو None لو مش مفهوم."""
        t = text.strip()
        if t.lower() in _BANK_ALL:
            return "all"
        m = _BANK_AMOUNT_RE.match(t)
        return parse_amount(m.group(1), m.group(2)) if m else None

    def _cooling(self, uid: int) -> bool:
        t = time.monotonic()
        if t - self._last.get(uid, 0.0) < 3:
            return True
        self._last[uid] = t
        if len(self._last) > 5000:
            self._last = {k: v for k, v in self._last.items() if t - v < 3}
        return False

    def _info_embed(self, member: discord.abc.User, row: Any) -> discord.Embed:
        bank = row["bank"]
        nxt = min(int(bank * BANK_INTEREST_RATE), max(BANK_MAX_BALANCE - bank, 0))
        return make_embed(
            "🏦 بنك الفراعنة", f"حسابك يا {member.display_name}", EMBED_GOLD, thumbnail=member.display_avatar.url,
            fields=[
                ("👛 في المحفظة", money(row["coins"]), True),
                ("🏦 في البنك", money(bank), True),
                ("📈 الفايدة القادمة", f"+{money(nxt)}", True),
                ("ℹ️ نظام الفايدة",
                 f"**{BANK_INTEREST_RATE * 100:g}%** {BANK_INTEREST_PERIOD} على اللي في البنك (بتتحط الساعة 12 بالليل).\n"
                 f"الإيداع الجديد بياخد فايدة بعد **{BANK_MIN_HOLD_HOURS} ساعة** من وقت الإيداع.\n"
                 f"أقصى رصيد في البنك: **{money(BANK_MAX_BALANCE)}** • فلوس البنك محدش يقدر يسرقها 🔒", False),
            ],
        )

    async def _txn_reply(self, member: discord.abc.User, kind: str, amt: int, row: Any, embed: discord.Embed) -> dict:
        """كارت صورة لعملية الإيداع/السحب، ولو الرسم فشل أو المكتبات ناقصة بيرجع الـ Embed العادي."""
        if CARD_AVAILABLE:
            try:
                try:
                    avatar_bytes = await member.display_avatar.replace(size=256, format="png").read()
                except discord.HTTPException:
                    avatar_bytes = None
                bg_image, bg_opacity = await get_card_image(self.db, row["guild_id"], member.id)
                data = {
                    "kind": kind, "amount": amt, "bank": row["bank"], "coins": row["coins"],
                    "interest": f"{BANK_INTEREST_RATE * 100:g}% {BANK_INTEREST_PERIOD}",
                    "theme": row["active_theme"] or "default", "frame": row["active_frame"],
                    "bg_image": bg_image, "bg_opacity": bg_opacity,
                }
                png = await render_limited(render_bank_txn_card, data, avatar_bytes)
                return {"file": discord.File(io.BytesIO(png), filename=f"bank_{kind}.png")}
            except Exception:
                log.exception("Bank transaction card failed, falling back to embed")
        return {"embed": embed}

    @staticmethod
    def _kw(res: Any) -> dict:
        return res if isinstance(res, dict) else {"embed": res}

    async def do_deposit(self, member: discord.abc.User, guild_id: int, text: str) -> discord.Embed | dict:
        amt = self._parse(text)
        if amt is None:
            return err_embed("❌ مبلغ غلط", "اكتب رقم زي `500` أو `1k` أو `1.5m` أو `الكل`.")
        row = await self.db.get_member(guild_id, member.id)
        room = max(BANK_MAX_BALANCE - row["bank"], 0)
        if room <= 0:
            return err_embed("🏦 البنك ممتلي", f"وصلت للحد الأقصى: **{money(BANK_MAX_BALANCE)}**.")
        if amt == "all":
            amt = min(row["coins"], room)
        if amt <= 0:
            return err_embed("👛 محفظتك فاضية", "مفيش فلوس تتودّع.")
        if amt > row["coins"]:
            return err_embed("❌ رصيدك مش كفاية", f"في محفظتك **{money(row['coins'])}** بس.")
        if amt > room:
            return err_embed("❌ فوق الحد الأقصى", f"تقدر تودّع **{money(room)}** كمان بس (الحد الأقصى {money(BANK_MAX_BALANCE)}).")
        moved = await self.db.execute_returning(
            "UPDATE members SET coins = coins - ?, bank = bank + ?, bank_dep_ts = ?, "
            "last_interest = CASE WHEN bank = 0 THEN ? ELSE last_interest END "
            "WHERE guild_id=? AND user_id=? AND coins >= ? AND bank + ? <= ? RETURNING coins, bank",
            (amt, amt, int(time.time()), day_key(), guild_id, member.id, amt, amt, BANK_MAX_BALANCE),
        )
        if moved is not None:
            await self.db.record(guild_id, member.id, -amt, moved["coins"], "bank_deposit")
            await self.db.record_bank(guild_id, member.id, amt, moved["bank"], "deposit")
        if moved is None:
            return err_embed("⚠️ العملية فشلت", "رصيدك اتغيّر وانت بتودّع، جرّب تاني.")
        row = await self.db.get_member(guild_id, member.id)
        embed = ok_embed(
            "✅ تم الإيداع", f"ودّعت **{money(amt)}** في البنك 🏦",
            fields=[("🏦 في البنك", money(row["bank"]), True), ("👛 في المحفظة", money(row["coins"]), True),
                    ("📈 الفايدة", f"{BANK_INTEREST_RATE * 100:g}% {BANK_INTEREST_PERIOD}", True)],
        )
        return await self._txn_reply(member, "deposit", amt, row, embed)

    async def do_withdraw(self, member: discord.abc.User, guild_id: int, text: str) -> discord.Embed | dict:
        amt = self._parse(text)
        if amt is None:
            return err_embed("❌ مبلغ غلط", "اكتب رقم زي `500` أو `1k` أو `1.5m` أو `الكل`.")
        row = await self.db.get_member(guild_id, member.id)
        if amt == "all":
            amt = row["bank"]
        if amt <= 0:
            return err_embed("🏦 حسابك في البنك فاضي", "مفيش فلوس تتسحب.")
        if amt > row["bank"]:
            return err_embed("❌ رصيد البنك مش كفاية", f"في البنك **{money(row['bank'])}** بس.")
        moved = await self.db.execute_returning(
            "UPDATE members SET bank = bank - ?, coins = coins + ? WHERE guild_id=? AND user_id=? AND bank >= ? RETURNING coins, bank",
            (amt, amt, guild_id, member.id, amt),
        )
        if moved is not None:
            await self.db.record(guild_id, member.id, amt, moved["coins"], "bank_withdraw")
            await self.db.record_bank(guild_id, member.id, -amt, moved["bank"], "withdraw")
        if moved is None:
            return err_embed("⚠️ العملية فشلت", "رصيدك اتغيّر وانت بتسحب، جرّب تاني.")
        row = await self.db.get_member(guild_id, member.id)
        embed = ok_embed(
            "✅ تم السحب", f"سحبت **{money(amt)}** من البنك 👛",
            fields=[("👛 في المحفظة", money(row["coins"]), True), ("🏦 في البنك", money(row["bank"]), True)],
        )
        return await self._txn_reply(member, "withdraw", amt, row, embed)

    # ───── أوامر سلاش ─────
    @bank.command(name="info", description="شوف حسابك في البنك والفايدة")
    async def info(self, interaction: discord.Interaction) -> None:
        row = await self.db.get_member(interaction.guild_id, interaction.user.id)  # type: ignore[arg-type]
        await interaction.response.send_message(embed=self._info_embed(interaction.user, row))

    @bank.command(name="deposit", description="ودّع فلوس في البنك (بتكسب فايدة وآمنة من السرقة)")
    @app_commands.describe(amount="المبلغ: 500 أو 1k أو 1.5m أو الكل")
    async def deposit(self, interaction: discord.Interaction, amount: str) -> None:
        await interaction.response.defer()
        await interaction.followup.send(**self._kw(await self.do_deposit(interaction.user, interaction.guild_id, amount)))  # type: ignore[arg-type]

    @bank.command(name="withdraw", description="اسحب فلوس من البنك لمحفظتك")
    @app_commands.describe(amount="المبلغ: 500 أو 1k أو 1.5m أو الكل")
    async def withdraw(self, interaction: discord.Interaction, amount: str) -> None:
        await interaction.response.defer()
        await interaction.followup.send(**self._kw(await self.do_withdraw(interaction.user, interaction.guild_id, amount)))  # type: ignore[arg-type]

    # ───── اختصارات الشات: ايداع 500 • سحب 500 • بنك ─────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        text = message.content.strip()
        if not text or len(text) > 60:
            return
        m = self._dep_re.match(text)
        if m:
            if self._cooling(message.author.id):
                return
            await message.reply(**self._kw(await self.do_deposit(message.author, message.guild.id, m.group(1))), mention_author=False)
            return
        m = self._wd_re.match(text)
        if m:
            if self._cooling(message.author.id):
                return
            await message.reply(**self._kw(await self.do_withdraw(message.author, message.guild.id, m.group(1))), mention_author=False)

"""سجل معاملات العضو: المحفظة والبنك. /transactions أو اختصار الشات «سجل» / «معاملات»."""
from __future__ import annotations

import io
import re
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cards.base import render_limited
from pharaohs.cards.history_card import render_history_card
from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.config.ops import HISTORY_PAGE_SIZE, LEDGER_KEEP_DAYS
from pharaohs.db.ledger import (
    BANK_REASONS,
    count_bank_ledger,
    count_ledger,
    fetch_bank_ledger,
    fetch_ledger,
    format_bank_line,
    format_ledger_line,
    interest_total,
    net_since,
    reason_label,
)
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import EMBED_GOLD, make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.db.database import Database


async def load_history(db: "Database", member: discord.abc.User, guild_id: int, account: str, page: int) -> dict[str, Any]:
    """بيجيب صفحة من سجل المحفظة (account='wallet') أو البنك ('bank') + الأرصدة. المصدر المشترك للكارت والإيمبد."""
    row = await db.get_member(guild_id, member.id)
    size = HISTORY_PAGE_SIZE
    if account == "bank":
        total = await count_bank_ledger(db, guild_id, member.id)
    else:
        total = await count_ledger(db, guild_id, member.id)
    pages = max(1, -(-total // size))
    page = min(max(page, 1), pages)
    offset = (page - 1) * size
    if account == "bank":
        rows = await fetch_bank_ledger(db, guild_id, member.id, limit=size, offset=offset)
        extra = await interest_total(db, guild_id, member.id)
    else:
        rows = await fetch_ledger(db, guild_id, member.id, limit=size, offset=offset)
        extra = await net_since(db, guild_id, member.id, int(time.time()) - 86400)
    return {"account": account, "row": row, "rows": rows, "total": total, "pages": pages, "page": page, "extra": extra}


def history_embed(data: dict[str, Any], member: discord.abc.User) -> discord.Embed:
    """نسخة Embed للسجل (احتياطي لو الكروت مش متاحة أو الرسم فشل)."""
    row, account = data["row"], data["account"]
    if account == "bank":
        lines = [format_bank_line(r) for r in data["rows"]]
        title = "🏦 سجل البنك"
        fields = [
            ("🏦 في البنك", money(row["bank"]), True),
            ("👛 في المحفظة", money(row["coins"]), True),
            ("📈 إجمالي الفايدة", f"{data['extra']:,} {CURRENCY_NAME}", True),
        ]
    else:
        lines = [format_ledger_line(r) for r in data["rows"]]
        title = "👛 سجل المحفظة"
        fields = [
            ("👛 في المحفظة", money(row["coins"]), True),
            ("🏦 في البنك", money(row["bank"]), True),
            ("🕒 صافي آخر 24 ساعة", f"{data['extra']:+,} {CURRENCY_NAME}", True),
        ]
    body = "\n".join(lines) if lines else "مفيش حركات متسجّلة لسه. أول ما فلوسك تتحرك هتظهر هنا."
    return make_embed(
        title, body, EMBED_GOLD, author=member, fields=fields,
        footer=f"صفحة {data['page']} من {data['pages']} • {data['total']:,} حركة (بيتحفظ آخر {LEDGER_KEEP_DAYS} يوم)",
    )


def _ref_ids(data: dict[str, Any]) -> set[int]:
    """ايديهات الأعضاء الطرف التاني في حركات الصفحة (تحويل، سرقة، تحدي...)."""
    ids: set[int] = set()
    if data["account"] == "wallet":
        for r in data["rows"]:
            if r["ref_user"]:
                ids.add(int(r["ref_user"]))
    return ids


async def resolve_names(guild: discord.Guild | None, ids: set[int], cache: dict[int, str]) -> None:
    """بيجيب أسماء الأعضاء (من الكاش، وبعدين من ديسكورد لو العضو مش في الكاش) ويحطها في cache. اللي مش لاقيه بيتسيب فاضي."""
    for uid in ids:
        if uid in cache:
            continue
        name = ""
        if guild is not None:
            m = guild.get_member(uid)
            if m is None:
                try:
                    m = await guild.fetch_member(uid)
                except discord.HTTPException:
                    m = None
            if m is not None:
                name = m.display_name
        cache[uid] = name


def history_card_data(
    data: dict[str, Any], member: discord.abc.User, guild: discord.Guild | None, names: dict[int, str] | None = None
) -> dict[str, Any]:
    """بيجهّز بيانات كارت السجل (محفظة أو بنك) من نتيجة load_history. names: ايدي ← اسم الطرف التاني."""
    row, account = data["row"], data["account"]
    names = names or {}

    def partner(r: Any) -> str:
        return names.get(int(r["ref_user"]) or 0, "") if r["ref_user"] else ""

    def wallet_reason(r: Any) -> tuple[str, str]:
        """(النص الأساسي، الطرف التاني اللي بيظهر جنبه). التحويل بيظهر باسم الطرف التاني: «تحويل إلى X» / «تحويل من X»."""
        who = partner(r)
        if r["reason"] == "transfer_out":
            return f"تحويل إلى {who or 'عضو'}", ""
        if r["reason"] == "transfer_in":
            return f"تحويل من {who or 'عضو'}", ""
        return reason_label(r["reason"]), who

    if account == "bank":
        rows = [
            {"amount": r["amount"], "after": r["bank_after"], "reason": BANK_REASONS.get(r["reason"], r["reason"]),
             "ts": r["created_ts"], "partner": "", "kind": r["reason"]}
            for r in data["rows"]
        ]
        balance = row["bank"]
        stats = [("رصيد المحفظة", f"{row['coins']:,}"), ("إجمالي الفايدة", f"{data['extra']:,}"), ("عدد الحركات", f"{data['total']:,}")]
    else:
        rows = []
        for r in data["rows"]:
            text, who = wallet_reason(r)
            rows.append({"amount": r["amount"], "after": r["balance_after"], "reason": text,
                         "ts": r["created_ts"], "partner": who, "kind": r["reason"]})
        balance = row["coins"]
        stats = [("رصيد البنك", f"{row['bank']:,}"), ("صافي آخر 24 ساعة", f"{data['extra']:+,}"), ("عدد الحركات", f"{data['total']:,}")]
    return {
        "account": account, "name": member.display_name, "balance": balance, "stats": stats, "rows": rows,
        "page": data["page"], "pages": data["pages"], "total": data["total"], "keep_days": LEDGER_KEEP_DAYS,
    }


class HistoryView(discord.ui.View):
    """صفحات سجل العضو (محفظة/بنك) ككارت صورة. الأزرار لصاحب السجل بس."""

    def __init__(
        self, db: "Database", owner: discord.abc.User, guild_id: int, account: str = "wallet",
        guild: discord.Guild | None = None, timeout: float = 120,
    ) -> None:
        super().__init__(timeout=timeout)
        self.db, self.owner, self.guild_id, self.guild = db, owner, guild_id, guild
        self.account, self.page, self.pages = account, 1, 1
        self._avatar: bytes | None = None
        self._names: dict[int, str] = {}   # أسماء الأعضاء اللي ظهروا في السجل (عشان منسألش ديسكورد كل صفحة)
        self.edit_message: Callable[..., Awaitable[Any]] | None = None   # بتتحدد بعد الإرسال (لتعطيل الأزرار عند انتهاء المدة)

    async def render(self) -> dict[str, Any]:
        """بيجهّز الصفحة الحالية: {'file': كارت صورة} أو {'embed': ...} لو الرسم مش متاح. وبيظبط حالة الأزرار."""
        data = await load_history(self.db, self.owner, self.guild_id, self.account, self.page)
        self.page, self.pages = data["page"], data["pages"]
        self.wallet_btn.style = discord.ButtonStyle.primary if self.account == "wallet" else discord.ButtonStyle.secondary
        self.bank_btn.style = discord.ButtonStyle.primary if self.account == "bank" else discord.ButtonStyle.secondary
        self.prev_btn.disabled = self.page <= 1
        self.next_btn.disabled = self.page >= self.pages
        if CARD_AVAILABLE:
            try:
                if self._avatar is None:
                    try:
                        self._avatar = await self.owner.display_avatar.replace(size=128, format="png").read()
                    except discord.HTTPException:
                        self._avatar = b""
                await resolve_names(self.guild, _ref_ids(data), self._names)
                card = history_card_data(data, self.owner, self.guild, self._names)
                png = await render_limited(render_history_card, card, self._avatar or None)
                return {"file": discord.File(io.BytesIO(png), filename=f"history_{self.account}.png")}
            except Exception:
                log.exception("History card render failed")
        return {"embed": history_embed(data, self.owner)}

    @staticmethod
    def edit_kwargs(payload: dict[str, Any]) -> dict[str, Any]:
        """edit_message بيستبدل المرفقات: كارت ← attachments، وإيمبد ← نمسح المرفقات القديمة."""
        if "file" in payload:
            return {"attachments": [payload["file"]], "embed": None}
        return {"attachments": [], "embed": payload["embed"]}

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner.id:
            await interaction.response.send_message("السجل ده مش بتاعك. اكتب `/transactions` عشان تشوف سجلك 🏺", ephemeral=True)
            return False
        return True

    async def _show(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()   # رسم الكارت ممكن ياخد ثانية
        payload = await self.render()
        await interaction.edit_original_response(**self.edit_kwargs(payload), view=self)

    @discord.ui.button(label="👛 المحفظة", row=0)
    async def wallet_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.account, self.page = "wallet", 1
        await self._show(interaction)

    @discord.ui.button(label="🏦 البنك", row=0)
    async def bank_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.account, self.page = "bank", 1
        await self._show(interaction)

    @discord.ui.button(label="◀ الأحدث", row=1)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.page -= 1
        await self._show(interaction)

    @discord.ui.button(label="الأقدم ▶", row=1)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.page += 1
        await self._show(interaction)

    async def on_timeout(self) -> None:
        for child in self.children:
            child.disabled = True   # type: ignore[union-attr]
        if self.edit_message is not None:
            try:
                await self.edit_message(view=self)
            except discord.HTTPException:
                pass


class OpenHistoryView(discord.ui.View):
    """زرار الاختصار في الشات: بيفتح السجل برسالة خاصة بالعضو بس (عشان فلوسه مبتتعرضش قدام الكل)."""

    def __init__(self, db: "Database", owner: discord.abc.User, guild_id: int, account: str) -> None:
        super().__init__(timeout=60)
        self.db, self.owner, self.guild_id, self.account = db, owner, guild_id, account

    @discord.ui.button(label="📒 افتح سجل معاملاتي", style=discord.ButtonStyle.primary)
    async def open_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id != self.owner.id:
            await interaction.response.send_message("الزرار ده لصاحب الرسالة. اكتب `سجل` عشان تفتح سجلك 🏺", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        view = HistoryView(self.db, self.owner, self.guild_id, self.account, guild=interaction.guild)
        payload = await view.render()
        await interaction.followup.send(**payload, view=view, ephemeral=True)
        view.edit_message = interaction.edit_original_response


class History(commands.Cog):
    """/transactions: سجل معاملات المحفظة والبنك لكل عضو (كسب وخسارة وسبب كل حركة والرصيد بعدها)."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self._last: dict[int, float] = {}
        self._re = re.compile(
            r"^[./!]?(?:معاملات(?:ي)?|سجل(?:ي)?|transactions)(?:\s+(بنك|البنك|bank))?$", re.IGNORECASE
        )

    @app_commands.command(name="transactions", description="سجل معاملات محفظتك والبنك: كسب وخسارة وسبب كل حركة")
    @app_commands.guild_only()
    @app_commands.describe(account="المحفظة ولا البنك", private="السجل يظهر ليك إنت بس")
    @app_commands.choices(account=[
        app_commands.Choice(name="👛 المحفظة", value="wallet"),
        app_commands.Choice(name="🏦 البنك", value="bank"),
    ])
    async def transactions(self, interaction: discord.Interaction, account: str = "wallet", private: bool = True) -> None:
        assert interaction.guild_id
        await interaction.response.defer(ephemeral=private)
        view = HistoryView(self.db, interaction.user, interaction.guild_id, account, guild=interaction.guild)
        payload = await view.render()
        await interaction.followup.send(**payload, view=view, ephemeral=private)
        view.edit_message = interaction.edit_original_response

    # ───── اختصار الشات: سجل / معاملات / سجل البنك ─────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        text = message.content.strip()
        if not text or len(text) > 30:
            return
        m = self._re.match(text)
        if not m:
            return
        t = time.monotonic()
        if t - self._last.get(message.author.id, 0.0) < 4:
            return
        self._last[message.author.id] = t
        if len(self._last) > 5000:
            self._last = {k: v for k, v in self._last.items() if t - v < 4}
        view = OpenHistoryView(self.db, message.author, message.guild.id, "bank" if m.group(1) else "wallet")
        try:
            await message.reply(
                f"📒 سجل معاملات {'البنك' if m.group(1) else 'المحفظة'} بيظهرلك إنت بس 👇",
                view=view, mention_author=False, delete_after=60,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.warning("Failed to send history shortcut reply")

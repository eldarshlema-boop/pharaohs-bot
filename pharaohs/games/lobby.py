"""لوبي الألعاب الجماعية وتحليل الرهان."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import random
import re
import time
from decimal import Decimal, InvalidOperation

import discord

from pharaohs.config.games import (
    GROUP_GAMES,
    GROUP_LOBBY_SECONDS,
    GROUP_MAX_PLAYERS,
    GROUP_MIN_PLAYERS,
    GROUP_TAX,
    TYPING_PHRASES,
)
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.cogs.group_games import GroupGames


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٬،", "0123456789,,")


def parse_bet(raw: str) -> int | None:
    raw = raw.strip().lower()
    if raw in ("كله", "الكل", "all"):
        return -1   # علامة "كل الرصيد"
    raw = raw.translate(_ARABIC_DIGITS).replace(",", "").replace("٫", ".")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([kmك]?)", raw)   # 100 • 1k • 2.5k • 1m (والحرف ك بالعربي = k)
    if not m:
        return None
    num, unit = m.groups()
    if not unit and "." in num:
        return None   # كسور من غير k/m مش مقبولة
    try:
        value = Decimal(num) * {"": 1, "k": 1_000, "ك": 1_000, "m": 1_000_000}[unit]
    except InvalidOperation:
        return None
    return int(value) if value == value.to_integral_value() else None


# ═════════════════════════════ الألعاب الجماعية ═════════════════════════════
def _typing_question() -> tuple[str, str]:
    """سؤال لعبة .اسرع: كلمة تتكتب أو مسألة حسابية. بيرجّع (نص السؤال, الإجابة)."""
    if random.random() < 0.5:
        phrase = random.choice(TYPING_PHRASES)
        return f"✍️ اكتب الكلمة دي بسرعة:\n## {phrase}", phrase
    a, b = random.randint(3, 12), random.randint(3, 12)
    op = random.choice(["+", "-", "×"])
    if op == "-" and a < b:
        a, b = b, a
    ans = a + b if op == "+" else (a - b if op == "-" else a * b)
    return f"🧮 احسب بسرعة:\n## {a} {op} {b} = ؟", str(ans)


class GroupLobbyView(discord.ui.View):
    """غرفة الانتظار: اللاعبين بيدخلوا بالزر، والرهان بيتخصم أول ما يدخلوا."""

    def __init__(self, cog: "GroupGames", host: discord.Member, game_key: str, bet: int) -> None:
        self.game = GROUP_GAMES[game_key]
        self.lobby_seconds = int(self.game.get("lobby_seconds", GROUP_LOBBY_SECONDS))
        super().__init__(timeout=self.lobby_seconds)
        self.cog = cog
        self.host = host
        self.guild_id = host.guild.id
        self.game_key = game_key
        self.bet = bet
        self.players: dict[int, discord.Member] = {host.id: host}
        self.lock = asyncio.Lock()
        self.closed = False
        self.cancelled = False
        self.paid_out = False
        self.message: discord.Message | None = None
        self.deadline = int(time.time()) + self.lobby_seconds

    @property
    def min_players(self) -> int:
        return int(self.game.get("min", GROUP_MIN_PLAYERS))

    @property
    def max_players(self) -> int:
        return int(self.game.get("max", GROUP_MAX_PLAYERS))

    def pot(self) -> int:
        return self.bet * len(self.players)

    def prize(self) -> int:
        pot = self.pot()
        return pot - int(pot * GROUP_TAX)

    def embed(self) -> discord.Embed:
        names = "\n".join(f"`{i}.` {m.mention}" for i, m in enumerate(self.players.values(), 1))
        money_lines = (
            f"💰 الرهان: **{money(self.bet)}** على كل لاعب\n"
            f"🏆 الجايزة دلوقتي: **{money(self.prize())}** (بعد ضريبة {int(GROUP_TAX * 100)}%)\n"
            if self.bet > 0 else "🎁 لعبة مجانية (من غير رهان)\n"
        )
        desc = (
            f"{self.game['desc']}\n\n"
            f"{money_lines}"
            f"👥 اللاعبين ({len(self.players)}/{self.max_players}):\n{names}\n\n"
            f"⏳ التسجيل بينتهي <t:{self.deadline}:R>\n"
            f"صاحب الغرفة {self.host.mention} يقدر يبدأ بزر **ابدأ** (لازم {self.min_players} لاعبين على الأقل)."
        )
        return make_embed(self.game["title"], desc)

    @discord.ui.button(label="انضم", emoji="✋", style=discord.ButtonStyle.success)
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        async with self.lock:
            uid = interaction.user.id
            if self.closed:
                await interaction.response.send_message("التسجيل اتقفل 😅", ephemeral=True)
                return
            if uid in self.players:
                await interaction.response.send_message("إنت مسجل بالفعل ✅", ephemeral=True)
                return
            if len(self.players) >= self.max_players:
                await interaction.response.send_message("الغرفة اتملت 😅", ephemeral=True)
                return
            key = (self.guild_id, uid)
            if key in self.cog.busy_users:
                await interaction.response.send_message("إنت في لعبة تانية شغالة دلوقتي 🎮", ephemeral=True)
                return
            await self.cog.db.get_member(self.guild_id, uid)
            if self.bet > 0 and not await self.cog.db.debit(self.guild_id, uid, self.bet, reason="group_bet"):
                await interaction.response.send_message("رصيدك مش كفاية للرهان ده 😅", ephemeral=True)
                return
            self.cog.busy_users.add(key)
            self.players[uid] = interaction.user  # type: ignore[assignment]
            full = len(self.players) >= self.max_players
            if full:
                self.closed = True
            await interaction.response.edit_message(embed=self.embed(), view=self)
        if full:
            self.stop()

    @discord.ui.button(label="انسحب", emoji="🚪", style=discord.ButtonStyle.secondary)
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        async with self.lock:
            uid = interaction.user.id
            if self.closed or uid not in self.players:
                await interaction.response.send_message("مش مسجل في الغرفة دي.", ephemeral=True)
                return
            if uid == self.host.id:   # صاحب الغرفة لو انسحب الغرفة بتتلغي
                self.cancelled = True
                self.closed = True
                await interaction.response.defer()
                self.stop()
                return
            del self.players[uid]
            if self.bet > 0:
                await self.cog.db.credit(self.guild_id, uid, self.bet, reason="group_refund")
            self.cog.busy_users.discard((self.guild_id, uid))
            await interaction.response.edit_message(embed=self.embed(), view=self)

    @discord.ui.button(label="ابدأ", emoji="▶️", style=discord.ButtonStyle.primary)
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        async with self.lock:
            if interaction.user.id != self.host.id:
                await interaction.response.send_message("بس صاحب الغرفة يقدر يبدأ.", ephemeral=True)
                return
            if self.closed:
                return
            if len(self.players) < self.min_players:
                await interaction.response.send_message(
                    f"لازم {self.min_players} لاعبين على الأقل 👥", ephemeral=True
                )
                return
            self.closed = True
            await interaction.response.defer()
        self.stop()

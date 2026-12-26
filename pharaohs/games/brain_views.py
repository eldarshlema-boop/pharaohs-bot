"""أزرار ونوافذ ألعاب العقل الفردية (سلوتس، بلاك جاك، روليت، عملة، هاي-لو، صاروخ)."""
from __future__ import annotations

import asyncio
import random

import discord

from pharaohs.cards.game_scene import _fmt_coins
from pharaohs.config.games import (
    BJ_SECONDS,
    HILO_SECONDS,
    ROULETTE_GUESS_SECONDS,
    SLOTS_ANSWER_SECONDS,
    SLOTS_ROUNDS,
)
from pharaohs.games.duel import SLOT_SYMBOLS
from pharaohs.games.lobby import _ARABIC_DIGITS
from pharaohs.utils.embeds import make_embed


class TriviaButton(discord.ui.Button):
    def __init__(self, idx: int, label: str) -> None:
        super().__init__(label=label[:80], style=discord.ButtonStyle.secondary, row=idx // 2)
        self.idx = idx

    async def callback(self, interaction: discord.Interaction) -> None:
        await self.view.pick(interaction, self.idx)  # type: ignore[union-attr]


class TriviaView(discord.ui.View):
    """4 أزرار إجابات: أول واحد يضغط الصح ياخد النقطة، والغلط بيتقفل عليه الجولة دي."""

    def __init__(self, players: set[int], options: list[str], correct: int) -> None:
        super().__init__(timeout=None)
        self.players, self.options, self.correct = players, options, correct
        self.winner_id: int | None = None
        self.locked: set[int] = set()
        self.done = asyncio.Event()
        for i, opt in enumerate(options):
            self.add_item(TriviaButton(i, opt))

    async def pick(self, interaction: discord.Interaction, idx: int) -> None:
        uid = interaction.user.id
        if uid not in self.players:
            await interaction.response.send_message("إنت مش مسجل في اللعبة دي 😅", ephemeral=True)
        elif self.done.is_set():
            await interaction.response.send_message("الجولة خلصت ⌛", ephemeral=True)
        elif uid in self.locked:
            await interaction.response.send_message("إنت جاوبت بالفعل في الجولة دي.", ephemeral=True)
        elif idx == self.correct:
            self.winner_id = uid
            self.done.set()
            await interaction.response.defer()
        else:
            self.locked.add(uid)
            await interaction.response.send_message("❌ إجابة غلط، اتقفلت عليك الجولة دي.", ephemeral=True)
            if len(self.locked) >= len(self.players):
                self.done.set()

    def reveal(self) -> None:
        for child in self.children:
            child.disabled = True  # type: ignore[union-attr]
            if isinstance(child, TriviaButton) and child.idx == self.correct:
                child.style = discord.ButtonStyle.success


# ═════════════════════════════ ألعاب المهارة الفردية (بديل الحظ) ═════════════════════════════
def make_math_question() -> tuple[str, str]:
    """مسألة حسابية متوسطة. بترجّع (التعبير, الإجابة كنص)."""
    kind = random.choice(("mul_add", "mul_sub", "add_mul", "paren"))
    if kind == "mul_add":
        a, b, c = random.randint(6, 19), random.randint(3, 12), random.randint(5, 60)
        return f"{a} × {b} + {c}", str(a * b + c)
    if kind == "mul_sub":
        a, b = random.randint(6, 19), random.randint(3, 12)
        c = random.randint(5, min(60, a * b - 1))
        return f"{a} × {b} - {c}", str(a * b - c)
    if kind == "add_mul":
        a, b, c = random.randint(10, 90), random.randint(3, 12), random.randint(3, 9)
        return f"{a} + {b} × {c}", str(a + b * c)
    a, b, c = random.randint(5, 30), random.randint(5, 30), random.randint(2, 9)
    return f"({a} + {b}) × {c}", str((a + b) * c)


def make_choice_options(answer: int) -> list[int]:
    """4 اختيارات (الصح + 3 قريبين منه) بترتيب عشوائي."""
    options = {answer}
    while len(options) < 4:
        cand = answer + random.choice([-20, -10, -5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 10, 20])
        if cand > 0:
            options.add(cand)
    shuffled = list(options)
    random.shuffle(shuffled)
    return shuffled


BJ_VALUES = {"A": 11, "J": 10, "Q": 10, "K": 10}


def bj_card_value(rank: str) -> int:
    return BJ_VALUES.get(rank) or int(rank)


def best_card_subset(values: list[int], limit: int = 21) -> tuple[int, tuple[int, ...]]:
    """أكبر مجموع ممكن من مجموعة أوراق من غير ما يعدّي limit، ومعاه الأوراق (أماكنها)."""
    reach: dict[int, tuple[int, ...]] = {0: ()}
    for i, v in enumerate(values):
        for total, idx in list(reach.items()):
            nt = total + v
            if nt <= limit and nt not in reach:
                reach[nt] = idx + (i,)
    best = max(reach)
    return best, reach[best]


class _SlotsMemoryView(discord.ui.View):
    """سلوتس الذاكرة: اضغط الرموز بنفس الترتيب اللي اتعرض."""

    def __init__(self, player: discord.abc.User, seq: list[str], rnd: int) -> None:
        super().__init__(timeout=SLOTS_ANSWER_SECONDS)
        self.player = player
        self.seq = seq
        self.rnd = rnd
        self.progress = 0
        self.done = False
        for sym in SLOT_SYMBOLS:
            btn = discord.ui.Button(emoji=sym, style=discord.ButtonStyle.secondary)
            btn.callback = self._make_callback(sym)  # type: ignore[assignment]
            self.add_item(btn)

    def embed(self) -> discord.Embed:
        bar = "✅" * self.progress + "⬜" * (len(self.seq) - self.progress)
        return make_embed(
            f"🎰 الجولة {self.rnd}/{SLOTS_ROUNDS}",
            f"{self.player.mention} اضغط الرموز بنفس الترتيب اللي حفظته:\n## {bar}\n⏱️ {SLOTS_ANSWER_SECONDS} ثانية",
        )

    def _make_callback(self, sym: str):
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.player.id:
                await interaction.response.send_message("اللعبة دي مش بتاعتك 😅", ephemeral=True)
                return
            if sym == self.seq[self.progress]:
                self.progress += 1
                if self.progress == len(self.seq):
                    self.done = True
                    await interaction.response.defer()
                    self.stop()
                else:
                    await interaction.response.edit_message(embed=self.embed(), view=self)
            else:
                await interaction.response.defer()
                self.stop()
        return callback


class _RouletteModal(discord.ui.Modal):
    def __init__(self, parent: "_RouletteGuessView") -> None:
        super().__init__(title="خمّن الرقم (0 - 36)")
        self.parent = parent
        self.number = discord.ui.TextInput(label="رقمك", placeholder="من 0 لـ 36", min_length=1, max_length=2)
        self.add_item(self.number)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        raw = self.number.value.translate(_ARABIC_DIGITS).strip()
        if not (raw.isascii() and raw.isdigit()) or not 0 <= int(raw) <= 36:
            await interaction.response.send_message("اكتب رقم من 0 لـ 36 بس 🙂", ephemeral=True)
            return
        await interaction.response.defer()
        if self.parent.guess is None:
            self.parent.guess = int(raw)
            self.parent.stop()


class _RouletteGuessView(discord.ui.View):
    def __init__(self, player: discord.abc.User) -> None:
        super().__init__(timeout=ROULETTE_GUESS_SECONDS)
        self.player = player
        self.guess: int | None = None

    @discord.ui.button(label="خمّن الرقم", emoji="🎯", style=discord.ButtonStyle.primary)
    async def guess_btn(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message("اللعبة دي مش بتاعتك 😅", ephemeral=True)
            return
        await interaction.response.send_modal(_RouletteModal(self))


class _BJPuzzleView(discord.ui.View):
    """بلاك جاك المهارة: اختار الأوراق اللي مجموعها أقرب لـ 21 من غير ما تعدّيه."""

    def __init__(self, player: discord.abc.User, cards: list[tuple[str, str]]) -> None:
        super().__init__(timeout=BJ_SECONDS)
        self.player = player
        self.cards = cards
        self.values = [bj_card_value(r) for r, _ in cards]
        self.selected: set[int] = set()
        self.card_buttons: list[discord.ui.Button] = []
        for i, (rank, suit) in enumerate(cards):
            btn = discord.ui.Button(label=f"{rank}{suit}", style=discord.ButtonStyle.secondary, row=i // 4)
            btn.callback = self._make_toggle(i)  # type: ignore[assignment]
            self.card_buttons.append(btn)
            self.add_item(btn)
        confirm = discord.ui.Button(
            label="تأكيد", emoji="✅", style=discord.ButtonStyle.primary, row=(len(cards) - 1) // 4
        )
        confirm.callback = self._confirm  # type: ignore[assignment]
        self.add_item(confirm)

    def total(self) -> int:
        return sum(self.values[i] for i in self.selected)

    def embed(self) -> discord.Embed:
        total = self.total()
        warn = "  💥 عدّيت 21!" if total > 21 else ""
        return make_embed(
            "🃏 بلاك جاك المهارة",
            f"{self.player.mention} اختار الأوراق اللي مجموعها **أقرب ما يمكن لـ 21** من غير ما تعدّيه.\n"
            f"(A = 11 • J/Q/K = 10 • والباقي بقيمته)\n\n"
            f"مجموعك: **{total}** / 21{warn}\n"
            f"⏱️ {BJ_SECONDS} ثانية — دوس **تأكيد** لما تخلص.",
        )

    def _make_toggle(self, i: int):
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.player.id:
                await interaction.response.send_message("اللعبة دي مش بتاعتك 😅", ephemeral=True)
                return
            self.selected ^= {i}
            self.card_buttons[i].style = (
                discord.ButtonStyle.success if i in self.selected else discord.ButtonStyle.secondary
            )
            await interaction.response.edit_message(embed=self.embed(), view=self)
        return callback

    async def _confirm(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message("اللعبة دي مش بتاعتك 😅", ephemeral=True)
            return
        await interaction.response.defer()
        self.stop()


class _CoinView(discord.ui.View):
    """رمي العملة: اختار صورة ولا كتابة."""

    def __init__(self, player: discord.abc.User) -> None:
        super().__init__(timeout=20)
        self.player = player
        self.choice: str | None = None
        for key, label, emoji in (("heads", "صورة", "🪙"), ("tails", "كتابة", "📜")):
            btn = discord.ui.Button(label=label, emoji=emoji, style=discord.ButtonStyle.primary)
            btn.callback = self._make(key)  # type: ignore[assignment]
            self.add_item(btn)

    def _make(self, key: str):
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.player.id:
                await interaction.response.send_message("اللعبة دي مش بتاعتك 😅", ephemeral=True)
                return
            await interaction.response.defer()
            if self.choice is None:
                self.choice = key
                self.stop()
        return callback


class _HiLoView(discord.ui.View):
    """أعلى أو أقل: الورقة الجاية أعلى ولا أقل؟ أو اسحب مكسبك."""

    def __init__(self, player: discord.abc.User, cur: int, can_cash: bool) -> None:
        super().__init__(timeout=HILO_SECONDS)
        self.player = player
        self.action: str | None = None
        for key, label, emoji, style, off in (
            ("up", "أعلى", "⬆️", discord.ButtonStyle.success, cur >= 12),
            ("down", "أقل", "⬇️", discord.ButtonStyle.danger, cur <= 0),
            ("cash", "اسحب", "💰", discord.ButtonStyle.primary, not can_cash),
        ):
            btn = discord.ui.Button(label=label, emoji=emoji, style=style, disabled=off)
            btn.callback = self._make(key)  # type: ignore[assignment]
            self.add_item(btn)

    def _make(self, key: str):
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.player.id:
                await interaction.response.send_message("اللعبة دي مش بتاعتك 😅", ephemeral=True)
                return
            await interaction.response.defer()
            if self.action is None:
                self.action = key
                self.stop()
        return callback


class _CrashView(discord.ui.View):
    """الصاروخ: دوس سحب قبل ما ينفجر. الزرار بيعرض المبلغ اللي هتاخده لو سحبت دلوقتي."""

    def __init__(self, player: discord.abc.User, bet: int = 0) -> None:
        super().__init__(timeout=120)
        self.player = player
        self.bet = bet
        self.current = 1.0
        self.cashed: float | None = None
        self.event = asyncio.Event()
        self.btn = discord.ui.Button(label=f"سحب {_fmt_coins(bet)}", emoji="💰", style=discord.ButtonStyle.success)
        self.btn.callback = self._cash  # type: ignore[assignment]
        self.add_item(self.btn)

    def sync(self, m: float) -> None:
        self.btn.label = f"سحب {_fmt_coins(int(self.bet * m))}"

    async def _cash(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message("اللعبة دي مش بتاعتك 😅", ephemeral=True)
            return
        if self.current <= 1.0:
            await interaction.response.send_message("لسه الصاروخ مطلعش، ثانية 😄", ephemeral=True)
            return
        await interaction.response.defer()
        if self.cashed is None:
            self.cashed = self.current
            self.event.set()

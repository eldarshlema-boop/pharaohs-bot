"""منطق التحديات بين عضوين (حجر ورقة مقص، سباق، ذاكرة، أسئلة)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import random
import time

import discord

from pharaohs.cards.base import clean_name
from pharaohs.cards.game_scene import _GOUT, _fmt_coins
from pharaohs.config.games import DUEL_TAX
from pharaohs.games.card_io import edit_with_game_card
from pharaohs.games.content import clean_number
from pharaohs.logsetup import log
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.cogs.games import Games


# ═════════════════════════════ الألعاب ═════════════════════════════
LOSE_COLOR = 0xC0392B


PUSH_COLOR = 0x95A5A6


SLOT_SYMBOLS: dict[str, tuple[int, int]] = {   # الرمز: (الوزن, مضاعف الـ3 المتشابهين)
    "🍒": (40, 3),
    "🍋": (30, 4),
    "🔔": (18, 8),
    "💎": (8, 20),
    "👑": (4, 50),
}


SLOT_PAIR_MULT = 1   # رمزين متشابهين = ترجّع الرهان


RED_NUMBERS = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


CARD_RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


CARD_SUITS = ["♠️", "♥️", "♦️", "♣️"]


# ═════════════════════════ ⚔️ التحدي: اختيار نوع اللعبة + المباراة ═════════════════════════
DUEL_GAMES: dict[str, tuple[str, str, str]] = {   # المفتاح: (إيموجي, الاسم, الشرح)
    "rps": ("✂️", "حجر ورقة مقص", "كل واحد يختار سرًا، والأقوى ياخد الجولة."),
    "race": ("⚡", "سباق سرعة", "لما الزرار يتفتح، أول واحد يدوس ياخد الجولة."),
    "memory": ("🧠", "ذاكرة الأرقام", "احفظ الأرقام اللي بتظهر لثواني واكتبها صح، وأسرع واحد يكتبها ياخد الجولة."),
    "quiz": ("🧠", "سؤال سريع", "مسألة حسابية بـ4 اختيارات، أول واحد يجاوب صح ياخد الجولة (والغلط بيتقفل)."),
}


DUEL_WIN_ROUNDS = 2          # أول واحد يكسب العدد ده من الجولات يفوز (2 = best of 3)


DUEL_MAX_ROUNDS = 7          # أقصى عدد جولات (التعادل بيعيد الجولة) — لو خلصوا من غير فايز الرهان بيترد


DUEL_ROUND_TIMEOUT = 30      # ثواني للجولة الواحدة


RPS_CHOICES = {"rock": ("🪨", "حجر"), "paper": ("📄", "ورقة"), "scissors": ("✂️", "مقص")}


RPS_BEATS = {"rock": "scissors", "scissors": "paper", "paper": "rock"}   # الأول بيكسب التاني


def _duel_pick(p1: discord.Member, p2: discord.Member, user: discord.abc.User) -> discord.Member:
    return p1 if user.id == p1.id else p2


def _duel_header(game: str, p1: discord.Member, p2: discord.Member, scores: dict[int, int], rnd: int) -> str:
    emoji, name, _ = DUEL_GAMES[game]
    return (
        f"{emoji} **{name}** • الجولة {rnd}\n"
        f"{p1.mention} **{scores[p1.id]}**  ⚔️  **{scores[p2.id]}** {p2.mention}\n\n"
    )


def _duel_make_question() -> tuple[str, int, list[int]]:
    op = random.choice(["+", "-", "×"])
    if op == "+":
        x, y = random.randint(15, 99), random.randint(15, 99)
        ans = x + y
    elif op == "-":
        x = random.randint(40, 150)
        y = random.randint(10, x - 10)
        ans = x - y
    else:
        x, y = random.randint(3, 15), random.randint(3, 15)
        ans = x * y
    options = {ans}
    while len(options) < 4:
        cand = ans + random.choice([-10, -5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 10])
        if cand > 0:
            options.add(cand)
    shuffled = list(options)
    random.shuffle(shuffled)
    return f"{x} {op} {y}", ans, shuffled


# ───── جولة حجر ورقة مقص ─────
class _RPSRoundView(discord.ui.View):
    def __init__(self, p1: discord.Member, p2: discord.Member) -> None:
        super().__init__(timeout=DUEL_ROUND_TIMEOUT)
        self.players = {p1.id, p2.id}
        self.picks: dict[int, str] = {}
        for key, (emoji, name) in RPS_CHOICES.items():
            btn = discord.ui.Button(label=name, emoji=emoji, style=discord.ButtonStyle.secondary)
            btn.callback = self._make_callback(key)  # type: ignore[assignment]
            self.add_item(btn)

    def _make_callback(self, key: str):
        async def callback(interaction: discord.Interaction) -> None:
            uid = interaction.user.id
            if uid not in self.players:
                await interaction.response.send_message("التحدي ده مش ليك 😅", ephemeral=True)
                return
            if uid in self.picks:
                await interaction.response.send_message("إنت اخترت قبل كده 😉", ephemeral=True)
                return
            self.picks[uid] = key
            emoji, name = RPS_CHOICES[key]
            await interaction.response.send_message(f"اخترت {emoji} **{name}** ✅ (سري)", ephemeral=True)
            if len(self.picks) == 2:
                self.stop()
        return callback


async def _duel_round_rps(msg: discord.Message, p1: discord.Member, p2: discord.Member, header: str):
    view = _RPSRoundView(p1, p2)
    await msg.edit(
        content=None,
        embed=make_embed("⚔️ التحدي", header + f"اختار حركتك دلوقتي — اختيارك سري 🤫\n(عندكم {DUEL_ROUND_TIMEOUT} ثانية)"),
        view=view,
    )
    await view.wait()
    a, b = view.picks.get(p1.id), view.picks.get(p2.id)

    def lab(k: str) -> str:
        e, n = RPS_CHOICES[k]
        return f"{e} {n}"

    if a and b:
        if a == b:
            return None, f"{p1.mention} {lab(a)}  🤝  {lab(b)} {p2.mention}\nتعادل! الجولة بتتعاد."
        w = p1 if RPS_BEATS[a] == b else p2
        return w, f"{p1.mention} {lab(a)}  ⚔️  {lab(b)} {p2.mention}\n🏆 {w.mention} كسب الجولة."
    if a or b:
        w, l = (p1, p2) if a else (p2, p1)
        return w, f"⏰ {l.mention} ما اختارش في الوقت — الجولة لـ {w.mention}."
    return None, "⏰ محدش اختار في الوقت — الجولة اتلغت."


# ───── جولة سباق السرعة ─────
class _RaceRoundView(discord.ui.View):
    def __init__(self, p1: discord.Member, p2: discord.Member) -> None:
        super().__init__(timeout=DUEL_ROUND_TIMEOUT)
        self.players = {p1.id, p2.id}
        self.armed = False
        self.winner: discord.abc.User | None = None
        self.btn = discord.ui.Button(label="استنى...", emoji="🛑", style=discord.ButtonStyle.danger, disabled=True)
        self.btn.callback = self._press  # type: ignore[assignment]
        self.add_item(self.btn)

    async def _press(self, interaction: discord.Interaction) -> None:
        if interaction.user.id not in self.players:
            await interaction.response.send_message("التحدي ده مش ليك 😅", ephemeral=True)
            return
        if not self.armed or self.winner is not None:
            await interaction.response.defer()
            return
        self.winner = interaction.user
        await interaction.response.defer()
        self.stop()


async def _duel_round_race(msg: discord.Message, p1: discord.Member, p2: discord.Member, header: str):
    view = _RaceRoundView(p1, p2)
    await msg.edit(
        content=None,
        embed=make_embed("⚔️ التحدي", header + "جهّز صباعك... الزرار هيتفتح في أي لحظة! ⚡"),
        view=view,
    )
    await asyncio.sleep(random.uniform(2.0, 6.0))
    view.armed = True
    view.btn.disabled = False
    view.btn.label = "اضغط دلوقتي!"
    view.btn.emoji = "⚡"
    view.btn.style = discord.ButtonStyle.success
    await msg.edit(view=view)
    await view.wait()
    if view.winner is None:
        return None, "⏰ محدش دوس في الوقت — الجولة اتلغت."
    w = _duel_pick(p1, p2, view.winner)
    return w, f"⚡ {w.mention} كان الأسرع وكسب الجولة!"


# ───── جولة ذاكرة الأرقام ─────
class _MemoryModal(discord.ui.Modal):
    def __init__(self, parent: "_MemoryRoundView") -> None:
        super().__init__(title="اكتب الأرقام بالترتيب")
        self.parent = parent
        self.number = discord.ui.TextInput(label="الأرقام", placeholder="من غير مسافات", min_length=1, max_length=12)
        self.add_item(self.number)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        uid = interaction.user.id
        if uid in self.parent.answers:
            await interaction.response.send_message("إنت جاوبت قبل كده 😉", ephemeral=True)
            return
        raw = clean_number(self.number.value)
        self.parent.answers[uid] = (raw, time.monotonic())
        await interaction.response.send_message("اتسجلت إجابتك ✅ (سري)", ephemeral=True)
        if len(self.parent.answers) == 2:
            self.parent.stop()


class _MemoryRoundView(discord.ui.View):
    def __init__(self, p1: discord.Member, p2: discord.Member) -> None:
        super().__init__(timeout=DUEL_ROUND_TIMEOUT)
        self.players = {p1.id, p2.id}
        self.answers: dict[int, tuple[str, float]] = {}

    @discord.ui.button(label="اكتب الأرقام", emoji="✍️", style=discord.ButtonStyle.primary)
    async def write(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id not in self.players:
            await interaction.response.send_message("التحدي ده مش ليك 😅", ephemeral=True)
            return
        if interaction.user.id in self.answers:
            await interaction.response.send_message("إنت جاوبت قبل كده 😉", ephemeral=True)
            return
        await interaction.response.send_modal(_MemoryModal(self))


async def _duel_round_memory(msg: discord.Message, p1: discord.Member, p2: discord.Member, header: str):
    seq = "".join(random.choices("123456789", k=6))
    await msg.edit(
        content=None,
        embed=make_embed("⚔️ التحدي", header + f"احفظ الأرقام دي:\n# `{' '.join(seq)}`"),
        view=None,
    )
    await asyncio.sleep(3.0)
    view = _MemoryRoundView(p1, p2)
    await msg.edit(
        embed=make_embed("⚔️ التحدي", header + f"دوس **اكتب الأرقام** واكتبها بالترتيب — أسرع واحد صح يكسب! ✍️\n(عندكم {DUEL_ROUND_TIMEOUT} ثانية)"),
        view=view,
    )
    await view.wait()
    ok = {uid: t for uid, (raw, t) in view.answers.items() if raw == seq}
    base = f"الأرقام كانت `{seq}`\n"
    if p1.id in ok and p2.id in ok:
        w = p1 if ok[p1.id] <= ok[p2.id] else p2
        return w, base + f"الاتنين كتبوها صح، بس {w.mention} كان أسرع 🏆"
    if p1.id in ok or p2.id in ok:
        w = p1 if p1.id in ok else p2
        return w, base + f"🏆 {w.mention} كتبها صح وكسب الجولة."
    return None, base + "محدش كتبها صح — الجولة بتتعاد."


# ───── جولة السؤال السريع ─────
class _QuizRoundView(discord.ui.View):
    def __init__(self, p1: discord.Member, p2: discord.Member, answer: int, options: list[int]) -> None:
        super().__init__(timeout=DUEL_ROUND_TIMEOUT)
        self.players = {p1.id, p2.id}
        self.answer = answer
        self.locked: set[int] = set()
        self.winner: discord.abc.User | None = None
        for opt in options:
            btn = discord.ui.Button(label=str(opt), style=discord.ButtonStyle.secondary)
            btn.callback = self._make_callback(opt)  # type: ignore[assignment]
            self.add_item(btn)

    def _make_callback(self, opt: int):
        async def callback(interaction: discord.Interaction) -> None:
            uid = interaction.user.id
            if uid not in self.players:
                await interaction.response.send_message("التحدي ده مش ليك 😅", ephemeral=True)
                return
            if uid in self.locked:
                await interaction.response.send_message("إنت غلطت واتقفلت في السؤال ده 🔒", ephemeral=True)
                return
            if self.winner is not None:
                await interaction.response.defer()
                return
            if opt == self.answer:
                self.winner = interaction.user
                await interaction.response.defer()
                self.stop()
                return
            self.locked.add(uid)
            await interaction.response.send_message("❌ غلط! اتقفلت في السؤال ده.", ephemeral=True)
            if len(self.locked) == 2:
                self.stop()
        return callback


async def _duel_round_quiz(msg: discord.Message, p1: discord.Member, p2: discord.Member, header: str):
    question, answer, options = _duel_make_question()
    view = _QuizRoundView(p1, p2, answer, options)
    await msg.edit(
        content=None,
        embed=make_embed("⚔️ التحدي", header + f"🧠 احسبها بسرعة:\n## `{question} = ؟`\nأول واحد يدوس الإجابة الصح ياخد الجولة (الغلط بيتقفل)."),
        view=view,
    )
    await view.wait()
    if view.winner is not None:
        w = _duel_pick(p1, p2, view.winner)
        return w, f"🧠 `{question} = {answer}`\n🏆 {w.mention} جاوب صح وكسب الجولة."
    if len(view.locked) == 2:
        return None, f"🧠 `{question} = {answer}`\nالاتنين غلطوا — الجولة بتتعاد."
    return None, f"⏰ محدش جاوب في الوقت — الإجابة كانت **{answer}**."


_DUEL_ROUNDS = {
    "rps": _duel_round_rps,
    "race": _duel_round_race,
    "memory": _duel_round_memory,
    "quiz": _duel_round_quiz,
}


async def run_duel_match(
    cog: "Games", msg: discord.Message, gid: int,
    p1: discord.Member, p2: discord.Member, bet: int, game: str,
) -> None:
    """بيشغّل المباراة (best of 3) ويصرف الجايزة. الرهان اتخصم من الاتنين قبل ما الدالة دي تتندهي."""
    db = cog.db
    scores = {p1.id: 0, p2.id: 0}
    paid: set[int] = set()
    settled = False
    try:
        runner = _DUEL_ROUNDS[game]
        played = 0
        while max(scores.values()) < DUEL_WIN_ROUNDS and played < DUEL_MAX_ROUNDS:
            played += 1
            header = _duel_header(game, p1, p2, scores, played)
            winner, text = await runner(msg, p1, p2, header)
            if winner is not None:
                scores[winner.id] += 1
            if max(scores.values()) >= DUEL_WIN_ROUNDS:
                round_text = text
                break
            round_text = text
            await msg.edit(
                embed=make_embed(
                    "⚔️ التحدي",
                    _duel_header(game, p1, p2, scores, played) + text + "\n\n⏳ الجولة الجاية بعد ثواني...",
                ),
                view=None,
            )
            await asyncio.sleep(3)
        else:
            round_text = ""

        emoji, name, _ = DUEL_GAMES[game]
        score_line = f"{p1.mention} **{scores[p1.id]}**  ⚔️  **{scores[p2.id]}** {p2.mention}"
        if scores[p1.id] == scores[p2.id]:
            for p in (p1, p2):
                await db.credit(gid, p.id, bet, reason="duel_refund")
                paid.add(p.id)
            settled = True
            final = make_embed(
                "⚔️ التحدي انتهى بالتعادل",
                f"{emoji} **{name}**\n{score_line}\n\n{round_text}\n\n🤝 محدش كسب — الرهان اتردّ للاتنين.",
                PUSH_COLOR,
            )
            duel_card = {
                "game": "duel", "title": f"تحدي {name}", "outcome": "push", "headline": "تعادل",
                "detail": f"{clean_name(p1.display_name)} ضد {clean_name(p2.display_name)}", "name": p1.display_name,
                "badge": f"{scores[p1.id]} - {scores[p2.id]}",
                "stats": [("الرهان", _fmt_coins(bet), "coin"), ("النتيجة", f"{scores[p1.id]} - {scores[p2.id]}", "users")],
            }
            duel_member = p1
        else:
            winner = p1 if scores[p1.id] > scores[p2.id] else p2
            loser = p2 if winner is p1 else p1
            pot = bet * 2
            prize = pot - int(pot * DUEL_TAX)
            await db.credit(gid, winner.id, prize, reason="duel_win")
            await db.credit_treasury(gid, pot - prize, reason="tax", note="duel")
            paid.add(winner.id)
            settled = True
            final = make_embed(
                "⚔️ نتيجة التحدي",
                f"{emoji} **{name}**\n{score_line}\n\n{round_text}\n\n"
                f"🏆 الفايز: {winner.mention}\n💔 الخسران: {loser.mention}\n\n"
                f"الجايزة: **{money(prize)}** (بعد ضريبة {int(DUEL_TAX * 100)}%)",
            )
            duel_card = {
                "game": "duel", "title": f"تحدي {name}", "outcome": "win", "headline": "فاز بالتحدي!",
                "detail": f"{clean_name(winner.display_name)} ضد {clean_name(loser.display_name)}",
                "name": winner.display_name, "badge": f"{scores[winner.id]} - {scores[loser.id]}",
                "stats": [
                    ("الجايزة", _fmt_coins(prize), "trophy", _GOUT["win"]["col"]),
                    ("النتيجة", f"{scores[winner.id]} - {scores[loser.id]}", "users"),
                ],
                "balance": (await db.get_member(gid, winner.id))["coins"],
            }
            duel_member = winner
        await edit_with_game_card(
            msg, duel_card, duel_member, fallback=final, content=f"{score_line}\n\n{round_text}".strip(),
        )
    except Exception:
        log.exception("Duel match failed")
        if not settled:   # أي حد ما خدش فلوسه يترد له رهانه
            for p in (p1, p2):
                if p.id not in paid:
                    try:
                        await db.credit(gid, p.id, bet, reason="duel_refund")
                    except Exception:
                        log.exception("Duel refund failed for %s", p.id)
        try:
            await msg.edit(
                content=None,
                embed=make_embed("⚔️ التحدي اتلغى", "حصلت مشكلة وقت اللعب، والرهان اتردّ.", LOSE_COLOR),
                view=None,
            )
        except discord.HTTPException:
            pass
    finally:
        cog.active_duels.discard(p1.id)
        cog.active_duels.discard(p2.id)


class DuelPickView(discord.ui.View):
    """المرحلة 1: اللي طلب التحدي يختار نوع اللعبة."""

    def __init__(self, cog: "Games", challenger: discord.Member, target: discord.Member, bet: int) -> None:
        super().__init__(timeout=60)
        self.cog = cog
        self.challenger = challenger
        self.target = target
        self.bet = bet
        self.done = False
        self.message: discord.Message | None = None
        for key, (emoji, name, _) in DUEL_GAMES.items():
            btn = discord.ui.Button(label=name, emoji=emoji, style=discord.ButtonStyle.primary)
            btn.callback = self._make_callback(key)  # type: ignore[assignment]
            self.add_item(btn)
        cancel = discord.ui.Button(label="إلغاء", emoji="✖️", style=discord.ButtonStyle.danger)
        cancel.callback = self._cancel  # type: ignore[assignment]
        self.add_item(cancel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.challenger.id:
            await interaction.response.send_message("بس اللي طلب التحدي يختار نوعه 😉", ephemeral=True)
            return False
        return True

    def _release(self) -> None:
        self.cog.active_duels.discard(self.challenger.id)
        self.cog.active_duels.discard(self.target.id)

    def _make_callback(self, key: str):
        async def callback(interaction: discord.Interaction) -> None:
            if self.done:
                await interaction.response.defer()
                return
            self.done = True
            self.stop()
            await interaction.response.defer()
            try:
                if self.message is not None:
                    await self.message.delete()
            except discord.HTTPException:
                pass
            view = DuelView(self.cog, self.challenger, self.target, self.bet, key)
            emoji, name, desc = DUEL_GAMES[key]
            embed = make_embed(
                "⚔️ تحدي!",
                f"{self.challenger.mention} بيتحداك يا {self.target.mention} في **{name}** {emoji}\n"
                f"على **{money(self.bet)}** لكل واحد.\n\n"
                f"{desc}\n"
                f"أول واحد يكسب **{DUEL_WIN_ROUNDS}** جولات يفوز.\n"
                f"الفايز ياخد الجايزة (بعد ضريبة {int(DUEL_TAX * 100)}%). عندك 60 ثانية.",
            )
            try:
                view.message = await interaction.channel.send(  # type: ignore[union-attr]
                    content=self.target.mention, embed=embed, view=view,
                    allowed_mentions=discord.AllowedMentions(users=[self.target]),
                )
            except Exception:
                self._release()
                raise
        return callback

    async def _cancel(self, interaction: discord.Interaction) -> None:
        if self.done:
            await interaction.response.defer()
            return
        self.done = True
        self.stop()
        self._release()
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        await interaction.response.edit_message(
            embed=make_embed("⚔️ التحدي اتلغى", f"{self.challenger.mention} لغى التحدي.", PUSH_COLOR), view=self
        )

    async def on_timeout(self) -> None:
        if self.done:
            return
        self.done = True
        self._release()
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        if self.message is not None:
            try:
                await self.message.edit(
                    embed=make_embed("⚔️ التحدي اتلغى", "الوقت خلص من غير ما يتم اختيار نوع التحدي.", PUSH_COLOR),
                    view=self,
                )
            except discord.HTTPException:
                pass


class DuelView(discord.ui.View):
    """المرحلة 2: المتحدَّى يقبل أو يرفض، وبعد القبول المباراة بتبدأ."""

    def __init__(self, cog: "Games", challenger: discord.Member, target: discord.Member, bet: int, game: str) -> None:
        super().__init__(timeout=60)
        self.cog = cog
        self.challenger = challenger
        self.target = target
        self.bet = bet
        self.game = game
        self.handled = False
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in (self.target.id, self.challenger.id):
            await interaction.response.send_message("التحدي ده مش ليك 😅", ephemeral=True)
            return False
        return True

    def _end(self) -> None:
        self.handled = True
        self.stop()
        self.cog.active_duels.discard(self.challenger.id)
        self.cog.active_duels.discard(self.target.id)
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]

    @discord.ui.button(label="قبول التحدي", emoji="⚔️", style=discord.ButtonStyle.success)
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id != self.target.id:
            await interaction.response.send_message("بس المتحدَّى يقدر يقبل.", ephemeral=True)
            return
        if self.handled:
            return
        self.handled = True   # يمنع الضغط المزدوج أثناء الخصم
        gid = interaction.guild_id
        assert gid
        db = self.cog.db
        if not await db.debit(gid, self.challenger.id, self.bet, reason="duel_bet"):
            self._end()
            await interaction.response.edit_message(
                embed=make_embed("⚔️ التحدي اتلغى", f"{self.challenger.mention} رصيده مش كفاية.", LOSE_COLOR), view=self
            )
            return
        if not await db.debit(gid, self.target.id, self.bet, reason="duel_bet"):
            await db.credit(gid, self.challenger.id, self.bet, reason="duel_refund")
            self._end()
            await interaction.response.edit_message(
                embed=make_embed("⚔️ التحدي اتلغى", f"{self.target.mention} رصيده مش كفاية.", LOSE_COLOR), view=self
            )
            return
        # الفلوس اتخصمت من الاتنين: من هنا لازم تتصرف (جايزة أو رد) — run_duel_match بتضمن ده
        self.stop()
        emoji, name, _ = DUEL_GAMES[self.game]
        try:
            await interaction.response.edit_message(
                content=None,
                embed=make_embed("⚔️ التحدي بدأ!", f"{emoji} **{name}**\nاستعدوا... الجولة الأولى بتبدأ دلوقتي!"),
                view=None,
            )
        except Exception:
            for p in (self.challenger, self.target):
                await db.credit(gid, p.id, self.bet, reason="duel_refund")
            self.cog.active_duels.discard(self.challenger.id)
            self.cog.active_duels.discard(self.target.id)
            raise
        await asyncio.sleep(2)
        await run_duel_match(
            self.cog, interaction.message, gid,  # type: ignore[arg-type]
            self.challenger, self.target, self.bet, self.game,
        )

    @discord.ui.button(label="رفض", emoji="✖️", style=discord.ButtonStyle.danger)
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.handled:
            return
        self._end()
        who = "رفض" if interaction.user.id == self.target.id else "سحب"
        await interaction.response.edit_message(
            embed=make_embed("⚔️ التحدي اتلغى", f"{interaction.user.mention} {who} التحدي.", PUSH_COLOR), view=self
        )

    async def on_timeout(self) -> None:
        if self.handled:
            return
        self._end()
        if self.message is not None:
            try:
                await self.message.edit(
                    embed=make_embed("⚔️ التحدي اتلغى", "الوقت خلص من غير رد.", PUSH_COLOR), view=self
                )
            except discord.HTTPException:
                pass

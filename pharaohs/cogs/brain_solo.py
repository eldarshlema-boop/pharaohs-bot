"""ألعاب العقل الفردية."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import random
import time

import discord
from discord.ext import commands

from pharaohs.cards.game_card import SOLO_GLYPH
from pharaohs.cards.game_scene import _GOUT, _fmt_coins, _signed
from pharaohs.config.games import (
    BJ_CARDS,
    BJ_PAYOUT_21,
    BJ_PAYOUT_BEST,
    BJ_PAYOUT_GAP,
    BLACKJACK_NAME,
    BRAIN_SOLO_COOLDOWN,
    BRAIN_SOLO_MAX,
    BRAIN_SOLO_MIN,
    COIN_NAME,
    COIN_PAYOUT,
    CRASH_GROWTH,
    CRASH_MAX,
    CRASH_NAME,
    CRASH_TICK,
    DAHLEEZ_DOORS,
    DAHLEEZ_NAME,
    DAHLEEZ_ROOMS,
    dahleez_mult,
    HILO_EDGE,
    HILO_MAX_MULT,
    HILO_MAX_ROUNDS,
    HILO_NAME,
    HILO_RANKS,
    HILO_SECONDS,
    MATH_NAME,
    MATH_PAYOUT,
    MATH_ROUNDS,
    MATH_SECONDS,
    MEMORY_NAME,
    MEM_ANSWER_SECONDS,
    MEM_SOLO_PAYOUT,
    MEM_SOLO_ROUNDS,
    RIDDLE_NAME,
    RIDDLE_SECONDS,
    RIDDLE_TRIES,
    ROULETTE_GUESS_SECONDS,
    ROULETTE_NAME,
    ROULETTE_PAYOUT,
    ROULETTE_TRIES,
    SEQUENCE_NAME,
    SEQ_PAYOUT,
    SEQ_ROUNDS,
    SEQ_SECONDS,
    SLOTS_NAME,
    SLOTS_PAYOUT,
    SLOTS_ROUNDS,
    split_game_text,
)
from pharaohs.games.brain_views import (
    _BJPuzzleView,
    _CoinView,
    _CrashView,
    _HiLoView,
    _RouletteGuessView,
    _SlotsMemoryView,
    best_card_subset,
    make_math_question,
)
from pharaohs.games.card_io import (
    card_first_line,
    dahleez_file,
    edit_dahleez_card,
    member_avatar,
    send_crash_card,
    send_game_card,
)
from pharaohs.games.dahleez import _DahleezView, dz_embed
from pharaohs.games.content import RIDDLES, clean_number, make_sequence, norm_ar
from pharaohs.games.crash import CRASH_MIN_AUTO, crash_bar, crash_color, parse_crash_auto
from pharaohs.games.duel import (
    CARD_RANKS,
    CARD_SUITS,
    LOSE_COLOR,
    PUSH_COLOR,
    RED_NUMBERS,
    SLOT_SYMBOLS,
)
from pharaohs.games.lobby import parse_bet
from pharaohs.logsetup import log
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import EMBED_OK, make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.cogs.group_games import GroupGames


class BrainSolo(commands.Cog):
    """ألعاب مهارة/ذكاء فردية بالرهان: .لغز .تتابع .حافظ .حساب .سلوتس .بلاك .روليت (من غير سلاش)."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.busy: set[tuple[int, int]] = set()
        self._last: dict[int, float] = {}
        self._cur_bet: dict[int, int] = {}          # رسالة اللعبة → الرهان الفعلي (بيستخدمه الصاروخ)
        self._crash_info: dict[int, dict] = {}      # نتيجة الصاروخ لحد ما الكارت يتبعت
        self._dz_info: dict[int, dict] = {}         # نتيجة الدهليز (رسالة اللعبة + الحالة) لحد ما الكارت النهائي يتبدّل

    def _cooling(self, user_id: int) -> bool:
        t = time.monotonic()
        if t - self._last.get(user_id, 0.0) < BRAIN_SOLO_COOLDOWN:
            return True
        self._last[user_id] = t
        if len(self._last) > 5000:
            self._last = {k: v for k, v in self._last.items() if t - v < BRAIN_SOLO_COOLDOWN}
        return False

    async def _err(self, message: discord.Message, text: str) -> None:
        try:
            await message.reply(text, mention_author=False, delete_after=10)
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        text, dotted = split_game_text(message.content.strip())
        if not text or len(text) > 60:
            return
        parts = text.split()
        handlers = {
            RIDDLE_NAME: self._riddle, SEQUENCE_NAME: self._sequence, MEMORY_NAME: self._memory,
            SLOTS_NAME: self._slots, BLACKJACK_NAME: self._blackjack, ROULETTE_NAME: self._roulette,
            MATH_NAME: self._math, COIN_NAME: self._coin, HILO_NAME: self._hilo, CRASH_NAME: self._crash,
            DAHLEEZ_NAME: self._dahleez,
        }
        handler = handlers.get(parts[0])
        if handler is None:
            return
        is_crash = parts[0] == CRASH_NAME
        if len(parts) != 2 and not (is_crash and len(parts) == 3):
            if dotted:
                await self._err(message, f"الاستخدام: `{parts[0]} المبلغ`" + (f" أو `{parts[0]} المبلغ 2` (سحب تلقائي)" if is_crash else ""))
            return
        if not dotted and parse_bet(parts[1]) is None:
            return   # من غير نقطة: بنرد بس لو اتكتب مبلغ صحيح (روليت 100)
        if is_crash and len(parts) == 3 and parse_crash_auto(parts[2]) is None:
            if dotted or parse_bet(parts[1]) is not None:
                if dotted:
                    await self._err(message, f"السحب التلقائي لازم يكون من ×{CRASH_MIN_AUTO:g} لـ ×{CRASH_MAX:g} (مثال: `{parts[0]} 100 2`)")
            return
        gid, uid = message.guild.id, message.author.id
        key = (gid, uid)
        group: GroupGames | None = self.bot.get_cog("GroupGames")  # type: ignore[assignment]
        if key in self.busy or (group and key in group.busy_users):
            await self._err(message, "إنت في لعبة شغالة بالفعل 🎮")
            return
        if self._cooling(uid):
            return
        bet = parse_bet(parts[1])
        if bet is None:
            await self._err(message, "اكتب مبلغ صحيح (أو `كله`) 🙂")
            return
        if bet == -1:
            bet = min((await self.db.get_member(gid, uid))["coins"], BRAIN_SOLO_MAX)
        if bet < BRAIN_SOLO_MIN or bet > BRAIN_SOLO_MAX:
            await self._err(message, f"الرهان لازم يكون من **{money(BRAIN_SOLO_MIN)}** لـ **{money(BRAIN_SOLO_MAX)}**.")
            return
        await self.db.get_member(gid, uid)
        if not await self.db.debit(gid, uid, bet, reason="solo_bet"):
            await self._err(message, "رصيدك مش كفاية للرهان ده 😅")
            return
        self.busy.add(key)
        self._cur_bet[message.id] = bet
        try:
            try:
                mult, title, details = await handler(message)
            except Exception:
                log.exception("Brain solo game crashed (%s)", parts[0])
                await self.db.credit(gid, uid, bet, reason="solo_refund")   # اللعبة وقعت: الرهان يرجع
                return
            payout = int(bet * mult)
            await self.db.credit(gid, uid, payout, reason="solo_win")
            row = await self.db.get_member(gid, uid)
            if payout > bet:
                line, color = f"🎉 كسبت **{money(payout - bet)}**", EMBED_OK
            elif payout == bet:
                line, color = "🤝 رهانك رجع ليك", PUSH_COLOR
            else:
                line, color = f"💔 خسرت **{money(bet - payout)}**", LOSE_COLOR
            embed = make_embed(
                title, f"{details}\n\n## {line}\n💰 رصيدك: **{money(row['coins'])}**", color, author=message.author
            )
            info = self._crash_info.pop(message.id, None)
            dz = self._dz_info.pop(message.id, None)
            if dz is not None:
                await edit_dahleez_card(
                    dz["msg"],
                    {
                        "rooms": DAHLEEZ_ROOMS, "status": dz["status"], "passed": dz["passed"], "trap": dz["trap"],
                        "picked": dz["picked"], "bet": bet, "payout": payout, "balance": row["coins"],
                        "name": message.author.display_name, "seed": message.id % 10_000,
                    },
                    dz["avatar"], fallback=embed,
                )
            elif info is not None:
                await send_crash_card(
                    message.channel,
                    {**info, "bet": bet, "payout": payout, "balance": row["coins"],
                     "name": message.author.display_name, "seed": message.id % 10_000},
                    message.author, fallback=embed,
                )
            else:
                first, rest = card_first_line(details)
                net = payout - bet
                outcome = "win" if payout > bet else ("push" if payout == bet else "lose")
                await send_game_card(
                    message.channel,
                    {
                        "game": SOLO_GLYPH.get(parts[0], "ankh"), "title": title, "outcome": outcome, "detail": first,
                        "name": message.author.display_name, "badge": f"×{mult:g}",
                        "stats": [
                            ("الرهان", _fmt_coins(bet), "coin"),
                            ("الربح" if net >= 0 else "الخسارة", _signed(net), "trophy", _GOUT[outcome]["col"]),
                        ],
                        "balance": row["coins"],
                    },
                    message.author, fallback=embed, content="\n".join(rest) if rest else None,
                )
        except discord.HTTPException:
            log.warning("Failed to send brain game result")
        finally:
            self.busy.discard(key)
            self._cur_bet.pop(message.id, None)
            self._crash_info.pop(message.id, None)
            self._dz_info.pop(message.id, None)

    async def _next_msg(self, message: discord.Message, timeout: float, numeric: bool = False) -> discord.Message | None:
        def check(x: discord.Message) -> bool:
            return x.channel.id == message.channel.id and x.author.id == message.author.id and (
                not numeric or clean_number(x.content).isdigit()
            )
        try:
            return await self.bot.wait_for("message", timeout=timeout, check=check)
        except asyncio.TimeoutError:
            return None

    # ───── 🪙 رمي العملة ─────
    async def _coin(self, message: discord.Message) -> tuple[float, str, str]:
        title = "🪙 رمي العملة"
        view = _CoinView(message.author)
        msg = await message.channel.send(
            embed=make_embed(title, f"{message.author.mention} اختار... **صورة** ولا **كتابة**؟ 🤔\n⏱️ 20 ثانية"), view=view
        )
        await view.wait()
        if view.choice is None:
            try:
                await msg.edit(view=None)
            except discord.HTTPException:
                pass
            return 0.0, title, "الوقت خلص من غير ما تختار"
        try:
            await msg.edit(embed=make_embed(title, "العملة بتلف في الهوا... 🌀"), view=None)
        except discord.HTTPException:
            pass
        await asyncio.sleep(1.6)
        names = {"heads": "صورة", "tails": "كتابة"}
        result = random.choice(("heads", "tails"))
        won = result == view.choice
        try:
            await msg.edit(embed=make_embed(title, f"وقعت على **{names[result]}** {'🪙' if result == 'heads' else '📜'}"))
        except discord.HTTPException:
            pass
        return (COIN_PAYOUT if won else 0.0), title, f"اخترت {names[view.choice]} والعملة وقعت على {names[result]}"

    # ───── 🃏 أعلى أو أقل ─────
    async def _hilo(self, message: discord.Message) -> tuple[float, str, str]:
        title = "🃏 أعلى أو أقل"
        cur = random.randrange(13)
        suit = random.choice(CARD_SUITS)
        mult, rounds = 1.0, 0
        trail = [f"{HILO_RANKS[cur]}{suit}"]
        msg: discord.Message | None = None
        end = ""
        while True:
            view = _HiLoView(message.author, cur, rounds > 0)
            up_p, dn_p = (12 - cur) / 13, cur / 13
            up_t = f"×{HILO_EDGE / up_p:.2f}" if up_p else "—"
            dn_t = f"×{HILO_EDGE / dn_p:.2f}" if dn_p else "—"
            embed = make_embed(
                title,
                f"{message.author.mention} الورقة الجاية هتبقى **أعلى** ولا **أقل**؟ (التعادل = خسارة)\n\n"
                f"## 🃏 {HILO_RANKS[cur]}{suit}\n"
                f"⬆️ أعلى: **{up_t}** • ⬇️ أقل: **{dn_t}**\n"
                f"المضاعف دلوقتي: **×{mult:.2f}** • الجولة **{rounds + 1}/{HILO_MAX_ROUNDS}**\n"
                f"⏱️ {HILO_SECONDS} ثانية" + (" • دوس **اسحب** تاخد مكسبك" if rounds else ""),
            )
            if msg is None:
                msg = await message.channel.send(embed=embed, view=view)
            else:
                await msg.edit(embed=embed, view=view)
            await view.wait()
            if view.action is None:
                end = "cash" if rounds else "timeout"
                break
            if view.action == "cash":
                end = "cash"
                break
            up = view.action == "up"
            p = up_p if up else dn_p
            nxt, nsuit = random.randrange(13), random.choice(CARD_SUITS)
            trail.append(f"{HILO_RANKS[nxt]}{nsuit}")
            if not (nxt > cur if up else nxt < cur):
                end = "lose"
                break
            mult = min(mult * HILO_EDGE / p, HILO_MAX_MULT)
            rounds += 1
            cur, suit = nxt, nsuit
            if rounds >= HILO_MAX_ROUNDS or mult >= HILO_MAX_MULT:
                end = "cash"
                break
        chain = " ← ".join(trail)
        if end == "cash":
            final = f"✅ سحبت **×{mult:.2f}** بعد {rounds} جولات صح\n{chain}"
        elif end == "lose":
            final = f"💥 الورقة طلعت **{trail[-1]}** وخسرت\n{chain}"
        else:
            final = "⌛ الوقت خلص"
        if msg is not None:
            try:
                await msg.edit(embed=make_embed(title, final), view=None)
            except discord.HTTPException:
                pass
        if end == "cash":
            return mult, title, f"سحبت ×{mult:.2f} بعد {rounds} جولات صح\n{chain}"
        if end == "lose":
            return 0.0, title, f"الورقة طلعت {HILO_RANKS[nxt]} وخسرت\n{chain}"
        return 0.0, title, "الوقت خلص من غير ما تلعب"

    # ───── 🚪 الدهليز ─────
    async def _dahleez(self, message: discord.Message) -> tuple[float, str, str]:
        """الدهليز: كل غرفة فيها 3 أبواب وفخ واحد. كل باب آمن بيرفع المضاعف، واسحب قبل ما تقع في الفخ. `دهليز 500`."""
        title = "🚪 الدهليز"
        bet = self._cur_bet.get(message.id, 0)
        author = message.author
        avatar = await member_avatar(author)
        base = {"rooms": DAHLEEZ_ROOMS, "bet": bet, "name": author.display_name, "seed": message.id % 10_000}
        passed, end, picked, trap = 0, "", None, 0
        msg: discord.Message | None = None
        while True:
            trap = random.randrange(DAHLEEZ_DOORS)          # الفخ بيتحدد أول ما الغرفة تتفتح ومبيتكشفش غير في الآخر
            cash = int(bet * dahleez_mult(passed))
            view = _DahleezView(author, cash, passed > 0)
            file = await dahleez_file({**base, "status": "play", "passed": passed, "trap": trap, "cash": cash}, avatar)
            embed = None if file else dz_embed(title, author, passed, bet, cash)
            if msg is None:
                msg = await message.reply(file=file, embed=embed, view=view, mention_author=False) if file else \
                    await message.reply(embed=embed, view=view, mention_author=False)
            elif file:
                await msg.edit(embed=None, attachments=[file], view=view)
            else:
                await msg.edit(embed=embed, attachments=[], view=view)
            await view.wait()
            if view.action is None:
                end = "cash" if passed else "timeout"
                break
            if view.action == "cash":
                end = "cash"
                break
            picked = int(view.action)
            if picked == trap:
                end = "lose"
                break
            passed += 1
            if passed >= DAHLEEZ_ROOMS:
                end = "clear"
                break
        self._dz_info[message.id] = {"msg": msg, "avatar": avatar, "status": end, "passed": passed, "trap": trap, "picked": picked}
        mult = dahleez_mult(passed)
        if end == "lose":
            return 0.0, title, f"وقعت في فخ الباب {picked + 1 if picked is not None else '?'} بعد {passed} غرف"
        if end == "timeout":
            return 0.0, title, "الوقت خلص من غير ما تختار"
        if end == "clear":
            return mult, title, f"عدّيت كل الغرف ({DAHLEEZ_ROOMS}) وخرجت بـ ×{mult:.2f}"
        return mult, title, f"سحبت ×{mult:.2f} بعد {passed} غرف"

    # ───── 🚀 الصاروخ ─────
    async def _crash(self, message: discord.Message) -> tuple[float, str, str]:
        """الصاروخ: المضاعف بيعلى كل لحظة، اسحب قبل ما ينفجر. `صاروخ 500` أو `صاروخ 500 2` (سحب تلقائي عند ×2)."""
        title = "🚀 الصاروخ"
        bet = self._cur_bet.get(message.id, 0)
        parts = split_game_text(message.content.strip())[0].split()
        auto = parse_crash_auto(parts[2]) if len(parts) == 3 else None
        crash = max(1.0, min(CRASH_MAX, round(0.95 / (1.0 - random.random()), 2)))
        view = _CrashView(message.author, bet)
        mention = message.author.mention

        def emb(m: float) -> discord.Embed:
            return make_embed(
                "🚀 الصاروخ ينطلق!", f"{mention}\n## ×{m:.2f}\n{crash_bar(m)}", crash_color(m),
                fields=[
                    ("💰 الرهان", money(bet), True),
                    ("📈 الربح الآن", money(int(bet * m) - bet), True),
                    ("🎯 سحب تلقائي", f"×{auto:g}" if auto else "—", True),
                ],
                footer="اضغط «سحب» قبل ما ينفجر",
            )

        msg = await message.channel.send(embed=emb(1.0), view=view)
        n = 0
        crashed = False
        while True:
            try:
                await asyncio.wait_for(view.event.wait(), CRASH_TICK)
                break
            except asyncio.TimeoutError:
                pass
            n += 1
            m = round(CRASH_GROWTH ** n, 2)
            if auto is not None and m >= auto and crash >= auto:   # سحب تلقائي
                view.cashed = auto
                break
            if m >= crash:
                crashed = True
                break
            view.current = m
            view.sync(m)
            try:
                await msg.edit(embed=emb(m), view=view)
            except discord.HTTPException:
                pass
            if m >= CRASH_MAX:
                view.cashed = m
                break
        got = None if crashed else (view.cashed or 1.0)
        if crashed:
            final = make_embed("💥 الصاروخ انفجر!", f"{mention}\n## ×{crash:.2f}\n{'🟥' * 12}", 0xE74C3C)
            result = (0.0, title, f"الصاروخ انفجر عند ×{crash:.2f}")
        else:
            final = make_embed("✅ سحبت في الوقت!", f"{mention}\n## ×{got:.2f}\n{crash_bar(got)}", 0x2ECC71)
            result = (got, title, f"سحبت عند ×{got:.2f}\nالصاروخ كان هيكمّل لحد ×{crash:.2f}")
        self._crash_info[message.id] = {"cashed": got, "crash": crash, "auto": auto}
        try:
            await msg.edit(embed=final, view=None)
        except discord.HTTPException:
            pass
        return result

    # ───── 🧩 لغز ─────
    async def _riddle(self, message: discord.Message) -> tuple[float, str, str]:
        q, answers = random.choice(RIDDLES)
        accepted = {norm_ar(a) for a in answers}
        await message.channel.send(
            embed=make_embed(
                "🧩 لغز الفراعنة",
                f"{message.author.mention}\n## {q}\n\n⏱️ عندك {RIDDLE_SECONDS} ثانية و{RIDDLE_TRIES} محاولات. اكتب إجابتك في الشات.",
            )
        )
        deadline = time.monotonic() + RIDDLE_SECONDS
        for _ in range(RIDDLE_TRIES):
            m = await self._next_msg(message, deadline - time.monotonic())
            if m is None:
                break
            if norm_ar(m.content) in accepted:
                return 2.0, "🧩 لغز الفراعنة", f"✅ إجابة صح! الإجابة: **{answers[0]}**"
            try:
                await m.add_reaction("❌")
            except discord.HTTPException:
                pass
        return 0.0, "🧩 لغز الفراعنة", f"⌛ الإجابة كانت **{answers[0]}**"

    # ───── 🔢 تتابع ─────
    async def _sequence(self, message: discord.Message) -> tuple[float, str, str]:
        correct = 0
        lines = []
        for rnd in range(1, SEQ_ROUNDS + 1):
            q, ans = make_sequence()
            await message.channel.send(
                embed=make_embed(
                    f"🔢 المتتالية {rnd}/{SEQ_ROUNDS}",
                    f"{message.author.mention} اكتب الرقم اللي مكان ❓\n{q}\n\n⏱️ {SEQ_SECONDS} ثانية",
                )
            )
            m = await self._next_msg(message, SEQ_SECONDS, numeric=True)
            if m is not None and clean_number(m.content) == ans:
                correct += 1
                lines.append(f"`{rnd}` ✅ **{ans}**")
            else:
                lines.append(f"`{rnd}` ❌ الإجابة **{ans}**")
        return SEQ_PAYOUT[correct], "🔢 تحدي المتتاليات", f"جاوبت صح **{correct}/{SEQ_ROUNDS}**\n" + "\n".join(lines)

    # ───── 🧠 حافظ ─────
    async def _memory(self, message: discord.Message) -> tuple[float, str, str]:
        cleared = 0
        note = ""
        msg = await message.channel.send(embed=make_embed("🧠 حافظ الأرقام", f"{message.author.mention} استعد... 5 جولات والأرقام بتطول كل مرة 🔥"))
        await asyncio.sleep(2.5)
        for rnd in range(1, MEM_SOLO_ROUNDS + 1):
            length = 4 + rnd
            seq = "".join(random.choices("123456789", k=length))
            await msg.edit(embed=make_embed(f"🧠 الجولة {rnd}/{MEM_SOLO_ROUNDS}", f"احفظ:\n# `{' '.join(seq)}`"))
            await asyncio.sleep(1.0 + 0.4 * length)
            await msg.edit(embed=make_embed(f"🧠 الجولة {rnd}/{MEM_SOLO_ROUNDS}", f"اكتب الأرقام بالترتيب ✍️ ({MEM_ANSWER_SECONDS} ثانية)"))
            m = await self._next_msg(message, MEM_ANSWER_SECONDS, numeric=True)
            if m is not None and clean_number(m.content) == seq:
                cleared += 1
                await asyncio.sleep(0.8)
            else:
                note = f"\nالأرقام كانت `{seq}`"
                break
        return MEM_SOLO_PAYOUT[cleared], "🧠 حافظ الأرقام", f"عدّيت **{cleared}/{MEM_SOLO_ROUNDS}** جولات{note}"

    # ───── 🧮 حساب سريع ─────
    async def _math(self, message: discord.Message) -> tuple[float, str, str]:
        correct = 0
        lines = []
        for rnd in range(1, MATH_ROUNDS + 1):
            expr, ans = make_math_question()
            await message.channel.send(
                embed=make_embed(
                    f"🧮 المسألة {rnd}/{MATH_ROUNDS}",
                    f"{message.author.mention} احسب واكتب الناتج في الشات:\n## `{expr}`\n\n⏱️ {MATH_SECONDS} ثانية",
                )
            )
            m = await self._next_msg(message, MATH_SECONDS, numeric=True)
            if m is not None and clean_number(m.content) == ans:
                correct += 1
                lines.append(f"`{rnd}` ✅ `{expr} = {ans}`")
            else:
                lines.append(f"`{rnd}` ❌ `{expr} = {ans}`")
        return MATH_PAYOUT[correct], "🧮 حساب سريع", f"جاوبت صح **{correct}/{MATH_ROUNDS}**\n" + "\n".join(lines)

    # ───── 🎰 سلوتس الذاكرة ─────
    async def _slots(self, message: discord.Message) -> tuple[float, str, str]:
        cleared = 0
        note = ""
        symbols = list(SLOT_SYMBOLS)
        msg = await message.channel.send(
            embed=make_embed(
                "🎰 سلوتس الذاكرة",
                f"{message.author.mention} استعد... رموز هتظهر لثواني، احفظ ترتيبها واضغطها بنفس الترتيب.\n"
                f"{SLOTS_ROUNDS} جولات وبتصعب كل مرة 🔥",
            )
        )
        await asyncio.sleep(3)
        for rnd in range(1, SLOTS_ROUNDS + 1):
            length = 3 + rnd
            seq = random.choices(symbols, k=length)
            await msg.edit(
                embed=make_embed(f"🎰 الجولة {rnd}/{SLOTS_ROUNDS}", f"احفظ الترتيب:\n## {' '.join(seq)}"), view=None
            )
            await asyncio.sleep(1.2 + 0.5 * length)
            view = _SlotsMemoryView(message.author, seq, rnd)
            await msg.edit(embed=view.embed(), view=view)
            await view.wait()
            if view.done:
                cleared += 1
                await asyncio.sleep(0.8)
            else:
                note = f"\nالترتيب كان: {' '.join(seq)}"
                break
        try:
            await msg.edit(view=None)
        except discord.HTTPException:
            pass
        return SLOTS_PAYOUT[cleared], "🎰 سلوتس الفراعنة", f"عدّيت **{cleared}/{SLOTS_ROUNDS}** جولات{note}"

    # ───── 🎡 روليت الاستنتاج ─────
    async def _roulette(self, message: discord.Message) -> tuple[float, str, str]:
        secret = random.randint(0, 36)
        lo, hi = 0, 36
        history: list[str] = []
        msg: discord.Message | None = None
        found_at = 0
        for attempt in range(1, ROULETTE_TRIES + 1):
            view = _RouletteGuessView(message.author)
            embed = make_embed(
                "🎡 روليت الاستنتاج",
                f"{message.author.mention} الكورة وقفت على رقم سري من **0** لـ **36** 🎯\n"
                f"لو خمّنت غلط هقولك الرقم **أعلى** ولا **أقل**. فكّر كويس، كل محاولة بتفرق في الجايزة!\n\n"
                f"النطاق دلوقتي: **{lo} ↔ {hi}**\n"
                + ("\n".join(history) + "\n" if history else "")
                + f"\nالمحاولة **{attempt}/{ROULETTE_TRIES}** • ⏱️ {ROULETTE_GUESS_SECONDS} ثانية",
            )
            if msg is None:
                msg = await message.channel.send(embed=embed, view=view)
            else:
                await msg.edit(embed=embed, view=view)
            await view.wait()
            if view.guess is None:
                break   # الوقت خلص
            g = view.guess
            if g == secret:
                found_at = attempt
                break
            if g < secret:
                lo = max(lo, g + 1)
                history.append(f"`{g}` ⬆️ الرقم أعلى")
            else:
                hi = min(hi, g - 1)
                history.append(f"`{g}` ⬇️ الرقم أقل")
        if msg is not None:
            try:
                await msg.edit(view=None)
            except discord.HTTPException:
                pass
        color = "🟢" if secret == 0 else ("🔴" if secret in RED_NUMBERS else "⚫")
        if found_at:
            return ROULETTE_PAYOUT[found_at], "🎡 روليت الاستنتاج", f"🎯 لقيت الرقم {color} **{secret}** في المحاولة **{found_at}/{ROULETTE_TRIES}**"
        return 0.0, "🎡 روليت الاستنتاج", f"الرقم السري كان {color} **{secret}** ({ROULETTE_TRIES} محاولات خلصت أو الوقت خلص)"

    # ───── 🃏 بلاك جاك المهارة ─────
    async def _blackjack(self, message: discord.Message) -> tuple[float, str, str]:
        cards = [(random.choice(CARD_RANKS), random.choice(CARD_SUITS)) for _ in range(BJ_CARDS)]
        view = _BJPuzzleView(message.author, cards)
        best, best_idx = best_card_subset(view.values)
        msg = await message.channel.send(embed=view.embed(), view=view)
        await view.wait()
        for child in view.children:
            child.disabled = True  # type: ignore[attr-defined]
        total = view.total()
        picked = " ".join(f"`{cards[i][0]}`{cards[i][1]}" for i in sorted(view.selected)) or "—"
        ideal = " ".join(f"`{cards[i][0]}`{cards[i][1]}" for i in best_idx)
        if total > 21:
            mult, verdict = 0.0, f"💥 عدّيت 21 (مجموعك **{total}**)"
        elif total == best:
            mult = BJ_PAYOUT_21 if best == 21 else BJ_PAYOUT_BEST
            verdict = f"🎯 وصلت لأحسن مجموع ممكن: **{total}**"
        else:
            mult = BJ_PAYOUT_GAP.get(best - total, 0.0)
            verdict = f"مجموعك **{total}** وكان ممكن توصل لـ **{best}**"
        try:
            await msg.edit(embed=view.embed(), view=view)
        except discord.HTTPException:
            pass
        details = f"اخترت: {picked}\n{verdict}\n\nأحسن اختيار كان: {ideal} = **{best}**"
        return mult, "🃏 بلاك جاك المهارة", details

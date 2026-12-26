"""منطق ألعاب العقل الجماعية (Mixin)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import random
import time

import discord

from pharaohs.config.games import (
    MEMORY_GROUP_MAX_ROUNDS,
    MEM_ANSWER_SECONDS,
    TEXT_RACE_MAX_ROUNDS,
    TEXT_RACE_SECONDS,
    TEXT_RACE_TARGET,
    TRIVIA_MAX_ROUNDS,
    TRIVIA_ROUND_SECONDS,
    TRIVIA_TARGET,
)
from pharaohs.games.brain_views import TriviaView
from pharaohs.games.content import RIDDLES, SCRAMBLE_WORDS, TRIVIA, clean_number, make_sequence, norm_ar
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.games.lobby import GroupLobbyView


class BrainGroupMixin:
    """الألعاب الجماعية الذكية. بتتركّب على GroupGames وبتستخدم الغرفة والجايزة بتاعتها."""

    bot: "PharaohsBot"

    async def _text_race(
        self, lobby: "GroupLobbyView", title: str, intro: str, make_round, norm,
        target: int = TEXT_RACE_TARGET, max_rounds: int = TEXT_RACE_MAX_ROUNDS, seconds: int = TEXT_RACE_SECONDS,
    ) -> None:
        """محرك عام: كل جولة سؤال والأسرع في الإجابة الصح ياخد نقطة، وأول واحد يوصل للهدف يكسب."""
        players = list(lobby.players.values())
        ids = {p.id for p in players}
        score = {p.id: 0 for p in players}
        assert lobby.message
        channel = lobby.message.channel
        await channel.send(embed=make_embed(title, f"{intro}\nأول واحد يوصل لـ **{target} نقاط** يكسب! استعدوا... 🏁"))
        await asyncio.sleep(3)
        for rnd in range(1, max_rounds + 1):
            prompt, accepted, shown = make_round(rnd)
            await channel.send(embed=make_embed(f"{title} • الجولة {rnd}", f"{prompt}\n\n⏱️ عندكم {seconds} ثانية"))
            answered: discord.Member | None = None
            deadline = time.monotonic() + seconds
            while answered is None:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                try:
                    m = await self.bot.wait_for(
                        "message", timeout=left,
                        check=lambda x: x.channel.id == channel.id and x.author.id in ids and not x.author.bot,
                    )
                except asyncio.TimeoutError:
                    break
                if norm(m.content) in accepted:
                    answered = m.author  # type: ignore[assignment]
            if answered is None:
                await channel.send(f"⌛ محدش جاوب! الإجابة كانت **{shown}**")
            else:
                score[answered.id] += 1
                await channel.send(f"⚡ {answered.mention} جاوب صح! الإجابة **{shown}** (+1)")
            if max(score.values()) >= target:
                break
            await channel.send("📊 " + " | ".join(f"{p.display_name}: **{score[p.id]}**" for p in players))
            await asyncio.sleep(2)
        await self._finish_scored(lobby, players, score, f"{title} • النتيجة")  # type: ignore[attr-defined]

    async def _run_fazoura(self, lobby: "GroupLobbyView") -> None:
        pool = random.sample(RIDDLES, len(RIDDLES))

        def make_round(rnd: int):
            q, answers = pool[(rnd - 1) % len(pool)]
            return f"## {q}", {norm_ar(a) for a in answers}, answers[0]

        await self._text_race(lobby, "🧩 الفزورة", "فزورة كل جولة، أسرع واحد يكتب الإجابة الصح ياخد نقطة.", make_round, norm_ar, seconds=25)

    async def _run_scramble(self, lobby: "GroupLobbyView") -> None:
        pool = random.sample(SCRAMBLE_WORDS, len(SCRAMBLE_WORDS))

        def make_round(rnd: int):
            word = pool[(rnd - 1) % len(pool)]
            letters = list(word)
            for _ in range(10):
                random.shuffle(letters)
                if "".join(letters) != word:
                    break
            shown = " ".join(letters)
            return f"🔤 رتّب الحروف دي وكوّن كلمة:\n## {shown}", {norm_ar(word)}, word

        await self._text_race(lobby, "🔤 فكّك الحروف", "حروف مبعثرة، رتّبها بسرعة واكتب الكلمة.", make_round, norm_ar, seconds=20)

    async def _run_genius(self, lobby: "GroupLobbyView") -> None:
        def make_round(rnd: int):
            q, ans = make_sequence()
            return f"🧮 كمّل المتتالية (اكتب الرقم اللي مكان ❓):\n{q}", {ans}, ans

        await self._text_race(lobby, "🧠 العبقري", "متتاليات أرقام، اكتشف النمط واكتب الرقم الجاي.", make_round, clean_number, seconds=25)

    async def _run_trivia(self, lobby: "GroupLobbyView") -> None:
        players = list(lobby.players.values())
        ids = {p.id for p in players}
        score = {p.id: 0 for p in players}
        assert lobby.message
        channel = lobby.message.channel
        await channel.send(
            embed=make_embed("❓ المسابقة", f"أسئلة معلومات بأربع اختيارات. أول واحد يضغط الإجابة الصح ياخد نقطة، والغلط بيتقفل عليه الجولة.\nأول واحد يوصل لـ **{TRIVIA_TARGET} نقاط** يكسب! 🏁")
        )
        await asyncio.sleep(3)
        questions = random.sample(TRIVIA, min(len(TRIVIA), TRIVIA_MAX_ROUNDS))
        for rnd, (q, opts) in enumerate(questions, 1):
            right = opts[0]
            shuffled = opts[:]
            random.shuffle(shuffled)
            view = TriviaView(ids, shuffled, shuffled.index(right))
            msg = await channel.send(
                embed=make_embed(f"❓ السؤال {rnd}", f"## {q}\n\n⏱️ عندكم {TRIVIA_ROUND_SECONDS} ثانية"), view=view
            )
            try:
                await asyncio.wait_for(view.done.wait(), TRIVIA_ROUND_SECONDS)
            except asyncio.TimeoutError:
                pass
            view.stop()
            view.reveal()
            if view.winner_id is not None:
                score[view.winner_id] += 1
                who = lobby.players[view.winner_id]
                result = f"⚡ {who.mention} جاوب صح! (+1)"
            else:
                result = "⌛ محدش جاوب صح."
            await msg.edit(
                embed=make_embed(f"❓ السؤال {rnd}", f"## {q}\n\n✅ الإجابة: **{right}**\n{result}"), view=view
            )
            if max(score.values()) >= TRIVIA_TARGET:
                break
            await channel.send("📊 " + " | ".join(f"{p.display_name}: **{score[p.id]}**" for p in players))
            await asyncio.sleep(2.5)
        await self._finish_scored(lobby, players, score, "❓ نتيجة المسابقة")  # type: ignore[attr-defined]

    async def _run_memory_group(self, lobby: "GroupLobbyView") -> None:
        players = list(lobby.players.values())
        alive = {p.id: p for p in players}
        total_time = {p.id: 0.0 for p in players}
        assert lobby.message
        channel = lobby.message.channel
        await channel.send(
            embed=make_embed(
                "🧠 اختبار الذاكرة",
                "هتشوفوا أرقام لثواني وبعدين تكتبوها بالترتيب. اللي يغلط أو يتأخر يطلع، والأرقام بتطول كل جولة.\n"
                "آخر واحد يفضل يكسب (ولو وصلنا للنهاية، الأسرع يكسب، ولو اتعادلوا الرهانات بترجع).",
            )
        )
        await asyncio.sleep(3)
        length = 4
        empty_rounds = 0
        for rnd in range(1, MEMORY_GROUP_MAX_ROUNDS + 1):
            seq = "".join(random.choices("123456789", k=length))
            msg = await channel.send(embed=make_embed(f"🧠 الجولة {rnd}", f"احفظوا الأرقام دي:\n# `{' '.join(seq)}`"))
            await asyncio.sleep(1.2 + 0.45 * length)
            await msg.edit(embed=make_embed(f"🧠 الجولة {rnd}", f"اكتبوا الأرقام اللي شفتوها بالترتيب ✍️ ({MEM_ANSWER_SECONDS} ثانية)"))
            answers: dict[int, tuple[str, float]] = {}
            start = time.monotonic()
            deadline = start + MEM_ANSWER_SECONDS
            while len(answers) < len(alive):
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                try:
                    m = await self.bot.wait_for(
                        "message", timeout=left,
                        check=lambda x: x.channel.id == channel.id and x.author.id in alive
                        and x.author.id not in answers and clean_number(x.content).isdigit(),
                    )
                except asyncio.TimeoutError:
                    break
                answers[m.author.id] = (clean_number(m.content), time.monotonic() - start)
            correct = {uid for uid, (a, _) in answers.items() if a == seq}
            for uid in correct:
                total_time[uid] += answers[uid][1]
            if not correct:
                empty_rounds += 1
                if empty_rounds >= 3:   # 3 جولات ورا بعض ومحدش حفظ: اللعبة بتخلص من غير فايز
                    await channel.send(f"😅 محدش حفظها صح! الأرقام كانت `{seq}`.")
                    await self._draw(lobby, "🧠 نتيجة اختبار الذاكرة", "3 جولات ورا بعض ومحدش قدر يحفظ الأرقام")  # type: ignore[attr-defined]
                    return
                await channel.send(f"😅 محدش حفظها صح! الأرقام كانت `{seq}` — هنعيد بنفس الطول.")
                await asyncio.sleep(2)
                continue
            empty_rounds = 0
            out = [alive.pop(uid) for uid in list(alive) if uid not in correct]
            if out:
                await channel.send(f"❌ الأرقام كانت `{seq}` — طلعوا: {' • '.join(m.mention for m in out)}\n👥 فاضلين: **{len(alive)}**")
            else:
                await channel.send(f"✅ الكل جاوب صح! (`{seq}`) — الجولة الجاية أصعب 🔥")
            if len(alive) == 1:
                break
            length += 1
            await asyncio.sleep(2)
        best = min(total_time[uid] for uid in alive)
        top = [m for uid, m in alive.items() if total_time[uid] == best]
        if len(top) > 1:   # تعادل حقيقي: من غير قرعة، الرهانات بترجع
            await self._draw(  # type: ignore[attr-defined]
                lobby, "🧠 نتيجة اختبار الذاكرة", f"🤝 تعادل بين {' و '.join(m.mention for m in top)}"
            )
            return
        await self._award(lobby, top[0], "🧠 نتيجة اختبار الذاكرة", "أقوى ذاكرة في الغرفة!")  # type: ignore[attr-defined]

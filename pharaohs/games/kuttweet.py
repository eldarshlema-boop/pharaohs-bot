"""لعبة كت تويت (جماعية ومجانية، من غير رهان).

كل جولة البوت بينزّل «تويت» (سؤال أو جملة ناقصة)، وكل لاعب بيكتب إجابته في نافذة خاصة (من غير ما حد يشوفها).
بعدين الإجابات بتتعرض مرقّمة من غير أسماء، واللاعبين بيصوّتوا لأحلى/أضحك إجابة (ممنوع تصوّت لنفسك)،
وفي الآخر بتتكشف الأسماء وبتتحسب النقاط. أعلى نقاط يبقى «ملك التويت».
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import random

import discord

from pharaohs.config.games import (
    KT_ANSWER_SECONDS,
    KT_MAX_IDLE_ROUNDS,
    KT_ROUNDS,
    KT_VOTE_SECONDS,
    KT_WIN_BONUS,
)
from pharaohs.games.duel import PUSH_COLOR
from pharaohs.logsetup import log
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.cogs.group_games import GroupGames
    from pharaohs.games.lobby import GroupLobbyView


# ═════════════════════════════ المحتوى ═════════════════════════════
# خليط من أسئلة وجمل ناقصة بالعامية. تقدر تزوّد أو تعدّل زي ما تحب.
TWEETS: list[str] = [
    "كت تويت: أكتر حاجة بتخليك تقول «يا ساتر» في يومك؟",
    "كت تويت: لو كنت فرعون ليوم واحد، أول قرار هتاخده؟",
    "كت تويت: كمّل الجملة: «أنا بقى لما أتعصب...»",
    "كت تويت: إيه أغرب حاجة ممكن تلاقيها في شنطة حد من الموجودين؟",
    "كت تويت: لو هتبعت رسالة واحدة لنفسك وإنت صغير، هتقول فيها إيه؟",
    "كت تويت: أكتر أكلة تخليك تسامح أي حد؟",
    "كت تويت: كمّل الجملة: «لو الإنترنت قطع ٣ أيام، أنا هـ...»",
    "كت تويت: إيه أسوأ نصيحة اتقالتلك وطبقتها؟",
    "كت تويت: لو هتختار لقب لنفسك يتكتب على قبرك (هزار) هيبقى إيه؟",
    "كت تويت: أكتر حاجة بتحسسك إنك كبرت؟",
    "كت تويت: لو معاك ١٠٠٠ جنيه ولازم تصرفهم في ساعة، هتعمل بيهم إيه؟",
    "كت تويت: كمّل الجملة: «أحلى حاجة في الشتا...»",
    "كت تويت: إيه أكتر كلمة بتحس إنها بتوصف الروم دي؟",
    "كت تويت: لو هتعمل فيلم عن حياتك، مين يمثلك وهيتسمى إيه؟",
    "كت تويت: أغرب حاجة ممكن تعملها عشان تتجنب مكالمة؟",
    "كت تويت: كمّل الجملة: «أنا مش بحب الناس اللي...»",
    "كت تويت: إيه أكتر اختراع غيّر حياتك؟",
    "كت تويت: لو هتقدر تتكلم مع أي حيوان، هتختار مين وهتسأله إيه؟",
    "كت تويت: وصف يوم الجمعة بتاعك في ٣ كلمات بس.",
    "كت تويت: كمّل الجملة: «أول حاجة هعملها لو كسبت مليون جنيه...»",
    "كت تويت: إيه أكتر موقف حسيت فيه إنك عايز الأرض تنشق وتبلعك؟",
    "كت تويت: لو الروم دي دولة، مين الرئيس ومين وزير الدفاع ومين المهرّج؟",
    "كت تويت: إيه أتفه حاجة ممكن تخليك تزعل؟",
    "كت تويت: كمّل الجملة: «مستحيل أصدق إن...»",
    "كت تويت: أحسن وأسوأ حاجة في الصيف؟ (واحدة لكل واحد)",
    "كت تويت: لو هتسمي ابنك أو بنتك على اسم حد من الروم، مين؟ وليه؟",
    "كت تويت: إيه أكتر جملة بتتقال في البيت عندكم كل يوم؟",
    "كت تويت: كمّل الجملة: «السعادة بالنسبة لي هي...»",
    "كت تويت: إيه أغرب عادة عند حد من أهلك؟",
    "كت تويت: لو هتحذف حاجة واحدة من كوكب الأرض، هتحذف إيه؟",
    "كت تويت: أحلى رد ممكن تقوله لواحد قالك «مين سمعك؟»",
    "كت تويت: كمّل الجملة: «أنا في الأصل إنسان...»",
    "كت تويت: إيه أكتر شغلانة مش هتقدر تعملها مهما حصل؟",
    "كت تويت: لو هتعيش في زمن تاني، هتختار أنهي عصر؟ وليه؟",
    "كت تويت: أكتر حاجة بتفضل تأجلها لحد آخر لحظة؟",
    "كت تويت: كمّل الجملة: «لو رجع بيا الزمن كنت...»",
    "كت تويت: إيه أطرف إسم قابلته في حياتك؟",
    "كت تويت: لو هتعمل اختراع واحد يريّحك من مشكلة يومية، هيبقى إيه؟",
    "كت تويت: وصّف شخصيتك كأنك منتج على أمازون (اسم + مواصفات + تقييم).",
    "كت تويت: كمّل الجملة: «الحاجة الوحيدة اللي بتخليني أصحى بدري هي...»",
    "كت تويت: أكتر حاجة بتحبها في نفسك وأكتر حاجة بتكرهها؟",
    "كت تويت: لو هتبعت رسالة واحدة لكل الناس في الدنيا، هتقول فيها إيه؟",
    "كت تويت: إيه أسوأ ريحة ممكن تشمّها؟ ولو اتحطت في عطر هيتسمى إيه؟",
    "كت تويت: كمّل الجملة: «محدش يعرف إني...»",
    "كت تويت: أحلى مكان في مصر مش مشهور بس بتحبه؟",
    "كت تويت: لو هتختار واحد من الروم يفضل معاك في جزيرة مهجورة، مين؟ وليه؟",
    "كت تويت: إيه أكتر حاجة بتتقال في الشات وبتخليك تلغي الإشعارات؟",
    "كت تويت: كمّل الجملة: «أنا لما بتحرج بـ...»",
    "كت تويت: إيه أغرب ميزة عايز تلاقيها في الموبايل؟",
    "كت تويت: لو اتخيّرت بين تنام للأبد أو تصحى للأبد، هتختار إيه؟",
    "كت تويت: إيه أكتر حاجة بتفتكرها من الطفولة وبتبتسم؟",
    "كت تويت: كمّل الجملة: «أنا ما بثقش في اللي...»",
    "كت تويت: لو هتعمل مطعم، هيبقى اسمه إيه وإيه الطبق الأساسي؟",
    "كت تويت: إيه أكتر حاجة خسرتها وفضلت متضايق عليها؟",
    "كت تويت: أحلى كلمة اتقالتلك في حياتك؟",
    "كت تويت: كمّل الجملة: «الصداقة الحقيقية هي إنك...»",
    "كت تويت: لو هتدي نصيحة واحدة لأي واحد في الروم، هتقول إيه؟",
    "كت تويت: إيه الحاجة اللي لو الناس بطلتها الدنيا هتبقى أحلى؟",
    "كت تويت: لو يومك كان لعبة، إيه اسمها وإيه المرحلة اللي عالق فيها؟",
]


# ═════════════════════════════ الأزرار والنوافذ ═════════════════════════════
class _AnswerModal(discord.ui.Modal, title="كت تويت ✍️"):
    answer = discord.ui.TextInput(
        label="إجابتك (محدش هيعرف إنها بتاعتك لحد الآخر)",
        style=discord.TextStyle.paragraph,
        max_length=200,
        required=True,
    )

    def __init__(self, view: "_AnswerView") -> None:
        super().__init__(timeout=KT_ANSWER_SECONDS)
        self.view_ref = view

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.view_ref.submit(interaction, str(self.answer.value).strip())


class _AnswerView(discord.ui.View):
    """مرحلة كتابة الإجابات. بتخلص بدري لو كل اللاعبين جاوبوا. صاحب الغرفة يقدر ينهي اللعبة."""

    def __init__(self, game: "KutTweetGame") -> None:
        super().__init__(timeout=KT_ANSWER_SECONDS)
        self.game = game
        self.answers: dict[int, str] = {}
        self.ended = False

    async def submit(self, interaction: discord.Interaction, text: str) -> None:
        if not text:
            await interaction.response.send_message("اكتب إجابة الأول 🙂", ephemeral=True)
            return
        replaced = interaction.user.id in self.answers
        self.answers[interaction.user.id] = text
        await interaction.response.send_message(
            "✏️ اتعدّلت إجابتك." if replaced else
            ("✅ اتسجّلت إجابتك، الجاية!" if len(self.game.order) == 1 else "✅ اتسجّلت إجابتك، استنى الباقي."),
            ephemeral=True
        )
        if len(self.answers) >= len(self.game.order):
            self.stop()

    @discord.ui.button(label="اكتب إجابتك", emoji="✍️", style=discord.ButtonStyle.primary)
    async def write(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id not in self.game.scores:
            await interaction.response.send_message("إنت مش من لاعبين الجولة دي 🙂", ephemeral=True)
            return
        await interaction.response.send_modal(_AnswerModal(self))

    @discord.ui.button(label="إنهاء اللعبة", emoji="🛑", style=discord.ButtonStyle.secondary)
    async def end(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id != self.game.lobby.host.id:
            await interaction.response.send_message("بس صاحب الغرفة يقدر ينهي اللعبة.", ephemeral=True)
            return
        self.ended = True
        await interaction.response.defer()
        self.stop()


class _VoteView(discord.ui.View):
    """تصويت على الإجابات المرقّمة. كل لاعب صوت واحد (ممكن يغيّره)، وممنوع يصوّت لإجابته."""

    def __init__(self, voters: set[int], owners: list[int]) -> None:
        super().__init__(timeout=KT_VOTE_SECONDS)
        self.voters = voters
        self.owners = owners          # owners[i] = صاحب الإجابة رقم i+1
        self.votes: dict[int, int] = {}   # voter id → index
        for i in range(len(owners)):
            btn = discord.ui.Button(label=str(i + 1), style=discord.ButtonStyle.primary, row=i // 5)
            btn.callback = self._make_cb(i)  # type: ignore[method-assign]
            self.add_item(btn)

    def _make_cb(self, idx: int):
        async def cb(interaction: discord.Interaction) -> None:
            uid = interaction.user.id
            if uid not in self.voters:
                await interaction.response.send_message("التصويت للاعبين بس 🙂", ephemeral=True)
                return
            if self.owners[idx] == uid:
                await interaction.response.send_message("مينفعش تصوّت لإجابتك 😅", ephemeral=True)
                return
            changed = uid in self.votes
            self.votes[uid] = idx
            await interaction.response.send_message(
                f"🔁 غيّرت صوتك لإجابة رقم **{idx + 1}**." if changed else f"✅ صوّتت لإجابة رقم **{idx + 1}**.",
                ephemeral=True,
            )
            if len(self.votes) >= len(self.voters):
                self.stop()
        return cb


# ═════════════════════════════ اللعبة ═════════════════════════════
class KutTweetGame:
    def __init__(self, cog: "GroupGames", lobby: "GroupLobbyView") -> None:
        assert lobby.message
        self.cog = cog
        self.lobby = lobby
        self.channel = lobby.message.channel
        self.order: list[discord.Member] = list(lobby.players.values())
        self.scores: dict[int, int] = {m.id: 0 for m in self.order}
        self.round_wins: dict[int, int] = {m.id: 0 for m in self.order}
        self._tweets = random.sample(TWEETS, len(TWEETS))
        self.solo_log: list[tuple[str, str]] = []   # فردي: (التويت، الإجابة) بتتنشر كلها في الآخر

    def _member(self, uid: int) -> discord.Member | None:
        return next((m for m in self.order if m.id == uid), None)

    def _scoreboard(self) -> str:
        ranked = sorted(self.order, key=lambda m: (-self.scores[m.id], -self.round_wins[m.id]))
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, m in enumerate(ranked):
            tag = medals[i] if i < 3 else f"`{i + 1}.`"
            lines.append(f"{tag} {m.mention} — **{self.scores[m.id]}** نقطة (🏆 {self.round_wins[m.id]} جولة)")
        return "\n".join(lines)

    async def run(self) -> None:
        self.lobby.paid_out = True   # لعبة مجانية: مفيش رهانات
        if len(self.order) == 1:
            await self.channel.send(embed=make_embed(
                "🐦 كت تويت (فردي) بدأت!",
                f"**{KT_ROUNDS}** تويتات. جاوب على كل واحد بدوس زر ✍️، ومفيش تصويت لأنك لوحدك 🙂\n"
                "تقدر تدعو صحابك المرة الجاية وتلعبوها مع بعض!",
                PUSH_COLOR,
            ))
            await asyncio.sleep(3)
            await self._run_rounds()
            return
        await self.channel.send(embed=make_embed(
            "🐦 كت تويت بدأت!",
            f"**{KT_ROUNDS}** جولات. كل جولة تويت، اكتب إجابتك بدوس الزر (محدش هيشوفها).\n"
            "بعدين الإجابات بتتعرض من غير أسماء وكله بيصوّت لأحلى واحدة (ممنوع تصوّت لنفسك).\n"
            f"كل صوت = **+1** نقطة، وصاحب أحلى إجابة ياخد **+{KT_WIN_BONUS}** بونص. أعلى نقاط هو **ملك التويت** 👑",
            PUSH_COLOR,
        ))
        await asyncio.sleep(3)
        await self._run_rounds()

    async def _run_rounds(self) -> None:
        idle = 0
        reason = ""
        for rnd in range(1, KT_ROUNDS + 1):
            outcome = await self._round(rnd)
            if outcome == "end":
                reason = "صاحب الغرفة أنهى اللعبة 🛑"
                break
            idle = idle + 1 if outcome == "idle" else 0
            if idle >= KT_MAX_IDLE_ROUNDS:
                reason = "اللعبة اتقفلت لإن محدش بيتفاعل 😴"
                break
            await asyncio.sleep(3)
        await self._finish(reason)

    async def _round(self, rnd: int) -> str:
        """بيرجّع: done | idle | end."""
        tweet = self._tweets[(rnd - 1) % len(self._tweets)]
        view = _AnswerView(self)
        mentions = " ".join(m.mention for m in self.order)
        msg = await self.channel.send(
            content=mentions,
            embed=make_embed(
                f"🐦 الجولة {rnd}/{KT_ROUNDS}",
                f"## {tweet}\n\nدوس **اكتب إجابتك** ✍️ (ممكن تعدّلها قبل ما الوقت يخلص).\n⏳ معاكم {KT_ANSWER_SECONDS} ثانية.",
                PUSH_COLOR,
            ),
            view=view,
            allowed_mentions=discord.AllowedMentions(users=list(self.order)),
        )
        await view.wait()
        try:
            await msg.edit(view=None)
        except discord.HTTPException:
            pass
        if view.ended:
            return "end"

        answers = dict(view.answers)
        if len(self.order) == 1:   # فردي: من غير تصويت، الإجابة بتتنشر وبتاخد نقطة
            return await self._solo_reveal(tweet, answers)
        if len(answers) < 2:
            await self.channel.send("😴 مفيش إجابات كفاية في الجولة دي، هنعدّيها.")
            return "idle"

        # كشف مرقّم من غير أسماء
        items = list(answers.items())
        random.shuffle(items)
        owners = [uid for uid, _ in items]
        lines = [f"**{i + 1}.** {text}" for i, (_, text) in enumerate(items)]
        voters = {m.id for m in self.order if self.channel.guild.get_member(m.id)}  # type: ignore[union-attr]
        vote = _VoteView(voters, owners)
        vmsg = await self.channel.send(
            embed=make_embed(
                "🗳️ صوّتوا لأحلى إجابة",
                f"**{tweet}**\n\n" + "\n\n".join(lines) + f"\n\n⏳ معاكم {KT_VOTE_SECONDS} ثانية، ومينفعش تصوّت لإجابتك.",
                PUSH_COLOR,
            ),
            view=vote,
        )
        await vote.wait()
        try:
            await vmsg.edit(view=None)
        except discord.HTTPException:
            pass
        await self._reveal(tweet, items, vote)
        return "done"

    async def _solo_reveal(self, tweet: str, answers: dict[int, str]) -> str:
        """فردي: بنسجّل الإجابة بس من غير ما ننشرها، والفضيحة بتتنشر كلها في الآخر."""
        player = self.order[0]
        if player.id not in answers:
            await self.channel.send(f"⏰ الوقت خلص يا {player.mention}، هنعدّي التويت ده.")
            return "idle"
        self.scores[player.id] += 1
        self.solo_log.append((tweet, answers[player.id]))
        return "done"

    async def _reveal(self, tweet: str, items: list[tuple[int, str]], vote: _VoteView) -> None:
        counts = [0] * len(items)
        for idx in vote.votes.values():
            counts[idx] += 1
        top = max(counts) if counts else 0
        lines = []
        for i, (uid, text) in enumerate(items):
            m = self._member(uid)
            who = m.mention if m else f"<@{uid}>"
            crown = " 🏆" if top > 0 and counts[i] == top else ""
            lines.append(f"**{i + 1}.** {text}\n┕ {who} — **{counts[i]}** صوت{crown}")
            if uid in self.scores:
                self.scores[uid] += counts[i]
                if top > 0 and counts[i] == top:
                    self.scores[uid] += KT_WIN_BONUS
                    self.round_wins[uid] += 1
        note = "" if top > 0 else "\n\nمحدش صوّت، مفيش نقاط في الجولة دي 🤷"
        await self.channel.send(
            embed=make_embed("🎭 الأسماء اتكشفت!", "\n\n".join(lines) + note, PUSH_COLOR),
            allowed_mentions=discord.AllowedMentions.none(),
        )

    async def _solo_expose(self) -> None:
        """الفضيحة: كل التويتات وإجاباتها مرة واحدة في الآخر (بنقسم الرسالة لو طالت عن حد ديسكورد)."""
        player = self.order[0]
        blocks = [f"**{i}.** {t.replace('كت تويت: ', '', 1)}\n┕ {a}" for i, (t, a) in enumerate(self.solo_log, 1)]
        chunks: list[list[str]] = [[]]
        for b in blocks:
            if sum(len(x) + 2 for x in chunks[-1]) + len(b) > 3500:
                chunks.append([])
            chunks[-1].append(b)
        for i, chunk in enumerate(chunks):
            title = f"🫣 فضيحة {player.display_name}!" if i == 0 else "🫣 الفضيحة (تابع)"
            await self.channel.send(
                embed=make_embed(title, "\n\n".join(chunk), PUSH_COLOR),
                allowed_mentions=discord.AllowedMentions.none(),
            )

    async def _finish(self, reason: str) -> None:
        try:
            top = max(self.scores.values()) if self.scores else 0
            kings = [m for m in self.order if self.scores[m.id] == top and top > 0]
            if len(self.order) == 1:
                crown = f"✅ جاوبت على **{self.scores[self.order[0].id]}** تويت من **{KT_ROUNDS}**"
            else:
                crown = f"👑 ملك التويت: {' • '.join(k.mention for k in kings)}" if kings else "محدش جاب نقاط المرة دي 😅"
            desc = f"{reason}\n\n" if reason else ""
            if len(self.order) == 1 and self.solo_log:
                await self._solo_expose()
            await self.channel.send(
                embed=make_embed(
                    "🐦 انتهت كت تويت",
                    f"{desc}{crown}" if len(self.order) == 1 else f"{desc}{crown}\n\n{self._scoreboard()}",
                    PUSH_COLOR,
                ),
            )
        except Exception:
            log.exception("kuttweet finish failed")

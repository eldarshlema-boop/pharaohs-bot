"""لعبة الجاسوس."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import math
import random
import time

import discord

from pharaohs.config.games import (
    SPY_ACCUSE_SECONDS,
    SPY_LAST_GUESS_SECONDS,
    SPY_MAX_IDLE_TURNS,
    SPY_POOL_SIZE,
    SPY_READ_SECONDS,
    SPY_TALK_SECONDS,
    SPY_TURN_SECONDS,
    SPY_VOTE_SECONDS,
)
from pharaohs.games.duel import LOSE_COLOR, PUSH_COLOR
from pharaohs.games.mafia import _MafiaPickView, mafia_tally
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.helpers import format_duration

if TYPE_CHECKING:
    from pharaohs.cogs.group_games import GroupGames
    from pharaohs.games.lobby import GroupLobbyView


# ═════════════════════════════ 🕵️ الجاسوس ═════════════════════════════
# (اسم المكان، الإيموجي، الأدوار اللي ممكن تتوزع فيه) — في كل لعبة بيتاخد منهم SPY_POOL_SIZE عشوائي (لازم ≤ 25 عشان قايمة الاختيار)
SPY_LOCATIONS: list[tuple[str, str, list[str]]] = [
    ("الهرم الأكبر", "🔺", ["دليل سياحي", "عالم آثار", "سايس جمال", "سائح أجنبي", "مصوّر", "بائع تذكارات"]),
    ("المستشفى", "🏥", ["دكتور", "ممرضة", "مريض", "زائر", "موظف استقبال", "مسعف"]),
    ("المطار", "✈️", ["كابتن الطيارة", "مضيفة", "موظف جوازات", "مسافر", "عامل شنط", "ضابط أمن"]),
    ("المدرسة", "🏫", ["مدرس", "ناظر", "طالب شاطر", "طالب مشاغب", "عامل المقصف", "ولي أمر"]),
    ("السينما", "🎬", ["موظف الشباك", "بائع الفشار", "مشاهد", "عامل الأمن", "مشغّل العرض", "عاملة النظافة"]),
    ("المطعم", "🍽️", ["شيف", "جرسون", "زبون", "كاشير", "ناقد أكل", "عامل توصيل"]),
    ("الشاطئ", "🏖️", ["منقذ", "بائع آيس كريم", "سبّاح", "سائح", "مصوّر", "بائع ذرة"]),
    ("قطار الصعيد", "🚆", ["السواق", "المحصّل", "راكب", "بائع شاي", "عامل الشنط", "ضابط شرطة"]),
    ("الفرح", "💍", ["العريس", "العروسة", "الدي جي", "المصوّر", "ضيف", "الجرسون"]),
    ("الجامعة", "🎓", ["دكتور", "معيد", "طالب", "موظف شؤون الطلبة", "عامل الأمن", "بائع الكانتين"]),
    ("خان الخليلي", "🛍️", ["تاجر", "زبون", "سائح", "حرامي", "شرطي", "شيّال"]),
    ("الملعب", "⚽", ["لاعب", "حكم", "مدرب", "مشجع", "مذيع", "بائع مشروبات"]),
    ("المكتبة", "📚", ["أمين المكتبة", "طالب", "كاتب", "باحث", "زائر", "عامل الأمن"]),
    ("البنك", "🏦", ["موظف الشباك", "عميل", "مدير الفرع", "حارس أمن", "عامل الصراف", "موظف قروض"]),
    ("محطة البنزين", "⛽", ["عامل المحطة", "سواق ملاكي", "سواق ميكروباص", "كاشير", "ميكانيكي", "زبون مستعجل"]),
    ("المركب النيلي", "🚢", ["القبطان", "الطباخ", "سائح", "العازف", "عامل الخدمة", "المرشد"]),
    ("الفندق", "🏨", ["موظف الاستقبال", "عامل الغرف", "نزيل", "عامل الشنط", "مدير الفندق", "الطباخ"]),
    ("رحلة سفاري", "🏜️", ["دليل الرحلة", "سواق الجيب", "سائح", "بدوي", "مصوّر", "مسعف"]),
    ("المول", "🏬", ["بائع", "زبون", "عامل الأمن", "عامل نظافة", "كاشير", "طفل تايه"]),
    ("صالون الحلاقة", "💈", ["الحلاق", "الزبون", "صبي الحلاق", "بائع المشروبات", "زبون مستني", "جار الصالون"]),
    ("حديقة الحيوان", "🦁", ["مدرّب", "حارس", "زائر", "طفل", "بائع بالونات", "مصوّر"]),
    ("محطة الفضاء", "🚀", ["رائد فضاء", "قائد المهمة", "مهندس", "طبيب المحطة", "عالم", "سائح فضاء"]),
    ("المتحف المصري", "🏛️", ["أمين المتحف", "حارس", "زائر", "مرشد", "مرمّم", "مصوّر"]),
    ("السجن", "🔒", ["سجين", "حارس", "المأمور", "محامي", "زائر", "الطباخ"]),
]


def spy_verdict(votes: dict[int, int], n: int) -> tuple[int | None, dict[int, int]]:
    """(المتهم بالأغلبية أو None لو تعادل أو مفيش أغلبية كفاية، عدد الأصوات لكل لاعب).
    الأغلبية = على الأقل نص اللاعبين، عشان صوت أو اتنين ميبقوش حكم على اللعبة كلها."""
    target, counts = mafia_tally(votes)
    if target is not None and counts[target] < math.ceil(n / 2):
        target = None
    return target, counts


class _SpyPanelView(discord.ui.View):
    """لوحة اللعبة الدايمة: كل الأزرار ظاهرة للكل (حتى زرار التخمين) عشان محدش يعرف مين الجاسوس من الأزرار."""

    def __init__(self, game: "SpyGame") -> None:
        super().__init__(timeout=None)
        self.game = game

    @discord.ui.button(label="شوف دورك", emoji="🎭", style=discord.ButtonStyle.primary, row=0)
    async def role(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.show_role(interaction)

    @discord.ui.button(label="الأماكن", emoji="🗺️", style=discord.ButtonStyle.secondary, row=0)
    async def places(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.show_places(interaction)

    @discord.ui.button(label="اتهم", emoji="🙋", style=discord.ButtonStyle.danger, row=0)
    async def accuse(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.open_accuse_menu(interaction)

    @discord.ui.button(label="خمّن المكان", emoji="📍", style=discord.ButtonStyle.success, row=1)
    async def guess(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.open_guess_menu(interaction)

    @discord.ui.button(label="إنهاء من غير فايز", emoji="🤝", style=discord.ButtonStyle.secondary, row=1)
    async def draw(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.vote_draw(interaction)


class _SpyVoteView(discord.ui.View):
    def __init__(self, game: "SpyGame") -> None:
        super().__init__(timeout=None)   # الوقت بتتحكم فيه اللعبة نفسها
        self.game = game

    @discord.ui.button(label="صوّت", emoji="🗳️", style=discord.ButtonStyle.danger)
    async def vote(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.open_vote_menu(interaction)


class _SpyAccuseView(discord.ui.View):
    def __init__(self, game: "SpyGame") -> None:
        super().__init__(timeout=None)
        self.game = game

    @discord.ui.button(label="موافق", emoji="✅", style=discord.ButtonStyle.success)
    async def yes(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.on_accuse_vote(interaction, True)

    @discord.ui.button(label="مش موافق", emoji="❌", style=discord.ButtonStyle.danger)
    async def no(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.on_accuse_vote(interaction, False)


class _SpyLocationView(discord.ui.View):
    """قايمة اختيار سرية (ephemeral) لتخمين المكان."""

    def __init__(self, game: "SpyGame") -> None:
        super().__init__(timeout=90)
        self.game = game
        self.select = discord.ui.Select(
            placeholder="اختار المكان اللي فاكره", min_values=1, max_values=1,
            options=[discord.SelectOption(label=n, value=str(i), emoji=e) for i, (n, e, _) in enumerate(game.pool)],
        )
        self.select.callback = self._callback  # type: ignore[assignment]
        self.add_item(self.select)

    async def _callback(self, interaction: discord.Interaction) -> None:
        await self.game.on_guess(interaction, int(self.select.values[0]))


class _SpyAccusation:
    """اتهام شغال: مين اتهم مين، ومين وافق لحد دلوقتي."""

    def __init__(self, by: int, target: int) -> None:
        self.by = by
        self.target = target
        self.yes: set[int] = {by}
        self.deadline = int(time.time()) + SPY_ACCUSE_SECONDS
        self.msg: discord.Message | None = None
        self.view: _SpyAccuseView | None = None
        self.task: asyncio.Task | None = None


class SpyGame:
    """لعبة جاسوس واحدة: توزيع (مكان + دور) سرًا، تحقيق بالأسئلة بالدور، اتهام بالإجماع في أي وقت،
    تخمين الجاسوس للمكان، وتصويت نهائي. الأبرياء أو الجاسوس يكسبوا، أو **اللعبة تخلص من غير فايز**
    (تعادل في التصويت / اتفاق الكل / خمول) والرهانات بترجع."""

    def __init__(self, cog: "GroupGames", lobby: GroupLobbyView) -> None:
        assert lobby.message
        self.cog = cog
        self.lobby = lobby
        self.channel = lobby.message.channel
        self.players: list[discord.Member] = list(lobby.players.values())
        self.by_id = {p.id: p for p in self.players}
        self.pool: list[tuple[str, str, list[str]]] = []
        self.loc_idx = 0
        self.spy_id = 0
        self.roles: dict[int, str] = {}                 # دور كل بريء داخل المكان
        self.phase = "setup"                            # setup | talk | vote | resolve | lastchance | done
        self.outcome: tuple[str, str] | None = None     # ("players" | "spy" | "draw", السبب)
        self.accused: int | None = None                 # متهم اتوافق عليه (اتهام بالإجماع أو نتيجة التصويت)
        self.last_guess: int | None = None
        self.holder = 0                                 # اللي عليه الدور يسأل
        self.last_asker: int | None = None
        self.questions = 0
        self.idle_skips = 0
        self.accusers: set[int] = set()
        self.accusation: _SpyAccusation | None = None
        self.draw_votes: set[int] = set()
        self.votes: dict[int, int] = {}
        self.talk_end = 0
        self._wake = asyncio.Event()
        self._t0 = time.monotonic()
        self._panel_msg: discord.Message | None = None
        self._panel_view: _SpyPanelView | None = None
        self._turn_msg: discord.Message | None = None
        self._vote_msg: discord.Message | None = None

    # ───── أدوات ─────
    def mention(self, uid: int) -> str:
        return self.by_id[uid].mention

    @property
    def location(self) -> tuple[str, str, list[str]]:
        return self.pool[self.loc_idx]

    def setup(self) -> None:
        self.pool = random.sample(SPY_LOCATIONS, min(SPY_POOL_SIZE, len(SPY_LOCATIONS)))
        self.loc_idx = random.randrange(len(self.pool))
        self.spy_id = random.choice(self.players).id
        others = [p for p in self.players if p.id != self.spy_id]
        pool_roles = self.location[2]
        picked = random.sample(pool_roles, min(len(others), len(pool_roles)))
        while len(picked) < len(others):
            picked.append(random.choice(pool_roles))
        random.shuffle(picked)
        self.roles = {p.id: r for p, r in zip(others, picked)}

    def places_text(self) -> str:
        return " • ".join(f"{e} {n}" for n, e, _ in self.pool)

    def role_text(self, uid: int) -> str:
        if uid == self.spy_id:
            return (
                "🕵️ إنت **الجاسوس**!\n"
                "مش عارف إنتوا فين، ومهمتك تعرف المكان من أسئلة وأجوبة الباقي من غير ما يكشفوك.\n\n"
                "• جاوب بحذر وماتبينش إنك تايه، واسأل أسئلة عامة تنفع في أي مكان.\n"
                "• لما تعرف المكان دوس **📍 خمّن المكان** (غلطة واحدة = خسارة).\n"
                f"• لو اتكشفت بتاخد **فرصة أخيرة** ({SPY_LAST_GUESS_SECONDS} ثانية) تخمّن فيها المكان وتكسب برضه.\n\n"
                f"🗺️ الأماكن المحتملة:\n{self.places_text()}"
            )
        name, emoji, _ = self.location
        return (
            f"📍 المكان: **{emoji} {name}**\n"
            f"🎭 دورك: **{self.roles[uid]}**\n\n"
            "اسأل وجاوب بطريقة تثبت للباقي إنك عارف المكان من غير ما تفضحه للجاسوس.\n"
            "وخلّي عينك على اللي إجاباته مش منطقية! 🧐"
        )

    async def _wait(self, seconds: float) -> bool:
        """بيستنى حدث (سؤال/اتهام/تخمين/اكتمال تصويت) أو انتهاء الوقت. بيرجّع True لو حصل حدث."""
        self._wake.clear()
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=max(0.1, seconds))
            return True
        except asyncio.TimeoutError:
            return False

    # ───── السير ─────
    async def run(self) -> None:
        self.setup()
        await self.announce()
        await self.talk()
        if self.phase == "talk":            # الوقت خلص من غير ما حاجة تحسم اللعبة
            await self.final_vote()
        if self.outcome is None and self.accused is not None:
            await self.resolve_accused(self.accused)
        await self.finish()

    async def announce(self) -> None:
        self._panel_view = _SpyPanelView(self)
        names = " • ".join(p.mention for p in self.players)
        self._panel_msg = await self.channel.send(
            embed=make_embed(
                "🕵️ الجاسوس — اللعبة بدأت!",
                f"اتوزّع **مكان** سري على **{len(self.players)}** لاعب، إلا واحد منكم **جاسوس** مش عارف المكان! 📍\n\n"
                "🎭 **شوف دورك** — تعرف المكان ودورك (الرد ليك إنت بس).\n"
                "🗺️ **الأماكن** — قايمة الأماكن المحتملة.\n"
                "🙋 **اتهم** — اتهام لواحد، لازم **الكل** يوافق (ماعدا المتهم). لو طلع بريء الجاسوس يكسب!\n"
                "📍 **خمّن المكان** — للجاسوس بس. تخمين صح = فوز، وغلط = خسارة.\n"
                "🤝 **إنهاء من غير فايز** — لو **كل** اللاعبين دوسوا عليه اللعبة بتخلص بتعادل.\n\n"
                f"**الأماكن المحتملة:**\n{self.places_text()}\n\n"
                f"👥 اللاعبين: {names}\n"
                f"⏳ التحقيق بيبدأ <t:{int(time.time()) + SPY_READ_SECONDS}:R>",
            ),
            view=self._panel_view,
        )
        await asyncio.sleep(SPY_READ_SECONDS)

    # ───── التحقيق (أسئلة بالدور) ─────
    async def announce_turn(self, text: str) -> None:
        prev = self._turn_msg
        try:
            self._turn_msg = await self.channel.send(text)
        except discord.HTTPException:
            self._turn_msg = None
        if prev is not None:
            try:
                await prev.delete()
            except discord.HTTPException:
                pass

    async def talk(self) -> None:
        self.phase = "talk"
        self.talk_end = int(time.time()) + SPY_TALK_SECONDS
        deadline = time.monotonic() + SPY_TALK_SECONDS
        self.holder = random.choice(self.players).id
        await self.announce_turn(
            f"🎤 **التحقيق بدأ!** {self.mention(self.holder)} إنت الأول: اسأل أي لاعب (منشنه) سؤال عن المكان من غير ما تفضحه.\n"
            f"💡 اللي بيتسأل بيجاوب وبعدين يسأل حد تاني (مش اللي سأله). ⏳ التصويت النهائي <t:{self.talk_end}:R>"
        )
        while self.phase == "talk":
            left = deadline - time.monotonic()
            if left <= 0.05:
                break
            woke = await self._wait(min(float(SPY_TURN_SECONDS), left))
            if woke or self.phase != "talk":
                continue                                  # حصل سؤال أو حدث: المؤقت بيبدأ من جديد
            if deadline - time.monotonic() <= 0.05:
                break
            await self.skip_turn()
            if self.phase == "talk" and self.idle_skips >= SPY_MAX_IDLE_TURNS:
                self.phase = "resolve"
                self.outcome = ("draw", "محدش كان بيسأل ولا بيجاوب، فاللعبة اتقفلت لعدم التفاعل 💤")

    async def on_chat(self, message: discord.Message) -> None:
        """سؤال = رسالة من اللي عليه الدور فيها منشن للاعب تاني (مش اللي سأله). الدور بيتنقل للمنشن."""
        if self.phase != "talk" or message.author.id != self.holder:
            return
        targets = [
            m for m in message.mentions
            if m.id in self.by_id and m.id != message.author.id and m.id != self.last_asker
        ]
        if not targets:
            return
        target = targets[0]
        asker = message.author.id
        self.questions += 1
        self.idle_skips = 0
        self.last_asker = asker
        self.holder = target.id
        self._wake.set()
        try:
            await message.add_reaction("❓")
        except discord.HTTPException:
            pass
        await self.announce_turn(
            f"🎤 {target.mention} الدور عليك! جاوب {self.mention(asker)} وبعدين اسأل لاعب تاني (منشنه).\n"
            f"❓ الأسئلة: **{self.questions}** • ⏳ التصويت النهائي <t:{self.talk_end}:R>"
        )

    async def skip_turn(self) -> None:
        old = self.holder
        self.idle_skips += 1
        choices = [p.id for p in self.players if p.id != old]
        self.holder = random.choice(choices)
        self.last_asker = None
        await self.announce_turn(
            f"⌛ {self.mention(old)} سكت والدور عدّى! {self.mention(self.holder)} الدور عليك: اسأل أي لاعب (منشنه).\n"
            f"⚠️ ({self.idle_skips}/{SPY_MAX_IDLE_TURNS}) لو محدش سأل اللعبة بتتقفل من غير فايز."
        )

    # ───── الأزرار ─────
    async def show_role(self, interaction: discord.Interaction) -> None:
        if interaction.user.id not in self.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        await interaction.response.send_message(self.role_text(interaction.user.id), ephemeral=True)

    async def show_places(self, interaction: discord.Interaction) -> None:
        if interaction.user.id not in self.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        await interaction.response.send_message(
            f"🗺️ **الأماكن المحتملة ({len(self.pool)}):**\n{self.places_text()}", ephemeral=True
        )

    async def vote_draw(self, interaction: discord.Interaction) -> None:
        uid = interaction.user.id
        if uid not in self.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        if self.phase != "talk":
            await interaction.response.send_message("مش وقته دلوقتي ⏰", ephemeral=True)
            return
        if uid in self.draw_votes:
            self.draw_votes.discard(uid)
            text = "🤝 سحبت صوتك."
        else:
            self.draw_votes.add(uid)
            text = "🤝 صوّتّ على إنهاء اللعبة من غير فايز."
        total = len(self.players)
        if len(self.draw_votes) >= total:
            self.phase = "resolve"
            self.outcome = ("draw", "كل اللاعبين اتفقوا إن اللعبة تخلص من غير فايز 🤝")
            self._wake.set()
            await interaction.response.send_message("🤝 الكل اتفق — اللعبة بتخلص من غير فايز.", ephemeral=True)
            return
        await interaction.response.send_message(
            f"{text} ({len(self.draw_votes)}/{total}) — لازم **الكل** يوافق، ودوس تاني لو غيّرت رأيك.", ephemeral=True
        )

    async def open_accuse_menu(self, interaction: discord.Interaction) -> None:
        uid = interaction.user.id
        if uid not in self.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        if self.phase != "talk":
            await interaction.response.send_message("الاتهام ممكن بس وقت التحقيق ⏰", ephemeral=True)
            return
        if self.accusation is not None:
            await interaction.response.send_message("في اتهام شغال دلوقتي، استنى لما يخلص ⏳", ephemeral=True)
            return
        if uid in self.accusers:
            await interaction.response.send_message("إنت استخدمت اتهامك خلاص (مرة واحدة لكل لاعب) 🙋", ephemeral=True)
            return
        opts = [m for m in self.players if m.id != uid]
        await interaction.response.send_message(
            "🙋 اختار اللي هتتهمه إنه الجاسوس (متأكد؟ لو طلع بريء الجاسوس هيكسب!):",
            view=_MafiaPickView(self, "accuse", opts, "اختار لاعب"),  # type: ignore[arg-type]
            ephemeral=True,
        )

    async def open_vote_menu(self, interaction: discord.Interaction) -> None:
        uid = interaction.user.id
        if uid not in self.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        if self.phase != "vote":
            await interaction.response.send_message("التصويت خلص ⏰", ephemeral=True)
            return
        opts = [m for m in self.players if m.id != uid]
        await interaction.response.send_message(
            "🗳️ مين الجاسوس في رأيك؟",
            view=_MafiaPickView(self, "vote", opts, "اختار لاعب"),  # type: ignore[arg-type]
            ephemeral=True,
        )

    async def open_guess_menu(self, interaction: discord.Interaction) -> None:
        uid = interaction.user.id
        if uid not in self.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        if uid != self.spy_id:
            await interaction.response.send_message(
                "😅 الزرار ده للجاسوس بس (ومحدش هيعرف إنك دوست عليه).", ephemeral=True
            )
            return
        if self.phase not in ("talk", "vote", "lastchance"):
            await interaction.response.send_message("مش وقته دلوقتي ⏰", ephemeral=True)
            return
        warn = "🎯 فرصتك الأخيرة!" if self.phase == "lastchance" else "⚠️ غلطة واحدة = خسارة."
        await interaction.response.send_message(
            f"📍 اختار المكان اللي فاكره. {warn}", view=_SpyLocationView(self), ephemeral=True
        )

    # ───── استلام الاختيارات السرية ─────
    async def on_pick(self, interaction: discord.Interaction, action: str, target_id: int) -> None:
        uid = interaction.user.id

        async def reply(text: str) -> None:
            await interaction.response.edit_message(content=text, view=None)

        if uid not in self.by_id:
            await reply("إنت مش في اللعبة دي 😅")
            return
        if target_id not in self.by_id or target_id == uid:
            await reply("اختيار مش صحيح.")
            return
        name = self.by_id[target_id].display_name
        if action == "vote":
            if self.phase != "vote":
                await reply("التصويت خلص ⏰")
                return
            self.votes[uid] = target_id
            await reply(f"🗳️ صوّتّ ضد **{name}** (تقدر تغيّر صوتك قبل ما الوقت يخلص).")
            await self._refresh_vote_msg()
            if len(self.votes) >= len(self.players):
                self._wake.set()
            return
        if action == "accuse":
            if self.phase != "talk":
                await reply("الاتهام ممكن بس وقت التحقيق ⏰")
                return
            if self.accusation is not None:
                await reply("في اتهام شغال دلوقتي، استنى لما يخلص ⏳")
                return
            if uid in self.accusers:
                await reply("إنت استخدمت اتهامك خلاص 🙋")
                return
            self.accusers.add(uid)
            acc = _SpyAccusation(uid, target_id)
            self.accusation = acc
            await reply(f"🙋 اتهمت **{name}** — مستني تصويت الباقي.")
            acc.view = _SpyAccuseView(self)
            acc.msg = await self.channel.send(embed=self._accuse_embed(acc), view=acc.view)
            acc.task = asyncio.create_task(self._accuse_timeout(acc))
            return
        await reply("اختيار مش صحيح.")

    # ───── الاتهام بالإجماع ─────
    def _accuse_embed(self, acc: _SpyAccusation) -> discord.Embed:
        eligible = len(self.players) - 1
        return make_embed(
            "🙋 اتهام!",
            f"{self.mention(acc.by)} بيتهم {self.mention(acc.target)} إنه **الجاسوس**!\n"
            "لازم **كل** اللاعبين (ماعدا المتهم) يوافقوا، وأي رفض بيلغي الاتهام.\n"
            "⚠️ لو المتهم طلع بريء، الجاسوس هو اللي بيكسب!\n\n"
            f"📊 وافق **{len(acc.yes)}/{eligible}**\n"
            f"⏳ بينتهي <t:{acc.deadline}:R>",
            LOSE_COLOR,
        )

    async def _accuse_timeout(self, acc: _SpyAccusation) -> None:
        await asyncio.sleep(SPY_ACCUSE_SECONDS)
        if self.accusation is not acc:
            return
        self.accusation = None
        await self._edit_accusation(acc, "🙋 الاتهام اتلغى", "الوقت خلص من غير ما الكل يوافق ⏰")

    async def _edit_accusation(self, acc: _SpyAccusation, title: str, text: str, color: int = PUSH_COLOR) -> None:
        if acc.view is not None:
            acc.view.stop()
        if acc.msg is not None:
            try:
                await acc.msg.edit(embed=make_embed(title, text, color), view=None)
            except discord.HTTPException:
                pass

    async def on_accuse_vote(self, interaction: discord.Interaction, agree: bool) -> None:
        acc = self.accusation
        uid = interaction.user.id
        if acc is None or self.phase != "talk" or (acc.msg is not None and interaction.message is not None and interaction.message.id != acc.msg.id):
            await interaction.response.send_message("الاتهام ده خلص ⏰", ephemeral=True)
            return
        if uid not in self.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        if uid == acc.target:
            await interaction.response.send_message("إنت المتهم، مالكش صوت هنا 😅", ephemeral=True)
            return
        if not agree:
            self.accusation = None
            if acc.task is not None:
                acc.task.cancel()
            if acc.view is not None:
                acc.view.stop()
            await interaction.response.edit_message(
                embed=make_embed("🙋 الاتهام اتلغى", f"{interaction.user.mention} رفض الاتهام ضد {self.mention(acc.target)}.", PUSH_COLOR),
                view=None,
            )
            return
        acc.yes.add(uid)
        eligible = {p.id for p in self.players} - {acc.target}
        if acc.yes >= eligible:                           # إجماع
            self.accusation = None
            if acc.task is not None:
                acc.task.cancel()
            if acc.view is not None:
                acc.view.stop()
            self.phase = "resolve"
            self.accused = acc.target
            await interaction.response.edit_message(
                embed=make_embed("🙋 الكل وافق!", f"اتفقتوا كلكم على اتهام {self.mention(acc.target)}... 🥁", LOSE_COLOR),
                view=None,
            )
            self._wake.set()
            return
        await interaction.response.edit_message(embed=self._accuse_embed(acc), view=acc.view)

    # ───── تخمين المكان ─────
    async def on_guess(self, interaction: discord.Interaction, idx: int) -> None:
        async def reply(text: str) -> None:
            await interaction.response.edit_message(content=text, view=None)

        if interaction.user.id != self.spy_id:
            await reply("الزرار ده للجاسوس بس 😅")
            return
        if self.phase not in ("talk", "vote", "lastchance") or not (0 <= idx < len(self.pool)):
            await reply("الوقت خلص ⏰")
            return
        guess_name = f"{self.pool[idx][1]} {self.pool[idx][0]}"
        real_name = f"{self.location[1]} {self.location[0]}"
        if self.phase == "lastchance":
            if self.last_guess is not None:
                await reply("إنت خمّنت خلاص.")
                return
            self.last_guess = idx
            await reply(f"📍 خمّنت **{guess_name}**... 🤞")
            self._wake.set()
            return
        self.phase = "resolve"
        if idx == self.loc_idx:
            self.outcome = ("spy", f"الجاسوس كشف نفسه وخمّن المكان صح: **{real_name}** 🎯")
        else:
            self.outcome = ("players", f"الجاسوس كشف نفسه وخمّن **{guess_name}** بس المكان كان **{real_name}** ❌")
        await reply(f"📍 خمّنت **{guess_name}**... 🤞")
        self._wake.set()

    # ───── التصويت النهائي ─────
    def _vote_embed(self) -> discord.Embed:
        return make_embed(
            "🗳️ التصويت النهائي — مين الجاسوس؟",
            "الوقت خلص! دوس **صوّت** واختار اللي شاكك فيه (ينفع تغيّر صوتك قبل ما الوقت يخلص).\n"
            f"🎯 لازم واحد ياخد على الأقل نص الأصوات ({math.ceil(len(self.players) / 2)}) وإلا **اللعبة بتخلص من غير فايز**.\n"
            f"📊 صوّت **{len(self.votes)}/{len(self.players)}**\n"
            f"⏳ بينتهي <t:{int(time.time()) + SPY_VOTE_SECONDS}:R>",
        )

    async def _refresh_vote_msg(self) -> None:
        if self._vote_msg is not None:
            try:
                await self._vote_msg.edit(embed=self._vote_embed())
            except discord.HTTPException:
                pass

    async def final_vote(self) -> None:
        acc = self.accusation
        if acc is not None:                               # اتهام معلّق لما الوقت خلص
            self.accusation = None
            if acc.task is not None:
                acc.task.cancel()
            await self._edit_accusation(acc, "🙋 الاتهام اتلغى", "وقت التحقيق خلص ⏰")
        self.phase = "vote"
        self.votes = {}
        view = _SpyVoteView(self)
        self._vote_msg = await self.channel.send(embed=self._vote_embed(), view=view)
        if self.phase == "vote" and len(self.votes) < len(self.players):
            await self._wait(SPY_VOTE_SECONDS)
        view.stop()
        try:
            await self._vote_msg.edit(view=None)
        except discord.HTTPException:
            pass
        if self.phase != "vote":                          # الجاسوس خمّن في نص التصويت
            return
        self.phase = "resolve"
        target, counts = spy_verdict(self.votes, len(self.players))
        board = "\n".join(
            f"{self.mention(t)}: **{c}** صوت" for t, c in sorted(counts.items(), key=lambda kv: -kv[1])
        ) or "محدش صوّت."
        if target is None:
            self.outcome = ("draw", "التصويت ما جابش أغلبية واضحة (تعادل أو أصوات قليلة)، فمحدش اتشال 🤷")
            await self.channel.send(embed=make_embed("🗳️ نتيجة التصويت", f"{board}\n\n⚖️ مفيش أغلبية — **محدش اتشال**.", PUSH_COLOR))
        else:
            self.accused = target
            await self.channel.send(embed=make_embed("🗳️ نتيجة التصويت", f"{board}\n\n⚖️ الأغلبية اختارت {self.mention(target)}... 🥁"))

    # ───── الحسم ─────
    async def resolve_accused(self, accused_id: int) -> None:
        who = self.by_id[accused_id]
        if accused_id != self.spy_id:
            await self.channel.send(
                embed=make_embed(
                    "⚖️ اتهام غلط!",
                    f"{who.mention} اتشال... وطلع **بريء**! 😈 الجاسوس لعب عليكم.",
                    LOSE_COLOR,
                )
            )
            self.outcome = ("spy", f"الأبرياء اتهموا **{who.display_name}** وهو بريء")
            return
        self.phase = "lastchance"
        self.last_guess = None
        await self.channel.send(
            embed=make_embed(
                "🎯 الجاسوس اتكشف!",
                f"{who.mention} هو الجاسوس فعلًا! 🕵️\n"
                f"بس لسه معاه **فرصة أخيرة**: لو خمّن المكان صح هيكسب برضه.\n"
                f"الجاسوس: دوس **📍 خمّن المكان** ⏳ ({SPY_LAST_GUESS_SECONDS} ثانية)",
            )
        )
        if self.last_guess is None:
            await self._wait(SPY_LAST_GUESS_SECONDS)
        real_name = f"{self.location[1]} {self.location[0]}"
        if self.last_guess == self.loc_idx:
            self.outcome = ("spy", f"الجاسوس اتكشف بس خمّن المكان صح: **{real_name}** 🎯")
        elif self.last_guess is not None:
            guess_name = f"{self.pool[self.last_guess][1]} {self.pool[self.last_guess][0]}"
            self.outcome = ("players", f"الجاسوس اتكشف وخمّن **{guess_name}** بس المكان كان **{real_name}** ❌")
        else:
            self.outcome = ("players", "الجاسوس اتكشف ومخمّنش المكان في الوقت ⏰")

    async def cleanup(self) -> None:
        acc = self.accusation
        self.accusation = None
        if acc is not None:
            if acc.task is not None:
                acc.task.cancel()
            await self._edit_accusation(acc, "🙋 الاتهام اتلغى", "اللعبة خلصت.")
        if self._panel_view is not None:
            self._panel_view.stop()
        if self._panel_msg is not None:
            try:
                await self._panel_msg.edit(view=None)
            except discord.HTTPException:
                pass
        if self._turn_msg is not None:
            try:
                await self._turn_msg.delete()
            except discord.HTTPException:
                pass

    async def finish(self) -> None:
        self.phase = "done"
        await self.cleanup()
        kind, reason = self.outcome or ("draw", "اللعبة خلصت من غير نتيجة")
        name, emoji, _ = self.location
        spy = self.by_id[self.spy_id]
        roster = "\n".join(f"• {self.by_id[u].mention} — {r}" for u, r in self.roles.items())
        reveal = (
            f"📍 المكان كان: **{emoji} {name}**\n"
            f"🕵️ الجاسوس: {spy.mention}\n\n{roster}\n\n"
            f"❓ أسئلة اتسألت: **{self.questions}** • ⏱️ المدة: **{format_duration(time.monotonic() - self._t0)}**"
        )
        if kind == "players":
            innocents = [p for p in self.players if p.id != self.spy_id]
            await self.cog._award_team(self.lobby, innocents, "🎉 الأبرياء كشفوا الجاسوس!", f"{reason}\n\n{reveal}")
        elif kind == "spy":
            await self.cog._award_team(self.lobby, [spy], "🕵️ الجاسوس كسب!", f"{reason}\n\n{reveal}")
        else:
            await self.cog._refund_all(self.lobby)
            note = "والرهانات اترجعت لأصحابها 💰" if self.lobby.bet > 0 else "ولا خسارة ولا كسب 🤝"
            await self.channel.send(
                embed=make_embed(
                    "🕵️ الجاسوس — انتهت من غير فايز",
                    f"{reason}\n\n{reveal}\n\nمحدش كسب، {note}",
                    PUSH_COLOR,
                )
            )

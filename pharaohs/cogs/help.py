"""أمر المساعدة."""
from __future__ import annotations

from typing import TYPE_CHECKING

import io

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cards.base import render_limited
from pharaohs.cards.help_card import HELP_ADMIN_ROOTS, HELP_CATEGORIES, HELP_PAGES, render_help_card
from pharaohs.cogs.top import TOP_SHORTCUT
from pharaohs.config.core import (
    BALANCE_SHORTCUT,
    LEVEL_SHORTCUT,
    PROFILE_SHORTCUT,
    SERVER_SHORTCUT,
    SHOP_SHORTCUT,
    TRANSFER_SHORTCUT,
)
from pharaohs.config.economy import BANK_INTEREST_PERIOD, BANK_INTEREST_RATE, ROB_LUCK_CHANCE
from pharaohs.config.invest import INVEST_PORTFOLIO_SHORTCUT, INVEST_SHORTCUT
from pharaohs.config.games import (
    BLACKJACK_NAME,
    BOMB_NAME,
    COIN_NAME,
    CRASH_MAX,
    CRASH_NAME,
    DAHLEEZ_NAME,
    DUEL_NAME,
    FAZOURA_NAME,
    GENIUS_NAME,
    GROUP_LIST_NAME,
    HILO_NAME,
    KUTTWEET_NAME,
    KUTTWEET_SUFFIX,
    MAFIA_NAME,
    MATH_NAME,
    MEMORY_GROUP_NAME,
    MEMORY_NAME,
    RACE_NAME,
    RIDDLE_NAME,
    ROULETTE_NAME,
    RUSSIAN_NAME,
    SCRAMBLE_NAME,
    SEQUENCE_NAME,
    SLOTS_NAME,
    SPY_NAME,
    TRUTHDARE_NAME,
    TRIVIA_NAME,
    TYPING_NAME,
)
from pharaohs.games.crash import CRASH_MIN_AUTO
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


class HelpView(discord.ui.View):
    def __init__(self, cog: "HelpCommand", owner_id: int, key: str = "cmds") -> None:
        super().__init__(timeout=180)
        self.cog, self.owner_id, self.key = cog, owner_id, key
        self.message: discord.Message | None = None
        self._sync()

    def _sync(self) -> None:
        self.clear_items()
        for k, label in HELP_PAGES.items():
            btn: discord.ui.Button = discord.ui.Button(
                label=label, style=discord.ButtonStyle.primary if k == self.key else discord.ButtonStyle.secondary
            )
            btn.callback = self._make_callback(k)  # type: ignore[method-assign]
            self.add_item(btn)

    def _make_callback(self, key: str):
        async def callback(interaction: discord.Interaction) -> None:
            await interaction.response.defer()
            self.key = key
            self._sync()
            kwargs = await self.cog.build_page(key)
            await interaction.edit_original_response(view=self, attachments=kwargs.pop("attachments"), **kwargs)
        return callback

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("القائمة دي لصاحب الأمر، اكتب `/help` وجرّب بنفسك 🏺", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True  # type: ignore[union-attr]
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class HelpCommand(commands.Cog):
    """/help → صورة بكل الأوامر، البوت بيرسمها من الأوامر المسجّلة فعلًا (من غير ما تحتاج تعدّل صورة بإيدك)."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self._cache: dict[str, tuple[str, bytes]] = {}

    # ───── جمع الأوامر ─────
    def _slash_sections(self) -> list[tuple[str, list[tuple[str, str]]]]:
        found: dict[str, tuple[str, str]] = {}
        for c in self.bot.tree.walk_commands():
            if not isinstance(c, app_commands.Command):
                continue
            name = c.qualified_name
            if name.split(" ")[0] in HELP_ADMIN_ROOTS or c.default_permissions is not None:
                continue
            params = " ".join(
                (f"<{p.display_name}>" if p.required else f"[{p.display_name}]") for p in c.parameters[:3]
            )
            found[name] = (f"/{name} {params}".strip(), c.description or "")
        sections: list[tuple[str, list[tuple[str, str]]]] = []
        used: set[str] = set()
        for head, names in HELP_CATEGORIES:
            rows = [found[n] for n in names if n in found]
            used.update(n for n in names if n in found)
            if rows:
                sections.append((head, rows))
        rest = [found[n] for n in sorted(found) if n not in used]
        if rest:
            sections.append(("أوامر تانية", rest))
        return sections

    @staticmethod
    def _chat_sections() -> list[tuple[str, list[tuple[str, str]]]]:
        return [
            ("اختصارات الشات", [
                (f"{PROFILE_SHORTCUT} @عضو", "كارت البروفايل بتاعك أو بتاع عضو"),
                (SERVER_SHORTCUT, "بطاقة السيرفر: أهم المعلومات في صورة"),
                (f"{LEVEL_SHORTCUT} @عضو", "كارت المستوى الأسبوعي بتاعك أو بتاع عضو"),
                (f"{BALANCE_SHORTCUT} @عضو", "كارت حسابك في البنك: المحفظة والبنك والفايدة القادمة (أو بتاع عضو)"),
                (f"{TRANSFER_SHORTCUT} @عضو 100", "حوّل عملات لعضو (فيه ضريبة) • تقبل الوحدات: 1k و1.5k و1m"),
                ("ايداع 500", f"ودّع فلوس في البنك (فايدة {BANK_INTEREST_RATE * 100:g}% {BANK_INTEREST_PERIOD} وآمنة من السرقة) • «ايداع الكل» بيودّع كل محفظتك"),
                ("سحب 500", "اسحب من البنك لمحفظتك • «سحب الكل» بيسحب كل اللي في البنك"),
                ("سرقه @عضو", f"حاول تسرق من محفظة عضو: فرصة نجاح {ROB_LUCK_CHANCE * 100:g}% وإلا بتتقفش وبتدفع غرامة (فلوس البنك آمنة)"),
                (INVEST_SHORTCUT, "بورصة الفراعنة: استثمر في الدول والذهب والنفط وبيتكوين"),
                (f"{INVEST_PORTFOLIO_SHORTCUT} @عضو", "محفظتك الاستثمارية (أو بتاعة عضو): الأرباح والخسائر"),
                (SHOP_SHORTCUT, "افتح متجر الفراعنة في الشات"),
                (TOP_SHORTCUT, "لوحة الصدارة والبوديوم"),
                (GROUP_LIST_NAME, "قائمة كل الألعاب بالتفصيل"),
                ("afk السبب", "تفعيل وضع الغياب على حسابك في جميع السيرفرات"),
                ("afk 30m السبب", "غياب بمدة محددة (30m أو 2h أو 1d) وتعود تلقائيًا بعد انتهائها"),
            ]),
            ("ألعاب فردية", [
                (f"{SLOTS_NAME} 100", "سلوتس الذاكرة: احفظ الرموز واضغطها بالترتيب"),
                (f"{BLACKJACK_NAME} 100", "بلاك جاك المهارة: اختار أوراق مجموعها أقرب لـ 21"),
                (f"{ROULETTE_NAME} 100", "روليت الاستنتاج: خمّن الرقم السري بالتلميحات"),
                (f"{MATH_NAME} 100", "حساب سريع: 3 مسائل حسابية"),
                (f"{COIN_NAME} 100", "رمي العملة: صورة ولا كتابة (حظ)"),
                (f"{HILO_NAME} 100", "أعلى أو أقل: كمّل السلسلة أو اسحب مكسبك"),
                (f"{CRASH_NAME} 100", "الصاروخ: اسحب قبل ما ينفجر"),
                (f"{CRASH_NAME} 100 2", f"الصاروخ بسحب تلقائي عند مضاعف تحدده (من ×{CRASH_MIN_AUTO:g} لـ ×{CRASH_MAX:g})"),
                (f"{DAHLEEZ_NAME} 100", "الدهليز: 3 أبواب في كل غرفة وفخ واحد، اختار الآمن واسحب قبل الفخ"),
                (f"{DUEL_NAME} @عضو 100", "تحدي عضو بالعملات: حجر ورقة مقص / سباق / تخمين / سؤال (انت بتختار النوع)"),
            ]),
            ("ألعاب ذكاء فردية", [
                (f"{RIDDLE_NAME} 100", "لغز واحد، لو جاوبت صح بتضاعف رهانك"),
                (f"{SEQUENCE_NAME} 100", "3 متتاليات أرقام كمّلها"),
                (f"{MEMORY_NAME} 100", "احفظ الأرقام في 5 جولات بتصعب"),
            ]),
            ("ألعاب جماعية", [
                (f"{RACE_NAME} 100", "سباق جمال، والفايز ياخد كل الرهانات"),
                (f"{BOMB_NAME} 100", "قنبلة موقوتة، آخر ناجي يكسب"),
                (f"{TYPING_NAME} 100", "أسرع واحد يكتب أو يحسب"),
                (f"{RUSSIAN_NAME} 100", "روليت روسي"),
                (f"{FAZOURA_NAME} 100", "أسرع واحد يحل الفزورة"),
                (f"{SCRAMBLE_NAME} 100", "رتّب الحروف المبعثرة"),
                (f"{TRIVIA_NAME} 100", "أسئلة معلومات بأزرار"),
                (f"{MEMORY_GROUP_NAME} 100", "اللي يغلط يطلع، آخر ناجي يكسب"),
                (f"{GENIUS_NAME} 100", "كمّل المتتالية الرقمية"),
                (f"{MAFIA_NAME} 100", "مافيا: اكشفوا المافيا بالتصويت (5-12 لاعب، الرهان اختياري)"),
                (f"{SPY_NAME} 100", "جاسوس: اكشفوه أو اخدعوا الباقي، وممكن تخلص من غير فايز (4-10)"),
                (f"{TRUTHDARE_NAME}", "صراحة وتحدي 🌶️: أسئلة جريئة ومحرجة بتناسب الولد والبنت، والباقي يحكموا (2-10، مجانية)"),
                (f"{KUTTWEET_NAME} {KUTTWEET_SUFFIX}", "كت تويت 🐦: تويت كل جولة، اكتب إجابتك سرًا وصوّتوا لأحلى واحدة (1-10، مجانية، والاختصار -كت)"),
            ]),
        ]

    def _page(self, key: str) -> tuple[str, str, list[tuple[str, list[tuple[str, str]]]], str]:
        if key == "chat":
            return (
                "الألعاب واختصارات الشات", "بتتكتب في الشات كرسالة عادية من غير سلاش",
                self._chat_sections(), "الرهان بيتخصم الأول، والجماعي محتاج لاعبين تانيين ينضموا للغرفة",
            )
        return (
            "أوامر بوت الفراعنة", "كل أوامر السلاش اللي تحتاجها في مكان واحد",
            self._slash_sections(), "أوامر الإدارة مش ظاهرة هنا، وهي لأصحاب الصلاحيات بس",
        )

    async def build_page(self, key: str) -> dict:
        """kwargs جاهزة للإرسال/التعديل: embed + attachments (صورة مرسومة، أو Embed نصي لو الرسم مش متاح)."""
        title, subtitle, sections, footer = self._page(key)
        embed = make_embed("𓂀 " + title, subtitle)
        png: bytes | None = None
        if CARD_AVAILABLE and sections:
            sig = repr((title, sections, footer))
            cached = self._cache.get(key)
            if cached and cached[0] == sig:
                png = cached[1]
            else:
                try:
                    png = await render_limited(render_help_card, title, subtitle, sections, footer)
                    self._cache[key] = (sig, png)
                except Exception:
                    log.exception("Help card rendering failed, falling back to embed")
        if png:
            embed.description = None
            embed.set_image(url="attachment://help.png")
            return {"embed": embed, "attachments": [discord.File(io.BytesIO(png), filename="help.png")]}
        for head, rows in sections:   # بديل نصي
            embed.add_field(name=head, value="\n".join(f"`{c}` — {d}" for c, d in rows)[:1024], inline=False)
        embed.set_footer(text=footer)
        return {"embed": embed, "attachments": []}

    @app_commands.command(name="help", description="كل أوامر بوت الفراعنة في صورة واحدة")
    async def help(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        view = HelpView(self, interaction.user.id)
        kwargs = await self.build_page("cmds")
        files = kwargs.pop("attachments")
        view.message = await interaction.followup.send(view=view, files=files, wait=True, **kwargs)

"""لعبة صراحة وتحدي (جماعية ومجانية، من غير رهان)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import random
import re

import discord

from pharaohs.config.games import (
    TD_BOLD_CHANCE,
    TD_BOY_ROLES,
    TD_GIRL_ROLES,
    TD_ANSWER_SECONDS,
    TD_DARE_POINTS,
    TD_MAX_IDLE_TURNS,
    TD_PICK_SECONDS,
    TD_ROUNDS_PER_PLAYER,
    TD_TRUTH_POINTS,
    TD_VOTE_SECONDS,
)
from pharaohs.games.duel import PUSH_COLOR
from pharaohs.logsetup import log
from pharaohs.utils.guild_settings import role_ids as guild_role_ids
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.cogs.group_games import GroupGames
    from pharaohs.games.lobby import GroupLobbyView


# ═════════════════════════════ المحتوى ═════════════════════════════
# القايمتين دول عاديين ونضاف ومناسبين للكل. الجريء والمحرج في الأقسام اللي تحت (🌶️).
TRUTHS: list[str] = [
    "إيه أغرب حاجة عملتها وإنت لوحدك ومحدش شافك؟",
    "إيه آخر كذبة كدبتها؟ وعلى مين؟",
    "إيه أكتر أكلة بتكرهها بس بتاكلها عشان محدش يزعل؟",
    "لو هتعيش سنة واحدة في عالم مانهوا، هتختار أنهي عالم؟ وليه؟",
    "إيه أكتر موقف محرج حصلك في المدرسة أو الشغل؟",
    "إيه أكتر حاجة بتأجلها دايمًا ومش بتعملها؟",
    "مين أكتر شخص في السيرفر ده بتحس إنه مضحك؟",
    "إيه آخر حاجة بحثت عنها في جوجل؟",
    "لو هتمسح تطبيق واحد من موبايلك للأبد، هيكون إيه؟",
    "إيه أسوأ هدية جاتلك في حياتك؟",
    "إيه الحاجة اللي لو رجع بيك الزمن كنت هتغيّرها؟",
    "إيه أكتر لعبة أو مانهوا أدمنتها لدرجة نسيت الأكل؟",
    "إيه أغرب عادة عندك؟",
    "لو ممكن تبقى شخصية من أي أنمي أو مانهوا، هتبقى مين؟",
    "إيه أكتر حاجة بتخوّفك؟",
    "إيه أطول مدة قعدتها صاحي من غير نوم؟ وكنت بتعمل إيه؟",
    "إيه أكتر كلمة بتقولها كتير في الكلام؟",
    "لو معاك فلوس من غير حدود ليوم واحد، هتعمل بيها إيه؟",
    "إيه أكتر حاجة ندمت إنك اشتريتها؟",
    "مين أكتر شخص بتسمع كلامه في حياتك؟",
    "إيه أسوأ ميزة في شخصيتك من وجهة نظرك؟",
    "إيه أكتر موقف ضحكت فيه في وقت غلط؟",
    "إيه أول حاجة بتعملها لما تصحى من النوم؟",
    "لو هتاكل أكلة واحدة بس لباقي حياتك، هتكون إيه؟",
    "إيه أكتر شخصية في مانهوا شفتها أو قريتها بتحبها وليه؟",
    "إيه أغرب حلم حلمت بيه؟",
    "إيه أكتر حاجة بتضايقك في الناس؟",
    "إيه آخر مرة بكيت فيها من الضحك؟ وكان على إيه؟",
    "لو هتختار قوة خارقة واحدة، هتختار إيه؟",
    "إيه أكتر حاجة بتحب تعملها في وقت الفراغ ومحدش يعرفها عنك؟",
    "إيه أصعب قرار أخدته السنة دي؟",
    "إيه أكتر حاجة بتفتخر بيها في نفسك؟",
    "لو هتسافر لأي بلد دلوقتي، هتروح فين؟",
    "إيه أكتر حاجة بتخليك تتعصب بسرعة؟",
    "إيه أكتر مسلسل أو فيلم شفته أكتر من مرة؟",
    "إيه أوحش أغنية بتسمعها وإنت عارف إنها وحشة؟",
    "لو هتغيّر اسمك، هتختار اسم إيه؟",
    "إيه أكتر شخص في السيرفر ده بتتمنى تتعرف عليه أكتر؟",
    "إيه الحاجة اللي بتقولها إنك بتعرف تعملها وإنت في الحقيقة مش شاطر فيها؟",
    "إيه أكتر لحظة حسيت فيها بالفخر؟",
    "لو اتحبست في أوضة ساعة مع شخص واحد من السيرفر، تختار مين؟",
    "إيه أكتر إيموجي بتستخدمه كتير؟",
    "إيه أكتر كلمة بتتلخبط في نطقها أو كتابتها؟",
    "لو هتكتب كتاب عن حياتك، هتسميه إيه؟",
    "إيه أكتر حاجة نفسك تتعلمها بس لسه مبدأتش؟",
    "إيه أطول وقت قعدته على الموبايل في يوم واحد؟",
    "لو هتقدر ترجع لعمر معين لمدة يوم، هتختار كام؟",
]

DARES: list[str] = [
    "اكتب جملة كاملة من غير ما تستخدم حرف الألف.",
    "ابعت ٥ إيموجي بس توصف بيهم يومك، والباقي يفسّروه.",
    "اكتب اسم مانهوا أو أنمي بالإيموجي بس، والباقي يخمّنوه.",
    "اكتب رسالة كاملة بالكابس لوك وبصوت عالي: «أنا أحلى حد في السيرفر».",
    "قلّد طريقة كلام واحد من الأعضاء في رسالة، والباقي يخمّنوا مين.",
    "اكتب شعر ٤ سطور في الأكل المفضل عندك.",
    "اكتب اسمك بالعكس، وبعدين اكتب اسم أقرب صاحب ليك بالعكس برضه.",
    "ابعت أغرب ستيكر أو إيموجي عندك وفسّر ليه اخترته.",
    "اكتب جملة من ٥ كلمات كل كلمة فيها تبدأ بحرف مختلف.",
    "اكتب إعلان تجاري مضحك لمنتج من اختيارك في ٣ جمل.",
    "اتكلم لمدة ٣ رسايل ورا بعض كأنك مذيع نشرة أخبار.",
    "اكتب رسالة وكل كلمة فيها بتنتهي بحرف الميم.",
    "اختار عضو ووصفه في ٣ كلمات حلوة، والعضو يرد عليك بكلمة واحدة.",
    "اكتب أطول كلمة تعرفها بالعربي، والباقي يصوّتوا لو هي حقيقية.",
    "اوصف يومك امبارح كأنه مشهد من مانهوا أكشن في ٣ جمل.",
    "اكتب نكتة، ولو محدش ضحك تكتب واحدة تانية.",
    "ابعت رسالة بصوت الروبوت: كل حرف بينه نقطة. مثال: «أ.ن.ا ر.و.ب.و.ت».",
    "اكتب اسم ٥ دول بأسرع ما تقدر وإنت مش بتكرر حرف أول.",
    "اتكلم كأنك فرعون قديم في رسالتين.",
    "اكتب وصف لنفسك كأنك شخصية شريرة في أنمي.",
    "اختار أي حاجة قدامك واكتب عنها قصة قصيرة في ٣ جمل.",
    "اكتب رسالة وإنت مغمّض عينيك، وسيبها زي ما طلعت من غير تعديل.",
    "اكتب رسالة وكلها قافية واحدة، ٤ جمل على الأقل.",
    "جاوب على السؤال الجاي بس بإيموجي: إيه أكتر حاجة بتحبها؟",
    "اتكلم لمدة ٣ رسايل وكل رسالة لازم تنتهي بكلمة «يا باشا».",
    "اكتب أغرب اسم ممكن تسمي بيه قطة أو كلب.",
    "ارسم حاجة بالإيموجي (بيت، شجرة، وش...) والباقي يخمّنوا.",
    "اكتب لقب جديد لـ ٣ أعضاء في الروم، والأحسن يتصوّت عليه.",
    "اكتب ٣ حاجات حلوة عن نفسك من غير ما تتواضع.",
    "اكتب رسالة وكل كلمة فيها حرفين بس.",
    "اتخيل إنك داخل مطعم واطلب أكل بأسلوب مبالغ فيه في رسالة واحدة.",
    "اعمل مدح لشخصية شريرة في مانهوا بتحبها.",
    "اكتب أول ٣ حاجات تيجي في بالك لما تسمع كلمة «فرعون».",
    "اكتب رسالة وإنت بتتخيل إنك قطة بتحاول تقنع صاحبها يديها أكل.",
    "اختار عضو واكتب له شعر مدح قصير (سطرين).",
    "اكتب حكمة من تأليفك كأنك فيلسوف عظيم.",
    "اكتب اختراع غريب نفسك يتخترع وقول هيعمل إيه.",
    "اتكلم لمدة ٣ رسايل بلهجة صعيدية.",
    "اتكلم لمدة ٣ رسايل بلهجة إسكندرانية.",
    "اكتب الحروف الأبجدية العربية كلها في رسالة واحدة بأسرع ما تقدر.",
    "اكتب جملة بتعبّر عن معنى وأول حرف في كل كلمة فيها بالترتيب الأبجدي (أ، ب، ت...).",
    "اختار فيلم أو مسلسل واكتب ملخصه في جملة واحدة من غير ما تقول اسمه.",
    "اكتب سيناريو من ٣ جمل لفيلم رعب بس كوميدي.",
    "قول اسم صاحبك المفضل في الروم وليه بتحبه (٣ جمل).",
]


# ═════════════════════════ 🌶️ الجريء والمحرج ═════════════════════════
# جريء ومحرج بس من غير إسفاف: مفيش ألفاظ خارجة ولا حاجات جنسية صريحة.
BOLD_TRUTHS: list[str] = [
    "إيه أكتر موقف محرج حصلك قدام ناس كتير ولسه بتفتكره لحد النهارده؟",
    "إيه أكتر كذبة كبيرة كدبتها ومحدش اكتشفها لحد دلوقتي؟",
    "حد من السيرفر ده اتضايقت منه جدًا بس مقولتلوش؟ مين؟",
    "إيه أكتر حاجة بتعملها على النت وإنت مكسوف حد يعرفها؟",
    "لو موبايلك اتفتح قدام كل الناس، إيه أكتر حاجة هتتفضح فيها؟",
    "إيه أكتر رسالة بعتها وبعدين ندمت وعايز تمسحها؟",
    "إيه أكتر حاجة بتغير منها في حد من صحابك؟",
    "اتعرضت لموقف اتكسفت فيه من أهلك بسبب حاجة على النت؟ إيه اللي حصل؟",
    "إيه أكتر سر عندك ولو اتعرف هتتحرج جدًا؟ (قول تلميح بس لو مش عايز تقوله كله)",
    "آخر مرة عيطت فيها كانت بسبب إيه؟ ومحدش كان يعرف؟",
    "مين أكتر واحد في السيرفر ده بتحس إنه شخصيته مصطنعة؟",
    "إيه أكتر حاجة عملتها عشان تلفت نظر حد؟",
    "إيه أوحش حاجة قلتها عن حد من ورا ضهره؟",
    "لو هتقدر تمسح موقف واحد من ذاكرة الكل، هيكون إيه؟",
    "إيه أغرب حاجة سمعت عن نفسك من ورا ضهرك؟",
    "حد في السيرفر ده بتحس إنه بيحبك أو معجب بيك؟ مين؟",
    "لو اتحط عليك تصويت: مين أكتر واحد في الروم دي مش هتقدر تستحمله؟",
    "إيه أكتر حاجة بتخبيها عن صحابك؟",
    "لو هتختار واحد من الموجودين تتجوزه عشان فلوسه أو شهرته، مين؟ (هزار 😅)",
    "إيه آخر حاجة اتخانقت عليها مع حد؟ ومين الغلطان فعلاً؟",
    "إيه الشيء اللي بتعمله دايمًا وبتنكر إنك بتعمله؟",
    "مين أكتر حد في الروم دي ماتعرفش ليه بتحبه أو بتكرهه؟",
    "إيه أكتر حاجة بتحسسك بالغيرة؟",
    "لو اتخيرت تقطع علاقتك بواحد من الموجودين، تختار مين وليه؟",
    "كام مرة اتحرجت وبعدين عملت نفسك مش فارق معاك؟ احكي آخر مرة.",
]

BOLD_TRUTHS_BOY: list[str] = [
    "إيه أكتر موقف اتكسفت فيه من بنت؟",
    "عمرك رفضت بنت أو اترفضت منها؟ احكي اللي حصل.",
    "إيه أكتر حاجة بتخليك تتوتر لما تكلم بنت؟",
    "إيه أغرب حاجة عملتها عشان تعجب بنت؟",
    "لو بنت من الموجودين طلبت منك حاجة صعبة، هتعمل إيه؟ ومين البنت؟ (من غير أسماء لو مكسوف)",
    "إيه أكتر صفة بتدور عليها في البنت اللي هتتجوزها؟",
    "إيه أكتر حاجة بتخليك تغير على اللي بتحبها؟",
    "عمرك كدبت على بنت عشان تتجنب موقف؟ إيه هو؟",
    "إيه أكتر شيء بتخاف تتقاله من بنت؟",
    "بتتأثر بكلام الشباب أكتر ولا البنات؟ وإيه أكتر حاجة بتعمل لها حساب؟",
    "إيه أكتر حاجة ندمت إنك قلتها لصاحبك أو صحبتك؟",
    "إيه أكتر حاجة بتحس إنها بتقلل من رجولتك لو اتعرفت؟ (قولها بصراحة)",
    "لو هتقول لبنت من اللي في الروم رأيك في شخصيتها بصراحة، هتقول إيه؟",
    "إيه أكتر حاجة بتعملها قدام المراية ومكسوف حد يشوفك؟",
]

BOLD_TRUTHS_GIRL: list[str] = [
    "إيه أكتر موقف اتكسفتي فيه من ولد؟",
    "عمرك رفضتي ولد أو اترفضتي منه؟ احكي اللي حصل.",
    "إيه أكتر حاجة بتخليكي تتوتري لما تكلمي ولد؟",
    "إيه أغرب حاجة عملتيها عشان تلفتي نظر حد؟",
    "إيه أكتر صفة بتدوري عليها في الشاب اللي هتتجوزيه؟",
    "إيه أكتر حاجة بتخليكي تغيري على اللي بتحبيه؟",
    "عمرك كدبتي على ولد عشان تتجنبي موقف؟ إيه هو؟",
    "إيه أكتر شيء بتخافي تتقالك من ولد؟",
    "إيه أكتر حاجة ندمتي إنك قلتيها لصاحبتك؟",
    "لو هتقولي لولد من اللي في الروم رأيك في شخصيته بصراحة، هتقولي إيه؟",
    "إيه أكتر حاجة بتعمليها قدام المراية ومكسوفة حد يشوفك؟",
    "إيه أكتر حاجة بتضايقك في تعامل الولاد معاكي؟",
    "إيه أكتر كلمة بتتقالك وبتحسي إنك اتحرجتي منها؟",
    "لو ولد من الموجودين اتقدملك، هتقبلي ولا هترفضي؟ وليه؟ (من غير أسماء لو مكسوفة)",
]

BOLD_DARES: list[str] = [
    "اكتب آخر رسالة بعتها لحد على الخاص في الشات (من غير اسمه).",
    "اختار واحد من الروم وقوله بصراحة إيه أكتر حاجة بتضايقك فيه، بأدب.",
    "اعترف بحاجة محرجة عملتها السنة دي في رسالة واحدة.",
    "اكتب أول اسم تيجي في بالك لما أقولك: «مين أكتر واحد بتحبه هنا؟»",
    "غيّر اللقب بتاعك لحاجة محرجة وسيبه لحد ما اللعبة تخلص.",
    "اكتب رسالة اعتذار درامية لواحد من الروم عن حاجة عملتها فيه (حتى لو هزار).",
    "ابعت آخر ٣ حاجات بحثت عنها في جوجل (اللي تقدر تقولها).",
    "اكتب أسوأ رسالة حب ممكن تتكتب، والباقي يصوّتوا على أسخف جملة فيها.",
    "اتكلم لمدة ٣ رسايل كأنك بتعترف بجريمة غريبة وإنت فخور بيها.",
    "اكتب لـ٣ أعضاء رأيك فيهم بكلمة واحدة لكل واحد، من غير مجاملة.",
    "قول أكتر حاجة بتخاف الناس تعرفها عنك، أو اكتب تلميح ليها والباقي يخمّنوا.",
    "اعمل اعتراف درامي: «أنا آسف إني...» وكمّل بأغرب حاجة تيجي في بالك.",
]

BOLD_DARES_BOY: list[str] = [
    "اكتب رسالة مدح درامية لبنت من الروم زي ما بتعمل الشعراء (في إطار الاحترام والهزار).",
    "اكتب كلمة حلوة لأول بنت تظهر في الشات بعد رسالتك، بأدب وهزار.",
    "اكتب ٣ حاجات بتحبها في شخصية البنات عمومًا، من غير مبالغة.",
]

BOLD_DARES_GIRL: list[str] = [
    "اكتبي رسالة مدح درامية لولد من الروم زي ما بتعمل الشاعرات (في إطار الاحترام والهزار).",
    "اكتبي كلمة حلوة لأول ولد يظهر في الشات بعد رسالتك، بأدب وهزار.",
    "اكتبي ٣ حاجات بتحبيها في شخصية الشباب عمومًا، من غير مبالغة.",
]


def _tokens(name: str) -> set[str]:
    return {t.lower() for t in re.findall(r"\w+", name)}


def detect_gender(member: discord.Member) -> str | None:
    """بيرجّع "boy" أو "girl" حسب رولات اللاعب، أو None لو مش واضح (أو لو معاه الاتنين).
    لو السيرفر ظبّط الرولات بـ /setup roles بيتّحدد بيها (IDs) وإلا بيستخدم TD_BOY_ROLES / TD_GIRL_ROLES.
    """
    gid = getattr(getattr(member, "guild", None), "id", None)
    boy_set, girl_set = guild_role_ids(gid, "td_boy"), guild_role_ids(gid, "td_girl")
    if boy_set or girl_set:
        have = {r.id for r in getattr(member, "roles", [])}
        is_b, is_g = bool(have & boy_set), bool(have & girl_set)
        return None if is_b == is_g else ("boy" if is_b else "girl")
    boy_ids = {r for r in TD_BOY_ROLES if isinstance(r, int)}
    girl_ids = {r for r in TD_GIRL_ROLES if isinstance(r, int)}
    boy_names = {str(r).lower() for r in TD_BOY_ROLES if not isinstance(r, int)}
    girl_names = {str(r).lower() for r in TD_GIRL_ROLES if not isinstance(r, int)}
    is_boy = is_girl = False
    for role in getattr(member, "roles", []):
        toks = _tokens(role.name)
        if role.id in boy_ids or (toks & boy_names) or role.name.lower() in boy_names:
            is_boy = True
        if role.id in girl_ids or (toks & girl_names) or role.name.lower() in girl_names:
            is_girl = True
    if is_boy == is_girl:
        return None
    return "boy" if is_boy else "girl"


# ═════════════════════════════ الأزرار ═════════════════════════════
class _PickView(discord.ui.View):
    """اللي عليه الدور بيختار صراحة أو تحدي (أو يعدّي). صاحب الغرفة يقدر ينهي اللعبة."""

    def __init__(self, game: "TruthDareGame", player: discord.Member) -> None:
        super().__init__(timeout=TD_PICK_SECONDS)
        self.game = game
        self.player = player
        self.choice: str | None = None

    async def _take(self, interaction: discord.Interaction, choice: str) -> None:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message("مش دورك دلوقتي 😅", ephemeral=True)
            return
        self.choice = choice
        await interaction.response.defer()
        self.stop()

    @discord.ui.button(label="صراحة", emoji="🗣️", style=discord.ButtonStyle.primary)
    async def truth(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._take(interaction, "truth")

    @discord.ui.button(label="تحدي", emoji="🔥", style=discord.ButtonStyle.danger)
    async def dare(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._take(interaction, "dare")

    @discord.ui.button(label="عدّي دوري", emoji="⏭️", style=discord.ButtonStyle.secondary)
    async def skip(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._take(interaction, "skip")

    @discord.ui.button(label="إنهاء اللعبة", emoji="🛑", style=discord.ButtonStyle.secondary)
    async def end(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id != self.game.lobby.host.id:
            await interaction.response.send_message("بس صاحب الغرفة يقدر ينهي اللعبة.", ephemeral=True)
            return
        self.choice = "end"
        await interaction.response.defer()
        self.stop()


class _DoneView(discord.ui.View):
    """مرحلة التنفيذ: التحدي بيتأكد بزر «نفّذت»، والصراحة بتتأكد برد مكتوب. وللاتنين زر استسلام."""

    def __init__(self, player: discord.Member, kind: str) -> None:
        super().__init__(timeout=TD_ANSWER_SECONDS + 5)
        self.player = player
        self.result: str | None = None
        if kind == "truth":
            self.remove_item(self.done)   # الصراحة بتخلص برسالة مكتوبة مش بزرار

    async def _check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message("ده مش دورك 😅", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="نفّذت", emoji="✅", style=discord.ButtonStyle.success)
    async def done(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if await self._check(interaction):
            self.result = "done"
            await interaction.response.defer()
            self.stop()

    @discord.ui.button(label="استسلم", emoji="🏳️", style=discord.ButtonStyle.secondary)
    async def giveup(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if await self._check(interaction):
            self.result = "giveup"
            await interaction.response.defer()
            self.stop()


class _VoteView(discord.ui.View):
    """باقي اللاعبين بيحكموا: إجابة/تنفيذ مقنع ولا لأ. بيخلص بدري لو الكل صوّت."""

    def __init__(self, voters: set[int]) -> None:
        super().__init__(timeout=TD_VOTE_SECONDS)
        self.voters = voters
        self.votes: dict[int, bool] = {}

    async def _vote(self, interaction: discord.Interaction, ok: bool) -> None:
        if interaction.user.id not in self.voters:
            await interaction.response.send_message("التصويت للاعبين التانيين بس 🙂", ephemeral=True)
            return
        self.votes[interaction.user.id] = ok
        await interaction.response.send_message("اتسجّل صوتك ✅", ephemeral=True)
        if len(self.votes) >= len(self.voters):
            self.stop()

    @discord.ui.button(label="مقنع", emoji="👍", style=discord.ButtonStyle.success)
    async def yes(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._vote(interaction, True)

    @discord.ui.button(label="مش مقنع", emoji="👎", style=discord.ButtonStyle.danger)
    async def no(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._vote(interaction, False)

    def approved(self) -> tuple[bool, int, int]:
        yes = sum(1 for v in self.votes.values() if v)
        no = len(self.votes) - yes
        return yes >= no, yes, no   # التعادل أو عدم التصويت = مقبول


# ═════════════════════════════ اللعبة ═════════════════════════════
class TruthDareGame:
    def __init__(self, cog: "GroupGames", lobby: "GroupLobbyView") -> None:
        assert lobby.message
        self.cog = cog
        self.lobby = lobby
        self.channel = lobby.message.channel
        self.order: list[discord.Member] = list(lobby.players.values())
        random.shuffle(self.order)
        self.scores: dict[int, int] = {m.id: 0 for m in self.order}
        self.truths: dict[int, int] = {m.id: 0 for m in self.order}
        self.dares: dict[int, int] = {m.id: 0 for m in self.order}
        self._pools: dict[str, list[str]] = {}   # قوايم معاد خلطها، بتتسحب منها عشان السؤال ميتكررش

    def _draw(self, key: str, src: list[str]) -> str:
        pool = self._pools.setdefault(key, [])
        if not pool:
            pool.extend(random.sample(src, len(src)))
        return pool.pop()

    def _next(self, kind: str, player: discord.Member) -> tuple[str, bool]:
        """بيرجّع (النص، هل جريء). الجريء بيتفصّل على جنس اللاعب (ولد/بنت) حسب الرول."""
        gender = detect_gender(player)
        bold = random.random() < TD_BOLD_CHANCE
        if kind == "truth":
            normal, bold_all, boy, girl = TRUTHS, BOLD_TRUTHS, BOLD_TRUTHS_BOY, BOLD_TRUTHS_GIRL
        else:
            normal, bold_all, boy, girl = DARES, BOLD_DARES, BOLD_DARES_BOY, BOLD_DARES_GIRL
        if not bold:
            return self._draw(f"{kind}:normal", normal), False
        extra = boy if gender == "boy" else girl if gender == "girl" else []
        return self._draw(f"{kind}:bold:{gender}", bold_all + extra), True

    def _scoreboard(self) -> str:
        ranked = sorted(self.order, key=lambda m: (-self.scores[m.id], -(self.truths[m.id] + self.dares[m.id])))
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, m in enumerate(ranked):
            tag = medals[i] if i < 3 else f"`{i + 1}.`"
            lines.append(f"{tag} {m.mention} — **{self.scores[m.id]}** نقطة (🗣️ {self.truths[m.id]} • 🔥 {self.dares[m.id]})")
        return "\n".join(lines)

    async def run(self) -> None:
        self.lobby.paid_out = True   # لعبة مجانية: مفيش رهانات تترجع أو تتدفع
        n = len(self.order)
        total_turns = n * TD_ROUNDS_PER_PLAYER
        await self.channel.send(embed=make_embed(
            "🎭 صراحة وتحدي بدأت!",
            f"**{total_turns}** دور، كل واحد بيختار **صراحة** 🗣️ (+{TD_TRUTH_POINTS}) أو **تحدي** 🔥 (+{TD_DARE_POINTS}).\n"
            "بعد كل دور باقي اللاعبين بيحكموا: مقنع ولا لأ. اللي يخلّص بأعلى نقاط هو **ملك الصراحة** 👑\n\n"
            f"الترتيب: {' ← '.join(m.display_name for m in self.order)}",
            PUSH_COLOR,
        ))
        await asyncio.sleep(3)

        idle = 0
        reason = ""
        for turn in range(total_turns):
            player = self.order[turn % n]
            if self.channel.guild.get_member(player.id) is None:   # type: ignore[union-attr]
                continue   # اللاعب خرج من السيرفر
            outcome = await self._turn(player, turn + 1, total_turns)
            if outcome == "end":
                reason = "صاحب الغرفة أنهى اللعبة 🛑"
                break
            idle = idle + 1 if outcome == "idle" else 0
            if idle >= TD_MAX_IDLE_TURNS:
                reason = "اللعبة اتقفلت لإن محدش بيتفاعل 😴"
                break
            await asyncio.sleep(2)
        await self._finish(reason)

    async def _turn(self, player: discord.Member, num: int, total: int) -> str:
        """بيرجّع: done | rejected | giveup | skip | idle | end."""
        view = _PickView(self, player)
        msg = await self.channel.send(
            content=player.mention,
            embed=make_embed(
                f"🎭 الدور {num}/{total}",
                f"{player.mention} دورك! اختار **صراحة** 🗣️ ولا **تحدي** 🔥؟\n⏳ معاك {TD_PICK_SECONDS} ثانية.",
                PUSH_COLOR,
            ),
            view=view,
            allowed_mentions=discord.AllowedMentions(users=[player]),
        )
        await view.wait()
        for child in view.children:
            child.disabled = True  # type: ignore[attr-defined]
        try:
            await msg.edit(view=None)
        except discord.HTTPException:
            pass
        if view.choice is None:
            await self.channel.send(f"⏰ {player.mention} ما اختارش في الوقت، الدور عدّى.")
            return "idle"
        if view.choice == "end":
            return "end"
        if view.choice == "skip":
            await self.channel.send(f"⏭️ {player.mention} عدّى دوره من غير نقاط.")
            return "skip"
        return await self._play(player, view.choice)

    async def _play(self, player: discord.Member, kind: str) -> str:
        text, bold = self._next(kind, player)
        is_truth = kind == "truth"
        title = "🗣️ صراحة" if is_truth else "🔥 تحدي"
        if bold:
            title += " 🌶️ جريء"
        how = (
            "اكتب إجابتك في الشات (رسالة عادية)."
            if is_truth else
            "نفّذ التحدي واكتب/ابعت اللي مطلوب في الشات، وبعدين دوس **نفّذت** ✅."
        )
        view = _DoneView(player, kind)
        dmsg = await self.channel.send(
            content=player.mention,
            embed=make_embed(title, f"{player.mention}\n\n## {text}\n\n{how}\n⏳ معاك {TD_ANSWER_SECONDS} ثانية، أو دوس **استسلم** 🏳️", PUSH_COLOR),
            view=view,
            allowed_mentions=discord.AllowedMentions(users=[player]),
        )

        tasks: list[asyncio.Task] = [asyncio.create_task(view.wait())]
        if is_truth:
            tasks.append(asyncio.create_task(self._wait_reply(player)))
        try:
            await asyncio.wait(tasks, timeout=TD_ANSWER_SECONDS, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        replied = is_truth and tasks[1].done() and not tasks[1].cancelled() and tasks[1].result() is not None
        view.stop()
        try:
            await dmsg.edit(view=None)
        except discord.HTTPException:
            pass

        if view.result == "giveup":
            await self.channel.send(f"🏳️ {player.mention} استسلم، مفيش نقاط.")
            return "giveup"
        if not (replied or view.result == "done"):
            await self.channel.send(f"⏰ الوقت خلص يا {player.mention}، مفيش نقاط.")
            return "idle"
        return await self._judge(player, kind)

    async def _wait_reply(self, player: discord.Member) -> discord.Message | None:
        def check(m: discord.Message) -> bool:
            return m.channel.id == self.channel.id and m.author.id == player.id and len(m.content.strip()) >= 2

        try:
            return await self.cog.bot.wait_for("message", check=check, timeout=TD_ANSWER_SECONDS)
        except asyncio.TimeoutError:
            return None

    async def _judge(self, player: discord.Member, kind: str) -> str:
        pts = TD_TRUTH_POINTS if kind == "truth" else TD_DARE_POINTS
        voters = {m.id for m in self.order if m.id != player.id and self.channel.guild.get_member(m.id)}  # type: ignore[union-attr]
        approved = True
        if voters:
            vote = _VoteView(voters)
            vmsg = await self.channel.send(
                embed=make_embed(
                    "⚖️ الحكم",
                    f"هل {'إجابة' if kind == 'truth' else 'تنفيذ'} {player.mention} مقنع؟\n"
                    f"التصويت للاعبين التانيين بس ⏳ {TD_VOTE_SECONDS} ثانية.",
                    PUSH_COLOR,
                ),
                view=vote,
            )
            await vote.wait()
            approved, yes, no = vote.approved()
            try:
                await vmsg.edit(view=None)
            except discord.HTTPException:
                pass
            verdict = f"👍 {yes} • 👎 {no}"
        else:
            verdict = ""
        if approved:
            self.scores[player.id] += pts
            (self.truths if kind == "truth" else self.dares)[player.id] += 1
            await self.channel.send(f"✅ {player.mention} خد **+{pts}** نقطة! {verdict}".strip())
            return "done"
        await self.channel.send(f"❌ مش مقنع، {player.mention} ما خدش نقاط. {verdict}".strip())
        return "rejected"

    async def _finish(self, reason: str) -> None:
        try:
            top = max(self.scores.values()) if self.scores else 0
            kings = [m for m in self.order if self.scores[m.id] == top and top > 0]
            if kings:
                crown = f"👑 ملك الصراحة: {' • '.join(k.mention for k in kings)}"
            else:
                crown = "محدش جاب نقاط المرة دي 😅"
            desc = f"{reason}\n\n" if reason else ""
            embed = make_embed("🎭 انتهت صراحة وتحدي", f"{desc}{crown}\n\n{self._scoreboard()}", PUSH_COLOR)
            await self.channel.send(embed=embed)
        except Exception:
            log.exception("truthdare finish failed")

"""بيانات الرحلة: المراحل، المهام اليومية والأسبوعية، مهام المهن، الشارات، لوحات الصدارة."""
from __future__ import annotations

from dataclasses import dataclass

from pharaohs.utils.guild_settings import ids as guild_ids
from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.config.progression import CAREER_PROMO_TASKS, CAREER_SCALE, CAREER_SKIP_PRICE


@dataclass(frozen=True)
class Stage:
    key: str
    name: str
    emoji: str
    min_xp: int
    color: int

    @property
    def role_name(self) -> str:
        return f"{self.emoji} {self.name}"


STAGES: list[Stage] = [
    Stage("fellah", "فلاح", "🌾", 0, 0x8D6E63),
    Stage("scribe", "كاتب", "📜", 300, 0x4DB6AC),
    Stage("soldier", "جندي", "⚔️", 1_200, 0xC0392B),
    Stage("priest", "كاهن", "🏺", 3_000, 0x2E86C1),
    Stage("vizier", "وزير", "🪬", 7_000, 0x8E44AD),
    Stage("pharaoh", "فرعون", "👑", 15_000, 0xF1C40F),
    Stage("king", "ملك الفراعنة", "🦅", 30_000, 0xE67E22),
    Stage("ra", "سلطان الشمس", "☀️", 60_000, 0xFFD700),
]


# مرحلة خاصة بالبوت بس: مش جوه STAGES عشان محدش يترقّى ليها ومفيش لها رول
BOT_STAGE = Stage("bot", "البوت", "🤖", 0, 0x9B59B6)


@dataclass(frozen=True)
class MissionTemplate:
    text: str
    stat: str
    target: tuple[int, int]
    reward: int


DAILY_MISSIONS = [
    MissionTemplate("ابعت {n} رسالة في السيرفر", "messages", (15, 30), 80),
    MissionTemplate("اقعد {n} دقيقة في الفويس مع أصحابك", "voice_minutes", (20, 45), 120),
    MissionTemplate("ساعد {n} عضو في قناة المساعدة", "helps", (1, 2), 150),
    MissionTemplate("شارك {n} صورة أو فيديو في قناة الإبداع", "showcases", (1, 1), 100),
    MissionTemplate("تفاعل مع {n} رسالة", "reactions", (5, 10), 50),
    MissionTemplate("رحّب بعضو جديد وساعده", "welcomes", (1, 1), 120),
]


WEEKLY_MISSIONS = [
    MissionTemplate("ابعت {n} رسالة خلال الأسبوع", "messages", (150, 300), 400),
    MissionTemplate("اقعد {n} دقيقة في الفويس خلال الأسبوع", "voice_minutes", (180, 360), 600),
    MissionTemplate("ساعد {n} عضو خلال الأسبوع", "helps", (5, 8), 700),
    MissionTemplate("شارك {n} إبداع خلال الأسبوع", "showcases", (3, 5), 450),
    MissionTemplate("تفاعل مع {n} رسالة خلال الأسبوع", "reactions", (30, 50), 250),
    MissionTemplate("رحّب بـ {n} أعضاء جدد خلال الأسبوع", "welcomes", (2, 4), 500),
]


def mission_available(m: MissionTemplate, guild_id: int | None = None) -> bool:
    """مهام «ساعد عضو» و«شارك إبداع» مش بتظهر غير لو السيرفر عنده رومات ليهم (/setup channel أو .env)."""
    if m.stat == "helps" and not guild_ids(guild_id, "help"):
        return False
    if m.stat == "showcases" and not guild_ids(guild_id, "showcase"):
        return False
    return True


def career_skip_price(idx: int, pts: int) -> int:
    """سعر التخطّي: CAREER_SKIP_PRICE لو العضو لسه بادئ، وبيقل بالتناسب مع نقاط المهام اللي خلّصها (لأقرب 10)."""
    need = CAREER_PROMO_TASKS[idx]
    left = need - min(max(pts, 0), need)
    if left <= 0:
        return 0
    return max(10, -(-(CAREER_SKIP_PRICE * left) // (need * 10)) * 10)


# مهمة كل مهنة (بنفس الإحصائيات القديمة، بس بطعم المهنة)
PROFESSION_TASKS: dict[str, dict[str, str]] = {
    "fellah": {
        "messages": "🌾 اسقِ الأرض: ابعت {n} رسالة",
        "voice_minutes": "🐂 اشتغل في الحقل مع زمايلك: اقعد {n} دقيقة في الفويس",
        "helps": "🧺 ساعد جارك الفلاح: ساعد {n} عضو في قناة المساعدة",
        "showcases": "🌽 اعرض محصولك: شارك {n} إبداع في قناة الإبداع",
        "reactions": "💧 ارعَ الزرع: تفاعل مع {n} رسالة",
        "welcomes": "🏡 رحّب بجار جديد في القرية وساعده",
    },
    "scribe": {
        "messages": "📜 دوّن في البرديات: ابعت {n} رسالة",
        "voice_minutes": "🖋️ املِ على زمايلك: اقعد {n} دقيقة في الفويس",
        "helps": "📚 علّم صبي كاتب: ساعد {n} عضو في قناة المساعدة",
        "showcases": "🎨 زخرف لفافة جديدة: شارك {n} إبداع",
        "reactions": "🔖 راجع المدوّنات: تفاعل مع {n} رسالة",
        "welcomes": "✍️ سجّل اسم عضو جديد في السجل وساعده",
    },
    "soldier": {
        "messages": "⚔️ بلّغ أوامر القائد: ابعت {n} رسالة",
        "voice_minutes": "🛡️ احرس البوابة مع رفاقك: اقعد {n} دقيقة في الفويس",
        "helps": "🏹 أنقذ زميل في المعركة: ساعد {n} عضو",
        "showcases": "🗡️ اعرض غنيمتك: شارك {n} إبداع",
        "reactions": "🚩 هتّف لرفاقك: تفاعل مع {n} رسالة",
        "welcomes": "🪖 درّب مجنّد جديد وساعده",
    },
    "priest": {
        "messages": "🏺 رتّل الأدعية: ابعت {n} رسالة",
        "voice_minutes": "🕯️ شارك في طقوس المعبد: اقعد {n} دقيقة في الفويس",
        "helps": "🙏 أرشد تائهًا: ساعد {n} عضو",
        "showcases": "🪔 قدّم قربانًا إبداعيًا: شارك {n} إبداع",
        "reactions": "🌙 بارك كلام الناس: تفاعل مع {n} رسالة",
        "welcomes": "🔔 بارك عضو جديد وساعده",
    },
    "vizier": {
        "messages": "🪬 أصدر المراسيم: ابعت {n} رسالة",
        "voice_minutes": "🏛️ اعقد مجلس الحكم: اقعد {n} دقيقة في الفويس",
        "helps": "⚖️ افصل في شكاوى الرعية: ساعد {n} عضو",
        "showcases": "🗺️ أنجز مشروع للمملكة: شارك {n} إبداع",
        "reactions": "📯 ادعم قرارات المجلس: تفاعل مع {n} رسالة",
        "welcomes": "🤝 استقبل ضيف جديد في القصر وساعده",
    },
    "pharaoh": {
        "messages": "👑 وجّه شعبك: ابعت {n} رسالة",
        "voice_minutes": "🌅 احضر مجلس العرش: اقعد {n} دقيقة في الفويس",
        "helps": "🏺 اعدل بين الرعية: ساعد {n} عضو",
        "showcases": "🔺 شيّد أثرًا خالدًا: شارك {n} إبداع",
        "reactions": "☀️ بارك رعيتك: تفاعل مع {n} رسالة",
        "welcomes": "🏛️ استقبل مواطن جديد في المملكة وساعده",
    },
    "king": {
        "messages": "🦅 أصدر فرمانًا ملكيًا: ابعت {n} رسالة",
        "voice_minutes": "🔱 ترأّس مجلس الفراعنة: اقعد {n} دقيقة في الفويس",
        "helps": "⚖️ احكم بين الفراعنة: ساعد {n} عضو",
        "showcases": "🏔️ خلّد مجدك بأثر عظيم: شارك {n} إبداع",
        "reactions": "🌞 باركّ أرجاء الإمبراطورية: تفاعل مع {n} رسالة",
        "welcomes": "🏰 استقبل ضيف الإمبراطورية بنفسك وساعده",
    },
    "ra": {
        "messages": "☀️ انشر نورك على الكون: ابعت {n} رسالة",
        "voice_minutes": "🌅 أبحر بقارب الشمس مع الفراعنة: اقعد {n} دقيقة في الفويس",
        "helps": "🪽 هدي التايهين بضيائك: ساعد {n} عضو",
        "showcases": "🔆 اخلق معجزة من نور: شارك {n} إبداع",
        "reactions": "✨ ابعت بركتك للعباد: تفاعل مع {n} رسالة",
        "welcomes": "🌄 استقبل روح جديدة في عالم النور وساعدها",
    },
}


def profession_missions(stage: "Stage", kind: str) -> list[MissionTemplate]:
    """مهام المهنة (daily/weekly): نفس الإحصائيات بس بنص المهنة وصعوبة بتزيد مع الرتبة."""
    base = DAILY_MISSIONS if kind == "daily" else WEEKLY_MISSIONS
    idx = next(i for i, st in enumerate(STAGES) if st.key == stage.key)
    mult = CAREER_SCALE[min(idx, len(CAREER_SCALE) - 1)]
    phrases = PROFESSION_TASKS.get(stage.key, {})
    out: list[MissionTemplate] = []
    for m in base:
        phrase = phrases.get(m.stat)
        if not phrase:
            out.append(m)
            continue
        if kind == "weekly":
            phrase = (
                f"{stage.emoji} رحّب بـ {{n}} أعضاء جدد وساعدهم خلال الأسبوع"
                if m.stat == "welcomes" else phrase + " خلال الأسبوع"
            )
        lo, hi = (max(1, round(v * mult)) for v in m.target)
        out.append(MissionTemplate(phrase, m.stat, (lo, max(lo, hi)), int(m.reward * (1 + 0.1 * idx))))
    return out


@dataclass(frozen=True)
class Badge:
    key: str
    name: str
    emoji: str
    description: str
    stat: str
    threshold: int


BADGES: list[Badge] = [
    Badge("first_step", "أول خطوة", "👣", "ابعت أول رسالة ليك", "messages", 1),
    Badge("chatterbox", "لسان الفراعنة", "💬", "ابعت 1000 رسالة", "messages", 1000),
    Badge("nile_voice", "صوت النيل", "🎙️", "اقعد 10 ساعات في الفويس", "voice_minutes", 600),
    Badge("helper", "يد العون", "🤝", "ساعد 10 أعضاء", "helps", 10),
    Badge("temple_guard", "حارس المعبد", "🛡️", "ساعد 50 عضو", "helps", 50),
    Badge("ambassador", "سفير الفراعنة", "🏺", "رحّب وساعد 5 أعضاء جدد", "welcomes", 5),
    Badge("streak_7", "أسبوع من الولاء", "🔥", "7 أيام نشاط ورا بعض", "best_streak", 7),
    Badge("streak_30", "شعلة رع", "☀️", "30 يوم نشاط ورا بعض", "best_streak", 30),
    Badge("papyrus_artist", "فنان البردي", "🎨", "شارك 10 إبداعات", "showcases", 10),
    Badge("mission_master", "سيد المهام", "📜", "خلّص 50 مهمة", "missions_completed", 50),
]


LEADERBOARDS = {
    "xp": ("نقاط الخبرة", "xp", "XP"),
    "coins": ("العملات", "coins", CURRENCY_NAME),
    "helps": ("المساعدة", "helps", "مساعدة"),
    "welcomes": ("السفراء", "welcomes", "عضو جديد"),
    "best_streak": ("أطول Streak", "best_streak", "يوم"),
    "voice_minutes": ("الفويس", "voice_minutes", ""),
}


MEDALS = ["🥇", "🥈", "🥉"]

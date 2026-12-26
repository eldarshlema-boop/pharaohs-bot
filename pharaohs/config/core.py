"""الإعدادات الأساسية: التوكن، الأيديهات، الاختصارات، الأونرز، الثيم، حالة البوت والنبذة."""
from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo


# ═════════════════════════════ الإعدادات ═════════════════════════════
def _ids(name: str) -> set[int]:
    return {int(x) for x in os.getenv(name, "").split(",") if x.strip().isdigit()}


TOKEN = os.getenv("DISCORD_TOKEN")


DEV_GUILD_ID = int(os.getenv("DEV_GUILD_ID", "0") or 0) or None


JOURNEY_CHANNEL_ID = int(os.getenv("JOURNEY_CHANNEL_ID", "0") or 0) or None


HELP_CHANNEL_IDS = _ids("HELP_CHANNEL_IDS")


SHOWCASE_CHANNEL_IDS = _ids("SHOWCASE_CHANNEL_IDS")


SHOP_LOG_CHANNEL_ID = int(os.getenv("SHOP_LOG_CHANNEL_ID", "0") or 0) or None   # قناة طلبات المتجر (للأغراض اللي الإدارة بتسلّمها)


# ───── الاختصارات (بتتكتب كرسالة عادية في الشات) ─────
PROFILE_SHORTCUT = "v"         # v  أو  v @عضو   → كارت البروفايل


LEVEL_SHORTCUT = "مستوي"       # مستوي  أو  مستوي @عضو   → كارت المستوى الأسبوعي (وكلمة «مستوى» بالألف المقصورة شغالة كمان)


SERVER_SHORTCUT = "سيرفر"       # سيرفر   → بطاقة السيرفر (وكمان «بطاقة السيرفر» و«server»)


BOT_OWNER_IDS = [1568071196249948241, 1448840687763325018]   # أونر البوت: هما بس اللي يقدروا يستخدموا ^rn و^sp وأوامر الإدارة (/admin وباقي أوامر الإدارة)


POWER_ON_CMD = "^rn"            # لأونر البوت بس: تشغيل البوت بعد ما اتوقّف


POWER_OFF_CMD = "^sp"           # لأونر البوت بس: إيقاف البوت (بيتجاهل كل الأوامر والرسائل والأزرار لحد ما يتشغّل)


SERVER_CARD_THEME = "default"    # ثيم بطاقة السيرفر: default (البنفسجي الملكي) | lapis (أزرق فضائي) | gold | nile | desert | emerald | ruby


SERVER_OWNER_ROLE_ID = 0       # ايدي رتبة الأونر لو عايز تحدّدها بنفسك (0 = البوت يلاقيها لوحده من الاسم: أي رتبة اسمها فيه كلمة من SERVER_OWNER_ROLE_WORDS)


SERVER_OWNER_ROLE_WORDS = ("اونر", "owner", "king", "kinf")   # كلمات في اسم الرتبة بتخلّيها رتبة أونر (بيتجاهل الزخرفة والحروف المزخرفة: 𝙆𝙄𝙉𝙂 = king)


SERVER_OWNER_IDS: list[int] = [1448840687763325018]   # بديل لو رتبة الأونر مش موجودة أو فاضية: ايديهات الأونرز (صاحب السيرفر الفعلي بيتضاف تلقائي)


BALANCE_SHORTCUT = "بنك"      # بنك  أو  بنك @عضو   → كارت الرصيد (بنك الفراعنة)  (وكلمة «رصيد» لسه شغالة كمان)


MISSIONS_SHORTCUT = "مهام"      # مهام (أو .مهام / مهمات)  → مهامك اليومية والأسبوعية في الشات
STREAK_SHORTCUT = "ستريك"      # ستريك  أو  ستريك @عضو   → كارت سلسلة الأيام المتتالية 🔥 (وكمان streak / سلسلة / استمرارية)


SHOP_SHORTCUT = "متجر"          # متجر (أو .متجر)  → يفتح المتجر في الشات


TRANSFER_SHORTCUT = "t"        # t @عضو المبلغ   → تحويل عملات


GIFT_SHORTCUT = "b"            # b @عضو كود_المنتج → إهداء منتج من المتجر لعضو


SHORTCUT_COOLDOWN = 4          # ثواني بين كل اختصار والتاني لنفس العضو


DELETE_SHORTCUT_MESSAGE = False  # يمسح رسالة v بس بعد ما البوت يرد (محتاج صلاحية Manage Messages)


DELETE_OTHER_SHORTCUTS = False   # False = باقي الاختصارات (t / b / .متجر / أوامر الألعاب) رسايلها متتمسحش


ROOT_DIR = Path(__file__).resolve().parents[2]   # فولدر المشروع (اللي فيه main.py)


# جودة رسم الكروت: 1 = خفيف على الرام/المعالج (استضافة ضعيفة)، 2 = أنعم حواف لكن بياخد رام وCPU أكتر بـ 3-4 أضعاف.
# كارت /help بالـ 2 بيطلّع حوالي 250MB وقت الرسم، فعلى استضافة 256MB البوت بيتقتل ويعمل restart.
CARD_SUPERSAMPLE = max(1, min(int(os.getenv("CARD_SUPERSAMPLE", "1") or 1), 3))

DB_PATH = os.getenv("DB_PATH", "pharaohs.db")   # على الاستضافة حطه على Volume دايم، مثلاً /data/pharaohs.db


THEME = 0x9332E1   # بنفسجي اللوجو


FOOTER = "𓂀 الفراعنة • رحلة العضو"


TZ = ZoneInfo("Africa/Cairo")


# لو مفيش JOURNEY_CHANNEL_ID الإعلان بينزل في الروم اللي العضو نشيط فيه.
# بقى بيتصرف زي روم الإعلانات بالظبط (منشن + بيفضل). لو عايزه يتمسح لوحده حط عدد ثواني (مثلاً 30) أو سيبه None.
NOTIFY_DELETE_AFTER: float | None = None


# ───── حالة البوت (بتتبدل لوحدها) ─────
# النوع: custom (حالة نصية) | watching (يشاهد) | playing (يلعب) | listening (يستمع إلى) | competing (يتنافس في)
# {members} بتتحول لعدد الأعضاء الكلي، و{servers} لعدد السيرفرات
BOT_STATUS = "online"          # online | idle | dnd


STATUS_INTERVAL_MINUTES = 2    # كل كام دقيقة تتبدل (متقللش عن دقيقة)


STATUSES: list[tuple[str, str]] = [
    ("custom", "𓂀 ابدأ رحلتك في مملكة الفراعنة"),
    ("custom", "🏺 اكتب /missions وخد مهامك"),
    ("custom", "👑 {members} عضو في الرحلة"),
    ("custom", "🔥 حافظ على الـ Streak بتاعك"),
    ("custom", "📨 ادعو أصحابك وخد XP: اكتب /invite"),
]


# ───── نبذة البوت (About Me في بروفايله) ─────
# بتتحدّث لوحدها عند تشغيل البوت لو اتغيّرت (الحد الأقصى 400 حرف). سيب رابط الدعوة فاضي لو مش عايزه.
BOT_BIO_ENABLED = True


BOT_BIO_INVITE = "https://discord.gg/aMutgyTN2n"            # حط رابط دعوة السيرفر هنا، مثلًا: "https://discord.gg/xxxxxxx"


BOT_BIO_POEM = """أهلًا بعودِ المجدِ في أبهى السَّنِيَّهْ
قد لاحَ فجرُ العزِّ بالبُشرى النَّديَّهْ
نحنُ الشموخُ، لنا المعالي رايةٌ
تسمو بنا فوقَ المكارمِ العَلِيَّهْ

نمضي وثغرُ الدهرِ يشهدُ عزمَنا
والعزُّ في أفعالِنا أبديَّهْ
لا ننحني يومًا لذلٍّ عابرٍ
فالمجدُ فينا رايةٌ سرمديَّهْ"""


def build_bot_bio() -> str:
    bio = BOT_BIO_POEM.strip()
    if BOT_BIO_INVITE.strip():
        bio += f"\n\n**『 انضم إلينا ✦ {BOT_BIO_INVITE.strip()} 』**"   # غامق + أقواس زخرفية، والرابط فاضل ضغّاط
    return bio[:400]

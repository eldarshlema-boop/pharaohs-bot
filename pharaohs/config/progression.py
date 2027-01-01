"""إعدادات الرحلة: XP، الستريك، التراجع، المهام، مهام المهنة، الجوائز الأسبوعية وأعياد الميلاد."""
from __future__ import annotations

from pharaohs.config.economy import MAX_COIN_REWARD


MESSAGE_COOLDOWN = 30


MESSAGE_XP = (15, 25)


HELP_XP = 40


HELP_COOLDOWN = 60


SHOWCASE_XP = 30


SHOWCASE_COOLDOWN = 120


REACTION_XP = 3


REACTION_COOLDOWN = 30


VOICE_XP_PER_MIN = 5


AMBASSADOR_XP = 50


NEWCOMER_DAYS = 3


MAX_STREAK_BONUS_DAYS = 10
# اسم أو ID إيموجي السيرفر اللي البوت يتفاعل بيه على صورة الستريك
STREAK_EMOJI = "streak"
# مواعيد رسايل روم الستريك بتوقيت القاهرة (الساعة من 0 لـ 23)
STREAK_NEW_DAY_HOUR = 0                       # «يوم جديد» + منشن everyone
STREAK_REMINDER_HOURS = (12, 21)              # تنبيه اللي سلسلتهم هتقع، والتاني «آخر تنبيه»


# ── نزول المستوى مع عدم التفاعل (الفلوس/الجنيه عمرها ما بتقل) ──
XP_DECAY_ENABLED = True        # شغّل/وقّف نزول الـ XP


XP_DECAY_GRACE_DAYS = 3        # عدد أيام عدم التفاعل المسموحة قبل ما الـ XP يبدأ ينزل (بعد 3 أيام كاملة من غير تفاعل)


XP_DECAY_PERCENT = 2           # نسبة اللي بتنزل كل يوم بعد المهلة (% من الـ XP الحالي)


XP_DECAY_MIN_PER_DAY = 20      # أقل خصم يومي (عشان الـ XP الصغير مايفضلش لابس للأبد)


XP_DECAY_ANNOUNCE = False      # True = إعلان في روم الرحلة لما حد ينزل مرحلة


STATS = {"messages", "voice_minutes", "helps", "reactions", "showcases", "welcomes"}


MISSION_COIN_RATIO = 0.5       # المهمة بتدي عملات = ريوارد الـ XP × النسبة دي


PROMOTION_COIN_BONUS = 25      # مكافأة الترقية = الرقم ده × ترتيب المرحلة الجديدة (بحد أقصى MAX_COIN_REWARD)


BADGE_COIN_BONUS = min(100, MAX_COIN_REWARD)         # مكافأة فتح شارة


# ───── جوايز الصدارة الأسبوعية ─────
WEEKLY_REWARDS = [100, 60, 30]   # عملات للمركز الأول والتاني والتالت


# ───── المستوى الأسبوعي (بيتصفّر كل جمعة بعد ما الجوايز والشارة تتوزع) ─────
WEEKLY_LEVEL_BASE = 50            # تكلفة الوصول للمستوى N من اللي قبله = BASE × N × (1 + زيادة الصعوبة): 50، 100، 150، 200... (كل مستوى أصعب من اللي قبله)


WEEKLY_LEVEL_MULT = 1.0           # مضاعف صعوبة على كل المستويات من أولها (1 = المعادلة الأصلية، 1.5 = كل مستوى محتاج XP أكتر بنص)


WEEKLY_LEVEL_HARD_FROM = 10       # من بعد المستوى ده الصعوبة بتزيد زيادة إضافية (المستويات قبله زي ما هي)


WEEKLY_LEVEL_HARD_RATE = 0.03     # كل مستوى بعد HARD_FROM بيزوّد تكلفته 3% زيادة على اللي قبله. 0 = يرجع للمعادلة القديمة. كل ما كبّرته الرقم المستويات العالية بقت أصعب


MAX_WEEKLY_LEVEL = 50             # أعلى مستوى أسبوعي


WEEKLY_LEVEL_ANNOUNCE = True      # إعلان لما حد يطلع مستوى أسبوعي جديد


WEEKLY_MIN_XP = 100                 # أقل XP في الأسبوع عشان تدخل الجوايز (عشان محدش يكسب بنشاط تافه)


# ───── أعياد الميلاد ─────
BIRTHDAY_COINS = 100           # هدية عيد الميلاد


BIRTHDAY_HOUR = 9              # الساعة كام (بتوقيت القاهرة) البوت يهنّي فيها


# ───── نظام المهن: مهام لكل مهنة + شروط الترقية + النزول عند التقصير ─────
CAREER_PROMO_TASKS = [3, 5, 8, 11, 14, 18, 22]   # عدد "نقاط المهام" المطلوبة عشان تترقى من المرحلة رقم i للي بعدها (فلاح→كاتب = 3 ...)


CAREER_DAILY_POINTS = 1        # المهمة اليومية بتديك نقطة


CAREER_WEEKLY_POINTS = 2       # المهمة الأسبوعية بتديك نقطتين


CAREER_NEGLECT_DAYS = 4        # لو عدّى العدد ده من الأيام من غير ما تخلّص ولا مهمة، تبدأ تنزل


CAREER_NEGLECT_PERCENT = 4     # نسبة الـ XP اللي بتنزل كل يوم تقصير


CAREER_NEGLECT_MIN_PER_DAY = 40


CAREER_NEGLECT_ANNOUNCE = False   # True = إعلان في روم الرحلة لما حد ينزل مهنة بسبب التقصير


CAREER_SKIP_PRICE = 10_000     # أقصى سعر لتخطّي مهام الترقية (لما العضو يكون لسه ما خلّصش ولا نقطة). كل ما خلّص أكتر السعر بيقل بالتناسب (مفيش ضريبة)


CAREER_SCALE = [1.0, 1.1, 1.25, 1.4, 1.6, 1.8, 2.0, 2.25]   # مضاعف صعوبة الهدف لكل مهنة (الفلاح أسهل، سلطان الشمس أصعب)

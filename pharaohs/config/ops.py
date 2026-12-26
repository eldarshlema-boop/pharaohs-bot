"""إعدادات التشغيل: اللوج، تنبيهات الأخطاء للأونر، النسخ الاحتياطي، وسجل الفلوس.

كل القيم دي ليها متغير بيئة (.env) اختياري، والباقي ثوابت تعدّلها هنا.
"""
from __future__ import annotations

import os
from pathlib import Path

from pharaohs.config.core import DB_PATH, ROOT_DIR


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


# ───── اللوج (ملف دوّار) ─────
LOG_DIR = Path(os.getenv("LOG_DIR", "") or ROOT_DIR / "logs")   # فولدر ملفات اللوج
LOG_FILE_NAME = "pharaohs.log"
LOG_MAX_BYTES = 5 * 1024 * 1024    # حجم الملف الواحد قبل ما يتلف
LOG_BACKUPS = 5                    # عدد الملفات القديمة المحتفظ بيها (pharaohs.log.1 ... .5)

# ───── تنبيهات الأخطاء للأونر ─────
ERROR_CHANNEL_ID = _int_env("ERROR_CHANNEL_ID", 0) or None   # روم الأونر الخاصة (لو فاضي: التنبيه بيوصل على الخاص لأونر البوت)
ERROR_DEDUP_SECONDS = 300          # نفس الخطأ (نفس المكان والنوع) ميتبعتش تاني قبل المدة دي، وبيتعدّ كام مرة اتكرر
ERROR_MAX_PER_MINUTE = 5           # أقصى عدد تنبيهات في الدقيقة (الزيادة بتتلخّص في رسالة واحدة)
ERROR_TB_CHARS = 1500              # أقصى طول للـ traceback في التنبيه (بنقص من الأول ونسيب آخر السطور)
ERROR_QUEUE_SIZE = 200             # أقصى عدد أخطاء مستنية الإرسال

# ───── النسخ الاحتياطي للداتابيز ─────
BACKUP_ENABLED = True
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", "") or Path(DB_PATH).resolve().parent / "backups")   # على الاستضافة حطه جنب الداتابيز على الـ Volume
BACKUP_KEEP = max(1, _int_env("BACKUP_KEEP", 7))   # بيحتفظ بآخر كام نسخة
BACKUP_HOUR = 4                    # الساعة اللي بتتعمل فيها النسخة اليومية (بتوقيت القاهرة)
BACKUP_MAX_AGE_HOURS = 24          # لو البوت اشتغل وآخر نسخة أقدم من كده: يعمل نسخة فورًا (مفيد لو البوت بيتعمله ريستارت كتير)
BACKUP_SEND_TO_OWNER = True        # يبعت آخر نسخة (مضغوطة .gz) على الخاص لأونر البوت
BACKUP_SEND_TO_ALL_OWNERS = False  # True = يبعتها لكل أونرز البوت، False = لأول أونر يستقبل بس
BACKUP_MAX_DISCORD_BYTES = 9 * 1024 * 1024   # أكبر حجم يتبعت لديسكورد (لو أكبر بيتبعت تنبيه بس والنسخة تفضل في الفولدر)

# ───── سجل الفلوس (ledger) ─────
LEDGER_KEEP_DAYS = 180             # السجل الأقدم من كده بيتمسح في الصيانة اليومية (0 = يفضل للأبد)
LEDGER_PAGE_SIZE = 15              # عدد الحركات الافتراضي في /admin ledger
HISTORY_PAGE_SIZE = 10             # عدد الحركات في كل صفحة في /transactions (سجل المحفظة والبنك للعضو)

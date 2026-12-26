"""ثوابت نظام الإدارة: أسماء الإجراءات وألوانها والإعدادات الافتراضية لكل سيرفر."""
from __future__ import annotations

# action -> (إيموجي, الاسم بالعربي, لون)
ACTIONS: dict[str, tuple[str, str, int]] = {
    "warn": ("⚠️", "تحذير", 0xF5B642),
    "timeout": ("🔇", "كتم", 0xE67E22),
    "untimeout": ("🔊", "فك الكتم", 0x2ECC71),
    "kick": ("👢", "طرد", 0xE74C3C),
    "ban": ("🔨", "حظر", 0xC0392B),
    "tempban": ("⏳", "حظر مؤقت", 0xC0392B),
    "softban": ("🧹", "سوفت بان", 0xE74C3C),
    "unban": ("🕊️", "فك الحظر", 0x2ECC71),
    "note": ("📝", "ملاحظة", 0x95A5A6),
}

# الإجراءات اللي بنبعت للعضو عنها رسالة في الخاص
DM_ACTIONS = {"warn", "timeout", "kick", "ban", "tempban", "softban"}

# الإجراءات اللي ليها حالة «نشطة/منتهية»
STATEFUL_ACTIONS = ("warn", "timeout", "tempban", "ban")

MAX_TIMEOUT = 28 * 86400        # أقصى مدة كتم في ديسكورد
MAX_REASON = 500
PAGE_SIZE = 5

RULE_LABELS = {
    "spam": "سبام",
    "invites": "روابط دعوات",
    "links": "روابط",
    "mentions": "منشن جماعي",
    "caps": "حروف كبيرة",
    "badwords": "كلمات ممنوعة",
    "repeat": "تكرار النص",
    "emoji": "إزعاج الإيموجي",
}
PUNISH_LABELS = {"none": "حذف فقط", "warn": "تحذير", "timeout": "كتم"}

DEFAULT_SETTINGS: dict = {
    "log_channel_id": None,
    "mod_roles": [],
    "dm_on_action": True,
    "warn_decay_days": 0,   # 0 = التحذيرات مبتنتهيش
    "warn_thresholds": [
        {"count": 3, "action": "timeout", "seconds": 3600},
        {"count": 5, "action": "kick", "seconds": None},
        {"count": 7, "action": "ban", "seconds": None},
    ],
    "automod": {
        "enabled": False,
        "exempt_roles": [],
        "exempt_channels": [],
        "rules": {
            "spam": {"on": True, "max_msgs": 6, "seconds": 5, "punish": "timeout", "timeout": 600},
            "invites": {"on": True, "punish": "warn", "timeout": 600},
            "links": {"on": False, "punish": "none", "timeout": 600, "allow": []},
            "mentions": {"on": True, "max": 5, "punish": "timeout", "timeout": 600},
            "caps": {"on": False, "pct": 70, "min_len": 12, "punish": "none", "timeout": 600},
            "badwords": {"on": False, "words": [], "punish": "warn", "timeout": 600},
            "repeat": {"on": False, "max_chars": 12, "max_words": 5, "punish": "none", "timeout": 600},
            "emoji": {"on": False, "max": 8, "punish": "none", "timeout": 600},
        },
        "images_only": [],    # رومات للصور فقط (أي رسالة من غير صورة بتتمسح)
        "youtube_only": [],   # رومات للينكات يوتيوب فقط
    },
    "raid": {
        "on": False,
        "joins": 8,
        "seconds": 10,
        "action": "kick",          # kick | timeout | ban
        "duration_min": 10,        # مدة وضع الريد (وكمان مدة الكتم لو الإجراء كتم)
        "min_account_age_days": 0,  # 0 = مقفول
        "lockdown": False,         # قفل كل الشاتات أوتوماتيك وقت الريد
    },
    "lockdown": {"active": False, "channels": []},
}

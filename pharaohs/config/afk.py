"""إعدادات نظام الـ AFK (الغياب)."""
from __future__ import annotations


# ───── AFK ─────
AFK_BLOCK_PINGS = False        # True = لو حد منشن غايب، البوت يمسح رسالته ويعيد نشرها من غير المنشن ده (محتاج Manage Messages + Manage Webhooks)


AFK_MAX_STORED = 25            # أقصى عدد منشن بيتحفظ لكل غايب


AFK_RETURN_LIST = 10           # عدد المنشن اللي بيتعرض لما يرجع


AFK_SNIPPET_LEN = 70           # أقصى طول مقتطف الرسالة في قايمة الرجوع


AFK_MAX_REPOST_BYTES = 8 * 1024 * 1024   # أقصى حجم مرفقات يتعاد رفعها


AFK_TAG = "『 AFK 』 "                   # بيتحط قبل اسم الغايب في كل السيرفرات المشتركة (محتاج Manage Nicknames)


AFK_MIN_DURATION = 60                # أقل مدة غياب بالثواني


AFK_MAX_DURATION = 7 * 86400         # أقصى مدة غياب (أسبوع)

"""تجهيز النص العربي للرسم بـ Pillow — بيشتغل صح سواء raqm موجود أو لأ.

المشكلة اللي كانت بتقلب الكلام: لو Pillow معاه raqm (ده بيعمل تشكيل + اتجاه RTL لوحده)
وإحنا كمان عملنا reshape + bidi، النص بيتعكس مرتين فيطلع "رصم" بدل "مصر".
الحل: لو raqm شغال نسيب النص خام، ولو لأ نعمل reshape + bidi إحنا.

الاستخدام: بدّل دالة shape القديمة بالدالة دي (أو استوردها في cards/base.py).
"""
from __future__ import annotations

import re
from functools import lru_cache

from PIL import ImageFont, features

_AR = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")


@lru_cache(maxsize=1)
def has_raqm() -> bool:
    try:
        return bool(features.check("raqm"))
    except Exception:
        return False


@lru_cache(maxsize=1)
def _libs():
    try:
        import arabic_reshaper
        from bidi.algorithm import get_display
        return arabic_reshaper, get_display
    except ImportError:
        return None


def shape(text) -> str:
    """رجّع النص جاهز للرسم بـ ImageDraw.text بدون ما يتعكس."""
    text = "" if text is None else str(text)
    if not text or not _AR.search(text):
        return text                      # مفيش عربي: سيبه
    if has_raqm():
        return text                      # raqm بيعمل كل حاجة
    libs = _libs()
    if libs is None:
        return text                      # مفيش مكتبات: أحسن من إننا نبوّظه
    reshaper, get_display = libs
    return get_display(reshaper.reshape(text), base_dir="R")


def get_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    """خط بمحرك التخطيط الصح (لو حبيت تحمّل خط بنفسك)."""
    engine = ImageFont.Layout.RAQM if has_raqm() else ImageFont.Layout.BASIC
    return ImageFont.truetype(path, size, layout_engine=engine)

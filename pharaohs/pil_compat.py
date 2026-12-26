"""مكتبات رسم الكروت (Pillow وغيرها) — اختيارية.

لو مش متثبتة: CARD_AVAILABLE بتبقى False وكل الأسماء None، والبروفايل بيرجع Embed عادي.
باقي الملفات بتعمل import للأسماء دي من هنا بدل ما كل ملف يجرّب بنفسه.
"""
from __future__ import annotations

try:
    import arabic_reshaper
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

    try:
        from bidi import get_display
    except ImportError:  # نسخ قديمة من python-bidi
        from bidi.algorithm import get_display
    CARD_AVAILABLE = True
except ImportError:
    arabic_reshaper = Image = ImageChops = ImageDraw = ImageFilter = ImageFont = ImageOps = get_display = None  # type: ignore[assignment]
    CARD_AVAILABLE = False

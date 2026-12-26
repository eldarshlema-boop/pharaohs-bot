"""خط Cairo لكل صور نظام الممالك (fonts/Cairo.ttf — خط متغيّر بمحور الوزن).

لو الملف مش موجود أو اتحذف، بنرجع تلقائي لخط البوت الافتراضي من cards/base.py عشان الصور ماتقفش.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from pharaohs.cards import base

FONT_PATH = Path(__file__).resolve().parent.parent.parent / "fonts" / "Cairo.ttf"
_WEIGHTS = {"regular": 500, "bold": 800}   # قيم محور الوزن (200–1000)


@lru_cache(maxsize=128)
def get_font(size: int, weight: str = "regular") -> ImageFont.FreeTypeFont:
    try:
        # BASIC إجباري: كل النصوص بتعدّي على shape() (reshape+bidi) فلازم محرك raqm ما يعكسها تاني
        font = ImageFont.truetype(str(FONT_PATH), size, layout_engine=ImageFont.Layout.BASIC)
    except OSError:
        return base.get_font(size, weight)
    try:
        want = _WEIGHTS.get(weight, 500)
        values = []
        for ax in font.get_variation_axes():
            name = ax["name"].decode() if isinstance(ax["name"], bytes) else str(ax["name"])
            values.append(max(ax["minimum"], min(ax["maximum"], want)) if name.lower().startswith("weight") else ax["default"])
        font.set_variation_by_axes(values)
    except (OSError, AttributeError, KeyError):
        pass   # خط ثابت (مش متغيّر): بنستخدمه زي ما هو
    return font


def _fit_font(d, text: str, max_w: int, size: int, weight: str = "regular", min_size: int = 22):
    """أكبر مقاس (≤ size) النص يسع فيه جوه max_w."""
    while size > min_size:
        font = get_font(size, weight)
        if d.textbbox((0, 0), text, font=font)[2] <= max_w:
            return font
        size -= 4
    return get_font(min_size, weight)

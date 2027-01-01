"""أساسيات رسم الكروت: الخطوط، الثيمات، تشكيل العربي، الخلفيات، الأفاتار، التأثيرات، تجميع GIF."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import base64
import io
import math
import random
import re
import time
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pharaohs.assets import LOGO_MASK_B64
from pharaohs.config.core import ROOT_DIR
from pharaohs.logsetup import log
from pharaohs.utils.streak import strip_streak
from pharaohs.pil_compat import (
    Image,
    ImageChops,
    ImageDraw,
    ImageFilter,
    ImageFont,
    arabic_reshaper,
    get_display,
)

if TYPE_CHECKING:
    from pharaohs.db.database import Database


# رسم الكروت (Pillow) تقيل: بنخليه واحد واحد عشان الرام والـ CPU ما يعلوش مع كذا طلب مع بعض
_RENDER_SEM = asyncio.Semaphore(1)


RENDER_QUEUE_TIMEOUT = 30.0   # أقصى انتظار في الطابور: لو رسمة عالقة قدامك، متفضلش مستني للأبد
RENDER_TIMEOUT = 90.0         # أقصى وقت لرسمة واحدة (جهاز بطيء/GIF تقيل). بعده بنرمي TimeoutError والمنادي بيرجع للبديل النصي


async def render_limited(fn, *args):
    """بيرسم كارت في ثريد واحد في المرة، لكن بمهلة: رسمة عالقة مبقتش بتقفل كل الكروت (ومنها /help) للأبد."""
    try:
        await asyncio.wait_for(_RENDER_SEM.acquire(), RENDER_QUEUE_TIMEOUT)
    except asyncio.TimeoutError:
        raise TimeoutError("render queue is busy") from None
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn, *args), RENDER_TIMEOUT)
    finally:
        _RENDER_SEM.release()


# ═════════════════════════════ كارت البروفايل (صورة) ═════════════════════════════
FONT_DIR = ROOT_DIR / "fonts"


FONT_FILES = {"bold": "Tajawal-Bold.ttf", "regular": "Tajawal-Medium.ttf"}


FONT_URLS = {
    "Tajawal-Bold.ttf": "https://github.com/google/fonts/raw/main/ofl/tajawal/Tajawal-Bold.ttf",
    "Tajawal-Medium.ttf": "https://github.com/google/fonts/raw/main/ofl/tajawal/Tajawal-Medium.ttf",
    # خطوط كارت الرصيد (كل خط ليه دور)
    "Amiri-Bold.ttf": "https://github.com/google/fonts/raw/main/ofl/amiri/Amiri-Bold.ttf",
    "ElMessiri.ttf": "https://github.com/google/fonts/raw/main/ofl/elmessiri/ElMessiri%5Bwght%5D.ttf",
    "IBMPlexSansArabic-Bold.ttf": "https://github.com/google/fonts/raw/main/ofl/ibmplexsansarabic/IBMPlexSansArabic-Bold.ttf",
    "Almarai-Regular.ttf": "https://github.com/google/fonts/raw/main/ofl/almarai/Almarai-Regular.ttf",
    "Almarai-Bold.ttf": "https://github.com/google/fonts/raw/main/ofl/almarai/Almarai-Bold.ttf",
    "Cairo.ttf": "https://github.com/google/fonts/raw/main/ofl/cairo/Cairo%5Bslnt%2Cwght%5D.ttf",   # خط كارت الإيداع/السحب
}


_SYSTEM_FONTS = {
    "bold": [
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/tahomabd.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    "regular": [
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/tahoma.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
}


CARD_W, CARD_H = 1000, 500


# ───── 🎞️ صور الكارت المتحركة (GIF) ─────
CARD_GIF_MAX_FRAMES = 16               # أقصى عدد فريمات بيتحرك بيها الكارت (الزيادة بتتاخد منها عيّنات)


CARD_GIF_STORE_SIZE = (640, 320)       # مقاس تخزين الـ GIF (بيتمدّد لمقاس الكارت وقت الرسم)


CARD_GIF_MAX_SRC_FRAMES = 500          # أقصى فريمات في الملف المرفوع


CARD_GIF_MAX_SRC_PIXELS = 4_000_000    # أقصى أبعاد للفريم الواحد في الملف المرفوع


CARD_GIF_OUT_MAX_BYTES = 7_500_000     # أقصى حجم للكارت المتحرك (ديسكورد بيرفض الأكبر، فبيتصغّر تلقائي)


CARD_GIF_MIN_FRAME_MS = 40


CARD_ANIM_FRAMES = 20                  # عدد فريمات حركة الكارت (لفة واحدة)


CARD_ANIM_FRAME_MS = 80                # مدة الفريم بالملي ثانية


LEVEL_FRAME_MS = 70                    # مدة فريم أنميشن كارت المستوى


LEVEL_HOLD_MS = 2200                   # مدة تثبيت آخر فريم قبل ما يعيد


RING_SS = 4                            # دقة رسم حلقة التقدم (4x عشان الحواف تطلع ناعمة)


ACCENT_RGB = (165, 45, 238)        # بنفسجي اللوجو (اللون الأساسي)


ACCENT_LIGHT = (197, 95, 255)      # أفتح درجة في اللوجو


ACCENT_DARK = (98, 12, 158)        # أغمق درجة (أطراف اللوجو)


BG_LEFT, BG_RIGHT = (0, 0, 0), (30, 4, 52)   # خلفية سودا زي خلفية اللوجو


LABEL_RGB = (200, 165, 238)


PANEL_FILL = (156, 28, 225, 34)


PANEL_LINE = (197, 95, 255, 90)


CHIP_FILL = (4, 0, 8, 130)


CHIP_LINE = (197, 95, 255, 75)


# ───── ثيمات الكارت (بتتباع من المتجر كنوع "خلفية") ─────
# كل ثيم: ألوانه + شكل الزخرفة. "default" هو البنفسجي الأصلي ومش بيتباع.
@dataclass(frozen=True)
class CardTheme:
    key: str
    name: str
    emoji: str
    pattern: str                       # web | pyramids | waves | dunes | stars | diamonds
    bg_left: tuple
    bg_right: tuple
    accent: tuple
    light: tuple
    dark: tuple
    label: tuple
    palette: tuple                     # ألوان الأشكال الهندسية في الخلفية
    seed: int = 21


THEMES: dict[str, CardTheme] = {t.key: t for t in [
    CardTheme(
        "default", "الملكي البنفسجي", "💜", "web",
        (0, 0, 0), (30, 4, 52), (165, 45, 238), (197, 95, 255), (98, 12, 158), (200, 165, 238),
        ((156, 28, 225), (187, 78, 255), (106, 17, 161), (44, 2, 76), (197, 95, 255)),
    ),
    CardTheme(
        "gold", "ذهب الفرعون", "👑", "pyramids",
        (6, 4, 0), (48, 32, 2), (214, 160, 20), (255, 210, 77), (140, 96, 4), (236, 214, 150),
        ((214, 160, 20), (255, 210, 77), (150, 104, 6), (70, 46, 2), (255, 230, 140)), 7,
    ),
    CardTheme(
        "nile", "ليل النيل", "🌊", "waves",
        (0, 4, 8), (2, 38, 52), (18, 170, 196), (96, 224, 240), (6, 98, 120), (160, 224, 236),
        ((18, 170, 196), (60, 205, 228), (6, 98, 120), (2, 44, 60), (96, 224, 240)), 11,
    ),
    CardTheme(
        "desert", "غروب الصحراء", "🏜️", "dunes",
        (8, 2, 0), (62, 20, 4), (232, 110, 36), (255, 164, 92), (150, 58, 8), (244, 198, 160),
        ((232, 110, 36), (255, 164, 92), (150, 58, 8), (74, 24, 4), (255, 190, 120)), 13,
    ),
    CardTheme(
        "emerald", "زمرد الدلتا", "🌿", "diamonds",
        (0, 6, 2), (4, 46, 24), (30, 184, 100), (110, 236, 166), (10, 106, 56), (170, 232, 196),
        ((30, 184, 100), (80, 214, 138), (10, 106, 56), (4, 52, 28), (110, 236, 166)), 17,
    ),
    CardTheme(
        "ruby", "ياقوت أحمر", "🔥", "stars",
        (8, 0, 2), (60, 4, 18), (220, 40, 70), (255, 110, 134), (132, 12, 36), (244, 176, 190),
        ((220, 40, 70), (255, 110, 134), (132, 12, 36), (66, 4, 18), (255, 150, 168)), 19,
    ),
    CardTheme(
        "lapis", "لازورد ملكي", "💎", "stars",
        (0, 2, 12), (6, 18, 70), (60, 100, 235), (136, 168, 255), (24, 48, 150), (176, 196, 248),
        ((60, 100, 235), (110, 140, 250), (24, 48, 150), (8, 20, 74), (136, 168, 255)), 23,
    ),
]}


DEFAULT_THEME = THEMES["default"]


SELLABLE_THEMES = [t for t in THEMES.values() if t.key != "default"]


def get_theme(key: str | None) -> CardTheme:
    return THEMES.get(key or "default", DEFAULT_THEME)


# ───── إطارات صورة البروفايل + نصوص مخصصة (لقب الكارت / اسم السيرفر) ─────
@dataclass(frozen=True)
class CardFrame:
    key: str
    name: str
    emoji: str
    ring: tuple[int, int, int]     # لون الإطار الأساسي
    outer: tuple[int, int, int]    # لون الخط الرفيع الخارجي
    glow: tuple[int, int, int]     # لون الهالة


FRAMES: dict[str, CardFrame] = {f.key: f for f in [
    CardFrame("gold", "الذهبي", "🥇", (245, 190, 40), (255, 236, 160), (245, 190, 40)),
    CardFrame("fire", "الناري", "🔥", (255, 90, 30), (255, 205, 70), (255, 100, 30)),
    CardFrame("ice", "الجليدي", "❄️", (110, 195, 255), (225, 246, 255), (90, 180, 255)),
    CardFrame("emerald", "الزمردي", "💎", (40, 200, 120), (175, 255, 215), (40, 200, 120)),
]}


FRAME_PRICE_BASE = 15_000


TITLE_MAX = 20                  # أقصى طول للقب الكارت


NICK_MAX = 32                   # أقصى طول للاسم في السيرفر (حد ديسكورد)


TITLE_BLOCKLIST: set[str] = set()   # ضيف هنا كلمات ممنوعة (بحروف صغيرة) وهتترفض في الألقاب والأسماء


_TITLE_RESERVED_AR = ("إدارة", "ادارة", "ادمن", "أدمن", "مشرف", "اونر", "أونر", "مالك", "المالك")


_TITLE_BAD_RE = re.compile(r"https?://|www\.|discord\.gg|[@#<>]", re.I)


_TITLE_RESERVED_RE = re.compile(r"\b(admin|administrator|mod|moderator|owner|staff|support)\b", re.I)


def clean_custom_text(raw: str, max_len: int) -> tuple[str, str | None]:
    """بينضّف النص ويتحقق منه. بيرجّع (النص, سبب الرفض أو None)."""
    text = "".join(ch for ch in raw if unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Co", "Cn"))
    text = " ".join(text.split())
    if len(text) < 2:
        return text, "النص قصير أوي (حرفين على الأقل)."
    if len(text) > max_len:
        return text, f"النص طويل أوي (الحد الأقصى {max_len} حرف)."
    if not any(c.isalnum() for c in text):
        return text, "لازم يكون فيه حروف أو أرقام."
    low = text.lower()
    if _TITLE_BAD_RE.search(low):
        return text, "ممنوع الروابط والمنشن والرموز # @ < >."
    if _TITLE_RESERVED_RE.search(low) or any(w in low for w in _TITLE_RESERVED_AR):
        return text, "الكلمة دي محجوزة للإدارة، اختار حاجة تانية."
    if any(w in low for w in TITLE_BLOCKLIST):
        return text, "فيه كلمة مش مسموحة."
    return text, None


async def get_active_title(db: "Database", gid: int, uid: int) -> str | None:
    row = await db.fetchone("SELECT text, until_ts FROM member_titles WHERE guild_id=? AND user_id=?", (gid, uid))
    if row and row["text"] and (row["until_ts"] == 0 or row["until_ts"] > int(time.time())):
        return row["text"]
    return None


async def ensure_fonts() -> None:
    """بيحمّل خط تجوال (عربي) أول مرة بس ويحفظه في فولدر fonts."""
    import aiohttp

    FONT_DIR.mkdir(exist_ok=True)
    missing = {n: u for n, u in FONT_URLS.items() if not (FONT_DIR / n).exists()}
    if not missing:
        return
    async with aiohttp.ClientSession() as session:
        for name, url in missing.items():
            try:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                    if resp.status == 200:
                        (FONT_DIR / name).write_bytes(await resp.read())
                        log.info("Font downloaded: %s", name)
                    else:
                        log.warning("Font download failed: %s (HTTP %s)", name, resp.status)
            except Exception as e:
                log.warning("Font download failed: %s: %s", name, e)


@lru_cache(maxsize=64)
def get_font(size: int, weight: str = "bold"):
    candidates = [FONT_DIR / FONT_FILES[weight], *map(Path, _SYSTEM_FONTS[weight])]
    for path in candidates:
        if path.exists():
            try:
                # BASIC: إحنا اللي بنشكّل العربي بنفسنا، فنمنع Pillow من إعادة الترتيب
                return ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.BASIC)
            except OSError:
                continue
    return ImageFont.load_default()


# حروف عربية نادرة/زخرفية الخط مش بيرسمها: بنرجّعها لأقرب حرف عادي بدل ما تتشال أو تظهر مربع
_ARABIC_FOLD = str.maketrans({
    "\u08AA": "ر",   # ࢪ
    "\u060F": "ع",   # ؏
    "\u08A9": "ي", "\u08A8": "ف", "\u08A1": "ب",
    "\u066E": "ب", "\u066F": "ق",
    "\u06A9": "ك", "\u06CC": "ي", "\u06C1": "ه", "\u06BE": "ه", "\u0679": "ت", "\u0688": "د", "\u0691": "ر",
})


# شرط وخطوط زخرفية الخط مش بيرسمها: بنرجّعها لأقرب علامة عادية (- = |) بدل ما تتشال
_DASH_FOLD = str.maketrans({
    **{ord(c): "-" for c in "\u2010\u2011\u2012\u2015\u2212\u2043\u2E3A\u2E3B\u23AF\u30FC\u25AC"
       "\u2500\u2501\u2504\u2505\u2508\u2509\u254C\u254D\u257C\u257E"},                  # شرط وخطوط أفقية → -
    **{ord(c): "=" for c in "\u2550\u2261\u2263"},                                           # ═ ≡ → =
    **{ord(c): "|" for c in "\u2502\u2503\u2506\u2507\u250A\u250B\u254E\u254F\u2551\u23D0\u2758\u2759\u275A"},  # خطوط رأسية → |
    ord("\u301C"): "~", ord("\u223C"): "~",
    ord("\u2018"): "'", ord("\u2019"): "'", ord("\u201C"): '"', ord("\u201D"): '"',
})
# رموز فوق U+2000 الخطوط (Tajawal/Cairo) بترسمها فعلًا: شرطة قصيرة/طويلة، نقطة، تلات نقط، ...
_DRAWABLE_HIGH = frozenset("\u2013\u2014\u2022\u2026\u2020\u2021\u2030\u2039\u203A")


def _is_arabic_mark(o: int) -> bool:
    """تشكيل عربي (فتحة/ضمة/شدّة...) بنسيبه زي ما هو."""
    return 0x0610 <= o <= 0x061A or 0x064B <= o <= 0x065F or o == 0x0670 or 0x06D6 <= o <= 0x06ED or 0x08D3 <= o <= 0x08FF


def clean_name(name: str) -> str:
    """بيجهّز الاسم للرسم: يحوّل الحروف المزخرفة (𝓐 / Ａ ...) لحروف عادية والشرط الزخرفية لـ - = | ويشيل الإيموجي والرموز اللي الخط مش بيرسمها.

    علامات الكيبورد (= | ~ + < > $ ^ ` ...) والرموز اللاتينية (© ® ° × ...) بتفضل زي ما هي لأن الخطوط بترسمها."""
    name = unicodedata.normalize("NFKC", strip_streak(name or "")).translate(_ARABIC_FOLD).translate(_DASH_FOLD)

    def drawable(ch: str) -> bool:
        o = ord(ch)
        cat = unicodedata.category(ch)
        if cat[0] == "C":
            return False                                  # تحكّم/مسافات مخفية
        if cat in ("Mn", "Me") and not _is_arabic_mark(o):
            return False                                  # علامات متراكبة زخرفية (◌͟ ◌͞ ◌̷ ...) الخط مبيرسمهاش فبتطلع مربعات
        if o < 0x100:
            return True                                   # ASCII + Latin-1 كلها (حتى الرموز) الخطوط بترسمها
        if o < 0x2000 or 0xFB50 <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF:
            return cat[0] != "S"                          # حروف عربية/لاتينية موسّعة بس، من غير رموز/إيموجي
        return ch in _DRAWABLE_HIGH

    return " ".join("".join(ch for ch in name if drawable(ch)).split())


def _base_if_isolated(ch: str) -> str:
    """بعض الخطوط ناقصها الشكل المنفصل (ا ر م ت ي...)، والحرف الأساسي نفس شكله بالظبط."""
    if unicodedata.decomposition(ch).startswith("<isolated>"):
        base = unicodedata.normalize("NFKC", ch)
        if len(base) == 1:
            return base
    return ch


def shape(text: str) -> str:
    """تشكيل الحروف العربية وترتيبها من اليمين للشمال."""
    shaped = get_display(arabic_reshaper.reshape(text))
    return "".join(_base_if_isolated(ch) for ch in shaped)


def _fit_font(draw, text: str, max_w: int, size: int, weight: str = "bold"):
    while size > 12:
        font = get_font(size, weight)
        if draw.textlength(text, font=font) <= max_w:
            return font
        size -= 2
    return get_font(12, weight)


@lru_cache(maxsize=1)
def _logo_mask() -> "Image.Image":
    return Image.open(io.BytesIO(base64.b64decode(LOGO_MASK_B64))).convert("L")


def get_logo(size: int, opacity: float = 1.0, dark: tuple | None = None, light: tuple | None = None) -> "Image.Image":
    """اللوجو بتدرج لوني (فاتح في النص وأغمق في الأطراف زي الأصلي). الافتراضي بنفسجي."""
    mask = _logo_mask().resize((size, size), Image.Resampling.LANCZOS)
    if opacity < 1:
        mask = mask.point(lambda v: int(v * opacity))
    grad = Image.radial_gradient("L").resize((size, size))
    color = Image.composite(
        Image.new("RGB", (size, size), dark or ACCENT_DARK), Image.new("RGB", (size, size), light or ACCENT_LIGHT), grad
    )
    out = color.convert("RGBA")
    out.putalpha(mask)
    return out


def _glow(center: tuple[int, int], radius: int, color: tuple, alpha: int, blur: int) -> "Image.Image":
    """هالة ناعمة (نفس اللون في كل الطبقة عشان الحواف متظلمش)."""
    layer = Image.new("RGBA", (CARD_W, CARD_H), color + (0,))
    x, y = center
    ImageDraw.Draw(layer).ellipse((x - radius, y - radius, x + radius, y + radius), fill=color + (alpha,))
    return layer.filter(ImageFilter.GaussianBlur(blur))


def _pattern_overlay(d, theme: "CardTheme") -> None:
    """زخرفة مميزة لكل ثيم (الافتراضي = شبكة العنكبوت زي ما كانت)."""
    W, H = CARD_W, CARD_H
    line = theme.light + (52,)
    soft = theme.light + (34,)
    rnd = random.Random(theme.seed * 3)

    if theme.pattern == "web":
        thetas = [math.radians(90 + i * 15) for i in range(7)]  # من تحت لشمال
        for th in thetas:
            d.line((W, 0, W + 760 * math.cos(th), 760 * math.sin(th)), fill=line, width=2)
        for r in (110, 200, 300, 410, 530, 660):
            pts = [(W + r * math.cos(th), r * math.sin(th)) for th in thetas]
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                mx, my = (x1 + x2) / 2 * 0.93 + W * 0.07, (y1 + y2) / 2 * 0.93
                d.line((x1, y1, mx, my, x2, y2), fill=line, width=2)

    elif theme.pattern == "pyramids":
        d.ellipse((W - 250, 36, W - 110, 176), fill=theme.light + (46,))          # قرص الشمس
        for cx, base_w, h, a in ((W - 330, 520, 270, 40), (W - 120, 380, 200, 52), (W - 520, 320, 150, 34)):
            d.polygon([(cx, H - h), (cx + base_w // 2, H), (cx - base_w // 2, H)], fill=theme.accent + (a,))
            d.line((cx, H - h, cx - base_w // 2, H), fill=line, width=2)
            d.line((cx, H - h, cx + base_w // 2, H), fill=line, width=2)

    elif theme.pattern == "waves":
        for i in range(9):
            y0 = 40 + i * 56
            pts = [(x, y0 + 16 * math.sin((x + i * 47) / 58.0)) for x in range(300, W + 20, 12)]
            d.line(pts, fill=line if i % 2 == 0 else soft, width=2)

    elif theme.pattern == "dunes":
        d.ellipse((W - 230, 150, W - 70, 310), fill=theme.light + (48,))          # شمس واطية
        for i, (amp, a) in enumerate(((46, 38), (62, 50), (80, 64))):
            base_y = 330 + i * 70
            pts = [(x, base_y + amp * math.sin((x + i * 130) / 140.0)) for x in range(0, W + 20, 10)]
            d.polygon(pts + [(W, H), (0, H)], fill=theme.accent + (a,))
            d.line(pts, fill=line, width=2)

    elif theme.pattern == "diamonds":
        step = 74
        for gx in range(340, W + step, step):
            for gy in range(-step // 2, H + step, step):
                off = step // 2 if ((gx - 340) // step) % 2 else 0
                cx, cy = gx, gy + off
                d.polygon([(cx, cy - 26), (cx + 26, cy), (cx, cy + 26), (cx - 26, cy)], outline=line, width=2)

    elif theme.pattern == "stars":
        for _ in range(70):
            x, y = rnd.randint(320, W - 10), rnd.randint(8, H - 8)
            r = rnd.choice((2, 2, 3, 4))
            d.ellipse((x - r, y - r, x + r, y + r), fill=theme.light + (rnd.randint(70, 170),))
        for _ in range(9):                                                         # نجوم كبيرة (شكل +)
            x, y, r = rnd.randint(340, W - 20), rnd.randint(20, H - 20), rnd.randint(9, 17)
            col = theme.light + (140,)
            d.line((x - r, y, x + r, y), fill=col, width=2)
            d.line((x, y - r, x, y + r), fill=col, width=2)


_BG_CACHE: dict = {}


def _static_background(theme: "CardTheme") -> "Image.Image":
    W, H = CARD_W, CARD_H
    base = Image.new("RGB", (W, H), theme.bg_left)
    other = Image.new("RGB", (W, H), theme.bg_right)
    mask = Image.linear_gradient("L").rotate(90).resize((W, H))
    img = Image.composite(other, base, mask).convert("RGBA")

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    # أشكال هندسية في الخلفية
    rnd = random.Random(theme.seed)
    palette = list(theme.palette)
    for _ in range(26):
        cx, cy = rnd.randint(300, W + 50), rnd.randint(-50, H + 50)
        s = rnd.randint(60, 220)
        col = rnd.choice(palette) + (rnd.randint(16, 46),)
        if rnd.random() < 0.5:
            d.polygon([(cx, cy - s), (cx + s, cy), (cx, cy + s), (cx - s, cy)], fill=col)
        else:
            d.polygon([(cx, cy - s), (cx + s, cy + int(s * 0.8)), (cx - s, cy + int(s * 0.8))], fill=col)

    _pattern_overlay(d, theme)
    img = Image.alpha_composite(img, overlay)
    return img


def _background(theme: "CardTheme | None" = None, custom: "bytes | Image.Image | None" = None, opacity: float = 0.35) -> "Image.Image":
    theme = theme or DEFAULT_THEME
    W, H = CARD_W, CARD_H
    cached = _BG_CACHE.get(theme.key)
    if cached is None:
        cached = _BG_CACHE[theme.key] = _static_background(theme)
    img = cached.copy()
    if isinstance(custom, Image.Image) or custom:   # 🖼️ صورة العضو الشفافة (فوق الخلفية وتحت اللوحات والنصوص)
        try:
            pic = custom if isinstance(custom, Image.Image) else Image.open(io.BytesIO(custom))   # type: ignore[arg-type]
            pic = pic.convert("RGBA").resize((W, H), Image.Resampling.LANCZOS)
            a = pic.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, opacity))))
            pic.putalpha(a)
            img = Image.alpha_composite(img, pic)
        except Exception:
            log.exception("Custom card image failed to render, skipping it")
    return img


def _circle_avatar(data: bytes | None, size: int) -> "Image.Image":
    av = None
    if data:
        try:
            av = Image.open(io.BytesIO(data)).convert("RGBA").resize(
                (size, size), Image.Resampling.LANCZOS
            )
        except Exception:
            av = None
    if av is None:
        av = Image.new("RGBA", (size, size), (30, 6, 52, 255))
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    av.putalpha(mask.resize((size, size), Image.Resampling.LANCZOS))
    return av


def _sample_gif(img: "Image.Image", max_frames: int) -> "tuple[list[Image.Image], list[int]]":
    """بيطلّع فريمات RGBA (عيّنات لو كتير) ومدة كل واحد بالملي ثانية."""
    n = getattr(img, "n_frames", 1)
    durs_all = []
    for i in range(n):
        img.seek(i)
        durs_all.append(max(int(img.info.get("duration") or 100), 20))
    if n <= max_frames:
        idx = list(range(n))
    else:
        idx = sorted({round(i * (n - 1) / (max_frames - 1)) for i in range(max_frames)})
    frames, durs = [], []
    for k, i in enumerate(idx):
        img.seek(i)
        frames.append(img.convert("RGBA").copy())
        end = idx[k + 1] if k + 1 < len(idx) else n
        durs.append(max(sum(durs_all[i:end]), CARD_GIF_MIN_FRAME_MS))
    return frames, durs


# ───── 🎞️ حركة الكروت: حلقة التقدم حوالين الصورة + هالات بتنبض + نجوم بتلمع ─────
def _lerp_color(a: tuple, b: tuple, t: float) -> tuple:
    t = max(0.0, min(1.0, t))
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def _wave(phase: float, offset: float = 0.0) -> float:
    """موجة ناعمة بين 0 و 1 بتكمّل دورة كاملة في اللفة (عشان الـ GIF يلف من غير قفزة)."""
    return 0.5 - 0.5 * math.cos(2 * math.pi * (phase + offset))


def _paste_clipped(img: "Image.Image", layer: "Image.Image", x: int, y: int) -> None:
    """alpha_composite آمن لو الطبقة طالعة برّه حدود الصورة."""
    W, H = img.size
    lx0, ly0 = max(0, -x), max(0, -y)
    lx1, ly1 = min(layer.width, W - x), min(layer.height, H - y)
    if lx1 > lx0 and ly1 > ly0:
        img.alpha_composite(layer.crop((lx0, ly0, lx1, ly1)), (x + lx0, y + ly0))


class _PulseGlow:
    """هالة ناعمة بتنبض (البلور بيتحسب مرة واحدة، وفي كل فريم بنغيّر الشفافية بس)."""

    def __init__(self, center: tuple[int, int], radius: int, color: tuple, alpha: int, blur: int) -> None:
        size = (radius + blur * 3) * 2
        patch = Image.new("RGBA", (size, size), color + (0,))
        c = size // 2
        ImageDraw.Draw(patch).ellipse((c - radius, c - radius, c + radius, c + radius), fill=color + (alpha,))
        self.patch = patch.filter(ImageFilter.GaussianBlur(blur))
        self.alpha = self.patch.getchannel("A")
        self.pos = (center[0] - c, center[1] - c)

    def paste(self, img: "Image.Image", level: float) -> None:
        p = self.patch.copy()
        p.putalpha(self.alpha.point([int(v * level) for v in range(256)]))
        _paste_clipped(img, p, *self.pos)


def _star_tile(s: float, color: tuple, alpha: int) -> "Image.Image":
    ss = 4
    n = int(math.ceil(s)) + 3
    size = n * 2
    big = Image.new("RGBA", (size * ss, size * ss), color + (0,))
    c, r = n * ss, s * ss
    k = r * 0.2
    ImageDraw.Draw(big).polygon(
        [(c, c - r), (c + k, c - k), (c + r, c), (c + k, c + k), (c, c + r), (c - k, c + k), (c - r, c), (c - k, c - k)],
        fill=color + (alpha,),
    )
    return big.resize((size, size), Image.Resampling.LANCZOS)


class _Sparkles:
    """نجوم رباعية بتلمع وتخفت (كل نجمة بتوقيت مختلف)."""

    def __init__(self, spots: list[tuple[float, float, float, float]], color: tuple) -> None:
        self.spots, self.color = spots, color

    def paste(self, img: "Image.Image", phase: float) -> None:
        for x, y, s, off in self.spots:
            t = _wave(phase * 2, off) ** 2.2
            if t < 0.06:
                continue
            tile = _star_tile(s * (0.45 + 0.55 * t), self.color, int(60 + 195 * t))
            _paste_clipped(img, tile, int(x - tile.width // 2), int(y - tile.height // 2))


class _ProgressRing:
    """حلقة تقدم دايرية حوالين صورة الحساب (بدل الشريط الأفقي).
    مرسومة بدقة 4x عشان الحواف تطلع ناعمة، وبلمعة بتلف على الجزء المليان."""

    def __init__(self, cx: int, cy: int, r_in: int, r_out: int, ratio: float, *, dark: tuple, light: tuple,
                 hilite: tuple, track: tuple, disc: tuple = (4, 0, 8), rim: tuple | None = None,
                 rim_gap: int = 2, rim_w: int = 3, outer: tuple | None = None, outer_r: int = 0, outer_w: int = 2,
                 ss: int | None = None) -> None:
        ss = ss or RING_SS
        reach = max(r_out + (rim_gap + rim_w if rim else 0), outer_r + 1 if outer else 0)
        self.half = reach + 4
        self.box = (cx - self.half, cy - self.half)
        size = self.half * 2 * ss
        c = self.half * ss
        self._size, self._r_out, self._hilite = size, r_out, hilite

        def ell(r: float) -> tuple:
            r *= ss
            return (c - r, c - r, c + r, c + r)

        self._ell = ell
        annulus = Image.new("L", (size, size), 0)
        ad = ImageDraw.Draw(annulus)
        ad.ellipse(ell(r_out), fill=255)
        ad.ellipse(ell(r_in), fill=0)

        layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        ld.ellipse(ell(r_in), fill=disc + (255,))                                       # خلفية غامقة ورا الصورة
        layer.paste(Image.new("RGBA", (size, size), track + (255,)), (0, 0), annulus)   # مسار الحلقة (الجزء الفاضي)
        if rim:
            ld.ellipse(ell(r_out + rim_gap + rim_w), outline=rim + (255,), width=rim_w * ss)
        if outer:
            ld.ellipse(ell(outer_r), outline=outer + (255,), width=outer_w * ss)

        self.sweep = 0.0
        self._arc = Image.new("L", (size, size), 0)
        if ratio > 0:
            full = ratio >= 0.999
            sweep = 360.0 if full else max(360.0 * ratio, 12.0)
            self.sweep = sweep
            mid, cap = (r_in + r_out) / 2 * ss, (r_out - r_in) / 2 * ss

            def end_pt(ang: float) -> tuple:
                return c + mid * math.cos(math.radians(ang)), c + mid * math.sin(math.radians(ang))

            if full:
                arc = annulus.copy()
            else:
                arc = Image.new("L", (size, size), 0)
                ImageDraw.Draw(arc).pieslice(ell(r_out + 3), -90, -90 + sweep, fill=255)
                arc = ImageChops.multiply(arc, annulus)
                cd = ImageDraw.Draw(arc)
                for ang in (-90, -90 + sweep):                                           # أطراف مدوّرة
                    ax, ay = end_pt(ang)
                    cd.ellipse((ax - cap, ay - cap, ax + cap, ay + cap), fill=255)
            fill = Image.new("RGB", (size, size), dark)
            fd = ImageDraw.Draw(fill)
            steps = max(int(sweep / 3), 2)
            for k in range(steps):
                t = (k + 0.5) / steps
                if full:
                    t = 1 - abs(2 * t - 1)      # متماثل عشان مفيش خط وصل عند القمة
                fd.pieslice(ell(r_out + 3), -90 + sweep * k / steps, -90 + sweep * (k + 1) / steps + 0.8,
                            fill=_lerp_color(dark, light, t))
            if not full:
                ax, ay = end_pt(-90 + sweep)
                fd.ellipse((ax - cap, ay - cap, ax + cap, ay + cap), fill=light)
            layer.paste(fill.convert("RGBA"), (0, 0), arc)
            self._arc = arc
        self._base = layer

    def frame(self, phase: float, shimmer: bool = True) -> "Image.Image":
        big = self._base
        if shimmer and self.sweep > 0:
            big = big.copy()
            tail = min(70.0, self.sweep * 0.55)
            head = self.sweep * phase           # مكان راس اللمعة على طول الجزء المليان (بيلف ويرجع للبداية من غير قفزة)
            comet = Image.new("L", (self._size, self._size), 0)
            cd = ImageDraw.Draw(comet)
            n = 9
            for i in range(n):
                hi, lo = head - tail * i / n, head - tail * (i + 1) / n
                if lo >= 0:
                    spans = [(lo, hi)]
                elif hi <= 0:
                    spans = [(lo + self.sweep, hi + self.sweep)]
                else:                            # الديل بيعدّي على نقطة البداية فبنكمّله من النهاية
                    spans = [(0, hi), (lo + self.sweep, self.sweep)]
                for lo_a, hi_a in spans:
                    cd.pieslice(self._ell(self._r_out + 3), -90 + lo_a, -90 + hi_a + 0.6,
                                fill=int(240 * (1 - i / n) ** 1.7))
            comet = ImageChops.multiply(comet, self._arc)
            big.paste(Image.new("RGBA", big.size, self._hilite + (255,)), (0, 0), comet)
        return big.resize((self.half * 2, self.half * 2), Image.Resampling.LANCZOS)


def _pct_pill(text: str, line: tuple) -> "Image.Image":
    """كبسولة النسبة المئوية اللي بتقعد على الحلقة."""
    font = get_font(20, "bold")
    tw = ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength(text, font=font)
    w, h, ss = int(tw) + 28, 28, 4
    big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius=h * ss // 2,
                                          fill=(18, 8, 32, 255), outline=line + (255,), width=2 * ss)
    pill = big.resize((w, h), Image.Resampling.LANCZOS)
    pd = ImageDraw.Draw(pill)
    box = pd.textbbox((0, 0), text, font=font)   # نوسّط الشكل الفعلي للحروف (مش صندوق الخط) أفقيًا ورأسيًا
    pd.text(((w - (box[2] - box[0])) / 2 - box[0], (h - (box[3] - box[1])) / 2 - box[1]), text, font=font, fill=(255, 255, 255))
    return pill


def _ratio_text(ratio: float) -> str:
    return "100%" if ratio >= 0.999 else f"{int(ratio * 100)}%"


def _frames_to_gif(rendered: list, durs: list[int], static: "Image.Image | None" = None, focus: tuple | None = None) -> bytes:
    """بيحوّل فريمات RGB لـ GIF واحد بباليتة موحّدة (من غير وميض).
    static = الخلفية الثابتة: لو موجودة بنحفظ بس البيكسلات اللي اتغيّرت (حجم أصغر وصورة أثبت)."""
    sw, sh = rendered[0].size
    n = len(rendered)
    picks = sorted({0, n // 3, 2 * n // 3, n - 1})
    if static is None:
        mosaic = Image.new("RGB", (sw, sh * len(picks)))
        for k, i in enumerate(picks):
            mosaic.paste(rendered[i], (0, k * sh))
    else:
        union = None
        for fr in rendered:
            bb = ImageChops.difference(fr, static).getbbox()
            if bb:
                union = bb if union is None else (min(union[0], bb[0]), min(union[1], bb[1]), max(union[2], bb[2]), max(union[3], bb[3]))
        union = union or (0, 0, sw, sh)
        uw, uh = union[2] - union[0], union[3] - union[1]
        mosaic = Image.new("RGB", (max(sw, uw * len(picks)), sh + uh))
        mosaic.paste(static, (0, 0))
        for k, i in enumerate(picks):          # الأجزاء المتحركة بتاخد وزن أكبر في اختيار الألوان
            mosaic.paste(rendered[i].crop(union), (k * uw, sh))
    boxes = [focus] if focus and isinstance(focus[0], int) else list(focus or [])
    if boxes:   # مناطق مهمة (زي صورة العضو واللوجو): بنزوّد وزنها في اختيار الألوان عشان متطلعش منقّطة
        strip_h = max(b[3] - b[1] for b in boxes)
        strip_w = sum((b[2] - b[0]) * len(picks) for b in boxes)
        extra = Image.new("RGB", (max(mosaic.width, strip_w), mosaic.height + strip_h))
        extra.paste(mosaic, (0, 0))
        x = 0
        for b in boxes:
            for i in picks:
                extra.paste(rendered[i].crop(b), (x, mosaic.height))
                x += b[2] - b[0]
        mosaic = extra
    pal = mosaic.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    best = b""
    fs = Image.Dither.FLOYDSTEINBERG
    for scale in (1.0, 0.8, 0.64, 0.5):   # لو الحجم كبير نصغّر لحد ما يدخل في حد ديسكورد
        size = (int(sw * scale), int(sh * scale))
        frs = rendered if scale == 1.0 else [im.resize(size, Image.Resampling.LANCZOS) for im in rendered]
        if static is None:
            outs = [im.quantize(palette=pal, dither=fs) for im in frs]
        else:
            st = static if scale == 1.0 else static.resize(size, Image.Resampling.LANCZOS)
            base_p = st.quantize(palette=pal, dither=fs)
            outs = []
            for im in frs:
                diff = ImageChops.difference(im, st).convert("L").point([0 if v <= 1 else 255 for v in range(256)])
                bb = diff.getbbox()
                if bb is None:
                    outs.append(base_p)
                    continue
                out = base_p.copy()
                out.paste(im.crop(bb).quantize(palette=pal, dither=fs), bb[:2], diff.crop(bb))
                outs.append(out)
        buf = io.BytesIO()
        outs[0].save(buf, format="GIF", save_all=True, append_images=outs[1:], duration=durs, loop=0, optimize=False)
        best = buf.getvalue()
        if len(best) <= CARD_GIF_OUT_MAX_BYTES:
            break
    return best


# ───── 💎 كارت البروفايل الفخم: بسيط، من غير صناديق، خطوط رفيعة بتتلاشى، وإطار مزدوج ─────
def _fade_hline(ov: "Image.Image", x0: int, x1: int, y: int, color: tuple, peak: int, mode: str = "right", width: int = 2) -> None:
    """خط أفقي رفيع بيتلاشى: right = من الشمال للتلاشي يمين، bell = أقوى في النص."""
    d = ImageDraw.Draw(ov)
    span = max(x1 - x0, 1)
    for x in range(x0, x1):
        t = (x - x0) / span
        a = peak * (1 - t) if mode == "right" else peak * math.sin(math.pi * t)
        d.line((x, y, x, y + width - 1), fill=color + (int(a),))


def _fade_vline(ov: "Image.Image", x: int, y0: int, y1: int, color: tuple, peak: int) -> None:
    d = ImageDraw.Draw(ov)
    span = max(y1 - y0, 1)
    for y in range(y0, y1):
        d.line((x, y, x, y), fill=color + (int(peak * math.sin(math.pi * (y - y0) / span)),))


def _diamond(d, cx: float, cy: float, r: float, fill: tuple) -> None:
    d.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], fill=fill)


def _grad_text(img: "Image.Image", xy: tuple, text: str, font, anchor: str, top: tuple, bottom: tuple) -> None:
    """نص بتدرّج لوني رأسي (لمعة معدنية خفيفة)."""
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).text(xy, text, font=font, fill=255, anchor=anchor)
    bb = mask.getbbox()
    if not bb:
        return
    grad = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    h = max(bb[3] - bb[1], 1)
    for y in range(bb[1], bb[3] + 1):
        gd.line((bb[0], y, bb[2], y), fill=_lerp_color(top, bottom, (y - bb[1]) / h) + (255,))
    grad.putalpha(mask)
    img.alpha_composite(grad)

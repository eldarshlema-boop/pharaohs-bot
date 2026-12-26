"""كارت البروفايل: بانر كبير، اسم داخل خرطوش فرعوني، شريط تقدم، وإحصائيات واضحة."""
from __future__ import annotations

import base64
import io
import math
import random
from functools import lru_cache

from pharaohs.cards.base import (
    CARD_GIF_MAX_FRAMES,
    CARD_H,
    CARD_W,
    _diamond,
    _paste_clipped,
    _pattern_overlay,
    get_logo,
    FRAMES,
    _circle_avatar,
    _fit_font,
    _frames_to_gif,
    _lerp_color,
    _sample_gif,
    clean_name,
    get_font,
    get_theme,
    shape,
)
from pharaohs.logsetup import log
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter
from pharaohs.utils.embeds import compact_number, format_minutes
from pharaohs.utils.helpers import weekly_level_xp

W = 800
PX = 24
PANEL_H = 420                         # ارتفاع اللوح الزجاجي (ثابت في الحالتين)
PY_BANNER = 660                       # اللوح بيبدأ من هنا لو العضو شاري بانر (البانر أكبر من الأول: كان 600)
H, PY = PY_BANNER + PANEL_H, PY_BANNER   # أبعاد كارت البانر (متسابين كما هم لأن كروت تانية ممكن تستخدمهم)
AV = 190
AV_X = (W - AV) // 2          # الصورة في النص فوق منصة اللوح
AV_Y = PY - 125
WHITE = (255, 255, 255)


# ───── طبقات مشتركة بتستخدمها كروت تانية (bank, shop, missions...) ─────
def _theme_hilite(theme: "CardTheme") -> tuple:
    if theme.key == "default":
        return (232, 190, 255)
    return tuple(int(c + (255 - c) * 0.65) for c in theme.light)


def _glow(center: tuple, radius: int, color: tuple, alpha: int, blur: int, size: tuple | None = None) -> "Image.Image":
    """هالة ضوء ناعمة: دايرة ملوّنة بتتغبّش، بحجم الكارت (CARD_W × CARD_H) افتراضيًا. بتستخدمها _lux_under."""
    w, h = size or (CARD_W, CARD_H)
    layer = Image.new("RGBA", (w, h), tuple(color[:3]) + (0,))
    cx, cy = center
    ImageDraw.Draw(layer).ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=tuple(color[:3]) + (alpha,))
    return layer.filter(ImageFilter.GaussianBlur(blur))


@lru_cache(maxsize=16)
def _lux_under(theme_key: str) -> "Image.Image":
    """طبقة الخلفية اللي تحت صورة العضو: تدرّج غامق + هالتين خفاف + زخرفة الثيم باهتة جدًا (بتتحسب مرة لكل ثيم)."""
    theme = get_theme(theme_key)
    W, H = CARD_W, CARD_H
    base = Image.new("RGB", (W, H), theme.bg_left)
    other = Image.new("RGB", (W, H), _lerp_color(theme.bg_right, theme.bg_left, 0.3))
    mask = Image.linear_gradient("L").rotate(90).resize((W, H))
    img = Image.composite(other, base, mask).convert("RGBA")
    img.alpha_composite(_glow((190, 235), 200, theme.accent, 70, 90))
    img.alpha_composite(_glow((880, 40), 140, theme.accent, 34, 80))
    pat = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _pattern_overlay(ImageDraw.Draw(pat), theme)
    pat.putalpha(pat.getchannel("A").point(lambda v: int(v * 0.4)))   # الزخرفة تفضل موجودة بس هادية
    img.alpha_composite(pat)
    return img


@lru_cache(maxsize=16)
def _lux_over(theme_key: str, W: int = CARD_W, H: int = CARD_H) -> "Image.Image":
    """طبقة فوق الخلفية: تعتيم الأطراف + علامة اللوجو المائية + زجاجة غامقة + إطار رفيع مزدوج."""
    theme = get_theme(theme_key)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    rg = Image.radial_gradient("L").resize((W, H), Image.Resampling.BILINEAR)
    vig = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    vig.putalpha(rg.point(lambda v: int(v * v / 255 * 0.5)))
    out.alpha_composite(vig)
    wm_size = min(400, H - 40)
    _paste_clipped(out, get_logo(wm_size, 0.055, theme.dark, theme.light), 560, (H - wm_size) // 2 + round(12 * H / 500))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rounded_rectangle((14, 14, W - 15, H - 15), radius=34, fill=(0, 0, 0, 78), outline=theme.light + (120,), width=2)
    od.rounded_rectangle((22, 22, W - 23, H - 23), radius=27, outline=theme.light + (38,), width=1)
    for cx, cy in ((W // 2, 14), (W // 2, H - 15)):                 # معينين صغيرين في منتصف الإطار
        _diamond(od, cx, cy, 6, theme.light + (235,))
    out.alpha_composite(ov)
    return out


def _progress(d: dict) -> tuple[float, str, str]:
    if d.get("is_bot"):
        return 1.0, "خزنة الضرايب والفعاليات", f"{d['coins']:,}"
    if d["next_name"]:
        span = max(d["next_xp"] - d["stage_min"], 1)
        ratio = min(max((d["xp"] - d["stage_min"]) / span, 0), 1)
        return ratio, f"الجاية: {d['next_name']}", f"{d['xp']:,} / {d['next_xp']:,} XP"
    return 1.0, "وصلت لأعلى مرحلة", f"{d['xp']:,} XP"


def _cover(source) -> "Image.Image | None":
    """بيملا مساحة البانر بالصورة من غير مط (قص من النص، ومايل لفوق شوية عشان الوشوش).
    البانر بيتعمل بس من الصورة اللي العضو شاراها؛ صورة البروفايل نفسها مش بتتحط بانر أبدًا."""
    if source is None or (not isinstance(source, Image.Image) and not source):
        return None
    try:
        pic = source if isinstance(source, Image.Image) else Image.open(io.BytesIO(source))
        pic = pic.convert("RGBA")
    except Exception:
        log.exception("Card art failed to open")
        return None
    h = PY_BANNER + PANEL_H
    art_h = PY_BANNER + 90   # الجزء الباين فوق اللوح
    scale = max(W / pic.width, art_h / pic.height)
    pic = pic.resize((math.ceil(pic.width * scale), math.ceil(pic.height * scale)), Image.Resampling.LANCZOS)
    x, y = (pic.width - W) // 2, (pic.height - art_h) // 3
    out = Image.new("RGBA", (W, h), (0, 0, 0, 255))
    out.paste(pic.crop((x, y, x + W, y + art_h)), (0, 0))
    tail = out.crop((0, art_h - (h - art_h), W, art_h)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    out.paste(tail, (0, art_h))   # انعكاس تحت اللوح (بيتغبّش)
    return out


# لوجو البوت (العنكبوت): قناع صغير متضمّن في الكود، بيتكبّر ويتنعّم وقت الرسم من غير أي ملف خارجي
_SPIDER_MASK_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAACoAAAAyCAAAAAAPLRZxAAAD1ElEQVR42pWWf0icdRzHX89zz+ncadM5zWnLnJupfyS1qI0GtUVFq+ZsJRQjinCxgo0RRdCKEELECqkQ5BgxMBPzHxuSkLj9kR6JXHEJbpObUTadzold/jrPe/fH89x5N49W37++z/vz+n7u+X6ez4+D/7/uBsAyNxgOxjYxU82jAA3uaCKVXgOsfZ50Ms2vYkgfzjCSPRZ7waOR7Qleratch5NDSzuTyLyJwgKW17JnEsWzvcBibUuyU7OpY8BDy2iSGCiDl6WcW660TzpqWIvbEqT9AhRJ3xgXCS6fSFD8gm1qTRFDCeZ9AAbUfVTeKuXRoCdSoD0qckvtz54+DRj3jUpyEdLWFGijXrUkDdzrPO+RcEmeFOgh9RkhHbZicV0BSmBLCvQ6jxtTEAEsgCKWeAHeGlvI3pXf+T2YUWheXRh6cOU4PHyT3fFIS/UYETmrtsvrHjnWJi3PS9J4+vOay3DQUb0PUJduNMyMVcdOXDwVGj2a4TlMGgdDPjs5SsN6EihsuqaNq7fWDfnh/lN2UngCGhuXFO6oeO5IR5z68FBJdZsk+Se6nXQ2YVZabs0la1FaXPcYDJ/dsrkiIs1APA1c1VmAOSZNBOKk/5rkBaxjuRtiOKDZPPe6027jLumDlNUVks9VKHU5ZJ9Gctx+9WwEN4V0hmyp54SDWu0SXFT/reTb0nY4pyCvO6iB1AQHZkOVSWS3LluAVEqlg0KWBKSN69MYZvCa1AzwogTEUYa1B6B+9JcyPABjkt5wQrCOBgBfpAuAOmmuCxMWoNSuFQ8rwHcAfAF4FooA8D6zlh3FhCg//2a/yk+YgNd+eyDbDNiGHy6xhAl/MOm0n29xu6EPgGl4bEfml859lrmBCdPEinoFpmB5EmgGLsCmWKcigAnDZDlCGLYacBJ412lFTpA8q8OY8CtFDnoHvCk4D4OrwCdQYhvWzIU/Ae6U4uVg7/LbK5x+4Vgyl8eMeAcBeEqaTfqGfqkcgILQebu4V3EBMPcXl5LQq7AKwM6oz0YHnYsO3WAyCXWxEgSggh9t9B0abdM5kvp7Whqf2bvjNwdtNDC531a+JrwjAX0pygX7zEMTERvdu1ReAEDw78L7E9Cnd60NA/AIxZaN1rRcscucYNXmBHSpfHoOgCNXvqmypUoeGM8FF7TNNybGav4MGFD1e447I65+3Ft/AKia8yagvqkcsN77KliRPEwAyOhrS9D6nSFkpSzwff1l8X1B4JV/HbV166OrpZYUP7y+vHOxNMtf6LzNBHfFEr8z+7bTfrc9TO7Z+x/+GbjSgMyMDfo/S7Xq/Yby9bMAAAAASUVORK5CYII="
)


@lru_cache(maxsize=8)
def _spider_mask(height: int) -> "Image.Image":
    raw = Image.open(io.BytesIO(base64.b64decode(_SPIDER_MASK_B64))).convert("L")
    w = round(height * raw.width / raw.height)
    up = raw.resize((w, height), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(height / 130))
    return up.point(lambda v: 0 if v < 125 else 255 if v > 165 else int((v - 125) * 255 / 40))


def _spider_logo(height: int, alpha: float, color: tuple, glow: float = 0.0) -> "Image.Image":
    """لوجو العنكبوت بلون الثيم وشفافية alpha، ومعاه توهج ناعم لو glow > 0."""
    m = _spider_mask(height)
    out = Image.new("RGBA", m.size, color + (0,))
    out.putalpha(m.point(lambda v: int(v * alpha)))
    if glow > 0:
        halo = Image.new("RGBA", m.size, color + (0,))
        halo.putalpha(m.point(lambda v: int(v * glow)))
        pad = 40
        canvas = Image.new("RGBA", (m.width + pad * 2, m.height + pad * 2), color + (0,))
        canvas.alpha_composite(halo, (pad, pad))
        canvas = canvas.filter(ImageFilter.GaussianBlur(14))
        canvas.alpha_composite(out, (pad, pad))
        return canvas
    return out


def _star(d, cx, cy, r, fill):
    """لمعة رباعية الأطراف."""
    k = r * 0.2
    d.polygon([(cx, cy - r), (cx + k, cy - k), (cx + r, cy), (cx + k, cy + k),
               (cx, cy + r), (cx - k, cy + k), (cx - r, cy), (cx - k, cy - k)], fill=fill)


def _plain_bg(theme) -> "Image.Image":
    """مكان البانر لو العضو مشترّاش: تدرّج عميق + لمعة + أشعة ضوء + بوكيه ولمعات + لوجو السيرفر باهت."""
    h = PY_BANNER + PANEL_H
    top = _lerp_color(theme.bg_right, (0, 0, 0), 0.28)
    bottom = _lerp_color(theme.bg_left, (0, 0, 0), 0.66)
    mask = Image.linear_gradient("L").resize((W, h))
    img = Image.composite(Image.new("RGB", (W, h), bottom), Image.new("RGB", (W, h), top), mask).convert("RGBA")

    glow = Image.new("RGBA", (W, h), theme.accent + (0,))   # لمعة من الركن الشمال + هالة خلف اللوجو
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-280, -220, 480, 520), fill=theme.accent + (120,))
    gd.ellipse((380, 40, 860, 520), fill=theme.light + (46,))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(120)))

    rays = Image.new("RGBA", (W, h), (255, 255, 255, 0))     # أشعة ضوء مائلة ناعمة
    rd = ImageDraw.Draw(rays)
    for x0, wd, al in ((470, 70, 26), (600, 38, 20), (320, 30, 14)):
        rd.polygon([(x0, -20), (x0 + wd, -20), (x0 - 330 + wd, 640), (x0 - 330, 640)], fill=theme.light + (al,))
    img.alpha_composite(rays.filter(ImageFilter.GaussianBlur(20)))

    try:   # لوجو البوت كبير وباهت في النص فوق الصورة
        lg = _spider_logo(430, 0.17, theme.light, glow=0.28)
        _paste_clipped(img, lg, (W - lg.width) // 2, 52)
    except Exception:
        log.exception("Logo watermark failed on plain profile background")

    rnd = random.Random(7)                                    # بوكيه + لمعات (ثابتة لكل كارت)
    bok = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bok)
    for _ in range(26):
        r = rnd.randint(7, 30)
        x, y = rnd.randint(30, W - 30), int(rnd.random() ** 1.4 * 560) + 30
        bd.ellipse((x - r, y - r, x + r, y + r), fill=theme.light + (rnd.randint(10, 30),))
    img.alpha_composite(bok.filter(ImageFilter.GaussianBlur(2)))
    sp = Image.new("RGBA", (W, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sp)
    for _ in range(9):
        _star(sd, rnd.randint(60, W - 60), rnd.randint(60, 520), rnd.randint(5, 11), _lerp_color(theme.light, WHITE, 0.6) + (rnd.randint(110, 200),))
    img.alpha_composite(sp.filter(ImageFilter.GaussianBlur(0.6)))
    return img


def _rounded_mask(size, radius: int) -> "Image.Image":
    big = Image.new("L", (size[0] * 3, size[1] * 3), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, size[0] * 3 - 1, size[1] * 3 - 1), radius=radius * 3, fill=255)
    return big.resize(size, Image.Resampling.LANCZOS)


def _text(d, xy, value, size, fill, anchor="rm", weight="bold", max_w=None):
    text = shape(value)
    font = _fit_font(d, text, max_w, size, weight) if max_w else get_font(size, weight)
    d.text(xy, text, font=font, fill=fill, anchor=anchor)
    return d.textlength(text, font=font)


def _icon(kind: str, color: tuple) -> "Image.Image":
    """أيقونات صغيرة مرسومة (من غير ملفات): عملة، رسالة، كأس، ميكروفون."""
    S = 4
    im = Image.new("RGBA", (32 * S, 32 * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c, w = color + (255,), 3 * S

    def box(*v):
        return tuple(n * S for n in v)

    if kind == "coin":
        d.ellipse(box(3, 3, 29, 29), outline=c, width=w)
        d.polygon([(16 * S, 9 * S), (22 * S, 21 * S), (10 * S, 21 * S)], fill=c)
    elif kind == "chat":
        d.rounded_rectangle(box(2, 5, 30, 24), radius=8 * S, outline=c, width=w)
        d.polygon([(8 * S, 22 * S), (7 * S, 30 * S), (16 * S, 23 * S)], fill=c)
    elif kind == "cup":
        d.pieslice(box(7, -9, 25, 20), 0, 180, fill=c)
        d.arc(box(2, 5, 12, 15), 90, 270, fill=c, width=w)
        d.arc(box(20, 5, 30, 15), 270, 90, fill=c, width=w)
        d.rectangle(box(14, 18, 18, 26), fill=c)
        d.rounded_rectangle(box(9, 25, 23, 29), radius=2 * S, fill=c)
    else:
        d.rounded_rectangle(box(11, 2, 21, 20), radius=5 * S, fill=c)
        d.arc(box(6, 8, 26, 25), 0, 180, fill=c, width=w)
        d.rectangle(box(15, 24, 17, 29), fill=c)
        d.rounded_rectangle(box(10, 28, 22, 31), radius=S, fill=c)
    return im.resize((32, 32), Image.Resampling.LANCZOS)


def _plate_path(py: int) -> list:
    """حافة المنصة: مستقيمة بتطلع بزاوية 45° في النص (تاج هندسي) تحمل الصورة، من غير أي موجات."""
    cx = W // 2
    return [(0, py + 36), (cx - 190, py + 36), (cx - 120, py - 34), (cx + 120, py - 34), (cx + 190, py + 36), (W, py + 36)]


def _panel_mask(py: int, h: int) -> "Image.Image":
    S = 2
    pts = [(x * S, y * S) for x, y in _plate_path(py)]
    big = Image.new("L", (W * S, h * S), 0)
    ImageDraw.Draw(big).polygon(pts + [(W * S, h * S), (0, h * S)], fill=255)
    return big.resize((W, h), Image.Resampling.LANCZOS)


@lru_cache(maxsize=16)
def _plain_bg_cached(theme_key: str) -> "Image.Image":
    return _plain_bg(get_theme(theme_key))


def _blur(layer, r):
    if r < 8:
        return layer.filter(ImageFilter.GaussianBlur(r))
    # التغبيش الكبير على نسخة مصغّرة: نفس الشكل تقريبًا وأسرع بكتير
    k = 4
    small = layer.resize((layer.width // k, layer.height // k), Image.Resampling.BOX)
    return small.filter(ImageFilter.GaussianBlur(r / k)).resize(layer.size, Image.Resampling.BILINEAR)


def _hex_pts(cx, cy, r, ss=1):
    return [((cx + r * math.cos(math.radians(-90 + 60 * k))) * ss, (cy + r * math.sin(math.radians(-90 + 60 * k))) * ss) for k in range(6)]


def _hex_progress(pts, ratio):
    """نقط على محيط السداسي من الرأس العلوي مع عقارب الساعة لحد نسبة التقدم."""
    ring = pts + [pts[0]]
    sides = [math.dist(ring[i], ring[i + 1]) for i in range(6)]
    left = sum(sides) * ratio
    out = [ring[0]]
    for i, ln in enumerate(sides):
        if left <= 0:
            break
        f = min(left / ln, 1)
        out.append((ring[i][0] + (ring[i + 1][0] - ring[i][0]) * f, ring[i][1] + (ring[i + 1][1] - ring[i][1]) * f))
        left -= ln
    return out


def _measure(d, value, size, weight="bold"):
    return d.textlength(shape(value), font=get_font(size, weight))


def _web(layer_draw, ox, oy, mirror, color):
    """ركن شبكة عنكبوت رفيع (خيوط + أقواس) بيتقص بحدود اللوح."""
    sgn = -1 if mirror else 1
    angles = [6, 24, 42, 60, 78]
    ends = [(ox + sgn * 330 * math.cos(math.radians(a)), oy + 330 * math.sin(math.radians(a))) for a in angles]
    for e in ends:
        layer_draw.line((ox, oy, e[0], e[1]), fill=color, width=1)
    for r in (60, 115, 175, 240, 300):
        pts = [(ox + sgn * r * math.cos(math.radians(a)), oy + r * math.sin(math.radians(a))) for a in angles]
        for i in range(len(pts) - 1):
            mx, my = (pts[i][0] + pts[i + 1][0]) / 2, (pts[i][1] + pts[i + 1][1]) / 2
            mx, my = ox + (mx - ox) * 0.93, oy + (my - oy) * 0.93   # قوس داخل شوية
            layer_draw.line([pts[i], (mx, my), pts[i + 1]], fill=color, width=1, joint="curve")


def _render(d: dict, avatar_bytes: bytes | None, custom) -> "Image.Image":
    theme = get_theme(d.get("theme"))
    frame = FRAMES.get(d.get("frame") or "")
    light, accent = theme.light, theme.accent
    ring = frame.ring if frame else light
    ink = _lerp_color(theme.bg_right, (0, 0, 0), 0.5)
    soft = _lerp_color(light, WHITE, 0.55)
    is_bot = bool(d.get("is_bot"))
    GOLD = (247, 196, 60)

    # البانر منفصل عن صورة البروفايل: بيظهر بس لو العضو شاريه، ومن غيره مكانه خلفية الثيم
    banner = _cover(custom)
    img = banner or _plain_bg_cached(theme.key).copy()
    PY, H = PY_BANNER, img.height
    AV_Y = PY - 125
    cx0 = W // 2
    clear = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    if banner is not None:
        vg = clear.copy()
        vg.putalpha(Image.radial_gradient("L").resize((W, H)).point(lambda v: int(v * v / 255 * 0.55)))
        img.alpha_composite(vg)
        sheen_top = Image.new("RGBA", (W, 280), (255, 255, 255, 0))
        sheen_top.putalpha(Image.linear_gradient("L").resize((W, 280)).point(lambda v: int((255 - v) * 0.13)))
        img.alpha_composite(sheen_top)
        shade = Image.new("RGBA", (W, 460), ink + (0,))
        shade.putalpha(Image.linear_gradient("L").resize((W, 460)).point(lambda v: int(v * 0.85)))
        img.alpha_composite(shade, (0, H - 460))

    # ───── المنصة: ظل طالع لفوق + زجاج غامق + شبكة عنكبوت في الركنين ─────
    path = _plate_path(PY)
    mask = _panel_mask(PY, H)
    up = Image.new("L", (W, H), 0)
    up.paste(mask, (0, -26))
    cast = clear.copy()
    cast.putalpha(_blur(up, 26).point(lambda v: int(v * 0.75)))
    img.alpha_composite(cast)

    glass = _blur(img, 30)
    glass = Image.alpha_composite(glass, Image.new("RGBA", (W, H), ink + (160,)))
    depth = Image.new("RGBA", (W, H), ink + (0,))
    depth.putalpha(Image.linear_gradient("L").resize((W, H)).point(lambda v: int(max(v - 90, 0) * 0.6)))
    glass = Image.alpha_composite(glass, depth)
    band = clear.copy()
    bdr = ImageDraw.Draw(band)
    for k in range(0, 44, 2):
        bdr.line([(x, y + k) for x, y in path], fill=soft + (int(36 * (1 - k / 44)),), width=3)
    glass = Image.alpha_composite(glass, band)
    web = clear.copy()
    wd = ImageDraw.Draw(web)
    _web(wd, 0, PY + 36, False, soft + (34,))
    _web(wd, W, PY + 36, True, soft + (34,))
    glass = Image.alpha_composite(glass, web)
    streak = clear.copy()
    ImageDraw.Draw(streak).polygon([(230, PY - 40), (330, PY - 40), (90, H), (-10, H)], fill=(255, 255, 255, 18))
    glass = Image.alpha_composite(glass, _blur(streak, 24))
    img.paste(glass, (0, 0), mask)

    glow = clear.copy()
    ImageDraw.Draw(glow).line(path, fill=ring + (175,), width=8, joint="curve")
    img.alpha_composite(_blur(glow, 8))
    edge = clear.copy()
    ed = ImageDraw.Draw(edge)
    ed.line([(x, y + 2) for x, y in path], fill=ink + (120,), width=2, joint="curve")
    ed.line(path, fill=soft + (235,), width=2, joint="curve")
    ed.line([(x, y + 9) for x, y in path], fill=soft + (46,), width=1, joint="curve")   # خط تاني رفيع تحته
    for x, y in (path[2], path[3]):                                                       # معينين على قمة التاج
        ed.polygon([(x, y - 7), (x + 7, y), (x, y + 7), (x - 7, y)], fill=WHITE + (235,))
    img.alpha_composite(edge)

    # ───── الصورة: سداسية، وحلقة التقدم على محيطها ─────
    ratio, next_label, numbers = _progress(d)
    ac_x, ac_y = cx0, AV_Y + AV // 2
    R_ring = AV // 2 + 14
    drop = clear.copy()
    ImageDraw.Draw(drop).polygon(_hex_pts(ac_x, ac_y + 20, R_ring), fill=(0, 0, 0, 210))
    img.alpha_composite(_blur(drop, 18))
    halo = clear.copy()
    ImageDraw.Draw(halo).polygon(_hex_pts(ac_x, ac_y, R_ring + 16), fill=accent + (165,))
    img.alpha_composite(_blur(halo, 26))

    ss = 3
    box = (R_ring + 18) * 2
    layer = Image.new("RGBA", (box * ss, box * ss), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    c = box // 2
    ld.polygon(_hex_pts(c, c, R_ring + 9, ss), fill=ink + (255,), outline=soft + (120,), width=ss)
    track = _hex_pts(c, c, R_ring - 1, ss)
    ld.line(track + [track[0]], fill=_lerp_color(ink, accent, 0.35) + (255,), width=8 * ss, joint="curve")
    if ratio > 0:
        pr = _hex_progress(track, ratio)
        ld.line(pr, fill=ring + (255,), width=8 * ss, joint="curve")
        ld.line(pr, fill=WHITE + (70,), width=3 * ss, joint="curve")
        for ex, ey in (pr[0], pr[-1]):
            ld.ellipse((ex - 4 * ss, ey - 4 * ss, ex + 4 * ss, ey + 4 * ss), fill=ring + (255,))
    img.alpha_composite(layer.resize((box, box), Image.Resampling.LANCZOS), (ac_x - box // 2, ac_y - box // 2))

    av = _circle_avatar(avatar_bytes, AV)
    hx = Image.new("L", (AV * 3, AV * 3), 0)
    ImageDraw.Draw(hx).polygon(_hex_pts(AV // 2, AV // 2, AV // 2 - 1, 3), fill=255)
    hx = hx.resize((AV, AV), Image.Resampling.LANCZOS)
    gloss = Image.new("RGBA", (AV, AV), (255, 255, 255, 0))
    gloss.putalpha(Image.linear_gradient("L").resize((AV, AV)).point(lambda v: int(max(110 - v, 0) * 0.32)))
    av = Image.alpha_composite(av, gloss)
    img.paste(av, (AV_X, AV_Y), hx)
    sp = clear.copy()
    _star(ImageDraw.Draw(sp), ac_x - 52, AV_Y + 26, 12, WHITE + (230,))
    img.alpha_composite(_blur(sp, 0.8))

    # شارة المستوى: معين فيه الرقم بس عند الرأس اليمين التحتاني
    level = "MAX" if is_bot else d.get("weekly_level", 0)
    bx, by = ac_x + R_ring * math.cos(math.radians(30)), ac_y + R_ring * math.sin(math.radians(30))
    rr = 38
    dsh = clear.copy()
    ImageDraw.Draw(dsh).polygon([(bx, by - rr + 8), (bx + rr, by + 8), (bx, by + rr + 8), (bx - rr, by + 8)], fill=(0, 0, 0, 200))
    img.alpha_composite(_blur(dsh, 7))
    g = ImageDraw.Draw(img, "RGBA")
    g.polygon([(bx, by - rr), (bx + rr, by), (bx, by + rr), (bx - rr, by)], fill=ring, outline=ink, width=4)
    g.polygon([(bx, by - rr + 6), (bx + rr - 8, by), (bx, by - 2), (bx - rr + 8, by)], fill=WHITE + (22,))
    _text(g, (bx, by + 1), str(level), 32, ink, "mm", max_w=46)   # الرقم بس

    # ───── الاسم والمرحلة في النص ─────
    name = clean_name(d["name"]) or clean_name(d.get("username", "")) or "عضو"
    ny = PY + 112
    tl = clear.copy()
    _text(ImageDraw.Draw(tl), (cx0, ny + 8), name, 56, (0, 0, 0, 230), "mm", max_w=W - 150)
    img.alpha_composite(_blur(tl, 7))
    tg = clear.copy()
    _text(ImageDraw.Draw(tg), (cx0, ny), name, 56, ring + (120,), "mm", max_w=W - 150)
    img.alpha_composite(_blur(tg, 10))
    g = ImageDraw.Draw(img, "RGBA")
    _text(g, (cx0 + 1, ny + 2), name, 56, ink + (150,), "mm", max_w=W - 150)
    _text(g, (cx0, ny), name, 56, WHITE, "mm", max_w=W - 150)
    stage = "حارس الخزنة" if is_bot else f"مرحلة {d['stage_name']}"
    title = d.get("title")
    w1 = _measure(g, stage, 26, "bold")
    w2 = _measure(g, f"· {title}", 22, "regular") if title else 0
    total = w1 + (14 + w2 if title else 0)
    if total > W - 140:
        title, w2, total = None, 0, w1
    xr = cx0 + total / 2
    _text(g, (xr, PY + 160), stage, 26, light, "rm")
    if title:
        _text(g, (xr - w1 - 14, PY + 161), f"· {title}", 22, soft, "rm", "regular")

    # ───── شريط التقدم: شرائح مائلة ─────
    y = PY + 202
    L, R = 56, W - 56
    _text(g, (R, y), next_label, 21, WHITE, max_w=420)
    _text(g, (L, y), numbers, 20, soft, "lm", "regular")
    N, gap, sk, bh = 24, 6, 9, 16
    sw = (R - L - sk - gap * (N - 1)) / N
    top_b = y + 22
    fill_n = ratio * N
    trk = _lerp_color(ink, accent, 0.28)
    lit = clear.copy()
    ld2 = ImageDraw.Draw(lit)
    for i in range(N):                                   # i = 0 على اليمين
        x1 = R - i * (sw + gap)
        x0 = x1 - sw
        poly = [(x0 + sk, top_b), (x1 + sk, top_b), (x1, top_b + bh), (x0, top_b + bh)]
        k = min(max(fill_n - i, 0), 1)
        if k <= 0:
            g.polygon(poly, fill=trk + (200,), outline=soft + (28,))
        else:
            col = _lerp_color(accent, soft, i / max(N - 1, 1))
            g.polygon(poly, fill=col + (int(70 + 185 * k),))
            if k >= 1:
                g.line((x0 + sk + 1, top_b + 2, x1 + sk - 1, top_b + 2), fill=WHITE + (110,), width=1)
                ld2.polygon(poly, fill=ring + (150,))
    img.alpha_composite(_blur(lit, 7))
    g = ImageDraw.Draw(img, "RGBA")
    if ratio > 0:
        tx = R - min(fill_n, N) * (sw + gap) + gap + sk / 2
        sp = clear.copy()
        _star(ImageDraw.Draw(sp), tx, top_b + bh / 2, 15, WHITE + (255,))
        img.alpha_composite(_blur(sp, 1.1))
        g = ImageDraw.Draw(img, "RGBA")

    # ───── الإحصائيات: بلاطات زجاجية بزوايا مقطوعة ─────
    rank = d["rank"] if isinstance(d["rank"], str) else f"#{d['rank']}"
    top3 = (not is_bot) and isinstance(d["rank"], int) and d["rank"] <= 3
    stats = [("العملات", "coin", compact_number(d["coins"]), None),
             ("الرسائل", "chat", "∞" if is_bot else f"{d['messages']:,}", None),
             ("الترتيب", "cup", "∞" if is_bot else rank, GOLD if top3 else None),
             ("الفويس", "mic", "24/7" if is_bot else format_minutes(d["voice"]), None)]
    tgap = 12
    tw = (R - L - 3 * tgap) // 4
    t0, t1 = PY + 262, PY + 374
    cut = 18
    tiles = clear.copy()
    td = ImageDraw.Draw(tiles)
    for i, (label, kind, value, tint) in enumerate(stats):
        x1 = R - i * (tw + tgap)
        x0 = x1 - tw
        pts = [(x0, t0), (x1 - cut, t0), (x1, t0 + cut), (x1, t1), (x0 + cut, t1), (x0, t1 - cut)]
        td.polygon(pts, fill=soft + (22,), outline=soft + (62,))
        col = tint or ring
        td.line([(x1 - cut, t0), (x1, t0 + cut)], fill=col + (255,), width=3)
        td.line([(x0 + cut, t1), (x0, t1 - cut)], fill=col + (255,), width=3)
    img.alpha_composite(tiles)
    for i, (label, kind, value, tint) in enumerate(stats):
        cx = R - i * (tw + tgap) - tw // 2
        col = tint or ring
        ic = _icon(kind, col)
        icg = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        icg.paste(ic, (16, 16))
        icg = _blur(icg, 5)
        img.alpha_composite(icg, (cx - 32, t0 + 10 - 16))
        img.alpha_composite(icg, (cx - 32, t0 + 10 - 16))
        img.alpha_composite(ic, (cx - 16, t0 + 10))
        g = ImageDraw.Draw(img, "RGBA")
        _text(g, (cx + 1, t0 + 68), value, 34, (0, 0, 0, 150), "mm", max_w=tw - 18)
        _text(g, (cx, t0 + 66), value, 34, tint or WHITE, "mm", max_w=tw - 18)
        _text(g, (cx, t0 + 95), label, 18, soft, "mm", "regular")

    # ───── متصدر الأسبوع: كبسولة زجاج بتاج ─────
    place = d.get("weekly_place")
    if place:
        medal = {1: GOLD, 2: (206, 214, 226), 3: (222, 148, 92)}.get(place, soft)
        label = shape({1: "الأول هذا الأسبوع", 2: "التاني هذا الأسبوع", 3: "التالت هذا الأسبوع"}.get(place, "متصدر الأسبوع"))
        font = get_font(24, "bold")
        x0, y0, hh = 36, 36, 56
        x1 = int(x0 + g.textlength(label, font=font) + 94)
        pg = clear.copy()
        ImageDraw.Draw(pg).rounded_rectangle((x0, y0, x1, y0 + hh), radius=hh // 2, fill=medal + (70,))
        img.alpha_composite(_blur(pg, 10))
        pill = _blur(img.crop((x0, y0, x1, y0 + hh)), 14)
        pill = Image.alpha_composite(pill, Image.new("RGBA", pill.size, ink + (170,)))
        img.paste(pill, (x0, y0), _rounded_mask(pill.size, hh // 2))
        g = ImageDraw.Draw(img, "RGBA")
        g.rounded_rectangle((x0, y0, x1, y0 + hh), radius=hh // 2, outline=medal, width=2)
        cx, cy = x1 - 34, y0 + hh // 2
        g.polygon([(cx - 16, cy + 8), (cx - 18, cy - 10), (cx - 8, cy - 2), (cx, cy - 14),
                   (cx + 8, cy - 2), (cx + 18, cy - 10), (cx + 16, cy + 8)], fill=medal)
        g.rounded_rectangle((cx - 16, cy + 11, cx + 16, cy + 16), radius=2, fill=medal)
        g.text((x1 - 62, cy + 1), label, font=font, fill=medal, anchor="rm")

    # ───── حبيبات فيلم خفيفة + إطار متدرّج ─────
    noise = Image.effect_noise((W, H), 64)
    for col, fn in ((WHITE, lambda v: int(max(v - 128, 0) * 0.14)), ((0, 0, 0), lambda v: int(max(128 - v, 0) * 0.14))):
        gr = Image.new("RGBA", (W, H), col + (0,))
        gr.putalpha(noise.point(fn))
        img.alpha_composite(gr)
    border = clear.copy()
    bd = ImageDraw.Draw(border)
    bd.rounded_rectangle((1, 1, W - 2, H - 2), radius=51, outline=ring + (200,), width=4)
    bd.rounded_rectangle((11, 11, W - 12, H - 12), radius=42, outline=soft + (50,), width=1)
    img.alpha_composite(border)
    hl = clear.copy()
    ImageDraw.Draw(hl).rounded_rectangle((1, 1, W - 2, H - 2), radius=51, outline=WHITE + (235,), width=3)
    diag = Image.blend(Image.linear_gradient("L").resize((W, H)), Image.linear_gradient("L").rotate(90).resize((W, H)), 0.5)
    hl.putalpha(Image.composite(diag.point(lambda v: max(0, 215 - int(v * 1.9))), Image.new("L", (W, H), 0), hl.getchannel("A")))
    img.alpha_composite(hl)
    img.putalpha(_rounded_mask((W, H), 52))
    return img


def render_profile_card(d: dict, avatar_bytes: bytes | None) -> tuple[bytes, str]:
    """PNG واضح، ولو خلفية العضو GIF الكارت بيتحرك معاها. بترجع (البايتات, الامتداد)."""
    raw = d.get("bg_image")
    if raw and raw[:3] == b"GIF":
        try:
            frames, durs = _sample_gif(Image.open(io.BytesIO(raw)), CARD_GIF_MAX_FRAMES)
            if len(frames) > 1:
                rendered = [_render(d, avatar_bytes, frame).convert("RGB") for frame in frames]
                return _frames_to_gif(rendered, durs, focus=[(AV_X, AV_Y, AV_X + AV, AV_Y + AV)]), "gif"
        except Exception:
            log.exception("Animated profile card failed, falling back to a still image")
    out = io.BytesIO()
    _render(d, avatar_bytes, raw).save(out, format="WEBP", quality=92, method=2)
    return out.getvalue(), "webp"

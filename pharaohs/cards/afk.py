"""كارت الـ AFK — ليلة هادية: صورة العضو في برواز محراب ولون الكارت طالع من صورته."""
from __future__ import annotations

import colorsys
import io
import math
import re
import time
import urllib.request
from functools import lru_cache

from pharaohs.cards.base import (
    CARD_H,
    CARD_W,
    FONT_DIR,
    clean_name,
    get_font,
    get_logo,
    shape,
)
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter, ImageFont
from pharaohs.utils.helpers import format_duration

# ───── الألوان ─────
GOLD = (230, 207, 160)                  # شامبانيا
IVORY = (246, 241, 230)
MUTED = (163, 155, 188)
INK_TOP, INK_BOTTOM = (19, 15, 34), (9, 7, 18)
DEFAULT_TINT = (112, 86, 200)

SS = 3  # تنعيم الحواف: الأشكال بتترسم ×3 وتتصغّر

# ───── إيموجي السيرفر ─────
_EMOJI = re.compile(r"<a?:(\w{2,32}):(\d{15,22})>")
_SLOTS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"   # علامات مؤقتة محايدة الاتجاه مكان كل إيموجي
_SLOT_RE = re.compile(f"([{_SLOTS}])")


@lru_cache(maxsize=256)
def _download_emoji(emoji_id: str) -> bytes:
    # لو فشل التحميل بيرمي خطأ، فالفشل مبيتخزنش في الكاش
    req = urllib.request.Request(
        f"https://cdn.discordapp.com/emojis/{emoji_id}.png?size=96",
        headers={"User-Agent": "DiscordBot (pharaohs, 1.0)"},
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        return resp.read()


def _emoji_image(emoji_id: str, preloaded: dict) -> "Image.Image | None":
    try:
        data = preloaded.get(emoji_id) or _download_emoji(emoji_id)
        return Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:
        return None


_MENTION = re.compile(r"<(@[!&]?|#)(\d{15,22})>")
_TOKEN = re.compile(f"{_EMOJI.pattern}|{_MENTION.pattern}")


def mention_names(guild, *texts) -> dict:
    """بتتنادى من كود البوت: d["names"] = mention_names(guild, reason)"""
    names: dict = {}
    for text in texts:
        for mark, oid in _MENTION.findall(str(text or "")):
            if guild is None:
                continue
            if mark == "#":
                obj = guild.get_channel_or_thread(int(oid))
            elif mark == "@&":
                obj = guild.get_role(int(oid))
            else:
                obj = guild.get_member(int(oid))
            if obj is not None:
                names[oid] = getattr(obj, "display_name", None) or obj.name
    return names


def _mention_chip(mark: str, name) -> "Image.Image":
    """شارة منشن دهبية (بتترسم كبيرة وتتصغر مع السطر)."""
    fallback = {"#": "روم", "@&": "رتبة"}.get(mark, "عضو")
    name = clean_name(str(name or ""))[:24] or fallback
    label = shape(name)
    sign = "#" if mark == "#" else "@"
    font = get_font(40, "bold")
    nw, sw = math.ceil(font.getlength(label)), math.ceil(font.getlength(sign))
    w, h = nw + sw + 44, 60
    chip = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(chip)
    d.rounded_rectangle((1, 1, w - 2, h - 2), 18, fill=GOLD + (48,), outline=GOLD + (190,), width=2)
    arabic = any("\u0600" <= c <= "\u06ff" for c in name)
    first, second = (label, sign) if arabic else (sign, label)   # العربي: @ على اليمين
    d.text((20, h // 2), first, font=font, fill=GOLD_HI, anchor="lm")
    d.text((24 + font.getlength(first), h // 2), second, font=font, fill=GOLD_HI, anchor="lm")
    return chip


def _prepare(text, preloaded: dict, names: dict) -> tuple[str, dict]:
    """بيرجّع النص نضيف وفيه علامة مكان كل إيموجي/منشن + قاموس {العلامة: صورة}."""
    raw = " ".join(str(text or "").split())
    images: dict = {}

    def clean(s: str) -> str:
        c = clean_name(s)
        if not c:
            return " " if s else ""
        return (" " if s[:1] == " " else "") + c + (" " if s[-1:] == " " else "")

    out, pos = "", 0
    for m in _TOKEN.finditer(raw):
        out += clean(raw[pos:m.start()])
        pos = m.end()
        ename, eid, mark, oid = m.groups()
        if len(images) >= len(_SLOTS):
            continue
        pic = _emoji_image(eid, preloaded) if eid else _mention_chip(mark, names.get(oid))
        if pic is None:
            out += f":{ename}:"          # الإيموجي مش متاح: نكتب اسمه
        else:
            slot = _SLOTS[len(images)]
            images[slot] = pic
            out += slot
    out += clean(raw[pos:])
    return out.strip(), images


def _size(pic, esize: int) -> tuple[int, int]:
    """مقاس الإيموجي/الشارة على ارتفاع السطر."""
    k = esize / max(pic.height, 1)
    return max(int(pic.width * k), 1), esize


def _width(text: str, font, esize: int, images: dict) -> float:
    return sum(_size(images[p], esize)[0] + 6 if p in images else font.getlength(p)
               for p in _SLOT_RE.split(shape(text)) if p)


def _wrap(text: str, font, esize: int, max_w: int, lines: int, images: dict) -> list[str]:
    """تقسيم السطور بالبكسل (مش بعدد الحروف) والإيموجي محسوب."""
    out, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if _width(trial, font, esize, images) <= max_w:
            cur = trial
            continue
        if cur:
            out.append(cur)
        cur = word
        while _width(cur, font, esize, images) > max_w and len(cur) > 1:   # كلمة أطول من السطر
            cut = len(cur) - 1
            while cut > 1 and _width(cur[:cut], font, esize, images) > max_w:
                cut -= 1
            out.append(cur[:cut])
            cur = cur[cut:]
    if cur:
        out.append(cur)
    if len(out) > lines:
        out = out[:lines]
        last = out[-1]
        while last and _width(last + "…", font, esize, images) > max_w:
            last = last[:-1]
        out[-1] = last.rstrip() + "…"
    return out


@lru_cache(maxsize=32)
def _font(size: int, weight: str):
    """display = خط المسيري للعناوين، والباقي خطوط البوت العادية."""
    if weight == "display":
        try:
            font = ImageFont.truetype(str(FONT_DIR / "ElMessiri.ttf"), size, layout_engine=ImageFont.Layout.BASIC)
            font.set_variation_by_name("Bold")
            return font
        except (OSError, ValueError):
            weight = "bold"
    return get_font(size, weight)


def _rich(img, x, y, text: str, images: dict, size: int, max_w: int, *,
          weight: str = "regular", fill=IVORY, anchor: str = "r") -> None:
    """سطر واحد (عربي/إنجليزي + إيموجي). y = منتصف السطر، x = اليمين أو المنتصف حسب anchor."""
    while size > 14 and _width(text, _font(size, weight), int(size * 1.25), images) > max_w:
        size -= 2
    font, esize = _font(size, weight), int(size * 1.25)
    if _width(text, font, esize, images) > max_w:
        text = _wrap(text, font, esize, max_w, 1, images)[0]
    total = _width(text, font, esize, images)
    cx = x - total if anchor == "r" else x - total / 2
    for part in _SLOT_RE.split(shape(text)):       # النص مترتب بصريًا: نرسمه من الشمال لليمين
        if not part:
            continue
        if part in images:
            pw, ph = _size(images[part], esize)
            pic = images[part].resize((pw, ph), Image.Resampling.LANCZOS)
            img.alpha_composite(pic, (max(int(cx) + 3, 0), max(int(y - ph / 2), 0)))
            cx += pw + 6
        else:
            ImageDraw.Draw(img).text((cx, y), part, font=font, fill=fill, anchor="lm")
            cx += font.getlength(part)


def _open_avatar(data: bytes | None):
    if not data:
        return None
    try:
        return Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:
        return None


def _tint(avatar) -> tuple:
    """اللون الغالب (الملوّن) في الصورة بسطوع ثابت. الصور الرمادية بتاخد البنفسجي."""
    if avatar is None:
        return DEFAULT_TINT
    total, acc = 0.0, [0.0, 0.0, 0.0]
    for r, g, b, a in avatar.resize((24, 24)).getdata():
        _, sat, val = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        w = sat * sat * val * (a / 255)
        total += w
        acc = [acc[0] + r * w, acc[1] + g * w, acc[2] + b * w]
    if total < 4:
        return DEFAULT_TINT
    h, sat, _ = colorsys.rgb_to_hsv(*(c / total / 255 for c in acc))
    rgb = colorsys.hsv_to_rgb(h, min(max(sat, 0.45), 0.65), 0.8)
    return tuple(int(c * 255) for c in rgb)


def _layer(img, color: tuple, mask) -> None:
    layer = Image.new("RGBA", mask.size, color + (0,))
    layer.putalpha(mask)
    img.alpha_composite(layer)


def _glow(img, box, color: tuple, alpha: int, blur: int) -> None:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse(box, fill=alpha)
    _layer(img, color, mask.filter(ImageFilter.GaussianBlur(blur)))


def _round_mask(size: tuple, radius: int, alpha: int = 255, outline: int = 0):
    big = Image.new("L", (size[0] * SS, size[1] * SS), 0)
    d = ImageDraw.Draw(big)
    box = (0, 0, big.width - 1, big.height - 1)
    if outline:
        d.rounded_rectangle(box, radius * SS, outline=alpha, width=outline * SS)
    else:
        d.rounded_rectangle(box, radius * SS, fill=alpha)
    return big.resize(size, Image.Resampling.LANCZOS)


def _arch_mask(w: int, h: int):
    """شكل المحراب: نص دايرة من فوق وأركان ناعمة من تحت."""
    W, H, r = w * SS, h * SS, 14 * SS
    mask = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse((0, 0, W - 1, W - 1), fill=255)
    d.rounded_rectangle((0, W // 2, W - 1, H - 1), r, fill=255)
    d.rectangle((0, W // 2, W - 1, H - r - 1), fill=255)
    return mask.resize((w, h), Image.Resampling.LANCZOS)


def _crescent(img, cx: int, cy: int, r: int, color: tuple = GOLD) -> None:
    S = r * 2 * SS
    mask = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse((0, 0, S - 1, S - 1), fill=255)
    d.ellipse((-S * 0.22, -S * 0.2, S * 0.7, S * 0.72), fill=0)
    layer = Image.new("RGBA", (r * 2, r * 2), color + (0,))
    layer.putalpha(mask.resize((r * 2, r * 2), Image.Resampling.LANCZOS))
    img.alpha_composite(layer, (cx - r, cy - r))


def _arch(img, box, avatar, tint: tuple, frame: int = 9) -> None:
    """الصورة جوه المحراب (قص من غير مط) + إطار رفيع حواليه."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if avatar is None:
        pic = Image.new("RGBA", (w, h), (31, 25, 54, 255))
        _crescent(pic, w // 2, h // 2, w // 5)
    else:
        k = max(w / avatar.width, h / avatar.height)
        big = avatar.resize((math.ceil(avatar.width * k), math.ceil(avatar.height * k)), Image.Resampling.LANCZOS)
        left, top = (big.width - w) // 2, (big.height - h) // 2
        pic = Image.new("RGBA", (w, h), (31, 25, 54, 255))
        pic.alpha_composite(big.crop((left, top, left + w, top + h)))
        fade = Image.linear_gradient("L").resize((w, h)).point(lambda v: max(v - 150, 0) * 190 // 105)
        _layer(pic, INK_BOTTOM, fade)                      # تعتيم ناعم من تحت
    mask = _arch_mask(w, h)
    img.paste(pic, (x0, y0), mask)
    if frame:
        ow, oh = w + frame * 2, h + frame * 2
        outer = _arch_mask(ow, oh)
        inner = Image.new("L", (ow, oh), 0)
        inner.paste(_arch_mask(ow - 4, oh - 4), (2, 2))
        ring = Image.composite(Image.new("L", (ow, oh), 0), outer, inner).point(lambda v: v * 165 // 255)
        layer = Image.new("RGBA", (ow, oh), GOLD + (0,))
        layer.putalpha(ring)
        img.alpha_composite(layer, (x0 - frame, y0 - frame))


def _pill(img, cx: int, cy: int, label: str) -> None:
    w, h = 84, 32
    layer = Image.new("RGBA", (w, h), INK_BOTTOM + (0,))
    layer.putalpha(_round_mask((w, h), h // 2))
    img.alpha_composite(layer, (cx - w // 2, cy - h // 2))
    edge = Image.new("RGBA", (w, h), GOLD + (0,))
    edge.putalpha(_round_mask((w, h), h // 2, 200, outline=1))
    img.alpha_composite(edge, (cx - w // 2, cy - h // 2))
    ImageDraw.Draw(img).text((cx, cy), label, font=get_font(16, "bold"), fill=GOLD, anchor="mm")


def _hairline(img, x0: int, x1: int, y: int) -> None:
    """خط رفيع بيبدأ من اليمين ويتلاشى ناحية الشمال."""
    ramp = Image.linear_gradient("L").rotate(90, expand=True).resize((x1 - x0, 1)).point(lambda v: v * 120 // 255)
    layer = Image.new("RGBA", ramp.size, GOLD + (0,))
    layer.putalpha(ramp)
    img.alpha_composite(layer, (x0, y))


def _background(W: int, H: int, tint: tuple, glow_x: int) -> "Image.Image":
    ramp = Image.linear_gradient("L").resize((W, H))
    img = Image.composite(Image.new("RGBA", (W, H), INK_BOTTOM + (255,)),
                          Image.new("RGBA", (W, H), INK_TOP + (255,)), ramp)
    _glow(img, (glow_x - 250, -90, glow_x + 250, H + 40), tint, 105, 85)
    _glow(img, (-200, H - 120, 340, H + 220), tint, 55, 80)
    mark = get_logo(min(300, H - 40), 0.045, GOLD, IVORY)      # لوجو السيرفر كعلامة مائية
    img.alpha_composite(mark, (24, H - mark.height - 16))
    d = ImageDraw.Draw(img)
    for i in range(34):                                        # نجوم خافتة (أماكنها ثابتة)
        x, y = (i * 397 + 61) % (W - 60) + 30, (i * 211 + 37) % (H - 60) + 30
        d.point((x, y), fill=(205, 198, 226))
        if i % 9 == 0:
            d.ellipse((x - 1, y - 1, x + 1, y + 1), fill=(222, 214, 236))
    edge = Image.new("RGBA", (W - 24, H - 24), GOLD + (0,))
    edge.putalpha(_round_mask(edge.size, 22, 60, outline=1))
    img.alpha_composite(edge, (12, 12))
    return img


# ═════════════════════════════ 💤 كروت الغياب (AFK) ═════════════════════════════
def render_afk_card(d: dict) -> bytes:
    """كروت الغياب (PNG): kind = start (تفعيل) | back (رجوع) | notice (حد منشن غايب).
    start: name, update, reason, duration, block, tag, avatar • back: name, title, note, away, mentions, avatar
    notice: rows=[{name, reason, since, until, avatar}], more
    names={"id": "اسم"} لأسماء المنشن (من mention_names) • اختياري: emojis={"id": bytes} لو حبيت تحمّل صور الإيموجي بنفسك."""
    emojis = {str(k): v for k, v in (d.get("emojis") or {}).items()}
    names = {str(k): v for k, v in (d.get("names") or {}).items()}
    kind = d["kind"]
    rows = list(d.get("rows", []))[:3]
    W = CARD_W
    H = {"start": 470, "back": 340}.get(kind) or (126 + 106 * len(rows) + (32 if d.get("more") else 0) + 14)
    H = min(H, CARD_H)
    avatar = _open_avatar(d.get("avatar") if kind != "notice" else (rows[0].get("avatar") if rows else None))
    tint = _tint(avatar)
    img = _background(W, H, tint, {"start": 826, "back": 854}.get(kind, 890))
    now_ts = int(time.time())

    def text(x, y, raw, size, max_w, **kw):
        value, images = _prepare(raw, emojis, names)
        _rich(img, x, y, value, images, size, max_w, **kw)

    if kind == "start":
        _arch(img, (704, 42, 948, 420), avatar, tint)
        _pill(img, 826, 429, "AFK")
        _crescent(img, 640, 56, 11)
        text(620, 57, "تحديث بيانات الغياب" if d.get("update") else "وضع الغياب", 20, 500, fill=GOLD)
        text(652, 110, clean_name(d["name"]) or "عضو", 60, 600, weight="display")
        text(652, 164, "غير متاح حاليًا في جميع السيرفرات", 20, 600, fill=MUTED)

        reason, images = _prepare(d.get("reason"), emojis, names)
        lines = _wrap(reason, _font(32, "bold"), 40, 570, 2, images) if reason else []
        ys = [230, 278] if len(lines) == 2 else [254]
        ImageDraw.Draw(img).rounded_rectangle((649, ys[0] - 22, 652, ys[-1] + 22), 2, fill=GOLD)
        if lines:
            for y, line in zip(ys, lines):
                _rich(img, 630, y, line, images, 32, 570, weight="bold")
        else:
            text(630, 254, "من غير سبب محدد", 28, 570, fill=MUTED)

        _hairline(img, 52, 652, 320)
        dur = d.get("duration")
        values = [("المدة", format_duration(dur) if dur else "مفتوحة حتى تعود"),
                  ("حجب المنشن", "مفعّل" if d.get("block") else "معطّل"),
                  ("وسم الاسم", "مفعّل" if d.get("tag") else "معطّل")]
        for x, (label, value) in zip((652, 396, 212), values):
            max_w = 236 if x == 652 else 160
            text(x, 346, label, 16, max_w, fill=MUTED)
            text(x, 377, value, 23, max_w, weight="bold")
        # "back/" مقصودة: ترتيب العربي (RTL) بيعرضها على الكارت /back
        text(652, 430, "للعودة: اكتب أي رسالة أو استخدم back/", 16, 560, fill=MUTED)

    elif kind == "back":
        _arch(img, (762, 38, 946, 296), avatar, tint)
        text(714, 74, d.get("title") or "أهلًا بعودتك", 52, 650, weight="display")
        text(714, 130, clean_name(d["name"]) or "عضو", 28, 640, fill=GOLD, weight="bold")
        if d.get("note"):
            text(714, 172, d["note"], 19, 660, fill=MUTED)
        _hairline(img, 52, 714, 206)
        mentions = d.get("mentions", 0)
        for x, label, value in ((714, "مدة غيابك", format_duration(d["away"])),
                                (340, "المنشن اللي فاتك", str(mentions) if mentions else "لا يوجد")):
            text(x, 238, label, 17, 288, fill=MUTED)
            text(x, 282, value, 36, 288 if x == 340 else 350, weight="display")

    else:   # notice
        _crescent(img, 934, 54, 16)
        text(904, 56, "العضو غائب حاليًا" if len(rows) == 1 else "أعضاء غائبون حاليًا", 38, 700, weight="display")
        text(952, 98, "تم تسجيل رسالتك، وسيطّلع عليها عند عودته", 18, 700, fill=MUTED)
        y = 126
        for r in rows:
            panel = Image.new("RGBA", (904, 94), (255, 255, 255, 0))
            panel.putalpha(_round_mask(panel.size, 18, 14))
            img.alpha_composite(panel, (48, y))
            pic = _open_avatar(r.get("avatar"))
            _arch(img, (872, y + 9, 934, y + 85), pic, _tint(pic), frame=0)
            text(850, y + 31, clean_name(r["name"]) or "عضو", 27, 450, weight="bold")
            text(850, y + 66, r.get("reason") or "بدون سبب", 20, 450, fill=MUTED)
            left = [(y + 47, f"غائب منذ {format_duration(now_ts - r['since'])}", GOLD)]
            if r.get("until"):
                left = [(y + 32, left[0][1], GOLD),
                        (y + 64, f"يعود بعد {format_duration(max(r['until'] - now_ts, 0))}", MUTED)]
            for ly, value, color in left:
                ImageDraw.Draw(img).text((74, ly), shape(value), font=get_font(19, "regular"), fill=color, anchor="lm")
            y += 106
        if d.get("more"):
            text(W // 2, y + 10, f"…و {d['more']} آخرين", 18, 400, fill=MUTED, anchor="m")

    img.putalpha(_round_mask((W, H), 28))                      # أركان الكارت دايرية وشفافة
    out = io.BytesIO()
    img.save(out, format="PNG", compress_level=4)
    return out.getvalue()

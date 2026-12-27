"""كارت الـ AFK — تصميم ملكي (دهبي على ثيم السيرفر) مع رسم إيموجي السيرفر."""
from __future__ import annotations

import io
import math
import re
import time
import urllib.request
from functools import lru_cache

from pharaohs.cards.base import (
    CARD_H,
    CARD_W,
    DEFAULT_THEME,
    _circle_avatar,
    _lerp_color,
    clean_name,
    get_font,
    get_logo,
    shape,
)
from pharaohs.cards.levelup import _soft_glow
from pharaohs.cards.profile import _lux_under
from pharaohs.cards.server import _srv_icon
from pharaohs.pil_compat import Image, ImageDraw
from pharaohs.utils.helpers import format_duration

# ───── الألوان ─────
GOLD_HI = (255, 238, 190)
GOLD = (222, 184, 108)
GOLD_LO = (158, 117, 58)
IVORY = (252, 247, 236)
MUTED = (188, 176, 208)
PANEL = (10, 5, 24)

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


def _gradient(size: tuple, top: tuple, bottom: tuple) -> "Image.Image":
    w, h = size
    col = Image.new("RGBA", (1, h))
    for y in range(h):
        col.putpixel((0, y), _lerp_color(top, bottom, y / max(h - 1, 1)) + (255,))
    return col.resize((w, h))


def _metal_text(img, xy, text, font, anchor, top, bottom) -> None:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).text(xy, text, font=font, fill=255, anchor=anchor)
    bb = mask.getbbox()
    if not bb:
        return
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).text((xy[0], xy[1] + 2), text, font=font, fill=(0, 0, 0, 150), anchor=anchor)
    img.alpha_composite(shadow)
    grad = _gradient((bb[2] - bb[0], bb[3] - bb[1]), top, bottom)
    img.paste(grad, bb[:2], mask.crop(bb))


def _rich(img, x, y, text: str, images: dict, size: int, max_w: int, *,
          weight: str = "regular", fill=IVORY, anchor: str = "r", metal: bool = False) -> None:
    """سطر واحد (عربي/إنجليزي + إيموجي). y = منتصف السطر، x = اليمين أو المنتصف حسب anchor."""
    while size > 14 and _width(text, get_font(size, weight), int(size * 1.25), images) > max_w:
        size -= 2
    font, esize = get_font(size, weight), int(size * 1.25)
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
            if metal:
                _metal_text(img, (cx, y), part, font, "lm", GOLD_HI, GOLD)
            else:
                ImageDraw.Draw(img).text((cx, y), part, font=font, fill=fill, anchor="lm")
            cx += font.getlength(part)


def _panel(img, box, radius: int = 22) -> None:
    """لوح زجاجي غامق بإطار دهبي متدرّج (أفتح من فوق)."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    big = (w * SS, h * SS)
    fill = Image.new("L", big, 0)
    ImageDraw.Draw(fill).rounded_rectangle((0, 0, big[0] - 1, big[1] - 1), radius * SS, fill=255)
    edge = Image.new("L", big, 0)
    ImageDraw.Draw(edge).rounded_rectangle((0, 0, big[0] - 1, big[1] - 1), radius * SS, outline=255, width=SS + 1)
    fill = fill.resize((w, h), Image.Resampling.LANCZOS)
    edge = edge.resize((w, h), Image.Resampling.LANCZOS)
    glass = Image.new("RGBA", (w, h), PANEL + (0,))
    glass.putalpha(fill.point(lambda v: v * 150 // 255))
    img.alpha_composite(glass, (x0, y0))
    line = _gradient((w, h), GOLD, GOLD_LO)
    line.putalpha(edge.point(lambda v: v * 175 // 255))
    img.alpha_composite(line, (x0, y0))


def _diamond(d, x, y, r, fill) -> None:
    d.polygon([(x, y - r), (x + r, y), (x, y + r), (x - r, y)], fill=fill)


def _divider(img, cx: int, y: int, half: int, gap: int = 18) -> None:
    """خط دهبي بيتلاشى للأطراف ومعين في النص (أو فراغ للكلام)."""
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i in range(half - gap):
        a = int(230 * (1 - i / (half - gap)))
        d.point((cx - gap - i, y), fill=GOLD + (a,))
        d.point((cx + gap + i, y), fill=GOLD + (a,))
    if gap <= 20:
        _diamond(d, cx, y, 6, GOLD_HI + (255,))
        for s in (-1, 1):
            _diamond(d, cx + s * 13, y, 3, GOLD + (220,))
    img.alpha_composite(layer)


def _background(W: int, H: int, theme) -> "Image.Image":
    img = _lux_under(theme.key).crop((0, 0, W, H)).copy()
    shade = Image.new("RGBA", (W, H), (4, 1, 12, 95))
    img.alpha_composite(shade)
    mark = get_logo(min(360, H - 50), 0.06, GOLD_LO, GOLD_HI)
    img.alpha_composite(mark, (70, (H - mark.height) // 2))

    big = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle((24, 24, W * 2 - 25, H * 2 - 25), radius=60, outline=GOLD + (210,), width=3)
    d.rounded_rectangle((38, 38, W * 2 - 39, H * 2 - 39), radius=48, outline=GOLD + (65,), width=2)
    for x, sx in ((52, 1), (W * 2 - 52, -1)):            # زخرفة الأركان
        for y, sy in ((52, 1), (H * 2 - 52, -1)):
            d.line((x, y + 58 * sy, x, y, x + 58 * sx, y), fill=GOLD_HI + (235,), width=4)
            _diamond(d, x + 15 * sx, y + 15 * sy, 8, GOLD + (255,))
    for y in (24, H * 2 - 25):
        _diamond(d, W, y, 13, GOLD_HI + (255,))
    img.alpha_composite(big.resize((W, H), Image.Resampling.LANCZOS))
    return img


def _avatar(img, cx: int, cy: int, R: int, data: bytes | None) -> None:
    """صورة بحلقة دهبية معدنية + خط رفيع خارجي + هالة."""
    img.alpha_composite(_soft_glow(img.size, (cx, cy), R + 16, GOLD, 80, 18))
    pad = R + 18
    S = pad * 2 * SS
    c = pad * SS

    def box(r):
        return (c - r * SS, c - r * SS, c + r * SS, c + r * SS)

    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse(box(R + 11), fill=(10, 5, 22, 255))
    for a in range(0, 360, 3):                             # لمعة معدنية بتلف
        t = (math.cos(math.radians(a - 235)) + 1) / 2
        col = _lerp_color(GOLD_LO, GOLD_HI, t)
        d.arc(box(R + 8), a, a + 4, fill=col + (255,), width=5 * SS)
    d.ellipse(box(R + 16), outline=GOLD + (110,), width=SS)
    for a in (0, 90, 180, 270):
        x = c + (R + 16) * SS * math.cos(math.radians(a))
        y = c + (R + 16) * SS * math.sin(math.radians(a))
        _diamond(d, x, y, 5 * SS, GOLD_HI + (255,))
    img.alpha_composite(layer.resize((pad * 2, pad * 2), Image.Resampling.LANCZOS), (cx - pad, cy - pad))
    img.alpha_composite(_circle_avatar(data, R * 2), (cx - R, cy - R))


def _badge(img, cx: int, cy: int, text: str) -> None:
    """شارة دهبية صغيرة."""
    w, h = 76, 28
    mask = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * SS - 1, h * SS - 1), h * SS // 2, fill=255)
    pill = _gradient((w, h), GOLD_HI, GOLD_LO)
    pill.putalpha(mask.resize((w, h), Image.Resampling.LANCZOS))
    img.alpha_composite(pill, (cx - w // 2, cy - h // 2))
    ImageDraw.Draw(img).text((cx, cy), text, font=get_font(17, "bold"), fill=(34, 18, 6), anchor="mm")


def _icon(img, kind: str, cx: int, cy: int, size: int) -> None:
    img.alpha_composite(_srv_icon(kind, size, GOLD_HI), (cx - size // 2, cy - size // 2))


def _tile(img, box, icon: str, label: str, value: str) -> None:
    x0, y0, x1, y1 = box
    _panel(img, box)
    cy = (y0 + y1) // 2
    ix = x1 - 40
    ring = Image.new("RGBA", (48 * SS, 48 * SS), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((2, 2, 48 * SS - 3, 48 * SS - 3), fill=GOLD + (28,), outline=GOLD + (200,), width=SS)
    img.alpha_composite(ring.resize((48, 48), Image.Resampling.LANCZOS), (ix - 24, cy - 24))
    _icon(img, icon, ix, cy, 26)
    tx, mw = x1 - 76, (x1 - x0) - 92
    _rich(img, tx, cy - 17, label, {}, 17, mw, fill=MUTED)
    _rich(img, tx, cy + 13, value, {}, 27, mw, weight="bold")


# ═════════════════════════════ 💤 كروت الغياب (AFK) ═════════════════════════════
def render_afk_card(d: dict) -> bytes:
    """كروت الغياب (PNG): kind = start (تفعيل) | back (رجوع) | notice (حد منشن غايب).
    start: name, update, reason, duration, block, tag, avatar • back: name, title, note, away, mentions, avatar
    notice: rows=[{name, reason, since, until, avatar}], more
    names={"id": "اسم"} لأسماء المنشن (من mention_names) • اختياري: emojis={"id": bytes} لو حبيت تحمّل صور الإيموجي بنفسك."""
    theme = DEFAULT_THEME
    emojis = {str(k): v for k, v in (d.get("emojis") or {}).items()}
    names = {str(k): v for k, v in (d.get("names") or {}).items()}
    kind = d["kind"]
    rows = list(d.get("rows", []))[:3]
    W = CARD_W
    H = {"start": 500, "back": 344}.get(kind) or (134 + 102 * len(rows) + (30 if d.get("more") else 0) + 24)
    H = min(H, CARD_H)
    img = _background(W, H, theme)
    now_ts = int(time.time())

    def text(x, y, raw, size, max_w, **kw):
        value, images = _prepare(raw, emojis, names)
        _rich(img, x, y, value, images, size, max_w, **kw)

    if kind == "start":
        _avatar(img, 856, 112, 60, d.get("avatar"))
        _badge(img, 856, 188, "AFK")
        _icon(img, "moon", 742, 62, 24)
        text(722, 63, "تحديث بيانات الغياب" if d.get("update") else "وضع الغياب", 20, 500, fill=GOLD)
        text(754, 116, clean_name(d["name"]) or "عضو", 50, 620, weight="bold", metal=True)
        text(754, 169, "غير متاح حاليًا في جميع السيرفرات", 21, 620, fill=MUTED)
        _divider(img, W // 2, 214, 440)

        _panel(img, (50, 232, 950, 336), 24)
        _diamond(ImageDraw.Draw(img), 920, 253, 5, GOLD_HI)
        text(906, 253, "السبب", 17, 300, fill=GOLD)
        reason, images = _prepare(d.get("reason"), emojis, names)
        if reason:
            # سطر واحد بخط كبير، ولو الكلام طويل يتقسم سطرين بخط أصغر
            size = 30 if _width(reason, get_font(30, "regular"), 37, images) <= 850 else 24
            lines = _wrap(reason, get_font(size, "regular"), int(size * 1.25), 850, 2, images)
            for y, line in zip([298] if len(lines) == 1 else [284, 315], lines):
                _rich(img, 926, y, line, images, size, 860, anchor="r")
        else:
            text(926, 298, "غير محدد", 26, 600, fill=MUTED, anchor="r")

        dur = d.get("duration")
        values = [("clock", "المدة", format_duration(dur) if dur else "مفتوحة حتى تعود"),
                  ("block", "حجب المنشن", "مفعّل" if d.get("block") else "معطّل"),
                  ("tag", "وسم الاسم", "مفعّل" if d.get("tag") else "معطّل")]
        for i, (icon, label, value) in enumerate(values):
            x1 = 950 - i * 307
            _tile(img, (x1 - 286, 352, x1, 434), icon, label, value)
        _divider(img, W // 2, 462, 440, gap=195)
        # "back/" مقصودة: ترتيب العربي (RTL) بيعرضها على الكارت /back
        text(W // 2, 462, "للعودة: اكتب أي رسالة أو استخدم back/", 16, 370, fill=MUTED, anchor="m")

    elif kind == "back":
        _avatar(img, 856, 112, 60, d.get("avatar"))
        text(754, 76, d.get("title") or "أهلًا بعودتك", 46, 640, weight="bold", metal=True)
        text(754, 128, clean_name(d["name"]) or "عضو", 27, 620, fill=GOLD_HI)
        if d.get("note"):
            text(754, 168, d["note"], 19, 690, fill=MUTED)
        _divider(img, W // 2, 204, 440)
        _tile(img, (510, 224, 950, 310), "clock", "مدة غيابك", format_duration(d["away"]))
        mentions = d.get("mentions", 0)
        _tile(img, (50, 224, 490, 310), "mail", "الإشارات أثناء الغياب", str(mentions) if mentions else "لا يوجد")

    else:   # notice
        _icon(img, "moon", 920, 62, 36)
        text(884, 61, "العضو غائب حاليًا" if len(rows) == 1 else "أعضاء غائبون حاليًا", 36, 700, weight="bold", metal=True)
        text(940, 103, "تم تسجيل رسالتك، وسيطّلع عليها عند عودته", 18, 700, fill=MUTED)
        y = 134
        for r in rows:
            _panel(img, (50, y, 950, y + 92), 24)
            _avatar(img, 898, y + 46, 27, r.get("avatar"))
            text(842, y + 30, clean_name(r["name"]) or "عضو", 26, 440, weight="bold")
            text(842, y + 64, r.get("reason") or "بدون سبب", 20, 440, fill=MUTED)
            left = [(y + 46, f"غائب منذ {format_duration(now_ts - r['since'])}", GOLD_HI)]
            if r.get("until"):
                left = [(y + 31, left[0][1], GOLD_HI),
                        (y + 63, f"يعود بعد {format_duration(max(r['until'] - now_ts, 0))}", MUTED)]
            for ly, value, color in left:
                value = shape(value)
                ImageDraw.Draw(img).text((78, ly), value, font=get_font(19, "regular"), fill=color, anchor="lm")
            y += 102
        if d.get("more"):
            text(W // 2, y + 8, f"…و {d['more']} آخرين", 18, 400, fill=MUTED, anchor="m")

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()

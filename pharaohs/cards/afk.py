"""كارت الـ AFK."""
from __future__ import annotations

import io
import time

from pharaohs.cards.base import (
    CARD_H,
    CARD_W,
    DEFAULT_THEME,
    _circle_avatar,
    _fit_font,
    _grad_text,
    _lerp_color,
    _pct_pill,
    get_font,
    shape,
)
from pharaohs.cards.levelup import _soft_glow
from pharaohs.cards.profile import _lux_over, _lux_under
from pharaohs.cards.server import _srv_icon
from pharaohs.pil_compat import Image, ImageDraw
from pharaohs.utils.helpers import format_duration


# ═════════════════════════════ 💤 كروت الغياب (AFK) ═════════════════════════════
def render_afk_card(d: dict) -> bytes:
    """كروت الغياب بثيم السيرفر (PNG بتتبعت جوه إيمبد): kind = start (تفعيل) | back (رجوع) | notice (حد منشن غايب).
    start: name, update, reason, duration, block, tag, avatar • back: name, title, note, away, mentions, avatar
    notice: rows=[{name, reason, since, until, avatar}], more"""
    theme = DEFAULT_THEME
    LIGHT, ACCENT, DARK = theme.light, theme.accent, theme.dark
    LABEL = _lerp_color(theme.label, theme.bg_left, 0.22)
    white = (255, 255, 255)
    kind = d["kind"]
    rows = list(d.get("rows", []))[:3]
    W = CARD_W
    H = {"start": 450, "back": 330}.get(kind) or (130 + 102 * len(rows) + (28 if d.get("more") else 0) + 22)
    H = min(H, CARD_H)
    img = _lux_under(theme.key).crop((0, 0, W, H))
    img = Image.alpha_composite(img, _lux_over(theme.key, W, H))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    tmp = ImageDraw.Draw(img)
    post: list[tuple] = []
    now_ts = int(time.time())

    def avatar(cx: int, cy: int, R: int, data: bytes | None, gap: int = 8) -> int:
        """صورة بحلقة نضيفة: فاصل غامق بين الصورة والحلقة (من غير تلاصق). بيرجّع نصف قطر الحلقة."""
        Rr = R + gap
        img.alpha_composite(_soft_glow((W, H), (cx, cy), Rr + 10, ACCENT, 90, 14))
        ImageDraw.Draw(img).ellipse((cx - Rr, cy - Rr, cx + Rr, cy + Rr), fill=(8, 3, 18, 255))
        img.alpha_composite(_circle_avatar(data, R * 2), (cx - R, cy - R))
        od.ellipse((cx - Rr, cy - Rr, cx + Rr, cy + Rr), outline=LIGHT + (255,), width=3)
        return Rr

    def tile(x0: int, y0: int, x1: int, y1: int, icon: str, label: str, value: str) -> None:
        cy = (y0 + y1) // 2
        od.rounded_rectangle((x0, y0, x1, y1), radius=22, fill=(4, 8, 28, 96), outline=LIGHT + (70,), width=2)
        od.line((x1 - 7, y0 + 18, x1 - 7, y1 - 18), fill=ACCENT + (255,), width=3)
        bx1 = x1 - 24
        od.rounded_rectangle((bx1 - 52, cy - 26, bx1, cy + 26), radius=15, fill=(0, 4, 18, 150), outline=LIGHT + (50,), width=1)
        post.append(("icon", icon, bx1 - 52 + 10, cy - 16, 32))
        tx = bx1 - 52 - 14
        post.append(("text", (tx, cy - 15), shape(label), get_font(17, "regular"), LABEL, "rm"))
        v = shape(value)
        post.append(("text", (tx, cy + 15), v, _fit_font(tmp, v, (x1 - x0) - 24 - 52 - 14 - 18, 30), white, "rm"))

    def wrap(text: str, width: int, lines: int) -> list[str]:
        import textwrap
        out = textwrap.wrap(text, width=width) or [text]
        if len(out) > lines:
            out = out[:lines]
            out[-1] = out[-1][: max(width - 1, 1)].rstrip() + "…"
        return out

    if kind == "start":
        CX, CY, R, RX = 860, 90, 54, 760
        Rr = avatar(CX, CY, R, d.get("avatar"), 9)
        pill = _pct_pill("AFK", LIGHT)
        px, py = CX - pill.width // 2, CY + Rr + 8   # الكبسولة تحت الحلقة خالص ومتلمسش الصورة
        img.alpha_composite(pill, (px, py))
        title = "تحديث بيانات الغياب" if d.get("update") else "وضع الغياب"
        post.append(("icon", "moon", RX - 26, 54, 26))
        post.append(("text", (RX - 36, 68), shape(title), get_font(20, "regular"), LABEL, "rs"))
        name = shape(d["name"])
        post.append(("name", (RX, 120), name, _fit_font(tmp, name, 560, 48), "rs"))
        post.append(("text", (RX, 160), shape("غير متاح حاليًا في جميع السيرفرات"), get_font(22, "regular"), LIGHT, "rs"))
        od.rounded_rectangle((50, 208, 950, 296), radius=24, fill=(4, 8, 28, 96), outline=LIGHT + (70,), width=2)
        post.append(("text", (926, 226), shape("السبب"), get_font(17, "regular"), LABEL, "rm"))
        reason = d.get("reason")
        if reason:
            ls = wrap(reason, 56, 2)
            ys = [262] if len(ls) == 1 else [254, 280]
            for y, ln in zip(ys, ls):
                t = shape(ln)
                post.append(("text", (926, y), t, _fit_font(tmp, t, 860, 24 if len(ls) == 1 else 22), white, "rm"))
        else:
            post.append(("text", (926, 262), shape("غير محدد"), get_font(23, "regular"), LABEL, "rm"))
        dur = d.get("duration")
        vals = [("clock", "المدة", format_duration(dur) if dur else "مفتوحة حتى تعود"),
                ("block", "حجب المنشن", "مفعّل" if d.get("block") else "معطّل"),
                ("tag", "وسم الاسم", "مفعّل" if d.get("tag") else "معطّل")]
        for i, (ic, lb, vl) in enumerate(vals):
            x1 = 950 - i * 307
            tile(x1 - 285, 312, x1, 392, ic, lb, vl)
        post.append(("text", (W // 2, 420), shape("للعودة: اكتب أي رسالة أو استخدم /back"), get_font(17, "regular"), LABEL, "mm"))
    elif kind == "back":
        CX, CY, R, RX = 860, 104, 56, 770
        avatar(CX, CY, R, d.get("avatar"))
        title = shape(d.get("title") or "أهلًا بعودتك")
        post.append(("name", (RX, 92), title, _fit_font(tmp, title, 600, 46), "rs"))
        post.append(("text", (RX, 138), shape(d["name"]), _fit_font(tmp, shape(d["name"]), 560, 26, "regular"), LIGHT, "rs"))
        if d.get("note"):
            nt = shape(d["note"])
            post.append(("text", (RX, 174), nt, _fit_font(tmp, nt, 700, 19, "regular"), LABEL, "rs"))
        tile(510, 212, 950, 292, "clock", "مدة غيابك", format_duration(d["away"]))
        m = d.get("mentions", 0)
        tile(50, 212, 490, 292, "mail", "الإشارات أثناء الغياب", str(m) if m else "لا يوجد")
    else:   # notice
        post.append(("icon", "moon", 896, 40, 34))
        title = shape("العضو غائب حاليًا" if len(rows) == 1 else "أعضاء غائبون حاليًا")
        post.append(("name", (886, 70), title, _fit_font(tmp, title, 600, 38), "rs"))
        post.append(("text", (930, 104), shape("تم تسجيل رسالتك، وسيطّلع عليها عند عودته"), get_font(19, "regular"), LABEL, "rs"))
        y = 130
        for r in rows:
            od.rounded_rectangle((50, y, 950, y + 92), radius=24, fill=(4, 8, 28, 96), outline=LIGHT + (70,), width=2)
            avatar(896, y + 46, 30, r.get("avatar"), 6)
            post.append(("text", (846, y + 30), shape(r["name"]), _fit_font(tmp, shape(r["name"]), 420, 26), white, "rs"))
            if r.get("reason"):
                rt = shape(r["reason"])
                post.append(("text", (846, y + 64), rt, _fit_font(tmp, rt, 420, 20, "regular"), LABEL, "rs"))
            else:
                post.append(("text", (846, y + 64), shape("بدون سبب"), get_font(20, "regular"), LABEL, "rs"))
            post.append(("text", (76, y + 32), shape(f"غائب منذ {format_duration(now_ts - r['since'])}"), get_font(19, "regular"), LIGHT, "lm"))
            if r.get("until"):
                post.append(("text", (76, y + 62), shape(f"يعود بعد {format_duration(max(r['until'] - now_ts, 0))}"), get_font(19, "regular"), LABEL, "lm"))
            y += 102
        if d.get("more"):
            post.append(("text", (W // 2, y + 6), shape(f"…و {d['more']} آخرين"), get_font(19, "regular"), LABEL, "mm"))

    img.alpha_composite(ov)
    for item in post:
        k = item[0]
        if k == "text":
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
        elif k == "name":
            _, xy, text, font, anchor = item
            _grad_text(img, xy, text, font, anchor, white, _lerp_color(white, LIGHT, 0.5))
        elif k == "icon":
            _, ic, x, y, sz = item
            img.alpha_composite(_srv_icon(ic, sz, LIGHT), (int(x), int(y)))
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()

"""كروت سجل المعاملات: كارت للمحفظة (جلد دافي وذهب) وكارت للبنك (كحلي ملكي وبلاتين) — بسيطين وفخمين.

كل كارت له هويته: المحفظة بشكل محفظة جلد وعملة ذهب، والبنك بمبنى كلاسيكي بأعمدة. مفيش أي صورة خارجية، كله مرسوم بالكود.
"""
from __future__ import annotations

import io
from datetime import datetime

from pharaohs.cards.bank import _fit_cairo, get_cairo
from pharaohs.cards.base import (
    _circle_avatar,
    _diamond,
    _fade_hline,
    _grad_text,
    _lerp_color,
    clean_name,
    get_logo,
    shape,
)
from pharaohs.config.core import TZ
from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter

W = 1000
K = 2                      # دقة الرسم الداخلية للأشكال (2x وبعدين بتصغّر عشان الحواف تطلع ناعمة)
ROW_H = 58
ROW_PANEL_H = 50
ROWS_Y0 = 322
MIN_ROWS = 3

INCOME = (112, 232, 160)
EXPENSE = (255, 128, 128)
WHITE = (255, 255, 255)

# هوية كل حساب: ألوان + عناوين
PALETTES: dict[str, dict] = {
    "wallet": dict(   # جلد بني غامق وذهب
        top=(34, 21, 11), bottom=(8, 5, 3), glow=(220, 150, 58),
        accent=(224, 174, 86), light=(255, 228, 164), dark=(120, 80, 28), label=(218, 194, 156), panel=(255, 232, 190),
        num_top=(255, 244, 214), num_bot=(236, 178, 84),
        title="سجل المحفظة", bal_label="رصيد المحفظة",
    ),
    "bank": dict(     # كحلي ملكي وبلاتين
        top=(12, 26, 56), bottom=(3, 8, 20), glow=(74, 122, 226),
        accent=(200, 212, 236), light=(244, 248, 255), dark=(84, 104, 150), label=(164, 184, 218), panel=(206, 222, 255),
        num_top=(255, 255, 255), num_bot=(186, 204, 240),
        title="سجل البنك", bal_label="رصيد البنك",
    ),
}


# ═════════════════════════════ رسم أشكال بدقة عالية ═════════════════════════════
class _Layer:
    """طبقة شفافة بدقة K× بنرسم عليها بإحداثيات الكارت العادية، وبعدها بتتصغّر وتتحط فوق الكارت."""

    def __init__(self, w: int, h: int) -> None:
        self.size = (w, h)
        self.img = Image.new("RGBA", (w * K, h * K), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)

    def _s(self, v):
        return [x * K for x in v] if isinstance(v, (list, tuple)) else v * K

    def rrect(self, box, r, fill=None, outline=None, width=1) -> None:
        self.d.rounded_rectangle(self._s(box), radius=r * K, fill=fill, outline=outline, width=max(1, int(width * K)))

    def ellipse(self, box, fill=None, outline=None, width=1) -> None:
        self.d.ellipse(self._s(box), fill=fill, outline=outline, width=max(1, int(width * K)))

    def rect(self, box, fill) -> None:
        self.d.rectangle(self._s(box), fill=fill)

    def poly(self, pts, fill) -> None:
        self.d.polygon([tuple(self._s(p)) for p in pts], fill=fill)

    def line(self, pts, fill, width=1) -> None:
        self.d.line([tuple(self._s(p)) for p in pts], fill=fill, width=max(1, int(width * K)), joint="curve")

    def result(self) -> "Image.Image":
        return self.img.resize(self.size, Image.Resampling.LANCZOS)


def _wallet_glyph(L: _Layer, cx: float, cy: float, s: float, p: dict, a: int = 255) -> None:
    """محفظة جلد بعملة طالعة منها ومشبك دهب."""
    light, accent, dark = p["light"], p["accent"], p["dark"]
    w, h = s * 1.0, s * 0.70
    x0, x1 = cx - w / 2, cx + w / 2
    y0, y1 = cy - h / 2 + s * 0.08, cy + h / 2 + s * 0.08
    # عملة طالعة من فوق
    cc, cr = (cx - w * 0.14, y0 - s * 0.02), s * 0.17
    L.ellipse((cc[0] - cr, cc[1] - cr, cc[0] + cr, cc[1] + cr), fill=accent + (a,))
    L.ellipse((cc[0] - cr * .66, cc[1] - cr * .66, cc[0] + cr * .66, cc[1] + cr * .66), outline=dark + (a,), width=max(1, s * 0.012))
    # جسم المحفظة (جلد) + تدرّج خفيف بطبقتين
    body = _lerp_color(dark, (30, 18, 8), 0.25)
    L.rrect((x0, y0, x1, y1), s * 0.12, fill=body + (a,), outline=accent + (a,), width=max(1.5, s * 0.025))
    L.rrect((x0 + s * 0.03, y0 + s * 0.03, x1 - s * 0.03, y0 + h * 0.34), s * 0.09, fill=_lerp_color(body, light, 0.14) + (a,))
    # غرزة
    n, sx0, sx1, sy = 14, x0 + s * 0.09, x1 - s * 0.26, y1 - s * 0.075
    step = (sx1 - sx0) / n
    for i in range(n):
        L.line([(sx0 + i * step, sy), (sx0 + i * step + step * 0.55, sy)], fill=light + (int(a * .55),), width=max(1, s * 0.012))
    # لسان المشبك + زرار دهب
    L.rrect((x1 - s * 0.36, cy - s * 0.02, x1 + s * 0.05, cy + s * 0.24), s * 0.07, fill=dark + (a,), outline=accent + (a,), width=max(1.2, s * 0.02))
    kr = s * 0.052
    L.ellipse((x1 - s * 0.14 - kr, cy + s * 0.11 - kr, x1 - s * 0.14 + kr, cy + s * 0.11 + kr), fill=light + (a,))


def _bank_glyph(L: _Layer, cx: float, cy: float, s: float, p: dict, a: int = 255) -> None:
    """مبنى بنك كلاسيكي: قمة مثلثة وأربع أعمدة وسلالم."""
    light, accent, dark = p["light"], p["accent"], p["dark"]
    gold = (226, 188, 100)
    # القمة المثلثة
    L.poly([(cx - s * .52, cy - s * .10), (cx, cy - s * .50), (cx + s * .52, cy - s * .10)], fill=light + (a,))
    L.poly([(cx - s * .37, cy - s * .15), (cx, cy - s * .42), (cx + s * .37, cy - s * .15)], fill=dark + (a,))
    L.ellipse((cx - s * .055, cy - s * .27, cx + s * .055, cy - s * .16), fill=gold + (a,))
    # العارضة
    L.rect((cx - s * .52, cy - s * .07, cx + s * .52, cy + s * .01), fill=light + (a,))
    # الأعمدة
    for dx in (-.36, -.12, .12, .36):
        L.rect((cx + s * (dx - .06), cy + s * .04, cx + s * (dx + .06), cy + s * .32), fill=accent + (a,))
        L.rect((cx + s * (dx - .075), cy + s * .04, cx + s * (dx + .075), cy + s * .07), fill=light + (a,))
    # السلالم
    L.rect((cx - s * .54, cy + s * .34, cx + s * .54, cy + s * .41), fill=light + (a,))
    L.rect((cx - s * .60, cy + s * .43, cx + s * .60, cy + s * .50), fill=accent + (a,))


def _glyph(account: str, L: _Layer, cx: float, cy: float, s: float, p: dict, a: int = 255) -> None:
    (_bank_glyph if account == "bank" else _wallet_glyph)(L, cx, cy, s, p, a)


def _arrow(L: _Layer, cx: float, cy: float, up: bool, color: tuple) -> None:
    """سهم صغير: لتحت = داخل (دخل)، لفوق = طالع (خرج)."""
    d = -1 if up else 1
    L.line([(cx, cy - 7 * d), (cx, cy + 7 * d)], fill=color + (255,), width=2.4)
    L.line([(cx - 5.5, cy + 1.5 * d), (cx, cy + 7.5 * d), (cx + 5.5, cy + 1.5 * d)], fill=color + (255,), width=2.4)


def _background(H: int, p: dict) -> "Image.Image":
    top = Image.new("RGB", (W, H), p["top"])
    bot = Image.new("RGB", (W, H), p["bottom"])
    mask = Image.linear_gradient("L").resize((W, H))
    img = Image.composite(bot, top, mask).convert("RGBA")
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-220, -280, 560, 240), fill=p["glow"] + (74,))
    gd.ellipse((560, -240, 1240, 200), fill=p["glow"] + (36,))
    return Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(90)))


def _fmt_time(ts: int) -> str:
    dt = datetime.fromtimestamp(int(ts), TZ)
    return dt.strftime("%Y/%m/%d  %H:%M")


# ═════════════════════════════ الكارت ═════════════════════════════
def render_history_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """كارت سجل المحفظة أو البنك (PNG).

    d = {account: 'wallet'|'bank', name, balance, stats: [(اسم, قيمة)]*3,
         rows: [{amount, after, reason, ts, partner}], page, pages, total, keep_days}"""
    account = d.get("account", "wallet")
    p = PALETTES.get(account, PALETTES["wallet"])
    rows = list(d.get("rows") or [])
    n_slots = max(len(rows), MIN_ROWS)
    H = ROWS_Y0 + n_slots * ROW_H + 72
    LIGHT, ACCENT, LABEL, PANEL = p["light"], p["accent"], p["label"], p["panel"]

    img = _background(H, p)
    tmp = ImageDraw.Draw(img)
    L = _Layer(W, H)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    post: list[tuple] = []   # نصوص بتترسم في الآخر فوق كل الأشكال

    # ───── إطار الكارت ─────
    L.rrect((10, 10, W - 10, H - 10), 28, outline=ACCENT + (70,), width=2)
    L.rrect((18, 18, W - 18, H - 18), 22, outline=ACCENT + (26,), width=1)

    # ───── الشارة الرئيسية (هوية الحساب) ─────
    BX, BY, BR = 118, 118, 66
    L.ellipse((BX - BR - 7, BY - BR - 7, BX + BR + 7, BY + BR + 7), outline=ACCENT + (90,), width=1.5)
    L.ellipse((BX - BR, BY - BR, BX + BR, BY + BR), fill=_lerp_color(p["top"], p["glow"], 0.22) + (255,), outline=LIGHT + (235,), width=3)
    L.ellipse((BX - BR + 9, BY - BR + 9, BX + BR - 9, BY + BR - 9), outline=ACCENT + (70,), width=1)
    _glyph(account, L, BX, BY + 1, 84, p, 255)

    # ───── العنوان + اسم العضو ─────
    TX = 214
    title_font = get_cairo(42, "bold")
    post.append(("grad", (TX, 100), shape(p["title"]), title_font, "ls", WHITE, _lerp_color(WHITE, LIGHT, 0.55)))
    av = _circle_avatar(avatar_bytes, 32)
    img.alpha_composite(av, (TX, 130))
    L.ellipse((TX - 1.5, 128.5, TX + 33.5, 164.5), outline=LIGHT + (200,), width=1.5)
    name = clean_name(d.get("name") or "") or "عضو"
    post.append(("text", (TX + 44, 147), shape(name), _fit_cairo(tmp, shape(name), 330, 22, "regular"), (240, 240, 240), "lm"))

    # ───── الرصيد (يمين) ─────
    RX = W - 36
    post.append(("text", (RX, 78), shape(p["bal_label"]), get_cairo(20, "regular"), LABEL, "rm"))
    cur = shape(CURRENCY_NAME)
    cur_font = get_cairo(26, "regular")
    cur_w = tmp.textlength(cur, font=cur_font)
    post.append(("text", (RX, 138), cur, cur_font, LIGHT, "rs"))
    bal = f"{int(d.get('balance', 0)):,}"
    bal_font = _fit_cairo(tmp, bal, 400 - int(cur_w), 64)
    post.append(("grad", (RX - cur_w - 14, 138), bal, bal_font, "rs", p["num_top"], p["num_bot"]))

    _fade_hline(ov, 36, W - 36, 178, LIGHT, 150, "right")
    ImageDraw.Draw(ov).polygon([(36, 173), (41, 178), (36, 183), (31, 178)], fill=LIGHT + (240,))

    # ───── شريط الإحصائيات (3 بطاقات) ─────
    stats = list(d.get("stats") or [])[:3]
    gap = 14
    tw = (W - 72 - gap * 2) // 3
    ty0, ty1 = 196, 264
    for i, (lab, val) in enumerate(stats):
        x0 = 36 + i * (tw + gap)
        L.rrect((x0, ty0, x0 + tw, ty1), 16, fill=PANEL + (18,), outline=ACCENT + (72,), width=1.5)
        cx = x0 + tw // 2
        post.append(("text", (cx, ty0 + 21), shape(lab), get_cairo(17, "regular"), LABEL, "mm"))
        v = str(val)
        vtxt = shape(v) if any("\u0600" <= ch <= "\u06FF" for ch in v) else v
        post.append(("text", (cx, ty0 + 46), vtxt, _fit_cairo(tmp, vtxt, tw - 28, 26), WHITE, "mm"))

    # ───── عناوين الجدول ─────
    AMT_X, BAL_X = 770, W - 44
    post.append(("text", (108, 296), shape("الحركة"), get_cairo(17, "regular"), LABEL, "lm"))
    post.append(("text", (AMT_X, 296), shape("المبلغ"), get_cairo(17, "regular"), LABEL, "rm"))
    post.append(("text", (BAL_X, 296), shape("الرصيد بعدها"), get_cairo(17, "regular"), LABEL, "rm"))
    L.line([(36, 312), (W - 36, 312)], fill=ACCENT + (50,), width=1)

    # ───── الصفوف ─────
    if not rows:
        mid = ROWS_Y0 + (n_slots * ROW_H) // 2 - 6
        _glyph(account, L, W // 2, mid - 30, 54, p, 60)
        post.append(("text", (W // 2, mid + 30), shape("مفيش حركات متسجّلة لسه"), get_cairo(24, "bold"), (235, 235, 235), "mm"))
        post.append(("text", (W // 2, mid + 62), shape("أول ما فلوسك تتحرك هتظهر هنا"), get_cairo(18, "regular"), LABEL, "mm"))
    for i, r in enumerate(rows):
        y = ROWS_Y0 + i * ROW_H
        amt = int(r["amount"])
        inc = amt > 0
        is_interest = r.get("kind") == "interest"
        col = (255, 214, 120) if is_interest else (INCOME if inc else EXPENSE)
        L.rrect((36, y, W - 36, y + ROW_PANEL_H), 14, fill=PANEL + (22 if i % 2 == 0 else 10,))
        icx, icy = 76, y + ROW_PANEL_H / 2
        L.ellipse((icx - 17, icy - 17, icx + 17, icy + 17), fill=col + (36,), outline=col + (190,), width=1.5)
        if is_interest:
            L.poly([(icx, icy - 8), (icx + 8, icy), (icx, icy + 8), (icx - 8, icy)], fill=col + (255,))
        else:
            _arrow(L, icx, icy, up=not inc, color=col)
        reason = shape(clean_name(r.get("reason") or "") or "حركة")
        post.append(("text", (108, y + 18), reason, _fit_cairo(tmp, reason, 440, 21), WHITE, "lm"))
        sub = _fmt_time(r["ts"])
        sf = get_cairo(15, "regular")
        post.append(("text", (108, y + 39), sub, sf, LABEL, "lm"))
        partner = clean_name(r.get("partner") or "")
        if partner:
            sw = tmp.textlength(sub, font=sf)
            ptxt = shape(f"مع {partner}")
            post.append(("text", (108 + sw + 14, y + 39), ptxt, _fit_cairo(tmp, ptxt, 240, 15, "regular"), LABEL, "lm"))
        atxt = f"{'+' if inc else '-'}{abs(amt):,}"
        post.append(("text", (AMT_X, y + 25), atxt, _fit_cairo(tmp, atxt, 190, 24), col, "rm"))
        btxt = f"{int(r['after']):,}"
        post.append(("text", (BAL_X, y + 25), btxt, _fit_cairo(tmp, btxt, 190, 22, "regular"), (236, 236, 236), "rm"))

    # ───── الفوتر ─────
    fy = ROWS_Y0 + n_slots * ROW_H + 26
    _fade_hline(ov, 36, W - 36, fy - 14, ACCENT, 70, "right")
    page_txt = shape(f"صفحة {d.get('page', 1)} من {d.get('pages', 1)}  •  {int(d.get('total', 0)):,} حركة")
    post.append(("text", (W // 2, fy + 10), page_txt, get_cairo(18, "regular"), LABEL, "mm"))
    keep = int(d.get("keep_days") or 0)
    if keep:
        post.append(("text", (36, fy + 10), shape(f"السجل بيتحفظ آخر {keep} يوم"), get_cairo(15, "regular"), tuple(int(c * 0.8) for c in LABEL), "lm"))
    logo = get_logo(34, 1.0, p["dark"], LIGHT)

    # ───── التجميع ─────
    img.alpha_composite(L.result())
    img.alpha_composite(ov)
    img.alpha_composite(logo, (W - 36 - 34, fy - 7))
    for item in post:
        if item[0] == "grad":
            _, xy, text, font, anchor, top, bottom = item
            _grad_text(img, xy, text, font, anchor, top, bottom)
        else:
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()

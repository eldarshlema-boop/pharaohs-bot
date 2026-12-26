"""كروت البورصة 📈: لوحة السوق، محفظة الاستثمار، وتفاصيل سوق واحد برسم بياني. كله مرسوم بالكود."""
from __future__ import annotations

import io

from pharaohs.cards.bank import _fit_cairo, get_cairo
from pharaohs.cards.base import _circle_avatar, _fade_hline, _grad_text, _lerp_color, clean_name, get_logo, shape
from pharaohs.cards.history_card import W, _Layer, _background
from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.pil_compat import Image, ImageDraw

UP = (112, 232, 160)
DOWN = (255, 128, 128)
FLAT = (190, 196, 210)
WHITE = (255, 255, 255)
GOLD = (255, 214, 120)

PALETTES: dict[str, dict] = {
    "market": dict(   # أخضر زمردي غامق: شاشة تداول
        top=(5, 28, 30), bottom=(2, 9, 11), glow=(30, 190, 140),
        accent=(110, 226, 188), light=(220, 255, 240), dark=(24, 110, 90), label=(148, 206, 190), panel=(190, 255, 230),
        num_top=(255, 255, 255), num_bot=(150, 240, 205),
    ),
    "portfolio": dict(   # كحلي وذهب
        top=(22, 18, 46), bottom=(6, 5, 16), glow=(226, 170, 70),
        accent=(228, 184, 96), light=(255, 232, 178), dark=(120, 84, 30), label=(206, 190, 160), panel=(255, 232, 190),
        num_top=(255, 246, 220), num_bot=(238, 182, 88),
    ),
}


def fmt_price(p: float) -> str:
    return f"{p:,.2f}"


def fmt_pct(v: float) -> str:
    return f"{'+' if v > 0 else ''}{v * 100:.2f}%"


def _col(v: float) -> tuple:
    return UP if v > 0.00005 else (DOWN if v < -0.00005 else FLAT)


def _ar(text: str) -> str:
    """نص فيه عربي → متشكّل، وغير كده زي ما هو."""
    return shape(text) if any("\u0600" <= c <= "\u06FF" for c in text) else text


# ═════════════════════════════ أدوات رسم ═════════════════════════════
def _new(H: int, pal: str):
    p = PALETTES[pal]
    img = _background(H, p)
    return p, img, ImageDraw.Draw(img), _Layer(W, H), Image.new("RGBA", (W, H), (0, 0, 0, 0)), []


def _frame(L: _Layer, H: int, p: dict) -> None:
    L.rrect((10, 10, W - 10, H - 10), 28, outline=p["accent"] + (70,), width=2)
    L.rrect((18, 18, W - 18, H - 18), 22, outline=p["accent"] + (26,), width=1)


def _finish(img, L, ov, post, extra=()) -> bytes:
    img.alpha_composite(L.result())
    img.alpha_composite(ov)
    for pos, layer in extra:
        img.alpha_composite(layer, pos)
    d = ImageDraw.Draw(img)
    for item in post:
        if item[0] == "grad":
            _, xy, text, font, anchor, top, bottom = item
            _grad_text(img, xy, text, font, anchor, top, bottom)
        else:
            _, xy, text, font, fill, anchor = item
            d.text(xy, text, font=font, fill=fill, anchor=anchor)
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()


def _candles(L: _Layer, cx: float, cy: float, s: float, p: dict, a: int = 255) -> None:
    """شموع تداول صاعدة."""
    light, accent = p["light"], p["accent"]
    spec = [(-0.36, 0.10, 0.34, 0.18, False), (-0.12, -0.02, 0.30, 0.10, False), (0.12, -0.14, 0.14, 0.02, True), (0.36, -0.30, 0.05, -0.12, True)]
    for dx, top, bot, _b, up in spec:
        col = UP if up else DOWN
        x = cx + s * dx
        L.line([(x, cy + s * (top - 0.08)), (x, cy + s * (bot + 0.08))], fill=col + (a,), width=max(1.5, s * 0.025))
        L.rrect((x - s * 0.07, cy + s * top, x + s * 0.07, cy + s * bot), s * 0.02, fill=col + (a,))
    L.line([(cx - s * .5, cy + s * .42), (cx + s * .5, cy + s * .42)], fill=accent + (int(a * .6),), width=max(1.5, s * 0.03))
    L.line([(cx - s * .42, cy + s * .22), (cx - s * .12, cy + s * .02), (cx + s * .12, cy - s * .12), (cx + s * .42, cy - s * .36)], fill=light + (int(a * .8),), width=max(1.5, s * 0.03))


def _pie(L: _Layer, cx: float, cy: float, s: float, p: dict, a: int = 255) -> None:
    """رسم دائري (محفظة) بشريحة طالعة."""
    light, accent, dark = p["light"], p["accent"], p["dark"]
    r = s * 0.42
    L.ellipse((cx - r, cy - r, cx + r, cy + r), fill=dark + (a,), outline=accent + (a,), width=max(1.5, s * 0.03))
    L.poly([(cx, cy), (cx, cy - r), (cx + r * .87, cy - r * .5)], fill=light + (a,))
    L.poly([(cx, cy), (cx + r * .87, cy - r * .5), (cx + r * .87, cy + r * .5), (cx + r * .3, cy + r * .95)], fill=accent + (a,))
    L.line([(cx - r * .5, cy + r * 1.2), (cx + r * .5, cy + r * 1.2)], fill=light + (int(a * .6),), width=max(1.5, s * 0.03))


def _pill(L: _Layer, post: list, cx: float, cy: float, v: float, w: float = 104, h: float = 30, size: int = 17) -> None:
    c = _col(v)
    L.rrect((cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), h / 2, fill=c + (34,), outline=c + (150,), width=1.2)
    tx = cx - w / 2 + 20
    if v > 0.00005:
        L.poly([(tx - 6, cy + 4), (tx + 6, cy + 4), (tx, cy - 5)], fill=c + (255,))
    elif v < -0.00005:
        L.poly([(tx - 6, cy - 4), (tx + 6, cy - 4), (tx, cy + 5)], fill=c + (255,))
    else:
        L.rect((tx - 6, cy - 1, tx + 6, cy + 1), fill=c + (255,))
    post.append(("text", (cx + 10, cy + 1), f"{abs(v) * 100:.2f}%", get_cairo(size, "bold"), c, "mm"))


def _spark(L: _Layer, box: tuple, series: list[float], color: tuple, fill: bool = True, width: float = 2.2) -> None:
    x0, y0, x1, y1 = box
    if len(series) < 2:
        L.line([(x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)], fill=color + (120,), width=1.5)
        return
    lo, hi = min(series), max(series)
    span = (hi - lo) or max(abs(hi) * 0.001, 1e-9)
    n = len(series)
    pts = [(x0 + (x1 - x0) * i / (n - 1), y1 - (y1 - y0) * (v - lo) / span) for i, v in enumerate(series)]
    if fill:
        L.poly(pts + [(x1, y1), (x0, y1)], fill=color + (30,))
    L.line(pts, fill=color + (235,), width=width)
    ex, ey = pts[-1]
    L.ellipse((ex - 3.5, ey - 3.5, ex + 3.5, ey + 3.5), fill=color + (255,))


def _badge(L: _Layer, post: list, cx: float, cy: float, code: str, p: dict, r: float = 21) -> None:
    L.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_lerp_color(p["top"], p["glow"], 0.25) + (255,), outline=p["light"] + (170,), width=1.5)
    size = 11 if len(code) >= 5 else 13
    post.append(("text", (cx, cy + 1), code, get_cairo(size, "bold"), p["light"], "mm"))


def _tiles(L: _Layer, post: list, tmp, p: dict, tiles: list[tuple[str, str, tuple]], y0: int = 196, y1: int = 264) -> None:
    n = len(tiles)
    gap = 14
    tw = (W - 72 - gap * (n - 1)) // n
    for i, (lab, val, col) in enumerate(tiles):
        x0 = 36 + i * (tw + gap)
        L.rrect((x0, y0, x0 + tw, y1), 16, fill=p["panel"] + (18,), outline=p["accent"] + (72,), width=1.5)
        cx = x0 + tw // 2
        post.append(("text", (cx, y0 + 21), shape(lab), get_cairo(17, "regular"), p["label"], "mm"))
        v = _ar(val)
        post.append(("text", (cx, y0 + 46), v, _fit_cairo(tmp, v, tw - 28, 24), col, "mm"))


def _header(L, ov, post, tmp, img, p, title: str, sub: str, glyph, right_label: str, right_value: int, avatar: bytes | None = None, name: str = "") -> None:
    BX, BY, BR = 118, 118, 66
    L.ellipse((BX - BR - 7, BY - BR - 7, BX + BR + 7, BY + BR + 7), outline=p["accent"] + (90,), width=1.5)
    L.ellipse((BX - BR, BY - BR, BX + BR, BY + BR), fill=_lerp_color(p["top"], p["glow"], 0.22) + (255,), outline=p["light"] + (235,), width=3)
    L.ellipse((BX - BR + 9, BY - BR + 9, BX + BR - 9, BY + BR - 9), outline=p["accent"] + (70,), width=1)
    glyph(L, BX, BY + 1, 84, p, 255)
    TX = 214
    post.append(("grad", (TX, 100), shape(title), get_cairo(42, "bold"), "ls", WHITE, _lerp_color(WHITE, p["light"], 0.55)))
    if avatar is not None or name:
        av = _circle_avatar(avatar, 32)
        img.alpha_composite(av, (TX, 130))
        L.ellipse((TX - 1.5, 128.5, TX + 33.5, 164.5), outline=p["light"] + (200,), width=1.5)
        nm = shape(clean_name(name) or "عضو")
        post.append(("text", (TX + 44, 147), nm, _fit_cairo(tmp, nm, 330, 22, "regular"), (240, 240, 240), "lm"))
    else:
        post.append(("text", (TX, 147), shape(sub), get_cairo(21, "regular"), p["label"], "lm"))
    RX = W - 36
    post.append(("text", (RX, 78), shape(right_label), get_cairo(20, "regular"), p["label"], "rm"))
    cur = shape(CURRENCY_NAME)
    cf = get_cairo(26, "regular")
    cw = tmp.textlength(cur, font=cf)
    post.append(("text", (RX, 138), cur, cf, p["light"], "rs"))
    bal = f"{int(right_value):,}"
    post.append(("grad", (RX - cw - 14, 138), bal, _fit_cairo(tmp, bal, 400 - int(cw), 64), "rs", p["num_top"], p["num_bot"]))
    _fade_hline(ov, 36, W - 36, 178, p["light"], 150, "right")
    ImageDraw.Draw(ov).polygon([(36, 173), (41, 178), (36, 183), (31, 178)], fill=p["light"] + (240,))


def _footer(L, ov, post, img_logo_holder, p, fy: int, text: str) -> tuple:
    _fade_hline(ov, 36, W - 36, fy - 14, p["accent"], 70, "right")
    post.append(("text", (W // 2, fy + 10), shape(text), get_cairo(16, "regular"), p["label"], "mm"))
    return ((W - 36 - 34, fy - 7), get_logo(34, 1.0, p["dark"], p["light"]))


# ═════════════════════════════ لوحة السوق ═════════════════════════════
ROW_H = 52
SEC_H = 40


def render_market_card(d: dict) -> bytes:
    """d = {balance, invested, sections: [(اسم القسم, [asset_row])], tiles: 3 × (label, value, color), mood, fee, tick_min}
    asset_row = {code, name, price, change, spark: [..], held: bool}"""
    secs = d["sections"]
    n_rows = sum(len(r) for _, r in secs)
    top_y = 322
    H = top_y + n_rows * ROW_H + len(secs) * SEC_H + 72
    p, img, tmp, L, ov, post = _new(H, "market")
    _frame(L, H, p)
    _header(L, ov, post, tmp, img, p, "بورصة الفراعنة", d.get("mood", ""), _candles, "رصيد المحفظة", d.get("balance", 0))
    inv = d.get("invested", 0)
    if inv:
        post.append(("text", (W - 36, 168), shape(f"مستثمر: {int(inv):,}"), get_cairo(15, "regular"), p["label"], "rm"))
    _tiles(L, post, tmp, p, d["tiles"])
    # عناوين الأعمدة
    post.append(("text", (112, 296), shape("السوق"), get_cairo(17, "regular"), p["label"], "lm"))
    post.append(("text", (548, 296), shape("السعر"), get_cairo(17, "regular"), p["label"], "rm"))
    post.append(("text", (640, 296), shape("24 ساعة"), get_cairo(17, "regular"), p["label"], "mm"))
    post.append(("text", (800, 296), shape("الحركة"), get_cairo(17, "regular"), p["label"], "mm"))
    L.line([(36, 312), (W - 36, 312)], fill=p["accent"] + (50,), width=1)
    y = top_y
    for title, rows in secs:
        post.append(("text", (W - 44, y + 20), shape(title), get_cairo(19, "bold"), p["accent"], "rm"))
        L.line([(36, y + 20), (W - 44 - tmp.textlength(shape(title), font=get_cairo(19, "bold")) - 14, y + 20)], fill=p["accent"] + (40,), width=1)
        y += SEC_H
        for i, r in enumerate(rows):
            c = _col(r["change"])
            L.rrect((36, y, W - 36, y + ROW_H - 4), 14, fill=p["panel"] + (22 if i % 2 == 0 else 10,),
                    outline=GOLD + (110,) if r.get("held") else None, width=1.2)
            _badge(L, post, 76, y + (ROW_H - 4) / 2, r["code"], p)
            nm = shape(clean_name(r["name"]))
            post.append(("text", (112, y + 24), nm, _fit_cairo(tmp, nm, 220, 21), WHITE, "lm"))
            if r.get("held"):
                post.append(("text", (112 + min(tmp.textlength(nm, font=_fit_cairo(tmp, nm, 220, 21)), 220) + 12, y + 24), shape("عندك"), get_cairo(14, "bold"), GOLD, "lm"))
            pt = fmt_price(r["price"])
            post.append(("text", (548, y + 24), pt, _fit_cairo(tmp, pt, 170, 22), WHITE, "rm"))
            _pill(L, post, 640, y + 24, r["change"])
            _spark(L, (712, y + 10, 920, y + ROW_H - 14), r.get("spark") or [], c)
            y += ROW_H
    fy = y + 26
    extra = _footer(L, ov, post, None, p, fy, d.get("footer", ""))
    return _finish(img, L, ov, post, [extra])


# ═════════════════════════════ محفظة الاستثمار ═════════════════════════════
def render_portfolio_card(d: dict, avatar: bytes | None) -> bytes:
    """d = {name, total, tiles: 3 × (label, value, color), rows: [{code, name, units, value, pnl, pnl_pct, weight}], footer}"""
    rows = list(d.get("rows") or [])
    slots = max(len(rows), 3)
    top_y = 322
    H = top_y + slots * ROW_H + 72
    p, img, tmp, L, ov, post = _new(H, "portfolio")
    _frame(L, H, p)
    _header(L, ov, post, tmp, img, p, "محفظة الاستثمار", "", _pie, "قيمة استثماراتك", d.get("total", 0), avatar, d.get("name", ""))
    _tiles(L, post, tmp, p, d["tiles"])
    for x, t, a in ((112, "الأصل", "lm"), (520, "القيمة", "rm"), (672, "الربح / الخسارة", "mm"), (860, "الحصة", "mm")):
        post.append(("text", (x, 296), shape(t), get_cairo(17, "regular"), p["label"], a))
    L.line([(36, 312), (W - 36, 312)], fill=p["accent"] + (50,), width=1)
    if not rows:
        mid = top_y + slots * ROW_H // 2 - 6
        _pie(L, W // 2, mid - 30, 54, p, 70)
        post.append(("text", (W // 2, mid + 30), shape("لسه معندكش استثمارات"), get_cairo(24, "bold"), (235, 235, 235), "mm"))
        post.append(("text", (W // 2, mid + 62), shape("افتح البورصة واختار سوق تبدأ منه"), get_cairo(18, "regular"), p["label"], "mm"))
    for i, r in enumerate(rows):
        y = top_y + i * ROW_H
        c = _col(r["pnl"])
        L.rrect((36, y, W - 36, y + ROW_H - 4), 14, fill=p["panel"] + (22 if i % 2 == 0 else 10,))
        _badge(L, post, 76, y + (ROW_H - 4) / 2, r["code"], p)
        nm = shape(clean_name(r["name"]))
        post.append(("text", (112, y + 17), nm, _fit_cairo(tmp, nm, 300, 20), WHITE, "lm"))
        post.append(("text", (112, y + 37), f"{r['units']:,.4f}".rstrip("0").rstrip("."), get_cairo(14, "regular"), p["label"], "lm"))
        vt = f"{int(r['value']):,}"
        post.append(("text", (520, y + 24), vt, _fit_cairo(tmp, vt, 140, 21), WHITE, "rm"))
        _pill(L, post, 672, y + 24, r["pnl_pct"], w=120)
        w = max(0.0, min(1.0, r["weight"]))
        L.rrect((792, y + 18, 928, y + 28), 5, fill=WHITE + (24,))
        if w > 0.01:
            L.rrect((792, y + 18, 792 + 136 * w, y + 28), 5, fill=p["accent"] + (230,))
        post.append(("text", (860, y + 40), f"{w * 100:.0f}%", get_cairo(13, "regular"), p["label"], "mm"))
    fy = top_y + slots * ROW_H + 26
    extra = _footer(L, ov, post, None, p, fy, d.get("footer", ""))
    return _finish(img, L, ov, post, [extra])


# ═════════════════════════════ تفاصيل سوق ═════════════════════════════
def render_asset_card(d: dict) -> bytes:
    """d = {code, name, price, change, series: [..24h], high, low, week, blurb, hold: None | {units, value, pnl, pnl_pct}, footer}"""
    hold = d.get("hold")
    H = 640 + (92 if hold else 0)
    p, img, tmp, L, ov, post = _new(H, "market")
    _frame(L, H, p)
    c = _col(d["change"])
    _badge(L, post, 86, 92, d["code"], p, r=40)
    nm = shape(clean_name(d["name"]))
    post.append(("grad", (150, 84), nm, _fit_cairo(tmp, nm, 340, 44), "ls", WHITE, _lerp_color(WHITE, p["light"], 0.55)))
    post.append(("text", (150, 118), shape(d.get("blurb", "")), _fit_cairo(tmp, shape(d.get("blurb", "")), 520, 18, "regular"), p["label"], "lm"))
    pt = fmt_price(d["price"])
    post.append(("grad", (W - 36, 92), pt, _fit_cairo(tmp, pt, 340, 56), "rs", p["num_top"], p["num_bot"]))
    _pill(L, post, W - 36 - 62, 126, d["change"], w=124, h=32, size=18)
    _fade_hline(ov, 36, W - 36, 160, p["light"], 150, "right")
    # الرسم البياني
    cx0, cy0, cx1, cy1 = 96, 196, W - 52, 436
    L.rrect((36, 176, W - 36, 462), 18, fill=p["panel"] + (12,), outline=p["accent"] + (60,), width=1.2)
    series = d.get("series") or []
    lo, hi = (min(series), max(series)) if series else (0, 1)
    for i in range(5):
        gy = cy0 + (cy1 - cy0) * i / 4
        L.line([(cx0, gy), (cx1, gy)], fill=p["accent"] + (26,), width=1)
        val = hi - (hi - lo) * i / 4
        post.append(("text", (cx0 - 8, gy), f"{val:,.1f}" if hi > 100 else f"{val:,.2f}", get_cairo(13, "regular"), p["label"], "rm"))
    _spark(L, (cx0, cy0, cx1, cy1), series, c, width=2.8)
    post.append(("text", (cx0, 448), shape("قبل 24 ساعة"), get_cairo(14, "regular"), p["label"], "lm"))
    post.append(("text", (cx1, 448), shape("دلوقتي"), get_cairo(14, "regular"), p["label"], "rm"))
    _tiles(L, post, tmp, p, [
        ("أعلى سعر في 24 ساعة", fmt_price(d["high"]), WHITE),
        ("أقل سعر في 24 ساعة", fmt_price(d["low"]), WHITE),
        ("تغيّر 7 أيام", fmt_pct(d["week"]), _col(d["week"])),
    ], 484, 552)
    y = 572
    if hold:
        hc = _col(hold["pnl"])
        L.rrect((36, y, W - 36, y + 78), 16, fill=GOLD + (16,), outline=GOLD + (110,), width=1.3)
        post.append(("text", (W - 60, y + 24), shape("استثمارك هنا"), get_cairo(18, "bold"), GOLD, "rm"))
        post.append(("text", (W - 60, y + 54), shape(f"القيمة {int(hold['value']):,} {CURRENCY_NAME}"), get_cairo(20, "bold"), WHITE, "rm"))
        post.append(("text", (56, y + 24), f"{hold['units']:,.4f}".rstrip("0").rstrip(".") + " units", get_cairo(17, "regular"), p["label"], "lm"))
        sign = "+" if hold["pnl"] > 0 else ("-" if hold["pnl"] < 0 else "")
        post.append(("text", (56, y + 54), f"{sign}{abs(int(hold['pnl'])):,}  ({fmt_pct(hold['pnl_pct'])})", get_cairo(20, "bold"), hc, "lm"))
        y += 92
    fy = y + 14
    extra = _footer(L, ov, post, None, p, fy, d.get("footer", ""))
    return _finish(img, L, ov, post, [extra])

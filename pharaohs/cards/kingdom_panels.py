"""كروت صفحات لوحة الممالك (البناء • الجيش • السوق • الضرايب • البنك) — نفس الطابع الفرعوني الذهبي لكارت المملكة.

كل كارت 2200px بدقة 2× وبينزل لـ 1100px. الدوال متزامنة: شغّلها بـ render_limited.
البيانات بتتجهّز في cogs/kingdoms.py (دوال panel_info_*)، والكروت هنا بترسم بس.
"""
from __future__ import annotations

from pharaohs.cards.base import clean_name, shape
from pharaohs.cards.cairo import _fit_font, get_font
from pharaohs.cards.kingdom_cards import (
    GOLD, GOLD_HI, GOLD_LO, GREEN, INK, MUTED, RED, TEXT,
    _bar, _background, _cartouche, _chip, _frame, _gold_text, _mix, _num, _panel, _paste_icon, _pill, _pips, _png, _text,
    accent_of, icon,
)
from pharaohs.pil_compat import Image, ImageDraw

W = 2200
X0, X1 = 140, 2060          # حدود المحتوى
BLUE = (90, 160, 255)
_RES = ("gold", "food", "wood", "stone", "iron")
_BUILD_ICON = {"farm": "food", "lumber": "wood", "quarry": "stone", "mine": "iron", "market": "gold", "house": "pop", "barracks": "sword"}
_UNIT_ICON = {"infantry": "shield", "archers": "bow", "cavalry": "lance", "siege": "ram"}


# ═════════════════════════════ أيقونات إضافية (مرسومة بالكود) ═════════════════════════════
def _extra_icon(kind: str, px: int, color: tuple = GOLD) -> Image.Image:
    S = px * 4
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = S / 2
    if kind == "storage":       # مخزن/صندوق
        d.rounded_rectangle((S * .10, S * .40, S * .90, S * .88), radius=int(S * .06), fill=(150, 104, 52, 255))
        d.rounded_rectangle((S * .10, S * .16, S * .90, S * .46), radius=int(S * .10), fill=(194, 142, 72, 255))
        d.rectangle((S * .44, S * .40, S * .56, S * .88), fill=GOLD + (255,))
        d.ellipse((S * .45, S * .50, S * .55, S * .60), fill=GOLD_HI + (255,))
    elif kind == "wall":        # سور بالطوب
        d.rectangle((S * .06, S * .22, S * .94, S * .86), fill=(150, 160, 186, 255))
        for r in range(4):
            y = S * (.22 + r * .16)
            d.line([(S * .06, y), (S * .94, y)], fill=(84, 92, 116, 255), width=int(S * .025))
            off = S * (.16 if r % 2 else .30)
            for k in range(4):
                x = off + k * S * .22
                if S * .06 < x < S * .94:
                    d.line([(x, y), (x, y + S * .16)], fill=(84, 92, 116, 255), width=int(S * .025))
        for k in range(4):
            d.rectangle((S * (.06 + k * .24), S * .10, S * (.18 + k * .24), S * .24), fill=(176, 186, 210, 255))
    elif kind == "temple":      # معبد: جملون + أعمدة
        d.polygon([(c, S * .08), (S * .94, S * .34), (S * .06, S * .34)], fill=GOLD + (255,))
        d.polygon([(c, S * .17), (S * .80, S * .32), (S * .20, S * .32)], fill=GOLD_LO + (255,))
        for k in range(4):
            x = S * (.16 + k * .22)
            d.rectangle((x, S * .38, x + S * .10, S * .78), fill=(236, 222, 190, 255))
        d.rectangle((S * .06, S * .80, S * .94, S * .90), fill=GOLD + (255,))
    elif kind == "bow":         # قوس وسهم
        d.arc((S * .30, S * .08, S * 1.05, S * .92), 100, 260, fill=(190, 130, 70, 255), width=int(S * .07))
        d.line([(S * .53, S * .13), (S * .53, S * .87)], fill=(230, 226, 214, 255), width=int(S * .02))
        d.line([(S * .12, c), (S * .88, c)], fill=(214, 224, 240, 255), width=int(S * .045))
        d.polygon([(S * .94, c), (S * .78, c - S * .08), (S * .78, c + S * .08)], fill=(214, 224, 240, 255))
        d.polygon([(S * .12, c), (S * .22, c - S * .09), (S * .26, c), (S * .22, c + S * .09)], fill=GOLD + (255,))
    elif kind == "lance":       # رمح براية
        d.line([(S * .16, S * .92), (S * .76, S * .12)], fill=(190, 150, 90, 255), width=int(S * .06))
        d.polygon([(S * .82, S * .04), (S * .70, S * .20), (S * .84, S * .22)], fill=(214, 224, 240, 255))
        d.polygon([(S * .60, S * .30), (S * .92, S * .36), (S * .66, S * .52)], fill=RED + (255,))
        d.ellipse((S * .08, S * .78, S * .26, S * .96), fill=GOLD + (255,))
    elif kind == "ram":         # مدك حصار
        d.rounded_rectangle((S * .08, S * .42, S * .74, S * .62), radius=int(S * .08), fill=(150, 100, 56, 255))
        d.polygon([(S * .70, S * .36), (S * .96, c), (S * .70, S * .68)], fill=(120, 140, 178, 255))
        d.line([(S * .30, S * .22), (S * .30, S * .42)], fill=(110, 80, 50, 255), width=int(S * .05))
        d.line([(S * .56, S * .22), (S * .56, S * .42)], fill=(110, 80, 50, 255), width=int(S * .05))
        d.line([(S * .30, S * .22), (S * .56, S * .22)], fill=(110, 80, 50, 255), width=int(S * .05))
        d.ellipse((S * .14, S * .64, S * .34, S * .86), fill=(70, 70, 84, 255))
        d.ellipse((S * .50, S * .64, S * .70, S * .86), fill=(70, 70, 84, 255))
    elif kind == "up":
        d.polygon([(c, S * .12), (S * .90, S * .82), (S * .10, S * .82)], fill=color + (255,))
    elif kind == "down":
        d.polygon([(c, S * .88), (S * .90, S * .18), (S * .10, S * .18)], fill=color + (255,))
    elif kind == "flat":
        d.rounded_rectangle((S * .10, S * .40, S * .90, S * .60), radius=int(S * .08), fill=color + (255,))
    return im.resize((px, px), Image.Resampling.LANCZOS)


def _ico(canvas: Image.Image, kind: str, cx: int, cy: int, px: int, color: tuple = GOLD) -> None:
    if kind in ("storage", "wall", "temple", "bow", "lance", "ram", "up", "down", "flat"):
        im = _extra_icon(kind, px, color)
    else:
        im = icon(kind, px)
    canvas.alpha_composite(im, (cx - px // 2, cy - px // 2))


def _badge(canvas: Image.Image, kind: str, cx: int, cy: int, r: int, acc: tuple) -> None:
    """دايرة ذهبية فيها الأيقونة."""
    d = ImageDraw.Draw(canvas)
    d.ellipse((cx - r - 5, cy - r - 5, cx + r + 5, cy + r + 5), fill=GOLD + (255,))
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_mix(acc, INK, 0.78) + (255,))
    d.ellipse((cx - r + 8, cy - r + 8, cx + r - 8, cy + r - 8), outline=GOLD_HI + (120,), width=2)
    _ico(canvas, kind, cx, cy, int(r * 1.15))


# ═════════════════════════════ هيكل مشترك ═════════════════════════════
def _scaffold(info: dict, title: str, H: int) -> tuple[Image.Image, tuple]:
    acc = accent_of(info.get("code"), info.get("color", 0))
    canvas = _background(W, H, acc, seed=info.get("seed", 5))
    _frame(canvas, acc)
    d = ImageDraw.Draw(canvas)
    _cartouche(canvas, (600, 90, 1600, 260), acc)
    _gold_text(canvas, (1100, 175), shape(title), get_font(118, "bold"), "mm")
    sub = shape(clean_name(info["name"]))
    _text(canvas, (1100, 312), sub, _fit_font(d, sub, 800, 46, "regular"), MUTED, "mm")
    return canvas, acc


def _res_strip(canvas: Image.Image, info: dict, y0: int = 350) -> None:
    """شريط الموارد (أرصدة + إنتاج بالساعة) — موحّد في كل الكروت."""
    y1 = y0 + 190
    _panel(canvas, (X0, y0, X1, y1), 40, 165)
    cw = (X1 - X0) // 5
    d = ImageDraw.Draw(canvas)
    for i, r in enumerate(_RES):
        cx = X1 - cw // 2 - i * cw
        if i:
            d.line([(X1 - i * cw, y0 + 36), (X1 - i * cw, y1 - 36)], fill=GOLD + (60,), width=2)
        _ico(canvas, r, cx, y0 + 52, 64)
        _text(canvas, (cx, y0 + 112), _num(info["res"][r]), get_font(58, "bold"), TEXT, "mm")
        rate = info["rates"][r]
        _text(canvas, (cx, y0 + 160), f"{'+' if rate >= 0 else '-'}{_num(abs(rate))}/h", get_font(34, "bold"), GREEN if rate >= 0 else RED, "mm")


def _cost_row(canvas: Image.Image, x_right: int, cy: int, cost: dict, have: dict | None, size: int = 46, fsize: int = 40) -> int:
    """تكلفة كأيقونات + أرقام من اليمين لليسار (الأحمر = ناقصك). بيرجّع أقصى يسار وصلنا له."""
    d = ImageDraw.Draw(canvas)
    font = get_font(fsize, "bold")
    x = x_right
    for r, v in cost.items():
        _ico(canvas, r, x - size // 2, cy, size)
        x -= size + 10
        txt = _num(v)
        ok = have is None or have.get(r, 0) >= v
        _text(canvas, (x, cy), txt, font, TEXT if ok else RED, "rm")
        x -= d.textbbox((0, 0), txt, font=font)[2] + 34
    return x


def _t(sec: int) -> str:
    """وقت مختصر: 2س 10د."""
    sec = max(0, int(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    if h:
        return f"{h}س {m}د" if m else f"{h}س"
    if m:
        return f"{m}د"
    return f"{s}ث"


# ═════════════════════════════ البناء ═════════════════════════════
def render_build_card(info: dict) -> bytes:
    """info: base + buildings[{key,name,level,up_to,left,maxed,cost,secs,gain,makes}] + busy/builders + caps."""
    th, gap, top = 232, 22, 580
    rows = (len(info["buildings"]) + 1) // 2
    H = top + rows * (th + gap) + 150 + 100
    canvas, acc = _scaffold(info, "ورشة البناء", H)
    d = ImageDraw.Draw(canvas)
    _res_strip(canvas, info)
    colw = 940
    have = info["res"]
    for i, b in enumerate(info["buildings"]):
        col, row = i % 2, i // 2
        x1 = X1 - col * (colw + 40)
        x0 = x1 - colw
        y0 = top + row * (th + gap)
        y1 = y0 + th
        _panel(canvas, (x0, y0, x1, y1), 34, 170, GOLD_HI if b["maxed"] else GOLD, 170 if b["maxed"] else 110)
        _badge(canvas, _BUILD_ICON.get(b["key"], b["key"]), x1 - 84, y0 + 84, 52, acc)
        nm = shape(b["name"])
        _text(canvas, (x1 - 160, y0 + 62), nm, _fit_font(d, nm, 520, 56, "bold"), TEXT, "rm")
        _pips(canvas, x1 - 160 - 98, y0 + 124, b["level"], b["up_to"] or None, acc)
        _gold_text(canvas, (x0 + 44, y0 + 62), f"Lv {b['level']}", get_font(54, "bold"), "lm")
        if b.get("gain") and b["gain"] > 0:
            _ico(canvas, b["makes"], x0 + 62, y0 + 124, 42)
            _text(canvas, (x0 + 100, y0 + 124), f"+{b['gain']:.0f}/h", get_font(38, "bold"), GREEN, "lm")
        cy = y0 + 188
        if b["up_to"]:
            _pill(canvas, (x1 - 560, cy - 28, x1 - 40, cy + 28), shape(f"بيتطوّر لـ {b['up_to']} • باقي {_t(b['left'])}"), BLUE)
        elif b["maxed"]:
            _text(canvas, (x1 - 44, cy), shape("أقصى مستوى 👑".replace("👑", "")), get_font(44, "bold"), GOLD, "rm")
        else:
            _cost_row(canvas, x1 - 44, cy, b["cost"], have)
            _ico(canvas, "hourglass", x0 + 62, cy, 40)
            _text(canvas, (x0 + 100, cy), shape(_t(b["secs"])), get_font(38, "bold"), MUTED, "lm")
    # شريط السعات
    fy = top + rows * (th + gap) + 6
    _panel(canvas, (X0, fy, X1, fy + 140), 36, 150)
    stats = [("storage", _num(info["storage_cap"]), "سعة المخزن"), ("pop", _num(info["pop_cap"]), "أقصى سكان"),
             ("sword", str(info["army_cap"]), "أقصى جيش"), ("hourglass", f"{info['busy']}/{info['builders']}", "العمال")]
    cw = (X1 - X0) // 4
    for i, (ic, val, lab) in enumerate(stats):
        cx = X1 - cw // 2 - i * cw
        _ico(canvas, ic, cx + 150, fy + 70, 58)
        _text(canvas, (cx + 105, fy + 52), shape(val), get_font(52, "bold"), TEXT, "rm")
        _text(canvas, (cx + 105, fy + 104), shape(lab), get_font(32, "regular"), MUTED, "rm")
    return _png(canvas, (W // 2, H // 2))


# ═════════════════════════════ الجيش ═════════════════════════════
def render_army_card(info: dict) -> bytes:
    """info: base + units[{key,name,n,atk,def,slots,beats,cost}] + used/cap + salary/food + wall/power."""
    th, gap, top = 236, 20, 800
    H = top + len(info["units"]) * (th + gap) + 160 + 100
    canvas, acc = _scaffold(info, "الثكنة والجيش", H)
    d = ImageDraw.Draw(canvas)
    _res_strip(canvas, info)
    # رأس: خانات الجيش + التكاليف
    _panel(canvas, (X0, 580, X1, 780), 40, 165)
    _gold_text(canvas, (X1 - 56, 640), f"{info['used']}/{info['cap']}", get_font(78, "bold"), "rm")
    _text(canvas, (X1 - 56, 724), shape("خانة جيش"), get_font(36, "regular"), MUTED, "rm")
    _bar(canvas, (760, 660, 1600, 706), info["used"] / max(1, info["cap"]), BLUE)
    _ico(canvas, "gold", X0 + 62, 648, 44)
    _text(canvas, (X0 + 100, 648), f"-{_num(info['salary'])}/h", get_font(40, "bold"), RED, "lm")
    _ico(canvas, "food", X0 + 62, 716, 44)
    _text(canvas, (X0 + 100, 716), f"-{_num(info['food'])}/h", get_font(40, "bold"), RED, "lm")
    have = info["res"]
    for i, u in enumerate(info["units"]):
        y0 = top + i * (th + gap)
        y1 = y0 + th
        _panel(canvas, (X0, y0, X1, y1), 36, 170)
        _badge(canvas, _UNIT_ICON.get(u["key"], "sword"), X1 - 100, y0 + 100, 62, acc)
        nm = shape(u["name"])
        _text(canvas, (X1 - 210, y0 + 62), nm, _fit_font(d, nm, 520, 64, "bold"), TEXT, "rm")
        _gold_text(canvas, (X0 + 60, y0 + 62), f"× {u['n']}", get_font(70, "bold"), "lm")
        _text(canvas, (X1 - 210, y0 + 130), shape(f"هجوم {u['atk']} • دفاع {u['def']} • {u['slots']} خانة"), get_font(40, "regular"), MUTED, "rm")
        beats = shape(f"يغلب {u['beats']}") if u["beats"] else shape("بيهدّ السور")
        _text(canvas, (X0 + 60, y0 + 130), beats, get_font(38, "bold"), GREEN, "lm")
        _cost_row(canvas, X1 - 60, y0 + 190, u["cost"], have)
    fy = top + len(info["units"]) * (th + gap) + 4
    _panel(canvas, (X0, fy, X1, fy + 140), 36, 150)
    for i, (ic, val, lab) in enumerate([("shield", f"+{info['wall']:.0f}%", "دفاع السور"), ("sword", _num(info["power"]), "قوتك الكلية")]):
        cx = X1 - 480 - i * 960
        _ico(canvas, ic, cx + 200, fy + 70, 62)
        _text(canvas, (cx + 150, fy + 52), shape(val), get_font(56, "bold"), TEXT, "rm")
        _text(canvas, (cx + 150, fy + 106), shape(lab), get_font(34, "regular"), MUTED, "rm")
    return _png(canvas, (W // 2, H // 2))


# ═════════════════════════════ السوق ═════════════════════════════
_TREND = {"up": ("up", RED, "غالي"), "down": ("down", GREEN, "رخيص"), "flat": ("flat", MUTED, "متوسط")}


def render_market_card(info: dict) -> bytes:
    """info: base + fee_pct + rows[{res,name,trend,buy,sell}]."""
    th, gap, top = 170, 18, 730
    H = top + len(info["rows"]) * (th + gap) + 40 + 100
    canvas, acc = _scaffold(info, "السوق", H)
    d = ImageDraw.Draw(canvas)
    _res_strip(canvas, info)
    _panel(canvas, (X0, 580, X1, 700), 36, 150)
    _text(canvas, (X1 - 50, 640), shape(f"عمولة السوق {info['fee_pct']:.0f}%"), get_font(46, "bold"), GOLD, "rm")
    _text(canvas, (X0 + 50, 640), shape("الأسعار بتتغيّر كل ساعة"), get_font(38, "regular"), MUTED, "lm")
    for i, r in enumerate(info["rows"]):
        y0 = top + i * (th + gap)
        y1 = y0 + th
        cy = (y0 + y1) // 2
        _panel(canvas, (X0, y0, X1, y1), 34, 170)
        _badge(canvas, r["res"], X1 - 84, cy, 48, acc)
        nm = shape(r["name"])
        _text(canvas, (X1 - 160, cy), nm, _fit_font(d, nm, 300, 58, "bold"), TEXT, "rm")
        kind, col, lab = _TREND[r["trend"]]
        _ico(canvas, kind, 1640, cy, 54, col)
        _text(canvas, (1596, cy), shape(lab), get_font(40, "bold"), col, "rm")
        spread = (r["buy"] - r["sell"]) / max(0.01, r["buy"]) * 100
        _text(canvas, (300, cy - 18), shape("الفرق"), get_font(30, "regular"), MUTED, "mm")
        _text(canvas, (300, cy + 22), f"{spread:.0f}%", get_font(44, "bold"), TEXT, "mm")
        for j, (label, val) in enumerate((("شراء", r["buy"]), ("بيع", r["sell"]))):
            bx1 = 1410 - j * 500
            bx0 = bx1 - 460
            _panel(canvas, (bx0, y0 + 24, bx1, y1 - 24), 28, 130, GOLD, 90)
            _text(canvas, (bx1 - 30, y0 + 56), shape(label), get_font(32, "regular"), MUTED, "rm")
            _gold_text(canvas, (bx1 - 30, y0 + 112), f"{val:.2f}", get_font(54, "bold"), "rm")
            _ico(canvas, "gold", bx0 + 52, cy, 52)
    return _png(canvas, (W // 2, H // 2))


# ═════════════════════════════ الضرايب ═════════════════════════════
def render_tax_card(info: dict) -> bytes:
    """info: base + tax/happiness/prod_mult/income/pop."""
    H = 1620
    canvas, acc = _scaffold(info, "الضرايب", H)
    _res_strip(canvas, info)
    hap = info["happiness"]
    hcol = GREEN if hap >= 70 else ((255, 205, 70) if hap >= 40 else RED)
    chips = [("نسبة الضريبة", f"{info['tax']}%", "gold"), ("السعادة", f"{hap}%", "smile"),
             ("مضاعف الإنتاج", f"×{info['prod_mult']:.2f}", "hourglass"), ("دخل الضرايب بالساعة", _num(info["income"]), "gold")]
    for i, (lab, val, ic) in enumerate(chips):
        col, row = i % 2, i // 2
        x1 = X1 - col * 980
        y0 = 580 + row * 214
        _chip(canvas, (x1 - 940, y0, x1, y0 + 190), lab, val, acc, ic)
    # شريط السعادة
    _panel(canvas, (X0, 1034, X1, 1264), 40, 160)
    _text(canvas, (X1 - 56, 1096), shape("مؤشر السعادة"), get_font(48, "bold"), TEXT, "rm")
    _text(canvas, (X0 + 56, 1096), f"{hap}%", get_font(60, "bold"), hcol, "lm")
    _bar(canvas, (X0 + 56, 1170, X1 - 56, 1214), hap / 100, hcol)
    # ملاحظات
    _panel(canvas, (X0, 1296, X1, 1500), 40, 140)
    _text(canvas, (X1 - 56, 1356), shape("ضريبة أعلى = ذهب أكتر، لكن سعادة وإنتاج أقل"), get_font(44, "regular"), TEXT, "rm")
    _text(canvas, (X1 - 56, 1432), shape(f"المعبد بيزوّد السعادة (+4 لكل مستوى) • السكان {_num(info['pop'])} نسمة"), get_font(38, "regular"), MUTED, "rm")
    return _png(canvas, (W // 2, H // 2))


# ═════════════════════════════ البنك ═════════════════════════════
def render_bank_card(info: dict) -> bytes:
    """info: base + wallet_txt/bank_txt/max_txt + bank_frac + lines[(icon, text)]."""
    H = 580 + 370 + 70 * len(info["lines"]) + 90 + 110
    canvas, acc = _scaffold(info, "بنك المملكة", H)
    _res_strip(canvas, info)
    top = 580
    for i, (lab, val, ic) in enumerate((("المحفظة (ذهب المملكة)", info["wallet_txt"], "gold"), ("رصيد البنك", info["bank_txt"], "storage"))):
        x1 = X1 - i * 980
        x0 = x1 - 940
        _panel(canvas, (x0, top, x1, top + 330), 44, 170, GOLD_HI, 150)
        _badge(canvas, ic, x1 - 110, top + 110, 66, acc)
        _text(canvas, (x1 - 210, top + 78), shape(lab), get_font(44, "regular"), MUTED, "rm")
        _gold_text(canvas, (x1 - 210, top + 160), shape(val), get_font(84, "bold"), "rm")
        if i == 1:
            _bar(canvas, (x0 + 50, top + 262, x1 - 50, top + 294), info["bank_frac"], GOLD)
            _text(canvas, (x1 - 50, top + 236), shape(f"الحد الأقصى {info['max_txt']}"), get_font(30, "regular"), MUTED, "rm")
    _panel(canvas, (X0, top + 370, X1, top + 370 + 70 * len(info["lines"]) + 90), 40, 150)
    for i, (ic, txt) in enumerate(info["lines"]):
        y = top + 370 + 70 + i * 70
        _ico(canvas, ic, X1 - 70, y, 48)
        _text(canvas, (X1 - 118, y), shape(txt), get_font(42, "regular"), TEXT, "rm")
    return _png(canvas, (W // 2, H // 2))

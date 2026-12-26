"""كارت المساعدة وأقسامه."""
from __future__ import annotations

import io
import math
import re

from pharaohs.cards.bank import _bglow, _lux_diag_gradient
from pharaohs.config.core import CARD_SUPERSAMPLE
from pharaohs.cards.base import (
    ACCENT_LIGHT,
    LABEL_RGB,
    _fit_font,
    clean_name,
    get_font,
    get_logo,
    shape,
)
from pharaohs.cards.game_glyphs import _game_glyph
from pharaohs.cards.game_scene import _gc_brackets, _gc_hex, _gc_round_mask, _gt
from pharaohs.pil_compat import Image, ImageDraw


# ═════════════════════════════ أمر المساعدة ═════════════════════════════


# ───── صورة الأوامر (البوت بيرسمها لوحده من الأوامر المسجّلة فعلًا) ─────
HELP_COLS = 2                  # عدد أعمدة الصورة


HELP_COL_W = 720


HELP_GAP = 36


HELP_MARGIN = 56


HELP_ROW_H = 84


HELP_HEAD_H = 76


HELP_PAD = 30


HELP_ADMIN_ROOTS = {"admin", "shopadmin", "birthdayadmin"}   # أوامر الإدارة مبتظهرش في الصورة


# أقسام أوامر السلاش (اسم الأمر الكامل). أي أمر جديد مش مذكور هنا بيتحط تلقائي في "أوامر تانية".
HELP_CATEGORIES: list[tuple[str, list[str]]] = [
    ("الرحلة والمهام", ["profile", "level", "missions", "career", "badges", "stages", "leaderboard", "top", "invite", "invites"]),
    ("العملات", ["credits", "daily", "transfer", "transactions", "invest", "portfolio", "rep", "rob"]),
    ("المتجر والخلفيات", ["shop", "buy", "boost", "draw", "inventory", "background", "cardimage"]),
    ("أعياد الميلاد", ["birthday set", "birthday view", "birthday upcoming"]),
]


def _text_right(draw, x_right: float, y: float, text: str, font, fill) -> None:
    box = draw.textbbox((0, 0), text, font=font)
    draw.text((x_right - box[2], y - box[1]), text, font=font, fill=fill)


_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")


def _draw_cmd(draw, x_right: float, y: float, cmd: str, max_w: int) -> None:
    """بيرسم الأمر. اللاتيني (/profile [member]) سطر واحد، واللي فيه عربي (.سلوتس 100) كل كلمة لوحدها من اليمين للشمال عشان الترتيب ميتلخبطش."""
    if not _ARABIC_RE.search(cmd):
        txt = shape(cmd)
        _text_right(draw, x_right, y, txt, _fit_font(draw, txt, max_w, 31, "bold"), ACCENT_LIGHT + (255,))
        return
    tokens = cmd.split()
    for size in (31, 27, 23, 19):
        font = get_font(size, "bold")
        shaped = [shape(t) for t in tokens]
        total = sum(draw.textlength(t, font=font) for t in shaped) + 18 * (len(shaped) - 1)
        if total <= max_w:
            break
    x = x_right
    for i, t in enumerate(shaped):
        w = draw.textlength(t, font=font)
        _text_right(draw, x, y, t, font, ACCENT_LIGHT + (255,) if i == 0 else (236, 220, 255, 255))
        x -= w + 18


_HELP_STYLES = {
    "الرحلة والمهام": ("trophy", (190, 120, 255)),
    "العملات": ("coin", (255, 205, 90)),
    "المتجر والخلفيات": ("shop", (255, 150, 110)),
    "أعياد الميلاد": ("gift", (255, 140, 200)),
    "أوامر تانية": ("chain", (110, 170, 255)),
    "اختصارات الشات": ("trivia", (60, 220, 150)),
    "ألعاب فردية": ("cards", (255, 205, 90)),
    "ألعاب ذكاء فردية": ("bulb", (110, 170, 255)),
    "ألعاب جماعية": ("camel", (60, 220, 150)),
}


_HELP_PALETTE = [(255, 205, 90), (60, 220, 150), (190, 120, 255), (255, 130, 130), (110, 170, 255), (255, 140, 200)]


def _help_wrap(draw, text: str, font, max_w: float, max_lines: int = 3) -> list[str]:
    """بيقسم الوصف على سطور بالعرض المتاح (من غير ما يقطع كلمة) ويرجّع كل سطر متشكّل جاهز للرسم."""
    lines: list[str] = []
    cur = ""
    for w in text.split():
        trial = f"{cur} {w}".strip()
        if cur and draw.textlength(shape(trial), font=font) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip() + "…"
    return [shape(ln) for ln in lines] or [""]


def _help_cmd_runs(draw, cmd: str, max_w: float, size_px: int, k: int):
    """الأمر اللاتيني (/profile [member]) سطر واحد؛ اللي فيه عربي كل كلمة لوحدها من اليمين للشمال."""
    latin = not _ARABIC_RE.search(cmd)
    tokens = [cmd] if latin else cmd.split()
    gap = 10 * k
    font, shaped, widths, total = None, [], [], 0.0
    for sz in range(size_px, 15 * k, -k):
        font = get_font(sz, "bold")
        shaped = [shape(t) for t in tokens]
        widths = [draw.textlength(t, font=font) for t in shaped]
        total = sum(widths) + gap * (len(shaped) - 1)
        if total <= max_w:
            break
    return font, list(zip(shaped, widths)), total, gap


def render_help_card(title: str, subtitle: str, sections: list[tuple[str, list[tuple[str, str]]]], footer: str = "") -> bytes:
    """صورة الأوامر بطابع صالة الألعاب: كروت أقسام بأيقونة ولون، والأمر في كبسولة والوصف تحته (بيلف على سطرين). بترجّع PNG."""
    k = CARD_SUPERSAMPLE
    W0, M, GAP, PAD = 1240, 40, 28, 22
    CW = (W0 - 2 * M - GAP) // 2
    HEAD_H = 84
    PILL_H = 34
    sk = lambda v: int(round(v * k))
    meas = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    dfont = get_font(sk(22), "regular")
    desc_w = sk(CW - 2 * PAD)

    # 1) الكروت (قسم = كارت) + حساب ارتفاعات الصفوف
    def mk(head, icon, col, items):
        return {"head": head, "icon": icon, "col": col, "items": items, "h": HEAD_H + sum(it["h"] for it in items) + PAD}

    cards: list[dict] = []
    for si, (head, rows) in enumerate(sections):
        if not rows:
            continue
        icon, col = _HELP_STYLES.get(head, ("ankh", _HELP_PALETTE[si % len(_HELP_PALETTE)]))
        items = []
        for cmd, desc in rows:
            lines = _help_wrap(meas, clean_name(desc), dfont, desc_w)
            items.append({"cmd": cmd, "lines": lines, "h": 60 + 28 * len(lines)})
        cards.append(mk(head, icon, col, items))

    # 2) توزيع الكروت على العمودين بأقل فرق في الطول (الكارت الأول دايمًا فوق على اليمين).
    #    لو الفرق كبير نقسم أطول قسم لنصين "(تابع)" ونجرّب تاني.
    def best_split(cs):
        n = len(cs)
        if n > 14:   # كتير: توزيع بسيط
            h, mask = [0, 0], 0
            for i, c in enumerate(cs):
                j = 0 if h[0] <= h[1] else 1
                h[j] += c["h"] + 24
                mask |= j << i
            return max(h), mask, h
        best = None
        for mask in range(0, 1 << n, 2):   # البت الأولى صفر = الكارت الأول في العمود الأيمن
            h = [0, 0]
            for i, c in enumerate(cs):
                h[(mask >> i) & 1] += c["h"] + 24
            if best is None or (max(h), mask) < (best[0], best[1]):
                best = (max(h), mask, h)
        return best

    top_h, mask, hs = best_split(cards)
    while len(cards) < 10 and (max(hs) - min(hs)) / max(sum(hs), 1) > 0.12:
        cand = [c for c in cards if len(c["items"]) >= 6]
        if not cand:
            break
        big = max(cand, key=lambda c: c["h"])
        idx = cards.index(big)
        half = math.ceil(len(big["items"]) / 2)
        trial = cards[:idx] + [
            mk(big["head"], big["icon"], big["col"], big["items"][:half]),
            mk(big["head"] + " (تابع)", big["icon"], big["col"], big["items"][half:]),
        ] + cards[idx + 1:]
        t_h, t_mask, t_hs = best_split(trial)
        if t_h >= top_h:
            break
        cards, top_h, mask, hs = trial, t_h, t_mask, t_hs
    col_h = [0, 0]
    for i, c in enumerate(cards):
        ci = (mask >> i) & 1
        c["x"] = W0 - M - CW - ci * (CW + GAP)
        c["y"] = col_h[ci]
        col_h[ci] += c["h"] + 24
    TOP = 262
    FOOT = 96
    H0 = TOP + max(col_h) + FOOT
    W, H = W0 * k, H0 * k

    img = _lux_diag_gradient((W, H), [(0, (9, 2, 18)), (0.5, (26, 6, 46)), (1, (8, 1, 15))]).convert("RGBA")
    img.alpha_composite(_gc_hex(W, H, k, 36, 12))
    img.alpha_composite(_bglow((W, H), (W // 2, 110 * k), 420 * k, (165, 45, 238), 58, 150 * k))
    img.alpha_composite(_bglow((W, H), (W // 2, H - 160 * k), 460 * k, (120, 40, 200), 30, 170 * k))
    dr = ImageDraw.Draw(img)
    for x in range(int(W * 0.08), int(W * 0.92)):
        t = abs((x / W) - 0.5) * 2
        dr.line((x, 0, x, 3 * k), fill=(255, 205, 90, int(255 * (1 - t ** 2.2))), width=1)

    # 3) الأشكال الشفافة كلها في طبقة واحدة (أسرع وأخف على الرامات)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for c in cards:
        x0, y0 = sk(c["x"]), sk(TOP + c["y"])
        x1, y1 = x0 + sk(CW), y0 + sk(c["h"])
        col = c["col"]
        od.rounded_rectangle((x0, y0, x1, y1), radius=sk(26), fill=(255, 255, 255, 11), outline=col + (80,), width=2 * k)
        isz = sk(56)
        ix1, iy0 = x1 - sk(PAD), y0 + sk(14)
        dark = tuple(int(v * 0.28) + 8 for v in col)
        od.rounded_rectangle((ix1 - isz, iy0, ix1, iy0 + isz), radius=sk(16), fill=dark + (255,), outline=col + (210,), width=2 * k)
        od.rounded_rectangle((x0 + sk(PAD), y0 + sk(24), x0 + sk(PAD + 50), y0 + sk(24 + 34)), radius=sk(17),
                             fill=col + (36,), outline=col + (120,), width=k)
        for xx in range(x0 + sk(PAD), x1 - sk(PAD)):
            t = 1 - (xx - (x0 + sk(PAD))) / max(x1 - x0 - sk(2 * PAD), 1)
            od.line((xx, y0 + sk(HEAD_H - 6), xx, y0 + sk(HEAD_H - 6) + k), fill=col + (int(150 * t ** 1.2),), width=1)
        ry = y0 + sk(HEAD_H)
        for i, it in enumerate(c["items"]):
            font, runs, total, gap = _help_cmd_runs(meas, it["cmd"], sk(CW - 2 * PAD - 24), sk(29), k)
            it["font"], it["runs"], it["gap"], it["total"] = font, runs, gap, total
            pr = x1 - sk(PAD)
            od.rounded_rectangle((pr - total - sk(24), ry + sk(10), pr, ry + sk(10 + PILL_H)), radius=sk(11),
                                 fill=(18, 5, 34, 190), outline=col + (95,), width=k)
            if i < len(c["items"]) - 1:
                od.line((x0 + sk(PAD), ry + sk(it["h"]) - k, x1 - sk(PAD), ry + sk(it["h"]) - k), fill=(197, 95, 255, 34), width=k)
            it["ry"] = ry
            ry += sk(it["h"])
    img.alpha_composite(ov)
    del ov, od

    # 4) الهيدر
    dr = ImageDraw.Draw(img)
    try:
        lg = get_logo(112 * k, 1.0)
        img.alpha_composite(lg, ((W0 - M) * k - lg.width, 40 * k))
        tx = (W0 - M) * k - lg.width - 22 * k
    except Exception:
        tx = (W0 - M) * k
    t = shape(clean_name(title) or "-")
    tf = _fit_font(dr, t, tx - M * k, 72 * k, "bold")
    _gt(dr, t, tf, (0, 0, 0, 110), cy=82 * k + 3 * k, right=tx + 2 * k)
    _gt(dr, t, tf, (252, 244, 255, 255), cy=82 * k, right=tx)
    if subtitle:
        st = shape(clean_name(subtitle))
        _gt(dr, st, _fit_font(dr, st, tx - M * k, 28 * k, "regular"), LABEL_RGB + (255,), cy=140 * k, right=tx)
    dr.rounded_rectangle((tx - 110 * k, 170 * k, tx, 176 * k), radius=3 * k, fill=ACCENT_LIGHT + (255,))

    # دليل الرموز (بس لو فيه أوامر ليها بارامترز)
    if any(("<" in cmd or "[" in cmd) for _, rows in sections for cmd, _ in rows):
        lf, gx = get_font(22 * k, "regular"), (W0 - M) * k
        cf = get_font(22 * k, "bold")
        for sym, label in (("<>", "مطلوب"), ("[]", "اختياري")):
            sw = dr.textlength(sym, font=cf)
            lab = shape(label)
            lw = dr.textlength(lab, font=lf)
            dr.rounded_rectangle((gx - sw - 20 * k, 208 * k, gx, 240 * k), radius=10 * k, fill=(18, 5, 34, 255),
                                 outline=ACCENT_LIGHT + (110,), width=k)
            _gt(dr, sym, cf, ACCENT_LIGHT + (255,), cy=224 * k, right=gx - 10 * k)
            _gt(dr, lab, lf, LABEL_RGB + (255,), cy=224 * k, right=gx - sw - 32 * k)
            gx -= sw + lw + 70 * k

    # 5) نصوص الكروت
    for c in cards:
        x0, y0 = sk(c["x"]), sk(TOP + c["y"])
        x1 = x0 + sk(CW)
        col = c["col"]
        isz = sk(56)
        ix1, iy0 = x1 - sk(PAD), y0 + sk(14)
        gp = sk(40)
        img.alpha_composite(_game_glyph(c["icon"], gp), (ix1 - isz + (isz - gp) // 2, iy0 + (isz - gp) // 2))
        ht = shape(clean_name(c["head"]) or "-")
        _gt(dr, ht, _fit_font(dr, ht, sk(CW - 2 * PAD - 56 - 80), 36 * k, "bold"), (252, 246, 255, 255),
            cy=iy0 + isz // 2, right=ix1 - isz - sk(14))
        _gt(dr, shape(str(len(c["items"]))), get_font(sk(22), "bold"), col + (255,), cy=y0 + sk(41), cx=x0 + sk(PAD + 25))
        for it in c["items"]:
            ry = it["ry"]
            x = x1 - sk(PAD) - sk(12)
            for i, (txt, w) in enumerate(it["runs"]):
                _gt(dr, txt, it["font"], col + (255,) if i == 0 else (236, 222, 255, 255), cy=ry + sk(10 + PILL_H / 2), right=x)
                x -= w + it["gap"]
            for j, ln in enumerate(it["lines"]):
                _gt(dr, ln, dfont, (222, 212, 244, 255), cy=ry + sk(64 + 28 * j), right=x1 - sk(PAD))

    # 6) الفوتر
    if footer:
        ft = shape(clean_name(footer))
        ff = _fit_font(dr, ft, (W0 - 160) * k, 24 * k, "regular")
        fw = dr.textlength(ft, font=ff)
        fcy = (H0 - 48) * k
        pw = int(fw + 56 * k)
        dr.rounded_rectangle((W // 2 - pw // 2, fcy - 26 * k, W // 2 + pw // 2, fcy + 26 * k), radius=26 * k,
                             fill=(18, 5, 34, 255), outline=(197, 95, 255, 90), width=k)
        _gt(dr, ft, ff, LABEL_RGB + (255,), cy=fcy, cx=W // 2)

    dr.rounded_rectangle((4 * k, 4 * k, W - 4 * k, H - 4 * k), radius=40 * k, outline=(255, 205, 90, 90), width=2 * k)
    _gc_brackets(img, k, (255, 205, 90), inset=18, length=50, width=4)
    out = img.resize((W0, H0), Image.Resampling.LANCZOS)
    out.putalpha(_gc_round_mask(W0, H0, 40))
    buf = io.BytesIO()
    out.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()


HELP_PAGES = {"cmds": "أوامر السلاش", "chat": "الألعاب واختصارات الشات"}

"""كارت الهدية اليومية وكارت المستوى الأسبوعي."""
from __future__ import annotations

from typing import TYPE_CHECKING

import io

from pharaohs.cards.base import (
    CARD_W,
    FRAMES,
    _ProgressRing,
    _PulseGlow,
    _circle_avatar,
    _diamond,
    _fade_hline,
    _fade_vline,
    _fit_font,
    _grad_text,
    _lerp_color,
    _pct_pill,
    _ratio_text,
    clean_name,
    get_font,
    get_logo,
    get_theme,
    shape,
)
from pharaohs.cards.profile import _lux_over, _lux_under, _theme_hilite
from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.logsetup import log
from pharaohs.pil_compat import Image, ImageDraw
from pharaohs.utils.helpers import weekly_level_xp

if TYPE_CHECKING:
    from pharaohs.cards.base import CardTheme


# ═════════════════════════════ 🎁 كارت الهدية اليومية ═════════════════════════════
GIFT_W, GIFT_H = 1000, 400


def _gift_background(theme: "CardTheme", custom, opacity: float, h: int = GIFT_H, top: int = 50) -> "Image.Image":
    img = _lux_under(theme.key).crop((0, top, CARD_W, top + h))
    if isinstance(custom, Image.Image) or custom:   # 🖼️ نفس خلفية كارت البروفايل لو العضو رافع صورة
        try:
            pic = custom if isinstance(custom, Image.Image) else Image.open(io.BytesIO(custom))   # type: ignore[arg-type]
            pic = pic.convert("RGBA").resize((GIFT_W, h), Image.Resampling.LANCZOS)
            pic.putalpha(pic.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, opacity)))))
            img = Image.alpha_composite(img, pic)
            scrim = int(min(150, 40 + 120 * max(0.0, min(1.0, opacity))))
            img = Image.alpha_composite(img, Image.new("RGBA", (GIFT_W, h), (0, 0, 0, scrim)))
        except Exception:
            log.exception("Custom card image failed to render on the daily card, skipping it")
    return Image.alpha_composite(img, _lux_over(theme.key, GIFT_W, h))


DAILY_H = 460   # كارت الهدية اليومية أطول شوية عشان فيه صف بطاقات


def render_daily_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """كارت الهدية اليومية (PNG): صورة العضو بحلقة، مبلغ الهدية، نقط الاستمرارية، 4 بطاقات، والرصيد.

    d: reward, base, bonus, streak_days, max_days, best_streak, freeze, freeze_max, coins, theme, frame, bg_image, bg_opacity, next_in
    """
    W, H = GIFT_W, DAILY_H
    theme = get_theme(d.get("theme"))
    frame = FRAMES.get(d.get("frame") or "")
    LIGHT, ACCENT, DARK = theme.light, theme.accent, theme.dark
    LABEL = _lerp_color(theme.label, theme.bg_left, 0.22)
    HIL = _theme_hilite(theme)
    white = (255, 255, 255)
    img = _gift_background(theme, d.get("bg_image"), d.get("bg_opacity", 0.35), h=H, top=20)

    # ───── صورة العضو + حلقة كاملة + هالة ─────
    CX, CY, R = 160, 230, 86
    _PulseGlow((CX, CY), 104, frame.glow if frame else ACCENT, 150, 18).paste(img, 0.8)
    ring = _ProgressRing(CX, CY, 89, 99, 1.0, dark=DARK, light=LIGHT, hilite=HIL,
                         track=tuple(int(c * 0.16) for c in ACCENT), rim=frame.ring if frame else LIGHT,
                         outer=frame.outer if frame else None, outer_r=108)
    img.alpha_composite(ring.frame(0, shimmer=False), ring.box)
    img.alpha_composite(_circle_avatar(avatar_bytes, R * 2), (CX - R, CY - R))
    img.alpha_composite(get_logo(56, 1.0, DARK, LIGHT), (900 - 28, 54 - 28))
    # الاسم تحت الصورة
    nm = shape(clean_name(d.get("name") or ""))
    RX0, RX1 = 340, 940
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    tmp = ImageDraw.Draw(img)
    post: list[tuple] = []
    if nm.strip():
        post.append(("text", (CX, CY + 128), nm, _fit_font(tmp, nm, 230, 26), white, "mm"))

    # ───── العنوان + خط الفصل ─────
    post.append(("text", (RX0, 62), shape("الهدية اليومية"), get_font(28, "bold"), LIGHT, "lm"))
    _fade_hline(ov, RX0, RX1, 88, LIGHT, 150, "right")
    _diamond(od, RX0, 89, 5, LIGHT + (240,))

    # ───── مبلغ الهدية ─────
    amount = f"+{d['reward']:,}"
    af = _fit_font(tmp, amount, 380, 96)
    unit = shape(CURRENCY_NAME)
    aw = tmp.textlength(amount, font=af)
    AMT_BASE = 168
    post.append(("amount", amount, af, AMT_BASE))
    post.append(("text", (RX0 + aw + 18, AMT_BASE), unit, get_font(38, "regular"), LIGHT, "ls"))
    base_v, bonus = d.get("base", 0), d.get("bonus", 0)

    # ───── نقط أيام الاستمرارية ─────
    sd, mx = d.get("streak_days", 0), d.get("max_days", 10)
    SY = 226
    post.append(("text", (RX0, SY), shape(f"{sd} يوم متتالي" if sd else "ابدأ سلسلتك"), get_font(20, "bold"), HIL, "lm"))
    for i in range(mx):
        x = RX1 - 8 - (mx - 1 - i) * 26
        if i < sd:
            od.ellipse((x - 6, SY - 6, x + 6, SY + 6), fill=LIGHT + (255,), outline=HIL + (255,), width=2)
        else:
            od.ellipse((x - 6, SY - 6, x + 6, SY + 6), fill=(0, 0, 0, 90), outline=LIGHT + (70,), width=2)
    _fade_hline(ov, RX0, RX1, 262, LIGHT, 90, "right")

    # ───── 4 بطاقات ─────
    cur = CURRENCY_NAME
    tiles = [
        ("الهدية الأساسية", f"+{base_v}", (255, 214, 120)),
        ("مكافأة السلسلة", f"+{bonus}", (255, 150, 90)),
        ("أطول سلسلة", f"{d.get('best_streak', 0)} يوم", (150, 235, 160)),
        ("جليد الاستمرارية", f"{d.get('freeze', 0)}/{d.get('freeze_max', 3)}", (120, 200, 255)),
    ]
    TW, GAP, TY0, TY1 = 138, 16, 278, 350
    for i, (lab, val, col) in enumerate(tiles):
        x1 = RX1 - i * (TW + GAP)
        x0 = x1 - TW
        od.rounded_rectangle((x0, TY0, x1, TY1), radius=14, fill=(0, 0, 0, 70), outline=LIGHT + (70,), width=1)
        od.rounded_rectangle((x1 - 5, TY0 + 12, x1 - 2, TY1 - 12), radius=2, fill=col + (230,))
        ls_ = shape(lab)
        post.append(("text", (x1 - 16, TY0 + 22), ls_, _fit_font(tmp, ls_, TW - 28, 15, "regular"), LABEL, "rm"))
        vs = shape(val) if any("\u0600" <= c <= "\u06ff" for c in val) else val
        post.append(("text", (x1 - 16, TY0 + 50), vs, _fit_font(tmp, vs, TW - 28, 26), white, "rm"))
    _fade_hline(ov, RX0, RX1, 372, LIGHT, 90, "right")

    # ───── الرصيد + الهدية الجاية ─────
    post.append(("text", (RX0, 394), shape("رصيدك الحالي"), get_font(19, "regular"), LABEL, "lm"))
    coins = f"{d['coins']:,}"
    cf = _fit_font(tmp, coins, 360, 40)
    post.append(("text", (RX0, 436), coins, cf, white, "ls"))
    post.append(("text", (RX0 + tmp.textlength(coins, font=cf) + 14, 436), unit, get_font(22, "regular"), LIGHT, "ls"))
    if d.get("next_in"):
        post.append(("text", (RX1, 436), shape(f"الجاية بعد {d['next_in']}"), get_font(19, "regular"), LABEL, "rs"))

    img.alpha_composite(ov)
    for item in post:
        if item[0] == "text":
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
        else:
            _grad_text(img, (RX0, item[3]), item[1], item[2], "ls", white, _lerp_color(white, LIGHT, 0.5))
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()


# ═════════════════════════════ ⚡ كارت المستوى الأسبوعي (مستوي) ═════════════════════════════
LVC_W, LVC_H = 1000, 440


def _level_background(theme: "CardTheme", custom, opacity: float) -> "Image.Image":
    img = _lux_under(theme.key).crop((0, 30, CARD_W, 30 + LVC_H))
    if isinstance(custom, Image.Image) or custom:   # 🖼️ نفس صورة العضو الشفافة بتاعة البروفايل
        try:
            pic = custom if isinstance(custom, Image.Image) else Image.open(io.BytesIO(custom))   # type: ignore[arg-type]
            pic = pic.convert("RGBA").resize((LVC_W, LVC_H), Image.Resampling.LANCZOS)
            pic.putalpha(pic.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, opacity)))))
            img = Image.alpha_composite(img, pic)
            scrim = int(min(150, 40 + 120 * max(0.0, min(1.0, opacity))))
            img = Image.alpha_composite(img, Image.new("RGBA", (LVC_W, LVC_H), (0, 0, 0, scrim)))
        except Exception:
            log.exception("Custom card image failed to render on the level card, skipping it")
    return Image.alpha_composite(img, _lux_over(theme.key, LVC_W, LVC_H))


def render_level_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """كارت المستوى الأسبوعي (PNG) بنفس ثيم كروت السيرفر: رقم المستوى الكبير + صورة العضو بحلقة تقدم + شريط XP + 3 خانات تحت."""
    W, H = LVC_W, LVC_H
    theme = get_theme(d.get("theme"))
    frame = FRAMES.get(d.get("frame") or "")
    LIGHT, ACCENT, DARK = theme.light, theme.accent, theme.dark
    LABEL = _lerp_color(theme.label, theme.bg_left, 0.22)
    HILITE = _theme_hilite(theme)
    white = (255, 255, 255)
    img = _level_background(theme, d.get("bg_image"), d.get("bg_opacity", 0.35))

    lvl, wxp, nxt = d["level"], d["xp_week"], d["next_xp"]
    base = weekly_level_xp(lvl)
    ratio = 1.0 if not nxt else min(max((wxp - base) / max(nxt - base, 1), 0), 1)

    # ───── صورة العضو + حلقة التقدم + كبسولة LVL ─────
    CX, CY, R = 850, 138, 70
    _PulseGlow((CX, CY), 100, frame.glow if frame else ACCENT, 150, 18).paste(img, 0.8)
    ring = _ProgressRing(CX, CY, 73, 84, ratio, dark=DARK, light=LIGHT, hilite=HILITE,
                         track=tuple(int(c * 0.16) for c in ACCENT), rim=frame.ring if frame else LIGHT,
                         outer=frame.outer if frame else None, outer_r=93)
    img.alpha_composite(ring.frame(0, shimmer=False), ring.box)
    img.alpha_composite(_circle_avatar(avatar_bytes, R * 2), (CX - R, CY - R))
    pill = _pct_pill(f"LVL {lvl}", LIGHT)
    img.alpha_composite(pill, (CX - pill.width // 2, CY + 86 - pill.height // 2))

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    tmp = ImageDraw.Draw(img)
    post: list[tuple] = []
    RX = 735   # الحافة اليمين لعمود الاسم

    # ───── الرقم الكبير (شمال) ─────
    num = str(lvl)
    nf = _fit_font(tmp, num, 250, 150)
    post.append(("grad", (190, 138), num, nf, "mm"))
    post.append(("text", (190, 222), shape("المستوى"), get_font(26, "regular"), LABEL, "mm"))
    _fade_vline(ov, 360, 64, 232, LIGHT, 80)

    # ───── العنوان + الاسم + المرحلة ─────
    bx, by = RX, 66     # صاعقة صغيرة قبل العنوان
    od.polygon([(bx - 2, by - 12), (bx - 12, by + 2), (bx - 7, by + 2), (bx - 10, by + 13), (bx + 1, by - 2), (bx - 4, by - 2)],
               fill=LIGHT + (255,))
    post.append(("text", (RX - 20, 74), shape("المستوى الأسبوعي"), get_font(20, "regular"), LABEL, "rs"))
    name = shape(clean_name(d["name"]) or "عضو")
    post.append(("name", (RX, 124), name, _fit_font(tmp, name, 340, 48), "rs"))
    post.append(("text", (RX, 160), shape(f"مرحلة {d['stage_name']}"), get_font(24, "regular"), LIGHT, "rs"))

    # ───── كبسولات: الاستمرارية + الترتيب ─────
    rank_txt = f"#{d['rank']} / {d['total']}" if d.get("rank") else "—"
    xr = RX
    for text in (f"الاستمرارية {d['streak']} يوم", f"الترتيب {rank_txt}"):
        t = shape(text)
        f = get_font(20, "bold")
        w = int(tmp.textlength(t, font=f)) + 34
        od.rounded_rectangle((xr - w, 178, xr, 212), radius=17, fill=(0, 0, 0, 90), outline=LIGHT + (200,), width=2)
        post.append(("text", (xr - w / 2, 196), t, f, white, "mm"))
        xr -= w + 10

    # ───── شريط التقدم ─────
    BX0, BX1, BY = 60, 940, 288
    xp_txt = f"{wxp:,} / {nxt:,} XP" if nxt else f"{wxp:,} XP"
    post.append(("text", (BX0, 266), xp_txt, get_font(21, "bold"), white, "ls"))
    right = shape(f"{_ratio_text(ratio)} نحو المستوى {lvl + 1}") if nxt else shape("وصلت لأعلى مستوى أسبوعي!")
    post.append(("text", (BX1, 266), right, get_font(20, "regular"), LABEL, "rs"))
    od.rounded_rectangle((BX0, BY - 6, BX1, BY + 6), radius=6, fill=tuple(int(c * 0.3) for c in ACCENT) + (255,))
    if ratio > 0:
        od.rounded_rectangle((BX0, BY - 6, max(BX0 + 14, BX0 + (BX1 - BX0) * ratio), BY + 6), radius=6, fill=LIGHT + (255,))

    # ───── 3 خانات تحت: إجمالي الخبرة / الرصيد / التصفير ─────
    cards = [
        ("إجمالي الخبرة", f"{d['xp_total']:,}", LIGHT),
        ("الرصيد", f"{d['coins']:,}", white),
        ("التصفير بعد", d["reset_text"], white),
    ]
    CY0, CY1 = 322, 402
    for i, (label, value, color) in enumerate(cards):
        x1 = 940 - i * 300
        x0 = x1 - 280
        od.rounded_rectangle((x0, CY0, x1, CY1), radius=22, fill=(0, 0, 0, 92), outline=LIGHT + (110,), width=2)
        post.append(("text", (x1 - 20, CY0 + 24), shape(label), get_font(19, "regular"), LABEL, "rm"))
        v = shape(value)
        post.append(("text", (x1 - 20, CY0 + 56), v, _fit_font(tmp, v, 240, 34), color, "rm"))

    img.alpha_composite(ov)
    for item in post:
        kind = item[0]
        if kind == "text":
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
        elif kind == "grad":
            _, xy, text, font, anchor = item
            _grad_text(img, xy, text, font, anchor, white, _lerp_color(white, LIGHT, 0.5))
        elif kind == "name":
            _, xy, text, font, anchor = item
            _grad_text(img, xy, text, font, anchor, white, _lerp_color(white, LIGHT, 0.5))
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()

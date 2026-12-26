"""كارت المهام: بثيم السيرفر (نفس كروت المستوى والبروفايل)، بسيط وفخم: عنوان + عداد كبير + صفين مهام يومية وأسبوعية."""
from __future__ import annotations

import io

from pharaohs.cards.base import (
    CARD_W,
    FRAMES,
    _ProgressRing,
    _PulseGlow,
    _circle_avatar,
    _diamond,
    _fade_hline,
    _fit_font,
    _grad_text,
    _lerp_color,
    _pct_pill,
    clean_name,
    get_font,
    get_theme,
    shape,
)
from pharaohs.cards.profile import _lux_over, _lux_under, _theme_hilite
from pharaohs.logsetup import log
from pharaohs.pil_compat import Image, ImageDraw, ImageOps

MC_W = 1000
HEADER_H = 218
SECTION_H = 52
ROW_H, ROW_GAP = 76, 10
FOOTER_H = 62


def _tall_under(theme_key: str, H: int) -> "Image.Image":
    """خلفية الثيم (1000×500) متمدّدة لأي طول: النص التاني مقلوب عشان الوصلة تبقى ملساء."""
    base = _lux_under(theme_key)
    img = Image.new("RGBA", (MC_W, H))
    y = 0
    flip = False
    while y < H:
        tile = ImageOps.flip(base) if flip else base
        img.paste(tile, (0, y))
        y += base.height
        flip = not flip
    return img


def _background(theme, H: int, custom, opacity: float) -> "Image.Image":
    img = _tall_under(theme.key, H)
    if isinstance(custom, Image.Image) or custom:   # 🖼️ صورة العضو الشفافة زي باقي الكروت
        try:
            pic = custom if isinstance(custom, Image.Image) else Image.open(io.BytesIO(custom))   # type: ignore[arg-type]
            pic = pic.convert("RGBA").resize((MC_W, H), Image.Resampling.LANCZOS)
            pic.putalpha(pic.getchannel("A").point(lambda v: int(v * max(0.0, min(1.0, opacity)))))
            img = Image.alpha_composite(img, pic)
            scrim = int(min(150, 40 + 120 * max(0.0, min(1.0, opacity))))
            img = Image.alpha_composite(img, Image.new("RGBA", (MC_W, H), (0, 0, 0, scrim)))
        except Exception:
            log.exception("Custom card image failed to render on the missions card, skipping it")
    return Image.alpha_composite(img, _lux_over(theme.key, MC_W, H))


def _status_icon(size: int, ratio: float, done: bool, light: tuple, dark: tuple) -> "Image.Image":
    """دايرة صغيرة: علامة صح لو المهمة خلصت، وإلا حلقة بتتملي بنسبة التقدم (مرسومة 4x عشان تطلع ناعمة)."""
    ss = 4
    big = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    w = 5 * ss
    box = (w // 2, w // 2, size * ss - w // 2 - 1, size * ss - w // 2 - 1)
    if done:
        d.ellipse((0, 0, size * ss - 1, size * ss - 1), fill=light + (255,))
        s = size * ss
        d.line([(s * 0.27, s * 0.52), (s * 0.44, s * 0.69), (s * 0.74, s * 0.33)], fill=_lerp_color(dark, (0, 0, 0), 0.55) + (255,), width=int(s * 0.1), joint="curve")
    else:
        d.ellipse(box, outline=tuple(int(c * 0.35) for c in light) + (255,), width=w)
        if ratio > 0:
            d.arc(box, -90, -90 + 360 * min(ratio, 1.0), fill=light + (255,), width=w)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def card_height(daily: int, weekly: int) -> int:
    def section(n: int) -> int:
        return SECTION_H + max(n, 1) * (ROW_H + ROW_GAP)
    return HEADER_H + section(daily) + section(weekly) + FOOTER_H


def render_missions_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """كارت المهام (PNG). d: name, theme, frame, stage_name, daily/weekly = [{text, progress, target, reward, done}],
    daily_reset, weekly_reset (نصوص)، daily_pts, weekly_pts، bg_image, bg_opacity."""
    daily, weekly = d["daily"], d["weekly"]
    W, H = MC_W, card_height(len(daily), len(weekly))
    theme = get_theme(d.get("theme"))
    frame = FRAMES.get(d.get("frame") or "")
    LIGHT, ACCENT, DARK = theme.light, theme.accent, theme.dark
    LABEL = _lerp_color(theme.label, theme.bg_left, 0.22)
    HILITE = _theme_hilite(theme)
    white = (255, 255, 255)
    img = _background(theme, H, d.get("bg_image"), d.get("bg_opacity", 0.35))
    tmp = ImageDraw.Draw(img)

    all_rows = daily + weekly
    total = len(all_rows)
    done_n = sum(1 for r in all_rows if r["done"])
    ratio = (done_n / total) if total else 0.0

    # ───── الهيدر: عداد كبير (شمال) + العنوان والاسم (يمين) + صورة العضو بحلقة التقدم ─────
    CX, CY, R = 850, 118, 66
    _PulseGlow((CX, CY), 96, frame.glow if frame else ACCENT, 150, 18).paste(img, 0.8)
    ring = _ProgressRing(CX, CY, 69, 80, ratio, dark=DARK, light=LIGHT, hilite=HILITE,
                         track=tuple(int(c * 0.16) for c in ACCENT), rim=frame.ring if frame else LIGHT,
                         outer=frame.outer if frame else None, outer_r=89)
    img.alpha_composite(ring.frame(0, shimmer=False), ring.box)
    img.alpha_composite(_circle_avatar(avatar_bytes, R * 2), (CX - R, CY - R))
    pill = _pct_pill(f"{done_n}/{total}", LIGHT)
    img.alpha_composite(pill, (CX - pill.width // 2, CY + 82 - pill.height // 2))

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    post: list[tuple] = []
    RX = 735

    post.append(("grad", (190, 112), f"{done_n}/{total}", _fit_font(tmp, f"{done_n}/{total}", 270, 124), "mm"))
    post.append(("text", (190, 188), shape("مهمة مكتملة"), get_font(26, "regular"), LABEL, "mm"))
    od.line((360, 46, 360, 190), fill=LIGHT + (60,), width=1)

    post.append(("text", (RX, 64), shape("مهامك في الرحلة"), get_font(21, "regular"), LABEL, "rs"))
    name = shape(clean_name(d["name"]) or "عضو")
    post.append(("name", (RX, 118), name, _fit_font(tmp, name, 340, 46), "rs"))
    post.append(("text", (RX, 154), shape(f"مرحلة {d['stage_name']}"), get_font(24, "regular"), LIGHT, "rs"))
    t = shape(f"اليومية {d['daily_pts']} نقطة • الأسبوعية {d['weekly_pts']} نقطة")
    f = get_font(19, "bold")
    pw = int(tmp.textlength(t, font=f)) + 34
    od.rounded_rectangle((RX - pw, 172, RX, 204), radius=16, fill=(0, 0, 0, 90), outline=LIGHT + (200,), width=2)
    post.append(("text", (RX - pw / 2, 188), t, f, white, "mm"))

    # ───── الأقسام ─────
    y = HEADER_H
    for title, rows, reset in (("المهام اليومية", daily, d["daily_reset"]), ("المهام الأسبوعية", weekly, d["weekly_reset"])):
        _diamond(od, 940, y + 20, 6, LIGHT + (255,))
        post.append(("text", (922, y + 20), shape(title), get_font(26, "bold"), white, "rm"))
        post.append(("text", (60, y + 20), shape(f"تتجدد بعد {reset}"), get_font(19, "regular"), LABEL, "lm"))
        _fade_hline(ov, 60, 600, y + 42, LIGHT, 110, "right", 1)
        y += SECTION_H
        if not rows:
            od.rounded_rectangle((60, y, 940, y + ROW_H), radius=22, fill=(0, 0, 0, 70), outline=LIGHT + (60,), width=1)
            post.append(("text", (500, y + ROW_H / 2), shape("مفيش مهام متاحة دلوقتي"), get_font(23, "regular"), LABEL, "mm"))
            y += ROW_H + ROW_GAP
            continue
        for r in rows:
            cy = y + ROW_H // 2
            prog = min(r["progress"] / r["target"], 1.0) if r["target"] else 1.0
            od.rounded_rectangle((60, y, 940, y + ROW_H), radius=22, fill=(0, 0, 0, 92 if not r["done"] else 60),
                                 outline=LIGHT + ((110 if not r["done"] else 170),), width=2)
            icon = _status_icon(44, prog, r["done"], LIGHT, DARK)
            ov.alpha_composite(icon, (918 - icon.width, cy - icon.height // 2))
            txt = shape(clean_name(r["text"]) or "مهمة")
            post.append(("text", (858, cy - 14), txt, _fit_font(tmp, txt, 520, 25, "bold"), white if not r["done"] else _lerp_color(white, LIGHT, 0.45), "rm"))
            bx0, bx1, by = 300, 858, cy + 20
            od.rounded_rectangle((bx0, by - 4, bx1, by + 4), radius=4, fill=tuple(int(c * 0.3) for c in ACCENT) + (255,))
            if prog > 0:   # الشريط بيتملي من اليمين لليسار زي اتجاه العربي
                od.rounded_rectangle((max(bx0, bx1 - (bx1 - bx0) * prog), by - 4, bx1, by + 4), radius=4, fill=LIGHT + (255,))
            post.append(("text", (85, cy - 14), f"+{r['reward']} XP", get_font(25, "bold"), LIGHT, "lm"))
            sub = shape("تمت") if r["done"] else f"{r['progress']} / {r['target']}"
            post.append(("text", (85, cy + 17), sub, get_font(20, "regular"), LABEL, "lm"))
            y += ROW_H + ROW_GAP

    # ───── الفوتر ─────
    _fade_hline(ov, 200, 800, H - FOOTER_H + 14, LIGHT, 90, "bell", 1)
    post.append(("text", (W // 2, H - FOOTER_H + 38), shape("الخبرة بتتحسب أول ما تخلّص المهمة • والمهام بتتجدد تلقائي"), get_font(19, "regular"), LABEL, "mm"))

    img.alpha_composite(ov)
    for item in post:
        kind = item[0]
        if kind == "text":
            _, xy, text, font, fill, anchor = item
            ImageDraw.Draw(img).text(xy, text, font=font, fill=fill, anchor=anchor)
        else:
            _, xy, text, font, anchor = item
            _grad_text(img, xy, text, font, anchor, white, _lerp_color(white, LIGHT, 0.5))
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", compress_level=4)
    return out.getvalue()

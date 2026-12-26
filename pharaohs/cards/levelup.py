"""كارت الترقية (Level Up)."""
from __future__ import annotations

import io
import math
import random

from pharaohs.cards.base import (
    LEVEL_FRAME_MS,
    LEVEL_HOLD_MS,
    _ProgressRing,
    _PulseGlow,
    _background,
    _circle_avatar,
    _fit_font,
    _frames_to_gif,
    _pct_pill,
    _ratio_text,
    _wave,
    clean_name,
    get_font,
    get_logo,
    get_theme,
    shape,
)
from pharaohs.logsetup import log
from pharaohs.pil_compat import Image, ImageChops, ImageDraw, ImageFilter


# ═════════════════════════════ كارت ارتقاء المستوى (صورة فرعونية) ═════════════════════════════
LVL_W, LVL_H = 1000, 400


LVL_SCALE = 2                     # بنرسم بدقة مضاعفة عشان الخط والحواف يطلعوا ناعمين (مش مبكسلين)


GOLD, GOLD_LIGHT, GOLD_DARK = (236, 190, 70), (255, 226, 140), (150, 104, 20)


def _draw_ankh(draw, cx: int, cy: int, s: int, color: tuple) -> None:
    """مفتاح الحياة (عنخ) بالرسم."""
    w = max(3, s // 8)
    draw.ellipse((cx - int(s * 0.27), cy - int(s * 0.92), cx + int(s * 0.27), cy - int(s * 0.22)), outline=color, width=w)
    draw.line((cx, cy - int(s * 0.22), cx, cy + int(s * 0.78)), fill=color, width=w)
    draw.line((cx - int(s * 0.4), cy + int(s * 0.1), cx + int(s * 0.4), cy + int(s * 0.1)), fill=color, width=w)


def _soft_glow(size: tuple[int, int], center: tuple[int, int], radius: int, color: tuple, alpha: int, blur: int) -> "Image.Image":
    layer = Image.new("RGBA", size, color + (0,))
    x, y = center
    ImageDraw.Draw(layer).ellipse((x - radius, y - radius, x + radius, y + radius), fill=color + (alpha,))
    return layer.filter(ImageFilter.GaussianBlur(blur))


class _Rays:
    """أشعة ضوء بتلف ورا الكارت (بتبهت كل ما تبعد عن المركز)."""

    def __init__(self, size: tuple[int, int], center: tuple[int, int], count: int = 14,
                 color: tuple = (255, 226, 150), alpha: int = 46, reach: int = 700) -> None:
        self.size, self.center, self.count, self.color, self.alpha = size, center, count, color, alpha
        g = Image.radial_gradient("L").point([255 - v for v in range(256)]).resize((reach * 2, reach * 2), Image.Resampling.BICUBIC)
        self.fade = Image.new("L", size, 0)
        self.fade.paste(g, (center[0] - reach, center[1] - reach))

    def paste(self, img: "Image.Image", angle: float) -> None:
        W, H = self.size
        big = Image.new("L", (W * 2, H * 2), 0)
        bd = ImageDraw.Draw(big)
        cx, cy, R = self.center[0] * 2, self.center[1] * 2, 1600
        pitch = 360.0 / self.count
        for k in range(self.count):
            bd.pieslice((cx - R, cy - R, cx + R, cy + R), angle + k * pitch, angle + k * pitch + pitch * 0.5, fill=255)
        mask = ImageChops.multiply(big.resize((W, H), Image.Resampling.LANCZOS), self.fade)
        mask = mask.point([int(v * self.alpha / 255) for v in range(256)])
        img.paste(Image.new("RGB", (W, H), self.color), (0, 0), mask)


class _Confetti:
    """قصاصات ملونة بتنزل وتلف حوالين نفسها (زي الاحتفال)."""
    PALETTE = [(255, 95, 140), (40, 220, 180), (255, 200, 70), (240, 240, 245), (80, 200, 255)]

    def __init__(self, size: tuple[int, int], count: int, seed: int) -> None:
        rnd = random.Random(seed)
        self.size = size
        W, H = size
        self.items = [
            (rnd.uniform(0, W), rnd.uniform(0, H + 40), rnd.uniform(4.5, 11.0), rnd.uniform(7, 12), rnd.uniform(4, 6.5),
             rnd.choice(self.PALETTE), rnd.uniform(-28, 28), rnd.uniform(0, 6.28), rnd.uniform(0, 360))
            for _ in range(count)
        ]

    def paste(self, img: "Image.Image", i: int) -> None:
        W, H = self.size
        big = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
        bd = ImageDraw.Draw(big)
        for x0, y0, vy, w, h, col, spin, ph, a0 in self.items:
            y = (y0 + vy * i) % (H + 40) - 20
            x = x0 + 6 * math.sin(i * 0.35 + ph)
            a = math.radians(a0 + spin * i)
            ca, sa = math.cos(a), math.sin(a)
            pts = [((x + dx * ca - dy * sa) * 2, (y + dx * sa + dy * ca) * 2)
                   for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2))]
            bd.polygon(pts, fill=col + (255,))
        img.alpha_composite(big.resize((W, H), Image.Resampling.LANCZOS))


def _levelup_bg(d: dict) -> "Image.Image":
    """خلفية كارت المستوى (1000x400) + هالة الشمس."""
    theme = get_theme(d.get("theme"))
    bg = _background(theme, d.get("bg_image"), d.get("bg_opacity", 0.35)).crop((0, 50, 1000, 450))
    return Image.alpha_composite(bg, _soft_glow((LVL_W, LVL_H), (860, 190), 90, GOLD, 120, 36))


def _levelup_fg(d: dict, level_text: str, solid: int) -> "Image.Image":
    """كل اللي فوق الخلفية (إطار + أهرامات + خرطوش + نصوص + لوجو) مرسوم على لون ثابت (0 أو 255)،
    وبنفصل الشفافية منه بعدين عشان نحط الأشعة المتحركة ورا العناصر دي."""
    S = LVL_SCALE

    def u(v: float) -> int:
        return int(round(v * S))

    W, H = u(LVL_W), u(LVL_H)
    theme = get_theme(d.get("theme"))
    white = (255, 255, 255)
    label = theme.label
    img = Image.new("RGBA", (W, H), (solid, solid, solid, 255))
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)

    od.ellipse((u(826), u(156), u(894), u(224)), fill=GOLD + (255,))                 # قرص الشمس
    od.ellipse((u(836), u(166), u(884), u(214)), fill=GOLD_LIGHT + (255,))
    for apex_x, apex_y, half in ((860, 238, 130), (978, 304, 84)):                    # الأهرامات
        od.polygon([(u(apex_x), u(apex_y)), (u(apex_x + half), H), (u(apex_x - half), H)], fill=(8, 4, 0, 215))
        od.polygon([(u(apex_x), u(apex_y)), (u(apex_x), H), (u(apex_x - half), H)], fill=GOLD_DARK + (95,))
        od.line([(u(apex_x - half), H), (u(apex_x), u(apex_y)), (u(apex_x + half), H)], fill=GOLD + (230,), width=u(2))

    od.rounded_rectangle((u(8), u(8), W - u(8), H - u(8)), radius=u(26), outline=GOLD + (255,), width=u(3))       # الإطار الذهبي
    od.rounded_rectangle((u(18), u(18), W - u(18), H - u(18)), radius=u(20), outline=GOLD_DARK + (210,), width=u(1))
    for px, py in ((34, 34), (LVL_W - 34, 34), (34, LVL_H - 34), (LVL_W - 34, LVL_H - 34)):
        od.polygon([(u(px), u(py - 9)), (u(px + 9), u(py)), (u(px), u(py + 9)), (u(px - 9), u(py))], fill=GOLD + (255,))

    cx, cy, cw, ch = 492, 205, 300, 106                                                # الخرطوش (إطار اسم الفرعون)
    od.rounded_rectangle((u(cx - cw / 2), u(cy - ch / 2), u(cx + cw / 2), u(cy + ch / 2)), radius=u(53), fill=(0, 0, 0, 120), outline=GOLD + (255,), width=u(5))
    od.rounded_rectangle((u(cx - cw / 2 + 8), u(cy - ch / 2 + 8), u(cx + cw / 2 - 8), u(cy + ch / 2 - 8)), radius=u(45), outline=GOLD_DARK + (220,), width=u(1))
    od.line((u(cx + cw / 2 + 16), u(cy - 34), u(cx + cw / 2 + 16), u(cy + 34)), fill=GOLD + (255,), width=u(6))
    img = Image.alpha_composite(img, ov)
    draw = ImageDraw.Draw(img)

    xp, next_xp = d["xp"], d.get("next_xp")
    bx0, bx1 = 282, 702

    logo = get_logo(u(92), 1.0, theme.dark, theme.light)
    img.paste(logo, (u(905) - u(46), u(78) - u(46)), logo)
    draw = ImageDraw.Draw(img)

    title = shape("ارتقاء المستوى")
    title_font = get_font(u(28), "bold")
    draw.text((u(cx), u(54)), title, font=title_font, fill=GOLD_LIGHT, anchor="mm")
    half_w = int(draw.textlength(title, font=title_font) / 2)
    _draw_ankh(draw, u(cx) - half_w - u(34), u(56), u(30), GOLD)
    _draw_ankh(draw, u(cx) + half_w + u(34), u(56), u(30), GOLD)

    who = shape("مبروك يا " + (clean_name(d.get("name", "")) or "فرعون"))
    draw.text((u(cx), u(120)), who, font=_fit_font(draw, who, u(450), u(50)), fill=white, anchor="mm")

    # الرقم + كلمة "المستوى" كمجموعة واحدة متوسّطة جوه الخرطوش وعلى نفس خط القاعدة
    num_font = _fit_font(draw, level_text, u(96), u(80))
    lbl = shape("المستوى")
    lbl_font = get_font(u(30), "bold")
    num_w, lbl_w, gap = draw.textlength(level_text, font=num_font), draw.textlength(lbl, font=lbl_font), u(26)
    start_x = u(cx) - (num_w + gap + lbl_w) / 2
    base_y = u(cy) + u(27)
    draw.text((start_x, base_y), level_text, font=num_font, fill=GOLD_LIGHT, anchor="ls")
    draw.text((start_x + num_w + gap, base_y - u(17)), lbl, font=lbl_font, fill=white, anchor="ls")

    if next_xp:
        draw.text((u(bx0), u(318)), f"{xp:,} / {next_xp:,} XP", font=get_font(u(22), "bold"), fill=white, anchor="ls")
    else:
        draw.text((u(bx0), u(318)), shape("أعلى مستوى!"), font=get_font(u(22), "bold"), fill=GOLD_LIGHT, anchor="ls")
    if d.get("rank"):
        draw.text((u(bx1), u(318)), shape(f"الترتيب #{d['rank']}"), font=get_font(u(22), "regular"), fill=label, anchor="rs")
    draw.text((u(cx), u(366)), shape("المستوى بيتصفّر كل جمعة"), font=get_font(u(18), "regular"), fill=label, anchor="mm")
    return img.resize((LVL_W, LVL_H), Image.Resampling.LANCZOS).convert("RGB")


class _LevelFx:
    """أنميشن ارتقاء المستوى: الحلقة بتتملي لـ 100% والرقم بيتغيّر، وأشعة بتلف، وقصاصات بتنزل، وآخر فريم بيثبت."""
    CX, CY, R_AV = 140, 200, 88
    FILL_FRAMES, TOTAL_FRAMES = 14, 20

    def __init__(self, d: dict, avatar_bytes: bytes | None) -> None:
        self.level = int(d["level"])
        self.bg = _levelup_bg(d)
        self.old_txt, self.new_txt = str(max(self.level - 1, 0)), str(self.level)
        self.layers = {}
        for txt in {self.old_txt, self.new_txt}:    # نفس الرسم على أسود وعلى أبيض => نفصل الشفافية منهم
            self.layers[txt] = (_levelup_fg(d, txt, 0), _levelup_fg(d, txt, 255))
        self.rays = _Rays((LVL_W, LVL_H), (492, 205))
        self.confetti = _Confetti((LVL_W, LVL_H), 55, self.level)
        self.av_glow = _PulseGlow((self.CX, self.CY), 112, GOLD, 150, 22)
        self.sun_glow = _PulseGlow((860, 190), 80, GOLD, 90, 30)
        self.flash = _PulseGlow((492, 205), 190, GOLD_LIGHT, 130, 40)
        self.avatar = _circle_avatar(avatar_bytes, self.R_AV * 2)

    @property
    def total(self) -> int:
        return self.TOTAL_FRAMES

    def frame(self, i: int) -> "Image.Image":
        f = self.FILL_FRAMES
        flipped = i >= f
        t = min(i / (f - 1), 1.0)
        ratio = 1 - (1 - t) ** 3                                    # بتتملي بسرعة وتهدّي في الآخر
        bg = self.bg.copy().convert("RGB")
        self.rays.paste(bg, i * 3.5)
        p0, p1 = self.layers[self.new_txt if flipped else self.old_txt]
        out = ImageChops.add(p0, ImageChops.multiply(bg, ImageChops.subtract(p1, p0))).convert("RGBA")
        self.av_glow.paste(out, 0.40 + 0.60 * _wave(i / self.TOTAL_FRAMES))
        self.sun_glow.paste(out, 0.30 + 0.70 * _wave(i / self.TOTAL_FRAMES, 0.5))
        if flipped and i - f < 5:                                   # وهج لحظة الارتقاء
            self.flash.paste(out, 1 - (i - f) / 5)
        ring = _ProgressRing(self.CX, self.CY, 91, 103, ratio, dark=GOLD_DARK, light=GOLD_LIGHT,
                             hilite=(255, 246, 214), track=(38, 26, 6), rim=GOLD)
        out.alpha_composite(ring.frame(0.0, shimmer=False), ring.box)
        out.alpha_composite(self.avatar, (self.CX - self.R_AV, self.CY - self.R_AV))
        pill = _pct_pill(_ratio_text(ratio), GOLD)
        out.alpha_composite(pill, (self.CX - pill.width // 2, self.CY + 97 - pill.height // 2))
        self.confetti.paste(out, i)
        return out.convert("RGB")


def render_levelup_card(d: dict, avatar_bytes: bytes | None) -> tuple[bytes, str]:
    """كارت ارتقاء المستوى المتحرك (GIF): الحلقة بتتملي لـ 100% والرقم بيتغيّر، مع أشعة بتلف وقصاصات بتنزل،
    وآخر فريم بيثبت لحظات. لو الرسم المتحرك فشل بيرجع PNG ثابت. بترجع (البايتات, الامتداد)."""
    fx = _LevelFx(d, avatar_bytes)
    try:
        frames = [fx.frame(i) for i in range(fx.total)]
        durs = [LEVEL_FRAME_MS] * (fx.total - 1) + [LEVEL_HOLD_MS]
        return _frames_to_gif(frames, durs), "gif"
    except Exception:
        log.exception("Animated level-up card failed, falling back to a still image")
    out = io.BytesIO()
    fx.frame(fx.total - 1).save(out, format="PNG", compress_level=4)
    return out.getvalue(), "png"

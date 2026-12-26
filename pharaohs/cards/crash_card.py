"""كارت لعبة الصاروخ (Crash)."""
from __future__ import annotations

import io
import math
import random
from functools import lru_cache

from pharaohs.cards.bank import _bglow, _fit_cairo, _lux_diag_gradient, get_cairo
from pharaohs.config.core import CARD_SUPERSAMPLE
from pharaohs.cards.base import clean_name, shape
from pharaohs.cards.game_glyphs import _a, _draw_rocket, _game_glyph, _gp_c, _gp_layer, _gp_poly, _gp_rot
from pharaohs.cards.game_scene import _fmt_coins, _gb_stars, _gc_round_mask, _gt, _sh, _signed
from pharaohs.cards.podium import _ring_avatar
from pharaohs.config.games import CRASH_GROWTH, CRASH_NAME
from pharaohs.pil_compat import Image, ImageChops, ImageDraw, ImageFilter


# ═════════════════════════════ 🚀 الصاروخ: شريط الطيران + كارت النتيجة بالمنحنى ═════════════════════════════
CRASH_CARD_W, CRASH_CARD_H = 1000, 520


def _gc_runs(d, x_right: float, cy: float, tokens: list[str], font, fills: list[tuple], gap: float) -> float:
    """بيرسم كلمات من اليمين للشمال (كل كلمة لوحدها) عشان العربي والأرقام والرموز ميتلخبطوش. بيرجّع العرض الكلي."""
    x = x_right
    for i, t in enumerate(tokens):
        w = _gt(d, _sh(t), font, fills[min(i, len(fills) - 1)], cy=cy, right=x)
        x -= w + gap
    return x_right - x - gap


def _gc_runs_w(d, tokens: list[str], font, gap: float) -> float:
    return sum(d.textlength(_sh(t), font=font) for t in tokens) + gap * (len(tokens) - 1)


# ───────── خامات الخلفية: سديم + دخان + زجاج ─────────
def _gc_hex_c(W: int, H: int, k: int, color: tuple, r: float = 34, alpha: int = 14) -> "Image.Image":
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    r *= k
    dx, dy = r * math.sqrt(3), r * 1.5
    row, y = 0, -r
    while y < H + r:
        x = -dx + (dx / 2 if row % 2 else 0)
        while x < W + dx:
            pts = [(x + r * math.cos(math.radians(60 * i - 30)), y + r * math.sin(math.radians(60 * i - 30))) for i in range(6)]
            od.line(pts + [pts[0]], fill=tuple(color) + (alpha,), width=max(1, k))
            x += dx
        y += dy
        row += 1
    return ov


def _gc_noise(W: int, H: int, seed: int) -> "Image.Image":
    """ضوضاء ناعمة متعددة الطبقات (بتتحول لسحب سديم)."""
    rnd = random.Random(seed)
    acc, tot = None, 0.0
    for w, h, wt in ((9, 5, .50), (18, 10, .28), (36, 20, .14), (72, 40, .08)):
        n = Image.frombytes("L", (w, h), bytes(rnd.getrandbits(8) for _ in range(w * h))).resize((W, H), Image.Resampling.BICUBIC)
        tot += wt
        acc = n if acc is None else Image.blend(acc, n, wt / tot)
    return acc


def _gc_cloud(img: "Image.Image", seed: int, color: tuple, cx: float, cy: float, rad: float, strength: float) -> None:
    W, H = img.size
    n = _gc_noise(W, H, seed).point(lambda v: max(0, min(255, int((v - 105) * 3.0))))
    rd = max(2, int(rad))
    pos = Image.radial_gradient("L").resize((2 * rd, 2 * rd), Image.Resampling.BICUBIC).point(lambda v: max(0, 255 - int(v * 1.41)))
    full = Image.new("L", (W, H), 0)
    full.paste(pos, (int(cx - rd), int(cy - rd)))
    layer = Image.new("RGBA", (W, H), tuple(color) + (0,))
    layer.putalpha(ImageChops.multiply(n, full).point(lambda v: int(v * strength)))
    img.alpha_composite(layer)


def _gc_glass(img: "Image.Image", box: tuple, radius: int, edge: tuple, k: int, tint: tuple = (2, 16, 16, 110), blur: float = 6) -> None:
    """لوحة زجاجية: الخلفية اللي وراها بتتغبّش وبتتعتّم شوية + لمعة فوق + حدود ملوّنة."""
    x0, y0, x1, y1 = box
    reg = img.crop(box).filter(ImageFilter.GaussianBlur(blur * k))
    reg.alpha_composite(Image.new("RGBA", reg.size, tint))
    hl = Image.new("RGBA", reg.size, (255, 255, 255, 0))
    hl.putalpha(Image.linear_gradient("L").resize(reg.size).point(lambda v: int((255 - v) * 0.10)))
    reg.alpha_composite(hl)
    m = Image.new("L", (reg.width * 2, reg.height * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, m.width - 1, m.height - 1), radius=radius * 2, fill=255)
    img.paste(reg, (x0, y0), m.resize(reg.size, Image.Resampling.LANCZOS))
    ov = Image.new("RGBA", reg.size, (0, 0, 0, 0))
    ImageDraw.Draw(ov).rounded_rectangle((0, 0, reg.width - 1, reg.height - 1), radius=radius, outline=tuple(edge) + (110,), width=2 * k)
    img.alpha_composite(ov, (x0, y0))


def _gc_grad_text(img: "Image.Image", text: str, font, right: float, cy: float, top: tuple, bottom: tuple,
                  glow: tuple | None = None, glow_r: float = 0) -> None:
    """نص بتدرج لون (فوق→تحت) وهالة ملوّنة."""
    dd = ImageDraw.Draw(img)
    b = dd.textbbox((0, 0), text, font=font)
    w, h = b[2] - b[0], b[3] - b[1]
    pad = int(font.size * 0.45)
    x0, y0 = int(right - w - pad), int(cy - h / 2 - pad)
    mask = Image.new("L", (w + 2 * pad + 2, h + 2 * pad + 2), 0)
    ImageDraw.Draw(mask).text((pad - b[0], pad - b[1]), text, font=font, fill=255)
    if glow:
        g = Image.new("RGBA", mask.size, tuple(glow) + (0,))
        g.putalpha(mask.filter(ImageFilter.GaussianBlur(glow_r)).point(lambda v: int(v * 0.9)))
        img.alpha_composite(g, (x0, y0))
    grad = Image.linear_gradient("L").resize(mask.size)
    fill = Image.composite(Image.new("RGBA", mask.size, tuple(bottom) + (255,)), Image.new("RGBA", mask.size, tuple(top) + (255,)), grad)
    img.paste(fill, (x0, y0), mask)


@lru_cache(maxsize=8)
def _rocket_big(px: int) -> "Image.Image":
    """صاروخ مفصّل (راسه لفوق): جسم بتظليل، مقدمة وزعانف حمرا، شباك أزرق، ولهب برتقالي."""
    S = px * 4
    u = S / 100
    L = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(L)
    _gp_poly(d, u, [(39, 68), (61, 68), (50, 100)], _a((255, 120, 30)))
    _gp_poly(d, u, [(43, 68), (57, 68), (50, 91)], _a((255, 208, 90)))
    _gp_poly(d, u, [(46, 68), (54, 68), (50, 82)], _a((255, 250, 214)))
    _gp_poly(d, u, [(36, 48), (12, 77), (39, 68)], _a((226, 52, 72)))
    _gp_poly(d, u, [(64, 48), (88, 77), (61, 68)], _a((226, 52, 72)))
    _gp_poly(d, u, [(36, 56), (21, 73), (39, 66)], _a((150, 24, 46)))
    _gp_poly(d, u, [(64, 56), (79, 73), (61, 66)], _a((150, 24, 46)))
    body = [(50, 1), (64, 20), (67, 56), (59, 72), (41, 72), (33, 56), (36, 20)]
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).polygon([(x * u, y * u) for x, y in body], fill=255)
    shade = Image.new("RGBA", (S, S), _a((246, 248, 255)))
    sd = ImageDraw.Draw(shade)
    sd.rectangle((0, 0, int(42 * u), S), fill=_a((204, 212, 236)))
    sd.rectangle((int(58 * u), 0, S, S), fill=_a((166, 178, 214)))
    sd.rectangle((0, int(58 * u), S, int(65 * u)), fill=_a((226, 52, 72)))
    L.paste(shade, (0, 0), m)
    mn = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mn).polygon([(50 * u, 1 * u), (64 * u, 20 * u), (36 * u, 20 * u)], fill=255)
    L.paste(Image.new("RGBA", (S, S), _a((226, 52, 72))), (0, 0), mn)
    d = ImageDraw.Draw(L)
    _gp_poly(d, u, [(50, 3), (55, 11), (46, 11)], _a((255, 130, 140)))
    _gp_c(d, u, 50, 38, 10, _a((54, 66, 112)))
    _gp_c(d, u, 50, 38, 7.4, _a((88, 178, 255)))
    _gp_c(d, u, 47.4, 35.4, 2.6, _a((226, 246, 255)))
    return L.resize((px, px), Image.Resampling.LANCZOS)


def _crash_burst(img: "Image.Image", cx: float, cy: float, R: float, k: int, seed: int) -> None:
    """انفجار: دخان + حلقة صدمة + نجمة برتقالي/أصفر + شرارات وشظايا + هالة."""
    W, H = img.size
    rnd = random.Random(seed)
    L = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(L)
    for dx, dy, r in ((-0.9, 0.5, 0.6), (0.8, 0.7, 0.55), (0.1, -1.0, 0.55), (1.1, -0.2, 0.46), (-0.3, 1.0, 0.5)):
        d.ellipse((cx + dx * R - r * R, cy + dy * R - r * R, cx + dx * R + r * R, cy + dy * R + r * R), fill=(58, 44, 72, 120))
    d.ellipse((cx - R * 1.6, cy - R * 1.6, cx + R * 1.6, cy + R * 1.6), outline=(255, 150, 70, 150), width=max(2, int(R * 0.08)))
    for _ in range(18):
        a, r0, r1 = rnd.uniform(0, 2 * math.pi), R * rnd.uniform(1.1, 1.4), R * rnd.uniform(1.6, 2.1)
        d.line((cx + r0 * math.cos(a), cy + r0 * math.sin(a), cx + r1 * math.cos(a), cy + r1 * math.sin(a)),
               fill=(255, 196, 90, 220), width=max(2, int(R * 0.07)))
    n = 14
    pts = []
    for i in range(n * 2):
        a = math.pi * i / n + rnd.uniform(-0.05, 0.05)
        r = R * (rnd.uniform(0.95, 1.2) if i % 2 == 0 else 0.5)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    d.polygon(pts, fill=(255, 92, 36, 255))
    d.polygon([(cx + (x - cx) * 0.66, cy + (y - cy) * 0.66) for x, y in pts], fill=(255, 190, 66, 255))
    d.ellipse((cx - R * 0.32, cy - R * 0.32, cx + R * 0.32, cy + R * 0.32), fill=(255, 248, 214, 255))
    for _ in range(10):
        a, r, s = rnd.uniform(0, 2 * math.pi), R * rnd.uniform(1.3, 2.0), R * rnd.uniform(0.07, 0.16)
        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
        d.polygon([(x, y - s), (x + s, y + s), (x - s, y + s)], fill=rnd.choice([(255, 120, 60, 255), (255, 210, 90, 255), (255, 80, 80, 255)]))
    glow = L.filter(ImageFilter.GaussianBlur(R * 0.5))
    glow.putalpha(glow.getchannel("A").point(lambda v: int(v * 0.85)))
    img.alpha_composite(glow)
    img.alpha_composite(L)


def _gc_plume(img: "Image.Image", k: int, win: bool) -> None:
    """صاروخ كبير باهت + أثر دخان ولهب ورا لوحة المعلومات (زي الخلفية الفخمة في المرجع)."""
    W, H = img.size
    sk = lambda v: int(round(v * k))
    lerp = lambda a, b, t: tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    L = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(L)
    tail, dv = (sk(838), sk(262)), (-0.6, 0.8)
    for i in range(48):
        t = i / 47
        cx, cy, r = tail[0] + dv[0] * t * sk(360), tail[1] + dv[1] * t * sk(360), sk(24 + 66 * t)
        c = lerp((255, 214, 96), (30, 200, 150), t) if win else lerp((255, 176, 64), (190, 30, 64), t)
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=c + (int(235 * (1 - t) ** 1.25),))
    img.alpha_composite(L.filter(ImageFilter.GaussianBlur(sk(15))))
    S = sk(330)
    dark = {"red": (24, 112, 96) if win else (130, 34, 52), "white": (44, 150, 128) if win else (176, 56, 76),
            "blue": (16, 80, 76) if win else (90, 22, 44), "gold_l": (130, 210, 160) if win else (240, 130, 90)}
    lay, dd = _gp_layer(S)
    _draw_rocket(dd, S / 100, dark)
    tmp = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    _gp_rot(tmp, lay, S, -26)
    tmp.putalpha(tmp.getchannel("A").point(lambda v: int(v * 0.8)))
    img.alpha_composite(tmp, (sk(846) - S // 2, sk(176) - S // 2))


def render_crash_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """كارت نتيجة الصاروخ: هيدر نضيف + لوحتين زجاجيتين بنفس الارتفاع (المنحنى | النتيجة) + شريط النتيجة + تلميح صغير.
    d: cashed (مضاعف السحب أو None لو انفجر)، crash، auto?، bet، payout، balance، name، seed."""
    k = CARD_SUPERSAMPLE
    W0, H0 = CRASH_CARD_W, CRASH_CARD_H
    W, H = W0 * k, H0 * k
    sk = lambda v: int(round(v * k))
    lerp = lambda a, b, t: tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    seed = int(d.get("seed", 1))
    cashed, crash = d.get("cashed"), float(d["crash"])
    win = cashed is not None
    final = float(cashed) if win else crash
    col = (72, 240, 172) if win else (255, 98, 112)
    col_hi, col_lo = ((190, 255, 224), (28, 196, 128)) if win else ((255, 206, 206), (236, 60, 84))
    labc = (178, 226, 206) if win else (236, 190, 196)
    gold = (255, 214, 90, 255)
    bet, payout = int(d.get("bet", 0)), int(d.get("payout", 0))
    net = payout - bet

    # ───── الخلفية: تدرج داكن + سديم هادي + نجوم قليلة + شبكة سداسيات خفيفة ─────
    bg = [(0, (3, 17, 17)), (0.55, (2, 26, 26)), (1, (2, 9, 11))] if win else [(0, (24, 4, 10)), (0.55, (36, 6, 16)), (1, (11, 3, 7))]
    img = _lux_diag_gradient((W, H), bg).convert("RGBA")
    clouds = ([((30, 200, 150), .42, .50, .46, .50), ((255, 176, 64), .10, .90, .30, .30), ((40, 120, 255), .80, .20, .28, .22)] if win
              else [((220, 40, 70), .42, .50, .46, .50), ((255, 130, 40), .10, .90, .30, .30), ((140, 40, 210), .80, .20, .28, .24)])
    for i, (c, fx, fy, fr, st) in enumerate(clouds):
        _gc_cloud(img, seed * 7 + 11 * (i + 1), c, W * fx, H * fy, W * fr, st)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _gb_stars(ImageDraw.Draw(layer), W, H, 80, 7 + seed % 5, (255, 255, 255), 1.6, k, 0.9)
    img.alpha_composite(layer)
    img.alpha_composite(_gc_hex_c(W, H, k, col, 34, 8))

    # ───── اللوحتين الزجاجيتين (نفس الارتفاع، هوامش 36 وفاصل 20) ─────
    CX0, CX1 = 36, 628
    PX0, PX1 = 648, 964
    CY0, CY1 = 116, 398
    _gc_glass(img, (sk(CX0), sk(CY0), sk(CX1), sk(CY1)), sk(26), col, k)
    _gc_glass(img, (sk(PX0), sk(CY0), sk(PX1), sk(CY1)), sk(26), col, k)

    # ───── مقياس المنحنى (الأفقي = الوقت، الرأسي = المضاعف) ─────
    ix0, ix1, iy0, iy1 = CX0 + 64, CX1 - 28, CY0 + 44, CY1 - 36
    g = CRASH_GROWTH
    show_crash = win and final < crash <= final * 2.6
    ymax = max(final, crash if show_crash else final, 1.25) * 1.12
    t_end = max(math.log(max(final, 1.0001)) / math.log(g), 0.8)
    X = lambda t: sk(ix0 + (ix1 - ix0 - 62) * t / t_end)
    Y = lambda m: sk(iy1 - (iy1 - iy0) * (m - 1.0) / (ymax - 1.0))
    pxy = lambda m: (iy1 - iy0) * (m - 1.0) / (ymax - 1.0)          # المسافة بالبكسل فوق خط ×1
    ticks: list[float] = []
    for t in (1.5, 2, 3, 5, 10, 20, 30, 50):                         # علامات قليلة ومتباعدة (مفيش تلاصق)
        if not (1.0 < t < ymax * 0.97) or pxy(t) < 40:
            continue
        if ticks and pxy(t) - pxy(ticks[-1]) < 42:
            continue
        if show_crash and abs(pxy(t) - pxy(crash)) < 34:
            continue
        ticks.append(t)
    ticks = ticks[:3]
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for tkv in ticks + [1.0]:
        od.line((sk(ix0), Y(tkv), sk(ix1), Y(tkv)), fill=col + (80 if tkv == 1.0 else 30,), width=k)
    if show_crash:   # خط الانفجار المنقّط (كان فين الصاروخ هينفجر لو كمّل)
        yy, xx = Y(crash), sk(ix0)
        while xx < sk(ix1):
            od.line((xx, yy, xx + sk(9), yy), fill=(255, 130, 96, 190), width=2 * k)
            xx += sk(17)
    img.alpha_composite(ov)

    # ───── المنحنى + المنطقة اللي تحته ─────
    N = 100
    pts = []
    for i in range(N + 1):
        t = t_end * i / N
        pts.append((X(t), Y(min(g ** t, final if i == N else 1e9))))
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).polygon(pts + [(pts[-1][0], sk(iy1)), (pts[0][0], sk(iy1))], fill=255)
    vg = Image.linear_gradient("L").resize((W, sk(iy1 - iy0 + 20))).point(lambda v: 90 + (255 - v) * 165 // 255)
    fade = Image.new("L", (W, H), 0)
    fade.paste(vg, (0, sk(iy0 - 20)))
    area = Image.new("RGBA", (W, H), col + (0,))
    area.putalpha(ImageChops.multiply(mask, fade).point(lambda v: int(v * 0.28)))
    img.alpha_composite(area.filter(ImageFilter.GaussianBlur(sk(9))))
    lw = sk(5)
    lm = Image.new("L", (W * 2, H * 2), 0)          # الخط على ماسك بدقة 2x (حواف ناعمة) وبعدين بيتلوّن بتدرج أفقي
    ImageDraw.Draw(lm).line([(x * 2, y * 2) for x, y in pts], fill=255, width=lw * 2, joint="curve")
    for x, y in (pts[0], pts[-1]):
        ImageDraw.Draw(lm).ellipse(((x - lw / 2) * 2, (y - lw / 2) * 2, (x + lw / 2) * 2, (y + lw / 2) * 2), fill=255)
    lm = lm.resize((W, H), Image.Resampling.LANCZOS)
    x_a, x_b = pts[0][0], max(pts[-1][0], pts[0][0] + 1)
    hg = Image.linear_gradient("L").rotate(90).resize((int(x_b - x_a), 8))
    hg = hg.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    gfull = Image.new("L", (W, H), 0)
    gfull.paste(hg.resize((int(x_b - x_a), H)), (int(x_a), 0))
    gfull = gfull.point(lambda v: int(((v / 255) ** 1.4) * 255))
    ln = Image.composite(Image.new("RGBA", (W, H), col_hi + (255,)), Image.new("RGBA", (W, H), col_lo + (255,)), gfull)
    ln.putalpha(lm)
    glow = ln.filter(ImageFilter.GaussianBlur(sk(9)))
    glow.putalpha(glow.getchannel("A").point(lambda v: int(v * 0.8)))
    img.alpha_composite(glow)
    img.alpha_composite(ln)

    # ───── الصاروخ (لو سحب) أو الانفجار (لو فات) ─────
    ex, ey = pts[-1]
    (ax, ay), (bx, by) = pts[-4], pts[-1]
    ang = math.degrees(math.atan2(-(by - ay), bx - ax)) if (bx, by) != (ax, ay) else 45.0
    if win:
        gsz = sk(88)
        rk = _rocket_big(gsz).rotate(ang - 90, resample=Image.Resampling.BICUBIC, expand=True)
        off = gsz * 0.32
        px, py = ex + off * math.cos(math.radians(ang)), ey - off * math.sin(math.radians(ang))
        img.alpha_composite(_bglow((W, H), (int(px), int(py)), sk(66), (255, 170, 70), 60, sk(28)))
        img.alpha_composite(rk, (int(px - rk.width / 2), int(py - rk.height / 2)))
    else:
        _crash_burst(img, ex, ey, sk(30), k, seed)
    dr = ImageDraw.Draw(img)
    dr.ellipse((sk(ix0) - sk(6), Y(1.0) - sk(6), sk(ix0) + sk(6), Y(1.0) + sk(6)), fill=(255, 255, 255, 255), outline=col + (255,), width=2 * k)

    # تسميات المحور الرأسي + تسمية خط الانفجار
    af = get_cairo(sk(16), "regular")
    for tkv in ticks + [1.0]:
        _gt(dr, f"×{tkv:g}", af, labc + (225,), cy=Y(tkv), right=sk(ix0 - 12))
    if show_crash:
        cf = get_cairo(sk(18), "bold")
        toks = ["انفجر", "عند", f"×{crash:.2f}"]
        _gc_runs(dr, sk(ix0 + 12) + _gc_runs_w(dr, toks, cf, sk(7)), Y(crash) - sk(15), toks, cf, [(255, 160, 130, 255)], sk(7))

    # ───── الهيدر: أفاتار + العنوان + اسم اللاعب (يمين) | شارة الرهان (شمال) ─────
    acx, acy = sk(924), sk(60)
    img.alpha_composite(_bglow((W, H), (acx, acy), sk(66), col, 90, sk(28)))
    av = _ring_avatar(avatar_bytes, sk(72), col, sk(4))
    img.alpha_composite(av, (acx - av.width // 2, acy - av.height // 2))
    dr = ImageDraw.Draw(img)
    tr = sk(924 - 36 - 16)
    tt = shape("الصاروخ")
    tf = get_cairo(sk(44), "bold")
    tw = _gt(dr, tt, tf, (0, 0, 0, 110), cy=sk(46) + 2, right=tr + 2)
    _gt(dr, tt, tf, (252, 250, 255, 255), cy=sk(46), right=tr)
    rg = sk(50)
    rkt = _rocket_big(rg).rotate(-24, resample=Image.Resampling.BICUBIC, expand=True)
    img.alpha_composite(rkt, (int(tr - tw - sk(8) - rkt.width), sk(44) - rkt.height // 2))
    dr = ImageDraw.Draw(img)
    nm = shape(clean_name(d.get("name") or "") or "عضو")
    _gt(dr, nm, _fit_cairo(dr, nm, sk(300), sk(22), "regular"), labc + (255,), cy=sk(86), right=tr)

    bw, bh, bx0, by0 = 196, 46, 36, 37        # شارة الرهان: زجاجية بحد دهبي (بدل البلاطة الدهبي الفاقعة)
    _gc_glass(img, (sk(bx0), sk(by0), sk(bx0 + bw), sk(by0 + bh)), sk(bh // 2), (255, 200, 80), k, tint=(24, 18, 2, 120), blur=3)
    dr = ImageDraw.Draw(img)
    _gc_runs(dr, sk(bx0 + bw - 20), sk(by0 + bh / 2), ["الرهان", _fmt_coins(bet)], get_cairo(sk(23), "bold"), [gold], sk(9))
    img.alpha_composite(_game_glyph("coin", sk(28)), (sk(bx0 + 14), sk(by0 + bh / 2) - sk(14)))

    # ───── لوحة النتيجة (ترتيب رأسي متساوي) ─────
    dr = ImageDraw.Draw(img)
    rx = sk(PX1 - 28)
    lw_ = sk(PX1 - PX0 - 56)
    _gt(dr, shape("سحبت عند" if win else "انفجر عند"), get_cairo(sk(22), "regular"), labc + (255,), cy=sk(CY0 + 32), right=rx)
    big = f"×{final:.2f}"
    _gc_grad_text(img, big, _fit_cairo(dr, big, lw_, sk(82), "bold"), rx, sk(CY0 + 92), col_hi, col_lo, glow=col, glow_r=sk(9))
    dr = ImageDraw.Draw(img)
    sf = get_cairo(sk(19), "regular")
    if win:
        stoks = ["الانفجار", "كان", "عند", f"×{crash:.2f}"]
    elif d.get("auto"):
        stoks = ["السحب", "التلقائي", "كان", f"×{float(d['auto']):g}"]
    else:
        stoks = ["الصاروخ", "طار", "قبل", "ما", "تسحب"]
    _gc_runs(dr, rx, sk(CY0 + 138), stoks, sf, [(214, 232, 224, 235)], sk(7))
    dr.line((sk(PX0 + 28), sk(CY0 + 164), rx, sk(CY0 + 164)), fill=col + (60,), width=k)
    _gt(dr, shape("اللي استلمته" if win else "الرهان الضايع"), get_cairo(sk(21), "regular"), labc + (255,), cy=sk(CY0 + 190), right=rx)
    val = _fmt_coins(payout if win else bet)
    vf = _fit_cairo(dr, val, lw_ - sk(52), sk(44), "bold")
    cg = sk(38)
    img.alpha_composite(_game_glyph("coin", cg), (rx - cg, sk(CY0 + 228) - cg // 2))
    dr = ImageDraw.Draw(img)
    _gt(dr, val, vf, (252, 250, 255, 255), cy=sk(CY0 + 228), right=rx - cg - sk(10))
    if d.get("balance") is not None:
        _gc_runs(dr, rx, sk(CY0 + 264), ["الرصيد", "الآن:", _fmt_coins(d["balance"])], get_cairo(sk(19), "bold"),
                 [labc + (255,), labc + (255,), gold], sk(7))

    # ───── شريط النتيجة: كبسولة نضيفة بتدرج (من غير أطراف مطوية) ─────
    rc = (W // 2, sk(443))
    rw, rh = sk(380), sk(50)
    c0, c1 = ((54, 214, 150), (18, 118, 86)) if win else ((246, 84, 108), (130, 28, 56))
    body = _lux_diag_gradient((rw, rh), [(0, lerp(c0, (255, 255, 255), 0.18)), (0.5, c0), (1, c1)]).convert("RGBA")
    pm = Image.new("L", (rw * 2, rh * 2), 0)
    ImageDraw.Draw(pm).rounded_rectangle((0, 0, rw * 2 - 1, rh * 2 - 1), radius=rh, fill=255)
    body.putalpha(pm.resize((rw, rh), Image.Resampling.LANCZOS))
    pos = (rc[0] - rw // 2, rc[1] - rh // 2)
    shd = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shd.alpha_composite(body, pos)
    shd = shd.filter(ImageFilter.GaussianBlur(sk(8)))
    shd.putalpha(shd.getchannel("A").point(lambda v: int(v * 0.5)))
    img.alpha_composite(_bglow((W, H), rc, sk(200), c0, 40, sk(40)))
    img.alpha_composite(shd, (0, sk(4)))
    img.alpha_composite(body, pos)
    dr = ImageDraw.Draw(img)
    dr.rounded_rectangle((pos[0] + k, pos[1] + k, pos[0] + rw - k, pos[1] + rh - k), radius=rh, outline=(255, 255, 255, 90), width=k)
    rf = get_cairo(sk(32), "bold")
    amt = _signed(net) if net != 0 else "0"
    toks = ["نجوت!" if win else "انفجر!", amt]
    gap = sk(12)
    total = _gc_runs_w(dr, toks, rf, gap) + sk(42) + gap
    xr = rc[0] + total / 2
    tcol = (6, 52, 36, 255) if win else (255, 255, 255, 255)           # كلمة النتيجة والمبلغ غامقين على الأخضر، وأبيض على الأحمر
    _gc_runs(dr, xr, rc[1], toks, rf, [tcol, tcol], gap)
    img.alpha_composite(_game_glyph("coin", sk(34)), (int(xr - total), rc[1] - sk(17)))

    # ───── تلميح السحب التلقائي (صغير وهادي) ─────
    hint = (["سحب", "تلقائي", "عند", f"×{float(d['auto']):g}"] if d.get("auto")
            else ["جرّب:", f"{CRASH_NAME} 500 2", "=", "سحب", "تلقائي", "عند", "×2"])
    hf = get_cairo(sk(17), "regular")
    dr = ImageDraw.Draw(img)
    hw = _gc_runs_w(dr, hint, hf, sk(7))
    _gc_runs(dr, W // 2 + hw / 2, sk(489), hint, hf, [labc + (170,)], sk(7))

    # ───── خط لامع فوق + إطار مضيء (من غير أقواس أركان) ─────
    for x in range(int(W * 0.1), int(W * 0.9)):
        t = abs((x / W) - 0.5) * 2
        dr.line((x, 0, x, 3 * k), fill=col + (int(255 * (1 - t ** 2.2)),), width=1)
    fr = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(fr).rounded_rectangle((sk(5), sk(5), W - sk(5), H - sk(5)), radius=sk(34), outline=col + (255,), width=3 * k)
    fg = fr.filter(ImageFilter.GaussianBlur(sk(5)))
    fg.putalpha(fg.getchannel("A").point(lambda v: int(v * 0.6)))
    img.alpha_composite(fg)
    fr.putalpha(fr.getchannel("A").point(lambda v: int(v * 0.5)))
    img.alpha_composite(fr)
    out = img.resize((W0, H0), Image.Resampling.LANCZOS)
    out.putalpha(ImageChops.multiply(out.getchannel("A"), _gc_round_mask(W0, H0, 34)))
    buf = io.BytesIO()
    out.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()

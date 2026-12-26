"""كارت لعبة الدهليز: ممر مقبرة فرعونية، 3 أبواب في كل غرفة وفخ واحد. نفس الكارت بيتعرض أثناء اللعب وبعد النتيجة."""
from __future__ import annotations

import io
import math
import random

from pharaohs.cards.bank import _bglow, _fit_cairo, _lux_diag_gradient, get_cairo
from pharaohs.config.core import CARD_SUPERSAMPLE
from pharaohs.cards.base import clean_name, shape
from pharaohs.cards.crash_card import _gc_cloud, _gc_glass, _gc_grad_text, _gc_hex_c, _gc_runs, _gc_runs_w
from pharaohs.cards.game_glyphs import _game_glyph
from pharaohs.cards.game_scene import _fmt_coins, _gb_stars, _gc_round_mask, _gt, _sh, _signed
from pharaohs.cards.podium import _ring_avatar
from pharaohs.config.games import DAHLEEZ_NAME, DAHLEEZ_ROOMS, DAHLEEZ_SECONDS, dahleez_mult
from pharaohs.pil_compat import Image, ImageChops, ImageDraw, ImageFilter

DZ_CARD_W, DZ_CARD_H = 1000, 560

# ألوان كل حالة: (لون التمييز، فاتح، غامق، لون التسميات، تدرج الخلفية)
_THEMES = {
    "play": ((255, 196, 84), (255, 238, 176), (232, 150, 30), (236, 214, 170),
             [(0, (16, 10, 5)), (0.55, (30, 18, 8)), (1, (9, 5, 3))]),
    "win": ((72, 240, 172), (190, 255, 224), (28, 196, 128), (178, 226, 206),
            [(0, (3, 17, 17)), (0.55, (2, 26, 26)), (1, (2, 9, 11))]),
    "lose": ((255, 98, 112), (255, 206, 206), (236, 60, 84), (236, 190, 196),
             [(0, (24, 4, 10)), (0.55, (36, 6, 16)), (1, (11, 3, 7))]),
}


def _vgrad(size: tuple, top: tuple, bottom: tuple) -> "Image.Image":
    g = Image.linear_gradient("L").resize(size)
    return Image.composite(Image.new("RGBA", size, tuple(bottom) + (255,)), Image.new("RGBA", size, tuple(top) + (255,)), g)


def _arch_mask(size: tuple, cx: float, by: float, w: float, h: float, grow: float = 0) -> "Image.Image":
    """ماسك باب مقوّس: مستطيل + نص دايرة فوقه."""
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    x0, x1, top = cx - w / 2 - grow, cx + w / 2 + grow, by - h - grow
    d.rectangle((x0, top + w / 2 + grow, x1, by), fill=255)
    d.ellipse((x0, top, x1, top + w + 2 * grow), fill=255)
    return m


def _torch(sc: "Image.Image", cx: float, cy: float, k: int, seed: int) -> None:
    """شعلة على الحيطة: حامل برونزي + لهب + هالة دافية."""
    sk = lambda v: int(round(v * k))
    W, H = sc.size
    sc.alpha_composite(_bglow((W, H), (int(cx), int(cy - sk(10))), sk(92), (255, 150, 50), 70, sk(44)))
    L = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(L)
    d.rounded_rectangle((cx - sk(4), cy + sk(14), cx + sk(4), cy + sk(46)), radius=sk(3), fill=(92, 62, 30, 255))
    d.polygon([(cx - sk(11), cy + sk(6)), (cx + sk(11), cy + sk(6)), (cx + sk(7), cy + sk(18)), (cx - sk(7), cy + sk(18))], fill=(150, 104, 44, 255))
    for scale, col in ((1.0, (255, 112, 28)), (0.72, (255, 186, 58)), (0.42, (255, 244, 196))):
        h, w = sk(40) * scale, sk(13) * scale
        d.polygon([(cx, cy + sk(8) - h), (cx + w, cy + sk(8) - h * 0.30), (cx + w * 0.8, cy + sk(8)),
                   (cx - w * 0.8, cy + sk(8)), (cx - w, cy + sk(8) - h * 0.30)], fill=col + (255,))
    sc.alpha_composite(L)


def _door(sc: "Image.Image", cx: float, by: float, w: float, h: float, kind: str, num: int, k: int, label: str | None, col: tuple) -> None:
    """باب واحد. kind: closed | dim | trap_open | trap_marked | safe_open."""
    sk = lambda v: int(round(v * k))
    S = sc.size
    cx, by, w, h = sk(cx), sk(by), sk(w), sk(h)
    x0, x1, top = cx - w // 2, cx + w // 2, by - h
    fm = _arch_mask(S, cx, by, w, h, sk(9))
    om = _arch_mask(S, cx, by, w, h, 0)
    L = Image.new("RGBA", S, (0, 0, 0, 0))
    L.paste(_vgrad(S, (138, 110, 74), (82, 60, 38)), (0, 0), fm)
    dd = ImageDraw.Draw(L)
    inner = Image.new("RGBA", S, (0, 0, 0, 0))

    if kind in ("closed", "dim", "trap_marked"):
        wood = _vgrad(S, (126, 80, 38), (72, 42, 18))
        inner.paste(wood, (0, 0), om)
        idr = ImageDraw.Draw(inner)
        for f in (0.25, 0.5, 0.75):
            xx = x0 + int(w * f)
            idr.line((xx, top + sk(20), xx, by), fill=(30, 16, 6, 150), width=2 * k if f == 0.5 else k)
            idr.line((xx + k, top + sk(20), xx + k, by), fill=(255, 200, 120, 34), width=k)
        for yf in (0.40, 0.74):
            yy = top + int(h * yf)
            idr.rectangle((x0, yy, x1, yy + sk(7)), fill=(54, 42, 30, 255))
            idr.line((x0, yy + k, x1, yy + k), fill=(255, 214, 110, 70), width=k)
            for rx in (x0 + sk(12), x1 - sk(12)):
                idr.ellipse((rx - sk(2.4), yy + sk(3.5) - sk(2.4), rx + sk(2.4), yy + sk(3.5) + sk(2.4)), fill=(255, 214, 110, 235))
        shade = Image.new("RGBA", S, (0, 0, 0, 0))
        ImageDraw.Draw(shade).rectangle((x0, top, x1, by), fill=(0, 0, 0, 0))
        sh_a = Image.linear_gradient("L").rotate(90).resize((w, 8)).resize((w, h))
        edge = Image.new("L", S, 0)
        edge.paste(ImageChops.multiply(sh_a, Image.new("L", (w, h), 255)).point(lambda v: int(abs(v - 128) * 0.55)), (x0, top))
        dark = Image.new("RGBA", S, (0, 0, 0, 0))
        dark.putalpha(edge)
        inner.alpha_composite(dark)
        if kind == "trap_marked":
            tint = Image.new("RGBA", S, (255, 40, 60, 0))
            tint.putalpha(om.point(lambda v: int(v * 0.30)))
            inner.alpha_composite(tint)
    elif kind == "safe_open":
        inner.paste(_vgrad(S, (255, 226, 140), (255, 150, 44)), (0, 0), om)
        rays = Image.new("RGBA", S, (0, 0, 0, 0))
        rd = ImageDraw.Draw(rays)
        for i in range(7):
            a = math.radians(205 + i * 22)
            rd.polygon([(cx, by), (cx + math.cos(a) * h * 1.3 - sk(12), by + math.sin(a) * h * 1.3), (cx + math.cos(a) * h * 1.3 + sk(12), by + math.sin(a) * h * 1.3)], fill=(255, 250, 220, 70))
        rays.putalpha(ImageChops.multiply(rays.getchannel("A"), om))
        inner.alpha_composite(rays)
        glow = Image.new("RGBA", S, (0, 0, 0, 0))
        glow.alpha_composite(_bglow(S, (cx, by - sk(30)), sk(70), (255, 250, 220), 150, sk(30)))
        glow.putalpha(ImageChops.multiply(glow.getchannel("A"), om))
        inner.alpha_composite(glow)
        ImageDraw.Draw(inner).polygon([(x0, by), (x0 + sk(20), by - sk(10)), (x0 + sk(20), top + h * 0.28), (x0, top + h * 0.22)], fill=(92, 56, 24, 255))
    elif kind == "trap_open":
        inner.paste(_vgrad(S, (255, 118, 86), (70, 6, 18)), (0, 0), om)
        glow = Image.new("RGBA", S, (0, 0, 0, 0))
        glow.alpha_composite(_bglow(S, (cx, by - sk(40)), sk(66), (255, 70, 60), 170, sk(30)))
        glow.putalpha(ImageChops.multiply(glow.getchannel("A"), om))
        inner.alpha_composite(glow)
        sp = Image.new("RGBA", S, (0, 0, 0, 0))
        sd = ImageDraw.Draw(sp)
        n = 5
        sw = w / n
        for i in range(n):
            ax, bx_, tx = x0 + i * sw, x0 + (i + 1) * sw, x0 + (i + 0.5) * sw
            sd.polygon([(ax, by), (bx_, by), (tx, by - sk(58))], fill=(206, 213, 234, 255))
            sd.polygon([(tx, by), (bx_, by), (tx, by - sk(58))], fill=(142, 150, 180, 255))
        sp.putalpha(ImageChops.multiply(sp.getchannel("A"), om))
        inner.alpha_composite(sp)
        ImageDraw.Draw(inner).polygon([(x0, by), (x0 + sk(20), by - sk(10)), (x0 + sk(20), top + h * 0.28), (x0, top + h * 0.22)], fill=(70, 40, 18, 255))

    L.alpha_composite(inner)
    dd = ImageDraw.Draw(L)
    edge_col = (255, 98, 112, 235) if kind in ("trap_open", "trap_marked") else col + (150,)
    # حد الإطار (خط رفيع من برّه) بدل الحافة الخشنة
    rim = Image.new("L", S, 0)
    rim.paste(fm, (0, 0))
    rim = ImageChops.subtract(rim, _arch_mask(S, cx, by, w, h, sk(6)))
    rl = Image.new("RGBA", S, edge_col)
    rl.putalpha(rim.point(lambda v: int(v * 0.65)))
    L.alpha_composite(rl)

    if kind in ("closed", "dim", "trap_marked"):
        py, r = by - int(h * 0.47), sk(22)
        pc = (255, 98, 112) if kind == "trap_marked" else (255, 214, 110)
        dd.ellipse((cx - r, py - r, cx + r, py + r), fill=pc + (255,))
        dd.ellipse((cx - r + sk(4), py - r + sk(4), cx + r - sk(4), py + r - sk(4)), fill=(46, 26, 6, 255))
        dd.text((cx, py), str(num), font=get_cairo(sk(26), "bold"), fill=pc + (255,), anchor="mm")

    if kind == "dim":
        L.putalpha(L.getchannel("A").point(lambda v: int(v * 0.42)))
    elif kind == "closed" and label is None:
        sc.alpha_composite(_bglow(S, (cx, by), sk(96), col, 34, sk(40)))
    sc.alpha_composite(L)
    if label:
        lc = (255, 126, 126, 255) if kind in ("trap_open", "trap_marked") else (130, 232, 176, 235)
        _gt(ImageDraw.Draw(sc), _sh(label), get_cairo(sk(21), "bold"), lc, cy=by + sk(30), cx=cx)


def _scene(d: dict, k: int, col: tuple) -> "Image.Image":
    """مشهد الممر: حيطة طوب، أرضية، شعلتين، و3 أبواب (الباب 1 ناحية الشمال زي ترتيب الأزرار)."""
    SW, SH = 604, 362
    sk = lambda v: int(round(v * k))
    S = (sk(SW), sk(SH))
    sc = _vgrad(S, (52, 36, 22), (22, 14, 8))
    ov = Image.new("RGBA", S, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    bh, bw = sk(30), sk(76)
    for r in range(S[1] // bh + 2):
        y = r * bh
        od.line((0, y, S[0], y), fill=(0, 0, 0, 70), width=k)
        od.line((0, y + k, S[0], y + k), fill=(255, 226, 170, 14), width=k)
        x = -(bw // 2 if r % 2 else 0)
        while x < S[0]:
            od.line((x, y, x, y + bh), fill=(0, 0, 0, 55), width=k)
            x += bw
    sc.alpha_composite(ov)
    fl = Image.new("RGBA", S, (0, 0, 0, 0))
    fd = ImageDraw.Draw(fl)
    base = sk(298)
    fd.rectangle((0, base, S[0], S[1]), fill=(10, 6, 3, 210))
    vx, vy = S[0] // 2, sk(230)
    for i in range(-6, 7):
        fd.line((vx + i * sk(8), base, vx + i * sk(86), S[1]), fill=col + (20,), width=k)
    fd.line((0, base, S[0], base), fill=col + (70,), width=k)
    sc.alpha_composite(fl)
    vg = Image.radial_gradient("L").resize(S).point(lambda v: max(0, int((v - 120) * 1.5)))
    shade = Image.new("RGBA", S, (0, 0, 0, 0))
    shade.putalpha(vg)
    sc.alpha_composite(shade)

    w, h, gap = 140, 232, (SW - 3 * 140) / 4
    cxs = [gap + w / 2 + i * (w + gap) for i in range(3)]
    for tx in ((cxs[0] + cxs[1]) / 2, (cxs[1] + cxs[2]) / 2):
        _torch(sc, sk(tx), sk(122), k, 0)
    status, trap, picked = d["status"], d.get("trap"), d.get("picked")
    for i, cx in enumerate(cxs):
        if status == "play":
            kind, label = "closed", None
        elif status == "lose":
            kind, label = ("trap_open", "فخ!") if i == picked else ("dim", "آمن")
        elif status == "clear":
            kind, label = "safe_open", None
        else:
            kind, label = ("trap_marked", "كان فخ") if i == trap else ("dim", "آمن")
        _door(sc, cx, 298, w, h, kind, i + 1, k, label, col)
    return sc


def render_dahleez_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """d: status (play | cash | clear | lose | timeout)، rooms، passed (غرف اتعدّت)، trap (0..2)، picked، bet، cash (اللي تسحبه دلوقتي)،
    payout/balance (في النتيجة بس)، name، seed."""
    k = CARD_SUPERSAMPLE
    W0, H0 = DZ_CARD_W, DZ_CARD_H
    W, H = W0 * k, H0 * k
    sk = lambda v: int(round(v * k))
    lerp = lambda a, b, t: tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    status = d["status"]
    rooms, passed = int(d.get("rooms", DAHLEEZ_ROOMS)), int(d.get("passed", 0))
    seed = int(d.get("seed", 1))
    final = status != "play"
    win = status in ("cash", "clear") or (status == "timeout" and passed > 0)
    theme = "play" if not final else ("win" if win else "lose")
    col, col_hi, col_lo, labc, bg = _THEMES[theme]
    gold = (255, 214, 90, 255)
    bet, payout = int(d.get("bet", 0)), int(d.get("payout", 0))
    net = payout - bet
    mult = dahleez_mult(passed)

    # ───── الخلفية ─────
    img = _lux_diag_gradient((W, H), bg).convert("RGBA")
    clouds = {"play": [((255, 170, 60), .42, .50, .46, .46), ((190, 80, 30), .10, .90, .30, .30), ((120, 70, 210), .80, .18, .26, .18)],
              "win": [((30, 200, 150), .42, .50, .46, .50), ((255, 176, 64), .10, .90, .30, .30), ((40, 120, 255), .80, .20, .28, .22)],
              "lose": [((220, 40, 70), .42, .50, .46, .50), ((255, 130, 40), .10, .90, .30, .30), ((140, 40, 210), .80, .20, .28, .24)]}[theme]
    for i, (c, fx, fy, fr, st) in enumerate(clouds):
        _gc_cloud(img, seed * 7 + 11 * (i + 1), c, W * fx, H * fy, W * fr, st)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _gb_stars(ImageDraw.Draw(layer), W, H, 70, 5 + seed % 5, (255, 236, 200), 1.5, k, 0.9)
    img.alpha_composite(layer)
    img.alpha_composite(_gc_hex_c(W, H, k, col, 34, 7))

    # ───── اللوحتين ─────
    CX0, CX1, PX0, PX1, CY0, CY1 = 36, 640, 660, 964, 110, 472
    _gc_glass(img, (sk(CX0), sk(CY0), sk(CX1), sk(CY1)), sk(26), col, k)
    _gc_glass(img, (sk(PX0), sk(CY0), sk(PX1), sk(CY1)), sk(26), col, k)

    # مشهد الممر جوه اللوحة اليسرى
    sc = _scene(d, k, col)
    ins = sk(3)
    box_w, box_h = sk(CX1 - CX0) - 2 * ins, sk(CY1 - CY0) - 2 * ins
    sc = sc.resize((box_w, box_h), Image.Resampling.LANCZOS)
    mk = Image.new("L", (box_w * 2, box_h * 2), 0)
    ImageDraw.Draw(mk).rounded_rectangle((0, 0, box_w * 2 - 1, box_h * 2 - 1), radius=sk(23) * 2, fill=255)
    img.paste(sc, (sk(CX0) + ins, sk(CY0) + ins), mk.resize((box_w, box_h), Image.Resampling.LANCZOS))

    # ───── الهيدر ─────
    acx, acy = sk(924), sk(60)
    img.alpha_composite(_bglow((W, H), (acx, acy), sk(66), col, 90, sk(28)))
    av = _ring_avatar(avatar_bytes, sk(72), col, sk(4))
    img.alpha_composite(av, (acx - av.width // 2, acy - av.height // 2))
    dr = ImageDraw.Draw(img)
    tr = sk(924 - 36 - 16)
    tt = shape("الدهليز")
    tf = get_cairo(sk(44), "bold")
    tw = _gt(dr, tt, tf, (0, 0, 0, 110), cy=sk(46) + 2, right=tr + 2)
    _gt(dr, tt, tf, (252, 250, 255, 255), cy=sk(46), right=tr)
    gl = _game_glyph("door", sk(54))
    img.alpha_composite(gl, (int(tr - tw - sk(10) - gl.width), sk(46) - gl.height // 2))
    dr = ImageDraw.Draw(img)
    nm = shape(clean_name(d.get("name") or "") or "عضو")
    _gt(dr, nm, _fit_cairo(dr, nm, sk(300), sk(22), "regular"), labc + (255,), cy=sk(86), right=tr)

    bw, bh, bx0, by0 = 196, 46, 36, 37
    _gc_glass(img, (sk(bx0), sk(by0), sk(bx0 + bw), sk(by0 + bh)), sk(bh // 2), (255, 200, 80), k, tint=(24, 18, 2, 120), blur=3)
    dr = ImageDraw.Draw(img)
    _gc_runs(dr, sk(bx0 + bw - 20), sk(by0 + bh / 2), ["الرهان", _fmt_coins(bet)], get_cairo(sk(23), "bold"), [gold], sk(9))
    img.alpha_composite(_game_glyph("coin", sk(28)), (sk(bx0 + 14), sk(by0 + bh / 2) - sk(14)))

    # ───── لوحة اليمين: الغرفة + النقاط + المضاعف + اللي هتاخده ─────
    dr = ImageDraw.Draw(img)
    rx = sk(PX1 - 28)
    lw_ = sk(PX1 - PX0 - 56)
    lab = get_cairo(sk(21), "regular")
    sub = get_cairo(sk(19), "regular")

    _gt(dr, shape("الغرفة" if not final else "الغرف اللي عبرتها"), lab, labc + (255,), cy=sk(CY0 + 28), right=rx)
    big1 = f"{passed + 1 if not final else passed}/{rooms}"
    _gc_grad_text(img, big1, _fit_cairo(dr, big1, lw_, sk(60), "bold"), rx, sk(CY0 + 76), col_hi, col_lo, glow=col, glow_r=sk(8))
    dr = ImageDraw.Draw(img)
    step = (lw_ - sk(18)) / max(rooms - 1, 1)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    for i in range(rooms):
        nx, ny, r = rx - sk(9) - i * step, sk(CY0 + 120), sk(8)
        if i < passed:
            od.ellipse((nx - r, ny - r, nx + r, ny + r), fill=col + (255,))
            od.ellipse((nx - r * .45, ny - r * .55, nx + r * .1, ny - r * .1), fill=(255, 255, 255, 120))
        elif i == passed and not final:
            od.ellipse((nx - r - sk(3), ny - r - sk(3), nx + r + sk(3), ny + r + sk(3)), outline=col + (255,), width=2 * k)
            od.ellipse((nx - r * .5, ny - r * .5, nx + r * .5, ny + r * .5), fill=col + (255,))
        elif i == passed and status == "lose":
            od.ellipse((nx - r - sk(3), ny - r - sk(3), nx + r + sk(3), ny + r + sk(3)), outline=(255, 98, 112, 255), width=2 * k)
            od.ellipse((nx - r * .5, ny - r * .5, nx + r * .5, ny + r * .5), fill=(255, 98, 112, 255))
        else:
            od.ellipse((nx - r, ny - r, nx + r, ny + r), outline=(255, 255, 255, 70), width=k)
    img.alpha_composite(ov)
    dr = ImageDraw.Draw(img)
    dr.line((sk(PX0 + 28), sk(CY0 + 146), rx, sk(CY0 + 146)), fill=col + (60,), width=k)

    if not final:
        mid_lab, mid_val = "المضاعف الحالي", mult
    elif win:
        mid_lab, mid_val = "سحبت عند", mult
    else:
        mid_lab, mid_val = "كنت وصلت", mult
    _gt(dr, shape(mid_lab), lab, labc + (255,), cy=sk(CY0 + 170), right=rx)
    big2 = f"×{mid_val:.2f}"
    _gc_grad_text(img, big2, _fit_cairo(dr, big2, lw_, sk(50), "bold"), rx, sk(CY0 + 214), col_hi, col_lo, glow=col, glow_r=sk(8))
    dr = ImageDraw.Draw(img)
    trap = d.get("trap")
    if not final:
        stoks = ["الغرفة", "الجاية", f"×{dahleez_mult(passed + 1):.2f}"] if passed + 1 <= rooms else ["آخر", "غرفة"]
    elif status == "clear":
        stoks = ["نجوت", "من", "كل", "الفخاخ"]
    elif trap is not None:
        stoks = ["الفخ", "كان", "ورا", "الباب", str(int(trap) + 1)]
    else:
        stoks = ["اللعبة", "خلصت"]
    _gc_runs(dr, rx, sk(CY0 + 252), stoks, sub, [(214, 226, 220, 235) if win else (230, 214, 190, 235)], sk(7))
    dr.line((sk(PX0 + 28), sk(CY0 + 274), rx, sk(CY0 + 274)), fill=col + (60,), width=k)

    if not final:
        third_lab = "لو سحبت دلوقتي" if passed > 0 else "رهانك"
        third_val = int(d.get("cash", bet)) if passed > 0 else bet
    elif win:
        third_lab, third_val = "اللي استلمته", payout
    else:
        third_lab, third_val = "الرهان الضايع", bet
    _gt(dr, shape(third_lab), lab, labc + (255,), cy=sk(CY0 + 298), right=rx)
    val = _fmt_coins(third_val)
    vf = _fit_cairo(dr, val, lw_ - sk(52), sk(38), "bold")
    cg = sk(34)
    img.alpha_composite(_game_glyph("coin", cg), (rx - cg, sk(CY0 + 336) - cg // 2))
    dr = ImageDraw.Draw(img)
    _gt(dr, val, vf, (252, 250, 255, 255), cy=sk(CY0 + 336), right=rx - cg - sk(10))

    # ───── الكبسولة السفلية ─────
    rc = (W // 2, sk(507))
    rh = sk(50)
    if not final:
        c0, c1 = (255, 206, 96), (176, 112, 22)
        toks = ["اختار", "باب", "أو", "اسحب"] if passed > 0 else ["اختار", "باب", "من", "التلاتة"]
        tcol, with_coin = (44, 26, 4, 255), False
    elif win:
        c0, c1 = (54, 214, 150), (18, 118, 86)
        amt = _signed(net) if net != 0 else "0"
        toks = ["خرجت", "من", "الدهليز!", amt] if status == "clear" else ["خرجت", "سالم!", amt]
        tcol, with_coin = (6, 52, 36, 255), True
    else:
        c0, c1 = (246, 84, 108), (130, 28, 56)
        amt = _signed(net) if net != 0 else "0"
        toks = ["الوقت", "خلص", amt] if status == "timeout" else ["وقعت", "في", "فخ!", amt]
        tcol, with_coin = (255, 255, 255, 255), True
    rf = get_cairo(sk(31), "bold")
    gap = sk(12)
    total = _gc_runs_w(ImageDraw.Draw(img), toks, rf, gap) + ((sk(42) + gap) if with_coin else 0)
    rw = max(sk(430), int(total) + sk(90))      # الكبسولة بتكبر لو الكلام أطول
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
    xr = rc[0] + total / 2
    _gc_runs(dr, xr, rc[1], toks, rf, [tcol], gap)
    if with_coin:
        img.alpha_composite(_game_glyph("coin", sk(34)), (int(xr - total), rc[1] - sk(17)))

    hint = (["عندك", str(DAHLEEZ_SECONDS), "ثانية", "لكل", "غرفة"] if not final
            else ["جرّب", "تاني:", f"{DAHLEEZ_NAME} 100"])
    hf = get_cairo(sk(17), "regular")
    dr = ImageDraw.Draw(img)
    hw = _gc_runs_w(dr, hint, hf, sk(7))
    _gc_runs(dr, W // 2 + hw / 2, sk(545), hint, hf, [labc + (170,)], sk(7))

    # ───── خط لامع + إطار مضيء ─────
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
    out.save(buf, format="PNG", compress_level=3)
    return buf.getvalue()

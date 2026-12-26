"""أيقونات الألعاب المرسومة."""
from __future__ import annotations

import math
from functools import lru_cache

from pharaohs.cards.base import get_font, shape
from pharaohs.cards.levelup import _draw_ankh
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter


_GP = {
    "gold": (255, 205, 90), "gold_d": (176, 120, 28), "gold_l": (255, 236, 160),
    "ink": (26, 10, 46), "white": (250, 246, 255), "red": (236, 64, 92), "green": (52, 214, 140),
    "vio": (165, 45, 238), "vio_l": (197, 95, 255), "vio_d": (98, 12, 158),
    "steel": (190, 196, 216), "steel_d": (92, 98, 124), "blue": (80, 150, 255), "sand": (244, 190, 96),
}


def _gp_rr(d, u, x0, y0, x1, y1, r, fill, outline=None, w=0):
    d.rounded_rectangle((x0 * u, y0 * u, x1 * u, y1 * u), radius=r * u, fill=fill,
                        outline=outline, width=max(1, int(w * u)) if outline else 0)


def _gp_c(d, u, cx, cy, r, fill, outline=None, w=0):
    d.ellipse(((cx - r) * u, (cy - r) * u, (cx + r) * u, (cy + r) * u), fill=fill,
              outline=outline, width=max(1, int(w * u)) if outline else 0)


def _gp_poly(d, u, pts, fill):
    d.polygon([(x * u, y * u) for x, y in pts], fill=fill)


def _gp_line(d, u, pts, fill, w):
    d.line([(x * u, y * u) for x, y in pts], fill=fill, width=max(1, int(w * u)), joint="curve")


def _gp_text(d, u, cx, cy, text, size, fill, weight="bold"):
    d.text((cx * u, cy * u), text, font=get_font(max(8, int(size * u)), weight), fill=fill, anchor="mm")


def _gp_star(cx, cy, r, inner=0.45, points=5, rot=-90):
    pts = []
    for i in range(points * 2):
        rr = r if i % 2 == 0 else r * inner
        a = math.radians(rot + i * 180 / points)
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return pts


def _gp_layer(S):
    L = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    return L, ImageDraw.Draw(L)


def _gp_rot(img, L, S, deg, cx=50, cy=50, dx=0, dy=0):
    img.alpha_composite(L.rotate(deg, center=(cx * S / 100, cy * S / 100), resample=Image.Resampling.BICUBIC),
                        (int(dx * S / 100), int(dy * S / 100)))


def _a(c, a=255):
    return tuple(c) + (a,)


# ───────── الأيقونات (إحداثيات 0..100) ─────────
def _gl_slots(img, d, S, P):
    u = S / 100
    _gp_rr(d, u, 9, 22, 91, 86, 11, _a((64, 24, 118)), _a(P["gold_d"]), 2.4)
    _gp_rr(d, u, 13, 26, 87, 82, 8, _a((92, 38, 162)))
    for i in range(7):
        _gp_c(d, u, 21 + i * 9.7, 15.5, 3.4, _a(P["gold_l"]) if i % 2 == 0 else (255, 120, 160, 255))
    _gp_rr(d, u, 19, 34, 81, 74, 6, _a((16, 5, 30)))
    for x0 in (22, 41, 60):
        _gp_rr(d, u, x0, 37, x0 + 18, 71, 4, _a(P["white"]))
        _gp_text(d, u, x0 + 9, 55, "7", 34, _a(P["red"]))
    _gp_line(d, u, [(91, 46), (97, 30)], _a(P["steel"]), 3)
    _gp_c(d, u, 97, 28, 4.6, _a(P["red"]))


def _gl_cards(img, d, S, P):
    u = S / 100

    def card(deg, dx, suit):
        L, dd = _gp_layer(S)
        _gp_rr(dd, u, 28, 12, 72, 88, 6, _a(P["white"]), (110, 90, 150, 255), 1.2)
        col = _a(P["red"]) if suit == "h" else _a((36, 22, 60))
        if suit == "h":
            _gp_c(dd, u, 43, 50, 8.5, col); _gp_c(dd, u, 57, 50, 8.5, col)
            _gp_poly(dd, u, [(35, 54), (65, 54), (50, 74)], col)
        else:
            _gp_c(dd, u, 43, 56, 8.5, col); _gp_c(dd, u, 57, 56, 8.5, col)
            _gp_poly(dd, u, [(35, 52), (65, 52), (50, 28)], col)
            _gp_poly(dd, u, [(50, 56), (43, 75), (57, 75)], col)
        _gp_text(dd, u, 37, 23, "A", 16, col)
        _gp_rot(img, L, S, deg, dx=dx)

    card(20, 16, "s")
    card(-14, -12, "h")


def _gl_wheel(img, d, S, P):
    u = S / 100
    _gp_c(d, u, 50, 50, 45, _a(P["gold_d"]))
    _gp_c(d, u, 50, 50, 42, _a(P["gold"]))
    for i in range(12):
        col = (206, 34, 66, 255) if i % 2 == 0 else (26, 14, 44, 255)
        d.pieslice((9 * u, 9 * u, 91 * u, 91 * u), -90 + i * 30, -90 + (i + 1) * 30, fill=col)
    _gp_c(d, u, 50, 50, 27, _a(P["gold"]))
    _gp_c(d, u, 50, 50, 24, _a((66, 24, 120)))
    for a in range(4):
        ang = math.radians(a * 45)
        _gp_line(d, u, [(50 - 22 * math.cos(ang), 50 - 22 * math.sin(ang)), (50 + 22 * math.cos(ang), 50 + 22 * math.sin(ang))],
                 _a(P["gold"]), 2.2)
    _gp_c(d, u, 50, 50, 8, _a(P["gold_l"]), _a(P["gold_d"]), 1.4)
    ang = math.radians(-40)
    _gp_c(d, u, 50 + 34.5 * math.cos(ang), 50 + 34.5 * math.sin(ang), 3.6, _a(P["white"]))


def _gl_math(img, d, S, P):
    u = S / 100
    _gp_rr(d, u, 22, 8, 78, 92, 9, _a((54, 30, 98)), _a(P["gold"]), 2.2)
    _gp_rr(d, u, 28, 15, 72, 35, 4, _a((170, 255, 214)))
    d.text((68 * u, 25 * u), "21", font=get_font(int(17 * u), "bold"), fill=_a((10, 80, 50)), anchor="rm")
    for r in range(4):
        for c in range(3):
            x0, y0 = 28 + c * 15, 42 + r * 12
            col = _a(P["gold"]) if c == 2 else (_a(P["green"]) if (r == 3 and c == 1) else _a(P["vio_l"]))
            _gp_rr(d, u, x0, y0, x0 + 13, y0 + 9, 2.5, col)


def _gl_riddle(img, d, S, P):
    u = S / 100
    _gp_rr(d, u, 22, 16, 78, 84, 6, _a((244, 224, 176)), _a((150, 104, 40)), 1.6)
    for y in (16, 84):
        _gp_rr(d, u, 16, y - 5.5, 84, y + 5.5, 5.5, _a((214, 164, 84)), _a((130, 88, 24)), 1.2)
    _gp_text(d, u, 50, 51, "?", 54, _a((112, 28, 170)))
    for x, y, r in ((82, 30, 7), (17, 68, 5.5)):
        _gp_poly(d, u, _gp_star(x, y, r, 0.38, 4), _a(P["gold"]))


def _gl_sequence(img, d, S, P):
    u = S / 100
    cells = [(10, 12, "2", P["vio_l"]), (54, 12, "4", P["vio_l"]), (10, 54, "8", P["vio_l"]), (54, 54, "?", P["gold"])]
    for x, y, t, col in cells:
        _gp_rr(d, u, x, y, x + 36, y + 34, 7, _a(P["ink"]), _a(col), 2.2)
        _gp_text(d, u, x + 18, y + 18, t, 26, _a(col))
    _gp_poly(d, u, [(48, 26), (53, 29), (48, 32)], _a(P["gold"]))
    _gp_poly(d, u, [(48, 68), (53, 71), (48, 74)], _a(P["gold"]))
    _gp_poly(d, u, [(28, 48), (32, 53), (24, 53)], _a(P["gold"]))


def _gl_memory(img, d, S, P):
    u = S / 100
    for r in range(2):
        for c in range(3):
            x0, y0 = 9 + c * 29, 16 + r * 36
            flipped = (r, c) in ((0, 1), (1, 2))
            if flipped:
                _gp_rr(d, u, x0, y0, x0 + 25, y0 + 32, 5, _a(P["white"]), _a(P["gold_d"]), 1.4)
                if (r, c) == (0, 1):
                    _gp_poly(d, u, _gp_star(x0 + 12.5, y0 + 17, 9), _a(P["gold"]))
                else:
                    _gp_c(d, u, x0 + 8.5, y0 + 14, 5, _a(P["red"])); _gp_c(d, u, x0 + 16.5, y0 + 14, 5, _a(P["red"]))
                    _gp_poly(d, u, [(x0 + 4, y0 + 17), (x0 + 21, y0 + 17), (x0 + 12.5, y0 + 27)], _a(P["red"]))
            else:
                _gp_rr(d, u, x0, y0, x0 + 25, y0 + 32, 5, _a(P["vio"]), _a(P["vio_l"]), 1.4)
                _gp_poly(d, u, [(x0 + 12.5, y0 + 9), (x0 + 19, y0 + 16), (x0 + 12.5, y0 + 23), (x0 + 6, y0 + 16)], _a(P["gold"]))


def _gl_bulb(img, d, S, P):
    u = S / 100
    for a in (-150, -120, -90, -60, -30):
        r1, r2 = 36, 46
        ang = math.radians(a)
        _gp_line(d, u, [(50 + r1 * math.cos(ang), 40 + r1 * math.sin(ang)), (50 + r2 * math.cos(ang), 40 + r2 * math.sin(ang))],
                 _a(P["gold_l"]), 3)
    _gp_c(d, u, 50, 42, 25, _a(P["gold"]), _a(P["gold_d"]), 1.8)
    _gp_c(d, u, 42, 33, 8, _a(P["gold_l"], 190))
    _gp_poly(d, u, [(36, 58), (64, 58), (60, 70), (40, 70)], _a(P["gold"]))
    _gp_rr(d, u, 38, 68, 62, 76, 2.5, _a(P["steel"]))
    _gp_rr(d, u, 40, 76, 60, 84, 2.5, _a(P["steel_d"]))
    _gp_rr(d, u, 44, 84, 56, 90, 3, _a(P["steel"]))
    _gp_line(d, u, [(43, 44), (47, 36), (50, 44), (53, 36), (57, 44)], _a(P["gold_d"]), 2)


def _gl_lock(img, d, S, P):
    u = S / 100
    d.arc((31 * u, 10 * u, 69 * u, 60 * u), 180, 360, fill=_a(P["steel"]), width=int(8 * u))
    _gp_line(d, u, [(33, 36), (33, 50)], _a(P["steel"]), 8)
    _gp_line(d, u, [(67, 36), (67, 50)], _a(P["steel"]), 8)
    _gp_rr(d, u, 22, 44, 78, 90, 9, _a(P["gold"]), _a(P["gold_d"]), 2.2)
    _gp_rr(d, u, 27, 49, 73, 85, 6, _a((255, 218, 120)))
    _gp_c(d, u, 50, 62, 6.5, _a(P["ink"]))
    _gp_poly(d, u, [(46, 64), (54, 64), (56, 78), (44, 78)], _a(P["ink"]))


def _gl_duel(img, d, S, P):
    u = S / 100

    def sword(deg):
        L, dd = _gp_layer(S)
        _gp_poly(dd, u, [(50, 3), (55, 10), (55.5, 60), (44.5, 60), (44.5, 10)], _a((226, 232, 248)))
        _gp_line(dd, u, [(50, 8), (50, 58)], _a((150, 160, 190)), 1.4)
        _gp_rr(dd, u, 33, 60, 67, 66, 3, _a(P["gold"]), _a(P["gold_d"]), 1)
        _gp_rr(dd, u, 46.5, 66, 53.5, 84, 2.5, _a((112, 28, 170)))
        _gp_c(dd, u, 50, 87, 4.6, _a(P["gold"]))
        _gp_rot(img, L, S, deg)

    sword(42)
    sword(-42)


def _gl_camel(img, d, S, P):
    u = S / 100
    sand, sand_d = _a(P["sand"]), _a((190, 132, 50))
    _gp_line(d, u, [(80, 8), (80, 36)], _a(P["steel"]), 2)
    for i in range(3):
        for j in range(2):
            _gp_rr(d, u, 80 + i * 4.5, 8 + j * 4.5, 84.5 + i * 4.5, 12.5 + j * 4.5, 0.5,
                   _a((250, 250, 250)) if (i + j) % 2 == 0 else _a((20, 20, 30)))
    for x in (33, 60):
        _gp_poly(d, u, [(x, 66), (x + 6, 66), (x + 5, 91), (x - 1, 91)], sand_d)
    d.ellipse((18 * u, 46 * u, 74 * u, 74 * u), fill=sand)
    d.ellipse((33 * u, 30 * u, 58 * u, 58 * u), fill=sand)
    _gp_poly(d, u, [(64, 52), (74, 56), (84, 34), (75, 28)], sand)
    d.ellipse((75 * u, 22 * u, 96 * u, 37 * u), fill=sand)
    _gp_poly(d, u, [(90, 27), (99, 31), (96, 37), (88, 35)], sand)
    _gp_c(d, u, 84, 29, 1.9, _a((40, 20, 10)))
    for x in (23, 50):
        _gp_poly(d, u, [(x, 66), (x + 6, 66), (x + 6, 91), (x, 91)], sand)
    _gp_line(d, u, [(20, 52), (11, 64)], sand_d, 3.2)
    _gp_rr(d, u, 33, 50, 58, 61, 3, _a(P["vio"]), _a(P["gold"]), 1.2)


def _gl_typing(img, d, S, P):
    u = S / 100
    _gp_rr(d, u, 6, 46, 94, 90, 9, _a((50, 54, 82)), _a(P["steel"]), 1.8)
    for r, n in enumerate((8, 7)):
        off = 0 if r == 0 else 4.5
        for c in range(n):
            _gp_rr(d, u, 11 + off + c * 10, 52 + r * 13, 19 + off + c * 10, 61 + r * 13, 2, _a((222, 226, 244)))
    _gp_rr(d, u, 26, 78, 74, 85, 2.5, _a((222, 226, 244)))
    _gp_poly(d, u, [(58, 3), (36, 36), (49, 36), (41, 56), (68, 26), (54, 26)], _a(P["gold"]))
    _gp_poly(d, u, [(58, 3), (36, 36), (45, 36), (54, 9)], _a(P["gold_l"], 170))


def _gl_puzzle(img, d, S, P):
    u = S / 100
    m = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(m)
    md.rounded_rectangle((22 * u, 28 * u, 78 * u, 84 * u), radius=3 * u, fill=255)
    md.ellipse((40 * u, 14 * u, 60 * u, 34 * u), fill=255)
    md.ellipse((70 * u, 46 * u, 90 * u, 66 * u), fill=255)
    md.ellipse((12 * u, 46 * u, 32 * u, 66 * u), fill=0)
    md.ellipse((40 * u, 74 * u, 60 * u, 94 * u), fill=0)
    img.paste(Image.new("RGBA", (S, S), _a(P["vio_l"])), (0, 0), m)
    hi = Image.new("RGBA", (S, S), _a((255, 255, 255), 0))
    hd = ImageDraw.Draw(hi)
    hd.rounded_rectangle((26 * u, 32 * u, 50 * u, 38 * u), radius=3 * u, fill=_a((255, 255, 255), 70))
    img.alpha_composite(Image.composite(hi, Image.new("RGBA", (S, S), (0, 0, 0, 0)), m))
    _gp_text(d, u, 50, 56, "?", 30, _a(P["ink"]))


def _gl_scramble(img, d, S, P):
    u = S / 100
    for (x, y, deg, ch) in ((6, 38, 12, "ح"), (36, 22, -8, "ر"), (66, 40, 10, "ف")):
        L, dd = _gp_layer(S)
        _gp_rr(dd, u, x, y, x + 28, y + 36, 6, _a((250, 236, 190)), _a(P["gold_d"]), 1.8)
        dd.text(((x + 14) * u, (y + 19) * u), shape(ch), font=get_font(int(26 * u), "bold"), fill=_a((112, 28, 170)), anchor="mm")
        _gp_rot(img, L, S, deg, x + 14, y + 18)


def _gl_trivia(img, d, S, P):
    u = S / 100
    _gp_rr(d, u, 10, 14, 90, 70, 15, _a(P["vio_l"]), _a(P["vio_d"]), 2)
    _gp_poly(d, u, [(30, 66), (26, 90), (54, 68)], _a(P["vio_l"]))
    _gp_text(d, u, 50, 42, "?", 46, _a(P["white"]))
    for x, y, r in ((84, 12, 7), (14, 78, 5)):
        _gp_poly(d, u, _gp_star(x, y, r, 0.4, 4), _a(P["gold"]))


def _gl_bomb(img, d, S, P):
    u = S / 100
    _gp_c(d, u, 45, 60, 31, _a((34, 28, 50)), _a((90, 80, 120)), 1.6)
    d.arc((22 * u, 38 * u, 56 * u, 74 * u), 200, 260, fill=_a((170, 160, 205)), width=int(4 * u))
    _gp_rr(d, u, 34, 22, 56, 34, 3, _a(P["steel_d"]))
    _gp_line(d, u, [(48, 22), (58, 10), (72, 10), (76, 18)], _a((150, 100, 40)), 3.4)
    _gp_poly(d, u, _gp_star(78, 15, 11, 0.42, 8), _a(P["gold"]))
    _gp_poly(d, u, _gp_star(78, 15, 6, 0.42, 8), _a((255, 90, 60)))


def _gl_revolver(img, d, S, P):
    u = S / 100
    _gp_c(d, u, 50, 50, 44, _a((70, 76, 100)))
    _gp_c(d, u, 50, 50, 41, _a((178, 184, 206)))
    _gp_c(d, u, 50, 50, 36, _a((120, 126, 150)))
    for i in range(6):
        ang = math.radians(-90 + i * 60)
        cx, cy = 50 + 24 * math.cos(ang), 50 + 24 * math.sin(ang)
        _gp_c(d, u, cx, cy, 9, _a((20, 18, 30)))
        if i == 0:
            _gp_c(d, u, cx, cy, 6.5, _a(P["gold"]), _a(P["gold_d"]), 1.2)
            _gp_c(d, u, cx, cy, 2.6, _a(P["gold_l"]))
    _gp_c(d, u, 50, 50, 9, _a((60, 64, 86)), _a((200, 206, 224)), 1.4)
    _gp_c(d, u, 50, 50, 3, _a((20, 18, 30)))


def _gl_mafia(img, d, S, P):
    u = S / 100
    hat = _a((38, 30, 58))
    _gp_rr(d, u, 31, 14, 69, 54, 10, hat, _a((112, 84, 170)), 1.4)
    _gp_rr(d, u, 31, 42, 69, 51, 1.5, _a(P["red"]))
    d.ellipse((8 * u, 48 * u, 92 * u, 68 * u), fill=hat, outline=_a((112, 84, 170)), width=int(1.4 * u))
    _gp_rr(d, u, 24, 72, 76, 90, 9, _a((18, 14, 28)), _a(P["steel_d"]), 1.4)
    _gp_c(d, u, 38, 81, 4.2, _a(P["gold_l"], 230)); _gp_c(d, u, 62, 81, 4.2, _a(P["gold_l"], 230))
    _gp_line(d, u, [(50, 14), (50, 22)], _a((112, 84, 170)), 1.4)


def _gl_spy(img, d, S, P):
    u = S / 100
    _gp_line(d, u, [(66, 66), (88, 88)], _a((112, 28, 170)), 9)
    _gp_line(d, u, [(66, 66), (78, 78)], _a(P["gold"]), 9.5)
    _gp_c(d, u, 44, 44, 31, _a((24, 10, 46)), _a(P["gold"]), 5.5)
    d.ellipse((24 * u, 34 * u, 64 * u, 54 * u), fill=_a(P["white"]))
    _gp_c(d, u, 44, 44, 8.5, _a(P["vio"]), _a(P["vio_d"]), 1.4)
    _gp_c(d, u, 44, 44, 3.6, _a((16, 5, 30)))
    _gp_c(d, u, 41, 41, 1.8, _a(P["white"]))


def _gl_counting(img, d, S, P):
    u = S / 100
    for i, t in enumerate(("1", "2", "3")):
        x = 6 + i * 31
        _gp_rr(d, u, x, 26, x + 28, 74, 7, _a(P["ink"]), _a(P["vio_l"]), 2.2)
        _gp_text(d, u, x + 14, 51, t, 36, _a(P["gold"]))
    _gp_poly(d, u, [(80, 12), (88, 18), (80, 24)], _a(P["gold"]))
    _gp_line(d, u, [(10, 17), (80, 17)], _a(P["gold"]), 2)


def _gl_chain(img, d, S, P):
    u = S / 100
    for cx, cy, col in ((36, 50, P["gold"]), (64, 50, P["vio_l"])):
        L, dd = _gp_layer(S)
        dd.rounded_rectangle(((cx - 24) * u, (cy - 14) * u, (cx + 24) * u, (cy + 14) * u), radius=14 * u,
                             outline=_a(col), width=int(8 * u))
        _gp_rot(img, L, S, 40, cx, cy)


def _gl_shop(img, d, S, P):
    u = S / 100
    d.arc((32 * u, 8 * u, 68 * u, 56 * u), 180, 360, fill=_a(P["steel"]), width=int(5 * u))
    _gp_poly(d, u, [(22, 36), (78, 36), (86, 90), (14, 90)], _a(P["gold"]))
    _gp_poly(d, u, [(22, 36), (50, 36), (46, 90), (14, 90)], _a((255, 224, 130)))
    _gp_poly(d, u, _gp_star(50, 64, 14, 0.46), _a((112, 28, 170)))
    _gp_c(d, u, 36, 36, 3.4, _a(P["ink"])); _gp_c(d, u, 64, 36, 3.4, _a(P["ink"]))


def _gl_gift(img, d, S, P):
    u = S / 100
    _gp_rr(d, u, 18, 46, 82, 90, 5, _a(P["vio"]), _a(P["vio_d"]), 1.6)
    _gp_rr(d, u, 12, 32, 88, 49, 5, _a(P["vio_l"]), _a(P["vio_d"]), 1.6)
    _gp_rr(d, u, 44, 32, 56, 90, 2, _a(P["gold"]))
    d.ellipse((26 * u, 10 * u, 50 * u, 34 * u), outline=_a(P["gold"]), width=int(6 * u))
    d.ellipse((50 * u, 10 * u, 74 * u, 34 * u), outline=_a(P["gold"]), width=int(6 * u))
    _gp_c(d, u, 50, 32, 6.4, _a(P["gold_l"]))


def _gl_bank(img, d, S, P):
    u = S / 100
    _gp_poly(d, u, [(8, 38), (50, 10), (92, 38)], _a(P["gold"]))
    _gp_c(d, u, 50, 27, 5.5, _a((112, 28, 170)))
    _gp_rr(d, u, 12, 38, 88, 46, 2, _a(P["gold_l"]))
    for x in (17, 35, 53, 71):
        _gp_rr(d, u, x, 49, x + 12, 78, 2, _a((236, 226, 255)))
    _gp_rr(d, u, 8, 79, 92, 90, 3, _a(P["gold"]))


def _gl_trophy(img, d, S, P):
    u = S / 100
    for x0, x1 in ((6, 36), (64, 94)):
        d.ellipse((x0 * u, 14 * u, x1 * u, 46 * u), outline=_a(P["gold_d"]), width=int(5.5 * u))
    _gp_poly(d, u, [(24, 8), (76, 8), (70, 46), (50, 60), (30, 46)], _a(P["gold"]))
    _gp_poly(d, u, [(24, 8), (42, 8), (40, 52), (30, 46)], _a(P["gold_l"], 190))
    _gp_poly(d, u, _gp_star(50, 29, 10, 0.46), _a(P["gold_d"]))
    _gp_rr(d, u, 45, 58, 55, 74, 2, _a(P["gold_d"]))
    _gp_rr(d, u, 30, 74, 70, 88, 4, _a(P["gold"]), _a(P["gold_d"]), 1.2)


def _gl_ticket(img, d, S, P):
    u = S / 100
    _gp_rr(d, u, 8, 26, 92, 74, 7, _a(P["vio_l"]), _a(P["vio_d"]), 1.8)
    d.ellipse((0 * u, 42 * u, 16 * u, 58 * u), fill=(0, 0, 0, 0))
    d.ellipse((84 * u, 42 * u, 100 * u, 58 * u), fill=(0, 0, 0, 0))
    for y in range(32, 70, 7):
        _gp_line(d, u, [(66, y), (66, y + 3.5)], _a(P["white"], 200), 1.6)
    _gp_poly(d, u, _gp_star(38, 50, 15, 0.46), _a(P["gold"]))


def _gl_transfer(img, d, S, P):
    u = S / 100
    _gp_c(d, u, 50, 50, 25, _a(P["gold"]), _a(P["gold_d"]), 2.4)
    _gp_poly(d, u, [(50, 38), (60, 50), (50, 62), (40, 50)], _a(P["gold_d"]))
    _gp_poly(d, u, [(10, 18), (62, 18), (62, 10), (90, 24), (62, 38), (62, 30), (10, 30)], _a(P["vio_l"]))
    _gp_poly(d, u, [(90, 70), (38, 70), (38, 62), (10, 76), (38, 90), (38, 82), (90, 82)], _a(P["green"]))


def _gl_coin(img, d, S, P):
    u = S / 100
    _gp_c(d, u, 50, 50, 46, _a((120, 78, 14)))
    _gp_c(d, u, 50, 50, 41, _a(P["gold_d"]))
    _gp_c(d, u, 50, 50, 35, _a(P["gold"]))
    _gp_c(d, u, 50, 50, 24, None, _a(P["gold_d"]), 5)
    d.arc((16 * u, 16 * u, 84 * u, 84 * u), 200, 290, fill=_a(P["gold_l"]), width=int(6 * u))
    _gp_poly(d, u, [(50, 36), (64, 50), (50, 64), (36, 50)], _a(P["gold_d"]))


def _gl_users(img, d, S, P):
    u = S / 100
    for cx, cy, s, col in ((66, 36, 0.85, P["vio_l"]), (34, 40, 1.0, P["gold"])):
        _gp_c(d, u, cx, cy, 13 * s, _a(col))
        d.pieslice(((cx - 24 * s) * u, (cy + 16 * s) * u, (cx + 24 * s) * u, (cy + 62 * s) * u), 180, 360, fill=_a(col))


def _gl_gem(img, d, S, P):
    u = S / 100
    _gp_poly(d, u, [(22, 14), (78, 14), (94, 38), (50, 90), (6, 38)], _a((90, 200, 255)))
    _gp_poly(d, u, [(6, 38), (94, 38), (50, 90)], _a((52, 150, 232)))
    _gp_poly(d, u, [(22, 14), (36, 38), (50, 14)], _a((190, 238, 255)))
    _gp_poly(d, u, [(50, 14), (64, 38), (78, 14)], _a((140, 214, 255)))


def _gl_ankh(img, d, S, P):
    _draw_ankh(d, S // 2, int(S * 0.55), int(S * 0.8), _a(P["gold"]))


def _draw_rocket(d, u, P):
    """صاروخ واقف (إحداثيات 0..100): الدوران بيتعمل برّه."""
    _gp_poly(d, u, [(38, 52), (22, 76), (40, 68)], _a(P["red"]))
    _gp_poly(d, u, [(62, 52), (78, 76), (60, 68)], _a(P["red"]))
    _gp_poly(d, u, [(50, 6), (63, 24), (65, 58), (57, 72), (43, 72), (35, 58), (37, 24)], _a(P["white"]))
    _gp_poly(d, u, [(50, 6), (63, 24), (37, 24)], _a(P["red"]))
    _gp_c(d, u, 50, 42, 8, _a(P["blue"]), _a((60, 70, 120)), 2.2)
    _gp_poly(d, u, [(43, 73), (57, 73), (50, 97)], _a((255, 140, 40)))
    _gp_poly(d, u, [(46, 73), (54, 73), (50, 88)], _a(P["gold_l"]))


def _gl_rocket(img, d, S, P):
    u = S / 100
    for sx, sy, r in ((16, 24, 3), (82, 18, 2.4), (86, 70, 2.8), (14, 74, 2.2)):
        d.polygon([(x * u, y * u) for x, y in _gp_star(sx, sy, r * 2, 0.25, 4)], fill=_a(P["gold_l"]))
    L, dd = _gp_layer(S)
    _draw_rocket(dd, u, P)
    _gp_rot(img, L, S, -38, dx=2, dy=-2)


def _gl_flip(img, d, S, P):
    u = S / 100
    L, dd = _gp_layer(S)
    _gp_c(dd, u, 50, 54, 36, _a((120, 78, 14)))
    _gp_c(dd, u, 50, 49, 36, _a(P["gold_d"]))
    _gp_c(dd, u, 50, 49, 30, _a(P["gold"]))
    _gp_c(dd, u, 50, 49, 21, None, _a(P["gold_d"]), 3.5)
    dd.polygon([(x * u, y * u) for x, y in _gp_star(50, 49, 13, 0.45, 5)], fill=_a(P["gold_d"]))
    dd.arc((22 * u, 20 * u, 70 * u, 70 * u), 200, 260, fill=_a(P["gold_l"]), width=int(4 * u))
    _gp_rot(img, L, S, -18)
    d.arc((8 * u, 8 * u, 92 * u, 92 * u), 300, 350, fill=_a(P["gold_l"]), width=int(3.4 * u))
    d.arc((8 * u, 8 * u, 92 * u, 92 * u), 120, 170, fill=_a(P["gold_l"]), width=int(3.4 * u))


def _gl_hilo(img, d, S, P):
    u = S / 100
    _gp_rr(d, u, 24, 8, 76, 92, 7, _a(P["white"]), (110, 90, 150, 255), 1.4)
    _gp_poly(d, u, [(50, 15), (66, 36), (34, 36)], _a(P["green"]))
    _gp_poly(d, u, [(50, 85), (66, 64), (34, 64)], _a(P["red"]))
    _gp_text(d, u, 50, 50, "?", 28, _a((60, 30, 120)))


def _gl_door(img, d, S, P):
    """باب مقوّس بإطار دهبي وضوء دافي من جوّه."""
    u = S / 100
    _gp_c(d, u, 50, 36, 31, _a(P["gold"]))
    _gp_rr(d, u, 19, 36, 81, 95, 3, _a(P["gold"]))
    _gp_c(d, u, 50, 37, 25, _a((255, 214, 120)))
    _gp_rr(d, u, 25, 37, 75, 91, 2, _a((255, 214, 120)))
    _gp_c(d, u, 50, 52, 12, _a((255, 244, 200)))
    _gp_poly(d, u, [(25, 91), (44, 85), (44, 30), (25, 40)], _a((120, 72, 30)))
    _gp_c(d, u, 39, 60, 2.4, _a(P["gold_l"]))


_GLYPHS = {
    "flip": _gl_flip, "hilo": _gl_hilo, "rocket": _gl_rocket, "door": _gl_door,
    "slots": _gl_slots, "cards": _gl_cards, "wheel": _gl_wheel, "math": _gl_math, "riddle": _gl_riddle,
    "sequence": _gl_sequence, "memory": _gl_memory, "bulb": _gl_bulb, "lock": _gl_lock, "duel": _gl_duel,
    "camel": _gl_camel, "typing": _gl_typing, "puzzle": _gl_puzzle, "scramble": _gl_scramble, "trivia": _gl_trivia,
    "bomb": _gl_bomb, "revolver": _gl_revolver, "mafia": _gl_mafia, "spy": _gl_spy, "counting": _gl_counting,
    "chain": _gl_chain, "shop": _gl_shop, "gift": _gl_gift, "bank": _gl_bank, "trophy": _gl_trophy,
    "ticket": _gl_ticket, "transfer": _gl_transfer, "coin": _gl_coin, "users": _gl_users, "gem": _gl_gem,
}


@lru_cache(maxsize=96)
def _game_glyph(kind: str, px: int) -> "Image.Image":
    """أيقونة اللعبة بمقاس px×px (شفافة، بظل خفيف). بتترسم بدقة 4x وبتتصغّر."""
    S = px * 4
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    _GLYPHS.get(kind, _gl_ankh)(img, d, S, _GP)
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    shadow.putalpha(img.getchannel("A").filter(ImageFilter.GaussianBlur(S * 0.018)).point(lambda v: int(v * 0.5)))
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.alpha_composite(shadow, (0, int(S * 0.016)))
    out.alpha_composite(img)
    return out.resize((px, px), Image.Resampling.LANCZOS)

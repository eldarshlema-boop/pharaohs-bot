"""كارت نتيجة اللعبة وصالة الألعاب."""
from __future__ import annotations

import io
import math

from pharaohs.cards.bank import _bglow, _fit_cairo, _has_ar, _lux_diag_gradient, get_cairo
from pharaohs.config.core import CARD_SUPERSAMPLE
from pharaohs.cards.base import clean_name, get_logo, shape
from pharaohs.cards.game_glyphs import _game_glyph
from pharaohs.cards.game_scene import (
    GAME_BG_ALPHA,
    GAME_THEMES_ENABLED,
    _GOUT,
    _fmt_coins,
    _game_scene,
    _game_theme,
    _gc_brackets,
    _gc_hex,
    _gc_medal,
    _gc_plaque,
    _gc_round_mask,
    _gt,
    _lerp_rgb,
    _sh,
)
from pharaohs.cards.podium import _ring_avatar
from pharaohs.config.economy import ROB_COOLDOWN
from pharaohs.config.games import (
    BLACKJACK_NAME,
    BRAIN_SOLO_COOLDOWN,
    BRAIN_SOLO_MAX,
    BRAIN_SOLO_MIN,
    COIN_NAME,
    CRASH_NAME,
    DAHLEEZ_NAME,
    DUEL_NAME,
    GAMES_HALL_NAME,
    GAME_CARD_H,
    GAME_CARD_W,
    GAME_COOLDOWN,
    GROUP_GAMES,
    GROUP_LIST_NAME,
    GROUP_LOBBY_SECONDS,
    HILO_NAME,
    MATH_NAME,
    MEMORY_NAME,
    RIDDLE_NAME,
    ROULETTE_NAME,
    SEQUENCE_NAME,
    SLOTS_NAME,
)
from pharaohs.pil_compat import Image, ImageChops, ImageDraw
from pharaohs.utils.embeds import compact_number


def render_game_card(d: dict, avatar_bytes: bytes | None) -> bytes:
    """كارت نتيجة لعبة (1000×500) بطابع السيرفر. d: game, title, outcome(win|lose|push), headline?, detail, name,
    stats=[(label, value, icon, color?)...] (لحد 2)، balance?، badge?. بترجع PNG."""
    k = CARD_SUPERSAMPLE
    W, H = GAME_CARD_W * k, GAME_CARD_H * k
    oc = _GOUT.get(d.get("outcome", "push"), _GOUT["push"])
    col = oc["col"]
    kind = d.get("game", "ankh")
    th = _game_theme(kind)
    acc = th["acc"]
    labc = _lerp_rgb(acc, (255, 255, 255), 0.55)
    if GAME_THEMES_ENABLED:
        img = _game_scene(W, H, k, kind, scrim=(5, 100))
    else:
        img = _lux_diag_gradient((W, H), [(0, (10, 2, 20)), (0.55, (30, 7, 54)), (1, (8, 1, 16))]).convert("RGBA")
        img.putalpha(Image.new("L", (W, H), GAME_BG_ALPHA))
        img.alpha_composite(_gc_hex(W, H, k))
    img.alpha_composite(_bglow((W, H), (225 * k, 245 * k), 175 * k, col, 56, 90 * k))
    img.alpha_composite(_bglow((W, H), (880 * k, 60 * k), 230 * k, th["glow"], 60, 100 * k))

    # الميدالية
    mcx, mcy, R = 225 * k, 238 * k, 150 * k
    _gc_medal(img, mcx, mcy, R, kind, k, th["inner"], th["glow"])
    if d.get("badge"):
        _gc_plaque(img, mcx, mcy + R - 6 * k, str(d["badge"]), k)

    # الأفاتار
    acx, acy = 878 * k, 98 * k
    img.alpha_composite(_bglow((W, H), (acx, acy), 84 * k, col, 90, 32 * k))
    av = _ring_avatar(avatar_bytes, 112 * k, col, 6 * k)
    img.alpha_composite(av, (acx - av.width // 2, acy - av.height // 2))

    dr = ImageDraw.Draw(img)
    nm = shape(clean_name(d.get("name") or "") or "عضو")
    _gt(dr, nm, _fit_cairo(dr, nm, 130 * k, 22 * k, "bold"), (236, 226, 255, 255), cy=178 * k, cx=acx)

    # النصوص
    xr, wmax = 790 * k, 395 * k
    title = shape(clean_name(d.get("title") or "") or "اللعبة")
    _gt(dr, title, _fit_cairo(dr, title, wmax, 28 * k, "regular"), labc + (255,), cy=72 * k, right=xr)
    head = shape(d.get("headline") or oc["head"])
    hf = _fit_cairo(dr, head, wmax, 68 * k, "bold")
    _gt(dr, head, hf, (0, 0, 0, 120), cy=134 * k + 3 * k, right=xr + 2 * k)
    _gt(dr, head, hf, col + (255,), cy=134 * k, right=xr)
    det = shape(clean_name((d.get("detail") or "")[:70]))
    if det:
        _gt(dr, det, _fit_cairo(dr, det, wmax, 30 * k, "regular"), (236, 226, 255, 255), cy=196 * k, right=xr)

    # لوحتين الإحصائيات
    geom = [(695, 950), (420, 675)]
    y0, y1 = 262 * k, 366 * k
    for st, (gx0, gx1) in zip((d.get("stats") or [])[:2], geom):
        label, value, icon = st[0], str(st[1]), st[2]
        vcol = tuple(st[3]) if len(st) > 3 and st[3] else (250, 246, 255)
        x0, x1 = gx0 * k, gx1 * k
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        od.rounded_rectangle((x0, y0, x1, y1), radius=22 * k, fill=(0, 0, 0, 120), outline=tuple(acc) + (120,), width=2 * k)
        od.line((x1 - 6 * k, y0 + 20 * k, x1 - 6 * k, y1 - 20 * k), fill=col + (255,), width=4 * k)
        tile = 70 * k
        tx1 = x1 - 26 * k
        od.rounded_rectangle((tx1 - tile, (y0 + y1) // 2 - tile // 2, tx1, (y0 + y1) // 2 + tile // 2), radius=16 * k,
                             fill=(255, 255, 255, 14), outline=tuple(acc) + (90,), width=k)
        img.alpha_composite(ov)
        gp = 50 * k
        img.alpha_composite(_game_glyph(icon, gp), (tx1 - tile // 2 - gp // 2, (y0 + y1) // 2 - gp // 2))
        tr = tx1 - tile - 14 * k
        lw = tr - (x0 + 14 * k)
        lab = shape(clean_name(label))
        _gt(dr, lab, _fit_cairo(dr, lab, lw, 24 * k, "regular"), labc + (255,), cy=y0 + 33 * k, right=tr)
        val = _sh(value)
        _gt(dr, val, _fit_cairo(dr, val, lw, 44 * k, "bold"), vcol + (255,), cy=y0 + 72 * k, right=tr)

    # الرصيد
    if d.get("balance") is not None:
        bt = shape(f"الرصيد الآن: {_fmt_coins(d['balance'])}")
        bf = _fit_cairo(dr, bt, 330 * k, 28 * k, "bold")
        bw = dr.textlength(bt, font=bf)
        bcx = 685 * k
        _gt(dr, bt, bf, (236, 226, 255, 255), cy=410 * k, cx=bcx - 18 * k)
        gp = 32 * k
        img.alpha_composite(_game_glyph("coin", gp), (int(bcx - 18 * k + bw / 2 + 10 * k), 410 * k - gp // 2))

    # فوتر
    try:
        lg = get_logo(30 * k, 0.9)
        ft = shape("رحلة الفراعنة")
        ff = get_cairo(20 * k, "regular")
        fw = dr.textlength(ft, font=ff)
        total = fw + 12 * k + lg.width
        fx = int((W - total) / 2)
        img.alpha_composite(lg, (fx + int(fw) + 12 * k, 468 * k - lg.height // 2))
        _gt(dr, ft, ff, labc + (190,), cy=468 * k, left=fx)
    except Exception:
        pass

    # إطار وأقواس الأركان
    ImageDraw.Draw(img).rounded_rectangle((4 * k, 4 * k, W - 4 * k, H - 4 * k), radius=34 * k, outline=tuple(acc) + (110,), width=2 * k)
    _gc_brackets(img, k, col)

    out = img.resize((GAME_CARD_W, GAME_CARD_H), Image.Resampling.LANCZOS)
    out.putalpha(ImageChops.multiply(out.getchannel("A"), _gc_round_mask(GAME_CARD_W, GAME_CARD_H, 34)))
    buf = io.BytesIO()
    out.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()


# ───────── صالة الألعاب ─────────
def _games_hall_sections() -> list[tuple[str, tuple, list[tuple[str, str, str, str]]]]:
    """الأقسام بتتبني من ثوابت الأوامر فوق، فلو غيّرت اسم أمر الصورة بتتحدّث لوحدها."""
    cd_solo = f"{int(BRAIN_SOLO_COOLDOWN)}ث"
    cd_duel = f"{int(GAME_COOLDOWN)}ث"

    def lobby(key: str) -> str:
        return f"{int(GROUP_GAMES[key].get('lobby_seconds', GROUP_LOBBY_SECONDS))}ث"

    def gname(key: str) -> str:
        return GROUP_GAMES[key]["name"]

    return [
        ("ألعاب المهارة والتحدي", (255, 205, 90), [
            ("slots", "سلوتس الذاكرة", f"{SLOTS_NAME} 100", cd_solo),
            ("cards", "بلاك جاك المهارة", f"{BLACKJACK_NAME} 100", cd_solo),
            ("wheel", "روليت الأرقام", f"{ROULETTE_NAME} 100", cd_solo),
            ("math", "حساب سريع", f"{MATH_NAME} 100", cd_solo),
            ("riddle", "لغز الفراعنة", f"{RIDDLE_NAME} 100", cd_solo),
            ("sequence", "تحدي المتتاليات", f"{SEQUENCE_NAME} 100", cd_solo),
            ("memory", "حافظ الأرقام", f"{MEMORY_NAME} 100", cd_solo),
            ("lock", "فك القفل", "/rob @عضو", f"{ROB_COOLDOWN // 3600}س"),
            ("duel", "تحدي الأعضاء", f"{DUEL_NAME} @عضو 100", cd_duel),
        ]),
        ("ألعاب الحظ والمغامرة", (255, 150, 80), [
            ("flip", "رمي العملة", f"{COIN_NAME} 100", cd_solo),
            ("hilo", "أعلى أو أقل", f"{HILO_NAME} 100", cd_solo),
            ("rocket", "الصاروخ", f"{CRASH_NAME} 100", cd_solo),
            ("door", "الدهليز", f"{DAHLEEZ_NAME} 100", cd_solo),
        ]),
        ("ألعاب جماعية", (60, 220, 150), [
            ("camel", "سباق الجمال", f"{gname('race')} 100", lobby("race")),
            ("typing", "أسرع واحد", f"{gname('typing')} 100", lobby("typing")),
            ("puzzle", "الفزورة", f"{gname('fazoura')} 100", lobby("fazoura")),
            ("scramble", "فكّك الحروف", f"{gname('scramble')} 100", lobby("scramble")),
            ("trivia", "المسابقة", f"{gname('trivia')} 100", lobby("trivia")),
            ("memory", "اختبار الذاكرة", f"{gname('memory')} 100", lobby("memory")),
            ("bulb", "العبقري", f"{gname('genius')} 100", lobby("genius")),
            ("bomb", "القنبلة الموقوتة", f"{gname('bomb')} 100", lobby("bomb")),
            ("revolver", "الروليت الروسي", f"{gname('russian')} 100", lobby("russian")),
        ]),
        ("استنتاج وألعاب الرومات", (190, 120, 255), [
            ("mafia", "المافيا", f"{gname('mafia')} 100", lobby("mafia")),
            ("spy", "الجاسوس", f"{gname('spy')} 100", lobby("spy")),
            ("trivia", "صراحة وتحدي", f"{gname('truthdare')}", lobby("truthdare")),
            ("chain", "كت تويت", f"{gname('kuttweet')} تويت", lobby("kuttweet")),
            ("counting", "روم العداد", "/counting", "فوري"),
            ("chain", "جملة ورا جملة", "/chain", "فوري"),
        ]),
        ("الاقتصاد والمغامرة", (255, 120, 120), [
            ("shop", "المتجر", "/shop", "فوري"),
            ("gift", "الهدية اليومية", "/daily", "24س"),
            ("bank", "بنك الفراعنة", "/bank info", "فوري"),
            ("trophy", "المتصدرين", "/top", "فوري"),
            ("ticket", "السحب الأسبوعي", "/draw", "أسبوعي"),
            ("transfer", "تحويل عملات", "/transfer", "فوري"),
        ]),
    ]


def _draw_cmd_k(d, x_right: float, cy: float, cmd: str, max_w: float, size: int, c_first: tuple, c_rest: tuple, k: int) -> None:
    """أمر مكتوب بكلمات من اليمين للشمال (العربي واللاتيني والأرقام كل واحد لوحده عشان الترتيب ميتلخبطش)."""
    tokens = cmd.split()
    gap = 9 * k
    for sz in range(size, 11 * k, -k):
        font = get_cairo(sz, "bold")
        shaped = [shape(t) for t in tokens]
        if sum(d.textlength(t, font=font) for t in shaped) + gap * (len(shaped) - 1) <= max_w:
            break
    x = x_right
    for i, t in enumerate(shaped):
        w = _gt(d, t, font, c_first if i == 0 else c_rest, cy=cy, right=x)
        x -= w + gap


def render_games_hall() -> bytes:
    """صورة «صالة الألعاب» بتصميم هادي واحترافي: خلفية داكنة نظيفة، مربعات مسطّحة (أيقونة + اسم + أمر + مدة)،
    ولون دهبي واحد للأوامر. بتترسم مرة وبتتخزّن."""
    k = CARD_SUPERSAMPLE
    sections = _games_hall_sections()
    TW, TH, GAP, ROW_GAP, MARGIN = 290, 86, 15, 13, 50
    W0, TOP = 1000, 178
    GOLD, WHITE, MUTED = (255, 205, 90), (248, 244, 255), (176, 164, 205)

    def section_h(n: int) -> int:
        return 62 + math.ceil(n / 3) * (TH + ROW_GAP) - ROW_GAP + 30

    H0 = TOP + sum(section_h(len(t)) for _, _, t in sections) + 40
    W, H = W0 * k, H0 * k

    img = _lux_diag_gradient((W, H), [(0, (12, 5, 24)), (0.5, (19, 8, 36)), (1, (10, 4, 20))]).convert("RGBA")
    img.putalpha(Image.new("L", (W, H), GAME_BG_ALPHA))
    if GAME_BG_ALPHA > 0:
        img.alpha_composite(_bglow((W, H), (W // 2, 40 * k), 420 * k, (150, 50, 230), 46, 160 * k))
    dr = ImageDraw.Draw(img, "RGBA")   # RGBA: الشفافية بتتمزج مع الخلفية بدل ما تستبدلها

    # الهيدر: لوجو + عنوان في النص
    title = shape(GAMES_HALL_NAME)
    tf = get_cairo(60 * k, "bold")
    tw = dr.textlength(title, font=tf)
    try:
        lg = get_logo(66 * k, 1.0)
    except Exception:
        lg = None
    total = tw + ((lg.width + 18 * k) if lg else 0)
    rx = W / 2 + total / 2
    if lg:
        img.alpha_composite(lg, (int(rx - lg.width), 46 * k))
        rx -= lg.width + 18 * k
    _gt(dr, title, tf, WHITE + (255,), cy=79 * k, right=rx)
    sub = shape("اكتب اسم اللعبة مباشرة في الشات")
    _gt(dr, sub, get_cairo(23 * k, "regular"), MUTED + (255,), cy=132 * k, cx=W / 2)
    for x in range(int(W * 0.22), int(W * 0.78)):   # خط رفيع بيتلاشى على الأطراف
        t = abs((x / W) - 0.5) / 0.28
        dr.line((x, 158 * k, x, 158 * k + k), fill=GOLD + (int(120 * (1 - t ** 2)),), width=1)

    y = TOP
    for head, acc, tiles in sections:
        # عنوان القسم: شريطة صغيرة بلون القسم + اسم + خط خفيف
        bx1 = (W0 - MARGIN) * k
        dr.rounded_rectangle((bx1 - 6 * k, (y + 8) * k, bx1, (y + 38) * k), radius=3 * k, fill=tuple(acc) + (255,))
        hw = _gt(dr, shape(head), get_cairo(31 * k, "bold"), WHITE + (255,), cy=(y + 23) * k, right=bx1 - 16 * k)
        lx1, lx0 = bx1 - 16 * k - hw - 18 * k, MARGIN * k
        for xx in range(int(lx0), int(lx1)):
            t = (xx - lx0) / max(lx1 - lx0, 1)
            dr.line((xx, (y + 23) * k, xx, (y + 23) * k + k), fill=(255, 255, 255, int(46 * t)), width=1)
        y += 62
        for i, (glyph, name, cmd, meta) in enumerate(tiles):
            cmd = cmd.lstrip(".")
            row, col = divmod(i, 3)
            tx1 = W0 - MARGIN - col * (TW + GAP)
            tx0 = tx1 - TW
            ty0 = y + row * (TH + ROW_GAP)
            gacc = _game_theme(glyph)["acc"]
            # المربع: سطح مسطّح بحد خفيف
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(ov).rounded_rectangle((tx0 * k, ty0 * k, tx1 * k, (ty0 + TH) * k), radius=22 * k,
                                                 fill=(255, 255, 255, 11), outline=(255, 255, 255, 30), width=k)
            img.alpha_composite(ov)
            # لوحة الأيقونة بلمسة خفيفة من لون اللعبة
            isz = 62
            ix1 = tx1 - 12
            ix0 = ix1 - isz
            iy0 = ty0 + (TH - isz) // 2
            plate = Image.new("RGBA", (isz * k * 2, isz * k * 2), (0, 0, 0, 0))
            ImageDraw.Draw(plate).rounded_rectangle((0, 0, isz * k * 2 - 1, isz * k * 2 - 1), radius=18 * k * 2,
                                                    fill=tuple(int(c * 0.20) + 12 for c in gacc) + (255,))
            img.alpha_composite(plate.resize((isz * k, isz * k), Image.Resampling.LANCZOS), (ix0 * k, iy0 * k))
            gp = 46 * k
            img.alpha_composite(_game_glyph(glyph, gp), (ix0 * k + (isz * k - gp) // 2, iy0 * k + (isz * k - gp) // 2))
            # الاسم + الأمر
            nr = (ix0 - 14) * k
            nt = shape(name)
            _gt(dr, nt, _fit_cairo(dr, nt, nr - (tx0 + 16) * k, 25 * k, "bold"), WHITE + (255,), cy=(ty0 + 31) * k, right=nr)
            _draw_cmd_k(dr, nr, (ty0 + 61) * k, cmd, nr - (tx0 + 66) * k, 20 * k, GOLD + (255,), MUTED + (255,), k)
            # المدة (ساعة صغيرة + نص) على الشمال
            cx0, cy0 = (tx0 + 24) * k, (ty0 + 62) * k
            lw = max(1, int(1.5 * k))
            dr.ellipse((cx0 - 6 * k, cy0 - 6 * k, cx0 + 6 * k, cy0 + 6 * k), outline=MUTED + (150,), width=lw)
            dr.line((cx0, cy0, cx0, cy0 - 3.5 * k), fill=MUTED + (150,), width=lw)
            dr.line((cx0, cy0, cx0 + 2.5 * k, cy0 + 1.5 * k), fill=MUTED + (150,), width=lw)
            _gt(dr, shape(meta), get_cairo(16 * k, "regular"), MUTED + (170,), cy=cy0, left=cx0 + 11 * k)
        y += section_h(len(tiles)) - 62

    ftoks = [shape(t) if _has_ar(t) else t for t in f"الرهان الفردي من {BRAIN_SOLO_MIN} لـ {compact_number(BRAIN_SOLO_MAX)} • اكتب /help لكل الأوامر".split()]
    ffont = get_cairo(20 * k, "regular")
    fgap = 7 * k
    ftotal = sum(dr.textlength(t, font=ffont) for t in ftoks) + fgap * (len(ftoks) - 1)
    fx = W / 2 + ftotal / 2
    for t in ftoks:
        fx -= _gt(dr, t, ffont, MUTED + (200,), cy=(H0 - 28) * k, right=fx) + fgap

    dr.rounded_rectangle((3 * k, 3 * k, W - 3 * k, H - 3 * k), radius=36 * k, outline=(255, 255, 255, 28), width=2 * k)
    out = img.resize((W0, H0), Image.Resampling.LANCZOS)
    out.putalpha(ImageChops.multiply(out.getchannel("A"), _gc_round_mask(W0, H0, 36)))
    buf = io.BytesIO()
    out.save(buf, format="PNG", compress_level=4)
    return buf.getvalue()


# ───────── إرسال الكروت وربطها بالألعاب ─────────
SOLO_GLYPH = {
    RIDDLE_NAME: "riddle", SEQUENCE_NAME: "sequence", MEMORY_NAME: "memory", SLOTS_NAME: "slots",
    BLACKJACK_NAME: "cards", ROULETTE_NAME: "wheel", MATH_NAME: "math",
    COIN_NAME: "flip", HILO_NAME: "hilo", CRASH_NAME: "rocket", DAHLEEZ_NAME: "door",
}


GROUP_GLYPH = {
    "race": "camel", "bomb": "bomb", "typing": "typing", "russian": "revolver", "fazoura": "puzzle",
    "scramble": "scramble", "trivia": "trivia", "memory": "memory", "mafia": "mafia", "spy": "spy", "truthdare": "trivia", "kuttweet": "chain", "genius": "bulb",
}


GAMES_LIST_ALIASES = {GROUP_LIST_NAME, "ألعاب", "الالعاب", "الألعاب"}   # كلها بتفتح صالة الألعاب


_HALL_CACHE: dict[str, bytes] = {}

"""صور الروليت الروسي 🔫 (PIL بس) بخطوط البوت ودوال التشكيل بتاعته.

  render_russian_banner()                       بانر اللعبة (مقدمة)
  render_russian_wheel(names, ...)              عجلة اللاعبين + المؤشر (اللي طلع بيتعلّم)
  render_russian_winner(name, avatar_bytes)     كارت الناجي الأخير
  render_russian_spin(names, target, avatars)   GIF: العجلة بتلف وتقف وشريحة اللي طلع بتختفي

كلهم بيرجّعوا bytes (PNG أو GIF). الرسم بياخد وقت CPU فاستدعيهم من `render_limited` أو asyncio.to_thread.
الخط والتشكيل والتنضيف من `cards/base.py` (get_font / shape / clean_name) عشان يطلعوا بنفس شكل باقي الكروت.
"""
from __future__ import annotations

import io
import math
from functools import lru_cache

from pharaohs.cards.base import clean_name, get_font, shape
from pharaohs.pil_compat import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

# ═════════════════════════════ إعدادات ═════════════════════════════
BRAND = "PHARAOHS"            # الكلمة الصغيرة اللي فوق البانر

# ألوان (بنفس روح صور World Games: عنابي غامق + وردي فاتح)
BG_DARK = (22, 4, 9)
BG_MID = (58, 10, 22)
BG_LIGHT = (96, 20, 36)
ROSE = (240, 200, 204)
ROSE_SOFT = (232, 170, 176)
RED_D = (122, 38, 46)
RED_M = (178, 88, 94)
RED_L = (234, 196, 198)
INK = (255, 240, 240)

# ═════════════════════════════ خطوط ونصوص ═════════════════════════════
def _font(size: int):
    return get_font(size, "bold")


def _shape(text: str) -> str:
    """تشكيل العربي وترتيبه (نفس دالة باقي كروت البوت)."""
    return shape(text)


def clean_player_name(name: str, limit: int = 14) -> str:
    """اسم اللاعب جاهز للرسم: الحروف المزخرفة (𝑭𝑹 → FR) بتتحوّل والرموز اللي الخط مش بيرسمها بتتشال."""
    name = clean_name(name or "").strip() or "لاعب"
    return name if len(name) <= limit else name[: limit - 1] + "…"


def _fit(text: str, max_w: int, start: int, minimum: int = 14):
    shaped = _shape(text)
    size = start
    while size > minimum:
        f = _font(size)
        if f.getlength(shaped) <= max_w:
            return f
        size -= 2
    return _font(minimum)


# ═════════════════════════════ أدوات رسم ═════════════════════════════
def _lerp(a: tuple, b: tuple, t: float) -> tuple:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


def _diag(size: tuple[int, int], c_a: tuple, c_b: tuple, c_mid: tuple | None = None) -> Image.Image:
    """تدرّج قطري نضيف (من فوق شمال لتحت يمين) بـ PIL بس."""
    w, h = size
    gx = Image.linear_gradient("L").rotate(90).resize((w, h), Image.BILINEAR)
    gy = Image.linear_gradient("L").resize((w, h), Image.BILINEAR)
    t = ImageChops.add(gx, gy, scale=2)
    return ImageOps.colorize(t, black=c_a, white=c_b, mid=c_mid).convert("RGBA")


def _bg(size: tuple[int, int]) -> Image.Image:
    """خلفية عنابي: تدرّج قطري + إضاءة ناعمة في النص + فينيت."""
    w, h = size
    base = _diag((w, h), BG_LIGHT, BG_DARK, BG_MID)
    rad = Image.radial_gradient("L").resize((int(w * 1.3), int(h * 1.5)))
    rad = ImageOps.invert(rad)
    light = Image.new("RGBA", rad.size, (150, 34, 54, 0))
    light.putalpha(rad.point(lambda v: int(v * 0.55)))
    base.alpha_composite(light, (int(w * 0.5 - rad.width * 0.5), int(h * 0.55 - rad.height * 0.5)))
    vig = Image.radial_gradient("L").resize((w, h))
    vm = Image.new("RGBA", (w, h), (0, 0, 0, 255))
    vm.putalpha(vig.point(lambda v: max(0, int((v - 110) * 1.5))))
    base.alpha_composite(vm)
    return base


def _glow(img: Image.Image, layer: Image.Image, radius: float, strength: float = 1.0) -> None:
    g = layer.filter(ImageFilter.GaussianBlur(radius))
    if strength != 1.0:
        a = g.getchannel("A").point(lambda v: min(255, int(v * strength)))
        g.putalpha(a)
    img.alpha_composite(g)
    img.alpha_composite(layer)


def _sparkle(img: Image.Image, cx: float, cy: float, r: float, color=ROSE) -> None:
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    k = r * 0.16
    pts = [(cx, cy - r), (cx + k, cy - k), (cx + r, cy), (cx + k, cy + k),
           (cx, cy + r), (cx - k, cy + k), (cx - r, cy), (cx - k, cy - k)]
    d.polygon(pts, fill=color + (255,))
    _glow(img, layer, r * 0.5)


def _text_glow(img: Image.Image, xy: tuple[float, float], text: str, font, fill=INK,
               glow=(255, 120, 140), blur=14, anchor="mm", glow_strength=0.9) -> None:
    shaped = _shape(text)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).text(xy, shaped, font=font, fill=glow + (255,), anchor=anchor)
    g = layer.filter(ImageFilter.GaussianBlur(blur))
    g.putalpha(g.getchannel("A").point(lambda v: min(255, int(v * glow_strength * 1.6))))
    img.alpha_composite(g)
    ImageDraw.Draw(img).text(xy, shaped, font=font, fill=fill + (255,), anchor=anchor)


def _circle_mask(size: int, ss: int = 4) -> Image.Image:
    m = Image.new("L", (size * ss, size * ss), 0)
    ImageDraw.Draw(m).ellipse((0, 0, size * ss - 1, size * ss - 1), fill=255)
    return m.resize((size, size), Image.LANCZOS)


def _avatar(data: bytes | None, size: int) -> Image.Image | None:
    if not data:
        return None
    try:
        im = Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:
        return None
    im = ImageOps.fit(im, (size, size), Image.LANCZOS)
    im.putalpha(_circle_mask(size))
    return im


def _metal_disc(size: int, c_light, c_dark) -> Image.Image:
    """قرص معدني: تدرّج قطري + لمعة."""
    disc = _diag((size, size), c_light, c_dark)
    disc.putalpha(_circle_mask(size))
    return disc


def _draw_cylinder(img: Image.Image, cx: float, cy: float, R: float, bullet_idx: int | None = 0,
                   rotation: float = 0.0, hub_star: bool = True) -> None:
    """اسطوانة مسدس (6 خانات). bullet_idx = رقم الخانة اللي فيها الرصاصة (None = من غير رصاصة)."""
    S = int(R * 2.5)   # هامش زيادة عشان الظل المبلّر ميتقصش
    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    c = S / 2
    # ظل
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((c - R, c - R + R * 0.06, c + R, c + R + R * 0.06), fill=(0, 0, 0, 170))
    layer.alpha_composite(sh.filter(ImageFilter.GaussianBlur(R * 0.05)))
    # الجسم المعدني
    body = _metal_disc(int(R * 2), (255, 232, 230), (112, 34, 46))
    layer.alpha_composite(body, (int(c - R), int(c - R)))
    d = ImageDraw.Draw(layer)
    d.ellipse((c - R, c - R, c + R, c + R), outline=(255, 232, 232, 235), width=max(2, int(R * 0.018)))
    d.ellipse((c - R * 0.965, c - R * 0.965, c + R * 0.965, c + R * 0.965), outline=(70, 14, 24, 210), width=max(2, int(R * 0.012)))
    d.ellipse((c - R * 0.86, c - R * 0.86, c + R * 0.86, c + R * 0.86), outline=(86, 20, 32, 150), width=max(2, int(R * 0.012)))
    # حلقة داخلية غامقة (حوالين المحور)
    hub_r = R * 0.27
    d.ellipse((c - R * 0.34, c - R * 0.34, c + R * 0.34, c + R * 0.34), fill=(60, 12, 22, 255), outline=(255, 214, 218, 230), width=max(2, int(R * 0.014)))
    # الخانات
    ch_r = R * 0.235
    ch_d = R * 0.60
    for i in range(6):
        a = math.radians(-90 + rotation + i * 60)
        x, y = c + math.cos(a) * ch_d, c + math.sin(a) * ch_d
        # حز خارجي (flute) بين الخانات
        fa = a + math.radians(30)
        fx, fy = c + math.cos(fa) * R * 0.93, c + math.sin(fa) * R * 0.93
        d.ellipse((fx - R * 0.05, fy - R * 0.05, fx + R * 0.05, fy + R * 0.05), fill=(58, 12, 22, 255), outline=(255, 226, 226, 200), width=max(1, int(R * 0.008)))
        # الفتحة
        d.ellipse((x - ch_r * 1.12, y - ch_r * 1.12, x + ch_r * 1.12, y + ch_r * 1.12), fill=(255, 226, 228, 255))
        hole = Image.radial_gradient("L").resize((int(ch_r * 2), int(ch_r * 2)))
        hole_img = ImageOps.colorize(ImageOps.invert(hole), black=(70, 16, 26), white=(6, 1, 3)).convert("RGBA")
        hole_img.putalpha(_circle_mask(int(ch_r * 2)))
        layer.alpha_composite(hole_img, (int(x - ch_r), int(y - ch_r)))
        d = ImageDraw.Draw(layer)
        d.arc((x - ch_r, y - ch_r, x + ch_r, y + ch_r), 200, 320, fill=(120, 30, 44, 255), width=max(2, int(R * 0.016)))
        if bullet_idx is not None and i == bullet_idx:
            br = ch_r * 0.80
            cas = _metal_disc(int(br * 2), (255, 236, 214), (176, 92, 70))
            layer.alpha_composite(cas, (int(x - br), int(y - br)))
            d = ImageDraw.Draw(layer)
            d.ellipse((x - br, y - br, x + br, y + br), outline=(255, 244, 232, 255), width=max(2, int(R * 0.012)))
            d.ellipse((x - br * 0.55, y - br * 0.55, x + br * 0.55, y + br * 0.55), fill=(150, 30, 44, 255), outline=(255, 214, 200, 255), width=max(2, int(R * 0.01)))
            d.ellipse((x - br * 0.18, y - br * 0.18, x + br * 0.18, y + br * 0.18), fill=(255, 226, 214, 255))
    if hub_star:
        k = hub_r * 0.22
        pts = [(c, c - hub_r * 0.85), (c + k, c - k), (c + hub_r * 0.85, c), (c + k, c + k),
               (c, c + hub_r * 0.85), (c - k, c + k), (c - hub_r * 0.85, c), (c - k, c - k)]
        d.polygon(pts, fill=(255, 226, 228, 255))
    img.alpha_composite(layer, (int(cx - c), int(cy - c)))


def _to_png(img: Image.Image, final_size: tuple[int, int]) -> bytes:
    out = img.convert("RGB").resize(final_size, Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG", compress_level=4)
    return buf.getvalue()


# ═════════════════════════════ 1) بانر الغرفة ═════════════════════════════
@lru_cache(maxsize=4)   # البانر ثابت، بيترسم مرة واحدة بس
def render_russian_banner(subtitle: str = "اضغط على زر دخول لتبدأ اللعبة", title: str = "روليت روسي") -> bytes:
    W, H, S = 1280, 720, 2
    w, h = W * S, H * S
    img = _bg((w, h))

    # سحب ضبابية تحت
    fog = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fog)
    for x, y, rx, ry, a in [(0.08, 1.02, 0.30, 0.20, 90), (0.50, 1.08, 0.40, 0.16, 70), (0.95, 1.0, 0.32, 0.22, 90)]:
        fd.ellipse((w * (x - rx), h * (y - ry), w * (x + rx), h * (y + ry)), fill=(214, 120, 132, a))
    img.alpha_composite(fog.filter(ImageFilter.GaussianBlur(70 * S)))

    # إطار رفيع
    d = ImageDraw.Draw(img)
    m = 22 * S
    d.rounded_rectangle((m, m, w - m, h - m), radius=28 * S, outline=ROSE + (110,), width=2 * S)

    # البراند فوق + تاج
    f_brand = _font(22 * S)
    brand = "  ".join(BRAND)
    _text_glow(img, (w / 2 + 6 * S, 58 * S), brand, f_brand, fill=ROSE, glow=(255, 130, 150), blur=8 * S, glow_strength=0.5)
    d = ImageDraw.Draw(img)
    bw = f_brand.getlength(brand)
    for sgn in (-1, 1):
        x0 = w / 2 + sgn * (bw / 2 + 26 * S)
        d.line((x0, 58 * S, x0 + sgn * 170 * S, 58 * S), fill=ROSE + (130,), width=2 * S)
    # تاج صغير
    cx, cy = w / 2, 24 * S
    crown = [(cx - 16 * S, cy + 12 * S), (cx - 20 * S, cy - 4 * S), (cx - 8 * S, cy + 4 * S), (cx, cy - 10 * S),
             (cx + 8 * S, cy + 4 * S), (cx + 20 * S, cy - 4 * S), (cx + 16 * S, cy + 12 * S)]
    d.polygon(crown, fill=ROSE + (255,))

    # الاسطوانة (يسار)
    ccx, ccy, R = 360 * S, 392 * S, 238 * S
    # مدارات متوهجة
    orbit = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    for rx, ry, ang, wd in [(1.28, 0.42, -24, 5), (1.18, 0.34, 18, 3)]:
        o = Image.new("RGBA", (int(R * 3), int(R * 3)), (0, 0, 0, 0))
        oc = o.width / 2
        ImageDraw.Draw(o).ellipse((oc - R * rx, oc - R * ry, oc + R * rx, oc + R * ry), outline=ROSE + (235,), width=wd * S)
        o = o.rotate(ang, resample=Image.BICUBIC)
        orbit.alpha_composite(o, (int(ccx - oc), int(ccy - oc)))
    _glow(img, orbit, 10 * S, 0.8)
    # هالة خلف الاسطوانة
    halo = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse((ccx - R * 1.05, ccy - R * 1.05, ccx + R * 1.05, ccy + R * 1.05), fill=(255, 90, 110, 70))
    img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(40 * S)))
    _draw_cylinder(img, ccx, ccy, R, bullet_idx=0)
    # مؤشر فوق
    tri = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    td = ImageDraw.Draw(tri)
    ty = ccy - R - 6 * S
    td.polygon([(ccx - 34 * S, ty - 40 * S), (ccx + 34 * S, ty - 40 * S), (ccx, ty + 22 * S)], fill=(250, 214, 216, 255), outline=(120, 30, 42, 255))
    _glow(img, tri, 8 * S, 0.9)
    for sx, sy, sr in [(95, 175, 26), (610, 120, 18), (120, 640, 14), (590, 600, 12)]:
        _sparkle(img, sx * S, sy * S, sr * S)

    # اللوحة اليمين: العنوان
    panel = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    box = (676 * S, 208 * S, 1226 * S, 372 * S)
    pd.rounded_rectangle(box, radius=82 * S, fill=(44, 8, 18, 210), outline=ROSE + (235,), width=3 * S)
    pd.rounded_rectangle((box[0] + 9 * S, box[1] + 9 * S, box[2] - 9 * S, box[3] - 9 * S), radius=74 * S, outline=ROSE_SOFT + (80,), width=1 * S)
    _glow(img, panel, 14 * S, 0.7)
    tcx, tcy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    f_title = _fit(title, int((box[2] - box[0]) * 0.80), 104 * S, 40 * S)
    _text_glow(img, (tcx, tcy), title, f_title, fill=INK, glow=(255, 100, 130), blur=16 * S)

    # اللوحة التانية: العنوان الفرعي
    sub = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sub)
    box2 = (700 * S, 412 * S, 1202 * S, 488 * S)
    sd.rounded_rectangle(box2, radius=38 * S, fill=(44, 8, 18, 200), outline=ROSE_SOFT + (210,), width=2 * S)
    _glow(img, sub, 8 * S, 0.6)
    f_sub = _fit(subtitle, int((box2[2] - box2[0]) * 0.80), 36 * S, 20 * S)
    _text_glow(img, ((box2[0] + box2[2]) / 2 + 14 * S, (box2[1] + box2[3]) / 2), subtitle, f_sub, fill=ROSE, glow=(255, 120, 140), blur=6 * S, glow_strength=0.5)
    _sparkle(img, box2[0] + 36 * S, (box2[1] + box2[3]) / 2, 16 * S)

    # سطر صغير تحت
    f_small = _font(20 * S)
    _text_glow(img, (951 * S, 560 * S), "R U S S I A N   R O U L E T T E", f_small, fill=ROSE_SOFT, glow=(255, 110, 130), blur=6 * S, glow_strength=0.35)
    d = ImageDraw.Draw(img)
    for sgn in (-1, 1):
        d.line((951 * S + sgn * 205 * S, 560 * S, 951 * S + sgn * 255 * S, 560 * S), fill=ROSE + (120,), width=2 * S)

    return _to_png(img, (W, H))


# ═════════════════════════════ 2) عجلة اللاعبين ═════════════════════════════
def render_russian_wheel(names: list[str], pointer: int = 0, out: set[int] | None = None,
                         avatar_bytes: bytes | None = None, caption: str = "", sub_caption: str = "") -> bytes:
    """names: كل اللاعبين اللي كانوا في الجولة. pointer: رقم اللي المؤشر واقف عليه (اللي طلع).
    out: أرقام اللي طلعوا (بيتلوّنوا رمادي وعليهم علامة ✕). avatar_bytes: صورة اللاعب اللي في النص."""
    out = out or set()
    n = max(1, len(names))
    W, H, S = 900, 1050, 2
    w, h = W * S, H * S
    img = _bg((w, h))
    d = ImageDraw.Draw(img)
    cx, cy = w / 2, 470 * S
    R = 410 * S

    # هالة
    halo = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse((cx - R * 1.04, cy - R * 1.04, cx + R * 1.04, cy + R * 1.04), fill=(255, 80, 100, 80))
    img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(40 * S)))

    # الإطار الخارجي بالمسامير
    rim = _metal_disc(int(R * 2), (92, 22, 32), (30, 6, 12))
    img.alpha_composite(rim, (int(cx - R), int(cy - R)))
    d = ImageDraw.Draw(img)
    d.ellipse((cx - R, cy - R, cx + R, cy + R), outline=ROSE + (200,), width=3 * S)
    studs = 36
    for i in range(studs):
        a = math.radians(i * 360 / studs)
        sx, sy = cx + math.cos(a) * R * 0.955, cy + math.sin(a) * R * 0.955
        r = 5.5 * S
        d.ellipse((sx - r, sy - r, sx + r, sy + r), fill=ROSE_SOFT + (255,), outline=(70, 14, 24, 255))

    # الشرائح
    Rw = R * 0.915
    step = 360 / n
    palette = [RED_D, RED_L, RED_M] if n % 2 == 0 else [RED_D, RED_M, RED_L]
    cols = [palette[i % 2] if n % 2 == 0 else palette[i % 3] for i in range(n)]
    if n % 2 == 1 and n > 1 and cols[-1] == cols[0]:
        cols[-1] = RED_M if cols[0] != RED_M else RED_L
    wheel = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wheel)
    box = (cx - Rw, cy - Rw, cx + Rw, cy + Rw)
    for i in range(n):
        start = 270 + (i - pointer) * step - step / 2
        col = (44, 30, 32) if i in out else cols[i]
        if n == 1:
            wd.ellipse(box, fill=col + (255,))
        else:
            wd.pieslice(box, start, start + step, fill=col + (255,), outline=(60, 14, 22, 255), width=3 * S)
    # لمعة خفيفة على العجلة
    shine = Image.radial_gradient("L").resize((int(Rw * 2), int(Rw * 2)))
    sh = Image.new("RGBA", shine.size, (255, 255, 255, 0))
    sh.putalpha(ImageChops.multiply(ImageOps.invert(shine).point(lambda v: int(v * 0.13)), _circle_mask(shine.width)))
    wheel.alpha_composite(sh, (int(cx - Rw), int(cy - Rw)))
    img.alpha_composite(wheel)

    # الأسماء على الأنصاف
    r0, r1 = Rw * 0.36, Rw * 0.94
    L = int(r1 - r0)
    for i, raw in enumerate(names):
        name = clean_player_name(raw)
        mid = 270 + (i - pointer) * step      # زاوية مركز الشريحة (PIL: مع عقارب الساعة من الشرق)
        flip = math.cos(math.radians(mid)) < 0
        seg_h = max(34 * S, int(2 * math.pi * (r0 + r1) / 2 * step / 360 * 0.62)) if n > 1 else 60 * S
        seg_h = min(seg_h, 74 * S)
        is_out = i in out
        light_bg = (not is_out) and cols[i] == RED_L
        fill = (150, 140, 140) if is_out else ((74, 14, 26) if light_bg else INK)
        f = _fit(name, int(L * 0.94), int(seg_h * 0.62), 16 * S)
        lay = Image.new("RGBA", (L, int(seg_h)), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        shaped = _shape(name)
        if flip:
            ld.text((6 * S, seg_h / 2), shaped, font=f, fill=fill + (255,), anchor="lm")
        else:
            ld.text((L - 6 * S, seg_h / 2), shaped, font=f, fill=fill + (255,), anchor="rm")
        if is_out:
            tw = min(L * 0.94, f.getlength(shaped))
            x0 = (6 * S) if flip else (L - 6 * S - tw)
            ld.line((x0, seg_h / 2, x0 + tw, seg_h / 2), fill=(214, 70, 80, 255), width=3 * S)
        rot = lay.rotate(-mid + (180 if flip else 0), expand=True, resample=Image.BICUBIC)
        rad = math.radians(mid)
        mx = cx + math.cos(rad) * (r0 + r1) / 2
        my = cy + math.sin(rad) * (r0 + r1) / 2
        img.alpha_composite(rot, (int(mx - rot.width / 2), int(my - rot.height / 2)))

    # المحور اللي في النص (صورة اللاعب أو الاسطوانة)
    hub = R * 0.255
    hl = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hl)
    hd.ellipse((cx - hub * 1.14, cy - hub * 1.14, cx + hub * 1.14, cy + hub * 1.14), fill=(30, 6, 12, 255), outline=ROSE + (255,), width=5 * S)
    _glow(img, hl, 9 * S, 0.8)
    av = _avatar(avatar_bytes, int(hub * 2))
    if av is not None:
        img.alpha_composite(av, (int(cx - hub), int(cy - hub)))
    else:
        _draw_cylinder(img, cx, cy, hub * 0.98, bullet_idx=None if out else 0, hub_star=True)

    # المؤشر
    pl = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pl)
    py0 = cy - R - 10 * S
    pcol = (252, 100, 112) if out else (250, 224, 224)
    pd.polygon([(cx - 36 * S, py0), (cx + 36 * S, py0), (cx, py0 + 74 * S)], fill=pcol + (255,), outline=(96, 22, 34, 255))
    _glow(img, pl, 9 * S, 0.9)

    # شريط العنوان تحت
    if caption:
        bar = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        bd = ImageDraw.Draw(bar)
        two = bool(sub_caption)
        bx = (70 * S, 900 * S, 830 * S, (1018 if two else 984) * S)
        bd.rounded_rectangle(bx, radius=(48 if two else 40) * S, fill=(44, 8, 18, 215), outline=ROSE + (220,), width=3 * S)
        _glow(img, bar, 10 * S, 0.6)
        f_cap = _fit(caption, int((bx[2] - bx[0]) * 0.86), 40 * S, 20 * S)
        cap_y = (bx[1] + 46 * S) if two else (bx[1] + bx[3]) / 2
        _text_glow(img, (w / 2, cap_y), caption, f_cap, fill=INK, glow=(255, 100, 130), blur=8 * S, glow_strength=0.5)
        if two:
            f_sc = _fit(sub_caption, int((bx[2] - bx[0]) * 0.86), 26 * S, 16 * S)
            _text_glow(img, (w / 2, bx[3] - 36 * S), sub_caption, f_sc, fill=ROSE_SOFT, glow=(255, 110, 130), blur=5 * S, glow_strength=0.3)

    return _to_png(img, (W, H))


# ═════════════════════════════ 3) كارت الناجي الأخير ═════════════════════════════
def render_russian_winner(name: str, avatar_bytes: bytes | None = None,
                          title: str = "الناجي الأخير", subtitle: str = "كسب الروليت الروسي") -> bytes:
    W, H, S = 1100, 600, 2
    w, h = W * S, H * S
    img = _bg((w, h))
    d = ImageDraw.Draw(img)
    m = 20 * S
    d.rounded_rectangle((m, m, w - m, h - m), radius=28 * S, outline=ROSE + (110,), width=2 * S)

    # أشعة
    rays = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rays)
    cx, cy = 330 * S, 320 * S
    for k in range(14):
        a = math.radians(k * 360 / 14)
        a2 = a + math.radians(9)
        rd.polygon([(cx, cy), (cx + math.cos(a) * 900 * S, cy + math.sin(a) * 900 * S),
                    (cx + math.cos(a2) * 900 * S, cy + math.sin(a2) * 900 * S)], fill=(255, 150, 160, 22))
    img.alpha_composite(rays.filter(ImageFilter.GaussianBlur(3 * S)))

    # الصورة الدايرية
    ring_r = 150 * S
    halo = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse((cx - ring_r * 1.2, cy - ring_r * 1.2, cx + ring_r * 1.2, cy + ring_r * 1.2), fill=(255, 90, 110, 100))
    img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(34 * S)))
    rl = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rld = ImageDraw.Draw(rl)
    rld.ellipse((cx - ring_r - 10 * S, cy - ring_r - 10 * S, cx + ring_r + 10 * S, cy + ring_r + 10 * S), outline=ROSE + (255,), width=6 * S)
    rld.ellipse((cx - ring_r - 26 * S, cy - ring_r - 26 * S, cx + ring_r + 26 * S, cy + ring_r + 26 * S), outline=ROSE_SOFT + (120,), width=2 * S)
    _glow(img, rl, 9 * S, 0.8)
    av = _avatar(avatar_bytes, int(ring_r * 2))
    if av is not None:
        img.alpha_composite(av, (int(cx - ring_r), int(cy - ring_r)))
    else:
        ph = Image.new("RGBA", (int(ring_r * 2), int(ring_r * 2)), (40, 8, 16, 255))
        ph.putalpha(_circle_mask(int(ring_r * 2)))
        img.alpha_composite(ph, (int(cx - ring_r), int(cy - ring_r)))
        _draw_cylinder(img, cx, cy, ring_r * 0.82, bullet_idx=None)

    # التاج فوق الصورة
    cr = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    crd = ImageDraw.Draw(cr)
    bx, by, cw, ch = cx, cy - ring_r - 34 * S, 120 * S, 78 * S
    pts = [(bx - cw / 2, by + ch / 2), (bx - cw / 2 - 8 * S, by - ch / 2), (bx - cw / 4, by), (bx, by - ch / 2 - 14 * S),
           (bx + cw / 4, by), (bx + cw / 2 + 8 * S, by - ch / 2), (bx + cw / 2, by + ch / 2)]
    crd.polygon(pts, fill=(250, 220, 190, 255), outline=(150, 90, 70, 255))
    crd.rectangle((bx - cw / 2, by + ch / 2 - 10 * S, bx + cw / 2, by + ch / 2 + 6 * S), fill=(236, 196, 160, 255), outline=(150, 90, 70, 255))
    for gx, gy in [(bx - cw / 2 - 8 * S, by - ch / 2), (bx, by - ch / 2 - 14 * S), (bx + cw / 2 + 8 * S, by - ch / 2)]:
        crd.ellipse((gx - 7 * S, gy - 7 * S, gx + 7 * S, gy + 7 * S), fill=(236, 80, 96, 255), outline=(255, 236, 226, 255))
    _glow(img, cr, 8 * S, 0.7)

    # النصوص
    tx = 810 * S
    f_t = _fit(title, 430 * S, 40 * S, 22 * S)
    _text_glow(img, (tx, 205 * S), title, f_t, fill=ROSE_SOFT, glow=(255, 110, 130), blur=6 * S, glow_strength=0.4)
    pill = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pill)
    bb = (590 * S, 250 * S, 1040 * S, 370 * S)
    pd.rounded_rectangle(bb, radius=60 * S, fill=(44, 8, 18, 215), outline=ROSE + (235,), width=3 * S)
    _glow(img, pill, 12 * S, 0.7)
    nm = clean_player_name(name, 16)
    f_n = _fit(nm, int((bb[2] - bb[0]) * 0.82), 74 * S, 28 * S)
    _text_glow(img, ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2), nm, f_n, fill=INK, glow=(255, 100, 130), blur=12 * S)
    f_s = _fit(subtitle, 430 * S, 34 * S, 20 * S)
    _text_glow(img, (tx, 430 * S), subtitle, f_s, fill=ROSE, glow=(255, 120, 140), blur=6 * S, glow_strength=0.4)
    d = ImageDraw.Draw(img)
    d.line((tx - 200 * S, 480 * S, tx + 200 * S, 480 * S), fill=ROSE + (110,), width=2 * S)
    _sparkle(img, tx, 480 * S, 14 * S)
    for sx, sy, sr in [(90, 110, 22), (1010, 120, 18), (640, 520, 14), (100, 520, 14), (1000, 520, 20)]:
        _sparkle(img, sx * S, sy * S, sr * S)

    return _to_png(img, (W, H))


# ═════════════════════════════ 4) عجلة بتلف (GIF) ثم الشريحة بتختفي ═════════════════════════════
# نفس شكل عجلة World Games: إطار #222 وتلات درجات أحمر وردي، وصورة اللاعب اللي تحت المؤشر في النص.
SPIN_SIZE = 512
SPIN_RING = (34, 34, 34)
SPIN_COLS = [(139, 58, 58), (196, 119, 119), (232, 202, 202)]
SPIN_FRAMES = 56            # فريمات اللف
SPIN_TURNS = 2              # عدد اللفّات الكاملة قبل ما توقف
SPIN_FRAME_MS = 45
SPIN_HOLD_MS = 600          # وقفة على اللاعب قبل ما شريحته تختفي
SPIN_VANISH_FRAMES = 9
SPIN_END_HOLD_MS = 1500     # آخر فريم (العجلة من غير الشريحة)


def _spin_cols(n: int) -> list[tuple]:
    cols = [SPIN_COLS[i % 3] for i in range(n)]
    if n > 1 and cols[-1] == cols[0]:           # الأخيرة متبقاش نفس لون الأولى
        cols[-1] = SPIN_COLS[1] if cols[0] != SPIN_COLS[1] else SPIN_COLS[2]
    return cols


def _spin_disc(names: list[str], cols: list[tuple], theta: float, only: int | None = None, skip: int | None = None) -> Image.Image:
    """بيرسم الشرايح والأسماء بحجم 1024 والعجلة مدوّرة theta درجة (مع عقارب الساعة).
    only = ارسم الشريحة دي بس، skip = ارسم الكل ما عدا الشريحة دي."""
    D = SPIN_SIZE * 2
    c = D / 2
    Rs = 238 * 2
    n = len(names)
    step = 360 / n
    img = Image.new("RGBA", (D, D), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    box = (c - Rs, c - Rs, c + Rs, c + Rs)
    r0, r1 = 84 * 2, 230 * 2
    L = r1 - r0
    r_mid = (r0 + r1) / 2
    for i in range(n):
        if (only is not None and i != only) or (skip is not None and i == skip):
            continue
        mid0 = -90 + i * step
        mid = mid0 + theta
        d.pieslice(box, mid - step / 2, mid + step / 2, fill=cols[i] + (255,), outline=SPIN_RING + (255,), width=6 * 2)
        name = clean_player_name(names[i], 12)
        flip = math.cos(math.radians(mid0)) < 0
        seg_h = int(min(100, 2 * math.pi * r_mid * step / 360 * 0.62))
        f = _fit(name, int(L * 0.95), min(64, int(seg_h * 0.68)), 24)
        lay = Image.new("RGBA", (L, seg_h), (0, 0, 0, 0))
        ld = ImageDraw.Draw(lay)
        light = cols[i] == SPIN_COLS[2]
        fill = (112, 40, 40, 255) if light else (250, 250, 250, 255)
        shaped = _shape(name)
        if flip:
            ld.text((10, seg_h / 2), shaped, font=f, fill=fill, anchor="lm")
        else:
            ld.text((L - 10, seg_h / 2), shaped, font=f, fill=fill, anchor="rm")
        rot = lay.rotate(-mid + (180 if flip else 0), expand=True, resample=Image.BICUBIC)
        rad = math.radians(mid)
        mx, my = c + math.cos(rad) * r_mid, c + math.sin(rad) * r_mid
        img.alpha_composite(rot, (int(mx - rot.width / 2), int(my - rot.height / 2)))
    return img


def _spin_overlay() -> Image.Image:
    """الإطار الخارجي + حلقة النص (ثابتين) بحجم 512 بحواف ناعمة."""
    D = SPIN_SIZE * 2
    c = D / 2
    ov = Image.new("RGBA", (D, D), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.ellipse((c - 252 * 2, c - 252 * 2, c + 252 * 2, c + 252 * 2), outline=SPIN_RING + (255,), width=15 * 2)
    d.ellipse((c - 74 * 2, c - 74 * 2, c + 74 * 2, c + 74 * 2), fill=SPIN_RING + (255,))
    return ov.resize((SPIN_SIZE, SPIN_SIZE), Image.LANCZOS)


@lru_cache(maxsize=32)
def _spin_pointer(deflect: int) -> Image.Image:
    """المؤشر الأبيض فوق، وبيتهز لما شريحة تعدّي عليه."""
    k = 4
    W = 96
    big = Image.new("RGBA", (W * k, W * k), (0, 0, 0, 0))
    tip = (W * k / 2, 50 * k)
    pts = [(tip[0] - 15 * k, 6 * k), (tip[0] + 15 * k, 6 * k), tip]
    a = math.radians(deflect)
    rp = []
    for x, y in pts:
        dx, dy = x - tip[0], y - tip[1]
        rp.append((tip[0] + dx * math.cos(a) - dy * math.sin(a), tip[1] + dx * math.sin(a) + dy * math.cos(a)))
    ImageDraw.Draw(big).polygon(rp, fill=(254, 254, 254, 255), outline=SPIN_RING + (255,))
    return big.resize((W, W), Image.LANCZOS)


def _spin_avatar(data: bytes | None, name: str) -> Image.Image:
    size = 128
    av = _avatar(data, size)
    if av is not None:
        return av
    ph = Image.new("RGBA", (size, size), (70, 66, 72, 255))
    ImageDraw.Draw(ph).text((size / 2, size / 2), _shape(clean_player_name(name, 2)[:1].upper()), font=_font(64), fill=(240, 236, 236, 255), anchor="mm")
    ph.putalpha(_circle_mask(size))
    return ph


def _gif_frame(rgba: Image.Image) -> Image.Image:
    """RGBA → إطار GIF (palette) بشفافية 1-بت. الحواف الشفافة بتتلوّن بلون الإطار عشان متبانش مسننة."""
    mask = rgba.getchannel("A").point(lambda v: 255 if v >= 128 else 0)
    bg = Image.new("RGB", rgba.size, SPIN_RING)
    bg.paste(rgba.convert("RGB"), mask=rgba.getchannel("A"))
    p = bg.quantize(colors=200, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    p.paste(255, mask=ImageOps.invert(mask))
    p.info["transparency"] = 255
    return p


def render_russian_spin(names: list[str], target: int, avatars: list[bytes | None] | None = None,
                        seed: int | None = None) -> tuple[bytes, int]:
    """GIF: العجلة بتلف وتبطّأ وتقف على اللاعب رقم target (المؤشر فوق)، وصورة النص بتتبدّل،
    وبعدين شريحته بتتسحب للنص وتختفي. بيرجّع (bytes الـ GIF، مدّته بالملّي ثانية)."""
    import random
    rng = random.Random(seed)
    n = len(names)
    assert 2 <= n <= 12 and 0 <= target < n
    avatars = avatars or [None] * n
    step = 360 / n
    cols = _spin_cols(n)
    # الزاوية النهائية: المؤشر على نص شريحة target (مع انحراف بسيط عشان متبقاش دايمًا في النص بالظبط)
    jitter = rng.uniform(-0.22, 0.22) * step
    theta_end = SPIN_TURNS * 360 + (-target * step) % 360 + jitter
    disc = _spin_disc(names, cols, 0.0).reduce(2)   # بنلفّ النسخة الصغيرة (أسرع بكتير)
    overlay = _spin_overlay()
    avs = [_spin_avatar(avatars[i], names[i]) for i in range(n)]
    S = SPIN_SIZE
    c = S // 2
    frames: list[Image.Image] = []
    durs: list[int] = []

    def compose(disc512: Image.Image, avatar_idx: int, deflect: int = 0) -> Image.Image:
        fr = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        fr.alpha_composite(disc512)
        fr.alpha_composite(overlay)
        fr.alpha_composite(avs[avatar_idx], (c - 64, c - 64))
        fr.alpha_composite(_spin_pointer(deflect), (c - 48, 2))
        return fr

    # 1) اللف: تباطؤ (ease-out cubic)
    for f in range(SPIN_FRAMES):
        t = (f + 1) / SPIN_FRAMES
        theta = theta_end * (1 - (1 - t) ** 3)
        if f == SPIN_FRAMES - 1:    # آخر فريم: بنرسمه مباشرة بجودة عالية عشان يبقى حاد
            rot = _spin_disc(names, cols, theta_end % 360).reduce(2)
        else:
            rot = disc.rotate(-theta, resample=Image.BICUBIC)
        idx = round(-theta / step) % n
        frac = ((theta / step) + 0.5) % 1.0
        deflect = int(16 * max(0.0, 1 - 5 * frac)) if f < SPIN_FRAMES - 1 else 0
        frames.append(_gif_frame(compose(rot, idx, deflect)))
        durs.append(SPIN_FRAME_MS)
    durs[-1] = SPIN_HOLD_MS     # وقفة على اللي وقف عليه

    # 2) الشريحة بتتسحب للنص وتختفي
    final = theta_end % 360
    rest = _spin_disc(names, cols, final, skip=target)
    wedge = _spin_disc(names, cols, final, only=target)
    rest512 = rest.reduce(2)
    D = S * 2
    for v in range(1, SPIN_VANISH_FRAMES + 1):
        p = v / SPIN_VANISH_FRAMES
        scale = max(0.02, 1 - p ** 0.8)
        w = wedge
        if v <= 2:   # وميض أبيض سريع في الأول
            flash = Image.new("RGBA", w.size, (255, 255, 255, 0))
            flash.putalpha(w.getchannel("A").point(lambda a: int(a * 0.55)))
            w = w.copy()
            w.alpha_composite(flash)
        sw = max(2, int(D * scale))
        ws = w.resize((sw, sw), Image.LANCZOS)
        a = ws.getchannel("A").point(lambda x, k=(1 - p ** 1.6): int(x * k))
        ws.putalpha(a)
        layer = Image.new("RGBA", (D, D), (0, 0, 0, 0))
        layer.alpha_composite(ws, (D // 2 - sw // 2, D // 2 - sw // 2))
        both = rest.copy()
        both.alpha_composite(layer)
        frames.append(_gif_frame(compose(both.reduce(2), target)))
        durs.append(55)
    frames.append(_gif_frame(compose(rest512, target)))
    durs.append(SPIN_END_HOLD_MS)

    buf = io.BytesIO()
    frames[0].save(buf, "GIF", save_all=True, append_images=frames[1:], duration=durs, loop=1,
                   disposal=2, transparency=255, optimize=False)
    return buf.getvalue(), sum(durs)

"""القاعدة المشتركة للكروت البسيطة (المستوى والستريك): خلفية هادية، صورة واسم، وصف إحصائيات.

الرسم كله بيتم بضعف المقاس (S) وبعدين يتصغّر، فالدواير والحواف بتطلع ناعمة. الإحداثيات هنا بالمقاس النهائي.
"""
from __future__ import annotations

import io
from functools import lru_cache

from pharaohs.cards.base import FONT_DIR, FRAMES, _circle_avatar, _fit_font, _lerp_color, get_font, get_theme, shape
from pharaohs.logsetup import log
from pharaohs.pil_compat import Image, ImageDraw, ImageFilter, ImageFont

S = 2
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
GOLD = (214, 176, 106)
CHAMPAGNE = (248, 228, 180)


@lru_cache(maxsize=32)
def display_font(size: int):
    """خط العناوين والأرقام (المسيري)، ولو مش موجود خط الكروت العادي."""
    try:
        font = ImageFont.truetype(str(FONT_DIR / "ElMessiri.ttf"), size, layout_engine=ImageFont.Layout.BASIC)
        font.set_variation_by_name("Bold")
        return font
    except (OSError, ValueError):
        return get_font(size, "bold")


class CleanCard:
    def __init__(self, d: dict, height: int, width: int = 1000) -> None:
        self.W, self.H = width, height
        self.theme = get_theme(d.get("theme"))
        frame = FRAMES.get(d.get("frame") or "")
        self.ring = frame.ring if frame else self.theme.light
        self.soft = _lerp_color(self.theme.light, WHITE, 0.55)
        self.muted = _lerp_color(self.soft, self.theme.bg_right, 0.28)
        self.ink = _lerp_color(self.theme.bg_right, BLACK, 0.5)
        self.img = self._background(d.get("bg_image"), d.get("bg_opacity", 0.35))

    def _background(self, custom, opacity: float) -> "Image.Image":
        size = (self.W * S, self.H * S)
        top = _lerp_color(self.theme.bg_right, BLACK, 0.35)
        bottom = _lerp_color(self.theme.bg_left, BLACK, 0.6)
        mask = Image.linear_gradient("L").resize(size)
        img = Image.composite(Image.new("RGB", size, bottom), Image.new("RGB", size, top), mask).convert("RGBA")
        if custom:   # صورة العضو اللي رافعها للكارت
            try:
                pic = custom if isinstance(custom, Image.Image) else Image.open(io.BytesIO(custom))
                pic = pic.convert("RGBA")
                scale = max(size[0] / pic.width, size[1] / pic.height)   # قص من غير مط
                pic = pic.resize((int(pic.width * scale) + 1, int(pic.height * scale) + 1), Image.Resampling.LANCZOS)
                x, y = (pic.width - size[0]) // 2, (pic.height - size[1]) // 2
                pic = pic.crop((x, y, x + size[0], y + size[1]))
                op = max(0.0, min(1.0, opacity))
                pic.putalpha(pic.getchannel("A").point(lambda v: int(v * op)))
                img.alpha_composite(pic)
                img.alpha_composite(Image.new("RGBA", size, self.ink + (int(70 + 80 * op),)))
            except Exception:
                log.exception("Custom card image failed, skipping it")
        # هالة واحدة ورا الصورة
        small = Image.new("RGBA", (self.W // 4, self.H // 4), self.theme.accent + (0,))
        cx, cy = (self.W - 120) // 4, 100 // 4
        ImageDraw.Draw(small).ellipse((cx - 60, cy - 60, cx + 60, cy + 60), fill=self.theme.accent + (95,))
        img.alpha_composite(small.filter(ImageFilter.GaussianBlur(30)).resize(size, Image.Resampling.BILINEAR))
        # أشعة رع: خيوط دهبي خفيفة نازلة من فوق
        rays = Image.new("RGBA", (self.W, self.H), GOLD + (0,))
        rd = ImageDraw.Draw(rays)
        reach = self.W + self.H
        for k in range(-7, 8, 2):
            rd.polygon([(self.W / 2, -60), (self.W / 2 + (k - 0.45) * reach / 8, reach / 2),
                        (self.W / 2 + (k + 0.45) * reach / 8, reach / 2)], fill=GOLD + (10,))
        img.alpha_composite(rays.filter(ImageFilter.GaussianBlur(3)).resize(size, Image.Resampling.BILINEAR))
        return img

    # ───── أدوات الرسم ─────
    def _layer(self):
        layer = Image.new("RGBA", self.img.size, (0, 0, 0, 0))
        return layer, ImageDraw.Draw(layer)

    def rect(self, box, radius: float, fill=None, outline=None, width: float = 1) -> None:
        layer, d = self._layer()
        d.rounded_rectangle([v * S for v in box], radius=radius * S, fill=fill, outline=outline, width=int(width * S))
        self.img.alpha_composite(layer)

    def circle(self, cx, cy, r, fill=None, outline=None, width: float = 1) -> None:
        layer, d = self._layer()
        d.ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S), fill=fill, outline=outline, width=int(width * S))
        self.img.alpha_composite(layer)

    def line(self, points, fill, width: float = 1) -> None:
        layer, d = self._layer()
        d.line([(x * S, y * S) for x, y in points], fill=fill, width=int(width * S), joint="curve")
        self.img.alpha_composite(layer)

    def text(self, x, y, value: str, size: int, fill=WHITE, anchor: str = "mm", weight: str = "bold",
             max_w: int | None = None) -> float:
        d = ImageDraw.Draw(self.img)
        s = shape(value)
        font = _fit_font(d, s, max_w * S, size * S, weight) if max_w else get_font(size * S, weight)
        d.text((x * S, y * S), s, font=font, fill=fill, anchor=anchor)
        return d.textlength(s, font=font) / S

    def title(self, x, y, value: str, size: int, anchor: str = "mm", max_w: int | None = None,
              top=WHITE, bottom=CHAMPAGNE) -> float:
        """نص بخط العناوين وتدرّج معدني."""
        d = ImageDraw.Draw(self.img)
        s = shape(value)
        px = size * S
        font = display_font(px)
        while max_w and px > 24 and d.textlength(s, font=font) > max_w * S:
            px -= 2
            font = display_font(px)
        mask = Image.new("L", self.img.size, 0)
        ImageDraw.Draw(mask).text((x * S, y * S), s, font=font, fill=255, anchor=anchor)
        box = mask.getbbox()
        if box:
            w, h = box[2] - box[0], box[3] - box[1]
            fade = Image.linear_gradient("L").resize((w, h))
            grad = Image.composite(Image.new("RGB", (w, h), bottom), Image.new("RGB", (w, h), top), fade).convert("RGBA")
            grad.putalpha(mask.crop(box))
            self.img.alpha_composite(grad, box[:2])
        return d.textlength(s, font=font) / S

    def divider(self, y: float, label: str) -> None:
        """عنوان قسم في النص، وعلى جنبيه خطين دهب."""
        w = self.title(self.W / 2, y, label, 26)
        for sign in (-1, 1):
            start, end = self.W / 2 + sign * (w / 2 + 22), self.W / 2 + sign * 440
            self.line([(start, y), (end, y)], GOLD + (90,))
            self.diamond(start, y, 4)

    def diamond(self, cx: float, cy: float, r: float) -> None:
        layer, d = self._layer()
        d.polygon([(cx * S, (cy - r) * S), ((cx + r) * S, cy * S), (cx * S, (cy + r) * S), ((cx - r) * S, cy * S)],
                  fill=CHAMPAGNE + (255,))
        self.img.alpha_composite(layer)

    def avatar(self, avatar_bytes: bytes | None, cx: int, cy: int, r: int) -> None:
        self.circle(cx, cy, r + 10, outline=GOLD + (255,), width=2 if r < 40 else 3)
        self.circle(cx, cy, r + 4, outline=self.ring + (200,), width=2)
        av = _circle_avatar(avatar_bytes, r * 2 * S)
        self.img.alpha_composite(av, ((cx - r) * S, (cy - r) * S))

    def bar(self, x0, x1, y, ratio: float, color, h: int = 12) -> None:
        """شريط تقدم بيتملي من اليمين."""
        self.rect((x0, y, x1, y + h), h / 2, fill=WHITE + (30,))
        ratio = max(0.0, min(1.0, ratio))
        if ratio > 0:
            self.rect((x1 - max(h, (x1 - x0) * ratio), y, x1, y + h), h / 2, fill=color + (255,))

    def stats(self, y0: int, y1: int, items: list[tuple[str, str]]) -> None:
        """لوح واحد مقسوم أعمدة، أول عنصر على اليمين."""
        x0, x1 = 40, self.W - 40
        self.rect((x0, y0, x1, y1), 20, fill=WHITE + (14,), outline=GOLD + (80,))
        col = (x1 - x0) / len(items)
        mid = (y0 + y1) / 2
        for i, (label, value) in enumerate(items):
            cx = x1 - col * i - col / 2
            if i:
                self.line([(x1 - col * i, y0 + 18), (x1 - col * i, y1 - 18)], GOLD + (55,))
            self.text(cx, mid - 15, label, 17, self.muted, weight="regular", max_w=int(col) - 20)
            self.title(cx, mid + 15, value, 29, max_w=int(col) - 20)

    def png(self) -> bytes:
        # إطار متدرّج دهب ← لون الثيم ← دهب، وخط رفيع جواه، ومعينين في النص
        size = self.img.size
        edge = Image.new("L", size, 0)
        ImageDraw.Draw(edge).rounded_rectangle((S, S, size[0] - S - 1, size[1] - S - 1), radius=36 * S, outline=255, width=3 * S)
        half = (size[0] // 2, size[1])
        left = Image.composite(Image.new("RGB", half, self.ring), Image.new("RGB", half, CHAMPAGNE),
                               Image.linear_gradient("L").rotate(90).resize(half))
        grad = Image.new("RGB", size)
        grad.paste(left, (0, 0))
        grad.paste(left.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (size[0] - half[0], 0))
        grad = grad.convert("RGBA")
        grad.putalpha(edge)
        self.img.alpha_composite(grad)
        self.rect((9, 9, self.W - 9, self.H - 9), 29, outline=GOLD + (60,))
        self.diamond(self.W / 2, 3, 7)
        self.diamond(self.W / 2, self.H - 3, 7)
        mask = Image.new("L", self.img.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, self.W * S - 1, self.H * S - 1), radius=37 * S, fill=255)
        self.img.putalpha(mask)
        out = io.BytesIO()
        self.img.resize((self.W, self.H), Image.Resampling.LANCZOS).save(out, format="PNG", compress_level=4)
        return out.getvalue()

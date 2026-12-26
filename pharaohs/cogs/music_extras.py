"""مساعدات الأغاني: المفضلة والبلاي ليست، الفلاتر، كلمات الأغنية، صورة «شغّال دلوقتي»، وأزرار التحكم."""
from __future__ import annotations

import asyncio
import io
import os
import queue
import sqlite3
import threading
import unicodedata
from contextlib import closing
from typing import Any

import aiohttp
import discord

from pharaohs.logsetup import log

DB_PATH = os.environ.get("MUSIC_DB", "music_library.db")
# الوضع الخفيف (الافتراضي): بيبعت صوت يوتيوب زي ما هو من غير تحويل. MUSIC_LIGHT=0 يرجّع الفلاتر والتحكم في الصوت
LIGHT = os.environ.get("MUSIC_LIGHT", "1") != "0"
FAV = ""             # اسم القايمة الفاضي = المفضلة
MAX_SAVED = 50
MAX_LISTS = 10

# الاسم: (فلتر ffmpeg، السرعة، إعدادات Lavalink)
FILTERS: dict[str, tuple[str, float, dict]] = {
    "off": ("", 1.0, {}),
    "bassboost": ("bass=g=10", 1.0, {"eq": {0: 0.25, 1: 0.2, 2: 0.15, 3: 0.1}}),
    "nightcore": ("aresample=48000,asetrate=60000,aresample=48000", 1.25, {"speed": 1.0, "pitch": 1.0, "rate": 1.25}),
    "slowed": ("aresample=48000,asetrate=40800,aresample=48000", 0.85, {"rate": 0.85}),
    "8d": ("apulsator=hz=0.09", 1.0, {"rotation": 0.2}),
    "karaoke": ("pan=stereo|c0=c0-c1|c1=c1-c0", 1.0, {"karaoke": True}),
}


class Buffered(discord.AudioSource):
    """بيقرا من ffmpeg مقدّمًا (لحد 6 ثواني) عشان أي تأخير لحظي في الشبكة مايقطّعش الصوت."""

    def __init__(self, source: discord.AudioSource, frames: int = 300, prefill: int = 100) -> None:
        self.source, self.prefill = source, prefill
        self.q: queue.Queue[bytes] = queue.Queue(maxsize=frames)
        self.stop, self.ready = threading.Event(), threading.Event()
        threading.Thread(target=self._fill, daemon=True).start()

    def _put(self, data: bytes) -> None:
        while not self.stop.is_set():
            try:
                return self.q.put(data, timeout=0.2)
            except queue.Full:
                pass

    def _fill(self) -> None:
        try:
            while not self.stop.is_set():
                data = self.source.read()
                self._put(data)
                if not data:
                    break
                if self.q.qsize() >= self.prefill:
                    self.ready.set()
        except Exception:
            self._put(b"")
        finally:
            self.ready.set()

    def read(self) -> bytes:
        self.ready.wait(timeout=5)   # أول مرة بس: نستنى ثانيتين صوت يتجمعوا
        try:
            return self.q.get(timeout=10)
        except queue.Empty:
            return b""

    def cleanup(self) -> None:
        self.stop.set()
        self.source.cleanup()


class Counted(discord.PCMVolumeTransformer):
    """بيعد الفريمات عشان نعرف وصلنا فين في الأغنية (للتقديم والفلاتر)."""

    def __init__(self, source: discord.AudioSource, volume: float, start: float, speed: float) -> None:
        super().__init__(Buffered(source), volume=volume)
        self.start, self.speed, self.frames = start, speed, 0

    def read(self) -> bytes:
        data = super().read()
        if data:
            self.frames += 1
        return data

    @property
    def position(self) -> float:
        return self.start + self.frames * 0.02 * self.speed


class OpusCounted(discord.AudioSource):
    """تمرير Opus من غير فك وإعادة ضغط، مع عد الوقت لشريط الأغنية."""

    def __init__(self, source: discord.AudioSource, start: float) -> None:
        self.source, self.start, self.frames = source, start, 0

    def read(self) -> bytes:
        data = self.source.read()
        if data:
            self.frames += 1
        return data

    def is_opus(self) -> bool:
        return True

    def cleanup(self) -> None:
        self.source.cleanup()

    @property
    def position(self) -> float:
        return self.start + self.frames * 0.02


# ───── المكتبة (SQLite) ─────
def _db(sql: str, args: tuple = (), many: list | None = None) -> list[tuple]:
    with closing(sqlite3.connect(DB_PATH)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS tracks(owner INTEGER, name TEXT, title TEXT, url TEXT, duration INTEGER, thumb TEXT, UNIQUE(owner, name, url))")
        if many is not None:
            con.executemany(sql, many)
            return []
        return con.execute(sql, args).fetchall()


async def lib_get(owner: int, name: str) -> list[dict]:
    rows = await asyncio.to_thread(_db, "SELECT title,url,duration,thumb FROM tracks WHERE owner=? AND name=? ORDER BY rowid", (owner, name))
    return [{"title": t, "url": u, "duration": d, "thumbnail": th} for t, u, d, th in rows]


async def lib_names(owner: int) -> list[tuple[str, int]]:
    return await asyncio.to_thread(_db, "SELECT name, COUNT(*) FROM tracks WHERE owner=? AND name<>'' GROUP BY name ORDER BY name", (owner,))


async def lib_add(owner: int, name: str, items: list[dict]) -> int:
    """بيرجع عدد اللي اتضاف فعلًا (من غير تكرار، لحد الحد الأقصى)."""
    have = await lib_get(owner, name)
    urls = {t["url"] for t in have}
    new = list({i["url"]: i for i in items if i["url"] not in urls}.values())[: max(MAX_SAVED - len(have), 0)]
    if new:
        await asyncio.to_thread(_db, "INSERT OR IGNORE INTO tracks VALUES(?,?,?,?,?,?)", (),
                                [(owner, name, i["title"], i["url"], i["duration"], i["thumbnail"]) for i in new])
    return len(new)


async def lib_delete(owner: int, name: str, url: str | None = None) -> None:
    if url:
        await asyncio.to_thread(_db, "DELETE FROM tracks WHERE owner=? AND name=? AND url=?", (owner, name, url))
    else:
        await asyncio.to_thread(_db, "DELETE FROM tracks WHERE owner=? AND name=?", (owner, name))


# ───── كلمات الأغنية ─────
async def fetch_lyrics(title: str) -> tuple[str, str] | None:
    clean = title.split("(")[0].split("[")[0].split("|")[0].strip() or title
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.get("https://lrclib.net/api/search", params={"q": clean}) as r:
                data = await r.json() if r.status == 200 else []
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        return None
    for item in data or []:
        if item.get("plainLyrics"):
            return f"{item.get('artistName', '')} - {item.get('trackName', clean)}", item["plainLyrics"]
    return None


# ───── صورة «شغّال دلوقتي» ─────
FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/cairo/Cairo%5Bslnt%2Cwght%5D.ttf"
FONT_PATH = os.environ.get("MUSIC_FONT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "Cairo.ttf")


async def ensure_font() -> None:
    """بينزّل خط Cairo (عربي وإنجليزي) مرة واحدة لو مش موجود."""
    if os.path.isfile(FONT_PATH):
        return
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            async with s.get(FONT_URL) as r:
                r.raise_for_status()
                data = await r.read()
        with open(FONT_PATH, "wb") as f:
            f.write(data)
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
        log.warning("Music: couldn't download the card font: %s", exc)


def _clean(text: str) -> str:
    """الحروف المزخرفة ترجع عادية، والإيموجي يتشال (الخط مايرسموش)."""
    text = unicodedata.normalize("NFKC", text)
    return " ".join("".join(c for c in text if ord(c) < 0x2190 and unicodedata.category(c)[0] != "C").split())


def _draw(cover: bytes, title: str, requester: str, duration: str) -> bytes | None:
    try:
        from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, features
        if not os.path.isfile(FONT_PATH):
            return None
        raqm = features.check("raqm")

        def shape(t: str) -> str:
            if raqm or not any("\u0600" <= c <= "\u06ff" for c in t):
                return t
            import arabic_reshaper
            from bidi.algorithm import get_display
            return get_display(arabic_reshaper.reshape(t))

        def font(size: int, bold: bool = False) -> Any:
            f = ImageFont.truetype(FONT_PATH, size)
            try:
                f.set_variation_by_name("Bold" if bold else "Regular")
            except Exception:
                pass
            return f

        art = Image.open(io.BytesIO(cover)).convert("RGB")
        card = ImageEnhance.Brightness(ImageOps.fit(art, (1000, 340)).filter(ImageFilter.GaussianBlur(30))).enhance(0.3)
        mask = Image.new("L", (260, 260), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, 259, 259), 28, fill=255)
        card.paste(ImageOps.fit(art, (260, 260)), (40, 40), mask)
        draw = ImageDraw.Draw(card)
        gold, grey = (212, 175, 55), (205, 205, 210)
        x, width = 340, 620
        draw.text((x, 40), "NOW PLAYING", font=font(22, True), fill=gold)

        big = font(40, True)
        fits = lambda t: draw.textlength(shape(t), font=big) <= width
        lines: list[str] = [""]
        words, cut = _clean(title).split(), False
        for word in words:
            trial = f"{lines[-1]} {word}".strip()
            if fits(trial):
                lines[-1] = trial
                continue
            if lines[-1]:
                if len(lines) == 2:
                    cut = True
                    break
                lines.append("")
            while word and not fits(word + "…"):   # كلمة أطول من السطر
                word, cut = word[:-1], True
            lines[-1] = word
        if cut:
            while lines[-1] and not fits(lines[-1] + "…"):
                lines[-1] = lines[-1][:-1]
            lines[-1] = lines[-1].rstrip() + "…"
        rtl = any("\u0600" <= c <= "\u06ff" for c in title)
        for i, line in enumerate(lines):
            text = shape(line)
            draw.text((x + width - draw.textlength(text, font=big) if rtl else x, 84 + i * 62), text, font=big, fill="white")

        small = font(26)
        name = _clean(requester)
        while name and draw.textlength(shape(name), font=small) > 440:
            name = name[:-1]
        draw.text((x, 248), shape(name), font=small, fill=grey)
        draw.text((x + width, 248), duration, font=font(28, True), fill=gold, anchor="ra")
        out = io.BytesIO()
        card.save(out, "PNG")
        return out.getvalue()
    except Exception as exc:
        log.warning("Music: card failed: %s", exc)
        return None


async def make_card(thumb: str | None, title: str, requester: str, duration: str) -> bytes | None:
    if not thumb:
        return None
    await ensure_font()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as s:
            async with s.get(thumb) as r:
                if r.status != 200:
                    return None
                cover = await r.read()
    except (aiohttp.ClientError, asyncio.TimeoutError):
        return None
    return await asyncio.to_thread(_draw, cover, title, requester, duration)


# ───── أيقونات الأزرار (بنرسمها ونرفعها كإيموجي للبوت) ─────
ICONS = {"prev": "⏮️", "pause": "⏯️", "next": "⏭️", "stop": "⏹️", "voldown": "🔉", "volup": "🔊",
         "loop": "🔁", "shuffle": "🔀", "auto": "♾️", "queue": "📃", "fav": "⭐", "lyrics": "🎤"}


def draw_icon(name: str) -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (512, 512))
    d = ImageDraw.Draw(img)
    g, w = (230, 190, 70, 255), 44

    def poly(*pts: tuple) -> None:
        d.polygon(pts, fill=g)

    def line(*pts: tuple, width: int = w) -> None:
        d.line(pts, fill=g, width=width, joint="curve")
        for px, py in (pts[0], pts[-1]):
            d.ellipse((px - width / 2, py - width / 2, px + width / 2, py + width / 2), fill=g)

    def box(*xy: int, r: int = 22) -> None:
        d.rounded_rectangle(xy, r, fill=g)

    if name in ("next", "prev"):
        poly((70, 96), (250, 256), (70, 416))
        poly((230, 96), (410, 256), (230, 416))
        box(400, 96, 450, 416)
        if name == "prev":
            img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    elif name == "pause":
        poly((50, 100), (270, 256), (50, 412))
        box(300, 100, 368, 412)
        box(402, 100, 470, 412)
    elif name == "stop":
        box(100, 100, 412, 412, r=60)
    elif name in ("volup", "voldown"):
        box(50, 186, 150, 326)
        poly((120, 190), (270, 70), (270, 442), (120, 322))
        line((330, 256), (470, 256))
        if name == "volup":
            line((400, 186), (400, 326))
    elif name == "loop":
        d.rounded_rectangle((60, 130, 452, 382), 110, outline=g, width=w)
        d.rectangle((200, 90, 330, 180), fill=(0, 0, 0, 0))
        poly((220, 80), (340, 152), (220, 224))
    elif name == "shuffle":
        line((60, 140), (150, 140), (310, 372), (390, 372))
        line((60, 372), (150, 372), (310, 140), (390, 140))
        poly((370, 70), (480, 140), (370, 210))
        poly((370, 302), (480, 372), (370, 442))
    elif name == "auto":
        d.ellipse((34, 150, 246, 362), outline=g, width=w)
        d.ellipse((266, 150, 478, 362), outline=g, width=w)
        line((208, 195), (304, 317))
        line((208, 317), (304, 195))
    elif name == "queue":
        for y in (130, 256, 382):
            box(60, y - 26, 118, y + 26)
            box(170, y - 26, 452, y + 26)
    elif name == "fav":
        d.ellipse((48, 82, 272, 306), fill=g)
        d.ellipse((240, 82, 464, 306), fill=g)
        poly((72, 250), (256, 160), (440, 250), (256, 450))
    else:   # lyrics = مايك
        box(182, 50, 330, 310, r=74)
        d.arc((116, 130, 396, 390), 0, 180, fill=g, width=w)
        line((256, 390), (256, 450))
        line((176, 456), (336, 456))
    out = io.BytesIO()
    img.resize((128, 128), Image.Resampling.LANCZOS).save(out, "PNG")
    return out.getvalue()


async def load_icons(bot: Any) -> dict[str, Any]:
    """بيرفع الأيقونات مرة واحدة على تطبيق البوت. لو فشل بنرجع للإيموجي العادي."""
    icons: dict[str, Any] = dict(ICONS)
    try:
        have = {e.name: e for e in await bot.fetch_application_emojis()}
        for name in ICONS:
            key = f"fr_{name}"
            icons[name] = have.get(key) or await bot.create_application_emoji(name=key, image=await asyncio.to_thread(draw_icon, name))
    except Exception as exc:
        log.warning("Music: couldn't create button emojis: %s", exc)
    return icons


def progress_bar(position: float, duration: int | None, size: int = 18) -> str:
    def clock(sec: float) -> str:
        return f"{int(sec) // 60}:{int(sec) % 60:02d}"
    if not duration:
        return f"`{clock(position)}`"
    position = max(0.0, min(position, duration))
    at = min(int(position / duration * size), size - 1)
    return f"`{clock(position)}` {'━' * at}🔘{'─' * (size - 1 - at)} `{clock(duration)}`"


# ───── أزرار التحكم ─────
class Controls(discord.ui.View):
    def __init__(self, cog: Any) -> None:
        super().__init__(timeout=None)
        self.cog = cog
        rows = (("prev", "pause", "next", "stop"), ("voldown", "volup", "loop", "shuffle"), ("auto", "queue", "fav", "lyrics"))
        for row, actions in enumerate(rows):
            for action in actions:
                b: discord.ui.Button = discord.ui.Button(emoji=cog.icons.get(action, ICONS[action]), row=row)

                async def press(interaction: discord.Interaction, action: str = action) -> None:
                    await self.cog.on_button(interaction, action)
                b.callback = press
                self.add_item(b)

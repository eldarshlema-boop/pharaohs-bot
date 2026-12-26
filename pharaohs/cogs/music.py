"""تشغيل أغاني في روم صوتي.

أوامر السلاش:  /music play | next | previous | skip | pause | resume | stop | queue | nowplaying | volume | loop | leave
اختصارات نصية (في أي روم كتابي، من غير بادئة):
    تشغيل <اسم أو رابط>   يشغّل أو يضيف للقايمة (ولو بلاي ليست بيضيفها كلها)، و«تشغيل» لوحدها بتكمّل لو واقف
    توقيف                  يوقف ويمسح القايمة
    التالي                 الأغنية اللي بعدها في القايمة
    السابق                 الأغنية اللي قبلها

المتطلبات: ffmpeg على السيرفر، و pip install -U "discord.py[voice]" yt-dlp
"""
from __future__ import annotations

import asyncio
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import deque
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any, Awaitable, Callable

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cogs import music_extras as mx
from pharaohs.logsetup import log

try:
    import yt_dlp
except ImportError:   # الكوج بيتحمّل وبيقول للعضو إن المكتبة ناقصة
    yt_dlp = None

try:   # Lavalink اختياري: لو wavelink مش متثبتة البوت بيشتغل بـ yt-dlp عادي
    import wavelink
except ImportError:
    wavelink = None

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

GOLD = 0xD4AF37
MAX_QUEUE = 50
MAX_SECONDS = 3 * 3600          # أقصى طول لأغنية واحدة
MIN_SECONDS = 40                # أقصر من كده غالبًا شورتس/مقطع مش أغنية
IDLE_LEAVE = 300                # يخرج بعد 5 دقايق من غير تشغيل
ALONE_LEAVE = 60                # يخرج بعد دقيقة لو الروم فضي
HISTORY = 20
DOWNLOAD_MAX = 15 * 60        # أطول من كده بيتشغّل مباشر من غير تحميل
CACHE_DIR = os.path.join(tempfile.gettempdir(), "pharaohs_music")
FFMPEG_BEFORE = "-reconnect 1 -reconnect_streamed 1 -reconnect_on_network_error 1 -reconnect_delay_max 5"
BASE_OPTS = {"noprogress": True, "quiet": True, "no_warnings": True, "source_address": "0.0.0.0"}

# ملف الكوكيز بتاع يوتيوب (عشان يوتيوب مايطلبش "confirm you're not a bot").
# بيدوّر عليه في: متغير البيئة YT_COOKIES، فولدر التشغيل، وجنب الملف ده.
for _c in (
    os.environ.get("YT_COOKIES", ""),
    os.path.join(os.getcwd(), "cookies.txt"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "cookies.txt"),
):
    if _c and os.path.isfile(_c):
        BASE_OPTS["cookiefile"] = _c
        log.info("Music: yt-dlp cookies loaded from %s", _c)
        break
else:
    log.warning("Music: cookies.txt not found - YouTube may block this host")

# JS runtime (Deno) عشان yt-dlp يفك حماية يوتيوب (signature / n challenge).
# بنحدد المسار بنفسنا عشان مانعتمدش على PATH.
for _d in (
    os.environ.get("DENO_PATH", ""),
    os.path.expanduser("~/.deno/bin/deno"),
    shutil.which("deno") or "",
):
    if _d and os.path.isfile(_d):
        BASE_OPTS["js_runtimes"] = {"deno": {"path": _d}}
        log.info("Music: yt-dlp JS runtime = deno (%s)", _d)
        break
else:
    log.warning("Music: deno not found - YouTube formats may be missing")

Send = Callable[..., Awaitable[Any]]   # send(text=None, *, embed=None, ephemeral=False)


# yt-dlp بيتشغّل في عملية منفصلة بأولوية أقل، عشان البحث والتحميل مايقطّعوش الصوت الشغّال
_YTDL_WORKER = """
import json, os, sys, yt_dlp
if hasattr(os, "nice"): os.nice(10)
req = json.load(sys.stdin)
with yt_dlp.YoutubeDL(req["opts"]) as ydl:
    info = ydl.extract_info(req["url"], download=req["download"]) or {}
    info = ydl.sanitize_info(info)
    if req["download"]: info["_path"] = ydl.prepare_filename(info)
print("\\n" + json.dumps(info))
"""
_YTDL_SLOTS = threading.Semaphore(2)   # الذاكرة محدودة: عمليتين بالكتير


def run_ytdl(opts: dict, url: str, download: bool = False) -> dict:
    with _YTDL_SLOTS:
        if mx.LIGHT:   # من غير عملية جديدة: استيراد yt-dlp كل مرة بيستهلك CPU
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.sanitize_info(ydl.extract_info(url, download=download) or {})
                if download:
                    info["_path"] = ydl.prepare_filename(info)
            return info
        done = subprocess.run([sys.executable, "-c", _YTDL_WORKER], capture_output=True, timeout=180,
                              input=json.dumps({"opts": opts, "url": url, "download": download}).encode())
    if done.returncode != 0:
        raise RuntimeError(done.stderr.decode(errors="replace")[-600:])
    return json.loads(done.stdout.decode().strip().splitlines()[-1])


# ═════════════════════════ البحث الذكي ═════════════════════════
_TASHKEEL = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_NONWORD = re.compile(r"[^\w\s]", re.UNICODE)
_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})


def norm(text: str) -> str:
    """توحيد النص للمقارنة: حروف صغيرة، من غير تشكيل ولا تطويل، وتوحيد الألف والياء والتاء المربوطة."""
    text = _TASHKEEL.sub("", text.casefold()).translate(_LETTERS)
    return " ".join(_NONWORD.sub(" ", text).split())


def _norm_set(words: str) -> set[str]:
    return {norm(w) for w in words.split()}


BAD = _norm_set("live reaction react cover remix karaoke slowed reverb sped nightcore 8d تعليق ريأكشن كافر ريمكس بث مباشر حفلة")
GOOD = _norm_set("official audio lyrics اوفيشيال رسمي كلمات كليب")
LONG_OK = _norm_set("mix full album ساعة كامل ميكس البوم")


def score_entry(q_norm: str, q_tokens: set[str], e: dict) -> float | None:
    """درجة تطابق نتيجة بحث مع اللي العضو كتبه. None = نتيجة مرفوضة (بث، شورتس، طويلة قوي)."""
    dur = e.get("duration") or 0
    if e.get("live_status") in ("is_live", "is_upcoming") or not (MIN_SECONDS <= dur <= MAX_SECONDS):
        return None
    title = norm(e.get("title") or "")
    chan = norm(e.get("channel") or e.get("uploader") or "")
    words = set(title.split())
    coverage = len(q_tokens & (words | set(chan.split()))) / max(len(q_tokens), 1)
    score = coverage * 4 + SequenceMatcher(None, q_norm, title).ratio() * 2
    score += min(math.log10((e.get("view_count") or 0) + 1) / 8, 1)          # الأشهر أفضل (لحد حد معين)
    if chan.endswith("topic"):                                               # قنوات «- Topic» = الصوت الرسمي
        score += 0.6
    score += min(len((words & GOOD) - q_tokens), 2) * 0.4
    score -= 1.5 * len((words & BAD) - q_tokens)                             # ريمكس/كوفر/لايف... إلا لو العضو طلبها
    if dur > 720 and not (q_tokens & LONG_OK):
        score -= 1
    return score


def pick_best(query: str, candidates: list[dict]) -> dict | None:
    q_norm = norm(query)
    q_tokens = set(q_norm.split())
    best, best_score = None, -math.inf
    for e in candidates:
        s = score_entry(q_norm, q_tokens, e)
        if s is not None and s > best_score:
            best, best_score = e, s
    return best


def is_url(text: str) -> bool:
    return text.startswith(("http://", "https://"))


def is_playlist(url: str) -> bool:
    if "/playlist" in url:
        return True
    m = re.search(r"[?&]list=([\w-]+)", url)
    return bool(m) and not m.group(1).startswith("RD")      # RD = ميكس يوتيوب التلقائي، بنتعامل معاه كأغنية واحدة


# ═════════════════════════ الحالة ═════════════════════════
def _cookie_status() -> str:
    """تشخيص مؤقت: هل ملف الكوكيز اتلقى وفيه تسجيل دخول؟ (من غير ما يعرض محتواه)"""
    path = BASE_OPTS.get("cookiefile")
    if not path:
        return "NOT FOUND"
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            names = {p[5] for p in (line.rstrip("\n").split("\t") for line in f) if len(p) == 7}
    except OSError as e:
        return f"unreadable ({type(e).__name__})"
    login = "yes" if names & {"LOGIN_INFO", "__Secure-3PSID"} else "NO"
    return f"found, entries={len(names)}, logged_in={login}"


@dataclass
class Track:
    title: str
    page_url: str
    duration: int | None
    requester: int
    thumbnail: str | None = None


@dataclass
class Player:
    queue: deque[Track] = field(default_factory=deque)
    history: deque[Track] = field(default_factory=lambda: deque(maxlen=HISTORY))
    current: Track | None = None
    volume: float = 0.5
    loop: bool = False
    loop_queue: bool = False
    autoplay: bool = False
    filter: str = "off"
    stream_url: str | None = None
    stops: int = 0   # بيزيد مع «توقيف» عشان أغنية لسه بتتحمّل ماتشتغلش بعده
    np_message: discord.Message | None = None
    played: deque[str] = field(default_factory=lambda: deque(maxlen=40))   # عشان التلقائي مايكررش
    text_channel: int | None = None
    idle_task: asyncio.Task | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


# ═════════════════════════ طبقة توافق (discord.py / Lavalink) ═════════════════════════
def _is_lavalink(vc: Any) -> bool:
    return wavelink is not None and isinstance(vc, wavelink.Player)


def _bg(coro: Awaitable[Any]) -> None:
    """بيشغّل coroutine في الخلفية ويسجّل أي خطأ بدل ما يضيع."""
    def _done(t: asyncio.Future) -> None:
        if not t.cancelled() and t.exception():
            log.warning("Music: background voice call failed: %s", t.exception())
    asyncio.ensure_future(coro).add_done_callback(_done)


def vc_connected(vc: Any) -> bool:
    return bool(vc.connected) if _is_lavalink(vc) else vc.is_connected()


def vc_paused(vc: Any) -> bool:
    return bool(vc.paused) if _is_lavalink(vc) else vc.is_paused()


def vc_playing(vc: Any) -> bool:
    if _is_lavalink(vc):
        return bool(vc.playing) and not bool(vc.paused)
    return vc.is_playing()


def vc_stop(vc: Any) -> None:
    if _is_lavalink(vc):
        _bg(vc.skip(force=True))
    else:
        vc.stop()


def vc_pause(vc: Any) -> None:
    if _is_lavalink(vc):
        _bg(vc.pause(True))
    else:
        vc.pause()


def vc_resume(vc: Any) -> None:
    if _is_lavalink(vc):
        _bg(vc.pause(False))
    else:
        vc.resume()


def lavalink_ready() -> bool:
    if wavelink is None:
        return False
    try:
        return any(n.status == wavelink.NodeStatus.CONNECTED for n in wavelink.Pool.nodes.values())
    except Exception:
        return False


def fmt_time(sec: int | None) -> str:
    if not sec:
        return "؟"
    h, rem = divmod(int(sec), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def entry_to_dict(e: dict) -> dict | None:
    url = e.get("webpage_url") or e.get("url") or ""
    if not is_url(url):
        if not e.get("id"):
            return None
        url = f"https://www.youtube.com/watch?v={e['id']}"
    thumb = e.get("thumbnail") or (f"https://i.ytimg.com/vi/{e['id']}/hqdefault.jpg" if e.get("id") else None)
    return {"title": e.get("title") or "بدون اسم", "url": url, "duration": e.get("duration"), "thumbnail": thumb}


class Music(commands.Cog):
    music = app_commands.Group(name="music", description="تشغيل الأغاني في الروم الصوتي", guild_only=True)
    fav = app_commands.Group(name="fav", description="أغانيك المفضلة", guild_only=True)
    playlist = app_commands.Group(name="playlist", description="البلاي ليست المحفوظة", guild_only=True)

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.players: dict[int, Player] = {}
        self.icons: dict[str, Any] = {}
        self._bars: set[asyncio.Task] = set()

    def player(self, guild_id: int) -> Player:
        return self.players.setdefault(guild_id, Player())

    async def cog_load(self) -> None:
        if wavelink is None:
            return
        nodes = []
        i = 1
        while (uri := os.environ.get(f"LAVALINK_{i}_URI", "").strip()):
            nodes.append(wavelink.Node(
                identifier=f"env-{i}", uri=uri.rstrip("/"),
                password=os.environ.get(f"LAVALINK_{i}_PASSWORD", "youshallnotpass")))
            i += 1
        if nodes:
            self.bot.loop.create_task(self._connect_lavalink(nodes))

    async def _connect_lavalink(self, nodes: list) -> None:
        try:
            await wavelink.Pool.connect(nodes=nodes, client=self.bot)
            log.info("Music: Lavalink connected (%d node(s) configured)", len(nodes))
        except Exception as exc:
            log.warning("Music: Lavalink connection failed, falling back to yt-dlp: %s", exc)

    @commands.Cog.listener()
    async def on_wavelink_track_end(self, payload: Any) -> None:
        guild = getattr(payload.player, "guild", None)
        if guild is None or guild.id not in self.players:
            return
        if str(payload.reason).lower() not in ("finished", "loadfailed", "stopped"):
            return   # replaced / cleanup = إحنا اللي بدّلنا أو فصلنا
        await self._play_next(guild, force=True)

    @commands.Cog.listener()
    async def on_wavelink_track_exception(self, payload: Any) -> None:
        guild = getattr(payload.player, "guild", None)
        if guild is None or guild.id not in self.players:
            return
        log.warning("Music: Lavalink track exception in guild %s: %s", guild.id, getattr(payload, "exception", None))
        self.player(guild.id).loop = False
        await self._say(guild, f"❌ مقدرتش أشغّل **{getattr(payload.track, 'title', 'الأغنية')}**، هعدّي على اللي بعدها.")

    async def cog_unload(self) -> None:
        for vc in list(self.bot.voice_clients):
            await vc.disconnect(force=True)
        self.players.clear()

    # ───── yt-dlp (بيشتغل في thread) ─────
    @staticmethod
    def _extract(url: str, meta_only: bool = False) -> dict:
        """معلومات كاملة لفيديو واحد (فيها رابط الصوت المباشر). meta_only = بيانات بس من غير ما نفشل لو الفورمات مش متاحة."""
        extra = {"ignore_no_formats_error": True} if meta_only else {}
        return run_ytdl({**BASE_OPTS, "format": "bestaudio[acodec=opus]/bestaudio/best", "noplaylist": True, **extra}, url)

    @staticmethod
    def _search(query: str) -> list[dict]:
        info = run_ytdl({**BASE_OPTS, "extract_flat": True}, f"ytsearch10:{query}")
        return [e for e in info.get("entries") or [] if e]

    @staticmethod
    def _playlist(url: str) -> list[dict]:
        info = run_ytdl({**BASE_OPTS, "extract_flat": "in_playlist", "noplaylist": False, "playlistend": MAX_QUEUE}, url)
        return [e for e in info.get("entries") or [] if e]

    async def _lookup(self, query: str) -> tuple[list[dict], bool]:
        """بيرجّع (الأغاني، هل بلاي ليست). الاسم بيتدوّر عليه بصيغتين (الاسم + «official audio») وبيتختار الأقرب."""
        if is_url(query):
            if is_playlist(query):
                items = [d for e in await asyncio.to_thread(self._playlist, query)
                         if (d := entry_to_dict(e)) and d["title"] not in ("[Private video]", "[Deleted video]")
                         and (d["duration"] or 0) <= MAX_SECONDS]
                return items, True
            info = await asyncio.to_thread(self._extract, query, True)
            if info.get("is_live") or (info.get("duration") or 0) > MAX_SECONDS:
                return [], False
            d = entry_to_dict(info)
            return ([d] if d else []), False
        first, second = await asyncio.gather(
            asyncio.to_thread(self._search, query),
            asyncio.sleep(0, result=[]) if mx.LIGHT else asyncio.to_thread(self._search, f"{query} official audio"),
            return_exceptions=True)
        if isinstance(first, Exception) and isinstance(second, Exception):
            raise first
        seen: set[str] = set()
        merged = []
        for e in [*(first if isinstance(first, list) else []), *(second if isinstance(second, list) else [])]:
            if e.get("id") not in seen:
                seen.add(e.get("id"))
                merged.append(e)
        best = pick_best(query, merged)
        d = entry_to_dict(best) if best else None
        return ([d] if d else []), False

    @staticmethod
    def _download(url: str, folder: str) -> str:
        """بينزّل الصوت على السيرفر عشان تقطيع الشبكة مايأثرش على التشغيل."""
        os.makedirs(folder, exist_ok=True)
        opts = {**BASE_OPTS, "format": "bestaudio[acodec=opus]/bestaudio/best", "noplaylist": True,
                "outtmpl": os.path.join(folder, "%(id)s.%(ext)s"), "max_filesize": 100 * 1024 * 1024}
        info = run_ytdl(opts, url, download=True)
        path = info.get("_path", "")
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        log.info("Music: downloaded format=%s codec=%s abr=%s", info.get("format_id"), info.get("acodec"), info.get("abr"))
        return path

    async def _prepare_audio(self, guild_id: int, track: Track) -> str:
        folder = os.path.join(CACHE_DIR, str(guild_id))
        shutil.rmtree(folder, ignore_errors=True)   # نمسح الأغنية اللي فاتت
        if track.duration and track.duration <= DOWNLOAD_MAX:
            try:
                return await asyncio.to_thread(self._download, track.page_url, folder)
            except Exception as exc:
                log.warning("Music: download failed, streaming instead: %s", exc)
        info = await asyncio.to_thread(self._extract, track.page_url)
        return info["url"]

    # ───── التشغيل ─────
    async def _play_next(self, guild: discord.Guild, force: bool = False) -> None:
        p = self.player(guild.id)
        async with p.lock:
            vc = guild.voice_client
            if vc is None or not vc_connected(vc):
                return
            if not force and (vc_playing(vc) or vc_paused(vc)):
                return
            if p.current is not None and not p.loop:
                p.history.append(p.current)
            seed = p.current
            if p.loop_queue and not p.loop and seed is not None:
                p.queue.append(seed)
            if not p.queue and not p.loop and p.autoplay and seed is not None and any(not m.bot for m in vc.channel.members):
                if (extra := await self._related(p, seed)) is not None:
                    p.queue.append(extra)
            if p.loop and p.current is not None:
                track = p.current
            elif p.queue:
                track = p.queue.popleft()
            else:
                p.current = None
                self._schedule_idle(guild)
                return
            lava = _is_lavalink(vc)
            try:   # رابط الصوت بينتهي، فبنجيبه وقت التشغيل
                if lava:
                    found = await wavelink.Playable.search(track.page_url)
                    if isinstance(found, wavelink.Playlist):
                        found = list(found.tracks)
                    if not found:
                        raise RuntimeError("Lavalink returned no tracks")
                    await vc.play(found[0], volume=int(p.volume * 100))
                    await self._lava_filter(vc, p.filter)
                else:
                    stops = p.stops
                    p.stream_url = await self._prepare_audio(guild.id, track)
                    if stops != p.stops or not vc_connected(vc):
                        return
                    source = self._source(p, 0)
            except Exception as exc:
                log.warning("Music: couldn't play %r in guild %s: %s", track.title, guild.id, exc)
                p.loop = False
                p.current = None
                await self._say(guild, f"❌ مقدرتش أشغّل **{track.title}**، هعدّي على اللي بعدها.\n```{type(exc).__name__}: {str(exc)[-600:]}```\ncookies: {_cookie_status()}")
                asyncio.create_task(self._play_next(guild))
                return
            was_loop = p.loop
            p.current = track
            p.played.append(track.page_url)
            if not lava:
                loop = self.bot.loop
                vc.play(source, after=lambda err: asyncio.run_coroutine_threadsafe(self._after(guild, err), loop),
                        bitrate=max(64, min(256, vc.channel.bitrate // 1000)), signal_type="music", expected_packet_loss=0.05)
        if not was_loop:
            await self._announce(guild, track)

    async def _after(self, guild: discord.Guild, err: Exception | None) -> None:
        if err:
            log.warning("Music: player error in guild %s: %s", guild.id, err)
        await self._play_next(guild)

    async def _say(self, guild: discord.Guild, text: str | None = None, embed: discord.Embed | None = None) -> None:
        ch = guild.get_channel(self.player(guild.id).text_channel or 0)
        if isinstance(ch, discord.abc.Messageable):
            kwargs: dict[str, Any] = {"allowed_mentions": discord.AllowedMentions.none()}
            if text:
                kwargs["content"] = text
            if embed:
                kwargs["embed"] = embed
            try:
                await ch.send(**kwargs)
            except discord.HTTPException:
                pass

    @staticmethod
    def _embed(title: str, track: Track) -> discord.Embed:
        e = discord.Embed(title=title, description=f"[{track.title}]({track.page_url})", color=GOLD)
        e.add_field(name="المدة", value=fmt_time(track.duration))
        e.add_field(name="بطلب", value=f"<@{track.requester}>")
        if track.thumbnail:
            e.set_thumbnail(url=track.thumbnail)
        return e

    def _schedule_idle(self, guild: discord.Guild, delay: int = IDLE_LEAVE, alone: bool = False) -> None:
        p = self.player(guild.id)
        if p.idle_task:
            p.idle_task.cancel()

        async def leave_later() -> None:
            await asyncio.sleep(delay)
            vc = guild.voice_client
            if vc is None:
                return
            if alone:
                if not any(not m.bot for m in vc.channel.members):
                    await self._leave(guild)
            elif not vc_playing(vc) and not vc_paused(vc):
                await self._leave(guild)

        p.idle_task = asyncio.create_task(leave_later())

    async def _leave(self, guild: discord.Guild) -> None:
        p = self.players.pop(guild.id, None)
        if p and p.idle_task:
            p.idle_task.cancel()
        if p:
            await self._drop_buttons(p)
        if guild.voice_client:
            await guild.voice_client.disconnect(force=True)

    # ───── مساعدات التشغيل ─────
    def _source(self, p: Player, start: float) -> discord.AudioSource:
        if mx.LIGHT:
            local = not is_url(p.stream_url)
            before = ("" if local else FFMPEG_BEFORE) + (f" -ss {start:.1f}" if start else "")
            # ملفات webm من يوتيوب صوتها Opus جاهز، فبننسخه. غير كده ffmpeg بيحوّله
            codec = "copy" if local and p.stream_url.endswith((".webm", ".opus")) else None
            return mx.OpusCounted(discord.FFmpegOpusAudio(p.stream_url, codec=codec, before_options=before, options="-vn"), start)
        af, speed, _ = mx.FILTERS[p.filter]
        before = (FFMPEG_BEFORE if is_url(p.stream_url) else "") + (f" -ss {start:.1f}" if start else "")
        options = "-vn" + (f' -af "{af}"' if af else "")
        return mx.Counted(discord.FFmpegPCMAudio(p.stream_url, before_options=before, options=options), p.volume, start, speed)

    @staticmethod
    async def _lava_filter(vc: Any, name: str) -> None:
        cfg, filters = mx.FILTERS[name][2], wavelink.Filters()
        if "eq" in cfg:
            filters.equalizer.set(bands=[{"band": b, "gain": g} for b, g in cfg["eq"].items()])
        if "rate" in cfg:
            filters.timescale.set(**{k: cfg[k] for k in ("speed", "pitch", "rate") if k in cfg})
        if "rotation" in cfg:
            filters.rotation.set(rotation_hz=cfg["rotation"])
        if cfg.get("karaoke"):
            filters.karaoke.set(level=1.0, mono_level=1.0, filter_band=220.0, filter_width=100.0)
        await vc.set_filters(filters)

    @staticmethod
    def _position(vc: Any) -> float:
        if _is_lavalink(vc):
            return vc.position / 1000
        return getattr(vc.source, "position", 0.0)

    def _restart(self, vc: Any, p: Player, start: float) -> None:
        """بيبدّل مصدر الصوت من غير ما الأغنية تتعتبر خلصت."""
        was_paused, old = vc_paused(vc), vc.source
        vc.source = self._source(p, start)
        if was_paused:
            vc.pause()
        if old is not None:
            old.cleanup()

    async def _related(self, p: Player, seed: Track) -> Track | None:
        m = re.search(r"(?:v=|youtu\.be/)([\w-]{11})", seed.page_url)
        if not m:
            return None
        try:
            entries = await asyncio.to_thread(self._playlist, f"https://www.youtube.com/watch?v={m[1]}&list=RD{m[1]}")
        except Exception as exc:
            log.info("Music: autoplay failed: %s", exc)
            return None
        for e in entries:
            d = entry_to_dict(e)
            if d and e.get("id") != m[1] and MIN_SECONDS <= (d["duration"] or 0) <= MAX_SECONDS                     and not any((e.get("id") or d["url"]) in u for u in p.played):
                return Track(d["title"], d["url"], d["duration"], self.bot.user.id, d["thumbnail"])
        return None

    async def _announce(self, guild: discord.Guild, track: Track) -> None:
        p = self.player(guild.id)
        ch = guild.get_channel(p.text_channel or 0)
        if not isinstance(ch, discord.abc.Messageable):
            return
        embed = self._embed("🎶 شغّال دلوقتي", track)
        if not self.icons:
            self.icons = await mx.load_icons(self.bot)
        kwargs: dict[str, Any] = {"embed": embed, "view": mx.Controls(self), "allowed_mentions": discord.AllowedMentions.none()}
        who = guild.get_member(track.requester)
        card = await mx.make_card(track.thumbnail, track.title, who.display_name if who else "", fmt_time(track.duration))
        if card:
            embed = discord.Embed(description=f"**[{track.title}]({track.page_url})**\nبطلب <@{track.requester}>", color=GOLD)
            kwargs["embed"] = embed
            embed.set_image(url="attachment://np.png")
            kwargs["file"] = discord.File(io.BytesIO(card), "np.png")
        await self._drop_buttons(p)
        base = (embed.description or "") if card else f"**[{track.title}]({track.page_url})**\nبطلب <@{track.requester}>"
        embed.clear_fields()
        embed.description = f"{base}\n\n{mx.progress_bar(0, track.duration)}"
        try:
            p.np_message = await ch.send(**kwargs)
        except discord.HTTPException:
            return
        task = asyncio.create_task(self._run_bar(guild, p.np_message, embed, base, track))
        self._bars.add(task)
        task.add_done_callback(self._bars.discard)

    async def _run_bar(self, guild: discord.Guild, message: discord.Message, embed: discord.Embed, base: str, track: Track) -> None:
        """بيحرّك شريط الأغنية كل 10 ثواني طول ما هي شغّالة."""
        last = ""
        while True:
            await asyncio.sleep(15)
            p, vc = self.players.get(guild.id), guild.voice_client
            if p is None or vc is None or p.current is not track or p.np_message is not message:
                return
            bar = mx.progress_bar(self._position(vc), track.duration)
            if bar == last:
                continue
            last = bar
            embed.description = f"{base}\n\n{bar}"
            try:
                await message.edit(embed=embed)
            except discord.HTTPException:
                return

    @staticmethod
    async def _drop_buttons(p: Player) -> None:
        if p.np_message:
            try:
                await p.np_message.edit(view=None)
            except discord.HTTPException:
                pass
            p.np_message = None

    # ───── المميزات الإضافية (أزرار + سلاش + كتابي) ─────
    async def act(self, guild: discord.Guild, member: discord.Member, send: Send, action: str, arg: str = "") -> None:
        p = self.player(guild.id)
        if action == "queue":
            return await send(embed=self._queue_embed(p), ephemeral=True)
        if action == "fav":
            if p.current is None:
                return await send("مفيش حاجة شغّالة.", ephemeral=True)
            t = p.current
            n = await mx.lib_add(member.id, mx.FAV, [{"title": t.title, "url": t.page_url, "duration": t.duration, "thumbnail": t.thumbnail}])
            return await send("⭐ اتضافت للمفضلة." if n else "هي في المفضلة أصلًا (أو المفضلة مليانة).", ephemeral=True)
        if action == "lyrics":
            title = arg or (p.current.title if p.current else "")
            if not title:
                return await send("مفيش حاجة شغّالة.", ephemeral=True)
            found = await mx.fetch_lyrics(title)
            if not found:
                return await send("❌ ملقتش كلمات للأغنية دي.", ephemeral=True)
            text = found[1] if len(found[1]) <= 4000 else found[1][:3990] + "…"
            return await send(embed=discord.Embed(title=found[0][:250], description=text, color=GOLD), ephemeral=True)

        vc = await self._same_channel(guild, member, send)
        if vc is None:
            return
        if mx.LIGHT and not _is_lavalink(vc) and action in ("volup", "voldown", "filter"):
            return await send("الصوت والفلاتر مقفولين في الوضع الخفيف. تقدر تعلّي وتوطّي من User Volume على البوت.", ephemeral=True)
        if action in ("volup", "voldown"):
            p.volume = max(10, min(100, round(p.volume * 100) + (10 if action == "volup" else -10))) / 100
            if _is_lavalink(vc):
                await vc.set_volume(int(p.volume * 100))
            elif isinstance(vc.source, discord.PCMVolumeTransformer):
                vc.source.volume = p.volume
            await send(f"🔊 الصوت {round(p.volume * 100)}%", ephemeral=True)
        elif action == "pause":
            if vc_paused(vc):
                vc_resume(vc)
                await send("▶️ كمّلت.")
            elif vc_playing(vc):
                vc_pause(vc)
                await send("⏸️ واقف مؤقتًا.")
            else:
                await send("مفيش حاجة شغّالة.", ephemeral=True)
        elif action == "next":
            if not p.queue and not p.autoplay and not p.loop_queue:
                return await send("مفيش أغنية بعدها في القايمة.", ephemeral=True)
            p.loop = False
            vc_stop(vc)
            await send("⏭️ التالي.")
        elif action == "prev":
            await self.do_previous(guild, member, send)
        elif action == "stop":
            await self.do_stop(guild, member, send)
        elif action == "loop":   # مقفول ← الأغنية ← القايمة
            if p.loop:
                p.loop, p.loop_queue = False, True
                await send("🔁 تكرار القايمة.")
            elif p.loop_queue:
                p.loop_queue = False
                await send("➡️ التكرار اتقفل.")
            else:
                p.loop = True
                await send("🔂 تكرار الأغنية.")
        elif action == "auto":
            p.autoplay = not p.autoplay
            await send("♾️ التشغيل التلقائي شغّال." if p.autoplay else "التشغيل التلقائي اتقفل.")
        elif action == "shuffle":
            items = list(p.queue)
            random.shuffle(items)
            p.queue = deque(items)
            await send(f"🔀 خلطت {len(items)} أغنية.")
        elif action == "clear":
            p.queue.clear()
            await send("🧹 فضّيت القايمة.")
        elif action in ("remove", "move"):
            nums = [int(x) for x in arg.split() if x.isdigit()]
            need = 1 if action == "remove" else 2
            if len(nums) != need or not all(1 <= n <= len(p.queue) for n in nums):
                return await send("اكتب رقم الأغنية زي ما هو ظاهر في القايمة.", ephemeral=True)
            track = p.queue[nums[0] - 1]
            del p.queue[nums[0] - 1]
            if action == "remove":
                await send(f"🗑️ شلت **{track.title}**")
            else:
                p.queue.insert(nums[1] - 1, track)
                await send(f"↕️ نقلت **{track.title}** لرقم {nums[1]}")
        elif action in ("forward", "back", "seek", "filter"):
            if p.current is None:
                return await send("مفيش حاجة شغّالة.", ephemeral=True)
            if action == "filter":
                name = arg.lower() or "off"
                if name not in mx.FILTERS:
                    return await send("الفلاتر: " + " | ".join(mx.FILTERS), ephemeral=True)
                pos = self._position(vc)
                p.filter = name
                if _is_lavalink(vc):
                    await self._lava_filter(vc, name)
                else:
                    self._restart(vc, p, pos)
                return await send(f"🎚️ الفلتر: **{name}**")
            try:
                parts = [int(x) for x in arg.split(":")]
            except ValueError:
                return await send("اكتب الوقت بالثواني أو دقيقة:ثانية.", ephemeral=True)
            value = 0
            for part in parts:
                value = value * 60 + part
            pos = self._position(vc)
            target = pos + value if action == "forward" else pos - value if action == "back" else value
            target = max(0, min(target, (p.current.duration or target + 1) - 1))
            if _is_lavalink(vc):
                await vc.seek(int(target * 1000))
            else:
                self._restart(vc, p, target)
            await send(f"⏩ وصلنا {fmt_time(int(target)) if target >= 1 else '0:00'}")

    async def on_button(self, interaction: discord.Interaction, action: str) -> None:
        await interaction.response.defer(ephemeral=action in ("queue", "fav", "lyrics", "volup", "voldown"), thinking=True)
        await self.act(interaction.guild, interaction.user, self._slash_send(interaction), action)

    async def _slash_act(self, interaction: discord.Interaction, action: str, arg: str = "") -> None:
        await interaction.response.defer(ephemeral=action == "lyrics", thinking=True)
        await self.act(interaction.guild, interaction.user, self._slash_send(interaction), action, arg)

    def _queue_embed(self, p: Player) -> discord.Embed:
        lines = []
        if p.current:
            lines.append(f"▶️ **{p.current.title}** `{fmt_time(p.current.duration)}`{' 🔁' if p.loop or p.loop_queue else ''}")
        lines += [f"`{i}.` {t.title[:80]} `{fmt_time(t.duration)}`" for i, t in enumerate(list(p.queue)[:15], 1)]
        if len(p.queue) > 15:
            lines.append(f"... و{len(p.queue) - 15} كمان")
        return discord.Embed(title="🎵 القايمة", description="\n".join(lines) or "فاضية.", color=GOLD)

    @music.command(name="shuffle", description="خلط القايمة")
    async def shuffle_cmd(self, interaction: discord.Interaction) -> None:
        await self._slash_act(interaction, "shuffle")

    @music.command(name="clear", description="تفريغ القايمة")
    async def clear_cmd(self, interaction: discord.Interaction) -> None:
        await self._slash_act(interaction, "clear")

    @music.command(name="remove", description="شيل أغنية من القايمة")
    async def remove_cmd(self, interaction: discord.Interaction, number: int) -> None:
        await self._slash_act(interaction, "remove", str(number))

    @music.command(name="move", description="غيّر ترتيب أغنية")
    async def move_cmd(self, interaction: discord.Interaction, number: int, to: int) -> None:
        await self._slash_act(interaction, "move", f"{number} {to}")

    @music.command(name="autoplay", description="تشغيل أغاني مشابهة لما القايمة تخلص")
    async def autoplay_cmd(self, interaction: discord.Interaction) -> None:
        await self._slash_act(interaction, "auto")

    @music.command(name="seek", description="روح لوقت معين (ثواني أو 1:30)")
    async def seek_cmd(self, interaction: discord.Interaction, time: str) -> None:
        await self._slash_act(interaction, "seek", time)

    @music.command(name="filter", description="فلاتر الصوت")
    @app_commands.choices(name=[app_commands.Choice(name=n, value=n) for n in mx.FILTERS])
    async def filter_cmd(self, interaction: discord.Interaction, name: str) -> None:
        await self._slash_act(interaction, "filter", name)

    @music.command(name="lyrics", description="كلمات الأغنية")
    async def lyrics_cmd(self, interaction: discord.Interaction, title: str | None = None) -> None:
        await self._slash_act(interaction, "lyrics", title or "")

    # ───── المفضلة والبلاي ليست ─────
    async def _play_saved(self, guild: discord.Guild, member: discord.Member, channel_id: int, owner: int, name: str, send: Send) -> None:
        items = await mx.lib_get(owner, name)
        if not items:
            return await send("القايمة دي فاضية أو مش موجودة.")
        await self.do_play(guild, member, channel_id, "", send, items=items)

    async def _show_saved(self, interaction: discord.Interaction, owner: int, name: str) -> None:
        items = await mx.lib_get(owner, name)
        text = "\n".join(f"`{i}.` {t['title'][:60]}" for i, t in enumerate(items, 1))[:4000]
        await interaction.response.send_message(embed=discord.Embed(title=name or "⭐ المفضلة", description=text or "فاضية.", color=GOLD), ephemeral=True)

    @fav.command(name="add", description="ضيف الأغنية الشغّالة للمفضلة")
    async def fav_add(self, interaction: discord.Interaction) -> None:
        await self._slash_act(interaction, "fav")

    @fav.command(name="list", description="اعرض المفضلة")
    async def fav_list(self, interaction: discord.Interaction) -> None:
        await self._show_saved(interaction, interaction.user.id, mx.FAV)

    @fav.command(name="play", description="شغّل المفضلة")
    async def fav_play(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        await self._play_saved(interaction.guild, interaction.user, interaction.channel_id, interaction.user.id, mx.FAV, self._slash_send(interaction))

    @fav.command(name="remove", description="شيل أغنية من المفضلة برقمها")
    async def fav_remove(self, interaction: discord.Interaction, number: int) -> None:
        items = await mx.lib_get(interaction.user.id, mx.FAV)
        if not 1 <= number <= len(items):
            return await interaction.response.send_message("رقم غلط.", ephemeral=True)
        await mx.lib_delete(interaction.user.id, mx.FAV, items[number - 1]["url"])
        await interaction.response.send_message("🗑️ اتشالت.", ephemeral=True)

    @playlist.command(name="save", description="احفظ القايمة الحالية، أو رابط بلاي ليست يوتيوب")
    async def pl_save(self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 40], url: str | None = None) -> None:
        await interaction.response.defer(ephemeral=True)
        uid, name = interaction.user.id, name.strip()
        names = [n for n, _ in await mx.lib_names(uid)]
        if not name or (name not in names and len(names) >= mx.MAX_LISTS):
            return await interaction.followup.send(f"اسم غير صالح، أو وصلت للحد ({mx.MAX_LISTS} قوايم).")
        if url:
            if not is_url(url):
                return await interaction.followup.send("ابعت رابط صحيح.")
            try:
                items, _ = await self._lookup(url)
            except Exception:
                items = []
        else:
            p = self.player(interaction.guild_id)
            tracks = ([p.current] if p.current else []) + list(p.queue)
            items = [{"title": t.title, "url": t.page_url, "duration": t.duration, "thumbnail": t.thumbnail} for t in tracks]
        added = await mx.lib_add(uid, name, items)
        await interaction.followup.send(f"💾 ضفت {added} أغنية في **{name}**." if added else "مفيش حاجة جديدة تتحفظ.")

    @playlist.command(name="load", description="شغّل بلاي ليست (بتاعتك أو بتاعة عضو)")
    async def pl_load(self, interaction: discord.Interaction, name: str, owner: discord.Member | None = None) -> None:
        await interaction.response.defer()
        await self._play_saved(interaction.guild, interaction.user, interaction.channel_id, (owner or interaction.user).id, name.strip(), self._slash_send(interaction))

    @playlist.command(name="list", description="قوايمك، أو أغاني قايمة معينة")
    async def pl_list(self, interaction: discord.Interaction, name: str | None = None) -> None:
        if name:
            return await self._show_saved(interaction, interaction.user.id, name.strip())
        rows = await mx.lib_names(interaction.user.id)
        await interaction.response.send_message("\n".join(f"• {n} ({c})" for n, c in rows) or "معندكش قوايم.", ephemeral=True)

    @playlist.command(name="delete", description="امسح بلاي ليست")
    async def pl_delete(self, interaction: discord.Interaction, name: str) -> None:
        if not name.strip():
            return await interaction.response.send_message("اكتب اسم القايمة.", ephemeral=True)
        await mx.lib_delete(interaction.user.id, name.strip())
        await interaction.response.send_message("🗑️ اتمسحت.", ephemeral=True)

    # ───── المنطق المشترك بين السلاش والاختصارات النصية ─────
    @staticmethod
    async def _same_channel(guild: discord.Guild, member: discord.Member, send: Send) -> discord.VoiceClient | None:
        vc = guild.voice_client
        if vc is None:
            await send("أنا مش في روم صوتي.", ephemeral=True)
            return None
        if member.voice is None or member.voice.channel != vc.channel:
            await send(f"ادخل {vc.channel.mention} الأول.", ephemeral=True)
            return None
        return vc

    async def do_play(self, guild: discord.Guild, member: discord.Member, channel_id: int, query: str, send: Send, items: list[dict] | None = None) -> None:
        if yt_dlp is None or (shutil.which("ffmpeg") is None and not lavalink_ready()):
            await send("التشغيل مش متاح: yt-dlp أو ffmpeg ناقصين على السيرفر.", ephemeral=True)
            return
        voice = member.voice
        if voice is None or voice.channel is None:
            await send("ادخل روم صوتي الأول.", ephemeral=True)
            return
        vc = guild.voice_client
        if vc is not None and vc.channel != voice.channel:
            await send(f"أنا شغّال في {vc.channel.mention}، ادخل هناك.", ephemeral=True)
            return
        p = self.player(guild.id)
        if len(p.queue) >= MAX_QUEUE:
            await send(f"القايمة وصلت الحد ({MAX_QUEUE}).")
            return
        playlist = items is not None
        if items is None:
            try:
                items, playlist = await self._lookup(query.strip())
            except Exception as exc:
                log.info("Music: lookup failed for %r: %s", query, exc)
                await send("❌ حصلت مشكلة وأنا بدوّر. جرّب تاني بعد شوية.")
                return
        if not items:
            await send("❌ مقدرتش ألاقي حاجة مناسبة بالاسم ده. جرّب اسم الفنان مع اسم الأغنية.")
            return
        items = items[: MAX_QUEUE - len(p.queue)]
        vc = guild.voice_client
        if vc is None:
            perms = voice.channel.permissions_for(guild.me)
            if not (perms.connect and perms.speak):
                await send("محتاج صلاحية Connect و Speak في الروم ده.", ephemeral=True)
                return
            try:
                if lavalink_ready():
                    vc = await voice.channel.connect(cls=wavelink.Player, self_deaf=True)
                    vc.autoplay = wavelink.AutoPlayMode.disabled   # القايمة بتاعتنا إحنا مش بتاعة wavelink
                else:
                    vc = await voice.channel.connect(self_deaf=True)
            except Exception as exc:
                log.warning("Music: couldn't connect to voice in guild %s: %s", guild.id, exc)
                await send("❌ معرفتش أدخل الروم الصوتي. تأكد إن discord.py[voice] متثبّتة.", ephemeral=True)
                return
        tracks = [Track(d["title"], d["url"], d["duration"], member.id, d["thumbnail"]) for d in items]
        p.queue.extend(tracks)
        p.text_channel = channel_id
        if p.idle_task:
            p.idle_task.cancel()
        busy = vc_playing(vc) or vc_paused(vc) or p.current is not None
        if playlist:
            await send(f"📃 ضفت **{len(tracks)}** أغنية من البلاي ليست" + (" للقايمة." if busy else ". هبدأ بيها."))
        elif busy:
            await send(embed=self._embed(f"➕ اتضافت للقايمة (#{len(p.queue)})", tracks[0]))
        else:
            await send(f"🔎 لقيت: **{tracks[0].title}**")
        if not busy:
            await self._play_next(guild)

    async def do_resume(self, guild: discord.Guild, member: discord.Member, send: Send) -> bool:
        vc = await self._same_channel(guild, member, send)
        if vc is None:
            return False
        if vc_paused(vc):
            vc_resume(vc)
            await send("▶️ كمّلت.")
            return True
        return False

    async def do_next(self, guild: discord.Guild, member: discord.Member, send: Send) -> None:
        vc = await self._same_channel(guild, member, send)
        if vc is None:
            return
        p = self.player(guild.id)
        if not p.queue and not p.autoplay and not p.loop_queue:
            await send("مفيش أغنية بعدها في القايمة.", ephemeral=True)
            return
        p.loop = False
        vc_stop(vc)   # after بيشغّل اللي بعدها
        await send("⏭️ التالي.")

    async def do_previous(self, guild: discord.Guild, member: discord.Member, send: Send) -> None:
        vc = await self._same_channel(guild, member, send)
        if vc is None:
            return
        p = self.player(guild.id)
        if not p.history:
            await send("مفيش أغنية قبلها.", ephemeral=True)
            return
        last = p.history.pop()
        if p.current is not None:
            p.queue.appendleft(p.current)   # الحالية ترجع تاني بعد السابقة
        p.queue.appendleft(last)
        p.current = None                    # عشان _play_next ما يحطّهاش في التاريخ
        p.loop = False
        if vc_playing(vc) or vc_paused(vc):
            vc_stop(vc)
        else:
            await self._play_next(guild)
        await send("⏮️ السابق.")

    async def do_stop(self, guild: discord.Guild, member: discord.Member, send: Send) -> None:
        vc = await self._same_channel(guild, member, send)
        if vc is None:
            return
        p = self.player(guild.id)
        p.queue.clear()
        p.loop = p.loop_queue = p.autoplay = False
        p.stops += 1
        p.current = None
        await self._drop_buttons(p)
        if vc_playing(vc) or vc_paused(vc):
            vc_stop(vc)
        self._schedule_idle(guild)
        await send("⏹️ وقفت ومسحت القايمة.")

    # ───── الاختصارات النصية ─────
    SHORTCUTS = {norm("تشغيل"): "play", norm("توقيف"): "stop", norm("التالي"): "next", norm("السابق"): "prev"}
    # من غير معطيات
    EXTRA = {norm(k): v for k, v in {"خلط": "shuffle", "تفريغ": "clear", "تكرار": "loop", "تلقائي": "auto",
                                     "القايمة": "queue", "كلمات": "lyrics", "مفضلة": "fav", "مؤقت": "pause"}.items()}
    # لازم بعدها أرقام (أو اسم فلتر)، عشان الكلام العادي ما يتفسّرش أمر
    WITH_ARG = {norm(k): v for k, v in {"شيل": "remove", "رتب": "move", "قدم": "forward", "رجع": "back", "فلتر": "filter"}.items()}

    @commands.Cog.listener("on_message")
    async def text_shortcuts(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        parts = message.content.strip().split(None, 1)
        if not parts or len(message.content) > 300:
            return
        action = self.SHORTCUTS.get(norm(parts[0]))
        rest = parts[1].strip() if len(parts) > 1 else ""
        word = norm(parts[0])
        extra = self.EXTRA.get(word) if not rest else None
        if word in self.WITH_ARG and (rest.lower() in mx.FILTERS if word == norm("فلتر") else re.fullmatch(r"[\d: ]+", rest)):
            extra = self.WITH_ARG[word]
        saved = word == norm("مفضلتي") and not rest
        if extra is None and not saved and (action is None or (action != "play" and rest)):
            return   # «توقيف/التالي/السابق» بس لو الرسالة كلمة واحدة، عشان الكلام العادي ما يتفسّرش أمر

        async def send(text: str | None = None, *, embed: discord.Embed | None = None, ephemeral: bool = False) -> None:
            kwargs: dict[str, Any] = {"mention_author": False}
            if text:
                kwargs["content"] = text
            if embed:
                kwargs["embed"] = embed
            try:
                await message.reply(**kwargs)
            except discord.HTTPException:
                pass

        guild, member = message.guild, message.author
        if saved:
            await self._play_saved(guild, member, message.channel.id, member.id, mx.FAV, send)
        elif extra:
            if guild.voice_client is not None:   # البوت مش في روم = كلام عادي
                await self.act(guild, member, send, extra, rest)
        elif action == "play":
            if rest:
                async with message.channel.typing():
                    await self.do_play(guild, member, message.channel.id, rest, send)
            elif guild.voice_client is None or not await self.do_resume(guild, member, send):
                await send("اكتب اسم الأغنية بعد الكلمة، مثلًا: `تشغيل اسم الأغنية`")
        elif action == "stop":
            await self.do_stop(guild, member, send)
        elif action == "next":
            await self.do_next(guild, member, send)
        else:
            await self.do_previous(guild, member, send)

    # ───── أوامر السلاش ─────
    @staticmethod
    def _slash_send(interaction: discord.Interaction) -> Send:
        async def send(text: str | None = None, *, embed: discord.Embed | None = None, ephemeral: bool = False) -> None:
            kwargs: dict[str, Any] = {"ephemeral": ephemeral}
            if text:
                kwargs["content"] = text
            if embed:
                kwargs["embed"] = embed
            if interaction.response.is_done():
                await interaction.followup.send(**kwargs)
            else:
                await interaction.response.send_message(**kwargs)
        return send

    @music.command(name="play", description="شغّل أغنية بالاسم أو الرابط (أو بلاي ليست)")
    @app_commands.describe(query="اسم الأغنية أو رابط")
    async def play(self, interaction: discord.Interaction, query: str) -> None:
        await interaction.response.defer()
        await self.do_play(interaction.guild, interaction.user, interaction.channel_id, query, self._slash_send(interaction))

    @music.command(name="next", description="الأغنية اللي بعدها في القايمة")
    async def next_(self, interaction: discord.Interaction) -> None:
        await self.do_next(interaction.guild, interaction.user, self._slash_send(interaction))

    @music.command(name="previous", description="الأغنية اللي قبلها")
    async def previous(self, interaction: discord.Interaction) -> None:
        await self.do_previous(interaction.guild, interaction.user, self._slash_send(interaction))

    @music.command(name="skip", description="عدّي الأغنية الحالية")
    async def skip(self, interaction: discord.Interaction) -> None:
        send = self._slash_send(interaction)
        vc = await self._same_channel(interaction.guild, interaction.user, send)
        if vc is None:
            return
        if not (vc_playing(vc) or vc_paused(vc)):
            await send("مفيش حاجة شغّالة.", ephemeral=True)
            return
        self.player(interaction.guild_id).loop = False
        vc_stop(vc)
        await send("⏭️ اتعدّت.")

    @music.command(name="pause", description="إيقاف مؤقت")
    async def pause(self, interaction: discord.Interaction) -> None:
        send = self._slash_send(interaction)
        vc = await self._same_channel(interaction.guild, interaction.user, send)
        if vc is None:
            return
        if vc_playing(vc):
            vc_pause(vc)
            await send("⏸️ واقف مؤقتًا.")
        else:
            await send("مفيش حاجة شغّالة.", ephemeral=True)

    @music.command(name="resume", description="كمّل التشغيل")
    async def resume(self, interaction: discord.Interaction) -> None:
        send = self._slash_send(interaction)
        if interaction.guild.voice_client is not None and not await self.do_resume(interaction.guild, interaction.user, send):
            await send("مفيش حاجة واقفة.", ephemeral=True)
        elif interaction.guild.voice_client is None:
            await send("أنا مش في روم صوتي.", ephemeral=True)

    @music.command(name="stop", description="وقف التشغيل ومسح القايمة")
    async def stop(self, interaction: discord.Interaction) -> None:
        await self.do_stop(interaction.guild, interaction.user, self._slash_send(interaction))

    @music.command(name="leave", description="خروج البوت من الروم الصوتي")
    async def leave(self, interaction: discord.Interaction) -> None:
        send = self._slash_send(interaction)
        if await self._same_channel(interaction.guild, interaction.user, send) is None:
            return
        await self._leave(interaction.guild)
        await send("👋 خرجت.")

    @music.command(name="queue", description="قايمة الأغاني")
    async def queue(self, interaction: discord.Interaction) -> None:
        p = self.player(interaction.guild_id)
        if p.current is None and not p.queue:
            await interaction.response.send_message("القايمة فاضية.", ephemeral=True)
            return
        lines = []
        if p.current:
            lines.append(f"▶️ **{p.current.title}** `{fmt_time(p.current.duration)}`{' 🔁' if p.loop else ''}")
        lines += [f"`{i}.` {t.title} `{fmt_time(t.duration)}`" for i, t in enumerate(list(p.queue)[:15], 1)]
        if len(p.queue) > 15:
            lines.append(f"... و{len(p.queue) - 15} كمان")
        await interaction.response.send_message(embed=discord.Embed(title="🎵 القايمة", description="\n".join(lines), color=GOLD))

    @music.command(name="nowplaying", description="الأغنية الشغّالة دلوقتي")
    async def nowplaying(self, interaction: discord.Interaction) -> None:
        p = self.player(interaction.guild_id)
        if p.current is None:
            await interaction.response.send_message("مفيش حاجة شغّالة.", ephemeral=True)
            return
        await interaction.response.send_message(embed=self._embed("🎶 شغّال دلوقتي", p.current))

    @music.command(name="volume", description="مستوى الصوت (1 إلى 100)")
    @app_commands.describe(level="من 1 لـ 100")
    async def volume(self, interaction: discord.Interaction, level: app_commands.Range[int, 1, 100]) -> None:
        send = self._slash_send(interaction)
        vc = await self._same_channel(interaction.guild, interaction.user, send)
        if vc is None:
            return
        p = self.player(interaction.guild_id)
        p.volume = level / 100
        if _is_lavalink(vc):
            await vc.set_volume(int(p.volume * 100))
        elif isinstance(vc.source, discord.PCMVolumeTransformer):
            vc.source.volume = p.volume
        await send(f"🔊 الصوت {level}%")

    @music.command(name="loop", description="تكرار الأغنية الحالية (شغّال/مقفول)")
    async def loop(self, interaction: discord.Interaction) -> None:
        send = self._slash_send(interaction)
        if await self._same_channel(interaction.guild, interaction.user, send) is None:
            return
        p = self.player(interaction.guild_id)
        p.loop, p.loop_queue = not p.loop, False
        await send("🔁 التكرار شغّال." if p.loop else "➡️ التكرار اتقفل.")

    # ───── خروج لوحده لو الروم فضي ─────
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState) -> None:
        guild = member.guild
        if self.bot.user and member.id == self.bot.user.id and after.channel is None:
            self.players.pop(guild.id, None)   # البوت اتفصل أو اتشال من الروم
            return
        vc = guild.voice_client
        if vc is None or vc.channel is None or (before.channel != vc.channel and after.channel != vc.channel):
            return
        if not any(not m.bot for m in vc.channel.members):
            self._schedule_idle(guild, ALONE_LEAVE, alone=True)

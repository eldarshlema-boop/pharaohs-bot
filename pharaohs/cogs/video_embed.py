"""تضمين الفيديوهات: أي لينك فيديو من تيك توك / إنستجرام / X / فيسبوك / ريديت / شورتس... البوت بيرد عليه بكارت فيه
صاحب الفيديو والكابشن والإحصائيات والفيديو نفسه، وأزرار «افتح في المنصة» و«معلومات» و«النص».

التحميل كله بـ yt-dlp (بيدعم مئات المواقع)، فمحتاج تحدّثه من وقت للتاني:  pip install -U yt-dlp
"""
from __future__ import annotations

import asyncio
import copy
import datetime as dt
import glob
import json
import os
import re
import io
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin, urlparse

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.config.video import (
    VIDEO_CAPTION_CHARS,
    VIDEO_COOKIES_FILE,
    VIDEO_DEFAULT_COLOR,
    VIDEO_EMBED_ENABLED,
    VIDEO_EXTRA_DOMAINS,
    VIDEO_FAST_TIMEOUT,
    VIDEO_MAX_DURATION,
    VIDEO_MAX_LINKS,
    VIDEO_MAX_MB,
    VIDEO_OFF_CMDS,
    VIDEO_OFF_GIF,
    VIDEO_ON_CMDS,
    VIDEO_ON_GIF,
    VIDEO_PARALLEL,
    VIDEO_SITES,
    VIDEO_SUPPRESS_ORIGINAL,
    VIDEO_TIKTOK_NATIVE,
    VIDEO_TIKWM,
    VIDEO_TIMEOUT,
    VIDEO_TRANSCRIBE_MAX_MB,
    VIDEO_TRANSCRIBE_MODEL,
    VIDEO_USER_COOLDOWN,
    VIDEO_VIEW_TIMEOUT,
    VIDEO_YOUTUBE_ALL,
)
from pharaohs.config.core import BOT_OWNER_IDS, ROOT_DIR
from pharaohs.logsetup import log
from pharaohs.utils.embeds import EMBED_ERR, EMBED_OK, _EMBED_ICON, compact_number, make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ التعرّف على اللينكات ═════════════════════════════
# اللينك اللي بين < > ديسكورد بيعتبره «من غير معاينة»، فبنحترم ده ونتجاهله
_URL_RE = re.compile(r"(?<![<\w])https?://[^\s<>\"'`|]+", re.IGNORECASE)
_TRAILING = ".,;:!?)]}،؛؟"
_FFMPEG = shutil.which("ffmpeg") is not None
_OFF_FLAG = "video_embed_off:{}"
_TASHKEEL = re.compile("[\u0610-\u061A\u064B-\u065F\u0670\u0640]")


def _norm_cmd(text: str) -> str:
    """توحيد الكتابة (تشكيل، أشكال الألف/الياء/التاء المربوطة، مسافات، حروف كبيرة) عشان الاختصار يشتغل بأي شكل."""
    text = _TASHKEEL.sub("", text)
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        text = text.replace(a, b)
    return re.sub(r"\s+", " ", text).strip().lower()


_ON_SET = {_norm_cmd(c) for c in VIDEO_ON_CMDS}
_OFF_SET = {_norm_cmd(c) for c in VIDEO_OFF_CMDS}


@dataclass
class Site:
    name: str
    emoji: str
    color: int


def match_site(url: str) -> Site | None:
    """بيرجّع المنصة لو اللينك فيديو من منصة مدعومة (وإلا None)."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    path = parsed.path or "/"
    if not host:
        return None
    if path.strip("/") == "":   # صفحة رئيسية: مش فيديو
        return None
    for domains, name, emoji, color, path_re in VIDEO_SITES:
        if not any(host == d or host.endswith("." + d) for d in domains):
            continue
        if domains[0] == "youtube.com" and not VIDEO_YOUTUBE_ALL:
            if not (path.startswith("/shorts/") and host != "youtu.be"):
                return None
        elif path_re and not re.search(path_re, path):
            continue   # ممكن يتطابق مع صف تاني لنفس الدومين (زي clips.twitch.tv)
        return Site(name, emoji, color)
    if any(host == d or host.endswith("." + d) for d in VIDEO_EXTRA_DOMAINS):
        return Site(host.removeprefix("www."), "🎞️", VIDEO_DEFAULT_COLOR)
    return None


def find_video_links(content: str, limit: int = VIDEO_MAX_LINKS) -> list[tuple[str, Site]]:
    out: list[tuple[str, Site]] = []
    seen: set[str] = set()
    for raw in _URL_RE.findall(content or ""):
        url = raw.rstrip(_TRAILING)
        site = match_site(url)
        if site is None or url in seen:
            continue
        seen.add(url)
        out.append((url, site))
        if len(out) >= limit:
            break
    return out


# ═════════════════════════════ البيانات ═════════════════════════════
@dataclass
class VideoData:
    page_url: str
    site: Site
    title: str = ""
    uploader: str = ""
    handle: str = ""
    uploader_url: str = ""
    duration: int = 0
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    views: int | None = None
    upload_date: str = ""
    resolution: str = ""
    thumbnail: str = ""
    subs: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    file_path: str | None = None
    file_size: int = 0
    note: str = ""            # سبب عدم رفع الفيديو (طويل / كبير...)
    transcript: str | None = None


class _QuietLogger:
    def debug(self, msg: str) -> None: ...
    def info(self, msg: str) -> None: ...
    def warning(self, msg: str) -> None: ...
    def error(self, msg: str) -> None: ...


def _int_or_none(v: Any) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _ydl_opts(**extra: Any) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True, "no_warnings": True, "noplaylist": True, "logger": _QuietLogger(),
        "socket_timeout": 20, "retries": 2, "extractor_retries": 1, "restrictfilenames": True,
        "playlist_items": "1", "geo_bypass": True,
        "check_formats": False,                 # من غير فحص HEAD لكل فورمات (بيوفّر ثواني)
        "noprogress": True, "no_color": True,
        "concurrent_fragment_downloads": 4,     # تحميل أجزاء HLS/DASH بالتوازي
    }
    if VIDEO_COOKIES_FILE and os.path.isfile(VIDEO_COOKIES_FILE):
        opts["cookiefile"] = VIDEO_COOKIES_FILE
    opts.update(extra)
    return opts


def _format_ladder(max_bytes: int) -> list[str]:
    """تشكيلة فورمات من الأحسن للأصغر؛ بنجرّب واحد واحد لحد ما الحجم يبقى مناسب."""
    n = max_bytes
    if _FFMPEG:
        return [
            f"bv*[vcodec~='^(h264|avc)'][height<=720]+ba[ext=m4a]/b[ext=mp4][height<=720]/bv*[height<=720]+ba/b[height<=720]/b",
            f"bv*[vcodec~='^(h264|avc)'][height<=480]+ba[ext=m4a]/b[ext=mp4][height<=480]/bv*[height<=480]+ba/b[height<=480]",
            "bv*[height<=360]+ba/b[height<=360]/w",
        ]
    return [
        f"b[ext=mp4][filesize<?{n}][filesize_approx<?{n}]/b[filesize<?{n}][filesize_approx<?{n}]/b[ext=mp4]/b",
        "w[ext=mp4]/w",
    ]


def _est_size(f: dict[str, Any], duration: int) -> int | None:
    sz = f.get("filesize") or f.get("filesize_approx")
    if sz:
        return int(sz)
    tbr = f.get("tbr") or ((f.get("vbr") or 0) + (f.get("abr") or 0))
    return int(tbr * 1000 / 8 * duration) if tbr and duration else None


def _pick_format(info: dict[str, Any], max_bytes: int) -> str | None:
    """بيختار من الفورمات المتاحة أحسن جودة (لحد 720p) حجمها المتوقع داخل الحد، فالتحميل بيتم مرة واحدة غالبًا.
    بيفضّل: ملف واحد جاهز (من غير دمج) > h264 (بيشتغل في ديسكورد) > جودة أعلى > https."""
    fmts = [f for f in (info.get("formats") or []) if f.get("format_id")]
    dur = int(info.get("duration") or 0)
    has_v = lambda f: f.get("vcodec") not in (None, "none")   # noqa: E731
    has_a = lambda f: f.get("acodec") not in (None, "none")   # noqa: E731
    h = lambda f: int(f.get("height") or 0)                    # noqa: E731
    fits = lambda sz: sz is None or sz <= max_bytes            # noqa: E731

    def score(f: dict[str, Any]) -> tuple[int, int, int, int]:
        return (str(f.get("vcodec", "")).startswith(("avc", "h264")), f.get("ext") == "mp4", h(f), str(f.get("protocol", "")).startswith("http"))   # type: ignore[return-value]

    prog = [f for f in fmts if has_v(f) and has_a(f) and h(f) <= 720 and fits(_est_size(f, dur))]
    if prog:
        return str(max(prog, key=score)["format_id"])
    if not _FFMPEG:
        return None
    audios = [f for f in fmts if has_a(f) and not has_v(f)]
    if not audios:
        return None
    audio = min(audios, key=lambda f: _est_size(f, dur) or 10**9)
    a_sz = _est_size(audio, dur) or 0
    vids = [f for f in fmts if has_v(f) and not has_a(f) and 0 < h(f) <= 720 and fits((_est_size(f, dur) or 0) + a_sz if _est_size(f, dur) else None)]
    if vids:
        return f"{max(vids, key=score)['format_id']}+{audio['format_id']}"
    return None


def _find_downloaded(workdir: str, stem: str) -> str | None:
    skip = (".part", ".ytdl", ".json", ".vtt", ".srt", ".jpg", ".png", ".webp")
    for p in sorted(glob.glob(os.path.join(workdir, stem + ".*"))):
        if not p.endswith(skip) and os.path.isfile(p):
            return p
    return None


def _fetch_sync(url: str, site: Site, workdir: str, max_bytes: int) -> VideoData:
    """(بيشتغل في thread) بيجيب بيانات الفيديو وبينزّله لو في الحجم المسموح."""
    import yt_dlp

    t0 = time.monotonic()
    with yt_dlp.YoutubeDL(_ydl_opts(skip_download=True)) as ydl:
        info = ydl.extract_info(url, download=False)
    t_extract = time.monotonic() - t0
    if info is None:
        raise RuntimeError("no info")
    if info.get("_type") == "playlist":
        entries = [e for e in (info.get("entries") or []) if e]
        if not entries:
            raise RuntimeError("empty playlist")
        info = entries[0]
    if info.get("is_live"):
        raise RuntimeError("live stream")

    w, h = info.get("width"), info.get("height")
    handle = str(info.get("uploader_id") or info.get("channel_id") or "")
    uploader = str(info.get("uploader") or info.get("channel") or handle or "")
    caption = str(info.get("description") or info.get("title") or "")
    if info.get("title") and len(str(info["title"])) > len(caption) and not info.get("description"):
        caption = str(info["title"])
    data = VideoData(
        page_url=str(info.get("webpage_url") or url),
        site=site,
        title=caption.strip(),
        uploader=uploader,
        handle=handle.lstrip("@") if handle and handle != uploader else "",
        uploader_url=str(info.get("uploader_url") or info.get("channel_url") or ""),
        duration=int(info.get("duration") or 0),
        likes=_int_or_none(info.get("like_count")),
        comments=_int_or_none(info.get("comment_count")),
        shares=_int_or_none(info.get("repost_count")),
        views=_int_or_none(info.get("view_count")),
        upload_date=str(info.get("upload_date") or ""),
        resolution=f"{w}×{h}" if w and h else "",
        thumbnail=str(info.get("thumbnail") or ""),
        subs={**(info.get("automatic_captions") or {}), **(info.get("subtitles") or {})},
    )

    if data.duration and data.duration > VIDEO_MAX_DURATION:
        data.note = f"الفيديو طويل ({data.duration // 60} دقيقة)، فمترفعش هنا."
        return data

    picked = _pick_format(info, max_bytes)
    t1 = time.monotonic()
    bad_codec = False
    for fmt in ([picked] if picked else []) + _format_ladder(max_bytes):
        for old in glob.glob(os.path.join(workdir, "video.*")):
            os.remove(old)
        opts = _ydl_opts(format=fmt, outtmpl=os.path.join(workdir, "video.%(ext)s"), merge_output_format="mp4",
                         max_filesize=int(max_bytes * 3))
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.process_ie_result(copy.deepcopy(info), download=True)
        except Exception as e:   # فورمات مش متاح أو فوق الحد: نجرّب اللي بعده
            log.debug("video format %r failed for %s: %s", fmt, url, e)
            continue
        path = _find_downloaded(workdir, "video")
        if path is None:
            continue
        size = os.path.getsize(path)
        if not _is_video_file(path) or _probe_codec(path) in ("hevc", "av1"):
            bad_codec = True   # ملف مش فيديو أو بكودك ديسكورد مش بيعرضه: نجرّب فورمات تاني
            os.remove(path)
            continue
        if size <= max_bytes:
            data.file_path, data.file_size = path, size
            log.info("video %s: extract %.1fs, download %.1fs, %.1fMB (format %s)", site.name, t_extract,
                     time.monotonic() - t1, size / 1048576, fmt if len(fmt) < 40 else "ladder")
            return data
    data.note = ("الفيديو بكودك ديسكورد مش بيعرضه، افتحه من الزرار." if bad_codec
                 else f"الفيديو أكبر من حد الرفع ({max_bytes // (1024 * 1024)}MB).")
    return data


def _download_audio_sync(url: str, workdir: str) -> str | None:
    """(thread) بينزّل الصوت بس لتفريغه."""
    import yt_dlp

    limit = VIDEO_TRANSCRIBE_MAX_MB * 1024 * 1024
    fmt = f"ba[filesize<?{limit}][filesize_approx<?{limit}]/ba/w"
    opts = _ydl_opts(format=fmt, outtmpl=os.path.join(workdir, "audio.%(ext)s"))
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])
    path = _find_downloaded(workdir, "audio")
    if path and os.path.getsize(path) <= limit:
        return path
    return None



# ═════════════════════════════ فحص الملف المحمّل ═════════════════════════════
def _is_video_file(path: str) -> bool:
    """بيتأكد إن الملف فيديو فعلًا (MP4/MOV أو WebM) مش صفحة خطأ أو ملف تالف اتحفظ باسم .mp4."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return False
    return head[4:8] == b"ftyp" or head[:4] == b"\x1a\x45\xdf\xa3"


def _probe_codec(path: str) -> str:
    """بيعرف كود الفيديو من غير ffprobe: avc1=H.264 (يشتغل في كل مكان)، hvc1/hev1=HEVC، av01=AV1."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            blob = f.read(1 << 20)
            if size > (1 << 20):
                f.seek(max(0, size - (4 << 20)))
                blob += f.read(4 << 20)
    except OSError:
        return "unknown"
    for tag, name in ((b"avc1", "h264"), (b"avc3", "h264"), (b"hvc1", "hevc"), (b"hev1", "hevc"), (b"av01", "av1"), (b"vp09", "vp9")):
        if tag in blob:
            return name
    return "unknown"


async def _ensure_playable(path: str, max_bytes: int) -> str:
    """بيتأكد إن الملف فيديو وبكودك ديسكورد بيعرضه. HEVC/AV1 بيتحوّل لـ H.264 لو ffmpeg موجود، وإلا بيترفض
    (فنجرّب المسار اللي بعده). بيرجّع اسم الكودك. بيرفع RuntimeError أو _TooBig لو الملف مينفعش."""
    if not await asyncio.to_thread(_is_video_file, path):
        raise RuntimeError("الملف اللي نزل مش فيديو (غالبًا صفحة خطأ من المنصة)")
    codec = await asyncio.to_thread(_probe_codec, path)
    if codec not in ("hevc", "av1"):
        return codec
    if not _FFMPEG:
        raise RuntimeError(f"الفيديو بكودك {codec} ومفيش ffmpeg لتحويله (ديسكورد مش بيعرضه)")
    out = os.path.splitext(path)[0] + "_h264.mp4"
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", "-loglevel", "error", "-i", path, "-c:v", "libx264", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p",
        "-vf", "scale='min(1280,iw)':-2", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", out,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), 120)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError("تحويل الفيديو لـ H.264 خد أكتر من دقيقتين")
    if proc.returncode != 0 or not os.path.exists(out):
        raise RuntimeError(f"ffmpeg فشل في التحويل: {(err or b'').decode(errors='ignore')[-120:]}")
    if os.path.getsize(out) > max_bytes:
        raise _TooBig(os.path.getsize(out))
    os.replace(out, path)
    return "h264 (converted)"


# ═════════════════════════════ المسار السريع لتيك توك ═════════════════════════════
TIKWM_API = "https://www.tikwm.com/api/"
_BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/124.0.0.0 Safari/537.36")
_REHYDRATE_RE = re.compile(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', re.S)


class _TooBig(Exception):
    """الملف أكبر من حد الرفع."""


def _ymd(ts: Any) -> str:
    try:
        return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc).strftime("%Y%m%d")
    except (TypeError, ValueError, OSError):
        return ""


def parse_tiktok_page(html: str) -> dict[str, Any]:
    """بيطلّع بيانات الفيديو (itemStruct) من JSON اللي جوّه صفحة تيك توك."""
    m = _REHYDRATE_RE.search(html)
    if not m:
        raise ValueError("صفحة تيك توك مفيهاش بيانات (غالبًا حظر/كابتشا لـ IP السيرفر)")
    scope = json.loads(m.group(1)).get("__DEFAULT_SCOPE__", {})
    detail = scope.get("webapp.video-detail") or {}
    item = (detail.get("itemInfo") or {}).get("itemStruct")
    if not item:
        raise ValueError(f"الفيديو مش متاح (status {detail.get('statusCode')})")
    return item


def _tiktok_candidates(item: dict[str, Any], max_bytes: int) -> tuple[list[str], bool]:
    """لينكات التحميل بالترتيب: h264 الأعلى جودة اللي حجمه داخل الحد الأول. بيرجّع (اللينكات، فيه حاجة كبيرة؟)."""
    video = item.get("video") or {}
    ranked: list[tuple[int, int, str]] = []
    oversize = False
    for br in video.get("bitrateInfo") or []:
        addr = br.get("PlayAddr") or {}
        urls = addr.get("UrlList") or []
        if not urls:
            continue
        size = _int_or_none(addr.get("DataSize")) or 0
        if size and size > max_bytes:
            oversize = True
            continue
        h264 = str(br.get("CodecType", "")).lower() == "h264"
        ranked.append((int(h264), int(br.get("Bitrate") or 0), str(urls[-1])))
    ranked.sort(reverse=True)
    out = [u for _, _, u in ranked]
    for key in ("playAddr", "downloadAddr"):
        u = video.get(key)
        if isinstance(u, str) and u and u not in out:
            out.append(u)
    return out, oversize


async def _http_download(session: aiohttp.ClientSession, url: str, dest: str, max_bytes: int, headers: dict[str, str]) -> int:
    async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=40)) as r:
        if r.status not in (200, 206):
            raise RuntimeError(f"HTTP {r.status}")
        if r.content_length and r.content_length > max_bytes:
            raise _TooBig(r.content_length)
        buf = bytearray()
        async for chunk in r.content.iter_chunked(1 << 16):
            buf += chunk
            if len(buf) > max_bytes:
                raise _TooBig(len(buf))
    if len(buf) < 1024:
        raise RuntimeError("الملف فاضي")
    await asyncio.to_thread(lambda: open(dest, "wb").write(bytes(buf)))
    return len(buf)


async def tiktok_native(url: str, site: Site, workdir: str, max_bytes: int) -> VideoData:
    """بيقرا صفحة تيك توك مباشرة (من غير yt-dlp) وبينزّل الفيديو بنفس الكوكيز: أسرع مسار."""
    headers = {"User-Agent": _BROWSER_UA, "Accept-Language": "en-US,en;q=0.9",
               "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    jar = aiohttp.CookieJar(unsafe=True)
    async with aiohttp.ClientSession(cookie_jar=jar) as session:
        async with session.get(url, headers=headers, allow_redirects=True, timeout=aiohttp.ClientTimeout(total=12)) as r:
            if r.status != 200:
                raise RuntimeError(f"الصفحة رجّعت HTTP {r.status}")
            final_url = str(r.url).split("?", 1)[0]
            html = await r.text()
        item = parse_tiktok_page(html)
        author, stats, video = item.get("author") or {}, item.get("stats") or {}, item.get("video") or {}
        uid = str(author.get("uniqueId") or "")
        w, h = video.get("width"), video.get("height")
        subs: dict[str, list[dict[str, Any]]] = {}
        for sub in video.get("subtitleInfos") or []:
            if sub.get("Url"):
                subs.setdefault(str(sub.get("LanguageCodeName") or "und"), []).append(
                    {"ext": str(sub.get("Format") or "webvtt").lower(), "url": sub["Url"]})
        data = VideoData(
            page_url=final_url, site=site, title=str(item.get("desc") or "").strip(),
            uploader=str(author.get("nickname") or uid), handle=uid,
            uploader_url=f"https://www.tiktok.com/@{uid}" if uid else "",
            duration=int(video.get("duration") or 0),
            likes=_int_or_none(stats.get("diggCount")), comments=_int_or_none(stats.get("commentCount")),
            shares=_int_or_none(stats.get("shareCount")), views=_int_or_none(stats.get("playCount")),
            upload_date=_ymd(item.get("createTime")), resolution=f"{w}×{h}" if w and h else "",
            thumbnail=str(video.get("originCover") or video.get("cover") or ""), subs=subs,
        )
        if data.duration and data.duration > VIDEO_MAX_DURATION:
            data.note = f"الفيديو طويل ({data.duration // 60} دقيقة)، فمترفعش هنا."
            return data
        urls, oversize = _tiktok_candidates(item, max_bytes)
        dl_headers = {"User-Agent": _BROWSER_UA, "Referer": "https://www.tiktok.com/", "Range": "bytes=0-"}
        dest = os.path.join(workdir, "video.mp4")
        last: Exception | None = None
        for u in urls:
            try:
                data.file_size = await _http_download(session, u, dest, max_bytes, dl_headers)
                await _ensure_playable(dest, max_bytes)
                data.file_size = os.path.getsize(dest)
                data.file_path = dest
                return data
            except _TooBig:
                oversize = True
            except Exception as e:   # لينك منتهي/403: نجرّب اللي بعده
                last = e
        if oversize:
            data.note = f"الفيديو أكبر من حد الرفع ({max_bytes // (1024 * 1024)}MB)."
            return data
        raise RuntimeError(f"مقدرتش أنزّل الفيديو ({last})")


async def tiktok_tikwm(url: str, site: Site, workdir: str, max_bytes: int) -> VideoData:
    """احتياطي: API tikwm.com المجاني (خدمة خارجية، ليها حد طلبات)."""
    headers = {"User-Agent": _BROWSER_UA}
    async with aiohttp.ClientSession() as session:
        async with session.get(TIKWM_API, params={"url": url, "hd": "0"}, headers=headers,
                               timeout=aiohttp.ClientTimeout(total=12)) as r:
            payload = await r.json(content_type=None)
        if payload.get("code") != 0 or not payload.get("data"):
            raise RuntimeError(str(payload.get("msg") or "tikwm error")[:100])
        j = payload["data"]
        au = j.get("author") or {}
        uid = str(au.get("unique_id") or "")
        data = VideoData(
            page_url=url.split("?", 1)[0], site=site, title=str(j.get("title") or "").strip(),
            uploader=str(au.get("nickname") or uid), handle=uid,
            uploader_url=f"https://www.tiktok.com/@{uid}" if uid else "",
            duration=int(j.get("duration") or 0),
            likes=_int_or_none(j.get("digg_count")), comments=_int_or_none(j.get("comment_count")),
            shares=_int_or_none(j.get("share_count")), views=_int_or_none(j.get("play_count")),
            upload_date=_ymd(j.get("create_time")), thumbnail=str(j.get("origin_cover") or j.get("cover") or ""),
        )
        if data.duration and data.duration > VIDEO_MAX_DURATION:
            data.note = f"الفيديو طويل ({data.duration // 60} دقيقة)، فمترفعش هنا."
            return data
        play = str(j.get("play") or "")
        play = urljoin(TIKWM_API, play)   # tikwm أحيانًا بيرجّع لينك نسبي (/video/media/...)
        if not play:
            raise RuntimeError("tikwm مرجّعش لينك فيديو")
        dest = os.path.join(workdir, "video.mp4")
        try:
            data.file_size = await _http_download(session, play, dest, max_bytes, {"User-Agent": _BROWSER_UA})
            await _ensure_playable(dest, max_bytes)
            data.file_size = os.path.getsize(dest)
            data.file_path = dest
        except _TooBig:
            data.note = f"الفيديو أكبر من حد الرفع ({max_bytes // (1024 * 1024)}MB)."
    return data



# ═════════════════════════════ النص (الترجمة / التفريغ) ═════════════════════════════
_TAG_RE = re.compile(r"<[^>]+>")
_TIME_RE = re.compile(r"\d{1,2}:\d{2}[:.,]\d{2,3}\s*-->")


def parse_subtitle(raw: str) -> str:
    """بيحوّل ملف ترجمة (WebVTT / SRT / json3) لنص عادي من غير توقيتات أو تكرار."""
    raw = raw.strip()
    if not raw:
        return ""
    lines: list[str] = []
    if raw.startswith("{"):
        try:
            for ev in json.loads(raw).get("events", []):
                seg = "".join(s.get("utf8", "") for s in ev.get("segs", []) or []).strip()
                if seg:
                    lines.append(seg)
        except (ValueError, AttributeError):
            return ""
    else:
        for line in raw.splitlines():
            line = line.strip()
            if (not line or line.startswith(("WEBVTT", "NOTE", "Kind:", "Language:", "STYLE"))
                    or line.isdigit() or _TIME_RE.search(line)):
                continue
            line = _TAG_RE.sub("", line).strip()
            if line:
                lines.append(line)
    out: list[str] = []
    for line in lines:
        line = re.sub(r"\s+", " ", line)
        if not out or out[-1] != line:   # الترجمة التلقائية بتكرر السطر
            out.append(line)
    return "\n".join(out).strip()


def _pick_sub(subs: dict[str, list[dict[str, Any]]]) -> str | None:
    """بيختار لينك ملف الترجمة: عربي ثم إنجليزي ثم أي لغة؛ وبيفضّل json3 ثم vtt."""
    if not subs:
        return None
    langs = list(subs)
    order = [l for pref in ("ar", "en") for l in langs if l.lower().startswith(pref)] + langs
    for lang in order:
        formats = [f for f in subs.get(lang) or [] if f.get("url")]
        if not formats:
            continue
        for ext in ("json3", "vtt", "webvtt", "srt"):
            for f in formats:
                if f.get("ext") == ext:
                    return str(f["url"])
        return str(formats[0]["url"])
    return None


# ═════════════════════════════ الأزرار ═════════════════════════════
def _fmt_duration(sec: int) -> str:
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _fmt_date(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 and d.isdigit() else ""


HAS_V2 = all(hasattr(discord.ui, n) for n in ("LayoutView", "Container", "TextDisplay", "MediaGallery", "Separator", "ActionRow"))


class _VideoActions:
    """منطق الأزرار المشترك بين الكارت الجديد (Components V2) والـ View القديم."""

    cog: "VideoEmbed"
    data: VideoData
    message: discord.Message | None

    def _setup(self, cog: "VideoEmbed", data: VideoData) -> None:
        self.cog, self.data, self.message = cog, data, None
        self._lock = asyncio.Lock()

    def _buttons(self) -> list[discord.ui.Button]:
        d = self.data
        link = discord.ui.Button(label=f"افتح في {d.site.name}", url=d.page_url, emoji="🔗")
        info = discord.ui.Button(label="معلومات", emoji="ℹ️", style=discord.ButtonStyle.secondary)
        info.callback = self._info   # type: ignore[method-assign]
        tr = discord.ui.Button(label="النص", emoji="📝", style=discord.ButtonStyle.secondary)
        tr.callback = self._transcript   # type: ignore[method-assign]
        return [link, info, tr]

    async def _disable_and_edit(self) -> None:
        if self.message is None:
            return
        for item in self.walk_children():   # type: ignore[attr-defined]
            if isinstance(item, discord.ui.Button) and item.url is None:
                item.disabled = True
        try:
            await self.message.edit(view=self)   # type: ignore[arg-type]
        except discord.HTTPException:
            pass

    async def _info(self, interaction: discord.Interaction) -> None:
        d = self.data
        rows = [
            ("المنصة", f"{d.site.emoji} {d.site.name}"),
            ("صاحب الفيديو", f"{d.uploader}" + (f" (@{d.handle})" if d.handle else "")),
            ("المدة", _fmt_duration(d.duration) if d.duration else ""),
            ("تاريخ النشر", _fmt_date(d.upload_date)),
            ("الجودة", d.resolution),
            ("حجم الملف", f"{d.file_size / (1024 * 1024):.1f}MB" if d.file_size else ""),
            ("المشاهدات", f"{d.views:,}" if d.views is not None else ""),
            ("الإعجابات", f"{d.likes:,}" if d.likes is not None else ""),
            ("التعليقات", f"{d.comments:,}" if d.comments is not None else ""),
            ("المشاركات", f"{d.shares:,}" if d.shares is not None else ""),
        ]
        text = "\n".join(f"**{k}:** {v}" for k, v in rows if v) or "مفيش معلومات إضافية."
        await interaction.response.send_message(embed=make_embed("ℹ️ معلومات الفيديو", text, d.site.color), ephemeral=True)

    async def _transcript(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self._lock:
            if self.data.transcript is None:
                self.data.transcript = await self.cog.get_transcript(self.data)
        text = self.data.transcript
        if not text:
            await interaction.followup.send("📝 معرفتش أطلّع نص للفيديو ده (مفيش ترجمة، أو مفيش كلام، أو التفريغ مش متفعّل).", ephemeral=True)
            return
        if len(text) <= 3800:
            await interaction.followup.send(embed=make_embed("📝 النص", text, self.data.site.color), ephemeral=True)
        else:
            import io
            await interaction.followup.send(
                "📝 النص طويل، ده في ملف:", file=discord.File(io.BytesIO(text.encode("utf-8")), filename="transcript.txt"), ephemeral=True
            )


class VideoView(_VideoActions, discord.ui.View):
    """احتياطي لو نسخة discord.py قديمة (من غير Components V2): أزرار تحت الإيمبد."""

    def __init__(self, cog: "VideoEmbed", data: VideoData) -> None:
        discord.ui.View.__init__(self, timeout=VIDEO_VIEW_TIMEOUT)
        self._setup(cog, data)
        for b in self._buttons():
            self.add_item(b)

    async def on_timeout(self) -> None:
        await self._disable_and_edit()


def _quote(text: str) -> str:
    return "\n".join("> " + line if line.strip() else ">" for line in text.splitlines())


def _card_header(d: VideoData) -> str:
    name = d.uploader or d.site.name
    if d.handle:
        name += f" (@{d.handle})"
    name = discord.utils.escape_markdown(name)
    title = f"[{name}]({d.uploader_url})" if d.uploader_url.startswith("http") else name
    meta = [f"{d.site.emoji} {d.site.name}"]
    if d.duration:
        meta.append(f"⏱ {_fmt_duration(d.duration)}")
    if _fmt_date(d.upload_date):
        meta.append(f"📅 {_fmt_date(d.upload_date)}")
    return f"### {title}\n-# " + "  •  ".join(meta)


def _card_stats(d: VideoData) -> str:
    stats = [f"{e} **{compact_number(v)}**" for e, v in (("❤️", d.likes), ("💬", d.comments), ("🔁", d.shares), ("👁️", d.views)) if v is not None]
    return "   ".join(stats)


if HAS_V2:
    class VideoCard(_VideoActions, discord.ui.LayoutView):
        """كارت احترافي (Components V2): الهيدر + الكابشن + بلاير الفيديو جوّه الكارت + الإحصائيات + الأزرار."""

        def __init__(self, cog: "VideoEmbed", data: VideoData, media: str | None) -> None:
            discord.ui.LayoutView.__init__(self, timeout=VIDEO_VIEW_TIMEOUT)
            self._setup(cog, data)
            ui = discord.ui
            box = ui.Container(accent_colour=data.site.color or VIDEO_DEFAULT_COLOR)
            box.add_item(ui.TextDisplay(_card_header(data)))
            caption = data.title
            if len(caption) > VIDEO_CAPTION_CHARS:
                caption = caption[: VIDEO_CAPTION_CHARS - 1].rstrip() + "…"
            if caption:
                box.add_item(ui.TextDisplay(_quote(caption)))
            if media:
                box.add_item(ui.MediaGallery(discord.MediaGalleryItem(media)))
            stats = _card_stats(data)
            if stats:
                box.add_item(ui.TextDisplay(stats))
            if data.note:
                box.add_item(ui.TextDisplay(f"-# ℹ️ {data.note[:300]}"))
            box.add_item(ui.Separator(spacing=discord.SeparatorSpacing.small))
            row = ui.ActionRow()
            for b in self._buttons():
                row.add_item(b)
            box.add_item(row)
            self.add_item(box)

        async def on_timeout(self) -> None:
            await self._disable_and_edit()


# ═════════════════════════════ الكوج ═════════════════════════════
class VideoEmbed(commands.Cog):
    """بيرد على أي لينك فيديو من المنصات المدعومة بكارت + الفيديو نفسه."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.disabled_guilds: set[int] = set()
        self._sem = asyncio.Semaphore(VIDEO_PARALLEL)
        self._last: dict[int, float] = {}
        self._last_toggle: dict[int, float] = {}
        self._inflight: set[tuple[int, str]] = set()
        self._http: aiohttp.ClientSession | None = None

    async def cog_load(self) -> None:
        rows = await self.db.fetchall("SELECT name FROM meta_flags WHERE name LIKE 'video_embed_off:%'")
        self.disabled_guilds = {int(r["name"].split(":", 1)[1]) for r in rows}
        if not _FFMPEG:
            log.info("ffmpeg مش متثبت: الفيديوهات هتتحمّل بأقل جودة جاهزة (ثبّت ffmpeg لجودة أحسن وضغط تلقائي)")

    async def cog_unload(self) -> None:
        if self._http is not None:
            await self._http.close()

    # ───── إدارة (من /admin video_embed ومن الاختصارات) ─────
    async def set_enabled(self, guild_id: int, enabled: bool) -> None:
        if enabled:
            self.disabled_guilds.discard(guild_id)
            await self.db.execute("DELETE FROM meta_flags WHERE name=?", (_OFF_FLAG.format(guild_id),))
        else:
            self.disabled_guilds.add(guild_id)
            await self.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES (?)", (_OFF_FLAG.format(guild_id),))

    @staticmethod
    def _can_toggle(member: discord.Member) -> bool:
        p = member.guild_permissions
        return member.id in BOT_OWNER_IDS or p.administrator or p.manage_guild

    def _toggle_embed(self, enabled: bool, member: discord.Member) -> discord.Embed:
        if enabled:
            embed = make_embed(
                "✅ تضمين الفيديوهات اشتغل",
                "أي لينك فيديو (تيك توك، إنستجرام، X، فيسبوك، ريديت، شورتس...) هيتحوّل لكارت فيه الفيديو والإحصائيات.\n"
                f"للإيقاف اكتب `{VIDEO_OFF_CMDS[0]}` أو **{VIDEO_OFF_CMDS[1]}**.",
                EMBED_OK,
            )
        else:
            embed = make_embed(
                "⏸️ تضمين الفيديوهات اتقفل",
                "مش هرد على لينكات الفيديو في السيرفر لحد ما تشغّلني تاني.\n"
                f"للتشغيل اكتب `{VIDEO_ON_CMDS[0]}` أو **{VIDEO_ON_CMDS[1]}**.",
                EMBED_ERR,
            )
        embed.set_footer(text=f"بواسطة {member.display_name}", icon_url=member.display_avatar.url)
        embed.set_image(url=f"attachment://{'video_on' if enabled else 'video_off'}.gif")
        return embed

    async def announce_toggle(self, message: discord.Message, enabled: bool) -> None:
        """بيبعت إيمبد التشغيل/الإيقاف ومعاه الـ GIF."""
        assert isinstance(message.author, discord.Member)
        embed = self._toggle_embed(enabled, message.author)
        name = "video_on" if enabled else "video_off"
        path = ROOT_DIR / (VIDEO_ON_GIF if enabled else VIDEO_OFF_GIF)
        perms = message.channel.permissions_for(message.guild.me)   # type: ignore[union-attr]
        try:
            if path.is_file() and perms.attach_files:
                await message.reply(embed=embed, file=discord.File(path, filename=f"{name}.gif"), mention_author=False)
            else:
                embed.set_image(url=None)
                await message.reply(embed=embed, mention_author=False)
        except discord.HTTPException:
            log.warning("Couldn't send video toggle embed")

    async def _toggle_shortcut(self, message: discord.Message, enabled: bool) -> None:
        assert isinstance(message.author, discord.Member) and message.guild is not None
        if not self._can_toggle(message.author):
            await message.reply("الأمر ده للأدمن (أو Manage Server) بس 🏺", mention_author=False, delete_after=8)
            return
        if self._cooling_toggle(message.author.id):
            return
        if enabled != (message.guild.id in self.disabled_guilds):   # الحالة هي هي أصلًا
            await message.reply("تضمين الفيديوهات شغّال أصلًا ✅" if enabled else "تضمين الفيديوهات واقف أصلًا ⏸️",
                                mention_author=False, delete_after=8)
            return
        await self.set_enabled(message.guild.id, enabled)
        log.info("Video embed %s in guild %s by %s", "ON" if enabled else "OFF", message.guild.id, message.author.id)
        await self.announce_toggle(message, enabled)

    def _cooling_toggle(self, user_id: int) -> bool:
        now = time.monotonic()
        if now - self._last_toggle.get(user_id, float("-inf")) < 4:
            return True
        self._last_toggle[user_id] = now
        return False

    # ───── الاستماع للرسايل ─────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        # اختصارات التشغيل/الإيقاف (شغّالة حتى لو الميزة نفسها متقفلة في السيرفر)
        if message.content and len(message.content) <= 40:
            cmd = _norm_cmd(message.content)
            if cmd in _ON_SET or cmd in _OFF_SET:
                if VIDEO_EMBED_ENABLED:
                    await self._toggle_shortcut(message, cmd in _ON_SET)
                return
        if not VIDEO_EMBED_ENABLED or message.guild.id in self.disabled_guilds:
            return
        links = find_video_links(message.content)
        if not links:
            return
        me = message.guild.me
        perms = message.channel.permissions_for(me)   # type: ignore[union-attr]
        if not perms.send_messages or not (HAS_V2 or perms.embed_links):
            return
        now = time.monotonic()
        if now - self._last.get(message.author.id, float("-inf")) < VIDEO_USER_COOLDOWN:
            return
        self._last[message.author.id] = now
        if len(self._last) > 500:
            self._last = {k: v for k, v in self._last.items() if now - v < 60}

        suppressed = False
        for url, site in links:
            key = (message.channel.id, url)
            if key in self._inflight:
                continue
            self._inflight.add(key)
            waiting = perms.add_reactions
            if waiting:
                try:
                    await message.add_reaction("⏳")
                except discord.HTTPException:
                    waiting = False
            try:
                async with self._sem:
                    async with message.channel.typing():
                        ok = await self._handle(message, url, site, perms.attach_files)
                if not ok and perms.add_reactions:   # فشل: علامة ❌ بدل ما البوت يسكت
                    try:
                        await message.add_reaction("❌")
                    except discord.HTTPException:
                        pass
                if ok and not suppressed and VIDEO_SUPPRESS_ORIGINAL and perms.manage_messages:
                    suppressed = True
                    try:
                        await message.edit(suppress=True)
                    except discord.HTTPException:
                        pass
            except Exception:
                log.exception("video embed failed for %s", url)
            finally:
                self._inflight.discard(key)
                if waiting:
                    try:
                        await message.remove_reaction("⏳", me)
                    except discord.HTTPException:
                        pass

    async def _fetch(self, url: str, site: Site, workdir: str, max_bytes: int, trace: list[str]) -> VideoData:
        """بيجرّب المسارات بالترتيب: (تيك توك: قراءة مباشرة ← tikwm) ثم yt-dlp. كل مسار ليه مهلة قصيرة وبنسجّل وقته ونتيجته في trace."""
        host = (urlparse(url).hostname or "").lower()
        if host == "tiktok.com" or host.endswith(".tiktok.com"):
            fast = []
            if VIDEO_TIKTOK_NATIVE:
                fast.append(("direct", tiktok_native))
            if VIDEO_TIKWM:
                fast.append(("tikwm", tiktok_tikwm))
            for name, fn in fast:
                t = time.monotonic()
                try:
                    data = await asyncio.wait_for(fn(url, site, workdir, max_bytes), VIDEO_FAST_TIMEOUT)
                    trace.append(f"{name}: ✅ {time.monotonic() - t:.1f}s")
                    return data
                except Exception as e:
                    trace.append(f"{name}: ❌ {time.monotonic() - t:.1f}s {type(e).__name__} {str(e)[:120]}")
        t = time.monotonic()
        try:
            data = await asyncio.wait_for(asyncio.to_thread(_fetch_sync, url, site, workdir, max_bytes), VIDEO_TIMEOUT)
            trace.append(f"yt-dlp: ✅ {time.monotonic() - t:.1f}s")
            return data
        except Exception as e:
            trace.append(f"yt-dlp: ❌ {time.monotonic() - t:.1f}s {type(e).__name__} {str(e)[:160]}")
            raise

    async def diagnose(self, url: str, guild: discord.Guild) -> str:
        """للتشخيص (/admin video_test): بيجرّب اللينك ويقول كل مسار خد كام ثانية ونجح ولا فشل."""
        site = match_site(url)
        if site is None:
            return "❌ اللينك ده مش من منصة مدعومة (أو مش لينك فيديو)."
        max_bytes = int(max(VIDEO_MAX_MB * 1024 * 1024, getattr(guild, "filesize_limit", 0) or 0) * 0.97)
        workdir = await asyncio.to_thread(tempfile.mkdtemp, prefix="pharaohs_video_")
        trace: list[str] = []
        t0 = time.monotonic()
        try:
            try:
                data = await self._fetch(url, site, workdir, max_bytes, trace)
                result = (f"✅ نجح في {time.monotonic() - t0:.1f}s\n"
                          f"صاحب الفيديو: {data.uploader or '-'} | المدة: {data.duration}s | "
                          f"الملف: {data.file_size / 1048576:.1f}MB" + (f"\nملاحظة: {data.note}" if data.note else ""))
                if data.file_path:
                    result += (f"\nالكودك: {_probe_codec(data.file_path)} | ملف فيديو صالح: "
                               f"{'نعم' if _is_video_file(data.file_path) else 'لأ (تالف)'}")
            except Exception as e:
                result = f"❌ فشل بعد {time.monotonic() - t0:.1f}s: {type(e).__name__}"
            return result + "\n\n" + "\n".join(trace) + f"\n\nffmpeg: {'موجود' if _FFMPEG else 'مش موجود'}"
        finally:
            await asyncio.to_thread(shutil.rmtree, workdir, True)

    async def _handle(self, message: discord.Message, url: str, site: Site, can_attach: bool) -> bool:
        guild = message.guild
        assert guild is not None
        max_bytes = max(VIDEO_MAX_MB * 1024 * 1024, getattr(guild, "filesize_limit", 0) or 0)
        max_bytes = int(max_bytes * 0.97)   # هامش أمان لحجم الرسالة
        workdir = await asyncio.to_thread(tempfile.mkdtemp, prefix="pharaohs_video_")
        try:
            trace: list[str] = []
            try:
                data = await self._fetch(url, site, workdir, max_bytes, trace)
            except Exception:   # فيديو خاص / محذوف / محتاج تسجيل دخول / IP محظور / منصة اتغيّرت
                log.warning("video embed: couldn't fetch %s | %s", url, " | ".join(trace))
                return False
            log.info("video embed ok %s | %s", site.name, " | ".join(trace))

            file = None
            if data.file_path and can_attach:
                ext = os.path.splitext(data.file_path)[1] or ".mp4"
                file = discord.File(data.file_path, filename=f"video{ext}")
            elif data.file_path and not can_attach:
                data.note = "مفيش عندي صلاحية Attach Files عشان أرفع الفيديو."
            sent, view = await self._send_card(message, data, file)
            view.message = sent
            return True
        finally:
            await asyncio.to_thread(shutil.rmtree, workdir, True)

    async def _thumb_file(self, data: VideoData) -> discord.File | None:
        """بننزّل الصورة المصغّرة ونرفعها كمرفق بدل ما نحط لينكها: لينكات تيك توك وغيره بتتحجب أو بتنتهي فتظهر «Image failed to load»."""
        if not data.thumbnail:
            return None
        try:
            session = await self._session()
            async with session.get(data.thumbnail, headers={"User-Agent": _BROWSER_UA, "Referer": data.page_url or "https://www.tiktok.com/"},
                                   timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status != 200 or not (r.headers.get("Content-Type", "").startswith("image/")):
                    return None
                raw = await r.content.read(4 * 1024 * 1024 + 1)
        except Exception:
            return None
        if not raw or len(raw) > 4 * 1024 * 1024:
            return None
        ext = "png" if raw[:4] == b"\x89PNG" else ("webp" if raw[8:12] == b"WEBP" else "jpg")
        return discord.File(io.BytesIO(raw), filename=f"thumb.{ext}")

    async def _send_card(self, message: discord.Message, data: VideoData, file: discord.File | None) -> tuple[discord.Message, Any]:
        """بيبعت الكارت: Components V2 لو متاح (الفيديو جوّه الكارت)، وإلا إيمبد + أزرار. لو رفع الفيديو اترفض بيبعت الكارت بصورة مصغّرة."""
        for attempt in (0, 1):
            # المحاولة الأولى: الفيديو، ومن غيره الصورة المصغّرة كمرفق. التانية (لو الرفع اترفض): كارت من غير أي ميديا
            use_file = (file or await self._thumb_file(data)) if attempt == 0 else None
            if HAS_V2:
                media = f"attachment://{use_file.filename}" if use_file else None
                view: Any = VideoCard(self, data, media)
                kwargs: dict[str, Any] = {"view": view, "mention_author": False}
            else:
                view = VideoView(self, data)
                embed = self._build_embed(data)
                if use_file is not None:
                    embed.set_image(url=f"attachment://{use_file.filename}")
                if data.note:
                    embed.add_field(name="ℹ️", value=data.note[:1000], inline=False)
                kwargs = {"embed": embed, "view": view, "mention_author": False}
            if use_file is not None:
                kwargs["file"] = use_file
            if not message.channel.permissions_for(message.guild.me).read_message_history:   # type: ignore[union-attr]
                kwargs["reference"] = None   # من غير صلاحية قراءة السجل مينفعش رد، فبنبعت رسالة عادية
            try:
                sent = await message.reply(**kwargs)
            except discord.HTTPException as e:
                if attempt == 1:
                    raise
                log.warning("video upload rejected (%s), sending card only", e)
                if file is not None:
                    data.note = data.note or "الفيديو كبير على ديسكورد، افتحه من الزرار."
                continue
            return sent, view
        raise RuntimeError("unreachable")

    @staticmethod
    def _build_embed(d: VideoData) -> discord.Embed:
        caption = d.title
        if len(caption) > VIDEO_CAPTION_CHARS:
            caption = caption[: VIDEO_CAPTION_CHARS - 1].rstrip() + "…"
        embed = discord.Embed(description=caption or None, color=d.site.color or VIDEO_DEFAULT_COLOR)
        name = d.uploader or d.site.name
        if d.handle:
            name += f" (@{d.handle})"
        embed.set_author(name=name[:256], url=d.uploader_url or None)
        stats = []
        for emoji, val in (("❤️", d.likes), ("💬", d.comments), ("🔁", d.shares), ("👁️", d.views)):
            if val is not None:
                stats.append(f"{emoji} **{compact_number(val)}**")
        if stats:
            embed.add_field(name="\u200b", value="   ".join(stats), inline=False)
        embed.set_footer(text=f"{d.site.emoji} {d.site.name}" + (f" • {_fmt_duration(d.duration)}" if d.duration else ""),
                         icon_url=_EMBED_ICON["url"])
        return embed

    # ───── النص ─────
    async def _session(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20), headers={"User-Agent": "Mozilla/5.0"})
        return self._http

    async def get_transcript(self, d: VideoData) -> str:
        """الترجمة الجاهزة من المنصة لو موجودة، وإلا تفريغ الصوت بالذكاء الاصطناعي (لو متفعّل)."""
        sub_url = _pick_sub(d.subs)
        if sub_url:
            try:
                async with (await self._session()).get(sub_url) as resp:
                    if resp.status == 200:
                        text = parse_subtitle(await resp.text())
                        if text:
                            return text
            except (aiohttp.ClientError, asyncio.TimeoutError):
                log.debug("subtitle fetch failed for %s", d.page_url)
        return await self._whisper(d)

    async def _whisper(self, d: VideoData) -> str:
        ai = self.bot.get_cog("AIChat")
        clients = getattr(ai, "clients", None) or []
        if not clients or (d.duration and d.duration > 900):
            return ""
        workdir = await asyncio.to_thread(tempfile.mkdtemp, prefix="pharaohs_audio_")
        try:
            try:
                path = await asyncio.wait_for(asyncio.to_thread(_download_audio_sync, d.page_url, workdir), VIDEO_TIMEOUT)
            except Exception as e:
                log.warning("audio download failed for %s (%s)", d.page_url, type(e).__name__)
                return ""
            if not path:
                return ""
            audio = await asyncio.to_thread(lambda: open(path, "rb").read())
            for client in clients:
                try:
                    resp = await client.audio.transcriptions.create(
                        model=VIDEO_TRANSCRIBE_MODEL, file=(os.path.basename(path), audio)
                    )
                    return (getattr(resp, "text", "") or "").strip()
                except Exception as e:   # المزوّد مبيدعمش التفريغ أو المفتاح وصل لحده: نجرّب اللي بعده
                    log.warning("transcription failed (%s: %s)", type(e).__name__, str(e)[:150])
            return ""
        finally:
            await asyncio.to_thread(shutil.rmtree, workdir, True)

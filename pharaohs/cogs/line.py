"""الخط: صورة فاصلة (PNG/JPG/GIF/WebP) بأبعاد محدّدة، بتتبعت بالاختصار النصي أو تلقائي بعد كل رسالة في رومات معيّنة.

مستقل تمامًا عن التذاكر، وليه تاب لوحده في اللوحتين (لوحة البوت + موقع Netlify):
  • الاختصار: اكتب الكلمة المحدّدة (الافتراضي «خط») والبوت يمسح رسالتك ويبعت الخط.
  • الرومات: أي رسالة تتبعت في روم متحدّد، البوت يبعت الخط بعدها على طول.
  • الأبعاد: العرض × الارتفاع بالبكسل. أي صورة بتتغيّر لنفس المقاس (والـ GIF بيفضل متحرّك).
  • من غير صورة مرفوعة: البوت يرسم خط سادة بلون الإعداد.

التفعيل: كوج Dashboard بيحمّل الملف ده تلقائي (مفيش داعي تضيفه في bot.py).
المسارات (للّوحتين):
  GET  /api/guild/{gid}/line            الإعدادات + الرومات + معلومات الصورة
  GET  /api/guild/{gid}/line/preview    الخط الفعلي (صورة)
  POST /api/guild/{gid}/line/{save|image|test}
  ونفس المسارات على /internal بتوقيع WEB_API_SECRET وصلاحية أدمن السيرفر (لموقع Netlify).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import discord
from discord.ext import commands

from pharaohs.logsetup import log

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

LINE_DIR = Path(os.getenv("DB_PATH", "pharaohs.db")).resolve().parent / "line_images"
IMG_MAX = 4 * 1024 * 1024          # أقصى حجم لملف الصورة المرفوعة
OUT_MAX = 8 * 1024 * 1024          # أقصى حجم للخط بعد تغيير المقاس (حد ديسكورد 10MB)
MAX_FRAMES = 300
MAX_PIXELS = 50_000_000            # إطارات × عرض × ارتفاع (حماية الرام)
MAX_SRC_PIXELS = 25_000_000
W_MIN, W_MAX, H_MIN, H_MAX = 50, 1600, 2, 400
MAX_ROOMS = 25
MAX_QUEUE = 5                      # أقصى خطوط منتظرة في نفس الروم (منع الزحمة وقت السبام)
MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")
DEFAULTS: dict[str, Any] = {"enabled": True, "trigger": "خط", "rooms": [], "staff_only": True, "delete_trigger": True,
                            "width": 468, "height": 60, "color": "#8B5CF6"}
_NONCES: dict[str, float] = {}     # حماية من إعادة إرسال نفس الطلب الموقّع من Netlify


class LineBad(Exception):
    """خطأ مفهوم للوحة: الكود بيرجع في {"error": code}."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code, self.status = code, status


# ═════════════════════════════ دوال مساعدة ═════════════════════════════
def sniff_image(b: bytes) -> str | None:
    """نوع الصورة من أول بايتات الملف: png/jpg/gif/webp أو None."""
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    return None


def _norm(text: str) -> str:
    """تطبيع الكلام للمقارنة: مسافات + حروف صغيرة + شيل التشكيل والتطويل."""
    t = re.sub(r"[\u064B-\u0652\u0640]", "", text or "")
    return " ".join(t.split()).casefold()


def _clean(raw: dict[str, Any]) -> dict[str, Any]:
    """يدمج إعدادات مخزّنة مع الافتراضي (للقراءة من الداتابيز، بدون رفض)."""
    out = dict(DEFAULTS)
    try:
        out["enabled"] = bool(raw.get("enabled", True))
        out["trigger"] = " ".join(str(raw.get("trigger", "") or "").split())[:30]
        out["rooms"] = [int(i) for i in dict.fromkeys(raw.get("rooms") or [])][:MAX_ROOMS]
        out["staff_only"] = bool(raw.get("staff_only", True))
        out["delete_trigger"] = bool(raw.get("delete_trigger", True))
        out["width"] = min(W_MAX, max(W_MIN, int(raw.get("width", DEFAULTS["width"]))))
        out["height"] = min(H_MAX, max(H_MIN, int(raw.get("height", DEFAULTS["height"]))))
        m = _HEX.match(str(raw.get("color") or ""))
        out["color"] = "#" + m.group(1).upper() if m else DEFAULTS["color"]
    except (TypeError, ValueError):
        return dict(DEFAULTS)
    return out


def _render_default(w: int, h: int, color: str) -> bytes:
    """خط سادة بلون الإعداد (بيتستخدم لو مفيش صورة مرفوعة). رسم بحجم x4 ثم تصغير للنعومة."""
    from PIL import Image, ImageDraw
    m = _HEX.match(color or "")
    rgb = tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if m else (139, 92, 246)
    k = 4
    im = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=(h * k) // 2, fill=(*rgb, 255))
    out = io.BytesIO()
    im.resize((w, h), Image.LANCZOS).save(out, "PNG", optimize=True)
    return out.getvalue()


def _process(raw: bytes, w: int, h: int) -> tuple[bytes, str]:
    """يغيّر الصورة لمقاس w×h بالظبط. الـ GIF/WebP المتحرك بيتحوّل GIF متحرك بنفس السرعة. بيرجع (bytes, ext)."""
    from PIL import Image, ImageSequence
    try:
        im = Image.open(io.BytesIO(raw))
        im.load() if not getattr(im, "is_animated", False) else im.seek(0)
    except Exception:   # noqa: BLE001
        raise LineBad("bad_image")
    if im.width * im.height > MAX_SRC_PIXELS:
        raise LineBad("too_heavy")
    frames_n = getattr(im, "n_frames", 1)
    animated = bool(getattr(im, "is_animated", False)) and frames_n > 1
    if animated:
        if frames_n > MAX_FRAMES or frames_n * w * h > MAX_PIXELS:
            raise LineBad("too_heavy")
        frames, durs = [], []
        for fr in ImageSequence.Iterator(im):
            durs.append(max(20, int(fr.info.get("duration") or im.info.get("duration") or 100)))
            frames.append(fr.convert("RGBA").resize((w, h), Image.LANCZOS))
        out = io.BytesIO()
        frames[0].save(out, "GIF", save_all=True, append_images=frames[1:], duration=durs,
                       loop=int(im.info.get("loop", 0) or 0), disposal=2, optimize=False)
        data, ext = out.getvalue(), "gif"
    else:
        out = io.BytesIO()
        im.convert("RGBA").resize((w, h), Image.LANCZOS).save(out, "PNG", optimize=True)
        data, ext = out.getvalue(), "png"
    if len(data) > OUT_MAX:
        raise LineBad("out_large")
    return data, ext


def _find(gid: int, part: str) -> Path | None:
    for ext in MIME:
        p = LINE_DIR / f"{gid}_{part}.{ext}"
        if p.exists():
            return p
    return None


def _wipe(gid: int, part: str) -> None:
    for ext in MIME:
        try:
            (LINE_DIR / f"{gid}_{part}.{ext}").unlink()
        except FileNotFoundError:
            pass


def _store(gid: int, orig: bytes | None, orig_ext: str, line: bytes, line_ext: str) -> None:
    LINE_DIR.mkdir(parents=True, exist_ok=True)
    if orig is not None:
        _wipe(gid, "orig")
        (LINE_DIR / f"{gid}_orig.{orig_ext}").write_bytes(orig)
    _wipe(gid, "line")
    (LINE_DIR / f"{gid}_line.{line_ext}").write_bytes(line)


def _info(gid: int) -> dict[str, Any]:
    """معلومات الصورة المرفوعة للوحة (من غير ما نحمّلها كلها)."""
    p, o = _find(gid, "line"), _find(gid, "orig")
    if p is None:
        return {"has_upload": False}
    out: dict[str, Any] = {"has_upload": True, "ext": p.suffix[1:], "bytes": p.stat().st_size,
                           "orig_bytes": o.stat().st_size if o else None}
    try:
        from PIL import Image
        with Image.open(p) as im:
            out.update(w=im.width, h=im.height, animated=bool(getattr(im, "is_animated", False)), frames=getattr(im, "n_frames", 1))
    except Exception:   # noqa: BLE001
        pass
    return out


# ═════════════════════════════ الكوج ═════════════════════════════
class Line(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.cfg: dict[int, dict[str, Any]] = {}
        self._img: dict[int, tuple[bytes, str]] = {}
        self._ver: dict[int, int] = {}
        self._glocks: dict[int, asyncio.Lock] = {}
        self._chan_locks: dict[int, asyncio.Lock] = {}
        self._waiting: dict[int, int] = {}
        self._last_trigger: dict[int, float] = {}

    async def cog_load(self) -> None:
        await self.db.execute("CREATE TABLE IF NOT EXISTS line_cfg (guild_id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        for r in await self.db.fetchall("SELECT guild_id, data FROM line_cfg"):
            try:
                self.cfg[int(r["guild_id"])] = _clean(json.loads(r["data"]))
            except Exception:   # noqa: BLE001
                log.warning("Line: إعدادات تالفة لسيرفر %s، اتجاهلت", r["guild_id"])

    # ───── الخط نفسه ─────
    def _glock(self, gid: int) -> asyncio.Lock:
        return self._glocks.setdefault(gid, asyncio.Lock())

    def _bump(self, gid: int) -> None:
        self._img.pop(gid, None)
        self._ver[gid] = time.time_ns()

    async def line_bytes(self, gid: int) -> tuple[bytes, str]:
        """الخط الجاهز للإرسال: الصورة المعالجة، أو خط سادة بلون الإعداد."""
        hit = self._img.get(gid)
        if hit:
            return hit
        cfg = self.cfg.get(gid) or DEFAULTS

        def _load() -> tuple[bytes, str]:
            p = _find(gid, "line")
            if p is not None:
                return p.read_bytes(), p.suffix[1:]
            return _render_default(cfg["width"], cfg["height"], cfg["color"]), "png"
        res = await asyncio.to_thread(_load)
        self._img[gid] = res
        return res

    async def send_line(self, channel: discord.abc.Messageable) -> bool:
        guild = getattr(channel, "guild", None)
        if guild is None:
            return False
        perms = channel.permissions_for(guild.me)   # type: ignore[attr-defined]
        if not (perms.send_messages and perms.attach_files):
            return False
        data, ext = await self.line_bytes(guild.id)
        try:
            await channel.send(file=discord.File(io.BytesIO(data), filename=f"line.{ext}"))
            return True
        except discord.HTTPException as e:
            log.debug("Line: فشل إرسال الخط في %s: %s", getattr(channel, "id", "?"), e)
            return False

    async def _send_queued(self, channel: Any) -> None:
        """إرسال مرتّب لكل روم، ومع حد للطابور عشان وقت السبام ميتراكمش."""
        cid = channel.id
        if self._waiting.get(cid, 0) >= MAX_QUEUE:
            return
        self._waiting[cid] = self._waiting.get(cid, 0) + 1
        try:
            async with self._chan_locks.setdefault(cid, asyncio.Lock()):
                await self.send_line(channel)
        finally:
            self._waiting[cid] -= 1

    @staticmethod
    def _is_staff(member: discord.abc.User) -> bool:
        p = getattr(member, "guild_permissions", None)
        if p and (p.administrator or p.manage_guild or p.manage_messages):
            return True
        try:
            from pharaohs.utils.permissions import is_power_admin
            return bool(is_power_admin(member))   # type: ignore[arg-type]
        except Exception:   # noqa: BLE001
            return False

    # ───── الرسايل ─────
    @commands.Cog.listener()
    async def on_message(self, m: discord.Message) -> None:
        if m.guild is None or m.author.bot or m.webhook_id:
            return
        if m.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        cfg = self.cfg.get(m.guild.id)
        if not cfg or not cfg["enabled"]:
            return
        ch = m.channel
        # 1) الاختصار النصي: الرسالة كلها = الكلمة → نمسحها ونبعت الخط
        trig = cfg["trigger"]
        if trig and m.content and _norm(m.content) == _norm(trig) and (not cfg["staff_only"] or self._is_staff(m.author)):
            now = time.monotonic()
            if now - self._last_trigger.get(ch.id, 0.0) < 1.5:
                return
            self._last_trigger[ch.id] = now
            if cfg["delete_trigger"] and m.channel.permissions_for(m.guild.me).manage_messages:   # type: ignore[union-attr]
                try:
                    await m.delete()
                except discord.HTTPException:
                    pass
            await self._send_queued(ch)
            return
        # 2) رومات الخط التلقائي: أي رسالة → الخط بعدها
        if ch.id in cfg["rooms"]:
            await self._send_queued(ch)

    # ───── واجهة اللوحة ─────
    def _view_cfg(self, gid: int) -> dict[str, Any]:
        return dict(self.cfg.get(gid) or DEFAULTS)

    async def web_view(self, guild: discord.Guild) -> dict[str, Any]:
        gid = guild.id
        info = await asyncio.to_thread(_info, gid)
        return {"available": True, "configured": gid in self.cfg, "config": self._view_cfg(gid) | {"rooms": [str(i) for i in self._view_cfg(gid)["rooms"]]},
                "image": info, "imgv": self._ver.setdefault(gid, time.time_ns()),
                "channels": [{"id": str(c.id), "name": c.name, "type": "text"} for c in sorted(guild.text_channels, key=lambda c: c.position)],
                "limits": {"w": [W_MIN, W_MAX], "h": [H_MIN, H_MAX], "rooms": MAX_ROOMS, "img_mb": IMG_MAX // 1048576}}

    def _validate(self, guild: discord.Guild, raw: Any) -> dict[str, Any]:
        if not isinstance(raw, dict):
            raise LineBad("invalid")
        trigger = " ".join(str(raw.get("trigger") or "").split())
        if len(trigger) > 30:
            raise LineBad("trigger_long")
        ids = []
        for i in raw.get("rooms") or []:
            try:
                ids.append(int(i))
            except (TypeError, ValueError):
                raise LineBad("channel")
        ids = list(dict.fromkeys(ids))
        if len(ids) > MAX_ROOMS:
            raise LineBad("limit")
        if any(i not in {c.id for c in guild.text_channels} for i in ids):
            raise LineBad("channel")
        try:
            w, h = int(raw.get("width")), int(raw.get("height"))
        except (TypeError, ValueError):
            raise LineBad("size")
        if not (W_MIN <= w <= W_MAX and H_MIN <= h <= H_MAX):
            raise LineBad("size")
        m = _HEX.match(str(raw.get("color") or ""))
        if not m:
            raise LineBad("color")
        return {"enabled": bool(raw.get("enabled")), "trigger": trigger, "rooms": ids, "staff_only": bool(raw.get("staff_only")),
                "delete_trigger": bool(raw.get("delete_trigger")), "width": w, "height": h, "color": "#" + m.group(1).upper()}

    async def web_save(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        gid = guild.id
        new = self._validate(guild, body.get("settings"))
        async with self._glock(gid):
            old = self._view_cfg(gid)
            if (new["width"], new["height"]) != (old["width"], old["height"]):
                orig = await asyncio.to_thread(_find, gid, "orig")
                if orig is not None:   # نعيد تغيير المقاس من الأصلية (مش من المصغّرة) عشان الجودة متقلّش
                    def _redo() -> None:
                        data, ext = _process(orig.read_bytes(), new["width"], new["height"])
                        _store(gid, None, "", data, ext)
                    await asyncio.to_thread(_redo)
            await self.db.execute("INSERT OR REPLACE INTO line_cfg (guild_id, data) VALUES (?,?)", (gid, json.dumps(new, ensure_ascii=False)))
            self.cfg[gid] = new
            self._bump(gid)
        log.info("Line: guild %s saved (enabled=%s rooms=%d %dx%d)", gid, new["enabled"], len(new["rooms"]), new["width"], new["height"])
        return {**await self.web_view(guild), "message": "اتحفظ الخط"}

    async def web_image(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        gid, op = guild.id, str(body.get("op") or "")
        async with self._glock(gid):
            if op == "set":
                try:
                    raw = base64.b64decode(str(body.get("data") or ""), validate=False)
                except Exception:   # noqa: BLE001
                    raise LineBad("invalid")
                if not raw:
                    raise LineBad("invalid")
                if len(raw) > IMG_MAX:
                    raise LineBad("too_large", 413)
                ext = sniff_image(raw)
                if ext is None:
                    raise LineBad("bad_image")
                cfg = self._view_cfg(gid)

                def _do() -> None:
                    data, out_ext = _process(raw, cfg["width"], cfg["height"])   # لو فشل، القديمة تفضل زي ما هي
                    _store(gid, raw, ext, data, out_ext)
                await asyncio.to_thread(_do)
                msg = "اتحفظ الخط"
            elif op == "remove":
                await asyncio.to_thread(lambda: (_wipe(gid, "orig"), _wipe(gid, "line")))
                msg = "اتشالت الصورة (هيرجع الخط السادة)"
            else:
                raise LineBad("invalid")
            self._bump(gid)
        return {**await self.web_view(guild), "message": msg}

    async def web_test(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        try:
            ch = guild.get_channel(int(body.get("channel")))
        except (TypeError, ValueError):
            raise LineBad("channel")
        if not isinstance(ch, discord.TextChannel):
            raise LineBad("channel")
        perms = ch.permissions_for(guild.me)
        if not (perms.send_messages and perms.attach_files):
            raise LineBad("no_perm", 403)
        if not await self.send_line(ch):
            raise LineBad("unavailable", 502)
        return {"message": "اتبعت الخط في #" + ch.name}


# ═════════════════════════════ ربط المسارات ═════════════════════════════
def _json_err(code: str, status: int):
    from aiohttp import web
    return web.json_response({"error": code}, status=status)


async def _internal_guard(request, bot) -> None:
    """موقع Netlify: توقيع HMAC بـ WEB_API_SECRET (نفس طريقة api.mjs) + المستخدم أدمن أو معاه Manage Server في السيرفر."""
    from aiohttp import web
    secret = os.getenv("WEB_API_SECRET", "")
    if len(secret) < 32:
        raise web.HTTPServiceUnavailable(text='{"error": "bot_disabled"}', content_type="application/json")
    hd = request.headers
    uid, ts, nonce, sig = hd.get("X-User-Id", ""), hd.get("X-Timestamp", ""), hd.get("X-Nonce", ""), hd.get("X-Signature", "")
    unauth = web.HTTPUnauthorized(text='{"error": "auth"}', content_type="application/json")
    if not (uid.isdigit() and ts.isdigit() and nonce and sig) or abs(time.time() - int(ts)) > 120:
        raise unauth
    body = await request.text() if request.method == "POST" else ""
    want = hmac.new(secret.encode(), f"{ts}\n{nonce}\n{request.method}\n{request.path}\n{uid}\n{body}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, sig):
        raise unauth
    now = time.time()
    for k in [k for k, exp in _NONCES.items() if exp < now]:
        del _NONCES[k]
    if nonce in _NONCES:
        raise unauth
    _NONCES[nonce] = now + 300
    try:
        guild = bot.get_guild(int(request.match_info["gid"]))
    except ValueError:
        guild = None
    forbidden = web.HTTPForbidden(text='{"error": "forbidden"}', content_type="application/json")
    if guild is None:
        raise forbidden
    member = guild.get_member(int(uid))
    if member is None:
        try:
            member = await guild.fetch_member(int(uid))
        except discord.HTTPException:
            raise forbidden
    ok = member.id == guild.owner_id or member.guild_permissions.administrator or member.guild_permissions.manage_guild
    if not ok:
        try:
            from pharaohs.utils.permissions import is_power_admin
            ok = bool(is_power_admin(member))
        except Exception:   # noqa: BLE001
            ok = False
    if not ok:
        raise forbidden


def mount(app, bot, guard, prefix: str = "/api") -> None:
    """بيركّب مسارات الخط: /api/... للّوحة (بالجلسة) و /internal/... لموقع Netlify (بالتوقيع)."""
    from aiohttp import web
    from pharaohs.cogs.guild_approval import is_approved

    def make(pfx: str, check):
        async def _ctx(request: web.Request) -> tuple[Line, discord.Guild]:
            await check(request)
            cog: Line | None = bot.get_cog("Line")   # type: ignore[assignment]
            try:
                guild = bot.get_guild(int(request.match_info["gid"]))
            except ValueError:
                guild = None
            if cog is None or guild is None or not is_approved(guild.id):
                raise web.HTTPNotFound(text='{"error": "notfound"}', content_type="application/json")
            return cog, guild

        async def view(request: web.Request) -> web.StreamResponse:
            cog, guild = await _ctx(request)
            return web.json_response(await cog.web_view(guild), headers={"Cache-Control": "no-store"})

        async def preview(request: web.Request) -> web.StreamResponse:
            cog, guild = await _ctx(request)
            data, ext = await cog.line_bytes(guild.id)
            return web.Response(body=data, content_type=MIME[ext], headers={"Cache-Control": "private, max-age=300"})

        async def act(request: web.Request) -> web.StreamResponse:
            cog, guild = await _ctx(request)
            try:
                body = await request.json()
            except ValueError:
                return _json_err("invalid", 400)
            if not isinstance(body, dict):
                return _json_err("invalid", 400)
            handler = {"save": cog.web_save, "image": cog.web_image, "test": cog.web_test}.get(request.match_info["op"])
            if handler is None:
                return _json_err("notfound", 404)
            try:
                return web.json_response(await handler(guild, body), headers={"Cache-Control": "no-store"})
            except LineBad as e:
                return _json_err(e.code, e.status)
            except discord.Forbidden:
                return _json_err("no_perm", 403)
            except discord.HTTPException:
                log.warning("line web: خطأ ديسكورد في %s", request.match_info["op"], exc_info=True)
                return _json_err("unavailable", 502)
            except Exception:   # noqa: BLE001
                log.exception("line web: خطأ في %s", request.match_info["op"])
                return _json_err("unavailable", 500)

        app.router.add_get(f"{pfx}/guild/{{gid}}/line", view)
        app.router.add_get(f"{pfx}/guild/{{gid}}/line/preview", preview)
        app.router.add_post(f"{pfx}/guild/{{gid}}/line/{{op}}", act)

    async def session_check(request: web.Request) -> None:
        ok = await guard(request)
        if ok is not True:
            raise web.HTTPUnauthorized(text='{"error": "auth"}', content_type="application/json")

    async def internal_check(request: web.Request) -> None:
        await _internal_guard(request, bot)

    make(prefix, session_check)
    make("/internal", internal_check)


async def setup(bot: "PharaohsBot") -> None:
    await bot.add_cog(Line(bot))

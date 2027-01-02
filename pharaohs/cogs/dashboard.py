"""لوحة تحكم ويب للبوت: إحصائيات + إعدادات الرومات + حالة البوت + حالة مفاتيح الـ AI.

بتشتغل جوه نفس عملية البوت (aiohttp). بتتفعّل بس لو حطيت في .env:
  DASHBOARD_PASSWORD=كلمة_سر_قوية        (لازم، من غيرها اللوحة متقفلة)
  DASHBOARD_PORT=8080                    (أو SERVER_PORT لو استضافتك بتديك بورت)
  DASHBOARD_HOST=0.0.0.0                 (اختياري)
  DASHBOARD_SECURE_COOKIE=1              (لو اللوحة وراها HTTPS)
  DASHBOARD_PEER_URL=http://127.0.0.1:8081
      (للبوت الأساسي بس: عنوان لوحة البوت التاني عشان سيرفراته تظهر هنا. لازم نفس DASHBOARD_PASSWORD)
الدخول بكلمة السر، والجلسة 12 ساعة. أي تغيير (POST) محتاج الجلسة + هيدر X-Requested-With.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import aiohttp
import discord
from aiohttp import web
from discord.ext import commands

from pharaohs.config.core import BOT_STATUS, FOOTER, STATUS_INTERVAL_MINUTES, STATUSES
from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.cogs.guild_approval import is_approved
from pharaohs.cogs.logs import TYPES as LOG_TYPES
from pharaohs.logsetup import log
from pharaohs.utils import guild_settings as gs
from pharaohs.utils import live_settings
from pharaohs.data.journey import STAGES
from pharaohs.utils.custom_status import StatusError, StatusStore
from pharaohs.utils.helpers import week_start

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
FONT_DIR = Path(__file__).resolve().parent.parent.parent / "fonts"
SESSION_TTL = 12 * 3600
MAX_PER_KIND = 10
PEER_HEADER = "X-Dash-Peer"   # علامة على الطلبات المحوّلة عشان متتحوّلش تاني (منع اللوب)
CSP = ("default-src 'self'; img-src 'self' https://cdn.discordapp.com data:; style-src 'self'; script-src 'self'; "
       "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
_STATUS_KEYS = {"online", "idle", "invisible", "default"}
_MIME = {".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".ttf": "font/ttf",
         ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}


def _json(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})


def _ai_provider(ai: Any) -> dict:
    """اسم مزوّد الـ AI والموديل الشغّال (من ثوابت ai_chat، بدون أي مفاتيح)."""
    mod = sys.modules.get(type(ai).__module__) if ai else None
    base = str(getattr(mod, "OPENAI_BASE_URL", "") or "")
    if not base:
        name = "OpenAI"
    elif "generativelanguage.googleapis.com" in base:
        name = "Gemini"
    else:
        name = urlparse(base).hostname or "مخصّص"
    return {"name": name, "model": str(getattr(mod, "OPENAI_MODEL", "") or "-"), "mode": str(getattr(mod, "AI_API_MODE", "") or "-")}


def _icon(g: discord.Guild) -> str | None:
    return g.icon.replace(size=128, format="png").url if g.icon else None


class Dashboard(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.password = os.getenv("DASHBOARD_PASSWORD", "")
        self.port = int(os.getenv("DASHBOARD_PORT") or os.getenv("SERVER_PORT") or 0)
        self.host = os.getenv("DASHBOARD_HOST", "0.0.0.0")
        self.secure = os.getenv("DASHBOARD_SECURE_COOKIE", "0").strip() == "1"
        self._key = hashlib.sha256(("pharaohs-dash:" + self.password).encode()).digest()
        self._started = time.time()
        self._fails: dict[str, list[float]] = {}
        self._video_lock = asyncio.Lock()
        self._runner: web.AppRunner | None = None
        self.peer = os.getenv("DASHBOARD_PEER_URL", "").strip().rstrip("/")
        self._http: aiohttp.ClientSession | None = None
        presence = BOT_STATUS if BOT_STATUS in ("online", "idle", "dnd") else "online"
        self.statuses = StatusStore(Path(os.getenv("DB_PATH", "pharaohs.db")).resolve().parent / "bot_statuses.json",
                                    seed=[(k, t, presence) for k, t in STATUSES], seed_interval=max(1, STATUS_INTERVAL_MINUTES) * 60)
        self._rot_task: asyncio.Task | None = None
        self._rot_last = 0.0

    # ───── تشغيل/إيقاف السيرفر ─────
    async def cog_load(self) -> None:
        # كوج الخط (cogs/line.py): بيتحمّل من هنا تلقائي، والاختصار/الرومات بتشتغل حتى لو اللوحة نفسها متوقفة
        if "pharaohs.cogs.line" not in self.bot.extensions:
            try:
                await self.bot.load_extension("pharaohs.cogs.line")
            except Exception:   # noqa: BLE001
                log.exception("Dashboard: تحميل كوج الخط فشل")
        if not self.password or not self.port:
            log.info("Dashboard: متوقفة (حط DASHBOARD_PASSWORD و DASHBOARD_PORT في .env عشان تتفعّل)")
            return
        if len(self.password) < 8:
            log.warning("Dashboard: كلمة السر قصيرة (أقل من 8)، اللوحة متقفلة. حط كلمة أقوى.")
            return
        app = web.Application(middlewares=[self._middleware], client_max_size=8 * 1024 * 1024)   # 8MB: صور الترحيب والتذاكر بتتبعت base64
        from pharaohs.cogs.arcade import mount as mount_arcade
        mount_arcade(app, self.bot)   # صالة الألعاب (Discord Activity) على /activity
        app.router.add_get("/", self._index)
        app.router.add_get("/static/{name}", self._static)
        app.router.add_get("/favicon.ico", self._favicon)
        app.router.add_post("/api/login", self._login)
        app.router.add_post("/api/logout", self._logout)
        app.router.add_get("/api/overview", self._overview)
        app.router.add_get("/api/bio", self._bio_get)
        app.router.add_post("/api/bio", self._bio_set)
        app.router.add_get("/api/levels", self._levels_get)
        app.router.add_post("/api/levels", self._levels_set)
        app.router.add_get("/api/guilds", self._guilds)
        app.router.add_get("/api/guild/{gid}", self._guild)
        app.router.add_post("/api/guild/{gid}/channels", self._set_channels)
        app.router.add_post("/api/guild/{gid}/video", self._set_video)
        app.router.add_post("/api/video/test", self._video_test)
        app.router.add_post("/api/status", self._set_status)
        app.router.add_get("/api/statuses", self._st_list)
        app.router.add_post("/api/statuses/add", self._st_add)
        app.router.add_post("/api/statuses/edit", self._st_edit)
        app.router.add_post("/api/statuses/delete", self._st_delete)
        app.router.add_post("/api/statuses/activate", self._st_activate)
        app.router.add_post("/api/statuses/rotation", self._st_rotation)
        app.router.add_post("/api/ai/keys", self._ai_add_key)
        app.router.add_post("/api/ai/keys/remove", self._ai_remove_key)
        app.router.add_post("/api/ai/keys/reset", self._ai_reset_keys)

        from pharaohs.cogs.webapi import register as register_web_api
        register_web_api(app, self)

        from pharaohs.utils.mod_dashboard import mount as mount_mod_dashboard

        async def _mod_guard(request: web.Request) -> bool:
            return True   # الـ middleware فوق بيفحص الجلسة و X-Requested-With لكل /api/
        mount_mod_dashboard(app, self.bot, _mod_guard)
        from pharaohs.cogs.text_shortcuts import mount as mount_shortcuts
        mount_shortcuts(app, self.bot, _mod_guard)
        from pharaohs.cogs.command_settings import mount as mount_commands
        mount_commands(app, self.bot, _mod_guard)
        from pharaohs.cogs.autoroles import mount as mount_autoroles
        mount_autoroles(app, self.bot, _mod_guard)
        from pharaohs.cogs.slowmode import mount as mount_slowmode
        mount_slowmode(app, self.bot, _mod_guard)
        from pharaohs.cogs.server_features import mount as mount_features
        mount_features(app, self.bot, _mod_guard)   # الترحيب/السجلات/البوست/رومات مؤقتة/ألوان/فويس/نسخ احتياطي
        from pharaohs.cogs.tickets import mount as mount_tickets
        mount_tickets(app, self.bot, _mod_guard)   # التحكم الكامل في التذاكر: اللوحة/البانر/الصور/الأنواع/الإيموجي/النشر
        from pharaohs.cogs.line import mount as mount_line
        mount_line(app, self.bot, _mod_guard)   # الخط (صورة فاصلة): تاب لوحده، /api للّوحة و /internal لموقع Netlify. لازم قبل register_internal_mgmt

        # الموقع العام (Netlify): نفس الإدارة والاختصارات على /internal بتوقيع WEB_API_SECRET وصلاحية أدمن السيرفر
        from pharaohs.utils.web_internal import register as register_internal_mgmt
        register_internal_mgmt(app, self.bot)
        from pharaohs.utils.web_customize import register as register_customize   # تاب «تخصيص» في متجر الموقع
        register_customize(app, self.bot)
        
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, self.host, self.port).start()
        log.info("Dashboard: شغّالة على http://%s:%d", self.host, self.port)
        # من هنا الحالات بتتدار من اللوحة (status.py القديم بيبطّل يدوّر عشان ميكتبش فوقها)
        self.bot.custom_status_active = lambda: self.statuses.managed  # type: ignore[attr-defined]
        self._rot_task = asyncio.create_task(self._rotator())

    async def cog_unload(self) -> None:
        if self._rot_task is not None:
            self._rot_task.cancel()
        if self._runner is not None:
            await self._runner.cleanup()
        if self._http is not None:
            await self._http.close()

    # ───── البوت التاني ─────
    async def _peer_request(self, request: web.Request, method: str, path_qs: str,
                            body: bytes | None = None, timeout: float = 15) -> web.Response | None:
        """بيبعت الطلب للوحة البوت التاني بنفس الجلسة. بيرجع None لو مش قادر يوصلها."""
        if self._http is None:
            self._http = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
        headers = {PEER_HEADER: "1", "Cookie": f"pd_session={request.cookies.get('pd_session', '')}"}
        for name in ("X-Requested-With", "Content-Type"):
            if name in request.headers:
                headers[name] = request.headers[name]
        try:
            async with self._http.request(method, self.peer + path_qs, headers=headers, data=body,
                                          allow_redirects=False, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
                return web.Response(body=await r.read(), status=r.status, content_type=r.content_type,
                                    headers={"Cache-Control": "no-store"})
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            log.warning("Dashboard: مش قادر أوصل للوحة البوت التاني: %r", e)
            return None

    async def _peer_guilds(self, request: web.Request) -> list[dict]:
        resp = await self._peer_request(request, "GET", "/api/guilds", timeout=5)
        if resp is None or resp.status != 200:
            if resp is not None:
                log.warning("Dashboard: لوحة البوت التاني رفضت الطلب (%d)، اتأكد إن كلمة السر واحدة", resp.status)
            return []
        return json.loads(resp.body)

    async def _forward(self, request: web.Request) -> web.Response | None:
        """لو الطلب يخص سيرفر عند البوت التاني بس، بيتحوّل له. غير كده بيرجع None."""
        ids = [p for p in request.path.split("/") if p.isdigit() and len(p) >= 15]
        ids += [v for k, v in request.query.items() if k in ("gid", "guild", "guild_id")]
        if request.method == "POST":
            try:
                data = await request.json()
                ids += [str(data[k]) for k in ("gid", "guild", "guild_id") if k in data]
            except Exception:
                pass
        if not ids or any(i.isdigit() and self.bot.get_guild(int(i)) for i in ids):
            return None
        theirs = {g["id"] for g in await self._peer_guilds(request)}
        if not theirs.intersection(ids):
            return None
        body = await request.read() if request.method not in ("GET", "HEAD") else None
        timeout = 160 if request.path == "/api/video/test" else 15
        resp = await self._peer_request(request, request.method, request.path_qs, body, timeout)
        return resp or _json({"error": "peer_down"}, 502)

    # ───── الجلسات والأمان ─────
    def _sign(self, ts: int) -> str:
        return f"{ts}.{hmac.new(self._key, str(ts).encode(), hashlib.sha256).hexdigest()}"

    def _valid(self, token: str | None) -> bool:
        try:
            ts, sig = (token or "").split(".", 1)
            ok = hmac.compare_digest(sig, hmac.new(self._key, ts.encode(), hashlib.sha256).hexdigest())
            return ok and 0 <= time.time() - int(ts) < SESSION_TTL
        except ValueError:
            return False

    @web.middleware
    async def _middleware(self, request: web.Request, handler):
        path = request.path
        if path == "/activity" or path.startswith("/activity/"):   # بتتعرض جوه iframe ديسكورد، وليها دخولها الخاص
            return await handler(request)
        if path.startswith("/api/") and path != "/api/login":
            if not self._valid(request.cookies.get("pd_session")):
                return _json({"error": "auth"}, 401)
            if request.method == "POST" and request.headers.get("X-Requested-With") != "pharaohs-dash":
                return _json({"error": "bad request"}, 403)
        try:
            resp = None
            if (self.peer and path.startswith("/api/") and path != "/api/login"
                    and PEER_HEADER not in request.headers):
                resp = await self._forward(request)
            if resp is None:
                resp = await handler(request)
        except web.HTTPException as e:
            resp = e
        except Exception:
            log.exception("Dashboard handler crashed: %s", path)
            resp = _json({"error": "server"}, 500)
        resp.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                             "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"})
        return resp

    async def _login(self, request: web.Request) -> web.Response:
        ip = request.headers.get("CF-Connecting-IP") or request.remote or "?"
        now = time.time()
        recent = [t for t in self._fails.get(ip, []) if now - t < 300]
        if len(recent) >= 5:
            return _json({"error": "too_many"}, 429)
        try:
            pw = str((await request.json()).get("password", ""))
        except Exception:
            pw = ""
        if not hmac.compare_digest(hashlib.sha256(pw.encode()).digest(), hashlib.sha256(self.password.encode()).digest()):
            recent.append(now)
            self._fails[ip] = recent
            await asyncio.sleep(1)
            return _json({"error": "bad_password"}, 401)
        self._fails.pop(ip, None)
        resp = _json({"ok": True})
        resp.set_cookie("pd_session", self._sign(int(now)), max_age=SESSION_TTL, httponly=True, samesite="Strict",
                        secure=self.secure, path="/")
        return resp

    async def _logout(self, request: web.Request) -> web.Response:
        resp = _json({"ok": True})
        resp.del_cookie("pd_session", path="/")
        return resp

    # ───── الصفحات الثابتة ─────
    async def _index(self, request: web.Request) -> web.Response:
        return web.FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    async def _favicon(self, request: web.Request) -> web.Response:
        # المتصفحات بتطلب /favicon.ico تلقائي (ICO حقيقي فيه 16/32/48 عشان يظهر في كل متصفح)
        path = WEB_DIR / "favicon.ico"
        if not path.exists():
            path = WEB_DIR / "favicon-32.png"
        return web.FileResponse(path, headers={"Content-Type": _MIME.get(path.suffix, "image/png"),
                                               "Cache-Control": "public, max-age=86400"})

    async def _static(self, request: web.Request) -> web.Response:
        name = request.match_info["name"]
        files = {"app.css": WEB_DIR / "app.css", "app.js": WEB_DIR / "app.js",
                 "font-bold.ttf": FONT_DIR / "Tajawal-Bold.ttf", "font.ttf": FONT_DIR / "Tajawal-Medium.ttf",
                 "favicon.svg": WEB_DIR / "favicon.svg", "favicon-32.png": WEB_DIR / "favicon-32.png",
                 "favicon.ico": WEB_DIR / "favicon.ico", "favicon-16.png": WEB_DIR / "favicon-16.png",
                 "favicon-48.png": WEB_DIR / "favicon-48.png",
                 "apple-touch-icon.png": WEB_DIR / "apple-touch-icon.png", "icon-192.png": WEB_DIR / "icon-192.png"}
        path = files.get(name)
        if path is None or not path.exists():
            raise web.HTTPNotFound()
        # نوع الملف صريح: لو الاستضافة معندهاش mime.types، الـ nosniff كان بيخلي المتصفح يرفض الأيقونة/الخط
        return web.FileResponse(path, headers={"Content-Type": _MIME.get(path.suffix, "application/octet-stream"),
                                               "Cache-Control": "public, max-age=300"})

    # ───── إعدادات المستويات والحماية ─────
    def _levels_state(self) -> dict:
        return {**live_settings.get(), "fixed_ids": [str(i) for i in live_settings.FIXED_IDS],
                "stages": [s.role_name for s in STAGES]}

    async def _bio_get(self, request: web.Request) -> web.Response:
        try:
            current = (await self.bot.application_info()).description or ""
        except discord.HTTPException:
            current = ""
        return _json({"custom": live_settings.get()["bio"], "current": current})

    async def _bio_set(self, request: web.Request) -> web.Response:
        try:
            bio = (await request.json())["bio"]
            live_settings.save({**live_settings.get(), "bio": bio})
        except (ValueError, KeyError, TypeError):
            return _json({"error": "bio"}, 400)
        await self.bot.sync_bot_bio()
        peer = getattr(self.bot, "primary", None)
        if peer is not None:
            await peer.sync_bot_bio()
        return await self._bio_get(request)

    async def _levels_get(self, request: web.Request) -> web.Response:
        return _json(self._levels_state())

    async def _levels_set(self, request: web.Request) -> web.Response:
        try:
            live_settings.save(await request.json())
        except ValueError as e:
            return _json({"error": str(e)}, 400)
        log.info("Dashboard: level settings updated")
        return _json(self._levels_state())

    # ───── API ─────
    async def _overview(self, request: web.Request) -> web.Response:
        bot = self.bot
        ai = bot.get_cog("AIChat")
        pres = bot.get_cog("BotPresence")
        try:
            db_size = os.path.getsize(bot.db.path)
        except (OSError, AttributeError):
            db_size = 0
        user = bot.user
        return _json({
            "bot": {
                "name": user.name if user else "Pharaohs", "id": str(user.id) if user else "",
                "avatar": user.display_avatar.replace(size=128, format="png").url if user else None,
                "ping_ms": round(bot.latency * 1000) if bot.latency == bot.latency else None,
                "uptime_s": int(time.time() - self._started), "powered": bool(bot.powered),
                "presence": pres.current_key() if pres else "default",
                "custom_status": self.statuses.get(self.statuses.active),
                "guilds": len(bot.guilds), "members": sum(g.member_count or 0 for g in bot.guilds),
                "commands": len(bot.tree.get_commands()), "db_bytes": db_size, "currency": CURRENCY_NAME, "footer": FOOTER,
            },
            "ai": {"enabled": bool(ai and ai.client), "keys": ai.pool.status() if ai else [], "provider": _ai_provider(ai)},
            "week_start": week_start().strftime("%Y-%m-%d"),
        })

    async def _guilds(self, request: web.Request) -> web.Response:
        gl = sorted((g for g in self.bot.guilds if is_approved(g.id)), key=lambda g: g.member_count or 0, reverse=True)
        out = [{"id": str(g.id), "name": g.name, "icon": _icon(g), "members": g.member_count or 0} for g in gl]
        if self.peer and PEER_HEADER not in request.headers:
            mine = {g["id"] for g in out}   # السيرفر اللي فيه البوتين بيظهر مرة واحدة (بتاع البوت الأساسي)
            out += [g for g in await self._peer_guilds(request) if g["id"] not in mine]
            out.sort(key=lambda g: g["members"], reverse=True)
        return _json(out)

    def _guild_of(self, request: web.Request) -> discord.Guild:
        try:
            g = self.bot.get_guild(int(request.match_info["gid"]))
        except ValueError:
            g = None
        if g is None or not is_approved(g.id):   # سيرفر مواقفش عليه المالك: كأنه مش موجود
            raise web.HTTPNotFound()
        return g

    async def _settings(self, g: discord.Guild) -> list[dict]:
        out = []
        for kind, (label, multi) in gs.KINDS.items():
            out.append({"kind": kind, "label": label, "multi": multi,
                        "selected": [str(c) for c in gs.own_ids(g.id, kind) if g.get_channel(c)]})
        ai = self.bot.get_cog("AIChat")
        if ai is not None:
            out.append({"kind": "ai", "label": "رومات دردشة الـ AI (بيرد على كل رسالة)", "multi": True, "text_only": True,
                        "selected": [str(c) for c in sorted(ai.rooms.get(g.id, ())) if g.get_channel(c)]})
        # رومات اللوجات (جدول log_channels بتاع كوج Logs): روم واحد لكل نوع لوج
        for key, (_name, title, _color) in LOG_TYPES.items():
            row = await self.db.fetchone("SELECT channel_id FROM log_channels WHERE guild_id=? AND kind=?", (g.id, key))
            cid = row["channel_id"] if row else None
            out.append({"kind": f"log:{key}", "label": f"لوج {title}", "multi": False, "text_only": True,
                        "selected": [str(cid)] if cid and g.get_channel(cid) else []})
        return out

    async def _guild(self, request: web.Request) -> web.Response:
        g = self._guild_of(request)
        db, gid = self.db, g.id
        wk_now = week_start()
        row = await db.fetchone("SELECT COUNT(*) AS n, COALESCE(SUM(xp),0) AS xp, COALESCE(SUM(messages),0) AS msgs, "
                                "COALESCE(SUM(coins+bank),0) AS wealth FROM members WHERE guild_id=?", (gid,))
        top_xp = await db.fetchall("SELECT user_id, xp FROM members WHERE guild_id=? ORDER BY xp DESC LIMIT 12", (gid,))
        top_w = await db.fetchall("SELECT user_id, coins+bank AS v FROM members WHERE guild_id=? ORDER BY v DESC LIMIT 12", (gid,))
        weekly = await db.fetchall("SELECT week_key, SUM(xp) AS xp, COUNT(*) AS users FROM weekly_xp WHERE guild_id=? "
                                   "GROUP BY week_key ORDER BY week_key DESC LIMIT 8", (gid,))
        since = int(time.time()) - 14 * 86400
        econ = await db.fetchall("SELECT date(created_ts,'unixepoch','+2 hours') AS d, SUM(CASE WHEN amount>0 THEN amount ELSE 0 END) AS inflow, "
                                 "COUNT(*) AS tx FROM ledger WHERE guild_id=? AND created_ts>=? GROUP BY d ORDER BY d", (gid, since))

        def board(rows, key: str) -> list[dict]:
            res = []
            for r in rows:
                m = g.get_member(r["user_id"])
                if m is None or m.bot or r[key] <= 0:
                    continue
                res.append({"name": m.display_name[:32], "value": int(r[key]),
                            "avatar": m.display_avatar.replace(size=64, format="png").url})
                if len(res) == 5:
                    break
            return res

        return _json({
            "id": str(gid), "name": g.name, "icon": _icon(g), "members": g.member_count or 0,
            "registered": row["n"], "xp_total": row["xp"], "messages": row["msgs"], "wealth": row["wealth"],
            "top_xp": board(top_xp, "xp"), "top_wealth": board(top_w, "v"),
            "weekly": [{"week": r["week_key"][1:], "xp": r["xp"], "users": r["users"]} for r in reversed(weekly)],
            "economy": [{"day": r["d"], "inflow": r["inflow"], "tx": r["tx"]} for r in econ],
            "settings": await self._settings(g),
            "video": self._video_state(g),
            "tickets": await self._tickets(g),
            "channels": [{"id": str(c.id), "name": c.name, "type": "forum" if isinstance(c, discord.ForumChannel) else "text"}
                         for c in sorted([*g.text_channels, *g.forums], key=lambda c: c.position)],
            "week_start": wk_now.strftime("%Y-%m-%d"),
        })

    async def _set_channels(self, request: web.Request) -> web.Response:
        g = self._guild_of(request)
        try:
            body = await request.json()
            kind, ids = str(body["kind"]), [int(i) for i in body["ids"]]
        except Exception:
            return _json({"error": "bad body"}, 400)
        if kind == "ai":   # رومات دردشة الـ AI: نصية بس، لحد 10
            ai = self.bot.get_cog("AIChat")
            if ai is None:
                return _json({"error": "unavailable"}, 400)
            if len(ids) > MAX_PER_KIND or any(i not in {c.id for c in g.text_channels} for i in ids):
                return _json({"error": "bad channel"}, 400)
            await ai.set_rooms(g.id, ids)  # type: ignore[attr-defined]
            log.info("Dashboard: guild %s AI rooms -> %s", g.id, ids)
            return _json({"ok": True, "settings": await self._settings(g)})
        if kind.startswith("log:"):   # رومات اللوجات: نصية بس، روم واحد (فاضي = قفل النوع)
            key = kind[4:]
            if key not in LOG_TYPES or len(ids) > 1 or any(i not in {c.id for c in g.text_channels} for i in ids):
                return _json({"error": "bad channel"}, 400)
            if ids:
                await self.db.execute("INSERT OR REPLACE INTO log_channels (guild_id, kind, channel_id) VALUES (?,?,?)",
                                      (g.id, key, ids[0]))
            else:
                await self.db.execute("DELETE FROM log_channels WHERE guild_id=? AND kind=?", (g.id, key))
            log.info("Dashboard: guild %s log %s -> %s", g.id, key, ids)
            return _json({"ok": True, "settings": await self._settings(g)})
        if kind not in gs.KINDS:
            return _json({"error": "bad kind"}, 400)
        _label, multi = gs.KINDS[kind]
        if len(ids) > (MAX_PER_KIND if multi else 1):
            return _json({"error": "too many"}, 400)
        allowed = {c.id for c in g.text_channels} | ({c.id for c in g.forums} if multi else set())
        if any(i not in allowed for i in ids):
            return _json({"error": "bad channel"}, 400)
        await gs.set_value(self.db, g.id, f"ch:{kind}", ",".join(map(str, dict.fromkeys(ids))) or None)
        log.info("Dashboard: guild %s %s channels -> %s", g.id, kind, ids)
        return _json({"ok": True, "settings": await self._settings(g)})

    async def _set_status(self, request: web.Request) -> web.Response:
        try:
            key = str((await request.json())["status"])
        except Exception:
            return _json({"error": "bad body"}, 400)
        pres = self.bot.get_cog("BotPresence")
        if key not in _STATUS_KEYS or pres is None:
            return _json({"error": "unavailable"}, 400)
        self.statuses.active, self.statuses.rotate = None, False   # اختيار حالة جاهزة بيوقّف المخصّصة والتدوير
        self.statuses.save()
        await pres.set_key(key, who="dashboard")  # type: ignore[attr-defined]
        return _json({"ok": True, "presence": pres.current_key()})  # type: ignore[attr-defined]

    async def _ai_add_key(self, request: web.Request) -> web.Response:
        ai = self.bot.get_cog("AIChat")
        if ai is None:
            return _json({"error": "unavailable"}, 400)
        try:
            key = str((await request.json())["key"])
        except Exception:
            return _json({"error": "bad body"}, 400)
        try:
            await ai.add_key(key)  # type: ignore[attr-defined]
        except ValueError as e:
            msg = str(e)
            return _json({"error": msg if msg in {"format", "limit", "invalid", "duplicate"} else "bad"}, 400)
        return _json({"ok": True, "keys": ai.pool.status()})  # type: ignore[attr-defined]

    async def _ai_remove_key(self, request: web.Request) -> web.Response:
        ai = self.bot.get_cog("AIChat")
        try:
            idx = int((await request.json())["id"])
        except Exception:
            return _json({"error": "bad body"}, 400)
        if ai is None:
            return _json({"error": "unavailable"}, 400)
        try:
            ai.remove_key(idx)  # type: ignore[attr-defined]
        except ValueError:
            return _json({"error": "not removable"}, 400)
        return _json({"ok": True, "keys": ai.pool.status()})  # type: ignore[attr-defined]

    # ───── حالات البوت المخصّصة ─────
    async def _apply_status(self, item: dict[str, str]) -> None:
        if not getattr(self.bot, "powered", True):
            return   # البوت متوقف (^sp): هتتطبّق لما يشتغل
        kind = item["type"]
        text = item["text"].replace("{members}", f"{sum(g.member_count or 0 for g in self.bot.guilds):,}").replace("{servers}", str(len(self.bot.guilds)))
        act: discord.BaseActivity
        if kind == "custom":
            act = discord.CustomActivity(name=text)   # نص الحالة العادي (بيظهر فوق صورة البوت، والإيموجي ممكن يتكتب جوه النص)
        elif kind == "playing":
            act = discord.Game(name=text)
        else:
            act = discord.Activity(type=getattr(discord.ActivityType, kind), name=text)
        status = {"online": discord.Status.online, "idle": discord.Status.idle, "dnd": discord.Status.dnd}[item["presence"]]
        try:
            pres = self.bot.get_cog("BotPresence")
            if pres is not None:
                await pres.clear_override()  # type: ignore[attr-defined]   # اختيار /botstatus القديم ميرجعش يكتب فوق الحالة دي
            await self.bot.change_presence(status=status, activity=act)
            log.info("Status changed to: %s | %s", kind, text)
        except Exception:
            log.exception("Dashboard: فشل تطبيق الحالة المخصّصة")

    async def _reset_status(self) -> None:
        """إيقاف الحالات المخصّصة: بنشيل النشاط ونرجّع حالة الاتصال الافتراضية (BOT_STATUS)."""
        pres = self.bot.get_cog("BotPresence")
        if pres is not None:
            await pres.clear_override()  # type: ignore[attr-defined]
        if not getattr(self.bot, "powered", True):
            return
        status = {"online": discord.Status.online, "idle": discord.Status.idle, "dnd": discord.Status.dnd}.get(BOT_STATUS, discord.Status.online)
        try:
            await self.bot.change_presence(status=status, activity=None)
        except Exception:
            log.exception("Dashboard: فشل إرجاع الحالة الافتراضية")

    async def _rotator(self) -> None:
        """بيطبّق الحالة الشغّالة أول ما البوت يجهز، وبيدوّر بين الحالات لو التدوير مفعّل."""
        try:
            await self.bot.wait_until_ready()
            st = self.statuses
            item = st.get(st.active)
            log.info("Dashboard: %d حالة محفوظة | شغّالة: %s | تدوير: %s كل %d ثانية", len(st.items), item["text"] if item else "لا يوجد",
                     "مفعّل" if st.rotate else "متوقف", st.interval)
            if item:
                await self._apply_status(item)
            self._rot_last = time.monotonic()
            while True:
                await asyncio.sleep(5)
                try:
                    if not st.rotate or len(st.items) < 2 or time.monotonic() - self._rot_last < st.interval:
                        continue
                    ids = [i["id"] for i in st.items]
                    nxt = st.items[(ids.index(st.active) + 1) % len(ids)] if st.active in ids else st.items[0]
                    st.active = nxt["id"]
                    st.save()
                    self._rot_last = time.monotonic()
                    await self._apply_status(nxt)
                except Exception:
                    log.exception("Dashboard: خطأ في تدوير الحالات")
        except asyncio.CancelledError:
            raise

    async def _body(self, request: web.Request) -> dict:
        try:
            body = await request.json()
            return body if isinstance(body, dict) else {}
        except Exception:
            return {}

    async def _st_list(self, request: web.Request) -> web.Response:
        return _json(self.statuses.view())

    async def _st_add(self, request: web.Request) -> web.Response:
        b = await self._body(request)
        try:
            self.statuses.add(b.get("type"), b.get("text"), b.get("presence"))
        except StatusError as e:
            return _json({"error": str(e)}, 400)
        return _json({"ok": True, **self.statuses.view()})

    async def _st_edit(self, request: web.Request) -> web.Response:
        b = await self._body(request)
        try:
            item = self.statuses.edit(b.get("id"), b.get("type"), b.get("text"), b.get("presence"))
        except StatusError as e:
            return _json({"error": str(e)}, 400)
        if self.statuses.active == item["id"]:
            await self._apply_status(item)   # لو هي الشغّالة: التعديل يتطبّق فورًا
        return _json({"ok": True, **self.statuses.view()})

    async def _st_delete(self, request: web.Request) -> web.Response:
        b = await self._body(request)
        st = self.statuses
        try:
            was_active = st.delete(b.get("id"))
        except StatusError as e:
            return _json({"error": str(e)}, 400)
        if was_active:
            if st.rotate and st.items:
                st.active = st.items[0]["id"]
                st.save()
                self._rot_last = time.monotonic()
                await self._apply_status(st.items[0])
            else:
                await self._reset_status()
        return _json({"ok": True, **st.view()})

    async def _st_activate(self, request: web.Request) -> web.Response:
        """id = حالة: بتتفعّل وبيتوقف التدوير. id = null: بيرجع للحالة الافتراضية."""
        b = await self._body(request)
        st = self.statuses
        sid = b.get("id")
        if sid is None:
            st.active, st.rotate = None, False
            st.save()
            await self._reset_status()
            return _json({"ok": True, **st.view()})
        item = st.get(sid)
        if item is None:
            return _json({"error": "notfound"}, 400)
        st.active, st.rotate = item["id"], False
        st.save()
        self._rot_last = time.monotonic()
        await self._apply_status(item)
        return _json({"ok": True, **st.view()})

    async def _st_rotation(self, request: web.Request) -> web.Response:
        b = await self._body(request)
        st = self.statuses
        try:
            st.set_rotation(b.get("rotate"), b.get("interval"))
        except StatusError as e:
            return _json({"error": str(e)}, 400)
        if st.rotate:
            self._rot_last = time.monotonic()
            if st.get(st.active) is None:
                st.active = st.items[0]["id"]
                st.save()
                await self._apply_status(st.items[0])
        return _json({"ok": True, **st.view()})

    async def _ai_reset_keys(self, request: web.Request) -> web.Response:
        ai = self.bot.get_cog("AIChat")
        if ai is None:
            return _json({"error": "unavailable"}, 400)
        n = ai.pool.reset()  # type: ignore[attr-defined]
        log.info("Dashboard: AI keys reset (%d مفتاح اتفك)", n)
        return _json({"ok": True, "released": n, "keys": ai.pool.status()})  # type: ignore[attr-defined]

    # ───── تضمين الفيديوهات: حالة وتشغيل/إيقاف واختبار لينك ─────
    def _video_state(self, g: discord.Guild) -> dict:
        from pharaohs.config.video import VIDEO_EMBED_ENABLED
        ve = self.bot.get_cog("VideoEmbed")
        if ve is None:
            return {"available": False, "enabled": False, "reason": "not_loaded"}
        if not VIDEO_EMBED_ENABLED:
            return {"available": False, "enabled": False, "reason": "env_off"}
        import shutil
        return {"available": True, "enabled": g.id not in ve.disabled_guilds, "ffmpeg": shutil.which("ffmpeg") is not None}

    async def _set_video(self, request: web.Request) -> web.Response:
        g = self._guild_of(request)
        ve = self.bot.get_cog("VideoEmbed")
        try:
            enabled = bool((await request.json())["enabled"])
        except Exception:
            return _json({"error": "bad body"}, 400)
        if ve is None:
            return _json({"error": "unavailable"}, 400)
        await ve.set_enabled(g.id, enabled)  # type: ignore[attr-defined]
        log.info("Dashboard: video embed %s in guild %s", "on" if enabled else "off", g.id)
        return _json({"ok": True, "video": self._video_state(g)})

    async def _video_test(self, request: web.Request) -> web.Response:
        ve = self.bot.get_cog("VideoEmbed")
        try:
            body = await request.json()
            url, gid = str(body["url"]).strip(), int(body["gid"])
        except Exception:
            return _json({"error": "bad body"}, 400)
        g = self.bot.get_guild(gid)
        if ve is None or g is None:
            return _json({"error": "unavailable"}, 400)
        if not url.lower().startswith(("http://", "https://")) or len(url) > 500:
            return _json({"error": "bad url"}, 400)
        if self._video_lock.locked():
            return _json({"error": "busy"}, 429)
        async with self._video_lock:
            try:
                result = await asyncio.wait_for(ve.diagnose(url, g), 150)  # type: ignore[attr-defined]
            except asyncio.TimeoutError:
                result = "❌ الاختبار خد أكتر من دقيقتين ووقف."
        return _json({"result": result})

    async def _tickets(self, g: discord.Guild) -> dict | None:
        tk = self.bot.get_cog("Tickets")
        if tk is None:
            return None
        st = await tk.store.stats(g.id)  # type: ignore[attr-defined]

        def nm(uid: int | None) -> str:
            m = g.get_member(uid) if uid else None
            return m.display_name[:24] if m else (str(uid) if uid else "—")
        for r in st["recent"]:
            r["user"], r["claimer"] = nm(r.pop("user_id")), nm(r.pop("claimed_by"))
        cfg = await tk.store.config(g.id)  # type: ignore[attr-defined]
        st["published"] = bool(cfg.get("panel_message_id"))
        st["types"] = len(await tk.store.types(g.id))  # type: ignore[attr-defined]
        return st

"""API داخلي لموقع الأدمنز: بيتسجّل جوه سيرفر الداشبورد الموجود (نفس البورت) تحت /internal/*.

الموقع (الباك إند بتاعه) بيبعت لكل طلب: X-User-Id (ID الأدمن من OAuth) + X-Timestamp + X-Nonce + X-Signature
حيث التوقيع = HMAC-SHA256(WEB_API_SECRET, "ts\\nnonce\\nMETHOD\\npath?query\\nuser_id\\n" + body).
السر نفسه عمره ما بيتبعت. البوت هو اللي بيقرر الصلاحية (Administrator أو Manage Server أو أونر السيرفر) في كل طلب.
.env:  WEB_API_SECRET=(32 حرف عشوائي على الأقل)   WEB_API_ALLOWED_IPS=(اختياري، IPs مفصولة بفاصلة)
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable

import discord
from aiohttp import web

from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.logsetup import log
from pharaohs.utils.kingdoms_db import KingdomStore
from pharaohs.utils import kingdoms_logic as KL

if TYPE_CHECKING:
    from pharaohs.cogs.dashboard import Dashboard

SECRET = os.getenv("WEB_API_SECRET", "")
ALLOWED_IPS = {i.strip() for i in os.getenv("WEB_API_ALLOWED_IPS", "").split(",") if i.strip()}
SKEW = 30
_seen: dict[str, float] = {}
_shop_cache: dict[int, tuple[float, list]] = {}   # gid -> (وقت، مجموعات المتجر) لمدة 10 ثواني
_stats_cache: dict[int, tuple[float, dict]] = {}   # gid -> (وقت، بيانات): إحصائيات الأدمن بتتحسب مرة كل 20 ثانية بس
STATS_TTL = 20
_ERR = {401: web.HTTPUnauthorized, 403: web.HTTPForbidden, 404: web.HTTPNotFound, 503: web.HTTPServiceUnavailable}


def _json(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})


def _err(status: int, msg: str) -> web.HTTPException:
    return _ERR[status](text=json.dumps({"error": msg}), content_type="application/json")


async def _auth(request: web.Request) -> int:
    if len(SECRET) < 32:
        raise _err(503, "disabled")
    if ALLOWED_IPS and request.remote not in ALLOWED_IPS:
        raise _err(403, "ip")
    h = request.headers
    try:
        ts, uid, nonce, sig = int(h["X-Timestamp"]), int(h["X-User-Id"]), h["X-Nonce"], h["X-Signature"]
    except (KeyError, ValueError):
        raise _err(401, "auth")
    now = time.time()
    if abs(now - ts) > SKEW or len(nonce) > 64:
        raise _err(401, "stale")
    msg = f"{ts}\n{nonce}\n{request.method}\n{request.path_qs}\n{uid}\n".encode() + await request.read()
    if not hmac.compare_digest(hmac.new(SECRET.encode(), msg, hashlib.sha256).hexdigest(), sig):
        raise _err(401, "auth")
    for k in [k for k, t in _seen.items() if now - t > SKEW * 2]:
        del _seen[k]
    if sig in _seen:
        raise _err(401, "replay")
    _seen[sig] = now
    return uid


async def check(g: discord.Guild, uid: int) -> tuple[bool, str]:
    """(مسموح؟، السبب) عشان اللوج يوضّح ليه سيرفر اتستبعد."""
    if g.owner_id == uid:
        return True, "owner"
    m = g.get_member(uid)
    if m is None:
        try:
            m = await g.fetch_member(uid)
        except discord.NotFound:
            return False, "المستخدم مش عضو في السيرفر ده"
        except discord.HTTPException as e:
            return False, f"فشل جلب العضو (HTTP {e.status})"
    p = m.guild_permissions
    if p.administrator or p.manage_guild:
        return True, "administrator" if p.administrator else "manage_guild"
    return False, "عضو بس: مفيش Administrator ولا Manage Server"


async def can_manage(g: discord.Guild, uid: int) -> bool:
    return (await check(g, uid))[0]


def register(app: web.Application, dash: "Dashboard") -> None:
    if len(SECRET) < 32:
        log.info("WebAPI: متوقف (حط WEB_API_SECRET بطول 32 حرف على الأقل في .env)")
        return

    def guarded(fn: Callable[[web.Request, discord.Guild], Awaitable[web.Response]]):
        async def handler(request: web.Request) -> web.Response:
            uid = await _auth(request)
            try:
                g = dash.bot.get_guild(int(request.match_info["gid"]))
            except ValueError:
                g = None
            if g is None or not await can_manage(g, uid):   # نفس الرد للحالتين عشان محدش يستكشف السيرفرات
                raise _err(403, "forbidden")
            log.info("WebAPI: user %s %s guild %s", uid, request.path.rsplit("/", 1)[-1], g.id)
            return await fn(request, g)
        return handler

    def _icon(g: discord.Guild) -> str | None:
        return g.icon.replace(size=128, format="png").url if g.icon else None

    def _is_admin(m: discord.Member, g: discord.Guild) -> bool:
        p = m.guild_permissions
        return g.owner_id == m.id or p.administrator or p.manage_guild

    async def guilds(request: web.Request) -> web.Response:
        """سيرفرات الأدمن بس (متوافق مع الواجهة القديمة)."""
        uid = await _auth(request)
        out, why = [], []
        for g in sorted(dash.bot.guilds, key=lambda x: x.member_count or 0, reverse=True):
            ok, reason = await check(g, uid)
            if ok:
                out.append({"id": str(g.id), "name": g.name, "members": g.member_count or 0, "icon": _icon(g)})
            else:
                why.append(f"{g.name} ({g.id}): {reason}")
        if not out:
            log.warning("WebAPI: المستخدم %s مالوش سيرفرات إدارة من %d سيرفر. الأسباب: %s", uid, len(dash.bot.guilds), " | ".join(why[:10]) or "البوت مش في أي سيرفر")
        return _json(out)

    async def me_all(request: web.Request) -> web.Response:
        """كل سيرفرات المستخدم (من الكاش، من غير أي طلب لديسكورد) + رصيده فيها بـ query واحدة."""
        uid = await _auth(request)
        rows = {r["guild_id"]: r for r in await dash.db.fetchall("SELECT guild_id, coins, bank, xp FROM members WHERE user_id=?", (uid,))}
        out = []
        for g in dash.bot.guilds:
            m = g.get_member(uid)
            if m is None:
                continue
            r = rows.get(g.id)
            out.append({"id": str(g.id), "name": g.name, "members": g.member_count or 0, "icon": _icon(g), "admin": bool(_is_admin(m, g)),
                        "coins": int(r["coins"]) if r else 0, "bank": int(r["bank"]) if r else 0, "xp": int(r["xp"]) if r else 0})
        out.sort(key=lambda x: (not x["admin"], -x["members"]))
        return _json({"currency": CURRENCY_NAME, "guilds": out})

    async def me_guild(request: web.Request) -> web.Response:
        """بيانات المستخدم نفسه في سيرفر واحد، كلها بالتوازي. أي عضو يشوف بياناته هو بس."""
        uid = await _auth(request)
        try:
            g = dash.bot.get_guild(int(request.match_info["gid"]))
        except ValueError:
            g = None
        m = g.get_member(uid) if g else None
        if g is None or m is None:
            raise _err(403, "forbidden")
        db, gid = dash.db, g.id

        async def row():
            return await db.fetchone("SELECT coins, bank, xp, messages FROM members WHERE guild_id=? AND user_id=?", (gid, uid))

        async def ranks():
            r = await row()
            if not r:
                return None
            xr = await db.fetchone("SELECT COUNT(*)+1 AS n FROM members WHERE guild_id=? AND xp>?", (gid, r["xp"]))
            wr = await db.fetchone("SELECT COUNT(*)+1 AS n FROM members WHERE guild_id=? AND coins+bank>?", (gid, r["coins"] + r["bank"]))
            tot = await db.fetchone("SELECT COUNT(*) AS n FROM members WHERE guild_id=?", (gid,))
            return r, xr["n"], wr["n"], tot["n"]

        async def history():
            try:
                rs = await db.fetchall("SELECT amount, reason AS kind, created_ts FROM ledger WHERE guild_id=? AND user_id=? ORDER BY created_ts DESC LIMIT 12", (gid, uid))
                return [{"amount": int(r["amount"]), "kind": str(r["kind"] or ""), "ts": int(r["created_ts"])} for r in rs]
            except Exception:
                log.exception("WebAPI: قراءة سجل المعاملات فشلت (أسماء أعمدة ledger)")
                return []

        async def kingdom():
            try:
                store = KingdomStore(db)
                kid = await store.id_of(gid, uid)
                st = await store.load(kid) if kid else None
                if not st:
                    return None
                k = st["k"]
                return {"name": k["name"], "pop": int(k.get("pop") or 0), "power": int(KL.total_power(st)), "army": int(sum(st["army"].values())),
                        "buildings": {key: int(v["level"]) for key, v in st["buildings"].items()}}
            except Exception:
                log.exception("WebAPI: قراءة المملكة فشلت")
                return None

        async def tickets():
            tk = dash.bot.get_cog("Tickets")
            if tk is None:
                return []
            try:
                rs = await db.fetchall("SELECT id, number, status, type_label FROM tickets WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 5", (gid, uid))
                return [{"number": r["number"], "status": r["status"], "type": r["type_label"]} for r in rs]
            except Exception:
                return []

        async def top():
            res = {}
            for key, sql in (("xp", "SELECT user_id, xp AS v FROM members WHERE guild_id=? ORDER BY xp DESC LIMIT 8"),
                             ("wealth", "SELECT user_id, coins+bank AS v FROM members WHERE guild_id=? ORDER BY v DESC LIMIT 8")):
                lst = []
                for r in await db.fetchall(sql, (gid,)):
                    mm = g.get_member(r["user_id"])
                    if mm is None or mm.bot or r["v"] <= 0:
                        continue
                    lst.append({"name": mm.display_name[:32], "value": int(r["v"]), "avatar": mm.display_avatar.replace(size=64, format="png").url, "me": mm.id == uid})
                    if len(lst) == 5:
                        break
                res[key] = lst
            return res

        rk, hist, kg, tks, tp = await asyncio.gather(ranks(), history(), kingdom(), tickets(), top())
        r, xr, wr, tot = rk if rk else ({"coins": 0, "bank": 0, "xp": 0, "messages": 0}, 0, 0, 0)
        return _json({"id": str(gid), "name": g.name, "icon": _icon(g), "admin": bool(_is_admin(m, g)), "currency": CURRENCY_NAME,
                      "coins": int(r["coins"]), "bank": int(r["bank"]), "xp": int(r["xp"]), "messages": int(r["messages"]),
                      "rank_xp": xr, "rank_wealth": wr, "registered": tot, "history": hist, "kingdom": kg, "tickets": tks, "top": tp})

    # ───────────── المتجر (أي عضو): الشراء بنفس دالة /buy (ذرّي ومعاه استرجاع) ─────────────
    def _member_ctx(request: web.Request, uid: int) -> tuple[discord.Guild, discord.Member]:
        try:
            g = dash.bot.get_guild(int(request.match_info["gid"]))
        except ValueError:
            g = None
        m = g.get_member(uid) if g else None
        if g is None or m is None or m.bot:
            raise _err(403, "forbidden")
        return g, m

    def _shop_cog():
        sh = dash.bot.get_cog("Shop")
        if sh is None:
            raise _err(503, "shop_unavailable")
        return sh

    def _plain(text: str, g: discord.Guild) -> str:
        """نص إيمبد → نص عادي للموقع (منشن بالاسم، من غير ماركداون)."""
        def mention(mt: re.Match) -> str:
            kind, i = mt.group(1).replace("@!", "@"), int(mt.group(2))
            if kind == "#":
                o = g.get_channel(i)
                return "#" + o.name if o else "#روم"
            if kind == "@&":
                o = g.get_role(i)
                return "@" + o.name if o else "@رتبة"
            o = g.get_member(i)
            return "@" + o.display_name if o else "@عضو"
        text = re.sub(r"<(@&|@!|@|#)(\d+)>", mention, text or "")
        return re.sub(r"\*\*|__|`|^-# ", "", text, flags=re.M).strip()[:900]

    async def shop_view(request: web.Request) -> web.Response:
        uid = await _auth(request)
        g, m = _member_ctx(request, uid)
        sh = _shop_cog()
        from pharaohs.shop.config import SHOP_KINDS, SHOP_TAX_PERCENT, SHOP_TEXT_KINDS
        from pharaohs.shop.helpers import shop_groups
        try:
            from pharaohs.cards.base import clean_name
        except Exception:
            clean_name = lambda x: x   # noqa: E731
        hit = _shop_cache.get(g.id)
        if hit and time.time() - hit[0] < 10:
            groups = hit[1]
        else:
            items = await sh.list_items(g.id)
            groups = []
            for key, title, sub in shop_groups(items):
                groups.append({"key": key, "name": clean_name(title) or str(title), "items": [{
                    "id": it["id"], "name": it["name"], "description": it["description"] or "", "price": int(it["price"]), "kind": it["kind"],
                    "emoji": SHOP_KINDS.get(it["kind"], "🎁"), "stock": it["stock"], "code": it["code"] or "",
                    "text_max": int(SHOP_TEXT_KINDS[it["kind"]][2]) if it["kind"] in SHOP_TEXT_KINDS else 0} for it in sub]})
            _shop_cache[g.id] = (time.time(), groups)
        row, inv = await asyncio.gather(dash.db.get_member(g.id, uid), dash.db.fetchall(
            "SELECT item_name, kind, COUNT(*) AS c, SUM(price) AS spent, SUM(status='pending') AS pending FROM shop_purchases "
            "WHERE guild_id=? AND user_id=? GROUP BY item_name, kind ORDER BY MAX(id) DESC LIMIT 25", (g.id, uid)))
        return _json({"currency": CURRENCY_NAME, "coins": int(row["coins"]), "tax": SHOP_TAX_PERCENT, "groups": groups,
                      "inventory": [{"name": r["item_name"], "emoji": SHOP_KINDS.get(r["kind"], "🎁"), "count": int(r["c"]), "spent": int(r["spent"] or 0),
                                     "pending": int(r["pending"] or 0)} for r in inv]})

    async def shop_buy(request: web.Request) -> web.Response:
        uid = await _auth(request)
        g, m = _member_ctx(request, uid)
        sh = _shop_cog()
        try:
            b = await request.json()
            item_id = int(b["item_id"])
        except Exception:
            return _json({"error": "bad body"}, 400)
        text = str(b.get("text") or "").strip()[:200] or None
        if await sh.get_item(g.id, item_id) is None:
            return _json({"error": "notfound"}, 404)
        log.info("WebAPI: user %s buy item %s in guild %s", uid, item_id, g.id)
        ok, res = await sh.purchase(g, m, item_id, extra=text, recipient=None, stage=None)   # نفس دالة /buy
        _shop_cache.pop(g.id, None)
        if isinstance(res, discord.Embed):
            msg = {"title": _plain(res.title or "", g)[:120], "description": _plain(res.description or "", g),
                   "fields": [{"name": _plain(f.name, g)[:80], "value": _plain(f.value, g)[:300]} for f in res.fields[:6]]}
        else:
            msg = {"title": "", "description": _plain(str(res), g), "fields": []}
        row = await dash.db.get_member(g.id, uid)
        return _json({"ok": bool(ok), "message": msg, "coins": int(row["coins"])})

    async def stats(request, g):      # إحصائيات + إعدادات الرومات + أنواع التذاكر في رد واحد (+ كاش قصير)
        hit = _stats_cache.get(g.id)
        if hit and time.time() - hit[0] < STATS_TTL:
            return _json(hit[1])
        resp = await dash._guild(request)
        data = json.loads(resp.body)
        data["currency"] = CURRENCY_NAME
        try:
            data["ticket_types"] = await types_list(g.id)
        except web.HTTPException:
            data["ticket_types"] = None
        _stats_cache[g.id] = (time.time(), data)
        return _json(data)

    async def channels(request, g):   # فيه فحص إن الروم تابع للسيرفر
        _stats_cache.pop(g.id, None)
        return await dash._set_channels(request)

    async def video(request, g):
        _stats_cache.pop(g.id, None)
        return await dash._set_video(request)

    def store():
        tk = dash.bot.get_cog("Tickets")
        if tk is None:
            raise _err(503, "tickets_unavailable")
        return tk.store

    async def types_list(gid: int) -> list[dict]:
        return [{k: t[k] for k in ("id", "label", "description", "emoji", "welcome")} for t in await store().types(gid)]

    async def types_view(gid: int) -> web.Response:
        _stats_cache.pop(gid, None)
        return _json(await types_list(gid))

    async def tt_get(request, g):
        return await types_view(g.id)

    async def tt_post(request, g):
        try:
            b = await request.json()
            act = str(b["action"])
        except Exception:
            return _json({"error": "bad body"}, 400)
        st = store()

        def s(k: str, n: int) -> str:
            return str(b.get(k) or "").strip()[:n]
        if act == "add":
            if not s("label", 80):
                return _json({"error": "label"}, 400)
            try:
                await st.add_type(g.id, s("label", 80), s("description", 100), s("emoji", 32), s("welcome", 1000))
            except ValueError:
                return _json({"error": "limit"}, 400)
            return await types_view(g.id)
        try:
            t = await st.get_type(int(b["id"]))
        except (KeyError, ValueError):
            return _json({"error": "bad body"}, 400)
        if not t or t["guild_id"] != g.id:
            return _json({"error": "notfound"}, 404)
        if act == "update":
            if not s("label", 80):
                return _json({"error": "label"}, 400)
            await st.update_type(t["id"], label=s("label", 80), description=s("description", 100), emoji=s("emoji", 32), welcome=s("welcome", 1000))
        elif act == "delete":
            await st.delete_type(t["id"])
        elif act == "move" and b.get("dir") in (-1, 1):
            await st.move_type(g.id, t["id"], int(b["dir"]))
        else:
            return _json({"error": "bad action"}, 400)
        return await types_view(g.id)

    app.router.add_get("/internal/guilds", guilds)
    app.router.add_get("/internal/me", me_all)
    app.router.add_get("/internal/me/{gid}", me_guild)
    app.router.add_get("/internal/shop/{gid}", shop_view)
    app.router.add_post("/internal/shop/{gid}/buy", shop_buy)
    app.router.add_get("/internal/guild/{gid}", guarded(stats))
    app.router.add_post("/internal/guild/{gid}/channels", guarded(channels))
    app.router.add_post("/internal/guild/{gid}/video", guarded(video))
    app.router.add_get("/internal/guild/{gid}/ticket-types", guarded(tt_get))
    app.router.add_post("/internal/guild/{gid}/ticket-types", guarded(tt_post))
    log.info("WebAPI: شغّال على /internal/* (توقيع HMAC)")

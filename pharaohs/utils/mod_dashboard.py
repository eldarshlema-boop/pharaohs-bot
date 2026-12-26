"""واجهة الإدارة للداشبورد: بيانات وتعديل إعدادات وحالات السيرفر (بتستخدمها أقسام «الإدارة» في الموقع).

التوصيل في dashboard.py (aiohttp): بعد ما تبني الـ app وقبل ما تشغّله:
    from pharaohs.utils.mod_dashboard import mount
    mount(app, self.bot, guard)   # guard = دالة async(request)->bool بنفس فحص الجلسة اللي عندك في باقي /api/guild
"""
from __future__ import annotations

import copy
import time
from typing import Any

from pharaohs.config.moderation import ACTIONS, STATEFUL_ACTIONS

MAXT = 28 * 86400
_LIMITS = {"spam": (("max_msgs", 2, 30), ("seconds", 2, 60)), "mentions": (("max", 2, 30),), "caps": (("pct", 30, 100),),
           "repeat": (("max_chars", 4, 50), ("max_words", 2, 30)), "emoji": (("max", 2, 50),)}


def _i(v: Any, lo: int, hi: int, d: int) -> int:
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return d


def _ids(v: Any, valid: set[int], limit: int = 25) -> list[int]:
    out: list[int] = []
    for x in v if isinstance(v, list) else []:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n in valid and n not in out:
            out.append(n)
    return out[:limit]


def _strs(v: Any, limit: int) -> list[str]:
    out: list[str] = []
    for x in v if isinstance(v, list) else []:
        t = str(x).strip().lower()[:60]
        if t and t not in out:
            out.append(t)
    return out[:limit]


def _store(bot):
    cog = bot.get_cog("Moderation")
    return cog.store if cog else None


async def overview(bot, guild) -> dict:
    store = _store(bot)
    if store is None:
        return {"available": False}
    gid, now = guild.id, int(time.time())
    s = copy.deepcopy(await store.settings(gid))
    s["log_channel_id"] = str(s["log_channel_id"]) if s["log_channel_id"] else None
    s["mod_roles"] = [str(x) for x in s["mod_roles"]]
    s["automod"]["exempt_roles"] = [str(x) for x in s["automod"]["exempt_roles"]]
    s["automod"]["exempt_channels"] = [str(x) for x in s["automod"]["exempt_channels"]]
    for k in ("images_only", "youtube_only"):
        s["automod"][k] = [str(x) for x in s["automod"].get(k, [])]
    return {"available": True, "settings": s,
            "roles": [{"id": str(r.id), "name": r.name} for r in reversed(guild.roles) if not r.is_default() and not r.managed],
            "stats": {"week": sum((await store.action_counts(gid, now - 7 * 86400)).values()),
                      "month": sum((await store.action_counts(gid, now - 30 * 86400)).values()),
                      "total": await store.count_cases(gid), "warns": await store.count_cases(gid, action="warn", active_only=True)}}


async def cases(bot, guild, body: dict):
    store = _store(bot)
    action = body.get("action") if body.get("action") in ACTIONS else None
    user = str(body.get("user") or "")
    uid, page, size = (int(user) if user.isdigit() else None), _i(body.get("page"), 0, 10**6, 0), 10
    total = await store.count_cases(guild.id, user_id=uid, action=action)
    rows = await store.list_cases(guild.id, user_id=uid, action=action, limit=size, offset=page * size)
    items = [{"case_id": c["case_id"], "user_id": str(c["user_id"]), "mod_id": str(c["mod_id"]), "name": (c["extra"] or {}).get("name", ""),
              "action": c["action"], "label": ACTIONS.get(c["action"], ("📌", c["action"]))[1], "icon": ACTIONS.get(c["action"], ("📌",))[0],
              "reason": c["reason"], "created_at": c["created_at"], "active": c["active"], "stateful": c["action"] in STATEFUL_ACTIONS,
              "duration": c["duration"]} for c in rows]
    return {"items": items, "total": total, "size": size}, 200


async def case_op(bot, guild, body: dict):
    store, cid, op = _store(bot), _i(body.get("case_id"), 1, 10**9, 0), body.get("op")
    case = await store.get_case(guild.id, cid)
    if case is None:
        return {"error": "notfound"}, 404
    if op == "reason":
        text = str(body.get("reason") or "").strip()[:500]
        if not text:
            return {"error": "reason"}, 400
        await store.update_case(guild.id, cid, reason=text)
    elif op == "unwarn" and case["action"] == "warn":
        await store.update_case(guild.id, cid, active=False)
    elif op == "delete":
        await store.delete_case(guild.id, cid)
    else:
        return {"error": "op"}, 400
    return {"ok": True}, 200


async def save(bot, guild, body: dict):
    store = _store(bot)
    s, n = copy.deepcopy(await store.settings(guild.id)), body.get("settings") or {}
    chans, roles = {c.id for c in guild.text_channels}, {r.id for r in guild.roles}
    lc = _ids([n.get("log_channel_id")], chans, 1)
    s["log_channel_id"] = lc[0] if lc else None
    s["mod_roles"] = _ids(n.get("mod_roles"), roles)
    s["dm_on_action"] = bool(n.get("dm_on_action"))
    s["warn_decay_days"] = _i(n.get("warn_decay_days"), 0, 365, 0)
    th, seen = [], set()
    for r in (n.get("warn_thresholds") or [])[:10]:
        c, a = _i(r.get("count"), 1, 50, 0), r.get("action")
        if c and c not in seen and a in ("timeout", "kick", "ban"):
            seen.add(c)
            th.append({"count": c, "action": a, "seconds": _i(r.get("seconds"), 60, MAXT, 3600) if a == "timeout" else None})
    s["warn_thresholds"] = sorted(th, key=lambda r: r["count"])
    am, nm = s["automod"], n.get("automod") or {}
    am["enabled"] = bool(nm.get("enabled"))
    am["exempt_roles"], am["exempt_channels"] = _ids(nm.get("exempt_roles"), roles), _ids(nm.get("exempt_channels"), chans)
    am["images_only"] = _ids(nm.get("images_only"), chans)
    am["youtube_only"] = [c for c in _ids(nm.get("youtube_only"), chans) if c not in am["images_only"]]   # الروم مينفعش يبقى الاتنين
    for k, r in am["rules"].items():
        nr = (nm.get("rules") or {}).get(k) or {}
        r["on"] = bool(nr.get("on"))
        if "punish" in r and nr.get("punish") in ("none", "warn", "timeout"):
            r["punish"] = nr["punish"]
        if "timeout" in r:
            r["timeout"] = _i(nr.get("timeout"), 60, MAXT, r["timeout"])
        for key, lo, hi in _LIMITS.get(k, ()):
            r[key] = _i(nr.get(key), lo, hi, r[key])
        if k == "badwords":
            r["words"] = _strs(nr.get("words"), 200)
        if k == "links":
            r["allow"] = _strs(nr.get("allow"), 50)
    rd, nr = s["raid"], n.get("raid") or {}
    rd["on"], rd["lockdown"] = bool(nr.get("on")), bool(nr.get("lockdown"))
    rd["joins"], rd["seconds"] = _i(nr.get("joins"), 3, 100, rd["joins"]), _i(nr.get("seconds"), 3, 120, rd["seconds"])
    rd["duration_min"], rd["min_account_age_days"] = _i(nr.get("duration_min"), 1, 1440, rd["duration_min"]), _i(nr.get("min_account_age_days"), 0, 365, 0)
    if nr.get("action") in ("kick", "timeout", "ban"):
        rd["action"] = nr["action"]
    await store.save_settings(guild.id, s)
    return await overview(bot, guild), 200


def mount(app, bot, guard, prefix: str = "/api") -> None:
    """بيسجّل 4 مسارات على aiohttp app: GET /mod و POST /mod/cases و /mod/case و /mod/settings."""
    from aiohttp import web

    def wrap(fn, has_body: bool):
        async def handler(request):
            ok = await guard(request)
            if ok is not True:   # الـ guard بيرجّع True، أو Response جاهز (401/403/503) نبعته زي ما هو
                return ok if isinstance(ok, web.StreamResponse) else web.json_response({"error": "auth"}, status=401)
            try:
                guild = bot.get_guild(int(request.match_info["gid"]))
            except ValueError:
                guild = None
            if guild is None or _store(bot) is None:
                return web.json_response({"error": "notfound"}, status=404)
            body = (await request.json()) if has_body else {}
            data, status = await fn(bot, guild, body)
            return web.json_response(data, status=status)
        return handler

    async def _ov(bot_, guild, _):
        return await overview(bot_, guild), 200

    base = prefix + "/guild/{gid}/mod"
    app.router.add_get(base, wrap(_ov, False))
    app.router.add_post(base + "/cases", wrap(cases, True))
    app.router.add_post(base + "/case", wrap(case_op, True))
    app.router.add_post(base + "/settings", wrap(save, True))

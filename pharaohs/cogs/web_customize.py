"""تخصيص كارت البروفايل من الموقع (تاب «تخصيص» في المتجر): الخلفية والإطار واللقب.

نفس منطق أوامر /background و /frame و /title في cogs/cosmetics.py، بس عن طريق الموقع (Netlify).
الطلبات جاية من netlify/functions/api.mjs موقّعة بـ WEB_API_SECRET:
    HMAC-SHA256( ts \\n nonce \\n METHOD \\n PATH \\n USER_ID \\n BODY )
والتحقق هنا بنفس الصيغة، مع نافذة زمنية 60 ثانية ومنع إعادة نفس الـ nonce.

المسارات:
    GET  /internal/shop/{gid}/customize   -> حالة التخصيص الحالية + اللي العضو شاريه
    POST /internal/shop/{gid}/customize   -> {"kind": "theme"|"frame"|"title", "value": "..."}
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from typing import TYPE_CHECKING, Any

import discord
from aiohttp import web

from pharaohs.cards.base import DEFAULT_THEME, FRAMES, THEMES, TITLE_MAX, clean_custom_text
from pharaohs.logsetup import log

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

SKEW = 60                      # أقصى فرق زمني مسموح (ثانية)
MIN_SECRET = 32
_seen: dict[str, float] = {}   # nonce -> وقت الاستلام (منع إعادة الإرسال)


def _json(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})


def _verify(request: web.Request, body: str) -> tuple[int | None, int]:
    """بيرجّع (user_id, 0) لو التوقيع سليم، وإلا (None, status)."""
    secret = os.getenv("WEB_API_SECRET", "")
    if len(secret) < MIN_SECRET:
        return None, 503
    try:
        h = request.headers
        ts, nonce, sig, uid = int(h["X-Timestamp"]), h["X-Nonce"], h["X-Signature"], h["X-User-Id"]
        user_id = int(uid)
    except (KeyError, ValueError):
        return None, 401
    now = time.time()
    if abs(now - ts) > SKEW or not (8 <= len(nonce) <= 64):
        return None, 401
    msg = f"{ts}\n{nonce}\n{request.method}\n{request.path}\n{uid}\n{body}"
    expected = hmac.new(secret.encode(), msg.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None, 401
    for k in [k for k, t in _seen.items() if now - t > SKEW * 2]:
        del _seen[k]
    if nonce in _seen:
        return None, 401
    _seen[nonce] = now
    return user_id, 0


async def _state(bot: "PharaohsBot", guild: discord.Guild, uid: int) -> dict:
    cos: Any = bot.get_cog("Cosmetics")
    gid = guild.id
    themes = await cos.owned_themes(gid, uid)
    frames = await cos.owned_frames(gid, uid)
    row = await bot.db.fetchone("SELECT active_theme, active_frame FROM members WHERE guild_id=? AND user_id=?", (gid, uid))
    trow = await bot.db.fetchone("SELECT text, until_ts FROM member_titles WHERE guild_id=? AND user_id=?", (gid, uid))
    title = None
    if trow and (trow["until_ts"] == 0 or trow["until_ts"] > int(time.time())):
        title = {"text": trow["text"] or "", "until": int(trow["until_ts"])}
    return {
        "theme": (row["active_theme"] if row else None) or "default",
        "themes": [{"key": t.key, "name": t.name, "emoji": t.emoji} for t in [DEFAULT_THEME, *(THEMES[k] for k in themes)]],
        "frame": (row["active_frame"] if row else None) or "none",
        "frames": [{"key": "none", "name": "من غير إطار", "emoji": "🚫"},
                   *({"key": k, "name": FRAMES[k].name, "emoji": FRAMES[k].emoji} for k in frames)],
        "title": title,
        "title_max": TITLE_MAX,
    }


async def _handle(request: web.Request, bot: "PharaohsBot") -> web.Response:
    raw = await request.text() if request.method == "POST" else ""
    uid, bad = _verify(request, raw)
    if uid is None:
        return _json({"error": "unauthorized"}, bad)
    try:
        guild = bot.get_guild(int(request.match_info["gid"]))
    except ValueError:
        guild = None
    member = guild.get_member(uid) if guild else None
    if guild is None or member is None:
        return _json({"error": "not_member"}, 404)
    cos: Any = bot.get_cog("Cosmetics")
    if cos is None:
        return _json({"error": "unavailable"}, 503)

    if request.method == "POST":
        try:
            body = json.loads(raw or "{}")
            kind, value = str(body["kind"]), str(body.get("value", "")).strip()
        except Exception:
            return _json({"error": "bad body"}, 400)
        gid, db = guild.id, bot.db
        if kind == "theme":
            if value != "default" and value not in await cos.owned_themes(gid, uid):
                return _json({"error": "not_owned"}, 400)
            await db.get_member(gid, uid)
            await db.execute("UPDATE members SET active_theme=? WHERE guild_id=? AND user_id=?",
                             (None if value == "default" else value, gid, uid))
        elif kind == "frame":
            if value != "none" and value not in await cos.owned_frames(gid, uid):
                return _json({"error": "not_owned"}, 400)
            await db.get_member(gid, uid)
            await db.execute("UPDATE members SET active_frame=? WHERE guild_id=? AND user_id=?",
                             (None if value == "none" else value, gid, uid))
        elif kind == "title":
            row = await db.fetchone("SELECT until_ts FROM member_titles WHERE guild_id=? AND user_id=?", (gid, uid))
            if not row or (row["until_ts"] != 0 and row["until_ts"] <= int(time.time())):
                return _json({"error": "no_title"}, 400)
            if value in ("", "-"):
                clean = ""
            else:
                clean, err = clean_custom_text(value, TITLE_MAX)
                if err:
                    return _json({"error": "bad_text", "message": str(err)}, 400)
            await db.execute("UPDATE member_titles SET text=? WHERE guild_id=? AND user_id=?", (clean, gid, uid))
        else:
            return _json({"error": "bad kind"}, 400)
        log.info("Web customize: guild %s user %s %s -> %s", gid, uid, kind, value[:40])
    return _json(await _state(bot, guild, uid))


def register(app: web.Application, bot: "PharaohsBot") -> None:
    async def handler(request: web.Request) -> web.Response:
        try:
            return await _handle(request, bot)
        except Exception:
            log.exception("Web customize crashed")
            return _json({"error": "server"}, 500)

    app.router.add_get("/internal/shop/{gid}/customize", handler)
    app.router.add_post("/internal/shop/{gid}/customize", handler)

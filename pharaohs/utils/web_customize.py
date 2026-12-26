"""تخصيص كارت البروفايل من الموقع (تاب «تخصيص» في المتجر): الخلفية والإطار واللقب.

نفس منطق أوامر /background و /frame و /title في cogs/cosmetics.py، بس عن طريق الموقع (Netlify).
الطلبات جاية من netlify/functions/api.mjs موقّعة بـ WEB_API_SECRET:
    HMAC-SHA256( ts \\n nonce \\n METHOD \\n PATH \\n USER_ID \\n BODY )
والتحقق هنا بنفس الصيغة، مع نافذة زمنية 60 ثانية ومنع إعادة نفس الـ nonce.

المسارات:
    GET  /internal/shop/{gid}/customize   -> حالة التخصيص الحالية + اللي العضو شاريه
    POST /internal/shop/{gid}/customize   -> {"kind": "theme"|"frame"|"title", "value": "..."}
                                            أو {"kind": "bg_preview"|"bg_image"|"bg_remove"} لخلفية الكارت
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import time
from typing import TYPE_CHECKING, Any

import discord
from aiohttp import web

from pharaohs.cogs.guild_approval import is_approved
from pharaohs.cards.base import DEFAULT_THEME, FRAMES, THEMES, TITLE_MAX, clean_custom_text
from pharaohs.db.schema import GLOBAL_GID
from pharaohs.cards.base import render_limited
from pharaohs.logsetup import log
from pharaohs.shop.config import CARD_IMAGE_MAX_BYTES, CARD_IMAGE_OPACITIES, CARD_IMAGE_REVIEW
from pharaohs.shop.helpers import process_card_image
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

SKEW = 60                      # أقصى فرق زمني مسموح (ثانية)
MIN_SECRET = 32
_seen: dict[str, float] = {}   # nonce -> وقت الاستلام (منع إعادة الإرسال)
_tasks: set = set()
_last_bg: dict[tuple[int, str], float] = {}   # مهلة بين طلبات رسم الكارت لكل عضو
BG_KINDS = ("bg_preview", "bg_image", "bg_remove")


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


def _bad(message: str, status: int = 400) -> web.Response:
    return _json({"error": "bg", "message": message}, status)


async def _send_review(bot: "PharaohsBot", guild: discord.Guild, member: discord.Member, processed: bytes) -> None:
    """نسخة لروم الإدارة للمراجعة."""
    uid = member.id
    try:
        ch = await bot.get_cog("Shop").orders_channel(guild)
        if ch is not None:
            ext = "png" if processed[:4] == b"\x89PNG" else "jpg"
            await ch.send(embed=make_embed("🖼️ صورة كارت جديدة للمراجعة (من الموقع)",
                                           f"{member.mention} (`{uid}`)\nلو مخالفة: `/shopadmin clearimage`", 0x3498DB),
                          file=discord.File(io.BytesIO(processed), filename=f"cardimage.{ext}"),
                          allowed_mentions=discord.AllowedMentions.none())
    except Exception:
        log.warning("Web background: review message failed", exc_info=True)


async def _background(bot: "PharaohsBot", guild: discord.Guild, member: discord.Member, kind: str, body: dict) -> web.Response:
    """خلفية الكارت من الموقع: نفس تخزين وشروط /cardimage (لازم تكون مشترية)."""
    db, uid = bot.db, member.id
    now = time.time()
    if now - _last_bg.get((uid, kind), 0) < 2:
        return _bad("استنى كام ثانية وجرب تاني.", 429)
    _last_bg[(uid, kind)] = now
    where = (GLOBAL_GID, uid)
    row = await db.fetchone("SELECT image, opacity FROM member_card_images WHERE guild_id=? AND user_id=?", where)
    if kind != "bg_preview" and row is None:
        return _bad("لازم تشتري «صورة شفافة على الكارت» من المتجر الأول.")
    processed = None
    if kind == "bg_remove":
        await db.execute("UPDATE member_card_images SET image=NULL, updated_ts=? WHERE guild_id=? AND user_id=?", (int(now), *where))
    elif kind == "bg_image":
        opacity = body.get("opacity")
        if opacity is not None and opacity not in CARD_IMAGE_OPACITIES:
            return _bad("درجة الشفافية مش صالحة.")
        if body.get("value"):
            try:
                raw = base64.b64decode(str(body["value"]), validate=True)
                if len(raw) > CARD_IMAGE_MAX_BYTES or not raw.startswith((b"\xff\xd8\xff", b"\x89PNG")):
                    return _bad("الصورة كبيرة أو صيغتها مش مدعومة.")
                processed = await render_limited(process_card_image, raw)
            except ValueError as e:
                return _bad(str(e))
            await db.execute("UPDATE member_card_images SET image=?, updated_ts=? WHERE guild_id=? AND user_id=?",
                             (processed, int(now), *where))
        if opacity is not None:
            await db.execute("UPDATE member_card_images SET opacity=? WHERE guild_id=? AND user_id=?", (opacity, *where))
        log.info("Web background: guild %s user %s", guild.id, uid)
    if processed is not None and CARD_IMAGE_REVIEW:
        task = asyncio.create_task(_send_review(bot, guild, member, processed))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    row = await db.fetchone("SELECT image, opacity FROM member_card_images WHERE guild_id=? AND user_id=?", where)
    card = None
    if kind != "bg_preview":   # الحفظ يرد فورًا، والموقع يطلب الكارت في طلب لوحده
        return _json({"owned": True, "has_image": bool(row and row["image"]), "opacity": row["opacity"] if row else None,
                      "opacities": list(CARD_IMAGE_OPACITIES), "card": None})
    try:   # لو الرسم فشل أو طوّل، حالة الشراء لازم ترجع برضه (Netlify بيقطع بعد 9 ثواني)
        payload = await asyncio.wait_for(bot.get_cog("MemberCommands").build_profile(guild, member), 6)
        f = payload.get("file")
        if f is not None:
            f.fp.seek(0)
            mime = "jpeg" if f.filename.endswith(("jpg", "jpeg")) else f.filename.rsplit(".", 1)[-1]
            card = f"data:image/{mime};base64," + base64.b64encode(f.fp.read()).decode()
    except Exception:
        log.warning("Web background: card preview failed", exc_info=True)
    return _json({"owned": row is not None, "has_image": bool(row and row["image"]),
                  "opacity": row["opacity"] if row else None, "opacities": list(CARD_IMAGE_OPACITIES), "card": card})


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
    if guild is None or member is None or not is_approved(guild.id):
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
        if kind in BG_KINDS:
            return await _background(bot, guild, member, kind, body)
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

"""مسارات /internal للموقع العام (Netlify): الإدارة + الاختصارات.

Netlify (api.mjs) بيوقّع كل طلب بـ HMAC-SHA256 بسرّ WEB_API_SECRET ويبعته للبوت على /internal/...
هنا بنتحقق من التوقيع (من غير ما نثق في أي حاجة تانية في الطلب)، وبنسمح بس لأونر السيرفر أو أدمن/صاحب «إدارة السيرفر»،
وبعدها بنستخدم نفس معالجات الداشبورد (mod_dashboard و text_shortcuts) من غير تكرار منطق.

التوصيل في dashboard.py (بعد ما تبني الـ app):
    from pharaohs.utils.web_internal import register as register_internal_mgmt
    register_internal_mgmt(app, self.bot)
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from typing import Awaitable, Callable

import discord
from aiohttp import web

SKEW = 120                     # أقصى فرق زمن مسموح بين Netlify والبوت (ثواني)
_UID = re.compile(r"\d{15,25}")
_seen: dict[str, float] = {}   # nonces اتستخدمت (حماية من إعادة إرسال نفس الطلب)


def _deny(status: int, code: str) -> web.Response:
    return web.json_response({"error": code}, status=status)


def _is_power(member: discord.Member) -> bool:
    try:
        from pharaohs.utils.permissions import is_power_admin
        return bool(is_power_admin(member))
    except Exception:
        return False


def make_guard(bot, secret: Callable[[], str] | None = None) -> Callable[..., Awaitable[object]]:
    get_secret = secret or (lambda: os.getenv("WEB_API_SECRET", ""))

    async def guard(request: web.Request):
        key = get_secret()
        if not key:
            return _deny(503, "disabled")
        h = request.headers
        uid, ts, nonce, sig = h.get("X-User-Id", ""), h.get("X-Timestamp", ""), h.get("X-Nonce", ""), h.get("X-Signature", "")
        if not (_UID.fullmatch(uid) and ts.isdigit() and 8 <= len(nonce) <= 64 and sig):
            return _deny(401, "bad_signature")
        now = time.time()
        if abs(now - int(ts)) > SKEW:
            return _deny(401, "expired")
        raw = (await request.read()).decode("utf-8", "replace")
        msg = f"{ts}\n{nonce}\n{request.method}\n{request.path}\n{uid}\n{raw}"
        if not hmac.compare_digest(hmac.new(key.encode(), msg.encode(), hashlib.sha256).hexdigest(), sig):
            return _deny(401, "bad_signature")
        for k in [k for k, t in _seen.items() if t < now]:
            del _seen[k]
        if (rk := f"{uid}:{nonce}") in _seen:
            return _deny(401, "replay")
        _seen[rk] = now + 2 * SKEW

        # التوقيع سليم = الطلب جاي من الموقع فعلاً. دلوقتي: المستخدم ده يقدر يدير السيرفر ده؟
        try:
            guild = bot.get_guild(int(request.match_info["gid"]))
        except (KeyError, ValueError):
            guild = None
        if guild is None:
            return _deny(404, "notfound")
        member = guild.get_member(int(uid))
        if member is None:
            try:
                member = await guild.fetch_member(int(uid))
            except discord.HTTPException:
                member = None
        if member is None:
            return _deny(403, "forbidden")
        perms = member.guild_permissions
        if not (member.id == guild.owner_id or perms.administrator or perms.manage_guild or _is_power(member)):
            return _deny(403, "forbidden")
        return True

    return guard


def register(app: web.Application, bot) -> None:
    from pharaohs.cogs.autoroles import mount as mount_autoroles
    from pharaohs.cogs.command_settings import mount as mount_commands
    from pharaohs.cogs.slowmode import mount as mount_slowmode
    from pharaohs.cogs.server_features import mount as mount_features
    from pharaohs.cogs.text_shortcuts import mount as mount_shortcuts
    from pharaohs.utils.mod_dashboard import mount as mount_mod

    guard = make_guard(bot)
    mount_mod(app, bot, guard, prefix="/internal")
    mount_shortcuts(app, bot, guard, prefix="/internal")
    mount_commands(app, bot, guard, prefix="/internal")
    mount_autoroles(app, bot, guard, prefix="/internal")
    mount_slowmode(app, bot, guard, prefix="/internal")
    mount_features(app, bot, guard, prefix="/internal")   # السجلات (والدعوات) من موقع Netlify

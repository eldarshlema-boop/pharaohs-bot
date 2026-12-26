"""الوضع البطيء (Slow mode) من الداشبورد: عرض مدة كل روم، وتغييرها لروم واحد أو لمجموعة رومات مرة واحدة.

الوضع البطيء بيتخزّن في ديسكورد نفسه (slowmode_delay بتاع الروم)، فمفيش داتابيز هنا.

التوصيل:
  bot.py        : from pharaohs.cogs.slowmode import Slowmode
                  await self.add_cog(Slowmode(self))   (قبل Dashboard)
  dashboard.py  : from pharaohs.cogs.slowmode import mount as mount_slowmode ; mount_slowmode(app, self.bot, guard[, prefix])
  web_internal  : نفس الـ mount بـ prefix="/internal" (للموقع على Netlify)

صلاحية البوت: «إدارة الرومات» (Manage Channels). أعضاء الإدارة (إدارة الرسائل/الرومات) مستثنيين من الوضع البطيء في ديسكورد نفسه.
"""
from __future__ import annotations

import asyncio

import discord
from discord.ext import commands

MAX_DELAY = 21600   # 6 ساعات: أقصى مدة بيسمح بيها ديسكورد
MAX_BATCH = 25      # أقصى عدد رومات في الطلب الواحد
REASON = "الوضع البطيء (من الداشبورد)"


def eligible(ch: object) -> bool:
    """الرومات اللي ديسكورد بيسمح فيها بوضع بطيء: الكتابية العادية وشات الرومات الصوتية (مش رومات الإعلانات)."""
    if isinstance(ch, discord.TextChannel):
        return not ch.is_news()
    return isinstance(ch, discord.VoiceChannel)


class Slowmode(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def apply(self, guild: discord.Guild, ids: list[int], delay: int) -> list[dict]:
        me = guild.me

        async def one(cid: int) -> dict:
            ch = guild.get_channel(cid)
            if ch is None or not eligible(ch):
                return {"id": str(cid), "ok": False, "error": "notfound"}
            if me is None or not ch.permissions_for(me).manage_channels:
                return {"id": str(cid), "ok": False, "error": "no_perm"}
            if (ch.slowmode_delay or 0) != delay:
                try:
                    await ch.edit(slowmode_delay=delay, reason=REASON)
                except discord.Forbidden:
                    return {"id": str(cid), "ok": False, "error": "no_perm"}
                except discord.HTTPException:
                    return {"id": str(cid), "ok": False, "error": "failed"}
            return {"id": str(cid), "ok": True, "delay": delay}

        return list(await asyncio.gather(*(one(c) for c in ids)))

    @staticmethod
    def view(guild: discord.Guild) -> dict:
        me = guild.me
        rows = []
        for ch in guild.channels:
            if not eligible(ch):
                continue
            cat = ch.category
            rows.append({"id": str(ch.id), "name": ch.name, "type": "voice" if isinstance(ch, discord.VoiceChannel) else "text",
                         "category": cat.name if cat else None, "delay": ch.slowmode_delay or 0,
                         "can_edit": bool(me and ch.permissions_for(me).manage_channels),
                         "_k": ((cat.position if cat else -1), ch.position)})
        rows.sort(key=lambda r: r["_k"])
        for r in rows:
            del r["_k"]
        return {"available": True, "channels": rows, "can_manage": bool(me and me.guild_permissions.manage_channels),
                "max": MAX_DELAY}


# ───────────────────────── واجهة الداشبورد ─────────────────────────
def mount(app, bot, guard, prefix: str = "/api") -> None:
    """GET /guild/{gid}/slowmode و POST /guild/{gid}/slowmode/set."""
    from aiohttp import web

    def wrap(fn, has_body: bool):
        async def handler(request):
            ok = await guard(request)
            if ok is not True:
                return ok if isinstance(ok, web.StreamResponse) else web.json_response({"error": "auth"}, status=401)
            try:
                guild = bot.get_guild(int(request.match_info["gid"]))
            except ValueError:
                guild = None
            cog = bot.get_cog("Slowmode")
            if guild is None or cog is None:
                return web.json_response({"error": "notfound"}, status=404)
            try:
                body = (await request.json()) if has_body else {}
            except ValueError:
                return web.json_response({"error": "bad request"}, status=400)
            data, status = await fn(cog, guild, body if isinstance(body, dict) else {})
            return web.json_response(data, status=status)
        return handler

    async def overview(cog: Slowmode, guild, _):
        return cog.view(guild), 200

    async def set_delay(cog: Slowmode, guild, body):
        try:
            delay = int(body.get("delay"))
        except (TypeError, ValueError):
            return {"error": "delay"}, 400
        if not 0 <= delay <= MAX_DELAY:
            return {"error": "delay"}, 400
        ids: list[int] = []
        for x in body.get("channels") if isinstance(body.get("channels"), list) else []:
            try:
                n = int(x)
            except (TypeError, ValueError):
                continue
            if n not in ids:
                ids.append(n)
        if not ids or len(ids) > MAX_BATCH:
            return {"error": "channels"}, 400
        return {"results": await cog.apply(guild, ids, delay)}, 200

    base = prefix + "/guild/{gid}/slowmode"
    app.router.add_get(base, wrap(overview, False))
    app.router.add_post(base + "/set", wrap(set_delay, True))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Slowmode(bot))

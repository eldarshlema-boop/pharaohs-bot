"""الرولات التلقائية (Auto Roles) لكل سيرفر، زي صفحة «الرولات التلقائية» في ProBot:
  • رولات بتتدّي لأي عضو جديد يدخل السيرفر.
  • رولات بتتدّي للبوتات الجديدة بس.
  • رتبة (أو أكتر) لرابط دعوة محدد: اللي يدخل من اللينك ده ياخد الرتبة.
  • مفتاح تشغيل/إيقاف للميزة كلها.

التوصيل:
  bot.py        : from pharaohs.cogs.autoroles import AutoRoles
                  await self.add_cog(AutoRoles(self))   (قبل Dashboard)
  dashboard.py  : from pharaohs.cogs.autoroles import mount as mount_autoroles ; mount_autoroles(app, self.bot, guard[, prefix])
  web_internal  : نفس الـ mount بـ prefix="/internal" (للموقع على Netlify)

صلاحيات البوت: «إدارة الرتب» (Manage Roles) وبرتبة أعلى من الرتب اللي هيدّيها،
و«إدارة السيرفر» (Manage Server) لو هتستخدم روابط الدعوة (عشان يعرف العضو دخل من أنهي لينك).
"""
from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Callable

import discord
from discord.ext import commands

from pharaohs.logsetup import log

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
MAX_ROLES = 15      # أقصى عدد رتب في كل قائمة
MAX_INVITES = 25    # أقصى عدد قواعد روابط دعوة لكل سيرفر
VANITY = "vanity"   # كود خاص للرابط المخصّص للسيرفر (discord.gg/اسم-السيرفر)
_CODE = re.compile(r"[A-Za-z0-9-]{2,32}")
DEFAULT: dict[str, Any] = {"enabled": True, "member_roles": [], "bot_roles": [], "invite_roles": {}}

SCHEMA = """
CREATE TABLE IF NOT EXISTS autoroles (
    guild_id     INTEGER PRIMARY KEY,
    enabled      INTEGER NOT NULL DEFAULT 1,
    member_roles TEXT    NOT NULL DEFAULT '[]',
    bot_roles    TEXT    NOT NULL DEFAULT '[]',
    invite_roles TEXT    NOT NULL DEFAULT '{}'
);
"""


def parse_code(raw: Any) -> str | None:
    """بيطلّع كود الدعوة من كود لوحده أو لينك كامل (discord.gg/xxx). None لو الشكل غلط."""
    s = str(raw or "").strip().split("?")[0].rstrip("/")
    s = s.rsplit("/", 1)[-1]
    return s if _CODE.fullmatch(s) else None


def _ids(v: Any, valid: set[int], limit: int = MAX_ROLES) -> list[int]:
    out: list[int] = []
    for x in v if isinstance(v, list) else []:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n in valid and n not in out:
            out.append(n)
    return out[:limit]


class AutoRoleStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._conn: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._cache: dict[int, dict] = {}

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        def _open() -> sqlite3.Connection:
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            conn.commit()
            return conn

        self._conn = await asyncio.to_thread(_open)

    async def close(self) -> None:
        if self._conn is not None:
            conn, self._conn = self._conn, None
            await asyncio.to_thread(conn.close)

    async def _run(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        if self._conn is None:
            raise RuntimeError("AutoRoleStore is not connected")
        async with self._lock:
            return await asyncio.to_thread(fn, self._conn)

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        try:
            inv = {str(k): [int(x) for x in v] for k, v in json.loads(r["invite_roles"]).items()}
        except (ValueError, TypeError, AttributeError):
            inv = {}
        return {"enabled": bool(r["enabled"]), "member_roles": [int(x) for x in json.loads(r["member_roles"])],
                "bot_roles": [int(x) for x in json.loads(r["bot_roles"])], "invite_roles": inv}

    async def get(self, guild_id: int) -> dict:
        cached = self._cache.get(guild_id)
        if cached is None:
            row = await self._run(lambda c: c.execute("SELECT * FROM autoroles WHERE guild_id=?", (guild_id,)).fetchone())
            cached = self._cache[guild_id] = self._row(row) if row else {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT.items()}
        return cached

    async def save(self, guild_id: int, cfg: dict) -> None:
        def run(c: sqlite3.Connection) -> None:
            c.execute("INSERT INTO autoroles (guild_id, enabled, member_roles, bot_roles, invite_roles) VALUES (?,?,?,?,?) "
                      "ON CONFLICT(guild_id) DO UPDATE SET enabled=excluded.enabled, member_roles=excluded.member_roles, "
                      "bot_roles=excluded.bot_roles, invite_roles=excluded.invite_roles",
                      (guild_id, int(cfg["enabled"]), json.dumps(cfg["member_roles"]), json.dumps(cfg["bot_roles"]), json.dumps(cfg["invite_roles"])))
            c.commit()

        await self._run(run)
        self._cache.pop(guild_id, None)


class AutoRoles(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.store = AutoRoleStore(DATA_DIR / "autoroles.sqlite3")
        self._invites: dict[int, dict[str, tuple[int, int]]] = {}   # guild -> {code: (uses, max_uses)}
        self._locks: dict[int, asyncio.Lock] = {}

    async def cog_load(self) -> None:
        await self.store.connect()

    async def cog_unload(self) -> None:
        await self.store.close()

    def _lock(self, guild_id: int) -> asyncio.Lock:
        return self._locks.setdefault(guild_id, asyncio.Lock())

    # ───── تتبّع الدعوات (بيشتغل بس للسيرفرات اللي فيها قواعد روابط دعوة) ─────
    @staticmethod
    def can_view_invites(guild: discord.Guild) -> bool:
        return guild.me is not None and guild.me.guild_permissions.manage_guild

    async def _fetch_invites(self, guild: discord.Guild) -> dict[str, tuple[int, int]] | None:
        if not self.can_view_invites(guild):
            return None
        try:
            invs = await guild.invites()
        except discord.HTTPException:
            return None
        snap = {i.code: (i.uses or 0, i.max_uses or 0) for i in invs}
        if "VANITY_URL" in guild.features:
            try:
                v = await guild.vanity_invite()
                if v is not None:
                    snap[VANITY] = (v.uses or 0, 0)
            except discord.HTTPException:
                pass
        return snap

    async def list_invites(self, guild: discord.Guild) -> list[dict] | None:
        """الدعوات الشغّالة دلوقتي (للعرض في الداشبورد). None لو البوت مالوش صلاحية يشوفها."""
        if not self.can_view_invites(guild):
            return None
        try:
            invs = await guild.invites()
        except discord.HTTPException:
            return None
        out = [{"code": i.code, "channel": getattr(i.channel, "name", None), "inviter": getattr(i.inviter, "name", None), "uses": i.uses or 0} for i in invs]
        out.sort(key=lambda x: -x["uses"])
        return out[:100]

    async def warm(self, guild: discord.Guild) -> None:
        """بيسجّل عدّاد استخدام كل دعوة دلوقتي (أساس المقارنة لما عضو يدخل)."""
        cfg = await self.store.get(guild.id)
        if not cfg["invite_roles"]:
            self._invites.pop(guild.id, None)
            return
        async with self._lock(guild.id):
            snap = await self._fetch_invites(guild)
            if snap is not None:
                self._invites[guild.id] = snap

    async def _used_invite(self, guild: discord.Guild) -> str | None:
        """الدعوة اللي العضو الجديد دخل منها: اللي عدّادها زاد بالظبط واحدة، أو دعوة خلصت استخداماتها واتمسحت.
        لو دخل أكتر من عضو في نفس اللحظة ممكن مانعرفش نفرّق بينهم (بنتجاهل بدل ما نغلط)."""
        async with self._lock(guild.id):
            before = self._invites.get(guild.id)
            now = await self._fetch_invites(guild)
            if now is None:
                return None
            self._invites[guild.id] = now
            if before is None:
                return None
            up = [c for c, (u, _m) in now.items() if u > before.get(c, (0, 0))[0]]
            if len(up) == 1:
                return up[0]
            if not up:
                gone = [c for c, (u, m) in before.items() if c not in now and m and u + 1 >= m]
                if len(gone) == 1:
                    return gone[0]
            return None

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        for guild in self.bot.guilds:
            try:
                await self.warm(guild)
            except RuntimeError:
                return

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self.warm(guild)

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        self._invites.pop(guild.id, None)

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite) -> None:
        gid = getattr(invite.guild, "id", None)
        if gid in self._invites:
            self._invites[gid][invite.code] = (invite.uses or 0, invite.max_uses or 0)

    # ───── إعطاء الرتب ─────
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        guild = member.guild
        try:
            cfg = await self.store.get(guild.id)
        except RuntimeError:
            return
        if not cfg["enabled"]:
            return
        ids = list(cfg["bot_roles"] if member.bot else cfg["member_roles"])
        if not member.bot and cfg["invite_roles"]:
            code = await self._used_invite(guild)
            for rid in cfg["invite_roles"].get(code or "", []):
                if rid not in ids:
                    ids.append(rid)
        await self._give(member, ids)

    async def _give(self, member: discord.Member, ids: list[int]) -> None:
        if not ids:
            return
        guild, me = member.guild, member.guild.me
        if me is None or not me.guild_permissions.manage_roles:
            log.warning("AutoRoles: البوت مالوش صلاحية «إدارة الرتب» في %s", guild.id)
            return
        roles: list[discord.Role] = []
        for rid in ids:
            r = guild.get_role(rid)
            if r is None or r.is_default() or r.managed or r in member.roles:
                continue
            if r >= me.top_role:
                log.warning("AutoRoles: الرتبة %s (%s) أعلى من رتبة البوت في %s", r.name, r.id, guild.id)
                continue
            roles.append(r)
        if not roles:
            return
        try:
            await member.add_roles(*roles, reason="الرولات التلقائية", atomic=False)
        except discord.HTTPException:
            log.warning("AutoRoles: فشل إعطاء الرتب للعضو %s في %s", member.id, guild.id)


# ───────────────────────── واجهة الداشبورد ─────────────────────────
def mount(app, bot, guard, prefix: str = "/api") -> None:
    """GET /guild/{gid}/autoroles و POST /guild/{gid}/autoroles/save."""
    from aiohttp import web

    def cog() -> AutoRoles | None:
        return bot.get_cog("AutoRoles")

    def wrap(fn, has_body: bool):
        async def handler(request):
            ok = await guard(request)
            if ok is not True:
                return ok if isinstance(ok, web.StreamResponse) else web.json_response({"error": "auth"}, status=401)
            try:
                guild = bot.get_guild(int(request.match_info["gid"]))
            except ValueError:
                guild = None
            c = cog()
            if guild is None or c is None:
                return web.json_response({"error": "notfound"}, status=404)
            try:
                body = (await request.json()) if has_body else {}
            except ValueError:
                return web.json_response({"error": "bad request"}, status=400)
            data, status = await fn(c, guild, body if isinstance(body, dict) else {})
            return web.json_response(data, status=status)
        return handler

    async def view(c: AutoRoles, guild: discord.Guild) -> dict:
        cfg = await c.store.get(guild.id)
        me = guild.me
        top = me.top_role if me else None
        existing = {r.id for r in guild.roles}
        keep = lambda ids: [str(i) for i in ids if i in existing]   # noqa: E731  (رتب اتمسحت بتتشال من العرض)
        invites = await c.list_invites(guild)
        return {
            "available": True, "enabled": cfg["enabled"],
            "member_roles": keep(cfg["member_roles"]), "bot_roles": keep(cfg["bot_roles"]),
            "invite_roles": [{"code": code, "roles": keep(ids)} for code, ids in cfg["invite_roles"].items()],
            "roles": [{"id": str(r.id), "name": r.name, "ok": bool(top and r < top)} for r in reversed(guild.roles) if not r.is_default() and not r.managed],
            "can_manage_roles": bool(me and me.guild_permissions.manage_roles),
            "invites_ok": invites is not None, "invites": invites or [],
            "vanity": "VANITY_URL" in guild.features,
            "limits": {"roles": MAX_ROLES, "invites": MAX_INVITES},
        }

    async def overview(c, guild, _):
        return await view(c, guild), 200

    async def save(c, guild, body):
        valid = {r.id for r in guild.roles if not r.is_default() and not r.managed}
        invites: dict[str, list[int]] = {}
        raw = body.get("invites") if isinstance(body.get("invites"), list) else []
        for it in raw[:MAX_INVITES]:
            if not isinstance(it, dict):
                continue
            code = VANITY if str(it.get("code", "")).strip().lower() == VANITY else parse_code(it.get("code"))
            if code is None:
                return {"error": "invite"}, 400
            if code in invites:
                return {"error": "duplicate"}, 400
            roles = _ids(it.get("roles"), valid)
            if not roles:
                return {"error": "invite_roles"}, 400
            invites[code] = roles
        cfg = {"enabled": bool(body.get("enabled", True)), "member_roles": _ids(body.get("member_roles"), valid),
               "bot_roles": _ids(body.get("bot_roles"), valid), "invite_roles": invites}
        await c.store.save(guild.id, cfg)
        await c.warm(guild)
        return await view(c, guild), 200

    base = prefix + "/guild/{gid}/autoroles"
    app.router.add_get(base, wrap(overview, False))
    app.router.add_post(base + "/save", wrap(save, True))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AutoRoles(bot))

"""إعدادات الأوامر لكل سيرفر (زي صفحة «الأوامر» في ProBot بس أحسن):
تشغيل/إيقاف أي أمر، رتب ورومات مسموحة وممنوعة، حذف الرد تلقائي، واختصارات نصية لأوامر الإدارة.

التوصيل:
  bot.py        : await self.add_cog(CommandSettings(self))  (قبل Dashboard)
                  وفي _tree_power_check:  gate = self.get_cog("CommandSettings"); if gate and not await gate.check(interaction): return False
  dashboard.py  : from pharaohs.cogs.command_settings import mount as mount_commands ; mount_commands(app, self.bot, guard[, prefix])
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Any, Callable

import discord
from discord import app_commands
from discord.ext import commands

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

# أوامر الإدارة النصية (بتتنفّذ بالكلام عن طريق الاختصارات): النوع -> (الاسم، الوصف)
TEXT_COMMANDS: dict[str, tuple[str, str]] = {
    "lock": ("قفل الشات", "يقفل الروم (الأعضاء مايقدروش يكتبوا)"),
    "unlock": ("فتح الشات", "يفتح الروم تاني"),
    "warn": ("تحذير", "تحذير عضو (بيتحسب في التصعيد التلقائي)"),
    "timeout": ("تايم اوت", "كتم عضو لمدة محددة"),
    "untimeout": ("فك الكتم", "فك الكتم عن عضو"),
    "kick": ("طرد", "طرد عضو من السيرفر"),
    "ban": ("حظر", "حظر عضو (دايم أو مؤقت)"),
    "unban": ("فك الحظر", "فك حظر عضو بالـ ID"),
    "addrole": ("إعطاء رتبة", "يدّي عضو رتبة"),
    "removerole": ("سحب رتبة", "يسحب رتبة من عضو"),
    "nick": ("تغيير اسم", "يغيّر اسم عضو في السيرفر"),
    "purge": ("مسح رسايل", "يمسح عدد من رسايل الروم"),
}
TEXT_CAT = "أوامر الإدارة بالكلام"
CATEGORY_LABELS = {
    "Moderation": "الإدارة", "ModConfig": "إعدادات الإدارة", "AutoMod": "الأتوماود", "AdminCommands": "الأونر", "AFK": "AFK", "AIChat": "الذكاء الاصطناعي",
    "Backup": "النسخ الاحتياطي", "Bank": "البنك", "Birthdays": "أعياد الميلاد", "BotLock": "قفل البوت", "BrainSolo": "ألعاب الذكاء", "SentenceChain": "سلسلة الكلمات",
    "Cosmetics": "التجميل", "Counting": "العدّ", "Economy": "الاقتصاد", "Events": "الفعاليات", "Farm": "المزرعة", "Games": "الألعاب", "GuildAvatar": "صورة السيرفر",
    "GroupGames": "الألعاب الجماعية", "Heist": "السرقة", "HelpCommand": "المساعدة", "History": "السجل", "Invest": "الاستثمار", "Invites": "الدعوات",
    "Journey": "الرحلات", "Kingdoms": "الممالك", "MemberCommands": "أوامر الأعضاء",
}
# أقسام تاب «الأوامر» في الداشبورد (الأوامر الإدارية أول قسم). بنصنّف حسب اسم الكاتيجوري (من CATEGORY_LABELS)،
# وأي كاتيجوري مش مكتوبة هنا بتروح لـ «أوامر أخرى». عدّل القوايم دي براحتك عشان تنقل أي أمر لقسم تاني.
GROUPS: list[tuple[str, str]] = [("admin", "الأوامر الإدارية"), ("economy", "الاقتصاد"), ("games", "الألعاب والترفيه"),
                                 ("community", "الأعضاء والمجتمع"), ("ai", "الذكاء الاصطناعي"), ("other", "أوامر أخرى")]
GROUP_LABELS: dict[str, list[str]] = {
    "admin": [TEXT_CAT, "الإدارة", "إعدادات الإدارة", "الأتوماود", "قفل البوت", "النسخ الاحتياطي", "صورة السيرفر"],
    "economy": ["الاقتصاد", "البنك", "الاستثمار", "السرقة", "المزرعة", "التجميل"],
    "games": ["الألعاب", "الألعاب الجماعية", "ألعاب الذكاء", "سلسلة الكلمات", "العدّ", "الممالك", "الرحلات", "الفعاليات"],
    "community": ["أوامر الأعضاء", "AFK", "أعياد الميلاد", "الدعوات", "السجل", "المساعدة"],
    "ai": ["الذكاء الاصطناعي"],
}
_GROUP_OF = {label: g for g, labels in GROUP_LABELS.items() for label in labels}


def group_of(label: str) -> str:
    return _GROUP_OF.get(label, "other")


DEFAULT = {"enabled": True, "allow_roles": [], "deny_roles": [], "allow_channels": [], "deny_channels": [], "reply_ttl": 0}
MESSAGES = {
    "disabled": "الأمر ده متعطّل في السيرفر ده.",
    "role_denied": "رتبتك مش مسموح ليها تستخدم الأمر ده.",
    "role_not_allowed": "الأمر ده متاح لرتب معيّنة بس.",
    "channel_denied": "الأمر ده ممنوع في الروم ده.",
    "channel_not_allowed": "الأمر ده بيشتغل في رومات معيّنة بس.",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS command_settings (
    guild_id       INTEGER NOT NULL,
    key            TEXT    NOT NULL,
    enabled        INTEGER NOT NULL DEFAULT 1,
    allow_roles    TEXT    NOT NULL DEFAULT '[]',
    deny_roles     TEXT    NOT NULL DEFAULT '[]',
    allow_channels TEXT    NOT NULL DEFAULT '[]',
    deny_channels  TEXT    NOT NULL DEFAULT '[]',
    reply_ttl      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, key)
);
"""


def channel_ids(ch: Any) -> set[int]:
    """الروم نفسه + الأب (للثريدات) + الكاتيجوري، عشان قيود الرومات تشتغل على الكاتيجوري كله."""
    return {x for x in (getattr(ch, "id", None), getattr(ch, "parent_id", None), getattr(ch, "category_id", None)) if x}


def evaluate(cfg: dict, member: discord.Member | None, here: set[int], bypass: bool) -> str | None:
    """بيرجّع كود المنع (من MESSAGES) أو None لو مسموح. الأونر/الأدمن (bypass) بيتخطّوا قيود الرتب والرومات بس مش التعطيل."""
    if not cfg["enabled"]:
        return "disabled"
    if bypass or member is None:
        return None
    roles = {r.id for r in member.roles}
    if cfg["deny_roles"] and roles & set(cfg["deny_roles"]):
        return "role_denied"
    if cfg["allow_roles"] and not roles & set(cfg["allow_roles"]):
        return "role_not_allowed"
    if cfg["deny_channels"] and here & set(cfg["deny_channels"]):
        return "channel_denied"
    if cfg["allow_channels"] and not here & set(cfg["allow_channels"]):
        return "channel_not_allowed"
    return None


class CommandStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._conn: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._cache: dict[int, dict[str, dict]] = {}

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
            raise RuntimeError("CommandStore is not connected")
        async with self._lock:
            return await asyncio.to_thread(fn, self._conn)

    async def all(self, guild_id: int) -> dict[str, dict]:
        cached = self._cache.get(guild_id)
        if cached is None:
            rows = await self._run(lambda c: c.execute("SELECT * FROM command_settings WHERE guild_id=?", (guild_id,)).fetchall())
            cached = self._cache[guild_id] = {r["key"]: {
                "enabled": bool(r["enabled"]), "allow_roles": json.loads(r["allow_roles"]), "deny_roles": json.loads(r["deny_roles"]),
                "allow_channels": json.loads(r["allow_channels"]), "deny_channels": json.loads(r["deny_channels"]), "reply_ttl": r["reply_ttl"]} for r in rows}
        return cached

    async def get(self, guild_id: int, key: str) -> dict:
        return (await self.all(guild_id)).get(key) or dict(DEFAULT)

    async def save(self, guild_id: int, key: str, cfg: dict) -> None:
        if cfg == DEFAULT:
            return await self.reset(guild_id, key)

        def run(c: sqlite3.Connection) -> None:
            c.execute("INSERT INTO command_settings (guild_id, key, enabled, allow_roles, deny_roles, allow_channels, deny_channels, reply_ttl) VALUES (?,?,?,?,?,?,?,?) "
                      "ON CONFLICT(guild_id, key) DO UPDATE SET enabled=excluded.enabled, allow_roles=excluded.allow_roles, deny_roles=excluded.deny_roles, "
                      "allow_channels=excluded.allow_channels, deny_channels=excluded.deny_channels, reply_ttl=excluded.reply_ttl",
                      (guild_id, key, int(cfg["enabled"]), json.dumps(cfg["allow_roles"]), json.dumps(cfg["deny_roles"]),
                       json.dumps(cfg["allow_channels"]), json.dumps(cfg["deny_channels"]), cfg["reply_ttl"]))
            c.commit()

        await self._run(run)
        self._cache.pop(guild_id, None)

    async def reset(self, guild_id: int, key: str) -> None:
        await self._run(lambda c: (c.execute("DELETE FROM command_settings WHERE guild_id=? AND key=?", (guild_id, key)), c.commit()))
        self._cache.pop(guild_id, None)

    async def bulk_enabled(self, guild_id: int, keys: list[str], enabled: bool) -> None:
        current = await self.all(guild_id)
        for k in keys:
            await self.save(guild_id, k, {**(current.get(k) or DEFAULT), "enabled": enabled})
            current = await self.all(guild_id)


def _is_power(member: Any) -> bool:
    try:
        from pharaohs.utils.permissions import is_power_admin
        return bool(is_power_admin(member))
    except Exception:
        return False


class CommandSettings(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.store = CommandStore(DATA_DIR / "command_settings.sqlite3")

    async def cog_load(self) -> None:
        await self.store.connect()

    async def cog_unload(self) -> None:
        await self.store.close()

    @staticmethod
    def _bypass(member: Any, guild: discord.Guild) -> bool:
        return member.id == guild.owner_id or bool(getattr(member.guild_permissions, "administrator", False))

    async def _deny(self, interaction: discord.Interaction, code: str) -> None:
        try:
            await interaction.response.send_message("❌ " + MESSAGES[code], ephemeral=True)
        except discord.HTTPException:
            pass

    async def check(self, interaction: discord.Interaction) -> bool:
        """بتتنده من الفحص العام لأوامر السلاش. False = اتمنع (والرد اتبعت)."""
        cmd = interaction.command
        if interaction.type is not discord.InteractionType.application_command or interaction.guild is None or cmd is None \
                or not isinstance(interaction.user, discord.Member):
            return True
        try:
            cfg = (await self.store.all(interaction.guild.id)).get("/" + cmd.qualified_name)
        except RuntimeError:
            return True
        if cfg is None or _is_power(interaction.user):
            return True
        code = evaluate(cfg, interaction.user, channel_ids(interaction.channel) or {interaction.channel_id} - {None}, self._bypass(interaction.user, interaction.guild))
        if code is None:
            return True
        await self._deny(interaction, code)
        return False

    async def text_allowed(self, message: discord.Message, kind: str) -> str | None:
        """للأوامر النصية: بيرجّع كود المنع أو None."""
        if not isinstance(message.author, discord.Member) or message.guild is None or _is_power(message.author):
            return None
        cfg = (await self.store.all(message.guild.id)).get("text:" + kind)
        if cfg is None:
            return None
        return evaluate(cfg, message.author, channel_ids(message.channel), self._bypass(message.author, message.guild))

    @commands.Cog.listener()
    async def on_app_command_completion(self, interaction: discord.Interaction, command: Any) -> None:
        if interaction.guild is None:
            return
        try:
            ttl = (await self.store.all(interaction.guild.id)).get("/" + command.qualified_name, {}).get("reply_ttl", 0)
        except RuntimeError:
            return
        if ttl:
            async def later() -> None:
                await asyncio.sleep(ttl)
                try:
                    await interaction.delete_original_response()
                except discord.HTTPException:
                    pass
            asyncio.create_task(later())


# ───────────────────────── واجهة الداشبورد ─────────────────────────
def catalog(bot) -> list[dict]:
    """كل الأوامر القابلة للتحكم: أوامر السلاش (من غير أوامر الأونر) + أوامر الإدارة النصية."""
    out: list[dict] = []
    for c in bot.tree.walk_commands():
        if not isinstance(c, app_commands.Command):
            continue
        root = c.root_parent or c
        if getattr(root, "default_permissions", None) is not None:   # أوامر الأونر (/admin ...) بتتحكم فيها لوحدها
            continue
        cog = getattr(c, "binding", None)
        name = getattr(cog, "qualified_name", None) or root.name
        out.append({"key": "/" + c.qualified_name, "name": "/" + c.qualified_name, "desc": c.description or "", "type": "slash",
                    "cat": CATEGORY_LABELS.get(name, name)})
    out.sort(key=lambda x: (x["cat"], x["key"]))
    out += [{"key": "text:" + k, "name": v[0], "desc": v[1], "type": "text", "kind": k, "cat": TEXT_CAT} for k, v in TEXT_COMMANDS.items()]
    return out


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


def mount(app, bot, guard, prefix: str = "/api") -> None:
    """GET /commands و POST /commands/save و /reset و /bulk."""
    from aiohttp import web

    def cog():
        return bot.get_cog("CommandSettings")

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

    def item_of(entry: dict, cfg: dict, shortcuts: dict) -> dict:
        s = lambda ids: [str(i) for i in ids]   # noqa: E731
        it = {**entry, "enabled": cfg["enabled"], "custom": cfg != DEFAULT, "allow_roles": s(cfg["allow_roles"]), "deny_roles": s(cfg["deny_roles"]),
              "allow_channels": s(cfg["allow_channels"]), "deny_channels": s(cfg["deny_channels"]), "reply_ttl": cfg["reply_ttl"]}
        if entry["type"] == "text":
            it["shortcuts"] = shortcuts.get(entry["kind"], [])
        return it

    async def shortcuts_of(guild) -> dict:
        sc = bot.get_cog("TextShortcuts")
        out: dict[str, list] = {}
        if sc is not None:
            for r in await sc.store.list(guild.id):
                if r["kind"] != "reply":
                    out.setdefault(r["kind"], []).append({"id": r["id"], "trigger": r["trigger"], "enabled": r["enabled"]})
        return out

    async def overview(c, guild, _):
        saved, sh = await c.store.all(guild.id), await shortcuts_of(guild)
        cats: dict[str, list] = {}
        for e in catalog(bot):
            cats.setdefault(e["cat"], []).append(item_of(e, saved.get(e["key"]) or dict(DEFAULT), sh))
        gi = {g: i for i, (g, _l) in enumerate(GROUPS)}
        ordered = sorted(cats.items(), key=lambda kv: (gi[group_of(kv[0])], 0 if kv[0] == TEXT_CAT else 1))   # sorted ثابت: الترتيب جوه القسم زي ما هو
        return {"available": True, "groups": [{"id": g, "label": l} for g, l in GROUPS],
                "categories": [{"id": k, "label": k, "group": group_of(k), "items": v} for k, v in ordered],
                "roles": [{"id": str(r.id), "name": r.name} for r in reversed(guild.roles) if not r.is_default() and not r.managed],
                "channels": [{"id": str(ch.id), "name": ch.name, "type": "category" if isinstance(ch, discord.CategoryChannel) else "voice" if isinstance(ch, discord.VoiceChannel) else "text"}
                             for ch in guild.channels if not isinstance(ch, discord.ForumChannel)]}, 200

    async def save(c, guild, body):
        entry = next((e for e in catalog(bot) if e["key"] == body.get("key")), None)
        if entry is None:
            return {"error": "notfound"}, 404
        roles, chans = {r.id for r in guild.roles}, {ch.id for ch in guild.channels}
        try:
            ttl = max(0, min(600, int(body.get("reply_ttl") or 0)))
        except (TypeError, ValueError):
            ttl = 0
        if 0 < ttl < 3:
            ttl = 3
        cfg = {"enabled": bool(body.get("enabled", True)), "allow_roles": _ids(body.get("allow_roles"), roles), "deny_roles": _ids(body.get("deny_roles"), roles),
               "allow_channels": _ids(body.get("allow_channels"), chans), "deny_channels": _ids(body.get("deny_channels"), chans),
               "reply_ttl": ttl if entry["type"] == "slash" else 0}
        await c.store.save(guild.id, entry["key"], cfg)
        return item_of(entry, cfg, await shortcuts_of(guild)), 200

    async def reset(c, guild, body):
        entry = next((e for e in catalog(bot) if e["key"] == body.get("key")), None)
        if entry is None:
            return {"error": "notfound"}, 404
        await c.store.reset(guild.id, entry["key"])
        return item_of(entry, dict(DEFAULT), await shortcuts_of(guild)), 200

    async def bulk(c, guild, body):
        valid = {e["key"] for e in catalog(bot)}
        keys = [k for k in (body.get("keys") if isinstance(body.get("keys"), list) else []) if k in valid][:200]
        if not keys:
            return {"error": "keys"}, 400
        await c.store.bulk_enabled(guild.id, keys, bool(body.get("enabled")))
        return {"ok": True}, 200

    base = prefix + "/guild/{gid}/commands"
    app.router.add_get(base, wrap(overview, False))
    app.router.add_post(base + "/save", wrap(save, True))
    app.router.add_post(base + "/reset", wrap(reset, True))
    app.router.add_post(base + "/bulk", wrap(bulk, True))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CommandSettings(bot))

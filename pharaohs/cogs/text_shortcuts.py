"""الاختصارات الكلامية: الأدمن بيعملها من الداشبورد (كلمة/جملة → رد نصي) والبوت بيرد لما حد يكتبها في السيرفر.

أنواع الاختصارات: رد نصي عادي، أو أوامر إدارة بالكلام (قفل/فتح الشات، تحذير، تايم اوت، فك الكتم، طرد، حظر، فك الحظر)
بتتنفّذ بنفس منطق أوامر /mod وبنفس الصلاحيات، ومبتشتغلش غير للإدارة (غير كده البوت بيتجاهلها).

التوصيل:
  bot.py        : await self.add_cog(TextShortcuts(self))
  dashboard.py  : from pharaohs.cogs.text_shortcuts import mount as mount_shortcuts
                  mount_shortcuts(app, self.bot, guard)
"""
from __future__ import annotations

import asyncio
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

import discord
from discord.ext import commands

from pharaohs.config.moderation import MAX_TIMEOUT
from pharaohs.logsetup import log
from pharaohs.utils.modtools import case_embed, error_embed, has_staff_access, hierarchy_error, parse_duration

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

MAX_PER_GUILD = 50
MAX_TRIGGER = 50
MAX_RESPONSE = 1500
MATCHES = ("exact", "starts", "contains")
MODES = ("reply", "send")
KINDS = ("reply", "lock", "unlock", "warn", "timeout", "untimeout", "kick", "ban", "unban", "addrole", "removerole", "nick", "purge")
# النوع -> (الصلاحية المطلوبة، هل رتبة الإدارة كافية) — زي أوامر /mod بالظبط
_PERMS = {"lock": ("manage_channels", True), "unlock": ("manage_channels", True), "warn": ("moderate_members", True),
          "timeout": ("moderate_members", True), "untimeout": ("moderate_members", True), "kick": ("kick_members", True),
          "ban": ("ban_members", False), "unban": ("ban_members", False),
          "addrole": ("manage_roles", False), "removerole": ("manage_roles", False), "nick": ("manage_nicknames", True),
          "purge": ("manage_messages", True)}
_NO_PINGS = discord.AllowedMentions.none()
_USER_PING = re.compile(r"<@!?(\d{15,22})>")
_ROLE_PING_ID = re.compile(r"<@&(\d{15,22})>")
_EVERYONE_PING = re.compile(r"@(?:everyone|here)\b")


def _real_mentions(template: str, message: discord.Message) -> discord.AllowedMentions:
    """المنشن المكتوب في رد الاختصار يبقى حقيقي (إشعار فعلي) لأي عضو/رتبة الأدمن كتبهم في القالب + صاحب الرسالة.

    الـ IDs بتتاخد من القالب الأصلي قبل التعويض، عشان اسم عضو فيه <@..> أو @everyone مينفعش يعمل منشن.
    @everyone و@here بيشتغلوا بس لو مكتوبين في القالب، وقيَم المتغيرات ({name}/{server}) بتتعقّم في _fill.
    """
    users = {message.author.id} | {int(i) for i in _USER_PING.findall(template)}
    roles = {int(i) for i in _ROLE_PING_ID.findall(template)}
    everyone = bool(_EVERYONE_PING.search(template))   # @everyone / @here مكتوبين في القالب نفسه
    return discord.AllowedMentions(everyone=everyone, users=[discord.Object(id=i) for i in users],
                                   roles=[discord.Object(id=i) for i in roles], replied_user=False)


def _plain(embeds: "discord.Embed | list[discord.Embed]") -> str:
    """يحوّل الإمبد لرسالة عادية (الرد على أوامر الإدارة بالكلام بقى نص مش إمبد)."""
    out: list[str] = []
    for e in (embeds if isinstance(embeds, list) else [embeds]):
        lines: list[str] = []
        if e.title:
            lines.append(f"**{e.title}**")
        if e.description:
            lines.append(e.description)
        for fl in e.fields:
            lines.append(f"**{fl.name}:** {fl.value}".replace("\n", " — ") if "```" not in str(fl.value) else f"**{fl.name}:**\n{fl.value}")
        if e.footer and e.footer.text:
            lines.append(f"-# {e.footer.text}")
        out.append("\n".join(lines))
    return "\n\n".join(out)[:2000]
_USER_ARG = re.compile(r"<@!?(\d{15,22})>|(\d{15,22})")
_CHAN_ARG = re.compile(r"<#\d+>")

SCHEMA = """
CREATE TABLE IF NOT EXISTS text_shortcuts (
    guild_id       INTEGER NOT NULL,
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger        TEXT    NOT NULL,
    norm           TEXT    NOT NULL,
    response       TEXT    NOT NULL,
    kind           TEXT    NOT NULL DEFAULT 'reply',
    match          TEXT    NOT NULL DEFAULT 'exact',
    mode           TEXT    NOT NULL DEFAULT 'reply',
    delete_trigger INTEGER NOT NULL DEFAULT 0,
    cooldown       INTEGER NOT NULL DEFAULT 5,
    enabled        INTEGER NOT NULL DEFAULT 1,
    uses           INTEGER NOT NULL DEFAULT 0,
    created_by     INTEGER NOT NULL DEFAULT 0,
    created_at     INTEGER NOT NULL,
    UNIQUE (guild_id, norm)
);
CREATE INDEX IF NOT EXISTS idx_sc_guild ON text_shortcuts (guild_id, enabled);
"""

_TASHKEEL = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    """توحيد النص للمقارنة: حروف صغيرة، من غير تشكيل/تطويل، مسافات موحّدة، وأشكال الألف والياء."""
    t = _TASHKEEL.sub("", str(text)).casefold()
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    return _SPACES.sub(" ", t).strip()


def _fill(text: str, message: discord.Message) -> str:
    """متغيرات الرد: {user} منشن العضو، {name} اسمه، {server} اسم السيرفر، {channel} الروم."""
    def safe(v: str) -> str:   # يكسر أي منشن جاي من اسم العضو/السيرفر بحرف غير مرئي
        return v.replace("@", "@\u200b").replace("<@", "<\u200b@")

    return (text.replace("{user}", message.author.mention).replace("{name}", safe(message.author.display_name))
            .replace("{server}", safe(message.guild.name) if message.guild else "").replace("{channel}", getattr(message.channel, "mention", "")))


def _row(r: sqlite3.Row) -> dict:
    return {"id": r["id"], "trigger": r["trigger"], "response": r["response"], "kind": r["kind"], "match": r["match"], "mode": r["mode"],
            "delete_trigger": bool(r["delete_trigger"]), "cooldown": r["cooldown"], "enabled": bool(r["enabled"]),
            "uses": r["uses"], "created_at": r["created_at"]}


class ShortcutStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._conn: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._cache: dict[int, list[dict]] = {}

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        def _open() -> sqlite3.Connection:
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            if "kind" not in {r["name"] for r in conn.execute("PRAGMA table_info(text_shortcuts)")}:   # ترقية قاعدة قديمة
                conn.execute("ALTER TABLE text_shortcuts ADD COLUMN kind TEXT NOT NULL DEFAULT 'reply'")
            conn.commit()
            return conn

        self._conn = await asyncio.to_thread(_open)

    async def close(self) -> None:
        if self._conn is not None:
            conn, self._conn = self._conn, None
            await asyncio.to_thread(conn.close)

    async def _run(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        if self._conn is None:
            raise RuntimeError("ShortcutStore is not connected")
        async with self._lock:
            return await asyncio.to_thread(fn, self._conn)

    async def list(self, guild_id: int) -> list[dict]:
        cached = self._cache.get(guild_id)
        if cached is None:
            rows = await self._run(lambda c: c.execute(
                "SELECT * FROM text_shortcuts WHERE guild_id=? ORDER BY id DESC", (guild_id,)).fetchall())
            cached = self._cache[guild_id] = [_row(r) | {"norm": r["norm"]} for r in rows]
        return cached

    async def count(self, guild_id: int) -> int:
        return len(await self.list(guild_id))

    async def save(self, guild_id: int, sid: int | None, data: dict, user_id: int) -> tuple[bool, str]:
        norm = normalize(data["trigger"])

        def run(c: sqlite3.Connection) -> tuple[bool, str]:
            dup = c.execute("SELECT id FROM text_shortcuts WHERE guild_id=? AND norm=?", (guild_id, norm)).fetchone()
            if dup is not None and dup["id"] != sid:
                return False, "duplicate"
            if sid is None:
                n = c.execute("SELECT COUNT(*) FROM text_shortcuts WHERE guild_id=?", (guild_id,)).fetchone()[0]
                if n >= MAX_PER_GUILD:
                    return False, "limit"
                c.execute("INSERT INTO text_shortcuts (guild_id, trigger, norm, response, kind, match, mode, delete_trigger, cooldown, enabled, created_by, created_at) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (guild_id, data["trigger"], norm, data["response"], data["kind"], data["match"], data["mode"], int(data["delete_trigger"]),
                           data["cooldown"], int(data["enabled"]), user_id, int(time.time())))
            else:
                cur = c.execute("UPDATE text_shortcuts SET trigger=?, norm=?, response=?, kind=?, match=?, mode=?, delete_trigger=?, cooldown=?, enabled=? "
                                "WHERE guild_id=? AND id=?",
                                (data["trigger"], norm, data["response"], data["kind"], data["match"], data["mode"], int(data["delete_trigger"]),
                                 data["cooldown"], int(data["enabled"]), guild_id, sid))
                if cur.rowcount == 0:
                    return False, "notfound"
            c.commit()
            return True, ""

        ok, err = await self._run(run)
        self._cache.pop(guild_id, None)
        return ok, err

    async def set_enabled(self, guild_id: int, sid: int, enabled: bool) -> bool:
        n = await self._run(lambda c: (lambda cur: (c.commit(), cur.rowcount)[1])(
            c.execute("UPDATE text_shortcuts SET enabled=? WHERE guild_id=? AND id=?", (int(enabled), guild_id, sid))))
        self._cache.pop(guild_id, None)
        return bool(n)

    async def delete(self, guild_id: int, sid: int) -> bool:
        n = await self._run(lambda c: (lambda cur: (c.commit(), cur.rowcount)[1])(
            c.execute("DELETE FROM text_shortcuts WHERE guild_id=? AND id=?", (guild_id, sid))))
        self._cache.pop(guild_id, None)
        return bool(n)

    async def hit(self, guild_id: int, sid: int) -> None:
        await self._run(lambda c: (c.execute("UPDATE text_shortcuts SET uses=uses+1 WHERE guild_id=? AND id=?", (guild_id, sid)), c.commit()))
        for item in self._cache.get(guild_id, []):
            if item["id"] == sid:
                item["uses"] += 1


class TextShortcuts(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.store = ShortcutStore(Path(os.getenv("DB_PATH", "pharaohs.db")).resolve().parent / "shortcuts.sqlite3")
        self._last: dict[tuple[int, int, int], float] = {}

    async def cog_load(self) -> None:
        await self.store.connect()

    async def cog_unload(self) -> None:
        await self.store.close()

    @staticmethod
    def _matches(item: dict, text: str) -> bool:
        key = item["norm"]
        if item.get("kind", "reply") != "reply":   # أوامر الإدارة: الاختصار لازم يبقى أول كلمات الرسالة بالظبط
            n = len(key.split())
            return " ".join(text.split()[:n]) == key
        if item["match"] == "exact":
            return text == key
        if item["match"] == "starts":
            return text == key or text.startswith(key + " ") or (not key[-1:].isalnum() and text.startswith(key))
        return key in text

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not message.content:
            return
        if not getattr(self.bot, "powered", True):
            return
        try:
            items = [i for i in await self.store.list(message.guild.id) if i["enabled"]]
        except RuntimeError:
            return
        if not items:
            return
        text = normalize(message.content)
        # الأطول الأول: لو اختصارين متطابقين ناخد الأدق
        hit = next((i for i in sorted(items, key=lambda i: len(i["norm"]), reverse=True) if self._matches(i, text)), None)
        if hit is None:
            return
        if hit.get("kind", "reply") != "reply":
            await self._command(message, hit)
            return
        now = time.monotonic()
        key = (message.guild.id, hit["id"], message.channel.id)
        if hit["cooldown"] and now - self._last.get(key, 0.0) < hit["cooldown"]:
            return
        self._last[key] = now
        if len(self._last) > 5000:
            self._last = {k: v for k, v in self._last.items() if now - v < 600}
        out = _fill(hit["response"], message)[:2000]
        mentions = _real_mentions(hit["response"], message)
        try:
            if hit["mode"] == "reply":
                await message.reply(out, mention_author=False, allowed_mentions=mentions)
            else:
                await message.channel.send(out, allowed_mentions=mentions)
            if hit["delete_trigger"]:
                try:
                    await message.delete()
                except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                    pass
            await self.store.hit(message.guild.id, hit["id"])
        except (discord.Forbidden, discord.HTTPException):
            log.warning("Shortcut %s: couldn't reply in channel %s", hit["id"], message.channel.id)

    # ───── أوامر الإدارة بالكلام ─────
    async def _command(self, message: discord.Message, item: dict) -> None:
        mod = self.bot.get_cog("Moderation")
        guild, author, kind = message.guild, message.author, item["kind"]
        if mod is None or guild is None or not isinstance(author, discord.Member):
            return
        perm, role_ok = _PERMS[kind]
        st = await mod.store.settings(guild.id)
        if not has_staff_access(author, perm, st, allow_mod_role=role_ok):
            return   # مش إدارة: نتجاهل من غير ما نكشف إن الكلمة دي أمر
        args = message.content.split()[len(item["norm"].split()):]

        async def say(embed: discord.Embed | list[discord.Embed]) -> None:
            embeds = embed if isinstance(embed, list) else [embed]
            try:
                await message.reply(_plain(embeds), mention_author=False,
                                    allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False))
            except discord.HTTPException:
                pass

        gate = self.bot.get_cog("CommandSettings")   # تعطيل/قيود الأمر من صفحة «الأوامر»
        if gate is not None and (code := await gate.text_allowed(message, kind)):
            from pharaohs.cogs.command_settings import MESSAGES
            return await say(error_embed(MESSAGES[code]))
        try:
            await self._do_command(mod, message, item, st, args, say)
        except discord.Forbidden:
            await say(error_embed("البوت معندوش صلاحية ينفّذ ده هنا."))
        except Exception:
            log.exception("Shortcut command %s failed", kind)
            await say(error_embed("حصل خطأ وانا بنفّذ الأمر."))
        else:
            if item["delete_trigger"]:
                try:
                    await message.delete()
                except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                    pass
            await self.store.hit(guild.id, item["id"])

    async def _target(self, message: discord.Message, args: list[str], raw_ids: bool = True) -> tuple[int | None, list[str]]:
        """العضو المستهدف: منشن أو ID في الرسالة، وإلا صاحب الرسالة اللي بنرد عليها. بيرجّع (id, باقي الكلام)."""
        for i, a in enumerate(args):
            m = _USER_ARG.fullmatch(a)
            if m and (raw_ids or m.group(1)):
                return int(m.group(1) or m.group(2)), args[:i] + args[i + 1:]
        ref = message.reference
        if ref is not None:
            msg = ref.resolved if isinstance(ref.resolved, discord.Message) else None
            if msg is None and ref.message_id:
                try:
                    msg = await message.channel.fetch_message(ref.message_id)
                except discord.HTTPException:
                    msg = None
            if msg is not None:
                return msg.author.id, args
        return None, args

    async def _do_command(self, mod, message: discord.Message, item: dict, st: dict, args: list[str], say) -> None:
        guild, author, kind = message.guild, message.author, item["kind"]
        if kind in ("lock", "unlock"):
            channel = message.channel_mentions[0] if message.channel_mentions else message.channel
            if not isinstance(channel, discord.TextChannel):
                return await say(error_embed("لازم تبقى قناة كتابية."))
            reason = " ".join(a for a in args if not _CHAN_ARG.fullmatch(a)).strip() or "بدون سبب"
            locked = kind == "lock"
            await mod._set_lock(channel, locked, f"[{author}] {reason}"[:512])
            verb = "🔒 اتقفلت" if locked else "🔓 اتفتحت"
            await say(discord.Embed(description=f"{verb} {channel.mention}\n**السبب:** {reason}", color=0x7F8C8D))
            await mod.log(guild, discord.Embed(description=f"{verb} {channel.mention} بواسطة {author.mention} — {reason}", color=0x7F8C8D), st)
            return
        if kind == "purge":
            return await self._purge_command(mod, message, st, args)
        if kind in ("addrole", "removerole", "nick"):
            return await self._profile_command(mod, message, kind, st, args, say)
        tid, rest = await self._target(message, args)
        if tid is None:
            return await say(error_embed("منشن العضو أو اكتب الـ ID بتاعه أو اعمل ريبلاي على رسالته."))
        member = guild.get_member(tid)
        if member is None and kind in ("warn", "timeout", "untimeout", "kick"):
            return await say(error_embed("العضو ده مش موجود في السيرفر."))
        if kind in ("warn", "timeout", "kick", "ban") and (err := hierarchy_error(guild, author, member, tid)):
            return await say(error_embed(err))
        reason_of = lambda words: " ".join(words).strip() or "بدون سبب"   # noqa: E731
        if kind == "unban":
            case, err = await mod._unban(guild, tid, author, reason_of(rest), st)
            return await say(case_embed(case) if case else error_embed(err or "؟"))
        if kind == "untimeout":
            if member.timed_out_until is None:
                return await say(error_embed("العضو ده مش مكتوم."))
            case, err = await mod._untimeout(guild, member, author, reason_of(rest), st)
            return await say(case_embed(case) if case else error_embed(err or "؟"))
        action, seconds = kind, None
        if kind == "timeout":
            seconds = parse_duration(rest[0]) if rest else None
            if not seconds or seconds > MAX_TIMEOUT:
                return await say(error_embed("اكتب المدة بعد العضو: `30m` أو `2h` أو `1d` (أقصى مدة 28 يوم)."))
            rest = rest[1:]
        elif kind == "ban" and rest and not rest[0].isdigit() and (sec := parse_duration(rest[0])):
            action, seconds, rest = "tempban", sec, rest[1:]   # مدة اختيارية للحظر المؤقت
        target = member or await self.bot.fetch_user(tid)
        case, err = await mod._execute(guild, target, author, action, reason_of(rest), seconds=seconds, settings=st)
        if err:
            return await say(error_embed(err))
        embeds = [case_embed(case)]
        if kind == "warn":
            embeds[0].set_footer(text=f"التحذيرات النشطة: {await mod.store.active_warns(guild.id, tid)}")
            esc = await mod._escalate(guild, member, st)
            if esc:
                e = case_embed(esc)
                e.title = f"⚡ تصعيد تلقائي • {e.title}"
                embeds.append(e)
        await say(embeds)

    async def _profile_command(self, mod, message: discord.Message, kind: str, st: dict, args: list[str], say) -> None:
        """إعطاء/سحب رتبة وتغيير الاسم."""
        guild, author = message.guild, message.author
        # لو الأمر ريبلاي، الأرقام الـ ID العارية بتتفهم كـ ID رتبة مش عضو
        tid, rest = await self._target(message, args, raw_ids=message.reference is None)
        if tid is None:
            return await say(error_embed("منشن العضو أو اكتب الـ ID بتاعه أو اعمل ريبلاي على رسالته."))
        member = guild.get_member(tid)
        if member is None:
            return await say(error_embed("العضو ده مش موجود في السيرفر."))
        if (err := hierarchy_error(guild, author, member, tid)):
            return await say(error_embed(err))
        if kind == "nick":
            name = " ".join(rest).strip()
            if len(name) > 32:
                return await say(error_embed("الاسم أطول من 32 حرف."))
            await member.edit(nick=name or None, reason=f"[{author}] تغيير اسم"[:512])
            text = f"✏️ اتغيّر اسم {member.mention} إلى **{name}**" if name else f"✏️ اترجّع اسم {member.mention} للأصلي"
        else:
            # أي عدد رتب: منشن أو ID، ولو مفيش فأسماء مفصولة بفاصلة
            line = " ".join(rest)
            found = re.findall(r"<@&(\d{15,22})>|(?<![\d<@&])(\d{15,22})(?![\d>])", line)
            roles = [guild.get_role(int(x or y)) for x, y in found]
            reason = " ".join(re.sub(r"<@&\d+>|\b\d{15,22}\b", " ", line).split())
            missing: list[str] = []
            if not found:
                by_name = {normalize(r.name): r for r in guild.roles}
                for name in filter(None, (n.strip() for n in re.split(r"[,،]", line))):
                    role = by_name.get(normalize(name))
                    roles.append(role) if role else missing.append(name)
                reason = ""
            roles = list(dict.fromkeys(r for r in roles if r is not None))[:20]
            if not roles:
                return await say(error_embed("الرتبة مش موجودة. منشن الرتب بعد العضو، أو اكتب أساميها وبينها فاصلة."))
            adding = kind == "addrole"
            ok: list[discord.Role] = []
            skipped = [f"{n}: مش موجودة" for n in missing]
            for role in roles:
                if role.is_default() or role.managed:
                    skipped.append(f"{role.name}: مينفعش تتدار بالأمر")
                elif guild.me is not None and role >= guild.me.top_role:
                    skipped.append(f"{role.name}: أعلى من رتبة البوت")
                elif author.id != guild.owner_id and role >= author.top_role:
                    skipped.append(f"{role.name}: أعلى منك أو زي رتبتك")
                elif adding == (role in member.roles):
                    skipped.append(f"{role.name}: {'عنده أصلاً' if adding else 'معندوش'}")
                else:
                    ok.append(role)
            notes = "\n".join(f"• {x}" for x in skipped)
            if not ok:
                return await say(error_embed(f"مفيش رتبة اتغيرت:\n{notes}"))
            why = f"[{author}] {reason or 'بدون سبب'}"[:512]
            await (member.add_roles(*ok, reason=why) if adding else member.remove_roles(*ok, reason=why))
            names = "، ".join(f"**{r.name}**" for r in ok)
            text = f"{'➕ اتدّت' if adding else '➖ اتسحبت'} {'الرتبة' if len(ok) == 1 else 'الرتب'} {names} {'لـ' if adding else 'من'} {member.mention}"
            if reason:
                text += f"\n**السبب:** {reason}"
            if notes:
                text += f"\n**ماتغيرتش:**\n{notes}"
        embed = discord.Embed(description=text, color=0x7F8C8D)
        await say(embed)
        await mod.log(guild, discord.Embed(description=f"{text}\nبواسطة {author.mention}", color=0x7F8C8D), st)

    async def _purge_command(self, mod, message: discord.Message, st: dict, args: list[str]) -> None:
        """مسح رسايل: `<الاختصار> [العدد] [@عضو]` — الافتراضي 10 والأقصى 500، والمثبّت مبيتمسحش."""
        channel, author = message.channel, message.author
        amount, user_id = 10, None
        for a in args:
            m = _USER_ARG.fullmatch(a)
            if a.isdigit() and len(a) < 15:
                amount = int(a)
            elif m:
                user_id = int(m.group(1) or m.group(2))
        if not 1 <= amount <= 500:
            return await self._purge_say(message, error_embed("العدد لازم يبقى من 1 لـ 500."))
        if not hasattr(channel, "purge"):
            return await self._purge_say(message, error_embed("مينفعش أمسح في القناة دي."))
        try:
            await message.delete()   # رسالة الأمر نفسها متتحسبش من العدد
        except discord.HTTPException:
            pass
        deleted = await channel.purge(limit=amount, check=lambda m: not m.pinned and (user_id is None or m.author.id == user_id))
        await self._purge_say(message, discord.Embed(description=f"🧹 اتمسح **{len(deleted)}** رسالة.", color=0x2ECC71))
        who = f"\n**العضو:** <@{user_id}>" if user_id else ""
        await mod.log(message.guild, discord.Embed(title="🧹 مسح رسائل", color=0x7F8C8D, description=(
            f"**المشرف:** {author.mention}\n**القناة:** {getattr(channel, 'mention', '؟')}\n**اتمسح:** {len(deleted)} (من آخر {amount})" + who)), st)

    @staticmethod
    async def _purge_say(message: discord.Message, embed: discord.Embed) -> None:
        try:
            await message.channel.send(_plain(embed), delete_after=6, allowed_mentions=_NO_PINGS)
        except discord.HTTPException:
            pass


# ───────────────────────── واجهة الداشبورد ─────────────────────────
def _clean(body: dict) -> tuple[dict | None, str]:
    trigger = _SPACES.sub(" ", str(body.get("trigger") or "")).strip()
    response = str(body.get("response") or "").strip()
    if not trigger or not normalize(trigger):
        return None, "trigger"
    if len(trigger) > MAX_TRIGGER:
        return None, "trigger_long"
    kind = body.get("kind") if body.get("kind") in KINDS else "reply"
    if kind == "reply" and not response:
        return None, "response"
    if len(response) > MAX_RESPONSE:
        return None, "response_long"
    try:
        cooldown = max(0, min(300, int(body.get("cooldown", 5))))
    except (TypeError, ValueError):
        cooldown = 5
    return {"trigger": trigger, "response": response if kind == "reply" else "", "kind": kind,
            "match": body.get("match") if body.get("match") in MATCHES and kind == "reply" else ("starts" if kind != "reply" else "exact"),
            "mode": body.get("mode") if body.get("mode") in MODES else "reply",
            "delete_trigger": bool(body.get("delete_trigger")), "cooldown": cooldown,
            "enabled": bool(body.get("enabled", True))}, ""


def mount(app, bot, guard, prefix: str = "/api") -> None:
    """بيسجّل: GET /api/guild/{gid}/shortcuts و POST .../shortcuts/save و /toggle و /delete."""
    from aiohttp import web

    def store():
        cog = bot.get_cog("TextShortcuts")
        return cog.store if cog else None

    def wrap(fn, has_body: bool):
        async def handler(request):
            ok = await guard(request)
            if ok is not True:   # الـ guard بيرجّع True، أو Response جاهز (401/403/503) نبعته زي ما هو
                return ok if isinstance(ok, web.StreamResponse) else web.json_response({"error": "auth"}, status=401)
            try:
                guild = bot.get_guild(int(request.match_info["gid"]))
            except ValueError:
                guild = None
            st = store()
            if guild is None or st is None:
                return web.json_response({"error": "notfound"}, status=404)
            try:
                body = (await request.json()) if has_body else {}
            except ValueError:
                return web.json_response({"error": "bad request"}, status=400)
            data, status = await fn(st, guild, body if isinstance(body, dict) else {})
            return web.json_response(data, status=status)
        return handler

    async def overview(st, guild, _):
        items = [{k: v for k, v in i.items() if k != "norm"} for i in await st.list(guild.id)]
        return {"available": True, "items": items, "max": MAX_PER_GUILD, "max_trigger": MAX_TRIGGER, "max_response": MAX_RESPONSE}, 200

    async def save(st, guild, body):
        data, err = _clean(body)
        if data is None:
            return {"error": err}, 400
        try:
            sid = int(body["id"]) if body.get("id") not in (None, "") else None
        except (TypeError, ValueError):
            return {"error": "id"}, 400
        ok, err = await st.save(guild.id, sid, data, 0)
        if not ok:
            return {"error": err}, (404 if err == "notfound" else 409)
        return await overview(st, guild, None)

    async def toggle(st, guild, body):
        try:
            sid = int(body.get("id"))
        except (TypeError, ValueError):
            return {"error": "id"}, 400
        if not await st.set_enabled(guild.id, sid, bool(body.get("enabled"))):
            return {"error": "notfound"}, 404
        return {"ok": True}, 200

    async def delete(st, guild, body):
        try:
            sid = int(body.get("id"))
        except (TypeError, ValueError):
            return {"error": "id"}, 400
        if not await st.delete(guild.id, sid):
            return {"error": "notfound"}, 404
        return {"ok": True}, 200

    base = prefix + "/guild/{gid}/shortcuts"
    app.router.add_get(base, wrap(overview, False))
    app.router.add_post(base + "/save", wrap(save, True))
    app.router.add_post(base + "/toggle", wrap(toggle, True))
    app.router.add_post(base + "/delete", wrap(delete, True))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TextShortcuts(bot))

"""ميزات السيرفر اللي بتتظبط من الداشبورد: ترحيب/وداع، سجلات، رسايل بوست، رومات صوتية مؤقتة، ألوان الأعضاء،
فويس أونلاين 24/7، مصيدة المخترقين (أي رسالة في روم المصيدة = طرد)، ونسخ احتياطي لهيكل السيرفر (رومات ورتب).

التوصيل:
  bot.py        : from pharaohs.cogs.server_features import ServerFeatures
                  await self.add_cog(ServerFeatures(self))   (قبل Dashboard)
  dashboard.py  : from pharaohs.cogs.server_features import mount as mount_features ; mount_features(app, self.bot, _mod_guard)
  logs.py       : Logs.send بياخد event= ويسأل ServerFeatures.log_allowed (شوف logs.py المعدّل)
  assistant.py  : الترحيب القديم بيسكت لو الميزة دي مظبوطة في السيرفر

المسارات (شكلها في FEATURES_API.md):
  GET  /api/guild/{gid}/feature/{key}
  POST /api/guild/{gid}/feature/{key}/{toggle|save|action}
  POST /api/guild/{gid}/feature/backup/{create|delete|restore|save}

صلاحيات البوت: Kick Members + Manage Messages (مصيدة المخترقين)، Manage Channels (رومات مؤقتة/نسخ)، Manage Roles (ألوان/بوست/نسخ)، Move Members (رومات مؤقتة)،
Connect (فويس 24/7)، وإرسال الرسايل في الرومات المحددة.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any

import discord
from discord.ext import commands, tasks

from pharaohs.logsetup import log

KEYS = ("welcome", "logs", "boosts", "tempvoice", "colors", "voice247", "honeypot", "backup")
GOLD = 0xD4AF37
TEXT_T = (discord.TextChannel,)
VOICE_T = (discord.VoiceChannel, discord.StageChannel)
LOG_EVENTS = ("message_delete", "message_edit", "message_bulk", "member_join", "member_leave", "member_ban", "member_nick",
              "member_roles", "member_timeout", "channel_change", "role_change", "voice_join", "voice_leave", "voice_move",
              "invite_join", "invite_create", "invite_delete")
LOG_ROUTES = ("messages", "members", "server", "voice", "invites")
# مسار اللوجات في لوحة الداشبورد → أنواع الرومات في logs.py
ROUTE_KINDS = {"messages": ("messages",), "members": ("members", "joins"), "server": ("server",), "voice": ("voice",), "invites": ("invites",)}
ALL_KINDS = ("messages", "joins", "invites", "members", "voice", "mod", "server", "bot")
MAX_BACKUPS = 5
BACKUP_EVERY = 24 * 3600
COLOR_PREFIX = "fx:col:"
# صورة الترحيب: بتتخزن كملف جنب الداتابيز (ملف واحد لكل سيرفر)
IMG_DIR = Path(os.getenv("DB_PATH", "pharaohs.db")).resolve().parent / "welcome_images"
MAX_IMG = 4 * 1024 * 1024
IMG_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}


def sniff_image(b: bytes) -> str | None:
    """نوع الصورة من أول بايتات الملف (مش من الاسم): png/jpg/gif/webp أو None."""
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    return None


# ───────────────────────── شكل لوحة الألوان ─────────────────────────
def hex_dot(hx: str) -> str:
    """أقرب إيموجي دايرة للون (للزراير والقايمة)."""
    import colorsys
    r, g, b = (int(hx[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, sat, v = colorsys.rgb_to_hsv(r, g, b)
    h *= 360
    if v < 0.22:
        return "⚫"
    if sat < 0.16:
        return "⚪" if v > 0.62 else "⚫"
    if h < 15 or h >= 345:
        return "🔴"
    if h < 45:
        return "🟤" if v < 0.55 else "🟠"
    if h < 70:
        return "🟡"
    if h < 170:
        return "🟢"
    if h < 260:
        return "🔵"
    return "🟣"


def palette_png(colors: list[dict]) -> bytes | None:
    """صورة بالألوان نفسها (مربعات مدورة على كارت غامق) — من غير أي كتابة عشان العربي مايتكسرش."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    n = len(colors)
    if not n:
        return None
    per = 8 if n > 5 else n
    rows = -(-n // per)
    k, cell, gap, pad = 2, 112, 16, 34                       # k = تكبير للنعومة
    w = pad * 2 + per * cell + (per - 1) * gap
    h = pad * 2 + rows * cell + (rows - 1) * gap
    img = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=30 * k, fill=(22, 22, 31, 255), outline=(212, 175, 55, 255), width=3 * k)
    d.rounded_rectangle((7 * k, 7 * k, (w - 7) * k, (h - 7) * k), radius=25 * k, outline=(58, 54, 78, 255), width=k)
    for i, c in enumerate(colors):
        r, col = divmod(i, per)
        x0, y0 = pad + col * (cell + gap), pad + r * (cell + gap)
        rgb = tuple(int(c["hex"][j:j + 2], 16) for j in (1, 3, 5))
        d.rounded_rectangle((x0 * k, y0 * k, (x0 + cell) * k, (y0 + cell) * k), radius=26 * k, fill=rgb + (255,), outline=(255, 255, 255, 70), width=2 * k)
        shine = Image.new("RGBA", img.size, (0, 0, 0, 0))                    # لمعة خفيفة فوق كل لون
        ImageDraw.Draw(shine).rounded_rectangle(((x0 + 10) * k, (y0 + 8) * k, (x0 + cell - 10) * k, (y0 + cell * 0.42) * k), radius=18 * k, fill=(255, 255, 255, 38))
        img = Image.alpha_composite(img, shine)
        d = ImageDraw.Draw(img)
    img = img.resize((w, h), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class Bad(Exception):
    """خطأ مفهوم للوحة: الكود بيرجع في {"error": code}."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code, self.status = code, status


DEFAULTS: dict[str, dict[str, Any]] = {
    "welcome": {"channel": None, "message": "أهلًا {user} في {server}! إنت العضو رقم {count} 🎉", "embed": True, "dm": False,
                "dm_message": "أهلًا بيك في {server}!", "delete_after": 0, "leave_on": False, "leave_channel": None, "image": "",
                "leave_message": "{username} مشي من {server} 👋"},
    "logs": {"channel": None, "ignore_bots": True, "ignored_channels": [], "routes": {k: None for k in LOG_ROUTES},
             "events": {k: True for k in LOG_EVENTS}},
    "boosts": {"channel": None, "message": "💜 شكرًا {user} على البوست! السيرفر دلوقتي {boosts} بوست (لفل {level}).",
               "embed": True, "reward_role": None, "delete_after": 0},
    "tempvoice": {"creator": None, "category": None, "name": "روم {user}", "limit": 0, "delete_empty": True,
                  "owner_perms": True, "required_role": None},
    "colors": {"panel_channel": None, "single": True, "colors": []},
    "voice247": {"channel": None, "self_deaf": True, "self_mute": False},
    "honeypot": {"channel": None, "embed": True,
                 "message": "🍯 **ده روم مصيدة للمخترقين!**\nممنوع تكتب أي حاجة هنا. أي رسالة في الروم ده = طرد فوري من السيرفر، ومهما كانت رتبتك."},
}


_ROLE_RE = re.compile(r"\{&([^{}\n]{1,100})\}")
_CHAN_RE = re.compile(r"\{#([^{}\n]{1,100})\}")


def _safe(name: str) -> str:
    """اسم جاي من العضو: بنكسر @ عشان نيك نيم زي @everyone مايعملش منشن."""
    return str(name).replace("@", "@\u200b")


def _find_role(guild: discord.Guild, ref: str) -> discord.Role | None:
    ref = ref.strip()
    r = guild.get_role(int(ref)) if ref.isdigit() else discord.utils.find(lambda x: x.name.lower() == ref.lower(), guild.roles)
    return None if r is None or r.is_default() else r


def _find_chan(guild: discord.Guild, ref: str):
    ref = ref.strip().lstrip("#")
    if ref.isdigit():
        return guild.get_channel(int(ref))
    return discord.utils.find(lambda c: c.name.lower() == ref.lower(), guild.channels)


def fmt(text: str, guild: discord.Guild, user: Any, channel: Any = None) -> str:
    """بيبدّل متغيرات الرسايل:
    {user} منشن العضو • {username} اسمه • {avatar} رابط صورته • {server} اسم السيرفر • {channel} اسم الروم اللي بتتبعت فيه
    {&اسم الرتبة} منشن رتبة • {#اسم الروم} منشن روم • {everyone} • {here} • {count} / {memberCount} عدد الأعضاء • {boosts} {level}."""
    name = _safe(getattr(user, "display_name", None) or getattr(user, "name", ""))
    avatar = getattr(getattr(user, "display_avatar", None), "url", "") or ""
    text = _ROLE_RE.sub(lambda m: (r.mention if (r := _find_role(guild, m.group(1))) else m.group(0)), text)
    text = _CHAN_RE.sub(lambda m: (c.mention if (c := _find_chan(guild, m.group(1))) else m.group(0)), text)
    rep = {"{user}": getattr(user, "mention", name), "{username}": name, "{avatar}": avatar, "{server}": _safe(guild.name),
           "{channel}": _safe(getattr(channel, "name", "") or ""), "{everyone}": "@everyone", "{here}": "@here",
           "{count}": str(guild.member_count or len(guild.members)), "{memberCount}": str(guild.member_count or len(guild.members)), "{boosts}": str(guild.premium_subscription_count or 0),
           "{level}": str(guild.premium_tier)}
    for k, v in rep.items():
        text = text.replace(k, v)
    return text


def pings(guild: discord.Guild, template: str, member: Any = None) -> tuple[discord.AllowedMentions, str]:
    """(AllowedMentions, نص إضافي للـ content). بنسمح بس بالرتب اللي كاتبها الأدمن في القالب، و everyone/here لو كتبهم.
    المنشن جوه الـ Embed مابيعملش بينج، عشان كده بنرجّع نص بيتحط في content."""
    roles = []
    for m in _ROLE_RE.finditer(template):
        r = _find_role(guild, m.group(1))
        if r is not None and r not in roles:
            roles.append(r)
    ev = "{everyone}" in template
    hr = "{here}" in template
    extra = " ".join([r.mention for r in roles] + (["@everyone"] if ev else []) + (["@here"] if hr else []))
    allowed = discord.AllowedMentions(users=[member] if member is not None else False, roles=roles or False, everyone=ev or hr)
    return allowed, extra


def _merge(base: Any, new: Any) -> Any:
    """الافتراضي + المتخزّن (المتخزّن بيكسب، والمفاتيح الناقصة بتتكمّل من الافتراضي)."""
    if isinstance(base, dict) and isinstance(new, dict):
        out = {k: _merge(v, new[k]) if k in new else json.loads(json.dumps(v)) for k, v in base.items()}
        out.update({k: v for k, v in new.items() if k not in out})
        return out
    return new


class ServerFeatures(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.cache: dict[tuple[int, str], tuple[bool, dict, dict]] = {}   # (guild,key) → (enabled, settings, extra)
        self.temp: dict[int, int] = {}                                    # روم مؤقت → صاحبه
        self._cool: dict[int, float] = {}
        self._restoring: set[int] = set()
        self._v_warned: set[int] = set()
        self._v_since: dict[int, float] = {}          # أول مرة شفنا فيها الاتصال واقع (للمهلة قبل إعادة الدخول)
        self._v_locks: dict[int, asyncio.Lock] = {}
        self._pub_tasks: dict[int, asyncio.Task] = {}      # إرسال لوحة الألوان الشغال في الخلفية (لكل سيرفر)
        self._pub_status: dict[int, str] = {}

    # ───────────────────────── تخزين ─────────────────────────
    @staticmethod
    def _quiet_voice_gc() -> None:
        """تحذير aiohttp «Unclosed connection ... discord.media» بيطلع لما اتصال الفويس يتشال من الذاكرة قبل ما يتقفل
        (بيحصل مع تقطيع الشبكة/تغيير سيرفر الصوت). مالوش تأثير، فمنبعتوش لروم الأخطاء. باقي أخطاء asyncio زي ما هي."""
        loop = asyncio.get_running_loop()
        prev = loop.get_exception_handler()
        if getattr(prev, "_fx_quiet", False):
            return                                   # اتركّب قبل كده (إعادة تحميل الكوج)

        def handler(lp: asyncio.AbstractEventLoop, ctx: dict) -> None:
            if str(ctx.get("message", "")).startswith("Unclosed connection") and "discord.media" in str(ctx.get("client_connection", "")):
                log.debug("voice connection اتشالت من الذاكرة قبل القفل (اتجاهلت)")
                return
            (prev or lp.default_exception_handler)(lp, ctx)

        handler._fx_quiet = True  # type: ignore[attr-defined]
        loop.set_exception_handler(handler)

    async def cog_load(self) -> None:
        self._quiet_voice_gc()
        db = self.bot.db
        await db.execute("CREATE TABLE IF NOT EXISTS server_features (guild_id INTEGER NOT NULL, key TEXT NOT NULL,"
                         " enabled INTEGER NOT NULL DEFAULT 0, data TEXT NOT NULL DEFAULT '{}', PRIMARY KEY (guild_id, key))")
        await db.execute("CREATE TABLE IF NOT EXISTS server_backups (id TEXT PRIMARY KEY, guild_id INTEGER NOT NULL,"
                         " created REAL NOT NULL, note TEXT NOT NULL DEFAULT '', made_by TEXT NOT NULL DEFAULT '', data TEXT NOT NULL)")
        await db.execute("CREATE TABLE IF NOT EXISTS temp_voice (channel_id INTEGER PRIMARY KEY, guild_id INTEGER NOT NULL,"
                         " owner_id INTEGER NOT NULL)")
        for r in await db.fetchall("SELECT guild_id, key, enabled, data FROM server_features"):
            try:
                d = json.loads(r["data"])
            except ValueError:
                d = {}
            self.cache[(r["guild_id"], r["key"])] = (bool(r["enabled"]), d.get("s") or {}, d.get("x") or {})
        for r in await db.fetchall("SELECT channel_id, owner_id FROM temp_voice"):
            self.temp[r["channel_id"]] = r["owner_id"]
        self.keepalive.start()
        self.auto_backup.start()

    async def cog_unload(self) -> None:
        self.keepalive.cancel()
        self.auto_backup.cancel()

    def get(self, gid: int, key: str) -> tuple[bool, dict, dict, bool]:
        """(enabled, settings مدموجة مع الافتراضي, extra, متخزنة؟)"""
        row = self.cache.get((gid, key))
        base = DEFAULTS.get(key, {})
        if row is None:
            return False, json.loads(json.dumps(base)), {}, False
        return row[0], _merge(base, row[1]), row[2], True

    async def put(self, gid: int, key: str, enabled: bool, s: dict, x: dict | None = None) -> None:
        x = self.cache.get((gid, key), (False, {}, {}))[2] if x is None else x
        self.cache[(gid, key)] = (enabled, s, x)
        await self.bot.db.execute("INSERT OR REPLACE INTO server_features (guild_id, key, enabled, data) VALUES (?,?,?,?)",
                                  (gid, key, int(enabled), json.dumps({"s": s, "x": x}, ensure_ascii=False)))

    # ───────────────────────── أدوات ─────────────────────────
    @staticmethod
    def _chan(guild: discord.Guild, v: Any, kinds: tuple, *, required: bool = False) -> str | None:
        if v in (None, "", 0, "0"):
            if required:
                raise Bad("channel")
            return None
        try:
            ch = guild.get_channel(int(v))
        except (TypeError, ValueError):
            raise Bad("channel")
        if ch is None or not isinstance(ch, kinds):
            raise Bad("channel")
        return str(ch.id)

    @staticmethod
    def _role(guild: discord.Guild, v: Any) -> str | None:
        if v in (None, "", 0, "0"):
            return None
        try:
            r = guild.get_role(int(v))
        except (TypeError, ValueError):
            raise Bad("invalid")
        if r is None or r.is_default():
            raise Bad("invalid")
        return str(r.id)

    @staticmethod
    def _text(v: Any, cap: int) -> str:
        return str(v or "").strip()[:cap]

    @staticmethod
    def _int(v: Any, lo: int, hi: int, default: int = 0) -> int:
        try:
            return max(lo, min(hi, int(v)))
        except (TypeError, ValueError):
            return default

    def _chan_obj(self, guild: discord.Guild, cid: Any):
        try:
            return guild.get_channel(int(cid)) if cid else None
        except (TypeError, ValueError):
            return None

    # ───────────────────────── تنظيف الإعدادات ─────────────────────────
    def clean(self, key: str, guild: discord.Guild, raw: dict) -> dict:
        d = json.loads(json.dumps(DEFAULTS[key]))
        c, r, t, n = self._chan, self._role, self._text, self._int
        b = lambda k: bool(raw.get(k, d[k]))   # noqa: E731
        if key == "welcome":
            d.update(channel=c(guild, raw.get("channel"), TEXT_T), message=t(raw.get("message"), 1500), embed=b("embed"), dm=b("dm"),
                     dm_message=t(raw.get("dm_message"), 1500), delete_after=n(raw.get("delete_after"), 0, 3600), leave_on=b("leave_on"),
                     leave_channel=c(guild, raw.get("leave_channel"), TEXT_T), leave_message=t(raw.get("leave_message"), 1500),
                     image=self.get(guild.id, "welcome")[1].get("image") or "")
        elif key == "logs":
            rt = raw.get("routes") if isinstance(raw.get("routes"), dict) else {}
            ev = raw.get("events") if isinstance(raw.get("events"), dict) else {}
            ig = raw.get("ignored_channels") if isinstance(raw.get("ignored_channels"), list) else []
            ign: list[str] = []
            for v in ig[:50]:
                x = c(guild, v, TEXT_T + VOICE_T)
                if x and x not in ign:
                    ign.append(x)
            d.update(channel=c(guild, raw.get("channel"), TEXT_T), ignore_bots=b("ignore_bots"), ignored_channels=ign,
                     routes={k: c(guild, rt.get(k), TEXT_T) for k in LOG_ROUTES}, events={k: bool(ev.get(k, True)) for k in LOG_EVENTS})
        elif key == "boosts":
            d.update(channel=c(guild, raw.get("channel"), TEXT_T), message=t(raw.get("message"), 1500), embed=b("embed"),
                     reward_role=r(guild, raw.get("reward_role")), delete_after=n(raw.get("delete_after"), 0, 86400))
        elif key == "tempvoice":
            d.update(creator=c(guild, raw.get("creator"), VOICE_T), category=c(guild, raw.get("category"), (discord.CategoryChannel,)),
                     name=t(raw.get("name"), 60) or "روم {user}", limit=n(raw.get("limit"), 0, 99), delete_empty=b("delete_empty"),
                     owner_perms=b("owner_perms"), required_role=r(guild, raw.get("required_role")))
        elif key == "colors":
            lst = raw.get("colors") if isinstance(raw.get("colors"), list) else []
            out, seen = [], set()
            for it in lst[:50]:
                if not isinstance(it, dict):
                    continue
                hx = str(it.get("hex") or "").strip().lower()
                nm = t(it.get("name"), 32)
                if len(hx) != 7 or hx[0] != "#" or any(ch not in "0123456789abcdef" for ch in hx[1:]) or not nm:
                    raise Bad("invalid")
                if nm.lower() in seen:
                    raise Bad("invalid")
                seen.add(nm.lower())
                out.append({"name": nm, "hex": hx})
            d.update(panel_channel=c(guild, raw.get("panel_channel"), TEXT_T), single=b("single"), colors=out)
        elif key == "voice247":
            d.update(channel=c(guild, raw.get("channel"), VOICE_T), self_deaf=b("self_deaf"), self_mute=b("self_mute"))
        elif key == "honeypot":
            d.update(channel=c(guild, raw.get("channel"), TEXT_T), message=t(raw.get("message"), 1500), embed=b("embed"))
        return d

    # ───────────────────────── الترحيب والوداع ─────────────────────────
    def welcome_owned(self, gid: int) -> bool:
        """true لو الترحيب متظبط من الداشبورد (الترحيب القديم بتاع المساعد بيسكت)."""
        return (gid, "welcome") in self.cache

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        en, s, _, _ = self.get(member.guild.id, "welcome")
        if not en:
            return
        await self._send_welcome(member, s)

    @staticmethod
    def welcome_image_path(gid: int, ext: str | None) -> Path | None:
        if ext not in IMG_MIME:
            return None
        p = IMG_DIR / f"{gid}.{ext}"
        return p if p.is_file() else None

    async def _send_welcome(self, member: discord.Member, s: dict, *, test: bool = False) -> None:
        g = member.guild
        ch = self._chan_obj(g, s.get("channel"))
        if ch is not None and s.get("message"):
            text = fmt(s["message"], g, member, ch)
            allowed, ping_txt = pings(g, s["message"], member)
            extra: dict[str, Any] = {}
            img_name = ""
            if (ip := self.welcome_image_path(g.id, s.get("image"))) is not None:
                try:
                    img_name = f"welcome.{s['image']}"
                    extra["file"] = discord.File(io.BytesIO(await asyncio.to_thread(ip.read_bytes)), filename=img_name)
                except OSError:
                    extra, img_name = {}, ""
            try:
                if s.get("embed"):
                    e = discord.Embed(description=text, color=GOLD, timestamp=discord.utils.utcnow())
                    e.set_thumbnail(url=member.display_avatar.url)
                    if img_name:
                        e.set_image(url=f"attachment://{img_name}")
                    msg = await ch.send(content=(member.mention + " " + ping_txt).strip(), embed=e, allowed_mentions=allowed, **extra)
                else:
                    msg = await ch.send(text, allowed_mentions=allowed, **extra)
                if s.get("delete_after"):
                    await msg.delete(delay=s["delete_after"])
            except discord.HTTPException:
                log.warning("welcome: فشل الإرسال في %s", g.id)
        if s.get("dm") and s.get("dm_message") and not test:
            try:
                await member.send(fmt(s["dm_message"], g, member))
            except discord.HTTPException:
                pass

    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload: discord.RawMemberRemoveEvent) -> None:
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        en, s, _, _ = self.get(guild.id, "welcome")
        ch = self._chan_obj(guild, s.get("leave_channel"))
        if not (en and s.get("leave_on") and ch and s.get("leave_message")):
            return
        try:
            allowed, _ = pings(guild, s["leave_message"])
            await ch.send(fmt(s["leave_message"], guild, payload.user, ch), allowed_mentions=allowed)
        except discord.HTTPException:
            pass

    # ───────────────────────── السجلات ─────────────────────────
    def log_allowed(self, gid: int, event: str | None, user: Any = None, channel_id: int | None = None) -> bool:
        """بيسأله Logs.send: لو السجلات متظبطة من الداشبورد بنطبّق تفعيل الميزة وفلاتر الأحداث."""
        row = self.cache.get((gid, "logs"))
        if row is None:
            return True
        en, s, _ = row
        if not en:
            return False
        s = _merge(DEFAULTS["logs"], s)
        if event and s["events"].get(event) is False:
            return False
        if s["ignore_bots"] and getattr(user, "bot", False):
            return False
        if channel_id and str(channel_id) in s["ignored_channels"]:
            return False
        return True

    async def _sync_logs(self, guild: discord.Guild, s: dict) -> None:
        db = self.bot.db
        for kind in ALL_KINDS:
            route = next((rk for rk, ks in ROUTE_KINDS.items() if kind in ks), None)
            cid = (s["routes"].get(route) if route else None) or s.get("channel")
            if cid:
                await db.execute("INSERT OR REPLACE INTO log_channels (guild_id, kind, channel_id) VALUES (?,?,?)",
                                 (guild.id, kind, int(cid)))
            elif route:   # mod/bot مش بتتحكم فيهم اللوحة، فبنسيبهم زي ما هم لو مفيش روم افتراضي
                await db.execute("DELETE FROM log_channels WHERE guild_id=? AND kind=?", (guild.id, kind))

    async def _logs_from_db(self, guild: discord.Guild) -> dict:
        s = json.loads(json.dumps(DEFAULTS["logs"]))
        rows = await self.bot.db.fetchall("SELECT kind, channel_id FROM log_channels WHERE guild_id=?", (guild.id,))
        kinds = {r["kind"]: str(r["channel_id"]) for r in rows if guild.get_channel(r["channel_id"])}
        for rk, ks in ROUTE_KINDS.items():
            s["routes"][rk] = next((kinds[k] for k in ks if k in kinds), None)
        return s

    # ───────────────────────── رسايل البوست ─────────────────────────
    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        if before.premium_since == after.premium_since:
            return
        guild = after.guild
        en, s, _, _ = self.get(guild.id, "boosts")
        if not en:
            return
        role = guild.get_role(int(s["reward_role"])) if s.get("reward_role") else None
        if before.premium_since is None and after.premium_since is not None:
            if role and role not in after.roles:
                try:
                    await after.add_roles(role, reason="هدية البوست")
                except discord.HTTPException:
                    log.warning("boosts: فشل إعطاء الرتبة في %s", guild.id)
            await self._send_boost(after, s)
        elif before.premium_since is not None and after.premium_since is None and role and role in after.roles:
            try:
                await after.remove_roles(role, reason="خلص البوست")
            except discord.HTTPException:
                pass

    async def _send_boost(self, member: discord.Member, s: dict) -> None:
        ch = self._chan_obj(member.guild, s.get("channel"))
        if ch is None or not s.get("message"):
            return
        text = fmt(s["message"], member.guild, member, ch)
        allowed, ping_txt = pings(member.guild, s["message"], member)
        try:
            if s.get("embed"):
                e = discord.Embed(description=text, color=0xF47FFF, timestamp=discord.utils.utcnow())
                e.set_thumbnail(url=member.display_avatar.url)
                msg = await ch.send(content=(member.mention + " " + ping_txt).strip(), embed=e, allowed_mentions=allowed)
            else:
                msg = await ch.send(text, allowed_mentions=allowed)
            if s.get("delete_after"):
                await msg.delete(delay=s["delete_after"])
        except discord.HTTPException:
            log.warning("boosts: فشل الإرسال في %s", member.guild.id)

    # ───────────────────────── مصيدة المخترقين ─────────────────────────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        """أي رسالة في روم المصيدة (من أي حد، أدمن أو لأ، بوت أو بني آدم) = حذف الرسالة وطرد صاحبها."""
        g = message.guild
        if g is None or message.webhook_id is not None:
            return
        if self.bot.user is not None and message.author.id == self.bot.user.id:
            return                                   # رسالة المصيدة نفسها اللي البوت بعتها
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return                                   # رسايل النظام (دخول عضو، بوست...) مش كتابة من العضو
        row = self.cache.get((g.id, "honeypot"))
        if not row or not row[0] or str(message.channel.id) != str(row[1].get("channel") or ""):
            return
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        member = message.author if isinstance(message.author, discord.Member) else g.get_member(message.author.id)
        if member is None:
            return
        try:
            await member.kick(reason="مصيدة المخترقين: كتب في روم المصيدة")
        except discord.Forbidden:
            log.warning("honeypot: مقدرتش أطرد %s في %s (صلاحيات/رتبة أعلى)", member.id, g.id)
            return
        except discord.HTTPException:
            return
        x = dict(row[2])
        x["kicked"] = int(x.get("kicked", 0)) + 1
        await self.put(g.id, "honeypot", True, row[1], x)
        log.info("honeypot: اتطرد %s من %s", member.id, g.id)

    async def publish_honeypot(self, guild: discord.Guild) -> str:
        en, s, x, _ = self.get(guild.id, "honeypot")
        ch = self._chan_obj(guild, s.get("channel"))
        if ch is None or not s.get("message"):
            raise Bad("channel")
        text = fmt(s["message"], guild, guild.me, ch)
        allowed, ping_txt = pings(guild, s["message"])
        try:
            old_ch = self._chan_obj(guild, x.get("msg_ch"))
            if old_ch is not None and x.get("msg"):
                try:
                    await (await old_ch.fetch_message(int(x["msg"]))).delete()
                except discord.HTTPException:
                    pass
            if s.get("embed"):
                e = discord.Embed(title="🍯 مصيدة المخترقين", description=text, color=0xE74C3C)
                msg = await ch.send(content=ping_txt or None, embed=e, allowed_mentions=allowed)
            else:
                msg = await ch.send(text, allowed_mentions=allowed)
        except discord.Forbidden:
            raise Bad("no_perm")
        except discord.HTTPException:
            raise Bad("unavailable")
        await self.put(guild.id, "honeypot", en, s, {**x, "msg": str(msg.id), "msg_ch": str(ch.id)})
        return "اتبعتت رسالة المصيدة في الروم"

    # ───────────────────────── الرومات الصوتية المؤقتة ─────────────────────────
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState) -> None:
        if member.bot or before.channel == after.channel:
            return
        guild = member.guild
        if before.channel is not None and before.channel.id in self.temp:
            await self._maybe_delete_temp(before.channel)
        if after.channel is None:
            return
        en, s, _, _ = self.get(guild.id, "tempvoice")
        if not (en and s.get("creator") and str(after.channel.id) == s["creator"]):
            return
        if s.get("required_role") and not any(str(r.id) == s["required_role"] for r in member.roles):
            return
        now = time.monotonic()
        if now - self._cool.get(member.id, 0) < 3:   # حماية من السبام (دخول/خروج متكرر)
            return
        self._cool[member.id] = now
        me = guild.me
        if not (me.guild_permissions.manage_channels and me.guild_permissions.move_members):
            log.warning("tempvoice: البوت محتاج Manage Channels و Move Members في %s", guild.id)
            return
        cat = self._chan_obj(guild, s.get("category")) or after.channel.category
        name = fmt(s["name"].replace("{count}", str(len(self.temp) + 1)).replace("{user}", "{username}"), guild, member)[:100] or f"روم {member.display_name}"
        ow: dict = {}
        if s.get("owner_perms"):
            ow[member] = discord.PermissionOverwrite(manage_channels=True, move_members=True, connect=True, view_channel=True)
        try:
            ch = await guild.create_voice_channel(name, category=cat, user_limit=s.get("limit") or 0, overwrites=ow,
                                                  reason=f"روم مؤقت لـ {member}")
            self.temp[ch.id] = member.id
            await self.bot.db.execute("INSERT OR REPLACE INTO temp_voice (channel_id, guild_id, owner_id) VALUES (?,?,?)",
                                      (ch.id, guild.id, member.id))
            await member.move_to(ch, reason="روم مؤقت")
        except discord.HTTPException:
            log.warning("tempvoice: فشل إنشاء/نقل في %s", guild.id, exc_info=True)

    async def _maybe_delete_temp(self, ch: discord.abc.GuildChannel) -> None:
        en, s, _, _ = self.get(ch.guild.id, "tempvoice")
        if not (s.get("delete_empty") and not ch.members):
            return
        self.temp.pop(ch.id, None)
        await self.bot.db.execute("DELETE FROM temp_voice WHERE channel_id=?", (ch.id,))
        try:
            await ch.delete(reason="روم مؤقت فاضي")
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        if self.temp.pop(channel.id, None) is not None:
            await self.bot.db.execute("DELETE FROM temp_voice WHERE channel_id=?", (channel.id,))

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        """تنضيف أي روم مؤقت فضي أو اتمسح والبوت واقف."""
        for cid in list(self.temp):
            ch = self.bot.get_channel(cid)
            if ch is None:
                self.temp.pop(cid, None)
                await self.bot.db.execute("DELETE FROM temp_voice WHERE channel_id=?", (cid,))
            elif isinstance(ch, VOICE_T) and not ch.members:
                await self._maybe_delete_temp(ch)

    # ───────────────────────── ألوان الأعضاء ─────────────────────────
    @commands.Cog.listener()
    async def on_interaction(self, it: discord.Interaction) -> None:
        cid = (it.data or {}).get("custom_id", "") if it.type == discord.InteractionType.component else ""
        if not cid.startswith(COLOR_PREFIX) or it.guild is None or not isinstance(it.user, discord.Member):
            return
        guild, member = it.guild, it.user
        en, s, x, _ = self.get(guild.id, "colors")
        ids = {int(i) for i in (x.get("roles") or {}).values()}
        try:
            rid = int(cid[len(COLOR_PREFIX):])
        except ValueError:
            return
        role = guild.get_role(rid)
        if not en:
            return await it.response.send_message("ميزة الألوان مقفولة دلوقتي، كلّم الإدارة.", ephemeral=True)
        if rid not in ids or role is None:
            return await it.response.send_message("اللون ده مبقاش متاح.", ephemeral=True)
        me = await self._me(guild)
        if not (me is not None and me.guild_permissions.manage_roles and role < me.top_role):
            return await it.response.send_message("معنديش صلاحية أدّي الرتبة دي، كلّم الإدارة.", ephemeral=True)
        await it.response.defer(ephemeral=True)
        try:
            if role in member.roles:
                await member.remove_roles(role, reason="لون الاسم")
                return await it.followup.send(f"اتشال لون **{role.name}**.", ephemeral=True)
            if s.get("single"):
                old = [r for r in member.roles if r.id in ids]
                if old:
                    await member.remove_roles(*old, reason="لون الاسم")
            await member.add_roles(role, reason="لون الاسم")
            await it.followup.send(f"اتغيّر لونك لـ **{role.name}** 🎨", ephemeral=True)
        except discord.HTTPException:
            await it.followup.send("معرفتش أغيّر اللون دلوقتي.", ephemeral=True)

    async def _me(self, guild: discord.Guild) -> discord.Member | None:
        """البوت كعضو في السيرفر؛ لو guild.me فاضي (الكاش لسه ما اتحمّلش) بنجيبه من ديسكورد."""
        me = guild.me
        if me is None and self.bot.user is not None:
            try:
                me = await guild.fetch_member(self.bot.user.id)
            except discord.HTTPException:
                me = None
        return me

    async def start_publish_colors(self, guild: discord.Guild) -> str:
        """بيتأكد من الأساسيات ويرجّع فورًا؛ إنشاء الرتب (بطيء بسبب حدود ديسكورد) بيكمّل في الخلفية،
        عشان الطلب مايتقطعش (الموقع بيقطع بعد ~9 ثواني)."""
        en, s, _, _ = self.get(guild.id, "colors")
        me = await self._me(guild)
        if me is None or not me.guild_permissions.manage_roles:
            raise Bad("no_perm")
        pch = self._chan_obj(guild, s.get("panel_channel"))
        if pch is None:
            raise Bad("channel")
        pp = pch.permissions_for(me)
        if not (pp.view_channel and pp.send_messages and pp.embed_links):
            raise Bad("no_perm")
        if not s["colors"]:
            raise Bad("invalid")
        old = self._pub_tasks.get(guild.id)
        if old is not None and not old.done():
            return "الإرسال شغال بالفعل، استنى لحد ما يخلص"
        why = {"no_perm": "البوت مالوش صلاحية (Manage Roles، وفي الروم: View/Send/Embed Links)", "limit": "وصلت حد الرتب أو الريت ليمت", "channel": "روم اللوحة غير محدد",
               "invalid": "مفيش ألوان", "unavailable": "ديسكورد مش متاح دلوقتي"}

        async def run() -> None:
            self._pub_status[guild.id] = "⏳ شغال"
            try:
                self._pub_status[guild.id] = "✅ " + await self.publish_colors(guild)
            except Bad as e:
                self._pub_status[guild.id] = "❌ " + why.get(e.code, e.code)
            except Exception:   # noqa: BLE001
                log.warning("colors: فشل إرسال اللوحة في %s", guild.id, exc_info=True)
                self._pub_status[guild.id] = "❌ حصل خطأ، راجع اللوج"

        task = asyncio.create_task(run())
        self._pub_tasks[guild.id] = task
        task.add_done_callback(lambda t, g=guild.id: self._pub_tasks.pop(g, None) if self._pub_tasks.get(g) is t else None)
        note = "" if en else " ⚠️ ميزة الألوان مقفولة، فعّلها من المفتاح عشان الأزرار تشتغل."
        return f"بدأ تجهيز اللوحة ({len(s['colors'])} لون)… هتظهر في الروم خلال لحظات.{note}"

    async def publish_colors(self, guild: discord.Guild) -> str:
        en, s, x, _ = self.get(guild.id, "colors")
        me = await self._me(guild)
        if me is None or not me.guild_permissions.manage_roles:
            raise Bad("no_perm")
        ch = self._chan_obj(guild, s.get("panel_channel"))
        if ch is None:
            raise Bad("channel")
        if not s["colors"]:
            raise Bad("invalid")
        mapping: dict[str, int] = dict(x.get("roles") or {})   # اسم اللون → id الرتبة اللي البوت عملها
        keep: dict[str, int] = {}
        top = me.top_role

        def plain(r: discord.Role) -> bool:    # رتبة عادية (من غير صلاحيات ولا بوت/تكامل) والبوت يقدر يتحكم فيها
            return not r.managed and not r.is_default() and r.permissions.value == 0 and r < top

        for c in s["colors"]:
            colour = discord.Colour(int(c["hex"][1:], 16))
            role = guild.get_role(int(mapping[c["name"]])) if c["name"] in mapping else None
            if role is None:   # رتبة بنفس الاسم من محاولة قبل كده اتقطعت؟ نستخدمها بدل ما نكرر
                same = [r for r in guild.roles if r.name == c["name"] and plain(r)]
                same.sort(key=lambda r: (len(r.members) == 0, r.colour != colour))   # اللي عليها أعضاء الأول
                role = same[0] if same else None
            try:
                if role is None:
                    role = await guild.create_role(name=c["name"], colour=colour, reason="لوحة الألوان")
                elif role.colour != colour:
                    await role.edit(colour=colour, reason="لوحة الألوان")
            except discord.Forbidden:
                raise Bad("no_perm")
            except discord.HTTPException as e:
                log.warning("colors: فشل إنشاء/تعديل رتبة '%s' في %s: HTTP %s code=%s %s", c["name"], guild.id, e.status, e.code, (e.text or "")[:160])
                raise Bad("limit" if e.code == 30005 else "unavailable")
            keep[c["name"]] = role.id
            await self.put(guild.id, "colors", en, s, {**x, "roles": {**mapping, **keep}})   # نحفظ التقدّم، فلو اتقطع مانكرّرش الرتب
            await asyncio.sleep(0.3)
        # رتب مكررة فاضية من محاولات قبل كده (نفس اسم اللون، من غير أعضاء ومش المستخدمة)
        used = set(keep.values())
        for c in s["colors"]:
            for r in [r for r in guild.roles if r.name == c["name"] and r.id not in used and plain(r) and not r.members]:
                try:
                    await r.delete(reason="رتبة لون مكررة")
                    await asyncio.sleep(0.3)
                except discord.HTTPException:
                    pass
        for name, rid in mapping.items():   # ألوان اتشالت من القايمة
            if name not in keep and (old := guild.get_role(int(rid))) is not None and old < me.top_role:
                try:
                    await old.delete(reason="لون اتشال من اللوحة")
                except discord.HTTPException:
                    pass
        img = ch.permissions_for(me).attach_files          # من غير Attach Files نبعت اللوحة من غير الصورة بدل ما تفشل
        per = 25                                           # حد ديسكورد: 25 زرار في الرسالة الواحدة
        chunks = [s["colors"][i:i + per] for i in range(0, len(s["colors"]), per)]
        pn, legacy = x.get("panels") or {}, x.get("panel") or {}
        old_ch_id = pn.get("channel") or legacy.get("channel")                       # لوحة قديمة (ممكن في روم تاني)
        old_ids = [int(i) for i in (pn.get("messages") or ([legacy["message"]] if legacy.get("message") else []))]
        new_ids: list[int] = []
        first_url = ""
        for n, chunk in enumerate(chunks):
            # دايمًا بنبعت رسالة جديدة في آخر الروم (بدل تعديل القديمة اللي ممكن تكون فوق ومحدش يشوفها)
            try:
                embed, files, view = self._color_panel(guild, s, chunk, n, len(chunks), keep, img)
                msg = await ch.send(embed=embed, view=view, files=files)
            except discord.Forbidden:
                raise Bad("no_perm")
            except discord.HTTPException as e:
                log.warning("colors: فشل إرسال اللوحة في %s: HTTP %s code=%s %s", guild.id, e.status, e.code, (e.text or "")[:200])
                raise Bad("unavailable")
            new_ids.append(msg.id)
            first_url = first_url or msg.jump_url
        old_ch = self._chan_obj(guild, old_ch_id) if old_ch_id else None
        for extra in old_ids:                                # بعد نجاح الإرسال نمسح اللوحة القديمة
            if old_ch is not None:
                try:
                    await old_ch.get_partial_message(extra).delete()
                except discord.HTTPException:
                    pass
        await self.put(guild.id, "colors", en, s, {"roles": keep, "panels": {"channel": ch.id, "messages": new_ids}})
        return f"اتبعتت لوحة الألوان في #{ch.name} ({len(new_ids)} رسالة)" + (f" {first_url}" if first_url else "")

    @staticmethod
    def _color_panel(guild: discord.Guild, s: dict, chunk: list[dict], n: int, total: int, keep: dict, img: bool = True) -> tuple:
        view = discord.ui.View(timeout=None)
        for c in chunk:
            view.add_item(discord.ui.Button(label=c["name"], emoji=hex_dot(c["hex"]), custom_id=f"{COLOR_PREFIX}{keep[c['name']]}", style=discord.ButtonStyle.secondary))
        if n == 0:
            lines = ["**✨ اختار لون اسمك**", "", "اضغط على الزرار اللي تحت عشان تاخد اللون، واضغط عليه تاني عشان تشيله."]
            if s["single"]:
                lines.append("🔒 تقدر تاخد **لون واحد** بس في الوقت.")
            if total > 1:
                lines.append(f"📑 اللوحة على **{total}** رسايل، كمّل لتحت لباقي الألوان.")
            title = "🎨 ━━ لوحة الألوان ━━ 🎨"
        else:
            lines = ["كمّل اختيار لونك من هنا 👇"]
            title = f"🎨 ━━ لوحة الألوان • الجزء {n + 1} ━━ 🎨"
        embed = discord.Embed(title=title, color=0xD4AF37, description="\n".join(lines))
        embed.set_author(name=guild.name, icon_url=guild.icon.url if guild.icon else None)
        embed.set_footer(text="✦ ألوان بتظهر على اسمك في السيرفر ✦" + (f" • {n + 1}/{total}" if total > 1 else ""))
        png = palette_png(chunk) if img else None
        files = []
        if png:
            embed.set_image(url="attachment://palette.png")
            files = [discord.File(io.BytesIO(png), "palette.png")]
        return embed, files, view

    # ───────────────────────── فويس أونلاين ─────────────────────────
    async def join_voice(self, guild: discord.Guild, s: dict) -> bool:
        ch = self._chan_obj(guild, s.get("channel"))
        if ch is None:
            return False
        lock = self._v_locks.setdefault(guild.id, asyncio.Lock())
        if lock.locked():
            return False                      # في محاولة دخول شغالة (keepalive / زرار الداشبورد): منبدأش واحدة تانية فوقها
        async with lock:
            vc = guild.voice_client
            if vc is not None and vc.is_connected():
                self._v_since.pop(guild.id, None)
                if vc.channel.id == ch.id:
                    return True
                if getattr(vc, "is_playing", lambda: False)() or getattr(vc, "is_paused", lambda: False)():
                    return True   # الميوزك شغّال، منقطعوش
                await vc.move_to(ch)
                return True
            if vc is not None:
                # عميل صوت موجود بس مش متصل: المكتبة بتحاول ترجّعه لوحدها، فنديله مهلة بدل ما نفتح اتصال تاني فوقه
                # (فتح اتصال جديد والقديم نص-مقفول هو سبب «Unclosed connection ... discord.media»)
                first = self._v_since.setdefault(guild.id, time.monotonic())
                if time.monotonic() - first < 90:
                    return False
                self._v_since.pop(guild.id, None)
                try:
                    await vc.disconnect(force=True)
                except Exception:   # noqa: BLE001
                    pass
            kw = {"self_deaf": bool(s.get("self_deaf")), "timeout": 30.0, "reconnect": True}
            try:
                try:
                    await ch.connect(self_mute=bool(s.get("self_mute")), **kw)
                except TypeError:   # نسخة discord.py قديمة من غير self_mute
                    await ch.connect(**kw)
            except BaseException:
                stale = guild.voice_client      # لو فشل الدخول نقفل أي اتصال نص-مفتوح قبل ما نرفع الخطأ
                if stale is not None and not stale.is_connected():
                    try:
                        await stale.disconnect(force=True)
                    except Exception:   # noqa: BLE001
                        pass
                raise
            return True

    @tasks.loop(seconds=45)
    async def keepalive(self) -> None:
        for (gid, key), (en, s, _) in list(self.cache.items()):
            if key != "voice247" or not en:
                continue
            guild = self.bot.get_guild(gid)
            if guild is None:
                continue
            s = _merge(DEFAULTS["voice247"], s)
            try:
                await self.join_voice(guild, s)
                self._v_warned.discard(gid)
            except Exception:   # noqa: BLE001 — مكتبة الصوت/صلاحيات؛ منكتبش اللوج كل 45 ثانية
                if gid not in self._v_warned:
                    self._v_warned.add(gid)
                    log.warning("voice247: فشل الدخول في %s", gid, exc_info=True)

    @keepalive.before_loop
    async def _kw(self) -> None:
        await self.bot.wait_until_ready()

    # ───────────────────────── النسخ الاحتياطي (هيكل السيرفر) ─────────────────────────
    @staticmethod
    def snapshot(guild: discord.Guild) -> dict:
        roles = [{"name": r.name, "color": r.colour.value, "hoist": r.hoist, "mentionable": r.mentionable,
                  "perms": r.permissions.value, "pos": r.position}
                 for r in guild.roles if not r.is_default() and not r.managed]

        def ows(ch: discord.abc.GuildChannel) -> list[dict]:
            out = []
            for target, ow in ch.overwrites.items():
                if isinstance(target, discord.Role):
                    a, d = ow.pair()
                    out.append({"role": "@everyone" if target.is_default() else target.name, "allow": a.value, "deny": d.value})
            return out

        chans = []
        for ch in sorted(guild.channels, key=lambda c: (not isinstance(c, discord.CategoryChannel), c.position)):
            if isinstance(ch, discord.CategoryChannel):
                t = "category"
            elif isinstance(ch, discord.TextChannel):
                t = "text"
            elif isinstance(ch, discord.VoiceChannel):
                t = "voice"
            elif isinstance(ch, discord.StageChannel):
                t = "stage"
            else:
                continue
            chans.append({"name": ch.name, "type": t, "category": ch.category.name if getattr(ch, "category", None) else None,
                          "pos": ch.position, "topic": getattr(ch, "topic", None), "nsfw": getattr(ch, "nsfw", False),
                          "slow": getattr(ch, "slowmode_delay", 0), "limit": getattr(ch, "user_limit", 0),
                          "bitrate": getattr(ch, "bitrate", None), "ows": ows(ch)})
        return {"roles": roles, "channels": chans}

    async def create_backup(self, guild: discord.Guild, note: str, by: str) -> str:
        n = (await self.bot.db.fetchone("SELECT COUNT(*) AS n FROM server_backups WHERE guild_id=?", (guild.id,)))["n"]
        if n >= MAX_BACKUPS:
            raise Bad("limit")
        bid = secrets.token_hex(5)
        data = json.dumps(self.snapshot(guild), ensure_ascii=False)
        await self.bot.db.execute("INSERT INTO server_backups (id, guild_id, created, note, made_by, data) VALUES (?,?,?,?,?,?)",
                                  (bid, guild.id, time.time(), note[:60], by[:60], data))
        return bid

    @tasks.loop(minutes=30)
    async def auto_backup(self) -> None:
        for (gid, key), (en, s, x) in list(self.cache.items()):
            if key != "backup" or not s.get("auto"):
                continue
            guild = self.bot.get_guild(gid)
            if guild is None:
                continue
            last = await self.bot.db.fetchone("SELECT MAX(created) AS t FROM server_backups WHERE guild_id=?", (gid,))
            if last and last["t"] and time.time() - last["t"] < BACKUP_EVERY:
                continue
            old = await self.bot.db.fetchall("SELECT id FROM server_backups WHERE guild_id=? ORDER BY created ASC", (gid,))
            while len(old) >= MAX_BACKUPS:   # بنمسح الأقدم عشان النسخة التلقائية تلاقي مكان
                await self.bot.db.execute("DELETE FROM server_backups WHERE id=?", (old.pop(0)["id"],))
            try:
                await self.create_backup(guild, "تلقائي", "البوت")
            except Exception:   # noqa: BLE001
                log.warning("backup: فشل النسخ التلقائي في %s", gid, exc_info=True)

    @auto_backup.before_loop
    async def _ab(self) -> None:
        await self.bot.wait_until_ready()

    async def restore_backup(self, guild: discord.Guild, snap: dict) -> None:
        """بيضيف الرتب/الرومات الناقصة (بالاسم) ويعدّل الموجود. مبيمسحش حاجة."""
        me = guild.me
        try:
            roles = {r.name: r for r in guild.roles}
            for r in sorted(snap.get("roles", []), key=lambda r: r["pos"]):
                cur = roles.get(r["name"])
                kw = dict(colour=discord.Colour(r["color"]), hoist=r["hoist"], mentionable=r["mentionable"],
                          permissions=discord.Permissions(r["perms"]))
                try:
                    if cur is None:
                        roles[r["name"]] = await guild.create_role(name=r["name"], reason="استرجاع نسخة احتياطية", **kw)
                    elif cur < me.top_role and not cur.managed:
                        await cur.edit(reason="استرجاع نسخة احتياطية", **kw)
                except discord.HTTPException:
                    log.warning("restore: فشل رتبة %s", r["name"])
                await asyncio.sleep(0.4)
            roles["@everyone"] = guild.default_role

            def overwrites(c: dict) -> dict:
                out = {}
                for o in c.get("ows", []):
                    role = roles.get(o["role"])
                    if role is not None:
                        out[role] = discord.PermissionOverwrite.from_pair(discord.Permissions(o["allow"]), discord.Permissions(o["deny"]))
                return out

            cats: dict[str, discord.CategoryChannel] = {c.name: c for c in guild.categories}
            for c in snap.get("channels", []):
                try:
                    if c["type"] == "category":
                        if c["name"] in cats:
                            await cats[c["name"]].edit(overwrites=overwrites(c), reason="استرجاع نسخة احتياطية")
                        else:
                            cats[c["name"]] = await guild.create_category(c["name"], overwrites=overwrites(c), reason="استرجاع نسخة احتياطية")
                    else:
                        parent = cats.get(c.get("category") or "")
                        kind = {"text": discord.TextChannel, "voice": discord.VoiceChannel, "stage": discord.StageChannel}[c["type"]]
                        cur = next((ch for ch in guild.channels if isinstance(ch, kind) and ch.name == c["name"]
                                    and (ch.category.name if ch.category else None) == c.get("category")), None)
                        extra: dict[str, Any] = {}
                        if c["type"] == "text":
                            extra = {"topic": c.get("topic"), "nsfw": c.get("nsfw", False), "slowmode_delay": c.get("slow", 0)}
                        elif c["type"] == "voice":
                            extra = {"user_limit": c.get("limit", 0)}
                        if cur is None:
                            make = {"text": guild.create_text_channel, "voice": guild.create_voice_channel, "stage": guild.create_stage_channel}[c["type"]]
                            await make(c["name"], category=parent, overwrites=overwrites(c), reason="استرجاع نسخة احتياطية", **extra)
                        else:
                            await cur.edit(overwrites=overwrites(c), reason="استرجاع نسخة احتياطية", **extra)
                except discord.HTTPException:
                    log.warning("restore: فشل روم %s", c.get("name"))
                await asyncio.sleep(0.4)
        finally:
            self._restoring.discard(guild.id)

    # ───────────────────────── عرض + حفظ لكل ميزة ─────────────────────────
    def channels_list(self, guild: discord.Guild) -> list[dict]:
        out = []
        for ch in guild.channels:
            t = ("text" if isinstance(ch, discord.TextChannel) else "voice" if isinstance(ch, discord.VoiceChannel)
                 else "stage" if isinstance(ch, discord.StageChannel) else "category" if isinstance(ch, discord.CategoryChannel) else None)
            if t:
                out.append({"id": str(ch.id), "name": ch.name, "type": t})
        return out

    def warn_for(self, guild: discord.Guild, key: str, s: dict) -> str | None:
        p, miss = guild.me.guild_permissions, []
        if key in ("colors", "boosts") and not p.manage_roles:
            miss.append("Manage Roles")
        if key == "tempvoice" and not (p.manage_channels and p.move_members):
            miss.append("Manage Channels و Move Members")
        if key == "voice247" and not p.connect:
            miss.append("Connect")
        if key == "welcome" and s.get("image") and not p.attach_files:
            miss.append("Attach Files (عشان صورة الترحيب)")
        if key == "honeypot" and not (p.kick_members and p.manage_messages and p.send_messages):
            miss.append("Kick Members + Manage Messages + Send Messages")
        if key == "backup" and not (p.manage_channels and p.manage_roles):
            miss.append("Manage Channels و Manage Roles")
        if key == "logs" and not p.view_audit_log:
            miss.append("View Audit Log (لسجلات الرتب والأسماء والتايم أوت)")
        return ("البوت مالوش صلاحية " + " + ".join(miss)) if miss else None

    async def info_for(self, guild: discord.Guild, key: str, s: dict) -> list:
        if key == "welcome":
            return [["أعضاء السيرفر", str(guild.member_count), "var(--blue)"]]
        if key == "boosts":
            return [["البوستات", str(guild.premium_subscription_count or 0), "var(--violet)"], ["اللفل", str(guild.premium_tier), "var(--gold)"]]
        if key == "tempvoice":
            return [["رومات مؤقتة شغّالة", str(sum(1 for c in self.temp if (ch := guild.get_channel(c)) is not None)), "var(--violet)"]]
        if key == "honeypot":
            return [["اتطردوا من المصيدة", str(self.get(guild.id, "honeypot")[2].get("kicked", 0)), "var(--red)"]]
        if key == "colors":
            rows = [["عدد الألوان", str(len(s["colors"])), "var(--gold)"]]
            if guild.id in self._pub_status:
                rows.append(["آخر إرسال", self._pub_status[guild.id], "var(--gold)"])
            return rows
        if key == "voice247":
            vc = guild.voice_client
            on = bool(vc and vc.is_connected())
            return [["الحالة", "متصل" if on else "غير متصل", "var(--green)" if on else "var(--red)"]]
        return []

    async def view(self, guild: discord.Guild, key: str) -> dict:
        if key == "backup":
            rows = await self.bot.db.fetchall("SELECT id, created, note, made_by, data FROM server_backups WHERE guild_id=? ORDER BY created DESC", (guild.id,))
            items = []
            for r in rows:
                try:
                    d = json.loads(r["data"])
                except ValueError:
                    d = {}
                items.append({"id": r["id"], "created": int(r["created"]), "note": r["note"], "channels": len(d.get("channels", [])),
                              "roles": len(d.get("roles", [])), "by": r["made_by"]})
            _, s, _, _ = self.get(guild.id, "backup")
            return {"available": True, "items": items, "max": MAX_BACKUPS, "auto": bool(s.get("auto")), "warn": self.warn_for(guild, key, s)}
        en, s, _, stored = self.get(guild.id, key)
        if key == "logs" and not stored:
            s = await self._logs_from_db(guild)
            en = any(v for v in s["routes"].values())
        out = {"available": True, "enabled": en, "settings": s, "channels": self.channels_list(guild),
               "roles": [{"id": str(r.id), "name": r.name} for r in reversed(guild.roles) if not r.is_default() and not r.managed],
               "info": await self.info_for(guild, key, s)}
        if w := self.warn_for(guild, key, s):
            out["warn"] = w
        return out

    async def save(self, guild: discord.Guild, key: str, body: dict) -> dict:
        raw = body.get("settings")
        if not isinstance(raw, dict):
            raise Bad("invalid")
        en, _, x, stored = self.get(guild.id, key)
        if key == "logs" and not stored:
            en = True
        s = self.clean(key, guild, raw)
        await self.put(guild.id, key, en, s, x)
        if key == "logs":
            await self._sync_logs(guild, s)
        return {"settings": s, "info": await self.info_for(guild, key, s)}

    async def toggle(self, guild: discord.Guild, key: str, body: dict) -> dict:
        en = bool(body.get("enabled"))
        _, s, x, stored = self.get(guild.id, key)
        if key == "logs" and not stored:
            s = await self._logs_from_db(guild)
        await self.put(guild.id, key, en, s, x)
        if key == "voice247" and not en and guild.voice_client is not None and guild.voice_client.is_connected():
            try:
                await guild.voice_client.disconnect(force=False)
            except Exception:   # noqa: BLE001
                pass
        return {"enabled": en}

    async def action(self, guild: discord.Guild, key: str, body: dict) -> dict:
        op = str(body.get("op") or "")
        en, s, x, stored = self.get(guild.id, key)
        me = guild.me
        if key == "welcome" and op == "image_set":
            try:
                raw = base64.b64decode(str(body.get("data") or ""), validate=False)
            except Exception:   # noqa: BLE001
                raise Bad("invalid")
            if not raw:
                raise Bad("invalid")
            if len(raw) > MAX_IMG:
                raise Bad("too_large", 413)
            ext = sniff_image(raw)
            if ext is None:
                raise Bad("bad_image")

            def _write() -> None:
                IMG_DIR.mkdir(parents=True, exist_ok=True)
                for old in IMG_DIR.glob(f"{guild.id}.*"):
                    old.unlink(missing_ok=True)
                (IMG_DIR / f"{guild.id}.{ext}").write_bytes(raw)
            await asyncio.to_thread(_write)
            await self.put(guild.id, key, en, {**s, "image": ext}, x)
            return {"image": ext, "message": "اتحفظت صورة الترحيب"}
        if key == "welcome" and op == "image_remove":
            def _rm() -> None:
                for old in IMG_DIR.glob(f"{guild.id}.*"):
                    old.unlink(missing_ok=True)
            await asyncio.to_thread(_rm)
            await self.put(guild.id, key, en, {**s, "image": ""}, x)
            return {"image": "", "message": "اتحذفت صورة الترحيب"}
        if key == "welcome" and op == "test":
            if self._chan_obj(guild, s.get("channel")) is None:
                raise Bad("channel")
            await self._send_welcome(me, s, test=True)
            return {"message": "اتبعتت رسالة الترحيب التجريبية"}
        if key == "boosts" and op == "test":
            if self._chan_obj(guild, s.get("channel")) is None:
                raise Bad("channel")
            await self._send_boost(me, s)
            return {"message": "اتبعتت رسالة البوست التجريبية"}
        if key == "logs" and op == "test":
            cid = s.get("channel") or next((v for v in s["routes"].values() if v), None)
            ch = self._chan_obj(guild, cid)
            if ch is None:
                raise Bad("channel")
            try:
                await ch.send(embed=discord.Embed(title="✅ تجربة السجلات", description="لو شايف الرسالة دي، السجلات شغّالة.", color=GOLD))
            except discord.HTTPException:
                raise Bad("no_perm")
            return {"message": "اتبعتت رسالة تجريبية"}
        if key == "honeypot" and op == "publish":
            return {"message": await self.publish_honeypot(guild)}
        if key == "colors" and op == "publish":
            return {"message": await self.start_publish_colors(guild)}
        if key == "voice247" and op == "rejoin":
            if self._chan_obj(guild, s.get("channel")) is None:
                raise Bad("channel")
            self._v_since[guild.id] = -1e9      # طلب يدوي: منستناش مهلة الـ 90 ثانية
            try:
                ok = await self.join_voice(guild, s)
            except discord.Forbidden:
                raise Bad("no_perm")
            except Exception:   # noqa: BLE001
                raise Bad("unavailable")
            if not ok:
                raise Bad("unavailable")        # في محاولة دخول شغالة دلوقتي، جرّب بعد ثواني
            return {"message": "البوت دخل الروم الصوتي"}
        raise Bad("invalid")

    async def backup_op(self, guild: discord.Guild, op: str, body: dict, by: str) -> dict:
        if op == "create":
            if guild.id in self._restoring:
                raise Bad("busy")
            await self.create_backup(guild, self._text(body.get("note"), 60), by)
            return {"ok": True}
        if op == "save":
            st = body.get("settings") if isinstance(body.get("settings"), dict) else {}
            _, s, x, _ = self.get(guild.id, "backup")
            await self.put(guild.id, "backup", True, {**s, "auto": bool(st.get("auto"))}, x)
            return {"ok": True}
        row = await self.bot.db.fetchone("SELECT id, data FROM server_backups WHERE id=? AND guild_id=?", (str(body.get("id") or ""), guild.id))
        if row is None:
            raise Bad("notfound", 404)
        if op == "delete":
            await self.bot.db.execute("DELETE FROM server_backups WHERE id=?", (row["id"],))
            return {"ok": True}
        if op == "restore":
            if guild.id in self._restoring:
                raise Bad("busy")
            if not (guild.me.guild_permissions.manage_channels and guild.me.guild_permissions.manage_roles):
                raise Bad("no_perm")
            try:
                snap = json.loads(row["data"])
            except ValueError:
                raise Bad("invalid")
            self._restoring.add(guild.id)
            asyncio.create_task(self.restore_backup(guild, snap))
            return {"ok": True}
        raise Bad("invalid")


# ───────────────────────── واجهة الداشبورد ─────────────────────────
def mount(app, bot, guard, prefix: str = "/api") -> None:
    from aiohttp import web

    def wrap(post: bool):
        async def handler(request: web.Request) -> web.StreamResponse:
            ok = await guard(request)
            if ok is not True:
                return ok if isinstance(ok, web.StreamResponse) else web.json_response({"error": "auth"}, status=401)
            key = request.match_info["key"]
            cog: ServerFeatures | None = bot.get_cog("ServerFeatures")
            try:
                guild = bot.get_guild(int(request.match_info["gid"]))
            except ValueError:
                guild = None
            if key not in KEYS or guild is None or cog is None:
                return web.json_response({"error": "notfound"}, status=404)
            body: dict = {}
            if post:
                try:
                    body = await request.json()
                except ValueError:
                    return web.json_response({"error": "invalid"}, status=400)
                if not isinstance(body, dict):
                    return web.json_response({"error": "invalid"}, status=400)
            op = request.match_info.get("op", "")
            try:
                if not post:
                    data = await cog.view(guild, key)
                elif key == "backup" and op in ("create", "delete", "restore", "save"):
                    data = await cog.backup_op(guild, op, body, "الداشبورد")
                elif op == "toggle" and key != "backup":
                    data = await cog.toggle(guild, key, body)
                elif op == "save" and key != "backup":
                    data = await cog.save(guild, key, body)
                elif op == "action" and key != "backup":
                    data = await cog.action(guild, key, body)
                else:
                    raise Bad("invalid")
            except Bad as e:
                return web.json_response({"error": e.code}, status=e.status)
            except discord.Forbidden:
                return web.json_response({"error": "no_perm"}, status=403)
            except discord.HTTPException:
                log.warning("features: خطأ ديسكورد في %s/%s", key, op, exc_info=True)
                return web.json_response({"error": "unavailable"}, status=502)
            return web.json_response(data)
        return handler

    async def welcome_image(request: web.Request) -> web.StreamResponse:
        ok = await guard(request)
        if ok is not True:
            return ok if isinstance(ok, web.StreamResponse) else web.json_response({"error": "auth"}, status=401)
        cog: ServerFeatures | None = bot.get_cog("ServerFeatures")
        try:
            gid = int(request.match_info["gid"])
        except ValueError:
            return web.json_response({"error": "notfound"}, status=404)
        if cog is None or bot.get_guild(gid) is None:
            return web.json_response({"error": "notfound"}, status=404)
        _, st, _, _ = cog.get(gid, "welcome")
        path = cog.welcome_image_path(gid, st.get("image"))
        if path is None:
            return web.json_response({"error": "notfound"}, status=404)
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=3600", "Content-Type": IMG_MIME[st["image"]]})

    app.router.add_get(f"{prefix}/guild/{{gid}}/welcome-image", welcome_image)
    app.router.add_get(f"{prefix}/guild/{{gid}}/feature/{{key}}", wrap(False))
    app.router.add_post(f"{prefix}/guild/{{gid}}/feature/{{key}}/{{op}}", wrap(True))

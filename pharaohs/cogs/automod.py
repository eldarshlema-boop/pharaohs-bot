"""الأتوماود (سبام، دعوات، روابط، منشن، كابس، كلمات ممنوعة) + حماية ضد الريد (دخول جماعي / حسابات جديدة)."""
from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from typing import Optional

import discord
from discord.ext import commands, tasks

from pharaohs.config.moderation import PUNISH_LABELS, RULE_LABELS
from pharaohs.logsetup import log
from pharaohs.utils.modtools import fmt_duration, has_staff_access, short

_INVITE_RE = re.compile(r"(?:discord\.gg|discord(?:app)?\.com/invite|dsc\.gg)/[\w-]+", re.I)
_URL_RE = re.compile(r"https?://([^\s/<>]+)[^\s]*", re.I)
_YT_RE = re.compile(r"(?:^|[/.])(?:youtube\.com|youtu\.be|youtube-nocookie\.com)(?:/|$|\?)", re.I)
_IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".avif", ".heic")
_IMG_HOSTS = ("tenor.com", "giphy.com", "media.discordapp.net", "cdn.discordapp.com", "imgur.com", "i.imgur.com")
_CHAR_RUN = r"(\S)\1{%d,}"   # %d = الحد الأدنى للتكرار - 1
_EMOJI_RE = re.compile(
    r"<a?:\w{2,32}:\d{15,25}>|[\U0001F1E6-\U0001F1FF]{2}|[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u2190-\u21FF\u3030\u303D\u3297\u3299\u00A9\u00AE\u203C\u2049\u2122\u2139]\uFE0F?")
_STRIP_RE = re.compile(r"[\u064B-\u065F\u0670\u0640\u200b-\u200f]")
_ARABIC_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})


def normalize(text: str) -> str:
    """توحيد النص: بدون تشكيل/تطويل، همزات وتاء مربوطة موحّدة، حروف صغيرة."""
    return _STRIP_RE.sub("", text.lower()).translate(_ARABIC_FOLD)


class AutoMod(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._hits: dict[tuple[int, int], deque[tuple[float, str]]] = defaultdict(lambda: deque(maxlen=30))
        self._cooldown: dict[tuple[int, int], float] = {}
        self._joins: dict[int, deque[float]] = defaultdict(lambda: deque(maxlen=200))
        self._raid_until: dict[int, float] = {}
        self._raid_locked: set[int] = set()

    async def cog_load(self) -> None:
        self.raid_watch.start()

    async def cog_unload(self) -> None:
        self.raid_watch.cancel()

    @property
    def mod(self):  # -> Moderation | None
        return self.bot.get_cog("Moderation")

    # ════════════ الأتوماود ════════════
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        mod = self.mod
        if mod is None:
            return
        st = await mod.store.settings(message.guild.id)
        am = st["automod"]
        if not am["enabled"] or self._exempt(message, st):
            return
        if await self._channel_mode(message, am):
            return
        rule, detail = self._check(message, am["rules"])
        if rule is not None:
            await self._handle(message, st, rule, detail or "")

    # ───── رومات صور فقط / يوتيوب فقط ─────
    @staticmethod
    def _has_image(message: discord.Message) -> bool:
        for a in message.attachments:
            ct = (a.content_type or "").lower()
            if ct.startswith("image/") or a.filename.lower().endswith(_IMG_EXT):
                return True
        for e in message.embeds:
            if e.type in ("image", "gifv") or e.image or e.thumbnail:
                return True
        for host in _URL_RE.findall(message.content or ""):
            h = host.lower()
            if any(h == d or h.endswith("." + d) for d in _IMG_HOSTS):
                return True
        return any(u.lower().split("?")[0].endswith(_IMG_EXT) for u in re.findall(r"https?://\S+", message.content or ""))

    @staticmethod
    def _has_youtube(message: discord.Message) -> bool:
        if any(_YT_RE.search(host) for host in _URL_RE.findall(message.content or "")):
            return True
        return any(e.url and _YT_RE.search(e.url.split("://", 1)[-1]) for e in message.embeds)

    async def _channel_mode(self, message: discord.Message, am: dict) -> bool:
        """True لو الرسالة اتمسحت لأنها مخالفة لنوع الروم."""
        cid = message.channel.id
        parent = getattr(message.channel, "parent_id", None)
        ids = {cid, parent} - {None}
        if ids & set(am.get("images_only", [])):
            if self._has_image(message):
                return False
            note = "🖼️ الروم ده للصور فقط."
        elif ids & set(am.get("youtube_only", [])):
            if self._has_youtube(message):
                return False
            note = "▶️ الروم ده للينكات اليوتيوب فقط."
        else:
            return False
        try:
            await message.delete()
        except discord.HTTPException:
            return True
        key = (message.guild.id, message.author.id)  # type: ignore[union-attr]
        now = time.monotonic()
        if now - self._cooldown.get(key, -100.0) >= 6:   # تنبيه واحد كل 6 ثواني عشان ميتحولش لسبام
            self._cooldown[key] = now
            try:
                await message.channel.send(f"{message.author.mention} {note}", delete_after=5)
            except discord.HTTPException:
                pass
        return True

    @staticmethod
    def _exempt(message: discord.Message, st: dict) -> bool:
        am, member = st["automod"], message.author
        if message.channel.id in am["exempt_channels"]:
            return True
        if any(r.id in am["exempt_roles"] for r in member.roles):  # type: ignore[union-attr]
            return True
        return has_staff_access(member, "manage_messages", st)  # type: ignore[arg-type]

    def _check(self, message: discord.Message, rules: dict) -> tuple[Optional[str], Optional[str]]:
        content = message.content or ""
        key = (message.guild.id, message.author.id)  # type: ignore[union-attr]
        now = time.monotonic()

        r = rules["spam"]
        if r["on"]:
            dq = self._hits[key]
            dq.append((now, normalize(content).strip()))
            recent = [x for x in dq if now - x[0] <= r["seconds"]]
            if len(recent) >= r["max_msgs"]:
                return "spam", f"{len(recent)} رسالة في {r['seconds']} ثانية"
            same = [x for x in recent if x[1] and x[1] == recent[-1][1]]
            if len(same) >= 4:
                return "spam", "تكرار نفس الرسالة"

        if rules["invites"]["on"] and _INVITE_RE.search(content):
            return "invites", "رابط دعوة"

        r = rules["links"]
        if r["on"]:
            for host in _URL_RE.findall(content):
                host = host.lower()
                if not any(host == d or host.endswith("." + d) for d in r["allow"]):
                    return "links", host

        r = rules["mentions"]
        if r["on"]:
            n = len(message.mentions) + len(message.role_mentions)
            if n >= r["max"]:
                return "mentions", f"{n} منشن"

        r = rules["caps"]
        if r["on"]:
            letters = [c for c in content if c.isalpha()]
            if len(letters) >= r["min_len"]:
                pct = 100 * sum(c.isupper() for c in letters) / len(letters)
                if pct >= r["pct"]:
                    return "caps", f"{pct:.0f}% حروف كبيرة"

        r = rules.get("repeat")
        if r and r["on"]:
            if r["max_chars"] > 1 and re.search(_CHAR_RUN % (r["max_chars"] - 1), content):
                return "repeat", f"حرف متكرر {r['max_chars']}+ مرة"
            n = r["max_words"]
            if n > 1 and re.search(r"(?<!\S)(\S+)(?:\s+\1(?!\S)){%d,}" % (n - 1), normalize(content)):
                return "repeat", f"كلمة متكررة {n}+ مرة"

        r = rules.get("emoji")
        if r and r["on"]:
            n = len(_EMOJI_RE.findall(content))
            if n >= r["max"]:
                return "emoji", f"{n} إيموجي"

        r = rules["badwords"]
        if r["on"] and r["words"]:
            norm = normalize(content)
            tokens = set(re.findall(r"\w+", norm))
            for w in r["words"]:
                nw = normalize(w)
                if nw in tokens or (" " in nw and nw in norm):
                    return "badwords", "كلمة ممنوعة"
        return None, None

    async def _handle(self, message: discord.Message, st: dict, rule: str, detail: str) -> None:
        mod, member, guild = self.mod, message.author, message.guild
        rcfg = st["automod"]["rules"][rule]
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        if rule == "spam":
            window = rcfg["seconds"] + 5
            try:
                await message.channel.purge(  # type: ignore[union-attr]
                    limit=15, check=lambda m: m.author.id == member.id
                    and time.time() - m.created_at.timestamp() <= window)
            except (discord.Forbidden, discord.HTTPException, AttributeError):
                pass

        key = (guild.id, member.id)  # type: ignore[union-attr]
        now = time.monotonic()
        if now - self._cooldown.get(key, -100.0) < 10:
            return   # عقوبة واحدة لكل موجة مخالفات
        self._cooldown[key] = now

        label = RULE_LABELS[rule]
        try:
            await message.channel.send(f"{member.mention} 🚫 ممنوع **{label}** هنا.", delete_after=6)
        except discord.HTTPException:
            pass

        punish = rcfg.get("punish", "none")
        reason = f"أوتومود • {label}: {detail}"
        evidence = short(message.content, 300) if message.content else ""
        if punish == "warn":
            await mod.auto_punish(guild, member, "warn", reason, settings=st, extra={"evidence": evidence})  # type: ignore[union-attr]
        elif punish == "timeout":
            await mod.auto_punish(guild, member, "timeout", reason, seconds=int(rcfg.get("timeout", 600)),  # type: ignore[union-attr]
                                  settings=st, extra={"evidence": evidence})
        else:
            e = discord.Embed(title=f"🤖 أوتومود • {label}", color=0x9B59B6, description=(
                f"**العضو:** {member.mention}\n**القناة:** {message.channel.mention}\n**التفاصيل:** {detail}"))  # type: ignore[union-attr]
            if evidence:
                e.add_field(name="🧾 الرسالة", value=f"```{evidence}```", inline=False)
            await mod.log(guild, e, st)  # type: ignore[union-attr]

    # ════════════ ضد الريد ════════════
    def in_raid(self, guild_id: int) -> bool:
        return self._raid_until.get(guild_id, 0) > time.monotonic()

    async def start_raid(self, guild: discord.Guild, st: dict, why: str) -> None:
        raid, mod = st["raid"], self.mod
        self._raid_until[guild.id] = time.monotonic() + raid["duration_min"] * 60
        e = discord.Embed(title="🚨 تم رصد ريد!", color=0xC0392B, description=(
            f"**السبب:** {why}\n**الإجراء على الداخلين:** {PUNISH_LABELS.get(raid['action'], raid['action'])}\n"
            f"**المدة:** {raid['duration_min']} دقيقة"))
        await mod.log(guild, e, st)  # type: ignore[union-attr]
        if raid["lockdown"] and guild.id not in self._raid_locked:
            self._raid_locked.add(guild.id)
            await mod.lockdown(guild, True, "ضد الريد: قفل تلقائي")  # type: ignore[union-attr]

    async def end_raid(self, guild: discord.Guild, st: dict) -> None:
        self._raid_until.pop(guild.id, None)
        if guild.id in self._raid_locked:
            self._raid_locked.discard(guild.id)
            await self.mod.lockdown(guild, False, "انتهاء وضع الريد")  # type: ignore[union-attr]
        await self.mod.log(guild, discord.Embed(description="✅ انتهى وضع الريد.", color=0x2ECC71), st)  # type: ignore[union-attr]

    @tasks.loop(seconds=20)
    async def raid_watch(self) -> None:
        now = time.monotonic()
        for gid, until in list(self._raid_until.items()):
            if until > now:
                continue
            guild = self.bot.get_guild(gid)
            if guild is None:
                self._raid_until.pop(gid, None)
                continue
            try:
                await self.end_raid(guild, await self.mod.store.settings(gid))  # type: ignore[union-attr]
            except Exception:
                log.exception("Failed to end raid mode in guild %s", gid)

    @raid_watch.before_loop
    async def _before_watch(self) -> None:
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        mod = self.mod
        if mod is None or member.bot:
            return
        guild = member.guild
        st = await mod.store.settings(guild.id)
        raid = st["raid"]
        if not raid["on"]:
            return
        now = time.monotonic()
        dq = self._joins[guild.id]
        dq.append(now)
        recent = sum(1 for t in dq if now - t <= raid["seconds"])
        if recent >= raid["joins"] and not self.in_raid(guild.id):
            await self.start_raid(guild, st, f"{recent} عضو دخلوا في {raid['seconds']} ثانية")

        age_limit = raid["min_account_age_days"]
        age_days = (discord.utils.utcnow() - member.created_at).days
        if self.in_raid(guild.id):
            action = raid["action"]
            seconds = raid["duration_min"] * 60 if action == "timeout" else None
            await mod.auto_punish(guild, member, action, "ضد الريد: دخول جماعي", seconds=seconds, settings=st)
        elif age_limit and age_days < age_limit:
            await mod.auto_punish(guild, member, "kick",
                                  f"ضد الريد: حساب جديد (عمره {age_days} يوم، المطلوب {age_limit}+)", settings=st)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AutoMod(bot))

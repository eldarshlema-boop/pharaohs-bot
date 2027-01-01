"""نظام الغياب AFK."""
from __future__ import annotations

import asyncio
import io
import re
import time
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.cards.afk import render_afk_card
from pharaohs.cards.base import clean_name, render_limited
from pharaohs.config.afk import (
    AFK_BLOCK_PINGS,
    AFK_MAX_DURATION,
    AFK_MAX_REPOST_BYTES,
    AFK_MAX_STORED,
    AFK_MIN_DURATION,
    AFK_RETURN_LIST,
    AFK_SNIPPET_LEN,
    AFK_TAG,
)
from pharaohs.games.card_io import _member_avatar
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.helpers import format_duration

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


_AFK_DUR_RE = re.compile(
    r"^\s*(\d+)\s*(ثانية|ث|s|sec|دقيقة|دقيقه|دقايق|د|m|min|ساعة|ساعه|ساعات|س|h|hr|يوم|ايام|أيام|ي|d)?\s*$", re.IGNORECASE
)


_AFK_UNITS = {
    "s": 1, "sec": 1, "ث": 1, "ثانية": 1,
    "m": 60, "min": 60, "د": 60, "دقيقة": 60, "دقيقه": 60, "دقايق": 60,
    "h": 3600, "hr": 3600, "س": 3600, "ساعة": 3600, "ساعه": 3600, "ساعات": 3600,
    "d": 86400, "ي": 86400, "يوم": 86400, "ايام": 86400, "أيام": 86400,
}


_AFK_URL_RE = re.compile(r"https?://\S+|www\.\S+|discord\.gg/\S+", re.IGNORECASE)


def parse_afk_duration(text: str, require_unit: bool = False) -> int | None:
    """30m / 2h / 1d / 45 دقيقة / 3س → ثواني. الرقم من غير وحدة = دقايق (إلا لو require_unit)."""
    m = _AFK_DUR_RE.match(text.strip())
    if not m:
        return None
    unit = (m.group(2) or "").lower()
    if not unit and require_unit:
        return None
    secs = int(m.group(1)) * _AFK_UNITS.get(unit or "m", 60)
    return secs if secs > 0 else None


def split_afk_duration(text: str) -> tuple[int | None, str]:
    """لو الكلام بيبدأ بمدة صريحة (30m أو 5 دقايق) بيفصلها عن السبب."""
    tokens = text.split()
    for n in (1, 2):
        if len(tokens) >= n:
            secs = parse_afk_duration(" ".join(tokens[:n]), require_unit=True)
            if secs:
                return secs, " ".join(tokens[n:])
    return None, text


AFK_COLOR = 0x95A5A6        # لون إيمبدات الغياب (رمادي هادي)


AFK_BACK_COLOR = 0x2ECC71   # لون إيمبدات العودة (أخضر)


DM_CLEAR_ALL = True    # True: زرار "تمام" بيمسح كل رسائل البوت في الخاص مع العضو | False: بيمسح الرسالة اللي داس عليها بس


DM_CLEAR_LIMIT = 100   # أقصى عدد رسائل بتتفحص وتتمسح لما DM_CLEAR_ALL = True


class DMClearView(discord.ui.View):
    """زرار دايم بيتحط على أي رسالة خاصة البوت يبعتها: لما العضو يوافق/يدوس تمام الرسائل بتتمسح (بيشتغل حتى بعد إعادة تشغيل البوت)."""

    def __init__(self) -> None:
        super().__init__(timeout=None)

    @discord.ui.button(label="تمت القراءة — حذف الرسائل", emoji="✅", style=discord.ButtonStyle.secondary, custom_id="dm:clear")
    async def clear(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        try:
            await interaction.response.defer()
        except discord.HTTPException:
            pass
        me_id = interaction.client.user.id  # type: ignore[union-attr]
        targets: list[Any] = []
        if DM_CLEAR_ALL:
            try:
                dm = interaction.user.dm_channel or await interaction.user.create_dm()
                async for m in dm.history(limit=DM_CLEAR_LIMIT):
                    if m.author.id == me_id and m.components:   # الإيصالات (تحويل/هدية) بدون زرار فمبتتمسحش
                        targets.append(m)
            except discord.HTTPException:
                log.warning("Couldn't read DM history to clear")
        if interaction.message is not None and all(t.id != interaction.message.id for t in targets):
            targets.append(interaction.message)
        for m in targets:   # الرسايل بتاعة البوت نفسه بس، وبنتجاهل أي واحدة اتمسحت قبل كده
            try:
                await m.delete()
            except discord.HTTPException:
                pass


class AFK(commands.Cog):
    """AFK على مستوى الحساب (كل السيرفرات): سبب ومدة اختيارية ورجوع تلقائي، وتاج 『 AFK 』 على الاسم،
    وتسجيل المنشن اللي فاتت (بيتبعت ملخص للسيرفرات التانية في الخاص)."""

    REASON_MAX = 100
    NOTICE_COOLDOWN = 30   # ثواني بين تنبيهين لنفس الغايب في نفس القناة
    DIGEST_ALL_SERVERS = True   # True: لما يرجع بيوصله في الخاص ملخص منشن كل السيرفرات (حتى السيرفر الحالي) | False: السيرفرات التانية بس
    DIGEST_MAX_MESSAGES = 5     # أقصى عدد رسائل ملخص في الخاص (5 سيرفرات في كل رسالة)
    RETURN_GRACE = 15           # ثواني بعد تفعيل الغياب مبنرجّعوش فيها تلقائيًا (عشان تفاعلات نفس الأمر)
    # رسالة عادية: افك  أو  افك السبب  أو  افك 30m السبب
    TRIGGER = re.compile(r"^[اأإ]فك(?:\s+(.*))?$", re.DOTALL)

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.cache: dict[int, dict] = {}   # user_id → {reason, since, until, mentions, block, tag}
        self._notice_cd: dict[tuple[int, int, int], float] = {}
        self._hooks: dict[int, discord.Webhook] = {}
        self._tasks: set[asyncio.Task] = set()
        self.expiry_loop.start()

    def cog_unload(self) -> None:
        self.expiry_loop.cancel()

    async def cog_load(self) -> None:
        # ترحيل مرة واحدة من النظام القديم (غياب لكل سيرفر) لغياب واحد على الحساب
        await self.db.execute(
            "INSERT OR IGNORE INTO afk_account (user_id, reason, since, mentions) "
            "SELECT user_id, MAX(reason), MIN(since), SUM(mentions) FROM afk GROUP BY user_id"
        )
        await self.db.execute("DELETE FROM afk")
        for r in await self.db.fetchall("SELECT * FROM afk_account"):
            self.cache[r["user_id"]] = {
                "reason": r["reason"], "since": r["since"], "until": r["until_ts"], "mentions": r["mentions"],
                "block": bool(r["block_pings"]), "tag": bool(r["tag_nick"]),
            }

    def _bg(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @classmethod
    def _clean(cls, reason: str | None) -> str | None:
        if not reason:
            return None
        text = " ".join(reason.split())  # بيشيل الأسطر الجديدة والمسافات الزايدة
        text = _AFK_URL_RE.sub("[رابط]", text)
        text = discord.utils.escape_mentions(text)[: cls.REASON_MAX].strip()
        return text or None

    async def _card(self, data: dict, fallback: discord.Embed, *, fields: list | None = None) -> dict:
        """كارت الغياب كصورة جوه إيمبد (والحقول القابلة للضغط تحتها). لو الرسم فشل بيرجع الإيمبد القديم. بيرجّع kwargs لـ send()."""
        if CARD_AVAILABLE:
            try:
                png = await render_limited(render_afk_card, data)
                emb = discord.Embed(color=fallback.color)
                for name, value, inline in fields or []:
                    emb.add_field(name=name, value=value, inline=inline)
                emb.set_image(url="attachment://afk.png")
                return {"embed": emb, "file": discord.File(io.BytesIO(png), filename="afk.png")}
            except Exception:
                log.exception("AFK card rendering failed, falling back to embed")
        return {"embed": fallback}

    async def _dm(self, uid: int, text: str | None = None, *, embed: discord.Embed | None = None,
                  file: discord.File | None = None) -> None:
        try:
            user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
            await user.send(
                content=text[:1990] if text else None, embed=embed, file=file,
                allowed_mentions=discord.AllowedMentions.none(), view=DMClearView(),
            )
        except discord.HTTPException:
            pass   # الخاص مقفول: مفيش مشكلة

    # ───── تاج 『 AFK 』 على الاسم في كل السيرفرات المشتركة ─────
    async def _tag_all(self, uid: int) -> None:
        for guild in list(self.bot.guilds):
            member = guild.get_member(uid)
            me = guild.me
            if member is None or me is None or member.id == guild.owner_id:
                continue
            if not me.guild_permissions.manage_nicknames or member.top_role >= me.top_role:
                continue
            base = member.nick or member.display_name
            if base.startswith(AFK_TAG):
                continue
            new = (AFK_TAG + base)[:32]
            original = member.nick   # بنسجّله قبل التغيير (ديسكورد ممكن يحدّث الكائن بعد كده)
            try:
                await member.edit(nick=new, reason="AFK")
            except discord.HTTPException:
                continue
            await self.db.execute(
                "INSERT OR REPLACE INTO afk_nicks (guild_id, user_id, original_nick, afk_nick) VALUES (?,?,?,?)",
                (guild.id, uid, original, new),
            )

    async def _untag_all(self, uid: int) -> None:
        for r in await self.db.fetchall("SELECT guild_id, original_nick, afk_nick FROM afk_nicks WHERE user_id=?", (uid,)):
            guild = self.bot.get_guild(r["guild_id"])
            member = guild.get_member(uid) if guild else None
            if member is not None:
                target: str | None = None
                restore = False
                if member.nick == r["afk_nick"]:        # لسه زي ما حطيناه: نرجّع الاسم الأصلي
                    target, restore = r["original_nick"], True
                elif member.nick and member.nick.startswith(AFK_TAG):   # اتغيّر حواليه: نشيل التاج بس
                    target, restore = (member.nick[len(AFK_TAG):] or None), True
                if restore:
                    try:
                        await member.edit(nick=target, reason="رجوع من AFK")
                    except discord.HTTPException:
                        log.warning("Could not restore AFK nickname for %s in %s", uid, r["guild_id"])
        await self.db.execute("DELETE FROM afk_nicks WHERE user_id=?", (uid,))

    # ───── تفعيل / إنهاء الغياب ─────
    @staticmethod
    def _on_off(flag: bool) -> str:
        return "✅ مفعّل" if flag else "⛔ معطّل"

    async def _activate(
        self, user: discord.abc.User, reason: str | None, duration: int | None,
        block: bool = True, tag: bool = True,
    ) -> dict:
        uid = user.id
        clean = self._clean(reason)
        now = int(time.time())
        until = now + duration if duration else 0
        existing = self.cache.get(uid)
        if existing:   # غايب أصلًا: بنحدّث البيانات وبنحافظ على وقت الغياب والمنشن اللي اتسجلت
            existing.update(reason=clean, until=until, block=block, tag=tag)
            await self.db.execute(
                "UPDATE afk_account SET reason=?, until_ts=?, block_pings=?, tag_nick=? WHERE user_id=?",
                (clean, until, int(block), int(tag), uid),
            )
        else:
            self.cache[uid] = {"reason": clean, "since": now, "until": until, "mentions": 0, "block": block, "tag": tag}
            await self.db.execute("DELETE FROM afk_missed WHERE user_id=?", (uid,))
            await self.db.execute(
                "INSERT OR REPLACE INTO afk_account (user_id, reason, since, until_ts, mentions, block_pings, tag_nick) "
                "VALUES (?,?,?,?,0,?,?)",
                (uid, clean, now, until, int(block), int(tag)),
            )
        self._bg(self._tag_all(uid) if tag else self._untag_all(uid))
        fallback = make_embed(
            "🔄 تم تحديث بيانات الغياب" if existing else "💤 تم تفعيل وضع الغياب",
            f"{user.mention} غير متاح حاليًا في **جميع السيرفرات**.\n"
            "سيتم تنبيه كل من يذكرك بأنك غائب، وتُحفظ رسائلهم لتراجعها عند عودتك.",
            AFK_COLOR,
            thumbnail=user.display_avatar.url,
            fields=[
                ("📝 السبب", clean or "غير محدد", True),
                ("⏳ مدة الغياب", f"تنتهي <t:{until}:R>\n<t:{until}:f>" if until else "مفتوحة حتى تعود", True),
                ("🔕 حجب المنشن", self._on_off(block), True),
                ("🏷️ وسم 『 AFK 』 على الاسم", self._on_off(tag), True),
            ],
            footer="للعودة: اكتب أي رسالة أو استخدم /back",
        )
        data = {"kind": "start", "name": clean_name(user.display_name) or user.name, "update": bool(existing), "reason": clean,
                "duration": duration, "block": block, "tag": tag, "avatar": await _member_avatar(user, 512)}
        return await self._card(data, fallback)

    async def _deactivate(self, uid: int) -> dict | None:
        entry = self.cache.pop(uid, None)
        if entry:
            await self.db.execute("DELETE FROM afk_account WHERE user_id=?", (uid,))
            self._bg(self._untag_all(uid))
        return entry

    @staticmethod
    def _missed_line(r: Any) -> str:
        url = f"https://discord.com/channels/{r['guild_id']}/{r['channel_id']}/{r['message_id']}"
        line = f"• <@{r['author_id']}> في <#{r['channel_id']}> — <t:{r['created_at']}:R> • [عرض]({url})"
        if r["snippet"]:
            line += f"\n  ┕ {r['snippet']}"
        return line

    def _missed_fields(self, rows: list, local_gid: int | None, max_guilds: int | None = 10) -> list[tuple[str, str, bool]]:
        """حقول الإيمبد للمنشن اللي فاتت: local_gid = سيرفر واحد (حقل واحد)، None = كل السيرفرات (حقل لكل سيرفر)."""
        by_guild: dict[int, list] = {}
        for r in rows:
            by_guild.setdefault(r["guild_id"], []).append(r)
        fields: list[tuple[str, str, bool]] = []
        for g, rs in list(by_guild.items())[:max_guilds]:
            if local_gid is not None and g != local_gid:
                continue
            shown = rs[:AFK_RETURN_LIST]
            hidden = len(rs) - len(shown)
            lines = [self._missed_line(r) for r in reversed(shown)]   # بالترتيب الزمني
            value = ""
            for i, ln in enumerate(lines):
                if len(value) + len(ln) + 1 > 940:
                    hidden += len(lines) - i
                    break
                value += ("\n" if value else "") + ln
            if hidden:
                value += f"\n…و **{hidden}** أخرى"
            if local_gid is not None:
                name = "📍 ما فاتك في هذا السيرفر"
            else:
                guild = self.bot.get_guild(g)
                name = f"🏠 {guild.name if guild else g}"
            fields.append((name, value, False))
        return fields

    def _return_embed(
        self, user: Any, entry: dict, rows: list, gid: int | None, *,
        title: str = "👋 أهلًا بعودتك", note: str | None = None, dm: bool = False,
    ) -> discord.Embed:
        total = entry["mentions"]
        desc = [note] if note else []
        desc.append(f"⏱️ مدة غيابك: **{format_duration(time.time() - entry['since'])}**")
        desc.append(f"📬 عدد الإشارات إليك أثناء الغياب: **{total}**" if total else "📭 لم ترد أي إشارة إليك أثناء الغياب.")
        fields = self._missed_fields(rows, None if dm else gid)
        if not dm:
            elsewhere = len([r for r in rows if r["guild_id"] != gid])
            if elsewhere:
                fields.append((
                    "📨 سيرفرات أخرى",
                    f"**{elsewhere}** ذكر من سيرفرات أخرى، وأرسلنا لك ملخصها في الرسائل الخاصة.",
                    False,
                ))
        return make_embed(title, "\n".join(desc), AFK_BACK_COLOR, author=user, fields=fields)

    async def _return_card(
        self, user: Any, entry: dict, rows: list, gid: int | None, *,
        title: str = "👋 أهلًا بعودتك", note: str | None = None, dm: bool = False,
    ) -> dict:
        """كارت الرجوع (صورة جوه إيمبد) + قايمة المنشن اللي فاتت (روابط) تحته."""
        fallback = self._return_embed(user, entry, rows, gid, title=title, note=note, dm=dm)
        data = {
            "kind": "back", "name": clean_name(getattr(user, "display_name", None) or getattr(user, "name", "") or "") or "عضو",
            "title": re.sub(r"^[^\w\u0600-\u06FF]+", "", title).strip() or "أهلًا بعودتك",
            "note": note, "away": time.time() - entry["since"], "mentions": entry["mentions"],
            "avatar": await _member_avatar(user, 512) if user is not None else None,
        }
        return await self._card(data, fallback, fields=[(f.name, f.value, f.inline) for f in fallback.fields])

    def _digest_dm(self, rows: list) -> list[discord.Embed]:
        """ملخص المنشن من كل السيرفرات: حقل لكل سيرفر، 5 سيرفرات في الإيمبد عشان نفضل تحت حد ديسكورد (6000 حرف)."""
        fields = self._missed_fields(rows, None, max_guilds=None)
        pages = [fields[i:i + 5] for i in range(0, len(fields), 5)] or [[]]
        embeds: list[discord.Embed] = []
        for n, chunk in enumerate(pages, 1):
            embeds.append(make_embed(
                "📬 ملخص الإشارات في كل السيرفرات" + (f" ({n}/{len(pages)})" if len(pages) > 1 else ""),
                f"الإشارات التي وردتك أثناء فترة غيابك (الإجمالي: **{len(rows)}**):" if n == 1 else "…تابع",
                AFK_BACK_COLOR,
                fields=chunk,
            ))
        return embeds

    async def _send_digest(self, uid: int, rows: list) -> None:
        for emb in self._digest_dm(rows)[:self.DIGEST_MAX_MESSAGES]:   # بالترتيب، واحدة ورا التانية
            await self._dm(uid, embed=emb)

    @staticmethod
    def _embed_text(emb: discord.Embed | None) -> str:
        """نسخة نصية من الإيمبد (للحالة اللي مينفعش نبعت فيها كارت/إيمبد)."""
        if emb is None:
            return ""
        lines = [f"**{emb.title}**"] if emb.title else []
        if emb.description:
            lines.append(emb.description)
        lines += [f"**{f.name}**\n{f.value}" for f in emb.fields]
        return "\n".join(lines)

    async def _send_card(self, interaction: discord.Interaction, payload: dict, fallback_text: str) -> None:
        """بيبعت الكارت في القناة. لو البوت مش في السيرفر (استخدام برا السيرفر) أو ناقصه Attach Files/Embed Links
        بيجرب رسالة ephemeral بالكارت، وآخر حاجة نص عادي ephemeral. مبيرميش 403 على اليوزر."""
        none = discord.AllowedMentions.none()
        f: discord.File | None = payload.get("file")
        raw = f.fp.getvalue() if f is not None and isinstance(f.fp, io.BytesIO) else None   # الملف بيتقفل بعد أول إرسال

        def build() -> dict:
            kw = dict(payload)
            if f is not None and raw is not None:
                kw["file"] = discord.File(io.BytesIO(raw), filename=f.filename)
            return kw

        try:
            await interaction.followup.send(**build(), allowed_mentions=none)
            return
        except discord.Forbidden:
            pass
        try:
            await interaction.followup.send(**build(), allowed_mentions=none, ephemeral=True)
            return
        except discord.Forbidden:
            pass
        await interaction.followup.send(fallback_text[:1990], ephemeral=True, allowed_mentions=none)

    async def _finish_return(
        self, uid: int, user: Any, gid: int | None, *,
        title: str = "👋 أهلًا بعودتك", note: str | None = None, dm: bool = False,
    ) -> tuple[dict, dict] | None:
        """بيرجّع الغايب: بيشيله ويجمع المنشن (كل السيرفرات) ويجهّز إيمبد الترحيب. منشن السيرفرات التانية بتتبعت في الخاص."""
        entry = await self._deactivate(uid)
        if not entry:
            return None
        rows = await self.db.fetchall("SELECT * FROM afk_missed WHERE user_id=? ORDER BY id DESC", (uid,))
        await self.db.execute("DELETE FROM afk_missed WHERE user_id=?", (uid,))
        if rows and not dm:   # في حالة dm الإيمبد نفسه فيه كل السيرفرات
            digest = rows if self.DIGEST_ALL_SERVERS else [r for r in rows if r["guild_id"] != gid]
            if digest:
                self._bg(self._send_digest(uid, digest))
        return entry, await self._return_card(user, entry, rows, gid, title=title, note=note, dm=dm)

    # ───── رجوع تلقائي: انتهاء المدة / دخول فويس ─────
    @tasks.loop(seconds=30)
    async def expiry_loop(self) -> None:
        now = int(time.time())
        for uid, e in list(self.cache.items()):
            if e["until"] and e["until"] <= now:
                try:
                    entry = await self._deactivate(uid)
                    if not entry:
                        continue
                    rows = await self.db.fetchall("SELECT * FROM afk_missed WHERE user_id=? ORDER BY id DESC", (uid,))
                    await self.db.execute("DELETE FROM afk_missed WHERE user_id=?", (uid,))
                    payload = await self._return_card(
                        self.bot.get_user(uid), entry, rows, None, dm=True,
                        title="⏰ انتهت مدة غيابك", note="تمت إعادة حالتك إلى «متاح» تلقائيًا بعد انتهاء المدة المحددة.",
                    )
                    await self._dm(uid, **payload)
                except Exception:
                    log.exception("AFK expiry failed for %s", uid)

    @expiry_loop.before_loop
    async def _expiry_wait(self) -> None:
        await self.bot.wait_until_ready()

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState) -> None:
        # دخل فويس (مش روم الـ AFK بتاع السيرفر) = رجع
        if member.bot or before.channel is not None or after.channel is None:
            return
        if member.guild.afk_channel is not None and after.channel.id == member.guild.afk_channel.id:
            return
        e = self.cache.get(member.id)
        if not e or time.time() - e["since"] < 15:
            return
        res = await self._finish_return(
            member.id, member, None, dm=True,
            title="🎙️ عودة تلقائية من الغياب", note="تم إنهاء وضع الغياب تلقائيًا بسبب انضمامك إلى قناة صوتية.",
        )
        if res:
            await self._dm(member.id, **res[1])

    async def _auto_return(self, user: Any, *, title: str, note: str) -> bool:
        """رجوع تلقائي: بيشيل الغياب ويبعت الكارت وكل المنشن من كل السيرفرات في الخاص."""
        e = self.cache.get(user.id)
        if not e or time.time() - e["since"] < self.RETURN_GRACE:
            return False
        res = await self._finish_return(user.id, user, None, dm=True, title=title, note=note)
        if res:
            await self._dm(user.id, **res[1])
        return bool(res)

    @commands.Cog.listener()
    async def on_interaction(self, interaction: discord.Interaction) -> None:
        """أي استخدام للبوت من الغايب = رجع (أمر في أي سيرفر أو خاص، زرار، مودال).
        ده اللي بيشتغل لو مثبّت التطبيق على حسابه: البوت مبيشوفش رسايله في سيرفر هو مش فيه، لكن بيوصله تفاعلاته."""
        if interaction.type not in (
            discord.InteractionType.application_command, discord.InteractionType.component, discord.InteractionType.modal_submit,
        ):
            return
        user = interaction.user
        if user.id not in self.cache:
            return
        data = interaction.data or {}
        if interaction.type is discord.InteractionType.application_command and data.get("name") in ("afk", "back"):
            return   # الأمرين دول بيتعاملوا مع الغياب بنفسهم
        if data.get("custom_id") == "dm:clear":
            return
        try:
            await self._auto_return(user, title="👋 أهلًا بعودتك", note="تم إنهاء وضع الغياب تلقائيًا لأنك استخدمت البوت.")
        except Exception:
            log.exception("AFK auto-return on interaction failed for %s", user.id)

    async def _on_dm(self, message: discord.Message) -> None:
        """رسالة في خاص البوت: افك بيفعّل الغياب، وأي رسالة تانية من غايب بترجّعه."""
        none = discord.AllowedMentions.none()
        trig = self.TRIGGER.match(message.content.strip())
        if trig:
            secs, reason = split_afk_duration(trig.group(1) or "")
            if secs:
                secs = max(AFK_MIN_DURATION, min(secs, AFK_MAX_DURATION))
            payload = await self._activate(message.author, reason, secs)
            try:
                await message.channel.send(**payload, allowed_mentions=none)
            except discord.HTTPException:
                pass
            return
        await self._auto_return(message.author, title="👋 أهلًا بعودتك", note="تم إنهاء وضع الغياب لأنك راسلت البوت.")

    # ───── /afk /back /afklist ─────
    @app_commands.command(name="افك", description="تفعيل وضع الغياب على حسابك في جميع السيرفرات")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.describe(
        reason="سبب الغياب (اختياري)",
        duration="مدة الغياب، مثل 30m أو 2h أو 1d أو 45 دقيقة (اختياري، وتنتهي تلقائيًا بعدها)",
        block_pings="حجب المنشن عنك أثناء الغياب (مفعّل افتراضيًا)",
        nickname_tag="إضافة وسم 『 AFK 』 قبل اسمك في السيرفرات (مفعّل افتراضيًا)",
    )
    async def afk(
        self, interaction: discord.Interaction, reason: str | None = None, duration: str | None = None,
        block_pings: bool = True, nickname_tag: bool = True,
    ) -> None:
        secs: int | None = None
        if duration:
            secs = parse_afk_duration(duration)
            if secs is None:
                await interaction.response.send_message(
                    embed=make_embed(
                        "⚠️ صيغة المدة غير صحيحة",
                        "اكتب المدة بإحدى هذه الصيغ:\n`30m` • `2h` • `1d` • `45 دقيقة`",
                        0xE67E22, timestamp=False,
                    ),
                    ephemeral=True,
                )
                return
            secs = max(AFK_MIN_DURATION, min(secs, AFK_MAX_DURATION))
        await interaction.response.defer()   # رسم الكارت ممكن ياخد ثواني
        payload = await self._activate(interaction.user, reason, secs, block_pings, nickname_tag)
        e = self.cache.get(interaction.user.id) or {}
        text = "💤 تم تفعيل وضع الغياب."
        if e.get("reason"):
            text += f"\n📝 السبب: {e['reason']}"
        text += f"\n⏳ تنتهي <t:{e['until']}:R>" if e.get("until") else "\n⏳ مفتوحة حتى تعود."
        await self._send_card(interaction, payload, text + "\n-# الكارت غير متاح هنا لأن البوت ليس لديه صلاحية الإرسال في هذا المكان.")
        if interaction.guild_id and self.bot.get_guild(interaction.guild_id) is None:   # مستخدم البوت من حسابه في سيرفر مش فيه
            invite = discord.utils.oauth_url(self.bot.user.id, scopes=("bot", "applications.commands"))  # type: ignore[union-attr]
            try:
                await interaction.followup.send(
                    "ℹ️ البوت مش عضو في السيرفر ده، فمش بيشوف رسايلك ولا المنشن اللي بيجيلك هنا.\n"
                    "هيتفك غيابك تلقائيًا لما تستخدم أي أمر للبوت (في أي مكان) أو تراسله في الخاص، "
                    "والمنشن بيتسجّل في السيرفرات اللي البوت فيها بس.\n"
                    f"لو عايز تغطية كاملة اطلب من أدمن السيرفر يضيف البوت: {invite}",
                    ephemeral=True,
                )
            except discord.HTTPException:
                pass

    @app_commands.command(name="back", description="إنهاء وضع الغياب ومراجعة ما فاتك من منشن")
    @app_commands.allowed_installs(guilds=True, users=True)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    async def back(self, interaction: discord.Interaction) -> None:
        if interaction.user.id not in self.cache:
            await interaction.response.send_message(
                embed=make_embed("ℹ️ وضع الغياب غير مفعّل", "حسابك ليس في وضع الغياب حاليًا.", AFK_COLOR, timestamp=False),
                ephemeral=True,
            )
            return
        await interaction.response.defer()
        res = await self._finish_return(interaction.user.id, interaction.user, interaction.guild_id, dm=interaction.guild_id is None)
        if not res:
            await interaction.followup.send("وضع الغياب غير مفعّل.", ephemeral=True)
            return
        text = "👋 أهلًا بعودتك\n" + self._embed_text(res[1].get("embed"))
        await self._send_card(interaction, res[1], text)

    @app_commands.command(name="afklist", description="عرض الأعضاء الغائبين حاليًا في السيرفر")
    @app_commands.guild_only()
    async def afklist(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        assert guild
        rows = sorted(
            ((uid, e) for uid, e in self.cache.items() if guild.get_member(uid) is not None), key=lambda kv: kv[1]["since"]
        )
        if not rows:
            await interaction.response.send_message(
                embed=make_embed("🟢 الجميع متاح", "لا يوجد أعضاء غائبون حاليًا في هذا السيرفر.", AFK_BACK_COLOR, timestamp=False),
                ephemeral=True,
            )
            return
        lines = []
        for uid, e in rows[:20]:
            line = f"💤 <@{uid}> — منذ <t:{e['since']}:R>"
            if e["until"]:
                line += f" • يعود <t:{e['until']}:R>"
            if e["reason"]:
                line += f"\n┕ {e['reason']}"
            lines.append(line)
        if len(rows) > 20:
            lines.append(f"…و **{len(rows) - 20}** آخرين")
        await interaction.response.send_message(
            embed=make_embed(
                f"💤 الأعضاء الغائبون ({len(rows)})", "\n\n".join(lines), AFK_COLOR,
                footer="لتفعيل الغياب اكتب افك أو استخدم /afk",
            ),
            allowed_mentions=discord.AllowedMentions.none(),
        )

    # ───── منع وصول المنشن للغايب ─────
    async def _hook(self, channel: discord.TextChannel) -> discord.Webhook:
        hook = self._hooks.get(channel.id)
        if hook is None:
            for h in await channel.webhooks():
                if h.user and self.bot.user and h.user.id == self.bot.user.id and h.token:
                    hook = h
                    break
            else:
                hook = await channel.create_webhook(name="AFK Proxy")
            self._hooks[channel.id] = hook
        return hook

    async def _repost_clean(self, message: discord.Message, blocked: set[int]) -> discord.WebhookMessage | None:
        """بيمسح رسالة فيها منشن لغايب وبيعيد نشرها بنفس الاسم والصورة من غير ما المنشن يوصله.
        بيرجّع الرسالة الجديدة، أو None لو مش ممكن (والرسالة الأصلية بتفضل زي ما هي)."""
        # أوامر الإرسال (تحويل عملات / إهداء منتج) مبتتمسحش ولا بتتعاد: البوت بيرد عليها بنفسه
        sc = self.bot.get_cog("Shortcuts")
        text = message.content.strip()
        if sc is not None and (sc._transfer_re.match(text) or sc._gift_re.match(text)):  # type: ignore[attr-defined]
            return None
        ch = message.channel
        if not isinstance(ch, (discord.TextChannel, discord.Thread)) or message.guild is None:
            return None
        parent = ch.parent if isinstance(ch, discord.Thread) else ch
        if parent is None:
            return None
        me = message.guild.me
        if not (ch.permissions_for(me).manage_messages and parent.permissions_for(me).manage_webhooks):
            return None
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return None
        if message.stickers or getattr(message, "poll", None) or len(message.attachments) > 10:
            return None
        if sum(a.size for a in message.attachments) > AFK_MAX_REPOST_BYTES:
            return None
        content = message.content
        ref = message.reference.resolved if message.reference else None
        if isinstance(ref, discord.Message):
            snip = " ".join(ref.content.split())[:60]
            head = f"> ↩️ رد على **{discord.utils.escape_markdown(ref.author.display_name)}**"
            content = f"{head}{': ' + snip if snip else ''}\n{content}"
        content = content[:2000]
        if not content.strip() and not message.attachments:
            return None
        author = message.author
        try:
            hook = await self._hook(parent)
            files = [await a.to_file() for a in message.attachments]
            kwargs: dict[str, Any] = dict(
                content=content,
                username=(author.display_name or author.name)[:80],
                avatar_url=author.display_avatar.url,
                files=files,
                allowed_mentions=discord.AllowedMentions(
                    everyone=message.mention_everyone,
                    users=[m for m in message.mentions if m.id not in blocked],
                    roles=message.role_mentions,
                    replied_user=False,
                ),
                wait=True,
            )
            if isinstance(ch, discord.Thread):
                kwargs["thread"] = ch
            sent = await hook.send(**kwargs)
        except discord.NotFound:
            self._hooks.pop(parent.id, None)
            return None
        except discord.HTTPException:
            log.warning("AFK repost failed in #%s", getattr(parent, "name", "?"))
            return None
        try:
            await message.delete()
        except discord.HTTPException:
            try:   # ماقدرناش نمسح الأصلية: نشيل النسخة عشان مايتكررش
                await sent.delete()
            except discord.HTTPException:
                pass
            return None
        return sent

    # ───── الرجوع + تسجيل المنشن ─────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        if message.guild is None:
            await self._on_dm(message)
            return
        gid = message.guild.id
        none = discord.AllowedMentions.none()

        # 0) كتب افك في رسالة عادية: فعّل الغياب (افك أو افك السبب أو افك 30m السبب)
        trig = self.TRIGGER.match(message.content.strip())
        if trig:
            secs, reason = split_afk_duration(trig.group(1) or "")
            if secs:
                secs = max(AFK_MIN_DURATION, min(secs, AFK_MAX_DURATION))
            payload = await self._activate(message.author, reason, secs)
            try:
                await message.reply(**payload, mention_author=False, allowed_mentions=none)
            except discord.HTTPException:
                pass
            return

        # 1) الغايب رجع: ابعتله كل المنشن اللي فاتته
        res = await self._finish_return(message.author.id, message.author, gid)
        if res:
            entry, welcome = res
            try:
                await message.reply(
                    **welcome, mention_author=False, delete_after=300 if entry["mentions"] else 20,
                    allowed_mentions=none,
                )
            except discord.HTTPException:
                pass

        # 2) حد منشن واحد غايب (أو رد عليه)
        targets: dict[int, Any] = {m.id: m for m in message.mentions}
        ref = message.reference.resolved if message.reference else None
        if isinstance(ref, discord.Message):
            targets.setdefault(ref.author.id, ref.author)
        pinged_ids = {m.id for m in message.mentions}

        hits: list[tuple[int, Any, dict]] = []
        for uid, user in list(targets.items())[:10]:
            if uid == message.author.id or getattr(user, "bot", False):
                continue
            e = self.cache.get(uid)
            if e:
                hits.append((uid, user, e))
        if not hits:
            return

        # امنع المنشن من إنه يوصل للغايب (بمسح الرسالة وإعادة نشرها من غير المنشن ده) — للي مفعّل الخاصية
        final: discord.WebhookMessage | None = None
        blocked = {uid for uid, _, e in hits if uid in pinged_ids and e["block"]}
        if AFK_BLOCK_PINGS and blocked:
            final = await self._repost_clean(message, blocked)
        msg_id = final.id if final else message.id
        snippet = " ".join(discord.utils.escape_mentions(message.content).split())[:AFK_SNIPPET_LEN] or None
        ts = int(time.time())

        fields: list[tuple[str, str, bool]] = []
        notice_rows: list[dict] = []
        t = time.monotonic()
        for uid, user, e in hits:
            e["mentions"] += 1
            await self.db.execute("UPDATE afk_account SET mentions = mentions + 1 WHERE user_id=?", (uid,))
            await self.db.execute(
                "INSERT INTO afk_missed (guild_id, user_id, channel_id, message_id, author_id, snippet, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (gid, uid, message.channel.id, msg_id, message.author.id, snippet, ts),
            )
            await self.db.execute(
                "DELETE FROM afk_missed WHERE guild_id=? AND user_id=? AND id NOT IN "
                "(SELECT id FROM afk_missed WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT ?)",
                (gid, uid, gid, uid, AFK_MAX_STORED),
            )
            key = (gid, message.channel.id, uid)
            last = self._notice_cd.get(key)
            if last is not None and t - last < self.NOTICE_COOLDOWN:
                continue
            self._notice_cd[key] = t
            name = getattr(user, "display_name", None) or getattr(user, "name", "العضو")
            parts = [f"📝 **السبب:** {e['reason']}"] if e["reason"] else []
            parts.append(f"⏱️ **غائب منذ:** <t:{e['since']}:R>")
            if e["until"]:
                parts.append(f"🔙 **موعد العودة:** <t:{e['until']}:R>")
            fields.append((f"💤 {name}", "\n".join(parts), False))
            notice_rows.append({"name": clean_name(name) or "عضو", "reason": e["reason"], "since": e["since"], "until": e["until"], "user": user})

        if fields:
            notice = make_embed(
                "💤 العضو غائب حاليًا" if len(fields) == 1 else "💤 أعضاء غائبون حاليًا",
                "تم تسجيل رسالتك، وسيطّلع عليها عند عودته.",
                AFK_COLOR, fields=fields, timestamp=False,
            )
            shown = notice_rows[:3]
            avs = await asyncio.gather(*[_member_avatar(r.pop("user")) for r in shown])
            for r, av in zip(shown, avs):
                r["avatar"] = av
            payload = await self._card({"kind": "notice", "rows": shown, "more": max(len(notice_rows) - 3, 0)}, notice)
            try:
                if final is not None:   # الرسالة الأصلية اتمسحت، فبنبعت في القناة
                    await message.channel.send(**payload, delete_after=60, allowed_mentions=none)
                else:
                    await message.reply(**payload, mention_author=False, delete_after=60, allowed_mentions=none)
            except discord.HTTPException:
                pass

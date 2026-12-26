"""نظام اللوجات: لكل نوع روم خاص، ولكل سيرفر إعداداته. النوع اللي ملوش روم مقفول.

جديد: شكل إيمبد أنضف (author + حقول جنب بعض + بلوكات كود + ألوان حسب الحدث) ولوج دعوات كامل
(مين دخل بأنهي دعوة، إنشاء/مسح الدعوات، ومين كان داعي العضو اللي خرج).

المطلوب للدعوات: صلاحية Manage Server للبوت (والـ intent بتاع invites شغال في الـ default).
"""
from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import time
from dataclasses import dataclass
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.logsetup import log
from pharaohs.utils.log_icons import with_icon

# النوع: (اسم الروم، العنوان، اللون)
TYPES: dict[str, tuple[str, str, int]] = {
    "messages": ("لوج-الرسايل", "💬 الرسايل", 0xE67E22),
    "joins": ("لوج-الدخول-والخروج", "🚪 الدخول والخروج", 0x2ECC71),
    "invites": ("لوج-الدعوات", "🔗 الدعوات", 0x00B0F4),
    "members": ("لوج-الأعضاء", "🏷️ الرولات والأسماء", 0x3498DB),
    "voice": ("لوج-الفويس", "🔊 الفويس", 0x9B59B6),
    "mod": ("لوج-العقوبات", "🔨 العقوبات", 0xE74C3C),
    "server": ("لوج-السيرفر", "🏛️ السيرفر", 0xD4AF37),
    "bot": ("لوج-أوامر-البوت", "🤖 أوامر البوت", 0x1ABC9C),
}
CHOICES = [app_commands.Choice(name=title, value=key) for key, (_, title, _c) in TYPES.items()]

GREEN, RED, ORANGE, BLUE, GOLD, PURPLE = 0x2ECC71, 0xE74C3C, 0xE67E22, 0x3498DB, 0xD4AF37, 0x9B59B6

# اسم، إيموجي، لون
MOD_ACTIONS = {
    "ban": ("باند", "🔨", RED),
    "unban": ("فك باند", "🔓", GREEN),
    "kick": ("كيك", "👢", ORANGE),
    "member_prune": ("تنظيف أعضاء", "🧹", ORANGE),
}
SERVER_WORDS = {"create": "إنشاء", "delete": "مسح", "update": "تعديل"}
SERVER_STYLE = {"create": ("➕", GREEN), "delete": ("➖", RED), "update": ("🛠️", GOLD)}
# الدعوات ليها روم لوحدها فمش هنا
TARGET_WORDS = {"channel": "روم", "role": "رول", "guild": "السيرفر", "emoji": "إيموجي", "sticker": "ملصق",
                "webhook": "ويب هوك", "thread": "ثريد", "overwrite": "صلاحيات روم"}


# ───── أدوات الشكل ─────
def cut(text: str, limit: int = 1000) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def box(text: str | None, lang: str = "", limit: int = 900) -> str:
    """بلوك كود جاهز للحقل (مقصوص بحيث الإغلاق ميتقطعش)."""
    text = (text or "").replace("```", "ˋˋˋ").strip()
    if not text:
        return "—"
    return f"```{lang}\n{cut(text, limit)}\n```"


def diff_box(text: str | None, sign: str) -> str:
    text = (text or "").replace("```", "ˋˋˋ").strip() or "(فاضي)"
    return box("\n".join(f"{sign} {line}" for line in text.splitlines()), "diff")


def stamp(when: dt.datetime) -> str:
    return f"{discord.utils.format_dt(when, 'f')} ({discord.utils.format_dt(when, 'R')})"


def age_text(delta: dt.timedelta) -> str:
    days = delta.days
    if days >= 365:
        return f"{days // 365} سنة و {days % 365 // 30} شهر"
    if days >= 30:
        return f"{days // 30} شهر"
    if days >= 1:
        return f"{days} يوم"
    hours = delta.seconds // 3600
    return f"{hours} ساعة" if hours else f"{delta.seconds // 60} دقيقة"


def safe_target(entry: discord.AuditLogEntry) -> Any:
    """entry.target بيرمي TypeError في بعض سجلات الرولات (target_id فاضي)، فبنرجّع None بدل ما الحدث يقع."""
    try:
        return entry.target
    except Exception:
        return None


def who(user: Any) -> str:
    if user is None:
        return "غير معروف"
    return f"<@{user.id}>\n`{user.id}`"


def mention_id(user_id: int | None) -> str:
    return f"<@{user_id}>" if user_id else "—"


def server_icon(thing: str, verb: str, channel_type: Any = None) -> str:
    """اسم أيقونة أحداث السيرفر (رومات، رولات، إيموجي...)."""
    if thing == "channel":
        if channel_type == discord.ChannelType.category:
            return f"category_{verb}"
        if channel_type in (discord.ChannelType.voice, discord.ChannelType.stage_voice):
            return f"voice_channel_{verb}"
        return f"channel_{verb}"
    if thing == "thread":
        return f"channel_{verb}"
    if thing == "overwrite":
        return "channel_update"
    if thing == "role":
        return f"role_{verb}"
    if thing in ("emoji", "sticker") and verb != "update":
        return f"emoji_{verb}"
    return "server_update"


# ───── كاش الدعوات ─────
@dataclass(slots=True)
class Inv:
    code: str
    uses: int
    max_uses: int
    inviter_id: int | None
    channel_id: int | None

    @classmethod
    def of(cls, invite: discord.Invite) -> "Inv":
        return cls(invite.code, invite.uses or 0, invite.max_uses or 0,
                   invite.inviter.id if invite.inviter else None,
                   invite.channel.id if invite.channel else None)


class Logs(commands.Cog):
    logs = app_commands.Group(name="logs", description="نظام اللوجات", guild_only=True,
                              default_permissions=discord.Permissions(administrator=True))

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self._cache: dict[int, dict[str, Inv]] = {}
        self._vanity: dict[int, int | None] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._warned: dict[tuple[int, str], float] = {}
        self._warm_task: asyncio.Task | None = None

    async def cog_load(self) -> None:
        await self.bot.db.execute(
            "CREATE TABLE IF NOT EXISTS log_channels (guild_id INTEGER NOT NULL, kind TEXT NOT NULL,"
            " channel_id INTEGER NOT NULL, PRIMARY KEY (guild_id, kind))")
        await self.bot.db.execute(
            "CREATE TABLE IF NOT EXISTS member_invites (guild_id INTEGER NOT NULL, user_id INTEGER NOT NULL,"
            " code TEXT, inviter_id INTEGER, kind TEXT NOT NULL, joined_at INTEGER NOT NULL,"
            " PRIMARY KEY (guild_id, user_id))")
        self._warm_task = asyncio.create_task(self._warm())

    async def cog_unload(self) -> None:
        if self._warm_task:
            self._warm_task.cancel()

    async def _set(self, guild_id: int, kind: str, channel_id: int) -> None:
        await self.bot.db.execute(
            "INSERT OR REPLACE INTO log_channels (guild_id, kind, channel_id) VALUES (?,?,?)",
            (guild_id, kind, channel_id))

    async def send(self, guild: discord.Guild, kind: str, title: str, fields: list[tuple],
                   user: Any = None, event: str | None = None, channel_id: int | None = None,
                   *, description: str | None = None, color: int | None = None, icon: str | None = None) -> None:
        """fields: (الاسم، القيمة) أو (الاسم، القيمة، inline)."""
        feats = self.bot.get_cog("ServerFeatures")   # فلاتر الداشبورد: تفعيل السجلات والأحداث والبوتات والرومات المستثناة
        if feats is not None and not feats.log_allowed(guild.id, event, user, channel_id):
            return
        row = await self.bot.db.fetchone(
            "SELECT channel_id FROM log_channels WHERE guild_id=? AND kind=?", (guild.id, kind))
        channel = guild.get_channel(row["channel_id"]) if row else None
        if channel is None:
            return
        embed = discord.Embed(title=title, description=description,
                              color=TYPES[kind][2] if color is None else color,
                              timestamp=discord.utils.utcnow())
        for item in fields:
            name, value, *rest = item
            embed.add_field(name=name, value=cut(value) or "—", inline=bool(rest and rest[0]))
        if user is not None and getattr(user, "display_avatar", None):
            avatar = user.display_avatar.url
            embed.set_author(name=f"{getattr(user, 'display_name', user)} • {user.id}", icon_url=avatar)
            embed.set_thumbnail(url=avatar)
        # أيقونة الحدث بتاخد مكان الصورة المصغرة (صورة العضو فاضلة فوق في الـ author)
        files: list[discord.File] = []
        me = guild.me
        if icon or event:
            if me is None or channel.permissions_for(me).attach_files:   # من غير الصلاحية اللوج يتبعت عادي
                files = with_icon(embed, icon or event)
        try:
            await channel.send(embed=embed, files=files, allowed_mentions=discord.AllowedMentions.none())
        except discord.Forbidden as e:
            self._warn_once(guild, kind, channel, e)
        except discord.HTTPException as e:
            log.warning("Couldn't send %s log in guild %s: HTTP %s code=%s %s", kind, guild.id, e.status, e.code, (e.text or "")[:200])

    def _warn_once(self, guild: discord.Guild, kind: str, channel: Any, err: discord.Forbidden) -> None:
        """تحذير واحد كل 10 دقايق لكل (سيرفر، نوع) بدل ما اللوج يتملي، وبتشخيص ما بيقعش لو guild.me مش متحمّل."""
        now = time.monotonic()
        last = self._warned.get((guild.id, kind), 0.0)
        if now - last < 600:
            return
        self._warned[(guild.id, kind)] = now
        me = guild.me or (guild.get_member(self.bot.user.id) if self.bot.user else None)
        why = f"كود {err.code}"
        if err.code == 50001:
            why = "Missing Access: البوت مش شايف الروم (ناقص View Channel على الروم أو الكاتيجوري)"
        elif err.code == 50013:
            why = "Missing Permissions"
        if me is not None:
            p = channel.permissions_for(me)
            miss = [n for n, ok in (("View Channel", p.view_channel), ("Send Messages", p.send_messages), ("Embed Links", p.embed_links)) if not ok]
            if miss:
                why += " — ناقص: " + ", ".join(miss)
        log.warning("Couldn't send %s log in guild %s: #%s (%s) — %s", kind, guild.id, channel.name, channel.id, why)

    # ───── الأوامر ─────
    @logs.command(name="setup", description="ينشئ قسم خاص فيه روم لكل نوع لوج")
    async def setup_rooms(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        await interaction.response.defer(ephemeral=True)
        hidden = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
                  guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True)}
        try:
            category = discord.utils.get(guild.categories, name="📜 اللوجات") \
                or await guild.create_category("📜 اللوجات", overwrites=hidden)
            for kind, (name, _title, _color) in TYPES.items():
                row = await self.bot.db.fetchone(
                    "SELECT channel_id FROM log_channels WHERE guild_id=? AND kind=?", (guild.id, kind))
                if row and guild.get_channel(row["channel_id"]):
                    continue
                channel = await guild.create_text_channel(name, category=category, overwrites=hidden)
                await self._set(guild.id, kind, channel.id)
        except discord.Forbidden:
            await interaction.followup.send("❌ محتاج صلاحية Manage Channels و Manage Roles.", ephemeral=True)
            return
        await interaction.followup.send("✅ رومات اللوجات جاهزة (الناقص اتعمل، واللي موجود اتساب زي ما هو).",
                                        ephemeral=True)

    @logs.command(name="set", description="اختار روم لنوع لوج")
    @app_commands.choices(kind=CHOICES)
    async def set_room(self, interaction: discord.Interaction, kind: app_commands.Choice[str],
                       channel: discord.TextChannel) -> None:
        await self._set(interaction.guild.id, kind.value, channel.id)
        await interaction.response.send_message(f"✅ {kind.name} ← {channel.mention}", ephemeral=True)

    @logs.command(name="off", description="اقفل نوع لوج")
    @app_commands.choices(kind=CHOICES)
    async def off(self, interaction: discord.Interaction, kind: app_commands.Choice[str]) -> None:
        await self.bot.db.execute("DELETE FROM log_channels WHERE guild_id=? AND kind=?",
                                  (interaction.guild.id, kind.value))
        await interaction.response.send_message(f"⏸️ اتقفل: {kind.name}", ephemeral=True)

    # ───── الرسايل ─────
    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent) -> None:
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id else None
        msg = payload.cached_message
        if guild is None or (msg is not None and msg.author.bot):
            return
        fields: list[tuple] = [("📍 الروم", f"<#{payload.channel_id}>", True)]
        description = None
        if msg is None:
            description = f"رسالة قديمة محتواها مش متخزن\n`ID: {payload.message_id}`"
        else:
            fields.insert(0, ("👤 الكاتب", who(msg.author), True))
            fields.append(("🕒 اتبعتت", discord.utils.format_dt(msg.created_at, "R"), True))
            fields.append(("📝 المحتوى", box(msg.content) if msg.content else "*(بدون نص)*"))
            if msg.attachments:
                fields.append(("📎 المرفقات", "\n".join(f"• {a.filename}" for a in msg.attachments)))
        await self.send(guild, "messages", "🗑️ رسالة اتمسحت", fields, msg.author if msg else None,
                        event="message_delete", channel_id=payload.channel_id, description=description, color=RED)

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent) -> None:
        guild = self.bot.get_guild(payload.guild_id) if payload.guild_id else None
        if guild:
            await self.send(guild, "messages", "🧹 مسح جماعي",
                            [("📍 الروم", f"<#{payload.channel_id}>", True),
                             ("🔢 العدد", f"**{len(payload.message_ids)}** رسالة", True)],
                            event="message_bulk", channel_id=payload.channel_id, color=RED)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if after.guild is None or after.author.bot or before.content == after.content:
            return
        await self.send(after.guild, "messages", "✏️ رسالة اتعدلت",
                        [("👤 الكاتب", who(after.author), True),
                         ("📍 الروم", after.channel.mention, True),
                         ("⬅️ قبل", diff_box(before.content, "-")),
                         ("➡️ بعد", diff_box(after.content, "+")),
                         ("🔗 الرابط", f"[روح للرسالة]({after.jump_url})")],
                        after.author, event="message_edit", channel_id=after.channel.id, color=ORANGE)

    # ───── الدعوات: تتبع ─────
    def _can_manage(self, guild: discord.Guild) -> bool:
        me = guild.me
        return bool(me and me.guild_permissions.manage_guild)

    async def _fetch(self, guild: discord.Guild) -> dict[str, Inv] | None:
        if not self._can_manage(guild):
            return None
        try:
            return {i.code: Inv.of(i) for i in await guild.invites()}
        except discord.HTTPException:
            return None

    async def _vanity_uses(self, guild: discord.Guild) -> int | None:
        if not guild.vanity_url_code or not self._can_manage(guild):
            return None
        try:
            vanity = await guild.vanity_invite()
        except discord.HTTPException:
            return None
        return vanity.uses if vanity else None

    async def _refresh(self, guild: discord.Guild) -> None:
        invites = await self._fetch(guild)
        if invites is not None:
            self._cache[guild.id] = invites
        self._vanity[guild.id] = await self._vanity_uses(guild)

    async def _warm(self) -> None:
        await self.bot.wait_until_ready()
        for guild in self.bot.guilds:
            try:
                await self._refresh(guild)
            except Exception:
                log.warning("Couldn't cache invites for guild %s", guild.id, exc_info=True)

    def _forget(self, guild_id: int, code: str) -> None:
        self._cache.get(guild_id, {}).pop(code, None)

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self._refresh(guild)

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        self._cache.pop(guild.id, None)
        self._vanity.pop(guild.id, None)

    async def _find_invite(self, member: discord.Member) -> tuple[Inv | None, str]:
        """بيقارن الكاش بالدعوات الحالية. النوع: invite / vanity / bot / ambiguous / unknown."""
        if member.bot:
            return None, "bot"
        guild = member.guild
        try:
            async with self._locks.setdefault(guild.id, asyncio.Lock()):
                old = self._cache.get(guild.id)
                new = await self._fetch(guild)
                old_vanity = self._vanity.get(guild.id)
                new_vanity = await self._vanity_uses(guild)
                if new is not None:
                    self._cache[guild.id] = new
                self._vanity[guild.id] = new_vanity
                if new is None or old is None:
                    return None, "unknown"
                used = [i for c, i in new.items() if c in old and i.uses > old[c].uses]
                used += [i for c, i in new.items() if c not in old and i.uses > 0]
                if len(used) == 1:
                    return used[0], "invite"
                if len(used) > 1:
                    return None, "ambiguous"
                if new_vanity is not None and old_vanity is not None and new_vanity > old_vanity:
                    return None, "vanity"
                # دعوة آخر استخدام ليها اتمسحت تلقائي
                spent = [dataclasses.replace(o, uses=o.uses + 1) for c, o in old.items()
                         if c not in new and o.max_uses and o.uses + 1 >= o.max_uses]
                if len(spent) == 1:
                    return spent[0], "invite"
        except Exception:
            log.warning("Invite tracking failed in guild %s", guild.id, exc_info=True)
        return None, "unknown"

    async def _remember(self, member: discord.Member, inv: Inv | None, kind: str) -> None:
        await self.bot.db.execute(
            "INSERT OR REPLACE INTO member_invites (guild_id, user_id, code, inviter_id, kind, joined_at)"
            " VALUES (?,?,?,?,?,?)",
            (member.guild.id, member.id, inv.code if inv else None, inv.inviter_id if inv else None,
             kind, int(time.time())))

    async def _invited_total(self, guild_id: int, inviter_id: int | None) -> int:
        if not inviter_id:
            return 0
        row = await self.bot.db.fetchone(
            "SELECT COUNT(*) AS n FROM member_invites WHERE guild_id=? AND inviter_id=?", (guild_id, inviter_id))
        return int(row["n"]) if row else 0

    @staticmethod
    def _invite_summary(inv: Inv | None, kind: str) -> str:
        if kind == "vanity":
            return "🌟 الرابط المخصص للسيرفر (Vanity)"
        if kind == "bot":
            return "🤖 بوت اتضاف من الأدمن"
        if kind == "ambiguous":
            return "❔ أكتر من دعوة محتملة (دخلوا مع بعض)"
        if inv is None:
            return "❔ مش معروف (دعوة اتمسحت أو البوت ملوش Manage Server)"
        return f"`{inv.code}` • الداعي: {mention_id(inv.inviter_id)}"

    # ───── الأعضاء والفويس ─────
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        guild = member.guild
        inv, kind = await self._find_invite(member)
        try:
            await self._remember(member, inv, kind)
            total = await self._invited_total(guild.id, inv.inviter_id if inv else None)
        except Exception:
            log.warning("Couldn't store invite for %s in guild %s", member.id, guild.id, exc_info=True)
            total = 0

        age = discord.utils.utcnow() - member.created_at
        fresh = age.days < 7
        fields: list[tuple] = [
            ("👤 العضو", who(member), True),
            ("🎂 عمر الحساب", f"{age_text(age)}\n{discord.utils.format_dt(member.created_at, 'D')}", True),
            ("👥 رقم العضو", f"#{guild.member_count}", True),
            ("🔗 دخل بإيه", self._invite_summary(inv, kind)),
        ]
        if fresh and not member.bot:
            fields.append(("⚠️ تنبيه", "الحساب جديد (أقل من أسبوع)"))
        await self.send(guild, "joins", "🤖 بوت دخل" if member.bot else "📥 عضو دخل", fields, member,
                        event="member_join", color=ORANGE if fresh and not member.bot else GREEN)

        # لوج الدعوات
        if inv is not None:
            uses = f"{inv.uses}/{inv.max_uses}" if inv.max_uses else str(inv.uses)
            await self.send(guild, "invites", "🔗 دخل بدعوة",
                            [("👤 العضو", who(member), True),
                             ("📨 الداعي", mention_id(inv.inviter_id), True),
                             ("🎫 الكود", f"`{inv.code}`", True),
                             ("📍 الروم", f"<#{inv.channel_id}>" if inv.channel_id else "—", True),
                             ("🔢 الاستخدامات", uses, True),
                             ("🏆 إجمالي دعوات الداعي", f"**{total}** عضو", True)],
                            member, event="invite_join", color=GREEN)
        else:
            await self.send(guild, "invites", "🔗 دخول بدون دعوة معروفة",
                            [("👤 العضو", who(member), True), ("🔗 المصدر", self._invite_summary(inv, kind), True)],
                            member, event="invite_join", color=GOLD)

    @commands.Cog.listener()
    async def on_raw_member_remove(self, payload: discord.RawMemberRemoveEvent) -> None:
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        user = payload.user
        member = user if isinstance(user, discord.Member) else None
        fields: list[tuple] = [("👤 العضو", who(user), True)]
        if member and member.joined_at:
            fields.append(("⏱️ فضل في السيرفر", age_text(discord.utils.utcnow() - member.joined_at), True))
        fields.append(("👥 الأعضاء دلوقتي", str(guild.member_count), True))
        try:
            row = await self.bot.db.fetchone(
                "SELECT code, inviter_id, kind FROM member_invites WHERE guild_id=? AND user_id=?",
                (guild.id, user.id))
        except Exception:
            row = None
        if row and row["inviter_id"]:
            fields.append(("🔗 كان داخل بدعوة", f"{mention_id(row['inviter_id'])} • `{row['code']}`"))
        elif row and row["kind"] == "vanity":
            fields.append(("🔗 كان داخل بدعوة", "الرابط المخصص للسيرفر"))
        if member:
            roles = [r.mention for r in member.roles[:0:-1]]
            if roles:
                fields.append(("🏷️ كان معاه رولات", " ".join(roles[:15]) + (" …" if len(roles) > 15 else "")))
        await self.send(guild, "joins", "📤 عضو خرج", fields, user, event="member_leave", color=RED)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState,
                                    after: discord.VoiceState) -> None:
        if before.channel == after.channel:
            return
        if before.channel is None:
            title, where, color = "🟢 دخل فويس", after.channel.mention, GREEN
        elif after.channel is None:
            title, where, color = "🔴 خرج من فويس", before.channel.mention, RED
        else:
            title, where, color = "🔁 اتنقل", f"{before.channel.mention} ➜ {after.channel.mention}", BLUE
        ev = "voice_join" if before.channel is None else "voice_leave" if after.channel is None else "voice_move"
        await self.send(member.guild, "voice", title,
                        [("👤 العضو", who(member), True), ("🎙️ الروم", where, True)], member, event=ev,
                        channel_id=(after.channel or before.channel).id, color=color)

    # ───── الدعوات: إنشاء ومسح ─────
    def _guild_of(self, invite: discord.Invite) -> discord.Guild | None:
        if isinstance(invite.guild, discord.Guild):
            return invite.guild
        return self.bot.get_guild(invite.guild.id) if invite.guild else None

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite) -> None:
        guild = self._guild_of(invite)
        if guild is None:
            return
        self._cache.setdefault(guild.id, {})[invite.code] = Inv.of(invite)
        expires = (discord.utils.format_dt(discord.utils.utcnow() + dt.timedelta(seconds=invite.max_age), "R")
                   if invite.max_age else "مش بتنتهي")
        await self.send(guild, "invites", "➕ دعوة جديدة",
                        [("👤 المنشئ", who(invite.inviter), True),
                         ("📍 الروم", f"<#{invite.channel.id}>" if invite.channel else "—", True),
                         ("⏳ بتنتهي", expires, True),
                         ("🔢 أقصى استخدام", str(invite.max_uses) if invite.max_uses else "مفتوح", True),
                         ("🎫 عضوية مؤقتة", "أيوه" if invite.temporary else "لا", True),
                         ("🔗 الرابط", invite.url)],
                        invite.inviter, event="invite_create", color=GREEN)

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite) -> None:
        guild = self._guild_of(invite)
        if guild is None:
            return
        cached = self._cache.get(guild.id, {}).get(invite.code)
        # منسيبهاش تتمسح فوراً عشان لو كانت آخر استخدام يلحق تتحسب في on_member_join
        asyncio.get_running_loop().call_later(15, self._forget, guild.id, invite.code)
        spent = bool(cached and cached.max_uses and cached.uses + 1 >= cached.max_uses)
        title = "⌛ دعوة خلصت استخداماتها" if spent else "🗑️ دعوة اتمسحت أو انتهت"
        fields: list[tuple] = [("🎫 الكود", f"`{invite.code}`", True)]
        channel_id = invite.channel.id if invite.channel else (cached.channel_id if cached else None)
        fields.append(("📍 الروم", f"<#{channel_id}>" if channel_id else "—", True))
        if cached:
            fields.append(("👤 المنشئ", mention_id(cached.inviter_id), True))
            fields.append(("🔢 الاستخدامات", f"{cached.uses}/{cached.max_uses}" if cached.max_uses
                           else str(cached.uses), True))
        await self.send(guild, "invites", title, fields, event="invite_delete", color=RED)

    # ───── سجل ديسكورد (مين عمل إيه) ─────
    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry) -> None:
        action = entry.action.name
        tgt = safe_target(entry)
        target = f"<@{tgt.id}>\n`{tgt.id}`" if tgt is not None and getattr(tgt, "id", None) else "—"
        base: list[tuple] = [("🛡️ بواسطة", mention_id(entry.user_id), True)]
        reason = [("📄 السبب", box(entry.reason))] if entry.reason else []
        avatar_user = tgt if getattr(tgt, "display_avatar", None) else None

        if action in MOD_ACTIONS:
            word, emoji, color = MOD_ACTIONS[action]
            extra: list[tuple] = []
            removed = getattr(entry.extra, "members_removed", None)
            if removed is not None:
                extra.append(("🔢 العدد", str(removed), True))
            await self.send(entry.guild, "mod", f"{emoji} {word}",
                            [("👤 العضو", target, True), *base, *extra, *reason], avatar_user,
                            event="member_ban" if action in ("ban", "unban") else None, color=color,
                            icon="member_kick" if action == "member_prune" else f"member_{action}")
        elif action == "member_update":
            if hasattr(entry.after, "timed_out_until"):
                until = entry.after.timed_out_until
                value = discord.utils.format_dt(until, "R") if until else "اتشال التايم أوت"
                await self.send(entry.guild, "mod", "⏳ تايم أوت" if until else "✅ فك تايم أوت",
                                [("👤 العضو", target, True), *base, ("⏰ ينتهي", value, True), *reason],
                                avatar_user, event="member_timeout", color=ORANGE if until else GREEN)
            if hasattr(entry.after, "nick"):
                await self.send(entry.guild, "members", "📝 اسم اتغير",
                                [("👤 العضو", target, True), *base,
                                 ("⬅️ قبل", box(str(entry.before.nick or "—")), True),
                                 ("➡️ بعد", box(str(entry.after.nick or "—")), True)],
                                avatar_user, event="member_nick", color=BLUE)
        elif action == "member_role_update":
            added = " ".join(f"<@&{r.id}>" for r in getattr(entry.after, "roles", []))
            removed = " ".join(f"<@&{r.id}>" for r in getattr(entry.before, "roles", []))
            fields = [("👤 العضو", target, True), *base]
            if added:
                fields.append(("➕ اتضاف", added))
            if removed:
                fields.append(("➖ اتشال", removed))
            color = GREEN if added and not removed else RED if removed and not added else BLUE
            await self.send(entry.guild, "members", "🏷️ رولات اتغيرت", fields, avatar_user,
                            event="member_roles", color=color)
        else:
            thing, _, verb = action.rpartition("_")
            if thing in TARGET_WORDS and verb in SERVER_WORDS:
                channel_type = getattr(tgt, "type", None) or getattr(entry.after, "type", None) \
                    or getattr(entry.before, "type", None)
                name = getattr(tgt, "name", None) or getattr(entry.before, "name", None) \
                    or getattr(entry.after, "name", None) or str(getattr(tgt, "id", "—"))
                emoji, color = SERVER_STYLE[verb]
                await self.send(entry.guild, "server", f"{emoji} {SERVER_WORDS[verb]} {TARGET_WORDS[thing]}",
                                [("🏷️ الاسم", str(name), True), *base, *reason],
                                event="role_change" if thing == "role"
                                else "channel_change" if thing in ("channel", "overwrite", "thread") else None,
                                color=color, icon=server_icon(thing, verb, channel_type))

    # ───── أوامر البوت ─────
    @commands.Cog.listener()
    async def on_app_command_completion(self, interaction: discord.Interaction, command: Any) -> None:
        if interaction.guild is None:
            return
        args = "\n".join(f"{k}: {getattr(v, 'mention', v)}" for k, v in interaction.namespace)
        fields: list[tuple] = [("👤 العضو", who(interaction.user), True),
                               ("📍 الروم", f"<#{interaction.channel_id}>", True)]
        if args:
            fields.append(("⚙️ التفاصيل", box(args)))
        await self.send(interaction.guild, "bot", "🤖 أمر اتنفذ", fields, interaction.user,
                        description=f"`/{command.qualified_name}`")

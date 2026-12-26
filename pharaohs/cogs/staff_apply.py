"""نظام التقديم للإدارة (جزء من نظام التذاكر).

زرار في لوحة التذاكر → نموذج من 5 أسئلة → طلب في روم المراجعة بـ 3 أزرار:
  ❌ رفض (بسبب اختياري) • 💬 رد مخصص (تذكرة خاصة مع المقدّم) • ✅ قبول (اختيار الرولات)
الإعداد: /ticket setup ← زرار «تقديم الإدارة».
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from pathlib import Path
from typing import Any

import aiosqlite
import discord

from pharaohs.logsetup import log
from pharaohs.utils.tickets_db import join_ids, parse_ids

# داتابيز مستقلة جنب داتابيز البوت (مبتلمسش جداولك)
DB_FILE = Path(os.getenv("DB_PATH", "pharaohs.db")).resolve().parent / "staff_apply.db"
INTERVIEW_TYPE = 0          # type_id للتذاكر اللي جاية من التقديم
OPEN = ("pending", "interview")
STATUS = {"pending": ("⏳ مستني المراجعة", 0xF1C40F), "interview": ("💬 في مقابلة", 0x3498DB),
          "accepted": ("✅ اتقبل", 0x2ECC71), "rejected": ("❌ اترفض", 0xE74C3C)}
DEFAULTS = {"enabled": 1, "channel_id": None, "reviewer_roles": "", "grant_roles": "", "min_age": 13, "cooldown_days": 7}
QUESTIONS = (  # (المفتاح، عنوان الحقل ≤45 حرف، طويل؟، أقصى طول)
    ("name", "اسمك", False, 60),
    ("age", "عمرك", False, 3),
    ("experience", "كنت إداري في سيرفر تاني قبل كدا؟", True, 500),
    ("bio", "حطيت شعار ولينك السيرفر في البايو؟", False, 100),
    ("why", "إيه اللي خلاك تختار سيرفرنا؟", True, 800),
)


class ApplyDB:
    async def _run(self, sql: str, args: tuple = (), *, fetch: bool = False) -> Any:
        async with aiosqlite.connect(DB_FILE) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(sql, args)
            if fetch:
                return [dict(r) for r in await cur.fetchall()]
            await db.commit()
            return cur

    async def ensure(self) -> None:
        DB_FILE.parent.mkdir(parents=True, exist_ok=True)
        await self._run("""CREATE TABLE IF NOT EXISTS apply_config (guild_id INTEGER PRIMARY KEY, enabled INTEGER DEFAULT 1,
            channel_id INTEGER, reviewer_roles TEXT DEFAULT '', grant_roles TEXT DEFAULT '', min_age INTEGER DEFAULT 13, cooldown_days INTEGER DEFAULT 7)""")
        await self._run("""CREATE TABLE IF NOT EXISTS applications (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER, user_id INTEGER,
            name TEXT, age TEXT, experience TEXT, bio TEXT, why TEXT, status TEXT DEFAULT 'pending', created_ts INTEGER, decided_ts INTEGER,
            decided_by INTEGER, note TEXT DEFAULT '', msg_channel_id INTEGER, msg_id INTEGER, ticket_channel_id INTEGER)""")
        # طلب مفتوح واحد بس لكل عضو
        await self._run("CREATE UNIQUE INDEX IF NOT EXISTS apply_one_open ON applications (guild_id, user_id) WHERE status IN ('pending','interview')")

    async def config(self, gid: int) -> dict[str, Any]:
        rows = await self._run("SELECT * FROM apply_config WHERE guild_id=?", (gid,), fetch=True)
        cfg = dict(rows[0]) if rows else {"guild_id": gid, **DEFAULTS}
        cfg["reviewer_ids"] = parse_ids(cfg["reviewer_roles"])
        cfg["grant_ids"] = parse_ids(cfg["grant_roles"])
        return cfg

    async def set_config(self, gid: int, **fields: Any) -> None:
        if not set(fields) <= set(DEFAULTS):
            raise ValueError("unknown field")
        await self._run("INSERT OR IGNORE INTO apply_config (guild_id) VALUES (?)", (gid,))
        cols = ", ".join(f"{k}=?" for k in fields)
        await self._run(f"UPDATE apply_config SET {cols} WHERE guild_id=?", (*fields.values(), gid))

    async def get(self, aid: int) -> dict[str, Any] | None:
        rows = await self._run("SELECT * FROM applications WHERE id=?", (aid,), fetch=True)
        return rows[0] if rows else None

    async def latest(self, gid: int, uid: int) -> dict[str, Any] | None:
        rows = await self._run("SELECT * FROM applications WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 1", (gid, uid), fetch=True)
        return rows[0] if rows else None

    async def create(self, gid: int, uid: int, data: dict[str, str]) -> int | None:
        try:
            cur = await self._run("INSERT INTO applications (guild_id, user_id, name, age, experience, bio, why, created_ts) VALUES (?,?,?,?,?,?,?,?)",
                                  (gid, uid, *(data[q[0]] for q in QUESTIONS), int(time.time())))
        except aiosqlite.IntegrityError:
            return None
        return cur.lastrowid

    async def update(self, aid: int, **fields: Any) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        await self._run(f"UPDATE applications SET {cols} WHERE id=?", (*fields.values(), aid))

    async def move(self, aid: int, status: str, by: int | None = None, note: str = "") -> bool:
        """تغيير الحالة لو الطلب لسه مفتوح (بيمنع إن اتنين إداريين يقرروا في نفس اللحظة)."""
        cur = await self._run("UPDATE applications SET status=?, decided_by=?, decided_ts=?, note=? WHERE id=? AND status IN ('pending','interview')",
                              (status, by, int(time.time()), note, aid))
        return cur.rowcount == 1

    async def delete(self, aid: int) -> None:
        await self._run("DELETE FROM applications WHERE id=?", (aid,))


# ═════════════════════════════ أزرار المراجعة (دايمة) ═════════════════════════════
class ReviewButton(discord.ui.DynamicItem[discord.ui.Button], template=r"ph:ap:(?P<act>rej|reply|acc):(?P<aid>\d+)"):
    LOOK = {"rej": ("رفض", "✖️", discord.ButtonStyle.danger),
            "reply": ("رد مخصص", "💬", discord.ButtonStyle.primary),
            "acc": ("قبول", "✔️", discord.ButtonStyle.success)}

    def __init__(self, act: str, aid: int) -> None:
        label, emoji, style = self.LOOK[act]
        super().__init__(discord.ui.Button(label=label, emoji=emoji, style=style, custom_id=f"ph:ap:{act}:{aid}"))
        self.act, self.aid = act, aid

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Item, match: re.Match[str]) -> "ReviewButton":
        return cls(match["act"], int(match["aid"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog: Any = interaction.client.get_cog("Tickets")  # type: ignore[attr-defined]
        if cog is not None:
            await cog.apply.on_review(interaction, self.act, self.aid)


def review_view(aid: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for act in ("acc", "reply", "rej"):
        view.add_item(ReviewButton(act, aid))
    return view


# ═════════════════════════════ نماذج ═════════════════════════════
class ApplyModal(discord.ui.Modal, title="📝 تقديم للإدارة"):
    def __init__(self, mgr: "Applications", old: dict[str, str] | None = None) -> None:
        super().__init__()
        self.mgr = mgr
        self.inputs: dict[str, discord.ui.TextInput] = {}
        for key, label, long, size in QUESTIONS:
            box = discord.ui.TextInput(label=label, max_length=size, default=(old or {}).get(key),
                                       style=discord.TextStyle.paragraph if long else discord.TextStyle.short)
            self.inputs[key] = box
            self.add_item(box)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.mgr.submit(interaction, {k: str(v.value).strip() for k, v in self.inputs.items()})


class RetryView(discord.ui.View):
    def __init__(self, mgr: "Applications", data: dict[str, str]) -> None:
        super().__init__(timeout=300)
        self.mgr, self.data = mgr, data

    @discord.ui.button(label="عدّل وابعت تاني", emoji="✏️", style=discord.ButtonStyle.primary)
    async def _retry(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(ApplyModal(self.mgr, self.data))


class RejectModal(discord.ui.Modal, title="رفض الطلب"):
    reason = discord.ui.TextInput(label="السبب (اختياري، بيوصل للعضو)", style=discord.TextStyle.paragraph, required=False, max_length=400)

    def __init__(self, mgr: "Applications", aid: int) -> None:
        super().__init__()
        self.mgr, self.aid = mgr, aid

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.mgr.reject(interaction, self.aid, str(self.reason.value or "").strip())


class ReplyModal(discord.ui.Modal, title="رد مخصص"):
    text = discord.ui.TextInput(label="رسالتك للمقدّم", style=discord.TextStyle.paragraph, max_length=1000,
                                placeholder="مثلًا: عايزين نسألك كام سؤال قبل القرار")

    def __init__(self, mgr: "Applications", aid: int) -> None:
        super().__init__()
        self.mgr, self.aid = mgr, aid

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.mgr.open_interview(interaction, self.aid, str(self.text.value).strip())


class GrantView(discord.ui.View):
    """اختيار الرول: من القايمة المسموحة لو متحددة، وإلا أي رول تحت رولك."""

    def __init__(self, mgr: "Applications", aid: int, roles: list[discord.Role] | None) -> None:
        super().__init__(timeout=180)
        self.mgr, self.aid = mgr, aid
        self.restricted = roles is not None
        if roles is None:
            self.sel: Any = discord.ui.RoleSelect(placeholder="هتديله رول إيه؟", min_values=1, max_values=5)
        else:
            roles = roles[:25]
            self.sel = discord.ui.Select(placeholder="هتديله رول إيه؟", min_values=1, max_values=min(5, len(roles)),
                                         options=[discord.SelectOption(label=r.name[:100], value=str(r.id)) for r in roles])
        self.sel.callback = self._picked
        self.add_item(self.sel)

    async def _picked(self, interaction: discord.Interaction) -> None:
        ids = [int(v) if self.restricted else v.id for v in self.sel.values]
        await self.mgr.accept(interaction, self.aid, ids)


# ═════════════════════════════ المدير ═════════════════════════════
class Applications:
    def __init__(self, cog: Any, control_view: type) -> None:
        self.cog, self.control_view = cog, control_view
        self.db = ApplyDB()
        self._locks: dict[int, asyncio.Lock] = {}

    async def setup(self) -> None:
        await self.db.ensure()
        self.cog.bot.add_dynamic_items(ReviewButton)

    # ───── صلاحيات ورومات ─────
    async def is_reviewer(self, member: Any) -> bool:
        if self.cog.is_admin(member):
            return True
        guild = getattr(member, "guild", None)
        if guild is None:
            return False
        allowed = set((await self.db.config(guild.id))["reviewer_ids"])
        return any(r.id in allowed for r in member.roles)

    async def review_channel(self, guild: discord.Guild) -> discord.TextChannel | None:
        cid = (await self.db.config(guild.id))["channel_id"] or (await self.cog.store.config(guild.id)).get("log_channel_id")
        ch = guild.get_channel(cid or 0)
        return ch if isinstance(ch, discord.TextChannel) else None

    @staticmethod
    async def member(guild: discord.Guild, uid: int) -> discord.Member | None:
        m = guild.get_member(uid)
        if m is not None:
            return m
        try:
            return await guild.fetch_member(uid)
        except discord.HTTPException:
            return None

    @staticmethod
    async def dm(user: discord.Member | None, title: str, text: str, color: int) -> bool:
        if user is None:
            return False
        try:
            await user.send(embed=discord.Embed(title=title, description=text, color=color))
            return True
        except discord.HTTPException:
            return False

    # ───── كارت الطلب ─────
    def card(self, guild: discord.Guild, app: dict[str, Any]) -> discord.Embed:
        state, color = STATUS[app["status"]]
        e = discord.Embed(title=f"📝 طلب إدارة #{app['id']:04d}", color=color, description=f"<@{app['user_id']}> • `{app['user_id']}`\n**الحالة:** {state}")
        e.add_field(name="👤 الاسم", value=app["name"] or "—")
        e.add_field(name="🎂 العمر", value=app["age"] or "—")
        m = guild.get_member(app["user_id"])
        if m is not None:
            e.set_thumbnail(url=m.display_avatar.url)
            joined = f"<t:{int(m.joined_at.timestamp())}:R>" if m.joined_at else "—"
            e.add_field(name="📅 السيرفر / الحساب", value=f"دخل {joined}\nالحساب <t:{int(m.created_at.timestamp())}:R>")
        e.add_field(name="🛡️ خبرة سابقة", value=app["experience"][:1024] or "—", inline=False)
        e.add_field(name="🔗 الشعار واللينك في البايو (راجعه بنفسك)", value=app["bio"] or "—", inline=False)
        e.add_field(name="❤️ ليه سيرفرنا", value=app["why"][:1024] or "—", inline=False)
        if app.get("ticket_channel_id") and app["status"] == "interview":
            e.add_field(name="🎫 المقابلة", value=f"<#{app['ticket_channel_id']}>", inline=False)
        if app["status"] in ("accepted", "rejected"):
            by = f"<@{app['decided_by']}>" if app.get("decided_by") else "—"
            e.add_field(name="القرار", value=f"بواسطة {by} • <t:{app['decided_ts']}:f>\n{app.get('note') or ''}"[:1024], inline=False)
        return e

    async def refresh_card(self, guild: discord.Guild, aid: int) -> None:
        app = await self.db.get(aid)
        ch = guild.get_channel((app or {}).get("msg_channel_id") or 0)
        if app is None or not isinstance(ch, discord.TextChannel):
            return
        try:
            await ch.get_partial_message(app["msg_id"]).edit(embed=self.card(guild, app), view=review_view(aid) if app["status"] in OPEN else None)
        except discord.HTTPException as e:
            log.warning("apply card refresh failed for %s: %s", aid, e)

    # ───── التقديم ─────
    async def blocked_reason(self, guild: discord.Guild, user: discord.Member) -> str | None:
        cfg = await self.db.config(guild.id)
        if not cfg["enabled"]:
            return "🔒 التقديم للإدارة مقفول حاليًا."
        if await self.review_channel(guild) is None:
            return "⚙️ روم مراجعة الطلبات لسه متحددش، بلّغ الإدارة."
        last = await self.db.latest(guild.id, user.id)
        if last and last["status"] in OPEN:
            return "⏳ عندك طلب مفتوح بالفعل، استنى رد الإدارة."
        if last and last["status"] == "rejected":
            until = last["decided_ts"] + cfg["cooldown_days"] * 86400
            if until > time.time():
                return f"⏳ تقدر تقدّم تاني <t:{until}:R>."
        return None

    async def start(self, interaction: discord.Interaction) -> None:
        guild, user = interaction.guild, interaction.user
        if guild is None or not isinstance(user, discord.Member):
            return
        if reason := await self.blocked_reason(guild, user):
            await interaction.response.send_message(reason, ephemeral=True)
            return
        await interaction.response.send_modal(ApplyModal(self))

    async def submit(self, interaction: discord.Interaction, data: dict[str, str]) -> None:
        guild, user = interaction.guild, interaction.user
        if guild is None or not isinstance(user, discord.Member):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)

        async def say(msg: str, **kw: Any) -> None:
            await interaction.followup.send(msg, ephemeral=True, **kw)

        if reason := await self.blocked_reason(guild, user):
            return await say(reason)
        cfg = await self.db.config(guild.id)
        try:
            age = int(data["age"])      # بيقبل الأرقام العربي كمان
        except ValueError:
            return await say("❌ اكتب عمرك أرقام بس.", view=RetryView(self, data))
        if not cfg["min_age"] <= age <= 99:
            return await say(f"❌ العمر لازم يكون من **{cfg['min_age']}** لـ 99.", view=RetryView(self, data))
        data["age"] = str(age)
        channel = await self.review_channel(guild)
        aid = await self.db.create(guild.id, user.id, data)
        if aid is None:
            return await say("⏳ طلبك اتبعت بالفعل.")
        app = await self.db.get(aid)
        assert app is not None and channel is not None
        roles = [r for r in (guild.get_role(i) for i in cfg["reviewer_ids"]) if r]
        try:
            msg = await channel.send(content=" ".join(r.mention for r in roles) or None, embed=self.card(guild, app), view=review_view(aid),
                                     allowed_mentions=discord.AllowedMentions(roles=roles))
        except discord.HTTPException:
            await self.db.delete(aid)
            return await say("❌ معرفتش أبعت الطلب (صلاحيات روم المراجعة). بلّغ الإدارة.", view=RetryView(self, data))
        await self.db.update(aid, msg_channel_id=channel.id, msg_id=msg.id)
        await say(f"✅ طلبك **#{aid:04d}** وصل للإدارة. هيجيلك الرد في الخاص، فخلّي الخاص مفتوح.")

    # ───── المراجعة ─────
    async def _check(self, interaction: discord.Interaction, aid: int) -> dict[str, Any] | None:
        app = await self.db.get(aid)
        msg = None
        if not await self.is_reviewer(interaction.user):
            msg = "🔒 ده للإدارة المسؤولة عن الطلبات بس."
        elif app is None or interaction.guild is None or app["guild_id"] != interaction.guild.id:
            msg = "❌ الطلب ده مش موجود."
        elif app["status"] not in OPEN:
            msg = "الطلب ده اتقرر فيه خلاص."
        elif app["user_id"] == interaction.user.id:
            msg = "مينفعش تراجع طلبك بنفسك."
        if msg:
            await interaction.response.send_message(msg, ephemeral=True)
            return None
        return app

    async def on_review(self, interaction: discord.Interaction, act: str, aid: int) -> None:
        if await self._check(interaction, aid) is None:
            return
        if act == "rej":
            return await interaction.response.send_modal(RejectModal(self, aid))
        if act == "reply":
            return await interaction.response.send_modal(ReplyModal(self, aid))
        guild = interaction.guild
        assert guild is not None
        allowed = (await self.db.config(guild.id))["grant_ids"]
        roles = None
        if allowed:
            roles = [r for r in (guild.get_role(i) for i in allowed) if r and self.role_problem(interaction.user, r) is None]
            if not roles:
                return await interaction.response.send_message("❌ مفيش رول من المسموحة تقدر إنت والبوت تدّوه. راجع ترتيب الرولات.", ephemeral=True)
        await interaction.response.send_message("اختار الرول (أول ما تختار، العضو هيتقبل):", view=GrantView(self, aid, roles), ephemeral=True)

    @staticmethod
    def role_problem(reviewer: Any, role: discord.Role) -> str | None:
        guild = role.guild
        if role.is_default() or role.managed:
            return "رول تلقائي مينفعش يتدي"
        if role >= guild.me.top_role:
            return "أعلى من رول البوت"
        if reviewer.id != guild.owner_id:
            if role >= reviewer.top_role:
                return "أعلى من رولك أو زيه"
            if role.permissions.administrator and not reviewer.guild_permissions.administrator:
                return "فيه Administrator وإنت معندكش"
        return None

    async def accept(self, interaction: discord.Interaction, aid: int, role_ids: list[int]) -> None:
        app = await self._check(interaction, aid)
        if app is None:
            return
        guild = interaction.guild
        assert guild is not None
        allowed = (await self.db.config(guild.id))["grant_ids"]
        roles = [r for r in (guild.get_role(i) for i in role_ids) if r and (not allowed or r.id in allowed)]
        bad = [f"**{r.name}**: {p}" for r in roles if (p := self.role_problem(interaction.user, r))]
        if bad or not roles:
            return await interaction.response.send_message("❌ " + ("\n".join(bad) or "الرول مش متاح."), ephemeral=True)
        await interaction.response.defer()
        member = await self.member(guild, app["user_id"])
        if member is None:
            return await interaction.edit_original_response(content="❌ العضو مبقاش في السيرفر. تقدر ترفض الطلب.", view=None)
        note = "الرول: " + " ".join(r.mention for r in roles)
        if not await self.db.move(aid, "accepted", interaction.user.id, note):
            return await interaction.edit_original_response(content="حد تاني قرر في الطلب قبلك.", view=None)
        try:
            await member.add_roles(*roles, reason=f"قبول طلب إدارة #{aid} بواسطة {interaction.user}")
        except discord.HTTPException:
            await self.db.update(aid, status=app["status"], decided_by=None, decided_ts=None, note="")
            return await interaction.edit_original_response(content="❌ معرفتش أدّي الرول. اتأكد إن البوت معاه **Manage Roles**.", view=None)
        names = "، ".join(r.name for r in roles)
        sent = await self.dm(member, "🎉 مبروك! اتقبلت في الإدارة", f"طلبك في **{guild.name}** اتقبل.\nرولك الجديد: **{names}**", 0x2ECC71)
        await self.refresh_card(guild, aid)
        await interaction.edit_original_response(content=f"✅ اتقبل {member.mention} وخد **{names}**" + ("" if sent else " (خاصه مقفول)"), view=None)
        await self._announce(guild, app, f"🎉 {member.mention} اتقبل في الإدارة.")

    async def reject(self, interaction: discord.Interaction, aid: int, reason: str) -> None:
        app = await self._check(interaction, aid)
        if app is None:
            return
        guild = interaction.guild
        assert guild is not None
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not await self.db.move(aid, "rejected", interaction.user.id, f"السبب: {reason}" if reason else ""):
            return await interaction.followup.send("حد تاني قرر في الطلب قبلك.", ephemeral=True)
        member = await self.member(guild, app["user_id"])
        sent = await self.dm(member, "بخصوص طلب الإدارة", f"للأسف طلبك في **{guild.name}** اترفض." + (f"\n**السبب:** {reason}" if reason else ""), 0xE74C3C)
        await self.refresh_card(guild, aid)
        await interaction.followup.send("✅ اترفض الطلب." + ("" if sent else " (معرفتش أبعتله في الخاص)"), ephemeral=True)
        await self._announce(guild, app, "تم رفض الطلب." + (f"\n**السبب:** {reason}" if reason else ""))

    async def _announce(self, guild: discord.Guild, app: dict[str, Any], text: str) -> None:
        ch = guild.get_channel(app.get("ticket_channel_id") or 0)
        if isinstance(ch, discord.TextChannel):
            try:
                await ch.send(embed=discord.Embed(description=text, color=0x8B5CF6))
            except discord.HTTPException:
                pass

    # ───── رد مخصص: تذكرة بين الإداري والمقدّم ─────
    async def open_interview(self, interaction: discord.Interaction, aid: int, text: str) -> None:
        if await self._check(interaction, aid) is None:
            return
        guild, admin = interaction.guild, interaction.user
        assert guild is not None and isinstance(admin, discord.Member)
        await interaction.response.defer(ephemeral=True, thinking=True)

        async def say(msg: str) -> None:
            await interaction.followup.send(msg, ephemeral=True)

        async with self._locks.setdefault(aid, asyncio.Lock()):
            app = await self.db.get(aid)
            if app is None or app["status"] not in OPEN:
                return await say("الطلب ده اتقرر فيه خلاص.")
            member = await self.member(guild, app["user_id"])
            if member is None:
                return await say("❌ العضو مبقاش في السيرفر.")
            message = discord.Embed(description=text, color=0x3498DB)
            message.set_author(name=admin.display_name, icon_url=admin.display_avatar.url)
            perms = dict(view_channel=True, send_messages=True, read_message_history=True, attach_files=True, embed_links=True)
            channel = guild.get_channel(app["ticket_channel_id"] or 0)
            old = await self.cog.store.by_channel(channel.id) if isinstance(channel, discord.TextChannel) else None
            if old and old["status"] == "open":   # فيه مقابلة مفتوحة: نكمل فيها
                await channel.set_permissions(admin, **perms)
                await channel.send(content=member.mention, embed=message)
                return await say(f"✅ ردك اتبعت في {channel.mention}")
            cfg = await self.cog.store.config(guild.id)
            number = await self.cog.store.next_number(guild.id)
            overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
                          member: discord.PermissionOverwrite(**perms), admin: discord.PermissionOverwrite(**perms),
                          guild.me: discord.PermissionOverwrite(**perms, manage_channels=True, manage_messages=True)}
            try:
                channel = await guild.create_text_channel(f"تقديم-{number:04d}", category=await self.cog._category(guild, cfg),
                                                          overwrites=overwrites, reason=f"مقابلة طلب إدارة #{aid}")
            except discord.HTTPException:
                return await say("❌ معرفتش أعمل الروم. اتأكد من صلاحية **Manage Channels**.")
            tid = await self.cog.store.create(guild.id, member.id, INTERVIEW_TYPE, "تقديم إدارة", channel.id, number)
            self.cog._channels[channel.id] = tid
            await self.cog.store.set_claim(tid, admin.id)
            ticket = await self.cog.store.by_id(tid)
            welcome = {"welcome": "أهلًا {user} 👋 دي تذكرة خاصة بخصوص طلبك للإدارة."}
            embed = self.cog.ticket_embed(guild, ticket, welcome, cfg)
            await channel.send(content=f"{member.mention} {admin.mention}", embed=embed,
                               view=self.control_view(self.cog, admin.id, bool(cfg["claim"])),
                               allowed_mentions=discord.AllowedMentions(users=True))
            await channel.send(embed=message)
            await self.db.update(aid, status="interview", ticket_channel_id=channel.id)
            app = await self.db.get(aid)
            assert app is not None
            # نسخة من الطلب بأزرار القرار جوه التذكرة (الأزرار للإدارة بس)
            await channel.send(embed=self.card(guild, app), view=review_view(aid))
        await self.refresh_card(guild, aid)
        await self.dm(member, "💬 الإدارة ردت على طلبك", f"اتفتحتلك تذكرة في **{guild.name}**: {channel.mention}", 0x3498DB)
        await say(f"✅ اتفتحت المقابلة: {channel.mention}")


# ═════════════════════════════ الإعداد ═════════════════════════════
class NumbersModal(discord.ui.Modal, title="حدود التقديم"):
    age = discord.ui.TextInput(label="أقل عمر (13-99)", max_length=2)
    days = discord.ui.TextInput(label="يقدّم تاني بعد الرفض بكام يوم؟", max_length=3)

    def __init__(self, view: "ApplySetupView", cfg: dict[str, Any]) -> None:
        super().__init__()
        self.view = view
        self.age.default, self.days.default = str(cfg["min_age"]), str(cfg["cooldown_days"])

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            age, days = int(str(self.age.value)), int(str(self.days.value))
        except ValueError:
            return await interaction.response.send_message("❌ اكتب أرقام بس.", ephemeral=True)
        await self.view.save(interaction, min_age=min(99, max(13, age)), cooldown_days=min(365, max(0, days)))


class ApplySetupView(discord.ui.View):
    def __init__(self, mgr: Applications, user_id: int) -> None:
        super().__init__(timeout=600)
        self.mgr, self.user_id = mgr, user_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.user_id and self.mgr.cog.is_admin(interaction.user):
            return True
        await interaction.response.send_message("🔒 للأدمن اللي فتح الإعداد بس.", ephemeral=True)
        return False

    async def summary(self, guild: discord.Guild) -> discord.Embed:
        cfg = await self.mgr.db.config(guild.id)
        ch = await self.mgr.review_channel(guild)
        roles = lambda ids, empty: " ".join(f"<@&{i}>" for i in ids) or empty  # noqa: E731
        e = discord.Embed(title="📝 إعداد التقديم للإدارة", color=0x8B5CF6)
        e.add_field(name="الحالة", value="🟢 مفتوح" if cfg["enabled"] else "🔴 مقفول")
        e.add_field(name="روم المراجعة", value=ch.mention if ch else "❌ حدده")
        e.add_field(name="الحدود", value=f"أقل عمر {cfg['min_age']} • إعادة بعد {cfg['cooldown_days']} يوم")
        e.add_field(name="مين يراجع", value=roles(cfg["reviewer_ids"], "الأدمن بس (Manage Server)"), inline=False)
        e.add_field(name="الرولات اللي ينفع تتدي", value=roles(cfg["grant_ids"], "أي رول تحت رول المراجع"), inline=False)
        e.set_footer(text="بعد الفتح/القفل اللوحة المنشورة بتتحدّث لوحدها")
        return e

    async def save(self, interaction: discord.Interaction, **fields: Any) -> None:
        guild = interaction.guild
        assert guild is not None
        await interaction.response.defer()
        await self.mgr.db.set_config(guild.id, **fields)
        if "enabled" in fields:
            await self.mgr.cog.refresh_panel(guild)
        await interaction.edit_original_response(embed=await self.summary(guild), view=self)

    @discord.ui.select(cls=discord.ui.ChannelSelect, channel_types=[discord.ChannelType.text], placeholder="📥 روم مراجعة الطلبات", row=0)
    async def _channel(self, interaction: discord.Interaction, sel: discord.ui.ChannelSelect) -> None:
        await self.save(interaction, channel_id=sel.values[0].id)

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="👮 مين يراجع الطلبات", min_values=0, max_values=10, row=1)
    async def _reviewers(self, interaction: discord.Interaction, sel: discord.ui.RoleSelect) -> None:
        await self.save(interaction, reviewer_roles=join_ids([r.id for r in sel.values if not r.is_default()]))

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="🎖️ الرولات اللي ينفع تتدي للمقبول", min_values=0, max_values=25, row=2)
    async def _grants(self, interaction: discord.Interaction, sel: discord.ui.RoleSelect) -> None:
        await self.save(interaction, grant_roles=join_ids([r.id for r in sel.values if not r.is_default()]))

    @discord.ui.button(label="فتح / قفل التقديم", emoji="🔁", style=discord.ButtonStyle.primary, row=3)
    async def _toggle(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        cfg = await self.mgr.db.config(interaction.guild_id or 0)
        await self.save(interaction, enabled=0 if cfg["enabled"] else 1)

    @discord.ui.button(label="العمر والمهلة", emoji="🔢", style=discord.ButtonStyle.secondary, row=3)
    async def _numbers(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(NumbersModal(self, await self.mgr.db.config(interaction.guild_id or 0)))

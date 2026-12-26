"""الفعاليات."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import io
import random
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.cards.base import clean_custom_text
from pharaohs.cards.event_banner import event_card_png, winners_card_png
from pharaohs.logsetup import log
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import _EMBED_ICON, EMBED_GOLD, make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ فعاليات البوت (الجوايز من خزنة البوت) ═════════════════════════════
EVENT_PING_EVERYONE = True   # True = إعلان أي فعالية جديدة بيمنشن @everyone و @here (محتاج صلاحية Mention Everyone للبوت في روم الفعاليات)
EVENT_BANNER_FILE = "event.png"                      # اسم صورة الفعالية المرفقة بالرسالة
EVENT_BANNER_URL = f"attachment://{EVENT_BANNER_FILE}"
EVENT_MAX_WINNERS = 10
EVENT_WINNERS_FILE = "winners.png"                   # صورة كشف الفايزين
EVENT_LINE = "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬"                    # فاصل الإيمبد
EVENT_REVEAL_DELAY = 6                               # ثواني التشويق قبل ما الخزنة تتفتح

# جمل الكشف (بتتختار عشوائي كل مرة عشان الفعاليات متبقاش نسخة من بعض)
REVEAL_LINES = (
    "الكهنة قلّبوا في اللفائف.. والذهب لقى أصحابه.",
    "الخزنة اتفتحت والحظ اختار.. مبروك يا ملوك.",
    "نور الشمس نزل على الفايزين.. والكنز مشي لأصحابه.",
    "القرعة اتقالت وحكم الفراعنة ما بيتغيرش.",
    "بوابات الخزنة اتفتحت.. والمجد لأصحاب الحظ.",
)
EMPTY_LINES = (
    "الخزنة اتقفلت من غير ولا مشترك.. الكنز رجع مكانه.",
    "محدش جه يطلب الكنز المرة دي.. الجايزة رجعت لصاحبها.",
)


EVENT_MAX_MINUTES = 7 * 24 * 60


EVENT_HOST_TAX_PCT = 5    # ضريبة على جايزة الفعالية اللي العضو بيمولها (بتروح لخزنة البوت)


class EventJoinView(discord.ui.View):
    def __init__(self, cog: "Events") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="ادخل السحب", emoji="🏺", style=discord.ButtonStyle.success, custom_id="pharaohs:event_join")
    async def join(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.handle_join(interaction)


class EventLeaveView(discord.ui.View):
    """بيظهر للمشترك لوحده (ephemeral) لو داس تاني: يفضل أو ينسحب."""

    def __init__(self, cog: "Events", ev_id: int) -> None:
        super().__init__(timeout=60)
        self.cog, self.ev_id = cog, ev_id

    @discord.ui.button(label="انسحب من السحب", emoji="🚪", style=discord.ButtonStyle.secondary)
    async def leave(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.handle_leave(interaction, self.ev_id)
        self.stop()


class Events(commands.Cog):
    """فعاليات بيعملها البوت والجايزة بتتخصم من رصيده (خزنة الضرايب) — لو الرصيد مش كفاية الفعالية مبتبدأش."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.event_loop.start()

    def cog_unload(self) -> None:
        self.event_loop.cancel()

    event = app_commands.Group(
        name="event",
        description="فعاليات البوت (الجوايز من حساب البوت)",
        default_permissions=discord.Permissions(administrator=True),
        guild_only=True,
    )

    @staticmethod
    def _author(text: str = "𓂀  خزنة الفراعنة") -> tuple[str, str | None]:
        return (text, _EMBED_ICON["url"])

    @staticmethod
    def _medals(uids: list[int]) -> str:
        icons = ("🥇", "🥈", "🥉")
        return "\n".join(f"{icons[i] if i < 3 else '🏅'} <@{u}>" for i, u in enumerate(uids))

    def _build_embed(self, ev, entries: int, *, winners: list[int] | None = None, closed: bool = False,
                     locked: bool = False, funder_id: int | None = None) -> discord.Embed:
        prize = money(ev["prize"])
        host = f"<@{funder_id}>" if funder_id else "خزنة الفراعنة"
        if locked:
            return make_embed(
                f"🔐 {ev['name']}",
                f"{EVENT_LINE}\n### الخزنة اتقفلت\nالكهنة بيعدّوا المشتركين.. ثواني والفايزين يتعلنوا 🏺\n{EVENT_LINE}",
                EMBED_GOLD, author=self._author("𓂀  جاري فتح الخزنة"), image=EVENT_BANNER_URL,
                fields=[("👥 المشتركين", f"**{entries}**", True), ("🏺 الجايزة", f"**{prize}**", True)],
                footer="الفايزين بيتعلنوا حالًا",
            )
        if closed:
            if winners:
                return make_embed(
                    f"🏁 {ev['name']}",
                    f"{EVENT_LINE}\n### انتهت الفعالية\nالخزنة اتفتحت وتم اختيار الفايزين ✨\n{EVENT_LINE}",
                    EMBED_GOLD, author=self._author("𓂀  فعالية منتهية"), image=EVENT_BANNER_URL,
                    fields=[("👑 الفايزين", self._medals(winners), False), ("👥 المشتركين", f"**{entries}**", True), ("🏺 الجايزة", f"**{prize}**", True)],
                    footer="مبروك للفايزين • حظ أوفر للباقي",
                )
            return make_embed(
                f"🏁 {ev['name']}",
                f"{EVENT_LINE}\n### الخزنة اتقفلت\n{random.choice(EMPTY_LINES)}\n{EVENT_LINE}",
                EMBED_GOLD, author=self._author("𓂀  فعالية منتهية"), image=EVENT_BANNER_URL,
                footer="محدش اشترك",
            )
        return make_embed(
            f"🏺 {ev['name']}",
            f"{EVENT_LINE}\n### 🪙 الجايزة الكبرى\n## {prize}\n{EVENT_LINE}\n"
            "اضغط على **🏺 ادخل السحب** تحت وشارك الآن.",
            EMBED_GOLD, author=self._author("𓂀  فعالية جديدة • خزنة الفراعنة"), image=EVENT_BANNER_URL,
            fields=[
                ("⏳ ينتهي", f"<t:{ev['end_ts']}:R>", True),
                ("👑 الفايزين", f"**{ev['winners']}**", True),
                ("👥 المشتركين", f"**{entries}**", True),
                ("🎙️ الراعي" if funder_id else "🏦 الراعي", host, True),
                ("🗓️ الموعد", f"<t:{ev['end_ts']}:f>", True),
                ("🎁 النصيب", money(ev["prize"] // ev["winners"]) + (" لكل فايز" if ev["winners"] > 1 else ""), True),
            ],
            footer="حظ سعيد 🍀 • الجايزة بتتحول لمحفظتك تلقائي",
        )

    async def _funder(self, ev_id: int) -> int | None:
        row = await self.db.fetchone("SELECT funder_id FROM event_funders WHERE event_id=?", (ev_id,))
        return row["funder_id"] if row else None

    async def _count(self, ev_id: int) -> int:
        row = await self.db.fetchone("SELECT COUNT(*) AS c FROM event_entries WHERE event_id=?", (ev_id,))
        return row["c"]  # type: ignore[index]

    async def handle_join(self, interaction: discord.Interaction) -> None:
        ev = await self.db.fetchone("SELECT * FROM events WHERE message_id=?", (interaction.message.id,))  # type: ignore[union-attr]
        if not ev or ev["status"] != "open" or ev["end_ts"] <= int(time.time()):
            await interaction.response.send_message("الخزنة اتقفلت 🏁", ephemeral=True)
            return
        added = await self.db.execute(
            "INSERT OR IGNORE INTO event_entries (event_id, user_id) VALUES (?, ?)", (ev["id"], interaction.user.id)
        )
        if not added:
            await interaction.response.send_message(
                "إنت داخل السحب بالفعل ✅ ربنا يوفقك.", view=EventLeaveView(self, ev["id"]), ephemeral=True
            )
            return
        await interaction.response.edit_message(
            embed=self._build_embed(ev, await self._count(ev["id"]), funder_id=await self._funder(ev["id"]))
        )

    async def handle_leave(self, interaction: discord.Interaction, ev_id: int) -> None:
        ev = await self.db.fetchone("SELECT * FROM events WHERE id=?", (ev_id,))
        if not ev or ev["status"] != "open":
            await interaction.response.edit_message(content="السحب خلص 🏁", view=None)
            return
        await self.db.execute("DELETE FROM event_entries WHERE event_id=? AND user_id=?", (ev_id, interaction.user.id))
        await interaction.response.edit_message(content="🚪 انسحبت من السحب.", view=None)
        guild = self.bot.get_guild(ev["guild_id"])
        channel = guild.get_channel(ev["channel_id"]) if guild else None
        if isinstance(channel, discord.TextChannel):
            try:
                await channel.get_partial_message(ev["message_id"]).edit(
                    embed=self._build_embed(ev, await self._count(ev_id), funder_id=await self._funder(ev_id))
                )
            except discord.HTTPException:
                pass

    # ───── /event channel ─────
    @event.command(name="channel", description="حدد روم الفعاليات (كل الفعاليات بتنزل فيه)")
    @app_commands.describe(channel="روم الفعاليات")
    async def set_channel(self, interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        assert interaction.guild
        await self.db.execute(
            "INSERT INTO event_settings (guild_id, channel_id) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET channel_id=excluded.channel_id",
            (interaction.guild.id, channel.id),
        )
        await interaction.response.send_message(f"✅ روم الفعاليات بقى {channel.mention}", ephemeral=True)

    async def events_channel(self, guild: discord.Guild) -> discord.TextChannel | None:
        row = await self.db.fetchone("SELECT channel_id FROM event_settings WHERE guild_id=?", (guild.id,))
        ch = guild.get_channel(row["channel_id"]) if row else None
        return ch if isinstance(ch, discord.TextChannel) else None

    # ───── /event start ─────
    async def _launch(
        self, interaction: discord.Interaction, name: str, prize: int, winners: int, minutes: int,
        channel: discord.TextChannel | None, funder: discord.Member | None = None,
    ) -> None:
        """بيبدأ فعالية: الجايزة بتتخصم من البوت (أدمن) أو من العضو الممول (مع تصريح فعالية وضريبة)."""
        assert interaction.guild and self.bot.user
        if prize < winners:
            await interaction.response.send_message("الجايزة لازم تكفي جنيه على الأقل لكل فايز.", ephemeral=True)
            return
        channel = channel or await self.events_channel(interaction.guild)
        if channel is None:
            await interaction.response.send_message(
                "لسه مفيش روم للفعاليات. حدده بـ `/event channel` (للإدارة) أو اختار الروم في الأمر.", ephemeral=True
            )
            return
        gid, tid = interaction.guild.id, self.bot.user.id
        payer = funder.id if funder else tid
        tax = -(-prize * EVENT_HOST_TAX_PCT // 100) if funder else 0
        if funder and await self.db.fetchone(
            "SELECT 1 FROM events e JOIN event_funders f ON f.event_id=e.id "
            "WHERE e.guild_id=? AND e.status='open' AND f.funder_id=?", (gid, payer),
        ):
            await interaction.response.send_message("عندك فعالية شغالة بالفعل، استنى لما تخلص 🎉", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        if funder and not await self.db.execute(
            "UPDATE member_perks SET charges=charges-1 WHERE guild_id=? AND user_id=? AND perk='evpass' AND charges>0",
            (gid, payer),
        ):
            await interaction.followup.send("معندكش **تصريح فعالية** 🎉 اشتريه من `/shop`.", ephemeral=True)
            return

        async def undo() -> None:
            await self.db.credit(gid, payer, prize + tax, reason="event_refund")
            if funder:
                await self.db.execute(
                    "UPDATE member_perks SET charges=charges+1 WHERE guild_id=? AND user_id=? AND perk='evpass'", (gid, payer)
                )

        if not await self.db.debit(gid, payer, prize + tax, reason="event_fund"):   # خصم ذري
            bal = (await self.db.get_member(gid, payer))["coins"]
            if funder:
                await self.db.execute(
                    "UPDATE member_perks SET charges=charges+1 WHERE guild_id=? AND user_id=? AND perk='evpass'", (gid, payer)
                )
            who = "رصيدك" if funder else "رصيد البوت"
            need = prize + tax
            await interaction.followup.send(
                f"{who} مش كفاية 🏦\n{who}: **{money(bal)}** والمطلوب: **{money(need)}**"
                + (f" (الجايزة + ضريبة {EVENT_HOST_TAX_PCT}%)" if funder else ""),
                ephemeral=True,
            )
            return
        end_ts = int(time.time()) + minutes * 60
        cur = await self.db.conn.execute(  # type: ignore[union-attr]
            "INSERT INTO events (guild_id, channel_id, name, prize, winners, end_ts, host_id) VALUES (?,?,?,?,?,?,?)",
            (gid, channel.id, name, prize, winners, end_ts, interaction.user.id),
        )
        await self.db.conn.commit()  # type: ignore[union-attr]
        ev_id = cur.lastrowid
        if funder:
            await self.db.execute("INSERT INTO event_funders (event_id, funder_id) VALUES (?, ?)", (ev_id, payer))
        ev = await self.db.fetchone("SELECT * FROM events WHERE id=?", (ev_id,))
        try:
            banner = await event_card_png(ev["name"], ev["prize"], ev["winners"])   # كارت الخزنة (لو الرسم مش متاح بتتبعت من غيرها)
            embed = self._build_embed(ev, 0, funder_id=payer if funder else None)
            files = [discord.File(io.BytesIO(banner), filename=EVENT_BANNER_FILE)] if banner else []
            if not banner:
                embed.set_image(url=None)
            msg = await channel.send(
                content="@everyone @here" if EVENT_PING_EVERYONE else None,
                embed=embed, view=EventJoinView(self), files=files,
                allowed_mentions=discord.AllowedMentions(everyone=EVENT_PING_EVERYONE),
            )
        except discord.HTTPException:
            await undo()
            await self.db.execute("DELETE FROM events WHERE id=?", (ev_id,))
            await self.db.execute("DELETE FROM event_funders WHERE event_id=?", (ev_id,))
            await interaction.followup.send("معرفتش أبعت الرسالة في الروم دي (صلاحيات؟). الفلوس رجعت.", ephemeral=True)
            return
        if tax:
            await self.db.credit_treasury(gid, tax, reason="tax", note="event")   # ضريبة الفعالية لخزنة البوت
        await self.db.execute("UPDATE events SET message_id=? WHERE id=?", (msg.id, ev_id))
        paid = f"اتخصم **{money(prize + tax)}** منك (الجايزة + ضريبة {EVENT_HOST_TAX_PCT}%)." if funder else f"اتخصم **{money(prize)}** من البوت."
        await interaction.followup.send(f"✅ الفعالية اشتغلت في {channel.mention} (رقم **{ev_id}**). {paid}", ephemeral=True)

    @event.command(name="start", description="ابدأ فعالية والجايزة بتتخصم من رصيد البوت")
    @app_commands.describe(
        name="اسم الفعالية", prize="إجمالي الجايزة (من خزنة البوت)", winners="عدد الفايزين",
        minutes="مدة الفعالية بالدقايق", channel="الروم (اختياري، الافتراضي روم الفعاليات)",
    )
    async def start(
        self, interaction: discord.Interaction, name: app_commands.Range[str, 1, 100],
        prize: app_commands.Range[int, 10, 1_000_000_000], winners: app_commands.Range[int, 1, EVENT_MAX_WINNERS] = 1,
        minutes: app_commands.Range[int, 1, EVENT_MAX_MINUTES] = 60, channel: discord.TextChannel | None = None,
    ) -> None:
        await self._launch(interaction, name, prize, winners, minutes, channel)

    @app_commands.command(name="myevent", description="اعمل فعالية بجايزة من فلوسك (محتاج 🎉 تصريح فعالية من المتجر)")
    @app_commands.guild_only()
    @app_commands.describe(name="اسم الفعالية", prize="الجايزة من رصيدك", winners="عدد الفايزين (لحد 5)", minutes="المدة بالدقايق (5 - 1440)")
    async def myevent(
        self, interaction: discord.Interaction, name: app_commands.Range[str, 2, 60],
        prize: app_commands.Range[int, 100, 100_000], winners: app_commands.Range[int, 1, 5] = 1,
        minutes: app_commands.Range[int, 5, 1440] = 60,
    ) -> None:
        clean, err = clean_custom_text(name, 60)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return
        await self._launch(interaction, clean, prize, winners, minutes, None, funder=interaction.user)  # type: ignore[arg-type]

    # ───── /event cancel ─────
    @event.command(name="cancel", description="إلغاء فعالية شغالة (الجايزة ترجع للخزنة)")
    @app_commands.describe(event_id="رقم الفعالية")
    async def cancel(self, interaction: discord.Interaction, event_id: int) -> None:
        assert interaction.guild and self.bot.user
        claimed = await self.db.execute(
            "UPDATE events SET status='cancelled' WHERE id=? AND guild_id=? AND status='open'", (event_id, interaction.guild.id)
        )
        if not claimed:
            await interaction.response.send_message("مفيش فعالية شغالة بالرقم ده.", ephemeral=True)
            return
        ev = await self.db.fetchone("SELECT * FROM events WHERE id=?", (event_id,))
        await self.db.credit(interaction.guild.id, (await self._funder(event_id)) or self.bot.user.id, ev["prize"], reason="event_refund")  # type: ignore[index]
        await self._close_message(ev, make_embed(f"🚫 اتلغت: {ev['name']}", "الجايزة رجعت لخزنة البوت.", 0x95A5A6))
        await interaction.response.send_message("✅ اتلغت والجايزة رجعت.", ephemeral=True)

    # ───── /event list ─────
    @event.command(name="list", description="الفعاليات الشغالة ورصيد البوت")
    async def list_events(self, interaction: discord.Interaction) -> None:
        assert interaction.guild and self.bot.user
        rows = await self.db.fetchall("SELECT * FROM events WHERE guild_id=? AND status='open' ORDER BY end_ts", (interaction.guild.id,))
        bal = (await self.db.get_member(interaction.guild.id, self.bot.user.id))["coins"]
        lines = [f"**#{r['id']}** {r['name']} — {money(r['prize'])} — <t:{r['end_ts']}:R>" for r in rows] or ["مفيش فعاليات شغالة."]
        await interaction.response.send_message(f"🏦 رصيد البوت: **{money(bal)}**\n" + "\n".join(lines), ephemeral=True)

    # ───── إنهاء الفعاليات ─────
    async def _close_message(self, ev, embed: discord.Embed) -> None:
        guild = self.bot.get_guild(ev["guild_id"])
        channel = guild.get_channel(ev["channel_id"]) if guild else None
        if not isinstance(channel, discord.TextChannel):
            return
        try:
            msg = await channel.fetch_message(ev["message_id"])
            await msg.edit(embed=embed, view=None)
        except discord.HTTPException:
            pass

    async def _avatar(self, guild: discord.Guild | None, uid: int) -> dict:
        member = guild.get_member(uid) if guild else None
        data = None
        if member:
            try:
                data = await member.display_avatar.replace(size=256, format="png").read()
            except discord.HTTPException:
                data = None
        return {"name": member.display_name if member else "", "avatar": data}

    async def finish(self, ev_id: int) -> None:
        if not await self.db.execute("UPDATE events SET status='done' WHERE id=? AND status='open'", (ev_id,)):
            return   # حد تاني قفلها (إلغاء أو دورة تانية)
        ev = await self.db.fetchone("SELECT * FROM events WHERE id=?", (ev_id,))
        assert ev and self.bot.user
        gid, tid = ev["guild_id"], self.bot.user.id
        funder_id = await self._funder(ev_id)
        sink = funder_id or tid   # باقي الجايزة/الجايزة لو محدش اشترك بيرجع لصاحبها (الممول أو البوت)
        guild = self.bot.get_guild(gid)
        entries = await self._count(ev_id)

        # 🔐 تشويق: الخزنة بتتقفل وثواني قبل الكشف
        if entries:
            await self._close_message(ev, self._build_embed(ev, entries, locked=True))
            await asyncio.sleep(EVENT_REVEAL_DELAY)

        rows = await self.db.fetchall("SELECT user_id FROM event_entries WHERE event_id=?", (ev_id,))
        uids = [r["user_id"] for r in rows if guild is None or guild.get_member(r["user_id"])]
        winners: list[int] = random.sample(uids, min(ev["winners"], len(uids))) if uids else []
        each = ev["prize"] // len(winners) if winners else 0
        if winners:
            for u in winners:
                await self.db.credit(gid, u, each, reason="event_prize")
            await self.db.credit(gid, sink, ev["prize"] - each * len(winners), reason="event_refund")   # باقي القسمة يرجع لصاحبه
        else:
            await self.db.credit(gid, sink, ev["prize"], reason="event_refund")

        await self._close_message(ev, self._build_embed(ev, entries, winners=winners, closed=True, funder_id=funder_id))
        channel = guild.get_channel(ev["channel_id"]) if guild else None
        if not isinstance(channel, discord.TextChannel):
            return

        host = f"<@{funder_id}>" if funder_id else f"<@{ev['host_id']}>"
        if winners:
            cards = [await self._avatar(guild, u) for u in winners]
            png = await winners_card_png(ev["name"], each, cards)
            embed = make_embed(
                f"👑 {ev['name']}",
                f"{EVENT_LINE}\n### الخزنة اتفتحت!\n> *{random.choice(REVEAL_LINES)}*\n{EVENT_LINE}",
                EMBED_GOLD, author=self._author("𓂀  إعلان الفايزين"),
                image=f"attachment://{EVENT_WINNERS_FILE}" if png else None,
                fields=[
                    ("🏆 الفايزين", self._medals(winners), False),
                    ("🪙 نصيب كل فايز", f"**{money(each)}**", True),
                    ("🏺 إجمالي الجايزة", f"**{money(ev['prize'])}**", True),
                    ("👥 المشتركين", f"**{entries}**", True),
                    ("💝 الممول" if funder_id else "🎙️ المنظم", host, True),
                ],
                footer="تم تحويل الجوايز لمحافظ الفايزين",
            )
            files = [discord.File(io.BytesIO(png), filename=EVENT_WINNERS_FILE)] if png else []
            content = "🎊 " + " ".join(f"<@{u}>" for u in winners)
        else:
            embed = make_embed(f"🏁 {ev['name']}", f"{EVENT_LINE}\n{random.choice(EMPTY_LINES)}\n{EVENT_LINE}", EMBED_GOLD, author=self._author("𓂀  فعالية منتهية"))
            files, content = [], None
        try:
            ref = channel.get_partial_message(ev["message_id"]).to_reference(fail_if_not_exists=False)
            await channel.send(
                content=content, embed=embed, files=files, reference=ref,
                allowed_mentions=discord.AllowedMentions(users=True),
            )
        except discord.HTTPException:
            pass

    @tasks.loop(seconds=20)
    async def event_loop(self) -> None:
        due = await self.db.fetchall("SELECT id FROM events WHERE status='open' AND end_ts<=?", (int(time.time()),))
        for r in due:
            try:
                await self.finish(r["id"])
            except Exception:
                log.exception("Finishing event %s failed", r["id"])

    @event_loop.before_loop
    async def _before_event_loop(self) -> None:
        await self.bot.wait_until_ready()

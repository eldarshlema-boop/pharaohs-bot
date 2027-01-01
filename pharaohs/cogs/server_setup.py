"""إعداد البوت لكل سيرفر لوحده: /setup

البوت بيشتغل على أكتر من سيرفر في نفس الوقت (الداتا كلها مفصولة بـ guild_id). الأمر ده بيظبّط الحاجات اللي
كانت متحددة بمتغيرات البيئة لسيرفر واحد بس:
  /setup channel  : روم الإعلانات / رومات المساعدة / رومات الإبداعات / روم أخبار البورصة / روم الستريك
  /setup clear    : مسح روم (أو كل رومات النوع ده)
  /setup roles    : رولات الولاد والبنات (لصراحة وتحدي)
  /setup show     : كل إعدادات السيرفر دلوقتي + تنبيهات لو فيه نقص
  /setup invite   : لينك إضافة البوت لسيرفر تاني
  /setup panel    : لوحة أزرار لتخصيص الرومات (بتتبعت لوحدها أول ما البوت يدخل سيرفر جديد)
لازم Manage Server (أو أونر البوت). متغيرات .env القديمة لسه شغالة كقيمة افتراضية.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.config.core import ROOT_DIR
from pharaohs.logsetup import log
from pharaohs.utils import guild_settings as gs
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.permissions import is_power_admin

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

MAX_PER_KIND = 10
WELCOME_GIF = "media/purple_2.gif"   # الـ GIF الجديد (نفسه واحد من اللي بيتبدّلوا في أمر «البنفسجي»)

# الصلاحيات اللي البوت بيستخدمها فعلًا (رولات المراحل، ألقاب المتجر، الدعوات وتتبعها، معاينة الفيديو...)
INVITE_PERMISSIONS = discord.Permissions(
    view_channel=True, send_messages=True, send_messages_in_threads=True, embed_links=True, attach_files=True,
    read_message_history=True, add_reactions=True, use_external_emojis=True, use_external_stickers=True,
    manage_messages=True, mention_everyone=True, manage_roles=True, manage_nicknames=True, manage_guild=True, create_instant_invite=True,
)


def bot_invite_url(app_id: int) -> str:
    """لينك إضافة البوت لأي سيرفر (بشرط إن «Public Bot» مفعّل في Discord Developer Portal)."""
    return discord.utils.oauth_url(app_id, permissions=INVITE_PERMISSIONS, scopes=("bot", "applications.commands"))


KIND_CHOICES = [app_commands.Choice(name=label, value=kind) for kind, (label, _multi) in gs.KINDS.items()]


_KIND_EMOJI = {"announce": "📢", "help": "🆘", "showcase": "🎨", "streak": "🔥"}


async def _deny_interaction(interaction: discord.Interaction) -> None:
    await interaction.response.send_message("الأزرار دي لمن معاه صلاحية **Manage Server**.", ephemeral=True)


class _KindPicker(discord.ui.View):
    """اختيار روم (أو رومات) لوظيفة معيّنة من قايمة منسدلة."""

    def __init__(self, cog: "ServerSetup", kind: str) -> None:
        super().__init__(timeout=180)
        self.cog, self.kind = cog, kind
        self.label, self.multi = gs.KINDS[kind]
        types = [discord.ChannelType.text] + ([discord.ChannelType.forum] if self.multi else [])
        self.select = discord.ui.ChannelSelect(
            channel_types=types, min_values=1, max_values=MAX_PER_KIND if self.multi else 1,
            placeholder="اختار الروم…" if not self.multi else f"اختار لحد {MAX_PER_KIND} رومات…",
        )
        self.select.callback = self._picked  # type: ignore[method-assign]
        self.add_item(self.select)
        clear = discord.ui.Button(label="مسح الإعداد", emoji="🗑️", style=discord.ButtonStyle.danger)
        clear.callback = self._clear  # type: ignore[method-assign]
        self.add_item(clear)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.cog._allowed(interaction):
            return True
        await _deny_interaction(interaction)
        return False

    async def _picked(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        assert guild is not None
        ids = [c.id for c in self.select.values]
        await gs.set_value(self.cog.db, guild.id, f"ch:{self.kind}", ",".join(map(str, ids)))
        warn = ""
        if not self.multi:
            ch = guild.get_channel(ids[0])
            if ch is not None:
                perms = ch.permissions_for(guild.me)
                if not (perms.send_messages and perms.embed_links):
                    warn = f"\n⚠️ البوت مالوش صلاحية **Send Messages + Embed Links** في {ch.mention}، اديله الصلاحية دي."
        await interaction.response.edit_message(
            content=f"✅ {self.label}: {' '.join(f'<#{i}>' for i in ids)}{warn}", view=None)

    async def _clear(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        await gs.set_value(self.cog.db, interaction.guild.id, f"ch:{self.kind}", None)
        await interaction.response.edit_message(content=f"🗑️ اتمسح إعداد **{self.label}**.", view=None)


class _AiRoomPicker(discord.ui.View):
    """اختيار رومات الدردشة مع الـ AI (بيرد فيها على كل رسالة)."""

    def __init__(self, cog: "ServerSetup") -> None:
        super().__init__(timeout=180)
        self.cog = cog
        self.select = discord.ui.ChannelSelect(channel_types=[discord.ChannelType.text], min_values=1, max_values=MAX_PER_KIND,
                                                placeholder=f"اختار لحد {MAX_PER_KIND} رومات للدردشة مع الـ AI…")
        self.select.callback = self._picked  # type: ignore[method-assign]
        self.add_item(self.select)
        clear = discord.ui.Button(label="مسح الإعداد", emoji="🗑️", style=discord.ButtonStyle.danger)
        clear.callback = self._clear  # type: ignore[method-assign]
        self.add_item(clear)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.cog._allowed(interaction):
            return True
        await _deny_interaction(interaction)
        return False

    async def _picked(self, interaction: discord.Interaction) -> None:
        guild, ai = interaction.guild, self.cog.bot.get_cog("AIChat")
        assert guild is not None
        if ai is None:
            return await interaction.response.edit_message(content="الذكاء الاصطناعي مش شغّال دلوقتي.", view=None)
        ids = [c.id for c in self.select.values]
        await ai.set_rooms(guild.id, ids)  # type: ignore[attr-defined]
        warn = ""
        for cid in ids:
            ch = guild.get_channel(cid)
            if ch is not None and not ch.permissions_for(guild.me).send_messages:
                warn += f"\n⚠️ البوت مالوش صلاحية **Send Messages** في {ch.mention}."
        await interaction.response.edit_message(
            content=f"✅ روم الدردشة مع الـ AI: {' '.join(f'<#{i}>' for i in ids)}\nهيرد على كل رسالة في الرومات دي بالمصري 🇪🇬{warn}", view=None)

    async def _clear(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        ai = self.cog.bot.get_cog("AIChat")
        if ai is not None:
            await ai.set_rooms(interaction.guild.id, [])  # type: ignore[attr-defined]
        await interaction.response.edit_message(content="🗑️ اتمسحت رومات الدردشة مع الـ AI (هيرد بس على الريبلاي).", view=None)


class SetupPanel(discord.ui.View):
    """لوحة أزرار الإعداد. دايمة (persistent): بتفضل شغالة حتى بعد إعادة تشغيل البوت."""

    def __init__(self, cog: "ServerSetup") -> None:
        super().__init__(timeout=None)
        self.cog = cog
        for kind, (label, _multi) in gs.KINDS.items():
            btn = discord.ui.Button(label=label, emoji=_KIND_EMOJI.get(kind, "📌"), style=discord.ButtonStyle.primary,
                                    custom_id=f"ph:setup:kind:{kind}", row=0)
            btn.callback = self._kind_cb(kind)  # type: ignore[method-assign]
            self.add_item(btn)
        aibtn = discord.ui.Button(label="روم دردشة الـ AI", emoji="💬", style=discord.ButtonStyle.success,
                                  custom_id="ph:setup:ai", row=1)
        aibtn.callback = self._ai_room  # type: ignore[method-assign]
        self.add_item(aibtn)
        show = discord.ui.Button(label="عرض الإعدادات الحالية", emoji="📋", style=discord.ButtonStyle.secondary,
                                 custom_id="ph:setup:show", row=1)
        show.callback = self._show  # type: ignore[method-assign]
        self.add_item(show)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.guild is not None and self.cog._allowed(interaction):
            return True
        await _deny_interaction(interaction)
        return False

    def _kind_cb(self, kind: str):
        async def cb(interaction: discord.Interaction) -> None:
            assert interaction.guild is not None
            label, _multi = gs.KINDS[kind]
            cur = [c for c in gs.own_ids(interaction.guild.id, kind) if interaction.guild.get_channel(c)]
            now = " ".join(f"<#{c}>" for c in cur) or "مفيش"
            await interaction.response.send_message(
                f"**{label}** — الحالي: {now}\nاختار الروم من القايمة:", view=_KindPicker(self.cog, kind), ephemeral=True)
        return cb

    async def _ai_room(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        ai = self.cog.bot.get_cog("AIChat")
        cur = [c for c in sorted(ai.rooms.get(interaction.guild.id, ())) if interaction.guild.get_channel(c)] if ai else []  # type: ignore[attr-defined]
        now = " ".join(f"<#{c}>" for c in cur) or "مفيش"
        await interaction.response.send_message(
            f"**روم دردشة الـ AI** — الحالي: {now}\nالبوت هيرد على **كل رسالة** في الرومات دي بالمصري، وفي أي مكان تاني بيرد بس على الريبلاي.",
            view=_AiRoomPicker(self.cog), ephemeral=True)

    async def _show(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        await interaction.response.send_message(embed=self.cog._settings_embed(interaction.guild), ephemeral=True)


PANEL_TEXT = (
    "أنا **بوت الفراعنة**: اقتصاد وبنك وبورصة ومزرعة، ألعاب وكروت فخمة، مهام ومستويات وشارات…\n"
    "يعني اللي كان محتاج ٥ بوتات، أنا لوحدي أعمله وأنا نايم 😎🔺\n\n"
    "**خصّص الرومات بضغطة زر (من غير أوامر):**\n"
    "• اضغط على الوظيفة (إعلانات / مساعدة / إبداعات / بورصة) واختار الروم من القايمة.\n"
    "• «عرض الإعدادات الحالية» بيوريك الرومات المتحددة وأي نقص.\n"
    "الأزرار دي للأونر ومن معاه **Manage Server** بس. ولكل الأوامر والألعاب اكتب `/help`."
)


class ServerSetup(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db

    async def cog_load(self) -> None:
        self.bot.add_view(SetupPanel(self))   # عشان أزرار اللوحة تفضل شغالة بعد إعادة التشغيل

    setup = app_commands.Group(
        name="setup",
        description="إعداد البوت في السيرفر ده (رومات ورولات)",
        default_permissions=discord.Permissions(manage_guild=True),
        guild_only=True,
    )

    @staticmethod
    def _allowed(interaction: discord.Interaction) -> bool:
        user = interaction.user
        perms = getattr(user, "guild_permissions", None)
        return bool(perms and (perms.manage_guild or perms.administrator)) or is_power_admin(user)

    async def _deny(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_message("الأمر ده لمن معاه صلاحية **Manage Server**.", ephemeral=True)

    # ───── الرومات ─────
    @setup.command(name="channel", description="حدد روم لوظيفة معيّنة (إعلانات / مساعدة / إبداعات / أخبار البورصة)")
    @app_commands.describe(kind="الوظيفة", channel="الروم")
    @app_commands.choices(kind=KIND_CHOICES)
    async def channel_cmd(
        self, interaction: discord.Interaction, kind: app_commands.Choice[str],
        channel: discord.TextChannel | discord.ForumChannel,
    ) -> None:
        if not self._allowed(interaction):
            return await self._deny(interaction)
        guild = interaction.guild
        assert guild is not None
        label, multi = gs.KINDS[kind.value]
        if not multi and not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("الوظيفة دي محتاجة روم كتابي عادي مش فورم.", ephemeral=True)
        current = gs.own_ids(guild.id, kind.value)
        if multi:
            if channel.id in current:
                return await interaction.response.send_message(f"{channel.mention} متضاف قبل كده.", ephemeral=True)
            if len(current) >= MAX_PER_KIND:
                return await interaction.response.send_message(f"أقصى عدد {MAX_PER_KIND} رومات للوظيفة دي.", ephemeral=True)
            current.append(channel.id)
        else:
            current = [channel.id]
        await gs.set_value(self.db, guild.id, f"ch:{kind.value}", ",".join(map(str, current)))
        warn = ""
        if not multi:
            perms = channel.permissions_for(guild.me)
            if not (perms.send_messages and perms.embed_links):
                warn = f"\n⚠️ البوت مالوش صلاحية **Send Messages + Embed Links** في {channel.mention}، اديله الصلاحية دي."
        await interaction.response.send_message(f"✅ {label}: {channel.mention}{warn}", ephemeral=True)

    @setup.command(name="clear", description="امسح روم متحدد (أو كل رومات الوظيفة دي)")
    @app_commands.describe(kind="الوظيفة", channel="(اختياري) روم واحد بس تشيله من القايمة")
    @app_commands.choices(kind=KIND_CHOICES)
    async def clear_cmd(
        self, interaction: discord.Interaction, kind: app_commands.Choice[str],
        channel: discord.TextChannel | discord.ForumChannel | None = None,
    ) -> None:
        if not self._allowed(interaction):
            return await self._deny(interaction)
        guild = interaction.guild
        assert guild is not None
        current = gs.own_ids(guild.id, kind.value)
        if channel is not None:
            if channel.id not in current:
                return await interaction.response.send_message(f"{channel.mention} مش متحدد للوظيفة دي.", ephemeral=True)
            current = [c for c in current if c != channel.id]
        else:
            current = []
        await gs.set_value(self.db, guild.id, f"ch:{kind.value}", ",".join(map(str, current)) or None)
        await interaction.response.send_message(f"🗑️ اتمسح من إعدادات **{gs.KINDS[kind.value][0]}**.", ephemeral=True)

    # ───── رولات صراحة وتحدي ─────
    @setup.command(name="roles", description="حدد رولات الولاد والبنات (البوت بيدّي كل واحد أسئلة تناسبه في صراحة وتحدي)")
    @app_commands.describe(boys="رول الولاد", girls="رول البنات")
    async def roles_cmd(
        self, interaction: discord.Interaction, boys: discord.Role | None = None, girls: discord.Role | None = None,
    ) -> None:
        if not self._allowed(interaction):
            return await self._deny(interaction)
        guild = interaction.guild
        assert guild is not None
        if boys is None and girls is None:
            return await interaction.response.send_message("اختار رول واحد على الأقل (boys أو girls).", ephemeral=True)
        lines = []
        for key, role, label in (("td_boy", boys, "الولاد"), ("td_girl", girls, "البنات")):
            if role is not None:
                await gs.set_value(self.db, guild.id, f"roles:{key}", str(role.id))
                lines.append(f"{label}: {role.mention}")
        await interaction.response.send_message("✅ " + " • ".join(lines), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @setup.command(name="roles_clear", description="امسح رولات الولاد والبنات (البوت يرجع للأسماء الافتراضية)")
    async def roles_clear_cmd(self, interaction: discord.Interaction) -> None:
        if not self._allowed(interaction):
            return await self._deny(interaction)
        assert interaction.guild is not None
        for key in gs.ROLE_KEYS:
            await gs.set_value(self.db, interaction.guild.id, f"roles:{key}", None)
        await interaction.response.send_message("🗑️ اتمسحت رولات الولاد والبنات من إعدادات السيرفر.", ephemeral=True)

    # ───── العرض واللينك ─────
    def _settings_embed(self, guild: discord.Guild) -> discord.Embed:
        notes: list[str] = []
        lines: list[str] = []
        for kind, (label, _multi) in gs.KINDS.items():
            own = [c for c in gs.own_ids(guild.id, kind) if guild.get_channel(c)]
            env = [c for c in sorted(gs.ids(guild.id, kind) - set(gs.own_ids(guild.id, kind))) if guild.get_channel(c)]
            shown = " ".join(f"<#{c}>" for c in own) or (" ".join(f"<#{c}> *(افتراضي)*" for c in env) or "—")
            lines.append(f"**{label}**\n{shown}")
        if gs.channel(guild, "announce") is None:
            notes.append("• مفيش روم إعلانات: الترقيات والمهام وأعياد الميلاد مش هتتبعت (حدد روم من لوحة `/setup panel`).")
        if not gs.ids(guild.id, "help"):
            notes.append("• من غير رومات مساعدة: مهام «ساعد عضو» مش هتظهر.")
        if not gs.ids(guild.id, "showcase"):
            notes.append("• من غير رومات إبداعات: مهام «شارك إبداع» مش هتظهر.")
        ai = self.bot.get_cog("AIChat")
        rooms = [c for c in sorted(ai.rooms.get(guild.id, ())) if guild.get_channel(c)] if ai else []  # type: ignore[attr-defined]
        lines.append("**روم دردشة الـ AI**\n" + (" ".join(f"<#{c}>" for c in rooms) or "—"))
        boy, girl = gs.role_ids(guild.id, "td_boy"), gs.role_ids(guild.id, "td_girl")
        lines.append(
            "**رولات صراحة وتحدي**\n"
            + (f"الولاد: {' '.join(f'<@&{r}>' for r in boy) or '—'} • البنات: {' '.join(f'<@&{r}>' for r in girl) or '—'}"
               if boy or girl else "افتراضي (بالأسماء: ولد/بنت/boy/girl) — غيّرها من لوحة `/setup panel`")
        )
        me = guild.me
        missing = [n for n, ok in (("Manage Roles", me.guild_permissions.manage_roles),
                                   ("Manage Server", me.guild_permissions.manage_guild),
                                   ("Manage Nicknames", me.guild_permissions.manage_nicknames)) if not ok]
        if missing:
            notes.append("• صلاحيات ناقصة للبوت في السيرفر: " + "، ".join(missing) + " (بعض الميزات هتتأثر).")
        desc = "\n\n".join(lines) + (("\n\n" + "\n".join(notes)) if notes else "")
        return make_embed(f"⚙️ إعدادات {guild.name}", desc)

    @setup.command(name="show", description="اعرض إعدادات السيرفر دلوقتي وأي نقص")
    async def show_cmd(self, interaction: discord.Interaction) -> None:
        if not self._allowed(interaction):
            return await self._deny(interaction)
        assert interaction.guild is not None
        await interaction.response.send_message(embed=self._settings_embed(interaction.guild), ephemeral=True)

    @setup.command(name="panel", description="ابعت لوحة أزرار تخصيص الرومات في الروم ده")
    async def panel_cmd(self, interaction: discord.Interaction) -> None:
        if not self._allowed(interaction):
            return await self._deny(interaction)
        await interaction.response.send_message(
            embed=make_embed("⚙️ إعداد بوت الفراعنة", PANEL_TEXT), view=SetupPanel(self))

    @setup.command(name="invite", description="لينك إضافة البوت لسيرفر تاني")
    async def invite_cmd(self, interaction: discord.Interaction) -> None:
        if not self._allowed(interaction):
            return await self._deny(interaction)
        assert self.bot.user is not None
        await interaction.response.send_message(f"🔗 [اضغط هنا لإضافة البوت لسيرفر تاني]({bot_invite_url(self.bot.user.id)})", ephemeral=True)

    # ───── انضمام/خروج سيرفر ─────
    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        """أول ما البوت يدخل سيرفر جديد: يبعت الـ GIF + يمنشن الأونر + يفخّم في نفسه + ريحة إعداد سريعة."""
        log.info("Joined guild %s (%s) with %d members", guild.name, guild.id, guild.member_count or 0)
        owner_mention = f"<@{guild.owner_id}>" if guild.owner_id else "يا أونر"
        gif_path = ROOT_DIR / WELCOME_GIF
        for ch in (guild.system_channel, *guild.text_channels):
            if ch is None:
                continue
            perms = ch.permissions_for(guild.me)
            if not (perms.send_messages and perms.embed_links):
                continue
            embed = make_embed(
                "𓂀 وصل الفرعون… والسيرفر ده بقى تحت حكمي",
                f"{owner_mention} إنت اتخذت أحسن قرار في حياتك لما ضفتني 👑\n\n" + PANEL_TEXT,
            )
            send_kwargs: dict = {"content": owner_mention, "embed": embed, "view": SetupPanel(self),
                                 "allowed_mentions": discord.AllowedMentions(users=True)}
            if perms.attach_files and gif_path.is_file():
                embed.set_image(url=f"attachment://{gif_path.name}")
                send_kwargs["file"] = discord.File(gif_path, filename=gif_path.name)
            try:
                await ch.send(**send_kwargs)
            except discord.HTTPException:
                log.warning("Welcome message failed in guild %s #%s", guild.id, ch.id)
                continue
            return

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        log.info("Removed from guild %s (%s); its data is kept", guild.name, guild.id)

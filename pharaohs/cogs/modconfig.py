"""إعدادات نظام الإدارة: لوحة تفاعلية /modconfig panel + أوامر الضبط التفصيلية."""
from __future__ import annotations

from typing import Any, Optional

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.config.moderation import ACTIONS, PUNISH_LABELS, RULE_LABELS
from pharaohs.utils.modtools import error_embed, fmt_duration, has_staff_access, ok_embed, parse_duration

TOGGLES: list[tuple[str, tuple[str, ...]]] = [
    ("الأتوماود", ("automod", "enabled")),
    ("سبام", ("automod", "rules", "spam", "on")),
    ("دعوات", ("automod", "rules", "invites", "on")),
    ("روابط", ("automod", "rules", "links", "on")),
    ("منشن", ("automod", "rules", "mentions", "on")),
    ("كابس", ("automod", "rules", "caps", "on")),
    ("كلمات", ("automod", "rules", "badwords", "on")),
    ("تكرار", ("automod", "rules", "repeat", "on")),
    ("إيموجي", ("automod", "rules", "emoji", "on")),
    ("ضد الريد", ("raid", "on")),
    ("DM للعضو", ("dm_on_action",)),
]


def _get(d: dict, path: tuple[str, ...]) -> Any:
    for key in path:
        d = d[key]
    return d


def _set(d: dict, path: tuple[str, ...], value: Any) -> None:
    for key in path[:-1]:
        d = d[key]
    d[path[-1]] = value


def panel_embed(guild: discord.Guild, st: dict) -> discord.Embed:
    am, rules, raid = st["automod"], st["automod"]["rules"], st["raid"]
    dot = lambda v: "🟢" if v else "⚫"  # noqa: E731
    e = discord.Embed(title="⚙️ لوحة إعدادات الإدارة", color=0x5865F2,
                      description="اضغط على أي زرار عشان تشغّل/توقّف الميزة. التفاصيل بأوامر `/modconfig`.")
    e.add_field(name="📜 سجل الإدارة", value=f"<#{st['log_channel_id']}>" if st["log_channel_id"] else "غير محدد")
    e.add_field(name="👮 رتب الإدارة", value=" ".join(f"<@&{r}>" for r in st["mod_roles"]) or "—")
    e.add_field(name="📩 إشعار العضو (DM)", value=dot(st["dm_on_action"]))

    steps = [f"**{r['count']}** تحذيرات ← {ACTIONS[r['action']][1]}" + (f" ({fmt_duration(r['seconds'])})" if r.get("seconds") else "")
             for r in st["warn_thresholds"]]
    decay = f"{st['warn_decay_days']} يوم" if st["warn_decay_days"] else "مبتنتهيش"
    e.add_field(name="⚡ التصعيد التلقائي", value="\n".join(steps) or "—", inline=True)
    e.add_field(name="⏳ عمر التحذير", value=decay, inline=True)

    def pun(r: dict) -> str:
        base = PUNISH_LABELS.get(r.get("punish", "none"), "؟")
        return f"{base} ({fmt_duration(r['timeout'])})" if r.get("punish") == "timeout" else base

    lines = [
        f"{dot(rules['spam']['on'])} **سبام** — {rules['spam']['max_msgs']} رسالة/{rules['spam']['seconds']}ث ← {pun(rules['spam'])}",
        f"{dot(rules['invites']['on'])} **دعوات** ← {pun(rules['invites'])}",
        f"{dot(rules['links']['on'])} **روابط** (مسموح {len(rules['links']['allow'])} دومين) ← {pun(rules['links'])}",
        f"{dot(rules['mentions']['on'])} **منشن** — {rules['mentions']['max']}+ ← {pun(rules['mentions'])}",
        f"{dot(rules['caps']['on'])} **كابس** — {rules['caps']['pct']}% ← {pun(rules['caps'])}",
        f"{dot(rules['badwords']['on'])} **كلمات ممنوعة** ({len(rules['badwords']['words'])}) ← {pun(rules['badwords'])}",
        f"{dot(rules['repeat']['on'])} **تكرار النص** — {rules['repeat']['max_chars']} حرف/{rules['repeat']['max_words']} كلمة ← {pun(rules['repeat'])}",
        f"{dot(rules['emoji']['on'])} **إيموجي** — {rules['emoji']['max']}+ ← {pun(rules['emoji'])}",
    ]
    e.add_field(name=f"🤖 الأتوماود {dot(am['enabled'])}", value="\n".join(lines), inline=False)
    e.add_field(name=f"🛡️ ضد الريد {dot(raid['on'])}", value=(
        f"{raid['joins']} دخول/{raid['seconds']}ث ← **{PUNISH_LABELS.get(raid['action'], raid['action'])}** "
        f"لمدة {raid['duration_min']} د"
        + (f"\nحد عمر الحساب: {raid['min_account_age_days']} يوم" if raid["min_account_age_days"] else "")
        + ("\nقفل تلقائي للشاتات: ✅" if raid["lockdown"] else "")), inline=False)
    return e


class _LogSelect(discord.ui.ChannelSelect):
    def __init__(self, panel: "ConfigPanel") -> None:
        super().__init__(channel_types=[discord.ChannelType.text], placeholder="📜 اختار قناة سجل الإدارة", row=0)
        self.panel = panel

    async def callback(self, interaction: discord.Interaction) -> None:
        self.panel.st["log_channel_id"] = self.values[0].id
        await self.panel.cog.store.save_settings(interaction.guild_id, self.panel.st)  # type: ignore[arg-type]
        await self.panel.refresh(interaction)


class ConfigPanel(discord.ui.View):
    def __init__(self, cog: "ModConfig", owner_id: int, st: dict) -> None:
        super().__init__(timeout=300)
        self.cog, self.owner_id, self.st = cog, owner_id, st
        self._build()

    def _build(self) -> None:
        self.clear_items()
        self.add_item(_LogSelect(self))
        for i, (label, path) in enumerate(TOGGLES):
            on = bool(_get(self.st, path))
            btn = discord.ui.Button(label=label, emoji="✅" if on else "❌", row=1 + i // 5,
                                    style=discord.ButtonStyle.success if on else discord.ButtonStyle.secondary)
            btn.callback = self._toggle(path)  # type: ignore[method-assign]
            self.add_item(btn)

    def _toggle(self, path: tuple[str, ...]):
        async def callback(interaction: discord.Interaction) -> None:
            _set(self.st, path, not _get(self.st, path))
            await self.cog.store.save_settings(interaction.guild_id, self.st)  # type: ignore[arg-type]
            await self.refresh(interaction)
        return callback

    async def refresh(self, interaction: discord.Interaction) -> None:
        self._build()
        await interaction.response.edit_message(embed=panel_embed(interaction.guild, self.st), view=self)  # type: ignore[arg-type]

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("اللوحة دي مش بتاعتك، افتح لوحتك بـ `/modconfig panel`.", ephemeral=True)
            return False
        return True


class ModConfig(commands.Cog):
    cfg = app_commands.Group(name="modconfig", description="⚙️ إعدادات نظام الإدارة", guild_only=True)

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @property
    def store(self):
        return self.bot.get_cog("Moderation").store  # type: ignore[union-attr]

    async def _gate(self, interaction: discord.Interaction) -> Optional[dict]:
        st = await self.store.settings(interaction.guild_id)
        if has_staff_access(interaction.user, "manage_guild", st, allow_mod_role=False):  # type: ignore[arg-type]
            return st
        await interaction.response.send_message(embed=error_embed("الإعدادات لأصحاب صلاحية «إدارة السيرفر» بس 🏺"),
                                                ephemeral=True)
        return None

    async def _done(self, interaction: discord.Interaction, st: dict, text: str) -> None:
        await self.store.save_settings(interaction.guild_id, st)  # type: ignore[arg-type]
        await interaction.response.send_message(embed=ok_embed(text), ephemeral=True)

    # ───── اللوحة ─────
    @cfg.command(name="panel", description="🎛️ لوحة التحكم التفاعلية")
    async def panel_cmd(self, interaction: discord.Interaction) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        view = ConfigPanel(self, interaction.user.id, st)
        await interaction.response.send_message(embed=panel_embed(interaction.guild, st), view=view, ephemeral=True)  # type: ignore[arg-type]

    # ───── إعدادات عامة ─────
    @cfg.command(name="logchannel", description="📜 تحديد قناة سجل الإدارة")
    @app_commands.describe(channel="القناة")
    async def logchannel_cmd(self, interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        me = channel.permissions_for(interaction.guild.me)  # type: ignore[union-attr]
        if not (me.send_messages and me.embed_links):
            return await interaction.response.send_message(
                embed=error_embed("البوت مش قادر يكتب Embeds في القناة دي. اديله صلاحية الإرسال وتضمين الروابط."),
                ephemeral=True)
        st["log_channel_id"] = channel.id
        await self._done(interaction, st, f"قناة السجل بقت {channel.mention}")

    @cfg.command(name="modrole", description="👮 إضافة/إزالة رتبة إدارة (تقدر تستخدم أوامر المشرفين العاديين)")
    @app_commands.describe(action="إضافة أو إزالة", role="الرتبة")
    @app_commands.choices(action=[app_commands.Choice(name="إضافة", value="add"),
                                  app_commands.Choice(name="إزالة", value="remove")])
    async def modrole_cmd(self, interaction: discord.Interaction, action: app_commands.Choice[str], role: discord.Role) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        roles = set(st["mod_roles"])
        roles.add(role.id) if action.value == "add" else roles.discard(role.id)
        st["mod_roles"] = sorted(roles)
        await self._done(interaction, st, f"{'اتضافت' if action.value == 'add' else 'اتشالت'} الرتبة {role.mention}")

    @cfg.command(name="warnrule", description="⚡ ضبط حد تصعيد (مثال: 3 تحذيرات ← كتم ساعة)")
    @app_commands.describe(count="عدد التحذيرات النشطة", action="العقوبة", duration="مدة الكتم (لو العقوبة كتم)")
    @app_commands.choices(action=[app_commands.Choice(name="كتم", value="timeout"),
                                  app_commands.Choice(name="طرد", value="kick"),
                                  app_commands.Choice(name="حظر", value="ban")])
    async def warnrule_cmd(self, interaction: discord.Interaction, count: app_commands.Range[int, 1, 50],
                           action: app_commands.Choice[str], duration: Optional[str] = None) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        seconds = None
        if action.value == "timeout":
            seconds = parse_duration(duration or "1h")
            if not seconds or seconds > 28 * 86400:
                return await interaction.response.send_message(embed=error_embed("مدة الكتم غلط (أقصى 28 يوم)."), ephemeral=True)
        rules = [r for r in st["warn_thresholds"] if r["count"] != count]
        rules.append({"count": count, "action": action.value, "seconds": seconds})
        st["warn_thresholds"] = sorted(rules, key=lambda r: r["count"])
        await self._done(interaction, st, f"عند **{count}** تحذيرات ← {action.name}"
                         + (f" ({fmt_duration(seconds)})" if seconds else ""))

    @cfg.command(name="warnrule_remove", description="🧯 حذف حد تصعيد")
    @app_commands.describe(count="عدد التحذيرات بتاع الحد")
    async def warnrule_remove_cmd(self, interaction: discord.Interaction, count: app_commands.Range[int, 1, 50]) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        before = len(st["warn_thresholds"])
        st["warn_thresholds"] = [r for r in st["warn_thresholds"] if r["count"] != count]
        if len(st["warn_thresholds"]) == before:
            return await interaction.response.send_message(embed=error_embed("مفيش حد بالرقم ده."), ephemeral=True)
        await self._done(interaction, st, f"اتحذف حد الـ {count} تحذيرات.")

    @cfg.command(name="decay", description="⏳ التحذيرات تنتهي بعد كام يوم (0 = مبتنتهيش)")
    @app_commands.describe(days="عدد الأيام")
    async def decay_cmd(self, interaction: discord.Interaction, days: app_commands.Range[int, 0, 365]) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        st["warn_decay_days"] = days
        await self._done(interaction, st, f"التحذيرات الجديدة هتنتهي بعد **{days}** يوم." if days else
                         "التحذيرات الجديدة مش هتنتهي لوحدها.")

    # ───── أتوماود ─────
    @cfg.command(name="rule", description="🔧 تعديل قاعدة أتوماود (تشغيل، عقوبة، حدود)")
    @app_commands.describe(name="القاعدة", enabled="تشغيل/إيقاف", punish="العقوبة بعد حذف الرسالة",
                           duration="مدة الكتم لو العقوبة كتم", limit="الحد: سبام=عدد الرسايل، منشن=عدد المنشن، كابس=النسبة %، إيموجي=العدد، تكرار=عدد الحروف",
                           window="نافذة السبام بالثواني")
    @app_commands.choices(
        name=[app_commands.Choice(name=v, value=k) for k, v in RULE_LABELS.items()],
        punish=[app_commands.Choice(name=v, value=k) for k, v in PUNISH_LABELS.items()])
    async def rule_cmd(self, interaction: discord.Interaction, name: app_commands.Choice[str],
                       enabled: Optional[bool] = None, punish: Optional[app_commands.Choice[str]] = None,
                       duration: Optional[str] = None, limit: Optional[app_commands.Range[int, 2, 100]] = None,
                       window: Optional[app_commands.Range[int, 2, 60]] = None) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        rule = st["automod"]["rules"][name.value]
        if enabled is not None:
            rule["on"] = enabled
        if punish is not None:
            rule["punish"] = punish.value
        if duration is not None:
            seconds = parse_duration(duration)
            if not seconds or seconds > 28 * 86400:
                return await interaction.response.send_message(embed=error_embed("مدة الكتم غلط."), ephemeral=True)
            rule["timeout"] = seconds
        if limit is not None:
            key = {"spam": "max_msgs", "mentions": "max", "caps": "pct", "emoji": "max", "repeat": "max_chars"}.get(name.value)
            if key is None:
                return await interaction.response.send_message(embed=error_embed("القاعدة دي مفيهاش حد رقمي."), ephemeral=True)
            if name.value == "caps" and limit < 30:
                return await interaction.response.send_message(embed=error_embed("نسبة الكابس لازم 30% أو أكتر."), ephemeral=True)
            rule[key] = limit
        if window is not None:
            if name.value != "spam":
                return await interaction.response.send_message(embed=error_embed("النافذة للسبام بس."), ephemeral=True)
            rule["seconds"] = window
        await self._done(interaction, st, f"اتحدّثت قاعدة **{name.name}**. شوفها في `/modconfig panel`.")

    @cfg.command(name="badword", description="🤬 إدارة الكلمات الممنوعة")
    @app_commands.describe(action="العملية", word="الكلمة (للإضافة/الإزالة)")
    @app_commands.choices(action=[app_commands.Choice(name="إضافة", value="add"),
                                  app_commands.Choice(name="إزالة", value="remove"),
                                  app_commands.Choice(name="عرض", value="list")])
    async def badword_cmd(self, interaction: discord.Interaction, action: app_commands.Choice[str],
                          word: Optional[str] = None) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        words: list[str] = st["automod"]["rules"]["badwords"]["words"]
        if action.value == "list":
            return await interaction.response.send_message(
                embed=discord.Embed(title="🤬 الكلمات الممنوعة", color=0x9B59B6,
                                    description="\n".join(f"• ||{w}||" for w in words) or "مفيش كلمات."), ephemeral=True)
        if not word or len(word) > 60:
            return await interaction.response.send_message(embed=error_embed("اكتب الكلمة (لحد 60 حرف)."), ephemeral=True)
        word = word.strip().lower()
        if action.value == "add":
            if word not in words:
                words.append(word)
        elif word in words:
            words.remove(word)
        else:
            return await interaction.response.send_message(embed=error_embed("الكلمة دي مش في القايمة."), ephemeral=True)
        await self._done(interaction, st, f"{'اتضافت' if action.value == 'add' else 'اتشالت'} الكلمة. (العدد: {len(words)})")

    @cfg.command(name="linkallow", description="🔗 الدومينات المسموحة لما قاعدة الروابط شغالة")
    @app_commands.describe(action="العملية", domain="الدومين (مثال: youtube.com)")
    @app_commands.choices(action=[app_commands.Choice(name="إضافة", value="add"),
                                  app_commands.Choice(name="إزالة", value="remove")])
    async def linkallow_cmd(self, interaction: discord.Interaction, action: app_commands.Choice[str], domain: str) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        domain = domain.lower().replace("https://", "").replace("http://", "").strip("/ ").removeprefix("www.")
        allow: list[str] = st["automod"]["rules"]["links"]["allow"]
        if action.value == "add" and domain not in allow:
            allow.append(domain)
        elif action.value == "remove" and domain in allow:
            allow.remove(domain)
        await self._done(interaction, st, f"الدومينات المسموحة: {', '.join(allow) or '—'}")

    @cfg.command(name="exempt", description="🛂 استثناء رتبة أو قناة من الأتوماود")
    @app_commands.describe(action="العملية", role="الرتبة", channel="القناة")
    @app_commands.choices(action=[app_commands.Choice(name="إضافة", value="add"),
                                  app_commands.Choice(name="إزالة", value="remove")])
    async def exempt_cmd(self, interaction: discord.Interaction, action: app_commands.Choice[str],
                         role: Optional[discord.Role] = None, channel: Optional[discord.TextChannel] = None) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        if role is None and channel is None:
            return await interaction.response.send_message(embed=error_embed("اختار رتبة أو قناة."), ephemeral=True)
        am = st["automod"]
        for target, key in ((role, "exempt_roles"), (channel, "exempt_channels")):
            if target is None:
                continue
            ids = set(am[key])
            ids.add(target.id) if action.value == "add" else ids.discard(target.id)
            am[key] = sorted(ids)
        await self._done(interaction, st, "اتحدّثت الاستثناءات.")

    # ───── ضد الريد ─────
    @cfg.command(name="raid", description="🛡️ ضبط الحماية من الريد")
    @app_commands.describe(enabled="تشغيل/إيقاف", joins="عدد الدخول اللي يعتبر ريد", seconds="خلال كام ثانية",
                           action="الإجراء على الداخلين وقت الريد", duration_min="مدة وضع الريد بالدقايق",
                           min_account_age_days="اطرد الحسابات الأحدث من كام يوم (0 = مقفول)",
                           lockdown="قفل الشاتات تلقائي وقت الريد")
    @app_commands.choices(action=[app_commands.Choice(name="طرد", value="kick"),
                                  app_commands.Choice(name="كتم", value="timeout"),
                                  app_commands.Choice(name="حظر", value="ban")])
    async def raid_cmd(self, interaction: discord.Interaction, enabled: Optional[bool] = None,
                       joins: Optional[app_commands.Range[int, 3, 100]] = None,
                       seconds: Optional[app_commands.Range[int, 3, 120]] = None,
                       action: Optional[app_commands.Choice[str]] = None,
                       duration_min: Optional[app_commands.Range[int, 1, 1440]] = None,
                       min_account_age_days: Optional[app_commands.Range[int, 0, 365]] = None,
                       lockdown: Optional[bool] = None) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        raid = st["raid"]
        for key, value in (("on", enabled), ("joins", joins), ("seconds", seconds), ("duration_min", duration_min),
                           ("min_account_age_days", min_account_age_days), ("lockdown", lockdown)):
            if value is not None:
                raid[key] = value
        if action is not None:
            raid["action"] = action.value
        await self._done(interaction, st, "اتحدّثت إعدادات ضد الريد. شوفها في `/modconfig panel`.")

    @cfg.command(name="raidmode", description="🚨 تشغيل/إيقاف وضع الريد يدويًا")
    @app_commands.describe(mode="الحالة")
    @app_commands.choices(mode=[app_commands.Choice(name="تشغيل", value="on"), app_commands.Choice(name="إيقاف", value="off")])
    async def raidmode_cmd(self, interaction: discord.Interaction, mode: app_commands.Choice[str]) -> None:
        st = await self._gate(interaction)
        if st is None:
            return
        automod = self.bot.get_cog("AutoMod")
        if automod is None:
            return await interaction.response.send_message(embed=error_embed("كوج الأتوماود مش محمّل."), ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        if mode.value == "on":
            await automod.start_raid(interaction.guild, st, f"تشغيل يدوي بواسطة {interaction.user}")  # type: ignore[attr-defined]
            await interaction.followup.send(embed=ok_embed("وضع الريد شغال. (لازم «ضد الريد» يكون مفعّل عشان يتنفّذ على الداخلين)."))
        else:
            await automod.end_raid(interaction.guild, st)  # type: ignore[attr-defined]
            await interaction.followup.send(embed=ok_embed("وضع الريد اتقفل."))

    @cfg.command(name="reset", description="♻️ رجّع كل إعدادات الإدارة للافتراضي")
    async def reset_cmd(self, interaction: discord.Interaction) -> None:
        if await self._gate(interaction) is None:
            return
        await self.store.reset_settings(interaction.guild_id)  # type: ignore[arg-type]
        await interaction.response.send_message(embed=ok_embed("اترجعت الإعدادات للافتراضي (الحالات والسجل ماتمسحوش)."), ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ModConfig(bot))

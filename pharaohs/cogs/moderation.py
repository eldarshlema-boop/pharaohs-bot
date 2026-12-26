"""كوج الإدارة: أوامر /mod (تحذير، كتم، طرد، حظر، مسح، قفل...) + نظام حالات وتصعيد تلقائي وسجل."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import timedelta
from pathlib import Path
from typing import Any, Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.config.moderation import ACTIONS, DM_ACTIONS, MAX_REASON, MAX_TIMEOUT, PAGE_SIZE, STATEFUL_ACTIONS
from pharaohs.db.modstore import ModStore
from pharaohs.logsetup import log
from pharaohs.utils.modtools import (
    case_embed, dm_embed, error_embed, fmt_duration, has_staff_access, hierarchy_error,
    ok_embed, parse_duration, short, ts,
)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
_LOCK_FILE = Path(__file__).resolve().parents[1] / "data" / "lock_overrides.json"
_REASON = app_commands.Range[str, 1, MAX_REASON]


# ════════════════════════════ واجهات (أزرار) ════════════════════════════
class CasesPager(discord.ui.View):
    """سجل حالات عضو بصفحات."""

    def __init__(self, cog: "Moderation", owner_id: int, guild: discord.Guild, user: discord.abc.User,
                 action: Optional[str], interaction: discord.Interaction) -> None:
        super().__init__(timeout=180)
        self.cog, self.owner_id, self.guild, self.user, self.action = cog, owner_id, guild, user, action
        self.interaction = interaction
        self.page = 0

    async def render(self) -> discord.Embed:
        total = await self.cog.store.count_cases(self.guild.id, user_id=self.user.id, action=self.action)
        pages = max(1, -(-total // PAGE_SIZE))
        self.page = max(0, min(self.page, pages - 1))
        rows = await self.cog.store.list_cases(self.guild.id, user_id=self.user.id, action=self.action,
                                               limit=PAGE_SIZE, offset=self.page * PAGE_SIZE)
        lines = []
        for c in rows:
            icon, label, _ = ACTIONS.get(c["action"], ("📌", c["action"], 0))
            dur = f" • {fmt_duration(c['duration'])}" if c["duration"] else ""
            state = " • _منتهية_" if (not c["active"] and c["action"] in STATEFUL_ACTIONS) else ""
            lines.append(f"**#{c['case_id']}** {icon} **{label}**{dur}{state} • {ts(c['created_at'])}\n"
                         f"└ {short(c['reason'], 120)} — <@{c['mod_id']}>")
        e = discord.Embed(title=f"📚 سجل {self.user}", description="\n\n".join(lines) or "مفيش حالات مسجّلة.",
                          color=0x3498DB)
        e.set_footer(text=f"صفحة {self.page + 1}/{pages} • إجمالي {total}")
        self.prev.disabled = self.page <= 0
        self.next.disabled = self.page >= pages - 1
        return e

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("الأزرار دي مش ليك.", ephemeral=True)
            return False
        return True

    @discord.ui.button(emoji="◀️", style=discord.ButtonStyle.secondary)
    async def prev(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.page -= 1
        await interaction.response.edit_message(embed=await self.render(), view=self)

    @discord.ui.button(emoji="▶️", style=discord.ButtonStyle.secondary)
    async def next(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.page += 1
        await interaction.response.edit_message(embed=await self.render(), view=self)

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]
        try:
            await self.interaction.edit_original_response(view=self)
        except discord.HTTPException:
            pass


class UndoView(discord.ui.View):
    """زرار «تراجع» بعد الحظر/الكتم (90 ثانية، للمشرف اللي نفّذ بس)."""

    def __init__(self, cog: "Moderation", case: dict, moderator_id: int, interaction: discord.Interaction) -> None:
        super().__init__(timeout=90)
        self.cog, self.case, self.moderator_id, self.interaction = cog, case, moderator_id, interaction

    @discord.ui.button(label="تراجع", emoji="↩️", style=discord.ButtonStyle.secondary)
    async def undo(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id != self.moderator_id:
            await interaction.response.send_message("المشرف اللي نفّذ الإجراء بس يقدر يتراجع.", ephemeral=True)
            return
        await interaction.response.defer()
        guild, uid = interaction.guild, self.case["user_id"]
        reason = f"تراجع عن الحالة #{self.case['case_id']}"
        if self.case["action"] in ("ban", "tempban"):
            new_case, err = await self.cog._unban(guild, uid, interaction.user, reason)
        else:
            member = guild.get_member(uid)
            new_case, err = (None, "العضو مش موجود في السيرفر.") if member is None else \
                await self.cog._untimeout(guild, member, interaction.user, reason)
        self.stop()
        if err:
            await interaction.followup.send(embed=error_embed(err), ephemeral=True)
            return
        await interaction.edit_original_response(view=None)
        await interaction.followup.send(embed=ok_embed(
            f"اتراجع عن الحالة #{self.case['case_id']} (حالة جديدة #{new_case['case_id']})"))

    async def on_timeout(self) -> None:
        try:
            await self.interaction.edit_original_response(view=None)
        except discord.HTTPException:
            pass


# ════════════════════════════ الكوج ════════════════════════════
class Moderation(commands.Cog):
    mod = app_commands.Group(name="mod", description="🛡️ نظام الإدارة", guild_only=True)

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.store = ModStore(DATA_DIR / "moderation.sqlite3")
        self._silent: dict[tuple[int, int], float] = {}   # حظر نفّذناه إحنا (عشان مانسجّله مرتين)

    async def cog_load(self) -> None:
        await self.store.connect()
        self.expire_loop.start()

    async def cog_unload(self) -> None:
        self.expire_loop.cancel()
        await self.store.close()

    # ───── مساعدات ─────
    @staticmethod
    async def _error(interaction: discord.Interaction, text: str) -> None:
        embed = error_embed(text)
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)

    async def _gate(self, interaction: discord.Interaction, perm: Optional[str], *, mod_role: bool = True) -> Optional[dict]:
        st = await self.store.settings(interaction.guild_id)  # type: ignore[arg-type]
        if has_staff_access(interaction.user, perm, st, allow_mod_role=mod_role):  # type: ignore[arg-type]
            return st
        await self._error(interaction, "معندكش صلاحية لاستخدام الأمر ده 🏺")
        return None

    async def log(self, guild: discord.Guild, embed: discord.Embed, settings: Optional[dict] = None) -> None:
        st = settings or await self.store.settings(guild.id)
        channel = guild.get_channel(st["log_channel_id"]) if st.get("log_channel_id") else None
        if channel is None:
            return
        try:
            await channel.send(embed=embed)  # type: ignore[union-attr]
        except discord.HTTPException:
            log.warning("Couldn't write to mod log channel in guild %s", guild.id)

    async def _dm(self, guild: discord.Guild, target: discord.abc.User, case: dict) -> bool:
        try:
            await target.send(embed=dm_embed(guild, case))
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    # ───── قلب النظام: تنفيذ + تسجيل ─────
    async def _execute(self, guild: discord.Guild, target: discord.abc.User, moderator: discord.abc.User,
                       action: str, reason: str, *, seconds: Optional[int] = None, delete_days: int = 0,
                       settings: Optional[dict] = None, dm: bool = True,
                       extra: Optional[dict] = None) -> tuple[Optional[dict], Optional[str]]:
        """بيسجّل الحالة، يبعت DM، ينفّذ الإجراء في ديسكورد، ويكتب السجل. بيرجّع (حالة, خطأ)."""
        st = settings or await self.store.settings(guild.id)
        reason = (reason or "بدون سبب")[:MAX_REASON]
        now = int(time.time())
        expires = None
        if action in ("timeout", "tempban") and seconds:
            expires = now + seconds
        elif action == "warn" and st.get("warn_decay_days"):
            expires = now + int(st["warn_decay_days"]) * 86400
        member = guild.get_member(target.id)
        if action == "timeout" and member is None:
            return None, "العضو مش موجود في السيرفر."

        case = await self.store.add_case(guild.id, target.id, moderator.id, action, reason, expires_at=expires,
                                         duration=seconds if action in ("timeout", "tempban") else None,
                                         extra={**(extra or {}), "name": str(target)})
        if dm and st.get("dm_on_action") and member is not None and action in DM_ACTIONS:
            await self._dm(guild, member, case)

        audit = f"[{moderator}] {reason}"[:512]
        try:
            if action == "timeout":
                await member.timeout(timedelta(seconds=seconds or 0), reason=audit)  # type: ignore[union-attr]
            elif action == "kick":
                await guild.kick(target, reason=audit)
            elif action in ("ban", "tempban", "softban"):
                self._silent[(guild.id, target.id)] = time.monotonic()
                await guild.ban(target, reason=audit, delete_message_seconds=max(0, min(7, delete_days)) * 86400)
                if action == "softban":
                    await guild.unban(target, reason="سوفت بان: فك الحظر بعد مسح الرسائل")
                    await self.store.update_case(guild.id, case["case_id"], active=False)
                    case["active"] = False
                else:
                    await self.store.deactivate_user(guild.id, target.id, ("ban", "tempban"),
                                                     except_case=case["case_id"])
        except discord.Forbidden:
            await self.store.delete_case(guild.id, case["case_id"])
            return None, "البوت معندوش صلاحية ينفّذ ده (راجع صلاحياته وترتيب رتبته)."
        except discord.HTTPException as exc:
            await self.store.delete_case(guild.id, case["case_id"])
            return None, f"ديسكورد رفض الطلب: {exc.text or exc.status}"

        await self.log(guild, case_embed(case), st)
        return case, None

    async def _unban(self, guild: discord.Guild, user_id: int, moderator: discord.abc.User, reason: str,
                     settings: Optional[dict] = None) -> tuple[Optional[dict], Optional[str]]:
        st = settings or await self.store.settings(guild.id)
        try:
            await guild.unban(discord.Object(id=user_id), reason=f"[{moderator}] {reason}"[:512])
        except discord.NotFound:
            return None, "العضو ده مش محظور."
        except discord.Forbidden:
            return None, "البوت معندوش صلاحية فك الحظر."
        except discord.HTTPException as exc:
            return None, f"ديسكورد رفض الطلب: {exc.text or exc.status}"
        await self.store.deactivate_user(guild.id, user_id, ("ban", "tempban"))
        known = self.bot.get_user(user_id)
        case = await self.store.add_case(guild.id, user_id, moderator.id, "unban", reason[:MAX_REASON],
                                         extra={"name": str(known)} if known else {})
        await self.log(guild, case_embed(case), st)
        return case, None

    async def _untimeout(self, guild: discord.Guild, member: discord.Member, moderator: discord.abc.User,
                         reason: str, settings: Optional[dict] = None) -> tuple[Optional[dict], Optional[str]]:
        st = settings or await self.store.settings(guild.id)
        try:
            await member.timeout(None, reason=f"[{moderator}] {reason}"[:512])
        except discord.Forbidden:
            return None, "البوت معندوش صلاحية يفك الكتم."
        except discord.HTTPException as exc:
            return None, f"ديسكورد رفض الطلب: {exc.text or exc.status}"
        await self.store.deactivate_user(guild.id, member.id, ("timeout",))
        case = await self.store.add_case(guild.id, member.id, moderator.id, "untimeout", reason[:MAX_REASON],
                                         extra={"name": str(member)})
        await self.log(guild, case_embed(case), st)
        return case, None

    async def _escalate(self, guild: discord.Guild, member: discord.Member, st: dict) -> Optional[dict]:
        """بعد كل تحذير: لو العدد وصل لحد من حدود التصعيد بنفّذ عقوبته أوتوماتيك."""
        count = await self.store.active_warns(guild.id, member.id)
        for rule in st["warn_thresholds"]:
            if rule["count"] != count:
                continue
            if hierarchy_error(guild, guild.me, member, member.id):
                return None
            case, err = await self._execute(guild, member, guild.me, rule["action"],
                                            f"تصعيد تلقائي: وصل {count} تحذيرات", seconds=rule.get("seconds"),
                                            settings=st)
            if err:
                log.warning("Warn escalation failed in guild %s: %s", guild.id, err)
            return case
        return None

    async def auto_punish(self, guild: discord.Guild, member: discord.Member, action: str, reason: str, *,
                          seconds: Optional[int] = None, settings: Optional[dict] = None,
                          extra: Optional[dict] = None) -> Optional[dict]:
        """واجهة للأتوماود وضد الريد: بتنفّذ بإسم البوت وبتحترم تسلسل الرتب."""
        st = settings or await self.store.settings(guild.id)
        if hierarchy_error(guild, guild.me, member, member.id):
            return None
        case, err = await self._execute(guild, member, guild.me, action, reason, seconds=seconds, settings=st,
                                        extra=extra)
        if err:
            log.warning("Auto punish %s failed in guild %s: %s", action, guild.id, err)
            return None
        if action == "warn":
            await self._escalate(guild, member, st)
        return case

    async def _action(self, interaction: discord.Interaction, *, perm: str, target: discord.abc.User, action: str,
                      reason: str, seconds: Optional[int] = None, delete_days: int = 0, mod_role: bool = True) -> None:
        guild = interaction.guild
        st = await self._gate(interaction, perm, mod_role=mod_role)
        if st is None:
            return
        member = guild.get_member(target.id)
        if member is None and action in ("warn", "timeout", "kick"):
            return await self._error(interaction, "العضو ده مش موجود في السيرفر.")
        if (err := hierarchy_error(guild, interaction.user, member, target.id)):
            return await self._error(interaction, err)
        await interaction.response.defer()
        case, err = await self._execute(guild, member or target, interaction.user, action, reason,
                                        seconds=seconds, delete_days=delete_days, settings=st)
        if err:
            return await interaction.followup.send(embed=error_embed(err), ephemeral=True)
        embeds = [case_embed(case)]
        if action == "warn":
            total = await self.store.active_warns(guild.id, target.id)
            embeds[0].set_footer(text=f"التحذيرات النشطة: {total}")
            esc = await self._escalate(guild, member, st)  # type: ignore[arg-type]
            if esc:
                e = case_embed(esc)
                e.title = f"⚡ تصعيد تلقائي • {e.title}"
                embeds.append(e)
        kwargs: dict[str, Any] = {"embeds": embeds}
        if action in ("ban", "tempban", "timeout"):
            kwargs["view"] = UndoView(self, case, interaction.user.id, interaction)
        await interaction.followup.send(**kwargs)

    # ───── أوامر العقوبات ─────
    @mod.command(name="warn", description="⚠️ تحذير عضو (بيتحسب في التصعيد التلقائي)")
    @app_commands.describe(user="العضو", reason="سبب التحذير")
    async def warn_cmd(self, interaction: discord.Interaction, user: discord.Member, reason: _REASON = "بدون سبب") -> None:
        await self._action(interaction, perm="moderate_members", target=user, action="warn", reason=reason)

    @mod.command(name="timeout", description="🔇 كتم عضو لمدة (مثال: 10m أو 2h أو 1d أو 1h30m)")
    @app_commands.describe(user="العضو", duration="المدة: 30m / 2h / 1d (أقصى 28 يوم)", reason="السبب")
    async def timeout_cmd(self, interaction: discord.Interaction, user: discord.Member, duration: str,
                          reason: _REASON = "بدون سبب") -> None:
        seconds = parse_duration(duration)
        if not seconds or seconds > MAX_TIMEOUT:
            return await self._error(interaction, "المدة غلط. جرّب `30m` أو `2h` أو `1d` (أقصى مدة 28 يوم).")
        await self._action(interaction, perm="moderate_members", target=user, action="timeout",
                           reason=reason, seconds=seconds)

    @mod.command(name="untimeout", description="🔊 فك الكتم عن عضو")
    @app_commands.describe(user="العضو", reason="السبب")
    async def untimeout_cmd(self, interaction: discord.Interaction, user: discord.Member,
                            reason: _REASON = "بدون سبب") -> None:
        st = await self._gate(interaction, "moderate_members")
        if st is None:
            return
        if user.timed_out_until is None:
            return await self._error(interaction, "العضو ده مش مكتوم.")
        await interaction.response.defer()
        case, err = await self._untimeout(interaction.guild, user, interaction.user, reason, st)
        await interaction.followup.send(embed=case_embed(case) if case else error_embed(err or "؟"),
                                        ephemeral=case is None)

    @mod.command(name="kick", description="👢 طرد عضو من السيرفر")
    @app_commands.describe(user="العضو", reason="السبب")
    async def kick_cmd(self, interaction: discord.Interaction, user: discord.Member, reason: _REASON = "بدون سبب") -> None:
        await self._action(interaction, perm="kick_members", target=user, action="kick", reason=reason)

    @mod.command(name="ban", description="🔨 حظر عضو (دايم، أو مؤقت لو حددت مدة)")
    @app_commands.describe(user="العضو", reason="السبب", duration="مدة الحظر المؤقت (مثال 7d) — سيبه فاضي للحظر الدايم",
                           delete_days="مسح رسائل آخر كام يوم (0-7)")
    async def ban_cmd(self, interaction: discord.Interaction, user: discord.User, reason: _REASON = "بدون سبب",
                      duration: Optional[str] = None, delete_days: app_commands.Range[int, 0, 7] = 0) -> None:
        action, seconds = "ban", None
        if duration:
            seconds = parse_duration(duration)
            if not seconds:
                return await self._error(interaction, "مدة الحظر غلط. جرّب `7d` أو `12h`.")
            action = "tempban"
        await self._action(interaction, perm="ban_members", target=user, action=action, reason=reason,
                           seconds=seconds, delete_days=delete_days, mod_role=False)

    @mod.command(name="softban", description="🧹 حظر وفك فوري (بيمسح رسايل العضو من غير ما يفضل محظور)")
    @app_commands.describe(user="العضو", reason="السبب", delete_days="مسح رسائل آخر كام يوم (1-7)")
    async def softban_cmd(self, interaction: discord.Interaction, user: discord.Member, reason: _REASON = "بدون سبب",
                          delete_days: app_commands.Range[int, 1, 7] = 1) -> None:
        await self._action(interaction, perm="ban_members", target=user, action="softban", reason=reason,
                           delete_days=delete_days, mod_role=False)

    @mod.command(name="unban", description="🕊️ فك حظر عضو (اختار من القايمة أو اكتب الـ ID)")
    @app_commands.describe(user="العضو المحظور أو الـ ID بتاعه", reason="السبب")
    async def unban_cmd(self, interaction: discord.Interaction, user: str, reason: _REASON = "بدون سبب") -> None:
        st = await self._gate(interaction, "ban_members", mod_role=False)
        if st is None:
            return
        digits = "".join(ch for ch in user if ch.isdigit())
        if not digits:
            return await self._error(interaction, "اكتب الـ ID بتاع العضو أو اختاره من القايمة.")
        await interaction.response.defer()
        case, err = await self._unban(interaction.guild, int(digits), interaction.user, reason, st)
        await interaction.followup.send(embed=case_embed(case) if case else error_embed(err or "؟"),
                                        ephemeral=case is None)

    @unban_cmd.autocomplete("user")
    async def _unban_ac(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        rows = await self.store.list_cases(interaction.guild_id, active_only=True, limit=25)  # type: ignore[arg-type]
        out, seen = [], set()
        for c in rows:
            if c["action"] not in ("ban", "tempban") or c["user_id"] in seen:
                continue
            seen.add(c["user_id"])
            label = f"{c['extra'].get('name', 'غير معروف')} ({c['user_id']}) • #{c['case_id']}"
            if current.lower() in label.lower():
                out.append(app_commands.Choice(name=label[:100], value=str(c["user_id"])))
        return out[:25]

    @mod.command(name="note", description="📝 ملاحظة إدارية خاصة على عضو (مبتتبعتلوش)")
    @app_commands.describe(user="العضو", text="الملاحظة")
    async def note_cmd(self, interaction: discord.Interaction, user: discord.User, text: _REASON) -> None:
        st = await self._gate(interaction, "moderate_members")
        if st is None:
            return
        case = await self.store.add_case(interaction.guild_id, user.id, interaction.user.id, "note", text,  # type: ignore[arg-type]
                                         extra={"name": str(user)})
        await self.log(interaction.guild, case_embed(case), st)
        await interaction.response.send_message(embed=case_embed(case), ephemeral=True)

    # ───── السجل والحالات ─────
    @mod.command(name="history", description="📚 سجل كل حالات عضو (بصفحات)")
    @app_commands.describe(user="العضو", type="نوع الحالات")
    @app_commands.choices(type=[app_commands.Choice(name=ACTIONS[k][1], value=k)
                                for k in ("warn", "timeout", "kick", "ban", "note")])
    async def history_cmd(self, interaction: discord.Interaction, user: discord.User,
                          type: Optional[app_commands.Choice[str]] = None) -> None:
        if await self._gate(interaction, "moderate_members") is None:
            return
        view = CasesPager(self, interaction.user.id, interaction.guild, user, type.value if type else None, interaction)
        await interaction.response.send_message(embed=await view.render(), view=view, ephemeral=True)

    @mod.command(name="warnings", description="⚠️ التحذيرات النشطة على عضو")
    @app_commands.describe(user="العضو")
    async def warnings_cmd(self, interaction: discord.Interaction, user: discord.User) -> None:
        if await self._gate(interaction, "moderate_members") is None:
            return
        view = CasesPager(self, interaction.user.id, interaction.guild, user, "warn", interaction)
        await interaction.response.send_message(embed=await view.render(), view=view, ephemeral=True)

    @mod.command(name="case", description="🔎 عرض حالة برقمها")
    @app_commands.describe(case_id="رقم الحالة")
    async def case_cmd(self, interaction: discord.Interaction, case_id: app_commands.Range[int, 1]) -> None:
        if await self._gate(interaction, "moderate_members") is None:
            return
        case = await self.store.get_case(interaction.guild_id, case_id)  # type: ignore[arg-type]
        if case is None:
            return await self._error(interaction, f"مفيش حالة برقم #{case_id}.")
        await interaction.response.send_message(embed=case_embed(case), ephemeral=True)

    @mod.command(name="reason", description="✏️ تعديل سبب حالة")
    @app_commands.describe(case_id="رقم الحالة", reason="السبب الجديد")
    async def reason_cmd(self, interaction: discord.Interaction, case_id: app_commands.Range[int, 1], reason: _REASON) -> None:
        st = await self._gate(interaction, "moderate_members")
        if st is None:
            return
        if not await self.store.update_case(interaction.guild_id, case_id, reason=reason):  # type: ignore[arg-type]
            return await self._error(interaction, f"مفيش حالة برقم #{case_id}.")
        case = await self.store.get_case(interaction.guild_id, case_id)  # type: ignore[arg-type]
        await self.log(interaction.guild, discord.Embed(
            description=f"✏️ {interaction.user.mention} عدّل سبب الحالة #{case_id}", color=0x3498DB), st)
        await interaction.response.send_message(embed=case_embed(case), ephemeral=True)  # type: ignore[arg-type]

    @mod.command(name="unwarn", description="🧽 إلغاء تحذير (بيفضل في السجل كمنتهي)")
    @app_commands.describe(case_id="رقم حالة التحذير")
    async def unwarn_cmd(self, interaction: discord.Interaction, case_id: app_commands.Range[int, 1]) -> None:
        st = await self._gate(interaction, "moderate_members")
        if st is None:
            return
        case = await self.store.get_case(interaction.guild_id, case_id)  # type: ignore[arg-type]
        if case is None or case["action"] != "warn":
            return await self._error(interaction, f"الحالة #{case_id} مش تحذير.")
        if not case["active"]:
            return await self._error(interaction, "التحذير ده منتهي أو ملغي قبل كده.")
        await self.store.update_case(interaction.guild_id, case_id, active=False)  # type: ignore[arg-type]
        await self.log(interaction.guild, discord.Embed(
            description=f"🧽 {interaction.user.mention} ألغى تحذير الحالة #{case_id} عن <@{case['user_id']}>",
            color=0x2ECC71), st)
        await interaction.response.send_message(embed=ok_embed(f"اتلغى تحذير الحالة #{case_id}."))

    @mod.command(name="delcase", description="🗑️ مسح حالة نهائيًا (للأدمن بس)")
    @app_commands.describe(case_id="رقم الحالة")
    async def delcase_cmd(self, interaction: discord.Interaction, case_id: app_commands.Range[int, 1]) -> None:
        st = await self._gate(interaction, "administrator", mod_role=False)
        if st is None:
            return
        if not await self.store.delete_case(interaction.guild_id, case_id):  # type: ignore[arg-type]
            return await self._error(interaction, f"مفيش حالة برقم #{case_id}.")
        await self.log(interaction.guild, discord.Embed(
            description=f"🗑️ {interaction.user.mention} مسح الحالة #{case_id} نهائيًا", color=0x95A5A6), st)
        await interaction.response.send_message(embed=ok_embed(f"اتمسحت الحالة #{case_id}."), ephemeral=True)

    @mod.command(name="profile", description="🪪 ملف إداري كامل لعضو (حساب + سجل + مؤشر خطورة)")
    @app_commands.describe(user="العضو")
    async def profile_cmd(self, interaction: discord.Interaction, user: discord.User) -> None:
        if await self._gate(interaction, "moderate_members") is None:
            return
        await interaction.response.defer(ephemeral=True)
        gid = interaction.guild_id
        counts = await self.store.user_counts(gid, user.id)  # type: ignore[arg-type]
        warns = await self.store.active_warns(gid, user.id)  # type: ignore[arg-type]
        recent = await self.store.list_cases(gid, user_id=user.id, limit=5)  # type: ignore[arg-type]
        member = interaction.guild.get_member(user.id)
        risk = "🟢 نضيف" if sum(counts.values()) == 0 else ("🟡 متابعة" if warns < 3 and counts.get("ban", 0) == 0 else "🔴 خطر")
        e = discord.Embed(title=f"🪪 {user}", color=0x5865F2)
        e.set_thumbnail(url=user.display_avatar.url)
        e.add_field(name="🆔 المعرّف", value=f"`{user.id}`")
        e.add_field(name="📅 إنشاء الحساب", value=f"{ts(user.created_at, 'D')}\n{ts(user.created_at)}")
        e.add_field(name="📥 دخول السيرفر", value=(f"{ts(member.joined_at, 'D')}\n{ts(member.joined_at)}"
                                                 if member and member.joined_at else "مش في السيرفر"))
        e.add_field(name="🚦 المؤشر", value=risk)
        e.add_field(name="⚠️ تحذيرات نشطة", value=str(warns))
        e.add_field(name="📊 الإجراءات", value=" • ".join(
            f"{ACTIONS.get(k, ('📌',))[0]} {ACTIONS.get(k, ('', k))[1]}: {n}" for k, n in counts.items()) or "—",
                    inline=False)
        if recent:
            e.add_field(name="🕒 آخر الحالات", value="\n".join(
                f"**#{c['case_id']}** {ACTIONS.get(c['action'], ('📌',))[0]} {short(c['reason'], 60)} • {ts(c['created_at'])}"
                for c in recent), inline=False)
        await interaction.followup.send(embed=e, ephemeral=True)

    @mod.command(name="stats", description="📈 إحصائيات الإدارة في السيرفر")
    async def stats_cmd(self, interaction: discord.Interaction) -> None:
        if await self._gate(interaction, "moderate_members") is None:
            return
        gid, now = interaction.guild_id, int(time.time())
        week = await self.store.action_counts(gid, now - 7 * 86400)  # type: ignore[arg-type]
        month = await self.store.action_counts(gid, now - 30 * 86400)  # type: ignore[arg-type]
        tops = await self.store.top_mods(gid, now - 30 * 86400)  # type: ignore[arg-type]

        def fmt(d: dict[str, int]) -> str:
            return "\n".join(f"{ACTIONS[k][0]} {ACTIONS[k][1]}: **{n}**" for k, n in d.items() if k in ACTIONS) or "—"

        e = discord.Embed(title="📈 إحصائيات الإدارة", color=0x5865F2)
        e.add_field(name="آخر 7 أيام", value=fmt(week))
        e.add_field(name="آخر 30 يوم", value=fmt(month))
        e.add_field(name="🏅 أنشط المشرفين (30 يوم)", value="\n".join(
            f"{i}. <@{m}> — **{n}**" for i, (m, n) in enumerate(tops, 1)) or "—", inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ───── إدارة القنوات ─────
    @mod.command(name="purge", description="🧹 مسح رسائل من القناة (بيفحص آخر N رسالة)")
    @app_commands.describe(amount="عدد الرسائل اللي هتتفحص (1-500)", user="امسح رسايل عضو معين بس",
                           contains="امسح الرسايل اللي فيها النص ده", kind="نوع الرسايل")
    @app_commands.choices(kind=[app_commands.Choice(name=n, value=v) for n, v in (
        ("بوتات فقط", "bots"), ("بشر فقط", "humans"), ("فيها روابط", "links"), ("فيها مرفقات", "files"))])
    async def purge_cmd(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 500],
                        user: Optional[discord.Member] = None, contains: Optional[str] = None,
                        kind: Optional[app_commands.Choice[str]] = None) -> None:
        st = await self._gate(interaction, "manage_messages")
        if st is None:
            return
        channel = interaction.channel
        if not hasattr(channel, "purge"):
            return await self._error(interaction, "مينفعش أمسح في القناة دي.")
        await interaction.response.defer(ephemeral=True)
        needle = contains.lower() if contains else None
        k = kind.value if kind else None

        def check(m: discord.Message) -> bool:
            if m.pinned:
                return False
            if user and m.author.id != user.id:
                return False
            if needle and needle not in (m.content or "").lower():
                return False
            if k == "bots" and not m.author.bot:
                return False
            if k == "humans" and m.author.bot:
                return False
            if k == "links" and "http" not in (m.content or "").lower():
                return False
            if k == "files" and not m.attachments:
                return False
            return True

        try:
            deleted = await channel.purge(limit=amount, check=check)  # type: ignore[union-attr]
        except discord.Forbidden:
            return await self._error(interaction, "البوت محتاج صلاحية «إدارة الرسائل» في القناة دي.")
        except discord.HTTPException as exc:
            return await self._error(interaction, f"ديسكورد رفض الطلب: {exc.text or exc.status}")
        await interaction.followup.send(embed=ok_embed(f"اتمسح **{len(deleted)}** رسالة."), ephemeral=True)
        e = discord.Embed(title="🧹 مسح رسائل", color=0x7F8C8D, description=(
            f"**المشرف:** {interaction.user.mention}\n**القناة:** {getattr(channel, 'mention', '؟')}\n"
            f"**اتمسح:** {len(deleted)} (من آخر {amount})"
            + (f"\n**العضو:** {user.mention}" if user else "") + (f"\n**نص:** `{short(contains, 50)}`" if contains else "")))
        await self.log(interaction.guild, e, st)

    @mod.command(name="slowmode", description="🐢 تحديد البطء في القناة (0 = إيقاف)")
    @app_commands.describe(seconds="الثواني بين كل رسالة (0-21600)", channel="القناة (الافتراضي الحالية)")
    async def slowmode_cmd(self, interaction: discord.Interaction, seconds: app_commands.Range[int, 0, 21600],
                           channel: Optional[discord.TextChannel] = None) -> None:
        st = await self._gate(interaction, "manage_channels")
        if st is None:
            return
        channel = channel or interaction.channel  # type: ignore[assignment]
        if not isinstance(channel, discord.TextChannel):
            return await self._error(interaction, "اختار قناة كتابية.")
        try:
            await channel.edit(slowmode_delay=seconds, reason=f"[{interaction.user}] slowmode")
        except discord.HTTPException:
            return await self._error(interaction, "معرفتش أغيّر البطء (صلاحيات البوت؟).")
        await interaction.response.send_message(embed=ok_embed(
            f"البطء في {channel.mention}: **{fmt_duration(seconds) if seconds else 'متوقف'}**"))
        await self.log(interaction.guild, discord.Embed(
            description=f"🐢 {interaction.user.mention} ضبط البطء في {channel.mention} على {seconds}ث", color=0x7F8C8D), st)

    @staticmethod
    async def _set_lock(channel: discord.TextChannel, locked: bool, reason: str) -> None:
        role = channel.guild.default_role
        ow = channel.overwrites_for(role)
        ow.send_messages = False if locked else None
        ow.send_messages_in_threads = False if locked else None
        ow.add_reactions = False if locked else None
        await channel.set_permissions(role, overwrite=ow, reason=reason[:512])
        # رتب/أعضاء ليهم «إرسال = مسموح» في الروم بيتخطّوا قفل @everyone: بنمنعهم ونفتكرهم عشان نرجّعهم وقت الفتح
        try:
            saved = json.loads(_LOCK_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        key = str(channel.id)
        ids = set(saved.get(key, []))
        for target, over in channel.overwrites.items():
            if target == role:
                continue
            if locked:
                if over.send_messages is not True:
                    continue
                perms = target.permissions if isinstance(target, discord.Role) else target.guild_permissions
                if (perms.administrator or perms.manage_channels or perms.manage_messages or perms.moderate_members
                        or getattr(target, "managed", False) or getattr(target, "bot", False)):
                    continue   # الإدارة والبوتات يفضلوا يكتبوا
                over.send_messages = False
            elif target.id in ids:
                over.send_messages = True
            else:
                continue
            try:
                await channel.set_permissions(target, overwrite=over, reason=reason[:512])
            except discord.HTTPException:
                log.warning("lock: could not edit overwrite for %s in %s", target.id, channel.id)
                continue
            if locked:
                ids.add(target.id)
            else:
                ids.discard(target.id)
        if ids:
            saved[key] = sorted(ids)
        else:
            saved.pop(key, None)
        _LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        _LOCK_FILE.write_text(json.dumps(saved), encoding="utf-8")

    async def _lock_cmd(self, interaction: discord.Interaction, channel: Optional[discord.TextChannel],
                        reason: str, locked: bool) -> None:
        st = await self._gate(interaction, "manage_channels")
        if st is None:
            return
        channel = channel or interaction.channel  # type: ignore[assignment]
        if not isinstance(channel, discord.TextChannel):
            return await self._error(interaction, "اختار قناة كتابية.")
        try:
            await self._set_lock(channel, locked, f"[{interaction.user}] {reason}")
        except discord.Forbidden:
            return await self._error(interaction, "البوت محتاج صلاحية «إدارة الرتب/القنوات» هنا.")
        verb = "🔒 اتقفلت" if locked else "🔓 اتفتحت"
        await interaction.response.send_message(embed=discord.Embed(
            description=f"{verb} {channel.mention}\n**السبب:** {reason}", color=0x7F8C8D))
        await self.log(interaction.guild, discord.Embed(
            description=f"{verb} {channel.mention} بواسطة {interaction.user.mention} — {reason}", color=0x7F8C8D), st)

    @mod.command(name="lock", description="🔒 قفل قناة (الأعضاء مايقدروش يكتبوا)")
    @app_commands.describe(channel="القناة (الافتراضي الحالية)", reason="السبب")
    async def lock_cmd(self, interaction: discord.Interaction, channel: Optional[discord.TextChannel] = None,
                       reason: _REASON = "بدون سبب") -> None:
        await self._lock_cmd(interaction, channel, reason, True)

    @mod.command(name="unlock", description="🔓 فتح قناة مقفولة")
    @app_commands.describe(channel="القناة (الافتراضي الحالية)", reason="السبب")
    async def unlock_cmd(self, interaction: discord.Interaction, channel: Optional[discord.TextChannel] = None,
                         reason: _REASON = "بدون سبب") -> None:
        await self._lock_cmd(interaction, channel, reason, False)

    async def lockdown(self, guild: discord.Guild, locked: bool, reason: str) -> int:
        """قفل/فتح كل الشاتات العامة. بنفتح بس اللي إحنا قفلناه."""
        st = await self.store.settings(guild.id)
        ids = set(st["lockdown"]["channels"])
        count = 0
        if locked:
            for ch in guild.text_channels:
                if not ch.permissions_for(guild.default_role).view_channel:
                    continue
                if ch.overwrites_for(guild.default_role).send_messages is False:
                    continue
                try:
                    await self._set_lock(ch, True, reason)
                except (discord.Forbidden, discord.HTTPException):
                    continue
                ids.add(ch.id)
                count += 1
                await asyncio.sleep(0.4)
        else:
            for cid in list(ids):
                ch = guild.get_channel(cid)
                if isinstance(ch, discord.TextChannel):
                    try:
                        await self._set_lock(ch, False, reason)
                        count += 1
                    except (discord.Forbidden, discord.HTTPException):
                        pass
                    await asyncio.sleep(0.4)
                ids.discard(cid)
        st["lockdown"]["active"] = locked
        st["lockdown"]["channels"] = sorted(ids)
        await self.store.save_settings(guild.id, st)
        return count

    @mod.command(name="lockdown", description="🚨 قفل (أو فتح) كل شاتات السيرفر العامة مرة واحدة")
    @app_commands.describe(mode="قفل أو فتح", reason="السبب")
    @app_commands.choices(mode=[app_commands.Choice(name="🔒 قفل الكل", value="start"),
                                app_commands.Choice(name="🔓 فتح الكل", value="end")])
    async def lockdown_cmd(self, interaction: discord.Interaction, mode: app_commands.Choice[str],
                           reason: _REASON = "طوارئ") -> None:
        st = await self._gate(interaction, "manage_guild", mod_role=False)
        if st is None:
            return
        await interaction.response.defer()
        locked = mode.value == "start"
        n = await self.lockdown(interaction.guild, locked, f"[{interaction.user}] {reason}")
        e = discord.Embed(color=0xC0392B if locked else 0x2ECC71, title="🚨 قفل شامل" if locked else "🔓 فتح شامل",
                          description=f"**عدد الشاتات:** {n}\n**السبب:** {reason}\n**بواسطة:** {interaction.user.mention}")
        await interaction.followup.send(embed=e)
        await self.log(interaction.guild, e, st)

    # ───── انتهاء المدد (حظر مؤقت / تحذيرات بتنتهي) ─────
    @tasks.loop(seconds=30)
    async def expire_loop(self) -> None:
        if not getattr(self.bot, "powered", True):
            return
        for case in await self.store.due(int(time.time())):
            guild = self.bot.get_guild(case["guild_id"])
            if case["action"] == "tempban" and guild is not None:
                try:
                    await guild.unban(discord.Object(id=case["user_id"]),
                                      reason=f"انتهاء الحظر المؤقت (حالة #{case['case_id']})")
                except discord.NotFound:
                    pass
                except discord.Forbidden:
                    log.warning("Can't auto-unban %s in guild %s (missing permission)", case["user_id"], guild.id)
                except discord.HTTPException:
                    log.exception("Auto-unban failed, will retry")
                    continue
                await self.store.update_case(case["guild_id"], case["case_id"], active=False)
                new = await self.store.add_case(guild.id, case["user_id"], self.bot.user.id, "unban",  # type: ignore[union-attr]
                                                f"انتهاء الحظر المؤقت (حالة #{case['case_id']})",
                                                extra=case.get("extra") or {})
                await self.log(guild, case_embed(new))
            else:
                await self.store.update_case(case["guild_id"], case["case_id"], active=False)

    @expire_loop.before_loop
    async def _before_expire(self) -> None:
        await self.bot.wait_until_ready()

    # ───── تسجيل الحظر اليدوي (من خارج البوت) ─────
    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User) -> None:
        if time.monotonic() - self._silent.get((guild.id, user.id), -100.0) < 30:
            return
        await asyncio.sleep(1.5)
        moderator, reason = None, None
        try:
            async for entry in guild.audit_logs(limit=6, action=discord.AuditLogAction.ban):
                if entry.target is not None and entry.target.id == user.id:
                    moderator, reason = entry.user, entry.reason
                    break
        except (discord.Forbidden, discord.HTTPException):
            return
        if moderator is None or moderator.id == self.bot.user.id:  # type: ignore[union-attr]
            return
        st = await self.store.settings(guild.id)
        case = await self.store.add_case(guild.id, user.id, moderator.id, "ban", reason or "حظر يدوي (بدون سبب)",
                                         extra={"name": str(user), "external": True})
        await self.log(guild, case_embed(case), st)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Moderation(bot))

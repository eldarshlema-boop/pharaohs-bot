"""حالة البوت يغيّرها الأونر: /botstatus  (متصل / نائم / غير متصل / الافتراضي)

  متصل      = أخضر (online)
  نائم      = القمر الأصفر (idle)
  غير متصل  = رمادي «أوفلاين» (invisible): البوت لسه شغال وبيرد على الأوامر عادي، بس شكله أوفلاين
  الافتراضي = يرجع لقيمة BOT_STATUS في الإعدادات
الاختيار بيتحفظ في الداتابيز ومش بيتمسح بعد إعادة التشغيل، ونص/نشاط البوت (اللي بيتبدّل) بيفضل زي ما هو.
الأمر لأونر البوت بس (BOT_OWNER_IDS).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.logsetup import log
from pharaohs.utils.permissions import is_power_admin

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

_FLAG_PREFIX = "bot_presence:"
_STATUS_BY_KEY = {
    "online": discord.Status.online,
    "idle": discord.Status.idle,
    "invisible": discord.Status.invisible,
}
_LABEL = {"online": "🟢 متصل", "idle": "🌙 نائم", "invisible": "⚫ غير متصل (أوفلاين)", "default": "↩️ الافتراضي"}


class BotPresence(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db

    async def cog_load(self) -> None:
        rows = await self.db.fetchall("SELECT name FROM meta_flags WHERE name LIKE ?", (_FLAG_PREFIX + "%",))
        key = next((r["name"][len(_FLAG_PREFIX):] for r in rows if r["name"][len(_FLAG_PREFIX):] in _STATUS_BY_KEY), None)
        self.bot.status_override = _STATUS_BY_KEY.get(key) if key else None  # type: ignore[attr-defined]

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        await self._apply()

    async def _apply(self) -> None:
        """يطبّق الحالة المختارة فورًا (من غير ما يلمس النشاط الحالي). لو البوت متوقف (^sp) مبنغيّرش حاجة."""
        override = getattr(self.bot, "status_override", None)
        if override is None or not self.bot.powered:
            return
        try:
            await self.bot.change_presence(status=override, activity=self.bot.activity)
        except Exception:
            log.exception("Failed to apply bot presence override")

    async def set_key(self, key: str, *, who: str = "dashboard") -> None:
        """بيحفظ حالة البوت (online/idle/invisible/default) ويطبّقها فورًا لو البوت شغّال. بيستخدمه الأمر ولوحة التحكم."""
        if key != "default" and key not in _STATUS_BY_KEY:
            raise ValueError(f"unknown status: {key}")
        await self.db.execute("DELETE FROM meta_flags WHERE name LIKE ?", (_FLAG_PREFIX + "%",))
        if key == "default":
            self.bot.status_override = None  # type: ignore[attr-defined]
        else:
            self.bot.status_override = _STATUS_BY_KEY[key]  # type: ignore[attr-defined]
            await self.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES (?)", (_FLAG_PREFIX + key,))
        log.info("Bot presence set to %s by %s", key, who)
        if self.bot.powered:
            if key == "default":
                rot = self.bot.get_cog("StatusRotator")
                if rot is not None:
                    await rot.rotate()  # type: ignore[attr-defined]
            else:
                await self._apply()

    async def clear_override(self) -> None:
        """بيمسح اختيار /botstatus المحفوظ من غير ما يغيّر الحالة الحالية (بتستخدمه الحالات المخصّصة من اللوحة)."""
        if getattr(self.bot, "status_override", None) is None:
            return
        await self.db.execute("DELETE FROM meta_flags WHERE name LIKE ?", (_FLAG_PREFIX + "%",))
        self.bot.status_override = None  # type: ignore[attr-defined]

    def current_key(self) -> str:
        ov = getattr(self.bot, "status_override", None)
        return next((k for k, v in _STATUS_BY_KEY.items() if v == ov), "default")

    @app_commands.command(name="botstatus", description="غيّر حالة البوت: متصل / نائم / غير متصل (للأونر بس)")
    @app_commands.describe(status="الحالة")
    @app_commands.choices(status=[
        app_commands.Choice(name="🟢 متصل", value="online"),
        app_commands.Choice(name="🌙 نائم", value="idle"),
        app_commands.Choice(name="⚫ غير متصل (أوفلاين)", value="invisible"),
        app_commands.Choice(name="↩️ الافتراضي", value="default"),
    ])
    async def botstatus(self, interaction: discord.Interaction, status: app_commands.Choice[str]) -> None:
        if not is_power_admin(interaction.user):
            return await interaction.response.send_message("FUCK U BITCH", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        key = status.value
        try:
            await self.set_key(key, who=f"{interaction.user} ({interaction.user.id})")
        except Exception:
            log.exception("botstatus failed")
            return await interaction.followup.send("حصل خطأ وأنا بغيّر الحالة.", ephemeral=True)
        if not self.bot.powered:
            return await interaction.followup.send(
                f"اتحفظت الحالة: **{_LABEL[key]}**. البوت متوقف دلوقتي، فهتتطبّق لما تشغّله تاني.", ephemeral=True)
        extra = "\nالبوت لسه شغال وبيرد على الأوامر عادي، بس شكله أوفلاين." if key == "invisible" else ""
        await interaction.followup.send(f"✅ حالة البوت دلوقتي: **{_LABEL[key]}**{extra}", ephemeral=True)

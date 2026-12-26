"""تدوير حالة البوت."""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord.ext import commands, tasks

from pharaohs.config.core import BOT_STATUS, STATUSES, STATUS_INTERVAL_MINUTES
from pharaohs.logsetup import log

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ حالة البوت ═════════════════════════════
class StatusRotator(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.index = 0
        self.rotate.change_interval(minutes=max(1, STATUS_INTERVAL_MINUTES))
        self.rotate.start()

    def cog_unload(self) -> None:
        self.rotate.cancel()

    @staticmethod
    def _build(kind: str, text: str) -> discord.BaseActivity:
        if kind == "custom":
            return discord.CustomActivity(name=text)
        if kind == "playing":
            return discord.Game(name=text)
        types = {
            "watching": discord.ActivityType.watching,
            "listening": discord.ActivityType.listening,
            "competing": discord.ActivityType.competing,
        }
        return discord.Activity(type=types.get(kind, discord.ActivityType.watching), name=text)

    @tasks.loop(minutes=2)
    async def rotate(self) -> None:
        if not self.bot.powered:   # البوت متوقف: الحالة بتفضل «متوقف»
            return
        custom_active = getattr(self.bot, "custom_status_active", None)   # بتحطها لوحة التحكم: True لو حالة مخصّصة شغّالة
        if custom_active is not None and custom_active():
            return   # الحالة المخصّصة من اللوحة هي اللي ثابتة (أو بتدوّر لوحدها)، فمنكتبش فوقها
        kind, text = STATUSES[self.index % len(STATUSES)]
        self.index += 1
        text = text.format(
            members=f"{sum(g.member_count or 0 for g in self.bot.guilds):,}",
            servers=len(self.bot.guilds),
        )
        status = getattr(self.bot, "status_override", None) or {   # status_override: اختيار الأونر من /botstatus
            "online": discord.Status.online,
            "idle": discord.Status.idle,
            "dnd": discord.Status.dnd,
        }.get(BOT_STATUS, discord.Status.online)
        try:
            await self.bot.change_presence(status=status, activity=self._build(kind, text))
            log.info("Status changed to: %s | %s", kind, text)
        except (ConnectionResetError, discord.ConnectionClosed):
            # الاتصال بديسكورد قفل لحظيًا (إعادة اتصال): الدورة اللي جاية هتظبط الحالة لوحدها، مفيش داعي لتريس كامل
            log.warning("Status update skipped: gateway connection is reconnecting")
        except Exception:
            log.exception("Failed to change status")

    @rotate.before_loop
    async def _before_rotate(self) -> None:
        await self.bot.wait_until_ready()

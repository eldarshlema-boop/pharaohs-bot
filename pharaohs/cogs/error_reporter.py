"""تنبيه الأونر بأي خطأ ERROR (في روم خاصة أو على الخاص).

الـ handler في logsetup.py بيحط كل سجل بمستوى ERROR في طابور، والكوج ده بيفضّيه:
- نفس الخطأ (نفس الملف/الدالة/النوع) ميتبعتش تاني قبل ERROR_DEDUP_SECONDS، وبيتعدّ كام مرة اتكرر.
- أقصى ERROR_MAX_PER_MINUTE تنبيه في الدقيقة، والزيادة بتتلخّص في رسالة واحدة.
- كل الأخطاء بتتسجّل في ملف اللوج برضه، حتى لو التنبيه اتأجّل أو اتجمّع.
"""
from __future__ import annotations

import asyncio
import collections
import logging
import time
from typing import TYPE_CHECKING, Any

import discord
from discord.ext import commands, tasks

from pharaohs.config.core import BOT_OWNER_IDS
from pharaohs.config.ops import (
    ERROR_CHANNEL_ID,
    ERROR_DEDUP_SECONDS,
    ERROR_MAX_PER_MINUTE,
    ERROR_QUEUE_SIZE,
    ERROR_TB_CHARS,
    LOG_DIR,
    LOG_FILE_NAME,
)
from pharaohs.logsetup import AlertItem, alerts, log

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

_alert_log = logging.getLogger("pharaohs.alerts")   # مستوى WARNING: مبيتبعتش لروم الأونر (عشان منلفّش في دايرة)


class ErrorReporter(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.queue: asyncio.Queue[AlertItem] = asyncio.Queue(maxsize=ERROR_QUEUE_SIZE)
        self._task: asyncio.Task | None = None
        self._recent: dict[tuple[str, str, str], list[float | int]] = {}   # key -> [آخر إرسال, عدد المكرر]
        self._sent: collections.deque[float] = collections.deque()          # أوقات آخر التنبيهات (للحد في الدقيقة)
        self._overflow = 0                                                  # أخطاء اتسجلت من غير تنبيه بسبب الحد

    async def cog_load(self) -> None:
        alerts.attach(asyncio.get_running_loop(), self.queue)
        self._task = asyncio.create_task(self._run(), name="error-reporter")
        if ERROR_CHANNEL_ID is None:
            log.warning("ERROR_CHANNEL_ID مش متحدد: تنبيهات الأخطاء هتتبعت على الخاص لأونر البوت")

    async def cog_unload(self) -> None:
        alerts.detach()
        if self._task:
            self._task.cancel()

    # ───── الحلقة الرئيسية ─────
    async def _run(self) -> None:
        await self.bot.wait_until_ready()
        while True:
            item = await self.queue.get()
            try:
                await self._handle(item)
            except asyncio.CancelledError:
                raise
            except Exception as exc:   # التنبيه نفسه مينفعش يوقع البوت
                _alert_log.warning("Couldn't deliver an error alert: %r", exc)

    async def _handle(self, item: AlertItem) -> None:
        now = time.monotonic()
        key = (item.logger, item.where, item.exc_type)
        entry = self._recent.get(key)
        if entry is not None and now - entry[0] < ERROR_DEDUP_SECONDS:
            entry[1] += 1
            return
        repeats = int(entry[1]) if entry else 0

        while self._sent and now - self._sent[0] > 60:
            self._sent.popleft()
        if len(self._sent) >= ERROR_MAX_PER_MINUTE:
            self._overflow += 1
            return

        if self._overflow:
            await self._deliver(
                f"⚠️ **{self._overflow}** خطأ تاني اتسجّل من غير تنبيه (كتير في دقيقة). "
                f"شوف `{LOG_DIR / LOG_FILE_NAME}`."
            )
            self._overflow = 0
            self._sent.append(now)
            if len(self._sent) >= ERROR_MAX_PER_MINUTE:
                return

        self._recent[key] = [now, 0]
        if len(self._recent) > 500:   # تنضيف: نسيب الأحدث بس
            for old in sorted(self._recent, key=lambda k: self._recent[k][0])[:250]:
                del self._recent[old]
        self._sent.append(now)
        await self._deliver(self._format(item, repeats))

    # ───── الصياغة والإرسال ─────
    @staticmethod
    def _format(item: AlertItem, repeats: int) -> str:
        head = f"🛑 **{item.level}** • `{item.logger}` • <t:{int(item.ts)}:T>\n📍 `{item.where}`"
        if repeats:
            head += f" • اتكرر **{repeats}** مرة قبل كده"
        body = item.message.strip()[:300]
        text = f"{head}\n{body}" if body else head
        if item.traceback:
            budget = min(ERROR_TB_CHARS, 1990 - len(text) - 16)
            if budget > 80:
                tb = item.traceback.strip().replace("```", "'''")
                if len(tb) > budget:
                    tb = "…" + tb[-budget:]
                text += f"\n```py\n{tb}\n```"
        return text[:2000]

    async def _deliver(self, text: str) -> None:
        none = discord.AllowedMentions.none()
        if ERROR_CHANNEL_ID:
            try:
                channel: Any = self.bot.get_channel(ERROR_CHANNEL_ID) or await self.bot.fetch_channel(ERROR_CHANNEL_ID)
                await channel.send(text, allowed_mentions=none)
                return
            except discord.HTTPException as exc:
                _alert_log.warning("Couldn't post to ERROR_CHANNEL_ID=%s (%r); falling back to DM", ERROR_CHANNEL_ID, exc)
        for owner_id in BOT_OWNER_IDS:   # مفيش روم (أو فشلت): الخاص لأول أونر يستقبل
            try:
                user = self.bot.get_user(owner_id) or await self.bot.fetch_user(owner_id)
                await user.send(text, allowed_mentions=none)
                return
            except discord.HTTPException:
                continue
        _alert_log.warning("No owner could receive the error alert")


def attach_loop_error_handlers(bot: "PharaohsBot") -> None:
    """مهام الخلفية (tasks.loop) لما بتقع بتطبع في stderr وتقف من غير لوج. هنا بنخليها تسجّل ERROR
    (يوصل لملف اللوج ولروم الأونر). السلوك نفسه مبيتغيّرش: المهمة اللي وقعت بتفضل واقفة."""

    def make(name: str):
        async def on_error(*args: Any) -> None:
            log.error("Background task %s crashed and stopped", name, exc_info=args[-1])
        return on_error

    for cog in bot.cogs.values():
        for klass in type(cog).__mro__:
            for attr, value in vars(klass).items():
                if isinstance(value, tasks.Loop):
                    getattr(cog, attr).error(make(f"{type(cog).__name__}.{attr}"))

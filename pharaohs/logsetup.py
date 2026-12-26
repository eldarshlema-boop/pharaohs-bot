"""إعداد اللوج: كونسول + ملف دوّار + تنبيه أخطاء ERROR لأونر البوت.

- `log` هو اللوجر الرئيسي (اسمه "pharaohs") وكل الملفات بتستخدمه.
- `setup_logging()` بتتنادى مرة واحدة في بداية التشغيل (من main.py).
- `alerts` هو الـ handler اللي بيلقط أي ERROR (من البوت أو من discord.py) ويحطه في طابور؛
  الكوج `ErrorReporter` (cogs/error_reporter.py) هو اللي بيفضّي الطابور ويبعت لروم الأونر.
"""
from __future__ import annotations

import asyncio
import logging
import time
import traceback
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler

from pharaohs.config.ops import LOG_BACKUPS, LOG_DIR, LOG_FILE_NAME, LOG_MAX_BYTES

log = logging.getLogger("pharaohs")

_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
# لوجرز مبنبعتش أخطاءها لروم الأونر (عشان لو الإرسال نفسه فشل ما ندخلش في دايرة)
_ALERT_IGNORED_PREFIXES = ("discord.http", "discord.gateway", "pharaohs.alerts")


@dataclass
class AlertItem:
    """خطأ واحد مستني يتبعت لروم الأونر."""
    logger: str
    level: str
    message: str
    where: str        # الملف:الدالة:السطر
    exc_type: str
    traceback: str
    ts: float


class OwnerAlertHandler(logging.Handler):
    """بيحوّل أي سجل بمستوى ERROR أو أعلى لطابور asyncio (آمن مع الـ threads)."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[AlertItem] | None = None
        self.dropped = 0

    def attach(self, loop: asyncio.AbstractEventLoop, queue: "asyncio.Queue[AlertItem]") -> None:
        self._loop, self._queue = loop, queue

    def detach(self) -> None:
        self._loop = self._queue = None

    def emit(self, record: logging.LogRecord) -> None:
        if self._loop is None or self._queue is None:
            return
        if record.name.startswith(_ALERT_IGNORED_PREFIXES):
            return
        try:
            tb = ""
            exc_type = ""
            if record.exc_info and record.exc_info[0] is not None:
                exc_type = record.exc_info[0].__name__
                tb = "".join(traceback.format_exception(*record.exc_info))
            item = AlertItem(
                logger=record.name,
                level=record.levelname,
                message=record.getMessage(),
                where=f"{record.module}.{record.funcName}:{record.lineno}",
                exc_type=exc_type,
                traceback=tb,
                ts=record.created or time.time(),
            )
            self._loop.call_soon_threadsafe(self._put, item)
        except Exception:   # اللوج مينفعش يكسر البرنامج
            self.handleError(record)

    def _put(self, item: AlertItem) -> None:
        if self._queue is None:
            return
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            self.dropped += 1


alerts = OwnerAlertHandler()


def setup_logging() -> None:
    """بتشغّل اللوج: كونسول + ملف logs/pharaohs.log (بيتلف لما يكبر) + handler الأونر."""
    root = logging.getLogger()
    if getattr(root, "_pharaohs_ready", False):
        return
    root.setLevel(logging.INFO)
    fmt = logging.Formatter(_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            LOG_DIR / LOG_FILE_NAME, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except OSError as exc:   # مثلًا الاستضافة read-only: نكمّل بالكونسول بس
        log.warning("Couldn't open the log file in %s (%s); logging to console only", LOG_DIR, exc)

    root.addHandler(alerts)
    root._pharaohs_ready = True   # type: ignore[attr-defined]

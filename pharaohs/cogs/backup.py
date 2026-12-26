"""النسخ الاحتياطي اليومي للداتابيز + صيانة سجل الفلوس.

- كل يوم الساعة BACKUP_HOUR (بتوقيت القاهرة) بيعمل نسخة سليمة من الداتابيز (VACUUM INTO) في BACKUP_DIR.
- بيحتفظ بآخر BACKUP_KEEP نسخة بس، وبيبعت آخر نسخة (مضغوطة) لأونر البوت على الخاص.
- لو البوت اشتغل وآخر نسخة أقدم من BACKUP_MAX_AGE_HOURS، بيعمل نسخة فورًا.
- بيمسح حركات سجل الفلوس الأقدم من LEDGER_KEEP_DAYS.
- /admin backup (للأونر) بيعمل نسخة دلوقتي.

النسخة بتتعمل بـ sqlite3 العادي في thread منفصل، فمبتوقّفش البوت ومبتقفلش الاتصال الأساسي.
"""
from __future__ import annotations

import asyncio
import gzip
import io
import os
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime
from datetime import time as dtime
from pathlib import Path
from typing import TYPE_CHECKING

import discord
from discord.ext import commands, tasks

from pharaohs.config.core import BOT_OWNER_IDS, TZ
from pharaohs.config.ops import (
    BACKUP_DIR,
    BACKUP_ENABLED,
    BACKUP_HOUR,
    BACKUP_KEEP,
    BACKUP_MAX_AGE_HOURS,
    BACKUP_MAX_DISCORD_BYTES,
    BACKUP_SEND_TO_ALL_OWNERS,
    BACKUP_SEND_TO_OWNER,
    LEDGER_KEEP_DAYS,
)
from pharaohs.db.ledger import prune_ledger
from pharaohs.logsetup import log

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

BACKUP_PREFIX = "pharaohs-"
BACKUP_SUFFIX = ".db"


@dataclass
class BackupResult:
    path: Path
    size: int
    pruned: int = 0                                   # كام نسخة قديمة اتمسحت
    sent_to: list[int] = field(default_factory=list)  # أيديهات الأونرز اللي النسخة وصلتلهم
    note: str = ""                                    # ملاحظة (مثلًا: النسخة كبيرة ومتبعتتش)


def list_backups(directory: Path = BACKUP_DIR) -> list[Path]:
    """النسخ الموجودة، الأحدث الأول (الاسم فيه التاريخ فالترتيب بالاسم كفاية)."""
    if not directory.is_dir():
        return []
    files = [p for p in directory.iterdir() if p.name.startswith(BACKUP_PREFIX) and p.name.endswith(BACKUP_SUFFIX)]
    return sorted(files, key=lambda p: p.name, reverse=True)


def _vacuum_into(src: str, dest: Path) -> None:
    """(blocking) نسخة متماسكة من الداتابيز في dest، بتتأكد من سلامتها قبل ما تعتمدها."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.unlink(missing_ok=True)
    uri = Path(src).resolve().as_uri() + "?mode=ro"
    last_exc: Exception | None = None
    for attempt in range(3):   # لو الداتابيز مشغولة لحظة (كتابة شغالة) نجرّب تاني
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=30)
            try:
                conn.execute("VACUUM INTO ?", (str(tmp),))
            finally:
                conn.close()
            last_exc = None
            break
        except sqlite3.OperationalError as exc:
            last_exc = exc
            tmp.unlink(missing_ok=True)
            time.sleep(2 * (attempt + 1))
    if last_exc is not None:
        raise last_exc
    check = sqlite3.connect(str(tmp))
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()
    finally:
        check.close()
    if not result or result[0] != "ok":
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"النسخة الاحتياطية فشلت في فحص السلامة: {result}")
    os.replace(tmp, dest)


def _prune_old(directory: Path, keep: int) -> int:
    """(blocking) بيمسح كل النسخ ما عدا آخر `keep` نسخة."""
    removed = 0
    for old in list_backups(directory)[keep:]:
        try:
            old.unlink()
            removed += 1
        except OSError:
            log.warning("Couldn't delete old backup %s", old)
    return removed


def _gzip_bytes(path: Path) -> bytes:
    """(blocking) ملف النسخة مضغوط في الرام."""
    buf = io.BytesIO()
    with open(path, "rb") as src, gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6, mtime=0) as gz:
        while chunk := src.read(1024 * 1024):
            gz.write(chunk)
    return buf.getvalue()


def _human_size(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB" if n >= 1024 * 1024 else f"{n / 1024:.0f} KB"


class Backup(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self._lock = asyncio.Lock()   # نسخة واحدة في المرة

    async def cog_load(self) -> None:
        if BACKUP_ENABLED:
            self.daily_backup.start()

    def cog_unload(self) -> None:
        self.daily_backup.cancel()

    # ───── النسخة نفسها ─────
    async def run_backup(self, *, send: bool = True) -> BackupResult:
        """بيعمل نسخة دلوقتي. لو حصل خطأ بيرميه (المنادي هو اللي يسجّله)."""
        async with self._lock:
            stamp = datetime.now(TZ).strftime("%Y%m%d-%H%M%S")
            dest = BACKUP_DIR / f"{BACKUP_PREFIX}{stamp}{BACKUP_SUFFIX}"
            await asyncio.to_thread(_vacuum_into, self.db.path, dest)
            result = BackupResult(path=dest, size=dest.stat().st_size)
            result.pruned = await asyncio.to_thread(_prune_old, BACKUP_DIR, BACKUP_KEEP)
            log.info("Database backup saved: %s (%s), %d old backup(s) removed", dest.name, _human_size(result.size), result.pruned)
            if send and BACKUP_SEND_TO_OWNER:
                await self._send_to_owner(result)
            return result

    async def _send_to_owner(self, result: BackupResult) -> None:
        data = await asyncio.to_thread(_gzip_bytes, result.path)
        caption = (
            f"🗄️ نسخة احتياطية من الداتابيز • **{_human_size(len(data))}** (مضغوطة)\n"
            f"للاسترجاع: فك الضغط وحط الملف مكان الداتابيز والبوت واقف."
        )
        too_big = len(data) > BACKUP_MAX_DISCORD_BYTES
        if too_big:
            result.note = f"النسخة ({_human_size(len(data))}) أكبر من حد الإرسال، فاتحفظت في الفولدر بس."
            caption = f"🗄️ اتعملت نسخة احتياطية بس حجمها ({_human_size(len(data))}) أكبر من حد ديسكورد.\nلقيها في: `{result.path}`"
        for owner_id in BOT_OWNER_IDS:
            try:
                user = self.bot.get_user(owner_id) or await self.bot.fetch_user(owner_id)
                if too_big:
                    await user.send(caption)
                else:
                    await user.send(caption, file=discord.File(io.BytesIO(data), filename=f"{result.path.name}.gz"))
            except discord.HTTPException:
                log.warning("Couldn't DM the backup to owner %s (الخاص مقفول؟)", owner_id)
                continue
            result.sent_to.append(owner_id)
            if not BACKUP_SEND_TO_ALL_OWNERS:
                break
        if not result.sent_to and not result.note:
            result.note = "مقدرتش أبعت النسخة لأي أونر (الخاص مقفول). موجودة في الفولدر."

    # ───── المهمة اليومية ─────
    @tasks.loop(time=dtime(hour=BACKUP_HOUR, minute=0, tzinfo=TZ))
    async def daily_backup(self) -> None:
        try:
            await self.run_backup(send=True)
        except Exception:
            log.exception("Daily database backup failed")
        try:
            removed = await prune_ledger(self.db, LEDGER_KEEP_DAYS)
            if removed:
                log.info("Ledger maintenance: removed %d old row(s)", removed)
        except Exception:
            log.exception("Ledger maintenance failed")

    @daily_backup.before_loop
    async def _before_daily(self) -> None:
        await self.bot.wait_until_ready()
        try:   # لو آخر نسخة قديمة (أو مفيش) نعمل واحدة فورًا
            latest = next(iter(list_backups()), None)
            age = time.time() - latest.stat().st_mtime if latest else None
            if age is None or age > BACKUP_MAX_AGE_HOURS * 3600:
                await self.run_backup(send=True)
        except Exception:
            log.exception("Startup database backup failed")

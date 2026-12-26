"""طبقة بيانات نظام التذاكر: إعدادات كل سيرفر + أنواع التذاكر + التذاكر نفسها (SQLite عبر Database)."""
from __future__ import annotations

import time
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS ticket_config (
    guild_id INTEGER PRIMARY KEY,
    panel_channel_id INTEGER, panel_message_id INTEGER,
    category_id INTEGER, log_channel_id INTEGER,
    staff_roles TEXT NOT NULL DEFAULT '',
    title TEXT, description TEXT, color INTEGER, thumbnail TEXT, image TEXT, footer TEXT,
    max_open INTEGER NOT NULL DEFAULT 3,
    claim INTEGER NOT NULL DEFAULT 1,
    rating INTEGER NOT NULL DEFAULT 1,
    dm_transcript INTEGER NOT NULL DEFAULT 1,
    close_delay INTEGER NOT NULL DEFAULT 10,
    inactive_hours INTEGER NOT NULL DEFAULT 0,
    auto_images INTEGER NOT NULL DEFAULT 1,
    counter INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ticket_types (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
    label TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', emoji TEXT NOT NULL DEFAULT '',
    roles TEXT NOT NULL DEFAULT '', welcome TEXT NOT NULL DEFAULT '', position INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ticket_types_guild ON ticket_types(guild_id, position);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, number INTEGER NOT NULL,
    channel_id INTEGER, user_id INTEGER NOT NULL, type_id INTEGER, type_label TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open', claimed_by INTEGER,
    created_ts INTEGER NOT NULL, closed_ts INTEGER, closed_by INTEGER, close_reason TEXT NOT NULL DEFAULT '',
    rating INTEGER, last_activity INTEGER, delete_at INTEGER
);
CREATE INDEX IF NOT EXISTS idx_tickets_channel ON tickets(channel_id);
CREATE INDEX IF NOT EXISTS idx_tickets_user ON tickets(guild_id, user_id, status);
"""

DEFAULTS: dict[str, Any] = {
    "title": "🎫 مركز التذاكر",
    "description": "اختار نوع التذكرة من القايمة تحت، وهنفتحلك روم خاص بينك وبين فريق الدعم 🔒\nرد الفريق بيكون في أقرب وقت.",
    "color": 0x8B5CF6, "thumbnail": "", "image": "", "footer": "",
    "max_open": 3, "claim": 1, "rating": 1, "dm_transcript": 1, "close_delay": 10, "inactive_hours": 0,
}
DEFAULT_TYPES = [
    ("الدعم الفني", "واجهتك مشكلة؟ افتح تذكرة وفريقنا هيساعدك", "🛠️"),
    ("شراكة", "عايز تعمل شراكة مع السيرفر؟ ابعتلنا التفاصيل", "🤝"),
    ("شكوى", "عندك شكوى على عضو أو إداري؟ احكيلنا", "📢"),
]
MAX_TYPES = 25
_CONFIG_COLUMNS = {"panel_channel_id", "panel_message_id", "category_id", "log_channel_id", "staff_roles", "title", "description",
                   "color", "thumbnail", "image", "footer", "max_open", "claim", "rating", "dm_transcript", "close_delay", "inactive_hours", "auto_images"}
_TYPE_COLUMNS = {"label", "description", "emoji", "roles", "welcome", "position"}


def parse_ids(raw: str | None) -> list[int]:
    return [int(x) for x in (raw or "").split(",") if x.strip().isdigit()]


def join_ids(ids: list[int]) -> str:
    return ",".join(str(i) for i in dict.fromkeys(ids))


class TicketStore:
    def __init__(self, db: Any) -> None:
        self.db = db

    async def ensure_schema(self) -> None:
        for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
            await self.db.execute(stmt)
        try:   # تحديث الجداول القديمة (اللي اتعملت قبل الصور التلقائية)
            await self.db.execute("ALTER TABLE ticket_config ADD COLUMN auto_images INTEGER NOT NULL DEFAULT 1")
        except Exception:
            pass   # العمود موجود

    # ───── الإعدادات ─────
    async def config(self, gid: int) -> dict[str, Any]:
        await self.db.execute("INSERT OR IGNORE INTO ticket_config (guild_id) VALUES (?)", (gid,))
        row = await self.db.fetchone("SELECT * FROM ticket_config WHERE guild_id=?", (gid,))
        cfg = dict(row)
        for k in ("title", "description", "color"):   # اللي المستخدم ممسحوش بيرجع للافتراضي
            if cfg.get(k) in (None, ""):
                cfg[k] = DEFAULTS[k]
        for k in ("thumbnail", "image", "footer"):
            cfg[k] = cfg.get(k) or ""
        cfg["staff_role_ids"] = parse_ids(cfg.get("staff_roles"))
        return cfg

    async def set_config(self, gid: int, **fields: Any) -> None:
        bad = set(fields) - _CONFIG_COLUMNS
        if bad:
            raise ValueError(f"unknown config fields: {bad}")
        if not fields:
            return
        await self.db.execute("INSERT OR IGNORE INTO ticket_config (guild_id) VALUES (?)", (gid,))
        cols = ", ".join(f"{k}=?" for k in fields)
        await self.db.execute(f"UPDATE ticket_config SET {cols} WHERE guild_id=?", (*fields.values(), gid))

    async def next_number(self, gid: int) -> int:
        await self.db.execute("INSERT OR IGNORE INTO ticket_config (guild_id) VALUES (?)", (gid,))
        row = await self.db.execute_returning("UPDATE ticket_config SET counter=counter+1 WHERE guild_id=? RETURNING counter", (gid,))
        return int(row["counter"])

    # ───── الأنواع ─────
    async def types(self, gid: int) -> list[dict[str, Any]]:
        rows = await self.db.fetchall("SELECT * FROM ticket_types WHERE guild_id=? ORDER BY position, id", (gid,))
        return [{**dict(r), "role_ids": parse_ids(r["roles"])} for r in rows]

    async def get_type(self, type_id: int) -> dict[str, Any] | None:
        r = await self.db.fetchone("SELECT * FROM ticket_types WHERE id=?", (type_id,))
        return {**dict(r), "role_ids": parse_ids(r["roles"])} if r else None

    async def add_type(self, gid: int, label: str, description: str = "", emoji: str = "", welcome: str = "", roles: list[int] | None = None) -> int:
        count = await self.db.fetchone("SELECT COUNT(*) AS n, COALESCE(MAX(position), -1) AS p FROM ticket_types WHERE guild_id=?", (gid,))
        if count["n"] >= MAX_TYPES:
            raise ValueError("limit")
        row = await self.db.execute_returning(
            "INSERT INTO ticket_types (guild_id, label, description, emoji, welcome, roles, position) VALUES (?,?,?,?,?,?,?) RETURNING id",
            (gid, label, description, emoji, welcome, join_ids(roles or []), count["p"] + 1))
        return int(row["id"])

    async def update_type(self, type_id: int, **fields: Any) -> None:
        bad = set(fields) - _TYPE_COLUMNS
        if bad:
            raise ValueError(f"unknown type fields: {bad}")
        if fields:
            await self.db.execute(f"UPDATE ticket_types SET {', '.join(f'{k}=?' for k in fields)} WHERE id=?", (*fields.values(), type_id))

    async def delete_type(self, type_id: int) -> None:
        await self.db.execute("DELETE FROM ticket_types WHERE id=?", (type_id,))

    async def move_type(self, gid: int, type_id: int, direction: int) -> None:
        """direction: -1 فوق، +1 تحت (بيبدّل الترتيب مع الجار)."""
        rows = await self.types(gid)
        ids = [t["id"] for t in rows]
        if type_id not in ids:
            return
        i = ids.index(type_id)
        j = i + direction
        if not 0 <= j < len(ids):
            return
        ids[i], ids[j] = ids[j], ids[i]
        for pos, tid in enumerate(ids):
            await self.db.execute("UPDATE ticket_types SET position=? WHERE id=?", (pos, tid))

    async def seed_defaults(self, gid: int) -> None:
        if not await self.types(gid):
            for label, desc, emoji in DEFAULT_TYPES:
                await self.add_type(gid, label, desc, emoji)

    # ───── التذاكر ─────
    async def create(self, gid: int, uid: int, type_id: int | None, type_label: str, channel_id: int, number: int) -> int:
        ts = int(time.time())
        row = await self.db.execute_returning(
            "INSERT INTO tickets (guild_id, number, channel_id, user_id, type_id, type_label, created_ts, last_activity) "
            "VALUES (?,?,?,?,?,?,?,?) RETURNING id", (gid, number, channel_id, uid, type_id, type_label, ts, ts))
        return int(row["id"])

    async def by_channel(self, channel_id: int) -> dict[str, Any] | None:
        r = await self.db.fetchone("SELECT * FROM tickets WHERE channel_id=? ORDER BY id DESC LIMIT 1", (channel_id,))
        return dict(r) if r else None

    async def by_id(self, tid: int) -> dict[str, Any] | None:
        r = await self.db.fetchone("SELECT * FROM tickets WHERE id=?", (tid,))
        return dict(r) if r else None

    async def open_count(self, gid: int, uid: int) -> int:
        r = await self.db.fetchone("SELECT COUNT(*) AS n FROM tickets WHERE guild_id=? AND user_id=? AND status='open'", (gid, uid))
        return int(r["n"])

    async def set_claim(self, tid: int, uid: int | None) -> None:
        await self.db.execute("UPDATE tickets SET claimed_by=? WHERE id=?", (uid, tid))

    async def close(self, tid: int, closer: int | None, reason: str, delete_at: int | None) -> None:
        await self.db.execute("UPDATE tickets SET status='closed', closed_ts=?, closed_by=?, close_reason=?, delete_at=? WHERE id=?",
                              (int(time.time()), closer, reason[:500], delete_at, tid))

    async def reopen(self, tid: int) -> None:
        await self.db.execute("UPDATE tickets SET status='open', closed_ts=NULL, closed_by=NULL, close_reason='', delete_at=NULL, last_activity=? WHERE id=?",
                              (int(time.time()), tid))

    async def mark_deleted(self, tid: int) -> None:
        await self.db.execute("UPDATE tickets SET delete_at=NULL, channel_id=NULL WHERE id=?", (tid,))

    async def rate(self, tid: int, stars: int) -> None:
        await self.db.execute("UPDATE tickets SET rating=? WHERE id=?", (stars, tid))

    async def touch(self, tid: int) -> None:
        await self.db.execute("UPDATE tickets SET last_activity=? WHERE id=?", (int(time.time()), tid))

    async def pending_deletions(self) -> list[dict[str, Any]]:
        rows = await self.db.fetchall("SELECT * FROM tickets WHERE status='closed' AND delete_at IS NOT NULL AND channel_id IS NOT NULL")
        return [dict(r) for r in rows]

    async def inactive(self, gid: int, older_than_ts: int) -> list[dict[str, Any]]:
        rows = await self.db.fetchall("SELECT * FROM tickets WHERE guild_id=? AND status='open' AND channel_id IS NOT NULL AND COALESCE(last_activity, created_ts) < ?",
                                      (gid, older_than_ts))
        return [dict(r) for r in rows]

    async def stats(self, gid: int) -> dict[str, Any]:
        tot = await self.db.fetchone("SELECT COUNT(*) AS total, SUM(status='open') AS open, AVG(rating) AS avg, COUNT(rating) AS rated "
                                     "FROM tickets WHERE guild_id=?", (gid,))
        by_type = await self.db.fetchall("SELECT type_label AS label, COUNT(*) AS n FROM tickets WHERE guild_id=? GROUP BY type_label ORDER BY n DESC LIMIT 8", (gid,))
        recent = await self.db.fetchall("SELECT number, user_id, type_label, status, claimed_by, rating, created_ts FROM tickets WHERE guild_id=? ORDER BY id DESC LIMIT 8", (gid,))
        return {"total": tot["total"] or 0, "open": int(tot["open"] or 0), "rated": tot["rated"] or 0,
                "avg_rating": round(tot["avg"], 2) if tot["avg"] else None,
                "by_type": [dict(r) for r in by_type], "recent": [dict(r) for r in recent]}

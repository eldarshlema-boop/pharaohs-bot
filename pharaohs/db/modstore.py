"""طبقة بيانات نظام الإدارة (SQLite مستقل: data/moderation.sqlite3) — من غير ما نلمس قاعدة البوت الأساسية."""
from __future__ import annotations

import asyncio
import copy
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

from pharaohs.config.moderation import DEFAULT_SETTINGS

SCHEMA = """
CREATE TABLE IF NOT EXISTS mod_settings (
    guild_id INTEGER PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mod_cases (
    guild_id   INTEGER NOT NULL,
    case_id    INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    mod_id     INTEGER NOT NULL,
    action     TEXT    NOT NULL,
    reason     TEXT    NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    expires_at INTEGER,
    duration   INTEGER,
    active     INTEGER NOT NULL DEFAULT 1,
    extra      TEXT    NOT NULL DEFAULT '{}',
    PRIMARY KEY (guild_id, case_id)
);
CREATE INDEX IF NOT EXISTS idx_cases_user ON mod_cases (guild_id, user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_cases_exp  ON mod_cases (active, expires_at);
"""

_UPDATABLE = {"reason", "active", "expires_at"}


def deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _case(row: sqlite3.Row | dict) -> dict:
    d = dict(row)
    try:
        d["extra"] = json.loads(d.get("extra") or "{}")
    except ValueError:
        d["extra"] = {}
    d["active"] = bool(d["active"])
    return d


class ModStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._conn: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._settings: dict[int, dict] = {}

    # ───── اتصال ─────
    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        def _open() -> sqlite3.Connection:
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(SCHEMA)
            conn.commit()
            return conn

        self._conn = await asyncio.to_thread(_open)

    async def close(self) -> None:
        if self._conn is not None:
            conn, self._conn = self._conn, None
            await asyncio.to_thread(conn.close)

    async def _run(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        if self._conn is None:
            raise RuntimeError("ModStore is not connected")
        async with self._lock:
            return await asyncio.to_thread(fn, self._conn)

    async def _all(self, sql: str, params: tuple | list = ()) -> list[sqlite3.Row]:
        return await self._run(lambda c: c.execute(sql, params).fetchall())

    async def _one(self, sql: str, params: tuple | list = ()) -> sqlite3.Row | None:
        return await self._run(lambda c: c.execute(sql, params).fetchone())

    async def _write(self, sql: str, params: tuple | list = ()) -> int:
        def run(c: sqlite3.Connection) -> int:
            cur = c.execute(sql, params)
            c.commit()
            return cur.rowcount
        return await self._run(run)

    # ───── إعدادات ─────
    async def settings(self, guild_id: int) -> dict:
        cached = self._settings.get(guild_id)
        if cached is not None:
            return cached
        row = await self._one("SELECT data FROM mod_settings WHERE guild_id=?", (guild_id,))
        try:
            stored = json.loads(row["data"]) if row else {}
        except ValueError:
            stored = {}
        merged = deep_merge(DEFAULT_SETTINGS, stored)
        self._settings[guild_id] = merged
        return merged

    async def save_settings(self, guild_id: int, data: dict) -> None:
        self._settings[guild_id] = data
        await self._write(
            "INSERT INTO mod_settings (guild_id, data) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET data=excluded.data",
            (guild_id, json.dumps(data, ensure_ascii=False)),
        )

    async def reset_settings(self, guild_id: int) -> dict:
        data = copy.deepcopy(DEFAULT_SETTINGS)
        await self.save_settings(guild_id, data)
        return data

    # ───── حالات ─────
    async def add_case(self, guild_id: int, user_id: int, mod_id: int, action: str, reason: str, *,
                       expires_at: int | None = None, duration: int | None = None,
                       extra: dict | None = None) -> dict:
        now = int(time.time())
        extra = extra or {}

        def run(c: sqlite3.Connection) -> int:
            case_id = c.execute("SELECT COALESCE(MAX(case_id), 0) + 1 FROM mod_cases WHERE guild_id=?",
                                (guild_id,)).fetchone()[0]
            c.execute(
                "INSERT INTO mod_cases (guild_id, case_id, user_id, mod_id, action, reason, created_at, "
                "expires_at, duration, active, extra) VALUES (?,?,?,?,?,?,?,?,?,1,?)",
                (guild_id, case_id, user_id, mod_id, action, reason, now, expires_at, duration,
                 json.dumps(extra, ensure_ascii=False)),
            )
            c.commit()
            return case_id

        case_id = await self._run(run)
        return {"guild_id": guild_id, "case_id": case_id, "user_id": user_id, "mod_id": mod_id, "action": action,
                "reason": reason, "created_at": now, "expires_at": expires_at, "duration": duration,
                "active": True, "extra": extra}

    async def get_case(self, guild_id: int, case_id: int) -> dict | None:
        row = await self._one("SELECT * FROM mod_cases WHERE guild_id=? AND case_id=?", (guild_id, case_id))
        return _case(row) if row else None

    @staticmethod
    def _where(guild_id: int, user_id: int | None, action: str | None, active_only: bool) -> tuple[str, list]:
        sql, params = "guild_id=?", [guild_id]
        if user_id is not None:
            sql += " AND user_id=?"
            params.append(user_id)
        if action:
            sql += " AND action=?"
            params.append(action)
        if active_only:
            sql += " AND active=1"
        return sql, params

    async def list_cases(self, guild_id: int, *, user_id: int | None = None, action: str | None = None,
                         active_only: bool = False, limit: int = 10, offset: int = 0) -> list[dict]:
        where, params = self._where(guild_id, user_id, action, active_only)
        rows = await self._all(
            f"SELECT * FROM mod_cases WHERE {where} ORDER BY case_id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset])
        return [_case(r) for r in rows]

    async def count_cases(self, guild_id: int, *, user_id: int | None = None, action: str | None = None,
                          active_only: bool = False) -> int:
        where, params = self._where(guild_id, user_id, action, active_only)
        row = await self._one(f"SELECT COUNT(*) AS n FROM mod_cases WHERE {where}", params)
        return int(row["n"]) if row else 0

    async def update_case(self, guild_id: int, case_id: int, **fields: Any) -> bool:
        fields = {k: v for k, v in fields.items() if k in _UPDATABLE}
        if not fields:
            return False
        if "active" in fields:
            fields["active"] = 1 if fields["active"] else 0
        sets = ", ".join(f"{k}=?" for k in fields)
        n = await self._write(f"UPDATE mod_cases SET {sets} WHERE guild_id=? AND case_id=?",
                              [*fields.values(), guild_id, case_id])
        return n > 0

    async def delete_case(self, guild_id: int, case_id: int) -> bool:
        return await self._write("DELETE FROM mod_cases WHERE guild_id=? AND case_id=?", (guild_id, case_id)) > 0

    async def deactivate_user(self, guild_id: int, user_id: int, actions: tuple[str, ...],
                              except_case: int | None = None) -> None:
        marks = ",".join("?" for _ in actions)
        sql = f"UPDATE mod_cases SET active=0 WHERE guild_id=? AND user_id=? AND active=1 AND action IN ({marks})"
        params: list = [guild_id, user_id, *actions]
        if except_case is not None:
            sql += " AND case_id<>?"
            params.append(except_case)
        await self._write(sql, params)

    async def active_warns(self, guild_id: int, user_id: int) -> int:
        return await self.count_cases(guild_id, user_id=user_id, action="warn", active_only=True)

    async def due(self, now: int) -> list[dict]:
        rows = await self._all(
            "SELECT * FROM mod_cases WHERE active=1 AND expires_at IS NOT NULL AND expires_at<=? "
            "AND action IN ('warn','timeout','tempban') LIMIT 200", (now,))
        return [_case(r) for r in rows]

    # ───── إحصائيات ─────
    async def user_counts(self, guild_id: int, user_id: int) -> dict[str, int]:
        rows = await self._all(
            "SELECT action, COUNT(*) AS n FROM mod_cases WHERE guild_id=? AND user_id=? GROUP BY action",
            (guild_id, user_id))
        return {r["action"]: int(r["n"]) for r in rows}

    async def action_counts(self, guild_id: int, since: int = 0) -> dict[str, int]:
        rows = await self._all(
            "SELECT action, COUNT(*) AS n FROM mod_cases WHERE guild_id=? AND created_at>=? GROUP BY action",
            (guild_id, since))
        return {r["action"]: int(r["n"]) for r in rows}

    async def top_mods(self, guild_id: int, since: int = 0, limit: int = 5) -> list[tuple[int, int]]:
        rows = await self._all(
            "SELECT mod_id, COUNT(*) AS n FROM mod_cases WHERE guild_id=? AND created_at>=? "
            "GROUP BY mod_id ORDER BY n DESC LIMIT ?", (guild_id, since, limit))
        return [(int(r["mod_id"]), int(r["n"])) for r in rows]

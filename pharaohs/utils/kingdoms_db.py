"""طبقة بيانات الممالك: مملكة لكل عضو في كل سيرفر + مباني + جيش + سجل الحروب."""
from __future__ import annotations

import json
import time
from typing import Any

from pharaohs.utils.kingdoms_logic import BUILDINGS, RES, START_LEVELS, START_POP, START_RES, UNITS, NEW_SHIELD

SCHEMA = """
CREATE TABLE IF NOT EXISTS kingdoms (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, owner_id INTEGER NOT NULL,
    name TEXT NOT NULL, code TEXT NOT NULL DEFAULT '', emblem INTEGER NOT NULL DEFAULT 0, color INTEGER NOT NULL DEFAULT 0,
    gold REAL NOT NULL DEFAULT 0, food REAL NOT NULL DEFAULT 0, wood REAL NOT NULL DEFAULT 0,
    stone REAL NOT NULL DEFAULT 0, iron REAL NOT NULL DEFAULT 0, pop REAL NOT NULL DEFAULT 100,
    tax INTEGER NOT NULL DEFAULT 10, prestige INTEGER NOT NULL DEFAULT 100,
    wins INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0, looted INTEGER NOT NULL DEFAULT 0,
    created_ts INTEGER NOT NULL, last_tick REAL NOT NULL, shield_until REAL NOT NULL DEFAULT 0,
    last_attack_ts REAL NOT NULL DEFAULT 0,
    UNIQUE (guild_id, owner_id)
);
CREATE INDEX IF NOT EXISTS idx_kingdoms_guild ON kingdoms(guild_id);
CREATE TABLE IF NOT EXISTS kingdom_buildings (
    kingdom_id INTEGER NOT NULL, key TEXT NOT NULL, level INTEGER NOT NULL DEFAULT 0,
    up_to INTEGER NOT NULL DEFAULT 0, ready_ts REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (kingdom_id, key)
);
CREATE TABLE IF NOT EXISTS kingdom_army (
    kingdom_id INTEGER NOT NULL, unit TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (kingdom_id, unit)
);
CREATE TABLE IF NOT EXISTS kingdom_wars (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL,
    attacker_id INTEGER NOT NULL, defender_id INTEGER NOT NULL, ts INTEGER NOT NULL,
    win INTEGER NOT NULL, a_power INTEGER NOT NULL, d_power INTEGER NOT NULL, loot TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_kwars_pair ON kingdom_wars(attacker_id, defender_id, ts);
CREATE TABLE IF NOT EXISTS kingdom_allies (
    guild_id INTEGER NOT NULL, a_id INTEGER NOT NULL, b_id INTEGER NOT NULL, ts INTEGER NOT NULL,
    PRIMARY KEY (a_id, b_id)
);
"""

_K_COLS = ("name", "emblem", "color", *RES, "pop", "tax", "prestige", "wins", "losses", "looted", "last_tick", "shield_until", "last_attack_ts")


class KingdomStore:
    def __init__(self, db: Any) -> None:
        self.db = db

    async def ensure_schema(self) -> None:
        for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
            await self.db.execute(stmt)
        try:   # قواعد بيانات اتعملت قبل ما الدول الحقيقية تتضاف
            await self.db.execute("ALTER TABLE kingdoms ADD COLUMN code TEXT NOT NULL DEFAULT ''")
        except Exception:
            pass

    # ───── إنشاء / قراءة ─────
    async def id_of(self, gid: int, uid: int) -> int | None:
        r = await self.db.fetchone("SELECT id FROM kingdoms WHERE guild_id=? AND owner_id=?", (gid, uid))
        return int(r["id"]) if r else None

    async def name_taken(self, gid: int, name: str) -> bool:
        return await self.db.fetchone("SELECT 1 FROM kingdoms WHERE guild_id=? AND LOWER(name)=LOWER(?)", (gid, name)) is not None

    async def taken_codes(self, gid: int) -> set[str]:
        rows = await self.db.fetchall("SELECT code FROM kingdoms WHERE guild_id=? AND code<>''", (gid,))
        return {r["code"] for r in rows}

    async def create(self, gid: int, uid: int, name: str, emblem: int, color: int, code: str = "") -> int:
        now = time.time()
        row = await self.db.execute_returning(
            "INSERT INTO kingdoms (guild_id, owner_id, name, code, emblem, color, gold, food, wood, stone, iron, pop, created_ts, last_tick, shield_until) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
            (gid, uid, name, code, emblem, color, *(START_RES[r] for r in RES), START_POP, int(now), now, now + NEW_SHIELD))
        kid = int(row["id"])
        for key in BUILDINGS:
            await self.db.execute("INSERT INTO kingdom_buildings (kingdom_id, key, level) VALUES (?,?,?)", (kid, key, START_LEVELS[key]))
        for u in UNITS:
            await self.db.execute("INSERT INTO kingdom_army (kingdom_id, unit, n) VALUES (?,?,0)", (kid, u))
        return kid

    async def load(self, kid: int) -> dict[str, Any] | None:
        k = await self.db.fetchone("SELECT * FROM kingdoms WHERE id=?", (kid,))
        if not k:
            return None
        return await self._assemble(dict(k))

    async def _assemble(self, k: dict[str, Any]) -> dict[str, Any]:
        bs = await self.db.fetchall("SELECT key, level, up_to, ready_ts FROM kingdom_buildings WHERE kingdom_id=?", (k["id"],))
        ar = await self.db.fetchall("SELECT unit, n FROM kingdom_army WHERE kingdom_id=?", (k["id"],))
        buildings = {key: {"level": 0, "up_to": 0, "ready_ts": 0.0} for key in BUILDINGS}   # لو مبنى جديد اتضاف للعبة بعد إنشاء المملكة
        buildings.update({r["key"]: {"level": r["level"], "up_to": r["up_to"], "ready_ts": r["ready_ts"]} for r in bs if r["key"] in BUILDINGS})
        army = {u: 0 for u in UNITS}
        army.update({r["unit"]: r["n"] for r in ar if r["unit"] in UNITS})
        return {"k": k, "buildings": buildings, "army": army}

    async def all_states(self, gid: int) -> list[dict[str, Any]]:
        rows = await self.db.fetchall("SELECT * FROM kingdoms WHERE guild_id=?", (gid,))
        return [await self._assemble(dict(r)) for r in rows]

    # ───── حفظ ─────
    async def save(self, state: dict[str, Any]) -> None:
        k = state["k"]
        cols = ", ".join(f"{c}=?" for c in _K_COLS)
        await self.db.execute(f"UPDATE kingdoms SET {cols} WHERE id=?", (*(k[c] for c in _K_COLS), k["id"]))
        for key, b in state["buildings"].items():
            await self.db.execute(
                "INSERT INTO kingdom_buildings (kingdom_id, key, level, up_to, ready_ts) VALUES (?,?,?,?,?) "
                "ON CONFLICT(kingdom_id, key) DO UPDATE SET level=excluded.level, up_to=excluded.up_to, ready_ts=excluded.ready_ts",
                (k["id"], key, b["level"], b["up_to"], b["ready_ts"]))
        for u, n in state["army"].items():
            await self.db.execute(
                "INSERT INTO kingdom_army (kingdom_id, unit, n) VALUES (?,?,?) ON CONFLICT(kingdom_id, unit) DO UPDATE SET n=excluded.n",
                (k["id"], u, int(n)))

    async def rename(self, kid: int, name: str) -> None:
        await self.db.execute("UPDATE kingdoms SET name=? WHERE id=?", (name, kid))

    async def delete(self, kid: int) -> None:
        for t, col in (("kingdom_buildings", "kingdom_id"), ("kingdom_army", "kingdom_id"), ("kingdoms", "id")):
            await self.db.execute(f"DELETE FROM {t} WHERE {col}=?", (kid,))
        await self.db.execute("DELETE FROM kingdom_allies WHERE a_id=? OR b_id=?", (kid, kid))

    # ───── التحالفات (متبادلة: الزوج بيتخزّن مرة واحدة بترتيب ثابت) ─────
    @staticmethod
    def _pair(a: int, b: int) -> tuple[int, int]:
        return (a, b) if a < b else (b, a)

    async def are_allies(self, a: int, b: int) -> bool:
        x, y = self._pair(a, b)
        return await self.db.fetchone("SELECT 1 FROM kingdom_allies WHERE a_id=? AND b_id=?", (x, y)) is not None

    async def add_ally(self, gid: int, a: int, b: int) -> None:
        x, y = self._pair(a, b)
        await self.db.execute("INSERT OR IGNORE INTO kingdom_allies (guild_id, a_id, b_id, ts) VALUES (?,?,?,?)", (gid, x, y, int(time.time())))

    async def remove_ally(self, a: int, b: int) -> None:
        x, y = self._pair(a, b)
        await self.db.execute("DELETE FROM kingdom_allies WHERE a_id=? AND b_id=?", (x, y))

    async def allies_of(self, kid: int) -> list[int]:
        rows = await self.db.fetchall("SELECT a_id, b_id FROM kingdom_allies WHERE a_id=? OR b_id=?", (kid, kid))
        return [int(r["b_id"] if r["a_id"] == kid else r["a_id"]) for r in rows]

    # ───── الحروب ─────
    async def add_war(self, gid: int, attacker: int, defender: int, win: bool, a_power: int, d_power: int, loot: dict[str, int]) -> None:
        await self.db.execute(
            "INSERT INTO kingdom_wars (guild_id, attacker_id, defender_id, ts, win, a_power, d_power, loot) VALUES (?,?,?,?,?,?,?,?)",
            (gid, attacker, defender, int(time.time()), int(win), a_power, d_power, json.dumps(loot)))

    async def last_war_vs(self, attacker: int, defender: int) -> int:
        r = await self.db.fetchone("SELECT MAX(ts) AS t FROM kingdom_wars WHERE attacker_id=? AND defender_id=?", (attacker, defender))
        return int(r["t"] or 0) if r else 0

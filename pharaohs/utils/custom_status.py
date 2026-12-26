"""حالات البوت المخصّصة (نص الحالة، أو يلعب/يشاهد/يستمع/يتنافس + متصل/نائم/مشغول): إضافة وتعديل وحذف وتفعيل وتدوير تلقائي.

بتتحفظ في ملف JSON جنب الداتابيز (bot_statuses.json). اللوحة هي اللي بتطبّقها على البوت.
"""
from __future__ import annotations

import json
import os
import re
import secrets
from pathlib import Path
from typing import Any

TYPES = ("custom", "playing", "watching", "listening", "competing")   # custom = نص الحالة العادي (Custom Status) زي اللي بيظهر فوق صورة البوت
PRESENCES = ("online", "idle", "dnd")
INTERVALS = (60, 120, 300, 600, 1800, 3600)   # ثواني بين كل حالة والتانية في التدوير
MAX_ITEMS = 25
MAX_TEXT = 128
_CTRL = re.compile(r"[\x00-\x1f\x7f]+")


class StatusError(ValueError):
    """message = كود الخطأ اللي بتعرضه اللوحة: type | presence | text | limit | notfound | need_two | interval."""


def _clean(type_: Any, text: Any, presence: Any) -> tuple[str, str, str]:
    if type_ not in TYPES:
        raise StatusError("type")
    if presence not in PRESENCES:
        raise StatusError("presence")
    t = " ".join(_CTRL.sub(" ", str(text or "")).split())
    if not 1 <= len(t) <= MAX_TEXT:
        raise StatusError("text")
    return str(type_), t, str(presence)


class StatusStore:
    def __init__(self, path: Path, seed: list[tuple[str, str, str]] | None = None, seed_interval: int = 120) -> None:
        self.path = path
        self.items: list[dict[str, str]] = []
        self.active: str | None = None
        self.rotate = False
        self.interval = 300
        self.managed_flag = False
        self._load()
        if seed and not self.managed_flag:   # أول مرة (أو ملف قديم من نسخة قبل كده): بنضيف حالات config كحالات عادية
            self._seed(seed, seed_interval)

    @property
    def managed(self) -> bool:
        """True لو الحالات بقت تحت إدارة اللوحة. وقتها تدوير الحالات القديم في status.py بيقف (ومبيرجعش يرجّع حالات اتمسحت)."""
        return self.managed_flag

    def _seed(self, seed: list[tuple[str, str, str]], interval: int) -> None:
        """بنحط الحالات اللي كانت مكتوبة في config كحالات عادية تقدر تعدّلها وتمسحها (من غير ما نمس اللي ضفتها)، ونكمّل التدوير زي ما كان."""
        have = {i["text"] for i in self.items}
        for ty, tx, pr in seed:
            if len(self.items) >= MAX_ITEMS:
                break
            try:
                ty, tx, pr = _clean(ty, tx, pr)
            except StatusError:
                continue
            if tx in have:
                continue
            have.add(tx)
            self.items.append({"id": secrets.token_hex(4), "type": ty, "text": tx, "presence": pr})
        if self.items and self.get(self.active) is None:
            self.active = self.items[0]["id"]
            self.rotate = len(self.items) >= 2
            self.interval = interval if interval in INTERVALS else 120
        self.save()

    # ───── تخزين ─────
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for it in data.get("items", [])[:MAX_ITEMS]:
                try:
                    ty, tx, pr = _clean(it.get("type"), it.get("text"), it.get("presence"))
                    self.items.append({"id": str(it["id"])[:16], "type": ty, "text": tx, "presence": pr})
                except (StatusError, KeyError, AttributeError):
                    continue
            self.active = data.get("active") if self.get(data.get("active")) else None
            self.interval = data.get("interval") if data.get("interval") in INTERVALS else 300
            self.rotate = bool(data.get("rotate")) and len(self.items) >= 2
            self.managed_flag = bool(data.get("managed"))
        except (OSError, ValueError, AttributeError, TypeError):
            pass

    def save(self) -> None:
        self.managed_flag = True
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": self.items, "active": self.active, "rotate": self.rotate,
                                   "interval": self.interval, "managed": True}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    # ───── عمليات ─────
    def get(self, sid: Any) -> dict[str, str] | None:
        return next((i for i in self.items if i["id"] == sid), None)

    def add(self, type_: Any, text: Any, presence: Any) -> dict[str, str]:
        if len(self.items) >= MAX_ITEMS:
            raise StatusError("limit")
        ty, tx, pr = _clean(type_, text, presence)
        item = {"id": secrets.token_hex(4), "type": ty, "text": tx, "presence": pr}
        self.items.append(item)
        self.save()
        return item

    def edit(self, sid: Any, type_: Any, text: Any, presence: Any) -> dict[str, str]:
        item = self.get(sid)
        if item is None:
            raise StatusError("notfound")
        item["type"], item["text"], item["presence"] = _clean(type_, text, presence)
        self.save()
        return item

    def delete(self, sid: Any) -> bool:
        """بيرجّع True لو الحالة المحذوفة كانت هي الشغّالة."""
        item = self.get(sid)
        if item is None:
            raise StatusError("notfound")
        self.items.remove(item)
        was_active = self.active == sid
        if was_active:
            self.active = None
        if len(self.items) < 2:
            self.rotate = False
        self.save()
        return was_active

    def set_rotation(self, rotate: Any, interval: Any) -> None:
        if interval not in INTERVALS:
            raise StatusError("interval")
        if rotate and len(self.items) < 2:
            raise StatusError("need_two")
        self.rotate, self.interval = bool(rotate), interval
        self.save()

    def view(self) -> dict[str, Any]:
        return {"items": self.items, "active": self.active, "rotate": self.rotate, "interval": self.interval,
                "limits": {"max_items": MAX_ITEMS, "max_text": MAX_TEXT, "intervals": list(INTERVALS)}}

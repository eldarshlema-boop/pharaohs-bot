"""إعدادات بتتعدل من الداشبورد وبتشتغل من غير ريستارت (بتتحفظ في live_settings.json جنب الداتابيز)."""
from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

from pharaohs.config.progression import CAREER_PROMO_TASKS
from pharaohs.data.journey import STAGES

FIXED_IDS = {1568071196249948241}   # محميين دايمًا ومينفعش يتشالوا من الداشبورد
PATH = Path(os.getenv("DB_PATH", "pharaohs.db")).resolve().parent / "live_settings.json"

_data: dict[str, Any] = {
    "monthly_reset": True,
    "bio": "",   # فاضي = النص الأصلي من config/core.py
    "protected_ids": [],
    "stage_xp": [s.min_xp for s in STAGES],
    "promo_tasks": list(CAREER_PROMO_TASKS),
}
_mtime = 0


def _clean(raw: Any) -> dict[str, Any]:
    """بيتأكد من القيم، وبيرمي ValueError باسم الحقل الغلط."""
    if not isinstance(raw, dict):
        raise ValueError("body")
    if not isinstance(raw.get("monthly_reset"), bool):
        raise ValueError("monthly_reset")
    ids = raw.get("protected_ids")
    if not isinstance(ids, list) or len(ids) > 20 or not all(
            isinstance(i, str) and i.isascii() and i.isdigit() and 15 <= len(i) <= 20 for i in ids):
        raise ValueError("protected_ids")
    xp, tasks = raw.get("stage_xp"), raw.get("promo_tasks")
    if (not isinstance(xp, list) or len(xp) != len(STAGES) or not all(type(v) is int for v in xp)
            or xp[0] != 0 or xp[-1] > 10**9 or any(a >= b for a, b in zip(xp, xp[1:]))):
        raise ValueError("stage_xp")
    if (not isinstance(tasks, list) or len(tasks) != len(CAREER_PROMO_TASKS)
            or not all(type(v) is int and 1 <= v <= 1000 for v in tasks)):
        raise ValueError("promo_tasks")
    bio = raw.get("bio", _data["bio"])   # كارت المستويات مبيبعتش البايو: نسيبه زي ما هو
    if not isinstance(bio, str) or len(bio.strip()) > 400:
        raise ValueError("bio")
    return {"bio": bio.strip(), "monthly_reset": raw["monthly_reset"], "protected_ids": list(dict.fromkeys(ids)),
            "stage_xp": xp, "promo_tasks": tasks}


def _apply(data: dict[str, Any]) -> None:
    global _data
    _data = data
    # تعديل نفس الليستات (مش ليستات جديدة) عشان كل الملفات اللي مستوردينها تشوف التغيير
    STAGES[:] = [replace(s, min_xp=v) for s, v in zip(STAGES, data["stage_xp"])]
    CAREER_PROMO_TASKS[:] = data["promo_tasks"]


def get() -> dict[str, Any]:
    """الإعدادات الحالية. بيعيد قراية الملف لو اتغير (مثلًا من البوت التاني)."""
    global _mtime
    try:
        mtime = PATH.stat().st_mtime_ns
        if mtime != _mtime:
            _mtime = mtime
            _apply(_clean({**_data, **json.loads(PATH.read_text(encoding="utf-8"))}))
    except (OSError, ValueError, TypeError):
        pass   # مفيش ملف أو الملف بايظ: نفضل على آخر قيم سليمة
    return _data


def save(raw: Any) -> dict[str, Any]:
    data = _clean(raw)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(PATH)
    _apply(data)
    return data


def protected_ids() -> set[int]:
    return FIXED_IDS | {int(i) for i in get()["protected_ids"]}


get()

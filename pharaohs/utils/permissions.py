"""صلاحيات أونر البوت."""
from __future__ import annotations

from typing import Any

from pharaohs.config.core import BOT_OWNER_IDS


def is_power_admin(member: Any) -> bool:
    """أونر البوت بس (BOT_OWNER_IDS): التشغيل والإيقاف وأوامر الإدارة."""
    return member is not None and member.id in BOT_OWNER_IDS

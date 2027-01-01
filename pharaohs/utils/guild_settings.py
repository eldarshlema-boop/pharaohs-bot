"""إعدادات كل سيرفر لوحده (البوت بيشتغل على أكتر من سيرفر في نفس الوقت).

بتتحدد بـ /setup وبتتخزّن في جدول guild_settings، ومعمولها كاش في الذاكرة عشان القراءة تبقى فورية.
متغيرات البيئة القديمة (JOURNEY_CHANNEL_ID, HELP_CHANNEL_IDS, SHOWCASE_CHANNEL_IDS, INVEST_NEWS_CHANNEL_ID)
لسه شغالة كقيمة افتراضية لأي سيرفر، فمفيش حاجة بتتغيّر لو البوت على سيرفر واحد.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import discord

from pharaohs.config.core import HELP_CHANNEL_IDS, JOURNEY_CHANNEL_ID, SHOWCASE_CHANNEL_IDS
from pharaohs.config.invest import INVEST_NEWS_CHANNEL_ID

if TYPE_CHECKING:
    from pharaohs.db.database import Database

# kind → (الاسم اللي بيظهر، هل ينفع أكتر من روم)
KINDS: dict[str, tuple[str, bool]] = {
    "announce": ("روم الإعلانات (الترقيات والمهام والشارات وأعياد الميلاد)", False),
    "help": ("رومات المساعدة (الريبلاي على عضو = «ساعد عضو»)", True),
    "showcase": ("رومات الإبداعات (صور/فيديو = «شارك إبداع»)", True),
    "invest_news": ("روم أخبار البورصة العاجلة", False),
    "streak": ("روم الستريك 🔥 (أول رسالة في اليوم بتتحسب)", False),
}
ROLE_KEYS = {"td_boy": "رولات الولاد (صراحة وتحدي)", "td_girl": "رولات البنات (صراحة وتحدي)"}

_ENV_IDS: dict[str, set[int]] = {
    "announce": {JOURNEY_CHANNEL_ID} if JOURNEY_CHANNEL_ID else set(),
    "help": set(HELP_CHANNEL_IDS),
    "showcase": set(SHOWCASE_CHANNEL_IDS),
    "invest_news": {INVEST_NEWS_CHANNEL_ID} if INVEST_NEWS_CHANNEL_ID else set(),
}

_cache: dict[int, dict[str, str]] = {}


# ═════════════════════════════ تحميل وحفظ ═════════════════════════════
async def load(db: "Database") -> None:
    rows = await db.fetchall("SELECT guild_id, key, value FROM guild_settings")
    _cache.clear()
    for r in rows:
        _cache.setdefault(r["guild_id"], {})[r["key"]] = r["value"]


async def set_value(db: "Database", guild_id: int, key: str, value: str | None) -> None:
    """value=None بيمسح الإعداد."""
    if value is None or value == "":
        await db.execute("DELETE FROM guild_settings WHERE guild_id=? AND key=?", (guild_id, key))
        _cache.get(guild_id, {}).pop(key, None)
        return
    await db.execute(
        "INSERT INTO guild_settings (guild_id, key, value) VALUES (?,?,?) "
        "ON CONFLICT(guild_id, key) DO UPDATE SET value=excluded.value",
        (guild_id, key, value),
    )
    _cache.setdefault(guild_id, {})[key] = value


def get(guild_id: int | None, key: str, default: str | None = None) -> str | None:
    return _cache.get(guild_id or 0, {}).get(key, default)


def _parse(value: str | None) -> list[int]:
    out: list[int] = []
    for part in (value or "").split(","):
        part = part.strip()
        if part.isdigit():
            out.append(int(part))
    return out


# ═════════════════════════════ الرومات ═════════════════════════════
def own_ids(guild_id: int | None, kind: str) -> list[int]:
    """الرومات اللي اتحددت بـ /setup للسيرفر ده (بالترتيب)."""
    return _parse(get(guild_id, f"ch:{kind}"))


def ids(guild_id: int | None, kind: str) -> set[int]:
    """رومات النوع ده للسيرفر: اللي من /setup + اللي في .env (الـ IDs فريدة فمفيش تعارض بين السيرفرات)."""
    return set(own_ids(guild_id, kind)) | _ENV_IDS.get(kind, set())


def channel(guild: discord.Guild, kind: str) -> Any:
    """أول روم متحدد للنوع ده وموجود فعلًا في السيرفر، أو None (كل مكان بيكمّل بالبديل بتاعه)."""
    for cid in [*own_ids(guild.id, kind), *sorted(_ENV_IDS.get(kind, set()))]:
        ch = guild.get_channel(cid)
        if ch is not None:
            return ch
    return None


def announce_channel(guild: discord.Guild) -> Any:
    return channel(guild, "announce")


def news_channels(bot: Any) -> list[Any]:
    """كل رومات أخبار البورصة (سيرفر واحد أو أكتر). السوق نفسه واحد لكل السيرفرات."""
    seen: set[int] = set()
    out: list[Any] = []
    cids = [c for gid in list(_cache) for c in own_ids(gid, "invest_news")] + sorted(_ENV_IDS["invest_news"])
    for cid in cids:
        if cid in seen:
            continue
        seen.add(cid)
        ch = bot.get_channel(cid)
        if ch is not None:
            out.append(ch)
    return out


# ═════════════════════════════ الرولات ═════════════════════════════
def role_ids(guild_id: int | None, key: str) -> set[int]:
    return set(_parse(get(guild_id, f"roles:{key}")))

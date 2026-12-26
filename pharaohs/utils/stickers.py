"""الاستيكرات: اختيار استيكر من استيكرات السيرفر حسب المناسبة، وتجهيز وصفها للذكاء الاصطناعي.

- `send_event_sticker(channel, db, "transfer")` بيبعت استيكر مناسب للمناسبة (فلوس مثلًا) لو لقى واحد في السيرفر.
- الاختيار بيتم بالكلمات المفتاحية (EVENT_KEYWORDS) على اسم الاستيكر ووصفه وإيموجيه ومعناه (اللي الـ AI فهمه من صورته).
- تقدر تثبّت استيكر معيّن لمناسبة من .env:  STICKER_TRANSFER_ID=ايدي_الاستيكر
- لإضافة مناسبة جديدة: ضيف سطر في EVENT_KEYWORDS وناديها بـ send_event_sticker(..., "اسمها").
"""
from __future__ import annotations

import os
import random
import re
from typing import TYPE_CHECKING, Any, Sequence

import discord

from pharaohs.logsetup import log

if TYPE_CHECKING:
    from pharaohs.db.database import Database


STICKER_CHANCE = float(os.getenv("STICKER_CHANCE", "1") or 0)   # احتمال إرسال استيكر المناسبة (1 = دايمًا، 0.5 = نص المرات، 0 = مقفول)

AI_STICKER_LIMIT = 30   # أقصى عدد استيكرات بتتعرض على الـ AI يختار منها

STICKER_TAG_RE = re.compile(r"\[\[\s*sticker\s*:\s*(\d+)\s*\]\]", re.IGNORECASE)


# كلمات مفتاحية لكل مناسبة (حروف صغيرة). بتتدوّر في: الاسم + الوصف + الإيموجي + المعنى
EVENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "transfer": (
        "فلوس", "فلس", "مال", "كاش", "عملة", "عملات", "نقود", "تحويل", "دفع", "ادفع", "دهب", "ذهب", "جنيه", "دولار", "غني", "غنى",
        "money", "cash", "coin", "pay", "paid", "gold", "dollar", "rich", "bank", "wallet", "bag", "dollar",
        "💰", "💵", "💸", "🪙", "🤑", "💴", "💶", "💷",
    ),
}


# ═════════════════════════════ أدوات عامة ═════════════════════════════
def clean_text(value: Any, limit: int = 120) -> str:
    """نص من اسم/وصف استيكر (بيانات من المستخدمين): سطر واحد، من غير علامات الاستيكر، ومقصوص."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = text.replace("[[", "(").replace("]]", ")")
    return text[:limit]


def usable_stickers(guild: discord.Guild | None) -> list[discord.GuildSticker]:
    """استيكرات السيرفر اللي البوت يقدر يبعتها (المتاحة بس)."""
    if guild is None:
        return []
    return [s for s in guild.stickers if getattr(s, "available", True)]


def sticker_extras(obj: Any) -> tuple[str, str]:
    """(الوصف، الإيموجي/التاجز) من أي نوع استيكر (استيكر سيرفر أو استيكر ديسكورد الرسمي)."""
    if obj is None:
        return "", ""
    desc = clean_text(getattr(obj, "description", None) or "", 80)
    emoji = getattr(obj, "emoji", None)
    if not emoji:
        tags = getattr(obj, "tags", None)
        emoji = ", ".join(tags) if tags else ""
    return desc, clean_text(emoji, 40)


def sticker_label(sticker: Any, meaning: str | None = None) -> str:
    """سطر وصف واحد للاستيكر (للـ AI)."""
    desc, emoji = sticker_extras(sticker)
    parts = [f"«{clean_text(sticker.name, 40)}»"]
    if desc:
        parts.append(desc)
    if emoji:
        parts.append(f"({emoji})")
    if meaning:
        parts.append(f"— شكله ومعناه: {clean_text(meaning, 160)}")
    return " ".join(parts)


async def load_meanings(db: "Database", ids: Sequence[int]) -> dict[int, str]:
    """المعاني المحفوظة للاستيكرات (id → معنى)."""
    ids = list(ids)
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    rows = await db.fetchall(f"SELECT sticker_id, meaning FROM sticker_meanings WHERE sticker_id IN ({marks})", ids)
    return {r["sticker_id"]: r["meaning"] for r in rows}


async def resolve_sticker(guild: discord.Guild | None, item: Any) -> Any:
    """بيحوّل StickerItem (اللي في الرسالة) لاستيكر كامل فيه الوصف والإيموجي. بيرجع None لو معرفش."""
    if guild is not None:
        found = discord.utils.get(guild.stickers, id=item.id)
        if found is not None:
            return found
    try:
        return await item.fetch()
    except Exception:
        return None


# ═════════════════════════════ اختيار استيكر لمناسبة ═════════════════════════════
async def pick_for_event(guild: discord.Guild | None, db: "Database", event: str) -> discord.GuildSticker | None:
    if STICKER_CHANCE <= 0 or random.random() >= STICKER_CHANCE:
        return None
    stickers = usable_stickers(guild)
    if not stickers or guild is None:
        return None
    forced = os.getenv(f"STICKER_{event.upper()}_ID", "").strip()
    if forced.isdigit():
        chosen = guild.get_sticker(int(forced))
        if chosen is not None and getattr(chosen, "available", True):
            return chosen
    words = EVENT_KEYWORDS.get(event)
    if not words:
        return None
    meanings = await load_meanings(db, [s.id for s in stickers])
    scored: list[tuple[int, discord.GuildSticker]] = []
    for s in stickers:
        desc, emoji = sticker_extras(s)
        hay = f"{s.name} {desc} {emoji} {meanings.get(s.id, '')}".lower()
        score = sum(1 for w in set(words) if w in hay)
        if score:
            scored.append((score, s))
    if not scored:
        return None
    best = max(score for score, _ in scored)
    return random.choice([s for score, s in scored if score == best])


async def send_event_sticker(channel: Any, db: "Database", event: str, guild: discord.Guild | None = None) -> None:
    """بيبعت استيكر مناسب للمناسبة في القناة (لو في استيكر مناسب). مبيرميش أخطاء أبدًا."""
    try:
        guild = guild or getattr(channel, "guild", None)
        sticker = await pick_for_event(guild, db, event)
        if sticker is not None:
            await channel.send(stickers=[sticker])
    except discord.HTTPException:
        log.warning("Failed to send %s sticker in channel %s", event, getattr(channel, "id", "?"))
    except Exception:
        log.exception("Event sticker failed (%s)", event)


# ═════════════════════════════ ردود الـ AI بالاستيكرات ═════════════════════════════
def build_catalog(
    stickers: Sequence[discord.GuildSticker], meanings: dict[int, str]
) -> tuple[str, list[discord.GuildSticker]]:
    """قايمة مرقّمة بالاستيكرات (اللي معناه معروف الأول) + الاستيكرات بنفس الترتيب."""
    chosen = sorted(stickers, key=lambda s: s.id not in meanings)[:AI_STICKER_LIMIT]
    lines = [f"{i}) {sticker_label(s, meanings.get(s.id))}" for i, s in enumerate(chosen, 1)]
    return "\n".join(lines), chosen


def extract_sticker(text: str, chosen: Sequence[discord.GuildSticker]) -> tuple[str, discord.GuildSticker | None]:
    """بيشيل علامات [[sticker:N]] من رد الـ AI ويرجّع (النص النضيف، الاستيكر المختار أو None)."""
    found: discord.GuildSticker | None = None

    def repl(m: "re.Match[str]") -> str:
        nonlocal found
        idx = int(m.group(1))
        if found is None and 1 <= idx <= len(chosen):
            found = chosen[idx - 1]
        return ""

    return STICKER_TAG_RE.sub(repl, text).strip(), found

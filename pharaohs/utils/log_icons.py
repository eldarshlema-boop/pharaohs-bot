"""أيقونات السجلات: صورة مصغّرة (thumbnail) لكل نوع حدث، من مجلد assets/log_icons.

الاستخدام في أي embed سجل:
    from pharaohs.utils.log_icons import with_icon
    embed = discord.Embed(title="حذف الروم", ...)
    files = with_icon(embed, "channel_delete")          # بيحط الصورة كـ thumbnail ويرجّع قايمة ملفات
    await channel.send(embed=embed, files=files)

لو الأيقونة مش موجودة بيرجّع قايمة فاضية ومفيش thumbnail (الإرسال بيشتغل عادي).
"""
from __future__ import annotations

from pathlib import Path

import discord

ICON_DIR = Path(__file__).resolve().parent.parent / "assets" / "log_icons"


def available() -> set[str]:
    return {p.stem for p in ICON_DIR.glob("*.png")}


def with_icon(embed: discord.Embed, key: str) -> list[discord.File]:
    p = ICON_DIR / f"{key}.png"
    if not p.is_file():
        return []
    embed.set_thumbnail(url=f"attachment://{key}.png")
    return [discord.File(p, filename=f"{key}.png")]

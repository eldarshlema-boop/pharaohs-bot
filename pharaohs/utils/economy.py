"""مساعدات الفلوس: تحليل المبلغ، تنسيق العملة، إيصالات التحويل."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal, InvalidOperation

import discord

from pharaohs.cogs.afk import DMClearView
from pharaohs.config.core import FOOTER
from pharaohs.config.economy import CURRENCY_EMOJI, CURRENCY_NAME
from pharaohs.utils.embeds import _EMBED_ICON
from pharaohs.utils.helpers import now


# ═════════════════════════════ العملات (Economy) ═════════════════════════════
_AMOUNT_UNITS = {   # وحدات المبلغ في اختصار التحويل: 1k = 1,000 • 1m = 1,000,000 • 1b = 1,000,000,000
    "k": 10**3, "ك": 10**3, "الف": 10**3, "ألف": 10**3,
    "m": 10**6, "م": 10**6, "مليون": 10**6,
    "b": 10**9, "ب": 10**9,
}


def parse_amount(num: str, unit: str | None = None) -> int | None:
    """بيحوّل «1.5» + «k» لـ 1500. بيرجّع None لو الناتج مش رقم صحيح موجب (مثلاً 1.5 من غير وحدة)."""
    try:
        value = Decimal(num.replace(",", "").replace("٬", ""))
    except InvalidOperation:
        return None
    total = value * _AMOUNT_UNITS.get((unit or "").lower(), 1)
    if total <= 0 or total != total.to_integral_value():
        return None
    return int(total)


def gift_line(giver: discord.abc.User, tgt: discord.abc.User, item_name: str) -> str:
    """رسالة الإهداء في السيرفر: نفس نظام رسالة التحويل (سطر واحد، المُهدي من غير منشن، المستلم منشن)."""
    name = discord.utils.escape_markdown(discord.utils.escape_mentions(giver.name))
    shown = item_name.replace("`", "'")
    return f"\u200f🎁 | {name}، قام بإهداء `{shown}` لـ {tgt.mention}"


def money(n: int) -> str:
    return f"{n:,} {CURRENCY_NAME} {CURRENCY_EMOJI}"


async def send_receipt(
    recipient: discord.abc.User, title: str, line: str, guild: discord.Guild | None = None, *,
    ref: str = "", fields: list[tuple[str, str, bool]] | None = None, note: str = "",
    thumbnail: str | None = None, color: int = 0x2ECC71, clearable: bool = False,
) -> None:
    """إيصال احترافي في الخاص: عنوان + سطر الإيصال جوه بلوك + حقول منظمة + رقم عملية + وقت. لو الخاص مقفول بنتجاهل."""
    note = note or "-# هذا إشعار آلي. يُرجى الاحتفاظ بالرقم المرجعي عند الحاجة إلى المراجعة أو الاستفسار."
    embed = discord.Embed(description=f"```{line}```" + (f"\n{note}" if note else ""), color=color)
    embed.set_author(name=title, icon_url=_EMBED_ICON.get("url"))
    for name, value, inline in fields or []:
        embed.add_field(name=name, value=value, inline=inline)
    if thumbnail:
        embed.set_thumbnail(url=thumbnail)
    foot = " • ".join(x for x in (guild.name if guild else "", f"رقم العملية {ref}" if ref else "") if x)
    embed.set_footer(text=foot or FOOTER)
    embed.timestamp = discord.utils.utcnow()
    try:
        await recipient.send(embed=embed, view=DMClearView() if clearable else None)
    except discord.HTTPException:
        pass


def time_until_reset() -> str:
    """الوقت المتبقي لحد منتصف الليل بتوقيت القاهرة."""
    n = now()
    tomorrow = (n + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    h, rem = divmod(int((tomorrow - n).total_seconds()), 3600)
    m = rem // 60
    return f"{h} ساعة و{m} دقيقة" if h else f"{m} دقيقة"

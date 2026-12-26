"""إيمبدات موحّدة الشكل (make_embed وأخواتها) وتنسيق الأرقام والمدد."""
from __future__ import annotations

from typing import Any, Iterable

import discord

from pharaohs.config.core import FOOTER, THEME


EMBED_OK = 0x2ECC71      # نجاح


EMBED_GOLD = 0xF1C40F    # جوايز وفلوس وإنجازات


EMBED_WARN = 0xF39C12    # تنبيه وانتظار


EMBED_ERR = 0xE74C3C     # خطأ ورفض


_EMBED_ICON: dict[str, str | None] = {"url": None}   # أيقونة البوت في الفوتر (بتتحدد لما البوت يشتغل)


# اللون التلقائي حسب أول إيموجي في العنوان (لو الكود ما حددش لون بنفسه)
_TITLE_KINDS: tuple[tuple[tuple[str, ...], int], ...] = (
    (("✅", "☑️", "🔓", "💚"), EMBED_OK),
    (("🏆", "🥇", "💰", "🎁", "🎉", "👑", "🏅", "🪙", "⭐"), EMBED_GOLD),
    (("❌", "⛔", "💥", "🔒", "🚫", "💔", "🛑"), EMBED_ERR),
    (("⚠️", "⏰", "⌛", "⏳", "⚖️"), EMBED_WARN),
)


def _auto_color(title: str) -> int:
    t = title.lstrip()
    for emojis, color in _TITLE_KINDS:
        if t.startswith(emojis):
            return color
    return THEME


def make_embed(
    title: str,
    description: str = "",
    color: int | None = None,
    *,
    thumbnail: str | None = None,
    image: str | None = None,
    author: Any = None,
    fields: Iterable[tuple[str, str, bool]] | None = None,
    footer: str | None = None,
    timestamp: bool = True,
) -> discord.Embed:
    """إيمبد موحّد الشكل: لون تلقائي حسب نوع العنوان، فوتر بأيقونة البوت، وقت، وحماية من حدود ديسكورد.
    author: عضو (بياخد اسمه وصورته) أو (اسم, رابط صورة).  fields: [(اسم, قيمة, inline)]."""
    if color is None:
        color = _auto_color(title)
    if len(description) > 4096:
        description = description[:4095] + "…"
    embed = discord.Embed(
        title=title[:256], description=description, color=color,
        timestamp=discord.utils.utcnow() if timestamp else None,
    )
    embed.set_footer(text=footer or FOOTER, icon_url=_EMBED_ICON["url"])
    if thumbnail:
        embed.set_thumbnail(url=thumbnail)
    if image:
        embed.set_image(url=image)
    if author is not None:
        if isinstance(author, tuple):
            embed.set_author(name=author[0][:256], icon_url=author[1])
        else:
            embed.set_author(name=str(getattr(author, "display_name", None) or author.name)[:256], icon_url=author.display_avatar.url)
    for name, value, inline in (fields or ()):
        embed.add_field(name=name[:256], value=(value[:1023] + "…") if len(value) > 1024 else value, inline=inline)
    return embed


def ok_embed(title: str, description: str = "", **kw: Any) -> discord.Embed:
    return make_embed(title, description, EMBED_OK, **kw)


def err_embed(title: str, description: str = "", **kw: Any) -> discord.Embed:
    return make_embed(title, description, EMBED_ERR, **kw)


def warn_embed(title: str, description: str = "", **kw: Any) -> discord.Embed:
    return make_embed(title, description, EMBED_WARN, **kw)


def compact_number(n: int) -> str:
    """بيختصر الأرقام الكبيرة: 957100 → 957.1K ، 1250000 → 1.25M ، 3400000000 → 3.4B
    (بيقطع من غير تقريب لفوق، وأقل من 1000 بيتعرض زي ما هو)."""
    n = int(n)
    sign = "-" if n < 0 else ""
    n = abs(n)
    if n < 1000:
        return f"{sign}{n}"
    units = ("K", "M", "B", "T", "Qa")
    for i, unit in enumerate(units, start=1):
        if n < 1000 ** (i + 1) or i == len(units):
            whole, frac = divmod(n * 100 // 1000 ** i, 100)
            return f"{sign}{whole}" + (f".{frac:02d}".rstrip("0") if frac else "") + unit
    return f"{sign}{n}"  # pragma: no cover


def format_minutes(minutes: int) -> str:
    h, m = divmod(minutes, 60)
    return f"{h}س {m}د" if h else f"{m}د"

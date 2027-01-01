"""إرسال كروت الألعاب وصالة الألعاب في الشات."""
from __future__ import annotations

import io
import re
from typing import Any

import discord

from pharaohs.cards.base import render_limited
from pharaohs.cards.crash_card import render_crash_card
from pharaohs.cards.dahleez_card import render_dahleez_card
from pharaohs.cards.game_card import _HALL_CACHE, render_game_card, render_games_hall
from pharaohs.config.games import GAME_CARDS_ENABLED
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE


async def games_hall_image() -> bytes:
    """صورة صالة الألعاب (بتترسم أول مرة بس وبتتخزّن لحد ما البوت يتقفل)."""
    data = _HALL_CACHE.get("hall")
    if data is None:
        data = await render_limited(render_games_hall)
        _HALL_CACHE["hall"] = data
    return data


async def _member_avatar(member: Any, size: int = 256) -> bytes | None:
    try:
        return await member.display_avatar.replace(size=size, format="png").read()
    except Exception:
        return None


def card_first_line(text: str) -> tuple[str, list[str]]:
    """بيقسم تفاصيل اللعبة: أول سطر نضيف (من غير ماركداون) بيروح على الكارت، وباقي السطور بتتبعت كنص تحته."""
    lines = [ln.strip() for ln in (text or "").split("\n") if ln.strip()]
    if not lines:
        return "", []
    return re.sub(r"[*`_#>]+", "", lines[0]).strip(), lines[1:]


async def send_game_card(
    channel: Any, card: dict, member: Any, *, fallback: "discord.Embed | None" = None, content: str | None = None,
) -> "discord.Message | None":
    """بيرسم كارت اللعبة ويبعته. لو الرسم أو الإرسال فشل (مكتبات ناقصة / مفيش صلاحية رفع ملفات) بيبعت الإيمبد القديم."""
    if GAME_CARDS_ENABLED and CARD_AVAILABLE:
        try:
            data = await render_limited(render_game_card, card, await _member_avatar(member))
            return await channel.send(
                content=content[:1900] if content else None,
                file=discord.File(io.BytesIO(data), filename="game.png"),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception:
            log.exception("Game card failed, falling back to embed")
    if fallback is not None:
        return await channel.send(embed=fallback)
    return None


async def edit_with_game_card(
    msg: "discord.Message", card: dict, member: Any, *, fallback: "discord.Embed", content: str | None = None,
) -> None:
    """زي send_game_card بس بيعدّل رسالة موجودة (مثلًا رسالة التحدي) ويحط فيها الكارت."""
    if GAME_CARDS_ENABLED and CARD_AVAILABLE:
        try:
            data = await render_limited(render_game_card, card, await _member_avatar(member))
            await msg.edit(
                content=content[:1900] if content else None, embed=None, view=None,
                attachments=[discord.File(io.BytesIO(data), filename="game.png")],
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        except Exception:
            log.exception("Game card edit failed, falling back to embed")
    await msg.edit(content=None, embed=fallback, view=None)


class GamesHallView(discord.ui.View):
    """زرار تحت صورة صالة الألعاب: بيفتح الشرح المكتوب (رد خاص بصاحب الضغطة بس)."""

    def __init__(self, cog: Any) -> None:
        super().__init__(timeout=300)
        self.cog = cog
        self.message: discord.Message | None = None

    @discord.ui.button(label="شرح الألعاب", emoji="📖", style=discord.ButtonStyle.secondary)
    async def details(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message(embed=self.cog._list_embed(), ephemeral=True)

    async def on_timeout(self) -> None:
        if self.message:
            try:
                await self.message.edit(view=None)
            except discord.HTTPException:
                pass


async def send_crash_card(channel: Any, card: dict, member: Any, *, fallback: "discord.Embed | None" = None) -> "discord.Message | None":
    """كارت نتيجة الصاروخ؛ لو الرسم فشل بيبعت الإيمبد."""
    if GAME_CARDS_ENABLED and CARD_AVAILABLE:
        try:
            data = await render_limited(render_crash_card, card, await _member_avatar(member))
            return await channel.send(file=discord.File(io.BytesIO(data), filename="crash.png"),
                                      allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            log.exception("Crash card failed, falling back to embed")
    if fallback is not None:
        return await channel.send(embed=fallback)
    return None


member_avatar = _member_avatar


async def dahleez_file(card: dict, avatar: "bytes | None") -> "discord.File | None":
    """صورة الدهليز كملف جاهز للإرسال؛ لو الرسم مش متاح أو فشل بيرجّع None (والكوج يستخدم الإيمبد)."""
    if GAME_CARDS_ENABLED and CARD_AVAILABLE:
        try:
            data = await render_limited(render_dahleez_card, card, avatar)
            return discord.File(io.BytesIO(data), filename="dahleez.png")
        except Exception:
            log.exception("Dahleez card failed, falling back to embed")
    return None


async def edit_dahleez_card(msg: "discord.Message", card: dict, avatar: "bytes | None", *, fallback: "discord.Embed") -> None:
    """بيحوّل رسالة اللعبة لكارت النتيجة النهائي (من غير أزرار)؛ لو فشل بيحط الإيمبد."""
    file = await dahleez_file(card, avatar)
    try:
        if file is not None:
            await msg.edit(content=None, embed=None, view=None, attachments=[file], allowed_mentions=discord.AllowedMentions.none())
        else:
            await msg.edit(content=None, embed=fallback, view=None, attachments=[])
    except discord.HTTPException:
        log.warning("Failed to edit Dahleez result")

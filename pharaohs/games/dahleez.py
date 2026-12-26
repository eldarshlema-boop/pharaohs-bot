"""لعبة الدهليز: أزرار اختيار الباب والسحب + نص بديل (إيمبد) لو رسم الكارت مش متاح."""
from __future__ import annotations

import discord

from pharaohs.cards.game_scene import _fmt_coins
from pharaohs.config.games import DAHLEEZ_DOORS, DAHLEEZ_ROOMS, DAHLEEZ_SECONDS, dahleez_mult
from pharaohs.utils.embeds import make_embed


class _DahleezView(discord.ui.View):
    """3 أبواب (باب 1 على الشمال زي الصورة) + زرار سحب بيعرض المبلغ اللي هتاخده."""

    def __init__(self, player: discord.abc.User, cash_amount: int, can_cash: bool) -> None:
        super().__init__(timeout=DAHLEEZ_SECONDS)
        self.player = player
        self.action: str | None = None
        for i in range(DAHLEEZ_DOORS):
            btn = discord.ui.Button(label=f"باب {i + 1}", emoji="🚪", style=discord.ButtonStyle.secondary)
            btn.callback = self._make(str(i))  # type: ignore[assignment]
            self.add_item(btn)
        cash = discord.ui.Button(
            label=f"اسحب {_fmt_coins(cash_amount)}" if can_cash else "اسحب", emoji="💰",
            style=discord.ButtonStyle.success, disabled=not can_cash,
        )
        cash.callback = self._make("cash")  # type: ignore[assignment]
        self.add_item(cash)

    def _make(self, key: str):
        async def callback(interaction: discord.Interaction) -> None:
            if interaction.user.id != self.player.id:
                await interaction.response.send_message("اللعبة دي مش بتاعتك 😅", ephemeral=True)
                return
            await interaction.response.defer()
            if self.action is None:
                self.action = key
                self.stop()
        return callback


def dz_embed(title: str, author: discord.abc.User, passed: int, bet: int, cash: int) -> discord.Embed:
    """الشكل المكتوب للعبة (بيتبعت بس لو كارت الصورة مش شغّال)."""
    left = DAHLEEZ_ROOMS - passed
    return make_embed(
        title,
        f"{author.mention} اختار باب من التلاتة... واحد بس فيه **فخ** 🕳️\n\n"
        f"## 🚪 🚪 🚪\n"
        f"الغرفة **{passed + 1}/{DAHLEEZ_ROOMS}** • المضاعف **×{dahleez_mult(passed):.2f}** • الجاية **×{dahleez_mult(passed + 1):.2f}**\n"
        + (f"💰 لو سحبت دلوقتي: **{_fmt_coins(cash)}**\n" if passed else f"💰 رهانك: **{_fmt_coins(bet)}**\n")
        + f"⏱️ {DAHLEEZ_SECONDS} ثانية" + (f" • فاضل {left} غرف" if left < DAHLEEZ_ROOMS else ""),
    )

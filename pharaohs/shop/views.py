"""أزرار وقوائم ونوافذ المتجر."""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from pharaohs.config.core import FOOTER, GIFT_SHORTCUT
from pharaohs.config.economy import CURRENCY_EMOJI, CURRENCY_NAME
from pharaohs.shop.config import (
    SHOP_COLOR,
    SHOP_GIFT_KINDS,
    SHOP_KINDS,
    SHOP_KIND_NAMES,
    SHOP_SELECT_MAX,
    SHOP_TAX_PERCENT,
    SHOP_TEXT_KINDS,
)
from pharaohs.shop.helpers import shop_groups, stock_badge, stock_text
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.cogs.shop import Shop


class ShopSelect(discord.ui.Select):
    def __init__(self, cog: "Shop", items: list, title: str = "🛒 المتجر", row: int | None = None) -> None:
        options = [
            discord.SelectOption(
                label=it["name"][:100],
                value=str(it["id"]),
                description=(f"{it['price']:,} {CURRENCY_NAME} • {stock_text(it['stock'])}" + (f" • كود: {it['code']}" if it["code"] else ""))[:100],
                emoji=SHOP_KINDS.get(it["kind"], "🎁"),
            )
            for it in items[:SHOP_SELECT_MAX]
        ]
        super().__init__(placeholder=f"{title} • اختار منتج 👇"[:150], min_values=1, max_values=1, options=options, row=row)
        self.cog = cog

    async def callback(self, interaction: discord.Interaction) -> None:
        item = await self.cog.get_item(interaction.guild_id, int(self.values[0]))  # type: ignore[arg-type]
        if item is None:
            await interaction.response.send_message("المنتج ده مبقاش موجود.", ephemeral=True)
            return
        kind_icon = SHOP_KINDS.get(item["kind"], "🎁")
        buyer = await self.cog.db.get_member(interaction.guild_id, interaction.user.id)  # type: ignore[arg-type]
        after = buyer["coins"] - item["price"]
        guild = interaction.guild
        embed = make_embed(
            f"{kind_icon} {item['name']}",
            f"{item['description'] or '—'}\n\n**تأكد من الشراء؟** اضغط ✅ تحت.",
            SHOP_COLOR,
            thumbnail=guild.icon.url if guild and guild.icon else None,
            fields=[
                ("💰 السعر", f"`{item['price']:,}` {CURRENCY_EMOJI}", True),
                ("📦 الحالة", stock_badge(item["stock"]), True),
                ("🧩 النوع", SHOP_KIND_NAMES.get(item["kind"], "غرض"), True),
                *((("🎁 للإهداء", f"`{GIFT_SHORTCUT} @صاحبك {item['code']}{' النص' if item['kind'] in SHOP_TEXT_KINDS else ''}`", True),) if item["code"] and item["kind"] in SHOP_GIFT_KINDS else ()),
                ("👛 رصيدك", money(buyer["coins"]), True),
                ("🧾 بعد الشراء", money(after) if after >= 0 else f"❌ ناقصك {money(-after)}", True),
            ],
            footer=f"{FOOTER} • الأسعار شاملة الضريبة" if SHOP_TAX_PERCENT else None,
        )
        await interaction.response.send_message(
            embed=embed, view=ShopConfirm(self.cog, interaction.user.id, item["id"], item["kind"]), ephemeral=True
        )


class ShopView(discord.ui.View):
    def __init__(self, cog: "Shop", items: list, timeout: float = 180) -> None:
        super().__init__(timeout=timeout)
        self.message: discord.Message | None = None  # بيتحدد لو المتجر اتبعت كرسالة عامة
        for i, (_, title, sub) in enumerate(shop_groups(items)):
            self.add_item(ShopSelect(cog, sub, title, row=i))

    async def on_timeout(self) -> None:
        if self.message is None:
            return
        for child in self.children:
            child.disabled = True  # type: ignore[attr-defined]
        try:
            await self.message.edit(view=self)
        except discord.HTTPException:
            pass


class GiftConfirm(discord.ui.View):
    """تأكيد الإهداء قبل أي خصم: الأزرار للمُهدي بس. value: True = تأكيد، False = إلغاء، None = انتهى الوقت."""

    def __init__(self, buyer_id: int) -> None:
        super().__init__(timeout=60)
        self.buyer_id = buyer_id
        self.value: bool | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.buyer_id:
            return True
        await interaction.response.send_message("التأكيد ده للمُهدي بس.", ephemeral=True)
        return False

    @discord.ui.button(label="تأكيد الإهداء", emoji="✅", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.value = True
        await interaction.response.defer()
        self.stop()

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.value = False
        await interaction.response.defer()
        self.stop()


class ShopTextModal(discord.ui.Modal):
    """نافذة كتابة اللقب/الاسم وقت شراء منتجات التخصيص."""

    def __init__(self, confirm_view: "ShopConfirm") -> None:
        title, label, max_len = SHOP_TEXT_KINDS[confirm_view.kind]
        super().__init__(title=title)
        self.confirm_view = confirm_view
        self.text = discord.ui.TextInput(label=label, min_length=2, max_length=max_len)
        self.add_item(self.text)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        self.confirm_view.stop()
        _, embed = await self.confirm_view.cog.purchase(
            interaction.guild, interaction.user, self.confirm_view.item_id, extra=self.text.value  # type: ignore[arg-type]
        )
        try:
            await interaction.edit_original_response(embed=embed, view=None)
        except discord.HTTPException:
            await interaction.followup.send(embed=embed, ephemeral=True)


class ShopConfirm(discord.ui.View):
    def __init__(self, cog: "Shop", buyer_id: int, item_id: int, kind: str = "") -> None:
        super().__init__(timeout=60)
        self.cog, self.buyer_id, self.item_id, self.kind = cog, buyer_id, item_id, kind

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.buyer_id

    @discord.ui.button(label="تأكيد الشراء", emoji="✅", style=discord.ButtonStyle.success)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if self.kind in SHOP_TEXT_KINDS:   # لقب/اسم: لازم العضو يكتب النص الأول
            await interaction.response.send_modal(ShopTextModal(self))
            return
        await interaction.response.defer()
        self.stop()

        async def stage(frame: discord.Embed) -> None:   # رسائل التشويق بتاعة الصندوق الغامض
            try:
                await interaction.edit_original_response(embed=frame, view=None)
            except discord.HTTPException:
                pass

        _, embed = await self.cog.purchase(interaction.guild, interaction.user, self.item_id, stage=stage)  # type: ignore[arg-type]
        await interaction.edit_original_response(embed=embed, view=None)

    @discord.ui.button(label="إلغاء", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(content="اتلغى الشراء.", embed=None, view=None)


class ShopOrderView(discord.ui.View):
    """أزرار طلب المتجر في روم الإداريين (دايمة: بتشتغل حتى بعد إعادة تشغيل البوت)."""

    def __init__(self, cog: "Shop") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        perms = getattr(interaction.user, "guild_permissions", None)
        if perms and (perms.administrator or perms.manage_guild or perms.manage_messages):
            return True
        await interaction.response.send_message("الأزرار دي للإداريين بس.", ephemeral=True)
        return False

    @discord.ui.button(label="تم التنفيذ", emoji="✅", style=discord.ButtonStyle.success, custom_id="shop_order:done")
    async def done(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.resolve_order(interaction, refund=False)

    @discord.ui.button(label="رفض واسترجاع العملات", emoji="❌", style=discord.ButtonStyle.danger, custom_id="shop_order:refund")
    async def refund(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.resolve_order(interaction, refund=True)


class BoxGiftView(discord.ui.View):
    """زرار «فتح» لهدية الصندوق الغامض: للمستلم بس، ودايم (بيشتغل حتى بعد إعادة تشغيل البوت)."""

    def __init__(self, cog: "Shop") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="فتح الهدية", emoji="🎁", style=discord.ButtonStyle.success, custom_id="boxgift:open")
    async def open_gift(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.open_box_gift(interaction)

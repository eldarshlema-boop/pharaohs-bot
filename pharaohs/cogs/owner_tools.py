"""أوامر الأونر: إضافة/حذف أيام الستريك، ورتب الإدارة (من غير ما يحتاجوا Administrator)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.logsetup import log
from pharaohs.utils.helpers import day_key
from pharaohs.utils.modtools import error_embed, ok_embed
from pharaohs.utils.permissions import is_power_admin
from pharaohs.utils.streak import apply_streak_nick

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


class OwnerTools(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db

    owner = app_commands.Group(
        name="owner", description="أوامر الأونر", guild_only=True,
        default_permissions=discord.Permissions(administrator=True),
    )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        guild, user = interaction.guild, interaction.user
        if guild is not None and (user.id == guild.owner_id or is_power_admin(user)):
            return True
        await interaction.response.send_message(embed=error_embed("الأمر ده للأونر بس."), ephemeral=True)
        return False

    # ───── الستريك ─────
    async def _change_streak(self, member: discord.Member, delta: int | None) -> int:
        """delta=None بيصفّر. بيرجّع الستريك الجديد."""
        gid = member.guild.id
        journey = self.bot.get_cog("Journey")
        async with journey._streak_lock:  # type: ignore[union-attr]
            row = await self.db.get_member(gid, member.id)
            today, yesterday = day_key(), day_key(1)
            last = row["streak_day"]
            current = row["streak"]
            new = 0 if delta is None else max(0, current + delta)
            # لازم يبقى «عايش» وإلا الفحص الدوري هيصفّره: نعتبر آخر تسجيل امبارح ويسجّل النهارده عادي
            if new and last not in (today, yesterday):
                last = yesterday
            await self.db.execute(
                "UPDATE members SET streak=?, best_streak=?, streak_day=? WHERE guild_id=? AND user_id=?",
                (new, max(row["best_streak"], new), last, gid, member.id),
            )
        if await apply_streak_nick(member, new) and new:
            await self.db.execute(
                "INSERT OR IGNORE INTO streak_nicks (guild_id, user_id) VALUES (?,?)", (gid, member.id)
            )
        return new

    @owner.command(name="streak_add", description="ضيف أيام ستريك لعضو")
    @app_commands.describe(member="العضو", days="عدد الأيام")
    async def streak_add(
        self, interaction: discord.Interaction, member: discord.Member, days: app_commands.Range[int, 1, 3650],
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        new = await self._change_streak(member, days)
        log.info("Streak +%s for %s by %s", days, member.id, interaction.user.id)
        await interaction.followup.send(embed=ok_embed(f"ضفت **{days}** يوم لـ {member.mention}، ستريكه دلوقتي **{new}**."), ephemeral=True)

    @owner.command(name="streak_remove", description="احذف أيام من ستريك عضو (سيب العدد فاضي = تصفير)")
    @app_commands.describe(member="العضو", days="عدد الأيام (فاضي = الكل)")
    async def streak_remove(
        self, interaction: discord.Interaction, member: discord.Member,
        days: app_commands.Range[int, 1, 3650] | None = None,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        new = await self._change_streak(member, None if days is None else -days)
        log.info("Streak -%s for %s by %s", days or "all", member.id, interaction.user.id)
        await interaction.followup.send(embed=ok_embed(f"ستريك {member.mention} بقى **{new}**."), ephemeral=True)

    # ───── رتب الإدارة (نفس قايمة /modconfig modrole) ─────
    async def _set_role(self, interaction: discord.Interaction, role: discord.Role, add: bool) -> None:
        if add and (role.is_default() or role.managed):
            await interaction.response.send_message(embed=error_embed("مينفعش الرتبة دي تبقى رتبة إدارة."), ephemeral=True)
            return
        store = self.bot.get_cog("Moderation").store  # type: ignore[union-attr]
        st = await store.settings(interaction.guild_id)
        roles = {int(r) for r in st["mod_roles"]}
        roles.add(role.id) if add else roles.discard(role.id)
        st["mod_roles"] = sorted(roles)
        await store.save_settings(interaction.guild_id, st)
        text = f"{role.mention} بقت رتبة إدارة." if add else f"شلت {role.mention} من رتب الإدارة."
        await interaction.response.send_message(embed=ok_embed(text), ephemeral=True)

    @owner.command(name="staff_add", description="ضيف رتبة إدارة (من غير Administrator)")
    async def staff_add(self, interaction: discord.Interaction, role: discord.Role) -> None:
        await self._set_role(interaction, role, True)

    @owner.command(name="staff_remove", description="شيل رتبة من رتب الإدارة")
    async def staff_remove(self, interaction: discord.Interaction, role: discord.Role) -> None:
        await self._set_role(interaction, role, False)

    @owner.command(name="staff_list", description="اعرض رتب الإدارة")
    async def staff_list(self, interaction: discord.Interaction) -> None:
        st = await self.bot.get_cog("Moderation").store.settings(interaction.guild_id)  # type: ignore[union-attr]
        text = " ".join(f"<@&{r}>" for r in st["mod_roles"]) or "مفيش رتب إدارة لسه."
        await interaction.response.send_message(embed=ok_embed(text), ephemeral=True)

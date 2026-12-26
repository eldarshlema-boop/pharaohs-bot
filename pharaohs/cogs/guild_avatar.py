"""صورة للبوت مختلفة في كل سيرفر: /botavatar

ديسكورد بيسمح للبوت يكون ليه صورة (أفاتار) خاصة بكل سيرفر، والصورة العامة بتفضل هي الافتراضية في أي سيرفر
ملوش صورة خاصة. الأمر بيشتغل على السيرفر اللي اتكتب فيه بس.
  /botavatar set   image:<صورة>  : يحط الصورة دي للبوت في السيرفر ده
  /botavatar reset               : يرجّع صورة البوت العامة في السيرفر ده
لازم Manage Server (أو أونر البوت). مفيش حاجة بتتخزّن عندنا: ديسكورد هو اللي بيحتفظ بالصورة.
"""
from __future__ import annotations

import base64
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands
from discord.http import Route

from pharaohs.logsetup import log
from pharaohs.utils.permissions import is_power_admin

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

MAX_BYTES = 8 * 1024 * 1024
ALLOWED_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}


def _guild_cooldown(interaction: discord.Interaction) -> app_commands.Cooldown | None:
    """تغيير الصورة عليه rate limit من ديسكورد، فمرة كل دقيقة لكل سيرفر."""
    return app_commands.Cooldown(1, 60.0)


class GuildAvatar(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot

    botavatar = app_commands.Group(
        name="botavatar",
        description="صورة البوت في السيرفر ده",
        default_permissions=discord.Permissions(manage_guild=True),
        guild_only=True,
    )

    @staticmethod
    def _allowed(interaction: discord.Interaction) -> bool:
        user = interaction.user
        perms = getattr(user, "guild_permissions", None)
        return bool(perms and (perms.manage_guild or perms.administrator)) or is_power_admin(user)

    async def _patch_avatar(self, guild_id: int, data_uri: str | None) -> None:
        await self.bot.http.request(
            Route("PATCH", "/guilds/{guild_id}/members/@me", guild_id=guild_id),
            json={"avatar": data_uri},
        )

    @botavatar.command(name="set", description="حط صورة للبوت في السيرفر ده بس")
    @app_commands.describe(image="الصورة (PNG / JPG / WEBP / GIF، لحد 8MB)")
    @app_commands.checks.dynamic_cooldown(_guild_cooldown, key=lambda i: i.guild_id)
    async def set_cmd(self, interaction: discord.Interaction, image: discord.Attachment) -> None:
        if not self._allowed(interaction):
            return await interaction.response.send_message(
                "الأمر ده لمن معاه صلاحية **Manage Server**.", ephemeral=True)
        ctype = (image.content_type or "").split(";")[0].strip().lower()
        if ctype not in ALLOWED_TYPES:
            return await interaction.response.send_message(
                "الملف لازم يكون صورة: PNG أو JPG أو WEBP أو GIF.", ephemeral=True)
        if image.size > MAX_BYTES:
            return await interaction.response.send_message(
                "الصورة أكبر من 8MB، صغّرها وجرب تاني.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        try:
            raw = await image.read()
            uri = f"data:{ctype};base64,{base64.b64encode(raw).decode()}"
            await self._patch_avatar(interaction.guild_id, uri)  # type: ignore[arg-type]
        except discord.HTTPException as exc:
            log.warning("guild avatar set failed in %s: %s", interaction.guild_id, exc)
            return await interaction.followup.send(
                f"ديسكورد رفض الصورة: `{exc.text or exc.status}`\n"
                "لو كانت GIF متحركة جرّب PNG أو JPG بدلها.", ephemeral=True)
        except Exception:
            log.exception("guild avatar set crashed in %s", interaction.guild_id)
            return await interaction.followup.send("حصل خطأ غير متوقع وأنا بغيّر الصورة.", ephemeral=True)
        await interaction.followup.send("اتغيّرت صورة البوت في السيرفر ده ✅ (ممكن تاخد ثواني تظهر).", ephemeral=True)

    @botavatar.command(name="reset", description="رجّع صورة البوت العامة في السيرفر ده")
    @app_commands.checks.dynamic_cooldown(_guild_cooldown, key=lambda i: i.guild_id)
    async def reset_cmd(self, interaction: discord.Interaction) -> None:
        if not self._allowed(interaction):
            return await interaction.response.send_message(
                "الأمر ده لمن معاه صلاحية **Manage Server**.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        try:
            await self._patch_avatar(interaction.guild_id, None)  # type: ignore[arg-type]
        except discord.HTTPException as exc:
            log.warning("guild avatar reset failed in %s: %s", interaction.guild_id, exc)
            return await interaction.followup.send(f"ديسكورد رفض الطلب: `{exc.text or exc.status}`", ephemeral=True)
        await interaction.followup.send("رجعت صورة البوت العامة في السيرفر ده ✅", ephemeral=True)

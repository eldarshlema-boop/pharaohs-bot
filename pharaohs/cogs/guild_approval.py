"""موافقة مالك البوت على السيرفرات: البوت مبيشتغلش في أي سيرفر جديد إلا بعد ما المالك يوافق.

- أول ما البوت يتضاف لسيرفر، بيبعت للمالك رسالة خاصة فيها زرارين (موافقة / رفض وخروج).
- لحد الموافقة: كل الأحداث (رسايل، دخول، فويس...) بتتتجاهل، وأوامر السلاش بترد برسالة إن البوت مش مفعّل.
  (الفلترة نفسها في PharaohsBot.dispatch و _tree_power_check بتستخدم is_approved من هنا.)
- أول تشغيل بعد التحديث: كل السيرفرات الموجودة بتتوافق تلقائيًا عشان مفيش حاجة تقف.
- أوامر المالك: /serverapproval list | approve | revoke
- الجدول مشترك بين البوتين (الأساسي والتاني).
"""
from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.logsetup import log
from pharaohs.utils.permissions import is_power_admin

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

_APPROVED: set[int] = set()   # مشترك بين البوتين في نفس العملية
GOLD, GREEN, RED = 0xD4AF37, 0x2ECC71, 0xE74C3C
ID_FOOTER = re.compile(r"ID:\s*(\d+)")


def is_approved(guild_id: int | None) -> bool:
    """الرسايل الخاصة (من غير سيرفر) مسموحة دايمًا."""
    return guild_id is None or guild_id in _APPROVED


class ApprovalView(discord.ui.View):
    """زرارين دايمين: السيرفر بيتحدد من الفوتر (ID: ...) في الـ embed، فنفس الـ View بيخدم كل الطلبات."""

    def __init__(self, cog: "GuildApproval") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if await self.cog.is_boss(interaction.user):
            return True
        await interaction.response.send_message("للمالك بس.", ephemeral=True)
        return False

    @staticmethod
    def _guild_id(interaction: discord.Interaction) -> int | None:
        for e in (interaction.message.embeds if interaction.message else []):
            m = ID_FOOTER.search(e.footer.text or "")
            if m:
                return int(m.group(1))
        return None

    @discord.ui.button(label="موافقة", emoji="✅", style=discord.ButtonStyle.success, custom_id="ga:ok")
    async def ok(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        gid = self._guild_id(interaction)
        if gid is None:
            await interaction.response.send_message("مش لاقي السيرفر في الرسالة.", ephemeral=True)
            return
        await self.cog.approve(gid, interaction.user.id)
        await self.cog.finish(interaction, gid, f"✅ اتوافق على السيرفر", GREEN)
        await self.cog.tell_guild(gid, "✅ مالك البوت وافق، البوت شغّال في السيرفر ده دلوقتي.")

    @discord.ui.button(label="رفض وخروج", emoji="❌", style=discord.ButtonStyle.danger, custom_id="ga:no")
    async def no(self, interaction: discord.Interaction, _button: discord.ui.Button) -> None:
        gid = self._guild_id(interaction)
        if gid is None:
            await interaction.response.send_message("مش لاقي السيرفر في الرسالة.", ephemeral=True)
            return
        await self.cog.revoke(gid)
        await self.cog.finish(interaction, gid, "❌ اترفض والبوت خرج من السيرفر", RED)
        guild = self.cog.bot.get_guild(gid)
        if guild is not None:
            try:
                await guild.leave()
            except discord.HTTPException:
                log.warning("Couldn't leave rejected guild %s", gid)


class GuildApproval(commands.Cog):
    serverapproval = app_commands.Group(name="serverapproval", description="موافقة المالك على السيرفرات",
                                        default_permissions=discord.Permissions(administrator=True))

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self._asked: set[int] = set()

    # ───── التخزين ─────
    async def cog_load(self) -> None:
        await self.bot.db.execute(
            "CREATE TABLE IF NOT EXISTS approved_guilds (guild_id INTEGER PRIMARY KEY, approved_by INTEGER, approved_at INTEGER)")
        rows = await self.bot.db.fetchall("SELECT guild_id FROM approved_guilds")
        _APPROVED.update(r["guild_id"] for r in rows)
        self.bot.add_view(ApprovalView(self))

    async def approve(self, guild_id: int, by: int | None) -> None:
        await self.bot.db.execute(
            "INSERT OR REPLACE INTO approved_guilds (guild_id, approved_by, approved_at) VALUES (?,?,?)",
            (guild_id, by, int(time.time())))
        _APPROVED.add(guild_id)
        log.info("Guild %s approved by %s", guild_id, by)

    async def revoke(self, guild_id: int) -> None:
        await self.bot.db.execute("DELETE FROM approved_guilds WHERE guild_id=?", (guild_id,))
        _APPROVED.discard(guild_id)
        self._asked.discard(guild_id)
        log.info("Guild %s approval revoked", guild_id)

    async def is_boss(self, user: discord.abc.User) -> bool:
        return is_power_admin(user) or await self.bot.is_owner(user)

    async def _owner(self) -> discord.User | discord.Member | None:
        info = await self.bot.application_info()
        return info.team.owner if info.team else info.owner

    # ───── الطلب ─────
    async def ask(self, guild: discord.Guild) -> None:
        if is_approved(guild.id) or guild.id in self._asked:
            return
        self._asked.add(guild.id)
        embed = discord.Embed(title="🆕 سيرفر جديد عايز البوت", color=GOLD,
                              description="البوت مش هيشتغل في السيرفر ده لحد ما توافق.")
        embed.add_field(name="الاسم", value=guild.name)
        embed.add_field(name="الأعضاء", value=f"{guild.member_count or 0:,}")
        embed.add_field(name="صاحب السيرفر", value=f"<@{guild.owner_id}> (`{guild.owner_id}`)", inline=False)
        embed.add_field(name="البوت", value=self.bot.user.mention if self.bot.user else "—")
        embed.set_footer(text=f"ID: {guild.id}")
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        try:
            owner = await self._owner()
            if owner is None:
                raise discord.HTTPException  # type: ignore[call-arg]
            await owner.send(embed=embed, view=ApprovalView(self))
        except Exception:
            log.warning("Couldn't DM the owner about guild %s (%s). استخدم /serverapproval approve %s", guild.name, guild.id, guild.id)
        await self.tell_guild(guild.id, "⏳ البوت محتاج موافقة مالكه عشان يشتغل هنا. الطلب اتبعت وهتتفعّل أول ما يوافق.")

    async def tell_guild(self, guild_id: int, text: str) -> None:
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            return
        me = guild.me
        channels = [guild.system_channel, *guild.text_channels]
        for ch in channels:
            if ch is not None and me is not None and ch.permissions_for(me).send_messages:
                try:
                    await ch.send(text)
                except discord.HTTPException:
                    continue
                return

    async def finish(self, interaction: discord.Interaction, gid: int, title: str, color: int) -> None:
        embed = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else discord.Embed()
        embed.title, embed.color = title, color
        await interaction.response.edit_message(embed=embed, view=None)

    # ───── الأحداث ─────
    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self.ask(guild)

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild) -> None:
        self._asked.discard(guild.id)

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self.bot.user is None:
            return
        flag = f"guild_approval_init:{self.bot.user.id}"
        if await self.bot.db.fetchone("SELECT 1 FROM meta_flags WHERE name=?", (flag,)) is None:
            # أول تشغيل بعد التحديث: السيرفرات اللي البوت فيها أصلًا بتتوافق تلقائيًا
            for g in self.bot.guilds:
                await self.approve(g.id, None)
            await self.bot.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES (?)", (flag,))
            log.info("Guild approval: %d existing guild(s) approved automatically", len(self.bot.guilds))
        for g in self.bot.guilds:   # سيرفرات اتضاف فيها والبوت مقفول
            await self.ask(g)

    # ───── أوامر المالك ─────
    async def _boss_only(self, interaction: discord.Interaction) -> bool:
        if await self.is_boss(interaction.user):
            return True
        await interaction.response.send_message("للمالك بس.", ephemeral=True)
        return False

    @serverapproval.command(name="list", description="السيرفرات اللي البوت فيها وحالة كل واحد")
    async def list_(self, interaction: discord.Interaction) -> None:
        if not await self._boss_only(interaction):
            return
        lines = [f"{'✅' if is_approved(g.id) else '⏳'} **{g.name}** `{g.id}` ({g.member_count or 0:,})"
                 for g in sorted(self.bot.guilds, key=lambda g: g.member_count or 0, reverse=True)]
        text = "\n".join(lines) or "مفيش سيرفرات."
        await interaction.response.send_message(text[:1900], ephemeral=True)

    @serverapproval.command(name="approve", description="موافقة على سيرفر بالـ ID")
    @app_commands.describe(guild_id="ID السيرفر")
    async def approve_cmd(self, interaction: discord.Interaction, guild_id: str) -> None:
        if not await self._boss_only(interaction):
            return
        if not guild_id.isdigit():
            await interaction.response.send_message("الـ ID لازم يكون أرقام.", ephemeral=True)
            return
        await self.approve(int(guild_id), interaction.user.id)
        await self.tell_guild(int(guild_id), "✅ مالك البوت وافق، البوت شغّال في السيرفر ده دلوقتي.")
        await interaction.response.send_message(f"✅ اتوافق على `{guild_id}`", ephemeral=True)

    @serverapproval.command(name="revoke", description="سحب الموافقة من سيرفر (البوت يفضل فيه بس مبيشتغلش)")
    @app_commands.describe(guild_id="ID السيرفر")
    async def revoke_cmd(self, interaction: discord.Interaction, guild_id: str) -> None:
        if not await self._boss_only(interaction):
            return
        if not guild_id.isdigit():
            await interaction.response.send_message("الـ ID لازم يكون أرقام.", ephemeral=True)
            return
        await self.revoke(int(guild_id))
        await interaction.response.send_message(f"⏸️ اتسحبت الموافقة من `{guild_id}`", ephemeral=True)

"""التخصيصات: ثيمات، إطارات، ألقاب، صور الكروت."""
from __future__ import annotations

from typing import TYPE_CHECKING

import io
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.cards.base import (
    DEFAULT_THEME,
    FRAMES,
    THEMES,
    TITLE_MAX,
    clean_custom_text,
    get_theme,
    render_limited,
)
from pharaohs.db.schema import GLOBAL_GID
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.shop.config import (
    CARD_IMAGE_COOLDOWN,
    CARD_IMAGE_MAX_BYTES,
    CARD_IMAGE_OPACITIES,
    CARD_IMAGE_REVIEW,
)
from pharaohs.shop.helpers import process_card_image
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.streak import strip_streak

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.cogs.member import MemberCommands
    from pharaohs.cogs.shop import Shop


# ═════════════════════════════ خلفيات الكارت (/background) ═════════════════════════════
class Cosmetics(commands.Cog):
    """تخصيص كارت البروفايل: الخلفية والإطار واللقب (من اللي العضو اشتراه من المتجر) + استرجاع الأسماء المؤقتة."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.nick_loop.start()

    def cog_unload(self) -> None:
        self.nick_loop.cancel()

    # ───── استرجاع الأسماء اللي اتغيرت بالمتجر بعد ما مدتها تخلص ─────
    async def restore_nick(self, gid: int, uid: int, nick: str, original: str | None, reason: str = "انتهت المدة") -> None:
        guild = self.bot.get_guild(gid)
        member = guild.get_member(uid) if guild else None
        status = "العضو مش موجود في السيرفر"
        if member is not None:
            current = member.nick or ""
            if strip_streak(current) == strip_streak(nick):   # لو غيّره بنفسه مالمسوش (رقم الستريك مش تغيير)
                try:
                    suffix = current[len(strip_streak(current)):]   # الستريك يفضل على الاسم القديم
                    base = strip_streak(original or member.global_name or member.name)
                    restored = base[: 32 - len(suffix)] + suffix if suffix else original
                    await member.edit(nick=restored, reason="انتهت مدة اسم المتجر")
                    status = "✅ اتشال ورجع الاسم القديم"
                except discord.HTTPException:
                    log.warning("Could not restore nickname for %s in %s", uid, gid)
                    status = "⚠️ معرفتش أرجّع الاسم (صلاحيات؟) راجعه يدوي"
            else:
                status = "العضو غيّر اسمه بنفسه، ماتلمسش"
        await self.db.execute("DELETE FROM member_nicks WHERE guild_id=? AND user_id=?", (gid, uid))
        shop = self.bot.get_cog("Shop")
        ch = await shop.orders_channel(guild) if (shop is not None and guild is not None) else None  # type: ignore[attr-defined]
        if ch is not None:   # بلّغ الإدارة إن الاسم المؤقت اتشال
            embed = make_embed("🔄 انتهى الاسم المخصص", f"<@{uid}> (`{uid}`)", 0x3498DB)
            embed.add_field(name="الاسم المؤقت", value=nick, inline=True)
            embed.add_field(name="رجع إلى", value=original or "اسم الحساب الأصلي", inline=True)
            embed.add_field(name="السبب", value=reason, inline=True)
            embed.add_field(name="الحالة", value=status, inline=False)
            try:
                await ch.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass

    @tasks.loop(minutes=5)
    async def nick_loop(self) -> None:
        rows = await self.db.fetchall(
            "SELECT guild_id, user_id, nick, original_nick FROM member_nicks WHERE until_ts <= ?", (int(time.time()),)
        )
        for r in rows:
            try:
                await self.restore_nick(r["guild_id"], r["user_id"], r["nick"], r["original_nick"])
            except Exception:
                log.exception("Nick restore failed")

    @nick_loop.before_loop
    async def _nick_wait(self) -> None:
        await self.bot.wait_until_ready()

    # ───── /cardimage ─────
    @app_commands.command(name="cardimage", description="ارفع صورة شفافة على كارت البروفايل والمستوى (اشتريها من المتجر)")
    @app_commands.guild_only()
    @app_commands.checks.cooldown(1, CARD_IMAGE_COOLDOWN, key=lambda i: (i.guild_id, i.user.id))
    @app_commands.describe(
        image="الصورة (PNG / JPG / WEBP / GIF متحرك حتى 5MB)",
        opacity="درجة الشفافية: كل ما قلّت بتبان أخف",
        remove="امسح صورتك من الكارت",
    )
    @app_commands.choices(opacity=[app_commands.Choice(name=f"{o}%", value=o) for o in CARD_IMAGE_OPACITIES])
    async def cardimage(
        self, interaction: discord.Interaction, image: discord.Attachment | None = None,
        opacity: app_commands.Choice[int] | None = None, remove: bool = False,
    ) -> None:
        assert interaction.guild
        gid, uid = interaction.guild.id, interaction.user.id
        row = await self.db.fetchone("SELECT image, opacity FROM member_card_images WHERE guild_id=? AND user_id=?", (GLOBAL_GID, uid))
        if row is None:
            await interaction.response.send_message("لازم تشتري **🖼️ صورة شفافة على الكارت** من `/shop` الأول 🛒", ephemeral=True)
            return
        if not CARD_AVAILABLE:
            await interaction.response.send_message("ميزة الصور مش شغّالة دلوقتي، بلّغ الإدارة.", ephemeral=True)
            return
        if remove:
            await self.db.execute("UPDATE member_card_images SET image=NULL, updated_ts=? WHERE guild_id=? AND user_id=?", (int(time.time()), GLOBAL_GID, uid))
            await interaction.response.send_message("🗑️ اتمسحت صورتك من الكارت (الميزة لسه معاك، ارفع غيرها وقت ما تحب).", ephemeral=True)
            return
        if image is None and opacity is None:
            await interaction.response.send_message(
                "ارفع صورة في خانة `image`، أو غيّر الشفافية من `opacity`." + ("" if row["image"] else "\nلسه مرفعتش صورة."), ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        if image is not None:
            if image.size > CARD_IMAGE_MAX_BYTES:
                await interaction.followup.send(f"الصورة أكبر من {CARD_IMAGE_MAX_BYTES // (1024 * 1024)}MB، صغّرها وجرب تاني.", ephemeral=True)
                return
            if (image.content_type or "").split(";")[0] not in ("image/png", "image/jpeg", "image/webp", "image/gif"):
                await interaction.followup.send("الصيغة لازم تكون PNG أو JPG أو WEBP أو GIF.", ephemeral=True)
                return
            try:
                raw = await image.read()
                processed = await render_limited(process_card_image, raw)
            except ValueError as e:
                await interaction.followup.send(f"❌ {e}", ephemeral=True)
                return
            except discord.HTTPException:
                await interaction.followup.send("معرفتش أحمّل الصورة، جرب تاني.", ephemeral=True)
                return
            await self.db.execute(
                "UPDATE member_card_images SET image=?, updated_ts=? WHERE guild_id=? AND user_id=?",
                (processed, int(time.time()), GLOBAL_GID, uid),
            )
            if CARD_IMAGE_REVIEW:   # نسخة لروم الإدارة للمراجعة
                shop: Shop = self.bot.get_cog("Shop")  # type: ignore[assignment]
                ch = await shop.orders_channel(interaction.guild)
                if ch is not None:
                    try:
                        await ch.send(
                            embed=make_embed(
                                "🖼️ صورة كارت جديدة للمراجعة",
                                f"{interaction.user.mention} (`{uid}`)\nلو مخالفة: `/shopadmin clearimage`",
                                0x3498DB,
                            ),
                            file=discord.File(io.BytesIO(processed), filename="cardimage.png" if processed[:4] == b"\x89PNG" else ("cardimage.gif" if processed[:3] == b"GIF" else "cardimage.jpg")),
                            allowed_mentions=discord.AllowedMentions.none(),
                        )
                    except discord.HTTPException:
                        pass
        if opacity is not None:
            await self.db.execute(
                "UPDATE member_card_images SET opacity=? WHERE guild_id=? AND user_id=?", (opacity.value, GLOBAL_GID, uid)
            )
        mc: MemberCommands = self.bot.get_cog("MemberCommands")  # type: ignore[assignment]
        payload = await mc.build_profile(interaction.guild, interaction.user)  # type: ignore[arg-type]
        await interaction.followup.send("✅ اتحدّث كارتك! دي معاينة بروفايلك:", ephemeral=True, **payload)

    # ───── /title ─────
    @app_commands.command(name="title", description="شوف أو غيّر لقبك على كارت البروفايل (لو اشتريت لقب من المتجر)")
    @app_commands.guild_only()
    @app_commands.describe(text="اللقب الجديد (اكتب - عشان تشيله). سيبها فاضية عشان تشوف لقبك الحالي")
    async def title(self, interaction: discord.Interaction, text: str | None = None) -> None:
        gid, uid = interaction.guild_id, interaction.user.id
        assert gid
        row = await self.db.fetchone("SELECT text, until_ts FROM member_titles WHERE guild_id=? AND user_id=?", (gid, uid))
        if not row or (row["until_ts"] != 0 and row["until_ts"] <= int(time.time())):
            await interaction.response.send_message("معندكش لقب شغال. اشتري واحد من `/shop` 🛒", ephemeral=True)
            return
        until = "للأبد" if row["until_ts"] == 0 else f"بينتهي <t:{row['until_ts']}:R>"
        if text is None:
            cur = f"**«{row['text']}»**" if row["text"] else "مفيش لقب مكتوب"
            await interaction.response.send_message(f"لقبك الحالي: {cur} ({until})", ephemeral=True)
            return
        if text.strip() == "-":
            await self.db.execute("UPDATE member_titles SET text='' WHERE guild_id=? AND user_id=?", (gid, uid))
            await interaction.response.send_message("✅ اتشال اللقب من كارتك (تقدر تكتب لقب جديد في أي وقت).", ephemeral=True)
            return
        clean, err = clean_custom_text(text, TITLE_MAX)
        if err:
            await interaction.response.send_message(f"❌ {err}", ephemeral=True)
            return
        await self.db.execute("UPDATE member_titles SET text=? WHERE guild_id=? AND user_id=?", (clean, gid, uid))
        await interaction.response.send_message(f"✅ لقبك بقى **«{clean}»** ({until}). شوفه في `/profile`", ephemeral=True)

    # ───── /frame ─────
    async def owned_frames(self, gid: int, uid: int) -> list[str]:
        rows = await self.db.fetchall("SELECT frame_key FROM member_frames WHERE guild_id=? AND user_id=?", (gid, uid))
        return [r["frame_key"] for r in rows if r["frame_key"] in FRAMES]

    @app_commands.command(name="frame", description="غيّر إطار صورة كارت البروفايل بتاعك (من اللي اشتريته)")
    @app_commands.guild_only()
    @app_commands.describe(frame="الإطار")
    async def frame(self, interaction: discord.Interaction, frame: str) -> None:
        gid, uid = interaction.guild_id, interaction.user.id
        assert gid
        owned = await self.owned_frames(gid, uid)
        if frame != "none" and frame not in owned:
            hint = "اشتري إطارات من `/shop` الأول 🛒" if not owned else "اختار من الإطارات اللي عندك."
            await interaction.response.send_message(f"معندكش الإطار ده. {hint}", ephemeral=True)
            return
        await self.db.get_member(gid, uid)
        await self.db.execute(
            "UPDATE members SET active_frame=? WHERE guild_id=? AND user_id=?", (None if frame == "none" else frame, gid, uid)
        )
        label = "من غير إطار" if frame == "none" else f"{FRAMES[frame].emoji} {FRAMES[frame].name}"
        await interaction.response.send_message(f"✅ إطار كارتك بقى **{label}**. اكتب `/profile` تشوفه!", ephemeral=True)

    @frame.autocomplete("frame")
    async def frame_autocomplete(self, interaction: discord.Interaction, current: str):
        owned = await self.owned_frames(interaction.guild_id, interaction.user.id)  # type: ignore[arg-type]
        options = [("none", "🚫 من غير إطار")] + [(k, f"{FRAMES[k].emoji} {FRAMES[k].name}") for k in owned]
        current = current.strip().lower()
        return [app_commands.Choice(name=n, value=k) for k, n in options if not current or current in n.lower()][:25]

    async def owned_themes(self, gid: int, uid: int) -> list[str]:
        rows = await self.db.fetchall(
            "SELECT theme_key FROM member_themes WHERE guild_id=? AND user_id=? ORDER BY bought_at", (gid, uid)
        )
        return [r["theme_key"] for r in rows if r["theme_key"] in THEMES]

    @app_commands.command(name="background", description="غيّر خلفية كارت البروفايل بتاعك (من اللي اشتريته)")
    @app_commands.guild_only()
    @app_commands.describe(theme="الخلفية")
    async def background(self, interaction: discord.Interaction, theme: str) -> None:
        gid, uid = interaction.guild_id, interaction.user.id
        assert gid
        owned = await self.owned_themes(gid, uid)
        if theme != "default" and theme not in owned:
            hint = "اشتري خلفيات من `/shop` الأول 🛒" if not owned else "اختار من الخلفيات اللي عندك."
            await interaction.response.send_message(f"معندكش الخلفية دي. {hint}", ephemeral=True)
            return
        t = get_theme(theme)
        await self.db.get_member(gid, uid)
        await self.db.execute(
            "UPDATE members SET active_theme=? WHERE guild_id=? AND user_id=?",
            (None if t.key == "default" else t.key, gid, uid),
        )
        await interaction.response.send_message(
            f"✅ خلفية كارتك بقت **{t.emoji} {t.name}**. اكتب `/profile` تشوفها!", ephemeral=True
        )

    @background.autocomplete("theme")
    async def background_autocomplete(self, interaction: discord.Interaction, current: str):
        owned = await self.owned_themes(interaction.guild_id, interaction.user.id)  # type: ignore[arg-type]
        options = [DEFAULT_THEME] + [THEMES[k] for k in owned]
        current = current.strip().lower()
        return [
            app_commands.Choice(name=f"{t.emoji} {t.name}", value=t.key)
            for t in options
            if not current or current in t.name.lower() or current in t.key
        ][:25]

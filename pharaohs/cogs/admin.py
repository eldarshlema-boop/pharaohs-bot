"""أوامر الإدارة /admin (بما فيها /admin ledger و /admin backup)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import time

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cogs.chain import CHAIN_ASIDE_PREFIX
from pharaohs.config.economy import ADMIN_COINS_LIMIT, COINS_ADMINS, CURRENCY_NAME
from pharaohs.config.ops import LEDGER_KEEP_DAYS, LEDGER_PAGE_SIZE
from pharaohs.db.ledger import count_ledger, fetch_ledger, format_ledger_line, net_since
from pharaohs.logsetup import log
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.helpers import get_stage
from pharaohs.utils.permissions import is_power_admin

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.cogs.botlock import BotLock
    from pharaohs.cogs.chain import SentenceChain
    from pharaohs.cogs.counting import Counting
    from pharaohs.cogs.journey import Journey
    from pharaohs.cogs.video_embed import VideoEmbed


# ═════════════════════════════ أوامر الإدارة ═════════════════════════════
class AdminCommands(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db

    @property
    def journey(self) -> Journey:
        return self.bot.get_cog("Journey")  # type: ignore[return-value]

    admin = app_commands.Group(
        name="admin",
        description="أوامر إدارة بوت الفراعنة",
        default_permissions=discord.Permissions(administrator=True),
        guild_only=True,
    )

    @admin.command(name="setup_roles", description="إنشاء أدوار المراحل لو مش موجودة")
    async def setup_roles(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        try:
            roles = await self.journey.get_stage_roles(interaction.guild)  # type: ignore[arg-type]
        except discord.Forbidden:
            await interaction.followup.send("معنديش صلاحية Manage Roles.", ephemeral=True)
            return
        listing = "\n".join(r.mention for r in roles.values())
        await interaction.followup.send(
            f"✅ أدوار المراحل جاهزة:\n{listing}\n\n"
            "⚠️ لازم رتبة البوت تكون **أعلى** من الأدوار دي في إعدادات السيرفر.",
            ephemeral=True,
        )

    @admin.command(name="addxp", description="إضافة XP لعضو")
    @app_commands.describe(member="العضو", amount="الكمية")
    async def addxp(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        amount: app_commands.Range[int, 1, 100_000],
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        await self.journey.add_xp(member, amount, interaction.channel, weekly=False)  # type: ignore[arg-type]
        row = await self.db.get_member(interaction.guild_id, member.id)  # type: ignore[arg-type]
        await interaction.followup.send(
            f"تمت إضافة **{amount:,} XP** لـ {member.mention}. إجمالي: **{row['xp']:,}**.",
            ephemeral=True,
        )

    @admin.command(name="botlock", description="منع أي بوت تاني من الكلام في روم واحد بس (الحالي أو اللي تحدده)")
    @app_commands.describe(channel="الروم اللي تقفله على البوتات (سيبه فاضي = الروم الحالي)")
    async def botlock(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        assert interaction.guild
        cog: BotLock = self.bot.get_cog("BotLock")  # type: ignore[assignment]
        target = channel or cog._target(interaction.channel)
        if target is None:
            await interaction.response.send_message("الأمر ده بيشتغل في رومات الكتابة بس.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        ok, failed = await cog.lock(target)
        note = (
            f"\n⚠️ معرفتش أمنع {failed} بوت (غالباً صلاحياتهم أعلى مني)، فرسايلهم هتتمسح تلقائي في الروم ده بس." if failed else ""
        )
        if not target.permissions_for(interaction.guild.me).manage_messages:
            note += "\n⚠️ أديني صلاحية **Manage Messages** عشان أمسح رسايل البوتات اللي بتتخطى المنع."
        await interaction.followup.send(
            f"🔒 {target.mention} بس اتقفل على البوتات. اتمنع **{ok}** بوت من الكلام فيه، وباقي الرومات زي ما هي.{note}",
            ephemeral=True,
        )

    @admin.command(name="botunlock", description="رجّع روم يسمح للبوتات تتكلم فيه تاني")
    @app_commands.describe(channel="الروم اللي تفتحه (سيبه فاضي = الروم الحالي)")
    async def botunlock(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        assert interaction.guild
        cog: BotLock = self.bot.get_cog("BotLock")  # type: ignore[assignment]
        target = channel or cog._target(interaction.channel)
        if target is None:
            await interaction.response.send_message("الأمر ده بيشتغل في رومات الكتابة بس.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        n = await cog.unlock(target)
        await interaction.followup.send(f"🔓 {target.mention} اتفتح للبوتات ({n} بوت).", ephemeral=True)

    @admin.command(name="botlocks", description="اعرض الرومات المقفولة على البوتات دلوقتي")
    async def botlocks(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        cog: BotLock = self.bot.get_cog("BotLock")  # type: ignore[assignment]
        rows = await self.bot.db.fetchall(
            "SELECT channel_id FROM bot_locked_channels WHERE guild_id=?", (interaction.guild.id,)
        )
        if not rows:
            await interaction.response.send_message("مفيش أي روم مقفول على البوتات ✅", ephemeral=True)
            return
        lines = []
        for r in rows:
            ch = interaction.guild.get_channel(r["channel_id"])
            lines.append(f"• {ch.mention}" if ch else f"• روم محذوف (`{r['channel_id']}`)")
        await interaction.response.send_message(
            "🔒 الرومات المقفولة على البوتات:\n" + "\n".join(lines)
            + "\n\nأي روم مش في القايمة دي البوتات بتتكلم فيه عادي. افتح أي روم بـ `/admin botunlock` أو الكل بـ `/admin botunlockall`.",
            ephemeral=True,
        )

    @admin.command(name="botunlockall", description="افتح كل الرومات المقفولة على البوتات في السيرفر")
    async def botunlockall(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        cog: BotLock = self.bot.get_cog("BotLock")  # type: ignore[assignment]
        await interaction.response.defer(ephemeral=True)
        rows = await self.bot.db.fetchall(
            "SELECT channel_id FROM bot_locked_channels WHERE guild_id=?", (interaction.guild.id,)
        )
        opened = 0
        for r in rows:
            ch = interaction.guild.get_channel(r["channel_id"])
            if isinstance(ch, discord.TextChannel):
                await cog.unlock(ch)
            else:  # روم اتمسح
                await self.bot.db.execute("DELETE FROM bot_locked_channels WHERE channel_id=?", (r["channel_id"],))
                cog.locked.discard(r["channel_id"])
            opened += 1
        await interaction.followup.send(f"🔓 اتفتح **{opened}** روم للبوتات.", ephemeral=True)

    @admin.command(name="addcoins", description="إضافة أو خصم عملات من عضو (رقم سالب للخصم)")
    @app_commands.describe(member="العضو", amount="الكمية (سالب للخصم)")
    async def addcoins(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        amount: app_commands.Range[int, -ADMIN_COINS_LIMIT, ADMIN_COINS_LIMIT],
    ) -> None:
        if interaction.user.name.lower() not in COINS_ADMINS:
            await interaction.response.send_message(
                "⛔ وضع وخصم العملات مخصوص لمالكي البوت بس.", ephemeral=True
            )
            return
        await interaction.response.defer(ephemeral=True)
        before = (await self.db.get_member(interaction.guild_id, member.id))["coins"]  # type: ignore[arg-type]
        after = await self.db.execute_returning(
            "UPDATE members SET coins = MAX(coins + ?, 0) WHERE guild_id=? AND user_id=? RETURNING coins",
            (amount, interaction.guild_id, member.id),
        )
        if after is not None:   # الخصم مبينزلش تحت الصفر، فبنسجّل الفرق الفعلي
            await self.db.record(
                interaction.guild_id, member.id, after["coins"] - before, after["coins"],  # type: ignore[arg-type]
                "admin_adjust", ref_user=interaction.user.id,
            )
        row = await self.db.get_member(interaction.guild_id, member.id)  # type: ignore[arg-type]
        await interaction.followup.send(
            f"تم تعديل رصيد {member.mention} بمقدار **{amount:+,}**. الرصيد الحالي: **{row['coins']:,} {CURRENCY_NAME}**.",
            ephemeral=True,
        )

    @admin.command(name="counting_set", description="حدد روم العداد (كل واحد يكتب الرقم اللي بعده بالدور)")
    @app_commands.describe(channel="الروم اللي هيبقى روم العداد")
    async def counting_set(self, interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        assert interaction.guild
        perms = channel.permissions_for(interaction.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.add_reactions
                and perms.read_message_history and perms.manage_messages):
            await interaction.response.send_message(
                f"محتاج صلاحيات (عرض الروم، إرسال رسائل، إضافة ريأكشن، قراءة السجل، **مسح الرسائل**) في {channel.mention}.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        cog: Counting = self.bot.get_cog("Counting")  # type: ignore[assignment]
        await cog.set_channel(interaction.guild.id, channel.id)
        await channel.send(
            embed=make_embed(
                "🔢 روم العداد",
                "العدّ بيبدأ من **1**! اكتب الرقم اللي بعد آخر رقم.\n\n"
                "• كل واحد يكتب **رقم واحد** وبعده لازم **حد تاني** يكتب.\n"
                "• نفس الشخص مينفعش يعد مرتين ورا بعض، لكن يقدر يرجع يعد بعد ما حد تاني يكتب.\n"
                "• لو كتبت رقم غلط (أو عدّيت مرتين ورا بعض) رسالتك بتتمسح وبيجيلك تنبيه، والعداد بيكمّل عادي.\n"
                "• الكلام العادي (اللي مش رقم) مسموح.\n\n"
                "يلا ابدأوا: اكتبوا **1** 🚀",
            )
        )
        await interaction.followup.send(f"✅ {channel.mention} بقى روم العداد.", ephemeral=True)

    @admin.command(name="counting_off", description="إيقاف روم العداد")
    async def counting_off(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        cog: Counting = self.bot.get_cog("Counting")  # type: ignore[assignment]
        done = await cog.disable(interaction.guild.id)
        await interaction.response.send_message(
            "✅ روم العداد اتوقف." if done else "مفيش روم عداد متحدد أصلًا.", ephemeral=True
        )

    @admin.command(name="counting_reset", description="رجّع العداد لصفر (الرقم القياسي بيفضل محفوظ)")
    async def counting_reset(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        cog: Counting = self.bot.get_cog("Counting")  # type: ignore[assignment]
        done = await cog.reset(interaction.guild.id)
        await interaction.response.send_message(
            "✅ العداد رجع لصفر، ابدأوا من 1." if done else "مفيش روم عداد متحدد أصلًا.", ephemeral=True
        )

    @admin.command(name="video_embed", description="تشغيل/إيقاف تضمين فيديوهات المنصات (تيك توك، إنستجرام، X...) في السيرفر")
    @app_commands.describe(enabled="شغّل الميزة ولا اقفلها")
    async def video_embed(self, interaction: discord.Interaction, enabled: bool) -> None:
        assert interaction.guild
        cog: VideoEmbed = self.bot.get_cog("VideoEmbed")  # type: ignore[assignment]
        await cog.set_enabled(interaction.guild.id, enabled)
        await interaction.response.send_message(
            "✅ تضمين الفيديوهات اشتغل." if enabled else "⏸️ تضمين الفيديوهات اتقفل في السيرفر ده.", ephemeral=True
        )

    @admin.command(name="video_test", description="اختبر لينك فيديو وشوف كل مسار خد كام ثانية ولو فشل ليه (تشخيص)")
    @app_commands.describe(url="لينك الفيديو (تيك توك، إنستجرام...)")
    async def video_test(self, interaction: discord.Interaction, url: str) -> None:
        assert interaction.guild
        cog: VideoEmbed = self.bot.get_cog("VideoEmbed")  # type: ignore[assignment]
        await interaction.response.defer(ephemeral=True, thinking=True)
        text = await cog.diagnose(url.strip(), interaction.guild)
        await interaction.followup.send(f"```\n{text[:1800]}\n```", ephemeral=True)

    @admin.command(name="streak_preview", description="شوف كروت روم الستريك دلوقتي (ليك بس ومن غير منشن)")
    @app_commands.choices(kind=[
        app_commands.Choice(name="يوم جديد", value="new"),
        app_commands.Choice(name="تنبيه", value="reminder"),
        app_commands.Choice(name="آخر تنبيه", value="final"),
    ])
    async def streak_preview(self, interaction: discord.Interaction, kind: app_commands.Choice[str]) -> None:
        assert interaction.guild
        await interaction.response.defer(ephemeral=True)
        cog = self.bot.get_cog("StreakRoom")
        text, file = await cog.preview(interaction.guild, interaction.user, kind.value)  # type: ignore[union-attr]
        await interaction.followup.send(text, file=file, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @admin.command(name="chain_set", description="حدد روم جملة ورا جملة (كل جملة تبدأ بآخر حرف في اللي قبلها)")
    @app_commands.describe(channel="الروم اللي هيبقى روم جملة ورا جملة")
    async def chain_set(self, interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        assert interaction.guild
        perms = channel.permissions_for(interaction.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.add_reactions
                and perms.read_message_history and perms.manage_messages):
            await interaction.response.send_message(
                f"محتاج صلاحيات (عرض الروم، إرسال رسائل، إضافة ريأكشن، قراءة السجل، **مسح الرسائل**) في {channel.mention}.",
                ephemeral=True,
            )
            return
        await interaction.response.defer(ephemeral=True)
        cog: SentenceChain = self.bot.get_cog("SentenceChain")  # type: ignore[assignment]
        await cog.set_channel(interaction.guild.id, channel.id)
        await channel.send(
            embed=make_embed(
                "🔤 جملة ورا جملة",
                "اكتب جملة، واللي بعدك لازم يبدأ جملته **بآخر حرف** في جملتك!\n\n"
                "• الجملة كلمتين على الأقل.\n"
                "• نفس الشخص مينفعش يكتب جملتين ورا بعض، لكن يقدر يرجع بعد ما حد تاني يكتب.\n"
                "• لو الجملة مش بتبدأ بالحرف الصح (أو متكررة) رسالتك بتتمسح وبيجيلك تنبيه والسلسلة بتكمّل.\n"
                "• التشكيل والعلامات والإيموجي مش بتتحسب، والهمزات (أ إ آ) = ا، والتاء المربوطة (ة) تكمّل بـ ه أو ت، والألف المقصورة (ى) تكمّل بـ ي أو ا.\n"
                f"• عايز تتكلم من غير ما تدخل السلسلة؟ ابدأ رسالتك بـ `{CHAIN_ASIDE_PREFIX}`.\n\n"
                "يلا ابدأوا بأي جملة 🚀",
            )
        )
        await cog.refresh_status(channel, cog.state[channel.id])
        await interaction.followup.send(f"✅ {channel.mention} بقى روم جملة ورا جملة.", ephemeral=True)

    @admin.command(name="chain_off", description="إيقاف روم جملة ورا جملة")
    async def chain_off(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        cog: SentenceChain = self.bot.get_cog("SentenceChain")  # type: ignore[assignment]
        done = await cog.disable(interaction.guild.id)
        await interaction.response.send_message(
            "✅ روم جملة ورا جملة اتوقف." if done else "مفيش روم متحدد أصلًا.", ephemeral=True
        )

    @admin.command(name="chain_reset", description="ابدأ سلسلة جديدة في جملة ورا جملة (الرقم القياسي بيفضل)")
    async def chain_reset(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        cog: SentenceChain = self.bot.get_cog("SentenceChain")  # type: ignore[assignment]
        await interaction.response.defer(ephemeral=True)
        cid = await cog.reset(interaction.guild.id)
        if cid is None:
            await interaction.followup.send("مفيش روم متحدد أصلًا.", ephemeral=True)
            return
        ch = interaction.guild.get_channel(cid)
        if isinstance(ch, discord.TextChannel):
            await cog.refresh_status(ch, cog.state[cid])
        await interaction.followup.send("✅ بدأت سلسلة جديدة.", ephemeral=True)

    @admin.command(name="resetmember", description="تصفير بيانات عضو بالكامل")
    @app_commands.describe(member="العضو")
    async def resetmember(self, interaction: discord.Interaction, member: discord.Member) -> None:
        await interaction.response.defer(ephemeral=True)
        gid, uid = interaction.guild_id, member.id
        for table in ("members", "badges", "missions", "member_themes", "weekly_xp", "member_titles", "member_frames"):
            await self.db.execute(f"DELETE FROM {table} WHERE guild_id=? AND user_id=?", (gid, uid))
        await self.db.execute(
            "DELETE FROM ambassador_log WHERE guild_id=? AND helper_id=?", (gid, uid)
        )
        await self.journey.sync_roles(member, get_stage(0))
        await interaction.followup.send(f"تم تصفير بيانات {member.mention}.", ephemeral=True)

    @admin.command(name="stats", description="إحصائيات البوت في السيرفر")
    async def stats(self, interaction: discord.Interaction) -> None:
        gid = interaction.guild_id
        total = await self.db.fetchone(
            "SELECT COUNT(*) AS c, COALESCE(SUM(xp),0) AS xp, COALESCE(SUM(messages),0) AS m "
            "FROM members WHERE guild_id=? AND user_id<>?",
            (gid, self.db.treasury_id or 0),
        )
        done = await self.db.fetchone(
            "SELECT COUNT(*) AS c FROM missions WHERE guild_id=? AND done=1", (gid,)
        )
        embed = make_embed("📊 إحصائيات الفراعنة")
        embed.add_field(name="أعضاء في الرحلة", value=f"{total['c']:,}")  # type: ignore[index]
        embed.add_field(name="إجمالي XP", value=f"{total['xp']:,}")  # type: ignore[index]
        embed.add_field(name="رسائل محسوبة", value=f"{total['m']:,}")  # type: ignore[index]
        embed.add_field(name="مهام اتكملت", value=f"{done['c']:,}")  # type: ignore[index]
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ───── سجل الفلوس + النسخ الاحتياطي (للأونر بس) ─────
    @admin.command(name="ledger", description="سجل حركة فلوس عضو: كسب وخسارة وسبب كل حركة (لأونر البوت)")
    @app_commands.describe(member="العضو", count="عدد الحركات في الصفحة", page="رقم الصفحة (1 = الأحدث)")
    async def ledger(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        count: app_commands.Range[int, 5, 25] = LEDGER_PAGE_SIZE,
        page: app_commands.Range[int, 1, 500] = 1,
    ) -> None:
        if not is_power_admin(interaction.user):
            await interaction.response.send_message("FUCK U BITCH", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        gid = interaction.guild_id
        row = await self.db.get_member(gid, member.id)  # type: ignore[arg-type]
        total = await count_ledger(self.db, gid, member.id)  # type: ignore[arg-type]
        rows = await fetch_ledger(self.db, gid, member.id, limit=count, offset=(page - 1) * count)  # type: ignore[arg-type]
        day_net = await net_since(self.db, gid, member.id, int(time.time()) - 86400)  # type: ignore[arg-type]
        pages = max(1, -(-total // count))
        if rows:
            body = "\n".join(format_ledger_line(r) for r in rows)
        else:
            body = "مفيش حركات متسجّلة للعضو ده في الصفحة دي."
        embed = make_embed(
            f"📒 سجل فلوس {member.display_name}",
            body,
            fields=[
                ("👛 المحفظة", money(row["coins"]), True),
                ("🏦 البنك", money(row["bank"]), True),
                ("🕒 صافي آخر 24 ساعة", f"{day_net:+,} {CURRENCY_NAME}", True),
            ],
            footer=f"صفحة {min(page, pages)} من {pages} • {total:,} حركة (بيتحفظ آخر {LEDGER_KEEP_DAYS} يوم)",
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @admin.command(name="backup", description="نسخة احتياطية من الداتابيز دلوقتي وتتبعت لأونر البوت")
    async def backup_now(self, interaction: discord.Interaction) -> None:
        if not is_power_admin(interaction.user):
            await interaction.response.send_message("FUCK U BITCH", ephemeral=True)
            return
        cog = self.bot.get_cog("Backup")
        if cog is None:
            await interaction.response.send_message("النسخ الاحتياطي مش شغال.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            result = await cog.run_backup(send=True)  # type: ignore[attr-defined]
        except Exception as exc:
            log.exception("Manual database backup failed")
            await interaction.followup.send(f"❌ النسخة فشلت: `{exc}`", ephemeral=True)
            return
        sent = f"اتبعتت لـ {', '.join(f'<@{i}>' for i in result.sent_to)}." if result.sent_to else (result.note or "مش متبعتة.")
        await interaction.followup.send(
            f"✅ نسخة احتياطية جاهزة: `{result.path.name}` ({result.size / 1024 / 1024:.1f} MB)\n{sent}",
            ephemeral=True,
        )

"""تتبع الدعوات ومكافآتها."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.utils.guild_settings import announce_channel
from pharaohs.logsetup import log
from pharaohs.utils.announce import announce
from pharaohs.utils.embeds import make_embed
from pharaohs.utils.helpers import day_key

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.cogs.journey import Journey


# ═════════════════════════════ الدعوات (ادعو أصحابك وخد XP) ═════════════════════════════
INVITE_XP = 100                    # XP لكل عضو جديد يدخل عن طريقك


INVITE_MIN_ACCOUNT_AGE_DAYS = 3    # عمر حساب المدعو الأدنى عشان الدعوة تتحسب (ضد الحسابات الوهمية)


INVITE_MAX_REWARDS_PER_DAY = 15    # أقصى عدد دعوات بتتكافأ في اليوم للعضو الواحد


INVITE_REMINDER_HOURS = 24         # البوت يفكّرهم بالدعوات كل كام ساعة (0 = من غير تذكير)


INVITE_ANNOUNCE = True             # إعلان في روم الرحلة لما حد يدعو واحد


def pick_invite(old: dict[str, tuple[int, int | None]], new: dict[str, tuple[int, int | None]]) -> str | None:
    """بتقارن لقطتين من الدعوات وبترجع كود الدعوة اللي اتستخدمت (أو None لو مش واضحة)."""
    cands = [c for c, (uses, _) in new.items() if uses > old.get(c, (0, None))[0]]
    if not cands:  # دعوة لمرة واحدة بتتمسح بعد الاستخدام
        cands = [c for c in old if c not in new]
    return cands[0] if len(cands) == 1 else None


class Invites(commands.Cog):
    """بيتتبع مين دعا مين: /invite لينكك الخاص • /invites إحصائياتك • XP عن كل عضو جديد.
    محتاج للبوت صلاحيتين: Manage Server (يشوف الدعوات) و Create Invite (يعمل اللينكات)."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.cache: dict[int, dict[str, tuple[int, int | None]]] = {}
        self._skip_first = True
        if INVITE_REMINDER_HOURS > 0:
            self.reminder_loop.change_interval(hours=INVITE_REMINDER_HOURS)
            self.reminder_loop.start()

    def cog_unload(self) -> None:
        self.reminder_loop.cancel()

    @property
    def journey(self) -> Journey:
        return self.bot.get_cog("Journey")  # type: ignore[return-value]

    # ───── لقطة الدعوات ─────
    async def _snapshot(self, guild: discord.Guild) -> dict[str, tuple[int, int | None]] | None:
        try:
            invites = await guild.invites()
        except (discord.Forbidden, discord.HTTPException):
            return None
        return {i.code: (i.uses or 0, i.inviter.id if i.inviter else None) for i in invites}

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        for guild in self.bot.guilds:
            snap = await self._snapshot(guild)
            if snap is None:
                log.warning("Invites: missing Manage Server permission in guild %s (invite tracking off)", guild.id)
            else:
                self.cache[guild.id] = snap

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        snap = await self._snapshot(guild)
        if snap is not None:
            self.cache[guild.id] = snap

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite) -> None:
        if invite.guild is None:
            return
        self.cache.setdefault(invite.guild.id, {})[invite.code] = (
            invite.uses or 0, invite.inviter.id if invite.inviter else None
        )

    # ───── تسجيل الدعوة ─────
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            return
        guild = member.guild
        old = self.cache.get(guild.id)
        new = await self._snapshot(guild)
        if new is None:
            return
        self.cache[guild.id] = new
        if old is None:
            return
        code = pick_invite(old, new)
        if code is None:
            return
        link = await self.db.fetchone(
            "SELECT owner_id FROM invite_links WHERE guild_id=? AND code=?", (guild.id, code)
        )
        owner_id = link["owner_id"] if link else (new.get(code) or old.get(code) or (0, None))[1]
        if not owner_id or owner_id == member.id or owner_id == getattr(self.bot.user, "id", 0):
            return
        await self._record(guild, member, owner_id, code)

    async def _record(self, guild: discord.Guild, member: discord.Member, owner_id: int, code: str) -> None:
        inviter = guild.get_member(owner_id)
        today = day_key()
        age_ok = (discord.utils.utcnow() - member.created_at).days >= INVITE_MIN_ACCOUNT_AGE_DAYS
        used = await self.db.fetchone(
            "SELECT COUNT(*) AS c FROM invite_log WHERE guild_id=? AND inviter_id=? AND day=? AND rewarded=1",
            (guild.id, owner_id, today),
        )
        reward = bool(inviter) and age_ok and (used["c"] if used else 0) < INVITE_MAX_REWARDS_PER_DAY
        # PRIMARY KEY (guild, invited): اللي يخرج ويرجع مبيتكافأش تاني
        inserted = await self.db.execute(
            "INSERT OR IGNORE INTO invite_log (guild_id, invited_id, inviter_id, code, rewarded, day) VALUES (?,?,?,?,?,?)",
            (guild.id, member.id, owner_id, code, int(reward), today),
        )
        if inserted <= 0 or not reward or inviter is None:
            return
        await self.db.get_member(guild.id, owner_id)
        await self.db.execute(
            "UPDATE members SET invites = invites + 1 WHERE guild_id=? AND user_id=?", (guild.id, owner_id)
        )
        await self.journey.add_xp(inviter, INVITE_XP, None, weekly=False)
        if INVITE_ANNOUNCE:
            row = await self.db.get_member(guild.id, owner_id)
            embed = make_embed(
                "📨 دعوة جديدة نجحت!",
                f"{inviter.mention} دعا {member.mention} للسيرفر وكسب **+{INVITE_XP} XP** 🏺\n"
                f"إجمالي دعواته: **{row['invites']:,}** • عايز تكسب زيه؟ اكتب `/invite`",
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            await announce(guild, embed, content=inviter.mention, users=[inviter])

    # ───── اللينك الشخصي ─────
    @staticmethod
    def _invite_channel(guild: discord.Guild) -> Any:
        me = guild.me
        cands: list[Any] = []
        cands.append(announce_channel(guild))
        cands += [guild.system_channel, guild.rules_channel, *guild.text_channels]
        for ch in cands:
            if ch is not None and hasattr(ch, "create_invite") and ch.permissions_for(me).create_instant_invite:
                return ch
        return None

    async def _personal_link(self, guild: discord.Guild, user: discord.abc.User) -> str | None:
        row = await self.db.fetchone(
            "SELECT code FROM invite_links WHERE guild_id=? AND owner_id=? ORDER BY rowid DESC LIMIT 1",
            (guild.id, user.id),
        )
        if row:
            snap = self.cache.get(guild.id)
            if snap is None:
                snap = await self._snapshot(guild)
                if snap is not None:
                    self.cache[guild.id] = snap
            if snap is None or row["code"] in snap:
                return f"https://discord.gg/{row['code']}"
        channel = self._invite_channel(guild)
        if channel is None:
            return None
        try:
            inv = await channel.create_invite(
                max_age=0, max_uses=0, unique=True, reason=f"الفراعنة: لينك دعوة شخصي لـ {user}"
            )
        except (discord.Forbidden, discord.HTTPException):
            return None
        await self.db.execute(
            "INSERT OR REPLACE INTO invite_links (guild_id, code, owner_id) VALUES (?,?,?)",
            (guild.id, inv.code, user.id),
        )
        self.cache.setdefault(guild.id, {})[inv.code] = (0, getattr(self.bot.user, "id", None))
        return inv.url

    async def _stats(self, guild: discord.Guild, user_id: int) -> tuple[int, int, list[int]]:
        rows = await self.db.fetchall(
            "SELECT invited_id, rewarded FROM invite_log WHERE guild_id=? AND inviter_id=? ORDER BY rowid DESC",
            (guild.id, user_id),
        )
        total = len(rows)
        active = sum(1 for r in rows if guild.get_member(r["invited_id"]) is not None)
        return total, active, [r["invited_id"] for r in rows]

    @app_commands.command(name="invite", description="لينك دعوتك الخاص: ادعو أصحابك وخد XP عن كل واحد")
    @app_commands.guild_only()
    async def invite(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        await interaction.response.defer(ephemeral=True)
        url = await self._personal_link(interaction.guild, interaction.user)
        if url is None:
            await interaction.followup.send(
                "معرفتش أعمل لينك دعوة 😕 اطلب من الإدارة تدّي البوت صلاحيتي **Create Invite** و **Manage Server**.",
                ephemeral=True,
            )
            return
        row = await self.db.get_member(interaction.guild.id, interaction.user.id)
        embed = make_embed(
            "📨 لينك دعوتك الخاص",
            f"{url}\n\nعن كل عضو جديد يدخل بلينكك هتاخد **+{INVITE_XP} XP** 🏺\n"
            f"أنا بشوف مين دخل عن طريقك لوحدي، ومش محتاج تعمل حاجة غير إنك تبعت اللينك لأصحابك.",
        )
        embed.add_field(name="📊 دعواتك لحد دلوقتي", value=f"**{row['invites']:,}** دعوة • اكتب `/invites` للتفاصيل", inline=False)
        embed.set_footer(
            text=f"الحساب لازم يكون عمره {INVITE_MIN_ACCOUNT_AGE_DAYS} أيام على الأقل • أقصى {INVITE_MAX_REWARDS_PER_DAY} دعوة بتتكافأ في اليوم • اللي يخرج ويرجع مبيتحسبش تاني"
        )
        await interaction.followup.send(embed=embed, ephemeral=True)

    @app_commands.command(name="invites", description="شوف مين دعيته للسيرفر وكسبت كام XP")
    @app_commands.guild_only()
    @app_commands.describe(member="العضو (اختياري)")
    async def invites(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        assert interaction.guild
        target = member or interaction.user
        row = await self.db.get_member(interaction.guild.id, target.id)
        total, active, ids = await self._stats(interaction.guild, target.id)
        embed = make_embed(f"📨 دعوات {target.display_name}", "")
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="✅ دعوات اتكافأ عليها", value=f"**{row['invites']:,}**", inline=True)
        embed.add_field(name="👥 إجمالي اللي دخلوا بلينكه", value=f"**{total:,}**", inline=True)
        embed.add_field(name="🏠 لسه في السيرفر", value=f"**{active:,}**", inline=True)
        embed.add_field(name="⭐ XP من الدعوات", value=f"**{row['invites'] * INVITE_XP:,} XP**", inline=True)
        if ids:
            lines = [f"<@{i}>" + ("" if interaction.guild.get_member(i) else " (سابوا)") for i in ids[:10]]
            embed.add_field(name="🆕 آخر اللي دعاهم", value="\n".join(lines), inline=False)
        if target.id == interaction.user.id:
            embed.set_footer(text=f"اكتب /invite تاخد لينكك الخاص • +{INVITE_XP} XP عن كل واحد")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ───── تذكير دوري ─────
    @tasks.loop(hours=24)
    async def reminder_loop(self) -> None:
        if self._skip_first:  # مبنبعتش تذكير أول ما البوت يشتغل
            self._skip_first = False
            return
        for guild in list(self.bot.guilds):
            try:
                rows = await self.db.fetchall(
                    "SELECT user_id, invites FROM members WHERE guild_id=? AND invites>0 ORDER BY invites DESC LIMIT 10",
                    (guild.id,),
                )
                embed = make_embed(
                    "📨 ادعو أصحابك وخد XP زيادة!",
                    f"عن كل صاحب تدعيه وينضم للسيرفر هتاخد **+{INVITE_XP} XP** 🏺\n"
                    "اكتب `/invite` تاخد لينكك الخاص، وأنا هشوف مين دخل عن طريقك وأحسبهالك.\n"
                    "وتقدر تتابع دعواتك بـ `/invites`",
                )
                top = [(guild.get_member(r["user_id"]), r["invites"]) for r in rows]
                top = [(m, n) for m, n in top if m is not None][:3]
                if top:
                    medals = ["🥇", "🥈", "🥉"]
                    embed.add_field(
                        name="🏆 أكتر ناس دعت",
                        value="\n".join(f"{medals[i]} {m.mention} — **{n:,}** دعوة" for i, (m, n) in enumerate(top)),
                        inline=False,
                    )
                await announce(guild, embed)
            except Exception:
                log.exception("Invite reminder failed for guild %s", guild.id)

    @reminder_loop.before_loop
    async def _before_reminder(self) -> None:
        await self.bot.wait_until_ready()

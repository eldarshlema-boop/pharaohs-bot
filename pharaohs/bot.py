"""كلاس البوت PharaohsBot (التشغيل والإيقاف، تحميل الكوجات، مزامنة الأوامر) ودالة main()."""
from __future__ import annotations

import asyncio
import glob
import importlib.util
import math
import os
import shutil
import subprocess
import sys
import sysconfig
import time
from typing import Any

# تسطيب وتحديث مكتبات الأغاني مع كل تشغيل، وتجهيز deno و ffmpeg (لازم قبل تحميل الكوجات)
if os.getenv("MUSIC_ENABLED", "1").strip() != "0":
    try:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-U",
             "discord.py[voice]==2.7.1", "yt-dlp[default]", "deno", "static-ffmpeg", "PyNaCl", "davey>=0.1.7,<0.2", "av"],
            check=True, timeout=300,
        )
    except Exception as e:
        print(f"music packages install failed: {e}")
    os.environ["PATH"] += os.pathsep + sysconfig.get_path("scripts")   # عشان yt-dlp يلاقي deno
    if not shutil.which("ffmpeg"):
        try:
            import static_ffmpeg
            static_ffmpeg.add_paths()
        except Exception as e:
            print(f"ffmpeg setup failed: {e}")

# الوضع الخفيف مقفول: ffmpeg بيحوّل الصوت والتحكم فيه بيشتغل (لازم قبل تحميل music_extras). MUSIC_LIGHT=1 يرجّعه
os.environ.setdefault("MUSIC_LIGHT", "0")

import discord
from discord import app_commands
from discord.ext import commands

# تحميل libopus: من السيرفر لو موجودة، وإلا النسخة اللي جوه مكتبة av (PyAV)
if not discord.opus.is_loaded():
    _libs = ["libopus.so.0", "opus"]
    _av = importlib.util.find_spec("av")
    if _av and _av.origin:
        _libs += glob.glob(os.path.join(os.path.dirname(_av.origin), "..", "av.libs", "libopus*.so*"))
    for _lib in _libs:
        try:
            discord.opus.load_opus(_lib)
            print(f"opus loaded: {_lib}", flush=True)
            break
        except OSError:
            pass
    else:
        print("opus NOT loaded", flush=True)

from pharaohs.cards.base import ensure_fonts
from pharaohs.cogs.admin import AdminCommands
from pharaohs.cogs.afk import AFK, DMClearView
from pharaohs.cogs.ai_chat import AIChat
from pharaohs.cogs.ai_memory import AIMemory
from pharaohs.cogs.ai_persona import AIPersona
from pharaohs.cogs.backup import Backup
from pharaohs.cogs.bank import Bank
from pharaohs.cogs.birthdays import Birthdays
from pharaohs.cogs.botlock import BotLock
from pharaohs.cogs.brain_solo import BrainSolo
from pharaohs.cogs.chain import SentenceChain
from pharaohs.cogs.cosmetics import Cosmetics
from pharaohs.cogs.counting import Counting
from pharaohs.cogs.economy import Economy
from pharaohs.cogs.error_reporter import ErrorReporter, attach_loop_error_handlers
from pharaohs.cogs.events import EventJoinView, Events
from pharaohs.cogs.farm import Farm
from pharaohs.cogs.games import Games
from pharaohs.cogs.dashboard import Dashboard
from pharaohs.cogs.guild_approval import GuildApproval, is_approved
from pharaohs.cogs.music import Music
from pharaohs.cogs.guild_avatar import GuildAvatar
from pharaohs.cogs.group_games import GroupGames
from pharaohs.cogs.heist import Heist
from pharaohs.cogs.help import HelpCommand
from pharaohs.cogs.history import History
from pharaohs.cogs.invest import Invest
from pharaohs.cogs.invites import Invites
from pharaohs.cogs.invite_stats import InviteStats
from pharaohs.cogs.journey import Journey
from pharaohs.cogs.kingdoms import Kingdoms
from pharaohs.cogs.logs import Logs
from pharaohs.cogs.member import MemberCommands
from pharaohs.cogs.moderation import Moderation
from pharaohs.cogs.automod import AutoMod
from pharaohs.cogs.assistant import Assistant
from pharaohs.cogs.autoroles import AutoRoles
from pharaohs.cogs.command_settings import CommandSettings
from pharaohs.cogs.slowmode import Slowmode
from pharaohs.cogs.server_features import ServerFeatures
from pharaohs.cogs.modconfig import ModConfig
from pharaohs.cogs.text_shortcuts import TextShortcuts
from pharaohs.cogs.shop import Shop
from pharaohs.cogs.server_improver import ServerImprover
from pharaohs.cogs.salary import Salary
from pharaohs.cogs.server_setup import ServerSetup, bot_invite_url
from pharaohs.cogs.triggers import Triggers
from pharaohs.cogs.shortcuts import Shortcuts
from pharaohs.cogs.status import StatusRotator
from pharaohs.cogs.streak_room import StreakRoom
from pharaohs.cogs.owner_tools import OwnerTools
from pharaohs.cogs.arcade import Arcade
from pharaohs.cogs.bot_ad import BotAd
from pharaohs.cogs.bot_presence import BotPresence
from pharaohs.cogs.top import TopCommand
from pharaohs.cogs.video_embed import VideoEmbed

from pharaohs.cogs.ticket_ai import TicketAI
from pharaohs.cogs.tickets import Tickets
from pharaohs.cogs.weekly_board import WeeklyHonorBoard
from pharaohs.cogs.weekly import WeeklyDraw, WeeklyRewards
from pharaohs.config.core import (
    BOT_BIO_ENABLED,
    DB_PATH,
    DEV_GUILD_ID,
    POWER_OFF_CMD,
    POWER_ON_CMD,
    TOKEN,
    build_bot_bio,
)
from pharaohs.db.database import Database
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.shop.views import BoxGiftView, ShopOrderView
from pharaohs.utils import guild_settings
from pharaohs.utils.embeds import _EMBED_ICON
from pharaohs.utils.permissions import is_power_admin
from pharaohs.utils import live_settings


# ───── رد آمن: لو رسالة العضو اتمسحت قبل ما البوت يرد، يبعت الرسالة عادي بدل ما يطلع 400 "Unknown message" ─────
async def _safe_reply(self: discord.Message, content: Any = None, **kwargs: Any) -> discord.Message:
    kwargs.setdefault("reference", self.to_reference(fail_if_not_exists=False))
    return await self.channel.send(content, **kwargs)


discord.Message.reply = _safe_reply  # type: ignore[method-assign]


# ───── حماية أونرات البوت: البوت ميقدرش يطردهم أو يحظرهم من أي أمر (إدارة، AutoMod، مساعد AI، داشبورد) ─────
_raw_kick = discord.Guild.kick
_raw_ban = discord.Guild.ban
_raw_bulk_ban = discord.Guild.bulk_ban


def _is_protected(guild: discord.Guild, user: Any) -> bool:
    return user.id in live_settings.protected_ids() or is_power_admin(guild.get_member(user.id) or user)


def _refuse(user: Any) -> discord.Forbidden:
    """نفس خطأ نقص الصلاحيات، عشان الأكواد الموجودة تتعامل معاه عادي."""
    log.warning("Blocked kick/ban of protected owner %s", user.id)
    response: Any = type("Response", (), {"status": 403, "reason": "Forbidden"})()
    return discord.Forbidden(response, "مينفعش أطرد أو أحظر أونر البوت")


async def _safe_kick(self: discord.Guild, user: Any, *args: Any, **kwargs: Any) -> None:
    if _is_protected(self, user):
        raise _refuse(user)
    await _raw_kick(self, user, *args, **kwargs)


async def _safe_ban(self: discord.Guild, user: Any, *args: Any, **kwargs: Any) -> None:
    if _is_protected(self, user):
        raise _refuse(user)
    await _raw_ban(self, user, *args, **kwargs)


async def _safe_bulk_ban(self: discord.Guild, users: Any, *args: Any, **kwargs: Any) -> Any:
    users = list(users)
    allowed = [u for u in users if not _is_protected(self, u)]
    if users and not allowed:
        raise _refuse(users[0])
    return await _raw_bulk_ban(self, allowed, *args, **kwargs)


discord.Guild.kick = _safe_kick  # type: ignore[method-assign]      # Member.kick بيعدّي من هنا
discord.Guild.ban = _safe_ban  # type: ignore[method-assign]        # Member.ban بيعدّي من هنا
discord.Guild.bulk_ban = _safe_bulk_ban  # type: ignore[method-assign]



# أحداث الاتصال بتفضل شغالة حتى لما البوت متوقف (عشان يفضل متصل ويسمع ^rn)
_POWER_ALWAYS_EVENTS = ("ready", "connect", "disconnect", "resumed", "shard_", "socket_", "guild_available",
                        "guild_unavailable", "error", "guild_join", "guild_remove")


COMMAND_SLOWMODE = 10.0   # ثواني بين كل أمر والتاني للعضو الواحد

class PharaohsBot(commands.Bot):
    def __init__(self, db: Database, primary: PharaohsBot | None = None) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
        )
        self.db = db               # قاعدة بيانات واحدة مشتركة بين البوتين (main هو اللي بيفتحها ويقفلها)
        self.primary = primary     # None = البوت الأساسي، غير كده = البوت التاني
        self.powered = True   # False = البوت متوقف (^sp) لحد ما أونر البوت يكتب ^rn
        self._pruned = False  # مسح الأوامر القديمة بيتعمل مرة واحدة في كل تشغيل

    async def on_message(self, message: discord.Message) -> None:
        """مفيش أوامر بريفكس: من غير كده منشن البوت بكلام بيطلع CommandNotFound. ليسنرز الكوجز شغالة عادي."""

    _last_cmd: dict[int, float] = {}   # آخر أمر لكل عضو (للسلو مود)

    # ───── تشغيل / إيقاف البوت (للإدارة بس) ─────
    def dispatch(self, event_name: str, /, *args: Any, **kwargs: Any) -> None:
        """كل الأحداث بتعدّي من هنا: ^rn و^sp بيتنفّذوا، ولو البوت متوقف بنرمي أي حدث تاني (رسايل، ريأكشن، فويس، دخول...)."""
        if self._handled_by_primary(event_name, args):
            return
        if event_name == "message" and args and self._power_command(args[0]):
            return
        if not self.powered and not event_name.startswith(_POWER_ALWAYS_EVENTS):
            return
        if not event_name.startswith(_POWER_ALWAYS_EVENTS) and not is_approved(self._event_guild_id(args)):
            return   # سيرفر لسه مواقفش عليه المالك: كل أحداثه بتتتجاهل
        super().dispatch(event_name, *args, **kwargs)

    @staticmethod
    def _event_guild_id(args: tuple[Any, ...]) -> int | None:
        if not args:
            return None
        obj = args[0]
        if isinstance(obj, discord.Guild):
            return obj.id
        return getattr(getattr(obj, "guild", None), "id", None) or getattr(obj, "guild_id", None)

    def _handled_by_primary(self, event_name: str, args: tuple[Any, ...]) -> bool:
        """في السيرفر اللي فيه البوتين: الأساسي بس هو اللي يتعامل مع الأحداث، عشان مفيش رد أو XP أو فلوس مرتين."""
        if self.primary is None or not args or not self.primary.is_ready():
            return False
        if event_name == "interaction" or event_name.startswith(_POWER_ALWAYS_EVENTS):
            return False
        obj = args[0]
        if isinstance(obj, discord.Guild):
            guild_id = obj.id
        else:
            guild_id = getattr(getattr(obj, "guild", None), "id", None) or getattr(obj, "guild_id", None)
        return guild_id is not None and self.primary.get_guild(guild_id) is not None

    def _power_command(self, message: discord.Message) -> bool:
        if message.author.bot or message.guild is None:
            return False
        text = (message.content or "").strip().lower()
        if text not in (POWER_ON_CMD, POWER_OFF_CMD):
            return False
        asyncio.ensure_future(self._handle_power(message, text == POWER_ON_CMD))
        return True

    async def _handle_power(self, message: discord.Message, turn_on: bool) -> None:
        try:
            if not is_power_admin(message.author):
                if self.powered:   # لو متوقف مبنردش على حد غير الأونر
                    await message.author.send("FUCK U BITCH")
                return
            if turn_on == self.powered:
                await message.reply("البوت شغال أصلًا ✅" if turn_on else "البوت واقف أصلًا ⏸️", mention_author=False)
                return
            self.powered = turn_on
            if turn_on:
                await self.db.execute("DELETE FROM meta_flags WHERE name='bot_off'")
                reply = "✅ البوت اشتغل تاني."
            else:
                await self.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES ('bot_off')")
                reply = f"⏸️ البوت اتوقّف. اكتب `{POWER_ON_CMD}` عشان يشتغل تاني."
            log.info("Bot %s by %s (%s)", "STARTED" if turn_on else "STOPPED", message.author, message.author.id)
            await message.reply(reply, mention_author=False)
            await self._apply_power_presence()
        except discord.HTTPException:
            log.warning("Power command reply failed")
        except Exception:
            log.exception("Power command failed")

    async def _apply_power_presence(self) -> None:
        try:
            if self.powered:
                rot = self.get_cog("StatusRotator")
                if rot is not None:
                    await rot.rotate()   # type: ignore[attr-defined]
            else:
                await self.change_presence(status=discord.Status.idle, activity=discord.CustomActivity(name="⏸️ متوقف مؤقتًا"))
        except Exception:
            log.exception("Failed to update presence after power change")

    async def _off_notice(self, interaction: discord.Interaction) -> None:
        try:
            await interaction.response.send_message("⏸️ البوت واقف دلوقتي، الإدارة هتشغّله تاني قريب.", ephemeral=True)
        except discord.HTTPException:
            pass

    def _is_admin_command(self, interaction: discord.Interaction) -> bool:
        """هل الأمر ده من أوامر الإدارة؟ (أي أمر أو جروب ليه default_permissions زي /admin و/shopadmin و/birthdayadmin)."""
        name = (interaction.data or {}).get("name")  # type: ignore[union-attr]
        if not name:
            return False
        root = self.tree.get_command(name, guild=interaction.guild) if interaction.guild is not None else None
        if root is None:
            root = self.tree.get_command(name)
        return root is not None and getattr(root, "default_permissions", None) is not None

    async def _tree_power_check(self, interaction: discord.Interaction) -> bool:
        """أوامر السلاش: لو البوت متوقف أو الأمر إدارة وصاحبه مش أونر، بنرد برسالة خاصة ونمنع التنفيذ."""
        is_cmd = interaction.type is discord.InteractionType.application_command
        if not is_approved(interaction.guild_id) and not is_power_admin(interaction.user):
            if is_cmd:
                try:
                    await interaction.response.send_message("⛔ البوت لسه مش مفعّل في السيرفر ده. لازم مالك البوت يوافق الأول.", ephemeral=True)
                except discord.HTTPException:
                    pass
            return False
        if not self.powered:
            if is_cmd:
                await self._off_notice(interaction)
            return False
        if interaction.type in (discord.InteractionType.application_command, discord.InteractionType.autocomplete) \
                and not is_power_admin(interaction.user) and self._is_admin_command(interaction):
            if is_cmd:
                try:
                    await interaction.response.send_message("FUCK U BITCH", ephemeral=True)
                except discord.HTTPException:
                    pass
            return False
        if is_cmd and not is_power_admin(interaction.user):   # سلو مود لكل عضو على أوامر السلاش
            now, uid = time.monotonic(), interaction.user.id
            left = COMMAND_SLOWMODE - (now - self._last_cmd.get(uid, 0.0))
            if left > 0:
                try:
                    await interaction.response.send_message(f"⏳ استنى {math.ceil(left)} ثانية وجرّب تاني.", ephemeral=True)
                    asyncio.create_task(self._slash_countdown(interaction, left))
                except discord.HTTPException:
                    pass
                return False
            self._last_cmd[uid] = now
        gate = self.get_cog("CommandSettings")   # تعطيل الأمر وقيود الرتب والرومات من صفحة «الأوامر»
        if gate is not None and not await gate.check(interaction):  # type: ignore[attr-defined]
            return False
        return True

    async def _slash_countdown(self, interaction: discord.Interaction, left: float) -> None:
        """بيعدّل رسالة السلو مود (الخاصة) كل ثانية ويطرح لحد صفر."""
        end = time.monotonic() + left
        try:
            n = math.ceil(left)
            while n > 0:
                await asyncio.sleep(1)
                n = max(0, math.ceil(end - time.monotonic()))
                await interaction.edit_original_response(
                    content=f"⏳ استنى {n} ثانية وجرّب تاني." if n > 0 else "✅ 0 — خلصت المدة، تقدر تكتب الأمر دلوقتي."
                )
        except discord.HTTPException:
            pass

    def _gate_views(self) -> None:
        """الأزرار والقوايم والفورمز بتتجاهل وهو متوقف (بتعدّي من ViewStore مش من dispatch)."""
        try:
            store = self._connection._view_store   # type: ignore[attr-defined]
            orig_view = store.dispatch_view

            def gated_view(component_type, custom_id, interaction, *rest, **kw):   # type: ignore[no-untyped-def]
                if not self.powered:
                    asyncio.ensure_future(self._off_notice(interaction))
                    return None
                return orig_view(component_type, custom_id, interaction, *rest, **kw)

            store.dispatch_view = gated_view
            if hasattr(store, "dispatch_modal"):
                orig_modal = store.dispatch_modal

                def gated_modal(custom_id, interaction, *rest, **kw):   # type: ignore[no-untyped-def]
                    # discord.py الأحدث بيبعت معاملات زيادة (components, resolved)، فبنمرّر أي عدد منها زي ما هو
                    if not self.powered:
                        asyncio.ensure_future(self._off_notice(interaction))
                        return None
                    return orig_modal(custom_id, interaction, *rest, **kw)

                store.dispatch_modal = gated_modal
        except Exception:
            log.warning("Couldn't gate buttons/modals for the power switch; slash commands and messages are still gated")

    async def sync_bot_bio(self) -> None:
        """بيحدّث «نبذة عني» بتاعة البوت (وصف التطبيق) لو مختلفة عن اللي في الإعدادات."""
        custom = live_settings.get()["bio"]   # اللي اتكتب من الداشبورد ليه الأولوية
        if not custom and not BOT_BIO_ENABLED:
            return
        bio = custom or build_bot_bio()
        try:
            info = await self.application_info()
            if (info.description or "").strip() == bio.strip():
                return
            from discord.http import Route
            await self.http.request(Route("PATCH", "/applications/@me"), json={"description": bio})
            log.info("Bot bio updated")
        except Exception:
            log.exception("Couldn't update the bot bio")

    async def setup_hook(self) -> None:
        await self.add_cog(ErrorReporter(self))   # أول حاجة: عشان أي خطأ بعد كده يوصل للأونر
        await guild_settings.load(self.db)   # إعدادات كل سيرفر (/setup) في الكاش
        await self.add_cog(GuildApproval(self))   # موافقة المالك على السيرفرات الجديدة (لازم بدري قبل أي حدث)
        self.powered = (await self.db.fetchone("SELECT 1 FROM meta_flags WHERE name='bot_off'")) is None   # لو اتوقّف قبل ما يتقفل يفضل متوقف
        if not self.powered:
            log.warning("Bot is STOPPED (use %s to start it)", POWER_ON_CMD)
        if CARD_AVAILABLE:
            await ensure_fonts()
        else:
            log.warning('Card libraries missing (Pillow, arabic-reshaper, python-bidi): /profile will use an embed')
        await self.add_cog(Journey(self))
        await self.add_cog(StreakRoom(self))   # روم الستريك + الرقم جنب الاسم
        await self.add_cog(OwnerTools(self))   # /owner: الستريك ورتب الإدارة
        await self.add_cog(MemberCommands(self))
        await self.add_cog(AdminCommands(self))
        await self.add_cog(ServerSetup(self))   # /setup: إعداد كل سيرفر لوحده (بوت متعدد السيرفرات)
        await self.add_cog(Economy(self))
        await self.add_cog(Bank(self))
        await self.add_cog(Farm(self))
        await self.add_cog(Invest(self))
        await self.add_cog(History(self))
        await self.add_cog(Games(self))
        await self.add_cog(GroupGames(self))
        await self.add_cog(BrainSolo(self))
        await self.add_cog(AFK(self))
        await self.add_cog(Shortcuts(self))
        await self.add_cog(Arcade(self))   # صالة / مقبرة
        await self.add_cog(Shop(self))
        await self.add_cog(BotLock(self))
        await self.add_cog(Cosmetics(self))
        await self.add_cog(Heist(self))
        await self.add_cog(WeeklyRewards(self))
        await self.add_cog(WeeklyDraw(self))
        await self.add_cog(Birthdays(self))
        await self.add_cog(HelpCommand(self))
        await self.add_cog(TopCommand(self))
        await self.add_cog(Invites(self))
        await self.add_cog(InviteStats(self))   # /invitecheck /inviteboard /invitebonus: تتبّع الدعوات (باقي/مشي/وهمي/مين دعاه)
        await self.add_cog(Counting(self))
        await self.add_cog(SentenceChain(self))
        await self.add_cog(Triggers(self))   # ردود تلقائية بملفات (config/triggers.py)
        await self.add_cog(GuildAvatar(self))   # /botavatar: صورة البوت لكل سيرفر
        await self.add_cog(BotAd(self))   # /botad: إعلان البوت للأونر (رسالة خاصة بعد الألعاب والبنك)
        await self.add_cog(BotPresence(self))   # /botstatus: حالة البوت (متصل / نائم / غير متصل) للأونر
        await self.add_cog(WeeklyHonorBoard(self))   # لوحة الشرف الأسبوعية (كارت صورة تلقائي) + /honor
        await self.add_cog(Tickets(self))   # نظام التذاكر الاحترافي: /ticket setup
        await self.add_cog(TicketAI(self))   # مساعد التذاكر الذكي (بيتحمّل بعد Tickets)
        await self.add_cog(Logs(self))   # نظام اللوجات: /logs setup
        await self.add_cog(Kingdoms(self))   # نظام الممالك والحرب والاقتصاد: /kingdom found
        await self.add_cog(Moderation(self))   # نظام الإدارة (لازم الأول: AutoMod و ModConfig والداشبورد بيعتمدوا عليه)
        await self.add_cog(AutoMod(self))
        await self.add_cog(ModConfig(self))
        await self.add_cog(TextShortcuts(self))   # الاختصارات الكلامية (بتتدار من الداشبورد)
        await self.add_cog(CommandSettings(self))   # صفحة «الأوامر» (قبل Dashboard)
        await self.add_cog(Slowmode(self))   # الوضع البطيء من الداشبورد
        await self.add_cog(ServerFeatures(self))   # ميزات الداشبورد (ترحيب/سجلات/بوست/رومات مؤقتة/ألوان/فويس/نسخ)
        await self.add_cog(AutoRoles(self))   # الرولات التلقائية من الداشبورد
        await self.add_cog(Assistant(self))   # طلبات الإدارة بالمنشن
        await self.add_cog(ServerImprover(self))   # «حسّن السيرفر»: اقتراحات بالـ AI وتنفيذ بزرار (/improve)
        if os.getenv("MUSIC_ENABLED", "1").strip() != "0":   # الأغاني شغالة، وتتقفل بـ MUSIC_ENABLED=0
            await self.add_cog(Music(self))
        if self.primary is None:   # بورت واحد: الداشبورد على الأساسي بس
            await self.add_cog(Dashboard(self))   # لوحة التحكم على الويب (محتاجة DASHBOARD_PASSWORD و DASHBOARD_PORT في .env)
        await self.add_cog(AIPersona(self))   # أوضاع الـ AI (/aimode): لازم قبل AIChat
        await self.add_cog(AIMemory(self))   # ذاكرة الـ AI طويلة المدى (/memory): لازم قبل AIChat
        await self.add_cog(AIChat(self))
        await self.add_cog(VideoEmbed(self))   # تضمين فيديوهات المنصات (بيستخدم عملاء AIChat لتفريغ الصوت)
        await self.add_cog(Salary(self))   # رواتب الإدارة: /salary
        await self.add_cog(Events(self))
        self.add_view(EventJoinView(self.get_cog("Events")))  # type: ignore[arg-type]  # زرار الفعاليات (دايم)
        self.add_view(ShopOrderView(self.get_cog("Shop")))  # type: ignore[arg-type]
        self.add_view(BoxGiftView(self.get_cog("Shop")))  # type: ignore[arg-type]   # زرار «فتح الهدية» لهدايا الصناديق (دايم)
        self.add_view(DMClearView())   # زرار مسح رسائل الخاص (دايم)
        await self.add_cog(StatusRotator(self))
        if self.primary is None:   # نسخة احتياطية واحدة كفاية
            await self.add_cog(Backup(self))
        attach_loop_error_handlers(self)   # مهام الخلفية اللي بتقع تتسجّل ERROR بدل ما تقف في صمت

        await self.sync_bot_bio()
        self.tree.on_error = self.on_app_command_error
        self.tree.interaction_check = self._tree_power_check   # type: ignore[method-assign]
        self._gate_views()
        if DEV_GUILD_ID:
            guild = discord.Object(id=DEV_GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            try:
                await self.tree.sync(guild=guild)
                log.info("Commands synced to dev guild")
            except discord.Forbidden:
                # 50001 Missing Access: DEV_GUILD_ID مش ID سيرفر صح، أو البوت مش فيه، أو اتدعى من غير applications.commands
                log.error("DEV_GUILD_ID=%s مرفوض (Missing Access). اتأكد إنه ID السيرفر وإن البوت جواه ومدعو بصلاحية applications.commands. "
                          "هكمل بتسجيل عام للأوامر (ممكن ياخد لحد ساعة).", DEV_GUILD_ID)
                await self._sync_global()
                log.info("Commands synced globally (fallback)")
        else:
            await self._sync_global()
            log.info("Commands synced globally (may take a while to appear)")

    async def _sync_global(self) -> None:
        """مزامنة عامة من غير ما نمسح أمر تشغيل الـ Activity (ديسكورد بيرفض المزامنة لو اتشال)."""
        existing = await self.http.get_global_commands(self.application_id)
        entry = [c for c in existing if c.get("type") == 4]
        if not entry:
            await self.tree.sync()
            return
        payload = [c.to_dict(self.tree) for c in self.tree._get_all_commands(guild=None)]
        keep = ("id", "name", "description", "type", "handler", "integration_types", "contexts")
        payload += [{k: c[k] for k in keep if k in c} for c in entry]
        await self.http.bulk_upsert_global_commands(self.application_id, payload=payload)

    async def prune_stale_commands(self) -> None:
        """بيمسح من ديسكورد أي أمر سلاش متسجّل باسم البوت وملوش وجود في الكود (أوامر قديمة اتشالت زي /tts).

        الـ sync بيحدّث الأوامر الحالية بس: لو DEV_GUILD_ID متحدد مبيلمسش الأوامر العامة القديمة، ولو متشالش لسه
        الأوامر اللي اتسجّلت قبل كده على سيرفر معيّن بتفضل. بنقارن بالأوامر اللي في الكود ونمسح الزيادة.
        إيقاف: PRUNE_STALE_COMMANDS=0 في .env."""
        if os.getenv("PRUNE_STALE_COMMANDS", "1").strip() == "0":
            return
        try:
            scopes: list[discord.Guild | None] = [None, *self.guilds]
            for guild in scopes:
                keep = {c.name for c in self.tree.get_commands(guild=guild)}
                for cmd in await self.tree.fetch_commands(guild=guild):
                    if cmd.name in keep or getattr(cmd.type, "value", 0) == 4:   # 4 = أمر تشغيل الـ Activity
                        continue
                    await cmd.delete()
                    log.warning("Removed stale command /%s (%s)", cmd.name, f"guild {guild.id}" if guild else "global")
        except Exception:
            log.exception("Couldn't prune stale commands")

    async def on_ready(self) -> None:
        if not self._pruned:
            self._pruned = True
            await self.prune_stale_commands()
        if self.user is not None:
            if self.primary is None:   # خزنة الضرايب والأيقونة ثابتين على الأساسي
                self.db.treasury_id = self.user.id
                _EMBED_ICON["url"] = self.user.display_avatar.url
        log.info("Bot is online as %s in %d guild(s)", self.user, len(self.guilds))
        if self.user is not None:
            log.info("Invite link (needs Public Bot ON in the Developer Portal): %s", bot_invite_url(self.user.id))
        if not self.powered:
            await self._apply_power_presence()

    async def on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        if isinstance(error, app_commands.MissingPermissions):
            msg = "FUCK U BITCH"
        elif isinstance(error, app_commands.CommandOnCooldown):
            msg = f"استنى {error.retry_after:.0f} ثانية وجرب تاني."
        else:
            log.error(
                "Error in command %s",
                interaction.command.name if interaction.command else "?",
                exc_info=error,
            )
            msg = "حصلت مشكلة غير متوقعة، جرب تاني بعد شوية 🏺"
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)


async def _run_second(bot: PharaohsBot, token: str) -> None:
    """لو البوت التاني وقع (توكن غلط مثلًا) الأساسي يفضل شغال."""
    try:
        await bot.start(token)
    except Exception:
        log.exception("Second bot stopped")


async def main() -> None:
    if not TOKEN:
        raise SystemExit("Set DISCORD_TOKEN in the .env file first.")
    token2 = os.getenv("DISCORD_TOKEN_2", "").strip()
    db = Database(DB_PATH)
    await db.connect()
    try:
        async with PharaohsBot(db) as bot:
            if not token2 or token2 == TOKEN:
                await bot.start(TOKEN)
                return
            async with PharaohsBot(db, primary=bot) as second:
                task = asyncio.create_task(_run_second(second, token2))
                try:
                    await bot.start(TOKEN)
                finally:
                    task.cancel()
    finally:
        await db.close()

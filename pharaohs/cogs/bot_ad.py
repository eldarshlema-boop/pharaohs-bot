"""إعلان البوت (للأونر بس): رسالة خاصة «Only you can see this» بتظهر للعضو بعد ما يستخدم لعبة أو البنك.

  /botad set        → بيفتح نافذة تكتب فيها نص الإعلان (تقدر تكتب أكتر من سطر)
  /botad toggle     → تشغيل / إيقاف الإعلان
  /botad sections   → فين يظهر: الألعاب و/أو البنك
  /botad cooldown   → أقل مدة (بالدقايق) بين إعلانين لنفس العضو
  /botad preview    → تشوف الإعلان زي ما العضو هيشوفه + الإعدادات الحالية

الأوامر دي لأونر البوت بس (is_power_admin). الإعلان رسالة عادية (مش إيمبد) وفيها زرار «Dismiss message» من ديسكورد نفسه.
الإعدادات بتتحفظ في ملف bot_ad.json جنب الداتابيز.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.config.core import DB_PATH
from pharaohs.logsetup import log
from pharaohs.utils.permissions import is_power_admin

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

_PATH = os.path.join(os.path.dirname(str(DB_PATH)) or ".", "bot_ad.json")
MAX_LEN = 1800

# أسماء الكوجات اللي بتتحسب «ألعاب» و«بنك» (لو عندك كوج تاني ضيف اسمه هنا)
GAME_COGS = {"Games", "GroupGames", "BrainSolo", "Heist"}
BANK_COGS = {"Bank"}

_DEFAULT: dict[str, Any] = {"enabled": False, "text": "", "games": True, "bank": True, "cooldown_min": 30}


class _AdModal(discord.ui.Modal, title="إعلان البوت"):
    text = discord.ui.TextInput(label="نص الإعلان", style=discord.TextStyle.paragraph, max_length=MAX_LEN, required=True,
                                placeholder="اكتب الإعلان هنا (ينفع أكتر من سطر ورابط دعوة البوت)")

    def __init__(self, cog: "BotAd") -> None:
        super().__init__()
        self.cog = cog
        self.text.default = cog.cfg["text"] or None

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if not is_power_admin(interaction.user):
            return
        self.cog.cfg["text"] = str(self.text.value).strip()
        self.cog._save()
        await interaction.response.send_message("✅ اتحفظ نص الإعلان. شغّله بـ `/botad toggle` لو لسه مقفول، وجرّبه بـ `/botad preview`.", ephemeral=True)


class BotAd(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.cfg: dict[str, Any] = dict(_DEFAULT)
        self._seen: dict[int, float] = {}   # آخر مرة اتعرض الإعلان لكل عضو
        self._load()

    # ───── التخزين ─────
    def _load(self) -> None:
        try:
            with open(_PATH, encoding="utf-8") as f:
                self.cfg.update({k: v for k, v in json.load(f).items() if k in _DEFAULT})
        except FileNotFoundError:
            pass
        except Exception:
            log.exception("Couldn't read %s", _PATH)

    def _save(self) -> None:
        try:
            tmp = _PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp, _PATH)
        except Exception:
            log.exception("Couldn't write %s", _PATH)

    # ───── العرض التلقائي بعد الألعاب والبنك ─────
    def _section(self, command: Any) -> str | None:
        name = type(getattr(command, "binding", None)).__name__
        if name in GAME_COGS:
            return "games"
        if name in BANK_COGS:
            return "bank"
        return None

    @commands.Cog.listener()
    async def on_app_command_completion(self, interaction: discord.Interaction, command: Any) -> None:
        cfg = self.cfg
        if not cfg["enabled"] or not cfg["text"].strip():
            return
        sec = self._section(command)
        if sec is None or not cfg[sec]:
            return
        uid, now = interaction.user.id, time.monotonic()
        if now - self._seen.get(uid, -1e9) < max(0, int(cfg["cooldown_min"])) * 60:
            return
        self._seen[uid] = now
        if len(self._seen) > 5000:
            keep = max(0, int(cfg["cooldown_min"])) * 60
            self._seen = {k: v for k, v in self._seen.items() if now - v < keep}
        await asyncio.sleep(1.5)   # بعد رد الأمر نفسه
        try:
            await interaction.followup.send(cfg["text"][:MAX_LEN], ephemeral=True)
        except discord.HTTPException:
            pass

    # ───── أوامر الأونر ─────
    botad = app_commands.Group(name="botad", description="إعلان البوت (للأونر بس)", default_permissions=discord.Permissions(administrator=True), guild_only=True)

    async def _owner(self, interaction: discord.Interaction) -> bool:
        if is_power_admin(interaction.user):
            return True
        await interaction.response.send_message("الأمر ده لأونر البوت بس.", ephemeral=True)
        return False

    @botad.command(name="set", description="اكتب أو عدّل نص الإعلان")
    async def set_text(self, interaction: discord.Interaction) -> None:
        if await self._owner(interaction):
            await interaction.response.send_modal(_AdModal(self))

    @botad.command(name="toggle", description="تشغيل أو إيقاف الإعلان")
    @app_commands.choices(state=[app_commands.Choice(name="تشغيل", value=1), app_commands.Choice(name="إيقاف", value=0)])
    async def toggle(self, interaction: discord.Interaction, state: app_commands.Choice[int]) -> None:
        if not await self._owner(interaction):
            return
        if state.value and not self.cfg["text"].strip():
            await interaction.response.send_message("اكتب نص الإعلان الأول بـ `/botad set`.", ephemeral=True)
            return
        self.cfg["enabled"] = bool(state.value)
        self._save()
        await interaction.response.send_message("✅ الإعلان شغّال." if state.value else "⏹️ الإعلان اتقفل.", ephemeral=True)

    @botad.command(name="sections", description="الإعلان يظهر بعد أوامر إيه؟")
    @app_commands.describe(games="بعد الألعاب", bank="بعد البنك")
    async def sections(self, interaction: discord.Interaction, games: bool, bank: bool) -> None:
        if not await self._owner(interaction):
            return
        self.cfg["games"], self.cfg["bank"] = games, bank
        self._save()
        await interaction.response.send_message(f"✅ الألعاب: {'شغّال' if games else 'مقفول'} • البنك: {'شغّال' if bank else 'مقفول'}", ephemeral=True)

    @botad.command(name="cooldown", description="أقل مدة بين إعلانين لنفس العضو")
    @app_commands.describe(minutes="بالدقايق (0 = كل مرة)")
    async def cooldown(self, interaction: discord.Interaction, minutes: app_commands.Range[int, 0, 1440]) -> None:
        if not await self._owner(interaction):
            return
        self.cfg["cooldown_min"] = minutes
        self._save()
        await interaction.response.send_message(f"✅ الإعلان هيظهر لنفس العضو كل {minutes} دقيقة على الأقل." if minutes else "✅ الإعلان هيظهر بعد كل أمر.", ephemeral=True)

    @botad.command(name="preview", description="شوف الإعلان والإعدادات الحالية")
    async def preview(self, interaction: discord.Interaction) -> None:
        if not await self._owner(interaction):
            return
        c = self.cfg
        info = (f"**الحالة:** {'🟢 شغّال' if c['enabled'] else '⚫ مقفول'} • **الألعاب:** {'✅' if c['games'] else '❌'} • "
                f"**البنك:** {'✅' if c['bank'] else '❌'} • **المدة:** {c['cooldown_min']} دقيقة")
        await interaction.response.send_message(info, ephemeral=True)
        if c["text"].strip():
            await interaction.followup.send(c["text"][:MAX_LEN], ephemeral=True)
        else:
            await interaction.followup.send("لسه مفيش نص إعلان. اكتبه بـ `/botad set`.", ephemeral=True)

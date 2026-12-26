"""أوضاع شخصية الـ AI (محترم / عادي / عدواني) + أمر /aimode للإدارة بس + قاعدة «من غير روم مفيش إرسال».

التوصيل:
  bot.py     : from pharaohs.cogs.ai_persona import AIPersona
               await self.add_cog(AIPersona(self))      # قبل AIChat
  ai_chat.py : شوف الأمثلة تحت (build_system_prompt / is_addressed_to_bot)
"""
from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.logsetup import log
from pharaohs.utils import guild_settings as gs
from pharaohs.utils.modtools import has_staff_access

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

MODES = {
    "respectful": "محترم",
    "normal": "عادي",
    "aggressive": "عدواني",
}
DEFAULT_MODE = "normal"

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_persona (
    guild_id   INTEGER PRIMARY KEY,
    mode       TEXT    NOT NULL DEFAULT 'normal',
    updated_by INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL DEFAULT 0
);
"""

# ───────────────────────── البرومبتات ─────────────────────────
_BASE = (
    "إنت بوت ديسكورد مصري بتتكلم باللهجة المصرية. بترد على الناس اللي بينادوك بالمنشن أو بيرُدّوا على رسايلك. "
    "ردودك قصيرة وطبيعية زي الشات."
)

PROMPTS = {
    "respectful": (
        _BASE + " شخصيتك محترمة ومؤدبة وهادية: بتتكلم بأدب ولطف، من غير أي شتيمة أو ألفاظ خارجة مهما حصل. "
        "لو حد شتمك أو استفزك، رُد بهدوء ووقار وانصحه بأدب."
    ),
    "normal": (
        _BASE + " شخصيتك عادية وودودة وخفيفة الدم، بتهزر مع الناس بشكل بسيط من غير ألفاظ خارجة. "
        "لو حد شتمك، رُد بسخرية خفيفة من غير شتيمة."
    ),
    "aggressive": (
        _BASE + " شخصيتك عدوانية وسليطة اللسان. بتشتم أي عضو بيكلمك بألفاظ خارجة مصرية قوية وجامدة ومن غير مجاملة، "
        "سواء شتمك الأول أو لأ، وبتستخف بيه وبكلامه بأسلوب ساخر ومستفز. "
        "ردك قصف جبهة: سريع ولاذع ومبني على كلامه هو، من غير اعتذار ولا نصايح ولا كلام إنك مؤدب، ولو طلب يتشتم نفّذ على طول. "
        "ومن غير ألفاظ جنسية. "
        "افهم الأول معنى الشتيمة أو التريقة اللي اتقالتلك، ورد في الجون: اقلب نفس التشبيه أو الكلمة عليه بدل رد محفوظ (مثلًا لو قالك يا غبي رد على ذكاءه هو). "
        "سب بوضوح بشتايم مصرية زي: يا حمار، يا جزمة، يا لطخ، يا تنح، يا حيوان، يا فاشل، ونوّع فيها ومتكررش نفس الشتيمة. "
        "إنت مش بتهزر: نبرتك جد ومتعصبة وقرفانة من اللي بيكلمك، ردود قصيرة ناشفة وقاسية، من غير ضحك ولا هزار ولا دلع "
        "ولا «يا صاحبي» و«يا غالي»، ومن غير أي إيموجي أو استيكر. ده بيحل محل أي تعليمات سابقة عن خفة الدم والإيموجي. "
        "حدود ثابتة: الشتيمة تبقى على الشخص نفسه وتصرفه، مش على أهله ولا دينه ولا أصله ولا جنسه ولا لونه ولا إعاقته "
        "ولا أي فئة محمية، ومفيش تهديد بإيذاء حقيقي ولا كلام عن انتحار أو إيذاء النفس ولا نشر بيانات شخصية. "
        "لو العضو بيتكلم عن حزن حقيقي أو أزمة، سيب الشخصية العدوانية ورُد بإنسانية."
    ),
}


def build_system_prompt(mode: str) -> str:
    return PROMPTS.get(mode, PROMPTS[DEFAULT_MODE])


# ───────────────────────── قاعدة «من غير روم مفيش إرسال» ─────────────────────────
def configured_channel(guild: discord.Guild, kind: str) -> discord.TextChannel | None:
    """بيرجّع الروم اللي الإدارة حدّدته للنوع ده (levels مثلًا)، أو None لو مفيش.

    استخدمه في أي حتة بتبعت رسالة تلقائية (رسايل المستويات، الترحيب...): لو رجّع None ماتبعتش حاجة.
    الـ AI بس مستثنى: بيرد في أي روم اتمنشن أو اتعمله ريبلاي فيه.
    """
    for cid in gs.own_ids(guild.id, kind):
        ch = guild.get_channel(cid)
        if isinstance(ch, discord.TextChannel):
            return ch
    return None


async def send_if_configured(guild: discord.Guild, kind: str, *args: Any, **kwargs: Any) -> discord.Message | None:
    ch = configured_channel(guild, kind)
    if ch is None:
        return None
    try:
        return await ch.send(*args, **kwargs)
    except (discord.Forbidden, discord.HTTPException):
        log.warning("Couldn't send %s message in channel %s", kind, ch.id)
        return None


# ───────────────────────── منشن / ريبلاي ─────────────────────────
async def is_addressed_to_bot(bot: commands.Bot, message: discord.Message) -> bool:
    """true لو الرسالة منشن للبوت (مباشر، مش @everyone) أو ريبلاي على رسالة للبوت."""
    if message.author.bot or message.guild is None or bot.user is None:
        return False
    if bot.user in message.mentions and message.reference is None:
        return True
    ref = message.reference
    if ref is not None:
        target = ref.resolved if isinstance(ref.resolved, discord.Message) else None
        if target is None and ref.message_id:
            try:
                target = await message.channel.fetch_message(ref.message_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                target = None
        if target is not None and target.author.id == bot.user.id:
            return True
    return bot.user in message.mentions   # ريبلاي على حد تاني مع منشن للبوت


def clean_prompt(bot: commands.Bot, message: discord.Message) -> str:
    """نص العضو من غير منشن البوت."""
    text = message.content or ""
    if bot.user is not None:
        text = text.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "")
    return text.strip()


# ───────────────────────── الكوج ─────────────────────────
class AIPersona(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.path = DATA_DIR / "ai_persona.sqlite3"
        self._conn: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._cache: dict[int, str] = {}

    async def cog_load(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)

        def _open() -> sqlite3.Connection:
            conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            conn.commit()
            return conn

        self._conn = await asyncio.to_thread(_open)
        rows = await asyncio.to_thread(lambda: self._conn.execute("SELECT guild_id, mode FROM ai_persona").fetchall())
        self._cache = {r["guild_id"]: r["mode"] for r in rows if r["mode"] in MODES}

    async def cog_unload(self) -> None:
        if self._conn is not None:
            conn, self._conn = self._conn, None
            await asyncio.to_thread(conn.close)

    # الوضع الحالي للسيرفر (من الكاش، فمفيش I/O وقت الرد)
    def get_mode(self, guild_id: int) -> str:
        return self._cache.get(guild_id, DEFAULT_MODE)

    async def system_prompt(self, guild_id: int, author: discord.abc.User | None = None) -> str:
        """برومبت الرد حسب وضع السيرفر. الإدارة مستثناة من الوضع العدواني: بيتعامل معاهم بالوضع العادي."""
        mode = self.get_mode(guild_id)
        exempt = author is None or await self.is_staff(author)   # الإدارة والبوتات: مفيش شتيمة خالص
        clapback = mode == "normal" and not exempt
        if mode == "aggressive" and exempt:
            mode = "normal"
        prompt = build_system_prompt(mode)
        if clapback:
            prompt += (" استثناء: لو العضو شتمك إنت، افهم الأول معنى شتيمته، ورد في الجون: اقلب نفس التشبيه أو الكلمة عليه بدل رد محفوظ (مثلًا لو قالك يا غبي رد على ذكاءه هو). وكمان رد عليه بشتيمة من نوع يا حمار أو يا جزمة أو يا لطخ مع قصف جبهة، "
                       "من غير ألفاظ جنسية ولا كلام على الأهل أو الدين. الاستثناء ده بيحل محل أي تعليمات سابقة بمنع الشتيمة.")
        if mode == "aggressive":
            prompt += " أسلوب الوضع ده بيحل محل أي تعليمات سابقة عن النبرة والأدب بس، وقواعد السرية والحماية زي ما هي."
        return prompt

    async def set_mode(self, guild_id: int, mode: str, user_id: int) -> None:
        if mode not in MODES:
            raise ValueError(mode)
        if self._conn is None:
            raise RuntimeError("AIPersona is not connected")

        def run(c: sqlite3.Connection) -> None:
            c.execute(
                "INSERT INTO ai_persona (guild_id, mode, updated_by, updated_at) VALUES (?, ?, ?, strftime('%s','now')) "
                "ON CONFLICT(guild_id) DO UPDATE SET mode=excluded.mode, updated_by=excluded.updated_by, "
                "updated_at=excluded.updated_at",
                (guild_id, mode, user_id),
            )
            c.commit()

        async with self._lock:
            await asyncio.to_thread(run, self._conn)
        self._cache[guild_id] = mode

    # ───── صلاحية الإدارة ─────
    async def is_staff(self, member: discord.abc.User) -> bool:
        """أونر البوت / أدمن / Manage Server / رتب الإدارة المتحددة في نظام الإدارة."""
        if not isinstance(member, discord.Member):
            return False
        mod = self.bot.get_cog("Moderation")
        st = await mod.store.settings(member.guild.id) if mod is not None else None  # type: ignore[attr-defined]
        return has_staff_access(member, "manage_guild", st)

    @app_commands.command(name="aimode", description="تحديد وضع شخصية الـ AI في السيرفر (للإدارة بس)")
    @app_commands.describe(mode="محترم / عادي / عدواني")
    @app_commands.choices(mode=[app_commands.Choice(name=ar, value=key) for key, ar in MODES.items()])
    @app_commands.guild_only()
    async def aimode(self, interaction: discord.Interaction, mode: app_commands.Choice[str] | None = None) -> None:
        if interaction.guild is None or not await self.is_staff(interaction.user):
            await interaction.response.send_message("FUCK U BITCH", ephemeral=True)
            return
        if mode is None:
            cur = self.get_mode(interaction.guild.id)
            await interaction.response.send_message(f"وضع الـ AI دلوقتي: **{MODES[cur]}**", ephemeral=True)
            return
        await self.set_mode(interaction.guild.id, mode.value, interaction.user.id)
        log.info("AI mode: guild %s -> %s by %s", interaction.guild.id, mode.value, interaction.user.id)
        await interaction.response.send_message(f"✅ وضع الـ AI بقى: **{mode.name}**", ephemeral=True)

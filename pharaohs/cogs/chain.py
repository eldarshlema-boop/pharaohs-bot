"""روم سلسلة الجمل."""
from __future__ import annotations

import asyncio
import collections
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cogs.counting import _COUNT_DIGITS
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


# ═════════════════════════════ روم جملة ورا جملة ═════════════════════════════
CHAIN_MIN_WORDS = 2             # أقل عدد كلمات في الجملة


CHAIN_MAX_CHARS = 250           # أطول جملة


CHAIN_NOTICE_SECONDS = 8        # التنبيه بيتمسح بعد كام ثانية


CHAIN_MILESTONE = 50            # البوت بيحتفل كل كام جملة


CHAIN_RECENT_MEMORY = 50        # بيمنع تكرار آخر كام جملة


CHAIN_ASIDE_PREFIX = "//"       # أي رسالة تبدأ بالعلامة دي بتعدّي (كلام جانبي مش جزء من السلسلة)


_CHAIN_CANON = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ی": "ي", "ک": "ك", "ە": "ه"})


def chain_letters(text: str) -> list[str]:
    """حروف وأرقام الجملة بعد التبسيط (من غير تشكيل أو علامات أو إيموجي أو تطويل)."""
    out = []
    for c in text:
        if c == "ـ" or not c.isalnum():
            continue
        out.append(c.translate(_COUNT_DIGITS).translate(_CHAIN_CANON).lower())
    return out


def chain_allowed_starts(end: str) -> list[str]:
    """الحروف المسموح تبدأ بيها الجملة الجاية بعد جملة آخرها الحرف end."""
    if end == "ة":
        return ["ه", "ت"]
    if end == "ى":
        return ["ي", "ا"]
    if end in "ءئؤ":
        return ["ا", "ء", "ئ", "ؤ"]
    return [end]


def chain_shown(starts: list[str]) -> str:
    return " أو ".join(c.upper() if c.isascii() else c for c in starts)


class SentenceChain(commands.Cog):
    """روم جملة ورا جملة: كل جملة لازم تبدأ بالحرف اللي انتهت بيه الجملة اللي قبلها، ومن شخص مختلف."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.state: dict[int, dict[str, Any]] = {}   # channel_id → الحالة
        self.locks: dict[int, asyncio.Lock] = {}
        self.recent: dict[int, collections.deque] = {}

    async def cog_load(self) -> None:
        rows = await self.db.fetchall(
            "SELECT guild_id, channel_id, last_user_id, last_letter, last_text, count, record, status_id FROM chain"
        )
        self.state = {
            r["channel_id"]: {
                "guild_id": r["guild_id"], "last_user": r["last_user_id"], "letter": r["last_letter"],
                "text": r["last_text"], "count": r["count"], "record": r["record"], "status_id": r["status_id"],
            }
            for r in rows
        }

    # ───── إدارة الروم ─────
    def channel_of(self, guild_id: int) -> int | None:
        for cid, st in self.state.items():
            if st["guild_id"] == guild_id:
                return cid
        return None

    async def set_channel(self, guild_id: int, channel_id: int) -> None:
        old = self.channel_of(guild_id)
        record = self.state[old]["record"] if old else 0
        if old:
            self.state.pop(old, None)
            self.recent.pop(old, None)
        await self.db.execute(
            "INSERT INTO chain (guild_id, channel_id, last_user_id, last_letter, last_text, count, record, status_id) "
            "VALUES (?,?,0,'','',0,?,0) ON CONFLICT(guild_id) DO UPDATE SET channel_id=excluded.channel_id, "
            "last_user_id=0, last_letter='', last_text='', count=0, status_id=0",
            (guild_id, channel_id, record),
        )
        self.state[channel_id] = {
            "guild_id": guild_id, "last_user": 0, "letter": "", "text": "", "count": 0, "record": record, "status_id": 0,
        }

    async def disable(self, guild_id: int) -> bool:
        cid = self.channel_of(guild_id)
        if cid is None:
            return False
        self.state.pop(cid, None)
        self.recent.pop(cid, None)
        await self.db.execute("DELETE FROM chain WHERE guild_id=?", (guild_id,))
        return True

    async def reset(self, guild_id: int) -> int | None:
        """بيبدأ سلسلة جديدة (الرقم القياسي بيفضل). بيرجع id الروم."""
        cid = self.channel_of(guild_id)
        if cid is None:
            return None
        st = self.state[cid]
        st.update({"last_user": 0, "letter": "", "text": "", "count": 0})
        self.recent.pop(cid, None)
        await self._save(st)
        return cid

    async def _save(self, st: dict[str, Any]) -> None:
        await self.db.execute(
            "UPDATE chain SET last_user_id=?, last_letter=?, last_text=?, count=?, record=?, status_id=? WHERE guild_id=?",
            (st["last_user"], st["letter"], st["text"], st["count"], st["record"], st["status_id"], st["guild_id"]),
        )

    def status_text(self, st: dict[str, Any]) -> str:
        if not st["letter"]:
            return "🔤 السلسلة بتبدأ! اكتبوا **أي جملة** (كلمتين على الأقل) وبعدها اللي بعده يكمّل بآخر حرف فيها."
        shown = chain_shown(chain_allowed_starts(st["letter"]))
        return f"🔤 الحرف الجاي: **{shown}**  •  الجملة رقم **{st['count'] + 1}**"

    async def refresh_status(self, channel: discord.abc.Messageable, st: dict[str, Any]) -> None:
        """بيمسح رسالة الحالة القديمة ويبعت واحدة جديدة تحت عشان الحرف الجاي يبقى قدام الكل."""
        if st["status_id"]:
            try:
                await channel.get_partial_message(st["status_id"]).delete()  # type: ignore[attr-defined]
            except discord.HTTPException:
                pass
        try:
            sent = await channel.send(self.status_text(st))
            st["status_id"] = sent.id
        except discord.HTTPException:
            st["status_id"] = 0
        await self._save(st)

    # ───── التحقق ─────
    def check(self, st: dict[str, Any], channel_id: int, uid: int, text: str) -> str | None:
        """بيرجع سبب الرفض (نص للمستخدم) أو None لو الجملة تمام."""
        letters = chain_letters(text)
        if st["count"] > 0 and st["last_user"] == uid:
            return "مينفعش تكتب جملتين ورا بعض ❌ استنى حد تاني يكتب الأول."
        if len(text.split()) < CHAIN_MIN_WORDS or not letters:
            return f"اكتب جملة مفيدة (على الأقل {CHAIN_MIN_WORDS} كلمات) ✍️"
        if len(text) > CHAIN_MAX_CHARS:
            return f"الجملة طويلة أوي، خليها أقل من {CHAIN_MAX_CHARS} حرف ✂️"
        if st["letter"]:
            allowed = chain_allowed_starts(st["letter"])
            if letters[0] not in allowed:
                return f"الجملة لازم تبدأ بحرف **{chain_shown(allowed)}** ❌ (آخر جملة: «{st['text'][:80]}»)"
        key = "".join(letters)
        if key in self.recent.get(channel_id, ()):
            return "الجملة دي اتكتبت قريب، هات جملة جديدة 🙂"
        return None

    @staticmethod
    async def _react(message: discord.Message, emoji: str) -> None:
        try:
            await message.add_reaction(emoji)
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or message.channel.id not in self.state:
            return
        text = message.content.strip()
        if text.startswith(CHAIN_ASIDE_PREFIX):
            return
        async with self.locks.setdefault(message.channel.id, asyncio.Lock()):
            st = self.state.get(message.channel.id)
            if st is not None:
                await self._process(message, st, text)

    async def _process(self, message: discord.Message, st: dict[str, Any], text: str) -> None:
        cid = message.channel.id
        reason = self.check(st, cid, message.author.id, text)
        if reason is not None:
            try:
                await message.delete()
            except discord.HTTPException:
                await self._react(message, "❌")
            try:
                await message.channel.send(
                    f"{message.author.mention} {reason}",
                    delete_after=CHAIN_NOTICE_SECONDS,
                    allowed_mentions=discord.AllowedMentions(users=[message.author]),
                )
            except discord.HTTPException:
                pass
            return

        letters = chain_letters(text)
        st["last_user"], st["letter"], st["text"] = message.author.id, letters[-1], " ".join(text.split())[:200]
        st["count"] += 1
        new_record = st["count"] > st["record"]
        if new_record:
            st["record"] = st["count"]
        self.recent.setdefault(cid, collections.deque(maxlen=CHAIN_RECENT_MEMORY)).append("".join(letters))
        await self._react(message, "☑️" if new_record else "✅")
        if st["count"] % CHAIN_MILESTONE == 0:
            await message.channel.send(
                embed=make_embed("🎉 إنجاز!", f"السلسلة وصلت **{st['count']}** جملة ورا بعض! كمّلوا يا أبطال 🔥")
            )
        await self.refresh_status(message.channel, st)

    @app_commands.command(name="chain", description="شوف حالة روم جملة ورا جملة")
    @app_commands.guild_only()
    async def chain(self, interaction: discord.Interaction) -> None:
        cid = self.channel_of(interaction.guild_id)  # type: ignore[arg-type]
        if cid is None:
            await interaction.response.send_message("مفيش روم جملة ورا جملة متحدد في السيرفر ده لسه.", ephemeral=True)
            return
        st = self.state[cid]
        last = f"«{st['text']}»" if st["text"] else "—"
        await interaction.response.send_message(
            embed=make_embed(
                "🔤 جملة ورا جملة",
                f"الروم: <#{cid}>\n{self.status_text(st)}\nآخر جملة: {last}\n"
                f"طول السلسلة: **{st['count']}** • الرقم القياسي: **{st['record']}** 🏆",
            ),
            allowed_mentions=discord.AllowedMentions.none(),
        )

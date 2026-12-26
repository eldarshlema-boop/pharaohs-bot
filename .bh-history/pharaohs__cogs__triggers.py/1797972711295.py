"""ردود تلقائية بملفات (GIF/صور) على عبارات معيّنة. العبارات والملفات في config/triggers.py."""
from __future__ import annotations

import io
import re
import time
import unicodedata

import discord
from discord.ext import commands

from pharaohs.config.core import ROOT_DIR
from pharaohs.config.triggers import (
    TRIGGER_CHANNEL_COOLDOWN,
    TRIGGER_IGNORE_CHANNEL_IDS,
    TRIGGER_MATCH_WHOLE_MESSAGE,
    TRIGGER_REPLY,
    TRIGGER_USER_COOLDOWN,
    TRIGGERS,
)
from pharaohs.logsetup import log

_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي", "گ": "ك", "ک": "ك", "ی": "ي"})
_STRIP = re.compile(r"[\s\u0640\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\W_]+", re.UNICODE)


_NEVER = float("-inf")   # «ما اتردّش قبل كده» (مش 0.0 عشان time.monotonic() ممكن يبقى صغير لو الجهاز لسه شغّال من شوية)

# منشنات (عضو/رتبة/روم) وإيموجي سيرفر: بتتشال قبل المقارنة، فـ «@فلان البنفسجي» يشتغل زي «البنفسجي» بالظبط
_MENTIONS = re.compile(r"<(?:@[!&]?|#)\d+>|<a?:\w+:\d+>|@everyone|@here")


def normalize(text: str) -> str:
    """تنضيف للمقارنة: حروف صغيرة، من غير مسافات/تشكيل/تطويل/رموز، توحيد الأشكال، ودمج الحروف المكررة."""
    t = unicodedata.normalize("NFKC", text or "").lower().translate(_FOLD)
    t = _STRIP.sub("", t)
    return re.sub(r"(.)\1+", r"\1", t)


class _Trigger:
    def __init__(self, phrases: list[str], file: str | list[str], whole: bool | None = None) -> None:
        self.whole = TRIGGER_MATCH_WHOLE_MESSAGE if whole is None else whole
        self.keys = [k for k in (normalize(p) for p in phrases) if k]
        files = [file] if isinstance(file, str) else list(file)   # ملف واحد أو أكتر (لو أكتر بيتبدّلوا بالدور)
        self.paths = [ROOT_DIR / f for f in files]
        self._cache: dict[int, bytes] = {}
        self._next = 0

    def matches(self, text: str) -> bool:
        if self.whole:
            return text in self.keys
        return any(k in text for k in self.keys)

    def pick(self) -> tuple[str, bytes] | None:
        """بيرجّع (اسم الملف، محتواه) بالدور: مرة الأول ومرة التاني... لو ملف ناقص بيجرّب اللي بعده."""
        for _ in range(len(self.paths)):
            i = self._next % len(self.paths)
            self._next = i + 1
            if i not in self._cache:
                try:
                    self._cache[i] = self.paths[i].read_bytes()
                except OSError:
                    log.warning("Trigger file missing: %s", self.paths[i])
                    continue
            return self.paths[i].name, self._cache[i]
        return None


class Triggers(commands.Cog):
    """لما حد يكتب عبارة معيّنة البوت بيبعت الـ GIF/الصورة بتاعتها."""

    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.triggers = [_Trigger(t["phrases"], t["file"], t.get("whole")) for t in TRIGGERS]
        self._chan_last: dict[int, float] = {}
        self._user_last: dict[int, float] = {}

    def _busy_room(self, channel_id: int) -> bool:
        """روم العداد وجملة ورا جملة: ممنوع أي رسالة غريبة فيهم."""
        for cog_name in ("Counting", "SentenceChain"):
            state = getattr(self.bot.get_cog(cog_name), "state", None)
            if state and channel_id in state:
                return True
        return False

    def _cooling(self, channel_id: int, user_id: int) -> bool:
        now = time.monotonic()
        if now - self._chan_last.get(channel_id, _NEVER) < TRIGGER_CHANNEL_COOLDOWN or now - self._user_last.get(user_id, _NEVER) < TRIGGER_USER_COOLDOWN:
            return True
        self._chan_last[channel_id] = self._user_last[user_id] = now
        if len(self._user_last) > 5000:
            self._user_last = {k: v for k, v in self._user_last.items() if now - v < TRIGGER_USER_COOLDOWN}
            self._chan_last = {k: v for k, v in self._chan_last.items() if now - v < TRIGGER_CHANNEL_COOLDOWN}
        return False

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not message.content or len(message.content) > 300:
            return
        if message.channel.id in TRIGGER_IGNORE_CHANNEL_IDS or self._busy_room(message.channel.id):
            return
        text = normalize(_MENTIONS.sub(" ", message.content))
        if not text:
            return
        trig = next((t for t in self.triggers if t.matches(text)), None)
        if trig is None:
            return
        perms = message.channel.permissions_for(message.guild.me)
        if not (perms.send_messages and perms.attach_files):
            return
        if self._cooling(message.channel.id, message.author.id):
            return
        picked = trig.pick()
        if picked is None:
            return
        name, data = picked
        file = discord.File(io.BytesIO(data), filename=name)
        try:
            if TRIGGER_REPLY:
                await message.reply(file=file, mention_author=False)
            else:
                await message.channel.send(file=file)
        except discord.HTTPException:
            log.warning("Couldn't send trigger file (%s)", name)

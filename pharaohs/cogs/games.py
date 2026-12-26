"""أوامر التحدي بين عضوين (.تحدي)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import re
import time

import discord
from discord.ext import commands

from pharaohs.config.core import DELETE_OTHER_SHORTCUTS
from pharaohs.config.games import DUEL_MAX, DUEL_MIN, DUEL_NAME, GAME_COOLDOWN, split_game_text
from pharaohs.games.duel import DUEL_GAMES, DUEL_WIN_ROUNDS, DuelPickView
from pharaohs.games.lobby import parse_bet
from pharaohs.logsetup import log
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


class Games(commands.Cog):
    """تحدي بين عضوين بالرسائل: .تحدي @عضو المبلغ (من غير سلاش)."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.active_duels: set[int] = set()
        self._last: dict[int, float] = {}
        self._mention_re = re.compile(r"<@!?(\d+)>")

    # ───── أدوات مشتركة ─────
    def _cooling(self, user_id: int) -> bool:
        t = time.monotonic()
        if t - self._last.get(user_id, 0.0) < GAME_COOLDOWN:
            return True
        self._last[user_id] = t
        if len(self._last) > 5000:
            self._last = {k: v for k, v in self._last.items() if t - v < GAME_COOLDOWN}
        return False

    async def _err(self, message: discord.Message, text: str) -> None:
        try:
            await message.reply(text, mention_author=False, delete_after=10)
        except discord.HTTPException:
            pass

    async def _cleanup(self, message: discord.Message) -> None:
        if DELETE_OTHER_SHORTCUTS:
            try:
                await message.delete()
            except discord.HTTPException:
                log.warning("Couldn't delete the game message (البوت محتاج صلاحية Manage Messages)")

    @staticmethod
    def _author(embed: discord.Embed, member: discord.abc.User) -> discord.Embed:
        embed.set_author(name=getattr(member, "display_name", member.name), icon_url=member.display_avatar.url)
        return embed

    async def _resolve_bet(
        self, message: discord.Message, raw: str, low: int, high: int
    ) -> int | None:
        bet = parse_bet(raw)
        if bet is None:
            await self._err(message, "اكتب مبلغ صحيح (أو `كله`) 🙂")
            return None
        gid, uid = message.guild.id, message.author.id  # type: ignore[union-attr]
        if bet == -1:
            row = await self.db.get_member(gid, uid)
            bet = min(row["coins"], high)
        if bet < low or bet > high:
            await self._err(message, f"الرهان لازم يكون من **{money(low)}** لـ **{money(high)}**.")
            return None
        return bet

    async def _take(self, message: discord.Message, bet: int) -> bool:
        gid, uid = message.guild.id, message.author.id  # type: ignore[union-attr]
        await self.db.get_member(gid, uid)
        if not await self.db.debit(gid, uid, bet, reason="duel_bet"):
            await self._err(message, "رصيدك مش كفاية للرهان ده 😅")
            return False
        return True

    # ───── الموزّع ─────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        text, dotted = split_game_text(message.content.strip())
        if not text or len(text) > 80:
            return
        parts = text.split()
        cmd, args = parts[0], parts[1:]
        handlers = {
            DUEL_NAME: self._duel,
        }
        handler = handlers.get(cmd)
        if handler is None:
            return
        if not dotted and (len(args) != 2 or not message.mentions or parse_bet(args[1]) is None):
            return   # من غير نقطة: بنرد بس لو الشكل صح (تحدي @عضو المبلغ)
        if self._cooling(message.author.id):
            return
        try:
            await handler(message, args)
        except discord.HTTPException:
            log.warning("Failed to send game reply (%s)", cmd)
        except Exception:
            log.exception("Game failed (%s)", cmd)

    # ───── ⚔️ تحدي ─────
    async def _duel(self, message: discord.Message, args: list[str]) -> None:
        if len(args) != 2:
            await self._err(message, f"الاستخدام: `{DUEL_NAME} @عضو المبلغ`")
            return
        m = self._mention_re.fullmatch(args[0])
        if not m:
            await self._err(message, f"الاستخدام: `{DUEL_NAME} @عضو المبلغ`")
            return
        member = message.guild.get_member(int(m.group(1)))  # type: ignore[union-attr]
        user = message.author
        if member is None or member.bot or member.id == user.id:
            await self._err(message, "اختار عضو تاني تتحداه 😅")
            return
        bet = await self._resolve_bet(message, args[1], DUEL_MIN, DUEL_MAX)
        if bet is None:
            return
        if user.id in self.active_duels or member.id in self.active_duels:
            await self._err(message, "في تحدي شغال لواحد منكم لسه ⚔️")
            return
        gid = message.guild.id  # type: ignore[union-attr]
        if (await self.db.get_member(gid, user.id))["coins"] < bet:
            await self._err(message, "رصيدك مش كفاية للرهان ده 😅")
            return
        if (await self.db.get_member(gid, member.id))["coins"] < bet:
            await self._err(message, f"رصيد {member.display_name} مش كفاية للرهان ده.")
            return
        self.active_duels.update({user.id, member.id})
        view = DuelPickView(self, user, member, bet)  # type: ignore[arg-type]
        games_text = "\n".join(f"{e} **{n}** — {d}" for e, n, d in DUEL_GAMES.values())
        embed = make_embed(
            "⚔️ تحدي!",
            f"{user.mention} هيتحدى {member.mention} على **{money(bet)}** لكل واحد.\n\n"
            f"**{user.display_name}** اختار نوع التحدي:\n{games_text}\n\n"
            f"أول واحد يكسب **{DUEL_WIN_ROUNDS}** جولات يفوز. عندك 60 ثانية تختار.",
        )
        try:
            view.message = await message.channel.send(embed=embed, view=view)
        except Exception:
            view._release()
            raise
        await self._cleanup(message)

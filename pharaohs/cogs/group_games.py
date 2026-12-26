"""الألعاب الجماعية."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import io
import time
from functools import partial

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cards.base import clean_name, render_limited
from pharaohs.cards.game_card import GAMES_LIST_ALIASES, GROUP_GLYPH
from pharaohs.cards.game_scene import _GOUT, _fmt_coins
from pharaohs.cards.russian_card import (
    render_russian_banner,
    render_russian_spin,
    render_russian_wheel,
    render_russian_winner,
)
from pharaohs.config.core import DELETE_OTHER_SHORTCUTS, THEME
from pharaohs.config.games import (
    RUSSIAN_SPIN_DELETE,
    RUSSIAN_SPIN_GIF,
    BLACKJACK_NAME,
    BRAIN_SOLO_MAX,
    BRAIN_SOLO_MIN,
    COIN_NAME,
    CRASH_NAME,
    DAHLEEZ_NAME,
    DUEL_NAME,
    GAME_CARDS_ENABLED,
    GAME_COOLDOWN,
    GROUP_GAMES,
    GROUP_MAX,
    GROUP_MAX_PLAYERS,
    GROUP_MIN,
    GROUP_MIN_PLAYERS,
    GROUP_TAX,
    HILO_NAME,
    MATH_NAME,
    MEMORY_NAME,
    RACE_FIRST_STEPS,
    RACE_LENGTH,
    RACE_MAX_ROUNDS,
    RACE_NEXT_STEPS,
    RACE_ROUND_SECONDS,
    RIDDLE_NAME,
    ROULETTE_NAME,
    SEQUENCE_NAME,
    SLOTS_NAME,
    SURV_MAX_ROUNDS,
    SURV_MIN_SECONDS,
    SURV_START_SECONDS,
    TYPING_MAX_ROUNDS,
    TYPING_ROUND_SECONDS,
    TYPING_TARGET,
    split_game_text,
)
from pharaohs.games.brain_mixin import BrainGroupMixin
from pharaohs.games.brain_views import make_math_question
from pharaohs.games.card_io import GamesHallView, games_hall_image, send_game_card
from pharaohs.games.duel import LOSE_COLOR, PUSH_COLOR
from pharaohs.games.lobby import GroupLobbyView, _ARABIC_DIGITS, _typing_question, parse_bet
from pharaohs.games.kuttweet import KutTweetGame
from pharaohs.games.mafia import MafiaGame
from pharaohs.games.spy import SpyGame
from pharaohs.games.truthdare import TruthDareGame
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import compact_number, make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot


class GroupGames(BrainGroupMixin, commands.Cog):
    """ألعاب جماعية بالرسائل: .سباق | .قنبلة | .اسرع | .روسي | .مافيا | .جاسوس | .العاب (القائمة)."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.busy_users: set[tuple[int, int]] = set()
        self.busy_channels: set[int] = set()
        self.mafia_games: dict[int, MafiaGame] = {}
        self.spy_games: dict[int, SpyGame] = {}
        self._last: dict[int, float] = {}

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
                pass

    async def _refund_all(self, lobby: GroupLobbyView) -> None:
        if lobby.paid_out:
            return
        lobby.paid_out = True
        if lobby.bet > 0:
            for m in lobby.players.values():
                await self.db.credit(lobby.guild_id, m.id, lobby.bet, reason="group_refund")

    async def _award_team(self, lobby: GroupLobbyView, winners: list[discord.Member], title: str, extra: str = "") -> None:
        """جايزة لفريق: الجايزة (بعد الضريبة) بتتقسم بالتساوي على الفريق الفايز."""
        lobby.paid_out = True
        each = 0
        if lobby.bet > 0 and winners:
            each = lobby.prize() // len(winners)
            for w in winners:
                await self.db.credit(lobby.guild_id, w.id, each, reason="group_win")
            await self.db.credit_treasury(lobby.guild_id, lobby.pot() - each * len(winners), reason="tax", note="group")   # الضريبة + باقي القسمة
        pay = (
            f"💰 نصيب كل فايز: **{money(each)}** (الجايزة بعد ضريبة {int(GROUP_TAX * 100)}% اتقسمت على الفريق)"
            if each else "🎁 لعبة مجانية — بالهنا والشفا!"
        )
        desc = f"{extra}\n\n🏆 الفريق الفايز: {' • '.join(w.mention for w in winners)}\n{pay}"
        assert lobby.message
        head = clean_name(title)
        names = "، ".join(clean_name(w.display_name) for w in winners[:3]) + ("…" if len(winners) > 3 else "")
        card = {
            "game": GROUP_GLYPH.get(lobby.game_key, "ankh"), "title": lobby.game["title"], "outcome": "win",
            "headline": head if 0 < len(head) <= 26 else "فاز الفريق!", "detail": names,
            "name": winners[0].display_name if len(winners) == 1 else "الفريق الفايز",
            "badge": f"{len(winners)} فايز" if len(winners) > 1 else None,
            "stats": [
                ("نصيب كل فايز", _fmt_coins(each) if each else "مجانية", "trophy", _GOUT["win"]["col"]),
                ("الفريق", str(len(winners)), "users"),
            ],
        }
        await send_game_card(
            lobby.message.channel, card, winners[0] if winners else lobby.host,
            fallback=make_embed(title, desc.strip()), content=(extra.strip() or None),
        )

    async def _award(self, lobby: GroupLobbyView, winner: discord.Member, title: str, extra: str = "") -> None:
        lobby.paid_out = True
        prize = lobby.prize()
        await self.db.credit(lobby.guild_id, winner.id, prize, reason="group_win")
        await self.db.credit_treasury(lobby.guild_id, lobby.pot() - prize, reason="tax", note="group")
        row = await self.db.get_member(lobby.guild_id, winner.id)
        losers = " • ".join(m.mention for m in lobby.players.values() if m.id != winner.id)
        desc = (
            f"{extra}\n\n🏆 الفايز: {winner.mention}\n"
            f"💰 الجايزة: **{money(prize)}** (صافي ربحه **{money(prize - lobby.bet)}**)\n"
            f"💔 الخسرانين: {losers}\n\nرصيد الفايز: **{money(row['coins'])}**"
        )
        embed = make_embed(title, desc.strip())
        embed.set_thumbnail(url=winner.display_avatar.url)
        assert lobby.message
        card = {
            "game": GROUP_GLYPH.get(lobby.game_key, "ankh"), "title": lobby.game["title"], "outcome": "win",
            "headline": "مبروك الفوز!", "detail": f"الفايز: {clean_name(winner.display_name)}",
            "name": winner.display_name, "badge": f"{len(lobby.players)} لاعبين",
            "stats": [
                ("الجايزة", _fmt_coins(prize) if lobby.bet > 0 else "مجانية", "trophy", _GOUT["win"]["col"]),
                ("اللاعبين", str(len(lobby.players)), "users"),
            ],
            "balance": row["coins"] if lobby.bet > 0 else None,
        }
        text = f"{extra}\n\n💔 الخسرانين: {losers}" if losers else extra
        await send_game_card(lobby.message.channel, card, winner, fallback=embed, content=text.strip() or None)

    # ───── الموزّع ─────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        game = self.mafia_games.get(message.channel.id)
        if game is not None and game.should_mute(message.author.id):   # الليل صمت واللي مات ميتكلمش
            try:
                await message.delete()
            except discord.HTTPException:
                pass
            return
        spy = self.spy_games.get(message.channel.id)
        if spy is not None:   # الجاسوس: رسالة اللي عليه الدور + منشن للاعب = سؤال والدور بيتنقل
            await spy.on_chat(message)
        text, dotted = split_game_text(message.content.strip())
        if not text or len(text) > 60:
            return
        parts = text.split()
        cmd, args = parts[0], parts[1:]
        if cmd in GAMES_LIST_ALIASES:
            if (not dotted and args) or self._cooling(message.author.id):
                return
            await self._list(message)
            return
        game_key = next((k for k, g in GROUP_GAMES.items() if g["name"] == cmd), None)
        if game_key is None:
            return
        if GROUP_GAMES[game_key].get("no_bet"):   # لعبة مجانية: «صراحة» أو «صراحة وتحدي»، «كت تويت»، وأي مبلغ بيتتجاهل
            suffix = GROUP_GAMES[game_key].get("suffix")
            if suffix and args == [suffix]:
                args = []
            elif suffix and GROUP_GAMES[game_key].get("suffix_required") and not dotted:
                return   # «كت» لوحدها من غير «تويت» مش أمر (كلام عادي في الشات)
            if args and not dotted:
                return
        if self._cooling(message.author.id):
            return
        if not dotted:   # من غير نقطة: بنفتح الغرفة بس لو الشكل صح (اسم اللعبة + مبلغ، أو الاسم لوحده للألعاب الاختيارية)
            if len(args) > 1 or (args and parse_bet(args[0]) is None) or (not args and not GROUP_GAMES[game_key].get("optional_bet")):
                return
        try:
            await self._open_lobby(message, game_key, args)
        except discord.HTTPException:
            log.warning("Failed to send group game reply (%s)", cmd)
        except Exception:
            log.exception("Group game failed (%s)", cmd)

    def _hall_embed(self, guild: "discord.Guild | None" = None) -> discord.Embed:
        """إيمبد صالة الألعاب: وصف مختصر + 3 حقول (فردي / جماعي / تحدي) + صورة الصالة."""
        icon = guild.icon.url if guild is not None and guild.icon else None
        race = GROUP_GAMES["race"]["name"]
        embed = make_embed(
            "🎮 صالة الألعاب",
            "اكتب **اسم اللعبة** ثم **المبلغ** في الشات مباشرة، من غير `/`.\n"
            "واكتب `كله` بدل المبلغ للمراهنة برصيدك كله، أو `1k` بدل 1000.",
            THEME,
            author=(guild.name, icon) if guild is not None else None,
            fields=[
                ("🎰 ألعاب فردية",
                 f"`{SLOTS_NAME} 100`\nالرهان من **{BRAIN_SOLO_MIN}** لـ **{compact_number(BRAIN_SOLO_MAX)}**", True),
                ("👥 ألعاب جماعية",
                 f"`{race} 100`\nبتفتح غرفة والكل ينضم", True),
                ("⚔️ تحدّي عضو",
                 f"`{DUEL_NAME} @عضو 100`\nواحد ضد واحد", True),
            ],
            footer="الفراعنة • نظام الألعاب",
            timestamp=False,
        )
        embed.set_image(url="attachment://games_hall.png")
        return embed

    async def _list(self, message: discord.Message) -> None:
        ref = message.to_reference(fail_if_not_exists=False)   # بيرد على رسالة العضو (ولو اتمسحت بيبعت عادي)
        none = discord.AllowedMentions.none()
        if GAME_CARDS_ENABLED and CARD_AVAILABLE:
            try:
                data = await games_hall_image()
                view = GamesHallView(self)
                view.message = await message.channel.send(
                    embed=self._hall_embed(message.guild), file=discord.File(io.BytesIO(data), filename="games_hall.png"),
                    view=view, reference=ref, allowed_mentions=none,
                )
                return
            except Exception:
                log.exception("Games hall image failed, falling back to embed")
        await message.channel.send(embed=self._list_embed(), reference=ref, allowed_mentions=none)

    @app_commands.command(name="games", description="صالة الألعاب: كل ألعاب السيرفر وأوامرها في صورة")
    @app_commands.guild_only()
    async def games_cmd(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        if GAME_CARDS_ENABLED and CARD_AVAILABLE:
            try:
                data = await games_hall_image()
                view = GamesHallView(self)
                view.message = await interaction.followup.send(
                    embed=self._hall_embed(interaction.guild), file=discord.File(io.BytesIO(data), filename="games_hall.png"),
                    view=view, wait=True,
                )
                return
            except Exception:
                log.exception("Games hall image failed, falling back to embed")
        await interaction.followup.send(embed=self._list_embed())

    def _list_embed(self) -> discord.Embed:
        solo = [
            (SLOTS_NAME, "🎰", "احفظ الرموز واضغطها بالترتيب"),
            (BLACKJACK_NAME, "🃏", "اختار الأوراق الأقرب لـ 21"),
            (ROULETTE_NAME, "🎡", "خمّن الرقم السري بالتلميحات"),
            (MATH_NAME, "🧮", "3 مسائل حسابية"),
            (RIDDLE_NAME, "🧩", "لغز واحد"),
            (SEQUENCE_NAME, "🔢", "3 متتاليات أرقام"),
            (MEMORY_NAME, "🧠", "احفظ الأرقام"),
            (COIN_NAME, "🪙", "صورة ولا كتابة (حظ)"),
            (HILO_NAME, "📈", "أعلى أو أقل وكمّل السلسلة"),
            (CRASH_NAME, "🚀", f"اسحب قبل ما الصاروخ ينفجر • وفيه سحب تلقائي: `{CRASH_NAME} 100 2`"),
            (DAHLEEZ_NAME, "🚪", "غرف فيها 3 أبواب وفخ واحد، اختار الآمن واسحب قبل الفخ"),
        ]
        fields: list[tuple[str, str, bool]] = [
            (f"🎮 ألعاب فردية • الرهان من {BRAIN_SOLO_MIN} لـ {compact_number(BRAIN_SOLO_MAX)}",
             "\n".join(f"{emoji} `{name} المبلغ` — {desc}" for name, emoji, desc in solo), False),
            ("⚔️ تحدّي عضو", f"`{DUEL_NAME} @عضو المبلغ` — إنت بتختار نوع اللعبة، وكله مهارة", False),
        ]
        rows = [f"{g['title']} — `{g.get('usage', g['name'] + ' المبلغ')}`\n┕ {g['short']}" for g in GROUP_GAMES.values()]
        chunks: list[list[str]] = [[]]
        for r in rows:   # كل حقل أقل من 1024 حرف
            if sum(len(x) + 1 for x in chunks[-1]) + len(r) > 900:
                chunks.append([])
            chunks[-1].append(r)
        for i, chunk in enumerate(chunks):
            head = f"👥 ألعاب جماعية • من {GROUP_MIN_PLAYERS} لـ {GROUP_MAX_PLAYERS} لاعبين" if i == 0 else "👥 ألعاب جماعية (تابع)"
            fields.append((head, "\n".join(chunk), False))
        return make_embed(
            "📖 شرح الألعاب",
            "الفايز في الجماعي بياخد كل الرهانات، ولو محدش كسب الرهانات بترجع للكل.",
            THEME, fields=fields, footer="الفراعنة • نظام الألعاب", timestamp=False,
        )

    async def _open_lobby(self, message: discord.Message, game_key: str, args: list[str]) -> None:
        game = GROUP_GAMES[game_key]
        optional_bet = bool(game.get("optional_bet"))
        if game.get("no_bet") and args:
            await self._err(message, f"{game['title']} لعبة مجانية، اكتب `{game['name']}` بس من غير مبلغ 🙂")
            return
        if len(args) > 1 or (not args and not optional_bet):
            await self._err(message, f"الاستخدام: `{game.get('usage', game['name'] + ' المبلغ')}`")
            return
        member: discord.Member = message.author  # type: ignore[assignment]
        gid = message.guild.id  # type: ignore[union-attr]
        key = (gid, member.id)
        if message.channel.id in self.busy_channels:
            await self._err(message, "في لعبة جماعية شغالة في الروم دي، استنى لما تخلص 🎮")
            return
        if key in self.busy_users:
            await self._err(message, "إنت في لعبة شغالة بالفعل 🎮")
            return
        bet = 0 if not args else parse_bet(args[0])
        if bet is None:
            await self._err(message, "اكتب مبلغ صحيح (أو `كله`) 🙂")
            return
        if bet == -1:
            bet = min((await self.db.get_member(gid, member.id))["coins"], GROUP_MAX)
        if bet != 0 or not optional_bet:
            if bet < GROUP_MIN or bet > GROUP_MAX:
                await self._err(message, f"الرهان لازم يكون من **{money(GROUP_MIN)}** لـ **{money(GROUP_MAX)}**.")
                return
        await self.db.get_member(gid, member.id)
        if bet > 0 and not await self.db.debit(gid, member.id, bet, reason="group_bet"):
            await self._err(message, "رصيدك مش كفاية للرهان ده 😅")
            return

        self.busy_users.add(key)
        self.busy_channels.add(message.channel.id)
        lobby = GroupLobbyView(self, member, game_key, bet)
        try:
            lobby.message = await message.channel.send(embed=lobby.embed(), view=lobby)
            await self._cleanup(message)
            await lobby.wait()
            lobby.closed = True
            for child in lobby.children:
                child.disabled = True  # type: ignore[attr-defined]
            if lobby.cancelled or len(lobby.players) < lobby.min_players:
                await self._refund_all(lobby)
                why = "صاحب الغرفة انسحب" if lobby.cancelled else "مفيش لاعبين كفاية"
                await lobby.message.edit(
                    embed=make_embed("🎮 الغرفة اتلغت", f"{why}، والرهانات اترجعت لأصحابها.", PUSH_COLOR), view=None
                )
                return
            await lobby.message.edit(embed=lobby.embed(), view=lobby)
            runner = {
                "race": self._run_race,
                "bomb": self._run_bomb,
                "typing": self._run_typing,
                "russian": self._run_russian,
                "fazoura": self._run_fazoura,
                "scramble": self._run_scramble,
                "trivia": self._run_trivia,
                "memory": self._run_memory_group,
                "genius": self._run_genius,
                "mafia": self._run_mafia,
                "spy": self._run_spy,
                "truthdare": self._run_truthdare,
                "kuttweet": self._run_kuttweet,
            }[game_key]
            await runner(lobby)
        except Exception:
            log.exception("Group game crashed (%s)", game_key)
            await self._refund_all(lobby)   # لو اللعبة وقعت الرهانات بترجع (ما بيتحسبش لو اتدفعت الجايزة)
            raise
        finally:
            for m in lobby.players.values():
                self.busy_users.discard((gid, m.id))
            self.busy_users.discard(key)
            self.busy_channels.discard(message.channel.id)

    # ───── 🕵️ المافيا ─────
    async def _run_mafia(self, lobby: GroupLobbyView) -> None:
        assert lobby.message
        game = MafiaGame(self, lobby)
        self.mafia_games[lobby.message.channel.id] = game
        try:
            await game.run()
        finally:
            game.phase = "done"
            self.mafia_games.pop(lobby.message.channel.id, None)

    # ───── 🕵️ الجاسوس ─────
    async def _run_spy(self, lobby: GroupLobbyView) -> None:
        assert lobby.message
        game = SpyGame(self, lobby)
        self.spy_games[lobby.message.channel.id] = game
        try:
            await game.run()
        finally:
            game.phase = "done"
            self.spy_games.pop(lobby.message.channel.id, None)

    # ───── 🎭 صراحة وتحدي ─────
    async def _run_truthdare(self, lobby: GroupLobbyView) -> None:
        await TruthDareGame(self, lobby).run()

    # ───── 🐦 كت تويت ─────
    async def _run_kuttweet(self, lobby: GroupLobbyView) -> None:
        await KutTweetGame(self, lobby).run()

    # ───── 🐪 سباق الجمال ─────
    async def _collect_correct(
        self, channel: discord.abc.Messageable, ids: set[int], answer: str, seconds: float
    ) -> list[discord.Member]:
        """بيجمع اللي جاوبوا صح بالترتيب (كل لاعب مرة واحدة) لحد ما الوقت يخلص أو الكل يجاوب."""
        order: list[discord.Member] = []
        seen: set[int] = set()
        deadline = time.monotonic() + seconds
        while len(seen) < len(ids):
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                m = await self.bot.wait_for(
                    "message",
                    timeout=left,
                    check=lambda x: x.channel.id == channel.id  # type: ignore[attr-defined]
                    and x.author.id in ids and x.author.id not in seen and not x.author.bot,
                )
            except asyncio.TimeoutError:
                break
            if m.content.strip().translate(_ARABIC_DIGITS) == answer:
                seen.add(m.author.id)
                order.append(m.author)  # type: ignore[arg-type]
        return order

    async def _finish_scored(self, lobby: GroupLobbyView, players: list[discord.Member], score: dict[int, int], title: str) -> None:
        """نهاية الألعاب بالنقاط: الأعلى يكسب، ولو تعادل الرهانات بترجع للكل (من غير قرعة)."""
        top = max(score.values())
        leaders = [p for p in players if score[p.id] == top]
        board = "\n".join(f"{p.mention}: **{score[p.id]}** نقطة" for p in sorted(players, key=lambda x: -score[x.id]))
        if len(leaders) > 1:
            await self._draw(lobby, title, f"{board}\n\n🤝 تعادل بين {' و '.join(m.mention for m in leaders)}")
            return
        await self._award(lobby, leaders[0], title, board)

    async def _draw(self, lobby: GroupLobbyView, title: str, text: str) -> None:
        await self._refund_all(lobby)
        assert lobby.message
        card = {
            "game": GROUP_GLYPH.get(lobby.game_key, "ankh"), "title": lobby.game["title"], "outcome": "push",
            "headline": "محدش كسب", "detail": "الرهانات اترجعت للكل", "name": lobby.host.display_name,
            "badge": f"{len(lobby.players)} لاعبين",
            "stats": [
                ("الرهان", _fmt_coins(lobby.bet) if lobby.bet > 0 else "مجانية", "coin"),
                ("اللاعبين", str(len(lobby.players)), "users"),
            ],
        }
        await send_game_card(
            lobby.message.channel, card, lobby.host,
            fallback=make_embed(title, f"{text}\n\nمحدش كسب — الرهانات اتردّت للكل.", PUSH_COLOR),
            content=text.strip() or None,
        )

    async def _run_race(self, lobby: GroupLobbyView) -> None:
        players = list(lobby.players.values())
        ids = {p.id for p in players}
        pos = {p.id: 0 for p in players}
        first_hits = {p.id: 0 for p in players}
        emojis = ["🐪", "🐫", "🐎", "🦓", "🐘", "🦒", "🐂", "🐗", "🦌", "🐕"]
        icon = {p.id: emojis[i % len(emojis)] for i, p in enumerate(players)}

        def render(footer: str = "") -> discord.Embed:
            rows = []
            for p in players:
                n = min(pos[p.id], RACE_LENGTH)
                rows.append(f"**{p.display_name}**\n`🏁{'─' * (RACE_LENGTH - n)}`{icon[p.id]}`{'─' * n}`")
            return make_embed("🐪 سباق الجمال", "\n".join(rows) + (f"\n\n{footer}" if footer else ""))

        msg = lobby.message
        assert msg
        channel = msg.channel
        await msg.edit(
            embed=render("🚦 السباق بدأ! جاوب السؤال صح وبسرعة عشان جملك يتقدم ⚡"), view=None
        )
        await asyncio.sleep(3)
        winner: discord.Member | None = None
        for rnd in range(1, RACE_MAX_ROUNDS + 1):
            question, answer = _typing_question()
            await channel.send(embed=make_embed(f"🐪 الجولة {rnd}", f"{question}\n\n⏱️ {RACE_ROUND_SECONDS} ثانية"))
            order = await self._collect_correct(channel, ids, answer, RACE_ROUND_SECONDS)
            for i, m in enumerate(order):
                pos[m.id] += RACE_FIRST_STEPS if i == 0 else RACE_NEXT_STEPS
                if i == 0:
                    first_hits[m.id] += 1
            await msg.edit(embed=render())
            finished = [p for p in players if pos[p.id] >= RACE_LENGTH]
            if finished:
                rank = {m.id: i for i, m in enumerate(order)}
                winner = min(finished, key=lambda p: (-pos[p.id], rank.get(p.id, 99)))
                break
            await asyncio.sleep(1.5)
        if winner is None:   # الأسئلة خلصت ومحدش وصل: الأبعد يكسب، ولو تعادل الرهان بيترد
            ranked = sorted(players, key=lambda p: (pos[p.id], first_hits[p.id]), reverse=True)
            if len(ranked) > 1 and (pos[ranked[0].id], first_hits[ranked[0].id]) == (pos[ranked[1].id], first_hits[ranked[1].id]):
                await msg.edit(embed=render("🏁 السباق خلص بتعادل"))
                await self._draw(lobby, "🐪 نتيجة سباق الجمال", "السباق خلص بتعادل")
                return
            winner = ranked[0]
        await msg.edit(embed=render(f"🏁 {winner.mention} عدّى خط النهاية الأول!"))
        await self._award(lobby, winner, "🐪 نتيجة سباق الجمال", "الأسرع إجابة بيكسب السباق!")

    # ───── 💣 القنبلة + 🔫 الروليت الروسي (بقوا ألعاب مهارة بالأسئلة) ─────
    async def _avatar_bytes(self, member: discord.Member) -> bytes | None:
        try:
            return await member.display_avatar.replace(size=256, format="png").read()
        except Exception:
            return None

    async def _card_file(self, filename: str, render_fn, *args, **kwargs) -> discord.File | None:
        """بيرسم صورة في thread منفصل (عشان ميبطّلش البوت). لو الرسم فشل بيرجّع None واللعبة بتكمّل بالنص."""
        if not (GAME_CARDS_ENABLED and CARD_AVAILABLE):
            return None
        try:
            data = await render_limited(partial(render_fn, *args, **kwargs))
            return discord.File(io.BytesIO(data), filename=filename)
        except Exception:
            log.exception("russian card render failed (%s)", filename)
            return None

    async def _spin_file(self, names: list[str], target: int, avatars: list[bytes | None]) -> tuple[discord.File | None, int]:
        """GIF العجلة وهي بتلف. بيرجّع (الملف، مدّته بالملّي ثانية) أو (None, 0) لو فشل."""
        if not (GAME_CARDS_ENABLED and CARD_AVAILABLE):
            return None, 0
        try:
            data, ms = await render_limited(partial(render_russian_spin, names, target, avatars))
            return discord.File(io.BytesIO(data), filename="russian_spin.gif"), ms
        except Exception:
            log.exception("russian spin render failed")
            return None, 0

    async def _run_survival(
        self, lobby: GroupLobbyView, *, title: str, intro: str, question_fn, slowest_out: bool, images: bool = False,
    ) -> None:
        """كل جولة سؤال. slowest_out=True: اللي ما جاوبش بيطلع ولو الكل جاوب بيطلع آخر واحد.
        slowest_out=False: اللي ما جاوبش في الوقت بيطلع والوقت بيقل كل جولة لو محدش طلع."""
        alive = list(lobby.players.values())
        assert lobby.message
        channel = lobby.message.channel
        intro_embed = make_embed(title, intro)
        banner = await self._card_file("russian_banner.png", render_russian_banner) if images else None
        if banner:
            intro_embed.set_image(url="attachment://russian_banner.png")
            await channel.send(embed=intro_embed, file=banner)
        else:
            await channel.send(embed=intro_embed)
        await asyncio.sleep(3)
        seconds = float(SURV_START_SECONDS)
        avatar_cache: dict[int, bytes | None] = {}
        empty_rounds = 0
        rnd = 0
        while len(alive) > 1 and rnd < SURV_MAX_ROUNDS:
            rnd += 1
            question, answer = question_fn()
            names = " • ".join(m.display_name for m in alive)
            await channel.send(
                embed=make_embed(f"{title} • الجولة {rnd}", f"{question}\n\n⏱️ {int(seconds)} ثانية\n👥 لسه في اللعبة: {names}", LOSE_COLOR)
            )
            order = await self._collect_correct(channel, {m.id for m in alive}, answer, seconds)
            ok_ids = {m.id for m in order}
            missed = [m for m in alive if m.id not in ok_ids]
            if not order:
                out: list[discord.Member] = []   # محدش جاوب: الجولة بتتلغي (مفيش حد بيطلع)
                empty_rounds += 1
                text = f"⌛ محدش جاوب! الإجابة `{answer}` — الجولة اتلغت."
            else:
                empty_rounds = 0
                out = missed if missed else ([order[-1]] if slowest_out else [])
                if out:
                    why = "ما جاوبش صح" if missed else "كان الأبطأ"
                    text = f"💥 طلع: {' • '.join(m.mention for m in out)} ({why}). الإجابة `{answer}`"
                else:
                    text = f"✅ الكل جاوب صح (`{answer}`) — الوقت بيقل! 🔥"
            before = list(alive)
            for m in out:
                alive.remove(m)
            if not slowest_out and not out:
                seconds = max(SURV_MIN_SECONDS, seconds * 0.8)
            result = make_embed(f"{title} • نتيجة الجولة {rnd}", f"{text}\n👥 فاضلين: {len(alive)}")
            wheel = None
            if images and out and RUSSIAN_SPIN_GIF:   # عجلة بتلف وتقف على أول واحد طلع، وشريحته بتختفي
                idx0 = {m.id: i for i, m in enumerate(before)}
                for m in before:
                    if m.id not in avatar_cache:
                        avatar_cache[m.id] = await self._avatar_bytes(m)
                spin, ms = await self._spin_file(
                    [m.display_name for m in before], idx0[out[0].id], [avatar_cache[m.id] for m in before],
                )
                if spin:
                    spin_embed = make_embed(f"{title} • الجولة {rnd}", "🎡 العجلة بتلف... مين اللي هيطلع؟")
                    spin_embed.set_image(url="attachment://russian_spin.gif")
                    spin_msg = await channel.send(embed=spin_embed, file=spin)
                    await asyncio.sleep(ms / 1000 + 1.0)
                    if RUSSIAN_SPIN_DELETE and spin_msg is not None:   # "وبعدها تختفي"
                        try:
                            await spin_msg.delete()
                        except discord.HTTPException:
                            pass
            if images and out:   # عجلة اللاعبين: المؤشر على أول واحد طلع، واللي طلعوا متعلّمين
                idx = {m.id: i for i, m in enumerate(before)}
                first = out[0]
                wheel = await self._card_file(
                    "russian_wheel.png", render_russian_wheel,
                    [m.display_name for m in before], pointer=idx[first.id], out={idx[m.id] for m in out},
                    avatar_bytes=await self._avatar_bytes(first),
                    caption=f"خرج من اللعبة: {out[0].display_name}" + (f" +{len(out) - 1}" if len(out) > 1 else ""),
                    sub_caption=f"الجولة {rnd} • فاضلين {len(alive)}",
                )
            if wheel:
                result.set_image(url="attachment://russian_wheel.png")
                await channel.send(embed=result, file=wheel)
            else:
                await channel.send(embed=result)
            if empty_rounds >= 3:
                break
            if len(alive) > 1:
                await asyncio.sleep(2.5)
        if len(alive) == 1:
            if images:
                card = await self._card_file(
                    "russian_winner.png", render_russian_winner, alive[0].display_name, await self._avatar_bytes(alive[0]),
                )
                if card:
                    await channel.send(file=card)
            await self._award(lobby, alive[0], f"{title} • النتيجة", "آخر ناجي في الغرفة!")
        else:
            await self._draw(lobby, f"{title} • النتيجة", "اللعبة خلصت من غير فايز واضح")

    async def _run_bomb(self, lobby: GroupLobbyView) -> None:
        await self._run_survival(
            lobby, title="💣 القنبلة الموقوتة",
            intro="القنبلة هتنفجر على أبطأ واحد! كل جولة سؤال: اللي ما يجاوبش صح بيطلع، ولو الكل جاوب بيطلع آخر واحد جاوب. 🔥",
            question_fn=_typing_question, slowest_out=True,
        )

    # ───── ⌨️ اسرع واحد ─────
    async def _run_typing(self, lobby: GroupLobbyView) -> None:
        players = list(lobby.players.values())
        ids = {p.id for p in players}
        score = {p.id: 0 for p in players}
        assert lobby.message
        channel = lobby.message.channel
        await channel.send(
            embed=make_embed(
                "⌨️ اسرع واحد",
                f"أول واحد يوصل لـ **{TYPING_TARGET} نقاط** يكسب! استعدوا... 🏁",
            )
        )
        await asyncio.sleep(3)
        for rnd in range(1, TYPING_MAX_ROUNDS + 1):
            question, answer = _typing_question()
            await channel.send(embed=make_embed(f"الجولة {rnd}", f"{question}\n\n⏱️ عندكم {TYPING_ROUND_SECONDS} ثانية"))
            answered: discord.Member | None = None
            deadline = time.monotonic() + TYPING_ROUND_SECONDS
            while answered is None:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                try:
                    m = await self.bot.wait_for(
                        "message",
                        timeout=left,
                        check=lambda x: x.channel.id == channel.id and x.author.id in ids and not x.author.bot,
                    )
                except asyncio.TimeoutError:
                    break
                if m.content.strip().translate(_ARABIC_DIGITS) == answer:
                    answered = m.author  # type: ignore[assignment]
            if answered is None:
                await channel.send(f"⌛ محدش جاوب! الإجابة كانت `{answer}`")
            else:
                score[answered.id] += 1
                await channel.send(f"⚡ {answered.mention} جاوب صح! (+1)")
            board = " | ".join(f"{p.display_name}: **{score[p.id]}**" for p in players)
            if max(score.values()) >= TYPING_TARGET:
                break
            await channel.send(f"📊 {board}")
            await asyncio.sleep(2)
        await self._finish_scored(lobby, players, score, "⌨️ نتيجة اسرع واحد")  # type: ignore[attr-defined]

    # ───── 🔫 الروليت الروسي ─────
    async def _run_russian(self, lobby: GroupLobbyView) -> None:
        await self._run_survival(
            lobby, title="🔫 الروليت الروسي",
            intro="كل جولة مسألة حسابية والوقت بيقل مع كل جولة. اللي يغلط أو يتأخر بيطلع، وآخر واحد يفضل يكسب! 😬",
            question_fn=lambda: (lambda e, a: (f"🧮 احسب بسرعة:\n## `{e} = ؟`", a))(*make_math_question()),
            slowest_out=False, images=True,
        )

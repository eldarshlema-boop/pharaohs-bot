"""لعبة المافيا."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import random
import time

import discord

from pharaohs.config.games import (
    MAFIA_DISCUSS_SECONDS,
    MAFIA_MAX_ROUNDS,
    MAFIA_NIGHT_MIN_SECONDS,
    MAFIA_NIGHT_SECONDS,
    MAFIA_ROLE_SECONDS,
    MAFIA_VOTE_SECONDS,
)
from pharaohs.games.duel import PUSH_COLOR
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.cogs.group_games import GroupGames
    from pharaohs.games.lobby import GroupLobbyView


# ═════════════════════════════ 🕵️ المافيا ═════════════════════════════
MAFIA_ROLES: dict[str, tuple[str, str, str]] = {
    "mafia": ("🔪", "مافيا", "بتقتلوا واحد كل ليلة (بتتفقوا عليه بالتصويت). هدفكم تبقوا أكتر من المواطنين أو زيهم."),
    "doctor": ("🩺", "الدكتور", "كل ليلة بتختار واحد تحميه من القتل (ينفع نفسك، بس مش نفس الشخص ليلتين ورا بعض)."),
    "detective": ("🕵️", "المحقق", "كل ليلة بتكشف هل واحد معين مافيا ولا لأ. استخدم المعلومة بحكمة!"),
    "citizen": ("👤", "مواطن", "مفيش قدرة خاصة. اتناقش وصوّت بالنهار عشان تطلّع المافيا."),
}


def mafia_role_counts(n: int) -> dict[str, int]:
    mafia = 1 if n <= 6 else (2 if n <= 9 else 3)
    return {"mafia": mafia, "doctor": 1, "detective": 1, "citizen": n - mafia - 2}


def mafia_tally(votes: dict[int, int]) -> tuple[int | None, dict[int, int]]:
    """(الفايز بالأغلبية أو None لو تعادل/مفيش أصوات, عدد الأصوات لكل لاعب)."""
    counts: dict[int, int] = {}
    for t in votes.values():
        counts[t] = counts.get(t, 0) + 1
    if not counts:
        return None, counts
    top = max(counts.values())
    leaders = [t for t, c in counts.items() if c == top]
    return (leaders[0] if len(leaders) == 1 else None), counts


def mafia_pick(votes: dict[int, int]) -> int | None:
    """ضحية الليل: الأكتر أصواتًا بين المافيا، ولو تعادل أول واحد اتصوّت عليه."""
    counts: dict[int, int] = {}
    for t in votes.values():
        counts[t] = counts.get(t, 0) + 1
    if not counts:
        return None
    top = max(counts.values())
    return next(t for t, c in counts.items() if c == top)


class _MafiaRoleView(discord.ui.View):
    """زرار 'شوف دورك' (دايم طول اللعبة): بيرد على اللاعب برسالة ليه هو بس."""

    def __init__(self, game: "MafiaGame") -> None:
        super().__init__(timeout=None)
        self.game = game

    @discord.ui.button(label="شوف دورك", emoji="🎭", style=discord.ButtonStyle.primary)
    async def reveal(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if interaction.user.id not in self.game.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        await interaction.response.send_message(self.game.role_text(interaction.user.id), ephemeral=True)


class _MafiaPickView(discord.ui.View):
    """قايمة اختيار سرية (ephemeral): ضحية / حماية / تحقيق / تصويت."""

    def __init__(self, game: "MafiaGame", action: str, options: list[discord.Member], placeholder: str) -> None:
        super().__init__(timeout=60)
        self.game = game
        self.action = action
        self.select = discord.ui.Select(
            placeholder=placeholder, min_values=1, max_values=1,
            options=[discord.SelectOption(label=m.display_name[:100], value=str(m.id)) for m in options],
        )
        self.select.callback = self._callback  # type: ignore[assignment]
        self.add_item(self.select)

    async def _callback(self, interaction: discord.Interaction) -> None:
        await self.game.on_pick(interaction, self.action, int(self.select.values[0]))


class _MafiaNightView(discord.ui.View):
    def __init__(self, game: "MafiaGame") -> None:
        super().__init__(timeout=None)   # الوقت بتتحكم فيه اللعبة نفسها
        self.game = game

    @discord.ui.button(label="نفّذ دورك", emoji="🌙", style=discord.ButtonStyle.secondary)
    async def act(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.open_night_menu(interaction)


class _MafiaVoteView(discord.ui.View):
    def __init__(self, game: "MafiaGame") -> None:
        super().__init__(timeout=None)
        self.game = game

    @discord.ui.button(label="صوّت", emoji="🗳️", style=discord.ButtonStyle.danger)
    async def vote(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.game.open_vote_menu(interaction)


class MafiaGame:
    """لعبة مافيا واحدة: توزيع الأدوار، ليل (قرارات سرية)، نهار (نقاش + تصويت)، لحد ما فريق يكسب."""

    def __init__(self, cog: "GroupGames", lobby: GroupLobbyView) -> None:
        assert lobby.message
        self.cog = cog
        self.lobby = lobby
        self.channel = lobby.message.channel
        self.players: list[discord.Member] = list(lobby.players.values())
        self.by_id = {p.id: p for p in self.players}
        self.roles: dict[int, str] = {}
        self.alive_ids: list[int] = [p.id for p in self.players]
        self.dead_ids: set[int] = set()
        self.phase = "setup"          # setup | night | discuss | vote | done
        self.round_no = 0
        self.mafia_votes: dict[int, int] = {}
        self.save_target: int | None = None
        self.last_saved: int | None = None
        self.checked: set[int] = set()
        self.day_votes: dict[int, int] = {}
        self._night_event = asyncio.Event()
        self._vote_event = asyncio.Event()
        self._night_t0 = 0.0
        self._night_end_scheduled = False
        self.vote_msg: discord.Message | None = None
        self.role_view: _MafiaRoleView | None = None

    # ───── أدوات ─────
    def mention(self, uid: int) -> str:
        return self.by_id[uid].mention

    def role_label(self, uid: int) -> str:
        e, n, _ = MAFIA_ROLES[self.roles[uid]]
        return f"{e} {n}"

    def alive_members(self) -> list[discord.Member]:
        return [self.by_id[u] for u in self.alive_ids]

    def alive_text(self) -> str:
        return " • ".join(m.mention for m in self.alive_members())

    def should_mute(self, uid: int) -> bool:
        """الليل صمت للكل، واللي مات ميتكلمش (البوت بيمسح رسايلهم لو معاه صلاحية)."""
        return uid in self.by_id and self.phase != "done" and (self.phase == "night" or uid in self.dead_ids)

    def assign_roles(self) -> None:
        counts = mafia_role_counts(len(self.players))
        pool = [r for r, c in counts.items() for _ in range(c)]
        random.shuffle(pool)
        self.roles = {p.id: r for p, r in zip(self.players, pool)}

    def role_text(self, uid: int) -> str:
        role = self.roles[uid]
        e, n, desc = MAFIA_ROLES[role]
        text = f"{e} إنت **{n}**\n{desc}"
        if role == "mafia":
            mates = [self.mention(u) for u, r in self.roles.items() if r == "mafia" and u != uid]
            text += "\n\n🔪 زمايلك في المافيا: " + (" • ".join(mates) if mates else "إنت لوحدك!")
        if uid in self.dead_ids:
            text += "\n\n💀 إنت خرجت من اللعبة (متتكلمش في الشات لحد ما تخلص)."
        return text

    def check_win(self) -> str | None:
        mafia = sum(1 for u in self.alive_ids if self.roles[u] == "mafia")
        others = len(self.alive_ids) - mafia
        if mafia == 0:
            return "citizens"
        if mafia >= others:
            return "mafia"
        return None

    def kill(self, uid: int) -> None:
        if uid in self.alive_ids:
            self.alive_ids.remove(uid)
            self.dead_ids.add(uid)

    # ───── السير ─────
    async def run(self) -> None:
        self.assign_roles()
        await self.announce_roles()
        winner: str | None = None
        for _ in range(MAFIA_MAX_ROUNDS):
            victim = await self.night()
            await self.morning(victim)
            winner = self.check_win()
            if winner:
                break
            await self.day()
            winner = self.check_win()
            if winner:
                break
        await self.finish(winner)

    async def announce_roles(self) -> None:
        counts = mafia_role_counts(len(self.players))
        self.role_view = _MafiaRoleView(self)
        await self.channel.send(
            embed=make_embed(
                "🕵️ المافيا — اللعبة بدأت!",
                f"اتوزعت الأدوار سرًا على **{len(self.players)}** لاعب: "
                f"**{counts['mafia']}** مافيا 🔪 • دكتور 🩺 • محقق 🕵️ • **{counts['citizen']}** مواطن 👤\n\n"
                f"دوس **شوف دورك** عشان تعرف دورك (الرد ليك إنت بس).\n"
                f"• الليل: صمت تام، كل واحد يدوس زرار الليل وينفّذ دوره.\n"
                f"• النهار: نقاش ثم تصويت على المشتبه فيه.\n"
                f"• اللي بيموت بيخرج ومبيتكلمش.\n\nاللاعبين: {self.alive_text()}",
            ),
            view=self.role_view,
        )
        await asyncio.sleep(MAFIA_ROLE_SECONDS)

    # ───── الليل ─────
    def night_done(self) -> bool:
        for uid in self.alive_ids:
            role = self.roles[uid]
            if role == "mafia" and uid not in self.mafia_votes:
                return False
            if role == "doctor" and self.save_target is None:
                return False
            if role == "detective" and uid not in self.checked:
                return False
        return True

    def _maybe_end_night(self) -> None:
        if self.phase == "night" and not self._night_end_scheduled and self.night_done():
            self._night_end_scheduled = True
            delay = max(0.0, MAFIA_NIGHT_MIN_SECONDS - (time.monotonic() - self._night_t0))
            asyncio.get_running_loop().call_later(delay, self._night_event.set)

    async def night(self) -> int | None:
        self.round_no += 1
        self.mafia_votes, self.save_target, self.checked = {}, None, set()
        self._night_event = asyncio.Event()
        self._night_end_scheduled = False
        self._night_t0 = time.monotonic()
        self.phase = "night"
        view = _MafiaNightView(self)
        msg = await self.channel.send(
            embed=make_embed(
                f"🌙 الليلة {self.round_no}",
                "المدينة نامت... 😴 **صمت تام في الشات!**\n"
                "كل واحد يدوس **نفّذ دورك** (حتى لو مواطن، عشان محدش يعرف مين صاحب دور).\n\n"
                f"⏳ الليل بينتهي <t:{int(time.time()) + MAFIA_NIGHT_SECONDS}:R>",
                0x1B2A49,
            ),
            view=view,
        )
        self._maybe_end_night()
        try:
            await asyncio.wait_for(self._night_event.wait(), timeout=MAFIA_NIGHT_SECONDS)
        except asyncio.TimeoutError:
            pass
        self.phase = "morning"
        view.stop()
        try:
            await msg.edit(view=None)
        except discord.HTTPException:
            pass
        target = mafia_pick(self.mafia_votes)
        saved = target is not None and target == self.save_target
        self.last_saved = self.save_target
        if target is None or saved:
            return None
        self.kill(target)
        return target

    async def open_night_menu(self, interaction: discord.Interaction) -> None:
        uid = interaction.user.id
        if uid not in self.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        if uid not in self.alive_ids:
            await interaction.response.send_message("إنت خرجت من اللعبة 💀", ephemeral=True)
            return
        if self.phase != "night":
            await interaction.response.send_message("الليل خلص ⏰", ephemeral=True)
            return
        role = self.roles[uid]
        alive = self.alive_members()
        if role == "mafia":
            if uid in self.mafia_votes:
                await interaction.response.send_message(f"إنت اخترت قبل كده: **{self.by_id[self.mafia_votes[uid]].display_name}** 🔪", ephemeral=True)
                return
            action, text, opts = "kill", "🔪 اختار ضحية الليلة:", [m for m in alive if self.roles[m.id] != "mafia"]
        elif role == "doctor":
            if self.save_target is not None:
                await interaction.response.send_message(f"إنت اخترت قبل كده: **{self.by_id[self.save_target].display_name}** 🩺", ephemeral=True)
                return
            action, text, opts = "save", "🩺 اختار مين تحميه الليلة:", [m for m in alive if m.id != self.last_saved]
        elif role == "detective":
            if uid in self.checked:
                await interaction.response.send_message("إنت حققت الليلة دي خلاص 🕵️", ephemeral=True)
                return
            action, text, opts = "check", "🕵️ اختار مين تتحقق منه:", [m for m in alive if m.id != uid]
        else:
            action, text, opts = "decoy", "😴 مفيش دور ليك الليلة، بس تقدر تراقب حد:", [m for m in alive if m.id != uid]
        await interaction.response.send_message(
            text, view=_MafiaPickView(self, action, opts, "اختار لاعب"), ephemeral=True
        )

    # ───── الصبح والنهار ─────
    async def morning(self, victim: int | None) -> None:
        if victim is None:
            text = "☀️ الصبح طلع والليلة عدّت من غير ضحايا 🙏"
        else:
            text = f"☀️ الصبح طلع ولقينا {self.mention(victim)} ميت 💀\nكان **{self.role_label(victim)}**."
        await self.channel.send(
            embed=make_embed(f"☀️ الصبح — اليوم {self.round_no}", f"{text}\n\n👥 لسه في اللعبة ({len(self.alive_ids)}): {self.alive_text()}")
        )

    async def day(self) -> None:
        self.phase = "discuss"
        await self.channel.send(
            embed=make_embed(
                "🗣️ وقت النقاش",
                "اتناقشوا! مين المشتبه فيه؟ مين بيتصرف غريب؟ 🤔\n"
                f"⏳ التصويت هيبدأ <t:{int(time.time()) + MAFIA_DISCUSS_SECONDS}:R>",
            )
        )
        await asyncio.sleep(MAFIA_DISCUSS_SECONDS)
        self.day_votes = {}
        self._vote_event = asyncio.Event()
        self.phase = "vote"
        view = _MafiaVoteView(self)
        self.vote_msg = await self.channel.send(embed=self._vote_embed(), view=view)
        try:
            await asyncio.wait_for(self._vote_event.wait(), timeout=MAFIA_VOTE_SECONDS)
        except asyncio.TimeoutError:
            pass
        self.phase = "tally"
        view.stop()
        try:
            await self.vote_msg.edit(view=None)
        except discord.HTTPException:
            pass
        target, counts = mafia_tally(self.day_votes)
        lines = [f"{self.mention(t)}: **{c}** صوت" for t, c in sorted(counts.items(), key=lambda kv: -kv[1])]
        board = "\n".join(lines) or "محدش صوّت."
        if target is None:
            result = "⚖️ التصويت اتعادل (أو محدش صوّت) — **محدش اتشال النهارده**."
        else:
            self.kill(target)
            result = f"⚖️ الأغلبية اختارت {self.mention(target)}... كان **{self.role_label(target)}**! 💀"
        await self.channel.send(embed=make_embed("🗳️ نتيجة التصويت", f"{board}\n\n{result}"))

    def _vote_embed(self) -> discord.Embed:
        return make_embed(
            "🗳️ التصويت",
            f"دوس **صوّت** واختار اللي عايز تطلّعه (ينفع تغيّر صوتك قبل ما الوقت يخلص).\n"
            f"📊 صوّت **{len(self.day_votes)}/{len(self.alive_ids)}**\n"
            f"⏳ التصويت بينتهي <t:{int(time.time()) + MAFIA_VOTE_SECONDS}:R>",
        )

    async def open_vote_menu(self, interaction: discord.Interaction) -> None:
        uid = interaction.user.id
        if uid not in self.by_id:
            await interaction.response.send_message("إنت مش في اللعبة دي 😅", ephemeral=True)
            return
        if uid not in self.alive_ids:
            await interaction.response.send_message("اللي مات مبيصوّتش 💀", ephemeral=True)
            return
        if self.phase != "vote":
            await interaction.response.send_message("التصويت خلص ⏰", ephemeral=True)
            return
        opts = [m for m in self.alive_members() if m.id != uid]
        await interaction.response.send_message(
            "🗳️ اختار اللي عايز تطلّعه:", view=_MafiaPickView(self, "vote", opts, "اختار لاعب"), ephemeral=True
        )

    # ───── استلام الاختيارات السرية ─────
    async def on_pick(self, interaction: discord.Interaction, action: str, target_id: int) -> None:
        uid = interaction.user.id

        async def reply(text: str) -> None:
            await interaction.response.edit_message(content=text, view=None)

        if uid not in self.alive_ids:
            await reply("إنت خرجت من اللعبة 💀")
            return
        if (action == "vote" and self.phase != "vote") or (action != "vote" and self.phase != "night"):
            await reply("الوقت خلص ⏰")
            return
        if target_id not in self.alive_ids:
            await reply("اللاعب ده مبقاش في اللعبة.")
            return
        name = self.by_id[target_id].display_name
        role = self.roles[uid]
        if action == "kill":
            if role != "mafia" or self.roles[target_id] == "mafia":
                await reply("اختيار مش صحيح.")
                return
            self.mafia_votes[uid] = target_id
            await reply(f"🔪 اخترت **{name}**")
        elif action == "save":
            if role != "doctor" or target_id == self.last_saved:
                await reply("اختيار مش صحيح.")
                return
            self.save_target = target_id
            await reply(f"🩺 هتحمي **{name}** الليلة")
        elif action == "check":
            if role != "detective" or target_id == uid or uid in self.checked:
                await reply("اختيار مش صحيح.")
                return
            self.checked.add(uid)
            verdict = "🔪 **مافيا!**" if self.roles[target_id] == "mafia" else "✅ مش مافيا"
            await reply(f"🔍 نتيجة التحقيق في **{name}**: {verdict}")
        elif action == "decoy":
            await reply(f"👀 راقبت **{name}** الليلة")
        elif action == "vote":
            if target_id == uid:
                await reply("مينفعش تصوّت لنفسك 😅")
                return
            self.day_votes[uid] = target_id
            await reply(f"🗳️ صوّتّ ضد **{name}**")
            if self.vote_msg is not None:
                try:
                    await self.vote_msg.edit(embed=self._vote_embed())
                except discord.HTTPException:
                    pass
            if len(self.day_votes) >= len(self.alive_ids):
                self._vote_event.set()
            return
        self._maybe_end_night()

    # ───── النهاية ─────
    async def finish(self, winner: str | None) -> None:
        self.phase = "done"
        if self.role_view is not None:
            self.role_view.stop()
        groups: dict[str, list[str]] = {r: [] for r in MAFIA_ROLES}
        for p in self.players:
            groups[self.roles[p.id]].append(f"{'💀' if p.id in self.dead_ids else '✅'} {p.mention}")
        reveal = "\n".join(f"{MAFIA_ROLES[r][0]} **{MAFIA_ROLES[r][1]}**: " + " • ".join(v) for r, v in groups.items() if v)
        if winner is None:
            await self.cog._refund_all(self.lobby)
            await self.channel.send(
                embed=make_embed("🕵️ المافيا — انتهت من غير فايز", f"{reveal}\n\nاللعبة طولت أوي، والرهانات اترجعت.", PUSH_COLOR)
            )
            return
        team = [p for p in self.players if (self.roles[p.id] == "mafia") == (winner == "mafia")]
        title = "🔪 المافيا كسبت!" if winner == "mafia" else "🎉 المواطنين كسبوا!"
        await self.cog._award_team(self.lobby, team, f"🕵️ {title}", f"{reveal}")

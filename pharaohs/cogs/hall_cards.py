"""ورق الألوان: لعبة ورق ألوان لـ 2-8 لاعبين. الورق كله على السيرفر، وكل لاعب بيشوف إيده بس."""
from __future__ import annotations

import asyncio, random, time

import discord

from pharaohs.logsetup import log

COLORS, TURN = "rgby", 30


def new_deck() -> list[str]:
    deck = [c + v for c in COLORS for v in ["0", *[*"123456789", "S", "R", "D"] * 2]]
    deck += ["wW", "wF"] * 4          # تغيير لون / +4
    random.shuffle(deck)
    return deck


class Table:
    def __init__(self, room) -> None:
        self.room = room
        self.seats: list[int] = []
        self.hands: dict[int, list[str]] = {}
        self.deck, self.pile, self.safe = [], [], set()
        self.phase, self.msg, self.color = "lobby", "", "r"
        self.turn, self.dir, self.drawn, self.end = 0, 1, False, 0.0
        self.task = None
        self.opts = {"time": TURN, "stack": False, "seven": False, "teams": False}
        self.pend, self.chat, self.said, self.avatars = None, [], {}, {}

    def name(self, uid: int) -> str:
        return self.room.names.get(uid, "لاعب")

    def take(self, uid: int, n: int) -> None:
        for _ in range(n):
            if not self.deck:
                self.deck, self.pile = self.pile[:-1], self.pile[-1:]
                random.shuffle(self.deck)
            if self.deck:
                self.hands[uid].append(self.deck.pop())
        self.safe.discard(uid)

    def playable(self, card: str) -> bool:
        if self.pend:      # عليك سحب: يا تكدّس يا تسحب
            return self.opts["stack"] and (card[1] == "F" or card[1] == "D" == self.pend["kind"])
        return card[0] in ("w", self.color) or card[1] == self.pile[-1][1]

    def advance(self, steps: int = 1) -> None:
        self.turn = (self.turn + self.dir * steps) % len(self.seats)
        self.drawn, self.end = False, time.monotonic() + self.opts["time"]

    def start(self) -> None:
        self.deck, self.safe, self.pend = new_deck(), set(), None
        self.hands = {u: [self.deck.pop() for _ in range(7)] for u in self.seats}
        first = next(c for c in self.deck if c[1].isdigit())
        self.deck.remove(first)
        self.pile, self.color = [first], first[0]
        self.phase, self.turn, self.dir, self.msg = "play", 0, 1, "بدأ الماتش"
        self.advance(0)
        if self.task:
            self.task.cancel()
        self.task = asyncio.create_task(self.clock())

    def partner(self, uid: int) -> int:
        if not self.opts["teams"] or uid not in self.seats:
            return 0
        return self.seats[(self.seats.index(uid) + len(self.seats) // 2) % len(self.seats)]

    def win(self) -> bool:
        for u in self.seats:
            if not self.hands[u]:
                mate = self.partner(u)
                self.phase = "end"
                self.msg = f"🏆 {self.name(u)}" + (f" و{self.name(mate)}" if mate else "") + " كسبوا!" if mate else f"🏆 {self.name(u)} كسب!"
                return True
        return False

    def play(self, uid: int, i: int, color: str, target: int) -> None:
        hand = self.hands[uid]
        if not 0 <= i < len(hand) or not self.playable(hand[i]) or (self.drawn and i != len(hand) - 1):
            return
        card = hand[i]
        others = [u for u in self.seats if u != uid]
        swap = self.opts["seven"] and card[1] == "7" and len(hand) > 1
        if (card[0] == "w" and color not in tuple(COLORS)) or (swap and not 0 <= target < len(others)):
            return
        bluff = any(c[0] == self.color for c in hand)
        self.pile.append(hand.pop(i))
        self.color = color if card[0] == "w" else card[0]
        self.msg = f"{self.name(uid)} لعب ورقة"
        if self.win():
            return
        v, steps = card[1], 1
        if v == "R":
            self.dir *= -1
            steps = 2 if len(self.seats) == 2 else 1
        elif v == "S":
            steps = 2
        elif v in "DF":
            n = (self.pend["n"] if self.pend else 0) + (2 if v == "D" else 4)
            self.pend = {"n": n, "kind": v, "by": uid, "bluff": bluff}
        elif swap:
            other = others[target]
            self.hands[uid], self.hands[other] = self.hands[other], hand
            self.msg = f"🔁 {self.name(uid)} بدّل ورقه مع {self.name(other)}"
        elif v == "0" and self.opts["seven"]:
            old = [self.hands[u] for u in self.seats]
            for k, u in enumerate(self.seats):
                self.hands[u] = old[(k - self.dir) % len(old)]
            self.msg = "🔄 الورق كله لف"
        self.advance(steps)

    def penalty(self, uid: int, challenge: bool) -> None:
        pend, self.pend = self.pend, None
        if challenge and pend["bluff"]:
            self.take(pend["by"], pend["n"])
            self.msg = f"⚖ {self.name(pend['by'])} كان بيغش وسحب {pend['n']}"
            self.end = time.monotonic() + self.opts["time"]
            return
        n = pend["n"] + (2 if challenge else 0)
        self.take(uid, n)
        self.msg = f"{self.name(uid)} سحب {n}"
        self.advance()

    def say(self, name: str, text: str) -> None:
        self.chat = [*self.chat, [name[:32], text[:200]]][-30:]

    async def clock(self) -> None:
        while self.phase == "play" and self.room.socks:
            await asyncio.sleep(1)
            if self.phase == "play" and time.monotonic() >= self.end:
                uid = self.seats[self.turn]
                if self.pend:
                    self.penalty(uid, False)
                else:
                    if not self.drawn:
                        self.take(uid, 1)
                    self.msg = f"⏳ وقت {self.name(uid)} خلص"
                    self.advance()
                await self.push()

    def view(self, uid: int) -> dict:
        playing = self.phase == "play"
        mine = self.hands.get(uid, [])
        turn = self.seats[self.turn] if playing else 0
        can = [i for i, c in enumerate(mine) if turn == uid and self.playable(c) and (not self.drawn or i == len(mine) - 1)]
        return {
            "phase": self.phase, "msg": self.msg, "seated": uid in self.seats, "host": bool(self.seats) and self.seats[0] == uid,
            "opts": self.opts, "chat": self.chat,
            "pend": self.pend["n"] if self.pend and turn == uid else 0,
            "challenge": bool(self.pend) and turn == uid and self.pend["kind"] == "F",
            "mate": self.hands.get(self.partner(uid), []) if playing else [],
            "others": [self.name(u) for u in self.seats if u != uid],
            "players": [{"name": self.name(u), "img": self.avatars.get(u, ""), "n": len(self.hands.get(u, [])), "turn": u == turn, "me": u == uid} for u in self.seats],
            "hand": mine, "can": can, "mine": turn == uid, "drawn": self.drawn,
            "top": self.pile[-1] if self.pile else None, "color": self.color, "dir": self.dir,
            "time": max(0, int(self.end - time.monotonic())) if playing else 0,
            "call": playing and len(mine) <= 2 and uid not in self.safe and uid in self.seats,
            "catch": playing and any(u != uid and len(self.hands[u]) == 1 and u not in self.safe for u in self.seats),
        }

    async def push(self) -> None:
        for uid, ws in list(self.room.socks.items()):
            try:
                await ws.send_json({"c": self.view(uid)})
            except (ConnectionError, RuntimeError):
                pass

    async def handle(self, uid: int, d: dict) -> None:
        a = d.get("a")
        host = bool(self.seats) and self.seats[0] == uid
        if a == "chat":
            text = str(d.get("text", "")).strip()[:200]
            if not text or time.monotonic() - self.said.get(uid, 0) < 1.5:
                return
            self.said[uid] = time.monotonic()
            self.say(self.name(uid), text)
            channel = self.room.cog.bot.get_channel(self.room.channel_id)
            if channel:
                try:
                    safe = discord.utils.escape_markdown
                    await channel.send(f"🃏 **{safe(self.name(uid))}**: {safe(text)}", allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException:
                    log.warning("hall cards: couldn't send chat")
        elif self.phase != "play":
            self.seats = [u for u in self.seats if u in self.room.socks]
            if a == "join" and uid not in self.seats and len(self.seats) < 8:
                self.seats.append(uid)
                self.say("الترابيزة", f"{self.name(uid)} قعد")
            elif a == "leave" and uid in self.seats:
                self.seats.remove(uid)
            elif a == "cancel" and host:
                self.seats, self.phase, self.msg = [], "lobby", "صاحب الترابيزة لغاها"
            elif a == "opt" and host:
                key = d.get("k")
                if key == "time" and d.get("v") in (10, 15, 20, 30):
                    self.opts["time"] = d["v"]
                elif key in ("stack", "seven", "teams"):
                    self.opts[key] = not self.opts[key]
            elif a == "start" and host and len(self.seats) >= 2:
                if self.opts["teams"] and (len(self.seats) < 4 or len(self.seats) % 2):
                    self.msg = "الفرق محتاجة 4 أو 6 أو 8 لاعبين"
                else:
                    self.start()
        elif uid in self.seats:
            mine = self.seats[self.turn] == uid
            if a == "play" and mine:
                self.play(uid, int(d["i"]), str(d.get("color", "")), int(d.get("target", -1)))
            elif a == "draw" and mine and self.pend:
                self.penalty(uid, False)
            elif a == "challenge" and mine and self.pend and self.pend["kind"] == "F":
                self.penalty(uid, True)
            elif a == "draw" and mine and not self.drawn:
                self.take(uid, 1)
                self.drawn = True
                if not self.playable(self.hands[uid][-1]):
                    self.advance()
            elif a == "pass" and mine and self.drawn:
                self.advance()
            elif a == "call" and len(self.hands[uid]) <= 2:
                self.safe.add(uid)
                self.msg = f"📣 {self.name(uid)}: آخر ورقة!"
            elif a == "catch":
                for u in self.seats:
                    if u != uid and len(self.hands[u]) == 1 and u not in self.safe:
                        self.take(u, 2)
                        self.msg = f"🚨 {self.name(u)} نسي يعلن وسحب ورقتين"
        await self.push()

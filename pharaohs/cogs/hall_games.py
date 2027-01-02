"""ألعاب الصالة جوه الـ Activity. الرصيد والنتايج كلها على السيرفر، والمتصفح بيعرض بس."""
from __future__ import annotations

import asyncio, math, random, time

from pharaohs.config.games import BRAIN_SOLO_MAX, BRAIN_SOLO_MIN
from pharaohs.logsetup import log

SPEED, CAP, EDGE = 0.12, 20.0, 0.95


class HallGames:
    def __init__(self, bot) -> None:
        self.bot = bot
        self.rounds: dict[int, dict] = {}     # جولة واحدة شغالة لكل عضو
        self.tasks: set[asyncio.Task] = set()

    async def send(self, ws, gid: int, uid: int, **data) -> None:
        data["coins"] = (await self.bot.db.get_member(gid, uid))["coins"]
        try:
            await ws.send_json({"g": data})
        except (ConnectionError, RuntimeError):
            pass

    async def pay(self, r: dict, uid: int, mult: float) -> int:
        amount = int(r["bet"] * mult)
        await self.bot.db.credit(r["gid"], uid, amount, reason="hall_win")
        return amount

    async def handle(self, ws, gid: int, uid: int, d: dict) -> None:
        act, r = d.get("a"), self.rounds.get(uid)
        if act == "sync":
            extra = {"e": "hilo", "card": r["card"], "mult": r["mult"]} if r and r["game"] == "hilo" else {"e": "sync"}
            return await self.send(ws, gid, uid, **extra)
        if act in ("coin", "crash", "hilo"):
            bet = int(d.get("bet", 0))
            if r or not BRAIN_SOLO_MIN <= bet <= BRAIN_SOLO_MAX:
                msg = "خلّص الجولة اللي شغالة الأول" if r else f"الرهان من {BRAIN_SOLO_MIN} لـ {BRAIN_SOLO_MAX}"
                return await self.send(ws, gid, uid, e="err", msg=msg)
            r = self.rounds[uid] = {"game": act, "bet": bet, "gid": gid}   # بنحجز قبل أي await
            await self.bot.db.get_member(gid, uid)
            if not await self.bot.db.debit(gid, uid, bet, reason="hall_bet"):
                del self.rounds[uid]
                return await self.send(ws, gid, uid, e="err", msg="رصيدك مش كفاية")
            if act == "coin":
                face = random.choice(("h", "t"))
                won = await self.pay(r, uid, 1.9) if face == d.get("pick") else 0
                del self.rounds[uid]
                await self.send(ws, gid, uid, e="coin", face=face, won=won)
            elif act == "hilo":
                r.update(card=random.randrange(13), mult=1.0)
                await self.send(ws, gid, uid, e="hilo", card=r["card"], mult=1.0)
            else:
                r.update(point=max(1.0, min(CAP, round(EDGE / (1 - random.random()), 2))), start=time.monotonic())
                await self.send(ws, gid, uid, e="fly", speed=SPEED)
                task = asyncio.create_task(self.fly(ws, uid, r))
                self.tasks.add(task)
                task.add_done_callback(self.tasks.discard)
            return
        if not r or r["gid"] != gid:
            return
        if act == "cashout" and r["game"] == "crash":
            mult = math.exp(SPEED * (time.monotonic() - r["start"]))
            if mult < r["point"]:
                del self.rounds[uid]
                won = await self.pay(r, uid, mult)
                await self.send(ws, gid, uid, e="cashed", mult=mult, won=won, point=r["point"])
        elif r["game"] == "hilo" and act in ("hi", "lo"):
            cur = r["card"]
            chance = (12 - cur if act == "hi" else cur) / 13
            if not chance:
                return
            r["card"] = new = random.randrange(13)
            if (new > cur) if act == "hi" else (new < cur):
                r["mult"] = min(CAP, r["mult"] * EDGE / chance)
                if r["mult"] >= CAP:
                    return await self.handle(ws, gid, uid, {"a": "take"})
                await self.send(ws, gid, uid, e="hilo", card=new, mult=r["mult"])
            else:
                del self.rounds[uid]
                await self.send(ws, gid, uid, e="lost", card=new)
        elif r["game"] == "hilo" and act == "take" and r["mult"] > 1:
            del self.rounds[uid]
            won = await self.pay(r, uid, r["mult"])
            await self.send(ws, gid, uid, e="took", card=r["card"], won=won)

    async def fly(self, ws, uid: int, r: dict) -> None:
        await asyncio.sleep(math.log(r["point"]) / SPEED)
        if self.rounds.get(uid) is r:
            del self.rounds[uid]
            try:
                await self.send(ws, r["gid"], uid, e="boom", point=r["point"])
            except Exception:
                log.exception("hall: crash result failed")

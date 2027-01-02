"""الصالة (Discord Activity): «المقبرة». اختصارات: صالة / مقبرة."""
from __future__ import annotations

import asyncio, json, os, random, secrets, time
from pathlib import Path

import aiohttp, discord
from aiohttp import web
from discord.ext import commands
from discord.http import Route

from pharaohs.cogs.hall_cards import Table
from pharaohs.cogs.hall_games import HallGames
from pharaohs.logsetup import log

STATIC = Path(__file__).resolve().parent.parent / "activity"
GLYPHS = "🐍🦅👁🐝🏺🐫🐊🪲🌙☀🔥💧🗝🦂🐈📜⚖🪶👑🌾🐘🦉🐢🦁"
LEVELS = 3


class Room:
    def __init__(self, cog: "Arcade", channel_id: int) -> None:
        self.cog, self.channel_id = cog, channel_id
        self.names: dict[int, str] = {}
        self.socks: dict[int, web.WebSocketResponse] = {}
        self.phase, self.msg, self.level, self.step = "lobby", "", 1, 0
        self.order: list[str] = []
        self.own: dict[str, int] = {}
        self.clues: dict[int, list] = {}
        self.traitor: int | None = None
        self.votes: dict[int, int] = {}
        self.accused = False
        self.end = 0.0
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        ids = list(self.socks)[:8]
        self.traitor = random.choice(ids) if len(ids) >= 4 else None
        self.accused, self.level = False, 1
        self.build(ids)
        self.phase = "play"
        if self.task:
            self.task.cancel()
        self.task = asyncio.create_task(self.clock())

    def build(self, ids: list[int]) -> None:
        symbols = random.sample(list(GLYPHS), len(ids) * 3)
        self.own = {s: ids[i % len(ids)] for i, s in enumerate(symbols)}
        self.order = random.sample(symbols, min(len(symbols), 3 + self.level * 2))
        self.clues = {i: [] for i in ids}
        for n, s in enumerate(self.order):   # نص الخطوة بيروح لحد غير صاحب الرمز
            others = [i for i in ids if i != self.own[s]] or ids
            self.clues[min(others, key=lambda i: (len(self.clues[i]), random.random()))].append([n + 1, s])
        self.step, self.votes = 0, {}
        self.end = time.monotonic() + 45 + len(self.order) * 10

    async def clock(self) -> None:
        while self.phase == "play":
            if time.monotonic() >= self.end:
                await self.finish(False)
            await self.push()
            await asyncio.sleep(1)

    async def press(self, uid: int, symbol: str) -> None:
        owner = self.own.get(symbol)
        if self.phase != "play" or owner is None or (owner != uid and owner in self.socks):
            return
        if symbol != self.order[self.step]:
            self.end -= 12
            self.msg = f"❌ {self.names[uid]} داس غلط! الرمل نزل 12 ثانية"
            return
        self.step += 1
        self.msg = f"✅ {self.names[uid]} فتح القفل {self.step}"
        if self.step < len(self.order):
            return
        if self.level == LEVELS:
            await self.finish(True)
        else:
            self.level += 1
            self.build(list(self.clues))
            self.msg = f"🚪 الباب اتفتح! الأوضة {self.level}"

    def vote(self, uid: int, target: int) -> None:
        if self.phase != "play" or self.traitor is None or self.accused or target not in self.clues or uid not in self.clues:
            return
        self.votes[uid] = target
        if sum(1 for v in self.votes.values() if v == target) <= len(self.socks) // 2:
            return
        self.accused = True   # محاكمة واحدة بس في الماتش
        right = target == self.traitor
        self.end += 30 if right else -20
        self.msg = f"⚖ {self.names[target]} " + ("طلع الملعون! +30 ثانية" if right else "بريء... -20 ثانية")

    async def finish(self, won: bool) -> None:
        if self.phase != "play":
            return
        self.phase = "end"
        cursed = f"\nالملعون كان: **{discord.utils.escape_markdown(self.names[self.traitor])}**" if self.traitor else ""
        self.msg = "🏆 خرجتوا من المقبرة!" if won else "⏳ الرمل دفنكم..."
        team = "، ".join(discord.utils.escape_markdown(self.names[i]) for i in self.clues)
        channel = self.cog.bot.get_channel(self.channel_id)
        if channel:
            try:
                await channel.send(
                    embed=discord.Embed(title=f"المقبرة: {self.msg}", color=0x8F74D6,
                                        description=f"الفريق: {team}\nوصلتوا للأوضة {self.level}/{LEVELS}{cursed}"),
                    allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                log.warning("arcade: couldn't post result")
        await self.push()

    def view(self, uid: int) -> dict:
        cursed = uid == self.traitor
        return {
            "phase": self.phase, "msg": self.msg, "me": str(uid), "level": self.level, "levels": LEVELS,
            "step": self.step, "total": len(self.order), "time": max(0, int(self.end - time.monotonic())),
            "players": [{"id": str(i), "name": self.names[i]} for i in self.socks],
            "host": str(next(iter(self.socks), 0)),
            "mine": [s for s, o in self.own.items() if o == uid or (uid in self.clues and o not in self.socks)],
            "clues": self.clues.get(uid, []), "cursed": cursed,
            "order": self.order if cursed else None,
            "court": self.traitor is not None and not self.accused,
        }

    async def push(self) -> None:
        for uid, ws in list(self.socks.items()):
            try:
                await ws.send_json(self.view(uid))
            except (ConnectionError, RuntimeError):
                pass


class EnterView(discord.ui.View):
    def __init__(self, cog: "Arcade") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    async def _go(self, interaction: discord.Interaction, game: str) -> None:
        off = "الصالة لسه متفعلتش: فعّل Activities للبوت **{}** من Developer Portal واعمل ريستارت."
        bot = self.cog.bot
        name = bot.user.name if bot.user else "ده"
        # من غير العلامة دي ديسكورد بيرفض الفتح، فبنقول السبب على طول
        if not bot.application_flags.embedded:
            await interaction.response.send_message(off.format(name), ephemeral=True)
            return
        self.cog.pending[interaction.channel_id] = game
        try:
            await interaction.response.launch_activity()
        except discord.HTTPException as e:
            log.warning("arcade: launch failed (code %s)", e.code)

    @discord.ui.button(label="ادخل الصالة", emoji="🏛", style=discord.ButtonStyle.primary, custom_id="ph:arc:hall")
    async def hall(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._go(interaction, "hall")

    @discord.ui.button(label="المقبرة على طول", emoji="⚱", style=discord.ButtonStyle.secondary, custom_id="ph:arc:tomb")
    async def tomb(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self._go(interaction, "tomb")


class Arcade(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot
        self.rooms: dict[str, Room] = {}
        self.tokens: dict[str, tuple[int, str]] = {}
        self.pending: dict[int, str] = {}
        self.avatars: dict[int, str] = {}
        self.games = HallGames(bot)

    async def cog_load(self) -> None:
        self.bot.add_view(EnterView(self))

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        word = message.content.strip().lstrip("./!")
        if not message.author.bot and message.content:     # شات الروم بيظهر على الترابيزة
            for room in list(self.rooms.values()):
                if room.channel_id == message.channel.id and hasattr(room, "table"):
                    room.table.say(message.author.display_name, message.clean_content)
                    await room.table.push()
        if message.author.bot or message.guild is None or word not in ("صالة", "الصالة", "صاله", "مقبرة", "المقبرة", "مقبره"):
            return
        view = EnterView(self)
        view.remove_item(view.hall if "مقبر" in word else view.tomb)
        text = "**المقبرة** ⚱ محبوسين، وكل واحد معاه حل التاني. ادخلوا فويس واتكلموا." if "مقبر" in word else "**الصالة** 🏛"
        await message.reply(text, view=view, mention_author=False)


def mount(app: web.Application, bot) -> None:
    def arcade() -> Arcade:
        cog = bot.get_cog("Arcade")
        if cog is None:
            raise web.HTTPNotFound()
        return cog

    async def static(request: web.Request) -> web.StreamResponse:
        name = request.match_info.get("name") or "index.html"
        if name not in ("index.html", "app.js", "games.js", "cards.js", "theme.js", "sdk.js", "logo.png", "Tajawal-Bold.ttf", "Tajawal-Medium.ttf"):
            raise web.HTTPNotFound()
        return web.FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})

    async def config(request: web.Request) -> web.Response:
        return web.json_response({"id": str(bot.application_id)})

    async def token(request: web.Request) -> web.Response:
        cog = arcade()
        secret = os.getenv("DISCORD_CLIENT_SECRET", "").strip()
        if not secret:
            return web.json_response({"error": "DISCORD_CLIENT_SECRET ناقص"}, status=500)
        body = await request.json()
        async with aiohttp.ClientSession() as s:
            async with s.post("https://discord.com/api/oauth2/token", data={
                    "client_id": str(bot.application_id), "client_secret": secret,
                    "grant_type": "authorization_code", "code": str(body.get("code", ""))}) as r:
                access = (await r.json()).get("access_token")
            if not access:
                raise web.HTTPUnauthorized()
            async with s.get("https://discord.com/api/users/@me", headers={"Authorization": f"Bearer {access}"}) as r:
                user = await r.json()
        uid = int(user["id"])
        if user.get("avatar"):
            cog.avatars[uid] = f"https://cdn.discordapp.com/avatars/{uid}/{user['avatar']}.png?size=128"
        session = secrets.token_urlsafe(24)
        cog.tokens[session] = (uid, (user.get("global_name") or user["username"])[:32])
        while len(cog.tokens) > 2000:
            cog.tokens.pop(next(iter(cog.tokens)))
        return web.json_response({"access_token": access, "session": session})

    async def socket(request: web.Request) -> web.StreamResponse:
        cog = arcade()
        who = cog.tokens.get(request.query.get("s", ""))
        instance = request.query.get("i", "")
        if not who or not instance.replace("-", "").isalnum():
            raise web.HTTPUnauthorized()
        uid, name = who
        try:   # ديسكورد نفسه بيأكد إن العضو جوه الجلسة دي
            info = await bot.http.request(Route("GET", "/applications/{a}/activity-instances/{i}", a=bot.application_id, i=instance))
        except discord.HTTPException:
            raise web.HTTPForbidden()
        if str(uid) not in info["users"]:
            raise web.HTTPForbidden()
        channel_id = int(info["location"]["channel_id"])
        room = cog.rooms.get(instance) or cog.rooms.setdefault(instance, Room(cog, channel_id))
        ws = web.WebSocketResponse(heartbeat=25, max_msg_size=2048)
        await ws.prepare(request)
        room.names[uid] = name
        room.socks[uid] = ws
        await ws.send_json({"hello": cog.pending.get(channel_id, "hall")})
        await room.push()
        try:
            async for m in ws:
                if m.type != web.WSMsgType.TEXT:
                    continue
                try:
                    d = json.loads(m.data)
                    if d["op"] == "c":
                        if not hasattr(room, "table"):
                            room.table = Table(room)
                            room.table.avatars = cog.avatars
                        await room.table.handle(uid, d)
                        continue
                    if d["op"] == "g":
                        gid = int(info["location"].get("guild_id") or 0)
                        if gid:
                            await cog.games.handle(ws, uid, gid, d)
                        continue
                    if d["op"] == "start" and room.phase != "play" and uid == next(iter(room.socks), 0):
                        room.msg = ""
                        room.start()
                    elif d["op"] == "press":
                        await room.press(uid, str(d["s"]))
                    elif d["op"] == "vote":
                        room.vote(uid, int(d["t"]))
                except (ValueError, KeyError, TypeError):
                    continue
                await room.push()
        finally:
            if room.socks.get(uid) is ws:
                del room.socks[uid]
            if not room.socks:
                if room.task:
                    room.task.cancel()
                cog.rooms.pop(instance, None)
        return ws

    app.router.add_get("/activity", static)
    app.router.add_get("/activity/", static)
    app.router.add_get("/activity/config", config)
    app.router.add_post("/activity/token", token)
    app.router.add_get("/activity/ws", socket)
    app.router.add_get("/activity/{name}", static)

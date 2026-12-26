"""لعبة المزرعة 🌾: ازرع، اسقي، عالج الآفات، احصد، وبيع في السوق. الاختصار: «مزرعة» أو /farm."""
from __future__ import annotations

import asyncio
import io
import bisect
import random
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Awaitable, Callable

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cards.base import render_limited
from pharaohs.cards.farm import render_farm_card
from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.config.farm import (
    CROPS, FARM_EXPAND_COSTS, FARM_LEVEL_CAP, FARM_LEVEL_HARD_FROM, FARM_LEVEL_HARD_RATE, FARM_LEVEL_MULT, FARM_LEVEL_XP, FARM_MAX_PLOTS, FARM_PEST_AT, FARM_PEST_CHANCE, FARM_PEST_COST,
    FARM_PEST_PENALTY, FARM_SHORTCUT, FARM_START_PLOTS, FARM_WATER_CUT, WEATHERS, Crop, Weather,
)
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.utils.economy import money
from pharaohs.utils.embeds import EMBED_GOLD, err_embed, make_embed
from pharaohs.utils.helpers import day_key

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

GREEN = 0x57B05A


# ═════════════════════════════ قواعد اللعبة (دوال نقية) ═════════════════════════════
def _farm_level_table() -> list[int]:
    """_TABLE[L-1] = إجمالي XP للمستوى L. تكلفة الانتقال للمستوى k = 40×(2k-3) (يطلع 40×(L-1)² تراكمي)، وبعد HARD_FROM بتزيد."""
    table = [0, 0]   # فهرس 0 غير مستخدم، المستوى 1 = 0 XP
    for k in range(2, FARM_LEVEL_CAP + 1):
        step = FARM_LEVEL_XP * (2 * k - 3) * (1 + max(0, k - FARM_LEVEL_HARD_FROM) * FARM_LEVEL_HARD_RATE) * FARM_LEVEL_MULT
        table.append(table[-1] + round(step))
    return table


_FARM_TABLE = _farm_level_table()   # _FARM_TABLE[L] = XP المطلوب للمستوى L


def farm_level(xp: int) -> int:
    return max(1, min(bisect.bisect_right(_FARM_TABLE, max(xp, 0), 1) - 1, FARM_LEVEL_CAP))


def level_floor(level: int) -> int:
    return _FARM_TABLE[min(max(level, 1), FARM_LEVEL_CAP)]


def weather_for(day: str) -> Weather:
    rnd = random.Random(f"weather:{day}")
    return rnd.choices(WEATHERS, weights=[w.weight for w in WEATHERS])[0]


def market_mult(day: str, crop_key: str) -> float:
    """سعر السوق بيتغيّر كل يوم لكل محصول (من 0.8 لـ 1.3) وبيبقى ثابت طول اليوم."""
    return round(random.Random(f"market:{day}:{crop_key}").uniform(0.8, 1.3), 2)


def unit_sell_price(crop: Crop, day: str) -> int:
    return max(1, round(crop.unit_price * market_mult(day, crop.key) * weather_for(day).price))


def fmt_dur(sec: float) -> str:
    sec = max(0, int(sec))
    if sec >= 3600:
        h, m = divmod(sec // 60, 60)
        return f"{h} ساعة" + (f" و{m} دقيقة" if m else "")
    return f"{max(1, sec // 60)} دقيقة" if sec >= 60 else f"{sec} ثانية"


def expand_cost(plots: int) -> int | None:
    i = plots - FARM_START_PLOTS
    return FARM_EXPAND_COSTS[i] if 0 <= i < len(FARM_EXPAND_COSTS) else None


@dataclass
class Plot:
    idx: int
    crop: str | None = None
    planted_ts: int = 0
    ready_ts: int = 0
    watered: int = 0
    pest: int = 0

    def progress(self, now: float) -> float:
        if not self.crop or self.ready_ts <= self.planted_ts:
            return 0.0
        return max(0.0, min(1.0, (now - self.planted_ts) / (self.ready_ts - self.planted_ts)))

    def is_ready(self, now: float) -> bool:
        return bool(self.crop) and now >= self.ready_ts

    def pest_visible(self, now: float) -> bool:
        return self.pest == 1 and bool(self.crop) and self.progress(now) >= FARM_PEST_AT


@dataclass
class FarmData:
    xp: int
    plots_count: int
    plots: list[Plot]
    seeds: dict[str, int]
    crops: dict[str, int]


# ═════════════════════════════ الكوج ═════════════════════════════
class Farm(commands.Cog):
    """المزرعة: لوحة تفاعلية (صورة + أزرار) بتتحدّث مكانها."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self._locks: dict[tuple[int, int], asyncio.Lock] = {}
        self._last: dict[int, float] = {}
        self._re = re.compile(rf"^[./!]?(?:{re.escape(FARM_SHORTCUT)}|مزرعه|مزرعتي|farm)(?:\s+<@!?(\d+)>)?$", re.IGNORECASE)

    # ───── قاعدة البيانات ─────
    def lock(self, gid: int, uid: int) -> asyncio.Lock:
        return self._locks.setdefault((gid, uid), asyncio.Lock())

    async def load(self, gid: int, uid: int) -> FarmData:
        await self.db.execute("INSERT OR IGNORE INTO farm_state (guild_id, user_id, plots) VALUES (?,?,?)", (gid, uid, FARM_START_PLOTS))
        st = await self.db.fetchone("SELECT xp, plots FROM farm_state WHERE guild_id=? AND user_id=?", (gid, uid))
        rows = await self.db.fetchall("SELECT * FROM farm_plots WHERE guild_id=? AND user_id=?", (gid, uid))
        by_idx = {r["idx"]: r for r in rows}
        plots = []
        for i in range(1, st["plots"] + 1):
            r = by_idx.get(i)
            plots.append(Plot(i, r["crop"], r["planted_ts"], r["ready_ts"], r["watered"], r["pest"]) if r and r["crop"] else Plot(i))
        items = await self.db.fetchall("SELECT kind, item, qty FROM farm_items WHERE guild_id=? AND user_id=? AND qty>0", (gid, uid))
        return FarmData(
            st["xp"], st["plots"], plots,
            {r["item"]: r["qty"] for r in items if r["kind"] == "seed"},
            {r["item"]: r["qty"] for r in items if r["kind"] == "crop"},
        )

    async def _add_item(self, gid: int, uid: int, kind: str, item: str, qty: int) -> None:
        await self.db.execute(
            "INSERT INTO farm_items (guild_id, user_id, kind, item, qty) VALUES (?,?,?,?,?) "
            "ON CONFLICT(guild_id, user_id, kind, item) DO UPDATE SET qty = qty + excluded.qty", (gid, uid, kind, item, qty),
        )

    async def _take_item(self, gid: int, uid: int, kind: str, item: str, qty: int) -> bool:
        n = await self.db.execute(
            "UPDATE farm_items SET qty = qty - ? WHERE guild_id=? AND user_id=? AND kind=? AND item=? AND qty >= ?",
            (qty, gid, uid, kind, item, qty),
        )
        return n > 0

    # ───── الأفعال (كل واحد بيرجّع رسالة للعضو) ─────
    async def act_plant(self, gid: int, uid: int, crop_key: str, only_idx: int | None = None) -> str:
        crop = CROPS[crop_key]
        data = await self.load(gid, uid)
        level = farm_level(data.xp)
        if level < crop.level:
            return f"🔒 **{crop.name}** بيتفتح من مستوى المزرعة **{crop.level}** (انت في {level})."
        empty = [p.idx for p in data.plots if not p.crop and (only_idx is None or p.idx == only_idx)]
        if not empty:
            return "🟫 مفيش قطع فاضية تزرع فيها."
        have = data.seeds.get(crop_key, 0)
        if have <= 0:
            return f"🌱 معاكش بذور **{crop.name}**. اشتريها من زر «بذور»."
        n = min(len(empty), have)
        if not await self._take_item(gid, uid, "seed", crop_key, n):
            return "⚠️ البذور اتغيّرت، جرّب تاني."
        now = int(time.time())
        w = weather_for(day_key())
        dur = int(crop.grow_min * 60 / w.growth)
        for idx in empty[:n]:
            pest = 1 if random.random() < FARM_PEST_CHANCE else 0
            await self.db.execute(
                "INSERT OR REPLACE INTO farm_plots (guild_id, user_id, idx, crop, planted_ts, ready_ts, watered, pest) VALUES (?,?,?,?,?,?,0,?)",
                (gid, uid, idx, crop_key, now, now + dur, pest),
            )
        return f"🌱 زرعت **{n}** قطعة {crop.emoji} **{crop.name}**. هتجهز بعد **{fmt_dur(dur)}**."

    async def act_water(self, gid: int, uid: int, only_idx: int | None = None) -> str:
        data = await self.load(gid, uid)
        now = int(time.time())
        n = 0
        for p in data.plots:
            if only_idx is not None and p.idx != only_idx:
                continue
            if p.crop and not p.watered and not p.is_ready(now):
                new_ready = now + int((p.ready_ts - now) * (1 - FARM_WATER_CUT))
                hit = await self.db.execute(
                    "UPDATE farm_plots SET watered=1, ready_ts=? WHERE guild_id=? AND user_id=? AND idx=? AND crop=? AND watered=0",
                    (new_ready, gid, uid, p.idx, p.crop),
                )
                n += 1 if hit else 0
        if n == 0:
            return "💧 مفيش حاجة محتاجة سقاية دلوقتي."
        return f"💧 سقيت **{n}** قطعة، ووقت النمو قلّ **{int(FARM_WATER_CUT * 100)}%** من المتبقي."

    async def act_pesticide(self, gid: int, uid: int) -> str:
        data = await self.load(gid, uid)
        now = time.time()
        targets = [p for p in data.plots if p.pest_visible(now)]
        if not targets:
            return "🧴 مفيش آفات دلوقتي."
        cost = FARM_PEST_COST * len(targets)
        if not await self.db.debit(gid, uid, cost, reason="farm_buy", note="مبيد المزرعة"):
            return f"❌ علاج **{len(targets)}** قطعة بيكلّف **{money(cost)}** ورصيدك مش كفاية."
        for p in targets:
            await self.db.execute("UPDATE farm_plots SET pest=2 WHERE guild_id=? AND user_id=? AND idx=? AND pest=1", (gid, uid, p.idx))
        return f"🧴 عالجت **{len(targets)}** قطعة بـ **{money(cost)}**، والآفة راحت."

    async def act_harvest(self, gid: int, uid: int, only_idx: int | None = None) -> str:
        data = await self.load(gid, uid)
        now = int(time.time())
        got: dict[str, int] = {}
        xp_gain = 0
        lost = 0
        for p in data.plots:
            if only_idx is not None and p.idx != only_idx:
                continue
            if not p.is_ready(now):
                continue
            crop = CROPS[p.crop]  # type: ignore[index]
            hit = await self.db.execute(
                "UPDATE farm_plots SET crop=NULL, planted_ts=0, ready_ts=0, watered=0, pest=0 "
                "WHERE guild_id=? AND user_id=? AND idx=? AND crop=? AND ready_ts<=?", (gid, uid, p.idx, p.crop, now),
            )
            if not hit:
                continue
            qty = crop.yield_qty
            if p.pest == 1:
                qty = max(1, int(qty * FARM_PEST_PENALTY))
                lost += 1
            got[crop.key] = got.get(crop.key, 0) + qty
            xp_gain += crop.xp
        if not got:
            return "🧺 مفيش محصول جاهز للحصاد دلوقتي."
        for k, q in got.items():
            await self._add_item(gid, uid, "crop", k, q)
        before = farm_level(data.xp)
        await self.db.execute("UPDATE farm_state SET xp = xp + ? WHERE guild_id=? AND user_id=?", (xp_gain, gid, uid))
        after = farm_level(data.xp + xp_gain)
        parts = " • ".join(f"{CROPS[k].emoji} {q} {CROPS[k].name}" for k, q in got.items())
        msg = f"🧺 حصدت: {parts}\n✨ **+{xp_gain} XP** للمزرعة."
        if lost:
            msg += f"\n🐛 **{lost}** قطعة اتأثرت بآفة والمحصول قلّ للنص (استخدم «مبيد» قبل الحصاد المرة الجاية)."
        if after > before:
            msg += f"\n🎉 **ارتقيت لمستوى المزرعة {after}!** محاصيل جديدة اتفتحت."
        return msg

    async def act_buy_seeds(self, gid: int, uid: int, crop_key: str, qty: int) -> str:
        crop = CROPS[crop_key]
        data = await self.load(gid, uid)
        level = farm_level(data.xp)
        if level < crop.level:
            return f"🔒 **{crop.name}** بيتفتح من مستوى المزرعة **{crop.level}**."
        total = crop.seed_price * qty
        if not await self.db.debit(gid, uid, total, reason="farm_buy", note=f"{qty}× بذور {crop.name}"):
            return f"❌ **{qty}** بذرة {crop.name} بـ **{money(total)}** ورصيدك مش كفاية."
        await self._add_item(gid, uid, "seed", crop_key, qty)
        return f"🛒 اشتريت **{qty}** بذرة {crop.emoji} **{crop.name}** بـ **{money(total)}**."

    async def act_sell(self, gid: int, uid: int, crop_key: str | None) -> str:
        data = await self.load(gid, uid)
        day = day_key()
        keys = [crop_key] if crop_key else list(data.crops)
        total, sold = 0, []
        for k in keys:
            qty = data.crops.get(k, 0)
            if qty <= 0 or k not in CROPS:
                continue
            if not await self._take_item(gid, uid, "crop", k, qty):
                continue
            price = unit_sell_price(CROPS[k], day) * qty
            total += price
            sold.append(f"{CROPS[k].emoji} {qty} {CROPS[k].name}")
        if not sold:
            return "💰 مفيش محاصيل في المخزن تتباع."
        await self.db.credit(gid, uid, total, reason="farm_sell", note=" • ".join(sold)[:100])
        return f"💰 بعت {' • '.join(sold)} بـ **{money(total)}**."

    async def act_expand(self, gid: int, uid: int) -> str:
        data = await self.load(gid, uid)
        cost = expand_cost(data.plots_count)
        if cost is None:
            return f"🌾 مزرعتك وصلت للحد الأقصى (**{FARM_MAX_PLOTS}** قطعة)."
        if not await self.db.debit(gid, uid, cost, reason="farm_buy", note="توسعة مزرعة"):
            return f"❌ التوسعة بـ **{money(cost)}** ورصيدك مش كفاية."
        await self.db.execute("UPDATE farm_state SET plots = plots + 1 WHERE guild_id=? AND user_id=?", (gid, uid))
        return f"➕ وسّعت مزرعتك لـ **{data.plots_count + 1}** قطعة بـ **{money(cost)}**."

    # ───── بناء اللوحة (صورة + Embed) ─────
    async def build_panel(self, guild: discord.Guild, member: discord.Member) -> tuple[discord.Embed, discord.File | None, FarmData]:
        data = await self.load(guild.id, member.id)
        row = await self.db.get_member(guild.id, member.id)
        now = time.time()
        level = farm_level(data.xp)
        w = weather_for(day_key())
        empty = sum(1 for p in data.plots if not p.crop)
        ready = sum(1 for p in data.plots if p.is_ready(now))
        growing = sum(1 for p in data.plots if p.crop and not p.is_ready(now))
        embed = discord.Embed(title=f"🌾 مزرعة {member.display_name} · مستوى {level}", color=GREEN)
        if empty == len(data.plots) and not data.seeds:
            tip = "🌱 ابدأ من زر **«بذور»** اشتري بذور، وبعدين اختار قطعة وازرع."
        elif empty and data.seeds:
            tip = f"🌱 عندك **{empty}** قطعة فاضية ومعاك بذور: اضغط **«زراعة الكل»** أو اختار قطعة."
        elif ready:
            tip = f"🧺 **{ready}** قطعة جاهزة للحصاد! اضغط **«حصاد الكل»**."
        else:
            tip = f"⏳ **{growing}** قطعة بتنمو. اسقيها 💧 عشان تجهز أسرع."
        embed.description = f"{tip}\n{w.emoji} **{w.name}** • نمو ×{w.growth:g} • أرباح ×{w.price:g}"
        embed.set_footer(text=f"📦 المخزن: {sum(data.crops.values())} محصول • {sum(data.seeds.values())} بذرة")

        file = None
        if CARD_AVAILABLE:
            try:
                try:
                    avatar = await member.display_avatar.replace(size=128, format="png").read()
                except discord.HTTPException:
                    avatar = None
                lo, hi = level_floor(level), level_floor(level + 1)
                plots_d = [
                    {
                        "idx": p.idx, "crop": p.crop, "crop_name": CROPS[p.crop].name if p.crop else "",
                        "progress": p.progress(now), "ready": p.is_ready(now), "remaining": max(0, p.ready_ts - now),
                        "watered": bool(p.watered), "pest": p.pest_visible(now),
                    }
                    for p in data.plots
                ]
                d = {
                    "name": member.display_name, "theme": row["active_theme"] or "default", "level": level,
                    "xp": data.xp, "xp_floor": lo, "xp_next": hi, "coins": row["coins"], "currency": CURRENCY_NAME,
                    "weather": {"key": w.key, "name": w.name, "growth": w.growth, "price": w.price}, "plots": plots_d, "max_plots": FARM_MAX_PLOTS,
                }
                png = await render_limited(render_farm_card, d, avatar)
                file = discord.File(io.BytesIO(png), filename="farm.png")
                embed.set_image(url="attachment://farm.png")
            except Exception:
                log.exception("Farm card rendering failed, falling back to text")
        if file is None:
            embed.add_field(name="🧱 القطع", value="\n".join(
                f"**{p.idx}.** " + (
                    "🟫 فاضية" if not p.crop else
                    f"{CROPS[p.crop].emoji} {CROPS[p.crop].name} — " + ("✅ جاهز" if p.is_ready(now) else f"⏳ {fmt_dur(p.ready_ts - now)}")
                ) for p in data.plots
            ), inline=False)
        return embed, file, data

    async def refresh_panel(self, panel: "FarmView") -> None:
        """بيعدّل رسالة اللوحة الأصلية مكانها (بتوكن البوت، فمفيش حد أقصى 15 دقيقة)."""
        guild = self.bot.get_guild(panel.guild_id)
        member = guild.get_member(panel.owner_id) if guild else None
        channel = self.bot.get_channel(panel.channel_id)
        if guild is None or member is None or channel is None:
            return
        embed, file, data = await self.build_panel(guild, member)
        new_view = FarmView(self, panel.owner_id, guild.id, panel.channel_id, data)
        new_view.message_id = panel.message_id
        panel.stop()
        try:
            await channel.get_partial_message(panel.message_id).edit(  # type: ignore[union-attr]
                embed=embed, attachments=[file] if file else [], view=new_view
            )
        except discord.HTTPException:
            log.warning("Farm panel refresh failed")

    async def send_panel(self, guild: discord.Guild, member: discord.Member, viewer_id: int, send: Callable[..., Awaitable[Any]]) -> None:
        embed, file, data = await self.build_panel(guild, member)
        kw: dict[str, Any] = {"embed": embed}
        if file:
            kw["file"] = file
        if viewer_id == member.id:
            view = FarmView(self, member.id, guild.id, 0, data)
            kw["view"] = view
            msg = await send(**kw)
            view.channel_id, view.message_id = msg.channel.id, msg.id
            return
        embed.set_footer(text=f"{embed.footer.text} • ده عرض بس، المزرعة بتاعة {member.display_name}")
        await send(**kw)

    # ───── الاختصار والأمر ─────
    def _cooling(self, uid: int) -> bool:
        t = time.monotonic()
        if t - self._last.get(uid, 0.0) < 3:
            return True
        self._last[uid] = t
        if len(self._last) > 5000:
            self._last = {k: v for k, v in self._last.items() if t - v < 3}
        return False

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        text = message.content.strip()
        if not text or len(text) > 40:
            return
        m = self._re.match(text)
        if not m or self._cooling(message.author.id):
            return
        member = message.guild.get_member(int(m.group(1))) if m.group(1) else message.author
        if member is None or member.bot:
            return
        try:
            async with message.channel.typing():
                await self.send_panel(message.guild, member, message.author.id,  # type: ignore[arg-type]
                                      lambda **kw: message.reply(mention_author=False, **kw))
        except discord.HTTPException:
            log.warning("Failed to send farm panel")
        except Exception:
            log.exception("Farm shortcut failed")

    @app_commands.command(name="farm", description="مزرعتك 🌾: ازرع واحصد وبيع")
    @app_commands.guild_only()
    @app_commands.describe(member="العضو (اختياري)")
    async def farm(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        member = member or interaction.user  # type: ignore[assignment]
        assert member and interaction.guild
        await interaction.response.defer()
        await self.send_panel(interaction.guild, member, interaction.user.id,
                              lambda **kw: interaction.followup.send(wait=True, **kw))


# ═════════════════════════════ الواجهة ═════════════════════════════
class FarmView(discord.ui.View):
    """لوحة المزرعة: اختيار قطعة + أزرار الحصاد والسقاية والمبيد والزراعة والمتجر والسوق والتوسعة."""

    def __init__(self, cog: Farm, owner_id: int, guild_id: int, channel_id: int, data: FarmData) -> None:
        super().__init__(timeout=900)
        self.cog = cog
        self.owner_id, self.guild_id, self.channel_id = owner_id, guild_id, channel_id
        self.message_id = 0
        now = time.time()
        # قايمة القطع
        opts = []
        for p in data.plots:
            if not p.crop:
                label, desc, emoji = f"قطعة {p.idx}", "فاضية — اختارها وازرع", "🟫"
            elif p.is_ready(now):
                label, desc, emoji = f"قطعة {p.idx}", f"{CROPS[p.crop].name} — جاهز للحصاد", CROPS[p.crop].emoji
            else:
                label = f"قطعة {p.idx}"
                desc = f"{CROPS[p.crop].name} — باقي {fmt_dur(p.ready_ts - now)}" + (" 💧" if p.watered else "")
                emoji = CROPS[p.crop].emoji
            opts.append(discord.SelectOption(label=label, description=desc, value=str(p.idx), emoji=emoji))
        self.plot_select.options = opts
        pests = sum(1 for p in data.plots if p.pest_visible(now))
        self.pesticide.disabled = pests == 0
        self.pesticide.label = f"مبيد ({pests})" if pests else "مبيد"
        cost = expand_cost(data.plots_count)
        if cost is None:
            self.expand.label, self.expand.disabled = "أقصى توسعة", True
        else:
            self.expand.label = f"توسيع +1 ({cost:,})"
        self.harvest.disabled = not any(p.is_ready(now) for p in data.plots)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(f"دي مزرعة حد تاني، اكتب `{FARM_SHORTCUT}` تفتح مزرعتك 🌾", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        guild = self.cog.bot.get_guild(self.guild_id)
        channel = self.cog.bot.get_channel(self.channel_id)
        if channel is None or not self.message_id:
            return
        for item in self.children:
            item.disabled = True  # type: ignore[union-attr]
        try:
            await channel.get_partial_message(self.message_id).edit(view=self)  # type: ignore[union-attr]
        except discord.HTTPException:
            pass

    async def _do(self, interaction: discord.Interaction, fn: Callable[[], Awaitable[str]]) -> None:
        """بيأجّل الرد، ينفّذ الفعل (بقفل لكل عضو)، يحدّث اللوحة مكانها، ويبعت نتيجة خاصة."""
        await interaction.response.defer()
        async with self.cog.lock(self.guild_id, self.owner_id):
            try:
                toast = await fn()
            except Exception:
                log.exception("Farm action failed")
                toast = "⚠️ حصلت مشكلة، جرّب تاني."
            await self.cog.refresh_panel(self)
        if toast:
            try:
                await interaction.followup.send(toast, ephemeral=True)
            except discord.HTTPException:
                pass

    @discord.ui.select(placeholder="اختر قطعة من حقلك…", options=[discord.SelectOption(label="-", value="0")], row=0)
    async def plot_select(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        idx = int(select.values[0])
        data = await self.cog.load(self.guild_id, self.owner_id)
        p = data.plots[idx - 1]
        now = time.time()
        if not p.crop:   # فاضية → اختار بذرة
            await self._open_plant(interaction, idx)
        elif p.is_ready(now):
            await self._do(interaction, lambda: self.cog.act_harvest(self.guild_id, self.owner_id, idx))
        else:
            await self._do(interaction, lambda: self.cog.act_water(self.guild_id, self.owner_id, idx))

    async def _open_plant(self, interaction: discord.Interaction, idx: int | None) -> None:
        data = await self.cog.load(self.guild_id, self.owner_id)
        if not data.seeds:
            await interaction.response.send_message("🌱 معاكش بذور. اشتري من زر **«بذور»** الأول.", ephemeral=True)
            return
        await interaction.response.send_message(
            "اختار البذرة اللي هتزرعها" + (f" في **قطعة {idx}**:" if idx else " في **كل القطع الفاضية**:"),
            view=PlantView(self, data, idx), ephemeral=True,
        )

    @discord.ui.button(label="حصاد الكل", emoji="🧺", style=discord.ButtonStyle.success, row=1)
    async def harvest(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._do(interaction, lambda: self.cog.act_harvest(self.guild_id, self.owner_id))

    @discord.ui.button(label="سقاية الكل", emoji="💧", style=discord.ButtonStyle.primary, row=1)
    async def water(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._do(interaction, lambda: self.cog.act_water(self.guild_id, self.owner_id))

    @discord.ui.button(label="مبيد", emoji="🧴", style=discord.ButtonStyle.danger, row=1)
    async def pesticide(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._do(interaction, lambda: self.cog.act_pesticide(self.guild_id, self.owner_id))

    @discord.ui.button(label="تحديث", emoji="🔄", style=discord.ButtonStyle.secondary, row=1)
    async def reload(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._do(interaction, lambda: _none())

    @discord.ui.button(label="المخزن", emoji="📦", style=discord.ButtonStyle.secondary, row=1)
    async def storage(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        data = await self.cog.load(self.guild_id, self.owner_id)
        day = day_key()
        crops = "\n".join(f"{CROPS[k].emoji} **{CROPS[k].name}** × {q} — يساوي {money(unit_sell_price(CROPS[k], day) * q)}"
                          for k, q in data.crops.items() if k in CROPS) or "فاضي"
        seeds = "\n".join(f"{CROPS[k].emoji} **{CROPS[k].name}** × {q}" for k, q in data.seeds.items() if k in CROPS) or "فاضي"
        embed = make_embed("📦 مخزنك", "", GREEN, fields=[("🌾 المحاصيل", crops, False), ("🌱 البذور", seeds, False)])
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="زراعة الكل", emoji="🌱", style=discord.ButtonStyle.success, row=2)
    async def plant_all(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._open_plant(interaction, None)

    @discord.ui.button(label="بذور", emoji="🛒", style=discord.ButtonStyle.secondary, row=2)
    async def seeds_shop(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        data = await self.cog.load(self.guild_id, self.owner_id)
        level = farm_level(data.xp)
        lines = []
        for c in CROPS.values():
            lock = "" if level >= c.level else f" 🔒 (مستوى {c.level})"
            lines.append(f"{c.emoji} **{c.name}** — بذرة **{c.seed_price:,}** • نمو {fmt_dur(c.grow_min * 60)} • {c.yield_qty} وحدة × {c.unit_price}{lock}")
        embed = make_embed("🛒 متجر البذور", "\n".join(lines), GREEN)
        await interaction.response.send_message(embed=embed, view=BuyView(self, level), ephemeral=True)

    @discord.ui.button(label="السوق", emoji="💰", style=discord.ButtonStyle.secondary, row=2)
    async def market(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        data = await self.cog.load(self.guild_id, self.owner_id)
        await interaction.response.send_message(embed=_market_embed(data), view=MarketView(self, data), ephemeral=True)

    @discord.ui.button(label="توسيع", emoji="➕", style=discord.ButtonStyle.secondary, row=2)
    async def expand(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._do(interaction, lambda: self.cog.act_expand(self.guild_id, self.owner_id))


async def _none() -> str:
    return ""


def _market_embed(data: FarmData) -> discord.Embed:
    day = day_key()
    w = weather_for(day)
    lines = []
    for c in CROPS.values():
        m = market_mult(day, c.key)
        arrow = "📈" if m >= 1.1 else ("📉" if m <= 0.9 else "➖")
        lines.append(f"{arrow} {c.emoji} **{c.name}**: {unit_sell_price(c, day):,} للوحدة (×{m:g})" + (f" — عندك {data.crops[c.key]}" if data.crops.get(c.key) else ""))
    return make_embed("💰 سوق النهارده", f"{w.emoji} {w.name} (أرباح ×{w.price:g})\n" + "\n".join(lines), EMBED_GOLD)


class PlantView(discord.ui.View):
    def __init__(self, panel: FarmView, data: FarmData, idx: int | None) -> None:
        super().__init__(timeout=120)
        self.panel, self.idx = panel, idx
        self.select.options = [
            discord.SelectOption(label=f"{CROPS[k].name} × {q}", value=k, emoji=CROPS[k].emoji, description=f"نمو {fmt_dur(CROPS[k].grow_min * 60)}")
            for k, q in data.seeds.items() if k in CROPS
        ][:25]

    @discord.ui.select(placeholder="اختار البذرة…", options=[discord.SelectOption(label="-", value="x")])
    async def select(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        crop = select.values[0]
        await interaction.response.defer()
        async with self.panel.cog.lock(self.panel.guild_id, self.panel.owner_id):
            msg = await self.panel.cog.act_plant(self.panel.guild_id, self.panel.owner_id, crop, self.idx)
            await self.panel.cog.refresh_panel(self.panel)
        await interaction.edit_original_response(content=msg, view=None)


class BuyView(discord.ui.View):
    """شراء بذور: اختار المحصول وبعدين الكمية."""

    def __init__(self, panel: FarmView, level: int) -> None:
        super().__init__(timeout=120)
        self.panel, self.crop = panel, None
        self.select.options = [
            discord.SelectOption(label=f"{c.name} — {c.seed_price:,}", value=c.key, emoji=c.emoji) for c in CROPS.values() if c.level <= level
        ]

    @discord.ui.select(placeholder="اختار المحصول…", options=[discord.SelectOption(label="-", value="x")])
    async def select(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        self.crop = select.values[0]
        c = CROPS[self.crop]
        await interaction.response.edit_message(content=f"اخترت {c.emoji} **{c.name}** (بذرة بـ {c.seed_price:,}). اختار الكمية:", view=self)

    async def _buy(self, interaction: discord.Interaction, qty: int) -> None:
        if not self.crop:
            await interaction.response.send_message("اختار المحصول الأول 👆", ephemeral=True)
            return
        await interaction.response.defer()   # نرد فورًا (3 ثواني بس) وبعدين نشتغل
        async with self.panel.cog.lock(self.panel.guild_id, self.panel.owner_id):
            msg = await self.panel.cog.act_buy_seeds(self.panel.guild_id, self.panel.owner_id, self.crop, qty)
            await self.panel.cog.refresh_panel(self.panel)
        await interaction.edit_original_response(content=msg, embed=None, view=None)

    @discord.ui.button(label="×1", style=discord.ButtonStyle.secondary)
    async def b1(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._buy(interaction, 1)

    @discord.ui.button(label="×5", style=discord.ButtonStyle.secondary)
    async def b5(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._buy(interaction, 5)

    @discord.ui.button(label="×10", style=discord.ButtonStyle.primary)
    async def b10(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._buy(interaction, 10)

    @discord.ui.button(label="×25", style=discord.ButtonStyle.primary)
    async def b25(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._buy(interaction, 25)


class MarketView(discord.ui.View):
    def __init__(self, panel: FarmView, data: FarmData) -> None:
        super().__init__(timeout=120)
        self.panel = panel
        opts = [discord.SelectOption(label=f"بيع {CROPS[k].name} × {q}", value=k, emoji=CROPS[k].emoji) for k, q in data.crops.items() if k in CROPS][:25]
        if opts:
            self.select.options = opts
        else:
            self.remove_item(self.select)
            self.sell_all.disabled = True

    async def _sell(self, interaction: discord.Interaction, crop: str | None) -> None:
        await interaction.response.defer()   # نرد فورًا (3 ثواني بس) وبعدين نشتغل
        async with self.panel.cog.lock(self.panel.guild_id, self.panel.owner_id):
            msg = await self.panel.cog.act_sell(self.panel.guild_id, self.panel.owner_id, crop)
            await self.panel.cog.refresh_panel(self.panel)
        await interaction.edit_original_response(content=msg, embed=None, view=None)

    @discord.ui.select(placeholder="بيع محصول واحد…", options=[discord.SelectOption(label="-", value="x")])
    async def select(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        await self._sell(interaction, select.values[0])

    @discord.ui.button(label="بيع كل المحاصيل", emoji="💰", style=discord.ButtonStyle.success)
    async def sell_all(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._sell(interaction, None)

"""بورصة الفراعنة 📈: استثمر في أسواق الدول والذهب والنفط وبيتكوين بأسعار بتتحرك زي الواقع وبتتأثر بالأخبار."""
from __future__ import annotations

import asyncio
import io
import json
import random
import re
import time
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.cards.base import render_limited
from pharaohs.config.economy import CURRENCY_NAME
from pharaohs.config.invest import (
    ASSET_MAP, ASSETS, INVEST_CATCHUP_MAX_TICKS, INVEST_FEE, INVEST_HISTORY_DAYS, INVEST_MAX_PER_ASSET,
    INVEST_MIN_TRADE, INVEST_NEWS_KEEP, INVEST_NEWS_MIN_IMPACT, INVEST_PORTFOLIO_SHORTCUT,
    INVEST_SHORTCUT, INVEST_TICK_MINUTES, SECTIONS, Asset,
)
from pharaohs.games.invest_engine import NewsItem, custom_news, make_news, step_prices
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.utils.guild_settings import news_channels
from pharaohs.utils.economy import money, parse_amount
from pharaohs.utils.embeds import make_embed

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

TICK_SEC = max(60, INVEST_TICK_MINUTES * 60)
_AMOUNT_RE = re.compile(r"^([\d.,٬]+)\s*([a-zA-Zكمبألفمليون]*)$")
_ALL = {"all", "الكل", "كله", "كل", "max", "ماكس"}
_CARD_UP, _CARD_DOWN, _CARD_FLAT, _CARD_WHITE = (112, 232, 160), (255, 128, 128), (190, 196, 210), (255, 255, 255)


def _ph(key: str) -> Asset:
    """أصل من الإعدادات، أو أصل مؤقت لو اتشال من الإعدادات وفي ناس لسه ماسكاه."""
    return ASSET_MAP.get(key) or Asset(key, key, key.upper()[:5], "📦", "country", 1, 0, 0, 0, "")


def _pct(v: float) -> str:
    return f"{'+' if v > 0 else ''}{v * 100:.2f}%"


def _signed(n: int) -> str:
    return f"{'+' if n > 0 else ('-' if n < 0 else '')}{abs(n):,}"


def _col(v: float) -> tuple:
    return _CARD_UP if v > 0.00005 else (_CARD_DOWN if v < -0.00005 else _CARD_FLAT)


# ═════════════════════════════ الكوج ═════════════════════════════
class Invest(commands.Cog):
    """السوق (أسعار مشتركة) + محفظة كل عضو + لوحة تفاعلية."""

    investadmin = app_commands.Group(
        name="investadmin", description="إدارة البورصة", guild_only=True,
        default_permissions=discord.Permissions(administrator=True),
    )

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.prices: dict[str, float] = {}
        self.mood = 0.0
        self.rnd = random.Random()
        self._ready = False
        self._init_lock = asyncio.Lock()
        self._locks: dict[tuple[int, int], asyncio.Lock] = {}
        self._last: dict[int, float] = {}
        self._hist: tuple[int, dict[str, list[tuple[int, float]]]] = (0, {})
        self._ticks = 0
        self._re = re.compile(rf"^[./!]?(?:{re.escape(INVEST_SHORTCUT)}|بورصه|استثمار|invest|market)$", re.IGNORECASE)
        self._re_pf = re.compile(
            rf"^[./!]?(?:{re.escape(INVEST_PORTFOLIO_SHORTCUT)}|استثمارى|محفظة الاستثمار|portfolio)(?:\s+<@!?(\d+)>)?$", re.IGNORECASE)

    async def cog_load(self) -> None:
        self.tick_loop.start()

    async def cog_unload(self) -> None:
        self.tick_loop.cancel()

    def lock(self, gid: int, uid: int) -> asyncio.Lock:
        return self._locks.setdefault((gid, uid), asyncio.Lock())

    # ───── محرك السوق ─────
    async def _state(self, key: str, default: str = "") -> str:
        r = await self.db.fetchone("SELECT value FROM invest_state WHERE key=?", (key,))
        return r["value"] if r else default

    async def _ensure(self) -> None:
        if self._ready:
            return
        async with self._init_lock:
            if self._ready:
                return
            now = int(time.time())
            rows = await self.db.fetchall("SELECT asset, price FROM invest_market")
            self.prices = {r["asset"]: float(r["price"]) for r in rows}
            fresh = not self.prices
            for a in ASSETS:
                if a.key not in self.prices:
                    self.prices[a.key] = a.base
                    await self.db.execute("INSERT OR IGNORE INTO invest_market (asset, price, updated_ts) VALUES (?,?,?)", (a.key, a.base, now))
            self.mood = float(await self._state("mood", "0") or 0)
            last = int(float(await self._state("last_tick", "0") or 0))
            self._ready = True
            if fresh or not last:
                await self._run_ticks(144, now, announce=False)   # يوم تاريخ جاهز عشان الرسوم البيانية متبقاش فاضية
            else:
                missed = min(INVEST_CATCHUP_MAX_TICKS, (now - last) // TICK_SEC)
                if missed > 0:
                    await self._run_ticks(int(missed), now, announce=False)

    async def _run_ticks(self, n: int, end_ts: int, *, announce: bool) -> list[NewsItem]:
        hist_rows: list[tuple[str, int, float]] = []
        news_rows: list[tuple] = []
        out: list[NewsItem] = []
        for i in range(n):
            ts = end_ts - (n - 1 - i) * TICK_SEC
            self.prices, self.mood = step_prices(self.prices, self.mood, self.rnd)
            item = make_news(self.prices, self.rnd)
            if item:
                out.append(item)
                news_rows.append((ts, item.scope, item.asset, item.text, item.impact, json.dumps(item.changes)))
            hist_rows += [(k, ts, round(v, 4)) for k, v in self.prices.items()]
        conn = self.db.conn
        assert conn
        await conn.executemany("INSERT OR REPLACE INTO invest_history (asset, ts, price) VALUES (?,?,?)", hist_rows)
        await conn.executemany("INSERT INTO invest_news (ts, scope, asset, text, impact, detail) VALUES (?,?,?,?,?,?)", news_rows)
        await conn.executemany("UPDATE invest_market SET price=?, updated_ts=? WHERE asset=?", [(round(v, 4), end_ts, k) for k, v in self.prices.items()])
        await conn.executemany("INSERT INTO invest_state (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                               [("mood", f"{self.mood:.4f}"), ("last_tick", str(end_ts))])
        await conn.commit()
        self._hist = (0, {})
        if announce and out:
            await self._announce(out)
        return out

    async def _announce(self, items: list[NewsItem]) -> None:
        """الأخبار بتنزل في روم الأخبار بتاعة كل سيرفر محدد ليها (/setup channel invest_news) أو الـ .env."""
        for ch in news_channels(self.bot):
            for it in items:
                if abs(it.impact) < INVEST_NEWS_MIN_IMPACT:
                    continue
                try:
                    await ch.send(embed=self.news_embed(it.text, it.scope, it.asset, it.changes))
                except discord.HTTPException:
                    log.warning("Failed to announce investment news (channel %s)", getattr(ch, "id", "?"))

    @staticmethod
    def news_embed(text: str, scope: str, asset: str | None, changes: dict[str, float]) -> discord.Embed:
        lines = []
        if scope == "global":
            groups: dict[str, list[float]] = {}
            for k, v in changes.items():
                a = _ph(k)
                groups.setdefault("الدول" if a.kind == "country" else a.name, []).append(v)
            for name, vals in groups.items():
                avg = sum(vals) / len(vals)
                lines.append(f"{'🟢' if avg > 0 else '🔴'} **{name}** {_pct(avg)}")
        else:
            for k, v in changes.items():
                a = _ph(k)
                lines.append(f"{'🟢' if v > 0 else '🔴'} {a.emoji} **{a.name}** {_pct(v)}")
        return make_embed(f"📰 عاجل | {text}", "\n".join(lines) or "—", 0x1ABC9C if (sum(changes.values()) >= 0) else 0xE74C3C)

    @tasks.loop(minutes=INVEST_TICK_MINUTES)
    async def tick_loop(self) -> None:
        try:
            await self._ensure()
            await self._run_ticks(1, int(time.time()), announce=True)
            self._ticks += 1
            if self._ticks % 60 == 1:
                await self.db.execute("DELETE FROM invest_history WHERE ts < ?", (int(time.time()) - INVEST_HISTORY_DAYS * 86400,))
                await self.db.execute("DELETE FROM invest_news WHERE id NOT IN (SELECT id FROM invest_news ORDER BY id DESC LIMIT ?)", (INVEST_NEWS_KEEP,))
        except Exception:
            log.exception("Invest tick failed")

    @tick_loop.before_loop
    async def _tick_wait(self) -> None:
        await self.bot.wait_until_ready()
        try:
            await self._ensure()
        except Exception:
            log.exception("Invest init failed")

    # ───── بيانات للعرض ─────
    async def history(self) -> dict[str, list[tuple[int, float]]]:
        """تاريخ آخر 7 أيام لكل الأصول (بيتخزّن لحد التحديث الجاي)."""
        if self._hist[1]:
            return self._hist[1]
        rows = await self.db.fetchall("SELECT asset, ts, price FROM invest_history WHERE ts >= ? ORDER BY ts", (int(time.time()) - 7 * 86400,))
        data: dict[str, list[tuple[int, float]]] = {}
        for r in rows:
            data.setdefault(r["asset"], []).append((r["ts"], r["price"]))
        self._hist = (1, data)
        return data

    async def asset_stats(self, key: str) -> dict:
        hist = (await self.history()).get(key, [])
        price = self.prices.get(key, _ph(key).base)
        now = time.time()
        day = [p for t, p in hist if t >= now - 86400] or [price]
        week = hist[0][1] if hist else price
        series = day + [price]
        return {
            "price": price, "series": series, "change": price / day[0] - 1 if day[0] else 0.0,
            "week": price / week - 1 if week else 0.0, "high": max(series), "low": min(series),
        }

    async def positions(self, gid: int, uid: int) -> list:
        return await self.db.fetchall("SELECT asset, units, cost FROM invest_positions WHERE guild_id=? AND user_id=? AND units > 0", (gid, uid))

    async def realized(self, gid: int, uid: int) -> int:
        r = await self.db.fetchone("SELECT realized FROM invest_stats WHERE guild_id=? AND user_id=?", (gid, uid))
        return int(r["realized"]) if r else 0

    # ───── التداول ─────
    async def buy(self, gid: int, uid: int, key: str, amount: int) -> str:
        await self._ensure()
        a = ASSET_MAP.get(key)
        if a is None:
            return "❌ السوق ده مش متاح."
        if amount < INVEST_MIN_TRADE:
            return f"❌ أقل مبلغ للشراء **{INVEST_MIN_TRADE:,}** {CURRENCY_NAME}."
        async with self.lock(gid, uid):
            price = self.prices[key]
            fee = max(1, round(amount * INVEST_FEE))
            units = (amount - fee) / price
            held = await self.db.fetchone("SELECT units FROM invest_positions WHERE guild_id=? AND user_id=? AND asset=?", (gid, uid, key))
            cur_val = (held["units"] if held else 0.0) * price
            if cur_val + amount - fee > INVEST_MAX_PER_ASSET:
                room = max(0, int(INVEST_MAX_PER_ASSET - cur_val))
                return f"❌ ده أكتر من الحد الأقصى في السوق الواحد (**{INVEST_MAX_PER_ASSET:,}**). تقدر تشتري بحد أقصى **{room:,}**."
            if not await self.db.debit(gid, uid, amount, reason="invest_buy", note=a.name):
                return f"❌ رصيدك مش كفاية. محتاج **{amount:,}** {CURRENCY_NAME} في المحفظة (مش البنك)."
            await self.db.execute(
                "INSERT INTO invest_positions (guild_id, user_id, asset, units, cost) VALUES (?,?,?,?,?) "
                "ON CONFLICT(guild_id, user_id, asset) DO UPDATE SET units = units + excluded.units, cost = cost + excluded.cost",
                (gid, uid, key, units, amount))
            await self.db.credit_treasury(gid, fee, reason="invest_fee", note=a.name)
            await self.db.execute(
                "INSERT INTO invest_stats (guild_id, user_id, trades, fees) VALUES (?,?,1,?) "
                "ON CONFLICT(guild_id, user_id) DO UPDATE SET trades = trades + 1, fees = fees + excluded.fees", (gid, uid, fee))
        return (f"✅ اشتريت **{units:,.4f}** وحدة من {a.emoji} **{a.name}** بسعر **{price:,.2f}**\n"
                f"💸 المدفوع: **{amount:,}** (منهم رسوم **{fee:,}**)")

    async def _sell_locked(self, gid: int, uid: int, key: str, pct: int) -> tuple[int, int, int] | None:
        """بيبيع نسبة من الأصل (لازم القفل يكون ماسكه الكاللر). بيرجّع (الصافي، الرسوم، الربح المحقق) أو None."""
        row = await self.db.fetchone("SELECT units, cost FROM invest_positions WHERE guild_id=? AND user_id=? AND asset=?", (gid, uid, key))
        if not row or row["units"] <= 0:
            return None
        price = self.prices.get(key) or _ph(key).base
        units, cost = float(row["units"]), int(row["cost"])
        sell_units = units if pct >= 100 else units * pct / 100
        gross = int(sell_units * price)
        fee = min(max(1, round(gross * INVEST_FEE)), gross)
        net = gross - fee
        cost_part = cost if pct >= 100 else round(cost * sell_units / units)
        rest_units, rest_cost = units - sell_units, cost - cost_part
        if pct >= 100 or rest_units * price < 1:
            n = await self.db.execute("DELETE FROM invest_positions WHERE guild_id=? AND user_id=? AND asset=? AND units=?", (gid, uid, key, units))
        else:
            n = await self.db.execute("UPDATE invest_positions SET units=?, cost=? WHERE guild_id=? AND user_id=? AND asset=? AND units=?",
                                      (rest_units, rest_cost, gid, uid, key, units))
        if not n:
            return None
        await self.db.credit(gid, uid, net, reason="invest_sell", note=_ph(key).name)
        await self.db.credit_treasury(gid, fee, reason="invest_fee", note=_ph(key).name)
        await self.db.execute(
            "INSERT INTO invest_stats (guild_id, user_id, realized, trades, fees) VALUES (?,?,?,1,?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET realized = realized + excluded.realized, trades = trades + 1, fees = fees + excluded.fees",
            (gid, uid, net - cost_part, fee))
        return net, fee, net - cost_part

    async def sell(self, gid: int, uid: int, key: str, pct: int) -> str:
        await self._ensure()
        async with self.lock(gid, uid):
            res = await self._sell_locked(gid, uid, key, pct)
        if res is None:
            return "❌ معندكش استثمار في السوق ده."
        net, fee, pnl = res
        a = _ph(key)
        return (f"✅ بعت {'كل' if pct >= 100 else f'{pct}% من'} استثمارك في {a.emoji} **{a.name}**\n"
                f"💰 استلمت **{net:,}** {CURRENCY_NAME} (رسوم {fee:,})\n"
                f"{'📈' if pnl >= 0 else '📉'} {'ربح' if pnl >= 0 else 'خسارة'} العملية: **{_signed(pnl)}**")

    async def sell_all(self, gid: int, uid: int) -> str:
        await self._ensure()
        total = pnl_sum = n = 0
        async with self.lock(gid, uid):
            for r in await self.positions(gid, uid):
                res = await self._sell_locked(gid, uid, r["asset"], 100)
                if res:
                    total += res[0]
                    pnl_sum += res[2]
                    n += 1
        if not n:
            return "❌ معندكش استثمارات تتباع."
        return f"✅ صفّيت **{n}** استثمار واستلمت **{total:,}** {CURRENCY_NAME}\n{'📈' if pnl_sum >= 0 else '📉'} إجمالي الربح/الخسارة: **{_signed(pnl_sum)}**"

    # ───── بناء اللوحات ─────
    async def _avatar(self, member: discord.abc.User) -> bytes | None:
        try:
            return await member.display_avatar.replace(size=128, format="png").read()
        except discord.HTTPException:
            return None

    async def market_payload(self, member: discord.Member) -> tuple[discord.Embed, discord.File | None]:
        await self._ensure()
        gid = member.guild.id
        hist = await self.history()
        stats = {a.key: await self.asset_stats(a.key) for a in ASSETS}
        held = {r["asset"]: r for r in await self.positions(gid, member.id)}
        invested = int(sum(r["units"] * self.prices.get(r["asset"], 0) for r in held.values()))
        row = await self.db.get_member(gid, member.id)
        best = max(ASSETS, key=lambda a: stats[a.key]["change"])
        worst = min(ASSETS, key=lambda a: stats[a.key]["change"])
        ctry = [stats[a.key]["change"] for a in ASSETS if a.kind == "country"]
        idx = sum(ctry) / len(ctry) if ctry else 0.0
        mood = "السوق النهارده صاعد 📈" if idx > 0.005 else ("السوق النهارده هابط 📉" if idx < -0.005 else "السوق النهارده متذبذب")
        embed = make_embed("📈 بورصة الفراعنة", f"{mood}\nاختار سوق من القايمة تشوف تفاصيله وتشتري أو تبيع. الأسعار بتتحدّث كل **{INVEST_TICK_MINUTES}** دقايق.", color=0x1ABC9C)
        embed.set_footer(text=f"رسوم التداول {INVEST_FEE * 100:g}% • الاستثمار فيه مخاطرة، ممكن تكسب وممكن تخسر")
        file = None
        if CARD_AVAILABLE:
            try:
                secs = []
                for title, kinds in SECTIONS:
                    rows = []
                    for a in ASSETS:
                        if a.kind not in kinds:
                            continue
                        s = stats[a.key]
                        ser = s["series"]
                        step = max(1, len(ser) // 48)
                        rows.append({"code": a.code, "name": a.name, "price": s["price"], "change": s["change"],
                                     "spark": ser[::step] + ([ser[-1]] if (len(ser) - 1) % step else []), "held": a.key in held})
                    secs.append((title, rows))
                d = {
                    "balance": row["coins"], "invested": invested, "sections": secs, "mood": mood.replace(" 📈", "").replace(" 📉", ""),
                    "tiles": [
                        (f"الأكثر صعودًا: {best.name}", _pct(stats[best.key]["change"]), _col(stats[best.key]["change"])),
                        (f"الأكثر هبوطًا: {worst.name}", _pct(stats[worst.key]["change"]), _col(stats[worst.key]["change"])),
                        ("مؤشر أسواق الدول", _pct(idx), _col(idx)),
                    ],
                    "footer": f"الأسعار بتتحدّث كل {INVEST_TICK_MINUTES} دقايق • رسوم التداول {INVEST_FEE * 100:g} بالمية",
                }
                from pharaohs.cards.invest_card import render_market_card
                png = await render_limited(render_market_card, d)
                file = discord.File(io.BytesIO(png), filename="market.png")
                embed.set_image(url="attachment://market.png")
            except Exception:
                log.exception("Market card rendering failed, falling back to text")
        if file is None:
            lines = [f"{a.emoji} **{a.name}** `{stats[a.key]['price']:,.2f}` {_pct(stats[a.key]['change'])}" for a in ASSETS]
            embed.add_field(name="الأسواق", value="\n".join(lines), inline=False)
        _ = hist
        return embed, file

    async def portfolio_payload(self, member: discord.Member) -> tuple[discord.Embed, discord.File | None]:
        await self._ensure()
        gid = member.guild.id
        pos = await self.positions(gid, member.id)
        rows = []
        for r in pos:
            price = self.prices.get(r["asset"]) or _ph(r["asset"]).base
            val = r["units"] * price
            a = _ph(r["asset"])
            rows.append({"code": a.code, "name": a.name, "units": r["units"], "value": val, "cost": r["cost"],
                         "pnl": val - r["cost"], "pnl_pct": (val / r["cost"] - 1) if r["cost"] else 0.0, "emoji": a.emoji})
        rows.sort(key=lambda x: -x["value"])
        total = sum(x["value"] for x in rows)
        cost = sum(x["cost"] for x in rows)
        for x in rows:
            x["weight"] = x["value"] / total if total else 0.0
        pnl = int(total - cost)
        pnl_pct = (total / cost - 1) if cost else 0.0
        realized = await self.realized(gid, member.id)
        embed = make_embed("💼 محفظة الاستثمار", f"{member.mention}\n" + (
            f"القيمة الحالية **{int(total):,}** • {'ربح' if pnl >= 0 else 'خسارة'} غير محقق **{_signed(pnl)}** ({_pct(pnl_pct)})"
            if rows else "لسه معندوش استثمارات. افتح البورصة بـ `" + INVEST_SHORTCUT + "`"), color=0xE2AA46)
        file = None
        if CARD_AVAILABLE:
            try:
                d = {
                    "name": member.display_name, "total": int(total),
                    "tiles": [
                        ("الربح / الخسارة", f"{_signed(pnl)} ({_pct(pnl_pct)})", _col(pnl)),
                        ("المبلغ المستثمر", f"{int(cost):,}", _CARD_WHITE),
                        ("أرباح محققة", _signed(realized), _col(realized)),
                    ],
                    "rows": rows, "footer": f"القيم بأسعار السوق دلوقتي • رسوم البيع {INVEST_FEE * 100:g} بالمية",
                }
                from pharaohs.cards.invest_card import render_portfolio_card
                png = await render_limited(render_portfolio_card, d, await self._avatar(member))
                file = discord.File(io.BytesIO(png), filename="portfolio.png")
                embed.set_image(url="attachment://portfolio.png")
            except Exception:
                log.exception("Portfolio card rendering failed, falling back to text")
        if file is None and rows:
            embed.add_field(name="الاستثمارات", value="\n".join(
                f"{x['emoji']} **{x['name']}** — {int(x['value']):,} ({_pct(x['pnl_pct'])})" for x in rows), inline=False)
        return embed, file

    async def asset_payload(self, member: discord.Member, key: str) -> tuple[discord.Embed, discord.File | None, bool]:
        await self._ensure()
        a = _ph(key)
        s = await self.asset_stats(key)
        row = await self.db.fetchone("SELECT units, cost FROM invest_positions WHERE guild_id=? AND user_id=? AND asset=? AND units > 0", (member.guild.id, member.id, key))
        hold = None
        if row:
            val = row["units"] * s["price"]
            hold = {"units": row["units"], "value": val, "pnl": val - row["cost"], "pnl_pct": (val / row["cost"] - 1) if row["cost"] else 0.0}
        embed = make_embed(f"{a.emoji} {a.name} ({a.code})", f"{a.blurb}\nالسعر **{s['price']:,.2f}** • {_pct(s['change'])} في 24 ساعة", color=0x1ABC9C)
        embed.set_footer(text=f"رسوم التداول {INVEST_FEE * 100:g}% • أقل شراء {INVEST_MIN_TRADE:,}")
        file = None
        if CARD_AVAILABLE:
            try:
                from pharaohs.cards.invest_card import render_asset_card
                d = {"code": a.code, "name": a.name, "price": s["price"], "change": s["change"], "series": s["series"], "high": s["high"],
                     "low": s["low"], "week": s["week"], "blurb": a.blurb, "hold": hold,
                     "footer": f"الأسعار بتتحدّث كل {INVEST_TICK_MINUTES} دقايق"}
                png = await render_limited(render_asset_card, d)
                file = discord.File(io.BytesIO(png), filename="asset.png")
                embed.set_image(url="attachment://asset.png")
            except Exception:
                log.exception("Asset card rendering failed, falling back to text")
        if hold and file is None:
            embed.add_field(name="استثمارك هنا", value=f"القيمة **{int(hold['value']):,}** • {_signed(int(hold['pnl']))} ({_pct(hold['pnl_pct'])})", inline=False)
        return embed, file, hold is not None

    async def news_embed_list(self, limit: int = 8) -> discord.Embed:
        rows = await self.db.fetchall("SELECT ts, scope, asset, text, impact FROM invest_news ORDER BY id DESC LIMIT ?", (limit,))
        if not rows:
            return make_embed("📰 أخبار السوق", "مفيش أخبار لسه. هتظهر هنا أول ما يحصل حدث مؤثر.", color=0x1ABC9C)
        lines = []
        for r in rows:
            tag = "🌍" if r["scope"] == "global" else _ph(r["asset"] or "").emoji
            lines.append(f"{'🟢' if r['impact'] > 0 else '🔴'} {tag} {r['text']} **({_pct(r['impact'])})** • <t:{r['ts']}:R>")
        return make_embed("📰 أخبار السوق", "\n".join(lines), color=0x1ABC9C)

    async def leaders_embed(self, guild: discord.Guild) -> discord.Embed:
        rows = await self.db.fetchall("SELECT user_id, asset, units, cost FROM invest_positions WHERE guild_id=? AND units > 0", (guild.id,))
        agg: dict[int, list[float]] = {}
        for r in rows:
            a = agg.setdefault(r["user_id"], [0.0, 0.0])
            a[0] += r["units"] * (self.prices.get(r["asset"]) or _ph(r["asset"]).base)
            a[1] += r["cost"]
        top = sorted(agg.items(), key=lambda kv: -kv[1][0])[:10]
        if not top:
            return make_embed("🏆 أكبر المستثمرين", "لسه مفيش حد استثمر.", color=0xF1C40F)
        medals = ["🥇", "🥈", "🥉"]
        lines = [f"{medals[i] if i < 3 else f'**{i + 1}.**'} <@{uid}> — **{int(v):,}** {CURRENCY_NAME} ({_pct(v / c - 1 if c else 0)})" for i, (uid, (v, c)) in enumerate(top)]
        return make_embed("🏆 أكبر المستثمرين", "\n".join(lines), color=0xF1C40F)

    # ───── إرسال اللوحة ─────
    async def send_panel(self, guild: discord.Guild, member: discord.Member, viewer_id: int, send, mode: str = "market") -> None:  # type: ignore[no-untyped-def]
        embed, file = await (self.portfolio_payload(member) if mode == "portfolio" else self.market_payload(member))
        view = InvestView(self, viewer_id, guild.id, mode) if viewer_id == member.id else None
        kw: dict = {"embed": embed}
        if file:
            kw["file"] = file
        if view:
            kw["view"] = view
        msg = await send(**kw)
        if view and msg is not None:
            view.message_id, view.channel_id = msg.id, msg.channel.id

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
        if not text or len(text) > 50:
            return
        mode, member = "market", message.author
        m = self._re.match(text)
        if not m:
            m = self._re_pf.match(text)
            if not m:
                return
            mode = "portfolio"
            if m.group(1):
                member = message.guild.get_member(int(m.group(1)))  # type: ignore[assignment]
        if member is None or member.bot or self._cooling(message.author.id):
            return
        try:
            async with message.channel.typing():
                await self.send_panel(message.guild, member, message.author.id,  # type: ignore[arg-type]
                                      lambda **kw: message.reply(mention_author=False, **kw), mode)
        except discord.HTTPException:
            log.exception("Failed to send invest panel")
        except Exception:
            log.exception("Invest shortcut failed")

    @app_commands.command(name="invest", description="بورصة الفراعنة 📈: استثمر في الدول والذهب والنفط وبيتكوين")
    @app_commands.guild_only()
    async def invest(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        await interaction.response.defer()
        await self.send_panel(interaction.guild, interaction.user, interaction.user.id,  # type: ignore[arg-type]
                              lambda **kw: interaction.followup.send(wait=True, **kw))

    @app_commands.command(name="portfolio", description="محفظتك الاستثمارية 💼 (أو بتاعة عضو)")
    @app_commands.guild_only()
    @app_commands.describe(member="العضو (اختياري)")
    async def portfolio(self, interaction: discord.Interaction, member: discord.Member | None = None) -> None:
        member = member or interaction.user  # type: ignore[assignment]
        assert member and interaction.guild
        await interaction.response.defer()
        await self.send_panel(interaction.guild, member, interaction.user.id,
                              lambda **kw: interaction.followup.send(wait=True, **kw), "portfolio")

    # ───── أوامر الإدارة ─────
    @investadmin.command(name="event", description="خبر مخصّص يحرّك سوق (نسبة موجبة صعود، سالبة هبوط)")
    @app_commands.describe(market="السوق", percent="النسبة بين -15 و +15", text="نص الخبر (اختياري)")
    @app_commands.choices(market=[app_commands.Choice(name=a.name, value=a.key) for a in ASSETS[:25]])
    async def admin_event(self, interaction: discord.Interaction, market: app_commands.Choice[str], percent: app_commands.Range[float, -15, 15], text: str | None = None) -> None:
        from pharaohs.utils.permissions import is_power_admin
        if not is_power_admin(interaction.user):
            await interaction.response.send_message("FUCK U BITCH", ephemeral=True)
            return
        await self._ensure()
        a = ASSET_MAP[market.value]
        item = custom_news(self.prices, a.key, percent / 100, text or f"{a.name}: قرار مفاجئ يحرّك السوق")
        conn = self.db.conn
        assert conn
        ts = int(time.time())
        await conn.execute("INSERT INTO invest_news (ts, scope, asset, text, impact, detail) VALUES (?,?,?,?,?,?)", (ts, "asset", a.key, item.text, item.impact, json.dumps(item.changes)))
        await conn.execute("UPDATE invest_market SET price=?, updated_ts=? WHERE asset=?", (round(self.prices[a.key], 4), ts, a.key))
        await conn.execute("INSERT OR REPLACE INTO invest_history (asset, ts, price) VALUES (?,?,?)", (a.key, ts, round(self.prices[a.key], 4)))
        await conn.commit()
        self._hist = (0, {})
        await self._announce([item])
        await interaction.response.send_message(f"✅ اتطبّق: {a.emoji} **{a.name}** {_pct(item.impact)} → **{self.prices[a.key]:,.2f}**", ephemeral=True)

    @investadmin.command(name="tick", description="تحديث فوري للأسعار (واحد أو أكتر)")
    @app_commands.describe(count="عدد التحديثات (1-50)")
    async def admin_tick(self, interaction: discord.Interaction, count: app_commands.Range[int, 1, 50] = 1) -> None:
        from pharaohs.utils.permissions import is_power_admin
        if not is_power_admin(interaction.user):
            await interaction.response.send_message("FUCK U BITCH", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        await self._ensure()
        items = await self._run_ticks(count, int(time.time()), announce=True)
        await interaction.followup.send(f"✅ اتعمل **{count}** تحديث • أخبار جديدة: **{len(items)}**", ephemeral=True)


# ═════════════════════════════ الواجهة ═════════════════════════════
def _parse_amount(text: str) -> "int | str | None":
    t = text.strip()
    if t.lower() in _ALL:
        return "all"
    m = _AMOUNT_RE.match(t)
    return parse_amount(m.group(1), m.group(2)) if m else None


class InvestView(discord.ui.View):
    """اللوحة الرئيسية: قايمة الأسواق + (السوق / محفظتي / الأخبار / المتصدرين / تحديث)."""

    def __init__(self, cog: Invest, owner_id: int, guild_id: int, mode: str) -> None:
        super().__init__(timeout=900)
        self.cog, self.owner_id, self.guild_id, self.mode = cog, owner_id, guild_id, mode
        self.message_id = self.channel_id = 0
        self.market_select.options = [
            discord.SelectOption(label=f"{a.name} ({a.code})", description=a.blurb[:100], value=a.key, emoji=a.emoji) for a in ASSETS[:25]]
        self.toggle.label = "📊 السوق" if mode == "portfolio" else "💼 محفظتي"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(f"دي لوحة حد تاني، اكتب `{INVEST_SHORTCUT}` تفتح لوحتك 📈", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        ch = self.cog.bot.get_channel(self.channel_id)
        if ch is None or not self.message_id:
            return
        for item in self.children:
            item.disabled = True  # type: ignore[attr-defined]
        try:
            await ch.get_partial_message(self.message_id).edit(view=self)  # type: ignore[union-attr]
        except discord.HTTPException:
            pass

    async def _payload(self, member: discord.Member):  # type: ignore[no-untyped-def]
        return await (self.cog.portfolio_payload(member) if self.mode == "portfolio" else self.cog.market_payload(member))

    async def refresh(self) -> None:
        """تحديث الرسالة الأصلية مكانها (بعد صفقة من رسالة تانية)."""
        guild = self.cog.bot.get_guild(self.guild_id)
        member = guild.get_member(self.owner_id) if guild else None
        ch = self.cog.bot.get_channel(self.channel_id)
        if member is None or ch is None or not self.message_id:
            return
        try:
            embed, file = await self._payload(member)
            self.toggle.label = "📊 السوق" if self.mode == "portfolio" else "💼 محفظتي"
            await ch.get_partial_message(self.message_id).edit(embed=embed, attachments=[file] if file else [], view=self)  # type: ignore[union-attr]
        except discord.HTTPException:
            pass
        except Exception:
            log.exception("Invest panel refresh failed")

    async def _edit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        embed, file = await self._payload(interaction.user)  # type: ignore[arg-type]
        self.toggle.label = "📊 السوق" if self.mode == "portfolio" else "💼 محفظتي"
        await interaction.edit_original_response(embed=embed, attachments=[file] if file else [], view=self)

    @discord.ui.select(placeholder="🔍 اختار سوق تشوف تفاصيله وتتداول فيه…", min_values=1, max_values=1, options=[discord.SelectOption(label="…", value="_")], row=0)
    async def market_select(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        key = select.values[0]
        await interaction.response.defer(ephemeral=True)
        embed, file, held = await self.cog.asset_payload(interaction.user, key)  # type: ignore[arg-type]
        kw: dict = {"embed": embed, "view": AssetView(self.cog, self, key, held)}
        if file:
            kw["file"] = file
        await interaction.followup.send(ephemeral=True, **kw)

    @discord.ui.button(label="💼 محفظتي", style=discord.ButtonStyle.primary, row=1)
    async def toggle(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.mode = "market" if self.mode == "portfolio" else "portfolio"
        await self._edit(interaction)

    @discord.ui.button(label="📰 الأخبار", style=discord.ButtonStyle.secondary, row=1)
    async def news(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message(embed=await self.cog.news_embed_list(), ephemeral=True)

    @discord.ui.button(label="🏆 المتصدرين", style=discord.ButtonStyle.secondary, row=1)
    async def leaders(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        assert interaction.guild
        await interaction.response.send_message(embed=await self.cog.leaders_embed(interaction.guild), ephemeral=True)

    @discord.ui.button(label="🔄 تحديث", style=discord.ButtonStyle.secondary, row=1)
    async def reload(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._edit(interaction)

    @discord.ui.button(label="💰 تصفية الكل", style=discord.ButtonStyle.danger, row=2)
    async def liquidate(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        assert interaction.guild
        msg = await self.cog.sell_all(interaction.guild.id, interaction.user.id)
        await interaction.response.send_message(msg, ephemeral=True)
        await self.refresh()


class BuyModal(discord.ui.Modal):
    amount = discord.ui.TextInput(label="المبلغ (يقبل 5k / 2m / الكل)", placeholder="مثال: 5000 أو 5k", max_length=20)

    def __init__(self, cog: Invest, panel: InvestView, asset: Asset) -> None:
        super().__init__(title=f"شراء {asset.name}"[:45])
        self.cog, self.panel, self.asset = cog, panel, asset

    async def on_submit(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        val = _parse_amount(str(self.amount))
        if val is None:
            await interaction.response.send_message("❌ المبلغ مش مفهوم. اكتب رقم زي `5000` أو `5k`.", ephemeral=True)
            return
        if val == "all":
            row = await self.cog.db.get_member(interaction.guild.id, interaction.user.id)
            val = int(row["coins"])
        msg = await self.cog.buy(interaction.guild.id, interaction.user.id, self.asset.key, int(val))
        await interaction.response.defer(ephemeral=True)
        embed, file, held = await self.cog.asset_payload(interaction.user, self.asset.key)  # type: ignore[arg-type]
        kw: dict = {"content": msg, "embed": embed, "attachments": [file] if file else [], "view": AssetView(self.cog, self.panel, self.asset.key, held)}
        await interaction.edit_original_response(**kw)
        await self.panel.refresh()


class AssetView(discord.ui.View):
    """تفاصيل سوق واحد (رسالة خاصة): شراء وبيع."""

    def __init__(self, cog: Invest, panel: InvestView, key: str, held: bool) -> None:
        super().__init__(timeout=600)
        self.cog, self.panel, self.key = cog, panel, key
        for b in (self.sell25, self.sell50, self.sell_all):
            b.disabled = not held

    @discord.ui.button(label="🛒 شراء", style=discord.ButtonStyle.success, row=0)
    async def buy(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(BuyModal(self.cog, self.panel, _ph(self.key)))

    async def _do_sell(self, interaction: discord.Interaction, pct: int) -> None:
        assert interaction.guild
        msg = await self.cog.sell(interaction.guild.id, interaction.user.id, self.key, pct)
        await interaction.response.defer(ephemeral=True)
        embed, file, held = await self.cog.asset_payload(interaction.user, self.key)  # type: ignore[arg-type]
        await interaction.edit_original_response(content=msg, embed=embed, attachments=[file] if file else [], view=AssetView(self.cog, self.panel, self.key, held))
        await self.panel.refresh()

    @discord.ui.button(label="بيع 25%", style=discord.ButtonStyle.secondary, row=0)
    async def sell25(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._do_sell(interaction, 25)

    @discord.ui.button(label="بيع 50%", style=discord.ButtonStyle.secondary, row=0)
    async def sell50(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._do_sell(interaction, 50)

    @discord.ui.button(label="بيع الكل", style=discord.ButtonStyle.danger, row=0)
    async def sell_all(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self._do_sell(interaction, 100)

"""نظام الممالك: ابني دولتك من الصفر، طوّر مبانيك، درّب جيشك، اتاجر في السوق، وحارب عشان تبقى أغنى مملكة.

الأوامر (/kingdom):
  found  — اختار دولتك (دولة حقيقية بعلمها)         my     — لوحة التحكم (بناء • جيش • سوق • ضرايب • هجوم)
  view   — شوف مملكة أي عضو (كارت صورة)             attack — هاجم مملكة عضو (وتقدر تحدد نسبة الجيش)
  top    — قائمة العظماء (هيبة / قوة / ثروة)        abandon — سيب دولتك (وتقدر تختار غيرها)
  guide  — شرح اللعبة                                protect — اشتري ساعات حماية (من المحفظة)
  ally / unally / allies — تحالفات (الحليف مينفعش تهاجمه)
اختصارات الكتابة (من غير سلاش): ابدأ • دولتي • حماية 2 • تحالف @عضو • هاجم @عضو • مملكة @عضو • عظماء • جيشي/مبانيي/سوقي/ضرايبي • شرح الممالك • اختصارات
القواعد والأرقام كلها في pharaohs/utils/kingdoms_logic.py (اتعدّل هناك لو عايز توازن اللعبة).
"""
from __future__ import annotations

import asyncio
import io
import random
import re
import time
import types
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cards.base import clean_name, render_limited
from pharaohs.cards.kingdom_cards import render_battle_card, render_kingdom_card, render_top_card
from pharaohs.cards.kingdom_panels import render_army_card, render_bank_card, render_build_card, render_market_card, render_tax_card
from pharaohs.config.economy import BANK_MAX_BALANCE
from pharaohs.logsetup import log
from pharaohs.utils import countries as C
from pharaohs.utils import kingdoms_logic as L
from pharaohs.utils.economy import money
from pharaohs.utils.kingdoms_db import KingdomStore

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

GOLD = 0xE9B949
MY_WORDS = {"دولتي", "مملكتي"}   # اختصارات فتح لوحة الدولة بالكتابة العادية
START_WORDS = {"ابدأ", "ابدا"}   # اختصار البداية: بيفتح قايمة اختيار الدولة
PROTECT_COST_PER_HOUR = 60_000   # جنيه لكل ساعة حماية (من المحفظة). عدّلها لو الاقتصاد عندك أصغر/أكبر
PROTECT_MAX_HOURS = 72           # أقصى حماية متراكمة (عشان محدش يبقى محصّن للأبد)
MAX_ALLIES = 3                   # أقصى عدد حلفاء لكل دولة
MIGRATE_OLD_GOLD = True          # الذهب القديم المتخزّن في الممالك بيتحوّل مرة واحدة لجنيه في محفظة صاحبها (False = يتمسح)
PROTECT_RE = re.compile(r"^حماي[ةه]\s+(\d{1,3})(?:\s*ساع(?:ة|ه|ات))?$")
_MENTION = re.compile(r"<@[!&]?\d+>")


def _norm_set(words) -> set[str]:
    return {C.norm(w) for w in words}


def _norm_map(d: dict[str, str]) -> dict[str, str]:
    return {C.norm(k): v for k, v in d.items()}


# كل الكلمات بتتقارن بعد التوحيد (من غير تشكيل/همزات): «مملكة» = «مملكه»
_MY, _START = _norm_set(MY_WORDS), _norm_set(START_WORDS)
_ATTACK = _norm_set({"هاجم", "اهجم", "هجوم", "حارب", "غزو", "اغزو", "attack"})
_VIEW = _norm_set({"مملكة", "دولة", "كارت", "عرض"})                          # بتشتغل مع منشن/رد بس
_PAGES = _norm_map({"بناء": "build", "مباني": "build", "جيش": "army", "سوق": "market", "ضرايب": "tax", "ضريبة": "tax"})
_PAGE_ONE = _norm_map({"مبانيي": "build", "جيشي": "army", "سوقي": "market", "ضرايبي": "tax", "ضريبتي": "tax"})
_TOP = _norm_map({"عظماء": "prestige", "العظماء": "prestige", "عظماء الممالك": "prestige", "توب الممالك": "prestige",
                  "ترتيب الممالك": "prestige", "ترتيب الدول": "prestige", "اعلى هيبة": "prestige",
                  "اقوى دولة": "power", "اقوى الدول": "power", "اقوى جيش": "power", "اقوى مملكة": "power",
                  "اغنى دولة": "wealth", "اغنى الدول": "wealth", "اغنى مملكة": "wealth"})
_GUIDE = _norm_set({"شرح الممالك", "دليل الممالك", "شرح الدول"})
_SHORTS = _norm_set({"اختصارات", "اختصارات الممالك", "اختصارات الدول", "اوامر الممالك"})
_ABANDON = _norm_set({"سيب دولتي", "اترك دولتي", "سيب مملكتي", "اترك مملكتي"})
_ALLY = _norm_set({"تحالف", "حالف"})

SHORTCUTS_TEXT = (
    "🏺 **ابدأ** — اختار دولتك من قايمة بالأعلام\n"
    "👑 **دولتي** / **مملكتي** — لوحة التحكم\n"
    "⚔️ **هاجم @عضو** (أو رد على رسالته بـ «هاجم») — هجوم بكل جيشك • **هاجم @عضو 50** — بنص جيشك\n"
    "🔎 **مملكة @عضو** — كارت مملكته\n"
    "🏆 **عظماء** — الأعلى هيبة • **اقوى دولة** — الأقوى جيشًا • **اغنى دولة** — الأغنى\n"
    "🏗️ **مبانيي** • 🪖 **جيشي** • 💱 **سوقي** • 💰 **ضرايبي** — تفتح الصفحة على طول (أو «دولتي جيش»)\n"
    "🛡️ **حماية 2** — تشتري ساعتين حماية من محفظتك • 🤝 **تحالف @عضو** — تعرض عليه تحالف\n"
    "📜 **شرح الممالك** — دليل اللعبة • 🗑️ **سيب دولتي** — تحذف دولتك بعد تأكيد\n"
    "⌨️ **اختصارات** — القايمة دي"
)


class _MsgResponse:
    def __init__(self, ctx: "MsgCtx") -> None:
        self.ctx, self._done = ctx, False

    def is_done(self) -> bool:
        return self._done

    async def defer(self, **_: Any) -> None:
        self._done = True

    async def send_message(self, content: str | None = None, *, ephemeral: bool = False, **kw: Any) -> None:
        self._done = True
        # مفيش «ephemeral» في الرسايل العادية: رسايل الأخطاء القصيرة بتتمسح لوحدها بعد ثواني
        if ephemeral and "embed" not in kw and "file" not in kw and "view" not in kw:
            kw["delete_after"] = 15
        await self.ctx.reply(content, **kw)


class _MsgFollowup:
    def __init__(self, ctx: "MsgCtx") -> None:
        self.ctx = ctx

    async def send(self, content: str | None = None, *, ephemeral: bool = False, **kw: Any) -> None:
        if ephemeral and "embed" not in kw and "file" not in kw:
            kw["delete_after"] = 15
        await self.ctx.reply(content, **kw)


class MsgCtx:
    """واجهة Interaction مصغّرة فوق رسالة عادية، عشان اختصارات الكتابة تستخدم نفس دوال الأوامر بالظبط."""

    def __init__(self, message: discord.Message) -> None:
        self.message, self.guild, self.user, self.channel = message, message.guild, message.author, message.channel
        self.response, self.followup = _MsgResponse(self), _MsgFollowup(self)

    async def reply(self, content: str | None = None, **kw: Any) -> None:
        kw.pop("ephemeral", None)
        try:
            await self.message.reply(content, mention_author=False, **kw)
        except discord.HTTPException:           # الرسالة الأصلية اتمسحت مثلًا
            try:
                await self.channel.send(content, **kw)  # type: ignore[union-attr]
            except discord.HTTPException:
                log.warning("couldn't answer kingdom shortcut")


def flag_emoji(code: str) -> str:
    return "".join(chr(0x1F1E6 + ord(c) - 97) for c in code if "a" <= c <= "z")


_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٬,٫", "0123456789   ")


def parse_amount(text: str) -> int | None:
    t = (text or "").translate(_DIGITS).replace(" ", "")
    return int(t) if t.isdigit() and 0 < int(t) <= 10_000_000 else None


def res_line(k: dict[str, Any]) -> str:
    return "  ".join(f"{L.RES_EMOJI[r]} **{L.fmt_num(k[r])}**" for r in L.RES)


def bar(frac: float, n: int = 10) -> str:
    f = max(0, min(n, round(frac * n)))
    return "▰" * f + "▱" * (n - f)


# ═════════════════════════════ الكوج ═════════════════════════════
def protect(st: dict[str, Any], hours: int) -> tuple[bool, str]:
    """شراء حماية: بتتخصم من الذهب (= المحفظة) والوقت بيتراكم لحد PROTECT_MAX_HOURS."""
    if hours < 1:
        return False, "أقل مدة حماية ساعة واحدة."
    k = st["k"]
    now = time.time()
    base = max(now, k["shield_until"])
    if (base - now) / 3600 + hours > PROTECT_MAX_HOURS:
        left = max(0, int((PROTECT_MAX_HOURS * 3600 - (base - now)) // 3600))
        return False, f"أقصى حماية متراكمة **{PROTECT_MAX_HOURS}** ساعة. تقدر تزوّد **{left}** ساعة بس."
    cost = hours * PROTECT_COST_PER_HOUR
    if k["gold"] < cost:
        return False, f"الحماية بـ **{L.fmt_num(cost)}** جنيه ({hours} ساعة) وناقصك {L.fmt_num(cost - k['gold'])} 🪙"
    k["gold"] -= cost
    k["shield_until"] = base + hours * 3600
    return True, f"🛡️ اشتريت **{hours}** ساعة حماية بـ {L.fmt_num(cost)} 🪙 (باقي {L.fmt_time(int(k['shield_until'] - now))})"


class Kingdoms(commands.Cog):
    kingdom = app_commands.Group(name="kingdom", description="👑 نظام الممالك: ابني دولتك وحارب", guild_only=True)

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.store = KingdomStore(bot.db)
        self._locks: dict[int, asyncio.Lock] = {}
        self._cool: dict[int, float] = {}

    async def cog_load(self) -> None:
        await self.store.ensure_schema()

    def lock(self, gid: int) -> asyncio.Lock:
        return self._locks.setdefault(gid, asyncio.Lock())

    # ───── مساعدات ─────
    async def _owner_name(self, guild: discord.Guild, uid: int) -> str:
        m = guild.get_member(uid)
        return m.display_name if m else f"حاكم #{str(uid)[-4:]}"

    async def _ranked(self, gid: int) -> list[dict[str, Any]]:
        states = await self.store.all_states(gid)
        for st in states:
            await self._pull(gid, st, commit=False)   # الذهب = رصيد المحفظة (للعرض بس)
            L.settle(st)   # في الذاكرة بس (للعرض)، مش بنحفظه
        return sorted(states, key=lambda s: (-s["k"]["prestige"], s["k"]["id"]))

    async def card_info(self, guild: discord.Guild, st: dict[str, Any], rank: int) -> dict[str, Any]:
        k, lv = st["k"], L.levels_of(st)
        left = int(k["shield_until"] - time.time())
        return {
            "name": k["name"], "code": k.get("code") or "", "owner": await self._owner_name(guild, k["owner_id"]), "emblem": k["emblem"], "color": k["color"],
            "rank": rank, "prestige": k["prestige"], "res": {r: k[r] for r in L.RES}, "rates": L.hourly(st), "cap": L.storage_cap(lv["storage"]),
            "pop": k["pop"], "pop_cap": L.pop_cap(lv["house"]), "army": L.army_slots(st["army"]), "army_cap": L.army_cap(lv["barracks"]),
            "power": L.total_power(st), "wealth": L.wealth(st), "happiness": L.happiness(k["tax"], lv["temple"]), "tax": k["tax"],
            "wins": k["wins"], "losses": k["losses"], "levels": lv, "seed": k["id"],
            "upgrading": {key: b["up_to"] for key, b in st["buildings"].items() if b["up_to"]},
            "shield_left": max(0, left), "shield_left_txt": L.fmt_time(left) if left > 0 else "",
        }

    async def card_file(self, guild: discord.Guild, st: dict[str, Any], filename: str = "kingdom.png") -> discord.File | None:
        ranked = await self._ranked(guild.id)
        rank = next((i + 1 for i, s in enumerate(ranked) if s["k"]["id"] == st["k"]["id"]), len(ranked))
        try:
            png = await render_limited(render_kingdom_card, await self.card_info(guild, st, rank))
        except Exception:
            log.exception("kingdom card render failed")
            return None
        return discord.File(io.BytesIO(png), filename=filename)

    async def mutate(self, gid: int, kid: int, fn) -> tuple[tuple[bool, str], list[str]]:
        """بيحمّل المملكة، يحدّث إنتاجها لحد دلوقتي، ينفّذ العملية، ويحفظ — كله تحت قفل السيرفر."""
        async with self.lock(gid):
            st = await self.store.load(kid)
            if st is None:
                return (False, "المملكة مش موجودة."), []
            await self._pull(gid, st, commit=True)
            events = L.settle(st)
            result = fn(st)
            if not await self._push(gid, st, strict=True, kind="kingdom"):
                return (False, "رصيدك اتغيّر وانت بتنفّذ العملية، جرّب تاني."), events
        return result, events

    # ═════════════════ الذهب 🪙 = فلوس المحفظة (بالجنيه) ═════════════════
    # المحفظة (members.coins) هي المصدر الوحيد للحقيقة. عمود gold في جدول الممالك بيحتفظ بالكسور بس (أقل من 1).
    # قبل أي حساب بنسحب رصيد المحفظة جوه st["k"]["gold"]، وبعدها بنكتب الفرق للمحفظة ذريًا ونحفظ المملكة.
    async def _wallet(self, gid: int, uid: int) -> int:
        return int((await self.bot.db.get_member(gid, uid))["coins"])

    async def _wallet_add(self, gid: int, uid: int, delta: int, kind: str | None, *, strict: bool) -> int | None:
        """بيزوّد/بينقّص المحفظة ذريًا. strict: لو الرصيد هيبقى سالب مفيش حاجة بتتغيّر وبيرجع None، وإلا بينزل لصفر بالكتير."""
        db = self.bot.db
        if strict:
            row = await db.execute_returning(
                "UPDATE members SET coins = coins + ? WHERE guild_id=? AND user_id=? AND coins + ? >= 0 RETURNING coins",
                (delta, gid, uid, delta))
        else:
            row = await db.execute_returning(
                "UPDATE members SET coins = MAX(coins + ?, 0) WHERE guild_id=? AND user_id=? RETURNING coins",
                (delta, gid, uid))
        if row is None:
            return None
        if kind:
            try:
                await db.record(gid, uid, delta, row["coins"], kind)
            except Exception:
                log.exception("kingdom wallet ledger write failed")   # الفلوس اتحرّكت، السجل بس فشل
        return int(row["coins"])

    async def _pull(self, gid: int, st: dict[str, Any], *, commit: bool) -> None:
        """بيحط رصيد المحفظة (+ الكسور) في st["k"]["gold"]. commit=False للعرض بس (من غير أي كتابة)."""
        k = st["k"]
        old = float(k["gold"])
        whole = int(old)
        frac = old - whole
        wallet = await self._wallet(gid, k["owner_id"])
        if commit and whole:
            # ذهب قديم كان متخزّن في المملكة قبل الربط: بيتحوّل مرة واحدة لجنيه في المحفظة
            if MIGRATE_OLD_GOLD:
                new = await self._wallet_add(gid, k["owner_id"], whole, "kingdom_migrate", strict=False)
                wallet = new if new is not None else wallet
            k["gold"] = frac
            await self.store.save(st)
        st["_wallet"] = wallet
        k["gold"] = wallet + frac + (whole if (not commit and MIGRATE_OLD_GOLD) else 0)

    async def _push(self, gid: int, st: dict[str, Any], *, strict: bool, kind: str | None = None) -> bool:
        """بيكتب فرق الذهب للمحفظة ويحفظ المملكة. بيرجع False (ومفيش حاجة بتتحفظ) لو strict والرصيد اتغيّر ومبقاش يكفي."""
        k = st["k"]
        base = int(st.pop("_wallet", 0))
        total = max(0.0, float(k["gold"]))
        whole = int(total)
        frac = total - whole
        delta = whole - base
        now_wallet = base
        if delta:
            got = await self._wallet_add(gid, k["owner_id"], delta, kind, strict=strict)
            if got is None:
                return False
            now_wallet = got
        k["gold"] = frac
        try:
            await self.store.save(st)
        except Exception:
            if delta:   # المملكة ماتحفظتش → نرجّع المحفظة زي ما كانت
                await self._wallet_add(gid, k["owner_id"], -delta, None, strict=False)
            raise
        k["gold"] = now_wallet + frac   # للعرض بعد الحفظ
        return True

    async def _require_kingdom(self, interaction: discord.Interaction) -> int | None:
        assert interaction.guild is not None
        kid = await self.store.id_of(interaction.guild.id, interaction.user.id)
        if kid is None:
            await interaction.response.send_message("معندكش مملكة لسه 🏜️ ابدأ بـ `/kingdom found`", ephemeral=True)
        return kid

    # ═════════════════════════════ اختصار «دولتي» ═════════════════════════════
    def _parse(self, message: discord.Message) -> tuple | None:
        """بيفهم الاختصار المكتوب (من غير ما يلمس الداتابيز). بيرجّع None لو الرسالة كلام عادي."""
        text = _MENTION.sub(" ", message.content).strip()
        n = C.norm(text)
        toks = n.split()
        if not toks or len(n) > 80:
            return None
        target: discord.abc.User | None = message.mentions[0] if message.mentions else None
        ref = message.reference.resolved if message.reference else None
        if target is None and isinstance(ref, discord.Message):
            target = ref.author
        if n in _MY:
            return ("hub", "home")
        if n in _START:
            return ("start",)
        if n in _PAGE_ONE:
            return ("hub", _PAGE_ONE[n])
        if len(toks) == 2 and toks[0] in _MY and toks[1] in _PAGES:
            return ("hub", _PAGES[toks[1]])
        if n in _TOP:
            return ("top", _TOP[n])
        if n in _GUIDE:
            return ("guide",)
        if n in _SHORTS:
            return ("shortcuts",)
        if n in _ABANDON:
            return ("abandon",)
        pm = PROTECT_RE.match(text.translate(_DIGITS).strip())
        if pm:
            return ("protect", int(pm.group(1)))
        if toks[0] in _ALLY and target is not None and len(toks) <= 2:
            return ("ally", target)
        if toks[0] in _ATTACK:
            if target is None:
                return ("attack_hint",) if len(toks) == 1 else None
            m = re.search(r"\d{1,3}", text.translate(_DIGITS))
            return ("attack", target, max(10, min(100, int(m.group()))) if m else 100)
        if toks[0] in _VIEW and target is not None:
            return ("view", target)
        return None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not message.content:
            return
        cmd = self._parse(message)
        if cmd is None:
            return
        now = time.monotonic()
        if now - self._cool.get(message.author.id, 0.0) < 3:   # منع الإغراق
            return
        self._cool[message.author.id] = now
        guild, author, kind = message.guild, message.author, cmd[0]
        ctx = MsgCtx(message)
        kid = await self.store.id_of(guild.id, author.id)
        need = {"hub", "attack", "abandon", "protect", "ally"}
        if kind in need and kid is None:
            await ctx.reply("معندكش دولة لسه 🏜️ اكتب **ابدأ** (أو `/kingdom found`) واختار دولتك.")
            return
        try:
            if kind == "start":
                if kid is not None:
                    return await ctx.reply("عندك دولة بالفعل 👑 اكتب **دولتي** عشان تفتح لوحة التحكم.")
                view = CountryPickView(self, author.id, guild.id)
                await view.load()
                view.message = await message.reply(view.text(), view=view, mention_author=False)
            elif kind == "hub":
                if not isinstance(author, discord.Member):
                    return
                view = KView(self, author, kid, cmd[1])  # type: ignore[arg-type]
                async with message.channel.typing():
                    embed, files = await self.page_payload(view)
                await message.reply(embed=embed, files=files, view=view, mention_author=False)
            elif kind == "attack":
                async with message.channel.typing():
                    await self.run_attack(ctx, cmd[1], cmd[2], via_slash=True)  # type: ignore[arg-type]
            elif kind == "protect":
                (ok, msg), _ = await self.mutate(guild.id, kid, lambda st: protect(st, cmd[1]))  # type: ignore[arg-type]
                await ctx.reply(("" if ok else "❌ ") + msg)
            elif kind == "ally":
                if isinstance(author, discord.Member):
                    _, msg = await self.propose_ally(guild, author, cmd[1], message.channel)  # type: ignore[arg-type]
                    await ctx.reply(msg)
            elif kind == "attack_hint":
                if kid is not None:
                    await ctx.reply("منشن اللي عايز تهاجمه: **هاجم @فلان** (أو رد على رسالته بـ «هاجم») ⚔️", delete_after=15)
            elif kind == "view":
                async with message.channel.typing():
                    await self.view_cmd.callback(self, ctx, cmd[1])  # type: ignore[arg-type,misc]
            elif kind == "top":
                async with message.channel.typing():
                    await self.top_cmd.callback(self, ctx, types.SimpleNamespace(value=cmd[1]))  # type: ignore[arg-type,misc]
            elif kind == "guide":
                await self.guide_cmd.callback(self, ctx)  # type: ignore[arg-type,misc]
            elif kind == "shortcuts":
                await ctx.reply(embed=discord.Embed(color=GOLD, title="⌨️ اختصارات الممالك", description=SHORTCUTS_TEXT))
            elif kind == "abandon":
                await self.abandon_cmd.callback(self, ctx)  # type: ignore[arg-type,misc]
        except discord.HTTPException:
            log.warning("kingdom shortcut reply failed (%s)", kind)

    # ═════════════════════════════ التحالفات ═════════════════════════════
    async def propose_ally(self, guild: discord.Guild, proposer: discord.Member, target: discord.abc.User, channel: Any) -> tuple[bool, str]:
        if target.bot or target.id == proposer.id:
            return False, "اختار حاكم تاني للتحالف 🤝"
        a_id, b_id = await self.store.id_of(guild.id, proposer.id), await self.store.id_of(guild.id, target.id)
        if a_id is None:
            return False, "معندكش دولة لسه 🏜️"
        if b_id is None:
            return False, f"{target.display_name} معندوش دولة."
        if await self.store.are_allies(a_id, b_id):
            return False, "انتوا حلفاء بالفعل 🤝"
        if len(await self.store.allies_of(a_id)) >= MAX_ALLIES:
            return False, f"وصلت لأقصى عدد حلفاء ({MAX_ALLIES}). افسخ تحالف قبل ما تضيف جديد."
        if len(await self.store.allies_of(b_id)) >= MAX_ALLIES:
            return False, f"{target.display_name} وصل لأقصى عدد حلفاء ({MAX_ALLIES})."
        view = AllyView(self, guild.id, a_id, b_id, proposer, target)
        content = f"🤝 **{proposer.display_name}** بيعرض عليك تحالف بين دولتكم في **{guild.name}**.\nالتحالف معناه إن محدش فيكم يقدر يهاجم التاني، وكل دولة بتفضل مستقلة وأموالها منفصلة."
        try:
            await target.send(content, view=view)
            return True, f"📨 بعتّ طلب التحالف لـ **{target.display_name}** في الخاص."
        except (discord.Forbidden, discord.HTTPException):
            pass
        try:
            await channel.send(f"{target.mention} {content}", view=view, allowed_mentions=discord.AllowedMentions(users=[target]))
            return True, f"📨 خاصه مقفول، فبعتّ الطلب لـ **{target.display_name}** هنا في الروم."
        except discord.HTTPException:
            return False, "معرفتش أبعت الطلب 😕"

    async def confirm_ally(self, gid: int, a_id: int, b_id: int, proposer_id: int, target_id: int) -> tuple[bool, str]:
        async with self.lock(gid):
            if await self.store.id_of(gid, proposer_id) != a_id or await self.store.id_of(gid, target_id) != b_id:
                return False, "إحدى الدولتين اتغيّرت أو اتمسحت، الطلب اتلغى."
            if await self.store.are_allies(a_id, b_id):
                return False, "انتوا حلفاء بالفعل 🤝"
            if len(await self.store.allies_of(a_id)) >= MAX_ALLIES or len(await self.store.allies_of(b_id)) >= MAX_ALLIES:
                return False, f"أحدكم وصل لأقصى عدد حلفاء ({MAX_ALLIES})."
            await self.store.add_ally(gid, a_id, b_id)
        return True, "🤝 اتعمل التحالف!"

    async def _dm(self, user: discord.abc.User, text: str) -> None:
        try:
            await user.send(text)
        except (discord.Forbidden, discord.HTTPException):
            pass   # الخاص مقفول، مش مشكلة

    # ═════════════════════════════ الأوامر ═════════════════════════════
    @kingdom.command(name="protect", description="🛡️ اشتري ساعات حماية لدولتك (من محفظتك)")
    @app_commands.describe(hours="عدد الساعات (1 على الأقل)")
    async def protect_cmd(self, interaction: discord.Interaction, hours: app_commands.Range[int, 1, 72]) -> None:
        kid = await self._require_kingdom(interaction)
        if kid is None:
            return
        assert interaction.guild is not None
        (ok, msg), _ = await self.mutate(interaction.guild.id, kid, lambda st: protect(st, hours))
        await interaction.response.send_message(("" if ok else "❌ ") + msg, ephemeral=not ok)

    @kingdom.command(name="ally", description="🤝 اعرض تحالف على حاكم (محدش فيكم يهاجم التاني)")
    @app_commands.describe(user="الحاكم اللي هتتحالف معاه")
    async def ally_cmd(self, interaction: discord.Interaction, user: discord.Member) -> None:
        assert interaction.guild is not None and isinstance(interaction.user, discord.Member)
        await interaction.response.defer(ephemeral=True)
        _, msg = await self.propose_ally(interaction.guild, interaction.user, user, interaction.channel)
        await interaction.followup.send(msg, ephemeral=True)

    @kingdom.command(name="unally", description="💔 افسخ تحالف مع حاكم")
    @app_commands.describe(user="الحليف اللي هتفسخ معاه")
    async def unally_cmd(self, interaction: discord.Interaction, user: discord.Member) -> None:
        assert interaction.guild is not None
        gid = interaction.guild.id
        async with self.lock(gid):
            a_id, b_id = await self.store.id_of(gid, interaction.user.id), await self.store.id_of(gid, user.id)
            if a_id is None or b_id is None or not await self.store.are_allies(a_id, b_id):
                return await interaction.response.send_message("انتوا مش حلفاء أصلًا.", ephemeral=True)
            await self.store.remove_ally(a_id, b_id)
        await interaction.response.send_message(f"💔 فسخت التحالف مع **{user.display_name}**.", ephemeral=True)
        await self._dm(user, f"💔 **{interaction.user.display_name}** فسخ التحالف بينكم في **{interaction.guild.name}**.")

    @kingdom.command(name="allies", description="🤝 قائمة حلفائك")
    async def allies_cmd(self, interaction: discord.Interaction) -> None:
        kid = await self._require_kingdom(interaction)
        if kid is None:
            return
        assert interaction.guild is not None
        lines = []
        for ally_id in await self.store.allies_of(kid):
            st = await self.store.load(ally_id)
            if st:
                lines.append(f"🤝 **{st['k']['name']}** — {await self._owner_name(interaction.guild, st['k']['owner_id'])}")
        await interaction.response.send_message("\n".join(lines) if lines else "معندكش حلفاء لسه. جرّب `/kingdom ally`.", ephemeral=True)

    async def _create(self, guild: discord.Guild, user: discord.abc.User, code: str) -> tuple[str | None, discord.Embed | None, discord.File | None]:
        """بيأسس المملكة (تحت قفل السيرفر). بيرجّع (رسالة خطأ) أو (إمبد + كارت) — مشترك بين الأمر واختصار «ابدأ»."""
        name = C.BY_CODE.get(code)
        if name is None:
            return "مفيش دولة بالاسم ده في القايمة.", None, None
        async with self.lock(guild.id):
            if await self.store.id_of(guild.id, user.id):
                return "عندك دولة بالفعل! افتحها بـ `/kingdom my` 👑", None, None
            if code in await self.store.taken_codes(guild.id):
                return f"**{name}** واخدها لاعب تاني في السيرفر، اختار دولة تانية.", None, None
            kid = await self.store.create(guild.id, user.id, name, 0, 0, code)
            st0 = await self.store.load(kid)
            if st0 is not None:   # الذهب = المحفظة، فمفيش ذهب مجاني في البداية (الموارد التانية زي ما هي)
                st0["k"]["gold"] = 0.0
                await self.store.save(st0)
        st = await self.store.load(kid)
        assert st is not None
        await self._pull(guild.id, st, commit=False)
        file = await self.card_file(guild, st)
        e = discord.Embed(color=GOLD, title=f"🏺 {name} بقت ليها حاكم جديد!",
                          description=(f"{user.mention} بقى حاكم **{name}**.\n"
                                       f"🛡️ دولتك تحت **حماية 24 ساعة** (بتنكسر لو هاجمت حد).\n"
                                       "اكتب **دولتي** (أو `/kingdom my`) عشان تبني وتدرّب وتتاجر، و`/kingdom guide` لشرح اللعبة."))
        if file:
            e.set_image(url="attachment://kingdom.png")
        return None, e, file

    @kingdom.command(name="found", description="🏺 اختار دولتك وابدأ من الصفر")
    @app_commands.describe(country="اكتب اسم الدولة واختارها من القايمة (مصر، السعودية، فرنسا…)")
    async def found_cmd(self, interaction: discord.Interaction, country: str) -> None:
        guild = interaction.guild
        assert guild is not None
        code = country.lower() if country.lower() in C.BY_CODE else C.by_name(country)
        if code is None:
            return await interaction.response.send_message("مفيش دولة بالاسم ده في القايمة. اكتب الاسم واختار من الاقتراحات.", ephemeral=True)
        await interaction.response.defer()
        err, embed, file = await self._create(guild, interaction.user, code)
        if err:
            return await interaction.followup.send(err, ephemeral=True)
        await interaction.followup.send(embed=embed, file=file) if file else await interaction.followup.send(embed=embed)

    @found_cmd.autocomplete("country")
    async def _country_ac(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        taken = await self.store.taken_codes(interaction.guild.id) if interaction.guild else set()
        return [app_commands.Choice(name=n, value=c) for c, n in C.search(current, taken)]

    @kingdom.command(name="my", description="🏰 لوحة تحكم مملكتك (بناء • جيش • سوق • ضرايب • هجوم)")
    async def my_cmd(self, interaction: discord.Interaction) -> None:
        kid = await self._require_kingdom(interaction)
        if kid is None:
            return
        assert isinstance(interaction.user, discord.Member)
        view = KView(self, interaction.user, kid)
        await interaction.response.defer(ephemeral=True)
        embed, files = await self.page_payload(view)
        await interaction.followup.send(embed=embed, files=files, view=view, ephemeral=True)

    @kingdom.command(name="view", description="🔎 شوف مملكة عضو (كارت صورة)")
    @app_commands.describe(user="العضو (الافتراضي: انت)")
    async def view_cmd(self, interaction: discord.Interaction, user: discord.Member | None = None) -> None:
        guild = interaction.guild
        assert guild is not None
        target = user or interaction.user
        kid = await self.store.id_of(guild.id, target.id)
        if kid is None:
            msg = "معندكش مملكة لسه 🏜️ ابدأ بـ `/kingdom found`" if target.id == interaction.user.id else f"{target.display_name} معندوش مملكة."
            return await interaction.response.send_message(msg, ephemeral=True)
        await interaction.response.defer()
        async with self.lock(guild.id):
            st = await self.store.load(kid)
            assert st is not None
            await self._pull(guild.id, st, commit=False)
            L.settle(st)
        file = await self.card_file(guild, st)
        if file is None:
            return await interaction.followup.send("معرفتش أرسم الكارت دلوقتي، جرب تاني 🏺")
        await interaction.followup.send(file=file)

    @kingdom.command(name="top", description="🏆 قائمة العظماء")
    @app_commands.describe(by="الترتيب حسب إيه؟")
    @app_commands.choices(by=[app_commands.Choice(name="الهيبة", value="prestige"), app_commands.Choice(name="القوة العسكرية", value="power"), app_commands.Choice(name="الثروة", value="wealth"), app_commands.Choice(name="الانتصارات", value="wins"), app_commands.Choice(name="الموارد", value="resources")])
    async def top_cmd(self, interaction: discord.Interaction, by: app_commands.Choice[str] | None = None) -> None:
        guild = interaction.guild
        assert guild is not None
        metric = by.value if by else "prestige"
        ranked = await self._ranked(guild.id)
        if not ranked:
            return await interaction.response.send_message("مفيش ممالك لسه! كون أول حاكم: `/kingdom found` 👑", ephemeral=True)
        await interaction.response.defer()
        val = {"prestige": lambda s: s["k"]["prestige"], "power": L.total_power, "wealth": L.wealth, "wins": lambda s: s["k"]["wins"],
               "resources": lambda s: sum(s["k"][r] for r in L.RES if r != "gold")}[metric]
        label = {"prestige": "الأعلى هيبة في السيرفر", "power": "الأقوى جيشًا في السيرفر", "wealth": "الأغنى في السيرفر", "wins": "الأكثر انتصارات في السيرفر", "resources": "الأغنى بالموارد في السيرفر"}[metric]
        rows = []
        for st in sorted(ranked, key=lambda s: -val(s))[:10]:
            k = st["k"]
            v = int(val(st))
            owner = await self._owner_name(guild, k["owner_id"])
            rows.append({"name": k["name"], "code": k.get("code") or "", "owner": owner, "emblem": k["emblem"], "color": k["color"], "value": v, "value_text": L.fmt_num(v),
                         "sub": f"الحاكم: {owner} · {k['wins']} نصر"})
        try:
            png = await render_limited(render_top_card, "قائمة العظماء", label, rows)
        except Exception:
            log.exception("kingdom top render failed")
            return await interaction.followup.send("معرفتش أرسم القائمة دلوقتي، جرب تاني 🏺")
        await interaction.followup.send(file=discord.File(io.BytesIO(png), filename="kingdoms_top.png"))

    @kingdom.command(name="attack", description="⚔️ هاجم مملكة عضو")
    @app_commands.describe(target="صاحب المملكة اللي هتهاجمها", percent="نسبة جيشك اللي هتبعتها (10-100)")
    async def attack_cmd(self, interaction: discord.Interaction, target: discord.Member, percent: app_commands.Range[int, 10, 100] = 100) -> None:
        kid = await self._require_kingdom(interaction)
        if kid is None:
            return
        await self.run_attack(interaction, target, percent, via_slash=True)

    @kingdom.command(name="abandon", description="🗑️ سيب دولتك نهائيًا (وتقدر تختار غيرها)")
    async def abandon_cmd(self, interaction: discord.Interaction) -> None:
        kid = await self._require_kingdom(interaction)
        if kid is None:
            return
        await interaction.response.send_message("⚠️ متأكد؟ دولتك وجيشك ومبانيك هيتمسحوا **نهائيًا**.", view=AbandonView(self, interaction.user.id, kid), ephemeral=True)

    async def _can_admin(self, interaction: discord.Interaction) -> bool:
        perms = getattr(interaction.user, "guild_permissions", None)
        return bool(await self.bot.is_owner(interaction.user) or (perms and (perms.administrator or perms.manage_guild)))

    def _who(self, guild: discord.Guild, uid: int) -> tuple[str, bool]:
        """اسم الحاكم + هل لسه في السيرفر؟ (لو خرج بنعرض اليوزر/الأيدي)."""
        m = guild.get_member(uid)
        if m:
            return m.display_name, True
        u = self.bot.get_user(uid)
        return (f"{u.name} (خرج)" if u else f"خرج • {uid}"), False

    @kingdom.command(name="remove", description="🛠️ (إدارة) شيل دولة من عضو — حتى لو خرج من السيرفر")
    @app_commands.describe(kingdom="اختار الدولة من القايمة (بتظهر بالدولة واسم الحاكم) أو الصق أيدي العضو",
                           user="أو اختار العضو نفسه (لو لسه في السيرفر)")
    async def remove_cmd(self, interaction: discord.Interaction, kingdom: str | None = None, user: discord.User | None = None) -> None:
        guild = interaction.guild
        assert guild is not None
        if not await self._can_admin(interaction):
            return await interaction.response.send_message("الأمر ده لمدير البوت أو إدارة السيرفر بس 🔒", ephemeral=True)
        kid: int | None = None
        if user is not None:
            kid = await self.store.id_of(guild.id, user.id)
        elif kingdom:
            digits = re.sub(r"\D", "", kingdom)
            if kingdom.startswith("k:") and digits:             # جاية من الاقتراحات (رقم المملكة)
                kid = int(digits)
            elif digits and 15 <= len(digits) <= 20:            # أيدي أو منشن حاكم
                kid = await self.store.id_of(guild.id, int(digits))
            else:                                               # اسم دولة/حاكم مكتوب بإيدك
                hit = [st for st in await self.store.all_states(guild.id)
                       if C.norm(kingdom) in C.norm(st["k"]["name"]) or C.norm(kingdom) in C.norm(self._who(guild, st["k"]["owner_id"])[0])]
                if len(hit) == 1:
                    kid = int(hit[0]["k"]["id"])
                elif len(hit) > 1:
                    return await interaction.response.send_message("أكتر من نتيجة، اختار من الاقتراحات اللي بتظهر وإنت بتكتب.", ephemeral=True)
        else:
            return await interaction.response.send_message("اختار **kingdom** من القايمة أو **user**.", ephemeral=True)
        st = await self.store.load(kid) if kid else None
        if st is None or st["k"]["guild_id"] != guild.id:
            return await interaction.response.send_message("مفيش مملكة بالمواصفات دي في السيرفر ده.", ephemeral=True)
        k = st["k"]
        who, _ = self._who(guild, k["owner_id"])
        await interaction.response.send_message(
            f"⚠️ متأكد إنك عايز تشيل **{k['name']}** من **{who}** (`{k['owner_id']}`)؟\n"
            "الدولة وجيشها ومبانيها هيتمسحوا **نهائيًا**، والدولة هترجع متاحة لأي حد.",
            view=AdminRemoveView(self, interaction.user.id, int(k["id"]), who, k["name"]), ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none())

    @remove_cmd.autocomplete("kingdom")
    async def _remove_ac(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        guild = interaction.guild
        if guild is None or not await self._can_admin(interaction):
            return []
        q = C.norm(current)
        rows = []
        for st in await self.store.all_states(guild.id):
            k = st["k"]
            who, present = self._who(guild, k["owner_id"])
            label = f"{flag_emoji(k.get('code') or '')} {k['name']} — {who}".strip()
            if q and q not in C.norm(label) and q not in str(k["owner_id"]):
                continue
            rows.append((present, label[:100], k["id"]))
        rows.sort(key=lambda r: (r[0], r[1]))       # اللي خرجوا الأول
        return [app_commands.Choice(name=l, value=f"k:{kid}") for _, l, kid in rows[:25]]

    @kingdom.command(name="guide", description="📜 شرح اللعبة")
    async def guide_cmd(self, interaction: discord.Interaction) -> None:
        e = discord.Embed(color=GOLD, title="📜 دليل الممالك")
        e.add_field(name="🏺 البداية", value="`/kingdom found` واختار دولتك (دولة حقيقية بعلمها، ودولة واحدة لكل لاعب في السيرفر) وتبدأ بموارد بسيطة وحماية 24 ساعة. بعدها اكتب **دولتي** (أو `/kingdom my`) لفتح لوحة التحكم.", inline=False)
        e.add_field(name="🏗️ الاقتصاد", value=("المزارع والمخشبة والمحجر والمنجم والسوق بتنتج **حتى وانت أوفلاين** (حد أقصى 48 ساعة، والمخزن بيحدد السعة).\n"
                                              "الشعب بيدفع **ضرايب** ذهب، بس ضريبة عالية = سعادة أقل = إنتاج أقل. المعبد بيزوّد السعادة.\n"
                                              "الشعب والجيش بياكلوا **قمح**: لو القمح خلص بتحصل **مجاعة** وناس بتموت وجنود بتهرب. والجيش ليه **راتب ذهب**."), inline=False)
        e.add_field(name="⚔️ الجيش والحرب", value=("مشاة 🛡️ تغلب فرسان • رماة 🏹 يغلبوا مشاة • فرسان 🐎 يغلبوا رماة (+40%). الحصار 🪓 بيهدّ السور.\n"
                                                   "المدافع معاه **السور** وكل جيشه وميليشيا من الشعب، فالهجوم محتاج تفوّق حقيقي.\n"
                                                   "الغنايم نسبة من مخزون الخصم (من غير الخزنة المحمية) وبحدّ حمل جنودك الناجين، وبتقل لو الخصم أضعف منك بكتير."), inline=False)
        e.add_field(name="🛡️ الحماية", value="مملكة جديدة: 24 ساعة. بعد ما تتنهب: 8 ساعات. الهجوم بيكسر حمايتك. استراحة 15 دقيقة بين هجماتك و3 ساعات لنفس الهدف.", inline=False)
        e.add_field(name="⌨️ اختصارات الكتابة", value=SHORTCUTS_TEXT, inline=False)
        e.add_field(name="🪙 الذهب = محفظتك", value="ذهب مملكتك هو نفسه فلوس محفظتك بالجنيه: بتصرف منها وإنتاج المملكة بيتحط فيها. اللي في المحفظة بيتعرّض للغنايم لو اتهاجمت، واللي في **البنك** محدش يقدر يلمسه (زرار 🏦 في اللوحة).", inline=False)
        e.add_field(name="🛡️ شراء الحماية", value=f"`/kingdom protect` أو اكتب **حماية 2**: كل ساعة بـ {L.fmt_num(PROTECT_COST_PER_HOUR)} جنيه من محفظتك، والوقت بيتراكم (أقصى {PROTECT_MAX_HOURS} ساعة). الهجوم بيكسرها.", inline=False)
        e.add_field(name="🤝 التحالفات", value=f"`/kingdom ally` أو اكتب **تحالف @فلان**: الطرف التاني بيوافق من الخاص. الحليف مينفعش تهاجمه (أقصى {MAX_ALLIES} حلفاء) وأموالكم منفصلة. `/kingdom allies` للقايمة و`/kingdom unally` للفسخ.", inline=False)
        e.add_field(name="🏆 الفوز", value="الهيبة بتزيد بالانتصارات وبتقل بالهزايم. شوف `/kingdom top` للترتيب بالهيبة أو القوة أو الثروة أو الانتصارات أو الموارد.", inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    # ═════════════════════════════ الحرب ═════════════════════════════
    async def run_attack(self, interaction: discord.Interaction, target: discord.Member | discord.User, percent: int, *, via_slash: bool, view: "KView | None" = None) -> None:
        guild = interaction.guild
        assert guild is not None
        me = interaction.user
        if target.bot:
            return await interaction.response.send_message("مفيش ممالك للبوتات 🤖", ephemeral=True)
        rng = random.Random()
        async with self.lock(guild.id):
            a_id, d_id = await self.store.id_of(guild.id, me.id), await self.store.id_of(guild.id, target.id)
            if a_id is None:
                return await interaction.response.send_message("معندكش مملكة لسه 🏜️ `/kingdom found`", ephemeral=True)
            if d_id is None:
                return await interaction.response.send_message(f"{target.display_name} معندوش مملكة.", ephemeral=True)
            if await self.store.are_allies(a_id, d_id):
                return await interaction.response.send_message(f"🤝 **{target.display_name}** حليفك، مينفعش تهاجمه. افسخ التحالف الأول `/kingdom unally`.", ephemeral=True)
            att, dfn = await self.store.load(a_id), await self.store.load(d_id)
            assert att is not None and dfn is not None
            await self._pull(guild.id, att, commit=True)
            await self._pull(guild.id, dfn, commit=True)
            L.settle(att)
            L.settle(dfn)
            why = L.can_attack(att["k"], dfn["k"], await self.store.last_war_vs(a_id, d_id))
            if why:
                await self._push(guild.id, att, strict=False)
                await self._push(guild.id, dfn, strict=False)
                return await interaction.response.send_message("🚫 " + why, ephemeral=True)
            rep = L.apply_war(att, dfn, percent, rng)
            if isinstance(rep, str):
                await self._push(guild.id, att, strict=False)
                await self._push(guild.id, dfn, strict=False)
                return await interaction.response.send_message("🚫 " + rep, ephemeral=True)
            await self._push(guild.id, att, strict=False, kind="kingdom_war")
            await self._push(guild.id, dfn, strict=False, kind="kingdom_war")
            await self.store.add_war(guild.id, a_id, d_id, rep["win"], rep["a_power"], rep["d_power"], rep["loot"])
        await interaction.response.defer()
        ak, dk = att["k"], dfn["k"]
        card = {"win": rep["win"], "a_code": ak.get("code") or "", "d_code": dk.get("code") or "", "a_name": ak["name"], "a_emblem": ak["emblem"], "a_color": ak["color"], "a_power": rep["a_power"], "a_sent": rep["a_sent"], "a_lost": rep["a_lost"],
                "d_name": dk["name"], "d_emblem": dk["emblem"], "d_color": dk["color"], "d_power": rep["d_power"], "d_before": rep["d_before"], "d_lost": rep["d_lost"],
                "loot": rep["loot"], "prestige_a": rep["prestige_a"], "prestige_d": rep["prestige_d"], "seed": a_id + d_id}
        file = None
        try:
            png = await render_limited(render_battle_card, card)
            file = discord.File(io.BytesIO(png), filename="battle.png")
        except Exception:
            log.exception("battle card render failed")
        dm = (f"⚔️ دولتك تعرضت لهجوم! **{me.display_name}** هاجم **{dk['name']}** في **{guild.name}**.\n"
              + ("💥 الهجوم نجح" + (f" وخسرت: {L.cost_str(rep['loot'])}" if rep["loot"] else "") if rep["win"] else "🛡️ صدّيت الهجوم!"))
        await self._dm(target, dm)
        verdict = (f"⚔️ **{ak['name']}** هزمت **{dk['name']}** وكسبت غنايم!" if rep["win"] else f"🛡️ **{dk['name']}** صدّت هجوم **{ak['name']}**!")
        content = f"{verdict}\n{target.mention} مملكتك اتهاجمت بواسطة {me.mention}" + (f"\n💰 الغنايم: {L.cost_str(rep['loot'])}" if rep["loot"] else "")
        kw: dict[str, Any] = {"content": content, "allowed_mentions": discord.AllowedMentions(users=True)}
        if file:
            kw["file"] = file
        try:
            if via_slash:
                await interaction.followup.send(**kw)
            elif isinstance(interaction.channel, discord.abc.Messageable):
                await interaction.channel.send(**kw)
        except discord.HTTPException:
            log.warning("couldn't post battle report")
        if view is not None:
            await view.show(interaction, "home", f"⚔️ {verdict}", already_deferred=True)

    # ═════════════════════════════ صفحات اللوحة ═════════════════════════════
    async def page_payload(self, view: "KView") -> tuple[discord.Embed, list[discord.File]]:
        assert view.owner.guild is not None
        async with self.lock(view.owner.guild.id):
            st = await self.store.load(view.kid)
            if st is None:
                return discord.Embed(color=0xE74C3C, description="المملكة دي اتمسحت."), []
            await self._pull(view.owner.guild.id, st, commit=True)
            events = L.settle(st)
            await self._push(view.owner.guild.id, st, strict=False)
        guild = view.owner.guild
        notes = [n for n in (view.notice, *events) if n]
        page = view.page
        if page == "home":
            file = await self.card_file(guild, st)
            e = discord.Embed(color=GOLD, description="\n".join(notes) or None)
            files: list[discord.File] = []
            if file:
                e.set_image(url="attachment://kingdom.png")
                files.append(file)
            else:
                e.title = f"👑 {st['k']['name']}"
                e.description = (e.description or "") + "\n" + res_line(st["k"])
            e.set_footer(text="اختار مملكة تهاجمها من القايمة، أو استخدم الأزرار للإدارة")
            return e, files
        e = discord.Embed(color=GOLD, description="\n".join(notes) or None)
        e.set_footer(text="الأرقام بتتحدّث لحظيًا • 🔙 رجوع للكارت")
        try:   # كارت صورة للصفحة (لو الرسم فشل بنرجع للنص)
            png = await render_limited(self._PANEL_RENDERERS[page], await self._panel_info(guild, st, page, view.owner.id))
            e.set_image(url="attachment://page.png")
            return e, [discord.File(io.BytesIO(png), filename="page.png")]
        except Exception:
            log.exception("kingdom page card failed (%s)", page)
        if page == "bank":
            title, body = "🏦 بنك المملكة", await self._bank_text(guild.id, view.owner.id)
        else:
            title, body = {"build": self._build_page, "army": self._army_page, "market": self._market_page, "tax": self._tax_page}[page](st)
        e.title, e.description = title, body + (("\n\n" + "\n".join(notes)) if notes else "")
        return e, []

    _PANEL_RENDERERS = {"build": render_build_card, "army": render_army_card, "market": render_market_card, "tax": render_tax_card, "bank": render_bank_card}

    async def _panel_info(self, guild: discord.Guild, st: dict[str, Any], page: str, uid: int) -> dict[str, Any]:
        """بيانات كروت الصفحات (الرسم نفسه في cards/kingdom_panels.py)."""
        k, lv = st["k"], L.levels_of(st)
        info: dict[str, Any] = {"name": k["name"], "code": k.get("code") or "", "color": k["color"], "seed": k["id"],
                                "res": {r: k[r] for r in L.RES}, "rates": L.hourly(st)}
        now = time.time()
        if page == "build":
            rows = []
            for key, spec in L.BUILDINGS.items():
                b = st["buildings"][key]
                maxed = b["level"] >= L.MAX_LEVEL and not b["up_to"]
                cost, secs, gain = {}, 0, 0.0
                if not b["up_to"] and not maxed:
                    t = b["level"] + 1
                    cost = {r: v for r, v in L.build_cost(key, t).items() if v}
                    secs = L.build_seconds(key, t)
                    if spec["makes"]:
                        gain = L.rate_per_hour(key, t) - L.rate_per_hour(key, b["level"])
                rows.append({"key": key, "name": spec["name"], "level": b["level"], "up_to": b["up_to"], "left": int(b["ready_ts"] - now) if b["up_to"] else 0,
                             "maxed": maxed, "cost": cost, "secs": secs, "gain": gain, "makes": spec["makes"]})
            info.update(buildings=rows, busy=sum(1 for b in st["buildings"].values() if b["up_to"]), builders=L.BUILDERS,
                        storage_cap=L.storage_cap(lv["storage"]), pop_cap=L.pop_cap(lv["house"]), army_cap=L.army_cap(lv["barracks"]))
        elif page == "army":
            used = L.army_slots(st["army"])
            units = [{"key": key, "name": s["name"], "n": st["army"][key], "atk": s["atk"], "def": s["def"], "slots": s["slots"],
                      "beats": L.UNITS[s["beats"]]["name"] if s["beats"] else "", "cost": {r: v for r, v in s["cost"].items() if v}}
                     for key, s in L.UNITS.items()]
            info.update(units=units, used=used, cap=L.army_cap(lv["barracks"]), salary=sum(st["army"].values()) * 0.4, food=used * 0.15,
                        wall=L.wall_bonus(lv["wall"]) * 100, power=L.total_power(st))
        elif page == "market":
            ml = lv["market"]
            rows = []
            for r in L.BASE_PRICE:
                m = L.price_mult(r)
                rows.append({"res": r, "name": L.RES_AR[r], "trend": "up" if m > 1.05 else ("down" if m < 0.95 else "flat"),
                             "buy": L.buy_price(r, ml), "sell": L.sell_price(r, ml)})
            info.update(rows=rows, fee_pct=L.market_fee(ml) * 100)
        elif page == "tax":
            hap = L.happiness(k["tax"], lv["temple"])
            info.update(tax=k["tax"], happiness=hap, prod_mult=L.prod_mult(hap), income=k["pop"] * k["tax"] / 100 * 2.5, pop=k["pop"])
        elif page == "bank":
            row = await self.bot.db.get_member(guild.id, uid)
            info.update(wallet_txt=money(row["coins"]), bank_txt=money(row["bank"]), max_txt=money(BANK_MAX_BALANCE),
                        bank_frac=min(1.0, row["bank"] / max(1, BANK_MAX_BALANCE)),
                        lines=[("shield", "اللي في البنك محدش يقدر يلمسه"), ("gold", "رصيد البنك بيجيب فايدة كل يوم"),
                               ("sword", "اللي في المحفظة بيتعرّض للغنايم لو اتهاجمت")])
        return info

    async def _bank_text(self, gid: int, uid: int) -> str:
        row = await self.bot.db.get_member(gid, uid)
        return (f"👛 محفظتك (= ذهب المملكة 🪙): **{money(row['coins'])}**\n🏦 رصيدك في البنك: **{money(row['bank'])}** (الحد الأقصى {money(BANK_MAX_BALANCE)})\n\n"
                "اللي في المحفظة بيتعرّض للغنايم لو اتهاجمت، واللي في البنك محدش يقدر يلمسه وبيجيب فايدة 📈")

    def _build_page(self, st: dict[str, Any]) -> tuple[str, str]:
        lv = L.levels_of(st)
        busy = sum(1 for b in st["buildings"].values() if b["up_to"])
        lines = [res_line(st["k"]), f"👷 العمال: **{busy}/{L.BUILDERS}** مشغولين\n"]
        now = time.time()
        for key, spec in L.BUILDINGS.items():
            b = st["buildings"][key]
            head = f"{spec['emoji']} **{spec['name']}** `Lv {b['level']}`"
            if b["up_to"]:
                lines.append(f"{head} ⏳ بيتطوّر لـ {b['up_to']} (باقي {L.fmt_time(int(b['ready_ts'] - now))})")
            elif b["level"] >= L.MAX_LEVEL:
                lines.append(f"{head} 👑 أقصى مستوى")
            else:
                t = b["level"] + 1
                extra = f" • +{L.rate_per_hour(key, t) - L.rate_per_hour(key, b['level']):.0f}/س" if spec["makes"] else ""
                lines.append(f"{head} ⬆️ {L.cost_str(L.build_cost(key, t))} • ⏱ {L.fmt_time(L.build_seconds(key, t))}{extra}")
        lines.append(f"\n🏛️ سعة المخزن **{L.fmt_num(L.storage_cap(lv['storage']))}** • 🏠 أقصى سكان **{L.fmt_num(L.pop_cap(lv['house']))}** • ⚔️ أقصى جيش **{L.army_cap(lv['barracks'])}** خانة")
        return "🏗️ ورشة البناء", "\n".join(lines)

    def _army_page(self, st: dict[str, Any]) -> tuple[str, str]:
        lv = L.levels_of(st)
        used, cap = L.army_slots(st["army"]), L.army_cap(lv["barracks"])
        lines = [res_line(st["k"]), f"⚔️ الجيش: **{used}/{cap}** خانة  {bar(used / max(1, cap))}",
                 f"💸 راتب الجيش **{sum(st['army'].values()) * 0.4:.0f}** 🪙/ساعة • قمح **{used * 0.15:.0f}**/ساعة\n"]
        for key, s in L.UNITS.items():
            beats = f" • يغلب {L.UNITS[s['beats']]['name']}" if s["beats"] else " • بيهدّ السور"
            lines.append(f"{s['emoji']} **{s['name']}** × **{st['army'][key]}**  (هجوم {s['atk']} • دفاع {s['def']} • {s['slots']} خانة{beats})\n   ┗ التكلفة: {L.cost_str(s['cost'])}")
        lines.append(f"\n🧱 قوة السور: **+{L.wall_bonus(lv['wall']) * 100:.0f}%** دفاع • 💪 قوتك الكلية **{L.fmt_num(L.total_power(st))}**")
        return "⚔️ الثكنة والجيش", "\n".join(lines)

    def _market_page(self, st: dict[str, Any]) -> tuple[str, str]:
        ml = L.levels_of(st)["market"]
        lines = [res_line(st["k"]), f"🏺 عمولة السوق: **{L.market_fee(ml) * 100:.0f}%** (بتقل بتطوير السوق)\n"]
        for r in L.BASE_PRICE:
            m = L.price_mult(r)
            arrow = "📈" if m > 1.05 else ("📉" if m < 0.95 else "➖")
            lines.append(f"{L.RES_EMOJI[r]} **{L.RES_AR[r]}** {arrow} شراء **{L.buy_price(r, ml):.2f}** 🪙 • بيع **{L.sell_price(r, ml):.2f}** 🪙")
        lines.append("\nالأسعار بتتغيّر كل ساعة. اشتري لما يرخص وبيع لما يغلى 💹")
        return "🏺 السوق", "\n".join(lines)

    def _tax_page(self, st: dict[str, Any]) -> tuple[str, str]:
        lv = L.levels_of(st)
        k = st["k"]
        hap = L.happiness(k["tax"], lv["temple"])
        lines = [f"🏛️ الضريبة الحالية: **{k['tax']}%**", f"😊 السعادة **{hap}%** → الإنتاج **×{L.prod_mult(hap):.2f}**",
                 f"💰 دخل الضرايب: **{k['pop'] * k['tax'] / 100 * 2.5:.0f}** 🪙/ساعة ({L.fmt_num(k['pop'])} نسمة)\n",
                 "ضريبة أعلى = ذهب أكتر لكن سعادة وإنتاج أقل. المعبد بيزوّد السعادة (+4 لكل مستوى)."]
        return "🏛️ الضرايب", "\n".join(lines)


# ═════════════════════════════ الواجهات ═════════════════════════════
class KView(discord.ui.View):
    """لوحة التحكم: كارت المملكة + أزرار الصفحات، وكل صفحة فيها قايمة/زراير خاصة بيها."""

    def __init__(self, cog: Kingdoms, owner: discord.Member, kid: int, page: str = "home", notice: str = "") -> None:
        super().__init__(timeout=900)
        self.cog, self.owner, self.kid, self.page, self.notice = cog, owner, kid, page, notice
        self._build()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner.id:
            await interaction.response.send_message("دي لوحة مملكة تانية 👑 افتح مملكتك بـ `/kingdom my`", ephemeral=True)
            return False
        return True

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True  # type: ignore[union-attr]

    # ───── بناء العناصر حسب الصفحة ─────
    def _btn(self, label: str, emoji: str, cb, style: discord.ButtonStyle = discord.ButtonStyle.secondary, row: int = 0) -> None:
        b = discord.ui.Button(label=label, emoji=emoji, style=style, row=row)
        b.callback = cb  # type: ignore[method-assign]
        self.add_item(b)

    def _go(self, page: str):
        async def cb(interaction: discord.Interaction) -> None:
            await self.show(interaction, page)
        return cb

    def _build(self) -> None:
        self.clear_items()
        if self.page == "home":
            gold = discord.ButtonStyle.primary
            self._btn("البناء", "🏗️", self._go("build"), gold)
            self._btn("الجيش", "⚔️", self._go("army"), gold)
            self._btn("السوق", "🏺", self._go("market"), gold)
            self._btn("الضرايب", "🏛️", self._go("tax"), gold)
            self._btn("تحديث", "🔄", self._go("home"))
            self._btn("البنك", "🏦", self._go("bank"), discord.ButtonStyle.success, row=2)
            self._btn("حماية", "🛡️", lambda i: i.response.send_modal(AmountModal(self, "protect", "h", "ساعات الحماية")), discord.ButtonStyle.primary, row=2)
            sel = discord.ui.UserSelect(placeholder="⚔️ اختار حاكم تهاجم مملكته…", min_values=1, max_values=1, row=1)
            sel.callback = lambda i, s=sel: self.cog.run_attack(i, s.values[0], 100, via_slash=False, view=self)  # type: ignore[method-assign]
            self.add_item(sel)
            return
        if self.page == "build":
            sel = discord.ui.Select(placeholder="🏗️ اختار مبنى تطوّره…", options=self._build_options(), row=0)
            sel.callback = lambda i, s=sel: self._do_build(i, s.values[0])  # type: ignore[method-assign]
            self.add_item(sel)
        elif self.page == "army":
            opts = [discord.SelectOption(label=f"درّب {s['name']}", value=k, emoji=s["emoji"], description=L.cost_str(s["cost"]).replace("⛓️", "حديد ").replace("🪙", "ذهب ").replace("🌾", "قمح ").replace("🪵", "خشب ").replace("🪨", "حجر ")[:100])
                    for k, s in L.UNITS.items()]
            sel = discord.ui.Select(placeholder="⚔️ اختار وحدة تدرّبها…", options=opts, row=0)
            sel.callback = lambda i, s=sel: i.response.send_modal(AmountModal(self, "train", s.values[0], f"تدريب {L.UNITS[s.values[0]]['name']}"))  # type: ignore[method-assign]
            self.add_item(sel)
        elif self.page == "market":
            opts = []
            for r in L.BASE_PRICE:
                opts.append(discord.SelectOption(label=f"شراء {L.RES_AR[r]}", value=f"buy:{r}", emoji=L.RES_EMOJI[r]))
                opts.append(discord.SelectOption(label=f"بيع {L.RES_AR[r]}", value=f"sell:{r}", emoji=L.RES_EMOJI[r]))
            sel = discord.ui.Select(placeholder="🏺 اختار عملية تجارة…", options=opts, row=0)
            sel.callback = lambda i, s=sel: i.response.send_modal(AmountModal(self, "trade", s.values[0], ("شراء " if s.values[0].startswith("buy") else "بيع ") + L.RES_AR[s.values[0].split(":")[1]]))  # type: ignore[method-assign]
            self.add_item(sel)
        elif self.page == "tax":
            opts = [discord.SelectOption(label=f"{t}%", value=str(t), description=f"سعادة {L.happiness(t, 0)}% (من غير معبد)") for t in range(0, L.MAX_TAX + 1, 5)]
            sel = discord.ui.Select(placeholder="🏛️ اختار نسبة الضريبة…", options=opts, row=0)
            sel.callback = lambda i, s=sel: self._do_tax(i, int(s.values[0]))  # type: ignore[method-assign]
            self.add_item(sel)
        elif self.page == "bank":
            self._btn("إيداع في البنك", "📥", lambda i: i.response.send_modal(BankModal(self, "dep")), discord.ButtonStyle.success)
            self._btn("سحب من البنك", "📤", lambda i: i.response.send_modal(BankModal(self, "wd")), discord.ButtonStyle.primary)
        self._btn("رجوع", "🔙", self._go("home"), row=1)

    def _build_options(self) -> list[discord.SelectOption]:
        # بنقرأ آخر حالة محفوظة (القايمة بتتجدّد مع كل صفحة)
        st = self._state_cache
        opts = []
        for key, spec in L.BUILDINGS.items():
            b = st["buildings"][key] if st else {"level": 0, "up_to": 0}
            if b["up_to"]:
                desc = f"بيتطوّر لـ {b['up_to']}…"
            elif b["level"] >= L.MAX_LEVEL:
                desc = "أقصى مستوى"
            else:
                desc = f"للمستوى {b['level'] + 1}: " + L.cost_str(L.build_cost(key, b["level"] + 1))
            opts.append(discord.SelectOption(label=f"{spec['name']} (Lv {b['level']})", value=key, emoji=spec["emoji"], description=desc[:100]))
        return opts

    _state_cache: dict[str, Any] | None = None

    # ───── عرض ─────
    async def show(self, interaction: discord.Interaction, page: str | None = None, notice: str = "", *, already_deferred: bool = False) -> None:
        if page:
            self.page = page
        self.notice = notice
        if not already_deferred and not interaction.response.is_done():
            await interaction.response.defer()
        embed, files = await self.cog.page_payload(self)
        self._state_cache = await self.cog.store.load(self.kid)   # بعد ما page_payload يحدّث الحالة، عشان القايمة تبقى حديثة
        self._build()
        try:
            await interaction.edit_original_response(embed=embed, attachments=files, view=self)
        except discord.HTTPException:
            log.warning("kingdom hub edit failed")

    # ───── العمليات ─────
    async def _apply(self, interaction: discord.Interaction, fn, page: str) -> None:
        assert interaction.guild is not None
        (ok, msg), events = await self.cog.mutate(interaction.guild.id, self.kid, fn)
        await self.show(interaction, page, ("" if ok else "❌ ") + msg, already_deferred=interaction.response.is_done())

    async def _do_build(self, interaction: discord.Interaction, key: str) -> None:
        await interaction.response.defer()
        await self._apply(interaction, lambda st: L.try_build(st, key), "build")

    async def _do_tax(self, interaction: discord.Interaction, tax: int) -> None:
        await interaction.response.defer()
        await self._apply(interaction, lambda st: L.try_tax(st, tax), "tax")


class AmountModal(discord.ui.Modal):
    amount = discord.ui.TextInput(label="الكمية", placeholder="مثال: 50", min_length=1, max_length=9)

    def __init__(self, view: KView, kind: str, key: str, title: str) -> None:
        super().__init__(title=title[:45])
        self.hub, self.kind, self.key = view, kind, key

    async def on_submit(self, interaction: discord.Interaction) -> None:
        n = parse_amount(self.amount.value)
        if n is None:
            return await interaction.response.send_message("اكتب رقم صحيح أكبر من صفر.", ephemeral=True)
        await interaction.response.defer()
        if self.kind == "protect":
            await self.hub._apply(interaction, lambda st: protect(st, n), "home")
        elif self.kind == "train":
            await self.hub._apply(interaction, lambda st: L.try_train(st, self.key, n), "army")
        else:
            side, res = self.key.split(":")
            await self.hub._apply(interaction, lambda st: L.try_trade(st, side, res, n), "market")


class BankModal(discord.ui.Modal):
    amount = discord.ui.TextInput(label="المبلغ بالجنيه (أو اكتب: الكل)", placeholder="مثال: 500 أو 1k", min_length=1, max_length=12)

    def __init__(self, view: KView, side: str) -> None:
        super().__init__(title="📥 إيداع في البنك" if side == "dep" else "📤 سحب من البنك")
        self.hub, self.side = view, side

    async def on_submit(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        bank = self.hub.cog.bot.get_cog("Bank")
        if bank is None:
            return await interaction.response.send_message("البنك مش شغال دلوقتي 🏦", ephemeral=True)
        await interaction.response.defer()
        fn = bank.do_deposit if self.side == "dep" else bank.do_withdraw
        res = await fn(interaction.user, interaction.guild.id, self.amount.value.strip())
        try:
            await interaction.followup.send(**bank._kw(res), ephemeral=True)
        except discord.HTTPException:
            log.warning("kingdom bank reply failed")
        await self.hub.show(interaction, "bank", already_deferred=True)


class AllyView(discord.ui.View):
    """طلب التحالف: بيوصل للطرف التاني (خاص أو روم) والزرارين ليه هو بس."""

    def __init__(self, cog: Kingdoms, gid: int, a_id: int, b_id: int, proposer: discord.Member, target: discord.abc.User) -> None:
        super().__init__(timeout=900)
        self.cog, self.gid, self.a_id, self.b_id, self.proposer, self.target = cog, gid, a_id, b_id, proposer, target

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.target.id:
            await interaction.response.send_message("الطلب ده مش ليك 🤝", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="موافقة", emoji="🤝", style=discord.ButtonStyle.success)
    async def _yes(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        ok, msg = await self.cog.confirm_ally(self.gid, self.a_id, self.b_id, self.proposer.id, self.target.id)
        await interaction.response.edit_message(content=msg, view=None)
        if ok:
            await self.cog._dm(self.proposer, f"🤝 تم إنشاء تحالف بينك وبين **{self.target.display_name}**!")

    @discord.ui.button(label="رفض", emoji="✖️", style=discord.ButtonStyle.danger)
    async def _no(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="✖️ رفضت طلب التحالف.", view=None)
        await self.cog._dm(self.proposer, f"✖️ **{self.target.display_name}** رفض طلب التحالف.")


class AbandonView(discord.ui.View):
    def __init__(self, cog: Kingdoms, uid: int, kid: int) -> None:
        super().__init__(timeout=60)
        self.cog, self.uid, self.kid = cog, uid, kid

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.uid

    @discord.ui.button(label="أيوه، احذفها", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def _yes(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        assert interaction.guild is not None
        async with self.cog.lock(interaction.guild.id):
            await self.cog.store.delete(self.kid)
        await interaction.response.edit_message(content="🏜️ سيبت دولتك. تقدر تختار دولة جديدة بـ `/kingdom found`.", view=None)

    @discord.ui.button(label="لأ، ارجع", style=discord.ButtonStyle.secondary)
    async def _no(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="👑 تمام، مملكتك في أمان.", view=None)


class AdminRemoveView(discord.ui.View):
    def __init__(self, cog: Kingdoms, admin_id: int, kid: int, owner_text: str, name: str) -> None:
        super().__init__(timeout=60)
        self.cog, self.admin_id, self.kid, self.owner_text, self.name = cog, admin_id, kid, owner_text, name

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.admin_id

    @discord.ui.button(label="أيوه، شيلها", emoji="🗑️", style=discord.ButtonStyle.danger)
    async def _yes(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        assert interaction.guild is not None
        async with self.cog.lock(interaction.guild.id):
            await self.cog.store.delete(self.kid)
        await interaction.response.edit_message(
            content=f"✅ اتشالت **{self.name}** من **{self.owner_text}**. الدولة رجعت متاحة لأي حد يختارها.",
            view=None, allowed_mentions=discord.AllowedMentions.none())

    @discord.ui.button(label="لأ، ارجع", style=discord.ButtonStyle.secondary)
    async def _no(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="تمام، متشالتش حاجة.", view=None)


class CountrySearchModal(discord.ui.Modal, title="ابحث عن دولتك"):
    q = discord.ui.TextInput(label="اسم الدولة", placeholder="مثال: مصر", required=False, max_length=30)

    def __init__(self, view: "CountryPickView") -> None:
        super().__init__()
        self.pick = view

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.pick.query, self.pick.page = self.q.value.strip(), 0
        await interaction.response.defer()
        await self.pick.load()
        await interaction.edit_original_response(content=self.pick.text(), view=self.pick)


class CountryPickView(discord.ui.View):
    """قايمة اختيار الدولة (بالأعلام) لاختصار «ابدأ»: صفحات + بحث، والدول المحجوزة مبتظهرش."""
    PAGE = 25

    def __init__(self, cog: Kingdoms, uid: int, gid: int) -> None:
        super().__init__(timeout=180)
        self.cog, self.uid, self.gid = cog, uid, gid
        self.query, self.page, self.total, self.pages = "", 0, 0, 1
        self.message: discord.Message | None = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.uid:
            await interaction.response.send_message("القايمة دي لصاحبها بس. اكتب **ابدأ** عشان تفتح قايمتك 🏺", ephemeral=True)
            return False
        return True

    def text(self) -> str:
        head = "🏺 **اختار دولتك** (دولة واحدة لكل لاعب في السيرفر)"
        if not self.total:
            return head + "\n❌ مفيش دولة متاحة بالاسم ده. جرّب بحث تاني."
        q = f" • بحث: «{self.query}»" if self.query else ""
        return f"{head}\nمتاح {self.total} دولة{q} • صفحة {self.page + 1}/{self.pages}"

    async def load(self) -> None:
        taken = await self.cog.store.taken_codes(self.gid)
        items = C.search(self.query, taken, limit=len(C.COUNTRIES))
        self.total, self.pages = len(items), max(1, -(-len(items) // self.PAGE))
        self.page = max(0, min(self.page, self.pages - 1))
        chunk = items[self.page * self.PAGE:(self.page + 1) * self.PAGE]
        self.clear_items()
        if chunk:
            sel = discord.ui.Select(placeholder="اختار دولتك…", row=0,
                                    options=[discord.SelectOption(label=n, value=c, emoji=flag_emoji(c)) for c, n in chunk])
            sel.callback = self._picked
            self.add_item(sel)
        for label, emoji, cb, dis, style in (
            ("السابق", "▶️", self._prev, self.page == 0, discord.ButtonStyle.secondary),
            ("التالي", "◀️", self._next, self.page >= self.pages - 1, discord.ButtonStyle.secondary),
            ("بحث", "🔎", self._search, False, discord.ButtonStyle.primary),
        ):
            b = discord.ui.Button(label=label, emoji=emoji, disabled=dis, style=style, row=1)
            b.callback = cb
            self.add_item(b)
        if self.query:
            b = discord.ui.Button(label="الكل", emoji="↩️", style=discord.ButtonStyle.secondary, row=1)
            b.callback = self._reset
            self.add_item(b)

    async def _redraw(self, interaction: discord.Interaction) -> None:
        await self.load()
        await interaction.response.edit_message(content=self.text(), view=self)

    async def _prev(self, interaction: discord.Interaction) -> None:
        self.page -= 1
        await self._redraw(interaction)

    async def _next(self, interaction: discord.Interaction) -> None:
        self.page += 1
        await self._redraw(interaction)

    async def _reset(self, interaction: discord.Interaction) -> None:
        self.query, self.page = "", 0
        await self._redraw(interaction)

    async def _search(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(CountrySearchModal(self))

    async def _picked(self, interaction: discord.Interaction) -> None:
        assert interaction.guild is not None
        code = interaction.data["values"][0]  # type: ignore[index]
        await interaction.response.defer()
        err, embed, file = await self.cog._create(interaction.guild, interaction.user, code)
        if err:   # مثلًا حد سبقه على نفس الدولة
            await self.load()
            return await interaction.edit_original_response(content=f"{err}\n\n{self.text()}", view=self)
        self.stop()
        await interaction.edit_original_response(content=None, embed=embed, view=None, attachments=[file] if file else [])

    async def on_timeout(self) -> None:
        if self.message is not None:
            try:
                await self.message.edit(content="⌛ القايمة انتهت. اكتب **ابدأ** تاني عشان تفتحها.", view=None)
            except discord.HTTPException:
                pass

"""المتجر: الشراء، الإهداء، الصناديق، الطلبات، إدارة المتجر."""
from __future__ import annotations

import asyncio
import io
import random
import time
from typing import TYPE_CHECKING, Any

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from pharaohs.cards.base import (
    FRAMES,
    FRAME_PRICE_BASE,
    SELLABLE_THEMES,
    THEMES,
    clean_custom_text,
    clean_name,
    get_active_title,
    get_theme,
    render_limited,
)
from pharaohs.cards.shop import (
    SHOP_BANNER_THEME,
    _SHOP_BANNER_CACHE,
    render_shop_banner,
    render_shop_card,
)
from pharaohs.cogs.events import EVENT_HOST_TAX_PCT
from pharaohs.config.core import FOOTER, GIFT_SHORTCUT, SHOP_LOG_CHANNEL_ID
from pharaohs.db.schema import GLOBAL_GID
from pharaohs.logsetup import log
from pharaohs.pil_compat import CARD_AVAILABLE
from pharaohs.shop.config import (
    BOOST_DAYS,
    BOX_ANNOUNCE_LEGENDARY,
    BOX_COMMON_COINS,
    BOX_COMMON_XP,
    BOX_LEGENDARY_BOOST,
    BOX_LEGENDARY_COINS,
    BOX_RARE_BOOST,
    BOX_RARE_COINS,
    BOX_RARE_XP,
    BOX_RARITY,
    BOX_SUSPENSE,
    BOX_SUSPENSE_DELAY,
    BOX_TIER_MULT,
    BOX_TIER_ODDS,
    BOX_TITLES,
    CARD_IMAGE_DEFAULT_OPACITY,
    DEFAULT_SHOP_CUSTOM,
    DEFAULT_SHOP_ITEMS,
    DEFAULT_SHOP_SPECIAL,
    DEFAULT_SHOP_SPECIAL_V2,
    DEFAULT_SHOP_SPECIAL_V3,
    DEFAULT_SHOP_XP,
    DEFAULT_THEME_PRICES,
    DEFAULT_THEME_PRICE_BASE,
    DRAW_MAX_TICKETS,
    EVENT_PASS_MAX,
    FREEZE_MAX,
    OLD_XP_PACK_NAMES,
    SHIELD_DAYS,
    SHIELD_MAX_DAYS,
    SHOP_CODE_PREFIX,
    SHOP_CODE_RE,
    SHOP_COLOR,
    SHOP_GROUPS,
    SHOP_KINDS,
    SHOP_KIND_NAMES,
    SHOP_MAX_ITEMS,
    SHOP_MAX_PRICE,
    SHOP_SEED_DEFAULTS,
    SHOP_SELECT_MAX,
    SHOP_TAX_PERCENT,
    SHOP_TEXT_KINDS,
    VAULT_DAYS,
    VAULT_MAX_DAYS,
    VIP_BOOST,
    VIP_DAYS,
    VIP_TITLE,
    fmt_mult,
    shop_tax,
    with_tax,
)
from pharaohs.shop.helpers import (
    announce_target,
    get_active_boost,
    get_active_shield,
    get_perk,
    set_perk,
    shop_groups,
)
from pharaohs.shop.views import BoxGiftView, GiftConfirm, ShopOrderView, ShopView
from pharaohs.utils.announce import announce
from pharaohs.utils.economy import gift_line, money, send_receipt
from pharaohs.utils.embeds import EMBED_GOLD, make_embed
from pharaohs.utils.helpers import next_week_start

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.cards.base import CardFrame, CardTheme
    from pharaohs.cogs.cosmetics import Cosmetics
    from pharaohs.cogs.journey import Journey
    from pharaohs.cogs.weekly import WeeklyDraw


class Shop(commands.Cog):
    """متجر الفراعنة: اشتري رتب أو XP أو أغراض بالجنيه."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self._locks: dict[tuple[int, int], asyncio.Lock] = {}

    async def cog_load(self) -> None:
        """بنرسم صورة المتجر مرة واحدة أول ما البوت يشتغل (والخطوط اتحمّلت قبل كده) عشان /shop يرد فورًا، وبنجهّز جدول هدايا الصناديق."""
        await self.db.execute(   # هدايا الصناديق الغامضة اللي مستنية المستلم يفتحها
            "CREATE TABLE IF NOT EXISTS box_gifts ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, from_id INTEGER NOT NULL, to_id INTEGER NOT NULL, "
            "item_name TEXT NOT NULL, tier INTEGER NOT NULL DEFAULT 0, purchase_id INTEGER NOT NULL, "
            "channel_id INTEGER, message_id INTEGER, status TEXT NOT NULL DEFAULT 'pending', created_at INTEGER NOT NULL)",
            (),
        )
        if CARD_AVAILABLE and "png" not in _SHOP_BANNER_CACHE:
            try:
                _SHOP_BANNER_CACHE["png"] = await render_limited(render_shop_banner)
            except Exception:
                log.exception("Shop banner pre-render failed (هتترسم أول مرة حد يفتح المتجر)")

    @property
    def journey(self) -> Journey:
        return self.bot.get_cog("Journey")  # type: ignore[return-value]

    # ───── المنتجات الجاهزة (مرة واحدة لكل سيرفر) ─────
    def _default_rows(self) -> list:
        rows = [(k, n, d, with_tax(pr), xp, st, None) for k, n, d, pr, xp, st in DEFAULT_SHOP_XP + DEFAULT_SHOP_ITEMS]
        rows += [(k, n, d, with_tax(pr), days, st, fk) for k, n, d, pr, days, st, fk in DEFAULT_SHOP_CUSTOM]
        rows += [(k, n, d, pr, xp, st, None) for k, n, d, pr, xp, st in DEFAULT_SHOP_SPECIAL + DEFAULT_SHOP_SPECIAL_V2]   # أسعارها نهائية
        for f in FRAMES.values():
            rows.append(("frame", f"{f.emoji} إطار {f.name}", "إطار ملوّن حوالين صورتك في كارت البروفايل", with_tax(FRAME_PRICE_BASE), 0, None, f.key))
        for t in SELLABLE_THEMES:
            base = DEFAULT_THEME_PRICES.get(t.key, DEFAULT_THEME_PRICE_BASE)
            rows.append(("background", f"{t.emoji} خلفية {t.name}", "خلفية جديدة لكارت البروفايل", with_tax(base), 0, None, t.key))
        return rows

    async def add_defaults(self, gid: int) -> int:
        """بيضيف المنتجات الجاهزة الناقصة (اللي اسمها مش موجود) وبيرجّع عددها. بيحترم حد الـ 25 منتج."""
        count = await self.db.fetchone("SELECT COUNT(*) AS c FROM shop_items WHERE guild_id=?", (gid,))
        room = SHOP_MAX_ITEMS - count["c"]  # type: ignore[index]
        added = 0
        for kind, name, desc, price, xp, stock, theme_key in self._default_rows():
            if added >= room:
                break
            added += max(
                await self.db.execute(
                    "INSERT OR IGNORE INTO shop_items (guild_id, name, description, price, kind, xp_amount, stock, theme_key) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (gid, name[:32], desc[:70], price, kind, xp, stock, theme_key),
                ),
                0,
            )
        return added

    async def seed_defaults(self, gid: int) -> None:
        if not SHOP_SEED_DEFAULTS:
            return
        row = await self.db.fetchone("SELECT defaults_seeded FROM shop_settings WHERE guild_id=?", (gid,))
        if row and row["defaults_seeded"]:
            return
        count = await self.db.fetchone("SELECT COUNT(*) AS c FROM shop_items WHERE guild_id=?", (gid,))
        if count["c"] == 0:  # type: ignore[index]   # لو الأدمن ضاف منتجات قبل كده منلمسش متجره
            added = await self.add_defaults(gid)
            log.info("Seeded %d default shop items for guild %s", added, gid)
        await self.db.execute(
            "INSERT INTO shop_settings (guild_id, defaults_seeded) VALUES (?, 1) "
            "ON CONFLICT(guild_id) DO UPDATE SET defaults_seeded=1",
            (gid,),
        )

    async def ensure_codes(self, gid: int) -> None:
        """بيدّي كود لكل منتج ملوش كود (مضاعفات XP: x125 / x150 / x200 / x250، والباقي حرف + رقم زي fr1 ، bg2)."""
        rows = await self.db.fetchall("SELECT id, kind, xp_amount, code FROM shop_items WHERE guild_id=? ORDER BY id", (gid,))
        taken = {r["code"].lower() for r in rows if r["code"]}
        for r in rows:
            if r["code"]:
                continue
            code = f"x{r['xp_amount']}" if r["kind"] == "boost" and r["xp_amount"] else ""
            if not code or code in taken:
                prefix, n = SHOP_CODE_PREFIX.get(r["kind"], "i"), 1
                while f"{prefix}{n}" in taken:
                    n += 1
                code = f"{prefix}{n}"
            taken.add(code)
            await self.db.execute("UPDATE shop_items SET code=? WHERE id=?", (code, r["id"]))

    async def find_by_code(self, gid: int, code: str):
        return await self.db.fetchone("SELECT * FROM shop_items WHERE guild_id=? AND code=? COLLATE NOCASE", (gid, code.strip()))

    async def migrate_xp_packs(self, gid: int) -> None:
        """حزم الـ XP القديمة (اللي بتدّي XP مرة واحدة) بتتحوّل لمضاعفات XP لمدة BOOST_DAYS أيام (بنفس الـ id والترتيب)."""
        for old_name, (_, name, desc, price, pct, _) in zip(OLD_XP_PACK_NAMES, DEFAULT_SHOP_XP):
            try:
                n = await self.db.execute(
                    "UPDATE shop_items SET name=?, description=?, price=?, kind='boost', xp_amount=? "
                    "WHERE guild_id=? AND name=? AND kind='xp'",
                    (name[:32], desc[:70], with_tax(price), pct, gid, old_name),
                )
                if n:
                    log.info("Converted XP pack %r to boost x%s (guild %s)", old_name, fmt_mult(pct), gid)
            except aiosqlite.IntegrityError:
                log.warning("Couldn't convert XP pack %r (name already exists) in guild %s", old_name, gid)

    # ───── 🎲 الصندوق الغامض ─────
    async def _box_pool(self, gid: int, uid: int, rarity: str) -> list[tuple[int, str, Any]]:
        """الجوايز الممكنة للندرة دي للعضو ده: (الوزن, النوع, البيانات). بنفرز اللي معندوش لزمة (مكرر/أضعف من اللي معاه)."""
        pool: list[tuple[int, str, Any]] = []
        cur_boost = await get_active_boost(self.db, gid, uid)
        if rarity == "common":
            pool += [(80, "coins", BOX_COMMON_COINS), (20, "xp", BOX_COMMON_XP)]
        elif rarity == "rare":
            pool += [(55, "coins", BOX_RARE_COINS), (20, "xp", BOX_RARE_XP)]
            if not cur_boost or cur_boost[0] <= BOX_RARE_BOOST:
                pool.append((25, "boost", BOX_RARE_BOOST))
        else:
            if not cur_boost or cur_boost[0] <= BOX_LEGENDARY_BOOST:
                pool.append((30, "boost", BOX_LEGENDARY_BOOST))
            owned_t = {r["theme_key"] for r in await self.db.fetchall(
                "SELECT theme_key FROM member_themes WHERE guild_id=? AND user_id=?", (gid, uid))}
            free_t = [t for t in SELLABLE_THEMES if t.key not in owned_t]
            if free_t:
                pool.append((20, "background", random.choice(free_t)))
            owned_f = {r["frame_key"] for r in await self.db.fetchall(
                "SELECT frame_key FROM member_frames WHERE guild_id=? AND user_id=?", (gid, uid))}
            free_f = [f for f in FRAMES.values() if f.key not in owned_f]
            if free_f:
                pool.append((20, "frame", random.choice(free_f)))
            if not await get_active_title(self.db, gid, uid):   # مبنمسحش لقب العضو اللي دافع فيه
                pool.append((15, "title", random.choice(BOX_TITLES)))
            pool.append((15, "coins", BOX_LEGENDARY_COINS))
        return pool

    async def _apply_box_prize(self, member: discord.Member, kind: str, data: Any) -> tuple[str, str]:
        """بيسلّم الجايزة وبيرجّع (اسم الجايزة, تفاصيل)."""
        gid, uid = member.guild.id, member.id
        if kind == "coins":
            amount = random.randint(*data)
            await self.db.credit(gid, uid, amount, reason="box_prize")
            return f"💰 {money(amount)}", "اتضافت لرصيدك دلوقتي."
        if kind == "xp":
            amount = random.randint(*data)
            await self.journey.add_xp(member, amount, None, weekly=False)
            return f"⭐ {amount:,} XP", "اتضافت لخبرتك."
        if kind == "boost":
            cur = await get_active_boost(self.db, gid, uid)
            start = cur[1] if cur and cur[0] == data else int(time.time())
            until = start + BOOST_DAYS * 86400
            await self.db.execute(
                "INSERT INTO member_boosts (guild_id, user_id, pct, until_ts) VALUES (?,?,?,?) "
                "ON CONFLICT(guild_id, user_id) DO UPDATE SET pct=excluded.pct, until_ts=excluded.until_ts",
                (gid, uid, data, until),
            )
            return f"⚡ مضاعف XP ×{fmt_mult(data)}", f"شغّال {BOOST_DAYS} أيام، بيخلص <t:{until}:R> • شوفه في `/boost`"
        if kind == "background":
            await self.db.execute("INSERT OR IGNORE INTO member_themes (guild_id, user_id, theme_key) VALUES (?,?,?)", (gid, uid, data.key))
            await self.db.execute("UPDATE members SET active_theme=? WHERE guild_id=? AND user_id=?", (data.key, gid, uid))
            return f"🖼️ خلفية {data.emoji} {data.name}", "اتفعّلت على كارتك، جرب `/profile` (وبدّل من `/background`)."
        if kind == "frame":
            await self.db.execute("INSERT OR IGNORE INTO member_frames (guild_id, user_id, frame_key) VALUES (?,?,?)", (gid, uid, data.key))
            await self.db.execute("UPDATE members SET active_frame=? WHERE guild_id=? AND user_id=?", (data.key, gid, uid))
            return f"⭕ إطار {data.emoji} {data.name}", "اتفعّل على كارتك، جرب `/profile` (وبدّل من `/frame`)."
        if kind == "title":
            await self.db.execute(
                "INSERT INTO member_titles (guild_id, user_id, text, until_ts) VALUES (?,?,?,0) "
                "ON CONFLICT(guild_id, user_id) DO UPDATE SET text=excluded.text, until_ts=0",
                (gid, uid, data),
            )
            return f"🏷️ لقب حصري «{data}»", "على كارتك للأبد، وتقدر تغيّره من `/title`."
        raise ValueError(f"نوع جايزة غير معروف: {kind}")

    async def _roll_box(self, gid: int, tgt: discord.Member, tier_raw: int, stage: Any) -> tuple[str, str, str]:
        """بيسحب جايزة الصندوق (مع التشويق لو فيه stage) ويسلّمها للعضو. بيرجّع (الندرة, اسم الجايزة, التفاصيل)."""
        tier = tier_raw if tier_raw in BOX_TIER_ODDS else 0
        odds = BOX_TIER_ODDS[tier]
        rarity = random.choices(list(odds), weights=list(odds.values()))[0]
        pool = await self._box_pool(gid, tgt.id, rarity)
        _, kind, data = random.choices(pool, weights=[w for w, _, _ in pool])[0]
        if kind in ("coins", "xp") and BOX_TIER_MULT[tier] != 1.0:   # الصناديق الأغلى جوايزها أكبر
            data = (int(data[0] * BOX_TIER_MULT[tier]), int(data[1] * BOX_TIER_MULT[tier]))
        if stage is not None:   # التشويق قبل الكشف
            for title, text, color in BOX_SUSPENSE:
                await stage(make_embed(title, text, color))
                await asyncio.sleep(BOX_SUSPENSE_DELAY)
        prize, detail = await self._apply_box_prize(tgt, kind, data)
        return rarity, prize, detail

    async def _send_box_gift(
        self, guild: discord.Guild, member: discord.Member, tgt: discord.Member, item, pid: int
    ) -> tuple[bool, discord.Embed | str]:
        """هدية صندوق غامض: بنبعت للمستلم رسالة فيها زرار «فتح» (في الخاص، ولو مقفول في روم الإعلانات) والجايزة بتتسحب وقت الفتح."""
        gid = guild.id
        tier = item["xp_amount"] if item["xp_amount"] in BOX_TIER_ODDS else 0
        await self.db.execute(
            "INSERT INTO box_gifts (guild_id, from_id, to_id, item_name, tier, purchase_id, created_at) VALUES (?,?,?,?,?,?,?)",
            (gid, member.id, tgt.id, item["name"], tier, pid, int(time.time())),
        )
        embed = make_embed(
            f"🎁 وصلتك هدية: {item['name']}",
            f"{member.mention} هدّاك صندوق غامض! 🎲\nاضغط **فتح الهدية** عشان تكتشف إيه جواه 👀",
            SHOP_COLOR,
            thumbnail=member.display_avatar.url,
            fields=[
                ("👤 المُهدي", f"{member.mention}\n`{member.name}`", True),
                ("🎁 الهدية", f"**{item['name']}**", True),
                ("🏠 السيرفر", guild.name, True),
            ],
        )
        view = BoxGiftView(self)
        msg: discord.Message | None = None
        try:
            msg = await tgt.send(embed=embed, view=view)
        except discord.HTTPException:   # الخاص مقفول: نبعتها في روم الإعلانات ومعاها منشن
            ch = announce_target(guild)
            if ch is not None:
                try:
                    msg = await ch.send(content=tgt.mention, embed=embed, view=view, allowed_mentions=discord.AllowedMentions(users=[tgt]))
                except discord.HTTPException:
                    msg = None
        if msg is None:   # مقدرناش نوصّلها: نرجّع العملات والمخزون
            await self.db.credit(gid, member.id, item["price"], reason="shop_refund", note=item["name"])
            await self._restock(item["id"])
            await self.db.execute("DELETE FROM shop_purchases WHERE id=?", (pid,))
            await self.db.execute("DELETE FROM box_gifts WHERE purchase_id=?", (pid,))
            return self._fail("مقدرتش أوصّل الهدية للعضو (الخاص مقفول ومفيش روم إعلانات متحدد)، ورجّعتلك عملاتك.")
        await self.db.execute(
            "UPDATE box_gifts SET channel_id=?, message_id=? WHERE purchase_id=?", (msg.channel.id, msg.id, pid)
        )
        return True, gift_line(member, tgt, item["name"])

    async def open_box_gift(self, interaction: discord.Interaction) -> None:
        """زرار «فتح الهدية»: للمستلم بس، ومرة واحدة، والجايزة بتتسحب هنا بنفس منطق الصندوق العادي (مع التشويق)."""
        async def say(text: str) -> None:
            await interaction.response.send_message(text, ephemeral=True)

        mid = interaction.message.id if interaction.message else 0
        g = await self.db.fetchone("SELECT * FROM box_gifts WHERE message_id=?", (mid,))
        if g is None:
            return await say("الهدية دي مش متسجّلة عندي 🤔")
        if interaction.user.id != g["to_id"]:
            return await say("الهدية دي مش ليك 😉")
        if g["status"] != "pending":
            return await say("الهدية دي اتفتحت قبل كده 🎁")
        guild = self.bot.get_guild(g["guild_id"])
        tgt: discord.Member | None = None
        if guild is not None:
            tgt = guild.get_member(g["to_id"])
            if tgt is None:
                try:
                    tgt = await guild.fetch_member(g["to_id"])
                except discord.HTTPException:
                    tgt = None
        if guild is None or tgt is None:
            return await say("لازم تكون جوه السيرفر اللي اتهدتلك منه عشان تفتح الهدية.")
        if await self.db.execute("UPDATE box_gifts SET status='opening' WHERE id=? AND status='pending'", (g["id"],)) == 0:
            return await say("الهدية دي بتتفتح دلوقتي أو اتفتحت قبل كده 🎁")

        await interaction.response.defer()
        original = interaction.message.embeds[0] if interaction.message and interaction.message.embeds else None

        async def stage(frame: discord.Embed) -> None:   # تشويق الصندوق على نفس الرسالة
            try:
                await interaction.edit_original_response(embed=frame, view=None)
            except discord.HTTPException:
                pass

        try:
            rarity, prize, detail = await self._roll_box(guild.id, tgt, g["tier"], stage)
        except Exception:
            log.exception("Gifted mystery box failed to open")
            await self.db.execute("UPDATE box_gifts SET status='pending' WHERE id=?", (g["id"],))
            try:
                await interaction.edit_original_response(embed=original, view=BoxGiftView(self))
                await interaction.followup.send("حصلت مشكلة وإحنا بنفتح الصندوق، جرّب تاني بعد شوية.", ephemeral=True)
            except discord.HTTPException:
                pass
            return
        await self.db.execute("UPDATE box_gifts SET status='opened' WHERE id=?", (g["id"],))

        name, emoji, color, line = BOX_RARITY[rarity]
        giver = f"<@{g['from_id']}>"
        embed = make_embed(
            f"🎲 الصندوق اتفتح! {emoji} {name}",
            f"{line}\n\n🎁 **جايزتك:** {prize}\n{detail}\n-# هدية من {giver}",
            color,
            fields=[("🏷️ الندرة", f"{emoji} {name}", True), ("👤 المُهدي", giver, True)],
        )
        try:
            await interaction.edit_original_response(embed=embed, view=None)
        except discord.HTTPException:
            pass
        if rarity == "legendary" and BOX_ANNOUNCE_LEGENDARY:
            giver_m = guild.get_member(g["from_id"])
            await announce(
                guild,
                make_embed("🌟 صندوق أسطوري!", f"{tgt.mention} طلعله **{prize}** من صندوق غامض اتهدى له من {giver} 🔥", BOX_RARITY["legendary"][2]),
                users=[tgt] + ([giver_m] if giver_m else []),
            )

    async def _open_box(
        self, guild: discord.Guild, member: discord.Member, item, pid: int, stage: Any,
        gift_to: discord.Member | None = None,
    ) -> tuple[bool, discord.Embed | str]:
        gid, price = guild.id, item["price"]
        tgt = gift_to or member   # الجايزة بتروح للمستلم، والعملات بتتخصم من المشتري
        if gift_to is not None:   # الهدية مبتتفتحش لوحدها: المستلم بيضغط «فتح»
            return await self._send_box_gift(guild, member, gift_to, item, pid)
        try:
            rarity, prize, detail = await self._roll_box(gid, tgt, item["xp_amount"], stage)
        except Exception:
            log.exception("Mystery box failed, refunding")
            await self.db.credit(gid, member.id, price, reason="shop_refund", note=item["name"])
            await self._restock(item["id"])
            await self.db.execute("DELETE FROM shop_purchases WHERE id=?", (pid,))
            return self._fail("حصلت مشكلة وإحنا بنفتح الصندوق، ورجّعتلك عملاتك.")

        name, emoji, color, line = BOX_RARITY[rarity]
        row = await self.db.get_member(gid, member.id)
        embed = make_embed(
            f"🎲 الصندوق اتفتح! {emoji} {name}",
            f"{line}\n\n🎁 **جايزتك:** {prize}\n{detail}",
            color,
            fields=[
                ("🏷️ الندرة", f"{emoji} {name}", True),
                ("👛 رصيدك", money(row["coins"]), True),
            ],
        )
        if rarity == "legendary" and BOX_ANNOUNCE_LEGENDARY:
            await announce(
                guild,
                make_embed("🌟 صندوق أسطوري!", f"{member.mention} فتح صندوق غامض وطلعله **{prize}** 🔥", BOX_RARITY["legendary"][2]),
                users=[member],
            )
        return True, embed

    async def ensure_special(self, gid: int) -> None:
        """بيضيف درع التقصير والصندوق الغامض وتذكرة السحب للمتاجر القديمة (مرة واحدة لكل سيرفر)."""
        flag = f"special_v1:{gid}"
        if await self.db.fetchone("SELECT 1 FROM meta_flags WHERE name=?", (flag,)):
            return
        count = await self.db.fetchone("SELECT COUNT(*) AS c FROM shop_items WHERE guild_id=?", (gid,))
        room = SHOP_MAX_ITEMS - count["c"]  # type: ignore[index]
        if room < len(DEFAULT_SHOP_SPECIAL):
            log.warning("Shop of guild %s is nearly full: skipping special products (free some slots, then /shopadmin defaults)", gid)
            return
        for kind, name, desc, price, xp, stock in DEFAULT_SHOP_SPECIAL:
            await self.db.execute(
                "INSERT OR IGNORE INTO shop_items (guild_id, name, description, price, kind, xp_amount, stock) VALUES (?,?,?,?,?,?,?)",
                (gid, name[:32], desc[:70], price, kind, xp, stock),
            )
        await self.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES (?)", (flag,))

    async def migrate_custom_nick(self, gid: int) -> None:
        """منتج "لقب مخصص أسبوع" القديم (كان بيتنفّذ يدوي من الإدارة) بقى تلقائي: العضو بيختار اسمه والبوت بيغيّره ويرجّعه."""
        await self.db.execute(
            "UPDATE shop_items SET kind='nick', xp_amount=7, stock=NULL, description=? "
            "WHERE guild_id=? AND name=? AND kind='item'",
            ("اختار اسمك والبوت يغيّره في السيرفر لأسبوع وبيرجع لوحده", gid, "🏷️ لقب مخصص أسبوع"),
        )

    async def migrate_cardimg_desc(self, gid: int) -> None:
        await self.db.execute(
            "UPDATE shop_items SET description=? WHERE guild_id=? AND kind='cardimg' AND description=?",
            ("ارفع صورتك أو GIF متحرك وتظهر على كارتك (/cardimage)", gid,
             "ارفع صورتك وتظهر شفافة على كارت البروفايل والمستوى (/cardimage)"),
        )

    async def notify_nick(
        self, guild: discord.Guild, member: discord.Member, tgt: discord.Member, pid: int,
        new_nick: str, original: str | None, until_ts: int, price: int,
    ) -> None:
        """إشعار في روم طلبات الإدارة إن الاسم اتعدّل تلقائي (من غير ما حد من الإدارة يعمل حاجة)."""
        ch = await self.orders_channel(guild)
        if ch is None:
            return
        embed = make_embed("✏️ تعديل اسم تلقائي", f"طلب رقم **#{pid}** اتنفّذ تلقائي من البوت ✅", 0x2ECC71)
        embed.add_field(name="العضو", value=f"{member.mention} (`{member.id}`)", inline=True)
        if tgt.id != member.id:
            embed.add_field(name="🎁 هدية إلى", value=f"{tgt.mention} (`{tgt.id}`)", inline=True)
        embed.add_field(name="الاسم قبل", value=original or tgt.global_name or tgt.name, inline=True)
        embed.add_field(name="الاسم الجديد", value=new_nick, inline=True)
        embed.add_field(name="السعر المدفوع", value=money(price), inline=True)
        embed.add_field(name="الحالة", value=f"✅ اتغيّر تلقائي • هيرجع لوحده <t:{until_ts}:R>", inline=False)
        try:
            await ch.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Could not post nick notice")

    async def ensure_special_v3(self, gid: int) -> None:
        """منتجات الأساطير (صناديق مميزة، جليد، خزنة، إعلان، تصريح فعالية، VIP) لكل المتاجر (مرة واحدة لكل سيرفر)."""
        flag = f"special_v3:{gid}"
        if await self.db.fetchone("SELECT 1 FROM meta_flags WHERE name=?", (flag,)):
            return
        count = await self.db.fetchone("SELECT COUNT(*) AS c FROM shop_items WHERE guild_id=?", (gid,))
        if SHOP_MAX_ITEMS - count["c"] < len(DEFAULT_SHOP_SPECIAL_V3):  # type: ignore[index]
            log.warning("Shop of guild %s is full: free slots to get the legendary products", gid)
            return
        for kind, name, desc, price, xp, stock in DEFAULT_SHOP_SPECIAL_V3:
            await self.db.execute(
                "INSERT OR IGNORE INTO shop_items (guild_id, name, description, price, kind, xp_amount, stock) VALUES (?,?,?,?,?,?,?)",
                (gid, name[:32], desc[:70], price, kind, xp, stock),
            )
        await self.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES (?)", (flag,))

    async def _grant_vip(self, gid: int, tgt: discord.Member) -> int:
        """تصريح VIP: مضاعف XP + جليد ×2 + خزنة + لقب. بيرجّع وقت الانتهاء."""
        now_ts = int(time.time())
        cur = await get_perk(self.db, gid, tgt.id, "vip")
        until = (cur[0] if cur else now_ts) + VIP_DAYS * 86400
        await set_perk(self.db, gid, tgt.id, "vip", until, 0)
        await self.db.execute(
            "INSERT INTO member_boosts (guild_id, user_id, pct, until_ts) VALUES (?,?,?,?) "
            "ON CONFLICT(guild_id, user_id) DO UPDATE SET pct=excluded.pct, until_ts=excluded.until_ts",
            (gid, tgt.id, VIP_BOOST, until),
        )
        fz = await get_perk(self.db, gid, tgt.id, "freeze")
        await set_perk(self.db, gid, tgt.id, "freeze", 0, min(FREEZE_MAX, (fz[1] if fz else 0) + 2))
        vl = await get_perk(self.db, gid, tgt.id, "vault")
        await set_perk(self.db, gid, tgt.id, "vault", (vl[0] if vl else now_ts) + VIP_DAYS * 86400, 0)
        if not await get_active_title(self.db, gid, tgt.id):
            await self.db.execute(
                "INSERT INTO member_titles (guild_id, user_id, text, until_ts) VALUES (?,?,?,?) "
                "ON CONFLICT(guild_id, user_id) DO UPDATE SET text=excluded.text, until_ts=excluded.until_ts",
                (gid, tgt.id, VIP_TITLE, until),
            )
        return until

    async def ensure_special_v2(self, gid: int) -> None:
        """صورة الكارت الشفافة للمتاجر اللي اتفتحت قبل كده (مرة واحدة لكل سيرفر)."""
        flag = f"special_v2:{gid}"
        if await self.db.fetchone("SELECT 1 FROM meta_flags WHERE name=?", (flag,)):
            return
        count = await self.db.fetchone("SELECT COUNT(*) AS c FROM shop_items WHERE guild_id=?", (gid,))
        if SHOP_MAX_ITEMS - count["c"] < len(DEFAULT_SHOP_SPECIAL_V2):  # type: ignore[index]
            log.warning("Shop of guild %s is full: free a slot to get the card-image product", gid)
            return
        for kind, name, desc, price, xp, stock in DEFAULT_SHOP_SPECIAL_V2:
            await self.db.execute(
                "INSERT OR IGNORE INTO shop_items (guild_id, name, description, price, kind, xp_amount, stock) VALUES (?,?,?,?,?,?,?)",
                (gid, name[:32], desc[:70], price, kind, xp, stock),
            )
        await self.db.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES (?)", (flag,))

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        for guild in self.bot.guilds:
            try:
                await self.seed_defaults(guild.id)
                await self.migrate_xp_packs(guild.id)
                await self.ensure_special(guild.id)
                await self.ensure_special_v2(guild.id)
                await self.ensure_special_v3(guild.id)
                await self.migrate_custom_nick(guild.id)
                await self.migrate_cardimg_desc(guild.id)
                await self.ensure_codes(guild.id)
            except Exception:
                log.exception("Seeding shop failed for guild %s", guild.id)

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild) -> None:
        try:
            await self.seed_defaults(guild.id)
            await self.migrate_xp_packs(guild.id)
            await self.ensure_special(guild.id)
            await self.ensure_special_v2(guild.id)
            await self.ensure_special_v3(guild.id)
            await self.migrate_custom_nick(guild.id)
            await self.migrate_cardimg_desc(guild.id)
            await self.ensure_codes(guild.id)
        except Exception:
            log.exception("Seeding shop failed for guild %s", guild.id)

    @app_commands.command(name="perks", description="مميزاتك الشغّالة: VIP والجليد والخزنة وتصاريح الفعاليات")
    @app_commands.guild_only()
    async def perks(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        gid, uid = interaction.guild.id, interaction.user.id
        vip = await get_perk(self.db, gid, uid, "vip")
        fz = await get_perk(self.db, gid, uid, "freeze")
        vl = await get_perk(self.db, gid, uid, "vault")
        ep = await get_perk(self.db, gid, uid, "evpass")
        bs = await get_active_boost(self.db, gid, uid)
        lines = [
            f"👑 **VIP:** " + (f"شغّال لحد <t:{vip[0]}:R>" if vip else "مش مفعّل"),
            f"🧊 **جليد الاستمرارية:** {fz[1] if fz else 0}/{FREEZE_MAX}",
            f"🔒 **الخزنة المحصّنة:** " + (f"شغّالة لحد <t:{vl[0]}:R>" if vl else "مش مفعّلة"),
            f"🎉 **تصاريح الفعاليات:** {ep[1] if ep else 0}/{EVENT_PASS_MAX}",
            f"⚡ **مضاعف XP:** " + (f"×{fmt_mult(bs[0])} لحد <t:{bs[1]}:R>" if bs else "مفيش"),
        ]
        await interaction.response.send_message(
            embed=make_embed("✨ مميزاتك", "\n".join(lines), SHOP_COLOR, footer="كلهم من /shop"), ephemeral=True
        )

    @app_commands.command(name="boost", description="شوف مضاعف الـ XP الشغّال عندك ومدته")
    @app_commands.guild_only()
    async def boost(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        b = await get_active_boost(self.db, interaction.guild.id, interaction.user.id)
        if b:
            embed = make_embed(
                "⚡ مضاعف XP شغّال",
                f"مضاعفك الحالي **×{fmt_mult(b[0])}** على كل XP بتكسبه من الشات والمهام.\n"
                f"بيخلص <t:{b[1]}:R> (<t:{b[1]}:f>)",
                SHOP_COLOR,
            )
        else:
            embed = make_embed(
                "⚡ مفيش مضاعف شغّال",
                f"اشتري مضاعف XP من `/shop` (×1.25 لحد ×2.5) ويشتغل {BOOST_DAYS} أيام على كل XP بتكسبه من الشات والمهام.",
                SHOP_COLOR,
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ───── مساعدات ─────
    async def get_item(self, gid: int, item_id: int):
        return await self.db.fetchone("SELECT * FROM shop_items WHERE guild_id=? AND id=?", (gid, item_id))

    async def find_item(self, gid: int, text: str):
        text = text.strip()
        row = await self.db.fetchone("SELECT * FROM shop_items WHERE guild_id=? AND name=?", (gid, text))
        if row is None:
            row = await self.find_by_code(gid, text)
        if row is None and text.isdigit():
            row = await self.get_item(gid, int(text))
        return row

    async def list_items(self, gid: int) -> list:
        return await self.db.fetchall("SELECT * FROM shop_items WHERE guild_id=? ORDER BY price, id", (gid,))

    @staticmethod
    def _fail(text: str) -> tuple[bool, discord.Embed]:
        return False, make_embed("❌ مقدرتش أكمل الشراء", text, 0xE74C3C)

    async def _restock(self, item_id: int) -> None:
        await self.db.execute("UPDATE shop_items SET stock = stock + 1 WHERE id=? AND stock IS NOT NULL", (item_id,))

    # ───── تأكيد الإهداء ─────
    def gift_precheck(
        self, member: discord.Member, tgt: discord.Member, item, extra: str | None
    ) -> discord.Embed | None:
        """أخطاء واضحة من الأول (من غير ما نسأل عن تأكيد). None = تمام نكمل للتأكيد."""
        if tgt.bot:
            return self._fail("مينفعش تهدي منتج لبوت 🤖")[1]
        if tgt.id == member.id:
            return self._fail("عايز تشتري لنفسك؟ استخدم `/shop` أو `/buy` 😉")[1]
        if item["kind"] in SHOP_TEXT_KINDS and not (extra or "").strip():
            code_hint = f" {item['code']}" if item["code"] else ""
            return self._fail(
                "المنتج ده محتاج نص تكتبه للعضو اللي هتهديه 📝\n"
                f"• بالشات: `{GIFT_SHORTCUT} @العضو{code_hint} النص`\n"
                "• أو بأمر `/buy` وتكتب النص في خانة `text`"
            )[1]
        return None

    async def gift_confirm_embed(
        self, guild: discord.Guild, member: discord.Member, tgt: discord.Member, item, extra: str | None
    ) -> discord.Embed:
        balance = (await self.db.get_member(guild.id, member.id))["coins"]
        price = item["price"]
        after = balance - price
        fields: list[tuple[str, str, bool]] = [
            ("🎁 المنتج", f"**{item['name']}**", True),
            ("👤 المُهدى إليه", f"{tgt.mention}\n`{tgt.name}`", True),
            ("💰 السعر", money(price), True),
        ]
        if item["kind"] in SHOP_TEXT_KINDS and (extra or "").strip():
            fields.append(("📝 النص", f"«{discord.utils.escape_mentions(extra.strip())[:200]}»", False))
        fields += [
            ("👛 رصيدك", money(balance), True),
            ("🧾 بعد الإهداء", money(after) if after >= 0 else f"❌ ناقصك {money(-after)}", True),
        ]
        return make_embed(
            "🎁 تأكيد الإهداء",
            f"هل تريد إهداء **{item['name']}** إلى {tgt.mention}؟\n"
            "-# لن يُخصم أي مبلغ إلا بعد الضغط على «تأكيد الإهداء»، وبعد التنفيذ لا يمكن التراجع.",
            SHOP_COLOR,
            thumbnail=tgt.display_avatar.url,
            fields=fields,
        )

    # ───── الشراء (ذري ومعاه استرجاع لو حصل خطأ) ─────
    async def purchase(
        self, guild: discord.Guild, member: discord.Member, item_id: int, extra: str | None = None,
        recipient: discord.Member | None = None, stage: Any = None,
    ) -> tuple[bool, discord.Embed | str]:
        lock = self._locks.setdefault((guild.id, member.id), asyncio.Lock())
        async with lock:
            return await self._purchase(guild, member, item_id, extra, recipient, stage)

    async def _purchase(
        self, guild: discord.Guild, member: discord.Member, item_id: int, extra: str | None = None,
        recipient: discord.Member | None = None, stage: Any = None,
    ) -> tuple[bool, discord.Embed | str]:
        gid = guild.id
        item = await self.get_item(gid, item_id)
        if item is None:
            return self._fail("المنتج ده مبقاش موجود في المتجر.")
        price, kind = item["price"], item["kind"]
        gift = recipient is not None
        tgt = recipient or member          # اللي هيستلم المنتج (المشتري نفسه لو مش هدية)
        who = "عنده" if gift else "عندك"
        if gift:
            if tgt.bot:
                return self._fail("مينفعش تهدي منتج لبوت 🤖")
            if tgt.id == member.id:
                return self._fail("عايز تشتري لنفسك؟ استخدم `/shop` أو `/buy` 😉")
            if kind == "ad":
                return self._fail("الإعلان الملكي مينفعش يتهدى 📣 اشتريه بنفسك.")
            if kind in SHOP_TEXT_KINDS and not (extra or "").strip():
                code_hint = f" {item['code']}" if item["code"] else ""
                return self._fail(
                    "المنتج ده محتاج نص تكتبه للعضو اللي هتهديه 📝\n"
                    f"• بالشات: `{GIFT_SHORTCUT} @العضو{code_hint} النص`\n"
                    "• أو بأمر `/buy` وتكتب النص في خانة `text`"
                )

        role: discord.Role | None = None
        if kind == "role":
            role = guild.get_role(item["role_id"] or 0)
            if role is None:
                return self._fail("الرتبة دي اتمسحت من السيرفر، بلّغ الإدارة.")
            if role in tgt.roles:
                return self._fail(f"{who} الرتبة دي بالفعل 😉")
            me = guild.me
            if not me.guild_permissions.manage_roles or role >= me.top_role or role.managed:
                return self._fail("معنديش صلاحية أديك الرتبة دي. بلّغ الإدارة ترفع رتبة البوت فوقها.")

        theme: CardTheme | None = None
        if kind == "background":
            theme = THEMES.get(item["theme_key"] or "")
            if theme is None or theme.key == "default":
                return self._fail("الخلفية دي مش متاحة دلوقتي، بلّغ الإدارة.")
            owned_theme = await self.db.fetchone(
                "SELECT 1 FROM member_themes WHERE guild_id=? AND user_id=? AND theme_key=?",
                (gid, tgt.id, theme.key),
            )
            if owned_theme:
                return self._fail(f"{who} الخلفية دي بالفعل 😉" + ("" if gift else " غيّرها من `/background`."))

        custom_text = ""
        if kind in SHOP_TEXT_KINDS:   # لقب/اسم: نتحقق من النص قبل ما نخصم أي حاجة
            custom_text, err = clean_custom_text(extra or "", SHOP_TEXT_KINDS[kind][2])
            if err:
                return self._fail(err)
        if kind == "title":
            cur = await self.db.fetchone(
                "SELECT text, until_ts FROM member_titles WHERE guild_id=? AND user_id=?", (gid, tgt.id)
            )
            if cur and cur["text"] and cur["until_ts"] == 0 and item["xp_amount"] > 0:
                return self._fail(f"{who} لقب دايم بالفعل 😉" + ("" if gift else " غيّره من `/title`."))
        nick_days = item["xp_amount"] or 7
        if kind == "nick":
            me = guild.me
            if not me.guild_permissions.manage_nicknames or tgt.id == guild.owner_id or tgt.top_role >= me.top_role:
                return self._fail(
                    ("معنديش صلاحية أغيّر اسم العضو ده" if gift else "معنديش صلاحية أغيّر اسمك")
                    + " (الرتبة أعلى مني أو ناقصني صلاحية تغيير الأسماء). بلّغ الإدارة."
                )
        frame: CardFrame | None = None
        if kind == "frame":
            frame = FRAMES.get(item["theme_key"] or "")
            if frame is None:
                return self._fail("الإطار ده مش متاح دلوقتي، بلّغ الإدارة.")
            if await self.db.fetchone(
                "SELECT 1 FROM member_frames WHERE guild_id=? AND user_id=? AND frame_key=?", (gid, tgt.id, frame.key)
            ):
                return self._fail(f"{who} الإطار ده بالفعل 😉" + ("" if gift else " غيّره من `/frame`."))

        boost_pct = 0
        if kind == "boost":
            boost_pct = item["xp_amount"]
            if boost_pct <= 100:
                return self._fail("المضاعف ده مش متاح دلوقتي، بلّغ الإدارة.")
            cur_boost = await get_active_boost(self.db, gid, tgt.id)
            if cur_boost and cur_boost[0] > boost_pct:
                return self._fail(
                    f"{who} مضاعف **×{fmt_mult(cur_boost[0])}** شغّال وأقوى من ده، وبيخلص <t:{cur_boost[1]}:R>.\n"
                    "استنى لما يخلص أو اختار مضاعف أعلى منه 😉"
                )

        if kind == "shield":
            cur_sh = await get_active_shield(self.db, gid, tgt.id)
            if cur_sh and cur_sh - int(time.time()) > (SHIELD_MAX_DAYS - SHIELD_DAYS) * 86400:
                return self._fail(f"{who} درع شغّال بيخلص <t:{cur_sh}:R> وأقصى مدة متراكمة {SHIELD_MAX_DAYS} يوم. جدّده بعدين 😉")
        if kind == "cardimg":
            if CARD_AVAILABLE is False:
                return self._fail("ميزة الصور مش شغّالة دلوقتي (مكتبة Pillow ناقصة)، بلّغ الإدارة.")
            if await self.db.fetchone("SELECT 1 FROM member_card_images WHERE guild_id=? AND user_id=?", (GLOBAL_GID, tgt.id)):
                return self._fail(f"{who} الميزة دي بالفعل 😉" + ("" if gift else " ارفع أو غيّر صورتك من `/cardimage`."))
        draw: "WeeklyDraw | None" = None
        if kind == "ticket":
            draw = self.bot.get_cog("WeeklyDraw")  # type: ignore[assignment]
            if draw is None:
                return self._fail("السحب الأسبوعي مش شغّال دلوقتي، بلّغ الإدارة.")
            have = await draw.tickets_of(gid, tgt.id)
            if have >= DRAW_MAX_TICKETS:
                return self._fail(
                    ("العضو ده وصل" if gift else "وصلت")
                    + f" للحد الأقصى **{DRAW_MAX_TICKETS}** تذاكر السحب ده. استنى السحب الجاي 🎰 (تفاصيل في `/draw`)"
                )

        perk_count = 0
        perk_until = 0
        nick_original: str | None = None
        if kind == "freeze":
            fz = await get_perk(self.db, gid, tgt.id, "freeze")
            if fz and fz[1] >= FREEZE_MAX:
                return self._fail(f"{who} الحد الأقصى من الجليد (**{FREEZE_MAX}**) بالفعل 🧊")
        elif kind == "vault":
            vl = await get_perk(self.db, gid, tgt.id, "vault")
            if vl and vl[0] - int(time.time()) > (VAULT_MAX_DAYS - VAULT_DAYS) * 86400:
                return self._fail(f"{who} خزنة شغّالة بتخلص <t:{vl[0]}:R> وأقصى مدة متراكمة {VAULT_MAX_DAYS} يوم 🔒")
        elif kind == "evpass":
            ep = await get_perk(self.db, gid, tgt.id, "evpass")
            if ep and ep[1] >= EVENT_PASS_MAX:
                return self._fail(f"{who} الحد الأقصى من تصاريح الفعاليات (**{EVENT_PASS_MAX}**) بالفعل 🎉")
        elif kind == "vip":
            vp = await get_perk(self.db, gid, tgt.id, "vip")
            if vp and vp[0] - int(time.time()) > VIP_DAYS * 86400:
                return self._fail(f"{who} تصريح VIP شغّال بيخلص <t:{vp[0]}:R>. جدّده بعدين 👑")
            cb = await get_active_boost(self.db, gid, tgt.id)
            if cb and cb[0] > VIP_BOOST:
                return self._fail(f"{who} مضاعف **×{fmt_mult(cb[0])}** شغّال وأقوى من مضاعف الـ VIP، استنى لما يخلص 😉")
        elif kind == "ad":
            if announce_target(guild) is None:
                return self._fail("مفيش روم إعلانات متحدد للسيرفر. بلّغ الإدارة.")

        orders_ch: discord.TextChannel | None = None
        if kind == "item":  # لازم يكون فيه روم طلبات شغال قبل ما نخصم أي حاجة
            orders_ch = await self.orders_channel(guild)
            if orders_ch is None:
                return self._fail("المتجر لسه مش مربوط بروم الإداريين. بلّغ الإدارة (`/shopadmin setroom`).")

        await self.db.get_member(gid, member.id)
        if gift:
            await self.db.get_member(gid, tgt.id)

        if item["stock"] is not None:  # حجز قطعة من المخزون
            reserved = await self.db.execute(
                "UPDATE shop_items SET stock = stock - 1 WHERE id=? AND stock > 0", (item_id,)
            )
            if reserved == 0:
                return self._fail("المنتج ده نفد من المخزون 😢")

        if not await self.db.debit(gid, member.id, price, reason="shop_buy", note=item["name"]):
            await self._restock(item_id)
            row = await self.db.get_member(gid, member.id)
            return self._fail(f"رصيدك مش كفاية.\nالسعر: **{money(price)}**\nرصيدك: **{money(row['coins'])}**")

        assert self.db.conn
        cur = await self.db.conn.execute(
            "INSERT INTO shop_purchases (guild_id, user_id, item_name, kind, price, status) VALUES (?, ?, ?, ?, ?, ?)",
            (gid, member.id, item["name"], kind, price, "pending" if kind == "item" else "done"),
        )
        await self.db.conn.commit()
        pid = cur.lastrowid

        if kind == "box":   # الصندوق الغامض: له فلو خاص (تشويق ثم كشف)
            return await self._open_box(guild, member, item, pid, stage, gift_to=recipient)

        boost_until = 0
        shield_until = 0
        ticket_total = 0
        try:
            if kind == "role" and role is not None:
                await tgt.add_roles(role, reason=("هدية من " + member.display_name if gift else "شراء") + " (متجر الفراعنة)")
            elif kind == "xp":
                await self.journey.add_xp(tgt, item["xp_amount"], None, weekly=False)
            elif kind == "boost":
                cur_boost = await get_active_boost(self.db, gid, tgt.id)
                # نفس المضاعف شغّال: بنزوّد المدة. أقل منه: بيتبدّل بالأقوى. (الأقوى متحجوز من الفحص اللي فوق)
                start = cur_boost[1] if cur_boost and cur_boost[0] == boost_pct else int(time.time())
                boost_until = start + BOOST_DAYS * 86400
                await self.db.execute(
                    "INSERT INTO member_boosts (guild_id, user_id, pct, until_ts) VALUES (?,?,?,?) "
                    "ON CONFLICT(guild_id, user_id) DO UPDATE SET pct=excluded.pct, until_ts=excluded.until_ts",
                    (gid, tgt.id, boost_pct, boost_until),
                )
            elif kind == "background" and theme is not None:
                await self.db.execute(
                    "INSERT OR IGNORE INTO member_themes (guild_id, user_id, theme_key) VALUES (?,?,?)",
                    (gid, tgt.id, theme.key),
                )
                if not gift:   # الهدية بتتضاف لمجموعته بس، هو يفعّلها وقت ما يحب
                    await self.db.execute(
                        "UPDATE members SET active_theme=? WHERE guild_id=? AND user_id=?",
                        (theme.key, gid, member.id),
                    )
            elif kind == "title":
                days = item["xp_amount"]
                until = 0 if days == 0 else int(time.time()) + days * 86400
                await self.db.execute(
                    "INSERT INTO member_titles (guild_id, user_id, text, until_ts) VALUES (?,?,?,?) "
                    "ON CONFLICT(guild_id, user_id) DO UPDATE SET text=excluded.text, until_ts=excluded.until_ts",
                    (gid, tgt.id, custom_text, until),
                )
            elif kind == "nick":
                prev = await self.db.fetchone(
                    "SELECT original_nick FROM member_nicks WHERE guild_id=? AND user_id=?", (gid, tgt.id)
                )
                original = prev["original_nick"] if prev else tgt.nick   # نحتفظ بالاسم الأصلي حتى لو اشترى تاني
                nick_original = original
                await tgt.edit(nick=custom_text, reason=("هدية من " + member.display_name if gift else "شراء") + " (متجر الفراعنة)")
                await self.db.execute(
                    "INSERT INTO member_nicks (guild_id, user_id, nick, original_nick, until_ts) VALUES (?,?,?,?,?) "
                    "ON CONFLICT(guild_id, user_id) DO UPDATE SET nick=excluded.nick, "
                    "original_nick=excluded.original_nick, until_ts=excluded.until_ts",
                    (gid, tgt.id, custom_text, original, int(time.time()) + nick_days * 86400),
                )
            elif kind == "frame" and frame is not None:
                await self.db.execute(
                    "INSERT OR IGNORE INTO member_frames (guild_id, user_id, frame_key) VALUES (?,?,?)",
                    (gid, tgt.id, frame.key),
                )
                if not gift:
                    await self.db.execute(
                        "UPDATE members SET active_frame=? WHERE guild_id=? AND user_id=?", (frame.key, gid, member.id)
                    )
            elif kind == "shield":
                cur_sh = await get_active_shield(self.db, gid, tgt.id)
                shield_until = (cur_sh or int(time.time())) + SHIELD_DAYS * 86400
                await self.db.execute(
                    "INSERT INTO member_shields (guild_id, user_id, until_ts) VALUES (?,?,?) "
                    "ON CONFLICT(guild_id, user_id) DO UPDATE SET until_ts=excluded.until_ts",
                    (gid, tgt.id, shield_until),
                )
            elif kind == "ticket" and draw is not None:
                ticket_total = await draw.add_ticket(gid, tgt.id, price)
            elif kind == "cardimg":
                await self.db.execute(
                    "INSERT OR IGNORE INTO member_card_images (guild_id, user_id, opacity) VALUES (?,?,?)",
                    (GLOBAL_GID, tgt.id, CARD_IMAGE_DEFAULT_OPACITY),
                )
            elif kind == "freeze":
                cur_fz = await get_perk(self.db, gid, tgt.id, "freeze")
                perk_count = min(FREEZE_MAX, (cur_fz[1] if cur_fz else 0) + 1)
                await set_perk(self.db, gid, tgt.id, "freeze", 0, perk_count)
            elif kind == "vault":
                cur_vl = await get_perk(self.db, gid, tgt.id, "vault")
                perk_until = (cur_vl[0] if cur_vl else int(time.time())) + VAULT_DAYS * 86400
                await set_perk(self.db, gid, tgt.id, "vault", perk_until, 0)
            elif kind == "evpass":
                cur_ep = await get_perk(self.db, gid, tgt.id, "evpass")
                perk_count = min(EVENT_PASS_MAX, (cur_ep[1] if cur_ep else 0) + 1)
                await set_perk(self.db, gid, tgt.id, "evpass", 0, perk_count)
            elif kind == "vip":
                perk_until = await self._grant_vip(gid, tgt)
            elif kind == "ad":
                ad_embed = make_embed("📣 إعلان ملكي", custom_text, EMBED_GOLD, author=member)
                if not await announce(guild, ad_embed, content=f"📣 إعلان من {member.mention}", users=[member]):
                    await self.db.credit(gid, member.id, price, reason="shop_refund", note=item["name"])
                    await self._restock(item_id)
                    await self.db.execute("DELETE FROM shop_purchases WHERE id=?", (pid,))
                    return self._fail("معرفتش أنشر الإعلان (روم الإعلانات مش متحدد أو البوت ملوش صلاحية فيه)، ورجّعتلك عملاتك.")
            elif orders_ch is not None:
                await self._post_order(orders_ch, member, item, price, pid, gift_to=recipient)  # type: ignore[arg-type]
        except discord.HTTPException:
            log.exception("Shop fulfillment failed, refunding")
            await self.db.credit(gid, member.id, price, reason="shop_refund", note=item["name"])
            await self._restock(item_id)
            await self.db.execute("DELETE FROM shop_purchases WHERE id=?", (pid,))
            return self._fail("حصلت مشكلة في تسليم المنتج، ورجّعتلك عملاتك.")

        await self.db.credit_treasury(gid, shop_tax(price, kind), reason="tax", note="shop")   # ضريبة المتجر لحساب البوت (بعد نجاح التسليم)
        if kind == "nick":   # بلّغ الإدارة إن الاسم اتعدّل
            await self.notify_nick(guild, member, tgt, pid, custom_text, nick_original, int(time.time()) + nick_days * 86400, price)

        if kind == "role" and role is not None:
            what = f"اتضافتلك الرتبة {role.mention} 🎭"
        elif kind == "xp":
            what = f"اتضاف لك **{item['xp_amount']:,} XP** ⭐"
        elif kind == "boost":
            what = (
                f"اتفعّل مضاعف **×{fmt_mult(boost_pct)}** على كل XP بتكسبه من الشات والمهام لمدة {BOOST_DAYS} أيام ⚡\n"
                f"بيخلص <t:{boost_until}:R> (<t:{boost_until}:f>) • شوفه في `/boost`"
            )
        elif kind == "background" and theme is not None:
            what = f"اتفعّلت خلفية **{theme.emoji} {theme.name}** على كارتك. جرب `/profile` 🖼️\n(تبدّل بينها من `/background`)"
        elif kind == "title":
            dur = "للأبد" if item["xp_amount"] == 0 else f"لمدة {item['xp_amount']} يوم"
            what = f"لقبك على الكارت بقى **«{custom_text}»** {dur} 🏷️ شوفه في `/profile` (وتقدر تغيّره من `/title`)"
        elif kind == "nick":
            what = f"اسمك في السيرفر بقى **{custom_text}** لمدة {nick_days} يوم ✏️ وهيرجع لاسمك القديم لوحده بعدها."
        elif kind == "frame" and frame is not None:
            what = f"اتفعّل إطار **{frame.emoji} {frame.name}** على كارتك. جرب `/profile` ⭕ (وبدّل من `/frame`)"
        elif kind == "shield":
            what = (
                f"اتفعّل **درع التقصير** 🛡️ لمدة {SHIELD_DAYS} أيام.\n"
                f"مهنتك مش هتنزل بسبب التقصير في المهام لحد <t:{shield_until}:f> (<t:{shield_until}:R>)"
            )
        elif kind == "cardimg":
            what = "فتحت ميزة **الصورة الشفافة** 🖼️\nارفع صورتك دلوقتي بالأمر `/cardimage` وهتظهر على كارت البروفايل وكارت المستوى."
        elif kind == "ticket" and draw is not None:
            wk_prize = await draw.week_prize(gid)
            what = (
                f"دخلت السحب الأسبوعي 🎰 تذاكرك: **{ticket_total}/{DRAW_MAX_TICKETS}**\n"
                f"الجايزة الحالية **{money(wk_prize)}** والسحب <t:{int(next_week_start().timestamp())}:R> • تفاصيل في `/draw`"
            )
        elif kind == "freeze":
            what = f"اتضاف **جليد الاستمرارية** 🧊 معاك دلوقتي **{perk_count}/{FREEZE_MAX}**\nلو فوّتّ يوم نشاط واحد بيتستخدم لوحده وسلسلتك مبتتكسرش (بيشتغل لو سلسلتك يومين أو أكتر). شوف رصيدك من `/perks`"
        elif kind == "vault":
            what = f"اتفعّلت **الخزنة المحصّنة** 🔒 محدش يقدر يسرقك بـ `/rob` لحد <t:{perk_until}:f> (<t:{perk_until}:R>)"
        elif kind == "evpass":
            what = f"معاك **{perk_count}** تصريح فعالية 🎉 اكتب `/myevent` وحدد الجايزة من فلوسك (والبوت بياخد ضريبة {EVENT_HOST_TAX_PCT}%)"
        elif kind == "ad":
            what = "إعلانك اتنشر في روم الإعلانات 📣"
        elif kind == "vip":
            what = (
                f"أهلاً بالفرعون 👑 تصريح VIP شغّال لحد <t:{perk_until}:f> (<t:{perk_until}:R>)\n"
                f"⚡ XP ×{fmt_mult(VIP_BOOST)}  •  🧊 جليد +2  •  🔒 خزنة محصّنة  •  🏷️ لقب {VIP_TITLE}\nتابعهم من `/perks`"
            )
        else:
            what = f"طلبك رقم **#{pid}** اتبعت للإداريين وهينفّذوه 🎁 (تابعه في `/inventory`)"

        if gift:
            if kind == "role" and role is not None:
                what = f"{tgt.mention} خد الرتبة {role.mention} 🎭"
            elif kind == "xp":
                what = f"اتضاف لـ {tgt.mention} **{item['xp_amount']:,} XP** ⭐"
            elif kind == "boost":
                what = (
                    f"اتفعّل عند {tgt.mention} مضاعف **×{fmt_mult(boost_pct)}** على XP الشات والمهام لمدة {BOOST_DAYS} أيام ⚡\n"
                    f"بيخلص <t:{boost_until}:R>"
                )
            elif kind == "background" and theme is not None:
                what = f"{tgt.mention} بقى معاه خلفية **{theme.emoji} {theme.name}** 🖼️ يفعّلها من `/background`"
            elif kind == "frame" and frame is not None:
                what = f"{tgt.mention} بقى معاه إطار **{frame.emoji} {frame.name}** ⭕ يفعّله من `/frame`"
            elif kind == "shield":
                what = f"{tgt.mention} اتحمى بـ **درع التقصير** 🛡️ لحد <t:{shield_until}:f> (<t:{shield_until}:R>)"
            elif kind == "title":
                dur = "للأبد" if item["xp_amount"] == 0 else f"لمدة {item['xp_amount']} يوم"
                what = f"لقب {tgt.mention} على الكارت بقى **«{custom_text}»** {dur} 🏷️"
            elif kind == "nick":
                what = f"اسم {tgt.mention} في السيرفر بقى **{custom_text}** لمدة {nick_days} يوم ✏️ وهيرجع لاسمه القديم لوحده بعدها."
            elif kind == "cardimg":
                what = f"اتفتحت لـ {tgt.mention} ميزة **الصورة الشفافة** 🖼️ يرفع صورته من `/cardimage`"
            elif kind == "ticket":
                what = f"اتضافت لـ {tgt.mention} تذكرة في السحب الأسبوعي 🎰 تذاكره: **{ticket_total}/{DRAW_MAX_TICKETS}**"
            elif kind == "freeze":
                what = f"اتضاف لـ {tgt.mention} **جليد الاستمرارية** 🧊 معاه **{perk_count}/{FREEZE_MAX}**"
            elif kind == "vault":
                what = f"{tgt.mention} اتحمى بـ **خزنة محصّنة** 🔒 من السرقة لحد <t:{perk_until}:f>"
            elif kind == "evpass":
                what = f"{tgt.mention} خد **تصريح فعالية** 🎉 معاه **{perk_count}** دلوقتي (`/myevent`)"
            elif kind == "vip":
                what = f"{tgt.mention} بقى **VIP** 👑 لحد <t:{perk_until}:f> (<t:{perk_until}:R>)"
            else:
                what = f"طلب رقم **#{pid}** اتبعت للإداريين وهينفّذوه لـ {tgt.mention} 🎁"
            hints = {
                "role": "تمت إضافة الرتبة إلى حسابك فورًا.",
                "xp": f"تمت إضافة {item['xp_amount']:,} نقطة خبرة إلى رصيدك.",
                "boost": f"تم تفعيل المضاعف حتى <t:{boost_until}:f>، ويمكنك متابعته عبر الأمر `/boost`.",
                "background": "يمكنك تفعيل الخلفية عبر الأمر `/background`.",
                "frame": "يمكنك تفعيل الإطار عبر الأمر `/frame`.",
                "shield": f"مستواك محمي من التراجع حتى <t:{shield_until}:f>.",
                "title": f"تم تعيين اللقب «{custom_text}» على بطاقتك، ويمكنك تعديله عبر الأمر `/title`.",
                "nick": f"تم تغيير اسمك في السيرفر إلى «{custom_text}» لمدة {nick_days} يومًا، وسيعود اسمك السابق تلقائيًا بعد انتهائها.",
                "cardimg": "تم تفعيل ميزة الصورة الشفافة، ويمكنك رفع صورتك عبر الأمر `/cardimage`.",
                "freeze": f"تمت إضافة جليد الاستمرارية إلى حسابك (لديك {perk_count}/{FREEZE_MAX})، والتفاصيل عبر الأمر `/perks`.",
                "vault": f"حسابك محمي من السرقة حتى <t:{perk_until}:f>.",
                "evpass": "يمكنك إنشاء فعالية بجائزة من رصيدك عبر الأمر `/myevent`.",
                "vip": f"تصريح VIP فعّال حتى <t:{perk_until}:f> ويشمل مضاعف XP وجليد وخزنة ولقب، والتفاصيل عبر `/perks`.",
                "ticket": f"تمت إضافة تذكرة إلى سحبك الأسبوعي (تذاكرك: {ticket_total}/{DRAW_MAX_TICKETS})، والتفاصيل عبر الأمر `/draw`.",
            }
            await send_receipt(
                tgt, "🎁 إشعار استلام هدية",
                f"تم استلام هدية ({item['name']}) من المستخدم {member.name} (المعرّف: {member.id})",
                guild, ref=f"GF-{pid:06d}", thumbnail=member.display_avatar.url, color=0xF1C40F,
                fields=[
                    ("🎁 الهدية", f"**{item['name']}**", True),
                    ("👤 المُهدي", f"{member.mention}\n`{member.name}`", True),
                    ("🕒 تاريخ الإهداء ووقته", f"<t:{int(time.time())}:f>", True),
                    ("✨ التفعيل", hints.get(kind, "سيتولى فريق الإدارة تنفيذ طلب الهدية في أقرب وقت ممكن."), False),
                ],
            )
            return True, gift_line(member, tgt, item["name"])

        row = await self.db.get_member(gid, member.id)
        embed = make_embed(
            "🛒 تم الشراء!",
            f"اشتريت **{item['name']}** بـ **{money(price)}**\n{what}\n\nرصيدك دلوقتي: **{money(row['coins'])}**",
        )
        return True, embed

    # ───── طلبات الإداريين ─────
    async def orders_channel(self, guild: discord.Guild) -> discord.TextChannel | None:
        row = await self.db.fetchone("SELECT orders_channel_id FROM shop_settings WHERE guild_id=?", (guild.id,))
        cid = (row["orders_channel_id"] if row else None) or SHOP_LOG_CHANNEL_ID
        channel = guild.get_channel(cid) if cid else None
        if not isinstance(channel, discord.TextChannel):
            return None
        perms = channel.permissions_for(guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return None
        return channel

    async def _post_order(
        self, channel: discord.TextChannel, member: discord.Member, item, price: int, pid: int,
        gift_to: discord.Member | None = None,
    ) -> None:
        embed = make_embed("🛒 طلب جديد من المتجر", f"طلب رقم **#{pid}**", 0xF1C40F)
        embed.add_field(name="العضو", value=f"{member.mention} (`{member.id}`)", inline=True)
        if gift_to is not None:
            embed.add_field(name="🎁 هدية إلى", value=f"{gift_to.mention} (`{gift_to.id}`)", inline=True)
        embed.add_field(name="المنتج", value=item["name"], inline=True)
        embed.add_field(name="السعر المدفوع", value=money(price), inline=True)
        if item["description"]:
            embed.add_field(name="الوصف", value=item["description"], inline=False)
        embed.add_field(name="الحالة", value="⏳ بانتظار التنفيذ", inline=False)
        msg = await channel.send(
            embed=embed, view=ShopOrderView(self), allowed_mentions=discord.AllowedMentions.none()
        )
        await self.db.execute("UPDATE shop_purchases SET order_message_id=? WHERE id=?", (msg.id, pid))

    async def resolve_order(self, interaction: discord.Interaction, refund: bool) -> None:
        assert interaction.message and interaction.guild
        gid = interaction.guild.id
        row = await self.db.fetchone(
            "SELECT * FROM shop_purchases WHERE guild_id=? AND order_message_id=?", (gid, interaction.message.id)
        )
        if row is None:
            await interaction.response.send_message("مش لاقي الطلب ده في قاعدة البيانات.", ephemeral=True)
            return
        status = "refunded" if refund else "done"
        claimed = await self.db.execute(  # ذري: أول إداري يضغط هو اللي بيعالج الطلب
            "UPDATE shop_purchases SET status=?, handled_by=? WHERE id=? AND status='pending'",
            (status, interaction.user.id, row["id"]),
        )
        if claimed == 0:
            await interaction.response.send_message("الطلب ده اتعالج قبل كده.", ephemeral=True)
            return
        if refund:
            await self.db.credit(gid, row["user_id"], row["price"], reason="shop_refund", note=row["item_name"])
            await self.db.debit_treasury(gid, shop_tax(row["price"], row["kind"]), reason="tax_refund", note="shop")   # الرد كامل: الضريبة ترجع من حساب البوت
            await self._restock_by_name(gid, row["item_name"])

        embed = discord.Embed.from_dict(interaction.message.embeds[0].to_dict())
        embed.color = 0xE74C3C if refund else 0x2ECC71
        text = (
            f"❌ اترفض واتسترجعت العملات بواسطة {interaction.user.mention}"
            if refund else f"✅ اتنفذ بواسطة {interaction.user.mention}"
        )
        for i, f in enumerate(embed.fields):
            if f.name == "الحالة":
                embed.set_field_at(i, name="الحالة", value=text, inline=False)
        await interaction.response.edit_message(embed=embed, view=None)

        buyer = interaction.guild.get_member(row["user_id"])
        if buyer:  # إشعار رسمي لصاحب الطلب (لو الخاص مقفول بنتجاهل)
            ts = int(time.time())
            order_ref = f"OR-{row['id']:06d}"
            if refund:
                new_bal = (await self.db.get_member(gid, row["user_id"]))["coins"]
                await send_receipt(
                    buyer, "🛒 إشعار بشأن طلبك من المتجر",
                    f"تعذّر تنفيذ طلبك ({row['item_name']}) وتم استرداد المبلغ كاملًا إلى رصيدك",
                    interaction.guild, ref=order_ref, color=0xE74C3C, clearable=True,
                    fields=[
                        ("📦 المنتج", f"**{row['item_name']}**", True),
                        ("💰 المبلغ المسترد", f"**{money(row['price'])}**", True),
                        ("👛 رصيدك الحالي", money(new_bal), True),
                        ("📌 حالة الطلب", "مرفوض — تم الاسترداد", True),
                        ("🕒 تاريخ المعالجة ووقتها", f"<t:{ts}:f>", True),
                    ],
                    note="لمزيد من التفاصيل، يُرجى التواصل مع فريق الإدارة.\n"
                         "-# هذا إشعار آلي. يُرجى الاحتفاظ بالرقم المرجعي عند الحاجة إلى المراجعة.",
                )
            else:
                await send_receipt(
                    buyer, "🛒 إشعار بشأن طلبك من المتجر",
                    f"تم تنفيذ طلبك ({row['item_name']}) بنجاح",
                    interaction.guild, ref=order_ref, color=0x2ECC71, clearable=True,
                    fields=[
                        ("📦 المنتج", f"**{row['item_name']}**", True),
                        ("💰 المبلغ المدفوع", f"**{money(row['price'])}**", True),
                        ("📌 حالة الطلب", "منفّذ", True),
                        ("🕒 تاريخ التنفيذ ووقته", f"<t:{ts}:f>", True),
                    ],
                    note="نشكر لك ثقتك بمتجر الفراعنة.\n"
                         "-# هذا إشعار آلي. يُرجى الاحتفاظ بالرقم المرجعي عند الحاجة إلى المراجعة.",
                )

    async def _restock_by_name(self, gid: int, name: str) -> None:
        await self.db.execute(
            "UPDATE shop_items SET stock = stock + 1 WHERE guild_id=? AND name=? AND stock IS NOT NULL", (gid, name)
        )

    # ───── أوامر الأعضاء ─────
    @app_commands.command(name="shop", description="متجر الفراعنة — اشتري بالجنيه")
    @app_commands.guild_only()
    async def shop(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        items = await self.list_items(interaction.guild.id)
        if not items:
            await interaction.response.send_message("المتجر فاضي دلوقتي 🏺 رجع تاني بعدين.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)   # رسم الكارت ممكن ياخد ثواني
        row = await self.db.get_member(interaction.guild.id, interaction.user.id)
        payload = await self.shop_payload(items, row["coins"], interaction.guild)
        await interaction.followup.send(**payload, view=ShopView(self, items), ephemeral=True)

    @staticmethod
    def build_shop_embed(items: list, coins: int | None = None, guild: discord.Guild | None = None) -> discord.Embed:
        """embed المتجر: صورة المتجر (لوجو + متجر الفراعنة) + رصيد العضو بس. المنتجات في القوايم اللي تحت."""
        lines = [
            "**𓂀 سوق الملوك.. فخامة تليق بالفراعنة 𓂀**",
            "رتب نادرة، خلفيات وإطارات ملكية، وحزم خبرة توصّلك للقمة ✨",
            "",
            "اختار القسم من القوايم تحت ثم المنتج اللي يناسبك 👇",
            f"🎁 **للإهداء:** اكتب `{GIFT_SHORTCUT} @صاحبك كود_المنتج` (الكود مكتوب جنب كل منتج)",
            "",
        ]
        lines.append(f"👛 **رصيدك:** {money(coins)}" if coins is not None else "👛 **رصيدك:** يظهر لما تفتح `/shop`")
        if SHOP_TAX_PERCENT:
            lines.append(f"🧾 الأسعار شاملة الضريبة ({SHOP_TAX_PERCENT}%)")
        embed = make_embed(
            "🏺 متجر الفراعنة",
            "\n".join(lines),
            SHOP_COLOR,
            footer=f"{FOOTER} • {sum(len(sub) for _, _, sub in shop_groups(items))} منتج",
        )
        embed.title = None   # العنوان مكتوب جوه الصورة
        return embed

    async def shop_payload(self, items: list, coins: int | None = None, guild: discord.Guild | None = None) -> dict[str, Any]:
        """المتجر كصورة جوه إيمبد (أقسام + عدد + أقل سعر + الرصيد). لو الرسم فشل بيرجع الشكل القديم (بانر + كلام)."""
        if CARD_AVAILABLE:
            try:
                groups = [{"key": k, "name": clean_name(title) or title, "count": len(sub), "min": min(it["price"] for it in sub)}
                          for k, title, sub in shop_groups(items)]
                data = {"groups": groups, "coins": coins, "total": sum(g["count"] for g in groups),
                        "tax": SHOP_TAX_PERCENT, "gift": GIFT_SHORTCUT}
                png = await render_limited(render_shop_card, data)
                emb = discord.Embed(color=discord.Color.from_rgb(*get_theme(SHOP_BANNER_THEME).accent))
                emb.set_image(url="attachment://shop.png")
                return {"embed": emb, "file": discord.File(io.BytesIO(png), filename="shop.png")}
            except Exception:
                log.exception("Shop card rendering failed, falling back to the banner")
        return await self._legacy_shop_payload(items, coins, guild)

    async def _legacy_shop_payload(self, items: list, coins: int | None = None, guild: discord.Guild | None = None) -> dict[str, Any]:
        embed = self.build_shop_embed(items, coins, guild)
        if not CARD_AVAILABLE:
            embed.title = "🏺 متجر الفراعنة"
            return {"embed": embed}
        try:
            png = _SHOP_BANNER_CACHE.get("png")
            if png is None:
                png = await render_limited(render_shop_banner)
                _SHOP_BANNER_CACHE["png"] = png
        except Exception:
            log.exception("Shop banner rendering failed, falling back to plain embed")
            embed.title = "🏺 متجر الفراعنة"
            return {"embed": embed}
        embed.set_image(url="attachment://shop.png")
        return {"embed": embed, "file": discord.File(io.BytesIO(png), filename="shop.png")}

    @app_commands.command(name="buy", description="اشتري منتج من المتجر بالاسم")
    @app_commands.guild_only()
    @app_commands.describe(
        item="اسم المنتج أو كوده", gift_to="اهدي المنتج ده لعضو (اختياري)",
        text="النص المطلوب لو المنتج لقب أو اسم سيرفر (للإهداء)",
    )
    async def buy(
        self, interaction: discord.Interaction, item: str, gift_to: discord.Member | None = None,
        text: str | None = None,
    ) -> None:
        assert interaction.guild
        await interaction.response.defer(ephemeral=True)
        row = await self.find_item(interaction.guild.id, item)
        if row is None:
            await interaction.followup.send("مفيش منتج بالاسم أو الكود ده. شوف `/shop`.", ephemeral=True)
            return
        prompt: discord.WebhookMessage | None = None
        if gift_to is not None:   # تأكيد الإهداء قبل الخصم
            pre = self.gift_precheck(interaction.user, gift_to, row, text)  # type: ignore[arg-type]
            if pre is not None:
                pre.title = "❌ الإهداء مرفوض"
                await interaction.followup.send(embed=pre, ephemeral=True)
                return
            view = GiftConfirm(interaction.user.id)
            prompt = await interaction.followup.send(
                embed=await self.gift_confirm_embed(interaction.guild, interaction.user, gift_to, row, text),  # type: ignore[arg-type]
                view=view, ephemeral=True, wait=True,
            )
            await view.wait()
            if not view.value:
                await prompt.edit(embed=make_embed("↩️ اتلغى الإهداء", "مفيش أي مبلغ اتخصم منك.", 0x95A5A6), view=None)
                return
            await prompt.edit(view=None)
        holder: dict[str, Any] = {}

        async def stage(frame: discord.Embed) -> None:   # تشويق الصندوق الغامض
            try:
                if "m" not in holder:
                    holder["m"] = await interaction.followup.send(embed=frame, ephemeral=True, wait=True)
                else:
                    await holder["m"].edit(embed=frame)
            except discord.HTTPException:
                pass

        ok, embed = await self.purchase(
            interaction.guild, interaction.user, row["id"], extra=text, recipient=gift_to,  # type: ignore[arg-type]
            stage=None if gift_to is not None else stage,   # الهدية بتتعلن للكل بدل التشويق الخاص
        )
        if "m" in holder:
            try:
                await holder["m"].edit(embed=embed)
                return
            except discord.HTTPException:
                pass
        if gift_to is not None and ok:
            if prompt is not None:
                try:
                    await prompt.edit(embed=make_embed("✅ تم الإهداء", f"اتبعتت الهدية لـ {gift_to.mention}.", 0x2ECC71), view=None)
                except discord.HTTPException:
                    pass
            await interaction.followup.send(
                embed, ephemeral=False,   # type: ignore[arg-type]  (نص الإهداء)
                allowed_mentions=discord.AllowedMentions(users=[gift_to]),
            )
        elif prompt is not None:
            embed.title = "❌ الإهداء مرفوض"
            await prompt.edit(embed=embed, view=None)
        else:
            await interaction.followup.send(embed=embed, ephemeral=True)

    async def _item_names(self, interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
        rows = await self.db.fetchall(
            "SELECT name FROM shop_items WHERE guild_id=? AND name LIKE ? ORDER BY price LIMIT 25",
            (interaction.guild_id, f"%{current}%"),
        )
        return [app_commands.Choice(name=r["name"][:100], value=r["name"]) for r in rows]

    @buy.autocomplete("item")
    async def buy_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._item_names(interaction, current)

    @app_commands.command(name="inventory", description="مشترياتك من المتجر")
    @app_commands.guild_only()
    async def inventory(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        rows = await self.db.fetchall(
            "SELECT item_name, kind, COUNT(*) AS c, SUM(price) AS spent, SUM(status='pending') AS pending FROM shop_purchases "
            "WHERE guild_id=? AND user_id=? GROUP BY item_name, kind ORDER BY MAX(id) DESC LIMIT 25",
            (interaction.guild.id, interaction.user.id),
        )
        if not rows:
            await interaction.response.send_message("لسه ما اشتريتش حاجة. جرّب `/shop` 🛒", ephemeral=True)
            return
        lines = [
            f"{SHOP_KINDS.get(r['kind'], '🎁')} **{r['item_name']}** × {r['c']} — {money(r['spent'])}"
            + (f" ⏳ {r['pending']} بانتظار التنفيذ" if r["pending"] else "")
            for r in rows
        ]
        total = sum(r["spent"] for r in rows)
        embed = make_embed("🎒 مشترياتك", "\n".join(lines) + f"\n\nإجمالي الصرف: **{money(total)}**")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ───── إدارة المتجر ─────
    shopadmin = app_commands.Group(
        name="shopadmin",
        description="إدارة متجر الفراعنة",
        default_permissions=discord.Permissions(administrator=True),
        guild_only=True,
    )

    @shopadmin.command(name="add", description="إضافة منتج للمتجر")
    @app_commands.describe(
        name="اسم المنتج",
        price="السعر بالجنيه (قبل الضريبة)",
        kind="النوع: رتبة / XP / غرض (الإدارة بتسلّمه)",
        description="وصف قصير (اختياري)",
        role="الرتبة (لو النوع رتبة)",
        xp="كمية الـ XP (لو النوع XP) أو نسبة المضاعف (لو مضاعف XP: 150 = ×1.5)",
        stock="الكمية المتاحة (سيبها فاضية = غير محدود)",
        theme="الخلفية (لو النوع خلفية كارت)",
        code="كود المنتج للإهداء (حروف إنجليزي وأرقام، يبدأ بحرف). سيبه فاضي = كود تلقائي",
    )
    @app_commands.choices(
        kind=[
            app_commands.Choice(name="رتبة", value="role"),
            app_commands.Choice(name="XP", value="xp"),
            app_commands.Choice(name="مضاعف XP (اكتب النسبة في xp: 150 = ×1.5)", value="boost"),
            app_commands.Choice(name="عنصر (الإداريين بينفّذوه)", value="item"),
            app_commands.Choice(name="خلفية كارت", value="background"),
        ],
        theme=[app_commands.Choice(name=f"{t.emoji} {t.name}", value=t.key) for t in SELLABLE_THEMES],
    )
    async def shop_add(
        self,
        interaction: discord.Interaction,
        name: app_commands.Range[str, 1, 32],
        price: app_commands.Range[int, 1, SHOP_MAX_PRICE],
        kind: app_commands.Choice[str],
        description: app_commands.Range[str, 0, 70] = "",
        role: discord.Role | None = None,
        xp: app_commands.Range[int, 1, 100_000] | None = None,
        stock: app_commands.Range[int, 1, 100_000] | None = None,
        theme: app_commands.Choice[str] | None = None,
        code: app_commands.Range[str, 2, 12] | None = None,
    ) -> None:
        assert interaction.guild
        gid = interaction.guild.id
        code = code.strip().lower() if code else None
        if code and not SHOP_CODE_RE.match(code):
            await interaction.response.send_message("الكود لازم حروف إنجليزي وأرقام بس، يبدأ بحرف (2 لـ 12 حرف) زي `vip1`.", ephemeral=True)
            return
        if code and await self.find_by_code(gid, code):
            await interaction.response.send_message("الكود ده مستخدم في منتج تاني، اختار كود غيره.", ephemeral=True)
            return
        if kind.value == "background" and theme is None:
            await interaction.response.send_message("اختار الخلفية في خانة `theme`.", ephemeral=True)
            return
        if kind.value == "role":
            if role is None:
                await interaction.response.send_message("اختار الرتبة في خانة `role`.", ephemeral=True)
                return
            if role.is_default() or role.managed:
                await interaction.response.send_message("مينفعش الرتبة دي تتباع.", ephemeral=True)
                return
        if kind.value == "xp" and xp is None:
            await interaction.response.send_message("اكتب كمية الـ XP في خانة `xp`.", ephemeral=True)
            return
        if kind.value == "boost" and (xp is None or not 101 <= xp <= 1000):
            await interaction.response.send_message(
                f"اكتب نسبة المضاعف في خانة `xp` (من 101 لـ 1000): 125 = ×1.25 ، 150 = ×1.5 ، 200 = ×2. المدة {BOOST_DAYS} أيام.",
                ephemeral=True,
            )
            return
        count = await self.db.fetchone("SELECT COUNT(*) AS c FROM shop_items WHERE guild_id=?", (gid,))
        if count["c"] >= SHOP_MAX_ITEMS:  # type: ignore[index]
            await interaction.response.send_message(f"وصلت للحد الأقصى ({SHOP_MAX_ITEMS} منتج).", ephemeral=True)
            return
        named_kinds = {k for _, _, ks in SHOP_GROUPS if ks for k in ks}   # القسم بتاع النوع ده ممكن يكون امتلى (حد ديسكورد للقايمة)
        sec = next((ks for _, _, ks in SHOP_GROUPS if ks and kind.value in ks), None)
        in_sec = await self.db.fetchall("SELECT kind FROM shop_items WHERE guild_id=?", (gid,))
        n_sec = sum(1 for r in in_sec if (r["kind"] in sec if sec else r["kind"] not in named_kinds))
        if n_sec >= SHOP_SELECT_MAX:
            await interaction.response.send_message(
                f"القسم بتاع النوع ده وصل للحد ({SHOP_SELECT_MAX} منتج، حد ديسكورد للقايمة الواحدة). احذف منتج منه الأول.", ephemeral=True
            )
            return
        final_price = with_tax(price)
        try:
            await self.db.execute(
                "INSERT INTO shop_items (guild_id, name, description, price, kind, role_id, xp_amount, stock, theme_key, code) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (gid, name.strip(), description.strip(), final_price, kind.value,
                 role.id if role and kind.value == "role" else None,
                 xp if kind.value in ("xp", "boost") else 0,
                 # الخلفية بتتباع مرة واحدة للعضو، فالمخزون مش منطقي ليها
                 None if kind.value == "background" else stock,
                 theme.value if theme and kind.value == "background" else None,
                 code),
            )
        except aiosqlite.IntegrityError:
            await interaction.response.send_message("فيه منتج بنفس الاسم بالفعل.", ephemeral=True)
            return
        await self.ensure_codes(gid)
        new_code = (await self.find_item(gid, name.strip()))["code"]  # type: ignore[index]
        price_line = (
            f"{money(price)} + ضريبة {SHOP_TAX_PERCENT}% = **{money(final_price)}** شامل الضريبة"
            if SHOP_TAX_PERCENT else f"**{money(final_price)}**"
        )
        note = ""
        if kind.value == "item" and await self.orders_channel(interaction.guild) is None:
            note = "\n⚠️ لسه مفيش روم طلبات للإداريين. حدده بـ `/shopadmin setroom` وإلا مفيش حد هيشتري العنصر ده."
        await interaction.response.send_message(
            f"✅ اتضاف **{name}** ({SHOP_KIND_NAMES[kind.value]}) بسعر {price_line}.\n🔖 الكود: `{new_code}`{note}", ephemeral=True
        )

    @shopadmin.command(name="clearcustom", description="مسح لقب الكارت واسم السيرفر المؤقت لعضو (لو كتب حاجة مش مناسبة)")
    @app_commands.describe(member="العضو")
    async def shop_clearcustom(self, interaction: discord.Interaction, member: discord.Member) -> None:
        assert interaction.guild
        await interaction.response.defer(ephemeral=True)
        gid, uid = interaction.guild.id, member.id
        await self.db.execute("UPDATE member_titles SET text='' WHERE guild_id=? AND user_id=?", (gid, uid))
        row = await self.db.fetchone("SELECT nick, original_nick FROM member_nicks WHERE guild_id=? AND user_id=?", (gid, uid))
        if row:
            cos: Cosmetics = self.bot.get_cog("Cosmetics")  # type: ignore[assignment]
            await cos.restore_nick(gid, uid, row["nick"], row["original_nick"], reason="الإدارة مسحته")
        await interaction.followup.send(f"✅ اتمسح لقب الكارت واسم السيرفر المؤقت لـ {member.mention}.", ephemeral=True)

    @shopadmin.command(name="clearimage", description="مسح صورة الكارت الشفافة لعضو (لو مخالفة)")
    @app_commands.describe(member="العضو")
    async def shop_clearimage(self, interaction: discord.Interaction, member: discord.Member) -> None:
        assert interaction.guild
        n = await self.db.execute(
            "UPDATE member_card_images SET image=NULL WHERE guild_id=? AND user_id=? AND image IS NOT NULL",
            (GLOBAL_GID, member.id),
        )
        await interaction.response.send_message(
            f"✅ اتمسحت صورة الكارت لـ {member.mention}." if n else f"{member.mention} معندوش صورة كارت.", ephemeral=True
        )

    @shopadmin.command(name="defaults", description="إضافة المنتجات الجاهزة (XP + أغراض + خلفيات) للمتجر دلوقتي")
    async def shop_defaults(self, interaction: discord.Interaction) -> None:
        assert interaction.guild
        added = await self.add_defaults(interaction.guild.id)
        if added == 0:
            await interaction.response.send_message(
                "مفيش جديد أضيفه: المنتجات الجاهزة موجودة بالفعل أو المتجر وصل للحد الأقصى.", ephemeral=True
            )
            return
        note = ""
        if await self.orders_channel(interaction.guild) is None:
            note = "\n⚠️ حدد روم الطلبات بـ `/shopadmin setroom` عشان الأغراض تتباع."
        await interaction.response.send_message(f"✅ اتضاف **{added}** منتج جاهز للمتجر. افتحه بـ `/shop`.{note}", ephemeral=True)

    @shopadmin.command(name="setroom", description="حدد روم الإداريين اللي بتوصله طلبات المتجر")
    @app_commands.describe(channel="الروم (يفضل خاص بالإداريين)")
    async def shop_setroom(self, interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        assert interaction.guild
        perms = channel.permissions_for(interaction.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            await interaction.response.send_message(
                f"معنديش صلاحية **Send Messages** و**Embed Links** في {channel.mention}.", ephemeral=True
            )
            return
        await self.db.execute(
            "INSERT INTO shop_settings (guild_id, orders_channel_id) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET orders_channel_id=excluded.orders_channel_id",
            (interaction.guild.id, channel.id),
        )
        try:
            await channel.send("✅ الروم ده بقى روم **طلبات المتجر**. أي حد يشتري «عنصر» هيظهر طلبه هنا بزراري التنفيذ والرفض.")
        except discord.HTTPException:
            pass
        await interaction.response.send_message(f"✅ طلبات المتجر هتوصل في {channel.mention}.", ephemeral=True)

    @shopadmin.command(name="remove", description="حذف منتج من المتجر")
    @app_commands.describe(name="اسم المنتج")
    async def shop_remove(self, interaction: discord.Interaction, name: str) -> None:
        item = await self.find_item(interaction.guild_id, name)  # type: ignore[arg-type]
        if item is None:
            await interaction.response.send_message("مفيش منتج بالاسم ده.", ephemeral=True)
            return
        await self.db.execute("DELETE FROM shop_items WHERE id=?", (item["id"],))
        await interaction.response.send_message(f"🗑️ اتحذف **{item['name']}**.", ephemeral=True)

    @shopadmin.command(name="code", description="تغيير كود منتج (الإهداء: b @عضو الكود)")
    @app_commands.describe(name="اسم المنتج أو كوده الحالي", code="الكود الجديد (حروف إنجليزي وأرقام، يبدأ بحرف)")
    async def shop_code(self, interaction: discord.Interaction, name: str, code: app_commands.Range[str, 2, 12]) -> None:
        assert interaction.guild
        gid = interaction.guild.id
        code = code.strip().lower()
        if not SHOP_CODE_RE.match(code):
            await interaction.response.send_message("الكود لازم حروف إنجليزي وأرقام بس، يبدأ بحرف (2 لـ 12 حرف) زي `vip1`.", ephemeral=True)
            return
        item = await self.find_item(gid, name)
        if item is None:
            await interaction.response.send_message("مفيش منتج بالاسم أو الكود ده.", ephemeral=True)
            return
        other = await self.find_by_code(gid, code)
        if other and other["id"] != item["id"]:
            await interaction.response.send_message("الكود ده مستخدم في منتج تاني.", ephemeral=True)
            return
        await self.db.execute("UPDATE shop_items SET code=? WHERE id=?", (code, item["id"]))
        await interaction.response.send_message(f"✅ كود **{item['name']}** بقى `{code}`", ephemeral=True)

    @shopadmin.command(name="setprice", description="تغيير سعر منتج")
    @app_commands.describe(name="اسم المنتج", price="السعر الجديد (قبل الضريبة)")
    async def shop_setprice(
        self, interaction: discord.Interaction, name: str, price: app_commands.Range[int, 1, SHOP_MAX_PRICE]
    ) -> None:
        item = await self.find_item(interaction.guild_id, name)  # type: ignore[arg-type]
        if item is None:
            await interaction.response.send_message("مفيش منتج بالاسم ده.", ephemeral=True)
            return
        final_price = with_tax(price)
        await self.db.execute("UPDATE shop_items SET price=? WHERE id=?", (final_price, item["id"]))
        tax_note = f" (شامل ضريبة {SHOP_TAX_PERCENT}%)" if SHOP_TAX_PERCENT else ""
        await interaction.response.send_message(
            f"✅ سعر **{item['name']}** بقى **{money(final_price)}**{tax_note}.", ephemeral=True
        )

    @shopadmin.command(name="setstock", description="تغيير المخزون (-1 = غير محدود)")
    @app_commands.describe(name="اسم المنتج", stock="الكمية، أو -1 لغير محدود")
    async def shop_setstock(
        self, interaction: discord.Interaction, name: str, stock: app_commands.Range[int, -1, 100_000]
    ) -> None:
        item = await self.find_item(interaction.guild_id, name)  # type: ignore[arg-type]
        if item is None:
            await interaction.response.send_message("مفيش منتج بالاسم ده.", ephemeral=True)
            return
        await self.db.execute("UPDATE shop_items SET stock=? WHERE id=?", (None if stock < 0 else stock, item["id"]))
        await interaction.response.send_message(
            f"✅ مخزون **{item['name']}**: {'غير محدود' if stock < 0 else stock}.", ephemeral=True
        )

    @shop_remove.autocomplete("name")
    async def remove_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._item_names(interaction, current)

    @shop_setprice.autocomplete("name")
    async def setprice_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._item_names(interaction, current)

    @shop_setstock.autocomplete("name")
    async def setstock_autocomplete(self, interaction: discord.Interaction, current: str):
        return await self._item_names(interaction, current)

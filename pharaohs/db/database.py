"""الاتصال بالداتابيز (aiosqlite) وعمليات الفلوس credit/debit مع تسجيلها في سجل الفلوس (ledger)."""
from __future__ import annotations

import asyncio
import sqlite3
import time
from datetime import timedelta
from typing import Any, Iterable

import aiosqlite

from pharaohs.db.schema import GLOBAL_GID, SCHEMA
from pharaohs.logsetup import log
from pharaohs.utils.helpers import now, prev_week_key, week_key


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self.conn: aiosqlite.Connection | None = None
        self.treasury_id: int | None = None   # أيدي البوت: حسابه في كل سيرفر هو خزنة الضرايب

    async def connect(self) -> None:
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        # اتصال واحد مشترك بين كل الكوروتينات: لو واحد عمل commit وفي نفس اللحظة واحد تاني
        # في نص UPDATE ... RETURNING، SQLite بترمي "SQL statements in progress".
        # بنغلّف commit بإعادة محاولة قصيرة بدل ما الحدث يقع.
        self._raw_commit = self.conn.commit
        self.conn.commit = self._safe_commit  # type: ignore[method-assign]
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()
        await self._migrate()

    async def _safe_commit(self) -> None:
        for attempt in range(100):
            try:
                await self._raw_commit()
                return
            except sqlite3.OperationalError as e:
                if "statements in progress" not in str(e) or attempt == 99:
                    raise
                await asyncio.sleep(0.02)

    async def _migrate_week_scheme(self) -> None:
        """مرة واحدة: الأسبوع بقى من الجمعة للجمعة (مفتاح F<تاريخ الجمعة>). بننقل XP الأسبوع الحالي ومهامه
        وشارات متصدري الأسبوع اللي فات من مفاتيح الأسبوع القديم (ISO) عشان مفيش حد يخسر حاجة."""
        await self.execute("CREATE TABLE IF NOT EXISTS meta_flags (name TEXT PRIMARY KEY)")
        if await self.fetchone("SELECT 1 FROM meta_flags WHERE name='week_friday'"):
            return
        n = now()
        y, w, _ = n.isocalendar()
        old_cur = f"{y}-W{w:02d}"
        y, w, _ = (n - timedelta(days=7)).isocalendar()
        old_prev = f"{y}-W{w:02d}"
        new_cur, new_prev = week_key(), prev_week_key()
        await self.execute(
            "INSERT INTO weekly_xp (guild_id, user_id, week_key, xp) SELECT guild_id, user_id, ?, xp FROM weekly_xp "
            "WHERE week_key=? ON CONFLICT(guild_id, user_id, week_key) DO UPDATE SET xp = xp + excluded.xp",
            (new_cur, old_cur),
        )
        await self.execute("DELETE FROM weekly_xp WHERE week_key=?", (old_cur,))
        await self.execute("UPDATE missions SET period_key=? WHERE period='weekly' AND period_key=?", (new_cur, old_cur))
        await self.execute("UPDATE weekly_winners SET week_key=? WHERE week_key=?", (new_prev, old_prev))
        # الأسبوع اللي فات اتوزعت جوايزه بالنظام القديم: نعلّمه كده عشان ما يتوزعش تاني
        await self.execute(
            "INSERT OR IGNORE INTO weekly_awards (guild_id, week_key) "
            "SELECT guild_id, ? FROM (SELECT DISTINCT guild_id FROM weekly_xp UNION SELECT DISTINCT guild_id FROM weekly_awards)",
            (new_prev,),
        )
        await self.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES ('week_friday')")

    async def _migrate_global_wallet(self) -> None:
        """الفلوس (المحفظة + البنك) وصورة الكارت مشتركين بين كل السيرفرات؛ الـ XP والمرحلة لسه لكل سيرفر.

        - الفلوس: جدول members فيه صف لكل (سيرفر، عضو)، فبنخلّي الأعمدة coins/bank/last_interest/bank_dep_ts
          متطابقة في كل صفوف العضو بـ Triggers في SQLite. أي كود بيعدّل رصيد في سيرفر بيتنقل تلقائيًا لباقي السيرفرات
          من غير ما نغيّر أي استعلام موجود، وعضو جديد في سيرفر بيبدأ برصيده الحالي.
        - مرة واحدة: لو العضو عنده رصيد في أكتر من سيرفر بنجمعهم (محدش يخسر حاجة).
        - صورة الكارت: بتتخزّن تحت GLOBAL_GID بدل سيرفر معيّن (بننقل أحدث صورة لكل عضو مرة واحدة)."""
        if not await self.fetchone("SELECT 1 FROM meta_flags WHERE name='global_wallet_v1'"):
            assert self.conn
            await self.conn.execute("DROP TABLE IF EXISTS temp._w")
            await self.conn.execute(
                "CREATE TEMP TABLE _w AS SELECT user_id, SUM(coins) AS c, SUM(bank) AS b, MAX(last_interest) AS li, "
                "MAX(bank_dep_ts) AS dt FROM members GROUP BY user_id HAVING COUNT(*) > 1"
            )
            await self.conn.execute(
                "UPDATE members SET coins=(SELECT c FROM _w WHERE _w.user_id=members.user_id), "
                "bank=(SELECT b FROM _w WHERE _w.user_id=members.user_id), "
                "last_interest=(SELECT li FROM _w WHERE _w.user_id=members.user_id), "
                "bank_dep_ts=(SELECT dt FROM _w WHERE _w.user_id=members.user_id) "
                "WHERE user_id IN (SELECT user_id FROM _w)"
            )
            await self.conn.execute("DROP TABLE temp._w")
            # أحدث صورة لكل عضو (اللي معاها صورة فعلًا الأول، وبعدها اللي اشترت الميزة ولسه مرفعتش)
            await self.conn.execute(
                "INSERT OR IGNORE INTO member_card_images (guild_id, user_id, image, opacity, updated_ts) "
                "SELECT ?, user_id, image, opacity, MAX(updated_ts) FROM member_card_images "
                "WHERE guild_id != ? AND image IS NOT NULL GROUP BY user_id", (GLOBAL_GID, GLOBAL_GID),
            )
            await self.conn.execute(
                "INSERT OR IGNORE INTO member_card_images (guild_id, user_id, image, opacity, updated_ts) "
                "SELECT ?, user_id, NULL, opacity, MAX(updated_ts) FROM member_card_images "
                "WHERE guild_id != ? GROUP BY user_id", (GLOBAL_GID, GLOBAL_GID),
            )
            await self.conn.execute("INSERT OR IGNORE INTO meta_flags (name) VALUES ('global_wallet_v1')")
            await self.conn.commit()
            log.info("Global wallet migration done (coins/bank merged across servers, card images made global)")
        await self.conn.executescript(  # type: ignore[union-attr]
            """
            CREATE TRIGGER IF NOT EXISTS trg_wallet_sync
            AFTER UPDATE OF coins, bank, last_interest, bank_dep_ts ON members
            BEGIN
                UPDATE members SET coins=NEW.coins, bank=NEW.bank, last_interest=NEW.last_interest, bank_dep_ts=NEW.bank_dep_ts
                WHERE user_id=NEW.user_id AND guild_id != NEW.guild_id
                  AND (coins IS NOT NEW.coins OR bank IS NOT NEW.bank
                       OR last_interest IS NOT NEW.last_interest OR bank_dep_ts IS NOT NEW.bank_dep_ts);
            END;
            CREATE TRIGGER IF NOT EXISTS trg_wallet_new
            AFTER INSERT ON members
            WHEN EXISTS (SELECT 1 FROM members WHERE user_id=NEW.user_id AND guild_id != NEW.guild_id)
            BEGIN
                UPDATE members SET
                    coins=(SELECT coins FROM members WHERE user_id=NEW.user_id AND guild_id != NEW.guild_id LIMIT 1),
                    bank=(SELECT bank FROM members WHERE user_id=NEW.user_id AND guild_id != NEW.guild_id LIMIT 1),
                    last_interest=(SELECT last_interest FROM members WHERE user_id=NEW.user_id AND guild_id != NEW.guild_id LIMIT 1),
                    bank_dep_ts=(SELECT bank_dep_ts FROM members WHERE user_id=NEW.user_id AND guild_id != NEW.guild_id LIMIT 1)
                WHERE guild_id=NEW.guild_id AND user_id=NEW.user_id;
            END;
            """
        )
        await self.conn.commit()  # type: ignore[union-attr]

    async def _migrate(self) -> None:
        """بيضيف الأعمدة الجديدة لو قاعدة البيانات قديمة (من غير ما يمسح حاجة)."""
        new_cols = {
            "coins": "INTEGER NOT NULL DEFAULT 0",
            "rep": "INTEGER NOT NULL DEFAULT 0",
            "last_daily": "TEXT",
            "last_rep": "TEXT",
            "active_theme": "TEXT",
            "active_frame": "TEXT",
            "last_rob_ts": "INTEGER NOT NULL DEFAULT 0",
            "last_robbed_ts": "INTEGER NOT NULL DEFAULT 0",
            "last_decay": "TEXT",
            "max_stage": "INTEGER NOT NULL DEFAULT 0",
            "career_points": "INTEGER NOT NULL DEFAULT 0",   # نقاط مهام المهنة الحالية (بتتصفّر مع كل ترقية)
            "xp_bank": "INTEGER NOT NULL DEFAULT 0",         # XP زيادة محجوز لحد ما تخلّص مهام الترقية
            "last_career_done": "TEXT",                      # آخر يوم خلّص فيه مهمة
            "last_neglect": "TEXT",                          # آخر يوم اتخصم فيه بسبب التقصير
            "invites": "INTEGER NOT NULL DEFAULT 0",
            "bank": "INTEGER NOT NULL DEFAULT 0",            # الفلوس اللي في البنك (آمنة من السرقة وبتكسب فايدة)
            "last_interest": "TEXT",                         # آخر يوم اتحطت فيه فايدة
            "bank_dep_ts": "INTEGER NOT NULL DEFAULT 0",     # وقت آخر إيداع (للحد الأدنى للاحتفاظ)         # عدد الناس اللي دعاهم واتكافأ عليهم
        }
        existing = {r["name"] for r in await self.fetchall("PRAGMA table_info(members)")}
        for col, ddl in new_cols.items():
            if col not in existing:
                await self.execute(f"ALTER TABLE members ADD COLUMN {col} {ddl}")
        if "streak_day" not in existing:   # السلاسل القديمة تفضل زي ما هي
            await self.execute("ALTER TABLE members ADD COLUMN streak_day TEXT")
            await self.execute("UPDATE members SET streak_day=last_active")
        await self.execute(   # أول تشغيل: عشان إحصائيات «امبارح» متبقاش فاضية
            "INSERT OR IGNORE INTO streak_log (guild_id, user_id, day) "
            "SELECT guild_id, user_id, streak_day FROM members WHERE streak>0 AND streak_day IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM streak_log)"
        )
        await self._migrate_week_scheme()
        await self._migrate_global_wallet()
        existing = {r["name"] for r in await self.fetchall("PRAGMA table_info(shop_items)")}
        if "theme_key" not in existing:
            await self.execute("ALTER TABLE shop_items ADD COLUMN theme_key TEXT")
        if "code" not in existing:
            await self.execute("ALTER TABLE shop_items ADD COLUMN code TEXT")   # كود المنتج للإهداء (b @عضو الكود)
        await self.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_shop_code ON shop_items (guild_id, code COLLATE NOCASE)")
        existing = {r["name"] for r in await self.fetchall("PRAGMA table_info(shop_settings)")}
        if "defaults_seeded" not in existing:
            await self.execute("ALTER TABLE shop_settings ADD COLUMN defaults_seeded INTEGER NOT NULL DEFAULT 0")
        purchase_cols = {
            "status": "TEXT NOT NULL DEFAULT 'done'",
            "order_message_id": "INTEGER",
            "handled_by": "INTEGER",
        }
        existing = {r["name"] for r in await self.fetchall("PRAGMA table_info(shop_purchases)")}
        for col, ddl in purchase_cols.items():
            if col not in existing:
                await self.execute(f"ALTER TABLE shop_purchases ADD COLUMN {col} {ddl}")

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()

    async def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        assert self.conn
        cur = await self.conn.execute(sql, tuple(params))
        await self.conn.commit()
        return cur.rowcount

    async def fetchone(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
        assert self.conn
        async with self.conn.execute(sql, tuple(params)) as cur:
            return await cur.fetchone()

    async def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[aiosqlite.Row]:
        assert self.conn
        async with self.conn.execute(sql, tuple(params)) as cur:
            return await cur.fetchall()

    async def get_member(self, guild_id: int, user_id: int) -> aiosqlite.Row:
        await self.execute(
            "INSERT OR IGNORE INTO members (guild_id, user_id) VALUES (?, ?)",
            (guild_id, user_id),
        )
        row = await self.fetchone(
            "SELECT * FROM members WHERE guild_id=? AND user_id=?", (guild_id, user_id)
        )
        assert row
        return row

    async def execute_returning(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
        """بينفّذ UPDATE/INSERT ... RETURNING ويرجّع أول صف (أو None لو مفيش صف اتأثّر)."""
        assert self.conn
        async with self.conn.execute(sql, tuple(params)) as cur:
            rows = await cur.fetchall()
        await self.conn.commit()
        return rows[0] if rows else None

    async def _ledger_insert(
        self, guild_id: int, user_id: int, amount: int, balance_after: int,
        reason: str, ref_user: int | None, note: str,
    ) -> None:
        """بيسجّل حركة في ledger من غير commit (المنادي بيعمل commit). السجل للمراجعة بس: لو فشل مبيوقّفش العملية."""
        assert self.conn
        try:
            await self.conn.execute(
                "INSERT INTO ledger (guild_id, user_id, amount, balance_after, reason, ref_user, note, created_ts) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (guild_id, user_id, amount, balance_after, reason or "unknown", ref_user, note or None, int(time.time())),
            )
        except Exception:
            log.exception("Ledger insert failed (guild=%s user=%s amount=%s reason=%s)", guild_id, user_id, amount, reason)

    async def _bank_ledger_insert(self, guild_id: int, user_id: int, amount: int, bank_after: int, reason: str) -> None:
        """بيسجّل حركة في bank_ledger من غير commit (المنادي بيعمل commit). للمراجعة بس: لو فشل مبيوقّفش العملية."""
        assert self.conn
        try:
            await self.conn.execute(
                "INSERT INTO bank_ledger (guild_id, user_id, amount, bank_after, reason, created_ts) VALUES (?,?,?,?,?,?)",
                (guild_id, user_id, amount, bank_after, reason, int(time.time())),
            )
        except Exception:
            log.exception("Bank ledger insert failed (guild=%s user=%s amount=%s reason=%s)", guild_id, user_id, amount, reason)

    async def record_bank(self, guild_id: int, user_id: int, amount: int, bank_after: int, reason: str) -> None:
        """تسجيل حركة في رصيد البنك (deposit / withdraw / interest). amount بالسالب لو سحب."""
        if amount == 0:
            return
        await self._bank_ledger_insert(guild_id, user_id, amount, bank_after, reason)
        assert self.conn
        await self.conn.commit()

    async def record(
        self, guild_id: int, user_id: int, amount: int, balance_after: int, reason: str,
        *, ref_user: int | None = None, note: str = "",
    ) -> None:
        """تسجيل حركة اتعملت بـ SQL مباشر (مش من credit/debit). amount بالسالب لو خصم."""
        if amount == 0:
            return
        await self._ledger_insert(guild_id, user_id, amount, balance_after, reason, ref_user, note)
        assert self.conn
        await self.conn.commit()

    async def debit(
        self, guild_id: int, user_id: int, amount: int,
        *, reason: str = "debit", ref_user: int | None = None, note: str = "",
    ) -> bool:
        """خصم ذري: بينجح بس لو الرصيد كفاية. بيتسجّل في ledger بالسبب `reason`."""
        assert self.conn
        async with self.conn.execute(
            "UPDATE members SET coins = coins - ? WHERE guild_id=? AND user_id=? AND coins >= ? RETURNING coins",
            (amount, guild_id, user_id, amount),
        ) as cur:
            rows = await cur.fetchall()
        if rows and amount != 0:
            await self._ledger_insert(guild_id, user_id, -amount, rows[0]["coins"], reason, ref_user, note)
        await self.conn.commit()
        return bool(rows)

    async def credit(
        self, guild_id: int, user_id: int, amount: int,
        *, reason: str = "credit", ref_user: int | None = None, note: str = "",
    ) -> None:
        if amount == 0:
            return
        await self.get_member(guild_id, user_id)
        assert self.conn
        async with self.conn.execute(
            "UPDATE members SET coins = coins + ? WHERE guild_id=? AND user_id=? RETURNING coins",
            (amount, guild_id, user_id),
        ) as cur:
            rows = await cur.fetchall()
        if rows:
            await self._ledger_insert(guild_id, user_id, amount, rows[0]["coins"], reason, ref_user, note)
        await self.conn.commit()

    async def credit_treasury(self, guild_id: int, amount: int, *, reason: str = "tax", note: str = "") -> None:
        """الضرايب بتروح لحساب البوت (شوفه بـ /credits @البوت)."""
        if self.treasury_id and amount > 0:
            await self.credit(guild_id, self.treasury_id, amount, reason=reason, note=note)

    async def debit_treasury(self, guild_id: int, amount: int, *, reason: str = "tax_refund", note: str = "") -> None:
        """استرجاع ضريبة من حساب البوت (لو طلب اتلغى واتردّ كامل). لو الرصيد مش كفاية بنتجاهل."""
        if self.treasury_id and amount > 0:
            await self.debit(guild_id, self.treasury_id, amount, reason=reason, note=note)

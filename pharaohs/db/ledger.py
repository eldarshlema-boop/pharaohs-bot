"""سجل الفلوس الموحّد (ledger).

كل حركة في محفظة العضو (coins) بتتسجّل تلقائيًا من `Database.credit / debit` (وكام مكان بيعدّل مباشرة)
في جدول `ledger`: العضو، المبلغ (بالسالب لو خصم)، الرصيد بعد الحركة، السبب، وطرف تاني لو فيه.

السجل ده للمراجعة بس (/admin ledger) — الرصيد الحقيقي دايمًا في members.coins.
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

import aiosqlite

if TYPE_CHECKING:
    from pharaohs.db.database import Database

# كود السبب (بيتخزّن في الجدول)  ←  الاسم اللي بيظهر للأونر
LEDGER_REASONS: dict[str, str] = {
    "daily": "🎁 المكافأة اليومية",
    "mission": "📋 مكافأة مهمة",
    "promotion": "🏅 مكافأة ترقية",
    "badge": "🎖️ مكافأة شارة",
    "career_skip": "⏭️ تخطي مهام الترقية",
    "transfer_out": "💸 تحويل (مرسَل)",
    "transfer_in": "💰 تحويل (مستلَم)",
    "tax": "🏛️ ضريبة (لخزنة البوت)",
    "tax_refund": "↩️ استرجاع ضريبة",
    "duel_bet": "⚔️ رهان تحدي",
    "duel_win": "🏆 فوز في تحدي",
    "duel_refund": "↩️ رد رهان تحدي",
    "solo_bet": "🎮 رهان لعبة فردية",
    "solo_win": "🏆 ربح لعبة فردية",
    "solo_refund": "↩️ رد رهان لعبة فردية",
    "game_bet": "🎲 رهان",
    "group_bet": "👥 رهان لعبة جماعية",
    "group_win": "🏆 فوز في لعبة جماعية",
    "group_refund": "↩️ رد رهان لعبة جماعية",
    "shop_buy": "🛒 شراء من المتجر",
    "shop_refund": "↩️ رد فلوس المتجر",
    "box_prize": "📦 جايزة صندوق",
    "rob_victim": "🥷 اتسرق منه",
    "rob_thief": "🥷 سرقة ناجحة",
    "rob_fine_out": "🚔 غرامة سرقة (دفع)",
    "rob_fine_in": "🚔 غرامة سرقة (استلام)",
    "weekly_reward": "📅 جايزة الأسبوع",
    "draw_win": "🎟️ فوز بالسحب",
    "draw_refund": "↩️ رد تذاكر السحب",
    "birthday": "🎂 هدية عيد ميلاد",
    "event_fund": "🎉 تمويل فعالية",
    "event_prize": "🎉 جايزة فعالية",
    "event_refund": "↩️ رد جايزة فعالية",
    "ai_cost": "🤖 سؤال للذكاء الاصطناعي",
    "ai_refund": "↩️ رد سؤال AI",
    "bank_deposit": "🏦 إيداع في البنك",
    "bank_withdraw": "👛 سحب من البنك",
    "farm_buy": "🌱 مشتريات المزرعة",
    "farm_sell": "🌾 بيع محاصيل المزرعة",
    "invest_buy": "📈 شراء استثمار",
    "invest_sell": "💹 بيع استثمار",
    "invest_fee": "🏛️ رسوم استثمار (لخزنة البوت)",
    "admin_adjust": "🛠️ تعديل إداري",
    "credit": "➕ إضافة",
    "debit": "➖ خصم",
}


# سجل البنك: كود السبب ← الاسم اللي بيظهر للعضو
BANK_REASONS: dict[str, str] = {
    "deposit": "📥 إيداع",
    "withdraw": "📤 سحب",
    "interest": "📈 فايدة يومية",
}


def reason_label(reason: str) -> str:
    return LEDGER_REASONS.get(reason, reason or "—")


def format_ledger_line(row: aiosqlite.Row) -> str:
    """سطر واحد للحركة: وقتها، المبلغ، الرصيد بعدها، السبب، والطرف التاني."""
    amount = row["amount"]
    sign = "+" if amount > 0 else "−"
    parts = [
        f"<t:{row['created_ts']}:d> <t:{row['created_ts']}:T>",
        f"**{sign}{abs(amount):,}** ← `{row['balance_after']:,}`",
        reason_label(row["reason"]),
    ]
    if row["ref_user"]:
        parts.append(f"<@{row['ref_user']}>")
    if row["note"]:
        parts.append(f"({row['note']})")
    return " • ".join(parts)


def format_bank_line(row: aiosqlite.Row) -> str:
    """سطر واحد لحركة البنك: وقتها، المبلغ، رصيد البنك بعدها، والسبب."""
    amount = row["amount"]
    sign = "+" if amount > 0 else "−"
    return " • ".join([
        f"<t:{row['created_ts']}:d> <t:{row['created_ts']}:T>",
        f"**{sign}{abs(amount):,}** ← `{row['bank_after']:,}`",
        BANK_REASONS.get(row["reason"], row["reason"] or "—"),
    ])


async def fetch_bank_ledger(db: "Database", guild_id: int, user_id: int, limit: int = 10, offset: int = 0) -> list[aiosqlite.Row]:
    """آخر حركات البنك للعضو (الأحدث الأول)."""
    return await db.fetchall(
        "SELECT * FROM bank_ledger WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT ? OFFSET ?",
        (guild_id, user_id, limit, offset),
    )


async def count_bank_ledger(db: "Database", guild_id: int, user_id: int) -> int:
    row = await db.fetchone("SELECT COUNT(*) AS c FROM bank_ledger WHERE guild_id=? AND user_id=?", (guild_id, user_id))
    return int(row["c"]) if row else 0


async def interest_total(db: "Database", guild_id: int, user_id: int) -> int:
    """إجمالي الفايدة اللي العضو خدها (في فترة حفظ السجل)."""
    row = await db.fetchone(
        "SELECT COALESCE(SUM(amount), 0) AS s FROM bank_ledger WHERE guild_id=? AND user_id=? AND reason='interest'",
        (guild_id, user_id),
    )
    return int(row["s"]) if row else 0


async def fetch_ledger(db: "Database", guild_id: int, user_id: int, limit: int = 15, offset: int = 0) -> list[aiosqlite.Row]:
    """آخر حركات العضو (الأحدث الأول)."""
    return await db.fetchall(
        "SELECT * FROM ledger WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT ? OFFSET ?",
        (guild_id, user_id, limit, offset),
    )


async def count_ledger(db: "Database", guild_id: int, user_id: int) -> int:
    row = await db.fetchone("SELECT COUNT(*) AS c FROM ledger WHERE guild_id=? AND user_id=?", (guild_id, user_id))
    return int(row["c"]) if row else 0


async def net_since(db: "Database", guild_id: int, user_id: int, since_ts: int) -> int:
    """صافي حركة العضو من وقت معيّن (موجب = زاد، سالب = نقص)."""
    row = await db.fetchone(
        "SELECT COALESCE(SUM(amount), 0) AS s FROM ledger WHERE guild_id=? AND user_id=? AND created_ts>=?",
        (guild_id, user_id, since_ts),
    )
    return int(row["s"]) if row else 0


async def prune_ledger(db: "Database", keep_days: int) -> int:
    """بيمسح الحركات الأقدم من keep_days يوم. 0 = مفيش مسح. بيرجّع عدد الصفوف المتمسحة."""
    if keep_days <= 0:
        return 0
    cutoff = int(time.time()) - keep_days * 86400
    removed = await db.execute("DELETE FROM ledger WHERE created_ts < ?", (cutoff,))
    removed += await db.execute("DELETE FROM bank_ledger WHERE created_ts < ?", (cutoff,))
    return removed

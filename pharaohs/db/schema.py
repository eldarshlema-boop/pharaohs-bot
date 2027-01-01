"""مخطط الداتابيز (SQL) — الجداول الجديدة بتتضاف هنا (بتتعمل تلقائيًا للداتابيز القديمة)."""
from __future__ import annotations

GLOBAL_GID = 0   # «سيرفر» وهمي بيتخزّن فيه اللي مشترك بين كل السيرفرات (زي صورة الكارت)


# ═════════════════════════════ قاعدة البيانات ═════════════════════════════
SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS members (
    guild_id           INTEGER NOT NULL,
    user_id            INTEGER NOT NULL,
    xp                 INTEGER NOT NULL DEFAULT 0,
    messages           INTEGER NOT NULL DEFAULT 0,
    voice_minutes      INTEGER NOT NULL DEFAULT 0,
    helps              INTEGER NOT NULL DEFAULT 0,
    reactions          INTEGER NOT NULL DEFAULT 0,
    showcases          INTEGER NOT NULL DEFAULT 0,
    welcomes           INTEGER NOT NULL DEFAULT 0,
    missions_completed INTEGER NOT NULL DEFAULT 0,
    streak             INTEGER NOT NULL DEFAULT 0,
    best_streak        INTEGER NOT NULL DEFAULT 0,
    last_active        TEXT,
    streak_day         TEXT,
    coins              INTEGER NOT NULL DEFAULT 0,
    rep                INTEGER NOT NULL DEFAULT 0,
    last_daily         TEXT,
    last_rep           TEXT,
    active_theme       TEXT,
    last_rob_ts        INTEGER NOT NULL DEFAULT 0,
    last_robbed_ts     INTEGER NOT NULL DEFAULT 0,
    last_decay         TEXT,
    max_stage          INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_members_xp ON members (guild_id, xp DESC);

CREATE TABLE IF NOT EXISTS badges (
    guild_id  INTEGER NOT NULL,
    user_id   INTEGER NOT NULL,
    badge_key TEXT    NOT NULL,
    earned_at TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (guild_id, user_id, badge_key)
);

CREATE TABLE IF NOT EXISTS missions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    period     TEXT    NOT NULL,
    period_key TEXT    NOT NULL,
    stat       TEXT    NOT NULL,
    text       TEXT    NOT NULL,
    target     INTEGER NOT NULL,
    progress   INTEGER NOT NULL DEFAULT 0,
    reward     INTEGER NOT NULL,
    done       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_missions_lookup
    ON missions (guild_id, user_id, period, period_key);

CREATE TABLE IF NOT EXISTS afk (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    reason   TEXT,
    since    INTEGER NOT NULL,
    mentions INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS afk_missed (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    author_id  INTEGER NOT NULL,
    snippet    TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_afk_missed_user ON afk_missed (guild_id, user_id, id);

CREATE TABLE IF NOT EXISTS afk_account (
    user_id     INTEGER PRIMARY KEY,
    reason      TEXT,
    since       INTEGER NOT NULL,
    until_ts    INTEGER NOT NULL DEFAULT 0,
    mentions    INTEGER NOT NULL DEFAULT 0,
    block_pings INTEGER NOT NULL DEFAULT 1,
    tag_nick    INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS streak_nicks (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS streak_log (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    day      TEXT    NOT NULL,
    froze    INTEGER NOT NULL DEFAULT 0,
    is_new   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id, day)
);

CREATE TABLE IF NOT EXISTS streak_breaks (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    day      TEXT    NOT NULL,
    lost     INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id, day)
);

CREATE TABLE IF NOT EXISTS afk_nicks (
    guild_id      INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    original_nick TEXT,
    afk_nick      TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS ambassador_log (
    guild_id    INTEGER NOT NULL,
    helper_id   INTEGER NOT NULL,
    newcomer_id INTEGER NOT NULL,
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (guild_id, helper_id, newcomer_id)
);

CREATE TABLE IF NOT EXISTS shop_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id    INTEGER NOT NULL,
    name        TEXT    NOT NULL COLLATE NOCASE,
    description TEXT    NOT NULL DEFAULT '',
    price       INTEGER NOT NULL,
    kind        TEXT    NOT NULL,
    role_id     INTEGER,
    xp_amount   INTEGER NOT NULL DEFAULT 0,
    stock       INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_shop_name ON shop_items (guild_id, name);

CREATE TABLE IF NOT EXISTS shop_purchases (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    item_name  TEXT    NOT NULL,
    kind       TEXT    NOT NULL,
    price      INTEGER NOT NULL,
    status     TEXT    NOT NULL DEFAULT 'done',
    order_message_id INTEGER,
    handled_by INTEGER,
    created_at TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_shop_purchases_user ON shop_purchases (guild_id, user_id);

-- إعدادات كل سيرفر لوحده (رومات الإعلانات/الهلب/الشوكيس/أخبار البورصة ورولات صراحة وتحدي) من /setup
CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id INTEGER NOT NULL,
    key      TEXT    NOT NULL,
    value    TEXT    NOT NULL,
    PRIMARY KEY (guild_id, key)
);

CREATE TABLE IF NOT EXISTS shop_settings (
    guild_id          INTEGER PRIMARY KEY,
    orders_channel_id INTEGER
);

CREATE TABLE IF NOT EXISTS member_themes (
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    theme_key  TEXT    NOT NULL,
    bought_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (guild_id, user_id, theme_key)
);

CREATE TABLE IF NOT EXISTS weekly_xp (
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    week_key   TEXT    NOT NULL,
    xp         INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id, week_key)
);
CREATE INDEX IF NOT EXISTS idx_weekly_xp_rank ON weekly_xp (guild_id, week_key, xp DESC);

CREATE TABLE IF NOT EXISTS weekly_awards (
    guild_id   INTEGER NOT NULL,
    week_key   TEXT    NOT NULL,
    PRIMARY KEY (guild_id, week_key)
);

CREATE TABLE IF NOT EXISTS weekly_winners (
    guild_id   INTEGER NOT NULL,
    week_key   TEXT    NOT NULL,
    user_id    INTEGER NOT NULL,
    place      INTEGER NOT NULL,
    xp         INTEGER NOT NULL,
    PRIMARY KEY (guild_id, week_key, user_id)
);

CREATE TABLE IF NOT EXISTS invite_log (
    guild_id   INTEGER NOT NULL,
    invited_id INTEGER NOT NULL,
    inviter_id INTEGER NOT NULL,
    code       TEXT,
    rewarded   INTEGER NOT NULL DEFAULT 0,
    day        TEXT,
    PRIMARY KEY (guild_id, invited_id)
);
CREATE INDEX IF NOT EXISTS idx_invite_log_inviter ON invite_log (guild_id, inviter_id);

CREATE TABLE IF NOT EXISTS invite_links (
    guild_id INTEGER NOT NULL,
    code     TEXT    NOT NULL,
    owner_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, code)
);

CREATE TABLE IF NOT EXISTS birthdays (
    guild_id        INTEGER NOT NULL,
    user_id         INTEGER NOT NULL,
    month           INTEGER NOT NULL,
    day             INTEGER NOT NULL,
    last_gift_year  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS bot_locked_channels (
    guild_id   INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, channel_id)
);

CREATE TABLE IF NOT EXISTS chain (
    guild_id     INTEGER PRIMARY KEY,
    channel_id   INTEGER NOT NULL,
    last_user_id INTEGER NOT NULL DEFAULT 0,
    last_letter  TEXT NOT NULL DEFAULT '',
    last_text    TEXT NOT NULL DEFAULT '',
    count        INTEGER NOT NULL DEFAULT 0,
    record       INTEGER NOT NULL DEFAULT 0,
    status_id    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS member_titles (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    text     TEXT NOT NULL DEFAULT '',
    until_ts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS member_boosts (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    pct      INTEGER NOT NULL,
    until_ts INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS member_nicks (
    guild_id      INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    nick          TEXT NOT NULL,
    original_nick TEXT,
    until_ts      INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS member_frames (
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    frame_key  TEXT NOT NULL,
    PRIMARY KEY (guild_id, user_id, frame_key)
);

CREATE TABLE IF NOT EXISTS transfer_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id    INTEGER NOT NULL,
    sender_id   INTEGER NOT NULL,
    receiver_id INTEGER NOT NULL,
    amount      INTEGER NOT NULL,
    tax         INTEGER NOT NULL DEFAULT 0,
    created_ts  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS member_card_images (
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    image      BLOB,
    opacity    INTEGER NOT NULL DEFAULT 35,
    updated_ts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS member_shields (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    until_ts INTEGER NOT NULL,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS weekly_draws (
    guild_id  INTEGER NOT NULL,
    week_key  TEXT    NOT NULL,
    prize     INTEGER NOT NULL,
    drawn     INTEGER NOT NULL DEFAULT 0,
    winner_id INTEGER,
    entrants  INTEGER NOT NULL DEFAULT 0,
    tickets   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, week_key)
);

CREATE TABLE IF NOT EXISTS draw_tickets (
    guild_id INTEGER NOT NULL,
    week_key TEXT    NOT NULL,
    user_id  INTEGER NOT NULL,
    tickets  INTEGER NOT NULL DEFAULT 0,
    spent    INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, week_key, user_id)
);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id   INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL DEFAULT 0,
    name       TEXT    NOT NULL,
    prize      INTEGER NOT NULL,
    winners    INTEGER NOT NULL,
    end_ts     INTEGER NOT NULL,
    host_id    INTEGER NOT NULL,
    status     TEXT    NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS event_settings (
    guild_id   INTEGER PRIMARY KEY,
    channel_id INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS member_perks (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    perk     TEXT    NOT NULL,
    until_ts INTEGER NOT NULL DEFAULT 0,
    charges  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id, perk)
);

CREATE TABLE IF NOT EXISTS farm_state (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    xp       INTEGER NOT NULL DEFAULT 0,
    plots    INTEGER NOT NULL DEFAULT 4,
    PRIMARY KEY (guild_id, user_id)
);

CREATE TABLE IF NOT EXISTS farm_plots (
    guild_id   INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    idx        INTEGER NOT NULL,
    crop       TEXT,
    planted_ts INTEGER NOT NULL DEFAULT 0,
    ready_ts   INTEGER NOT NULL DEFAULT 0,
    watered    INTEGER NOT NULL DEFAULT 0,
    pest       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id, idx)
);

CREATE TABLE IF NOT EXISTS farm_items (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    kind     TEXT    NOT NULL,
    item     TEXT    NOT NULL,
    qty      INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id, kind, item)
);

CREATE TABLE IF NOT EXISTS event_funders (
    event_id  INTEGER PRIMARY KEY,
    funder_id INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS event_entries (
    event_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    PRIMARY KEY (event_id, user_id)
);

CREATE TABLE IF NOT EXISTS counting (
    guild_id     INTEGER PRIMARY KEY,
    channel_id   INTEGER NOT NULL,
    current      INTEGER NOT NULL DEFAULT 0,
    last_user_id INTEGER NOT NULL DEFAULT 0,
    record       INTEGER NOT NULL DEFAULT 0
);

-- سجل الفلوس الموحّد: كل حركة في محفظة العضو (amount بالسالب لو خصم) والرصيد بعدها
CREATE TABLE IF NOT EXISTS ledger (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id      INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    amount        INTEGER NOT NULL,
    balance_after INTEGER NOT NULL,
    reason        TEXT    NOT NULL,
    ref_user      INTEGER,
    note          TEXT,
    created_ts    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ledger_user ON ledger (guild_id, user_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_ledger_ts   ON ledger (created_ts);

-- سجل البنك: كل حركة في رصيد البنك (إيداع/سحب/فايدة) والرصيد بعدها (amount بالسالب لو سحب)
CREATE TABLE IF NOT EXISTS bank_ledger (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id    INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    amount      INTEGER NOT NULL,
    bank_after  INTEGER NOT NULL,
    reason      TEXT    NOT NULL,
    created_ts  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bank_ledger_user ON bank_ledger (guild_id, user_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_bank_ledger_ts   ON bank_ledger (created_ts);

-- معاني الاستيكرات (اتفهمت مرة بالـ AI وبتتحفظ عشان منعيدش الفهم كل مرة)
CREATE TABLE IF NOT EXISTS sticker_meanings (
    sticker_id INTEGER PRIMARY KEY,
    name       TEXT    NOT NULL,
    meaning    TEXT    NOT NULL,
    updated_ts INTEGER NOT NULL
);

-- بورصة الفراعنة: أسعار السوق (مشتركة)، تاريخ الأسعار، محفظة كل عضو، إحصائياته، الأخبار، وحالة المحرك
CREATE TABLE IF NOT EXISTS invest_market (
    asset      TEXT PRIMARY KEY,
    price      REAL NOT NULL,
    updated_ts INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS invest_history (
    asset TEXT NOT NULL,
    ts    INTEGER NOT NULL,
    price REAL NOT NULL,
    PRIMARY KEY (asset, ts)
);
CREATE INDEX IF NOT EXISTS idx_invest_hist_ts ON invest_history (ts);
CREATE TABLE IF NOT EXISTS invest_positions (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    asset    TEXT    NOT NULL,
    units    REAL    NOT NULL DEFAULT 0,
    cost     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id, asset)
);
CREATE TABLE IF NOT EXISTS invest_stats (
    guild_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    realized INTEGER NOT NULL DEFAULT 0,
    trades   INTEGER NOT NULL DEFAULT 0,
    fees     INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (guild_id, user_id)
);
CREATE TABLE IF NOT EXISTS invest_news (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ts     INTEGER NOT NULL,
    scope  TEXT    NOT NULL,
    asset  TEXT,
    text   TEXT    NOT NULL,
    impact REAL    NOT NULL,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS invest_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

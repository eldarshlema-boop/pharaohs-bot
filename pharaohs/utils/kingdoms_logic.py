"""قواعد لعبة الممالك (دوال نقية من غير ديسكورد ولا داتابيز، عشان تتختبر بسهولة).

الفكرة: كل عضو يبني مملكته من الصفر: موارد → مباني → جيش → حرب. الإنتاج بيتحسب بالوقت (من غير لوب في الخلفية).
"""
from __future__ import annotations

import math
import random
import time
from typing import Any

RES = ("gold", "food", "wood", "stone", "iron")
RES_AR = {"gold": "ذهب", "food": "قمح", "wood": "خشب", "stone": "حجر", "iron": "حديد"}
RES_EMOJI = {"gold": "🪙", "food": "🌾", "wood": "🪵", "stone": "🪨", "iron": "⛓️"}
START_RES = {"gold": 800, "food": 600, "wood": 400, "stone": 300, "iron": 100}
START_POP = 100
MAX_LEVEL = 10
BUILDERS = 2                  # عدد المباني اللي تتبني في نفس الوقت
MAX_TAX = 30

# key: (الاسم، إيموجي، الوصف، تكلفة المستوى 1، دقايق المستوى 1، بينتج إيه، معدل الإنتاج/ساعة عند مستوى 1)
BUILDINGS: dict[str, dict[str, Any]] = {
    "farm":     {"name": "المزرعة",  "emoji": "🌾", "desc": "بتنتج قمح لشعبك وجيشك",        "cost": {"wood": 60, "stone": 30, "gold": 40},               "mins": 1.0, "makes": "food",  "rate": 40},
    "lumber":   {"name": "المخشبة",  "emoji": "🪵", "desc": "بتنتج خشب للبناء والسلاح",      "cost": {"wood": 40, "stone": 20, "gold": 40},               "mins": 1.0, "makes": "wood",  "rate": 45},
    "quarry":   {"name": "المحجر",   "emoji": "🪨", "desc": "بينتج حجر للمباني والأسوار",    "cost": {"wood": 60, "gold": 60},                            "mins": 1.0, "makes": "stone", "rate": 35},
    "mine":     {"name": "المنجم",   "emoji": "⛓️", "desc": "بينتج حديد للجنود والحصار",     "cost": {"wood": 80, "stone": 60, "gold": 100},              "mins": 1.5, "makes": "iron",  "rate": 25},
    "market":   {"name": "السوق",    "emoji": "🏺", "desc": "بينتج ذهب ويقلّل عمولة التجارة", "cost": {"wood": 100, "stone": 80, "gold": 150},             "mins": 1.5, "makes": "gold",  "rate": 40},
    "house":    {"name": "البيوت",   "emoji": "🏠", "desc": "بتزوّد أقصى عدد للسكان",        "cost": {"wood": 80, "stone": 50, "gold": 60},               "mins": 1.0, "makes": None,    "rate": 0},
    "storage":  {"name": "المخزن",   "emoji": "🏛️", "desc": "بيزوّد سعة التخزين ويحمي الغنايم", "cost": {"wood": 100, "stone": 100, "gold": 80},           "mins": 1.5, "makes": None,    "rate": 0},
    "barracks": {"name": "الثكنة",   "emoji": "⚔️", "desc": "بتزوّد أقصى حجم للجيش",         "cost": {"wood": 120, "stone": 80, "iron": 40, "gold": 120}, "mins": 2.0, "makes": None,    "rate": 0},
    "wall":     {"name": "السور",    "emoji": "🧱", "desc": "+6% دفاع لكل مستوى لما حد يهاجمك", "cost": {"stone": 200, "wood": 80, "iron": 60, "gold": 150}, "mins": 3.0, "makes": None,    "rate": 0},
    "temple":   {"name": "المعبد",   "emoji": "🔱", "desc": "+4 سعادة لكل مستوى (بتزوّد الإنتاج)", "cost": {"stone": 150, "gold": 250, "wood": 80},       "mins": 3.0, "makes": None,    "rate": 0},
}
START_LEVELS = {k: (0 if k in ("wall", "temple") else 1) for k in BUILDINGS}

# key: (الاسم، هجوم، دفاع، حمل الغنايم، خانات الجيش، التكلفة، بيتغلب على مين)
UNITS: dict[str, dict[str, Any]] = {
    "infantry": {"name": "مشاة",  "emoji": "🛡️", "atk": 10, "def": 14, "carry": 20, "slots": 1, "cost": {"food": 30, "iron": 10, "gold": 20},                   "beats": "cavalry"},
    "archers":  {"name": "رماة",  "emoji": "🏹", "atk": 15, "def": 8,  "carry": 15, "slots": 1, "cost": {"wood": 35, "gold": 30},                              "beats": "infantry"},
    "cavalry":  {"name": "فرسان", "emoji": "🐎", "atk": 22, "def": 10, "carry": 45, "slots": 2, "cost": {"food": 70, "iron": 35, "gold": 70},                   "beats": "archers"},
    "siege":    {"name": "حصار",  "emoji": "🪓", "atk": 34, "def": 2,  "carry": 10, "slots": 3, "cost": {"wood": 90, "stone": 70, "iron": 45, "gold": 110},     "beats": ""},
}
COUNTER_BONUS = 0.4          # +40% لو الوحدة بتواجه اللي بتغلبه
WALL_PER_LEVEL = 0.06
SIEGE_WALL_IGNORE = 0.5      # الحصار بيتجاهل لحد 50% من السور

# حروب
NEW_SHIELD = 24 * 3600       # حماية المملكة الجديدة
RAIDED_SHIELD = 8 * 3600     # حماية بعد ما تتنهب
ATTACK_COOLDOWN = 15 * 60    # بين هجومين لنفس المهاجم
SAME_TARGET_COOLDOWN = 3 * 3600
MIN_ATTACK_SLOTS = 5
VAULT_SHARE = 0.20           # نسبة من سعة المخزن محمية من النهب

BASE_PRICE = {"food": 1.0, "wood": 1.5, "stone": 2.0, "iron": 3.5}   # سعر الوحدة بالذهب (بيتذبذب كل ساعة)


# ═════════════════════════════ المباني ═════════════════════════════
def build_cost(key: str, target_level: int) -> dict[str, int]:
    f = 1.65 ** (target_level - 1)
    return {r: max(5, int(round(v * f / 5)) * 5) for r, v in BUILDINGS[key]["cost"].items()}


def build_seconds(key: str, target_level: int) -> int:
    return int(BUILDINGS[key]["mins"] * 60 * (1.55 ** (target_level - 1)))


def rate_per_hour(key: str, level: int) -> float:
    return BUILDINGS[key]["rate"] * level * (1 + 0.1 * (level - 1)) if level > 0 else 0.0


def storage_cap(level: int) -> int:
    return int(1500 * 1.45 ** (max(1, level) - 1))


def pop_cap(level: int) -> int:
    return 100 + 100 * max(0, level)


def army_cap(level: int) -> int:
    return 60 + 60 * max(0, level)


def wall_bonus(level: int) -> float:
    return min(0.6, WALL_PER_LEVEL * level)


def happiness(tax: int, temple: int, starving: bool = False) -> int:
    return int(max(0, min(100, 70 - tax * 1.5 + temple * 4 - (30 if starving else 0))))


def prod_mult(hap: int) -> float:
    return 0.6 + 0.6 * hap / 100


# ═════════════════════════════ الجيش ═════════════════════════════
def army_slots(army: dict[str, int]) -> int:
    return sum(n * UNITS[u]["slots"] for u, n in army.items() if u in UNITS)


def army_power(army: dict[str, int], wall: int = 0) -> float:
    p = sum(n * (UNITS[u]["atk"] + UNITS[u]["def"]) / 2 for u, n in army.items() if u in UNITS)
    return p * (1 + wall_bonus(wall))


def train_cost(unit: str, n: int) -> dict[str, int]:
    return {r: v * n for r, v in UNITS[unit]["cost"].items()}


# ═════════════════════════════ الاقتصاد ═════════════════════════════
def levels_of(state: dict[str, Any]) -> dict[str, int]:
    return {k: int(v["level"]) for k, v in state["buildings"].items()}


def hourly(state: dict[str, Any], starving: bool = False) -> dict[str, float]:
    """صافي الإنتاج/ساعة لكل مورد (بعد الاستهلاك والرواتب)، بالسعادة الحالية."""
    lv = levels_of(state)
    k = state["k"]
    hap = happiness(k["tax"], lv["temple"], starving)
    mult = prod_mult(hap)
    out = {r: 0.0 for r in RES}
    for key, b in BUILDINGS.items():
        if b["makes"]:
            out[b["makes"]] += rate_per_hour(key, lv[key]) * mult
    pop = k["pop"]
    slots = army_slots(state["army"])
    out["gold"] += pop * (k["tax"] / 100) * 2.5
    out["gold"] -= sum(state["army"].values()) * 0.4
    out["food"] -= pop * 0.1 + slots * 0.15
    return out


def settle(state: dict[str, Any], now: float | None = None) -> list[str]:
    """بيحدّث المملكة لحد دلوقتي: بيخلّص المباني اللي جهزت وبيحسب الإنتاج. بيرجع رسايل أحداث (مبنى اتبنى، مجاعة...)."""
    now = now or time.time()
    k = state["k"]
    events: list[str] = []
    guard = 0
    while guard < 20:
        guard += 1
        ready = [(b["ready_ts"], key) for key, b in state["buildings"].items() if b["up_to"] and b["ready_ts"] and b["ready_ts"] <= now]
        t_end = min(ready)[0] if ready else now
        _accrue(state, max(0.0, t_end - k["last_tick"]), events)
        k["last_tick"] = max(k["last_tick"], t_end)
        if not ready:
            break
        _, key = min(ready)
        b = state["buildings"][key]
        b["level"], b["up_to"], b["ready_ts"] = b["up_to"], 0, 0
        events.append(f"✅ اكتمل بناء **{BUILDINGS[key]['name']}** (مستوى {b['level']})")
    k["last_tick"] = now
    return events


def _accrue(state: dict[str, Any], dt: float, events: list[str]) -> None:
    if dt <= 0:
        return
    k = state["k"]
    lv = levels_of(state)
    hours = min(dt, 48 * 3600) / 3600       # أقصى 48 ساعة غياب بتتحسب
    rates = hourly(state)
    cap = storage_cap(lv["storage"])
    for r in RES:
        cur = k[r]
        gain = rates[r] * hours
        if r == "food" and cur + gain < 0:
            k[r] = 0.0
            _starve(state, hours, events)
        elif gain >= 0:
            # الذهب = فلوس المحفظة، فمش محدود بسعة المخزن (باقي الموارد محدودة)
            k[r] = cur + gain if r == "gold" else (cur if cur >= cap else min(cap, cur + gain))
        else:
            k[r] = max(0.0, cur + gain)
            if r == "gold" and cur + gain < 0:
                _desert(state, events)
    # نمو السكان
    cap_p = pop_cap(lv["house"])
    if k["food"] > 0 and k["pop"] < cap_p:
        k["pop"] = min(cap_p, k["pop"] * math.exp(0.03 * hours) + 0.5 * hours)


def _starve(state: dict[str, Any], hours: float, events: list[str]) -> None:
    k = state["k"]
    k["pop"] = max(10.0, k["pop"] * math.exp(-0.04 * hours))
    for u in state["army"]:
        state["army"][u] = int(state["army"][u] * math.exp(-0.03 * hours))
    msg = "⚠️ مجاعة! القمح خلص والسكان والجيش بيقلّوا. زوّد المزارع أو قلّل الجيش."
    if msg not in events:
        events.append(msg)


def _desert(state: dict[str, Any], events: list[str]) -> None:
    for u in state["army"]:
        state["army"][u] = int(state["army"][u] * 0.9)
    msg = "⚠️ الذهب مكفاش رواتب الجيش، فيه جنود هربوا!"
    if msg not in events:
        events.append(msg)


# ═════════════════════════════ القوة والثروة ═════════════════════════════
def price_mult(res: str, ts: float | None = None) -> float:
    """مؤشر سعر السوق: بيتغير كل ساعة بشكل ثابت لكل المملكات (±25%)."""
    h = int((ts or time.time()) // 3600)
    return 1 + 0.25 * math.sin(h * 0.9 + sum(map(ord, res)) * 1.7) * math.cos(h * 0.23 + len(res))


def market_fee(market_level: int) -> float:
    return max(0.02, 0.12 - 0.01 * market_level)


def buy_price(res: str, market_level: int, ts: float | None = None) -> float:
    return BASE_PRICE[res] * price_mult(res, ts) * (1 + market_fee(market_level))


def sell_price(res: str, market_level: int, ts: float | None = None) -> float:
    return BASE_PRICE[res] * price_mult(res, ts) * (1 - market_fee(market_level))


def wealth(state: dict[str, Any]) -> int:
    k = state["k"]
    return int(k["gold"] + sum(k[r] * BASE_PRICE[r] for r in RES if r != "gold"))


def total_power(state: dict[str, Any]) -> int:
    return int(army_power(state["army"], levels_of(state)["wall"]))


# ═════════════════════════════ المعركة ═════════════════════════════
def _composition(army: dict[str, int]) -> dict[str, float]:
    tot = sum(army.values()) or 1
    return {u: n / tot for u, n in army.items()}


def battle(att: dict[str, int], dfn: dict[str, int], wall: int, def_pop: float, rng: random.Random | None = None) -> dict[str, Any]:
    """بيحسم معركة واحدة. المهاجم عنده كل جيشه المختار، المدافع كل جيشه + سور + ميليشيا من الشعب."""
    rng = rng or random.Random()
    dcomp, acomp = _composition(dfn), _composition(att)
    a_pow = 0.0
    for u, n in att.items():
        s = UNITS[u]
        bonus = 1 + COUNTER_BONUS * dcomp.get(s["beats"], 0.0) if s["beats"] else 1.0
        a_pow += n * s["atk"] * bonus
    d_raw = 0.0
    for u, n in dfn.items():
        s = UNITS[u]
        bonus = 1 + COUNTER_BONUS * acomp.get(s["beats"], 0.0) if s["beats"] else 1.0
        d_raw += n * s["def"] * bonus
    siege_share = (att.get("siege", 0) * UNITS["siege"]["atk"]) / a_pow if a_pow else 0.0
    wall_eff = wall_bonus(wall) * (1 - SIEGE_WALL_IGNORE * min(1.0, siege_share * 2))
    d_pow = (d_raw + 60 + def_pop * 0.1) * (1 + wall_eff)
    a_roll = a_pow * rng.uniform(0.92, 1.08)
    d_roll = d_pow * rng.uniform(0.92, 1.08)
    win = a_roll > d_roll
    r = min(a_roll, d_roll) / max(a_roll, d_roll, 1e-9)
    loser_rate = max(0.5, min(0.9, 0.5 + 0.4 * (1 - r)))
    winner_rate = 0.4 * r * r
    a_rate, d_rate = (winner_rate, loser_rate) if win else (loser_rate, winner_rate)
    return {
        "win": win, "ratio": r, "a_power": int(a_pow), "d_power": int(d_pow),
        "a_losses": {u: min(n, int(round(n * a_rate))) for u, n in att.items()},
        "d_losses": {u: min(n, int(round(n * d_rate))) for u, n in dfn.items()},
        "a_rate": a_rate, "d_rate": d_rate,
    }


def calc_loot(def_res: dict[str, float], def_storage_lv: int, survivors: dict[str, int], ratio: float, a_power: int, d_power: int) -> dict[str, int]:
    """الغنايم: نسبة من اللي فوق «الخزنة المحمية»، بحدّ حمل الجنود الناجين، وبتقل لو بتضرب حد أضعف منك بكتير."""
    frac = 0.18 + 0.12 * (1 - ratio)
    scale = max(0.2, min(1.0, (d_power / max(1, a_power)) * 1.5))
    vault = storage_cap(def_storage_lv) * VAULT_SHARE
    avail = {r: max(0.0, def_res[r] - vault) * frac * scale for r in RES}
    carry = sum(n * UNITS[u]["carry"] for u, n in survivors.items())
    tot = sum(avail.values())
    k = min(1.0, carry / tot) if tot > 0 else 0.0
    return {r: int(v * k) for r, v in avail.items() if int(v * k) > 0}


def prestige_gain(a_power: int, d_power: int) -> tuple[int, int, int]:
    """(مكسب الفايز، خسارة الخاسر، خسارة المهاجم لو فشل)."""
    gain = int(20 + 30 * min(1.5, d_power / max(1, a_power)))
    return gain, max(1, int(gain * 0.4)), 8


def can_attack(att: dict[str, Any], dfn: dict[str, Any], last_vs_target: int, now: float | None = None) -> str | None:
    """بيرجع سبب المنع، أو None لو الهجوم مسموح."""
    now = now or time.time()
    if att["id"] == dfn["id"]:
        return "مينفعش تهاجم مملكتك 😅"
    if dfn["shield_until"] > now:
        left = int(dfn["shield_until"] - now)
        return f"مملكة **{dfn['name']}** تحت الحماية لسه {fmt_time(left)}."
    if now - att["last_attack_ts"] < ATTACK_COOLDOWN:
        return f"جيشك بيرتاح، استنى {fmt_time(int(ATTACK_COOLDOWN - (now - att['last_attack_ts'])))}."
    if last_vs_target and now - last_vs_target < SAME_TARGET_COOLDOWN:
        return f"هاجمت المملكة دي من شوية، استنى {fmt_time(int(SAME_TARGET_COOLDOWN - (now - last_vs_target)))}."
    return None


def fmt_time(sec: int) -> str:
    sec = max(0, int(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    if h:
        return f"{h} ساعة و{m} دقيقة" if m else f"{h} ساعة"
    if m:
        return f"{m} دقيقة"
    return f"{s} ثانية"


def fmt_num(n: float) -> str:
    n = int(n)
    if abs(n) >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if abs(n) >= 10_000:
        return f"{n / 1000:.1f}K"
    return f"{n:,}"


# ═════════════════════════════ عمليات اللاعب (على state بعد settle) ═════════════════════════════
Result = tuple[bool, str]


def cost_str(cost: dict[str, int]) -> str:
    return " ".join(f"{RES_EMOJI[r]}{fmt_num(v)}" for r, v in cost.items())


def missing(k: dict[str, Any], cost: dict[str, int]) -> dict[str, int]:
    return {r: int(math.ceil(v - k[r])) for r, v in cost.items() if k[r] < v}


def _pay(k: dict[str, Any], cost: dict[str, int]) -> None:
    for r, v in cost.items():
        k[r] -= v


def try_build(state: dict[str, Any], key: str, now: float | None = None) -> Result:
    now = now or time.time()
    if key not in BUILDINGS:
        return False, "المبنى ده مش موجود."
    b = state["buildings"][key]
    if b["up_to"]:
        return False, f"**{BUILDINGS[key]['name']}** بيتبني بالفعل."
    if sum(1 for x in state["buildings"].values() if x["up_to"]) >= BUILDERS:
        return False, f"العمال مشغولين: أقصى {BUILDERS} مباني في نفس الوقت."
    if b["level"] >= MAX_LEVEL:
        return False, f"**{BUILDINGS[key]['name']}** وصل أقصى مستوى 👑"
    target = b["level"] + 1
    cost = build_cost(key, target)
    lack = missing(state["k"], cost)
    if lack:
        return False, "ناقصك: " + cost_str(lack)
    _pay(state["k"], cost)
    secs = build_seconds(key, target)
    b["up_to"], b["ready_ts"] = target, now + secs
    return True, f"🏗️ بدأ تطوير **{BUILDINGS[key]['name']}** لمستوى {target} (يخلص بعد {fmt_time(secs)})"


def try_train(state: dict[str, Any], unit: str, n: int) -> Result:
    if unit not in UNITS or n <= 0:
        return False, "كمية غير صالحة."
    s = UNITS[unit]
    lv = levels_of(state)
    free = army_cap(lv["barracks"]) - army_slots(state["army"])
    if n * s["slots"] > free:
        return False, f"الثكنة مش هتشيل: متاح **{max(0, free // s['slots'])}** {s['name']} بس. طوّر الثكنة 🏰"
    cost = train_cost(unit, n)
    lack = missing(state["k"], cost)
    if lack:
        return False, "ناقصك: " + cost_str(lack)
    _pay(state["k"], cost)
    state["army"][unit] += n
    return True, f"{s['emoji']} اتدرّب **{fmt_num(n)}** {s['name']} (التكلفة {cost_str(cost)})"


def try_trade(state: dict[str, Any], side: str, res: str, n: int, ts: float | None = None) -> Result:
    if res not in BASE_PRICE or n <= 0 or side not in ("buy", "sell"):
        return False, "عملية غير صالحة."
    k = state["k"]
    ml = levels_of(state)["market"]
    if side == "buy":
        price = buy_price(res, ml, ts)
        cap = storage_cap(levels_of(state)["storage"])
        room = int(cap - k[res])
        if room <= 0:
            return False, "المخزن مليان! طوّر المخزن أو اصرف الموارد."
        n = min(n, room)
        cost = int(math.ceil(n * price))
        if k["gold"] < cost:
            return False, f"ناقصك {fmt_num(cost - k['gold'])} 🪙"
        k["gold"] -= cost
        k[res] += n
        return True, f"🏺 اشتريت **{fmt_num(n)}** {RES_EMOJI[res]} {RES_AR[res]} بـ {fmt_num(cost)} 🪙"
    if k[res] < n:
        return False, f"معاك {RES_AR[res]} {fmt_num(k[res])} بس."
    gain = int(n * sell_price(res, ml, ts))
    k[res] -= n
    k["gold"] += gain
    return True, f"🏺 بعت **{fmt_num(n)}** {RES_EMOJI[res]} {RES_AR[res]} وخدت {fmt_num(gain)} 🪙"


def try_tax(state: dict[str, Any], tax: int) -> Result:
    if not 0 <= tax <= MAX_TAX:
        return False, "نسبة غير صالحة."
    state["k"]["tax"] = tax
    return True, f"🏛️ الضريبة بقت **{tax}%**"


def apply_war(att: dict[str, Any], dfn: dict[str, Any], send_pct: int, rng: random.Random | None = None, now: float | None = None) -> dict[str, Any] | str:
    """بينفّذ هجوم كامل على الحالتين (بعد settle لكل واحدة). بيرجع تقرير المعركة أو سبب الرفض كنص."""
    now = now or time.time()
    sent = {u: int(n * send_pct / 100) for u, n in att["army"].items() if n > 0}
    sent = {u: n for u, n in sent.items() if n > 0}
    if army_slots(sent) < MIN_ATTACK_SLOTS:
        return f"لازم تبعت جيش لا يقل عن **{MIN_ATTACK_SLOTS}** خانات (دلوقتي {army_slots(sent)}). درّب جنود أكتر 🛡️"
    d_lv = levels_of(dfn)
    res = battle(sent, {u: n for u, n in dfn["army"].items() if n > 0}, d_lv["wall"], dfn["k"]["pop"], rng)
    for u, n in res["a_losses"].items():
        att["army"][u] -= n
    for u, n in res["d_losses"].items():
        dfn["army"][u] -= n
    ak, dk = att["k"], dfn["k"]
    gain, lose, fail = prestige_gain(res["a_power"], res["d_power"])
    loot: dict[str, int] = {}
    if res["win"]:
        survivors = {u: n - res["a_losses"][u] for u, n in sent.items()}
        loot = calc_loot({r: dk[r] for r in RES}, d_lv["storage"], survivors, res["ratio"], res["a_power"], res["d_power"])
        for r, v in loot.items():
            dk[r] -= v
            ak[r] += v
        ak["prestige"] += gain
        dk["prestige"] = max(0, dk["prestige"] - lose)
        ak["wins"] += 1
        dk["losses"] += 1
        ak["looted"] += sum(loot.values())
        dk["shield_until"] = max(dk["shield_until"], now + RAIDED_SHIELD)
        pa, pd = gain, -min(lose, dk["prestige"] + lose)
    else:
        ak["prestige"] = max(0, ak["prestige"] - fail)
        dk["prestige"] += lose
        ak["losses"] += 1
        dk["wins"] += 1
        pa, pd = -fail, lose
    ak["last_attack_ts"] = now
    ak["shield_until"] = 0   # الهجوم بيكسر حماية المهاجم
    return {**res, "sent": sent, "loot": loot, "prestige_a": pa, "prestige_d": pd,
            "a_lost": sum(res["a_losses"].values()), "d_lost": sum(res["d_losses"].values()),
            "a_sent": sum(sent.values()), "d_before": sum(res["d_losses"].values()) + sum(dfn["army"].values())}

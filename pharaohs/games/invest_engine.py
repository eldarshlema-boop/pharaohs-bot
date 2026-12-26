"""محرك البورصة (دوال نقية من غير ديسكورد): حركة الأسعار والأخبار. الكوج بيستخدمه ويحفظ النتيجة في الداتابيز."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from pharaohs.config.invest import (
    ASSET_MAP, ASSET_NEWS, ASSETS, COUNTRY_NEWS, GLOBAL_NEWS, INVEST_NEWS_CHANCE, INVEST_NEWS_GLOBAL_SHARE,
    INVEST_TICK_MINUTES, MARKET_DRIFT_MULT, MARKET_MOOD_WEIGHT, MARKET_VOL_MULT, PRICE_MAX_RATIO, PRICE_MIN_RATIO,
    Asset, News,
)

TICKS_PER_DAY = max(1.0, 1440.0 / max(1, INVEST_TICK_MINUTES))
MAX_NEWS_MOVE = 0.15   # أقصى حركة بسبب خبر واحد (±15%)


@dataclass
class NewsItem:
    text: str
    scope: str                       # asset | global
    asset: str | None                # السوق الأساسي (None للخبر العالمي)
    impact: float                    # التأثير الأساسي (للعالمي: متوسط على الدول)
    changes: dict[str, float] = field(default_factory=dict)   # asset key ← نسبة التغيير اللي اتطبّقت فعلًا


def clamp_price(asset: Asset, price: float) -> float:
    return min(max(price, asset.base * PRICE_MIN_RATIO), asset.base * PRICE_MAX_RATIO)


def step_prices(prices: dict[str, float], mood: float, rnd: random.Random) -> tuple[dict[str, float], float]:
    """تحديث واحد للأسعار: اتجاه + عشوائية + مزاج السوق العام. بيرجّع (الأسعار الجديدة، المزاج الجديد)."""
    mood = max(-3.0, min(3.0, 0.95 * mood + rnd.gauss(0, 0.15)))
    out: dict[str, float] = {}
    for a in ASSETS:
        p = prices.get(a.key, a.base)
        vol = a.daily_vol * MARKET_VOL_MULT
        sigma = vol / math.sqrt(TICKS_PER_DAY)
        mu = (a.daily_drift * MARKET_DRIFT_MULT - 0.5 * vol * vol) / TICKS_PER_DAY
        ret = mu + sigma * (rnd.gauss(0, 1) + a.beta * mood * MARKET_MOOD_WEIGHT)
        r = p / a.base   # شدّ ناعم لو السعر بعد جدًا عن الأساسي
        if r > PRICE_MAX_RATIO * 0.6:
            ret -= 0.002 * (r - PRICE_MAX_RATIO * 0.6)
        elif r < PRICE_MIN_RATIO * 3:
            ret += 0.002 * (PRICE_MIN_RATIO * 3 - r)
        out[a.key] = clamp_price(a, p * math.exp(ret))
    return out, mood


def _pick(items: list[News], rnd: random.Random) -> News:
    return rnd.choices(items, weights=[n.weight for n in items])[0]


def _apply(prices: dict[str, float], key: str, pct: float) -> float:
    """بيطبّق تغيير نسبي على سعر، ويرجّع النسبة الفعلية بعد حدود الأمان."""
    a = ASSET_MAP[key]
    pct = max(-MAX_NEWS_MOVE, min(MAX_NEWS_MOVE, pct))
    old = prices[key]
    new = clamp_price(a, old * (1 + pct))
    prices[key] = new
    return new / old - 1


def make_news(prices: dict[str, float], rnd: random.Random, *, force: bool = False) -> NewsItem | None:
    """احتمال خبر جديد في التحديث ده. بيعدّل `prices` مباشرة. بيرجّع الخبر أو None."""
    if not force and rnd.random() >= INVEST_NEWS_CHANCE:
        return None
    if rnd.random() < INVEST_NEWS_GLOBAL_SHARE:
        g = rnd.choice(GLOBAL_NEWS)
        u = rnd.random()
        changes: dict[str, float] = {}
        for a in ASSETS:
            rng = g.effects.get(a.kind)
            if rng:
                changes[a.key] = _apply(prices, a.key, rng[0] + (rng[1] - rng[0]) * u)
        country = [v for k, v in changes.items() if ASSET_MAP[k].kind == "country"]
        impact = sum(country) / len(country) if country else 0.0
        return NewsItem(g.text, "global", None, impact, changes)
    a = rnd.choice(ASSETS)
    pool = COUNTRY_NEWS if a.kind == "country" else ASSET_NEWS.get(a.kind, COUNTRY_NEWS)
    n = _pick(pool, rnd)
    pct = rnd.uniform(min(n.lo, n.hi), max(n.lo, n.hi))
    real = _apply(prices, a.key, pct)
    return NewsItem(n.text.format(name=a.name), "asset", a.key, real, {a.key: real})


def custom_news(prices: dict[str, float], key: str, pct: float, text: str) -> NewsItem:
    real = _apply(prices, key, pct)
    return NewsItem(text, "asset", key, real, {key: real})

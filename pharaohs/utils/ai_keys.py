"""مجمّع مفاتيح الـ AI: بيشتغل بمفتاح واحد لحد ما يخلص (حد/كوتا/غلط)، وبعدها بينقل للّي بعده، وهكذا بالترتيب.

- المفتاح رقم 1 هو الأساسي: أول ما يخلص بنكمّل بالتاني، ولما يفك (انتهت فترة الإيقاف) بيرجع هو الأول تاني.
- الإيقاف بيزيد تدريجيًا لو المفتاح فضل بيفشل ورا بعض: ٦٠ث ← ٥د ← ٣٠د ← ساعتين. ولو الخطأ كوتا/رصيد خلص: ساعة.
- مفتاح غلط/منتهي (401/403) بيتقفل لحد الريستارت.
- لو كل المفاتيح خلصت: pick() بترجّع None، والبوت مبيردّش خالص (من غير رسالة خطأ للأعضاء).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from pharaohs.logsetup import log

_BACKOFF = (60, 300, 1800, 7200)   # ثواني الإيقاف على كل فشل متتالي للمفتاح
QUOTA_PAUSE = 3600                 # كوتا/رصيد خلص
DEAD = 10 ** 9                     # مفتاح غلط: متوقف لحد الريستارت


class AllKeysExhausted(RuntimeError):
    """كل مفاتيح الـ AI واقفة دلوقتي."""


@dataclass
class _Key:
    value: str
    until: float = 0.0     # واقف لحد الوقت ده (monotonic)
    fails: int = 0         # فشل متتالي
    dead: bool = False
    last_err: str = ""
    source: str = "env"     # env = من .env، panel = اتضاف من لوحة التحكم
    reason: str = ""        # rate = ضغط/حد الدقيقة، quota = كوتا يومية/رصيد، auth = مفتاح مرفوض
    removed: bool = False   # اتشال من اللوحة (بنسيب مكانه عشان أرقام الطلبات الشغالة متتلخبطش)

    @property
    def tail(self) -> str:
        return self.value[-4:]


class KeyPool:
    def __init__(self, keys: list[str]) -> None:
        self.keys = [_Key(k) for k in keys]
        self._alerted = False   # تنبيه «كلهم خلصوا» اتبعت مرة (بيتصفّر أول ما أي مفتاح يشتغل)

    def __len__(self) -> int:
        return len(self.keys)

    def pick(self, exclude: set[int] | None = None) -> int | None:
        """أول مفتاح متاح بالترتيب (مش واقف ومش في exclude)، أو None لو مفيش."""
        now = time.monotonic()
        for i, k in enumerate(self.keys):
            if k.removed or k.dead or now < k.until or (exclude and i in exclude):
                continue
            return i
        return None

    def exhausted(self) -> bool:
        return self.pick() is None

    def next_ready_in(self) -> float | None:
        """0 لو في مفتاح جاهز دلوقتي، أو عدد الثواني لحد ما أقرب مفتاح يفك، أو None لو مفيش أي مفتاح هيفك (كلهم غلط/متشالين)."""
        now = time.monotonic()
        waits = [max(0.0, k.until - now) for k in self.keys if not k.dead and not k.removed]
        return min(waits) if waits else None

    def reset(self) -> int:
        """بيفك كل المفاتيح الواقفة (وبيرجّع المفاتيح اللي اتقفلت كغلط عشان تتجرّب تاني). بيرجّع عددها."""
        n = 0
        for k in self.keys:
            if not k.removed and (k.dead or k.until > time.monotonic() or k.fails):
                n += 1
            k.dead, k.until, k.fails = False, 0.0, 0
        self._alerted = False
        return n

    def ok(self, i: int) -> None:
        k = self.keys[i]
        if k.fails:
            log.info("AI key #%d (…%s) رجع يشتغل", i + 1, k.tail)
        k.fails, k.until, k.last_err = 0, 0.0, ""
        self._alerted = False

    def fail(self, i: int, *, auth: bool = False, quota: bool = False, err: Exception | None = None) -> None:
        k = self.keys[i]
        k.last_err = str(err)[:200] if err else ""
        if not auth and not k.dead and time.monotonic() < k.until:
            return   # المفتاح واقف أصلًا: ده فشل طلب كان شغّال وقت الوقفة (نفس الحادثة)، منزوّدش الوقفة عليه
        k.reason = "auth" if auth else ("quota" if quota else "rate")
        if auth:
            k.dead = True
            log.error("AI key #%d (…%s) غلط أو منتهي: اتقفل لحد الريستارت، ومكمّلين بالباقي", i + 1, k.tail)
        else:
            k.fails += 1
            pause = QUOTA_PAUSE if quota else _BACKOFF[min(k.fails - 1, len(_BACKOFF) - 1)]
            k.until = time.monotonic() + pause
            nxt = self.pick()
            log.warning("AI key #%d (…%s) وصل لحده%s: واقف %d ثانية، %s", i + 1, k.tail, " (كوتا)" if quota else "", pause,
                        f"بننقل للمفتاح #{nxt + 1}" if nxt is not None else "ومفيش مفتاح تاني متاح")
        if self.exhausted() and not self._alerted:
            self._alerted = True
            log.error("كل مفاتيح الـ AI (%d) واقفة: البوت مش هيردّ بالـ AI لحد ما واحد يرجع.\n%s", len(self.status()), self.explain())

    def explain(self) -> str:
        """سطر لكل مفتاح: ليه واقف ومتى هيرجع (للتنبيه ولوحة التحكم)."""
        names = {"rate": "ضغط/حد الدقيقة", "quota": "الكوتا اليومية أو الرصيد خلص", "auth": "المفتاح مرفوض (غلط أو متعطّل)"}
        lines = []
        for k in self.status():
            if k["state"] == "ready":
                lines.append(f"#{k['n']} …{k['tail']}: جاهز")
                continue
            why = names.get(self.keys[k["id"]].reason, "واقف")
            when = "لحد الريستارت أو إعادة التفعيل من اللوحة" if k["state"] == "dead" else f"يرجع بعد حوالي {max(1, round(k['resume_in'] / 60))} د"
            lines.append(f"#{k['n']} …{k['tail']}: {why}، {when}")
        hint = ("لو السبب كوتا: استنى تجديدها، أو ضيف مفتاح من حساب/مشروع جوجل تاني (مفاتيح نفس المشروع بتشترك في نفس الكوتا)."
                if any(self.keys[k["id"]].reason == "quota" for k in self.status() if k["state"] != "ready") else "")
        return "\n".join(lines + ([hint] if hint else []))

    def add(self, value: str, source: str = "panel") -> int:
        """بيضيف مفتاح جديد في الآخر (أولويته الأخيرة). بيرفع ValueError لو مكرر."""
        if any(k.value == value and not k.removed for k in self.keys):
            raise ValueError("duplicate")
        self.keys.append(_Key(value, source=source))
        self._alerted = False
        return len(self.keys) - 1

    def remove(self, i: int) -> str:
        """بيشيل أي مفتاح (من .env أو من اللوحة) من التشغيل الحالي، وبيرجّع قيمته عشان يتحفظ إنه اتشال."""
        if not 0 <= i < len(self.keys) or self.keys[i].removed:
            raise ValueError("not removable")
        self.keys[i].removed = True
        return self.keys[i].value

    def panel_values(self) -> list[str]:
        return [k.value for k in self.keys if k.source == "panel" and not k.removed]

    def has_any(self) -> bool:
        return any(not k.removed for k in self.keys)

    def status(self) -> list[dict]:
        """حالة كل مفتاح (للوحة التحكم/الأونر): بدون أي جزء من المفتاح غير آخر 4 حروف."""
        now = time.monotonic()
        out = []
        for i, k in enumerate(self.keys):
            if k.removed:
                continue
            state = "dead" if k.dead else ("cooldown" if now < k.until else "ready")
            out.append({"n": len(out) + 1, "id": i, "tail": k.tail, "state": state, "source": k.source,
                        "resume_in": 0 if state != "cooldown" else int(k.until - now), "fails": k.fails})
        return out


# ───── حفظ المفاتيح اللي بتتضاف من اللوحة (في ملف جنب الداتابيز، مش جواها: النسخ الاحتياطي بيتبعت للأونر على ديسكورد) ─────
_KEY_RE = re.compile(r"^[\x21-\x7e]{20,300}$")


def valid_key_format(value: str) -> bool:
    return bool(_KEY_RE.match(value))


def key_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def load_removed(path: Path) -> set[str]:
    """بصمات المفاتيح اللي اتشالت من اللوحة (بنحفظ البصمة مش المفتاح)، عشان مفتاح لسه في .env ميرجعش بعد الريستارت."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {h for h in data.get("removed", []) if isinstance(h, str)}
    except (OSError, ValueError, AttributeError):
        return set()


def save_removed(path: Path, hashes: set[str]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"removed": sorted(hashes)}), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def load_extra(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [k for k in data.get("keys", []) if isinstance(k, str) and valid_key_format(k)]
    except (OSError, ValueError, AttributeError):
        return []


def save_extra(path: Path, keys: list[str]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"keys": keys}), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)

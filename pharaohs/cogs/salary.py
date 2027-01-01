"""نظام رواتب الإدارة: كل سيرفر بيعرّف رتبه بكلام عادي، والراتب بيتحسب على الشغل، والكشف بينزل كل أسبوع في روم.

المكان: pharaohs/cogs/salary.py
بيستخدم مفاتيح Gemini العادية اللي في .env. (SALARY_AI_URL/KEY/MODEL اختياريين).
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import aiohttp
import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands, tasks

log = logging.getLogger(__name__)

DB_FILE = os.getenv("SALARY_DB", "salary.db")

try:
    from zoneinfo import ZoneInfo
    TZ: Any = ZoneInfo("Africa/Cairo")
except Exception:
    TZ = timezone(timedelta(hours=2))

METRICS = {
    "messages": "رسالة",
    "voice_hours": "ساعة فويس",
    "mod_actions": "أمر إدارة",
    "tickets": "تذكرة",
}

QUESTIONS = """**اوصف نظام رتبة {role} بكلامك العادي في رسالة أو أكتر:**
1. الرتبة دي شغلها إيه؟
2. إيه الشغل اللي بيتحسب عليه فلوس؟ وكل حاجة بكام؟
3. العملة: كريديت بروبوت ولا عملات البوت؟
4. في حد أدنى لازم يعمله عشان ياخد راتب؟
5. في مكافآت لو عدّى رقم معين؟
6. الخصومات إيه وكل واحدة بكام؟
7. في أقصى راتب في الأسبوع؟

_ابعت رسالة عادية (من غير ريبلاي أو منشن)، واكتب `إلغاء` للخروج._"""

SYSTEM_PROMPT = """You turn an Egyptian Arabic description of a Discord staff role's pay system into JSON.
Salary depends on work. Never invent a number or a rule the admin did not state.
If anything is vague, contradictory or missing a number (a paid work type with no price, no currency),
ask ONE clear question in Egyptian Arabic. If the admin says there is no minimum, bonus, penalty or cap,
leave it empty; if they never mentioned them, ask once.
Built-in metrics counted automatically: messages, voice_hours, mod_actions, tickets.
Any other kind of work is "custom:<short Arabic name>" (an admin records it by hand).
Reply with JSON only, either {"ask": "question"} or:
{"rules": {"duties": "text", "currency": "probot" | "bot", "base": 0,
 "rates": [{"metric": "messages", "per": 100, "amount": 500}],
 "minimum": [{"metric": "messages", "value": 200}],
 "bonuses": [{"metric": "tickets", "at_least": 20, "amount": 1000}],
 "penalties": [{"name": "إنذار", "amount": 500}],
 "max_salary": null}}
"base" stays 0 unless the admin explicitly states a fixed part. "amount" is paid for every "per" units."""


GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"


def _ai_targets() -> list[tuple[str, str, str]]:
    """(url, key, model) من مفاتيح البوت العادية. SALARY_AI_* اختياري ولو موجود بيتجرب الأول."""
    targets: list[tuple[str, str, str]] = []
    url, key, model = (os.getenv(f"SALARY_AI_{n}", "").strip() for n in ("URL", "KEY", "MODEL"))
    if url and key and model:
        targets.append((url, key, model))
    gemini_model = os.getenv("GEMINI_MODEL", "").strip() or "gemini-flash-latest"
    seen: set[str] = set()
    for name, value in sorted(os.environ.items()):
        upper = name.upper()
        if upper.startswith("SALARY_") or not ("KEY" in upper or "GEMINI" in upper):
            continue
        for k in re.split(r"[\s,;]+", value.strip().strip("\"'")):
            if k.startswith(("AIza", "AQ.")) and k not in seen:
                seen.add(k)
                targets.append((GEMINI_URL, k, gemini_model))
    return targets


# ───────── قواعد الحساب ─────────
def _num(value: Any) -> float:
    n = float(value)
    if not math.isfinite(n) or n < 0:
        raise ValueError("bad number")
    return n


def _metric(value: Any) -> str:
    m = str(value).strip()
    if m not in METRICS and not (m.startswith("custom:") and len(m) > 7):
        raise ValueError(f"bad metric {m}")
    return m


def clean_rules(raw: dict) -> dict:
    """بيتأكد إن رد الـ AI سليم قبل ما يتحفظ."""
    if raw["currency"] not in ("probot", "bot"):
        raise ValueError("bad currency")
    rules = {
        "duties": str(raw.get("duties", ""))[:500],
        "currency": raw["currency"],
        "base": _num(raw.get("base") or 0),
        "rates": [{"metric": _metric(r["metric"]), "per": _num(r["per"]), "amount": _num(r["amount"])}
                  for r in raw.get("rates") or []],
        "minimum": [{"metric": _metric(r["metric"]), "value": _num(r["value"])} for r in raw.get("minimum") or []],
        "bonuses": [{"metric": _metric(r["metric"]), "at_least": _num(r["at_least"]), "amount": _num(r["amount"])}
                    for r in raw.get("bonuses") or []],
        "penalties": [{"name": str(p["name"]).strip(), "amount": _num(p["amount"])} for p in raw.get("penalties") or []],
        "max_salary": None if raw.get("max_salary") is None else _num(raw["max_salary"]),
    }
    if any(r["per"] <= 0 for r in rules["rates"]) or not (rules["rates"] or rules["base"]):
        raise ValueError("no usable rates")
    return rules


def label(metric: str) -> str:
    return METRICS.get(metric, metric.removeprefix("custom:"))


def describe(rules: dict) -> str:
    lines = [f"**الشغل:** {rules['duties'] or '—'}",
             f"**العملة:** {'كريديت بروبوت' if rules['currency'] == 'probot' else 'عملات البوت'}"]
    if rules["base"]:
        lines.append(f"**ثابت:** {rules['base']:g}")
    lines += [f"• كل {r['per']:g} {label(r['metric'])} = {r['amount']:g}" for r in rules["rates"]]
    lines += [f"**حد أدنى:** {m['value']:g} {label(m['metric'])}" for m in rules["minimum"]]
    lines += [f"**مكافأة:** {b['amount']:g} عند {b['at_least']:g} {label(b['metric'])}" for b in rules["bonuses"]]
    lines += [f"**خصم {p['name']}:** {p['amount']:g}" for p in rules["penalties"]]
    if rules["max_salary"] is not None:
        lines.append(f"**أقصى راتب:** {rules['max_salary']:g}")
    return "\n".join(lines)


def calculate(rules: dict, work: dict[str, float]) -> tuple[int, str]:
    """work: {metric: كمية}، والخصومات بمفتاح penalty:<الاسم>."""
    for m in rules["minimum"]:
        have = work.get(m["metric"], 0)
        if have < m["value"]:
            return 0, f"موصلش للحد الأدنى: {label(m['metric'])} {have:g}/{m['value']:g}"
    total, parts = rules["base"], []
    for r in rules["rates"]:
        have = work.get(r["metric"], 0)
        pay = math.floor(have / r["per"] + 1e-9) * r["amount"]
        total += pay
        parts.append(f"{label(r['metric'])} {have:.1f}".removesuffix(".0") + f" ← {pay:g}")
    for b in rules["bonuses"]:
        if work.get(b["metric"], 0) >= b["at_least"]:
            total += b["amount"]
            parts.append(f"مكافأة {b['amount']:g}")
    if rules["max_salary"] is not None:
        total = min(total, rules["max_salary"])
    for p in rules["penalties"]:
        count = work.get(f"penalty:{p['name']}", 0)
        if count:
            total -= count * p["amount"]
            parts.append(f"خصم {p['name']} -{count * p['amount']:g}")
    return max(0, int(total)), " | ".join(parts)


class Confirm(discord.ui.View):
    def __init__(self, user_id: int) -> None:
        super().__init__(timeout=180)
        self.user_id, self.value = user_id, None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return interaction.user.id == self.user_id

    @discord.ui.button(label="حفظ", style=discord.ButtonStyle.success)
    async def yes(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.value = True
        await interaction.response.edit_message(view=None)
        self.stop()

    @discord.ui.button(label="تعديل", style=discord.ButtonStyle.secondary)
    async def no(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.value = False
        await interaction.response.edit_message(view=None)
        self.stop()


@app_commands.guild_only()
class Salary(commands.GroupCog, group_name="salary", group_description="رواتب الإدارة"):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.db: aiosqlite.Connection
        self._last_msg: dict[tuple[int, int], float] = {}
        self._busy: set[tuple[int, int]] = set()
        self._report_lock = asyncio.Lock()

    async def cog_load(self) -> None:
        self.db = await aiosqlite.connect(DB_FILE, timeout=30)
        await self.db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS roles (guild INTEGER, role INTEGER, rules TEXT, PRIMARY KEY (guild, role));
            CREATE TABLE IF NOT EXISTS settings (guild INTEGER PRIMARY KEY, channel INTEGER, last_run REAL);
            CREATE TABLE IF NOT EXISTS work (guild INTEGER, user INTEGER, metric TEXT, qty REAL, ts REAL);
            CREATE INDEX IF NOT EXISTS work_idx ON work (guild, ts);
        """)
        await self.db.commit()
        self.voice_tick.start()
        self.weekly.start()

    async def cog_unload(self) -> None:
        self.voice_tick.cancel()
        self.weekly.cancel()
        await self.db.close()

    async def _rows(self, sql: str, *args: Any) -> list[Any]:
        async with self.db.execute(sql, args) as cur:
            return list(await cur.fetchall())

    async def _write(self, sql: str, *args: Any) -> None:
        await self.db.execute(sql, args)
        await self.db.commit()

    # ───── تسجيل الشغل ─────
    async def _roles(self, guild_id: int) -> dict[int, dict]:
        rows = await self._rows("SELECT role, rules FROM roles WHERE guild=?", guild_id)
        return {role: json.loads(rules) for role, rules in rows}

    async def add_work(self, member: discord.Member, metric: str, qty: float = 1) -> bool:
        """بيسجّل للإداريين بس (اللي معاهم رتبة ليها نظام)."""
        configured = await self._roles(member.guild.id)
        if member.bot or not any(r.id in configured for r in member.roles):
            return False
        await self._write("INSERT INTO work VALUES (?,?,?,?,?)",
                          member.guild.id, member.id, metric, qty, time.time())
        return True

    @commands.Cog.listener()
    async def on_salary_work(self, member: discord.Member, metric: str, qty: float = 1) -> None:
        """من أي كوج: self.bot.dispatch("salary_work", interaction.user, "tickets")"""
        await self.add_work(member, metric, qty)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or not isinstance(message.author, discord.Member):
            return
        key, now = (message.guild.id, message.author.id), time.monotonic()
        if now - self._last_msg.get(key, 0) < 60:   # رسالة واحدة في الدقيقة (منع السبام)
            return
        self._last_msg[key] = now
        await self.add_work(message.author, "messages")

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry) -> None:
        a = discord.AuditLogAction
        timeout = entry.action == a.member_update and getattr(entry.after, "timed_out_until", None)
        if not (timeout or entry.action in (a.ban, a.unban, a.kick, a.message_delete, a.message_bulk_delete)):
            return
        member = entry.guild.get_member(entry.user_id) if entry.user_id else None
        if member is not None:
            await self.add_work(member, "mod_actions")

    @tasks.loop(minutes=1)
    async def voice_tick(self) -> None:
        if not getattr(self.bot, "powered", True):
            return
        for guild in self._my_guilds():
            try:
                for channel in guild.voice_channels:
                    humans = [m for m in channel.members if not m.bot]
                    if channel == guild.afk_channel or len(humans) < 2:
                        continue
                    for m in humans:
                        if m.voice and not (m.voice.self_deaf or m.voice.deaf):
                            await self.add_work(m, "voice_hours", 1 / 60)
            except Exception:
                log.exception("salary voice tick failed in %s", guild.id)

    def _my_guilds(self) -> list[discord.Guild]:
        primary = getattr(self.bot, "primary", None)   # البوت التاني ميكررش شغل الأساسي
        return [g for g in self.bot.guilds if primary is None or primary.get_guild(g.id) is None]

    # ───── الذكاء الاصطناعي ─────
    async def _ask_ai(self, history: list[dict]) -> dict:
        targets = _ai_targets()
        if not targets:
            raise RuntimeError("مفيش مفتاح AI في ملف .env")
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history]
        status: Any = None
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
            for url, key, model in targets:   # المفتاح اللي يفشل بنجرب اللي بعده
                try:
                    async with session.post(url, json={"model": model, "temperature": 0, "messages": messages},
                                            headers={"Authorization": f"Bearer {key}"}) as res:
                        if res.status != 200:
                            status = res.status
                            continue
                        data = await res.json()
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    status = "اتصال"
                    continue
                text = data["choices"][0]["message"]["content"]
                return json.loads(text[text.find("{"):text.rfind("}") + 1])
        raise RuntimeError(f"كل مفاتيح الـ AI مش شغالة دلوقتي (آخر خطأ: {status})")

    # ───── الأوامر ─────
    async def _is_manager(self, interaction: discord.Interaction) -> bool:
        if interaction.user.guild_permissions.manage_guild:  # type: ignore[union-attr]
            return True
        await interaction.response.send_message("الأمر ده لإدارة السيرفر بس.", ephemeral=True)
        return False

    @app_commands.command(name="role", description="عرّف أو عدّل نظام راتب رتبة")
    async def role_setup(self, interaction: discord.Interaction, role: discord.Role) -> None:
        if not await self._is_manager(interaction):
            return
        key = (interaction.channel_id, interaction.user.id)
        if key in self._busy:
            await interaction.response.send_message("في إعداد شغال معاك هنا بالفعل.", ephemeral=True)
            return
        self._busy.add(key)
        try:
            await interaction.response.send_message(QUESTIONS.format(role=role.mention),
                                                    allowed_mentions=discord.AllowedMentions.none())
            await self._interview(interaction, role)
        finally:
            self._busy.discard(key)

    async def _interview(self, interaction: discord.Interaction, role: discord.Role) -> None:
        channel, user = interaction.channel, interaction.user
        history: list[dict] = []
        old = (await self._roles(role.guild.id)).get(role.id)
        if old:
            history.append({"role": "user", "content": "النظام الحالي (هعدّل عليه): " + json.dumps(old, ensure_ascii=False)})

        def check(m: discord.Message) -> bool:
            return m.channel.id == channel.id and m.author.id == user.id  # type: ignore[union-attr]

        for _ in range(12):
            try:
                message = await self.bot.wait_for("message", check=check, timeout=600)
            except asyncio.TimeoutError:
                await channel.send("الوقت خلص، اكتب الأمر تاني.")  # type: ignore[union-attr]
                return
            if message.content.strip() in ("إلغاء", "الغاء"):
                await channel.send("اتلغى.")  # type: ignore[union-attr]
                return
            history.append({"role": "user", "content": message.content})
            try:
                async with channel.typing():  # type: ignore[union-attr]
                    answer = await self._ask_ai(history)
                history.append({"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)})
                if "ask" in answer:
                    await channel.send(str(answer["ask"])[:1900], allowed_mentions=discord.AllowedMentions.none())  # type: ignore[union-attr]
                    continue
                rules = clean_rules(answer["rules"])
            except RuntimeError as e:
                await channel.send(str(e))  # type: ignore[union-attr]
                return
            except Exception:
                log.exception("salary AI answer failed")
                await channel.send("مفهمتش كويس، وضّحلي كل شغل وسعره والعملة.")  # type: ignore[union-attr]
                continue
            view = Confirm(user.id)
            await channel.send(f"**ده اللي فهمته:**\n{describe(rules)}"[:1900], view=view,  # type: ignore[union-attr]
                               allowed_mentions=discord.AllowedMentions.none())
            await view.wait()
            if view.value:
                await self._write("INSERT OR REPLACE INTO roles VALUES (?,?,?)",
                                  role.guild.id, role.id, json.dumps(rules, ensure_ascii=False))
                await channel.send("✅ اتحفظ.")  # type: ignore[union-attr]
                return
            if view.value is None:
                await channel.send("متحفظش، الوقت خلص.")  # type: ignore[union-attr]
                return
            await channel.send("قولّي عايز تعدّل إيه.")  # type: ignore[union-attr]
        await channel.send("طوّلنا، اكتب الأمر تاني ووصف النظام مرة واحدة.")  # type: ignore[union-attr]

    @app_commands.command(name="remove", description="شيل نظام راتب رتبة")
    async def remove(self, interaction: discord.Interaction, role: discord.Role) -> None:
        if not await self._is_manager(interaction):
            return
        await self._write("DELETE FROM roles WHERE guild=? AND role=?", interaction.guild_id, role.id)
        await interaction.response.send_message("اتشال.", ephemeral=True)

    @app_commands.command(name="room", description="الروم اللي ينزل فيها كشف الرواتب")
    async def room(self, interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        if not await self._is_manager(interaction):
            return
        perms = channel.permissions_for(interaction.guild.me)  # type: ignore[union-attr]
        if not (perms.view_channel and perms.send_messages):
            await interaction.response.send_message("البوت مش قادر يبعت في الروم دي.", ephemeral=True)
            return
        await self._write("INSERT INTO settings VALUES (?,?,?) ON CONFLICT(guild) DO UPDATE SET channel=excluded.channel",
                          interaction.guild_id, channel.id, time.time())
        await interaction.response.send_message(f"الكشف هينزل في {channel.mention} كل جمعة.", ephemeral=True)

    @app_commands.command(name="add", description="سجّل شغل يدوي أو خصم لإداري")
    @app_commands.describe(kind="tickets أو اسم الشغل أو الخصم زي ما هو في النظام", qty="العدد")
    async def add(self, interaction: discord.Interaction, member: discord.Member, kind: str,
                  qty: app_commands.Range[int, 1, 1000] = 1) -> None:
        if not await self._is_manager(interaction):
            return
        known: dict[str, str] = dict((v, k) for k, v in METRICS.items()) | {k: k for k in METRICS}
        configured = await self._roles(interaction.guild_id)  # type: ignore[arg-type]
        for role in member.roles:
            rules = configured.get(role.id)
            if not rules:
                continue
            for r in rules["rates"] + rules["minimum"] + rules["bonuses"]:
                known[label(r["metric"])] = r["metric"]
            for p in rules["penalties"]:
                known[p["name"]] = f"penalty:{p['name']}"
        metric = known.get(kind.strip())
        if metric is None or not await self.add_work(member, metric, qty):
            await interaction.response.send_message(
                f"مش لاقي ده. المتاح: {'، '.join(known)} (ولازم العضو معاه رتبة ليها نظام).", ephemeral=True)
            return
        await interaction.response.send_message("✅ اتسجّل.", ephemeral=True)

    async def _salary_of(self, member: discord.Member, roles: dict[int, dict], since: float,
                         until: float) -> tuple[discord.Role, dict, int, str] | None:
        role = next((r for r in reversed(member.roles) if r.id in roles), None)   # أعلى رتبة ليها نظام
        if role is None:
            return None
        rows = await self._rows("SELECT metric, SUM(qty) FROM work WHERE guild=? AND user=? AND ts>? AND ts<=? "
                                "GROUP BY metric", member.guild.id, member.id, since, until)
        total, details = calculate(roles[role.id], {m: round(q, 4) for m, q in rows})
        return role, roles[role.id], total, details

    @app_commands.command(name="me", description="شوف راتبك لحد دلوقتي")
    async def me(self, interaction: discord.Interaction) -> None:
        row = await self._rows("SELECT last_run FROM settings WHERE guild=?", interaction.guild_id)
        result = await self._salary_of(interaction.user, await self._roles(interaction.guild_id),  # type: ignore[arg-type]
                                       row[0][0] if row else 0, time.time())
        if result is None:
            text = "مفيش نظام راتب لرتبتك."
        else:
            _, rules, total, details = result
            unit = "كريديت" if rules["currency"] == "probot" else "عملة"
            text = f"**{total} {unit}** لحد دلوقتي\n{details}"
        await interaction.response.send_message(text[:1900], ephemeral=True)

    # ───── الكشف الأسبوعي ─────
    async def _report(self, guild: discord.Guild, channel: discord.abc.Messageable, since: float, until: float) -> None:
        roles = await self._roles(guild.id)
        lines = [f"📋 **كشف الرواتب** — <t:{int(until)}:D>"]
        for member in guild.members:
            if member.bot:
                continue
            result = await self._salary_of(member, roles, since, until)
            if result is None:
                continue
            role, rules, total, details = result
            lines.append(f"\n{member.mention} ({role.name}): **{total}**\n{details}"[:900])
            if total and rules["currency"] == "probot":
                lines.append(f"`/credits user:{member.name} amount:{total}`")
            elif total:
                lines.append("(عملات البوت)")
        chunk = ""
        for line in lines:
            if len(chunk) + len(line) > 1900:
                await channel.send(chunk, allowed_mentions=discord.AllowedMentions.none())
                chunk = ""
            chunk += line + "\n"
        await channel.send(chunk, allowed_mentions=discord.AllowedMentions.none())

    @tasks.loop(minutes=10)
    async def weekly(self) -> None:
        if not getattr(self.bot, "powered", True):
            return
        now = datetime.now(TZ)
        friday = (now - timedelta(days=(now.weekday() - 4) % 7)).replace(hour=0, minute=0, second=0, microsecond=0)
        until = friday.timestamp()   # آخر جمعة الساعة 12 بالليل
        async with self._report_lock:
            for guild in self._my_guilds():
                try:
                    row = await self._rows("SELECT channel, last_run FROM settings WHERE guild=?", guild.id)
                    if not row or row[0][1] >= until:
                        continue
                    channel = guild.get_channel(row[0][0])
                    if not isinstance(channel, discord.TextChannel) or not await self._roles(guild.id):
                        continue
                    await self._report(guild, channel, row[0][1], until)
                    await self._write("UPDATE settings SET last_run=? WHERE guild=?", until, guild.id)
                except Exception:
                    log.exception("salary report failed in %s", guild.id)

    @weekly.before_loop
    @voice_tick.before_loop
    async def _wait_ready(self) -> None:
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Salary(bot))

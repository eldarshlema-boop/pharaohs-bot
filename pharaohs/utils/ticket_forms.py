"""أنواع التذاكر اللي بأسئلة (زي التقديم): الأسئلة، الفورم، وزرارين القبول/الرفض."""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import discord

from pharaohs.logsetup import log
from pharaohs.utils.permissions import is_power_admin

MAX_QUESTIONS = 10      # صفحتين × 5 (حد فورم ديسكورد)
_review_lock = asyncio.Lock()


async def ensure_schema(db: Any) -> None:
    await db.execute("CREATE TABLE IF NOT EXISTS ticket_forms (type_id INTEGER PRIMARY KEY, "
                     "questions TEXT NOT NULL, accept_role INTEGER)")
    await db.execute("CREATE TABLE IF NOT EXISTS ticket_reviews (ticket_id INTEGER PRIMARY KEY, "
                     "accepted INTEGER NOT NULL, reviewer_id INTEGER NOT NULL)")


async def get_form(db: Any, type_id: int) -> dict[str, Any]:
    row = await db.fetchone("SELECT questions, accept_role FROM ticket_forms WHERE type_id=?", (type_id,))
    if row is None:
        return {"questions": [], "accept_role": None}
    return {"questions": json.loads(row["questions"]), "accept_role": row["accept_role"]}


async def set_form(db: Any, type_id: int, questions: list[dict], accept_role: int | None) -> None:
    if not questions:
        await db.execute("DELETE FROM ticket_forms WHERE type_id=?", (type_id,))
        return
    await db.execute("INSERT OR REPLACE INTO ticket_forms (type_id, questions, accept_role) VALUES (?,?,?)",
                     (type_id, json.dumps(questions, ensure_ascii=False), accept_role))


def clean_questions(raw: Any) -> list[dict] | None:
    """بيرجّع الأسئلة نضيفة، أو None لو فيها حاجة غلط. الأسئلة الفاضية بتتشال."""
    if not isinstance(raw, list):
        return None
    out = []
    for q in raw:
        if not isinstance(q, dict):
            return None
        label = str(q.get("label") or "").strip()
        if not label:
            continue
        if len(label) > 45:
            return None
        out.append({"label": label, "long": bool(q.get("long"))})
    return out if len(out) <= MAX_QUESTIONS else None


class _Page(discord.ui.Modal):
    def __init__(self, cog: Any, type_id: int, title: str, questions: list[dict], start: int, answers: list) -> None:
        super().__init__(title=title[:45], timeout=900)
        self.cog, self.type_id, self.name_, self.questions, self.answers = cog, type_id, title, questions, answers
        self.start = start
        self.inputs = []
        for q in questions[start:start + 5]:
            item = discord.ui.TextInput(label=q["label"], max_length=1000 if q["long"] else 200,
                                        style=discord.TextStyle.paragraph if q["long"] else discord.TextStyle.short)
            self.inputs.append((q["label"], item))
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        answers = self.answers + [(label, item.value) for label, item in self.inputs]
        if self.start + 5 < len(self.questions):
            view = _Next(self.cog, self.type_id, self.name_, self.questions, self.start + 5, answers)
            await interaction.response.send_message("📝 فاضل صفحة كمان، اضغط «التالي».", view=view, ephemeral=True)
            return
        await self.cog.open_ticket(interaction, self.type_id, answers)


class _Next(discord.ui.View):
    def __init__(self, *args: Any) -> None:
        super().__init__(timeout=900)
        self.args = args

    @discord.ui.button(label="التالي", style=discord.ButtonStyle.primary)
    async def _go(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(_Page(*self.args))


async def start(cog: Any, interaction: discord.Interaction, type_id: int) -> bool:
    """لو النوع ليه أسئلة بيعرض الفورم ويرجّع True. الفورم لازم يكون أول رد على التفاعل."""
    guild = interaction.guild
    if guild is None:
        return False
    questions = (await get_form(cog.db, type_id))["questions"]
    ttype = await cog.store.get_type(type_id)
    if not questions or not ttype or ttype["guild_id"] != guild.id:
        return False
    cfg = await cog.store.config(guild.id)
    if await cog.store.open_count(guild.id, interaction.user.id) >= cfg["max_open"]:
        await interaction.response.send_message("🚫 وصلت للحد الأقصى من التذاكر المفتوحة.", ephemeral=True)
    else:
        await interaction.response.send_modal(_Page(cog, type_id, ttype["label"], questions, 0, []))
    return True


async def post_answers(channel: discord.TextChannel, ticket_id: int, answers: list) -> None:
    pages = [answers[i:i + 5] for i in range(0, len(answers), 5)]   # عشان حد الـ 6000 حرف في الإيمبد
    for n, page in enumerate(pages):
        embed = discord.Embed(title="📋 إجابات التقديم", color=0x8B5CF6)
        for label, value in page:
            embed.add_field(name=label, value=value[:1024] or "-", inline=False)
        view = discord.utils.MISSING
        if n == len(pages) - 1:
            view = discord.ui.View(timeout=None)
            view.add_item(ReviewButton(ticket_id, "y"))
            view.add_item(ReviewButton(ticket_id, "n"))
        await channel.send(embed=embed, view=view)


class ReviewButton(discord.ui.DynamicItem[discord.ui.Button], template=r"ph:tk:review:(?P<tid>\d+):(?P<v>[yn])"):
    def __init__(self, tid: int, v: str) -> None:
        super().__init__(discord.ui.Button(
            label="قبول" if v == "y" else "رفض", emoji="✅" if v == "y" else "✖️",
            style=discord.ButtonStyle.success if v == "y" else discord.ButtonStyle.danger,
            custom_id=f"ph:tk:review:{tid}:{v}"))
        self.tid, self.v = tid, v

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Item, match: re.Match[str]) -> "ReviewButton":
        return cls(int(match["tid"]), match["v"])

    async def callback(self, interaction: discord.Interaction) -> None:
        cog: Any = interaction.client.get_cog("Tickets")  # type: ignore[attr-defined]
        guild, reviewer = interaction.guild, interaction.user
        if cog is None or guild is None or not isinstance(reviewer, discord.Member):
            return
        # القبول ممكن يدي رول، فالإداريين بس
        if not cog.is_admin(reviewer):
            return await interaction.response.send_message("❌ القبول والرفض للإدارة بس.", ephemeral=True)
        ticket = await cog.store.by_id(self.tid)
        if not ticket or ticket["guild_id"] != guild.id:
            return await interaction.response.send_message("❌ التذكرة مش موجودة.", ephemeral=True)
        await interaction.response.defer()
        accepted = self.v == "y"
        async with _review_lock:
            if await cog.db.fetchone("SELECT 1 FROM ticket_reviews WHERE ticket_id=?", (self.tid,)):
                return await interaction.followup.send("التقديم ده اتراجع قبل كده.", ephemeral=True)
            await cog.db.execute("INSERT INTO ticket_reviews (ticket_id, accepted, reviewer_id) VALUES (?,?,?)",
                                 (self.tid, int(accepted), reviewer.id))
        note = ""
        member = guild.get_member(ticket["user_id"])
        role_id = (await get_form(cog.db, ticket["type_id"]))["accept_role"]
        role = guild.get_role(role_id) if accepted and role_id else None
        if member is None:
            note = "\n⚠️ العضو مش في السيرفر."
        elif role is not None:
            if not (reviewer.id == guild.owner_id or is_power_admin(reviewer) or role < reviewer.top_role):
                note = f"\n⚠️ {role.mention} أعلى منك، فمتدّتش."
            else:
                try:
                    await member.add_roles(role, reason=f"قبول تقديم بواسطة {reviewer}")
                except discord.HTTPException:
                    log.warning("ticket forms: couldn't add role %s", role.id, exc_info=True)
                    note = "\n⚠️ مقدرتش أدي الرول، اتأكد إن رول البوت فوقه."
        if member is not None:
            try:
                await member.send(f"{'✅ اتقبل' if accepted else '✖️ اترفض'} طلبك «{ticket['type_label']}» في **{guild.name}**.")
            except discord.HTTPException:
                note += "\n⚠️ خاص العضو مقفول."
        if interaction.message:
            await interaction.message.edit(view=None)
        await interaction.followup.send(f"{'✅ قَبِل' if accepted else '✖️ رفض'} {reviewer.mention} التقديم.{note}",
                                        allowed_mentions=discord.AllowedMentions.none())

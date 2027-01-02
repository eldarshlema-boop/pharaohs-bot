"""نظام التذاكر الاحترافي: لوحة بقايمة منسدلة → روم خاص لكل تذكرة → استلام وقفل ونسخة HTML وتقييم.

الإعداد كله من جوه ديسكورد لصاحب السيرفر والإداريين (Manage Server): اكتب /ticket setup
  • شكل اللوحة (عنوان/وصف/لون/صور) • أنواع التذاكر (اسم/وصف/إيموجي/رسالة ترحيب/رولات خاصة) • رولات الدعم
  • كاتيجوري التذاكر وروم اللوج • خيارات (استلام/تقييم/نسخة بالخاص/حد التذاكر/قفل تلقائي)
أوامر داخل التذكرة للفريق: /ticket close | add | remove | rename | claim | transcript\nالاستلام: أول مشرف يرد • القفل: المستلم أو الإدارة\nاختصارات نصية: +ضيف | +طرد | +قفل\nاختصار: اكتب «هات @عضو» (أو «هات» + ID) جوه التذكرة والبوت يضيفه (للفريق بس)
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import time
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING, Any

import discord
from discord import app_commands
from discord.ext import commands, tasks

from pharaohs.cards.base import render_limited
from pharaohs.cards.ticket_cards import render_panel_banner, render_ticket_card
from pharaohs.logsetup import log
from pharaohs.utils import ticket_forms
from pharaohs.utils.permissions import is_power_admin
from pharaohs.utils.staff_apply import INTERVIEW_TYPE, QUESTIONS, Applications, ApplySetupView, labels_of
from pharaohs.utils.tickets_db import MAX_TYPES, TicketStore, join_ids, parse_ids
from pharaohs.utils.transcript import build_transcript

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot

_CUSTOM_EMOJI = re.compile(r"^<a?:\w{2,32}:\d{15,25}>$")
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")
APPLY_VALUE = "apply"   # اختيار «تقديم للإدارة» في قايمة اللوحة
OPEN_COOLDOWN = 10      # ثواني بين فتح تذكرة وتذكرة لنفس العضو
HISTORY_LIMIT = 3000    # أقصى رسايل في نسخة التذكرة
BRING_WORDS = ("هات", "هاتلي", "هاتلى", "جيب", "جيبلي", "جيبلى")   # اختصار الإضافة: «هات @عضو» أو «هات 123456789»
SHORTCUTS = {"+ضيف": "add", "+طرد": "kick", "+قفل": "close"}   # اختصارات نصية جوه التذكرة
_USER_REF = re.compile(r"<@!?(\d{15,25})>|\b(\d{15,25})\b")

# صور اللوحة المرفوعة من الداشبورد (بانر + صورة صغيرة): ملف واحد لكل سيرفر لكل نوع، جنب الداتابيز
TK_IMG_DIR = Path(os.getenv("DB_PATH", "pharaohs.db")).resolve().parent / "ticket_images"
TK_IMG_MAX = 4 * 1024 * 1024
TK_IMG_KINDS = {"banner": "image", "thumb": "thumbnail"}      # نوع الصورة → عمود اللينك في إعداد التذاكر
TK_IMG_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp"}
EMOJI_MAX_BYTES = 256 * 1024                                  # حد ديسكورد لصورة الإيموجي


# ═════════════════════════════ دوال مساعدة ═════════════════════════════
def clean_emoji(text: str) -> str:
    """إيموجي صالحة للقايمة: مخصّصة <:اسم:رقم> أو يونيكود قصيرة. غير كده بترجع فاضي (عشان ديسكورد ميرفضش اللوحة كلها)."""
    t = (text or "").strip()
    if _CUSTOM_EMOJI.match(t):
        return t
    if t and len(t) <= 8 and not any(c.isascii() and (c.isalnum() or c.isspace()) for c in t):
        return t
    return ""


def sniff_image(b: bytes) -> str | None:
    """نوع الصورة من أول بايتات الملف (مش من الاسم): png/jpg/gif/webp أو None."""
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    return None


class WebBad(Exception):
    """خطأ مفهوم للداشبورد: الكود بيرجع في {"error": code}."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code, self.status = code, status


def parse_color(text: str, default: int) -> int:
    m = _HEX.match((text or "").strip())
    return int(m.group(1), 16) if m else default


def clean_url(text: str) -> str:
    t = (text or "").strip()
    return t if t.lower().startswith(("http://", "https://")) and len(t) <= 500 and " " not in t else ""


def slug(label: str) -> str:
    s = re.sub(r"[^\w]+", "-", (label or "").lower()).strip("-_")[:14]
    return s or "ticket"


def fmt_duration(sec: int) -> str:
    sec = max(0, int(sec))
    d, r = divmod(sec, 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    parts = [f"{d} يوم" if d else "", f"{h} ساعة" if h else "", f"{m} دقيقة" if m or not (d or h) else ""]
    return " و".join(p for p in parts if p)


def parse_bring(content: str) -> list[int] | None:
    """بيفهم رسالة «هات @عضو» أو «هات <id>»: بيرجع أرقام الأعضاء، أو None لو الرسالة مش اختصار إضافة."""
    parts = (content or "").strip().split(None, 1)
    if len(parts) != 2 or parts[0] not in BRING_WORDS:
        return None
    ids = [int(m.group(1) or m.group(2)) for m in _USER_REF.finditer(parts[1])]
    return list(dict.fromkeys(ids))[:5] or None


def parse_shortcut(content: str) -> tuple[str, str] | None:
    """بيرجع (الأمر، باقي الرسالة) لو الرسالة اختصار، وإلا None."""
    parts = (content or "").strip().split(None, 1)
    if not parts or parts[0] not in SHORTCUTS:
        return None
    action, arg = SHORTCUTS[parts[0]], parts[1].strip() if len(parts) > 1 else ""
    return action, arg


def render(text: str, **kw: Any) -> str:
    for k, v in kw.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def _words(text: str) -> set[str]:
    """تبسيط الكلام العربي عشان "الدعم الفني" و"دعم فنى" و"شراكه/شراكات" يتطابقوا."""
    text = re.sub(r"[\u064B-\u0652\u0640]", "", text.lower())
    text = text.translate(str.maketrans("أإآىة", "اااي" + "ه"))
    out = set()
    for w in re.findall(r"\w+", text):
        w = re.sub(r"^(?:وال|بال|لل|ال)(?=\w{2})", "", w)
        out.add(re.sub(r"(?<=\w{3})(?:ات|ه)$", "", w))
    return out


_ASK = _words("افتح تفتح افتحلي عايز عاوز عايزه عاوزه محتاج محتاجه حول حولني تكت تذكره تيكت")
_NO = _words("مش مليش ماليش بلاش")
_GENERIC = _words("تذكره تكت تيكت")


def wanted_type(texts: list[str], labels: list[str]) -> str | None:
    """texts: رسايل صاحب التذكرة من الأحدث للأقدم. بيرجع اسم النوع اللي طلبه أو None."""
    if not texts:
        return None
    latest = _words(texts[0])
    if not latest & _ASK or latest & _NO:
        return None
    for text in texts[:3]:   # "افتح انت" = النوع اللي اتقال قبلها
        words = _words(text)
        hits = [l for l in labels if (need := _words(l) - _GENERIC) and need <= words]
        if hits:
            return max(hits, key=lambda l: len(_words(l)))
    return None


GIRL_WORDS = ("بنت", "بنات", "انثى", "أنثى", "فتاة", "فتيات", "آنسة", "girl", "girls", "female")
GIRL_ONLY_MSG = "🚫 تذكرة توثيق البنات للي معاه رول بنت بس."


def _plain(text: str) -> set[str]:
    """بيفك الخطوط المزخرفة والتطويل والتشكيل من أسامي الرولات."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c) and c != "ـ")
    return _words(text.replace("_", " "))


def girl_only_blocked(label: str, role_names: list[str]) -> bool:
    """True لو دي تذكرة توثيق بنت والعضو معهوش رول بنت."""
    words = _plain(label)
    girls = set().union(*(_plain(w) for w in GIRL_WORDS))
    if not (words & _plain("توثيق") and words & girls):
        return False
    return not any(_plain(name) & girls for name in role_names)


# ═════════════════════════════ الواجهات الدايمة ═════════════════════════════
MOVE_TAG = re.compile(r"\[OPEN_(?:TICKET\s*:\s*([^\]\n]+)|(PARTNERSHIP))\]")


class PanelView(discord.ui.View):
    """القايمة المنسدلة بتاعة لوحة التذاكر (دايمة: بتفضل شغالة بعد إعادة التشغيل)."""

    def __init__(self, cog: "Tickets", options: list[discord.SelectOption] | None = None) -> None:
        super().__init__(timeout=None)
        self.cog = cog
        sel = discord.ui.Select(custom_id="ph:tk:open", placeholder="🎫 اختار نوع التذكرة…",
                                options=options or [discord.SelectOption(label="…", value="0")], min_values=1, max_values=1)
        sel.callback = self._pick  # type: ignore[method-assign]
        self.add_item(sel)

    async def _pick(self, interaction: discord.Interaction) -> None:
        value = interaction.data["values"][0]  # type: ignore[index]
        if value != APPLY_VALUE:
            if not await ticket_forms.start(self.cog, interaction, int(value)):
                return await self.cog.open_ticket(interaction, int(value))
            try:   # نرجّع القايمة لحالتها الأولى
                if interaction.message and interaction.guild:
                    await interaction.message.edit(view=await self.cog.view_for(interaction.guild.id, interaction.message.id))
            except discord.HTTPException:
                pass
            return
        await self.cog.apply.start(interaction)     # النموذج لازم يكون أول رد
        try:   # بعدها نرجّع القايمة لحالتها الأولى
            if interaction.message and interaction.guild:
                await interaction.message.edit(view=await self.cog.view_for(interaction.guild.id, interaction.message.id))
        except discord.HTTPException:
            pass


class ControlView(discord.ui.View):
    """أزرار التحكم جوه كل تذكرة."""

    def __init__(self, cog: "Tickets", claimed_by: int | None = None, claim_enabled: bool = True) -> None:
        super().__init__(timeout=None)
        self.cog = cog
        claim = next(c for c in self.children if getattr(c, "custom_id", "") == "ph:tk:claim")
        if not claim_enabled or not claimed_by:
            self.remove_item(claim)
        elif claimed_by:
            claim.label, claim.style, claim.emoji = "إلغاء الاستلام", discord.ButtonStyle.secondary, "↩️"  # type: ignore[attr-defined]

    @discord.ui.button(label="قفل التذكرة", emoji="🔒", style=discord.ButtonStyle.danger, custom_id="ph:tk:close", row=0)
    async def _close(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.on_close_button(interaction)

    @discord.ui.button(label="استلام", emoji="🙋", style=discord.ButtonStyle.success, custom_id="ph:tk:claim", row=0)
    async def _claim(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.on_claim_button(interaction)

    @discord.ui.button(label="نسخة التذكرة", emoji="📄", style=discord.ButtonStyle.secondary, custom_id="ph:tk:tr", row=0)
    async def _transcript(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.on_transcript_button(interaction)

    @discord.ui.button(label="إضافة عضو", emoji="➕", style=discord.ButtonStyle.secondary, custom_id="ph:tk:add", row=1)
    async def _add(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.on_members_button(interaction, add=True)

    @discord.ui.button(label="إزالة عضو", emoji="➖", style=discord.ButtonStyle.secondary, custom_id="ph:tk:rm", row=1)
    async def _remove(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.on_members_button(interaction, add=False)


class ClosedView(discord.ui.View):
    """زرار إعادة الفتح اللي بيظهر بعد القفل (للفريق) خلال مهلة الحذف."""

    def __init__(self, cog: "Tickets") -> None:
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="إعادة فتح التذكرة", emoji="🔓", style=discord.ButtonStyle.success, custom_id="ph:tk:reopen")
    async def _reopen(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.on_reopen_button(interaction)


class RatingButton(discord.ui.DynamicItem[discord.ui.Button], template=r"ph:tk:rate:(?P<tid>\d+):(?P<n>[1-5])"):
    """نجمة تقييم في رسالة الخاص (دايمة عبر DynamicItem)."""

    def __init__(self, tid: int, n: int) -> None:
        super().__init__(discord.ui.Button(label="⭐" * n, style=discord.ButtonStyle.secondary, custom_id=f"ph:tk:rate:{tid}:{n}"))
        self.tid, self.n = tid, n

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: discord.ui.Item, match: re.Match[str]) -> "RatingButton":
        return cls(int(match["tid"]), int(match["n"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog: Tickets | None = interaction.client.get_cog("Tickets")  # type: ignore[assignment]
        if cog is not None:
            await cog.on_rating(interaction, self.tid, self.n)


class CloseModal(discord.ui.Modal, title="قفل التذكرة"):
    reason = discord.ui.TextInput(label="سبب القفل (اختياري)", style=discord.TextStyle.paragraph, required=False, max_length=400,
                                  placeholder="مثلًا: المشكلة اتحلّت")

    def __init__(self, cog: "Tickets") -> None:
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.cog.do_close_from_interaction(interaction, str(self.reason.value or "").strip())


# ═════════════════════════════ الكوج الرئيسي ═════════════════════════════
class Tickets(commands.Cog):
    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self.db = bot.db
        self.store = TicketStore(bot.db)
        self.apply = Applications(self, ControlView)
        self._claim_lock = asyncio.Lock()
        self._moving: set[int] = set()                    # تذاكر بيتم تحويلها دلوقتي
        self._cooldown: dict[int, float] = {}
        self._closing: dict[int, asyncio.Task] = {}       # channel_id → مهمة الحذف بعد القفل
        self._channels: dict[int, int] = {}               # channel_id → ticket_id (التذاكر المفتوحة)
        self._touched: dict[int, float] = {}              # channel_id → آخر مرة كتبنا النشاط في الداتابيز

    async def cog_load(self) -> None:
        await self.store.ensure_schema()
        await self.apply.setup()
        await ticket_forms.ensure_schema(self.db)
        self.bot.add_dynamic_items(ticket_forms.ReviewButton)
        rows = await self.db.fetchall("SELECT id, channel_id FROM tickets WHERE status='open' AND channel_id IS NOT NULL")
        self._channels = {r["channel_id"]: r["id"] for r in rows}
        self.bot.add_view(PanelView(self))
        self.bot.add_view(ControlView(self, claimed_by=1))   # لازم زرار الإلغاء يتسجل
        self.bot.add_view(ClosedView(self))
        self.bot.add_dynamic_items(RatingButton)
        for t in await self.store.pending_deletions():   # تذاكر اتقفلت وكان لسه مستني حذفها قبل الريستارت
            self._schedule_delete(t["channel_id"], t["id"], max(0, (t["delete_at"] or 0) - int(time.time())))
        self.inactive_loop.start()

    async def cog_unload(self) -> None:
        self.inactive_loop.cancel()
        for t in self._closing.values():
            t.cancel()

    # ───── صلاحيات ─────
    @staticmethod
    def is_admin(user: discord.abc.User) -> bool:
        perms = getattr(user, "guild_permissions", None)
        return bool(perms and (perms.administrator or perms.manage_guild)) or is_power_admin(user)  # type: ignore[arg-type]

    async def is_staff(self, member: discord.abc.User, ticket: dict[str, Any] | None) -> bool:
        if self.is_admin(member):
            return True
        perms = getattr(member, "guild_permissions", None)
        if perms and perms.manage_channels:
            return True
        guild = getattr(member, "guild", None)
        if guild is None:
            return False
        if ticket and ticket.get("type_id") == INTERVIEW_TYPE and await self.apply.is_reviewer(member):
            return True
        cfg = await self.store.config(guild.id)
        allowed = set(cfg["staff_role_ids"])
        if ticket and ticket.get("type_id"):
            t = await self.store.get_type(ticket["type_id"])
            allowed |= set(t["role_ids"]) if t else set()
        return any(r.id in allowed for r in getattr(member, "roles", []))

    async def staff_roles_for(self, guild: discord.Guild, cfg: dict[str, Any], ttype: dict[str, Any] | None) -> list[discord.Role]:
        ids = (ttype["role_ids"] if ttype and ttype["role_ids"] else cfg["staff_role_ids"])
        return [r for r in (guild.get_role(i) for i in ids) if r is not None]

    # ───── اللوحة ─────
    # ───── اللوحات الإضافية (كل واحدة بعنوانها وأنواعها) ─────
    @staticmethod
    def _extra_path() -> Path:
        return TK_IMG_DIR.parent / "ticket_extra_panels.json"

    def extra_panels(self, gid: int) -> list[dict[str, Any]]:
        try:
            return json.loads(self._extra_path().read_text(encoding="utf-8")).get(str(gid), [])
        except (OSError, ValueError):
            return []

    def save_extra_panels(self, gid: int, panels: list[dict[str, Any]]) -> None:
        path = self._extra_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data[str(gid)] = panels
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)

    async def add_extra_panel(self, guild: discord.Guild, channel: discord.TextChannel, panel: dict[str, Any]) -> discord.Message:
        wanted = {str(i) for i in panel["types"]}
        options = [o for o in await self.panel_options_all(guild.id) if o.value in wanted]
        msg = await channel.send(embed=await self.extra_embed(guild, panel), view=PanelView(self, options))
        panel["message_id"] = msg.id
        self.save_extra_panels(guild.id, [*self.extra_panels(guild.id), panel])
        await self.refresh_panel(guild)   # النوع يختفي من اللوحة الأساسية
        return msg

    async def remove_extra_panels(self, guild: discord.Guild, gone: list[dict[str, Any]]) -> None:
        ids = {p["message_id"] for p in gone}
        self.save_extra_panels(guild.id, [p for p in self.extra_panels(guild.id) if p["message_id"] not in ids])
        for p in gone:
            channel = guild.get_channel(p["channel_id"])
            if not isinstance(channel, discord.TextChannel):
                continue
            try:
                await (await channel.fetch_message(p["message_id"])).delete()
            except discord.HTTPException:
                pass
        await self.refresh_panel(guild)   # النوع يرجع للوحة الأساسية

    async def view_for(self, gid: int, message_id: int) -> PanelView:
        """قايمة اللوحة اللي الرسالة دي منها (عشان اللوحة الإضافية ماتاخدش أنواع الأساسية)."""
        panel = next((p for p in self.extra_panels(gid) if p["message_id"] == message_id), None)
        if panel is None:
            return await self.panel_view(gid)
        wanted = {str(i) for i in panel["types"]}
        options = [o for o in await self.panel_options_all(gid) if o.value in wanted][:25]
        return PanelView(self, options or None)

    async def extra_embed(self, guild: discord.Guild, panel: dict[str, Any]) -> discord.Embed:
        cfg = dict(await self.store.config(guild.id))
        cfg.update(title=panel["title"], image=panel["image"], description=panel["description"] or cfg["description"])
        return await self.panel_embed(guild, cfg)

    async def refresh_extra_panels(self, guild: discord.Guild) -> None:
        for panel in self.extra_panels(guild.id):
            ch = guild.get_channel(panel["channel_id"])
            if not isinstance(ch, discord.TextChannel):
                continue
            try:
                msg = await ch.fetch_message(panel["message_id"])
                await msg.edit(embed=await self.extra_embed(guild, panel), view=await self.view_for(guild.id, msg.id))
            except discord.HTTPException:
                log.warning("tickets: extra panel refresh failed in %s", ch.id)

    async def panel_options(self, gid: int) -> list[discord.SelectOption]:
        hidden = self.separated_types(gid)
        return [o for o in await self.panel_options_all(gid) if o.value not in hidden][:MAX_TYPES]

    def separated_types(self, gid: int) -> set[str]:
        """الأنواع اللي ليها لوحة لوحدها (والروم بتاعها لسه موجود)."""
        return {str(i) for p in self.extra_panels(gid) if self.bot.get_channel(p["channel_id"]) is not None
                for i in p["types"]}

    async def panel_options_all(self, gid: int) -> list[discord.SelectOption]:
        opts = []
        for t in await self.store.types(gid):
            emoji = clean_emoji(t["emoji"]) or None
            opts.append(discord.SelectOption(label=t["label"][:100], value=str(t["id"]), description=(t["description"] or None) and t["description"][:100], emoji=emoji))
        return opts

    async def panel_view(self, gid: int) -> PanelView:
        options = await self.panel_options(gid)
        if (await self.apply.db.config(gid))["enabled"]:
            options = options[:24]      # ديسكورد أقصاه 25 اختيار
            options.append(discord.SelectOption(label="تقديم للإدارة", value=APPLY_VALUE, description="قدّم وانضم لفريق الإدارة", emoji="📝"))
        return PanelView(self, options or None)

    # ───── صور اللوحة المرفوعة من الداشبورد ─────
    @staticmethod
    def upload_path(gid: int, kind: str) -> Path | None:
        for ext in TK_IMG_MIME:
            p = TK_IMG_DIR / f"{gid}_{kind}.{ext}"
            if p.is_file():
                return p
        return None

    @staticmethod
    def remove_upload(gid: int, kind: str) -> None:
        for ext in TK_IMG_MIME:
            (TK_IMG_DIR / f"{gid}_{kind}.{ext}").unlink(missing_ok=True)

    async def upload_file(self, gid: int, kind: str) -> discord.File | None:
        p = self.upload_path(gid, kind)
        if p is None:
            return None
        try:
            data = await asyncio.to_thread(p.read_bytes)
        except OSError:
            return None
        return discord.File(io.BytesIO(data), filename=f"ticket_{kind}{p.suffix}")

    async def panel_embed(self, guild: discord.Guild, cfg: dict[str, Any], files: list[discord.File] | bool = ()) -> discord.Embed:
        names = {"ticket_panel.png"} if files is True else {f.filename for f in (files or ())}   # True = توافق مع الاستدعاء القديم (بانر تلقائي)
        up_banner = next((n for n in names if n.startswith("ticket_banner.")), None)
        up_thumb = next((n for n in names if n.startswith("ticket_thumb.")), None)
        e = discord.Embed(title=cfg["title"], description=render(cfg["description"], server=guild.name), color=cfg["color"])
        if cfg["thumbnail"]:
            e.set_thumbnail(url=cfg["thumbnail"])
        elif up_thumb:
            e.set_thumbnail(url=f"attachment://{up_thumb}")   # صورة صغيرة مرفوعة من الداشبورد
        elif cfg.get("auto_images", 1) and guild.icon:
            e.set_thumbnail(url=guild.icon.url)   # لوجو السيرفر تلقائي لو الإدارة محطتش صورة
        if cfg["image"]:
            e.set_image(url=cfg["image"])
        elif up_banner:
            e.set_image(url=f"attachment://{up_banner}")      # بانر مرفوع من الداشبورد
        elif "ticket_panel.png" in names:
            e.set_image(url="attachment://ticket_panel.png")
        e.set_footer(text=cfg["footer"] or guild.name, icon_url=guild.icon.url if guild.icon else None)
        return e

    async def panel_files(self, guild: discord.Guild, cfg: dict[str, Any]) -> list[discord.File]:
        """ملفات اللوحة: البانر/الصورة الصغيرة المرفوعين (لو مفيش لينك بدلهم) + بانر تلقائي لو مفيش بانر خالص."""
        files: list[discord.File] = []
        has_banner = bool(cfg["image"])
        if not has_banner and (f := await self.upload_file(guild.id, "banner")) is not None:
            files.append(f)
            has_banner = True
        if not cfg["thumbnail"] and (f := await self.upload_file(guild.id, "thumb")) is not None:
            files.append(f)
        if cfg.get("auto_images", 1) and not has_banner:
            hidden = self.separated_types(guild.id)
            types = [t for t in await self.store.types(guild.id)
                     if str(t["id"]) not in hidden]
            try:
                png = await render_limited(render_panel_banner, cfg["title"], guild.name, [t["label"] for t in types], cfg["color"])
                files.append(discord.File(io.BytesIO(png), filename="ticket_panel.png"))
            except Exception:
                log.exception("panel banner render failed")
        return files

    async def ticket_card_file(self, guild: discord.Guild, user: discord.Member, ticket: dict[str, Any], cfg: dict[str, Any]) -> discord.File | None:
        if not cfg.get("auto_images", 1):
            return None
        try:
            avatar = await user.display_avatar.replace(size=256, format="png").read()
        except Exception:
            avatar = None
        try:
            png = await render_limited(render_ticket_card, ticket["number"], ticket["type_label"], user.display_name, avatar, guild.name, cfg["color"])
        except Exception:
            log.exception("ticket card render failed")
            return None
        return discord.File(io.BytesIO(png), filename="ticket_card.png")

    async def publish_panel(self, guild: discord.Guild, channel: discord.TextChannel) -> discord.Message:
        cfg = await self.store.config(guild.id)
        if not await self.store.types(guild.id):
            raise ValueError("no types")
        files = await self.panel_files(guild, cfg)
        embed, view = await self.panel_embed(guild, cfg, files), await self.panel_view(guild.id)
        old_ch, old_id = cfg.get("panel_channel_id"), cfg.get("panel_message_id")
        msg = await channel.send(embed=embed, view=view, files=files)
        await self.store.set_config(guild.id, panel_channel_id=channel.id, panel_message_id=msg.id)
        if old_ch and old_id:   # نمسح اللوحة القديمة عشان مفيش لوحتين
            try:
                ch = guild.get_channel(old_ch)
                if isinstance(ch, discord.TextChannel):
                    await (await ch.fetch_message(old_id)).delete()
            except discord.HTTPException:
                pass
        return msg

    async def refresh_panel(self, guild: discord.Guild) -> bool:
        """بيحدّث اللوحة المنشورة (الشكل والأنواع). بيرجّع False لو مفيش لوحة منشورة."""
        await self.refresh_extra_panels(guild)
        cfg = await self.store.config(guild.id)
        ch = guild.get_channel(cfg["panel_channel_id"] or 0)
        if not isinstance(ch, discord.TextChannel) or not cfg["panel_message_id"]:
            return False
        try:
            msg = await ch.fetch_message(cfg["panel_message_id"])
            files = await self.panel_files(guild, cfg)
            await msg.edit(embed=await self.panel_embed(guild, cfg, files), view=await self.panel_view(guild.id), attachments=files)
            return True
        except discord.HTTPException:
            return False

    # ───── فتح تذكرة ─────
    def _overwrites(self, guild: discord.Guild, user: discord.Member, roles: list[discord.Role]) -> dict[Any, discord.PermissionOverwrite]:
        base = dict(view_channel=True, send_messages=True, read_message_history=True, attach_files=True, embed_links=True)
        ow: dict[Any, discord.PermissionOverwrite] = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user: discord.PermissionOverwrite(**base),
            guild.me: discord.PermissionOverwrite(**base, manage_channels=True, manage_messages=True),
        }
        for r in roles:
            ow[r] = discord.PermissionOverwrite(**base, manage_messages=True)
        return ow

    async def _category(self, guild: discord.Guild, cfg: dict[str, Any]) -> discord.CategoryChannel | None:
        cat = guild.get_channel(cfg["category_id"] or 0)
        if isinstance(cat, discord.CategoryChannel):
            return cat
        try:   # مفيش كاتيجوري محددة: نعمل واحدة مخفية عن الكل
            cat = await guild.create_category("🎫 التذاكر", overwrites={guild.default_role: discord.PermissionOverwrite(view_channel=False)},
                                              reason="كاتيجوري التذاكر (تلقائي)")
            await self.store.set_config(guild.id, category_id=cat.id)
            return cat
        except discord.HTTPException:
            return None

    def ticket_embed(self, guild: discord.Guild, ticket: dict[str, Any], ttype: dict[str, Any] | None, cfg: dict[str, Any], card: bool = False) -> discord.Embed:
        owner = guild.get_member(ticket["user_id"])
        e = discord.Embed(title=f"🎫 تذكرة #{ticket['number']:04d} • {ticket['type_label']}", color=cfg["color"])
        welcome = (ttype or {}).get("welcome") or "اكتب مشكلتك أو طلبك بالتفصيل، وفريق الدعم هيرد عليك في أقرب وقت. 🙏"
        staff = " ".join(f"<@&{i}>" for i in ((ttype or {}).get("role_ids") or cfg["staff_role_ids"])) or "الفريق"
        e.description = render(welcome, user=owner.mention if owner else f"<@{ticket['user_id']}>", type=ticket["type_label"],
                               staff=staff, number=f"{ticket['number']:04d}", server=guild.name)
        e.add_field(name="صاحب التذكرة", value=f"<@{ticket['user_id']}>", inline=True)
        e.add_field(name="النوع", value=ticket["type_label"], inline=True)
        e.add_field(name="المستلم", value=f"<@{ticket['claimed_by']}>" if ticket.get("claimed_by") else "لسه متستلمتش", inline=True)
        e.add_field(name="اتفتحت", value=f"<t:{ticket['created_ts']}:R>", inline=True)
        if card:
            e.set_image(url="attachment://ticket_card.png")
        elif cfg["thumbnail"]:
            e.set_thumbnail(url=cfg["thumbnail"])
        e.set_footer(text="المسؤول عن التذكرة هو اللي بيقفلها • الرسايل بتتحفظ في نسخة HTML")
        return e

    async def open_ticket(self, interaction: discord.Interaction, type_id: int, answers: list | None = None) -> None:
        guild, user = interaction.guild, interaction.user
        if guild is None or not isinstance(user, discord.Member):
            return
        started = time.monotonic()
        try:   # أول حاجة نرد على ديسكورد، قبل أي قراية من الداتابيز
            if answers is None:
                await interaction.response.defer()
            else:   # جاي من فورم
                await interaction.response.defer(ephemeral=True, thinking=True)
        except discord.HTTPException as e:
            log.warning("tickets: ack failed after %.1fs: %s", time.monotonic() - started, e)
        log.info("tickets: ack %.2fs (gateway latency %.2fs)", time.monotonic() - started, self.bot.latency)
        if answers is None and interaction.message:   # نرجّع القايمة لحالتها الأولى
            try:
                await interaction.message.edit(view=await self.view_for(guild.id, interaction.message.id))
            except discord.HTTPException:
                pass

        async def say(msg: str) -> None:
            try:
                await interaction.followup.send(msg, ephemeral=True)
            except discord.HTTPException as e:
                log.warning("tickets: couldn't send followup to %s: %s", user.id, e)

        cfg = await self.store.config(guild.id)
        ttype = await self.store.get_type(type_id)
        if not ttype or ttype["guild_id"] != guild.id:
            return await say("❌ النوع ده مبقاش موجود، اطلب من الإدارة تحدّث اللوحة.")
        if girl_only_blocked(ttype["label"], [r.name for r in user.roles]):
            return await say(GIRL_ONLY_MSG)
        wait = OPEN_COOLDOWN - (time.monotonic() - self._cooldown.get(user.id, 0.0))
        if wait > 0:
            return await say(f"⏳ استنى {int(wait) + 1} ثواني وجرّب تاني.")
        n_open = await self.store.open_count(guild.id, user.id)
        if n_open >= cfg["max_open"]:
            return await say(f"🚫 عندك **{n_open}** تذاكر مفتوحة (الحد {cfg['max_open']}). اقفل واحدة قبل ما تفتح جديدة.")
        self._cooldown[user.id] = time.monotonic()

        roles = await self.staff_roles_for(guild, cfg, ttype)
        number = await self.store.next_number(guild.id)
        category = await self._category(guild, cfg)
        try:
            channel = await guild.create_text_channel(
                f"{slug(ttype['label'])}-{number:04d}", category=category, overwrites=self._overwrites(guild, user, roles),
                topic=f"تذكرة {ttype['label']} • صاحبها {user} ({user.id})", reason=f"تذكرة جديدة من {user}")
        except discord.Forbidden:
            self._cooldown.pop(user.id, None)
            return await say("❌ البوت معندوش صلاحية **Manage Channels** أو الكاتيجوري مقفولة عليه. بلّغ الإدارة.")
        except discord.HTTPException as e:
            self._cooldown.pop(user.id, None)
            return await say(f"❌ ديسكورد رفض إنشاء الروم: {e.text or e.status}")
        tid = await self.store.create(guild.id, user.id, type_id, ttype["label"], channel.id, number)
        self._channels[channel.id] = tid
        ticket = await self.store.by_id(tid)
        assert ticket is not None
        helper: Any = self.bot.get_cog("TicketAI")
        quiet = (helper is not None and helper.enabled(guild.id) and helper.available()
                 and type_id != INTERVIEW_TYPE)   # المساعد هو اللي هينادي إداري لما يحتاج
        pinged = [] if quiet else roles
        mentions = " ".join([user.mention, *(r.mention for r in pinged)])
        log.info("tickets: channel ready after %.2fs", time.monotonic() - started)
        await say(f"✅ اتفتحت تذكرتك: {channel.mention}")   # بنرد على العضو قبل ما نرسم الكارت
        try:
            card = await asyncio.wait_for(self.ticket_card_file(guild, user, ticket, cfg), 4)
        except asyncio.TimeoutError:
            card = None
        msg = await channel.send(content=mentions, embed=self.ticket_embed(guild, ticket, ttype, cfg, card is not None),
                                 view=ControlView(self, None, bool(cfg["claim"])), files=[card] if card else [],
                                 allowed_mentions=discord.AllowedMentions(users=[user], roles=pinged))
        try:
            await msg.pin()
        except discord.HTTPException:
            pass
        if answers:
            try:
                await ticket_forms.post_answers(channel, tid, answers)
            except discord.HTTPException:
                log.warning("tickets: couldn't post form answers in %s", channel.id, exc_info=True)
        assistant: Any = self.bot.get_cog("TicketAI")   # مساعد التذاكر (cogs/ticket_ai.py)
        if assistant is not None:
            await assistant.on_opened(channel, ticket, bool(answers))
        e = discord.Embed(title="🎫 تذكرة جديدة", color=0x2ECC71, description=f"{channel.mention} • **{ttype['label']}**")
        e.add_field(name="صاحبها", value=user.mention).add_field(name="الرقم", value=f"#{number:04d}")
        await self.send_log(guild, cfg, e)

    # ───── التحويل لتذكرة تانية ─────
    @commands.Cog.listener("on_message")
    async def _move_listener(self, message: discord.Message) -> None:
        """لو رد المساعد فيه العلامة: نشيلها، نفتح التذكرة المطلوبة، ونقفل التذكرة الغلط."""
        guild, ch = message.guild, message.channel
        if guild is None or self.bot.user is None or message.author.id != self.bot.user.id:
            return
        if not isinstance(ch, discord.TextChannel) or ch.id not in self._channels:
            return
        embed = message.embeds[0] if message.embeds else None
        found = MOVE_TAG.search(embed.description or "") if embed else None
        if embed is None:
            return
        if found is not None:
            wanted = (found.group(1) or "شراك").replace("*", "").strip()
            embed.description = MOVE_TAG.sub("", embed.description).replace("****", "").strip() or "تمام."
        else:   # المساعد محطش العلامة: نفهم الطلب من كلام العضو نفسه
            wanted = await self._asked_type(guild, ch, message)
            if wanted is None:
                return
            embed.description = f"ثانية واحدة، بشوف تذكرة **{wanted}**."
        try:
            await message.edit(embed=embed)
        except discord.HTTPException:
            pass
        if ch.id in self._moving:
            return
        self._moving.add(ch.id)
        try:
            await self._move_ticket(guild, ch, wanted)
        finally:
            self._moving.discard(ch.id)

    async def _asked_type(self, guild: discord.Guild, ch: discord.TextChannel, reply: discord.Message) -> str | None:
        ticket = await self.store.by_channel(ch.id)
        if not ticket or ticket["status"] != "open":
            return None
        try:
            history = [m async for m in ch.history(limit=12, before=reply)]
        except discord.HTTPException:
            return None
        if not history or history[0].author.id != ticket["user_id"]:
            return None   # مش رد على صاحب التذكرة
        texts = [m.content for m in history if m.author.id == ticket["user_id"]]
        types = await self.store.types(guild.id)
        wanted = wanted_type(texts, [t["label"].strip() for t in types])
        current = next((t["label"].strip() for t in types if t["id"] == ticket.get("type_id")), None)
        return None if wanted == current else wanted

    async def _move_ticket(self, guild: discord.Guild, old: discord.TextChannel, wanted: str) -> None:
        ticket = await self.store.by_channel(old.id)
        if not ticket or ticket["status"] != "open":
            return
        user = guild.get_member(ticket["user_id"])
        types = await self.store.types(guild.id)   # الاسم المطابق الأول، وبعدين الاسم اللي يحتويه
        ttype = next((t for t in types if t["label"].strip() == wanted), None) or next(
            (t for t in types if wanted and wanted in t["label"]), None)
        if user is None or ttype is None:
            log.warning("ticket move: member or ticket type not found in guild %s", guild.id)
            return await self._notice(old, "معرفتش أفتح التذكرة، افتحها من لوحة التذاكر.")
        if ticket.get("type_id") == ttype["id"]:
            return   # إحنا أصلًا في النوع المطلوب
        if girl_only_blocked(ttype["label"], [r.name for r in user.roles]):
            return await self._notice(old, GIRL_ONLY_MSG)

        row = await self.db.fetchone(
            "SELECT channel_id FROM tickets WHERE guild_id=? AND user_id=? AND type_id=? AND status='open'",
            (guild.id, user.id, ttype["id"]))
        channel = guild.get_channel(row["channel_id"] or 0) if row else None
        if channel is None:
            channel = await self._create_for(guild, user, ttype)
            if channel is None:
                return await self._notice(old, "معرفتش أفتح التذكرة، افتحها من لوحة التذاكر.")
        else:
            await channel.send(user.mention, allowed_mentions=discord.AllowedMentions(users=[user]))

        await self._notice(old, f"تذكرتك الجديدة: {channel.mention}")
        await self.close_ticket(guild, old, ticket, guild.me, f"اتحولت لتذكرة {ttype['label']}", notify_owner=False)

    async def _create_for(self, guild: discord.Guild, user: discord.Member, ttype: dict[str, Any]) -> discord.TextChannel | None:
        """فتح تذكرة من غير تفاعل، ومن غير منشن للإدارة."""
        cfg = await self.store.config(guild.id)
        roles = await self.staff_roles_for(guild, cfg, ttype)
        number = await self.store.next_number(guild.id)
        category = await self._category(guild, cfg)
        try:
            channel = await guild.create_text_channel(
                f"{slug(ttype['label'])}-{number:04d}", category=category,
                overwrites=self._overwrites(guild, user, roles),
                topic=f"تذكرة {ttype['label']} • صاحبها {user} ({user.id})", reason=f"تحويل تذكرة {user}")
        except discord.HTTPException as e:
            log.warning("ticket move: couldn't create channel: %s", e)
            return None
        tid = await self.store.create(guild.id, user.id, ttype["id"], ttype["label"], channel.id, number)
        self._channels[channel.id] = tid
        ticket = await self.store.by_id(tid)
        assert ticket is not None
        msg = await channel.send(content=user.mention, embed=self.ticket_embed(guild, ticket, ttype, cfg),
                                 view=ControlView(self, None, bool(cfg["claim"])),
                                 allowed_mentions=discord.AllowedMentions(users=[user], roles=False))
        try:
            await msg.pin()
        except discord.HTTPException:
            pass
        assistant: Any = self.bot.get_cog("TicketAI")
        if assistant is not None:
            await assistant.on_opened(channel, ticket, False)
        e = discord.Embed(title="🎫 تذكرة جديدة", color=0x2ECC71, description=f"{channel.mention} • **{ttype['label']}**")
        e.add_field(name="صاحبها", value=user.mention).add_field(name="الرقم", value=f"#{number:04d}")
        await self.send_log(guild, cfg, e)
        return channel

    # ───── اللوج والنسخة ─────
    async def send_log(self, guild: discord.Guild, cfg: dict[str, Any], embed: discord.Embed, file: discord.File | None = None) -> None:
        ch = guild.get_channel(cfg.get("log_channel_id") or 0)
        if not isinstance(ch, discord.TextChannel):
            return
        try:
            await ch.send(embed=embed, **({"file": file} if file else {}))
        except discord.HTTPException as e:
            log.warning("ticket log send failed in %s: %s", guild.id, e)

    async def build_file(self, guild: discord.Guild, channel: discord.TextChannel, ticket: dict[str, Any], reason: str = "") -> tuple[discord.File, int]:
        msgs: list[dict[str, Any]] = []
        async for m in channel.history(limit=HISTORY_LIMIT, oldest_first=True):
            embs = [" — ".join(x for x in (e.title, e.description) if x) for e in m.embeds if e.title or e.description]
            msgs.append({"author": m.author.display_name, "avatar": m.author.display_avatar.replace(size=64, format="png").url, "bot": m.author.bot,
                         "time": m.created_at.strftime("%Y-%m-%d %H:%M UTC"), "content": m.content, "embeds": embs,
                         "attachments": [(a.filename, a.url) for a in m.attachments]})
        owner = guild.get_member(ticket["user_id"])
        meta = {"رقم التذكرة": f"{ticket['number']:04d}", "النوع": ticket["type_label"], "صاحبها": f"{owner or ticket['user_id']}",
                "المستلم": f"{guild.get_member(ticket['claimed_by']) or ticket['claimed_by']}" if ticket.get("claimed_by") else "",
                "اتفتحت": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ticket["created_ts"])),
                "المدة": fmt_duration(int(time.time()) - ticket["created_ts"]), "سبب القفل": reason}
        html = build_transcript(guild.name, meta, msgs)
        data = html.encode("utf-8")
        if len(data) > 7 * 1024 * 1024:   # حد الرفع: نقصّ من الأول
            msgs = msgs[-1500:]
            data = build_transcript(guild.name, meta, msgs).encode("utf-8")
        return discord.File(io.BytesIO(data), filename=f"transcript-{ticket['number']:04d}.html"), len(msgs)

    # ───── قفل التذكرة ─────
    async def _ctx(self, interaction: discord.Interaction, *, staff_only: bool = False) -> tuple[discord.Guild, discord.TextChannel, dict[str, Any]] | None:
        """بيجيب (السيرفر، الروم، التذكرة) لو الروم ده تذكرة مفتوحة والمستخدم مسموح له؛ وإلا بيرد برسالة ويرجّع None."""
        guild, ch = interaction.guild, interaction.channel
        if guild is None or not isinstance(ch, discord.TextChannel):
            await interaction.response.send_message("الأمر ده بيشتغل جوه روم تذكرة بس.", ephemeral=True)
            return None
        ticket = await self.store.by_channel(ch.id)
        if not ticket or ticket["status"] != "open":
            await interaction.response.send_message("الروم ده مش تذكرة مفتوحة.", ephemeral=True)
            return None
        is_staff = await self.is_staff(interaction.user, ticket)
        if staff_only and not is_staff:
            await interaction.response.send_message("🔒 ده مخصوص لفريق الدعم.", ephemeral=True)
            return None
        if not staff_only and not is_staff and interaction.user.id != ticket["user_id"]:
            await interaction.response.send_message("🔒 مش مسموح لك تتحكم في التذكرة دي.", ephemeral=True)
            return None
        return guild, ch, ticket

    async def can_close(self, user: discord.abc.User, ticket: dict[str, Any]) -> bool:
        """المستلم أو الإدارة. لو نظام الاستلام مقفول من الإعدادات: أي حد من الفريق."""
        if self.is_admin(user) or ticket.get("claimed_by") == user.id:
            return True
        cfg = await self.store.config(user.guild.id)  # type: ignore[union-attr]
        return not cfg["claim"] and await self.is_staff(user, ticket)

    async def _close_ctx(self, interaction: discord.Interaction):
        ctx = await self._ctx(interaction)
        if ctx is not None and not await self.can_close(interaction.user, ctx[2]):
            await interaction.response.send_message("🔒 المسؤول عن التذكرة بس هو اللي يقدر يقفلها.", ephemeral=True)
            return None
        return ctx

    async def on_close_button(self, interaction: discord.Interaction) -> None:
        if await self._close_ctx(interaction) is not None:
            await interaction.response.send_modal(CloseModal(self))

    async def do_close_from_interaction(self, interaction: discord.Interaction, reason: str) -> None:
        ctx = await self._close_ctx(interaction)
        if ctx is None:
            return
        guild, ch, ticket = ctx
        await interaction.response.send_message("⏳ بقفل التذكرة وبجهّز النسخة…", ephemeral=True)
        await self.close_ticket(guild, ch, ticket, interaction.user, reason)

    async def close_ticket(self, guild: discord.Guild, ch: discord.TextChannel, ticket: dict[str, Any], closer: discord.abc.User | None, reason: str,
                           notify_owner: bool = True) -> None:
        cfg = await self.store.config(guild.id)
        delay = int(cfg["close_delay"])
        await self.store.close(ticket["id"], closer.id if closer else None, reason, int(time.time()) + delay)
        self._channels.pop(ch.id, None)
        ticket = (await self.store.by_id(ticket["id"])) or ticket
        file: discord.File | None = None
        count = 0
        try:
            file, count = await self.build_file(guild, ch, ticket, reason)
        except discord.HTTPException as e:
            log.warning("transcript failed for ticket %s: %s", ticket["id"], e)
        owner = guild.get_member(ticket["user_id"])
        if owner is not None:   # صاحب التذكرة يفضل شايف الروم بس مبيكتبش
            try:
                await ch.set_permissions(owner, view_channel=True, send_messages=False, read_message_history=True)
            except discord.HTTPException:
                pass
        duration = fmt_duration(int(time.time()) - ticket["created_ts"])
        e = discord.Embed(title=f"🔒 اتقفلت تذكرة #{ticket['number']:04d}", color=0xE74C3C)
        e.add_field(name="النوع", value=ticket["type_label"]).add_field(name="صاحبها", value=f"<@{ticket['user_id']}>")
        e.add_field(name="المستلم", value=f"<@{ticket['claimed_by']}>" if ticket.get("claimed_by") else "—")
        e.add_field(name="اتقفلت بواسطة", value=closer.mention if closer else "تلقائي (عدم نشاط)").add_field(name="المدة", value=duration).add_field(name="الرسايل", value=str(count))
        e.add_field(name="السبب", value=reason or "—", inline=False)
        assistant: Any = self.bot.get_cog("TicketAI")
        if assistant is not None:
            summary = await assistant.close_summary(ch, ticket)
            if summary:
                e.add_field(name="📝 ملخص المساعد", value=summary, inline=False)
        if file is not None:
            await self.send_log(guild, cfg, e, discord.File(io.BytesIO(file.fp.getvalue()), filename=file.filename))  # type: ignore[union-attr]
        else:
            await self.send_log(guild, cfg, e)
        if notify_owner and cfg["dm_transcript"] and owner is not None and not owner.bot:
            await self._dm_owner(guild, owner, ticket, file, reason, bool(cfg["rating"]))
        msg = discord.Embed(color=0xE74C3C, title="🔒 التذكرة اتقفلت",
                            description=(f"اتقفلت بواسطة {closer.mention}" if closer else "اتقفلت تلقائيًا لعدم النشاط")
                            + (f"\n**السبب:** {reason}" if reason else "")
                            + (f"\nالروم هيتمسح بعد **{delay}** ثانية." if delay else ""))
        try:
            await ch.send(embed=msg, view=ClosedView(self) if delay else discord.utils.MISSING)
        except discord.HTTPException:
            pass
        self._schedule_delete(ch.id, ticket["id"], delay)

    async def _dm_owner(self, guild: discord.Guild, owner: discord.Member, ticket: dict[str, Any], file: discord.File | None, reason: str, rating: bool) -> None:
        e = discord.Embed(title=f"🎫 اتقفلت تذكرتك في {guild.name}", color=0x8B5CF6,
                          description=f"**#{ticket['number']:04d} • {ticket['type_label']}**\n" + (f"السبب: {reason}\n" if reason else "")
                          + ("نسخة المحادثة مرفقة. " if file else "") + ("\nقيّم الدعم اللي خدته 👇" if rating else ""))
        view = None
        if rating:
            view = discord.ui.View(timeout=None)
            for n in range(1, 6):
                view.add_item(RatingButton(ticket["id"], n))
        try:
            kw: dict[str, Any] = {"embed": e}
            if view:
                kw["view"] = view
            if file is not None:
                kw["file"] = discord.File(io.BytesIO(file.fp.getvalue()), filename=file.filename)  # type: ignore[union-attr]
            await owner.send(**kw)
        except discord.HTTPException:
            pass   # الخاص مقفول عند العضو

    def _schedule_delete(self, channel_id: int, tid: int, delay: int) -> None:
        old = self._closing.pop(channel_id, None)
        if old:
            old.cancel()
        self._closing[channel_id] = asyncio.create_task(self._delete_later(channel_id, tid, delay))

    async def _delete_later(self, channel_id: int, tid: int, delay: int) -> None:
        try:
            await asyncio.sleep(delay)
            t = await self.store.by_id(tid)
            if not t or t["status"] != "closed":
                return
            ch = self.bot.get_channel(channel_id)
            if ch is not None:
                try:
                    await ch.delete(reason=f"تذكرة #{t['number']:04d} اتقفلت")
                except discord.HTTPException as e:
                    log.warning("ticket channel delete failed: %s", e)
            await self.store.mark_deleted(tid)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("ticket delete task failed")
        finally:
            self._closing.pop(channel_id, None)

    async def on_reopen_button(self, interaction: discord.Interaction) -> None:
        guild, ch = interaction.guild, interaction.channel
        if guild is None or not isinstance(ch, discord.TextChannel):
            return
        ticket = await self.store.by_channel(ch.id)
        if not ticket or ticket["status"] != "closed":
            return await interaction.response.send_message("التذكرة دي مش مقفولة.", ephemeral=True)
        if not await self.is_staff(interaction.user, ticket):
            return await interaction.response.send_message("🔒 إعادة الفتح لفريق الدعم بس.", ephemeral=True)
        task = self._closing.pop(ch.id, None)
        if task:
            task.cancel()
        await self.store.reopen(ticket["id"])
        self._channels[ch.id] = ticket["id"]
        owner = guild.get_member(ticket["user_id"])
        if owner is not None:
            try:
                await ch.set_permissions(owner, view_channel=True, send_messages=True, read_message_history=True, attach_files=True, embed_links=True)
            except discord.HTTPException:
                pass
        await interaction.response.edit_message(embed=discord.Embed(color=0x2ECC71, title="🔓 التذكرة اتفتحت تاني",
                                                                    description=f"بواسطة {interaction.user.mention}"), view=None)

    # ───── استلام / نسخة / أعضاء ─────
    async def on_claim_button(self, interaction: discord.Interaction) -> None:
        async with self._claim_lock:   # عشان لو اتنين داسوا في نفس اللحظة واحد بس يستلم
            ctx = await self._ctx(interaction, staff_only=True)
            if ctx is None:
                return
            guild, ch, ticket = ctx
            me = interaction.user.id
            old = ticket.get("claimed_by")
            if not old:
                return await interaction.response.send_message("التذكرة بتتستلم لوحدها بأول رد من مشرف.", ephemeral=True)
            if old != me and not self.is_admin(interaction.user):
                return await interaction.response.send_message(f"🙋 التذكرة دي مستلمها <@{old}> بالفعل.", ephemeral=True)
            new = None
            await self.store.set_claim(ticket["id"], new)
            ticket["claimed_by"] = new
            cfg = await self.store.config(guild.id)
            ttype = await self.store.get_type(ticket["type_id"]) if ticket.get("type_id") else None
            has_card = any(a.filename == "ticket_card.png" for a in interaction.message.attachments) if interaction.message else False
            await interaction.response.edit_message(embed=self.ticket_embed(guild, ticket, ttype, cfg, has_card), view=ControlView(self, new, bool(cfg["claim"])))
            ok = await self.set_claim_visibility(ch, old, new)
        await ch.send(embed=discord.Embed(color=0x2ECC71 if new else 0x95A5A6,
                                          description=(f"🙋 {interaction.user.mention} استلم التذكرة" if new else f"↩️ {interaction.user.mention} سابها للفريق")))
        if not ok:
            await interaction.followup.send("⚠️ معرفتش أعدّل ظهور الروم. اتأكد إن البوت معاه **Manage Channels** و**Manage Roles**.", ephemeral=True)

    async def set_claim_visibility(self, ch: discord.TextChannel, old: int | None, new: int | None) -> bool:
        """لما حد يستلم: التذكرة تختفي عن رولات الفريق ويفضل شايفها المستلم. ولما يسيبها ترجع تظهر لهم."""
        guild = ch.guild
        overwrites = dict(ch.overwrites)
        for target, ow in overwrites.items():
            if isinstance(target, discord.Role) and target != guild.default_role:
                ow.view_channel = not new
        ticket = await self.store.by_channel(ch.id)
        if old and old != new and (not ticket or old != ticket["user_id"]):
            prev = guild.get_member(old)
            if prev is not None:
                overwrites.pop(prev, None)
        member = guild.get_member(new) if new else None
        if member is not None:
            overwrites[member] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                                             attach_files=True, embed_links=True, manage_messages=True)
        try:
            await ch.edit(overwrites=overwrites, reason="استلام/ترك التذكرة")
        except discord.HTTPException as e:
            log.warning("tickets: claim visibility failed in %s: %s", ch.id, e)
            return False
        return True

    async def on_transcript_button(self, interaction: discord.Interaction) -> None:
        ctx = await self._ctx(interaction, staff_only=True)
        if ctx is None:
            return
        guild, ch, ticket = ctx
        await interaction.response.defer(ephemeral=True, thinking=True)
        file, count = await self.build_file(guild, ch, ticket)
        await interaction.followup.send(f"📄 نسخة التذكرة ({count} رسالة):", file=file, ephemeral=True)

    async def on_members_button(self, interaction: discord.Interaction, *, add: bool) -> None:
        if await self._ctx(interaction, staff_only=True) is None:
            return
        await interaction.response.send_message("اختار الأعضاء:", view=MembersView(self, add), ephemeral=True)

    async def apply_members(self, interaction: discord.Interaction, users: list[discord.abc.User], add: bool) -> None:
        guild, ch = interaction.guild, interaction.channel
        ticket = await self.store.by_channel(ch.id) if ch else None
        if guild is None or not isinstance(ch, discord.TextChannel) or not ticket:
            return await interaction.response.edit_message(content="الروم ده مش تذكرة.", view=None)
        done = []
        for u in users:
            if u.bot or u.id == ticket["user_id"]:
                continue
            m = guild.get_member(u.id)
            if m is None:
                continue
            if add:
                await ch.set_permissions(m, view_channel=True, send_messages=True, read_message_history=True, attach_files=True, embed_links=True)
            else:
                await ch.set_permissions(m, overwrite=None)
            done.append(m.mention)
        await interaction.response.edit_message(content=("✅ " + ("اتضاف: " if add else "اتشال: ") + " ".join(done)) if done else "مفيش حد صالح للإضافة/الإزالة.", view=None)
        if done:
            await ch.send(embed=discord.Embed(color=0x3498DB, description=f"{'➕ اتضاف' if add else '➖ اتشال'} {' '.join(done)} بواسطة {interaction.user.mention}"))

    async def bring_members(self, message: discord.Message, ids: list[int]) -> None:
        """اختصار «هات @عضو»: الفريق بس بيضيف العضو للتذكرة وبينبّهه بمنشن."""
        ch, guild = message.channel, message.guild
        ticket = await self.store.by_channel(ch.id)
        if guild is None or not isinstance(ch, discord.TextChannel) or not ticket or ticket["status"] != "open":
            return
        if not await self.is_staff(message.author, ticket):
            return   # العضو العادي بيكتب «هات فلان» عادي، مفيش رد ولا صلاحيات
        added: list[str] = []
        skipped: list[str] = []
        for uid in ids:
            m = guild.get_member(uid)
            if m is None:
                try:
                    m = await guild.fetch_member(uid)
                except discord.HTTPException:
                    skipped.append(f"`{uid}` مش في السيرفر")
                    continue
            if m.bot:
                skipped.append(f"{m.mention} بوت")
            elif m.id == ticket["user_id"] or ch.permissions_for(m).view_channel and ch.overwrites_for(m).view_channel:
                skipped.append(f"{m.mention} موجود أصلًا")
            else:
                try:
                    await ch.set_permissions(m, view_channel=True, send_messages=True, read_message_history=True,
                                             attach_files=True, embed_links=True, reason=f"هات: {message.author}")
                except discord.HTTPException:
                    skipped.append(f"{m.mention} معرفتش أضيفه (صلاحيات)")
                    continue
                added.append(m.mention)
        lines = []
        if added:
            lines.append(f"➕ اتضاف {' '.join(added)} للتذكرة بواسطة {message.author.mention}")
        if skipped:
            lines.append("⚠️ " + "، ".join(skipped))
        try:
            await ch.send(embed=discord.Embed(color=0x3498DB if added else 0xF39C12, description="\n".join(lines)),
                          allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            pass

    # ───── الاختصارات النصية ─────
    async def _notice(self, ch: discord.TextChannel, text: str, color: int = 0xF39C12) -> None:
        try:
            await ch.send(embed=discord.Embed(color=color, description=text))
        except discord.HTTPException:
            pass

    async def _find_members(self, guild: discord.Guild, arg: str) -> list[discord.Member]:
        """منشن أو ID (لحد 5)، أو يوزر/اسم مطابق بالظبط."""
        ids = list(dict.fromkeys(int(m.group(1) or m.group(2)) for m in _USER_REF.finditer(arg)))[:5]
        if ids:
            found = []
            for uid in ids:
                m = guild.get_member(uid)
                if m is None:
                    try:
                        m = await guild.fetch_member(uid)
                    except discord.HTTPException:
                        continue
                found.append(m)
            return found
        name = arg.lstrip("@").strip()
        if not name:
            return []
        pool = list(guild.members)
        try:
            pool += await guild.query_members(query=name, limit=100)
        except (asyncio.TimeoutError, discord.ClientException):
            pass
        key = name.casefold()
        by_user = {m.id: m for m in pool if m.name.casefold() == key}
        if by_user:   # اليوزر ليه الأولوية على الاسم الظاهر
            return list(by_user.values())
        return list({m.id: m for m in pool if key in ((m.global_name or "").casefold(), m.display_name.casefold())}.values())

    async def run_shortcut(self, message: discord.Message, action: str, arg: str) -> None:
        ch, guild, author = message.channel, message.guild, message.author
        if guild is None or not isinstance(ch, discord.TextChannel):
            return
        ticket = await self.store.by_channel(ch.id)
        if not ticket or ticket["status"] != "open":
            return
        staff = await self.is_staff(author, ticket)
        if action == "close":   # زي زرار القفل: الفريق أو صاحب التذكرة
            if await self.can_close(author, ticket):
                await self._notice(ch, "⏳ بقفل التذكرة وبجهّز النسخة…", 0xE74C3C)
                await self.close_ticket(guild, ch, ticket, author, arg[:400])
            else:
                await self._notice(ch, "🔒 المسؤول عن التذكرة بس هو اللي يقدر يقفلها.")
            return
        if not staff:
            return
        members = await self._find_members(guild, arg)
        if not members:
            return await self._notice(ch, "❌ مش لاقي العضو. اكتب الأمر وبعده المنشن أو اليوزر أو الـ ID.")
        if len(members) > 1 and not _USER_REF.search(arg):
            return await self._notice(ch, "⚠️ فيه أكتر من عضو بالاسم ده، استخدم اليوزر أو الـ ID.")
        if action == "add":
            return await self.bring_members(message, [m.id for m in members])
        for m in members:
            await self._kick(ch, author, m)

    async def _kick(self, ch: discord.TextChannel, author: discord.Member, m: discord.Member) -> None:
        async with self._claim_lock:
            ticket = await self.store.by_channel(ch.id)
            if not ticket or ticket["status"] != "open":
                return
            if m.id == ticket["user_id"]:
                return await self._notice(ch, "❌ مينفعش تطرد صاحب التذكرة.")
            if m.bot:
                return await self._notice(ch, "❌ مينفعش تطرد بوت.")
            if m.guild_permissions.administrator:
                return await self._notice(ch, f"❌ {m.mention} معاه Administrator ومينفعش يتطرد.")
            claimed = ticket.get("claimed_by") == m.id
            if claimed and author.id != m.id and not self.is_admin(author):
                return await self._notice(ch, "❌ المستلم ميتطردش غير من إداري.")
            try:
                if claimed:
                    await self.store.set_claim(ticket["id"], None)
                    await self.set_claim_visibility(ch, m.id, None)
                # لو معاه رول فريق على الروم لازم منع صريح، وإلا كفاية نشيل إضافته
                staff_role = any(isinstance(t, discord.Role) and not t.is_default() and t in m.roles for t in ch.overwrites)
                deny = discord.PermissionOverwrite(view_channel=False) if staff_role or m.guild_permissions.manage_channels else None
                await ch.set_permissions(m, overwrite=deny)
            except discord.HTTPException:
                return await self._notice(ch, f"❌ معرفتش أطرد {m.mention} (صلاحيات).")
        await self._notice(ch, f"➖ اتطرد {m.mention} بواسطة {author.mention}", 0x3498DB)

    async def _auto_claim(self, message: discord.Message) -> None:
        """أول مشرف يرد في التذكرة هو اللي يستلمها."""
        ch, guild, author = message.channel, message.guild, message.author
        if guild is None or not isinstance(ch, discord.TextChannel) or not isinstance(author, discord.Member):
            return
        async with self._claim_lock:
            cfg = await self.store.config(guild.id)
            ticket = await self.store.by_channel(ch.id)
            if not cfg["claim"] or not ticket or ticket["status"] != "open" or ticket.get("claimed_by"):
                return
            if author.id == ticket["user_id"] or not await self.is_staff(author, ticket):
                return
            old = None
            await self.store.set_claim(ticket["id"], author.id)
            ticket["claimed_by"] = author.id
            ok = await self.set_claim_visibility(ch, old, author.id)
        await self._notice(ch, f"🙋 {author.mention} استلم التذكرة", 0x2ECC71)
        if not ok:
            await self._notice(ch, "⚠️ معرفتش أعدّل ظهور الروم. راجع صلاحيات البوت.")
        try:   # نحدّث رسالة التذكرة الأساسية (المستلم + الزرار)
            async for first in ch.history(limit=5, oldest_first=True):
                if first.author.id == guild.me.id and first.components and first.embeds:
                    ttype = await self.store.get_type(ticket["type_id"]) if ticket.get("type_id") else None
                    has_card = any(a.filename == "ticket_card.png" for a in first.attachments)
                    await first.edit(embed=self.ticket_embed(guild, ticket, ttype, cfg, has_card), view=ControlView(self, author.id, True))
                    break
        except discord.HTTPException:
            pass

    # ───── التقييم ─────
    async def on_rating(self, interaction: discord.Interaction, tid: int, stars: int) -> None:
        ticket = await self.store.by_id(tid)
        if not ticket or interaction.user.id != ticket["user_id"]:
            return await interaction.response.send_message("التقييم ده مش ليك.", ephemeral=True)
        if ticket.get("rating"):
            return await interaction.response.send_message("قيّمت التذكرة دي قبل كده، شكرًا ❤️", ephemeral=True)
        await self.store.rate(tid, stars)
        await interaction.response.edit_message(embed=discord.Embed(color=0xF1C40F, title="شكرًا على تقييمك!", description="⭐" * stars), view=None)
        guild = self.bot.get_guild(ticket["guild_id"])
        if guild is not None:
            cfg = await self.store.config(guild.id)
            e = discord.Embed(title=f"⭐ تقييم تذكرة #{ticket['number']:04d}", color=0xF1C40F, description="⭐" * stars + f"  ({stars}/5)")
            e.add_field(name="صاحبها", value=f"<@{ticket['user_id']}>").add_field(name="المستلم", value=f"<@{ticket['claimed_by']}>" if ticket.get("claimed_by") else "—")
            await self.send_log(guild, cfg, e)

    # ───── أحداث ─────
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        tid = self._channels.get(message.channel.id)
        if tid is None or message.author.bot:
            return
        cmd = parse_shortcut(message.content)
        if cmd is not None:
            await self.run_shortcut(message, *cmd)
            return
        ids = parse_bring(message.content)
        if ids is not None and isinstance(message.channel, discord.TextChannel):
            await self.bring_members(message, ids)
            return
        await self._auto_claim(message)
        now = time.monotonic()
        if now - self._touched.get(message.channel.id, 0.0) > 120:   # بنكتب النشاط في الداتابيز كل دقيقتين بالكتير
            self._touched[message.channel.id] = now
            await self.store.touch(tid)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        tid = self._channels.pop(channel.id, None)
        if tid is not None:
            await self.store.close(tid, None, "الروم اتمسح يدويًا", None)
            await self.store.mark_deleted(tid)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        rows = await self.db.fetchall("SELECT channel_id FROM tickets WHERE guild_id=? AND user_id=? AND status='open' AND channel_id IS NOT NULL", (member.guild.id, member.id))
        for r in rows:
            ch = member.guild.get_channel(r["channel_id"])
            if isinstance(ch, discord.TextChannel):
                try:
                    await ch.send(embed=discord.Embed(color=0xF39C12, description=f"⚠️ صاحب التذكرة **{member}** غادر السيرفر. تقدروا تقفلوها."))
                except discord.HTTPException:
                    pass

    @tasks.loop(minutes=20)
    async def inactive_loop(self) -> None:
        rows = await self.db.fetchall("SELECT guild_id, inactive_hours FROM ticket_config WHERE inactive_hours>0")
        for r in rows:
            guild = self.bot.get_guild(r["guild_id"])
            if guild is None:
                continue
            for t in await self.store.inactive(guild.id, int(time.time()) - r["inactive_hours"] * 3600):
                ch = guild.get_channel(t["channel_id"])
                if isinstance(ch, discord.TextChannel):
                    try:
                        await self.close_ticket(guild, ch, t, None, f"اتقفلت تلقائيًا بعد {r['inactive_hours']} ساعة من غير نشاط")
                    except Exception:
                        log.exception("auto-close failed for ticket %s", t["id"])

    @inactive_loop.before_loop
    async def _before(self) -> None:
        await self.bot.wait_until_ready()

    # ───── لوحة الإعداد: الملخص ─────
    async def setup_embed(self, guild: discord.Guild) -> discord.Embed:
        cfg = await self.store.config(guild.id)
        types = await self.store.types(guild.id)
        st = await self.store.stats(guild.id)
        panel, cat, logc = (guild.get_channel(cfg[k] or 0) for k in ("panel_channel_id", "category_id", "log_channel_id"))
        ok = lambda b: "✅" if b else "❌"  # noqa: E731
        e = discord.Embed(title="⚙️ إعداد نظام التذاكر", color=cfg["color"],
                          description="اضبط كل حاجة من الأزرار تحت، وبعدها انشر اللوحة. أي تعديل بيتطبّق على اللوحة المنشورة تلقائيًا.")
        e.add_field(name="اللوحة", value=f"{ok(panel)} {panel.mention if panel else 'لسه متنشرتش'}", inline=True)
        e.add_field(name="الأنواع", value=f"{ok(types)} {len(types)}/{MAX_TYPES}", inline=True)
        e.add_field(name="رولات الدعم", value=" ".join(f"<@&{i}>" for i in cfg["staff_role_ids"]) or "❌ مفيش (الأدمن بس هيشوف التذاكر)", inline=False)
        e.add_field(name="الكاتيجوري", value=f"**{cat.name}**" if cat else "تلقائي (🎫 التذاكر)", inline=True)
        e.add_field(name="روم اللوج", value=logc.mention if logc else "❌ مفيش", inline=True)
        e.add_field(name="الخيارات", value=(f"{ok(cfg['claim'])} استلام • {ok(cfg['rating'])} تقييم • {ok(cfg['dm_transcript'])} نسخة بالخاص • {ok(cfg['auto_images'])} صور تلقائية\n"
                                            f"حد التذاكر **{cfg['max_open']}** • حذف بعد القفل **{cfg['close_delay']}ث** • "
                                            f"قفل تلقائي {'بعد **%d** ساعة' % cfg['inactive_hours'] if cfg['inactive_hours'] else 'معطل'}"), inline=False)
        avg = f" • متوسط التقييم **{st['avg_rating']}**⭐" if st["avg_rating"] else ""
        e.add_field(name="إحصائيات", value=f"مفتوحة **{st['open']}** • الكل **{st['total']}**{avg}", inline=False)
        return e

    # ───── واجهة الداشبورد (الويب) ─────
    @staticmethod
    def _sid(v: Any) -> int | None:
        try:
            return int(v) if v not in (None, "", 0, "0") else None
        except (TypeError, ValueError):
            return None

    async def web_view(self, guild: discord.Guild) -> dict[str, Any]:
        """كل إعدادات التذاكر + الأنواع + القوايم (رولات/رومات/إيموجي) للداشبورد."""
        cfg = await self.store.config(guild.id)
        types = await self.store.types(guild.id)
        st = await self.store.stats(guild.id)
        pch, pmid = cfg.get("panel_channel_id"), cfg.get("panel_message_id")
        published = bool(pch and pmid and guild.get_channel(pch))
        emojis = [{"id": str(e.id), "name": e.name, "animated": e.animated, "url": str(e.url), "mention": str(e)}
                  for e in guild.emojis if e.available]
        forms = {t["id"]: await ticket_forms.get_form(self.db, t["id"]) for t in types}
        acfg = await self.apply.db.config(guild.id)
        labels = labels_of(acfg)
        return {
            "apply": {
                "enabled": bool(acfg["enabled"]), "channel_id": str(acfg["channel_id"]) if acfg["channel_id"] else None,
                "reviewer_roles": [str(i) for i in acfg["reviewer_ids"]], "grant_roles": [str(i) for i in acfg["grant_ids"]],
                "min_age": acfg["min_age"], "cooldown_days": acfg["cooldown_days"], "tag": acfg["tag"] or "", "link": acfg["link"] or "",
                "questions": [{"key": q[0], "label": labels[q[0]]} for q in QUESTIONS],
            },
            "available": True,
            "extra_panels": self._web_extra(guild),
            "ai": await self._web_ai_view(guild),
            "config": {
                "title": cfg["title"], "description": cfg["description"], "color": f"#{cfg['color']:06X}", "footer": cfg["footer"] or "",
                "thumbnail": cfg["thumbnail"] or "", "image": cfg["image"] or "",
                "thumb_upload": self.upload_path(guild.id, "thumb") is not None, "banner_upload": self.upload_path(guild.id, "banner") is not None,
                "claim": bool(cfg["claim"]), "rating": bool(cfg["rating"]), "dm_transcript": bool(cfg["dm_transcript"]), "auto_images": bool(cfg["auto_images"]),
                "max_open": int(cfg["max_open"]), "close_delay": int(cfg["close_delay"]), "inactive_hours": int(cfg["inactive_hours"]),
                "staff_role_ids": [str(i) for i in cfg["staff_role_ids"]],
                "category_id": str(cfg["category_id"]) if cfg.get("category_id") else None,
                "log_channel_id": str(cfg["log_channel_id"]) if cfg.get("log_channel_id") else None,
            },
            "types": [{"id": t["id"], "label": t["label"], "description": t["description"] or "", "emoji": t["emoji"] or "",
                       "welcome": t["welcome"] or "", "role_ids": [str(i) for i in t["role_ids"]],
                       "questions": forms[t["id"]]["questions"],
                       "accept_role_id": str(forms[t["id"]]["accept_role"]) if forms[t["id"]]["accept_role"] else None} for t in types],
            "max_types": MAX_TYPES,
            "panel": {"published": published, "channel_id": str(pch) if published else None,
                      "url": f"https://discord.com/channels/{guild.id}/{pch}/{pmid}" if published else None},
            "stats": {"open": st["open"], "total": st["total"], "avg_rating": st["avg_rating"]},
            "roles": [{"id": str(r.id), "name": r.name, "color": f"#{r.color.value:06x}" if r.color.value else ""}
                      for r in sorted(guild.roles, key=lambda r: -r.position) if not r.is_default() and not r.managed],
            "channels": [{"id": str(c.id), "name": c.name, "type": "text"} for c in guild.text_channels]
                        + [{"id": str(c.id), "name": c.name, "type": "category"} for c in guild.categories],
            "emojis": emojis, "emoji_limit": guild.emoji_limit,
            "emoji_count": sum(1 for e in guild.emojis if not e.animated),
        }

    def _web_extra(self, guild: discord.Guild) -> list[dict[str, Any]]:
        out = []
        for p in self.extra_panels(guild.id):
            ch = guild.get_channel(p["channel_id"])
            out.append({"message_id": str(p["message_id"]), "title": p["title"], "types": p["types"],
                        "channel": ch.name if ch else "روم ممسوح",
                        "url": f"https://discord.com/channels/{guild.id}/{p['channel_id']}/{p['message_id']}"})
        return out

    async def _web_ai_view(self, guild: discord.Guild) -> dict[str, Any] | None:
        ai: Any = self.bot.get_cog("TicketAI")
        if ai is None:
            return None
        cfg = await ai.config(guild.id)
        rows = await self.db.fetchall(
            "SELECT id, question, answer FROM ticket_ai_knowledge WHERE guild_id=? ORDER BY id DESC", (guild.id,))
        return {
            "enabled": ai.enabled(guild.id), "has_key": bool(ai.available()),
            "ask_role_id": str(cfg["ask_role_id"]) if cfg["ask_role_id"] else None,
            "ask_channel_id": str(cfg["ask_channel_id"]) if cfg["ask_channel_id"] else None,
            "total": len(rows),
            "knowledge": [{"id": r["id"], "question": r["question"], "answer": r["answer"][:200]} for r in rows[:100]],
        }

    async def web_ai(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        """إعدادات المساعد الذكي ومعلوماته من الداشبورد."""
        ai: Any = self.bot.get_cog("TicketAI")
        if ai is None:
            raise WebBad("unavailable", 502)
        op = body.get("op")
        if op == "save":
            role = self._sid(body.get("ask_role_id"))
            room = self._sid(body.get("ask_channel_id"))
            if role and guild.get_role(role) is None:
                raise WebBad("role")
            if room and not isinstance(guild.get_channel(room), discord.TextChannel):
                raise WebBad("channel")
            await ai.set_enabled(guild.id, bool(body.get("enabled")))
            await ai.set_config(guild.id, "ask_role_id", role)
            await ai.set_config(guild.id, "ask_channel_id", room)
            message = "اتحفظت إعدادات المساعد"
        elif op == "add":
            question = str(body.get("question") or "").strip()
            answer = str(body.get("answer") or "").strip()
            if not 1 <= len(question) <= 300 or not 1 <= len(answer) <= 4000:
                raise WebBad("knowledge")
            await ai.add_knowledge(guild.id, question, answer, 0)
            message = "المساعد اتعلّم المعلومة"
        elif op == "delete":
            number = self._sid(body.get("id"))
            if not number or not await self.db.execute(
                    "DELETE FROM ticket_ai_knowledge WHERE guild_id=? AND id=?", (guild.id, number)):
                raise WebBad("invalid")
            message = "اتمسحت المعلومة"
        else:
            raise WebBad("invalid")
        return {**await self.web_view(guild), "message": message}

    async def _web_extra_op(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        if body.get("op") == "extra_remove":
            gone = [p for p in self.extra_panels(guild.id) if str(p["message_id"]) == str(body.get("message_id"))]
            if not gone:
                raise WebBad("invalid")
            await self.remove_extra_panels(guild, gone)
            return {**await self.web_view(guild), "message": "اتمسحت اللوحة"}
        ch = guild.get_channel(self._sid(body.get("channel_id")) or 0)
        if not isinstance(ch, discord.TextChannel):
            raise WebBad("channel")
        title = str(body.get("title") or "").strip()
        desc = str(body.get("description") or "").strip()
        image = str(body.get("image") or "").strip()
        if not 1 <= len(title) <= 200:
            raise WebBad("title")
        if len(desc) > 2000:
            raise WebBad("description")
        if image and not (image.startswith("https://") and clean_url(image)):
            raise WebBad("bad_url")
        have = {t["id"] for t in await self.store.types(guild.id)}
        raw = body.get("types")
        types = list(dict.fromkeys(i for i in (self._sid(x) for x in raw) if i in have))[:25] if isinstance(raw, list) else []
        if not types:
            raise WebBad("no_types")
        panel = {"channel_id": ch.id, "message_id": 0, "title": title, "description": desc, "image": image, "types": types}
        try:
            await self.add_extra_panel(guild, ch, panel)
        except discord.Forbidden:
            raise WebBad("no_perm", 403)
        return {**await self.web_view(guild), "message": "اتنشرت اللوحة الإضافية"}

    async def _web_refresh(self, guild: discord.Guild) -> bool:
        try:
            return await self.refresh_panel(guild)
        except Exception:   # noqa: BLE001
            log.exception("ticket panel refresh failed in %s", guild.id)
            return False

    async def web_save(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        c = body.get("config")
        if not isinstance(c, dict):
            raise WebBad("invalid")
        cur = await self.store.config(guild.id)
        f: dict[str, Any] = {}
        if "title" in c:
            v = str(c["title"] or "").strip()
            if not 1 <= len(v) <= 80:
                raise WebBad("title")
            f["title"] = v
        if "description" in c:
            v = str(c["description"] or "").strip()
            if not 1 <= len(v) <= 1500:
                raise WebBad("description")
            f["description"] = v
        if "color" in c:
            if not _HEX.match(str(c["color"] or "").strip()):
                raise WebBad("color")
            f["color"] = parse_color(str(c["color"]), cur["color"])
        if "footer" in c:
            v = str(c["footer"] or "").strip()
            if len(v) > 100:
                raise WebBad("footer")
            f["footer"] = v
        for key, kind in (("thumbnail", "thumb"), ("image", "banner")):
            if key in c:
                raw = str(c[key] or "").strip()
                if raw and not clean_url(raw):
                    raise WebBad("bad_url")
                f[key] = raw
                if raw:   # اللينك أقوى من الصورة المرفوعة
                    await asyncio.to_thread(self.remove_upload, guild.id, kind)
        for key in ("claim", "rating", "dm_transcript", "auto_images"):
            if key in c:
                f[key] = 1 if c[key] else 0
        for key, lo, hi in (("max_open", 1, 10), ("close_delay", 0, 300), ("inactive_hours", 0, 720)):
            if key in c:
                try:
                    f[key] = min(hi, max(lo, int(c[key])))
                except (TypeError, ValueError):
                    raise WebBad("number")
        if "staff_role_ids" in c:
            ids = c["staff_role_ids"]
            if not isinstance(ids, list):
                raise WebBad("invalid")
            ok = []
            for i in ids[:10]:
                r = guild.get_role(self._sid(i) or 0)
                if r is None or r.is_default():
                    raise WebBad("role")
                ok.append(r.id)
            f["staff_roles"] = join_ids(list(dict.fromkeys(ok)))
        if "category_id" in c:
            i = self._sid(c["category_id"])
            if i is not None and not isinstance(guild.get_channel(i), discord.CategoryChannel):
                raise WebBad("channel")
            f["category_id"] = i
        if "log_channel_id" in c:
            i = self._sid(c["log_channel_id"])
            if i is not None and not isinstance(guild.get_channel(i), discord.TextChannel):
                raise WebBad("channel")
            f["log_channel_id"] = i
        if f:
            await self.store.set_config(guild.id, **f)
        refreshed = await self._web_refresh(guild) if body.get("refresh", True) else False
        return {**await self.web_view(guild), "refreshed": refreshed}

    @staticmethod
    def _type_fields(body: dict[str, Any]) -> dict[str, str]:
        label = str(body.get("label") or "").strip()
        if not 1 <= len(label) <= 80:
            raise WebBad("label")
        desc = str(body.get("description") or "").strip()
        welcome = str(body.get("welcome") or "").strip()
        if len(desc) > 100:
            raise WebBad("description")
        if len(welcome) > 1000:
            raise WebBad("welcome")
        raw_emoji = str(body.get("emoji") or "").strip()
        emoji = clean_emoji(raw_emoji)
        if raw_emoji and not emoji:
            raise WebBad("bad_emoji")
        return dict(label=label, description=desc, emoji=emoji, welcome=welcome)

    def _role_ids(self, guild: discord.Guild, ids: Any) -> list[int]:
        if not isinstance(ids, list):
            raise WebBad("invalid")
        ok: list[int] = []
        for i in ids[:10]:
            r = guild.get_role(self._sid(i) or 0)
            if r is None or r.is_default():
                raise WebBad("role")
            ok.append(r.id)
        return list(dict.fromkeys(ok))

    async def web_apply(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        """حفظ إعدادات «تقديم للإدارة» من الداشبورد."""
        a = body.get("apply")
        if not isinstance(a, dict):
            raise WebBad("invalid")
        channel = self._sid(a.get("channel_id"))
        if channel and not isinstance(guild.get_channel(channel), discord.TextChannel):
            raise WebBad("channel")
        try:
            age, days = int(a.get("min_age")), int(a.get("cooldown_days"))
        except (TypeError, ValueError):
            raise WebBad("number")
        tag, link = str(a.get("tag") or "").strip(), str(a.get("link") or "").strip()
        if len(tag) > 100 or len(link) > 200:
            raise WebBad("brand")
        raw = a.get("questions")
        if not isinstance(raw, list):
            raise WebBad("invalid")
        sent = {str(q.get("key")): str(q.get("label") or "").strip() for q in raw if isinstance(q, dict)}
        custom = {}
        for key, default, _long, _size in QUESTIONS:
            label = sent.get(key) or default   # فاضي = السؤال الأصلي
            if len(label) > 45:
                raise WebBad("questions")
            if label != default:
                custom[key] = label
        reviewers, grants = a.get("reviewer_roles"), a.get("grant_roles")
        if not isinstance(grants, list) or len(grants) > 25:
            raise WebBad("invalid")
        grant_ids = []
        for i in grants:
            role = guild.get_role(self._sid(i) or 0)
            if role is None or role.is_default() or role.managed:
                raise WebBad("role")
            grant_ids.append(role.id)
        was = bool((await self.apply.db.config(guild.id))["enabled"])
        enabled = bool(a.get("enabled"))
        await self.apply.db.set_config(
            guild.id, enabled=int(enabled), channel_id=channel, reviewer_roles=join_ids(self._role_ids(guild, reviewers)),
            grant_roles=join_ids(list(dict.fromkeys(grant_ids))), min_age=min(99, max(13, age)),
            cooldown_days=min(365, max(0, days)), tag=tag, link=link,
            questions=json.dumps(custom, ensure_ascii=False) if custom else "")
        refreshed = await self._web_refresh(guild) if was != enabled else False
        return {**await self.web_view(guild), "refreshed": refreshed}

    async def web_type(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        op = str(body.get("op") or "")
        form = None
        if op in ("add", "edit") and "questions" in body:   # نتأكد من القيم قبل ما نحفظ أي حاجة
            questions = ticket_forms.clean_questions(body["questions"])
            if questions is None:
                raise WebBad("questions")
            accept = self._sid(body.get("accept_role_id"))
            if accept:
                role = guild.get_role(accept)
                if role is None or role.is_default() or role.managed or role.permissions.administrator:
                    raise WebBad("accept_role")
            form = (questions, accept)
        if op == "seed":
            await self.store.seed_defaults(guild.id)
        elif op == "add":
            fields = self._type_fields(body)
            roles = self._role_ids(guild, body["role_ids"]) if "role_ids" in body else None
            before = {t["id"] for t in await self.store.types(guild.id)}
            try:
                res = await self.store.add_type(guild.id, **fields)
            except ValueError:
                raise WebBad("limit")
            new_id = res if isinstance(res, int) else next((t["id"] for t in await self.store.types(guild.id) if t["id"] not in before), None)
            if new_id:
                if roles:
                    await self.store.update_type(new_id, roles=join_ids(roles))
                if form:
                    await ticket_forms.set_form(self.db, new_id, *form)
        else:
            tid = self._sid(body.get("id"))
            t = await self.store.get_type(tid) if tid else None
            if not t or t["guild_id"] != guild.id:
                raise WebBad("notfound", 404)
            if op == "edit":
                fields = self._type_fields(body)
                if "role_ids" in body:
                    fields["roles"] = join_ids(self._role_ids(guild, body["role_ids"]))
                await self.store.update_type(t["id"], **fields)
                if form:
                    await ticket_forms.set_form(self.db, t["id"], *form)
            elif op == "delete":
                await self.store.delete_type(t["id"])
                await ticket_forms.set_form(self.db, t["id"], [], None)
            elif op == "move":
                await self.store.move_type(guild.id, t["id"], -1 if int(body.get("dir") or 0) < 0 else 1)
            elif op == "roles":
                await self.store.update_type(t["id"], roles=join_ids(self._role_ids(guild, body.get("role_ids"))))
            else:
                raise WebBad("invalid")
        refreshed = await self._web_refresh(guild)
        return {**await self.web_view(guild), "refreshed": refreshed}

    async def web_image(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        kind, op = str(body.get("kind") or ""), str(body.get("op") or "")
        if kind not in TK_IMG_KINDS:
            raise WebBad("invalid")
        if op == "set":
            try:
                raw = base64.b64decode(str(body.get("data") or ""), validate=False)
            except Exception:   # noqa: BLE001
                raise WebBad("invalid")
            if not raw:
                raise WebBad("invalid")
            if len(raw) > TK_IMG_MAX:
                raise WebBad("too_large", 413)
            ext = sniff_image(raw)
            if ext is None:
                raise WebBad("bad_image")

            def _write() -> None:
                TK_IMG_DIR.mkdir(parents=True, exist_ok=True)
                self.remove_upload(guild.id, kind)
                (TK_IMG_DIR / f"{guild.id}_{kind}.{ext}").write_bytes(raw)
            await asyncio.to_thread(_write)
            await self.store.set_config(guild.id, **{TK_IMG_KINDS[kind]: ""})   # الرفع بيلغي اللينك
            msg = "اتحفظ البانر" if kind == "banner" else "اتحفظت الصورة الصغيرة"
        elif op == "remove":
            await asyncio.to_thread(self.remove_upload, guild.id, kind)
            await self.store.set_config(guild.id, **{TK_IMG_KINDS[kind]: ""})
            msg = "اتشال البانر" if kind == "banner" else "اتشالت الصورة الصغيرة"
        else:
            raise WebBad("invalid")
        refreshed = await self._web_refresh(guild)
        return {**await self.web_view(guild), "refreshed": refreshed, "message": msg}

    async def web_emoji(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        """بيعمل إيموجي مخصّصة في السيرفر من صورة مرفوعة (عشان تتحط على نوع تذكرة أو عنوان اللوحة)."""
        name = re.sub(r"[^0-9A-Za-z_]", "", str(body.get("name") or "").strip().replace(" ", "_"))[:32]
        if len(name) < 2:
            raise WebBad("emoji_name")
        try:
            raw = base64.b64decode(str(body.get("data") or ""), validate=False)
        except Exception:   # noqa: BLE001
            raise WebBad("invalid")
        if not raw:
            raise WebBad("invalid")
        if len(raw) > TK_IMG_MAX:
            raise WebBad("too_large", 413)
        ext = sniff_image(raw)
        if ext is None:
            raise WebBad("bad_image")
        if len(raw) > EMOJI_MAX_BYTES:   # نصغّر الصورة تلقائي لو أكبر من حد ديسكورد
            def _shrink() -> bytes:
                from PIL import Image
                im = Image.open(io.BytesIO(raw))
                if getattr(im, "is_animated", False):
                    raise WebBad("emoji_big")
                im = im.convert("RGBA")
                im.thumbnail((128, 128))
                out = io.BytesIO()
                im.save(out, "PNG", optimize=True)
                return out.getvalue()
            try:
                raw = await asyncio.to_thread(_shrink)
            except WebBad:
                raise
            except Exception:   # noqa: BLE001
                raise WebBad("emoji_big")
            if len(raw) > EMOJI_MAX_BYTES:
                raise WebBad("emoji_big")
        try:
            e = await guild.create_custom_emoji(name=name, image=raw, reason="إيموجي من داشبورد التذاكر")
        except discord.Forbidden:
            raise WebBad("no_perm", 403)
        except discord.HTTPException as ex:
            if ex.code == 30008:   # السيرفر وصل أقصى عدد إيموجي
                raise WebBad("emoji_limit")
            log.warning("ticket emoji create failed in %s: %s", guild.id, ex)
            raise WebBad("unavailable", 502)
        return {"emoji": {"id": str(e.id), "name": e.name, "animated": e.animated, "url": str(e.url), "mention": str(e)},
                "message": "اتضافت الإيموجي للسيرفر"}

    async def web_publish(self, guild: discord.Guild, body: dict[str, Any]) -> dict[str, Any]:
        if body.get("op") in ("extra_add", "extra_remove"):
            return await self._web_extra_op(guild, body)
        if body.get("op") == "refresh":
            if not await self.refresh_panel(guild):
                raise WebBad("no_panel")
            return {**await self.web_view(guild), "message": "اتحدّثت اللوحة المنشورة"}
        ch = guild.get_channel(self._sid(body.get("channel_id")) or 0)
        if not isinstance(ch, discord.TextChannel):
            raise WebBad("channel")
        try:
            msg = await self.publish_panel(guild, ch)
        except ValueError:
            raise WebBad("no_types")
        except discord.Forbidden:
            raise WebBad("no_perm", 403)
        except discord.HTTPException:
            log.warning("ticket panel publish failed in %s", guild.id, exc_info=True)
            raise WebBad("unavailable", 502)
        return {**await self.web_view(guild), "message": "اتنشرت اللوحة", "url": msg.jump_url}

    # ───── الأوامر ─────
    ticket = app_commands.Group(name="ticket", description="نظام التذاكر", guild_only=True)

    @ticket.command(name="ai", description="شغّل أو اقفل مساعد التذاكر الذكي (للإدارة)")
    async def ai_toggle_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        if (assistant := self.bot.get_cog("TicketAI")) is not None:
            await assistant.cmd_toggle(interaction, enabled)  # type: ignore[attr-defined]

    @ticket.command(name="ai_teach", description="علّم المساعد معلومة أو ارفع ملف (للفريق)")
    @app_commands.describe(file="ملف txt أو md فيه القوانين والمعلومات (اختياري)")
    async def ai_teach_cmd(self, interaction: discord.Interaction, file: discord.Attachment | None = None) -> None:
        if (assistant := self.bot.get_cog("TicketAI")) is not None:
            await assistant.cmd_teach(interaction, file)  # type: ignore[attr-defined]

    @ticket.command(name="ai_knowledge", description="اللي المساعد اتعلمه (للفريق)")
    async def ai_knowledge_cmd(self, interaction: discord.Interaction, page: app_commands.Range[int, 1, 1000] = 1) -> None:
        if (assistant := self.bot.get_cog("TicketAI")) is not None:
            await assistant.cmd_knowledge(interaction, page)  # type: ignore[attr-defined]

    @ticket.command(name="ai_forget", description="امسح معلومة من المساعد برقمها (للإدارة)")
    async def ai_forget_cmd(self, interaction: discord.Interaction, number: int) -> None:
        if (assistant := self.bot.get_cog("TicketAI")) is not None:
            await assistant.cmd_forget(interaction, number)  # type: ignore[attr-defined]

    @ticket.command(name="ai_tools", description="اقترح رد / ملخص / رجّع المساعد (للفريق)")
    async def ai_tools_cmd(self, interaction: discord.Interaction) -> None:
        if (assistant := self.bot.get_cog("TicketAI")) is not None:
            await assistant.cmd_tools(interaction)  # type: ignore[attr-defined]

    @ticket.command(name="setup", description="إعداد نظام التذاكر (للإدارة)")
    async def setup_cmd(self, interaction: discord.Interaction) -> None:
        if not self.is_admin(interaction.user):
            return await interaction.response.send_message("🔒 الأمر ده لمن معاه صلاحية **Manage Server**.", ephemeral=True)
        assert interaction.guild is not None
        await self.store.seed_defaults(interaction.guild.id)   # أول مرة: 3 أنواع جاهزة تقدر تعدّلها أو تمسحها
        view = SetupView(self, interaction)
        await interaction.response.send_message(embed=await self.setup_embed(interaction.guild), view=view, ephemeral=True)

    @ticket.command(name="panel", description="انشر لوحة التذاكر في روم (للإدارة)")
    @app_commands.describe(channel="الروم (الافتراضي: الروم الحالي)")
    async def panel_cmd(self, interaction: discord.Interaction, channel: discord.TextChannel | None = None) -> None:
        if not self.is_admin(interaction.user):
            return await interaction.response.send_message("🔒 الأمر ده لمن معاه صلاحية **Manage Server**.", ephemeral=True)
        guild = interaction.guild
        target = channel or interaction.channel
        assert guild is not None
        if not isinstance(target, discord.TextChannel):
            return await interaction.response.send_message("اختار روم نصي.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await self.store.seed_defaults(guild.id)
        try:
            msg = await self.publish_panel(guild, target)
        except discord.Forbidden:
            return await interaction.followup.send(f"❌ البوت معندوش صلاحية الإرسال/الإيمبد في {target.mention}.", ephemeral=True)
        except discord.HTTPException as e:
            return await interaction.followup.send(f"❌ ديسكورد رفض: {e.text or e.status}", ephemeral=True)
        await interaction.followup.send(f"✅ اتنشرت اللوحة: {msg.jump_url}\nعدّل شكلها وأنواعها من `/ticket setup`.", ephemeral=True)

    @ticket.command(name="extra_panel", description="انشر لوحة تذاكر تانية بأنواع تختارها (للإدارة)")
    @app_commands.describe(channel="الروم", title="عنوان اللوحة", types="أسامي الأنواع وبينها فاصلة",
                           description="الوصف (اختياري)", image="رابط صورة (اختياري)")
    async def extra_panel_cmd(self, interaction: discord.Interaction, channel: discord.TextChannel, title: app_commands.Range[str, 1, 200],
                              types: str, description: app_commands.Range[str, 1, 2000] | None = None, image: str | None = None) -> None:
        if not self.is_admin(interaction.user):
            return await interaction.response.send_message("🔒 الأمر ده لمن معاه صلاحية **Manage Server**.", ephemeral=True)
        guild = interaction.guild
        assert guild is not None
        if image and not image.startswith("https://"):
            return await interaction.response.send_message("رابط الصورة لازم يبدأ بـ https://", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        have = {t["label"].strip().casefold(): t for t in await self.store.types(guild.id)}
        names = [n.strip() for n in re.split(r"[,،]", types) if n.strip()]
        unknown = [n for n in names if n.casefold() not in have]
        if not names or unknown:
            listed = "، ".join(t["label"] for t in have.values()) or "مفيش أنواع، ضيفها من /ticket setup"
            return await interaction.followup.send(f"❌ نوع مش موجود. الأنواع المتاحة: {listed}"[:2000], ephemeral=True)
        panel = {"channel_id": channel.id, "message_id": 0, "title": title, "description": description or "", "image": image or "",
                 "types": list(dict.fromkeys(have[n.casefold()]["id"] for n in names))[:25]}
        try:
            msg = await self.add_extra_panel(guild, channel, panel)
        except discord.HTTPException as e:
            return await interaction.followup.send(f"❌ معرفتش أنشر: {e.text or e.status}", ephemeral=True)
        await interaction.followup.send(f"✅ اتنشرت اللوحة: {msg.jump_url}", ephemeral=True)

    @ticket.command(name="extra_remove", description="امسح اللوحات الإضافية اللي في روم (للإدارة)")
    async def extra_remove_cmd(self, interaction: discord.Interaction, channel: discord.TextChannel) -> None:
        if not self.is_admin(interaction.user):
            return await interaction.response.send_message("🔒 الأمر ده لمن معاه صلاحية **Manage Server**.", ephemeral=True)
        gid = interaction.guild_id
        panels = self.extra_panels(gid)
        gone = [p for p in panels if p["channel_id"] == channel.id]
        if not gone:
            return await interaction.response.send_message("مفيش لوحة إضافية في الروم ده.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await self.remove_extra_panels(interaction.guild, gone)
        await interaction.followup.send(f"🗑️ اتمسحت {len(gone)} لوحة.", ephemeral=True)

    @ticket.command(name="close", description="اقفل التذكرة الحالية")
    @app_commands.describe(reason="سبب القفل (اختياري)")
    async def close_cmd(self, interaction: discord.Interaction, reason: str = "") -> None:
        ctx = await self._close_ctx(interaction)
        if ctx is None:
            return
        guild, ch, ticket = ctx
        await interaction.response.send_message("⏳ بقفل التذكرة وبجهّز النسخة…", ephemeral=True)
        await self.close_ticket(guild, ch, ticket, interaction.user, reason[:400])

    @ticket.command(name="add", description="ضيف عضو للتذكرة (للفريق)")
    async def add_cmd(self, interaction: discord.Interaction, user: discord.Member) -> None:
        ctx = await self._ctx(interaction, staff_only=True)
        if ctx is None:
            return
        _, ch, ticket = ctx
        if user.bot or user.id == ticket["user_id"]:
            return await interaction.response.send_message("مينفعش.", ephemeral=True)
        await ch.set_permissions(user, view_channel=True, send_messages=True, read_message_history=True, attach_files=True, embed_links=True)
        await interaction.response.send_message(embed=discord.Embed(color=0x3498DB, description=f"➕ اتضاف {user.mention} بواسطة {interaction.user.mention}"))

    @ticket.command(name="remove", description="شيل عضو من التذكرة (للفريق)")
    async def remove_cmd(self, interaction: discord.Interaction, user: discord.Member) -> None:
        ctx = await self._ctx(interaction, staff_only=True)
        if ctx is None:
            return
        _, ch, ticket = ctx
        if user.bot or user.id == ticket["user_id"]:
            return await interaction.response.send_message("مينفعش تشيل صاحب التذكرة.", ephemeral=True)
        await ch.set_permissions(user, overwrite=None)
        await interaction.response.send_message(embed=discord.Embed(color=0x3498DB, description=f"➖ اتشال {user.mention} بواسطة {interaction.user.mention}"))

    @ticket.command(name="rename", description="غيّر اسم روم التذكرة (للفريق)")
    @app_commands.describe(name="الاسم الجديد")
    async def rename_cmd(self, interaction: discord.Interaction, name: str) -> None:
        ctx = await self._ctx(interaction, staff_only=True)
        if ctx is None:
            return
        _, ch, _t = ctx
        try:
            await ch.edit(name=slug(name), reason=f"{interaction.user} غيّر الاسم")
        except discord.HTTPException as e:
            return await interaction.response.send_message(f"❌ {e.text or e.status} (ديسكورد بيحدّ تغيير الأسماء: مرتين كل 10 دقايق)", ephemeral=True)
        await interaction.response.send_message(f"✅ الاسم الجديد: {ch.mention}", ephemeral=True)

    @ticket.command(name="claim", description="إلغاء استلام التذكرة (للفريق)")
    async def claim_cmd(self, interaction: discord.Interaction) -> None:
        async with self._claim_lock:
            ctx = await self._ctx(interaction, staff_only=True)
            if ctx is None:
                return
            _, ch, ticket = ctx
            me = interaction.user.id
            old = ticket.get("claimed_by")
            if not old:
                return await interaction.response.send_message("التذكرة بتتستلم لوحدها بأول رد من مشرف.", ephemeral=True)
            if old != me and not self.is_admin(interaction.user):
                return await interaction.response.send_message(f"🙋 مستلمها <@{old}> بالفعل.", ephemeral=True)
            new = None
            await self.store.set_claim(ticket["id"], new)
            await interaction.response.send_message(embed=discord.Embed(color=0x2ECC71 if new else 0x95A5A6,
                                                                        description=(f"🙋 {interaction.user.mention} استلم التذكرة" if new else f"↩️ {interaction.user.mention} سابها للفريق")))
            ok = await self.set_claim_visibility(ch, old, new)
        if not ok:
            await interaction.followup.send("⚠️ معرفتش أعدّل ظهور الروم. اتأكد إن البوت معاه **Manage Channels** و**Manage Roles**.", ephemeral=True)

    @ticket.command(name="transcript", description="نسخة HTML من التذكرة (للفريق)")
    async def transcript_cmd(self, interaction: discord.Interaction) -> None:
        ctx = await self._ctx(interaction, staff_only=True)
        if ctx is None:
            return
        guild, ch, ticket = ctx
        await interaction.response.defer(ephemeral=True, thinking=True)
        file, count = await self.build_file(guild, ch, ticket)
        await interaction.followup.send(f"📄 نسخة التذكرة ({count} رسالة):", file=file, ephemeral=True)


class MembersView(discord.ui.View):
    """اختيار أعضاء لإضافتهم أو إزالتهم من التذكرة."""

    def __init__(self, cog: Tickets, add: bool) -> None:
        super().__init__(timeout=120)
        self.cog, self.add = cog, add
        sel = discord.ui.UserSelect(placeholder="اختار عضو أو أكتر…", min_values=1, max_values=5)
        sel.callback = self._picked  # type: ignore[method-assign]
        self.sel = sel
        self.add_item(sel)

    async def _picked(self, interaction: discord.Interaction) -> None:
        await self.cog.apply_members(interaction, list(self.sel.values), self.add)


# ═════════════════════════════ نماذج الإعداد (Modals) ═════════════════════════════
class PanelModal(discord.ui.Modal, title="شكل لوحة التذاكر"):
    title_in = discord.ui.TextInput(label="العنوان", max_length=80)
    desc_in = discord.ui.TextInput(label="الوصف (استخدم {server} لاسم السيرفر)", style=discord.TextStyle.paragraph, max_length=1500)
    color_in = discord.ui.TextInput(label="اللون (هيكس مثل #8B5CF6)", max_length=7, required=False)
    footer_in = discord.ui.TextInput(label="نص الفوتر (اختياري)", max_length=100, required=False)

    def __init__(self, parent: "SetupView", cfg: dict[str, Any]) -> None:
        super().__init__()
        self.parent, self.cfg = parent, cfg
        self.title_in.default, self.desc_in.default = cfg["title"], cfg["description"]
        self.color_in.default, self.footer_in.default = f"#{cfg['color']:06X}", cfg["footer"]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.parent.cog.store.set_config(self.parent.gid, title=str(self.title_in.value).strip(), description=str(self.desc_in.value).strip(),
                                               color=parse_color(str(self.color_in.value), self.cfg["color"]), footer=str(self.footer_in.value or "").strip())
        await self.parent.saved(interaction)


class ImagesModal(discord.ui.Modal, title="صور اللوحة"):
    thumb_in = discord.ui.TextInput(label="الصورة الصغيرة (لينك مباشر، اتركه فاضي للمسح)", required=False, max_length=500)
    image_in = discord.ui.TextInput(label="البانر الكبير (لينك مباشر، اتركه فاضي للمسح)", required=False, max_length=500)

    def __init__(self, parent: "SetupView", cfg: dict[str, Any]) -> None:
        super().__init__()
        self.parent = parent
        self.thumb_in.default, self.image_in.default = cfg["thumbnail"], cfg["image"]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        t, i = str(self.thumb_in.value or ""), str(self.image_in.value or "")
        if (t.strip() and not clean_url(t)) or (i.strip() and not clean_url(i)):
            return await interaction.response.send_message("❌ اللينك لازم يبدأ بـ http:// أو https:// (لينك صورة مباشر).", ephemeral=True)
        await self.parent.cog.store.set_config(self.parent.gid, thumbnail=clean_url(t), image=clean_url(i))
        for kind, url in ("thumb", clean_url(t)), ("banner", clean_url(i)):
            if url:   # اللينك أقوى من الصورة المرفوعة: نمسحها عشان مفيش لبس
                await asyncio.to_thread(self.parent.cog.remove_upload, self.parent.gid, kind)
        await self.parent.saved(interaction)


class OptionsModal(discord.ui.Modal, title="أرقام وحدود"):
    max_in = discord.ui.TextInput(label="أقصى تذاكر مفتوحة للعضو (1-10)", max_length=2)
    delay_in = discord.ui.TextInput(label="مهلة حذف الروم بعد القفل بالثواني (0-300)", max_length=3)
    idle_in = discord.ui.TextInput(label="قفل الخامل بعد كام ساعة (0 = معطل)", max_length=3)

    def __init__(self, parent: "SetupView", cfg: dict[str, Any]) -> None:
        super().__init__()
        self.parent = parent
        self.max_in.default, self.delay_in.default, self.idle_in.default = str(cfg["max_open"]), str(cfg["close_delay"]), str(cfg["inactive_hours"])

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            mx, dl, idle = int(str(self.max_in.value)), int(str(self.delay_in.value)), int(str(self.idle_in.value))
        except ValueError:
            return await interaction.response.send_message("❌ اكتب أرقام صحيحة.", ephemeral=True)
        await self.parent.cog.store.set_config(self.parent.gid, max_open=min(10, max(1, mx)), close_delay=min(300, max(0, dl)), inactive_hours=min(720, max(0, idle)))
        await interaction.response.send_message("✅ اتحفظت الأرقام.", ephemeral=True)
        await self.parent.refresh_origin()


class TypeModal(discord.ui.Modal, title="نوع تذكرة"):
    label_in = discord.ui.TextInput(label="الاسم", max_length=80)
    desc_in = discord.ui.TextInput(label="وصف قصير (بيظهر في القايمة)", max_length=100, required=False)
    emoji_in = discord.ui.TextInput(label="إيموجي (اختياري)", max_length=40, required=False)
    welcome_in = discord.ui.TextInput(label="رسالة الترحيب ({user} {staff} {type})", style=discord.TextStyle.paragraph, max_length=1000, required=False,
                                      placeholder="اكتب مشكلتك بالتفصيل وفريق الدعم هيرد عليك…")

    def __init__(self, parent: "SetupView", ttype: dict[str, Any] | None = None) -> None:
        super().__init__(title="تعديل نوع التذكرة" if ttype else "نوع تذكرة جديد")
        self.parent, self.ttype = parent, ttype
        if ttype:
            self.label_in.default, self.desc_in.default = ttype["label"], ttype["description"]
            self.emoji_in.default, self.welcome_in.default = ttype["emoji"], ttype["welcome"]

    async def on_submit(self, interaction: discord.Interaction) -> None:
        store, gid = self.parent.cog.store, self.parent.gid
        raw_emoji = str(self.emoji_in.value or "").strip()
        emoji = clean_emoji(raw_emoji)
        fields = dict(label=str(self.label_in.value).strip(), description=str(self.desc_in.value or "").strip(), emoji=emoji, welcome=str(self.welcome_in.value or "").strip())
        if self.ttype:
            await store.update_type(self.ttype["id"], **fields)
        else:
            try:
                await store.add_type(gid, **fields)
            except ValueError:
                return await interaction.response.send_message(f"❌ وصلت للحد الأقصى ({MAX_TYPES} نوع).", ephemeral=True)
        note = "\n⚠️ الإيموجي مش صالحة فاتشالت (استخدم إيموجي عادية أو إيموجي من السيرفر)." if raw_emoji and not emoji else ""
        await self.parent.saved(interaction, extra=note)


# ═════════════════════════════ لوحة الإعداد (للإدارة) ═════════════════════════════
class _AdminView(discord.ui.View):
    """أساس واجهات الإعداد: صاحب الأمر وهو أدمن بس."""

    def __init__(self, cog: Tickets, user_id: int, gid: int, timeout: float = 900) -> None:
        super().__init__(timeout=timeout)
        self.cog, self.user_id, self.gid = cog, user_id, gid

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.user_id and self.cog.is_admin(interaction.user):
            return True
        await interaction.response.send_message("🔒 لوحة الإعداد دي لمن فتحها وهو أدمن.", ephemeral=True)
        return False


class SetupView(_AdminView):
    def __init__(self, cog: Tickets, origin: discord.Interaction) -> None:
        super().__init__(cog, origin.user.id, origin.guild_id or 0)
        self.origin = origin

    async def embed(self) -> discord.Embed:
        return await self.cog.setup_embed(self.cog.bot.get_guild(self.gid))  # type: ignore[arg-type]

    async def refresh_origin(self) -> None:
        try:
            await self.origin.edit_original_response(embed=await self.embed(), view=self)
        except discord.HTTPException:
            pass

    async def saved(self, interaction: discord.Interaction, extra: str = "") -> None:
        """بعد أي حفظ من Modal: نحدّث لوحة الإعداد واللوحة المنشورة."""
        guild = self.cog.bot.get_guild(self.gid)
        await interaction.response.send_message("✅ اتحفظ." + extra, ephemeral=True)
        if guild is not None:
            await self.cog.refresh_panel(guild)
        await self.refresh_origin()

    @discord.ui.button(label="شكل اللوحة", emoji="🎨", style=discord.ButtonStyle.primary, row=0)
    async def _look(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(PanelModal(self, await self.cog.store.config(self.gid)))

    @discord.ui.button(label="الصور", emoji="🖼️", style=discord.ButtonStyle.primary, row=0)
    async def _images(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(ImagesModal(self, await self.cog.store.config(self.gid)))

    @discord.ui.button(label="نوع جديد", emoji="➕", style=discord.ButtonStyle.success, row=0)
    async def _new_type(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(TypeModal(self))

    @discord.ui.button(label="إدارة الأنواع", emoji="📋", style=discord.ButtonStyle.primary, row=0)
    async def _types(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        types = await self.cog.store.types(self.gid)
        if not types:
            return await interaction.response.send_message("مفيش أنواع لسه، اضغط «نوع جديد».", ephemeral=True)
        await interaction.response.send_message("اختار النوع اللي عايز تعدّله:", view=TypesView(self, types), ephemeral=True)

    @discord.ui.button(label="رولات الدعم", emoji="👥", style=discord.ButtonStyle.secondary, row=1)
    async def _roles(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message("اختار الرولات اللي هتشوف كل التذاكر وتردّ عليها (بدون اختيار = مسح):", view=RolePickView(self), ephemeral=True)

    @discord.ui.button(label="الكاتيجوري", emoji="📁", style=discord.ButtonStyle.secondary, row=1)
    async def _category(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message("اختار الكاتيجوري اللي هتتفتح فيها رومات التذاكر (لو مفيش، هعمل واحدة تلقائي):", view=ChannelPickView(self, "category"), ephemeral=True)

    @discord.ui.button(label="روم اللوج", emoji="📜", style=discord.ButtonStyle.secondary, row=1)
    async def _logch(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message("اختار روم اللوج (بتتبعت فيه التذاكر الجديدة، والمقفولة مع نسختها، والتقييمات):", view=ChannelPickView(self, "log"), ephemeral=True)

    @discord.ui.button(label="الخيارات", emoji="⚙️", style=discord.ButtonStyle.secondary, row=1)
    async def _options(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        view = await OptionsView.create(self)
        await interaction.response.send_message("خيارات النظام:", view=view, ephemeral=True)

    @discord.ui.button(label="المساعد الذكي", emoji="🤖", style=discord.ButtonStyle.primary, row=3)
    async def _assistant(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        assistant: Any = self.cog.bot.get_cog("TicketAI")
        if assistant is None:
            return await interaction.response.send_message("المساعد مش متحمّل.", ephemeral=True)
        await assistant.open_settings(interaction)

    @discord.ui.button(label="تقديم الإدارة", emoji="📝", style=discord.ButtonStyle.primary, row=2)
    async def _apply_setup(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        assert interaction.guild is not None
        view = ApplySetupView(self.cog.apply, interaction.user.id)
        await interaction.response.send_message(embed=await view.summary(interaction.guild), view=view, ephemeral=True)

    @discord.ui.button(label="نشر اللوحة", emoji="🚀", style=discord.ButtonStyle.success, row=2)
    async def _publish(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message("اختار الروم اللي هتنزل فيه لوحة التذاكر:", view=ChannelPickView(self, "panel"), ephemeral=True)

    @discord.ui.button(label="تحديث المنشورة", emoji="🔄", style=discord.ButtonStyle.secondary, row=2)
    async def _refresh(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        guild = interaction.guild
        ok = guild is not None and await self.cog.refresh_panel(guild)
        await interaction.response.send_message("✅ اتحدّثت اللوحة المنشورة." if ok else "مفيش لوحة منشورة أو مقدرتش أوصلها. استخدم «نشر اللوحة».", ephemeral=True)

    @discord.ui.button(label="معاينة", emoji="👁️", style=discord.ButtonStyle.secondary, row=2)
    async def _preview(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        guild = interaction.guild
        assert guild is not None
        cfg = await self.cog.store.config(guild.id)
        view = await self.cog.panel_view(guild.id)
        for c in view.children:
            c.disabled = True  # type: ignore[attr-defined]
        await interaction.response.defer(ephemeral=True)
        files = await self.cog.panel_files(guild, cfg)
        await interaction.followup.send("👁️ كده هتظهر اللوحة:", embed=await self.cog.panel_embed(guild, cfg, files), view=view, files=files, ephemeral=True)


class TypesView(_AdminView):
    def __init__(self, parent: SetupView, types: list[dict[str, Any]]) -> None:
        super().__init__(parent.cog, parent.user_id, parent.gid, 300)
        self.parent = parent
        sel = discord.ui.Select(placeholder="اختار نوع…", options=[discord.SelectOption(label=t["label"][:100], value=str(t["id"]), emoji=clean_emoji(t["emoji"]) or None) for t in types[:25]])
        sel.callback = self._picked  # type: ignore[method-assign]
        self.sel = sel
        self.add_item(sel)

    async def _picked(self, interaction: discord.Interaction) -> None:
        t = await self.cog.store.get_type(int(self.sel.values[0]))
        if not t or t["guild_id"] != self.gid:
            return await interaction.response.edit_message(content="النوع ده اتمسح.", view=None)
        await interaction.response.edit_message(content=f"**{t['label']}**", view=TypeActionsView(self.parent, t))


class TypeActionsView(_AdminView):
    def __init__(self, parent: SetupView, ttype: dict[str, Any]) -> None:
        super().__init__(parent.cog, parent.user_id, parent.gid, 300)
        self.parent, self.ttype = parent, ttype

    async def _done(self, interaction: discord.Interaction, text: str) -> None:
        guild = interaction.guild
        if guild is not None:
            await self.cog.refresh_panel(guild)
        await interaction.response.edit_message(content=text, view=None)
        await self.parent.refresh_origin()

    @discord.ui.button(label="تعديل", emoji="✏️", style=discord.ButtonStyle.primary, row=0)
    async def _edit(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(TypeModal(self.parent, self.ttype))

    @discord.ui.button(label="رولات خاصة", emoji="👥", style=discord.ButtonStyle.secondary, row=0)
    async def _roles(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_message("اختار رولات الدعم الخاصة بالنوع ده (بدون اختيار = يستخدم الرولات العامة):",
                                                view=RolePickView(self.parent, type_id=self.ttype["id"]), ephemeral=True)

    @discord.ui.button(label="⬆️", style=discord.ButtonStyle.secondary, row=0)
    async def _up(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.store.move_type(self.gid, self.ttype["id"], -1)
        await self._done(interaction, "⬆️ اتحرّك لفوق.")

    @discord.ui.button(label="⬇️", style=discord.ButtonStyle.secondary, row=0)
    async def _down(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.store.move_type(self.gid, self.ttype["id"], 1)
        await self._done(interaction, "⬇️ اتحرّك لتحت.")

    @discord.ui.button(label="حذف", emoji="🗑️", style=discord.ButtonStyle.danger, row=1)
    async def _delete(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content=f"متأكد إنك عايز تحذف **{self.ttype['label']}**؟ (التذاكر القديمة هتفضل زي ما هي)", view=ConfirmDelete(self))


class ConfirmDelete(_AdminView):
    def __init__(self, parent: TypeActionsView) -> None:
        super().__init__(parent.cog, parent.user_id, parent.gid, 60)
        self.parent = parent

    @discord.ui.button(label="أيوه احذف", style=discord.ButtonStyle.danger)
    async def _yes(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await self.cog.store.delete_type(self.parent.ttype["id"])
        await self.parent._done(interaction, "🗑️ اتحذف النوع.")

    @discord.ui.button(label="لأ", style=discord.ButtonStyle.secondary)
    async def _no(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content="اتلغى.", view=None)


class RolePickView(_AdminView):
    def __init__(self, parent: SetupView, type_id: int | None = None) -> None:
        super().__init__(parent.cog, parent.user_id, parent.gid, 300)
        self.parent, self.type_id = parent, type_id
        sel = discord.ui.RoleSelect(placeholder="اختار رولات…", min_values=0, max_values=10)
        sel.callback = self._picked  # type: ignore[method-assign]
        self.sel = sel
        self.add_item(sel)

    async def _picked(self, interaction: discord.Interaction) -> None:
        ids = [r.id for r in self.sel.values if not r.is_default()]
        if self.type_id:
            await self.cog.store.update_type(self.type_id, roles=join_ids(ids))
        else:
            await self.cog.store.set_config(self.gid, staff_roles=join_ids(ids))
        await interaction.response.edit_message(content="✅ " + (" ".join(f"<@&{i}>" for i in ids) or "اتمسحت الرولات."), view=None)
        await self.parent.refresh_origin()


class ChannelPickView(_AdminView):
    def __init__(self, parent: SetupView, kind: str) -> None:
        super().__init__(parent.cog, parent.user_id, parent.gid, 300)
        self.parent, self.kind = parent, kind
        types = [discord.ChannelType.category] if kind == "category" else [discord.ChannelType.text]
        sel = discord.ui.ChannelSelect(placeholder="اختار…", channel_types=types, min_values=1, max_values=1)
        sel.callback = self._picked  # type: ignore[method-assign]
        self.sel = sel
        self.add_item(sel)
        if kind != "panel":
            clear = discord.ui.Button(label="مسح الإعداد", emoji="🗑️", style=discord.ButtonStyle.danger)
            clear.callback = self._clear  # type: ignore[method-assign]
            self.add_item(clear)

    async def _picked(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        assert guild is not None
        ch = guild.get_channel(self.sel.values[0].id)
        if ch is None:
            return await interaction.response.edit_message(content="❌ مش لاقي الروم ده.", view=None)
        if self.kind == "panel":
            await interaction.response.edit_message(content="⏳ بنشر اللوحة…", view=None)
            try:
                msg = await self.cog.publish_panel(guild, ch)  # type: ignore[arg-type]
                text = f"✅ اتنشرت اللوحة في {ch.mention}: {msg.jump_url}"
            except ValueError:
                text = "❌ ضيف نوع تذكرة واحد على الأقل الأول."
            except discord.Forbidden:
                text = f"❌ البوت معندوش صلاحية الإرسال/الإيمبد في {ch.mention}."
            except discord.HTTPException as e:
                text = f"❌ ديسكورد رفض: {e.text or e.status}"
            await interaction.edit_original_response(content=text)
        else:
            field = "category_id" if self.kind == "category" else "log_channel_id"
            await self.cog.store.set_config(guild.id, **{field: ch.id})
            await interaction.response.edit_message(content=f"✅ {ch.mention if self.kind != 'category' else f'**{ch.name}**'}", view=None)
        await self.parent.refresh_origin()

    async def _clear(self, interaction: discord.Interaction) -> None:
        await self.cog.store.set_config(self.gid, **{"category_id" if self.kind == "category" else "log_channel_id": None})
        await interaction.response.edit_message(content="🗑️ اتمسح الإعداد.", view=None)
        await self.parent.refresh_origin()


class OptionsView(_AdminView):
    @classmethod
    async def create(cls, parent: SetupView) -> "OptionsView":
        v = cls(parent.cog, parent.user_id, parent.gid, 300)
        v.parent = parent
        v.cfg = await parent.cog.store.config(parent.gid)
        v._build()
        return v

    def _build(self) -> None:
        self.clear_items()
        for key, label, emoji in (("claim", "نظام الاستلام", "🙋"), ("rating", "تقييم بعد القفل", "⭐"), ("dm_transcript", "نسخة بالخاص", "📩"), ("auto_images", "صور تلقائية", "🖼️")):
            on = bool(self.cfg[key])
            b = discord.ui.Button(label=f"{label}: {'شغّال' if on else 'مقفول'}", emoji=emoji, style=discord.ButtonStyle.success if on else discord.ButtonStyle.secondary)
            b.callback = self._toggler(key)  # type: ignore[method-assign]
            self.add_item(b)
        nums = discord.ui.Button(label=f"أرقام (حد {self.cfg['max_open']} • حذف {self.cfg['close_delay']}ث • خمول {self.cfg['inactive_hours']}س)", emoji="🔢", style=discord.ButtonStyle.primary, row=1)
        nums.callback = self._numbers  # type: ignore[method-assign]
        self.add_item(nums)

    def _toggler(self, key: str):
        async def cb(interaction: discord.Interaction) -> None:
            self.cfg[key] = 0 if self.cfg[key] else 1
            await self.cog.store.set_config(self.gid, **{key: self.cfg[key]})
            self._build()
            await interaction.response.edit_message(view=self)
            await self.parent.refresh_origin()
        return cb

    async def _numbers(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(OptionsModal(self.parent, self.cfg))


# ═════════════════════════════ مسارات الداشبورد ═════════════════════════════
def mount(app, bot, guard, prefix: str = "/api") -> None:
    """بيركّب مسارات التحكم في التذاكر من الداشبورد: /api/guild/{gid}/tickets/..."""
    from aiohttp import web
    from pharaohs.cogs.guild_approval import is_approved

    if prefix == "/api":   # موقع Netlify بيكلّم /internal بتوقيع WEB_API_SECRET: نفس المسارات بحارس التوقيع (من cogs/line.py)
        from pharaohs.cogs.line import _internal_guard

        async def _signed(request: web.Request) -> bool:
            await _internal_guard(request, bot)
            return True
        try:
            mount(app, bot, _signed, prefix="/internal")
        except RuntimeError:   # لو web_internal.py راكّبها قبل كده
            log.info("tickets: مسارات /internal متركّبة بالفعل")

    async def _ctx(request: web.Request) -> tuple[Tickets, discord.Guild]:
        ok = await guard(request)
        if ok is not True:
            raise web.HTTPUnauthorized(text='{"error": "auth"}', content_type="application/json")
        cog: Tickets | None = bot.get_cog("Tickets")   # type: ignore[assignment]
        try:
            guild = bot.get_guild(int(request.match_info["gid"]))
        except ValueError:
            guild = None
        if cog is None or guild is None or not is_approved(guild.id):
            raise web.HTTPNotFound(text='{"error": "notfound"}', content_type="application/json")
        return cog, guild

    def _err(code: str, status: int) -> web.Response:
        return web.json_response({"error": code}, status=status)

    async def view(request: web.Request) -> web.StreamResponse:
        cog, guild = await _ctx(request)
        return web.json_response(await cog.web_view(guild), headers={"Cache-Control": "no-store"})

    async def act(request: web.Request) -> web.StreamResponse:
        cog, guild = await _ctx(request)
        try:
            body = await request.json()
        except ValueError:
            return _err("invalid", 400)
        if not isinstance(body, dict):
            return _err("invalid", 400)
        op = request.match_info["op"]
        handler = {"save": cog.web_save, "type": cog.web_type, "image": cog.web_image, "emoji": cog.web_emoji, "publish": cog.web_publish, "apply": cog.web_apply, "ai": cog.web_ai}.get(op)
        if handler is None:
            return _err("notfound", 404)
        try:
            return web.json_response(await handler(guild, body), headers={"Cache-Control": "no-store"})
        except WebBad as e:
            return _err(e.code, e.status)
        except discord.Forbidden:
            return _err("no_perm", 403)
        except discord.HTTPException:
            log.warning("tickets web: خطأ ديسكورد في %s", op, exc_info=True)
            return _err("unavailable", 502)

    async def image(request: web.Request) -> web.StreamResponse:
        cog, guild = await _ctx(request)
        kind = request.match_info["kind"]
        path = cog.upload_path(guild.id, kind) if kind in TK_IMG_KINDS else None
        if path is None:
            return _err("notfound", 404)
        return web.FileResponse(path, headers={"Cache-Control": "private, max-age=3600", "Content-Type": TK_IMG_MIME[path.suffix[1:]]})

    async def banner_preview(request: web.Request) -> web.StreamResponse:
        cog, guild = await _ctx(request)
        cfg = await cog.store.config(guild.id)
        types = await cog.store.types(guild.id)
        try:
            png = await render_limited(render_panel_banner, cfg["title"], guild.name, [t["label"] for t in types], cfg["color"])
        except Exception:   # noqa: BLE001
            log.exception("ticket banner preview failed")
            return _err("unavailable", 502)
        return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "private, max-age=60"})

    app.router.add_get(f"{prefix}/guild/{{gid}}/tickets/config", view)
    app.router.add_get(f"{prefix}/guild/{{gid}}/tickets/image/{{kind}}", image)
    app.router.add_get(f"{prefix}/guild/{{gid}}/tickets/banner-preview", banner_preview)
    app.router.add_post(f"{prefix}/guild/{{gid}}/tickets/{{op}}", act)

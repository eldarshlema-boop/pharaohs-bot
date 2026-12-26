"""اختصارات الشات (v، بنك، t، b، متجر...)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import io
import math
import re
import time

import discord
from discord.ext import commands

from pharaohs.config.core import (
    BALANCE_SHORTCUT,
    DELETE_OTHER_SHORTCUTS,
    DELETE_SHORTCUT_MESSAGE,
    GIFT_SHORTCUT,
    LEVEL_SHORTCUT,
    MISSIONS_SHORTCUT,
    STREAK_SHORTCUT,
    PROFILE_SHORTCUT,
    SERVER_SHORTCUT,
    SHOP_SHORTCUT,
    TRANSFER_SHORTCUT,
)
from pharaohs.logsetup import log
from pharaohs.shop.views import GiftConfirm, ShopView
from pharaohs.utils.economy import parse_amount
from pharaohs.utils.embeds import err_embed, make_embed
from pharaohs.utils.stickers import send_event_sticker

if TYPE_CHECKING:
    from pharaohs.bot import PharaohsBot
    from pharaohs.cogs.economy import Economy
    from pharaohs.cogs.member import MemberCommands
    from pharaohs.cogs.shop import Shop


SLOWMODE_SECONDS = 10.0   # سلو مود الاختصارات: ثواني بين كل اختصار والتاني للعضو الواحد

_TASHKEEL = re.compile("[\u0610-\u061A\u064B-\u065F\u0670\u0640]")   # تشكيل + تطويل


def _norm(text: str) -> str:
    """بيشيل التشكيل والتطويل ويوحّد أشكال الألف/الياء/التاء المربوطة، عشان «مهمّات» و«المهام» و«مهامي» كلها تشتغل."""
    text = _TASHKEEL.sub("", text)
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        text = text.replace(a, b)
    return text.strip()


class Shortcuts(commands.Cog):
    """v → البروفايل  |  مهام → المهام  |  مستوي → كارت المستوى  |  رصيد → كارت الرصيد  |  t @عضو المبلغ → تحويل عملات  |  b @عضو كود_المنتج → إهداء منتج (من غير سلاش)."""

    def __init__(self, bot: "PharaohsBot") -> None:
        self.bot = bot
        self._last: dict[int, float] = {}
        self._waiting: set[int] = set()   # الأعضاء اللي ليهم رسالة عد تنازلي شغالة (رسالة واحدة بس لكل عضو)
        log.info("Shortcuts loaded (missions shortcut: %s)", MISSIONS_SHORTCUT)   # لو السطر ده مش في اللوج يبقى الملف القديم هو اللي شغال
        self._transfer_re = re.compile(
            rf"^{re.escape(TRANSFER_SHORTCUT)}\s+<@!?(\d+)>\s+(\d[\d,٬]*(?:\.\d+)?)\s*(k|m|b|ك|م|ب|الف|ألف|مليون)?$", re.IGNORECASE
        )
        self._gift_re = re.compile(
            rf"^{re.escape(GIFT_SHORTCUT)}\s+<@!?(\d+)>\s+([A-Za-z][A-Za-z0-9]{{1,11}})(?:\s+(.+))?$", re.IGNORECASE
        )
        self._profile_re = re.compile(
            rf"^{re.escape(PROFILE_SHORTCUT)}(?:\s+<@!?(\d+)>)?$", re.IGNORECASE
        )
        self._level_re = re.compile(
            rf"^(?:{re.escape(LEVEL_SHORTCUT)}|مستوى)(?:\s+<@!?(\d+)>)?$", re.IGNORECASE
        )
        self._server_re = re.compile(
            rf"^(?:{re.escape(SERVER_SHORTCUT)}|بطاقة السيرفر|بطاقه السيرفر|server)$", re.IGNORECASE
        )
        self._missions_re = re.compile(
            rf"^[./!]?(?:{re.escape(_norm(MISSIONS_SHORTCUT))}|(?:ال)?مهام(?:ي)?|(?:ال)?مهمات(?:ي)?|مهمتي|missions?)$", re.IGNORECASE
        )
        self._streak_re = re.compile(
            rf"^[./!]?(?:{re.escape(_norm(STREAK_SHORTCUT))}|streak|(?:ال)?سلسل[هة]|(?:ال)?استمراري[هة])(?:\s+<@!?(\d+)>)?$", re.IGNORECASE
        )
        self._balance_re = re.compile(
            rf"^(?:{re.escape(BALANCE_SHORTCUT)}|رصيد)(?:\s+<@!?(\d+)>)?$", re.IGNORECASE
        )

    async def _cooling(self, message: discord.Message, kind: str = "") -> bool:
        """سلو مود واحد لكل الاختصارات (10 ثواني). لو العضو لسه في المدة بنرد عليه برسالة عادية بعدّ تنازلي وبنرجع True."""
        uid, t = message.author.id, time.monotonic()
        left = SLOWMODE_SECONDS - (t - self._last.get(uid, 0.0))
        if left > 0:
            if uid not in self._waiting:
                self._waiting.add(uid)
                asyncio.create_task(self._countdown(message, uid, left))
            return True
        self._last[uid] = t
        if len(self._last) > 5000:  # تنظيف دوري عشان الذاكرة
            self._last = {k: v for k, v in self._last.items() if t - v < SLOWMODE_SECONDS}
        return False

    @staticmethod
    def _wait_text(n: int) -> str:
        return f"⏳ استنى {n} ثانية وجرّب تاني." if n > 0 else "✅ 0 — خلصت المدة، تقدر تكتب دلوقتي."

    async def _countdown(self, message: discord.Message, uid: int, left: float) -> None:
        """رسالة عادية (مش إيمبد) بتتعدّل كل ثانية وبتطرح لحد ما توصل صفر، وبعدها بتتمسح."""
        end = time.monotonic() + left
        notice: discord.Message | None = None
        try:
            n = max(0, math.ceil(end - time.monotonic()))
            notice = await message.reply(self._wait_text(n), mention_author=False)
            while n > 0:
                await asyncio.sleep(1)
                n = max(0, math.ceil(end - time.monotonic()))
                await notice.edit(content=self._wait_text(n))
            await asyncio.sleep(2)
            await notice.delete()
        except discord.HTTPException:
            pass   # الرسالة اتمسحت أو مفيش صلاحية: نسيبها
        except Exception:
            log.exception("Slowmode countdown failed")
        finally:
            self._waiting.discard(uid)

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or not isinstance(message.author, discord.Member):
            return
        text = message.content.strip()
        if not text or len(text) > 160:
            return

        if text in (SHOP_SHORTCUT, "." + SHOP_SHORTCUT):
            await self._shop(message)
            return

        m = self._profile_re.match(text)
        if m:
            await self._profile(message, int(m.group(1)) if m.group(1) else None)
            return

        if self._server_re.match(text):
            await self._server(message)
            return

        if self._missions_re.match(_norm(text)):
            log.info("Missions shortcut triggered by %s", message.author.id)
            await self._missions(message)
            return

        m = self._streak_re.match(_norm(text))
        if m:
            await self._streak(message, int(m.group(1)) if m.group(1) else None)
            return

        m = self._level_re.match(text)
        if m:
            await self._level(message, int(m.group(1)) if m.group(1) else None)
            return

        m = self._balance_re.match(text)
        if m:
            await self._balance(message, int(m.group(1)) if m.group(1) else None)
            return

        m = self._transfer_re.match(text)
        if m:
            amount = parse_amount(m.group(2), m.group(3))
            if amount is None:
                await message.reply(
                    embed=err_embed("❌ التحويل مرفوض", f"المبلغ لازم يكون رقم صحيح. أمثلة: `{TRANSFER_SHORTCUT} @عضو 500` أو `1k` أو `1.5k` أو `1m`"),
                    mention_author=False, delete_after=10,
                )
                return
            await self._transfer(message, int(m.group(1)), amount)
            return

        m = self._gift_re.match(text)
        if m:
            await self._gift(message, int(m.group(1)), m.group(2), m.group(3))

    async def _gift(self, message: discord.Message, target_id: int, code: str, extra: str | None = None) -> None:
        if await self._cooling(message, "gift"):
            return
        member = message.guild.get_member(target_id)  # type: ignore[union-attr]
        if member is None:
            await message.reply("مش لاقي العضو ده في السيرفر.", mention_author=False, delete_after=10)
            return
        shop: Shop = self.bot.get_cog("Shop")  # type: ignore[assignment]
        try:
            item = await shop.find_by_code(message.guild.id, code)  # type: ignore[union-attr]
            if item is None:
                if extra is None:   # لو فيه كلام بعد الكود ومفيش منتج بالكود ده، غالبًا دي رسالة عادية فمنردش
                    await message.reply(
                        f"مفيش منتج بالكود `{code}` 🔎 الكود مكتوب جنب كل منتج في `/shop`.", mention_author=False, delete_after=12
                    )
                return
            pre = shop.gift_precheck(message.author, member, item, extra)  # type: ignore[arg-type]
            if pre is not None:
                pre.title = "❌ الإهداء مرفوض"
                await message.reply(embed=pre, mention_author=False, delete_after=15)
            else:
                view = GiftConfirm(message.author.id)
                prompt = await message.reply(
                    embed=await shop.gift_confirm_embed(message.guild, message.author, member, item, extra),  # type: ignore[arg-type]
                    view=view, mention_author=False,
                )
                await view.wait()
                if not view.value:
                    await prompt.edit(
                        embed=make_embed("↩️ اتلغى الإهداء", "مفيش أي مبلغ اتخصم منك.", 0x95A5A6), view=None, delete_after=8
                    )
                else:
                    ok, embed = await shop.purchase(message.guild, message.author, item["id"], extra=extra, recipient=member)  # type: ignore[arg-type]
                    if ok:
                        try:
                            await prompt.delete()
                        except discord.HTTPException:
                            pass
                        await message.reply(
                            embed, mention_author=False,   # type: ignore[arg-type]  (نص الإهداء)
                            allowed_mentions=discord.AllowedMentions(users=[member], replied_user=False),
                        )
                    else:
                        embed.title = "❌ الإهداء مرفوض"
                        await prompt.edit(embed=embed, view=None, delete_after=15)
        except discord.HTTPException:
            log.warning("Failed to send gift shortcut reply")
        except Exception:
            log.exception("Gift shortcut failed")
            return
        if DELETE_OTHER_SHORTCUTS:
            try:
                await message.delete()
            except discord.HTTPException:
                pass

    async def _profile(self, message: discord.Message, target_id: int | None) -> None:
        if await self._cooling(message, "v"):
            return
        member = message.guild.get_member(target_id) if target_id else message.author  # type: ignore[union-attr]
        if member is None:
            return
        cog: MemberCommands = self.bot.get_cog("MemberCommands")  # type: ignore[assignment]
        try:
            async with message.channel.typing():
                payload = await cog.build_profile(message.guild, member)  # type: ignore[arg-type]
            await message.reply(**payload, mention_author=False)
        except discord.HTTPException:
            log.warning("Failed to send profile shortcut reply")
            return
        except Exception:
            log.exception("Profile shortcut failed")
            self._last.pop(message.author.id, None)   # يقدر يجرب تاني على طول
            try:
                await message.reply("حصلت مشكلة في رسم الكارت، جرّب تاني.", mention_author=False, delete_after=10)
            except discord.HTTPException:
                pass
            return
        if DELETE_SHORTCUT_MESSAGE:  # مسح رسالة العضو بعد ما البوت يرد عليها
            try:
                await message.delete()
            except discord.HTTPException:
                log.warning("Couldn't delete the shortcut message (البوت محتاج صلاحية Manage Messages)")

    async def _server(self, message: discord.Message) -> None:
        if await self._cooling(message, "server"):
            return
        cog: MemberCommands = self.bot.get_cog("MemberCommands")  # type: ignore[assignment]
        try:
            async with message.channel.typing():
                payload = await cog.build_server_card(message.guild)  # type: ignore[arg-type]
            await message.reply(**payload, mention_author=False)
        except discord.HTTPException:
            log.warning("Failed to send server card reply")
            return
        except Exception:
            log.exception("Server card shortcut failed")
            return
        if DELETE_SHORTCUT_MESSAGE:
            try:
                await message.delete()
            except discord.HTTPException:
                log.warning("Couldn't delete the shortcut message (البوت محتاج صلاحية Manage Messages)")

    async def _missions(self, message: discord.Message) -> None:
        if await self._cooling(message, "missions"):
            return
        cog: MemberCommands = self.bot.get_cog("MemberCommands")  # type: ignore[assignment]
        try:
            async with message.channel.typing():
                payload, view = await cog.build_missions(message.guild, message.author)  # type: ignore[arg-type]
            if view is not None:   # زرار التخطّي بتاع صاحب الرسالة بس
                owner_id = message.author.id

                async def _owner_only(interaction: discord.Interaction) -> bool:
                    if interaction.user.id != owner_id:
                        await interaction.response.send_message("دي مهام صاحبها، اكتب `مهام` تشوف مهامك 📜", ephemeral=True)
                        return False
                    return True

                view.interaction_check = _owner_only  # type: ignore[method-assign]
                payload["view"] = view
            png = payload["file"].fp.getvalue() if "file" in payload else None   # type: ignore[union-attr]
            try:
                await message.reply(mention_author=False, **payload)
            except discord.Forbidden:
                # أغلب السبب: البوت ملوش Attach Files / Embed Links في الروم دي
                log.error("Missions reply FORBIDDEN in #%s (guild %s): ادّي البوت صلاحيات Send Messages + Attach Files + Embed Links",
                          getattr(message.channel, "id", "?"), message.guild.id)  # type: ignore[union-attr]
                try:
                    await message.channel.send("⚠️ مش قادر أبعت كارت المهام هنا. محتاج صلاحيات **Attach Files** و**Embed Links** في الروم دي.", delete_after=15)
                except discord.HTTPException:
                    pass
                return
            except discord.HTTPException as e:
                # الرسالة الأصلية اتمسحت أو الريبلاي فشل: نبعت في الروم نفسها بدل ما نسكت
                log.warning("Missions reply failed (%s), sending to the channel instead", e)
                payload2 = dict(payload)
                if png is not None:   # الملف بيتقفل بعد أول محاولة، فبنعمله من البايتات
                    payload2["file"] = discord.File(io.BytesIO(png), filename="missions.png")
                await message.channel.send(**payload2)
        except discord.HTTPException:
            log.exception("Failed to send missions shortcut reply")
            return
        except Exception as e:
            log.exception("Missions shortcut failed")
            try:   # بدل ما يسكت: يقول فيه مشكلة ويدّي اسم الخطأ عشان نعرف السبب بسرعة
                await message.reply(f"⚠️ حصلت مشكلة في المهام (`{type(e).__name__}`) جرّب `/missions` ولو استمرت ابعت لوج البوت.", mention_author=False, delete_after=15)
            except discord.HTTPException:
                pass
            return
        if DELETE_SHORTCUT_MESSAGE:
            try:
                await message.delete()
            except discord.HTTPException:
                log.warning("Couldn't delete the shortcut message (البوت محتاج صلاحية Manage Messages)")

    async def _level(self, message: discord.Message, target_id: int | None) -> None:
        if await self._cooling(message, "level"):
            return
        member = message.guild.get_member(target_id) if target_id else message.author  # type: ignore[union-attr]
        if member is None:
            return
        cog: MemberCommands = self.bot.get_cog("MemberCommands")  # type: ignore[assignment]
        try:
            async with message.channel.typing():
                payload = await cog.build_level(message.guild, member)  # type: ignore[arg-type]
            await message.reply(**payload, mention_author=False)
        except discord.HTTPException:
            log.warning("Failed to send level shortcut reply")
            return
        except Exception:
            log.exception("Level shortcut failed")
            return
        if DELETE_SHORTCUT_MESSAGE:  # مسح رسالة العضو بعد ما البوت يرد عليها
            try:
                await message.delete()
            except discord.HTTPException:
                log.warning("Couldn't delete the shortcut message (البوت محتاج صلاحية Manage Messages)")

    async def _streak(self, message: discord.Message, target_id: int | None) -> None:
        if await self._cooling(message, "streak"):
            return
        member = message.guild.get_member(target_id) if target_id else message.author  # type: ignore[union-attr]
        if member is None:
            return
        cog: MemberCommands = self.bot.get_cog("MemberCommands")  # type: ignore[assignment]
        try:
            async with message.channel.typing():
                payload = await cog.build_streak(message.guild, member, message.author.id)  # type: ignore[arg-type]
            await message.reply(**payload, mention_author=False)
        except discord.HTTPException:
            log.warning("Failed to send streak shortcut reply")
            return
        except Exception:
            log.exception("Streak shortcut failed")
            return
        if DELETE_SHORTCUT_MESSAGE:
            try:
                await message.delete()
            except discord.HTTPException:
                log.warning("Couldn't delete the shortcut message (البوت محتاج صلاحية Manage Messages)")

    async def _balance(self, message: discord.Message, target_id: int | None) -> None:
        if await self._cooling(message, "balance"):
            return
        member = message.guild.get_member(target_id) if target_id else message.author  # type: ignore[union-attr]
        if member is None:
            return
        cog: Economy = self.bot.get_cog("Economy")  # type: ignore[assignment]
        try:
            async with message.channel.typing():
                payload = await cog.build_balance(message.guild, member, message.author.id)  # type: ignore[arg-type]
            await message.reply(**payload, mention_author=False)
        except discord.HTTPException:
            log.warning("Failed to send balance shortcut reply")
            return
        except Exception:
            log.exception("Balance shortcut failed")
            return
        if DELETE_SHORTCUT_MESSAGE:  # مسح رسالة العضو بعد ما البوت يرد عليها
            try:
                await message.delete()
            except discord.HTTPException:
                log.warning("Couldn't delete the shortcut message (البوت محتاج صلاحية Manage Messages)")

    async def _shop(self, message: discord.Message) -> None:
        if await self._cooling(message, "shop"):
            return
        shop: Shop = self.bot.get_cog("Shop")  # type: ignore[assignment]
        try:
            items = await shop.list_items(message.guild.id)  # type: ignore[union-attr]
            if not items:
                await message.reply("المتجر فاضي دلوقتي 🏺 رجع تاني بعدين.", mention_author=False, delete_after=10)
                return
            view = ShopView(shop, items, timeout=300)
            payload = await shop.shop_payload(items, guild=message.guild)
            view.message = await message.reply(**payload, view=view, mention_author=False)
        except discord.HTTPException:
            log.warning("Failed to send shop shortcut reply")
            return
        except Exception:
            log.exception("Shop shortcut failed")
            return
        if DELETE_OTHER_SHORTCUTS:
            try:
                await message.delete()
            except discord.HTTPException:
                log.warning("Couldn't delete the shortcut message (البوت محتاج صلاحية Manage Messages)")

    async def _transfer(self, message: discord.Message, target_id: int, amount: int) -> None:
        if await self._cooling(message, "b"):
            return
        member = message.guild.get_member(target_id)  # type: ignore[union-attr]
        if member is None:
            await message.reply("مش لاقي العضو ده في السيرفر.", mention_author=False, delete_after=10)
            return
        eco: Economy = self.bot.get_cog("Economy")  # type: ignore[assignment]
        try:
            text, error = await eco.perform_transfer(message.guild.id, message.author, member, amount)  # type: ignore[union-attr]
            if error:
                await message.reply(embed=err_embed("❌ التحويل مرفوض", error), mention_author=False, delete_after=10)
            else:
                kw = await eco.transfer_reply(message.guild.id, message.author, member, amount, text)  # type: ignore[union-attr]
                await message.reply(
                    **kw, allowed_mentions=discord.AllowedMentions(users=[member], replied_user=False)
                )
                await send_event_sticker(message.channel, self.bot.db, "transfer", message.guild)   # استيكر فلوس لو موجود
        except discord.HTTPException:
            log.warning("Failed to send transfer shortcut reply")
        except Exception:
            log.exception("Transfer shortcut failed")

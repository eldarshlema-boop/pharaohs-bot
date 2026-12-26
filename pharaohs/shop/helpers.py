"""مساعدات المتجر: البوست، الدروع، صور الكروت، المخزون."""
from __future__ import annotations

import io
import time
from typing import TYPE_CHECKING, Any

import discord

from pharaohs.cards.base import (
    CARD_GIF_MAX_FRAMES,
    CARD_GIF_MAX_SRC_FRAMES,
    CARD_GIF_MAX_SRC_PIXELS,
    CARD_GIF_STORE_SIZE,
    CARD_H,
    CARD_W,
    _sample_gif,
)
from pharaohs.db.schema import GLOBAL_GID
from pharaohs.utils.guild_settings import announce_channel
from pharaohs.pil_compat import Image
from pharaohs.shop.config import (
    CARD_IMAGE_DEFAULT_OPACITY,
    CARD_IMAGE_MAX_BYTES,
    CARD_IMAGE_MAX_PIXELS,
    SHOP_GROUPS,
    SHOP_MAX_ITEMS,
    SHOP_SELECT_MAX,
)

if TYPE_CHECKING:
    from pharaohs.db.database import Database


async def get_active_boost(db: "Database", gid: int, uid: int) -> tuple[int, int] | None:
    """بيرجّع (النسبة المئوية, وقت الانتهاء) لو العضو عنده مضاعف شغّال، وإلا None."""
    row = await db.fetchone("SELECT pct, until_ts FROM member_boosts WHERE guild_id=? AND user_id=?", (gid, uid))
    if row and row["pct"] > 100 and row["until_ts"] > int(time.time()):
        return row["pct"], row["until_ts"]
    return None


async def get_card_image(db: "Database", gid: int, uid: int) -> tuple[bytes | None, float]:
    """بيرجّع (بايتات صورة الكارت أو None, الشفافية 0..1)."""
    row = await db.fetchone("SELECT image, opacity FROM member_card_images WHERE guild_id=? AND user_id=?", (GLOBAL_GID, uid))
    if row and row["image"]:
        return bytes(row["image"]), row["opacity"] / 100
    return None, CARD_IMAGE_DEFAULT_OPACITY / 100


def _process_card_gif(img: "Image.Image") -> bytes:
    """بيصغّر الـ GIF/WEBP المتحرك (عيّنات فريمات + قص على نسبة الكارت) ويرجّعه GIF."""
    if getattr(img, "n_frames", 1) > CARD_GIF_MAX_SRC_FRAMES:
        raise ValueError(f"الصورة المتحركة فيها فريمات كتير (الحد {CARD_GIF_MAX_SRC_FRAMES})، قصّرها وجرب تاني.")
    if img.width * img.height > CARD_GIF_MAX_SRC_PIXELS:
        raise ValueError("أبعاد الصورة المتحركة كبيرة، صغّرها (مثلاً 1000×500) وجرب تاني.")
    frames, durs = _sample_gif(img, CARD_GIF_MAX_FRAMES)
    w2, h2 = CARD_GIF_STORE_SIZE
    outs = []
    for fr in frames:
        scale = max(w2 / fr.width, h2 / fr.height)
        fr = fr.resize((max(w2, round(fr.width * scale)), max(h2, round(fr.height * scale))), Image.Resampling.LANCZOS)
        left, top = (fr.width - w2) // 2, (fr.height - h2) // 2
        fr = fr.crop((left, top, left + w2, top + h2))
        flat = Image.new("RGB", (w2, h2), (0, 0, 0))   # الشفافية بتتسطّح على الأسود (الكارت غامق)
        flat.paste(fr, mask=fr.getchannel("A"))
        outs.append(flat)
    buf = io.BytesIO()
    outs[0].save(buf, format="GIF", save_all=True, append_images=outs[1:], duration=durs, loop=0, optimize=False)
    data = buf.getvalue()
    if len(data) > CARD_IMAGE_MAX_BYTES:
        raise ValueError("الصورة المتحركة تقيلة حتى بعد التصغير، جرب GIF أبسط أو أقصر.")
    return data


def process_card_image(raw: bytes) -> bytes:
    """بيتحقق من الصورة ويقصّها/يصغّرها لمقاس الكارت (1000×500) ويرجّعها PNG (لو فيها شفافية) أو JPEG، أو GIF لو متحركة. بيرمي ValueError برسالة للعضو."""
    try:
        img = Image.open(io.BytesIO(raw))
        img.verify()
        img = Image.open(io.BytesIO(raw))
    except Exception:
        raise ValueError("الملف ده مش صورة سليمة (استخدم PNG أو JPG أو WEBP).")
    if img.format not in ("PNG", "JPEG", "WEBP", "GIF"):
        raise ValueError("الصيغة لازم تكون PNG أو JPG أو WEBP أو GIF.")
    if img.width * img.height > CARD_IMAGE_MAX_PIXELS:
        raise ValueError("الصورة ضخمة أوي، صغّرها وجرب تاني.")
    if getattr(img, "is_animated", False) and img.format in ("GIF", "WEBP"):
        return _process_card_gif(img)   # 🎞️ صورة متحركة: بتفضل متحركة على الكارت
    if getattr(img, "is_animated", False):
        img.seek(0)
    img = img.convert("RGBA")
    # قص من النص (cover) على نسبة الكارت 2:1
    W, H = CARD_W, CARD_H
    scale = max(W / img.width, H / img.height)
    img = img.resize((max(W, round(img.width * scale)), max(H, round(img.height * scale))), Image.Resampling.LANCZOS)
    left, top = (img.width - W) // 2, (img.height - H) // 2
    img = img.crop((left, top, left + W, top + H))
    out = io.BytesIO()
    if img.getchannel("A").getextrema()[0] < 255:
        img.save(out, "PNG", optimize=True)
    else:
        img.convert("RGB").save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue()


async def get_perk(db: "Database", gid: int, uid: int, perk: str) -> tuple[int, int] | None:
    """بيرجّع (وقت الانتهاء, عدد الشحنات) لو الميزة شغّالة عند العضو، وإلا None."""
    row = await db.fetchone("SELECT until_ts, charges FROM member_perks WHERE guild_id=? AND user_id=? AND perk=?", (gid, uid, perk))
    if row and (row["until_ts"] > int(time.time()) or (row["until_ts"] == 0 and row["charges"] > 0)):
        return row["until_ts"], row["charges"]
    return None


async def set_perk(db: "Database", gid: int, uid: int, perk: str, until_ts: int, charges: int) -> None:
    await db.execute(
        "INSERT INTO member_perks (guild_id, user_id, perk, until_ts, charges) VALUES (?,?,?,?,?) "
        "ON CONFLICT(guild_id, user_id, perk) DO UPDATE SET until_ts=excluded.until_ts, charges=excluded.charges",
        (gid, uid, perk, until_ts, charges),
    )


def announce_target(guild: discord.Guild) -> Any:
    return announce_channel(guild) or guild.system_channel


async def get_active_shield(db: "Database", gid: int, uid: int) -> int | None:
    """بيرجّع وقت انتهاء درع التقصير لو شغّال، وإلا None."""
    row = await db.fetchone("SELECT until_ts FROM member_shields WHERE guild_id=? AND user_id=?", (gid, uid))
    if row and row["until_ts"] > int(time.time()):
        return row["until_ts"]
    return None


def stock_text(stock: int | None) -> str:
    if stock is None:
        return "متاح"
    return f"متبقي {stock}" if stock > 0 else "نفد ❌"


def stock_badge(stock: int | None) -> str:
    if stock is None:
        return "🟢 متاح"
    if stock <= 0:
        return "🔴 نفد"
    return f"🟡 متبقي {stock}"


def shop_groups(items: list) -> list[tuple[str, str, list]]:
    """بيقسّم المنتجات على الأقسام (الأقسام الفاضية بتتشال)."""
    shown = items[:SHOP_MAX_ITEMS]
    named = {k for _, _, kinds in SHOP_GROUPS if kinds for k in kinds}
    out = []
    for key, title, kinds in SHOP_GROUPS:
        sub = [it for it in shown if (it["kind"] in kinds if kinds else it["kind"] not in named)][:SHOP_SELECT_MAX]
        if sub:
            out.append((key, title, sub))
    return out

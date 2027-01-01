import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

DB = "lessons.db"


async def _run(sql, args=()):
    async with aiosqlite.connect(DB) as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS lessons "
            "(id INTEGER PRIMARY KEY, guild_id INTEGER, text TEXT)"
        )
        async with db.execute(sql, args) as cur:
            rows = await cur.fetchall()
        await db.commit()
        return rows


async def get_lessons(guild_id: int) -> str:
    """ضيف الناتج على آخر برومبت المساعد."""
    rows = await _run("SELECT text FROM lessons WHERE guild_id=? ORDER BY id", (guild_id,))
    if not rows:
        return ""
    return "\n\nتعليمات من إدارة السيرفر:\n" + "\n".join(f"- {r[0]}" for r in rows)


@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
class Teach(commands.GroupCog, group_name="تعليم", group_description="تعليم المساعد"):
    @app_commands.command(name="اضافة", description="علّم المساعد حاجة جديدة")
    async def add(self, i: discord.Interaction, text: app_commands.Range[str, 1, 500]):
        await _run("INSERT INTO lessons (guild_id, text) VALUES (?, ?)", (i.guild_id, text))
        await i.response.send_message("اتعلمتها ✅", ephemeral=True)

    @app_commands.command(name="عرض", description="اعرض التعليمات")
    async def show(self, i: discord.Interaction):
        rows = await _run("SELECT id, text FROM lessons WHERE guild_id=? ORDER BY id", (i.guild_id,))
        msg = "\n".join(f"**{r[0]}.** {r[1]}" for r in rows) or "مفيش تعليمات لسه."
        await i.response.send_message(msg[:2000], ephemeral=True)

    @app_commands.command(name="مسح", description="امسح تعليمة برقمها")
    async def delete(self, i: discord.Interaction, number: int):
        rows = await _run(
            "DELETE FROM lessons WHERE id=? AND guild_id=? RETURNING id", (number, i.guild_id)
        )
        await i.response.send_message("اتمسحت ✅" if rows else "مفيش تعليمة بالرقم ده.", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Teach(bot))

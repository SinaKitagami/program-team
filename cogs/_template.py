from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from core import slash, ui


class ClassName(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(description="コマンドの説明")
    @app_commands.describe(text="引数の説明")
    @slash.guild_only()
    async def command_name(self, ctx, text: Optional[str]):
        if text is None:
            await ctx.ask("入力画面の題名", text=ui.text_input("欄の名前", max_length=100))
            return
        await ctx.send(discord.utils.escape_mentions(text))

    @commands.Cog.listener()
    async def on_member_join(self, member):
        pass


async def setup(bot):
    await bot.add_cog(ClassName(bot))

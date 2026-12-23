import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash

DESCRIPTION_LIMIT = 4096


class mini_features(commands.Cog):

    def __init__(self, bot):
        self.bot = bot
        self.menu = app_commands.ContextMenu(name="spread spoiler", callback=self.spread_spoiler)
        self.menu.add_check(ut.is_allowed)

    async def cog_load(self):
        self.bot.tree.add_command(self.menu)

    async def cog_unload(self):
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)

    async def spread_spoiler(self, interaction: discord.Interaction, message: discord.Message):
        await interaction.response.send_message(ephemeral=True, embed=discord.Embed(
            title="スポイラー展開", description=message.content.replace("||", ""), color=self.bot.ec))

    @slash.command(description="一文字ずつ隠すスポイラーの文面を作成します。")
    @app_commands.describe(text="作成のもとになるテキスト")
    async def mark_as_spoiler_each_char(self, ctx, *, text: str):
        hidden = "".join(f"\\|\\|{letter}\\|\\|" for letter in text)
        if len(hidden) > DESCRIPTION_LIMIT:
            await ctx.send(f"長すぎます。{DESCRIPTION_LIMIT // 9}文字までにしてください。", ephemeral=True)
            return
        await ctx.send(
            embed=discord.Embed(title="スポイラー化テキスト", description=hidden, color=self.bot.ec), ephemeral=True)


async def setup(bot):
    await bot.add_cog(mini_features(bot))

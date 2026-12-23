from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash, ui

TEXT_LIMIT = 3500


class mini_features(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.menu = slash.message_menu("スポイラーを外す", self.show_spoiler, "spread spoiler")

    async def cog_load(self):
        self.bot.tree.add_command(self.menu)

    async def cog_unload(self):
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)

    async def show_spoiler(self, interaction: discord.Interaction, message: discord.Message):
        text = ut.cut(message.content.replace("||", ""), TEXT_LIMIT)
        await ui.tell(interaction, text or "このメッセージには、文章がありません。", color=ui.COLOR)

    @slash.command(description="一文字ずつ隠すスポイラーの文面を作成します。")
    @app_commands.describe(text="作成のもとになるテキスト")
    async def spoiler(self, ctx, text: Optional[str]):
        if text is None:
            await ctx.ask("スポイラーの文面を作る", text=ui.text_input(
                "もとになる文章", is_long=True, max_length=TEXT_LIMIT // 9))
            return
        hidden = "".join(f"\\|\\|{letter}\\|\\|" for letter in text)
        if len(hidden) > TEXT_LIMIT:
            await ctx.fail(f"長すぎます。{TEXT_LIMIT // 9}文字までにしてください。")
            return
        await ctx.send(f"-# 下の文章をコピーして送ってください\n{hidden}", ephemeral=True)


async def setup(bot):
    await bot.add_cog(mini_features(bot))

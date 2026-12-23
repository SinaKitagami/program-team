from typing import Optional

from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash
from core.help_pages import HelpPages, all_commands, command_card


class bot_help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(description="思惟奈ちゃんの使い方と、コマンドの一覧を表示します。")
    @app_commands.describe(rcmd="説明を見たいコマンド")
    async def help(self, ctx, rcmd: Optional[str] = None):
        if rcmd is None:
            await HelpPages(self.bot).send(ctx)
            return
        command = all_commands(self.bot).get(rcmd.strip().removeprefix("/"))
        if command is None:
            await ctx.send("そのコマンドは見つかりませんでした。候補から選んでください。", ephemeral=True)
            return
        await command_card(self.bot, command).send(ctx)

    @help.autocomplete("rcmd")
    async def _complete(self, _interaction, current):
        return ut.choices(all_commands(self.bot), current.removeprefix("/"))


async def setup(bot):
    await bot.add_cog(bot_help(bot))

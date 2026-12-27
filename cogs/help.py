from discord import app_commands
from discord.ext import commands

from core import slash
from core import util as ut
from core.help_pages import HelpPages, all_commands, command_card


class Help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(description="思惟奈ちゃんの使い方と、コマンドの一覧を表示します。")
    @app_commands.describe(rcmd="説明を見たいコマンド")
    @app_commands.rename(rcmd="command")
    async def help(self, ctx, rcmd: str | None = None):
        if rcmd is None:
            await HelpPages(self.bot).send(ctx)
            return
        command = all_commands(self.bot).get(rcmd.strip().removeprefix("/"))
        if command is None:
            await ctx.fail("そのコマンドは見つかりませんでした。候補から選んでください。")
            return
        await command_card(self.bot, command).send(ctx)

    @help.autocomplete("rcmd")
    async def _complete(self, _interaction, current):
        return ut.choices(all_commands(self.bot), current.removeprefix("/"))


async def setup(bot):
    await bot.add_cog(Help(bot))

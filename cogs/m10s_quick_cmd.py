import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash
from core.ui import reports_errors

LABEL_LIMIT = 80
HIDDEN = {"manage"}


def shown_commands(bot):
    """パネルに載せられるコマンド"""
    return {
        command.qualified_name: command for command in bot.tree.walk_commands()
        if isinstance(command, app_commands.Command) and command.qualified_name not in HIDDEN}


def find_command(bot, text):
    """以前の呼び出し方の文から、今のコマンドを探す。無ければNone"""
    children = bot.tree.get_commands(type=discord.AppCommandType.chat_input)
    for word in text.split():
        found = next(
            (child for child in children if word in (child.name, *ut.OLD_ALIASES.get(child.name, ()))), None)
        if not isinstance(found, app_commands.Group):
            return found
        children = found.commands
    return None


class OldQuickButton(discord.ui.DynamicItem[discord.ui.Button], template="quick(?:run|act):(?P<command>(?s:.+))"):
    """以前のパネルのボタン。押した人に、代わりのコマンドを案内する"""

    def __init__(self, item, command):
        super().__init__(item)
        self.command = command

    @classmethod
    async def from_custom_id(cls, _interaction, item, match):
        return cls(item, match["command"].replace("__", " "))

    @reports_errors
    async def callback(self, interaction):
        bot = interaction.client
        command = find_command(bot, self.command)
        text = f"代わりに{bot.mention(command)}を使ってください。" if command else "`/`を入力すると、使えるコマンドが出ます。"
        await interaction.response.send_message(f"> このボタンは使えなくなりました。\n　{text}", ephemeral=True)


class m10s_quick_cmd(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(OldQuickButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(OldQuickButton)

    @slash.command(name="shortcut", description="クイックコマンド呼び出しのパネルを作成します。")
    @app_commands.describe(label="パネルの表示名", run_command="呼び出すコマンド")
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @slash.guild_only()
    async def quick_command_create(self, ctx, label: str, run_command: str):
        if len(label) > LABEL_LIMIT:
            await ctx.send(f"> 表示名は{LABEL_LIMIT}文字までです。", ephemeral=True)
            return
        command = shown_commands(self.bot).get(run_command.strip().removeprefix("/"))
        if command is None:
            await ctx.send("> そのコマンドはありません。候補から選んでください。", ephemeral=True)
            return
        embed = discord.Embed(
            title=label, color=self.bot.ec,
            description=f"{self.bot.mention(command)}\n上のコマンド名を押すと、入力欄に入ります。")
        embed.set_footer(text="使用しなくなった場合は、このメッセージを削除してください。")
        await ctx.channel.send(embed=embed)
        await ctx.send("> 設定しました。", ephemeral=True)

    @quick_command_create.autocomplete("run_command")
    async def _complete_command(self, _interaction, current):
        return ut.choices(sorted(shown_commands(self.bot)), current.removeprefix("/"))


async def setup(bot):
    await bot.add_cog(m10s_quick_cmd(bot))

import copy

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core.ui import reports_errors

LABEL_LIMIT = 80
PREFIX = "quickrun:"
COMMAND_LIMIT = 100 - len(PREFIX)


async def run_command(interaction, command):
    """ボタンを押した人が、そのチャンネルでコマンドを投稿したときと同じように動かす"""
    message = copy.copy(interaction.message)
    message.id = interaction.id
    message.author = interaction.user
    message.content = f"s-{command}"
    ctx = await interaction.client.get_context(message)
    if ctx.command is not None and not isinstance(ctx.command, (commands.HybridCommand, commands.HybridGroup)):
        await interaction.response.send_message("> 運営用のコマンドは、ボタンからは実行できません。", ephemeral=True)
        return
    await interaction.response.send_message(
        f"> クイックコマンド呼び出し(ベータ版)による{interaction.user}のコマンド`{command}`の実行")
    await interaction.client.invoke(ctx)


class QuickButton(discord.ui.DynamicItem[discord.ui.Button], template=rf"{PREFIX}(?P<command>(?s:.+))"):
    def __init__(self, command, label=None):
        super().__init__(discord.ui.Button(
            label=label or command[:LABEL_LIMIT], style=discord.ButtonStyle.primary, custom_id=PREFIX + command))
        self.command = command

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(match["command"])

    @reports_errors
    async def callback(self, interaction):
        await run_command(interaction, self.command)


class OldQuickButton(discord.ui.DynamicItem[discord.ui.Button], template="quickact:(?P<command>.+)"):
    """空白を「__」に置き換えていた頃に設置されたボタン"""

    def __init__(self, item, command):
        super().__init__(item)
        self.command = command

    @classmethod
    async def from_custom_id(cls, _interaction, item, match):
        return cls(item, match["command"].replace("__", " "))

    @reports_errors
    async def callback(self, interaction):
        await run_command(interaction, self.command)


class m10s_quick_cmd(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(QuickButton, OldQuickButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(QuickButton, OldQuickButton)

    @commands.hybrid_command(name="shortcut", description="クイックコマンド呼び出しのパネルを作成します。")
    @app_commands.describe(label="呼び出しボタンの表示名", run_command="呼び出すコマンド")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def quick_command_create(self, ctx, label: str, *, run_command: str):
        if len(label) > LABEL_LIMIT or len(run_command) > COMMAND_LIMIT:
            await ctx.send(
                f"> 表示名は{LABEL_LIMIT}文字まで、コマンドは{COMMAND_LIMIT}文字までです。", ephemeral=True)
            return
        embed = discord.Embed(
            title="クイックコマンド呼び出し", color=self.bot.ec,
            description=f"このメッセージのボタンを押すと`{run_command}`コマンドが実行されます。")
        embed.set_footer(text="使用しなくなった場合は、このメッセージを削除してください。")
        view = discord.ui.View(timeout=None).add_item(QuickButton(run_command, label))
        await ctx.channel.send(embed=embed, view=view)
        if ctx.interaction:
            await ctx.send("> 設定しました。", ephemeral=True)


async def setup(bot):
    await bot.add_cog(m10s_quick_cmd(bot))

from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash, ui
from core.card import Card

LABEL_LIMIT = 80
HIDDEN = {"manage"}


def shown_commands(bot):
    """パネルに載せられるコマンド"""
    return {
        command.qualified_name: command for command in bot.tree.walk_commands()
        if isinstance(command, app_commands.Command) and command.qualified_name not in HIDDEN}


def find_command(bot, text):
    """以前の呼び出し方の文から、今のコマンドを探す。無ければNone"""
    originals = {alias: name for name, aliases in ut.OLD_ALIASES.items() for alias in aliases}
    commands_ = shown_commands(bot)
    words = text.split()
    for end in range(len(words), 0, -1):
        for found in (words[:end], [originals.get(word, word) for word in words[:end]]):
            name = " ".join(found)
            name = ut.MOVED.get(name, name)
            if name in commands_:
                return commands_[name]
    for word in words[:2]:
        name = originals.get(word, word)
        for path, command in commands_.items():
            if path.split()[-1] == name:
                return command
    return None


class OldQuickButton(discord.ui.DynamicItem[discord.ui.Button], template="quick(?:run|act):(?P<command>(?s:.+))"):
    """以前のパネルのボタン。押した人に、代わりのコマンドを案内する"""

    def __init__(self, item, command):
        super().__init__(item)
        self.command = command

    @classmethod
    async def from_custom_id(cls, _interaction, item, match):
        return cls(item, match["command"].replace("__", " "))

    @ui.reports_errors
    async def callback(self, interaction):
        bot = interaction.client
        command = find_command(bot, self.command)
        text = f"代わりに{bot.mention(command)}を使ってください。" if command else "`/`を入力すると、使えるコマンドが出ます。"
        await ui.tell(interaction, f"このボタンは使えなくなりました。\n{text}", color=ui.COLOR)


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
    async def quick_command_create(self, ctx, label: Optional[str], run_command: Optional[str]):
        if label is None or run_command is None:
            await ctx.ask(
                "コマンドのパネルを作る",
                label=ui.text_input("パネルの表示名", default=label and label[:LABEL_LIMIT], max_length=LABEL_LIMIT),
                run_command=ui.split_inputs("呼び出すコマンド", [
                    discord.SelectOption(
                        label=f"/{name}", value=name, description=ut.cut(command.description, 100),
                        default=name == run_command)
                    for name, command in sorted(shown_commands(self.bot).items())]))
            return
        if len(label) > LABEL_LIMIT:
            await ctx.fail(f"表示名は{LABEL_LIMIT}文字までです。")
            return
        command = shown_commands(self.bot).get(run_command.strip().removeprefix("/"))
        if command is None:
            await ctx.fail("そのコマンドはありません。候補から選んでください。")
            return
        card = Card(label, self.bot.ec)
        card.description = f"{self.bot.mention(command)}\n上のコマンド名を押すと、入力欄に入ります。"
        card.footer = "使わなくなったら、このメッセージを削除してください。"
        await ctx.channel.send(view=card.view(), allowed_mentions=discord.AllowedMentions.none())
        await ctx.send("パネルを出しました。", ephemeral=True)

    @quick_command_create.autocomplete("run_command")
    async def _complete_command(self, _interaction, current):
        return ut.choices(sorted(shown_commands(self.bot)), current.removeprefix("/"))


async def setup(bot):
    await bot.add_cog(m10s_quick_cmd(bot))

from itertools import groupby
from typing import Any

import discord
from discord import app_commands
from discord.ext import commands

from core import operations, slash, ui
from core import util as ut

NOT_STAFF = "このコマンドは、運営だけが使えます。"
REMOVED = "この操作は取り外されています。{}を開き直してください。"
UNKNOWN = "その操作は、見つからないか、使う権限がありません。候補から選んでください。"
HINT = "-# `/manage`の`operation`に操作の名前を入れると、メニューを開かずに始められます。"
ALL = "すべての操作"
RECENT_LIMIT = 5
CHOICE_LIMIT = 25
DESCRIPTION_LIMIT = 100


class OperationButton(discord.ui.Button):
    def __init__(self, operation, label=None):
        super().__init__(
            label=label or ("入力する" if operation.fields else "実行する"), custom_id=f"operation:{operation.key}",
            style=discord.ButtonStyle.danger if operation.is_risky else discord.ButtonStyle.secondary)
        self.key = operation.key

    async def callback(self, interaction: Any):
        operation = operations.OPERATIONS.get(self.key)
        if operation is None:
            await operations.refuse(interaction, REMOVED.format(interaction.client.mention_name("manage")))
        else:
            await operations.start(interaction, operation)


class OperationMenu(ui.OwnerOnly):
    """はじめは操作の一覧と、最近使った操作のボタンを出す。分類を選ぶと、その操作が説明とボタン付きで並ぶ"""

    def __init__(self, owner, found: list[operations.Operation], color):
        super().__init__(owner)
        self.color = color
        self.found = found
        self.categories = {name: list(group) for name, group in groupby(found, lambda operation: operation.category)}
        self.show(ALL if len(self.categories) > 1 else found[0].category)

    def show(self, category):
        self.clear_items()
        parts: list[discord.ui.Item] = [discord.ui.TextDisplay("### 運営用メニュー")]
        if len(self.categories) > 1:
            parts.append(ui.row(self._category_select(category)))
        parts.append(discord.ui.Separator())
        parts += self._overview() if category == ALL else [
            discord.ui.Section(discord.ui.TextDisplay(describe(operation)), accessory=OperationButton(operation))
            for operation in self.categories[category]]
        self.add_item(discord.ui.Container(*parts, accent_colour=self.color))

    def _category_select(self, current):
        options = [discord.SelectOption(label=ALL, emoji="📋", default=current == ALL)]
        options += [
            discord.SelectOption(
                label=name, emoji=operations.CATEGORIES[name], default=name == current,
                description=ut.cut(labels(found), DESCRIPTION_LIMIT))
            for name, found in self.categories.items()]
        return ui.select(self._choose, "分類を選ぶ", options=options)

    async def _choose(self, interaction, values):
        self.show(values[0])
        await interaction.response.edit_message(view=self)

    def _overview(self):
        parts = []
        if used := operations.recent(self.owner, self.found)[:RECENT_LIMIT]:
            parts += [
                ui.small("最近使った操作"), ui.row(*(OperationButton(operation, operation.label) for operation in used)),
                discord.ui.Separator()]
        parts += [
            discord.ui.TextDisplay(f"{operations.CATEGORIES[name]} **{name}**\n-# {labels(found)}")
            for name, found in self.categories.items()]
        return [*parts, discord.ui.Separator(), discord.ui.TextDisplay(HINT)]


def labels(found):
    return "、".join(operation.label for operation in found)


def describe(operation):
    lines = [f"**{operation.label}**", f"-# {operation.key}"]
    if operation.fields:
        lines[1] += f" ・ 入力:{'、'.join(field.label for field in operation.fields)}"
    return "\n".join(lines)


class ManageMenu(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(description="運営用のメニューを開きます。運営だけが使えます。")
    @app_commands.describe(operation="すぐに始める操作。省略すると、メニューを開きます")
    @slash.guild_only()
    async def manage(self, ctx, operation: str | None = None):
        found = await operations.available(self.bot, ctx.author)
        if not found:
            await ctx.send(NOT_STAFF, ephemeral=True)
        elif operation is None:
            view = OperationMenu(ctx.author, found, self.bot.ec)
            view.message = await ctx.send(view=view, ephemeral=True)
        else:
            name = operation.strip()
            chosen = next((one for one in found if name in (one.key, one.label)), None)
            if chosen:
                await operations.start(ctx.interaction, chosen)
            else:
                await ctx.fail(UNKNOWN)

    @manage.autocomplete("operation")
    async def _complete(self, interaction, current):
        """最近使った操作を先に出す"""
        found = await operations.available(self.bot, interaction.user)
        used = operations.recent(interaction.user, found)
        word = current.strip().lower()
        return [
            app_commands.Choice(name=f"{one.label}({one.category})", value=one.key)
            for one in (*used, *(one for one in found if one not in used))
            if any(word in text.lower() for text in (one.label, one.key, one.category))][:CHOICE_LIMIT]


async def setup(bot):
    await bot.add_cog(ManageMenu(bot))

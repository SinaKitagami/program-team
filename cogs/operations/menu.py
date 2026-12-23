import discord
from discord.ext import commands

from core import operations, slash, ui

NOT_STAFF = "このコマンドは、運営だけが使えます。"


class OperationMenu(ui.OwnerView):
    """分類を選ぶと、その分類の操作が出る"""

    def __init__(self, owner, found):
        super().__init__(owner)
        self.categories = {}
        for operation in found:
            self.categories.setdefault(operation.category, []).append(operation)
        self._show(next(iter(self.categories)))

    def _show(self, category):
        self.choose_category.options = [
            discord.SelectOption(label=name, default=name == category) for name in self.categories]
        self.choose_operation.options = [
            discord.SelectOption(label=operation.label, value=operation.key, description=operation.key)
            for operation in self.categories[category]]

    @discord.ui.select(placeholder="分類", options=[discord.SelectOption(label="-")])
    async def choose_category(self, interaction, select):
        self._show(select.values[0])
        await interaction.response.edit_message(view=self)

    @discord.ui.select(placeholder="操作", options=[discord.SelectOption(label="-")])
    async def choose_operation(self, interaction, select):
        await operations.start(interaction, operations.OPERATIONS[select.values[0]])


class ManageMenu(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(description="運営用のメニューを開きます。運営だけが使えます。")
    @slash.guild_only()
    async def manage(self, ctx):
        found = await operations.available(self.bot, ctx.author)
        if not found:
            await ctx.send(NOT_STAFF, ephemeral=True)
            return
        view = OperationMenu(ctx.author, found)
        view.message = await ctx.send("> 運営用メニュー", view=view, ephemeral=True)


async def setup(bot):
    await bot.add_cog(ManageMenu(bot))

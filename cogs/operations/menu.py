import discord
from discord.ext import commands

from core import operations, slash, ui

NOT_STAFF = "このコマンドは、運営だけが使えます。"
REMOVED = "この操作は取り外されています。`/manage`を開き直してください。"


class CategoryButton(discord.ui.Button):
    def __init__(self, category, *, is_open):
        style = discord.ButtonStyle.primary if is_open else discord.ButtonStyle.secondary
        super().__init__(label=category, style=style, disabled=is_open)

    async def callback(self, interaction):
        menu = self.view
        menu.show(self.label)
        await interaction.response.edit_message(view=menu)


class OperationButton(discord.ui.Button):
    def __init__(self, operation):
        super().__init__(
            label="入力する" if operation.fields else "実行する", custom_id=f"operation:{operation.key}",
            style=discord.ButtonStyle.danger if operation.is_risky else discord.ButtonStyle.secondary)
        self.key = operation.key

    async def callback(self, interaction):
        operation = operations.OPERATIONS.get(self.key)
        if operation is None:
            await operations.refuse(interaction, REMOVED)
        else:
            await operations.start(interaction, operation)


class OperationMenu(ui.OwnerOnly, discord.ui.LayoutView):
    """分類のボタンを押すと、その分類の操作が並ぶ。操作は右のボタンで始める"""

    def __init__(self, owner, found, color):
        super().__init__(owner)
        self.color = color
        self.categories = {}
        for operation in found:
            self.categories.setdefault(operation.category, []).append(operation)
        self.show(next(iter(self.categories)))

    def show(self, category):
        self.clear_items()
        parts = [discord.ui.TextDisplay("### 運営用メニュー")]
        if len(self.categories) > 1:
            parts.append(discord.ui.ActionRow(*(
                CategoryButton(name, is_open=name == category) for name in self.categories)))
        parts.append(discord.ui.Separator())
        parts += [
            discord.ui.Section(discord.ui.TextDisplay(describe(operation)), accessory=OperationButton(operation))
            for operation in self.categories[category]]
        self.add_item(discord.ui.Container(*parts, accent_colour=self.color))


def describe(operation):
    lines = [f"**{operation.label}**", f"-# {operation.key}"]
    if operation.fields:
        lines[1] += f" ・ 入力:{'、'.join(field.label for field in operation.fields)}"
    return "\n".join(lines)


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
        view = OperationMenu(ctx.author, found, self.bot.ec)
        view.message = await ctx.send(view=view, ephemeral=True)


async def setup(bot):
    await bot.add_cog(ManageMenu(bot))

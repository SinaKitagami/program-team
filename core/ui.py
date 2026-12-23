import discord

from core import errors

TIMEOUT = 300


async def _report(interaction, error, name):
    async def send(*args, **kwargs):
        if interaction.response.is_done():
            await interaction.followup.send(*args, ephemeral=True, **kwargs)
        else:
            await interaction.response.send_message(*args, ephemeral=True, **kwargs)

    async def translate(key, *args):
        return await interaction.client._(interaction.user, key, *args)

    await errors.report(
        interaction.client, error, command_name=name, guild=interaction.guild, user=interaction.user,
        translate=translate, send=send)


class OwnerView(discord.ui.View):
    """コマンドを実行した人だけが押せるボタン。時間が過ぎると押せなくする"""

    def __init__(self, owner, *, timeout=TIMEOUT):
        super().__init__(timeout=timeout)
        self.owner = owner
        self.message = None

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner.id:
            return True
        await interaction.response.send_message("コマンドを実行した人だけが操作できます。", ephemeral=True)
        return False

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def on_error(self, interaction, error, item):
        await _report(interaction, error, type(self).__name__)


class InputModal(discord.ui.Modal):
    """入力画面。失敗したときは利用者に案内する"""

    async def on_error(self, interaction, error):
        await _report(interaction, error, type(self).__name__)


class _OpenButton(OwnerView):
    def __init__(self, owner, label, create_modal):
        super().__init__(owner)
        self.create_modal = create_modal
        self.open.label = label

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def open(self, interaction, _button):
        await interaction.response.send_modal(self.create_modal())


async def open_modal(ctx, label, create_modal):
    """入力画面を開く。prefixのときは、開くためのボタンを先に送る"""
    if ctx.interaction:
        await ctx.interaction.response.send_modal(create_modal())
        return
    view = _OpenButton(ctx.author, label, create_modal)
    view.message = await ctx.send("下のボタンから入力してください。", view=view)


async def ask_again(interaction, text, create_modal):
    """入力に不備があることを伝え、書いた内容を残したままやり直せるようにする"""
    view = _OpenButton(interaction.user, "書き直す", create_modal)
    await interaction.response.send_message(text, view=view, ephemeral=True)

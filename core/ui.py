import functools
import unicodedata
from typing import Awaitable, Callable, NamedTuple

import discord

from core import errors

TIMEOUT = 300
EMOJI_LENGTH = 30


async def report(interaction, error, name):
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


def reports_errors(callback):
    """再起動の後も押せるボタン(DynamicItem)で、失敗したときに利用者へ案内する"""
    @functools.wraps(callback)
    async def wrapper(self, interaction):
        try:
            await callback(self, interaction)
        except Exception as error:
            await report(interaction, error, type(self).__name__)
    return wrapper


def find_emoji(bot, text):
    """ボタンやリアクションに使える絵文字の文字列。使えなければNone"""
    text = text.strip()
    custom_id = text if text.isdecimal() else discord.PartialEmoji.from_str(text).id
    if custom_id:
        emoji = bot.get_emoji(int(custom_id))
        return str(emoji) if emoji else None
    is_symbol = any(unicodedata.category(letter) in ("So", "Sm") or letter in "\ufe0f\u20e3" for letter in text)
    is_word = "\u20e3" not in text and any(letter.isalnum() and letter != "ℹ" for letter in text)
    return text if is_symbol and not is_word and " " not in text and len(text) <= EMOJI_LENGTH else None


class OwnerOnly:
    """コマンドを実行した人だけが操作できる画面。時間が過ぎると押せなくする"""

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
        for item in self.walk_children():
            if hasattr(item, "disabled"):
                item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def on_error(self, interaction, error, item):
        await report(interaction, error, type(self).__name__)


class OwnerLayout(OwnerOnly, discord.ui.LayoutView):
    """1枚の画面に付けるボタン"""


class OwnerView(OwnerOnly, discord.ui.View):
    """投稿の下に付けるボタン"""


class InputModal(discord.ui.Modal):
    """入力画面。失敗したときは利用者に案内する"""

    async def on_error(self, interaction, error):
        await report(interaction, error, type(self).__name__)


class _RetryButton(OwnerView):
    def __init__(self, owner, create_modal):
        super().__init__(owner)
        self.create_modal = create_modal

    @discord.ui.button(label="書き直す", style=discord.ButtonStyle.primary)
    async def open(self, interaction, _button):
        await interaction.response.send_modal(self.create_modal())


async def ask_again(interaction, text, create_modal):
    """入力に不備があることを伝え、書いた内容を残したままやり直せるようにする"""
    view = _RetryButton(interaction.user, create_modal)
    await interaction.response.send_message(text, view=view, ephemeral=True)


class Pager(OwnerView):
    """「前へ」「次へ」で切り替える表示。renderはページ番号を受け取り、Embedを返す"""

    def __init__(self, owner, count, render, page=0):
        super().__init__(owner)
        self.count = count
        self.render = render
        self.page = page

    async def _turn(self, interaction, step):
        self.page = (self.page + step) % self.count
        embed = await discord.utils.maybe_coroutine(self.render, self.page)
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="前へ")
    async def previous(self, interaction, _button):
        await self._turn(interaction, -1)

    @discord.ui.button(label="次へ")
    async def next(self, interaction, _button):
        await self._turn(interaction, 1)


async def send_pages(ctx, count, render, first=0):
    embed = await discord.utils.maybe_coroutine(render, first)
    if count == 1:
        return await ctx.send(embed=embed)
    view = Pager(ctx.author, count, render, first)
    view.message = await ctx.send(embed=embed, view=view)
    return view.message


class Confirm(OwnerView):
    """2つのボタンで確認する。waitの後のvalueは、押したほうのTrueかFalseか、時間切れのNone"""

    def __init__(self, owner, yes, no=None, *, timeout=TIMEOUT):
        super().__init__(owner, timeout=timeout)
        self.value = None
        self.accept.label = yes
        self.refuse.label = no
        if no is None:
            self.remove_item(self.refuse)

    async def _answer(self, interaction, value):
        self.value = value
        self.stop()
        await interaction.response.edit_message(view=None)

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def accept(self, interaction, _button):
        await self._answer(interaction, True)

    @discord.ui.button()
    async def refuse(self, interaction, _button):
        await self._answer(interaction, False)


async def ask(send, owner, text, yes, no=None, *, timeout=TIMEOUT):
    """確認のボタンを送って待つ。(答え, 送った投稿)を返す"""
    view = Confirm(owner, yes, no, timeout=timeout)
    view.message = await send(text, view=view)
    await view.wait()
    return view.value, view.message


class Page(NamedTuple):
    value: str
    label: str
    description: str
    render: Callable[[], Awaitable[discord.ui.Container]]


class PageMenu(OwnerOnly, discord.ui.LayoutView):
    """1枚の画面の下の選択メニューで、ほかのページに切り替える表示。開いた時点でfirstのページを出す"""

    def __init__(self, owner, pages, first=None):
        super().__init__(owner)
        self.pages = {page.value: page for page in pages}
        self.current = first or pages[0].value

    async def send(self, ctx, **options):
        await self._show()
        self.message = await ctx.send(view=self, allowed_mentions=discord.AllowedMentions.none(), **options)

    async def _show(self):
        container = await self.pages[self.current].render()
        self.select = discord.ui.Select(options=[
            discord.SelectOption(
                label=page.label, value=page.value, description=page.description, default=page.value == self.current)
            for page in self.pages.values()])
        self.select.callback = self._choose
        container.add_item(discord.ui.TextDisplay("-# 表示を切り替える"))
        container.add_item(discord.ui.ActionRow(self.select))
        self.clear_items()
        self.add_item(container)

    async def _choose(self, interaction):
        await interaction.response.defer()
        self.current = self.select.values[0]
        await self._show()
        await interaction.edit_original_response(view=self, allowed_mentions=discord.AllowedMentions.none())


class Fold(NamedTuple):
    label: str
    text: str
    description: str | None = None


class Collapsible(discord.ui.Item):
    """折りたたんで見せる文章。discord.py 2.7.1に無い部品なので、送る形をここで作る"""
    TYPE = 24

    def __init__(self, *folds):
        super().__init__()
        self.folds = folds

    @property
    def width(self):
        return 5

    @property
    def _total_count(self):
        return 1 + len(self.folds)

    def _is_v2(self):
        return True

    def to_component_dict(self):
        items = []
        for fold in self.folds:
            item = {"label": fold.label, "components": [discord.ui.TextDisplay(fold.text).to_component_dict()]}
            if fold.description:
                item["description"] = fold.description
            items.append(item)
        return {"type": self.TYPE, "items": items}

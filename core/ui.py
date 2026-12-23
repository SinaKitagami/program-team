import functools
import os
import unicodedata
from types import SimpleNamespace
from typing import Awaitable, Callable, NamedTuple

import discord

import m10s_util as ut
from core import errors

TIMEOUT = 300
EMOJI_LENGTH = 30
TEXT_LIMIT = 4000
SELECT_LIMIT = 25
COLOR = 0x42bcf4
ERROR_COLOR = 0xe5534b
ACCESS_CHANGED = "役職か権限が変わったため、この画面は使えません。もう一度コマンドを実行してください。"
Style = discord.ButtonStyle


def note(text, *rows, color=COLOR):
    """文章だけの短い返事。rowsにボタンの行を付けられる"""
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(discord.ui.Container(discord.ui.TextDisplay(text), *rows, accent_colour=color))
    return view


def picture_view(filename, color, text=None):
    """一緒に送る画像ファイルを見せる画面"""
    view = discord.ui.LayoutView(timeout=None)
    parts = [discord.ui.TextDisplay(text)] if text else []
    parts.append(discord.ui.MediaGallery(discord.MediaGalleryItem(f"attachment://{filename}")))
    return view.add_item(discord.ui.Container(*parts, accent_colour=color))


async def tell(interaction, text, *, color=ERROR_COLOR):
    """操作した人だけに、短い文で伝える。主に、できなかった理由"""
    await respond(interaction, note(text, color=color))


async def respond(interaction, view):
    """操作した人だけに画面を見せる。もう返事をしていれば、続きの投稿にする"""
    options = {"view": view, "ephemeral": True, "allowed_mentions": discord.AllowedMentions.none()}
    if interaction.response.is_done():
        return await interaction.followup.send(wait=True, **options)
    await interaction.response.send_message(**options)
    return await interaction.original_response()


def button(label, callback, style=Style.secondary, *, emoji=None, disabled=False):
    made = discord.ui.Button(label=label, style=style, emoji=emoji, disabled=disabled)
    if callback:
        made.callback = callback
    return made


def select(callback, placeholder, kind=discord.ui.Select, **options):
    """選ぶと、callback(interaction, 選んだもののリスト)を呼ぶメニュー"""
    made = kind(placeholder=placeholder, **options)

    async def choose(interaction):
        await callback(interaction, made.values)
    made.callback = choose
    return made


def row(*items):
    return discord.ui.ActionRow(*items)


def small(text):
    """部品の上に付ける小さな見出し"""
    return discord.ui.TextDisplay(f"-# {text}")


def select_rows(callback, placeholder, options, *, is_multiple=False):
    """選択肢が25個を超えるときは、メニューを分けて並べる"""
    rows = []
    for start in range(0, len(options), SELECT_LIMIT):
        part = options[start:start + SELECT_LIMIT]
        label = placeholder if len(options) <= SELECT_LIMIT else f"{placeholder}({start + 1}〜{start + len(part)})"
        rows.append(row(select(callback, label, options=part, max_values=len(part) if is_multiple else 1)))
    return rows


async def report(interaction, error, name):
    async def send(text):
        await tell(interaction, text)

    await errors.report(
        interaction.client, error, command_name=name, guild=interaction.guild, user=interaction.user,
        send=send)


async def is_paused(interaction):
    """メンテナンス中なら、押した人に伝えてTrueを返す。運営は、その間も操作できる"""
    if not interaction.client.is_paused_for(interaction.user):
        return False
    await tell(interaction, errors.MAINTENANCE)
    return True


def reports_errors(callback):
    """再起動の後も押せるボタン(DynamicItem)で、失敗したときに利用者へ案内する。メンテナンス中は動かさない"""
    @functools.wraps(callback)
    async def wrapper(self, interaction):
        try:
            if await is_paused(interaction):
                return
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
        if await is_paused(interaction):
            return False
        if interaction.user.id == self.owner.id:
            return True
        await tell(interaction, "コマンドを実行した人だけが操作できます。")
        return False

    def walk_children(self):
        for item in super().walk_children():
            yield item
            if isinstance(item, More):
                yield from item.actions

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


class Screen(OwnerLayout):
    """操作のたびに描き直す画面。drawが、その時点の内容のContainerを返す。noticeは一番下に出す"""
    notice = None
    _access = None

    def require_access(self, ctx):
        """開いたときの役職と権限を今も持つ人だけが、操作できるようにする"""
        self._access = frozenset(ctx.author.roles), ctx.author.guild_permissions

    async def interaction_check(self, interaction):
        if not await super().interaction_check(interaction):
            return False
        if self._access is not None:
            roles, permissions = self._access
            if not (roles.issubset(interaction.user.roles) and permissions <= interaction.user.guild_permissions):
                await tell(interaction, ACCESS_CHANGED)
                return False
        return True

    def form(self, title, submit, /, **inputs):
        """この画面から開く入力画面。送るときも、画面と同じ確認をする"""
        form = Form(title, submit, **inputs)
        form.interaction_check = self.interaction_check
        return form

    async def draw(self):
        raise NotImplementedError

    async def _redraw(self):
        container = await self.draw()
        if self.notice:
            container.add_item(discord.ui.TextDisplay(self.notice))
        self.clear_items()
        self.add_item(container)

    async def open(self, ctx, **options):
        await self._redraw()
        options.setdefault("allowed_mentions", discord.AllowedMentions.none())
        self.message = await ctx.send(view=self, **options)
        return self.message

    async def _expire(self, view):
        """時間切れのとき、別の内容に置き換える"""
        try:
            await self.message.edit(view=view, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            pass

    async def refresh(self, interaction, notice=None):
        self.notice = notice
        await self._redraw()
        await self.replace(interaction, self)

    async def allow(self, interaction, *names):
        """/comlockなどで止められた操作か確かめる。namesは操作の名前"""
        if await ut.is_open(interaction.client, ut.with_aliases(*names), interaction.user, interaction.guild):
            return True
        await tell(interaction, errors.DENIED)
        return False

    async def close(self, interaction, view):
        """操作を終えて、別の内容に置き換える"""
        self.stop()
        await self.replace(interaction, view)

    async def replace(self, interaction, view):
        options = {"view": view, "allowed_mentions": discord.AllowedMentions.none()}
        pressed = interaction.message
        if pressed and self.message and pressed.id != self.message.id:
            await self.message.edit(**options)
            await self._finish_retry(interaction)
        elif interaction.response.is_done():
            await interaction.edit_original_response(**options)
        else:
            await interaction.response.edit_message(**options)

    async def _finish_retry(self, interaction):
        """ask_againの投稿から書き直したときは、その投稿も結果に置き換える"""
        view = note(self.notice or "反映しました。")
        if interaction.response.is_done():
            await interaction.edit_original_response(view=view)
        else:
            await interaction.response.edit_message(view=view)


class InputModal(discord.ui.Modal):
    """入力画面。失敗したときは利用者に案内する"""

    async def interaction_check(self, interaction):
        return not await is_paused(interaction)

    async def on_error(self, interaction, error):
        await report(interaction, error, type(self).__name__)


def text_input(label, *, description=None, is_long=False, **options):
    style = discord.TextStyle.paragraph if is_long else discord.TextStyle.short
    return discord.ui.Label(
        text=label, description=description, component=discord.ui.TextInput(style=style, **options))


def pick_input(label, kind, *, description=None, **options):
    """役職やチャンネルを選ぶ欄。kindはdiscord.ui.RoleSelectなど"""
    return discord.ui.Label(text=label, description=description, component=kind(**options))


def file_input(label, *types, description=None, **options):
    """ファイルを1つ添付する欄。typesは"image"など"""
    return discord.ui.Label(text=label, description=description, component=FileInput(*types, **options))


def split_inputs(label, options, *, is_required=True, count=4):
    """選択肢が25個を超えるときは、選ぶ欄を分けて並べる。countは欄の数の上限"""
    parts = [options[start:start + SELECT_LIMIT] for start in range(0, len(options), SELECT_LIMIT)][:count]
    return [
        pick_input(
            label if len(parts) == 1 else f"{label}({number}/{len(parts)})", discord.ui.Select,
            options=part, required=is_required and len(parts) == 1)
        for number, part in enumerate(parts, 1)]


def input_value(label):
    """入力画面の欄の値。選ぶ欄はリストになる"""
    item = label.component
    is_single = isinstance(item, (discord.ui.TextInput, discord.ui.RadioGroup, ColorPicker))
    return item.value if is_single else item.values


def keep_input(label):
    """入力画面を開き直したときに、送られた値が残るようにする"""
    item = label.component
    if isinstance(item, discord.ui.TextInput):
        item.default = item.value
    elif isinstance(item, discord.ui.Select):
        for option in item.options:
            option.default = option.value in item.values
    elif isinstance(item, (discord.ui.UserSelect, discord.ui.RoleSelect, discord.ui.ChannelSelect)):
        item.default_values = item.values


class Form(InputModal):
    """送るとsubmit(interaction, 名前=入力した値)を呼ぶ入力画面。選ぶ欄の値はリストになる"""

    def __init__(self, title, submit, /, **inputs):
        super().__init__(title=title)
        self.submit = submit
        self.inputs = inputs
        for label in inputs.values():
            self.add_item(label)

    async def on_submit(self, interaction):
        await self.submit(interaction, **{name: input_value(label) for name, label in self.inputs.items()})


async def ask_again(interaction, text, reopen):
    """入力に不備があることを伝え、やり直せるようにする。reopenは、書いた内容を残した入力画面を開く関数"""
    view = OwnerLayout(interaction.user)
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(text), row(button("書き直す", reopen, Style.primary)), accent_colour=ERROR_COLOR))
    view.message = await respond(interaction, view)


class Pager(Screen):
    """「前へ」「次へ」で切り替える表示。renderはページ番号を受け取り、Containerを返す"""

    def __init__(self, owner, count, render, page=0):
        super().__init__(owner)
        self.count = count
        self.render = render
        self.page = page

    async def draw(self):
        container = await discord.utils.maybe_coroutine(self.render, self.page)
        if self.count > 1:
            container.add_item(self.turner())
        return container

    def turner(self):
        return row(
            button("前へ", self._previous), button(f"{self.page + 1}/{self.count}", None, disabled=True),
            button("次へ", self._next))

    async def _turn(self, interaction, step):
        await interaction.response.defer()
        self.page = (self.page + step) % self.count
        await self.refresh(interaction)

    async def _previous(self, interaction):
        await self._turn(interaction, -1)

    async def _next(self, interaction):
        await self._turn(interaction, 1)


async def send_pages(ctx, count, render, first=0, **options):
    return await Pager(ctx.author, count, render, first).open(ctx, **options)


class Confirm(OwnerLayout):
    """2つのボタンで確認する。waitの後のvalueは、押したほうのTrueかFalseか、時間切れのNone"""

    def __init__(self, owner, text, yes, no=None, *, timeout=TIMEOUT):
        super().__init__(owner, timeout=timeout)
        self.text = text
        self.value = None
        buttons = [button(yes, self._accept, Style.primary)]
        if no is not None:
            buttons.append(button(no, self._refuse))
        self.add_item(discord.ui.Container(discord.ui.TextDisplay(text), row(*buttons), accent_colour=COLOR))

    async def _answer(self, interaction, value):
        self.value = value
        self.stop()
        await interaction.response.edit_message(view=note(self.text))

    async def _accept(self, interaction):
        await self._answer(interaction, True)

    async def _refuse(self, interaction):
        await self._answer(interaction, False)


async def ask(send, owner, text, yes, no=None, *, timeout=TIMEOUT, **options):
    """確認のボタンを送って待つ。(答え, 送った投稿)を返す"""
    view = Confirm(owner, text, yes, no, timeout=timeout)
    view.message = await send(view=view, **options)
    await view.wait()
    return view.value, view.message


class Page(NamedTuple):
    """namesは、/comlockなどで止められているときにページを出さない名前"""
    value: str
    label: str
    description: str
    render: Callable[[], Awaitable[discord.ui.Container]]
    names: tuple = ()


class PageMenu(Screen):
    """1枚の画面の下の選択メニューで、ほかのページに切り替える表示。開いた時点でfirstのページを出す"""

    def __init__(self, owner, pages, first=None):
        super().__init__(owner)
        self.pages = {page.value: page for page in pages}
        self.current = first or pages[0].value

    async def open(self, ctx, **options):
        for page in list(self.pages.values()):
            if not await ut.is_open(ctx.bot, ut.with_aliases(*page.names), ctx.author, ctx.guild):
                del self.pages[page.value]
        if not self.pages:
            await ctx.fail(errors.DENIED)
            return None
        if self.current not in self.pages:
            self.current = next(iter(self.pages))
        return await super().open(ctx, **options)

    async def draw(self):
        container = await self.pages[self.current].render()
        container.add_item(discord.ui.TextDisplay("-# 表示を切り替える"))
        container.add_item(row(select(self._choose, None, options=[
            discord.SelectOption(
                label=page.label, value=page.value, description=page.description, default=page.value == self.current)
            for page in self.pages.values()])))
        return container

    async def _choose(self, interaction, values):
        await interaction.response.defer()
        self.current = values[0]
        await self.refresh(interaction)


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


class MenuAction(discord.ui.Item):
    """Moreの中の1つ。押すとcallback(interaction)を呼ぶ"""
    type = SimpleNamespace(value=26)

    def __init__(self, label, callback, *, is_risky=False, disabled=False):
        super().__init__()
        self.label = label
        self.callback = callback
        self.is_risky = is_risky
        self.disabled = disabled
        self.custom_id = os.urandom(16).hex()
        self.menu = None

    @property
    def view(self):
        return self.menu.view

    def is_dispatchable(self):
        return True

    def to_component_dict(self):
        return {
            "type": self.type.value, "custom_id": self.custom_id, "label": self.label, "style": 2 if self.is_risky else 1,
            "disabled": self.disabled}


class More(discord.ui.Item):
    """「…」のボタン。あまり使わない操作をしまう。discord.py 2.7.1に無い部品なので、送る形をここで作る"""
    TYPE = 25

    def __init__(self, *actions):
        super().__init__()
        self.actions = actions
        for action in actions:
            action.menu = self

    @property
    def width(self):
        return 1

    def _is_v2(self):
        return True

    def to_component_dict(self):
        return {"type": self.TYPE, "groups": [{"components": [action.to_component_dict() for action in self.actions]}]}


class ColorPicker(discord.ui.Item):
    """入力画面で色を選ぶ欄。valueは0から0xFFFFFFまでの数。discord.py 2.7.1に無い部品なので、送る形をここで作る"""
    TYPE = 28

    def __init__(self, *, default=None):
        super().__init__()
        self.custom_id = os.urandom(16).hex()
        self.default = default
        self.value = default

    def _handle_submit(self, _interaction, data, _resolved):
        self.value = data.get("value")

    def to_component_dict(self):
        found = {"type": self.TYPE, "custom_id": self.custom_id, "required": True}
        if self.default is not None:
            found["default"] = self.default
        return found


class LargeThumbnail(discord.ui.Thumbnail):
    """幅の狭い端末でも小さくならない画像。discord.py 2.7.1に無い指定なので、送る形をここで作る"""
    SIZE = 1

    def to_component_dict(self):
        return {**super().to_component_dict(), "size": self.SIZE}


class FileInput(discord.ui.FileUpload):
    """選べるファイルの種類を絞れるファイルの欄。typesは"audio"や".pdf"など"""

    def __init__(self, *types, **options):
        super().__init__(**options)
        self.types = types

    def to_component_dict(self):
        return {**super().to_component_dict(), "file_types": list(self.types)}

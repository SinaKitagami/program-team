from collections.abc import Awaitable, Callable
from typing import NamedTuple

import discord

from core import util as ut
from core.errors import REQUEST_ERRORS
from core.ui.forms import Form
from core.ui.layout import Layout
from core.ui.parts import COLOR, ERROR_COLOR, More, Style, button, link_row, row, select
from core.ui.replies import is_paused, note, report, respond, tell

TIMEOUT = 300
SCREEN_TIMEOUT = 840
LOST_CODES = (10008, 10015, 50027)
EXPIRED = "-# 時間が過ぎたため、ボタンやメニューは使えなくなりました。続けるときは、もう一度コマンドを使ってください。"
MAX_ITEMS = 40
ACCESS_CHANGED = "役職か権限が変わったため、この画面は使えません。もう一度コマンドを実行してください。"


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

    def disable(self):
        for item in self.walk_children():
            if hasattr(item, "disabled") and not getattr(item, "url", None):
                item.disabled = True
        if self.children and self.total_children_count < MAX_ITEMS:
            self.children[0].add_item(discord.ui.TextDisplay(EXPIRED))

    async def on_timeout(self):
        self.disable()
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except REQUEST_ERRORS:
                pass

    async def on_error(self, interaction, error, item):
        await report(interaction, error, type(self).__name__)


class OwnerLayout(OwnerOnly, Layout):
    """1枚の画面に付けるボタン"""


class Screen(OwnerLayout):
    """操作のたびに描き直す画面。drawが、その時点の内容のContainerを返す。noticeは一番下に出す。
    入力画面を書いている間に閉じないように、Discordで書き直せる15分の直前まで待つ"""
    notice = None
    _access = None

    def __init__(self, owner, *, timeout=SCREEN_TIMEOUT):
        super().__init__(owner, timeout=timeout)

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
        except REQUEST_ERRORS:
            pass

    async def refresh(self, interaction, notice=None):
        self.notice = notice
        await self._redraw()
        if self.is_finished():
            self.disable()
        await self.replace(interaction, self)

    async def allow(self, interaction, *names):
        """/comlockなどで止められた操作か確かめる。namesは操作の名前"""
        reason = await ut.closed_reason(
            interaction.client, ut.with_aliases(*names), interaction.user, interaction.guild)
        if reason:
            await tell(interaction, reason)
        return reason is None

    async def close(self, interaction, view):
        """操作を終えて、別の内容に置き換える"""
        self.stop()
        await self.replace(interaction, view)

    async def replace(self, interaction, view):
        """messageも新しくする。古いmessageは、送ってから15分たつと書き直せない"""
        options = {"view": view, "allowed_mentions": discord.AllowedMentions.none()}
        pressed = interaction.message
        if pressed and self.message and pressed.id != self.message.id:
            message = await self._replace_from_retry(interaction, options)
        elif interaction.response.is_done():
            message = await interaction.edit_original_response(**options)
        else:
            response = await interaction.response.edit_message(**options)
            message = response.resource or self.message
        self.message = view.message = message

    async def _replace_from_retry(self, interaction, options):
        """元の投稿を書き直せなければ、新しく見せる"""
        try:
            message = await self.message.edit(**options)
        except discord.HTTPException as error:
            if error.code not in LOST_CODES:
                raise
            message = None
        await self._finish_retry(interaction)
        return message or await respond(interaction, options["view"])

    async def _finish_retry(self, interaction):
        """ask_againの投稿から書き直したときは、その投稿も結果に置き換える"""
        view = note(self.notice or "反映しました。")
        if interaction.response.is_done():
            await interaction.edit_original_response(view=view)
        else:
            await interaction.response.edit_message(view=view)


class DeletingScreen(Screen):
    """選んだものを消せる画面。消す前に、同じ画面で確かめる"""
    is_deleting = False

    def delete_buttons(self, label):
        """確認中に、いつものボタンの代わりに出す"""
        return row(button(label, self._delete, Style.danger), button("キャンセル", self._keep))

    async def allow_delete(self, _interaction):
        return True

    async def _ask_delete(self, interaction):
        if await self.allow_delete(interaction):
            self.is_deleting = True
            await self.refresh(interaction)

    async def _keep(self, interaction):
        self.is_deleting = False
        await self.refresh(interaction)

    async def _delete(self, interaction):
        raise NotImplementedError


class PagedScreen(Screen):
    """「前へ」「次へ」でページを切り替える画面。is_loopなら、最後のページの次は最初に戻る"""
    page = 0
    is_loop = False
    _count = 1

    def set_pages(self, count):
        """ページの数を決める。数が減って今のページが無くなったら、最後のページにする"""
        self._count = max(1, count)
        self.page = min(self.page, self._count - 1)

    def turn_buttons(self):
        """1ページだけなら空"""
        if self._count == 1:
            return []
        return [
            button("前へ", self._previous, disabled=not self.is_loop and self.page == 0),
            button(f"{self.page + 1}/{self._count}", None, disabled=True),
            button("次へ", self._next, disabled=not self.is_loop and self.page + 1 == self._count)]

    async def _turn(self, interaction, step):
        await interaction.response.defer()
        self.page = (self.page + step) % self._count
        await self.refresh(interaction)

    async def _previous(self, interaction):
        await self._turn(interaction, -1)

    async def _next(self, interaction):
        await self._turn(interaction, 1)


async def ask_again(interaction, text, reopen, links=()):
    """入力に不備があることを伝え、やり直せるようにする。reopenは、書いた内容を残した入力画面を開く関数"""
    view = OwnerLayout(interaction.user)
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(text), row(button("入力し直す", reopen, Style.primary)),
        *([link_row(*links)] if links else []), accent_colour=ERROR_COLOR))
    view.message = await respond(interaction, view)
    return view.message


class Repeat(Screen):
    """ボタンを押すと、同じ条件で作り直して、同じ投稿の内容を入れ替える画面。
    makeはCardを返す関数、namesは/comlockなどで止められる操作の名前"""

    def __init__(self, owner, label, make, *names):
        super().__init__(owner)
        self.label = label
        self.make = make
        self.names = names

    async def draw(self):
        container = self.make().container()
        container.add_item(row(button(self.label, self._again)))
        return container

    async def _again(self, interaction):
        if await self.allow(interaction, *self.names):
            await self.refresh(interaction)


class Pager(PagedScreen):
    """同じ形のページを切り替える表示。renderはページ番号を受け取り、Containerを返す"""
    is_loop = True

    def __init__(self, owner, count, render, page=0):
        super().__init__(owner)
        self.render = render
        self.page = page
        self.set_pages(count)

    async def draw(self):
        container = await discord.utils.maybe_coroutine(self.render, self.page)
        if buttons := self.turn_buttons():
            container.add_item(row(*buttons))
        return container


async def send_pages(ctx, count, render, first=0, **options):
    return await Pager(ctx.author, count, render, first).open(ctx, **options)


class Confirm(OwnerLayout):
    """2つのボタンで確認する。waitの後のvalueは、押したほうのTrueかFalseか、時間切れのNone"""

    def __init__(self, owner, text, yes, no=None, *, timeout=TIMEOUT, links=()):
        super().__init__(owner, timeout=timeout)
        self.text = text
        self.value = None
        buttons = [button(yes, self._accept, Style.primary)]
        if no is not None:
            buttons.append(button(no, self._refuse))
        self.add_item(discord.ui.Container(
            discord.ui.TextDisplay(text), *([link_row(*links)] if links else []), row(*buttons), accent_colour=COLOR))

    async def _answer(self, interaction, value):
        self.value = value
        self.stop()
        await interaction.response.edit_message(view=note(self.text))

    async def _accept(self, interaction):
        await self._answer(interaction, True)

    async def _refuse(self, interaction):
        await self._answer(interaction, False)


async def ask(send, owner, text, yes, no=None, *, timeout=TIMEOUT, links=(), **options):
    """確認のボタンを送って待つ。(答え, 送った投稿)を返す"""
    view = Confirm(owner, text, yes, no, timeout=timeout, links=links)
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


class PageMenu(PagedScreen):
    """1枚の画面の下の選択メニューで、ほかのページに切り替える表示。開いた時点でfirstのページを出す。
    長い一覧のページは、renderの中でset_pagesを呼ぶと「前へ」「次へ」が付く"""

    def __init__(self, owner, pages, first=None):
        super().__init__(owner)
        self.pages = {page.value: page for page in pages}
        self.current = first or pages[0].value

    async def open(self, ctx, **options):
        for page in list(self.pages.values()):
            reason = await ut.closed_reason(ctx.bot, ut.with_aliases(*page.names), ctx.author, ctx.guild)
            if reason:
                del self.pages[page.value]
        if not self.pages:
            await ctx.fail(reason)
            return None
        if self.current not in self.pages:
            self.current = next(iter(self.pages))
        return await super().open(ctx, **options)

    async def draw(self):
        self._count = 1
        container = await self.pages[self.current].render()
        if buttons := self.turn_buttons():
            container.add_item(row(*buttons))
        container.add_item(discord.ui.TextDisplay("-# 表示を切り替える"))
        container.add_item(row(select(self._choose, None, options=[
            discord.SelectOption(
                label=page.label, value=page.value, description=page.description, default=page.value == self.current)
            for page in self.pages.values()])))
        return container

    async def _choose(self, interaction, values):
        await interaction.response.defer()
        self.current, self.page = values[0], 0
        await self.refresh(interaction)

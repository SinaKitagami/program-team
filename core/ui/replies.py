import asyncio
import contextlib
import functools
from typing import Any

import discord

from core import errors
from core.errors import REQUEST_ERRORS
from core.ui.layout import Layout
from core.ui.parts import COLOR, ERROR_COLOR, More, Style, button, link_row, row

REPLY_SECONDS = 780
TIMEOUT = 300
EXPIRED = "-# 時間が過ぎたため、ボタンやメニューは使えなくなりました。続けるときは、もう一度コマンドを使ってください。"
MAX_ITEMS = 40


def note(text, *rows, color=COLOR):
    """文章だけの短い返事。rowsにボタンの行を付けられる"""
    view = Layout(timeout=None)
    view.add_item(discord.ui.Container(discord.ui.TextDisplay(text), *rows, accent_colour=color))
    return view


def picture_view(filename, color, text=None, *, description):
    """一緒に送る画像ファイルを見せる画面。descriptionは、画像を見られない人に読み上げられる説明"""
    view = Layout(timeout=None)
    parts: list[discord.ui.Item] = [discord.ui.TextDisplay(text)] if text else []
    parts.append(discord.ui.MediaGallery(
        discord.MediaGalleryItem(f"attachment://{filename}", description=description)))
    return view.add_item(discord.ui.Container(*parts, accent_colour=color))


async def wait_for_reply(work):
    """長い処理を、返事を送れる15分の少し前まで待つ。処理と、終わったかどうかを返す"""
    task = asyncio.ensure_future(work)
    done, _ = await asyncio.wait({task}, timeout=REPLY_SECONDS)
    return task, bool(done)


async def tell(interaction, text, *, color=ERROR_COLOR, links=()):
    """操作した人だけに、短い文で伝える。主に、できなかった理由"""
    await respond(interaction, note(text, *([link_row(*links)] if links else []), color=color))


async def respond(interaction, view):
    """操作した人だけに画面を見せる。もう返事をしていれば、続きの投稿にする"""
    options = {"view": view, "ephemeral": True, "allowed_mentions": discord.AllowedMentions.none()}
    if interaction.response.is_done():
        return await interaction.followup.send(wait=True, **options)
    await interaction.response.send_message(**options)
    return await interaction.original_response()


async def report(interaction, error, name):
    """入力画面から実行して失敗したときは、書いた内容を残して開き直せるようにする"""
    reopen = interaction.extras.get("reopen")

    async def send(text, links):
        await (ask_again(interaction, text, reopen, links) if reopen else tell(interaction, text, links=links))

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


class OwnerOnly(Layout):
    """コマンドを実行した人だけが操作できる画面。時間が過ぎると押せなくする"""

    def __init__(self, owner, *, timeout=TIMEOUT):
        super().__init__(timeout=timeout)
        self.owner = owner
        self.message: Any = None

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
        item: Any
        for item in self.walk_children():
            if hasattr(item, "disabled") and not getattr(item, "url", None):
                item.disabled = True
        if self.children and self.total_children_count < MAX_ITEMS:
            first: Any = self.children[0]
            first.add_item(discord.ui.TextDisplay(EXPIRED))

    async def on_timeout(self):
        self.disable()
        if self.message is not None:
            with contextlib.suppress(*REQUEST_ERRORS):
                await self.message.edit(view=self)

    async def on_error(self, interaction, error, item):
        await report(interaction, error, type(self).__name__)


class OwnerLayout(OwnerOnly):
    """1枚の画面に付けるボタン"""


async def ask_again(interaction, text, reopen, links=()):
    """入力に不備があることを伝え、やり直せるようにする。reopenは、書いた内容を残した入力画面を開く関数"""
    view = OwnerLayout(interaction.user)
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(text), row(button("入力し直す", reopen, Style.primary)),
        *([link_row(*links)] if links else []), accent_colour=ERROR_COLOR))
    view.message = await respond(interaction, view)
    return view.message

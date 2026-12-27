import functools
import math
import time
from typing import Any, cast

import discord
from discord import app_commands

from core import ui
from core import util as ut

MAX_NUMBER = 2 ** 53
MAX_WAITS = 1000


class Context:
    """スラッシュコマンドの1回の実行。返事の送り方をまとめる。privateのときは、返事を全部本人だけに見せる"""

    def __init__(self, interaction, *, private=False):
        self.interaction = interaction
        self.private = private
        self.bot = interaction.client
        self.author = interaction.user
        self.guild = interaction.guild
        self.channel = interaction.channel
        self.created_at = time.time()
        self._is_hidden = private

    @property
    def voice_client(self):
        return self.guild.voice_client if self.guild else None

    async def defer(self, *, ephemeral=False):
        """時間のかかる処理の前に呼ぶ。もう返事をしていれば何もしない"""
        if not self.interaction.response.is_done():
            self._is_hidden = ephemeral or self.private
            await self.interaction.response.defer(ephemeral=self._is_hidden, thinking=True)

    async def send(self, content=None, *, ephemeral=False, delete_after=None, **kwargs):
        """送った投稿を返す。文字だけのときは、短い返事の枠に入れる"""
        ephemeral = ephemeral or self.private
        if content is not None:
            kwargs["view"] = ui.note(content)
        if self.interaction.is_expired():
            target = self.author if ephemeral or self._is_hidden else self.channel
            return await target.send(delete_after=delete_after, **kwargs)
        if self.interaction.response.is_done():
            message = await self.interaction.followup.send(ephemeral=ephemeral, wait=True, **kwargs)
        else:
            await self.interaction.response.send_message(ephemeral=ephemeral, **kwargs)
            message = await self.interaction.original_response()
        if delete_after is not None:
            await message.delete(delay=delete_after)
        return message

    async def fail(self, text, links=()):
        """できなかった理由を、実行した人だけに伝える。入力画面から実行したときは、書いた内容を残して開き直せるようにする"""
        reopen = self.interaction.extras.get("reopen")
        if reopen and not self.interaction.is_expired():
            return await ui.ask_again(self.interaction, text, reopen, links)
        rows = [ui.link_row(*links)] if links else []
        return await self.send(view=ui.note(text, *rows, color=ui.ERROR_COLOR), ephemeral=True)

    async def open(self, modal):
        """入力画面を開く"""
        await self.interaction.response.send_modal(modal)

    async def ask(self, title, /, *, read=None, given=None, **inputs):
        """省略された引数を入力画面で聞き、同じコマンドを実行し直す。inputsは引数の名前と欄。

        欄をいくつか並べたリストなら、最初に選ばれたものを使う。readは、欄の値を引数の形に変える関数。
        givenは、聞かずにそのまま使う引数
        """
        if self.interaction.type is discord.InteractionType.modal_submit:
            await self.fail("選ばれていないか、入力されていない欄があります。")
            return
        await self.open(CommandForm(self.interaction.command, title, inputs, read or {}, given or {}))
        self.release()

    def release(self):
        """入力画面を開いただけのときは、待ち時間を数えない。送ったときにstart_cooldownで数える"""
        self.interaction.extras.get("release", lambda: None)()


def cooldown(seconds, key=lambda interaction: (interaction.guild_id, interaction.user.id)):
    """続けて使うのを止める。keyは、待ち時間を分ける単位"""
    waits = {}

    def is_ready(interaction):
        now, unit = time.monotonic(), key(interaction)
        if waits.get(unit, 0) > now:
            raise app_commands.CommandOnCooldown(app_commands.Cooldown(1, seconds), waits[unit] - now)
        if len(waits) >= MAX_WAITS:
            for old in [found for found, until in waits.items() if until <= now]:
                del waits[old]
        waits[unit] = now + seconds
        interaction.extras["release"] = lambda: waits.pop(unit, None)
        return True
    cast(Any, is_ready).is_cooldown = True
    return app_commands.check(is_ready)


def start_cooldown(command, interaction):
    """入力画面を送ったときに、コマンドの待ち時間を数え始める"""
    for check in command.checks:
        if hasattr(check, "is_cooldown"):
            check(interaction)


def _with_context(callback):
    @functools.wraps(callback)
    async def wrapper(cog, interaction, **options):
        interaction.extras["started_at"] = time.monotonic()
        await callback(cog, Context(interaction), **options)
    return wrapper


def command(*, name=None, description="…", runnable=True):
    """Cogのメソッドをスラッシュコマンドにする。メソッドはselfの次にContextを受け取る。

    runnableがFalseのコマンドは、/comlockなどで止められない
    """
    def decorator(callback) -> app_commands.Command:
        made = app_commands.command(
            name=name or callback.__name__, description=description)(_with_context(callback))
        if runnable:
            made.add_check(ut.is_allowed)
        return made
    return decorator


def message_menu(name, callback, *old_names):
    """投稿を右クリックしたときのメニュー。old_namesは、/comlockなどで止められているか確かめる以前の名前"""
    async def is_allowed(interaction):
        return await ut.require_open(interaction, (name, *ut.with_aliases(*old_names)))
    menu = app_commands.ContextMenu(name=name, callback=callback)
    menu.add_check(is_allowed)
    return menu


class Group(app_commands.Group):
    """中のコマンドも、上のcommandと同じ形で作れるグループ"""

    def __init__(self, *, name, description="…", **options):
        super().__init__(name=name, description=description, **options)

    def command(self, **options):
        def decorator(callback) -> app_commands.Command:
            made = command(**options)(callback)
            self.add_command(made)
            return made
        return decorator


class UnreadableError(ValueError):
    """入力された値を読み取れない。メッセージは利用者にそのまま見せる"""


class CommandForm(ui.InputModal):
    """コマンドの引数を聞く入力画面"""

    def __init__(self, command, title, inputs, read, given):
        super().__init__(title=title)
        self.command = command
        self.inputs = {name: labels if isinstance(labels, list) else [labels] for name, labels in inputs.items()}
        self.read = read
        self.given = given
        for labels in self.inputs.values():
            for label in labels:
                self.add_item(label)

    async def interaction_check(self, interaction):
        if not await super().interaction_check(interaction):
            return False
        needed = self.command.default_permissions
        if needed and not needed <= interaction.user.guild_permissions:
            await ui.tell(interaction, ui.ACCESS_CHANGED)
            return False
        reason = await ut.closed_reason(
            interaction.client, tuple(ut.lock_names(self.command)), interaction.user, interaction.guild)
        if reason:
            await ui.tell(interaction, reason)
            return False
        return True

    async def on_submit(self, interaction):
        try:
            options = {name: await self._value(interaction, name) for name in self.inputs}
        except UnreadableError as error:
            await ui.ask_again(interaction, str(error), self._reopen)
            return
        interaction.extras["reopen"] = self._reopen
        start_cooldown(self.command, interaction)
        await self.command.callback(self.command.binding, interaction, **self.given, **options)

    async def _value(self, interaction, name):
        for value in map(ui.input_value, self.inputs[name]):
            if value and name in self.read:
                return await discord.utils.maybe_coroutine(self.read[name], interaction, value)
            if value:
                return value[0] if isinstance(value, list) else value
        return None

    async def _reopen(self, interaction):
        for labels in self.inputs.values():
            for label in labels:
                ui.keep_input(label)
        await interaction.response.send_modal(
            CommandForm(self.command, self.title, self.inputs, self.read, self.given))

    async def on_error(self, interaction, error):
        await ui.report(interaction, error, self.command.qualified_name)


def number(kind):
    """入力画面に書かれた数を読む関数。kindはintかfloat"""
    def read(_interaction, text):
        try:
            value = kind(text)
        except ValueError:
            value = None
        if value is None or not math.isfinite(value) or abs(value) > MAX_NUMBER:
            raise UnreadableError("数字で入力してください。")
        return value
    return read


def guild_only():
    """サーバーの中だけで使えるようにする。グループの中のコマンドは、Discordの側で止められないので実行時にも確かめる"""
    def in_guild(interaction):
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage
        return True

    def decorator(target):
        return app_commands.guild_only(app_commands.check(in_guild)(target))
    return decorator

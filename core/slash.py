import functools
import time

from discord import app_commands

import m10s_util as ut


class Context:
    """スラッシュコマンドの1回の実行。返事の送り方と翻訳をまとめる。privateのときは、返事を全部本人だけに見せる"""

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
        """送った投稿を返す"""
        ephemeral = ephemeral or self.private
        if self.interaction.is_expired():
            target = self.author if ephemeral or self._is_hidden else self.channel
            return await target.send(content, delete_after=delete_after, **kwargs)
        if self.interaction.response.is_done():
            message = await self.interaction.followup.send(content, ephemeral=ephemeral, wait=True, **kwargs)
        else:
            await self.interaction.response.send_message(content, ephemeral=ephemeral, **kwargs)
            message = await self.interaction.original_response()
        if delete_after is not None:
            await message.delete(delay=delete_after)
        return message

    async def open(self, modal):
        """入力画面を開く"""
        await self.interaction.response.send_modal(modal)

    async def _(self, key, *args, **kwargs):
        return await self.l10n(self.author, key, *args, **kwargs)

    async def l10n(self, user, key, *args, **kwargs):
        return await self.bot.translate_handler.get_translation_for(user, key, *args, **kwargs)

    async def say(self, key, *args, **kwargs):
        return await self.send(await self._(key, *args, **kwargs))


def _with_context(callback):
    @functools.wraps(callback)
    async def wrapper(cog, interaction, **options):
        interaction.extras["started_at"] = time.monotonic()
        await callback(cog, Context(interaction), **options)
    return wrapper


def command(*, name=None, description="…", runnable=True):
    """Cogのメソッドをスラッシュコマンドにする。メソッドはselfの次にContextを受け取る。
    runnableがFalseのコマンドは、/comlockなどで止められない"""
    def decorator(callback):
        made = app_commands.command(
            name=name or callback.__name__, description=description)(_with_context(callback))
        if runnable:
            made.add_check(ut.is_allowed)
        return made
    return decorator


class Group(app_commands.Group):
    """中のコマンドも、上のcommandと同じ形で作れるグループ"""

    def __init__(self, *, name, description="…", **options):
        super().__init__(name=name, description=description, **options)

    def command(self, **options):
        def decorator(callback):
            made = command(**options)(callback)
            self.add_command(made)
            return made
        return decorator


def guild_only():
    """サーバーの中だけで使えるようにする。グループの中のコマンドは、Discordの側で止められないので実行時にも確かめる"""
    def in_guild(interaction):
        if interaction.guild is None:
            raise app_commands.NoPrivateMessage
        return True

    def decorator(target):
        return app_commands.guild_only(app_commands.check(in_guild)(target))
    return decorator


class Converted(app_commands.Transformer):
    """文字で受け取り、discord.pyの変換で絵文字やチャンネルにする"""

    def __init__(self, converter):
        self.converter = converter

    async def transform(self, interaction, value):
        return await self.converter().convert(Context(interaction), value)

import contextlib
import math
import socket
from traceback import format_exception
from typing import NamedTuple

import aiohttp
import discord
import pymysql
from discord import app_commands

from core import ids
from core import util as ut
from core.names import PERMISSIONS

MAINTENANCE = "今はメンテナンス中です。しばらくしてから、もう一度お試しください。"
SUPPORT = "サポートサーバーに参加して、「view-思惟奈ちゃんch」役職を付けて質問してください。"
SUPPORT_LINK = ("サポートサーバー", ids.SUPPORT_SERVER)
RETRY = "時間をおいて、もう一度お試しください。"
FORBIDDEN = "思惟奈ちゃんの権限が足りないため、できませんでした。サーバーとチャンネルでの思惟奈ちゃんの権限と、思惟奈ちゃんの役職の位置を確認してください。"
DM_CLOSED = "DMを送れませんでした。DMを受け取らない設定になっている可能性があります。"
GONE = "対象の投稿やチャンネルなどが見つかりませんでした。すでに削除されている可能性があります。"
FULL = "Discordで決められた数の上限に達しているため、できませんでした。使っていないものを減らしてから、もう一度お試しください。"
ARCHIVED = "アーカイブされたスレッドのため、できませんでした。スレッドを開き直してから、もう一度お試しください。"
FILE_TOO_LARGE = "ファイルが大きすぎるため、送れませんでした。"
DISCORD_BUSY = f"Discordが混み合っているか、不具合が起きています。{RETRY}"
NO_REPLY = f"通信がうまくいきませんでした。{RETRY}"
DATABASE = f"今はデータを読み書きできません。{RETRY}"
NOT_CHOSEN = "選んだ人や項目が見つかりませんでした。このサーバーにいる人や、今あるものを選んでください。"
OUTDATED = "コマンドの内容が新しくなりました。Discordを開き直してから、もう一度お試しください。"
MAX_TRACE = 3000
TITLE = "### コマンドを実行できませんでした"
CODES = {
    40005: FILE_TOO_LARGE, 50007: DM_CLOSED, 50083: ARCHIVED}
LIMIT_CODES = range(30001, 31000)
UNANSWERABLE_CODES = (10062, 40060)
CONNECTION_ERRORS = (TimeoutError, aiohttp.ClientError, ConnectionError, socket.gaierror)
REQUEST_ERRORS = (discord.HTTPException, *CONNECTION_ERRORS)
DATABASE_ERRORS = (pymysql.err.OperationalError, pymysql.err.InterfaceError)


class Failure(NamedTuple):
    """利用者に見せる理由。is_reportedなら、運営用のチャンネルにも残す"""

    text: str
    is_reported: bool = False


def cause_of(error):
    """コマンドの仕組みが包んだ例外の、元の例外"""
    return error.original if isinstance(error, app_commands.CommandInvokeError) else error


def _permissions(names: list[str]):
    return "、".join(f"「{PERMISSIONS.get({"view_channel": "read_messages"}.get(name, name), name)}」" for name in names)


def _check_failure(error):
    if isinstance(error, app_commands.CommandOnCooldown):
        return f"続けて使えません。\n約{math.ceil(error.retry_after)}秒後にもう一度お試しください。"
    if isinstance(error, app_commands.MissingPermissions):
        return f"このコマンドの実行には、あなたに次の権限が必要です。\n{_permissions(error.missing_permissions)}"
    if isinstance(error, app_commands.BotMissingPermissions):
        return f"このコマンドの実行には、思惟奈ちゃんに次の権限が必要です。\n{_permissions(error.missing_permissions)}"
    if isinstance(error, app_commands.NoPrivateMessage):
        return "このコマンドは、サーバーでだけ使えます。"
    return str(error) if isinstance(error, ut.ClosedError) else ut.STOPPED


def _discord_failure(error):
    if error.code in CODES:
        return CODES[error.code]
    if error.code in LIMIT_CODES:
        return FULL
    if isinstance(error, discord.Forbidden):
        return FORBIDDEN
    if isinstance(error, discord.NotFound):
        return GONE
    return DISCORD_BUSY if error.status == 429 or error.status >= 500 else None


def explain(error) -> Failure | None:
    """想定できる失敗なら、その理由。それ以外はNone"""
    error = cause_of(error)
    if isinstance(error, app_commands.CheckFailure):
        return Failure(_check_failure(error))
    if isinstance(error, app_commands.TransformerError):
        return Failure(NOT_CHOSEN)
    if isinstance(error, (app_commands.CommandSignatureMismatch, app_commands.CommandNotFound)):
        return Failure(OUTDATED, is_reported=True)
    if isinstance(error, discord.HTTPException):
        text = _discord_failure(error)
        return Failure(text) if text else None
    if isinstance(error, discord.RateLimited):
        return Failure(DISCORD_BUSY)
    if isinstance(error, DATABASE_ERRORS):
        return Failure(DATABASE, is_reported=True)
    if isinstance(error, CONNECTION_ERRORS):
        return Failure(NO_REPLY)
    return None


async def _record(bot, error, command_name, guild, user):
    """運営用のチャンネルに残し、その投稿のIDを返す。送れなければログだけに残し、Noneを返す"""
    trace = "".join(format_exception(error))
    if len(trace) > MAX_TRACE:
        trace = "…" + trace[-MAX_TRACE:]
    try:
        return (await bot.log_error(command_name, trace, user, guild)).id
    except REQUEST_ERRORS:
        bot.logger.exception("コマンド%sのエラーを記録用のチャンネルに送れなかった", command_name, exc_info=error)
        return None


def _unexpected_text(error_id):
    recorded = f"運営に記録を送りました。\n**エラーID:** {error_id}" if error_id else "ログに記録しました。"
    return f"想定していないエラーが発生しました。{recorded}\n**お困りのときは:** {SUPPORT}"


async def report(bot, error, *, command_name, guild, user, send):
    """sendは、文章と、リンクのボタン(links)を受け取って利用者に見せる関数。

    コマンドの失敗を利用者に案内し、想定していないものは運営用のチャンネルに残す
    """
    cause = cause_of(error)
    if isinstance(cause, discord.HTTPException) and cause.code in UNANSWERABLE_CODES:
        bot.logger.warning("コマンド%sは、返事の期限が過ぎたため案内できなかった: %s", command_name, cause)
        return
    failure = explain(error)
    error_id = None
    if failure is None or failure.is_reported:
        error_id = await _record(bot, error, command_name, guild, user)
    elif not isinstance(cause, app_commands.CheckFailure):
        bot.logger.warning("コマンド%sは、想定できる理由で失敗した", command_name, exc_info=cause)
    text = failure.text if failure else _unexpected_text(error_id)
    try:
        await send(f"{TITLE}\n{text}", links=() if failure else (SUPPORT_LINK,))
    except REQUEST_ERRORS as problem:
        bot.logger.warning("コマンド%sの失敗を利用者に案内できなかった: %s", command_name, problem)


async def tell_outdated(ctx, text=None):
    """登録し直す前のコマンドを使った人に案内する"""
    with contextlib.suppress(*REQUEST_ERRORS):
        await ctx.fail(text or f"{TITLE}\n{OUTDATED}")

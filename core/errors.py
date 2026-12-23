from traceback import format_exception

import discord
from discord import app_commands

DENIED = "comlock、メンテナンス、使用制限等、実行時チェックを通過できなかったため、コマンド実行が失敗しました。"
MAINTENANCE = "今はメンテナンス中です。しばらくしてから、もう一度お試しください。"
SUPPORT = ("[サポートサーバー](https://discord.gg/VuutxFDens)に参加して、「view-思惟奈ちゃんch」役職をつけて質問してみましょう！")
MAX_TRACE = 3000
TITLE = "### コマンド実行エラー"


def _expected(error):
    """よくある失敗の案内。それ以外はNoneを返す"""
    if isinstance(error, app_commands.CommandOnCooldown):
        text = (
            "そのコマンドはクールダウン中です。\n"
            f"約{str(error.retry_after)[:4]}秒後にもう一度お試しください。")
    elif isinstance(error, app_commands.MissingPermissions):
        text = f"このコマンドの実行には、あなたに次の権限が必要です。\n```py\n{error.missing_permissions}```"
    elif isinstance(error, app_commands.BotMissingPermissions):
        text = f"このコマンドの実行には、Botに次の権限が必要です。\n```py\n{error.missing_permissions}```"
    elif isinstance(error, app_commands.NoPrivateMessage):
        text = "このコマンドは、サーバーでだけ使えます。"
    elif isinstance(error, app_commands.CheckFailure):
        text = DENIED
    else:
        return None
    return f"{TITLE}\n{text}"


async def report(bot, error, *, command_name, guild, user, send):
    """sendは、文章を受け取って利用者に見せる関数。
    コマンドの失敗を利用者に案内し、想定していないものは運営用のチャンネルに残す"""
    text = _expected(error)
    if text is not None:
        await send(text)
        return

    trace = "".join(format_exception(error))
    if len(trace) > MAX_TRACE:
        trace = "…" + trace[-MAX_TRACE:]
    try:
        error_id = (await bot.log_error(command_name, trace, user, guild)).id
    except discord.HTTPException:
        bot.logger.error("コマンド%sのエラーを記録用のチャンネルに送れなかった", command_name, exc_info=error)
        error_id = "-"
    await send(
        f"{TITLE}\n例外処理されていないエラーが発生しました。\n詳細:```詳細は無効化されています…。```\n"
        f"**error id:** {error_id}\n**サポートが必要ですか？:** {SUPPORT}")

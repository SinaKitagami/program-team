from traceback import format_exception

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut

ERROR_LOG_CHANNEL = 652127085598474242
DENIED = "comlock、メンテナンス、使用制限等、実行時チェックを通過できなかったため、コマンド実行が失敗しました。"
SUPPORT = ("[サポートサーバー](https://discord.gg/VuutxFDens)に参加して、「view-思惟奈ちゃんch」役職をつけて質問してみましょう！")
MAX_TRACE = 3500


async def _expected(error, translate, color):
    """よくある失敗の案内。それ以外はNoneを返す"""
    title = await translate("cmd-error-t")
    if isinstance(error, (commands.CommandOnCooldown, app_commands.CommandOnCooldown)):
        text = await translate("cmd-cooldown-d", str(error.retry_after)[:4])
    elif isinstance(error, commands.NotOwner):
        text = await translate("only-mii-10")
    elif isinstance(error, (commands.MissingRequiredArgument, commands.MissingRequiredAttachment)):
        text = await translate("pls-arg")
    elif isinstance(error, (commands.MissingPermissions, app_commands.MissingPermissions)):
        text = f"このコマンドの実行には、あなたに次の権限が必要です。\n```py\n{error.missing_permissions}```"
    elif isinstance(error, (commands.BotMissingPermissions, app_commands.BotMissingPermissions)):
        text = f"このコマンドの実行には、Botに次の権限が必要です。\n```py\n{error.missing_permissions}```"
    elif isinstance(error, (commands.NoPrivateMessage, app_commands.NoPrivateMessage)):
        text = "このコマンドは、サーバーでだけ使えます。"
    elif isinstance(error, (commands.CheckFailure, app_commands.CheckFailure)):
        text = DENIED
    else:
        return None
    return discord.Embed(title=title, description=text, color=color)


async def _log(bot, command_name, detail, guild, user):
    channel = await bot.find_channel(ERROR_LOG_CHANNEL)
    return await channel.send(embed=ut.getEmbed(
        "エラーログ", f"コマンド:`{command_name}`\n{detail}", bot.ec,
        "サーバー", f"{getattr(guild, 'name', 'DM or GDM実行')}({getattr(guild, 'id', '-')})",
        "実行メンバー", f"{user.name}({user.id})"))


async def report(bot, error, *, command_name, guild, user, translate, send):
    """コマンドの失敗を利用者に案内し、想定していないものは運営用のチャンネルに残す"""
    if isinstance(error, commands.HybridCommandError):
        error = error.original
    embed = await _expected(error, translate, bot.ec)
    if embed is not None:
        try:
            await send(embed=embed)
        except discord.HTTPException:
            await send(f"> {embed.title}\n　{embed.description}")
        if isinstance(error, commands.NotOwner):
            await _log(bot, command_name, f"```{error}```", guild, user)
        return

    trace = "".join(format_exception(error))
    if len(trace) > MAX_TRACE:
        trace = "…" + trace[-MAX_TRACE:]
    try:
        error_id = (await _log(bot, command_name, f"```py\n{trace}```", guild, user)).id
    except discord.HTTPException:
        bot.logger.error("コマンド%sのエラーを記録用のチャンネルに送れなかった", command_name, exc_info=error)
        error_id = "-"
    await send(embed=ut.getEmbed(
        await translate("cmd-error-t"), await translate("cmd-other-d", "詳細は無効化されています…。"), bot.ec,
        "error id", error_id, "サポートが必要ですか？", SUPPORT))

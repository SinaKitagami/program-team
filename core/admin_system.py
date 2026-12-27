"""管理画面の、Botそのものと、グローバルチャットの接続先と、音楽の窓口"""
import asyncio
import platform
import time
from importlib import metadata

import config
import discord
from discord.ext import commands

from core import features
from core.admin_api import ACTOR, RefusedError, body_of, log, name_of, read_id, route, switch_of, wrong
from core.admin_guilds import text_of, try_discord
from core.bot_tools import cog_names, extension, register_metadata
from core.global_chat import hash_password
from core.operations import Role
from metrics import BOT_COMMAND_ERRORS_TOTAL, BOT_COMMANDS_TOTAL

KEPT = "admin_api"
MENU = "operations."
PASSWORD_LIMIT = 100
SYNC_SECONDS = 60
_synced = {"at": float("-inf")}


def _totals(counter):
    """起動してからの回数を、コマンドごとに足す"""
    totals = {}
    for metric in counter.collect():
        for sample in metric.samples:
            if sample.name.endswith("_total"):
                name = sample.labels["command"]
                totals[name] = totals.get(name, 0) + int(sample.value)
    return totals


def _show_commands(bot):
    used, failed = _totals(BOT_COMMANDS_TOTAL), _totals(BOT_COMMAND_ERRORS_TOTAL)
    found = [command for command in bot.tree.walk_commands() if not isinstance(command, discord.app_commands.Group)]
    found += [command for kind in (discord.AppCommandType.user, discord.AppCommandType.message)
              for command in bot.tree.get_commands(type=kind)]
    return [{
        "name": command.qualified_name, "text": getattr(command, "description", "") or "右クリックのメニュー",
        "isMenu": isinstance(command, discord.app_commands.ContextMenu),
        "uses": used.get(command.qualified_name, 0), "errors": failed.get(command.qualified_name, 0),
    } for command in sorted(found, key=lambda command: command.qualified_name)]


def show_system(bot):
    return {
        "shards": [
            {"id": shard_id, "closed": shard.is_closed(), "guilds": sum(guild.shard_id == shard_id for guild in bot.guilds),
             "latency": round(shard.latency * 1000) if shard.latency == shard.latency and shard.latency < 1000 else None}
            for shard_id, shard in sorted(bot.shards.items())],
        "versions": [
            {"name": "Python", "version": platform.python_version()},
            {"name": "discord.py", "version": discord.__version__},
            {"name": "yt-dlp", "version": metadata.version("yt-dlp")}],
        "cogs": [
            {"name": name, "loaded": f"cogs.{name}" in bot.extensions, "kept": name == KEPT,
             "needed": name.startswith(MENU)} for name in cog_names()],
        "commands": _show_commands(bot)}


@route("GET", "/system", Role.OWNER)
async def get_system(bot, _request):
    return show_system(bot)


CHANGES = {"load": "読み込み", "reload": "読み直し", "unload": "取り外し"}


@route("POST", "/system/cog", Role.OWNER)
async def change_cog(bot, request):
    body = await body_of(request)
    name, action = body.get("name"), body.get("action")
    full_name = extension(name) if isinstance(name, str) else None
    if full_name is None or action not in CHANGES or name not in cog_names():
        raise RefusedError(400, error="request")
    if name == KEPT:
        raise wrong(None, "管理画面がつながらなくなるため、admin_apiは変えられません")
    if action == "unload" and name.startswith(MENU):
        raise wrong(None, "運営メニューを使えなくなるため、operationsの下は取り外せません")
    await log(bot, request[ACTOR], f"Cogの{CHANGES[action]}", name)
    try:
        await getattr(bot, f"{action}_extension")(full_name)
    except commands.ExtensionError as error:
        bot.logger.exception("%sを変えられなかった", full_name)
        raise wrong(None, f"{CHANGES[action]}に失敗しました。{type(error).__name__}: {str(error)[:300]}") from error
    return show_system(bot)


@route("POST", "/system/sync", Role.OWNER)
async def sync_commands(bot, request):
    await body_of(request)
    wait = _synced["at"] + SYNC_SECONDS - time.monotonic()
    if wait > 0:
        raise wrong(None, f"続けて登録できません。{wait:.0f}秒後にもう一度試してください")
    _synced["at"] = time.monotonic()
    await log(bot, request[ACTOR], "スラッシュコマンドの再登録", "全部")
    await try_discord(bot.sync_commands())
    return {"count": len(bot.command_ids)}


@route("POST", "/system/cache", Role.OWNER)
async def clear_cache(bot, request):
    await body_of(request)
    await log(bot, request[ACTOR], "設定のキャッシュの削除", "全部")
    bot.settings.forget_all()
    bot.global_chat.forget()
    return {}


@route("POST", "/system/features", Role.OWNER)
async def reload_features(bot, request):
    await body_of(request)
    await log(bot, request[ACTOR], "featuresの再読み込み", "全部")
    bot.features = await features.load(bot.cursor, config.sp_features)
    return {}


@route("POST", "/system/metadata", Role.OWNER)
async def set_metadata(bot, request):
    await body_of(request)
    await log(bot, request[ACTOR], "Linked Rolesの項目の登録", "全部")
    await try_discord(register_metadata(bot))
    return {}


async def show_networks(bot):
    rows = await bot.cursor.fetchall(
        "SELECT l.name, l.pass <> '' AS locked, COUNT(c.id) AS channels FROM gchat_clist l"
        " LEFT JOIN gchat_cinfo c ON c.connected_to = l.name GROUP BY l.name, l.pass ORDER BY channels DESC, l.name")
    return {"networks": [
        {"name": row["name"], "locked": bool(row["locked"]), "channels": row["channels"]} for row in rows]}


@route("GET", "/networks", Role.MODERATOR, Role.OWNER)
async def get_networks(bot, _request):
    return await show_networks(bot)


async def _network_of(bot, request):
    body = await body_of(request)
    name = body.get("name")
    row = await bot.global_chat.network(name) if isinstance(name, str) else None
    if row is None:
        raise RefusedError(409, error="ended")
    return row["name"], body


@route("POST", "/networks/password", Role.OWNER)
async def set_password(bot, request):
    """onがFalseなら、パスワードを外す"""
    name, body = await _network_of(bot, request)
    password = text_of(body, "password", PASSWORD_LIMIT) if switch_of(body) else None
    hashed = await asyncio.to_thread(hash_password, password) if password else None
    await log(bot, request[ACTOR], "接続先のパスワード", f"{name} {'変更' if password else '解除'}")
    await bot.cursor.execute("UPDATE gchat_clist SET pass = %s WHERE name = %s", (hashed, name))
    return await show_networks(bot)


@route("POST", "/networks/delete", Role.OWNER)
async def delete_network(bot, request):
    name, _body = await _network_of(bot, request)
    await log(bot, request[ACTOR], "接続先の削除", name)
    async with bot.cursor.transaction() as cursor:
        await cursor.execute("DELETE FROM gchat_cinfo WHERE connected_to = %s", (name,))
        await cursor.execute("DELETE FROM gchat_clist WHERE name = %s", (name,))
    bot.global_chat.forget()
    return await show_networks(bot)


def show_music(bot):
    return {"players": [{
        "id": str(guild_id), "guild": player.guild.name, "channel": name_of(player.voice and player.voice.channel),
        "listeners": sum(not member.bot for member in player.voice.channel.members) if player.voice else 0,
        "songs": len(player.queue), "source": player.queue[0].source if player.queue else None,
        "paused": player.is_paused} for guild_id, player in list(bot.players.items())]}


@route("GET", "/music", Role.OWNER)
async def get_music(bot, _request):
    return show_music(bot)


@route("POST", "/music/stop", Role.OWNER)
async def stop_music(bot, request):
    """guildが無ければ、全部のサーバーで止める"""
    guild_id = (await body_of(request)).get("guild")
    targets = [read_id(str(guild_id))] if guild_id else list(bot.players)
    players = [bot.players[target] for target in targets if target in bot.players]
    if not players:
        raise RefusedError(409, error="ended")
    await log(bot, request[ACTOR], "音楽の停止", str(guild_id) if guild_id else f"{len(players)}個のサーバー")
    for player in players:
        await player.close()
    return show_music(bot)

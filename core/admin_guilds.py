"""管理画面の、サーバーごとのページの窓口"""
import json
from typing import Any

import discord
from discord import ChannelType

from cogs import auth_wizard as auth
from cogs.levels import MAX_EXP, MAX_LEVEL
from cogs.role_panel import MAX_ROLES, NOT_CHANGED, Panel, panel_text
from core import ids, ui
from core import util as ut
from core.admin_api import (
    ACTOR,
    RefusedError,
    body_of,
    id_of,
    log,
    name_of,
    read_id,
    route,
    switch_of,
    wrong,
)
from core.errors import REQUEST_ERRORS, explain
from core.names import PERMISSIONS
from core.operations import Role
from core.server_settings.activity_roles import ACTIVITY_TYPES
from core.server_settings.base import MESSAGE_LIMIT, TALK_CHANNELS, TEXT_CHANNELS
from core.server_settings.basics import FEATURE_LOCKS, FEATURES
from core.server_settings.custom_commands import KIND_NAMES, MAX_COMMANDS, fill_emojis
from core.server_settings.greetings import CHANNEL, MESSAGE_KINDS, MESSAGE_TARGETS, target_of

LOG_CHANNELS = [ChannelType.text, ChannelType.news]
CHANNEL_KINDS = {
    ChannelType.text: "text", ChannelType.news: "text", ChannelType.voice: "voice", ChannelType.category: "category"}
NAME_LIMIT = 100
GUIDE_LIMIT = 1000
REPLY_LIMIT = 4000
PANEL_TITLE_LIMIT = 200
PANEL_BODY_LIMIT = 1500
MAX_REWARD_LEVEL = 1_000_000
LEVELS_PER_PAGE = 50
NEEDED = ("manage_roles", "manage_channels", "manage_webhooks", "manage_messages", "manage_guild")
FOLLOWS = {"news": ("お知らせ", ids.NEWS), "topics": ("豆知識", ids.TOPICS)}


def guild_of(bot, request):
    guild = bot.get_guild(id_of(request))
    if guild is None:
        raise wrong("id", "思惟奈ちゃんのいないサーバーです")
    return guild


def text_of(body, field, limit, *, is_required=True):
    text = body.get(field)
    text = text.strip() if isinstance(text, str) else ""
    if is_required and not text:
        raise wrong(field, "入力してください")
    if len(text) > limit:
        raise wrong(field, f"{limit}文字以内で入力してください")
    return text


def number_in(body, field, least, most):
    text = str(body.get(field, "")).strip()
    if not (text.removeprefix("-").isascii() and text.removeprefix("-").isdecimal() and len(text) <= 11):
        raise wrong(field, "数字で入力してください")
    if not least <= int(text) <= most:
        raise wrong(field, f"{least}から{most}までの数字で入力してください")
    return int(text)


def _optional_id(body, field):
    value = body.get(field)
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise RefusedError(400, error="request")
    return read_id(value)


def channel_in(guild, body, types, field="channel", *, is_required=False) -> Any:
    channel_id = _optional_id(body, field)
    channel = channel_id and guild.get_channel_or_thread(channel_id)
    if channel_id is None and not is_required:
        return None
    if not channel or channel.type not in types:
        raise wrong(field, "チャンネルを選んでください")
    return channel


def can_give(role):
    """思惟奈ちゃんが付与できる役職か"""
    me = role.guild.me
    return role.is_assignable() and me.guild_permissions.manage_roles


def role_in(guild, body, field="role", *, is_required=False, current=None) -> Any:
    """currentは今の設定。思惟奈ちゃんが付与できない役職でも、変えないのなら通す"""
    role_id = _optional_id(body, field)
    if role_id is None and not is_required:
        return None
    role = role_id and guild.get_role(role_id)
    if not role:
        raise wrong(field, "役職を選んでください")
    if role.id != current and not can_give(role):
        raise wrong(field, "思惟奈ちゃんが付与できない役職です。役職の順番と権限を確かめてください")
    return role


def cog_of(bot, name):
    cog = bot.get_cog(name)
    if cog is None:
        raise wrong(None, f"Cogの{name}が読み込まれていません")
    return cog


async def try_discord(work):
    """Discordに断られたら、理由を画面に返す"""
    try:
        return await work
    except REQUEST_ERRORS as error:
        failure = explain(error)
        raise wrong(None, failure.text if failure else "Discordに断られました") from error


def _shown_id(value):
    return str(value) if value else None


def _show_channels(guild):
    channels = [
        {"id": str(channel.id), "name": channel.name, "kind": CHANNEL_KINDS[channel.type]}
        for group, inside in guild.by_category() for channel in ([group] if group else []) + inside
        if channel.type in CHANNEL_KINDS]
    return channels + [
        {"id": str(thread.id), "name": f"{thread.parent.name if thread.parent else ''} > {thread.name}", "kind": "thread"}
        for thread in guild.threads]


def _show_roles(guild):
    return [
        {"id": str(role.id), "name": role.name, "canGive": can_give(role)}
        for role in reversed(guild.roles) if not role.is_default()]


def _command_options(bot):
    """制限できるコマンドの名前。グループの名前は、中のコマンドを全部止める"""
    found = {}
    for command in bot.tree.walk_commands():
        if (command.root_parent or command).name != "manage" and not isinstance(command, discord.app_commands.ContextMenu):
            found.setdefault(command.name, command.qualified_name)
    return [{"name": name, "label": f"/{path}"} for name, path in sorted(found.items(), key=lambda item: item[1])]


async def _author(bot, author):
    """作った人。以前のデータでは名前が入っているか、無いことがある"""
    return name_of(await bot.find_user(author)) if isinstance(author, int) else author or None


async def _show_commands(bot, saved):
    return [{
        "name": name, "kind": command["mode"], "guide": command.get("guide") or "",
        "reply": None if command["mode"] == "role" else "\n".join(
            text.replace("\n", "\\n") for text in command["rep"]) if command["mode"] == "random" else command["rep"],
        "role": _shown_id(command["rep"]) if command["mode"] == "role" else None,
        "author": await _author(bot, command.get("createdBy")),
    } for name, command in saved.items()]


def _show_message(task):
    return {"text": task.get("content") or "", "sendto": target_of(task), "channel": _shown_id(task.get("channel"))}


async def _show_panels(bot, guild):
    rows = await bot.cursor.fetchall(
        "SELECT id, roles, channel_id, single FROM role_panels WHERE guild_id = %s ORDER BY id DESC", (guild.id,))
    return [{
        "id": str(row["id"]), "channel": _shown_id(row["channel_id"]), "single": bool(row["single"]),
        "roles": [{"emoji": emoji, "role": str(role_id)} for emoji, role_id in json.loads(row["roles"]).items()],
    } for row in rows]


def _show_page(page):
    return {"text": page["text"], "options": [
        {"emoji": emoji, "role": _shown_id(role_id)}
        for emoji, role_id in zip(page["reactions"], page["give_role"], strict=False)]}


async def _show_auth(bot, guild):
    row = await bot.cursor.fetchone("SELECT * FROM welcome_auth WHERE id = %s", (guild.id,))
    return row and {
        "on": bool(row["uses"]), "category": _shown_id(row["category"]), "role": _shown_id(row["give_role"]),
        "viewers": [str(role_id) for role_id in json.loads(row["can_view"])], "next": row["next_reaction"],
        "pages": [_show_page(page) for page in json.loads(row["au_w"])]}


async def _show_waiting(bot, guild):
    """リマインダーとアンケート。書いた人の文章は出さない"""
    places = [*guild.channels, *guild.threads]
    marks = ", ".join(["%s"] * len(places))
    if not places:
        return [], []
    found = [place.id for place in places]
    reminders = await bot.cursor.fetchall(
        f"SELECT id, chid, author_id, time, repeats FROM remaind WHERE chid IN ({marks}) ORDER BY time, id", found)
    polls = await bot.cursor.fetchall(
        "SELECT message_id, channel_id, author_id, closes_at FROM polls"
        f" WHERE channel_id IN ({marks}) ORDER BY message_id DESC", found)
    return [{
        "id": str(row["id"]), "channel": str(row["chid"]), "at": row["time"], "repeats": row["repeats"],
        "authorId": _shown_id(row["author_id"]), "authorName": name_of(bot.get_user(row["author_id"] or 0)),
    } for row in reminders], [{
        "id": str(row["message_id"]), "channel": str(row["channel_id"]), "closesAt": row["closes_at"],
        "authorId": str(row["author_id"]), "authorName": name_of(bot.get_user(row["author_id"])),
    } for row in polls]


async def show_settings(bot, guild):
    row = await bot.settings.ensure_guild(guild.id)
    activity = bot.get_cog("ActivityRoles")
    reminders, polls = await _show_waiting(bot, guild)
    connections = await bot.cursor.fetchall("SELECT id, connected_to FROM gchat_cinfo ORDER BY id")
    return {
        "channels": _show_channels(guild), "roles": _show_roles(guild),
        "emojis": [{"text": str(emoji), "name": emoji.name} for emoji in guild.emojis],
        "missing": [PERMISSIONS[name] for name in NEEDED if not getattr(guild.me.guild_permissions, name)],
        "log": _shown_id(row["sendlog"]), "logVoice": bool(row["log_voice"]),
        "levelChannel": _shown_id(row["levelupsendto"]),
        "switches": [{"name": name, "label": label, "on": name not in row["lockcom"]} for name, label in FEATURES],
        "messages": {when: _show_message(row["jltasks"].get(when) or {}) for when in MESSAGE_KINDS},
        "commands": await _show_commands(bot, row["commands"]),
        "locks": [name for name in dict.fromkeys(row["lockcom"]) if name not in FEATURE_LOCKS],
        "lockOptions": _command_options(bot),
        "hashtags": [str(channel_id) for channel_id in row["hash"]],
        "statusRoles": [
            {"kind": kind, "label": label,
             "role": _shown_id(activity and activity.guild_roles.get(guild.id, {}).get(kind))}
            for kind, label in ACTIVITY_TYPES.items()],
        "rewards": [
            {"level": int(level), "role": str(role_id)}
            for level, role_id in sorted(row["reward"].items(), key=lambda item: int(item[0]))],
        "panels": await _show_panels(bot, guild), "auth": await _show_auth(bot, guild),
        "reminders": reminders, "polls": polls,
        "chats": [
            {"id": str(found["id"]), "network": found["connected_to"]}
            for found in connections if guild.get_channel_or_thread(found["id"])],
        "features": sorted(bot.features_of(guild.id)), "isPlaying": guild.id in bot.players}


@route("GET", "/guilds/{id}/settings", Role.OWNER)
async def get_settings(bot, request):
    return await show_settings(bot, guild_of(bot, request))


def change(path, label):
    """サーバーの設定を変える口。変えた後の、全部の設定を返す"""
    def decorator(handler):
        @route("POST", f"/guilds/{{id}}/{path}", Role.OWNER)
        async def changed(bot, request):
            guild, body = guild_of(bot, request), await body_of(request)
            await bot.settings.ensure_guild(guild.id)
            answer = await handler(bot, guild, body, request[ACTOR])
            detail = f" {answer.pop('target')}" if answer and "target" in answer else ""
            await log(bot, request[ACTOR], f"サーバーの設定({label})", f"{guild.id}{detail}")
            return {**await show_settings(bot, guild), **(answer or {})}
        return handler
    return decorator


@change("log", "サーバーログの送信先")
async def set_log(bot, guild, body, _actor):
    channel = channel_in(guild, body, LOG_CHANNELS)
    await bot.settings.guilds.update(guild.id, sendlog=channel.id if channel else None)


@change("voicelog", "ボイスチャンネルの記録")
async def set_voice_log(bot, guild, body, _actor):
    await bot.settings.guilds.update(guild.id, log_voice=int(switch_of(body)))


@change("levelchannel", "レベルアップ通知の送信先")
async def set_level_channel(bot, guild, body, _actor):
    channel = channel_in(guild, body, TEXT_CHANNELS)
    await bot.settings.guilds.update(guild.id, levelupsendto=channel.id if channel else 0)


@change("switch", "機能の有効化")
async def set_switch(bot, guild, body, _actor):
    name, is_on = body.get("name"), switch_of(body)
    if name not in FEATURE_LOCKS:
        raise RefusedError(400, error="request")
    async with bot.settings.guilds.edit(guild.id, "lockcom") as locks:
        locks[:] = [lock for lock in locks if lock != name] + ([] if is_on else [name])
    return {"target": f"{dict(FEATURES)[name]} {'有効' if is_on else '無効'}"}


@change("message", "参加と退出のメッセージ")
async def set_message(bot, guild, body, _actor):
    when, sendto = body.get("when"), body.get("sendto")
    if when not in MESSAGE_KINDS or sendto not in MESSAGE_TARGETS:
        raise RefusedError(400, error="request")
    made = {"content": text_of(body, "text", MESSAGE_LIMIT, is_required=False) or None, "sendto": sendto}
    if sendto == CHANNEL:
        made.update(sendto="sysch", channel=channel_in(guild, body, TEXT_CHANNELS, is_required=True).id)
    async with bot.settings.guilds.edit(guild.id, "jltasks") as saved:
        saved[when] = made
    return {"target": MESSAGE_KINDS[when]}


def _replies(guild, kind, text):
    emojis = [str(emoji) for emoji in guild.emojis]
    text = ut.plain_mentions(text, guild)
    texts = [line.replace("\\n", "\n") for line in text.splitlines() if line.strip()] if kind == "random" else [text]
    texts = [fill_emojis(line, emojis) for line in texts]
    if any(len(line) > MESSAGE_LIMIT for line in texts):
        raise wrong("reply", f"返信は、1つにつき{MESSAGE_LIMIT}文字までです")
    return texts if kind == "random" else texts[0]


@change("command", "独自コマンド")
async def save_command(bot, guild, body, actor):
    name, kind = text_of(body, "name", NAME_LIMIT), body.get("kind")
    if kind not in KIND_NAMES:
        raise RefusedError(400, error="request")
    guide = text_of(body, "guide", GUIDE_LIMIT)
    saved = (await bot.settings.guilds.get(guild.id))["commands"]
    old = saved.get(name)
    if kind == "role":
        reply = role_in(guild, body, is_required=True, current=old and old["rep"]).id
    else:
        reply = _replies(guild, kind, text_of(body, "reply", REPLY_LIMIT))
    async with bot.settings.guilds.edit(guild.id, "commands") as saved:
        old = saved.get(name)
        if old and body.get("isNew"):
            raise wrong("name", "同じ名前のコマンドがあります")
        if not old and len(saved) >= MAX_COMMANDS:
            raise wrong("name", f"1つのサーバーに{MAX_COMMANDS}件までです")
        saved[name] = {
            "mode": kind, "rep": reply, "guide": guide, "createdBy": old.get("createdBy") if old else actor.id}
    return {"target": name}


@change("command/delete", "独自コマンドの削除")
async def delete_command(bot, guild, body, _actor):
    async with bot.settings.guilds.edit(guild.id, "commands") as saved:
        if saved.pop(body.get("name"), None) is None:
            raise RefusedError(409, error="ended")
    return {"target": body["name"]}


@change("locks", "コマンドの制限")
async def set_locks(bot, guild, body, _actor):
    names = body.get("names")
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise RefusedError(400, error="request")
    known = {option["name"] for option in _command_options(bot)}
    async with bot.settings.guilds.edit(guild.id, "lockcom") as locks:
        if any(name not in known and name not in locks for name in names):
            raise RefusedError(400, error="request")
        locks[:] = [name for name in locks if name in FEATURE_LOCKS] + list(dict.fromkeys(
            name for name in names if name not in FEATURE_LOCKS))
    return {"target": ut.cut("、".join(names), GUIDE_LIMIT) or "なし"}


@change("hashtag", "ハッシュタグ")
async def set_hashtag(bot, guild, body, _actor):
    is_on = switch_of(body)
    channel_id = channel_in(guild, body, TALK_CHANNELS, is_required=True).id if is_on else read_id(str(body.get("channel")))
    async with bot.settings.guilds.edit(guild.id, "hash") as channels:
        channels[:] = [found for found in channels if found != channel_id] + ([channel_id] if is_on else [])


@change("statusrole", "プレイ中などの役職")
async def set_status_role(bot, guild, body, _actor):
    if body.get("kind") not in ACTIVITY_TYPES:
        raise RefusedError(400, error="request")
    role = role_in(guild, body)
    await cog_of(bot, "ActivityRoles").set_role(guild.id, body["kind"], role.id if role else None)
    return {"target": ACTIVITY_TYPES[body["kind"]]}


@change("follow", "お知らせの受け取り")
async def follow(bot, guild, body, _actor):
    if body.get("source") not in FOLLOWS:
        raise RefusedError(400, error="request")
    label, source = FOLLOWS[body["source"]]
    channel = channel_in(guild, body, [ChannelType.text], is_required=True)
    if not channel.permissions_for(guild.me).manage_webhooks:
        raise wrong("channel", "そのチャンネルでの「ウェブフックの管理」の権限が、思惟奈ちゃんに必要です")

    async def start():
        await (await bot.find_channel(source)).follow(destination=channel)
    await try_discord(start())
    return {"target": label}


@change("reward", "レベルごとの役職")
async def set_reward(bot, guild, body, _actor):
    level = number_in(body, "level", 0, MAX_REWARD_LEVEL)
    role = role_in(guild, body)
    async with bot.settings.guilds.edit(guild.id, "reward") as rewards:
        if role:
            rewards[str(level)] = role.id
        elif rewards.pop(str(level), None) is None:
            raise RefusedError(409, error="ended")
    return {"target": f"レベル{level}"}


@change("reward/sync", "レベルの役職をまとめて付与")
async def sync_rewards(bot, guild, _body, _actor):
    added, failed = await cog_of(bot, "Levels").sync_rewards(guild)
    return {"synced": {"people": sum(map(len, added.values())), "failed": sorted(role.name for role in failed)}}


@route("GET", "/guilds/{id}/levels", Role.OWNER)
async def get_levels(bot, request):
    guild = guild_of(bot, request)
    page = request.query.get("page", "0")
    page = int(page) if page.isascii() and page.isdecimal() and len(page) < 7 else 0
    total = await bot.cursor.fetchone("SELECT COUNT(*) AS count FROM levels WHERE guild_id = %s", (guild.id,))
    rows = await bot.cursor.fetchall(
        "SELECT user_id, level, exp, is_level_count_enable FROM levels WHERE guild_id = %s"
        " ORDER BY level DESC, exp DESC, user_id LIMIT %s OFFSET %s", (guild.id, LEVELS_PER_PAGE, page * LEVELS_PER_PAGE))
    return {"total": total["count"], "perPage": LEVELS_PER_PAGE, "levels": [
        {"id": str(row["user_id"]), "name": name_of(guild.get_member(row["user_id"]) or bot.get_user(row["user_id"])),
         "level": row["level"], "exp": row["exp"], "counted": bool(row["is_level_count_enable"])} for row in rows]}


@change("levels", "メンバーのレベル")
async def set_level(bot, guild, body, _actor):
    member = guild.get_member(read_id(str(body.get("user", "")), "user"))
    if member is None:
        raise wrong("user", "このサーバーにいない人です")
    level, exp = number_in(body, "level", 0, MAX_LEVEL), number_in(body, "exp", 0, MAX_EXP)
    if "cu:on_msg" in bot.features_of(member.id):
        raise wrong("user", "投稿に反応しない設定(cu:on_msg)の人のため、変えられません")
    await cog_of(bot, "Levels").set_levels(guild.id, [member], level, exp)
    return {"target": f"{member.id} レベル{level} 経験値{exp}"}


@change("panel/create", "役職パネルの追加")
async def create_panel(bot, guild, body, _actor):
    cog, channel = cog_of(bot, "RolePanel"), channel_in(guild, body, TALK_CHANNELS, is_required=True)
    await try_discord(cog.create(channel))


async def _own_panel(bot, guild, body):
    panel_id = read_id(str(body.get("panel", "")))
    row = await bot.cursor.fetchone(
        "SELECT roles, single FROM role_panels WHERE id = %s AND guild_id = %s", (panel_id, guild.id))
    if row is None:
        raise RefusedError(409, error="ended")
    return panel_id, json.loads(row["roles"])


@route("GET", "/guilds/{id}/panels/{panel}", Role.OWNER)
async def get_panel_text(bot, request):
    """見出しと説明は、Discordの投稿から読む"""
    guild = guild_of(bot, request)
    panel_id, _roles = await _own_panel(bot, guild, {"panel": request.match_info["panel"]})
    message = await cog_of(bot, "RolePanel").find_message(guild, panel_id)
    if message is None:
        raise wrong("panel", "パネルの投稿が削除されているか、思惟奈ちゃんから見えません")
    title, _, text = panel_text(message).removeprefix("### ").partition("\n")
    return {"title": title, "text": text}


def _read_options(bot, guild, options, most, field, current=()):
    """[{emoji, role}]を読む。currentは、今の設定にある役職のID"""
    if not isinstance(options, list) or not all(isinstance(option, dict) for option in options):
        raise RefusedError(400, error="request")
    if len(options) > most:
        raise wrong(field, f"{most}個までです")
    found = {}
    for option in options:
        emoji = ui.find_emoji(bot, str(option.get("emoji") or ""))
        if emoji is None:
            raise wrong(
                field, "使えない絵文字があります。標準の絵文字か、思惟奈ちゃんのいるサーバーの絵文字を入力してください")
        if emoji in found:
            raise wrong(field, "同じ絵文字は2回使えません")
        found[emoji] = option.get("role") or None
        if found[emoji] is not None and int(read_id(str(found[emoji]))) not in current:
            try:
                role_in(guild, {"role": str(found[emoji])})
            except RefusedError as refused:
                raise wrong(field, refused.body["text"]) from None
    return {emoji: int(role_id) if role_id else None for emoji, role_id in found.items()}


@change("panel", "役職パネルの変更")
async def change_panel(bot, guild, body, _actor):
    """今の内容を読んでから書き終えるまで、Discordの画面での編集を待たせる"""
    cog = cog_of(bot, "RolePanel")
    async with cog.editing[read_id(str(body.get("panel", "")))]:
        await _change_panel(bot, guild, body, cog)
    return {"target": body["panel"]}


async def _change_panel(bot, guild, body, cog):
    panel_id, old = await _own_panel(bot, guild, body)
    roles = _read_options(bot, guild, body.get("roles"), MAX_ROLES, "roles", {int(role_id) for role_id in old.values()})
    if None in roles.values():
        raise wrong("roles", "役職を選んでください")
    title = text_of(body, "title", PANEL_TITLE_LIMIT)
    text = text_of(body, "text", PANEL_BODY_LIMIT, is_required=False)
    if not await cog.change(guild, panel_id, Panel(roles, bool(body.get("single"))), f"### {title}\n{text}".strip()):
        raise wrong(None, NOT_CHANGED)


@change("panel/delete", "役職パネルの削除")
async def delete_panel(bot, guild, body, _actor):
    panel_id, _roles = await _own_panel(bot, guild, body)
    if not await cog_of(bot, "RolePanel").delete(guild, panel_id):
        raise wrong(None, "パネルの投稿を削除できませんでした。思惟奈ちゃんの権限を確かめてください")
    return {"target": str(panel_id)}


@change("auth", "認証")
async def save_auth(bot, guild, body, _actor):
    old = await auth.load(bot, guild.id)
    pages = body.get("pages")
    if not isinstance(pages, list) or not all(isinstance(page, dict) for page in pages):
        raise RefusedError(400, error="request")
    if not 1 <= len(pages) <= max(auth.MAX_PAGES, len(old.pages) if old else 0):
        raise wrong("pages", f"ページは1から{auth.MAX_PAGES}までにしてください")
    viewers = body.get("viewers")
    if not isinstance(viewers, list) or len(viewers) > auth.MAX_VIEWERS:
        raise wrong("viewers", f"{auth.MAX_VIEWERS}個までにしてください")
    emoji = ui.find_emoji(bot, text_of(body, "next", NAME_LIMIT))
    if emoji is None:
        raise wrong("next", "その絵文字は使えません")
    current = {role_id for page in old.pages for role_id in page["give_role"] if role_id} if old else set()
    made = []
    for page in pages:
        if same := next((found for found in old.pages if _show_page(found) == page), None) if old else None:
            made.append(same)
            continue
        text = text_of(page, "text", auth.PAGE_LIMIT, is_required=False)
        if not text:
            raise wrong("pages", "ページの本文を入力してください")
        if not ui.fits(text):
            raise wrong("pages", f"本文が{ui.TOO_LONG}")
        options = _read_options(bot, guild, page.get("options"), auth.MAX_OPTIONS, "pages", current)
        made.append({"text": text, "reactions": list(options), "give_role": list(options.values())})
    category = channel_in(guild, body, [ChannelType.category], "category")
    role = role_in(guild, body, is_required=True, current=old and old.role)
    is_on = switch_of(body)
    await auth.save(bot, guild.id, auth.Setting(
        category=category.id if category else None, is_used=is_on, next_emoji=emoji, pages=made, role=role.id,
        viewers=[read_id(str(viewer)) for viewer in viewers if guild.get_role(read_id(str(viewer)))]))
    await bot.cursor.execute("UPDATE welcome_auth SET uses = %s WHERE id = %s", (int(is_on), guild.id))


@change("auth/use", "認証の利用")
async def use_auth(bot, guild, body, _actor):
    is_on = switch_of(body)
    if not await bot.cursor.fetchone("SELECT id FROM welcome_auth WHERE id = %s", (guild.id,)):
        raise RefusedError(409, error="ended")
    await bot.cursor.execute("UPDATE welcome_auth SET uses = %s WHERE id = %s", (int(is_on), guild.id))
    return {"target": "使用する" if is_on else "使用しない"}


def _is_here(guild, channel_id):
    return channel_id is not None and guild.get_channel_or_thread(channel_id) is not None


@change("reminder/delete", "リマインダーの削除")
async def delete_reminder(bot, guild, body, _actor):
    reminder_id = read_id(str(body.get("reminder", "")))
    row = await bot.cursor.fetchone("SELECT chid FROM remaind WHERE id = %s", (reminder_id,))
    if row is None or not _is_here(guild, row["chid"]):
        raise RefusedError(409, error="ended")
    await bot.cursor.execute("DELETE FROM remaind WHERE id = %s", (reminder_id,))
    return {"target": str(reminder_id)}


@change("poll/close", "アンケートの締め切り")
async def close_poll(bot, guild, body, _actor):
    cog, poll_id = cog_of(bot, "Poll"), read_id(str(body.get("poll", "")))
    row = await bot.cursor.fetchone("SELECT channel_id FROM polls WHERE message_id = %s", (poll_id,))
    if row is None or not _is_here(guild, row["channel_id"]):
        raise RefusedError(409, error="ended")
    if not await cog.close_now(poll_id):
        raise RefusedError(409, error="ended")
    return {"target": str(poll_id)}


@change("music/stop", "音楽の停止")
async def stop_music(bot, guild, _body, _actor):
    if guild.id not in bot.players:
        raise RefusedError(409, error="ended")
    await bot.players[guild.id].close()


@route("POST", "/guilds/{id}/leave", Role.OWNER)
async def leave(bot, request):
    guild = guild_of(bot, request)
    if guild.id == ids.TEAM_GUILD:
        raise wrong("id", "運営のサーバーからは退出できません")
    if (await body_of(request)).get("name") != guild.name:
        raise wrong("name", "サーバーの名前が違います")
    await log(bot, request[ACTOR], "サーバーからの退出", f"{guild.id} {guild.name}")
    await try_discord(guild.leave())
    return {}

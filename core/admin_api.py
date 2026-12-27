"""管理画面から呼ばれる窓口。同じサーバーの中のUNIXソケットだけで受ける。

呼ぶ側は、Discordのログインで確かめた人のIDをACTOR_HEADERに入れる。使えるかどうかは、毎回ここで確かめる
"""
import asyncio
import json
import re
import time
from typing import Any

import discord
from aiohttp import web

from core import features, ids, partners
from core import util as ut
from core.card import Card, plain
from core.errors import REQUEST_ERRORS
from core.operations import Role, has_role

ACTOR_HEADER = "X-Sina-Actor"
BOT = web.AppKey("bot", object)
ACTOR = web.RequestKey("actor", discord.Object)
DELETING = web.AppKey("deleting", dict)
ROUTES = []
SHOWN_ROLES = {Role.OWNER: "owner", Role.TEAM: "team", Role.MODERATOR: "moderator"}
STAFF = tuple(SHOWN_ROLES)

LARGEST_ID = 2 ** 63 - 1
ID_LENGTH = 20
MOST_ROWS = 1000
MOST_GUILDS = 100
REASON_LIMIT = 500
PARTNER_LIMIT = 2000
DELETE_INTERVAL = 5
ROLE_NAMES_LIMIT = 1000
FEATURE = re.compile(r"[\w:.-]{1,100}")
ONLY_FROM_DISCORD = {"allow_eval"}
MARKS = {
    "banned": ("gban", "使用禁止", (Role.MODERATOR, Role.OWNER)),
    "tester": ("galpha", "テスト機能", (Role.MODERATOR, Role.OWNER)),
    "star": ("gstar", "スターユーザー", (Role.MODERATOR, Role.OWNER)),
    "moderator": ("gmod", "モデレーター", (Role.OWNER,)),
    "verified": ("sinapartner", "ユーザーの認証", (Role.OWNER,)),
}
PERSON_COLUMNS = ", ".join(["id", "gnick", "gbanhist", *(column for column, _label, _roles in MARKS.values())])


class RefusedError(Exception):
    def __init__(self, status, **body):
        super().__init__(body)
        self.status = status
        self.body = body


def wrong(field, text):
    return RefusedError(422, error="wrong", field=field, text=text)


async def has_any(bot, actor, roles):
    for role in roles:
        if await has_role(bot, actor, role):
            return True
    return False


def route(method, path, *roles):
    """rolesのどれかを持つ人だけが使える口を足す。辞書を返す"""
    def decorator(handler):
        async def guarded(request):
            if roles and not await has_any(request.app[BOT], request[ACTOR], roles):
                raise RefusedError(403, error="role")
            return web.json_response(await handler(request.app[BOT], request))
        ROUTES.append(web.route(method, path, guarded))
        return handler
    return decorator


@web.middleware
async def answer(request, handler):
    try:
        request[ACTOR] = discord.Object(read_id(request.headers.get(ACTOR_HEADER, "")))
        return await handler(request)
    except RefusedError as refused:
        return web.json_response(refused.body, status=refused.status)
    except web.HTTPException as error:
        return web.json_response({"error": "request"}, status=error.status)
    except Exception:
        request.app[BOT].logger.exception("管理画面からの%s %sに失敗した", request.method, request.path)
        return web.json_response({"error": "server"}, status=500)


def read_id(text, field="id"):
    if not (text.isascii() and text.isdecimal() and len(text) <= ID_LENGTH and 0 < int(text) <= LARGEST_ID):
        raise wrong(field, "IDは数字で入力してください")
    return int(text)


def id_of(request):
    return read_id(request.match_info["id"])


async def body_of(request):
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        body = None
    if not isinstance(body, dict):
        raise RefusedError(400, error="request")
    return body


def switch_of(body):
    if type(body.get("on")) is not bool:
        raise RefusedError(400, error="request")
    return body["on"]


def name_of(found):
    return found and (getattr(found, "global_name", None) or found.name)


async def log(bot, actor, label, target):
    """だれが何をしたかを、/manageと同じ場所に残す"""
    bot.logger.info("管理画面の操作:%s 実行者:%s 対象:%s", label, actor.id, target)
    try:
        user = await bot.find_user(actor.id)
        card = Card(f"管理画面:{label}", bot.ec, icon=ut.icon_url(user) if user else None)
        card.stamp()
        card.add_field("実行者", f"{plain(str(user or '(不明)'))}({actor.id})")
        card.add_field("対象", target)
        await card.send(await bot.find_channel(ids.COMMAND_LOG))
    except REQUEST_ERRORS:
        bot.logger.exception("管理画面の操作を実行ログのチャンネルに送れなかった")


@route("GET", "/me")
async def get_me(bot, request):
    actor = request[ACTOR]
    return {"roles": [shown for role, shown in SHOWN_ROLES.items() if await has_role(bot, actor, role)]}


def show_status(bot):
    return {
        "maintenance": bot.maintenance, "guilds": len(bot.guilds), "users": len(bot.users),
        "startedAt": bot.StartTime.isoformat(timespec="seconds"),
        "shards": [{"id": shard_id, "closed": shard.is_closed()} for shard_id, shard in sorted(bot.shards.items())]}


@route("GET", "/status", *STAFF)
async def get_status(bot, _request):
    return show_status(bot)


@route("POST", "/maintenance", Role.OWNER)
async def set_maintenance(bot, request):
    is_on = switch_of(await body_of(request))
    await log(bot, request[ACTOR], "メンテナンスの切り替え", "開始" if is_on else "終了")
    bot.switch_maintenance(is_on)
    return show_status(bot)


def show_person(bot, row, user=None):
    user = user or bot.get_user(row["id"])
    return {
        "id": str(row["id"]), "name": name_of(user), "nick": row["gnick"], "reason": row["gbanhist"],
        **{mark: bool(row[column]) for mark, (column, _label, _roles) in MARKS.items()}}


@route("GET", "/people", Role.MODERATOR, Role.OWNER)
async def get_people(bot, request):
    column, _label, roles = MARKS.get(request.query.get("mark"), (None, None, ()))
    if not await has_any(bot, request[ACTOR], roles):
        raise RefusedError(403, error="role")
    rows = await bot.cursor.fetchall(
        f"SELECT {PERSON_COLUMNS} FROM users WHERE {column} = 1 ORDER BY id LIMIT %s", (MOST_ROWS + 1,))
    return {"people": [show_person(bot, row) for row in rows[:MOST_ROWS]], "more": len(rows) > MOST_ROWS}


async def find_person(bot, user_id):
    user = await bot.find_user(user_id)
    row = await bot.cursor.fetchone(f"SELECT {PERSON_COLUMNS} FROM users WHERE id = %s", (user_id,))
    if user is None and row is None:
        raise wrong("id", "そのIDのユーザーが見つかりません")
    return user, row


async def shown_person(bot, user_id):
    user, row = await find_person(bot, user_id)
    if row is None:
        row = {"id": user_id, "gnick": None, "gbanhist": None, **{column: 0 for column, *_ in MARKS.values()}}
    return {"person": show_person(bot, row, user)}


@route("GET", "/people/{id}", Role.MODERATOR, Role.OWNER)
async def get_person(bot, request):
    return await shown_person(bot, id_of(request))


@route("POST", "/people/{id}/{mark}", Role.MODERATOR, Role.OWNER)
async def set_mark(bot, request):
    user_id, mark = id_of(request), request.match_info["mark"]
    column, label, roles = MARKS.get(mark, (None, None, ()))
    if not await has_any(bot, request[ACTOR], roles):
        raise RefusedError(403, error="role")
    body = await body_of(request)
    is_on = switch_of(body)
    values: dict[str, Any] = {column: int(is_on)}
    if mark == "banned":
        reason = body.get("reason")
        reason = reason.strip() if isinstance(reason, str) else ""
        if is_on and not reason:
            raise wrong("reason", "理由を入力してください")
        if len(reason) > REASON_LIMIT:
            raise wrong("reason", f"{REASON_LIMIT}文字以内で入力してください")
        if "cu:on_msg" in bot.features_of(user_id):
            raise wrong("id", "投稿に反応しない設定(cu:on_msg)の人のため、変えられません")
        values["gbanhist"] = reason or "なし"
    user, row = await find_person(bot, user_id)
    await log(bot, request[ACTOR], label, f"{user_id} {'設定' if is_on else '解除'}")
    if row is None:
        await bot.settings.create_user(user)
    await bot.settings.users.update(user_id, **values)
    return await shown_person(bot, user_id)


async def verified_guilds(bot):
    return {row["id"] for row in await bot.cursor.fetchall("SELECT id FROM guilds WHERE verified <> 0")}


def show_guild(guild, verified):
    return {
        "id": str(guild.id), "name": guild.name, "members": guild.member_count or 0, "verified": guild.id in verified,
        "icon": guild.icon.replace(size=128, static_format="png").url if guild.icon else None}


@route("GET", "/guilds", Role.TEAM, Role.OWNER)
async def get_guilds(bot, request):
    word, verified = request.query.get("q", "").strip().casefold(), await verified_guilds(bot)
    found = [
        guild for guild in bot.guilds
        if (word in (guild.name or "").casefold() or word == str(guild.id))
        and (guild.id in verified or "verified" not in request.query)]
    found.sort(key=lambda guild: guild.member_count or 0, reverse=True)
    return {"guilds": [show_guild(guild, verified) for guild in found[:MOST_GUILDS]], "total": len(found)}


async def shown_guild(bot, guild_id):
    guild = bot.get_guild(guild_id)
    if guild is None:
        raise wrong("id", "思惟奈ちゃんのいないサーバーです")
    bots = sum(member.bot for member in guild.members)
    return {"guild": {
        **show_guild(guild, await verified_guilds(bot)),
        "bots": bots, "ownerId": str(guild.owner_id), "ownerName": name_of(guild.owner),
        "createdAt": guild.created_at.isoformat(timespec="seconds"), "textChannels": len(guild.text_channels),
        "voiceChannels": len(guild.voice_channels), "emojis": len(guild.emojis), "boostLevel": guild.premium_tier,
        "roles": len(guild.roles), "roleNames": ut.cut("、".join(role.name for role in guild.roles), ROLE_NAMES_LIMIT),
        "systemChannel": name_of(guild.system_channel), "afkChannel": name_of(guild.afk_channel)}}


@route("GET", "/guilds/{id}", Role.TEAM, Role.OWNER)
async def get_guild(bot, request):
    return await shown_guild(bot, id_of(request))


@route("POST", "/guilds/{id}/verified", Role.OWNER)
async def verify_guild(bot, request):
    guild_id, is_on = id_of(request), switch_of(await body_of(request))
    if bot.get_guild(guild_id) is None:
        raise wrong("id", "思惟奈ちゃんのいないサーバーです")
    await log(bot, request[ACTOR], "サーバーの認証", f"{guild_id} {'設定' if is_on else '解除'}")
    await bot.settings.create_guild(guild_id)
    await bot.settings.guilds.update(guild_id, verified=int(is_on))
    return await shown_guild(bot, guild_id)


@route("GET", "/channels", Role.MODERATOR, Role.OWNER)
async def get_channels(bot, _request):
    channels = []
    for row in await bot.cursor.fetchall("SELECT id, connected_to FROM gchat_cinfo ORDER BY connected_to, id"):
        channel = bot.get_channel(row["id"])
        channels.append({
            "id": str(row["id"]), "network": row["connected_to"], "name": name_of(channel),
            "guild": channel and channel.guild.name, "guildId": channel and str(channel.guild.id),
            "managed": bool(channel and channel.guild.id == ids.TEAM_GUILD)})
    return {"channels": channels}


@route("POST", "/channels/{id}/disconnect", Role.MODERATOR, Role.OWNER)
async def disconnect(bot, request):
    channel_id = id_of(request)
    if not await bot.cursor.fetchone("SELECT id FROM gchat_cinfo WHERE id = %s", (channel_id,)):
        raise RefusedError(409, error="ended")
    await log(bot, request[ACTOR], "チャンネルの強制切断", str(channel_id))
    await bot.global_chat.disconnect(channel_id)
    return await get_channels(bot, request)


async def find_post(bot, request):
    post = await bot.global_chat.find_post(id_of(request))
    if post is None:
        raise wrong("id", "その投稿の記録が見つかりません")
    return post


@route("GET", "/posts/{id}", Role.MODERATOR, Role.OWNER)
async def get_post(bot, request):
    post = await find_post(bot, request)
    author, guild = await bot.find_user(post["author_id"]), bot.get_guild(post["guild_id"])
    seen = await bot.global_chat.read(post)
    return {"post": {
        "id": str(post["id"]), "at": discord.utils.snowflake_time(post["id"]).isoformat(timespec="seconds"),
        "authorId": str(post["author_id"]), "authorName": name_of(author), "guild": name_of(guild),
        "copies": len(json.loads(post["allids"])), "text": seen and seen.text, "files": seen.files if seen else 0}}


@route("POST", "/posts/{id}/delete", Role.MODERATOR, Role.OWNER)
async def delete_post(bot, request):
    """続けて消すときは、Webhookの制限に掛からないように間を空ける"""
    post, deleting = await find_post(bot, request), request.app[DELETING]
    async with deleting["lock"]:
        await asyncio.sleep(max(0, deleting["free_at"] - time.monotonic()))
        await log(bot, request[ACTOR], "投稿の削除", str(post["id"]))
        try:
            await bot.global_chat.delete(post)
        finally:
            deleting["free_at"] = time.monotonic() + DELETE_INTERVAL
    return {}


def show_features(bot):
    return {"features": [
        {"id": str(target_id), "name": name_of(bot.get_user(target_id) or bot.get_guild(target_id)),
         "isGuild": bot.get_guild(target_id) is not None, "features": sorted(found)}
        for target_id, found in sorted(bot.features.items()) if found]}


@route("GET", "/features", Role.OWNER)
async def get_features(bot, _request):
    return show_features(bot)


@route("POST", "/features/{id}", Role.OWNER)
async def set_feature(bot, request):
    target_id, body = id_of(request), await body_of(request)
    is_on, feature = switch_of(body), body.get("feature")
    if not isinstance(feature, str) or not FEATURE.fullmatch(feature):
        raise wrong("feature", "英数字と「_」「-」「.」「:」だけの、100文字以内で入力してください")
    if feature in ONLY_FROM_DISCORD:
        raise wrong("feature", f"{feature}は、Discordの/manageからだけ変えられます")
    await log(bot, request[ACTOR], "features", f"{target_id} {feature} {'追加' if is_on else '削除'}")
    await features.change(bot, target_id, feature, is_on)
    return show_features(bot)


async def show_partners(bot):
    return {"partners": [
        {"id": str(user_id), "name": name_of(await bot.find_user(user_id)), "text": text}
        for user_id, text in list(bot.partners.items())]}


@route("GET", "/partners", Role.OWNER)
async def get_partners(bot, _request):
    return await show_partners(bot)


@route("POST", "/partners/{id}", Role.OWNER)
async def set_partner(bot, request):
    user_id, body = id_of(request), await body_of(request)
    text, is_new = body.get("text"), user_id not in bot.partners
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        raise wrong("text", "紹介を入力してください")
    if len(text) > PARTNER_LIMIT:
        raise wrong("text", f"{PARTNER_LIMIT}文字以内で入力してください")
    if not is_new and body.get("isNew"):
        raise wrong("id", "すでにパートナーです")
    if is_new and await bot.find_user(user_id) is None:
        raise wrong("id", "そのIDのユーザーが見つかりません")
    await log(bot, request[ACTOR], f"パートナーの{'追加' if is_new else '変更'}", str(user_id))
    await partners.save(bot, user_id, text)
    return await show_partners(bot)


@route("POST", "/partners/{id}/delete", Role.OWNER)
async def delete_partner(bot, request):
    user_id = id_of(request)
    await log(bot, request[ACTOR], "パートナーの削除", str(user_id))
    await partners.remove(bot, user_id)
    return await show_partners(bot)


def create_app(bot):
    app = web.Application(middlewares=[answer])
    app[BOT] = bot
    app[DELETING] = {"lock": asyncio.Lock(), "free_at": 0}
    app.add_routes(ROUTES)
    return app

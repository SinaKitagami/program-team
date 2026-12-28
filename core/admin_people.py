"""管理画面の、ユーザーごとのページの窓口"""
import asyncio

import discord

from core import level_card, ui
from core import util as ut
from core.admin_api import (
    ACTOR,
    MARKS,
    PERSON_COLUMNS,
    RefusedError,
    body_of,
    find_person,
    id_of,
    log,
    route,
    show_guild,
    show_person,
    switch_of,
    verified_guilds,
    wrong,
)
from core.admin_guilds import cog_of, number_in, text_of, try_discord
from core.operations import Role
from core.user_settings import NICK_LENGTHS

LEAST_WORD = 2
MOST_FOUND = 50
MOST_GUILDS = 100
DM_LIMIT = 1800
MAX_POINTS = 2 ** 31 - 1
MAX_COLOR = 0xffffff
ONLY_THE_PERSON = "本人の同意が要るので、オンにできるのは本人だけです"
CONTENT_COLUMNS = {"card", "nick", "color", "online", "points", "statusRoles"}


def _search(users, word):
    found = []
    for user in users:
        if word in user.name.casefold() or word in (user.global_name or "").casefold():
            found.append(user)
            if len(found) > MOST_FOUND:
                break
    return found


@route("GET", "/search/people", Role.MODERATOR, Role.OWNER)
async def search_people(bot, request):
    """名前の一部か、IDで探す。思惟奈ちゃんと同じサーバーにいる人のほか、IDなら誰でも見つかる"""
    word = request.query.get("q", "").strip().casefold()
    if word.isascii() and word.isdecimal() and 15 <= len(word) <= 19:
        user, row = await find_person(bot, int(word))
        users = [] if user is None else [user]
        if user is None:
            return {"people": [show_person(bot, row)], "more": False}
    elif len(word) < LEAST_WORD:
        raise wrong("q", f"{LEAST_WORD}文字以上で入力してください")
    else:
        users = await asyncio.to_thread(_search, list(bot.users), word)
    shown = users[:MOST_FOUND]
    rows = {}
    if shown:
        marks = ", ".join(["%s"] * len(shown))
        rows = {row["id"]: row for row in await bot.cursor.fetchall(
            f"SELECT {PERSON_COLUMNS} FROM users WHERE id IN ({marks})", [user.id for user in shown])}
    empty = {"gnick": None, "gbanhist": None, **{column: 0 for column, *_ in MARKS.values()}}
    return {"more": len(users) > MOST_FOUND, "people": [
        show_person(bot, rows.get(user.id) or {"id": user.id, **empty}, user) for user in shown]}


async def show_profile(bot, user_id):
    user, row = await find_person(bot, user_id)
    settings = await bot.settings.users.get(user_id)
    activity, verified = bot.get_cog("ActivityRoles"), await verified_guilds(bot)
    guilds = [guild for guild in bot.guilds if guild.get_member(user_id)]
    levels = {found["guild_id"]: found for found in await bot.cursor.fetchall(
        "SELECT guild_id, level, exp FROM levels WHERE user_id = %s", (user_id,))}
    reminders = await bot.cursor.fetchone("SELECT COUNT(*) AS count FROM remaind WHERE author_id = %s", (user_id,))
    guilds.sort(key=lambda guild: guild.member_count or 0, reverse=True)
    return {
        "name": (user.global_name or user.name) if user else None, "username": user.name if user else None,
        "isBot": bool(user and user.bot),
        "icon": user.display_avatar.replace(size=128, static_format="png").url if user else None,
        "createdAt": discord.utils.snowflake_time(user_id).isoformat(timespec="seconds"),
        "hasSettings": settings is not None,
        "nick": settings["gnick"] if settings and row else None,
        "color": f"#{(settings['gcolor'] or 0) if settings else 0:06x}",
        "agreed": bool(settings and settings["agree_to_gchat_tos"]),
        "card": level_card.known(settings and settings["levcard"]),
        "cards": [{"value": level_card.CARDS[number], "label": label} for number, label in level_card.LABELS.items()],
        "online": bool(settings and settings["online_agreed"]),
        "statusRoles": bool(activity and user_id in activity.optin_users),
        "points": (settings["gpoint"] or 0) if settings else 0,
        "features": sorted(bot.features_of(user_id)), "reminders": reminders["count"], "guildCount": len(guilds),
        "guilds": [{
            **show_guild(guild, verified), "isOwner": guild.owner_id == user_id,
            "level": levels[guild.id]["level"] if guild.id in levels else None,
            "exp": levels[guild.id]["exp"] if guild.id in levels else None} for guild in guilds[:MOST_GUILDS]]}


@route("GET", "/people/{id}/profile", Role.OWNER)
async def get_profile(bot, request):
    return await show_profile(bot, id_of(request))


def _read_nick(body):
    nick = text_of(body, "nick", max(NICK_LENGTHS))
    if len(nick) not in NICK_LENGTHS:
        raise wrong("nick", f"{min(NICK_LENGTHS)}文字以上{max(NICK_LENGTHS)}文字以下で入力してください")
    if ut.INVITE_REGEX.search(nick):
        raise wrong("nick", "招待リンクは使えません")
    return nick


def _read_color(body):
    text = str(body.get("color", "")).removeprefix("#")
    try:
        color = int(text, 16) if len(text) == 6 else -1
    except ValueError:
        color = -1
    if not 0 <= color <= MAX_COLOR:
        raise wrong("color", "「#42bcf4」のような形で入力してください")
    return color


def _read_changes(body):
    """画面から届いた項目だけを、usersの列と値にする"""
    values = {}
    if "nick" in body:
        values["gnick"] = _read_nick(body)
    if "color" in body:
        values["gcolor"] = _read_color(body)
    if "card" in body:
        if body["card"] not in level_card.CARDS.values():
            raise RefusedError(400, error="request")
        values["levcard"] = body["card"]
    if "online" in body:
        values["online_agreed"] = int(switch_of({"on": body["online"]}))
    if "points" in body:
        values["gpoint"] = number_in(body, "points", 0, MAX_POINTS)
    return values


@route("POST", "/people/{id}/profile/change", Role.OWNER)
async def change_profile(bot, request):
    user_id, body = id_of(request), await body_of(request)
    if not body or not body.keys() <= CONTENT_COLUMNS:
        raise RefusedError(400, error="request")
    user, row = await find_person(bot, user_id)
    values = _read_changes(body)
    is_optin = switch_of({"on": body["statusRoles"]}) if "statusRoles" in body else None
    settings = await bot.settings.users.get(user_id)
    if values.get("online_agreed") and not (settings and settings["online_agreed"]):
        raise wrong("online", ONLY_THE_PERSON)
    if is_optin and user_id not in cog_of(bot, "ActivityRoles").optin_users:
        raise wrong("statusRoles", ONLY_THE_PERSON)
    if row is None:
        await bot.settings.create_user(user)
    if values:
        await bot.settings.users.update(user_id, **values)
    if is_optin is not None:
        await cog_of(bot, "ActivityRoles").set_optin(user_id, is_optin)
    await log(bot, request[ACTOR], "ユーザーの設定", f"{user_id} {'、'.join(sorted(body))}")
    return await show_profile(bot, user_id)


@route("POST", "/people/{id}/dm/send", Role.OWNER)
async def send_dm(bot, request):
    user_id, text = id_of(request), text_of(await body_of(request), "text", DM_LIMIT)
    user = await bot.find_user(user_id)
    if user is None:
        raise wrong("id", "そのIDのユーザーが見つかりません")
    if user.bot:
        raise wrong("text", "BotにはDMを送れません")
    await try_discord(user.send(view=ui.note(text)))
    await log(bot, request[ACTOR], "DMの送信", str(user_id))
    return {}


@route("POST", "/people/{id}/reminders/delete", Role.OWNER)
async def delete_reminders(bot, request):
    user_id = id_of(request)
    await body_of(request)
    await bot.cursor.execute("DELETE FROM remaind WHERE author_id = %s", (user_id,))
    await log(bot, request[ACTOR], "リマインダーの削除", f"{user_id}の全部")
    return await show_profile(bot, user_id)



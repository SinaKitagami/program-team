import datetime
import json
import re

import discord
from discord import app_commands

from core import ids

INVITE_REGEX = re.compile(r'(?:https?://)?discord(?:\.gg|(?:app)?\.com/+invite)/+([a-zA-Z0-9-]+)', re.IGNORECASE)


def cut(text, limit):
    """上限を超える文字を「…」にまとめる"""
    return text if len(text) <= limit else text[:limit - 1] + "…"


def valid_color(number):
    """Discordで使える範囲の色。範囲の外か、決めていなければ0"""
    return number if number and 0 < number <= 0xFFFFFF else 0


def join_within(parts, limit, rest):
    """上限に収まる分だけつなぎ、残りがあるときはrestを付ける"""
    text = ""
    for part in parts:
        if len(text) + len(part) + len(rest) > limit:
            return text + rest
        text += part
    return text


def choices(names, current):
    """入力中の文字を含む候補。Discordの上限に合わせて25個まで"""
    found = [name for name in names if current.lower() in name.lower() and len(name) <= 100]
    return [app_commands.Choice(name=name, value=name) for name in found[:25]]


def loads(text, default):
    """DBのJSONの列を読む。空やnullのときはdefault"""
    value = json.loads(text) if text else None
    return default if value is None else value


def plain_mentions(text, guild):
    """メンションを、通知の飛ばない名前に置き換える"""
    find = {"@": guild.get_member, "@!": guild.get_member, "@&": guild.get_role, "#": guild.get_channel_or_thread}

    def replace(match):
        found = find[match[1]](int(match[2]))
        return f"{match[1][0]}{getattr(found, 'display_name', None) or found.name}" if found else match[0]
    return discord.utils.escape_mentions(re.sub(r"<(@[!&]?|#)(\d+)>", replace, text))


def can_give(member, role):
    """Discordの画面と同じ条件で、その役職をほかの人に付けられるか"""
    return member.id == member.guild.owner_id or (
        member.guild_permissions.manage_roles and role < member.top_role)


CANNOT_GIVE = "あなたより上か同じ位置の役職は指定できません。(「ロールの管理」の権限も必要です。)"


def unassignable(roles):
    """思惟奈ちゃんが今は付与できない役職があるときの注意。無ければ空"""
    allowed = {role: role.is_assignable() and role.guild.me.guild_permissions.manage_roles for role in roles}
    names = "、".join(role.mention for role, is_given in allowed.items() if not is_given)
    return names and (
        f"⚠️ {names}は、今の思惟奈ちゃんでは付与できません。サーバー設定の「ロール」で、思惟奈ちゃんの役職をその役職より上に移し、"
        "「ロールの管理」の権限を付けてください。(ほかのBotやブーストの役職は、付与できません。)")


JST = datetime.timezone(datetime.timedelta(hours=9), "JST")


def date_text(moment):
    """日本時間の「2026年01月02日 03時04分05秒」"""
    t = moment.astimezone(JST)
    return f"{t:%Y}年{t:%m}月{t:%d}日 {t:%H}時{t:%M}分{t:%S}秒"


HIDDEN_CHANNEL = "___hidden___"
HIDDEN_LABEL = "(Botには見えないチャンネル)"


def is_hidden(channel):
    """Botが見られないチャンネルか。Discordは、名前を伏せて届ける"""
    return channel.name == HIDDEN_CHANNEL


def channel_name(channel):
    return HIDDEN_LABEL if is_hidden(channel) else channel.name


def create_emoji_str(name, id, is_animate=False):
    return f'<{"a" if is_animate else ""}:{name}:{id}>'


def icon_url(user):
    return user.display_avatar.replace(static_format="png").url


# 以前の呼び出しで使えた別名。別名で登録された/comlockの制限と、設置済みのボタンを読み替えるために残す
OLD_ALIASES = {
    "online_status": ("isonline", "オンライン状況", "次の人のオンライン状況を教えて"),
    "userlang": ("言語設定", "言語を次の言語に変えて"),
    "servercmd": ("サーバーコマンド", "次の条件でサーバーコマンドを開く"),
    "set_action_msg": ("setsysmsg",),
    "quote": ("reply", "r", "返信", "引用"),
    "fortune": ("おみくじ", "今日のおみくじをひく"),
    "poll": ("q", "アンケート", "次のアンケートを開いて"),
    "toggle_level_count": ("switchlevelup", "switchLevelup"),
    "authsetting": ("Auth", "Authsettings"),
    "edit_color": ("グローバルチャットの色を変える",),
    "edit_nick": ("グローバルチャットのニックネームを変える",),
    "botinfo": ("ステータス", "あなたの情報を教えて"),
    "delmsgs": ("メッセージ一括削除", "次の件数分、メッセージを消して"),
    "bottle-mail": ("b-mail", "bm"),
    "rolepanel": ("paneledit",),
    "janken": ("jyanken",),
    "dice": ("random_number", "randomint", "randint", "乱数", "次の条件で乱数を作って"),
    "reminder": ("remainder",),
    "spoiler": ("mark_as_spoiler_each_char",),
    "random_group": ("create_random_group",),
    "mee6_levels": ("levels",),
    "level_manage": ("level_reward", "level_edit"),
    "panel": ("panel_update", "pupdate", "playingmusic", "np", "move_panel"),
    "playlist": ("playlist_manager",),
    "stop": ("leave",),
    "panel_update": ("pupdate",),
    "queue": ("plist", "view_q"),
    "playingmusic": ("np",),
    "loop_q": ("loop", "repeat"),
    "play": ("p",),
    "volume": ("chvol", "vol"),
    "join": ("invc",),
    "credit": ("クレジット", "クレジットを見せて"),
    "role": ("役職情報", "次の役職について教えて"),
    "user": ("ui", "anyuserinfo"),
    "server": ("si",),
    "create_role_emoji": ("cemojiorole",),
    "playing_roles": ("prole",),
    "youtube": ("次の言葉でyoutube調べて",),
    "wikipedia": ("jwp", "次の言葉でwikipedia調べて"),
    "news": ("ニュース", "ニュースを見せて"),
    "device_status": ("allonline",),
}


# ほかのコマンドにまとめたり、名前を変えたりしたもの。/helpの対応表と、以前のパネルのボタンの案内に使う
MOVED = {
    **dict.fromkeys(("ping", "credit", "team_sina-chan", "partners", "support_server"), "botinfo"),
    **dict.fromkeys(("online_status", "device_status"), "information user"),
    **dict.fromkeys((
        "settings guildlang", "settings sendlogto", "settings set_action_msg", "settings servercmd",
        "settings levelupsendto", "settings toggle_features", "comlock", "hashtag", "playing_roles", "rnotify",
        "rtopic"), "settings server"),
    **dict.fromkeys((
        "settings userlang", "onlinenotif settings", "activity_role_setting", "features", "sync_metadata",
        "level card_edit", "level toggle_level_count", "global_chat edit_color", "global_chat edit_nick"),
        "settings me"),
    **dict.fromkeys(("rolepanel create", "rolepanel add", "rolepanel remove", "rolepanel delete"), "rolepanel"),
    **dict.fromkeys(("level_reward set", "level_reward sync", "level_edit user", "level_edit role"), "level_manage"),
    **dict.fromkeys((
        "music playingmusic", "music panel_update", "music move_panel", "music pause", "music loop_q",
        "music shuffle"), "music panel"),
    "music join": "music play",
    "music remove": "music queue",
    "music playlist_manager": "music playlist",
    **dict.fromkeys((
        "global_chat connect", "global_chat dconnect", "global_chat gchinfo", "global_chat guide"), "global_chat"),
    "jyanken": "game janken",
    "random_number": "game dice",
    "levels": "mee6_levels",
    **dict.fromkeys(("remainder set", "remainder list", "remainder delete"), "reminder"),
    "mark_as_spoiler_each_char": "spoiler",
    "create_random_group": "random_group",
    "quote": "引用する",
    "global_chat check_post": "メッセージの情報",
    "message info": "メッセージの情報",
    "spread spoiler": "スポイラーを外す",
}


def lock_names(command):
    """comlockで照合する名前。以前の別名と、親のグループの名前も含む"""
    while command is not None:
        yield command.name
        yield from OLD_ALIASES.get(command.name, ())
        command = getattr(command, "parent", None)


def with_aliases(*names):
    """名前と、その以前の別名"""
    return tuple(found for name in names for found in (name, *OLD_ALIASES.get(name, ())))


LOCKED = "この操作は、サーバーの管理者が「コマンドの制限」で止めています。使いたいときは、管理者に相談してください。"
STOPPED = "この操作は、今は使えません。運営が一時的に止めているか、利用を制限しています。"


class ClosedError(app_commands.CheckFailure):
    """comlockかfeaturesで止められている。メッセージは利用者にそのまま見せる"""


async def closed_reason(bot, names, user, guild):
    """その名前の操作が、comlockかfeaturesで止められている理由。止められていなければNone"""
    if guild and not user.guild_permissions.administrator and user.id != ids.CREATOR:
        row = await bot.settings.guilds.get(guild.id)
        if row and not set(row["lockcom"]).isdisjoint(names):
            return LOCKED
    if not set(names).isdisjoint(bot.features_of(0)) and user.id not in bot.team_sina:
        return STOPPED
    targets = [user.id, guild.id] if guild else [user.id]
    is_stopped = any({*names, "cu:cmd"} & set(bot.features_of(target)) for target in targets)
    return STOPPED if is_stopped else None


async def is_open(bot, names, user, guild):
    return await closed_reason(bot, names, user, guild) is None


async def require_open(interaction, names):
    """コマンドに付ける確認。止められていれば、理由を持つClosedErrorを出す"""
    reason = await closed_reason(interaction.client, names, interaction.user, interaction.guild)
    if reason:
        raise ClosedError(reason)
    return True


async def is_allowed(interaction):
    """スラッシュコマンドに付ける確認"""
    return await require_open(interaction, tuple(lock_names(interaction.command)))

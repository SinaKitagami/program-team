import datetime
import json
import re

import discord
from discord import app_commands


def ondevicon(mem):
    tmp = ""
    if not str(mem.desktop_status) == "offline":
        tmp = tmp+"💻"
    if not str(mem.mobile_status) == "offline":
        tmp = tmp+"📱"
    if not str(mem.web_status) == "offline":
        tmp = tmp+"🌐"
    return tmp


def getEmbed(ti, desc, color=int("0x61edff", 16), *optiontext):
    e = discord.Embed(title=ti, description=desc, color=color)
    nmb = -2
    while len(optiontext) >= nmb:
        try:
            nmb = nmb + 2
            e.add_field(name=optiontext[nmb], value=optiontext[nmb+1])
        except IndexError:
            # 失敗しても処理を継続するため、例外は意図的に無視する
            pass
    return e


CREATOR_ID = 404243934210949120


def cut(text, limit):
    """上限を超える文字を「…」にまとめる"""
    return text if len(text) <= limit else text[:limit - 1] + "…"


def add_field(embed, name, value, *, inline=True):
    """Discordの上限に収めて欄を足す"""
    embed.add_field(name=name, value=cut(str(value), 1024) or "(なし)", inline=inline)


def join_within(parts, limit, rest):
    """上限に収まる分だけつなぎ、残りがあるときはrestを付ける"""
    text = ""
    for part in parts:
        if len(text) + len(part) + len(rest) > limit:
            return text + rest
        text += part
    return text


async def permission_names(ctx, permissions):
    """持っている権限の名前"""
    return [await ctx._(f"p-{name}") for name, allowed in permissions if allowed]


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


async def opendm(u):
    dc = u.dm_channel
    if dc is None:
        await u.create_dm()
        dc = u.dm_channel
    return dc


async def wait_message_return(ctx, stext, sto, tout=60):
    await sto.send(stext)
    return await ctx.bot.wait_for('message', check=lambda m: m.author == ctx.author and m.channel == sto, timeout=tout)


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


async def is_open(bot, names, user, guild):
    """その名前の操作が、comlockとfeaturesで止められていないか"""
    if guild and not user.guild_permissions.administrator and user.id != CREATOR_ID:
        row = await bot.settings.guilds.get(guild.id)
        if row and not set(row["lockcom"]).isdisjoint(names):
            return False
    if not set(names).isdisjoint(bot.features_of(0)) and user.id not in bot.team_sina:
        return False
    targets = [user.id, guild.id] if guild else [user.id]
    return not any({*names, "cu:cmd"} & set(bot.features_of(target)) for target in targets)


async def is_runnable(bot, command, user, guild):
    """comlockとfeaturesで止められていないか"""
    return await is_open(bot, tuple(lock_names(command)), user, guild)


async def is_allowed(interaction):
    """スラッシュコマンドと右クリックメニューに付ける確認"""
    return await is_runnable(interaction.client, interaction.command, interaction.user, interaction.guild)


class m10s_badges:

    def __init__(self, flags):

        self.raw_flags = flags
        flags = format(flags, "b")

        flags = flags.zfill(24)[::-1]
        self.staff = flags[0] == "1"
        self.partner = flags[1] == "1"
        self.hypesquad_events = flags[2] == "1"
        self.bug_hunter_1 = flags[3] == "1"
        self.hypesquad_h_bravery = flags[6] == "1"
        self.hypesquad_h_brilliance = flags[7] == "1"
        self.hypesquad_h_balance = flags[8] == "1"
        self.ealry_supporter = flags[9] == "1"
        self.team_user = flags[10] == "1"
        self.system = flags[12] == "1"
        self.bug_hunter_2 = flags[14] == "1"
        self.verified_bot = flags[16] == "1"
        self.early_verified_bot_developer = flags[17] == "1"
        self.discord_certified_moderator = flags[18] == "1"
        self.http_interaction_bot = flags[19] == "1"
        self.active_developer = flags[22] == "1"
        self.supports_commands = flags[23] == "1"

        self.dict_flags = {
            "Discord Staff": self.staff,
            "Partnered Server Owner": self.partner,
            "Hypesquad Events": self.hypesquad_events,
            "Bug Hunter Level 1": self.bug_hunter_1,
            "House Bravery": self.hypesquad_h_bravery,
            "House Brilliance": self.hypesquad_h_brilliance,
            "House Balance": self.hypesquad_h_balance,
            "Early Supporter": self.ealry_supporter,
            "Team User": self.team_user,
            "System": self.system,
            "Bug Hunter Level 2": self.bug_hunter_2,
            "Verified Bot": self.verified_bot,
            "Early Verified Bot Developer": self.early_verified_bot_developer,
            "Discord Certified Moderator":self.discord_certified_moderator,
            "Http Interaction Bot":self.http_interaction_bot,
            "Active Developer":self.active_developer,
            "Supports commands":self.supports_commands
        }

        self.n = 0

    def __eq__(self, arg):
        if isinstance(arg,m10s_badges):
            return self.raw_flags == arg.raw_flags
        else:
            return False

    def __str__(self):
        return ",".join(self.get_list)

    def __ne__(self, o: object):
        return not self.__eq__(o)

    def __hash__(self):
        return self.raw_flags

    def get_dict(self):
        return self.dict_flags

    def get_list(self):
        return [bn for bn, bl in self.dict_flags.items() if bl]


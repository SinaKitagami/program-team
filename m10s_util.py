import datetime
import json
import re

import discord
from discord import app_commands
from discord.ext import commands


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


def create_emoji_str(name, id, is_animate=False):
    return f'<{"a" if is_animate else ""}:{name}:{id}>'


def icon_url(user):
    return user.display_avatar.replace(static_format="png").url


async def delete_call(ctx):
    """prefixで呼び出した投稿を消す。消せなくてもコマンドは続ける"""
    if ctx.interaction is None:
        try:
            await ctx.message.delete()
        except discord.HTTPException:
            pass


def is_team_sina():
    """チーム☆思惟奈ちゃんのメンバーだけが使える運営用のコマンドにする"""
    return commands.check(lambda ctx: ctx.author.id in ctx.bot.team_sina)


def lock_names(command):
    """comlockで照合する名前。別名と、親のグループの名前も含む"""
    while command is not None:
        yield command.name
        yield from getattr(command, "aliases", ())
        command = command.parent if not isinstance(command, app_commands.ContextMenu) else None


async def is_runnable(bot, command, user, guild):
    """comlockとfeaturesで止められていないか"""
    if guild and not user.guild_permissions.administrator and user.id != CREATOR_ID:
        row = await bot.settings.guilds.get(guild.id)
        if row and not set(row["lockcom"]).isdisjoint(lock_names(command)):
            return False
    if command.name in bot.features_of(0) and user.id not in bot.team_sina:
        return False
    targets = [user.id, guild.id] if guild else [user.id]
    return not any({command.name, "cu:cmd"} & set(bot.features_of(target)) for target in targets)


def runnable_check():
    async def predicate(ctx):
        return await is_runnable(ctx.bot, ctx.command, ctx.author, ctx.guild)
    return commands.check(predicate)


def runnable_check_for_appcmd():
    async def predicate(interaction: discord.Interaction):
        return await is_runnable(interaction.client, interaction.command, interaction.user, interaction.guild)
    return app_commands.check(predicate)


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


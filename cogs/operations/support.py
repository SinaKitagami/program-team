from typing import Any, cast

import config
import discord
from discord import app_commands

from core import errors, features, partners, ui
from core import util as ut
from core.card import Card, plain
from core.info_pages import BOOST_PERKS
from core.operations import Field, Role, forget, has_settings, number, operation, optional, switch, target_id

PEOPLE = "ユーザー"
GUILDS = "サーバー"
PARTNERS = "パートナー"
FEATURES = "feature"
ANSWER_SECONDS = 300
DM_LIMIT = 1800
PARTNER_LIMIT = 2000
ROLES_LIMIT = 1500
USER = target_id("user_id", "ユーザーのID")
OWNED_BY = target_id("target", "ユーザーかサーバーのID")
FEATURE = Field("feature", "featureの名前", str.strip, limit=100, logged=True)


@operation(
    "userv", "ユーザーの認証", USER, switch("verified", "認証済みにする"), category=PEOPLE, role=Role.OWNER)
async def verify_user(ctx, user_id, verified):
    if not await has_settings(ctx, user_id):
        return
    await ctx.bot.settings.users.update(user_id, sinapartner=int(verified))
    await ctx.send(f"ユーザー{'を認証済みにしました' if verified else 'の認証を外しました'}。")


@operation(
    "guildv", "サーバーの認証", target_id("guild_id", "サーバーのID"), switch("verified", "認証済みにする"),
    category=GUILDS, role=Role.OWNER)
async def verify_guild(ctx, guild_id, verified):
    guild = ctx.bot.get_guild(guild_id)
    if guild is None:
        await ctx.fail("思惟奈ちゃんのいないサーバーです。IDを確認してください。")
        return
    await ctx.bot.settings.ensure_guild(guild_id)
    await ctx.bot.settings.guilds.update(guild_id, verified=verified)
    await ctx.send(f"サーバー`{guild}`{'を認証済みにしました' if verified else 'の認証を外しました'}。")


@operation(
    "send_dm", "DMの送信", USER, Field("content", "内容", long=True, limit=DM_LIMIT), category=PEOPLE,
    role=Role.OWNER)
async def send_dm(ctx, user_id, content):
    try:
        user = await ctx.bot.fetch_user(user_id)
    except discord.NotFound:
        await ctx.fail("そのIDのユーザーは見つかりませんでした。")
        return
    answer, question = await ui.ask(
        ctx.send, ctx.author, f"`{user}`に、次の内容を送信しますか？\n>>> {content}", "送信する", "キャンセル",
        timeout=ANSWER_SECONDS)
    if answer is None:
        await question.edit(view=ui.note("時間切れです。もう一度操作してください。", color=ui.ERROR_COLOR))
    elif answer:
        try:
            await user.send(view=ui.note(content))
        except discord.Forbidden:
            await ctx.fail(f"送信に失敗しました。{errors.DM_CLOSED}")
        else:
            await ctx.send("送信しました。")
    else:
        await ctx.fail("キャンセルしました。")


@operation(
    "dguild", "サーバーの情報", Field(
        "guild_id", "サーバーのID", optional(number), required=False, description="省略すると、このサーバー", logged=True),
    category=GUILDS, role=Role.TEAM)
async def show_guild(ctx, guild_id):
    guild = ctx.guild if guild_id is None else ctx.bot.get_guild(guild_id)
    if guild is None:
        await ctx.fail("思惟奈ちゃんのいないサーバーです。IDを確認してください。")
        return
    card = Card(guild.name, ctx.bot.ec, icon=guild.icon.replace(static_format="png").url if guild.icon else None)
    for name, value in _guild_fields(guild):
        card.add_field(name, value)
    card.add_fold(f"役職({len(guild.roles) - 1}個)", ut.join_within(
        (f"{plain(role.name)}\n" for role in guild.roles[:0:-1]), ROLES_LIMIT, "など"))
    card.add_fold("ブーストの追加要素", BOOST_PERKS[guild.premium_tier])
    card.footer = f"ID:{guild.id}"
    await card.send(ctx)


def _guild_fields(guild):
    bots = sum(member.bot for member in guild.members)
    fields = [
        ("所有者", f"{plain(guild.owner.name)}({guild.owner_id})" if guild.owner else guild.owner_id),
        ("作成日", guild.created_at),
        ("メンバー", f"{len(guild.members)}人(うちBot{bots}人)"),
        ("チャンネル", f"テキスト{len(guild.text_channels)}・ボイス{len(guild.voice_channels)}"),
        ("絵文字", f"{len(guild.emojis)}個"),
        ("ブースト", f"レベル{guild.premium_tier}({guild.premium_subscription_count}回)"),
    ]
    if guild.system_channel:
        flags = guild.system_channel_flags
        fields += [
            ("システムチャンネル", plain(guild.system_channel.name)),
            ("メンバー参加時のメッセージ送信", flags.join_notifications),
            ("サーバーブースト時のメッセージ送信", flags.premium_subscriptions),
        ]
    if guild.afk_channel:
        fields += [
            ("AFKチャンネル", plain(guild.afk_channel.name)),
            ("AFKタイムアウト", f"{guild.afk_timeout // 60}分"),
        ]
    return fields


@operation("checkoffline", "オンライン隠しの人数", category=GUILDS, role=Role.TEAM)
async def count_hidden(ctx):
    if ctx.guild is None:
        raise app_commands.NoPrivateMessage
    permissions = ctx.author.guild_permissions
    missing = [name for name in ("manage_guild", "create_instant_invite") if not getattr(permissions, name)]
    if missing:
        raise app_commands.MissingPermissions(missing)
    channel = cast(Any, ctx.channel.parent if isinstance(ctx.channel, discord.Thread) else ctx.channel)
    created = await channel.create_invite(max_uses=1, max_age=0, reason="temporary invite")
    try:
        invite = await ctx.bot.fetch_invite(created.code)
    finally:
        await created.delete()
    online = [
        member for member in ctx.guild.members
        if member.status is not discord.Status.offline and await ctx.bot.can_use_online(member)]
    await ctx.send(f"オンライン隠し:{invite.approximate_presence_count - len(online)}人")


@operation("features_view", "featuresの表示", OWNED_BY, category=FEATURES, role=Role.OWNER)
async def show_features(ctx, target):
    card = Card(f"{target}のfeatures", ctx.bot.ec)
    card.description = "\n".join(f"- `{name}`" for name in ctx.bot.features_of(target)) or "(なし)"
    await card.send(ctx)


@operation("features_add", "featureの追加", OWNED_BY, FEATURE, category=FEATURES, role=Role.OWNER)
async def add_feature(ctx, target, feature):
    await features.change(ctx.bot, target, feature, True)
    await show_features(ctx, target)


@operation("features_del", "featureの削除", OWNED_BY, FEATURE, category=FEATURES, role=Role.OWNER)
async def remove_feature(ctx, target, feature):
    await features.change(ctx.bot, target, feature, False)
    await show_features(ctx, target)


@operation("features_reload", "featuresの再読み込み", category=FEATURES, role=Role.OWNER)
async def reload_features(ctx):
    ctx.bot.features = await features.load(ctx.bot.cursor, config.sp_features)
    await ctx.send("DBから読み直しました。")


@operation(
    "partner_set", "パートナーの追加と変更", USER, Field("text", "紹介", long=True, limit=PARTNER_LIMIT),
    category=PARTNERS, role=Role.OWNER)
async def set_partner(ctx, user_id, text):
    user = await ctx.bot.find_user(user_id)
    if user is None:
        await ctx.fail("そのIDのユーザーは見つかりませんでした。")
        return
    is_new = user_id not in ctx.bot.partners
    await partners.save(ctx.bot, user_id, text.strip())
    await ctx.send(f"{plain(str(user))}{'をパートナーに追加しました。' if is_new else 'の紹介を変更しました。'}")


@operation(
    "partner_del", "パートナーの削除", USER, category=PARTNERS, role=Role.OWNER, is_risky=True)
async def remove_partner(ctx, user_id):
    is_removed = await partners.remove(ctx.bot, user_id)
    if is_removed:
        await ctx.send("パートナーから削除しました。")
    else:
        await ctx.fail("そのIDのユーザーは、パートナーではありません。")


async def setup(_bot):
    """読み込むだけで、上の操作が/manageに並ぶ"""


async def teardown(_bot):
    forget(__name__)

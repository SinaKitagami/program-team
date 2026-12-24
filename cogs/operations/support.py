import importlib

import discord
from discord import app_commands

import config
import m10s_util as ut
from core import ui
from core.card import Card
from core.operations import Field, Role, forget, number, operation, optional, switch, target_id

CATEGORY = "ユーザーとサーバー"
ANSWER_SECONDS = 30
DM_LIMIT = 1800
USER = target_id("user_id", "ユーザーのID")
OWNED_BY = target_id("target", "ユーザーかサーバーのID")
BOOST_PERKS = {
    0: "なし",
    1: (
        "絵文字スロットが100になりました。\n"
        "15個のカスタムスタンプを登録できます。\n"
        "128Kbpsまでのボイスチャンネルを作成できます。\n"
        "アニメーションするサーバーアイコンが使えます。\n"
        "招待の背景を変更できます。\n"
        "今までよりも高品質にボイスチャンネルで配信ができます。"),
    2: (
        "絵文字スロットが150になりました。\n"
        "30個のカスタムスタンプを登録できます。\n"
        "256Kbpsまでのボイスチャンネルを作成できます。\n"
        "アニメーションするサーバーアイコンが使えます。\n"
        "招待の背景を変更できます。\n"
        "サーバーのバナーを設定できます。\n"
        "50MBまでのファイルアップロードが行えます。\n"
        "1080p、60fpsでGo Liveできます。\n"
        "プライベートスレッドが作成できます。\n"
        "ロールアイコンの設定ができます。"),
    3: (
        "絵文字スロットが250になりました。\n"
        "60個のカスタムスタンプを登録できます。\n"
        "384Kbpsまでのボイスチャンネルを作成できます。\n"
        "アニメーションするサーバーアイコンが使えます。\n"
        "招待の背景を変更できます。\n"
        "サーバーのバナーを設定できます。さらに、アニメーションするバナーも設定できます。\n"
        "100MBまでのファイルアップロードが行えます。\n"
        "1080p、60fpsでGo Liveできます。\n"
        "カスタム招待URLを設定することができます。\n"
        "プライベートスレッドが作成できます。\n"
        "ロールアイコンの設定ができます。"),
}
FEATURE = Field("feature", "featureの名前", logged=True)


@operation(
    "userv", "ユーザーの認証", USER, switch("verified", "認証済みにする"), category=CATEGORY, role=Role.OWNER)
async def verify_user(ctx, user_id, verified):
    await ctx.bot.settings.users.update(user_id, sinapartner=int(verified))
    await ctx.send(f"該当ユーザーの認証状態を{verified}にしました。")


@operation(
    "guildv", "サーバーの認証", target_id("guild_id", "サーバーのID"), switch("verified", "認証済みにする"),
    category=CATEGORY, role=Role.OWNER)
async def verify_guild(ctx, guild_id, verified):
    await ctx.bot.settings.guilds.update(guild_id, verified=verified)
    await ctx.send(f"サーバー`{await ctx.bot.fetch_guild(guild_id)}`の認証状態を{verified}にしました。")


@operation(
    "send_dm", "DMの送信", USER, Field("content", "内容", long=True, limit=DM_LIMIT), category=CATEGORY,
    role=Role.OWNER)
async def send_dm(ctx, user_id, content):
    try:
        user = await ctx.bot.fetch_user(user_id)
    except discord.NotFound:
        await ctx.send("該当ユーザーが見つかりませんでした。")
        return
    except discord.HTTPException:
        await ctx.send("ユーザーの取得に失敗しました。")
        return
    answer, question = await ui.ask(
        ctx.send, ctx.author, f"`{user}`に```\n{content}```と送信してもよろしいですか？", "送信する", "キャンセル",
        timeout=ANSWER_SECONDS)
    if answer is None:
        await question.edit(view=ui.note("時間切れです。もう一度操作してください。", color=ui.ERROR_COLOR))
    elif answer:
        try:
            await user.send(view=ui.note(content))
        except discord.HTTPException:
            await ctx.send("送信に失敗しました。")
        else:
            await ctx.send("送信しました。")
    else:
        await ctx.send("キャンセルしました。")


@operation(
    "dguild", "サーバーの情報", Field(
        "guild_id", "サーバーのID", optional(number), required=False, description="省略すると、このサーバー", logged=True),
    category=CATEGORY, role=Role.TEAM)
async def show_guild(ctx, guild_id):
    guild = ctx.guild if guild_id is None else ctx.bot.get_guild(guild_id)
    if guild is None:
        await ctx.send("そのサーバーに思惟奈ちゃんがいるかどうか確認してください。")
        return
    card = Card(guild.name, ctx.bot.ec, icon=guild.icon.replace(static_format="png").url if guild.icon else None)
    for name, value in _guild_fields(guild):
        card.add_field(name, value)
    await card.send(ctx)


def _guild_fields(guild):
    tier = guild.premium_tier
    bots = sum(member.bot for member in guild.members)
    fields = [
        ("役職数", len(guild.roles)),
        ("サーバー絵文字の数", len(guild.emojis)),
        ("メンバー数", f"{len(guild.members)}(bot:{bots}/user:{len(guild.members) - bots})"),
        ("チャンネル",
         f"テキストチャンネル:{len(guild.text_channels)}\n"
         f"ボイスチャンネル:{len(guild.voice_channels)}"),
        ("サーバーID", guild.id),
        ("サーバー所有者", guild.owner.name if guild.owner else guild.owner_id),
        ("サーバー作成時刻", ut.date_text(guild.created_at)),
    ]
    roles = ",".join(role.name for role in guild.roles)
    if len(roles) <= 1000:
        fields.append(("役職", roles))
    fields += [
        ("Nitro Server Boost", f"レベル:{tier}"),
        ("Boostによるこのサーバーの追加内容", BOOST_PERKS[tier]),
    ]
    if guild.system_channel:
        flags = guild.system_channel_flags
        fields += [
            ("システムチャンネル", guild.system_channel),
            ("メンバー参加時のメッセージ送信", flags.join_notifications),
            ("サーバーブースト時のメッセージ送信", flags.premium_subscriptions),
        ]
    if guild.afk_channel:
        fields += [
            ("afkチャンネル", guild.afk_channel.name),
            ("afkタイムアウト", guild.afk_timeout / 60),
        ]
    return fields


@operation("checkoffline", "オンライン隠しの人数", category=CATEGORY, role=Role.TEAM)
async def count_hidden(ctx):
    permissions = ctx.author.guild_permissions
    missing = [name for name in ("manage_guild", "create_instant_invite") if not getattr(permissions, name)]
    if missing:
        raise app_commands.MissingPermissions(missing)
    created = await ctx.channel.create_invite(max_uses=1, max_age=0, reason="temporary invite")
    try:
        invite = await ctx.bot.fetch_invite(created.code)
    finally:
        await created.delete()
    online = [
        member for member in ctx.guild.members
        if member.status is not discord.Status.offline and await ctx.bot.can_use_online(member)]
    await ctx.send(f"オンライン隠し: {invite.approximate_presence_count - len(online)}人")


@operation("features_view", "featuresの表示", OWNED_BY, category=CATEGORY, role=Role.OWNER)
async def show_features(ctx, target):
    await ctx.send(f"```py\n{ctx.bot.features_of(target)}```")


@operation("features_add", "featureの追加", OWNED_BY, FEATURE, category=CATEGORY, role=Role.OWNER)
async def add_feature(ctx, target, feature):
    ctx.bot.features.setdefault(target, []).append(feature)
    await show_features(ctx, target)


@operation("features_del", "featureの削除", OWNED_BY, FEATURE, category=CATEGORY, role=Role.OWNER)
async def remove_feature(ctx, target, feature):
    if feature in ctx.bot.features_of(target):
        ctx.bot.features[target].remove(feature)
    await show_features(ctx, target)


@operation("features_reload", "featuresの再読み込み", category=CATEGORY, role=Role.OWNER)
async def reload_features(ctx):
    importlib.reload(config)
    ctx.bot.features = config.sp_features
    await ctx.send("config.pyから読み込み直しました。")


async def setup(_bot):
    """読み込むだけで、上の操作が/manageに並ぶ"""


async def teardown(_bot):
    forget(__name__)

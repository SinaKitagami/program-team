from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash
from core.card import Card, plain
from core.info_pages import ServerPages, UserCard, can_view, code_list

MEMBERS_LIMIT = 1024
BOT_SCOPES = ("bot", "applications.commands")


def channel_kind(channel):
    if isinstance(channel, discord.TextChannel):
        if channel == channel.guild.rules_channel:
            return "ルールチャンネル"
        return "ニュースチャンネル" if channel.is_news() else "テキストチャンネル"
    kinds = {
        discord.ForumChannel: "フォーラムチャンネル", discord.VoiceChannel: "ボイスチャンネル",
        discord.StageChannel: "ステージチャンネル", discord.CategoryChannel: "カテゴリー"}
    return kinds.get(type(channel), "不明")


def text_channel_fields(channel):
    yield "トピック", channel.topic
    if channel.category:
        yield "カテゴリー", channel.category.name
        yield "カテゴリーと権限を同期", channel.permissions_synced
    yield "年齢制限", channel.nsfw
    yield "スレッド", f"{len(channel.threads)}個"
    if channel.slowmode_delay:
        yield "低速モード", f"{channel.slowmode_delay}秒"


def voice_channel_fields(channel):
    if channel.category:
        yield "カテゴリー", channel.category.name
        yield "カテゴリーと権限を同期", channel.permissions_synced
    if isinstance(channel, discord.StageChannel):
        yield "トピック", channel.topic
    yield "ビットレート", f"{channel.bitrate // 1000}kbps"
    if channel.user_limit:
        yield "人数の上限", f"{channel.user_limit}人"
    yield "地域", channel.rtc_region or "自動"
    yield "年齢制限", channel.nsfw
    yield "予定されているイベント", f"{len(channel.scheduled_events)}個"


def category_fields(category, viewer):
    yield "年齢制限", category.nsfw
    for name, channels in (
            ("テキストチャンネル", category.text_channels), ("ボイスチャンネル", category.voice_channels),
            ("ステージチャンネル", category.stage_channels)):
        yield name, f"{sum(can_view(viewer, channel) for channel in channels)}個"


def channel_fields(channel, viewer):
    if isinstance(channel, (discord.TextChannel, discord.ForumChannel)):
        return text_channel_fields(channel)
    if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
        return voice_channel_fields(channel)
    if isinstance(channel, discord.CategoryChannel):
        return category_fields(channel, viewer)
    return ()


class info_check(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    info_group = slash.Group(name="information")

    @info_group.command(name="user", description="ユーザーに関する情報を表示します。")
    @app_commands.describe(target="表示するメンバー", uid="表示する外部ユーザーのID")
    async def _info_of_user(self, ctx, target: Optional[discord.Member], uid: Optional[str]):
        await ctx.defer()
        if target is None and uid is None:
            target = ctx.author
        try:
            profile = await self.bot.fetch_user(target.id if target else int(uid))
        except (ValueError, discord.HTTPException):
            await ctx.send("> 存在しないIDの指定です。")
            return
        await UserCard(ctx, target or profile, profile).send()

    @info_group.command(name="server", description="サーバーについての情報を表示します。")
    @slash.guild_only()
    async def ginfo(self, ctx):
        await ServerPages(ctx).send()

    @info_group.command(name="role", description="特定役職について表示します。")
    @app_commands.describe(role="表示する役職")
    @slash.guild_only()
    async def roleinfo(self, ctx, *, role: discord.Role):
        names = await ut.permission_names(ctx, role.permissions)
        card = Card(role.name, role.colour, icon=role.icon.url if role.icon else None)
        card.description = role.mention
        card.add_field(await ctx._("roleinfo-hoist"), role.hoist)
        card.add_field(await ctx._("roleinfo-mention"), role.mentionable)
        card.add_field(await ctx._("roleinfo-created"), role.created_at)
        card.add_fold(f"{await ctx._('roleinfo-hasmember')}({len(role.members)}人)", ut.join_within(
            (f"{member.mention} " for member in role.members), MEMBERS_LIMIT, "など"))
        card.add_fold(await ctx._("roleinfo-hasper"), code_list(names))
        card.footer = f"ID:{role.id}"
        await card.send(ctx)

    @info_group.command(name="invite", description="招待情報を表示します。")
    @app_commands.describe(invite="表示する招待")
    async def cinvite(self, ctx, invite: str):
        try:
            found = await self.bot.fetch_invite(invite)
        except (ValueError, discord.NotFound):
            await ctx.send("その招待は見つかりませんでした。")
            return
        guild = found.guild
        if guild is None:
            await ctx.send("サーバーの招待ではないため、表示できません。")
            return
        card = Card(guild.name, self.bot.ec, icon=guild.icon.replace(format="png").url if guild.icon else None)
        card.description = guild.description and plain(guild.description)
        if found.inviter:
            card.add_field("招待した人", plain(str(found.inviter)))
        if found.channel:
            card.add_field(await ctx._("cinvite-ch"), f"#{found.channel.name}")
        card.add_field("メンバー", f"{found.approximate_member_count}人(オンライン{found.approximate_presence_count}人)")
        card.add_field("ブースト", f"{guild.premium_subscription_count}回")
        card.add_field("サーバーの作成日", guild.created_at)
        if found.expires_at:
            card.add_field("招待の期限", found.expires_at)
        card.add_fold("有効なDiscordの機能", f"```{ut.cut(','.join(guild.features) or '(なし)', 1000)}```")
        card.images += [
            image.replace(static_format="png").url for image in (guild.splash, guild.banner) if image]
        card.add_link("招待リンクを開く", found.url)
        card.footer = f"サーバーID:{guild.id}"
        await card.send(ctx)

    @info_group.command(name="channel", description="特定チャンネルについて表示する")
    @app_commands.describe(channel="表示するチャンネル")
    @slash.guild_only()
    async def chinfo(self, ctx, channel: app_commands.Transform[discord.abc.GuildChannel, slash.Converted(commands.GuildChannelConverter)]):
        if not can_view(ctx.author, channel):
            await ctx.send("そのチャンネルは見つかりませんでした。")
            return
        card = Card(channel.name, self.bot.ec)
        card.description = channel_kind(channel)
        for name, value in channel_fields(channel, ctx.author):
            card.add_field(name, value)
        card.add_field("作成日", channel.created_at)
        card.add_link("チャンネルを開く", channel.jump_url)
        card.footer = f"ID:{channel.id}"
        await card.send(ctx)

    @info_group.command(name="emoji", description="絵文字に関して表示します。")
    @app_commands.describe(emj="詳細表示する絵文字")
    async def emojiinfo(self, ctx, emj: app_commands.Transform[discord.Emoji, slash.Converted(commands.EmojiConverter)]):
        card = Card(emj.name, self.bot.ec, icon=emj.url)
        card.add_field(await ctx._("einfo-animated"), emj.animated)
        card.add_field(await ctx._("einfo-manageout"), emj.managed)
        if emj.user:
            card.add_field(await ctx._("einfo-adduser"), plain(str(emj.user)))
        card.add_field(await ctx._("einfo-addday"), emj.created_at)
        card.add_link("画像を開く", emj.url)
        card.footer = f"ID:{emj.id}"
        await card.send(ctx)

    @slash.command(description="思惟奈ちゃんや他のBotの招待URLを作成できます。")
    @app_commands.describe(target="招待を作るBot")
    @slash.guild_only()
    async def invite(self, ctx, *, target: Optional[discord.Member]):
        target = target or ctx.guild.me
        if not target.bot:
            await ctx.send("招待リンクを作れるのは、Botだけです。", ephemeral=True)
            return
        permissions = target.guild_permissions
        card = Card(target.display_name, self.bot.ec, icon=ut.icon_url(target))
        card.description = "下のボタンから、このBotをほかのサーバーに招待できます。"
        card.add_fold("招待したときに付く権限", code_list(await ut.permission_names(ctx, permissions)))
        card.add_link("サーバーに招待する", discord.utils.oauth_url(target.id, permissions=permissions, scopes=BOT_SCOPES))
        card.footer = f"ID:{target.id}"
        await card.send(ctx)

    @slash.command(description="このBotでの特権を表示します。")
    async def features(self, ctx):
        card = Card("あなたのfeatures", self.bot.ec)
        card.description = code_list(self.bot.features.get(ctx.author.id, []))
        await card.send(ctx, ephemeral=True)


async def setup(bot):
    await bot.add_cog(info_check(bot))

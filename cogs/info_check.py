from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash
from core.card import Card
from core.info_pages import ServerPages, UserPages, can_view, yes_no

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
    yield "トピック", channel.topic or "(トピックなし)"
    if channel.category:
        yield "所属カテゴリー", f"{channel.category.name}(ID:{channel.category.id})"
        yield "権限同期", yes_no(channel.permissions_synced)
    yield "NSFW指定", yes_no(channel.nsfw)
    yield "チャンネルリンク", channel.jump_url
    yield "スレッド数", f"{len(channel.threads)}個"
    if channel.slowmode_delay:
        yield "スローモードの時間", f"{channel.slowmode_delay}秒"


def voice_channel_fields(channel):
    if channel.category:
        yield "所属するカテゴリ", f"{channel.category.name}({channel.category.id})"
        yield "権限同期", yes_no(channel.permissions_synced)
    if isinstance(channel, discord.StageChannel):
        yield "トピック", channel.topic or "(トピックなし)"
    yield "チャンネルビットレート", f"{channel.bitrate / 1000}Kbps"
    if channel.user_limit:
        yield "ユーザー数制限", f"{channel.user_limit}人"
    yield "ボイスチャンネルの地域", channel.rtc_region or "自動"
    yield "NSFW指定", yes_no(channel.nsfw)
    yield "チャンネルリンク", channel.jump_url
    yield "予定されているイベント数", f"{len(channel.scheduled_events)}個"


def category_fields(category, viewer):
    yield "NSFW指定", yes_no(category.nsfw)
    yield "チャンネルリンク", category.jump_url
    for name, channels in (
            ("テキストチャンネル数", category.text_channels), ("ボイスチャンネル数", category.voice_channels),
            ("ステージチャンネル数", category.stage_channels)):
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
        await UserPages(ctx, target or profile, profile).send()

    @info_group.command(name="server", description="サーバーについての情報を表示します。")
    @slash.guild_only()
    async def ginfo(self, ctx):
        await ServerPages(ctx).send()

    @info_group.command(name="role", description="特定役職について表示します。")
    @app_commands.describe(role="表示する役職")
    @slash.guild_only()
    async def roleinfo(self, ctx, *, role: discord.Role):
        members = "".join(f"{member.mention}," for member in role.members)
        names = await ut.permission_names(ctx, role.permissions)
        card = Card(role.name, role.colour, icon=role.icon.url if role.icon else None)
        card.description = f"id:{role.id}"
        card.add_field(await ctx._("roleinfo-hoist"), role.hoist)
        card.add_field(await ctx._("roleinfo-mention"), role.mentionable)
        card.add_field(await ctx._("roleinfo-created"), ut.date_text(role.created_at))
        card.add_fold(
            await ctx._("roleinfo-hasmember"), "たくさんのユーザー" if len(members) > 1024 else members or "(None)")
        card.add_fold(await ctx._("roleinfo-hasper"), "".join(f"`{name}`," for name in names) or "(権限なし)")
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
        card = Card(
            await ctx._("cinvite-title"), self.bot.ec, author=f"{guild.name}({guild.id})",
            icon=guild.icon.replace(format="png").url if guild.icon else None)
        card.description = await ctx._("cinvite-from", str(found.inviter))
        card.add_field(
            await ctx._("cinvite-memcount"),
            f"{found.approximate_member_count}\n"
            f"({await ctx._('cinvite-onmemcount')}{found.approximate_presence_count})")
        if found.channel:
            card.add_field(await ctx._("cinvite-ch"), f"{found.channel.name}({found.channel.type})")
        card.add_field(await ctx._("cinvite-tmp"), found.temporary)
        card.add_field(await ctx._("cinvite-deleted"), found.revoked)
        card.add_field("サーバーのブースト数", guild.premium_subscription_count)
        card.add_field(await ctx._("cinvite-link"), found.url)
        card.add_fold("サーバーのfeatures", f"```{ut.cut(','.join(guild.features), 1000)}```")
        card.images += [
            image.replace(static_format="png").url for image in (guild.splash, guild.banner) if image]
        if found.created_at:
            card.footer = f"{await ctx._('cinvite-createdat')}・{discord.utils.format_dt(found.created_at)}"
        await card.send(ctx)

    @info_group.command(name="channel", description="特定チャンネルについて表示する")
    @app_commands.describe(channel="表示するチャンネル")
    @slash.guild_only()
    async def chinfo(self, ctx, channel: app_commands.Transform[discord.abc.GuildChannel, slash.Converted(commands.GuildChannelConverter)]):
        if not can_view(ctx.author, channel):
            await ctx.send("そのチャンネルは見つかりませんでした。")
            return
        card = Card("チャンネル情報", self.bot.ec)
        card.description = f"{channel.name}(id:{channel.id})[{channel_kind(channel)}]"
        for name, value in channel_fields(channel, ctx.author):
            card.add_field(name, value)
        card.footer = discord.utils.format_dt(channel.created_at)
        await card.send(ctx)

    @info_group.command(name="emoji", description="絵文字に関して表示します。")
    @app_commands.describe(emj="詳細表示する絵文字")
    async def emojiinfo(self, ctx, emj: app_commands.Transform[discord.Emoji, slash.Converted(commands.EmojiConverter)]):
        card = Card(emj.name, self.bot.ec, icon=emj.url)
        card.description = f"id:{emj.id}"
        card.add_field(await ctx._("einfo-animated"), emj.animated)
        card.add_field(await ctx._("einfo-manageout"), emj.managed)
        if emj.user:
            card.add_field(await ctx._("einfo-adduser"), emj.user)
        card.add_field("url", emj.url)
        card.footer = f"{await ctx._('einfo-addday')}・{discord.utils.format_dt(emj.created_at)}"
        await card.send(ctx)

    @slash.command(description="思惟奈ちゃんや他のBotの招待URLを作成できます。")
    @app_commands.describe(target="招待を作るBot")
    @slash.guild_only()
    async def invite(self, ctx, *, target: Optional[discord.Member]):
        target = target or ctx.guild.me
        if not target.bot:
            await ctx.send(embed=discord.Embed(
                title="エラー", description="ユーザーアカウントの導入リンクは作成できません！", color=self.bot.ec))
            return
        permissions = target.guild_permissions
        embed = discord.Embed(
            title="bot招待リンク", color=self.bot.ec,
            description=discord.utils.oauth_url(target.id, permissions=permissions, scopes=BOT_SCOPES))
        names = await ut.permission_names(ctx, permissions)
        ut.add_field(embed, "このリンクで導入した際の権限", f"`{'`,`'.join(names)}`")
        embed.set_author(name=f"{target}({target.id})", icon_url=ut.icon_url(target))
        await ctx.send(embed=embed)

    @slash.command(description="このBotでの特権を表示します。")
    async def features(self, ctx):
        names = ",".join(self.bot.features.get(ctx.author.id, ["(なし)"]))
        embed = ut.getEmbed("あなたのfeatures", f"```{names}```")
        await ctx.send(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(info_check(bot))

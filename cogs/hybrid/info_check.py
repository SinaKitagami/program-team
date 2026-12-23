from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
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

    @commands.hybrid_group(name="information")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def info_group(self, ctx):
        pass

    @info_group.command(name="user", aliases=["ui", "anyuserinfo"], description="ユーザーに関する情報を表示します。")
    @app_commands.describe(target="表示するメンバー", uid="表示する外部ユーザーのID")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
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

    @info_group.command(name="server", aliases=["si"], description="サーバーについての情報を表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def ginfo(self, ctx):
        await ServerPages(ctx).send()

    @info_group.command(
        name="role", aliases=["役職情報", "次の役職について教えて"], description="特定役職について表示します。")
    @app_commands.describe(role="表示する役職")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def roleinfo(self, ctx, *, role: discord.Role):
        members = "".join(f"{member.mention}," for member in role.members)
        names = await ut.permission_names(ctx, role.permissions)
        embed = discord.Embed(title=role.name, description=f"id:{role.id}", color=role.colour)
        embed.add_field(name=await ctx._("roleinfo-hoist"), value=role.hoist)
        embed.add_field(name=await ctx._("roleinfo-mention"), value=role.mentionable)
        embed.add_field(
            name=await ctx._("roleinfo-hasmember"),
            value="たくさんのユーザー" if len(members) > 1024 else members or "(None)")
        ut.add_field(embed, await ctx._("roleinfo-hasper"), "".join(f"`{name}`," for name in names) or "(権限なし)")
        embed.add_field(name=await ctx._("roleinfo-created"), value=ut.date_text(role.created_at))
        if role.icon:
            embed.set_thumbnail(url=role.icon.url)
        await ctx.send(embed=embed)

    @info_group.command(name="invite", description="招待情報を表示します。")
    @app_commands.describe(invite="表示する招待")
    @ut.runnable_check()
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
        embed = discord.Embed(
            title=await ctx._("cinvite-title"), description=await ctx._("cinvite-from", str(found.inviter)),
            color=self.bot.ec, timestamp=found.created_at)
        embed.set_author(
            name=f"{guild.name}({guild.id})", icon_url=guild.icon.replace(format="png").url if guild.icon else None)
        embed.add_field(
            name=await ctx._("cinvite-memcount"),
            value=f"{found.approximate_member_count}\n"
                  f"({await ctx._('cinvite-onmemcount')}{found.approximate_presence_count})")
        if found.channel:
            embed.add_field(name=await ctx._("cinvite-ch"), value=f"{found.channel.name}({found.channel.type})")
        embed.add_field(name=await ctx._("cinvite-tmp"), value=str(found.temporary))
        embed.add_field(name=await ctx._("cinvite-deleted"), value=str(found.revoked))
        embed.add_field(name="サーバーのブースト数", value=guild.premium_subscription_count)
        embed.add_field(name=await ctx._("cinvite-link"), value=found.url, inline=False)
        embed.add_field(name="サーバーのfeatures", value=f"```{ut.cut(','.join(guild.features), 1000)}```", inline=False)
        if guild.splash:
            embed.set_thumbnail(url=guild.splash.replace(static_format="png"))
        if guild.banner:
            embed.set_image(url=guild.banner.replace(static_format="png"))
        embed.set_footer(text=await ctx._("cinvite-createdat"))
        await ctx.send(embed=embed)

    @info_group.command(name="channel", description="特定チャンネルについて表示する")
    @app_commands.describe(channel="表示するチャンネル")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def chinfo(self, ctx, channel: commands.GuildChannelConverter):
        if not can_view(ctx.author, channel):
            await ctx.send("そのチャンネルは見つかりませんでした。")
            return
        embed = discord.Embed(
            title="チャンネル情報", description=f"{channel.name}(id:{channel.id})[{channel_kind(channel)}]",
            color=self.bot.ec, timestamp=channel.created_at)
        for name, value in channel_fields(channel, ctx.author):
            ut.add_field(embed, name, value)
        await ctx.send(embed=embed)

    @info_group.command(name="emoji", description="絵文字に関して表示します。")
    @app_commands.describe(emj="詳細表示する絵文字")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def emojiinfo(self, ctx, *, emj: discord.Emoji):
        embed = discord.Embed(
            title=emj.name, description=f"id:{emj.id}", color=self.bot.ec, timestamp=emj.created_at)
        embed.add_field(name=await ctx._("einfo-animated"), value=emj.animated)
        embed.add_field(name=await ctx._("einfo-manageout"), value=emj.managed)
        if emj.user:
            embed.add_field(name=await ctx._("einfo-adduser"), value=str(emj.user))
        embed.add_field(name="url", value=emj.url)
        embed.set_footer(text=await ctx._("einfo-addday"))
        embed.set_thumbnail(url=emj.url)
        await ctx.send(embed=embed)

    @commands.hybrid_command(description="思惟奈ちゃんや他のBotの招待URLを作成できます。")
    @app_commands.describe(target="招待を作るBot")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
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

    @commands.hybrid_command(description="このBotでの特権を表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def features(self, ctx):
        names = ",".join(self.bot.features.get(ctx.author.id, ["(なし)"]))
        embed = ut.getEmbed("あなたのfeatures", f"```{names}```")
        if ctx.interaction:
            await ctx.send(embed=embed, ephemeral=True)
        else:
            await ctx.author.send(embed=embed)


async def setup(bot):
    await bot.add_cog(info_check(bot))

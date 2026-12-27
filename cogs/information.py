import discord
from discord import app_commands
from discord.ext import commands

from core import slash, ui
from core import util as ut
from core.card import Card, plain
from core.errors import explain
from core.info_pages import ServerPages, UserCard, can_view, code_list
from core.names import permission_names

MEMBERS_PER_PAGE = 40
BOT_SCOPES = ("bot", "applications.commands")
CHANNEL_TYPES = [
    kind for kind in discord.ChannelType
    if kind.name in ("text", "news", "voice", "stage_voice", "category", "forum", "media")]


def channel_kind(channel):
    if isinstance(channel, discord.TextChannel):
        if channel == channel.guild.rules_channel:
            return "ルールチャンネル"
        return "アナウンスチャンネル" if channel.is_news() else "テキストチャンネル"
    kinds = {
        discord.ForumChannel: "フォーラムチャンネル", discord.VoiceChannel: "ボイスチャンネル",
        discord.StageChannel: "ステージチャンネル", discord.CategoryChannel: "カテゴリー"}
    return kinds.get(type(channel), "不明")


def text_channel_fields(channel):
    yield "チャンネルトピック", channel.topic
    if channel.category:
        yield "カテゴリー", plain(ut.channel_name(channel.category))
        yield "カテゴリーと権限を同期", channel.permissions_synced
    yield "年齢制限", channel.nsfw
    yield "スレッド", f"{len(channel.threads)}個"
    if channel.slowmode_delay:
        yield "低速モード", f"{channel.slowmode_delay}秒"


def voice_channel_fields(channel):
    if channel.category:
        yield "カテゴリー", plain(ut.channel_name(channel.category))
        yield "カテゴリーと権限を同期", channel.permissions_synced
    if isinstance(channel, discord.StageChannel):
        yield "チャンネルトピック", channel.topic
    yield "ビットレート", f"{channel.bitrate // 1000}kbps"
    if channel.user_limit:
        yield "ユーザー人数制限", f"{channel.user_limit}人"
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


class Information(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    info_group = slash.Group(name="information", description="ユーザーやサーバーなどの情報を表示します。")

    @info_group.command(name="user", description="ユーザーについての情報を表示します。")
    @app_commands.describe(target="表示するメンバー", uid="サーバーにいない人のID")
    @app_commands.rename(uid="user_id")
    async def _info_of_user(self, ctx, target: discord.Member | None, uid: str | None):
        if target is None and uid is None:
            await ctx.ask(
                "ユーザーの情報を見る",
                target=ui.pick_input(
                    "ユーザー", discord.ui.UserSelect, required=False, default_values=[ctx.author]),
                uid=ui.text_input(
                    "サーバーにいない人のID", description="入力すると、上で選んだ人の代わりに表示します",
                    required=False, max_length=20))
            return
        await ctx.defer()
        try:
            profile = await self.bot.fetch_user(int(uid or 0) if uid or target is None else target.id)
        except (ValueError, discord.HTTPException) as error:
            if explain(error) and not isinstance(error, discord.NotFound):
                raise
            await ctx.fail("そのIDのユーザーは見つかりませんでした。")
            return
        await UserCard(ctx, profile if uid else target, profile).send()

    @info_group.command(name="server", description="サーバーについての情報を表示します。")
    @slash.guild_only()
    async def ginfo(self, ctx):
        await ServerPages(ctx).send()

    @info_group.command(name="role", description="役職についての情報を表示します。")
    @app_commands.describe(role="表示する役職")
    @slash.guild_only()
    async def roleinfo(self, ctx, *, role: discord.Role | None):
        if role is None:
            await ctx.ask("役職の情報を見る", role=ui.pick_input("役職", discord.ui.RoleSelect))
            return
        members = role.members
        await ui.send_pages(
            ctx, -(-len(members) // MEMBERS_PER_PAGE), lambda page: self._role_page(role, members, page))

    @staticmethod
    def _role_page(role, members, page):
        first = page * MEMBERS_PER_PAGE
        card = Card(role.name, role.colour, icon=role.icon.url if role.icon else None)
        card.description = role.mention
        card.add_field("オンラインメンバーとは別に表示", role.hoist)
        card.add_field("全員がこのロールにメンションすることを許可する", role.mentionable)
        card.add_field("作成日", role.created_at)
        card.add_field(f"この役職を持つメンバー({len(members)}人)", " ".join(
            member.mention for member in members[first:first + MEMBERS_PER_PAGE]))
        card.add_fold("持つ権限", code_list(permission_names(role.permissions)))
        card.footer = f"ID:{role.id}"
        return card.container()

    @info_group.command(name="invite", description="招待リンクについての情報を表示します。")
    @app_commands.describe(invite="表示する招待")
    async def cinvite(self, ctx, invite: str | None):
        if invite is None:
            await ctx.ask("招待の情報を見る", invite=ui.text_input(
                "招待リンクかコード", placeholder="例:https://discord.gg/…", max_length=200))
            return
        try:
            found = await self.bot.fetch_invite(invite)
        except (ValueError, discord.NotFound):
            await ctx.fail("その招待は見つかりませんでした。")
            return
        guild = found.guild
        if guild is None:
            await ctx.fail("サーバーの招待ではないため、表示できません。")
            return
        card = Card(guild.name, self.bot.ec, icon=guild.icon.replace(format="png").url if guild.icon else None)
        card.description = guild.description and plain(guild.description)
        if found.inviter:
            card.add_field("招待した人", plain(str(found.inviter)))
        if found.channel:
            card.add_field("招待チャンネル", f"#{plain(found.channel.name)}")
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

    @info_group.command(name="channel", description="チャンネルについての情報を表示します。")
    @app_commands.describe(channel="表示するチャンネル")
    @slash.guild_only()
    async def chinfo(self, ctx, channel: discord.abc.GuildChannel | None):
        if channel is None:
            await ctx.ask("チャンネルの情報を見る", channel=ui.pick_input(
                "チャンネル", discord.ui.ChannelSelect, channel_types=CHANNEL_TYPES))
            return
        channel = ctx.guild.get_channel(channel.id)
        if channel is None or not can_view(ctx.author, channel):
            await ctx.fail("そのチャンネルは見つかりませんでした。")
            return
        card = Card(ut.channel_name(channel), self.bot.ec)
        card.description = channel_kind(channel)
        for name, value in channel_fields(channel, ctx.author):
            card.add_field(name, value)
        card.add_field("作成日", channel.created_at)
        card.add_link("チャンネルを開く", channel.jump_url)
        card.footer = f"ID:{channel.id}"
        await card.send(ctx)

    @info_group.command(name="emoji", description="絵文字についての情報を表示します。")
    @app_commands.describe(emj="表示する絵文字")
    @app_commands.rename(emj="emoji")
    async def emojiinfo(self, ctx, emj: str | None):
        if emj is None:
            await ctx.ask("絵文字の情報を見る", emj=self._emoji_inputs(ctx.guild))
            return
        try:
            emoji = await commands.EmojiConverter().convert(ctx, emj)
        except commands.BadArgument:
            await ctx.fail("その絵文字は見つかりませんでした。")
            return
        card = Card(emoji.name, self.bot.ec, icon=emoji.url)
        card.add_field("動く絵文字", emoji.animated)
        card.add_field("外部サービスが管理", emoji.managed)
        if emoji.user:
            card.add_field("追加したユーザー", plain(str(emoji.user)))
        card.add_field("追加日", emoji.created_at)
        card.add_link("画像を開く", emoji.url)
        card.footer = f"ID:{emoji.id}"
        await card.send(ctx)

    @emojiinfo.autocomplete("emj")
    async def _complete_emoji(self, interaction, current):
        emojis = interaction.guild.emojis if interaction.guild else ()
        return [
            app_commands.Choice(name=emoji.name, value=str(emoji.id)) for emoji in emojis
            if current.lower() in emoji.name.lower()][:ui.SELECT_LIMIT]

    @staticmethod
    def _emoji_inputs(guild):
        options = [
            discord.SelectOption(label=emoji.name, value=str(emoji.id), emoji=emoji if emoji.is_usable() else None)
            for emoji in (guild.emojis if guild else ())]
        return [
            *ui.split_inputs("このサーバーの絵文字", options, is_required=False),
            ui.text_input(
                "絵文字の名前かID", description="上に無いものを見るとき" if options else None, required=not options, max_length=100)]

    @slash.command(description="思惟奈ちゃんやほかのBotの招待リンクを作ります。")
    @app_commands.describe(target="招待を作るBot")
    @slash.guild_only()
    async def invite(self, ctx, *, target: discord.Member | None):
        target = target or ctx.guild.me
        if not target.bot:
            await ctx.fail("招待リンクを作れるのは、Botだけです。")
            return
        permissions = target.guild_permissions
        card = Card(target.display_name, self.bot.ec, icon=ut.icon_url(target))
        card.description = "下のボタンから、このBotをほかのサーバーに招待できます。"
        card.add_fold("招待したときに付く権限", code_list(permission_names(permissions)))
        card.add_link("サーバーに招待する", discord.utils.oauth_url(target.id, permissions=permissions, scopes=BOT_SCOPES))
        card.footer = f"ID:{target.id}"
        await card.send(ctx)


async def setup(bot):
    await bot.add_cog(Information(bot))

import asyncio
import datetime
import json
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks

import config
import m10s_util as ut
from checker import MaliciousInput, content_checker
from core.global_chat import Payload, is_password, read_files, webhook_name
from core.ui import ask

POST_KEEP_DAYS = 30
MIN_ACCOUNT_AGE = datetime.timedelta(days=7)
BLOCK_LOG_CHANNEL = 628929788421210144
UNCHECKED_NETWORKS = ("rsp_main-chat",)
MAX_FILE_SIZE = 8388608
MAX_EMBEDS = 10
CONTENT_LIMIT = 2000
FIELD_LIMIT = 1024
MARK_SECONDS = 5
AGREE_SECONDS = 600
ANSWER_SECONDS = 30
MUSIC_SUPPORTERS = (
    404243934210949120, 694213580517802054, 602680118519005184, 525658651713601536, 524872647042007067,
    732893750778527764)
REPLY_NOT_FOUND = ("メッセージへの返信", "(このメッセージは削除されている等で取得できません。)")
CONNECT_GUIDE = """> グローバルチャットに接続する前に
　・グローバルチャットに接続することで、他のサーバーとチャットすることができます。
　・他のサーバーのメンバーは、「ボット」として投稿されます。
　・詳しい規約は、 `/global_chat guide` よりご覧いただけます。
　これを読んだうえで、グローバルチャットに接続する場合は、「接続する」を押してください。
"""
TERMS = (
    "グローバルチャットを利用するには[グローバルチャット利用規約](<https://home.sina-chan.com/legal/gchat-tos>)への同意が必要です。\n"
    "利用規約をご確認いただき、同意いただける場合は、「同意する」を押してください。")


def parse_color(text):
    """#ff0000、0xff0000、ff0000の形を読む。読めないときはNone"""
    try:
        color = int(text.strip().removeprefix("#"), 16)
    except ValueError:
        return None
    return color if 0 <= color <= 0xFFFFFF else None


class m10s_re_gchat(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.chat = bot.global_chat
        self.without_react = list(UNCHECKED_NETWORKS)
        self.ignore_ch = []
        self._protecting = None

    async def cog_load(self):
        self.gchat_pinfo_cleaner.start()
        self._protecting = asyncio.create_task(self._protect_passwords())

    async def cog_unload(self):
        self.gchat_pinfo_cleaner.cancel()
        self._protecting.cancel()

    async def _protect_passwords(self):
        try:
            await self.chat.protect_passwords()
        except Exception:
            self.bot.logger.exception("グローバルチャットのパスワードの置き換えに失敗した")

    @tasks.loop(time=datetime.time(hour=0, minute=0, tzinfo=datetime.timezone.utc))
    async def gchat_pinfo_cleaner(self):
        try:
            await self.chat.clean(discord.utils.utcnow() - datetime.timedelta(days=POST_KEEP_DAYS))
        except Exception:
            self.bot.logger.exception("グローバルチャットの古い記録を消せなかった")

    @commands.hybrid_group(name="global_chat", short_doc="グローバルチャットの接続を切り替えます。")
    @commands.cooldown(1, 20, type=commands.BucketType.guild)
    @app_commands.checks.cooldown(1, 20, key=lambda i: i.guild_id)
    @app_commands.default_permissions(administrator=True)
    @commands.has_permissions(administrator=True)
    @commands.bot_has_permissions(manage_webhooks=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_webhooks=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def gchat(self, ctx):
        if ctx.invoked_subcommand is None:
            await ctx.send("""> re_global_chat　
            `connect [接続先名(デフォルト:main)]`:このチャンネルをグローバルチャットに接続します。
            `dconnect`:グローバルチャットから切断します。
            """)

    @gchat.command(description="グローバルチャットに接続します。")
    @app_commands.describe(name="グローバルチャット名。同じものを指定して接続したチャンネル同士がつながります。(デフォルト:main)")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def connect(self, ctx, *, name: str = "main"):
        await ctx.defer(ephemeral=False)
        user = await self.bot.settings.users.get(ctx.author.id)
        if not user:
            await ctx.send("ユーザープロファイルが作成されていません！", ephemeral=True)
            return
        if user["gban"] == 1:
            await ctx.send("あなたはグローバルチャットを使えないため、このコマンドは使用できません。")
            return
        if isinstance(ctx.channel, discord.Thread):
            await ctx.send("> 接続エラー\n　スレッドは接続できません。チャンネルで実行してください。")
            return
        if await self.chat.connection(ctx.channel.id):
            await ctx.reply("> 接続エラー\n　このチャンネルは既にグローバルチャットに接続されています。")
            return
        network = await self.chat.network(name)
        if network is None and await self.chat.has_same_key(name):
            await ctx.send("> 接続エラー\n　先頭の48文字が同じ接続先がすでにあります。別の名前にしてください。")
            return

        guide = CONNECT_GUIDE
        if network and network["name"] != name:
            guide += f"\n入力した名前は、すでにある接続先`{network['name']}`と同じものとして扱われます。"
        accepted, _message = await ask(ctx.send, ctx.author, guide, "接続する", "やめる", timeout=ANSWER_SECONDS)
        if not accepted:
            await ctx.send("> グローバルチャットへの接続をキャンセルしました。")
            return
        try:
            if network:
                connected = await self._connect(ctx, network)
            else:
                await self._create(ctx, name)
                connected = True
        except discord.HTTPException as error:
            await ctx.send(f"> 接続エラー\n　途中で失敗したため、元に戻しました。(理由:{error.text or error})")
            return
        if connected:
            await ctx.send("> 接続が完了しました。")

    async def _connect(self, ctx, network):
        if network["pass"] and not await self._ask_password(ctx, network):
            return False
        if not await self.chat.connect(ctx.channel, network["name"]):
            await ctx.reply("> 接続エラー\n　このチャンネルは既にグローバルチャットに接続されています。")
            return False
        return True

    async def _ask_password(self, ctx, network):
        try:
            answer = await ut.wait_message_return(
                ctx, f"{network['name']}に接続するためのパスワードを送信してください。", await ut.opendm(ctx.author),
                tout=ANSWER_SECONDS)
        except asyncio.TimeoutError:
            await ctx.author.send("> 接続エラー\n　パスワードが入力されませんでした。")
            return False
        await self._protecting
        network = await self.chat.network(network["name"])
        if await asyncio.to_thread(is_password, answer.content, network["pass"]):
            return True
        await ctx.author.send("> 接続エラー\n　パスワードが違います。もう一度最初からやり直してください。")
        return False

    async def _create(self, ctx, name):
        try:
            answer = await ut.wait_message_return(
                ctx, "グローバルチャットにパスワードを設定する場合は送信してください。(パスワードを設定しない場合はしばらくお待ちください。)",
                await ut.opendm(ctx.author), tout=ANSWER_SECONDS)
            password = answer.content
        except (asyncio.TimeoutError, discord.Forbidden):
            password = None
        await self.chat.create(ctx.channel, name, password)

    @gchat.command(description="グローバルチャットから切断します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def dconnect(self, ctx):
        await ctx.defer(ephemeral=True)
        connection = await self.chat.connection(ctx.channel.id)
        if connection is None:
            await ctx.reply("> 切断エラー\n　このチャンネルはグローバルチャットに接続されていません。")
            return
        try:
            webhook = await self.bot.fetch_webhook(connection["wh_id"])
            await webhook.delete(
                reason=f"思惟奈ちゃんグローバルチャット:{connection['connected_to']}からの切断が行われたため")
        except discord.HTTPException:
            self.bot.logger.warning("切断したチャンネル%sのWebhookを消せなかった", ctx.channel.id)
        await self.chat.disconnect(ctx.channel.id)
        await ctx.reply("> 切断が完了しました。\n　このチャンネルでの思惟奈ちゃんグローバルチャットのご利用ありがとうございました。")

    @gchat.command(description="グローバルチャットに投稿されたメッセージについて確認します。")
    @app_commands.describe(globalchat_message_id="グローバルチャットに投稿されたメッセージのid")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def check_post(self, ctx, globalchat_message_id: str):
        post = await self.chat.find_post(int(globalchat_message_id))
        if post is None:
            await ctx.say("globalpost-notfound")
            return
        viewer = await self.bot.settings.ensure_user(ctx.author)
        author = await self.bot.settings.users.get(post["author_id"])
        fields = ["送信者id:", str(post["author_id"]), "送信者のプロファイルニックネーム", author["gnick"]]
        if not viewer["gmod"]:
            await ctx.send(embed=ut.getEmbed("グローバルチャンネル投稿情報", "", self.bot.ec, *fields))
            return
        guild = await self.bot.fetch_guild(post["guild_id"])
        copies = str([copy_id for _webhook_id, copy_id in json.loads(post["allids"])])
        await ctx.send(embed=ut.getEmbed(
            f"オリジナルID:'{post['id']}", "", self.bot.ec, *fields[:2], "送信先", ut.cut(copies, FIELD_LIMIT), *fields[2:],
            "サーバーid", guild.id, "サーバーネーム", guild.name))

    @commands.hybrid_command(
        name="online_status", aliases=["isonline", "オンライン状況", "次の人のオンライン状況を教えて"],
        description="ユーザーのオンライン状況を表示します。")
    @app_commands.describe(user="調べるユーザー(省略すると自分)")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def isonline(self, ctx, user: Optional[discord.User] = None):
        if user is not None and not (
                self.bot.shares_guild(user.id, ctx.author.id) and await self.bot.can_use_online(user)):
            await ctx.say("ison-notfound")
            return
        user_id = (user or ctx.author).id
        member = next(filter(None, (guild.get_member(user_id) for guild in self.bot.guilds)), None)
        if member is None:
            await ctx.say("ison-notfound")
        else:
            await ctx.say("ison-now", member.name, str(member.status))

    @gchat.command(description="グローバルチャットに接続しているチャンネル一覧を返します。")
    @app_commands.describe(name="接続先名(デフォルト:main)")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def gchinfo(self, ctx, name: Optional[str] = "main"):
        await ctx.defer()
        network = await self.chat.network(name)
        if network is None:
            await ctx.send("そのグローバルチャンネルはありません。")
            return
        members = await self.chat.members(name)
        if network["pass"] and ctx.author.id not in self.bot.team_sina and all(
                row["id"] != ctx.channel.id for row in members):
            await ctx.send("このグローバルチャンネルはパスワード付きのため、接続しているチャンネルでだけ確認できます。")
            return
        lines = [await self._describe_channel(row["id"]) for row in members]
        await ctx.send(embed=ut.getEmbed(
            f"グローバルチャンネル {name} の詳細", "コネクトされたサーバーとチャンネル\n" + "\n".join(lines)[:4000], self.bot.ec))

    async def _describe_channel(self, channel_id):
        try:
            channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        except discord.HTTPException:
            return f"不明なサーバー -> チャンネルID:{channel_id}"
        return f"{channel.guild.name} -> {channel.name}"

    @gchat.command(aliases=["グローバルチャットの色を変える"], description="グローバルチャットの埋め込みカラーを変更できます。")
    @app_commands.describe(color="16進数の色コード")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def edit_color(self, ctx, color: str = "0x000000"):
        value = parse_color(color)
        if value is None:
            await ctx.send("色は`#ff0000`のように、16進数6桁までで指定してください。")
            return
        await self.bot.settings.ensure_user(ctx.author)
        await self.bot.settings.users.update(ctx.author.id, gcolor=value)
        await ctx.say("global-color-changed")

    @gchat.command(aliases=["グローバルチャットのニックネームを変える"], description="グローバルチャットでの表示名を変更できます。")
    @app_commands.describe(nick="変更するニックネーム")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def edit_nick(self, ctx, nick: str):
        if not 2 <= len(nick) <= 28:
            await ctx.send("名前の長さは2文字以上28文字以下にしてください。")
            return
        await self.bot.settings.ensure_user(ctx.author)
        await self.bot.settings.users.update(ctx.author.id, gnick=nick)
        await ctx.say("global-nick-changed")

    @gchat.command(description="グローバルチャットの利用ガイドを表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def guide(self, ctx):
        await ctx.send(embed=discord.Embed(description=self.bot.gguide, color=self.bot.ec))

    def _is_target(self, message):
        """グローバルチャットに送る対象の投稿か"""
        if message.guild is None or message.channel.id in self.ignore_ch or message.is_system():
            return False
        if message.webhook_id or message.author.bot or message.content.startswith(("s-", "//")):
            return False
        if any("cu:on_msg" in self.bot.features_of(target) for target in (message.author.id, message.guild.id)):
            return False
        return not self.bot.maintenance or message.author.id in self.bot.team_sina

    async def _is_unchecked(self, connection):
        """規約の同意と内容の検査をしない接続先か"""
        if connection["connected_to"] in self.without_react:
            return True
        network = await self.chat.network(connection["connected_to"])
        return bool(network and network["bypass"] == 1)

    @commands.Cog.listener()
    async def on_message(self, message):
        if not self._is_target(message):
            return
        connection = await self.chat.connection(message.channel.id)
        if connection is None:
            return
        user = await self.bot.settings.ensure_user(message.author)
        unchecked = await self._is_unchecked(connection)

        if not unchecked and user["agree_to_gchat_tos"] == 0:
            await self._ask_terms(message)
        elif user["gban"] == 1:
            await self._refuse_banned(message, unchecked)
        elif not (user["gmod"] or user["gstar"]) and (
                discord.utils.utcnow() - message.author.created_at < MIN_ACCOUNT_AGE):
            await self._report_block(message, "作成後7日に満たないアカウント")
        else:
            await self._relay(message, connection, user, unchecked)

    async def _ask_terms(self, message):
        agreed, question = await ask(message.reply, message.author, TERMS, "同意する", timeout=AGREE_SECONDS)
        if agreed:
            await self.bot.settings.users.update(message.author.id, agree_to_gchat_tos=1)
            await question.edit(content="同意処理が完了しました。\n次のメッセージよりグローバルチャットに送信されます。")
        else:
            await question.edit(
                content="> タイムアウトしました。再度グローバルチャットを利用しようとした際に、再度、同意メッセージが表示されます。", view=None)

    async def _refuse_banned(self, message, unchecked):
        try:
            await message.author.send(await self.bot._(message.author, "global-banned", message.author.mention))
        except discord.HTTPException:
            self.bot.logger.info("利用停止中の%sにDMを送れなかった", message.author.id)
        if not unchecked:
            await self._report_block(message, "思惟奈ちゃんグローバルチャットの使用禁止")
            await self._mark(message, "❌")

    async def _report_block(self, message, reason, should_ban=False):
        embed = discord.Embed(
            title="グローバルメッセージブロック履歴", description=f"メッセージ内容:{ut.cut(message.clean_content, 4000)}",
            color=self.bot.ec, timestamp=message.created_at)
        embed.set_author(name=f"{message.author}(id:{message.author.id})", icon_url=ut.icon_url(message.author))
        icon = message.guild.icon
        embed.set_footer(
            text=f"サーバー:{message.guild.name}(id:{message.guild.id})",
            icon_url=icon.replace(static_format="png").url if icon else None)
        embed.add_field(name="ブロック理由", value=reason or "なし")
        await (await self.bot.find_channel(BLOCK_LOG_CHANNEL)).send(embed=embed)
        if should_ban:
            await self.bot.settings.users.update(
                message.author.id, gban=1, gbanhist=f"予防グローバルチャットBAN: {reason}")

    async def _mark(self, message, emoji):
        """リアクションを数秒だけ付ける"""
        try:
            await message.add_reaction(emoji)
            await asyncio.sleep(MARK_SECONDS)
            await message.remove_reaction(emoji, self.bot.user)
        except discord.HTTPException:
            pass

    async def _relay(self, message, connection, user, unchecked):
        if not unchecked:
            try:
                content_checker(self.bot, message)
            except MaliciousInput as error:
                await self._report_block(message, error.reason, error.should_ban)
                return
        sending = self.bot.create_emoji_str("s_gch_sending", 653161518346534912, True)
        if not unchecked:
            try:
                await message.add_reaction(sending)
            except discord.HTTPException:
                pass
        payload = await self._payload(message, user, unchecked)
        if payload.content or payload.embeds or payload.files:
            await self.chat.record(message, await self.chat.send(connection, payload))
        if unchecked:
            return
        try:
            await message.remove_reaction(sending, self.bot.user)
        except discord.HTTPException:
            pass
        await self._mark(message, self.bot.create_emoji_str("s_gch_sended", 653161518195539975))

    async def _payload(self, message, user, unchecked):
        """ほかのサーバーに送る内容。転送された投稿は、その中身を送る"""
        forwarded = message.message_snapshots[0] if message.message_snapshots else None
        source = forwarded or message
        content = ut.plain_mentions(forwarded.content, message.guild) if forwarded else message.clean_content

        embeds = []
        status = await self._status_embed(message, user)
        if status and not unchecked:
            embeds.append(status)
        if source.stickers:
            sticker = source.stickers[0]
            embeds.append(discord.Embed(title=f"スタンプ:{sticker.name}").set_image(url=sticker.url))
        large = [attachment for attachment in source.attachments if attachment.size > MAX_FILE_SIZE]
        files, failed = await read_files(
            [attachment for attachment in source.attachments if attachment not in large])
        if large or failed:
            embed = discord.Embed(
                title="アップロードサイズオーバーの添付ファイル" if large else "送れなかった添付ファイル",
                description="\n".join(attachment.url for attachment in (*large, *failed)))
            embed.set_footer(text="リンク先の安全性はチーム☆思惟奈ちゃんでは保証しません！自己責任でお願いします。")
            embeds.append(embed)
        embeds += source.embeds[:MAX_EMBEDS - len(embeds)]
        return Payload(
            ut.cut(content, CONTENT_LIMIT), webhook_name(f"[{self._badges(message.author, user)}]{user['gnick']}"),
            ut.icon_url(message.author), embeds, files)

    async def _status_embed(self, message, user):
        """返信元と署名。どちらも無ければNone"""
        embed = discord.Embed(color=user["gcolor"])
        if user["gchat-sign"]:
            embed.set_footer(text=user["gchat-sign"])
        if message.type == discord.MessageType.reply:
            name, value = await self._reply_field(message.reference)
            embed.add_field(name=name, value=value)
        return embed if embed.footer or embed.fields else None

    async def _reply_field(self, reference):
        original = reference.cached_message
        if original is None:
            try:
                channel = self.bot.get_channel(reference.channel_id) or await self.bot.fetch_channel(
                    reference.channel_id)
                original = await channel.fetch_message(reference.message_id)
            except discord.HTTPException:
                return REPLY_NOT_FOUND
        if "cu:on_msg" in self.bot.features_of(original.author.id):
            return REPLY_NOT_FOUND
        return (f"{original.author.display_name}のメッセージへの返信",
                ut.cut(original.clean_content, FIELD_LIMIT) or "(本文なし)")

    def _badges(self, author, user):
        badges = (
            (author.id in self.bot.team_sina, "🌠"), (user["sinapartner"], "💠"), (author.id in config.partner_ids, "🔗"),
            (user["gmod"], "🔧"), (user["premium_subscriber"], "🎫"), (user["gstar"], "🌟"),
            (author.id in MUSIC_SUPPORTERS, "🎶"))
        return "".join(icon for has_badge, icon in badges if has_badge) or "👤"

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload):
        message = payload.message
        before = payload.cached_message
        if not message.content or message.edited_at is None or (before and before.content == message.content):
            return
        post = await self.chat.post(message.id)
        if post is None:
            return
        connection = await self.chat.connection(message.channel.id)
        if connection is None or not await self._is_unchecked(connection):
            try:
                content_checker(self.bot, message)
            except MaliciousInput:
                return
        await self.chat.edit(post, ut.cut(message.clean_content, CONTENT_LIMIT))

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        post = await self.chat.post(payload.message_id)
        if post:
            await self.chat.delete(post, keep_managed=True)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        if await self.chat.connection(channel.id):
            await self.chat.disconnect(channel.id)

    @commands.Cog.listener()
    async def on_guild_remove(self, guild):
        for channel in guild.channels:
            if await self.chat.connection(channel.id):
                await self.chat.disconnect(channel.id)

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel):
        connection = await self.chat.connection(channel.id)
        if connection and connection["wh_id"] not in [webhook.id for webhook in await channel.webhooks()]:
            await self.chat.disconnect(channel.id)


async def setup(bot):
    await bot.add_cog(m10s_re_gchat(bot))

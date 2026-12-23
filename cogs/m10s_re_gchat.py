import asyncio
import datetime

import discord
from discord import app_commands
from discord.ext import commands, tasks

import config
import m10s_util as ut
from core import slash, ui
from checker import MaliciousInput, check_quote, content_checker
from core.global_chat import Payload, read_files, webhook_name
from core.global_chat_panel import GlobalChatScreen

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
MUSIC_SUPPORTERS = (
    404243934210949120, 694213580517802054, 602680118519005184, 525658651713601536, 524872647042007067,
    732893750778527764)
REPLY_NOT_FOUND = ("メッセージへの返信", "(このメッセージは削除されている等で取得できません。)")
TERMS = (
    "グローバルチャットを利用するには[グローバルチャット利用規約](<https://home.sina-chan.com/legal/gchat-tos>)への同意が必要です。\n"
    "利用規約をご確認いただき、同意いただける場合は、「同意する」を押してください。")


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

    @slash.command(description="このチャンネルをグローバルチャットにつないだり、切断したりします。")
    @app_commands.default_permissions(administrator=True)
    @slash.guild_only()
    async def global_chat(self, ctx):
        await GlobalChatScreen(ctx, self._protecting).open(ctx, ephemeral=True)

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
        agreed, question = await ui.ask(message.reply, message.author, TERMS, "同意する", timeout=AGREE_SECONDS)
        if agreed:
            await self.bot.settings.users.update(message.author.id, agree_to_gchat_tos=1)
            await question.edit(view=ui.note("同意処理が完了しました。\n次のメッセージよりグローバルチャットに送信されます。"))
        else:
            await question.edit(view=ui.note(
                "時間切れです。次にグローバルチャットを使おうとしたときに、もう一度表示されます。"))

    async def _refuse_banned(self, message, unchecked):
        try:
            await message.author.send(view=ui.note(
                await self.bot._(message.author, "global-banned", message.author.mention), color=ui.ERROR_COLOR))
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
        status = None
        if not unchecked:
            try:
                content_checker(self.bot, message)
                status = await self._status_embed(message, user)
            except MaliciousInput as error:
                await self._report_block(message, error.reason, error.should_ban)
                return
        sending = self.bot.create_emoji_str("s_gch_sending", 653161518346534912, True)
        if not unchecked:
            try:
                await message.add_reaction(sending)
            except discord.HTTPException:
                pass
        payload = await self._payload(message, user, status)
        if payload.content or payload.embeds or payload.files:
            await self.chat.record(message, await self.chat.send(connection, payload))
        if unchecked:
            return
        try:
            await message.remove_reaction(sending, self.bot.user)
        except discord.HTTPException:
            pass
        await self._mark(message, self.bot.create_emoji_str("s_gch_sended", 653161518195539975))

    async def _payload(self, message, user, status):
        """ほかのサーバーに送る内容。転送された投稿は、その中身を送る"""
        forwarded = message.message_snapshots[0] if message.message_snapshots else None
        source = forwarded or message
        content = ut.plain_mentions(forwarded.content, message.guild) if forwarded else message.clean_content

        embeds = []
        if status:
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
            name, value = await self._reply_field(message)
            embed.add_field(name=name, value=value)
        return embed if embed.footer or embed.fields else None

    async def _reply_field(self, message):
        reference = message.reference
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
        if message.author.id not in self.bot.team_sina:
            check_quote(original.clean_content)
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
        if "cu:on_msg" in self.bot.features_of(message.author.id):
            return
        user = await self.bot.settings.users.get(message.author.id)
        if user and user["gban"] == 1:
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

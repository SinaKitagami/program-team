import asyncio
import contextlib
import datetime
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from core import ids, slash, ui
from core import util as ut
from core.card import Card, plain, plain_name
from core.checker import MaliciousInputError, check_quote, content_checker
from core.errors import REQUEST_ERRORS
from core.global_chat import CONTENT_LIMIT, REPLY_SUFFIX, Payload, Quote, body_of, read_files, webhook_name
from core.global_chat_panel import GlobalChatScreen

POST_KEEP_DAYS = 30
MIN_ACCOUNT_AGE = datetime.timedelta(days=7)
UNCHECKED_NETWORKS = ("rsp_main-chat",)
MAX_FILE_SIZE = 20 * 1024 ** 2
MAX_TOTAL_SIZE = 80 * 1024 ** 2
MAX_EMBEDS = 10
QUOTE_LIMIT = 1024
SIGN_LIMIT = 200
LINKS_LIMIT = 1000
FILE_NAME_LIMIT = 50
BLOCKED_LIMIT = 3000
MARK_SECONDS = 5
AGREE_SECONDS = 600
REPLY_NOT_FOUND = Quote(f"メッセージ{REPLY_SUFFIX}", "(削除されたなどの理由で、このメッセージは表示できません。)")
TERMS = (
    "グローバルチャットを利用するにはグローバルチャット利用規約への同意が必要です。\n"
    "利用規約をご確認いただき、同意いただける場合は、「同意する」を押してください。")

AGREED = "同意しました。\n次のメッセージから、グローバルチャットに送信します。"
NOT_AGREED = "時間切れです。次にグローバルチャットを使おうとしたときに、もう一度表示されます。"
TOO_NEW = "アカウントを作ってから7日たつまで、グローバルチャットには送れません。"
NOT_SENT = (
    "グローバルチャットの決まりに合わない内容(招待リンク、多すぎるメンションや絵文字など)が含まれる可能性があるため、"
    "ほかのサーバーには送りませんでした。")
NOT_EDITED = "グローバルチャットの決まりに合わない内容が含まれる可能性があるため、編集はほかのサーバーに反映しませんでした。"
REASON_SECONDS = 15
TELL_SECONDS = 60


def sendable(attachments):
    """ファイルのまま送る添付。大きすぎるものは、リンクの案内になる"""
    chosen, total = [], 0
    for attachment in attachments:
        if attachment.size <= MAX_FILE_SIZE and total + attachment.size <= MAX_TOTAL_SIZE:
            chosen.append(attachment)
            total += attachment.size
    return chosen


class GlobalChat(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.chat = bot.global_chat
        self.without_react = list(UNCHECKED_NETWORKS)
        self.ignore_ch = []
        self._protecting: asyncio.Task | None = None
        self._asking = set()
        self._told = {}

    async def cog_load(self):
        self.gchat_pinfo_cleaner.start()
        self._protecting = asyncio.create_task(self._protect_passwords())

    async def cog_unload(self):
        self.gchat_pinfo_cleaner.cancel()
        if self._protecting is not None:
            self._protecting.cancel()

    async def _protect_passwords(self):
        try:
            await self.chat.protect_passwords()
        except Exception:
            self.bot.logger.exception("グローバルチャットのパスワードの置き換えに失敗した")

    @tasks.loop(time=datetime.time(hour=0, minute=0, tzinfo=datetime.UTC))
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
        return not self.bot.is_paused_for(message.author)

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
            await self._refuse(message, TOO_NEW)
        else:
            await self._relay(message, connection, user, unchecked)

    async def _ask_terms(self, message):
        key = message.channel.id, message.author.id
        if key in self._asking:
            return
        self._asking.add(key)
        try:
            agreed, question = await ui.ask(
                message.reply, message.author, TERMS, "同意する", timeout=AGREE_SECONDS,
                links=[("利用規約", ids.GLOBAL_CHAT_TERMS)])
            if agreed:
                await self.bot.settings.users.update(message.author.id, agree_to_gchat_tos=1)
            await question.edit(view=ui.note(AGREED if agreed else NOT_AGREED))
        except REQUEST_ERRORS:
            self.bot.logger.warning("チャンネル%sで、規約の確認を表示できなかった", message.channel.id, exc_info=True)
        finally:
            self._asking.discard(key)

    async def _refuse_banned(self, message, unchecked):
        try:
            await message.author.send(view=ui.note(
                f"{message.author.mention}さん、あなたはグローバルチャットの使用を禁止されています。", color=ui.ERROR_COLOR))
        except REQUEST_ERRORS:
            self.bot.logger.info("利用停止中の%sにDMを送れなかった", message.author.id)
        if not unchecked:
            await self._report_block(message, "思惟奈ちゃんグローバルチャットの使用禁止")
            await self._mark(message, "❌")

    async def _refuse(self, message, text):
        """送らなかった理由を、しばらくの間だけ見せる。続けて止めたときは、くり返さない"""
        now, key = time.monotonic(), (message.channel.id, message.author.id)
        self._told = {told: moment for told, moment in self._told.items() if now - moment < TELL_SECONDS}
        if key in self._told:
            return
        self._told[key] = now
        try:
            await message.reply(view=ui.note(text, color=ui.ERROR_COLOR), delete_after=REASON_SECONDS)
        except REQUEST_ERRORS:
            await self._mark(message, "❌")

    async def _report_block(self, message, reason, should_ban=False):
        if should_ban:
            await self.bot.settings.users.update(
                message.author.id, gban=1, gbanhist=f"予防グローバルチャットBAN: {reason}")
        card = Card("グローバルチャットで止めたメッセージ", self.bot.ec, icon=ut.icon_url(message.author)).stamp(message.created_at)
        card.description = f"メッセージ内容:\n{ut.cut(message.clean_content, BLOCKED_LIMIT)}"
        card.add_field("ブロック理由", reason or "なし")
        card.add_field("送信者", f"{plain(str(message.author))}(id:{message.author.id})")
        card.add_field("サーバー", f"{plain(message.guild.name)}(id:{message.guild.id})")
        try:
            await card.send(await self.bot.find_channel(ids.BLOCK_LOG))
        except REQUEST_ERRORS:
            self.bot.logger.exception("ブロックした投稿を運営用のチャンネルに残せなかった")

    async def _mark(self, message, emoji):
        """リアクションを数秒だけ付ける"""
        with contextlib.suppress(*REQUEST_ERRORS):
            await message.add_reaction(emoji)
            await asyncio.sleep(MARK_SECONDS)
            await message.remove_reaction(emoji, self.bot.user)

    async def _relay(self, message, connection, user, unchecked):
        payload = self._payload(message, user)
        if not unchecked:
            try:
                content_checker(self.bot, message)
                payload = await self._decorate(payload, message, user)
            except MaliciousInputError as error:
                await self._report_block(message, error.reason, error.should_ban)
                await self._refuse(message, NOT_SENT)
                return
        sending = self.bot.create_emoji_str("s_gch_sending", 653161518346534912, True)
        if not unchecked:
            with contextlib.suppress(*REQUEST_ERRORS):
                await message.add_reaction(sending)
        payload = await self._attach(payload, message)
        if payload:
            await self.chat.record(message, await self.chat.send(connection, payload))
        if unchecked:
            return
        with contextlib.suppress(*REQUEST_ERRORS):
            await message.remove_reaction(sending, self.bot.user)
        await self._mark(message, self.bot.create_emoji_str("s_gch_sended", 653161518195539975))

    def _payload(self, message, user):
        """ほかのサーバーに送る内容。転送された投稿は、その中身を送る"""
        source = self._source(message)
        files = sendable(source.attachments)
        body = message.clean_content if source is message else ut.plain_mentions(source.content, message.guild)
        return Payload(
            webhook_name(f"[{self._badges(message.author, user)}]{user['gnick'] or message.author.display_name}"),
            ut.icon_url(message.author),
            ut.valid_color(user["gcolor"]), ut.cut(body, CONTENT_LIMIT), sticker=next(iter(source.stickers), None),
            notes=self._links("大きすぎて送れなかった添付ファイル", [
                attachment for attachment in source.attachments if attachment not in files]),
            embeds=source.embeds[:MAX_EMBEDS])

    @staticmethod
    def _source(message):
        return message.message_snapshots[0] if message.message_snapshots else message

    async def _decorate(self, payload, message, user):
        """返信元と署名を付ける"""
        if user["gchat-sign"]:
            sign = ut.cut(plain_name(user["gchat-sign"]).replace("\n", " "), SIGN_LIMIT)
            payload = payload._replace(notes=(*payload.notes, sign))
        if message.type == discord.MessageType.reply:
            payload = payload._replace(quote=await self._quote(message))
        return payload

    @staticmethod
    def _links(reason, attachments):
        """ファイルのまま送れない添付の案内"""
        if not attachments:
            return []
        links = ut.join_within((
            f"[{plain(ut.cut(attachment.filename, FILE_NAME_LIMIT))}](<{attachment.url}>) "
            for attachment in attachments), LINKS_LIMIT, "など").strip()
        return [f"{reason}:{links}", "リンク先の安全性は、チーム☆思惟奈ちゃんでは保証できません。自己責任で開いてください。"]

    async def _attach(self, payload, message):
        files, failed = await read_files(sendable(self._source(message).attachments))
        return payload._replace(files=files, notes=(*self._links("送れなかった添付ファイル", failed), *payload.notes))

    async def _quote(self, message):
        reference = message.reference
        original = reference.cached_message
        if original is None:
            try:
                channel = await self.bot.find_channel(reference.channel_id)
                original = await channel.fetch_message(reference.message_id)
            except REQUEST_ERRORS:
                return REPLY_NOT_FOUND
        if "cu:on_msg" in self.bot.features_of(original.author.id):
            return REPLY_NOT_FOUND
        body = body_of(original)
        if message.author.id not in self.bot.team_sina:
            check_quote(body)
        name = plain_name(original.author.display_name)
        return Quote(f"{name}のメッセージ{REPLY_SUFFIX}", ut.cut(body, QUOTE_LIMIT) or "(本文なし)")

    def _badges(self, author, user):
        badges = (
            (author.id in self.bot.team_sina, "🌠"), (user["sinapartner"], "💠"), (author.id in self.bot.partners, "🔗"),
            (user["gmod"], "🔧"), (user["premium_subscriber"], "🎫"), (user["gstar"], "🌟"),
            (author.id in ids.MUSIC_SUPPORTERS, "🎶"))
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
        user = await self.bot.settings.ensure_user(message.author)
        if user["gban"] == 1:
            return
        payload = self._payload(message, user)
        connection = await self.chat.connection(message.channel.id)
        if connection is None or not await self._is_unchecked(connection):
            try:
                content_checker(self.bot, message)
                payload = await self._decorate(payload, message, user)
            except MaliciousInputError:
                await self._refuse(message, NOT_EDITED)
                return
        await self.chat.edit(post, payload)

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
        if connection is None:
            return
        try:
            webhooks = await channel.webhooks()
        except discord.Forbidden:
            return
        if connection["wh_id"] not in [webhook.id for webhook in webhooks]:
            await self.chat.disconnect(channel.id)


async def setup(bot):
    await bot.add_cog(GlobalChat(bot))

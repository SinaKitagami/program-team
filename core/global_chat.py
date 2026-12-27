import asyncio
import hashlib
import hmac
import io
import json
import logging
import os
import re
import time
from collections.abc import Sequence
from typing import NamedTuple

import aiohttp
import discord

from core import ids, ui
from core import util as ut
from core.card import plain_name
from core.errors import REQUEST_ERRORS

logger = logging.getLogger("sina.global_chat")

NAME_KEY_LENGTH = 48
CACHE_SECONDS = 300
SKIP_SECONDS = 600
READ_TRIES = 3
MAX_FAILURES = 5
FAILURE_SECONDS = 600
UNKNOWN_WEBHOOK = 10015
WEBHOOK_NAME = "sina_gchat_webhook"
MAX_FETCHES = 5
HASH_PREFIX = "scrypt$"
LOOKALIKES = str.maketrans({"i": "і", "I": "І", "y": "у", "Y": "У"})

CONTENT_LIMIT = 2000
NAME_LIMIT = 80
SHORT_QUOTE = 200
MARGIN = 100
QUOTED_BYTES = 9500
BODY_ID = 1000
URL = re.compile(r"https?://\S+")
REPLY_SUFFIX = "への返信"
DECORATION = re.compile(rf"\A> \*\*[^\n]*{REPLY_SUFFIX}\*\*\n(?:> [^\n]*\n?)*|(?:^-# [^\n]*\n?)+\Z", re.MULTILINE)


class Seen(NamedTuple):
    text: str
    files: int


class Quote(NamedTuple):
    title: str
    text: str


class Payload(NamedTuple):
    """ほかのサーバーに送る1件。飾りの無い投稿は普通の投稿のまま送り、返信元や署名があれば1枚のカードにする。

    カードではリンクの中身とファイルが表示されないので、それらがあるときは文章に書き足す
    """

    name: str
    avatar_url: str
    color: int
    body: str
    quote: Quote | None = None
    sticker: discord.StickerItem | None = None
    notes: Sequence = ()
    embeds: Sequence = ()
    files: Sequence = ()

    def __bool__(self):
        return bool(self.body or self.embeds or self.files or self._is_decorated)

    @property
    def _is_decorated(self):
        return bool(self.quote or self.sticker or self.notes)

    @property
    def is_card(self):
        if not self._is_decorated or self.embeds or self.files:
            return False
        return not URL.search(self.body) or len(self._text(self.body)) > CONTENT_LIMIT

    @property
    def content(self):
        """カードにしないときの文章。返信元のリンクは、中身が表示されないようにする"""
        room = max(1, CONTENT_LIMIT - len(self._text("")) - 1)
        return ut.cut(self._text(ut.cut(self.body, room) if self._is_decorated else self.body), CONTENT_LIMIT)

    def _text(self, body):
        parts = []
        if self.quote:
            quoted = URL.sub(r"<\g<0>>", ut.cut(self.quote.text, SHORT_QUOTE)).replace("\n", "\n> ")
            parts.append(f"> **{self.quote.title}**\n> {quoted}")
        parts.append(body)
        if self.sticker:
            parts.append(f"[スタンプ:{plain_name(self.sticker.name)}]({self.sticker.url})")
        parts += [f"-# {note}" for note in self.notes]
        return "\n".join(filter(None, parts))

    def view(self):
        parts = []
        if self.quote:
            others = (self.quote.title, self.body, *self.notes, self.sticker.name if self.sticker else "")
            quoted = ut.cut(self.quote.text, ui.TEXT_LIMIT - MARGIN - sum(map(len, others)))
            quoted = ui.cut_bytes(quoted, QUOTED_BYTES - sum(len(text.encode()) for text in others))
            parts += [discord.ui.TextDisplay(f"**{self.quote.title}**\n{quoted}"), discord.ui.Separator()]
        if self.body:
            parts.append(discord.ui.TextDisplay(self.body, id=BODY_ID))
        if self.sticker:
            parts.append(discord.ui.TextDisplay(f"スタンプ:{plain_name(self.sticker.name)}"))
            if self.sticker.format is not discord.StickerFormatType.lottie:
                parts.append(discord.ui.MediaGallery(discord.MediaGalleryItem(self.sticker.url)))
        parts += [discord.ui.TextDisplay(f"-# {note}") for note in self.notes]
        return ui.Layout(timeout=None).add_item(
            discord.ui.Container(*parts, accent_colour=self.color or None))


def body_of(message):
    """投稿の文章。グローバルチャットで届いた投稿なら、返信元や署名を除いて書いた人の文章だけにする"""
    if not message.webhook_id:
        return message.clean_content
    for container in message.components:
        for part in getattr(container, "children", ()):
            if part.id == BODY_ID:
                return part.content
    return DECORATION.sub("", message.clean_content).strip()


def _digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()


def hash_password(password):
    salt = os.urandom(16)
    return f"{HASH_PREFIX}{salt.hex()}${_digest(password, salt)}"


def is_password(password, stored):
    _name, salt, digest = stored.split("$")
    return hmac.compare_digest(_digest(password, bytes.fromhex(salt)), digest)


def webhook_name(name):
    """Webhookの名前に使えない単語を、見た目の似た文字に置き換える"""
    for word in ("discord", "clyde"):
        while (start := name.lower().find(word)) >= 0:
            end = start + len(word)
            name = name[:start] + name[start:end].translate(LOOKALIKES) + name[end:]
    return name[:NAME_LIMIT]


async def read_files(attachments):
    """添付を1回だけ読む。読めなかったものは2つ目に返す"""
    files, failed = [], []
    for attachment in attachments:
        try:
            files.append((await attachment.read(), attachment))
        except (discord.HTTPException, aiohttp.ClientError, OSError):
            failed.append(attachment)
    return files, failed


class GlobalChat:
    """グローバルチャットの接続先と、送った投稿の記録"""

    def __init__(self, bot):
        self.bot = bot
        self.db = bot.cursor
        self._connections = {}
        self._loaded_at = None
        self._webhooks = {}
        self._fetching = asyncio.Semaphore(MAX_FETCHES)
        self._skipped = {}
        self._failures = {}

    def can_try(self, key):
        """パスワードを何度も間違えていないか。keyは、人と接続先の組"""
        now = time.monotonic()
        self._failures = {
            found: recent for found, times in self._failures.items()
            if (recent := [moment for moment in times if now - moment < FAILURE_SECONDS])}
        return len(self._failures.get(key, ())) < MAX_FAILURES

    def count_failure(self, key):
        self._failures.setdefault(key, []).append(time.monotonic())

    def forget_failures(self, key):
        self._failures.pop(key, None)

    def forget(self):
        self._loaded_at = None

    async def connection(self, channel_id):
        """チャンネルの接続の行。つながっていなければNone"""
        if self._loaded_at is None or time.monotonic() - self._loaded_at > CACHE_SECONDS:
            loaded_at = time.monotonic()
            self._loaded_at = loaded_at
            try:
                rows = await self.db.fetchall("SELECT * FROM gchat_cinfo")
            except Exception:
                self._loaded_at = None
                raise
            self._connections = {row["id"]: row for row in rows}
        return self._connections.get(channel_id)

    async def network(self, name):
        """接続先の行。大文字と小文字など、DBが同じとみなす名前でも見つかる"""
        return await self.db.fetchone("SELECT * FROM gchat_clist WHERE name = %s", (name,))

    async def has_same_key(self, name):
        """DBが重複とみなす名前があるか"""
        return await self.db.fetchone(
            "SELECT name FROM gchat_clist WHERE LEFT(name, %s) = LEFT(%s, %s)",
            (NAME_KEY_LENGTH, name, NAME_KEY_LENGTH)) is not None

    async def members(self, name):
        return await self.db.fetchall("SELECT * FROM gchat_cinfo WHERE connected_to = %s", (name,))

    async def connect(self, channel, name):
        """今ある接続先につなぐ。すでにつながっていたときはFalseを返す"""
        webhook = await channel.create_webhook(
            name=WEBHOOK_NAME, reason=f"思惟奈ちゃんグローバルチャット:{name}への接続が行われたため")
        added = 0
        try:
            added = await self.db.execute(
                "INSERT IGNORE INTO gchat_cinfo (id, connected_to, wh_id) VALUES (%s, %s, %s)",
                (channel.id, name, webhook.id))
        finally:
            self.forget()
            if not added:
                await self._undo(webhook)
        return bool(added)

    async def create(self, channel, name, password):
        """接続先を作ってつなぐ。途中で失敗したら、作ったものを消す"""
        reason = f"思惟奈ちゃんグローバルチャット:{name}の作成が行われたため"
        hashed = await asyncio.to_thread(hash_password, password) if password else None
        made = []
        try:
            webhook = await channel.create_webhook(name=WEBHOOK_NAME, reason=reason)
            made.append(webhook)
            category = await self.bot.find_channel(ids.GLOBAL_CHAT_CATEGORY)
            manage_channel = await category.create_text_channel(name=f"gch_{name}", topic=f"接続先名:`{name}`")
            made.append(manage_channel)
            manage_webhook = await manage_channel.create_webhook(name=WEBHOOK_NAME, reason=reason)
            async with self.db.transaction() as cursor:
                await cursor.execute("INSERT INTO gchat_clist (name, pass) VALUES (%s, %s)", (name, hashed))
                await cursor.executemany(
                    "INSERT INTO gchat_cinfo (id, connected_to, wh_id) VALUES (%s, %s, %s)",
                    [(channel.id, name, webhook.id), (manage_channel.id, name, manage_webhook.id)])
        except BaseException:
            for target in reversed(made):
                await self._undo(target)
            raise
        finally:
            self.forget()

    async def _undo(self, target):
        try:
            await target.delete()
        except REQUEST_ERRORS:
            logger.warning("接続に失敗した後の%rを消せなかった", target)

    async def disconnect(self, channel_id):
        await self.db.execute("DELETE FROM gchat_cinfo WHERE id = %s", (channel_id,))
        self.forget()

    async def _webhook(self, webhook_id):
        """まとめて取ると、Discordの送信の制限でほかの操作も待たされるので、同時に取る数を絞る"""
        if webhook_id in self._webhooks:
            return self._webhooks[webhook_id]
        async with self._fetching:
            return await self._fetch(webhook_id)

    async def _fetch(self, webhook_id):
        if webhook_id in self._webhooks:
            return self._webhooks[webhook_id]
        if self._skipped.get(webhook_id, 0) > time.monotonic():
            return None
        try:
            webhook = await self.bot.fetch_webhook(webhook_id)
        except discord.NotFound:
            await self._disconnect_webhook(webhook_id)
            return None
        except discord.Forbidden:
            if await self._has_left(webhook_id):
                await self._disconnect_webhook(webhook_id)
            else:
                self._skipped[webhook_id] = time.monotonic() + SKIP_SECONDS
            return None
        self._webhooks[webhook_id] = webhook
        return webhook

    async def _has_left(self, webhook_id):
        """Webhookのあるサーバーから、Botが抜けているか"""
        row = await self.db.fetchone("SELECT id FROM gchat_cinfo WHERE wh_id = %s", (webhook_id,))
        if row is None or self.bot.get_channel(row["id"]) or any(guild.unavailable for guild in self.bot.guilds):
            return False
        try:
            await self.bot.fetch_channel(row["id"])
        except (discord.NotFound, discord.Forbidden):
            return True
        return False

    async def _disconnect_webhook(self, webhook_id):
        self._webhooks.pop(webhook_id, None)
        await self.db.execute("DELETE FROM gchat_cinfo WHERE wh_id = %s", (webhook_id,))
        self.forget()

    async def _call(self, webhook_id, action):
        """接続先1つに送る。失敗してもほかの接続先は続ける"""
        try:
            webhook = await self._webhook(webhook_id)
            return None if webhook is None else await action(webhook)
        except discord.NotFound as error:
            if error.code == UNKNOWN_WEBHOOK:
                await self._disconnect_webhook(webhook_id)
        except Exception as error:
            logger.warning("Webhook %sへの送信に失敗した: %r", webhook_id, error)
        return None

    async def send(self, connection, payload):
        """同じ接続先の、ほかのチャンネルへ送る。送れた投稿の[Webhook, 投稿]を返す"""
        async def post(webhook):
            files = [
                discord.File(
                    io.BytesIO(data), filename=attachment.filename, spoiler=attachment.is_spoiler(),
                    description=attachment.description)
                for data, attachment in payload.files]
            shown = {"view": payload.view()} if payload.is_card else {
                "content": payload.content, "embeds": payload.embeds, "files": files}
            return await webhook.send(
                wait=True, username=payload.name, avatar_url=payload.avatar_url,
                allowed_mentions=discord.AllowedMentions.none(), **shown)

        targets = [row["wh_id"] for row in await self.members(connection["connected_to"])
                   if row["id"] != connection["id"]]
        sent = await asyncio.gather(*(self._call(webhook_id, post) for webhook_id in targets))
        return [[message.webhook_id, message.id] for message in sent if message is not None]

    async def record(self, message, copies):
        async with self.db.transaction() as cursor:
            await cursor.execute(
                "INSERT INTO gchat_pinfo (id, allids, author_id, guild_id) VALUES (%s, %s, %s, %s)",
                (message.id, json.dumps(copies), message.author.id, message.guild.id))
            if copies:
                await cursor.executemany(
                    "INSERT INTO gchat_copies (id, post_id) VALUES (%s, %s)",
                    [(copy_id, message.id) for _webhook_id, copy_id in copies])

    async def post(self, message_id):
        """元の投稿の記録"""
        return await self.db.fetchone("SELECT * FROM gchat_pinfo WHERE id = %s", (message_id,))

    async def find_post(self, message_id):
        """元の投稿か、ほかのサーバーに送られた投稿のIDから探す"""
        return await self.post(message_id) or await self.db.fetchone(
            "SELECT p.* FROM gchat_copies c JOIN gchat_pinfo p ON p.id = c.post_id WHERE c.id = %s", (message_id,))

    async def read(self, post):
        """ほかのサーバーに送った投稿の、今の中身。どれも読めなければNone"""
        for webhook_id, copy_id in json.loads(post["allids"])[:READ_TRIES]:
            message = await self._call(
                webhook_id, lambda webhook, copy_id=copy_id: webhook.fetch_message(copy_id))
            if message is not None:
                return Seen(body_of(message), len(message.attachments))
        return None

    async def edit(self, post, payload):
        """ほかのサーバーに送った投稿を書き換える。カードと普通の投稿は、互いに変えられない"""
        async def change(webhook, copy_id):
            sent = await webhook.fetch_message(copy_id)
            shown = {"view": payload.view()} if sent.flags.components_v2 else {"content": payload.content}
            await webhook.edit_message(copy_id, allowed_mentions=discord.AllowedMentions.none(), **shown)

        await asyncio.gather(*(
            self._call(webhook_id, lambda webhook, copy_id=copy_id: change(webhook, copy_id))
            for webhook_id, copy_id in json.loads(post["allids"])))

    async def delete(self, post, *, keep_managed=False):
        """ほかのサーバーに送った投稿を消す。keep_managedのときは運営用のサーバーに残す"""
        async def remove(webhook, copy_id):
            if not (keep_managed and webhook.guild_id == ids.TEAM_GUILD):
                await webhook.delete_message(copy_id)

        await asyncio.gather(*(
            self._call(webhook_id, lambda webhook, copy_id=copy_id: remove(webhook, copy_id))
            for webhook_id, copy_id in json.loads(post["allids"])))

    async def clean(self, before):
        before_id = discord.utils.time_snowflake(before)
        await self.db.execute("DELETE FROM gchat_pinfo WHERE id < %s", (before_id,))
        await self.db.execute("DELETE FROM gchat_copies WHERE id < %s", (before_id,))

    async def protect_passwords(self):
        """以前の形で保存されたパスワードを、今の形に置き換える"""
        rows = await self.db.fetchall(
            "SELECT name, pass FROM gchat_clist WHERE pass <> '' AND pass NOT LIKE %s", (f"{HASH_PREFIX}%",))
        for row in rows:
            hashed = await asyncio.to_thread(hash_password, row["pass"])
            await self.db.execute(
                "UPDATE gchat_clist SET pass = %s WHERE name = %s AND pass = %s", (hashed, row["name"], row["pass"]))
        category = self.bot.get_channel(ids.GLOBAL_CHAT_CATEGORY)
        for channel in category.text_channels if category else ():
            topic, separator, _password = (channel.topic or "").partition(",接続パスワード:")
            if separator:
                await channel.edit(topic=topic)

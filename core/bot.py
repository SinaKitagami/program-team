import asyncio
import datetime
import logging
import os
import time
from itertools import cycle
from pathlib import Path
from typing import Any, cast

import aiohttp
import config
import discord
from discord import app_commands
from discord.ext import commands, tasks

from core import errors, features, ids, messages, partners, slash, ui
from core import util as ut
from core.card import Card, plain
from core.db import Database
from core.global_chat import GlobalChat
from core.outbound import proxy
from core.settings import Settings
from core.youtube import VideoSearch
from metrics import (
    BOT_COMMAND_ERRORS_TOTAL,
    BOT_COMMAND_LATENCY_SECONDS,
    BOT_COMMANDS_TOTAL,
    BOT_GUILD_COUNT,
    BOT_LATENCY_SECONDS,
    BOT_READY,
    BOT_SHARD_COUNT,
)

MAINTENANCE_FLAG = Path(__file__).resolve().parents[1] / "maintenance.flag"
BASE_COGS = ("ping", "invites")
COGS = (
    "settings", "server_tools", "misc", "poll", "search", "games", "fortune",
    "mee6", "symmetry", "bottle_mail", "auth_wizard", "role_panel",
    "reminder", "activity_roles", "web_api", "terms",
    "pjsekai", "spoiler", "message_info", "global_chat", "shortcut",
    "levels", "music", "information", "help", "guild_log", "operations.global_chat",
    "operations.support", "operations.system", "operations.console", "operations.menu",
    "admin_api",
)
USER_SECONDS = 3600
MAX_OUTSIDERS = 10000
SYNC_WAITS = (5, 30, 0)
LAUNCHER = 4
LAUNCHER_KEYS = (
    "id", "type", "name", "name_localizations", "description", "description_localizations", "handler", "contexts",
    "integration_types", "default_member_permissions", "nsfw")
UNLOGGED_COMMANDS = {"tos_guide", "how_to_remove_my_data"}
PRESSES = (discord.InteractionType.component, discord.InteractionType.modal_submit)
PRESSED_SECONDS = 60
MAX_PRESSED = 1000
BOOTING = "思惟奈ちゃんは起動したばかりで、まだ準備中です。少し待ってから、もう一度お試しください。"
ABANDONED = "この画面は、もう使えません。もう一度コマンドを実行してください。"
ABANDONED_FORM = "思惟奈ちゃんの再起動などのため、入力した内容を受け取れませんでした。もう一度コマンドを実行してください。"
STATUSES = (
    "ヘルプ:/help",
    "アイコン:しおさばきゅーさん",
    "サーバー数:{0}/ユーザー数:{1}",
    "シャード番号:{2}",
    "作成:チーム☆思惟奈ちゃん",
)


def bot_intents():
    intents = discord.Intents.default()
    intents.typing = False
    intents.members = True
    intents.presences = True
    intents.message_content = True
    return intents


class SinaTree(app_commands.CommandTree["SinaBot"]):
    async def interaction_check(self, interaction, /):
        if not self.client.is_paused_for(interaction.user):
            return True
        if interaction.type is discord.InteractionType.autocomplete:
            await interaction.response.autocomplete([])
        else:
            await ui.tell(interaction, errors.MAINTENANCE)
        return False

    async def on_error(self, interaction, error, /):
        command = interaction.command
        if command is None:
            self.client.logger.warning("登録の古いコマンドが使われた: %s", error)
            if interaction.type is not discord.InteractionType.autocomplete:
                await errors.tell_outdated(slash.Context(interaction), None if self.client.is_prepared else BOOTING)
            return
        if interaction.type is discord.InteractionType.autocomplete:
            self.client.logger.warning("%sの候補を出せなかった", command.qualified_name, exc_info=error)
            return
        is_menu = isinstance(command, app_commands.ContextMenu)
        if not is_menu:
            BOT_COMMAND_ERRORS_TOTAL.labels(
                command=command.qualified_name, type="slash", error_type=type(error).__name__).inc()
        ctx = slash.Context(interaction, private=is_menu)
        await errors.report(
            self.client, error, command_name=command.qualified_name, guild=ctx.guild, user=ctx.author,
            send=ctx.fail)


class SinaBot(commands.AutoShardedBot):
    logger = logging.getLogger("sina")
    create_emoji_str = staticmethod(ut.create_emoji_str)

    def __init__(self):
        super().__init__(
            command_prefix=(), help_command=None, tree_cls=SinaTree, status=discord.Status.invisible,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False), intents=bot_intents(),
            owner_ids=ids.OWNERS)
        self.team_sina = config.team_sina
        self.features = config.sp_features
        self.partners = partners.written(config)
        self.NAPI_TOKEN = config.NAPI_TOKEN
        self.GAPI_TOKEN = config.GAPI_TOKEN
        self.maintenance = os.path.exists(MAINTENANCE_FLAG)
        self.ec = 0x42bcf4
        self.StartTime = datetime.datetime.now(datetime.UTC)

        self.session = None
        self.cursor = Database(
            host=config.DB_HOST, user=config.DB_USER, password=config.DB_PW, db=config.DB_NAME)
        self.settings = Settings(self.cursor)
        self.global_chat = GlobalChat(self)
        self.videos = VideoSearch(config.GAPI_TOKEN)
        self.players = {}
        self.command_ids = {}
        self._outsiders = {}

        self._statuses = cycle(STATUSES)
        self._cogs_loaded = False
        self.is_prepared = False
        self._pressed = {}

    async def start_services(self):
        self.session = aiohttp.ClientSession()
        await proxy.start()
        for name in BASE_COGS:
            await self.load_extension(f"cogs.{name}")

    async def close(self):
        try:
            await super().close()
        finally:
            if self.session is not None:
                await self.session.close()
            await proxy.close()
            await self.cursor.close()

    def is_paused_for(self, user):
        """メンテナンス中で、運営ではない人か"""
        return self.maintenance and user.id not in self.team_sina and user.id not in self.owner_ids

    def switch_maintenance(self, is_on):
        """メンテナンスを始めるか終える。再起動の後も続くように、始めている間は印のファイルを置く。置き換えられたかを返す"""
        self.maintenance = is_on
        try:
            if is_on:
                MAINTENANCE_FLAG.touch()
            else:
                MAINTENANCE_FLAG.unlink(missing_ok=True)
        except OSError:
            self.logger.exception("メンテナンスの印のファイルを変えられなかった")
            return False
        return True

    def features_of(self, target_id):
        return self.features.get(target_id, [])

    async def find_channel(self, channel_id):
        return self.get_channel(channel_id) or await self.fetch_channel(channel_id)

    async def find_user(self, user_id):
        """いなければNone。サーバーにいない人は、Discordに問い合わせた結果を1時間使い回す"""
        user = self.get_user(user_id)
        if user:
            return user
        expires, user = self._outsiders.get(user_id, (0, None))
        if expires < time.monotonic():
            try:
                user = await self.fetch_user(user_id)
            except discord.NotFound:
                user = None
            if len(self._outsiders) >= MAX_OUTSIDERS:
                self._outsiders.clear()
            self._outsiders[user_id] = (time.monotonic() + USER_SECONDS, user)
        return user

    def shares_guild(self, *user_ids):
        return any(all(guild.get_member(user_id) for user_id in user_ids) for guild in self.guilds)

    async def can_use_online(self, user):
        row = await self.settings.users.get(user.id)
        return bool(row and row["online_agreed"])

    def add_command(self, command, /):
        """投稿から動くコマンドは作れない。core.slashのcommandを使う"""
        raise TypeError(f"{command.name}はスラッシュコマンドで作る")

    async def process_commands(self, message, /):
        """投稿からは、コマンドを動かさない"""

    async def sync_commands(self):
        """コマンドを登録し直す。Discordが作る、アクティビティの起動用コマンドは残す"""
        application_id = cast(int, self.application_id)
        existing = await self.http.get_global_commands(application_id)
        launchers = [
            {key: value for key, value in command.items() if key in LAUNCHER_KEYS}
            for command in existing if command.get("type") == LAUNCHER]
        payload = [command.to_dict(self.tree) for command in self.tree.get_commands()] + launchers
        registered = await self.http.bulk_upsert_global_commands(application_id, payload=payload)
        self.command_ids = {command["name"]: int(command["id"]) for command in registered}

    def mention(self, command):
        """押すと入力欄に入る、コマンドへのリンク"""
        command_id = self.command_ids.get((command.root_parent or command).name)
        return f"</{command.qualified_name}:{command_id}>" if command_id else f"`/{command.qualified_name}`"

    def mention_name(self, name):
        """名前で指定した、サブコマンドの無いコマンドかグループの中のコマンドへのリンク"""
        command: Any = self.tree.get_command(name.split()[0])
        if command is None:
            return f"`/{name}`"
        for part in name.split()[1:]:
            command = command.get_command(part)
        return self.mention(command)

    async def on_ready(self):
        self.logger.info("%s(%s)としてログインした", self.user, self.user and self.user.id)
        if self.maintenance:
            self.logger.warning("メンテナンス中。運営だけが使える")
        for loop in (self.rotate_status, self.update_metrics):
            if not loop.is_running():
                loop.start()
        if self._cogs_loaded:
            return
        self._cogs_loaded = True
        await self._load_features()
        await self._load_partners()
        failed = await self._load_cogs()
        self.is_prepared = True
        problem = await self._sync_at_boot()
        try:
            await self._report_boot(failed, problem)
        except errors.REQUEST_ERRORS:
            self.logger.exception("起動の通知を送れなかった")

    async def _sync_at_boot(self):
        """登録できなくても、前に登録したコマンドで動かし続ける。できなかった理由を返す"""
        problem = None
        for wait in SYNC_WAITS:
            try:
                await self.sync_commands()
                return None
            except errors.REQUEST_ERRORS as error:
                self.logger.exception("コマンドを登録できなかった")
                problem = error
                await asyncio.sleep(wait)
        return problem

    async def _load_features(self):
        """読めなければ、config.pyの内容のまま動かす"""
        try:
            self.features = await features.load(self.cursor, config.sp_features)
        except Exception:
            self.logger.exception("featuresをDBから読めなかった")

    async def _load_partners(self):
        """読めなければ、config.pyの内容のまま動かす"""
        try:
            self.partners = await partners.load(self.cursor, partners.written(config))
        except Exception:
            self.logger.exception("パートナーをDBから読めなかった")

    async def _load_cogs(self):
        failed = []
        for name in COGS:
            try:
                await self.load_extension(f"cogs.{name}")
            except Exception:
                self.logger.exception("cogs.%sを読み込めなかった", name)
                failed.append(name)
        return failed

    async def _report_boot(self, failed, problem):
        channel = await self.find_channel(ids.BOOT_LOG)
        card = Card("起動時インフォメーション", self.ec)
        card.description = (
            f"{self.create_emoji_str('s_online', 653161518531215390)}on_ready!\n"
            f"シャードID:{','.join(str(shard_id) for shard_id in self.shards)}\n"
            f"シャード内認識ユーザー数:{len(self.users)}\nシャード内認識サーバー数:{len(self.guilds)}\n"
            f"シャード内認識チャンネル数:{sum(1 for _ in self.get_all_channels())}\n"
            f"discord.py ver_{discord.__version__}")
        if failed:
            card.add_field("読み込みに失敗したCog", ", ".join(f"`{name}`" for name in failed))
        if problem:
            card.add_field("コマンドの登録に失敗", f"`{ut.cut(str(problem), 500)}`。`/manage`から、もう一度登録してください。")
        await card.send(channel)

    @tasks.loop(minutes=20)
    async def rotate_status(self):
        status = next(self._statuses)
        for shard_id in self.shards:
            await self.change_presence(shard_id=shard_id, status=discord.Status.online, activity=discord.Game(
                name=status.format(len(self.guilds), len(self.users), shard_id)))

    @tasks.loop(seconds=15)
    async def update_metrics(self):
        BOT_READY.set(1 if self.is_ready() else 0)
        BOT_GUILD_COUNT.set(len(self.guilds))
        BOT_LATENCY_SECONDS.set(self.latency)
        BOT_SHARD_COUNT.set(self.shard_count or 1)

    async def on_message(self, message):
        if message.guild is None or message.webhook_id or message.author == self.user:
            return
        if any("cu:on_msg" in self.features_of(target) for target in (message.author.id, message.guild.id)):
            return
        await messages.handle(self, message)

    async def log_command(self, kind, name, user, guild, channel, created_at, *, target=None):
        if name in UNLOGGED_COMMANDS:
            return
        card = Card(f"{kind}コマンド:{name}の実行", self.ec, icon=ut.icon_url(user)).stamp(created_at)
        card.add_field("実行者", f"{plain(str(user))}({user.id})")
        card.add_field("実行サーバー", f"{plain(guild.name)}({guild.id})" if guild else "DM/グループDMでの実行")
        card.add_field("実行チャンネル", plain(getattr(channel, "name", None) or "DMでの実行"))
        if target is not None:
            card.add_field("対象", target)
        await card.send(await self.find_channel(ids.COMMAND_LOG))

    async def log_error(self, command_name, trace, user, guild):
        """想定していない失敗を運営用のチャンネルに残し、その投稿を返す"""
        card = Card("エラーログ", self.ec).stamp()
        card.description = f"コマンド:`{command_name}`\n```py\n{trace}```"
        card.add_field("サーバー", f"{plain(guild.name)}({guild.id})" if guild else "DMかグループDMでの実行")
        card.add_field("実行メンバー", f"{plain(user.name)}({user.id})")
        return await card.send(await self.find_channel(ids.ERROR_LOG))

    def dispatch(self, event_name, /, *args, **kwargs):
        """部品と入力画面を今も待っているかは、押されたときの処理が画面を閉じる前の、ここでしか分からない"""
        if event_name == "interaction" and args[0].type in PRESSES:
            args[0].extras["is_abandoned"] = not self._is_waited(args[0])
        super().dispatch(event_name, *args, **kwargs)

    async def on_interaction(self, interaction):
        if interaction.extras.get("is_abandoned"):
            await self._answer_abandoned(interaction)
        if interaction.type is discord.InteractionType.application_command and interaction.command:
            await self.log_command(
                "スラッシュ", interaction.command.qualified_name, interaction.user, interaction.guild,
                interaction.channel, interaction.created_at)

    def _is_waited(self, interaction):
        """押された部品か入力画面を、今も待っているか"""
        store, custom_id = self._connection._view_store, interaction.data["custom_id"]
        if interaction.type is discord.InteractionType.modal_submit:
            return custom_id in store._modals
        message_id, key = interaction.message.id, (interaction.data["component_type"], custom_id)
        found = any(key in store._views.get(place, {}) for place in (message_id, None)) or any(
            pattern.fullmatch(custom_id) for pattern in store._dynamic_items)
        if found:
            if len(self._pressed) >= MAX_PRESSED:
                self._pressed.clear()
            self._pressed[message_id] = time.monotonic()
        return found

    def _is_pressed_again(self, interaction):
        """操作したばかりの投稿か。続けて押すと、2回目は描き直す前のボタンになり、もう待っていない"""
        return interaction.type is discord.InteractionType.component and (
            time.monotonic() - self._pressed.get(interaction.message.id, -PRESSED_SECONDS) < PRESSED_SECONDS)

    async def _answer_abandoned(self, interaction):
        """再起動などで動かなくなった画面を操作した人に、開き直すように伝える"""
        try:
            if self._is_pressed_again(interaction):
                await interaction.response.defer()
            elif not self.is_prepared:
                await ui.tell(interaction, BOOTING)
            else:
                await ui.tell(interaction, (
                    ABANDONED if interaction.type is discord.InteractionType.component else ABANDONED_FORM))
        except errors.REQUEST_ERRORS:
            self.logger.warning("動かなくなった画面を操作した人に案内できなかった", exc_info=True)

    async def on_app_command_completion(self, interaction, command):
        started_at = interaction.extras.get("started_at")
        if started_at is not None:
            labels = {"command": command.qualified_name, "type": "slash"}
            BOT_COMMANDS_TOTAL.labels(**labels).inc()
            BOT_COMMAND_LATENCY_SECONDS.labels(**labels).observe(time.monotonic() - started_at)


def stop_on_signal(bot, *signals):
    """systemdからの停止でも、後片付けをしてから終わる"""
    loop = asyncio.get_running_loop()
    for number in signals:
        loop.add_signal_handler(number, lambda: loop.create_task(bot.close()))

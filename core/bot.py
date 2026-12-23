import asyncio
import datetime
import logging
import time
from itertools import cycle

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands, tasks

import config
import m10s_util as ut
from apple_util import AppleUtil
from core import errors, messages, slash
from core.db import Database
from core.global_chat import GlobalChat
from core.outbound import proxy
from core.settings import Settings
from l10n import TranslateHandler
from metrics import (
    BOT_COMMAND_ERRORS_TOTAL,
    BOT_COMMAND_LATENCY_SECONDS,
    BOT_COMMANDS_TOTAL,
    BOT_GUILD_COUNT,
    BOT_LATENCY_SECONDS,
    BOT_READY,
    BOT_SHARD_COUNT,
)

BASE_COGS = ("apple_misc", "apple_invite")
COGS = (
    "m10s_settings", "m10s_manage", "m10s_other", "m10s_poll", "m10s_search", "m10s_games", "m10s_fortune",
    "nekok500_mee6", "pf9_symmetry", "m10s_bmail", "m10s_auth_wiz", "m10s_role_panel",
    "m10s_reminder", "m10s_set_activity_roles", "m10s_api", "m10s_tos_guide",
    "slash.pjsekai_music_select", "slash.mini_features", "slash.m10s_messageinfo", "m10s_re_gchat", "m10s_quick_cmd",
    "m10s_levels", "m10s_music", "info_check", "m10s_help", "m10s_guild_log", "operations.global_chat",
    "operations.support", "operations.system", "operations.console", "operations.menu",
)
USER_SECONDS = 3600
LAUNCHER = 4
LAUNCHER_KEYS = (
    "id", "type", "name", "name_localizations", "description", "description_localizations", "handler", "contexts",
    "integration_types", "default_member_permissions", "nsfw")
COMMAND_LOG_CHANNEL = 693048961107230811
BOOT_LOG_CHANNEL = 595526013031546890
UNLOGGED_COMMANDS = {"tos_guide", "how_to_remove_my_data"}
STATUSES = (
    "ヘルプ:/help",
    "アイコン:しおさばきゅーさん",
    "サーバー数:{0}/ユーザー数:{1}",
    "シャード番号:{2}",
    "作成:チーム☆思惟奈ちゃん",
    "help:/help",
    "icon:しおさばきゅー",
    "{0}guilds/{1}users",
    "shard id:{2}",
    "created by team-sina",
)


def bot_intents():
    intents = discord.Intents.default()
    intents.typing = False
    intents.members = True
    intents.presences = True
    intents.message_content = True
    return intents


class SinaTree(app_commands.CommandTree):
    async def on_error(self, interaction, error, /):
        command = interaction.command
        if command is None:
            self.client.logger.warning("登録の古いコマンドが使われた: %s", error)
            return
        is_menu = isinstance(command, app_commands.ContextMenu)
        if not is_menu:
            BOT_COMMAND_ERRORS_TOTAL.labels(
                command=command.qualified_name, type="slash", error_type=type(error).__name__).inc()
        ctx = slash.Context(interaction, private=is_menu)
        await errors.report(
            self.client, error, command_name=command.qualified_name, guild=ctx.guild, user=ctx.author,
            translate=ctx._, send=ctx.fail)


class SinaBot(commands.AutoShardedBot):
    logger = logging.getLogger("sina")
    create_emoji_str = staticmethod(ut.create_emoji_str)

    def __init__(self):
        super().__init__(
            command_prefix=(), help_command=None, tree_cls=SinaTree, status=discord.Status.invisible,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False), intents=bot_intents(),
            owner_ids={404243934210949120, 525658651713601536})
        self.team_sina = config.team_sina
        self.features = config.sp_features
        self.NAPI_TOKEN = config.NAPI_TOKEN
        self.GAPI_TOKEN = config.GAPI_TOKEN
        self.maintenance = False
        self.ec = 0x42bcf4
        self.StartTime = datetime.datetime.now(datetime.timezone.utc)

        self.session = None
        self.cursor = Database(
            host=config.DB_HOST, user=config.DB_USER, password=config.DB_PW, db=config.DB_NAME)
        self.settings = Settings(self.cursor)
        self.global_chat = GlobalChat(self)
        self.players = {}
        self.command_ids = {}
        self._outsiders = {}
        self.apple_util = AppleUtil(self)
        self.translate_handler = TranslateHandler(self, ["en", "ja"])
        self._ = self.translate_handler.get_translation_for
        self.l10n_guild = self.translate_handler.get_guild_translation_for
        self.l10n_any = self.translate_handler.get_any_translation
        self.l10n_raw = self.translate_handler.get_raw_translation

        self._statuses = cycle(STATUSES)
        self._cogs_loaded = False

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
        existing = await self.http.get_global_commands(self.application_id)
        launchers = [
            {key: command[key] for key in LAUNCHER_KEYS if key in command}
            for command in existing if command["type"] == LAUNCHER]
        payload = [command.to_dict(self.tree) for command in self.tree.get_commands()] + launchers
        registered = await self.http.bulk_upsert_global_commands(self.application_id, payload=payload)
        self.command_ids = {command["name"]: int(command["id"]) for command in registered}

    def mention(self, command):
        """押すと入力欄に入る、コマンドへのリンク"""
        command_id = self.command_ids.get((command.root_parent or command).name)
        return f"</{command.qualified_name}:{command_id}>" if command_id else f"`/{command.qualified_name}`"

    async def on_ready(self):
        self.logger.info("%s(%s)としてログインした", self.user, self.user.id)
        for loop in (self.rotate_status, self.update_metrics):
            if not loop.is_running():
                loop.start()
        if self._cogs_loaded:
            return
        self._cogs_loaded = True
        failed = await self._load_cogs()
        await self.sync_commands()
        try:
            await self._report_boot(failed)
        except discord.HTTPException:
            self.logger.exception("起動の通知を送れなかった")

    async def _load_cogs(self):
        failed = []
        for name in COGS:
            try:
                await self.load_extension(f"cogs.{name}")
            except Exception:
                self.logger.exception("cogs.%sを読み込めなかった", name)
                failed.append(name)
        return failed

    async def _report_boot(self, failed):
        channel = await self.find_channel(BOOT_LOG_CHANNEL)
        await channel.send(f"{self.create_emoji_str('s_online', 653161518531215390)}on_ready!", embed=discord.Embed(
            title="起動時インフォメーション", color=self.ec, description=(
                f"シャードID:{','.join(str(shard_id) for shard_id in self.shards)}\n"
                f"シャード内認識ユーザー数:{len(self.users)}\nシャード内認識サーバー数:{len(self.guilds)}\n"
                f"シャード内認識チャンネル数:{sum(1 for _ in self.get_all_channels())}\n"
                f"discord.py ver_{discord.__version__}")))
        if failed:
            await channel.send(embed=discord.Embed(
                title="読み込みに失敗したCog", color=self.ec, description=", ".join(f"`{name}`" for name in failed)))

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
        if message.guild is None or message.webhook_id or message.author.id == self.user.id:
            return
        if any("cu:on_msg" in self.features_of(target) for target in (message.author.id, message.guild.id)):
            return
        await messages.handle(self, message)

    async def log_command(self, kind, name, user, guild, channel, created_at, *, target=None):
        if name in UNLOGGED_COMMANDS:
            return
        embed = discord.Embed(title=f"{kind}コマンド:{name}の実行", color=self.ec, timestamp=created_at)
        embed.set_author(name=f"実行者:{user}({user.id})", icon_url=ut.icon_url(user))
        if guild:
            icon = guild.icon.replace(static_format="png").url if guild.icon else None
            embed.set_footer(text=f"実行サーバー:{guild.name}({guild.id})", icon_url=icon)
        else:
            embed.set_footer(text="DM/グループDMでの実行")
        embed.add_field(name="実行チャンネル", value=getattr(channel, "name", None) or "DMでの実行")
        if target is not None:
            embed.add_field(name="対象", value=target)
        await (await self.find_channel(COMMAND_LOG_CHANNEL)).send(embed=embed)

    async def on_interaction(self, interaction):
        if interaction.type is discord.InteractionType.application_command and interaction.command:
            await self.log_command(
                "スラッシュ", interaction.command.qualified_name, interaction.user, interaction.guild,
                interaction.channel, interaction.created_at)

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

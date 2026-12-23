import ast
import asyncio
import importlib
import os
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

from discord.ext import commands

ROOT = Path(__file__).resolve().parent.parent
PRIVATE_FILES = (
    "database.py",
    "my_module/dpy_interaction.py",
    "cogs/m10s_api.py",
    "cogs/slash/pjsekai_music_select.py",
    "pjsekai_musics.json",
)
BASE_COGS = ("apple_misc", "apple_onlinenotif")


def missing_private_files():
    return [name for name in PRIVATE_FILES if not (ROOT / name).exists()]


def cog_names():
    """bot.pyのon_readyが読み込むCogの一覧を、bot.pyから取り出す"""
    tree = ast.parse((ROOT / "bot.py").read_text(encoding="utf-8"))
    on_ready = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "on_ready"
    )
    return next(
        ast.literal_eval(node.value) for node in ast.walk(on_ready)
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "files"
    )


def fake_config(**values):
    config = types.ModuleType("config")
    config.LOG_FILE = os.path.join(tempfile.mkdtemp(prefix="sina-test-"), "bot.log")
    config.BOT_TOKEN = "test"
    config.BOT_TEST_TOKEN = "test"
    config.NAPI_TOKEN = "test"
    config.GAPI_TOKEN = "test"
    config.T_API_key = "test"
    config.T_API_SKey = "test"
    config.T_Acs_Token = "test"
    config.T_Acs_SToken = "test"
    config.DISCORD_CLIENT_ID = 1
    config.DISCORD_CLIENT_SECRET = "test"
    config.ROLE_LINK_REDIRECT = "http://127.0.0.1/"
    config.DB_HOST = "127.0.0.1"
    config.DB_USER = "test"
    config.DB_PW = "test"
    config.DB_NAME = "test"
    config.team_sina = []
    config.partner_ids = []
    config.partners = []
    config.sp_features = {0: []}
    for name, value in values.items():
        setattr(config, name, value)
    return config


class DiscordUnavailable(Exception):
    pass


class OfflineBot:
    """bot.pyのmain()を、Discordへの接続だけを差し替えて動かす"""

    def __init__(self, config):
        self.config = config
        self.bot = None
        self._task = None
        self._started = asyncio.Event()
        self._finish = asyncio.Event()

    async def __aenter__(self):
        async def start(_bot, *_args, **_kwargs):
            self._started.set()
            await self._finish.wait()

        sys.modules["config"] = self.config
        pending = []
        with mock.patch.object(asyncio, "run", pending.append):
            module = importlib.import_module("bot")
        self.bot = module.bot
        self.bot.close = self.bot._default_close
        self.bot.http.request = self._refuse_request

        with mock.patch.object(commands.AutoShardedBot, "start", start):
            self._task = asyncio.create_task(pending[0])
            started = asyncio.create_task(self._started.wait())
            await asyncio.wait({self._task, started}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
            if not started.done():
                started.cancel()
                if self._task.done():
                    self._task.result()
                self._task.cancel()
                raise RuntimeError("bot.pyのmain()がbot.start()まで進まなかった")
        self.bot._ready.set()
        return self

    async def __aexit__(self, *_exc):
        self._finish.set()
        await self._task
        await self.bot.session.close()
        if self.bot.cursor.pool is not None:
            await self.bot.cursor.close()
        sys.modules.pop("bot", None)

    async def _refuse_request(self, route, **_kwargs):
        raise DiscordUnavailable(f"{route.method} {route.path}")

    async def load_cog(self, name):
        extension = f"cogs.{name}"
        if extension not in self.bot.extensions:
            await asyncio.wait_for(self.bot.load_extension(extension), 20)
        return self.bot.extensions[extension]

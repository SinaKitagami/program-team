import importlib
import os

from aiohttp import web
from discord.ext import commands

from core.admin_api import create_app

PAGES = ("core.admin_guilds", "core.admin_people", "core.admin_system")


class AdminApi(commands.Cog):
    """ADMIN_SOCKETがあるときだけ、管理画面のための窓口を開く"""

    def __init__(self, bot):
        self.bot = bot
        self.runner = None

    async def cog_load(self):
        path = os.getenv("ADMIN_SOCKET")
        if not path:
            return
        for name in PAGES:
            importlib.import_module(name)
        self.runner = web.AppRunner(create_app(self.bot), access_log=None)
        await self.runner.setup()
        umask = os.umask(0o117)
        try:
            await web.UnixSite(self.runner, path).start()
        finally:
            os.umask(umask)

    async def cog_unload(self):
        if self.runner is not None:
            await self.runner.cleanup()


async def setup(bot):
    await bot.add_cog(AdminApi(bot))

import asyncio
import logging
import os
import signal
import sys

import config

from core.bot import SinaBot, stop_on_signal
from metrics import start_metrics_server

logger = logging.getLogger(__name__)


def setup_logging():
    formatter = logging.Formatter("%(asctime)s %(levelname)s:%(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for handler in (logging.FileHandler(config.LOG_FILE, encoding="utf-8"), logging.StreamHandler(sys.stdout)):
        handler.setFormatter(formatter)
        root.addHandler(handler)


def read_token():
    mode = os.getenv("BOT_MODE", "test").lower()
    names = {"prod": "BOT_TOKEN", "test": "BOT_TEST_TOKEN"}
    if mode not in names:
        raise ValueError(f"Invalid BOT_MODE: {mode}")
    logger.info("Starting bot in %s mode", mode.upper())
    token = getattr(config, names[mode], None)
    if not token:
        logger.error("Discordボットのトークンが未設定です。(mode=%s)", mode)
        raise SystemExit(1)
    return token


async def main():
    async with bot:
        stop_on_signal(bot, signal.SIGTERM)
        await bot.start_services()
        start_metrics_server()
        await bot.start(read_token())


setup_logging()
bot = SinaBot()

asyncio.run(main())

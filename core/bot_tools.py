"""/manageと管理画面の両方から使う、Botそのものの操作"""
import importlib.util
import re
from pathlib import Path

import config

COGS = Path(__file__).resolve().parent.parent / "cogs"
LINKED_ROLES_URL = "https://discord.com/api/v10/applications/{}/role-connections/metadata"
AT_LEAST = 2
IS_TRUE = 7
METADATA = [
    {"key": "isadmin", "name": "チーム☆思惟奈ちゃん", "description": "思惟奈ちゃん運営である", "type": IS_TRUE},
    {"key": "isdonate", "name": "思惟奈ちゃんプレミアム会員", "description": "思惟奈ちゃんプレミアム会員のランク",
     "type": AT_LEAST},
    {"key": "isverified", "name": "思惟奈ちゃん認証済みアカウント",
     "description": "思惟奈ちゃんでアカウントが認証されている", "type": IS_TRUE},
    {"key": "gamepoint", "name": "ゲームポイント",
     "description": "一部ゲームでたまる思惟奈ちゃんゲームポイントを、決めた値以上持っている", "type": AT_LEAST},
]


def extension(name):
    """Cogの名前を、読み込むときの名前にする。cogsの下に無いものはNone"""
    if not re.fullmatch(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)?", name):
        return None
    full_name = f"cogs.{name}"
    try:
        return full_name if importlib.util.find_spec(full_name) else None
    except ModuleNotFoundError:
        return None


def cog_names():
    """cogsの下にある、読み込めるファイルの名前"""
    paths = (path.relative_to(COGS).with_suffix("") for path in COGS.rglob("*.py") if not path.name.startswith("_"))
    return sorted(".".join(path.parts) for path in paths)


async def register_metadata(bot):
    async with bot.session.put(
            LINKED_ROLES_URL.format(config.DISCORD_CLIENT_ID), json=METADATA,
            headers={"Authorization": f"Bot {bot.http.token}"}) as response:
        response.raise_for_status()

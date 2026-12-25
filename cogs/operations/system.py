import importlib.util
import re

from discord.ext import commands

import config
import m10s_util as ut
from core.operations import Field, Role, forget, operation

CATEGORY = "Bot"
COGS = "Cog"
LINKED_ROLES_URL = "https://discord.com/api/v10/applications/{}/role-connections/metadata"
AT_LEAST = 2
IS_TRUE = 7
METADATA = [
    {"key": "isadmin", "name": "チーム☆思惟奈ちゃん", "description": "思惟奈ちゃん運営である", "type": IS_TRUE},
    {"key": "isdonate", "name": "思惟奈ちゃんプレミアム会員", "description": "思惟奈ちゃんプレミアム会員のランク",
     "type": AT_LEAST},
    {"key": "isverified", "name": "思惟奈ちゃん認証済みアカウント",
     "description": "思惟奈ちゃん上で、アカウントが認証されている", "type": IS_TRUE},
    {"key": "gamepoint", "name": "ゲームポイント",
     "description": "一部ゲームでたまる思惟奈ちゃんゲームポイントを、指定値以上所有している", "type": AT_LEAST},
]
COG = Field("name", "Cogの名前", description="例: misc、operations.console", logged=True)


@operation("maintenance", "メンテナンスの切り替え", category=CATEGORY, role=Role.OWNER)
async def toggle_maintenance(ctx):
    ctx.bot.maintenance = not ctx.bot.maintenance
    await ctx.send("メンテナンスを始めました。" if ctx.bot.maintenance else "メンテナンスを終えました。")


def extension(name):
    """Cogの名前を、読み込むときの名前にする。cogsの下に無いものはNone"""
    if not re.fullmatch(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)?", name):
        return None
    full_name = f"cogs.{name}"
    try:
        return full_name if importlib.util.find_spec(full_name) else None
    except ModuleNotFoundError:
        return None


async def _change_cog(ctx, name, change, done):
    full_name = extension(name.strip())
    if full_name is None:
        await ctx.fail(f"`{ut.cut(name, 100)}`というCogはありません。")
        return
    try:
        await change(full_name)
    except commands.ExtensionError as error:
        ctx.bot.logger.exception("%sを変えられなかった", full_name)
        await ctx.fail(f"失敗しました。\n```\n{ut.cut(str(error), 1500)}\n```")
    else:
        await ctx.send(f"`{name}`を{done}。コマンドの増減や説明の変更は、「スラッシュコマンドの再登録」で反映します。")


@operation("cog_load", "Cogの読み込み", COG, category=COGS, role=Role.OWNER)
async def load_cog(ctx, name):
    await _change_cog(ctx, name, ctx.bot.load_extension, "読み込みました")


@operation("cog_reload", "Cogの読み直し", COG, category=COGS, role=Role.OWNER)
async def reload_cog(ctx, name):
    await _change_cog(ctx, name, ctx.bot.reload_extension, "読み直しました")


@operation("cog_unload", "Cogの取り外し", COG, category=COGS, role=Role.OWNER)
async def unload_cog(ctx, name):
    if name.strip().startswith("operations."):
        await ctx.fail("運営メニューを使えなくなるため、`operations`の下は取り外せません。")
        return
    await _change_cog(ctx, name, ctx.bot.unload_extension, "取り外しました")


@operation("sync", "スラッシュコマンドの再登録", category=CATEGORY, role=Role.OWNER, cooldown=60)
async def sync_commands(ctx):
    await ctx.bot.sync_commands()
    await ctx.send(f"{len(ctx.bot.command_ids)}個のコマンドを登録し直しました。")


@operation("clear_cache", "設定のキャッシュを消す", category=CATEGORY, role=Role.OWNER)
async def clear_cache(ctx):
    ctx.bot.settings.forget_all()
    await ctx.send("消しました。")


@operation("update_role_metadata", "Linked Rolesの項目の登録", category=CATEGORY, role=Role.OWNER)
async def register_metadata(ctx):
    async with ctx.bot.session.put(
            LINKED_ROLES_URL.format(config.DISCORD_CLIENT_ID), json=METADATA,
            headers={"Authorization": f"Bot {ctx.bot.http.token}"}) as response:
        response.raise_for_status()
    await ctx.send("設定しました。")


async def setup(_bot):
    """読み込むだけで、上の操作が/manageに並ぶ"""


async def teardown(_bot):
    forget(__name__)

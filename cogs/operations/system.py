import importlib.util
import json
import re

from discord import app_commands
from discord.ext import commands

import config
import m10s_util as ut
from core.operations import Field, Role, forget, operation

CATEGORY = "Bot"
LINKED_ROLES_URL = "https://discord.com/api/v10/applications/{}/role-connections/metadata"
LANGUAGES = ("python", "javascript")
BLOCKS = {"if", "while", "for", "def"}
BLOCK_END = "block_end"
CODE = [
    ("ask", "variable", "string..."),
    ("for", "char", "variable"),
    ("print", "char"),
    (BLOCK_END,),
]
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
COG = Field("name", "Cogの名前", description="例: m10s_other、slash.mini_features", logged=True)


@operation("maintenance", "メンテナンスの切り替え", category=CATEGORY, role=Role.OWNER)
async def toggle_maintenance(ctx):
    ctx.bot.maintenance = not ctx.bot.maintenance
    await ctx.send("trueにしたよ" if ctx.bot.maintenance else "falseにしたよ")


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
        await ctx.send(f"`{ut.cut(name, 100)}`というCogはありません。")
        return
    try:
        await change(full_name)
    except commands.ExtensionError as error:
        ctx.bot.logger.exception("%sを変えられなかった", full_name)
        await ctx.send(f"失敗しました。\n```\n{ut.cut(str(error), 1500)}\n```")
    else:
        await ctx.send(f"`{name}`を{done}。コマンドの増減や説明の変更は、「スラッシュコマンドの再登録」で反映します。")


@operation("cog_load", "Cogの読み込み", COG, category=CATEGORY, role=Role.OWNER)
async def load_cog(ctx, name):
    await _change_cog(ctx, name, ctx.bot.load_extension, "読み込みました")


@operation("cog_reload", "Cogの読み直し", COG, category=CATEGORY, role=Role.OWNER)
async def reload_cog(ctx, name):
    await _change_cog(ctx, name, ctx.bot.reload_extension, "読み直しました")


@operation("cog_unload", "Cogの取り外し", COG, category=CATEGORY, role=Role.OWNER)
async def unload_cog(ctx, name):
    if name.strip().startswith("operations."):
        await ctx.send("運営メニューを使えなくなるため、`operations`の下は取り外せません。")
        return
    await _change_cog(ctx, name, ctx.bot.unload_extension, "取り外しました")


@operation("sync", "スラッシュコマンドの再登録", category=CATEGORY, role=Role.OWNER, cooldown=60)
async def sync_commands(ctx):
    await ctx.bot.sync_commands()
    await ctx.send(f"{len(ctx.bot.command_ids)}個のコマンドを登録し直しました。")


@operation("clear_l10n_cache", "翻訳と設定のキャッシュを消す", category=CATEGORY, role=Role.OWNER)
async def clear_cache(ctx):
    ctx.bot.translate_handler.clean_cache()
    await ctx.send("消しました。")


@operation("update_role_metadata", "Linked Rolesの項目の登録", category=CATEGORY, role=Role.OWNER)
async def register_metadata(ctx):
    async with ctx.bot.session.put(
            LINKED_ROLES_URL.format(config.DISCORD_CLIENT_ID), json=METADATA,
            headers={"Authorization": f"Bot {config.BOT_TOKEN}"}) as response:
        response.raise_for_status()
    await ctx.send("> 設定しました。")


def _describe(command):
    return {
        "type": int(isinstance(command, app_commands.Group)),
        "title": f"{command.name}について",
        "description": command.description,
        "call": {
            "main": command.name,
            "aliases": "`なし`",
            "args": [f"引数:{parameter.name}" for parameter in getattr(command, "parameters", ())],
        },
        "group": command.parent.qualified_name if command.parent else "",
        "only_prefix": False,
    }


@operation("help_generate", "コマンドの一覧の書き出し", category=CATEGORY, role=Role.OWNER)
async def write_help(ctx):
    helps = {command.qualified_name: _describe(command) for command in ctx.bot.tree.walk_commands()}
    with open("nhelp.json", mode="w") as f:
        json.dump(helps, f)
    await ctx.send(f"{len(helps)}個を`nhelp.json`に書き出しました。")


@operation("getby", "翻訳の表示", Field("key", "キー"), category=CATEGORY, role=Role.TEAM)
async def show_translation(ctx, key):
    await ctx.send(embed=ut.getEmbed("", await ctx._(key)))


def _write_code(definition):
    text = ""
    depth = 0
    for name, *values in CODE:
        depth -= name == BLOCK_END
        line = "" if name == BLOCK_END else definition[name].format(*values)
        end = {True: "before_block", False: "after_line"}[name in BLOCKS]
        text += definition["indent"] * depth + line + definition["after_block" if name == BLOCK_END else end]
        depth += name in BLOCKS
    return text


@operation(
    "code_in", "コードの例", Field("lang", "言語", choices=tuple((name, name) for name in LANGUAGES), default=LANGUAGES[0]),
    category=CATEGORY, role=Role.TEAM)
async def show_code(ctx, lang):
    with open(f"data/programming_info/{lang}.json", encoding="utf-8") as f:
        await ctx.send(f"```{_write_code(json.load(f))}```")


async def setup(_bot):
    """読み込むだけで、上の操作が/manageに並ぶ"""


async def teardown(_bot):
    forget(__name__)

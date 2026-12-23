import re
import textwrap
import traceback

import discord

import config
import m10s_util as ut
from core.operations import Field, Role, forget, operation

CATEGORY = "DBとPython"
CONTENT_LIMIT = 2000
DESCRIPTION_LIMIT = 4096


def strip_fence(code):
    """コードブロックで書かれたときは、中身だけにする"""
    fenced = re.fullmatch(r"```(?:python|py)?(.*?)```", code.strip(), re.DOTALL)
    return fenced[1] if fenced else code


def block(text, limit=CONTENT_LIMIT, lang=""):
    return f"```{lang}\n{ut.cut(str(text), limit - 10)}\n```"


@operation("ldb", "表の行数", Field("name", "表の名前", logged=True), category=CATEGORY, role=Role.OWNER)
async def count_rows(ctx, name):
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        await ctx.send("テーブル名が不正です。")
        return
    row = await ctx.bot.cursor.fetchone(f"SELECT COUNT(*) AS count FROM `{name}`")
    await ctx.send(str(row["count"]))


@operation("sql", "SQLの実行", Field("query", "SQL", long=True), category=CATEGORY, role=Role.EVAL, is_risky=True)
async def run_sql(ctx, query):
    try:
        rows = await ctx.bot.cursor.fetchall(query)
    except Exception as error:
        await ctx.send(embed=discord.Embed(
            title="sql's Error", description=block(error, DESCRIPTION_LIMIT, "py"), color=ctx.bot.ec))
        return
    await ctx.send(block(rows or "none"))


@operation(
    "eval", "Pythonの実行", Field("code", "コード", long=True, description="ctxとbotが使える。returnした値を表示する"),
    category=CATEGORY, role=Role.EVAL, is_risky=True)
async def run_python(ctx, code):
    names = {"discord": discord, "ut": ut, "config": config}
    try:
        exec(f"async def run(ctx, bot):\n{textwrap.indent(strip_fence(code), ' ')}", names)
        result = await names["run"](ctx, ctx.bot)
    except Exception:
        await ctx.send(embed=discord.Embed(
            title="eval's Error", description=block(traceback.format_exc(limit=3), DESCRIPTION_LIMIT),
            color=ctx.bot.ec))
        return
    if isinstance(result, discord.Embed):
        await ctx.send(embed=result)
    else:
        await ctx.send(block(result) if result else "実行しました。")


async def setup(_bot):
    """読み込むだけで、上の操作が/manageに並ぶ"""


async def teardown(_bot):
    forget(__name__)

import re
import textwrap
import traceback
from typing import Any

import config
import discord
import pymysql

from core import util as ut
from core.operations import Field, Role, forget, operation

CATEGORY = "DBとPython"
CONTENT_LIMIT = 2000
ERROR_LIMIT = 3500


def strip_fence(code):
    """コードブロックで書かれたときは、中身だけにする"""
    fenced = re.fullmatch(r"```(?:python|py)?(.*?)```", code.strip(), re.DOTALL)
    return fenced[1] if fenced else code


def block(text, limit=CONTENT_LIMIT, lang=""):
    return f"```{lang}\n{ut.cut(str(text), limit - 10)}\n```"


@operation("ldb", "表の行数", Field("name", "表の名前", logged=True), category=CATEGORY, role=Role.OWNER)
async def count_rows(ctx, name):
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        await ctx.fail("表の名前が正しくありません。")
        return
    try:
        row = await ctx.bot.cursor.fetchone(f"SELECT COUNT(*) AS count FROM `{name}`")
    except pymysql.err.ProgrammingError:
        await ctx.fail("その名前の表はありません。")
        return
    await ctx.send(str(row["count"]))


@operation("sql", "SQLの実行", Field("query", "SQL", long=True), category=CATEGORY, role=Role.EVAL, is_risky=True)
async def run_sql(ctx, query):
    try:
        rows = await ctx.bot.cursor.fetchall(query)
    except Exception as error:
        await ctx.fail(f"### SQLのエラー\n{block(error, ERROR_LIMIT, 'py')}")
        return
    await ctx.send(block(rows or "none"))


@operation(
    "eval", "Pythonの実行", Field("code", "コード", long=True, description="ctxとbotが使えます。returnした値を表示します"),
    category=CATEGORY, role=Role.EVAL, is_risky=True)
async def run_python(ctx, code):
    names: dict[str, Any] = {"discord": discord, "ut": ut, "config": config}
    try:
        exec(f"async def run(ctx, bot):\n{textwrap.indent(strip_fence(code), ' ')}", names)
        result = await names["run"](ctx, ctx.bot)
    except Exception:
        await ctx.fail(f"### Pythonのエラー\n{block(traceback.format_exc(limit=3), ERROR_LIMIT)}")
        return
    if isinstance(result, discord.ui.LayoutView):
        await ctx.send(view=result)
    else:
        await ctx.send(block(result) if result else "実行しました。")


async def setup(_bot):
    """読み込むだけで、上の操作が/manageに並ぶ"""


async def teardown(_bot):
    forget(__name__)

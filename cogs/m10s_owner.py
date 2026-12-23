import asyncio
import importlib
import re
import textwrap
import traceback

import config
import discord
from discord.ext import commands

import m10s_util as ut

RUNNING = ut.create_emoji_str("s_gch_sending", 653161518346534912, True)
DONE = ut.create_emoji_str("s_check", 653161518103265291)
FAILED = "❌"
CONTENT_LIMIT = 2000
DISCONNECT_INTERVAL = 0.5


def can_eval():
    return commands.check(lambda ctx: "allow_eval" in ctx.bot.features_of(ctx.author.id))


def strip_fence(code):
    """コードブロックで書かれたときは、中身だけにする"""
    fenced = re.fullmatch(r"```(?:python|py)?(.*?)```", code.strip(), re.DOTALL)
    return fenced[1] if fenced else code


class owner(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def _finish(self, ctx, emoji):
        await ctx.message.remove_reaction(RUNNING, self.bot.user)
        await ctx.message.add_reaction(emoji)

    @commands.command()
    @commands.is_owner()
    @ut.runnable_check()
    async def dcomrun(self, ctx, cname, *, ags):
        try:
            await ctx.invoke(self.bot.get_command(cname))
        except Exception:
            await ctx.send(embed=discord.Embed(title="dcomrunエラー", description=traceback.format_exc(0)))

    @commands.command()
    @can_eval()
    @ut.runnable_check()
    async def sql(self, ctx, *, query):
        await ctx.message.add_reaction(RUNNING)
        try:
            rows = await self.bot.cursor.fetchall(query)
        except Exception as error:
            await self._finish(ctx, FAILED)
            await ctx.author.send(embed=discord.Embed(
                title="sql's Error", description=f"```py\n{error}\n```", color=self.bot.ec))
            return
        await self._finish(ctx, DONE)
        await ctx.send(f"```\n{ut.cut(str(rows or 'none'), CONTENT_LIMIT - 8)}\n```")

    @commands.command()
    @can_eval()
    @ut.runnable_check()
    async def aev(self, ctx, *, cmd):
        try:
            await eval(cmd)
            await ctx.message.add_reaction(DONE)
        except Exception:
            await ctx.send(embed=discord.Embed(title="awaitEvalエラー", description=traceback.format_exc(0)))

    @commands.command(name="eval")
    @can_eval()
    @ut.runnable_check()
    async def eval_(self, ctx, *, cmd):
        await ctx.message.add_reaction(RUNNING)
        names = dict(globals())
        try:
            exec(f"async def run(ctx, bot):\n{textwrap.indent(strip_fence(cmd), ' ')}", names)
            result = await names["run"](ctx, self.bot)
            await self._finish(ctx, DONE)
            if isinstance(result, discord.Embed):
                await ctx.send(embed=result)
            elif result:
                await ctx.send(f"```{result}```")
        except Exception:
            await self._finish(ctx, FAILED)
            await ctx.author.send(embed=discord.Embed(
                title="eval's Error", description=f"```{traceback.format_exc(3)}```", color=self.bot.ec))

    @commands.command()
    @ut.runnable_check()
    async def cuglobal(self, ctx, *cids: int):
        row = await self.bot.settings.users.get(ctx.author.id)
        if not row or not row["gmod"]:
            return
        async with ctx.typing():
            for channel_id in cids:
                await asyncio.sleep(DISCONNECT_INTERVAL)
                try:
                    await self.bot.global_chat.disconnect(channel_id)
                except discord.HTTPException:
                    self.bot.logger.exception("%sのグローバルチャットを切断できなかった", channel_id)
        await ctx.send("強制切断できてるか確認してねー")

    @commands.command()
    @commands.is_owner()
    @ut.runnable_check()
    async def guildv(self, ctx, gid: int, bl: bool = True):
        await self.bot.settings.guilds.update(gid, verified=bl)
        await ctx.send(f"サーバー`{await self.bot.fetch_guild(gid)}`の認証状態を{bl}にしました。")

    @commands.group()
    @commands.is_owner()
    @ut.runnable_check()
    async def manage_features(self, ctx):
        pass

    @manage_features.command(name="view", description="他者のfeaturesを見る")
    @ut.runnable_check()
    async def view_(self, ctx, uid: int):
        await ctx.reply(f"```py\n{self.bot.features_of(uid)}```")

    @manage_features.command(name="del", description="feature削除")
    @ut.runnable_check()
    async def del_(self, ctx, uid: int, feature: str):
        if feature in self.bot.features_of(uid):
            self.bot.features[uid].remove(feature)
        await ctx.message.add_reaction(DONE)

    @manage_features.command(name="add", description="feature追加")
    @ut.runnable_check()
    async def add_(self, ctx, uid: int, feature):
        self.bot.features.setdefault(uid, []).append(feature)
        await ctx.message.add_reaction(DONE)

    @manage_features.command(name="reload", description="feature再読み込み")
    @ut.runnable_check()
    async def reload_(self, ctx):
        importlib.reload(config)
        self.bot.features = config.sp_features
        await ctx.message.add_reaction(DONE)


async def setup(bot):
    await bot.add_cog(owner(bot))

import re

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut

NEWS_CHANNEL = 667351221106901042
TOPIC_CHANNEL = 677862542298710037


class System(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command()
    @commands.is_owner()
    @ut.runnable_check()
    async def ldb(self, ctx, name):
        if not re.fullmatch(r"[A-Za-z0-9_]+", name):
            await ctx.send("テーブル名が不正です。")
            return
        row = await self.bot.cursor.fetchone(f"SELECT COUNT(*) AS count FROM `{name}`")
        await ctx.send(str(row["count"]))

    @commands.command()
    @commands.is_owner()
    @ut.runnable_check()
    async def maintenance(self, ctx):
        self.bot.maintenance = not self.bot.maintenance
        await ctx.send("trueにしたよ" if self.bot.maintenance else "falseにしたよ")

    async def _follow(self, ctx, source, target):
        if not ctx.author.guild_permissions.administrator:
            await ctx.send("サーバー管理者である必要があります。")
            return
        await (await self.bot.find_channel(source)).follow(destination=target or ctx.channel)
        await ctx.send("フォローが完了しました。")

    @commands.hybrid_command(description="思惟奈ちゃんのお知らせチャンネルをフォローします")
    @app_commands.describe(ch="受け取るチャンネル")
    @commands.bot_has_permissions(manage_webhooks=True)
    @commands.has_permissions(administrator=True)
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_webhooks=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def rnotify(self, ctx, ch: discord.TextChannel = None):
        await self._follow(ctx, NEWS_CHANNEL, ch)

    @commands.hybrid_command(description="トピックチャンネルをフォローします")
    @app_commands.describe(ch="受け取るチャンネル")
    @commands.bot_has_permissions(manage_webhooks=True)
    @commands.has_permissions(administrator=True)
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_webhooks=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def rtopic(self, ctx, ch: discord.TextChannel = None):
        await self._follow(ctx, TOPIC_CHANNEL, ch)


async def setup(bot):
    await bot.add_cog(System(bot))

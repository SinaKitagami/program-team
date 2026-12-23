import discord
from discord import app_commands
from discord.ext import commands

from core import slash

NEWS_CHANNEL = 667351221106901042
TOPIC_CHANNEL = 677862542298710037


class System(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def _follow(self, ctx, source, target):
        if not ctx.author.guild_permissions.administrator:
            await ctx.send("サーバー管理者である必要があります。")
            return
        await (await self.bot.find_channel(source)).follow(destination=target or ctx.channel)
        await ctx.send("フォローが完了しました。")

    @slash.command(description="思惟奈ちゃんのお知らせチャンネルをフォローします")
    @app_commands.describe(ch="受け取るチャンネル")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_webhooks=True)
    @slash.guild_only()
    async def rnotify(self, ctx, ch: discord.TextChannel = None):
        await self._follow(ctx, NEWS_CHANNEL, ch)

    @slash.command(description="トピックチャンネルをフォローします")
    @app_commands.describe(ch="受け取るチャンネル")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.bot_has_permissions(manage_webhooks=True)
    @slash.guild_only()
    async def rtopic(self, ctx, ch: discord.TextChannel = None):
        await self._follow(ctx, TOPIC_CHANNEL, ch)


async def setup(bot):
    await bot.add_cog(System(bot))

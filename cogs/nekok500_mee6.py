from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from core import slash


class MEE6(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(description="「mee6のレベルランキング」を一覧表示します。")
    @slash.guild_only()
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app_commands.describe(start="最高順位", end="最低順位")
    @app_commands.checks.cooldown(1, 5, key=lambda interaction: interaction.guild_id)
    async def levels(self, ctx, start: Optional[int] = 1, end: Optional[int] = 10):
        async with self.bot.session.get(
                f"https://mee6.xyz/api/plugins/levels/leaderboard/{ctx.guild.id}") as response:
            board = await response.json()
        if board.get("status_code") == 404:
            await ctx.send(embed=discord.Embed(
                title=await ctx._("cmd-error-t"), description=await ctx._("mee6-notfound")))
        elif "status_code" not in board:
            lines = [
                f"{player['username']}#{player['discriminator']}: {player['level']}Lv"
                f" {player['detailed_xp'][0]}/{player['detailed_xp'][1]}exp"
                for player in board["players"][start - 1:end]]
            await ctx.send(embed=discord.Embed(
                title="MEE6 LeaderBoard", description="\n".join(lines), color=0x05FF05))


async def setup(bot):
    await bot.add_cog(MEE6(bot))

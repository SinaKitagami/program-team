import asyncio

import aiohttp
from discord import app_commands
from discord.ext import commands

from core import slash, ui
from core.card import Card, plain

PAGE_SIZE = 10
UNREADABLE_STATUSES = (401, 403, 404)
NOT_FOUND = "このサーバーは「mee6(他Bot)」のレベルが登録されていないか、ランキングが公開されていません。"


class Mee6(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(description="「mee6のレベルランキング」を一覧表示します。")
    @slash.guild_only()
    @app_commands.checks.cooldown(1, 5, key=lambda interaction: interaction.guild_id)
    async def mee6_levels(self, ctx):
        await ctx.defer()
        try:
            async with self.bot.session.get(
                    f"https://mee6.xyz/api/plugins/levels/leaderboard/{ctx.guild.id}") as response:
                if response.status in UNREADABLE_STATUSES:
                    await ctx.fail(NOT_FOUND)
                    return
                response.raise_for_status()
                players = (await response.json()).get("players")
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            self.bot.logger.warning("MEE6のランキングを取得できなかった", exc_info=True)
            await ctx.fail("今はMEE6のランキングを取得できません。時間をおいて、もう一度試してください。")
            return
        if not players:
            await ctx.fail(NOT_FOUND)
            return
        await ui.send_pages(ctx, -(-len(players) // PAGE_SIZE), lambda page: self._page(players, page))

    def _page(self, players, page):
        first = page * PAGE_SIZE
        card = Card("🏆 MEE6のランキング", self.bot.ec)
        card.description = "\n".join(
            f"**{rank}.** {plain(player['username'])}\n"
            f"-# レベル{player['level']}・経験値{player['detailed_xp'][0]}/{player['detailed_xp'][1]}"
            for rank, player in enumerate(players[first:first + PAGE_SIZE], first + 1))
        return card.container()


async def setup(bot):
    await bot.add_cog(Mee6(bot))

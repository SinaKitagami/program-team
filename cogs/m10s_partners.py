import discord
from discord.ext import commands

import config
import m10s_util as ut
from core import ui


class m10s_partner(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.partner_ids = config.partner_ids
        self.partners = config.partners

    @commands.hybrid_command(name="partners", description="思惟奈ちゃんのパートナーを表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def view_partners(self, ctx):
        await ui.send_pages(ctx, len(self.partner_ids), self._page)

    async def _page(self, number):
        user = await self.bot.find_user(self.partner_ids[number])
        return discord.Embed(
            title=f"思惟奈ちゃんパートナー:{user or '(不明)'}のご紹介", description=self.partners[number], color=self.bot.ec)


async def setup(bot):
    await bot.add_cog(m10s_partner(bot))

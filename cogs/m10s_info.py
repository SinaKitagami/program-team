from discord.ext import commands

import m10s_util as ut
from core import slash


class info(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(name="team_sina-chan", description="チーム☆思惟奈ちゃんメンバーを表示します。")
    async def view_teammember(self, ctx):
        await ctx.defer()
        members = [await self.bot.find_user(user_id) for user_id in self.bot.team_sina]
        names = "\n".join(member.name for member in members if member)
        await ctx.send(embed=ut.getEmbed(await ctx._("team_sina-chan"), names))


async def setup(bot):
    await bot.add_cog(info(bot))

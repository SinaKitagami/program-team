from discord.ext import commands

import m10s_util as ut

# This file is copied from TeraAppleBot


class OnlineNotif(commands.Cog):
    # オンライン通知(登録した人がオンラインになったらDMで知らせる)は提供しない。
    # users.online_agreed は online_status・device_status などがオンライン状態を見せてよいかの判定に使うので、
    # その設定だけを残す
    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_group(invoke_without_command=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def onlinenotif(self, ctx):
        """Choose whether other users can see your online status."""
        await ctx.say("onlinenotif-usage")

    @onlinenotif.command()
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def settings(self, ctx, enabled: bool=False):
        """Choose whether other users can see your online status.
        Note that you have to share server with that user."""
        await self.bot.cursor.execute(
            "UPDATE users SET online_agreed = %s WHERE id = %s", (int(enabled), ctx.author.id))
        await ctx.say("onlinenotif-settings")


async def setup(bot):
    await bot.add_cog(OnlineNotif(bot))

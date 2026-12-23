from discord.ext import commands

from core import slash

# This file is copied from TeraAppleBot


class OnlineNotif(commands.Cog):
    # オンライン通知(登録した人がオンラインになったらDMで知らせる)は提供しない。
    # users.online_agreed は online_status・device_status などがオンライン状態を見せてよいかの判定に使うので、
    # その設定だけを残す
    def __init__(self, bot):
        self.bot = bot

    onlinenotif = slash.Group(
        name="onlinenotif", description="Choose whether other users can see your online status.")

    @onlinenotif.command(description="Choose whether other users can see your online status.")
    async def settings(self, ctx, enabled: bool = False):
        await self.bot.settings.ensure_user(ctx.author)
        await self.bot.settings.users.update(ctx.author.id, online_agreed=int(enabled))
        await ctx.say("onlinenotif-settings")


async def setup(bot):
    await bot.add_cog(OnlineNotif(bot))

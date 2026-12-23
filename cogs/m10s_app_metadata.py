import aiohttp
from discord.ext import commands

from core import slash


class m10s_app_metadata(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(description="あなたの接続されているアプリメタデータを更新します。")
    async def sync_metadata(self, ctx):
        await ctx.defer(ephemeral=True)
        await self.bot.settings.ensure_user(ctx.author)
        row = await self.bot.cursor.fetchone("SELECT oauth_ref_token FROM users WHERE id = %s", (ctx.author.id,))
        if not row["oauth_ref_token"]:
            await ctx.send(
                "失敗しました。\nまだアプリ連携が行われていません。Linked Rolesメニューから、"
                "思惟奈ちゃんの連携が有効なロールを探して連携してください。", ephemeral=True)
            return
        try:
            await self.bot.update_connect_metadata(ctx.author.id, row["oauth_ref_token"], True)
        except (aiohttp.ClientError, KeyError):
            await ctx.send("失敗しました。\n一度連携を外し、再度連携させてください。", ephemeral=True)
        else:
            await ctx.send("完了しました。", ephemeral=True)


async def setup(bot):
    await bot.add_cog(m10s_app_metadata(bot))

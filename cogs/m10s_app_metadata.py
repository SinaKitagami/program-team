import aiohttp
import config
from discord.ext import commands

import m10s_util as ut

AT_LEAST = 2
IS_TRUE = 7
METADATA = [
    {"key": "isadmin", "name": "チーム☆思惟奈ちゃん", "description": "思惟奈ちゃん運営である", "type": IS_TRUE},
    {"key": "isdonate", "name": "思惟奈ちゃんプレミアム会員", "description": "思惟奈ちゃんプレミアム会員のランク",
     "type": AT_LEAST},
    {"key": "isverified", "name": "思惟奈ちゃん認証済みアカウント",
     "description": "思惟奈ちゃん上で、アカウントが認証されている", "type": IS_TRUE},
    {"key": "gamepoint", "name": "ゲームポイント",
     "description": "一部ゲームでたまる思惟奈ちゃんゲームポイントを、指定値以上所有している", "type": AT_LEAST},
]


class m10s_app_metadata(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command()
    @commands.is_owner()
    @ut.runnable_check()
    async def update_role_metadata(self, ctx):
        url = f"https://discord.com/api/v10/applications/{config.DISCORD_CLIENT_ID}/role-connections/metadata"
        headers = {"Authorization": f"Bot {config.BOT_TOKEN}"}
        async with self.bot.session.put(url, json=METADATA, headers=headers) as response:
            response.raise_for_status()
        await ctx.send("> 設定しました。")

    @commands.hybrid_command(description="あなたの接続されているアプリメタデータを更新します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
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

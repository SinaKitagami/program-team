import asyncio

import discord
from discord.ext import commands

import m10s_util as ut

ONLY_MODERATORS = "このコマンドは運営のみ実行できます。"
BULK_INTERVAL = 5
DESCRIPTION_LIMIT = 4096


class m10s_gchat_mod(commands.Cog):
    """グローバルチャットの運営用コマンド"""

    def __init__(self, bot):
        self.bot = bot
        self.users = bot.settings.users
        self.chat = bot.global_chat

    async def _is_moderator(self, user):
        row = await self.users.get(user.id)
        return bool(row and row["gmod"])

    @commands.command()
    @ut.runnable_check()
    async def gchatban(self, ctx, uid: int, ban: bool = True, *, rea="なし"):
        try:
            user = await self.bot.fetch_user(uid)
        except discord.HTTPException:
            await ctx.send("そのIDをもつユーザーがいません！")
            return
        if not await self._is_moderator(ctx.author):
            return
        if "cu:on_msg" in self.bot.features_of(uid):
            await ctx.send("このユーザーは、メッセージ早期リターンメンバーです。")
            return
        created = await self.bot.settings.create_user(user)
        await self.users.update(uid, gban=int(ban), gbanhist=rea)
        await ctx.send(f"{'プロファイルを作成し、' if created else ''}ban状態を{ban}にしました。")

    @commands.command()
    @ut.runnable_check()
    async def globaltester(self, ctx, uid: int, bl: bool = True):
        if await self._is_moderator(ctx.author):
            await self.users.update(uid, galpha=int(bl))
            await ctx.send(f"テスト機能の使用を{bl}にしました。")

    @commands.command()
    @ut.runnable_check()
    async def globalstar(self, ctx, uid: int, bl: bool = True):
        if await self._is_moderator(ctx.author):
            await self.users.update(uid, gstar=int(bl))
            await ctx.send(f"スターユーザーを{bl}にしました。")

    @commands.command()
    @commands.is_owner()
    @ut.runnable_check()
    async def globalmod(self, ctx, uid: int, bl: bool = True):
        await self.users.update(uid, gmod=int(bl))
        await ctx.send(f"グローバルモデレーターを{bl}にしました。")

    @commands.command()
    @commands.is_owner()
    @ut.runnable_check()
    async def userv(self, ctx, uid: int, bl: bool = True):
        await self.users.update(uid, sinapartner=int(bl))
        await ctx.send(f"該当ユーザーの認証状態を{bl}にしました。")

    @commands.command()
    @commands.cooldown(1, 30, type=commands.BucketType.user)
    @ut.runnable_check()
    async def globaldel(self, ctx, gmid: int):
        if not await self._is_moderator(ctx.author):
            await ctx.send(ONLY_MODERATORS)
            return
        post = await self.chat.find_post(gmid)
        if post is None:
            await ctx.send("削除するコンテンツが見つかりませんでした。")
            return
        await self.chat.delete(post)
        await ctx.send("削除が完了しました。")

    @commands.command()
    @commands.cooldown(1, 60, type=commands.BucketType.user)
    @ut.runnable_check()
    async def bulk_globaldel(self, ctx, *gmids: int):
        if not await self._is_moderator(ctx.author):
            await ctx.send(ONLY_MODERATORS)
            return
        deleted = 0
        for gmid in gmids:
            post = await self.chat.find_post(gmid)
            if post:
                await self.chat.delete(post)
                deleted += 1
                await asyncio.sleep(BULK_INTERVAL)
        await ctx.send(f"> 削除が完了しました。\n　{deleted}件")

    @commands.command()
    @ut.runnable_check()
    async def viewgban(self, ctx):
        if not await self._is_moderator(ctx.author):
            return
        async with ctx.typing():
            rows = await self.bot.cursor.fetchall("SELECT id, gnick, gbanhist FROM users WHERE gban = 1")
            lines = [
                f"ユーザー名:{await self._name(row['id'])},表示名:{row['gnick']},id:{row['id']},理由:{row['gbanhist']}"
                for row in rows]
        text = ut.cut("\n".join(lines), DESCRIPTION_LIMIT - 6)
        await ctx.send(embed=discord.Embed(
            title=f"banされたユーザーの一覧({len(rows)}名)", description=f"```{text}```", color=self.bot.ec))

    async def _name(self, user_id):
        try:
            return self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
        except discord.HTTPException:
            return "(不明)"


async def setup(bot):
    await bot.add_cog(m10s_gchat_mod(bot))

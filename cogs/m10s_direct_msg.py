import discord
from discord.ext import commands

import m10s_util as ut
from core import ui

ANSWER_SECONDS = 30


class m10s_direct_msg(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command()
    @commands.is_owner()
    @ut.runnable_check()
    async def send_dm(self, ctx, target_id: int, *, content: str):
        try:
            user = await self.bot.fetch_user(target_id)
        except discord.NotFound:
            await ctx.author.send("該当ユーザーが見つかりませんでした。")
            return
        except discord.HTTPException:
            await ctx.author.send("ユーザーの取得に失敗しました。")
            return
        answer, question = await ui.ask(
            ctx.author.send, ctx.author, f"`{user}`に```\n{content}```と送信してもよろしいですか？", "送信する",
            "キャンセル", timeout=ANSWER_SECONDS)
        if answer is None:
            await question.edit(content="タイムアウトしました。再度操作を行ってください。")
        elif answer:
            try:
                await user.send(content)
            except discord.HTTPException:
                await ctx.author.send("送信に失敗しました。")
            else:
                await ctx.author.send("送信しました。")
        else:
            await ctx.author.send("キャンセルしました。")


async def setup(bot):
    await bot.add_cog(m10s_direct_msg(bot))

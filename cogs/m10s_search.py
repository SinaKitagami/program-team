# -*- coding: utf-8 -*-

import asyncio

import discord
from discord.ext import commands
from googleapiclient.discovery import build
import wikipedia

from discord import app_commands

import m10s_util as ut



class search(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    @commands.command(hidden=True)
    @ut.is_team_sina()
    @ut.runnable_check()
    async def getby(self, ctx, k: str):
        await ctx.send(embed=ut.getEmbed("", await ctx._(k)))

    @commands.hybrid_group(name="search", description="検索系コマンド")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def search_commands(self,ctx):
        pass

    @search_commands.command(aliases=["jwp", "次の言葉でwikipedia調べて"],description="wikipedia検索")
    @app_commands.describe(word="検索文字列")
    @commands.cooldown(1, 10, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 10)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def wikipedia(self, ctx, *, word:str):
        try:
            async with ctx.message.channel.typing():
                wd = word
                sw = await asyncio.to_thread(wikipedia.search, wd, results=1)
                sw1 = sw[0].replace(" ", "_")
                sr = await asyncio.to_thread(wikipedia.page, sw1)
                embed = discord.Embed(
                    title=sw1, description=await asyncio.to_thread(lambda: sr.summary), color=self.bot.ec)
                embed.add_field(name=await ctx._("jwp-seemore"),
                                value=f"https://ja.wikipedia.org/wiki/{sw1}")
                try:
                    embed.set_image(url=(await asyncio.to_thread(lambda: sr.images))[0])
                except Exception:
                    # 失敗しても処理を継続するため、例外は意図的に無視する
                    pass
            await ctx.send(embed=embed)
        except Exception:
            try:
                async with ctx.message.channel.typing():
                    if not sw is None:
                        await ctx.send(await ctx._("jwp-found", wd, sw1))
            except Exception:
                await ctx.send(await ctx._("jwp-notfound"))

    @search_commands.command(aliases=["ニュース", "ニュースを見せて"],description="newsapi経由でニュースを表示します。")
    @commands.cooldown(1, 15, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 15)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def news(self, ctx):
        print(f'{ctx.message.author.name}({ctx.message.guild.name})_' +
              ctx.message.content)
        content = await self.bot.apple_util.get_as_json('https://newsapi.org/v2/top-headlines?country=jp&pagesize=5&apiKey='+self.bot.NAPI_TOKEN)
        embeds=[]
        for i in content['articles']:
            e=discord.Embed(title=i["title"],description=i["description"],color=self.bot.ec)
            e.add_field(name="もっと見る",value=i["url"])
            e.set_author(name=i["author"])
            e.set_footer(text=f"{i['content']}·using `https://newsapi.org/`")
            e.set_image(url=i["urlToImage"])
            embeds.append(e)
        page=0
        msg = await ctx.send(embed=embeds[0])
        await msg.add_reaction(self.bot.create_emoji_str("s_move_left",653161518195671041))
        await msg.add_reaction(self.bot.create_emoji_str('s_move_right',653161518170505216))
        while True:
            try:
                r, u = await self.bot.wait_for("reaction_add", check=lambda r, u: r.message.id == msg.id and u.id == ctx.message.author.id, timeout=30)
            except Exception:
                break
            try:
                await msg.remove_reaction(r, u)
            except Exception:
                # 失敗しても処理を継続するため、例外は意図的に無視する
                pass
            if str(r) == str(self.bot.create_emoji_str('s_move_right',653161518170505216)):
                if page == 4:
                    page = 0
                else:
                    page = page + 1
            elif str(r) == str(self.bot.create_emoji_str("s_move_left",653161518195671041)):
                if page == 0:
                    page = 4
                else:
                    page = page - 1
            await msg.edit(embed=embeds[page])



    def _search_youtube(self, word):
        with build("youtube", "v3", developerKey=self.bot.GAPI_TOKEN) as youtube:
            return youtube.search().list(part="id", q=word, type="video").execute()

    @search_commands.command(aliases=["次の言葉でyoutube調べて"], description="YouTube検索")
    @app_commands.describe(word="検索文字列")
    @commands.cooldown(1, 10, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 10)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def youtube(self, ctx, *, word:str):
        #try:
        async with ctx.message.channel.typing():
            search_response = await asyncio.to_thread(self._search_youtube, word)
            id = search_response['items'][0]['id']['videoId']
            await ctx.send(await ctx._("youtube-found", id))
        #except:
            #await ctx.send(await ctx._("youtube-notfound"))


async def setup(bot):
    await bot.add_cog(search(bot))

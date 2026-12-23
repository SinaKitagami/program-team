import asyncio

import discord
import wikipedia
from discord import app_commands
from discord.ext import commands
from googleapiclient.discovery import build

import m10s_util as ut
from core import ui

NEWS_URL = "https://newsapi.org/v2/top-headlines?country=jp&pagesize=5&apiKey="


def look_up(word):
    """Wikipediaのページの(題名, 要約, 画像のURL)。題名だけ分かるときは、要約がNone"""
    titles = wikipedia.search(word, results=1)
    if not titles:
        return None
    title = titles[0].replace(" ", "_")
    try:
        page = wikipedia.page(title, auto_suggest=False)
        summary = page.summary
    except (wikipedia.PageError, wikipedia.DisambiguationError):
        return title, None, None
    try:
        image = page.images[0]
    except (KeyError, IndexError, OSError):
        image = None
    return title, summary, image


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
    async def search_commands(self, ctx):
        pass

    @search_commands.command(aliases=["jwp", "次の言葉でwikipedia調べて"], description="wikipedia検索")
    @app_commands.describe(word="検索文字列")
    @commands.cooldown(1, 10, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 10)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def wikipedia(self, ctx, *, word: str):
        async with ctx.typing():
            found = await asyncio.to_thread(look_up, word)
        if found is None:
            await ctx.send(await ctx._("jwp-notfound"))
            return
        title, summary, image = found
        if summary is None:
            await ctx.send(ut.cut(await ctx._("jwp-found", word, title), 2000))
            return
        embed = discord.Embed(title=title, description=ut.cut(summary, 4096), color=self.bot.ec)
        embed.add_field(name=await ctx._("jwp-seemore"), value=f"https://ja.wikipedia.org/wiki/{title}")
        embed.set_image(url=image)
        await ctx.send(embed=embed)

    @search_commands.command(aliases=["ニュース", "ニュースを見せて"], description="newsapi経由でニュースを表示します。")
    @commands.cooldown(1, 15, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 15)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def news(self, ctx):
        async with ctx.typing():
            answer = await self.bot.apple_util.get_as_json(NEWS_URL + self.bot.NAPI_TOKEN)
        articles = answer["articles"]
        if not articles:
            await ctx.send("表示できるニュースがありませんでした。")
            return
        await ui.send_pages(ctx, len(articles), lambda number: self._article(articles[number]))

    def _article(self, article):
        embed = discord.Embed(
            title=ut.cut(article["title"] or "", 256), description=article["description"], color=self.bot.ec)
        embed.add_field(name="もっと見る", value=article["url"])
        embed.set_author(name=ut.cut(str(article["author"]), 256))
        embed.set_footer(text=f"{article['content']}·using `https://newsapi.org/`")
        embed.set_image(url=article["urlToImage"])
        return embed

    def _search_youtube(self, word):
        with build("youtube", "v3", developerKey=self.bot.GAPI_TOKEN) as youtube:
            return youtube.search().list(part="id", q=word, type="video").execute()

    @search_commands.command(aliases=["次の言葉でyoutube調べて"], description="YouTube検索")
    @app_commands.describe(word="検索文字列")
    @commands.cooldown(1, 10, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 10)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def youtube(self, ctx, *, word: str):
        async with ctx.typing():
            videos = (await asyncio.to_thread(self._search_youtube, word))["items"]
        if videos:
            await ctx.send(await ctx._("youtube-found", videos[0]["id"]["videoId"]))
        else:
            await ctx.send(await ctx._("jwp-notfound"))


async def setup(bot):
    await bot.add_cog(search(bot))

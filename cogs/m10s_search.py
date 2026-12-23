import asyncio

import discord
import wikipedia
from discord import app_commands
from discord.ext import commands
from googleapiclient.discovery import build

import m10s_util as ut
from core import slash, ui, youtube

NEWS_URL = "https://newsapi.org/v2/top-headlines?country=jp&pagesize=5"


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

    search_commands = slash.Group(name="search", description="検索系コマンド")

    @search_commands.command(description="wikipedia検索")
    @app_commands.describe(word="検索文字列")
    @app_commands.checks.cooldown(1, 10)
    async def wikipedia(self, ctx, *, word: str):
        await ctx.defer()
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

    @search_commands.command(description="newsapi経由でニュースを表示します。")
    @app_commands.checks.cooldown(1, 15)
    async def news(self, ctx):
        await ctx.defer()
        answer = await self.bot.apple_util.get_as_json(NEWS_URL, headers={"X-Api-Key": self.bot.NAPI_TOKEN})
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
        with build("youtube", "v3", developerKey=self.bot.GAPI_TOKEN) as client:
            return youtube.execute(client.search().list(part="id", q=word, type="video"))

    @search_commands.command(description="YouTube検索")
    @app_commands.describe(word="検索文字列")
    @app_commands.checks.cooldown(1, 10)
    async def youtube(self, ctx, *, word: str):
        await ctx.defer()
        videos = (await asyncio.to_thread(self._search_youtube, word))["items"]
        if videos:
            await ctx.send(await ctx._("youtube-found", videos[0]["id"]["videoId"]))
        else:
            await ctx.send(await ctx._("jwp-notfound"))


async def setup(bot):
    await bot.add_cog(search(bot))

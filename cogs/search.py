import asyncio
import html
from typing import Optional
from urllib.parse import quote

import aiohttp
import discord
import wikipedia
from discord import app_commands
from discord.ext import commands
from googleapiclient.discovery import build

import m10s_util as ut
from core import slash, ui, youtube
from core.card import Card, plain, plain_name

NEWS_URL = "https://api.currentsapi.services/v1/latest-news"
NEWS_COUNT = 5
NEWS_LIMIT = 300
NEWS_CREDIT = "[Powered by Currents News API](https://currentsapi.services/)"
SUMMARY_LIMIT = 3000
VIDEOS = 5
WORD_LIMIT = 200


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


class Videos(ui.Screen):
    """見つかった動画の1つを出し、ほかの動画をメニューで選べるようにする"""

    def __init__(self, ctx, videos):
        super().__init__(ctx.author)
        self.color = ctx.bot.ec
        self.videos = videos
        self.current = 0

    async def draw(self):
        video = self.videos[self.current]
        snippet = video["snippet"]
        card = Card(html.unescape(snippet["title"]), self.color)
        card.description = plain(html.unescape(snippet["channelTitle"]))
        card.images.append(snippet["thumbnails"]["high"]["url"])
        card.add_link("YouTubeで見る", f"https://www.youtube.com/watch?v={video['id']['videoId']}")
        container = card.container()
        if len(self.videos) > 1:
            container.add_item(ui.row(ui.select(self._choose, None, options=[
                discord.SelectOption(
                    label=ut.cut(html.unescape(found["snippet"]["title"]), 100), value=str(number),
                    description=ut.cut(html.unescape(found["snippet"]["channelTitle"]), 100) or None,
                    default=number == self.current)
                for number, found in enumerate(self.videos)])))
        return container

    async def _choose(self, interaction, values):
        self.current = int(values[0])
        await self.refresh(interaction)


class Search(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    search_commands = slash.Group(name="search", description="検索系コマンド")

    @search_commands.command(description="wikipedia検索")
    @app_commands.describe(word="検索文字列")
    @app_commands.checks.cooldown(1, 10)
    async def wikipedia(self, ctx, *, word: Optional[str]):
        if word is None:
            await ctx.ask("Wikipediaで調べる", word=ui.text_input("調べる言葉", max_length=WORD_LIMIT))
            return
        await ctx.defer()
        try:
            found = await asyncio.to_thread(look_up, word)
        except (wikipedia.WikipediaException, OSError, ValueError):
            self.bot.logger.warning("Wikipediaを調べられなかった", exc_info=True)
            await ctx.fail("今はWikipediaを調べられません。時間をおいて、もう一度試してください。")
            return
        if found is None:
            await ctx.fail("その言葉では見つかりませんでした。言葉を変えてお試しください。")
            return
        title, summary, image = found
        if summary is None:
            await ctx.send(ut.cut(f"wikipedia(日本)で{word}を検索したら、:https://ja.wikipedia.org/wiki/{title}\nが見つかりました。", 2000))
            return
        card = Card(title.replace("_", " "), self.bot.ec)
        card.description = ut.cut(summary, SUMMARY_LIMIT)
        if image:
            card.images.append(image)
        card.add_link("Wikipediaで読む", f"https://ja.wikipedia.org/wiki/{quote(title)}")
        await card.send(ctx)

    @search_commands.command(description="日本語の新しいニュースを表示します。")
    @app_commands.checks.cooldown(1, 15)
    async def news(self, ctx):
        await ctx.defer()
        try:
            articles = await self._fetch_news()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError):
            self.bot.logger.warning("ニュースを取得できなかった", exc_info=True)
            await ctx.fail("今はニュースを取得できません。時間をおいて、もう一度試してください。")
            return
        if not articles:
            await ctx.fail("表示できるニュースがありませんでした。")
            return
        await ui.send_pages(ctx, len(articles), lambda number: self._article(articles[number]))

    async def _fetch_news(self):
        headers = {"Authorization": f"Bearer {self.bot.NAPI_TOKEN}", "User-Agent": "sina-chan"}
        params = {"language": "ja", "page_size": NEWS_COUNT}
        async with self.bot.session.get(NEWS_URL, params=params, headers=headers) as response:
            response.raise_for_status()
            return ((await response.json())["news"] or [])[:NEWS_COUNT]

    def _article(self, article):
        card = Card(ut.cut(article.get("title") or "(題名なし)", 256), self.bot.ec)
        card.description = plain(ut.cut(article.get("description") or "", NEWS_LIMIT)) or None
        card.footer = f"{plain_name(ut.cut(article.get('author') or '不明', 256))}・{NEWS_CREDIT}"
        url = article.get("url") or ""
        if url.startswith(("https://", "http://")):
            card.add_link("記事を読む", url)
        return card.container()

    def _search_youtube(self, word):
        with build("youtube", "v3", developerKey=self.bot.GAPI_TOKEN) as client:
            return youtube.execute(client.search().list(part="snippet", q=word, type="video", maxResults=VIDEOS))

    @search_commands.command(description="YouTube検索")
    @app_commands.describe(word="検索文字列")
    @app_commands.checks.cooldown(1, 10)
    async def youtube(self, ctx, *, word: Optional[str]):
        if word is None:
            await ctx.ask("YouTubeで探す", word=ui.text_input("探す言葉", max_length=WORD_LIMIT))
            return
        await ctx.defer()
        try:
            videos = (await asyncio.to_thread(self._search_youtube, word))["items"]
        except Exception:
            self.bot.logger.warning("YouTubeの検索に失敗した", exc_info=True)
            await ctx.fail("今はYouTubeで検索できません。時間をおいてお試しください。")
            return
        if not videos:
            await ctx.fail("その言葉では見つかりませんでした。言葉を変えてお試しください。")
            return
        await Videos(ctx, videos).open(ctx)


async def setup(bot):
    await bot.add_cog(Search(bot))

import asyncio
import html
import re
from typing import Optional
from urllib.parse import quote, urlsplit

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash, ui, wikipedia
from core.card import Card, plain
from core.youtube import video_url

NEWS_FEATURE = "search_news"
NEWS_URL = "https://api.currentsapi.services/v1/latest-news"
NEWS_COUNT = 5
NEWS_DOMAIN = "jiji.com"
NEWS_SOURCE = "時事ドットコム"
NEWS_TITLE_END = re.compile(rf"\s*[：:]\s*{NEWS_SOURCE}\s*$")
NEWS_CREDIT = "[Powered by Currents News API](https://currentsapi.services/)"
SUMMARY_LIMIT = 3000
WORD_LIMIT = 200


def is_from_source(article):
    """指定した配信元の記事か。リンクが無いか壊れている記事も外す"""
    try:
        url = urlsplit(article.get("url") or "")
    except ValueError:
        return False
    return url.scheme in ("https", "http") and f".{url.hostname}".endswith(f".{NEWS_DOMAIN}")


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
        card.add_link("YouTubeで見る", video_url(video))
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
            found = await wikipedia.look_up(self.bot.session, word)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, KeyError):
            self.bot.logger.warning("Wikipediaを調べられなかった", exc_info=True)
            await ctx.fail("今はWikipediaを調べられません。時間をおいて、もう一度試してください。")
            return
        if found is None:
            await ctx.fail("その言葉では見つかりませんでした。言葉を変えてお試しください。")
            return
        title, summary, image = found
        url = f"{wikipedia.SITE}/wiki/{quote(title.replace(' ', '_'))}"
        if summary is None:
            await ctx.send(ut.cut(f"wikipedia(日本)で{word}を検索したら、:{url}\nが見つかりました。", 2000))
            return
        card = Card(title, self.bot.ec)
        card.description = ut.cut(summary, SUMMARY_LIMIT)
        if image:
            card.images.append(image)
        card.add_link("Wikipediaで読む", url)
        await card.send(ctx)

    @search_commands.command(description="日本語の新しいニュースを表示します。")
    @app_commands.checks.cooldown(1, 15)
    async def news(self, ctx):
        if not self._can_use_news(ctx):
            await ctx.fail("ニュースの表示は、ただいま準備中です。")
            return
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

    def _can_use_news(self, ctx):
        """featureが付いた人かサーバーで使える。0に付ければ全員が使える"""
        targets = (0, ctx.author.id, ctx.guild.id if ctx.guild else 0)
        return any(NEWS_FEATURE in self.bot.features_of(target) for target in targets)

    async def _fetch_news(self):
        headers = {"Authorization": f"Bearer {self.bot.NAPI_TOKEN}", "User-Agent": "sina-chan"}
        params = {"language": "ja", "page_size": NEWS_COUNT, "domain": NEWS_DOMAIN}
        async with self.bot.session.get(NEWS_URL, params=params, headers=headers) as response:
            response.raise_for_status()
            articles = (await response.json())["news"] or []
        return [article for article in articles if is_from_source(article)][:NEWS_COUNT]

    def _article(self, article):
        title = NEWS_TITLE_END.sub("", article.get("title") or "")
        card = Card(ut.cut(title or "(題名なし)", 256), self.bot.ec)
        card.footer = f"{NEWS_SOURCE}の記事・{NEWS_CREDIT}"
        card.add_link(f"{NEWS_SOURCE}へのリンク", article["url"])
        return card.container()

    @search_commands.command(description="YouTube検索")
    @app_commands.describe(word="検索文字列")
    @app_commands.checks.cooldown(1, 10)
    async def youtube(self, ctx, *, word: Optional[str]):
        if word is None:
            await ctx.ask("YouTubeで探す", word=ui.text_input("探す言葉", max_length=WORD_LIMIT))
            return
        await ctx.defer()
        try:
            videos = await self.bot.videos.find(word)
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

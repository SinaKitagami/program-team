import asyncio
import html
import re
from itertools import chain, zip_longest
from typing import NamedTuple
from urllib.parse import quote, urlsplit

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash, ui, wikipedia
from core.card import Card, plain
from core.youtube import video_url

NEWS_URL = "https://api.currentsapi.services/v1/latest-news"
NEWS_COUNT = 5
NEWS_CREDIT = "[Powered by Currents News API](https://currentsapi.services/)"
NEWS_ERRORS = (TimeoutError, aiohttp.ClientError, ValueError, KeyError)
SUMMARY_LIMIT = 3000
WORD_LIMIT = 200


class NewsSource(NamedTuple):
    """ニュースの配信元。featureを付けた人かサーバーで使える。0に付ければ全員が使える。
    domainは絞り込みに使い、hostsはリンク先がその配信元かを確かめるのに使う"""
    name: str
    feature: str
    domain: str
    hosts: tuple
    title_end: re.Pattern
    note: str | None = None

    def has(self, article):
        """この配信元の記事か。リンクが無いか壊れている記事も外す"""
        try:
            url = urlsplit(article.get("url") or "")
        except ValueError:
            return False
        return url.scheme in ("https", "http") and any(
            f".{url.hostname}".endswith(f".{host}") for host in self.hosts)


NEWS_SOURCES = (
    NewsSource("時事ドットコム", "news_jiji", "jiji.com", ("jiji.com",), re.compile(r"\s*[：:]\s*時事ドットコム\s*$")),
    NewsSource(
        "NHK", "news_nhk", "nhk.or.jp", ("nhk.or.jp", "web.nhk"), re.compile(r"\s*[|｜]\s*NHK(ニュース)?\s*$"),
        "記事を読むには、NHKの受信契約が必要な場合があります。"),
)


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
            container.add_item(ui.small("ほかの動画を選ぶ"))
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

    search_commands = slash.Group(name="search", description="言葉やニュース、動画を検索します。")

    @search_commands.command(description="Wikipediaで言葉を調べます。")
    @app_commands.describe(word="検索する言葉")
    @app_commands.checks.cooldown(1, 10)
    async def wikipedia(self, ctx, *, word: str | None):
        if word is None:
            await ctx.ask("Wikipediaで調べる", word=ui.text_input("調べる言葉", max_length=WORD_LIMIT))
            return
        await ctx.defer()
        try:
            found = await wikipedia.look_up(self.bot.session, word)
        except (TimeoutError, aiohttp.ClientError, OSError, ValueError, KeyError):
            self.bot.logger.warning("Wikipediaを調べられなかった", exc_info=True)
            await ctx.fail("今はWikipediaを調べられません。時間をおいて、もう一度お試しください。")
            return
        if found is None:
            await ctx.fail("その言葉では見つかりませんでした。言葉を変えてお試しください。")
            return
        title, summary, image = found
        url = f"{wikipedia.SITE}/wiki/{quote(title.replace(' ', '_'))}"
        if summary is None:
            card = Card(title, self.bot.ec)
            card.description = "同じ名前のものがいくつかあります。Wikipediaの一覧から選んでください。"
            card.add_link("Wikipediaで読む", url)
            await card.send(ctx)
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
        targets = (0, ctx.author.id, ctx.guild.id if ctx.guild else 0)
        sources = [
            source for source in NEWS_SOURCES
            if any(source.feature in self.bot.features_of(target) for target in targets)]
        if not sources:
            await ctx.fail("ニュースの表示は、ただいま準備中です。")
            return
        await ctx.defer()
        found = await asyncio.gather(*map(self._fetch_news, sources))
        pages = [page for page in chain(*zip_longest(*(pages or () for pages in found))) if page]
        if pages:
            await ui.send_pages(ctx, len(pages), lambda number: self._article(*pages[number]))
        elif None in found:
            await ctx.fail("今はニュースを取得できません。時間をおいて、もう一度お試しください。")
        else:
            await ctx.fail("表示できるニュースがありませんでした。")

    async def _fetch_news(self, source):
        """(配信元, 記事)の一覧。取得できなければNone"""
        headers = {"Authorization": f"Bearer {self.bot.NAPI_TOKEN}", "User-Agent": "sina-chan"}
        params = {"language": "ja", "page_size": NEWS_COUNT, "domain": source.domain}
        try:
            async with self.bot.session.get(NEWS_URL, params=params, headers=headers) as response:
                response.raise_for_status()
                articles = (await response.json())["news"] or []
        except NEWS_ERRORS:
            self.bot.logger.warning("%sのニュースを取得できなかった", source.name, exc_info=True)
            return None
        return [(source, article) for article in articles if source.has(article)][:NEWS_COUNT]

    def _article(self, source, article):
        title = source.title_end.sub("", article.get("title") or "")
        card = Card(ut.cut(title or "(題名なし)", 256), self.bot.ec)
        card.description = source.note and f"-# {source.note}"
        card.footer = f"{source.name}の記事・{NEWS_CREDIT}"
        card.add_link(f"{source.name}へのリンク", article["url"])
        return card.container()

    @search_commands.command(description="YouTubeで動画を探します。")
    @app_commands.describe(word="検索する言葉")
    @app_commands.checks.cooldown(1, 10)
    async def youtube(self, ctx, *, word: str | None):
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

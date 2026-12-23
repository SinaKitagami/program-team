import asyncio
import logging
from collections import defaultdict
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from googleapiclient.discovery import build

import m10s_util as ut
from core import music, slash, ui, youtube
from core.card import plain
from core.playlists import PlaylistScreen, read_playlists
from core.outbound import BlockedAddress, TooLarge, TooSlow, check_url
from core.music_panel import (
    MIN_SHUFFLE, NOT_IN_VOICE, NOT_PLAYING, OTHER_CHANNEL, Panel, QueueView, Refused, SongCard, SongModal, refusal)

logger = logging.getLogger("sina.music")

MESSAGE_LIMIT = 2000
MAX_SAVED_SONGS = 100
BOT_NOT_IN_VOICE = "ボイスチャンネルに参加していません。"
PAUSED = "一時停止中は使えません。再開してからお試しください。"
CANNOT_REMOVE = "その項目は取り除くことができません！"
SHUFFLED = "シャッフルしました。再生パネルや`/music queue`でご確認ください。"
SHUFFLE_CONDITION = "シャッフルに必要要件を満たしていません。(VCで音楽再生中で、3曲以上キューに入っている)"
YOUTUBE_REFUSED = (
    "この動画ソースは、Discordの規約変更の影響でサポートが終了しました。\n"
    "各個人でダウンロード→ファイルアップロードを経由して再生することは可能ですが、自己責任となります。")
SEARCH_FAILED = "現在検索ワードを用いた検索ができません。URLをお試しください。"


def as_url(text):
    """URLならそのURL、違えばNone。<>で囲んだものも受け付ける"""
    if text.startswith("<") and text.endswith(">"):
        text = text[1:-1]
    return text if text.startswith(("http://", "https://")) else None


class m10s_music(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.youtube = build("youtube", "v3", developerKey=bot.GAPI_TOKEN)
        self._search_lock = asyncio.Lock()
        self._loading = defaultdict(asyncio.Lock)

    async def cog_load(self):
        await asyncio.to_thread(music.clear_folder)

    async def cog_unload(self):
        for player in list(self.bot.players.values()):
            await player.close()

    def _panel(self, player):
        return Panel(self, player)

    def _locate(self, ctx):
        """操作するVCと、ほかのサーバーから操作しているか。別のサーバーで聞いている曲も操作できる"""
        voice = ctx.guild.voice_client
        if voice and ctx.author.voice:
            if voice.channel != ctx.author.voice.channel:
                raise Refused(OTHER_CHANNEL)
            return self.bot.players.get(ctx.guild.id), False
        player = music.find_player(self.bot, ctx.author.id)
        if player:
            return player, True
        raise Refused(NOT_IN_VOICE if voice else BOT_NOT_IN_VOICE)

    async def _operate(self, ctx, action, *args, remote):
        """操作して結果を伝える。remoteは、ほかのサーバーから操作したときの(操作, 結果)"""
        try:
            player, is_remote = self._locate(ctx)
            if player is None:
                raise Refused(NOT_PLAYING)
            guild, channel = player.guild, player.panel.channel if player.panel else player.channel
            text = await action(player, *args)
        except Refused as refused:
            await ctx.fail(str(refused))
            return
        if not is_remote:
            await ctx.send(text, ephemeral=True)
            return
        done, result = remote
        try:
            await channel.send(
                view=ui.note(f"{plain(str(ctx.author))}が、他のサーバーから{done}しました。"), delete_after=5)
        except discord.HTTPException:
            pass
        await ctx.send(result.format(guild=guild.name), ephemeral=True)

    async def resume(self, player):
        player.voice.resume()
        await player.update_panel()
        return "再生を再開しました。"

    async def pause(self, player):
        player.voice.pause()
        await player.update_panel()
        return "一時停止しました。ボイスチャットを出ても構いません。"

    async def stop(self, player):
        await player.close()
        return "切断しました。"

    def _check_playing(self, player):
        if not player.voice or not player.voice.is_playing():
            raise Refused(PAUSED if player.is_paused else NOT_PLAYING)

    async def skip_song(self, player, count):
        self._check_playing(player)
        player.skip(count)
        return "曲をスキップしました。"

    async def set_volume(self, player, percent):
        self._check_playing(player)
        player.set_volume(percent / 100)
        await player.update_panel()
        return "ボリュームを調節しました。"

    async def set_loop(self, player, enabled):
        player.loop = enabled
        await player.update_panel()
        return f"きりかえました。\n今のキューのループ状態:{enabled}"

    async def shuffle(self, player):
        if len(player.queue) < MIN_SHUFFLE:
            raise Refused(SHUFFLE_CONDITION)
        player.shuffle()
        await player.update_panel()
        return SHUFFLED

    async def remove_song(self, player, index):
        if not 1 < index <= len(player.queue):
            raise Refused(CANNOT_REMOVE)
        player.remove(index - 1)
        await player.update_panel()
        return f"キューの{index}番目の項目を取り除きました！"

    music_group = slash.Group(name="music", description="音楽機能です。")

    @music_group.command(name="join", description="あなたが参加しているVCに接続します。")
    @slash.guild_only()
    async def join_(self, ctx):
        await self._join(ctx)

    async def _join(self, ctx):
        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.fail(NOT_IN_VOICE)
            return
        if ctx.voice_client:
            await ctx.fail(f"すでに{ctx.voice_client.channel.name}に接続しています。")
            return
        await ctx.defer(ephemeral=True)
        try:
            await self._connect(ctx)
        except Refused as refused:
            await ctx.fail(str(refused))
        else:
            await ctx.send(f"{ctx.voice_client.channel.name}に接続しました。", ephemeral=True)

    @staticmethod
    async def _connect(ctx):
        """実行した人のVCにつなぐ。つながっていれば何もしない"""
        if ctx.voice_client:
            return
        if not ctx.author.voice or not ctx.author.voice.channel:
            raise Refused(NOT_IN_VOICE)
        try:
            await ctx.author.voice.channel.connect()
        except asyncio.TimeoutError as error:
            raise Refused("接続のタイムアウト！") from error

    @music_group.command(name="stop", description="再生をやめ、VCから切断します。")
    @slash.guild_only()
    async def stop_(self, ctx):
        voice = ctx.voice_client
        if voice and ctx.guild.id not in self.bot.players and ctx.author.voice and (
                voice.channel == ctx.author.voice.channel):
            await voice.disconnect()
            await ctx.send("切断しました。", ephemeral=True)
            return
        await self._operate(ctx, self.stop, remote=("切断", "{guild}のVCから、切断しました。"))

    @music_group.command(name="play", description="楽曲を再生します。")
    @app_commands.describe(
        text="楽曲を特定するためのもの(検索ワード/URL/memo:[メモ名]/list:[リスト名]/activity:[ユーザーID] ([]は省略))")
    @slash.guild_only()
    async def play_(self, ctx, *, text: Optional[str] = "", file: Optional[discord.Attachment] = None):
        player = self.bot.players.get(ctx.guild.id)
        if player and player.is_paused:
            await ctx.defer()
            await ctx.send(await self.resume(player))
            return
        reason = refusal(player, ctx.author) if player else None
        if not ctx.voice_client and not ctx.author.voice:
            reason = NOT_IN_VOICE
        if reason:
            await ctx.fail(reason)
        elif file or text:
            await ctx.defer()
            await self.request(ctx, text, file)
        else:
            await ctx.open(SongModal(self))

    async def request(self, ctx, text, file=None):
        """VCにつなぎ、曲を探して順番待ちに入れる。再生していなければ始める。1つのサーバーでは1件ずつ進める"""
        try:
            await self._connect(ctx)
        except Refused as refused:
            await ctx.fail(str(refused))
            return
        async with self._loading[ctx.guild.id]:
            await self._enqueue(ctx, text, file)

    async def _enqueue(self, ctx, text, file):
        requestor, guild, announced = ctx.author, ctx.guild, False
        try:
            if file:
                song = await music.from_attachment(file, requestor)
                await self._add(ctx, [song], announce=True)
                return
            save = text.startswith("dl:") and as_url(text[3:]) is not None
            urls = [text[3:]] if save else await self._find_urls(requestor, guild, text)
            for url in urls:
                songs, is_playlist = await self._load(url, guild, requestor, save)
                await self._add(ctx, songs, announce=not announced, is_playlist=is_playlist)
                announced = True
        except Refused as refused:
            await ctx.fail(str(refused))
        except BlockedAddress:
            await ctx.fail("そのURLは再生できません。")
        except TooSlow:
            await ctx.fail("時間がかかりすぎたため、処理を中止しました。")
        except music.NoSpace:
            await ctx.fail("保存する場所の空きが足りないため、ファイルを再生できません。時間をおいてお試しください。")
        except TooLarge:
            await ctx.fail("ファイルが大きすぎます。100MBまでのファイルを再生できます。")

    async def _add(self, ctx, songs, *, announce, is_playlist=False):
        if not songs:
            raise Refused("再生できる楽曲がありません。処理を中止します。")
        player = self.bot.players.get(ctx.guild.id)
        if player:
            text = (f"キューにプレイリスト内の動画{len(songs)}本を追加します。" if is_playlist
                    else f"`{songs[0].title}`をキューに追加します。")
        else:
            text = (f"プレイリストより、{len(songs)}本の再生を開始します。" if is_playlist
                    else f"`{songs[0].title}`の再生を開始します。")
        if announce:
            try:
                await ctx.send(ut.cut(text, MESSAGE_LIMIT))
            except BaseException:
                for song in songs:
                    music.release(song)
                raise
        player = self.bot.players.get(ctx.guild.id)
        if player:
            await player.add(songs)
        else:
            music.Player(self.bot, ctx.guild, ctx.channel, songs, self._panel)

    def _allows_youtube(self, guild):
        return any("unlock_ytmusic" in self.bot.features_of(target) for target in (0, guild.id))

    async def _load(self, url, guild, requestor, save):
        """URLの曲の一覧と、再生リストかどうか"""
        if url.endswith(".mp3"):
            return [await music.from_mp3(url, requestor.id, save=save)], False
        await check_url(url)
        info = await music.extract(url)
        is_playlist = info.get("_type") == "playlist"
        entries = [entry for entry in info["entries"] if entry] if is_playlist else [info]
        if not self._allows_youtube(guild) and any(
                entry["extractor"].startswith("youtube") for entry in (info, *entries)):
            raise Refused(YOUTUBE_REFUSED)
        if save and len(entries) > MAX_SAVED_SONGS:
            raise Refused(f"`dl:`で再生できるプレイリストは、{MAX_SAVED_SONGS}曲までです。")
        songs = await asyncio.gather(*(
            music.from_info(entry, requestor.id, save=save) for entry in entries), return_exceptions=True)
        error = next((song for song in songs if isinstance(song, BaseException)), None)
        if error:
            for song in songs:
                if isinstance(song, music.Song):
                    music.release(song)
            raise error
        return songs, is_playlist

    async def _find_urls(self, requestor, guild, text):
        if url := as_url(text):
            return [url]
        if text.startswith("list:"):
            songs = (await read_playlists(self.bot, requestor.id)).get(text[5:])
            if not songs:
                raise Refused(
                    "該当名称のプレイリストが見つかりません。\n`/music playlist`で管理できます。")
            return self._only_urls(songs)
        if text.startswith("memo:"):
            row = await self.bot.cursor.fetchone("SELECT memo FROM users WHERE id = %s", (requestor.id,))
            memo = ut.loads(row and row["memo"], {}).get(text[5:])
            if memo is None:
                raise Refused("該当名称のメモが見つかりません。")
            return self._only_urls(memo.split("\n"))
        if text == "activity:":
            text = self._listening(guild.get_member(requestor.id))
        if not self._allows_youtube(guild):
            raise Refused(YOUTUBE_REFUSED)
        return [await self._search(text)]

    @staticmethod
    def _only_urls(lines):
        urls = [url for url in map(as_url, lines) if url]
        if not urls:
            raise Refused("再生できる楽曲がありません。処理を中止します。")
        return urls

    @staticmethod
    def _listening(member):
        """Spotifyで聞いている曲の名前"""
        activity = next((activity for activity in member.activities if activity.name == "Spotify"), None)
        if activity is None:
            raise Refused("プレイ中のActivityがSpotifyではありません。")
        title = getattr(activity, "title", None) or activity.details
        artist = getattr(activity, "artist", None) or activity.state
        return f"{title} {artist}"

    async def _search(self, words):
        request = self.youtube.search().list(part="id", q=words, type="video")
        try:
            async with self._search_lock:
                found = await asyncio.to_thread(youtube.execute, request)
        except Exception as error:
            logger.warning("YouTubeの検索に失敗した", exc_info=True)
            raise Refused(SEARCH_FAILED) from error
        if not found["items"]:
            raise Refused("動画が見つかりませんでした。")
        return f"https://www.youtube.com/watch?v={found['items'][0]['id']['videoId']}"

    @music_group.command(description="曲をスキップします。")
    @slash.guild_only()
    async def skip(self, ctx, index: Optional[int] = 1):
        await self._operate(
            ctx, self.skip_song, index,
            remote=("スキップ", "{guild}のVCの曲をスキップしました。"))

    @music_group.command(name="volume", description="ボリュームを変更します。")
    @app_commands.describe(vol="調整する音量(%)")
    @slash.guild_only()
    async def chvol(self, ctx, vol: float):
        await self._operate(
            ctx, self.set_volume, vol,
            remote=("音量調整", "{guild}のVCの音量を変更しました。"))

    @music_group.command(name="panel", description="再生中の曲と操作パネルを、このチャンネルに出します。")
    @slash.guild_only()
    async def show_panel(self, ctx):
        try:
            player, is_remote = self._locate(ctx)
        except Refused as refused:
            await ctx.fail(str(refused) if str(refused) == OTHER_CHANNEL else NOT_PLAYING)
            return
        if player is None or not player.queue:
            await ctx.fail(NOT_PLAYING)
        elif is_remote:
            await ctx.send(
                view=SongCard(player, f"🎵 {player.guild.name}で再生中"), ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())
        else:
            await ctx.defer(ephemeral=True)
            try:
                await player.show_panel(ctx.channel)
            except discord.HTTPException:
                await ctx.fail("このチャンネルに投稿できませんでした。私の権限を確認してください。")
            else:
                await ctx.send("操作パネルを出しました。", ephemeral=True)

    @music_group.command(description="楽曲キューを表示します。")
    @slash.guild_only()
    async def queue(self, ctx):
        player = self.bot.players.get(ctx.guild.id)
        if ctx.voice_client is None:
            await ctx.fail(BOT_NOT_IN_VOICE)
        elif player is None:
            await ctx.fail("現在キューには何もありません。")
        elif not ctx.author.voice:
            await ctx.fail(NOT_IN_VOICE)
        elif ctx.voice_client.channel != ctx.author.voice.channel:
            await ctx.fail(OTHER_CHANNEL)
        else:
            await QueueView(self, player, ctx.author).open(ctx, ephemeral=True)

    @music_group.command(name="playlist", description="自分のプレイリストを確認したり、変えたりします。")
    async def playlist(self, ctx):
        await self.bot.settings.ensure_user(ctx.author)
        await PlaylistScreen(ctx).open(ctx, ephemeral=True)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, _before, after):
        guild = member.guild
        player = self.bot.players.get(guild.id)
        if member.id == guild.me.id and after.channel is None:
            if player:
                await player.on_kicked()
            return
        if not guild.me.voice or not guild.voice_client:
            return
        if any(not listener.bot for listener in guild.me.voice.channel.members) or guild.voice_client.is_paused():
            return
        if player is None:
            await guild.voice_client.disconnect()
            return
        channel = player.panel.channel if player.panel else player.channel
        deleted = await player.close()
        try:
            await channel.send(view=ui.note("参加者がいなくなったため、自動退出を行いました。"))
            if not deleted:
                await channel.send(view=ui.note("操作パネルを削除できませんでした。", color=ui.ERROR_COLOR))
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(m10s_music(bot))

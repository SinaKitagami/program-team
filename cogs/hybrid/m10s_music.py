import asyncio
import logging
import math
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from googleapiclient.discovery import build

import m10s_util as ut
from core import music
from core.outbound import BlockedAddress, TooLarge, check_url
from core.ui import InputModal, report, send_pages

logger = logging.getLogger("sina.music")

ANSWER_SECONDS = 30
SONGS_PER_PAGE = 5
TITLE_LIMIT = 256
FIELD_LIMIT = 1024
MESSAGE_LIMIT = 2000
MIN_SHUFFLE = 3
OTHER_CHANNEL = "現在再生中のVCは、あなたが参加しているVCではありません！"
NOT_IN_VOICE = "あなたがこのサーバーでボイスチャンネルに接続していません！"
BOT_NOT_IN_VOICE = "ボイスチャンネルに参加していません。"
NOT_PLAYING = "再生中の曲はありません。"
PAUSED = "一時停止中は使えません。再開してからお試しください。"
CANNOT_REMOVE = "> エラー\n　その項目は取り除くことができません！"
SHUFFLED = "> シャッフル\n　シャッフルしました。再生パネルや`s-view_q`でご確認ください。"
SHUFFLE_CONDITION = "シャッフルに必要要件を満たしていません。(VCで音楽再生中で、3曲以上キューに入っている)"
YOUTUBE_REFUSED = (
    "この動画ソースは、Discordの規約変更の影響でサポートが終了しました。\n"
    "各個人でダウンロード→ファイルアップロードを経由して再生することは可能ですが、自己責任となります。")
SEARCH_FAILED = "> 検索エラー\n　現在検索ワードを用いた検索ができません。URLをお試しください。"


class Refused(Exception):
    """操作できない理由を利用者に伝える。remoteは、ほかのサーバーから操作したときの文"""

    def __init__(self, text, remote=None):
        super().__init__(text)
        self.remote = remote or text


def as_url(text):
    """URLならそのURL、違えばNone。<>で囲んだものも受け付ける"""
    if text.startswith("<") and text.endswith(">"):
        text = text[1:-1]
    return text if text.startswith(("http://", "https://")) else None


def cut_link(title, url):
    return f"[{ut.cut(title, TITLE_LIMIT)}]({url})" if url else ut.cut(title, TITLE_LIMIT)


def song_embed(song):
    embed = discord.Embed(
        title="再生中の曲",
        description=f"{cut_link(song.title, song.url)}\nアップロードチャンネル:[{song.author}]({song.author_url})\n"
                    f"ソース:{song.source}")
    return embed.set_thumbnail(url=song.thumbnail or None)


def panel_embed(player):
    current = player.queue[0]
    embed = discord.Embed(
        title="思惟奈ちゃん-ミュージック操作パネル", description=f"キューの曲数:{len(player.queue)}曲", color=player.bot.ec)
    embed.set_footer(text="⬇:パネルを下に持ってくる")
    if player.is_paused:
        embed.add_field(name="現在一時停止中", value="再開には`s-play`か▶ボタン", inline=False)
    if len(player.queue) > 1:
        following = cut_link(player.queue[1].title, player.queue[1].url)
    else:
        following = cut_link(current.title, current.url) if player.loop else "再生終了"
    embed.add_field(name="再生中の曲:", value=cut_link(current.title, current.url), inline=False)
    embed.add_field(name="次の曲:", value=following, inline=False)
    embed.add_field(name="ループ:", value=player.loop)
    embed.add_field(name="ボリューム:", value=round(player.volume * 100))
    return embed.set_thumbnail(url=current.thumbnail or None)


class PanelView(discord.ui.View):
    """音楽パネルのボタン。結果は押した人だけに見せる"""

    def __init__(self, cog, player):
        super().__init__(timeout=None)
        self.cog = cog
        self.player = player

    async def on_error(self, interaction, error, item):
        await report(interaction, error, "音楽パネル")

    async def interaction_check(self, interaction):
        voice = self.player.voice
        if self.cog.bot.players.get(interaction.guild_id) is not self.player or voice is None:
            reason = NOT_PLAYING
        elif interaction.user.voice is None:
            reason = NOT_IN_VOICE
        elif interaction.user.voice.channel != voice.channel:
            reason = OTHER_CHANNEL
        else:
            return True
        await interaction.response.send_message(reason, ephemeral=True)
        return False

    async def _run(self, interaction, action, *args):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            text = await action(self.player, *args)
        except Refused as refused:
            text = str(refused)
        await interaction.followup.send(text, ephemeral=True)

    @discord.ui.button(emoji="▶")
    async def play(self, interaction, _button):
        if self.player.is_paused:
            await self._run(interaction, self.cog.resume)
        else:
            await interaction.response.send_modal(SongModal(self.cog, self.player))

    @discord.ui.button(emoji="⏸")
    async def pause(self, interaction, _button):
        await self._run(interaction, self.cog.pause)

    @discord.ui.button(emoji="⏹")
    async def stop_playing(self, interaction, _button):
        await self._run(interaction, self.cog.stop)

    @discord.ui.button(emoji="⏭")
    async def skip(self, interaction, _button):
        await self._run(interaction, self.cog.skip_song, 1)

    @discord.ui.button(emoji="🔁")
    async def loop(self, interaction, _button):
        await self._run(interaction, self.cog.set_loop, not self.player.loop)

    @discord.ui.button(emoji="🔀")
    async def shuffle(self, interaction, _button):
        await self._run(interaction, self.cog.shuffle)

    @discord.ui.button(emoji="🔼")
    async def louder(self, interaction, _button):
        await self._run(interaction, self.cog.set_volume, self.player.volume * 100 + 10)

    @discord.ui.button(emoji="🔽")
    async def quieter(self, interaction, _button):
        await self._run(interaction, self.cog.set_volume, self.player.volume * 100 - 10)

    @discord.ui.button(emoji="⬇")
    async def move_down(self, interaction, _button):
        await interaction.response.defer()
        await self.player.show_panel(interaction.channel)


class SongModal(InputModal, title="曲を追加する"):
    def __init__(self, cog, player):
        super().__init__()
        self.cog = cog
        self.player = player
        self.text = discord.ui.TextInput()
        self.add_item(discord.ui.Label(text="検索するワード/URL", component=self.text))

    async def on_submit(self, interaction):
        await interaction.response.send_message("> 処理を開始します。", ephemeral=True)
        await self.cog.enqueue(interaction.user, interaction.guild, interaction.channel, self.text.value)


class m10s_music(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.youtube = build("youtube", "v3", developerKey=bot.GAPI_TOKEN)
        self._search_lock = asyncio.Lock()

    async def cog_load(self):
        await asyncio.to_thread(music.clear_folder)

    async def cog_unload(self):
        for player in list(self.bot.players.values()):
            await player.close()

    def _panel(self, player):
        return {"embed": panel_embed(player), "view": PanelView(self, player)}

    def _locate(self, ctx):
        """操作するVCと、ほかのサーバーから操作しているか。スラッシュなら、別のサーバーで聞いている曲も操作できる"""
        voice = ctx.guild.voice_client
        if voice and ctx.author.voice:
            if voice.channel != ctx.author.voice.channel:
                raise Refused(OTHER_CHANNEL)
            return self.bot.players.get(ctx.guild.id), False
        player = music.find_player(self.bot, ctx.author.id) if ctx.interaction else None
        if player:
            return player, True
        raise Refused(NOT_IN_VOICE if voice else BOT_NOT_IN_VOICE)

    async def _operate(self, ctx, action, *args, remote=None, ephemeral=True):
        """操作して結果を伝える。remoteは、ほかのサーバーから操作したときの(見出し, 操作, 結果)"""
        guild, is_remote = ctx.guild, False
        try:
            player, is_remote = self._locate(ctx)
            if player is None:
                raise Refused(NOT_PLAYING)
            guild, channel = player.guild, player.panel.channel if player.panel else player.channel
            text = await action(player, *args)
        except Refused as refused:
            text = refused.remote.format(guild=guild.name) if is_remote else str(refused)
            await ctx.send(text, ephemeral=True)
            return
        if not is_remote or remote is None:
            await ctx.send(text, ephemeral=ephemeral)
            return
        title, done, result = remote
        try:
            await channel.send(f"> {title}\n　{ctx.author}が、他のサーバーから{done}しました。", delete_after=5)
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
            raise Refused(
                f"> シャッフルエラー\n　{SHUFFLE_CONDITION}",
                remote=f"> リモートシャッフルエラー\n　{{guild}}で、{SHUFFLE_CONDITION}")
        player.shuffle()
        await player.update_panel()
        return SHUFFLED

    async def _remove_song(self, player, index):
        if not 1 < index <= len(player.queue):
            raise Refused(CANNOT_REMOVE)
        player.remove(index - 1)
        await player.update_panel()
        return f"> キューの{index}番目の項目を取り除きました！"

    @commands.hybrid_group(name="music", description="音楽機能です。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def music_group(self, ctx):
        pass

    @music_group.command(name="join", aliases=["invc"], description="あなたが参加しているVCに接続します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def join_(self, ctx):
        if not ctx.author.voice or not ctx.author.voice.channel:
            await ctx.send(NOT_IN_VOICE, ephemeral=True)
            return
        if ctx.voice_client:
            await ctx.send(f"すでに{ctx.voice_client.channel.name}に接続しています。", ephemeral=True)
            return
        if not ctx.interaction or not ctx.interaction.response.is_done():
            await ctx.defer(ephemeral=True)
        try:
            await ctx.author.voice.channel.connect()
        except asyncio.TimeoutError:
            await ctx.send("接続のタイムアウト！")
        else:
            await ctx.send(f"{ctx.voice_client.channel.name}に接続しました。", ephemeral=True)

    @music_group.command(name="stop", aliases=["leave"], description="再生をやめ、VCから切断します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def stop_(self, ctx):
        voice = ctx.voice_client
        if voice and ctx.guild.id not in self.bot.players and ctx.author.voice and (
                voice.channel == ctx.author.voice.channel):
            await voice.disconnect()
            await ctx.send("切断しました。", ephemeral=True)
            return
        await self._operate(ctx, self.stop, remote=("リモート切断", "切断", "> リモート切断\n　{guild}のVCから、切断しました。"))

    @music_group.command(name="pause", description="再生中の曲を一時停止します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def pause_(self, ctx):
        await self._operate(
            ctx, self.pause, ephemeral=False,
            remote=("リモート一時停止", "一時停止", "> リモート一時停止\n　{guild}で再生中の音楽を一時停止しました。"))

    @music_group.command(name="play", aliases=["p"], description="楽曲を再生します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(
        text="楽曲を特定するためのもの(検索ワード/URL/memo:[メモ名]/list:[リスト名]/activity:[ユーザーID] ([]は省略))")
    @commands.guild_only()
    async def play_(self, ctx, *, text: Optional[str] = "", file: Optional[discord.Attachment] = None):
        async with ctx.typing():
            if not ctx.voice_client:
                await ctx.invoke(self.join_)
                if not ctx.voice_client:
                    return
            player = self.bot.players.get(ctx.guild.id)
            if player and player.is_paused:
                await ctx.send(await self.resume(player))
                return
            if not file and not text:
                text = await self._ask_song(ctx)
                if text is None:
                    return
            if ctx.interaction:
                await ctx.send("> 処理を開始します。", ephemeral=True)
            await self.enqueue(ctx.author, ctx.guild, ctx.channel, text, file)

    async def _ask_song(self, ctx):
        await ctx.send("検索するワード/URLを入力してください")
        try:
            answer = await self.bot.wait_for(
                "message", check=lambda m: m.author == ctx.author and m.channel == ctx.channel, timeout=ANSWER_SECONDS)
        except asyncio.TimeoutError:
            await ctx.send("タイムアウトしました。")
            return None
        return answer.content

    async def enqueue(self, requestor, guild, channel, text="", file=None):
        """曲を探して順番待ちに入れる。再生していなければ始める"""
        announced = False
        try:
            if file:
                song = await music.from_attachment(file, requestor)
                await self._add(guild, channel, [song], announce=True)
                return
            save = text.startswith("dl:") and as_url(text[3:]) is not None
            urls = [text[3:]] if save else await self._find_urls(requestor, guild, text)
            for url in urls:
                songs, is_playlist = await self._load(url, guild, requestor, save)
                await self._add(guild, channel, songs, announce=not announced, is_playlist=is_playlist)
                announced = True
        except Refused as refused:
            await channel.send(str(refused))
        except BlockedAddress:
            await channel.send("> 音楽再生\n　そのURLは再生できません。")
        except TooLarge:
            await channel.send("> 音楽再生\n　ファイルが大きすぎます。100MBまでのファイルを再生できます。")

    async def _add(self, guild, channel, songs, *, announce, is_playlist=False):
        if not songs:
            raise Refused("再生できる楽曲がありません。処理を中止します。")
        player = self.bot.players.get(guild.id)
        if player:
            text = (f"キューにプレイリスト内の動画{len(songs)}本を追加します。" if is_playlist
                    else f"`{songs[0].title}`をキューに追加します。")
        else:
            text = (f"プレイリストより、{len(songs)}本の再生を開始します。" if is_playlist
                    else f"`{songs[0].title}`の再生を開始します。")
        if announce:
            await channel.send(ut.cut(text, MESSAGE_LIMIT))
        player = self.bot.players.get(guild.id)
        if player:
            await player.add(songs)
        else:
            music.Player(self.bot, guild, channel, songs, self._panel)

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
        return await asyncio.gather(*(
            music.from_info(entry, requestor.id, save=save) for entry in entries)), is_playlist

    async def _find_urls(self, requestor, guild, text):
        if url := as_url(text):
            return [url]
        if text.startswith("list:"):
            songs = (await self._playlists(requestor)).get(text[5:])
            if not songs:
                raise Refused(
                    "> 音楽再生\n　該当名称のプレイリストが見つかりません。\n　`/music playlist_manager`で管理できます。")
            return self._only_urls(songs)
        if text.startswith("memo:"):
            row = await self.bot.cursor.fetchone("SELECT memo FROM users WHERE id = %s", (requestor.id,))
            memo = ut.loads(row and row["memo"], {}).get(text[5:])
            if memo is None:
                raise Refused("> 音楽再生\n　該当名称のメモが見つかりません。")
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
                found = await asyncio.to_thread(request.execute)
        except Exception as error:
            logger.warning("YouTubeの検索に失敗した", exc_info=True)
            raise Refused(SEARCH_FAILED) from error
        if not found["items"]:
            raise Refused("動画が見つかりませんでした。")
        return f"https://www.youtube.com/watch?v={found['items'][0]['id']['videoId']}"

    @music_group.command(description="曲をスキップします。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def skip(self, ctx, index: Optional[int] = 1):
        await self._operate(
            ctx, self.skip_song, index,
            remote=("リモートスキップ", "スキップ", "> リモートスキップ\n　{guild}のVCの曲をスキップしました。"))

    @music_group.command(name="volume", aliases=["chvol", "vol"], description="ボリュームを変更します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(vol="調整する音量(%)")
    @commands.guild_only()
    async def chvol(self, ctx, vol: float):
        await self._operate(
            ctx, self.set_volume, vol,
            remote=("リモート音量調整", "音量調整", "> リモート音量調整\n　{guild}のVCの音量を変更しました。"))

    @music_group.command(aliases=["np"], description="再生中楽曲について表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def playingmusic(self, ctx):
        try:
            player, is_remote = self._locate(ctx)
        except Refused as refused:
            text = str(refused) if str(refused) == OTHER_CHANNEL else NOT_PLAYING
            await ctx.send(text, ephemeral=True)
            return
        if player is None or not player.voice.is_playing():
            await ctx.send(NOT_PLAYING, ephemeral=True)
            return
        text = (f"> リモート確認\n> {player.guild.name}で現在再生している楽曲" if is_remote
                else "> このサーバーで現在再生している楽曲")
        await ctx.send(text, embed=song_embed(player.queue[0]), ephemeral=True)

    @music_group.command(aliases=["plist", "view_q"], description="楽曲キューを表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(pg="始めに表示するページ(1ページ当たり5項目)")
    @commands.guild_only()
    async def queue(self, ctx, pg: Optional[int] = 1):
        player = self.bot.players.get(ctx.guild.id)
        if ctx.voice_client is None:
            await ctx.send(BOT_NOT_IN_VOICE)
        elif player is None:
            await ctx.send("現在キューには何もありません。")
        elif not ctx.author.voice:
            await ctx.send(NOT_IN_VOICE, ephemeral=True)
        elif ctx.voice_client.channel != ctx.author.voice.channel:
            await ctx.send(OTHER_CHANNEL, ephemeral=True)
        elif not 1 <= pg <= self._count_pages(player):
            await ctx.send(f"そのページはありません。1から{self._count_pages(player)}までで指定してください。", ephemeral=True)
        else:
            await send_pages(
                ctx, self._count_pages(player), lambda page: self._queue_embed(player, page), first=pg - 1)

    @staticmethod
    def _count_pages(player):
        return math.ceil(len(player.queue) / SONGS_PER_PAGE)

    def _queue_embed(self, player, page):
        embed = discord.Embed(title="キューの中身", description=f"全{len(player.queue)}曲")
        for song in player.queue[SONGS_PER_PAGE * page:SONGS_PER_PAGE * (page + 1)]:
            embed.add_field(name=ut.cut(song.title, TITLE_LIMIT), value=ut.cut(
                f"[動画]({song.url})/[アップロードチャンネル]({song.author_url})\nソース:{song.source}/{song.kind}\n"
                f"追加メンバー:<@{song.requestor_id}>", FIELD_LIMIT))
        return embed.set_footer(text=f"page:{page + 1}/{self._count_pages(player)}")

    @music_group.command(aliases=["loop", "repeat"], description="ループ状況の確認や変更ができます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(is_enable="ループを有効にするかどうか")
    @commands.guild_only()
    async def loop_q(self, ctx, is_enable: Optional[bool] = None):
        if is_enable is None:
            async def show(player):
                return f"今のキューのループ状態:{player.loop}"
            await self._operate(ctx, show)
            return
        await self._operate(
            ctx, self.set_loop, is_enable,
            remote=("リモートループ切替", "ループ状況を切替", "> リモートループ切替\n　{guild}でループ状況を切替しました。"))

    @music_group.command(name="panel_update", aliases=["pupdate"], description="楽曲パネルの更新/再生成を行います。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def pupdate(self, ctx):
        player = await self._player_with_panel(ctx)
        if player:
            await player.update_panel(recreate=True)
            await ctx.send("パネルを強制的に更新しました。")

    @music_group.command(name="move_panel", description="音楽パネルをほかのチャンネルに移動させます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(move_to="移動先チャンネル")
    @commands.guild_only()
    async def move_panel(self, ctx, move_to: discord.TextChannel):
        player = await self._player_with_panel(ctx)
        if player:
            await player.show_panel(move_to)
            await ctx.send(f"> 音楽再生パネルの移動\n　{move_to.mention}に移動しました。")

    async def _player_with_panel(self, ctx):
        player = self.bot.players.get(ctx.guild.id)
        if player and player.panel:
            return player
        await ctx.send(embed=discord.Embed(
            title="エラー", description="設置済みの音楽パネルが見つかりませんでした。", color=self.bot.ec), ephemeral=True)
        return None

    @music_group.command(name="shuffle", description="キューの中身をシャッフルします。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def shuffle_(self, ctx):
        await self._operate(ctx, self.shuffle, remote=(
            "リモートシャッフル", "キューをシャッフル", "> リモートシャッフル\n　{guild}でキューをシャッフルしました。"))

    @music_group.command(name="remove", description="キューの特定番目から項目を取り除きます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(index="取り除く番目")
    @commands.guild_only()
    async def _remove(self, ctx, index: int):
        await self._operate(ctx, self._remove_song, index, remote=(
            "リモートremove", "項目を取り除き", f">リモートremove\n　キューの{index}番目の項目を取り除きました！"))

    async def _playlists(self, user):
        await self.bot.settings.ensure_user(user)
        row = await self.bot.cursor.fetchone("SELECT music_list FROM users WHERE id = %s", (user.id,))
        return ut.loads(row["music_list"], {})

    async def _edit_playlists(self, user):
        await self.bot.settings.ensure_user(user)
        return self.bot.settings.users.edit(user.id, "music_list")

    @music_group.group(name="playlist_manager", description="音楽再生リストを管理できます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def plist(self, ctx):
        pass

    @plist.command(name="check", description="すべてのプレイリストや、その中身を確認できます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(name="プレイリスト名")
    async def check_list(self, ctx, name: Optional[str]):
        playlists = await self._playlists(ctx.author)
        if not name:
            text = f"> プレイリスト一覧:\n```\n{ut.cut(','.join(playlists), MESSAGE_LIMIT - 100)}```"
        elif playlists.get(name):
            urls = ut.cut("\n".join(playlists[name]), MESSAGE_LIMIT - 200)
            text = f"> プレイリスト`{ut.cut(name, 100)}`:\n```\n{urls}```"
        else:
            text = "> その名前のリストは存在しません。"
        await ctx.send(text, ephemeral=True)

    @plist.command(
        name="add", description="指定されたプレイリスト(存在しない場合は作成されます。)に、URLを追加できます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(name="プレイリスト名", url="追加するURL")
    async def add_list(self, ctx, name: str, url: str):
        async with await self._edit_playlists(ctx.author) as playlists:
            created = not playlists.get(name)
            playlists.setdefault(name, []).append(url)
        if created:
            await ctx.send(
                f"> プレイリスト`{name}`を作成し、`{url}`を追加しました！\n　再生時には、`/music play list:{name}`と指定してください。",
                ephemeral=True)
        else:
            await ctx.send(f"> プレイリスト`{name}`に、`{url}`を追加しました！", ephemeral=True)

    @plist.command(name="remove", description="指定されたプレイリストから、項目を取り除きます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(name="プレイリスト名", index="削除する項目の番目")
    async def remove_list(self, ctx, name: str, index: int):
        async with await self._edit_playlists(ctx.author) as playlists:
            urls = playlists.get(name)
            count = len(urls or ())
            if 1 <= index <= count:
                urls.pop(index - 1)
        if not count:
            text = f"> プレイリスト`{name}`は、存在しません。"
        elif not 1 <= index <= count:
            text = f"> プレイリスト`{name}`に、`{index}`番目はありません。1から{count}までで指定してください。"
        else:
            text = f"> プレイリスト`{name}`の、`{index}`番目を削除しました。"
        await ctx.send(text, ephemeral=True)

    @plist.command(name="delete", description="指定されたプレイリストを削除します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(name="プレイリスト名")
    async def delete_list(self, ctx, name: str):
        async with await self._edit_playlists(ctx.author) as playlists:
            deleted = playlists.pop(name, None)
        text = f"> プレイリスト`{name}`を削除しました。" if deleted else f"> プレイリスト`{name}`は、存在しません。"
        await ctx.send(text, ephemeral=True)

    @plist.command(name="get_queue", description="現在の再生キューを、そのまま新しいプレイリストにできます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.describe(name="プレイリスト名")
    @commands.guild_only()
    async def add_queue_to_list(self, ctx, name: str):
        player = self.bot.players.get(ctx.guild.id)
        if not ctx.author.voice or player is None:
            await ctx.send(NOT_PLAYING if ctx.author.voice else NOT_IN_VOICE, ephemeral=True)
            return
        async with await self._edit_playlists(ctx.author) as playlists:
            playlists[name] = [song.url for song in player.queue]
        await ctx.send(
            f"> 現在のキューをもとに、プレイリスト`{name}`を作成しました。\n　再生時には、`/music play list:{name}`と指定してください。",
            ephemeral=True)

    @check_list.autocomplete("name")
    @add_list.autocomplete("name")
    @remove_list.autocomplete("name")
    @delete_list.autocomplete("name")
    @add_queue_to_list.autocomplete("name")
    async def _complete_playlist(self, interaction, current):
        return ut.choices(await self._playlists(interaction.user), current)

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
            await channel.send("参加者がいなくなったため、自動退出を行いました。")
            if not deleted:
                await channel.send("操作パネルを削除できませんでした。")
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(m10s_music(bot))

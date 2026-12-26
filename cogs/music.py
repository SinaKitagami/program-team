import asyncio
import logging
from collections import defaultdict

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import music, slash, ui
from core.card import plain
from core.errors import REQUEST_ERRORS
from core.music_panel import (
    MIN_SHUFFLE,
    NOT_IN_VOICE,
    NOT_PLAYING,
    OTHER_CHANNEL,
    Panel,
    QueueView,
    Refused,
    SongCard,
    SongModal,
    refusal,
)
from core.outbound import BlockedAddress, NotFound, TooLarge, TooSlow, check_url
from core.playlists import PlaylistScreen, read_playlists
from core.youtube import video_url

logger = logging.getLogger("sina.music")

MESSAGE_LIMIT = 2000
MAX_SAVED_SONGS = 100
BOT_NOT_IN_VOICE = "ボイスチャンネルに参加していません。"
PAUSED = "一時停止中は使えません。再開してからお試しください。"
CANNOT_REMOVE = "その項目は取り除くことができません！"
SHUFFLED = "シャッフルしました。再生パネルや{}でご確認ください。"
SHUFFLE_CONDITION = "シャッフルに必要要件を満たしていません。(VCで音楽再生中で、3曲以上キューに入っている)"
UNAVAILABLE = "そのURLは再生できません。対応していないサイトか、公開されていない可能性があります。"
REFUSED_BY_YOUTUBE = (
    "YouTubeがこのBotからの再生を断ったため、再生できませんでした。URLに問題はありません。\n"
    "ボイスチャンネルのアクティビティ「Watch Together」なら、YouTubeを一緒に見られます。")
NO_PANEL = "私にこのチャンネルへの投稿の権限がないため、操作パネルは出せません。投稿できるチャンネルで{}を使ってください。"
UNREACHABLE = "配信元のサーバーと通信できなかったため、再生できませんでした。時間をおいて、もう一度お試しください。"
YOUTUBE_REFUSED = (
    "この動画ソースは、Discordの規約変更の影響でサポートが終了しました。\n"
    "各個人でダウンロード→ファイルアップロードを経由して再生することは可能ですが、自己責任となります。")
SEARCH_FAILED = "現在検索ワードを用いた検索ができません。URLをお試しください。"


def as_url(text):
    """URLならそのURL、違えばNone。<>で囲んだものも受け付ける"""
    if text.startswith("<") and text.endswith(">"):
        text = text[1:-1]
    return text if text.startswith(("http://", "https://")) else None


class Music(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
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
        except REQUEST_ERRORS:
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
        return f"キューのループを{'オン' if enabled else 'オフ'}にしました。"

    async def shuffle(self, player):
        if len(player.queue) < MIN_SHUFFLE:
            raise Refused(SHUFFLE_CONDITION)
        player.shuffle()
        await player.update_panel()
        return SHUFFLED.format(self.bot.mention_name("music queue"))

    async def remove_song(self, player, index):
        if not 1 < index <= len(player.queue):
            raise Refused(CANNOT_REMOVE)
        player.remove(index - 1)
        await player.update_panel()
        return f"キューの{index}番目の項目を取り除きました！"

    music_group = slash.Group(name="music", description="音楽機能です。")

    @staticmethod
    async def _connect(ctx):
        """実行した人のVCにつなぐ。つながっていれば何もしない"""
        if ctx.voice_client:
            return
        if not ctx.author.voice or not ctx.author.voice.channel:
            raise Refused(NOT_IN_VOICE)
        channel = ctx.author.voice.channel
        allowed = channel.permissions_for(ctx.guild.me)
        if not (allowed.view_channel and allowed.connect):
            raise Refused(f"私に「ボイスチャンネルへの接続」の権限がないため、{channel.mention}に入れません。")
        if not allowed.speak and isinstance(channel, discord.VoiceChannel):
            raise Refused(f"私に「ボイスチャンネルでの発言」の権限がないため、{channel.mention}で再生できません。")
        if channel.user_limit and len(channel.members) >= channel.user_limit and not allowed.move_members:
            raise Refused(f"{channel.mention}は、人数の上限に達しているため入れません。")
        try:
            await channel.connect()
        except (TimeoutError, discord.ClientException) as error:
            logger.warning("サーバー%sのVCに接続できなかった", ctx.guild.id, exc_info=True)
            raise Refused("ボイスチャンネルに接続できませんでした。時間をおいて、もう一度お試しください。") from error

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
        text="楽曲を特定するためのもの(検索ワード/URL/memo:[メモ名]/list:[リスト名]/activity:[ユーザーID] ([]は省略))",
        file="再生する音楽ファイル(100MBまで)")
    @slash.guild_only()
    async def play_(self, ctx, *, text: str | None = "", file: discord.Attachment | None = None):
        player = self.bot.players.get(ctx.guild.id)
        is_paused = player is not None and player.is_paused
        if is_paused and not (file or text):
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
            if is_paused:
                await self.resume(player)
            await self.request(ctx, text, file)
        else:
            await ctx.open(await SongModal.prepare(self, ctx.author))

    @play_.autocomplete("text")
    async def _complete_song(self, interaction, current):
        """保存したプレイリストとメモを、候補に出す"""
        row = await self.bot.cursor.fetchone(
            "SELECT music_list, memo FROM users WHERE id = %s", (interaction.user.id,)) or {}
        saved = (("list:", row.get("music_list")), ("memo:", row.get("memo")))
        return ut.choices([f"{kind}{name}" for kind, names in saved for name in ut.loads(names, {})], current)

    async def request(self, ctx, text, file=None):
        """VCにつなぎ、曲を探して順番待ちに入れる。再生していなければ始める。1つのサーバーでは1件ずつ進める"""
        async with self._loading[ctx.guild.id]:
            try:
                await self._connect(ctx)
            except Refused as refused:
                await ctx.fail(str(refused))
                return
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
        except NotFound:
            await ctx.fail("そのURLのサイトが見つかりません。URLが正しいか確認してください。")
        except BlockedAddress:
            await ctx.fail("そのURLは再生できません。")
        except music.NotDownloaded as error:
            await ctx.fail(str(error))
        except TooSlow:
            await ctx.fail("時間がかかりすぎたため、処理を中止しました。")
        except music.NoSpace:
            await ctx.fail("保存する場所の空きが足りないため、ファイルを再生できません。時間をおいてお試しください。")
        except TooLarge:
            await ctx.fail("ファイルが大きすぎます。100MBまでのファイルを再生できます。")
        except music.DownloadError as error:
            if music.is_refused_by_youtube(error):
                text = REFUSED_BY_YOUTUBE
            elif music.is_unavailable(error):
                text = UNAVAILABLE
            elif music.is_unreachable(error):
                text = UNREACHABLE
            else:
                raise
            self.bot.logger.warning("再生できないURL: %s", error)
            await ctx.fail(text)

    async def _add(self, ctx, songs, *, announce, is_playlist=False):
        if not songs:
            raise Refused("再生できる楽曲がありません。処理を中止します。")
        player = self.bot.players.get(ctx.guild.id)
        if player:
            text = (f"キューにプレイリスト内の動画{len(songs)}本を追加します。" if is_playlist
                    else f"`{songs[0].title}`をキューに追加します。")
            text += f"\n-# キューの{len(player.queue) + 1}番目{'から' if len(songs) > 1 else ''}です。"
        else:
            text = (f"プレイリストより、{len(songs)}本の再生を開始します。" if is_playlist
                    else f"`{songs[0].title}`の再生を開始します。")
            allowed = ctx.channel.permissions_for(ctx.guild.me)
            if not (allowed.view_channel and allowed.send_messages):
                text += "\n" + NO_PANEL.format(self.bot.mention_name("music panel"))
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
        if music.is_file(url):
            try:
                return [await music.from_file(url, requestor.id, save=save)], False
            except music.NotAudio:
                pass
        await check_url(url)
        info = await music.extract(url)
        is_playlist = "entries" in info
        entries = music.entries_of(info)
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
                    "該当名称のプレイリストが見つかりません。\n"
                    f"{self.bot.mention_name('music playlist')}で管理できます。")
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
        try:
            videos = await self.bot.videos.find(words)
        except Exception as error:
            logger.warning("YouTubeの検索に失敗した", exc_info=True)
            raise Refused(SEARCH_FAILED) from error
        if not videos:
            raise Refused("動画が見つかりませんでした。")
        return video_url(videos[0])

    @music_group.command(description="曲をスキップします。")
    @app_commands.describe(index="何曲進むか(省略すると1曲、-1で前の曲に戻る)")
    @app_commands.rename(index="count")
    @slash.guild_only()
    async def skip(self, ctx, index: int | None = 1):
        await self._operate(
            ctx, self.skip_song, index,
            remote=("スキップ", "{guild}のVCの曲をスキップしました。"))

    @skip.autocomplete("index")
    async def _complete_skip(self, interaction, current):
        """キューの曲を、そこまで進む数と一緒に候補に出す"""
        player = self.bot.players.get(interaction.guild_id)
        if player is None or refusal(player, interaction.user):
            return []
        names = [(ut.cut(f"{count}曲先:{song.title}", 100), count) for count, song in enumerate(player.queue)]
        return [
            app_commands.Choice(name=name, value=count) for name, count in names[1:]
            if str(current).lower() in name.lower()][:ui.SELECT_LIMIT]

    @music_group.command(name="volume", description="ボリュームを変更します。")
    @app_commands.describe(vol="調整する音量(%)")
    @app_commands.rename(vol="percent")
    @slash.guild_only()
    async def chvol(self, ctx, vol: float | None):
        if vol is None:
            await self._ask_volume(ctx)
            return
        await self._operate(
            ctx, self.set_volume, vol,
            remote=("音量調整", "{guild}のVCの音量を変更しました。"))

    async def _ask_volume(self, ctx):
        try:
            player, _is_remote = self._locate(ctx)
            if player is None:
                raise Refused(NOT_PLAYING)
            self._check_playing(player)
        except Refused as refused:
            await ctx.fail(str(refused))
            return
        await ctx.ask("音量を変える", read={"vol": slash.number(float)}, vol=ui.text_input(
            "音量(%)", default=f"{player.volume * 100:g}", max_length=20))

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
            except REQUEST_ERRORS:
                await ctx.fail("このチャンネルに投稿できませんでした。私の権限を確認してください。")
            else:
                await ctx.send("操作パネルを出しました。", ephemeral=True)

    @music_group.command(description="楽曲キューを表示します。")
    @slash.guild_only()
    async def queue(self, ctx):
        player = self.bot.players.get(ctx.guild.id)
        elsewhere = None if ctx.voice_client and ctx.author.voice else music.find_player(self.bot, ctx.author.id)
        if elsewhere and elsewhere.queue:
            await QueueView(self, elsewhere, ctx.author, is_remote=True).open(ctx, ephemeral=True)
        elif ctx.voice_client is None:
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
        except REQUEST_ERRORS:
            pass


async def setup(bot):
    await bot.add_cog(Music(bot))

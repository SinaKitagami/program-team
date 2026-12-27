import asyncio
import contextlib
import glob
import logging
import os
import random
import re
import shlex
import shutil
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from http.client import HTTPException
from pathlib import PurePosixPath
from typing import Any, cast
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit

import aiohttp
import discord
import mutagen
from yt_dlp import YoutubeDL
from yt_dlp.networking.exceptions import RequestError
from yt_dlp.utils import DownloadError, ExtractorError

from core import outbound, ui
from core import util as ut
from core.errors import CONNECTION_ERRORS, REQUEST_ERRORS
from core.outbound import TooLargeError, check_url, download, proxy

logger = logging.getLogger("sina.music")

FOLDER = "musicfile"
MAX_FILE_SIZE = 100 * 1024 * 1024
MIN_FREE_SPACE = 2 * 1024 ** 3
SAVE_COUNT = 4
MAX_KEPT_SIZE = 2 * 1024 ** 3
REFRESH_SECONDS = 600
STREAM_PROTOCOLS = "http,https,tls,tcp,httpproxy,crypto,data"
HISTORY_SIZE = 50
DEFAULT_VOLUME = 0.5
PROTOCOLS = "[protocol~='^(http|m3u8|ism|f4m)']"
FILE_TYPES = {".aac", ".flac", ".m4a", ".mp3", ".oga", ".ogg", ".opus", ".wav"}
SKIPPED_HEADERS = {"accept-encoding", "connection", "cookie", "host", "range"}
NOT_A_BOT = re.compile(r"confirm you.re not a bot")
YTDL_OPTIONS = {
    "format": f"bestaudio{PROTOCOLS}/best{PROTOCOLS}",
    "restrictfilenames": True,
    "ignoreerrors": False,
    "logtostderr": False,
    "quiet": True,
    "no_warnings": True,
    "default_search": "auto",
    "source_address": "0.0.0.0",
}


_saving = asyncio.Semaphore(SAVE_COUNT)


class NoSpaceError(OSError):
    """ファイルを保存する空きがない"""


class TooManyFilesError(Exception):
    """1つのサーバーで持てるファイルの合計を超えた"""


class NotAudioError(ValueError):
    """音声ファイルではなかった"""


class NotDownloadedError(Exception):
    """ファイルを取得できない理由。利用者に見せる文章を持つ"""


def _refusal_text(error):
    if isinstance(error, HTTPError):
        if error.code in (401, 403):
            return "そのURLのファイルは、公開されていないため取得できません。"
        if error.code in (404, 410):
            return "そのURLのファイルが見つかりません。削除されているか、URLが間違っています。"
        return f"配信元のサーバーがエラーを返したため、ファイルを取得できませんでした。(HTTP {error.code})"
    return "配信元のサーバーと通信できなかったため、ファイルを取得できませんでした。時間をおいてお試しください。"


@dataclass
class Song:
    title: str
    url: str
    stream_url: str
    requestor_id: int
    source: str
    thumbnail: str = ""
    author: str = ""
    author_url: str = ""
    duration: float = -1
    file: str | None = None
    page_url: str | None = None
    headers: tuple = ()
    resolved_at: float = field(default_factory=time.monotonic)

    @property
    def kind(self):
        return "download" if self.file else "stream"


def clear_folder():
    shutil.rmtree(FOLDER, ignore_errors=True)
    os.makedirs(FOLDER, exist_ok=True)


def new_file():
    return f"{FOLDER}/{uuid.uuid4().hex}"


def remove_file(path):
    with contextlib.suppress(FileNotFoundError):
        os.remove(path)


def release(song):
    if song.file:
        remove_file(song.file)
        song.file = None


def kept_size(songs):
    """曲のために保存しているファイルの合計"""
    return sum(os.path.getsize(song.file) for song in songs if song.file and os.path.exists(song.file))


def check_kept(songs):
    if kept_size(songs) >= MAX_KEPT_SIZE:
        raise TooManyFilesError


def _check_space():
    if shutil.disk_usage(FOLDER).free < MIN_FREE_SPACE:
        raise NoSpaceError("空き容量が足りない")


def _check_progress(status):
    if max(status.get("downloaded_bytes") or 0, status.get("total_bytes") or 0) > MAX_FILE_SIZE:
        raise TooLargeError("ファイルが大きすぎる")


def _read_duration(path):
    """長さが分からなければ-1、音声ファイルでなければNone"""
    try:
        with open(path, "rb") as file:
            found = mutagen.File(file)
    except mutagen.MutagenError:
        return -1
    return None if found is None else getattr(found.info, "length", -1)


def _header_options(info, cookies):
    """配信元が求めるヘッダーとCookieを、ffmpegの引数にする"""
    headers = "".join(
        f"{name}: {value}\r\n" for name, value in (info.get("http_headers") or {}).items()
        if name.lower() not in SKIPPED_HEADERS and not re.search(r"[\r\n]", f"{name}{value}"))
    jar = "".join(
        f"{cookie.name}={cookie.value}; path={cookie.path}; domain={cookie.domain.lstrip('.')};\r\n"
        for cookie in cookies)
    return (*(("-cookies", jar) if jar else ()), *(("-headers", headers) if headers else ()))


def entries_of(info: Any) -> list[dict[str, Any]]:
    """曲の一覧。再生リストの中の再生リストや、分かれた動画も1曲ずつにする"""
    if "entries" not in info:
        return [info]
    return [song for entry in info["entries"] or () if entry for song in entries_of(entry)]


def _extract(proxy_url, url):
    with YoutubeDL(cast(Any, {**YTDL_OPTIONS, "proxy": proxy_url})) as ytdl:
        info = ytdl.extract_info(url, download=False)
        for entry in entries_of(info):
            if (entry.get("url") or "").startswith(("http://", "https://")):
                entry["ffmpeg_options"] = _header_options(entry, ytdl.cookiejar.get_cookies_for_url(entry["url"]))
        return info


def is_unavailable(error):
    """対応していないURLや、非公開の動画など、yt-dlpが理由を分かっている失敗か"""
    cause = error.__context__
    return isinstance(error, DownloadError) and isinstance(cause, ExtractorError) and cause.expected


def is_refused_by_youtube(error):
    """YouTubeが、このサーバーからの再生を断ったための失敗か"""
    return is_unavailable(error) and bool(NOT_A_BOT.search(str(error)))


def is_unreachable(error):
    """配信元と通信できなかったための失敗か"""
    cause = error.__context__
    return isinstance(error, DownloadError) and any(
        isinstance(found, RequestError) for found in (cause, getattr(cause, "cause", None)))


def _remove_parts(path):
    for part in glob.glob(f"{path}*"):
        remove_file(part)


def _save(proxy_url, url, path):
    options = {**YTDL_OPTIONS, "proxy": proxy_url, "outtmpl": path, "progress_hooks": [_check_progress]}
    with YoutubeDL(cast(Any, options)) as ytdl:
        ytdl.extract_info(url, download=True)
    if not os.path.exists(path):
        raise FileNotFoundError(f"ダウンロードできなかった: {url}")
    if os.path.getsize(path) > MAX_FILE_SIZE:
        raise TooLargeError("ファイルが大きすぎる")


async def extract(url):
    """URLの曲の情報。再生リストのときはentriesがある"""
    return await outbound.run(_extract, url)


async def _fetch(url, kept):
    path = new_file()
    async with _saving:
        _check_space()
        check_kept(kept)
        try:
            await outbound.run(_save, url, path)
        except BaseException:
            _remove_parts(path)
            raise
    return path


async def from_info(info, requestor_id, *, save=False, kept=()):
    """keptは、同じサーバーでファイルを持っている曲。保存したら、ここに足す"""
    song = Song(
        title=info.get("title") or "(題名なし)", url=info["webpage_url"], stream_url=info["url"], requestor_id=requestor_id,
        source=info["extractor"], thumbnail=info.get("thumbnail") or "", author=info.get("uploader") or "",
        author_url=info.get("uploader_url") or "", duration=info.get("duration") or -1, page_url=info["webpage_url"],
        headers=info.get("ffmpeg_options", ()), file=await _fetch(info["webpage_url"], kept) if save else None)
    if save:
        kept.append(song)
    return song


def _file_name(url):
    return PurePosixPath(unquote(urlsplit(url).path)).name


def _file_type(url):
    return PurePosixPath(_file_name(url)).suffix.lower()


def is_file(url):
    """名前が音声ファイルのURLか"""
    return _file_type(url) in FILE_TYPES


async def from_file(url, requestor_id, *, save=False):
    """名前だけが音声ファイルのページだったときは、NotAudioError"""
    _check_space()
    path = new_file()
    try:
        try:
            await download(url, path, MAX_FILE_SIZE)
        except (URLError, HTTPException, ConnectionError, TimeoutError) as error:
            raise NotDownloadedError(_refusal_text(error)) from error
        duration = await asyncio.to_thread(_read_duration, path)
        if duration is None and _file_type(url) != ".mp3":
            raise NotAudioError(url)
    except BaseException:
        remove_file(path)
        raise
    if not save:
        remove_file(path)
    return Song(
        title=_file_name(url), url=url, stream_url=url, requestor_id=requestor_id, source="URL_Stream",
        author="None", duration=duration or -1, file=path if save else None)


async def from_attachment(attachment, requestor):
    if attachment.size > MAX_FILE_SIZE:
        raise TooLargeError("ファイルが大きすぎる")
    _check_space()
    path = new_file()
    try:
        await attachment.save(path)
        duration = await asyncio.to_thread(_read_duration, path)
    except BaseException:
        remove_file(path)
        raise
    return Song(
        title=attachment.filename, url="", stream_url=attachment.url, requestor_id=requestor.id, source="Direct Upload",
        author=f"{requestor}({requestor.id})", author_url=f"https://discord.com/users/{requestor.id}",
        duration=duration or -1, file=path)


class Track(discord.PCMVolumeTransformer):
    """音量を変えられる音源。どこまで再生したかも数える"""

    def __init__(self, original, volume):
        super().__init__(original, volume=volume)
        self._frames = 0

    def read(self):
        data = super().read()
        self._frames += bool(data)
        return data

    @property
    def position(self):
        return self._frames * discord.opus.Encoder.FRAME_LENGTH / 1000


def stream(url, headers=()):
    """httpsも含めてプロキシを通すには、ffmpegの-http_proxyではなく環境変数で渡す必要がある"""
    options = f"-u no_proxy http_proxy={proxy.url} ffmpeg -reconnect 1 -protocol_whitelist {STREAM_PROTOCOLS}"
    return discord.FFmpegPCMAudio(url, executable="env", before_options=" ".join((options, shlex.join(headers))))


class Player:
    """1つのサーバーの再生。順番待ちが空になるか、closeを呼ぶまで続く。loadingは、曲を読み込んでいる間のロック"""

    def __init__(self, bot, guild, channel, songs, create_panel, loading):
        self.bot = bot
        self.guild = guild
        self.channel = channel
        self.queue = list(songs)
        self.history = deque(maxlen=HISTORY_SIZE)
        self.loop = False
        self.volume = DEFAULT_VOLUME
        self.panel = None
        self._buttons = None
        self._create_panel = create_panel
        self._loading = loading
        self._step = 1
        self._is_skipped = False
        self._reconnecting = False
        self._closed = False
        bot.players[guild.id] = self
        self.task = asyncio.create_task(self._run())

    @property
    def voice(self):
        return self.guild.voice_client

    @property
    def is_paused(self):
        return bool(self.voice and self.voice.is_paused())

    @property
    def position(self):
        """今の曲を何秒まで再生したか"""
        return getattr(self.voice and self.voice.source, "position", 0)

    async def add(self, songs):
        self.queue += songs
        await self.update_panel()

    async def _run(self):
        try:
            try:
                await self.show_panel(self.channel)
            except REQUEST_ERRORS:
                logger.warning("サーバー%sに操作パネルを出せなかった", self.guild.id, exc_info=True)
            await self._become_speaker()
            while self.queue or await self._wait_for_songs():
                try:
                    is_connected = await self._connect()
                except (discord.ClientException, *CONNECTION_ERRORS):
                    logger.warning("サーバー%sのVCにつなぎ直せなかった", self.guild.id, exc_info=True)
                    await self._leave("ボイスチャンネルとの接続が切れ、つなぎ直せなかったため、再生を終了しました。")
                    return
                if not is_connected:
                    await self.close()
                    return
                song = self.queue[0]
                try:
                    has_sound = await self._play(song)
                except (OSError, discord.ClientException):
                    logger.warning("再生できなかった: %s", song.url or song.title, exc_info=True)
                    has_sound = False
                if has_sound:
                    self._advance()
                else:
                    self._step = 1
                    release(self.queue.pop(0))
                    await self._tell(ut.cut(f"`{song.title}`を再生できませんでした。配信が終わっているか、対応していない形式の可能性があります。", ui.TEXT_LIMIT))
            await self._leave("キューが空になったため、退出しました。")
        except Exception:
            logger.exception("サーバー%sの再生に失敗した", self.guild.id)
            await self._leave("再生中に問題が起きたため、退出しました。")

    async def _wait_for_songs(self):
        """読み込んでいる曲があれば、順番待ちに入るまで待つ"""
        async with self._loading:
            return bool(self.queue)

    async def _leave(self, text):
        await self.close()
        await self._tell(text)

    async def _tell(self, text):
        with contextlib.suppress(*REQUEST_ERRORS):
            await self.channel.send(view=ui.note(text))

    async def _become_speaker(self):
        if not self.voice or not isinstance(self.voice.channel, discord.StageChannel):
            return
        try:
            await self.guild.me.edit(suppress=False)
            await self._tell("ステージチャンネルのため、自動でスピーカーに移動しました。")
        except REQUEST_ERRORS:
            await self._tell(
                "ステージチャンネルのため、思惟奈ちゃんをスピーカーにすると、音楽が聞こえます。")

    async def _connect(self):
        """接続が切れていればつなぎ直す。VCから外されていればFalse"""
        voice = self.voice
        if voice is None:
            return False
        if not voice.is_connected():
            self._reconnecting = True
            try:
                await voice.disconnect(force=True)
                await voice.channel.connect()
            finally:
                self._reconnecting = False
        return True

    async def _play(self, song):
        """最後まで再生する。飛ばされたわけでもないのに、一度も音が出なければFalse"""
        self._is_skipped = False
        finished = asyncio.Event()
        loop = asyncio.get_running_loop()
        source = Track(await self._open(song), self.volume)

        def on_finished(error):
            if error:
                logger.warning("再生が途中で止まった: %s", song.url or song.title, exc_info=error)
            loop.call_soon_threadsafe(finished.set)

        self.voice.play(source, after=on_finished)
        await self.update_panel()
        await finished.wait()
        is_connected = self.voice is not None and self.voice.is_connected()
        return self._is_skipped or source.position > 0 or not is_connected

    async def _open(self, song):
        if song.file:
            return discord.FFmpegPCMAudio(song.file)
        if song.page_url and time.monotonic() - song.resolved_at > REFRESH_SECONDS:
            try:
                info = await extract(song.page_url)
                song.stream_url, song.headers = info["url"], info.get("ffmpeg_options", ())
                song.resolved_at = time.monotonic()
            except Exception:
                logger.warning("再生用のURLを取り直せなかった: %s", song.page_url, exc_info=True)
        await check_url(song.stream_url)
        return stream(song.stream_url, song.headers)

    def _advance(self):
        """次に再生する曲を先頭にする"""
        step, self._step = self._step, 1
        if self.loop:
            step %= len(self.queue)
            self.queue = self.queue[step:] + self.queue[:step]
        elif step > 0:
            for _ in range(min(step, len(self.queue))):
                self._retire(self.queue.pop(0))
        else:
            for _ in range(min(-step, len(self.history))):
                self.queue.insert(0, self.history.pop())

    def _retire(self, song):
        """聞き終わった曲。戻れるように、ファイルだけ消して残す"""
        release(song)
        self.history.append(song)

    def skip(self, count=1):
        """count曲進む。負の数のときは戻る"""
        self._step = count or 1
        self._is_skipped = True
        self.voice.stop()

    def shuffle(self):
        rest = self.queue[1:]
        random.shuffle(rest)
        self.queue[1:] = rest

    def remove(self, index):
        release(self.queue.pop(index))

    def set_volume(self, volume):
        self.volume = max(0, volume)
        self.voice.source.volume = self.volume

    async def show_panel(self, channel):
        """パネルを新しく送り、前のパネルを消す"""
        old, buttons = self.panel, self._create_panel(self)
        self.panel = await channel.send(view=buttons, allowed_mentions=discord.AllowedMentions.none())
        old_buttons, self._buttons = self._buttons, buttons
        if self._closed:
            old, self.panel = self.panel, None
            old_buttons = buttons
        if old:
            await self._delete(old, old_buttons)
        if self.panel:
            with contextlib.suppress(*REQUEST_ERRORS):
                await self.panel.pin()

    async def update_panel(self):
        if self.panel is None or not self.queue:
            return
        self._buttons = self._create_panel(self)
        try:
            with contextlib.suppress(discord.NotFound):
                await self.panel.edit(
                    view=self._buttons, allowed_mentions=discord.AllowedMentions.none())
        except (discord.HTTPException, aiohttp.ClientError, OSError):
            logger.warning("サーバー%sの操作パネルを更新できなかった", self.guild.id, exc_info=True)

    @staticmethod
    async def _delete(message, buttons):
        """消した投稿のボタンは、メモリに残さない"""
        try:
            with contextlib.suppress(discord.NotFound):
                await message.delete()
        except REQUEST_ERRORS:
            return False
        if buttons:
            buttons.stop()
        return True

    async def close(self):
        """再生をやめて切断し、ファイルとパネルを片付ける。パネルを消せなかったらFalse"""
        if self._closed:
            return True
        self._closed = True
        if self.bot.players.get(self.guild.id) is self:
            del self.bot.players[self.guild.id]
        if self.task is not asyncio.current_task():
            self.task.cancel()
        voice = self.voice
        if voice:
            await voice.disconnect(force=True)
        for song in self.queue:
            release(song)
        self.queue.clear()
        panel, self.panel = self.panel, None
        return await self._delete(panel, self._buttons) if panel else True

    async def on_kicked(self):
        """BotがVCから外された。つなぎ直しの途中や、つなぎ直した後に届いた知らせでは何もしない"""
        if not self._reconnecting and self.guild.me.voice is None:
            await self.close()


def find_player(bot, user_id):
    """その人が、どこかのサーバーのVCで聞いている再生"""
    for player in bot.players.values():
        if player.voice and any(member.id == user_id for member in player.voice.channel.members):
            return player
    return None

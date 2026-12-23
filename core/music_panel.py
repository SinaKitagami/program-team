import re

import discord

import m10s_util as ut
from core import errors, ui
from core.slash import Context

SONGS_PER_PAGE = 10
UPCOMING = 3
MIN_SHUFFLE = 3
VOLUME_STEP = 10
TITLE_LIMIT = 60
URL_LIMIT = 150
OPTION_LIMIT = 100
OTHER_CHANNEL = "現在再生中のVCは、あなたが参加しているVCではありません！"
NOT_IN_VOICE = "あなたがこのサーバーでボイスチャンネルに接続していません！"
NOT_PLAYING = "再生中の曲はありません。"
LAST_SONG = "この曲で終わりです。「曲を追加」から足せます。"
SONG_GONE = "その曲は、もうキューにありません。"
NO_INPUT = "曲名かURL、またはファイルのどちらかを入れてください。"

Style = discord.ButtonStyle


class Refused(Exception):
    """操作できない理由を利用者に伝える。remoteは、ほかのサーバーから操作したときの文"""

    def __init__(self, text, remote=None):
        super().__init__(text)
        self.remote = remote or text


def refusal(player, member):
    """再生中のVCにいない人に伝える理由。いればNone"""
    if player.voice is None:
        return NOT_PLAYING
    if member.voice is None:
        return NOT_IN_VOICE
    return None if member.voice.channel == player.voice.channel else OTHER_CHANNEL


def length_text(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def link(text, url):
    text = re.sub(r"[\\\[\]_*~`|]", r"\\\g<0>", ut.cut(text, TITLE_LIMIT))
    return f"[{text}]({url})" if url and len(url) <= URL_LIMIT else text


def song_line(number, song):
    length = f" `{length_text(song.duration)}`" if song.duration > 0 else ""
    return f"{number}\\. {link(song.title, song.url)}{length}"


def _progress(player):
    """曲の長さと、終わる時刻。一時停止中は止めた位置"""
    song = player.queue[0]
    if song.duration <= 0:
        return None
    if player.is_paused:
        return f"{length_text(player.position)} / {length_text(song.duration)}"
    ends_at = discord.utils.utcnow().timestamp() + song.duration - player.position
    return f"{length_text(song.duration)}・終了<t:{int(ends_at)}:R>"


def song_section(player, heading):
    """今の曲。曲の画像があれば右に出す"""
    song = player.queue[0]
    details = [f"### {heading}", f"**{link(song.title, song.url)}**"]
    if song.author and song.author != "None":
        details.append(link(song.author, song.author_url))
    if progress := _progress(player):
        details.append(progress)
    details.append(f"-# 追加した人:<@{song.requestor_id}>・{song.source}")
    text = discord.ui.TextDisplay("\n".join(details))
    return discord.ui.Section(text, accessory=discord.ui.Thumbnail(song.thumbnail)) if song.thumbnail else text


def _upcoming(player):
    rest = player.queue[1:]
    if not rest:
        return f"**次の曲**\n{'この曲をくり返します。' if player.loop else LAST_SONG}"
    lines = [song_line(number, song) for number, song in enumerate(rest[:UPCOMING], 2)]
    if len(rest) > UPCOMING:
        lines.append(f"-# ほか{len(rest) - UPCOMING}曲")
    return "\n".join(("**次の曲**", *lines))


class SongCard(discord.ui.LayoutView):
    """今の曲だけを見せる画面"""

    def __init__(self, player, heading):
        super().__init__()
        self.add_item(discord.ui.Container(song_section(player, heading), accent_colour=player.bot.ec))


class _Operations:
    """再生を操作する画面。使えない人には理由を伝え、同じ操作のコマンドの制限もボタンに効かせる"""

    async def interaction_check(self, interaction):
        is_current = self.cog.bot.players.get(interaction.guild_id) is self.player
        reason = refusal(self.player, interaction.user) if is_current else NOT_PLAYING
        if reason is None:
            return True
        await interaction.response.send_message(reason, ephemeral=True)
        return False

    async def _is_allowed(self, interaction, name):
        command = self.cog.music_group.get_command(name)
        if await ut.is_runnable(self.cog.bot, command, interaction.user, interaction.guild):
            return True
        await interaction.response.send_message(errors.DENIED, ephemeral=True)
        return False

    async def _run(self, interaction, name, action, *args, tell=False):
        """操作する。結果は画面で分かるので、tellのときと、できなかったときだけ文で伝える"""
        if not await self._is_allowed(interaction, name):
            return False
        await interaction.response.defer()
        try:
            text = await action(self.player, *args)
        except Refused as refused:
            await interaction.followup.send(str(refused), ephemeral=True)
            return False
        if tell:
            await interaction.followup.send(text, ephemeral=True)
        return True


class Panel(_Operations, discord.ui.LayoutView):
    """チャンネルに置く操作パネル。同じVCにいる人なら、だれでも押せる"""

    def __init__(self, cog, player):
        super().__init__(timeout=None)
        self.cog = cog
        self.player = player
        paused = player.is_paused
        volume = round(player.volume * 100)
        playback = discord.ui.ActionRow(
            self._button("play", self._resume, "再開", "▶", Style.success) if paused
            else self._button("pause", self._pause, "一時停止", "⏸", Style.primary),
            self._button("skip", self._skip, "スキップ", "⏭", disabled=paused),
            self._button("stop", self._stop, "切断", "⏹", Style.danger))
        songs = discord.ui.ActionRow(
            self._button("add", self._add, "曲を追加", "➕", Style.success),
            self._button(
                "loop", self._loop, f"ループ:{'オン' if player.loop else 'オフ'}", "🔁",
                Style.primary if player.loop else Style.secondary),
            self._button("shuffle", self._shuffle, "シャッフル", "🔀", disabled=len(player.queue) < MIN_SHUFFLE))
        others = discord.ui.ActionRow(
            self._button("quieter", self._quieter, None, "🔉", disabled=paused or volume <= 0),
            self._button("volume", None, f"音量{volume}%", None, disabled=True),
            self._button("louder", self._louder, None, "🔊", disabled=paused),
            self._button("queue", self._queue, f"キュー({len(player.queue)}曲)", "📜"),
            self._button("move", self._move, "下に出し直す", "⬇"))
        self.add_item(discord.ui.Container(
            song_section(player, "⏸ 一時停止中" if paused else "🎵 再生中"),
            playback, discord.ui.Separator(),
            discord.ui.TextDisplay(_upcoming(player)), songs, discord.ui.Separator(),
            others, accent_colour=player.bot.ec))

    @staticmethod
    def _button(name, callback, label, emoji, style=Style.secondary, *, disabled=False):
        button = discord.ui.Button(
            label=label, emoji=emoji, style=style, disabled=disabled, custom_id=f"music-panel:{name}")
        if callback:
            button.callback = callback
        return button

    async def on_error(self, interaction, error, item):
        await ui.report(interaction, error, "音楽パネル")

    async def _resume(self, interaction):
        await self._run(interaction, "play", self.cog.resume)

    async def _pause(self, interaction):
        await self._run(interaction, "pause", self.cog.pause)

    async def _skip(self, interaction):
        await self._run(interaction, "skip", self.cog.skip_song, 1)

    async def _stop(self, interaction):
        await self._run(interaction, "stop", self.cog.stop, tell=True)

    async def _add(self, interaction):
        if await self._is_allowed(interaction, "play"):
            await interaction.response.send_modal(SongModal(self.cog, self.player))

    async def _loop(self, interaction):
        await self._run(interaction, "loop_q", self.cog.set_loop, not self.player.loop)

    async def _shuffle(self, interaction):
        await self._run(interaction, "shuffle", self.cog.shuffle)

    async def _quieter(self, interaction):
        await self._change_volume(interaction, -VOLUME_STEP)

    async def _louder(self, interaction):
        await self._change_volume(interaction, VOLUME_STEP)

    async def _change_volume(self, interaction, step):
        await self._run(interaction, "volume", self.cog.set_volume, max(0, self.player.volume * 100 + step))

    async def _queue(self, interaction):
        if await self._is_allowed(interaction, "queue"):
            view = QueueView(self.cog, self.player, interaction.user)
            await view.send(Context(interaction))

    async def _move(self, interaction):
        if await self._is_allowed(interaction, "panel_update"):
            await interaction.response.defer()
            await self.player.show_panel(interaction.channel)


class SongModal(ui.InputModal, title="曲を追加する"):
    """playerは、操作パネルから開いたときの再生"""

    def __init__(self, cog, player=None):
        super().__init__()
        self.cog = cog
        self.player = player
        self.text = discord.ui.TextInput(required=False, placeholder="例:https://soundcloud.com/…")
        self.file = discord.ui.FileUpload(required=False)
        self.add_item(discord.ui.Label(
            text="検索するワード/URL", description="保存した曲は、list:プレイリスト名かmemo:メモ名で再生できます。",
            component=self.text))
        self.add_item(discord.ui.Label(text="音楽ファイル", description="100MBまで", component=self.file))

    async def on_submit(self, interaction):
        ctx = Context(interaction)
        file = self.file.values[0] if self.file.values else None
        reason = refusal(self.player, ctx.author) if self.player else None
        if reason is None and not file and not self.text.value.strip():
            reason = NO_INPUT
        if reason:
            await ctx.send(reason, ephemeral=True)
            return
        await ctx.defer(ephemeral=self.player is not None)
        await self.cog.request(ctx, self.text.value.strip(), file)


class QueueView(_Operations, ui.OwnerOnly, discord.ui.LayoutView):
    """キューの一覧。曲を選ぶと、そこまで飛ばすか取り除ける"""

    def __init__(self, cog, player, owner, page=0):
        super().__init__(owner)
        self.cog = cog
        self.player = player
        self.page = page
        self.chosen = None
        self._build()

    async def send(self, ctx):
        self.message = await ctx.send(
            view=self, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    async def interaction_check(self, interaction):
        return await ui.OwnerOnly.interaction_check(self, interaction) and await super().interaction_check(interaction)

    @staticmethod
    def count_pages(player):
        return max(1, -(-len(player.queue) // SONGS_PER_PAGE))

    def _build(self, notice=None):
        self.clear_items()
        queue = self.player.queue
        self.page = min(self.page, self.count_pages(self.player) - 1)
        first = self.page * SONGS_PER_PAGE
        songs = list(enumerate(queue[first:first + SONGS_PER_PAGE], first + 1))
        self._songs = {str(number): song for number, song in songs}
        if not self._index() or all(song is not self.chosen for _, song in songs):
            self.chosen = None
        lines = [
            f"{song_line(number, song)}・<@{song.requestor_id}>{' **← 再生中**' if number == 1 else ''}"
            for number, song in songs]
        parts = [discord.ui.TextDisplay(f"### 📜 キュー(全{len(queue)}曲)"), discord.ui.TextDisplay("\n".join(lines))]
        options = [
            discord.SelectOption(
                label=ut.cut(f"{number}. {song.title}", OPTION_LIMIT), value=str(number), default=song is self.chosen)
            for number, song in songs if number > 1]
        if options:
            self._select = discord.ui.Select(placeholder="曲を選ぶと、飛ばすか取り除けます", options=options)
            self._select.callback = self._choose
            parts.append(discord.ui.ActionRow(self._select))
        if self.chosen:
            parts.append(discord.ui.ActionRow(
                self._button("この曲まで飛ばす", self._skip_to, Style.primary),
                self._button("取り除く", self._remove, Style.danger)))
        if self.count_pages(self.player) > 1:
            parts.append(discord.ui.ActionRow(
                self._button("前へ", self._previous, disabled=self.page == 0),
                self._button(f"{self.page + 1}/{self.count_pages(self.player)}", None, disabled=True),
                self._button("次へ", self._next, disabled=self.page + 1 == self.count_pages(self.player))))
        if notice:
            parts.append(discord.ui.TextDisplay(notice))
        self.add_item(discord.ui.Container(*parts, accent_colour=self.player.bot.ec))

    @staticmethod
    def _button(label, callback, style=Style.secondary, *, disabled=False):
        button = discord.ui.Button(label=label, style=style, disabled=disabled)
        if callback:
            button.callback = callback
        return button

    async def _refresh(self, interaction, notice=None):
        self._build(notice)
        options = {"view": self, "allowed_mentions": discord.AllowedMentions.none()}
        if interaction.response.is_done():
            await interaction.edit_original_response(**options)
        else:
            await interaction.response.edit_message(**options)

    async def _choose(self, interaction):
        self.chosen = self._songs[self._select.values[0]]
        await self._refresh(interaction, None if self._index() else SONG_GONE)

    def _index(self):
        return next((index for index, song in enumerate(self.player.queue) if song is self.chosen), 0)

    async def _run_on_chosen(self, interaction, name, action, offset=0):
        """選んだ曲への操作。番号は、開いた後に動いたキューに合わせて数え直す"""
        index = self._index()
        if index:
            return await self._run(interaction, name, action, index + offset)
        await self._refresh(interaction, SONG_GONE)
        return False

    async def _skip_to(self, interaction):
        title = link(self.chosen.title, None)
        if await self._run_on_chosen(interaction, "skip", self.cog.skip_song):
            self.stop()
            self.clear_items()
            self.add_item(discord.ui.TextDisplay(f"「{title}」まで飛ばしました。"))
            await interaction.edit_original_response(view=self)

    async def _remove(self, interaction):
        title = link(self.chosen.title, None)
        if await self._run_on_chosen(interaction, "remove", self.cog.remove_song, 1):
            await self._refresh(interaction, f"「{title}」を取り除きました。")

    async def _previous(self, interaction):
        self.page -= 1
        await self._refresh(interaction)

    async def _next(self, interaction):
        self.page += 1
        await self._refresh(interaction)

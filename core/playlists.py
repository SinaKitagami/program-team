from typing import Any

import discord

from core import ui
from core import util as ut
from core.card import Card, plain
from core.music_panel import NOT_IN_VOICE, NOT_PLAYING

MAX_PLAYLISTS = 100
MAX_SONGS = 100
SONGS_LIMIT = 2500
NO_URLS = "今のキューには、保存できる曲がありません。(添付したファイルの曲は保存できません)"
FILES_SKIPPED = "\n添付したファイルの曲は、保存していません。"


async def read_playlists(bot, user_id):
    row = await bot.cursor.fetchone("SELECT music_list FROM users WHERE id = %s", (user_id,))
    return ut.loads(row["music_list"], {}) if row else {}


class PlaylistScreen(ui.PagedScreen, ui.DeletingScreen):
    """/music playlistの画面。リストを選んで、曲を足したり取り除いたりする"""

    def __init__(self, ctx):
        super().__init__(ctx.author)
        self.bot = ctx.bot
        self.guild = ctx.guild
        self.chosen: Any = None

    def _edit(self):
        return self.bot.settings.users.edit(self.owner.id, "music_list")

    async def _allow(self, interaction, name):
        return await self.allow(interaction, name, "playlist_manager")

    async def draw(self):
        playlists = await read_playlists(self.bot, self.owner.id)
        if self.chosen not in playlists:
            self.chosen = None
        card = Card("🎼 プレイリスト", self.bot.ec)
        card.description = (
            f"{len(playlists)}件あります。{self.bot.mention_name('music play')}で、`list:`の後にリストの名前を入力すると再生できます。" if playlists
            else "まだありません。「新しく作る」か「今のキューから作る」で作れます。")
        names = list(playlists)
        card.rows += ui.select_rows(self._choose, "リストを選ぶ", [
            discord.SelectOption(
                label=ut.cut(name, 100) or "(名前なし)", value=str(number), description=f"{len(playlists[name] or ())}曲",
                default=name == self.chosen) for number, name in enumerate(names)][:MAX_PLAYLISTS])
        if self.chosen is not None:
            self._draw_songs(card, playlists[self.chosen] or [])
        card.rows.append(ui.row(
            ui.button("新しく作る", self._ask_new, ui.Style.primary),
            ui.button("今のキューから作る", self._ask_queue, disabled=self.guild is None)))
        return card.container()

    def _draw_songs(self, card, songs):
        card.add_field("選んでいるリスト", plain(self.chosen))
        self.set_pages(-(-len(songs) // ui.SELECT_LIMIT))
        first = self.page * ui.SELECT_LIMIT
        shown = list(enumerate(songs, 1))[first:first + ui.SELECT_LIMIT]
        card.add_fold(f"曲({len(songs)}曲)", ut.join_within(
            (f"{number}. {url}\n" for number, url in shown), SONGS_LIMIT, "など"))
        if self.is_deleting:
            card.rows.append(self.delete_buttons("このリストを削除"))
            return
        card.rows += ui.select_rows(self._remove, "取り除く曲を選ぶ", [
            discord.SelectOption(label=ut.cut(f"{number}. {url}", 100), value=f"{number}")
            for number, url in shown], is_multiple=True)
        if buttons := self.turn_buttons():
            card.rows.append(ui.row(*buttons))
        card.rows.append(ui.row(
            ui.button("曲を追加", self._ask_songs, ui.Style.success),
            ui.More(ui.MenuAction("リストを削除", self._ask_delete, is_risky=True))))

    async def _choose(self, interaction, values):
        names = list(await read_playlists(self.bot, self.owner.id))
        number = int(values[0])
        self.chosen = names[number] if number < len(names) else None
        self.is_deleting, self.page = False, 0
        await self.refresh(interaction)

    async def _ask_new(self, interaction):
        if await self._allow(interaction, "add"):
            await self._open_new(interaction)

    async def _open_new(self, interaction, name=None, urls=None):
        await interaction.response.send_modal(ui.Form(
            "プレイリストを作る", self._create, name=ui.text_input(
                "リストの名前", description="同じ名前のリストがあるときは、そこに追加します", default=name, max_length=100),
            urls=ui.text_input("曲のURL", description="1行に1つ入力します", default=urls, is_long=True)))

    async def _ask_songs(self, interaction):
        if await self._allow(interaction, "add"):
            await self._open_songs(interaction)

    async def _open_songs(self, interaction, urls=None):
        await interaction.response.send_modal(ui.Form("曲を追加", self._add, urls=ui.text_input(
            "曲のURL", description="1行に1つ入力します", default=urls, is_long=True)))

    async def _create(self, interaction, name, urls):
        async with self._edit() as playlists:
            problem = self._extend(playlists, name, urls)
        if problem:
            await ui.ask_again(interaction, problem, lambda pressed: self._open_new(pressed, name, urls))
            return
        self.chosen, self.is_deleting = name, False
        await self.refresh(interaction, f"`{name}`に保存しました。")

    async def _add(self, interaction, urls):
        async with self._edit() as playlists:
            problem = self._extend(playlists, self.chosen, urls)
        if problem:
            await ui.ask_again(interaction, problem, lambda pressed: self._open_songs(pressed, urls))
            return
        await self.refresh(interaction, "曲を追加しました。")

    def _extend(self, playlists, name, urls):
        """曲を足す。足せないときは理由を返す"""
        urls = [url.strip() for url in urls.splitlines() if url.strip()]
        songs = [*(playlists.get(name) or ()), *urls]
        problem = self._problem(playlists, name, songs)
        if problem is None:
            playlists[name] = songs
        return problem

    @staticmethod
    def _problem(playlists, name, songs):
        if name not in playlists and len(playlists) >= MAX_PLAYLISTS:
            return f"プレイリストは、1人{MAX_PLAYLISTS}件までです。"
        if len(songs) > MAX_SONGS:
            return f"1つのプレイリストに入れられる曲は、{MAX_SONGS}曲までです。"
        return None

    async def _ask_queue(self, interaction):
        if not await self._allow(interaction, "get_queue"):
            return
        problem = self._queue_problem(interaction)
        if problem:
            await self.refresh(interaction, problem)
            return
        await interaction.response.send_modal(ui.Form(
            "今のキューから作る", self._save_queue, name=ui.text_input(
                "リストの名前", description="同じ名前のリストがあるときは、中身が置き換わります", max_length=100)))

    def _queue_problem(self, interaction):
        if not interaction.user.voice:
            return NOT_IN_VOICE
        return None if self.guild.id in self.bot.players else NOT_PLAYING

    async def _save_queue(self, interaction, name):
        problem, queue, songs = self._queue_problem(interaction), [], []
        if problem is None:
            queue = self.bot.players[self.guild.id].queue
            songs = [song.url for song in queue if song.url]
            problem = None if songs else NO_URLS
        if problem is None:
            async with self._edit() as playlists:
                problem = self._problem(playlists, name, songs)
                if problem is None:
                    playlists[name] = songs
        if problem is None:
            self.chosen, self.is_deleting = name, False
            skipped = FILES_SKIPPED if len(songs) < len(queue) else ""
            problem = f"今のキューを`{name}`に保存しました。{skipped}"
        await self.refresh(interaction, problem)

    async def _remove(self, interaction, values):
        if not await self._allow(interaction, "remove"):
            return
        async with self._edit() as playlists:
            songs = playlists.get(self.chosen) or []
            playlists[self.chosen] = [url for number, url in enumerate(songs, 1) if str(number) not in values]
        await self.refresh(interaction, "曲を取り除きました。")

    async def allow_delete(self, interaction):
        return await self._allow(interaction, "delete")

    async def _delete(self, interaction):
        async with self._edit() as playlists:
            playlists.pop(self.chosen, None)
        name, self.chosen, self.is_deleting = self.chosen, None, False
        await self.refresh(interaction, f"`{name}`を削除しました。")

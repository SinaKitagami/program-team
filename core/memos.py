import discord

from core import ui
from core import util as ut
from core.card import Card, plain

MAX_MEMOS = 100
FIRST_NAME = "default"
TEXT_LIMIT = 3000


class MemoScreen(ui.DeletingScreen):
    """/memoの画面。メモを選んで、読んだり変えたりする"""

    def __init__(self, ctx):
        super().__init__(ctx.author)
        self.bot = ctx.bot
        self.chosen = None

    async def _read(self):
        row = await self.bot.cursor.fetchone("SELECT memo FROM users WHERE id = %s", (self.owner.id,))
        return ut.loads(row["memo"], {})

    def _edit(self):
        return self.bot.settings.users.edit(self.owner.id, "memo")

    async def draw(self):
        memos = await self._read()
        if self.chosen not in memos:
            self.chosen = None
        card = Card("📝 メモ", self.bot.ec)
        card.description = f"{len(memos)}件あります。" if memos else "まだメモはありません。"
        card.add_fold(
            "プレイリストとして使う", f"メモの1行に1つずつ曲のURLを入力すると、{self.bot.mention_name('music play')}で`memo:メモの名前`と入力して再生できます。")
        card.rows += ui.select_rows(self._choose, "メモを選ぶ", [
            discord.SelectOption(label=ut.cut(name, 100) or "(名前なし)", value=str(number), default=name == self.chosen)
            for number, name in enumerate(memos)][:MAX_MEMOS])
        buttons = [ui.button("新しく作る", self._ask_new, ui.Style.primary)]
        if self.chosen is not None:
            text = ut.cut(memos[self.chosen] or "(なし)", TEXT_LIMIT)
            card.rows += [discord.ui.Separator(), discord.ui.TextDisplay(f"**{plain(self.chosen)}**\n{text}")]
            buttons += [
                ui.button("編集する", self._ask_change, disabled=len(memos[self.chosen] or "") > ui.TEXT_LIMIT),
                ui.More(ui.MenuAction("削除する", self._ask_delete, is_risky=True))]
        card.rows.append(self.delete_buttons("このメモを削除") if self.is_deleting else ui.row(*buttons))
        return card.container()

    async def _choose(self, interaction, values):
        names = list(await self._read())
        number = int(values[0])
        self.chosen = names[number] if number < len(names) else None
        self.is_deleting = False
        await self.refresh(interaction)

    async def _ask_new(self, interaction):
        await self._open_new(interaction, None if FIRST_NAME in await self._read() else FIRST_NAME)

    async def _open_new(self, interaction, name, text=None):
        await interaction.response.send_modal(ui.Form(
            "新しいメモ", self._create,
            name=ui.text_input("名前", default=name, max_length=100),
            text=ui.text_input("内容", is_long=True, default=text, max_length=TEXT_LIMIT)))

    async def _ask_change(self, interaction):
        text = (await self._read()).get(self.chosen)

        async def submit(interaction, text):
            await self._write(interaction, self.chosen, text)
        await interaction.response.send_modal(ui.Form(
            "メモを編集する", submit, text=ui.text_input("内容", is_long=True, default=text, max_length=4000)))

    async def _create(self, interaction, name, text):
        memos = await self._read()
        problem = None
        if name in memos:
            problem = f"`{name}`は、もうあります。別の名前にするか、一覧から選んで編集してください。"
        elif len(memos) >= MAX_MEMOS:
            problem = f"メモは、1人{MAX_MEMOS}件までです。使わないメモを削除してから、もう一度送ってください。"
        if problem:
            await ui.ask_again(interaction, problem, lambda pressed: self._open_new(pressed, name, text))
        else:
            await self._write(interaction, name, text)

    async def _write(self, interaction, name, text):
        async with self._edit() as memos:
            memos[name] = text
        self.chosen = name
        await self.refresh(interaction, "保存しました。")

    async def _delete(self, interaction):
        async with self._edit() as memos:
            memos.pop(self.chosen, None)
        name, self.chosen, self.is_deleting = self.chosen, None, False
        await self.refresh(interaction, f"`{name}`を削除しました。")

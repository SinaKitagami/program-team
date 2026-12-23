import discord

import m10s_util as ut
from core import ui
from core.card import Card, plain

MAX_MEMOS = 100
TEXT_LIMIT = 3000


class MemoScreen(ui.Screen):
    """/memoの画面。メモを選んで、読んだり変えたりする"""

    def __init__(self, ctx):
        super().__init__(ctx.author)
        self.bot = ctx.bot
        self.chosen = None
        self.is_deleting = False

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
            "プレイリストとして使う", "メモの1行に1つずつ曲のURLを書くと、`/music play`で`memo:メモの名前`と書いて再生できます。")
        card.rows += ui.select_rows(self._choose, "メモを選ぶ", [
            discord.SelectOption(label=ut.cut(name, 100) or "(名前なし)", value=str(number), default=name == self.chosen)
            for number, name in enumerate(memos)][:MAX_MEMOS])
        buttons = [ui.button("新しく書く", self._ask_new, ui.Style.primary)]
        if self.chosen is not None:
            text = ut.cut(memos[self.chosen] or "(なし)", TEXT_LIMIT)
            card.rows += [discord.ui.Separator(), discord.ui.TextDisplay(f"**{plain(self.chosen)}**\n{text}")]
            buttons += [
                ui.button("書き直す", self._ask_change, disabled=len(memos[self.chosen] or "") > ui.TEXT_LIMIT),
                ui.More(ui.MenuAction("消す", self._ask_delete, is_risky=True))]
        if self.is_deleting:
            buttons = [ui.button("このメモを消す", self._delete, ui.Style.danger), ui.button("やめる", self._keep)]
        card.rows.append(ui.row(*buttons))
        return card.container()

    async def _choose(self, interaction, values):
        names = list(await self._read())
        number = int(values[0])
        self.chosen = names[number] if number < len(names) else None
        self.is_deleting = False
        await self.refresh(interaction)

    async def _ask_new(self, interaction):
        await interaction.response.send_modal(ui.Form(
            "新しいメモ", self._write,
            name=ui.text_input("名前", description="同じ名前のメモがあるときは、置き換わる", default="default", max_length=100),
            text=ui.text_input("内容", is_long=True, max_length=TEXT_LIMIT)))

    async def _ask_change(self, interaction):
        text = (await self._read()).get(self.chosen)

        async def submit(interaction, text):
            await self._write(interaction, self.chosen, text)
        await interaction.response.send_modal(ui.Form(
            "メモを書き直す", submit, text=ui.text_input("内容", is_long=True, default=text, max_length=4000)))

    async def _write(self, interaction, name, text):
        async with self._edit() as memos:
            is_full = name not in memos and len(memos) >= MAX_MEMOS
            if not is_full:
                memos[name] = text
        if not is_full:
            self.chosen = name
        await self.refresh(interaction, f"メモは、1人{MAX_MEMOS}件までです。" if is_full else "保存しました。")

    async def _ask_delete(self, interaction):
        self.is_deleting = True
        await self.refresh(interaction)

    async def _keep(self, interaction):
        self.is_deleting = False
        await self.refresh(interaction)

    async def _delete(self, interaction):
        async with self._edit() as memos:
            memos.pop(self.chosen, None)
        name, self.chosen, self.is_deleting = self.chosen, None, False
        await self.refresh(interaction, f"`{name}`を消しました。")

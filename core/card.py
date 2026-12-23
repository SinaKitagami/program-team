import discord

import m10s_util as ut
from core import ui

TEXT_LIMIT = 4000
FIELD_LIMIT = 1024
FOLDS_PER_ITEM = 10
LABEL_LIMIT = 100

plain = discord.utils.escape_markdown


class Card:
    """情報を見せる画面。文章・折りたたみ・画像をまとめ、1つのContainerにする"""

    def __init__(self, title, color, *, author=None, icon=None):
        """iconは右上に出す画像のURL"""
        self.heading = f"### {plain(title)}"
        if author:
            self.heading += f"\n**{plain(author)}**"
        self.color = color
        self.icon = icon
        self.description = None
        self.footer = None
        self.images = []
        self._fields = []
        self._folds = []

    def add_field(self, name, value):
        value = ut.cut(str(value), FIELD_LIMIT) or "(なし)"
        name = name if name.endswith(":") else f"{name}:"
        self._fields.append(f"**{plain(name)}**{chr(10) if chr(10) in value else ' '}{value}")

    def add_fold(self, label, text):
        """押すと開く欄。長い一覧に使う"""
        self._folds.append(ui.Fold(ut.cut(label, LABEL_LIMIT), text or "(なし)"))

    @property
    def fold_count(self):
        return len(self._folds)

    @property
    def remaining(self):
        """あと何文字入るか"""
        used = len(self._head) + len(self._body) + len(self._foot) + sum(len(fold.text) for fold in self._folds)
        return TEXT_LIMIT - used

    @property
    def _head(self):
        return "\n".join(filter(None, (self.heading, self.description)))

    @property
    def _body(self):
        return "\n".join(self._fields)

    @property
    def _foot(self):
        return f"-# {self.footer}" if self.footer else ""

    def container(self):
        head = discord.ui.TextDisplay(self._head)
        parts = [discord.ui.Section(head, accessory=discord.ui.Thumbnail(self.icon)) if self.icon else head]
        if self._fields:
            parts.append(discord.ui.TextDisplay(self._body))
        for start in range(0, len(self._folds), FOLDS_PER_ITEM):
            parts.append(ui.Collapsible(*self._folds[start:start + FOLDS_PER_ITEM]))
        if self.images:
            parts.append(discord.ui.MediaGallery(*map(discord.MediaGalleryItem, self.images)))
        if self.footer:
            parts.append(discord.ui.TextDisplay(self._foot))
        return discord.ui.Container(*parts, accent_colour=self.color if int(self.color) else None)

    async def send(self, ctx):
        view = discord.ui.LayoutView()
        view.add_item(self.container())
        return await ctx.send(view=view, allowed_mentions=discord.AllowedMentions.none())

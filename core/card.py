import datetime
from typing import Any

import discord

from core import ui
from core import util as ut

FIELD_LIMIT = 1024
FOLDS_PER_ITEM = 10
LABEL_LIMIT = 100
URL_LIMIT = 512
MAX_IMAGES = 10

plain = discord.utils.escape_markdown


def plain_name(text):
    """名前や見出しを、装飾もリンクも付かない文にする"""
    if "://" in text or ut.INVITE_REGEX.search(text):
        text = text.replace("/", "／")
    return plain(text)


def as_text(value):
    """値を画面に出す文にする。日時は、見る人の時刻で表示される"""
    if value is None or value == "":
        return "(なし)"
    if isinstance(value, bool):
        return "はい" if value else "いいえ"
    if isinstance(value, datetime.datetime):
        return f"{discord.utils.format_dt(value, 'D')}({discord.utils.format_dt(value, 'R')})"
    return str(value)


class Card:
    """1枚の画面。文章・折りたたみ・画像と、操作する部品の行(rows)をまとめ、1つのContainerにする"""

    def __init__(self, title, color, *, icon=None):
        """iconは右上に出す画像のURL"""
        self.heading = f"### {plain_name(title)}"
        self.color = color
        self.icon = icon
        self.description: str | None = None
        self.footer: str | None = None
        self.images: list[Any] = []
        self.buttons: list[discord.ui.Button] = []
        self.rows: list[discord.ui.Item] = []
        self._fields: list[str] = []
        self._folds: list[ui.Fold] = []

    def add_field(self, name, value):
        value = ut.cut(as_text(value), FIELD_LIMIT)
        name = name if name.endswith(":") else f"{name}:"
        value, gap = value.strip("\n"), "\n" if "\n" in value else " "
        self._fields.append(f"**{plain(name)}**{gap}{value}")

    def add_link(self, label, url):
        """押すとブラウザーで開くボタン。長すぎるURLはDiscordが受け付けないので出さない"""
        if url and len(url) <= URL_LIMIT:
            self.buttons.append(discord.ui.Button(label=label, url=url))

    def add_fold(self, label, text, description=None):
        """押すと開く欄。長い一覧に使う"""
        self._folds.append(ui.Fold(ut.cut(label, LABEL_LIMIT), text if text.strip() else "(なし)", description))

    def add_media(self, attachments):
        """添付された画像と動画を並べる。ほかのファイルは名前だけにする"""
        media = [file for file in attachments if (file.content_type or "").startswith(("image/", "video/"))]
        self.images += [
            discord.MediaGalleryItem(file.url, spoiler=file.is_spoiler()) for file in media[:MAX_IMAGES]]
        if others := [file for file in attachments if file not in media[:MAX_IMAGES]]:
            self.add_field("添付ファイル", plain("、".join(file.filename for file in others)))

    @property
    def fold_count(self):
        return len(self._folds)

    @property
    def remaining(self):
        """あと何文字入るか"""
        used = len(self._head) + len(self._body) + len(self._foot) + sum(len(fold.text) for fold in self._folds)
        return ui.TEXT_LIMIT - used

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
        text = discord.ui.TextDisplay("\n".join(filter(None, (self._head, self._body))))
        parts: list[discord.ui.Item] = [
            discord.ui.Section(text, accessory=discord.ui.Thumbnail(self.icon)) if self.icon else text]
        parts += [
            ui.Collapsible(*self._folds[start:start + FOLDS_PER_ITEM])
            for start in range(0, len(self._folds), FOLDS_PER_ITEM)]
        if self.images:
            parts.append(discord.ui.MediaGallery(*(
                image if isinstance(image, discord.MediaGalleryItem) else discord.MediaGalleryItem(image)
                for image in self.images)))
        if self.footer:
            parts.append(discord.ui.TextDisplay(self._foot))
        if self.buttons:
            parts.append(discord.ui.ActionRow(*self.buttons))
        parts += self.rows
        return discord.ui.Container(*parts, accent_colour=self.color if int(self.color) else None)

    def view(self):
        return ui.Layout(timeout=None).add_item(self.container())

    def stamp(self, moment=None):
        """一番下に日時を出す。省略すると今の時刻"""
        self.footer = discord.utils.format_dt(moment or discord.utils.utcnow(), "f")
        return self

    async def send(self, target, **options):
        """targetは、コマンドのContextか、送り先のチャンネル"""
        return await target.send(view=self.view(), allowed_mentions=discord.AllowedMentions.none(), **options)

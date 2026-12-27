import os
import re
import time
from types import SimpleNamespace
from typing import Any, NamedTuple

import discord

EMOJI_LENGTH = 30
SYMBOLS = (
    "©®‼⁉™ℹ↔-↙↩↪⌚⌛⌨⏏⏩-⏳⏸-⏺Ⓜ▪▫▶◀◻-◾☀-☄☎☑☔☕☘☝☠☢☣☦☪☮☯☸-☺♀♂♈-♓♟♠♣♥♦♨♻♾♿⚒-⚗⚙⚛⚜⚠⚡⚧⚪⚫⚰⚱⚽⚾⛄⛅⛈⛎⛏⛑⛓⛔⛩⛪⛰-⛵⛷-⛺⛽"
    "✂✅✈-✍✏✒✔✖✝✡✨✳✴❄❇❌❎❓-❕❗❣❤➕-➗➡➰➿⤴⤵⬅-⬇⬛⬜⭐⭕〰〽㊗㊙"
    "\U0001f004\U0001f0cf\U0001f170-\U0001f19a\U0001f201-\U0001f251\U0001f300-\U0001faff")
_ONE_EMOJI = f"[{SYMBOLS}]\ufe0f?[\U0001f3fb-\U0001f3ff]?\ufe0f?[\U000e0020-\U000e007f]*"
EMOJI = re.compile(
    f"[0-9#*]\ufe0f?\u20e3|[\U0001f1e6-\U0001f1ff]{{2}}|{_ONE_EMOJI}(?:\u200d{_ONE_EMOJI})*")
TEXT_LIMIT = 4000
SELECT_LIMIT = 25
DOUBLE_SECONDS = 3
COLOR = 0x42bcf4
ERROR_COLOR = 0xe5534b
Style = discord.ButtonStyle


def once(callback):
    """続けて2回押されたとき、1回目が終わるまでの2回目は動かさない"""
    pressed = {}

    async def run(interaction):
        user_id, now = interaction.user.id, time.monotonic()
        if now - pressed.get(user_id, -DOUBLE_SECONDS) < DOUBLE_SECONDS:
            await interaction.response.defer()
            return
        pressed[user_id] = now
        try:
            await callback(interaction)
        finally:
            pressed.pop(user_id, None)
    return run


def button(label, callback, style=Style.secondary, *, emoji=None, disabled=False):
    made = discord.ui.Button(label=label, style=style, emoji=emoji, disabled=disabled)
    if callback:
        made.callback = once(callback)
    return made


def select(callback, placeholder, kind: Any = discord.ui.Select, **options):
    """選ぶと、callback(interaction, 選んだもののリスト)を呼ぶメニュー"""
    made = kind(placeholder=placeholder, **options)

    async def choose(interaction):
        await callback(interaction, made.values)
    made.callback = choose
    return made


def row(*items):
    return discord.ui.ActionRow(*items)


def link_row(*links):
    """押すとブラウザーで開くボタンの行。linksは、表示名とURLの組"""
    return row(*(discord.ui.Button(label=label, url=url) for label, url in links))


def small(text):
    """部品の上に付ける小さな見出し"""
    return discord.ui.TextDisplay(f"-# {text}")


def select_rows(callback, placeholder, options, *, is_multiple=False):
    """選択肢が25個を超えるときは、メニューを分けて並べる"""
    rows = []
    for start in range(0, len(options), SELECT_LIMIT):
        part = options[start:start + SELECT_LIMIT]
        label = placeholder if len(options) <= SELECT_LIMIT else f"{placeholder}({start + 1}〜{start + len(part)})"
        rows.append(row(select(callback, label, options=part, max_values=len(part) if is_multiple else 1)))
    return rows


def find_emoji(bot, text):
    """ボタンやリアクションに使える絵文字の文字列。使えなければNone"""
    text = text.strip()
    custom_id = text if text.isdecimal() else discord.PartialEmoji.from_str(text).id
    if custom_id:
        emoji = bot.get_emoji(int(custom_id))
        return str(emoji) if emoji else None
    return text if len(text) <= EMOJI_LENGTH and EMOJI.fullmatch(text) else None


class Fold(NamedTuple):
    label: str
    text: str
    description: str | None = None


class Collapsible(discord.ui.Item):
    """折りたたんで見せる文章。discord.py 2.7.1に無い部品なので、送る形をここで作る"""

    TYPE = 24

    def __init__(self, *folds):
        super().__init__()
        self.folds = folds

    @property
    def width(self):
        return 5

    @property
    def _total_count(self):
        return 1 + len(self.folds)

    def _is_v2(self):
        return True

    def to_component_dict(self):
        items = []
        for fold in self.folds:
            item = {"label": fold.label, "components": [discord.ui.TextDisplay(fold.text).to_component_dict()]}
            if fold.description:
                item["description"] = fold.description
            items.append(item)
        return {"type": self.TYPE, "items": items}


class MenuAction(discord.ui.Item):
    """Moreの中の1つ。押すとcallback(interaction)を呼ぶ"""

    def __init__(self, label, callback, *, is_risky=False, disabled=False):
        super().__init__()
        self.label = label
        self.callback = once(callback)
        self.is_risky = is_risky
        self.disabled = disabled
        self.custom_id = os.urandom(16).hex()
        self.menu: Any = None

    @property
    def type(self) -> Any:
        return SimpleNamespace(value=26)

    @property
    def view(self):
        return self.menu.view

    def is_dispatchable(self):
        return True

    def to_component_dict(self):
        return {
            "type": self.type.value, "custom_id": self.custom_id, "label": self.label,
            "style": 2 if self.is_risky else 1,
            "disabled": self.disabled}


class More(discord.ui.Item):
    """「…」のボタン。あまり使わない操作をしまう。discord.py 2.7.1に無い部品なので、送る形をここで作る"""

    TYPE = 25

    def __init__(self, *actions):
        super().__init__()
        self.actions = actions
        for action in actions:
            action.menu = self

    @property
    def width(self):
        return 1

    def _is_v2(self):
        return True

    def to_component_dict(self):
        return {"type": self.TYPE, "groups": [{"components": [action.to_component_dict() for action in self.actions]}]}


class ColorPicker(discord.ui.Item):
    """入力画面で色を選ぶ欄。valueは0から0xFFFFFFまでの数。discord.py 2.7.1に無い部品なので、送る形をここで作る"""

    TYPE = 28

    def __init__(self, *, default=None):
        super().__init__()
        self.custom_id = os.urandom(16).hex()
        self.default = default
        self.value = default

    def _handle_submit(self, interaction, data, resolved):
        self.value = data.get("value")

    def to_component_dict(self):
        found = {"type": self.TYPE, "custom_id": self.custom_id, "required": True}
        if self.default is not None:
            found["default"] = self.default
        return found


class LargeThumbnail(discord.ui.Thumbnail):
    """幅の狭い端末でも小さくならない画像。discord.py 2.7.1に無い指定なので、送る形をここで作る"""

    SIZE = 1

    def to_component_dict(self):
        return {**super().to_component_dict(), "size": self.SIZE}


class FileInput(discord.ui.FileUpload):
    """選べるファイルの種類を絞れるファイルの欄。typesは"audio"や".pdf"など"""

    def __init__(self, *types, **options):
        super().__init__(**options)
        self.types = types

    def to_component_dict(self) -> Any:
        return {**super().to_component_dict(), "file_types": list(self.types)}

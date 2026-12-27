from typing import Any

import discord

from core.ui.parts import SELECT_LIMIT, ColorPicker, FileInput
from core.ui.replies import is_paused, report

INPUT_LIMIT = 4000
FORM_SECONDS = 3600
PICKERS = (discord.ui.UserSelect, discord.ui.RoleSelect, discord.ui.ChannelSelect)


class InputModal(discord.ui.Modal):
    """入力画面。失敗したときは利用者に案内する。閉じられたことは分からないので、時間で片付ける"""

    def __init__(self, *, timeout=FORM_SECONDS, **options):
        super().__init__(timeout=timeout, **options)

    async def interaction_check(self, interaction):
        return not await is_paused(interaction)

    async def on_error(self, interaction, error):
        await report(interaction, error, type(self).__name__)


def text_input(label, *, description=None, is_long=False, **options):
    """defaultがmax_lengthより長いと入力画面が開けないので、保存済みの長い値も出せるようにする"""
    default = options.get("default")
    if default:
        options["default"] = default = default[:INPUT_LIMIT]
        options["max_length"] = max(len(default), options.get("max_length") or INPUT_LIMIT)
    style = discord.TextStyle.paragraph if is_long else discord.TextStyle.short
    return discord.ui.Label(
        text=label, description=description, component=discord.ui.TextInput(style=style, **options))


def pick_input(label, kind: Any, *, description=None, **options):
    """役職やチャンネルを選ぶ欄。kindはdiscord.ui.RoleSelectなど。空でも送れるようにするには、required=Falseを付ける"""
    if kind in PICKERS:
        options.setdefault("required", True)
    return discord.ui.Label(text=label, description=description, component=kind(**options))


def file_input(label, *types, description=None, **options):
    """ファイルを1つ添付する欄。typesは"image"など"""
    return discord.ui.Label(text=label, description=description, component=FileInput(*types, **options))


def split_inputs(label, options, *, is_required=True, count=4):
    """選択肢が25個を超えるときは、選ぶ欄を分けて並べる。countは欄の数の上限"""
    parts = [options[start:start + SELECT_LIMIT] for start in range(0, len(options), SELECT_LIMIT)][:count]
    return [
        pick_input(
            label if len(parts) == 1 else f"{label}({number}/{len(parts)})", discord.ui.Select,
            options=part, required=is_required and len(parts) == 1)
        for number, part in enumerate(parts, 1)]


def input_value(label):
    """入力画面の欄の値。選ぶ欄はリストになる"""
    item = label.component
    is_single = isinstance(item, (discord.ui.TextInput, discord.ui.RadioGroup, discord.ui.Checkbox, ColorPicker))
    return item.value if is_single else item.values


def keep_input(label):
    """入力画面を開き直したときに、送られた値が残るようにする"""
    item: Any = label.component
    if isinstance(item, discord.ui.TextInput):
        item.default = item.value
    elif isinstance(item, discord.ui.Select):
        for option in item.options:
            option.default = option.value in item.values
    elif isinstance(item, discord.ui.RadioGroup):
        for option in item.options:
            option.default = option.value == item.value
    elif isinstance(item, discord.ui.Checkbox):
        item.default = bool(item.value)
    elif isinstance(item, ColorPicker):
        item.default = item.value
    elif isinstance(item, PICKERS):
        item.default_values = item.values


class Form(InputModal):
    """送るとsubmit(interaction, 名前=入力した値)を呼ぶ入力画面。選ぶ欄の値はリストになる"""

    def __init__(self, title, submit, /, **inputs):
        super().__init__(title=title)
        self.submit = submit
        self.inputs = inputs
        for label in inputs.values():
            self.add_item(label)

    async def _reopen(self, interaction):
        for label in self.inputs.values():
            keep_input(label)
        form = Form(self.title, self.submit, **self.inputs)
        form.interaction_check = self.interaction_check
        await interaction.response.send_modal(form)

    async def on_submit(self, interaction):
        interaction.extras["reopen"] = self._reopen
        await self.submit(interaction, **{name: input_value(label) for name, label in self.inputs.items()})

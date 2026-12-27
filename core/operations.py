import enum
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import NamedTuple

import discord

from core import ui
from core import util as ut
from core.errors import REQUEST_ERRORS
from core.slash import Context

REFUSED = "この操作を使う権限がありません。"
MAX_FIELDS = 5
LARGEST_ID = 2 ** 63 - 1
TARGET_LIMIT = 1000
CATEGORIES = {
    "ユーザー": "👤", "サーバー": "🏠", "グローバルチャット": "🌐", "パートナー": "🤝", "feature": "🔑", "Bot": "🤖", "Cog": "🧩",
    "DBとPython": "💾"}


class Role(enum.Enum):
    """操作を使える人"""

    OWNER = "Botの所有者"
    TEAM = "チーム☆思惟奈ちゃん"
    MODERATOR = "グローバルチャットのモデレーター"
    EVAL = "allow_evalを持つ人"


async def has_role(bot, user, role):
    if role is Role.OWNER:
        return await bot.is_owner(user)
    if role is Role.TEAM:
        return user.id in bot.team_sina or await has_role(bot, user, Role.MODERATOR)
    if role is Role.MODERATOR:
        row = await bot.settings.users.get(user.id)
        return bool(row and row["gmod"])
    if role is Role.EVAL:
        return "allow_eval" in bot.features_of(user.id)
    return False


def number(text):
    return int(text.strip())


def _id(text):
    value = number(text)
    if not 0 <= value <= LARGEST_ID:
        raise ValueError(f"IDの範囲の外: {value}")
    return value


def numbers(text):
    return [int(word) for word in text.split()]


def optional(read):
    """空欄をNoneにする"""
    return lambda text: read(text) if text.strip() else None


def yes_or_no(value):
    return value == "yes"


class Field(NamedTuple):
    """入力欄。choicesがあれば選択肢から選び、無ければ文字で書く。loggedは、実行ログに残してよい欄"""

    name: str
    label: str
    read: Callable = str
    default: str | None = None
    required: bool = True
    long: bool = False
    limit: int = 4000
    choices: tuple = ()
    description: str | None = None
    logged: bool = False


def target_id(name, label):
    return Field(name, label, _id, logged=True)


def switch(name, label):
    return Field(name, label, yes_or_no, default="yes", choices=(("はい", "yes"), ("いいえ", "no")))


@dataclass(frozen=True)
class Operation:
    """/manageから動かす操作。runはContextと、入力欄の名前の引数を受け取る。

    元に戻せない操作はis_riskyにして、ボタンを赤くする
    """

    key: str
    label: str
    category: str
    role: Role
    run: Callable[..., Awaitable]
    fields: tuple = ()
    cooldown: int = 0
    is_risky: bool = False


OPERATIONS = {}
_used_at = {}


def operation(key, label, *fields, category, role, cooldown=0, is_risky=False):
    if not isinstance(role, Role) or category not in CATEGORIES or len(fields) > MAX_FIELDS:
        raise TypeError(f"{key}の使える人か、分類か、入力欄の数が正しくない")

    def decorator(run):
        OPERATIONS[key] = Operation(key, label, category, role, run, fields, cooldown, is_risky)
        return run
    return decorator


def forget(module):
    """読み直しや取り外しの前に、そのファイルの操作を消す"""
    for key in [key for key, found in OPERATIONS.items() if found.run.__module__ == module]:
        del OPERATIONS[key]


async def has_settings(ctx, user_id):
    """設定を変えられる人か。思惟奈ちゃんを使ったことがなければ、案内してFalseを返す"""
    if await ctx.bot.settings.users.get(user_id):
        return True
    await ctx.fail("そのIDのユーザーは、まだ思惟奈ちゃんを使ったことがないため、設定できません。IDを確認してください。")
    return False


async def available(bot, user):
    """この人が使える操作。分類の順に並べる"""
    allowed = {role: await has_role(bot, user, role) for role in Role}
    order = list(CATEGORIES)
    return sorted(
        (found for found in OPERATIONS.values() if allowed[found.role]), key=lambda found: order.index(found.category))


def recent(user, found):
    """foundのうち、この人がBotの起動後に使ったもの。新しい順"""
    used = [chosen for chosen in found if (chosen.key, user.id) in _used_at]
    return sorted(used, key=lambda chosen: _used_at[chosen.key, user.id], reverse=True)


async def refuse(interaction, text=REFUSED):
    await ui.tell(interaction, text)


async def start(interaction, chosen):
    """選ばれた操作を始める。入力が要るときは、入力画面を開く"""
    if not await has_role(interaction.client, interaction.user, chosen.role):
        await refuse(interaction)
    elif chosen.fields:
        await interaction.response.send_modal(OperationModal(chosen))
    else:
        await execute(interaction, chosen, {})


async def _log(interaction, chosen, values):
    """操作の名前、実行した人、対象を残す。SQLやコードの中身は残さない"""
    bot, user = interaction.client, interaction.user
    target = " ".join(str(values[field.name]) for field in chosen.fields if field.logged) or "なし"
    bot.logger.info("運営の操作:%s 実行者:%s(%s) 対象:%s", chosen.key, user, user.id, target)
    try:
        await bot.log_command(
            "運営", chosen.key, user, interaction.guild, interaction.channel, interaction.created_at,
            target=ut.cut(target, TARGET_LIMIT))
    except REQUEST_ERRORS:
        bot.logger.exception("運営の操作を実行ログのチャンネルに送れなかった")


async def execute(interaction, chosen, values):
    """操作を動かす唯一の入り口。画面を開いた後に権限を外された人も、ここで止める"""
    bot, user = interaction.client, interaction.user
    if not await has_role(bot, user, chosen.role):
        await refuse(interaction)
        return
    wait = _used_at.get((chosen.key, user.id), float("-inf")) + chosen.cooldown - time.monotonic()
    if wait > 0:
        await Context(interaction, private=True).fail(f"続けて使えません。{wait:.0f}秒後にもう一度お試しください。")
        return
    _used_at[chosen.key, user.id] = time.monotonic()
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        await _log(interaction, chosen, values)
        await chosen.run(Context(interaction, private=True), **values)
    except Exception as error:
        await ui.report(interaction, error, f"manage {chosen.key}")


class OperationModal(ui.InputModal):
    def __init__(self, chosen, written=None):
        super().__init__(title=chosen.label)
        self.chosen = chosen
        self.inputs = {}
        for field in chosen.fields:
            value = (written or {}).get(field.name, field.default)
            self.inputs[field.name] = item = self._input(field, value)
            self.add_item(discord.ui.Label(text=field.label, description=field.description, component=item))

    @staticmethod
    def _input(field, value):
        if field.choices:
            return discord.ui.RadioGroup(custom_id=field.name, options=[
                discord.RadioGroupOption(label=label, value=choice, default=choice == value)
                for label, choice in field.choices])
        style = discord.TextStyle.paragraph if field.long else discord.TextStyle.short
        return discord.ui.TextInput(
            custom_id=field.name, default=value, required=field.required, style=style, max_length=field.limit)

    async def on_submit(self, interaction):
        written = {name: item.value for name, item in self.inputs.items()}

        async def reopen(pressed):
            await pressed.response.send_modal(OperationModal(self.chosen, written))
        values = {}
        for field in self.chosen.fields:
            try:
                values[field.name] = field.read(written[field.name])
            except ValueError:
                await ui.ask_again(interaction, f"「{field.label}」は数字で入力してください。", reopen)
                return
        interaction.extras["reopen"] = reopen
        await execute(interaction, self.chosen, values)

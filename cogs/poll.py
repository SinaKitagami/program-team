import json
import shlex
from typing import NamedTuple, Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash, ui

MAX_ANSWERS = 20
TITLE_LIMIT = 256
POLL_LIMIT = 3800
BAR_LENGTH = 10
LABEL_LIMIT = 80
KEYCAPS = [f"{number}\N{VARIATION SELECTOR-16}\N{COMBINING ENCLOSING KEYCAP}" for number in range(1, 10)] + ["🔟"]
ENDED = "このアンケートは終了しています。"


class PollError(Exception):
    """アンケートを作れない理由。利用者に見せる文章を持つ"""


class Answer(NamedTuple):
    mark: str
    text: str


def split_words(text):
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def answers_from_pairs(bot, text):
    """「絵文字 答え 絵文字 答え」の書き方。組になっていなければNone"""
    words = split_words(text)
    marks, texts = words[::2], words[1::2]
    if not words or len(marks) != len(texts) or not all(text.strip() for text in texts):
        return None
    return [Answer(ui.find_emoji(bot, mark), text) for mark, text in zip(marks, texts)]


def answers_from_lines(bot, text):
    """1行に1つの書き方。行の先頭に絵文字がなければ、番号を付ける"""
    answers = []
    for number, line in enumerate(filter(None, map(str.strip, text.splitlines()))):
        first, _, rest = line.partition(" ")
        mark = ui.find_emoji(bot, first)
        if mark and rest.strip():
            answers.append(Answer(mark, rest.strip()))
        else:
            answers.append(Answer(KEYCAPS[number] if number < len(KEYCAPS) else str(number + 1), line))
    return answers


def poll_text(title, answers, votes):
    counts = [0] * len(answers)
    for number in votes.values():
        counts[number] += 1
    lines = [f"### 📊 {title}"]
    for answer, count in zip(answers, counts):
        share = count / len(votes) if votes else 0
        filled = round(share * BAR_LENGTH)
        lines += [
            f"{answer.mark} {answer.text}", f"{'▰' * filled}{'▱' * (BAR_LENGTH - filled)} **{count}票**({share:.0%})"]
    return "\n".join(lines)


def poll_view(title, answers, votes, color, *, closed=False):
    footer = f"-# 合計{len(votes)}票・{'締め切りました' if closed else 'もう一度押すと取り消せます'}"
    parts = [discord.ui.TextDisplay(poll_text(title, answers, votes)), discord.ui.TextDisplay(footer)]
    if not closed:
        buttons = [AnswerButton(number, answer) for number, answer in enumerate(answers)]
        parts += [ui.row(*buttons[start:start + 5]) for start in range(0, len(buttons), 5)]
        parts.append(ui.row(CloseButton()))
    view = ui.Layout(timeout=None)
    return view.add_item(discord.ui.Container(*parts, accent_colour=color))


class AnswerButton(discord.ui.DynamicItem[discord.ui.Button], template=r"poll:answer:(?P<number>\d+)"):
    def __init__(self, number, answer=None):
        button = discord.ui.Button(custom_id=f"poll:answer:{number}", label="答え")
        if answer:
            button.label = ut.cut(answer.text, LABEL_LIMIT)
            if answer.mark.isdecimal():
                button.label = ut.cut(f"{answer.mark}. {answer.text}", LABEL_LIMIT)
            else:
                button.emoji = answer.mark
        super().__init__(button)
        self.number = number

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(int(match["number"]))

    @ui.reports_errors
    async def callback(self, interaction):
        await interaction.client.get_cog("Poll").vote(interaction, self.number)


class CloseButton(discord.ui.DynamicItem[discord.ui.Button], template="poll:close"):
    def __init__(self):
        super().__init__(discord.ui.Button(
            custom_id="poll:close", label="締め切る", style=discord.ButtonStyle.danger))

    @classmethod
    async def from_custom_id(cls, _interaction, _item, _match):
        return cls()

    @ui.reports_errors
    async def callback(self, interaction):
        await interaction.client.get_cog("Poll").close(interaction)


class Poll(commands.Cog):
    """票は、締め切るまでpollsの表に持つ。1つの行にまとめ、票を入れる間は行を押さえる"""

    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(AnswerButton, CloseButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(AnswerButton, CloseButton)

    @slash.command(name="poll", description="ボタンで答えるアンケートを作ります。")
    @app_commands.describe(
        title="アンケートのタイトル",
        choices="答えの絵文字とテキストを、空白で区切って交互に並べる(例:👍 はい 👎 いいえ)。省略すると入力画面で書けます")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @slash.guild_only()
    async def q(self, ctx, title: Optional[str] = None, *, choices: Optional[str] = None):
        if title is None or choices is None:
            await self._open_form(ctx.interaction, title)
            return
        answers = answers_from_pairs(self.bot, choices)
        if answers is None:
            await ctx.fail("不備があります。`/poll`の説明を確認してください。")
            return
        if not all(answer.mark for answer in answers):
            await ctx.fail("何らかの不備で、アンケートの作成に失敗しました。")
            return
        try:
            await self.start(ctx, title, answers)
        except PollError as error:
            await ctx.fail(str(error))

    async def _open_form(self, interaction, title=None, lines=None):
        await interaction.response.send_modal(ui.Form(
            "アンケートを作る", self._submit,
            title=ui.text_input("タイトル", max_length=TITLE_LIMIT, default=title and title[:TITLE_LIMIT]),
            lines=ui.text_input(
                "答え", description="1行に1つ書きます。先頭に絵文字と空白を付けると、その絵文字になります。", is_long=True,
                max_length=3000, default=lines)))

    async def _submit(self, interaction, title, lines):
        try:
            await self.start(slash.Context(interaction), title, answers_from_lines(self.bot, lines))
        except PollError as error:
            await ui.ask_again(interaction, str(error), lambda pressed: self._open_form(pressed, title, lines))

    async def start(self, ctx, title, answers):
        if not answers:
            raise PollError("答えを1つ以上書いてください。")
        if len(answers) > MAX_ANSWERS:
            raise PollError(f"答えは{MAX_ANSWERS}個までです。")
        if len(title) > TITLE_LIMIT or len(poll_text(title, answers, {})) > POLL_LIMIT:
            raise PollError("タイトルか答えが長すぎます。短くしてください。")
        view = poll_view(title, answers, {}, self.bot.ec)
        if view.is_cut:
            raise PollError("タイトルか答えが長すぎます。短くしてください。")
        message = await ctx.send(view=view)
        await self.bot.cursor.execute(
            "INSERT INTO polls (message_id, author_id, title, answers, votes) VALUES (%s, %s, %s, %s, '{}')",
            (message.id, ctx.author.id, title, json.dumps(answers)))

    @staticmethod
    async def _lock(cursor, message_id):
        """(作った人のID, タイトル, 答え, 票)。締め切った後ならNone"""
        await cursor.execute(
            "SELECT author_id, title, answers, votes FROM polls WHERE message_id = %s FOR UPDATE", (message_id,))
        row = await cursor.fetchone()
        if row is None:
            return None
        answers = [Answer(*answer) for answer in json.loads(row["answers"])]
        return row["author_id"], row["title"], answers, json.loads(row["votes"])

    async def vote(self, interaction, number):
        """1人1票。別の答えを押すと移り、同じ答えをもう一度押すと取り消す"""
        voter = str(interaction.user.id)
        async with self.bot.cursor.transaction() as cursor:
            poll = await self._lock(cursor, interaction.message.id)
            if poll is not None:
                _author_id, title, answers, votes = poll
                cancelled = votes.get(voter) == number
                if cancelled:
                    del votes[voter]
                else:
                    votes[voter] = number
                await cursor.execute(
                    "UPDATE polls SET votes = %s WHERE message_id = %s", (json.dumps(votes), interaction.message.id))
        if poll is None:
            await ui.tell(interaction, ENDED)
            return
        await interaction.response.edit_message(view=poll_view(title, answers, votes, self.bot.ec))
        text = ut.cut(answers[number].text, 1000)
        await ui.tell(
            interaction, f"「{text}」への投票を取り消しました。" if cancelled else f"「{text}」に投票しました。", color=ui.COLOR)

    async def close(self, interaction):
        async with self.bot.cursor.transaction() as cursor:
            poll = await self._lock(cursor, interaction.message.id)
            is_author = poll is not None and poll[0] == interaction.user.id
            if is_author:
                await cursor.execute("DELETE FROM polls WHERE message_id = %s", (interaction.message.id,))
        if poll is None:
            await ui.tell(interaction, ENDED)
        elif not is_author:
            await ui.tell(interaction, "アンケートを作った人だけが締め切れます。")
        else:
            _author_id, title, answers, votes = poll
            await interaction.response.edit_message(
                view=poll_view(title, answers, votes, self.bot.ec, closed=True))


async def setup(bot):
    await bot.add_cog(Poll(bot))

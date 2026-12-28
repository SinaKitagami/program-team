import json
import shlex
import time
from dataclasses import dataclass, field
from typing import Any, NamedTuple

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from core import slash, ui, when
from core import util as ut
from core.timer import MAX_WAIT, RETRY_SECONDS, Timer

MAX_ANSWERS = 20
TITLE_LIMIT = 256
POLL_LIMIT = 3800
BAR_LENGTH = 10
LABEL_LIMIT = 80
MAX_DAYS = 366
CLOSINGS = ("30分後", "1時間後", "3時間後", "今日21時", "明日9時", "明日21時", "3日後", "1週間後")
KEYCAPS = [f"{number}\N{VARIATION SELECTOR-16}\N{COMBINING ENCLOSING KEYCAP}" for number in range(1, 10)] + ["🔟"]
ARCHIVED = 50083
ENDED = "このアンケートは終了しています。"
STOPPED = {"cu:on_msg", "cu:cmd"}
NOT_SAVED = (
    "記録の停止を請求しているか、利用を制限されているため、投票できません。\n"
    "前に入れた票は、その答えを押すと取り消せます。")
BAD_CLOSING = f"締め切りは、日本時間で{when.EXAMPLES}のように、1年以内の先の日時を入力してください。"


class PollError(Exception):
    """アンケートを作れない理由。利用者に見せる文章を持つ"""


class Answer(NamedTuple):
    mark: str | None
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
    return [Answer(ui.find_emoji(bot, mark), text) for mark, text in zip(marks, texts, strict=True)]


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


def read_closing(text):
    """締め切りの時刻。書いていなければNone"""
    if not text or not text.strip():
        return None
    moment = when.read(text)
    if moment is None or not 0 < moment.timestamp() - time.time() < MAX_DAYS * 86400:
        raise PollError(BAD_CLOSING)
    return int(moment.timestamp())


@dataclass
class Question:
    """votesは、投票した人のIDから、選んだ答えの番号のリストを引く辞書"""

    title: str
    answers: list
    multiple: bool = False
    closes_at: int | None = None
    votes: dict = field(default_factory=dict)
    author_id: int = 0
    channel_id: int | None = None

    @classmethod
    def from_row(cls, row):
        votes = {
            voter: chosen if isinstance(chosen, list) else [chosen]
            for voter, chosen in json.loads(row["votes"]).items()}
        return cls(
            row["title"], [Answer(*answer) for answer in json.loads(row["answers"])], bool(row["multiple"]),
            row["closes_at"], votes, row["author_id"], row["channel_id"])

    @property
    def is_over(self):
        return self.closes_at is not None and self.closes_at <= time.time()

    def saved_votes(self):
        """1つだけ選ぶアンケートは、番号のまま残す"""
        return json.dumps(self.votes if self.multiple else {voter: chosen[0] for voter, chosen in self.votes.items()})

    def toggle(self, voter, number):
        """票を入れるか取り消す。取り消したらTrue"""
        chosen = self.votes.get(voter, [])
        is_cancelled = number in chosen
        if is_cancelled:
            chosen = [other for other in chosen if other != number]
        else:
            chosen = sorted([*chosen, number]) if self.multiple else [number]
        self.votes[voter] = chosen
        if not chosen:
            del self.votes[voter]
        return is_cancelled

    def text(self):
        counts = [0] * len(self.answers)
        for chosen in self.votes.values():
            for number in chosen:
                counts[number] += 1
        lines = [f"### 📊 {self.title}"]
        for answer, count in zip(self.answers, counts, strict=True):
            share = count / len(self.votes) if self.votes else 0
            filled = round(share * BAR_LENGTH)
            lines += [
                f"{answer.mark} {answer.text}",
                f"{'▰' * filled}{'▱' * (BAR_LENGTH - filled)} **{count}票**({share:.0%})"]
        return "\n".join(lines)

    def footer(self, closed):
        count = f"{len(self.votes)}人が投票" if self.multiple else f"合計{len(self.votes)}票"
        if closed:
            return f"-# {count}・締め切りました"
        parts = [count, *(["いくつでも選べます"] if self.multiple else []), "もう一度押すと取り消せます"]
        if self.closes_at:
            parts.append(f"<t:{self.closes_at}:f>に締め切り")
        return f"-# {'・'.join(parts)}"

    def view(self, color, *, closed=False):
        parts = [discord.ui.TextDisplay(self.text()), discord.ui.TextDisplay(self.footer(closed))]
        if not closed:
            buttons = [AnswerButton(number, answer) for number, answer in enumerate(self.answers)]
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
    async def callback(self, interaction: Any):
        await interaction.client.get_cog("Poll").vote(interaction, self.number)


class CloseButton(discord.ui.DynamicItem[discord.ui.Button], template="poll:close"):
    def __init__(self):
        super().__init__(discord.ui.Button(
            custom_id="poll:close", label="締め切る", style=discord.ButtonStyle.danger))

    @classmethod
    async def from_custom_id(cls, _interaction, _item, _match):
        return cls()

    @ui.reports_errors
    async def callback(self, interaction: Any):
        await interaction.client.get_cog("Poll").close(interaction)


class Poll(commands.Cog):
    """票は、締め切るまでpollsの表に持つ。1つの行にまとめ、票を入れる間は行を押さえる"""

    def __init__(self, bot):
        self.bot = bot
        self._later = {}
        self.timer = Timer(bot, self.close_due, "アンケートの締め切り")

    async def cog_load(self):
        self.bot.add_dynamic_items(AnswerButton, CloseButton)
        self.timer.start()

    async def cog_unload(self):
        self.timer.stop()
        self.bot.remove_dynamic_items(AnswerButton, CloseButton)

    @slash.command(name="poll", description="ボタンで答えるアンケートを作ります。")
    @app_commands.describe(
        title="アンケートのタイトル",
        choices="答えの絵文字とテキストを、空白で区切って交互に並べる(例:👍 はい 👎 いいえ)。1行に1つずつでもよい",
        multiple="いくつでも選べるようにするか", closes="自動で締め切る日時(例:明日9時、30分後)")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @slash.guild_only()
    async def q(
            self, ctx, title: str | None = None, *, choices: str | None = None, multiple: bool | None = False,
            closes: str | None = None):
        if choices is None:
            answers = None
        elif "\n" in choices.strip():
            answers = answers_from_lines(self.bot, choices)
        else:
            answers = answers_from_pairs(self.bot, choices)
        lines = choices
        if answers and choices and "\n" not in choices.strip() and all(answer.mark for answer in answers):
            lines = "\n".join(f"{answer.mark} {answer.text}" for answer in answers)

        async def open_form(interaction):
            await self._open_form(interaction, title, lines, multiple, closes)
        if title is None or choices is None:
            await open_form(ctx.interaction)
            return
        ctx.interaction.extras["reopen"] = open_form
        if answers is None:
            await ctx.fail("答えの書き方が正しくありません。`👍 はい 👎 いいえ`のように絵文字と答えを交互に並べるか、1行に1つずつ入力してください。")
            return
        if not all(answer.mark for answer in answers):
            await ctx.fail("使えない絵文字があります。標準の絵文字か、思惟奈ちゃんのいるサーバーの絵文字を使ってください。")
            return
        try:
            await self.start(ctx, Question(title, answers, bool(multiple), read_closing(closes)))
        except PollError as error:
            await ctx.fail(str(error))

    @q.autocomplete("closes")
    async def _complete_closing(self, _interaction, current):
        """よく使う日時と、書いた日時を読み取った結果を候補に出す"""
        moment = when.read(current)
        if moment is None:
            return ut.choices(CLOSINGS, current)
        name = f"{moment:%Y}/{moment.month}/{moment.day}({when.WEEKDAYS[moment.weekday()]}) {moment:%H:%M}"
        return [app_commands.Choice(name=name, value=current)]

    async def _open_form(self, interaction, title=None, lines=None, multiple: bool | None = False, closes=None):
        await interaction.response.send_modal(ui.Form(
            "アンケートを作る", self._submit,
            title=ui.text_input("タイトル", max_length=TITLE_LIMIT, default=title and title[:TITLE_LIMIT]),
            lines=ui.text_input(
                "答え", description="1行に1つ入力します。先頭に絵文字と空白を付けると、その絵文字になります", is_long=True,
                max_length=3000, default=lines and lines[:3000]),
            multiple=ui.pick_input("いくつでも選べるようにする", discord.ui.Checkbox, default=bool(multiple)),
            closes=ui.text_input(
                "自動で締め切る日時", description="例:明日9時、金曜 22:00、30分後。空なら、作った人が締め切るまで続きます",
                required=False, max_length=30, default=closes and closes[:30])))

    async def _submit(self, interaction, title, lines, multiple, closes):
        try:
            await self.start(slash.Context(interaction), Question(
                title, answers_from_lines(self.bot, lines), multiple, read_closing(closes)))
        except PollError as error:
            await ui.ask_again(
                interaction, str(error), lambda pressed: self._open_form(pressed, title, lines, multiple, closes))

    async def start(self, ctx, question):
        if not question.answers:
            raise PollError("答えを1つ以上入力してください。")
        if len(question.answers) > MAX_ANSWERS:
            raise PollError(f"答えは{MAX_ANSWERS}個までです。")
        if len(question.title) > TITLE_LIMIT or len(question.text()) > POLL_LIMIT:
            raise PollError("タイトルか答えが長すぎます。短くしてください。")
        view = question.view(self.bot.ec)
        if view.is_cut:
            raise PollError("タイトルか答えが長すぎます。短くしてください。")
        message = await ctx.send(view=view)
        try:
            await self.bot.cursor.execute(
                "INSERT INTO polls (message_id, author_id, title, answers, votes, channel_id, multiple, closes_at)"
                " VALUES (%s, %s, %s, %s, '{}', %s, %s, %s)",
                (message.id, ctx.author.id, question.title, json.dumps(question.answers), ctx.channel.id,
                 question.multiple, question.closes_at))
        except Exception:
            await message.delete(delay=0)
            raise
        if question.closes_at:
            self.timer.wake()

    @staticmethod
    async def _lock(cursor, message_id):
        """アンケートの行を押さえて読む。締め切った後ならNone"""
        await cursor.execute("SELECT * FROM polls WHERE message_id = %s FOR UPDATE", (message_id,))
        row = await cursor.fetchone()
        return row and Question.from_row(row)

    async def vote(self, interaction, number):
        """同じ答えをもう一度押すと取り消す。1つだけ選ぶアンケートでは、別の答えを押すと移る。記録を止めた人は、取り消しだけできる"""
        is_cancelled, voter = False, str(interaction.user.id)
        is_stopped = not STOPPED.isdisjoint(self.bot.features_of(interaction.user.id))
        async with self.bot.cursor.transaction() as cursor:
            question = await self._lock(cursor, interaction.message.id)
            if question is not None and question.is_over:
                question = None
            is_refused = question is not None and is_stopped and number not in question.votes.get(voter, [])
            if question is not None and not is_refused:
                is_cancelled = question.toggle(voter, number)
                await cursor.execute(
                    "UPDATE polls SET votes = %s WHERE message_id = %s",
                    (question.saved_votes(), interaction.message.id))
        if question is None:
            await ui.tell(interaction, ENDED)
            return
        if is_refused:
            await ui.tell(interaction, NOT_SAVED)
            return
        await interaction.response.edit_message(view=question.view(self.bot.ec))
        text = ut.cut(question.answers[number].text, 1000)
        await ui.tell(
            interaction, f"「{text}」への投票を取り消しました。" if is_cancelled else f"「{text}」に投票しました。",
            color=ui.COLOR)

    async def close(self, interaction):
        """作った人に確かめてから締め切る"""
        message_id = interaction.message.id
        row = await self.bot.cursor.fetchone("SELECT author_id FROM polls WHERE message_id = %s", (message_id,))
        if row is None:
            await ui.tell(interaction, ENDED)
            return
        if row["author_id"] != interaction.user.id:
            await ui.tell(interaction, "アンケートを作った人だけが締め切れます。")
            return
        await interaction.response.defer()
        accepted, asked = await ui.ask(
            interaction.followup.send, interaction.user, "アンケートを締め切りますか？締め切ると、元に戻せません。", "締め切る", "キャンセル",
            ephemeral=True, wait=True)
        if not accepted:
            await asked.edit(view=ui.note("締め切りませんでした。"))
            return
        async with self.bot.cursor.transaction() as cursor:
            question = await self._lock(cursor, message_id)
            if question:
                await cursor.execute("DELETE FROM polls WHERE message_id = %s", (message_id,))
        if question:
            await interaction.edit_original_response(view=question.view(self.bot.ec, closed=True))
        await asked.edit(view=ui.note("締め切りました。" if question else ENDED))

    async def close_due(self):
        """時刻になったアンケートを締め切り、次に確認するまでの秒数を返す"""
        now = time.time()
        due = await self.bot.cursor.fetchall("SELECT * FROM polls WHERE closes_at <= %s ORDER BY closes_at", (now,))
        waiting = {row["message_id"] for row in due}
        self._later = {message_id: moment for message_id, moment in self._later.items() if message_id in waiting}
        for row in due:
            if self._later.get(row["message_id"], 0) <= now:
                await self._close_late(row)
        row = await self.bot.cursor.fetchone("SELECT MIN(closes_at) AS next FROM polls WHERE closes_at > %s", (now,))
        times = [*self._later.values(), *([row["next"]] if row["next"] is not None else [])]
        return min((max(0, moment - time.time()) for moment in times), default=MAX_WAIT)

    async def close_now(self, message_id):
        """作った人の代わりに締め切り、結果を出す。もう締め切られていればFalse"""
        async with self.bot.cursor.transaction() as cursor:
            await cursor.execute("SELECT * FROM polls WHERE message_id = %s FOR UPDATE", (message_id,))
            row = await cursor.fetchone()
            if row is None:
                return False
            await cursor.execute("DELETE FROM polls WHERE message_id = %s", (message_id,))
        try:
            await self._show_closed(row)
        except (discord.HTTPException, aiohttp.ClientError, OSError) as error:
            self.bot.logger.warning("アンケート%sの投稿を締め切れなかった: %s", message_id, error)
        return True

    async def _show_closed(self, row):
        message = self.bot.get_partial_messageable(row["channel_id"]).get_partial_message(row["message_id"])
        view = Question.from_row(row).view(self.bot.ec, closed=True)
        try:
            await message.edit(view=view)
        except discord.HTTPException as error:
            if error.code != ARCHIVED:
                raise
            thread = await self.bot.find_channel(row["channel_id"])
            await thread.edit(archived=False)
            await message.edit(view=view)

    async def _close_late(self, row):
        """時刻を過ぎた後の票は受け付けないので、読んだときの票が最後の結果になる"""
        message_id = row["message_id"]
        try:
            await self._show_closed(row)
        except (discord.HTTPException, aiohttp.ClientError, OSError) as error:
            if getattr(error, "status", 500) in (429, *range(500, 600)) and message_id not in self._later:
                self._later[message_id] = time.time() + RETRY_SECONDS
                return
            self.bot.logger.warning("アンケート%sの投稿を締め切れなかった: %s", message_id, error)
        self._later.pop(message_id, None)
        await self.bot.cursor.execute("DELETE FROM polls WHERE message_id = %s", (message_id,))


async def setup(bot):
    await bot.add_cog(Poll(bot))

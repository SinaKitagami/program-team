import asyncio
import datetime
import re
import time

import aiohttp
import discord
from discord.ext import commands

import m10s_util as ut
from core import ids, slash, ui
from core.card import Card, plain

DATE_FORMAT = "%Y/%m/%d %H:%M"
MAX_WAIT = 300
RETRY_SECONDS = 30
MAX_RETRIES = 3
MAX_REMINDERS = 100
PAGE_SIZE = 10
LINE_LIMIT = 100
TEXT_LIMIT = 3800
BAD_DATE = "日時は、日本時間で`2020/12/1 22:00`の形で書いてください。もう一度「作る」を押すと、書いた内容から直せます。"
PAST_DATE = "過去の日時です。もう一度「作る」を押すと、書いた内容から直せます。"
CANNOT_MENTION = "あなたがメンションできない役職は指定できません。"


def parse_date(text):
    try:
        return datetime.datetime.strptime(text.strip(), DATE_FORMAT).replace(tzinfo=ut.JST)
    except ValueError:
        return None


def is_temporary(error):
    """時間をおけば送れるかもしれない失敗か"""
    if isinstance(error, discord.HTTPException):
        return error.status == 429 or error.status >= 500
    return isinstance(error, (aiohttp.ClientError, OSError, asyncio.TimeoutError))


def unmentionable(ctx, text, role):
    """使った人が自分ではメンションできない役職が含まれるか"""
    if ctx.guild is None or ctx.channel.permissions_for(ctx.author).mention_everyone:
        return False
    if ctx.guild.id == ids.EVERYONE_GUILD and re.search("@(everyone|here)", text):
        return True
    roles = [ctx.guild.get_role(int(role_id)) for role_id in re.findall(r"<@&(\d+)>", text)]
    return any(not target.mentionable for target in (*roles, role) if target is not None)


class ReminderScreen(ui.PagedScreen, ui.DeletingScreen):
    """このチャンネルのリマインダーと、自分が作ったリマインダーの一覧"""

    def __init__(self, cog, ctx):
        super().__init__(ctx.author)
        self.cog = cog
        self.ctx = ctx
        self.chosen = None
        self.draft = {}

    async def interaction_check(self, interaction):
        """権限は、操作した時点のもので確かめる"""
        if not await super().interaction_check(interaction):
            return False
        self.ctx.author = interaction.user
        return True

    async def draw(self):
        reminders = await self.cog.find_visible(self.ctx)
        self.set_pages(-(-len(reminders) // PAGE_SIZE))
        shown = reminders[self.page * PAGE_SIZE:(self.page + 1) * PAGE_SIZE]
        chosen = next((reminder for reminder in shown if reminder["id"] == self.chosen), None)
        card = Card(f"⏰ リマインダー({len(reminders)}件)", self.ctx.bot.ec)
        card.description = "\n".join(map(self._line, shown)) or "予定しているリマインダーはありません。"
        if shown:
            card.rows.append(ui.row(ui.select(self._choose, "選ぶと、内容の確認と削除ができます", options=[
                discord.SelectOption(
                    label=ut.cut(reminder["stext"], 100) or "(文面なし)", value=str(reminder["id"]),
                    description=datetime.datetime.fromtimestamp(reminder["time"], ut.JST).strftime(DATE_FORMAT),
                    default=reminder is chosen)
                for reminder in shown])))
        if chosen:
            card.add_fold("選んだリマインダーの文面", ut.cut(chosen["stext"], 1000))
        if chosen and self.is_deleting:
            card.rows.append(self.delete_buttons("このリマインダーを消す"))
            return card.container()
        buttons = [ui.button("作る", self._write, ui.Style.primary)]
        if chosen:
            buttons.append(ui.button("消す", self._ask_delete, ui.Style.danger))
        card.rows.append(ui.row(*buttons, *self.turn_buttons()))
        return card.container()

    @staticmethod
    def _line(reminder):
        role = f"・<@&{reminder['mention_role']}>" if reminder["mention_role"] else ""
        when = int(reminder["time"])
        return (f"**<t:{when}:f>**(<t:{when}:R>)<#{reminder['chid']}>{role}\n"
                f"-# {ut.cut(plain(reminder['stext'].replace(chr(10), ' ')), LINE_LIMIT)}")

    async def _choose(self, interaction, values):
        self.chosen = int(values[0])
        self.is_deleting = False
        await self.refresh(interaction)

    async def _write(self, interaction):
        if not await self.allow(interaction, "set"):
            return
        await interaction.response.send_modal(self.form(
            "リマインダーを作る", self._add,
            date=ui.text_input(
                "日時", description="日本時間で、2020/12/1 22:00の形式", placeholder="2020/12/1 22:00", max_length=30,
                default=self.draft.get("date")),
            text=ui.text_input("文面", is_long=True, max_length=TEXT_LIMIT, default=self.draft.get("text")),
            roles=ui.pick_input("メンションする役職", discord.ui.RoleSelect, required=False)))

    async def _add(self, interaction, date, text, roles):
        self.draft = {"date": date, "text": text}
        role = roles[0] if roles else None
        when = parse_date(date)
        if when is None:
            notice = BAD_DATE
        elif when.timestamp() <= time.time():
            notice = PAST_DATE
        elif unmentionable(self.ctx, text, role):
            notice = CANNOT_MENTION
        elif not ui.fits(text):
            notice = f"文面が{ui.TOO_LONG}"
        else:
            await interaction.response.defer()
            notice = await self.cog.add(text, role, self.ctx.channel.id, self.ctx.author.id, when)
            self.draft = {}
        await self.refresh(interaction, notice)

    async def allow_delete(self, interaction):
        return await self.allow(interaction, "delete")

    async def _delete(self, interaction):
        if not await self.allow_delete(interaction):
            return
        notice = await self.cog.delete(self.ctx, self.chosen)
        self.chosen, self.is_deleting = None, False
        await self.refresh(interaction, notice)


class Reminder(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._changed = asyncio.Event()
        self._retries = {}
        self._sent = set()
        self._task = None

    async def cog_load(self):
        self._task = asyncio.create_task(self._watch())

    async def cog_unload(self):
        self._task.cancel()

    @slash.command(description="リマインダーを確認したり、作ったりします。")
    async def reminder(self, ctx):
        await ReminderScreen(self, ctx).open(ctx, ephemeral=True)

    async def add(self, text, role, channel_id, author_id, when):
        row = await self.bot.cursor.fetchone("SELECT COUNT(*) AS count FROM remaind WHERE author_id = %s", (author_id,))
        if row["count"] >= MAX_REMINDERS:
            return f"登録できるリマインダーは、1人{MAX_REMINDERS}件までです。"
        reminder_id = int(time.time())
        while not await self.bot.cursor.execute(
                "INSERT IGNORE INTO remaind (id, stext, mention_role, time, chid, author_id)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (reminder_id, text, role.id if role else None, when.timestamp(), channel_id, author_id)):
            reminder_id += 1
        self._changed.set()
        return f"<t:{int(when.timestamp())}:f>のリマインダーを登録しました。"

    async def find_visible(self, ctx):
        rows = await self.bot.cursor.fetchall(
            "SELECT * FROM remaind WHERE chid = %s OR author_id = %s ORDER BY time, id", (ctx.channel.id, ctx.author.id))
        return [row for row in rows if self._is_visible(ctx, row)]

    async def delete(self, ctx, reminder_id):
        reminder = await self._find(ctx, reminder_id)
        if reminder is None:
            return "そのリマインダーは、もうありません。"
        if not self._can_delete(ctx, reminder):
            return "削除できるのは、作った人と「メッセージの管理」の権限を持つ人だけです。"
        await self._remove(reminder_id)
        return "リマインダーを削除しました。"

    async def _find(self, ctx, reminder_id):
        reminder = await self.bot.cursor.fetchone("SELECT * FROM remaind WHERE id = %s", (reminder_id,))
        return reminder if reminder and self._is_visible(ctx, reminder) else None

    def _is_visible(self, ctx, reminder):
        """別のサーバーや、使った人に見えないチャンネルのリマインダーは、無いものとして扱う"""
        channel = self.bot.get_channel(reminder["chid"])
        if channel is None or ctx.guild is None:
            return reminder["chid"] == ctx.channel.id
        return getattr(channel, "guild", None) == ctx.guild and channel.permissions_for(ctx.author).view_channel

    def _can_delete(self, ctx, reminder):
        if ctx.guild is None or reminder["author_id"] == ctx.author.id:
            return True
        return self.bot.get_channel(reminder["chid"]).permissions_for(ctx.author).manage_messages

    async def _remove(self, reminder_id):
        await self.bot.cursor.execute("DELETE FROM remaind WHERE id = %s", (reminder_id,))
        self._retries.pop(reminder_id, None)
        self._sent.discard(reminder_id)

    async def _watch(self):
        """次の予定まで待って送る。予定が足されたときは待ち直す"""
        while True:
            self._changed.clear()
            try:
                wait = await self.send_due()
            except Exception:
                self.bot.logger.exception("リマインダーの確認に失敗した")
                wait = RETRY_SECONDS
            try:
                await asyncio.wait_for(self._changed.wait(), wait)
            except asyncio.TimeoutError:
                pass

    async def send_due(self):
        """時刻になったものを送り、次に確認するまでの秒数を返す"""
        now = time.time()
        for reminder in await self.bot.cursor.fetchall(
                "SELECT * FROM remaind WHERE time <= %s ORDER BY time", (now,)):
            _count, retry_at = self._retries.get(reminder["id"], (0, 0))
            if retry_at <= now:
                await self._send_and_remove(reminder)
        row = await self.bot.cursor.fetchone("SELECT MIN(time) AS next FROM remaind WHERE time > %s", (now,))
        times = [retry_at for _count, retry_at in self._retries.values()]
        if row["next"] is not None:
            times.append(row["next"])
        return max(0, min([MAX_WAIT, *(when - time.time() for when in times)]))

    async def _send_and_remove(self, reminder):
        reminder_id = reminder["id"]
        if reminder_id not in self._sent:
            try:
                await self._send(reminder)
            except Exception as error:
                count, _retry_at = self._retries.get(reminder_id, (0, 0))
                if is_temporary(error) and count < MAX_RETRIES:
                    self._retries[reminder_id] = (count + 1, time.time() + RETRY_SECONDS)
                    return
                self.bot.logger.warning("リマインダー%sを送れなかったため消した: %s", reminder_id, error)
            self._sent.add(reminder_id)
        await self._remove(reminder_id)

    async def _send(self, reminder):
        channel = self.bot.get_channel(reminder["chid"])
        if channel is None:
            raise LookupError("チャンネルが見つからない")
        role = channel.guild.get_role(reminder["mention_role"])
        mentions = discord.AllowedMentions(everyone=channel.guild.id == ids.EVERYONE_GUILD, roles=True)
        text = f"### ⏰ リマインダー {role.mention if role else ''}\n{ut.cut(reminder['stext'], TEXT_LIMIT)}"
        await channel.send(view=ui.note(text), allowed_mentions=mentions)


async def setup(bot):
    await bot.add_cog(Reminder(bot))

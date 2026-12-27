import asyncio
import contextlib
import datetime
import math
import re
import time

import aiohttp
import discord
from discord.ext import commands

from core import ids, slash, ui, when
from core import util as ut
from core.card import Card, plain
from core.errors import REQUEST_ERRORS, explain
from core.timer import MAX_WAIT, RETRY_SECONDS, Timer

DATE_FORMAT = "%Y/%m/%d %H:%M"
DAY = 86400
REPEATS = {"daily": ("毎日", DAY), "weekly": ("毎週", 7 * DAY)}
MAX_RETRIES = 3
STOP_SECONDS = 5
MAX_REMINDERS = 100
PAGE_SIZE = 10
LINE_LIMIT = 100
TEXT_LIMIT = 3800
SOON = ("30分後", "1時間後", "3時間後")
CHOICE_DAYS = 22
MORNING = 9
BAD_DATE = f"日時は、日本時間で{when.EXAMPLES}のように入力してください。"
PAST_DATE = "過去の日時です。今より後の日時を入力してください。"
GONE = "そのリマインダーは、もうありません。"
CANNOT_MENTION = "あなたがメンションできない役職は指定できません。"


def is_temporary(error):
    """時間をおけば送れるかもしれない失敗か"""
    if isinstance(error, discord.HTTPException):
        return error.status == 429 or error.status >= 500
    return isinstance(error, (TimeoutError, aiohttp.ClientError, OSError))


def unmentionable(channel, member, text, role):
    """使った人が自分ではメンションできない役職が含まれるか"""
    guild = getattr(channel, "guild", None)
    if guild is None or channel.permissions_for(member).mention_everyone:
        return False
    if guild.id == ids.EVERYONE_GUILD and re.search(r"@(everyone|here)", text):
        return True
    roles = [guild.get_role(int(role_id)) for role_id in re.findall(r"<@&(\d+)>", text)]
    return any(not target.mentionable for target in (*roles, role) if target is not None)


def date_options():
    """すぐ後の時間と、今日からの日付。時刻は、今日なら次の正時、ほかは朝にしておく"""
    options = [discord.SelectOption(label=text, value=text) for text in SOON]
    now = datetime.datetime.now(ut.JST).replace(minute=0)
    first = 0 if now.hour < 23 else 1
    for days in range(first, first + CHOICE_DAYS):
        day = now + datetime.timedelta(days=days)
        moment = day.replace(hour=MORNING if days else now.hour + 1)
        name = ("今日 ", "明日 ")[days] if days < 2 else ""
        options.append(discord.SelectOption(
            label=f"{name}{day.month}/{day.day}({when.WEEKDAYS[day.weekday()]})", value=moment.strftime(DATE_FORMAT)))
    return options


class ReminderScreen(ui.PagedScreen, ui.DeletingScreen):
    """このチャンネルのリマインダーと、自分が作ったリマインダーの一覧"""

    def __init__(self, cog, ctx):
        super().__init__(ctx.author)
        self.cog = cog
        self.ctx = ctx
        self.chosen = None
        self.draft = {}
        self.editing = None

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
            card.rows.append(ui.row(ui.select(self._choose, "選ぶと、内容の確認や変更、削除ができます", options=[
                discord.SelectOption(
                    label=ut.cut(reminder["stext"].strip(), 100) or "(内容なし)", value=str(reminder["id"]),
                    description=datetime.datetime.fromtimestamp(reminder["time"], ut.JST).strftime(DATE_FORMAT),
                    default=reminder is chosen)
                for reminder in shown])))
        if chosen:
            card.add_fold("選んだリマインダーの内容", ut.cut(chosen["stext"], 1000))
        if chosen and self.is_deleting:
            card.rows.append(self.delete_buttons("このリマインダーを削除"))
            return card.container()
        if chosen:
            buttons = [ui.button("変更する", self._ask_change)] if chosen["author_id"] == self.owner.id else []
            card.rows.append(ui.row(*buttons, ui.button("削除する", self._ask_delete, ui.Style.danger)))
        if buttons := self.turn_buttons():
            card.rows.append(ui.row(*buttons))
        card.rows += [
            ui.row(ui.select(self._pick_date, "日付を選んで作る", options=date_options())),
            ui.row(ui.button("作る", self._write, ui.Style.primary))]
        return card.container()

    @staticmethod
    def _line(reminder):
        role = f"・<@&{reminder['mention_role']}>" if reminder["mention_role"] else ""
        repeat = f"・{REPEATS[reminder['repeats']][0]}" if reminder["repeats"] in REPEATS else ""
        moment = int(reminder["time"])
        return (f"**<t:{moment}:f>**(<t:{moment}:R>)<#{reminder['chid']}>{role}{repeat}\n"
                f"-# {ut.cut(plain(reminder['stext'].replace(chr(10), ' ')), LINE_LIMIT)}")

    async def _choose(self, interaction, values):
        self.chosen = int(values[0])
        self.is_deleting = False
        await self.refresh(interaction)

    async def _write(self, interaction):
        if self.editing is not None:
            self.editing, self.draft = None, {}
        await self._open_form(interaction)

    async def _pick_date(self, interaction, values):
        if self.editing is not None:
            self.editing, self.draft = None, {}
        self.draft["date"] = values[0]
        await self._open_form(interaction)

    async def _ask_change(self, interaction):
        reminder = await self.cog.find_own(self.ctx, self.chosen)
        if reminder is None:
            await self.refresh(interaction, GONE)
            return
        if self.editing != self.chosen:
            self.editing = self.chosen
            role = self.ctx.guild and self.ctx.guild.get_role(reminder["mention_role"] or 0)
            self.draft = {
                "date": datetime.datetime.fromtimestamp(reminder["time"], ut.JST).strftime(DATE_FORMAT),
                "text": reminder["stext"], "roles": [role] if role else [], "repeats": reminder["repeats"] or "none"}
        await self._open_form(interaction)

    async def _open_form(self, interaction):
        if not await self.allow(interaction, "set"):
            return
        repeats = self.draft.get("repeats", "none")
        await interaction.response.send_modal(self.form(
            "リマインダーを作る" if self.editing is None else "リマインダーを変更する", self._save,
            date=ui.text_input(
                "日時", description="日本時間で入力します。例:明日9時、金曜 22:00、30分後", placeholder="2026/12/31 22:00",
                max_length=30, default=self.draft.get("date")),
            text=ui.text_input("内容", is_long=True, max_length=TEXT_LIMIT, default=self.draft.get("text")),
            repeats=ui.pick_input("繰り返し", discord.ui.RadioGroup, options=[
                discord.RadioGroupOption(label=label, value=value, default=value == repeats)
                for value, label in (("none", "なし"), *((value, found[0]) for value, found in REPEATS.items()))]),
            roles=ui.pick_input(
                "メンションする役職", discord.ui.RoleSelect, required=False, default_values=self.draft.get("roles", []))))

    async def _save(self, interaction, date, text, repeats, roles):
        self.draft = {"date": date, "text": text, "repeats": repeats, "roles": roles}
        role = roles[0] if roles else None
        moment = when.read(date)
        if moment is None:
            notice = BAD_DATE
        elif moment.timestamp() <= time.time():
            notice = PAST_DATE
        elif unmentionable(self.ctx.channel, self.ctx.author, text, role):
            notice = CANNOT_MENTION
        elif not ui.fits(text):
            notice = f"内容が{ui.TOO_LONG}"
        elif self.editing is None and await self.cog.is_full(self.ctx.author.id):
            notice = f"登録できるリマインダーは、1人{MAX_REMINDERS}件までです。使わないものを削除してから、もう一度送ってください。"
        else:
            notice = None
        if notice:
            await ui.ask_again(interaction, notice, self._open_form)
            return
        await interaction.response.defer()
        repeats = repeats if repeats in REPEATS else None
        if self.editing is None:
            notice = await self.cog.add(text, role, self.ctx.channel.id, self.ctx.author.id, moment, repeats)
        else:
            notice = await self.cog.change(self.ctx, self.editing, text, role, moment, repeats)
            if notice in (GONE, CANNOT_MENTION):
                self.editing = None if notice == GONE else self.editing
                await ui.ask_again(interaction, notice, self._open_form)
                return
        self.draft, self.editing = {}, None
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
        self._retries = {}
        self._sent = set()
        self._sending = None
        self.timer = Timer(bot, self.send_due, "リマインダー")

    async def cog_load(self):
        self.timer.start()

    async def cog_unload(self):
        """送っている途中なら、記録を片付けるまで待つ。起動した後に、同じものを送らないため"""
        self.timer.stop()
        if self._sending:
            await asyncio.wait({self._sending}, timeout=STOP_SECONDS)

    @slash.command(description="リマインダーを確認したり、作ったりします。")
    async def reminder(self, ctx):
        await ReminderScreen(self, ctx).open(ctx, ephemeral=True)

    async def is_full(self, author_id):
        row = await self.bot.cursor.fetchone("SELECT COUNT(*) AS count FROM remaind WHERE author_id = %s", (author_id,))
        return row["count"] >= MAX_REMINDERS

    async def add(self, text, role, channel_id, author_id, moment, repeats=None):
        reminder_id = int(time.time())
        while not await self.bot.cursor.execute(
                "INSERT IGNORE INTO remaind (id, stext, mention_role, time, chid, author_id, repeats)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (reminder_id, text, role.id if role else None, moment.timestamp(), channel_id, author_id, repeats)):
            reminder_id += 1
        self.timer.wake()
        return f"<t:{int(moment.timestamp())}:f>のリマインダーを登録しました。"

    async def find_own(self, ctx, reminder_id):
        """使った人が作ったものだけ。ほかの人のものは、消せても書き換えられない"""
        reminder = await self._find(ctx, reminder_id)
        return reminder if reminder and reminder["author_id"] == ctx.author.id else None

    async def change(self, ctx, reminder_id, text, role, moment, repeats):
        reminder = await self.find_own(ctx, reminder_id)
        channel = reminder and self.bot.get_channel(reminder["chid"])
        if reminder is None:
            return GONE
        if channel and unmentionable(channel, ctx.author, text, role):
            return CANNOT_MENTION
        if not await self.bot.cursor.execute(
                "UPDATE remaind SET stext = %s, mention_role = %s, time = %s, repeats = %s WHERE id = %s AND time = %s",
                (text, role.id if role else None, moment.timestamp(), repeats, reminder_id, reminder["time"])):
            return GONE
        self.timer.wake()
        return f"<t:{int(moment.timestamp())}:f>のリマインダーに変更しました。"

    async def find_visible(self, ctx):
        rows = await self.bot.cursor.fetchall(
            "SELECT * FROM remaind WHERE chid = %s OR author_id = %s ORDER BY time, id",
            (ctx.channel.id, ctx.author.id))
        return [row for row in rows if self._is_visible(ctx, row)]

    async def delete(self, ctx, reminder_id):
        reminder = await self._find(ctx, reminder_id)
        if reminder is None:
            return GONE
        if not self._can_delete(ctx, reminder):
            return "削除できるのは、作った人と「メッセージの管理」の権限を持つ人だけです。"
        await self._remove(reminder_id, reminder["time"])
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

    async def _remove(self, reminder_id, moment):
        """日時も確かめ、その間に変更されたものは残す"""
        await self.bot.cursor.execute("DELETE FROM remaind WHERE id = %s AND time = %s", (reminder_id, moment))

    async def send_due(self):
        """時刻になったものを送り、次に確認するまでの秒数を返す"""
        now = time.time()
        due = await self.bot.cursor.fetchall("SELECT * FROM remaind WHERE time <= %s ORDER BY time", (now,))
        waiting = {(reminder["id"], reminder["time"]) for reminder in due}
        self._retries = {key: retry for key, retry in self._retries.items() if key in waiting}
        self._sent &= waiting
        for reminder in due:
            _count, retry_at = self._retries.get((reminder["id"], reminder["time"]), (0, 0))
            if retry_at <= now:
                self._sending = asyncio.create_task(self._send_and_finish(reminder))
                await asyncio.shield(self._sending)
        row = await self.bot.cursor.fetchone("SELECT MIN(time) AS next FROM remaind WHERE time > %s", (now,))
        times = [retry_at for _count, retry_at in self._retries.values()]
        if row["next"] is not None:
            times.append(row["next"])
        return min((max(0, moment - time.time()) for moment in times), default=MAX_WAIT)

    async def _send_and_finish(self, reminder):
        """送った後は、くり返すものは次の日時にし、ほかは消す。キーに日時も入れるので、変更した後は別の予定になる"""
        key = reminder["id"], reminder["time"]
        is_repeated = reminder["repeats"] in REPEATS
        if key not in self._sent:
            try:
                await self._send(reminder)
            except Exception as error:
                count, _retry_at = self._retries.get(key, (0, 0))
                if is_temporary(error) and count < MAX_RETRIES:
                    self._retries[key] = (count + 1, time.time() + RETRY_SECONDS)
                    return
                is_repeated = is_repeated and is_temporary(error)
                self.bot.logger.warning("リマインダー%sを送れなかった: %s", reminder["id"], error)
                await self._tell_author(reminder, error, is_repeated)
            self._sent.add(key)
        self._retries.pop(key, None)
        if is_repeated:
            await self._postpone(reminder)
        else:
            await self._remove(*key)
        self._sent.discard(key)

    async def _tell_author(self, reminder, error, is_repeated):
        """送れなかった理由と文面を、作った人にDMで知らせる"""
        failure = explain(error)
        card = Card("⏰ リマインダーを送れませんでした", self.bot.ec)
        card.add_field("送信先", f"<#{reminder['chid']}>")
        card.add_field("理由", failure.text if failure else "投稿できない内容か、送信先でした。")
        card.add_field("この後", "次の回は予定どおり送ります。" if is_repeated else "このリマインダーは削除しました。")
        card.add_fold("内容", ut.cut(reminder["stext"], 1000))
        with contextlib.suppress(*REQUEST_ERRORS):
            author = reminder["author_id"] and await self.bot.find_user(reminder["author_id"])
            if author:
                await card.send(author)

    async def _postpone(self, reminder):
        """止まっている間に過ぎた回は飛ばす"""
        _label, step = REPEATS[reminder["repeats"]]
        moment = reminder["time"] + (math.floor((time.time() - reminder["time"]) / step) + 1) * step
        await self.bot.cursor.execute(
            "UPDATE remaind SET time = %s WHERE id = %s AND time = %s", (moment, reminder["id"], reminder["time"]))

    async def _send(self, reminder):
        channel = await self.bot.find_channel(reminder["chid"])
        guild = getattr(channel, "guild", None)
        role = guild and guild.get_role(reminder["mention_role"])
        can_mention = True
        if guild and reminder["repeats"] in REPEATS:
            author = guild.get_member(reminder["author_id"]) or await guild.fetch_member(reminder["author_id"])
            can_mention = not unmentionable(channel, author, reminder["stext"], role)
        mentions = discord.AllowedMentions(
            everyone=can_mention and guild is not None and guild.id == ids.EVERYONE_GUILD, roles=can_mention)
        text = f"### ⏰ リマインダー {role.mention if role else ''}\n{ut.cut(reminder['stext'], TEXT_LIMIT)}"
        await channel.send(view=ui.note(text), allowed_mentions=mentions)


async def setup(bot):
    await bot.add_cog(Reminder(bot))

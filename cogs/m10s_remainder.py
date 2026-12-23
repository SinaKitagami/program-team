import asyncio
import datetime
import functools
import re
import time
from typing import Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core.ui import InputModal, ask_again, send_pages

DATE_FORMAT = "%Y/%m/%d %H:%M"
ANSWER_SECONDS = 300
MAX_WAIT = 300
RETRY_SECONDS = 30
MAX_RETRIES = 3
EVERYONE_GUILD_ID = 574170788165582849
BAD_DATE = "> リマインダー\n　日時の指定が誤っています。もう一度やり直してください。"


def parse_date(text):
    try:
        return datetime.datetime.strptime(text.strip(), DATE_FORMAT)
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
    if ctx.guild.id == EVERYONE_GUILD_ID and re.search("@(everyone|here)", text):
        return True
    roles = [ctx.guild.get_role(int(role_id)) for role_id in re.findall(r"<@&(\d+)>", text)]
    return any(not target.mentionable for target in (*roles, role) if target is not None)


class DateModal(InputModal, title="リマインダーの日時"):
    def __init__(self, save, *, date=None):
        super().__init__()
        self.save = save
        self.date = discord.ui.TextInput(default=date, placeholder="2020/12/1 22:00", max_length=30)
        self.add_item(discord.ui.Label(text="日時", description="2020/12/1 22:00の形式", component=self.date))

    async def on_submit(self, interaction):
        when = parse_date(self.date.value)
        if when is None:
            await ask_again(interaction, BAD_DATE, functools.partial(DateModal, self.save, date=self.date.value))
            return
        await interaction.response.send_message(await self.save(when))


class m10s_remainder(commands.Cog):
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

    @commands.hybrid_group(description="リマインダー機能")
    @ut.runnable_check()
    async def remainder(self, ctx):
        pass

    @remainder.command(description="リマインダーを作成します。")
    @app_commands.describe(send_text="リマインダーの文面", mention_at="メンションする役職")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def set(self, ctx, send_text: str, mention_at: Optional[discord.Role]):
        if unmentionable(ctx, send_text, mention_at):
            await ctx.send("> リマインダー\n　あなたがメンションできない役職は指定できません。")
            return
        save = functools.partial(self._add, send_text, mention_at, ctx.channel.id)
        if ctx.interaction:
            await ctx.interaction.response.send_modal(DateModal(save))
            return
        await ctx.send("> リマインダー\n　日時を`2020/12/1 22:00`の形式で入力してください。")
        try:
            answer = await self.bot.wait_for(
                "message", check=lambda m: m.author == ctx.author and m.channel == ctx.channel, timeout=ANSWER_SECONDS)
        except asyncio.TimeoutError:
            await ctx.send("> リマインダー\n　時間内に返事がなかったため、中止しました。")
            return
        when = parse_date(answer.content)
        await ctx.send(BAD_DATE if when is None else await self._add(send_text, mention_at, ctx.channel.id, when))

    async def _add(self, text, role, channel_id, when):
        reminder_id = int(time.time())
        while not await self.bot.cursor.execute(
                "INSERT IGNORE INTO remaind (id, stext, mention_role, time, chid) VALUES (%s, %s, %s, %s, %s)",
                (reminder_id, text, role.id if role else None, when.timestamp(), channel_id)):
            reminder_id += 1
        self._changed.set()
        return f"> リマインダー\n　{when.strftime(DATE_FORMAT)}にリマインダーの登録をしました。(リマインダーID:`{reminder_id}`)"

    def _embed(self, reminder):
        embed = discord.Embed(title="リマインド情報", color=self.bot.ec)
        embed.add_field(name="メンションする役職のID", value=f"{reminder['mention_role'] or '(役職なし)'}")
        embed.add_field(name="time", value=datetime.datetime.fromtimestamp(reminder["time"]).strftime(DATE_FORMAT))
        embed.add_field(name="テキスト", value=ut.cut(reminder["stext"], 1024))
        embed.add_field(name="送信先チャンネル", value=f"<#{reminder['chid']}>")
        return embed

    @remainder.command(description="リマインダーの確認をします。")
    @app_commands.describe(rid="リマインダーのID")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def check(self, ctx, rid: Optional[int]):
        if rid:
            reminder = await self._find(ctx, rid)
            if reminder is None:
                await ctx.send("> リマインダー\n　該当IDのリマインドは見つかりませんでした。")
            else:
                await ctx.send("> リマインダー\n　該当IDのリマインドが見つかりました！", embed=self._embed(reminder))
            return
        reminders = await self.bot.cursor.fetchall(
            "SELECT * FROM remaind WHERE chid = %s ORDER BY id", (ctx.channel.id,))
        if not reminders:
            await ctx.reply("> リマインダー\n　このチャンネルには、まだ実行時間前のリマインダーはありません。")
            return

        def render(page):
            embed = self._embed(reminders[page])
            embed.add_field(name="リマインダーID", value=reminders[page]["id"])
            embed.set_footer(text=f"page:{page + 1}/{len(reminders)}")
            return embed
        await send_pages(ctx, len(reminders), render)

    @remainder.command(description="リマインダーを削除します。")
    @app_commands.describe(rid="リマインダーのID")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def delete(self, ctx, rid: int):
        if await self._find(ctx, rid):
            await self._remove(rid)
        await ctx.send("> リマインダー\n　該当IDを持ったリマインドがある場合、それを削除しました。")

    async def _find(self, ctx, reminder_id):
        """別のサーバーや、使った人に見えないチャンネルのリマインダーは、無いものとして扱う"""
        reminder = await self.bot.cursor.fetchone("SELECT * FROM remaind WHERE id = %s", (reminder_id,))
        if reminder is None:
            return None
        channel = self.bot.get_channel(reminder["chid"])
        if channel is None or ctx.guild is None:
            return reminder if reminder["chid"] == ctx.channel.id else None
        if getattr(channel, "guild", None) != ctx.guild or not channel.permissions_for(ctx.author).view_channel:
            return None
        return reminder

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
        options = {}
        if channel.guild.id == EVERYONE_GUILD_ID:
            options["allowed_mentions"] = discord.AllowedMentions.all()
        await channel.send(f"> リマインド {role.mention if role else ''}\n　{reminder['stext']}", **options)


async def setup(bot):
    await bot.add_cog(m10s_remainder(bot))

import json
import platform
import random
from typing import Optional

import discord
import psutil
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import ui

EMOJI_LOG_CHANNEL = 993565802030698627
CONTENT_LIMIT = 2000
FIELD_LIMIT = 1024
MAX_RANDOM_COUNT = 100
GB = 1_000_000_000


class other(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(name="support_server", description="思惟奈ちゃんサポートサーバーのURLを表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def sinaguild(self, ctx):
        await ctx.send("サポートサーバー → https://discord.gg/VuutxFDens")

    @commands.hybrid_command(name="quote", aliases=["reply", "r", "返信", "引用"], description="このチャンネルのメッセージを引用して投稿します。")
    @app_commands.describe(message_id="引用するメッセージのID(このチャンネルにあるもの)")
    @app_commands.describe(text="一緒に投稿するテキスト")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def reply(self, ctx, message_id: str, *, text: str):
        try:
            message = await ctx.channel.fetch_message(int(message_id))
        except (ValueError, discord.NotFound):
            await ctx.send(
                "> 引用\n　このチャンネルに、そのIDのメッセージが見つかりません。", ephemeral=True)
            return
        emoji = self.bot.create_emoji_str("s_link_jump", 653161518451392512)
        link = f"\n[{emoji} この投稿に飛ぶ]({message.jump_url})"
        embed = discord.Embed(description=text, color=self.bot.ec)
        embed.add_field(
            name=f"引用投稿(引用された投稿の送信者:{message.author.display_name})",
            value=ut.cut(message.content, FIELD_LIMIT - len(link)) + link)
        embed.set_author(name=ctx.author.display_name, icon_url=ut.icon_url(ctx.author))
        await ctx.send(embed=embed)
        await ut.delete_call(ctx)

    @commands.hybrid_command(aliases=["クレジット", "クレジットを見せて"], description="思惟奈ちゃんの開発に協力した人を表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def credit(self, ctx):
        await ctx.send(await ctx._("credit"))

    @commands.hybrid_command(name="device_status", aliases=["allonline"], description="PC・モバイル・ウェブそれぞれのオンライン状況を表示します。")
    @app_commands.describe(member="調べるメンバー(省略すると自分)")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @commands.guild_only()
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def allonline(self, ctx, member: Optional[discord.Member] = None):
        if member and not (
                await self.bot.can_use_online(member) and self.bot.shares_guild(member.id, ctx.author.id)):
            await ctx.say("cannot-send-online")
            return
        target = member or ctx.author
        await ctx.send(
            f"Status:{target.status}(PC:{target.desktop_status},Mobile:{target.mobile_status},Web:{target.web_status})")

    @commands.hybrid_command(aliases=["ステータス", "あなたの情報を教えて"], description="思惟奈ちゃんについての色々を表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.allowed_installs(guilds=True, users=True)
    async def botinfo(self, ctx):
        for_team = ctx.interaction is not None and ctx.author.id in self.bot.team_sina
        folds = [ui.Fold("シャード", self._shard_text(ctx.guild))]
        if for_team:
            folds.append(ui.Fold(
                "サーバーの環境", await self._machine_text(ctx), "チーム☆思惟奈ちゃんのメンバーだけに表示しています。"))
        view = discord.ui.LayoutView()
        view.add_item(discord.ui.Container(
            discord.ui.TextDisplay(await self._bot_text(ctx)), ui.Collapsible(*folds), accent_colour=self.bot.ec))
        await ctx.send(view=view, ephemeral=for_team)

    async def _bot_text(self, ctx):
        minutes = int((discord.utils.utcnow() - self.bot.StartTime).total_seconds()) // 60
        return "\n".join((
            f"**{await ctx._('status-inserver')}** {len(self.bot.guilds)}",
            f"**{await ctx._('status-prefix')}** s-",
            f"**{await ctx._('status-starttime')}** {ut.date_text(self.bot.StartTime)}",
            f"**稼働時間:** {minutes // 1440}日{minutes // 60 % 24}時間{minutes % 60}分",
            f"**Discordへの応答時間:** {self.bot.latency * 1000:.0f}ms"))

    def _shard_text(self, guild):
        return "\n".join((
            f"**シャード内ユーザー数:** {len(self.bot.users)}",
            f"**シャード内チャンネル数:** {sum(1 for _ in self.bot.get_all_channels())}",
            f"**シャードステータス:** このサーバーのシャード番号:{guild.shard_id if guild else 0}"
            f"(全{self.bot.shard_count}個)"))

    async def _machine_text(self, ctx):
        memory = psutil.virtual_memory()
        return "\n".join((
            f"**{await ctx._('status-ver')}:** {platform.python_version()}",
            f"**{await ctx._('status-pros')}:** {platform.processor() or platform.machine()}",
            f"**{await ctx._('status-os')}:** {platform.system()} {platform.release()}({platform.version()})",
            f"**全てのメモリ容量:** {memory.total / GB:.1f}GB",
            f"**使用量:** {memory.used / GB:.1f}GB({memory.percent:.1f}%)",
            f"**空き容量:** {memory.available / GB:.1f}GB({100 - memory.percent:.1f}%)"))

    @commands.hybrid_command(name="return_text", aliases=["rt"], description="オウム返しします。")
    @app_commands.describe(te="オウム返しするテキスト")
    @commands.cooldown(1, 5, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 5)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def rettext(self, ctx, *, te):
        text = discord.utils.escape_mentions(te)
        if ctx.interaction:
            await ctx.send(text, allowed_mentions=discord.AllowedMentions.none())
            return
        embed = discord.Embed(color=self.bot.ec)
        embed.set_footer(
            text=f"requested by {getattr(ctx.author, 'nick', None) or ctx.author}({ctx.author.id})",
            icon_url=ut.icon_url(ctx.author))
        await ctx.send(text, embed=embed, allowed_mentions=discord.AllowedMentions.none())
        await ut.delete_call(ctx)

    @commands.hybrid_command(name="emoji_reaction", description="絵文字に応じたリアクションをとります。(一部絵文字のみ対応。存在しないものは運営に自動送信されて、いつか増えます。)")
    @app_commands.describe(emoji="絵文字")
    @commands.cooldown(1, 5, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 5)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def eatit(self, ctx, emoji: str):
        if await ctx.user_lang() != "ja":
            await ctx.send(await ctx._("cannot-run"))
            return
        response = await ctx._(f"er-{emoji.strip()}")
        await ctx.send(response or await ctx._("er-?"))
        if not response:
            await (await self.bot.find_channel(EMOJI_LOG_CHANNEL)).send(
                f"> 思惟奈のわからない絵文字があったよ。`{discord.utils.escape_markdown(emoji)}`")

    @commands.hybrid_command(name="random_number", aliases=["randomint", "randint", "乱数", "次の条件で乱数を作って"], description="サイコロのように乱数を作ります。")
    @app_commands.describe(start="最小値(省略すると1)")
    @app_commands.describe(end="最大値(省略すると6)")
    @app_commands.describe(count="振る回数(省略すると1、最大100)")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def randomint(
            self, ctx, start: Optional[int] = None, end: Optional[int] = None, count: Optional[int] = None):
        if ctx.interaction is None:
            given = [number for number in (start, end, count) if number is not None]
            if not given:
                await ctx.send(await ctx._("randomint-arg-error"))
                return
            if len(given) == 1:
                start, end, count = None, None, *given
        start = 1 if start is None else start
        end = 6 if end is None else end
        count = min(1 if count is None else count, MAX_RANDOM_COUNT)
        numbers = [random.randint(min(start, end), max(start, end)) for _ in range(count)]
        await ctx.send(ut.cut(
            await ctx._("randomint-return1", start, end, count, sum(numbers), numbers), CONTENT_LIMIT))

    @commands.hybrid_command(
        name="fortune", aliases=["おみくじ", "今日のおみくじをひく"], description="おみくじです。一日に何度でも引けます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def fortune(self, ctx):
        await ctx.send(await ctx._("omikuzi-return", await ctx._(f"omikuzi-{random.randint(0, 6)}")))

    @commands.hybrid_command(
        description="簡易メモ機能。音楽機能のプレイリストも兼ねています。(各行に1URLでプレイリスト扱い)")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @app_commands.choices(mode=[
        app_commands.Choice(name="read_a_memo", value=0),
        app_commands.Choice(name="write", value=1),
        app_commands.Choice(name="check_all_memo", value=2),
    ])
    @app_commands.describe(mode="メモのモード", memo_name="メモの名前", memo_content="メモに書き込む内容")
    async def memo(self, ctx, mode: int, memo_name: Optional[str] = "default", *, memo_content: Optional[str]):
        await self.bot.settings.ensure_user(ctx.author)
        if mode == 1:
            async with self.bot.settings.users.edit(ctx.author.id, "memo") as memos:
                memos[memo_name] = memo_content
            text = await ctx._("memo-w-write", without_mentions(memo_name))
        elif mode in (0, 2):
            row = await self.bot.cursor.fetchone("SELECT memo FROM users WHERE id = %s", (ctx.author.id,))
            memos = ut.loads(row["memo"], {})
            if mode == 2:
                text = f"{await ctx._('memo-a-list')}{list(memos)}" if memos else await ctx._("memo-a-notfound")
            elif memos.get(memo_name) is None:
                text = await ctx._("memo-r-notfound1")
            else:
                text = without_mentions(memos[memo_name])
        else:
            text = await ctx._("memo-except")
        await ctx.send(ut.cut(text, CONTENT_LIMIT), ephemeral=True)

    @commands.hybrid_command(name="create_random_group", description="ランダムなグループ分けを行えます。")
    @app_commands.describe(cou="1グループあたりの人数", role="グループ分けするロール")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def rg(self, ctx, cou: int, role: Optional[discord.Role]):
        if cou < 1:
            await ctx.send(await ctx._("rg-block"))
            return
        members = [member.mention for member in (role or ctx.guild.default_role).members if not member.bot]
        random.shuffle(members)
        grouped = len(members) - len(members) % cou
        groups = "\n".join("、".join(members[first:first + cou]) for first in range(0, grouped, cou))
        await ctx.send(embed=discord.Embed(
            title=await ctx._("rg-title"), color=self.bot.ec,
            description=ut.cut(await ctx._("rg-desc", groups, ",".join(members[grouped:])), 4096)))


def without_mentions(text):
    return text.replace("@everyone", "everyone").replace("@here", "here")


async def setup(bot):
    await bot.add_cog(other(bot))

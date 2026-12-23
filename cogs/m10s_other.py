# -*- coding: utf-8 -*-

from typing import Optional
import discord
from discord.ext import commands
import random
import platform
import re
import psutil
import json
import shlex

from discord import app_commands

import m10s_util as ut
from core import ui

# randomint で一度に生成する乱数の個数の上限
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
        # スラッシュコマンドの整数のオプションは2^53までで、メッセージIDが入りきらないため文字列で受ける
        try:
            m = await ctx.channel.fetch_message(int(message_id))
        except (ValueError, discord.NotFound):
            await ctx.send("> 引用\n　このチャンネルに、そのIDのメッセージが見つかりません。", ephemeral=True)
            return
        # Embed のフィールドの値は1024文字まで
        quoted = m.content if len(m.content) <= 900 else m.content[:900] + "…"
        e = discord.Embed(description=text, color=self.bot.ec)
        e.add_field(name=f"引用投稿(引用された投稿の送信者:{m.author.display_name})",
                    value=f"{quoted}\n[{self.bot.create_emoji_str('s_link_jump',653161518451392512)} この投稿に飛ぶ]({m.jump_url})")
        e.set_author(name=ctx.author.display_name,
                     icon_url=ctx.author.display_avatar.replace(static_format='png'))
        await ctx.send(embed=e)
        await ut.delete_call(ctx)

    @staticmethod
    def split_choices(choices: Optional[str]) -> list[str]:
        if not choices:
            return []
        try:
            return shlex.split(choices)
        except ValueError:
            # 閉じていない引用符があるときは、空白で区切るだけにする
            return choices.split()

    @commands.hybrid_command(name="poll", aliases=["q", "アンケート", "次のアンケートを開いて"], description="リアクションで答えるアンケートを作ります。")
    @app_commands.describe(title="アンケートのタイトル")
    @app_commands.describe(choices="答えの絵文字とテキストを、空白で区切って交互に並べる(例:👍 はい 👎 いいえ)")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def q(self, ctx, title: Optional[str] = None, *, choices: Optional[str] = None):
        ctt = self.split_choices(choices)
        pairs = list(zip(ctt[::2], ctt[1::2]))
        # 絵文字とテキストが組になっていないときは、表示とリアクションがずれるので作らない
        if title is None or not pairs or len(ctt) % 2 != 0 or any(not v.strip() for _, v in pairs):
            await ctx.send(await ctx._("q-not"), ephemeral=True)
            return
        itm = "\n".join(f"{k}:{v}" for k, v in pairs)
        embed = discord.Embed(title=title, description=itm)
        qes = await ctx.send(embed=embed)

        for k, _ in pairs:
            try:
                await qes.add_reaction(k)
            except Exception:
                try:
                    eid = re.match(
                        "<:[a-zA-Z0-9_-]+:([0-9]+)>", k).group(1)
                    ej = self.bot.get_emoji(int(eid))
                    await qes.add_reaction(ej)
                except Exception:
                    await qes.delete()
                    await ctx.send(await ctx._("q-error"), ephemeral=True)
                    return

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
        if member is None:
            info = ctx.author
        else:
            info = member
            if not await self.bot.can_use_online(info):
                return await ctx.say("cannot-send-online")
            if not self.bot.shares_guild(info.id, ctx.author.id):
                return await ctx.say("cannot-send-online")
        await ctx.send(f"Status:{str(info.status)}(PC:{str(info.desktop_status)},Mobile:{str(info.mobile_status)},Web:{str(info.web_status)})")
        return None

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
    async def rettext(self, ctx: commands.Context, *, te):
        e = discord.Embed(color=self.bot.ec)
        e.set_footer(text=f"requested by {getattr(ctx.author, 'nick', None) or ctx.author}({ctx.author.id})", icon_url=ctx.author.display_avatar.replace(static_format="png").url)
        sanitized_text = discord.utils.escape_mentions(te)
        if ctx.interaction:
            await ctx.send(sanitized_text, allowed_mentions=discord.AllowedMentions.none())
        else:
            await ctx.send(sanitized_text, embed=e, allowed_mentions=discord.AllowedMentions.none())
            await ut.delete_call(ctx)

    @commands.hybrid_command(name="emoji_reaction", description="絵文字に応じたリアクションをとります。(一部絵文字のみ対応。存在しないものは運営に自動送信されて、いつか増えます。)")
    @app_commands.describe(emoji="絵文字")
    @commands.cooldown(1, 5, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 5)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def eatit(self, ctx, emoji: str):
        it = emoji.strip()
        if await ctx.user_lang() == "ja":
            response = await ctx._(f"er-{it}")
            if not response:
                await ctx.send(await ctx._("er-?"))
                log_channel = await self.bot.fetch_channel(993565802030698627)
                await log_channel.send(f"> 思惟奈のわからない絵文字があったよ。`{discord.utils.escape_markdown(emoji)}`")
            else:
                await ctx.send(response)
        else:
            await ctx.send(await ctx._("cannot-run"))

    @commands.hybrid_command(name="random_number", aliases=["randomint", "randint", "乱数", "次の条件で乱数を作って"], description="サイコロのように乱数を作ります。")
    @app_commands.describe(start="最小値(省略すると1)")
    @app_commands.describe(end="最大値(省略すると6)")
    @app_commands.describe(count="振る回数(省略すると1、最大100)")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def randomint(self, ctx, start: Optional[int] = None, end: Optional[int] = None, count: Optional[int] = None):
        try:
            if ctx.interaction:
                s = 1 if start is None else start
                e = 6 if end is None else end
                c = 1 if count is None else count
            else:
                # s-randomint は引数の数で意味が変わる(1つなら回数、2つなら範囲、3つなら範囲と回数)
                args = [a for a in (start, end, count) if a is not None]
                if len(args) == 1:
                    s, e, c = 1, 6, args[0]
                elif len(args) == 2:
                    s, e, c = args[0], args[1], 1
                elif len(args) == 3:
                    s, e, c = args[0], args[1], args[2]
                else:
                    await ctx.send(await ctx._("randomint-arg-error"))
                    return

            if c > MAX_RANDOM_COUNT:
                c = MAX_RANDOM_COUNT  # 制限を設定
            intcount = []
            rnd = 0
            for _ in range(c):
                tmp = random.randint(min(s, e), max(s, e))
                intcount.append(tmp)
                rnd += tmp

            await ctx.send(await ctx._("randomint-return1", str(s), str(e), str(c), str(rnd), str(intcount)))
        except ValueError:
            await ctx.send(await ctx._("randomint-arg-error"))
        except Exception as e:
            print(f"Error in randomint: {e}")
            await ctx.send(await ctx._("randomint-return2"))

    @commands.hybrid_command(name="fortune", aliases=["おみくじ", "今日のおみくじをひく"], description="おみくじです。一日に何度でも引けます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def fortune(self, ctx):
        print(f'{ctx.message.author.name}({ctx.message.guild.name})_' +
              ctx.message.content)
        rnd = random.randint(0, 6)
        await ctx.send(await ctx._("omikuzi-return", await ctx._("omikuzi-"+str(rnd))))

    @commands.hybrid_command(description="簡易メモ機能。音楽機能のプレイリストも兼ねています。(各行に1URLでプレイリスト扱い)")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @discord.app_commands.choices(mode=[
            discord.app_commands.Choice(name="read_a_memo", value=0),
            discord.app_commands.Choice(name="write", value=1),
            discord.app_commands.Choice(name="check_all_memo", value=2),
        ])
    @app_commands.describe(mode="メモのモード")
    @app_commands.describe(memo_name="メモの名前")
    @app_commands.describe(memo_content="メモに書き込む内容")
    async def memo(self, ctx:commands.Context, mode:int, memo_name:Optional[str]="default", *, memo_content:Optional[str]):
        mn = memo_name
        ctt = memo_content
        await self.bot.settings.ensure_user(ctx.author)
        mmj = await self.bot.cursor.fetchone(
            "select * from users where id=%s", (ctx.author.id,))
        #mmj = await self.bot.cursor.fetchone()
        memos = json.loads(mmj["memo"])
        if mode == 0:
            if not memos is None:
                if memos.get(mn) is None:
                    await ctx.send(await ctx._("memo-r-notfound1"), ephemeral=True)
                else:
                    await ctx.send(memos[mn].replace("@everyone", "everyone").replace("@here", "here"), ephemeral=True)
            else:
                await ctx.send(await ctx._("memo-r-notfound2"), ephemeral=True)
        elif mode == 1:
            if ctt is None:
                memos[mn] = None
            else:
                memos[mn] = ctt
            await self.bot.settings.users.update(ctx.author.id, memo=json.dumps(memos))

            await ctx.send(await ctx._("memo-w-write", str(mn).replace("@everyone", "everyone").replace("@here", "here")), ephemeral=True)
        elif mode == 2:
            if memos == {}:
                await ctx.send(await ctx._("memo-a-notfound"), ephemeral=True)
            else:
                await ctx.send(str(memos.keys()).replace("dict_keys(", await ctx._("memo-a-list")).replace(")", ""), ephemeral=True)
        else:
            await ctx.send(await ctx._("memo-except"), ephemeral=True)

    @commands.hybrid_command(name="create_random_group", description="ランダムなグループ分けを行えます。")
    @app_commands.describe(cou="1グループあたりの人数")
    @app_commands.describe(role="グループ分けするロール")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def rg(self, ctx, cou: int, role: Optional[discord.Role]):

        if role is None:
            role = ctx.guild.default_role
        if cou >= 1:
            ml = [m.mention for m in role.members if not m.bot]
            ogl = []
            gl = []
            tmp = "hoge"
            while len(ml) >= cou:
                for i in range(cou):
                    tmp = random.choice(ml)
                    ogl.append(tmp)
                    ml.remove(tmp)
                gl.append(ogl)
                ogl = []
            gtxt = "\n".join([f"{'、'.join(m)}" for m in gl])
            ng = ",".join(ml)
            await ctx.send(embed=discord.Embed(title=await ctx._("rg-title"), description=await ctx._("rg-desc", gtxt, ng), color=self.bot.ec))
        else:
            await ctx.send(await ctx._("rg-block"))


async def setup(bot):
    await bot.add_cog(other(bot))
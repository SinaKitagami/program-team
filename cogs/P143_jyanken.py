import random

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core.ui import report

PAPER, ROCK, SCISSORS = range(3)
EMOJIS = ("🖐", "✊", "✌️")
DRAWS = ("あいこで...", "あいこで...", "まだまだ！あいこで...")
LOSSES = ("残念、負けちゃった...", "あーあ、負けちゃった。", "負けた、くやしい！")
WINS = ("やった、私の勝ち！", "私の勝ち、残念でした！", "勝った！また挑戦してね！")
SECONDS = 15


class JankenView(discord.ui.View):
    """実行した人のほかも押せる。Poteto143とyaakiyuが作った"""

    def __init__(self, color):
        super().__init__(timeout=SECONDS)
        self.color = color
        self.message = None

    async def on_timeout(self):
        await self.message.edit(view=None, embed=discord.Embed(
            title="ジャンケン", description=f"{SECONDS}秒間操作がされなかったのでゲームを終了しました。", color=0xff0000))

    async def on_error(self, interaction, error, item):
        await report(interaction, error, "jyanken")

    async def _play(self, interaction, hand):
        mine = random.randint(PAPER, SCISSORS)
        if hand == mine:
            words, view = DRAWS, self
        else:
            words, view = LOSSES if (hand + 1) % 3 == mine else WINS, None
            self.stop()
        await interaction.response.edit_message(view=view, embed=discord.Embed(
            title="ジャンケン", description=f"ポン!{EMOJIS[mine]}\n{random.choice(words)}", color=self.color))

    @discord.ui.button(emoji=EMOJIS[PAPER])
    async def paper(self, interaction, _button):
        await self._play(interaction, PAPER)

    @discord.ui.button(emoji=EMOJIS[ROCK])
    async def rock(self, interaction, _button):
        await self._play(interaction, ROCK)

    @discord.ui.button(emoji=EMOJIS[SCISSORS])
    async def scissors(self, interaction, _button):
        await self._play(interaction, SCISSORS)


class jyanken(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(name="jyanken", description="じゃんけんできます。")
    @commands.bot_has_permissions(manage_messages=True)
    @app_commands.checks.bot_has_permissions(manage_messages=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def command(self, ctx):
        view = JankenView(self.bot.ec)
        view.message = await ctx.send(view=view, embed=discord.Embed(
            title="ジャンケン", description="ジャンケンをするよ。\n最初はグー、ジャンケン…", color=0xffff00))


async def setup(bot):
    await bot.add_cog(jyanken(bot))

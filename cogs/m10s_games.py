import asyncio
import random
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import ui

GOAL = 21
GUESS_SECONDS = 60
JOIN_SECONDS = 60
FISH = ("🦑", "🦐", "🐙", "🦀", "🐡", "🐠", "🐟")


def draw_card():
    return random.randint(1, 11)


def beats(mine, other):
    """21を超えずに、相手より21に近いか"""
    return mine <= GOAL and (other > GOAL or mine > other)


class SoloView(ui.OwnerView):
    """思惟奈ちゃんとのnear21"""

    def __init__(self, ctx):
        super().__init__(ctx.author)
        self.ctx = ctx
        self.mine = 0
        self.sina = 0

    async def table(self, *, now="0", sina=None):
        embed = discord.Embed(title="game1", description=await self.ctx._("game1-dis"), color=self.ctx.bot.ec)
        embed.add_field(
            name=await self.ctx._("game1-guide1"), value=await self.ctx._("game1-guide2"), inline=False)
        embed.add_field(name=await self.ctx._("game1-now"), value=now)
        if sina:
            embed.add_field(name=await self.ctx._("game1-cpun"), value=await self.ctx._(sina))
        return embed

    @discord.ui.button(label="引く", style=discord.ButtonStyle.primary)
    async def draw(self, interaction, _button):
        card = draw_card()
        self.mine += card
        action = "game1-cpup"
        if self.sina < random.randint(10, GOAL):
            self.sina += draw_card()
            action = "game1-cpud"
        await interaction.response.edit_message(
            embed=await self.table(now=f"{self.mine}(+{card})", sina=action), view=self)

    @discord.ui.button(label="パス")
    async def finish(self, interaction, _button):
        self.stop()
        if beats(self.mine, self.sina):
            result = await self.ctx._("game1-yourwin")
        elif beats(self.sina, self.mine):
            result = await self.ctx._("game1-sinawin")
        else:
            result = await self.ctx._("game1-dr")
        await interaction.response.edit_message(view=None, embed=discord.Embed(
            title=await self.ctx._("game1-fin1", result), color=self.ctx.bot.ec,
            description=await self.ctx._("game1-fin2", self.mine, self.sina)))


class InvitationView(discord.ui.View):
    """near21への招待。guestがNoneのときは、だれでも参加できる"""

    def __init__(self, guest):
        super().__init__(timeout=JOIN_SECONDS)
        self.guest = guest
        self.answered_by = None
        self.accepted = False

    async def interaction_check(self, interaction):
        if self.guest is None or interaction.user.id == self.guest.id:
            return True
        await interaction.response.send_message("招待された人だけが操作できます。", ephemeral=True)
        return False

    async def on_error(self, interaction, error, item):
        await ui.report(interaction, error, "game near21")

    async def _answer(self, interaction, accepted):
        self.answered_by = interaction.user
        self.accepted = accepted
        self.stop()
        await interaction.response.edit_message(view=None)

    @discord.ui.button(label="参加する", style=discord.ButtonStyle.primary)
    async def join(self, interaction, _button):
        await self._answer(interaction, True)

    @discord.ui.button(label="参加しない")
    async def refuse(self, interaction, _button):
        await self._answer(interaction, False)


class games(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_group(description="ゲーム関連コマンド")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def game(self, ctx):
        pass

    @game.command(name="hit_target", description="1から100までの数当てゲームです。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def game2(self, ctx):
        answer = random.randint(1, 100)
        await ctx.send(await ctx._("game2-ready"))
        count = 0
        while True:
            try:
                message = await self.bot.wait_for(
                    "message", check=lambda m: m.author == ctx.author and m.channel == ctx.channel,
                    timeout=GUESS_SECONDS)
            except asyncio.TimeoutError:
                await ctx.send(await ctx._("game2-timeout", answer))
                return
            count += 1
            try:
                guess = int(message.content)
            except ValueError:
                await ctx.send(f"{ctx.author.mention}\n{await ctx._('game2-notint')}")
                continue
            if guess == answer:
                await ctx.send(f"{ctx.author.mention}\n{await ctx._('game2-clear', count)}")
                return
            hint = "game2-high" if guess > answer else "game2-low"
            await ctx.send(f"{ctx.author.mention}\n{await ctx._(hint)}")

    @game.command(name="near21", description="ブラックジャック風ゲームです。21に近づけた方の勝ちです。1or2人プレイ")
    @commands.bot_has_permissions(embed_links=True)
    @app_commands.checks.bot_has_permissions(embed_links=True)
    @app_commands.describe(user2="2player-gameを遊ぶ相手(自分自身を選ぶことで誰でも参加可能な形で募集)")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def game1(self, ctx, user2: Optional[discord.Member]):
        if user2 is None:
            view = SoloView(ctx)
            view.message = await ctx.send(embed=await view.table(), view=view)
        elif user2.bot:
            await ctx.send(await ctx._("game1-vsbot"))
        else:
            await self._invite(ctx, None if user2 == ctx.author else user2)

    async def _invite(self, ctx, guest):
        text = await ctx._("game1-join", guest.mention) if guest else await ctx._("game1-join-anyone")
        view = InvitationView(guest)
        invitation = await ctx.send(text, view=view)
        if await view.wait():
            await invitation.edit(view=None)
            await ctx.send(await ctx._("game1-timeouted"))
        elif view.accepted:
            await self._play_together(ctx, ctx.author, view.answered_by)
        else:
            await ctx.send(await ctx._("game1-cancel", ctx.author.mention))

    async def _play_together(self, ctx, *players):
        for player in players:
            embed = discord.Embed(
                title=await ctx.l10n(player, "game1-vs-et"), color=self.bot.ec,
                description=await ctx.l10n(player, "game1-vs-ed", *map(str, players)))
            try:
                await player.send(embed=embed)
            except discord.Forbidden:
                await ctx.send(f"{player.mention}にDMを送れないため、ゲームを始められませんでした。")
                return
        totals = [0, 0]
        passed = [False, False]
        while not all(passed):
            for number, player in enumerate(players):
                drew = await self._turn(ctx, player, totals, number)
                if drew is None:
                    await ctx.send(await ctx._("game1-timeouted"))
                    return
                passed[number] = not drew
        first, second = players
        if beats(totals[0], totals[1]):
            await ctx.send(await ctx._("game1-vs-fin-win", first.mention))
        elif beats(totals[1], totals[0]):
            await ctx.send(await ctx._("game1-vs-fin-win", second.mention))
        else:
            await ctx.send(await ctx._("game1-vs-fin-draw"))
        await ctx.send(await ctx._("game1-vs-res", first.mention, totals[0], second.mention, totals[1]))

    async def _turn(self, ctx, player, totals, number):
        """引いたらTrue、パスならFalse、時間切れならNone"""
        drew, question = await ui.ask(
            player.send, player, await ctx._("game1-vs-yourturn", totals[number]), "引く", "パス")
        if drew is None:
            return None
        if drew:
            totals[number] += draw_card()
        await question.edit(content=await ctx._("game1-vs-dr" if drew else "game1-vs-pass", totals[number]))
        return drew

    @game.command(name="fish", description="魚釣りです。")
    @commands.cooldown(1, 5, type=commands.BucketType.user)
    @app_commands.checks.cooldown(1, 5)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def fishany(self, ctx):
        catch = random.choice([*FISH, *map(str, ctx.guild.emojis)])
        points = random.randint(1, 3)
        await self.bot.settings.ensure_user(ctx.author)
        await self.bot.cursor.execute(
            "UPDATE users SET gpoint = gpoint + %s WHERE id = %s", (points, ctx.author.id))
        self.bot.settings.users.forget(ctx.author.id)
        await ctx.send(embed=ut.getEmbed("fish", await ctx._("fish-get", catch, points)), ephemeral=True)


async def setup(bot):
    await bot.add_cog(games(bot))

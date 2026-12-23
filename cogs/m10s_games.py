import random
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

from core import slash, ui
from core.card import Card

GOAL = 21
JOIN_SECONDS = 60
JANKEN_SECONDS = 15
MAX_ROLLS = 100
SHOWN_ROLLS = 10
SHOWN_GUESSES = 10
FISH = ("🦑", "🦐", "🐙", "🦀", "🐡", "🐠", "🐟")
PAPER, ROCK, SCISSORS = range(3)
HANDS = ("🖐", "✊", "✌️")
DRAWS = ("あいこで...", "あいこで...", "まだまだ！あいこで...")
LOSSES = ("残念、負けちゃった...", "あーあ、負けちゃった。", "負けた、くやしい！")
WINS = ("やった、私の勝ち！", "私の勝ち、残念でした！", "勝った！また挑戦してね！")


def draw_card():
    return random.randint(1, 11)


def beats(mine, other):
    """21を超えずに、相手より21に近いか"""
    return mine <= GOAL and (other > GOAL or mine > other)


class HitTarget(ui.Screen):
    def __init__(self, ctx):
        super().__init__(ctx.author)
        self.ctx = ctx
        self.answer = random.randint(1, 100)
        self.hints = []

    async def draw(self):
        card = Card("数当て", self.ctx.bot.ec)
        card.description = await self.ctx._("game2-ready")
        if self.hints:
            card.add_field(f"{len(self.hints)}回目まで", "\n".join(self.hints[-SHOWN_GUESSES:]))
        card.rows.append(ui.row(
            ui.button("答える", self._ask, ui.Style.primary), ui.button("あきらめる", self._give_up)))
        return card.container()

    async def _ask(self, interaction):
        await interaction.response.send_modal(ui.Form(
            "数を当てる", self._guess, number=ui.text_input("1から100までの数", max_length=3)))

    async def _guess(self, interaction, number):
        try:
            number = int(number)
        except ValueError:
            await ui.tell(interaction, await self.ctx._("game2-notint"))
            return
        if number == self.answer:
            await self.close(interaction, self._result(await self.ctx._("game2-clear", len(self.hints) + 1)))
            return
        hint = "game2-high" if number > self.answer else "game2-low"
        self.hints.append(f"{number}: {(await self.ctx._(hint)).splitlines()[-1].strip()}")
        await self.refresh(interaction)

    def _result(self, text):
        return ui.note(f"### 数当て\n{text}")

    async def _give_up(self, interaction):
        await self.close(interaction, self._result(f"正解は{self.answer}でした。"))

    async def on_timeout(self):
        await self._expire(self._result(await self.ctx._("game2-timeout", self.answer)))


class SoloNear21(ui.Screen):
    """思惟奈ちゃんとのnear21"""

    def __init__(self, ctx):
        super().__init__(ctx.author)
        self.ctx = ctx
        self.mine = 0
        self.sina = 0
        self.last_card = None
        self.sina_action = None

    async def draw(self):
        card = Card("near21", self.ctx.bot.ec)
        card.description = await self.ctx._("game1-guide1")
        card.add_field(
            await self.ctx._("game1-now"), f"{self.mine}(+{self.last_card})" if self.last_card else str(self.mine))
        if self.sina_action:
            card.add_field(await self.ctx._("game1-cpun"), await self.ctx._(self.sina_action))
        card.rows.append(ui.row(ui.button("引く", self._draw, ui.Style.primary), ui.button("パス", self._pass)))
        return card.container()

    async def _draw(self, interaction):
        self.last_card = draw_card()
        self.mine += self.last_card
        self.sina_action = "game1-cpup"
        if self.sina < random.randint(10, GOAL):
            self.sina += draw_card()
            self.sina_action = "game1-cpud"
        await self.refresh(interaction)

    async def _pass(self, interaction):
        if beats(self.mine, self.sina):
            result = await self.ctx._("game1-yourwin")
        elif beats(self.sina, self.mine):
            result = await self.ctx._("game1-sinawin")
        else:
            result = await self.ctx._("game1-dr")
        await self.close(interaction, ui.note(
            f"### {await self.ctx._('game1-fin1', result)}\n"
            f"{await self.ctx._('game1-fin2', self.mine, self.sina)}"))


class Near21Match(ui.Screen):
    """2人のnear21。2人とも続けてパスするまで、交代で引く。手札の合計は本人だけに見せる"""

    def __init__(self, ctx, players):
        super().__init__(ctx.author)
        self.ctx = ctx
        self.players = players
        self.totals = [0, 0]
        self.passed = [False, False]
        self.turn = 0

    async def interaction_check(self, interaction):
        if interaction.user.id not in [player.id for player in self.players]:
            await ui.tell(interaction, "このゲームの参加者だけが操作できます。")
            return False
        return True

    async def draw(self):
        card = Card(await self.ctx._("game1-vs-et"), self.ctx.bot.ec)
        card.description = await self.ctx._("game1-vs-ed", *(player.mention for player in self.players))
        card.add_field("今の番", self.players[self.turn].mention)
        card.rows.append(ui.row(
            ui.button("引く", self._draw, ui.Style.primary), ui.button("パス", self._pass),
            ui.button("自分の手札を見る", self._peek)))
        return card.container()

    async def _peek(self, interaction):
        number = next(number for number, player in enumerate(self.players) if player.id == interaction.user.id)
        await ui.tell(interaction, f"今のあなたのカードは{self.totals[number]}です。", color=ui.COLOR)

    async def _draw(self, interaction):
        await self._move(interaction, has_passed=False)

    async def _pass(self, interaction):
        await self._move(interaction, has_passed=True)

    async def _move(self, interaction, *, has_passed):
        if interaction.user.id != self.players[self.turn].id:
            await ui.tell(interaction, "今は相手の番です。")
            return
        number = self.turn
        if not has_passed:
            self.totals[number] += draw_card()
        self.passed[number] = has_passed
        text = await self.ctx.l10n(
            interaction.user, "game1-vs-pass" if has_passed else "game1-vs-dr", self.totals[number])
        self.turn = 1 - number
        if self.turn == 0 and all(self.passed):
            await self.close(interaction, await self._result())
        else:
            await self.refresh(interaction)
        await ui.tell(interaction, text, color=ui.COLOR)

    async def _result(self):
        first, second = self.players
        if beats(self.totals[0], self.totals[1]):
            text = f"{first.mention}の勝ちです！"
        elif beats(self.totals[1], self.totals[0]):
            text = f"{second.mention}の勝ちです！"
        else:
            text = await self.ctx._("game1-vs-fin-draw")
        totals = await self.ctx._(
            "game1-vs-res", first.mention, self.totals[0], second.mention, self.totals[1])
        return ui.note(f"### {await self.ctx._('game1-vs-et')}\n{text}\n{totals}")

    async def on_timeout(self):
        await self._expire(ui.note(await self.ctx._("game1-timeouted")))


class Invitation(ui.Screen):
    """near21への招待。guestがNoneのときは、だれでも参加できる"""

    def __init__(self, ctx, guest):
        super().__init__(ctx.author, timeout=JOIN_SECONDS)
        self.ctx = ctx
        self.guest = guest

    async def interaction_check(self, interaction):
        if self.guest is None or interaction.user.id == self.guest.id:
            return True
        await ui.tell(interaction, "招待された人だけが操作できます。")
        return False

    async def draw(self):
        card = Card(await self.ctx._("game1-vs-et"), self.ctx.bot.ec)
        card.description = (
            await self.ctx._("game1-join", self.guest.mention) if self.guest
            else await self.ctx._("game1-join-anyone"))
        card.rows.append(ui.row(
            ui.button("参加する", self._join, ui.Style.primary), ui.button("参加しない", self._refuse)))
        return card.container()

    async def _join(self, interaction):
        self.stop()
        match = Near21Match(self.ctx, (self.ctx.author, interaction.user))
        match.message = self.message
        await match.refresh(interaction)

    async def _refuse(self, interaction):
        await self.close(interaction, ui.note(await self.ctx._("game1-cancel", self.ctx.author.mention)))

    async def on_timeout(self):
        await self._expire(ui.note(await self.ctx._("game1-timeouted")))


class Janken(ui.Screen):
    """実行した人のほかも押せる。Poteto143とyaakiyuが作った"""

    def __init__(self, ctx):
        super().__init__(ctx.author, timeout=JANKEN_SECONDS)
        self.color = ctx.bot.ec
        self.text = "ジャンケンをするよ。\n最初はグー、ジャンケン…"

    async def interaction_check(self, _interaction):
        return True

    async def draw(self):
        card = Card("ジャンケン", self.color)
        card.description = self.text
        card.rows.append(ui.row(
            *(ui.button(None, self._player(hand), emoji=emoji) for hand, emoji in enumerate(HANDS))))
        return card.container()

    def _player(self, hand):
        async def play(interaction):
            mine = random.randint(PAPER, SCISSORS)
            words = DRAWS if hand == mine else LOSSES if (hand + 1) % 3 == mine else WINS
            self.text = f"ポン!{HANDS[mine]}\n{random.choice(words)}"
            if hand == mine:
                await self.refresh(interaction)
            else:
                await self.close(interaction, ui.note(f"### ジャンケン\n{self.text}"))
        return play

    async def on_timeout(self):
        await self._expire(ui.note(
            f"### ジャンケン\n{JANKEN_SECONDS}秒間操作がされなかったのでゲームを終了しました。", color=ui.ERROR_COLOR))


class games(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    game = slash.Group(name="game", description="ゲーム関連コマンド")

    @game.command(name="hit_target", description="1から100までの数当てゲームです。")
    async def hit_target(self, ctx):
        await HitTarget(ctx).open(ctx)

    @game.command(name="near21", description="ブラックジャック風ゲームです。21に近づけた方の勝ちです。1or2人プレイ")
    @app_commands.describe(user2="2player-gameを遊ぶ相手(自分自身を選ぶことで誰でも参加可能な形で募集)")
    @slash.guild_only()
    async def near21(self, ctx, user2: Optional[discord.Member]):
        if user2 is None:
            await SoloNear21(ctx).open(ctx)
        elif user2.bot:
            await ctx.fail(await ctx._("game1-vsbot"))
        elif user2 == ctx.author:
            await Invitation(ctx, None).open(ctx)
        else:
            await Invitation(ctx, user2).open(ctx, allowed_mentions=discord.AllowedMentions(users=[user2]))

    @game.command(name="fish", description="魚釣りです。")
    @app_commands.checks.cooldown(1, 5)
    @slash.guild_only()
    async def fish(self, ctx):
        catch = random.choice([*FISH, *map(str, ctx.guild.emojis)])
        points = random.randint(1, 3)
        await self.bot.settings.ensure_user(ctx.author)
        await self.bot.cursor.execute(
            "UPDATE users SET gpoint = gpoint + %s WHERE id = %s", (points, ctx.author.id))
        self.bot.settings.users.forget(ctx.author.id)
        await ctx.send(f"### 🎣 魚釣り\n{await ctx._('fish-get', catch, points)}", ephemeral=True)

    @game.command(name="janken", description="じゃんけんできます。")
    async def janken(self, ctx):
        await Janken(ctx).open(ctx)

    @game.command(name="dice", description="サイコロのように乱数を作ります。")
    @app_commands.describe(
        start="最小値(省略すると1)", end="最大値(省略すると6)", count="振る回数(省略すると1、最大100)")
    async def dice(self, ctx, start: int = 1, end: int = 6, count: app_commands.Range[int, 1, MAX_ROLLS] = 1):
        rolls = [random.randint(min(start, end), max(start, end)) for _ in range(count)]
        card = Card("🎲 サイコロ", self.bot.ec)
        card.description = f"{start}から{end}まで・{count}回"
        card.add_field("合計" if count > 1 else "結果", sum(rolls))
        if count > SHOWN_ROLLS:
            card.add_fold("出た数", ", ".join(map(str, rolls)))
        elif count > 1:
            card.add_field("出た数", ", ".join(map(str, rolls)))
        await card.send(ctx)


async def setup(bot):
    await bot.add_cog(games(bot))

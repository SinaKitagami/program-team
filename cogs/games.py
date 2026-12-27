import datetime
import random

import discord
from discord import app_commands
from discord.ext import commands

from core import slash, ui
from core.card import Card

GOAL = 21
HIGHEST = 100
JOIN_SECONDS = 60
JANKEN_SECONDS = 15
MAX_ROLLS = 100
SHOWN_ROLLS = 10
SHOWN_GUESSES = 10
FISH = ("🦑", "🦐", "🐙", "🦀", "🐡", "🐠", "🐟")
PAPER, ROCK, SCISSORS = range(3)
HANDS = (("🖐", "パー"), ("✊", "グー"), ("✌️", "チョキ"))
DRAWS = ("あいこで...", "あいこで...", "まだまだ！あいこで...")
LOSSES = ("残念、負けちゃった...", "あーあ、負けちゃった。", "負けた、くやしい！")
WINS = ("やった、私の勝ち！", "私の勝ち、残念でした！", "勝った！また挑戦してね！")


def draw_card():
    return random.randint(1, 11)


def beats(mine, other):
    """21を超えずに、相手より21に近いか"""
    return mine <= GOAL and (other > GOAL or mine > other)


def total_text(total):
    return f"{total}(21を超えました)" if total > GOAL else str(total)


class Replayable(ui.Screen):
    """終わった後に、同じ投稿でもう一度遊べるゲーム"""

    name = ""
    ctx: slash.Context

    def __init__(self, owner, *, timeout=ui.TIMEOUT):
        super().__init__(owner, timeout=timeout)

    async def finish(self, interaction, text):
        self.stop()
        result = ui.OwnerLayout(self.owner)
        result.add_item(discord.ui.Container(
            discord.ui.TextDisplay(text), ui.row(ui.button("もう一度", self._again, ui.Style.primary)),
            accent_colour=ui.COLOR))
        result.message = self.message
        await self.replace(interaction, result)

    async def _again(self, interaction):
        if not await self.allow(interaction, self.name, "game"):
            return
        game = type(self)(self.ctx)
        game.message = self.message
        await game.refresh(interaction)


class HitTarget(Replayable):
    name = "hit_target"

    def __init__(self, ctx):
        super().__init__(ctx.author)
        self.ctx = ctx
        self.answer = random.randint(1, HIGHEST)
        self.hints = []
        self.low, self.high = 1, HIGHEST

    async def draw(self):
        card = Card("数当て", self.ctx.bot.ec)
        card.description = "1から100までの数を当ててください。"
        if self.hints:
            card.add_field(f"{len(self.hints)}回目まで", "\n".join(self.hints[-SHOWN_GUESSES:]))
            card.add_field("残りの範囲", f"{self.low}から{self.high}まで")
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
            await ui.tell(interaction, "数字で入力してください。")
            return
        if not 1 <= number <= HIGHEST:
            await ui.tell(interaction, f"1から{HIGHEST}までの数を入力してください。")
            return
        if number == self.answer:
            await self.finish(interaction, self._result(f"正解です！あなたは{len(self.hints) + 1}回で正解しました！"))
            return
        if number > self.answer:
            self.high = min(self.high, number - 1)
        else:
            self.low = max(self.low, number + 1)
        self.hints.append(f"{number}より{'小さい' if number > self.answer else '大きい'}")
        await self.refresh(interaction)

    def _result(self, text):
        return f"### 数当て\n{text}"

    async def _give_up(self, interaction):
        await self.finish(interaction, self._result(f"正解は{self.answer}でした。"))

    async def on_timeout(self):
        await self._expire(ui.note(self._result(f"時間切れです。正解は{self.answer}でした。")))


class SoloNear21(Replayable):
    """思惟奈ちゃんとのnear21"""

    name = "near21"

    def __init__(self, ctx):
        super().__init__(ctx.author)
        self.ctx = ctx
        self.mine = 0
        self.sina = 0
        self.last_card = None
        self.sina_action = None

    async def draw(self):
        card = Card("near21", self.ctx.bot.ec)
        card.description = "超えないように21に近づけましょう！"
        card.add_field(
            "今のあなたの手札の数の合計:", f"{self.mine}(+{self.last_card})" if self.last_card else str(self.mine))
        if self.sina_action:
            card.add_field("思惟奈ちゃん:", self.sina_action)
        card.rows.append(ui.row(ui.button("引く", self._draw, ui.Style.primary), ui.button("パス", self._pass)))
        return card.container()

    async def _draw(self, interaction):
        self.last_card = draw_card()
        self.mine += self.last_card
        self.sina_action = "パスしました。"
        if self.sina < random.randint(10, GOAL):
            self.sina += draw_card()
            self.sina_action = "引きました。"
        await self.refresh(interaction)

    async def _pass(self, interaction):
        if beats(self.mine, self.sina):
            result = "あなたの勝ちだよ！"
        elif beats(self.sina, self.mine):
            result = "思惟奈ちゃんの勝ち！"
        else:
            result = "引き分けかな？もう一回しない？"
        await self.finish(
            interaction,
            f"### 結果発表!{result}\n**あなた:** {total_text(self.mine)}\n**思惟奈ちゃん:** {total_text(self.sina)}")


class Near21Match(ui.Screen):
    """2人のnear21。2人とも続けてパスするまで、交代で引く。手札の合計は本人だけに見せる"""

    def __init__(self, ctx, players):
        super().__init__(ctx.author, timeout=ui.TIMEOUT)
        self.ctx = ctx
        self.players = players
        self.totals = [0, 0]
        self.passed = [False, False]
        self.turn = 0

    async def interaction_check(self, interaction):
        if await ui.is_paused(interaction):
            return False
        if interaction.user.id not in [player.id for player in self.players]:
            await ui.tell(interaction, "このゲームの参加者だけが操作できます。")
            return False
        return True

    async def draw(self):
        card = Card("near21(対人)", self.ctx.bot.ec)
        card.description = (
            f"1P:{self.players[0].mention}\n2P:{self.players[1].mention}\n21に近づけましょう！")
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
        done = "パスしました。" if has_passed else "引きました。"
        text = f"{done}今のあなたのカードは{self.totals[number]}です。"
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
            text = "引き分けです。"
        totals = f"{first.mention}:{total_text(self.totals[0])}\n{second.mention}:{total_text(self.totals[1])}"
        return ui.note(f"### near21(対人)\n{text}\n{totals}")

    async def on_timeout(self):
        await self._expire(ui.note("時間切れ！相手からの応答がありませんでした。"))


class Invitation(ui.Screen):
    """near21への招待。guestがNoneのときは、だれでも参加できる"""

    def __init__(self, ctx, guest):
        super().__init__(ctx.author, timeout=JOIN_SECONDS)
        self.ctx = ctx
        self.guest = guest
        self.until = discord.utils.utcnow() + datetime.timedelta(seconds=JOIN_SECONDS)

    async def interaction_check(self, interaction):
        if await ui.is_paused(interaction):
            return False
        if self.guest is None or interaction.user.id in (self.guest.id, self.owner.id):
            return True
        await ui.tell(interaction, "招待された人だけが操作できます。")
        return False

    async def draw(self):
        card = Card("near21(対人)", self.ctx.bot.ec)
        card.description = (
            f"{self.guest.mention}さん、ゲームの招待が届いています！ボタンを押して参加しましょう！" if self.guest
            else "一緒に遊ぶ人を募集しています！ボタンを押して参加しましょう！")
        card.add_field("招待した人" if self.guest else "募集した人", self.owner.mention)
        card.add_field("締め切り", discord.utils.format_dt(self.until, "R"))
        card.rows.append(ui.row(
            ui.button("参加する", self._join, ui.Style.primary),
            ui.button("キャンセル" if self.guest else "募集をやめる", self._refuse)))
        return card.container()

    async def _join(self, interaction):
        if interaction.user.id == self.owner.id:
            await ui.tell(interaction, f"自分の{'招待' if self.guest else '募集'}には参加できません。")
            return
        self.stop()
        match = Near21Match(self.ctx, (self.ctx.author, interaction.user))
        match.message = self.message
        await match.refresh(interaction)

    async def _refuse(self, interaction):
        if self.guest is None and interaction.user.id != self.owner.id:
            await ui.tell(interaction, "募集をやめられるのは、募集した人だけです。")
            return
        await self.close(interaction, ui.note(f"{self.ctx.author.mention}さん、ゲームは取りやめになりました。"))

    async def on_timeout(self):
        await self._expire(ui.note("時間切れ！相手からの応答がありませんでした。"))


class Janken(Replayable):
    """実行した人のほかも押せる。Poteto143とyaakiyuが作った"""

    name = "janken"

    def __init__(self, ctx):
        super().__init__(ctx.author, timeout=JANKEN_SECONDS)
        self.ctx = ctx
        self.color = ctx.bot.ec
        self.text = "じゃんけんをするよ。\n最初はグー、じゃんけん…"

    async def interaction_check(self, interaction):
        return not await ui.is_paused(interaction)

    async def draw(self):
        card = Card("じゃんけん", self.color)
        card.description = self.text
        card.rows.append(ui.row(
            *(ui.button(name, self._player(hand), emoji=emoji) for hand, (emoji, name) in enumerate(HANDS))))
        return card.container()

    def _player(self, hand):
        async def play(interaction):
            mine = random.randint(PAPER, SCISSORS)
            words = DRAWS if hand == mine else LOSSES if (hand + 1) % 3 == mine else WINS
            self.text = (
                f"ポン!\n{interaction.user.mention}:{''.join(HANDS[hand])}\n思惟奈ちゃん:{''.join(HANDS[mine])}\n"
                f"{random.choice(words)}")
            if hand == mine:
                await self.refresh(interaction)
            else:
                await self.finish(interaction, f"### じゃんけん\n{self.text}")
        return play

    async def on_timeout(self):
        await self._expire(ui.note(
            f"### じゃんけん\n{JANKEN_SECONDS}秒間操作がなかったため、ゲームを終了しました。", color=ui.ERROR_COLOR))


class Games(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    game = slash.Group(name="game", description="ゲームで遊びます。")

    @game.command(name="hit_target", description="1から100までの数を当てるゲームで遊びます。")
    async def hit_target(self, ctx):
        await HitTarget(ctx).open(ctx)

    @game.command(name="near21", description="ブラックジャック風のゲームで遊びます。21に近い方が勝ちです。1人でも2人でも遊べます。")
    @app_commands.describe(user2="対戦する人(省略すると思惟奈ちゃん、自分を選ぶとだれでも参加できる募集)")
    @app_commands.rename(user2="opponent")
    @slash.guild_only()
    async def near21(self, ctx, user2: discord.Member | None):
        if user2 is None:
            await SoloNear21(ctx).open(ctx)
        elif user2.bot:
            await ctx.fail("Botとは対戦できません。相手を選ばずに実行すると、思惟奈ちゃんと対戦できます。")
        elif user2 == ctx.author:
            await Invitation(ctx, None).open(ctx)
        else:
            await Invitation(ctx, user2).open(ctx, allowed_mentions=discord.AllowedMentions(users=[user2]))

    @game.command(name="fish", description="魚釣りをします。")
    @slash.cooldown(5)
    @slash.guild_only()
    async def fish(self, ctx):
        catch = random.choice([*FISH, *map(str, ctx.guild.emojis)])
        points = random.randint(1, 3)
        await self.bot.settings.ensure_user(ctx.author)
        await self.bot.cursor.execute(
            "UPDATE users SET gpoint = gpoint + %s WHERE id = %s", (points, ctx.author.id))
        self.bot.settings.users.forget(ctx.author.id)
        await ctx.send(f"### 🎣 魚釣り\n{catch}を釣ったよ！\nゲームポイント{points}を手に入れたよ！", ephemeral=True)

    @game.command(name="janken", description="じゃんけんをします。")
    async def janken(self, ctx):
        await Janken(ctx).open(ctx)

    @game.command(name="dice", description="サイコロを振ります。出る数の範囲と、振る回数を決められます。")
    @app_commands.describe(
        start="最小値(省略すると1)", end="最大値(省略すると6)", count="振る回数(省略すると1、最大100)")
    async def dice(self, ctx, start: int = 1, end: int = 6, count: app_commands.Range[int, 1, MAX_ROLLS] = 1):
        await ui.Repeat(
            ctx.author, "もう一度振る", lambda: self._roll(start, end, count), "dice", "game").open(ctx)

    def _roll(self, start, end, count):
        rolls = [random.randint(min(start, end), max(start, end)) for _ in range(count)]
        card = Card("🎲 サイコロ", self.bot.ec)
        card.description = f"{start}から{end}まで・{count}回"
        card.add_field("合計" if count > 1 else "結果", sum(rolls))
        if count > SHOWN_ROLLS:
            card.add_fold("出た数", ", ".join(map(str, rolls)))
        elif count > 1:
            card.add_field("出た数", ", ".join(map(str, rolls)))
        return card


async def setup(bot):
    await bot.add_cog(Games(bot))

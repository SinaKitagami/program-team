import json
import random
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import ids, slash, ui
from core.bot_pages import BotPages
from core.card import Card, plain_name
from core.errors import REQUEST_ERRORS
from core.memos import MemoScreen

QUOTE_LIMIT = 1024
TEXT_LIMIT = 2000
EMOJI_LIMIT = 100
GROUPS_LIMIT = 3000
NAMES_PER_LINE = 50
REACTIONS = Path("data/emoji_reactions.json")
UNKNOWN_EMOJI = "これは何だろう…？今度時間があれば調べておくね！"


class Misc(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.reactions = json.loads(REACTIONS.read_text(encoding="utf-8"))
        self.menu = slash.message_menu("引用する", self.quote, "quote")
        self.menu.allowed_contexts = app_commands.AppCommandContext(guild=True, dm_channel=False, private_channel=False)

    async def cog_load(self):
        self.bot.tree.add_command(self.menu)

    async def cog_unload(self):
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)

    async def quote(self, interaction: discord.Interaction, message: discord.Message):
        async def post(interaction, text):
            card = Card(f"{interaction.user.display_name}の投稿", self.bot.ec, icon=ut.icon_url(interaction.user))
            card.description = text
            card.rows += [discord.ui.Separator(), discord.ui.TextDisplay(
                f"**{plain_name(message.author.display_name)}の投稿を引用**\n"
                f"{ut.cut(message.content, QUOTE_LIMIT) or '(文章なし)'}")]
            card.add_media(message.attachments)
            card.add_link("引用した投稿に飛ぶ", message.jump_url)
            await interaction.response.send_message(view=card.view(), allowed_mentions=discord.AllowedMentions.none())
        await interaction.response.send_modal(ui.Form(
            "引用して投稿する", post, text=ui.text_input("一緒に投稿する文章", is_long=True, max_length=TEXT_LIMIT)))

    @slash.command(description="思惟奈ちゃんの状態や、開発に関わる人、パートナーを表示します。")
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=True)
    @app_commands.allowed_installs(guilds=True, users=True)
    async def botinfo(self, ctx):
        await BotPages(ctx).send()

    @slash.command(name="emoji_reaction", description="絵文字に応じたリアクションをとります。(一部絵文字のみ対応。存在しないものは運営に自動送信されて、いつか増えます。)")
    @app_commands.describe(emoji="絵文字")
    @app_commands.checks.cooldown(1, 5)
    async def eatit(self, ctx, emoji: str | None):
        if emoji is None:
            await ctx.ask("絵文字にリアクションする", emoji=ui.text_input(
                "絵文字", placeholder="例:🍎", max_length=100))
            return
        response = self.reactions.get(emoji.strip())
        await ctx.send(response or UNKNOWN_EMOJI)
        if not response:
            await self._report_unknown(emoji)

    async def _report_unknown(self, emoji):
        try:
            await (await self.bot.find_channel(ids.EMOJI_LOG)).send(view=ui.note(
                f"思惟奈のわからない絵文字があったよ。`{ut.cut(emoji, EMOJI_LIMIT).replace('`', '')}`"))
        except REQUEST_ERRORS:
            self.bot.logger.warning("わからない絵文字を運営に送れなかった", exc_info=True)

    @slash.command(description="あなただけが見られるメモを、書いたり読んだりします。")
    async def memo(self, ctx):
        await self.bot.settings.ensure_user(ctx.author)
        await MemoScreen(ctx).open(ctx, ephemeral=True)

    @slash.command(name="random_group", description="ランダムなグループ分けを行えます。")
    @app_commands.describe(
        cou="1グループあたりの人数", role="グループ分けするロール", groups="グループの数(人数の代わりに指定する)",
        voice="あなたのいるボイスチャンネルの人だけを分けるか")
    @app_commands.rename(cou="size")
    @slash.guild_only()
    async def rg(
            self, ctx, cou: int | None, role: discord.Role | None, groups: int | None = None,
            voice: bool | None = None):
        if cou is None and groups is None:
            await ctx.ask(
                "グループ分けをする", read={"cou": slash.number(int), "groups": slash.number(int)},
                cou=ui.text_input(
                    "1グループの人数", description="人数かグループの数の、どちらか一方を書いてください", placeholder="例:4",
                    required=False, max_length=5),
                groups=ui.text_input("グループの数", placeholder="例:2", required=False, max_length=5),
                role=ui.pick_input(
                    "分ける役職", discord.ui.RoleSelect, description="選ばないと、サーバーの全員を分けます",
                    required=False, default_values=[role] if role else []),
                voice=ui.pick_input("あなたのいるボイスチャンネルの人だけを分ける", discord.ui.Checkbox, default=bool(voice)))
            return
        if cou is not None and groups is not None:
            await ctx.fail("1グループの人数とグループの数は、どちらか一方だけを指定してください。")
            return
        if (cou if groups is None else groups) < 1:
            await ctx.fail("人数とグループの数は、1以上で指定してください。")
            return
        found = (role or ctx.guild.default_role).members
        if voice:
            if not ctx.author.voice or not ctx.author.voice.channel:
                await ctx.fail("ボイスチャンネルに参加してから使ってください。")
                return
            found = [member for member in ctx.author.voice.channel.members if member in found]
        members = [member.mention for member in found if not member.bot]
        if not members:
            await ctx.fail("分ける人がいません。")
            return
        if groups is None and cou > len(members):
            await ctx.fail(f"1グループの人数が、分ける人数({len(members)}人)より多くなっています。")
            return
        await GroupScreen(ctx.author, self.bot.ec, members, cou, groups).open(ctx)


class GroupScreen(ui.PagedScreen):
    """グループ分けの結果。人数が多いときは、ページに分ける"""

    def __init__(self, owner, color, members, cou, groups):
        super().__init__(owner)
        self.color = color
        self.members = members
        self.cou = cou
        self.groups = groups
        self.lines = self._divide(members, cou, groups)

    async def draw(self):
        pages = [[]]
        for line in self.lines:
            if sum(map(len, pages[-1])) + len(pages[-1]) + len(line) > GROUPS_LIMIT:
                pages.append([])
            pages[-1].append(line)
        self.set_pages(len(pages))
        card = Card("🎲 メンバーグループ", self.color)
        card.description = "\n".join(pages[self.page])
        if buttons := self.turn_buttons():
            card.rows.append(ui.row(*buttons))
        card.rows.append(ui.row(ui.button("分け直す", self._again)))
        return card.container()

    async def _again(self, interaction):
        if await self.allow(interaction, "random_group"):
            self.page, self.lines = 0, self._divide(self.members, self.cou, self.groups)
            await self.refresh(interaction)

    @staticmethod
    def _divide(members, cou, groups):
        members = random.sample(members, len(members))
        left = []
        if groups is None:
            grouped = len(members) - len(members) % cou
            teams, left = [members[first:first + cou] for first in range(0, grouped, cou)], members[grouped:]
        else:
            teams = [members[first::groups] for first in range(min(groups, len(members)))]
        named = [(f"グループ{number}", team) for number, team in enumerate(teams, 1)]
        if left:
            named.append(("余った人", left))
        return [
            f"**{name}{'(続き)' if first else ''}** {'、'.join(team[first:first + NAMES_PER_LINE])}"
            for name, team in named for first in range(0, len(team), NAMES_PER_LINE)]


async def setup(bot):
    await bot.add_cog(Misc(bot))

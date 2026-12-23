import json
import random
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash, ui
from core.bot_pages import BotPages
from core.card import Card, plain
from core.memos import MemoScreen

EMOJI_LOG_CHANNEL = 993565802030698627
QUOTE_LIMIT = 1024
TEXT_LIMIT = 2000
GROUPS_LIMIT = 3500
REACTIONS = Path("data/emoji_reactions.json")
UNKNOWN_EMOJI = "これは何だろう…？今度時間があれば調べておくね！"


class other(commands.Cog):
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
                f"**{plain(message.author.display_name)}の投稿を引用**\n"
                f"{ut.cut(message.content, QUOTE_LIMIT) or '(文章なし)'}")]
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
    async def eatit(self, ctx, emoji: Optional[str]):
        if emoji is None:
            await ctx.ask("絵文字にリアクションする", emoji=ui.text_input(
                "絵文字", placeholder="例:🍎", max_length=100))
            return
        response = self.reactions.get(emoji.strip())
        await ctx.send(response or UNKNOWN_EMOJI)
        if not response:
            await (await self.bot.find_channel(EMOJI_LOG_CHANNEL)).send(
                f"> 思惟奈のわからない絵文字があったよ。`{discord.utils.escape_markdown(emoji)}`")

    @slash.command(description="あなただけが見られるメモを、書いたり読んだりします。")
    async def memo(self, ctx):
        await self.bot.settings.ensure_user(ctx.author)
        await MemoScreen(ctx).open(ctx, ephemeral=True)

    @slash.command(name="random_group", description="ランダムなグループ分けを行えます。")
    @app_commands.describe(cou="1グループあたりの人数", role="グループ分けするロール")
    @slash.guild_only()
    async def rg(self, ctx, cou: Optional[int], role: Optional[discord.Role]):
        if cou is None:
            await ctx.ask(
                "グループ分けをする", read={"cou": slash.number(int)},
                cou=ui.text_input("1グループの人数", placeholder="例:4", max_length=5),
                role=ui.pick_input(
                    "分ける役職", discord.ui.RoleSelect, description="選ばないと、サーバーの全員を分けます",
                    required=False, default_values=[role] if role else []))
            return
        if cou < 1:
            await ctx.fail("動作に支障が出る不正な値なので、ブロックしました。(0もしくは-の人数)")
            return
        members = [member.mention for member in (role or ctx.guild.default_role).members if not member.bot]
        random.shuffle(members)
        grouped = len(members) - len(members) % cou
        card = Card("🎲 メンバーグループ", self.bot.ec)
        card.description = ut.join_within(
            (f"**グループ{number}** {'、'.join(members[first:first + cou])}\n"
             for number, first in enumerate(range(0, grouped, cou), 1)), GROUPS_LIMIT, "など")
        if members[grouped:]:
            card.add_field("余った人", "、".join(members[grouped:]))
        await card.send(ctx)


async def setup(bot):
    await bot.add_cog(other(bot))

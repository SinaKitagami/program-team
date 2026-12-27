import random
from typing import Any, cast

import discord
from discord.ext import commands

from core import ids, slash, ui
from core import util as ut
from core.card import Card, plain
from core.errors import REQUEST_ERRORS

CHANNEL_PREFIX = "sbm-"
LETTER_LIMIT = 2000
SEND_SECONDS = 30
LETTER_ID = 1000
BUTTONS_ID = 1001
GUILD_CHANNELS = (discord.TextChannel, discord.VoiceChannel, discord.StageChannel, discord.Thread)
NO_CHANNELS = "今は、ボトルメールの届け先がありません。"


def can_deliver(channel):
    if not isinstance(channel, GUILD_CHANNELS) or not channel.name.startswith(CHANNEL_PREFIX):
        return False
    allowed = channel.permissions_for(channel.guild.me)
    return allowed.view_channel and allowed.send_messages


class DecisionButton(
        discord.ui.DynamicItem[discord.ui.Button], template=r"bmail:(?P<answer>send|refuse):(?P<channel>\d+)"):
    """運営が押す承認のボタン。再起動の後も押せる"""

    def __init__(self, answer, channel_id):
        accepted = answer == "send"
        super().__init__(discord.ui.Button(
            label="承認して送る" if accepted else "送らない", custom_id=f"bmail:{answer}:{channel_id}",
            style=discord.ButtonStyle.primary if accepted else discord.ButtonStyle.secondary))
        self.accepted = accepted
        self.channel_id = channel_id

    @classmethod
    async def from_custom_id(cls, _interaction, _item, match):
        return cls(match["answer"], int(match["channel"]))

    async def interaction_check(self, interaction: Any):
        if interaction.user.id in interaction.client.team_sina:
            return True
        await ui.tell(interaction, "運営だけが操作できます。")
        return False

    @ui.reports_errors
    async def callback(self, interaction: Any):
        view, unsent = (cast(Any, ui.Layout.from_message(interaction.message, timeout=None)) for _ in range(2))
        letter = view.find_item(LETTER_ID).content
        view.find_item(BUTTONS_ID).parent.remove_item(view.find_item(BUTTONS_ID))
        if self.accepted:
            channel = interaction.client.get_channel(self.channel_id)
            if channel is None or not can_deliver(channel):
                await ui.tell(interaction, "送信予定先のチャンネルに送れません。削除されたか、権限が変わっています。")
                return
            sent = interaction.client.get_cog("BottleMail").sent
            if interaction.message.id in sent:
                await interaction.response.defer()
                return
            sent.add(interaction.message.id)
            await interaction.response.edit_message(view=view)
            try:
                await letter_card("誰かの手紙が流れ着いた…", letter, interaction.client.ec).send(channel)
            except REQUEST_ERRORS:
                sent.discard(interaction.message.id)
                await interaction.edit_original_response(view=unsent)
                raise
        else:
            await interaction.response.edit_message(view=view)
        view.children[0].add_item(discord.ui.TextDisplay(
            f"**結果:** {'送信済み' if self.accepted else '送らない'}({plain(str(interaction.user))})"))
        await interaction.edit_original_response(view=view)


def letter_card(title, letter, color, **options):
    card = Card(title, color, **options)
    card.rows.append(discord.ui.TextDisplay(letter, id=LETTER_ID))
    return card


class BottleMail(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.sent = set()

    async def cog_load(self):
        self.bot.add_dynamic_items(DecisionButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(DecisionButton)

    @slash.command(
        name="bottle-mail",
        description="どこかのサーバーにボトルメールを送ります。")
    @slash.cooldown(SEND_SECONDS)
    @slash.guild_only()
    async def b_mail(self, ctx):
        if not self._find_channels():
            await ctx.fail(NO_CHANNELS)
            return
        await self._open_letter(ctx.interaction)
        ctx.release()

    async def _open_letter(self, interaction, text=None):
        await interaction.response.send_modal(ui.Form("ボトルメールを書く", self._send, text=ui.text_input(
            "手紙", description="運営が確認したあと、どこかのサーバーに流れ着きます", default=text, is_long=True,
            max_length=LETTER_LIMIT)))

    def _find_channels(self):
        return [channel for channel in self.bot.get_all_channels() if can_deliver(channel)]

    async def _send(self, interaction, text):
        slash.start_cooldown(self.b_mail, interaction)
        channels = self._find_channels()
        if not channels:
            await ui.ask_again(interaction, NO_CHANNELS, lambda pressed: self._open_letter(pressed, text))
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        text = ut.plain_mentions(text, interaction.guild)
        await self._request(interaction, text, random.choice(channels))
        await ui.tell(interaction, "手紙を海に流しました。運営が確認したあと、どこかのサーバーに届きます。", color=ui.COLOR)

    async def _request(self, interaction, text, channel):
        guild = interaction.guild
        card = letter_card("ボトルメールリクエスト", text, self.bot.ec, icon=ut.icon_url(interaction.user))
        card.add_field("書いた人", f"{plain(str(interaction.user))}({interaction.user.id})")
        card.add_field("書いた人のサーバー", f"{plain(guild.name)}({guild.id})")
        card.add_field(
            "送信予定先", f"{plain(channel.name)}({channel.id}) in {plain(channel.guild.name)}({channel.guild.id})")
        buttons: list[Any] = [DecisionButton(answer, channel.id) for answer in ("send", "refuse")]
        card.rows.append(discord.ui.ActionRow(*buttons, id=BUTTONS_ID))
        await card.send(await self.bot.find_channel(ids.BOTTLE_MAIL_LOG))


async def setup(bot):
    await bot.add_cog(BottleMail(bot))

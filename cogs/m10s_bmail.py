import asyncio
import random

import discord
from discord.ext import commands

import m10s_util as ut
from core.ui import reports_errors

LOG_CHANNEL = 1206643710788632606
CHANNEL_PREFIX = "sbm-"
ANSWER_SECONDS = 30


def can_deliver(channel):
    if not isinstance(channel, discord.abc.Messageable) or not channel.name.startswith(CHANNEL_PREFIX):
        return False
    allowed = channel.permissions_for(channel.guild.me)
    return allowed.view_channel and allowed.send_messages and allowed.embed_links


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

    async def interaction_check(self, interaction):
        if interaction.user.id in interaction.client.team_sina:
            return True
        await interaction.response.send_message("運営だけが操作できます。", ephemeral=True)
        return False

    @reports_errors
    async def callback(self, interaction):
        bot = interaction.client
        embed = interaction.message.embeds[0]
        if self.accepted:
            channel = bot.get_channel(self.channel_id)
            if channel is None or not can_deliver(channel):
                await interaction.response.send_message(
                    "送信予定先のチャンネルに送れません。消されたか、権限が変わっています。", ephemeral=True)
                return
            await interaction.response.edit_message(view=None)
            await channel.send(embed=ut.getEmbed("誰かの手紙が流れ着いた…", embed.description, bot.ec))
        else:
            await interaction.response.edit_message(view=None)
        embed.add_field(name="結果", value=f"{'送信済み' if self.accepted else '送らない'}({interaction.user})")
        await interaction.edit_original_response(embed=embed)


class m10s_bmail(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(DecisionButton)

    async def cog_unload(self):
        self.bot.remove_dynamic_items(DecisionButton)

    @commands.hybrid_command(
        name="bottle-mail", aliases=["b-mail", "bm"],
        description="ボトルメールをどこかのサーバーに送ることができます。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def b_mail(self, ctx):
        channels = [channel for channel in self.bot.get_all_channels() if can_deliver(channel)]
        if not channels:
            await ctx.send("今は、ボトルメールの届け先がありません。", ephemeral=True)
            return
        await ctx.send("DMをご確認ください。", ephemeral=True)
        try:
            dm = await ut.opendm(ctx.author)
            letter = await ut.wait_message_return(
                ctx, "送信するメッセージをここに入力してください。", dm, ANSWER_SECONDS)
        except discord.Forbidden:
            await ctx.send("DMを送れませんでした。DMを受け取れる設定にしてから、もう一度お試しください。", ephemeral=True)
        except asyncio.TimeoutError:
            await dm.send("手紙とボトルはどこかへ消えてしまった…")
        else:
            await self._request(ctx, letter.clean_content, random.choice(channels))

    async def _request(self, ctx, text, channel):
        embed = ut.getEmbed(
            "ボトルメールリクエスト", text, self.bot.ec, "送信予定先",
            f"{channel.name}({channel.id}) in {channel.guild.name}({channel.guild.id})")
        embed.set_author(name=f"{ctx.author}({ctx.author.id})", icon_url=ut.icon_url(ctx.author))
        embed.set_footer(
            text=f"{ctx.guild}({ctx.guild.id})",
            icon_url=ctx.guild.icon.replace(static_format="png").url if ctx.guild.icon else None)
        view = discord.ui.View(timeout=None)
        for answer in ("send", "refuse"):
            view.add_item(DecisionButton(answer, channel.id))
        await (await self.bot.find_channel(LOG_CHANNEL)).send(embed=embed, view=view)


async def setup(bot):
    await bot.add_cog(m10s_bmail(bot))

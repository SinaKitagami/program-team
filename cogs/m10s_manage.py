import re
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash, ui

NOTICE_SECONDS = 15


class manage(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(
        name="create_role_emoji",
        description="画像から、指定した役職の人だけが使える絵文字を追加します。")
    @app_commands.describe(
        name="絵文字の名前", image="絵文字にする画像",
        roles="絵文字を使える役職(メンションかIDを空白で区切る。省略するとだれでも使える)")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app_commands.default_permissions(manage_emojis=True)
    @slash.guild_only()
    @app_commands.checks.has_permissions(manage_emojis=True)
    @app_commands.checks.bot_has_permissions(manage_emojis=True, create_expressions=True)
    async def cemojiorole(
            self, ctx, name: Optional[str], image: Optional[discord.Attachment], *, roles: Optional[str] = None):
        if name is None or image is None:
            chosen = [ctx.guild.get_role(int(number)) for number in re.findall(r"\d{1,20}", roles or "")]
            inputs = {
                "name": ui.text_input(
                    "絵文字の名前", description="半角の英数字と_で2文字以上", default=name and name[:32], max_length=32),
                "roles": ui.pick_input(
                    "使える役職", discord.ui.RoleSelect, description="選ばないと、だれでも使えます", required=False,
                    max_values=ui.SELECT_LIMIT, default_values=[role for role in chosen if role][:ui.SELECT_LIMIT])}
            if image is None:
                inputs["image"] = ui.file_input("画像", "image")
            await ctx.ask(
                "絵文字を追加する", read={"roles": lambda _, picked: " ".join(role.mention for role in picked)},
                given={"image": image} if image else None, **inputs)
            return
        allowed = []
        for word in (roles or "").split():
            match = re.fullmatch(r"<@&(\d+)>|(\d+)", word)
            role = match and ctx.guild.get_role(int(match[1] or match[2]))
            if role is None:
                await ctx.fail(f"`{discord.utils.escape_markdown(word)}`という役職が見つかりません。")
                return
            allowed.append(role)
        try:
            await ctx.guild.create_custom_emoji(name=name, image=await image.read(), roles=allowed)
        except discord.HTTPException as error:
            await ctx.fail(f"絵文字を追加できませんでした。({error.text})")
            return
        await ctx.send(await ctx._("created-text"))

    @slash.command(description="メッセージ一括削除を行います。")
    @app_commands.describe(msgcount="削除する件数")
    @app_commands.checks.cooldown(1, 15, key=lambda interaction: interaction.guild_id)
    @slash.guild_only()
    async def delmsgs(self, ctx, msgcount: Optional[int]):
        can_manage = ctx.channel.permissions_for(ctx.author).manage_messages or ctx.author.id == ut.CREATOR_ID
        if not can_manage or not ctx.channel.permissions_for(ctx.guild.me).manage_messages:
            await ctx.fail("あなたか私に「メッセージの管理」の権限がありません。")
            return
        if msgcount is None:
            await ctx.ask("メッセージを一括で削除する", read={"msgcount": slash.number(int)}, msgcount=ui.text_input(
                "削除する件数", description="このチャンネルの新しいものから削除し、元に戻せません", placeholder="例:10",
                max_length=5))
            return
        await ctx.defer(ephemeral=True)
        deleted = await ctx.channel.purge(limit=msgcount)
        await ctx.send(await ctx._("delmsgs-del", len(deleted)), ephemeral=True, delete_after=NOTICE_SECONDS)


async def setup(bot):
    await bot.add_cog(manage(bot))

import re
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut

NOTICE_SECONDS = 15


class manage(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(
        name="create_role_emoji", aliases=["cemojiorole"],
        description="画像から、指定した役職の人だけが使える絵文字を追加します。")
    @app_commands.describe(
        name="絵文字の名前", image="絵文字にする画像",
        roles="絵文字を使える役職(メンションかIDを空白で区切る。省略するとだれでも使える)")
    @app_commands.allowed_contexts(guilds=True, dms=False, private_channels=False)
    @app_commands.default_permissions(manage_emojis=True)
    @commands.guild_only()
    @commands.has_permissions(manage_emojis=True)
    @commands.bot_has_permissions(manage_emojis=True)
    @app_commands.checks.has_permissions(manage_emojis=True)
    @app_commands.checks.bot_has_permissions(manage_emojis=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def cemojiorole(self, ctx, name: str, image: discord.Attachment, *, roles: Optional[str] = None):
        allowed = []
        for word in (roles or "").split():
            match = re.fullmatch(r"<@&(\d+)>|(\d+)", word)
            role = match and ctx.guild.get_role(int(match[1] or match[2]))
            if role is None:
                await ctx.send(
                    f"> 絵文字の追加\n　`{discord.utils.escape_markdown(word)}`という役職が見つかりません。",
                    ephemeral=True)
                return
            allowed.append(role)
        try:
            await ctx.guild.create_custom_emoji(name=name, image=await image.read(), roles=allowed)
        except discord.HTTPException as error:
            await ctx.send(f"> 絵文字の追加\n　絵文字を追加できませんでした。({error.text})", ephemeral=True)
            return
        await ctx.send(await ctx._("created-text"))

    @commands.hybrid_command(
        aliases=["メッセージ一括削除", "次の件数分、メッセージを消して"], description="メッセージ一括削除を行います。")
    @app_commands.describe(msgcount="削除する件数")
    @commands.cooldown(1, 15, type=commands.BucketType.guild)
    @app_commands.checks.cooldown(1, 15, key=lambda interaction: interaction.guild_id)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def delmsgs(self, ctx, msgcount: int):
        can_manage = ctx.channel.permissions_for(ctx.author).manage_messages or ctx.author.id == ut.CREATOR_ID
        if not can_manage or not ctx.channel.permissions_for(ctx.guild.me).manage_messages:
            await ctx.send("> メッセージ一括削除\n　あなたか私に権限がありません！", ephemeral=True)
            return
        async with ctx.typing(ephemeral=True):
            await ut.delete_call(ctx)
            deleted = await ctx.channel.purge(limit=msgcount)
        await ctx.send(await ctx._("delmsgs-del", len(deleted)), ephemeral=True, delete_after=NOTICE_SECONDS)


async def setup(bot):
    await bot.add_cog(manage(bot))

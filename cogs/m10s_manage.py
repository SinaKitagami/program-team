# -*- coding: utf-8 -*-

from typing import Optional
import re

import discord
from discord.ext import commands

from discord import app_commands

import m10s_util as ut


class manage(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(name="create_role_emoji", aliases=["cemojiorole"], description="画像から、指定した役職の人だけが使える絵文字を追加します。")
    @app_commands.describe(name="絵文字の名前")
    @app_commands.describe(image="絵文字にする画像")
    @app_commands.describe(roles="絵文字を使える役職(メンションかIDを空白で区切る。省略するとだれでも使える)")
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
        role_list = []
        for token in (roles or "").split():
            m = re.fullmatch(r"<@&(\d+)>|(\d+)", token)
            role = ctx.guild.get_role(int(m.group(1) or m.group(2))) if m else None
            if role is None:
                await ctx.send(f"> 絵文字の追加\n　`{discord.utils.escape_markdown(token)}`という役職が見つかりません。", ephemeral=True)
                return
            role_list.append(role)
        try:
            await ctx.guild.create_custom_emoji(name=name, image=await image.read(), roles=role_list)
        except discord.HTTPException as e:
            # 名前に使えない文字・画像の大きさ・絵文字の枠の上限などは Discord が判定する
            await ctx.send(f"> 絵文字の追加\n　絵文字を追加できませんでした。({e.text})", ephemeral=True)
            return
        await ctx.send(await ctx._("created-text"))


    @commands.hybrid_command(aliases=["メッセージ一括削除", "次の件数分、メッセージを消して"], description="メッセージ一括削除を行います。")
    @app_commands.describe(msgcount="削除する件数")
    @commands.cooldown(1, 15, type=commands.BucketType.guild)
    @app_commands.checks.cooldown(1, 15, key=lambda i: (i.guild_id))
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    @commands.guild_only()
    async def delmsgs(self, ctx:commands.Context, msgcount:int):
        if ctx.channel.permissions_for(ctx.guild.me).manage_messages and (ctx.channel.permissions_for(ctx.author).manage_messages or ctx.author.id == 404243934210949120):
            await ctx.defer(ephemeral=True)
            async with ctx.message.channel.typing():
                if not ctx.interaction:
                    dmc = ctx.message
                    await dmc.delete()
                dr = await ctx.channel.purge(limit=int(msgcount))
            await ctx.send(await ctx._("delmsgs-del", len(dr)), ephemeral=True, delete_after=15)
        else:
            await ctx.send("> メッセージ一括削除\n　あなたか私に権限がありません！", ephemeral=True)


async def setup(bot):
    await bot.add_cog(manage(bot))

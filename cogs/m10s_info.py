from typing import Optional

import discord
from discord.ext import commands

import m10s_util as ut


class info(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command(name="dguild", hidden=True)
    @ut.is_team_sina()
    @ut.runnable_check()
    async def serverinfo(self, ctx, sid: Optional[str] = None):
        guild = ctx.guild
        if sid is not None:
            guild = self.bot.get_guild(int(sid)) if sid.isdecimal() else None
        if guild is None:
            await ctx.send("そのサーバーに思惟奈ちゃんがいるかどうか確認してください。")
            return
        embed = discord.Embed(title=await ctx._("serverinfo-name"), description=guild.name, color=self.bot.ec)
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.replace(static_format="png"))
        for key, value in await self._guild_fields(ctx, guild):
            embed.add_field(name=await ctx._(key), value=value)
        await ctx.send(embed=embed)

    async def _guild_fields(self, ctx, guild):
        tier = guild.premium_tier
        bots = sum(member.bot for member in guild.members)
        fields = [
            ("serverinfo-role", len(guild.roles)),
            ("serverinfo-emoji", len(guild.emojis)),
            ("serverinfo-member", f"{len(guild.members)}(bot:{bots}/user:{len(guild.members) - bots})"),
            ("serverinfo-channel",
             f"{await ctx._('serverinfo-text')}:{len(guild.text_channels)}\n"
             f"{await ctx._('serverinfo-voice')}:{len(guild.voice_channels)}"),
            ("serverinfo-id", guild.id),
            ("serverinfo-owner", guild.owner.name if guild.owner else guild.owner_id),
            ("serverinfo-create", ut.date_text(guild.created_at)),
        ]
        roles = ",".join(role.name for role in guild.roles)
        if len(roles) <= 1000:
            fields.append(("serverinfo-roles", roles))
        fields += [
            ("serverinfo-nitroboost", await ctx._("serverinfo-nitroboost-val", tier)),
            ("serverinfo-nitroboost-can-title", await ctx._(f"serverinfo-nitroboost-can-{tier}")),
        ]
        if guild.system_channel:
            flags = guild.system_channel_flags
            fields += [
                ("serverinfo-sysch", guild.system_channel),
                ("serverinfo-sysch-welcome", flags.join_notifications),
                ("serverinfo-sysch-boost", flags.premium_subscriptions),
            ]
        if guild.afk_channel:
            fields += [
                ("serverinfo-afkch", guild.afk_channel.name),
                ("serverinfo-afktimeout", guild.afk_timeout / 60),
            ]
        return fields

    @commands.hybrid_command(name="team_sina-chan", description="チーム☆思惟奈ちゃんメンバーを表示します。")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def view_teammember(self, ctx):
        async with ctx.typing():
            members = [await self.bot.find_user(user_id) for user_id in self.bot.team_sina]
        names = "\n".join(member.name for member in members if member)
        await ctx.send(embed=ut.getEmbed(await ctx._("team_sina-chan"), names))


async def setup(bot):
    await bot.add_cog(info(bot))

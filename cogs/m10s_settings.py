import random
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut
from core import slash, ui
from core.server_settings import ServerSettings
from core.user_settings import UserSettings


class settings(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    setting_cmds = slash.Group(name="settings")

    @setting_cmds.command(description="このサーバーでの思惟奈ちゃんの設定を、確認したり変えたりします。")
    @slash.guild_only()
    async def server(self, ctx):
        if await self.bot.settings.guilds.get(ctx.guild.id) is None:
            await self.bot.settings.create_guild(
                ctx.guild.id, await self.bot.translate_handler.get_lang_by_guild(ctx.guild))
        await ServerSettings(ctx).open(ctx, ephemeral=True)

    @setting_cmds.command(description="言語やグローバルチャットの名前など、あなたの設定を確認したり変えたりします。")
    async def me(self, ctx):
        await UserSettings(ctx).open(ctx, ephemeral=True)

    @slash.command(description="このサーバーの独自コマンドを使います。")
    @app_commands.describe(name="コマンド名")
    @slash.guild_only()
    async def server_command(self, ctx, name: Optional[str]):
        guild = await self.bot.settings.guilds.get(ctx.guild.id)
        if "scom" in guild["lockcom"]:
            await ctx.fail("このサーバーでは、独自コマンドが無効になっています。")
        elif name is None:
            options = [
                discord.SelectOption(label=name, description=ut.cut((command["guide"] or "").strip(), 100) or None)
                for name, command in guild["commands"].items() if name.strip() and len(name) <= 100]
            if options:
                await ctx.ask("独自コマンドを使う", name=ui.split_inputs("コマンド", options, count=5))
            else:
                await ctx.fail("このサーバーには、独自コマンドがまだありません。")
        elif name not in guild["commands"]:
            await ctx.fail(await ctx._("scmd-help-notfound"))
        else:
            await ctx.send(await self._custom_reply(ctx, guild["commands"][name]))

    @server_command.autocomplete("name")
    async def _complete_command(self, interaction, current):
        return ut.choices((await self.bot.settings.guilds.get(interaction.guild_id))["commands"], current)

    async def _custom_reply(self, ctx, command):
        if command["mode"] == "random":
            return random.choice(command["rep"])
        if command["mode"] == "one":
            return command["rep"]
        role = ctx.guild.get_role(command["rep"])
        if role is None:
            return await ctx._("scmd-notfound-role")
        if role >= ctx.author.top_role:
            return await ctx._("scmd-notrole")
        if role in ctx.author.roles:
            await ctx.author.remove_roles(role)
            return await ctx._("scmd-delrole")
        await ctx.author.add_roles(role)
        return await ctx._("scmd-addrole")


async def setup(bot):
    await bot.add_cog(settings(bot))

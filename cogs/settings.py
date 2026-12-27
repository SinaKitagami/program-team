import random

import discord
from discord import app_commands
from discord.ext import commands

from core import slash, ui
from core import util as ut
from core.server_settings import ServerSettings
from core.user_settings import UserSettings

MESSAGE_LIMIT = 2000


class Settings(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    setting_cmds = slash.Group(name="settings", description="サーバーやあなたの設定を確認したり変えたりします。")

    @setting_cmds.command(description="このサーバーでの思惟奈ちゃんの設定を、確認したり変えたりします。")
    @slash.guild_only()
    async def server(self, ctx):
        await self.bot.settings.ensure_guild(ctx.guild.id)
        await ServerSettings(ctx).open(ctx, ephemeral=True)

    @setting_cmds.command(description="レベルカードやグローバルチャットの名前など、あなたの設定を確認したり変えたりします。")
    async def me(self, ctx):
        await UserSettings(ctx).open(ctx, ephemeral=True)

    @slash.command(description="このサーバーの独自コマンドを使います。")
    @app_commands.describe(name="コマンド名")
    @slash.guild_only()
    async def server_command(self, ctx, name: str | None):
        guild = await self.bot.settings.ensure_guild(ctx.guild.id)
        if "scom" in guild["lockcom"]:
            await ctx.fail("このサーバーでは、独自コマンドが無効になっています。")
        elif name is None:
            options = [
                discord.SelectOption(label=name, description=ut.cut((command.get("guide") or "").strip(), 100) or None)
                for name, command in guild["commands"].items() if name.strip() and len(name) <= 100]
            if options:
                await ctx.ask("独自コマンドを使う", name=ui.split_inputs("コマンド", options, count=5))
            else:
                await ctx.fail("このサーバーには、独自コマンドがまだありません。")
        elif name not in guild["commands"]:
            await ctx.fail("その名前の独自コマンドはありません。")
        else:
            await self._reply(ctx, guild["commands"][name])

    @server_command.autocomplete("name")
    async def _complete_command(self, interaction, current):
        return ut.choices((await self.bot.settings.ensure_guild(interaction.guild_id))["commands"], current)

    async def _reply(self, ctx, command):
        if command["mode"] != "role":
            saved = command["rep"] if command["mode"] == "random" else [command["rep"]]
            replies = [text for text in saved if text.strip()]
            text = random.choice(replies) if replies else ""
            if len(text) > MESSAGE_LIMIT:
                await ctx.send(view=ui.note(text))
            elif text:
                await ctx.send(text)
            else:
                await ctx.fail("この独自コマンドには、返す文章がありません。サーバーの管理者に知らせてください。")
            return
        role = ctx.guild.get_role(command["rep"])
        if role is None:
            await ctx.fail("このコマンドで付与する役職は、もう削除されています。サーバーの管理者に知らせてください。")
        elif role >= ctx.author.top_role:
            await ctx.fail(f"{role.mention}は、あなたの一番上の役職と同じか上の位置にあるため、付与や解除ができません。")
        else:
            await self._toggle_role(ctx, role)

    @staticmethod
    async def _toggle_role(ctx, role):
        has_role = role in ctx.author.roles
        try:
            if has_role:
                await ctx.author.remove_roles(role)
            else:
                await ctx.author.add_roles(role)
        except discord.Forbidden:
            await ctx.fail(
                f"思惟奈ちゃんの権限が足りないため、{role.mention}の付与や解除ができませんでした。思惟奈ちゃんに「ロールの管理」の権限があるか、"
                "思惟奈ちゃんの役職がその役職より上にあるかを、サーバーの管理者に確認してもらってください。")
            return
        await ctx.send("役職を外しました。" if has_role else "役職を付与しました。")


async def setup(bot):
    await bot.add_cog(Settings(bot))

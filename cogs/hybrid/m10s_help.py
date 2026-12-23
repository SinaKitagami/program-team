import json

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut

BADGES = """🌠:チーム☆思惟奈ちゃんメンバー
💠:認証済みアカウント
🔗パートナーサーバーオーナー
🔧:グローバルチャットモデレーター
🌟:スターユーザー(アカウント作成日制限を受けないユーザー)
🔔:アルファテスター(一部機能の先行体験)
🎫:有料支援者バッジ"""


def describe(command):
    aliases = "`,`".join(command.aliases) or "なし"
    return {
        "type": int(isinstance(command, commands.HybridGroup)),
        "title": f"{command.name}について",
        "description": command.description,
        "call": {
            "main": command.name,
            "aliases": f"`{aliases}`",
            "args": [f"引数:{parameter}" for parameter in command.clean_params.values()],
        },
        "group": command.full_parent_name,
        "only_prefix": not isinstance(command, (commands.HybridGroup, commands.HybridCommand)),
    }


class bot_help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        bot.remove_command("help")

    @commands.hybrid_command(description="Botのヘルプを表示します。")
    @app_commands.describe(rcmd="詳細表示するコマンド")
    @commands.bot_has_permissions(embed_links=True, external_emojis=True, add_reactions=True)
    @app_commands.checks.bot_has_permissions(embed_links=True, external_emojis=True, add_reactions=True)
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def help(self, ctx, rcmd: str = None):
        embed = discord.Embed(
            title="思惟奈ちゃんの使い方", color=self.bot.ec,
            description="基本的に、`/`を入力すると出てくる候補にあるコマンドのうち、"
                        "思惟奈ちゃんのアイコンが表示されている物がすべてです。")
        embed.add_field(name="グローバルチャットのバッジ", value=BADGES)
        embed.add_field(name="思惟奈ちゃんサポートサーバー", value="https://discord.gg/VuutxFDens", inline=False)
        embed.add_field(name="思惟奈ちゃんを支援する", value="https://linktr.ee/sina_chan", inline=False)
        await ctx.send(embed=embed)

    @commands.command(hidden=True)
    @commands.is_owner()
    async def help_generate(self, ctx):
        helps = {
            command.qualified_name: describe(command) for command in self.bot.walk_commands()
            if isinstance(command, commands.HybridGroup) or not isinstance(command, commands.Group)}
        with open("nhelp.json", mode="w") as f:
            json.dump(helps, f)


async def setup(bot):
    await bot.add_cog(bot_help(bot))

import discord
from discord import app_commands
from discord.ext import commands

from core import slash

BADGES = """🌠:チーム☆思惟奈ちゃんメンバー
💠:認証済みアカウント
🔗パートナーサーバーオーナー
🔧:グローバルチャットモデレーター
🌟:スターユーザー(アカウント作成日制限を受けないユーザー)
🔔:アルファテスター(一部機能の先行体験)
🎫:有料支援者バッジ"""


class bot_help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(description="Botのヘルプを表示します。")
    @app_commands.describe(rcmd="詳細表示するコマンド")
    @app_commands.checks.bot_has_permissions(embed_links=True, external_emojis=True, add_reactions=True)
    async def help(self, ctx, rcmd: str = None):
        embed = discord.Embed(
            title="思惟奈ちゃんの使い方", color=self.bot.ec,
            description="基本的に、`/`を入力すると出てくる候補にあるコマンドのうち、"
                        "思惟奈ちゃんのアイコンが表示されている物がすべてです。")
        embed.add_field(name="グローバルチャットのバッジ", value=BADGES)
        embed.add_field(name="思惟奈ちゃんサポートサーバー", value="https://discord.gg/VuutxFDens", inline=False)
        embed.add_field(name="思惟奈ちゃんを支援する", value="https://linktr.ee/sina_chan", inline=False)
        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(bot_help(bot))

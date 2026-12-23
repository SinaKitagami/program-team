from discord import app_commands
from discord.ext import commands

from core import slash
from core.card import Card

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
        card = Card("思惟奈ちゃんの使い方", self.bot.ec)
        card.description = (
            "基本的に、`/`を入力すると出てくる候補にあるコマンドのうち、"
            "思惟奈ちゃんのアイコンが表示されている物がすべてです。")
        card.add_field("思惟奈ちゃんサポートサーバー", "https://discord.gg/VuutxFDens")
        card.add_field("思惟奈ちゃんを支援する", "https://linktr.ee/sina_chan")
        card.add_fold("グローバルチャットのバッジ", BADGES)
        await card.send(ctx)


async def setup(bot):
    await bot.add_cog(bot_help(bot))

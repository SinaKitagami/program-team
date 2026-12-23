from discord import app_commands

from core import ui
from core.card import Card

HIDDEN = {"manage"}
CATEGORIES = (
    ("music", "🎵 音楽", "VCでの音楽の再生", ("music",)),
    ("info", "🔍 情報と検索", "ユーザーやサーバーの情報、ニュースなどの検索", (
        "information", "search", "device_status", "online_status", "onlinenotif")),
    ("gchat", "🌐 グローバルチャット", "ほかのサーバーとの会話", ("global_chat", "bottle-mail")),
    ("level", "📈 レベル", "発言で上がるレベルと、レベルに応じた役職", ("level", "level_reward", "level_edit", "levels")),
    ("play", "🎮 遊び", "ゲームやおみくじ", (
        "game", "jyanken", "fortune", "random_number", "emoji_reaction", "return_text", "symmetry",
        "mark_as_spoiler_each_char")),
    ("tools", "🧰 便利な機能", "アンケートやリマインダー、メモなど", (
        "poll", "remainder", "memo", "quote", "create_random_group", "server_command")),
    ("server", "⚙️ サーバーの管理", "役職パネルや認証、ログなどの設定", (
        "settings", "comlock", "rolepanel", "authsetting", "delmsgs", "create_role_emoji", "shortcut", "hashtag",
        "playing_roles", "activity_role_setting", "rnotify", "rtopic")),
    ("about", "🤖 思惟奈ちゃんについて", "Botの情報や利用規約、お問い合わせ", (
        "help", "botinfo", "ping", "support_server", "invite", "team_sina-chan", "partners", "credit", "features",
        "sync_metadata", "tos_guide", "how_to_remove_my_data")),
)
LINKS = (
    ("サポートサーバー", "https://discord.gg/VuutxFDens"),
    ("思惟奈ちゃんを支援する", "https://linktr.ee/sina_chan"),
)
BADGES = """🌠:チーム☆思惟奈ちゃんメンバー
💠:認証済みアカウント
🔗パートナーサーバーオーナー
🔧:グローバルチャットモデレーター
🌟:スターユーザー(アカウント作成日制限を受けないユーザー)
🔔:アルファテスター(一部機能の先行体験)
🎫:有料支援者バッジ"""


def all_commands(bot):
    """案内できるコマンドを「music play」のような名前で引ける辞書"""
    return {
        command.qualified_name: command for command in bot.tree.walk_commands()
        if isinstance(command, app_commands.Command) and command.qualified_name not in HIDDEN}


class HelpPages:
    """使い方と、種類ごとのコマンドの一覧"""

    def __init__(self, bot):
        self.bot = bot

    async def send(self, ctx):
        pages = [ui.Page("home", "はじめに", "使い方の案内", self._home)]
        pages += [
            ui.Page(value, label, description, lambda label=label, names=names: self._category(label, names))
            for value, label, description, names in CATEGORIES]
        await ui.PageMenu(ctx.author, pages).send(ctx)

    async def _home(self):
        card = Card("思惟奈ちゃんの使い方", self.bot.ec, icon=self.bot.user.display_avatar.url)
        card.description = (
            "`/`を入力すると、使えるコマンドの候補が出ます。\n"
            "下のメニューで種類を選ぶと、コマンドの一覧を見られます。")
        for _value, label, description, _names in CATEGORIES:
            card.add_field(label, description)
        card.add_fold("グローバルチャットのバッジ", BADGES)
        for label, url in LINKS:
            card.add_link(label, url)
        return card.container()

    async def _category(self, label, names):
        card = Card(label, self.bot.ec)
        lines = [
            f"**/{name}**\n-# {command.description}" for name, command in all_commands(self.bot).items()
            if name.split()[0] in names]
        card.description = "\n".join(lines)
        return card.container()


def command_card(bot, command):
    """1つのコマンドの説明と、入力する項目"""
    card = Card(f"/{command.qualified_name}", bot.ec)
    card.description = command.description
    for parameter in command.parameters:
        name = f"{parameter.display_name}{'' if parameter.required else '(省略できます)'}"
        card.add_field(name, parameter.description if parameter.description != "…" else "(説明なし)")
    return card

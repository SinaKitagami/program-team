from discord import app_commands

from core import ids, ui
from core import util as ut
from core.card import Card

HIDDEN = {"manage"}
CATEGORIES = (
    ("music", "🎵 音楽", "ボイスチャンネルでの音楽の再生", ("music",)),
    ("info", "🔍 情報と検索", "ユーザーやサーバーの情報、ニュースなどの検索", ("information", "search")),
    ("gchat", "🌐 グローバルチャット", "ほかのサーバーとの会話", ("global_chat", "bottle-mail")),
    ("level", "📈 レベル", "発言で上がるレベルと、レベルに応じた役職", ("level", "level_manage", "mee6_levels")),
    ("play", "🎮 遊び", "ゲームやおみくじ", ("fortune", "game", "emoji_reaction", "symmetry", "spoiler", "random_group")),
    ("tools", "🧰 便利な機能", "アンケートやリマインダー、メモなど", ("poll", "reminder", "memo", "server_command")),
    ("server", "⚙️ 設定と管理", "サーバーとあなたの設定、役職パネルや認証など", (
        "settings", "rolepanel", "authsetting", "delmsgs", "create_role_emoji", "shortcut")),
    ("about", "🤖 思惟奈ちゃんについて", "Botの情報や利用規約、お問い合わせ", (
        "help", "botinfo", "invite", "tos_guide", "how_to_remove_my_data")),
)
MENUS = (
    ("引用する", "その投稿を引用して、文章と一緒に投稿する"),
    ("メッセージの情報", "投稿の送信者や時間、グローバルチャットの投稿ならその送信者を見る"),
    ("スポイラーを外す", "隠された文章を、自分だけに表示する"),
)
LINKS = (
    ("サポートサーバー", ids.SUPPORT_SERVER),
    ("思惟奈ちゃんを支援する", "https://linktr.ee/sina_chan"),
)
BADGES = """🌠:チーム☆思惟奈ちゃんメンバー
💠:認証済みアカウント
🔗:パートナーサーバーオーナー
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
        pages.append(ui.Page("moved", "🔀 名前の変わったコマンド", "以前のコマンドが、今はどこにあるか", self._moved))
        await ui.PageMenu(ctx.author, pages).open(ctx)

    async def _home(self):
        card = Card("思惟奈ちゃんの使い方", self.bot.ec, icon=self.bot.user.display_avatar.url)
        card.description = (
            "`/`を入力すると、使えるコマンドの候補が出ます。\n"
            "下のメニューで種類を選ぶと、コマンドの一覧を見られます。")
        for _value, label, description, _names in CATEGORIES:
            card.add_field(label, description)
        card.add_fold("投稿を右クリックして使う機能", "\n".join(f"**{name}** {text}" for name, text in MENUS))
        card.add_fold("グローバルチャットのバッジ", BADGES)
        for label, url in LINKS:
            card.add_link(label, url)
        return card.container()

    async def _category(self, label, names):
        card = Card(label, self.bot.ec)
        lines = [
            f"{self.bot.mention(command)}\n-# {command.description}" for name, command in all_commands(self.bot).items()
            if name.split()[0] in names]
        card.description = "\n".join(lines)
        return card.container()

    async def _moved(self):
        card = Card("🔀 名前の変わったコマンド", self.bot.ec)
        card.description = "以前のコマンドの機能は、次のコマンドに移りました。"
        olds = {}
        for old, new in ut.MOVED.items():
            olds.setdefault(new, []).append(old)
        commands = all_commands(self.bot)
        for new, names in olds.items():
            title = f"/{new}" if new in commands else f"投稿の右クリックの「{new}」"
            card.add_fold(title, "、".join(f"`/{name}`" for name in names))
        return card.container()


def command_card(bot, command):
    """1つのコマンドの説明と、入力する項目"""
    card = Card(f"/{command.qualified_name}", bot.ec)
    card.description = f"{bot.mention(command)}\n{command.description}"
    for parameter in command.parameters:
        name = f"{parameter.display_name}{'' if parameter.required else '(省略できます)'}"
        card.add_field(name, parameter.description if parameter.description != "…" else "(説明なし)")
    return card

import math
import platform

import discord
import psutil

from core import ids, ui
from core import util as ut
from core.card import Card, plain

GB = 1_000_000_000
PARTNERS_LIMIT = 3500
MAX_PARTNERS = 30


class BotPages:
    """/botinfoの画面"""

    def __init__(self, ctx):
        self.ctx = ctx
        self.bot = ctx.bot
        self.for_team = ctx.author.id in self.bot.team_sina

    async def send(self):
        await ui.PageMenu(self.ctx.author, [
            ui.Page("bot", "Botの状態", "サーバー数や応答時間", self._status),
            ui.Page("team", "開発に関わる人", "チーム☆思惟奈ちゃんと、協力した人", self._team, ("team_sina-chan", "credit")),
            ui.Page("partners", "パートナー", "思惟奈ちゃんのパートナー", self._partners, ("partners",)),
        ]).open(self.ctx, ephemeral=self.for_team)

    async def _status(self):
        bot, guild = self.bot, self.ctx.guild
        minutes = int((discord.utils.utcnow() - bot.StartTime).total_seconds()) // 60
        card = Card(bot.user.display_name, bot.ec, icon=bot.user.display_avatar.url)
        card.add_field("入っているサーバー", len(bot.guilds))
        card.add_field("Discordへの応答時間", f"{bot.latency * 1000:.0f}ms" if math.isfinite(bot.latency) else "計測中")
        card.add_field("稼働時間", f"{minutes // 1440}日{minutes // 60 % 24}時間{minutes % 60}分")
        card.add_field("起動した時間", discord.utils.format_dt(bot.StartTime, "f"))
        card.add_fold("シャード", "\n".join((
            f"**シャード内ユーザー数:** {len(bot.users)}",
            f"**シャード内チャンネル数:** {sum(1 for _ in bot.get_all_channels())}",
            f"**このサーバーのシャード番号:** {guild.shard_id if guild else 0}(全{bot.shard_count}個)")))
        if self.for_team:
            card.add_fold(
                "サーバーの環境", await self._machine(), "チーム☆思惟奈ちゃんのメンバーだけに表示しています。")
        card.add_link("サポートサーバー", ids.SUPPORT_SERVER)
        return card.container()

    async def _machine(self):
        memory = psutil.virtual_memory()
        return "\n".join((
            f"**Pythonのバージョン:** {platform.python_version()}",
            f"**プロセッサ:** {platform.processor() or platform.machine()}",
            f"**OS:** {platform.system()} {platform.release()}({platform.version()})",
            f"**メモリの容量:** {memory.total / GB:.1f}GB",
            f"**使用量:** {memory.used / GB:.1f}GB({memory.percent:.1f}%)",
            f"**空き容量:** {memory.available / GB:.1f}GB({100 - memory.percent:.1f}%)"))

    async def _team(self):
        members = [await self.bot.find_user(user_id) for user_id in self.bot.team_sina]
        card = Card("🌠チーム☆思惟奈ちゃん", self.bot.ec)
        card.description = "\n".join(plain(member.name) for member in members if member)
        card.add_fold(
            "開発に協力した人",
            "\nアイコン:しおさばさん\n開発:チーム☆思惟奈ちゃん\nレベルカード背景:```kazuta123#3334\nおあず#2034\n"
            "tomohiro0405#1342\n【紫眼の白龍】氷雪氷河#7330\n雪銀　翔#3708```")
        return card.container()

    async def _partners(self):
        card = Card("思惟奈ちゃんのパートナー", self.bot.ec)
        card.description = "名前を押すと、紹介が開きます。"
        partners = {user_id: text for user_id, text in self.bot.partners.items() if text}
        if len(partners) > MAX_PARTNERS:
            card.description += f"\n全部で{len(partners)}人のうち、{MAX_PARTNERS}人を表示しています。"
        shown = list(partners.items())[:MAX_PARTNERS]
        limit = PARTNERS_LIMIT // max(1, len(shown))
        for user_id, text in shown:
            user = await self.bot.find_user(user_id)
            card.add_fold(str(user or "(不明)"), ut.cut(text, limit))
        return card.container()

from discord import ChannelType

from core import ids, ui
from core.card import Card
from core.server_settings.base import Section, channel_select


class Follows(Section):
    label = "お知らせの受け取り"
    description = "思惟奈ちゃんのお知らせやトピックを受け取るチャンネル"
    names = ("rnotify", "rtopic")

    async def draw(self):
        card = Card("📢 お知らせの受け取り", self.bot.ec)
        card.description = "選んだチャンネルに、思惟奈ちゃんのサーバーの投稿が届くようになります。やめるときは、チャンネルの設定の「連携サービス」から外してください。"
        for name, label, source in (
                ("rnotify", "お知らせ", ids.NEWS), ("rtopic", "コマンドの使い方などの豆知識", ids.TOPICS)):
            card.rows += [ui.small(label), channel_select(
                self.guarded(self._follower(source), name), None, [ChannelType.text], can_clear=False)]
        return card.container()

    def _follower(self, source):
        async def follow(interaction, values):
            target = self.guild.get_channel(values[0].id)
            if not target or not target.permissions_for(self.guild.me).manage_webhooks:
                await self.done(interaction, "そのチャンネルでの「ウェブフックの管理」の権限が、思惟奈ちゃんに必要です。")
                return
            await interaction.response.defer()
            await (await self.bot.find_channel(source)).follow(destination=target)
            await self.done(interaction, f"{target.mention}で受け取るようにしました。")
        return follow

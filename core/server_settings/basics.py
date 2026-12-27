import asyncio

from discord import ChannelType

from core import ui
from core.card import Card
from core.errors import REQUEST_ERRORS
from core.server_settings.base import TEXT_CHANNELS, Section, channel_select, is_admin_or_creator

FEATURES = (
    ("clevel", "レベルのカウント"), ("shash", "ハッシュタグ"), ("scom", "独自コマンド"),
    ("disable_profile_msg", "プロフィール作成のリアクション"))
FEATURE_LOCKS = {lock for lock, _label in FEATURES}


class Basics(Section):
    label = "基本"
    description = "ログやレベルアップ通知の送信先、機能の有効と無効"
    names = ("settings",)

    async def draw(self):
        row = await self.settings()
        log = self.guild.get_channel_or_thread(int(row["sendlog"] or 0))
        level = self.guild.get_channel_or_thread(int(row["levelupsendto"] or 0))
        card = Card("⚙️ サーバーの設定", self.bot.ec)
        card.description = "選ぶと、すぐに反映されます。"
        card.rows += [
            ui.small("サーバーログの送信先(選択を外すと、送りません)"),
            channel_select(
                self.guarded(self._set_log, "sendlogto", is_admin_or_creator), log,
                [ChannelType.text, ChannelType.news]),
            ui.row(self._voice_button(row["log_voice"])),
            ui.small("レベルアップ通知の送信先(選択を外すと、発言したチャンネルに送ります)"),
            channel_select(self.guarded(self._set_level_channel, "levelupsendto"), level, TEXT_CHANNELS),
            ui.small("機能(押すと、有効と無効が切り替わります)"),
            ui.row(*(self._switch(lock, label, lock not in row["lockcom"]) for lock, label in FEATURES)),
        ]
        return card.container()

    def _switch(self, lock, label, is_on):
        async def toggle(interaction):
            async with self.edit("lockcom") as locks:
                if lock in locks:
                    locks.remove(lock)
                else:
                    locks.append(lock)
                enabled = lock not in locks
            await self.done(interaction, f"「{label}」を{'有効' if enabled else '無効'}にしました。")
        return ui.button(
            f"{label}:{'有効' if is_on else '無効'}", self.guarded(toggle, "toggle_features"),
            ui.Style.success if is_on else ui.Style.secondary)

    def _voice_button(self, is_on):
        async def toggle(interaction):
            await self.guilds.update(self.guild.id, log_voice=not is_on)
            await self.done(interaction, f"ボイスチャンネルの出入りの記録を{'無効' if is_on else '有効'}にしました。")
        return ui.button(
            f"ボイスチャンネルの出入りの記録:{'有効' if is_on else '無効'}",
            self.guarded(toggle, "sendlogto", is_admin_or_creator),
            ui.Style.success if is_on else ui.Style.secondary)

    async def _set_level_channel(self, interaction, channels):
        await self.guilds.update(self.guild.id, levelupsendto=channels[0].id if channels else 0)
        await self.done(interaction)

    async def _set_log(self, interaction, channels):
        await interaction.response.defer()
        await self.guilds.update(self.guild.id, sendlog=channels[0].id if channels else None)
        if not channels:
            await self.done(interaction, "サーバーログの送信をやめました。")
        elif await self._send_test_log():
            await self.done(interaction, "変更しました。ニックネーム変更の通知が送られているか確認してください。")
        else:
            await self.done(
                interaction, "変更しました。思惟奈ちゃんのニックネームを変えられなかったため、確認用の通知は送っていません。")

    async def _send_test_log(self):
        me = self.guild.me
        nick = me.nick
        try:
            await me.edit(nick="ニックネーム変更テスト")
            try:
                await asyncio.sleep(1)
            finally:
                await me.edit(nick=nick)
        except REQUEST_ERRORS:
            return False
        await asyncio.sleep(1)
        return True

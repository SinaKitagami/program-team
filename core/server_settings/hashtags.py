import discord

from core import ui
from core import util as ut
from core.card import Card
from core.server_settings.base import TALK_CHANNELS, Section, channel_select


class Hashtags(Section):
    label = "ハッシュタグ"
    description = "メンションされた投稿を集めるチャンネル"
    names = ("hashtag",)

    async def draw(self):
        channels = (await self.settings())["hash"]
        card = Card("#️⃣ ハッシュタグ", self.bot.ec)
        card.description = "ここで選んだチャンネルをメンションした投稿が、そのチャンネルに転送されます。"
        card.add_field("使っているチャンネル", ut.join_within((f"<#{found}> " for found in channels), 1000, "など") or None)
        card.rows += [
            ui.small("選ぶと、使うかどうかが切り替わります"),
            channel_select(self.guarded(self._toggle, "hashtag"), None, TALK_CHANNELS, can_clear=False)]
        card.rows += ui.select_rows(self.guarded(self._remove, "hashtag"), "見つからないチャンネルやスレッドを外す", [
            discord.SelectOption(label=f"チャンネルのID:{found}", value=str(found)) for found in dict.fromkeys(channels)
            if self.guild.get_channel_or_thread(found) is None][:ui.SELECT_LIMIT], is_multiple=True)
        return card.container()

    async def _remove(self, interaction, values):
        async with self.edit("hash") as channels:
            channels[:] = [found for found in channels if str(found) not in values]
        await self.done(interaction)

    async def _toggle(self, interaction, values):
        channel_id = values[0].id
        async with self.edit("hash") as channels:
            is_used = channel_id in channels
            if is_used:
                channels.remove(channel_id)
            else:
                channels.append(channel_id)
        await self.done(interaction, f"<#{channel_id}>を{'使わないように' if is_used else 'ハッシュタグとして使うように'}しました。")

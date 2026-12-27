import discord
from discord import ChannelType

from core import ids, ui

MESSAGE_LIMIT = 2000
NOT_ALLOWED = "この設定を変えるには、管理者の権限が必要です。"
TEXT_CHANNELS = [ChannelType.text, ChannelType.news]
TALK_CHANNELS = [*TEXT_CHANNELS, ChannelType.voice, ChannelType.public_thread]


def is_admin(interaction):
    return interaction.user.guild_permissions.administrator


def is_admin_or_creator(interaction):
    return is_admin(interaction) or interaction.user.id == ids.CREATOR


def channel_select(callback, channel, types, *, can_clear=True):
    return ui.row(ui.select(
        callback, "チャンネルを選ぶ", discord.ui.ChannelSelect, channel_types=types, min_values=0 if can_clear else 1,
        default_values=[channel] if channel else []))


class Section:
    """/settings serverの1ページ。画面の部品には、権限と/comlockを確かめるguardedを通した関数を付ける"""

    label = ""
    description = ""
    names = ()
    is_for_admin = True

    def __init__(self, screen):
        self.screen = screen
        self.bot = screen.bot
        self.guild = screen.guild
        self.guilds = screen.bot.settings.guilds

    async def draw(self):
        raise NotImplementedError

    async def settings(self):
        return await self.guilds.get(self.guild.id)

    def edit(self, column):
        return self.guilds.edit(self.guild.id, column)

    def guarded(self, run, name, can_use=is_admin):
        async def callback(interaction, *values, **inputs):
            if not can_use(interaction):
                await ui.tell(interaction, NOT_ALLOWED)
            elif await self.screen.allow(interaction, name):
                await run(interaction, *values, **inputs)
        return callback

    async def done(self, interaction, text="変更しました。"):
        await self.screen.refresh(interaction, text)

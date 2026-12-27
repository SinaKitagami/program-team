import json
from typing import Any

import discord
from discord.ext import commands

from core import slash
from core import util as ut
from core.card import Card, plain

CONTENT_LIMIT = 1500
FILES_LIMIT = 800


def author_mark(message):
    if message.is_system():
        return "システムメッセージ"
    if message.webhook_id:
        return "ウェブフック"
    if message.author.bot:
        return "認証済みのBot" if message.author.public_flags.verified_bot else "Bot"
    return "ユーザー"


CHANNEL_KINDS = {
    discord.ChannelType.text: "テキストチャンネル",
    discord.ChannelType.news: "アナウンスチャンネル",
    discord.ChannelType.voice: "ボイスチャンネル内テキストチャット",
    discord.ChannelType.stage_voice: "ステージチャンネル内テキストチャット",
    discord.ChannelType.public_thread: "スレッド",
    discord.ChannelType.news_thread: "アナウンスチャンネルのスレッド",
    discord.ChannelType.private_thread: "プライベートスレッド",
    discord.ChannelType.private: "DM",
    discord.ChannelType.group: "グループDM",
}
POST_KINDS: dict[Any, str] = {
    discord.ChannelType.forum: "フォーラムの投稿", discord.ChannelType.media: "メディアチャンネルの投稿"}


def channel_kind(channel):
    if isinstance(channel, discord.TextChannel) and channel == channel.guild.rules_channel:
        return "ルールチャンネル"
    parent = channel.parent if isinstance(channel, discord.Thread) else None
    return POST_KINDS.get(getattr(parent, "type", None)) or CHANNEL_KINDS.get(channel.type, "不明")


def message_card(message, color):
    author = message.author
    card = Card(f"{author.display_name}のメッセージ", color, icon=ut.icon_url(author))
    card.description = ut.cut(message.system_content or "", CONTENT_LIMIT)
    card.add_field("送信者", f"{author.mention}({author_mark(message)}・`{author.id}`)")
    card.add_field("送信した時間", message.created_at)
    if message.edited_at:
        card.add_field("最後に編集した時間", message.edited_at)
    channel = message.channel
    card.add_field("チャンネル", f"{plain(getattr(channel, 'name', 'DM'))}({channel_kind(channel)})")
    if message.type is discord.MessageType.reply:
        card.add_field("返信元", f"`{message.reference.message_id}`")
    if message.reactions:
        card.add_field("リアクション", "、".join(
            f"{reaction.emoji} {reaction.count}" for reaction in message.reactions))
    if message.attachments:
        card.add_fold(f"添付ファイル({len(message.attachments)}個)", ut.join_within(
            (f"[{plain(attachment.filename)}]({attachment.url})\n" for attachment in message.attachments), FILES_LIMIT,
            "など"))
    card.add_fold("くわしい情報", "\n".join((
        f"**埋め込み:** {len(message.embeds)}個",
        f"**全員あてのメンション:** {'あり' if message.mention_everyone else 'なし'}",
        f"**メンション:** ユーザー{len(message.mentions)}個、役職{len(message.role_mentions)}個、"
        f"チャンネル{len(message.channel_mentions)}個",
        f"**ピン留め:** {'されている' if message.pinned else 'されていない'}",
        f"**ウェブフックのID:** {message.webhook_id or 'なし'}",
        f"**フラグ:** {'、'.join(name for name, enabled in message.flags if enabled) or 'なし'}")))
    card.add_link("このメッセージに飛ぶ", message.jump_url)
    if message.type is discord.MessageType.reply:
        card.add_link("返信元に飛ぶ", message.reference.jump_url)
    card.footer = f"ID:{message.id}"
    return card


class MessageInfo(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.menu = slash.message_menu("メッセージの情報", self.message_info, "message info")

    async def cog_load(self):
        self.bot.tree.add_command(self.menu)

    async def cog_unload(self):
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)

    async def message_info(self, interaction: discord.Interaction, message: discord.Message):
        ctx = slash.Context(interaction, private=True)
        card = message_card(message, self.bot.ec)
        post = await self.bot.global_chat.find_post(message.id)
        if post and await ut.is_open(self.bot, ("check_post", "global_chat"), interaction.user, interaction.guild):
            card.add_fold("グローバルチャットの投稿", await self._global_chat_text(interaction.user, post))
        await card.send(ctx)

    async def _global_chat_text(self, viewer, post):
        author = await self.bot.settings.users.get(post["author_id"])
        lines = [
            f"**送信者のID:** {post['author_id']}",
            f"**送信者の表示名:** {plain(author['gnick'] or '') if author else '(不明)'}"]
        if (await self.bot.settings.ensure_user(viewer))["gmod"]:
            guild = self.bot.get_guild(post["guild_id"])
            copies = ", ".join(str(copy_id) for _webhook_id, copy_id in json.loads(post["allids"]))
            lines += [
                f"**元の投稿のID:** {post['id']}",
                f"**送信元のサーバー:** {plain(guild.name) if guild else '(不明)'}({post['guild_id']})",
                f"**送信先の投稿のID:** {ut.cut(copies, FILES_LIMIT)}"]
        return "\n".join(lines)


async def setup(bot):
    await bot.add_cog(MessageInfo(bot))

import discord
from discord import app_commands
from discord.ext import commands

import m10s_util as ut


def author_mark(message):
    if message.is_system():
        return "[System]"
    if message.webhook_id:
        return "[WebHook]"
    if message.author.bot:
        return "[✅Bot]" if message.author.public_flags.verified_bot else "[Bot]"
    return ""


def channel_text(channel):
    if isinstance(channel, discord.TextChannel):
        if channel == channel.guild.rules_channel:
            kind = "ルールチャンネル"
        else:
            kind = "アナウンスチャンネル" if channel.is_news() else "テキストチャンネル"
    elif isinstance(channel, discord.VoiceChannel):
        kind = "ボイスチャンネル内テキストチャット"
    elif isinstance(channel, discord.Thread):
        kind = "テキストチャンネル内スレッド"
    else:
        return "Unknown channel type"
    return f"{channel.name}({channel.id}):{kind}"


def attachments_text(attachments):
    urls = (f"\n{attachment.url.replace('cdn.discordapp.com', 'media.discordapp.net')}\n" for attachment in attachments)
    return ut.join_within([f"{len(attachments)}個", *urls], 1024, "\n…")


def message_embed(message, color):
    embed = discord.Embed(title="メッセージ情報", description=message.system_content, color=color)
    embed.set_author(
        name=ut.cut(f"{message.author.display_name}({message.author.id}){author_mark(message)}のメッセージ", 256),
        icon_url=ut.icon_url(message.author))
    edited = ut.date_text(message.edited_at) if message.edited_at else "なし"
    embed.set_footer(text=f"メッセージ送信時間:{ut.date_text(message.created_at)}/最終編集時間:{edited}")

    fields = [
        ("含まれる埋め込みの数", f"{len(message.embeds)}個"),
        ("含まれる添付ファイルの数", attachments_text(message.attachments)),
        ("システムメッセージかどうか", message.is_system()),
        ("メッセージの送信先チャンネル", channel_text(message.channel)),
    ]
    if message.type is discord.MessageType.reply:
        fields.append((
            "メッセージへの返信等", f"返信元確認用:`{message.reference.channel_id}-{message.reference.message_id}`"))
    fields += [
        ("メンションの内訳",
         f"全員あてメンション:{message.mention_everyone}\nユーザーメンション:{len(message.mentions)}個\n"
         f"役職メンション:{len(message.role_mentions)}個\nチャンネルメンション:{len(message.channel_mentions)}個"),
        ("メッセージID", message.id),
    ]
    if message.webhook_id:
        fields.append(("Webhook投稿", f"ID:{message.webhook_id}"))
    fields.append(("ピン留めされているかどうか", message.pinned))
    if message.reactions:
        fields.append((
            "リアクション", ",".join(f"{reaction.emoji}:{reaction.count}" for reaction in message.reactions)))
    fields += [
        ("メッセージのフラグ", [name for name, enabled in message.flags if enabled]),
        ("このメッセージに飛ぶ", message.jump_url),
    ]
    for name, value in fields:
        ut.add_field(embed, name, value, inline=False)
    if len(embed) > 6000:
        embed.description = ut.cut(embed.description, len(embed.description) - (len(embed) - 6000))
    return embed


class m10s_messageinfo(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.menu = app_commands.ContextMenu(name="message info", callback=self.message_info)
        self.menu.add_check(ut.is_allowed)

    async def cog_load(self):
        self.bot.tree.add_command(self.menu)

    async def cog_unload(self):
        self.bot.tree.remove_command(self.menu.name, type=self.menu.type)

    async def message_info(self, interaction: discord.Interaction, message: discord.Message):
        await interaction.response.send_message(embed=message_embed(message, self.bot.ec), ephemeral=True)


async def setup(bot):
    await bot.add_cog(m10s_messageinfo(bot))

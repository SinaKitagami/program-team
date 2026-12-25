import discord

import m10s_util as ut
from core import ui
from core.card import Card, plain
from core.errors import REQUEST_ERRORS

HASHTAG_LIMIT = 3000
GUILD_CREATED = (
    "{}このサーバーの思惟奈ちゃんサーバープロファイルを作成しました！いくつかの項目はコマンドを使って書き換えることができます。"
    "詳しくはヘルプ(`/help`)をご覧ください。\nまた、不具合や疑問点などがありましたら[サポートサーバー](https://discord.gg/VuutxFDens)にお願いします。\n"
    "思惟奈ちゃんのお知らせやコマンド等の豆知識は、`/settings server`の「お知らせの受け取り」で"
    "受信する設定にできます。")


async def handle(bot, message):
    """サーバーの投稿1件を処理する"""
    if bot.is_paused_for(message.author):
        return

    guild = await _guild_settings(bot, message)
    if message.is_system() and await bot.settings.users.get(message.author.id) is None:
        return
    await _user_settings(bot, message, guild)

    await _send_hashtag(bot, message, guild)


async def _guild_settings(bot, message):
    guild = await bot.settings.guilds.get(message.guild.id)
    if guild is not None:
        return guild
    if await bot.settings.create_guild(message.guild.id):
        try:
            await message.channel.send(view=ui.note(GUILD_CREATED.format(
                bot.create_emoji_str("s_profile_created", 653161518153596950))))
        except REQUEST_ERRORS:
            pass
    return await bot.settings.guilds.get(message.guild.id)


async def _user_settings(bot, message, guild):
    if await bot.settings.users.get(message.author.id) is not None:
        return
    if await bot.settings.create_user(message.author) and "disable_profile_msg" not in guild["lockcom"]:
        try:
            await message.add_reaction(bot.create_emoji_str("s_profile_created", 653161518153596950))
        except REQUEST_ERRORS:
            pass


async def _send_hashtag(bot, message, guild):
    if any("cu:auto_sends" in bot.features_of(target) for target in (message.author.id, message.guild.id)):
        return
    if "s-noHashSend" in (getattr(message.channel, "topic", None) or "") or "shash" in guild["lockcom"]:
        return
    for target in message.channel_mentions:
        if target.id in guild["hash"]:
            try:
                await _hashtag_card(message).send(target)
            except discord.Forbidden:
                bot.logger.info("ハッシュタグのチャンネル%sに投稿できなかった", target.id)
            except Exception:
                bot.logger.exception("ハッシュタグのチャンネル%sへの転送に失敗した", target.id)


def _hashtag_card(message):
    hidden = message.channel.is_nsfw()
    card = Card(message.author.display_name, message.author.color, icon=ut.icon_url(message.author))
    card.description = (
        "ハッシュタグ投稿\nNSFWチャンネルの投稿につき、コンテンツは隠されています。" if hidden
        else ut.cut(message.content, HASHTAG_LIMIT))
    card.add_field("投稿元チャンネル", f"{message.channel.mention}({plain(message.channel.name)})")
    card.add_link("この投稿を見る", message.jump_url)
    if not hidden and message.attachments and not message.attachments[0].is_spoiler():
        card.images.append(message.attachments[0].url)
    return card

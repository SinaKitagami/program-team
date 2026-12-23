import discord

import m10s_util as ut

GUILD_CREATED = (
    "{}このサーバーの思惟奈ちゃんサーバープロファイルを作成しました！いくつかの項目はコマンドを使って書き換えることができます。"
    "詳しくはヘルプ(`/help`)をご覧ください。\nまた、不具合や疑問点などがありましたら`mii-10#3110`にお願いします。\n"
    "思惟奈ちゃんのお知らせは`/rnotify [チャンネル(省略可能)]`で、コマンド等の豆知識は`/rtopic [チャンネル(省略可能)]`で"
    "受信する設定にできます。(Webhook管理権限が必要です。)")


async def handle(bot, message):
    """サーバーの投稿1件を処理する"""
    if bot.maintenance and message.author.id not in bot.team_sina:
        return

    guild = await _guild_settings(bot, message)
    if message.is_system() and await bot.settings.users.get(message.author.id) is None:
        return
    await _user_settings(bot, message, guild)

    try:
        await _send_hashtag(bot, message, guild)
    except Exception:
        bot.logger.exception("ハッシュタグの転送に失敗した(サーバー%s)", message.guild.id)


async def _guild_settings(bot, message):
    guild = await bot.settings.guilds.get(message.guild.id)
    if guild is not None:
        return guild
    lang = await bot.translate_handler.get_lang_by_guild(message.guild)
    if await bot.settings.create_guild(message.guild.id, lang):
        try:
            await message.channel.send(GUILD_CREATED.format(
                bot.create_emoji_str("s_profile_created", 653161518153596950)))
        except discord.HTTPException:
            pass
    return await bot.settings.guilds.get(message.guild.id)


async def _user_settings(bot, message, guild):
    if await bot.settings.users.get(message.author.id) is not None:
        return
    if await bot.settings.create_user(message.author) and "disable_profile_msg" not in guild["lockcom"]:
        try:
            await message.add_reaction(bot.create_emoji_str("s_profile_created", 653161518153596950))
        except discord.HTTPException:
            pass


async def _send_hashtag(bot, message, guild):
    if any("cu:auto_sends" in bot.features_of(target) for target in (message.author.id, message.guild.id)):
        return
    if "s-noHashSend" in (getattr(message.channel, "topic", None) or "") or "shash" in guild["lockcom"]:
        return
    for target in message.channel_mentions:
        if target.id in guild["hash"]:
            await target.send(embed=await _hashtag_embed(bot, message))


async def _hashtag_embed(bot, message):
    async def text(key):
        return await bot.l10n_guild(message.guild, key)

    hidden = message.channel.is_nsfw()
    embed = discord.Embed(
        title="", description=await text("hash-nsfw") if hidden else message.content, color=message.author.color)
    embed.add_field(
        name=await text("hash-from"),
        value=f"{await text('hash-chmention')}:{message.channel.mention}\n"
              f"{await text('hash-chname')}:{message.channel.name}")
    embed.add_field(name=await text("hash-link"), value=message.jump_url)
    embed.set_author(name=message.author.display_name, icon_url=ut.icon_url(message.author))
    if not hidden and message.attachments and not message.attachments[0].is_spoiler():
        embed.set_image(url=message.attachments[0].url)
    return embed

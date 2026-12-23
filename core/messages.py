import random

import discord

import m10s_util as ut

OLD_COMMAND_NOTICE = (
    "> お知らせ\n　メッセージコンテントインテントの特権化に伴い、ご利用の呼び出し方法は{}\n"
    "　スラッシュコマンドで利用していただくよう、お願いします。")
GUILD_CREATED = (
    "{}このサーバーの思惟奈ちゃんサーバープロファイルを作成しました！いくつかの項目はコマンドを使って書き換えることができます。"
    "詳しくはヘルプ(`s-help`)をご覧ください。\nまた、不具合や疑問点などがありましたら`mii-10#3110`にお願いします。\n"
    "思惟奈ちゃんのお知らせは`/rnotify [チャンネル(省略可能)]`で、コマンド等の豆知識は`/rtopic [チャンネル(省略可能)]`で"
    "受信する設定にできます。(Webhook管理権限が必要です。)")


async def prefixes(bot, message):
    """このサーバーとこの人が使えるprefix"""
    user = await bot.settings.users.get(message.author.id)
    found = list(user["prefix"]) if user else []
    guild = await bot.settings.guilds.get(message.guild.id) if message.guild else None
    if guild:
        found += guild["prefix"]
    if not guild or "disable_defprefix" not in guild["lockcom"]:
        found.insert(0, "s-")
    return found


async def handle(bot, message):
    """サーバーの投稿1件を処理する"""
    is_team = message.author.id in bot.team_sina
    if bot.maintenance and not is_team:
        return

    guild = await _guild_settings(bot, message)
    if message.is_system() and await bot.settings.users.get(message.author.id) is None:
        return
    await _user_settings(bot, message, guild)

    for respond in (_send_hashtag, _run_custom_command):
        try:
            await respond(bot, message, guild)
        except Exception:
            bot.logger.exception("%sに失敗した(サーバー%s)", respond.__name__, message.guild.id)

    if not is_team:
        disabled = "disable_prefix_cmd" in bot.features_of(0)
        if message.content.startswith(tuple(await prefixes(bot, message))):
            await message.channel.send(
                OLD_COMMAND_NOTICE.format("サポートされません。" if disabled else "近日サポートを終了します。"))
        if disabled:
            return
    await bot.process_commands(message)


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


async def _run_custom_command(bot, message, guild):
    if any("cu:cmd" in bot.features_of(target) for target in (message.author.id, message.guild.id)):
        return
    if "scom" in guild["lockcom"] or not guild["commands"]:
        return
    user = await bot.settings.users.get(message.author.id)
    called = message.content.split(" ")[0]
    used = [*user["prefix"], *guild["prefix"], "s-"]
    for name, command in guild["commands"].items():
        if any(prefix + name == called for prefix in used):
            await _reply_custom_command(bot, message, command)


async def _reply_custom_command(bot, message, command):
    if command["mode"] == "random":
        await message.channel.send(random.choice(command["rep"]))
    elif command["mode"] == "one":
        await message.channel.send(command["rep"])
    elif command["mode"] == "role":
        role = message.guild.get_role(command["rep"])
        if role is None:
            text = "scmd-notfound-role"
        elif role >= message.author.top_role:
            text = "scmd-notrole"
        elif role in message.author.roles:
            await message.author.remove_roles(role)
            text = "scmd-delrole"
        else:
            await message.author.add_roles(role)
            text = "scmd-addrole"
        await message.channel.send(await bot._(message.author, text))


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

import os
import json
import discord
from discord.ext import commands

LOCALES = [lang[:-5] for lang in os.listdir("lang") if lang.endswith(".json")]


class TranslateHandler:
    def __init__(self, bot, supported_locales=LOCALES):
        self.bot = bot
        self.supported_locales = supported_locales
        self._strings = {}

    def _load(self, lang):
        if lang not in self._strings:
            with open(f"lang/{lang}.json", encoding="utf-8") as f:
                self._strings[lang] = json.load(f)
        return self._strings[lang]

    def get_string_for(self, lang, key, placeholder=""):
        if lang not in self.supported_locales:
            return placeholder
        return self._load(lang).get(key) or self._load("ja").get(key) or placeholder

    def clean_cache(self):
        self._strings.clear()
        self.bot.settings.forget_all()

    async def get_lang_by_guild(self, guild):
        row = await self.bot.settings.guilds.get(guild.id)
        lang = (row and row["lang"]) or str(guild.preferred_locale).split("-")[0]
        return lang if lang in self.supported_locales else None

    async def get_lang_by_user(self, user):
        row = await self.bot.settings.users.get(user.id)
        return row["lang"] if row and row["lang"] in self.supported_locales else None

    async def get_lang(self, user):
        lang = await self.get_lang_by_user(user)
        if lang:
            return lang
        if isinstance(user, discord.Member):
            lang = await self.get_lang_by_guild(user.guild)
            if lang:
                return lang
        return "ja"

    async def get_translation_for(self, user, key, *args, **kwargs):
        return self.get_raw_translation(await self.get_lang(user), key, *args, **kwargs)

    async def get_guild_translation_for(self, guild, key, *args, **kwargs):
        lang = await self.get_lang_by_guild(guild)
        if not lang:
            lang = "ja"
        return self.get_raw_translation(lang, key, *args, **kwargs)

    def get_raw_translation(self, lang, key, *args, **kwargs):
        word = self.get_string_for(lang, key)
        if isinstance(word, list):
            return word
        return word.format(*args, **kwargs)

    async def get_any_translation(self, target, key, *args, **kwargs):
        if isinstance(target, discord.abc.User):
            return await self.get_translation_for(target, key, *args, **kwargs)
        elif isinstance(target, discord.Guild):
            return await self.get_guild_translation_for(target, key, *args, **kwargs)
        return self.get_raw_translation(target, key, *args, **kwargs)


class LocalizedContext(commands.Context):
    async def say(self, key, *args, **kwargs):
        return await self.send(await self._(key, *args, **kwargs))

    async def _(self, key, *args, **kwargs):
        return await self.bot.translate_handler.get_translation_for(self.author, key, *args, **kwargs)

    async def l10n(self, user, key, *args, **kwargs):
        return await self.bot.translate_handler.get_translation_for(user, key, *args, **kwargs)

    async def l10n_guild(self, guild, key, *args, **kwargs):
        return await self.bot.translate_handler.get_guild_translation_for(guild, key, *args, **kwargs)

    async def l10n_any(self, target, key, *args, **kwargs):
        return await self.bot.translate_handler.get_any_translation(target, key, *args, **kwargs)

    def l10n_raw(self, lang, key, *args, **kwargs):
        return self.bot.translate_handler.get_raw_translation(lang, key, *args, **kwargs)

    async def user_lang(self, user=None):
        if user is None:
            user = self.author
        return await self.bot.translate_handler.get_lang_by_user(user)

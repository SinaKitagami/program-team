import asyncio
import logging

import discord
from discord.ext import commands

from core import omikuji, slash, ui
from core.card import plain

logger = logging.getLogger("sina.fortune")

SHAKE_SECONDS = 1.5
FILE_NAME = "omikuji.jpg"
SHAKING = "### 🥠 おみくじ\nシャカシャカ……"
TIED = "### 🌳 木に結んだよ\n{}のくじは、木が預かってくれるって！"


class FortuneScreen(ui.Screen):
    """おみくじの結果。引いた人が引き直したり、ほかの人がその場で自分のくじを引いたりできる"""

    def __init__(self, cog, owner):
        super().__init__(owner)
        self.cog = cog
        self.bot = cog.bot
        self.slip = None
        self.is_busy = False
        self.join = ui.button("自分も引く", self._join, ui.Style.success, emoji="🙋")

    async def interaction_check(self, interaction):
        if interaction.data["custom_id"] != self.join.custom_id and not await super().interaction_check(interaction):
            return False
        return await self.allow(interaction, "fortune")

    async def start(self, interaction):
        """interactionへの返事として、新しい投稿でくじを引く"""
        await interaction.response.send_message(view=ui.note(SHAKING))
        await self._reveal(interaction)

    async def _reveal(self, interaction):
        self.slip = omikuji.draw_slip()
        is_japanese = await self.bot.translate_handler.get_lang_by_user(self.owner) == "ja"
        picture, _ = await asyncio.gather(
            self.cog.render(self.slip) if is_japanese else asyncio.sleep(0), asyncio.sleep(SHAKE_SECONDS))
        self.is_busy = False
        if picture:
            try:
                await self._show(interaction, await self._result(True), [discord.File(picture, FILE_NAME)])
                return
            except discord.HTTPException:
                logger.warning("おみくじの画像を送れなかった", exc_info=True)
        await self._show(interaction, await self._result(False), [])

    async def _show(self, interaction, container, files):
        self.clear_items()
        self.add_item(container)
        self.message = await interaction.edit_original_response(
            view=self, attachments=files, allowed_mentions=discord.AllowedMentions.none())

    async def _result(self, has_picture):
        fortune = self.slip.fortune
        text = await self.bot._(self.owner, "omikuzi-return", await self.bot._(self.owner, fortune.key))
        parts = [discord.ui.TextDisplay(f"### 🥠 {text}\n-# {plain(self.owner.display_name)}")]
        if has_picture:
            parts.append(discord.ui.MediaGallery(discord.MediaGalleryItem(
                f"attachment://{FILE_NAME}", description=self.slip.description)))
        tie = [ui.button("木に結ぶ", self._tie, emoji="🌳")] if fortune.luck == omikuji.BAD else []
        return self._container(*parts, tie=tie)

    def _container(self, *parts, tie=()):
        buttons = ui.row(ui.button("もう一度引く", self._again, ui.Style.primary, emoji="🥠"), self.join, *tie)
        return discord.ui.Container(*parts, buttons, accent_colour=discord.Colour.from_rgb(*self.slip.fortune.accent))

    async def _again(self, interaction):
        if self.is_busy:
            await interaction.response.defer()
            return
        self.is_busy = True
        await interaction.response.edit_message(view=ui.note(SHAKING), attachments=[])
        await self._reveal(interaction)

    async def _tie(self, interaction):
        await interaction.response.defer()
        name = await self.bot._(self.owner, self.slip.fortune.key)
        await self._show(interaction, self._container(discord.ui.TextDisplay(TIED.format(name))), [])

    async def _join(self, interaction):
        await FortuneScreen(self.cog, interaction.user).start(interaction)


class fortune(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._lock = asyncio.Lock()

    async def render(self, slip):
        """絵を描く。一度に描くのは1枚だけにし、描けなければNone"""
        async with self._lock:
            try:
                return await asyncio.to_thread(omikuji.as_file, slip)
            except OSError:
                logger.warning("おみくじの画像を描けなかった", exc_info=True)
                return None

    @slash.command(name="fortune", description="おみくじです。一日に何度でも引けます。")
    async def draw_fortune(self, ctx):
        await FortuneScreen(self, ctx.author).start(ctx.interaction)


async def setup(bot):
    await bot.add_cog(fortune(bot))

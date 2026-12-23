import asyncio
import io
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageOps

from core import slash, ui

MAX_PIXELS = 50_000_000
MAX_FILE_SIZE = 25 * 1024 * 1024
UPLOAD_LIMIT = 20 * 1024 ** 2
LEFT, RIGHT, UP, DOWN = range(4)
SIDES = {LEFT: "左", RIGHT: "右", UP: "上", DOWN: "下"}


class TooLarge(ValueError):
    pass


def mirror(data, side):
    """sideの半分を反対側に映した画像のPNG"""
    picture = Image.open(io.BytesIO(data))
    if picture.width * picture.height > MAX_PIXELS:
        raise TooLarge
    picture = picture.convert("RGBA" if picture.has_transparency_data else "RGB")
    width, height = picture.size
    is_sideways = side in (LEFT, RIGHT)
    if is_sideways:
        picture = picture.crop((0, 0, width // 2, height) if side == LEFT else (width // 2, 0, width, height))
        size, second = (picture.width * 2, height), (picture.width, 0)
    else:
        picture = picture.crop((0, 0, width, height // 2) if side == UP else (0, height // 2, width, height))
        size, second = (width, picture.height * 2), (0, picture.height)
    original, copy = ((0, 0), second) if side in (LEFT, UP) else (second, (0, 0))
    result = Image.new(picture.mode, size)
    result.paste(picture, original)
    picture = ImageOps.mirror(picture) if is_sideways else ImageOps.flip(picture)
    result.paste(picture, copy)
    del picture
    file = io.BytesIO()
    result.save(file, "PNG")
    file.seek(0)
    return file


class Symmetry(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._lock = asyncio.Lock()

    @slash.command(name="symmetry", description="シンメトリー画像を生成します。")
    @app_commands.checks.bot_has_permissions(attach_files=True)
    @app_commands.choices(side=[
        app_commands.Choice(name="left", value=LEFT),
        app_commands.Choice(name="right", value=RIGHT),
        app_commands.Choice(name="up", value=UP),
        app_commands.Choice(name="down", value=DOWN),
    ])
    @app_commands.describe(side="どの面をシンメトリーにするか", image="シンメトリー加工する画像")
    async def symmetry(
            self, ctx, side: Optional[app_commands.Range[int, LEFT, DOWN]], image: Optional[discord.Attachment]):
        if side is None or image is None:
            inputs = {"side": ui.pick_input("残す側", discord.ui.RadioGroup, description="反対側に映します", options=[
                discord.RadioGroupOption(label=label, value=str(value), default=value == (side or LEFT))
                for value, label in SIDES.items()])}
            if image is None:
                inputs["image"] = ui.file_input("画像", "image")
            await ctx.ask(
                "シンメトリー画像を作る", read={"side": slash.number(int)}, given={"image": image} if image else None,
                **inputs)
            return
        await ctx.defer()
        try:
            if image.size > MAX_FILE_SIZE:
                raise TooLarge
            data = await image.read()
            async with self._lock:
                picture = await asyncio.to_thread(mirror, data, side)
        except (TooLarge, Image.DecompressionBombError):
            await ctx.fail("画像が大きすぎるため、加工できません。")
            return
        except (OSError, ValueError, SyntaxError):
            await ctx.fail("画像として読み込めないファイルです。")
            return
        limit = max(ctx.guild.filesize_limit if ctx.guild else 0, UPLOAD_LIMIT)
        if picture.getbuffer().nbytes > limit:
            await ctx.fail("加工後の画像が大きすぎるため、送信できません。")
            return
        await ctx.send(view=ui.picture_view("ts2.png", self.bot.ec), file=discord.File(picture, "ts2.png"))


async def setup(bot):
    await bot.add_cog(Symmetry(bot))

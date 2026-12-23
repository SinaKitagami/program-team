import asyncio
import io

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageOps

import m10s_util as ut

MAX_PIXELS = 50_000_000
LEFT, RIGHT, UP, DOWN = range(4)


class TooLarge(ValueError):
    pass


def mirror(data, side):
    """sideの半分を反対側に映した画像のPNG"""
    picture = Image.open(io.BytesIO(data))
    if picture.width * picture.height > MAX_PIXELS:
        raise TooLarge
    picture = picture.convert("RGBA" if picture.has_transparency_data else "RGB")
    width, height = picture.size
    if side in (LEFT, RIGHT):
        half = picture.crop((0, 0, width // 2, height) if side == LEFT else (width // 2, 0, width, height))
        parts = (half, ImageOps.mirror(half))
        size, second = (half.width * 2, height), (half.width, 0)
    else:
        half = picture.crop((0, 0, width, height // 2) if side == UP else (0, height // 2, width, height))
        parts = (half, ImageOps.flip(half))
        size, second = (width, half.height * 2), (0, half.height)
    result = Image.new(picture.mode, size)
    first_part, second_part = parts if side in (LEFT, UP) else reversed(parts)
    result.paste(first_part, (0, 0))
    result.paste(second_part, second)
    file = io.BytesIO()
    result.save(file, "PNG")
    file.seek(0)
    return file


class Symmetry(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._lock = asyncio.Lock()

    @commands.hybrid_command(name="symmetry", description="シンメトリー画像を生成します。")
    @commands.bot_has_permissions(attach_files=True)
    @app_commands.checks.bot_has_permissions(attach_files=True)
    @app_commands.choices(side=[
        app_commands.Choice(name="left", value=LEFT),
        app_commands.Choice(name="right", value=RIGHT),
        app_commands.Choice(name="up", value=UP),
        app_commands.Choice(name="down", value=DOWN),
    ])
    @app_commands.describe(side="どの面をシンメトリーにするか", image="シンメトリー加工する画像")
    @ut.runnable_check()
    @ut.runnable_check_for_appcmd()
    async def symmetry(self, ctx, side: commands.Range[int, LEFT, DOWN], image: discord.Attachment):
        async with ctx.typing():
            try:
                data = await image.read()
                async with self._lock:
                    picture = await asyncio.to_thread(mirror, data, side)
            except (TooLarge, Image.DecompressionBombError):
                await ctx.send("画像が大きすぎるため、加工できません。")
                return
            except (OSError, ValueError, SyntaxError):
                await ctx.send("画像として読み込めないファイルです。")
                return
        limit = ctx.guild.filesize_limit if ctx.guild else discord.utils.DEFAULT_FILE_SIZE_LIMIT_BYTES
        if picture.getbuffer().nbytes > limit:
            await ctx.send("加工後の画像が大きすぎるため、送信できません。")
            return
        await ctx.send(file=discord.File(picture, "ts2.png"))


async def setup(bot):
    await bot.add_cog(Symmetry(bot))

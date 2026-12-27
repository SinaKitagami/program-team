import io

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image, ImageOps

from core import pictures, slash, ui

UPLOAD_LIMIT = 20 * 1024 ** 2
PHOTO_FORMATS = ("JPEG", "MPO")
PHOTO_QUALITY = 95
LEFT, RIGHT, UP, DOWN = range(4)
SIDES = {LEFT: "左", RIGHT: "右", UP: "上", DOWN: "下"}
STILL_ONLY = "-# 動く画像が大きすぎるため、最初の1コマだけを加工しました。"


def reflect(picture, side):
    """sideの半分を反対側に映した画像"""
    width, height = picture.size
    left, top = max(1, width // 2), max(1, height // 2)
    is_sideways = side in (LEFT, RIGHT)
    if is_sideways:
        picture = picture.crop((0, 0, left, height) if side == LEFT else (width // 2, 0, width, height))
        size, second = (picture.width * 2, height), (picture.width, 0)
    else:
        picture = picture.crop((0, 0, width, top) if side == UP else (0, height // 2, width, height))
        size, second = (width, picture.height * 2), (0, picture.height)
    original, copy = ((0, 0), second) if side in (LEFT, UP) else (second, (0, 0))
    result = Image.new(picture.mode, size)
    result.paste(picture, original)
    result.paste(ImageOps.mirror(picture) if is_sideways else ImageOps.flip(picture), copy)
    return result


def mirror(data, side):
    """加工した画像、その拡張子、動く画像を静止画にしたか"""
    picture = pictures.open_picture(data)
    is_moving = pictures.is_moving(picture)
    if is_moving and not pictures.is_long(picture):
        file = pictures.edit_frames(picture, lambda frame: reflect(frame, side))
        if file.getbuffer().nbytes <= UPLOAD_LIMIT:
            return file, "gif", False
        picture.seek(0)
    file = io.BytesIO()
    is_photo = picture.format in PHOTO_FORMATS
    result = reflect(pictures.still(picture), side)
    if is_photo:
        result.save(file, "JPEG", quality=PHOTO_QUALITY)
    else:
        result.save(file, "PNG")
    file.seek(0)
    return file, "jpg" if is_photo else "png", is_moving


class Symmetry(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @slash.command(name="symmetry", description="シンメトリー(左右か上下が対称)の画像を作ります。動く画像にも使えます。")
    @slash.cooldown(5)
    @app_commands.checks.bot_has_permissions(attach_files=True)
    @app_commands.choices(side=[
        app_commands.Choice(name=SIDES[LEFT], value=LEFT),
        app_commands.Choice(name=SIDES[RIGHT], value=RIGHT),
        app_commands.Choice(name=SIDES[UP], value=UP),
        app_commands.Choice(name=SIDES[DOWN], value=DOWN),
    ])
    @app_commands.describe(side="残す側(反対側に映します)", image="加工する画像")
    async def symmetry(
            self, ctx, side: app_commands.Range[int, LEFT, DOWN] | None, image: discord.Attachment | None):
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
            picture, kind, is_still = await pictures.process(image, mirror, side)
        except pictures.TooLargeError:
            await ctx.fail("画像が大きすぎるため、加工できません。")
            return
        except pictures.NotPictureError:
            await ctx.fail(pictures.UNREADABLE)
            return
        limit = max(ctx.guild.filesize_limit if ctx.guild else 0, UPLOAD_LIMIT)
        if picture.getbuffer().nbytes > limit:
            await ctx.fail("加工後の画像が大きすぎるため、送信できません。")
            return
        name = f"ts2.{kind}"
        await ctx.send(
            view=ui.picture_view(
                name, self.bot.ec, STILL_ONLY if is_still else None, description=f"{SIDES[side]}側を反対側に映した画像"),
            file=discord.File(picture, name))


async def setup(bot):
    await bot.add_cog(Symmetry(bot))

"""受け取った画像の加工。重いので、一度に1つずつ別のスレッドで行う"""
import asyncio
import io

from PIL import Image, ImageOps, ImageSequence

MAX_PIXELS = 50_000_000
MAX_MOVING_PIXELS = 25_000_000
MAX_FRAMES = 300
MAX_FILE_SIZE = 25 * 1024 ** 2
FRAME_TIME = 100
EMOJI_LIMIT = 256 * 1024
EMOJI_SIZES = (128, 96, 64, 48, 32)
MOVING_FORMATS = ("GIF", "PNG", "WEBP", "AVIF")
UNREADABLE = "画像として読み込めないファイルです。"

_lock = asyncio.Lock()


class TooLargeError(ValueError):
    pass


class NotPictureError(ValueError):
    pass


async def process(attachment, edit, *args):
    """添付された画像を読み、edit(中身, *args)の結果を返す"""
    if attachment.size > MAX_FILE_SIZE:
        raise TooLargeError
    data = await attachment.read()
    async with _lock:
        try:
            return await asyncio.to_thread(edit, data, *args)
        except Image.DecompressionBombError as error:
            raise TooLargeError from error
        except TooLargeError:
            raise
        except (OSError, ValueError, SyntaxError, EOFError) as error:
            raise NotPictureError from error


def open_picture(data):
    picture = Image.open(io.BytesIO(data))
    if picture.width * picture.height > MAX_PIXELS:
        raise TooLargeError
    return picture


def is_moving(picture):
    """スマートフォンの写真など、補助の画像を一緒に持つだけのファイルは動く画像に数えない"""
    return picture.format in MOVING_FORMATS and getattr(picture, "is_animated", False)


def still(picture):
    """撮ったときの向きに直した、1枚の画像"""
    picture = ImageOps.exif_transpose(picture)
    if picture.mode == "I;16":
        picture = picture.convert("I").point(lambda value: value / 256).convert("L")
    return picture.convert("RGBA" if picture.has_transparency_data else "RGB")


def is_long(picture):
    """動く画像として加工するには、コマが多いか大きすぎるか"""
    return picture.n_frames > MAX_FRAMES or picture.n_frames * picture.width * picture.height > MAX_MOVING_PIXELS


def edit_frames(picture, edit):
    """すべてのコマをeditで加工したGIF"""
    frames, times = [], []
    for frame in ImageSequence.Iterator(picture):
        frames.append(edit(frame.convert("RGBA")))
        times.append(int(frame.info.get("duration") or FRAME_TIME))
    options = {"loop": picture.info["loop"]} if "loop" in picture.info else {}
    file = io.BytesIO()
    frames[0].save(file, "GIF", save_all=True, append_images=frames[1:], duration=times, disposal=2, **options)
    file.seek(0)
    return file


def fit_emoji(data):
    """絵文字の上限に収まるように縮めた画像。はじめから収まるものは、そのまま返す"""
    if len(data) <= EMOJI_LIMIT:
        return data
    picture = open_picture(data)
    if is_moving(picture) and is_long(picture):
        raise TooLargeError
    for size in EMOJI_SIZES:
        def shrink(frame, size=size):
            frame.thumbnail((size, size))
            return frame
        if is_moving(picture):
            shrunk = edit_frames(picture, shrink).getvalue()
        else:
            file = io.BytesIO()
            shrink(still(picture)).save(file, "PNG", optimize=True)
            shrunk = file.getvalue()
        if len(shrunk) <= EMOJI_LIMIT:
            return shrunk
    raise TooLargeError

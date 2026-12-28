import io
import re
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageDraw, ImageFont

FONT = "meiryo.ttc"
SIZE = (640, 235)
ICON_SIZE = (100, 100)
OUTLINE = 2
NAME_LIMIT = 10
DEFAULT_CARD = "m@ji☆"
CARDS = {
    1: "kazuta123-a", 2: "kazuta123-b", 3: DEFAULT_CARD, 4: "tomohiro0405", 5: "氷河", 6: "雪銀　翔", 7: "kazuta123-c"}
LABELS = {
    3: "m@ji☆(最初のデザイン)", 1: "kazuta123 その1", 2: "kazuta123 その2", 7: "kazuta123 その3", 4: "tomohiro0405", 5: "氷河",
    6: "雪銀　翔"}
CREDITS = {DEFAULT_CARD: "おあず", "kazuta123": "kazuta246"}
WHITE_TEXT = {"kazuta123-a", "kazuta123-b", "kazuta123-c", "tomohiro0405"}


@dataclass
class CardText:
    name: str
    level: str
    experience: str
    remaining: str
    credit: str


def known(card):
    """選んでいないか、今は無い背景なら、最初の背景"""
    return card if card in CARDS.values() else DEFAULT_CARD


def designer(card):
    """設定の画面に出す、背景の作者の名前"""
    return re.sub(r"-[abc]$", "", card)


def credit_name(card):
    """カードに書く、背景の作者の名前"""
    return CREDITS.get(designer(card), designer(card))


def _open_banner(banner):
    if not banner:
        return None
    try:
        return Image.open(io.BytesIO(banner)).convert("RGB").resize(SIZE)
    except (OSError, Image.DecompressionBombError):
        return None


def _open_icon(icon):
    try:
        picture = Image.open(io.BytesIO(icon))
        picture.load()
    except (OSError, Image.DecompressionBombError):
        picture = Image.open("imgs/noimg.png")
    return picture.convert("RGBA").resize(ICON_SIZE)


def draw(text, card, icon, banner=None):
    """カードのPNG。バナーがあれば背景に使い、読めなければcardの背景にする。バナーの上の文字は、色を選ばず読めるように縁取る"""
    picture = _open_banner(banner)
    if picture:
        color, outline, credit = "#ffffff", OUTLINE, None
    else:
        picture = Image.open(f"imgs/{card}.png")
        color, outline, credit = "#ffffff" if card in WHITE_TEXT else "#000000", 0, text.credit
    picture = picture.convert("RGBA")
    picture.alpha_composite(_open_icon(icon), (200, 10))
    picture = picture.convert("RGB")
    name = text.name[:NAME_LIMIT] + ("…" if len(text.name) > NAME_LIMIT else "")
    small, medium, large = (ImageFont.truetype(FONT, size) for size in (20, 30, 42))
    pen = ImageDraw.Draw(picture)
    style: Any = {"fill": color, "stroke_width": outline, "stroke_fill": "#000000"}
    pen.text((300, 60), name, font=medium, **style)
    pen.text((50, 110), text.level, font=large, **style)
    pen.text((50, 170), text.experience, font=medium, **style)
    pen.text((50, 210), text.remaining, font=small, **style)
    if credit:
        pen.text((50, 300), credit, font=small, fill=color)
    result = io.BytesIO()
    picture.save(result, "PNG")
    result.seek(0)
    return result

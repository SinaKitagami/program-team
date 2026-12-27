import json

import discord

from core import util as ut

BYTES_LIMIT = 10000
LENGTH_LIMIT = 4000
LENGTH_FLOOR = 200
OPTION_MARGIN = 16
TEXT_FLOOR = 1500
TEXT_BYTES = 8000
TOO_LONG = "長すぎます。日本語だけなら約2,600文字までにしてください。"
OPTION_LENGTHS = ((60, 60), (40, 40), (40, 0), (20, 0), (12, 0))
PART_LENGTHS = ((400, 60), (200, 60), (130, 40), (90, 30), (60, 20), (30, 10))


def size(components):
    """Discordが数える大きさの見積もり。選択肢は、送る形より1つあたり16バイトほど小さく数えられる"""
    options = sum(len(item.get("options") or []) for item in _walk(components))
    return len(json.dumps(components, separators=(",", ":"), ensure_ascii=False).encode()) - options * OPTION_MARGIN


def fits(text):
    """利用者が書いた文章を、途中で切らずに1つの画面に出せるか"""
    return len(text.encode()) <= TEXT_BYTES


def _walk(items):
    for item in items:
        yield item
        for name in ("components", "items", "options"):
            yield from _walk(item.get(name) or [])


def cut_bytes(text, limit):
    """limitバイトに収まるように切る。閉じていないコードの囲みは閉じる"""
    data = text.encode()
    if len(data) <= limit:
        return text
    text = data[:max(0, limit - len("…```".encode()))].decode(errors="ignore") + "…"
    return f"{text}```" if text.count("```") % 2 else text


def _cut_length(text, limit):
    """limit文字に収まるように切る。閉じていないコードの囲みは閉じる"""
    text = text[:limit - len("…```")] + "…"
    return f"{text}```" if text.count("```") % 2 else text


def _texts(items):
    return [item for item in items if item.get("type") == discord.ComponentType.text_display.value]


def _length(texts):
    return sum(len(item["content"]) for item in texts)


def _is_over(components, texts):
    return size(components) > BYTES_LIMIT or _length(texts) > LENGTH_LIMIT


def _shrink_parts(components, items, texts):
    """短い文章や折りたたみがたくさんあって収まらないとき、どれも同じ長さまで切る"""
    folds = [fold for item in items for fold in item.get("items") or [] if "label" in fold]
    for length, label in PART_LENGTHS:
        if not _is_over(components, texts):
            return
        for item in texts:
            if len(item["content"]) > length:
                item["content"] = _cut_length(item["content"], length)
        for fold in folds:
            fold["label"] = ut.cut(fold["label"], label)


def shrink(components):
    """長い文章から順に切り、足りなければ選択肢の表示名と説明も短くする"""
    items = list(_walk(components))
    texts = _texts(items)
    while (extra := _length(texts) - LENGTH_LIMIT) > 0:
        longest = max(texts, key=lambda item: len(item["content"]))
        length = len(longest["content"])
        if length <= LENGTH_FLOOR:
            break
        longest["content"] = _cut_length(longest["content"], max(LENGTH_FLOOR, length - extra))
    over = size(components) - BYTES_LIMIT
    while over > 0 and texts:
        longest = max(texts, key=lambda item: len(item["content"].encode()))
        length = len(longest["content"].encode())
        if length <= TEXT_FLOOR:
            break
        longest["content"] = cut_bytes(longest["content"], max(TEXT_FLOOR, length - over))
        over = size(components) - BYTES_LIMIT
    options = [option for item in items for option in item.get("options") or []]
    for label, description in OPTION_LENGTHS:
        if size(components) <= BYTES_LIMIT:
            break
        for option in options:
            option["label"] = ut.cut(option["label"], label)
            text = option.pop("description", None)
            if text and description:
                option["description"] = ut.cut(text, description)
    _shrink_parts(components, items, texts)
    return components


class Layout(discord.ui.LayoutView):
    """文字数のほかに、画面全体のデータの大きさも、Discordが受け取れる範囲に収める"""

    @property
    def is_cut(self):
        """大きすぎて、送るときに文章が切られるか"""
        components = super().to_components()
        return size(components) > BYTES_LIMIT or _length(_texts(_walk(components))) > LENGTH_LIMIT

    def to_components(self):
        return shrink(super().to_components())

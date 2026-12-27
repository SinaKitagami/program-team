"""日本時間で書かれた日時を読む"""
import datetime
import re
import unicodedata

from core import util as ut

UNITS = {"分": 60, "時間": 3600, "日": 86400, "週間": 7 * 86400}
DAYS = {"今日": 0, "明日": 1, "あした": 1, "明後日": 2, "あさって": 2}
WEEKDAYS = "月火水木金土日"
AFTER = re.compile(r"((?:\d{1,6}(?:分|時間|日|週間))+)後")
CLOCK = re.compile(r"(午前|午後)?(\d{1,2})(?::(\d{1,2})|時(?:(\d{1,2})分|(半))?)")
DATE = re.compile(r"(?:(\d{4})[/\-年])?(\d{1,2})[/\-月](\d{1,2})(?!\d)日?")
EXAMPLES = "`2026/12/31 22:00`、`明日9時`、`金曜 22:00`、`30分後`"


def _read_clock(text):
    """(時, 分)。時刻として読めなければNone"""
    found = CLOCK.fullmatch(text)
    if not found:
        return None
    half, hour, minute, minute_word, is_half = found.groups()
    hour, minute = int(hour), 30 if is_half else int(minute or minute_word or 0)
    if half and hour > 12:
        return None
    if half:
        hour = hour % 12 + (12 if half == "午後" else 0)
    return (hour, minute) if hour < 24 and minute < 60 else None


def _read_after(text, now):
    found = AFTER.fullmatch(text.replace(" ", ""))
    if not found:
        return None
    parts = re.findall(r"(\d+)(分|時間|日|週間)", found[1])
    return now + datetime.timedelta(seconds=sum(int(count) * UNITS[unit] for count, unit in parts))


def _split_day(text):
    """日と時刻に分ける。日を書いていなければ空"""
    for word in sorted(DAYS, key=len, reverse=True):
        if text.startswith(word):
            return word, text[len(word):]
    if found := re.match(rf"([{WEEKDAYS}])曜日?", text) or DATE.match(text):
        return found[0], text[found.end():]
    return "", text


def _read(text, now):
    if when := _read_after(text, now):
        return when
    day, rest = _split_day(text)
    clock = _read_clock(rest.replace(" ", "").lstrip("のT"))
    if clock is None:
        return None
    today = now.replace(hour=clock[0], minute=clock[1], second=0, microsecond=0)
    if not day:
        return today if today > now else today + datetime.timedelta(days=1)
    if day in DAYS:
        return today + datetime.timedelta(days=DAYS[day])
    if day[0] in WEEKDAYS:
        when = today + datetime.timedelta(days=(WEEKDAYS.index(day[0]) - now.weekday()) % 7)
        return when if when > now else when + datetime.timedelta(days=7)
    matched = DATE.fullmatch(day)
    if matched is None:
        return None
    year, month, date = matched.groups()
    when = today.replace(year=int(year or now.year), month=int(month), day=int(date))
    return when if year or when > now else when.replace(year=now.year + 1)


def read(text, now=None):
    """日時。読めなければNone。年や日を書いていなければ、次に来るもの"""
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()
    try:
        return _read(text, now or datetime.datetime.now(ut.JST))
    except (ValueError, OverflowError):
        return None

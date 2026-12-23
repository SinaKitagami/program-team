import re
import statistics

INVITE_REGEX = re.compile(r'(?:https?://)?discord(?:\.gg|(?:app)?\.com/+invite)/+([a-zA-Z0-9-]+)', re.IGNORECASE)
CUSTOM_EMOJI_REGEX = re.compile(r'<a?:[a-zA-Z0-9_]{2,32}:[0-9]{18,23}>')
UNICODE_EMOJI_REGEX = re.compile(r'[\U00002600-\U000027BF]|[\U0001f300-\U0001f64F]|[\U0001f680-\U0001f6FF]')

USER_MENTION_REGEX = re.compile(r'<@!?[0-9]{15,20}>')
ROLE_MENTION_REGEX = re.compile(r'<@&[0-9]{15,20}>')
MAX_MENTIONS = 5
MAX_ROLE_MENTIONS = 3


class MaliciousInput(Exception):
    """荒らしの可能性がある投稿"""

    def __init__(self, reason="Unknown reason", should_ban=False):
        super().__init__(reason)
        self.reason = reason
        self.should_ban = should_ban


def content_checker(bot, message):
    """問題のある投稿ならMaliciousInputを出す。転送された投稿の中身も調べる"""
    if message.mention_everyone:
        raise MaliciousInput("mentions at-everyone/at-here", True)
    if len(message.mentions) > MAX_MENTIONS:
        raise MaliciousInput("too many mentions")
    is_team = message.author.id in bot.team_sina
    for source in (message, *message.message_snapshots):
        _check_text(source.content, is_team)
    if not is_team:
        for snapshot in message.message_snapshots:
            for embed in snapshot.embeds:
                check_quote(str(embed.to_dict()))


def check_quote(text):
    """本人が書いていない文に招待リンクがあれば止める。本人の投稿ではないので、使用禁止にはしない"""
    if INVITE_REGEX.search(text):
        raise MaliciousInput("invite link")


def _check_text(content, is_team):
    if "@everyone" in content or "@here" in content:
        raise MaliciousInput("mentions at-everyone/at-here", True)
    if len(USER_MENTION_REGEX.findall(content)) > MAX_MENTIONS:
        raise MaliciousInput("too many mentions")
    if len(ROLE_MENTION_REGEX.findall(content)) > MAX_ROLE_MENTIONS:
        raise MaliciousInput("too many role mentions")

    if not is_team:
        invites = len(INVITE_REGEX.findall(content))
        if invites > 2:
            raise MaliciousInput("invite link (insta-ban)", True)
        if invites:
            raise MaliciousInput("invite link")

    lines = content.split("\n")
    if len(lines) > 10 and statistics.median(len(line) for line in lines) < 4:
        raise MaliciousInput("too many short lines")

    for regex, name, limit, ban_limit in (
            (CUSTOM_EMOJI_REGEX, "custom emoji spam", 10, 25), (UNICODE_EMOJI_REGEX, "unicode emoji spam", 20, 40)):
        count = len(regex.findall(content))
        if count > ban_limit:
            raise MaliciousInput(f"{name} (insta-ban)", True)
        if count > limit:
            raise MaliciousInput(name)

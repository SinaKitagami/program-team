import copy
import json
import time
from contextlib import asynccontextmanager
from types import MappingProxyType

TTL = 300
MAX_ROWS = 10000

GUILD_COLUMNS = ("commands", "hash", "levelupsendto", "reward", "jltasks", "lockcom", "sendlog",
                 "log_voice", "verified")
USER_COLUMNS = ("levcard", "gpoint", "sinapartner", "agree_to_gchat_tos", "gban", "gnick", "gcolor",
                "gmod", "gstar", "galpha", "gbanhist", "online_agreed", "premium_subscriber", "gchat-sign")
JSON_DEFAULTS = {"commands": {}, "hash": [], "reward": {}, "jltasks": {}, "lockcom": [], "memo": {},
                 "music_list": {}}


def decode(column, value):
    decoded = json.loads(value) if value else None
    return copy.copy(JSON_DEFAULTS[column]) if decoded is None else decoded


class Table:
    """1つの表の行を、最大5分メモリに持つ。JSONの列は読み込んだ形で返す"""

    def __init__(self, db, name, columns):
        self.db = db
        self.name = name
        self._select = f"SELECT {', '.join(f'`{column}`' for column in columns)} FROM `{name}` WHERE id = %s"
        self._rows = {}
        self._version = 0

    async def get(self, row_id):
        """返した行は書き換えない。変えるときはupdateかeditを使う"""
        expires, row = self._rows.get(row_id, (0, None))
        if expires > time.monotonic():
            return row
        version = self._version
        row = await self.db.fetchone(self._select, (row_id,))
        if row is None:
            return None
        row = MappingProxyType(
            {column: decode(column, value) if column in JSON_DEFAULTS else value for column, value in row.items()})
        if version == self._version:
            if len(self._rows) >= MAX_ROWS:
                self._rows.clear()
            self._rows[row_id] = (time.monotonic() + TTL, row)
        return row

    def forget(self, row_id=None):
        self._version += 1
        if row_id is None:
            self._rows.clear()
        else:
            self._rows.pop(row_id, None)

    async def update(self, row_id, **values):
        columns = ", ".join(f"`{column}` = %s" for column in values)
        try:
            await self.db.execute(f"UPDATE `{self.name}` SET {columns} WHERE id = %s", (*values.values(), row_id))
        finally:
            self.forget(row_id)

    @asynccontextmanager
    async def edit(self, row_id, column):
        """JSONの列を、ほかの変更と混ざらないように行を押さえて書き換える"""
        try:
            async with self.db.transaction() as cursor:
                await cursor.execute(f"SELECT `{column}` FROM `{self.name}` WHERE id = %s FOR UPDATE", (row_id,))
                row = await cursor.fetchone()
                value = decode(column, row[column])
                before = copy.deepcopy(value)
                yield value
                if value != before:
                    await cursor.execute(
                        f"UPDATE `{self.name}` SET `{column}` = %s WHERE id = %s", (json.dumps(value), row_id))
        finally:
            self.forget(row_id)


class Settings:
    def __init__(self, db):
        self.guilds = Table(db, "guilds", GUILD_COLUMNS)
        self.users = Table(db, "users", USER_COLUMNS)
        self.db = db

    def forget_all(self):
        self.guilds.forget()
        self.users.forget()

    async def create_guild(self, guild_id):
        """新しく作ったときだけTrueを返す"""
        return bool(await self.db.execute(
            "INSERT IGNORE INTO guilds (id, commands, hash, reward, jltasks, lockcom, verified)"
            " VALUES (%s, '{}', '[]', '{}', '{}', '[]', 0)", (guild_id,)))

    async def ensure_guild(self, guild_id):
        """一度も投稿の無いサーバーの行も作ってから、設定を返す"""
        row = await self.guilds.get(guild_id)
        if row is None:
            await self.create_guild(guild_id)
            row = await self.guilds.get(guild_id)
        return row

    async def create_user(self, user):
        """新しく作ったときだけTrueを返す"""
        return bool(await self.db.execute(
            "INSERT IGNORE INTO users (id, gpoint, memo, levcard, onnotif, sinapartner, gban, gnick,"
            " gcolor, gmod, gstar, galpha, gbanhist, online_agreed, agree_to_gchat_tos)"
            " VALUES (%s, 0, '{}', 'm@ji☆', '[]', 0, 0, %s, 0, 0, 0, 0, 'なし', 0, 0)",
            (user.id, user.name)))

    async def ensure_user(self, user):
        """一度も投稿していない人の行も作ってから、設定を返す"""
        row = await self.users.get(user.id)
        if row is None:
            await self.create_user(user)
            row = await self.users.get(user.id)
        return row

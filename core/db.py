import asyncio
from contextlib import asynccontextmanager

import aiomysql
import pymysql

RECYCLE_SECONDS = 600
CONNECT_SECONDS = 10
QUERY_SECONDS = 30


class NoAnswerError(pymysql.err.OperationalError):
    """決めた時間の間に終わらなかった"""


class Database:
    """MariaDBへの接続プール"""

    def __init__(self, *, host, user, password, db, port=3306):
        self.pool = None
        self._lock = asyncio.Lock()
        self._account = {"host": host, "port": port, "user": user, "password": password, "db": db}

    async def _get_pool(self):
        if self.pool is None:
            async with self._lock:
                if self.pool is None:
                    self.pool = await aiomysql.create_pool(
                        **self._account, autocommit=True, pool_recycle=RECYCLE_SECONDS,
                        connect_timeout=CONNECT_SECONDS,
                        cursorclass=aiomysql.cursors.DictCursor)
        return self.pool

    async def close(self):
        if self.pool is not None:
            self.pool.close()
            await self.pool.wait_closed()

    @asynccontextmanager
    async def _cursor(self):
        """時間を過ぎた接続は閉じるので、使い回さない"""
        try:
            async with asyncio.timeout(QUERY_SECONDS):
                pool = await self._get_pool()
                async with pool.acquire() as connection, connection.cursor() as cursor:
                    yield cursor
        except TimeoutError as error:
            raise NoAnswerError(f"{QUERY_SECONDS}秒の間に終わらなかった") from error

    async def _read(self, method, sql, args):
        async with self._cursor() as cursor:
            await cursor.execute(sql, args)
            return await getattr(cursor, method)()

    async def _read_again_once(self, method, sql, args):
        try:
            return await self._read(method, sql, args)
        except NoAnswerError:
            raise
        except (pymysql.err.OperationalError, pymysql.err.InterfaceError):
            return await self._read(method, sql, args)

    async def fetchone(self, sql, args=None):
        return await self._read_again_once("fetchone", sql, args)

    async def fetchall(self, sql, args=None):
        return await self._read_again_once("fetchall", sql, args)

    async def execute(self, sql, args=None):
        """変更した行の数を返す"""
        async with self._cursor() as cursor:
            return await cursor.execute(sql, args)

    async def executemany(self, sql, args):
        async with self._cursor() as cursor:
            return await cursor.executemany(sql, args)

    @asynccontextmanager
    async def transaction(self):
        """中の処理が最後まで終わったときだけ、まとめて反映する"""
        async with self._cursor() as cursor:
            await cursor.connection.begin()
            try:
                yield cursor
            except BaseException:
                if not cursor.connection.closed:
                    await cursor.connection.rollback()
                raise
            await cursor.connection.commit()

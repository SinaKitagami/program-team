import os
from pathlib import Path

import pymysql
import pytest
import pytest_asyncio
from pymysql.constants import CLIENT

import harness

DB_NAME = "sina_test"


def pytest_configure():
    missing = harness.missing_private_files()
    if missing:
        raise pytest.UsageError("リポジトリに無いファイルを先に置いてください: " + ", ".join(missing))
    os.chdir(harness.ROOT)


@pytest.fixture(scope="session")
def db_config():
    """TEST_DB_SCHEMAのフォルダーのSQLを名前順に流し、テスト用のDBを毎回作り直す"""
    schema = os.environ.get("TEST_DB_SCHEMA")
    if not schema:
        pytest.fail("TEST_DB_SCHEMAに、表の定義のフォルダーを指定してください")
    account = {
        "host": "127.0.0.1",
        "user": os.environ.get("TEST_DB_USER", "root"),
        "password": os.environ.get("TEST_DB_PASSWORD", ""),
    }
    files = sorted(Path(schema).glob("*.sql"))
    if not files:
        pytest.fail(f"{schema}にSQLのファイルが無い")
    with pymysql.connect(**account, client_flag=CLIENT.MULTI_STATEMENTS, autocommit=True) as connection:
        with connection.cursor() as cursor:
            statements = [
                f"DROP DATABASE IF EXISTS {DB_NAME};"
                f"CREATE DATABASE {DB_NAME} CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;"
                f"USE {DB_NAME};",
                *(path.read_text(encoding="utf-8") for path in files),
            ]
            for statement in statements:
                cursor.execute(statement)
                while cursor.nextset():
                    pass
    return {
        "DB_HOST": account["host"],
        "DB_USER": account["user"],
        "DB_PW": account["password"],
        "DB_NAME": DB_NAME,
    }


@pytest_asyncio.fixture(scope="session")
async def offline(db_config):
    async with harness.OfflineBot(harness.fake_config(**db_config)) as running:
        yield running


@pytest.fixture(scope="session")
def bot(offline):
    return offline.bot

"""利用者が指定したURLを取りに行くときに、サーバー内部のアドレスへの接続を断る"""
import asyncio
import ipaddress
import shutil
import socket
import urllib.error
import urllib.request
from contextvars import ContextVar
from urllib.parse import urlsplit

TIMEOUT = 30
_public_only = ContextVar("public_only", default=False)
_resolve = socket.getaddrinfo


class BlockedAddress(OSError):
    pass


class TooLarge(ValueError):
    pass


def _is_public(address):
    ip = ipaddress.ip_address(address.partition("%")[0])
    return (getattr(ip, "ipv4_mapped", None) or ip).is_global


def _getaddrinfo(host, *args, **kwargs):
    found = _resolve(host, *args, **kwargs)
    if _public_only.get() and not all(_is_public(row[4][0]) for row in found):
        raise BlockedAddress(f"内部のアドレス: {host}")
    return found


socket.getaddrinfo = _getaddrinfo


async def run_public(function, *args, **kwargs):
    """別のスレッドで動かす。その中の接続は、転送先も含めて公開のアドレスだけにする"""
    def call():
        _public_only.set(True)
        return function(*args, **kwargs)
    return await asyncio.to_thread(call)


async def check_url(url):
    """外部のプログラムに渡す前に、URLの接続先を確かめる"""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BlockedAddress(f"使えないURL: {url}")
    await run_public(socket.getaddrinfo, parts.hostname, parts.port or 443)


class _LimitedFile:
    def __init__(self, file, limit):
        self._file = file
        self._left = limit

    def write(self, data):
        self._left -= len(data)
        if self._left < 0:
            raise TooLarge("ファイルが大きすぎる")
        self._file.write(data)


def _download(url, path, limit):
    try:
        response = urllib.request.urlopen(url, timeout=TIMEOUT)
    except urllib.error.URLError as error:
        if isinstance(error.reason, BlockedAddress):
            raise error.reason from error
        raise
    with response, open(path, "wb") as file:
        shutil.copyfileobj(response, _LimitedFile(file, limit))


async def download(url, path, limit):
    await run_public(_download, url, path, limit)

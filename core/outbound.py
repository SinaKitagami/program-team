"""利用者が指定したURLを取りに行くための、公開のアドレスにだけつなぐプロキシ

転送先や、再生中にffmpegが開くURLも同じように確かめるため、通信はすべてここを通す
"""
import asyncio
import functools
import ipaddress
import logging
import shutil
import socket
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

logger = logging.getLogger("sina.outbound")

TIMEOUT = 30
CHUNK_SIZE = 64 * 1024
PORTS = {"http": 80, "https": 443}
JOB_SECONDS = 300

_jobs = ThreadPoolExecutor(16, thread_name_prefix="outbound")
_lookups = ThreadPoolExecutor(8, thread_name_prefix="lookup")


class BlockedAddressError(OSError):
    pass


class TooLargeError(ValueError):
    pass


class TooSlowError(OSError):
    pass


class AddressNotFoundError(BlockedAddressError):
    """名前からアドレスを引けない"""


def _is_own(ip):
    """このサーバー自身のアドレスか。自分のアドレスだけが、待ち受けに使える"""
    family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((str(ip), 0))
        except OSError:
            return False
    return True


def _is_public(address):
    ip = ipaddress.ip_address(address.partition("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return ip.is_global and not ip.is_multicast and not _is_own(ip)


async def _resolve(host, port) -> list[str]:
    """つないでよいアドレスの一覧。内部のアドレスが1つでもあれば断る"""
    try:
        found = await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(
            _lookups, functools.partial(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)), TIMEOUT)
    except (socket.gaierror, UnicodeError) as error:
        raise AddressNotFoundError(f"見つからないアドレス: {host}") from error
    addresses = [str(row[4][0]) for row in found]
    if not addresses or not all(map(_is_public, addresses)):
        raise BlockedAddressError(f"内部のアドレス: {host}")
    return addresses


async def _connect(host, port):
    error: Exception = OSError(f"つながらないアドレス: {host}")
    for address in await _resolve(host, port):
        try:
            return await asyncio.wait_for(asyncio.open_connection(address, port), TIMEOUT)
        except (TimeoutError, OSError) as failure:
            error = failure
    raise error


async def _copy(reader, writer):
    try:
        while data := await reader.read(CHUNK_SIZE):
            writer.write(data)
            await writer.drain()
        writer.write_eof()
    except (OSError, NotImplementedError):
        writer.close()


def _plain_request(method, url, version, headers):
    """プロキシ向けの依頼を、サーバーへ直接送る形にする。別の宛先に使い回されないよう、1回ごとに切る"""
    parts = urlsplit(url)
    if parts.scheme != "http" or not parts.hostname:
        raise ValueError(f"使えないURL: {url}")
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    kept = [line for line in headers if not line.lower().startswith(("connection:", "proxy-"))]
    request = "\r\n".join([f"{method} {target} {version}", *kept, "Connection: close", "", ""])
    return parts.hostname, parts.port or 80, request.encode("latin-1")


class PublicProxy:
    def __init__(self):
        self._server = None
        self._tasks = set()

    @property
    def url(self):
        if self._server is None:
            raise RuntimeError("プロキシが動いていない")
        return f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def start(self):
        if self._server is None:
            self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0)

    async def close(self):
        server, self._server = self._server, None
        if server is not None:
            server.close()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, *_error):
        await self.close()

    async def _accept(self, reader, writer):
        if self._server is None:
            writer.close()
            return
        task = asyncio.current_task()
        self._tasks.add(task)
        try:
            await self._relay(reader, writer)
        except BlockedAddressError as error:
            logger.warning("%s", error)
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except (TimeoutError, OSError, ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        finally:
            self._tasks.discard(task)
            writer.close()

    async def _relay(self, reader, writer):
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), TIMEOUT)
        first, *headers = head.decode("latin-1").split("\r\n")[:-2]
        method, target, version = first.split(" ")
        if method == "CONNECT":
            parts = urlsplit(f"//{target}")
            server_reader, server_writer = await _connect(parts.hostname, parts.port)
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:
            host, port, request = _plain_request(method, target, version, headers)
            server_reader, server_writer = await _connect(host, port)
            server_writer.write(request)
        sending = asyncio.create_task(_copy(reader, server_writer))
        try:
            await _copy(server_reader, writer)
        finally:
            sending.cancel()
            server_writer.close()


proxy = PublicProxy()


async def run(function, *args):
    """通信を伴う処理を、専用のスレッドで行う。functionの最初の引数はプロキシのURL。

    時間を過ぎたらプロキシを閉じて通信を切るので、遅い相手に付き合い続けない
    """
    async with PublicProxy() as own:
        job = _jobs.submit(function, own.url, *args)
        future = asyncio.wrap_future(job)
        done, _pending = await asyncio.wait({future}, timeout=JOB_SECONDS)
    if done:
        return future.result()
    if not job.cancel():
        await asyncio.wait({future})
        future.exception()
    raise TooSlowError("時間がかかりすぎた")


async def check_url(url):
    """通信を始める前に、断るURLをはっきり分ける"""
    try:
        parts = urlsplit(url)
        port = parts.port or PORTS.get(parts.scheme)
    except ValueError as error:
        raise BlockedAddressError(f"使えないURL: {url}") from error
    if parts.scheme not in PORTS or not parts.hostname:
        raise BlockedAddressError(f"使えないURL: {url}")
    await _resolve(parts.hostname, port)


class _LimitedFile:
    def __init__(self, file, limit):
        self._file = file
        self._left = limit

    def write(self, data):
        self._left -= len(data)
        if self._left < 0:
            raise TooLargeError("ファイルが大きすぎる")
        self._file.write(data)


def _open(url, proxy_url):
    handler = urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
    return urllib.request.build_opener(handler).open(url, timeout=TIMEOUT)


def _download(proxy_url, url, path, limit):
    with _open(url, proxy_url) as response, open(path, "wb") as file:
        shutil.copyfileobj(response, _LimitedFile(file, limit))


async def download(url, path, limit):
    await check_url(url)
    await run(_download, url, path, limit)

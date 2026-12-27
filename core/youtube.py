import asyncio
import time

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

RESULTS = 5
KEEP_SECONDS = 6 * 3600
MAX_WORDS = 500


class SearchError(Exception):
    pass


def execute(request):
    """HttpErrorの文にはURLが丸ごと入るので、要点だけの例外に置き換える"""
    try:
        return request.execute()
    except HttpError as error:
        raise SearchError(f"{error.status_code} {error.reason}") from None


class VideoSearch:
    """YouTubeの検索。1日に使える回数が少ないので、同じ言葉の結果はしばらくメモリに持つ"""

    def __init__(self, key):
        self._key = key
        self._found = {}
        self._lock = asyncio.Lock()

    def _request(self, words):
        with build("youtube", "v3", developerKey=self._key) as client:
            return execute(client.search().list(part="snippet", q=words, type="video", maxResults=RESULTS))["items"]

    async def find(self, words):
        """見つかった動画の一覧。同じ言葉が同時に来ても、調べるのは1回"""
        words = " ".join(words.split())
        async with self._lock:
            expires, videos = self._found.pop(words, (0, None))
            if expires <= time.monotonic():
                videos = await asyncio.to_thread(self._request, words)
                expires = time.monotonic() + KEEP_SECONDS
            self._found[words] = expires, videos
            if len(self._found) > MAX_WORDS:
                del self._found[next(iter(self._found))]
            return videos


def video_url(video):
    return f"https://www.youtube.com/watch?v={video['id']['videoId']}"

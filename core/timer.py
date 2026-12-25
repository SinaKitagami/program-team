import asyncio

MAX_WAIT = 300
RETRY_SECONDS = 30


class Timer:
    """予定の時刻まで待って動かす。checkは、時刻になったものを片付け、次の予定までの秒数を返す"""

    def __init__(self, check, logger, name):
        self._check = check
        self._logger = logger
        self._name = name
        self._changed = asyncio.Event()
        self._task = None

    def start(self):
        self._task = asyncio.create_task(self.run())

    def stop(self):
        self._task.cancel()

    def wake(self):
        """予定が変わったので、待ち直す"""
        self._changed.set()

    async def run(self):
        while True:
            self._changed.clear()
            try:
                wait = min(max(0, await self._check()), MAX_WAIT)
            except Exception:
                self._logger.exception("%sの確認に失敗した", self._name)
                wait = RETRY_SECONDS
            try:
                await asyncio.wait_for(self._changed.wait(), wait)
            except asyncio.TimeoutError:
                pass

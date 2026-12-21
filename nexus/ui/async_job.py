"""Cancellable Qt thread with its own network event loop."""

import asyncio
import threading
from contextlib import suppress

import httpx
from PyQt6.QtCore import QThread, pyqtSignal


class AsyncJob(QThread):
    update = pyqtSignal(str, object)

    def __init__(self) -> None:
        super().__init__()
        self.stopped = threading.Event()
        self._task: asyncio.Task | None = None

    async def _run(self) -> None:
        self._task = asyncio.current_task()
        try:
            if not self.stopped.is_set():
                await self.execute()
        finally:
            self._task = None

    async def execute(self) -> None:
        raise NotImplementedError(type(self).__name__)

    def run(self) -> None:
        try:
            asyncio.run(self._run())
        except asyncio.CancelledError:
            self.stopped.set()
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, AttributeError, TypeError, OSError):
            self.update.emit("offline", "")

    def cancel(self) -> None:
        self.stopped.set()
        task = self._task
        if task:
            with suppress(RuntimeError):
                task.get_loop().call_soon_threadsafe(task.cancel)

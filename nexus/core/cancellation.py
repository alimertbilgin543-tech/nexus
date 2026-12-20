"""Thread-safe cancellation signal with callbacks for blocking resources."""

from __future__ import annotations

import threading
from collections.abc import Callable


class CancellationEvent(threading.Event):
    """An Event that also lets active operations react when cancellation is requested."""

    def __init__(self) -> None:
        super().__init__()
        self._callback_lock = threading.RLock()
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next_callback_id = 0

    def set(self) -> None:
        super().set()
        with self._callback_lock:
            callbacks = tuple(self._callbacks.values())
            self._callbacks.clear()
        for callback in callbacks:
            try:
                callback()
            except Exception:
                # Cancellation should continue even if a resource cleanup hook fails.
                continue

    def add_callback(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Register a one-shot callback; return a function that unregisters it."""
        with self._callback_lock:
            if self.is_set():
                callback_id = None
            else:
                callback_id = self._next_callback_id
                self._next_callback_id += 1
                self._callbacks[callback_id] = callback

        if callback_id is None:
            callback()

        def unregister() -> None:
            if callback_id is not None:
                with self._callback_lock:
                    self._callbacks.pop(callback_id, None)

        return unregister

"""İlk anlamlı model parçası için süre sınırı."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

from nexus.core.types import safe_get


class ModelStartTimeout(TimeoutError):
    """Model ilk yanıtını süresinde vermedi."""


def first_output(
    open_stream: Callable[[], Iterator[Any]],
    deadline: float,
    cancel: threading.Event | None,
) -> tuple[Iterator[Any], Any]:
    """Açılışı bekle. İlk parçadan sonra akışı çağıran iş parçacığı devralır."""
    ready = threading.Event()
    guard = threading.Lock()
    abandoned = False
    output: tuple[Iterator[Any], Any] | None = None
    error: Exception | None = None

    def begin() -> None:
        nonlocal output, error
        stream = None
        try:
            if time.monotonic() >= deadline or (cancel and cancel.is_set()):
                return
            stream = open_stream()
            first = None
            spaces = ""
            for chunk in stream:
                if abandoned or (cancel and cancel.is_set()):
                    return
                message = safe_get(chunk, "message", {})
                content = safe_get(message, "content") or ""
                if (str(content).strip() or any(safe_get(message, key) for key in (
                    "thinking", "reasoning", "reasoning_content", "tool_calls",
                )) or safe_get(chunk, "done") or safe_get(chunk, "eval_count")):
                    first = chunk
                    break
                if content:
                    spaces = (spaces + str(content))[:4096]
            if spaces and first is not None:
                stream = _with_first(first, stream)
                first = {"message": {"content": spaces}}
            with guard:
                if not abandoned:
                    output = stream, first
                    stream = None
        except Exception as exc:
            error = exc
        finally:
            ready.set()
            close = getattr(stream, "close", None)
            if callable(close):
                close()

    threading.Thread(target=begin, name="NexusModelStart", daemon=True).start()
    while not ready.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0 or (cancel and cancel.is_set()):
            break
        ready.wait(min(0.05, remaining))
    with guard:
        if output is not None:
            return output
        abandoned = True
    if cancel and cancel.is_set():
        return iter(()), None
    if error is not None:
        raise error
    raise ModelStartTimeout("Model zamanında başlamadı. Ayarlardan bekleme süresini artırabilirsiniz.")


def _with_first(first: Any, stream: Iterator[Any]) -> Iterator[Any]:
    try:
        yield first
        yield from stream
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            close()

from __future__ import annotations

import threading
from collections.abc import Generator

from nexus.audio.stt import STTService
from nexus.audio.tts import TTSService
from nexus.core.config import Config


class AudioEngine:
    """Stable facade that combines independent speech input and output services."""
    def __init__(self, config: Config) -> None:
        self.config = config
        self.tts = TTSService(config)
        self.stt = STTService(config)
        self.last_error: str | None = None

    def speak_stream(
        self, text_gen: Generator[str, None, None],
        cancel_event: threading.Event | None = None,
    ) -> bool:
        result = self.tts.speak_stream(text_gen, cancel_event=cancel_event)
        self.last_error = self.tts.last_error
        return result

    def listen(
        self, *, hands_free: bool = False, cancel_event: threading.Event | None = None,
    ) -> str:
        return self.stt.listen(hands_free=hands_free, cancel_event=cancel_event)

"""Gerçek ses ve ağ servislerine bağlanmadan uç durumları denetle."""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import speech_recognition as sr

from nexus.audio.stt import STTService
from nexus.core.agent import NexusAgent
from nexus.core.config import Config
from nexus.core.startup import ModelStartTimeout, first_output


class Microphone(sr.AudioSource):
    SAMPLE_RATE = 16000
    SAMPLE_WIDTH = 2
    CHUNK = 1600

    def __init__(self, frames: list[int]) -> None:
        self.frames = iter(frames)
        self.stream = None

    def __enter__(self) -> Microphone:
        self.stream = self
        return self

    def __exit__(self, *args: object) -> None:
        self.stream = None

    def read(self, size: int) -> bytes:
        return next(self.frames, 0).to_bytes(2, "little") * size


def test_hands_free_short_pause_and_long_phrase(monkeypatch: pytest.MonkeyPatch) -> None:
    # 8 saniye konuşma, 1,4 saniye boşluk, 7 saniye konuşma ve bitiş.
    frames = [0] * 7 + [3000] * 80 + [0] * 14 + [4500] * 70 + [0] * 30
    monkeypatch.setattr(sr, "Microphone", lambda: Microphone(frames))
    captured = []

    def recognize(_self: sr.Recognizer, audio: sr.AudioData, language: str) -> str:
        captured.append((audio, language))
        return "first and second"

    monkeypatch.setattr(sr.Recognizer, "recognize_google", recognize)
    service = STTService(Config(SPEECH_BACKEND="google", LANGUAGE="en"))
    assert service.listen(hands_free=True) == "first and second"
    assert len(captured) == 1
    audio, language = captured[0]
    assert language == "en-US"
    assert len(audio.frame_data) / (audio.sample_width * audio.sample_rate) > 16
    assert (4500).to_bytes(2, "little") * 1600 in audio.frame_data


def test_unfinished_audio_never_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sr, "Microphone", lambda: Microphone([0] * 7 + [5000] * 1300))
    monkeypatch.setattr(sr.Recognizer, "recognize_google", lambda *a, **kw: pytest.fail("Yarım kayıt"))
    service = STTService(Config(SPEECH_BACKEND="google"))
    with pytest.raises(TimeoutError):
        service.listen(hands_free=True)
    cancel = threading.Event()
    cancel.set()
    assert service.listen(hands_free=True, cancel_event=cancel) == ""


def test_deadline_skips_empty_frames_and_closes_late_result() -> None:
    release, closed = threading.Event(), threading.Event()

    def delayed() -> Iterator[dict]:
        try:
            yield {"message": {"content": ""}}
            yield {"message": {"content": "  "}}
            release.wait(2)
            yield {"message": {"content": "geç"}}
        finally:
            closed.set()

    try:
        with pytest.raises(ModelStartTimeout):
            first_output(delayed, time.monotonic() + 0.15, None)
    finally:
        release.set()
    assert closed.wait(1)


def test_deadline_stops_at_thought_even_when_answer_takes_longer() -> None:
    agent = NexusAgent.__new__(NexusAgent)
    agent.model = "demo"
    agent.config = Config()
    agent.config.MODEL_START_TIMEOUT = 0.15
    events = []
    agent.answer_started_callback = lambda: events.append("answer")
    agent.thinking_callback = events.append

    def delayed(**kwargs: object) -> Iterator[dict]:
        yield {"message": {"reasoning_content": "ilk"}}
        time.sleep(0.2)
        yield {"message": {"content": "  <th"}}
        yield {"message": {"content": "ink>ikinci</think>son"}}

    agent._chat = delayed
    assert "".join(agent._stream([])).strip() == "son"
    assert events == ["ilk", "ikinci", "answer"]


def test_new_settings_persist_and_validate(tmp_path: Path) -> None:
    options = dict(DATABASE_FILE=str(tmp_path / "settings.db"), MEMORY_FILE=str(tmp_path / "m.json"),
                   SETTINGS_FILE=str(tmp_path / "s.json"), HISTORY_FILE=str(tmp_path / "h.json"))
    config = Config(**options, MODEL_START_TIMEOUT=405, HANDS_FREE_PAUSE=3.5, LANGUAGE="es")
    config.save_settings()
    restored = Config(**options)
    restored.load_settings()
    assert (restored.MODEL_START_TIMEOUT, restored.HANDS_FREE_PAUSE, restored.LANGUAGE) == (405, 3.5, "es")
    config.MODEL_START_TIMEOUT, config.HANDS_FREE_PAUSE, config.LANGUAGE = -10, 20, "x"
    config.save_settings()
    other = Config(**options)
    other.load_settings()
    assert (other.MODEL_START_TIMEOUT, other.HANDS_FREE_PAUSE, other.LANGUAGE) == (5, 5.0, "tr")
    for instance in (config, restored, other):
        instance.ensure_database().close_thread_connection()


def test_vosk_keeps_intermediate_phrases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    decoder = SimpleNamespace(
        AcceptWaveform=lambda data: len(data) == 8000,
        Result=lambda: '{"text":"ilk"}',
        FinalResult=lambda: '{"text":"ikinci"}',
    )
    monkeypatch.setenv("VOSK_MODEL_PATH", str(tmp_path))
    monkeypatch.setitem(sys.modules, "vosk", SimpleNamespace(
        Model=lambda path: object(), KaldiRecognizer=lambda model, rate: decoder,
    ))
    audio = sr.AudioData(bytes(9000), 16000, 2)
    assert STTService(Config())._recognize_vosk(audio) == "ilk ikinci"


def test_thought_only_is_not_returned_as_reply() -> None:
    agent = NexusAgent.__new__(NexusAgent)
    agent.model = "demo"
    agent.config = Config()
    agent._chat = lambda **kw: iter([{"message": {"thinking": "gizli"}}, {"done": True}])
    answer = "".join(agent._stream([]))
    assert "gizli" not in answer and "Yanıt sınırını" in answer


def test_ollama_tool_call_keeps_metadata_and_first_piece() -> None:
    agent = NexusAgent.__new__(NexusAgent)
    agent._ollama_client_lock = threading.RLock()
    agent.config = Config()
    messages = []
    agent.thinking_callback = messages.append
    tool = {"function": {"name": "web_ara", "arguments": {"sorgu": "demo"}}}

    def chat(**kwargs: object) -> Iterator[dict]:
        assert kwargs["stream"] is True
        yield {"message": {"thinking": "işlem"}}
        yield {"message": {"content": "A"}}
        yield {"message": {"content": "B", "tool_calls": [tool]}}
        yield {"done": True, "prompt_eval_count": 42}

    agent._ollama_client = SimpleNamespace(chat=chat)
    result = agent._ollama_chat(tools=[tool])
    assert result["prompt_eval_count"] == 42 and messages == ["işlem"]
    assert result["message"]["content"] == "AB"
    assert result["message"]["tool_calls"] == [tool]


@pytest.mark.parametrize("stream", [True, False])
def test_external_provider_start_timeout(monkeypatch: pytest.MonkeyPatch, stream: bool) -> None:
    cancelled = threading.Event()

    class SlowProvider:
        def __init__(self, *args: object, **kwargs: object) -> None:
            self.started = threading.Event()

        def chat(self, **kwargs: object) -> object:
            self.started.set()
            cancelled.wait(2)
            result = {"message": {"content": "geç gelen"}}
            return iter([result]) if kwargs.get("stream") else result

        def cancel(self) -> None:
            cancelled.set()

    monkeypatch.setattr("nexus.core.agent.OpenAICompatibleProvider", SlowProvider)
    agent = NexusAgent.__new__(NexusAgent)
    agent.model = "openai:demo"
    agent.config = Config()
    agent.config.MODEL_START_TIMEOUT = 0.2
    agent._provider_lock = threading.RLock()
    agent._active_openai_providers = set()
    with pytest.raises(ModelStartTimeout):
        if stream:
            list(agent._stream([]))
        else:
            agent._chat(messages=[])
    assert cancelled.wait(1)

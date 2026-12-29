"""Portable text beta isolation, optional services and localized controls."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus.audio.stt import STTService
from nexus.audio.tts import TTSService
from nexus.core.config import Config, user_data_directory
from nexus.core.edition import SEARCH_UNAVAILABLE, VOICE_UNAVAILABLE, is_text_beta
from nexus.core.labels import label
from nexus.core.languages import LANGUAGES
from nexus.core.memory import MemoryManager
from nexus.tools.web import WebService
from nexus.ui.main_window import NexusWindow


@pytest.fixture
def text_beta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = tmp_path / "beta-text.marker"
    marker.write_text("test")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path))


def test_profile_and_features(text_beta: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert is_text_beta()
    assert Path(user_data_directory()) == tmp_path / "NexusTextBeta2"
    monkeypatch.setattr(Config, "_load_endpoint_key", lambda self: None)
    config = Config(AUTO_WEB_SEARCH=True, VOICE_RESPONSE_ENABLED=True)
    config.save_settings()
    reopened = Config()
    reopened.load_settings()
    assert not reopened.AUTO_WEB_SEARCH and not reopened.VOICE_RESPONSE_ENABLED
    assert WebService.web_search("example") == SEARCH_UNAVAILABLE
    tts = TTSService(config)
    assert not tts.speak_stream(text for text in ["test"])
    assert tts.last_error == VOICE_UNAVAILABLE
    with pytest.raises(RuntimeError, match="metin betasında"):
        STTService(config).listen()
    config.ensure_database().close_thread_connection()
    reopened.ensure_database().close_thread_connection()


@pytest.mark.parametrize("code", LANGUAGES)
def test_unavailable_messages_localized(code: str) -> None:
    for text in (VOICE_UNAVAILABLE, SEARCH_UNAVAILABLE):
        assert bool(label(text, code))
        if code != "tr":
            assert label(text, code) != text


def test_beta_window_controls(
    text_beta: None, qt_app: object, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance()
    config = Config()
    memory = MemoryManager(config)
    agent = SimpleNamespace(config=config, memory=memory, model="offline")
    monkeypatch.setattr("nexus.ui.main_window.NexusAgent", lambda **_kw: agent)
    monkeypatch.setattr(NexusWindow, "_check_connection", lambda _self: None)
    window = NexusWindow()
    try:
        window.resize(900, 680)
        window.show()
        app.processEvents()
        assert window._btn_send.isEnabled()
        for busy in (True, False):
            window._set_busy(busy)
            assert not window._btn_listen.isEnabled()
            assert not window._auto_web_checkbox.isEnabled()
            assert not window._hands_free_checkbox.isEnabled()
            assert not window._auto_tts_checkbox.isEnabled()
        window._listen()
        assert window._listen_worker is None
        window._speak_latest_answer()
        assert window._speak_worker is None
    finally:
        window.close()
        config.ensure_database().close_thread_connection()

"""Beta privacy defaults and explicit web requests."""

import json
from pathlib import Path

import pytest

from nexus.core.config import Config
from nexus.core.router import IntentRouter


@pytest.mark.parametrize("stored", [None, True, False])
@pytest.mark.parametrize("legacy", [False, True])
def test_web_preference_survives_restart(tmp_path: Path, monkeypatch, stored, legacy):
    monkeypatch.setattr(Config, "_load_endpoint_key", lambda self: None)
    paths = {
        "DATABASE_FILE": str(tmp_path / "profile.sqlite3"),
        "HISTORY_FILE": str(tmp_path / "history.json"),
        "MEMORY_FILE": str(tmp_path / "memory.json"),
        "SETTINGS_FILE": str(tmp_path / "settings.json"),
    }
    if stored is not None:
        if legacy:
            Path(paths["SETTINGS_FILE"]).write_text(json.dumps({"auto_web_search": stored}))
        else:
            previous = Config(**paths, AUTO_WEB_SEARCH=stored)
            previous.save_settings()
            previous.ensure_database().close_thread_connection()
    profile = Config(**paths)
    profile.load_settings()
    assert profile.AUTO_WEB_SEARCH is (stored is True)
    profile.save_settings()
    profile.ensure_database().close_thread_connection()
    reopened = Config(**paths)
    reopened.load_settings()
    assert reopened.AUTO_WEB_SEARCH is (stored is True)
    reopened.ensure_database().close_thread_connection()


def test_model_router_cannot_enable_automatic_web_search():
    def suggest_web(**kwargs):
        return {"message": {"content": '{"type":"WEB_SEARCH","complexity":"SIMPLE"}'}}

    config = Config()
    router = IntentRouter(config, "offline", chat_callable=suggest_web)
    assert router.route("Who is currently the president of Brazil?")["type"] == "CHAT"
    assert router.route("Tell me about this file")["type"] == "CHAT"
    assert router.route("Search online for current news")["type"] == "WEB_SEARCH"
    config.AUTO_WEB_SEARCH = True
    assert router.route("Who is currently the president of Brazil?")["type"] == "WEB_SEARCH"

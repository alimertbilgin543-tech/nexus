"""Offline, no pulls, no installer and no access to a real profile."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QFileDialog, QMessageBox, QWidget

from nexus.core import catalog
from nexus.core.config import Config
from nexus.core.labels import label
from nexus.core.languages import LANGUAGES
from nexus.main import first_launch
from nexus.ui import catalog as dialogs
from nexus.ui.starter import TASKS, StarterDialog


def test_first_launch_preserves_legacy_profiles(tmp_path: Path) -> None:
    config = Config(DATABASE_FILE=str(tmp_path / "db"), MEMORY_FILE=str(tmp_path / "memory"),
                    HISTORY_FILE=str(tmp_path / "history"), SETTINGS_FILE=str(tmp_path / "settings"))
    assert first_launch(config)
    Path(config.SETTINGS_FILE).touch()
    assert not first_launch(config)


def test_official_catalog_and_hints(monkeypatch: pytest.MonkeyPatch) -> None:
    assert len(catalog.LIBRARY) == len(catalog.CATALOG)
    assert all(m.url.startswith("https://ollama.com/library/") and m.mb > 0 for m in catalog.CATALOG)
    assert catalog.ram_hint(0, 500) == catalog.ram_hint(500, None) == "Bilinmiyor"
    assert catalog.ram_hint(1_000_000_000, 8_000_000_000) != catalog.ram_hint(1_000_000_000, 500)
    monkeypatch.setenv("OLLAMA_HOST", "https://models.invalid")
    assert not catalog.local_endpoint()
    for code in LANGUAGES:
        if code != "tr":
            for key in ["Model mağazası", "Modeli kullan", "Taslağı hazırla", "İndir",
                        *(text for pair in TASKS.values() for text in pair)]:
                assert label(key, code) != key


@pytest.mark.parametrize("found", [False, True])
def test_disconnected_service(monkeypatch: pytest.MonkeyPatch, found: bool) -> None:
    monkeypatch.setattr(catalog, "detected", lambda: found)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline")

    async def check() -> None:
        async with httpx.AsyncClient(base_url=catalog.LOCAL_URL, transport=httpx.MockTransport(refuse)) as client:
            info = await catalog.inspect_local(client)
            assert not info.online and info.found is found
            assert ("algılanamadı" in dialogs.help_text(info)) is (not found)

    asyncio.run(check())


@pytest.mark.parametrize("case", ["ok", "space", "quota", "disk", "connection", "bad", "cut"])
def test_local_pull_protocol(monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    requests = []
    monkeypatch.setattr(catalog, "free_space", lambda: 0 if case == "space" else 20_000_000_000)

    def reply(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        assert request.url.host == "127.0.0.1"
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"name": "local", "size": 75}, {"name": "service:cloud"}, {"name": "r", "remote_host": "r"},
            ]})
        assert request.url.path == "/api/pull"
        assert json.loads(request.content) == {"model": "gemma3:4b", "stream": True}
        if case == "quota":
            return httpx.Response(429)
        if case == "disk":
            return httpx.Response(200, json={"error": "no space left on device"})
        if case == "connection":
            return httpx.Response(200, json={"error": "connection lost"})
        if case == "bad":
            return httpx.Response(404)
        return httpx.Response(200, text='{"total":5300000000,"completed":12000}\n'
                              + ("" if case == "cut" else '{"status":"success"}\n'))

    async def check() -> None:
        async with httpx.AsyncClient(base_url=catalog.LOCAL_URL, transport=httpx.MockTransport(reply)) as client:
            info = await catalog.inspect_local(client)
            assert info.models == {"local": 75}
            with pytest.raises(catalog.PullFailure):
                await catalog.pull(client, "../unlisted", lambda *_: None)
            assert requests == ["/api/tags"]
            progress = []

            def track(done: int, total: int) -> None:
                progress.append((done, total))

            if case == "ok":
                await catalog.pull(client, "gemma3:4b", track)
                assert progress == [(12000, 5300000000)]
            else:
                error = {"space": "disk", "quota": "Kota", "disk": "disk", "bad": "indirilemedi"}
                with pytest.raises(catalog.PullFailure, match=error.get(case, "Bağlantı")):
                    await catalog.pull(client, "gemma3:4b", track)
                if case == "space":
                    assert requests == ["/api/tags"]

    asyncio.run(check())


def idle(view: dialogs.LocalLibraryDialog) -> None:
    for _ in range(150):
        QTest.qWait(15)
        if view.worker is None:
            return
    pytest.fail("background job did not finish")


def test_setup_retry_and_skip(qt_app: object, monkeypatch: pytest.MonkeyPatch) -> None:
    parent = QWidget()
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    steps = iter([catalog.Inventory(False, False, {}, None, None),
                  catalog.Inventory(True, True, {"qwen2.5:7b": 5}, None, None)])

    async def inspect(client: httpx.AsyncClient) -> catalog.Inventory:
        return next(steps)

    monkeypatch.setattr(dialogs, "inspect_local", inspect)
    d = dialogs.SetupDialog(parent, "qwen2.5:7b", [])
    d.show()
    idle(d)
    assert not d.use.isEnabled() and d.install.isVisible()
    d.refresh.click()
    idle(d)
    assert d.use.isEnabled() and d.combo.currentText() == "qwen2.5:7b"
    QTest.keyClick(d, Qt.Key.Key_Escape)
    assert not d.isVisible() and not d.result()


def test_store_filter_consent_and_cancel(qt_app: object, monkeypatch: pytest.MonkeyPatch) -> None:
    parent = QWidget()
    calls = []

    async def inspect(client: httpx.AsyncClient) -> catalog.Inventory:
        return catalog.Inventory(True, True, {"qwen2.5:7b": 10}, None, None)

    async def slow(client: httpx.AsyncClient, tag: str, progress: object) -> None:
        calls.append(tag)
        await asyncio.sleep(60)

    monkeypatch.setattr(dialogs, "inspect_local", inspect)
    monkeypatch.setattr(dialogs, "pull", slow)
    d = dialogs.StoreDialog(parent)
    d.show()
    idle(d)
    d.group.setCurrentIndex(1)
    assert d.table.rowCount() == 1 and not d.download.isEnabled()
    d.group.setCurrentIndex(0)
    d.search.setText("gemma3:4b")
    assert d.tag() == "gemma3:4b" and d.download.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    d.download.click()
    assert not calls and not d.worker
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    d.download.click()
    for _ in range(80):
        QTest.qWait(15)
        if calls:
            break
    d.stop.click()
    idle(d)
    assert calls == ["gemma3:4b"] and d.download.isEnabled()
    d.reject()


def test_starter_keeps_workspace_boundary(qt_app: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    parent = QWidget()
    root = tmp_path / "allowed"
    root.mkdir()
    d = StarterDialog(parent, [str(root)], {".txt", ".py", ".pdf"})
    d.show()
    for i, ext in enumerate([".py", ".pdf", ".txt"]):
        d.task.setCurrentIndex(i)
        assert not d.prepare.isEnabled() and d.prompt.toPlainText()
        for directory in [tmp_path, root]:
            path = directory / ("example" + ext)
            path.touch()
            monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_, p=path: ([str(p)], ""))
            d.choose.click()
            assert d.prepare.isEnabled() == (directory == root)
        d.prompt.clear()
        assert not d.prepare.isEnabled()
    d.reject()

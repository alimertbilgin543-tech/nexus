"""Regression coverage for reviewed file groups and strictly local model timings."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget

from nexus.core.batch_edits import Change, Source, apply_batch, parse_response, undo_batch
from nexus.core.benchmark import OPTIONS, compare, local_model, measure
from nexus.core.config import Config
from nexus.core.labels import label
from nexus.core.languages import LANGUAGES
from nexus.core.memory import MemoryManager
from nexus.tools.files import FileService
from nexus.ui import batch_review, benchmark
from nexus.ui.dialogs import UndoHistoryDialog
from nexus.ui.i18n import install_qt_language


@pytest.fixture
def memory(tmp_path: Path) -> Iterator[MemoryManager]:
    workspace = tmp_path / "project"
    workspace.mkdir()
    config = Config(
        ALLOWED_ROOTS=[str(workspace)], DATABASE_FILE=str(tmp_path / "db.sqlite"),
        HISTORY_FILE=str(tmp_path / "history.json"), MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "config.json"), UNDO_DIR=str(tmp_path / "undo"),
    )
    yield MemoryManager(config)
    config.ensure_database().close_thread_connection()


@pytest.fixture
def changes(memory: MemoryManager) -> list[Change]:
    root = Path(memory.config.ALLOWED_ROOTS[0])
    paths = [root / "a.py", root / "b.md", root / ".env.txt"]
    for path in paths:
        path.write_bytes(b"old")
    return [Change(Source(str(p.resolve()), "old"), "new-private-" + p.name) for p in paths]


def test_fence_order_and_line_ends() -> None:
    files = [Source("a", "\ufeffold\r\n"), Source("b", "unchanged")]
    response = "~~~file-1\nnew\n~~~\n~~~file-2\nunchanged\n~~~"
    assert parse_response(files, response) == [Change(files[0], "\ufeffnew\r\n")]
    for malformed in [response[:-1], response + "\nmore", response.replace("file-2", "../out"),
                      response.replace("file-1", "file-2"), response.replace("new", "")]:
        with pytest.raises(ValueError):
            parse_response(files, malformed)


def test_group_preflight(memory: MemoryManager, changes: list[Change], tmp_path: Path) -> None:
    outside = tmp_path / "x"
    outside.write_bytes(b"old")
    for last in [Change(Source(str(outside), "old"), "no"), changes[0]]:
        assert apply_batch(memory, [changes[0], last]).status == "conflict"
    Path(changes[1].source.path).write_bytes(b"external")
    assert apply_batch(memory, changes).status == "conflict"
    assert Path(changes[0].source.path).read_bytes() == outside.read_bytes() == b"old"
    assert not memory.list_undo_records()


@pytest.mark.parametrize("external", [True, False])
def test_rollback_or_report_pending(
    memory: MemoryManager, changes: list[Change], monkeypatch: pytest.MonkeyPatch, external: bool,
) -> None:
    first, second = (Path(c.source.path) for c in changes[:2])
    write = FileService.write_file

    def race(path: str, content: str, **kw: object) -> str:
        if path == str(second):
            second.write_bytes(b"external")
            if external:
                first.write_bytes(b"external")
        return write(path, content, **kw)

    monkeypatch.setattr(FileService, "write_file", race)
    outcome = apply_batch(memory, changes[:2])
    assert outcome.status == ("partial" if external else "failed")
    assert first.read_bytes() == (b"external" if external else b"old")
    assert second.read_bytes() == b"external"
    assert memory.list_undo_records()[0]["undone"] is (not external)


def test_restore_checks_all_backups(memory: MemoryManager, changes: list[Change]) -> None:
    assert apply_batch(memory, changes[:2]).status == "saved"
    records = memory.list_undo_records()
    ids = {r["id"] for r in records}
    group = records[0]["batch_id"]
    assert len(ids) == 2 and records[1]["batch_id"] == group
    assert undo_batch(memory, group, set()).status == "conflict"
    backup = Path(records[1]["backup_path"])
    backup.write_bytes(b"unexpected")
    assert undo_batch(memory, group, ids).status == "conflict"
    assert all(Path(c.source.path).read_text() == c.proposed for c in changes[:2])
    backup.write_bytes(b"old")
    assert undo_batch(memory, group, ids).status == "undone"
    assert all(Path(c.source.path).read_bytes() == b"old" for c in changes)
    assert undo_batch(memory, group, ids).status == "conflict"
    rows = memory.config.ensure_database().connection().execute("SELECT arguments_json FROM audit_log")
    logs = [row[0] for row in rows]
    assert len(logs) == 4 and "new-private" not in "".join(logs)


def test_partial_undo_retries_remaining(
    memory: MemoryManager, changes: list[Change], monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert apply_batch(memory, changes[:2]).status == "saved"
    records = memory.list_undo_records()
    group = records[0]["batch_id"]
    original = FileService.undo_record

    def interrupt(db: object, record: dict, digest: str, roots: list[str]) -> str:
        if record["id"] == records[1]["id"]:
            raise OSError()
        return original(db, record, digest, roots)

    with monkeypatch.context() as patch:
        patch.setattr(FileService, "undo_record", interrupt)
        result = undo_batch(memory, group, {r["id"] for r in records})
        assert result.status == "partial" and result.paths == (records[1]["target_path"],)
    assert undo_batch(memory, group, {records[1]["id"]}).status == "undone"


def test_sensitive_denial_selection_and_history(
    qt_app: object, memory: MemoryManager, changes: list[Change], monkeypatch: pytest.MonkeyPatch,
) -> None:
    parent = QWidget()
    view = batch_review.BatchReviewDialog(memory, changes, parent)
    view.show()
    assert not view.apply.isEnabled()
    asked = []
    monkeypatch.setattr(batch_review, "_confirm", lambda _, title, paths: asked.append(title))
    monkeypatch.setattr(batch_review, "report", lambda *_: None)
    view.files.item(2).setCheckState(Qt.CheckState.Checked)
    view.apply.click()
    assert asked == ["⚠️ HASSAS DOSYA"]
    assert not memory.list_undo_records()
    view.files.item(2).setCheckState(Qt.CheckState.Unchecked)
    view.files.item(1).setCheckState(Qt.CheckState.Checked)
    view.files.setCurrentRow(1)
    assert view.full.toPlainText() == changes[1].proposed
    assert "-old" in view.compare.toPlainText()
    monkeypatch.setattr(batch_review, "_confirm", lambda *_: True)
    view.apply.click()
    assert [Path(c.source.path).read_text() for c in changes] == ["old", changes[1].proposed, "old"]
    history = UndoHistoryDialog(memory, parent)
    history.show()
    history.record_list.setCurrentRow(0)
    assert history.restore.isVisible()
    history.restore.click()
    assert all(Path(c.source.path).read_text() == "old" for c in changes)


MODEL = {"name": "local", "digest": "abc", "details": {"format": "gguf"}}


@pytest.mark.parametrize("key,value", [
    ("remote_host", "server"), ("remote_model", "remote"), ("name", "m:cloud"),
    ("name", "m:2b-cloud"), ("capabilities", ["embedding"]), ("details", {}),
])
def test_skip_remote_and_non_text(key: str, value: object) -> None:
    assert not local_model({**MODEL, key: value})


@pytest.mark.parametrize("case", ["ok", "no_stats", "different", "cloud", "incomplete"])
def test_measurements(case: str) -> None:
    sent = []

    def reply(request: httpx.Request) -> httpx.Response:
        url = request.url.path
        if url == "/api/tags":
            return httpx.Response(200, json={"models": [MODEL]})
        if url == "/api/show":
            return httpx.Response(200, json={
                **MODEL, "model_info": {"general.architecture": "qwen"},
                "remote_host": "remote" if case == "cloud" else "",
            })
        if url == "/api/generate":
            sent.append(json.loads(request.content))
            last = {"done": True} if case == "no_stats" else {"done": True, "eval_count": 15, "eval_duration": 500000000}
            data = '{"response":"text"}\n' + ("" if case == "incomplete" else json.dumps(last))
            return httpx.Response(200, text=data)
        assert url == "/api/ps"
        return httpx.Response(200, json={"models": [{**MODEL, "size_vram": 100 if case == "ok" else None}]})

    async def run() -> None:
        async with httpx.AsyncClient(base_url="http://localhost", transport=httpx.MockTransport(reply)) as client:
            if case in ("different", "cloud", "incomplete"):
                with pytest.raises(ValueError):
                    await measure(client, "local", "bad" if case == "different" else "abc", "same", 1)
                assert bool(sent) == (case == "incomplete")
                return
            measured = await measure(client, "local", "abc", "same", 1)
            assert 0 <= measured.first <= measured.elapsed
            assert measured.speed == (30 if case == "ok" else None)
            assert measured.vram == (100 if case == "ok" else None)
            assert sent == [{"model": "local", "stream": True, "prompt": "same", "options": OPTIONS}]

    asyncio.run(run())


def test_local_only_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    events = []
    original = httpx.AsyncClient

    def client(**kwargs: object) -> httpx.AsyncClient:
        assert kwargs == {"base_url": "http://127.0.0.1:11434", "trust_env": False, "follow_redirects": False}

        def fail(req: httpx.Request) -> httpx.Response:
            assert req.url.path == "/api/tags"
            raise httpx.ReadTimeout("offline")

        return original(transport=httpx.MockTransport(fail), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    asyncio.run(compare({"one": "1", "two": "2"}, "prompt", 1, lambda k, v: events.append(k)))
    assert events == ["start", "timeout", "start", "timeout"]


def test_benchmark_close_cancels(qt_app: object, monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(*args: object) -> None:
        await asyncio.sleep(30)

    monkeypatch.setattr(benchmark, "compare", slow)
    parent = QWidget()
    view = benchmark.BenchmarkDialog(parent, 60)
    view.show()
    QTest.qWait(50)
    view.close()
    for _ in range(80):
        QTest.qWait(20)
        if view.worker is None:
            break
    assert view.worker is None and not view.isVisible()

@pytest.mark.parametrize("code", LANGUAGES)
def test_localized_batch_confirmation_reject_apply_conflict_and_undo(
    qt_app: QApplication, memory: MemoryManager, changes: list[Change],
    monkeypatch: pytest.MonkeyPatch, code: str,
) -> None:
    original_language = qt_app.property("nexusLanguage")
    qt_app.setProperty("nexusLanguage", code)
    install_qt_language(code)
    parent = QWidget()
    paths = [Path(change.source.path) for change in changes[:2]]
    reports = []
    dialogs = []
    monkeypatch.setattr(batch_review, "report", lambda _, result: reports.append(result.status))

    def answer(button: QMessageBox.StandardButton) -> None:
        box = QApplication.activeModalWidget()
        if isinstance(box, QMessageBox):
            dialogs.append((box.windowTitle(), box.text(), box.defaultButton().text()))
            box.button(button).click()

    try:
        review = batch_review.BatchReviewDialog(memory, changes[:2], parent)
        review.show()
        for index in range(2):
            review.files.item(index).setCheckState(Qt.CheckState.Checked)
        assert review.apply.text() == label("Seçilenleri uygula", code)
        QTimer.singleShot(0, lambda: answer(QMessageBox.StandardButton.No))
        review.apply.click()
        assert all(path.read_text() == "old" for path in paths)
        assert not memory.list_undo_records()
        assert dialogs[-1][0] == label("Dosyanın üzerine yazılsın mı?", code)
        assert all(str(path) in dialogs[-1][1] for path in paths)
        assert dialogs[-1][2]
        QTimer.singleShot(0, lambda: answer(QMessageBox.StandardButton.Yes))
        review.apply.click()
        assert reports == ["saved"]
        assert [path.read_text() for path in paths] == [change.proposed for change in changes[:2]]
        group = memory.list_undo_records()[0]["batch_id"]
        paths[1].write_text("external", encoding="utf-8")
        QTimer.singleShot(0, lambda: answer(QMessageBox.StandardButton.Yes))
        batch_review.restore_group(parent, memory, group)
        assert reports[-1] == "conflict"
        assert paths[0].read_text() == changes[0].proposed
        assert paths[1].read_text() == "external"
        assert dialogs[-1][0] == label("Grubu geri al", code)
        paths[1].write_text(changes[1].proposed, encoding="utf-8")
        QTimer.singleShot(0, lambda: answer(QMessageBox.StandardButton.Yes))
        batch_review.restore_group(parent, memory, group)
        assert reports[-1] == "undone"
        assert all(path.read_text() == "old" for path in paths)
        review.close()
    finally:
        parent.close()
        qt_app.setProperty("nexusLanguage", original_language)
        install_qt_language(str(original_language or "tr"))

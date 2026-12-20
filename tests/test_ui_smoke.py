"""Offscreen smoke check for the modular Qt window and buffered streaming."""

from __future__ import annotations

import json
import os
import struct
import threading
import zlib
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from nexus.core.config import Config
from nexus.core.context import ContextBudget
from nexus.core.diagnostics import DiagnosticCheck
from nexus.core.memory import MemoryManager
from nexus.tools.python import PREVIEW_MARKER, PREVIEW_ROOT
from nexus.ui.dialogs import (
    AuditDialog,
    EmbeddingIndexDialog,
    FileEditPreviewDialog,
    KnowledgeCenterDialog,
    SystemDiagnosticsDialog,
    TaskCenterDialog,
    UndoHistoryDialog,
)
from nexus.ui.main_window import NexusWindow

pytestmark = pytest.mark.usefixtures("qt_app")


def test_window_lifecycle_and_layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = QApplication.instance() or QApplication([])
    config = Config(
        DATABASE_FILE=str(tmp_path / "ui.sqlite3"), HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "notes.json"), SETTINGS_FILE=str(tmp_path / "settings.json"),
        ALLOWED_ROOTS=[str(tmp_path)],
    )
    memory = MemoryManager(config)
    cid = memory.active_conversation_id
    memory.push("user", "soru")
    agent = SimpleNamespace(config=config, memory=memory, model="offline")
    monkeypatch.setattr("nexus.ui.main_window.NexusAgent", lambda **kw: agent)
    monkeypatch.setattr(NexusWindow, "_check_connection", lambda self: None)
    window = NexusWindow()
    assert window._display_conversation_id == cid
    window.resize(860, 660)
    window.show()
    for theme in window._THEMES:
        window._apply_theme(theme)
        app.processEvents()
        assert window._btn_send.geometry().right() < window._btn_send.parentWidget().width()
        assert window._chat.width() <= 920
        assert window._btn_send.geometry().left() > window._btn_stop_audio.geometry().right()
    previous, current = threading.Event(), threading.Event()
    window._approval_event = current
    window._on_approval_timeout(previous)
    assert not current.is_set()
    QTimer.singleShot(0, lambda: window._on_approval_timeout(current))
    window._show_approval_dialog("İşlem", "Ayrıntı", current)
    assert current.is_set() and window._approval_dialog is None and not window._approval_result
    window._hands_free_pending_text = "geç"
    window._hands_free_timer.start(100)
    window._set_hands_free(False)
    assert not window._hands_free_timer.isActive() and not window._hands_free_pending_text
    worker = SimpleNamespace(
        task_id="a", conversation_id=cid, cancel_event=threading.Event(),
        isRunning=lambda: True, generated_metrics=(0, 0.0),
    )
    window._worker = worker
    window._active_worker_task_id = "a"
    window._inflight_response[cid] = ""
    window._set_busy(True)
    assert window._btn_stop.isVisible() and window._btn_stop.isEnabled()
    window._on_thinking(cid, "bir")
    window._on_thinking(cid, "iki")
    memory.push("tool", "okundu", cid)
    window._on_chunk(cid, "parça")
    worker.cancel_event.set()
    window._on_done(cid)
    window._on_done(cid)
    assert worker.final_response == "parça"
    assert [m["content"] for m in memory.conversation_messages(cid)] == [
        "soru", "okundu", "biriki", "parça",
    ]
    worker.isRunning = lambda: False
    window._on_worker_finished()
    assert window._btn_send.isEnabled()
    window.close()
    config.ensure_database().close_thread_connection()


def test_window_constructs_and_stream_chunks_are_buffered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    config = Config(
        DATABASE_FILE=str(tmp_path / "ui.sqlite3"),
        HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "settings.json"),
        ALLOWED_ROOTS=[str(tmp_path)],
    )
    memory = MemoryManager(config)
    fake_agent = SimpleNamespace(
        config=config, memory=memory, model="offline-model",
        router=SimpleNamespace(model="offline-model"),
    )
    monkeypatch.setattr(
        "nexus.ui.main_window.NexusAgent",
        lambda approval_callback=None: fake_agent,
    )
    monkeypatch.setattr(NexusWindow, "_check_connection", lambda _self: None)

    window = NexusWindow()
    conversation_id = memory.active_conversation_id
    window._display_conversation_id = conversation_id
    knowledge_dialog = KnowledgeCenterDialog(memory, lambda: None, window)
    task_dialog = TaskCenterDialog(memory, window)
    for index in range(22):
        memory.repository.add_undo_record(
            "dosya_yaz", f"target-{index}.txt", None, None, f"hash-{index}",
            created=True,
        )
    undo_dialog = UndoHistoryDialog(memory, window)
    memory.log_tool_audit("dosya_oku", {"filepath": "note.txt"}, "approved", "Dosya okundu")
    audit_dialog = AuditDialog(memory, window)
    assert knowledge_dialog.document_list.count() == 1
    assert task_dialog.task_list.count() == 1
    assert undo_dialog.record_list.count() == 20
    assert "target-21.txt" in undo_dialog.record_list.item(0).text()
    assert hasattr(window, "_btn_undo") and hasattr(window, "_btn_undo_history")
    audit_worker = audit_dialog._worker
    assert audit_worker is not None
    assert audit_worker.wait(5000)
    app.processEvents()
    assert audit_dialog.audit_model.rowCount() == 1
    assert audit_dialog.audit_model.item(0, 1).text() == "dosya_oku"
    assert hasattr(window, "_btn_audit")
    memory.index_knowledge_text("ui-guide", "UI kılavuzu", "Anlamsal indeks arka planda hazırlanır.")
    memory.knowledge_base._embed_callable = lambda *, model, input: {
        "embeddings": [[1.0, 0.0] for _ in input],
    }
    embedding_dialog = EmbeddingIndexDialog(memory, config.EMBEDDING_MODEL, window)
    assert embedding_dialog.worker.wait(5000)
    app.processEvents()
    assert embedding_dialog.index_result == {"completed": 1, "total": 1, "cancelled": False}
    assert embedding_dialog.progress_bar.value() == 100
    embedding_dialog.close()
    window._display_messages = [
        {"role": "user", "content": "Test"},
        {"role": "assistant", "content": ""},
    ]
    window._inflight_response[conversation_id] = ""
    window._worker = SimpleNamespace(
        task_id="task-active", conversation_id=conversation_id, isRunning=lambda: True,
    )
    window._active_worker_task_id = "task-active"
    window._render_chat()

    window._on_worker_task_event("task-stale", conversation_id, "chunk", "ESKİ")
    assert window._inflight_response[conversation_id] == ""
    window._on_worker_task_event("task-active", conversation_id, "chunk", "İlk parça.")
    assert window._stream_render_timer.isActive()
    assert "İlk parça." not in window._chat.toPlainText()
    window._render_chat()
    assert window._chat.toPlainText().count("İlk parça.") == 1
    window._stream_render_timer.stop()
    window._flush_stream_chunks()
    assert window._chat.toPlainText().count("İlk parça.") == 1

    captured_request: dict[str, object] = {}

    def fake_start_request(
        request: str, *_args: object, **kwargs: object,
    ) -> bool:
        captured_request["request"] = request
        captured_request.update(kwargs)
        window._worker = SimpleNamespace(task_id="edit-task", conversation_id=conversation_id)
        return True

    monkeypatch.setattr(window, "_start_request", fake_start_request)
    window._pending_attachments = [{
        "kind": "text", "path": str(tmp_path / "sample.py"), "name": "sample.py",
        "content": "print('old')", "truncated": False,
    }]
    window._input.setPlainText("Eklediğim dosyayı düzelt ve masaüstüne kaydet")
    window._send()
    assert captured_request["intent_override"] == "CODE"
    assert "print('old')" in str(captured_request["request"])
    assert window._file_edit_by_task["edit-task"]["source_name"] == "sample.py"
    assert not window._pending_attachments

    preview = FileEditPreviewDialog(
        "sample.py", "print('old')", "print('new')", "~/Desktop/sample_duzeltilmis.py",
    )
    assert "-print('old')" in preview.diff_view.toPlainText()
    assert "+print('new')" in preview.diff_view.toPlainText()
    preview.content_edit.setPlainText("print('reviewed')")
    assert preview.proposed_content == "print('reviewed')"
    preview.close()
    undo_dialog.close()
    audit_dialog.close()
    knowledge_dialog.close()
    task_dialog.close()

    stop_calls: list[bool] = []
    window._worker = SimpleNamespace(
        task_id="task-closing", conversation_id=conversation_id,
        isRunning=lambda: True, request_stop=lambda: stop_calls.append(True),
    )
    window._active_worker_task_id = "task-closing"
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.StandardButton.Yes,
    )
    close_event = QCloseEvent()
    window.closeEvent(close_event)
    assert not close_event.isAccepted()
    assert stop_calls == [True]

    window._worker = None
    window._active_worker_task_id = None
    window._close_when_idle = False
    window.close()
    config.ensure_database().close_thread_connection()


def test_branch_controls_and_slash_completion_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    config = Config(
        DATABASE_FILE=str(tmp_path / "branch-ui.sqlite3"),
        HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "settings.json"),
        ALLOWED_ROOTS=[str(tmp_path)],
    )
    memory = MemoryManager(config)
    fake_agent = SimpleNamespace(
        config=config, memory=memory, model="offline-model",
        router=SimpleNamespace(model="offline-model"),
    )
    monkeypatch.setattr(
        "nexus.ui.main_window.NexusAgent",
        lambda approval_callback=None: fake_agent,
    )
    monkeypatch.setattr(NexusWindow, "_check_connection", lambda _self: None)
    window = NexusWindow()
    window.show()
    app.processEvents()
    conversation_id = memory.active_conversation_id
    memory.push("user", "İlk dal", conversation_id)
    memory.push("assistant", "İlk yanıt", conversation_id)
    memory.repository.create_conversation_branch(conversation_id)
    window._do_refresh_history()
    item = window._history_list.currentItem()
    assert item is not None
    window._show_history_item(item)
    assert not window._branch_widget.isHidden()
    assert window._branch_label.text() == "Dal 2 / 2"
    fake_agent.context_budget = lambda _conversation_id: ContextBudget(
        800, 839, 1024, archived_messages=3,
    )
    window._refresh_context_budget()
    assert window._context_budget_bar.value() == 78
    assert "3 eski mesaj" in window._context_warning.text()
    assert window._context_summary_button.isVisible()
    window._navigate_branch(-1)
    assert memory.get_conversation(conversation_id)["active_branch"] == 1

    window._input.set_slash_commands(["ozetle", "kod-incele", "git-incele", "rag", "temizle", "not-kontrol"])
    window._input.setPlainText("/")
    cursor = window._input.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    window._input.setTextCursor(cursor)
    window._input.setFocus()
    QTest.keyClicks(window._input, "not")
    app.processEvents()
    assert window._input._slash_completer.popup().isVisible()
    QTest.keyClick(window._input, Qt.Key.Key_Tab)
    assert window._input.toPlainText() == "/not-kontrol "
    window._code_copy_payloads["preview-token"] = "<h1>Önizleme</h1><script>blocked()</script>"
    window._code_language_payloads["preview-token"] = "html"
    window._open_artifact_preview("preview-token")
    app.processEvents()
    assert window._preview_dock is not None
    assert "Önizleme" in window._preview_dock.widget().toPlainText()
    assert "blocked" not in window._preview_dock.widget().toPlainText()
    window.close()
    config.ensure_database().close_thread_connection()


def test_diagnostics_runs_in_background_and_python_image_renders_in_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    assert app is not None
    config = Config(
        DATABASE_FILE=str(tmp_path / "diagnostics.sqlite3"),
        HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "settings.json"),
        ALLOWED_ROOTS=[str(tmp_path)],
    )
    memory = MemoryManager(config)
    fake_agent = SimpleNamespace(
        config=config, memory=memory, model="offline-model",
        router=SimpleNamespace(model="offline-model"),
        context_budget=lambda _conversation_id: ContextBudget(200, 839, 1024),
    )
    monkeypatch.setattr(
        "nexus.ui.workers.collect_system_diagnostics",
        lambda *_args: [DiagnosticCheck("Git", "Hazır", "Kurulu", "Kurulum gerekmiyor")],
    )
    monkeypatch.setattr(
        "nexus.ui.main_window.NexusAgent",
        lambda approval_callback=None: fake_agent,
    )
    monkeypatch.setattr(NexusWindow, "_check_connection", lambda _self: None)

    diagnostics = SystemDiagnosticsDialog(fake_agent)
    diagnostics.show()
    app.processEvents()
    worker = diagnostics._worker
    assert worker is not None
    assert worker.wait(5000)
    app.processEvents()
    assert diagnostics.results_table.rowCount() == 1
    assert diagnostics.results_table.item(0, 0).text() == "Git"
    diagnostics.close()

    window = NexusWindow()
    image_dir = PREVIEW_ROOT / "ui-smoke-test"
    image_dir.mkdir(parents=True, exist_ok=True)

    def png_chunk(kind: bytes, content: bytes) -> bytes:
        return (
            struct.pack(">I", len(content)) + kind + content
            + struct.pack(">I", zlib.crc32(kind + content))
        )

    png_data = b"\x89PNG\r\n\x1a\n"
    png_data += png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
    png_data += png_chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
    png_data += png_chunk(b"IEND", b"")
    image_path = image_dir / "grafik.png"
    image_path.write_bytes(png_data)
    window._display_messages = [{
        "role": "tool",
        "content": PREVIEW_MARKER + json.dumps({
            "exit_code": 0, "stdout": "grafik üretildi", "stderr": "",
            "preview_images": [str(image_path)],
        }),
    }]
    window._render_chat()
    app.processEvents()
    assert "grafik üretildi" in window._chat.toPlainText()
    assert "nexus-python:" in window._chat.document().toHtml()
    window.close()
    image_path.unlink(missing_ok=True)
    image_dir.rmdir()
    config.ensure_database().close_thread_connection()

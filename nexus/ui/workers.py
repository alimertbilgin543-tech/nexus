from __future__ import annotations

import os
import queue
import sqlite3
import threading
import time
import uuid
from collections.abc import Generator
from contextlib import nullcontext
from typing import Any

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from nexus.core.agent import NexusAgent
from nexus.core.cancellation import CancellationEvent
from nexus.core.diagnostics import collect_system_diagnostics
from nexus.core.edition import is_text_beta
from nexus.core.labels import message as local_message
from nexus.core.memory import MemoryManager
from nexus.core.model_manager import ModelManager
from nexus.storage.db import Database
from nexus.storage.repositories import Repository
from nexus.tools.registry import ToolExecution


class WorkerThread(QThread):
    """Agent'ı arka planda çalıştırır; chunk'ları signal ile ana thread'e gönderir."""

    chunk_ready = pyqtSignal(str, str)
    thinking_ready = pyqtSignal(str, str)
    answer_started = pyqtSignal(str)
    status_ready = pyqtSignal(str, str)
    tool_ready = pyqtSignal(str, str)
    voice_failed = pyqtSignal(str, str)
    done        = pyqtSignal(str)
    task_event = pyqtSignal(str, str, str, object)

    def __init__(
        self, agent: NexusAgent, text: str, image_path: str | None = None,
        conversation_id: str | None = None, image_paths: list[str] | None = None,
        display_text: str | None = None, temporary_image_paths: list[str] | None = None,
        intent_override: str | None = None,
    ) -> None:
        super().__init__()
        self.agent = agent
        self.text = text
        self.image_paths = list(image_paths or [])
        if image_path and image_path not in self.image_paths:
            self.image_paths.append(image_path)
        self.display_text = display_text
        self.intent_override = intent_override
        self.temporary_image_paths = list(temporary_image_paths or [])
        self.conversation_id = conversation_id or agent.memory.active_conversation_id
        self.task_id = uuid.uuid4().hex
        self.cancel_event = CancellationEvent()
        self.voice_cancel_event = CancellationEvent()
        self.final_response = ""
        self.generated_metrics: tuple[int, float] = (0, 0.0)

    def _emit_task_event(self, event: str, payload: object = None) -> None:
        self.task_event.emit(self.task_id, self.conversation_id, event, payload)
        if event == "chunk":
            self.chunk_ready.emit(self.conversation_id, str(payload or ""))
        elif event == "thinking":
            self.thinking_ready.emit(self.conversation_id, str(payload or ""))
        elif event == "answer_started":
            self.answer_started.emit(self.conversation_id)
        elif event == "status":
            self.status_ready.emit(self.conversation_id, str(payload or ""))
        elif event == "tool":
            self.tool_ready.emit(self.conversation_id, str(payload or ""))
        elif event == "voice_failed":
            self.voice_failed.emit(self.conversation_id, str(payload or ""))
        elif event == "done":
            self.done.emit(self.conversation_id)

    def request_stop(self) -> None:
        self.cancel_event.set()
        self.voice_cancel_event.set()

    def request_stop_audio(self) -> None:
        """Stop spoken output while allowing the text response to continue."""
        self.voice_cancel_event.set()

    def run(self) -> None:
        callback_scope = getattr(self.agent, "callback_scope", None)
        callbacks = {
            "thinking_callback": lambda text: self._emit_task_event("thinking", text),
            "answer_started_callback": lambda: self._emit_task_event("answer_started"),
            "status_callback": lambda text: self._emit_task_event("status", text),
            "tool_event_callback": lambda text: self._emit_task_event("tool", text),
            "generation_metrics_callback": lambda metrics: self._emit_task_event(
                "metrics", metrics,
            ),
        }
        scope = callback_scope(**callbacks) if callable(callback_scope) else nullcontext()
        voice_queue: queue.Queue[object] | None = None
        voice_stop = object()
        voice_thread: threading.Thread | None = None
        voice_finished = threading.Event()
        response_characters = 0
        first_chunk_at: float | None = None
        last_chunk_at: float | None = None

        if self.agent.config.VOICE_RESPONSE_ENABLED and not is_text_beta():
            queue_size = max(1, min(int(self.agent.config.AUDIO_QUEUE_MAX), 100))
            voice_queue = queue.Queue(maxsize=queue_size)

            def voice_chunks() -> Generator[str, None, None]:
                while not self.voice_cancel_event.is_set():
                    try:
                        chunk = voice_queue.get(timeout=0.25)
                    except queue.Empty:
                        continue
                    if chunk is voice_stop:
                        return
                    yield str(chunk)

            def speak_stream() -> None:
                try:
                    spoken = self.agent.audio.speak_stream(
                        voice_chunks(), cancel_event=self.voice_cancel_event,
                    )
                    if spoken is False:
                        self._emit_task_event(
                            "voice_failed",
                            self.agent.audio.last_error or "Sesli okuma başlatılamadı.",
                        )
                except Exception as exc:
                    self._emit_task_event("voice_failed", str(exc))
                finally:
                    voice_finished.set()

            voice_thread = threading.Thread(target=speak_stream, daemon=True)
        voice_thread_started = False
        cancel_generation = getattr(self.agent, "cancel_generation", None)
        if not callable(cancel_generation):
            cancel_generation = getattr(self.agent, "cancel_ollama", None)
        unregister_cancel = (
            self.cancel_event.add_callback(cancel_generation)
            if callable(cancel_generation) else lambda: None
        )
        try:
            if voice_thread is not None:
                try:
                    voice_thread.start()
                    voice_thread_started = True
                except Exception as exc:
                    self._emit_task_event("voice_failed", str(exc))
                    voice_queue = None
                    voice_thread = None
            with scope:
                for chunk in self.agent.process(
                    self.text, conversation_id=self.conversation_id,
                    image_paths=self.image_paths, display_text=self.display_text,
                    cancel_event=self.cancel_event, intent_override=self.intent_override,
                ):
                    if self.cancel_event.is_set():
                        break
                    now = time.perf_counter()
                    first_chunk_at = first_chunk_at or now
                    last_chunk_at = now
                    response_characters += len(chunk)
                    self._emit_task_event("chunk", chunk)
                    if voice_queue is not None:
                        while not voice_finished.is_set() and not self.voice_cancel_event.is_set():
                            try:
                                voice_queue.put(chunk, timeout=0.25)
                                break
                            except queue.Full:
                                continue
        except Exception as exc:
            error_text = local_message(f"\n[İş parçacığı hatası: {local_message(str(exc), self.agent.config.LANGUAGE)}]", self.agent.config.LANGUAGE)
            self._emit_task_event("chunk", error_text)
        finally:
            unregister_cancel()
            if voice_queue is not None and voice_thread_started:
                while not voice_finished.is_set() and not self.voice_cancel_event.is_set():
                    try:
                        voice_queue.put(voice_stop, timeout=0.5)
                        break
                    except queue.Full:
                        continue
            if voice_thread is not None and voice_thread_started:
                voice_thread.join(timeout=35)
                if voice_thread.is_alive():
                    self._emit_task_event("voice_failed", "Ses iş parçacığı zamanında durmadı.")
            if (
                not self.generated_metrics[0]
                and response_characters and first_chunk_at is not None and last_chunk_at is not None
            ):
                ratio = max(2.0, min(4.5, float(self.agent.config.TOKEN_CHAR_RATIO)))
                tokens = max(1, round(response_characters / ratio))
                duration = max(0.001, last_chunk_at - first_chunk_at)
                self.generated_metrics = (tokens, tokens / duration)
            for path in self.temporary_image_paths:
                try:
                    os.remove(path)
                except OSError as cleanup_error:
                    print(f"[EKLER] Geçici dosya silinemedi: {cleanup_error}")
            self._emit_task_event("done")


class UndoThread(QThread):
    """Runs the approved last-file-change undo outside the Qt UI thread."""

    result_ready = pyqtSignal(object)

    def __init__(self, agent: NexusAgent) -> None:
        super().__init__()
        self.agent = agent
        self.cancel_event = CancellationEvent()

    def request_stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            result = self.agent.tool_registry.execute(
                "dosya_geri_al", {}, "FILE_OPS", cancel_event=self.cancel_event,
            )
        except Exception as exc:
            result = ToolExecution(f"Dosya geri alma hatası: {exc}", None, "execution_error")
        self.result_ready.emit(result)


class AuditQueryThread(QThread):
    """Runs audit table reads, CSV exports, and retention cleanup off the UI thread."""

    result_ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self,
        database: Database,
        filters: dict[str, str],
        *,
        limit: int = 200,
        offset: int = 0,
        export_path: str | None = None,
        delete_before: str | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.database = database
        self.filters = dict(filters)
        self.limit = limit
        self.offset = offset
        self.export_path = export_path
        self.delete_before = delete_before

    def run(self) -> None:
        try:
            repository = Repository(self.database)
            if self.export_path is not None:
                content = repository.export_audit_csv(self.filters)
                with open(self.export_path, "w", encoding="utf-8-sig", newline="") as output:
                    output.write(content)
                self.result_ready.emit({"operation": "export", "path": self.export_path})
            elif self.delete_before is not None:
                deleted = repository.delete_audit_before(self.delete_before)
                self.result_ready.emit({
                    "operation": "delete", "deleted": deleted,
                    "older_than": self.delete_before,
                })
            else:
                rows = repository.list_audit(self.filters, self.limit, self.offset)
                total = repository.count_audit(self.filters)
                self.result_ready.emit({"operation": "page", "rows": rows, "total": total})
        except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
            self.failed.emit(str(exc))
        finally:
            self.database.close_thread_connection()


class EmbeddingIndexThread(QThread):
    """Build missing local document vectors without blocking the UI thread."""

    progress_ready = pyqtSignal(int, int)
    result_ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, memory: MemoryManager, model: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.memory = memory
        self.model = model
        self.cancel_event = CancellationEvent()

    def request_stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            result = self.memory.index_knowledge_embeddings(
                self.model, self.cancel_event, self.progress_ready.emit,
            )
            self.result_ready.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            self.memory.config.ensure_database().close_thread_connection()


class SpeakTextThread(QThread):
    """Read a previously generated answer aloud with cancellable local ownership."""

    failed = pyqtSignal(str)

    def __init__(self, agent: NexusAgent, text: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.agent = agent
        self.text = text
        self.cancel_event = CancellationEvent()

    def request_stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        spoken = self.agent.audio.speak_stream(iter((self.text,)), self.cancel_event)
        if not spoken and not self.cancel_event.is_set():
            self.failed.emit(self.agent.audio.last_error or "Sesli okuma başlatılamadı.")

class ListenThread(QThread):
    """Mikrofon erişimini arayüzü bloklamadan yürütür."""

    result_ready = pyqtSignal(str)
    failed = pyqtSignal(str)
    done = pyqtSignal()

    def __init__(self, agent: NexusAgent, *, hands_free: bool = False) -> None:
        super().__init__()
        self.agent = agent
        self.hands_free = hands_free
        self.cancel_event = CancellationEvent()

    def request_stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        try:
            result = self.agent.audio.listen(
                hands_free=self.hands_free, cancel_event=self.cancel_event,
            )
            if not self.cancel_event.is_set():
                self.result_ready.emit(result)
        except Exception as exc:
            if not self.cancel_event.is_set():
                self.failed.emit(str(exc))
        finally:
            self.done.emit()

class SummaryThread(QThread):
    summary_ready = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, agent: NexusAgent) -> None:
        super().__init__()
        self.agent = agent
        self.cancel_event = CancellationEvent()

    def request_stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        cancel_ollama = getattr(self.agent, "cancel_generation", None) or getattr(self.agent, "cancel_ollama", None)
        unregister_cancel = (
            self.cancel_event.add_callback(cancel_ollama)
            if callable(cancel_ollama) else lambda: None
        )
        try:
            summary = self.agent.summarize_current_conversation(self.cancel_event)
            if not self.cancel_event.is_set():
                self.summary_ready.emit(summary)
        except Exception as exc:
            if not self.cancel_event.is_set():
                self.failed.emit(str(exc))
        finally:
            unregister_cancel()

class ConnectionCheckThread(QThread):
    checked = pyqtSignal(list, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.cancel_event = CancellationEvent()

    def request_stop(self) -> None:
        self.cancel_event.set()
        ModelManager.cancel_requests()

    def run(self) -> None:
        ModelManager.invalidate_cache()
        models = ModelManager.list_installed(cancel_event=self.cancel_event)
        if not self.cancel_event.is_set():
            self.checked.emit(models, ModelManager.last_error or "")


class SystemDiagnosticsThread(QThread):
    """Run service, package, Git, and microphone checks off the UI thread."""

    result_ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, config: Any, selected_model: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.selected_model = selected_model

    def run(self) -> None:
        try:
            self.result_ready.emit(collect_system_diagnostics(self.config, self.selected_model))
        except Exception as exc:
            self.failed.emit(str(exc))

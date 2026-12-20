"""SQLite-backed conversation memory with compatibility-friendly methods."""

from __future__ import annotations

import copy
import threading
from collections.abc import Callable
from typing import Any

from nexus.core.config import Config
from nexus.core.context import SUMMARY_PREFIX
from nexus.core.rag import KnowledgeBase
from nexus.core.task_manager import TaskManager
from nexus.storage.repositories import Repository


class MemoryManager:
    DEFAULT_PROFILE: dict[str, Any] = {
        "user_name": "Admin",
        "role": "Sistem Geliştiricisi / Yöneticisi",
        "preferences": {"verbosity": "concise", "code_style": "clean_production"},
    }

    def __init__(self, config: Config) -> None:
        self.config = config
        self._lock = threading.RLock()
        self.repository = Repository(config.ensure_database())
        self.knowledge_base = KnowledgeBase(self.repository, config)
        self.task_manager = TaskManager(self.repository)
        stored_profile = self.repository.get_setting("profile", None)
        profile: dict[str, Any] = (
            copy.deepcopy(stored_profile) if isinstance(stored_profile, dict)
            else copy.deepcopy(self.DEFAULT_PROFILE)
        )
        legacy_notes = profile.pop("system_notes", [])
        if isinstance(legacy_notes, list):
            known_notes = set(self.repository.list_notes())
            for note in legacy_notes:
                if isinstance(note, str) and note.strip() and note.strip() not in known_notes:
                    self.repository.save_note(note.strip())
                    known_notes.add(note.strip())
        if not isinstance(profile.get("preferences"), dict):
            profile["preferences"] = {}
        self._profile = profile
        conversations = self.repository.list_conversations()
        if not conversations:
            conversation = self.repository.create_conversation()
            conversations = [conversation]
        active = self.repository.get_setting("active_conversation_id", "")
        if not isinstance(active, str) or not self.repository.get_conversation(active):
            active = conversations[0]["id"]
            self.repository.set_setting("active_conversation_id", active)
        self._active_conversation_id = active
        self.save()

    @property
    def active_conversation_id(self) -> str:
        return self._active_conversation_id

    @property
    def profile(self) -> dict[str, Any]:
        with self._lock:
            profile = copy.deepcopy(self._profile)
            profile["system_notes"] = self.repository.list_notes()
            return profile

    @active_conversation_id.setter
    def active_conversation_id(self, value: str) -> None:
        self._active_conversation_id = str(value)
        if hasattr(self, "repository"):
            self.repository.set_setting("active_conversation_id", self._active_conversation_id)

    @property
    def history(self) -> list[dict[str, Any]]:
        """Compatibility snapshot; writes are always performed through SQLite methods."""
        return self.get_history_snapshot()

    @property
    def conversations(self) -> list[dict[str, Any]]:
        return self.get_conversations()

    @staticmethod
    def _title_from(text: str) -> str:
        return " ".join(text.strip().split())[:64] or "Yeni sohbet"

    def save(self) -> None:
        with self._lock:
            profile = copy.deepcopy(self._profile)
            profile.pop("system_notes", None)
            self.repository.set_setting("profile", profile)
            self.repository.set_setting("active_conversation_id", self._active_conversation_id)

    def add_note(self, note: str) -> str:
        clean = note.strip()
        if not clean:
            return "❌ Hafızaya boş not eklenemez."
        with self._lock:
            if not self.repository.save_note(clean):
                return "ℹ️  Bu not zaten mevcut."
        return f"✅ Not eklendi: «{clean}»"

    def clear_notes(self) -> None:
        with self._lock:
            self.repository.clear_notes()

    def clear_conversations(self) -> dict[str, Any]:
        with self._lock:
            self.repository.clear_conversations()
            conversation = self.repository.create_conversation()
            self.active_conversation_id = conversation["id"]
            return conversation

    def push(self, role: str, content: str, conversation_id: str | None = None) -> None:
        with self._lock:
            selected = conversation_id or self.active_conversation_id
            if self.repository.get_conversation(selected) is None:
                if conversation_id:
                    return
                selected = self.repository.create_conversation()["id"]
            self.repository.add_message(selected, role, str(content))

    def save_assistant_response(self, content: str, conversation_id: str) -> None:
        with self._lock:
            last = self.repository.last_dialogue_message(conversation_id)
            assistant = last if last and last["role"] == "assistant" else None
            if assistant is not None and not str(assistant["content"]).strip():
                self.repository.update_message(int(assistant["id"]), content)
            elif assistant is None:
                if self.repository.get_conversation(conversation_id) is None:
                    return
                self.repository.add_message(conversation_id, "assistant", content)

    def start_new_conversation(self, summary: str = "") -> dict[str, Any]:
        with self._lock:
            conversation = self.repository.create_conversation(summary=summary)
            self.active_conversation_id = conversation["id"]
            return conversation

    def delete_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        with self._lock:
            if not self.repository.delete_conversation(conversation_id):
                return None
            remaining = self.repository.list_conversations()
            if not remaining:
                active = self.repository.create_conversation()
            else:
                active = next((row for row in remaining if row["id"] == self.active_conversation_id), remaining[0])
            self.active_conversation_id = active["id"]
            return active

    def set_active_conversation(self, conversation_id: str) -> bool:
        with self._lock:
            if self.repository.get_conversation(conversation_id) is None:
                return False
            self.active_conversation_id = conversation_id
            return True

    def get_conversations(self) -> list[dict[str, Any]]:
        with self._lock:
            return self.repository.list_conversations()

    def get_history_snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return self.repository.list_all_messages()

    def get_conversation(self, conversation_id: str | None = None) -> dict[str, Any] | None:
        selected = conversation_id or self.active_conversation_id
        with self._lock:
            return self.repository.get_conversation(selected)

    def conversation_messages(self, conversation_id: str | None = None) -> list[dict[str, str]]:
        selected = conversation_id or self.active_conversation_id
        with self._lock:
            return [
                {"role": str(row["role"]), "content": str(row["content"]),
                 "timestamp": str(row["timestamp"])}
                for row in self.repository.list_messages(selected)
                if row["role"] in {"user", "assistant", "tool", "thinking"}
            ]

    def set_conversation_pinned(self, conversation_id: str, pinned: bool) -> bool:
        with self._lock:
            return self.repository.set_conversation_fields(conversation_id, pinned=bool(pinned))

    def remove_last_turn_for_regeneration(self, conversation_id: str) -> str | None:
        with self._lock:
            messages = self.repository.list_messages(conversation_id)
            last_user = next((item for item in reversed(messages) if item["role"] == "user"), None)
            if last_user is None:
                return None
            self.repository.create_conversation_branch(conversation_id)
            self.repository.delete_messages_from(conversation_id, int(last_user["id"]))
            return str(last_user["content"])

    def list_conversation_branches(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return self.repository.list_conversation_branches(conversation_id)

    def switch_conversation_branch(self, conversation_id: str, branch_number: int) -> bool:
        with self._lock:
            return self.repository.switch_conversation_branch(conversation_id, branch_number)

    def list_prompt_templates(self) -> list[dict[str, str]]:
        with self._lock:
            return self.repository.list_prompt_templates()

    def save_prompt_template(self, name: str, title: str, content: str) -> None:
        clean_name = " ".join(name.strip().casefold().split())[:64]
        clean_title = " ".join(title.strip().split())[:120]
        clean_content = content.strip()[:12000]
        if not clean_name or not clean_title or not clean_content:
            raise ValueError("Şablon adı, başlığı ve içeriği boş olamaz.")
        with self._lock:
            self.repository.save_prompt_template(clean_name, clean_title, clean_content)

    def delete_prompt_template(self, name: str) -> bool:
        with self._lock:
            return self.repository.delete_prompt_template(name)

    def context_snapshot(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return self.repository.list_messages(conversation_id, include_archived=False)

    def context_counts(self, conversation_id: str) -> tuple[int, int]:
        with self._lock:
            return self.repository.context_counts(conversation_id)

    def context_archived_count(self, conversation_id: str) -> int:
        with self._lock:
            return self.repository.count_archived_messages(conversation_id)

    def archive_context_messages(
        self, conversation_id: str, message_ids: list[int], summary: str,
    ) -> None:
        with self._lock:
            self.repository.archive_messages(message_ids, summary, conversation_id)

    def clean_history(self, conversation_id: str | None = None) -> list[dict[str, str]]:
        selected = conversation_id or self.active_conversation_id
        with self._lock:
            conversation = self.repository.get_conversation(selected)
            result: list[dict[str, str]] = []
            if conversation and conversation.get("summary"):
                result.append({
                    "role": "system",
                    "content": SUMMARY_PREFIX + str(conversation["summary"]),
                })
            result.extend(
                {"role": str(message["role"]), "content": str(message["content"])}
                for message in self.repository.list_messages(selected, include_archived=False)
                if message["role"] in {"user", "assistant"} and str(message["content"]).strip()
            )
            return result

    def search_conversations(self, query: str) -> list[dict[str, Any]]:
        with self._lock:
            return self.repository.search_conversations(query)

    def log_tool_audit(
        self, tool_name: str, arguments: dict[str, object], approval_result: str,
        result_summary: str,
    ) -> None:
        self.repository.add_audit(tool_name, arguments, approval_result, result_summary)

    def get_latest_undo_record(self) -> dict[str, Any] | None:
        with self._lock:
            return self.repository.get_latest_undo()

    def get_undo_record(self, record_id: int) -> dict[str, Any] | None:
        with self._lock:
            return self.repository.get_undo_record(record_id)

    def list_undo_records(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            return self.repository.list_undo_records(limit)

    def index_knowledge_text(self, source: str, title: str, text: str) -> dict[str, Any]:
        with self._lock:
            return self.knowledge_base.index_text(source, title, text)

    def search_knowledge(self, query: str, limit: int = 4) -> list[dict[str, Any]]:
        return self.knowledge_base.search(query, limit)

    def knowledge_context(self, query: str, max_chars: int = 6000) -> str:
        return self.knowledge_base.prompt_context(query, max_chars=max_chars)

    def index_knowledge_embeddings(
        self,
        model: str | None = None,
        cancel_event: threading.Event | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Build missing local vectors without holding the UI-facing memory lock."""
        return self.knowledge_base.index_embeddings(model, cancel_event, progress_callback)

    @property
    def knowledge_search_status(self) -> str | None:
        return self.knowledge_base.last_search_status

    @property
    def knowledge_embedding_status(self) -> str | None:
        return self.knowledge_base.last_embedding_status

    def set_embedding_model(self, model: str) -> bool:
        selected = Config.validate_embedding_model(model)
        with self._lock:
            if selected == self.config.EMBEDDING_MODEL:
                return False
            self.config.EMBEDDING_MODEL = selected
            removed = self.repository.clear_knowledge_embeddings()
            self.config.save_settings()
            self.repository.add_audit(
                "embedding_model_degistir", {"model": selected}, "approved",
                f"Embedding modeli değişti; {removed} eski vektör geçersiz kılındı.",
            )
            return True

    def list_knowledge_documents(self) -> list[dict[str, Any]]:
        with self._lock:
            return self.knowledge_base.list_documents()

    def remove_knowledge_document(self, document_id: int) -> bool:
        with self._lock:
            return self.knowledge_base.remove_document(document_id)

    def schedule_task(
        self, title: str, prompt: str, scheduled_at: str,
        conversation_id: str | None = None, recurrence: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            return self.task_manager.schedule(
                conversation_id or self.active_conversation_id, title, prompt, scheduled_at,
                recurrence,
            )

    def list_scheduled_tasks(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            return self.task_manager.list(limit)

"""Declarative tool registration, approval gating, and execution auditing."""

from __future__ import annotations

import copy
import re
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol

from nexus.core.labels import label
from nexus.storage.db import Database


class MemoryAudit(Protocol):
    def log_tool_audit(
        self, tool_name: str, arguments: dict[str, object], approval_result: str,
        result_summary: str,
    ) -> None: ...

    def add_note(self, note: str) -> str: ...

    def get_latest_undo_record(self) -> dict[str, Any] | None: ...

    def list_undo_records(self, limit: int = 20) -> list[dict[str, Any]]: ...

    def schedule_task(
        self, title: str, prompt: str, scheduled_at: str,
        conversation_id: str | None = None, recurrence: str = "",
    ) -> dict[str, Any]: ...


class ToolConfig(Protocol):
    DATABASE_FILE: str
    UNDO_DIR: str
    ALLOWED_ROOTS: list[str]
    POWERSHELL_TIMEOUT: int

    def ensure_database(self) -> Database: ...


@dataclass(frozen=True)
class ToolContext:
    config: ToolConfig
    memory: MemoryAudit
    ask_approval: Callable[[str, str], bool]
    conversation_id: str | None = None
    cancel_event: threading.Event | None = None


@dataclass(frozen=True)
class ToolExecution:
    output: str
    activity: str | None
    approval_result: str


class Tool(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    parameters: ClassVar[dict[str, Any]]
    intents: ClassVar[frozenset[str]]
    requires_approval: ClassVar[bool] = False

    def prepare(self, context: ToolContext, arguments: dict[str, object]) -> object | None:
        return None

    def preflight_error(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> str | None:
        return None

    def needs_approval(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
    ) -> bool:
        return self.requires_approval

    def preflight_audit_result(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None,
        error: str,
    ) -> str:
        return "blocked"

    @abstractmethod
    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        """Run one validated tool call."""
        raise NotImplementedError(f"{type(self).__name__}.execute tanımlanmalı.")

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        return label('İşlem onayı', getattr(context.config, "LANGUAGE", "tr")), label('Bu araç işlemi için onay gerekiyor.', getattr(context.config, "LANGUAGE", "tr"))

    def activity_text(self, arguments: dict[str, object], result: str) -> str | None:
        return None

    @classmethod
    def schema(cls) -> dict[str, object]:
        return {
            "type": "function",
            "function": {
                "name": cls.name,
                "description": cls.description,
                "parameters": copy.deepcopy(cls.parameters),
            },
        }


_REGISTERED: dict[str, type[Tool]] = {}


def register_tool(tool_class: type[Tool]) -> type[Tool]:
    """Register a tool class at import time and reject duplicate tool names."""
    name = getattr(tool_class, "name", "").strip()
    if not name:
        raise ValueError(f"{tool_class.__name__} araç adı tanımlamalı.")
    if name in _REGISTERED:
        raise ValueError(f"'{name}' adlı araç birden fazla kez kaydedildi.")
    _REGISTERED[name] = tool_class
    return tool_class


class ToolRegistry:
    def __init__(self, context: ToolContext) -> None:
        self.context = context
        self._tools = {name: tool_class() for name, tool_class in _REGISTERED.items()}
        self._lock = threading.RLock()

    def register_dynamic_tool(self, tool: Tool) -> bool:
        """Register a discovered tool without replacing an existing tool."""
        name = str(getattr(tool, "name", "")).strip()
        if not name or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", name):
            return False
        with self._lock:
            if name in self._tools:
                return False
            self._tools[name] = tool
        return True

    def names_for_intent(self, intent: str) -> frozenset[str]:
        with self._lock:
            return frozenset(name for name, tool in self._tools.items() if intent in tool.intents)

    def schemas_for_intent(self, intent: str) -> list[dict[str, object]]:
        with self._lock:
            return [
                {"type": "function", "function": {
                    "name": str(tool.name), "description": str(tool.description),
                    "parameters": copy.deepcopy(tool.parameters),
                }}
                for tool in self._tools.values() if intent in tool.intents
            ]

    @property
    def names(self) -> frozenset[str]:
        with self._lock:
            return frozenset(self._tools)

    def execute(
        self, name: str, arguments: dict[str, object], intent: str | None = None,
        conversation_id: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ToolExecution:
        context = ToolContext(
            config=self.context.config,
            memory=self.context.memory,
            ask_approval=self.context.ask_approval,
            conversation_id=conversation_id or self.context.conversation_id,
            cancel_event=cancel_event or self.context.cancel_event,
        )
        with self._lock:
            tool = self._tools.get(name)
        if tool is None:
            output = f"Bilinmeyen araç: {name or 'adı belirtilmedi'}"
            self._audit(name or "unknown", arguments, "not_registered", output)
            return ToolExecution(output, None, "not_registered")
        if intent is not None and intent not in tool.intents:
            output = f"{name} bu istek için etkin değil; çalıştırılmadı."
            self._audit(name, arguments, "intent_denied", output)
            return ToolExecution(output, None, "intent_denied")

        try:
            prepared = tool.prepare(context, arguments)
        except Exception as exc:
            output = f"Araç girdisi doğrulanamadı: {exc}"
            self._audit(name, arguments, "preparation_error", output)
            return ToolExecution(output, tool.activity_text(arguments, output), "preparation_error")

        rejected = tool.preflight_error(context, arguments, prepared)
        if rejected:
            audit_result = tool.preflight_audit_result(context, arguments, prepared, rejected)
            self._audit(name, arguments, audit_result, rejected)
            return ToolExecution(rejected, tool.activity_text(arguments, rejected), "blocked")

        if context.cancel_event is not None and context.cancel_event.is_set():
            output = "İşlem iptal edildi; araç çalıştırılmadı."
            self._audit(name, arguments, "cancelled", output)
            return ToolExecution(output, tool.activity_text(arguments, output), "cancelled")

        approval = "not_required"
        if tool.needs_approval(context, arguments, prepared):
            try:
                title, prompt = tool.approval_text(context, arguments, prepared)
                approved = context.ask_approval(title, prompt)
            except Exception as exc:
                output = f"Onay alınamadığı için araç çalıştırılmadı: {exc}"
                self._audit(name, arguments, "approval_error", output)
                return ToolExecution(output, tool.activity_text(arguments, output), "approval_error")
            if not approved:
                output = "İşlem kullanıcı tarafından iptal edildi."
                self._audit(name, arguments, "denied", output)
                return ToolExecution(output, tool.activity_text(arguments, output), "denied")
            approval = "approved"

        if context.cancel_event is not None and context.cancel_event.is_set():
            output = "İşlem iptal edildi; araç çalıştırılmadı."
            self._audit(name, arguments, "cancelled", output)
            return ToolExecution(output, tool.activity_text(arguments, output), "cancelled")

        try:
            output = str(tool.execute(context, arguments, prepared))
        except Exception as exc:
            output = f"Araç çalıştırma hatası: {exc}"
            approval = f"{approval}:execution_error"
        self._audit(name, arguments, approval, output)
        return ToolExecution(output, tool.activity_text(arguments, output), approval)

    def _audit(
        self, name: str, arguments: dict[str, object], approval: str, result: str,
    ) -> None:
        try:
            self.context.memory.log_tool_audit(name, arguments, approval, result[:500])
        except Exception as exc:
            print(f"[DENETİM] Araç kaydı yazılamadı: {exc}")


def registered_tool_classes() -> tuple[type[Tool], ...]:
    return tuple(_REGISTERED.values())


TOOL_REGISTRY = _REGISTERED
TOOL_SCHEMAS: list[dict[str, object]] = []
TOOLS_BY_INTENT: dict[str, frozenset[str]] = {}


def refresh_tool_metadata() -> None:
    global TOOL_SCHEMAS, TOOLS_BY_INTENT
    TOOL_SCHEMAS = [tool.schema() for tool in _REGISTERED.values()]
    intents = {intent for tool in _REGISTERED.values() for intent in tool.intents}
    TOOLS_BY_INTENT = {
        intent: frozenset(name for name, tool in _REGISTERED.items() if intent in tool.intents)
        for intent in intents
    }

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypedDict


class ToolFunction(TypedDict):
    name: str
    arguments: dict[str, object] | str

class ToolCall(TypedDict, total=False):
    type: str
    function: ToolFunction
    id: str

class ChatMessage(TypedDict, total=False):
    role: str
    content: str
    images: list[str]
    tool_name: str
    tool_call_id: str
    tool_calls: list[ToolCall]

def safe_get(obj: Any, key: str, default: Any = None) -> Any:
    """Read a field from either a mapping or an Ollama response object."""
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)

def normalize_tool_call(call: object) -> ToolCall:
    function = safe_get(call, "function", {})
    raw = safe_get(function, "arguments", {})
    if isinstance(raw, Mapping):
        arguments: dict[str, object] | str = {str(key): value for key, value in raw.items()}
    elif isinstance(raw, str):
        arguments = raw
    else:
        arguments = {}
    normalized: ToolCall = {"type": "function", "function": {
        "name": str(safe_get(function, "name", "") or ""), "arguments": arguments,
    }}
    call_id = safe_get(call, "id")
    if call_id is not None:
        normalized["id"] = str(call_id)
    return normalized

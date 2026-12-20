"""Registered tools and compatibility helpers."""

import importlib
import pkgutil

from nexus.tools import registry as _registry
from nexus.tools.legacy import NativeTools
from nexus.tools.registry import (
    TOOL_REGISTRY,
    ToolRegistry,
    refresh_tool_metadata,
)

for _module in pkgutil.iter_modules(__path__):
    if _module.name not in {"legacy", "registry"}:
        importlib.import_module(f"{__name__}.{_module.name}")

refresh_tool_metadata()
TOOL_SCHEMAS = _registry.TOOL_SCHEMAS
TOOLS_BY_INTENT = _registry.TOOLS_BY_INTENT

__all__ = [
    "NativeTools", "TOOL_REGISTRY", "TOOL_SCHEMAS", "TOOLS_BY_INTENT", "ToolRegistry",
]

"""Küçük modellerin yönlendirme, araç ve akış davranışları için çevrimdışı testler."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus.core.agent import NexusAgent
from nexus.core.config import Config
from nexus.core.memory import MemoryManager
from nexus.core.model_manager import ModelManager
from nexus.tools.registry import ToolExecution


@pytest.mark.parametrize(("model", "compact"), [
    ("qwen2.5:7b", True), ("local/gemma-2b-q4_0", True), ("local:500m", True),
    ("user/coder-14b-instruct:latest", True), ("qwen:0.5b", True),
    ("openai:local-7b", False), ("large:32b", False), ("unknown:latest", False),
    ("example:8x7b", False), ("example:70b-q4_0", False),
])
def test_size_tags(model: str, compact: bool) -> None:
    assert ModelManager.compact_model(model) is compact


def test_parameters_from_list_override_tags(monkeypatch: pytest.MonkeyPatch) -> None:
    models = [
        SimpleNamespace(model="tiny:latest", details=SimpleNamespace(parameter_size="1.5B")),
        {"name": "test:7b", "details": {"parameter_size": "24.1B"}},
    ]
    for attr in ("_cache", "_cache_updated", "_sizes", "last_error"):
        monkeypatch.setattr(ModelManager, attr, getattr(ModelManager, attr))
    client = SimpleNamespace(list=lambda: {"models": models})
    monkeypatch.setattr(ModelManager, "_get_client", lambda: client)
    ModelManager.list_installed(force_refresh=True)
    assert ModelManager.compact_model("tiny")
    assert not ModelManager.compact_model("test:7b")


@pytest.fixture
def agent(tmp_path: Path) -> Iterator[NexusAgent]:
    config = Config(
        DATABASE_FILE=str(tmp_path / "db.sqlite3"), SETTINGS_FILE=str(tmp_path / "s.json"),
        HISTORY_FILE=str(tmp_path / "h.json"), MEMORY_FILE=str(tmp_path / "m.json"),
        ALLOWED_ROOTS=[str(tmp_path)],
    )
    obj = NexusAgent.__new__(NexusAgent)
    obj.model = "demo:7b"
    obj.config = config
    obj.memory = MemoryManager(config)
    obj.router = SimpleNamespace(route=lambda *args, **kw: {"type": "FILE_OPS"})
    obj.tool_registry = SimpleNamespace(schemas_for_intent=lambda intent: [{"type": "function"}])
    yield obj
    config.ensure_database().close_thread_connection()


def test_compact_system_preserves_instructions_and_notes(agent: NexusAgent) -> None:
    agent.config.SYSTEM_PROMPT = "Kısa yaz."
    agent.memory.add_note("Mavi seçildi.")
    prompt = agent._system_prompt("CHAT")
    assert "Mavi seçildi." in prompt and "Kısa yaz." in prompt
    file_prompt = agent._system_prompt("FILE_OPS")
    assert str(Path.home() / "Desktop") not in file_prompt
    assert "klasör ekleme" in file_prompt
    agent.model = "demo:32b"
    assert len(prompt) < len(agent._system_prompt("CHAT"))


def test_stream_remembers_unsupported_thinking_and_handles_partial_tags(agent: NexusAgent) -> None:
    calls = []
    thoughts = []
    agent.thinking_callback = thoughts.append

    def chat(**kwargs: object) -> Iterator[dict[str, object]]:
        calls.append(kwargs.get("think"))
        if kwargs.get("think"):
            raise ValueError("model does not support thinking")
        for value in ["<th", "ink>ara", " karar</thi", "nk>Mer", "haba"]:
            yield {"message": {"content": value}}

    agent._chat = chat
    for _ in range(2):
        stream = agent._stream([{"role": "user", "content": "Selam"}])
        assert next(stream) == "Mer"
        assert "".join(stream) == "haba"
    assert "".join(thoughts) == "ara karar" * 2
    assert calls == [True, None, None]


def test_timeout_is_not_retried(agent: NexusAgent) -> None:
    attempts = []

    def chat(**kwargs: object) -> None:
        attempts.append(kwargs)
        raise TimeoutError("Zaman aşımı")

    agent._chat = chat
    with pytest.raises(TimeoutError):
        list(agent._stream([]))
    assert len(attempts) == 1


@pytest.mark.parametrize("approval", ["approved", "denied", "blocked"])
def test_file_tool_avoids_duplicate_requests(agent: NexusAgent, approval: str) -> None:
    call = {"function": {"name": "dosya_oku", "arguments": {"filepath": "rapor.txt"}}}
    responses = [
        {"message": {"tool_calls": [call, call]}},
        {"message": {"content": "Ürün adedi 147."}, "eval_count": 10, "eval_duration": 500000000},
    ]
    executions = []
    metrics = []

    def chat(**args: object) -> dict[str, object]:
        assert args.get("tools")
        assert args["options"]["temperature"] == 0.15
        return responses.pop(0)

    def execute(name: str, args: dict[str, object], *_: object) -> ToolExecution:
        executions.append(name)
        return ToolExecution("147" if approval == "approved" else "Reddedildi", None, approval)

    agent._chat = chat
    agent._execute_tool = execute
    agent.generation_metrics_callback = metrics.append
    output = "".join(agent._process("rapor.txt dosyasını oku"))
    assert executions == ["dosya_oku"]
    if approval == "approved":
        assert output == "Ürün adedi 147." and not responses
        assert metrics == [{"generated_tokens": 10, "tokens_per_second": 20}]
    else:
        assert output == "Reddedildi" and len(responses) == 1
    assert agent.memory.conversation_messages()[-1]["content"] == output

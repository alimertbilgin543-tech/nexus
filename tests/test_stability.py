from __future__ import annotations

import io
import json
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nexus.core.agent import NexusAgent
from nexus.core.config import Config
from nexus.core.memory import MemoryManager
from nexus.core.providers import OpenAICompatibleProvider
from nexus.core.rag import KnowledgeBase
from nexus.core.task_manager import TaskManager
from nexus.tools.files import FileService
from nexus.tools.git import GitStatusTool
from nexus.tools.mcp_client import MCPServerConnection
from nexus.tools.powershell import PowerShellRunner


@pytest.fixture
def memory(tmp_path: Path) -> MemoryManager:
    return MemoryManager(Config(
        DATABASE_FILE=str(tmp_path / "app.db"), HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"), SETTINGS_FILE=str(tmp_path / "prefs.json"),
        ALLOWED_ROOTS=[str(tmp_path)],
    ))


def test_interrupted_second_turn(memory: MemoryManager) -> None:
    cid = memory.active_conversation_id
    for role, content in [("user", "ilk"), ("assistant", "cevap"), ("user", "iki"),
                          ("tool", "araç"), ("thinking", "düşünce")]:
        memory.push(role, content, cid)
    memory.save_assistant_response("yarım", cid)
    memory.save_assistant_response("yarım", cid)
    assert [m["content"] for m in memory.clean_history(cid)] == ["ilk", "cevap", "iki", "yarım"]
    memory.push("assistant", "  ", cid)
    assert memory.clean_history(cid)[-1]["content"] == "yarım"


def test_delete_does_not_switch_or_recreate(memory: MemoryManager) -> None:
    cid = memory.active_conversation_id
    old = memory.start_new_conversation()["id"]
    memory.start_new_conversation()
    memory.set_active_conversation(cid)
    memory.delete_conversation(old)
    memory.push("tool", "geç", old)
    memory.save_assistant_response("geç", old)
    assert memory.active_conversation_id == cid
    assert len(memory.get_conversations()) == 2


def test_branch_title_summary_and_search(memory: MemoryManager) -> None:
    cid = memory.active_conversation_id
    memory.push("user", "BirinciDal", cid)
    memory.repository.set_conversation_fields(cid, summary="ilk özet")
    memory.remove_last_turn_for_regeneration(cid)
    memory.push("user", "İkinciDal", cid)
    memory.repository.set_conversation_fields(cid, summary="ikinci özet")
    for index, title, summary in [(1, "BirinciDal", "ilk özet"), (2, "İkinciDal", "ikinci özet")]:
        assert memory.switch_conversation_branch(cid, index)
        row = memory.get_conversation(cid)
        assert row and (row["title"], row["summary"]) == (title, summary)
        assert bool(memory.search_conversations("BirinciDal")) == (index == 1)


def test_fragmented_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    data = json.dumps({"choices": [{"delta": {"content": "ışık"}}]}, ensure_ascii=False)
    stream = ('data: {"choices":[]}\r\n\r\ndata: ' + data +
              '\n\ndata: {"choices":[],\ndata: "usage":{"completion_tokens":3}}\n\ndata: [DONE]').encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: iter(bytes([b]) for b in stream))
    client = OpenAICompatibleProvider("https://offline.invalid")
    chunks = list(client.chat(model="x", messages=[], stream=True))
    assert len(chunks) == 2 and chunks[0]["message"]["content"] == "ışık"
    assert chunks[1]["eval_count"] == 3
    with pytest.raises(RuntimeError, match="JSON"):
        list(client._events([b"data: {"]))


@pytest.mark.parametrize("stream", [True, False])
def test_http_error(monkeypatch: pytest.MonkeyPatch, stream: bool) -> None:
    body = io.BytesIO()
    error = urllib.error.HTTPError("https://offline.invalid", 401, "", {}, body)
    monkeypatch.setattr(urllib.request, "urlopen", Mock(side_effect=error))
    client = OpenAICompatibleProvider("https://offline.invalid")
    with pytest.raises(RuntimeError, match="401.*API"):
        list(client.chat(model="x", messages=[], stream=stream))
    assert body.closed


def test_mcp_close_timeout() -> None:
    client = MCPServerConnection({})
    proc = Mock()
    proc.poll.return_value = None
    proc.wait.side_effect = [subprocess.TimeoutExpired("mcp", 2), 0]
    response = Mock()
    client._process = proc
    client._sse_response = response
    client.close()
    client.close()
    proc.kill.assert_called_once()
    assert proc.wait.call_count == 2
    response.close.assert_called_once()
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        pipe.close.assert_called_once()


def test_missed_and_early_occurrence() -> None:
    now = datetime.now(timezone.utc)
    for hours in (-5000, 1):
        due = now + timedelta(hours=hours, minutes=30)
        result = TaskManager.next_occurrence(due.isoformat(), "hourly")
        assert result > max(due, now)
        assert result - max(due, now) <= timedelta(hours=1)
        assert result.minute == due.minute


def test_rag_limit_and_image_budget(memory: MemoryManager, monkeypatch: pytest.MonkeyPatch) -> None:
    kb = KnowledgeBase(memory.repository)
    monkeypatch.setattr(kb, "search", lambda *_: [{"content": "x" * 900, "title": "T", "chunk_index": 0}])
    assert not kb.prompt_context("x", max_chars=10)
    assert 0 < len(kb.prompt_context("x", max_chars=220)) <= 220
    agent = NexusAgent.__new__(NexusAgent)
    agent.memory = memory
    agent.config = Config(NUM_CTX=1024)
    monkeypatch.setattr(agent, "_system_prompt", lambda _: "system")
    memory.push("user", "resim")
    with pytest.raises(RuntimeError, match="num_ctx"):
        agent._ensure_context_budget(memory.active_conversation_id, "CHAT", "resim", 2)


def test_invalid_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert not FileService.path_is_safe("a\x00b", [str(tmp_path)])
    assert not PowerShellRunner.analyze("Get-Date\x00")[0]
    assert not PowerShellRunner.analyze("  ")[0]
    monkeypatch.setattr("nexus.tools.git.shutil.which", lambda _: "git")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout=""))
    context = SimpleNamespace(config=SimpleNamespace(ALLOWED_ROOTS=[str(tmp_path)]))
    with pytest.raises(ValueError, match="geçerli"):
        GitStatusTool().prepare(context, {})

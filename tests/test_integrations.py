"""Offline checks for provider, MCP, Git, schedule, branch, and artifact integrations."""

from __future__ import annotations

import json
import queue
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus.core.config import Config
from nexus.core.memory import MemoryManager
from nexus.core.providers import OpenAICompatibleProvider
from nexus.core.task_manager import TaskManager
from nexus.storage.repositories import Repository
from nexus.tools.git import GitStatusTool
from nexus.tools.mcp_client import MCPClient, MCPServerConnection
from nexus.tools.registry import ToolContext, ToolRegistry
from nexus.ui.artifacts import artifact_preview_html, sanitize_html_artifact, sanitize_svg_artifact
from nexus.ui.slash_commands import resolve_slash_template


class _MemoryAudit:
    def __init__(self) -> None:
        self.audits: list[tuple[str, dict[str, object], str, str]] = []

    def log_tool_audit(
        self, tool_name: str, arguments: dict[str, object], approval_result: str,
        result_summary: str,
    ) -> None:
        self.audits.append((tool_name, arguments, approval_result, result_summary))

    def add_note(self, note: str) -> str:
        return note

    def get_latest_undo_record(self) -> dict[str, object] | None:
        return None

    def list_undo_records(self, limit: int = 20) -> list[dict[str, object]]:
        return []

    def schedule_task(
        self, title: str, prompt: str, scheduled_at: str,
        conversation_id: str | None = None, recurrence: str = "",
    ) -> dict[str, object]:
        return {}


def test_openai_provider_mock_http_and_tool_call_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class Response:
        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self, _limit: int) -> bytes:
            return json.dumps({
                "choices": [{"message": {"role": "assistant", "content": "tamam"}}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 2},
            }).encode()

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> Response:
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data.decode())
        captured["authorization"] = request.get_header("Authorization")
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    provider = OpenAICompatibleProvider("http://localhost:1234/v1/", "secret", timeout=5)
    result = provider.chat(
        model="openai:local-model",
        messages=[{"role": "user", "content": "test"}],
        options={"temperature": 0.1, "num_predict": 120},
    )
    assert captured["url"] == "http://localhost:1234/v1/chat/completions"
    assert captured["authorization"] == "Bearer secret"
    assert captured["body"]["model"] == "local-model"
    assert captured["body"]["max_tokens"] == 120
    assert result["message"]["content"] == "tamam"
    assert result["prompt_eval_count"] == 9

    messages = OpenAICompatibleProvider._messages([
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call-a", "function": {"name": "echo", "arguments": {"text": "a"}}},
            {"id": "call-b", "function": {"name": "echo", "arguments": {"text": "b"}}},
        ]},
        {"role": "tool", "tool_name": "echo", "content": "first"},
        {"role": "tool", "tool_name": "echo", "content": "second"},
    ])
    assert messages[1]["tool_call_id"] == "call-a"
    assert messages[2]["tool_call_id"] == "call-b"


def test_mcp_mock_stdio_discovery_approval_and_audit(tmp_path: Path) -> None:
    server_file = tmp_path / "mock_mcp.py"
    server_file.write_text(
        "import json,sys\n"
        "for line in sys.stdin:\n"
        " message=json.loads(line)\n"
        " if 'id' not in message: continue\n"
        " method=message.get('method')\n"
        " if method=='initialize': result={'protocolVersion':'2024-11-05','capabilities':{},'serverInfo':{'name':'test'}}\n"
        " elif method=='tools/list': result={'tools':[{'name':'echo','description':'Echo input','inputSchema':{'type':'object','properties':{'text':{'type':'string'}},'required':['text']}}]}\n"
        " elif method=='tools/call': result={'content':[{'type':'text','text':message['params']['arguments']['text']}]}\n"
        " else: result={}\n"
        " print(json.dumps({'jsonrpc':'2.0','id':message['id'],'result':result}),flush=True)\n",
        encoding="utf-8",
    )
    config_path = tmp_path / "mcp_servers.json"
    config_path.write_text(json.dumps({
        "servers": [{"name": "demo", "transport": "stdio", "command": sys.executable, "args": [str(server_file)]}],
    }), encoding="utf-8")
    audit_memory = _MemoryAudit()
    config = SimpleNamespace(ALLOWED_ROOTS=[])
    denied_registry = ToolRegistry(ToolContext(config, audit_memory, lambda *_args: False))
    client = MCPClient(str(config_path))
    try:
        assert client.discover(denied_registry) == 1
        denied = denied_registry.execute("mcp_demo_echo", {"text": "hello"}, "MCP_OPS")
        assert denied.approval_result == "denied"
        assert audit_memory.audits[-1][2] == "denied"

        approved_registry = ToolRegistry(ToolContext(config, audit_memory, lambda *_args: True))
        dynamic_tool = denied_registry._tools["mcp_demo_echo"]
        assert approved_registry.register_dynamic_tool(dynamic_tool)
        allowed = approved_registry.execute("mcp_demo_echo", {"text": "hello"}, "MCP_OPS")
        assert allowed.output == "hello"
        assert allowed.approval_result == "approved"
        assert audit_memory.audits[-1][2] == "approved"
    finally:
        client.close()


def test_git_tools_are_read_only_and_confined_to_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "repo"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    calls: list[tuple[list[str], bool]] = []
    monkeypatch.setattr("nexus.tools.git.shutil.which", lambda _name: "git")

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append((command, bool(kwargs["shell"])))
        return subprocess.CompletedProcess(command, 0, stdout=str(workspace), stderr="")

    monkeypatch.setattr("nexus.tools.git.subprocess.run", fake_run)
    tool = GitStatusTool()
    context = ToolContext(
        SimpleNamespace(ALLOWED_ROOTS=[str(workspace)]), _MemoryAudit(), lambda *_args: False,
    )
    with pytest.raises(ValueError, match="izin verilen"):
        tool.prepare(context, {"workspace": str(outside)})
    assert not calls

    prepared = tool.prepare(context, {"workspace": str(workspace)})
    output = tool.execute(context, {}, prepared)
    assert output == str(workspace)
    assert all(shell is False for _command, shell in calls)
    assert calls[-1][0][-3:] == ["status", "--short", "--branch"]


def test_recurring_schedule_reschedules_after_completion(tmp_path: Path) -> None:
    config = Config(
        DATABASE_FILE=str(tmp_path / "tasks.sqlite3"),
        HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "settings.json"),
    )
    memory = MemoryManager(config)
    repository = Repository(config.ensure_database())
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    task = repository.create_scheduled_task(
        "repeat-1", memory.active_conversation_id, "Özet", "Sohbeti özetle", past, "daily",
    )
    manager = memory.task_manager
    assert manager.claim(str(task["id"]))
    assert manager.start(str(task["id"]))
    assert manager.finish(str(task["id"]), "completed", "bitti")
    updated = next(item for item in manager.list() if item["id"] == task["id"])
    assert updated["status"] == "scheduled"
    assert updated["recurrence"] == "daily"
    assert TaskManager.normalize_datetime(updated["scheduled_at"]) > datetime.now(timezone.utc)
    config.ensure_database().close_thread_connection()


def test_conversation_branches_templates_and_slash_expansion(tmp_path: Path) -> None:
    config = Config(
        DATABASE_FILE=str(tmp_path / "memory.sqlite3"),
        HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "settings.json"),
    )
    memory = MemoryManager(config)
    conversation_id = memory.active_conversation_id
    memory.push("user", "Eski istek", conversation_id)
    memory.push("assistant", "Eski yanıt", conversation_id)
    assert memory.remove_last_turn_for_regeneration(conversation_id) == "Eski istek"
    memory.push("user", "Yeni istek", conversation_id)
    memory.push("assistant", "Yeni yanıt", conversation_id)
    assert memory.switch_conversation_branch(conversation_id, 1)
    assert [item["content"] for item in memory.conversation_messages(conversation_id)] == [
        "Eski istek", "Eski yanıt",
    ]
    assert memory.switch_conversation_branch(conversation_id, 2)
    assert [item["content"] for item in memory.conversation_messages(conversation_id)] == [
        "Yeni istek", "Yeni yanıt",
    ]

    memory.save_prompt_template("kontrol", "Kod kontrolü", "Kodda hata ve güvenlik sorunu ara")
    assert memory.list_prompt_templates()[0]["name"] == "kontrol"
    expanded, name = resolve_slash_template("/kontrol bu kodu incele", {"kontrol": "Kod inceleme yönergesi"})
    assert expanded == "Kod inceleme yönergesi\n\nbu kodu incele"
    assert name == "kontrol"
    assert resolve_slash_template("/temizle", {}) == ("", "clear")
    assert Config(OPENAI_MODEL="local-a,local-b").OPENAI_MODELS == ("local-a", "local-b")
    config.OPENAI_API_KEY = "must-not-be-saved"
    config.save_settings()
    persisted = Repository(config.ensure_database()).get_setting("app_settings", {})
    assert "must-not-be-saved" not in json.dumps(persisted)
    config.ensure_database().close_thread_connection()


def test_static_artifact_preview_blocks_scripts_and_external_resources() -> None:
    clean = sanitize_html_artifact(
        '<h1>Merhaba</h1><script>steal()</script><img src="https://bad.test/a" onerror="steal()">'
        '<p onclick="steal()" style="background:url(https://bad.test/x)">Güvenli</p>'
    )
    assert "Merhaba" in clean and "Güvenli" in clean
    assert "steal" not in clean and "https://bad.test" not in clean
    svg = sanitize_svg_artifact(
        '<svg xmlns="http://www.w3.org/2000/svg" onload="steal()">'
        '<script>steal()</script><rect width="20" height="10"/>'
        '<image href="https://bad.test/a"/></svg>'
    ).decode()
    assert "rect" in svg and "onload" not in svg and "https://bad.test" not in svg
    assert "çalıştırılmaz" in artifact_preview_html("javascript", "alert(1)")
    assert "A" in artifact_preview_html("mermaid", "graph TD\nA-->B")
    assert "B" in artifact_preview_html("mermaid", "graph TD\nA-->B")
    html_preview = artifact_preview_html(
        "html", "<style>h1{color:green;background:url(https://bad.test/a)}</style><h1>Güvenli</h1>",
    )
    assert "color:green" in html_preview and "https://bad.test" not in html_preview


def test_mcp_legacy_sse_transport_with_mocked_server(monkeypatch: pytest.MonkeyPatch) -> None:
    event_queue: queue.Queue[bytes | None] = queue.Queue()
    event_queue.put(b"event: endpoint\n")
    event_queue.put(b"data: /messages\n")
    event_queue.put(b"\n")

    class EventStream:
        def __iter__(self) -> EventStream:
            return self

        def __next__(self) -> bytes:
            line = event_queue.get(timeout=3)
            if line is None:
                raise StopIteration
            return line

        def close(self) -> None:
            event_queue.put(None)

    class Response:
        headers = {"Content-Type": "text/event-stream"}

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> object:
        if request.get_method() == "GET":
            return EventStream()
        payload = json.loads(request.data.decode())
        method = payload["method"]
        if method == "initialize":
            result: dict[str, object] = {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "serverInfo": {"name": "mock-sse"},
            }
        else:
            result = {"tools": []}
        event = json.dumps({"jsonrpc": "2.0", "id": payload["id"], "result": result})
        event_queue.put(f"data: {event}\n".encode())
        event_queue.put(b"\n")
        return Response()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    connection = MCPServerConnection({
        "name": "mock-sse", "transport": "sse", "url": "http://localhost:8765/sse",
    })
    try:
        connection.connect()
        assert connection.list_tools() == []
    finally:
        connection.close()

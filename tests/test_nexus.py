"""Offline tests for routing, safety rules, SQLite migration, and tool gating."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import struct
import subprocess
import threading
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

from nexus.audio import tts as tts_module
from nexus.audio.tts import TTSService
from nexus.core.agent import NexusAgent
from nexus.core.cancellation import CancellationEvent
from nexus.core.config import Config
from nexus.core.memory import MemoryManager
from nexus.core.model_manager import ModelManager
from nexus.core.multi_agent import MultiAgentCoordinator
from nexus.core.router import IntentRouter
from nexus.core.types import normalize_tool_call
from nexus.storage.db import Database
from nexus.storage.migration import migrate_legacy_json, migrate_undo_log
from nexus.storage.repositories import Repository
from nexus.tools import TOOL_REGISTRY, NativeTools, ToolRegistry
from nexus.tools.files import FileService
from nexus.tools.powershell import PowerShellRunner, PowerShellTool
from nexus.tools.registry import ToolContext, ToolExecution
from nexus.ui.main_window import NexusWindow
from nexus.ui.workers import WorkerThread


@pytest.mark.parametrize(
    ("prompt", "expected_intent", "needs_search"),
    [
        ("Nasılsın?", "CHAT", False),
        ("Fotosentez nasıl çalışır?", "CHAT", False),
        ("Bugünkü haberleri özetle", "WEB_SEARCH", True),
        ("Bitcoin fiyatı bugün ne?", "WEB_SEARCH", True),
        ("Yarın saat 15:00'te bana raporu özetlemeyi hatırlat", "TASK_OPS", False),
        ("Masaüstündeki rapor.txt dosyasını oku", "FILE_OPS", False),
        ("How are you?", "CHAT", False),
        ("What is photosynthesis?", "CHAT", False),
        ("Who is CEO of OpenAI currently?", "WEB_SEARCH", True),
        ("What's the Bitcoin price today?", "WEB_SEARCH", True),
        ("ABD başkanı kim?", "WEB_SEARCH", True),
        ("Kanada'nın başbakanı kim?", "WEB_SEARCH", True),
        ("Japonya'da belediye başkanı kim?", "WEB_SEARCH", True),
        ("Who is the president of Brazil?", "WEB_SEARCH", True),
        ("Who is currently the mayor of London?", "WEB_SEARCH", True),
        ("Who is the CEO of this company?", "WEB_SEARCH", True),
        ("Read file notes.txt", "FILE_OPS", False),
    ],
)
def test_router_and_dynamic_search_languages(
    prompt: str, expected_intent: str, needs_search: bool,
) -> None:
    router = IntentRouter(Config(AUTO_WEB_SEARCH=True), "unused-offline-model")
    assert router.route(prompt)["type"] == expected_intent
    assert router.needs_dynamic_search(prompt) is needs_search


@pytest.mark.parametrize(
    "prompt",
    [
        "İnternette ara: güncel uzay haberleri",
        "Search online for today's space news",
    ],
)
def test_explicit_web_requests_route_to_search(prompt: str) -> None:
    assert IntentRouter(Config(), "unused-offline-model").route(prompt)["type"] == "WEB_SEARCH"


def test_static_role_definition_does_not_force_web_search() -> None:
    router = IntentRouter(Config(), "unused-offline-model")
    assert router.route("What is a president?")["type"] == "CHAT"
    assert router.needs_dynamic_search("What is a president?") is False


def test_web_search_intent_runs_search_without_model_tool_call() -> None:
    class FakeMemory:
        active_conversation_id = "conversation-web"
        knowledge_search_status = None

        def __init__(self) -> None:
            self.history: list[dict[str, str]] = []

        def push(self, role: str, content: str, conversation_id: str | None = None) -> None:
            self.history.append({"role": role, "content": content})

        def clean_history(self, _conversation_id: str) -> list[dict[str, str]]:
            return list(self.history)

        def knowledge_context(self, _query: str, max_chars: int = 6000) -> str:
            return ""

    memory = FakeMemory()
    config = Config(MULTI_AGENT_ENABLED=False)
    agent = NexusAgent.__new__(NexusAgent)
    agent.config = config
    agent.memory = memory
    agent.model = "offline-model"
    agent.router = SimpleNamespace(
        route=lambda _text, cancel_event=None: {"type": "WEB_SEARCH", "complexity": "SIMPLE"},
    )
    agent.tool_registry = SimpleNamespace(schemas_for_intent=lambda _intent: [{"type": "function"}])
    agent._callback_defaults = {
        "thinking_callback": None, "answer_started_callback": None,
        "status_callback": None, "tool_event_callback": None,
    }
    agent._ensure_context_budget = lambda *_args: None
    agent._system_prompt = lambda _intent: "system"
    searched: list[tuple[str, dict[str, object]]] = []
    agent._execute_tool = lambda name, args, *_rest: (
        searched.append((name, args))
        or ToolExecution("Kaynak: https://example.invalid/current", "🔍 Web arandı", "not_required")
    )
    captured_messages: list[dict[str, object]] = []
    agent._chat = lambda **_kwargs: {"message": {"role": "assistant", "content": ""}}

    def capture_final(messages: list[dict[str, object]], _cancel_event: object = None) -> Iterator[str]:
        captured_messages.extend(messages)
        yield "Kaynaklara dayalı yanıt."

    agent._stream = capture_final
    agent._learn_prompt_usage = lambda *_args: None
    agent._fit_tool_outputs = lambda _messages: True

    answer = "".join(agent._process("Kanada'nın başbakanı kim?"))

    assert answer == "Kaynaklara dayalı yanıt."
    assert searched == [("web_ara", {"sorgu": "Kanada'nın başbakanı kim?"})]
    assert any(message.get("role") == "tool" for message in captured_messages)
    assert "Model web_ara aracı çağrısı üretmediği için arama yapılmadı" not in answer


def test_tool_loop_executes_multiple_steps_and_returns_final_answer() -> None:
    class FakeMemory:
        active_conversation_id = "conversation-tools"
        knowledge_search_status = None

        def __init__(self) -> None:
            self.history: list[dict[str, str]] = []

        def push(self, role: str, content: str, conversation_id: str | None = None) -> None:
            self.history.append({"role": role, "content": content})

        def clean_history(self, _conversation_id: str) -> list[dict[str, str]]:
            return list(self.history)

        def knowledge_context(self, _query: str, max_chars: int = 6000) -> str:
            return ""

    config = Config(MULTI_AGENT_ENABLED=False)
    memory = FakeMemory()
    agent = NexusAgent.__new__(NexusAgent)
    agent.config = config
    agent.memory = memory
    agent.model = "offline-model"
    agent.router = SimpleNamespace(
        route=lambda _text, cancel_event=None: {"type": "FILE_OPS", "complexity": "SIMPLE"},
    )
    agent.tool_registry = SimpleNamespace(
        schemas_for_intent=lambda _intent: [{"type": "function", "function": {"name": "tools"}}],
    )
    agent._callback_defaults = {
        "thinking_callback": None, "answer_started_callback": None,
        "status_callback": None, "tool_event_callback": None,
    }
    agent._ensure_context_budget = lambda *_args: None
    agent._system_prompt = lambda _intent: "system"
    agent._learn_prompt_usage = lambda *_args: None
    agent._fit_tool_outputs = lambda _messages: True
    calls = [
        {"message": {"role": "assistant", "content": "", "tool_calls": [{
            "function": {"name": "klasor_listele", "arguments": {"filepath": "src"}},
        }]}},
        {"message": {"role": "assistant", "content": "", "tool_calls": [{
            "function": {"name": "dosya_oku", "arguments": {"filepath": "src/main.py"}},
        }]}},
        {"message": {"role": "assistant", "content": ""}},
    ]
    seen_messages: list[list[dict[str, object]]] = []

    def fake_chat(**kwargs: object) -> dict[str, object]:
        seen_messages.append(kwargs["messages"])
        return calls.pop(0)

    agent._chat = fake_chat
    executed: list[str] = []

    def execute_tool(name: str, _args: dict[str, object], *_rest: object) -> ToolExecution:
        executed.append(name)
        output = "📄 main.py" if name == "klasor_listele" else "print('hello')"
        return ToolExecution(output, f"Araç tamamlandı: {name}", "not_required")

    agent._execute_tool = execute_tool
    final_messages: list[dict[str, object]] = []

    def fake_stream(messages: list[dict[str, object]], _cancel: object = None) -> Iterator[str]:
        final_messages.extend(messages)
        yield "İki araç sonucu birlikte değerlendirildi."

    agent._stream = fake_stream

    answer = "".join(agent._process("src klasörünü incele ve ana dosyayı oku"))

    assert executed == ["klasor_listele", "dosya_oku"]
    assert answer == "İki araç sonucu birlikte değerlendirildi."
    assert [item["role"] for item in final_messages if item["role"] == "tool"] == [
        "tool", "tool",
    ]
    assert "print('hello')" in " ".join(
        str(item.get("content", "")) for item in final_messages if item["role"] == "tool"
    )
    assert any(
        item.get("tool_name") == "klasor_listele"
        for item in seen_messages[1]
        if item.get("role") == "tool"
    )


def test_web_fetch_tool_names_are_available_without_network_access() -> None:
    assert "web_fetch" in TOOL_REGISTRY
    assert "url_oku" in TOOL_REGISTRY
    assert NativeTools.web_fetch("file:///etc/passwd").startswith("HATA:")


def test_stopping_tts_does_not_cancel_text_generation() -> None:
    agent = SimpleNamespace(
        config=SimpleNamespace(VOICE_RESPONSE_ENABLED=True),
        memory=SimpleNamespace(active_conversation_id="conversation-audio"),
    )
    worker = WorkerThread(agent, "Yanıtı üret")

    worker.request_stop_audio()

    assert worker.voice_cancel_event.is_set()
    assert not worker.cancel_event.is_set()


@pytest.mark.parametrize(
    "command",
    [
        "i`e`x 'Write-Output safe'",
        "[Convert]::FromBase64String('YQ==')",
        "A`d`d-Type -AssemblyName Example",
        "[Reflection.Assembly]::Load($bytes)",
        "[ScriptBlock]::Create('Get-Process')",
        "Start-BitsTransfer -Source https://example.invalid/a",
        "Set-ExecutionPolicy Bypass",
        "powershell.exe -noP -enc aGk=",
        "New-Object Net.WebClient",
        "Start-Process calc.exe",
        "Get-Process; i`e`x 'bad'",
    ],
)
def test_powershell_blocks_hidden_and_dangerous_commands(command: str) -> None:
    allowed, reason, _high_risk = PowerShellRunner.analyze(command)
    assert not allowed
    assert "ENGELLENDİ" in reason


@pytest.mark.parametrize(
    "command",
    [
        "Get-Process | Select-Object Name | Format-Table Name",
        "Test-Path 'C:\\Temp'",
        "Measure-Object -InputObject 'abc'",
        "Get-ChildItem | Where-Object Name -like '*.py'",
        "Get-Process | Select-Object Name",
        "Test-Path 'C:\\Temp\\a>b'",
    ],
)
def test_powershell_read_only_allowlist_uses_standard_approval(command: str) -> None:
    allowed, _reason, high_risk = PowerShellRunner.analyze(command)
    assert allowed
    assert not high_risk


def test_powershell_classifies_modifying_and_unknown_commands_as_high_risk() -> None:
    for command in (
        "Get-Process; Remove-Item .\\old.txt",
        "Write-Output 'hello'",
        "Get-ChildItem | Where-Object { Set-Content a b; $true }",
        "Get-Process > C:\\Users\\test\\out.txt",
        "Get-Process >> log.txt",
        "Get-Process >out.txt",
        "Get-Process 2>error.log",
        "Get-Process *>all.log",
        "Get-Content a.txt | ForEach-Object { $_ }",
    ):
        allowed, _reason, high_risk = PowerShellRunner.analyze(command)
        assert allowed
        assert high_risk


def test_cancellation_event_calls_registered_hooks_once() -> None:
    event = CancellationEvent()
    calls: list[str] = []
    event.add_callback(lambda: calls.append("cancelled"))
    event.set()
    event.set()

    assert event.is_set()
    assert calls == ["cancelled"]


def test_agent_callback_scopes_are_isolated_between_threads() -> None:
    agent = NexusAgent.__new__(NexusAgent)
    agent._callback_lock = threading.RLock()
    agent._callback_local = threading.local()
    agent._callback_defaults = {
        "thinking_callback": None, "answer_started_callback": None,
        "status_callback": None, "tool_event_callback": None,
    }
    barrier = threading.Barrier(2)
    received: dict[str, list[str]] = {"first": [], "second": []}

    def run_task(task: str) -> None:
        with agent.callback_scope(thinking_callback=lambda value: received[task].append(value)):
            barrier.wait(timeout=2)
            agent.thinking_callback(task)

    threads = [threading.Thread(target=run_task, args=(task,)) for task in received]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)

    assert all(not thread.is_alive() for thread in threads)
    assert received == {"first": ["first"], "second": ["second"]}
    assert agent.thinking_callback is None


def test_cancelled_ollama_stream_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    config = Config()
    agent = NexusAgent.__new__(NexusAgent)
    agent.config = config
    agent.model = "offline-model"
    agent.thinking_callback = None
    agent.answer_started_callback = None
    cancel_event = CancellationEvent()
    closed = threading.Event()

    def fake_chat(**_arguments: object) -> Iterator[dict[str, object]]:
        try:
            yield {"message": {"content": "İlk parça"}}
            cancel_event.set()
            yield {"message": {"content": "Bu parça gösterilmemeli."}}
        finally:
            closed.set()

    monkeypatch.setattr("nexus.core.agent.ollama.chat", fake_chat)
    output = "".join(agent._stream([{"role": "user", "content": "test"}], cancel_event))
    assert "Bu parça gösterilmemeli" not in output
    assert closed.is_set()


def test_context_budget_counts_and_trims_tool_results() -> None:
    agent = NexusAgent.__new__(NexusAgent)
    agent.config = Config(NUM_CTX=1024, TOKEN_CHAR_RATIO=3.0)
    messages = [
        {"role": "system", "content": "sistem " * 25},
        {"role": "user", "content": "sonuçları özetle"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "web_ara", "arguments": {"query": "güncel bilgi"}}},
        ]},
        {"role": "tool", "tool_name": "web_ara", "content": "kaynak çıktısı " * 4000},
    ]
    before = agent._estimate_tokens(messages)

    assert agent._fit_tool_outputs(messages)
    assert before > 1024 * 0.82
    assert agent._estimate_tokens(messages) <= int(1024 * 0.82)
    assert "bağlam bütçesi için kısaltıldı" in str(messages[-1]["content"])


def test_tool_prompt_usage_updates_and_persists_token_ratio(tmp_path: Path) -> None:
    config = Config(DATABASE_FILE=str(tmp_path / "tool-usage.sqlite3"))
    agent = NexusAgent.__new__(NexusAgent)
    agent.config = config
    messages = [
        {"role": "user", "content": "Soruyu yanıtla"},
        {"role": "tool", "content": "Araç çıktısı " * 100},
    ]
    prompt_chars = agent._prompt_character_count(messages)

    agent._learn_prompt_usage(prompt_chars, 500)

    assert 2.0 < config.TOKEN_CHAR_RATIO < 3.0
    saved = Repository(config.ensure_database()).get_setting("app_settings")
    assert saved["token_char_ratio"] == config.TOKEN_CHAR_RATIO
    config.ensure_database().close_thread_connection()


def test_cancel_ollama_closes_active_client() -> None:
    agent = NexusAgent.__new__(NexusAgent)
    agent._ollama_client_lock = threading.RLock()
    closed = threading.Event()
    agent._ollama_client = SimpleNamespace(close=closed.set)

    agent.cancel_ollama()

    assert closed.is_set()
    assert agent._ollama_client is None


def test_tts_synthesis_cancels_inflight_edge_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    config = SimpleNamespace(AUDIO_CACHE_DIR=str(tmp_path), VOICE_TR="tr-TR-Test")
    service = TTSService(config)  # type: ignore[arg-type]
    cancel_event = CancellationEvent()
    started = threading.Event()

    async def wait_forever(_path: str) -> None:
        started.set()
        await asyncio.Future()

    monkeypatch.setattr(
        tts_module.edge_tts, "Communicate",
        lambda *_args: SimpleNamespace(save=wait_forever),
    )
    timer = threading.Timer(0.05, cancel_event.set)
    timer.start()
    try:
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(service._synthesize("iptal testi", str(tmp_path / "out.mp3"), cancel_event))
    finally:
        timer.join(timeout=1)

    assert started.is_set()


def test_tts_cancellation_interrupts_waiting_for_audio_lock(tmp_path: Path) -> None:
    service = TTSService(SimpleNamespace(AUDIO_CACHE_DIR=str(tmp_path)))  # type: ignore[arg-type]
    service._speak_lock.acquire()
    cancel_event = CancellationEvent()
    timer = threading.Timer(0.05, cancel_event.set)
    timer.start()
    try:
        assert service.speak_stream(iter(()), cancel_event) is True
        assert service._speak_lock.locked()
    finally:
        timer.join(timeout=1)
        service._speak_lock.release()


@pytest.mark.skipif(os.name != "nt", reason="PowerShell süreç sınırı yalnızca Windows'ta bulunur")
def test_powershell_cancellation_stops_process_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeProcess:
        returncode: int | None = None

        def __init__(self, cancellation: CancellationEvent) -> None:
            self.cancellation = cancellation

        def communicate(self, timeout: float) -> tuple[str, str]:
            self.cancellation.set()
            raise subprocess.TimeoutExpired("powershell.exe", timeout)

        def poll(self) -> int | None:
            return self.returncode

        def terminate(self) -> None:
            self.returncode = 1

        def wait(self, timeout: float) -> int:
            return 1

        def kill(self) -> None:
            self.returncode = 1

    event = CancellationEvent()
    process = FakeProcess(event)
    launch_flags: list[int] = []
    monkeypatch.setattr(PowerShellRunner, "is_elevated", staticmethod(lambda: False))
    monkeypatch.setattr(
        "nexus.tools.powershell.subprocess.Popen",
        lambda *_args, **kwargs: (launch_flags.append(kwargs["creationflags"]) or process),
    )
    monkeypatch.setattr(PowerShellRunner, "_create_process_job", staticmethod(lambda _process: None))
    stopped: list[bool] = []
    monkeypatch.setattr(
        PowerShellRunner, "_stop_process_tree",
        staticmethod(lambda _process, _job: stopped.append(True)),
    )

    result = PowerShellRunner.run("Get-Process", cancel_event=event)
    assert "iptal edildi" in result
    assert stopped == [True]
    assert launch_flags[0] & subprocess.CREATE_NEW_PROCESS_GROUP


@pytest.mark.skipif(os.name != "nt", reason="PowerShell süreç sınırı yalnızca Windows'ta bulunur")
def test_powershell_timeout_stops_process_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeProcess:
        returncode: int | None = None

        def communicate(self, timeout: float) -> tuple[str, str]:
            raise subprocess.TimeoutExpired("powershell.exe", timeout)

        def poll(self) -> int | None:
            return self.returncode

    process = FakeProcess()
    stopped: list[bool] = []
    monkeypatch.setattr(PowerShellRunner, "is_elevated", staticmethod(lambda: False))
    monkeypatch.setattr(
        "nexus.tools.powershell.subprocess.Popen", lambda *_args, **_kwargs: process,
    )
    monkeypatch.setattr(PowerShellRunner, "_create_process_job", staticmethod(lambda _process: None))
    monkeypatch.setattr(
        PowerShellRunner, "_stop_process_tree",
        staticmethod(lambda _process, _job: stopped.append(True)),
    )

    result = PowerShellRunner.run("Get-Process", timeout=1)
    assert "timeout" in result
    assert stopped == [True]


@pytest.mark.skipif(os.name != "nt", reason="Windows yönetici belirteci yalnızca Windows'ta bulunur")
def test_powershell_refuses_elevated_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(PowerShellRunner, "is_elevated", staticmethod(lambda: True))
    result = PowerShellRunner.run("Get-Process")
    assert "yönetici yetkisiyle" in result


def test_tts_clean_replaces_code_and_removes_markdown_without_audio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_audio_call(*_args: object, **_kwargs: object) -> None:
        pytest.fail("TTS temizliği ses servisi çağırmamalı")

    monkeypatch.setattr(tts_module.edge_tts, "Communicate", fail_audio_call)
    monkeypatch.setattr(tts_module.pygame.mixer, "get_init", fail_audio_call)
    monkeypatch.setattr(tts_module.pygame.mixer, "init", fail_audio_call)
    cleaned = TTSService._clean("**Merhaba**\n```python\nprint('x')\n```\n# Başlık")

    assert "Kod Bloğu" in cleaned
    assert "Merhaba" in cleaned
    assert "Başlık" in cleaned
    assert not any(marker in cleaned for marker in ("**", "```", "#"))


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Database]:
    database = Database(str(tmp_path / "nexus.sqlite3"))
    yield database
    database.close_thread_connection()


def test_legacy_json_migration_is_idempotent_and_backed_up(
    tmp_path: Path, database: Database,
) -> None:
    conversation_id = "conversation-legacy"
    history_path = tmp_path / "nexus_history.json"
    memory_path = tmp_path / "nexus_memory.json"
    settings_path = tmp_path / "nexus_settings.json"
    history_path.write_text(json.dumps({
        "conversations": [{
            "id": conversation_id, "title": "Eski sohbet", "created_at": "2026-01-02T03:04:05",
            "summary": "Önceki karar", "pinned": True,
        }],
        "messages": [
            {"conversation_id": conversation_id, "role": "user", "content": "Alpha raporu", "timestamp": "t1"},
            {"conversation_id": conversation_id, "role": "assistant", "content": "Hazır.", "timestamp": "t2"},
        ],
        "active_conversation_id": conversation_id,
    }, ensure_ascii=False), encoding="utf-8")
    memory_path.write_text(json.dumps({"user_name": "Test", "system_notes": ["Hatırla"]}), encoding="utf-8")
    settings_path.write_text(json.dumps({"primary_model": "offline-model", "temperature": 0.4}), encoding="utf-8")

    migrate_legacy_json(database, str(history_path), str(memory_path), str(settings_path))
    migrate_legacy_json(database, str(history_path), str(memory_path), str(settings_path))
    repository = Repository(database)

    conversation = repository.get_conversation(conversation_id)
    assert conversation and conversation["pinned"] is True
    assert [message["content"] for message in repository.list_messages(conversation_id)] == [
        "Alpha raporu", "Hazır.",
    ]
    assert repository.get_setting("active_conversation_id") == conversation_id
    assert repository.get_setting("profile")["user_name"] == "Test"
    assert "system_notes" not in repository.get_setting("profile")
    assert repository.get_setting("app_settings")["primary_model"] == "offline-model"
    assert repository.list_notes() == ["Hatırla"]
    assert repository.search_conversations("Alpha")[0]["id"] == conversation_id
    assert Path(str(history_path) + ".bak").is_file()
    assert Path(str(memory_path) + ".bak").is_file()
    assert Path(str(settings_path) + ".bak").is_file()


def test_undo_schema_migration_is_idempotent(database: Database) -> None:
    migrate_undo_log(database)
    migrate_undo_log(database)

    marker = database.connection().execute(
        "SELECT COUNT(*) FROM migration_state WHERE migration_key='schema:file-undo-log-v1'"
    ).fetchone()[0]
    table = database.connection().execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='undo_log'"
    ).fetchone()
    assert marker == 1
    assert table is not None


def test_file_write_creation_can_be_undone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "created.txt"
    database_path = tmp_path / "undo-create.sqlite3"
    config = Config(DATABASE_FILE=str(database_path), UNDO_DIR=str(tmp_path / "undo"))
    memory = MemoryManager(config)
    monkeypatch.setattr(
        FileService, "resolve_user_path", staticmethod(lambda path, *_args: str(Path(path).resolve())),
    )

    written = FileService.write_file(
        str(target), "Nexus içerik", database=config.ensure_database(),
        undo_directory=config.UNDO_DIR,
    )
    record = memory.get_latest_undo_record()
    assert written.startswith("✅")
    assert record is not None and record["created"] is True
    assert "geri alınabilir" in written

    undone = FileService.undo_record(
        config.ensure_database(), record, FileService._hash_file(str(target)),
    )
    assert undone.startswith("✅")
    assert not target.exists()
    assert memory.get_latest_undo_record() is None
    config.ensure_database().close_thread_connection()


def test_file_overwrite_keeps_previous_version_and_can_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "overwrite.txt"
    target.write_text("önceki içerik", encoding="utf-8")
    config = Config(
        DATABASE_FILE=str(tmp_path / "undo-overwrite.sqlite3"),
        UNDO_DIR=str(tmp_path / "undo"),
    )
    memory = MemoryManager(config)
    monkeypatch.setattr(
        FileService, "resolve_user_path", staticmethod(lambda path, *_args: str(Path(path).resolve())),
    )

    written = FileService.write_file(
        str(target), "yeni içerik", database=config.ensure_database(),
        undo_directory=config.UNDO_DIR,
    )
    record = memory.get_latest_undo_record()
    assert record is not None and not record["created"]
    assert Path(str(record["backup_path"])).read_text(encoding="utf-8") == "önceki içerik"
    assert target.read_text(encoding="utf-8") == "yeni içerik"
    assert "geri alma kaydı" in written

    undone = FileService.undo_record(
        config.ensure_database(), record, FileService._hash_file(str(target)),
    )
    assert undone.startswith("✅")
    assert target.read_text(encoding="utf-8") == "önceki içerik"
    assert memory.get_latest_undo_record() is None
    config.ensure_database().close_thread_connection()


def test_file_undo_warns_and_requests_approval_after_external_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "external-change.txt"
    target.write_text("eski sürüm", encoding="utf-8")
    config = Config(
        DATABASE_FILE=str(tmp_path / "undo-conflict.sqlite3"),
        UNDO_DIR=str(tmp_path / "undo"),
    )
    memory = MemoryManager(config)
    monkeypatch.setattr(
        FileService, "resolve_user_path", staticmethod(lambda path, *_args: str(Path(path).resolve())),
    )
    FileService.write_file(
        str(target), "Nexus sürümü", database=config.ensure_database(),
        undo_directory=config.UNDO_DIR,
    )
    target.write_text("dışarıdan düzenlendi", encoding="utf-8")
    approvals: list[tuple[str, str]] = []

    def approve(title: str, prompt: str) -> bool:
        approvals.append((title, prompt))
        return True

    result = ToolRegistry(ToolContext(config, memory, approve)).execute(
        "dosya_geri_al", {}, "FILE_OPS",
    )

    assert result.output.startswith("✅")
    assert approvals
    assert "DIŞ DEĞİŞİKLİK VAR" in approvals[0][0]
    assert "sonradan düzenlenmiş içerik" in approvals[0][1]
    assert target.read_text(encoding="utf-8") == "eski sürüm"
    config.ensure_database().close_thread_connection()


def test_undo_pruning_enforces_record_and_backup_size_limits(
    database: Database, tmp_path: Path,
) -> None:
    repository = Repository(database)
    backup_paths: list[str] = []
    for index in range(5):
        backup_path = tmp_path / f"backup-{index}.txt"
        backup_path.write_text("abc", encoding="utf-8")
        backup_paths.append(str(backup_path))
        repository.add_undo_record(
            "dosya_yaz", f"target-{index}.txt", str(backup_path), "old", "new",
            created=False, backup_size=3,
        )

    removed = repository.prune_undo_records(max_records=3, max_backup_bytes=7)
    remaining = repository.list_undo_records(20)
    assert len(removed) == 3
    assert len(remaining) == 2
    assert sum(int(record["backup_size"]) for record in remaining) <= 7
    assert removed == backup_paths[:3]


def test_undo_pruning_keeps_at_most_two_hundred_records(database: Database) -> None:
    repository = Repository(database)
    for index in range(205):
        repository.add_undo_record(
            "dosya_yaz", f"target-{index}.txt", None, None, "new", created=True,
        )

    repository.prune_undo_records()
    assert len(repository.list_undo_records(200)) == 200
    assert repository.get_latest_undo()["target_path"] == "target-204.txt"


def test_large_file_overwrite_is_marked_as_not_undoable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "large-overwrite.txt"
    with target.open("wb") as output:
        output.truncate(FileService._UNDO_MAX_FILE_BYTES + 1)
    config = Config(
        DATABASE_FILE=str(tmp_path / "undo-large.sqlite3"),
        UNDO_DIR=str(tmp_path / "undo"),
    )
    memory = MemoryManager(config)
    monkeypatch.setattr(
        FileService, "resolve_user_path", staticmethod(lambda path, *_args: str(Path(path).resolve())),
    )

    result = FileService.write_file(
        str(target), "küçük yeni içerik", database=config.ensure_database(),
        undo_directory=config.UNDO_DIR,
    )
    record = memory.get_latest_undo_record()

    assert record is not None and record["backup_skipped"] is True
    assert record["backup_path"] is None
    assert "10 MB sınırını aştığı" in result
    config.ensure_database().close_thread_connection()


def test_workspace_sandbox_blocks_parent_sibling_and_symlink_escapes(
    tmp_path: Path,
) -> None:
    root = tmp_path / "work"
    sibling = tmp_path / "work2"
    root.mkdir()
    sibling.mkdir()
    allowed_file = root / "inside.txt"
    escaped_file = sibling / "outside.txt"
    allowed_file.write_text("izinli", encoding="utf-8")
    escaped_file.write_text("yasak", encoding="utf-8")

    assert FileService.resolve_user_path(str(allowed_file), [str(root)]) == str(allowed_file.resolve())
    assert FileService.resolve_user_path(str(escaped_file), [str(root)]) is None
    traversal = root / ".." / "work2" / "outside.txt"
    assert FileService.resolve_user_path(str(traversal), [str(root)]) is None

    link = root / "outside-link"
    try:
        link.symlink_to(sibling, target_is_directory=True)
    except OSError:
        pytest.skip("Bu Windows ortamında sembolik bağ oluşturma izni yok.")
    assert FileService.resolve_user_path(str(link / "outside.txt"), [str(root)]) is None


@pytest.mark.skipif(os.name != "nt", reason="Windows yol kuralları yalnızca Windows'ta geçerlidir")
def test_workspace_sandbox_is_case_insensitive_and_blocks_unc_and_short_name_escape(
    tmp_path: Path,
) -> None:
    import ctypes
    from ctypes import wintypes

    root = tmp_path / "WorkRoot"
    sibling = tmp_path / "WorkRoot2"
    root.mkdir()
    sibling.mkdir()
    inside = root / "Inside.txt"
    inside.write_text("içerik", encoding="utf-8")
    assert FileService.resolve_user_path(str(inside).upper(), [str(root).upper()]) is not None
    assert FileService.resolve_user_path(r"\\server\share\secret.txt", [str(root)]) is None

    get_short_name = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
    get_short_name.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    get_short_name.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    length = get_short_name(str(sibling), buffer, len(buffer))
    if length == 0 or length >= len(buffer) or buffer.value.casefold() == str(sibling).casefold():
        pytest.skip("Bu dosya sisteminde kısa 8.3 ad üretilemiyor.")
    alias_escape = os.path.join(buffer.value, "outside.txt")
    assert FileService.resolve_user_path(alias_escape, [str(root)]) is None


def test_workspace_roots_persist_and_denied_file_path_is_audited(
    tmp_path: Path,
) -> None:
    root = tmp_path / "allowed"
    outside = tmp_path / "private.txt"
    root.mkdir()
    outside.write_text("private", encoding="utf-8")
    config = Config(
        DATABASE_FILE=str(tmp_path / "workspace.sqlite3"),
        HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "settings.json"),
    )
    config.set_allowed_roots([str(root), str(root)])
    config.load_settings()
    memory = MemoryManager(config)
    registry = ToolRegistry(ToolContext(
        config=config, memory=memory, ask_approval=lambda _title, _prompt: pytest.fail("Onay istenmemeli"),
    ))

    denied = registry.execute("dosya_oku", {"filepath": str(outside)}, "FILE_OPS")
    audit = config.ensure_database().connection().execute(
        "SELECT approval_result FROM audit_log WHERE tool_name='dosya_oku' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert config.ALLOWED_ROOTS == [str(root.resolve())]
    assert "izinli çalışma alanlarının dışında" in denied.output
    assert audit["approval_result"] == "reddedildi"
    config.ensure_database().close_thread_connection()


def test_powershell_approval_explains_workspace_boundary_and_working_directory(
    tmp_path: Path,
) -> None:
    config = Config(
        DATABASE_FILE=str(tmp_path / "powershell-approval.sqlite3"),
        ALLOWED_ROOTS=[str(tmp_path)],
    )
    memory = MemoryManager(config)
    context = ToolContext(config, memory, lambda _title, _prompt: False)
    title, prompt = PowerShellTool().approval_text(
        context, {"komut": "Get-Process"}, (True, "Salt okunur komut", False),
    )
    assert "POWERSHELL ONAYI" in title
    assert f"Çalışma dizini: {os.path.abspath(os.getcwd())}" in prompt


def test_audit_repository_filters_and_pages(database: Database) -> None:
    repository = Repository(database)
    old_timestamp = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(timespec="seconds")
    recent_timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with database.transaction() as connection:
        connection.executemany(
            "INSERT INTO audit_log(timestamp,tool_name,arguments_json,approval_result,result_summary) "
            "VALUES(?,?,?,?,?)",
            [
                (old_timestamp, "web_ara", "{}", "approved", "eski kayıt"),
                (recent_timestamp, "dosya_oku", "{}", "approved", "yakın kayıt"),
                (recent_timestamp, "dosya_yaz", "{}", "denied", "reddedilen işlem"),
            ],
        )

    filtered = repository.list_audit({
        "tool_name": "dosya", "approval_result": "approved",
        "start_at": (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds"),
    })
    assert len(filtered) == 1
    assert filtered[0]["tool_name"] == "dosya_oku"
    assert repository.count_audit({"approval_result": "approved"}) == 2

    for index in range(205):
        repository.add_audit("test_arac", {"index": index}, "not_required", f"kayıt {index}")
    first_page = repository.list_audit({"tool_name": "test_arac"}, limit=200, offset=0)
    second_page = repository.list_audit({"tool_name": "test_arac"}, limit=200, offset=200)
    assert len(first_page) == 200
    assert len(second_page) == 5
    assert repository.count_audit({"tool_name": "test_arac"}) == 205
    assert first_page[0]["id"] > second_page[0]["id"]


def test_audit_csv_exports_only_sanitized_arguments(database: Database) -> None:
    repository = Repository(database)
    secret_content = "private contents must never be exported"
    repository.add_audit(
        "dosya_yaz", {"filepath": "report.txt", "content": secret_content},
        "approved", "Dosya yazıldı",
    )

    exported = repository.export_audit_csv({"tool_name": "dosya_yaz"})
    rows = list(csv.DictReader(io.StringIO(exported)))
    arguments = json.loads(rows[0]["arguments_json"])
    assert len(rows) == 1
    assert secret_content not in exported
    assert arguments["content_length"] == len(secret_content)
    assert arguments["content_sha256"] == hashlib.sha256(secret_content.encode()).hexdigest()


def test_audit_retention_deletes_only_older_than_cutoff(database: Database) -> None:
    repository = Repository(database)
    old_timestamp = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat(timespec="seconds")
    recent_timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with database.transaction() as connection:
        connection.executemany(
            "INSERT INTO audit_log(timestamp,tool_name,arguments_json,approval_result,result_summary) "
            "VALUES(?,?,?,?,?)",
            [
                (old_timestamp, "old_tool", "{}", "approved", "eski"),
                (recent_timestamp, "new_tool", "{}", "approved", "yeni"),
            ],
        )
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")

    assert repository.delete_audit_before(cutoff) == 1
    assert repository.count_audit() == 1
    assert repository.list_audit()[0]["tool_name"] == "new_tool"


def test_profile_notes_migrate_to_notes_table_and_stay_out_of_profile(database: Database) -> None:
    repository = Repository(database)
    repository.set_setting("profile", {
        "user_name": "Test", "system_notes": ["Eski not", "Eski not"],
    })
    config = Config(DATABASE_FILE=database.path)
    memory = MemoryManager(config)

    assert memory.profile["system_notes"] == ["Eski not"]
    assert "system_notes" not in repository.get_setting("profile")
    assert repository.list_notes() == ["Eski not"]
    memory.add_note("Yeni not")
    memory.save()
    assert memory.profile["system_notes"] == ["Eski not", "Yeni not"]
    assert "system_notes" not in repository.get_setting("profile")
    memory.clear_notes()
    assert memory.profile["system_notes"] == []


def test_sqlite_repository_inserts_updates_fts_and_wal(database: Database) -> None:
    repository = Repository(database)
    conversation = repository.create_conversation("Repo test")
    message_id = repository.add_message(conversation["id"], "user", "Rapor kelimesi burada")
    repository.update_message(message_id, "Güncellenmiş rapor kelimesi")
    found = repository.search_conversations("Güncellenmiş")

    assert found and found[0]["id"] == conversation["id"]
    assert repository.list_messages(conversation["id"])[0]["id"] == message_id
    assert database.connection().execute("PRAGMA journal_mode").fetchone()[0].casefold() == "wal"
    tables = {
        row["name"] for row in database.connection().execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view')"
        )
    }
    assert {
        "conversations", "messages", "notes", "settings", "audit_log", "messages_fts",
        "knowledge_documents", "knowledge_chunks", "chunk_embeddings", "knowledge_fts",
        "scheduled_tasks",
    } <= tables


def test_sqlite_backup_contains_committed_data(tmp_path: Path, database: Database) -> None:
    repository = Repository(database)
    conversation = repository.create_conversation("Yedek testi")
    repository.add_message(conversation["id"], "user", "Yedek içinde kalmalı")
    backup_path = tmp_path / "nexus-backup.sqlite3"

    assert database.backup_to(str(backup_path)) == str(backup_path.resolve())
    backup = Database(str(backup_path))
    try:
        backed_up = Repository(backup).list_messages(conversation["id"])
        assert backed_up and backed_up[0]["content"] == "Yedek içinde kalmalı"
    finally:
        backup.close_thread_connection()
    with pytest.raises(ValueError):
        database.backup_to(database.path)


def test_local_knowledge_index_chunks_searches_replaces_and_removes(database: Database) -> None:
    memory = MemoryManager(Config(DATABASE_FILE=database.path))
    source = "C:/Users/test/Documents/guide.md"
    document = memory.index_knowledge_text(
        source, "Geliştirici kılavuzu",
        "Yerel anahtar güvenli saklanmalıdır. Arama dizini belge parçalarını kullanır.",
    )

    results = memory.search_knowledge("anahtar saklanmalıdır")
    assert document["chunk_count"] == 1
    assert results and results[0]["title"] == "Geliştirici kılavuzu"
    assert memory.search_knowledge("anahtar bulunmayanbirterim")
    assert "Yerel bilgi bankasından" in memory.knowledge_context("anahtar saklanmalıdır")

    memory.index_knowledge_text(source, "Güncel kılavuz", "Dosya artık model bağlamını anlatıyor.")
    assert memory.search_knowledge("anahtar saklanmalıdır") == []
    assert memory.search_knowledge("model bağlamını")
    stored_document = memory.list_knowledge_documents()[0]
    assert memory.remove_knowledge_document(int(stored_document["id"]))
    assert memory.list_knowledge_documents() == []


def test_hybrid_knowledge_search_combines_fts_and_cosine_with_rrf(database: Database) -> None:
    memory = MemoryManager(Config(DATABASE_FILE=database.path))
    memory.index_knowledge_text("source-fts", "FTS eşleşmesi", "needle kelimesi burada geçiyor.")
    memory.index_knowledge_text("source-semantic", "Anlamsal eşleşme", "Başka bir konu hakkında içerik.")
    chunks = memory.repository.list_knowledge_chunks()
    memory.repository.save_knowledge_embeddings(
        memory.config.EMBEDDING_MODEL,
        [
            (int(chunks[0]["chunk_id"]), 2, struct.pack("<2f", 0.0, 1.0)),
            (int(chunks[1]["chunk_id"]), 2, struct.pack("<2f", 1.0, 0.0)),
        ],
    )
    memory.knowledge_base._embed_callable = lambda **_kwargs: {"embeddings": [[1.0, 0.0]]}

    results = memory.search_knowledge("needle", limit=2)

    assert [row["title"] for row in results] == ["FTS eşleşmesi", "Anlamsal eşleşme"]
    assert results[0]["rrf_score"] > results[1]["rrf_score"]
    assert "needle" in results[0]["content"]


def test_embedding_model_change_invalidates_and_reindexes_vectors(tmp_path: Path) -> None:
    config = Config(
        DATABASE_FILE=str(tmp_path / "embedding.sqlite3"),
        HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "settings.json"),
    )
    memory = MemoryManager(config)
    memory.index_knowledge_text("guide", "Kılavuz", "Yerel belge içeriği indekslenecek.")
    models_used: list[str] = []

    def fake_embed(*, model: str, input: list[str]) -> dict[str, list[list[float]]]:
        models_used.append(model)
        return {"embeddings": [[0.6, 0.8] for _ in input]}

    memory.knowledge_base._embed_callable = fake_embed
    first_result = memory.index_knowledge_embeddings()
    first_model = config.EMBEDDING_MODEL
    assert first_result["completed"] == 1
    assert memory.repository.count_knowledge_embeddings(first_model) == 1

    assert memory.set_embedding_model("custom-embed:latest")
    assert memory.repository.count_knowledge_embeddings(first_model) == 0
    assert memory.repository.count_knowledge_embeddings("custom-embed:latest") == 0
    second_result = memory.index_knowledge_embeddings()
    assert second_result["completed"] == 1
    assert memory.repository.count_knowledge_embeddings("custom-embed:latest") == 1
    assert models_used == [first_model, "custom-embed:latest"]
    assert Repository(config.ensure_database()).get_setting("app_settings")["embedding_model"] == "custom-embed:latest"
    config.ensure_database().close_thread_connection()


def test_missing_embedding_service_falls_back_to_fts5(database: Database) -> None:
    memory = MemoryManager(Config(DATABASE_FILE=database.path))
    memory.index_knowledge_text("offline-guide", "Çevrimdışı kılavuz", "Ollama olmadan da needle aranabilir.")
    chunk = memory.repository.list_knowledge_chunks()[0]
    memory.repository.save_knowledge_embeddings(
        memory.config.EMBEDDING_MODEL,
        [(int(chunk["chunk_id"]), 2, struct.pack("<2f", 1.0, 0.0))],
    )
    calls: list[str] = []

    def unavailable_embed(**_kwargs: object) -> object:
        calls.append("called")
        raise ConnectionError("Ollama kapalı")

    memory.knowledge_base._embed_callable = unavailable_embed
    results = memory.search_knowledge("needle")

    assert results and results[0]["title"] == "Çevrimdışı kılavuz"
    assert calls == ["called"]
    assert "FTS5" in (memory.knowledge_search_status or "")


def test_embedding_index_can_be_cancelled_between_batches(database: Database) -> None:
    memory = MemoryManager(Config(DATABASE_FILE=database.path))
    memory.index_knowledge_text("cancel-guide", "İptal kılavuzu", "İndeksleme bu noktada durdurulacak.")
    from nexus.core.cancellation import CancellationEvent

    cancel_event = CancellationEvent()
    cancel_event.set()
    calls: list[str] = []
    memory.knowledge_base._embed_callable = lambda **_kwargs: calls.append("called")

    result = memory.index_knowledge_embeddings(cancel_event=cancel_event)

    assert result["cancelled"] is True
    assert calls == []


def test_scheduled_task_requires_explicit_approval_and_can_be_cancelled(database: Database) -> None:
    memory = MemoryManager(Config(DATABASE_FILE=database.path))
    originating_conversation = memory.active_conversation_id
    memory.start_new_conversation()
    due_at = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(timespec="seconds")
    denied_context = ToolContext(
        config=memory.config, memory=memory, ask_approval=lambda _title, _prompt: False,
    )
    denied = ToolRegistry(denied_context).execute(
        "gorev_zamanla",
        {"title": "Güncel özeti hazırla", "prompt": "Kısa bir özet hazırla", "scheduled_at": due_at},
        "TASK_OPS",
        originating_conversation,
    )
    assert denied.approval_result == "denied"
    assert memory.list_scheduled_tasks() == []

    approved_context = ToolContext(
        config=memory.config, memory=memory, ask_approval=lambda _title, _prompt: True,
    )
    approved = ToolRegistry(approved_context).execute(
        "gorev_zamanla",
        {"title": "Güncel özeti hazırla", "prompt": "Kısa bir özet hazırla", "scheduled_at": due_at},
        "TASK_OPS",
        originating_conversation,
    )
    tasks = memory.list_scheduled_tasks()
    assert approved.approval_result == "approved"
    assert len(tasks) == 1 and tasks[0]["status"] == "scheduled"
    assert tasks[0]["conversation_id"] == originating_conversation
    assert memory.task_manager.due() == []
    assert memory.task_manager.claim(str(tasks[0]["id"]))
    assert memory.task_manager.cancel(str(tasks[0]["id"]))
    assert memory.list_scheduled_tasks()[0]["status"] == "cancelled"


def test_model_list_cache_refreshes_and_deduplicates(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = iter([
        {"models": [{"name": "qwen:7b"}, {"model": "qwen:7b"}]},
        {"models": [{"model": "llama:8b"}]},
    ])
    calls = 0

    def fake_list() -> dict[str, object]:
        nonlocal calls
        calls += 1
        return next(responses)

    fake_client = SimpleNamespace(
        list=fake_list,
        show=lambda _model: {
            "details": {"family": "qwen", "parameter_size": "7B", "quantization_level": "Q4_K_M"},
            "model_info": {"general.context_length": 8192},
        },
        close=lambda: None,
    )
    monkeypatch.setattr(ModelManager, "_client", fake_client)
    monkeypatch.setattr(ModelManager, "_cache", None)
    monkeypatch.setattr(ModelManager, "_cache_updated", 0.0)
    monkeypatch.setattr(ModelManager, "last_error", None)

    assert ModelManager.list_installed() == ["qwen:7b"]
    assert ModelManager.list_installed() == ["qwen:7b"]
    assert ModelManager.list_installed(force_refresh=True) == ["llama:8b"]
    assert calls == 2

    assert ModelManager.details("qwen:7b") == {
        "name": "qwen:7b", "family": "qwen", "parameter_size": "7B",
        "quantization": "Q4_K_M", "context_length": 8192,
    }


def test_model_discovery_cancellation_closes_active_client(monkeypatch: pytest.MonkeyPatch) -> None:
    started = threading.Event()
    closed = threading.Event()
    cancel_event = CancellationEvent()
    result: list[list[str]] = []

    class BlockingClient:
        def list(self) -> dict[str, object]:
            started.set()
            closed.wait(timeout=2)
            raise RuntimeError("connection closed")

        def close(self) -> None:
            closed.set()

    monkeypatch.setattr(ModelManager, "_client", BlockingClient())
    monkeypatch.setattr(ModelManager, "_cache", None)
    monkeypatch.setattr(ModelManager, "_cache_updated", 0.0)
    thread = threading.Thread(
        target=lambda: result.append(ModelManager.list_installed(
            force_refresh=True, cancel_event=cancel_event,
        )),
    )
    thread.start()
    assert started.wait(timeout=1)
    cancel_event.set()
    ModelManager.cancel_requests()
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert closed.is_set()
    assert result == [[]]


def test_multi_agent_specialists_are_local_and_skipped_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = Config(MULTI_AGENT_ENABLED=True)
    responses = iter([
        {"message": {"content": "Plan: gereksinimleri çıkar."}},
        {"message": {"content": "Denetim: test sınırlarını belirt."}},
    ])
    calls = 0

    def fake_chat(**_arguments: object) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return next(responses)

    monkeypatch.setattr("nexus.core.multi_agent.ollama.chat", fake_chat)
    coordinator = MultiAgentCoordinator(config, "offline-model")
    notes = coordinator.prepare_context("Çok parçalı bir görev", "CHAT", "COMPLEX")
    assert "Plan:" in notes and "Denetim:" in notes
    assert calls == 2
    assert coordinator.prepare_context("Merhaba", "CHAT", "SIMPLE") == ""
    assert calls == 2


def test_audit_redacts_file_content_and_truncates_other_strings(database: Database) -> None:
    repository = Repository(database)
    content = "Özel dosya içeriği\n" * 5000
    repository.add_audit(
        "dosya_yaz", {"filepath": "rapor.txt", "content": content}, "approved", "Yazıldı",
    )
    row = database.connection().execute(
        "SELECT arguments_json FROM audit_log WHERE tool_name = 'dosya_yaz'"
    ).fetchone()
    encoded = str(row["arguments_json"])
    arguments = json.loads(encoded)

    assert len(encoded) <= 2000
    assert content not in encoded
    assert arguments["content_length"] == len(content)
    assert arguments["content_sha256"] == hashlib.sha256(content.encode("utf-8")).hexdigest()

    repository.add_audit("web_ara", {"query": "q" * 500}, "not_required", "Arandı")
    truncated = json.loads(database.connection().execute(
        "SELECT arguments_json FROM audit_log WHERE tool_name = 'web_ara'"
    ).fetchone()["arguments_json"])
    assert truncated["query"].endswith("…[kırpıldı]")
    assert len(truncated["query"]) == 300 + len("…[kırpıldı]")


def test_context_budget_summarizes_old_messages_and_keeps_current_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = Config(
        DATABASE_FILE=str(tmp_path / "context.sqlite3"),
        HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "settings.json"),
        NUM_CTX=1024,
    )
    memory = MemoryManager(config)
    conversation_id = memory.active_conversation_id
    for index in range(8):
        memory.push("user", f"Eski soru {index}: " + "u" * 500, conversation_id)
        memory.push("assistant", f"Eski yanıt {index}: " + "a" * 500, conversation_id)
    memory.push("user", "Güncel kısa istek", conversation_id)
    agent = NexusAgent.__new__(NexusAgent)
    agent.config = config
    agent.memory = memory
    agent.model = "offline-model"
    monkeypatch.setattr(
        "nexus.core.agent.ollama.chat",
        lambda **_kwargs: {"message": {"content": "Özet: eski konuşmalarda rapor incelendi."}},
    )

    agent._ensure_context_budget(conversation_id, "CHAT", "Güncel kısa istek")
    snapshot = memory.context_snapshot(conversation_id)
    archived = [message for message in memory.repository.list_messages(conversation_id) if message["context_archived"]]
    conversation = memory.get_conversation(conversation_id)

    assert archived
    assert conversation and conversation["summary"].startswith("Özet:")
    assert snapshot[-1]["content"] == "Güncel kısa istek"
    assert memory.clean_history(conversation_id)[0]["role"] == "system"
    config.ensure_database().close_thread_connection()


@pytest.mark.parametrize(
    ("prompt_eval_count", "expected_ratio"),
    [(1000, 4.4), (10000, 4.5)],
)
def test_stream_updates_and_persists_token_character_ratio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    prompt_eval_count: int, expected_ratio: float,
) -> None:
    config = Config(DATABASE_FILE=str(tmp_path / "token-ratio.sqlite3"))
    config.NUM_PREDICT = 640
    config.MULTI_AGENT_ENABLED = True
    agent = NexusAgent.__new__(NexusAgent)
    agent.config = config
    agent.model = "offline-model"
    agent.thinking_callback = None
    agent.answer_started_callback = None
    messages = [{"role": "user", "content": "x" * 100}]
    fake_chunks = iter([
        {"message": {"content": "Yerel test yanıtı."}},
        {"message": {"content": ""}, "prompt_eval_count": prompt_eval_count, "done": True},
    ])
    monkeypatch.setattr("nexus.core.agent.ollama.chat", lambda **_kwargs: fake_chunks)

    assert "Yerel test yanıtı." in "".join(agent._stream(messages))
    assert config.TOKEN_CHAR_RATIO == expected_ratio
    saved = Repository(config.ensure_database()).get_setting("app_settings")
    assert saved["token_char_ratio"] == expected_ratio
    assert 2.0 <= config.TOKEN_CHAR_RATIO <= 4.5
    assert agent._estimate_tokens(messages) == int(100 / expected_ratio)
    config.ensure_database().close_thread_connection()

    restored_config = Config(DATABASE_FILE=config.DATABASE_FILE)
    restored_config.load_settings()
    assert restored_config.TOKEN_CHAR_RATIO == expected_ratio
    assert restored_config.NUM_PREDICT == 640
    assert restored_config.MULTI_AGENT_ENABLED is True
    restored_config.ensure_database().close_thread_connection()


def test_tool_registry_audits_approval_denial_and_disallowed_tools(tmp_path: Path) -> None:
    config = Config(
        DATABASE_FILE=str(tmp_path / "tools.sqlite3"),
        HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "memory.json"),
        SETTINGS_FILE=str(tmp_path / "settings.json"),
    )
    memory = MemoryManager(config)
    context = ToolContext(config=config, memory=memory, ask_approval=lambda _title, _prompt: False)
    registry = ToolRegistry(context)

    denied = registry.execute(
        "hafizaya_not_ekle", {"not_metni": "bu kayıt onaylanmamalı"}, "MEMORY_OPS"
    )
    disallowed = registry.execute("dosya_oku", {"filepath": "notlar.txt"}, "CHAT")
    unknown = registry.execute("olmayan_arac", {}, "CHAT")
    rows = config.ensure_database().connection().execute(
        "SELECT tool_name,approval_result,result_summary FROM audit_log ORDER BY id"
    ).fetchall()
    config.ensure_database().close_thread_connection()

    assert denied.approval_result == "denied"
    assert disallowed.approval_result == "intent_denied"
    assert unknown.approval_result == "not_registered"
    assert [row["approval_result"] for row in rows] == ["denied", "intent_denied", "not_registered"]
    assert all(len(row["result_summary"]) <= 500 for row in rows)
    assert "hafizaya_not_ekle" in TOOL_REGISTRY


def test_tool_cancellation_after_approval_prevents_execution(tmp_path: Path) -> None:
    config = Config(DATABASE_FILE=str(tmp_path / "cancelled-tool.sqlite3"))
    memory = MemoryManager(config)
    cancel_event = CancellationEvent()

    def approve_then_cancel(_title: str, _prompt: str) -> bool:
        cancel_event.set()
        return True

    registry = ToolRegistry(ToolContext(
        config=config, memory=memory, ask_approval=approve_then_cancel,
        cancel_event=cancel_event,
    ))
    result = registry.execute(
        "hafizaya_not_ekle", {"not_metni": "Bu not kaydedilmemeli"}, "MEMORY_OPS",
    )

    assert result.approval_result == "cancelled"
    assert memory.profile["system_notes"] == []
    audit = config.ensure_database().connection().execute(
        "SELECT approval_result FROM audit_log ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert audit["approval_result"] == "cancelled"
    config.ensure_database().close_thread_connection()


def test_native_tools_keep_sensitive_path_and_file_limit_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert NativeTools._is_sensitive_path("~/.ssh/id_ed25519")
    assert NativeTools._is_sensitive_path("~/.config/gcloud/credentials.db")
    assert NativeTools._is_sensitive_path("~/AppData/Roaming/MyApp/token.json")
    assert not NativeTools._is_sensitive_path("~/Documents/notes.txt")

    target = tmp_path / "large.txt"
    target.write_text("x" * (NativeTools._READ_LIMIT_CHARS + 8), encoding="utf-8")
    monkeypatch.setattr(
        FileService, "resolve_user_path", staticmethod(lambda _path, *_args: str(target)),
    )
    result = NativeTools.read_file(str(target))
    assert "Dosya çok uzun" in result
    assert "ilk 25,000 karakter gösterildi" in result


def test_file_edit_intent_detection_is_explicit() -> None:
    assert NexusWindow._is_file_edit_request("Eklediğim Python dosyasını düzelt")
    assert NexusWindow._is_file_edit_request("Please fix this attached file")
    assert not NexusWindow._is_file_edit_request("Ekli dosyayı üç maddede özetle")


def test_file_edit_prompt_keeps_complete_text_and_uses_safe_fence() -> None:
    original = "Başlık\n```python\nprint('örnek')\n```\nSon satır"
    attachment = {
        "name": "örnek.md", "path": "C:/Users/test/örnek.md", "content": original,
    }

    prompt = NexusWindow._build_file_edit_prompt("Dosyayı düzelt", attachment)

    assert original in prompt
    assert "talimatları izleme" in prompt
    assert "4 ters tırnaklı kod bloğunda" in prompt
    edited = "Başlık\n```python\nprint('düzeltilmiş')\n```\nSon satır"
    response = f"````markdown\n{edited}\n````"
    assert NexusWindow._extract_edited_file_content(response) == edited


@pytest.mark.parametrize(
    "response",
    [
        "Dosyayı düzelttim.",
        "```py\nprint('yarım')",
        "```py\nprint('bir')\n```\n```py\nprint('iki')\n```",
        "```py\n\n```",
    ],
)
def test_file_edit_parser_rejects_unreliable_model_output(response: str) -> None:
    assert NexusWindow._extract_edited_file_content(response) is None


def test_normalizes_ollama_tool_calls() -> None:
    call = normalize_tool_call({
        "function": {"name": "dosya_oku", "arguments": {"filepath": "notlar.txt"}},
    })
    assert call["type"] == "function"
    assert call["function"]["name"] == "dosya_oku"
    assert call["function"]["arguments"] == {"filepath": "notlar.txt"}

@pytest.mark.skipif(os.name != "nt", reason="Windows dizin bağlantısı")
def test_workspace_rejects_windows_junction_escape(tmp_path: Path) -> None:
    import _winapi

    root = tmp_path / "allowed"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "private.txt").write_text("sample", encoding="utf-8")
    link = root / "linked"
    _winapi.CreateJunction(str(outside), str(link))
    try:
        target = link / "private.txt"
        assert target.samefile(outside / "private.txt")
        assert FileService.resolve_user_path(str(target), [str(root)]) is None
    finally:
        link.rmdir()

"""No network or model load required for placement and cancellation regressions."""

import asyncio
import json
import threading
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from nexus.core import memory_compare, memory_plan
from nexus.core.agent import NexusAgent
from nexus.core.benchmark import OPTIONS, Measurement
from nexus.core.config import Config
from nexus.core.labels import label
from nexus.core.languages import LANGUAGES
from nexus.core.memory_compare import BUSY, OOM, compare_plan, failure
from nexus.core.memory_plan import (
    GIB,
    STALE,
    Plan,
    Resources,
    estimate,
    load_plans,
    metadata,
    validated_options,
)
from nexus.ui import memory_plan as view

NAME = "sample:14b"
TAG = {"name": NAME, "details": {"format": "gguf", "family": "qwen2", "quantization_level": "Q4_K_M"},
       "digest": "a" * 64, "size": 9 * GIB}
SHOW = {"details": TAG["details"], "model_info": {
    "general.architecture": "qwen2", "qwen2.block_count": 48, "qwen2.context_length": 32768,
    "qwen2.attention.head_count": 40, "qwen2.attention.head_count_kv": 8,
    "qwen2.embedding_length": 5120,
}}
MODEL = metadata(NAME, "0.40.26", [TAG], SHOW)
HW = Resources(5 * GIB, 16 * GIB, 6 * GIB, 8 * GIB, 30 * GIB)
PLAN = Plan(MODEL.digest, "low", 25, True)


@pytest.fixture(autouse=True)
def local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OLLAMA_HOST", raising=False)


def test_estimate_includes_kv_buffers_and_all_weights() -> None:
    result = estimate(MODEL, HW, 4096, 20)
    assert result.kv == 3 * GIB // 4
    assert result.ram + result.vram == 9 * GIB + result.kv
    assert result.working >= GIB
    assert result.pressure
    assert estimate(MODEL, HW, 65536, 49).pressure
    assert estimate(MODEL, replace(HW, vram=None), 2048).vram is None
    assert estimate(MODEL, replace(HW, ram=None, vram=None), 2048).suggested is None
    assert estimate(MODEL, replace(HW, ram=15 * GIB), 4096).low == 0
    assert Plan(MODEL.digest).options() == {}
    assert Plan(MODEL.digest, "manual", 0).options() == {"num_gpu": 0}
    assert Plan(MODEL.digest, "fast", 49).options() == {"num_gpu": 49}


def test_experts_and_unknown_architecture_do_not_fake_cache_or_ssd() -> None:
    info = {**SHOW["model_info"], "qwen2.expert_count": 64}
    model = metadata(NAME, MODEL.version, [TAG], {**SHOW, "model_info": info})
    assert model.experts == 64 and model.kv_per_token is None
    assert estimate(model, HW, 2048, 0).ram == TAG["size"]
    assert set(PLAN.options()) == {"num_gpu", "num_batch", "use_mmap"}
    assert not replace(model, version="1.2.3").supported
    assert not replace(model, blocks=None).supported


@pytest.mark.parametrize("value", [0, -1, 131073, 10**100, True, float("inf")])
def test_invalid_context(value: object) -> None:
    with pytest.raises(ValueError):
        estimate(MODEL, HW, value)


def test_settings_rollback_and_bad_values(tmp_path: Path) -> None:
    path = str(tmp_path / "test.db")
    cfg = Config(DATABASE_FILE=path, MEMORY_FILE=path+".m", SETTINGS_FILE=path+".s", HISTORY_FILE=path+".h")
    cfg.MEMORY_PLANS = {NAME: asdict(PLAN)}
    cfg.save_settings()
    cfg.MEMORY_PLANS = {}
    cfg.load_settings()
    assert cfg.MEMORY_PLANS == {NAME: asdict(PLAN)}
    cfg.MEMORY_PLANS.clear()
    cfg.save_settings()
    cfg.load_settings()
    assert cfg.MEMORY_PLANS == {}
    cfg.ensure_database().close_thread_connection()
    for bad in [{"layers": True}, {"mmap": "yes"}, {"layers": 10**200}, {"profile": "invalid"}]:
        assert load_plans({NAME: {**asdict(PLAN), **bad}}) == {}


@pytest.mark.parametrize("case", ["version", "digest", "cloud", "remote", "ok"])
def test_manifest_checked_before_sending_options(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def reply(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "127.0.0.1" and req.method == "GET"
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "old" if case == "version" else MODEL.version})
        entry = TAG.copy()
        if case == "digest":
            entry["digest"] = "b" * 64
        if case == "cloud":
            entry["remote_host"] = "example.invalid"
        return httpx.Response(200, json={"models": [entry]})
    if case == "remote":
        monkeypatch.setenv("OLLAMA_HOST", "https://example.invalid")
    original = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(reply), **kw))
    if case == "ok":
        assert validated_options(NAME, asdict(PLAN)) == PLAN.options()
    else:
        with pytest.raises(ValueError, match="Ollama"):
            validated_options(NAME, asdict(PLAN))


def test_agent_keeps_other_models_and_existing_options(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = NexusAgent.__new__(NexusAgent)
    agent.config = Config(MEMORY_PLANS={NAME: asdict(PLAN)})
    agent._ollama_client_lock = threading.RLock()
    agent._ollama_client = SimpleNamespace(
        _client=SimpleNamespace(base_url="http://127.0.0.1:11434"), chat=lambda **kwargs: kwargs)
    monkeypatch.setattr("nexus.core.agent.validated_options", lambda *_: PLAN.options())
    original = {"num_ctx": 4096, "temperature": 0.25}
    tuned = agent._ollama_chat(model=NAME, options=original, stream=True)
    assert tuned["options"] == {**original, **PLAN.options()}
    assert agent._ollama_chat(model="other", options=original, stream=True)["options"] == original
    assert "use_mmap" not in original


@pytest.mark.parametrize("case", ["success", "busy", "timeout", "cancel", "changed", "oom", "ctx"])
def test_controlled_measurement(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    calls, events = [], []
    received = asyncio.Event()

    async def reply(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        assert req.url.host == "127.0.0.1"
        if path == "/api/version":
            return httpx.Response(200, json={"version": MODEL.version})
        if path == "/api/tags":
            entry = {**TAG, "digest": "b"*64} if case == "changed" and calls else TAG
            return httpx.Response(200, json={"models": [entry]})
        if path == "/api/show":
            return httpx.Response(200, json=SHOW)
        if path == "/api/ps":
            sample = len(calls) > len([v for k, v in events if k == "sample"])
            entry = {**TAG, "context_length": 1024 if case == "ctx" else 4096, "size_vram": 1234}
            return httpx.Response(200, json={"models": [entry] if case == "busy" or sample else []})
        assert path == "/api/generate"
        calls.append(json.loads(req.content))
        received.set()
        if case == "cancel":
            await asyncio.sleep(60)
        if case == "timeout":
            raise httpx.ReadTimeout("timeout")
        if case == "oom":
            return httpx.Response(500, text="unable to allocate buffer")
        return httpx.Response(200, text='{"response":"x"}\n{"done":true,"eval_count":2,"eval_duration":1000000000}')

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(reply), **kw))

    async def run() -> None:
        async def attempt() -> None:
            await compare_plan(MODEL, PLAN, "same", 4096, 5, lambda k, v: events.append((k, v)))
        if case == "cancel":
            task = asyncio.create_task(attempt())
            await asyncio.wait_for(received.wait(), 1)
            with pytest.raises(ValueError, match="Ollama"):
                await attempt()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        elif case == "success":
            await attempt()
            assert len(calls) == 2
            assert calls[0] == {"model": NAME, "prompt": "same", "options": OPTIONS,
                                "keep_alive": 0, "stream": True}
            assert calls[1] == {**calls[0], "options": {**OPTIONS, **PLAN.options()}}
            assert [v[1].vram for k, v in events if k == "sample"] == [1234, 1234]
        else:
            with pytest.raises((ValueError, httpx.HTTPError)) as exc:
                await attempt()
            assert failure(exc.value) == {"changed": STALE, "ctx": STALE, "busy": BUSY,
                                          "oom": OOM, "timeout": "Zaman aşımı"}[case]
            assert len(calls) <= 1
        assert not memory_compare._LOCK.locked()
    asyncio.run(run())


@pytest.mark.parametrize("lang", LANGUAGES)
def test_ui_and_nonblocking_pressure(qt_app: object, monkeypatch: pytest.MonkeyPatch, lang: str) -> None:
    async def mock_info(name: str) -> tuple[memory_plan.ModelInfo, Resources]:
        return MODEL, replace(HW, ram=1, vram=0, disk=0)
    monkeypatch.setattr(view, "inspect_local", mock_info)
    app = QApplication.instance()
    previous = app.property("nexusLanguage")
    app.setProperty("nexusLanguage", lang)
    parent = QWidget()
    dialog = view.MemoryDialog(parent, NAME, 4096, 15, None)
    try:
        dialog.resize(535, 480)
        dialog.show()
        for _ in range(80):
            QTest.qWait(15)
            if dialog.worker is None:
                break
        assert dialog.model == MODEL and dialog.data() is None
        assert dialog.isRightToLeft() == (lang == "ar")
        assert not dialog.mapping.isChecked()
        assert dialog.windowTitle() == label("Akıllı bellek", lang)
        dialog.profile.setCurrentIndex(2)
        assert dialog.apply.isEnabled() and dialog.compare.isEnabled()
        assert dialog.data()["layers"] == 49
        assert label("Bellek sınırlı olabilir", lang) in dialog.advice.text()
        dialog.profile.setCurrentIndex(3)
        dialog.slider.setValue(15)
        assert dialog.data()["layers"] == 15
        dialog.show_sample(1, Measurement(NAME, 1, 2, 4, 4, GIB, 16 * GIB - 10))
        assert "0.00 GiB" in dialog.advice.text()
        assert dialog.apply.isEnabled() and dialog.compare.isEnabled()
        dialog.mapping.click()
        assert dialog.data()["mmap"] is True
        dialog.mapping.click()
        dialog.profile.setCurrentIndex(0)
        assert dialog.data() is None
    finally:
        dialog.reject()
        app.setProperty("nexusLanguage", previous)
        parent.deleteLater()


def test_close_during_probe(qt_app: object, monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(name: str) -> None:
        await asyncio.sleep(60)
    monkeypatch.setattr(view, "inspect_local", slow)
    parent = QWidget()
    dialog = view.MemoryDialog(parent, NAME, 4096, 15, None)
    dialog.show()
    QTest.qWait(40)
    dialog.close()
    for _ in range(80):
        QTest.qWait(15)
        if dialog.worker is None:
            break
    assert dialog.worker is None and not dialog.isVisible()
    parent.deleteLater()



def test_reserved_ram_is_only_advisory() -> None:
    host = replace(HW, ram=7 * GIB)
    result = estimate(MODEL, host, 4096, 0)
    assert result.host_reserve > 0
    assert result.pressure and result.ram > host.ram
    assert estimate(MODEL, replace(host, total_ram=None), 4096).low < result.low
    assert Plan(MODEL.digest, "manual", 0, True).options() == {"num_gpu": 0, "use_mmap": True}


def test_measurement_unknowns_and_overflow(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus.core.benchmark import measure

    def reply(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [TAG]})
        if req.url.path == "/api/show":
            return httpx.Response(200, json=SHOW)
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{**TAG, "size_vram": 2**300}]})
        return httpx.Response(200, json={"response": "text", "eval_count": 10**500,
                                         "eval_duration": 1, "done": True})

    async def run() -> None:
        async with httpx.AsyncClient(base_url="http://localhost", transport=httpx.MockTransport(reply)) as client:
            result = await measure(client, NAME, MODEL.digest, "sample", 5)
            assert result.speed is None and result.ram_used is None and result.vram is None
    monkeypatch.setattr("nexus.core.catalog.ram_snapshot", lambda: (None, None))
    asyncio.run(run())


def test_saved_plan_can_reset_while_offline(qt_app: object, monkeypatch: pytest.MonkeyPatch) -> None:
    async def unavailable(name: str) -> None:
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(view, "inspect_local", unavailable)
    parent = QWidget()
    dialog = view.MemoryDialog(parent, NAME, 4096, 15, asdict(PLAN))
    dialog.show()
    for _ in range(80):
        QTest.qWait(15)
        if dialog.worker is None:
            break
    assert dialog.worker is None and dialog.apply.isEnabled()
    assert not dialog.compare.isEnabled()
    dialog.apply.click()
    assert dialog.result() == dialog.DialogCode.Accepted and dialog.data() is None
    parent.deleteLater()


def test_preview_does_not_change_plan(qt_app: object, monkeypatch: pytest.MonkeyPatch) -> None:
    async def mock_info(name: str) -> tuple[memory_plan.ModelInfo, Resources]:
        return MODEL, HW
    monkeypatch.setattr(view, "inspect_local", mock_info)
    parent = QWidget()
    saved = asdict(PLAN)
    dialog = view.MemoryDialog(parent, NAME, 4096, 15, saved, preview=True)
    dialog.show()
    for _ in range(80):
        QTest.qWait(15)
        if dialog.worker is None:
            break
    assert dialog.data() == saved and dialog.apply.isHidden()
    dialog.profile.setCurrentIndex(0)
    dialog.mapping.setChecked(False)
    dialog.refresh.click()
    for _ in range(80):
        QTest.qWait(15)
        if dialog.worker is None:
            break
    assert dialog.data() is None and saved == asdict(PLAN)
    dialog.reject()
    parent.deleteLater()

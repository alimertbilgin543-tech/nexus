from __future__ import annotations

from pathlib import Path

from nexus.core.config import Config
from nexus.core.diagnostics import collect_system_diagnostics


def test_system_diagnostics_report_ready_missing_and_warning_states(
    tmp_path: Path, monkeypatch,
) -> None:
    monkeypatch.setenv("VOSK_MODEL_PATH", str(tmp_path / "vosk-model"))
    config = Config(LLM_PROVIDER="ollama")
    checks = collect_system_diagnostics(
        config,
        "qwen:latest",
        ollama_models=lambda: ["qwen:latest"],
        microphone_names=lambda: [],
        package_available=lambda package: package in {"pypdf", "vosk"},
        git_path=lambda _name: None,
    )

    by_name = {item.component: item for item in checks}
    assert by_name["Ollama servisi"].status == "Hazır"
    assert by_name["Seçili model"].status == "Hazır"
    assert by_name["API anahtarı kasası"].status == "Eksik"
    assert by_name["PDF okuma"].status == "Hazır"
    assert by_name["Yerel ses tanıma"].status == "Uyarı"
    assert by_name["Git"].status == "Eksik"
    assert by_name["Mikrofon"].status == "Uyarı"
    assert "VOSK_MODEL_PATH" in by_name["Yerel ses tanıma"].hint


def test_openai_diagnostics_check_selected_model_without_ollama_dependency() -> None:
    config = Config(LLM_PROVIDER="openai", OPENAI_BASE_URL="https://llm.example/v1")
    checks = collect_system_diagnostics(
        config,
        "openai:hosted-model",
        ollama_models=lambda: [],
        openai_models=lambda _url, _key: ["hosted-model"],
        microphone_names=lambda: ["USB microphone"],
        package_available=lambda _package: True,
        git_path=lambda _name: "C:/Program Files/Git/bin/git.exe",
    )
    by_name = {item.component: item for item in checks}
    assert by_name["Seçili model"].status == "Hazır"
    assert by_name["Mikrofon"].detail == "1 mikrofon aygıtı algılandı."

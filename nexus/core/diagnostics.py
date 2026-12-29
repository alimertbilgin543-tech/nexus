"""Bounded, on-demand checks for optional services and local capabilities."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from nexus.core.config import Config
from nexus.core.edition import VOICE_UNAVAILABLE, is_text_beta


@dataclass(frozen=True)
class DiagnosticCheck:
    component: str
    status: str
    detail: str
    hint: str


def _model_names(response: object) -> list[str]:
    models = response.get("models", []) if isinstance(response, Mapping) else getattr(response, "models", [])
    names: list[str] = []
    if not isinstance(models, (list, tuple)):
        return names
    for model in models:
        if isinstance(model, Mapping):
            name = str(model.get("model") or model.get("name") or "")
        else:
            name = str(getattr(model, "model", "") or getattr(model, "name", ""))
        if name:
            names.append(name)
    return names


def _ollama_models() -> list[str]:
    import ollama

    return _model_names(ollama.Client(timeout=5).list())


def _openai_models(base_url: str, api_key: str) -> list[str]:
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/models",
        headers={"Accept": "application/json"},
    )
    if api_key:
        request.add_unredirected_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(request, timeout=5) as response:
        payload = json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))
    data = payload.get("data", []) if isinstance(payload, Mapping) else []
    return [str(item["id"]) for item in data if isinstance(item, Mapping) and item.get("id")]


def _microphone_names() -> list[str]:
    import speech_recognition as sr

    return list(sr.Microphone.list_microphone_names())


def _optional_package(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _model_available(selected: str, installed: Sequence[str]) -> bool:
    normalized = selected.strip().casefold()
    if normalized.startswith("openai:"):
        normalized = normalized.removeprefix("openai:")
    return any(name.casefold() == normalized for name in installed)


def collect_system_diagnostics(
    config: Config,
    selected_model: str,
    *,
    ollama_models: Callable[[], list[str]] | None = None,
    openai_models: Callable[[str, str], list[str]] | None = None,
    microphone_names: Callable[[], list[str]] | None = None,
    package_available: Callable[[str], bool] | None = None,
    git_path: Callable[[str], str | None] | None = None,
) -> list[DiagnosticCheck]:
    """Collect diagnostics; network and device probes are bounded and run by the caller."""
    list_ollama = ollama_models or _ollama_models
    list_openai = openai_models or _openai_models
    list_microphones = microphone_names or _microphone_names
    has_package = package_available or _optional_package
    find_git = git_path or shutil.which
    checks: list[DiagnosticCheck] = []

    local_models: list[str] = []
    ollama_error = ""
    try:
        local_models = list_ollama()
        checks.append(DiagnosticCheck(
            "Ollama servisi", "Hazır", "Ollama servisine bağlanıldı.",
            "Yerel modeller listelenebiliyor.",
        ))
    except Exception as exc:
        ollama_error = str(exc).splitlines()[0][:180]
        checks.append(DiagnosticCheck(
            "Ollama servisi", "Eksik", f"Ollama servisine bağlanılamadı: {ollama_error}",
            "Ollama'yı başlatın ve servis adresini kontrol edin.",
        ))

    if config.LLM_PROVIDER == "openai":
        try:
            available_models = list_openai(*config.openai_credentials())
            if _model_available(selected_model, available_models):
                checks.append(DiagnosticCheck(
                    "Seçili model", "Hazır", f"{selected_model} sağlayıcıda erişilebilir.",
                    "Harici model kullanılabilir.",
                ))
            else:
                checks.append(DiagnosticCheck(
                    "Seçili model", "Uyarı", f"{selected_model} /models listesinde bulunamadı.",
                    "Model adını ve sağlayıcıda tanımlı erişimi kontrol edin.",
                ))
        except Exception as exc:
            detail = str(exc).splitlines()[0][:180]
            checks.append(DiagnosticCheck(
                "Seçili model", "Eksik", f"Harici sağlayıcı denetlenemedi: {detail}",
                "Base URL, ağ bağlantısı ve API anahtarını kontrol edin.",
            ))
    elif ollama_error:
        checks.append(DiagnosticCheck(
            "Seçili model", "Eksik", f"{selected_model} denetlenemedi; Ollama bağlantısı yok.",
            "Ollama'yı başlatın; model yüklü değilse ollama pull komutuyla indirin.",
        ))
    elif _model_available(selected_model, local_models):
        checks.append(DiagnosticCheck(
            "Seçili model", "Hazır", f"{selected_model} yerel olarak yüklü.",
            "Model erişilebilir.",
        ))
    else:
        checks.append(DiagnosticCheck(
            "Seçili model", "Eksik", f"{selected_model} Ollama'da yüklü değil.",
            f"Terminalde `ollama pull {selected_model}` çalıştırın veya Ayarlar'dan başka model seçin.",
        ))

    optional = (
        ("keyring", "API anahtarı kasası", "pip install keyring"),
        ("pypdf", "PDF okuma", "pip install pypdf"),
        ("vosk", "Yerel ses tanıma", "pip install SpeechRecognition[vosk]"),
    )
    for package, label, install_hint in optional:
        if package == "vosk" and is_text_beta():
            checks.append(DiagnosticCheck(label, "Eksik", VOICE_UNAVAILABLE, VOICE_UNAVAILABLE))
            continue
        present = has_package(package)
        checks.append(DiagnosticCheck(
            label,
            "Hazır" if present else "Eksik",
            f"{package} kurulu." if present else f"İsteğe bağlı {package} paketi kurulu değil.",
            "Kurulum gerekmiyor." if present else install_hint,
        ))

    configured_model_path = os.environ.get("VOSK_MODEL_PATH", "").strip()
    model_path = (
        Path(os.path.realpath(os.path.expanduser(os.path.expandvars(configured_model_path))))
        if configured_model_path else Path(__file__).resolve().parents[2] / "model"
    )
    if not is_text_beta() and has_package("vosk") and not model_path.is_dir():
        checks[-1] = DiagnosticCheck(
            "Yerel ses tanıma", "Uyarı", f"Vosk kurulu ancak model klasörü bulunamadı: {model_path}",
            "VOSK_MODEL_PATH ortam değişkenini indirilen model klasörüne ayarlayın.",
        )

    git = find_git("git")
    checks.append(DiagnosticCheck(
        "Git", "Hazır" if git else "Eksik",
        f"Git bulundu: {git}" if git else "Git PATH içinde bulunamadı.",
        "Git for Windows kurun ve PATH'e ekleyin." if not git else "Kurulum gerekmiyor.",
    ))
    if is_text_beta():
        checks.append(DiagnosticCheck("Mikrofon", "Eksik", VOICE_UNAVAILABLE, VOICE_UNAVAILABLE))
        return checks
    try:
        devices = list_microphones()
        if devices:
            checks.append(DiagnosticCheck(
                "Mikrofon", "Hazır", f"{len(devices)} mikrofon aygıtı algılandı.",
                "Ses girişi kullanılabilir.",
            ))
        else:
            checks.append(DiagnosticCheck(
                "Mikrofon", "Uyarı", "Kullanılabilir mikrofon aygıtı bulunamadı.",
                "Mikrofonu bağlayın ve işletim sistemi izinlerini kontrol edin.",
            ))
    except Exception as exc:
        detail = str(exc).splitlines()[0][:180]
        checks.append(DiagnosticCheck(
            "Mikrofon", "Uyarı", f"Mikrofon denetlenemedi: {detail}",
            "SpeechRecognition/PyAudio kurulumunu ve mikrofon izinlerini kontrol edin.",
        ))
    return checks

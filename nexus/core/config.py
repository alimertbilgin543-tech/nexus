"""Application settings and lazy initialization of persistent storage."""

from __future__ import annotations

import hashlib
import os
import re
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nexus.core.edition import is_text_beta
from nexus.core.languages import LANGUAGES
from nexus.storage.db import Database
from nexus.storage.migration import migrate_legacy_json, migrate_undo_log
from nexus.storage.repositories import Repository


def user_data_directory() -> str:
    """Return a stable, per-user data directory on Windows, macOS, and Linux."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        name = "NexusTextBeta2" if is_text_beta() else "NexusBeta2"
        return os.path.join(base, name) if base else os.path.join(os.path.expanduser("~"), "AppData", "Local", name)
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "nexus-beta2")


@dataclass
class Config:
    """Runtime settings, with SQLite as the sole current persistence layer."""

    PRIMARY_MODEL: str = "qwen2.5:7b"
    FALLBACK_MODEL: str = "qwen2.5:7b"
    TEMPERATURE: float = 0.7
    THEME: str = "codex_dark"
    AUTO_WEB_SEARCH: bool = False
    NUM_CTX: int = 8192
    MEMORY_PLANS: dict[str, dict[str, str | int | bool]] = field(default_factory=dict)
    NUM_PREDICT: int = 2048
    MULTI_AGENT_ENABLED: bool = False
    TOKEN_CHAR_RATIO: float = 3.0
    EMBEDDING_MODEL: str = "nomic-embed-text"
    ROUTER_MODEL: str = ""
    CODE_MODEL: str = ""
    VISION_MODEL: str = ""
    SYSTEM_PROMPT: str = ""
    CLOSE_TO_TRAY: bool = False
    LLM_PROVIDER: str = "ollama"
    OPENAI_BASE_URL: str = "http://localhost:1234/v1"
    OPENAI_MODEL: str = ""
    OPENAI_API_KEY: str = field(default="", repr=False)
    MCP_SERVERS_FILE: str = field(default_factory=lambda: os.path.join(user_data_directory(), "mcp_servers.json"))
    GLOBAL_HOTKEY_ENABLED: bool = False
    GLOBAL_HOTKEY: str = "Ctrl+Shift+Space"

    VOICE_TR: str = "tr-TR-AhmetNeural"
    SPEECH_BACKEND: str = "auto"
    VOICE_RESPONSE_ENABLED: bool = False
    AUDIO_CACHE_DIR: str = field(default_factory=lambda: os.path.join(user_data_directory(), "audio_cache"))
    SAMPLE_RATE: int = 24000
    AUDIO_QUEUE_MAX: int = 12

    DATABASE_FILE: str = field(default_factory=lambda: os.path.join(user_data_directory(), "nexus.sqlite3"))
    UNDO_DIR: str = field(default_factory=lambda: os.path.join(user_data_directory(), "undo"))
    ALLOWED_ROOTS: list[str] = field(default_factory=list)
    MEMORY_FILE: str = field(default_factory=lambda: os.path.join(user_data_directory(), "nexus_memory.json"))
    HISTORY_FILE: str = field(default_factory=lambda: os.path.join(user_data_directory(), "nexus_history.json"))
    SETTINGS_FILE: str = field(default_factory=lambda: os.path.join(user_data_directory(), "nexus_settings.json"))
    MAX_HISTORY_MESSAGES: int = 30  # Geriye dönük ayar uyumluluğu; bağlam NUM_CTX ile yönetilir.

    POWERSHELL_TIMEOUT: int = 25
    LANGUAGE: str = "tr"
    MODEL_START_TIMEOUT: int = 120
    HANDS_FREE_PAUSE: float = 2.0
    GREETING_WORDS: frozenset[str] = field(default_factory=lambda: frozenset({
        "merhaba", "selam", "sa", "as", "nasılsın", "iyi misin", "günaydın", "iyi akşamlar", "hey",
    }))
    VALID_INTENTS: frozenset[str] = field(default_factory=lambda: frozenset({
        "CHAT", "CODE", "SYSTEM_COMMAND", "WEB_SEARCH", "FILE_OPS", "MEMORY_OPS",
        "WEATHER", "TASK_OPS", "GIT_OPS", "MCP_OPS",
    }))

    _database: Database | None = field(default=None, init=False, repr=False)
    _database_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)
    _settings_lock: threading.RLock = field(default_factory=threading.RLock, init=False, repr=False)

    @property
    def OPENAI_MODELS(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(
            item.strip() for item in self.OPENAI_MODEL.split(",") if item.strip()
        ))

    def ensure_database(self) -> Database:
        with self._database_lock:
            if self._database is None:
                self._database = Database(self.DATABASE_FILE)
                migrate_legacy_json(
                    self._database, self.HISTORY_FILE, self.MEMORY_FILE, self.SETTINGS_FILE
                )
                migrate_undo_log(self._database)
            return self._database

    def load_settings(self) -> None:
        """Load settings from SQLite after importing any first-run JSON files."""
        try:
            values = Repository(self.ensure_database()).get_setting("app_settings", {})
            if not isinstance(values, dict):
                return
            from nexus.core.memory_plan import load_plans

            self.MEMORY_PLANS = load_plans(values.get("memory_plans"))
            language = values.get("language")
            if isinstance(language, str) and language in LANGUAGES:
                self.LANGUAGE = language
            try:
                self.MODEL_START_TIMEOUT = min(600, max(5, int(values.get("model_start_timeout", 120))))
            except (ValueError, TypeError, OverflowError):
                self.MODEL_START_TIMEOUT = 120
            try:
                self.HANDS_FREE_PAUSE = min(5.0, max(1.0, float(values.get("hands_free_pause", 2))))
            except (ValueError, TypeError, OverflowError):
                self.HANDS_FREE_PAUSE = 2.0
            model = values.get("primary_model")
            if isinstance(model, str) and model.strip():
                self.PRIMARY_MODEL = model.strip()
            try:
                self.TEMPERATURE = min(2.0, max(0.0, float(values.get("temperature", self.TEMPERATURE))))
            except (TypeError, ValueError) as exc:
                print(f"[AYARLAR] Sıcaklık değeri okunamadı: {exc}", file=sys.stderr)
            theme = values.get("theme")
            if isinstance(theme, str) and theme in {"codex_dark", "claude_light", "graphite"}:
                self.THEME = "codex_dark" if theme == "graphite" else theme
            auto_web = values.get("auto_web_search")
            if isinstance(auto_web, bool):
                self.AUTO_WEB_SEARCH = auto_web and not is_text_beta()
            voice = values.get("voice")
            if isinstance(voice, str) and voice.strip():
                self.VOICE_TR = voice.strip()
            backend = values.get("speech_backend")
            if isinstance(backend, str) and backend in {"auto", "vosk", "google"}:
                self.SPEECH_BACKEND = backend
            voice_response = values.get("voice_response_enabled")
            if isinstance(voice_response, bool):
                self.VOICE_RESPONSE_ENABLED = voice_response and not is_text_beta()
            try:
                self.NUM_CTX = min(131072, max(1024, int(values.get("num_ctx", self.NUM_CTX))))
            except (TypeError, ValueError) as exc:
                print(f"[AYARLAR] num_ctx değeri okunamadı: {exc}", file=sys.stderr)
            try:
                self.NUM_PREDICT = min(
                    32768, max(128, int(values.get("num_predict", self.NUM_PREDICT)))
                )
            except (TypeError, ValueError) as exc:
                print(f"[AYARLAR] Yanıt uzunluğu ayarı okunamadı: {exc}", file=sys.stderr)
            multi_agent = values.get("multi_agent_enabled")
            if isinstance(multi_agent, bool):
                self.MULTI_AGENT_ENABLED = multi_agent
            embedding_model = values.get("embedding_model")
            if isinstance(embedding_model, str):
                try:
                    self.EMBEDDING_MODEL = self.validate_embedding_model(embedding_model)
                except ValueError as exc:
                    print(f"[AYARLAR] Embedding modeli okunamadı: {exc}", file=sys.stderr)
            for key, attribute in (
                ("router_model", "ROUTER_MODEL"),
                ("code_model", "CODE_MODEL"),
                ("vision_model", "VISION_MODEL"),
            ):
                selected = values.get(key)
                if isinstance(selected, str):
                    setattr(self, attribute, selected.strip()[:200])
            system_prompt = values.get("system_prompt")
            if isinstance(system_prompt, str):
                self.SYSTEM_PROMPT = system_prompt[:8000]
            close_to_tray = values.get("close_to_tray")
            if isinstance(close_to_tray, bool):
                self.CLOSE_TO_TRAY = close_to_tray
            global_hotkey_enabled = values.get("global_hotkey_enabled")
            if isinstance(global_hotkey_enabled, bool):
                self.GLOBAL_HOTKEY_ENABLED = global_hotkey_enabled
            global_hotkey = values.get("global_hotkey")
            if isinstance(global_hotkey, str) and len(global_hotkey) <= 80:
                self.GLOBAL_HOTKEY = global_hotkey.strip() or self.GLOBAL_HOTKEY
            provider = values.get("llm_provider")
            if isinstance(provider, str) and provider in {"ollama", "openai"}:
                self.LLM_PROVIDER = provider
            base_url = values.get("openai_base_url")
            if isinstance(base_url, str) and len(base_url) <= 1000:
                self.OPENAI_BASE_URL = base_url.strip().rstrip("/")
            external_model = values.get("openai_model")
            if isinstance(external_model, str) and len(external_model) <= 200:
                self.OPENAI_MODEL = external_model.strip()
            self._load_endpoint_key()
            roots = values.get("allowed_roots")
            if isinstance(roots, list):
                self.ALLOWED_ROOTS = self._normalize_allowed_roots(roots)
            try:
                self.TOKEN_CHAR_RATIO = min(
                    4.5, max(2.0, float(values.get("token_char_ratio", self.TOKEN_CHAR_RATIO)))
                )
            except (TypeError, ValueError) as exc:
                print(f"[AYARLAR] Token karakter oranı okunamadı: {exc}", file=sys.stderr)
        except Exception as exc:
            print(f"[AYARLAR] Ayarlar yüklenemedi: {exc}", file=sys.stderr)

    def save_settings(self) -> None:
        with self._settings_lock:
            values: dict[str, Any] = {
                "primary_model": self.PRIMARY_MODEL,
                "language": self.LANGUAGE,
                "model_start_timeout": self.MODEL_START_TIMEOUT,
                "hands_free_pause": self.HANDS_FREE_PAUSE,
                "temperature": self.TEMPERATURE,
                "theme": self.THEME,
                "auto_web_search": self.AUTO_WEB_SEARCH,
                "voice": self.VOICE_TR,
                "speech_backend": self.SPEECH_BACKEND,
                "voice_response_enabled": self.VOICE_RESPONSE_ENABLED,
                "num_ctx": self.NUM_CTX,
                "memory_plans": self.MEMORY_PLANS,
                "num_predict": self.NUM_PREDICT,
                "multi_agent_enabled": self.MULTI_AGENT_ENABLED,
                "token_char_ratio": self.TOKEN_CHAR_RATIO,
                "embedding_model": self.EMBEDDING_MODEL,
                "router_model": self.ROUTER_MODEL,
                "code_model": self.CODE_MODEL,
                "vision_model": self.VISION_MODEL,
                "system_prompt": self.SYSTEM_PROMPT,
                "close_to_tray": self.CLOSE_TO_TRAY,
                "global_hotkey_enabled": self.GLOBAL_HOTKEY_ENABLED,
                "global_hotkey": self.GLOBAL_HOTKEY,
                "llm_provider": self.LLM_PROVIDER,
                "openai_base_url": self.OPENAI_BASE_URL,
                "openai_model": self.OPENAI_MODEL,
                "allowed_roots": list(self.ALLOWED_ROOTS),
            }
            try:
                Repository(self.ensure_database()).set_setting("app_settings", values)
            except Exception as exc:
                print(f"[AYARLAR] Ayarlar kaydedilemedi: {exc}", file=sys.stderr)

    def _key_account(self) -> str:
        # Adresi belli olmayan eski genel anahtar başka bir sunucuya gönderilmemeli.
        endpoint = self.OPENAI_BASE_URL.strip().rstrip("/")
        return "openai:" + hashlib.sha256(endpoint.encode("utf-8")).hexdigest()

    def _load_endpoint_key(self) -> None:
        self.OPENAI_API_KEY = ""
        try:
            import keyring

            self.OPENAI_API_KEY = keyring.get_password("NexusDesktop", self._key_account()) or ""
        except Exception:
            # Bazı kasa hataları hesap ve arka uç ayrıntılarını içerir.
            return

    def select_openai_endpoint(self, url: str) -> None:
        with self._settings_lock:
            endpoint = url.strip().rstrip("/")
            if self.OPENAI_BASE_URL.rstrip("/") != endpoint:
                self.OPENAI_API_KEY = ""
                self.OPENAI_BASE_URL = endpoint
                self._load_endpoint_key()

    def openai_credentials(self) -> tuple[str, str]:
        with self._settings_lock:
            return self.OPENAI_BASE_URL, self.OPENAI_API_KEY

    def set_openai_api_key(self, value: str) -> bool:
        """Anahtarı yalnızca seçili sağlayıcının kasasına veya oturuma kaydet."""
        with self._settings_lock:
            key = str(value).strip()
            self.OPENAI_API_KEY = key
            try:
                import keyring

                if key:
                    keyring.set_password("NexusDesktop", self._key_account(), key)
                else:
                    keyring.delete_password("NexusDesktop", self._key_account())
                return True
            except Exception:
                return False

    @staticmethod
    def _normalize_allowed_roots(values: list[object]) -> list[str]:
        roots: list[str] = []
        seen: set[str] = set()
        for value in values:
            if not isinstance(value, str) or not value.strip():
                continue
            try:
                resolved = str(Path(os.path.expandvars(os.path.expanduser(value))).resolve(strict=False))
            except (OSError, RuntimeError, ValueError):
                continue
            key = os.path.normcase(os.path.normpath(resolved))
            if key not in seen:
                roots.append(resolved)
                seen.add(key)
        return roots

    def set_allowed_roots(self, roots: list[str]) -> None:
        """Normalize and persist the folders the user explicitly allowed."""
        with self._settings_lock:
            self.ALLOWED_ROOTS = self._normalize_allowed_roots(list(roots))
            self.save_settings()

    @staticmethod
    def validate_embedding_model(value: str) -> str:
        model = str(value).strip()
        if len(model) > 200 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]*", model):
            raise ValueError("Model adı 1–200 karakter olmalı ve güvenli ad karakterleri içermeli.")
        return model

    def update_token_char_ratio(self, prompt_eval_count: int, prompt_char_count: int) -> float:
        """Smoothly adapt the estimate from Ollama prompt token measurements."""
        if prompt_eval_count <= 0 or prompt_char_count <= 0:
            return self.TOKEN_CHAR_RATIO
        observed = prompt_eval_count / prompt_char_count
        with self._settings_lock:
            self.TOKEN_CHAR_RATIO = min(
                4.5, max(2.0, self.TOKEN_CHAR_RATIO * 0.8 + observed * 0.2)
            )
            self.save_settings()
            return self.TOKEN_CHAR_RATIO

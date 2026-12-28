from __future__ import annotations

import re
import sys
import threading
import time
from collections.abc import Mapping
from typing import Any

import ollama


class ModelManager:
    """
    Ollama'da yüklü modelleri önbellekte tutar ve ad çözümlemesi yapar.
    Thread-safe: tek bir kilit ile korunur.
    """

    _cache: list[str] | None = None
    _sizes: dict[str, str] = {}
    _cache_updated = 0.0
    _cache_ttl_seconds = 20.0
    _error_retry_seconds = 3.0
    _lock = threading.Lock()
    _client_lock = threading.RLock()
    _client: Any = None
    last_error: str | None = None

    @classmethod
    def _get_client(cls) -> Any:
        with cls._client_lock:
            if cls._client is None:
                cls._client = ollama.Client(timeout=30)
            return cls._client

    @classmethod
    def cancel_requests(cls) -> None:
        """Close active model discovery requests; the next request gets a fresh client."""
        with cls._client_lock:
            client, cls._client = cls._client, None
        if client is not None:
            try:
                client.close()
            except Exception as exc:
                print(f"[MODEL] Model listesi bağlantısı kapatılamadı: {exc}", file=sys.stderr)

    # ── genel erişim ─────────────────────────────────────────────────────────

    @classmethod
    def compact_model(cls, model: str) -> bool:
        """Ollama'nın boyut bilgisini, yoksa açık parametre etiketini kullan."""
        key = model.casefold()
        if key.startswith("openai:"):
            return False
        # list_installed tamamlanmış sözlüğü tek seferde değiştirir.
        size = cls._sizes.get(key) or cls._sizes.get(key + ":latest")
        label = (size or key.rsplit("/", 1)[-1]).lower()
        match = re.search(r"(?<![\da-z.])(\d+(?:\.\d+)?)\s*([bm])(?=$|[-_: ])", label)
        if not match:
            return False
        billions = float(match[1]) / (1000 if match[2] == "m" else 1)
        # 14B olarak dağıtılan modeller metadata'da 14,8B görünebilir.
        return 0 < billions < 15

    @classmethod
    def list_installed(
        cls, force_refresh: bool = False, cancel_event: threading.Event | None = None,
    ) -> list[str]:
        with cls._lock:
            now = time.monotonic()
            cache_ttl = cls._error_retry_seconds if cls.last_error else cls._cache_ttl_seconds
            if (
                not force_refresh and cls._cache is not None
                and now - cls._cache_updated < cache_ttl
            ):
                return list(cls._cache)
            if cancel_event is not None and cancel_event.is_set():
                return []
            try:
                data   = cls._get_client().list()
                if cancel_event is not None and cancel_event.is_set():
                    return []
                models = data.get("models", []) if isinstance(data, Mapping) else getattr(data, "models", [])
                names: list[str] = []
                sizes: dict[str, str] = {}
                for item in models:
                    if isinstance(item, Mapping):
                        name = str(item.get("model") or item.get("name") or "")
                    else:
                        name = str(getattr(item, "model", "") or getattr(item, "name", ""))
                    if name:
                        names.append(name)
                        details = item.get("details") if isinstance(item, Mapping) else getattr(item, "details", None)
                        size = details.get("parameter_size") if isinstance(details, Mapping) else getattr(details, "parameter_size", None)
                        if size:
                            sizes[name.casefold()] = str(size)
                cls._sizes = sizes
                cls._cache = sorted(set(names), key=str.casefold)
                cls.last_error = None
                cls._cache_updated = time.monotonic()
                return list(cls._cache)
            except Exception as exc:
                if cancel_event is not None and cancel_event.is_set():
                    return []
                print(f"[UYARI] Ollama model listesi alınamadı: {exc}", file=sys.stderr)
                cls._cache = []
                cls.last_error = str(exc)
                cls._cache_updated = time.monotonic()
                return []

    @classmethod
    def invalidate_cache(cls) -> None:
        with cls._lock:
            cls._cache = None
            cls._sizes = {}
            cls._cache_updated = 0.0
            cls.last_error = None

    @classmethod
    def details(
        cls, model: str, cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Return locally available metadata without affecting model resolution."""
        selected = str(model).strip()
        if not selected:
            return {}
        if cancel_event is not None and cancel_event.is_set():
            return {}
        try:
            result = cls._get_client().show(selected)
            if cancel_event is not None and cancel_event.is_set():
                return {}
        except Exception as exc:
            if cancel_event is not None and cancel_event.is_set():
                return {}
            cls.last_error = str(exc)
            return {}
        details = result if isinstance(result, Mapping) else {
            "details": getattr(result, "details", {}),
            "model_info": getattr(result, "model_info", {}),
        }
        cls.last_error = None
        model_info = details.get("model_info", {}) if isinstance(details, Mapping) else {}
        details_map = details.get("details", {}) if isinstance(details, Mapping) else {}
        return {
            "name": selected,
            "family": str(details_map.get("family", "")) if isinstance(details_map, Mapping) else "",
            "parameter_size": str(details_map.get("parameter_size", "")) if isinstance(details_map, Mapping) else "",
            "quantization": str(details_map.get("quantization_level", "")) if isinstance(details_map, Mapping) else "",
            "context_length": next(
                (int(value) for key, value in model_info.items() if str(key).endswith(".context_length")
                 and isinstance(value, (int, float))),
                0,
            ) if isinstance(model_info, Mapping) else 0,
        }

    @classmethod
    def resolve(cls, preferred: str, fallback: str) -> str:
        """
        'preferred' yoksa 'fallback'i, o da yoksa ilk yüklü modeli döndürür.
        """
        installed = cls.list_installed()
        if not installed:
            return preferred                          # servis kapalı; ilk istekte hata görünür

        lookup = {n.lower(): n for n in installed}

        def _find(name: str) -> str | None:
            if name.lower() in lookup:
                return lookup[name.lower()]
            prefix = name.lower() + ":"
            return next((n for n in installed if n.lower().startswith(prefix)), None)

        return _find(preferred) or _find(fallback) or installed[0]

"""Ollama and OpenAI-compatible chat providers using a shared call shape."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping
from typing import Any


class LLMProvider(ABC):
    @abstractmethod
    def chat(self, **arguments: Any) -> Any:
        raise NotImplementedError


class OllamaProvider(LLMProvider):
    """Ollama adapter sharing the same chat interface as remote providers."""

    def __init__(self, chat_callable: Callable[..., Any] | None = None) -> None:
        self._chat_callable = chat_callable

    def chat(self, **arguments: Any) -> Any:
        if self._chat_callable is not None:
            return self._chat_callable(**arguments)
        import ollama

        return ollama.chat(**arguments)


class OpenAICompatibleProvider(LLMProvider):
    """Small OpenAI chat-completions client; no HTTP dependency is required."""

    def __init__(
        self, base_url: str, api_key: str = "", timeout: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = max(1.0, min(float(timeout), 600.0))
        self._response_lock = threading.RLock()
        self._active_response: Any = None

    def chat(self, **arguments: Any) -> Any:
        request_body = self._request_body(arguments)
        if request_body.get("stream"):
            return self._stream(request_body)
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(request_body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        self._authorize(request)
        try:
            response = urllib.request.urlopen(request, timeout=self.timeout)
            self._set_active_response(response)
            try:
                payload = json.loads(response.read(16 * 1024 * 1024).decode("utf-8"))
            finally:
                self._clear_active_response(response)
                self._close_response(response)
        except urllib.error.HTTPError as exc:
            exc.close()
            hint = {401: "API anahtarını kontrol edin.", 403: "Erişim reddedildi.",
                    404: "Modeli ve adresi kontrol edin.", 429: "İstek sınırı aşıldı."}
            raise RuntimeError(
                f"Sağlayıcı HTTP {exc.code}: {hint.get(exc.code, 'İstek başarısız oldu.')}"
            ) from exc
        except (OSError, urllib.error.URLError, UnicodeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"OpenAI uyumlu sağlayıcıya bağlanılamadı: {exc}") from exc
        return self._normalize_response(payload)

    def _authorize(self, request: urllib.request.Request) -> None:
        if self.api_key:
            request.add_unredirected_header("Authorization", f"Bearer {self.api_key}")

    def _set_active_response(self, response: Any) -> None:
        with self._response_lock:
            self._active_response = response

    def _clear_active_response(self, response: Any) -> None:
        with self._response_lock:
            if self._active_response is response:
                self._active_response = None

    def cancel(self) -> None:
        with self._response_lock:
            response = self._active_response
        if response is not None:
            try:
                self._close_response(response)
            except OSError:
                self._clear_active_response(response)

    @staticmethod
    def _close_response(response: Any) -> None:
        close = getattr(response, "close", None)
        if callable(close):
            close()

    @staticmethod
    def _request_body(arguments: Mapping[str, Any]) -> dict[str, Any]:
        options = arguments.get("options", {})
        options = options if isinstance(options, Mapping) else {}
        body: dict[str, Any] = {
            "model": str(arguments.get("model", "")).removeprefix("openai:"),
            "messages": OpenAICompatibleProvider._messages(arguments.get("messages", [])),
            "stream": bool(arguments.get("stream", False)),
        }
        if "temperature" in options:
            body["temperature"] = options["temperature"]
        if "num_predict" in options:
            body["max_tokens"] = options["num_predict"]
        if arguments.get("tools"):
            body["tools"] = arguments["tools"]
        if body["stream"]:
            body["stream_options"] = {"include_usage": True}
        return body

    @staticmethod
    def _messages(raw_messages: object) -> list[dict[str, Any]]:
        if not isinstance(raw_messages, (list, tuple)):
            return []
        result: list[dict[str, Any]] = []
        calls_by_name: dict[str, list[str]] = {}
        for raw in raw_messages:
            if not isinstance(raw, Mapping):
                continue
            role = str(raw.get("role", "user"))
            if role == "tool":
                name = str(raw.get("tool_name", "tool"))
                matching_calls = calls_by_name.get(name, [])
                queued_id = matching_calls.pop(0) if matching_calls else name
                call_id = str(raw.get("tool_call_id") or queued_id)
                result.append({
                    "role": "tool", "tool_call_id": call_id,
                    "content": str(raw.get("content", "")),
                })
                continue
            message = {"role": role, "content": str(raw.get("content", ""))}
            calls = raw.get("tool_calls")
            if isinstance(calls, list):
                formatted: list[dict[str, Any]] = []
                for index, call in enumerate(calls):
                    if not isinstance(call, Mapping):
                        continue
                    function = call.get("function", {})
                    if not isinstance(function, Mapping):
                        continue
                    name = str(function.get("name", ""))
                    call_id = str(call.get("id") or f"call_{len(result)}_{index}")
                    arguments = function.get("arguments", {})
                    formatted.append({
                        "id": call_id, "type": "function",
                        "function": {
                            "name": name,
                            "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments),
                        },
                    })
                    calls_by_name.setdefault(name, []).append(call_id)
                if formatted:
                    message["tool_calls"] = formatted
            result.append(message)
        return result

    @staticmethod
    def _normalize_response(payload: object) -> dict[str, Any]:
        if not isinstance(payload, Mapping):
            raise RuntimeError("Sağlayıcı geçersiz bir yanıt döndürdü.")
        choices = payload.get("choices", [])
        choice = choices[0] if isinstance(choices, list) and choices else {}
        message = choice.get("message", {}) if isinstance(choice, Mapping) else {}
        normalized_message: dict[str, Any] = {
            "role": "assistant",
            "content": str(message.get("content") or "") if isinstance(message, Mapping) else "",
        }
        if isinstance(message, Mapping) and isinstance(message.get("tool_calls"), list):
            normalized_message["tool_calls"] = message["tool_calls"]
        usage = payload.get("usage", {})
        usage = usage if isinstance(usage, Mapping) else {}
        result: dict[str, Any] = {"message": normalized_message}
        if usage.get("prompt_tokens") is not None:
            result["prompt_eval_count"] = usage["prompt_tokens"]
        if usage.get("completion_tokens") is not None:
            result["eval_count"] = usage["completion_tokens"]
        return result

    @staticmethod
    def _events(response: Any) -> Iterator[Mapping[str, Any]]:
        pending = bytearray()
        fields: list[str] = []
        size = 0

        def lines() -> Iterator[str]:
            for chunk in response:
                pending.extend(chunk)
                if len(pending) > 8_388_608:
                    raise RuntimeError("Sağlayıcı akış satırı çok uzun.")
                while (end := pending.find(b"\n")) >= 0:
                    yield bytes(pending[:end]).decode("utf-8-sig").rstrip("\r")
                    del pending[:end + 1]
            if pending:
                yield pending.decode("utf-8-sig").rstrip("\r")
            yield ""

        for line in lines():
            if not line:
                if fields:
                    raise RuntimeError("Sağlayıcı eksik veya bozuk JSON gönderdi.")
                continue
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                if fields:
                    raise RuntimeError("Sağlayıcı eksik JSON gönderdi.")
                return
            if not data:
                continue
            fields.append(data)
            size += len(data)
            if size > 8_388_608:
                raise RuntimeError("Sağlayıcı akış paketi çok uzun.")
            try:
                event = json.loads("\n".join(fields))
            except json.JSONDecodeError:
                continue
            fields.clear()
            size = 0
            if isinstance(event, Mapping):
                if event.get("error"):
                    raise RuntimeError("Sağlayıcı akış sırasında hata bildirdi.")
                yield event

    def _stream(self, body: dict[str, Any]) -> Iterator[dict[str, Any]]:
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
            method="POST",
        )
        self._authorize(request)
        try:
            response = urllib.request.urlopen(request, timeout=self.timeout)
            self._set_active_response(response)
            try:
                for event in self._events(response):
                    usage = event.get("usage", {})
                    usage = usage if isinstance(usage, Mapping) else {}
                    choices = event.get("choices", [])
                    if not choices and not usage:
                        continue
                    choice = choices[0] if isinstance(choices, list) and choices else {}
                    delta = choice.get("delta", {}) if isinstance(choice, Mapping) else {}
                    delta = delta if isinstance(delta, Mapping) else {}
                    message: dict[str, Any] = {
                        "content": str(delta.get("content") or ""),
                        "thinking": str(delta.get("reasoning_content") or delta.get("reasoning") or delta.get("thinking") or ""),
                    }
                    chunk: dict[str, Any] = {"message": message}
                    if usage.get("prompt_tokens") is not None:
                        chunk["prompt_eval_count"] = usage["prompt_tokens"]
                    if usage.get("completion_tokens") is not None:
                        chunk["eval_count"] = usage["completion_tokens"]
                    yield chunk
            finally:
                self._clear_active_response(response)
                self._close_response(response)
        except urllib.error.HTTPError as exc:
            exc.close()
            hint = {401: "API anahtarını kontrol edin.", 403: "Erişim reddedildi.",
                    404: "Modeli ve adresi kontrol edin.", 429: "İstek sınırı aşıldı."}
            raise RuntimeError(
                f"Sağlayıcı HTTP {exc.code}: {hint.get(exc.code, 'İstek başarısız oldu.')}"
            ) from exc
        except (OSError, urllib.error.URLError, UnicodeError) as exc:
            raise RuntimeError(f"OpenAI uyumlu akış kesildi: {exc}") from exc

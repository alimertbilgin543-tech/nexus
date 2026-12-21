"""Repeatable local-only Ollama measurements. Never use provider credentials or proxies."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

LOCAL_URL = "http://127.0.0.1:11434"
OPTIONS = {"num_ctx": 4096, "num_predict": 128, "temperature": 0, "seed": 42}
DEFAULT_PROMPT = "Explain how a binary search works in five short sentences. Include one example."


@dataclass(frozen=True)
class Measurement:
    model: str
    first: float
    elapsed: float
    speed: float | None
    tokens: int | None
    vram: int | None


def local_model(info: dict) -> bool:
    name = info.get("name") or info.get("model") or ""
    return (
        not (info.get("remote_host") or info.get("remote_model"))
        and not name.lower().endswith((":cloud", "-cloud"))
        and info.get("details", {}).get("format") == "gguf"
        and "completion" in info.get("capabilities", ["completion"])
    )


async def installed(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.get("/api/tags", timeout=5)
    response.raise_for_status()
    return {
        item["name"]: item["digest"]
        for item in response.json()["models"]
        if item.get("name") and item.get("digest") and local_model(item)
    }


async def measure(
    client: httpx.AsyncClient, model: str, digest: str, prompt: str, timeout: int,
) -> Measurement:
    if not digest or (await installed(client)).get(model) != digest:
        raise ValueError("model")
    check = await client.post("/api/show", json={"model": model}, timeout=10)
    check.raise_for_status()
    info = check.json()
    if not local_model(info) or not info.get("model_info", {}).get("general.architecture"):
        raise ValueError("model")
    payload = {"model": model, "prompt": prompt, "options": OPTIONS, "stream": True}
    first = None
    final = None
    started = time.perf_counter()

    async def generate() -> None:
        nonlocal first, final
        async with client.stream("POST", "/api/generate", json=payload, timeout=timeout) as stream:
            stream.raise_for_status()
            async for line in stream.aiter_lines():
                if not line.strip():
                    continue
                chunk = json.loads(line)
                if chunk.get("error"):
                    raise ValueError("generation")
                if first is None and (chunk.get("response") or chunk.get("thinking")):
                    first = time.perf_counter() - started
                if chunk.get("done"):
                    final = chunk
                    break

    await asyncio.wait_for(generate(), timeout)
    elapsed = time.perf_counter() - started
    if first is None or final is None:
        raise ValueError("stream")
    count = final.get("eval_count")
    duration = final.get("eval_duration")
    tokens = count if type(count) is int and count > 0 else None
    speed = tokens * 1e9 / duration if tokens and type(duration) is int and duration > 0 else None
    # /api/ps reports model allocation, not peak usage or process RSS.
    vram = None
    try:
        status = await client.get("/api/ps", timeout=3)
        status.raise_for_status()
        for item in status.json()["models"]:
            if item.get("digest") == digest and item.get("name") == model:
                value = item.get("size_vram")
                if type(value) is int and value >= 0:
                    vram = value
                break
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
        vram = None
    return Measurement(model, first, elapsed, speed, tokens, vram)


async def compare(
    selections: dict[str, str], prompt: str, timeout: int,
    notify: Callable[[str, object], None],
) -> None:
    async with httpx.AsyncClient(base_url=LOCAL_URL, trust_env=False, follow_redirects=False) as client:
        if not selections:
            notify("models", await installed(client))
            return
        for model, digest in selections.items():
            notify("start", model)
            try:
                result = await measure(client, model, digest, prompt, timeout)
            except (asyncio.TimeoutError, httpx.TimeoutException):
                notify("timeout", model)
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
                notify("error", model)
            else:
                notify("result", result)

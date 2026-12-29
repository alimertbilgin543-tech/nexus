"""Controlled placement A/B runs, sharing Nexus's local benchmark protocol."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable

import httpx

from nexus.core.benchmark import LOCAL_URL, measure
from nexus.core.catalog import local_endpoint
from nexus.core.memory_plan import STALE, ModelInfo, Plan, inspect_model, number

BUSY = "Ollama meşgul. Modeller boşaltılınca tekrar deneyin."
OOM = "Bellek ayrılamadı. Bağlamı veya GPU katmanlarını azaltmayı deneyin."
_LOCK = threading.Lock()


def failure(exc: Exception) -> str:
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return "Zaman aşımı"
    if isinstance(exc, httpx.HTTPStatusError):
        if exc.response.status_code in (429, 503):
            return BUSY
        text = exc.response.text[:1024].lower()
    elif isinstance(exc, httpx.HTTPError):
        return "Ollama bağlantısı kurulamadı"
    else:
        text = str(exc).lower()
    if isinstance(exc, MemoryError) or any(k in text for k in (
        "out of memory", "cannot allocate", "requires more system memory",
        "failed to allocate", "not enough memory", "insufficient memory", "unable to allocate",
    )):
        return OOM
    if "no space left" in text or "disk full" in text:
        return "Yetersiz disk alanı"
    return str(exc) if str(exc) in (STALE, BUSY) else "Model hatası"


async def _idle(client: httpx.AsyncClient, wait: bool) -> None:
    for _ in range(25 if wait else 1):
        response = await client.get("/api/ps")
        response.raise_for_status()
        if response.json()["models"] == []:
            return
        if wait:
            await asyncio.sleep(0.2)
    raise ValueError(BUSY)


async def compare_plan(
    model: ModelInfo, plan: Plan, prompt: str, ctx: int, timeout: int,
    notify: Callable[[str, object], None],
) -> None:
    if (not local_endpoint() or not model.supported or model.digest != plan.digest
            or not plan.options() or plan.layers > model.max_layers or not prompt.strip()
            or not number(ctx, 131072) or ctx < 1024 or not number(timeout, 600)):
        raise ValueError(STALE)
    if not _LOCK.acquire(blocking=False):
        raise ValueError(BUSY)
    try:
        async with httpx.AsyncClient(base_url=LOCAL_URL, trust_env=False, timeout=5) as client:
            for index, settings in enumerate(({}, plan.options())):
                notify("start", index)
                await _idle(client, bool(index))
                current = await inspect_model(client, model.name)
                if (current.digest, current.version, current.quant) != (
                    plan.digest, model.version, model.quant,
                ):
                    raise ValueError(STALE)
                result = await asyncio.wait_for(measure(
                    client, model.name, model.digest, prompt, timeout,
                    placement=settings, context=ctx,
                ), timeout)
                if result.ctx is not None and result.ctx != ctx:
                    raise ValueError(STALE)
                notify("sample", (index, result))
    finally:
        _LOCK.release()

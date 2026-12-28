"""Local Ollama placement. Estimates are advisory and never gate generation."""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

import httpx

from nexus.core.benchmark import LOCAL_URL, local_model
from nexus.core.catalog import free_space, local_endpoint, ram_snapshot

MIB = 1 << 20
GIB = 1 << 30
# Checked against Ollama api/types.go, server/sched.go and llm/llama_server.go.
# Use automatic placement on other versions until their runner is verified.
VERIFIED = {"0.40.26"}
STALE = "Model veya Ollama değişti. Bellek ayarlarını yenileyin."
PlanData = dict[str, str | int | bool]


def number(value: object, limit: int = 1 << 60) -> int | None:
    return value if type(value) is int and 0 < value <= limit else None


@dataclass(frozen=True)
class Plan:
    digest: str
    profile: str = "auto"
    layers: int = -1
    mmap: bool = False

    def __post_init__(self) -> None:
        if (not isinstance(self.digest, str) or not re.fullmatch("[0-9a-f]{64}", self.digest)
                or self.profile not in ("auto", "low", "fast", "manual")
                or type(self.layers) is not int or not -1 <= self.layers <= 4097
                or (self.layers == -1) != (self.profile == "auto")
                or type(self.mmap) is not bool):
            raise ValueError(STALE)

    def options(self) -> dict[str, int | bool]:
        result: dict[str, int | bool] = {}
        if self.layers >= 0:
            result["num_gpu"] = self.layers
        if self.profile == "low":
            result["num_batch"] = 128
        if self.mmap:
            # Allows file-backed loading; the runner still selects the actual mode.
            result["use_mmap"] = True
        return result


def load_plans(value: object) -> dict[str, PlanData]:
    plans = {}
    if isinstance(value, dict):
        for name, data in value.items():
            if isinstance(name, str) and 0 < len(name) <= 200 and isinstance(data, dict):
                try:
                    plan = Plan(**data)
                except (TypeError, ValueError):
                    continue
                if plan.options():
                    plans[name] = asdict(plan)
    return plans


@dataclass(frozen=True)
class Resources:
    ram: int | None
    total_ram: int | None
    vram: int | None
    total_vram: int | None
    disk: int | None


def resources() -> Resources:
    """Windows physical RAM and one NVIDIA device. Never sum unlike GPU heaps."""
    ram, total = ram_snapshot()
    free = capacity = None
    if os.name == "nt":
        try:
            exe = Path(os.environ["SystemRoot"]) / "System32" / "nvidia-smi.exe"
            output = subprocess.run(
                [str(exe), "--query-gpu=memory.free,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True, timeout=3, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
            ).stdout
            available, size = map(int, output.strip().split(b","))
            if 0 <= available <= size and size > 0:
                free, capacity = available * MIB, size * MIB
        except (ValueError, KeyError, OSError, subprocess.SubprocessError):
            free = capacity = None
    return Resources(ram, total, free, capacity, free_space())


@dataclass(frozen=True)
class ModelInfo:
    name: str
    digest: str
    version: str
    quant: str
    arch: str
    size: int | None
    blocks: int | None
    experts: int | None
    context: int | None
    kv_per_token: int | None
    variants: tuple[str, ...]

    @property
    def supported(self) -> bool:
        return self.version in VERIFIED and self.blocks is not None

    @property
    def max_layers(self) -> int:
        # The output layer is counted separately by llama.cpp.
        return self.blocks + 1 if self.blocks else 0


def metadata(name: str, version: str, tags: list[dict], show: dict) -> ModelInfo:
    item = next((row for row in tags if row.get("name") == name and local_model(row)), None)
    if not item or not local_model(show):
        raise ValueError(STALE)
    digest = Plan(item["digest"]).digest
    info = show["model_info"]
    arch = info.get("general.architecture")
    if not isinstance(arch, str) or not arch:
        raise ValueError(STALE)

    def field(key: str) -> int | None:
        return number(info.get(f"{arch}.{key}"), 1 << 26)

    blocks = number(field("block_count"), 4096)
    heads = field("attention.head_count")
    kv_heads = field("attention.head_count_kv")
    width = field("embedding_length")
    experts = field("expert_count")
    kv = None
    # Only ordinary attention. Do not extrapolate to MLA, hybrids or unknown MoE layouts.
    if (arch in {"qwen2", "qwen3", "llama"} and not experts and blocks and heads and kv_heads
            and width and width % heads == 0 and kv_heads <= heads):
        key = field("attention.key_length") or width // heads
        value = field("attention.value_length") or width // heads
        kv = number(2 * blocks * kv_heads * (key + value), 1 << 32)
    details = item["details"]
    variants = tuple(
        f"{row['name']} · {row['details'].get('quantization_level') or '—'}"
        for row in tags if local_model(row) and row.get("name")
        and row["name"].split(":")[0] == name.split(":")[0]
        and row["details"].get("parameter_size") == details.get("parameter_size")
        and row["details"].get("family") == details.get("family")
    )
    return ModelInfo(name, digest, version, details.get("quantization_level") or "—",
                     arch, number(item.get("size")), blocks, experts, field("context_length"), kv, variants)


async def inspect_model(client: httpx.AsyncClient, name: str) -> ModelInfo:
    version = await client.get("/api/version")
    version.raise_for_status()
    tags = await client.get("/api/tags")
    tags.raise_for_status()
    entries = tags.json()["models"]
    if not any(row.get("name") == name and local_model(row) for row in entries):
        raise ValueError(STALE)
    show = await client.post("/api/show", json={"model": name})
    show.raise_for_status()
    return metadata(name, version.json()["version"], entries, show.json())


async def inspect_local(name: str) -> tuple[ModelInfo, Resources]:
    if not local_endpoint():
        raise ValueError(STALE)
    async with httpx.AsyncClient(base_url=LOCAL_URL, trust_env=False, timeout=5) as client:
        info = await asyncio.wait_for(inspect_model(client, name), 12)
    return info, await asyncio.to_thread(resources)


@dataclass(frozen=True)
class Estimate:
    kv: int | None
    working: int
    host_reserve: int
    low: int
    suggested: int | None
    ram: int | None
    vram: int | None
    pressure: bool


def estimate(model: ModelInfo, hw: Resources, ctx: int, layers: int = -1) -> Estimate:
    if not number(ctx, 131072) or type(layers) is not int or not -1 <= layers <= model.max_layers:
        raise ValueError(STALE)
    kv = model.kv_per_token * ctx if model.kv_per_token else None
    # Rough reserve for activations, temporary buffers and runtime. No claim of peak use.
    working = max(GIB, (model.size or 0) // 10)
    # Leave some physical RAM available to Windows and foreground applications,
    # even when mapped file pages are technically reclaimable.
    host_reserve = min(2 * GIB, (hw.total_ram or 0) // 12)
    low, suggested = 0, None
    ram = vram = None
    pressure = bool(model.context and ctx > model.context)
    if model.size and model.max_layers:
        total = model.size + (kv or 0)
        count = model.max_layers
        if hw.ram is not None:
            need = max(0, total - max(0, hw.ram - working - host_reserve))
            low = min(count, (need * count + total - 1) // total)
        if hw.vram is not None:
            suggested = min(count, max(0, hw.vram - working) * count // total)
            low = min(low, suggested)
        proposed = suggested if layers < 0 else layers
        if proposed is not None:
            vram = total * proposed // count
            ram = total - vram
            pressure |= (hw.ram is not None and ram + working + host_reserve > hw.ram
                         or hw.vram is not None and vram > 0 and vram + working > hw.vram)
    return Estimate(kv, working, host_reserve, low, suggested, ram, vram, pressure)


def validated_options(model: str, data: PlanData) -> dict[str, int | bool]:
    """Validate the exact local manifest, not merely its mutable tag."""
    plan = Plan(**data)
    if not local_endpoint():
        raise ValueError(STALE)
    with httpx.Client(base_url=LOCAL_URL, trust_env=False, timeout=2) as client:
        version = client.get("/api/version")
        version.raise_for_status()
        tags = client.get("/api/tags")
        tags.raise_for_status()
        if version.json()["version"] in VERIFIED:
            for item in tags.json()["models"]:
                if (item.get("name") == model and local_model(item)
                        and item.get("digest") == plan.digest):
                    return plan.options()
    raise ValueError(STALE)

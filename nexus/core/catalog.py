"""Local Ollama inventory and opt-in pulls from the official library."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from nexus.core.benchmark import LOCAL_URL

DOWNLOAD_URL = "https://ollama.com/download/windows"


@dataclass(frozen=True)
class Model:
    tag: str
    mb: int
    description: str

    @property
    def url(self) -> str:
        return "https://ollama.com/library/" + self.tag

    @property
    def size(self) -> str:
        return f"{self.mb} MB" if self.mb < 1000 else f"{self.mb / 1000:g} GB"


# Rounded download sizes from the corresponding ollama.com/library model pages.
CATALOG = (
    Model("qwen2.5:0.5b", 398, "Çok dilli sohbet ve metin"),
    Model("qwen2.5:1.5b", 986, "Çok dilli sohbet ve metin"),
    Model("qwen2.5:3b", 1900, "Çok dilli sohbet ve metin"),
    Model("qwen2.5:7b", 4700, "Çok dilli sohbet ve metin"),
    Model("qwen2.5:14b", 9000, "Çok dilli sohbet ve metin"),
    Model("qwen2.5-coder:1.5b", 986, "Kod üretimi ve hata düzeltme"),
    Model("qwen2.5-coder:3b", 1900, "Kod üretimi ve hata düzeltme"),
    Model("qwen2.5-coder:7b", 4700, "Kod üretimi ve hata düzeltme"),
    Model("qwen2.5-coder:14b", 9000, "Kod üretimi ve hata düzeltme"),
    Model("gemma3:1b", 806, "Çok dilli sohbet ve metin"),
    Model("gemma3:4b", 3400, "Görsel ve metin analizi"),
    Model("gemma3:12b", 8200, "Görsel ve metin analizi"),
)
LIBRARY = {model.tag: model for model in CATALOG}


def local_endpoint() -> bool:
    # Never let choosing a local model silently send a prompt to a remote daemon.
    host = os.getenv("OLLAMA_HOST", "").strip().lower().rstrip("/")
    return host in ("", "127.0.0.1", "localhost", "127.0.0.1:11434", "localhost:11434",
                    LOCAL_URL, "http://localhost:11434", "http://localhost", "http://127.0.0.1")


def ram_snapshot() -> tuple[int | None, int | None]:
    if os.name != "nt":
        return None, None

    class Memory(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                    ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                    ("remaining", ctypes.c_uint64 * 5)]

    info = Memory()
    info.length = ctypes.sizeof(info)
    try:
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
            return info.available, info.total
    except (AttributeError, OSError):
        return None, None
    return None, None


def available_ram() -> int | None:
    return ram_snapshot()[0]


def free_space() -> int | None:
    path = Path(os.getenv("OLLAMA_MODELS") or Path.home() / ".ollama" / "models").expanduser()
    if not path.is_absolute():
        return None
    try:
        return next((shutil.disk_usage(p).free for p in (path, *path.parents) if p.is_dir()), None)
    except OSError:
        return None


def ram_hint(size: int, available: int | None) -> str:
    if not available or size <= 0:
        return "Bilinmiyor"
    # Capacity screening only. Runtime context, GPU offload and OS usage vary.
    return "Muhtemelen yeterli" if available >= size * 1.5 + 1024**3 else "Bellek sınırlı olabilir"


@dataclass(frozen=True)
class Inventory:
    found: bool
    online: bool
    models: dict[str, int]
    ram: int | None
    disk: int | None


def detected() -> bool:
    folder = os.getenv("LOCALAPPDATA")
    return bool(shutil.which("ollama") or (
        folder and (Path(folder) / "Programs" / "Ollama" / "ollama.exe").is_file()
    ))


async def inspect_local(client: httpx.AsyncClient) -> Inventory:
    ram, disk = available_ram(), free_space()
    try:
        response = await client.get("/api/tags", timeout=4)
        response.raise_for_status()
        entries = response.json()["models"]
        if not isinstance(entries, list):
            raise ValueError("models")
        models = {}
        for item in entries:
            name = item.get("name") or item.get("model")
            if (not isinstance(name, str) or not name or item.get("remote_host")
                    or item.get("remote_model") or name.lower().endswith((":cloud", "-cloud"))):
                continue
            size = item.get("size")
            models[name] = size if type(size) is int and size > 0 else 0
        return Inventory(True, True, models, ram, disk)
    except (httpx.HTTPError, TypeError, KeyError, AttributeError, ValueError):
        return Inventory(detected(), False, {}, ram, disk)


class PullFailure(Exception):
    """Only a translated category, never raw server text or a personal path."""


def reason(message: str, status: int = 0) -> str:
    text = message.lower()
    if status == 507 or any(x in text for x in ("disk full", "no space", "enospc", "not enough space")):
        return "Yetersiz disk alanı"
    if status == 429 or any(x in text for x in ("quota", "rate limit", "too many requests")):
        return "Kota aşıldı. Daha sonra tekrar deneyin."
    if any(x in text for x in ("timeout", "connection", "network", "dial tcp")):
        return "Bağlantıyı kontrol edip yeniden deneyin."
    return "Model indirilemedi"


async def pull(client: httpx.AsyncClient, tag: str, progress: Callable[[int, int], None]) -> None:
    if tag not in LIBRARY:
        raise PullFailure("Model bulunamadı")
    space = free_space()
    if space is not None and space < LIBRARY[tag].mb * 1_000_000:
        raise PullFailure("Yetersiz disk alanı")
    last = 0.0
    async with client.stream("POST", "/api/pull", json={"model": tag, "stream": True},
                             timeout=httpx.Timeout(90, connect=5)) as response:
        if response.status_code != 200:
            raise PullFailure(reason((await response.aread())[:2048].decode(errors="ignore"),
                                     response.status_code))
        async for line in response.aiter_lines():
            if not line.strip():
                continue
            item = json.loads(line)
            if item.get("error"):
                raise PullFailure(reason(str(item["error"])))
            if item.get("status") == "success":
                return
            done, total = item.get("completed", 0), item.get("total", 0)
            now = time.monotonic()
            if type(done) is int and type(total) is int and 0 <= done <= total and (
                now - last > 0.12 or done == total
            ):
                progress(done, total)
                last = now
    raise PullFailure("Bağlantıyı kontrol edip yeniden deneyin.")

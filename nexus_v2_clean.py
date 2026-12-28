"""Nexus Desktop modular launcher and backwards-compatible single-file entry point."""

from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
from pathlib import Path


def _bundle_digest(package_dir: Path) -> str:
    digest = hashlib.sha256()
    sources = sorted(package_dir.rglob("*.py")) if package_dir.is_dir() else []
    for source in sources:
        digest.update(source.relative_to(package_dir.parent).as_posix().encode("utf-8"))
        digest.update(source.read_bytes())
    if not sources:
        executable = Path(sys.executable)
        try:
            stat = executable.stat()
            digest.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode("ascii"))
            with executable.open("rb") as stream:
                stream.seek(max(0, stat.st_size - 1024 * 1024))
                digest.update(stream.read(1024 * 1024))
        except OSError:
            digest.update(Path(__file__).read_bytes())
    return digest.hexdigest()


def _prepare_bundle() -> Path:
    """Use open source directly and clean stale Nexus caches without cache clutter."""
    package_dir = Path(__file__).resolve().parent / "nexus"
    source_available = package_dir.is_dir()
    digest = _bundle_digest(package_dir)[:20]
    from nexus.core.edition import is_text_beta

    cache_name = "nexus-desktop-text-beta" if is_text_beta() else "nexus-desktop"
    cache_root = Path(tempfile.gettempdir()) / cache_name
    current = cache_root / digest
    cache_root.mkdir(parents=True, exist_ok=True)
    if not source_available:
        current.mkdir(parents=True, exist_ok=True)
    for child in cache_root.iterdir():
        if (child == current and not source_available) or not child.is_dir():
            continue
        try:
            shutil.rmtree(child)
        except OSError as exc:
            print(f"[BAKIM] Eski Nexus önbelleği temizlenemedi: {exc}", file=sys.stderr)
    return current


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--nexus-python-worker":
        from nexus.tools.python_runner import run_python_script

        return run_python_script(sys.argv[2])
    _prepare_bundle()
    from nexus.main import main as run_application

    return run_application()


if __name__ == "__main__":
    raise SystemExit(main())

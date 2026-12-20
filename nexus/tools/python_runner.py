"""Subprocess entry point for approved Python snippets."""

from __future__ import annotations

import contextlib
import sys
import traceback
from pathlib import Path
from typing import TextIO


class _BoundedTextWriter:
    def __init__(self, stream: TextIO, limit: int = 80_000) -> None:
        self._stream = stream
        self._limit = limit
        self._written = 0
        self._truncated = False

    @property
    def encoding(self) -> str:
        return "utf-8"

    @property
    def errors(self) -> str:
        return "replace"

    @property
    def buffer(self) -> _BoundedTextWriter:
        return self

    def write(self, value: str | bytes) -> int:
        text = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)
        original_length = len(text)
        remaining = max(0, self._limit - self._written)
        if remaining:
            written = text[:remaining]
            self._stream.write(written)
            self._written += len(written)
        if len(text) > remaining and not self._truncated:
            self._stream.write("\n[Çıktı sınırı nedeniyle devamı kesildi.]\n")
            self._truncated = True
        return original_length

    def flush(self) -> None:
        self._stream.flush()

    def isatty(self) -> bool:
        return False


def run_python_script(script_path: str | Path) -> int:
    script = Path(script_path).resolve(strict=True)
    stdout_path = script.parent / ".nexus_stdout.txt"
    stderr_path = script.parent / ".nexus_stderr.txt"
    sys.argv = [str(script)]
    sys.path.insert(0, str(script.parent))
    try:
        source = script.read_text(encoding="utf-8")
        compiled = compile(source, str(script), "exec")
        with stdout_path.open("w", encoding="utf-8", errors="replace") as stdout_file:
            with stderr_path.open("w", encoding="utf-8", errors="replace") as stderr_file:
                with contextlib.redirect_stdout(_BoundedTextWriter(stdout_file)):
                    with contextlib.redirect_stderr(_BoundedTextWriter(stderr_file)):
                        exec(compiled, {"__name__": "__main__", "__file__": str(script)})
        return 0
    except SystemExit as exc:
        if isinstance(exc.code, int):
            return max(0, min(255, exc.code))
        with stderr_path.open("a", encoding="utf-8", errors="replace") as stream:
            stream.write(str(exc.code or "Python işlemi sonlandırıldı.") + "\n")
        return 1
    except BaseException:
        with stderr_path.open("a", encoding="utf-8", errors="replace") as stream:
            traceback.print_exc(file=stream)
        return 1


def main() -> int:
    if len(sys.argv) != 2:
        return 2
    try:
        return run_python_script(sys.argv[1])
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

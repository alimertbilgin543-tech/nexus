from __future__ import annotations

import shutil
import sys
import textwrap
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus.core.cancellation import CancellationEvent
from nexus.tools import python as python_tool_module
from nexus.tools.python import PREVIEW_ROOT, PythonExecutionTool, run_python_code
from nexus.tools.registry import ToolContext, ToolRegistry


def _png_writer_script() -> str:
    return textwrap.dedent(
        """
        import struct, zlib
        from pathlib import Path
        def chunk(kind, data):
            return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
        png = b'\\x89PNG\\r\\n\\x1a\\n'
        png += chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0))
        png += chunk(b'IDAT', zlib.compress(b'\\x00\\xff\\x00\\x00\\xff'))
        png += chunk(b'IEND', b'')
        Path('chart.png').write_bytes(png)
        print('grafik hazır')
        """
    )


def test_python_execution_returns_output_and_copies_generated_image() -> None:
    result = run_python_code(_png_writer_script(), timeout_seconds=5)

    assert result["exit_code"] == 0
    assert result["timed_out"] is False
    assert "grafik hazır" in result["stdout"]
    image_paths = result["preview_images"]
    assert len(image_paths) == 1
    image_path = Path(image_paths[0]).resolve(strict=True)
    image_path.relative_to(PREVIEW_ROOT.resolve(strict=True))
    assert image_path.suffix == ".png"
    assert image_path.stat().st_size > 0
    shutil.rmtree(image_path.parent)


def test_python_execution_enforces_timeout_and_cancellation() -> None:
    started = time.monotonic()
    timed_out = run_python_code("import time; time.sleep(5)", timeout_seconds=0.2)
    assert timed_out["timed_out"] is True
    assert time.monotonic() - started < 5

    cancelled_event = CancellationEvent()
    cancelled_event.set()
    cancelled = run_python_code("print('should not run')", cancel_event=cancelled_event)
    assert cancelled["cancelled"] is True
    assert cancelled["stdout"] == ""


def test_python_execution_requires_approval_and_rejection_skips_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class MemoryAudit:
        def __init__(self) -> None:
            self.records: list[tuple[str, str, str]] = []

        def log_tool_audit(
            self, tool_name: str, _arguments: dict[str, object], approval: str, result: str,
        ) -> None:
            self.records.append((tool_name, approval, result))

    def should_not_run(*_args: object, **_kwargs: object) -> dict[str, object]:
        pytest.fail("Onay reddedildikten sonra Python süreci başlatılmamalı.")

    monkeypatch.setattr(python_tool_module, "run_python_code", should_not_run)
    memory = MemoryAudit()
    context = ToolContext(SimpleNamespace(ALLOWED_ROOTS=[]), memory, lambda *_args: False)
    result = ToolRegistry(context).execute(
        "python_calistir", {"code": "print('güvenli değil')"}, "CODE",
    )

    assert result.approval_result == "denied"
    assert memory.records[-1][1] == "denied"
    title, prompt = PythonExecutionTool().approval_text(
        context, {"code": "print('tam kod')"}, "print('tam kod')",
    )
    assert title == "Python kodu çalıştırma onayı"
    assert "print('tam kod')" in prompt
    assert "işletim sistemi düzeyinde bir sandbox değildir" in prompt


def test_python_runner_is_current_executable_in_source_mode() -> None:
    command = python_tool_module._worker_command(Path("snippet.py"))
    assert command[0] == sys.executable
    assert "--nexus-python-worker" not in command
    assert Path(command[2]).name == "python_runner.py"

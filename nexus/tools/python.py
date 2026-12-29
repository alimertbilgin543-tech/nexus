"""Explicitly approved Python execution in a disposable working directory."""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from nexus.core.cancellation import CancellationEvent
from nexus.core.labels import label
from nexus.tools.registry import Tool, ToolContext, register_tool

MAX_CODE_CHARS = 20_000
MAX_OUTPUT_CHARS = 8_000
MAX_PREVIEW_IMAGES = 4
MAX_PREVIEW_IMAGE_BYTES = 4 * 1024 * 1024
PREVIEW_MARKER = "NEXUS_PYTHON_RESULT:"
PREVIEW_ROOT = Path(tempfile.gettempdir()) / "NexusDesktop" / "python-results"


def _minimal_environment(work_directory: Path) -> dict[str, str]:
    environment: dict[str, str] = {}
    for name in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC"):
        value = os.environ.get(name)
        if value:
            environment[name] = value
    environment.update({
        "TEMP": str(work_directory),
        "TMP": str(work_directory),
        "TMPDIR": str(work_directory),
        "MPLCONFIGDIR": str(work_directory / "matplotlib-cache"),
        "MPLBACKEND": "Agg",
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    return environment


def _worker_command(script_path: Path) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--nexus-python-worker", str(script_path)]
    runner_path = Path(__file__).with_name("python_runner.py").resolve()
    return [sys.executable, "-I", str(runner_path), str(script_path)]


def _terminate_process_tree(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=3, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            process.kill()


def _read_output(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:MAX_OUTPUT_CHARS]
    except OSError:
        return ""


def _cleanup_old_previews() -> None:
    if not PREVIEW_ROOT.is_dir():
        return
    cutoff = time.time() - 7 * 24 * 60 * 60
    try:
        root = PREVIEW_ROOT.resolve(strict=True)
        children = tuple(root.iterdir())
    except OSError:
        return
    for child in children:
        if child.is_symlink() or not child.is_dir() or len(child.name) != 32:
            continue
        if any(character not in "0123456789abcdef" for character in child.name.casefold()):
            continue
        try:
            resolved = child.resolve(strict=True)
            resolved.relative_to(root)
            if resolved.stat().st_mtime < cutoff:
                shutil.rmtree(resolved)
        except (OSError, ValueError):
            continue


def _copy_image_previews(work_directory: Path) -> list[str]:
    candidates: list[Path] = []
    total_bytes = 0
    for scanned, path in enumerate(work_directory.rglob("*")):
        if scanned >= 2_000:
            break
        if len(candidates) >= MAX_PREVIEW_IMAGES:
            break
        if path.suffix.casefold() not in {".png", ".jpg", ".jpeg"} or path.is_symlink():
            continue
        try:
            resolved = path.resolve(strict=True)
            resolved.relative_to(work_directory.resolve())
            size = resolved.stat().st_size
        except (OSError, ValueError):
            continue
        if size <= 0 or size > MAX_PREVIEW_IMAGE_BYTES or total_bytes + size > MAX_PREVIEW_IMAGE_BYTES * 2:
            continue
        candidates.append(resolved)
        total_bytes += size
    if not candidates:
        return []

    target_directory = PREVIEW_ROOT / uuid4().hex
    target_directory.mkdir(parents=True, exist_ok=False)
    try:
        if os.name != "nt":
            target_directory.chmod(0o700)
    except OSError:
        pass
    copied: list[str] = []
    for index, source in enumerate(candidates, start=1):
        destination = target_directory / f"grafik-{index}{source.suffix.casefold()}"
        shutil.copyfile(source, destination)
        copied.append(str(destination))
    return copied


def run_python_code(
    code: str,
    timeout_seconds: float = 15.0,
    cancel_event: CancellationEvent | None = None,
) -> dict[str, Any]:
    """Run code in a short-lived process and return bounded output and image previews."""
    clean_code = str(code)
    if not clean_code.strip():
        raise ValueError("Çalıştırılacak Python kodu boş olamaz.")
    if len(clean_code) > MAX_CODE_CHARS:
        raise ValueError(f"Python kodu {MAX_CODE_CHARS} karakteri aşamaz.")
    timeout = min(15.0, max(0.1, float(timeout_seconds)))
    if cancel_event is not None and cancel_event.is_set():
        return {
            "exit_code": None, "timed_out": False, "cancelled": True,
            "stdout": "", "stderr": "", "preview_images": [],
        }
    _cleanup_old_previews()

    with tempfile.TemporaryDirectory(prefix="nexus-python-") as directory_name:
        work_directory = Path(directory_name).resolve()
        script_path = work_directory / "calistir.py"
        script_path.write_text(clean_code, encoding="utf-8")
        if cancel_event is not None and cancel_event.is_set():
            return {
                "exit_code": None, "timed_out": False, "cancelled": True,
                "stdout": "", "stderr": "", "preview_images": [],
            }
        stdout_path = work_directory / ".nexus_stdout.txt"
        stderr_path = work_directory / ".nexus_stderr.txt"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if os.name == "nt":
            flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        process = subprocess.Popen(
            _worker_command(script_path),
            cwd=work_directory,
            env=_minimal_environment(work_directory),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            start_new_session=os.name != "nt",
        )
        deadline = time.monotonic() + timeout
        timed_out = False
        cancelled = False
        while process.poll() is None:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                _terminate_process_tree(process)
                break
            if time.monotonic() >= deadline:
                timed_out = True
                _terminate_process_tree(process)
                break
            time.sleep(0.05)
        try:
            exit_code = process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            exit_code = process.wait(timeout=2)
        stdout = _read_output(stdout_path)
        stderr = _read_output(stderr_path)
        images = _copy_image_previews(work_directory) if not timed_out and not cancelled else []
        return {
            "exit_code": exit_code,
            "timed_out": timed_out,
            "cancelled": cancelled,
            "stdout": stdout,
            "stderr": stderr,
            "preview_images": images,
        }


@register_tool
class PythonExecutionTool(Tool):
    name = "python_calistir"
    description = (
        "Kullanıcının açıkça çalıştırılmasını istediği Python kodunu, kullanıcı onayıyla, "
        "15 saniyelik sınır ve geçici çalışma klasöründe çalıştırır."
    )
    parameters = {
        "type": "object",
        "properties": {"code": {"type": "string", "description": "Çalıştırılacak tam Python kodu"}},
        "required": ["code"],
        "additionalProperties": False,
    }
    intents = frozenset({"CODE"})
    requires_approval = True

    def prepare(self, context: ToolContext, arguments: dict[str, object]) -> object:
        del context
        code = str(arguments.get("code", ""))
        if not code.strip():
            raise ValueError("Python kodu boş olamaz.")
        if len(code) > MAX_CODE_CHARS:
            raise ValueError(f"Python kodu {MAX_CODE_CHARS} karakteri aşamaz.")
        return code

    def approval_text(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> tuple[str, str]:
        code = str(prepared if prepared is not None else arguments.get("code", ""))
        return (
            label('Python kodu çalıştırma onayı', getattr(context.config, "LANGUAGE", "tr")),
            label('Aşağıdaki kod en fazla 15 saniye geçici bir çalışma klasöründe çalıştırılacak. Bu işlem işletim sistemi düzeyinde bir sandbox değildir; kod Windows hesabınızın erişebildiği dosya ve kaynaklara erişebilir. Yalnızca incelediğiniz ve güvendiğiniz kodu onaylayın. Çalışma klasörü işlem sonunda silinir; PNG/JPEG çıktıları sohbet önizlemesi için geçici Nexus klasörüne kopyalanır.\n\n── Çalıştırılacak tam kod ──\n', getattr(context.config, "LANGUAGE", "tr")) + code,
        )

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        del arguments
        code = str(prepared or "")
        result = run_python_code(code, cancel_event=context.cancel_event)
        return json.dumps(result, ensure_ascii=False)

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        del arguments
        try:
            payload = json.loads(result)
        except json.JSONDecodeError:
            payload = {"stderr": result[:MAX_OUTPUT_CHARS], "preview_images": []}
        return PREVIEW_MARKER + json.dumps(payload, ensure_ascii=False)

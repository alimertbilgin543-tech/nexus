"""Read-only Git tools restricted to explicitly allowed workspaces."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from nexus.tools.files import FileService
from nexus.tools.registry import Tool, ToolContext, register_tool


class GitReadOnlyTool(Tool):
    command: str
    arguments: tuple[str, ...]
    workspace_parameter: str = "workspace"
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": {
            "workspace": {"type": "string", "description": "İzin verilen çalışma alanı; varsayılan ilk çalışma alanıdır."},
        },
        "required": [],
        "additionalProperties": False,
    }
    intents = frozenset({"GIT_OPS"})

    @staticmethod
    def _git_environment() -> dict[str, str]:
        environment = os.environ.copy()
        for key in list(environment):
            if key.startswith("GIT_"):
                environment.pop(key, None)
        environment.update({
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_PAGER": "cat",
            "PAGER": "cat",
            "GIT_CONFIG_NOSYSTEM": "1",
        })
        return environment

    @staticmethod
    def _git_prefix(git: str, workspace: str) -> list[str]:
        return [
            git, "-c", "core.fsmonitor=false", "-c", "diff.external=",
            "-c", "core.pager=cat", "-C", workspace,
        ]

    def prepare(self, context: ToolContext, arguments: dict[str, object]) -> object | None:
        roots = [str(root) for root in context.config.ALLOWED_ROOTS if Path(root).is_dir()]
        if not roots:
            raise ValueError("Git için önce Ayarlar bölümünden çalışma alanı ekleyin.")
        requested = str(arguments.get("workspace", roots[0])).strip() or roots[0]
        workspace = FileService.resolve_user_path(requested, roots)
        if workspace is None or not Path(workspace).is_dir():
            raise ValueError("Git çalışma alanı izin verilen bir klasör olmalı.")
        git = shutil.which("git")
        if not git:
            raise RuntimeError("Git bu bilgisayarda bulunamadı.")
        result = subprocess.run(
            [*self._git_prefix(git, workspace), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=8, check=False,
            env=self._git_environment(),
            shell=False,
        )
        if result.returncode != 0:
            raise ValueError("Belirtilen klasör bir Git çalışma ağacı değil.")
        reported = result.stdout.rstrip("\r\n")
        if not os.path.isabs(reported) or "\n" in reported:
            raise ValueError("Git geçerli bir çalışma alanı bildirmedi.")
        root = os.path.realpath(reported)
        safe_root = FileService.resolve_user_path(root, roots)
        if safe_root is None or os.path.normcase(safe_root) != os.path.normcase(root):
            raise ValueError("Git deposunun kökü izin verilen çalışma alanının dışında.")
        return {"git": git, "root": root}

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        if not isinstance(prepared, dict):
            return "Git çalışma alanı doğrulanamadı."
        if context.cancel_event is not None and context.cancel_event.is_set():
            return "Git incelemesi iptal edildi."
        result = subprocess.run(
            [*self._git_prefix(str(prepared["git"]), str(prepared["root"])), *self.arguments],
            capture_output=True, text=True, timeout=15, check=False,
            env=self._git_environment(),
            shell=False,
        )
        output = (result.stdout or result.stderr).strip()
        if result.returncode != 0:
            return f"Git komutu başarısız (kod {result.returncode}): {output[:12000]}"
        return output[:30000] or "Çıktı yok."

    def activity_text(self, arguments: dict[str, object], result: str) -> str:
        return f"🔀 Git salt okunur inceleme: {self.name}"


@register_tool
class GitStatusTool(GitReadOnlyTool):
    name = "git_durum"
    description = "İzin verilen çalışma alanındaki Git değişiklik durumunu salt okunur biçimde gösterir."
    command = "status"
    arguments = ("status", "--short", "--branch")


@register_tool
class GitDiffTool(GitReadOnlyTool):
    name = "git_diff"
    description = "İzin verilen çalışma alanındaki staged ve unstaged değişiklikleri salt okunur diff ile gösterir."
    command = "diff"
    arguments = ("diff", "--no-ext-diff", "--no-textconv", "--")

    def execute(
        self, context: ToolContext, arguments: dict[str, object], prepared: object | None = None,
    ) -> str:
        if not isinstance(prepared, dict):
            return "Git çalışma alanı doğrulanamadı."
        if context.cancel_event is not None and context.cancel_event.is_set():
            return "Git incelemesi iptal edildi."
        results: list[str] = []
        for label, extra in (
            ("Çalışma ağacı", []),
            ("Staged", ["--cached"]),
        ):
            if context.cancel_event is not None and context.cancel_event.is_set():
                return "Git incelemesi iptal edildi."
            command = [
                *self._git_prefix(str(prepared["git"]), str(prepared["root"])),
                "diff", *extra, "--no-ext-diff", "--no-textconv", "--",
            ]
            result = subprocess.run(
                command, capture_output=True, text=True, timeout=15, check=False,
                env=self._git_environment(), shell=False,
            )
            if result.returncode != 0:
                return f"Git diff başarısız (kod {result.returncode}): {(result.stderr or result.stdout)[:12000]}"
            if result.stdout.strip():
                results.append(f"## {label}\n{result.stdout.strip()}")
        return "\n\n".join(results)[:30000] or "Staged veya unstaged diff bulunmuyor."


@register_tool
class GitLogTool(GitReadOnlyTool):
    name = "git_log"
    description = "İzin verilen çalışma alanındaki son Git kayıtlarını salt okunur biçimde gösterir."
    command = "log"
    arguments = ("log", "-8", "--date=short", "--pretty=format:%h %ad %s")

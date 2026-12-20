"""Check offline translations and preserve the data used in tool approvals."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus.core.extra_labels import EXTRA_LABELS
from nexus.core.labels import message
from nexus.core.languages import LANGUAGES
from nexus.tools.files import FileWriteTool
from nexus.tools.powershell import PowerShellTool


@pytest.mark.parametrize("code", LANGUAGES)
def test_localized_approval_preserves_path_and_code(code: str, tmp_path: Path) -> None:
    context = SimpleNamespace(config=SimpleNamespace(LANGUAGE=code, POWERSHELL_TIMEOUT=15))
    path = str(tmp_path / "özel dosya.txt")
    content = "Dosya bulunamadı.\n{1} <test>\nprint('merhaba')"
    title, prompt = FileWriteTool().approval_text(
        context, {"filepath": path, "content": content}, path,
    )
    assert path in prompt and content in prompt
    command = "Get-Content 'Türkçe.txt'"
    _, power_prompt = PowerShellTool().approval_text(
        context, {"komut": command}, (True, "Analiz yok", False),
    )
    assert command in power_prompt
    if code != "tr":
        assert "Yapılacak işlem:" not in prompt
        assert "DOSYA YAZMA ONAYI" not in title
        assert "Çalıştırılacak komut:" not in power_prompt


@pytest.mark.parametrize("code", LANGUAGES)
def test_dynamic_error_preserves_details(code: str) -> None:
    detail = "C:/Users/demo/{1}.txt — 403"
    text = f"Model hatası: {detail}"
    translated = message(text, code)
    assert detail in translated
    assert (translated == text) == (code == "tr")


def test_catalog_has_every_language() -> None:
    for entry in EXTRA_LABELS.values():
        assert set(entry) == set(LANGUAGES) - {"tr"}

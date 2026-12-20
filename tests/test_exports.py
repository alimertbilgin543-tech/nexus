from __future__ import annotations

import json
from io import BytesIO
from zipfile import ZipFile

from nexus.storage.exporters import (
    build_conversation_zip,
    render_conversation_html,
)


def test_html_export_escapes_untrusted_content_and_uses_inline_styles() -> None:
    html_report = render_conversation_html(
        "<script>alert(1)</script>",
        [
            {"role": "user", "content": "<img src=x onerror=alert(1)>"},
            {"role": "assistant", "content": "```python\nprint('<script>')\n```"},
            {"role": "thinking", "content": "Gerekçeli iç not"},
        ],
        {"accent": "red; background:url(https://bad.example)"},
    )

    assert "<script>" not in html_report
    assert "&lt;script&gt;" in html_report
    assert "&lt;img src=x onerror=alert(1)&gt;" in html_report
    assert "<details class=\"thinking\">" in html_report
    assert "https://bad.example" not in html_report
    assert "<script src=" not in html_report
    assert "https://" not in html_report


def test_zip_export_contains_markdown_json_and_separate_code_files() -> None:
    conversation = {"id": "conv-1", "title": "Sohbet"}
    messages = [
        {"role": "user", "content": "Bir örnek üret."},
        {"role": "assistant", "content": "```python\nprint('ok')\n```"},
        {"role": "assistant", "content": "```unknownlang\nveri\n```"},
    ]

    archive_data = build_conversation_zip(conversation, messages)
    with ZipFile(BytesIO(archive_data)) as archive:
        assert set(archive.namelist()) == {
            "sohbet.md", "sohbet.json", "kod/kod-001.py", "kod/kod-002.txt",
        }
        assert "# Sohbet" in archive.read("sohbet.md").decode("utf-8")
        exported = json.loads(archive.read("sohbet.json"))
        assert exported["conversation"]["id"] == "conv-1"
        assert archive.read("kod/kod-001.py").decode("utf-8") == "print('ok')"
        assert archive.read("kod/kod-002.txt").decode("utf-8") == "veri"

"""Check offline translations and preserve the data used in tool approvals."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus.core.extra_labels import EXTRA_LABELS
from nexus.core.labels import _LABELS, has_attachment_label, label, message, recurrence_label
from nexus.core.languages import LANGUAGES
from nexus.tools.files import FileEditTool, FileSearchTool, FileService, FileWriteTool
from nexus.tools.powershell import PowerShellTool
from nexus.tools.tasks import ScheduleTaskTool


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
    for entry in _LABELS.values():
        assert set(entry) == set(LANGUAGES)


@pytest.mark.parametrize(("code", "name", "locale", "voice"), [
    ("de", "Deutsch", "de-DE", "de-DE-KatjaNeural"),
    ("it", "Italiano", "it-IT", "it-IT-ElsaNeural"),
    ("ru", "Русский", "ru-RU", "ru-RU-SvetlanaNeural"),
    ("ja", "日本語", "ja-JP", "ja-JP-NanamiNeural"),
])
def test_new_languages_preserve_message_format(
    code: str, name: str, locale: str, voice: str,
) -> None:
    info = LANGUAGES[code]
    assert (info.name, info.locale, info.voice) == (name, locale, voice)
    for catalog in (_LABELS, EXTRA_LABELS):
        for source, entry in catalog.items():
            translated = entry[code]
            assert translated.strip()
            assert sorted(re.findall(r"\{\w+\}", source)) == sorted(
                re.findall(r"\{\w+\}", translated)
            )
    assert has_attachment_label("Question\n\n" + label("Ekler:", code) + " example.py")


@pytest.mark.parametrize("code", LANGUAGES)
def test_review_dialog_and_warnings(code: str, qt_app: object, tmp_path: Path) -> None:
    from PyQt6.QtWidgets import QApplication, QLabel, QTabWidget

    from nexus.ui.dialogs import FileEditPreviewDialog
    from nexus.ui.i18n import StatusLabel, file_filter

    app = QApplication.instance()
    previous = app.property("nexusLanguage")
    app.setProperty("nexusLanguage", code)
    path = str(tmp_path / "Önceki içerik {1}.py")
    preview = FileEditPreviewDialog(path, "x = 1", "x = 2", path, allowed_roots=[str(tmp_path)])
    try:
        preview.show()
        app.processEvents()
        intro = next(item.text() for item in preview.findChildren(QLabel) if path in item.text())
        assert path in intro and ("Kaynak:" in intro) == (code == "tr")
        assert preview.findChild(QTabWidget).tabText(0) == label("Değişiklik farkı", code)
        diff = preview.diff_view.toPlainText()
        assert diff.startswith("--- " + label("Önceki içerik", code))
        assert "+++ " + label("Yeni içerik", code) in diff and "+x = 2" in diff
        assert message("+1 / −1 satır", code) in preview.review_status.text()
        assert label("Python sözdizimi geçerli", code) in preview.review_status.text()
        preview.content_edit.setPlainText("x =")
        preview._refresh_review()
        assert ("Satır 1" in preview.review_status.text()) == (code == "tr")
        preview.content_edit.setPlainText("x = 1")
        preview._refresh_review()
        assert preview.diff_view.toPlainText() == label("İki dosya arasında fark görünmüyor.", code)
        preview.content_edit.clear()
        preview._refresh_review()
        assert label("Dikkat, dosya boş kaydedilecek.", code) in preview.review_status.text()
        preview.path_edit.setText(str(tmp_path / ".env"))
        assert ("HASSAS DOSYA" in preview.sensitive_warning.text()) == (code == "tr")
        assert preview.sensitive_warning.text()
        status = StatusLabel()
        status.setText("Yanıt tamamlandı · yaklaşık 20 token · 30.0 tok/s")
        assert ("yaklaşık" in status.text()) == (code == "tr")
        assert "20" in status.text() and "30.0" in status.text()
        assert file_filter("CSV dosyaları (*.csv)").endswith("(*.csv)")
        assert file_filter("Tüm dosyalar (*.*)").endswith("(*.*)")
    finally:
        preview.close()
        preview.deleteLater()
        app.setProperty("nexusLanguage", previous)


@pytest.mark.parametrize("code", LANGUAGES)
def test_approval_fields_and_saved_files(code: str, tmp_path: Path) -> None:
    context = SimpleNamespace(config=SimpleNamespace(LANGUAGE=code, ALLOWED_ROOTS=[str(tmp_path)]))
    path = tmp_path / "Değişiklik yok {1}.py"
    original = "x = 'Yeni içerik'"
    path.write_text(original, encoding="utf-8")
    args = {"filepath": str(path), "search": "x =", "replace": "y ="}
    tool = FileEditTool()
    prepared = tool.prepare(context, args)
    _, prompt = tool.approval_text(context, args, prepared)
    assert str(path) in prompt and "+y = 'Yeni içerik'" in prompt
    assert ("--- Önceki içerik" in prompt) == (code == "tr")
    _, search = FileSearchTool().approval_text(context, {}, str(tmp_path))
    assert ("yalnızca dosya adı" in search) == (code == "tr")
    saved = FileService.write_file(str(path), original + "\n", allowed_roots=[str(tmp_path)], language=code)
    assert str(path) in saved and path.read_text(encoding="utf-8") == original + "\n"
    assert ("güncellendi" in saved) == (code == "tr")
    assert ("çalıştırılabilir" in saved) == (code == "tr")
    for recurrence in ("", "hourly", "daily", "weekly"):
        _, body = ScheduleTaskTool().approval_text(
            context, {"title": "Northstar", "prompt": original, "recurrence": recurrence},
        )
        assert original in body and recurrence_label(recurrence, code) in body
        assert ("Tek seferlik" in body) == (not recurrence and code == "tr")
    marker = label("Ekler:", code) + " shipping.py"
    assert has_attachment_label(marker)
    assert has_attachment_label("Fix the rule.\n\n" + marker)
    assert not has_attachment_label("A normal prompt")

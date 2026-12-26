"""Taslak, büyük sohbet ve dosya önerisi akışları için çevrimdışı kontroller."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QTextCursor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from nexus.core.config import Config
from nexus.core.languages import LANGUAGES
from nexus.core.memory import MemoryManager
from nexus.storage.exporters import extract_code_blocks
from nexus.ui.dialogs import FileEditPreviewDialog, SettingsDialog
from nexus.ui.i18n import install_qt_language
from nexus.ui.main_window import NexusWindow

pytestmark = pytest.mark.usefixtures("qt_app")


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[NexusWindow]:
    app = QApplication.instance() or QApplication([])
    config = Config(
        DATABASE_FILE=str(tmp_path / "workflow.sqlite3"), HISTORY_FILE=str(tmp_path / "history.json"),
        MEMORY_FILE=str(tmp_path / "notes.json"), SETTINGS_FILE=str(tmp_path / "settings.json"),
        ALLOWED_ROOTS=[str(tmp_path)],
    )
    agent = SimpleNamespace(config=config, memory=MemoryManager(config), model="offline")
    monkeypatch.setattr("nexus.ui.main_window.NexusAgent", lambda **kw: agent)
    monkeypatch.setattr(NexusWindow, "_check_connection", lambda self: None)
    monkeypatch.setattr(NexusWindow, "_setup_system_tray", lambda self: None)
    monkeypatch.setattr(NexusWindow, "_apply_global_hotkey", lambda self: None)
    view = NexusWindow()
    view.show()
    app.processEvents()
    try:
        yield view
    finally:
        view.close()
        view.deleteLater()
        app.processEvents()
        config.ensure_database().close_thread_connection()


def test_thought_panel_keeps_final_text_only_in_its_chat(window: NexusWindow) -> None:
    window._new_conversation()
    cid = window._display_conversation_id
    window._agent.memory.push("user", "Soru", cid)
    window._inflight_response[cid] = ""
    panel = window._thought_panel
    text = "Uzun metin " * 500
    window._on_thinking(cid, text)
    assert panel.toggle.isChecked()
    QApplication.processEvents()
    expanded_height = panel.height()
    panel.toggle.click()
    QApplication.processEvents()
    assert panel.height() < expanded_height
    window._on_thinking(cid, "son")
    assert not panel.toggle.isChecked()
    window._on_answer_started(cid)
    window._on_chunk(cid, "Yanıt")
    window._on_done(cid)
    assert not panel.toggle.isChecked()
    panel.toggle.click()
    assert panel.view.isVisible() and panel.view.toPlainText() == text + "son"
    window._new_conversation()
    window._on_thinking(cid, "geç gelen")
    assert panel.isHidden() and not panel.view.toPlainText()
    window._load_conversation(cid)
    panel.toggle.click()
    assert panel.view.toPlainText() == text + "son"
    assert window._chat.toPlainText().splitlines().count("Yanıt") == 1


def test_languages_and_voice_keep_draft_and_model_settings(
    window: NexusWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("nexus.ui.dialogs.ModelManager.list_installed", lambda: ["offline"])
    window._input.setPlainText("Gönder")
    titles = set()
    try:
        for code, language in LANGUAGES.items():
            window._agent.config.LANGUAGE = code
            window._apply_language()
            dialog = SettingsDialog(window._agent, window)
            dialog.show()
            QApplication.processEvents()
            assert dialog.language_box.currentData() == code
            assert dialog.isRightToLeft() == (code == "ar")
            assert dialog.timeout_box.value() == 120 and dialog.pause_box.value() == 2
            assert dialog.values()[9:12] == ("", "", "")
            dialog.language_box.setCurrentIndex(dialog.language_box.findData("en" if code == "tr" else "tr"))
            dialog.language_box.setCurrentIndex(dialog.language_box.findData(code))
            assert dialog.values()[2] == language.voice
            assert window._input.toPlainText() == "Gönder"
            titles.add(dialog.windowTitle())
            dialog.reject()
            dialog.deleteLater()
        assert len(titles) == len(LANGUAGES)
    finally:
        window._agent.config.LANGUAGE = "tr"
        window._apply_language()


def test_qt_default_labels_do_not_disappear(window: NexusWindow) -> None:
    from PyQt6.QtCore import QCoreApplication

    try:
        for code in LANGUAGES:
            install_qt_language(code)
            assert QCoreApplication.translate("UnknownContext", "Uncatalogued label") == "Uncatalogued label"
            dialog = QMessageBox(window)
            dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            assert all(button.text() for button in dialog.buttons())
            dialog.deleteLater()
    finally:
        install_qt_language("tr")


def test_cover_actions_and_composer_fit_small_window(window: NexusWindow) -> None:
    window.resize(860, 640)
    window._new_conversation()
    for theme in window._THEMES:
        window._apply_theme(theme)
        QApplication.processEvents()
        assert window._cover.isVisible() and not window._cover.grab().isNull()
        assert window._bottom_composer_slot.indexOf(window._composer_base) >= 0
        assert window._model_selector.isVisible() and window._btn_response_options.isVisible()
        assert window._auto_tts_checkbox in window._response_menu.actions()
        assert window._hands_free_checkbox in window._response_menu.actions()
        assert all(btn.isVisible() for btn in window._start_actions)
    assert [btn.shortcut().toString() for btn in window._start_actions] == [
        "Ctrl+O", "Ctrl+Shift+S", "Ctrl+J",
    ]
    window._set_busy(True)
    assert all(not btn.isEnabled() for btn in window._start_actions)
    window._set_busy(False)


def test_composer_reflows_in_every_language_and_preserves_draft(window: NexusWindow) -> None:
    window._new_conversation()
    window._input.setPlainText(
        "Bütün değişiklikleri gözden geçirip anlaşılır bir Türkçe açıklama yaz. " * 8
        + "\nİkinci satır\nÜçüncü satır\nDördüncü satır\nBeşinci satır"
    )
    draft = window._input.toPlainText()
    assert window._input.height() >= 68
    try:
        for code in LANGUAGES:
            window._agent.config.LANGUAGE = code
            window._apply_language()
            for width, height in ((860, 640), (1080, 700), (1360, 880)):
                window.resize(width, height)
                QApplication.processEvents()
                if width == 1080:
                    assert (window.width(), window.height()) == (1080, 700), code
                composer = window._composer_surface
                controls = (window._model_selector, window._btn_response_options, window._btn_send,
                            window._btn_attach, window._btn_listen, window._btn_screenshot)
                for control in controls:
                    assert composer.rect().contains(control.geometry()), (code, width, control.geometry())
                for index, control in enumerate(controls):
                    assert all(not control.geometry().intersects(other.geometry()) for other in controls[index + 1:])
                assert all(button.isVisible() for button in window._start_actions)
                assert window._input.toPlainText() == draft
    finally:
        window._agent.config.LANGUAGE = "tr"
        window._apply_language()
    window._input.clear()
    assert window._input.height() == 68


def test_editor_stays_in_footer_across_conversation_states(window: NexusWindow) -> None:
    window._new_conversation()
    editor = window._input
    editor.setPlainText("Gönderilmemiş taslak")
    assert window._bottom_composer_slot.indexOf(window._composer_base) >= 0
    window._display_messages.append({"role": "user", "content": "Örnek mesaj"})
    window._render_chat()
    assert window._bottom_composer_slot.indexOf(window._composer_base) >= 0
    assert window._input is editor and editor.toPlainText() == "Gönderilmemiş taslak"
    assert not window._cover.isVisible()
    window._display_messages.clear()
    window._render_chat()
    assert window._bottom_composer_slot.indexOf(window._composer_base) >= 0
    assert editor.toPlainText() == "Gönderilmemiş taslak"


def test_new_chat_shortcuts_keep_drafts_and_clear_filters(window: NexusWindow) -> None:
    from PyQt6.QtCore import Qt

    window.activateWindow()
    QApplication.processEvents()
    window._new_conversation()
    original = window._display_conversation_id
    window._history_search.setText("hiç eşleşme yok")
    window._new_conversation()
    assert window._display_conversation_id == original
    assert not window._history_search.text()
    window._input.setPlainText("Türkçe taslağım")
    window._sidebar_toggle.click()
    QTest.keyClick(window._input, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    assert window._display_conversation_id != original
    QTest.keyClick(window._input, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    assert window._sidebar.isVisible() and window._history_search.hasFocus()
    window._load_conversation(original)
    assert window._input.toPlainText() == "Türkçe taslağım"


def test_model_connection_recovers_in_both_themes(window: NexusWindow) -> None:
    assert [window._theme_box.itemText(i) for i in range(window._theme_box.count())] == [
        "Mat siyah", "Beyaz",
    ]
    window._agent.model = "demo/qwen2.5-coder-14b-instruct-extra-long:latest"
    window.resize(860, 640)
    for index in range(2):
        window._theme_box.setCurrentIndex(index)
        window._on_connection_checked([], "Zaman aşımı")
        assert window._btn_setup_guide.isVisible()
        window._on_connection_checked([window._agent.model], "")
        QApplication.processEvents()
        assert window._status.text() == "Hazır"
        assert not window._btn_setup_guide.isVisible()
        selector = window._model_selector
        assert "14b" in selector._model_caption(selector.currentText())
        assert selector.currentData() == window._agent.model


def test_settings_model_refresh_does_not_block_or_forget_selection(
    window: NexusWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    finished = threading.Event()
    blocked = threading.Event()

    def delayed_models(force_refresh: bool) -> list[str]:
        assert force_refresh
        blocked.set()
        finished.wait(timeout=3)
        return ["offline", "ek-model"]

    monkeypatch.setattr("nexus.ui.dialogs.ModelManager.list_installed", delayed_models)
    monkeypatch.setattr("nexus.ui.dialogs.ModelManager.last_error", None)
    dialog = SettingsDialog(window._agent, window)
    dialog.show()
    try:
        assert not blocked.is_set()
        dialog._refresh_button.click()
        assert blocked.wait(timeout=1)
        assert not dialog._refresh_button.isEnabled()
        dialog.code_model_box.setCurrentText("özel-kod-modeli")
        finished.set()
        for _ in range(100):
            if dialog._refresh_button.isEnabled():
                break
            QTest.qWait(10)
        assert dialog.model_box.findText("ek-model") >= 0
        assert dialog.values()[9:12] == ("", "özel-kod-modeli", "")
    finally:
        finished.set()
        dialog.reject()
        dialog.deleteLater()


def test_inspection_tracks_visible_output_and_window_width(window: NexusWindow) -> None:
    window.resize(1240, 740)
    window._display_messages = [
        {"role": "tool", "content": "Dosya okundu · ölçümler.csv"},
        {"role": "assistant", "content": "```python\nprint('ölçüm')\n```"},
    ]
    window._render_chat()
    QApplication.processEvents()
    area = window._reading_area
    assert area.panel.isVisible() and area.selector.count() == 2
    assert area.detail.toPlainText() == "print('ölçüm')"
    area.selector.setCurrentIndex(0)
    assert "ölçümler.csv" in area.detail.toPlainText()
    area.toggle.click()
    window._render_chat()
    assert not area.panel.isVisible()
    area.toggle.click()
    window.resize(860, 640)
    QApplication.processEvents()
    assert not area.panel.isVisible() and not area.toggle.isVisible()
    window.resize(1240, 740)
    window._new_conversation()
    QApplication.processEvents()
    assert not area.panel.isVisible() and not area.toggle.isVisible()
    assert not area.detail.toPlainText()


def test_history_can_open_a_conversation_using_enter(window: NexusWindow) -> None:
    from PyQt6.QtCore import Qt

    memory = window._agent.memory
    first = memory.active_conversation_id
    memory.push("user", "Klavye ile açılacak sohbet", first)
    window._new_conversation()
    for index in range(window._history_list.count()):
        item = window._history_list.item(index)
        if item.data(Qt.ItemDataRole.UserRole) == first:
            window._history_list.setCurrentItem(item)
            break
    window._history_list.setFocus()
    QTest.keyClick(window._history_list, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert window._display_conversation_id == first


def test_response_options_preserve_existing_settings(window: NexusWindow) -> None:
    assert window._temperature_control.parentWidget() is not None
    actions = window._response_menu.actions()
    assert all(action.isCheckable() for action in (
        window._auto_web_checkbox, window._auto_tts_checkbox, window._hands_free_checkbox,
    ))
    assert window._auto_web_checkbox in actions
    window._temperature_control.setValue(0.35)
    assert window._agent.config.TEMPERATURE == 0.35
    initial = window._agent.config.AUTO_WEB_SEARCH
    window._auto_web_checkbox.setChecked(not initial)
    assert window._agent.config.AUTO_WEB_SEARCH is not initial
    window._auto_web_checkbox.setChecked(initial)


def test_provider_form_only_shows_relevant_fields(window: NexusWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("nexus.ui.dialogs.ModelManager.list_installed", lambda: ["offline"])
    dialog = SettingsDialog(window._agent, window)
    dialog.show()
    QApplication.processEvents()
    assert dialog.model_box.isVisible() and not dialog.openai_url_box.isVisible()
    dialog.provider_box.setCurrentIndex(dialog.provider_box.findData("openai"))
    QApplication.processEvents()
    assert not dialog.model_box.isVisible() and dialog.openai_url_box.isVisible()
    dialog.openai_url_box.setText("http://localhost:9999/v1")
    dialog.provider_box.setCurrentIndex(dialog.provider_box.findData("ollama"))
    assert not dialog.openai_url_box.isVisible()
    dialog.provider_box.setCurrentIndex(dialog.provider_box.findData("openai"))
    assert dialog.openai_url_box.text() == "http://localhost:9999/v1"
    dialog.reject()
    dialog.deleteLater()


def test_stream_starts_in_body_paragraph(window: NexusWindow) -> None:
    window._new_conversation()
    cid = window._display_conversation_id
    window._display_messages.extend((
        {"role": "user", "content": "Örnek"},
        {"role": "assistant", "content": ""},
    ))
    window._inflight_response[cid] = ""
    window._render_chat()
    window._on_chunk(cid, "İlk parça")
    window._flush_stream_chunks()
    assert window._chat.toPlainText().splitlines()[-2:] == ["Nexus", "İlk parça"]
    assert window._chat.document().lastBlock().blockFormat().headingLevel() == 0


def test_drafts_preserve_selection_and_own_temporary_files(
    window: NexusWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = window._display_conversation_id
    capture = tmp_path / "ek.png"
    capture.write_bytes(b"image")
    window._input.setPlainText("İlk mesaj")
    cursor = window._input.textCursor()
    cursor.setPosition(3)
    cursor.setPosition(0, QTextCursor.MoveMode.KeepAnchor)
    window._input.setTextCursor(cursor)
    window._pending_attachments.append({
        "kind": "image", "name": capture.name, "path": str(capture), "temporary": True,
    })
    window._new_conversation()
    second = window._display_conversation_id
    assert not window._input.toPlainText() and not window._pending_attachments
    window._input.setPlainText("İkinci")
    window._load_conversation(first)
    assert window._input.textCursor().selectedText() == "İlk"
    assert window._pending_attachments[0]["path"] == str(capture)
    window._load_conversation(second)
    assert window._input.toPlainText() == "İkinci"
    assert capture.exists()
    monkeypatch.setattr(
        "nexus.ui.main_window.DeleteDialog.confirm", lambda *args: QMessageBox.StandardButton.Yes,
    )
    window._delete_conversation(first)
    assert not capture.exists() and first not in window._drafts
    assert window._input.toPlainText() == "İkinci"


def test_send_keeps_unsent_text_and_allows_normal_corrections(
    window: NexusWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = []

    def start(text: str, **kwargs: object) -> bool:
        requests.append((text, kwargs))
        return len(requests) > 1

    monkeypatch.setattr(window, "_start_request", start)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: pytest.fail("Gereksiz ek uyarısı"))
    window._input.setPlainText("Önceki cevabını düzelt")
    window._send()
    assert window._input.toPlainText() == "Önceki cevabını düzelt"
    window._send()
    assert requests[-1][1]["intent_override"] is None
    assert not window._input.toPlainText()
    assert NexusWindow._is_file_edit_request("Bu dosyayı optimize et")
    assert not NexusWindow._is_file_edit_request("Dosyayı değiştirme, sadece açıkla")


def test_voice_leaves_text_and_attachments_alone(
    window: NexusWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = []

    def start(text: str, **kwargs: object) -> bool:
        requests.append((text, kwargs))
        return True

    monkeypatch.setattr(window, "_start_request", start)
    window._input.setPlainText("Taslak")
    window._pending_attachments.append({"kind": "text", "name": "dosya.txt"})
    window._hands_free_active = True
    window._hands_free_pending_text = "Sesli soru"
    window._resume_voice()
    assert requests == [("Sesli soru", {"display_text": "Sesli soru"})]
    assert window._input.toPlainText() == "Taslak" and window._pending_attachments
    window._hands_free_active = False
    window._on_listen_result("Yeni satır")
    assert window._input.toPlainText() == "Taslak\nYeni satır"


def test_preview_follows_manual_edits(window: NexusWindow) -> None:
    preview = FileEditPreviewDialog("a.py", "x = 1", "x = 2", "a.py", window)
    assert "+1 / −1" in preview.review_status.text()
    preview.content_edit.setPlainText("x =")
    QTest.qWait(300)
    assert "+x =" in preview.diff_view.toPlainText() and "x = 2" not in preview.diff_view.toPlainText()
    assert "Satır 1" in preview.review_status.text()
    preview.path_edit.setText("a.json")
    preview.content_edit.setPlainText('{"y": true}')
    QTest.qWait(300)
    assert "JSON ayrıştırıldı" in preview.review_status.text()
    preview.close()


def test_user_bubbles_reflow_and_keep_search_and_actions(window: NexusWindow) -> None:
    window.resize(1220, 760)
    window._display_messages = [
        {"role": "user", "content": "Dosyayı incele.\n\nEkler: notlar.md"},
        {"role": "assistant", "content": "İlk yanıt"},
        {"role": "user", "content": "**İkinci** satır\n" + "uzun" * 50},
        {"role": "assistant", "content": "Son yanıt"},
    ]
    window._render_chat()
    QApplication.processEvents()
    chat = window._chat
    doc = chat.document()
    first, second = doc.rootFrame().childFrames()
    assert doc.find("notlar.md").currentFrame() == first
    assert doc.find("İkinci").currentFrame() == second
    assert doc.find("İlk yanıt").currentFrame() == doc.rootFrame()
    assert doc.find("Son yanıt").currentFrame() == doc.rootFrame()
    assert first.frameFormat().leftMargin() > second.frameFormat().leftMargin() > 0
    assert "nexus-edit:latest" in doc.toHtml() and "nexus-regenerate:latest" in doc.toHtml()
    assert "NEXUS_" not in chat.toPlainText()
    window._chat_search_input.setText("notlar.md")
    assert len(window._chat_search_matches) == 1

    old_margin = first.frameFormat().leftMargin()
    window.resize(860, 650)
    QApplication.processEvents()
    assert 0 < first.frameFormat().leftMargin() < old_margin
    assert chat.horizontalScrollBar().maximum() == 0
    assert doc.documentLayout().frameBoundingRect(second).bottom() < (
        doc.documentLayout().blockBoundingRect(doc.find("Son yanıt").block()).top()
    )


def test_user_code_block_stays_inside_bubble(window: NexusWindow) -> None:
    window._display_messages = [
        {"role": "user", "content": "Kodu incele\n~~~python\nprint(42)\n~~~"},
        {"role": "assistant", "content": "Sonuç 42."},
    ]
    window._render_chat()
    doc = window._chat.document()
    bubble, = doc.rootFrame().childFrames()
    assert doc.find("print(42)").currentFrame().parentFrame() == bubble
    assert doc.find("Sonuç 42.").currentFrame() == doc.rootFrame()
    assert list(window._code_copy_payloads.values()) == ["print(42)"]
    assert "nexus-copy:" in doc.toHtml() and "nexus-save-code:" in doc.toHtml()


def test_shared_nested_code_fences_and_copy_links(window: NexusWindow) -> None:
    inner = "Başlık\n~~~py\nprint('merhaba')\n~~~\nSon"
    message = f"~~~~markdown\n{inner}\n~~~~"
    assistant = {"role": "assistant", "content": message}
    assert extract_code_blocks([assistant]) == [("markdown", inner)]
    assert window._extract_edited_file_content(message) == inner
    assert window._extract_edited_file_content(message[:-1]) is None
    assert window._extract_edited_file_content("~~~diff\n+x\n~~~") is None
    window._display_messages = [{"role": "user", "content": "Merhaba"}, assistant] * 4
    window._render_chat()
    assert list(window._code_copy_payloads.values()) == [inner] * 4
    assert list(window._answer_copy_payloads.values()) == [message] * 4
    rendered = window._chat.toPlainText()
    assert "NEXUS_" not in rendered and rendered.count("Yanıtı kopyala") == 4


def test_slash_completion_handles_whitespace_and_emoji(window: NexusWindow) -> None:
    prompt = window._input
    prompt.insertPlainText("    ")
    prompt._update_slash_completion()
    assert not prompt._slash_prefix()
    prompt.insertPlainText("📌 /oz")
    assert prompt._slash_prefix() == "/oz"
    prompt._insert_slash_completion("/ozetle")
    assert prompt.toPlainText() == "    📌 /ozetle "
    assert not prompt._slash_prefix()


def test_typing_during_generation_does_not_queue_or_submit(
    window: NexusWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(window, "_send", lambda: pytest.fail("İkinci istek başlatıldı"))
    window._worker = SimpleNamespace(isRunning=lambda: True)
    try:
        window._set_busy(True)
        assert window._input.isEnabled() and not window._btn_send.isEnabled()
        window._input.insertPlainText("Sonraki istek")
        window._input.submit_requested.emit()
    finally:
        window._worker = None
    window._set_busy(False)
    assert window._input.toPlainText() == "Sonraki istek"


def test_stream_does_not_pull_reader_to_bottom(window: NexusWindow) -> None:
    cid = window._display_conversation_id
    window._display_messages = [
        {"role": "user", "content": "Soru"},
        {"role": "assistant", "content": "uzun yanıt\n\n" * 150},
    ]
    window._inflight_response[cid] = window._display_messages[-1]["content"]
    window._render_chat()
    QApplication.processEvents()
    bar = window._chat.verticalScrollBar()
    assert bar.maximum() > 100
    bar.setValue(60)
    window._on_chunk(cid, "EK")
    window._flush_stream_chunks()
    assert bar.value() == 60
    window._render_chat(preserve_scroll=True)
    assert bar.value() == 60 and window._chat.toPlainText().count("EK") == 1


def test_context_counts_and_last_response_avoid_history_reload(
    window: NexusWindow, monkeypatch: pytest.MonkeyPatch,
) -> None:
    memory = window._agent.memory
    cid = memory.active_conversation_id
    memory.push("user", "eski")
    archived = memory.context_snapshot(cid)[0]["id"]
    memory.archive_context_messages(cid, [archived], "özet")
    memory.push("user", "Türkçe")
    memory.push("tool", "araç")
    memory.push("assistant", "")
    memory.push("thinking", "düşünce")
    monkeypatch.setattr(
        memory.repository, "list_messages", lambda *args: pytest.fail("Geçmiş yeniden okundu"),
    )
    memory.save_assistant_response("cevap", cid)
    memory.save_assistant_response("cevap", cid)
    assert memory.context_counts(cid) == (11, 1)
    assert memory.repository.last_dialogue_message(cid)["content"] == "cevap"


def test_timeout_restores_composer(window: NexusWindow) -> None:
    window._new_conversation()
    cid = window._display_conversation_id
    window._agent.memory.push("user", "Soru", cid)
    worker = SimpleNamespace(task_id="t", conversation_id=cid, cancel_event=threading.Event(),
                             isRunning=lambda: True, generated_metrics=(0, 0.0))
    window._worker = worker
    window._active_worker_task_id = "t"
    window._inflight_response[cid] = ""
    window._set_busy(True)
    window._on_chunk(cid, "Model zamanında başlamadı. Ayarlardan bekleme süresini artırabilirsiniz.")
    window._on_done(cid)
    worker.isRunning = lambda: False
    window._on_worker_finished()
    assert "zamanında başlamadı" in window._status.text()
    assert window._status.property("error")
    assert window._btn_send.isEnabled() and window._worker is None
    assert not window._hands_free_timer.isActive()


def test_model_error_has_failure_status(window: NexusWindow) -> None:
    window._new_conversation()
    cid = window._display_conversation_id
    worker = SimpleNamespace(task_id="error", conversation_id=cid, cancel_event=threading.Event(),
                             isRunning=lambda: False, generated_metrics=(0, 0.0),
                             final_response="Model hatası: bağlantı kapandı")
    window._worker = worker
    window._active_worker_task_id = "error"
    window._on_worker_finished()
    assert window._status.text() == "Model hatası"
    assert window._status.property("error") and window._btn_send.isEnabled()


def test_attached_group_routes_to_review_only(
    window: NexusWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus.ui.batch_review import BatchReviewDialog

    monkeypatch.setattr(QMessageBox, "warning", lambda *args: pytest.fail(str(args[-1])))
    paths = [tmp_path / "a.py", tmp_path / "b.py"]
    for path in paths:
        path.write_bytes(b"old")
    window._attach_paths([str(p) for p in paths])
    window._input.setPlainText("İkisini de düzelt")
    cid = window._display_conversation_id

    def start(prompt: str, **kwargs: object) -> bool:
        assert kwargs["intent_override"] == "CODE"
        assert "file-1" in prompt and "file-2" in prompt
        window._worker = SimpleNamespace(task_id="two", conversation_id=cid)
        return True

    monkeypatch.setattr(window, "_start_request", start)
    window._send()
    window._worker = None
    context = window._file_edit_by_task["two"]
    assert len(context["sources"]) == 2
    context["response"] = "~~~file-1\nnew\n~~~\n~~~file-2\nupdated\n~~~"
    seen = []
    monkeypatch.setattr(BatchReviewDialog, "exec", lambda dialog: seen.extend(dialog.changes))
    window._show_file_edit_preview("two")
    assert [c.proposed for c in seen] == ["new", "updated"]
    assert all(p.read_bytes() == b"old" for p in paths)
    assert not window._file_edit_by_task


def test_license_dialog_displays_gpl_and_notices(window: NexusWindow) -> None:
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QPlainTextEdit

    from nexus.core.labels import label

    app = QApplication.instance()
    previous = window._agent.config.LANGUAGE
    try:
        for code in LANGUAGES:
            window._agent.config.LANGUAGE = code
            window._apply_language()
            captured = {}

            def read_dialog():
                dialog = app.activeModalWidget()
                if dialog:
                    text = dialog.findChild(QPlainTextEdit, "licenseText")
                    if text:
                        captured["title"] = dialog.windowTitle()
                        captured["text"] = text.toPlainText()
                        captured["readonly"] = text.isReadOnly()
                    dialog.accept()

            QTimer.singleShot(0, read_dialog)
            window._btn_license.click()
            assert label("Lisans ve telif", code) in captured["title"]
            assert captured["readonly"]
            assert "GNU GENERAL PUBLIC LICENSE" in captured["text"]
            assert "GNU General Public License version 3" in captured["text"]
            assert "Third-party notices" in captured["text"]
    finally:
        window._agent.config.LANGUAGE = previous
        window._apply_language()

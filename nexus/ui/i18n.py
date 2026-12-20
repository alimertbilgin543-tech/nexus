"""Önceden tanımlı arayüz başlıklarını çevir. Sohbet ve giriş verisine dokunma."""

from __future__ import annotations

import re

from PyQt6 import sip
from PyQt6.QtCore import QLibraryInfo, QLocale, QSignalBlocker, Qt, QTranslator
from PyQt6.QtGui import QAction, QShowEvent
from PyQt6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTableView,
    QTabWidget,
    QTextEdit,
    QWidget,
)

from nexus.core.labels import label, message
from nexus.core.languages import LANGUAGES


def language() -> str:
    app = QApplication.instance()
    return str(app.property("nexusLanguage") or "tr") if app else "tr"


def ui(text: str) -> str:
    return message(text, language())


def file_filter(source: str) -> str:
    """Yalnızca görünen açıklamayı çevir, uzantıları ve Qt ayraçlarını koru."""
    originals = source.split(";;")
    translated = ui(source).split(";;")
    if len(originals) != len(translated):
        return source
    parts = []
    for original, text in zip(originals, translated, strict=True):
        pattern = re.search(r"\(\*[^()]*\)$", original)
        if pattern:
            text = re.sub(r"\([^()]*\)$", "", text).rstrip() + " " + pattern[0]
        parts.append(text)
    return ";;".join(parts)


class CommonQtTranslator(QTranslator):
    """Provide common standard controls when Qt has no bundled language pack."""

    _captions = {
        "OK": "Tamam", "Cancel": "İptal", "Close": "Kapat", "Save": "Kaydet",
        "Open": "Aç", "&Open": "Aç", "&Save": "Kaydet", "&Yes": "Evet",
        "&No": "Hayır", "Yes": "Evet", "No": "Hayır", "Delete": "Sil",
        "File name:": "Dosya adı:", "Files of type:": "Dosya türü:",
        "Look in:": "Konum:", "Name": "Ad", "Size": "Boyut", "Type": "Tür",
        "Date Modified": "Değiştirilme tarihi", "New Folder": "Yeni klasör",
        "Select All": "Tümünü seç", "Copy": "Kopyala", "Paste": "Yapıştır",
        "Cut": "Kes", "Undo": "Geri al", "Redo": "Yinele",
    }

    def __init__(self, code: str) -> None:
        super().__init__()
        self.code = code

    def isEmpty(self) -> bool:
        return False

    def translate(self, context: str, sourceText: str, disambiguation: str | None = None, n: int = -1) -> str:
        key = self._captions.get(sourceText)
        if not key:
            # An empty Python string is a valid Qt translation and would hide
            # unknown controls; retain the original text if no translation exists.
            return sourceText
        result = label(key, self.code)
        return result if result != key or self.code == "tr" else sourceText


def install_qt_language(code: str) -> None:
    app = QApplication.instance()
    if getattr(app, "_nexus_qt_language", None) == code:
        return
    previous = getattr(app, "_nexus_qt_translators", [])
    for translator in previous:
        app.removeTranslator(translator)
    translators = []
    common = CommonQtTranslator(code)
    app.installTranslator(common)
    translators.append(common)
    native = QTranslator()
    qt_code = {"zh": "zh_CN", "pt": "pt_BR"}.get(code, code)
    if native.load("qtbase_" + qt_code, QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(native)
        translators.append(native)
    app._nexus_qt_translators = translators
    app._nexus_qt_language = code
    QLocale.setDefault(QLocale(LANGUAGES[code].locale))


def localize(root: QWidget, code: str) -> None:
    """Sabit Türkçe kaynak metinleri sakla, dil değişince kaynaktan yeniden çiz."""
    root.setLayoutDirection(
        Qt.LayoutDirection.RightToLeft if code == "ar" else Qt.LayoutDirection.LeftToRight
    )
    root.setLocale(QLocale(LANGUAGES[code].locale))
    # Exclude Qt's private scrollbars, item delegates, popup controls and clear
    # actions. Their lifetime is managed by the style and can change on relayout.
    controls = (QLabel, QPushButton, QCheckBox, QLineEdit, QPlainTextEdit, QTextEdit,
                QComboBox, QAbstractSpinBox, QTabWidget, QListWidget, QTableView)
    widgets = [item for item in root.findChildren(QWidget) if isinstance(item, controls)]
    actions = [item for item in root.findChildren(QAction)
               if not sip.isdeleted(item) and isinstance(item.parent(), QMenu)]
    for item in [*widgets, *actions]:
        if sip.isdeleted(item):
            continue
        name = item.objectName()
        if name.startswith("qt_"):
            continue
        dynamic = name in {"pageTitle", "workspaceName", "status", "connectionStatus", "attachmentChip"}
        tip = "" if dynamic or isinstance(item, QAction) else (
            getattr(item, "_nexus_tooltip_source", None) or item.toolTip()
        )
        if tip:
            item._nexus_tooltip_source = tip
            item.setToolTip(message(tip, code))
        if sip.isdeleted(item):
            continue
        if isinstance(item, QWidget) and not dynamic:
            name = getattr(item, "_nexus_accessible_source", None) or item.accessibleName()
            if name:
                item._nexus_accessible_source = name
                item.setAccessibleName(message(name, code))
        if isinstance(item, (QLabel, QAbstractButton, QAction)):
            if dynamic:
                continue
            key = item.property("labelSource") or item.text()
            if key and label(key.strip(), "en") != key.strip():
                item.setProperty("labelSource", key)
                item.setText(key.replace(key.strip(), label(key.strip(), code)))
        if isinstance(item, (QLineEdit, QPlainTextEdit)):
            key = item.property("placeholderSource") or item.placeholderText()
            if key:
                item.setProperty("placeholderSource", key)
                item.setPlaceholderText(label(key, code))
        if isinstance(item, QTabWidget):
            for index in range(item.count()):
                tab = item.widget(index)
                key = tab.property("tabSource") or item.tabText(index)
                tab.setProperty("tabSource", key)
                item.setTabText(index, label(key, code))
        if isinstance(item, QComboBox):
            with QSignalBlocker(item):
                for index in range(item.count()):
                    if item.itemData(index) not in {
                        "codex_dark", "claude_light", "graphite", "ollama", "openai", "auto", "vosk", "",
                    }:
                        continue
                    key = item.property(f"source{index}") or item.itemText(index)
                    item.setProperty(f"source{index}", key)
                    item.setItemText(index, label(key, code))


class LocalDialog(QDialog):
    def showEvent(self, event: QShowEvent) -> None:
        localize(self, language())
        self.setWindowTitle(ui(self.windowTitle()))
        super().showEvent(event)


class StatusLabel(QLabel):
    def setText(self, text: str) -> None:
        self.setProperty("statusSource", text)
        prefix, sep, details = text.partition(" · ")
        translated = ui(text)
        if translated == text and sep:
            suffix = ui(sep + details)
            translated = ui(prefix) + (suffix if suffix != sep + details else sep + ui(details))
        super().setText(translated)
        error = text in {
            "Model hatası", ui("Model hatası"),
            "Onay zaman aşımına uğradı", ui("Onay zaman aşımına uğradı"),
            "Model zamanında başlamadı. Ayarlardan bekleme süresini artırabilirsiniz.",
            ui("Model zamanında başlamadı. Ayarlardan bekleme süresini artırabilirsiniz."),
        }
        if self.property("error") != error:
            self.setProperty("error", error)
            self.style().unpolish(self)
            self.style().polish(self)

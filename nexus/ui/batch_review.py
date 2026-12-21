"""Review and approve replacements without accepting model-provided paths."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QTextFormat
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from nexus.core.batch_edits import Change, Outcome, apply_batch, undo_batch
from nexus.core.memory import MemoryManager
from nexus.tools.files import FileService
from nexus.ui.i18n import LocalDialog, ui


def _confirm(parent: QWidget, title: str, paths: list[str]) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(ui(title))
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(ui(title) + "\n\n" + "\n".join(paths))
    box.setIcon(QMessageBox.Icon.Warning)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    return box.exec() == QMessageBox.StandardButton.Yes


def approved(parent: QWidget, paths: list[str], title: str) -> bool:
    for path in paths:
        if FileService._is_sensitive_path(path) and not _confirm(parent, "⚠️ HASSAS DOSYA", [path]):
            return False
    return bool(paths) and _confirm(parent, title, paths)


def report(parent: QWidget, result: Outcome) -> None:
    title = ui({
        "conflict": "Çakışma. Güncel dosyaları ve yedekleri kontrol edin.",
        "saved": "Dosya kaydedildi",
        "failed": "İşlem başarısız. Değişiklikler uygulanmadı veya geri alındı.",
        "partial": "İşlem yarım kaldı. Dosya geçmişinde kalanları kontrol edin.",
        "undone": "Geri alındı",
    }[result.status])
    box = QMessageBox(parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setWindowTitle(ui("Dosya değişiklik geçmişi"))
    box.setText(title + "\n\n" + "\n".join(result.paths))
    box.setIcon(QMessageBox.Icon.Information if result.status in ("saved", "undone")
                else QMessageBox.Icon.Warning)
    box.exec()


def restore_group(parent: QWidget, memory: MemoryManager, group: str) -> bool:
    records = memory.repository.batch_records(group)
    paths = [r["target_path"] for r in records]
    if not approved(parent, paths, "Grubu geri al"):
        return False
    try:
        result = undo_batch(memory, group, {r["id"] for r in records})
    except sqlite3.Error:
        result = Outcome("partial", tuple(paths))
    report(parent, result)
    return True


class BatchReviewDialog(LocalDialog):
    def __init__(self, memory: MemoryManager, changes: list[Change], parent: QWidget) -> None:
        super().__init__(parent)
        self.memory = memory
        self.changes = tuple(changes)
        self.setWindowTitle("Nexus")
        self.resize(970, 590)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        layout.addWidget(QLabel("Dosya değişikliklerini incele", objectName="dialogTitle"))
        hint = QLabel("Yalnızca işaretli dosyaların üzerine yazılır. Grubu dosya geçmişinden geri alabilirsiniz.",
                      objectName="description")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.splitter = QSplitter()
        self.splitter.setChildrenCollapsible(False)
        self.files = QListWidget(objectName="reviewFiles")
        self.files.setAccessibleName("Dosya değişikliklerini incele")
        self.files.setMinimumWidth(166)
        self.splitter.addWidget(self.files)
        self.tabs = QTabWidget()
        self.compare = QPlainTextEdit()
        self.full = QPlainTextEdit()
        for pane, label in [(self.compare, "Değişiklik farkı"), (self.full, "Yeni içerik")]:
            pane.setReadOnly(True)
            pane.setTabChangesFocus(True)
            pane.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            pane.setAccessibleName(label)
            pane.setStyleSheet("QPlainTextEdit {font-family: Consolas; font-size: 14px; padding: 10px;}")
            self.tabs.addTab(pane, label)
        self.splitter.addWidget(self.tabs)
        self.splitter.setSizes([252, 660])
        layout.addWidget(self.splitter, 1)
        self.diffs = [c.diff() for c in changes]
        for change, lines in zip(changes, self.diffs, strict=True):
            path = Path(change.source.path)
            plus = sum(line.startswith("+") for line in lines)
            minus = sum(line.startswith("-") for line in lines)
            item = QListWidgetItem(f"{path.name}\n{path.parent.name}    ·    +{plus}   −{minus}")
            item.setToolTip(str(path))
            item.setCheckState(Qt.CheckState.Unchecked)
            self.files.addItem(item)
        row = QHBoxLayout()
        self.count = QLabel()
        row.addWidget(self.count, 1)
        cancel = QPushButton("Vazgeç")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.apply = QPushButton("Seçilenleri uygula", objectName="primaryButton")
        self.apply.setAutoDefault(False)
        self.apply.clicked.connect(self.save)
        row.addWidget(self.apply)
        layout.addLayout(row)
        self.files.currentRowChanged.connect(self.display)
        self.files.itemChanged.connect(self.sync)
        self.files.setCurrentRow(0)
        self.files.setFocus()
        self.sync()

    def selected(self) -> list[Change]:
        return [c for i, c in enumerate(self.changes)
                if self.files.item(i).checkState() == Qt.CheckState.Checked]

    def sync(self) -> None:
        count = len(self.selected())
        self.count.setText(f"{ui('Seçilen')}    {count} / {len(self.changes)}")
        self.apply.setEnabled(count > 0)

    def display(self, index: int) -> None:
        if index < 0:
            return
        self.full.setPlainText(self.changes[index].proposed)
        lines = self.diffs[index]
        self.compare.setPlainText("\n".join(lines))
        dark = self.memory.config.THEME != "claude_light"
        colors = {"+": ("#163b30", "#e0f4e8"), "-": ("#482928", "#ffe5e4"),
                  "@": ("#303033", "#edeef2")}
        selections = []
        for i, line in enumerate(lines):
            if line[:1] in colors:
                part = QTextEdit.ExtraSelection()
                part.cursor = self.compare.textCursor()
                part.cursor.setPosition(self.compare.document().findBlockByNumber(i).position())
                part.format.setBackground(QColor(colors[line[0]][0 if dark else 1]))
                part.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                selections.append(part)
        self.compare.setExtraSelections(selections)

    def save(self) -> None:
        selected = self.selected()
        paths = [item.source.path for item in selected]
        if not approved(self, paths, "Dosyanın üzerine yazılsın mı?"):
            return
        self.apply.setEnabled(False)
        try:
            result = apply_batch(self.memory, selected)
        except sqlite3.Error:
            result = Outcome("partial", tuple(paths))
        report(self, result)
        if result.status == "saved":
            self.accept()
        else:
            self.reject()

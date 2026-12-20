"""Seçili konuşmanın gerçek araç kayıtları ve kod çıktıları."""

from __future__ import annotations

from PyQt6.QtCore import QSignalBlocker, Qt
from PyQt6.QtGui import QResizeEvent
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class ReadingArea(QWidget):
    def __init__(self, chat: QWidget, toggle: QPushButton) -> None:
        super().__init__()
        self.toggle = toggle
        self.toggle.setCheckable(True)
        self.toggle.setChecked(True)
        self.toggle.toggled.connect(self._fit)
        self.entries: list[tuple[str, str]] = []
        self.conversation: str | None = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        column = QHBoxLayout()
        column.addStretch()
        column.addWidget(chat, 100)
        column.addStretch()
        row.addLayout(column, 1)
        self.panel = QFrame()
        self.panel.setObjectName("inspection")
        self.panel.setFixedWidth(242)
        pane = QVBoxLayout(self.panel)
        pane.setContentsMargins(14, 10, 6, 10)
        pane.setSpacing(9)
        head = QHBoxLayout()
        title = QLabel("İnceleme")
        title.setObjectName("sectionTitle")
        head.addWidget(title, 1)
        close = QPushButton("×")
        close.setAccessibleName("Kapat")
        close.setToolTip("Kapat")
        close.setObjectName("utilityButton")
        close.setFixedSize(28, 28)
        close.clicked.connect(self._close)
        head.addWidget(close)
        pane.addLayout(head)
        self.selector = QComboBox()
        self.selector.setAccessibleName("İnceleme")
        self.selector.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        pane.addWidget(self.selector)
        self.detail = QPlainTextEdit()
        self.detail.setAccessibleName("İnceleme")
        self.detail.setReadOnly(True)
        self.detail.setTabChangesFocus(True)
        self.detail.setObjectName("inspectionText")
        pane.addWidget(self.detail, 1)
        self.selector.currentIndexChanged.connect(self._select)
        row.addWidget(self.panel)
        self._fit()

    def _close(self) -> None:
        self.toggle.setChecked(False)
        self.toggle.setFocus(Qt.FocusReason.OtherFocusReason)

    def _select(self, index: int) -> None:
        self.detail.setPlainText(self.entries[index][1] if 0 <= index < len(self.entries) else "")

    def update_entries(self, conversation: str | None, entries: list[tuple[str, str]]) -> None:
        if conversation == self.conversation and entries == self.entries:
            return
        index = self.selector.currentIndex()
        previous = self.entries[index] if conversation == self.conversation and index >= 0 else None
        self.conversation, self.entries = conversation, entries
        with QSignalBlocker(self.selector):
            self.selector.clear()
            self.selector.addItems([name for name, _ in entries])
            selected = entries.index(previous) if previous in entries else len(entries) - 1
            self.selector.setCurrentIndex(selected)
        self._select(selected)
        self._fit()

    def _fit(self) -> None:
        available = bool(self.entries) and self.width() >= 800
        self.toggle.setVisible(available)
        self.panel.setVisible(available and self.toggle.isChecked())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

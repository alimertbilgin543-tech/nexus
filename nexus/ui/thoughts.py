"""Akış sırasında metin seçimini ve kullanıcının kaydırma konumunu koru."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import QPushButton, QSizePolicy, QTextEdit, QVBoxLayout, QWidget

from nexus.ui.i18n import ui


class ThoughtPanel(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("thoughtPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 5)
        layout.setSpacing(4)
        self.toggle = QPushButton()
        self.toggle.setObjectName("navButton")
        self.toggle.setCheckable(True)
        self.view = QTextEdit()
        self.view.setObjectName("thinkingBox")
        self.view.setReadOnly(True)
        self.view.setFixedHeight(112)
        layout.addWidget(self.toggle)
        layout.addWidget(self.view)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self.flush)
        self._pending: list[str] = []
        self._active = False
        self.toggle.toggled.connect(self.refresh_header)
        self.clear()

    def refresh_header(self) -> None:
        expanded = self.toggle.isChecked()
        self.view.setVisible(expanded)
        title = "Düşünüyor…" if self._active else "Düşünce süreci"
        self.toggle.setText(("▾  " if expanded else "▸  ") + ui(title))
        if expanded:
            self.flush()

    def clear(self) -> None:
        self._timer.stop()
        self._pending.clear()
        self._active = False
        self.view.clear()
        self.hide()

    def append_thought(self, text: str) -> None:
        if not text:
            return
        if not self._active:
            self.clear()
            self._active = True
            self.show()
            self.toggle.setChecked(True)
            self.refresh_header()
        self._pending.append(text)
        if self.toggle.isChecked() and not self._timer.isActive():
            self._timer.start()

    def flush(self) -> None:
        self._timer.stop()
        if not self._pending:
            return
        bar = self.view.verticalScrollBar()
        follow = bar.maximum() - bar.value() <= 16
        cursor = QTextCursor(self.view.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText("".join(self._pending))
        self._pending.clear()
        if follow:
            bar.setValue(bar.maximum())

    def finish(self) -> None:
        if self._active:
            self.flush()
            self._active = False
            self.toggle.setChecked(False)
            self.refresh_header()

    def restore(self, text: str, active: bool) -> None:
        self.clear()
        self.append_thought(text)
        if not active:
            self.finish()

"""Boş sohbetteki başlangıç eylemleri."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class Cover(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("emptyActions")
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        self.mark = QLabel()
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.mark)
        title = QLabel("Nereden başlayalım?")
        title.setObjectName("coverTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(title)
        self._actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._actions.setSpacing(6)
        body.addLayout(self._actions)
        body.setAlignment(self._actions, Qt.AlignmentFlag.AlignHCenter)

    def add_action(self, button: QPushButton, shortcut: str) -> None:
        button.setToolTip(f"{button.text()}  ·  {shortcut}")
        button.setMinimumHeight(32)
        self._actions.addWidget(button)

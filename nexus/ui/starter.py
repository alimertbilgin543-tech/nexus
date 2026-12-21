"""Guided first requests. Users review the draft in the normal composer."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from nexus.tools.files import FileService
from nexus.ui.catalog import note
from nexus.ui.i18n import LocalDialog, ui

TASKS = {
    "review": ("Kodumu incele", "Hataları ve eksik testleri önem sırasıyla açıkla."),
    "summary": ("PDF’imi özetle", "Ana fikri ve önemli bulguları beş maddede özetle."),
    "edit": ("Dosyamı düzenle", "Hataları düzelt ve ilgisiz satırları koru."),
}


class StarterDialog(LocalDialog):
    def __init__(self, parent: QWidget, roots: list[str], extensions: set[str]) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nexus")
        self.resize(630, 435)
        self.paths: list[str] = []
        self.roots = list(roots)
        self.extensions = extensions - {".pdf"}
        body = QVBoxLayout(self)
        body.setContentsMargins(24, 20, 24, 20)
        body.setSpacing(12)
        body.addWidget(QLabel("Başlangıç akışları", objectName="dialogTitle"))
        self.task = QTabBar()
        self.task.setAccessibleName("Başlangıç akışları")
        for key, (name, _) in TASKS.items():
            self.task.setTabData(self.task.addTab(ui(name)), key)
        body.addWidget(self.task)
        row = QHBoxLayout()
        self.choose = QPushButton("Dosya ekle")
        self.choose.clicked.connect(self.pick)
        row.addWidget(self.choose)
        self.names = note()
        row.addWidget(self.names, 1)
        body.addLayout(row)
        body.addWidget(QLabel("Örnek istem", objectName="settingsPageTitle"))
        self.prompt = QPlainTextEdit()
        self.prompt.setAccessibleName("Örnek istem")
        self.prompt.setTabChangesFocus(True)
        body.addWidget(self.prompt, 1)
        body.addWidget(note("Taslağı kontrol edin. Gönder’e basana kadar hiçbir şey gönderilmez."))
        actions = QHBoxLayout()
        actions.addStretch()
        close = QPushButton("Vazgeç")
        close.clicked.connect(self.reject)
        actions.addWidget(close)
        self.prepare = QPushButton("Taslağı hazırla", objectName="primaryButton")
        self.prepare.clicked.connect(self.accept)
        actions.addWidget(self.prepare)
        body.addLayout(actions)
        self.task.currentChanged.connect(self.reset_task)
        self.prompt.textChanged.connect(self.sync)
        self.reset_task()

    def mode(self) -> str:
        return str(self.task.tabData(self.task.currentIndex()))

    def reset_task(self) -> None:
        self.paths = []
        self.names.setText("PDF" if self.mode() == "summary" else "TXT, MD, PY, JS, JSON …")
        self.prompt.setPlainText(ui(TASKS[self.mode()][1]))
        self.sync()

    def sync(self) -> None:
        self.prepare.setEnabled(bool(self.paths and self.prompt.toPlainText().strip()))

    def pick(self) -> None:
        allowed = {".pdf"} if self.mode() == "summary" else self.extensions
        pattern = " ".join("*" + suffix for suffix in sorted(allowed))
        paths, _ = QFileDialog.getOpenFileNames(
            self, ui("Dosya ekle"), self.roots[0], f"{ui(TASKS[self.mode()][0])} ({pattern})",
        )
        if not paths:
            return
        self.paths = []
        for path in paths:
            resolved = FileService.resolve_user_path(path, self.roots)
            if not resolved or Path(resolved).suffix.lower() not in allowed or not Path(resolved).is_file():
                self.paths.clear()
                self.names.setText(ui("Dosya izinli çalışma alanlarından birinin içinde bir konuma kaydedilmelidir."))
                self.sync()
                return
            if resolved not in self.paths:
                self.paths.append(resolved)
        self.names.setText(", ".join(Path(path).name for path in self.paths))
        self.sync()

"""Local inventory, setup and the opt-in Ollama catalogue."""

from __future__ import annotations

from pathlib import Path

import httpx
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QCloseEvent, QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nexus.core.benchmark import LOCAL_URL
from nexus.core.catalog import (
    CATALOG,
    DOWNLOAD_URL,
    LIBRARY,
    Inventory,
    PullFailure,
    inspect_local,
    local_endpoint,
    pull,
    ram_hint,
)
from nexus.ui.async_job import AsyncJob
from nexus.ui.i18n import LocalDialog, ui


class LibraryJob(AsyncJob):
    def __init__(self, tag: str) -> None:
        super().__init__()
        self.tag = tag

    async def execute(self) -> None:
        async with httpx.AsyncClient(base_url=LOCAL_URL, trust_env=False, follow_redirects=False) as client:
            if self.tag:
                try:
                    await pull(client, self.tag, lambda n, total: self.update.emit("bytes", (n, total)))
                except PullFailure as exc:
                    self.update.emit("error", str(exc))
                    return
            self.update.emit("inventory", await inspect_local(client))


def note(text: str = "") -> QLabel:
    label = QLabel(text, objectName="description")
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def size(value: int | None) -> str:
    return ui("Bilinmiyor") if value is None else f"{value / 1e9:.1f} GB"


def help_text(info: Inventory) -> str:
    if not info.online:
        return ui("Ollama uygulamasını açıp bağlantıyı yenileyin." if info.found
                  else "Ollama algılanamadı. Resmi yükleyiciyi kullanıp uygulamayı açın.")
    if not info.models:
        return ui("Yerel model bulunamadı")
    return ui("Ollama bağlı")


class LocalLibraryDialog(LocalDialog):
    def __init__(self, parent: QWidget, title: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nexus   /   Ollama")
        self.info: Inventory | None = None
        self.worker: LibraryJob | None = None
        self.closing = False
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(24, 20, 24, 20)
        self.body.setSpacing(13)
        header = QHBoxLayout()
        header.addWidget(QLabel(title, objectName="dialogTitle"), 1)
        self.refresh = QPushButton("Yenile")
        self.refresh.clicked.connect(lambda: self.launch())
        header.addWidget(self.refresh)
        self.body.addLayout(header)
        self.status = note()
        self.body.addWidget(self.status)
        self.install = QPushButton("ollama.com/download/windows   ↗")
        self.install.setAccessibleName("ollama.com/download/windows")
        self.install.setToolTip(DOWNLOAD_URL)
        self.install.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DOWNLOAD_URL)))
        self.install.hide()
        self.body.addWidget(self.install, alignment=Qt.AlignmentFlag.AlignLeft)

    def launch(self, tag: str = "") -> None:
        if self.worker:
            return
        self.status.setText(tag + " …" if tag else ui("Bağlantı denetleniyor…"))
        self.worker = LibraryJob(tag)
        self.worker.update.connect(self.receive)
        self.worker.finished.connect(self.finish)
        self.refresh.setEnabled(False)
        self.sync()
        self.worker.start()

    def receive(self, kind: str, value: object) -> None:
        if not self.worker or self.worker.stopped.is_set():
            return
        if isinstance(value, Inventory):
            self.info = value
            self.install.setVisible(not value.online)
            self.status.setText(help_text(value))
            self.populate(value)
        elif kind == "error":
            self.status.setText(ui(str(value)))
        else:
            self.status.setText(ui("Bağlantıyı kontrol edip yeniden deneyin."))

    def finish(self) -> None:
        worker, self.worker = self.worker, None
        worker.wait()
        if worker.stopped.is_set():
            self.status.setText(ui("İptal edildi"))
        worker.deleteLater()
        self.refresh.setEnabled(True)
        self.sync()
        if self.closing:
            super().reject()

    def reject(self) -> None:
        if self.worker:
            self.closing = True
            self.worker.cancel()
        else:
            super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.worker:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)


class StoreDialog(LocalLibraryDialog):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, "Model mağazası")
        self.resize(950, 525)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Model ara")
        self.search.setAccessibleName("Model ara")
        self.group = QComboBox()
        self.group.setAccessibleName("Model")
        self.group.addItem("Ollama", "")
        self.group.addItem(ui("Kurulu"), "installed")
        for family in dict.fromkeys(m.tag.split(":")[0] for m in CATALOG):
            self.group.addItem(family, family)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.group)
        self.body.addLayout(filters)
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName("Model mağazası")
        self.table.setHorizontalHeaderLabels([ui("Model"), ui("Boyut"), ui("Açıklama"),
                                              ui("RAM tahmini"), ui("Durum")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(37)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.setStyleSheet("QTableWidget::item { padding: 0 8px; }")
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        head.setMinimumSectionSize(90)
        head.setStretchLastSection(True)
        self.body.addWidget(self.table, 1)
        self.capacity = note()
        self.body.addWidget(self.capacity)
        self.progress = QProgressBar()
        self.progress.setAccessibleName("İndirme")
        self.body.addWidget(self.progress)
        actions = QHBoxLayout()
        self.source = QPushButton("ollama.com   ↗")
        self.source.clicked.connect(self.open_source)
        actions.addWidget(self.source)
        actions.addStretch()
        self.close_button = QPushButton("Kapat")
        self.close_button.clicked.connect(self.reject)
        actions.addWidget(self.close_button)
        self.stop = QPushButton("Durdur", objectName="dangerButton")
        self.stop.clicked.connect(self.stop_pull)
        actions.addWidget(self.stop)
        self.download = QPushButton("İndir", objectName="primaryButton")
        self.download.clicked.connect(self.confirm)
        actions.addWidget(self.download)
        self.body.addLayout(actions)
        self.search.textChanged.connect(self.render)
        self.group.currentIndexChanged.connect(self.render)
        self.table.itemSelectionChanged.connect(self.sync)
        self.search.setFocus()
        self.launch()

    def tag(self) -> str:
        item = self.table.item(self.table.currentRow(), 0)
        return item.text() if item and item.isSelected() else ""

    def populate(self, info: Inventory) -> None:
        self.capacity.setText(f"{ui('Boş disk')} ≈ {size(info.disk)}     ·     RAM ≈ {size(info.ram)}"
                              f"     ·     {ui('Tahmin, boş RAM ve model boyutuna dayanır.')}")
        self.render()

    def render(self) -> None:
        if not self.info:
            return
        query = self.search.text().casefold().strip()
        group = self.group.currentData()
        previous = self.tag()
        self.table.setRowCount(0)
        pick = 0
        for tag in dict.fromkeys([*LIBRARY, *self.info.models]):
            installed = tag in self.info.models
            spec = LIBRARY.get(tag)
            summary = ui(spec.description) if spec else "—"
            if group == "installed" and not installed:
                continue
            if group not in ("", "installed") and tag.partition(":")[0] != group:
                continue
            if query not in f"{tag} {summary}".casefold():
                continue
            actual = self.info.models.get(tag)
            weight = actual or (spec.mb * 1_000_000 if spec else 0)
            display = size(actual or None) if not spec else spec.size
            if actual:
                display = f"{actual / 1e6:.0f} MB" if actual < 1e9 else size(actual)
            i = self.table.rowCount()
            self.table.insertRow(i)
            if tag == previous:
                pick = i
            for j, value in enumerate((tag, display, summary, ui(ram_hint(weight, self.info.ram)),
                                       ui("Kurulu") if installed else "—")):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                self.table.setItem(i, j, cell)
        for index, minimum in enumerate([208, 105, 235, 190, 100]):
            self.table.resizeColumnToContents(index)
            width = self.table.columnWidth(index)
            self.table.setColumnWidth(index, max(minimum, min(390, width + 18)))
        if self.table.rowCount():
            self.table.setCurrentCell(pick, 0)
        self.sync()

    def sync(self) -> None:
        tag = self.tag()
        active = self.worker is not None
        pulling = bool(active and self.worker.tag)
        self.progress.setVisible(pulling)
        self.stop.setVisible(pulling)
        self.download.setVisible(not pulling)
        self.source.setEnabled(not active and tag in LIBRARY)
        self.download.setEnabled(bool(not active and self.info and self.info.online
                                      and tag in LIBRARY and tag not in self.info.models))
        for control in (self.search, self.group, self.table):
            control.setEnabled(not active)

    def open_source(self) -> None:
        if self.tag() in LIBRARY:
            QDesktopServices.openUrl(QUrl(LIBRARY[self.tag()].url))

    def confirm(self) -> None:
        spec = LIBRARY.get(self.tag())
        if not spec or not self.download.isEnabled():
            return
        details = (f"{spec.tag}    ≈ {spec.size}\n{ui('Boş disk')} ≈ {size(self.info.disk)}\n\n"
                   + ui("Ollama bu modeli internetten indirip diske kaydedecek. Devam edilsin mi?"))
        if QMessageBox.question(self, ui("İndir"), details,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.progress.setRange(0, 0)
            self.stop.setEnabled(True)
            self.launch(spec.tag)

    def stop_pull(self) -> None:
        if self.worker:
            self.stop.setEnabled(False)
            self.worker.cancel()

    def receive(self, kind: str, value: object) -> None:
        if not self.worker or self.worker.stopped.is_set():
            return
        if kind == "bytes" and isinstance(value, tuple):
            done, total = value
            self.progress.setRange(0, 100 if total else 0)
            if total:
                self.progress.setValue(int(100 * done / total))
                self.status.setText(f"{self.worker.tag}    ·    {ui('Katman')}    {done/1e6:.1f} / {total/1e6:.1f} MB")
            return
        super().receive(kind, value)
        if isinstance(value, Inventory) and self.worker.tag:
            tag = self.worker.tag
            state = ui("Tamamlandı") if tag in value.models else ui("Model bulunamadı")
            self.status.setText(f"{tag}    ·    {state}")


class SetupDialog(LocalLibraryDialog):
    def __init__(self, parent: QWidget, selected: str, roots: list[str]) -> None:
        super().__init__(parent, "Nexus ilk kurulumu")
        self.resize(660, 435)
        self.current = selected
        self.folder = ""
        self.body.addWidget(QLabel("01     Ollama    /    127.0.0.1:11434", objectName="settingsPageTitle"))
        self.service = note()
        self.body.addWidget(self.service)
        self.body.addWidget(QLabel("02     " + ui("Model seçin"), objectName="settingsPageTitle"))
        models = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.setAccessibleName("Model seçin")
        self.combo.currentIndexChanged.connect(self.sync)
        self.combo.setMinimumContentsLength(12)
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        models.addWidget(self.combo, 1)
        self.store = QPushButton("Model mağazası")
        self.store.clicked.connect(self.open_store)
        models.addWidget(self.store)
        self.body.addLayout(models)
        self.body.addWidget(QLabel("03     " + ui("Dosya erişimi"), objectName="settingsPageTitle"))
        self.permission = note(ui("Klasör seçimi isteğe bağlıdır."))
        self.body.addWidget(self.permission)
        self.choose = QPushButton("Klasör seç")
        self.choose.clicked.connect(self.pick)
        self.choose.setVisible(not roots)
        if roots:
            self.permission.setText(ui("Hazır") + "    ·    " + Path(roots[0]).name)
        self.body.addWidget(self.choose, alignment=Qt.AlignmentFlag.AlignLeft)
        self.body.addStretch()
        controls = QHBoxLayout()
        controls.addStretch()
        skip = QPushButton("Atla")
        skip.clicked.connect(self.reject)
        controls.addWidget(skip)
        self.use = QPushButton("Modeli kullan", objectName="primaryButton")
        self.use.clicked.connect(self.accept)
        controls.addWidget(self.use)
        self.body.addLayout(controls)
        self.launch()

    def pick(self) -> None:
        path = QFileDialog.getExistingDirectory(self, ui("Nexus çalışma alanı seçin"), str(Path.home()))
        if path:
            self.folder = path
            self.permission.setText(path)

    def open_store(self) -> None:
        self.current = self.combo.currentText()
        dialog = StoreDialog(self)
        dialog.exec()
        dialog.deleteLater()
        self.launch()

    def populate(self, info: Inventory) -> None:
        self.combo.clear()
        self.combo.addItems(sorted(tag for tag in info.models if not tag.startswith("openai:")))
        if self.current in info.models:
            self.combo.setCurrentText(self.current)
        elif self.combo.count() > 1:
            self.combo.setCurrentIndex(-1)
            self.combo.setPlaceholderText(ui("Model seçin"))
        found = ui("Kurulu" if info.found else "Bilinmiyor")
        connection = ui("Ollama bağlı" if info.online else "Ollama bağlantısı yok")
        self.service.setText(f"{found}    ·    {connection}    ·    {ui('Model')}  {len(info.models)}")
        if info.online and info.models:
            self.status.setText(ui("Yerel model bağlantısını hazırlayın"))
        if not local_endpoint():
            self.status.setText("OLLAMA_HOST    ·    " + ui("Yerel adres gerekli"))

    def sync(self) -> None:
        idle = self.worker is None
        self.store.setEnabled(idle)
        self.combo.setEnabled(idle and bool(self.combo.count()))
        self.use.setEnabled(idle and local_endpoint() and self.combo.currentIndex() >= 0)

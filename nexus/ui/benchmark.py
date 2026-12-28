"""Sequential, cancellable benchmarks on the machine running Nexus."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from nexus.core.benchmark import DEFAULT_PROMPT, OPTIONS, Measurement, compare
from nexus.ui.async_job import AsyncJob
from nexus.ui.i18n import LocalDialog, ui


class BenchmarkWorker(AsyncJob):
    def __init__(self, models: dict[str, str], prompt: str, timeout: int) -> None:
        super().__init__()
        self.models = models.copy()
        self.prompt = prompt
        self.timeout = timeout

    async def execute(self) -> None:
        await compare(self.models, self.prompt, self.timeout, self.update.emit)


class BenchmarkDialog(LocalDialog):
    def __init__(self, parent: QWidget, timeout: int) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ollama")
        self.resize(960, 548)
        self.timeout = timeout
        self.worker: BenchmarkWorker | None = None
        self._closing = False
        self._models: dict[str, str] = {}
        self._rows: dict[str, int] = {}
        self._current = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(QLabel("Model karşılaştırması", objectName="dialogTitle"), 1)
        self.refresh = QPushButton("Yenile")
        self.refresh.clicked.connect(self.discover)
        self.placement = QPushButton("A/B · " + ui("Akıllı bellek"))
        self.placement.clicked.connect(self.open_memory)
        header.addWidget(self.placement)
        header.addWidget(self.refresh)
        layout.addLayout(header)
        spec = "    ·    ".join(f"{key}  {value}" for key, value in OPTIONS.items())
        settings = QLabel(f"127.0.0.1    /    Ollama    ·    {spec}    ·    {timeout} s", objectName="description")
        settings.setWordWrap(True)
        layout.addWidget(settings)
        self.prompt = QPlainTextEdit(DEFAULT_PROMPT)
        self.prompt.setAccessibleName("İstem")
        self.prompt.setMaximumHeight(74)
        self.prompt.setTabChangesFocus(True)
        layout.addWidget(self.prompt)
        self.table = QTableWidget(0, 7, objectName="modelComparison")
        self.table.setAccessibleName("Model karşılaştırması")
        self.table.setHorizontalHeaderLabels([
            ui("Model"), ui("İlk çıktı"), "tok/s", ui("Toplam süre"), "VRAM", ui("Sistem RAM’i · ilk çıktı"), ui("Durum"),
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(42)
        head = self.table.horizontalHeader()
        head.setMinimumSectionSize(86)
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 218)
        head.setStretchLastSection(True)
        self.table.setWordWrap(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        layout.addWidget(self.table, 1)
        note = QLabel(ui("Yükleme süreye dahildir. VRAM model payıdır. Çizgi, veri yok demektir."),
                      objectName="description")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        self.progress.setAccessibleName("Durum")
        layout.addWidget(self.progress)
        row = QHBoxLayout()
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        close = QPushButton("Kapat")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        self.stop = QPushButton("Durdur", objectName="dangerButton")
        self.stop.clicked.connect(self.cancel)
        row.addWidget(self.stop)
        self.start = QPushButton("Karşılaştır", objectName="primaryButton")
        self.start.clicked.connect(self.run_selected)
        row.addWidget(self.start)
        layout.addLayout(row)
        self.prompt.textChanged.connect(self._prompt_changed)
        self.table.itemChanged.connect(lambda item: self.sync() if item.column() == 0 else None)
        self.discover()

    def open_memory(self) -> None:
        from nexus.ui.memory_plan import MemoryDialog

        selected = self._selected()
        if self.worker or len(selected) != 1:
            return
        name = next(iter(selected))
        config = getattr(getattr(self.parent(), "_agent", None), "config", None)
        dialog = MemoryDialog(
            self, name, getattr(config, "NUM_CTX", OPTIONS["num_ctx"]), self.timeout,
            getattr(config, "MEMORY_PLANS", {}).get(name), self.prompt.toPlainText(), preview=True,
        )
        dialog.exec()
        dialog.deleteLater()

    def discover(self) -> None:
        if self.worker is None:
            self._models.clear()
            self._populate({}, False)
            self._launch({})

    def _populate(self, models: dict[str, str], checked: bool) -> None:
        self.table.blockSignals(True)
        self.table.clearContents()
        self.table.setRowCount(len(models))
        self._rows = {name: i for i, name in enumerate(models)}
        for model, i in self._rows.items():
            item = QTableWidgetItem(model)
            item.setToolTip(model)
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.table.setItem(i, 0, item)
            self._show_row(model, "—")
        self.table.blockSignals(False)

    def _show_row(self, model: str, state: str, result: Measurement | None = None) -> None:
        values = ["—"] * 5
        if result:
            locale = self.locale()
            values[0] = locale.toString(result.first, "f", 3) + " s"
            if result.speed is not None:
                values[1] = locale.toString(result.speed, "f", 2)
            values[2] = locale.toString(result.elapsed, "f", 3) + " s"
            if result.ram_used is not None:
                values[4] = locale.toString(result.ram_used / (1024**2), "f", 0) + " MiB"
            if result.vram is not None:
                values[3] = locale.toString(result.vram / (1024**2), "f", 0) + " MiB"
        for col, value in enumerate([*values, state], 1):
            cell = QTableWidgetItem(value)
            cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(self._rows[model], col, cell)

    def _selected(self) -> dict[str, str]:
        return {name: self._models[name] for name, i in self._rows.items()
                if self.table.item(i, 0).checkState() == Qt.CheckState.Checked}

    def _prompt_changed(self) -> None:
        if self.worker is None and self._rows:
            for model in self._rows:
                self._show_row(model, "—")
            self.status.setText(ui("Model seçin"))
        self.sync()

    def sync(self) -> None:
        idle = self.worker is None
        self.placement.setEnabled(idle and len(self._selected()) == 1 and bool(self.prompt.toPlainText().strip()))
        self.start.setEnabled(idle and bool(self.prompt.toPlainText().strip()) and bool(self._selected()))
        self.start.setVisible(idle)
        self.stop.setVisible(not idle)
        self.refresh.setEnabled(idle)
        self.table.setEnabled(idle)
        self.prompt.setReadOnly(not idle)

    def run_selected(self) -> None:
        models = self._selected()
        if models and self.worker is None and self.prompt.toPlainText().strip():
            self._populate(models, True)
            self._launch(models)

    def _launch(self, models: dict[str, str]) -> None:
        self.progress.setRange(0, len(models))
        self.progress.setValue(0)
        self.progress.show()
        self.status.setText("Ollama …")
        self.stop.setEnabled(True)
        self.worker = BenchmarkWorker(models, self.prompt.toPlainText(), self.timeout)
        self.worker.update.connect(self._update)
        self.worker.finished.connect(self._finished)
        self.sync()
        self.worker.start()

    def _update(self, kind: str, data: object) -> None:
        if not self.worker or self.worker.stopped.is_set():
            return
        if kind == "offline":
            self.status.setText(ui("Ollama bağlantısı kurulamadı"))
        elif kind == "models" and isinstance(data, dict):
            self._models = data
            self._populate(data, False)
            self.status.setText(ui("Model seçin") if data else ui("Yerel model bulunamadı"))
        elif kind == "start":
            self._current = str(data)
            self.status.setText(f"{self.progress.value()+1} / {len(self._rows)}    ·    {data}")
            self._show_row(self._current, "…")
        else:
            if isinstance(data, Measurement):
                self._show_row(data.model, ui("Tamamlandı"), data)
            else:
                self._show_row(str(data), ui("Zaman aşımı" if kind == "timeout" else "Model hatası"))
            self._current = ""
            self.progress.setValue(self.progress.value() + 1)

    def _finished(self) -> None:
        worker, self.worker = self.worker, None
        if worker.stopped.is_set():
            self.status.setText(ui("İptal edildi"))
            if self._current:
                self._show_row(self._current, ui("İptal edildi"))
                self._current = ""
        elif worker.models:
            self.status.setText(f"{self.progress.value()} / {len(self._rows)}    ·    {ui('Tamamlandı')}")
        worker.wait()
        worker.deleteLater()
        self.progress.hide()
        self.sync()
        if self._closing:
            super().reject()

    def cancel(self) -> None:
        if self.worker:
            self.stop.setEnabled(False)
            self.worker.cancel()

    def reject(self) -> None:
        if self.worker:
            self._closing = True
            self.cancel()
        else:
            super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.worker:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)

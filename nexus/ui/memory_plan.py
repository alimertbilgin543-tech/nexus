"""A per-model placement editor. Preferences remain staged until Settings is saved."""

from __future__ import annotations

from dataclasses import asdict
from html import escape

import httpx
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from nexus.core.benchmark import DEFAULT_PROMPT, OPTIONS, Measurement
from nexus.core.memory_compare import compare_plan, failure
from nexus.core.memory_plan import (
    GIB,
    STALE,
    ModelInfo,
    Plan,
    PlanData,
    Resources,
    estimate,
    inspect_local,
)
from nexus.ui.async_job import AsyncJob
from nexus.ui.chrome import Selector, Toggle
from nexus.ui.i18n import LocalDialog, ui

PROFILES = {"auto": "Otomatik", "low": "Düşük VRAM", "fast": "Maksimum performans", "manual": "Elle ayarla"}


def size(value: int | None) -> str:
    return ui("Bilinmiyor") if value is None else f"{value / GIB:.2f} GiB"


def line(text: str = "", style: str = "description") -> QLabel:
    label = QLabel(text, objectName=style)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class MemoryJob(AsyncJob):
    def __init__(self, name: str, run: tuple[ModelInfo, Plan, str, int, int] | None) -> None:
        super().__init__()
        self.name = name
        self.run_args = run

    async def execute(self) -> None:
        try:
            if self.run_args:
                await compare_plan(*self.run_args, self.update.emit)
            else:
                self.update.emit("info", await inspect_local(self.name))
        except (ValueError, TypeError, AttributeError, KeyError, OSError,
                MemoryError, OverflowError, httpx.HTTPError) as exc:
            self.update.emit("failed", failure(exc))


class MemoryDialog(LocalDialog):
    def __init__(
        self, parent: QWidget, model: str, ctx: int, timeout: int, saved: PlanData | None,
        prompt: str = DEFAULT_PROMPT, *, preview: bool = False,
    ) -> None:
        super().__init__(parent)
        self.name, self.timeout, self.prompt = model, timeout, prompt
        self.model: ModelInfo | None = None
        self.hardware: Resources | None = None
        self.worker: MemoryJob | None = None
        self.saved = saved
        self.pending = saved
        self.closing = False
        self.setWindowTitle(ui("Akıllı bellek"))
        self.resize(780, 604)
        self.setMinimumSize(480, 370)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 16)
        outer.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(line(ui("Akıllı bellek"), "dialogTitle"), 1)
        self.refresh = QPushButton(ui("Yenile"))
        self.refresh.clicked.connect(self.discover)
        head.addWidget(self.refresh)
        outer.addLayout(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        pane = QWidget()
        scroll.setWidget(pane)
        outer.addWidget(scroll, 1)
        body = QVBoxLayout(pane)
        body.setContentsMargins(0, 0, 10, 4)
        body.setSpacing(9)
        self.title = line(model, "settingsPageTitle")
        body.addWidget(self.title)
        self.capacity = line()
        body.addWidget(self.capacity)
        self.variants = line()
        body.addWidget(self.variants)
        self.controls = QWidget()
        form = QGridLayout(self.controls)
        form.setContentsMargins(0, 6, 0, 0)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
        self.profile = Selector()
        self.profile.setAccessibleName(ui("Akıllı bellek"))
        for key, caption in PROFILES.items():
            self.profile.addItem(ui(caption), key)
        self.context = QSpinBox()
        self.context.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.context.setKeyboardTracking(False)
        self.context.setRange(1024, 131072)
        self.context.setSingleStep(1024)
        self.context.setValue(ctx)
        self.context.setAccessibleName(ui("Genel bağlam"))
        form.addWidget(line(ui("Bellek profili"), "settingLabel"), 0, 0)
        form.addWidget(self.profile, 1, 0)
        form.addWidget(line(ui("Bağlam" if preview else "Genel bağlam"), "settingLabel"), 0, 1)
        ctx_row = QHBoxLayout()
        ctx_row.setSpacing(5)
        ctx_row.addWidget(self.context, 1)
        for symbol, action in (("−", self.context.stepDown), ("+", self.context.stepUp)):
            step = QPushButton(symbol)
            step.setFixedWidth(32)
            step.setAccessibleName(ui("Bağlam") + " " + symbol)
            step.setAutoRepeat(True)
            step.clicked.connect(action)
            ctx_row.addWidget(step)
        form.addLayout(ctx_row, 1, 1)
        self.layers = QSpinBox()
        self.layers.setAccessibleName(ui("GPU katmanları"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setObjectName("memorySlider")
        self.slider.setAccessibleName(ui("GPU katmanları"))
        self.slider.valueChanged.connect(self.layers.setValue)
        self.layers.valueChanged.connect(self.slider.setValue)
        self.gpu = line(ui("GPU katmanları"), "settingLabel")
        form.addWidget(self.gpu, 2, 0)
        form.addWidget(self.layers, 2, 1)
        form.addWidget(self.slider, 3, 0, 1, 2)
        form.setColumnStretch(0, 3)
        form.setColumnStretch(1, 2)
        body.addWidget(self.controls)
        self.split = line("", "memorySplit")
        self.cache = line()
        self.advice = line()
        body.addWidget(self.split)
        body.addWidget(self.cache)
        body.addWidget(self.advice)
        self.mapping = Toggle(ui("SSD / disk eşlemeye izin ver (mmap)"))
        self.mapping.setAccessibleName(self.mapping.text())
        body.addWidget(self.mapping)
        self.hint = line(ui("Ollama karar verir. Disk okumaları çok yavaş olabilir. RAM gerekir.")
                         + " " + ui("KV türü sunucuya bağlıdır. SSD miktarı ve MoE uzmanları ayrı ayarlanamaz."))
        self.mapping.setAccessibleDescription(self.hint.text())
        body.addWidget(self.hint)
        self.spec = line()
        self.spec.setToolTip("<pre>" + escape(prompt[:500]) + "</pre>")
        self.spec.setAccessibleDescription(prompt)
        body.addWidget(self.spec)
        self.samples = [line("", "memoryResult") for _ in range(2)]
        for sample in self.samples:
            sample.hide()
            body.addWidget(sample)
        body.addStretch()
        self.status = line("", "memoryStatus")
        self.status.setMinimumHeight(18)
        outer.addWidget(self.status)
        footer = QHBoxLayout()
        self.compare = QPushButton("A/B · " + ui("Karşılaştır"))
        self.compare.setToolTip(self.spec.toolTip())
        self.compare.clicked.connect(self.benchmark)
        footer.addWidget(self.compare)
        self.stop = QPushButton(ui("Durdur"), objectName="dangerButton")
        self.stop.clicked.connect(self.cancel)
        footer.addWidget(self.stop)
        footer.addStretch()
        close = QPushButton(ui("Kapat" if preview else "Vazgeç"))
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        self.apply = QPushButton(ui("Ayarları kullan"), objectName="primaryButton")
        self.apply.setAutoDefault(False)
        self.apply.clicked.connect(self.accept)
        self.apply.setVisible(not preview)
        footer.addWidget(self.apply)
        outer.addLayout(footer)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.profile.currentIndexChanged.connect(self.preset)
        self.context.valueChanged.connect(self.preset)
        self.layers.valueChanged.connect(self.render)
        self.mapping.toggled.connect(self.render)
        self.discover()

    def discover(self) -> None:
        if not self.worker:
            if self.model and self.model.supported:
                self.pending = self.data()
            self.model = None
            self.hardware = None
            self.title.setText(self.name)
            for field in (self.capacity, self.variants, self.split, self.cache, self.advice, self.spec):
                field.clear()
            self.launch(None)

    def plan(self) -> Plan:
        mode = self.profile.currentData()
        return Plan(self.model.digest, mode, -1 if mode == "auto" else self.layers.value(),
                    self.mapping.isChecked())

    def data(self) -> PlanData | None:
        if not self.model or not self.model.supported:
            return None
        plan = self.plan()
        return asdict(plan) if plan.options() else None

    def populate(self, model: ModelInfo, hw: Resources) -> None:
        self.hardware = hw
        self.title.setText(f"{model.name}    ·    {model.quant}    ·    {model.arch}"
                           + (f"    ·    MoE × {model.experts}" if model.experts else "")
                           + f"    ·    Ollama {model.version}")
        self.capacity.setText(
            f"{ui('Boş / toplam')}     RAM  {size(hw.ram)} / {size(hw.total_ram)}      "
            f"VRAM  {size(hw.vram)} / {size(hw.total_vram)}      "
            f"{ui('Boş disk')}  {size(hw.disk)}")
        self.variants.setText(ui("Modeller") + "    " + "    ·    ".join(model.variants))
        self.variants.setVisible(len(model.variants) > 1)
        self.layers.setRange(0, model.max_layers)
        self.slider.setRange(0, model.max_layers)
        self.layers.setSuffix(f" / {model.max_layers}")
        self.context.setToolTip(f"{ui('Bağlam')} · {model.context or ui('Bilinmiyor')}")
        saved = Plan(**self.pending) if self.pending else None
        valid = bool(saved and model.supported and saved.digest == model.digest
                     and saved.layers <= model.max_layers)
        self.profile.setCurrentIndex(self.profile.findData(saved.profile if valid else "auto"))
        self.mapping.setChecked(bool(valid and saved.mmap))
        self.model = model
        self.preset()
        if valid and saved.layers >= 0:
            self.layers.setValue(saved.layers)
        if not model.supported:
            self.status.setText(ui("Bu sürümde yalnızca otomatik dağılım doğrulandı."))
        elif saved and not valid:
            self.status.setText(ui(STALE))

    def preset(self) -> None:
        if not self.model:
            return
        info = estimate(self.model, self.hardware, self.context.value())
        mode = self.profile.currentData()
        manual = mode == "manual"
        self.layers.setReadOnly(not manual)
        self.layers.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.slider.setEnabled(manual)
        self.layers.setVisible(mode != "auto")
        self.slider.setVisible(mode != "auto")
        if not manual:
            self.layers.setValue(info.low if mode == "low" else self.model.max_layers
                                 if mode == "fast" else info.suggested or 0)
        self.render()

    def render(self) -> None:
        if not self.model:
            return
        self.clear_samples()
        if self.model.supported:
            self.status.clear()
        plan = self.plan()
        ctx = self.context.value()
        info = estimate(self.model, self.hardware, ctx, plan.layers)
        self.gpu.setText(ui("GPU katmanları") + ("   ·   Ollama" if plan.layers < 0 else
                         f"   ·   CPU {self.model.max_layers - plan.layers}"))
        self.split.setText(
            f"{ui('Ağırlıklar')}  {size(self.model.size)}     KV (F16)  ~{size(info.kv)}     "
            f"{ui('Tampon payı')}  ~{size(info.working)}    Windows  +{size(info.host_reserve)}\n"
            f"{ui('Tahmini dağılım')}    VRAM  ~{size(info.vram)}    RAM  ~{size(info.ram)}"
            + ("   + KV ?" if info.kv is None else ""))
        cache = f"{ui('Sunucu ayarı')}    OLLAMA_KV_CACHE_TYPE    ·    f16 / q8_0 / q4_0"
        if info.kv:
            cache += f"    ·    Q8 ~{size(info.kv // 2)}    ·    Q4 ~{size(info.kv // 4)}"
        self.cache.setText(cache)
        advice = ""
        if info.suggested is not None and self.hardware.ram is not None:
            advice = f"{ui('Öneri')}    GPU {info.low}–{info.suggested}"
        if info.pressure:
            advice = ui("Bellek sınırlı olabilir") + ". " + ui("Daha kısa bağlam veya daha küçük model deneyebilirsiniz.")
        if self.hardware.disk is not None and self.hardware.disk < GIB:
            advice += " " + ui("Disk alanı sınırlı. Eşleme ek kapasite sağlamaz.")
        if self.model.context and ctx > self.model.context:
            advice += f"    ·    {ui('Bağlam')} ≤ {self.model.context}"
        self.advice.setText(advice)
        self.advice.setAccessibleName(advice)
        self.layers.setAccessibleDescription(advice)
        self.spec.setText(f"A/B    {ui('Otomatik')} → {self.profile.currentText()}"
                          + (" + mmap" if plan.mmap else "")
                          + f"     ·     seed {OPTIONS['seed']}    ·    {ctx} / {OPTIONS['num_predict']}    ·    {self.timeout} s"
                          + ("    ·    batch 128" if plan.profile == "low" else ""))
        self.sync()

    def clear_samples(self) -> None:
        for sample in self.samples:
            sample.clear()
            sample.hide()

    def sync(self) -> None:
        idle = self.worker is None
        ready = bool(idle and self.model and self.model.supported)
        self.controls.setEnabled(ready)
        self.mapping.setEnabled(ready)
        self.compare.setEnabled(bool(ready and self.data() and self.prompt.strip()))
        self.apply.setText(ui("Otomatiğe dön" if self.saved and idle and not self.data()
                              else "Ayarları kullan"))
        self.apply.setEnabled(bool(ready or idle and self.saved))
        self.refresh.setEnabled(idle)
        self.stop.setVisible(not idle)
        self.stop.setEnabled(not idle)
        self.compare.setVisible(idle)

    def benchmark(self) -> None:
        if self.worker is None and self.model and self.data():
            self.launch((self.model, self.plan(), self.prompt, self.context.value(), self.timeout))

    def launch(self, run: tuple[ModelInfo, Plan, str, int, int] | None) -> None:
        self.clear_samples()
        self.status.setText("Ollama …")
        self.worker = MemoryJob(self.name, run)
        self.worker.update.connect(self.receive)
        self.worker.finished.connect(self.finished_job)
        self.sync()
        self.worker.start()

    def receive(self, kind: str, data: object) -> None:
        if not self.worker or self.worker.stopped.is_set():
            return
        if kind == "info":
            self.status.clear()
            self.populate(*data)
        elif kind == "start":
            self.status.setText(f"{int(data) + 1} / 2   ·   {ui('Model karşılaştırması')} …")
        elif kind == "sample":
            index, measured = data
            self.show_sample(index, measured)
            if index == 1:
                self.status.setText(ui("Tamamlandı"))
        else:
            self.status.setText(ui(str(data)))

    def show_sample(self, index: int, result: Measurement) -> None:
        rate = f"{result.speed:.2f}" if result.speed is not None else "—"
        sample = self.samples[index]
        sample.setText(f"{'AB'[index]}    {rate} tok/s    ·    {ui('İlk çıktı')} {result.first:.2f} s    ·    "
                       f"{ui('Toplam süre')} {result.elapsed:.2f} s    ·    VRAM {size(result.vram)}"
                       f"    ·    {ui('Sistem RAM’i · ilk çıktı')} {size(result.ram_used)}")
        sample.show()
        if (index == 1 and result.ram_used is not None and self.hardware
                and self.hardware.total_ram and self.model):
            info = estimate(self.model, self.hardware, self.context.value(), self.plan().layers)
            remaining = max(0, self.hardware.total_ram - result.ram_used)
            if remaining < info.host_reserve:
                self.advice.setText(
                    f"{ui('İlk çıktı')}   ·   {ui('Boş / toplam')}   RAM {size(remaining)} / "
                    f"{size(self.hardware.total_ram)}   ·   {ui('Bellek sınırlı olabilir')}. "
                    + ui("Daha kısa bağlam veya daha küçük model deneyebilirsiniz.")
                )
                self.advice.setAccessibleName(self.advice.text())

    def finished_job(self) -> None:
        job, self.worker = self.worker, None
        job.wait()
        if job.stopped.is_set():
            self.status.setText(ui("İptal edildi"))
        job.deleteLater()
        self.sync()
        if self.closing:
            super().reject()

    def accept(self) -> None:
        if not self.worker and self.apply.isEnabled():
            super().accept()

    def cancel(self) -> None:
        if self.worker:
            self.stop.setEnabled(False)
            self.worker.cancel()

    def reject(self) -> None:
        if self.worker:
            self.closing = True
            self.cancel()
        else:
            super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.worker:
            event.ignore()
            self.reject()
        else:
            super().closeEvent(event)

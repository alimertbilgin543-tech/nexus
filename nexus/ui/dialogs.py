from __future__ import annotations

import ast
import datetime
import difflib
import json
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QDate, QObject, Qt, QThreadPool, QTimer, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QColor, QStandardItem, QStandardItemModel, QTextOption
from PyQt6.QtWidgets import (
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from nexus.core.agent import NexusAgent
from nexus.core.edition import VOICE_UNAVAILABLE, is_text_beta
from nexus.core.labels import label, recurrence_label
from nexus.core.languages import LANGUAGES
from nexus.core.model_manager import ModelManager
from nexus.tools.files import FileService
from nexus.ui.chrome import Selector, Toggle
from nexus.ui.i18n import LocalDialog, file_filter, language, localize, ui
from nexus.ui.icons import icon
from nexus.ui.themes import THEMES
from nexus.ui.workers import AuditQueryThread, EmbeddingIndexThread, SystemDiagnosticsThread


class PrivacyDialog(LocalDialog):
    """Yerel veri işlemlerini, mevcut onay adımlarından önce sunar."""

    def __init__(self, parent: QWidget, database: str, note_count: int) -> None:
        super().__init__(parent)
        self.setWindowTitle("Gizlilik ve yerel veriler")
        self.resize(550, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(15)
        heading = QLabel(self.windowTitle())
        heading.setObjectName("dialogTitle")
        layout.addWidget(heading)
        info = QLabel(ui(
            "Sohbetler, hafıza notları, bilgi bankası, planlı görevler ve ayarlar "
            "bu cihazdaki SQLite veritabanında saklanır. Kalıcı not sayısı"
        ) + f": {note_count}")
        info.setWordWrap(True)
        layout.addWidget(info)
        network = QLabel("Web ve hava durumu araçları, uzaktaki modeller, model indirme, çevrimiçi ses ve MCP ağ erişimi kullanabilir.")
        network.setObjectName("description")
        network.setWordWrap(True)
        layout.addWidget(network)
        path = QPlainTextEdit()
        path.setReadOnly(True)
        path.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        path.setPlainText(database)
        path.setMaximumHeight(82)
        layout.addWidget(path)
        warning = QLabel("Silinen veriler geri alınamaz. Önce yerel bir yedek alabilirsiniz.")
        warning.setObjectName("description")
        warning.setWordWrap(True)
        layout.addWidget(warning)
        row = QHBoxLayout()
        self.choice = ""
        for key, caption in (("history", "Sohbet geçmişini sil"), ("notes", "Hafıza notlarını sil")):
            button = QPushButton(caption)
            button.setObjectName("dangerButton")
            button.setAutoDefault(False)
            button.clicked.connect(lambda _, value=key: self._choose(value))
            row.addWidget(button)
        layout.addLayout(row)
        layout.addStretch()
        footer = QHBoxLayout()
        backup = QPushButton("Yerel yedek al")
        backup.clicked.connect(lambda: self._choose("backup"))
        footer.addWidget(backup)
        footer.addStretch()
        close = QPushButton("Kapat")
        close.setDefault(True)
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        layout.addLayout(footer)

    def _choose(self, choice: str) -> None:
        self.choice = choice
        self.accept()


class DeleteDialog(LocalDialog):
    """Kalıcı işlemler için varsayılanı iptal olan, temalı onay."""

    def __init__(self, parent: QWidget, title: str, message: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        self.resize(556, 410)
        box = QVBoxLayout(self)
        box.setContentsMargins(26, 24, 26, 22)
        box.setSpacing(16)
        row = QHBoxLayout()
        symbol = QLabel()
        colors = getattr(parent.window(), "_active_palette", None)
        if colors is None:
            colors = getattr(parent.parentWidget(), "_active_palette", THEMES["codex_dark"])
        symbol.setPixmap(icon("trash", colors["danger"]).pixmap(25, 25))
        row.addWidget(symbol)
        heading = QLabel(title)
        heading.setObjectName("dialogTitle")
        row.addWidget(heading, 1)
        box.addLayout(row)
        body = QPlainTextEdit()
        body.setObjectName("detail")
        body.setReadOnly(True)
        body.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        body.setPlainText(ui(message))
        box.addWidget(body, 1)
        actions = QDialogButtonBox(self)
        reject = actions.addButton("Vazgeç", QDialogButtonBox.ButtonRole.RejectRole)
        remove = QPushButton(title)
        remove.setObjectName("dangerButton")
        actions.addButton(remove, QDialogButtonBox.ButtonRole.AcceptRole)
        remove.setAutoDefault(False)
        reject.setDefault(True)
        reject.setFocus()
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        box.addWidget(actions)

    @classmethod
    def confirm(cls, parent: QWidget, title: str, message: str) -> QMessageBox.StandardButton:
        dialog = cls(parent, title, message)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        return QMessageBox.StandardButton.Yes if accepted else QMessageBox.StandardButton.No


class FileEditPreviewDialog(LocalDialog):
    """Review a proposed file edit and choose its save path before writing."""

    def __init__(
        self,
        source_path: str,
        original_content: str,
        proposed_content: str,
        default_target: str,
        parent: QWidget | None = None,
        allowed_roots: Sequence[str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Dosya değişikliklerini incele")
        self.setMinimumSize(860, 600)
        self.allowed_roots = list(allowed_roots) if allowed_roots is not None else None
        layout = QVBoxLayout(self)

        intro = QLabel(ui(
            f"Kaynak: {source_path}\n"
            "Modelin önerdiği değişiklikleri inceleyin. Yeni içerik sekmesinde düzenleme yapabilir, "
            "kaydetmeden önce hedef yolu değiştirebilirsiniz."
        ))
        intro.setTextFormat(Qt.TextFormat.PlainText)
        intro.setWordWrap(True)
        layout.addWidget(intro)

        tabs = QTabWidget(self)
        self.diff_view = QPlainTextEdit(self)
        self.diff_view.setReadOnly(True)
        self._original_lines = original_content.replace("\r\n", "\n").split("\n") if original_content else []
        tabs.addTab(self.diff_view, "Değişiklik farkı")

        self.content_edit = QPlainTextEdit(self)
        self.content_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.content_edit.setPlainText(proposed_content)
        tabs.addTab(self.content_edit, "Yeni dosya içeriği")
        layout.addWidget(tabs, stretch=1)
        self.review_status = QLabel(self)
        self.review_status.setTextFormat(Qt.TextFormat.PlainText)
        self.review_status.setWordWrap(True)
        layout.addWidget(self.review_status)

        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("Kaydedilecek yol:"))
        self.path_edit = QLineEdit(default_target, self)
        self.path_edit.setObjectName("fileEditTargetPath")
        path_row.addWidget(self.path_edit, stretch=1)
        browse = QPushButton("Gözat…", self)
        browse.clicked.connect(self._browse)
        path_row.addWidget(browse)
        layout.addLayout(path_row)

        self.sensitive_warning = QLabel(self)
        self.sensitive_warning.setWordWrap(True)
        self.path_edit.textChanged.connect(self._update_path_warning)
        layout.addWidget(self.sensitive_warning)
        self._update_path_warning(self.path_edit.text())
        self._review_timer = QTimer(self)
        self._review_timer.setSingleShot(True)
        self._review_timer.setInterval(220)
        self._review_timer.timeout.connect(self._refresh_review)
        self.content_edit.textChanged.connect(self._review_timer.start)
        self.path_edit.textChanged.connect(lambda _path: self._review_timer.start())
        tabs.currentChanged.connect(self._refresh_review)
        self._refresh_review()

        buttons = QDialogButtonBox(self)
        buttons.addButton("Kaydet", QDialogButtonBox.ButtonRole.AcceptRole).setObjectName("primaryButton")
        buttons.addButton("İptal", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def proposed_content(self) -> str:
        return self.content_edit.toPlainText()

    @property
    def target_path(self) -> str:
        return self.path_edit.text().strip()

    def _refresh_review(self) -> None:
        self._review_timer.stop()
        content = self.proposed_content
        lines = content.split("\n") if content else []
        diff = list(difflib.unified_diff(
            self._original_lines, lines, fromfile=ui("Önceki içerik"),
            tofile=ui("Yeni içerik"), lineterm="",
        ))
        self.diff_view.setPlainText("\n".join(diff) or ui("İki dosya arasında fark görünmüyor."))
        added = sum(line.startswith("+") for line in diff[2:])
        removed = sum(line.startswith("-") for line in diff[2:])
        parts = [f"+{added} / −{removed} satır" if diff else "Değişiklik yok"]
        if not content.strip():
            parts.append("Dikkat, dosya boş kaydedilecek.")
        elif len(self._original_lines) >= 10 and len(lines) * 2 < len(self._original_lines):
            parts.append("Dosya yarıdan fazla kısaldı. Eksik bölüm olmadığını kontrol edin.")
        if content.strip() and len(content) <= 100_000:
            suffix = os.path.splitext(self.target_path)[1].casefold()
            try:
                if suffix in {".py", ".pyw"}:
                    ast.parse(content.removeprefix("\ufeff"))
                    parts.append("Python sözdizimi geçerli")
                elif suffix == ".json":
                    json.loads(content.removeprefix("\ufeff"))
                    parts.append("JSON ayrıştırıldı")
            except (SyntaxError, json.JSONDecodeError) as exc:
                parts.append(f"Sözdizimi hatası · Satır {exc.lineno or '?'} · {exc.msg}")
            except (RecursionError, ValueError, OverflowError):
                parts.append("Sözdizimi kontrolü tamamlanamadı.")
        self.review_status.setText("   ·   ".join(ui(part) for part in parts))

    def _browse(self) -> None:
        selected, _filter = QFileDialog.getSaveFileName(
            self, ui("Düzeltilmiş dosyayı kaydet"), self.target_path,
            file_filter("Tüm dosyalar (*.*)"),
        )
        if selected:
            self.path_edit.setText(selected)

    def _update_path_warning(self, path: str) -> None:
        resolved = (
            FileService.resolve_user_path(path, self.allowed_roots) if path.strip() else None
        )
        if resolved and FileService._is_sensitive_path(resolved):
            self.sensitive_warning.setText(
                ui("⚠️ HASSAS DOSYA: Bu konum kimlik bilgisi içerebilir. Kaydetmeden önce yolu dikkatle doğrulayın.")
            )
        elif resolved is None and path.strip():
            self.sensitive_warning.setText(
                ui("Kaydetme yolu izinli çalışma alanlarından birinin içinde olmalıdır.")
            )
        else:
            self.sensitive_warning.setText(ui(""))


class SystemDiagnosticsDialog(LocalDialog):
    """Display live machine checks while probes run in a worker thread."""

    def __init__(self, agent: NexusAgent, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.agent = agent
        self._worker: SystemDiagnosticsThread | None = None
        self._close_when_idle = False
        self.setWindowTitle("Sistem Tanılama")
        self.resize(820, 420)
        layout = QVBoxLayout(self)
        self.status_label = QLabel("Tanılama başlatılıyor…", self)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.results_table = QTableWidget(0, 4, self)
        self.results_table.setHorizontalHeaderLabels((ui("Bileşen"), ui("Durum"), ui("Açıklama"), ui("Çözüm ipucu")))
        self.results_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.results_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.results_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.results_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.results_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.results_table.setWordWrap(True)
        layout.addWidget(self.results_table, stretch=1)
        footer = QHBoxLayout()
        self.refresh_button = QPushButton("Yenile", self)
        self.refresh_button.clicked.connect(self.refresh)
        footer.addWidget(self.refresh_button)
        footer.addStretch(1)
        close_button = QPushButton("Kapat", self)
        close_button.clicked.connect(self.close)
        footer.addWidget(close_button)
        layout.addLayout(footer)
        QTimer.singleShot(0, self.refresh)

    def refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.status_label.setText(ui("Servisler, paketler, Git ve mikrofon arka planda denetleniyor…"))
        self.refresh_button.setEnabled(False)
        self._worker = SystemDiagnosticsThread(self.agent.config, self.agent.model, self)
        self._worker.result_ready.connect(self._show_results)
        self._worker.failed.connect(self._show_failure)
        self._worker.finished.connect(self._finish_refresh)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.start()

    def _show_results(self, value: object) -> None:
        checks = value if isinstance(value, list) else []
        self.results_table.setRowCount(len(checks))
        colors = THEMES.get(self.agent.config.THEME, THEMES["codex_dark"])
        status_colors = {"Hazır": colors["good"], "Eksik": colors["danger"], "Uyarı": colors["warning"]}
        for row, check in enumerate(checks):
            fields = (
                str(getattr(check, "component", "")),
                str(getattr(check, "status", "Uyarı")),
                str(getattr(check, "detail", "")),
                str(getattr(check, "hint", "")),
            )
            for column, value_text in enumerate(fields):
                item = QTableWidgetItem(ui(value_text))
                item.setToolTip(ui(value_text))
                if column == 1:
                    item.setForeground(QColor(status_colors.get(value_text, colors["muted"])))
                self.results_table.setItem(row, column, item)
        self.results_table.resizeRowsToContents()
        self.status_label.setText(ui(f"{len(checks)} bileşen denetlendi."))

    def _show_failure(self, message: str) -> None:
        self.status_label.setText(ui(f"Tanılama tamamlanamadı: {message}"))

    def _finish_refresh(self) -> None:
        self.refresh_button.setEnabled(True)
        self._worker = None
        if self._close_when_idle:
            QTimer.singleShot(0, self.close)

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._close_when_idle = True
            self.status_label.setText(ui("Denetimler bitince tanılama penceresi kapanacak…"))
            event.ignore()
            return
        super().closeEvent(event)


class _ModelQuery(QObject):
    ready = pyqtSignal(list, str)

    def run(self) -> None:
        models = ModelManager.list_installed(force_refresh=True)
        self.ready.emit(models, ModelManager.last_error or "")


class SettingsDialog(LocalDialog):
    """Model listesi yenilenirken düzenlemeye devam edilebilen ayarlar."""

    def __init__(self, agent: NexusAgent, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.agent = agent
        self.setWindowTitle("Nexus · " + label("Ayarlar", agent.config.LANGUAGE))
        self.setMinimumSize(660, 460)
        self.resize(770, 530)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 15)
        outer.setSpacing(12)
        heading = QLabel("Ayarlar")
        heading.setObjectName("dialogTitle")
        outer.addWidget(heading)
        body = QHBoxLayout()
        body.setSpacing(16)
        navigation = QListWidget()
        navigation.setObjectName("settingsNavigation")
        navigation.setFixedWidth(146)
        navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        navigation.setUniformItemSizes(True)
        body.addWidget(navigation)
        tabs = QTabWidget()
        tabs.tabBar().hide()
        body.addWidget(tabs, 1)
        outer.addLayout(body, 1)
        navigation.currentRowChanged.connect(tabs.setCurrentIndex)
        tabs.currentChanged.connect(navigation.setCurrentRow)

        def page(title: str) -> tuple[QVBoxLayout, QFormLayout]:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            content = QWidget()
            scroll.setWidget(content)
            tabs.addTab(scroll, title)
            navigation.addItem(label(title, agent.config.LANGUAGE))
            column = QVBoxLayout(content)
            column.setContentsMargins(4, 8, 9, 9)
            column.setSpacing(10)
            column.setAlignment(Qt.AlignmentFlag.AlignTop)
            section_heading = QLabel(title)
            section_heading.setObjectName("settingsPageTitle")
            section_heading.setWordWrap(True)
            column.addWidget(section_heading)
            column.addSpacing(4)
            fields = QFormLayout()
            fields.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            fields.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            fields.setHorizontalSpacing(16)
            fields.setVerticalSpacing(10)
            fields.setFormAlignment(Qt.AlignmentFlag.AlignTop)
            column.addLayout(fields)
            return column, fields

        _, form = page("Bağlantı")
        self.language_box = Selector()
        for code, locale_info in LANGUAGES.items():
            self.language_box.addItem(locale_info.name, code)
        self.language_box.setCurrentIndex(self.language_box.findData(agent.config.LANGUAGE))
        form.addRow("Dil", self.language_box)

        self.model_box = Selector()
        models = list(getattr(parent, "_available_models", []))
        if models:
            self.model_box.addItems(models)
        if self.model_box.findText(agent.model) < 0:
            self.model_box.addItem(agent.model)
        self.model_box.setCurrentText(agent.model)
        model_row = QHBoxLayout()
        model_row.setSpacing(8)
        model_row.addWidget(self.model_box, stretch=1)
        refresh_models = self._refresh_button = QPushButton("Yenile")
        refresh_models.setAutoDefault(False)
        self._model_query = _ModelQuery()
        self._model_query.ready.connect(self._models_refreshed)
        refresh_models.clicked.connect(self._refresh_models)
        model_row.addWidget(refresh_models)
        form.addRow("Yerel model", model_row)
        self.memory_plans = dict(agent.config.MEMORY_PLANS)
        self.memory_button = QPushButton("Akıllı bellek")
        self.memory_button.setAutoDefault(False)
        self.memory_button.clicked.connect(self._open_memory)
        form.addRow(self.memory_button)

        self.provider_box = Selector()
        self.provider_box.addItem("Ollama (yerel)", "ollama")
        self.provider_box.addItem("OpenAI uyumlu API", "openai")
        self.provider_box.setCurrentIndex(max(0, self.provider_box.findData(agent.config.LLM_PROVIDER)))
        form.insertRow(1, "LLM sağlayıcısı", self.provider_box)
        self.openai_url_box = QLineEdit(agent.config.OPENAI_BASE_URL, self)
        self.openai_url_box.setPlaceholderText("http://localhost:1234/v1")
        form.addRow("API adresi", self.openai_url_box)
        self.openai_model_box = QLineEdit(agent.config.OPENAI_MODEL, self)
        self.openai_model_box.setMaxLength(200)
        self.openai_model_box.setPlaceholderText("Model adları; birden fazlasını virgülle ayırın")
        form.addRow("Harici model", self.openai_model_box)
        self.openai_key_box = QLineEdit(self)
        self.openai_key_box.setEchoMode(QLineEdit.EchoMode.Password)
        self.openai_key_box.setPlaceholderText(
            "Kayıtlı anahtar korunur; yenilemek için yeni anahtar girin"
            if agent.config.OPENAI_API_KEY else "API anahtarı (keyring varsa güvenli saklanır)"
        )
        form.addRow("API anahtarı", self.openai_key_box)

        connection_form = form

        def update_provider_fields() -> None:
            external = self.provider_box.currentData() == "openai"
            connection_form.setRowVisible(model_row, not external)
            connection_form.setRowVisible(self.memory_button, not external)
            for field in (self.openai_url_box, self.openai_model_box, self.openai_key_box):
                connection_form.setRowVisible(field, external)

        self.provider_box.currentIndexChanged.connect(update_provider_fields)
        update_provider_fields()

        _, form = page("Modeller")
        installed_models = models or [agent.model]
        self.router_model_box = Selector()
        self.code_model_box = Selector()
        self.vision_model_box = Selector()
        for box, configured in (
            (self.router_model_box, agent.config.ROUTER_MODEL),
            (self.code_model_box, agent.config.CODE_MODEL),
            (self.vision_model_box, agent.config.VISION_MODEL),
        ):
            box.setEditable(True)
            box.addItem("Ana modeli kullan", "")
            box.addItems(installed_models)
            if configured and box.findText(configured) < 0:
                box.addItem(configured)
            if configured:
                box.setCurrentIndex(box.findText(configured))
        form.addRow("Hızlı yönlendirme modeli", self.router_model_box)
        form.addRow("Kod modeli", self.code_model_box)
        form.addRow("Görsel modeli", self.vision_model_box)

        def number_row(field: QSpinBox | QDoubleSpinBox, label: str) -> QHBoxLayout:
            field.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(field, 1)
            for symbol, action, verb in (("−", field.stepDown, "azalt"), ("+", field.stepUp, "artır")):
                control = QPushButton(symbol)
                control.setAccessibleName(f"{label} {verb}")
                control.setFixedWidth(36)
                control.setAutoDefault(False)
                control.setAutoRepeat(True)
                control.clicked.connect(action)
                row.addWidget(control)
            return row

        _, response_form = page("Yanıtlar")
        self.timeout_box = QSpinBox()
        self.timeout_box.setRange(5, 600)
        self.timeout_box.setValue(agent.config.MODEL_START_TIMEOUT)
        self.timeout_box.setSingleStep(5)
        self.timeout_box.setToolTip(label(
            "İlk metin veya düşünce parçası gelince sayaç durur.", agent.config.LANGUAGE,
        ))
        response_form.addRow("İlk yanıt süresi (sn)", number_row(self.timeout_box, "İlk yanıt süresi"))
        self.temperature_box = QDoubleSpinBox()
        self.temperature_box.setRange(0.0, 2.0)
        self.temperature_box.setDecimals(2)
        self.temperature_box.setSingleStep(0.05)
        self.temperature_box.setKeyboardTracking(False)
        self.temperature_box.setValue(agent.config.TEMPERATURE)
        response_form.addRow("Yanıt çeşitliliği", number_row(self.temperature_box, "Yanıt çeşitliliği"))

        self.num_ctx_box = QSpinBox()
        self.num_ctx_box.setRange(1024, 131072)
        self.num_ctx_box.setSingleStep(1024)
        self.num_ctx_box.setValue(agent.config.NUM_CTX)
        response_form.addRow("Bağlam uzunluğu (num_ctx)", number_row(self.num_ctx_box, "Bağlam uzunluğu (num_ctx)"))

        self.num_predict_box = QSpinBox()
        self.num_predict_box.setRange(128, 32768)
        self.num_predict_box.setSingleStep(128)
        self.num_predict_box.setValue(agent.config.NUM_PREDICT)
        response_form.addRow("En uzun yanıt (token)", number_row(self.num_predict_box, "En uzun yanıt (token)"))

        self.system_prompt_edit = QPlainTextEdit(self)
        self.system_prompt_edit.setMaximumHeight(100)
        self.system_prompt_edit.setPlaceholderText("Ek sistem talimatı (isteğe bağlı)")
        self.system_prompt_edit.setPlainText(agent.config.SYSTEM_PROMPT)
        response_form.addRow("Ek sistem istemi", self.system_prompt_edit)

        self.embedding_model_box = QLineEdit(agent.config.EMBEDDING_MODEL, self)
        self.embedding_model_box.setMaxLength(200)
        self.embedding_model_box.setPlaceholderText("nomic-embed-text")
        self.embedding_model_box.setToolTip(
            "Yerel bilgi bankasının anlamsal araması için Ollama embedding modeli."
        )
        form.addRow("Bilgi bankası modeli", self.embedding_model_box)

        self.multi_agent_box = Toggle("Karmaşık isteklerde uzman ajanlarla gözden geçir")
        self.multi_agent_box.setChecked(agent.config.MULTI_AGENT_ENABLED)
        self.multi_agent_box.setToolTip(
            "Planlayıcı ve denetçi yerel modelden ek yanıtlar alır; yanıt süresi uzayabilir."
        )
        form.addRow("Çoklu ajan", self.multi_agent_box)

        _, form = page("Ses ve sistem")
        self.voice_box = Selector()
        voices = [
            ("tr-TR-AhmetNeural", "Ahmet (erkek)"),
            ("tr-TR-EmelNeural", "Emel (kadın)"),
        ]
        for voice_id, voice_name in voices:
            self.voice_box.addItem(voice_name, voice_id)
        for code, locale_info in LANGUAGES.items():
            if code != "tr":
                self.voice_box.addItem(locale_info.name + " · " + locale_info.voice.split("-")[-1], locale_info.voice)
        if self.voice_box.findData(agent.config.VOICE_TR) < 0:
            self.voice_box.addItem(agent.config.VOICE_TR, agent.config.VOICE_TR)
        self.voice_box.setCurrentIndex(self.voice_box.findData(agent.config.VOICE_TR))
        self.language_box.currentIndexChanged.connect(self._match_voice)
        form.addRow("Edge-TTS", self.voice_box)
        self.pause_box = QDoubleSpinBox()
        self.pause_box.setRange(1.0, 5.0)
        self.pause_box.setSingleStep(0.25)
        self.pause_box.setValue(agent.config.HANDS_FREE_PAUSE)
        form.addRow("Konuşma sonu sessizliği (sn)", number_row(self.pause_box, "Eller serbest"))

        self.speech_box = Selector()
        self.speech_box.addItem("Otomatik: Vosk, sonra Google", "auto")
        self.speech_box.addItem("Yerel Vosk", "vosk")
        self.speech_box.addItem("Google Speech Recognition", "google")
        self.speech_box.setCurrentIndex(max(0, self.speech_box.findData(agent.config.SPEECH_BACKEND)))
        form.addRow("Ses tanıma", self.speech_box)

        self.voice_response_box = Toggle("Yanıtları sesli oku")
        self.voice_response_box.setChecked(agent.config.VOICE_RESPONSE_ENABLED)
        form.addRow("Sesli yanıt", self.voice_response_box)
        if is_text_beta():
            hint = QLabel(VOICE_UNAVAILABLE)
            hint.setWordWrap(True)
            form.addRow(hint)
            for control in (self.voice_box, self.pause_box, self.speech_box, self.voice_response_box):
                control.setEnabled(False)
                control.setToolTip(VOICE_UNAVAILABLE)

        self.close_to_tray_box = Toggle("Pencere kapatılınca sistem tepsisinde çalışmaya devam et")
        self.close_to_tray_box.setChecked(agent.config.CLOSE_TO_TRAY)
        form.addRow("Sistem tepsisi", self.close_to_tray_box)

        self.global_hotkey_box = Toggle("Global kısayolu etkinleştir")
        self.global_hotkey_box.setChecked(agent.config.GLOBAL_HOTKEY_ENABLED)
        form.addRow("Pencere kısayolu", self.global_hotkey_box)
        self.global_hotkey_edit = QLineEdit(agent.config.GLOBAL_HOTKEY, self)
        self.global_hotkey_edit.setPlaceholderText("Ctrl+Shift+Space")
        form.addRow("Global kısayol", self.global_hotkey_edit)

        layout, _ = page("Erişim")
        roots_label = QLabel(
            "Dosya araçları yalnızca aşağıdaki izinli klasörlerde çalışır. "
            "Yeni klasör eklemek, o konumdaki dosyalara erişim izni verir."
        )
        if agent.config.LANGUAGE != "tr":
            roots_label.setText("Yalnızca izinli klasörlerde dosya erişimi verilir.")
        roots_label.setWordWrap(True)
        layout.addWidget(roots_label)
        self.allowed_roots_list = QListWidget(self)
        self.allowed_roots_list.setMaximumHeight(106)
        self.allowed_roots_list.addItems(agent.config.ALLOWED_ROOTS)
        layout.addWidget(self.allowed_roots_list)
        root_buttons = QHBoxLayout()
        add_root_button = QPushButton("Klasör ekle…", self)
        add_root_button.clicked.connect(self._add_allowed_root)
        remove_root_button = QPushButton("Seçileni kaldır", self)
        remove_root_button.setObjectName("dangerButton")
        remove_root_button.clicked.connect(self._remove_allowed_root)
        root_buttons.addWidget(add_root_button)
        root_buttons.addWidget(remove_root_button)
        layout.addLayout(root_buttons)
        note = QLabel(
            "Ekran görüntüsü gönderme özelliği için görsel destekli bir model seçin. "
            "Yerel konuşma tanıma için Vosk modeli kullanabilir veya çevrimiçi tanımayı seçebilirsiniz. "
            "PowerShell izinli klasör sınırlarının dışında çalışır ve her komut için ayrıca onay ister."
        )
        if agent.config.LANGUAGE != "tr":
            note.setText("PowerShell bu klasörlerin dışında çalışabilir. Her komut ayrıca onay gerektirir.")
        note.setWordWrap(True)
        layout.addWidget(note)
        mcp_note = QLabel(
            f"MCP sunucu ayarları: {agent.config.MCP_SERVERS_FILE}\n"
            "Global kısayol Windows'ta sistem düzeyinde kaydedilir."
        )
        if agent.config.LANGUAGE != "tr":
            mcp_note.setText(f"MCP · {agent.config.MCP_SERVERS_FILE}")
        mcp_note.setWordWrap(True)
        layout.addWidget(mcp_note)

        self.diagnostics_button = QPushButton("Sistem tanılama", self)
        self.diagnostics_button.clicked.connect(self._open_diagnostics)
        footer = QHBoxLayout()
        footer.addWidget(self.diagnostics_button)
        footer.addStretch()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        save = buttons.button(QDialogButtonBox.StandardButton.Ok)
        save.setText("Kaydet")
        save.setObjectName("primaryButton")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Vazgeç")
        footer.addWidget(buttons)
        outer.addLayout(footer)
        navigation.setCurrentRow(0)
        for form_layout in self.findChildren(QFormLayout):
            for index in range(form_layout.rowCount()):
                item = form_layout.itemAt(index, QFormLayout.ItemRole.LabelRole)
                if item and isinstance(item.widget(), QLabel):
                    item.widget().setObjectName("settingLabel")
        localize(self, agent.config.LANGUAGE)

    def _open_memory(self) -> None:
        from nexus.ui.memory_plan import MemoryDialog

        name = self.model_box.currentText().strip()
        dialog = MemoryDialog(self, name, self.num_ctx_box.value(), self.timeout_box.value(),
                              self.memory_plans.get(name))
        try:
            if dialog.exec() == dialog.DialogCode.Accepted:
                data = dialog.data()
                if data:
                    self.memory_plans[name] = data
                else:
                    self.memory_plans.pop(name, None)
                self.num_ctx_box.setValue(dialog.context.value())
        finally:
            dialog.deleteLater()

    def _match_voice(self) -> None:
        choice = LANGUAGES[self.language_box.currentData()]
        self.voice_box.setCurrentIndex(self.voice_box.findData(choice.voice))

    def _open_diagnostics(self) -> None:
        dialog = SystemDiagnosticsDialog(self.agent, self)
        dialog.exec()

    @property
    def allowed_roots(self) -> list[str]:
        return [self.allowed_roots_list.item(index).text() for index in range(self.allowed_roots_list.count())]

    def _add_allowed_root(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, ui("İzinli klasör ekle"), str(Path.home()))
        if not selected:
            return
        normalized = str(Path(selected).resolve(strict=False))
        known = {os.path.normcase(os.path.normpath(path)) for path in self.allowed_roots}
        if os.path.normcase(os.path.normpath(normalized)) not in known:
            self.allowed_roots_list.addItem(normalized)

    def _remove_allowed_root(self) -> None:
        row = self.allowed_roots_list.currentRow()
        if row >= 0:
            self.allowed_roots_list.takeItem(row)

    def _refresh_models(self) -> None:
        self._refresh_button.setEnabled(False)
        self._refresh_button.setText(ui("Modeller yükleniyor…"))
        QThreadPool.globalInstance().start(self._model_query.run)

    @staticmethod
    def _role_model(selector: Selector) -> str:
        # Düzenlenebilir kutuda yazı değişince currentData eski seçimi gösterebilir.
        value = selector.currentText().strip()
        return "" if value == selector.itemText(0) else value

    def _models_refreshed(self, models: list[str], error: str) -> None:
        self._refresh_button.setText(ui("Yenile"))
        self._refresh_button.setEnabled(True)
        if error:
            if self.isVisible():
                QMessageBox.warning(self, ui("Ollama bağlantısı yok"), ui(error))
            return
        selected = self.model_box.currentText().strip() or self.agent.model
        self.model_box.blockSignals(True)
        self.model_box.clear()
        self.model_box.addItems(models)
        if self.model_box.findText(selected) < 0:
            self.model_box.addItem(selected)
        self.model_box.setCurrentText(selected)
        self.model_box.blockSignals(False)
        for selector in (
            self.router_model_box, self.code_model_box, self.vision_model_box,
        ):
            role_model = self._role_model(selector)
            selector.blockSignals(True)
            selector.clear()
            selector.addItem(ui("Ana modeli kullan"), "")
            selector.addItems(models)
            if role_model and selector.findText(role_model) < 0:
                selector.addItem(role_model)
            if role_model:
                selector.setCurrentIndex(selector.findText(role_model))
            selector.blockSignals(False)

    def values(self) -> tuple[
        str, float, str, str, bool, int, int, bool, str, str, str, str, str, bool,
        str, str, str, str, bool, str,
    ]:
        return (
            self.model_box.currentText().strip(),
            float(self.temperature_box.value()),
            str(self.voice_box.currentData()),
            str(self.speech_box.currentData()),
            bool(self.voice_response_box.isChecked()),
            int(self.num_ctx_box.value()),
            int(self.num_predict_box.value()),
            bool(self.multi_agent_box.isChecked()),
            self.embedding_model_box.text().strip(),
            self._role_model(self.router_model_box),
            self._role_model(self.code_model_box),
            self._role_model(self.vision_model_box),
            self.system_prompt_edit.toPlainText().strip()[:8000],
            bool(self.close_to_tray_box.isChecked()),
            str(self.provider_box.currentData() or "ollama"),
            self.openai_url_box.text().strip()[:1000],
            self.openai_model_box.text().strip()[:200],
            self.openai_key_box.text().strip(),
            bool(self.global_hotkey_box.isChecked()),
            self.global_hotkey_edit.text().strip()[:80],
        )


class TemplateLibraryDialog(LocalDialog):
    """SQLite-backed prompt template manager with slash-command selection."""

    def __init__(self, memory: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.memory = memory
        self.selected_template = ""
        self.setWindowTitle("İstem şablonları")
        self.resize(620, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Sık kullandığınız istemleri kaydedin. Şablonlar /ad komutuyla çağrılır."))
        self.template_list = QListWidget(self)
        self.template_list.currentItemChanged.connect(self._select_item)
        layout.addWidget(self.template_list, stretch=1)
        form = QFormLayout()
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("kod-incele")
        form.addRow("Komut adı", self.name_edit)
        self.title_edit = QLineEdit(self)
        form.addRow("Başlık", self.title_edit)
        self.content_edit = QPlainTextEdit(self)
        self.content_edit.setMaximumHeight(150)
        form.addRow("İstem içeriği", self.content_edit)
        layout.addLayout(form)
        buttons = QHBoxLayout()
        save_button = QPushButton("Kaydet")
        save_button.clicked.connect(self._save)
        delete_button = QPushButton("Sil")
        delete_button.setObjectName("dangerButton")
        delete_button.clicked.connect(self._delete)
        use_button = QPushButton("Kullan")
        use_button.clicked.connect(self._use)
        close_button = QPushButton("Kapat")
        close_button.clicked.connect(self.reject)
        buttons.addWidget(save_button)
        buttons.addWidget(delete_button)
        buttons.addStretch(1)
        buttons.addWidget(use_button)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
        self._reload()

    def _reload(self) -> None:
        self.template_list.clear()
        for template in self.memory.list_prompt_templates():
            item = QListWidgetItem(f"/{template['name']} · {template['title']}")
            item.setData(Qt.ItemDataRole.UserRole, template)
            self.template_list.addItem(item)

    def _select_item(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if current is None:
            return
        data = current.data(Qt.ItemDataRole.UserRole)
        if not isinstance(data, dict):
            return
        self.name_edit.setText(str(data.get("name", "")))
        self.title_edit.setText(str(data.get("title", "")))
        self.content_edit.setPlainText(str(data.get("content", "")))

    def _save(self) -> None:
        name = self.name_edit.text().strip().lstrip("/")
        if not name.replace("-", "").replace("_", "").isalnum():
            QMessageBox.warning(self, ui("Şablon adı geçersiz"), ui("Ad yalnızca harf, sayı, tire ve alt çizgi içerebilir."))
            return
        try:
            self.memory.save_prompt_template(name, self.title_edit.text(), self.content_edit.toPlainText())
        except ValueError as exc:
            QMessageBox.warning(self, ui("Şablon kaydedilemedi"), ui(str(exc)))
            return
        self._reload()

    def _delete(self) -> None:
        name = self.name_edit.text().strip().lstrip("/")
        if name and self.memory.delete_prompt_template(name):
            self._reload()
            self.name_edit.clear()
            self.title_edit.clear()
            self.content_edit.clear()

    def _use(self) -> None:
        self.selected_template = self.name_edit.text().strip().lstrip("/")
        if self.selected_template:
            self.accept()


class KnowledgeCenterDialog(LocalDialog):
    """List and remove locally indexed reference documents."""

    def __init__(
        self,
        memory: Any,
        add_document: Callable[[], bool | None],
        parent: QWidget | None = None,
        start_indexing: Callable[[], None] | None = None,
        import_folder: Callable[[], bool | None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.memory = memory
        self.add_document = add_document
        self.start_indexing = start_indexing
        self.import_folder = import_folder
        self.setWindowTitle("Yerel bilgi bankası")
        self.resize(560, 360)
        layout = QVBoxLayout(self)
        self.document_list = QListWidget()
        layout.addWidget(self.document_list, stretch=1)
        button_row = QHBoxLayout()
        add_button = QPushButton("Belge ekle")
        add_button.clicked.connect(self._add_document)
        button_row.addWidget(add_button)
        self.folder_button = QPushButton("Klasör içe aktar")
        self.folder_button.setToolTip("İzinli klasördeki metin/PDF/kod dosyalarını bilgi bankasına ekle")
        self.folder_button.setEnabled(import_folder is not None)
        self.folder_button.clicked.connect(self._import_folder)
        button_row.addWidget(self.folder_button)
        self.index_button = QPushButton("Anlamsal aramayı hazırla")
        self.index_button.setToolTip(
            "Belgeleri yerel Ollama embedding modeliyle arama için indeksler."
        )
        self.index_button.setEnabled(start_indexing is not None)
        self.index_button.clicked.connect(self._start_indexing)
        button_row.addWidget(self.index_button)
        self.remove_button = QPushButton("Seçili belgeyi kaldır")
        self.remove_button.setObjectName("dangerButton")
        self.remove_button.clicked.connect(self._remove_selected)
        button_row.addWidget(self.remove_button)
        close_button = QPushButton("Kapat")
        close_button.clicked.connect(self.accept)
        button_row.addWidget(close_button)
        layout.addLayout(button_row)
        self._refresh()

    def _add_document(self) -> None:
        added = self.add_document()
        self._refresh()
        if added:
            self._start_indexing()

    def _start_indexing(self) -> None:
        if self.start_indexing is not None and self.memory.list_knowledge_documents():
            self.start_indexing()

    def _import_folder(self) -> None:
        if self.import_folder is not None and self.import_folder():
            self._refresh()
            self._start_indexing()

    def _refresh(self) -> None:
        self.document_list.clear()
        for document in self.memory.list_knowledge_documents():
            item = QListWidgetItem(
                f"{document['title']}  ·  {document['chunk_count']} bölüm"
            )
            item.setData(Qt.ItemDataRole.UserRole, int(document["id"]))
            item.setToolTip(str(document["source"]))
            self.document_list.addItem(item)
        if not self.document_list.count():
            self.document_list.addItem(ui("Henüz belge eklenmedi"))
            self.document_list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)

    def _remove_selected(self) -> None:
        item = self.document_list.currentItem()
        document_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(document_id, int):
            return
        answer = DeleteDialog.confirm(
            self, "Belgeyi kaldır", "Seçili belge ve yerel arama parçaları silinsin mi?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.memory.remove_knowledge_document(document_id)
            self._refresh()


class EmbeddingIndexDialog(LocalDialog):
    """Show cancellable progress while local document vectors are generated."""

    def __init__(self, memory: Any, model: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.memory = memory
        self.worker = EmbeddingIndexThread(memory, model, self)
        self.index_result: dict[str, Any] | None = None
        self.error = ""
        self.setWindowTitle("Anlamsal arama hazırlanıyor")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        self.status_label = QLabel("Belge bölümleri hazırlanıyor…", self)
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)
        self.cancel_button = QPushButton("İptal", self)
        self.cancel_button.clicked.connect(self._cancel_or_close)
        layout.addWidget(self.cancel_button)
        self.worker.progress_ready.connect(self._on_progress)
        self.worker.result_ready.connect(self._on_result)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _on_progress(self, completed: int, total: int) -> None:
        if total <= 0:
            self.progress_bar.setValue(100)
            self.status_label.setText(ui("İndekslenecek belge bölümü yok."))
            return
        self.progress_bar.setValue(min(100, int(completed * 100 / total)))
        self.status_label.setText(ui(f"Belge bölümleri indeksleniyor: {completed}/{total}"))

    def _on_result(self, result: object) -> None:
        self.index_result = result if isinstance(result, dict) else None

    def _on_failed(self, message: str) -> None:
        self.error = message

    def _on_finished(self) -> None:
        if self.error:
            self.status_label.setText(
                ui(self.memory.knowledge_embedding_status
                or "Embedding modeli kullanılamadı; FTS5 aramasıyla devam edilecek.")
            )
        else:
            self.status_label.setText(
                ui(self.memory.knowledge_embedding_status or "Anlamsal arama hazır.")
            )
        self.cancel_button.setText(ui("Kapat"))
        self.cancel_button.setEnabled(True)

    def _cancel_or_close(self) -> None:
        if self.worker.isRunning():
            self.worker.request_stop()
            self.cancel_button.setEnabled(False)
            self.status_label.setText(
                ui("Durdurma istendi; devam eden yerel embedding isteği tamamlanınca duracak.")
            )
            return
        self.accept()

    def closeEvent(self, event: QCloseEvent) -> None:  # type: ignore[override]
        if self.worker.isRunning():
            self.worker.request_stop()
            event.ignore()
            return
        event.accept()


class TaskCenterDialog(LocalDialog):
    """Review and cancel scheduled tasks before they are run."""

    def __init__(self, memory: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.memory = memory
        self.setWindowTitle("Planlı görevler")
        self.resize(600, 400)
        layout = QVBoxLayout(self)
        self.task_list = QListWidget()
        layout.addWidget(self.task_list, stretch=1)
        row = QHBoxLayout()
        cancel_button = QPushButton("Seçili görevi iptal et")
        cancel_button.setObjectName("dangerButton")
        cancel_button.clicked.connect(self._cancel_selected)
        row.addWidget(cancel_button)
        close_button = QPushButton("Kapat")
        close_button.clicked.connect(self.accept)
        row.addWidget(close_button)
        layout.addLayout(row)
        self._refresh()

    def _refresh(self) -> None:
        self.task_list.clear()
        for task in self.memory.list_scheduled_tasks():
            local_time = str(task["scheduled_at"]).replace("T", " ")
            recurrence = str(task.get("recurrence", ""))
            repeat_text = " · " + ui(f"Tekrar: {recurrence_label(recurrence, language())}") if recurrence else ""
            item = QListWidgetItem(
                f"{task['title']}  ·  {local_time}  ·  {ui(str(task['status']))}{repeat_text}"
            )
            item.setData(Qt.ItemDataRole.UserRole, str(task["id"]))
            item.setData(Qt.ItemDataRole.UserRole + 1, str(task["status"]))
            item.setToolTip(str(task["prompt"]))
            self.task_list.addItem(item)
        if not self.task_list.count():
            self.task_list.addItem(ui("Planlı görev yok"))
            self.task_list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)

    def _cancel_selected(self) -> None:
        item = self.task_list.currentItem()
        task_id = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        status = item.data(Qt.ItemDataRole.UserRole + 1) if item is not None else None
        if not isinstance(task_id, str) or status not in {"scheduled", "awaiting_approval"}:
            return
        if self.memory.task_manager.cancel(task_id):
            self._refresh()


class UndoHistoryDialog(LocalDialog):
    """Show the most recent file change and undo records."""

    def __init__(self, memory: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Dosya değişiklik geçmişi")
        self.resize(760, 460)
        layout = QVBoxLayout(self)
        intro = QLabel("Son 20 dosya yazma ve geri alma kaydı bu cihazda görüntülenir.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.record_list = QListWidget(self)
        layout.addWidget(self.record_list, stretch=1)
        close_button = QPushButton("Kapat", self)
        close_button.clicked.connect(self.accept)
        layout.addWidget(close_button)

        self.restore = QPushButton("Grubu geri al")
        self.restore.hide()
        layout.insertWidget(2, self.restore)
        self.record_list.currentItemChanged.connect(
            lambda item: self.restore.setVisible(bool(item and item.data(Qt.ItemDataRole.UserRole + 1)))
        )

        def restore() -> None:
            from nexus.ui.batch_review import restore_group

            item = self.record_list.currentItem()
            if item and (group := item.data(Qt.ItemDataRole.UserRole + 1)):
                if restore_group(self, memory, group):
                    self.accept()

        self.restore.clicked.connect(restore)
        records = memory.list_undo_records(20)
        for record in records:
            timestamp = str(record.get("timestamp", "")).replace("T", " ")[:19]
            target = str(record.get("target_path", ""))
            if bool(record.get("undone")):
                state = "Geri alındı"
            elif bool(record.get("backup_skipped")):
                state = "Geri alma yedeği yok (10 MB sınırı)"
            elif bool(record.get("created")):
                state = "Yeni dosya · geri alınabilir"
            else:
                state = "Önceki sürüm yedeklendi"
            item = QListWidgetItem(f"{timestamp}  ·  {ui(state)}\n{target}")
            item.setToolTip(
                f"Araç: {record.get('tool_name', '')}\n"
                f"Hedef: {target}\nDurum: {state}"
            )
            item.setData(Qt.ItemDataRole.UserRole, int(record["id"]))
            if record.get("batch_id") and not record.get("undone"):
                item.setData(Qt.ItemDataRole.UserRole + 1, record["batch_id"])
                item.setText(f"{ui('Grup')} {record['batch_id'][:6]}   ·   {item.text()}")
            self.record_list.addItem(item)
        if not records:
            item = QListWidgetItem(ui("Henüz dosya değişikliği kaydı yok."))
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.record_list.addItem(item)


class AuditDialog(LocalDialog):
    """Filter and page through sanitized SQLite audit entries asynchronously."""

    _PAGE_SIZE = 200

    def __init__(self, memory: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.memory = memory
        self.database = memory.config.ensure_database()
        self._worker: AuditQueryThread | None = None
        self._page = 0
        self._total = 0
        self._close_pending = False
        self._reload_after_worker = False
        self.setWindowTitle("Denetim kayıtları")
        self.resize(1080, 620)
        layout = QVBoxLayout(self)

        filter_row = QHBoxLayout()
        self.tool_filter = QLineEdit(self)
        self.tool_filter.setPlaceholderText("Araç adına göre filtrele…")
        self.approval_filter = Selector(self)
        self.approval_filter.addItem("Tüm sonuçlar", "")
        for result in (
            "approved", "approved_preview", "not_required", "denied", "reddedildi",
            "blocked", "intent_denied", "cancelled", "not_registered", "execution_error",
        ):
            self.approval_filter.addItem(ui(result), result)
        self.start_date = QDateEdit(QDate.currentDate().addDays(-30), self)
        self.start_date.setCalendarPopup(True)
        self.start_date.setDisplayFormat("yyyy-MM-dd")
        self.end_date = QDateEdit(QDate.currentDate(), self)
        self.end_date.setCalendarPopup(True)
        self.end_date.setDisplayFormat("yyyy-MM-dd")
        apply_button = QPushButton("Filtrele", self)
        apply_button.clicked.connect(self._apply_filters)
        filter_row.addWidget(self.tool_filter, stretch=2)
        filter_row.addWidget(self.approval_filter)
        filter_row.addWidget(QLabel("Başlangıç:"))
        filter_row.addWidget(self.start_date)
        filter_row.addWidget(QLabel("Bitiş:"))
        filter_row.addWidget(self.end_date)
        filter_row.addWidget(apply_button)
        layout.addLayout(filter_row)

        self.audit_table = QTableView(self)
        self.audit_model = QStandardItemModel(0, 4, self.audit_table)
        self.audit_model.setHorizontalHeaderLabels((ui("Zaman"), ui("Araç"), ui("Onay sonucu"), ui("Özet")))
        self.audit_table.setModel(self.audit_model)
        self.audit_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.audit_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.audit_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.audit_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.audit_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.audit_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.audit_table.doubleClicked.connect(self._show_arguments)
        layout.addWidget(self.audit_table, stretch=1)

        footer = QHBoxLayout()
        self.status_label = QLabel("Kayıtlar yükleniyor…", self)
        self.page_label = QLabel("Sayfa 1 / 1", self)
        self.previous_button = QPushButton("Önceki", self)
        self.next_button = QPushButton("Sonraki", self)
        self.previous_button.clicked.connect(self._previous_page)
        self.next_button.clicked.connect(self._next_page)
        self.export_button = QPushButton("CSV olarak dışa aktar…", self)
        self.export_button.clicked.connect(self._export_csv)
        self.delete_button = QPushButton("30 günden eskileri sil…", self)
        self.delete_button.setObjectName("dangerButton")
        self.delete_button.clicked.connect(self._delete_old_records)
        close_button = QPushButton("Kapat", self)
        close_button.clicked.connect(self._request_close)
        footer.addWidget(self.status_label, stretch=1)
        footer.addWidget(self.previous_button)
        footer.addWidget(self.page_label)
        footer.addWidget(self.next_button)
        layout.addLayout(footer)
        actions = QHBoxLayout()
        actions.addWidget(self.export_button)
        actions.addWidget(self.delete_button)
        actions.addStretch(1)
        actions.addWidget(close_button)
        layout.addLayout(actions)
        self._start_query()

    def _current_filters(self) -> dict[str, str]:
        start = self.start_date.date().toString("yyyy-MM-dd")
        end_exclusive = self.end_date.date().addDays(1).toString("yyyy-MM-dd")
        return {
            "tool_name": self.tool_filter.text().strip(),
            "approval_result": str(self.approval_filter.currentData() or ""),
            "start_at": f"{start}T00:00:00",
            "end_before": f"{end_exclusive}T00:00:00",
        }

    def _start_query(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._start_worker()

    def _start_worker(
        self, *, export_path: str | None = None, delete_before: str | None = None,
    ) -> None:
        worker = AuditQueryThread(
            self.database,
            self._current_filters(),
            limit=self._PAGE_SIZE,
            offset=self._page * self._PAGE_SIZE,
            export_path=export_path,
            delete_before=delete_before,
            parent=self,
        )
        self._worker = worker
        worker.result_ready.connect(self._on_worker_result)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        self._set_controls_enabled(False)
        worker.start()

    def _set_controls_enabled(self, enabled: bool) -> None:
        self.tool_filter.setEnabled(enabled)
        self.approval_filter.setEnabled(enabled)
        self.start_date.setEnabled(enabled)
        self.end_date.setEnabled(enabled)
        self.previous_button.setEnabled(enabled and self._page > 0)
        self.next_button.setEnabled(enabled and (self._page + 1) * self._PAGE_SIZE < self._total)
        self.export_button.setEnabled(enabled)
        self.delete_button.setEnabled(enabled)

    def _apply_filters(self) -> None:
        self._page = 0
        self._start_query()

    def _previous_page(self) -> None:
        if self._page > 0:
            self._page -= 1
            self._start_query()

    def _next_page(self) -> None:
        if (self._page + 1) * self._PAGE_SIZE < self._total:
            self._page += 1
            self._start_query()

    def _on_worker_result(self, payload: object) -> None:
        if not isinstance(payload, dict):
            return
        operation = payload.get("operation")
        if operation == "page":
            rows = payload.get("rows", [])
            self._total = int(payload.get("total", 0))
            self.audit_model.removeRows(0, self.audit_model.rowCount())
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    timestamp = QStandardItem(str(row.get("timestamp", "")))
                    timestamp.setData(str(row.get("arguments_json", "{}")), Qt.ItemDataRole.UserRole)
                    items = [
                        timestamp,
                        QStandardItem(str(row.get("tool_name", ""))),
                        QStandardItem(ui(str(row.get("approval_result", "")))),
                        QStandardItem(ui(str(row.get("result_summary", "")))),
                    ]
                    self.audit_model.appendRow(items)
            pages = max(1, (self._total + self._PAGE_SIZE - 1) // self._PAGE_SIZE)
            self.page_label.setText(ui(f"Sayfa {self._page + 1} / {pages}"))
            self.status_label.setText(ui(f"{self._total} kayıt bulundu · satır ayrıntısı için çift tıklayın"))
        elif operation == "export":
            self.status_label.setText(ui(f"CSV kaydedildi: {payload.get('path', '')}"))
        elif operation == "delete":
            deleted = int(payload.get("deleted", 0))
            self.status_label.setText(ui(f"{deleted} eski kayıt silindi"))
            self.memory.log_tool_audit(
                "audit_log_temizle",
                {"older_than": payload.get("older_than", ""), "deleted": deleted},
                "approved",
                f"30 günden eski {deleted} denetim kaydı silindi.",
            )
            self._page = 0
            self._reload_after_worker = True

    def _on_worker_failed(self, message: str) -> None:
        self.status_label.setText(ui(f"Denetim işlemi başarısız: {message}"))

    def _on_worker_finished(self) -> None:
        self._worker = None
        self._set_controls_enabled(True)
        if self._reload_after_worker:
            self._reload_after_worker = False
            QTimer.singleShot(0, self._start_query)
        if self._close_pending:
            QTimer.singleShot(0, self.accept)

    def _show_arguments(self, index: object) -> None:
        row_index = getattr(index, "row", lambda: -1)()
        if row_index < 0:
            return
        encoded = str(self.audit_model.item(row_index, 0).data(Qt.ItemDataRole.UserRole) or "{}")
        try:
            arguments = json.loads(encoded)
            display = json.dumps(arguments, ensure_ascii=False, indent=2, sort_keys=True)
        except (json.JSONDecodeError, TypeError, ValueError):
            display = encoded
        QMessageBox.information(self, ui("Temizlenmiş araç argümanları"), display or "{}")

    def _export_csv(self) -> None:
        selected, _filter = QFileDialog.getSaveFileName(
            self, ui("Denetim kayıtlarını CSV olarak kaydet"), "nexus-denetim.csv",
            file_filter("CSV dosyaları (*.csv)"),
        )
        if selected:
            self.status_label.setText(ui("CSV hazırlanıyor…"))
            self._start_worker(export_path=selected)

    def _delete_old_records(self) -> None:
        answer = DeleteDialog.confirm(
            self,
            "Eski denetim kayıtlarını sil",
            "30 günden eski tüm denetim kayıtları kalıcı olarak silinecek. Bu işlem geri alınamaz. Devam edilsin mi?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        cutoff = (datetime.datetime.now().astimezone() - datetime.timedelta(days=30)).isoformat(
            timespec="seconds",
        )
        self.status_label.setText(ui("Eski denetim kayıtları temizleniyor…"))
        self._start_worker(delete_before=cutoff)

    def _request_close(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._close_pending = True
            self.status_label.setText(ui("Denetim işlemi tamamlanınca pencere kapanacak…"))
            return
        self.accept()

    def closeEvent(self, event: QCloseEvent) -> None:  # type: ignore[override]
        if self._worker is not None and self._worker.isRunning():
            self._close_pending = True
            self.status_label.setText(ui("Denetim işlemi tamamlanınca pencere kapanacak…"))
            event.ignore()
            return
        event.accept()

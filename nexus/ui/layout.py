from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import (
    QAction,
    QFont,
    QKeySequence,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from nexus.core.edition import SEARCH_UNAVAILABLE, VOICE_UNAVAILABLE, is_text_beta
from nexus.ui.chrome import (
    ConnectionLabel,
    ConversationTitle,
    HistoryDelegate,
    Selector,
)
from nexus.ui.cover import Cover
from nexus.ui.i18n import StatusLabel, ui
from nexus.ui.icons import icon
from nexus.ui.inspection import ReadingArea
from nexus.ui.themes import apply_palette, interface_font
from nexus.ui.thoughts import ThoughtPanel
from nexus.ui.widgets import ChatTextEdit, PromptInput


class WindowLayout:
    @staticmethod
    def _action_menu(title: str, buttons: list[QPushButton]) -> QPushButton:
        trigger = QPushButton(title)
        trigger.setObjectName("secondaryButton")
        menu = QMenu(trigger)
        trigger.setMenu(menu)
        for button in buttons:
            button.setParent(trigger)
            button.hide()
            action = menu.addAction(button.text())
            action.triggered.connect(button.click)
            menu.aboutToShow.connect(
                lambda source=button, item=action: item.setEnabled(source.isEnabled())
            )
        return trigger

    def _build_ui(self) -> None:
        self.setWindowTitle("Nexus Desktop")
        self._icon_buttons: list[tuple[QPushButton, str]] = []

        def decorate(button: QPushButton, name: str, compact: bool = False) -> None:
            button.setAccessibleName(button.text() or button.toolTip())
            button.setIconSize(QSize(18, 18))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if compact:
                button.setToolTip(button.toolTip() or button.text())
                button.setText("")
                button.setObjectName("iconButton")
                button.setFixedSize(34, 34)
            self._icon_buttons.append((button, name))

        self.setMinimumSize(860, 640)
        self.resize(1080, 700)

        central = QWidget()
        central.setObjectName("central")
        outer = self._outer_layout = QHBoxLayout(central)
        outer.setContentsMargins(7, 6, 7, 7)
        outer.setSpacing(7)

        sidebar = self._sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(228)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(3, 6, 3, 4)
        side_layout.setSpacing(3)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        brand_row.setContentsMargins(6, 0, 6, 0)
        brand_mark = self._brand_mark = QLabel()
        brand_mark.setObjectName("brandMark")
        brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_mark.setFixedSize(29, 29)
        brand_row.addWidget(brand_mark)
        brand_text = QVBoxLayout()
        brand_title = QLabel("Nexus")
        brand_title.setObjectName("brandTitle")
        brand_text.addWidget(brand_title)
        self._workspace_name = ConversationTitle()
        self._workspace_name.setObjectName("workspaceName")
        self._workspace_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._refresh_workspace_name()
        brand_row.addLayout(brand_text, stretch=1)
        side_layout.addLayout(brand_row)
        side_layout.addSpacing(8)

        self._btn_new_chat = QPushButton("Yeni sohbet")
        self._btn_new_chat.setObjectName("newChat")
        self._new_chat_shortcut = QShortcut(QKeySequence("Ctrl+N"), self)
        self._new_chat_shortcut.activated.connect(self._btn_new_chat.click)
        self._btn_new_chat.setToolTip("Yeni sohbet  ·  Ctrl+N")
        self._btn_new_chat.clicked.connect(self._new_conversation)
        self._btn_new_chat.setFixedHeight(36)
        decorate(self._btn_new_chat, "compose")
        side_layout.addWidget(self._btn_new_chat)
        side_layout.addSpacing(2)

        self._btn_summarize = QPushButton("Özetle ve yeni sohbet")
        self._btn_summarize.setToolTip("Bu konuşmanın kısa özetini yeni sohbete taşı")
        self._btn_summarize.clicked.connect(self._summarize_and_start_new)
        self._btn_summarize.setObjectName("navButton")

        self._btn_knowledge = QPushButton("Yerel bilgi bankası")
        self._btn_knowledge.setObjectName("utilityButton")
        self._btn_knowledge.setToolTip("Seçtiğiniz metin belgelerini yerel arama için ekleyin")
        self._btn_knowledge.clicked.connect(self._open_knowledge_center)

        self._btn_tasks = QPushButton("Planlı görevler")
        self._btn_tasks.setObjectName("utilityButton")
        self._btn_tasks.setToolTip("Zamanlanmış Nexus görevlerini görüntüleyin veya iptal edin")
        self._btn_tasks.clicked.connect(self._open_task_center)

        self._btn_templates = QPushButton("İstem şablonları")
        self._btn_templates.setObjectName("utilityButton")
        self._btn_templates.setToolTip("Kaydedilmiş istemleri yönetin ve /komut olarak kullanın")
        self._btn_templates.clicked.connect(self._open_template_library)

        self._btn_undo = QPushButton("Son değişikliği geri al")
        self._btn_undo.setObjectName("utilityButton")
        self._btn_undo.setToolTip("Son dosya yazma işlemini onayınızla geri alın")
        self._btn_undo.clicked.connect(self._undo_last_change)

        self._btn_undo_history = QPushButton("Dosya değişiklik geçmişi")
        self._btn_undo_history.setObjectName("utilityButton")
        self._btn_undo_history.setToolTip("Son 20 dosya yazma ve geri alma kaydını görüntüle")
        self._btn_undo_history.clicked.connect(self._open_undo_history)

        self._btn_audit = QPushButton("Denetim kayıtları")
        self._btn_audit.setObjectName("utilityButton")
        self._btn_audit.setToolTip("Araç işlemlerini, onayları ve temizlenmiş argümanları incele")
        self._btn_audit.clicked.connect(self._open_audit_dialog)
        self._btn_diagnostics = QPushButton("Tanılama")
        self._btn_diagnostics.clicked.connect(self._open_system_diagnostics)
        self._btn_license = QPushButton("Lisans ve telif")
        self._btn_license.clicked.connect(self._open_license_dialog)
        self._btn_guide = QPushButton("Nexus ilk kurulumu")
        self._btn_guide.clicked.connect(self._show_setup_guide)
        self._btn_store = QPushButton("Model mağazası")
        self._btn_store.clicked.connect(self._open_store)
        self._btn_batch = QPushButton("Ekleri birlikte düzenle")
        self._btn_batch.clicked.connect(lambda: self._send(edit_all=True))
        self._btn_benchmark = QPushButton("Model karşılaştırması")
        self._btn_benchmark.clicked.connect(self._open_benchmark)
        tools = self._action_menu("Araçlar", [
            self._btn_guide, self._btn_store, self._btn_benchmark, self._btn_batch, self._btn_license,
            self._btn_knowledge, self._btn_templates, self._btn_diagnostics,
            self._btn_undo, self._btn_undo_history, self._btn_audit,
        ])
        tools.setObjectName("navButton")
        decorate(tools, "tools")
        self._btn_tasks.setObjectName("navButton")
        decorate(self._btn_tasks, "clock")
        side_layout.addWidget(self._btn_tasks)
        side_layout.addWidget(tools)
        side_layout.addSpacing(12)
        decorate(self._btn_summarize, "summary", True)

        side_header = QHBoxLayout()
        side_header.setContentsMargins(2, 6, 0, 0)
        history_title = QLabel("Son sohbetler")
        history_title.setObjectName("sectionTitle")
        side_header.addWidget(history_title, stretch=1)
        refresh_button = QPushButton("↻")
        refresh_button.setObjectName("utilityButton")
        refresh_button.setFixedSize(30, 30)
        refresh_button.setToolTip("Sohbet listesini yenile")
        refresh_button.clicked.connect(self._refresh_history)
        decorate(refresh_button, "refresh", True)
        refresh_button.setAccessibleName("Sohbet listesini yenile")
        side_header.addWidget(refresh_button)

        self._history_search = QLineEdit()
        self._history_search.setObjectName("historySearch")
        self._history_search.setPlaceholderText("Sohbetlerde ara…")
        self._history_search.setClearButtonEnabled(True)
        self._history_search.textChanged.connect(self._refresh_history)
        self._history_shortcut = QShortcut(QKeySequence("Ctrl+K"), self)
        self._history_shortcut.activated.connect(self._focus_history)
        side_layout.addWidget(self._history_search)
        side_layout.addLayout(side_header)

        self._history_empty = QLabel("Eşleşen sohbet yok")
        self._history_empty.setObjectName("footerNote")
        self._history_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._history_empty.hide()
        side_layout.addWidget(self._history_empty)

        self._history_list = QListWidget()
        self._history_list.setObjectName("history")
        self._history_list.setMouseTracking(True)
        self._history_list.setUniformItemSizes(True)
        self._history_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._history_delegate = HistoryDelegate(self._history_list, self._THEMES["codex_dark"])
        self._history_list.setItemDelegate(self._history_delegate)
        self._history_list.setToolTip("Açmak istediğiniz sohbete tıklayın")
        self._history_list.itemClicked.connect(self._show_history_item)
        self._history_list.itemActivated.connect(self._show_history_item)
        self._history_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._history_list.customContextMenuRequested.connect(self._show_history_context_menu)
        side_layout.addWidget(self._history_list, stretch=1)

        self._btn_export = QPushButton("Dışa aktar")
        self._btn_export.setObjectName("utilityButton")
        self._btn_export.setToolTip("Sohbeti Markdown, JSON, metin, HTML raporu veya ZIP paketi olarak kaydet")
        self._btn_export.clicked.connect(self._export_current_conversation)
        decorate(self._btn_export, "export", True)

        appearance_row = QHBoxLayout()
        appearance_row.setContentsMargins(0, 0, 0, 0)
        appearance_row.setSpacing(6)
        self._theme_box = Selector()
        self._theme_box.setObjectName("themeBox")
        self._theme_box.addItem("Mat siyah", "codex_dark")
        self._theme_box.addItem("Beyaz", "claude_light")
        self._theme_box.setMinimumWidth(82)
        self._theme_box.setAccessibleName("Tema")
        self._theme_box.setCurrentIndex(max(0, self._theme_box.findData(self._agent.config.THEME)))
        self._theme_box.currentIndexChanged.connect(self._on_theme_changed)
        appearance_row.addWidget(self._theme_box, stretch=1)

        outer.addWidget(sidebar)

        main_panel = QWidget()
        main_panel.setObjectName("workspace")
        main_layout = QVBoxLayout(main_panel)
        main_layout.setContentsMargins(14, 4, 14, 13)
        main_layout.setSpacing(7)

        topbar = QWidget()
        topbar.setObjectName("topbar")
        top_layout = QHBoxLayout(topbar)
        top_layout.setContentsMargins(0, 6, 0, 6)
        top_layout.setSpacing(8)

        header_row = QHBoxLayout()
        header_row.setSpacing(4)
        self._sidebar_toggle = QPushButton("Yan panel")
        self._sidebar_toggle.setCheckable(True)
        self._sidebar_toggle.setChecked(True)
        self._sidebar_toggle.toggled.connect(sidebar.setVisible)
        decorate(self._sidebar_toggle, "sidebar", True)
        self._sidebar_toggle.setShortcut(QKeySequence("Ctrl+B"))
        header_row.addWidget(self._sidebar_toggle)
        header_row.addSpacing(5)
        page_title = self._page_title = ConversationTitle()
        page_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        page_title.set_title("Yeni sohbet")
        page_title.setObjectName("pageTitle")
        session = QVBoxLayout()
        session.setSpacing(1)
        session.addWidget(page_title)
        self._status = StatusLabel("Hazır")
        self._status.setObjectName("status")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        session.addWidget(self._status)
        header_row.addLayout(session, stretch=3)
        self._model_selector = Selector()
        self._model_selector.setObjectName("modelSelector")
        self._model_selector.setAccessibleName("Model")
        self._model_selector.addItem("Modeller yükleniyor…", None)
        self._model_selector.setEnabled(False)
        self._model_selector.setToolTip("Etkin yerel Ollama modelini seçin")
        self._model_selector.currentIndexChanged.connect(self._on_model_changed)
        self._connection_label = ConnectionLabel("Bağlantı denetleniyor…")
        self._connection_label.setObjectName("connectionStatus")
        self._connection_label.setToolTip("Ollama bağlantısı ve seçili model durumu")
        self._connection_label.setWordWrap(False)
        self._connection_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._connection_label.setMaximumWidth(200)
        self._connection_label.setFixedHeight(30)
        header_row.addWidget(self._connection_label)
        self._btn_check_connection = QPushButton("↻")
        self._btn_check_connection.setObjectName("utilityButton")
        self._btn_check_connection.setFixedSize(32, 32)
        self._btn_check_connection.setToolTip("Ollama bağlantısını ve modelleri denetle")
        self._btn_check_connection.clicked.connect(self._check_connection)
        decorate(self._btn_check_connection, "refresh", True)
        self._btn_check_connection.setAccessibleName("Bağlantıyı yenile")
        header_row.addWidget(self._btn_check_connection)
        search_button = QPushButton("Bu sohbette ara…")
        search_button.setToolTip("Bu sohbette ara…")
        search_button.clicked.connect(self._open_chat_search)
        decorate(search_button, "search", True)
        header_row.addWidget(search_button)
        header_row.addWidget(self._btn_summarize)
        header_row.addWidget(self._btn_export)
        self._conversation_actions = (search_button, self._btn_summarize, self._btn_export)
        self._btn_settings = QPushButton("Ayarlar")
        self._btn_settings.setToolTip("Görünüm, model ve ses ayarları")
        self._btn_settings.clicked.connect(self._open_settings)
        decorate(self._btn_settings, "settings")
        self._btn_settings.setObjectName("navButton")
        self._btn_privacy = QPushButton("Gizlilik")
        self._btn_privacy.setToolTip("Yerel sohbet geçmişi ve hafıza kontrolleri")
        self._btn_privacy.clicked.connect(self._open_privacy_controls)
        decorate(self._btn_privacy, "lock", True)
        footer_panel = QWidget()
        footer_panel.setObjectName("sidebarFooter")
        footer_layout = QVBoxLayout(footer_panel)
        footer_layout.setContentsMargins(0, 7, 0, 0)
        footer_layout.setSpacing(4)
        controls = QHBoxLayout()
        controls.setSpacing(5)
        controls.addWidget(self._btn_settings, 1)
        controls.addWidget(self._btn_privacy)
        footer_layout.addLayout(appearance_row)
        footer_layout.addLayout(controls)
        side_layout.addWidget(footer_panel)
        inspector_toggle = QPushButton("İnceleme")
        inspector_toggle.setObjectName("utilityButton")
        decorate(inspector_toggle, "inspection", True)
        header_row.addWidget(inspector_toggle)
        top_layout.addLayout(header_row)
        main_layout.addWidget(topbar)

        self._setup_notice = QLabel()
        self._setup_notice.setObjectName("setupNotice")
        self._setup_notice.setWordWrap(True)
        self._setup_notice.hide()
        main_layout.addWidget(self._setup_notice)
        self._btn_setup_guide = QPushButton("İlk kurulum yönergesi")
        self._btn_setup_guide.setObjectName("utilityButton")
        self._btn_setup_guide.clicked.connect(self._show_setup_guide)
        self._btn_setup_guide.hide()
        main_layout.addWidget(self._btn_setup_guide)

        self._chat_search_panel = QWidget()
        self._chat_search_panel.setObjectName("chatSearchPanel")
        search_layout = QHBoxLayout(self._chat_search_panel)
        search_layout.setContentsMargins(4, 2, 4, 2)
        search_layout.setSpacing(6)
        self._chat_search_input = QLineEdit()
        self._chat_search_input.setPlaceholderText("Bu sohbette ara…")
        self._chat_search_input.setClearButtonEnabled(True)
        self._chat_search_input.textChanged.connect(self._on_chat_search_changed)
        search_layout.addWidget(self._chat_search_input, stretch=1)
        self._chat_search_count = QLabel("0 / 0")
        self._chat_search_count.setObjectName("footerNote")
        search_layout.addWidget(self._chat_search_count)
        self._chat_search_previous = QPushButton("↑")
        self._chat_search_previous.setObjectName("utilityButton")
        self._chat_search_previous.setFixedWidth(32)
        self._chat_search_previous.setToolTip("Önceki eşleşme")
        self._chat_search_previous.clicked.connect(lambda: self._navigate_chat_search(-1))
        search_layout.addWidget(self._chat_search_previous)
        self._chat_search_next = QPushButton("↓")
        self._chat_search_next.setObjectName("utilityButton")
        self._chat_search_next.setFixedWidth(32)
        self._chat_search_next.setToolTip("Sonraki eşleşme")
        self._chat_search_next.clicked.connect(lambda: self._navigate_chat_search(1))
        search_layout.addWidget(self._chat_search_next)
        close_search = QPushButton("×")
        close_search.setObjectName("utilityButton")
        close_search.setFixedWidth(32)
        close_search.setToolTip("Aramayı kapat")
        close_search.clicked.connect(self._close_chat_search)
        search_layout.addWidget(close_search)
        self._chat_search_panel.hide()
        main_layout.addWidget(self._chat_search_panel)
        branch_row = QHBoxLayout()
        branch_row.setContentsMargins(4, 0, 4, 0)
        self._branch_previous = QPushButton("‹")
        self._branch_previous.setObjectName("utilityButton")
        self._branch_previous.setFixedWidth(34)
        self._branch_previous.setToolTip("Önceki sohbet dalı")
        self._branch_previous.clicked.connect(lambda: self._navigate_branch(-1))
        self._branch_next = QPushButton("›")
        self._branch_next.setObjectName("utilityButton")
        self._branch_next.setFixedWidth(34)
        self._branch_next.setToolTip("Sonraki sohbet dalı")
        self._branch_next.clicked.connect(lambda: self._navigate_branch(1))
        self._branch_label = QLabel("")
        self._branch_label.setObjectName("footerNote")
        branch_row.addStretch(1)
        branch_row.addWidget(self._branch_previous)
        branch_row.addWidget(self._branch_label)
        branch_row.addWidget(self._branch_next)
        branch_widget = QWidget()
        branch_widget.setLayout(branch_row)
        self._branch_widget = branch_widget
        branch_widget.hide()
        main_layout.addWidget(branch_widget)
        self._find_shortcut = QShortcut(QKeySequence.StandardKey.Find, self)
        self._find_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._find_shortcut.activated.connect(self._open_chat_search)
        self._escape_search_shortcut = QShortcut(QKeySequence("Escape"), self._chat_search_panel)
        self._escape_search_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._escape_search_shortcut.activated.connect(self._close_chat_search)

        self._welcome = QWidget()
        welcome_row = QHBoxLayout(self._welcome)
        welcome_row.setContentsMargins(0, 0, 0, 0)
        page = QWidget()
        page.setMaximumWidth(620)
        welcome_layout = QVBoxLayout(page)
        welcome_layout.setContentsMargins(0, 24, 0, 0)
        welcome_layout.setSpacing(10)
        welcome_layout.addStretch(2)
        self._cover = Cover()
        welcome_layout.addWidget(self._cover)
        self._starter = QPushButton("Başlangıç akışları", objectName="secondaryButton")
        self._starter.clicked.connect(self._open_starter)
        welcome_layout.addWidget(self._starter, alignment=Qt.AlignmentFlag.AlignHCenter)
        self._start_actions: list[QPushButton] = []
        for title, glyph, keys, callback in (
            ("Dosya ekle", "attach", "Ctrl+O", self._attach_files),
            ("Ekran görüntüsü al", "screen", "Ctrl+Shift+S", self._capture_screen),
            ("Şablonları aç", "summary", "Ctrl+J", self._open_template_library),
        ):
            button = QPushButton(title)
            button.setObjectName("startAction")
            button.setShortcut(QKeySequence(keys))
            button.clicked.connect(lambda _checked=False, action=callback: action())
            decorate(button, glyph)
            self._cover.add_action(button, keys)
            self._start_actions.append(button)
        welcome_layout.addStretch(2)
        welcome_row.addWidget(page, 1)
        main_layout.addWidget(self._welcome, stretch=1)

        self._chat = ChatTextEdit()
        self._chat.setObjectName("chat")
        self._chat.setReadOnly(True)
        self._chat.setFont(QFont("Segoe UI", 11))
        self._chat.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self._chat.copy_requested.connect(self._copy_code_block)
        self._chat.regenerate_requested.connect(self._regenerate_last_response)
        self._chat.edit_requested.connect(self._edit_last_user_message)
        self._chat.speak_requested.connect(self._speak_latest_answer)
        self._chat.save_code_requested.connect(self._save_code_block)
        self._chat.preview_requested.connect(self._open_artifact_preview)
        self._chat.setPlaceholderText("Konuşmanız burada görünecek…")
        self._chat.setMaximumWidth(792)
        self._reading_area = ReadingArea(self._chat, inspector_toggle)
        main_layout.addWidget(self._reading_area, stretch=1)

        self._thought_panel = ThoughtPanel()
        self._thinking_box = self._thought_panel.view
        thought_row = QHBoxLayout()
        thought_row.addStretch()
        self._thought_panel.setMaximumWidth(800)
        thought_row.addWidget(self._thought_panel, 100)
        thought_row.addStretch()
        main_layout.addLayout(thought_row)



        context_row = QHBoxLayout()
        context_row.setContentsMargins(14, 4, 14, 3)
        self._workspace_icon = QLabel()
        self._workspace_icon.setVisible(bool(self._agent.config.ALLOWED_ROOTS))
        context_row.addWidget(self._workspace_icon)
        context_row.addWidget(self._workspace_name, 1)
        self._context_budget_label = QLabel("Bağlam hesaplanıyor…")
        self._context_budget_label.setObjectName("footerNote")
        self._context_budget_label.setContentsMargins(0, 0, 6, 0)
        self._context_budget_bar = QProgressBar()
        self._context_budget_bar.setObjectName("contextBudgetBar")
        self._context_budget_bar.setRange(0, 100)
        self._context_budget_bar.setTextVisible(False)
        self._context_budget_bar.setFixedHeight(6)
        self._context_budget_bar.setFixedWidth(70)
        self._context_warning = QLabel("")
        self._context_warning.setWordWrap(True)
        self._context_warning.setObjectName("footerNote")
        self._context_summary_button = QPushButton("Özetle ve yeni sohbete geç")
        self._context_summary_button.setObjectName("utilityButton")
        self._context_summary_button.clicked.connect(self._summarize_and_start_new)
        self._context_summary_button.hide()
        context_row.addStretch()
        context_row.addWidget(self._context_budget_label)
        context_row.addWidget(self._context_budget_bar)
        self._context_warning.hide()
        warning_row = QHBoxLayout()
        warning_row.addWidget(self._context_warning, 1)
        warning_row.addWidget(self._context_summary_button)


        base = self._composer_base = QWidget()
        base.setObjectName("composerBase")
        base.setMaximumWidth(792)
        bottom = QVBoxLayout(base)
        bottom.setContentsMargins(3, 3, 3, 3)
        bottom.setSpacing(3)
        composer = QWidget()
        composer.setObjectName("composer")
        self._composer_surface = composer
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(9, 4, 9, 8)
        composer_layout.setSpacing(0)

        self._attachment_row = QWidget()
        attachment_layout = QHBoxLayout(self._attachment_row)
        attachment_layout.setContentsMargins(2, 0, 2, 0)
        self._attachment_chips_container = QWidget(self._attachment_row)
        self._attachment_chips_layout = QHBoxLayout(self._attachment_chips_container)
        self._attachment_chips_layout.setContentsMargins(0, 0, 0, 0)
        self._attachment_chips_layout.setSpacing(4)
        self._attachment_chips_layout.addStretch(1)
        chips = QScrollArea()
        chips.setFrameShape(QScrollArea.Shape.NoFrame)
        chips.setWidgetResizable(True)
        chips.setFixedHeight(42)
        chips.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        chips.setWidget(self._attachment_chips_container)
        attachment_layout.addWidget(chips, stretch=1)
        self._btn_clear_attachments = QPushButton("Ekleri temizle")
        self._btn_clear_attachments.setObjectName("utilityButton")
        self._btn_clear_attachments.clicked.connect(self._clear_attachments)
        attachment_layout.addWidget(self._btn_clear_attachments)
        self._attachment_row.hide()
        composer_layout.addWidget(self._attachment_row)

        row = QHBoxLayout()
        row.setSpacing(4)
        self._btn_attach = QPushButton("Dosya ekle")
        self._btn_attach.setObjectName("utilityButton")
        self._btn_attach.setToolTip("Görsel, metin veya kod dosyası ekle")
        self._btn_attach.clicked.connect(self._attach_files)
        row.addWidget(self._btn_attach)

        self._input = PromptInput()
        self._input.setObjectName("promptInput")
        self._input.setPlaceholderText("Nexus’a mesaj yazın…")
        self._input.submit_requested.connect(self._submit_prompt)
        self._input.files_dropped.connect(self._attach_paths)
        self._input.focus_changed.connect(self._set_composer_focus)
        composer_layout.addWidget(self._input)

        self._btn_listen = QPushButton("Mikrofon")
        self._btn_listen.setObjectName("utilityButton")
        self._btn_listen.setToolTip("Konuşmayı metne çevir")
        self._btn_listen.clicked.connect(self._listen)

        self._btn_screenshot = QPushButton("Ekran al")
        self._btn_screenshot.setObjectName("utilityButton")
        self._btn_screenshot.setToolTip("Ekran görüntüsünü seçili modele gönder")
        self._btn_screenshot.clicked.connect(self._capture_screen)
        row.addWidget(self._btn_screenshot)

        self._btn_send = QPushButton("Gönder")
        self._btn_send.setObjectName("primaryButton")
        self._btn_send.clicked.connect(self._send)
        self._btn_send.setToolTip("Gönder · Ctrl + Enter")
        row.addWidget(self._model_selector, 1)
        row.addStretch()
        self._btn_response_options = QPushButton("Yanıtlar")
        self._btn_response_options.setToolTip("Yanıtlar")
        decorate(self._btn_response_options, "settings")
        self._btn_response_options.setObjectName("responseOptions")
        self._btn_response_options.setFixedHeight(34)
        self._response_menu = QMenu(self._btn_response_options)
        self._btn_response_options.setMenu(self._response_menu)
        row.addWidget(self._btn_response_options)
        row.addWidget(self._btn_listen)
        row.addWidget(self._btn_send)
        self._btn_stop = QPushButton("Durdur")
        self._btn_stop.setObjectName("dangerButton")
        self._btn_stop.setFixedHeight(34)
        self._btn_stop.clicked.connect(self._stop_generation)
        self._btn_stop.hide()
        row.addWidget(self._btn_stop)
        self._btn_stop_audio = QPushButton("Sesi durdur")
        self._btn_stop_audio.setObjectName("utilityButton")
        self._btn_stop_audio.clicked.connect(self._stop_audio)
        self._btn_stop_audio.setEnabled(False)
        self._btn_stop_audio.hide()
        row.insertWidget(row.indexOf(self._btn_listen), self._btn_stop_audio)
        decorate(self._btn_attach, "attach", True)
        decorate(self._btn_listen, "mic", True)
        decorate(self._btn_screenshot, "screen", True)
        decorate(self._btn_stop_audio, "mute", True)
        decorate(self._btn_send, "send", True)
        self._btn_send.setObjectName("primaryButton")
        decorate(self._btn_stop, "stop", True)
        self._btn_stop.setObjectName("dangerButton")
        composer_layout.addLayout(row)

        self._model_selector.setMinimumContentsLength(14)
        self._model_selector.setSizeAdjustPolicy(Selector.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._model_selector.setMinimumWidth(105)
        self._model_selector.setMaximumWidth(280)
        self._model_selector.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        self._temperature_control = QDoubleSpinBox()
        self._temperature_control.setObjectName("temperatureSelector")
        self._temperature_control.setRange(0.0, 2.0)
        self._temperature_control.setDecimals(2)
        self._temperature_control.setSingleStep(0.05)
        self._temperature_control.setKeyboardTracking(False)
        self._temperature_control.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self._temperature_control.setPrefix("Sıcaklık  ")
        self._temperature_control.setValue(self._agent.config.TEMPERATURE)
        self._temperature_control.setToolTip(
            "Model yanıtlarının rastlantısallığını ayarlar · 0.00 daha tutarlı, 2.00 daha çeşitli"
        )
        self._temperature_control.valueChanged.connect(self._on_temperature_changed)
        temperature_action = QWidgetAction(self._response_menu)
        temperature_action.setDefaultWidget(self._temperature_control)
        self._response_menu.addAction(temperature_action)
        self._response_menu.addSeparator()
        self._auto_web_checkbox = QAction("Web doğrula", self._response_menu)
        self._auto_web_checkbox.setToolTip("Yalnızca güncellik gerektiren sorularda web kaynaklarını kullanır.")
        self._auto_web_checkbox.setCheckable(True)
        self._auto_web_checkbox.setChecked(self._agent.config.AUTO_WEB_SEARCH)
        self._auto_web_checkbox.toggled.connect(self._on_auto_web_changed)
        self._response_menu.addAction(self._auto_web_checkbox)
        self._auto_tts_checkbox = QAction("Otomatik ses", self._response_menu)
        self._auto_tts_checkbox.setCheckable(True)
        self._auto_tts_checkbox.setChecked(self._agent.config.VOICE_RESPONSE_ENABLED)
        self._auto_tts_checkbox.toggled.connect(self._set_auto_tts)
        self._response_menu.addAction(self._auto_tts_checkbox)
        self._hands_free_checkbox = QAction("Eller serbest", self._response_menu)
        self._hands_free_checkbox.setCheckable(True)
        self._hands_free_checkbox.setToolTip("Dinle, yanıtla, sesli oku ve yeniden dinle")
        self._hands_free_checkbox.toggled.connect(self._set_hands_free)
        self._response_menu.addAction(self._hands_free_checkbox)
        self._auto_tts_checkbox.toggled.connect(self._refresh_response_options)
        self._hands_free_checkbox.toggled.connect(self._refresh_response_options)
        if is_text_beta():
            self._btn_listen.setEnabled(False)
            self._btn_listen.setToolTip(VOICE_UNAVAILABLE)
            for action in (self._auto_tts_checkbox, self._hands_free_checkbox):
                action.setEnabled(False)
                action.setToolTip(VOICE_UNAVAILABLE)
            self._auto_web_checkbox.setEnabled(False)
            self._auto_web_checkbox.setToolTip(SEARCH_UNAVAILABLE)
            notice = QLabel(VOICE_UNAVAILABLE, objectName="description")
            notice.setWordWrap(True)
            composer_layout.addWidget(notice)
        self._refresh_response_options()
        bottom.addLayout(warning_row)
        bottom.addLayout(context_row)
        bottom.addWidget(composer)
        base.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bottom_row = self._bottom_composer_slot = QHBoxLayout()
        bottom_row.addStretch()
        bottom_row.addWidget(base, 100)
        bottom_row.addStretch()
        main_layout.addLayout(bottom_row)

        outer.addWidget(main_panel, stretch=1)
        self.setCentralWidget(central)
        self._apply_theme(self._agent.config.THEME)

        self._display_messages = []
        self._render_chat()
        self._do_refresh_history()
        self._refresh_slash_commands()
        active_id = self._agent.memory.active_conversation_id
        for row_index in range(self._history_list.count()):
            item = self._history_list.item(row_index)
            if item.data(Qt.ItemDataRole.UserRole) == active_id:
                self._history_list.setCurrentItem(item)
                self._show_history_item(item)
                break
        self._input.setFocus()

    def _focus_history(self) -> None:
        self._sidebar_toggle.setChecked(True)
        self._history_search.setFocus()
        self._history_search.selectAll()

    def _refresh_workspace_name(self) -> None:
        roots = self._agent.config.ALLOWED_ROOTS
        self._workspace_name.setVisible(bool(roots))
        if hasattr(self, "_workspace_icon"):
            self._workspace_icon.setVisible(bool(roots))
        if roots:
            path = Path(roots[0])
            self._workspace_name.set_title(path.name or str(path))
            self._workspace_name.setToolTip("\n".join(map(str, roots)))

    def _refresh_response_options(self, _enabled: bool = False) -> None:
        active = self._auto_tts_checkbox.isChecked() or self._hands_free_checkbox.isChecked()
        self._btn_response_options.setProperty("active", active)
        self._btn_response_options.style().unpolish(self._btn_response_options)
        self._btn_response_options.style().polish(self._btn_response_options)

    def _set_composer_focus(self, focused: bool) -> None:
        self._composer_surface.setProperty("editing", focused)
        self._composer_surface.style().unpolish(self._composer_surface)
        self._composer_surface.style().polish(self._composer_surface)

    def _apply_theme(self, theme_key: str) -> None:
        palette = self._THEMES.get(theme_key, self._THEMES["codex_dark"])
        self._active_palette = palette
        apply_palette(palette, self._STYLE_TEMPLATE, self._agent.config.LANGUAGE)
        family = interface_font(self._agent.config.LANGUAGE)
        self._chat.setFont(QFont(family, 11))
        self._chat.set_bubble_color(palette['bubble'])
        logo = icon("brand", palette["accent"], palette["mark"])
        self.setWindowIcon(logo)
        self._brand_mark.setPixmap(logo.pixmap(23, 23))
        self._cover.mark.setPixmap(icon("brand", palette["mark"], palette["line"]).pixmap(56, 56))
        self._workspace_icon.setPixmap(icon("folder", palette["muted"]).pixmap(15, 15))
        self._history_delegate.set_colors(palette)
        self._history_list.viewport().update()
        if hasattr(self, "_search_action"):
            self._history_search.removeAction(self._search_action)
            self._search_action.deleteLater()
        self._search_action = self._history_search.addAction(
            icon("search", palette["muted"]), QLineEdit.ActionPosition.LeadingPosition,
        )
        for button, name in self._icon_buttons:
            color = {"primaryButton": "accent_text", "newChat": "accent", "dangerButton": "danger", "startAction": "muted"}.get(button.objectName(), "muted")
            button.setIcon(icon(name, palette[color]))
        self._chat.document().setDefaultStyleSheet(
            f"body {{ color:{palette['text']}; font-family:'{family}'; font-size:15px; }} "
            f"h2 {{ color:{palette['text']}; font-size:22px; font-weight:600; margin-bottom:8px; }} "
            f"h3 {{ color:{palette['accent']}; font-size:12px; font-weight:700; margin-top:16px; }} "
            f"p {{ margin-top:4px; margin-bottom:9px; }} "
            f"hr {{ color:{palette['border']}; }} "
            f"pre {{ background:{palette['code']}; color:{palette['text']}; padding:10px; "
            f"border:1px solid {palette['border']}; border-radius:8px; }} "
            "code { font-family:Consolas, 'Courier New', monospace; } "
            f"blockquote {{ color:{palette['muted']}; border-left:3px solid {palette['accent']}; }} "
            f"a {{ color:{palette['accent']}; }}"
        )

    def _update_attachment_display(self) -> None:
        for chip in self._attachment_chips:
            self._attachment_chips_layout.removeWidget(chip)
            chip.deleteLater()
        self._attachment_chips.clear()
        for index, item in enumerate(self._pending_attachments):
            chip = QPushButton(f"{item['name']}  ×", self._attachment_chips_container)
            chip.setObjectName("attachmentChip")
            chip.setText(chip.fontMetrics().elidedText(str(item["name"]), Qt.TextElideMode.ElideMiddle, 156) + "  ×")
            chip.setToolTip(ui(f"Eki kaldır: {item['path']}"))
            chip.clicked.connect(lambda _checked=False, selected=index: self._remove_attachment(selected))
            self._attachment_chips_layout.insertWidget(
                max(0, self._attachment_chips_layout.count() - 1), chip,
            )
            self._attachment_chips.append(chip)
        self._attachment_row.setVisible(bool(self._pending_attachments))

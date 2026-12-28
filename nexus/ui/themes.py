"""Shared Qt palette and component styles for Nexus Desktop."""

import os
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PyQt6.QtWidgets import QApplication, QDialog, QMainWindow, QWidget

THEMES = {
    "codex_dark": {
        "bubble": "#2e2e30",
        "window": "#111112", "sidebar": "#1a1a1b", "panel": "#242425", "surface": "#303031",
        "text": "#f2f2f1", "muted": "#afafb2", "border": "#303032", "line": "#515154",
        "accent": "#f1f1ef", "accent_text": "#151516", "hover": "#d7d7d6", "selected": "#343436",
        "code": "#19191a", "danger": "#ffb6ae", "danger_bg": "#4b2827", "good": "#bcbcc0",
        "warning": "#ffcc8b", "mark": "#96969b",
    },
    "claude_light": {
        "bubble": "#eff0f2",
        "window": "#ffffff", "sidebar": "#f5f5f5", "panel": "#fafafa", "surface": "#efeff0",
        "text": "#1b1b1d", "muted": "#616166", "border": "#e3e3e5", "line": "#c7c7ca",
        "accent": "#202022", "accent_text": "#ffffff", "hover": "#404043", "selected": "#e7e7e9",
        "code": "#f6f6f7", "danger": "#a62430", "danger_bg": "#fce7ea", "good": "#55555b",
        "warning": "#865111", "mark": "#74747a",
    },
}


def interface_font(language: str) -> str:
    """Choose a font with native glyph coverage for the selected language."""
    if language in {"hi", "bn"}:
        family, filename = "Nirmala UI", "Nirmala.ttc"
    elif language == "zh":
        family, filename = "Microsoft YaHei UI", "msyh.ttc"
    elif language == "ja":
        family, filename = "Yu Gothic UI", "YuGothM.ttc"
    else:
        return "Segoe UI"
    if family not in QFontDatabase.families():
        path = Path("C:/Windows/Fonts") / filename
        if path.is_file():
            QFontDatabase.addApplicationFont(str(path))
    return family if family in QFontDatabase.families() else "Segoe UI"


class WindowsCaptionTheme(QObject):
    """Match native Windows title bars to the current per-window palette."""

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self._app = app
        self.dark = False
        self._api = None
        if os.name == "nt" and app.platformName() == "windows":
            try:
                import ctypes

                self._api = ctypes.WinDLL("dwmapi").DwmSetWindowAttribute
                self._api.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
                self._api.restype = ctypes.c_long
            except (AttributeError, OSError):
                self._api = None

    def apply(self, widget: QWidget) -> None:
        if self._api is None or not widget.isWindow():
            return
        import ctypes

        value = ctypes.c_int(int(self.dark))
        hwnd = int(widget.winId())
        if self._api(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value)) != 0:
            self._api(hwnd, 19, ctypes.byref(value), ctypes.sizeof(value))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(watched, (QMainWindow, QDialog)):
            self.apply(watched)
        return super().eventFilter(watched, event)

    def update(self, dark: bool) -> None:
        self.dark = dark
        for widget in self._app.topLevelWidgets():
            if widget.isVisible() and isinstance(widget, (QMainWindow, QDialog)):
                self.apply(widget)


def apply_palette(colors: dict[str, str], template: str, language: str = "tr") -> None:
    """Menüler ve bağımsız pencereler dahil tüm Qt yüzeylerini eşleştir."""
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return
    if app.style().objectName().lower() != "fusion" and not app.styleSheet():
        app.setStyle("Fusion")
    role = QPalette.ColorRole
    palette = QPalette()
    for key, roles in {
        "panel": [role.Window, role.ToolTipBase],
        "surface": [role.Button, role.AlternateBase],
        "window": [role.Base],
        "text": [role.Text, role.WindowText, role.ToolTipText, role.ButtonText],
        "muted": [role.PlaceholderText],
        "accent": [role.Link, role.LinkVisited, role.Highlight],
        "accent_text": [role.HighlightedText],
        "line": [role.Mid, role.Light],
        "border": [role.Dark, role.Shadow],
    }.items():
        for item in roles:
            palette.setColor(item, QColor(colors[key]))
    if hasattr(role, "Accent"):
        palette.setColor(role.Accent, QColor(colors["accent"]))
    for item in (role.Text, role.WindowText, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, item, QColor(colors["muted"]))
    app.setPalette(palette)
    family = interface_font(language)
    app.setFont(QFont(family, 10))
    template = template.replace("@font@", family)
    for key, value in colors.items():
        template = template.replace(f"@{key}@", value)
    app.setStyleSheet(template)
    caption_theme = getattr(app, "_nexus_caption_theme", None)
    if caption_theme is None:
        caption_theme = WindowsCaptionTheme(app)
        app.installEventFilter(caption_theme)
        app._nexus_caption_theme = caption_theme
    caption_theme.update(QColor(colors["window"]).lightness() < 128)


STYLE_TEMPLATE = """
    QWidget { color: @text@; font-family: "@font@"; font-size: 13px;
        selection-background-color: @accent@; selection-color: @accent_text@; }
    QMainWindow, QWidget#central, QWidget#sidebar { background: @sidebar@; }
    QWidget#workspace { background: @window@; border: 1px solid @border@; border-radius: 12px; }
    QFrame#inspection { border: none; border-left: 1px solid @line@; background: @panel@; }
    QPlainTextEdit#inspectionText { border: none; background: @panel@; color: @text@;
        font-family: Consolas; font-size: 13px; padding: 5px 0; }
    QPlainTextEdit#inspectionText:focus { border-bottom: 1px solid @accent@; }
    QLabel#workspaceName { color: @muted@; font-size: 11px; }
    QWidget#composerBase { background: @sidebar@; border: 1px solid @border@; border-radius: 17px; }
    QWidget#composer { background: @panel@; border: 1px solid @line@; border-radius: 15px; }
    QWidget#composer[editing="true"] { border-color: @mark@; }
    QLabel { background: transparent; border: none; }
    QLabel#brandTitle { font-size: 19px; font-weight: 600; }
    QLabel#coverTitle { font-size: 25px; font-weight: 500; }
    QLabel#brandMark { background: transparent; }
    QLabel#pageTitle { font-size: 14px; font-weight: 600; }
    QLabel#sectionTitle { color: @muted@; font-size: 11px; font-weight: 600; letter-spacing: 0.6px; }
    QLabel#footerNote { color: @muted@; font-size: 11px; }
    QLabel#status { color: @muted@; font-size: 12px; }
    QLabel#status[error="true"] { color: @danger@; }
    QLabel#connectionStatus { color: @muted@; font-size: 12px; padding: 2px 4px; }
    QLabel#connectionStatus[ready="true"] { color: @good@; }
    QLabel#connectionStatus[warning="true"] { color: @warning@; }
    QLabel#setupNotice { background: @panel@; color: @warning@; border-left: 2px solid @warning@; padding: 9px; }
    QPushButton#startAction { color: @muted@; border: 1px solid transparent; background: transparent;
        border-radius: 7px; padding: 5px 8px; font-size: 13px; font-weight: 400; }
    QPushButton#startAction:hover { background: @surface@; }
    QPushButton#startAction:focus { border-color: @accent@; }
    QPushButton#newChat { background: @surface@; color: @text@; text-align: left; padding: 5px 9px;
        border: 1px solid transparent; border-radius: 7px; font-weight: 600; }
    QPushButton#newChat:hover, QPushButton#newChat:focus { background: @surface@; border-color: @accent@; }
    QWidget#sidebarFooter { border-top: 1px solid @border@; }
    QDialog, QMessageBox, QDockWidget { background-color: @panel@; color: @text@; }
    QDialog QLabel, QMessageBox QLabel { color: @text@; background: transparent; }
    QMessageBox QLabel { padding: 6px; }
    QMessageBox QPushButton, QDialogButtonBox QPushButton { min-width: 72px; }
    QSlider#memorySlider::groove:horizontal { height: 4px; border-radius: 2px; background: @line@; }
    QSlider#memorySlider::sub-page:horizontal { background: @muted@; border-radius: 2px; }
    QSlider#memorySlider::handle:horizontal { width: 12px; margin: -4px 0; border-radius: 6px; background: @text@; }
    QSlider#memorySlider::handle:horizontal:focus { border: 2px solid @mark@; }
    QSlider#memorySlider::handle:horizontal:disabled { background: @muted@; }
    QLabel#memorySplit { padding-top: 8px; border-top: 1px solid @border@; }
    QLabel#memoryResult { padding: 6px; background-color: @surface@; }
    QLabel#dialogTitle { font-size: 21px; font-weight: 600; }
    QLabel#settingsPageTitle { font-size: 17px; font-weight: 600; }
    QDialog QLabel#settingLabel { color: @muted@; font-size: 13px; }
    QLabel#description { color: @muted@; font-size: 13px; }
    QPlainTextEdit#detail, QLabel#detail { background: @window@; color: @text@; border: 1px solid @border@;
        border-radius: 4px; padding: 12px; }
    QLineEdit, QAbstractSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QListView, QTableView {
        background: @window@; color: @text@; border: 1px solid @border@; border-radius: 4px;
        padding: 6px 9px; }
    QLineEdit, QAbstractSpinBox, QComboBox { min-height: 20px; placeholder-text-color: @muted@; }
    QPlainTextEdit { placeholder-text-color: @muted@; }
    QComboBox QLineEdit, QAbstractSpinBox QLineEdit { background: transparent; border: none; padding: 0; }
    QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus { border-color: @accent@; }
    QComboBox:hover, QAbstractSpinBox:hover, QLineEdit:hover { border-color: @line@; }
    QComboBox::drop-down { width: 24px; border: none; }
    QComboBox QAbstractItemView { background: @panel@; color: @text@; padding: 4px; outline: 0; }
    QComboBox#modelSelector, QDoubleSpinBox#temperatureSelector, QComboBox#themeBox {
        background: transparent; border-color: transparent; padding: 4px 8px; font-size: 12px; }
    QComboBox#modelSelector { min-width: 100px; font-weight: 600; }
    QDoubleSpinBox#temperatureSelector { min-width: 135px; margin: 4px; background: @window@;
        border: 1px solid @line@; color: @text@; }
    QComboBox#modelSelector:hover, QComboBox#themeBox:hover, QDoubleSpinBox#temperatureSelector:hover {
        background: @surface@; border-color: @border@; }
    QComboBox#modelSelector:focus, QComboBox#themeBox:focus, QDoubleSpinBox#temperatureSelector:focus {
        border-color: @accent@; }
    QCheckBox { spacing: 7px; color: @text@; }
    QWidget#central QCheckBox { color: @muted@; font-size: 12px; }
    QCheckBox::indicator { width: 16px; height: 16px; }
    QCheckBox::indicator:unchecked { border-radius: 5px; border: 1px solid @muted@; background: @window@; }
    QCheckBox::indicator:unchecked:hover { border-color: @accent@; }
    QCheckBox::indicator:checked { border: 1px solid @accent@; border-radius: 5px; background: @accent@; }
    QListWidget#reviewFiles::indicator:unchecked, QTableWidget#modelComparison::indicator:unchecked {
        border: 1px solid @muted@; border-radius: 3px; background: @window@;
    }
    QListWidget { outline: none; padding: 4px; }
    QListWidget#history { border: none; padding: 0; background: transparent; }
    QListWidget::item { padding: 10px; border-radius: 8px; margin: 1px 0; }
    QListWidget#settingsNavigation { background: @sidebar@; border: none; border-radius: 0; padding: 5px; }
    QListWidget#settingsNavigation::item { padding: 8px 9px; border-radius: 3px; font-weight: 500; }
    QListWidget#settingsNavigation::item:selected { background: @selected@; color: @text@; border-left: 3px solid @accent@; }
    QListWidget::item:hover { background: @surface@; }
    QListWidget::item:selected, QTableView::item:selected { background: @selected@; color: @text@; }
    QLineEdit#historySearch { background: @window@; border-radius: 7px; padding: 5px 7px; }
    QTableView { gridline-color: @border@; alternate-background-color: @panel@; padding: 2px; }
    QHeaderView::section, QTableCornerButton::section { background: @surface@; color: @text@;
        padding: 7px; border: none; border-bottom: 1px solid @line@; }
    QTabWidget::pane { border: none; border-top: 1px solid @border@; }
    QTabBar::tab { color: @muted@; padding: 11px 16px; border-bottom: 2px solid transparent; }
    QTabBar::tab:selected { border-color: @accent@; color: @accent@; font-weight: 600; }
    QTabBar::tab:hover { background: @surface@; }
    QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
    QTextEdit#chat { background: @window@; border: none; padding: 4px 12px; font-size: 15px; }
    QWidget#thoughtPanel { background: @panel@; border: 1px solid @border@; border-radius: 4px; }
    QTextEdit#thinkingBox { background: @window@; color: @muted@; border: 1px solid @border@; padding: 10px; }
    QPlainTextEdit#approvalDetails { font-family: Consolas, monospace; padding: 12px; }
    QPlainTextEdit#promptInput { background: transparent; border: none; padding: 5px 6px; font-size: 15px; }
    QPushButton { background: @surface@; color: @text@; border: 1px solid @line@;
        border-radius: 4px; padding: 6px 12px; min-height: 18px; font-weight: 500; }
    QPushButton:hover { background: @selected@; border-color: @accent@; }
    QPushButton:focus { border-color: @accent@; }
    QPushButton:pressed { background: @window@; }
    QPushButton#utilityButton, QPushButton#iconButton, QPushButton#navButton {
        border: 1px solid transparent; background: transparent; padding: 6px; }
    QPushButton#navButton { text-align: left; padding: 5px 9px; border-radius: 7px; }
    QPushButton#utilityButton:hover, QPushButton#iconButton:hover, QPushButton#navButton:hover {
        background: @surface@; color: @text@; }
    QPushButton#utilityButton:focus, QPushButton#iconButton:focus, QPushButton#navButton:focus {
        border-color: @accent@; }
    QPushButton#iconButton::menu-indicator { width: 0px; }
    QPushButton#responseOptions { border: 1px solid transparent; background: transparent;
        color: @muted@; padding: 4px 7px; font-size: 12px; }
    QPushButton#responseOptions:hover, QPushButton#responseOptions:focus { border-color: @accent@; }
    QPushButton#responseOptions[active="true"] { color: @accent@; background: @selected@; }
    QPushButton#primaryButton { background: @accent@; color: @accent_text@; border: none;
        font-weight: 600; border-radius: 4px; }
    QPushButton#primaryButton:hover { background: @hover@; }
    QPushButton#primaryButton:pressed { background: @accent@; }
    QPushButton#attachmentChip { background: @surface@; border: 1px solid @line@; border-radius: 4px; font-size: 12px; }
    QPushButton#dangerButton, QDialogButtonBox QPushButton#dangerButton { background: @danger_bg@; color: @danger@; border-color: @danger_bg@; font-weight: 600; }
    QPushButton#dangerButton:hover { border-color: @danger@; }
    QPushButton#primaryButton:disabled, QPushButton#dangerButton:disabled,
    QPushButton#newChat:disabled, QPushButton#startAction:disabled,
    QPushButton:disabled, QComboBox:disabled, QLineEdit:disabled, QAbstractSpinBox:disabled {
        color: @muted@; background: @surface@; border-color: @border@; }
    QPushButton#primaryButton:focus { border: 1px solid @text@; }
    QWidget#composer QPushButton#primaryButton, QWidget#composer QPushButton#dangerButton {
        border-radius: 15px; padding: 0; }
    QWidget#composer QPushButton#primaryButton:focus { border: 2px solid @mark@; }
    QProgressBar { background: @surface@; color: @text@; border: none; border-radius: 3px; }
    QProgressBar::chunk { background: @accent@; border-radius: 3px; }
    QScrollBar:vertical { width: 9px; background: transparent; margin: 0; }
    QScrollBar:horizontal { height: 9px; background: transparent; margin: 0; }
    QScrollBar::handle { background: @line@; border-radius: 4px; min-height: 24px; min-width: 24px; }
    QScrollBar::handle:hover { background: @muted@; }
    QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
    QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
    QMenu { background: @panel@; color: @text@; border: 1px solid @line@; padding: 6px; }
    QMenu::item { padding: 8px 26px 8px 24px; border-radius: 6px; }
    QMenu::item:selected { background: @selected@; }
    QMenu::item:disabled { color: @muted@; }
    QMenu::separator { background: @border@; height: 1px; margin: 5px; }
    QToolTip { background: @surface@; color: @text@; border: 1px solid @line@; padding: 6px; }
    """

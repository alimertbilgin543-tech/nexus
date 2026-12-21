from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QByteArray, QStringListModel, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFocusEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
    QTextDocumentFragment,
    QTextFormat,
    QTextFrameFormat,
)
from PyQt6.QtWidgets import QCompleter, QPlainTextEdit, QTextBrowser, QTextEdit


class PromptInput(QPlainTextEdit):
    """Çok satırlı mesaj alanı; Ctrl+Enter mesajı gönderir."""

    submit_requested = pyqtSignal()
    files_dropped = pyqtSignal(list)
    focus_changed = pyqtSignal(bool)

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._slash_model = QStringListModel([
            "/ozetle", "/kod-incele", "/git-incele", "/rag", "/temizle",
        ], self)
        self._slash_completer = QCompleter(self._slash_model, self)
        self._slash_completer.setWidget(self)
        self._slash_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._slash_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._slash_completer.activated.connect(self._insert_slash_completion)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFixedHeight(68)
        self.textChanged.connect(self._fit_height)

    def _fit_height(self) -> None:
        # QPlainTextDocumentLayout measures wrapped visual lines in document units.
        lines = max(1, int(self.document().documentLayout().documentSize().height()))
        height = max(68, min(132, lines * self.fontMetrics().lineSpacing() + 24))
        if self.height() != height:
            self.setFixedHeight(height)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self._fit_height()

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self.focus_changed.emit(True)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self.focus_changed.emit(False)

    def set_slash_commands(self, commands: list[str]) -> None:
        unique = sorted({f"/{item.lstrip('/')}" for item in commands if item.strip()})
        self._slash_model.setStringList(unique)

    def _slash_prefix(self) -> str:
        cursor = self.textCursor()
        cursor.movePosition(cursor.MoveOperation.StartOfBlock, cursor.MoveMode.KeepAnchor)
        before = cursor.selectedText()
        if not before or before[-1].isspace():
            return ""
        prefix = before.rsplit(None, 1)[-1]
        return prefix if prefix.startswith("/") else ""

    def _insert_slash_completion(self, completion: str) -> None:
        prefix = self._slash_prefix()
        if not prefix or not completion:
            return
        cursor = self.textCursor()
        cursor.movePosition(cursor.MoveOperation.Left, cursor.MoveMode.KeepAnchor, len(prefix))
        cursor.insertText(completion + " ")
        self.setTextCursor(cursor)
        self._slash_completer.popup().hide()

    def _update_slash_completion(self) -> None:
        prefix = self._slash_prefix()
        if not prefix:
            self._slash_completer.popup().hide()
            return
        self._slash_completer.setCompletionPrefix(prefix)
        popup = self._slash_completer.popup()
        if self._slash_completer.completionCount() == 0:
            popup.hide()
            return
        popup.setCurrentIndex(self._slash_completer.completionModel().index(0, 0))
        rectangle = self.cursorRect()
        rectangle.setWidth(popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width())
        self._slash_completer.complete(rectangle)

    def dragEnterEvent(self, event: Any) -> None:  # type: ignore[override]
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: Any) -> None:  # type: ignore[override]
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def keyPressEvent(self, event: Any) -> None:  # type: ignore[override]
        if (self._slash_completer.popup().isVisible()
                and event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab}):
            self._insert_slash_completion(self._slash_completer.currentCompletion())
            return
        if (event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter}
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.submit_requested.emit()
            return
        super().keyPressEvent(event)
        self._update_slash_completion()

class ChatTextEdit(QTextEdit):
    """Sohbet içindeki küçük kod kopyalama bağlantılarını yakalar."""

    copy_requested = pyqtSignal(str)
    regenerate_requested = pyqtSignal()
    edit_requested = pyqtSignal()
    speak_requested = pyqtSignal()
    save_code_requested = pyqtSignal(str)
    preview_requested = pyqtSignal(str)

    _bubble_width = QTextFormat.Property.UserProperty.value + 1
    _padding = 12
    _bubble_color = QColor()

    def insert_user_message(self, cursor: QTextCursor, content: str) -> None:
        """Balonun metni ana belgede kalır. Arama, seçim ve bağlantılar korunur."""
        body = QTextDocument()
        body.setDefaultFont(self.document().defaultFont())
        body.setDocumentMargin(0)
        body.setMarkdown(content)
        if body.isEmpty() and content.strip():
            body.setPlainText(content)
        block = body.begin()
        while block.isValid():
            fmt = block.blockFormat()
            fmt.setTopMargin(0 if block == body.begin() else 3)
            fmt.setBottomMargin(0)
            fmt.setLineHeight(116, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            QTextCursor(block).setBlockFormat(fmt)
            block = block.next()

        frame_format = QTextFrameFormat()
        frame_format.setPadding(self._padding)
        frame_format.setProperty(self._bubble_width, round(body.idealWidth()) + 2 * self._padding + 4)
        cursor.removeSelectedText()
        frame = cursor.insertFrame(frame_format)
        frame.firstCursorPosition().insertFragment(QTextDocumentFragment(body))

        # Qt çerçeveden sonra boş bir paragraf ekler. Fazladan bir satır bırakma.
        cursor.setPosition(frame.lastPosition() + 1)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(1, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
        cursor.setBlockFormat(fmt)

    def set_bubble_color(self, color: str) -> None:
        self._bubble_color = QColor(color)
        self.viewport().update()

    def fit_user_messages(self) -> None:
        doc = self.document()
        available = self.viewport().width() - 2 * doc.documentMargin()
        if available <= 0:
            return
        limit = available * (0.82 if available < 520 else 0.76)
        for frame in doc.rootFrame().childFrames():
            fmt = frame.frameFormat()
            if not fmt.hasProperty(self._bubble_width):
                continue
            width = min(limit, fmt.intProperty(self._bubble_width))
            left = round(available - width)
            if fmt.leftMargin() != left:
                fmt.setLeftMargin(left)
                frame.setFrameFormat(fmt)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.fit_user_messages()

    def paintEvent(self, event: QPaintEvent) -> None:
        doc = self.document()
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._bubble_color)
        painter.translate(-self.horizontalScrollBar().value(), -self.verticalScrollBar().value())
        for frame in doc.rootFrame().childFrames():
            fmt = frame.frameFormat()
            if not fmt.hasProperty(self._bubble_width):
                continue
            rect = doc.documentLayout().frameBoundingRect(frame)
            if rect.bottom() < self.verticalScrollBar().value():
                continue
            if rect.top() > self.verticalScrollBar().value() + self.viewport().height():
                break
            rect.adjust(fmt.leftMargin(), 0, 0, 0)
            painter.drawRoundedRect(rect, 17, 17)
        painter.end()
        super().paintEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            anchor = self.anchorAt(event.position().toPoint())
            if anchor.startswith("nexus-copy:"):
                self.copy_requested.emit(anchor.partition(":")[2])
                event.accept()
                return
            if anchor == "nexus-regenerate:latest":
                self.regenerate_requested.emit()
                event.accept()
                return
            if anchor == "nexus-edit:latest":
                self.edit_requested.emit()
                event.accept()
                return
            if anchor == "nexus-speak:latest":
                self.speak_requested.emit()
                event.accept()
                return
            if anchor.startswith("nexus-save-code:"):
                self.save_code_requested.emit(anchor[len("nexus-save-code:"):])
                event.accept()
                return
            if anchor.startswith("nexus-preview:"):
                self.preview_requested.emit(anchor[len("nexus-preview:"):])
                event.accept()
                return
        super().mouseReleaseEvent(event)


class SafePreviewBrowser(QTextBrowser):
    """Offline text browser that refuses all external image/style resources."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)

    def loadResource(self, resource_type: int, name: Any) -> Any:  # type: ignore[override]
        return QByteArray()

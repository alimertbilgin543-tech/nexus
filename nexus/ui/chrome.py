"""Reusable presentation widgets for the conversation workspace."""

import re

from PyQt6.QtCore import QModelIndex, QRect, QSize, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QResizeEvent,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QLabel,
    QListWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionButton,
    QStyleOptionComboBox,
    QStyleOptionViewItem,
    QStylePainter,
)

from nexus.ui.i18n import ui
from nexus.ui.icons import icon


class Selector(QComboBox):
    """Tema geçişlerinde okunaklı kalan açılır liste oku."""

    def _model_caption(self, text: str) -> str:
        width = max(0, self.width() - 46)
        metrics = self.fontMetrics()
        if self.currentData() and not text.startswith("API · "):
            text = text.rsplit("/", 1)[-1].removesuffix(":latest")
            size = re.search(r"(?i)(?<![a-z0-9])\d+(?:\.\d+)?[bm]\b", text)
            if size and metrics.horizontalAdvance(text) > width:
                suffix = " · " + size.group()
                prefix = text[:size.start()].rstrip("-_: ")
                if prefix and metrics.horizontalAdvance(suffix) + 24 <= width:
                    return metrics.elidedText(
                        prefix, Qt.TextElideMode.ElideRight, width - metrics.horizontalAdvance(suffix),
                    ) + suffix
        return metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, width)

    def paintEvent(self, event: QPaintEvent) -> None:
        if self.objectName() == "modelSelector":
            option = QStyleOptionComboBox()
            self.initStyleOption(option)
            option.currentText = self._model_caption(option.currentText)
            control = QStylePainter(self)
            control.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
            control.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
            control.end()
        else:
            super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.WindowText), 1.5))
        painter.translate(14 if self.isRightToLeft() else self.width() - 14, self.height() // 2)
        painter.drawLine(-4, -2, 0, 2)
        painter.drawLine(0, 2, 4, -2)


class Toggle(QCheckBox):
    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if not self.isChecked():
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(rect.center())
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.HighlightedText), 2))
        painter.drawLine(-4, 0, -1, 3)
        painter.drawLine(-1, 3, 5, -3)


class ConnectionLabel(QLabel):
    def setText(self, text: str) -> None:
        self._source = text
        ready = text == "Ollama bağlı"
        self.setProperty("ready", ready)
        self.setProperty("warning", text in {"Ollama bağlantısı yok", "Model bulunamadı", "Seçili model bulunamadı"})
        self._caption = "●  " + ui(text) if ready else ui(text)
        self.setAccessibleName(self._caption)
        super().setText(self._caption)
        self.style().unpolish(self)
        self.style().polish(self)
        self.updateGeometry()
        self._fit_caption()

    def sizeHint(self) -> QSize:
        caption = getattr(self, "_caption", self.text())
        return QSize(min(200, max(106, self.fontMetrics().horizontalAdvance(caption) + 20)), 30)

    def minimumSizeHint(self) -> QSize:
        return QSize(106, 30)

    def _fit_caption(self) -> None:
        caption = getattr(self, "_caption", self.text())
        super().setText(self.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideRight, max(40, self.width() - 10)))

    def refresh_language(self) -> None:
        self.setText(getattr(self, "_source", self.text()))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_caption()


class ConversationTitle(QLabel):
    def set_title(self, title: str) -> None:
        self._title = title
        self.setToolTip(title)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(self.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, self.width()))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.set_title(getattr(self, "_title", self.text()))


class HistoryDelegate(QStyledItemDelegate):
    def __init__(self, parent: QListWidget, colors: dict[str, str]) -> None:
        super().__init__(parent)
        self.set_colors(colors)

    def set_colors(self, colors: dict[str, str]) -> None:
        self.colors = colors
        self.icons = {
            "pin": icon("pin", colors["accent"]),
        }

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(120, 34)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(1, 2, -2, -2)
        active = bool(option.state & QStyle.StateFlag.State_Selected)
        if active or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.colors["selected" if active else "surface"]))
            painter.drawRoundedRect(rect, 6, 6)
        if option.state & QStyle.StateFlag.State_HasFocus:
            painter.setPen(QPen(QColor(self.colors["accent"]), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 3, 3)
        pinned = index.data(Qt.ItemDataRole.UserRole + 1)
        if pinned:
            pin_x = rect.x() + 10 if option.direction == Qt.LayoutDirection.RightToLeft else rect.right() - 25
            self.icons["pin"].paint(painter, QRect(pin_x, rect.y() + 8, 15, 15))
        title = str(index.data()).partition("\n")[0]
        info = "" if pinned else str(index.data(Qt.ItemDataRole.UserRole + 2) or "")
        rtl = option.direction == Qt.LayoutDirection.RightToLeft
        area = rect.adjusted(9, 0, -9, 0)
        end = Qt.AlignmentFlag.AlignLeft if rtl else Qt.AlignmentFlag.AlignRight
        start = Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
        font = QFont(option.font)
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QColor(self.colors["muted"]))
        painter.drawText(area, align | end, info)
        space = 22 if pinned else QFontMetrics(font).horizontalAdvance(info) + 9
        area.adjust(space if rtl else 0, 0, 0 if rtl else -space, 0)
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold if active else QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(self.colors["text"]))
        painter.drawText(area, align | start, QFontMetrics(font).elidedText(
            title, Qt.TextElideMode.ElideRight, area.width(),
        ))
        painter.restore()

"""Nexus'un tema renkleriyle çizilen çizgi simgeleri."""

from PyQt6.QtCore import QByteArray, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

_PATHS = {
    "sidebar": "M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z M9 4v16",
    "clock": "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M12 7v5l3 2",
    "inspection": "M3 4h18v16H3z M14 4v16",
    "compose": "M13 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-8 M9 15l1-4 9-9 3 3-9 9z",
    "tools": "M4 3h6v7H3V4z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
    "chat": "M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 3v-3H3V6a2 2 0 0 1 2-2Z",
    "pin": "M14 3l7 7-4 1-4 5v3l-8-8h3l5-4z M9 15l-6 6",
    "search": "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6",
    "refresh": "M20 11a8 8 0 1 0-1 5 M20 4v7h-7",
    "export": "M12 15V3m-5 5 5-5 5 5 M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5",
    "summary": "M4 5h16 M4 10h12 M4 15h6 M17 14v7m-3.5-3.5h7",
    "settings": "M3 7h5m4 0h9M3 17h10m4 0h4M12 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    "more": "M5 12h.1 M12 12h.1 M19 12h.1",
    "attach": "M21 10l-9 9a6 6 0 0 1-8-9l8-8a4 4 0 0 1 6 6l-9 9a2 2 0 0 1-3-3l9-9",
    "screen": "M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0",
    "mic": "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 11v1a7 7 0 0 0 14 0v-1M12 19v3",
    "mute": "M11 4L6 9H3v6h3l5 5zM16 10l5 5m0-5-5 5",
    "send": "M12 21V4M4 12l8-8 8 8",
    "stop": "M5 5h14v14H5z",
    "trash": "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7",
    "lock": "M5 10h14v11H5z M8 10V7a4 4 0 1 1 8 0v3 M12 14v3",
    "sound": "M3 10v4M8 5v14M13 2v20M18 7v10M22 10v4",
    "model": "M12 2l9 5v10l-9 5-9-5V7z M3 7l9 5 9-5M12 12v10",
    "folder": "M3 5h7l2 3h9v12H3z",
    "plus": "M12 5v14M5 12h14",
}


def icon(name: str, color: str, secondary: str = "") -> QIcon:
    if name == "brand":
        shapes = (
            f'<path fill="{color}" d="M3 3h4l10 11V3h4v18h-4L7 10v11H3z"/>'
            f'<path fill="{secondary or color}" d="M9 3h4l2 2v6l-6-7zM15 21h-4l-2-2v-6l6 7z"/>'
        )
    else:
        width = 3.6 if name == "more" else 1.7
        shapes = (f'<path d="{_PATHS[name]}" fill="none" stroke="{color}" '
                  f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>')
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{shapes}</svg>'
    target = QPixmap(96, 96)
    target.fill(Qt.GlobalColor.transparent)
    painter = QPainter(target)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return QIcon(target)

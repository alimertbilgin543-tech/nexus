"""Run with NexusDesktop.exe --nexus-python-worker <this file>."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from PyQt6.QtCore import QByteArray
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication

from nexus.core.config import Config, user_data_directory
from nexus.core.edition import is_text_beta


def main() -> None:
    assert is_text_beta()
    assert Path(user_data_directory()).name == "NexusTextBeta2"
    config = Config()
    assert not config.AUTO_WEB_SEARCH and not config.VOICE_RESPONSE_ENABLED
    for name in ("vosk", "pygame", "pyaudio", "speech_recognition", "edge_tts", "ddgs", "primp"):
        assert importlib.util.find_spec(name) is None, name
    app = QApplication.instance() or QApplication([])
    svg = QByteArray(
        b'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="9">'
        b'<rect width="12" height="9" fill="#FF0000"/></svg>'
    )
    renderer = QSvgRenderer(svg)
    assert renderer.isValid()
    size = renderer.defaultSize()
    image = QImage(12, 9, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    assert image.pixelColor(4, 4).red() == 255
    print(f"SVG default size: {size.width()}x{size.height()}")
    print("Portable text beta raster and dependency probe passed")
    app.processEvents()


if __name__ == "__main__":
    main()

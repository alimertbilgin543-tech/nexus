from __future__ import annotations

import sys
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication

from nexus import __version__
from nexus.core.config import Config
from nexus.ui.main_window import NexusWindow


def first_launch(config: Config) -> bool:
    return not any(Path(filename).exists() for filename in (
        config.DATABASE_FILE, config.SETTINGS_FILE, config.HISTORY_FILE, config.MEMORY_FILE,
    ))


def main() -> None:
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    app = QApplication(sys.argv)
    app.setApplicationName("Nexus Desktop")
    app.setApplicationVersion(__version__)
    fresh = first_launch(Config())
    window = NexusWindow()
    window.setWindowTitle(f"Nexus Desktop {__version__}")
    window.show()
    if fresh:
        QTimer.singleShot(0, window._show_setup_guide)
    result = app.exec()
    # Destroy native child windows while Qt and its Windows platform plugin
    # still exist, even if signal closures keep Python references alive.
    if not sip.isdeleted(window):
        sip.delete(window)
    raise SystemExit(result)

if __name__ == "__main__":
    main()

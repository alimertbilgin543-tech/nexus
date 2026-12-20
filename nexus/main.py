from __future__ import annotations

import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from nexus.ui.main_window import NexusWindow


def main() -> None:
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs)
    app = QApplication(sys.argv)
    app.setApplicationName("Nexus Desktop")
    window = NexusWindow()
    window.show()
    raise SystemExit(app.exec())

if __name__ == "__main__":
    main()

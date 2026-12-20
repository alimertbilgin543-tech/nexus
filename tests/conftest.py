"""Shared lifetime for the Qt application used by offscreen UI tests."""

from collections.abc import Iterator

import pytest


@pytest.fixture(scope="session")
def qt_app() -> Iterator[object]:
    # Qt supports one application per process. Recreating it in each test can
    # leave platform-dependent font and style caches referring to old objects.
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app
    app.processEvents()

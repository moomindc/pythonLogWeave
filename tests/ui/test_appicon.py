"""
The application icon.

`ui.app` is the only module that creates a `QApplication`, so it is also where
the process's identity is set -- and the icon is the part of that which is
easy to lose silently: every layout this program ships in finds the file by a
different route (package data in a wheel, `--add-data` in the frozen build, the
source tree in a checkout), and losing it costs no error, just a default icon
nobody looks at twice. `tests/unit/test_build_exe.py` covers the two routes
that need no Qt.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6", reason="GUI layer; the engine job installs no Qt")

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from logweave.ui import app as app_module  # noqa: E402


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    yield existing or QApplication([])


def test_the_icon_sits_beside_the_module_that_loads_it():
    """
    The path is resolved from `__file__`, which is what makes one expression
    work in a checkout, a wheel and a PyInstaller bundle alike.
    """
    assert app_module.ICON.name == "logweave.ico"
    assert app_module.ICON.parent == app_module.Path(app_module.__file__).parent
    assert app_module.ICON.exists()


def test_identify_sets_a_real_window_icon(app):
    app_module._identify(app)

    icon = app.windowIcon()
    assert not icon.isNull()
    # Loaded, not merely referenced: a missing file still yields a QIcon.
    assert icon.availableSizes(), "the icon carries no bitmaps"
    assert QSize(16, 16) in icon.availableSizes()


def test_identify_is_quiet_when_the_icon_is_missing(app, monkeypatch, tmp_path):
    """
    A wheel built before the package-data entry, or a stripped bundle, must
    start -- without an icon rather than not at all.
    """
    monkeypatch.setattr(app_module, "ICON", tmp_path / "absent.ico")
    app_module._identify(app)  # must not raise

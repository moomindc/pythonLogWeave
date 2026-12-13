"""
`LogWeave --selfcheck`: the packaging smoke test.

`packaging/build.ps1` runs the frozen exe with this flag after every build. A
build that succeeds can still ship broken -- a module PyInstaller missed, the
icon or the licence texts left out of the bundle -- and none of that shows until
someone double-clicks it. This builds the real window, opens a real log through
the real indexing path, and checks the files the bundle must carry, then prints
`self-check OK` and exits 0, or names what failed and exits 1.

It never touches the user's state: settings go to a throwaway ini file and the
sidecar cache to a temp directory, both deleted on the way out, and the window
is drawn on Qt's offscreen platform so nothing appears on the desktop.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

TIMEOUT_S = 20.0

LOG_LINES = (
    "2026-01-01 00:00:00.000000 INFO selfcheck started\n"
    "2026-01-01 00:00:01.000000 WARN selfcheck halfway\n"
    "2026-01-01 00:00:02.000000 ERROR selfcheck finished\n"
)


def run() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from .. import licensing
    from ..index import sidecar
    from ..source import poller
    from . import settings
    from .app import ICON
    from .mainwindow import MainWindow

    problems: list[str] = []
    # The session keeps its sidecar memory-mapped until the process ends, so on
    # Windows the index file cannot be deleted yet; leave it to the OS's temp
    # clean-up rather than fail a passing check over a few KB.
    with tempfile.TemporaryDirectory(prefix="logweave-selfcheck-",
                                     ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        ini = root / "settings.ini"
        saved = settings.store, sidecar.cache_root
        settings.store = lambda: QSettings(str(ini), QSettings.Format.IniFormat)
        sidecar.cache_root = lambda: root / "index"

        log = root / "selfcheck.log"
        log.write_text(LOG_LINES, encoding="utf-8")

        app = QApplication.instance() or QApplication(sys.argv[:1])
        try:
            window = MainWindow()
            window.show()
            # The real path: indexing on a worker thread (NFR-5), so turn the
            # event loop until the rows arrive rather than opening synchronously.
            window.open_paths([log])
            deadline = time.monotonic() + TIMEOUT_S
            while window.session.total_rows < 3 and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.02)
            rows = window.session.total_rows
            if rows != 3:
                problems.append(f"opened a 3-line log and got {rows} rows "
                                f"within {TIMEOUT_S:.0f}s")
            window.session.close()
            window.close()
            window.deleteLater()
            app.processEvents()
        except Exception as exc:  # noqa: BLE001 - any failure is the answer
            problems.append(f"{type(exc).__name__}: {exc}")
        finally:
            poller.shutdown_default()
            settings.store, sidecar.cache_root = saved

    if not ICON.exists():
        problems.append(f"icon missing: {ICON}")
    for name in ("LGPL-3.0.txt", "GPL-3.0.txt"):
        if not licensing.bundled(name).strip():
            problems.append(f"licence text missing from the bundle: {name}")

    if problems:
        for problem in problems:
            print(f"self-check FAILED: {problem}", file=sys.stderr)
        return 1
    print("self-check OK")
    return 0

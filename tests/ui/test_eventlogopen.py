"""
Opening an Event Log without freezing the window -- SPEC 18.10a, M10b'.

This is the test of M10b''s premise, so it is written as the complaint was: a
heartbeat timer counts how often the GUI thread gets a turn while a channel
renders. Before the render moved to the worker the answer was *none* for eleven
seconds.

Asserting the stall rather than the duration is deliberate. How long a channel
takes depends on the machine and on what Windows has been logging; whether the
window is answering while it happens does not.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6", reason="GUI layer; the engine job installs no Qt")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from logweave.session.session import Session  # noqa: E402
from logweave.ui.mainwindow import MainWindow  # noqa: E402

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32", reason="needs the Windows Event Log service"
)

CAP = 1500
"""
Events to read. Enough to take long enough to matter -- at 250-300 us an event
(SPEC 18.5) this is most of a second -- without making the suite slow.
"""

LOCATOR = f"evt:System?hours=0&max={CAP}"


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    yield existing or QApplication([])


@pytest.fixture
def window(app, tmp_path):
    """
    A window whose session caches entirely into `tmp_path`.

    **The isolation is what makes these two tests mean anything.** M10c made a
    channel spill *durable* (SPEC 18.3), so a window on the shared cache finds
    an earlier run's spill and continues it rather than rendering -- which is
    exactly the right product behaviour, and leaves a test that asserts on a
    render asserting on one that never happened. These want the cold path.
    """
    w = MainWindow(Session(cache_root=tmp_path), background=True)
    yield w
    w.close()
    w.deleteLater()


def drain_until_open(app, window, timeout_s=120) -> None:
    """Spin the event loop until the source lands, as a real window would."""
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline and not window.session.sources:
        app.processEvents()


@WINDOWS_ONLY
def test_the_window_keeps_turning_while_a_channel_renders(app, window):
    beats: list[float] = []
    heart = QTimer()
    heart.setInterval(10)
    heart.timeout.connect(lambda: beats.append(time.perf_counter()))
    heart.start()

    window.open_paths([Path(LOCATOR)])
    drain_until_open(app, window)
    heart.stop()

    assert window.session.sources, "the channel never opened"
    assert window.session.sources[0].index.n == CAP
    assert window.session.sources[0].meta.alias == "System"

    # The real assertion. A frozen window produces one long gap; a responsive
    # one produces hundreds of short ones.
    gaps = [b - a for a, b in zip(beats, beats[1:], strict=False)]
    assert len(beats) > 20, f"the GUI thread only ran {len(beats)} times"
    assert max(gaps) < 1.0, f"the window stalled for {max(gaps) * 1000:.0f} ms"


@WINDOWS_ONLY
def test_the_status_line_reports_events_during_the_render(app, window):
    """
    The bar counts *files*, so one channel sat at `0 / 1` for the whole read --
    which is what a hang looks like. `IndexWorker.records` is what fills that
    gap, and it has to arrive while the render is still going, not after.
    """
    seen: list[int] = []

    window.open_paths([Path(LOCATOR)])
    # `_begin_indexing` has created the worker by now; listen in on it.
    assert window._worker is not None, "the render must be on the worker"
    window._worker.records.connect(lambda _loc, n: seen.append(n))
    drain_until_open(app, window)

    assert window.session.sources
    assert seen, "no interior progress was reported"
    assert seen == sorted(seen), "the count must only go up"
    assert seen[-1] <= CAP


@WINDOWS_ONLY
def test_the_render_happens_once_not_twice(app, window):
    """
    The warm renders on the worker and the open reuses its spill. A second
    render would be ~250 us an event on the GUI thread -- the thread the warm
    exists to keep free (`EventLogSource.reuse`).
    """
    window.open_paths([Path(LOCATOR)])
    drain_until_open(app, window)

    assert window.session.sources
    source = window.session.sources[0].source
    assert source.events == 0, "the open must have reused the warm's spill"
    assert window.session.sources[0].index.n == CAP

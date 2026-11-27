"""
Opening without freezing the window -- NFR-5, SPEC 5.3.

The point of the background path is not speed, it is that the window answers
while a large drop indexes. So these tests are about the *sequence*: the
progress widgets appear, the event loop keeps turning, the files end up open,
and a cancel leaves the session consistent rather than half-built.

They drive a real event loop, which the rest of `tests/ui` deliberately avoids,
so they live apart from it.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6", reason="GUI layer; the engine job installs no Qt")

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from logweave.session import Session  # noqa: E402
from logweave.ui.indexing import IndexWorker  # noqa: E402
from logweave.ui.mainwindow import MainWindow  # noqa: E402

TIMEOUT_MS = 30_000


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    yield existing or QApplication([])


@pytest.fixture
def window(app, tmp_path):
    w = MainWindow(Session(cache_root=tmp_path / "cache"))
    w.resize(1000, 700)
    yield w
    # Joined, not just cancelled: a QThread destroyed while running aborts the
    # process, and the window owns it.
    w.cancel_indexing()
    settle(w)
    w._join_thread()
    w.session.close()
    w.deleteLater()


def settle(window: MainWindow, timeout_ms: int = TIMEOUT_MS) -> bool:
    """
    Run the event loop until indexing finishes. Returns False on timeout.

    A spin on `processEvents` would be simpler and would also pass while the
    worker never ran at all, which is the one failure worth catching here.
    """
    if window._worker is None:
        QApplication.processEvents()
        return True

    loop = QEventLoop()
    window._worker.finished.connect(loop.quit)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(timeout_ms)
    loop.exec()
    QApplication.processEvents()
    return timer.isActive()


def test_opening_in_the_background_ends_with_the_files_open(window, corpus):
    paths = sorted((corpus / "basic").glob("*.log"))
    window.open_paths(paths)

    assert settle(window), "indexing did not finish"
    assert len(window.session.sources) == len(paths)
    assert window.session.total_rows > 0
    assert window.source_list.count() == len(paths)


def test_the_window_answers_while_indexing(window, corpus):
    """
    NFR-5 in one assertion: the event loop runs during the work. If the open
    were still synchronous, nothing would be queued and this would see zero
    ticks.
    """
    ticks = 0

    def tick():
        nonlocal ticks
        ticks += 1

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(1)

    window.open_paths(sorted((corpus / "basic").glob("*.log")))
    assert settle(window)
    timer.stop()
    assert ticks > 0


def test_the_progress_widgets_show_and_then_go_away(window, corpus):
    window.open_paths(sorted((corpus / "basic").glob("*.log")))
    assert window._progress.isVisibleTo(window)
    assert window._cancel_btn.isVisibleTo(window)

    assert settle(window)
    assert not window._progress.isVisibleTo(window)
    assert not window._cancel_btn.isVisibleTo(window)


def test_progress_counts_every_file(window, corpus):
    seen: list[tuple[int, int]] = []
    paths = sorted((corpus / "basic").glob("*.log"))
    window.open_paths(paths)
    window._worker.progress.connect(lambda d, t, n, s: seen.append((d, t)))

    assert settle(window)
    assert seen, "no progress was reported"
    assert seen[-1] == (len(paths), len(paths))


def test_a_second_drop_while_indexing_is_queued_not_raced(window, corpus):
    """
    Two pools on one machine fight for the same disk and the same cores and
    finish later than either alone -- and a second `add_files` partway through
    the first would rebuild the merge from an inconsistent set.
    """
    first = [corpus / "basic" / "app.log"]
    rest = [p for p in sorted((corpus / "basic").glob("*.log")) if p not in first]
    window.open_paths(first)
    window.open_paths(rest)

    assert window._queued
    assert settle(window)
    assert settle(window), "the queued batch did not run"
    assert len(window.session.sources) == len(first) + len(rest)


def test_cancelling_keeps_whatever_finished(window, corpus):
    paths = sorted((corpus / "basic").glob("*.log"))
    window.open_paths(paths)
    window.cancel_indexing()
    assert settle(window)

    # Cancellation is checked between files, so how many landed is a race --
    # but it must never be more than asked for, and the session must agree
    # with itself whatever the number turns out to be.
    assert len(window.session.sources) <= len(paths)
    assert window.session.total_rows >= 0
    assert window.source_list.count() == len(window.session.sources)
    assert not window._queued


def test_cancelling_clears_the_queue_too(window, corpus):
    window.open_paths([corpus / "basic" / "app.log"])
    window.open_paths(sorted((corpus / "formats").glob("*.log")))
    assert window._queued

    window.cancel_indexing()
    assert not window._queued
    assert settle(window)


def test_opening_nothing_says_so(window, tmp_path):
    window.open_paths([tmp_path / "empty-dir-that-is-a-file"])
    assert window._worker is None or settle(window)

    empty_dir = tmp_path / "no-logs-here"
    empty_dir.mkdir()
    window.open_paths([empty_dir])
    assert window._worker is None
    assert "nothing to open" in window._status_msg.text()


def test_with_the_cache_off_opening_stays_synchronous(app, corpus):
    """
    There is nothing to warm without a cache, so starting a thread would add
    latency and buy nothing.
    """
    w = MainWindow(Session(use_cache=False))
    try:
        w.open_paths([corpus / "basic" / "app.log"])
        assert w._worker is None
        assert w.session.total_rows > 0
    finally:
        w.session.close()
        w.deleteLater()


def test_the_worker_reports_a_failure_rather_than_raising(app, tmp_path):
    """
    `IndexWorker.run` is the top of a thread's stack: an exception escaping it
    is an unhandled exception in a Qt thread, which on Windows is a silent
    abort rather than a traceback.
    """
    worker = IndexWorker([Path("no-such-file.log")], root=tmp_path / "cache")
    got: list = []
    worker.finished.connect(got.append)
    worker.run()

    assert got
    assert [f.status for f in got[0].files] == ["failed"]


def test_clearing_the_cache_reports_what_went(window, corpus):
    """NFR-22: it is the user's disk, so they get a number they can act on."""
    window.open_paths(sorted((corpus / "basic").glob("*.log")))
    assert settle(window)

    window.clear_cache()
    text = window._status_msg.text()
    assert "cached index" in text
    assert "MB freed" in text


def test_clearing_an_empty_cache_says_so(window):
    window.clear_cache()
    assert "already empty" in window._status_msg.text()


def test_the_files_still_open_survive_clearing_the_cache(window, corpus):
    """
    Their arrays are mapped from the sidecars that are being deleted. On
    Windows the delete simply fails for those; on POSIX the file goes but the
    mapping stays valid. Either way the rows must still be readable.
    """
    window.open_paths(sorted((corpus / "basic").glob("*.log")))
    assert settle(window)
    before = window.session.total_rows
    rows = window.session.rows(0, 5)

    window.clear_cache()
    assert window.session.total_rows == before
    assert [r.text for r in window.session.rows(0, 5)] == [r.text for r in rows]


# ---------------------------------------------------------------------------
# thread lifetime (BACKLOG item 0)
# ---------------------------------------------------------------------------

class FakeThread:
    """
    Stands in for a `QThread` so the lifetime rules can be tested without one.

    Deliberately not a real thread. The bug these guard is about *bookkeeping*
    -- which threads the window still holds, and whether it can still join them
    -- and a test built on real threads would measure the scheduler instead and
    be the flakiest thing in the suite.
    """

    def __init__(self, stops: bool = True):
        self.quits = 0
        self.waits = 0
        self.stops = stops

    def quit(self):
        self.quits += 1

    def wait(self, _timeout_ms=0):
        self.waits += 1
        return self.stops


def test_the_window_can_hold_more_than_one_live_thread(window):
    """
    `_indexing_finished` starts the next queued batch, and it can do that
    before the previous thread has emitted `finished`. A single reference was
    overwritten at that moment and the old thread was orphaned: still running,
    still a child of this window, and no longer joinable -- which aborts the
    process when the window is destroyed.
    """
    first, second = FakeThread(), FakeThread()
    window._threads = [first, second]
    window._join_thread()
    assert (first.quits, first.waits) == (1, 1)
    assert (second.quits, second.waits) == (1, 1), "the second was orphaned"
    assert window._threads == []


def test_a_finished_thread_is_forgotten_without_disturbing_the_others(window):
    """
    Removal is by identity, and only the thread that finished. `start` wires
    `thread.finished -> thread.deleteLater` before this, so by the time the
    window hears about it the C++ object is already condemned and must not be
    touched -- only let go of.
    """
    first, second = FakeThread(), FakeThread()
    window._threads = [first, second]
    window._forget_thread(first)
    assert window._threads == [second]
    assert (first.quits, first.waits) == (0, 0), "a condemned thread was used"
    window._forget_thread(first)                 # idempotent
    assert window._threads == [second]


def test_joining_reports_a_thread_that_will_not_stop(window):
    """
    Bounded, and honest when the bound is reached: saying so beats either
    hanging on it or tearing it down underneath itself.
    """
    stubborn = FakeThread(stops=False)
    window._threads = [stubborn]
    window._join_thread(timeout_ms=1)
    assert "did not stop cleanly" in window._status_msg.text()
    assert window._threads == []


def test_finishing_the_worker_does_not_join_the_thread(window, monkeypatch):
    """
    The crash this encodes: `QThread::wait` from inside a slot connected to
    that thread's own worker's `finished` signal raced the thread's teardown of
    its posted events and aborted the process, with no Qt message and no Python
    exception. Nothing needs joining there -- `start` already has the thread
    quit and delete itself.
    """
    joined = []
    monkeypatch.setattr(type(window), "_join_thread",
                        lambda self, *a, **k: joined.append(True))
    window._worker = object()
    result = SimpleNamespace(cancelled=True, files=[])
    window._indexing_finished(result)
    assert joined == [], "_indexing_finished must not join the thread"
    assert window._worker is None


def test_a_finished_worker_is_held_until_its_thread_has_stopped(window,
                                                                monkeypatch):
    """
    The access violation this encodes, and the reason it took so long to find.

    `IndexWorker` is built with no parent, so PySide owns its C++ object and
    deletes it as soon as the last Python reference goes. `_indexing_finished`
    used to do exactly that -- `self._worker = None` -- on the main thread,
    while the worker thread was still unwinding the `finished` emission that
    had invoked the slot. The thread then read freed memory.

    It surfaced as `Windows fatal exception: access violation` with the
    faulting thread shown as `[QThread]` and `<no Python frame>`: no Python
    frame anywhere near the cause, which is why probes on the main thread's
    apparent stack (`Session.add_files`) found nothing for a whole session.
    """
    joined = []
    monkeypatch.setattr(type(window), "_join_thread",
                        lambda self, *a, **k: joined.append(True))
    worker = object()
    window._worker = worker
    window._threads = [FakeThread()]

    window._indexing_finished(SimpleNamespace(cancelled=True, files=[]))

    assert window._worker is None, "'not indexing' must still read as None"
    assert worker in window._retired_workers, "the worker was released early"


def test_a_retired_worker_is_released_once_no_thread_is_running(window):
    """
    Held, but not for ever: once no thread we started is still running, no
    thread can be inside a retired worker's emission, so keeping them would be
    a leak that grows with every drop.
    """
    thread = FakeThread()
    window._threads = [thread]
    window._retired_workers = [object()]

    window._forget_thread(thread)
    assert window._retired_workers == []


def test_a_retired_worker_is_kept_while_another_thread_still_runs(window):
    """
    The release is keyed on *no* thread running, not on one finishing: a second
    batch starts while the first thread may still be alive, and that thread is
    the one that would read the freed object.
    """
    first, second = FakeThread(), FakeThread()
    worker = object()
    window._threads = [first, second]
    window._retired_workers = [worker]

    window._forget_thread(first)
    assert window._retired_workers == [worker], "released while a thread ran"

    window._forget_thread(second)
    assert window._retired_workers == []


def test_joining_releases_the_retired_workers(window):
    """A close that joins everything must not leave the workers held."""
    window._threads = [FakeThread()]
    window._retired_workers = [object()]
    window._join_thread()
    assert window._retired_workers == []

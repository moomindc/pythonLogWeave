"""
Per-file clock offsets -- FR-18 / D2.

Two halves, tested apart. `OffsetSpinner` is arithmetic over four spin boxes
and is driven directly, because the part that can be wrong is the carry and
the sign and neither needs a session. `MainWindow._apply_offsets` is the
re-weave, and that is tested against logs whose timestamps are written here
line by line: an offset is a claim about *order*, so the assertion has to be
"these rows, in this sequence", not "the total changed".

`TimeOffsetDialog` is opened by monkeypatching `exec`: it is modal and runs its
own event loop, so a test that called the real thing would stop the suite dead
behind a window nobody expected -- the same reason `conftest` answers every file
dialog.

**The dock menu cannot be reached that way, and the first version of this file
tried.** `QMenu` is a Shiboken type, and on instance lookup Shiboken resolves
the C++ method before the type's own Python dict: `setattr(QMenu, "exec", spy)`
is accepted, `QMenu.exec is spy` is then True, and `menu.exec(...)` still calls
the real modal one. The patch works on `TimeOffsetDialog` only because that is a
*Python* subclass. So the menu is asserted where it is built --
`MainWindow.source_menu_for` returns it without showing it -- and nothing here
patches `QMenu` at all. SPEC 15.2 records the trap.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6", reason="GUI layer; the engine job installs no Qt")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMenu  # noqa: E402

from logweave.ui import skewdialog  # noqa: E402
from logweave.ui.mainwindow import MainWindow  # noqa: E402
from logweave.ui.skewdialog import (  # noqa: E402
    HOUR_US,
    MAX_US,
    MILLI_US,
    MINUTE_US,
    SECOND_US,
    OffsetSpinner,
    SourceOffset,
    TimeOffsetDialog,
    format_offset,
    split_offset,
)


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    yield existing or QApplication([])


def line(src: str, second: int, i: int) -> str:
    h, rest = divmod(int(second), 3600)
    m, sec = divmod(rest, 60)
    return f"2026-11-08 {h:02d}:{m:02d}:{sec:02d}.000 INFO  {src} line {i}\n"


def write(path, src: str, seconds: list[int]) -> None:
    path.write_text("".join(line(src, s, i) for i, s in enumerate(seconds)),
                    encoding="utf-8")


@pytest.fixture
def window(app, tmp_path):
    """
    Two interleaved files, five seconds apart, opened synchronously.

    `a` is on the even steps and `b` on the odd ones, so the merge order with
    no offsets is strictly alternating -- which makes any re-ordering, right or
    wrong, visible in a six-character string.
    """
    a = tmp_path / "a.log"
    b = tmp_path / "b.log"
    write(a, "a", [0, 10, 20])
    write(b, "b", [5, 15, 25])
    w = MainWindow(background=False)
    w.resize(1200, 800)
    w.open_paths([a, b])
    yield w
    w.session.close()
    w.deleteLater()


def order(window) -> str:
    """The merge as a string of source letters, e.g. `"ababab"`."""
    aliases = [s.alias for s in window.session.sources]
    return "".join(aliases[r.source][0]
                   for r in window.session.rows(0, window.session.total_rows))


# ---------------------------------------------------------------------------
# formatting
# ---------------------------------------------------------------------------

def test_an_offset_is_always_signed_including_zero():
    """`+0:00:00.000` says "unshifted"; a bare `0:00:00.000` looks unset."""
    assert format_offset(0) == "+0:00:00.000"
    assert format_offset(90 * SECOND_US) == "+0:01:30.000"
    assert format_offset(-(2 * HOUR_US + 5 * SECOND_US + 7 * MILLI_US)) == \
        "-2:00:05.007"


def test_split_offset_separates_the_sign_from_the_magnitude():
    assert split_offset(-(HOUR_US + 2 * MINUTE_US + 3 * SECOND_US + 4000)) == \
        (-1, 1, 2, 3, 4)
    assert split_offset(0) == (1, 0, 0, 0, 0)


def test_hours_are_not_wrapped_at_twenty_four():
    """
    An offset is a duration, not a time of day.

    A container image with the wrong date in it is days out, and `30 h` has to
    be sayable -- which it would not be if the hours field were a clock.
    """
    assert format_offset(30 * HOUR_US) == "+30:00:00.000"


# ---------------------------------------------------------------------------
# the spinner (the carry is the whole point)
# ---------------------------------------------------------------------------

def test_the_fields_show_the_offset_it_was_built_with(app):
    spinner = OffsetSpinner(-(2 * HOUR_US + 30 * MINUTE_US + 500 * MILLI_US))
    assert [b.value() for b in spinner._boxes] == [2, 30, 0, 500]
    assert spinner._sign.text() == "-"


def test_seconds_carry_into_minutes(app):
    """
    Sixty presses of the seconds arrow is one minute, not a field stuck at 59.

    Qt greys an arrow out at the end of a spin box's range, so without
    `_StepSpin.stepEnabled` this stops at 59 and the only way past it is to
    type -- which is exactly what someone holding the arrow down is avoiding.
    """
    spinner = OffsetSpinner(0)
    for _ in range(60):
        spinner._boxes[2].stepUp()
    assert spinner.us() == MINUTE_US
    assert [b.value() for b in spinner._boxes] == [0, 1, 0, 0]


def test_stepping_down_through_zero_goes_negative(app):
    spinner = OffsetSpinner(SECOND_US)
    for _ in range(3):
        spinner._boxes[2].stepDown()
    assert spinner.us() == -2 * SECOND_US
    assert spinner._sign.text() == "-"
    assert [b.value() for b in spinner._boxes] == [0, 0, 2, 0]


def test_minutes_borrow_from_hours(app):
    spinner = OffsetSpinner(HOUR_US)
    spinner._boxes[1].stepDown()
    assert spinner.us() == HOUR_US - MINUTE_US
    assert [b.value() for b in spinner._boxes] == [0, 59, 0, 0]


def test_the_sign_button_flips_the_whole_offset(app):
    spinner = OffsetSpinner(90 * SECOND_US)
    spinner._sign.setChecked(True)
    assert spinner.us() == -90 * SECOND_US
    spinner._sign.setChecked(False)
    assert spinner.us() == 90 * SECOND_US


def test_the_sign_is_sticky_at_zero(app):
    """
    Press minus, then type a magnitude, and you get a negative offset.

    A sign read back out of the total has nothing to remember between those
    two actions, because zero has no sign -- so it would hand back plus, and
    the reader would have to notice and do it again in the other order.
    """
    spinner = OffsetSpinner(0)
    spinner._sign.setChecked(True)
    spinner._boxes[2].setValue(45)
    assert spinner.us() == -45 * SECOND_US


def test_an_offset_is_rounded_to_the_millisecond(app):
    """
    The fields stop at milliseconds, so the value must too.

    The engine holds skews in microseconds and a hand-edited profile could
    carry one; showing `0 ms` while storing 1500 µs would make the dialog lie
    about what it is about to apply.
    """
    spinner = OffsetSpinner(1500)
    assert spinner.us() == 2 * MILLI_US
    spinner.set_us(-1400)
    assert spinner.us() == -MILLI_US


def test_an_absurd_offset_is_clamped_rather_than_refused(app):
    spinner = OffsetSpinner(0)
    spinner.set_us(10 * MAX_US)
    assert spinner.us() == MAX_US
    spinner.set_us(-10 * MAX_US)
    assert spinner.us() == -MAX_US


def test_a_microsecond_offset_survives_the_changed_signal(app):
    """
    Regression: `Signal(int)` is 32 bits and a 36-minute offset overflows it.

    PySide reports that as a warning and then an `OverflowError` out of `emit`
    -- from a signal that works perfectly for every value small enough to try
    by hand, which is why the bound is asserted rather than trusted.
    """
    spinner = OffsetSpinner(0)
    seen: list[int] = []
    spinner.changed.connect(seen.append)
    spinner.set_us(-(72 * HOUR_US))
    assert seen == [-(72 * HOUR_US)]


def test_changed_does_not_fire_when_nothing_moved(app):
    spinner = OffsetSpinner(SECOND_US)
    seen: list[int] = []
    spinner.changed.connect(seen.append)
    spinner.set_us(SECOND_US)
    spinner._render()
    assert seen == []


def test_zero_clears_the_sign_as_well_as_the_magnitude(app):
    spinner = OffsetSpinner(-(5 * MINUTE_US))
    spinner.zero()
    assert spinner.us() == 0
    assert spinner._sign.text() == "+"


# ---------------------------------------------------------------------------
# the dialog
# ---------------------------------------------------------------------------

def rows() -> list[SourceOffset]:
    first = 1_700_000_000_000_000
    return [
        SourceOffset(0, "a.log", "#5aa9e6", 0, first),
        SourceOffset(1, "b.log", "#e6a95a", -90 * SECOND_US, first),
    ]


def test_a_dialog_shows_one_spinner_per_source_at_its_current_offset(app):
    dialog = TimeOffsetDialog(rows())
    assert dialog.values() == {0: 0, 1: -90 * SECOND_US}


def test_only_the_rows_that_moved_are_reported(app):
    """
    What `offsets()` is for: accepting an untouched dialog must be a no-op.

    Every reported row costs a checkpoint rebuild, so handing the window all
    of them would re-weave the whole merge because somebody opened the dialog
    to read it.
    """
    dialog = TimeOffsetDialog(rows())
    assert dialog.offsets() == {}
    dialog.spinners[0].set_us(5 * MINUTE_US)
    assert dialog.offsets() == {0: 5 * MINUTE_US}


def test_zeroing_reports_the_row_that_had_an_offset(app):
    dialog = TimeOffsetDialog(rows())
    dialog._zero_all()
    assert dialog.offsets() == {1: 0}


def test_the_preview_says_where_the_first_entry_lands(app):
    """
    The check a reader wants before clicking OK, in terms of their own log.

    It is the file's own earliest timestamp plus the offset, so it can be
    compared against the line itself -- not a restatement of the number the
    spinner already shows.
    """
    dialog = TimeOffsetDialog(rows())
    dialog.spinners[0].set_us(HOUR_US)
    text = dialog._previews[0].text()
    assert "+1:00:00.000" in text
    assert "first entry" in text
    from logweave.index.civil import format_wall_us
    assert format_wall_us(1_700_000_000_000_000 + HOUR_US,
                          micros=False) in text


def test_a_source_with_no_timestamps_previews_the_offset_alone(app):
    dialog = TimeOffsetDialog([SourceOffset(0, "empty.log", "", 0, 0)])
    assert dialog._previews[0].text() == "+0:00:00.000"


def test_one_file_is_titled_by_name_and_many_are_not(app):
    assert TimeOffsetDialog([rows()[0]]).windowTitle() == "Time offset - a.log"
    assert TimeOffsetDialog(rows()).windowTitle() == "Time offsets"


def test_a_long_file_list_scrolls_instead_of_growing_the_dialog(app):
    """
    A dialog taller than the screen has its OK button off the bottom edge,
    which makes it impossible to accept at all.
    """
    from PySide6.QtWidgets import QScrollArea
    many = [SourceOffset(i, f"f{i}.log") for i in range(skewdialog.SCROLL_ABOVE + 2)]
    assert TimeOffsetDialog(many).findChildren(QScrollArea)
    assert not TimeOffsetDialog(rows()).findChildren(QScrollArea)


# ---------------------------------------------------------------------------
# the window: the re-weave (FR-18's "re-ordering live")
# ---------------------------------------------------------------------------

def test_the_merge_starts_interleaved(window):
    assert order(window) == "ababab"


def test_an_offset_re_weaves_the_merge(window):
    """
    `a` pushed thirty seconds later lands entirely after `b`.

    Nothing is re-read to do it: the skew is applied at merge time, so this is
    a checkpoint rebuild over the same indexes (SPEC 6.3).
    """
    window._apply_offsets({0: 30 * SECOND_US})
    assert order(window) == "bbbaaa"
    assert window.session.total_rows == 6


def test_a_negative_offset_re_weaves_the_other_way(window):
    window._apply_offsets({1: -(30 * SECOND_US)})
    assert order(window) == "bbbaaa"


def test_clearing_an_offset_puts_the_order_back(window):
    window._apply_offsets({0: 30 * SECOND_US})
    window._apply_offsets({0: 0})
    assert order(window) == "ababab"
    assert window.session.sources[0].meta.skew_us == 0


def test_the_offset_is_recorded_on_the_source_so_a_profile_can_save_it(window):
    window._apply_offsets({0: -(90 * SECOND_US)})
    assert window.session.sources[0].meta.skew_us == -(90 * SECOND_US)


def test_the_status_bar_reports_what_was_applied(window):
    window._apply_offsets({0: 30 * SECOND_US})
    text = window._status_msg.text()
    assert "a" in text and "+0:00:30.000" in text and "re-woven" in text

    window._apply_offsets({0: 0, 1: 10 * SECOND_US})
    assert "2 offsets" in window._status_msg.text()


def test_applying_several_offsets_rebuilds_the_checkpoints_once(window, monkeypatch):
    """
    The dialog applies every row it holds at once, and a checkpoint rebuild is
    a full pass over every timestamp in the set -- 2.46 s at 20 M rows, on this
    thread, against NFR-11's 50 ms. So the one thing `_apply_offsets` must not
    do is loop over `set_skew`, which is what it did when it was written.

    Counted, not timed: two files of three lines rebuild instantly either way,
    and the bug was the number of passes rather than the duration of one.
    """
    from logweave.merge.mergeindex import MergeIndex

    builds: list[int] = []
    real = MergeIndex.build_checkpoints
    monkeypatch.setattr(MergeIndex, "build_checkpoints",
                        lambda self, *a, **k: (builds.append(1),
                                               real(self, *a, **k))[1])

    window._apply_offsets({0: 30 * SECOND_US, 1: -(10 * SECOND_US)})
    assert len(builds) == 1, f"{len(builds)} rebuilds for two offsets"


def test_several_offsets_at_once_weave_the_same_as_one_after_another(window):
    """
    The batch has to be the same answer as the loop, asserted on the order a
    reader sees rather than on the stored offsets.
    """
    window._apply_offsets({0: 30 * SECOND_US, 1: -(10 * SECOND_US)})
    together = order(window)

    window._apply_offsets({0: 0, 1: 0})
    window._apply_offsets({0: 30 * SECOND_US})
    window._apply_offsets({1: -(10 * SECOND_US)})
    assert order(window) == together


def test_the_view_keeps_its_place_in_time_across_a_re_weave(window):
    """
    Row numbers move when an offset changes and times do not.

    Shifting one file by half a minute while the reader is at row 4 must not
    leave them at whatever is now four rows in -- the same rule a filter
    follows, and for the same reason.
    """
    window.view.set_current_row(4)
    was = window.session.row_to_time(4)
    window._apply_offsets({0: 30 * SECOND_US})
    assert window.session.row_to_time(window.view.current_row()) >= was


def test_applying_an_unchanged_offset_does_nothing(window):
    """
    Guards the window's own filter, not the dialog's: `_apply_offsets` is also
    reached from "Clear Time Offset", which does not know what is set.
    """
    before = window._status_msg.text()
    window._apply_offsets({0: 0})
    assert window._status_msg.text() == before
    assert order(window) == "ababab"


def test_an_out_of_range_source_is_ignored(window):
    """A stale index from a menu built before a file was closed must not throw."""
    window._apply_offsets({99: 30 * SECOND_US})
    assert order(window) == "ababab"


# ---------------------------------------------------------------------------
# the window: getting there (the dock menu and the Edit menu)
# ---------------------------------------------------------------------------

def labels(menu: QMenu) -> list[str]:
    return [a.text() for a in menu.actions()]


def first_source_point(window) -> QPoint:
    """Where a right-click on the first file in the dock lands."""
    return window.source_list.visualItemRect(
        window.source_list.item(0)).center()


def test_the_dock_menu_offers_an_offset_for_the_clicked_file(window):
    menu = window.source_menu_for(first_source_point(window))
    assert menu is not None, "right-clicking a source offered no menu"
    assert any("Time Offset" in text for text in labels(menu))


def test_clearing_is_offered_only_once_there_is_something_to_clear(window):
    point = first_source_point(window)
    assert "Clear Time Offset" not in labels(window.source_menu_for(point))

    window._apply_offsets({0: 30 * SECOND_US})
    assert "Clear Time Offset" in labels(window.source_menu_for(point))


def test_the_dock_menu_clear_entry_re_weaves(window):
    window._apply_offsets({0: 30 * SECOND_US})
    menu = window.source_menu_for(first_source_point(window))
    clear = next(a for a in menu.actions() if a.text() == "Clear Time Offset")
    clear.trigger()
    assert order(window) == "ababab"


def test_right_clicking_past_the_last_row_offers_nothing(window):
    """
    The guard, asserted as `None` rather than as "no menu was shown".

    Phrased the other way round it passed while the three tests above it
    failed, because a menu that is never built is also a menu that is never
    shown -- so the one case that was broken was the one case this covered.
    """
    assert window.source_menu_for(QPoint(5, 5000)) is None


def test_the_dock_is_still_wired_to_the_menu_slot(window, monkeypatch):
    """
    The refactor's own risk, and the only thing it could break silently.

    Asserting on `source_menu_for` proves what is *on* the menu but not that
    anything asks for one, so a dropped `connect` would leave the real
    right-click dead with the suite green. `source_menu_for` is stubbed to
    record the point and return `None`, which both proves the slot ran and
    stops it before the modal `exec` that no test may call -- and the stub
    works here, unlike the `QMenu.exec` one, precisely because `MainWindow`
    is an ordinary Python class.
    """
    asked: list[QPoint] = []
    monkeypatch.setattr(type(window), "source_menu_for",
                        lambda self, point: asked.append(point))

    assert (window.source_list.contextMenuPolicy()
            == Qt.ContextMenuPolicy.CustomContextMenu)
    window.source_list.customContextMenuRequested.emit(QPoint(5, 5000))
    assert asked == [QPoint(5, 5000)], "the dock no longer asks for a menu"


def accept_with(monkeypatch, offsets: dict[int, int]):
    """Make the next `TimeOffsetDialog` set these offsets and accept."""
    captured: list[TimeOffsetDialog] = []

    def exec_(self):
        captured.append(self)
        for index, us in offsets.items():
            self.spinners[index].set_us(us)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(TimeOffsetDialog, "exec", exec_)
    return captured


def test_the_dock_menu_adjusts_the_file_that_was_clicked(window, monkeypatch):
    captured = accept_with(monkeypatch, {1: 30 * SECOND_US})
    window.adjust_offset(1)
    assert captured[0].windowTitle() == "Time offset - b"
    assert window.session.sources[1].meta.skew_us == 30 * SECOND_US


def test_the_edit_menu_entry_covers_every_open_file(window, monkeypatch):
    """
    FR-18 for the whole session, which is also the only place every offset can
    be seen at once.
    """
    captured = accept_with(monkeypatch, {0: 30 * SECOND_US, 1: -(5 * SECOND_US)})
    window.adjust_all_offsets()
    assert set(captured[0].spinners) == {0, 1}
    assert [s.meta.skew_us for s in window.session.sources] == \
        [30 * SECOND_US, -(5 * SECOND_US)]
    assert order(window) == "bbbaaa"


def test_cancelling_the_dialog_changes_nothing(window, monkeypatch):
    def exec_(self):
        self.spinners[0].set_us(30 * SECOND_US)
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(TimeOffsetDialog, "exec", exec_)
    window.adjust_offset(0)
    assert window.session.sources[0].meta.skew_us == 0
    assert order(window) == "ababab"


def test_adjusting_all_offsets_with_no_logs_open_says_so(app, monkeypatch):
    opened: list[object] = []
    monkeypatch.setattr(TimeOffsetDialog, "exec",
                        lambda self: opened.append(self))
    w = MainWindow(background=False)
    try:
        w.adjust_all_offsets()
        assert not opened, "an empty dialog is not worth showing"
        assert "No logs open" in w._status_msg.text()
    finally:
        w.session.close()
        w.deleteLater()


def test_the_edit_menu_carries_the_entry(window):
    """It has no shortcut, so the menu is the only way a reader finds it."""
    assert "Time &Offsets" in window.offsets_act.text()
    assert window.offsets_act in [
        a for menu in window.menuBar().findChildren(QMenu)
        for a in menu.actions()
    ]

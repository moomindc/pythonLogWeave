"""
The `Open Event Log` dialog -- SPEC 18.10 item (d), M10b'.

The dialog's whole output is one string, so that is what these assert: the
locator it builds, parsed back through the factory rather than compared as
text. Comparing the text would pin the query's *spelling*, which is
`urlencode`'s business and not this dialog's.

What the reading itself costs, and that it happens off this thread, is tested
in `tests/unit/test_eventlog.py`.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6", reason="GUI layer; the engine job installs no Qt")

from PySide6.QtWidgets import QApplication  # noqa: E402

from logweave.source.factory import parse_event_locator  # noqa: E402
from logweave.ui.eventlogdialog import (  # noqa: E402
    COMMON_CHANNELS,
    LEVELS,
    WINDOWS,
    OpenEventLogDialog,
)


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    yield existing or QApplication([])


@pytest.fixture
def dlg(app):
    d = OpenEventLogDialog()
    yield d
    d.deleteLater()


def test_the_dialog_builds_the_locator_it_describes(dlg):
    dlg.channel.setCurrentText("Security")
    dlg.window.setCurrentIndex([h for _, h in WINDOWS].index(168))
    dlg.level.setCurrentIndex([c for _, c in LEVELS].index(2))
    dlg.cap.setValue(2500)
    dlg.describe.setChecked(False)
    dlg._accept()

    channel, opts = parse_event_locator(dlg.locator())
    assert channel == "Security"
    assert opts == {"hours": 168.0, "min_level": 2, "max_events": 2500,
                    "describe": False}


def test_the_dialog_defaults_to_a_bounded_window(dlg):
    """
    SPEC 18.7: at 250-300 us an event a whole channel runs to minutes, so the
    unbounded default is the one that looks broken.
    """
    dlg._accept()
    _channel, opts = parse_event_locator(dlg.locator())
    assert opts.get("hours") == 24.0
    assert "describe" not in opts, "descriptions are on unless turned off"


def test_everything_is_expressed_rather_than_omitted(dlg):
    """
    "Everything" must reach the source as `hours=0` and not as an absent
    `hours`, which would mean "use the default window" -- the dialog would then
    silently give 24 hours to a reader who asked for the lot.
    """
    dlg.window.setCurrentIndex([h for _, h in WINDOWS].index(0))
    dlg._accept()
    assert parse_event_locator(dlg.locator())[1]["hours"] == 0.0


def test_a_typed_channel_is_not_limited_to_the_offered_list(dlg):
    """
    The combo box is a shortcut, never a limit: the picker that enumerates
    channels is M10d, and until then any name Windows accepts must be typeable.
    """
    assert dlg.channel.isEditable()
    dlg.channel.setCurrentText("Microsoft-Windows-Hyper-V-Worker/Admin")
    dlg._accept()
    assert parse_event_locator(dlg.locator())[0] == \
        "Microsoft-Windows-Hyper-V-Worker/Admin"


def test_the_classic_channels_are_offered_first(dlg):
    """
    A reader opening this is overwhelmingly after one of four logs. Anything
    else in front of them is in the way.
    """
    assert COMMON_CHANNELS[:4] == ("Application", "System", "Security", "Setup")
    assert dlg.channel.currentText() == "Application"


def test_the_dialog_refuses_an_empty_channel(dlg):
    dlg.channel.setCurrentText("   ")
    dlg._accept()
    assert dlg.locator() == ""
    assert dlg.result() != int(dlg.DialogCode.Accepted)


def test_the_dialog_says_what_the_choice_will_cost(dlg):
    """
    A reader cannot be expected to know that descriptions dominate the read
    (SPEC 18.5). This note is the only place that is said *before* the read
    instead of during it.
    """
    with_descriptions = dlg._note.text()
    assert "300 microseconds" in with_descriptions
    dlg.describe.setChecked(False)
    assert dlg._note.text() != with_descriptions
    assert "faster" in dlg._note.text()


def test_the_note_distinguishes_a_window_from_the_whole_channel(dlg):
    dlg.window.setCurrentIndex([h for _, h in WINDOWS].index(24))
    assert "last 24 hours" in dlg._note.text()
    dlg.window.setCurrentIndex([h for _, h in WINDOWS].index(0))
    assert "whole channel" in dlg._note.text()


def test_the_severity_floors_descend_as_windows_numbers_do(dlg):
    """
    1 is Critical and 5 is Verbose. The list is fixed rather than a spin box
    precisely so a reader never has to know that.
    """
    assert [code for _, code in LEVELS] == [0, 3, 2, 1]

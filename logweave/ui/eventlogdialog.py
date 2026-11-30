"""
`Open Event Log` -- SPEC 18.10 item (d), stage B.

Asks for a channel and a window onto it, and returns the `evt:` locator that
says so. All of the thinking is in `source.factory.build_event_locator` and in
`EventLogSource`; this is the form.

**Why a typed name and not a picker.** Enumerating the channels wants
`EvtOpenChannelEnum` and, much more importantly, wants each channel *marked*
with whether this account can actually read it -- a list of 1100 names, most of
them empty and some of them forbidden, is worse than no list (SPEC 18.7). That
is M10d. What a reader needs first is the four channels they came for, and those
fit in a combo box.

**Why the window is on the form at all.** It is not a convenience. A
description costs 250-300 us an event (SPEC 18.5), so the difference between
"last 24 hours" and "everything" is the difference between a second and several
minutes. Putting it in front of the reader before the read, rather than offering
to cancel during it, is the honest place for that choice.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..source.factory import build_event_locator
from . import theme

COMMON_CHANNELS = (
    "Application",
    "System",
    "Security",
    "Setup",
    "Microsoft-Windows-WindowsUpdateClient/Operational",
    "Microsoft-Windows-TaskScheduler/Operational",
    "Microsoft-Windows-DNS-Client/Operational",
    "Microsoft-Windows-PowerShell/Operational",
)
"""
The channels worth offering before the picker exists.

The first four are the classic logs and are on every Windows install. The rest
are the operational channels that come up in support work often enough to be
worth not typing. The box stays editable, so this is a shortcut and never a
limit -- any channel name Windows accepts can be typed.
"""

LEVELS = (
    ("Everything", 0),
    ("Warning and above", 3),
    ("Error and above", 2),
    ("Critical only", 1),
)
"""
Severity floors, in the order a reader narrows.

The numbers **descend** because Windows' levels do -- 1 is Critical, 5 is
Verbose -- which is why these are a fixed list rather than a spin box: a
reader should never have to know that, and `build_xpath` is where the
comparison that depends on it lives.
"""

WINDOWS = (
    ("Last hour", 1),
    ("Last 24 hours", 24),
    ("Last 7 days", 168),
    ("Last 30 days", 720),
    ("Everything", 0),
)


class OpenEventLogDialog(QDialog):
    """Asks for a channel and reports an `evt:` locator."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Open Event Log")
        self._locator = ""

        self.channel = QComboBox()
        self.channel.setEditable(True)
        self.channel.addItems(COMMON_CHANNELS)
        self.channel.setCurrentText("Application")
        self.channel.setMinimumWidth(360)

        self.window = QComboBox()
        for label, _hours in WINDOWS:
            self.window.addItem(label)
        self.window.setCurrentIndex(1)          # last 24 hours
        self.window.currentIndexChanged.connect(self._restate)

        self.level = QComboBox()
        for label, _code in LEVELS:
            self.level.addItem(label)

        self.cap = QSpinBox()
        self.cap.setRange(0, 10_000_000)
        self.cap.setValue(0)
        self.cap.setSpecialValueText("no limit")
        self.cap.setGroupSeparatorShown(True)

        self.describe = QCheckBox("Read event descriptions")
        self.describe.setChecked(True)
        self.describe.setToolTip(
            "The sentence Event Viewer shows is assembled from the publisher's "
            "message template, not stored in the log. It is 5-7x the cost of "
            "everything else. Unticked, events show their structured fields "
            "instead, which is often enough and much faster.")
        self.describe.toggled.connect(self._restate)

        form = QFormLayout()
        form.addRow("Channel", self.channel)
        form.addRow("Time range", self.window)
        form.addRow("Severity", self.level)
        form.addRow("Stop after", self.cap)
        form.addRow("", self.describe)

        self._note = QLabel("")
        self._note.setWordWrap(True)
        self._note.setStyleSheet(f"color: {theme.DIM};")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Open
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self._note)
        layout.addWidget(buttons)
        self._restate()

    # -- behaviour ---------------------------------------------------------

    def _restate(self) -> None:
        """
        Say what the choice will cost, before it is made.

        A reader cannot be expected to know that descriptions dominate the read
        or that a channel is a circular buffer. One sentence that changes as
        they choose is worth more than a paragraph of help they will not open.
        """
        hours = WINDOWS[self.window.currentIndex()][1]
        if not hours:
            span = "the whole channel, however far back Windows still has it"
        else:
            span = f"the last {hours} hour{'s' if hours != 1 else ''}"
        rate = "about 300 microseconds an event" if self.describe.isChecked() \
            else "roughly five times faster, without descriptions"
        self._note.setText(
            f"Reads {span}, at {rate}. It runs in the background and can be "
            f"cancelled.")

    def _accept(self) -> None:
        channel = self.channel.currentText().strip()
        if not channel:
            return
        self._locator = build_event_locator(
            channel,
            hours=WINDOWS[self.window.currentIndex()][1],
            min_level=LEVELS[self.level.currentIndex()][1],
            max_events=self.cap.value(),
            describe=self.describe.isChecked(),
        )
        self.accept()

    def locator(self) -> str:
        """The `evt:` locator chosen, or `""` if the dialog was cancelled."""
        return self._locator

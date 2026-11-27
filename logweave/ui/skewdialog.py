"""
Per-file clock offset -- FR-18 / D2.

Two machines whose clocks disagree by ninety seconds produce two logs that
interleave ninety seconds wrong, and no amount of re-reading them fixes it.
The correction is a constant added to one file's timestamps, which the merge
engine calls a **skew** (SPEC 6.2) and which this dialog is the control for.
It is also D1's escape hatch: a whole-hour offset is how a file written in
another zone is dragged into line with the rest.

## Why spinners and not a text box

`GoToTimeDialog` asks for a time by typing, because a time is something the
reader already knows -- it is in the row in front of them. An offset is not.
It is *found*, by nudging it and watching the merge re-order, and the control
for that is an arrow you can hold down. Hence hours, minutes, seconds and
milliseconds as four stepped fields.

The four fields are a **view on one signed microsecond total**, not four
independent numbers. Each reports its arrows rather than acting on them
(`_StepSpin`); the widget adds the step to the total and redraws all four from
the result. Carrying then falls out for free: seconds stepped up from 59 roll
to 0 and add a minute, and stepped down from zero they cross into negative and
flip the sign -- which is exactly what someone chasing "about a minute, maybe
less, maybe the other way" needs. Four boxes each clamped at 0, with a
separate sign control to keep straight, is the version that fights back.

Milliseconds are the finest the fields go, so `OffsetSpinner` rounds to the
millisecond and shows what it will actually store. The engine holds skews in
microseconds and a hand-edited profile could carry one; opening this dialog on
such a value and accepting rounds it, which is then reported like any other
change rather than hidden.

## Why one dialog for one file and for all of them

The dock's right-click adjusts the file that was clicked; Edit > Time Offsets
adjusts every open file. That is the same question asked about a different
number of files, so it is one dialog built over a list -- which also makes the
all-files form the one place every offset can be seen at once.

Like the other dialogs here it settles plain data and touches no session: it is
handed `SourceOffset` rows and hands back `{source index: skew_us}` for the
ones that moved. `MainWindow` owns the re-weave, because only the window knows
what else a changed merge order invalidates.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..index.civil import format_wall_us
from . import theme

HOUR_US = 3_600_000_000
MINUTE_US = 60_000_000
SECOND_US = 1_000_000
MILLI_US = 1_000

MAX_US = 999 * HOUR_US + 59 * MINUTE_US + 59 * SECOND_US + 999 * MILLI_US
"""
The largest offset the fields hold: ``999:59:59.999``, about six weeks.

Generous on purpose. A whole-hour zone correction is one hour and clock drift
is seconds, but a container image with the wrong date baked into it is days
out, and that is a real log somebody has to read.
"""

SWATCH = 10
"""The source colour chip, matching the dock's."""

SCROLL_ABOVE = 8
"""Rows above which the list gets a scroll area instead of growing the dialog."""


def split_offset(us: int) -> tuple[int, int, int, int, int]:
    """
    `us` as `(sign, hours, minutes, seconds, millis)`, the sign being +1 or -1.

    Sub-millisecond microseconds are dropped, because there is no field for
    them. `OffsetSpinner` rounds before it ever gets here, so this is never the
    thing that loses them.
    """
    sign = -1 if us < 0 else 1
    rest = abs(int(us))
    hours, rest = divmod(rest, HOUR_US)
    minutes, rest = divmod(rest, MINUTE_US)
    seconds, rest = divmod(rest, SECOND_US)
    return sign, hours, minutes, seconds, rest // MILLI_US


def format_offset(us: int) -> str:
    """
    An offset as `+0:01:30.000`.

    Always signed, including zero, so a status line reading `+0:00:00.000`
    says "this file is now unshifted" rather than looking like a missing value.
    """
    sign, hours, minutes, seconds, millis = split_offset(us)
    return (f"{'-' if sign < 0 else '+'}{hours}:{minutes:02d}:"
            f"{seconds:02d}.{millis:03d}")


def _round_ms(us: int) -> int:
    """To the nearest millisecond, away from zero on a tie."""
    sign = -1 if us < 0 else 1
    return sign * ((abs(int(us)) + MILLI_US // 2) // MILLI_US) * MILLI_US


class _StepSpin(QSpinBox):
    """
    One field of an offset, which reports its arrows instead of obeying them.

    `stepBy` is the single funnel Qt puts an arrow click, an up/down key and a
    wheel step through, so overriding it catches all three and the owning
    `OffsetSpinner` sees every nudge as a signed number of units.

    `stepEnabled` is forced open because Qt greys an arrow out at the end of a
    field's range -- and 59 seconds and 0 seconds are precisely where the carry
    has to happen. Without it the seconds arrow would stop dead at 59, and the
    only way to reach `1m 0s` would be to type it.
    """

    stepped = Signal(int)

    def stepBy(self, steps: int) -> None:              # noqa: N802  (Qt naming)
        self.stepped.emit(int(steps))

    def stepEnabled(self) -> QAbstractSpinBox.StepEnabledFlag:  # noqa: N802
        return (QAbstractSpinBox.StepEnabledFlag.StepUpEnabled
                | QAbstractSpinBox.StepEnabledFlag.StepDownEnabled)


class OffsetSpinner(QWidget):
    """
    A signed `h m s ms` offset over one microsecond total.

    `changed` carries the new total, and only when it really changed -- the
    widget redraws its fields from the total constantly, and a dialog that
    re-previewed on every redraw would flicker.

    The sign is sticky at zero. Someone who presses `-` and then types 90 into
    the seconds box means minus ninety seconds; a sign derived purely from the
    total has nothing to remember between those two actions, and would give
    them plus.
    """

    changed = Signal("qlonglong")
    """
    The new total, in microseconds.

    `qlonglong` and not `int`: Qt's `int` is 32 bits, and a 36-minute offset in
    microseconds already overflows it -- which PySide reports as a warning and
    then an `OverflowError` out of `emit`, from a signal that looked fine for
    every value anyone tested by hand.
    """

    FIELDS = (("h", HOUR_US, 999), ("m", MINUTE_US, 59),
              ("s", SECOND_US, 59), ("ms", MILLI_US, 999))

    LONG_NAMES = {"h": "hours", "m": "minutes",
                  "s": "seconds", "ms": "milliseconds"}

    def __init__(self, us: int = 0, parent: QWidget | None = None):
        super().__init__(parent)
        self._mag = 0
        self._negative = False
        self._rendering = False
        self._boxes: list[_StepSpin] = []

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        self._sign = QPushButton("+")
        self._sign.setCheckable(True)
        self._sign.setFixedWidth(28)
        self._sign.setToolTip(
            "Minus moves this file earlier in the merged view, plus later. "
            "Stepping a field down through zero flips it for you.")
        self._sign.toggled.connect(self._sign_toggled)
        row.addWidget(self._sign)

        for name, unit, top in self.FIELDS:
            box = _StepSpin()
            box.setRange(0, top)
            box.setSuffix(f" {name}")
            box.setAlignment(Qt.AlignmentFlag.AlignRight)
            box.setAccessibleName(self.LONG_NAMES[name])
            box.setToolTip(f"{self.LONG_NAMES[name].capitalize()} of offset")
            box.stepped.connect(
                lambda steps, unit=unit: self._stepped(unit, steps))
            box.valueChanged.connect(self._typed)
            row.addWidget(box)
            self._boxes.append(box)

        # All four to the width of the widest, which is `999 ms`.
        #
        # `sizeHint` and not a pixel count: a spin box sizes itself from its
        # own maximum, its suffix, its font and its style's arrows, every one
        # of which moves with the theme and the display scale. A width chosen
        # by eye looks right on the machine it was chosen on and clips `30 s`
        # to `3` somewhere else -- which is not a cosmetic defect, it is a
        # wrong number on screen.
        widest = max(box.sizeHint().width() for box in self._boxes)
        for box in self._boxes:
            box.setFixedWidth(widest)

        self.set_us(us)

    # ------------------------------------------------------------------

    def us(self) -> int:
        """The offset in microseconds, rounded to the millisecond."""
        return -self._mag if self._negative else self._mag

    def set_us(self, us: int) -> None:
        """Set the offset from outside. Emits `changed` only if it moved."""
        self._set(us)

    def zero(self) -> None:
        """Back to no offset at all, sign included."""
        self._negative = False
        self._set(0)

    # ------------------------------------------------------------------

    def _set(self, us: int) -> None:
        us = max(-MAX_US, min(MAX_US, _round_ms(us)))
        if us != 0:
            self._negative = us < 0
        before = self.us()
        self._mag = abs(us)
        self._render()
        if self.us() != before:
            self.changed.emit(self.us())

    def _render(self) -> None:
        """
        Redraw the four fields and the sign from the total.

        `_rendering` is up throughout, because `setValue` and `setChecked` both
        emit, and the handlers they reach would read the half-written state
        back out and call this again.
        """
        self._rendering = True
        try:
            _, hours, minutes, seconds, millis = split_offset(self._mag)
            for box, value in zip(self._boxes,
                                  (hours, minutes, seconds, millis),
                                  strict=True):
                box.setValue(value)
            self._sign.setChecked(self._negative)
            self._sign.setText("-" if self._negative else "+")
        finally:
            self._rendering = False

    def _stepped(self, unit: int, steps: int) -> None:
        self._set(self.us() + steps * unit)

    def _typed(self, _value: int = 0) -> None:
        if self._rendering:
            return
        mag = sum(box.value() * unit
                  for box, (_n, unit, _top) in zip(self._boxes, self.FIELDS,
                                                   strict=True))
        self._set(-mag if self._negative else mag)

    def _sign_toggled(self, on: bool) -> None:
        if self._rendering:
            return
        self._negative = bool(on)
        self._set(-self._mag if on else self._mag)


@dataclass(frozen=True)
class SourceOffset:
    """
    One file as the dialog needs to see it -- no session, no index.

    `first_us` is the file's earliest *raw* timestamp, or 0 if it has none. It
    is only ever displayed, and it is what turns `+1:30:00` from an abstract
    number into "this file's first line moves to 14:32" -- the check a reader
    actually wants before clicking OK.
    """

    index: int
    alias: str
    colour: str = ""
    skew_us: int = 0
    first_us: int = 0


class TimeOffsetDialog(QDialog):
    """
    Adjust one file's clock offset, or every open file's.

    One row per `SourceOffset`, in the order given -- which is source order, so
    the list reads the same way round as the dock. `offsets()` reports only the
    rows that moved, so accepting without touching anything is genuinely a
    no-op and the window does not rebuild a merge for nothing.
    """

    def __init__(self, rows: list[SourceOffset],
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._rows = list(rows)
        one = self._rows[0] if len(self._rows) == 1 else None
        self.setWindowTitle(
            f"Time offset - {one.alias}" if one else "Time offsets")

        hint = QLabel(
            "A positive offset moves a file's entries later in the merged "
            "view, a negative one earlier. Nothing is re-read and nothing is "
            "re-indexed: the files are re-woven when you click OK.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {theme.DIM};")

        grid = QWidget()
        self._grid = QGridLayout(grid)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(10)
        self._grid.setVerticalSpacing(6)
        self._grid.setColumnStretch(2, 1)

        self.spinners: dict[int, OffsetSpinner] = {}
        self._previews: dict[int, QLabel] = {}
        for r, source in enumerate(self._rows):
            self._grid.addWidget(self._name_of(source), r, 0)
            spinner = OffsetSpinner(source.skew_us)
            spinner.changed.connect(
                lambda _us, i=source.index: self._preview(i))
            self.spinners[source.index] = spinner
            self._grid.addWidget(spinner, r, 1)
            preview = QLabel("")
            preview.setStyleSheet(f"color: {theme.DIM};")
            self._previews[source.index] = preview
            self._grid.addWidget(preview, r, 2)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        # A custom button and not `StandardButton.Reset`, which reads as "put
        # back what it was". This clears the offsets to nothing, which is what
        # someone who has over-nudged a file is reaching for.
        self._zero = QPushButton("Zero" if one else "Zero all")
        self._zero.setToolTip("Set the offset back to none")
        self._zero.clicked.connect(self._zero_all)
        self._buttons.addButton(self._zero,
                                QDialogButtonBox.ButtonRole.ResetRole)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        if len(self._rows) > SCROLL_ABOVE:
            # Twenty open files would otherwise make a dialog taller than the
            # screen, and a dialog whose OK button is off the bottom edge
            # cannot be accepted at all.
            area = QScrollArea()
            area.setWidget(grid)
            area.setWidgetResizable(True)
            area.setFrameShape(QScrollArea.Shape.NoFrame)
            layout.addWidget(area, 1)
        else:
            layout.addWidget(grid)
            layout.addStretch(1)
        layout.addWidget(self._buttons)
        self.setMinimumWidth(560)

        for source in self._rows:
            self._preview(source.index)
        if self._rows:
            self.spinners[self._rows[0].index].setFocus()

    # ------------------------------------------------------------------

    def _name_of(self, source: SourceOffset) -> QWidget:
        """The dock's swatch and alias, so a row is recognisable at a glance."""
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        if source.colour:
            chip = QLabel()
            pix = QPixmap(SWATCH, SWATCH)
            pix.fill(QColor(source.colour))
            chip.setPixmap(pix)
            row.addWidget(chip)
        name = QLabel(source.alias)
        name.setToolTip(source.alias)
        row.addWidget(name)
        row.addStretch(1)
        return holder

    def _preview(self, index: int) -> None:
        """
        What this row's offset does, in words, live.

        The first entry's time is the honest example: it is a real line in a
        real file, so "first entry" can be checked against the log itself. With
        no timestamp to move, the offset alone is all there is to say.
        """
        us = self.spinners[index].us()
        source = next(s for s in self._rows if s.index == index)
        text = format_offset(us)
        if source.first_us:
            text += ("   first entry "
                     + format_wall_us(source.first_us + us, micros=False))
        self._previews[index].setText(text)

    def _zero_all(self) -> None:
        for spinner in self.spinners.values():
            spinner.zero()

    # ------------------------------------------------------------------

    def values(self) -> dict[int, int]:
        """Every row's offset, by source index."""
        return {i: s.us() for i, s in self.spinners.items()}

    def offsets(self) -> dict[int, int]:
        """Only the rows that moved -- what the window needs to apply."""
        return {s.index: self.spinners[s.index].us() for s in self._rows
                if self.spinners[s.index].us() != s.skew_us}

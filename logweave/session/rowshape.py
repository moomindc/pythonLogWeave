"""
What one entry looks like as display lines -- SPEC 9.1 (M8a), 8.3.

One definition with two readers, which is the whole reason it is a module of
its own rather than a method on the view. `ui.mergedview` **paints** these
lines; `session.overview` **measures** them, because the minimap is a map of
the text and a map that disagreed with the territory by a line would be worse
than no map. Before this existed the two would have had a split rule and a
cap each, and they would have drifted apart on exactly the entries that matter
-- the enormous ones.

Qt-free, like everything else in `session`, and pure: the callers cache, since
they know what they are scrolling.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

LINES_PER_ENTRY_MAX = 2_000
"""
Display lines one entry may occupy before the rest is summarised.

A multi-line entry is whatever the writer put between two timestamps, and that
is not always a stack trace: a SOAP service logging a whole request body, or a
crash handler dumping a heap, can put tens of thousands of lines under one
clock reading. Past this the entry draws `MORE_LINES` and stops, so one entry
can never own the scrollbar -- at 2000 lines it is already forty screenfuls,
which is past any plausible reading of "show me the whole trace".

The frame cost is bounded by the viewport either way, so this is about the
*scroll*, not the paint.
"""

MORE_LINES = "… +{n:,} more lines"
"""What a capped entry shows in place of its tail. See `LINES_PER_ENTRY_MAX`."""


def display_lines(row, *, trim: bool = True) -> list[str]:
    """
    The entry as one string per line on screen.

    Two things happen here. A leading timestamp is trimmed when the column
    beside it is showing that same value (SPEC 9.5) -- from the first line
    only, since that is the only one that carries it. And a multi-line entry is
    split: `drawText` does not wrap on a newline, it draws one as a glyph, so
    an entry handed over whole runs its continuation lines on to the end of the
    first. Until M8a the answer was to draw the head and a marker, which hid the
    body of every stack trace in the log.

    A list even for the single-line case, which is nearly every row. The
    alternative -- a string, and a list only when `multiline` -- puts a type
    test in four paint passes to save one tuple-sized allocation a row.
    """
    text = row.message if trim else row.text
    if not row.multiline:
        return [text]
    lines = [line.rstrip("\r") for line in text.split("\n")]
    if len(lines) > LINES_PER_ENTRY_MAX:
        hidden = len(lines) - LINES_PER_ENTRY_MAX
        lines = lines[:LINES_PER_ENTRY_MAX]
        lines.append(MORE_LINES.format(n=hidden))
    return lines


@dataclass(frozen=True)
class Shape:
    """
    The geometry of one entry's lines, with the characters thrown away.

    What the minimap draws from: a bar per line, starting where the text starts
    and as long as the text is. Indentation is kept separately rather than
    folded into the length because it is half of what makes a stack trace
    recognisable from across the window -- a block of lines all starting in
    from the margin, which no amount of bar length can say.
    """

    indent: np.ndarray
    """`(lines,)` int64: leading whitespace, in characters."""

    length: np.ndarray
    """`(lines,)` int64: the whole line, in characters, indent included."""

    @property
    def lines(self) -> int:
        return int(self.indent.size)


def shape_of(lines: list[str]) -> Shape:
    """
    Measure what `display_lines` produced.

    A tab counts as **one** character, which is what it is worth on screen:
    `drawText` draws it as a single glyph at the fixed-pitch advance, so a map
    that expanded tabs to four would show an indent the view does not have. It
    costs tab-indented traces some of their shape, and the alternative costs
    the map its agreement with the thing it is a map of.
    """
    indent = np.empty(len(lines), dtype=np.int64)
    length = np.empty(len(lines), dtype=np.int64)
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        indent[i] = len(line) - len(stripped)
        length[i] = len(line)
    return Shape(indent=indent, length=length)

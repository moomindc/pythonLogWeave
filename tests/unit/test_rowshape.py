"""
What an entry's display lines are -- SPEC 9.1 (M8a), 8.3.

One rule with two readers, so it gets its own tests: the view paints these
lines and the minimap measures them, and the two agreeing is the invariant the
text map rests on. A disagreement of one line would show as a row of the entry
below bleeding through, on some files only.
"""

from __future__ import annotations

import numpy as np

from logweave.session.rowshape import (
    LINES_PER_ENTRY_MAX,
    MORE_LINES,
    display_lines,
    shape_of,
)


class FakeRow:
    """
    Enough of `session.Row` to measure: the shape rule reads four fields.

    A stand-in rather than a real session, because every case worth testing
    here -- an entry of ten thousand lines, a line of nothing but whitespace --
    is one a log file would need hundreds of lines of scaffolding to produce,
    and the detector would refuse some of them outright (FR-19).
    """

    def __init__(self, text: str, *, msg_from: int = 0, multiline=None):
        self.text = text
        self.msg_from = msg_from
        self.multiline = ("\n" in text) if multiline is None else multiline

    @property
    def message(self) -> str:
        return self.text[self.msg_from:] if self.msg_from else self.text


def test_a_single_line_entry_is_one_line_unchanged():
    row = FakeRow("2026-10-04 10:00:00 INFO up")
    assert display_lines(row) == [row.text]


def test_the_timestamp_is_trimmed_from_the_first_line_only():
    """
    SPEC 9.5: the trim removes a duplicate of what the column beside it shows,
    and only the first line of an entry carries one.
    """
    row = FakeRow("2026-10-04 10:00:00 ERROR boom\n    at Thing.run()",
                  msg_from=20)
    assert display_lines(row, trim=True) == ["ERROR boom", "    at Thing.run()"]
    assert display_lines(row, trim=False) == [
        "2026-10-04 10:00:00 ERROR boom", "    at Thing.run()"]


def test_a_multiline_entry_is_split_and_keeps_its_indentation():
    """
    The indentation is half of what makes a trace recognisable, so the split
    must not strip it -- only the carriage return a CRLF file leaves behind.
    """
    row = FakeRow("ERROR boom\r\n\tat Thing.run()\r\n\t... 28 more")
    assert display_lines(row) == ["ERROR boom", "\tat Thing.run()",
                                  "\t... 28 more"]


def test_a_blank_line_inside_an_entry_is_kept():
    """
    It is a line on screen, so it is a line here: dropping it would put the
    layout a row out of step with the paint, which is the one thing this
    module exists to prevent.
    """
    row = FakeRow("ERROR boom\n\nCaused by: nothing")
    assert display_lines(row) == ["ERROR boom", "", "Caused by: nothing"]


def test_an_entry_longer_than_the_cap_says_how_much_it_hid():
    """
    `LINES_PER_ENTRY_MAX`: a crash handler can put tens of thousands of lines
    under one clock reading, and one entry must not own the scrollbar.
    """
    row = FakeRow("ERROR dumping\n" + "\n".join(f"line {i}" for i in range(9_999)))
    lines = display_lines(row)
    assert len(lines) == LINES_PER_ENTRY_MAX + 1
    hidden = 10_000 - LINES_PER_ENTRY_MAX
    assert lines[-1] == MORE_LINES.format(n=hidden)
    assert f"{hidden:,}" in lines[-1], "the number reads as a number"


def test_an_entry_exactly_at_the_cap_is_not_summarised():
    """Off by one here would hide a line and claim it had hidden none."""
    row = FakeRow("\n".join(f"line {i}" for i in range(LINES_PER_ENTRY_MAX)))
    lines = display_lines(row)
    assert len(lines) == LINES_PER_ENTRY_MAX
    assert lines[-1] == f"line {LINES_PER_ENTRY_MAX - 1}"


def test_the_shape_is_the_indent_and_the_whole_length():
    shape = shape_of(["ERROR boom", "    at Thing.run()", ""])
    assert shape.lines == 3
    assert shape.indent.tolist() == [0, 4, 0]
    assert shape.length.tolist() == [10, 18, 0]
    assert shape.indent.dtype == np.int64


def test_a_tab_counts_as_one_character():
    """
    What it is worth on screen: `drawText` draws a tab as a single glyph at the
    fixed-pitch advance, so a map that expanded tabs to four would show an
    indent the view does not have.
    """
    shape = shape_of(["\tat Thing.run()"])
    assert shape.indent.tolist() == [1]


def test_a_line_of_only_whitespace_has_no_text_on_it():
    """
    Indent equal to length, which the renderer draws as nothing -- correct,
    because there is nothing on the line to draw.
    """
    shape = shape_of(["    "])
    assert shape.indent.tolist() == shape.length.tolist() == [4]


def test_measuring_nothing_is_an_empty_shape_not_an_error():
    shape = shape_of([])
    assert shape.lines == 0
    assert shape.indent.size == shape.length.size == 0

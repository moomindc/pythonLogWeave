"""
`MergedLogView` -- the merged log widget. SPEC 9, FR-28, FR-36a, NFR-5.

A `QAbstractScrollArea` with custom painting rather than a `QTableView`. SPEC 9.1
gives the reasons; two are worth restating because they are not stylistic:

* **Row counts.** `QModelIndex.row()` is a C++ `int`. NFR-15's ceiling is
  2x10^9 rows, which is inside int32 by about 7% -- no margin at all for a view
  that also does arithmetic on row numbers. Painting from an int64 row index
  sidesteps the question entirely.
* **The frame budget.** Painting ~60 rows directly is a known, bounded cost.
  An item view's delegate machinery is not, and NFR-5 is 16 ms.

## Variable row height, without the prefix sum that forbade it (M8a)

SPEC 9.1 ruled out variable-height rows, and the reason was sound: answering
"which row is at pixel y" would need a prefix sum of row heights -- 8 bytes a
row, which is *precisely* the structure the checkpointed merge exists to avoid
(SPEC 6.1: 16 GB at the row ceiling). So a multi-line entry showed its first
physical line and a marker, and a Java stack trace -- the single most
informative thing in an application log -- was one line of "Exception in
thread" with its body hidden.

The prefix sum is only needed if the viewport can begin at an arbitrary
*line*. It cannot: **the scroll unit is the entry**, so the top of the viewport
is always an entry boundary and `top_row` is still a row index read straight
off the scrollbar. Heights then accumulate *downward* over the ~60 entries on
screen, which is what `_layout` does, once a frame, over data `paintEvent` was
fetching anyway. Nothing per-row is materialised, nothing is cached beyond the
visible window, and the mapping is O(window) at ten rows or ten billion.

Two things follow from that choice rather than from the implementation:

* A display line is **always** `_row_h` tall, uniformly. An entry is `n` of
  them. That is what keeps every pixel/line conversion a multiplication and
  lets a scroll still be a blit (`scrollContentsBy`).
* Scrolling *within* a tall entry is a sub-scrollbar affair: `_top_line` holds
  the display-line offset into the top entry, so a wheel step moves three
  lines rather than jumping a forty-line trace whole. The scrollbar itself
  still addresses entries, which is all it ever could at NFR-15's ceiling.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QWheelEvent
from PySide6.QtWidgets import QAbstractScrollArea, QWidget

from ..highlight import RowStyle, Ruleset, Span, Style, default_ruleset
from ..session import Session
from ..session import palette as pal
from ..session.find import Query
from ..session.overview import ORDINARY
from ..session.rowformat import (
    Columns,
    Preset,
    RowFormatter,
    SourceNaming,
)
from ..session.rowshape import display_lines
from ..session.timefmt import TimeFormatter
from . import theme

SCROLL_UNITS_MAX = 1_000_000_000
"""
Largest value put into a Qt scrollbar.

Qt scrollbars are `int`, so the hard ceiling is 2^31-1. NFR-15's two billion
rows would fit with 7% to spare, which is not enough margin for a widget that
also computes page steps and products internally. Past this, the scrollbar is
scaled and the mapping is done here in Python ints.
"""

LANE_GAP = 1
MARK_GUTTER = 6
PAD = 8

ALIAS_CHARS_MAX = 14
"""
Widest alias column, in characters.

An alias is meant to be a short tag -- the shortest part of the filename that
tells it apart (FR-29) -- so a column wide enough for a full path would be the
feature working badly rather than generously. A longer alias is elided.
"""


FONT_MIN = 6
FONT_MAX = 32
"""
Point-size limits for the user's zoom (FR-38).

Below 6 the fixed-pitch advance rounds to the same integer for several sizes,
so a step does nothing visible; above 32 a screenful is a dozen rows and the
merged view stops being one.
"""

SPAN_LIMIT = 32
"""
Styled spans drawn per row.

A pathological rule -- a single character, or `\\w` -- can match hundreds of
times in one line, and each span is a separate `drawText`. The cap keeps a bad
rule from turning one row into the whole frame budget; the spans that survive
are the highest-priority ones, because they are sorted before this is applied.
"""

LAYOUT_CHUNK = 64
"""
Entries fetched per `session.rows` call while walking a layout.

About a screenful, so the common walks are one call. Per-entry fetching would
be correct and would turn the first paint after a seek -- the one frame where
nothing is in the text cache -- into sixty round trips through the decode path.
"""

LINE_CACHE_ROWS = 65_536
"""
Entry heights held, against `Session`'s 4096 decoded texts.

Sixteen times as many because an answer is three ints and the text it came from
is a few hundred bytes: this is what makes scrolling back over ground already
covered free, and the walks that place the viewport need heights for entries
they will not paint. See `MergedLogView._lines`.
"""

LAYOUT_WALK_MAX = 4
"""
Screenfuls `_lines_between` will measure before giving up and saying so.

It exists to keep `scrollContentsBy`'s blit decision cheap: past a few screens
there is nothing on screen worth preserving, so the answer stops being worth
computing and a full repaint is both simpler and no slower.
"""

COPY_ROW_LIMIT = 200_000
"""
Most rows one Ctrl+C will put on the clipboard.

A clipboard is not an export target: at ~100 bytes a row this is already a 20 MB
string, and the row ceiling is 2x10^9. Past this the copy is refused and says so,
rather than appearing to work and silently giving back part of the selection.
"""


@dataclass(frozen=True)
class _Band:
    """
    One entry's place in the viewport: the rows `_layout` walked out.

    `y` is the top of the entry in viewport pixels and may be **negative** --
    the first band is offset by `_top_line` when the reader is part-way down a
    tall entry. `lines` is what is drawn, already capped, so `height` and the
    text agree by construction rather than by two call sites keeping in step.
    """

    row: object
    """The `session.Row`, carried so `paintEvent` does not fetch it twice."""

    y: int
    lines: list[str]
    row_h: int

    @property
    def height(self) -> int:
        return len(self.lines) * self.row_h

    @property
    def bottom(self) -> int:
        return self.y + self.height


class MergedLogView(QAbstractScrollArea):
    """The merged, time-ordered view of every open source."""

    rowsChanged = Signal()
    currentRowChanged = Signal("qlonglong")
    """
    `qlonglong`: a row number is int64 here on purpose (SPEC 9.1), and
    `Signal(int)` would narrow it back to the C++ `int` this view exists to
    avoid -- silently, at the row ceiling, through a signal connection.
    """
    copied = Signal(int)
    copyRefused = Signal(int)
    tailingChanged = Signal(bool)
    """FR-22: auto-scroll started or stopped following the tail."""
    timestampVisibilityChanged = Signal(bool)
    fontPointChanged = Signal(int)

    def __init__(self, session: Session, parent: QWidget | None = None):
        super().__init__(parent)
        self.session = session
        self._current_row = 0
        self._anchor_row = 0
        self._top_row = 0
        self._paint_count = 0
        self._last_painted = 0

        self._top_line = 0
        """
        Display lines of the top entry that are scrolled off the top.

        The whole of what variable-height rows add to the scroll state, and the
        reason the scrollbar did not have to change: it still addresses entries
        (see the module docstring), and this covers the inside of the tall one
        you are reading. Reset by every seek, because a seek means "put that
        row on screen" and landing part-way into it would be answering a
        different question.
        """
        self._lines: OrderedDict[tuple[int, int], int] = OrderedDict()
        """
        `(source, entry) -> display lines`, most recently used last.

        Three ints an entry, so 65,536 of them is a rounding error against
        `Session`'s own 4096 decoded texts -- and that asymmetry is the point.
        The walks that place the viewport (`_lines_between`, `_tail_row`) need
        heights for entries they are not going to paint, and re-deriving a
        height means re-decoding the text. Holding the *answer* for sixteen
        screenfuls either side makes scrolling back over ground already covered
        free.

        Counted from the decoded text and deliberately not from `line_no`
        deltas, which look like they would do and do not: an entry's byte range
        runs to the start of the next one, so it carries any blank line after
        its terminator, and the two measures disagree by a line on exactly the
        logs that put a blank line between records. A layout that disagreed
        with what was painted by one line would show as a row of pixels of the
        row below bleeding through, intermittently, on some files only.
        """
        self._layout_key: tuple | None = None
        self._bands: list[_Band] = []
        self._origin = (0, 0)
        """
        `(top_row, top_line)` as of the last paint -- `scrollContentsBy`.

        Compared against where the view is *now* to work out how far the
        contents moved, rather than trusting the `dy` Qt hands over: `dy` is in
        scrollbar units, which stopped being the same thing as display lines
        the moment an entry could be forty of them.
        """
        self._show_timestamp = True
        self._show_alias = False
        self._show_line_no = False
        self._lane_width = theme.LANE_WIDTH_DEFAULT
        self._lane_colours: list[QColor] = []
        self._tailing = False
        """FR-22: whether a follow append should drag the view to the bottom."""
        self.verticalScrollBar().valueChanged.connect(self._user_scrolled)
        self._self_scroll = 0
        """
        Depth of auto-scrolls in progress -- see `scroll_to_tail`.

        FR-22 wants scrolling *up* to pause auto-scroll, and the only evidence
        available is a scrollbar value that moved. Auto-scroll moves it too, so
        without this counter following the tail would switch itself off on the
        first append it handled.
        """
        self._aliases: list[str] = []
        self._alias_w = 0
        self._line_no_w = 0

        self._find: re.Pattern[str] | None = None
        """
        The find term, compiled against *displayed* text (FR-44).

        Deliberately a second match rather than a reuse of `find.Hits`. The
        hits are durable `(source, entry)` pairs -- which entry matched -- and
        painting needs something they do not carry: where in the decoded,
        timestamp-trimmed, possibly elided line the characters are. Re-matching
        is one regex over the ~48 rows on screen, which is nothing next to the
        bytes a scan reads, and it stays correct when the display changes
        (timestamp column toggled, multi-line row collapsed) without the scan
        being told.
        """
        self._find_row = -1
        """The row holding the hit the user is standing on, or -1."""

        self.highlights: Ruleset = default_ruleset()
        """
        The rules the message text is painted with (FR-30, FR-31).

        Replaceable wholesale, because that is what applying an edited rule list
        is: `view.highlights = new_ruleset` then `refresh()`. The view holds no
        derived state from it other than the colour cache, which is keyed by the
        hex strings the rules carry.
        """

        self._time = TimeFormatter()
        """
        How the timestamp column is rendered (FR-35).

        Held as a built formatter rather than as a `TimeDisplay`, because the
        relative modes need the session's span to settle their width and the
        view is not the thing that knows when that has changed -- the window
        builds one with `timefmt.for_span` and hands it over. Set before the
        font, since the column's width is measured from `sample`.
        """

        self._font_point = theme.FONT_POINT
        self._apply_font(theme.FONT_POINT)

        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.viewport().setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._cache_colours()
        self.refresh()

    # ------------------------------------------------------------------
    # font and geometry
    # ------------------------------------------------------------------

    def _apply_font(self, point: int) -> None:
        """
        Set the font and recompute everything measured from it.

        Four faces are built, not one: a `bold` or `italic` highlight rule needs
        a face to draw with, and building them per row would put font
        construction in the frame budget.

        **Bold is only used if it does not change the advance width.** Spans are
        positioned arithmetically from `_char_w` -- the only reason painting is
        independent of line length -- so a bold face a fraction wider would
        shift every span after the first by a growing fraction of a character.
        Most monospace families keep the advance; the ones that do not get
        colour and no weight, which is a far better failure than creeping
        misalignment.
        """
        base = QFont(theme.MONO_FAMILY, point)
        base.setStyleHint(QFont.StyleHint.Monospace)
        base.setFixedPitch(True)
        self.setFont(base)
        # Explicitly on the viewport too. A scroll area's viewport inherits the
        # font when it is first created and then stops: with a style sheet on
        # the window, Qt marks the viewport's font as its own and later
        # propagation is ignored, so a zoom reached `self` and nothing else.
        self.viewport().setFont(base)

        self._font = base
        self._metrics = QFontMetrics(base)
        self._char_w = max(1, self._metrics.horizontalAdvance("0"))
        self._row_h = self._metrics.height() + theme.ROW_PADDING
        # The timestamp column is a fixed width because every format renders to
        # a fixed width (FR-35); measuring the widest rendered stamp once
        # avoids reflow while scrolling.
        self._ts_w = self._metrics.horizontalAdvance(self._time.sample) + PAD

        bold = QFont(base)
        bold.setBold(True)
        italic = QFont(base)
        italic.setItalic(True)
        bold_italic = QFont(bold)
        bold_italic.setItalic(True)
        self._faces = {
            (False, False): base,
            (True, False): bold,
            (False, True): italic,
            (True, True): bold_italic,
        }
        self._can_bold = (
            QFontMetrics(bold).horizontalAdvance("0") == self._char_w
        )
        self._can_italic = (
            QFontMetrics(italic).horizontalAdvance("0") == self._char_w
        )

    def _face(self, bold: bool, italic: bool) -> QFont:
        return self._faces[(bold and self._can_bold, italic and self._can_italic)]

    @property
    def font_point(self) -> int:
        return self._font_point

    def set_font_point(self, point: int) -> None:
        """
        Change the text size, keeping the current row where it is (FR-38).

        The row the user was looking at is restored afterwards rather than the
        scroll offset: fewer rows fit at a larger size, so preserving the pixel
        offset would move the content they were reading off the screen.
        """
        point = max(FONT_MIN, min(FONT_MAX, int(point)))
        if point == self._font_point:
            return
        anchor = self.top_row()
        self._font_point = point
        self._apply_font(point)
        self.refresh()
        self.scroll_to_row(anchor)
        self.fontPointChanged.emit(point)

    def zoom(self, steps: int) -> None:
        self.set_font_point(self._font_point + steps)

    def reset_font(self) -> None:
        self.set_font_point(theme.FONT_POINT)

    def _cache_colours(self) -> None:
        self._bg = QColor(theme.BACKGROUND)
        self._fg = QColor(theme.FOREGROUND)
        self._dim = QColor(theme.DIM)
        self._grid = QColor(theme.GRID)
        self._sel = QColor(theme.SELECTION)
        self._stamp = QColor(theme.TIMESTAMP)
        self._stamp_inferred = QColor(theme.TIMESTAMP_INFERRED)
        # Two maps, because the mark and the message are different surfaces,
        # and both stop colouring at `pal.COLOUR_FROM`.
        #
        # `_sev` paints the severity bar in the left gutter. Below the floor it
        # is the strips' `ORDINARY` grey, and that is not a coincidence: the
        # gutter mark is the per-row form of a minimap band, so the two have to
        # agree -- an INFO row whose mark was saturated blue beside a minimap
        # that draws INFO as ordinary traffic would make the map disagree with
        # the rows it is a map of. The mark is still *drawn* for those rows, so
        # "this line says something about its level" is still visible; it just
        # stops shouting.
        #
        # `_sev_text` is what the *message* is painted in, and below the floor
        # it is the ordinary foreground rather than a grey: a message is read,
        # not scanned, and dimming most of a file would make it look disabled.
        quiet = QColor(*ORDINARY)
        self._sev = {
            k: (QColor(v) if pal.is_loud(k) else quiet)
            for k, v in pal.SEVERITY_COLOURS.items()
        }
        self._sev_text = {
            k: (QColor(v) if pal.is_loud(k) else QColor(theme.FOREGROUND))
            for k, v in pal.SEVERITY_COLOURS.items()
        }
        self._sev_bg = {k: QColor(v) for k, v in pal.SEVERITY_BACKGROUNDS.items()}
        # Rules carry colours as hex strings, so each distinct one is turned
        # into a `QColor` once and kept. A `QColor` per span per row per frame
        # would be thousands of allocations a second for no gain.
        self._rule_colours: dict[str, QColor] = {}

    def _colour(self, hex_str: str) -> QColor:
        got = self._rule_colours.get(hex_str)
        if got is None:
            got = QColor(hex_str)
            self._rule_colours[hex_str] = got
        return got

    @property
    def row_height(self) -> int:
        """
        The height of **one display line**, which is a whole row only for an
        entry that is one line long -- the overwhelming majority.

        Kept as the line height rather than becoming "the height of the row you
        are looking at", because every caller wants the former: the zoom steps
        it, the strips divide by it, and a row's own height is `_Band.height`.
        """
        return self._row_h

    def visible_lines(self) -> int:
        """Display lines the viewport can show. The unit the walks count in."""
        return max(1, self.viewport().height() // self._row_h)

    def visible_rows(self) -> int:
        """
        Entries on screen, which is `visible_lines()` only while nothing in
        view is multi-line -- the common case, and the identity every caller
        relied on before M8a.

        Still the right number for all of them: a page step, the scroll into
        view on `set_current_row` and the strips' viewport box all mean
        "entries you can see", and under a tall entry that is genuinely fewer.

        An empty layout falls back to the line count rather than to one row.
        That is the case where the merge could not serve the rows at `top_row`
        at all -- a view sized before its session has caught up, or a row count
        that has grown ahead of the merge behind it -- and "I cannot tell" is
        better answered with the uniform estimate, which is what this was
        before M8a, than with a 1 that would make a page step a single row.
        """
        bands = self._layout()
        return len(bands) if bands else self.visible_lines()

    # ------------------------------------------------------------------
    # layout -- variable row heights without a prefix sum (see module docs)
    # ------------------------------------------------------------------

    def _line_count(self, row) -> int:
        """
        Display lines for one fetched row, remembered by `(source, entry)`.

        Measured by asking `_row_lines` and counting what it gives back, rather
        than by a `count("\\n")` that would be cheaper and would be a second
        opinion: the cap, the `MORE_LINES` tail and the splitting rules all
        live there, and a layout that disagreed with the paint by a line would
        be a bug that only appeared on capped entries. One split per entry per
        cache lifetime is the price of there being one answer.
        """
        key = (row.source, row.entry)
        got = self._lines.get(key)
        if got is not None:
            self._lines.move_to_end(key)
            return got
        return self._remember(row, len(self._row_lines(row)))

    def _remember(self, row, lines: int) -> int:
        self._lines[(row.source, row.entry)] = lines
        if len(self._lines) > LINE_CACHE_ROWS:
            self._lines.popitem(last=False)
        return lines

    def _layout(self) -> list[_Band]:
        """
        The entries in the viewport, top down, with their pixel tops.

        Rebuilt when the origin, the geometry or the font changes and reused
        otherwise, because this is what `paintEvent`, `visible_rows`,
        `row_at_point` and the strips all read, several times a frame between
        them, and it decodes text to do it.

        The walk is the whole of SPEC 9.1's amendment: it starts at an entry
        boundary (`top_row`), accumulates downward until the viewport is full,
        and never looks at a row it is not about to draw. `_top_line` lifts the
        first band off the top of the viewport, which is how a tall entry can
        be read through rather than jumped over.
        """
        h = self.viewport().height()
        key = (self.top_row(), self._top_line, h, self._row_h,
               self.trims_timestamp(), self.session.total_rows,
               id(self.session))
        if key == self._layout_key:
            return self._bands

        bands: list[_Band] = []
        total = self.session.total_rows
        row = self.top_row()
        trim = self.trims_timestamp()
        y = 0
        while row < total and y < h:
            # A screenful at a time: one `session.rows` call per 64 entries
            # rather than per entry, which matters on the first paint after a
            # seek, when none of them are in the text cache.
            got = self.session.rows(row, LAYOUT_CHUNK)
            if not got:
                break
            for r in got:
                lines = self._row_lines(r, trim=trim)
                self._remember(r, len(lines))
                if not bands:
                    # The top entry is lifted by however much of it has been
                    # scrolled past. Clamped, because a scrollbar drag changes
                    # `top_row` without touching `_top_line` and the new top
                    # entry may be shorter than the old one.
                    off = min(self._top_line, len(lines) - 1)
                    y = -off * self._row_h
                bands.append(_Band(row=r, y=y, lines=lines, row_h=self._row_h))
                y += len(lines) * self._row_h
                if y >= h:
                    break
            row = bands[-1].row.row + 1 if bands else row + len(got)

        self._layout_key = key
        self._bands = bands
        return bands

    def _band_at(self, y: int) -> _Band | None:
        """The band covering viewport pixel `y`, or the nearest one."""
        bands = self._layout()
        if not bands:
            return None
        for band in bands:
            if y < band.bottom:
                return band
        return bands[-1]

    def _lines_between(self, lo: int, hi: int) -> int | None:
        """
        Display lines occupied by rows `[lo, hi)`, or None if that is too far
        to be worth measuring -- see `LAYOUT_WALK_MAX`.
        """
        lo, hi = max(0, int(lo)), max(0, int(hi))
        if hi <= lo:
            return 0
        if hi - lo > LAYOUT_WALK_MAX * self.visible_lines():
            return None
        lines = 0
        at = lo
        while at < hi:
            got = self.session.rows(at, min(LAYOUT_CHUNK, hi - at))
            if not got:
                break
            lines += sum(self._line_count(r) for r in got)
            at += len(got)
        return lines

    def _origin_showing(self, last_row: int) -> tuple[int, int]:
        """
        The `(row, line)` that puts `last_row`'s **final** display line at the
        bottom of the viewport.

        A walk back from `last_row` rather than `last_row - visible_rows() + 1`,
        which was the same number until an entry could be taller than one line
        and is now short by the height of whatever is at the bottom of the
        screen. Two callers need it and both were wrong without it: the tail
        (a log ending in a forty-line stack trace would scroll to within
        thirty-nine lines of its own last line and stop) and the scroll into
        view on `set_current_row` (a page down over a trace left the cursor
        below the bottom edge).

        The line part is why this returns a pair. An entry taller than the
        whole viewport -- a crash dump, which is exactly the sort of thing that
        ends a log -- has to be entered part-way down, and a row on its own
        cannot say so.
        """
        total = self.session.total_rows
        if not total:
            return (0, 0)
        want = self.visible_lines()
        end = max(0, min(int(last_row), total - 1)) + 1
        lines = 0
        row = end
        measured = False
        while row > 0:
            start = max(0, row - LAYOUT_CHUNK)
            got = self.session.rows(start, row - start)
            if not got:
                break
            measured = True
            for r in reversed(got):
                lines += self._line_count(r)
                if lines >= want:
                    return (r.row, lines - want)
            row = start
        if not measured:
            # The merge could not serve that part of the row space -- see
            # `visible_rows` for when that happens. The uniform estimate is the
            # pre-M8a answer and is right whenever heights cannot be known;
            # collapsing the scrollbar's range to zero, which is what falling
            # through to (0, 0) would do, is not.
            return (max(0, end - want), 0)
        return (0, 0)

    def _tail_origin(self) -> tuple[int, int]:
        """Where the end of the log sits -- `End`, and the scrollbar's top."""
        return self._origin_showing(self.session.total_rows - 1)

    def _tail_row(self) -> int:
        """The entry part of `_tail_origin` -- the scrollbar's maximum."""
        return self._tail_origin()[0]

    def _lane_area(self) -> int:
        k = len(self.session.sources)
        return k * (self.lane_pitch + LANE_GAP) + PAD if k else 0

    @property
    def lane_pitch(self) -> int:
        """
        The width one lane actually gets (FR-28, SPEC 9.2).

        Compressed to a hairline past `LANE_COMPRESS_ABOVE` sources, where the
        gutter would otherwise take more room than the messages and the colours
        stop being distinguishable anyway. The alias column is then the way to
        tell files apart, which is what it is for.
        """
        if len(self.session.sources) > theme.LANE_COMPRESS_ABOVE:
            # `min`, not the constant: a reader who asked for a 1px lane does
            # not get a 2px one back because they opened a twenty-first file.
            return min(self._lane_width, theme.LANE_WIDTH_COMPRESSED)
        return self._lane_width

    @property
    def lane_width(self) -> int:
        return self._lane_width

    def set_lane_width(self, px: int) -> None:
        px = max(theme.LANE_WIDTH_MIN, min(theme.LANE_WIDTH_MAX, int(px)))
        if px == self._lane_width:
            return
        self._lane_width = px
        self.refresh()

    @property
    def show_alias(self) -> bool:
        return self._show_alias

    def set_show_alias(self, show: bool) -> None:
        """
        The source alias as a text column (FR-29).

        On the right, beside the lanes, because that is where the question it
        answers lives: the lane says *which* file in colour, the alias says it
        in words. Off by default -- the lanes already answer it in less space,
        and this is the fallback for when there are too many of them, or when a
        screenshot has to survive being printed in grey.
        """
        show = bool(show)
        if show == self._show_alias:
            return
        self._show_alias = show
        self.refresh()

    @property
    def show_line_no(self) -> bool:
        return self._show_line_no

    def set_show_line_no(self, show: bool) -> None:
        """
        Each entry's line number *within its own file* (FR-29a).

        Not its position in the merged view, which is a number about the viewer
        rather than about the log. Shown on the left, before the timestamp,
        because that is where a line number goes -- an editor gutter, `grep -n`,
        a compiler error. Off by default per FR-29a; the value is always in the
        index and always goes out with an annotated copy, so turning this on
        reveals it rather than enabling it.
        """
        show = bool(show)
        if show == self._show_line_no:
            return
        self._show_line_no = show
        self.refresh()

    def _right_area(self) -> int:
        """Everything frozen on the right: alias, lanes."""
        return self._lane_area() + self._alias_w

    @property
    def _left_gutter(self) -> int:
        """
        Everything frozen on the left, before the timestamp.

        The severity mark, then the line-number column when it is on. A line
        number belongs on the left, where every editor and every `grep -n` puts
        it, and where the eye looks for it without being told.
        """
        return MARK_GUTTER + PAD + self._line_no_w

    @property
    def message_left(self) -> int:
        """Where the message column starts. Everything left of it is frozen."""
        return self._left_gutter + (self._ts_w if self._show_timestamp else 0)

    @property
    def show_timestamp(self) -> bool:
        return self._show_timestamp

    def set_show_timestamp(self, show: bool) -> None:
        """
        Show or hide the parsed timestamp column (SPEC 9.5).

        Worth hiding when every line already carries its own timestamp in a
        consistent position: the column is then a second copy of something
        already on the row, and the width is better spent on the message.
        """
        show = bool(show)
        if show == self._show_timestamp:
            return
        self._show_timestamp = show
        self.refresh()
        self.timestampVisibilityChanged.emit(show)

    @property
    def time_format(self) -> TimeFormatter:
        return self._time

    def set_time_format(self, formatter: TimeFormatter) -> None:
        """
        Change how the timestamp column reads (FR-35).

        Re-measures the column, because a format is allowed to be a different
        width from the last one -- that is most of the reason to change it --
        and the message column starts where this one ends.
        """
        self._time = formatter
        self._ts_w = self._metrics.horizontalAdvance(formatter.sample) + PAD
        self.refresh()

    def trims_timestamp(self) -> bool:
        """
        Whether a repeated leading timestamp is trimmed from the message.

        Tied to the column rather than being a setting of its own, and that
        interlock is the point: trimming only ever removes a *duplicate*, so it
        has to stop the moment the column holding the other copy goes away.
        Otherwise hiding a redundant column would hide the timestamp entirely,
        which is not something hiding a redundant column should ever do.
        """
        return self._show_timestamp

    def message_width(self) -> int:
        """The only part of a row that scrolls horizontally (FR-36a)."""
        return max(0, self.viewport().width() - self._right_area()
                   - self.message_left)

    @property
    def _scroll_scale(self) -> int:
        total = self.session.total_rows
        if total <= SCROLL_UNITS_MAX:
            return 1
        return -(-total // SCROLL_UNITS_MAX)   # ceil

    def refresh(self) -> None:
        """Re-read the row count from the session and resize the scrollbars."""
        total = self.session.total_rows
        # Hoisted out of the paint loop: with k sources the lanes are painted
        # k times a row, so constructing QColors inside would make painting
        # O(rows x sources) in allocations for a palette that never changes.
        self._lane_colours = [QColor(s.colour) for s in self.session.sources]
        self._measure_columns()
        self._invalidate_layout()
        scale = self._scroll_scale

        vbar = self.verticalScrollBar()
        # Rounded *up*, not down. Flooring it means the maximum scrollbar value
        # maps to a top row below the last one worth being at, which leaves the
        # last `last_top % scale` rows of the file unreachable -- you can scroll
        # to within seven rows of the end of an eight-billion-row merge and no
        # further. Rounding up costs at most a partly blank final screen, which
        # `rows()` already handles by returning short.
        #
        # `_tail_row` and not `total - visible_rows()`: the two agree while
        # every row is one line tall and differ by the height of whatever is at
        # the end of the log once they are not.
        last_top = self._tail_row()
        page = self.visible_rows()
        vbar.setRange(0, -(-last_top // scale))
        vbar.setPageStep(max(1, page // scale))
        vbar.setSingleStep(1)

        # Horizontal scrolling moves the message column alone (FR-36a), so the
        # range is message content against message width -- not against the whole
        # viewport, which would let you scroll a column-width past the end.
        content = self._char_w * theme.ASSUMED_COLUMNS
        hbar = self.horizontalScrollBar()
        hbar.setRange(0, max(0, content - self.message_width()))
        hbar.setPageStep(max(1, self.message_width()))
        hbar.setSingleStep(self._char_w)

        self._top_row = min(self._top_row, max(0, total - 1))
        self.viewport().update()
        self.rowsChanged.emit()

    def _measure_columns(self) -> None:
        """
        Fix the width of the line-number and alias columns once per session
        change, not once per frame.

        Both are measured from the *sources*, not from the visible rows: a
        column that resized as you scrolled past a file with a longer name, or
        into six-figure line numbers, would make the message column jitter and
        reflow the whole row on a wheel step.
        """
        sources = self.session.sources
        self._aliases = [s.alias for s in sources]
        if self._show_alias and self._aliases:
            chars = min(ALIAS_CHARS_MAX, max(len(a) for a in self._aliases))
            self._alias_w = chars * self._char_w + PAD
        else:
            self._alias_w = 0

        if self._show_line_no and sources:
            # Sized to the largest line number in the whole session, so the
            # column is as wide as it will ever need to be from the first frame.
            biggest = max((int(s.index.line_no[-1]) if s.index.n else 0)
                          for s in sources)
            self._line_no_w = (len(f"{biggest:,}")) * self._char_w + PAD
        else:
            self._line_no_w = 0

    def resizeEvent(self, event) -> None:  # noqa: N802  (Qt naming)
        super().resizeEvent(event)
        self.refresh()

    # ------------------------------------------------------------------
    # scrolling
    # ------------------------------------------------------------------

    def top_row(self) -> int:
        return int(self.verticalScrollBar().value()) * self._scroll_scale

    def top_line(self) -> int:
        """Display lines of the top entry scrolled off the top (M8a)."""
        return self._top_line

    def _invalidate_layout(self) -> None:
        """Drop the cached walk. Cheap, and forgetting it is a stale paint."""
        self._layout_key = None
        self._bands = []

    def scroll_to_row(self, row: int, *, line: int = 0) -> None:
        """
        Put `row` at the top of the viewport.

        `line` exists for the two callers that mean "part-way into that entry"
        -- the wheel, and the scroll into view of a row whose entry is taller
        than the viewport. Every other path leaves it at zero, because a seek
        means "show me that row" and starting part-way down it answers a
        different question.
        """
        total = self.session.total_rows
        row = max(0, min(int(row), max(0, total - 1)))
        line = max(0, int(line))
        value = row // self._scroll_scale
        if row >= total - self.visible_lines():
            # Inside the last screenful, where the row asked for cannot be put
            # at the top without scrolling past the end of the log. Clamping to
            # the *tail origin* rather than to the scrollbar's maximum is what
            # makes the last row reachable: at the maximum with no line offset
            # the view shows one screenful of **lines** starting at an entry
            # boundary, which under a tall entry near the end stops short of
            # the final row. The test for that is `_tail_origin`'s whole
            # reason for returning a pair.
            floor_row, floor_line = self._tail_origin()
            if (row, line) >= (floor_row, floor_line):
                row, line = floor_row, floor_line
                # Rounded *up*, the way `refresh` rounds the scrollbar's
                # maximum and for the same reason: on a scaled scrollbar,
                # flooring the tail leaves the top a row short of it and the
                # last row of the merge out of reach.
                value = -(-row // self._scroll_scale)
        self._top_line = line
        self.verticalScrollBar().setValue(value)
        self._invalidate_layout()
        self.viewport().update()

    # ------------------------------------------------------------------
    # FR-22: following the tail
    # ------------------------------------------------------------------

    @property
    def tailing(self) -> bool:
        return self._tailing

    def set_tailing(self, on: bool, *, scroll: bool = True) -> None:
        """
        Start or stop auto-scrolling to the tail.

        Turning it on scrolls there at once, because a user who asks to watch
        the end of the log means now and not on the next line written -- a quiet
        log would otherwise leave the request looking ignored.
        """
        on = bool(on)
        if on and scroll:
            self.scroll_to_tail()
        if on == self._tailing:
            return
        self._tailing = on
        self.tailingChanged.emit(on)

    def scroll_to_tail(self) -> None:
        """
        Put the last row on screen, without moving the cursor.

        **The only scroll that is exempt from FR-22's pause**, and the guard is
        here rather than on `scroll_to_row` for a reason: pressing Up at the top
        of the screen, or clicking the minimap, also scrolls programmatically,
        and those are the user asking to look somewhere else. Exempting every
        programmatic scroll would make auto-scroll impossible to pause by any
        means except the scrollbar.
        """
        total = self.session.total_rows
        if not total:
            return
        self._self_scroll += 1
        try:
            # `_tail_origin`, so a log ending in a stack trace shows the end of
            # the trace and not the top of it.
            row, line = self._tail_origin()
            self.scroll_to_row(row, line=line)
        finally:
            self._self_scroll -= 1

    def at_tail(self) -> bool:
        """Whether the last row is already on screen."""
        total = self.session.total_rows
        return not total or self.top_row() + self.visible_rows() >= total

    def _user_scrolled(self, value: int) -> None:
        """
        A scrollbar move that this widget did not make -- FR-22.

        Scrolling **up** pauses auto-scroll; scrolling back down to the bottom
        resumes it. Resuming on arrival rather than only on `End` is what makes
        the pause feel like a pause instead of a mode: dragging the scrollbar to
        the end is the same gesture as pressing `End`, and a reader who does it
        is plainly asking to watch the tail again.

        Ingestion is not affected either way. FR-22 is explicit that pausing
        auto-scroll must not stop lines arriving, which is why this touches
        nothing but a flag -- the follow engine never consults it.
        """
        if self._self_scroll:
            return
        if self._tailing and not self.at_tail():
            self._tailing = False
            self.tailingChanged.emit(False)
        elif not self._tailing and self.at_tail() and not self._selecting:
            self._tailing = True
            self.tailingChanged.emit(True)

    @property
    def _selecting(self) -> bool:
        """
        Whether a selection spanning more than one row is in hand.

        Resuming auto-scroll is suppressed while one is: Shift+End, and
        Shift+Down held to the bottom, both land at the tail, and resuming there
        would let the next append scroll the selection the user is still making
        off the top of the screen. Pausing on the way up is not suppressed --
        that is the whole of FR-22 and it has to work during a selection too.
        """
        return self._anchor_row != self._current_row

    def scroll_to_time(self, wall_us: int) -> None:
        """
        NFR-6. The seek is `time_to_row`, which costs ~27 µs and no block replay,
        so the timeline strip (M5) can drag this continuously.
        """
        self.scroll_to_row(self.session.time_to_row(wall_us))

    def current_row(self) -> int:
        return self._current_row

    def set_current_row(self, row: int, *, extend: bool = False) -> None:
        row = max(0, min(int(row), max(0, self.session.total_rows - 1)))
        if not extend:
            self._anchor_row = row
        if row == self._current_row:
            self.viewport().update()
            return
        self._current_row = row
        top = self.top_row()
        page = self.visible_rows()
        if row < top:
            self.scroll_to_row(row)
        elif row >= top + page:
            # `_origin_showing` and not `row - page + 1`: that arithmetic
            # assumed every entry between the two was one line tall, so a page
            # down across a stack trace landed the cursor below the bottom
            # edge. Walking back from the row puts its *last* line on the last
            # line of the viewport, which is what "scroll it into view" means
            # for something taller than a line.
            top_row, top_line = self._origin_showing(row)
            self.scroll_to_row(top_row, line=top_line)
        self.viewport().update()
        self.currentRowChanged.emit(row)

    def selection(self) -> tuple[int, int]:
        """The selected row range, inclusive, low first."""
        a, b = self._anchor_row, self._current_row
        return (a, b) if a <= b else (b, a)

    def select_all(self) -> None:
        self._anchor_row = 0
        self.set_current_row(max(0, self.session.total_rows - 1), extend=True)

    # ------------------------------------------------------------------
    # the find term (FR-44)
    # ------------------------------------------------------------------

    def set_find(self, query: Query | None, current_row: int = -1) -> None:
        """
        Mark a query's matches in the message text, and emphasise one of them.

        Pushed in by the window alongside `find.Hits`: the hits say which rows
        to visit, this says what to paint. A query that cannot compile marks
        nothing rather than raising -- the find bar is already reporting why.
        """
        pattern = None
        if query is not None and not query.empty and not query.validate():
            body = query.text if query.regex else re.escape(query.text)
            try:
                pattern = re.compile(
                    body, 0 if query.case_sensitive else re.IGNORECASE)
            except re.error:
                pattern = None
        changed = (pattern.pattern if pattern else None) != (
            self._find.pattern if self._find else None)
        self._find = pattern
        self._find_row = int(current_row)
        if changed or current_row >= 0:
            self.viewport().update()

    def set_current_hit(self, row: int) -> None:
        """Which hit is the current one, for the brighter mark. -1 for none."""
        if int(row) != self._find_row:
            self._find_row = int(row)
            self.viewport().update()

    def _with_find(self, st, text: str, row: int):
        """
        `st` with the find's matches laid over its spans.

        Over, not beside: a hit inside a word a rule has already coloured has
        to win, or searching for a string that a built-in rule paints would
        appear to find nothing. So the rule spans are **clipped** around the
        hits rather than merged with them -- `_paint_segments` requires
        disjoint spans in order, and drawing one over another is the
        overdraw this view measured at +10.6 ms a frame.
        """
        found = [(m.start(), m.end()) for m in self._find.finditer(text)
                 if m.end() > m.start()]
        if not found:
            return st
        del found[SPAN_LIMIT:]
        style = Style(bg=theme.FIND_CURRENT if row == self._find_row
                      else theme.FIND_MARK,
                      fg=theme.BACKGROUND, bold=row == self._find_row)
        marks = [Span(a, b, style, rule="find") for a, b in found]

        kept: list[Span] = []
        for sp in st.spans:
            at = sp.start
            for a, b in found:
                if b <= at or a >= sp.end:
                    continue
                if a > at:
                    kept.append(Span(at, a, sp.style, sp.rule))
                at = max(at, b)
            if at < sp.end:
                kept.append(Span(at, sp.end, sp.style, sp.rule))
        spans = tuple(sorted(kept + marks, key=lambda sp: sp.start))
        return RowStyle(line=st.line, spans=spans, rule=st.rule)

    def displayed_columns(self) -> Columns:
        """
        Which columns are on screen, for the `As displayed` preset (FR-46b).

        Asked of the view rather than assembled by the caller, so a copy and an
        export cannot disagree about what "as displayed" means -- and so adding
        a column later is one change here instead of three at the call sites.
        """
        return Columns(timestamp=self._show_timestamp,
                       alias=self._show_alias,
                       line_no=self._show_line_no)

    def copy_as(self, preset: Preset, *, naming: SourceNaming | None = None,
                template: str = "") -> None:
        """
        Copy the selection in one of the M7 presets (FR-46b).

        The columns handed to the formatter are the ones the view is actually
        showing, so `As displayed` pastes what is on screen rather than what
        the default happened to be -- which is the whole point of that preset,
        and the reason `Columns` lives in `rowformat` instead of here.
        """
        lo, hi = self.selection()
        count = hi - lo + 1
        if count > COPY_ROW_LIMIT:
            self.copyRefused.emit(count)
            return
        rows = self.session.rows(lo, count)
        formatter = RowFormatter(
            self.session, preset=preset,
            naming=naming or SourceNaming.BASENAME,
            micros=True, trim_timestamp=self.trims_timestamp(),
            columns=self.displayed_columns(),
            template=template or None,
            time_fmt=self._time)
        text = formatter.format(rows)
        if text:
            QGuiApplication.clipboard().setText(text)
            self.copied.emit(len(rows))

    def copy_selection(self, *, annotated: bool = True) -> None:
        """
        Copy the selected rows, with or without attribution (D9, FR-46a).

        Two modes because they serve different purposes. Annotated carries the
        file and line each row came from, which is the whole reason to merge
        files in the first place -- pasting "line 7 soa.log" into a ticket is
        evidence. Plain gives the lines exactly as they appear in their own
        files, which is what you want when pasting into a parser, a diff, or a
        search box that would choke on the prefix.

        Capped, because "select all" on a billion-row merge would otherwise try
        to decode the whole thing into one clipboard string. The cap is a
        deliberate refusal rather than a silent truncation -- M7's export
        (FR-47) is the right tool for a whole view, and it streams.
        """
        self.copy_as(Preset.ANNOTATED if annotated else Preset.PLAIN)

    def copy_selection_plain(self) -> None:
        """The verbatim lines, no timestamp column and no attribution."""
        self.copy_selection(annotated=False)

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # noqa: N802
        """
        Blit the viewport and repaint only the strip that was exposed.

        Scrolling the viewport rather than invalidating it turns a three-row
        wheel step from a 56-row repaint into a three-row one -- measured 5.9 ms
        against 0.4 ms, which is the difference between a scroll that is smooth
        at 4K and one that is not (SPEC 14.1).

        **`dy` is not used, and that is the M8a change.** Qt hands over the
        delta in scrollbar units, which was the same thing as display lines
        only while every entry was one line tall. The distance actually
        travelled is the difference between where the last paint left the
        origin and where the view is now, in display lines -- and since a
        display line is always `_row_h` tall, that number times the line height
        is the pixel delta, exactly.

        Unknown or further than a screen, and there is nothing worth preserving:
        a full repaint is simpler and no slower.
        """
        self._invalidate_layout()
        moved = None if dx or self._scroll_scale != 1 else self._lines_moved()
        if moved is None or abs(moved) >= self.visible_lines():
            self.viewport().update()
        else:
            self.viewport().scroll(0, -moved * self._row_h)

    def _lines_moved(self) -> int | None:
        """
        Display lines between the last painted origin and the current one,
        positive downward. None when it is too far to be worth measuring.
        """
        was_row, was_line = self._origin
        row, line = self.top_row(), self._top_line
        if row == was_row:
            return line - was_line
        if row > was_row:
            span = self._lines_between(was_row, row)
            return None if span is None else span + line - was_line
        span = self._lines_between(row, was_row)
        return None if span is None else line - was_line - span

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        steps = event.angleDelta().y() / 120.0
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # Ctrl+wheel zooms, as it does in every editor and browser. Worth
            # having even with the menu items, because changing text size is
            # something people do while reading, not from a menu.
            if steps:
                self.zoom(1 if steps > 0 else -1)
            event.accept()
            return
        lines = int(-steps * theme.WHEEL_LINES)
        if lines:
            self.scroll_by_lines(lines)
        event.accept()

    def scroll_by_lines(self, lines: int) -> None:
        """
        Scroll `lines` **display** lines, down for positive.

        The wheel's unit, and the reason `_top_line` exists: before M8a a wheel
        step was three scrollbar units, which was three lines because a row was
        a line. With a forty-line stack trace on screen, three entries can be a
        hundred lines, so the wheel would leap over exactly the content it was
        asked to scroll through. Walking entries and keeping the remainder as a
        line offset makes a notch a notch again.
        """
        total = self.session.total_rows
        if not total or not lines:
            return
        row, off = self.top_row(), self._top_line
        if lines > 0:
            floor = self._tail_origin()
            while lines > 0 and row <= floor[0]:
                room = self._height_in_lines(row) - off
                if lines < room:
                    off += lines
                    break
                lines -= room
                row, off = row + 1, 0
            if (row, off) > floor:
                # Past the last place worth being. Clamping to the tail rather
                # than to the last row keeps the end of a trailing stack trace
                # reachable -- see `_tail_origin`.
                row, off = floor
        else:
            while lines < 0:
                if off > 0:
                    step = min(off, -lines)
                    off -= step
                    lines += step
                    continue
                if row == 0:
                    break
                row -= 1
                off = self._height_in_lines(row)
                # Landed on the *bottom* of the entry above; the loop above
                # then walks up inside it on the next turn.
                step = min(off, -lines)
                off -= step
                lines += step
        self.scroll_to_row(row, line=off)

    def _height_in_lines(self, row: int) -> int:
        """Display lines of one row, by number. One fetch, usually cached."""
        got = self.session.rows(int(row), 1)
        return self._line_count(got[0]) if got else 1

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        mods = event.modifiers()
        extend = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        page = self.visible_rows()
        total = self.session.total_rows

        if ctrl and key == Qt.Key.Key_A:
            self.select_all()
        elif ctrl and key == Qt.Key.Key_C:
            self.copy_selection()
        elif key == Qt.Key.Key_Down:
            self.set_current_row(self._current_row + 1, extend=extend)
        elif key == Qt.Key.Key_Up:
            self.set_current_row(self._current_row - 1, extend=extend)
        elif key == Qt.Key.Key_PageDown:
            self.set_current_row(self._current_row + page, extend=extend)
        elif key == Qt.Key.Key_PageUp:
            self.set_current_row(self._current_row - page, extend=extend)
        elif key == Qt.Key.Key_Home:
            self.set_current_row(0, extend=extend)
        elif key == Qt.Key.Key_End:
            self.set_current_row(total - 1, extend=extend)
            # FR-22 names `End` as the way back to the tail, so it resumes
            # auto-scroll as well as moving the cursor -- but only on a plain
            # press. Shift+End is a selection to the end of the log, and
            # quietly turning following on as a side effect of selecting would
            # then scroll the view out from under the selection being made.
            if not extend:
                self.set_tailing(True)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        extend = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self.set_current_row(self.row_at_point(event.position().y()), extend=extend)
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.set_current_row(self.row_at_point(event.position().y()), extend=True)
        event.accept()

    # ------------------------------------------------------------------
    # painting
    # ------------------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self.viewport())

        # Set before anything is drawn, because **a `QPainter` on a widget does
        # not start with that widget's font**: it starts with the application
        # default, which on Windows is a 9pt proportional UI face. Until this
        # line existed every message was drawn proportionally while every width
        # in this method was computed from the monospace metrics -- and a zoom
        # grew `_row_h` and `_char_w` without changing a single glyph, which is
        # how it was noticed.
        base_face = self._faces[(False, False)]
        painter.setFont(base_face)
        painter.fillRect(event.rect(), self._bg)

        total = self.session.total_rows
        if total == 0:
            self._paint_placeholder(painter)
            return

        # Only the damaged band, not the whole viewport. With `scrollContentsBy`
        # blitting, a wheel step damages three rows and this paints three rows.
        #
        # Picked out of the layout rather than divided out of the damage rect:
        # `y // _row_h` was the row only while every row was one line tall. The
        # layout is walked once a frame and is also what `visible_rows` and
        # `row_at_point` read, so this costs nothing it was not already paying.
        damage = event.rect()
        top = self.top_row()
        bands = [b for b in self._layout()
                 if b.bottom > damage.top() and b.y <= damage.bottom()]
        rows = [b.row for b in bands]
        self._origin = (top, self._top_line)
        self._paint_count += 1
        self._last_painted = sum(len(b.lines) for b in bands)

        text_right = self.viewport().width() - self._right_area()
        xoff = -int(self.horizontalScrollBar().value())
        baseline_adjust = self._metrics.ascent() + theme.ROW_PADDING // 2
        sel_lo, sel_hi = self.selection()
        lanes = self._lane_colours

        # FR-36a: only the message scrolls horizontally. The marks gutter, the
        # timestamp and the source lanes stay frozen, so the time of a row is
        # still readable when you have scrolled out to column 300 of a JSON
        # record -- which D17 makes an everyday case rather than a corner one.
        msg_left = self.message_left
        msg_width = self.message_width()

        # The visible character window. Legitimate only because the font is
        # fixed-pitch, and it is what makes painting independent of line length:
        # a 4000-character stack trace measured 61 ms a frame drawn whole against
        # 5.6 ms sliced, so this is the difference between meeting NFR-5 and
        # missing it by 4x on data that is entirely ordinary in a log.
        skip = max(0, -xoff // self._char_w)
        span = msg_width // self._char_w + 2
        msg_x = msg_left + xoff + skip * self._char_w

        # Painted in passes, one per clip region, rather than row by row. The
        # timestamp and the message need different clips -- that is what freezing
        # the timestamp means -- and setting a clip per row measured +1.26 ms a
        # frame against setting it per pass. The extra loops cost nothing next to
        # `drawText`; the clip changes did.
        height = self.viewport().height()
        row_h = self._row_h

        # Styled once per *display line*, before the passes. Pass 1 needs the
        # background and pass 4 the foreground, and the scan is memoised per
        # text anyway, but doing it here keeps the two passes in step by
        # construction: a line cannot end up with one rule's background under
        # another rule's text.
        #
        # Per line and not per entry, which is both cheaper and more useful: the
        # count is bounded by the lines on screen either way, and a rule or a
        # search term that matches `at com.example.Thing` now colours the line
        # it matched instead of the whole trace or nothing at all.
        styles = [[self.highlights.style_of(t) for t in b.lines] for b in bands]
        if self._find is not None:
            # After the rules, never instead of them: a hit has to be visible
            # on a row a rule has already coloured (see `_with_find`).
            styles = [[self._with_find(st, t, b.row.row)
                       for st, t in zip(row_styles, b.lines, strict=True)]
                      for row_styles, b in zip(styles, bands, strict=True)]

        # Pass 1 -- row backgrounds and the severity mark, which is a solid bar
        # in the left gutter so severity is findable by eye without reading the
        # level word (FR-11).
        # The whole of an entry's block, not its first line: a stack trace is
        # one tinted band with one tall severity bar beside it, which is what
        # makes it findable by eye from across the window. The rule background
        # is taken from the *first* line's style for the same reason -- the
        # entry is one thing, and a band striped by which of its lines happened
        # to match would read as several.
        painter.setClipRect(QRect(0, 0, text_right, height))
        for band, row_styles in zip(bands, styles, strict=True):
            r, y, block = band.row, band.y, band.height
            if sel_lo <= r.row <= sel_hi:
                painter.fillRect(QRect(0, y, text_right, block), self._sel)
            else:
                # A rule's own background wins over the severity tint: the user
                # wrote the rule to make these rows stand out, and the tint is
                # a default they are overriding.
                rule_bg = row_styles[0].line.bg
                tint = (self._colour(rule_bg) if rule_bg
                        else self._sev_bg.get(r.severity))
                if tint is not None:
                    painter.fillRect(QRect(0, y, text_right, block), tint)
            if r.severity:
                painter.fillRect(
                    QRect(0, y, MARK_GUTTER - 2, block),
                    self._sev.get(r.severity, self._dim),
                )

        # Pass 2 -- the line-number gutter: each entry's number within its own
        # file, not its position in the merged view (FR-29a). Right-aligned, so
        # the digits of a six-figure number line up with a three-figure one and
        # the column reads as numbers rather than as text.
        #
        # A multi-line entry numbers **every** line, counting up from its own:
        # its continuation lines are contiguous in the file by construction, so
        # `line_no + k` is where that line of the trace actually is, which is
        # the number you quote in a ticket. Drawn dimmer than the first, so the
        # entry still reads as one record with a body.
        if self._line_no_w:
            painter.setClipRect(QRect(0, 0, msg_left, height))
            right_edge = self._left_gutter - PAD
            for band in bands:
                r = band.row
                for k in range(len(band.lines)):
                    painter.setPen(self._dim if k == 0 else self._grid)
                    digits = f"{r.line_no + k:,}"
                    painter.drawText(
                        right_edge - len(digits) * self._char_w,
                        band.y + k * row_h + baseline_adjust, digits)

        # Pass 3 -- timestamps, frozen against horizontal scroll. Dimmed when the
        # timestamp was inferred rather than read from the file (SPEC 4.5),
        # because that is a real difference in confidence.
        if self._show_timestamp:
            painter.setClipRect(QRect(0, 0, msg_left, height))
            stamp_x = self._left_gutter
            normal, inferred = self._stamp, self._stamp_inferred
            # Delta mode (FR-35) reads the row above the band being painted,
            # which for the top of a damaged band is a row this paint did not
            # fetch. One `row_to_time` for the whole band, served by the merge's
            # block cache, rather than a row of rows nobody is going to draw.
            previous = None
            start_row = rows[0].row if rows else top
            if self._time.needs_previous and start_row > 0:
                previous = self.session.row_to_time(start_row - 1)
            # On the entry's first line only. The continuation lines of a stack
            # trace have no time of their own -- they were written in the same
            # breath as the line above them -- and a column of repeated
            # timestamps would say they did.
            for band in bands:
                r = band.row
                painter.setPen(inferred if r.inferred else normal)
                painter.drawText(
                    stamp_x, band.y + baseline_adjust,
                    self._time.render(r.ts, previous),
                )
                previous = r.ts

        # Pass 4 -- messages, the only thing that scrolls horizontally (FR-36a),
        # styled by the highlight rules (FR-30).
        # Every line of every entry, each at its own baseline, sliced to the
        # visible character window exactly as a single-line row was -- which is
        # what keeps a trace of 4000-character lines off the frame budget
        # (SPEC 9.3). An entry of one line, which is nearly all of them, runs
        # the same code it ran before M8a with a loop of one around it.
        painter.setClipRect(QRect(msg_left, 0, msg_width, height))
        for band, row_styles in zip(bands, styles, strict=True):
            r = band.row
            for k, (st, text) in enumerate(zip(row_styles, band.lines,
                                               strict=True)):
                y = band.y + k * row_h
                if y + row_h <= damage.top() or y > damage.bottom():
                    # A tall entry can reach well past a three-line damage
                    # band, and the rest of its lines are already on the screen
                    # -- the clip would discard them, but only after the glyphs
                    # had been rasterised.
                    continue
                baseline = y + baseline_adjust

                # A `line` rule's colour beats the severity colour, for the
                # same reason its background does. With no rule, severity still
                # decides, so a file with highlighting switched off looks as it
                # did at M3.
                pen = (self._colour(st.line.fg) if st.line.fg
                       else self._sev_text.get(r.severity, self._fg))
                face = self._face(st.line.bold, st.line.italic)

                if not st.spans:
                    painter.setPen(pen)
                    if face is not base_face:
                        painter.setFont(face)
                    painter.drawText(msg_x, baseline, text[skip:skip + span])
                    if face is not base_face:
                        painter.setFont(base_face)
                else:
                    self._paint_segments(painter, st, text, pen, face,
                                         base_face, baseline, msg_x, skip,
                                         span, row_h, y)

        # Pass 5 -- the frozen right-hand columns: the alias (FR-29) and the
        # source lanes (FR-28, SPEC 9.2). Both answer the same question -- which
        # file is this row from -- which is why they sit together, and why they
        # do not scroll with the message.
        painter.setClipping(False)
        x = text_right

        if self._alias_w:
            painter.setPen(self._dim)
            for band in bands:
                r = band.row
                alias = self._aliases[r.source] if r.source < len(self._aliases) else ""
                if len(alias) > ALIAS_CHARS_MAX:
                    # Elided from the left: the distinguishing part of a name
                    # is nearly always at the end (`service-2`, `app.3.log`).
                    alias = "\u2026" + alias[-(ALIAS_CHARS_MAX - 1):]
                painter.drawText(x, band.y + baseline_adjust, alias)
            x += self._alias_w

        # The lane runs the height of the entry, so the trace and the line that
        # threw it are visibly from the same file -- the question the lane
        # exists to answer, asked of a row that is now forty lines tall.
        lane_x = x + PAD
        pitch = self.lane_pitch
        for band in bands:
            r, y, block = band.row, band.y, band.height
            for s_i, colour in enumerate(lanes):
                lx = lane_x + s_i * (pitch + LANE_GAP)
                if s_i == r.source:
                    painter.fillRect(QRect(lx, y, pitch, block), colour)
                else:
                    painter.fillRect(
                        QRect(lx, y + block // 2, pitch, 1), self._grid
                    )

        painter.end()

    def _paint_segments(self, painter: QPainter, st, text: str, pen, face,
                        base_face, baseline: int, msg_x: int, skip: int,
                        span: int, row_h: int, row_y: int) -> None:
        """
        Draw a row with styled spans, each character exactly once.

        The obvious implementation draws the whole line and then overdraws each
        span on top. It measured **+10.6 ms a frame** on a file averaging six
        exception names a line -- taking a full repaint from 18.6 ms to 29.2 ms
        -- because every span re-rasterises glyphs that were already drawn, and
        M3 established that Qt's raster text cost is per *glyph*, not per call
        (SPEC 9.3). Overdrawing a six-span row therefore pays for that row
        twice.

        So the row is cut into runs instead: the gaps keep the line style, the
        spans get theirs, and the total glyph count is the line length no
        matter how many spans there are. More `drawText` calls, fewer glyphs,
        and M3's measurement says only the glyphs matter.

        Positions are arithmetic from the fixed-pitch advance -- the same
        property that lets the message be sliced to the visible window -- so
        spans outside that window cost nothing beyond being skipped.
        """
        window_end = min(skip + span, len(text))
        if window_end <= skip:
            return

        # Backgrounds first, in one pass: a fill between two `drawText` calls
        # would paint over the text already drawn to its left.
        drawn = 0
        runs: list[tuple[int, int, object]] = []
        at = skip
        for sp in st.spans:
            if drawn >= SPAN_LIMIT:
                break
            start = max(sp.start, skip)
            end = min(sp.end, window_end)
            if end <= start:
                continue
            drawn += 1
            if start > at:
                runs.append((at, start, None))
            runs.append((start, end, sp.style))
            at = end
        if at < window_end:
            runs.append((at, window_end, None))

        # Backgrounds first, and only when one is actually asked for. Walking
        # the runs to fill nothing measured as real time on a row with six
        # spans, and most rules set a colour without a background.
        if any(style is not None and style.bg for _, _, style in runs):
            for start, end, style in runs:
                if style is not None and style.bg:
                    painter.fillRect(
                        QRect(msg_x + (start - skip) * self._char_w, row_y,
                              (end - start) * self._char_w, row_h),
                        self._colour(style.bg),
                    )

        # Pen and font are set only when the run actually changes them. A
        # six-span row is thirteen runs, and most of them want exactly what the
        # run before wanted.
        painter.setPen(pen)
        current_pen, current_face = pen, base_face
        if face is not base_face:
            painter.setFont(face)
            current_face = face

        for start, end, style in runs:
            if style is None:
                run_pen, run_face = pen, face
            else:
                run_pen = self._colour(style.fg) if style.fg else pen
                run_face = self._face(style.bold or st.line.bold,
                                      style.italic or st.line.italic)
            if run_pen is not current_pen:
                painter.setPen(run_pen)
                current_pen = run_pen
            if run_face is not current_face:
                painter.setFont(run_face)
                current_face = run_face
            painter.drawText(msg_x + (start - skip) * self._char_w, baseline,
                             text[start:end])

        if current_face is not base_face:
            painter.setFont(base_face)

    @staticmethod
    def _row_lines(row, *, trim: bool = True) -> list[str]:
        """
        What a row shows in the message column, one string per display line.

        `session.rowshape` and not a method of its own, because the minimap
        measures the same lines this paints and the two must not be able to
        disagree -- see that module.
        """
        return display_lines(row, trim=trim)

    def _paint_placeholder(self, painter: QPainter) -> None:
        painter.setPen(self._dim)
        rect = self.viewport().rect()
        painter.drawText(
            rect, Qt.AlignmentFlag.AlignCenter,
            "Drop log files here\n\nor use File → Open",
        )
        painter.end()

    # ------------------------------------------------------------------

    def row_at_point(self, y: int) -> int:
        """
        The row under a click. A walk of the layout rather than a division,
        because a division assumes every row is the same height.

        Clicking anywhere in a stack trace selects the entry it belongs to,
        which is the honest answer: the entry is the unit that gets copied,
        bookmarked and cited (D9).
        """
        band = self._band_at(int(y))
        if band is None:
            return self.top_row()
        return band.row.row

    def visible_span(self) -> tuple[int, int]:
        return self.top_row(), self.top_row() + self.visible_rows()

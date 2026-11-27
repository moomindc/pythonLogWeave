"""
The two overview strips, as data -- SPEC 8.2, 8.3, 8.4, FR-32, FR-33, D4.

Qt-free, and that is not a formality here. Everything a strip *is* -- which
pixel covers which rows, how many entries of each severity fall in it, what
colour that comes out -- is decided in this module and tested headlessly on an
exact pixel buffer. The widget in `ui.strips` wraps the buffer in a `QImage`
and blits it, and that is all it does.

## Two strips, one structure

The timeline's vertical axis is wall-clock time; the minimap's is merged row
index. They differ *only* in how a pixel is turned into a time range:

* **Timeline** (SPEC 8.2): pixel `p` covers an equal share of the merged time
  span. The edges are `linspace(first, last, H + 1)` -- arithmetic.
* **Minimap** (SPEC 8.3): pixel `p` covers rows `[pN/H, (p+1)N/H)`, and those
  row boundaries are converted to times by `MergeIndex.row_times`, which reads
  the checkpoint table.

After that the two are identical: the time edges go to every source's
histogram, each returns its counts per range, and they are summed. So the
second strip costs one extra array of `H + 1` times and no second data
structure, which is what keeps risk R3 contained.

## Why the sources are summed per repaint rather than merged once

The obvious alternative is one merged histogram over the whole session, built
when the session changes. It would make a repaint a single range-sum instead of
`k` of them -- and it would need a merged bucket grid, which at eight sources
spanning different periods is up to 64k buckets of its own, rebuilt on every
skew nudge and every source toggle.

Summing `k` range-sums instead costs `k x 74 us` for 800 pixels, which at the
sixteen-source end of FR-9 is still ~1.2 ms against a 16 ms frame -- and the
answer is memoised anyway (see `_Memo`), because what actually moves between
repaints is the viewport box, not the histogram underneath it. The strip
re-aggregates when the session, the geometry or the row range changes, and on
a scroll it does not re-aggregate at all.

## Skew

A source's skew (D2) shifts its entries in merged time without touching its
index. The strips honour it by shifting the *query* rather than the data: the
edges handed to a source's histogram have its skew subtracted, so a source
corrected by an hour contributes to the pixel an hour away. Snapped to that
source's own bucket, like every other query -- a skew finer than a bucket moves
nothing, which is the correct answer for a strip whose pixels are minutes wide.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..index.histogram import CLASSES, Histogram
from ..index.severity import Severity
from . import palette
from .rowshape import display_lines, shape_of

MIN_MARK_PX = 2
"""
Narrowest a severity class may be drawn when it is present at all.

Without this the strips would be honest and useless. One ERROR among ten
thousand INFO lines in the same pixel is 0.01% of that pixel's width, which
rounds to nothing -- and finding that one error is the single thing a user is
scanning an overview for (FR-11). So a class that has *any* entries in a pixel
is guaranteed two pixels of width, taken from the classes below it.

It is a deliberate distortion of the proportions, and it only ever runs upward:
the width a class gets is never *reduced* below its share.
"""

BAR_MIN_PX = 1
"""
Narrowest bar drawn for a pixel that has any entries at all.

Idle time has to read as blank (SPEC 8.2), so a pixel with no entries draws
nothing -- but a pixel with a handful against a neighbour with a million would
otherwise also draw nothing, and the strip would show a gap where there is
data. One pixel is the difference between "nothing happened" and "not much".
"""


@dataclass(frozen=True)
class Strip:
    """
    One strip's aggregation, `height` pixels tall.

    `counts[p]` is the entries per severity class in pixel `p`, summed over
    every enabled source. `times[p]` is the lower edge of pixel `p`'s time
    range, and `rows[p]` the lower edge of its row range -- the minimap fills
    both, the timeline only `times`, since a time is all it seeks on.
    """

    height: int
    counts: np.ndarray
    """`(height, 8)` int64."""

    times: np.ndarray
    """`(height + 1,)` int64 wall_us edges."""

    rows: np.ndarray | None = None
    """`(height + 1,)` int64 merged-row edges. None for the timeline."""

    @property
    def totals(self) -> np.ndarray:
        """Entries per pixel, all classes."""
        return self.counts.sum(axis=1)

    @property
    def peak(self) -> int:
        """The busiest pixel's entry count -- what density is scaled against."""
        return int(self.totals.max()) if self.counts.size else 0

    def top_severity(self) -> np.ndarray:
        """
        The highest severity class present in each pixel, or -1 for an empty one.

        What a one-pixel-wide rendering would have to fall back to, and what the
        tooltip reports.
        """
        if not self.counts.size:
            return np.zeros(0, dtype=np.int64)
        present = self.counts > 0
        idx = CLASSES - 1 - np.argmax(present[:, ::-1], axis=1)
        return np.where(present.any(axis=1), idx, -1).astype(np.int64)


TEXTMAP_CHUNK = 64
"""Entries per `session.rows` call while a text map is walked. See `_gather`."""


@dataclass(frozen=True)
class TextMap:
    """
    The minimap as a map of the text -- SPEC 8.3 as built at M8a, FR-32.

    A window of **display lines** around the viewport, at a fixed zoom of
    `px_per_line` pixel rows each, with the characters thrown away and the
    geometry kept. What the strip draws from, and what it scrolls.

    ## Why this replaced the row-proportional strip

    The old minimap compressed the whole merge into the strip's height. On
    anything but a small log that means a pixel row covers more entries than a
    screenful shows, and what survives the compression is one number: the
    severity mix. It was a heat strip -- useful for "is there an error in this
    file", useless for "what is the shape of this log", and there was nothing
    to scroll because it was all already on screen.

    At a fixed zoom the strip shows a few hundred lines around where you are
    reading, so a stack trace is a block of indented lines, a JSON dump is a
    wall, and a quiet stretch of short lines is visibly quiet -- the thing
    Sublime's minimap is for, and the thing D4 asked for by naming it.

    ## What it is not

    Not an overview of the whole stream. That is now the timeline's job alone
    (SPEC 8.2), which is one reason the timeline took on severity colour at the
    same time: between them the two strips still answer "where is the trouble
    in this log" and "what am I looking at", and each now does one of them
    properly instead of both doing the first.

    `times` and `height` are named to match `Strip`, so everything the widgets
    share -- the user-rule gutter, the find's current-hit line, the identity
    memo check -- works on either without knowing which it has.
    """

    height: int
    """Pixel rows, which is the strip's height: `lines * px_per_line`, capped."""

    px_per_line: int
    rows: np.ndarray
    """`(lines,)` int64: the merged row each display line belongs to."""

    indent: np.ndarray
    """`(lines,)` int64 characters of leading whitespace."""

    length: np.ndarray
    """`(lines,)` int64 characters in the line, indent included."""

    severity: np.ndarray
    """`(lines,)` int64: the owning entry's class, repeated down its lines."""

    cont: np.ndarray
    """`(lines,)` bool: a continuation line rather than an entry's first."""

    times: np.ndarray
    """
    `(height + 1,)` int64 wall_us, one edge per pixel row.

    Per *pixel* row and not per line, because this is the array the mark gutter
    and the find line are drawn against (`MarkLayer.pixels`) and they work in
    pixels. Non-decreasing, with a run of equal values down the lines of one
    entry -- they were all written at the same instant, and saying otherwise
    would put a rule's mark on the wrong line of a trace.
    """

    @property
    def lines(self) -> int:
        return int(self.rows.size)

    @property
    def top_row(self) -> int:
        return int(self.rows[0]) if self.rows.size else 0

    @property
    def bottom_row(self) -> int:
        return int(self.rows[-1]) if self.rows.size else 0

    def pixel_of_row(self, row: int, *, after: bool = False) -> int:
        """
        Where a merged row starts on the strip, in pixel rows.

        `after` asks for the pixel *past* the row's last line instead, which is
        what the bottom edge of the viewport box wants: a box drawn to the
        start of the row below would be a line short on every entry.

        A row above the window clamps to 0 and one below it to the height, so
        the box is still drawn -- partly, and in the right direction -- while a
        tall entry has pushed the view past the window's end.
        """
        if not self.rows.size:
            return 0
        row = int(row)
        if row < self.top_row:
            return 0
        if row > self.bottom_row:
            return self.height
        side = "right" if after else "left"
        at = int(np.searchsorted(self.rows, row, side=side))
        return max(0, min(self.height, at * self.px_per_line))

    def row_at_pixel(self, pixel: int) -> int:
        """The merged row a click at `pixel` means."""
        if not self.rows.size:
            return 0
        line = max(0, min(int(pixel) // self.px_per_line, self.lines - 1))
        return int(self.rows[line])

    def line_at_pixel(self, pixel: int) -> int:
        return max(0, min(int(pixel) // self.px_per_line, self.lines - 1))


def _empty_textmap(height: int, px: int) -> TextMap:
    empty = np.zeros(0, dtype=np.int64)
    return TextMap(height=height, px_per_line=px, rows=empty,
                   indent=empty.copy(), length=empty.copy(),
                   severity=empty.copy(),
                   cont=np.zeros(0, dtype=bool),
                   times=np.zeros(height + 1, dtype=np.int64))


def _textmap(height: int, px: int, rows, indent, length, sev, cont,
             times) -> TextMap:
    """
    Assemble the walked lists into arrays, and spread the times over pixels.

    `height` is trimmed to what the lines actually fill, so a window at the end
    of a short log leaves the bottom of the strip as background rather than
    repeating its last line down it.
    """
    if not rows:
        return _empty_textmap(height, px)
    filled = min(height, len(rows) * px)
    edges = np.repeat(np.asarray(times, dtype=np.int64), px)[:filled]
    # One more edge than pixel rows, as `Strip.times` has: the last range needs
    # an upper bound, and a mark landing exactly on the final line must fall
    # inside it rather than one past the end.
    edges = np.concatenate([edges, edges[-1:] + 1]) if edges.size else edges
    return TextMap(
        height=filled, px_per_line=px,
        rows=np.asarray(rows, dtype=np.int64),
        indent=np.asarray(indent, dtype=np.int64),
        length=np.asarray(length, dtype=np.int64),
        severity=np.asarray(sev, dtype=np.int64),
        cont=np.asarray(cont, dtype=bool),
        times=np.maximum.accumulate(edges),
    )


class Overview:
    """
    Both strips over a session's sources.

    Constructed cheaply and often -- the session hands out a fresh one whenever
    the merge is rebuilt -- so it holds no derived state beyond the memo of the
    last aggregation at each height.
    """

    def __init__(self, session) -> None:
        self.session = session
        self._memo: dict[tuple, Strip] = {}

    # ------------------------------------------------------------------
    # the active set
    # ------------------------------------------------------------------

    def _contributors(self) -> list[tuple[Histogram, int]]:
        """
        `(histogram, skew_us)` for every enabled source that has one.

        A source with no recognisable timestamp format indexes fine and has no
        histogram (FR-19), and one that is switched off (FR-9) must not appear
        in an overview of what is being shown. Both simply do not contribute.

        `SessionSource.hist` and not `index.hist`, so that a filter in force
        (FR-45) is reflected here: under one, the strips have to describe the
        rows the view actually contains.
        """
        out = []
        for s in self.session.sources:
            if not s.meta.enabled:
                continue
            hist = s.hist
            if hist is not None and hist.nbuckets:
                out.append((hist, int(s.meta.skew_us)))
        return out

    @property
    def available(self) -> bool:
        """Whether there is anything to draw. The widgets hide themselves if not."""
        return bool(self._contributors())

    def _generation(self) -> tuple:
        """
        A cheap key for "the data behind the strips has not changed".

        Entry counts, skews and enabled flags, which between them cover every
        way the aggregation can move: a file opened or closed, a source toggled,
        a clock corrected, a follow append. Deliberately not a hash of the
        histograms -- that would cost more than the aggregation it is saving.
        """
        return (
            self.session.total_rows,
            tuple((id(s.hist), int(s.meta.skew_us), bool(s.meta.enabled))
                  for s in self.session.sources),
        )

    def invalidate(self) -> None:
        self._memo.clear()

    # ------------------------------------------------------------------
    # aggregation
    # ------------------------------------------------------------------

    def _aggregate(self, edges: np.ndarray) -> np.ndarray:
        """
        Counts per severity for each range in `edges`, summed over the sources.

        `edges` is in *merged* time. Each source is asked in its own time base,
        which is merged time less its skew (D2).

        The final edge is pushed one bucket past where the caller put it, and
        that is a fix rather than a flourish. A range is a half-open run of
        buckets `[lo, hi)`, so an edge landing *inside* the bucket that holds
        the last entry excludes that bucket -- and the last edge always does,
        because it is placed at the last entry's own timestamp. The first
        version of this reported 6,996 of 7,000 rows and looked right, which is
        exactly the kind of near-miss a strip cannot show you. One bucket is
        added per source, in its own bucket width, which is within the
        snapping error the whole structure already accepts.
        """
        out = np.zeros((max(0, edges.size - 1), CLASSES), dtype=np.int64)
        if out.shape[0] == 0:
            return out
        for hist, skew in self._contributors():
            e = np.asarray(edges, dtype=np.int64) - skew
            e = e.copy()
            e[-1] += hist.bucket_us
            out += hist.range_counts(e)
        return out

    def timeline(self, height: int) -> Strip:
        """
        The time-proportional strip (SPEC 8.2, FR-33).

        Idle gaps come out blank because they are blank: a pixel whose time
        range holds no entries has a zero row, and nothing is drawn for it.
        That is the property the whole strip exists for, and it is why the axis
        is time and not rows -- a row axis cannot show an absence, because there
        are no rows in it to be absent.
        """
        height = max(1, int(height))
        key = ("t", height, self._generation())
        got = self._memo.get(key)
        if got is not None:
            return got

        lo, hi = self.session.time_span()
        if hi <= lo:
            # A span of one instant -- a single entry, or a file whose every
            # entry shares a timestamp. `linspace` would give an array of
            # identical edges and every bucket would read as empty, so the span
            # is widened by a second to put everything in the first pixel.
            hi = lo + 1_000_000
        edges = np.linspace(lo, hi, height + 1).astype(np.int64)
        strip = Strip(height=height, counts=self._aggregate(edges), times=edges)
        self._memo[key] = strip
        return strip

    def minimap(self, height: int) -> Strip:
        """
        The row-proportional strip -- SPEC 8.3's **Fit** zoom (FR-32).

        The whole merged stream compressed into the strip's height: pixel `p`
        covers an equal share of the *rows*, so the strip is a scrollbar you
        can read and scrolling is linear in it, which is exactly what the
        timeline is not.

        No longer the default. At M8a the minimap became a text map at a fixed
        zoom (`textmap`), because compressing a million rows into eight hundred
        pixels gives a severity heat strip rather than a map: a pixel covers
        more rows than a screenful, so there is no shape in it to read and
        nothing to scroll. This is kept, and kept reachable from the zoom menu,
        for the case the compression is the point -- a merge small enough to
        fit, or a reader who wants the whole stream at a glance.
        """
        height = max(1, int(height))
        key = ("m", height, self._generation())
        got = self._memo.get(key)
        if got is not None:
            return got

        total = self.session.total_rows
        merge = self.session.merge
        if not total or merge is None:
            edges = np.zeros(height + 1, dtype=np.int64)
            strip = Strip(height=height,
                          counts=np.zeros((height, CLASSES), dtype=np.int64),
                          times=edges, rows=edges.copy())
            self._memo[key] = strip
            return strip

        rows = np.linspace(0, total, height + 1).astype(np.int64)
        times = merge.row_times(rows)
        # `row_times` is monotonic in principle but interpolated in practice,
        # and a flat stretch -- thousands of rows sharing a timestamp -- gives
        # two identical edges and a pixel with an empty range. Forced upward so
        # each pixel's range is at least one microsecond wide, which keeps the
        # strip's rows in step with the row ranges they are labelled with.
        times = np.maximum.accumulate(times)
        strip = Strip(height=height, counts=self._aggregate(times),
                      times=times, rows=rows)
        self._memo[key] = strip
        return strip

    def textmap(self, height: int, *, top_row: int, page_rows: int,
                px_per_line: int) -> TextMap:
        """
        The minimap as a map of the text -- SPEC 8.3 as built at M8a, FR-32.

        A window of display lines around the viewport at a fixed zoom, rather
        than the whole stream squeezed into the strip. See `TextMap` for what
        is in it and why, and `minimap` for what this replaced.

        ## Where the window sits

        Centred on the viewport and clamped at both ends of the merge: the
        spare capacity above and below is split evenly, so the viewport box
        sits in the middle of the strip while there is log on both sides of it
        and slides to the top or the bottom when there is not. That is the
        behaviour of every editor minimap, and the reason is that a window
        which moved only when the box reached an edge would make the strip look
        frozen for most of a scroll and then jump.

        The walk measures entries either side of the viewport, which costs one
        `session.rows` call per 64 of them and a split of each -- a few hundred
        entries at the zooms the UI offers, served out of the session's text
        cache on every frame after the first. Memoised like the aggregations,
        so a repaint that moved nothing is a blit.
        """
        height = max(1, int(height))
        px = max(1, int(px_per_line))
        top_row = max(0, int(top_row))
        page_rows = max(1, int(page_rows))
        key = ("x", height, px, top_row, page_rows, self._generation())
        got = self._memo.get(key)
        if got is not None:
            return got

        capacity = max(1, height // px)
        total = self.session.total_rows
        if not total:
            got = _empty_textmap(height, px)
            self._memo[key] = got
            return got

        page_lines = self._lines_in(top_row, min(page_rows, capacity), capacity)
        above = max(0, (capacity - page_lines) // 2)
        start, skip = self._back_from(top_row, above)
        got = self._gather(start, skip, capacity, height, px)
        self._memo[key] = got
        return got

    def _lines_in(self, start: int, rows: int, cap: int) -> int:
        """Display lines of `rows` entries from `start`, counted up to `cap`."""
        lines = 0
        for row in self.session.rows(start, rows):
            lines += len(display_lines(row))
            if lines >= cap:
                break
        return lines

    def _back_from(self, top_row: int, lines: int) -> tuple[int, int]:
        """
        The entry `lines` display lines above `top_row`, and how many of *its*
        own lines to drop.

        The pair is what keeps the viewport box where it was put: landing on an
        entry boundary instead would move the box by up to the height of
        whatever entry the walk ended inside, which on a stack trace is most of
        the strip.
        """
        if lines <= 0:
            return (top_row, 0)
        row = top_row
        have = 0
        while row > 0:
            start = max(0, row - TEXTMAP_CHUNK)
            got = self.session.rows(start, row - start)
            if not got:
                break
            for r in reversed(got):
                have += len(display_lines(r))
                if have >= lines:
                    return (r.row, have - lines)
            row = start
        # Ran out of log above the viewport, so the window starts at the start
        # of the merge and the box sits wherever in the strip it really is.
        return (0, 0)

    def _gather(self, start: int, skip: int, capacity: int, height: int,
                px: int) -> TextMap:
        """Measure forward from `(start, skip)` until the strip is full."""
        rows: list[int] = []
        indent: list[int] = []
        length: list[int] = []
        sev: list[int] = []
        cont: list[bool] = []
        times: list[int] = []

        at = start
        total = self.session.total_rows
        while len(rows) < capacity and at < total:
            got = self.session.rows(at, TEXTMAP_CHUNK)
            if not got:
                break
            for r in got:
                lines = display_lines(r)
                shape = shape_of(lines)
                first = skip if r.row == start else 0
                skip = 0
                for i in range(first, shape.lines):
                    rows.append(r.row)
                    indent.append(int(shape.indent[i]))
                    length.append(int(shape.length[i]))
                    sev.append(r.severity)
                    cont.append(i > 0)
                    times.append(r.ts)
                    if len(rows) >= capacity:
                        break
                if len(rows) >= capacity:
                    break
            at = got[-1].row + 1
        return _textmap(height, px, rows, indent, length, sev, cont, times)

    # ------------------------------------------------------------------
    # seeking (FR-32, FR-33)
    # ------------------------------------------------------------------

    def time_at_pixel(self, pixel: int, height: int) -> int:
        """Wall time a click at `pixel` on a timeline `height` tall means."""
        strip = self.timeline(height)
        p = max(0, min(int(pixel), height - 1))
        return int(strip.times[p])

    def row_at_pixel(self, pixel: int, height: int) -> int:
        """Merged row a click at `pixel` on a minimap `height` tall means."""
        total = self.session.total_rows
        if not total:
            return 0
        p = max(0, min(int(pixel), height - 1))
        return min(total - 1, int(self.minimap(height).rows[p]))

    def pixel_of_row(self, row: int, height: int) -> int:
        """Where a merged row sits on a minimap -- the viewport box (FR-32)."""
        total = self.session.total_rows
        if total <= 0:
            return 0
        return max(0, min(height - 1, int(row) * height // total))

    def pixel_of_time(self, wall_us: int, height: int) -> int:
        """Where a wall time sits on the timeline."""
        lo, hi = self.session.time_span()
        if hi <= lo:
            return 0
        frac = (int(wall_us) - lo) / (hi - lo)
        return max(0, min(height - 1, int(frac * height)))


# ---------------------------------------------------------------------------
# rendering (SPEC 8.2, 8.4)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class StripTheme:
    """
    The colours a strip is drawn in, as plain RGB.

    Here rather than in `ui.theme` because the renderer below is Qt-free and
    tested on its pixels: a test asserts that an ERROR bucket is drawn in the
    palette's error colour, which it can only do if the palette is reachable
    without a widget toolkit.
    """

    background: tuple[int, int, int] = (0x16, 0x18, 0x1d)
    severity: tuple[tuple[int, int, int], ...] = field(
        default_factory=lambda: _strip_severity())

    density: tuple[int, int, int] = (0x8a, 0x94, 0xa3)
    """
    What ordinary traffic is drawn as **on the timeline**.

    A neutral grey, deliberately not a member of the severity ramp, and
    deliberately brighter than `ORDINARY`: on this strip the quiet classes are
    the measurement rather than the background to it, because the length of the
    grey is how much was logged in that slice of time. See `_density_lut`.

    It was this strip's only colour until M8a, when the minimap stopped being a
    severity ramp and the case for keeping severity off the timeline expired --
    `render_density_rgba` has that argument in full.
    """

    text: tuple[int, int, int] = (0x55, 0x5d, 0x6b)
    """
    What an ordinary line is drawn as **on the text map**.

    Brighter than `ORDINARY` and dimmer than the severity colours, which is the
    middle the map needs and neither other strip did. On the old compressed
    minimap the quiet classes were a band to be pushed into the background,
    because they were most of its width and carried nothing. On a text map they
    are the *text*: their length and indentation is the shape the strip exists
    to show, so they have to be legible on their own while still losing to a
    WARNING beside them.
    """


ORDINARY = (0x39, 0x3f, 0x4a)
"""
What every class below `palette.COLOUR_FROM` is drawn as **on a strip**.

That is `NONE`, `TRACE`, `DEBUG`, `INFO` and `NOTICE` -- between them nearly
every row of nearly every log -- against the palette's own colours for them.

The argument is the same one twice over. Most entries in most logs carry no
level word at all (an access log has none by construction), so `NONE` is
usually the widest band; and of the rows that *are* classified, a healthy
service writes almost nothing but INFO. Drawn in the palette's mid grey and
saturated blue, those two between them flood the minimap and leave the colours
that matter -- the whole point of the strip -- as a fringe. The greys also land
close enough to the timeline's density grey that the two strips start
resembling each other again, which is the thing the split was for.

Dimmed to just above the background they recede into "ordinary traffic", and
WARNING, ERROR and CRITICAL read as marks on it. Nothing is hidden: an ordinary
stretch is still visibly distinct from an idle one, which is blank, and the
*proportions* are untouched -- every class is still counted separately, so the
bands are the same widths they always were and the severity filter still sees
all eight.

One colour for all five, not five dim shades: at two pixels a row a reader
cannot tell four greys apart, and the question a strip answers is "where is the
trouble", not "how much of this was DEBUG". The row-level answer to that is the
severity filter, which is exact.
"""


def _strip_severity() -> tuple[tuple[int, int, int], ...]:
    return tuple(
        _rgb(palette.SEVERITY_COLOURS[Severity(i)]) if palette.is_loud(i)
        else ORDINARY
        for i in range(CLASSES)
    )


def _rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def band_widths(totals: np.ndarray, width: int, *,
                peak: int | None = None, fill: bool = False) -> np.ndarray:
    """
    How wide each pixel row's bar is, before it is divided up.

    The bar is the row's entry count against the busiest row's, so an idle
    stretch is blank and the busiest moment is full width. Linear, not log: the
    question the timeline answers is "how much happened here", and a log scale
    would make a quiet minute and a catastrophic one look comparable. The
    minimum below is what stops a quiet minute reading as *nothing*.

    `fill` gives every non-empty row the whole width instead. That is the right
    answer for the **row-proportional** minimap, where every pixel covers the
    same number of rows by construction: scaling by density there encodes a
    quantity that cannot vary, and all it actually produces is a ragged right
    edge where rounding differs by a row or two.
    """
    totals = np.asarray(totals, dtype=np.int64)
    if totals.size == 0 or width <= 0:
        return np.zeros(totals.shape, dtype=np.int64)
    if fill:
        return np.where(totals > 0, width, 0).astype(np.int64)

    top = int(totals.max()) if peak is None else int(peak)
    if top <= 0:
        return np.zeros(totals.shape, dtype=np.int64)
    band = np.maximum(
        np.where(totals > 0, BAR_MIN_PX, 0),
        (totals * width // top).astype(np.int64),
    )
    return np.clip(band, 0, width)


def widths_for(counts: np.ndarray, width: int, *, peak: int | None = None,
               min_mark: int = MIN_MARK_PX, fill: bool = False) -> np.ndarray:
    """
    Per-pixel-row segment widths: `(rows, 8)` int64 summing to at most `width`.

    The bar from `band_widths` is divided between the severity classes in
    proportion to their counts, lowest class first, so the band's colour is the
    mix of what is in it. The minimum-width rule then runs over the result: any
    class with entries gets at least `min_mark` pixels, funded by the widest
    class below it. See `MIN_MARK_PX` for why a strip without it is unusable.

    This is the **minimap's** encoding (`fill=True`): the whole width, divided
    by composition. The timeline uses `render_density_rgba` instead and shows
    no severity at all -- see its docstring for why the two strips deliberately
    encode different things.
    """
    counts = np.asarray(counts, dtype=np.int64)
    rows = counts.shape[0]
    out = np.zeros((rows, CLASSES), dtype=np.int64)
    if rows == 0 or width <= 0:
        return out

    totals = counts.sum(axis=1)
    band = band_widths(totals, width, peak=peak, fill=fill)
    if not band.any():
        return out

    # Then composition, by truncating division. The remainder is given to the
    # *highest* class present rather than spread around: it is a pixel or two,
    # and putting it on the class a reader is hunting for is strictly better
    # than putting it on INFO.
    with np.errstate(invalid="ignore", divide="ignore"):
        share = np.where(totals[:, None] > 0,
                         counts * band[:, None] // np.maximum(totals[:, None], 1),
                         0)
    out[:] = share
    busy = totals > 0
    if busy.any():
        slack = band - out.sum(axis=1)
        highest = np.where(counts > 0, np.arange(CLASSES), -1).max(axis=1)
        take = busy & (highest >= 0) & (slack > 0)
        out[take, highest[take]] += slack[take]

    if min_mark > 0:
        _apply_min_mark(out, counts, band, min_mark)
    return out


def _apply_min_mark(out: np.ndarray, counts: np.ndarray, band: np.ndarray,
                    min_mark: int) -> None:
    """
    Widen every present-but-invisible class to `min_mark`, in place.

    Worked from the highest class down, because that is the order of what
    matters: a CRITICAL must be visible even if it costs the INFO beside it,
    and never the reverse. The cost is taken from the widest class *below* the
    one being widened, so no class is ever starved to feed a quieter one.

    A loop over eight classes and a few hundred rows, done in NumPy per class
    rather than per row -- eight vector passes, not `8 x H` Python iterations.
    """
    rows = out.shape[0]
    if rows == 0:
        return
    index = np.arange(rows)
    for level in range(CLASSES - 1, 0, -1):
        short = (counts[:, level] > 0) & (out[:, level] < min_mark) & (band > 0)
        if not short.any():
            continue
        want = np.minimum(min_mark, band[short]) - out[short, level]
        below = out[short, :level]
        if below.size == 0:
            continue
        donor = np.argmax(below, axis=1)
        rows_short = index[short]
        have = below[np.arange(below.shape[0]), donor]
        give = np.minimum(want, have)
        out[rows_short, donor] -= give
        out[rows_short, level] += give


def render_rgba(strip: Strip, width: int, *, theme: StripTheme | None = None,
                fill: bool = False) -> np.ndarray:
    """
    The strip as a `(height, width, 4)` RGBA buffer, ready to blit.

    A buffer rather than a sequence of draw calls, and that is the R3
    mitigation reaching the screen: an 800-pixel strip of eight classes is up
    to 6400 separate fills, which is a measurable slice of a frame, while this
    is two NumPy calls and one `drawImage`. SPEC 8 says a repaint should be a
    blit; this is what makes it one.

    `fill` gives every non-empty row the whole width, which is what the
    row-proportional minimap wants: see `band_widths`.

    ## Why run-lengths and not a per-pixel comparison

    The obvious shape -- work out which class owns each pixel, then colour by
    it -- was the first version, and it cost **5.65 ms a strip** at 828 pixels.
    Two strips at 11.3 ms left 4.7 ms of a 16 ms frame for the view beside
    them, which is risk R3 arriving by the back door: the aggregation SPEC 8
    worries about was 0.15 ms, and all of the cost was in turning it into
    pixels.

    Two changes, measured, take it to **0.84 ms**:

    * A row is eight contiguous runs plus a background run, and `np.repeat`
      builds exactly that in one call -- against eight broadcast comparisons
      over the whole buffer, which is 1.2 ms of the old figure.
    * `np.take(..., out=buf)` writes the colours straight into the buffer.
      Indexing a three-channel *view* of it instead allocates the result and
      then copies it across a stride of four, which was 1.5 ms of its own.
    """
    theme = theme or StripTheme()
    height = strip.height
    buf = np.empty((height, max(1, width), 4), dtype=np.uint8)
    if width <= 0 or not strip.counts.size:
        buf[..., 0:3] = theme.background
        buf[..., 3] = 255
        return buf

    widths = widths_for(strip.counts, width, fill=fill)
    np.take(_lut(theme), _runs(widths, width), axis=0, out=buf)
    return buf


def _runs(widths: np.ndarray, width: int) -> np.ndarray:
    """
    The class owning each pixel, as `(height, width)` palette rows.

    Nine runs a row: one per severity class, then the background that fills out
    the rest of the width. A width may be zero for any of them, which is what
    makes a run-length encoding right here -- an absent class is a run of length
    nought and needs no special case.

    `widths` is indexed by class, 0..7 ascending; the runs are emitted in the
    reverse of that, so CRITICAL is the leftmost band. See `_RUN_CLASSES`.

    Shared by both strips, which is what keeps the one claim SPEC 8 makes about
    them true of each: a repaint is `np.repeat`, `np.take` and a `drawImage`,
    whatever the strip encodes. They differ in the widths they hand in and the
    palette they are coloured through, and in nothing else.
    """
    height = widths.shape[0]
    counts = np.empty((height, CLASSES + 1), dtype=np.int64)
    counts[:, :CLASSES] = widths[:, ::-1]
    counts[:, CLASSES] = width - widths.sum(axis=1)
    return np.repeat(np.tile(_RUN_CLASSES, height),
                     counts.ravel()).reshape(height, width)


_RUN_CLASSES = np.array([*range(CLASSES - 1, -1, -1), CLASSES], dtype=np.uint8)
"""
The severity classes **highest first**, then the background, as palette rows.

Descending, and that is the whole of the fix for a strip that read as
right-justified. The bands were emitted in class order, 0 to 7, which puts
`NONE` -- usually most of a log, and deliberately dimmed to near the background
(see `ORDINARY`) -- along the left edge and pushes WARNING, ERROR and
CRITICAL out to the right. The strip was then a wide dark band with the only
colours that matter as a fringe against the far edge, varying in position from
pixel row to pixel row as the unclassified share moved.

Reversed, every saturated band starts at x=0. Three consequences, each of which
is the actual reason:

* **A mark is at a fixed place.** Scanning for errors becomes reading one
  column, rather than following a ragged edge across 64 pixels.
* **It agrees with everything beside it.** `overlay_marks` draws at the left
  edge, and the timeline's bars are left-justified; a severity map justified the
  other way was the only thing in the overview growing rightwards.
* **The widest band is the one that can afford to be clipped.** The quiet
  classes now run to the right edge, where the viewport box and the strip's separator rule sit.

Nothing about the proportions changes -- `widths_for` still divides by
composition and still applies `MIN_MARK_PX`. Only the order they are laid down
in does.
"""


def _lut(theme: StripTheme) -> np.ndarray:
    """
    `(9, 4)` RGBA palette: the eight severity colours, then the background.

    Built per call, which is nine rows of four bytes -- against caching it on
    the theme, which would need the theme to stop being frozen.
    """
    lut = np.empty((CLASSES + 1, 4), dtype=np.uint8)
    lut[:CLASSES, 0:3] = np.array(theme.severity, dtype=np.uint8)
    lut[CLASSES, 0:3] = theme.background
    lut[:, 3] = 255
    return lut


def _density_lut(theme: StripTheme) -> np.ndarray:
    """
    `_lut` with the quiet classes in the timeline's own grey.

    The one difference between the two strips' palettes, and the reason it is
    not simply `_lut`: below `palette.COLOUR_FROM` the severity palette uses
    `ORDINARY`, a grey a shade above the background, because on the minimap
    those classes are most of the strip and have to recede. On the timeline the
    same pixels *are* the measurement -- the length of the grey bar is how much
    was logged in that slice of time -- so they are drawn in
    `StripTheme.density`, which is bright enough to read as a bar. Dimming them
    here would make a quiet-but-busy minute look like an idle one, which is the
    single distinction this strip exists to draw.
    """
    lut = _lut(theme)
    for level in range(CLASSES):
        if not palette.is_loud(level):
            lut[level, 0:3] = theme.density
    return lut


def render_density_rgba(strip: Strip, width: int, *,
                        theme: StripTheme | None = None) -> np.ndarray:
    """
    The timeline: how many entries fall in each slice of time, and how bad.

    A left-justified bar whose **length** is the entries in that pixel's slice
    of wall-clock time against the busiest slice, divided along its length by
    what is in it: WARNING, ERROR and CRITICAL in the palette's own colours,
    everything below `palette.COLOUR_FROM` in the timeline's neutral grey. Two
    quantities, one on each axis of the mark -- length for *how much*, colour
    for *how bad* -- which is what FR-33 asked for.

    ## Amended at M8a. This strip was monochrome, and the reason has expired

    SPEC 8.2 decided at M5 that severity would not appear here at all, and the
    argument was sound at the time: both strips were stacked severity ramps
    scaled by density, and side by side they read as two copies of one thing.
    They nearly were. The minimap's axis was **rows**, so every pixel held the
    same number of entries by construction and its bar length could not vary --
    all of its information was in the colour mix, which is also all of what a
    coloured timeline would have shown.

    The minimap is now a text map at a fixed zoom (`render_textmap_rgba`): it
    shows the shape of the lines and scrolls with the view, and it is no longer
    a severity ramp of anything. So the thing colour here would have duplicated
    does not exist any more, and the duplication argument goes with it. What is
    left is a strip with 64 pixels of width carrying one variable while the
    counts for the second were already read, aggregated and thrown away at
    paint time.

    `widths_for` does the division, so this inherits `MIN_MARK_PX` as well:
    one ERROR in a minute of a hundred thousand INFO lines still gets two
    pixels of the bar, funded from the grey beside it. On this strip that rule
    matters more than on the one it was written for -- a burst *and* an error
    in the same minute is exactly the pixel a reader is hunting for.

    `band_widths`' `BAR_MIN_PX` still decides the length, so idle time stays
    blank and a quiet minute stays visible as a sliver. Those two are what the
    strip must not lose, and neither is touched by the colour.
    """
    theme = theme or StripTheme()
    height = strip.height
    buf = np.empty((height, max(1, width), 4), dtype=np.uint8)
    if width <= 0 or not strip.counts.size:
        buf[..., 0:3] = theme.background
        buf[..., 3] = 255
        return buf

    # `fill=False`: the band is the density bar, and the composition is divided
    # along it -- against the minimap, which takes the whole width and divides
    # that. One call, two strips, see `_runs`.
    widths = widths_for(strip.counts, width, fill=False)
    np.take(_density_lut(theme), _runs(widths, width), axis=0, out=buf)
    return buf


TEXTMAP_CHARS_PER_PX = 2
"""
Characters of log line per pixel of strip width on the text map.

Two, so a 64-pixel strip maps 128 characters -- past the length of an ordinary
log line and short of a JSON record, which is the range where a bar's length
still says something. At one character a pixel nearly every line would clip to
the full width and the map would be a solid block; at four, a sixty-character
line and a two-hundred-character one differ by fifteen pixels out of sixty-four
and the shape goes flat.
"""

TEXTMAP_BAR_MIN_PX = 1
"""
Narrowest bar for a line that has any text on it.

The `BAR_MIN_PX` argument applied to the other map: a blank line inside a stack
trace has to read as a gap, so a line with nothing on it draws nothing -- which
means a line with three characters must draw *something*, or the two become the
same mark.
"""

CONT_MIX = 0.45
"""
How much of a continuation line's colour survives, against the background.

A stack trace comes out as a bright head -- the line with the exception on it,
in its severity's colour -- over a dimmer block of the same hue. That is one
mark in two tones rather than two marks, which is what the entry is: the trace
belongs to the line above it. Turned right down the body would disappear and
the trace would read as a single error; turned off it would shout as loudly as
forty separate errors.
"""


def _blend(colour: tuple[int, int, int], onto: tuple[int, int, int],
           amount: float) -> tuple[int, int, int]:
    return tuple(int(round(c * amount + o * (1.0 - amount)))
                 for c, o in zip(colour, onto, strict=True))


def _textmap_lut(theme: StripTheme) -> np.ndarray:
    """
    `(2 x 9 + 1, 4)` RGBA: a colour per severity, once for an entry's first
    line and once dimmed for its continuations, then the background.

    Indexed `severity + CLASSES * continuation`, which is why it is laid out
    this way rather than as two arrays: the class id per line is then one
    vectorised add, and the whole map is one `np.take` like every other strip.
    """
    lut = np.empty((2 * CLASSES + 1, 4), dtype=np.uint8)
    for level in range(CLASSES):
        colour = (_rgb(palette.SEVERITY_COLOURS[Severity(level)])
                  if palette.is_loud(level) else theme.text)
        lut[level, 0:3] = colour
        lut[CLASSES + level, 0:3] = _blend(colour, theme.background, CONT_MIX)
    lut[2 * CLASSES, 0:3] = theme.background
    lut[:, 3] = 255
    return lut


def render_textmap_rgba(tmap: TextMap, width: int,
                        theme: StripTheme | None = None) -> np.ndarray:
    """
    The text map as a `(height, width, 4)` RGBA buffer, ready to blit.

    One bar per display line: blank where the line is indented, coloured for as
    long as the line is, background to the right of it. So the strip shows
    where the text starts and how far it runs -- indentation and line length,
    which between them are what makes a stack trace, a JSON dump and a quiet
    stretch of an access log tell themselves apart at a glance.

    Colour is the owning entry's severity, dimmed on continuation lines
    (`CONT_MIX`), so the map answers "how bad" as well as "what shape" without
    a second channel: an ERROR trace is a bright line over a dim red block.

    Three runs a line, built with `np.repeat` and coloured with one `np.take`,
    then each line repeated down `px_per_line` pixel rows. That is the same
    run-length blit as `render_rgba` -- SPEC 8 says a repaint is a blit, and a
    map of a few hundred lines must not be the thing that stops being one.
    """
    theme = theme or StripTheme()
    buf = np.empty((max(1, tmap.height), max(1, width), 4), dtype=np.uint8)
    if width <= 0 or not tmap.lines:
        buf[..., 0:3] = theme.background
        buf[..., 3] = 255
        return buf

    chars = TEXTMAP_CHARS_PER_PX
    indent = np.clip(tmap.indent // chars, 0, max(0, width - 1))
    text = tmap.length - tmap.indent
    bar = np.where(text > 0,
                   np.maximum(TEXTMAP_BAR_MIN_PX, text // chars), 0)
    bar = np.minimum(bar, width - indent)

    background = 2 * CLASSES
    ids = np.empty((tmap.lines, 3), dtype=np.uint8)
    ids[:, 0] = background
    ids[:, 1] = (tmap.severity + CLASSES * tmap.cont).astype(np.uint8)
    ids[:, 2] = background
    runs = np.empty((tmap.lines, 3), dtype=np.int64)
    runs[:, 0] = indent
    runs[:, 1] = bar
    runs[:, 2] = width - indent - bar

    classes = np.repeat(ids.ravel(), runs.ravel()).reshape(tmap.lines, width)
    lines = np.take(_textmap_lut(theme), classes, axis=0)
    rows = np.repeat(lines, tmap.px_per_line, axis=0)[:tmap.height]
    buf[:rows.shape[0]] = rows
    if rows.shape[0] < buf.shape[0]:
        # A window at the end of a short log does not fill the strip.
        buf[rows.shape[0]:, ..., 0:3] = theme.background
        buf[rows.shape[0]:, ..., 3] = 255
    return buf


def overlay_marks(buf: np.ndarray, pixels: np.ndarray, colour: tuple[int, int, int],
                  *, span: int = 1) -> np.ndarray:
    """
    Draw sparse marks over a rendered strip, in place (SPEC 8.4).

    Search hits (FR-44) and bookmarks (FR-37) are sparse *row* lists, converted
    to pixel rows by the caller and drawn over both strips. The data that fills
    them arrives with M7; this is the drawing path, and it is here now because
    the strips are what it draws on and a separate overlay pass later would
    mean re-deriving the geometry it needs.

    Marks are drawn at the left edge and over whatever is beneath, because a
    hit that is hidden by a dense band is a hit the user cannot find.
    """
    if buf.size == 0 or np.size(pixels) == 0:
        return buf
    rows = np.clip(np.asarray(pixels, dtype=np.int64), 0, buf.shape[0] - 1)
    w = max(1, min(int(span), buf.shape[1]))
    buf[rows[:, None], np.arange(w)[None, :], 0:3] = colour
    return buf


# ---------------------------------------------------------------------------
# the user-rule mark gutter (FR-31a, SPEC 8.4)
# ---------------------------------------------------------------------------

MARK_COLUMN_PX = 3
"""
Width of one marked rule's column in the gutter.

Three, not one: a mark has to be findable without being hunted for, and at one
pixel a single hit in a 700-pixel strip is a hairline that antialiasing in a
screenshot can lose entirely. The same argument as `MIN_MARK_PX`, applied to the
other axis.
"""

MARK_GUTTER_MAX = 0.34
"""
Most of a strip's width the gutter may take.

A reader who marks eight rules must not end up with a strip that is all gutter
and no map. Past the cap the columns are narrowed instead of the bands being
squeezed out, which degrades the thing that was added rather than the thing it
was added to.
"""


def mark_gutter(layers, width: int) -> int:
    """
    How many pixels on the right belong to user-rule marks.

    Zero when nothing is marked, which is the ordinary case and costs nothing:
    the strips render exactly as they did before this existed.
    """
    n = len(layers)
    if n == 0 or width <= 0:
        return 0
    cap = max(1, int(width * MARK_GUTTER_MAX))
    return int(min(cap, MARK_COLUMN_PX * n))


def render_mark_gutter(layers, edges: np.ndarray, height: int, width: int, *,
                       theme: StripTheme | None = None,
                       fallback: tuple[int, int, int] = (0xff, 0xff, 0xff)
                       ) -> np.ndarray:
    """
    The gutter as its own `(height, width, 4)` RGBA block.

    **Why a reserved column and not an overlay.** `overlay_marks` draws over
    whatever is beneath it, which was the right answer while the severity bands
    were a stacked map whose left edge was `NONE` -- dim, uninformative, and
    free to be covered. Now that the bands descend from the left
    (`_RUN_CLASSES`), the left edge is where CRITICAL and ERROR live, and a user
    rule drawn over it would hide the one thing the strip is scanned for in
    order to show the other. So the two encodings get their own space: severity
    grows from the left, user marks from the right, and neither can erase the
    other.

    One column per layer, in rule order, so a mark keeps its position for as
    long as the rule list does -- a column that moved when an unrelated rule was
    toggled would be unreadable even though every pixel in it was correct.
    """
    theme = theme or StripTheme()
    buf = np.empty((max(0, height), max(0, width), 4), dtype=np.uint8)
    if buf.size == 0:
        return buf
    buf[..., 0:3] = theme.background
    buf[..., 3] = 255
    if not len(layers):
        return buf

    # Integer split, remainder to the leftmost columns: with a 4px gutter and
    # three layers the widths are 2, 1, 1 rather than one layer silently
    # getting nothing.
    n = len(layers)
    base, extra = divmod(width, n)
    x = 0
    for i, layer in enumerate(layers):
        w = base + (1 if i < extra else 0)
        if w <= 0:
            continue
        colour = _rgb(layer.colour) if layer.colour else fallback
        rows = layer.pixels(edges)
        if np.size(rows):
            rows = np.clip(np.asarray(rows, dtype=np.int64), 0, height - 1)
            buf[rows[:, None], np.arange(x, x + w)[None, :], 0:3] = colour
        x += w
    return buf

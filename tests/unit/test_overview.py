"""
The overview strips, as data -- SPEC 8.2, 8.3, 8.4, FR-32, FR-33, M5.

SPEC 15 asked for "a small set of screenshot comparisons" for the strips. These
are better than screenshots and they are here rather than in `tests/ui`,
because `session.overview` renders a strip into an RGBA buffer with NumPy and
the widget's whole job is to blit it. So the pixels can be asserted *exactly*,
headlessly, with no font database and no window -- and a wrong colour or a
missing error mark fails with a pixel coordinate rather than a similarity
score.

The cases worth holding onto:

* an idle gap is **blank** on the timeline and not on the minimap, which is the
  entire argument for D4 shipping both strips
* a single ERROR among thousands of INFO lines is **visible**, which is what
  `MIN_MARK_PX` exists for and the one thing a user scans an overview for
* every entry is counted **exactly once**, which the first version of
  `_aggregate` got wrong by four rows in seven thousand
"""

from __future__ import annotations

import numpy as np
import pytest

from logweave.index.histogram import CLASSES
from logweave.index.severity import Severity
from logweave.session import Session, palette
from logweave.session.marks import MarkLayer
from logweave.session.overview import (
    MARK_COLUMN_PX,
    MARK_GUTTER_MAX,
    MIN_MARK_PX,
    ORDINARY,
    TEXTMAP_CHARS_PER_PX,
    StripTheme,
    _rgb,
    band_widths,
    mark_gutter,
    overlay_marks,
    render_density_rgba,
    render_mark_gutter,
    render_rgba,
    render_textmap_rgba,
    widths_for,
)
from logweave.session.rowshape import display_lines

US = 1_000_000
HEIGHT = 40
WIDTH = 64


def write_log(path, rows):
    """`rows` is (second_offset, level, text); the base is a fixed wall clock."""
    with path.open("w", encoding="utf-8") as fh:
        for sec, level, text in rows:
            h, rem = 10 + sec // 3600, sec % 3600
            fh.write(f"2026-10-04 {h:02d}:{rem // 60:02d}:{rem % 60:02d}"
                     f".000000 {level} {text}\n")
    return path


@pytest.fixture
def gapped(tmp_path):
    """
    A log with two ten-minute bursts an hour apart and nothing in between.

    The shape the timeline exists for: on a row axis the gap is invisible,
    because there are no rows in it to be absent.
    """
    rows = [(s, "INFO", f"early {s}") for s in range(600)]
    rows += [(3600 + s, "INFO", f"late {s}") for s in range(600)]
    return write_log(tmp_path / "gapped.log", rows)


@pytest.fixture
def needle(tmp_path):
    """Three thousand INFO lines and exactly one ERROR, in the middle."""
    rows = [(s, "ERROR" if s == 1500 else "INFO", f"line {s}")
            for s in range(3000)]
    return write_log(tmp_path / "needle.log", rows)


def session_over(*paths) -> Session:
    s = Session(use_cache=False)
    s.add_files(list(paths))
    return s


# ---------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------

def test_nothing_to_draw_without_sources():
    s = Session()
    assert not s.overview.available
    strip = s.overview.timeline(HEIGHT)
    assert strip.counts.shape == (HEIGHT, CLASSES)
    assert not strip.counts.any()
    assert s.overview.minimap(HEIGHT).counts.shape == (HEIGHT, CLASSES)
    s.close()


def test_every_entry_is_counted_exactly_once(gapped, needle):
    """
    The bug the first `_aggregate` had: the final edge landed *inside* the
    bucket holding the last entry, so that bucket was excluded and the strip
    reported 6,996 of 7,000 rows. Four rows missing in seven thousand looks
    exactly like a correct strip.
    """
    s = session_over(gapped, needle)
    assert s.total_rows == 4200
    for strip in (s.overview.timeline(HEIGHT), s.overview.minimap(HEIGHT)):
        assert int(strip.counts.sum()) == s.total_rows
    s.close()


def test_the_timeline_shows_an_idle_gap_as_blank(gapped):
    """FR-33, and the reason the timeline is not just a second minimap."""
    s = session_over(gapped)
    strip = s.overview.timeline(HEIGHT)
    blank = strip.totals == 0
    assert blank.any(), "an hour of silence must leave blank pixels"
    # The gap is in the middle, not at either end: the first and last pixels
    # hold the two bursts.
    assert not blank[0] and not blank[-1]
    assert blank[HEIGHT // 2]
    s.close()


def test_the_minimap_has_no_blank_pixels_for_the_same_log(gapped):
    """
    SPEC 8.3's axis is rows, so an idle gap cannot show -- every pixel covers
    the same number of rows and every row has an entry in it. This is the
    *complement* of the test above, and together they are D4's whole argument:
    neither strip can answer the other's question.
    """
    s = session_over(gapped)
    strip = s.overview.minimap(HEIGHT)
    assert (strip.totals > 0).all()
    s.close()


def test_the_minimap_is_row_proportional(gapped, needle):
    """
    Every pixel covers the same share of the rows, to within rounding.

    This is what broke when `row_times` interpolated between checkpoints: the
    counts came back as ten blank pixels and a thousand rows piled into the
    last one, because the gap had been smeared over the rows around it.
    """
    s = session_over(gapped, needle)
    strip = s.overview.minimap(HEIGHT)
    per_pixel = s.total_rows / HEIGHT
    assert strip.totals.min() > per_pixel * 0.8
    assert strip.totals.max() < per_pixel * 1.2
    s.close()


def test_row_edges_are_evenly_spaced_and_cover_the_merge(gapped):
    s = session_over(gapped)
    strip = s.overview.minimap(HEIGHT)
    assert strip.rows is not None
    assert strip.rows[0] == 0
    assert strip.rows[-1] == s.total_rows
    steps = np.diff(strip.rows)
    assert steps.max() - steps.min() <= 1
    s.close()


def test_time_edges_span_the_merge(gapped):
    s = session_over(gapped)
    lo, hi = s.time_span()
    strip = s.overview.timeline(HEIGHT)
    assert strip.times[0] == lo
    assert strip.times[-1] == hi
    assert (np.diff(strip.times) > 0).all()
    s.close()


def test_a_disabled_source_leaves_the_overview(gapped, needle):
    """FR-9: switching a source off must take it out of the strips too."""
    s = session_over(gapped, needle)
    before = int(s.overview.timeline(HEIGHT).counts.sum())
    s.set_enabled(1, False)
    after = int(s.overview.timeline(HEIGHT).counts.sum())
    assert after < before
    assert after == s.total_rows
    s.set_enabled(1, True)
    assert int(s.overview.timeline(HEIGHT).counts.sum()) == before
    s.close()


def test_skew_moves_a_source_relative_to_the_others(gapped, needle):
    """
    D2: the skew shifts where a source lands without touching its index.

    Applied to the *query* rather than the data, so the proof is that the
    source's counts move to a different part of the strip while its index is
    byte-for-byte what it was.

    Two sources, and that is not incidental. Skewing the only source in a
    session shifts the merged time span by exactly as much, so the strip comes
    back identical -- which is the correct answer and no evidence at all. A
    skew is only observable against something that was not skewed.
    """
    s = session_over(gapped, needle)
    before = s.sources[1].index.ts.copy()
    plain = s.overview.timeline(HEIGHT).totals.copy()

    s.set_skew(1, 4 * 3600 * US)
    skewed = s.overview.timeline(HEIGHT).totals
    assert int(plain.sum()) == int(skewed.sum()), "no entry may be lost to a skew"
    assert not np.array_equal(plain, skewed)
    assert np.array_equal(s.sources[1].index.ts, before), \
        "a skew must not reach the index (D2)"
    s.close()


def test_the_aggregation_is_memoised_between_repaints(gapped):
    """
    The memo is what keeps a scroll from re-aggregating: what moves when the
    user scrolls is the viewport box, and the histogram underneath has not
    changed. Identity, because the widget uses `is` to decide whether its
    pixel buffer is stale.
    """
    s = session_over(gapped)
    first = s.overview.timeline(HEIGHT)
    assert s.overview.timeline(HEIGHT) is first
    assert s.overview.timeline(HEIGHT + 1) is not first
    s.set_skew(0, US)
    assert s.overview.timeline(HEIGHT) is not first
    s.close()


def test_top_severity_reports_the_worst_in_each_pixel(needle):
    s = session_over(needle)
    strip = s.overview.timeline(HEIGHT)
    top = strip.top_severity()
    assert set(top.tolist()) <= {-1, int(Severity.INFO), int(Severity.ERROR)}
    assert (top == int(Severity.ERROR)).sum() == 1
    s.close()


# ---------------------------------------------------------------------------
# seeking (FR-32, FR-33)
# ---------------------------------------------------------------------------

def test_a_click_maps_to_the_row_the_pixel_was_drawn_from(gapped, needle):
    s = session_over(gapped, needle)
    ov = s.overview
    strip = ov.minimap(HEIGHT)
    for p in (0, 1, HEIGHT // 2, HEIGHT - 1):
        assert ov.row_at_pixel(p, HEIGHT) == min(s.total_rows - 1,
                                                 int(strip.rows[p]))
    s.close()


def test_a_click_outside_the_strip_is_clamped_rather_than_wrapped(gapped):
    s = session_over(gapped)
    ov = s.overview
    assert ov.row_at_pixel(-50, HEIGHT) == 0
    assert ov.row_at_pixel(9999, HEIGHT) == ov.row_at_pixel(HEIGHT - 1, HEIGHT)
    assert ov.time_at_pixel(-5, HEIGHT) == s.time_span()[0]
    s.close()


def test_a_timeline_click_seeks_into_the_right_burst(gapped):
    """FR-33's promise: click a band and land in it, not near it."""
    s = session_over(gapped)
    ov = s.overview
    strip = ov.timeline(HEIGHT)
    late = int(np.flatnonzero(strip.totals > 0)[-1])
    row = s.time_to_row(ov.time_at_pixel(late, HEIGHT))
    assert row >= 600, "the late burst starts at row 600"
    s.close()


def test_pixel_and_row_round_trip_through_the_minimap(gapped, needle):
    s = session_over(gapped, needle)
    ov = s.overview
    for p in range(HEIGHT):
        row = ov.row_at_pixel(p, HEIGHT)
        assert abs(ov.pixel_of_row(row, HEIGHT) - p) <= 1
    s.close()


# ---------------------------------------------------------------------------
# the rendering (SPEC 15's screenshot comparisons, done exactly)
# ---------------------------------------------------------------------------

def test_an_empty_pixel_row_draws_nothing():
    counts = np.zeros((3, CLASSES), dtype=np.int64)
    counts[1, Severity.INFO] = 100
    assert not widths_for(counts, WIDTH)[0].any()
    assert not widths_for(counts, WIDTH)[2].any()


def test_the_busiest_row_fills_the_width():
    counts = np.zeros((2, CLASSES), dtype=np.int64)
    counts[0, Severity.INFO] = 10
    counts[1, Severity.INFO] = 100
    widths = widths_for(counts, WIDTH)
    assert widths[1].sum() == WIDTH
    assert 0 < widths[0].sum() < WIDTH


def test_a_row_with_any_entries_is_never_completely_invisible():
    """
    `BAR_MIN_PX`. A pixel holding one entry beside a pixel holding a million
    would round to zero width, and the strip would show a gap where there is
    data -- which is the one thing a gap must not mean.
    """
    counts = np.zeros((2, CLASSES), dtype=np.int64)
    counts[0, Severity.INFO] = 1
    counts[1, Severity.INFO] = 10_000_000
    widths = widths_for(counts, WIDTH)
    assert widths[0].sum() >= 1


def test_one_error_among_thousands_of_info_lines_is_visible():
    """
    `MIN_MARK_PX`, and the reason it exists (FR-11).

    By proportion the ERROR is 0.01% of the pixel -- a hundredth of a pixel of
    width. Finding it is the single thing a user is scanning the overview for,
    so it is guaranteed `MIN_MARK_PX` and the INFO beside it pays.
    """
    counts = np.zeros((1, CLASSES), dtype=np.int64)
    counts[0, Severity.INFO] = 10_000
    counts[0, Severity.ERROR] = 1
    widths = widths_for(counts, WIDTH)
    assert widths[0, Severity.ERROR] >= MIN_MARK_PX
    assert widths[0].sum() == WIDTH, "the width is reallocated, not added to"


def test_the_minimum_mark_is_funded_from_below_and_not_from_above():
    """
    A CRITICAL must never be narrowed to make room for an INFO. The rule runs
    from the highest class down and takes from the widest class *below* the one
    being widened, so severity order is preserved under pressure.
    """
    counts = np.zeros((1, CLASSES), dtype=np.int64)
    counts[0, Severity.INFO] = 10_000
    counts[0, Severity.WARNING] = 1
    counts[0, Severity.CRITICAL] = 1
    widths = widths_for(counts, WIDTH)[0]
    assert widths[Severity.CRITICAL] >= MIN_MARK_PX
    assert widths[Severity.WARNING] >= MIN_MARK_PX
    assert widths[Severity.INFO] == WIDTH - widths[Severity.CRITICAL] \
        - widths[Severity.WARNING]


def test_a_narrow_strip_cannot_be_made_wider_by_the_minimum_mark():
    """The guarantee is capped by the band, or an 8px strip would overflow."""
    counts = np.ones((1, CLASSES), dtype=np.int64)
    widths = widths_for(counts, 4)
    assert widths[0].sum() <= 4


def test_render_puts_the_palette_colour_where_the_class_is(needle):
    """
    The screenshot comparison SPEC 15 asked for, as an exact pixel assertion.

    A pixel row that is entirely INFO must come out in the palette's INFO
    colour -- which is how the M4 painter defect (the view drawing in the wrong
    font because it was never handed one) would have been caught by a test
    rather than by eye.
    """
    s = session_over(needle)
    strip = s.overview.timeline(HEIGHT)
    buf = render_rgba(strip, WIDTH)
    assert buf.shape == (HEIGHT, WIDTH, 4)
    assert (buf[..., 3] == 255).all(), "the strip is opaque"

    th = StripTheme()
    info = np.array(th.severity[int(Severity.INFO)], dtype=np.uint8)
    busiest = int(np.argmax(strip.totals))
    assert np.array_equal(buf[busiest, 0, 0:3], info)
    s.close()


def test_the_bands_are_drawn_highest_severity_first(needle):
    """
    The strip reads left to right as CRITICAL down to NONE -- the fix for a
    minimap that looked right-justified.

    Drawn in ascending class order, `NONE` takes the left edge (it is most of
    any real log) and the saturated classes are pushed against the right, at an
    x that moves with the unclassified share. Reversed, every mark starts at
    x=0, which is also where `overlay_marks` draws and which way the timeline's
    bars run.
    """
    s = session_over(needle)
    strip = s.overview.minimap(HEIGHT)
    buf = render_rgba(strip, WIDTH, fill=True)
    th = StripTheme()
    lut = {th.severity[i]: i for i in range(CLASSES)}

    # The pixel row holding the single ERROR has two classes in it, so it is
    # the row that can show an order at all.
    mixed = int(np.flatnonzero(strip.counts[:, Severity.ERROR] > 0)[0])
    seen = [lut[tuple(px)] for px in buf[mixed, :, 0:3]]
    runs = [c for i, c in enumerate(seen) if i == 0 or c != seen[i - 1]]
    assert runs == sorted(runs, reverse=True), (
        f"bands must descend left to right, got {runs}")
    assert runs[0] == int(Severity.ERROR), "the mark is at the left edge"
    s.close()


def test_every_class_present_starts_at_the_left_edge_in_turn(needle):
    """
    A per-pixel statement of the same property, over the whole strip: for every
    pixel row, the class at x=0 is the highest class in that row -- which is
    exactly what `Strip.top_severity` reports, so the picture and the tooltip
    cannot disagree.

    Asserted forwards, colour-of-class rather than class-of-colour, because the
    five quiet classes share one grey (`ORDINARY`) and so a reverse lookup is
    no longer a function.
    """
    s = session_over(needle)
    strip = s.overview.minimap(HEIGHT)
    buf = render_rgba(strip, WIDTH, fill=True)
    th = StripTheme()
    top = strip.top_severity()
    for p in range(strip.height):
        if top[p] < 0:
            continue
        assert tuple(buf[p, 0, 0:3]) == th.severity[int(top[p])]
    s.close()


def test_the_unclassified_band_is_the_one_that_runs_to_the_right_edge(needle):
    """
    `NONE` is last now, which is the right band to put against the viewport box
    and the separator rule: it is the widest and the least informative, so it
    is the only one that can afford to be overdrawn.
    """
    s = session_over(needle)
    strip = s.overview.minimap(HEIGHT)
    counts = strip.counts
    # The needle log is INFO throughout, so INFO is the lowest class present
    # and therefore the rightmost band.
    assert int(counts[:, Severity.NONE].sum()) == 0
    buf = render_rgba(strip, WIDTH, fill=True)
    th = StripTheme()
    info = np.array(th.severity[int(Severity.INFO)], dtype=np.uint8)
    busy = strip.totals > 0
    assert busy.any()
    assert np.array_equal(buf[busy, -1, 0:3],
                          np.tile(info, (int(busy.sum()), 1)))
    s.close()


def test_a_blank_pixel_row_is_pure_background(gapped):
    s = session_over(gapped)
    strip = s.overview.timeline(HEIGHT)
    buf = render_rgba(strip, WIDTH)
    blank = int(np.flatnonzero(strip.totals == 0)[0])
    unique = np.unique(buf[blank, :, 0:3].reshape(-1, 3), axis=0)
    assert unique.shape == (1, 3)
    assert np.array_equal(unique[0], np.array(StripTheme().background, np.uint8))
    s.close()


def test_the_error_mark_reaches_the_pixels(needle):
    """End to end: one ERROR in three thousand lines, visible in the buffer."""
    s = session_over(needle)
    strip = s.overview.timeline(HEIGHT)
    buf = render_rgba(strip, WIDTH)
    error = np.array(StripTheme().severity[int(Severity.ERROR)], dtype=np.uint8)
    hits = (buf[..., 0:3] == error).all(axis=2)
    assert hits.any(), "the single ERROR must survive to the pixels"
    assert hits.sum(axis=1).max() >= MIN_MARK_PX
    s.close()


# ---------------------------------------------------------------------------
# the two encodings (the strips must not look like each other)
# ---------------------------------------------------------------------------

def test_the_minimap_fills_the_width_and_the_timeline_does_not(gapped, needle):
    """
    The split that stopped the two strips reading as duplicates.

    A row-proportional axis gives every pixel the same number of entries, so a
    density-scaled bar on the minimap cannot vary -- it was encoding a constant
    and producing a ragged right edge from rounding. It fills instead, and the
    timeline keeps the bar, which is the only strip where bar length means
    anything.
    """
    s = session_over(gapped, needle)
    mini = widths_for(s.overview.minimap(HEIGHT).counts, WIDTH, fill=True)
    assert set(mini.sum(axis=1).tolist()) == {WIDTH}

    time_bands = band_widths(s.overview.timeline(HEIGHT).totals, WIDTH)
    assert time_bands.min() == 0, "an idle pixel draws nothing"
    assert time_bands.max() == WIDTH, "the busiest pixel fills the width"
    assert len(set(time_bands.tolist())) > 2, "the bar has to actually vary"
    s.close()


def test_the_timeline_is_left_justified_and_grey_where_nothing_is_wrong(gapped):
    """
    A log with nothing above INFO in it is still a monochrome bar chart.

    That is `_density_lut`: below `palette.COLOUR_FROM` the bar is the
    timeline's own grey, not the minimap's near-background `ORDINARY`, because
    here those pixels *are* the measurement. A healthy log must look like one.
    """
    s = session_over(gapped)
    strip = s.overview.timeline(HEIGHT)
    buf = render_density_rgba(strip, WIDTH)
    th = StripTheme()

    seen = {tuple(c) for c in np.unique(buf[..., 0:3].reshape(-1, 3), axis=0)}
    assert seen <= {th.density, th.background}, "no colour where nothing is wrong"
    assert ORDINARY not in seen, "the timeline does not use the minimap's dim grey"

    busiest = int(np.argmax(strip.totals))
    assert tuple(buf[busiest, 0, 0:3]) == th.density, "bars start at the left edge"
    assert tuple(buf[busiest, WIDTH - 1, 0:3]) == th.density
    s.close()


def test_the_timeline_colours_the_bar_by_what_is_in_the_slice(needle):
    """
    M8a, reversing M5: FR-33's severity colour is on this strip after all.

    Length still answers "how much", so the grey is still there and still
    proportional -- the colour is divided along the bar it was already drawing.
    """
    s = session_over(needle)
    strip = s.overview.timeline(HEIGHT)
    buf = render_density_rgba(strip, WIDTH)
    error = _rgb(palette.SEVERITY_COLOURS[Severity.ERROR])

    hits = np.argwhere((buf[..., 0:3] == np.array(error, dtype=np.uint8))
                       .all(axis=2))
    assert hits.size, "the one ERROR has to reach the pixels"
    row = int(hits[0][0])
    assert int(strip.counts[row][int(Severity.ERROR)]) == 1
    assert (hits[:, 0] == row).all(), "and only in the pixel it happened in"

    # Highest class first, so the mark is at the left edge and findable by
    # reading one column -- `_RUN_CLASSES`, which both strips share.
    assert tuple(buf[row, 0, 0:3]) == error
    assert tuple(buf[row, MIN_MARK_PX - 1, 0:3]) == error
    assert tuple(buf[row, MIN_MARK_PX, 0:3]) == StripTheme().density
    s.close()


def test_the_timeline_bar_is_proportional_to_the_entry_count(tmp_path):
    """Linear, and against the busiest pixel. Half the entries, half the bar."""
    rows = [(s, "INFO", f"a {s}") for s in range(0, 100)]
    rows += [(s, "INFO", f"b {s}") for s in range(3600, 3650)]
    s = session_over(write_log(tmp_path / "halves.log", rows))
    strip = s.overview.timeline(4)
    bands = band_widths(strip.totals, 100)
    busy = sorted(int(b) for b in bands if b)
    assert busy[-1] == 100
    assert 40 <= busy[0] <= 60, f"half the entries should be about half the bar: {busy}"
    s.close()


def test_a_pixel_with_a_handful_of_entries_still_draws(tmp_path):
    """
    `BAR_MIN_PX`: a quiet minute has to read as "not much", never as "nothing".
    Blank means idle on this strip, and that has to stay true.
    """
    rows = [(0, "INFO", "lonely")]
    rows += [(3600 + i // 50, "INFO", f"flood {i}") for i in range(50_000)]
    s = session_over(write_log(tmp_path / "lopsided.log", rows))
    strip = s.overview.timeline(HEIGHT)
    bands = band_widths(strip.totals, WIDTH)
    assert bands[0] >= 1
    assert int(strip.totals[0]) == 1
    s.close()


def test_the_minimap_still_carries_severity(needle):
    """The split moved severity off the timeline; it must not have lost it."""
    s = session_over(needle)
    buf = render_rgba(s.overview.minimap(HEIGHT), WIDTH, fill=True)
    error = np.array(StripTheme().severity[int(Severity.ERROR)], dtype=np.uint8)
    assert (buf[..., 0:3] == error).all(axis=2).any()
    s.close()


def test_rendering_a_zero_width_strip_does_not_raise(needle):
    s = session_over(needle)
    buf = render_rgba(s.overview.timeline(HEIGHT), 0)
    assert buf.shape[0] == HEIGHT
    s.close()


def test_overlay_marks_draw_over_whatever_is_beneath(needle):
    """
    SPEC 8.4. The data behind search hits (FR-44) and bookmarks (FR-37) arrives
    with M7; this is the drawing path, and a hit hidden under a dense band is a
    hit the user cannot find, so it is drawn over.
    """
    s = session_over(needle)
    buf = render_rgba(s.overview.timeline(HEIGHT), WIDTH)
    mark = (255, 0, 255)
    overlay_marks(buf, np.array([0, 5, HEIGHT - 1]), mark, span=3)
    for row in (0, 5, HEIGHT - 1):
        assert tuple(buf[row, 0, 0:3]) == mark
        assert tuple(buf[row, 2, 0:3]) == mark
    s.close()


def test_overlay_marks_clamp_rather_than_wrap(needle):
    s = session_over(needle)
    buf = render_rgba(s.overview.timeline(HEIGHT), WIDTH)
    before = buf.copy()
    overlay_marks(buf, np.array([-10, 10_000]), (255, 0, 255))
    assert not np.array_equal(buf[0], before[0])
    assert not np.array_equal(buf[-1], before[-1])
    assert np.array_equal(buf[HEIGHT // 2], before[HEIGHT // 2])
    s.close()


def test_overlay_marks_on_an_empty_list_changes_nothing(needle):
    s = session_over(needle)
    buf = render_rgba(s.overview.timeline(HEIGHT), WIDTH)
    before = buf.copy()
    overlay_marks(buf, np.empty(0, dtype=np.int64), (255, 0, 255))
    assert np.array_equal(buf, before)
    s.close()


def test_unclassified_entries_recede_rather_than_flood_the_minimap():
    """
    Most entries in most logs carry no level word -- an access log has none at
    all -- so `Severity.NONE` is usually the widest band on the minimap. At the
    palette's mid grey it floods the strip and leaves the colours that matter
    as a fringe, and it lands close enough to the timeline's density grey that
    the two strips start resembling each other again.
    """
    th = StripTheme()
    none = th.severity[int(Severity.NONE)]
    assert none == ORDINARY
    assert sum(none) < sum(th.density), "unclassified must be dimmer than the bars"
    assert sum(none) > sum(th.background), "but still distinct from idle"
    assert none != _rgb(palette.SEVERITY_COLOURS[Severity.NONE]), \
        "the strip overrides the palette here"


def test_the_minimap_only_colours_warning_and_above():
    """
    The second half of the same argument, and the one that was missed first
    time: of the rows that *are* classified, a healthy service writes almost
    nothing but INFO, so a saturated blue band floods the strip exactly as the
    palette's NONE grey did. Everything below `palette.COLOUR_FROM` is drawn as
    ordinary traffic; the three classes worth finding keep the ramp.
    """
    th = StripTheme()
    quiet = [Severity.NONE, Severity.TRACE, Severity.DEBUG,
             Severity.INFO, Severity.NOTICE]
    loud = [Severity.WARNING, Severity.ERROR, Severity.CRITICAL]

    for sev in quiet:
        assert th.severity[int(sev)] == ORDINARY, f"{sev.name} should recede"
    for sev in loud:
        want = _rgb(palette.SEVERITY_COLOURS[sev])
        assert th.severity[int(sev)] == want, f"{sev.name} keeps the palette"

    # One grey for all five, not five dim shades: four greys are not
    # distinguishable at two pixels a row.
    assert len({th.severity[int(s)] for s in quiet}) == 1


def test_dimming_a_class_does_not_change_the_band_it_gets():
    """
    The floor is a colour decision and nothing else. Every class is still
    counted separately, so an INFO-heavy minute still spends the same width on
    INFO -- which is what keeps the severity filter and the strip agreeing.
    """
    totals = np.zeros((2, CLASSES), dtype=np.int64)
    totals[0, int(Severity.INFO)] = 90
    totals[0, int(Severity.ERROR)] = 10
    widths = widths_for(totals, 100, fill=True)
    assert widths[0, int(Severity.INFO)] > widths[0, int(Severity.ERROR)]


def test_an_unclassified_pixel_is_still_not_an_idle_one(tmp_path):
    """
    The dimming must not go so far that "nothing notable happened" and "nothing
    happened" become the same pixel. Blank means idle, and only idle.
    """
    path = tmp_path / "plain.log"
    path.write_text("".join(
        f"2026-10-04 10:00:{i % 60:02d}.000000 served request {i}\n"
        for i in range(600)), encoding="utf-8")
    s = session_over(path)
    strip = s.overview.minimap(HEIGHT)
    assert int(strip.counts[:, Severity.NONE].sum()) == s.total_rows
    buf = render_rgba(strip, WIDTH, fill=True)
    assert not np.array_equal(buf[0, 0, 0:3],
                              np.array(StripTheme().background, np.uint8))
    s.close()


# ---------------------------------------------------------------------------
# the user-rule mark gutter (FR-31a, SPEC 8.4)
# ---------------------------------------------------------------------------

def layer(times, colour="#ff4040", name="r") -> MarkLayer:
    return MarkLayer(rule=name, colour=colour,
                     times=np.array(times, dtype=np.int64))


def test_nothing_marked_costs_the_strip_nothing():
    """
    The ordinary case. A strip with no marked rules must render exactly as it
    did before the gutter existed, or every pixel test above is measuring
    something else.
    """
    assert mark_gutter((), WIDTH) == 0


def test_each_marked_rule_gets_its_own_column():
    for n in (1, 2, 3):
        assert mark_gutter([layer([])] * n, WIDTH) == MARK_COLUMN_PX * n


def test_the_gutter_cannot_eat_the_map():
    """
    A reader who marks eight rules must still have a strip. Past the cap the
    columns narrow instead of the bands being squeezed out.
    """
    wide = mark_gutter([layer([])] * 20, WIDTH)
    assert wide <= int(WIDTH * MARK_GUTTER_MAX)
    assert wide >= 1


def test_a_mark_is_drawn_in_the_rules_own_colour():
    edges = np.arange(0, 11, dtype=np.int64) * US
    buf = render_mark_gutter([layer([3 * US], colour="#ff4040")],
                             edges, 10, MARK_COLUMN_PX)
    assert buf.shape == (10, MARK_COLUMN_PX, 4)
    assert (buf[..., 3] == 255).all()
    assert np.array_equal(buf[3, 0, 0:3], np.array(_rgb("#ff4040"), np.uint8))
    assert np.array_equal(buf[3, -1, 0:3], np.array(_rgb("#ff4040"), np.uint8))


def test_an_unmarked_pixel_row_of_the_gutter_is_background():
    edges = np.arange(0, 11, dtype=np.int64) * US
    buf = render_mark_gutter([layer([3 * US])], edges, 10, MARK_COLUMN_PX)
    bg = np.array(StripTheme().background, np.uint8)
    assert np.array_equal(buf[0, 0, 0:3], bg)
    assert not np.array_equal(buf[3, 0, 0:3], bg)


def test_a_rule_with_no_colour_falls_back_rather_than_vanishing():
    """
    A rule may set only bold, or only a background the theme cannot show on a
    strip. An invisible mark is worse than no mark, because the user asked for
    it and would conclude there were no hits.
    """
    edges = np.arange(0, 11, dtype=np.int64) * US
    buf = render_mark_gutter([layer([3 * US], colour="")], edges, 10,
                             MARK_COLUMN_PX, fallback=(1, 2, 3))
    assert np.array_equal(buf[3, 0, 0:3], np.array([1, 2, 3], np.uint8))


def test_columns_keep_their_place_so_a_mark_does_not_move():
    """
    One column per layer in rule order. A column that moved when an unrelated
    rule was toggled would be unreadable even with every pixel in it correct.
    """
    edges = np.arange(0, 11, dtype=np.int64) * US
    layers = [layer([1 * US], colour="#ff0000", name="a"),
              layer([5 * US], colour="#00ff00", name="b")]
    buf = render_mark_gutter(layers, edges, 10, 2 * MARK_COLUMN_PX)
    left, right = buf[:, :MARK_COLUMN_PX, 0:3], buf[:, MARK_COLUMN_PX:, 0:3]
    assert np.array_equal(left[1, 0], np.array(_rgb("#ff0000"), np.uint8))
    assert np.array_equal(right[5, 0], np.array(_rgb("#00ff00"), np.uint8))
    # ... and neither has drawn in the other's column.
    assert np.array_equal(right[1, 0], np.array(StripTheme().background, np.uint8))
    assert np.array_equal(left[5, 0], np.array(StripTheme().background, np.uint8))


def test_a_gutter_too_narrow_to_divide_still_gives_every_layer_something():
    """
    Integer split with the remainder to the left, so three layers in four
    pixels are 2, 1, 1 rather than one layer silently getting nothing and
    reading as "no hits".
    """
    edges = np.arange(0, 11, dtype=np.int64) * US
    layers = [layer([i * US], colour=c, name=str(i))
              for i, c in enumerate(("#ff0000", "#00ff00", "#0000ff"))]
    buf = render_mark_gutter(layers, edges, 10, 4)
    seen = {tuple(buf[i, :, 0:3].reshape(-1, 3)[j])
            for i in range(10) for j in range(4)}
    for colour in ("#ff0000", "#00ff00", "#0000ff"):
        assert _rgb(colour) in seen, f"{colour} was given no pixels"


def test_a_zero_sized_gutter_is_an_empty_buffer_not_an_error():
    """A strip collapsed to nothing is a shape the window can ask for."""
    edges = np.arange(0, 11, dtype=np.int64) * US
    assert render_mark_gutter([layer([1 * US])], edges, 10, 0).size == 0
    assert render_mark_gutter([layer([1 * US])], edges, 0, 4).size == 0


# ---------------------------------------------------------------------------
# the text map (SPEC 8.3 as built at M8a, FR-32)
# ---------------------------------------------------------------------------

TRACE_FRAMES = 14


@pytest.fixture
def traced(tmp_path):
    """
    Two hundred one-line entries with a Java stack trace in the middle.

    Continuation lines under one clock reading, which is both the shape the
    text map exists to show and the thing the old compressed minimap could not
    show at all: the whole trace was one row of one pixel.
    """
    lines = []
    for sec in range(200):
        stamp = f"2026-10-04 11:{sec // 60:02d}:{sec % 60:02d}.000000"
        if sec == 100:
            lines.append(f"{stamp} ERROR order 55 failed")
            lines.append("java.lang.IllegalStateException: pool exhausted")
            lines += [
                f"    at com.example.Thing{f}.handle(Thing{f}.java:{41 + f})"
                for f in range(TRACE_FRAMES)
            ]
        else:
            lines.append(f"{stamp} INFO request {sec} handled")
    path = tmp_path / "traced.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def trace_row(s) -> int:
    return next(r.row for r in s.rows(0, s.total_rows) if r.multiline)


def test_a_multiline_entry_is_one_line_of_the_map_per_line_of_itself(traced):
    """
    The property the whole redesign rests on: the map measures what the view
    paints, line for line, because `rowshape.display_lines` is the single
    definition of what an entry's lines are.
    """
    s = session_over(traced)
    row = trace_row(s)
    tmap = s.overview.textmap(400, top_row=row, page_rows=10, px_per_line=4)

    mine = np.flatnonzero(tmap.rows == row)
    entry = s.rows(row, 1)[0]
    assert mine.size == len(display_lines(entry)) == TRACE_FRAMES + 2
    # The first line is the entry's own; every one after it is a continuation.
    assert not bool(tmap.cont[mine[0]])
    assert bool(tmap.cont[mine[1:]].all())
    # And they all carry the entry's severity, so the trace is one mark.
    assert (tmap.severity[mine] == int(Severity.ERROR)).all()
    s.close()


def test_the_window_follows_the_viewport_and_is_centred_on_it(traced):
    """
    SPEC 8.3: the spare capacity is split above and below, so the box sits in
    the middle of the strip while there is log on both sides of it.
    """
    s = session_over(traced)
    tmap = s.overview.textmap(400, top_row=150, page_rows=10, px_per_line=4)
    assert tmap.top_row < 150 < tmap.bottom_row
    above = int(np.flatnonzero(tmap.rows == 150)[0])
    below = tmap.lines - above
    assert abs(above - below) <= 12, f"box is not centred: {above} / {below}"

    # Moved, and moved the right way.
    later = s.overview.textmap(400, top_row=170, page_rows=10, px_per_line=4)
    assert later.top_row > tmap.top_row
    s.close()


def test_the_window_clamps_at_the_start_of_the_merge(traced):
    """At the top of the log there is nothing above to show, so the box is."""
    s = session_over(traced)
    tmap = s.overview.textmap(400, top_row=0, page_rows=10, px_per_line=4)
    assert tmap.top_row == 0
    assert tmap.pixel_of_row(0) == 0
    s.close()


def test_the_zoom_decides_how_many_lines_the_strip_shows(traced):
    """
    Fewer pixels a line, more lines on the strip -- which is the only thing a
    zoom means here.
    """
    s = session_over(traced)
    coarse = s.overview.textmap(400, top_row=100, page_rows=10, px_per_line=8)
    fine = s.overview.textmap(400, top_row=100, page_rows=10, px_per_line=2)
    assert fine.lines > coarse.lines
    assert coarse.lines == 400 // 8
    assert fine.height == 400
    s.close()


def test_the_bar_is_as_long_as_the_line_and_starts_where_the_text_does(traced):
    """
    The two things a text map encodes: indentation and length. A stack frame is
    indented and long; the request lines around it are neither.
    """
    s = session_over(traced)
    row = trace_row(s)
    tmap = s.overview.textmap(400, top_row=row, page_rows=4, px_per_line=4)
    buf = render_textmap_rgba(tmap, WIDTH)
    bg = StripTheme().background

    frame = int(np.flatnonzero(tmap.cont)[1])     # an indented stack frame
    assert int(tmap.indent[frame]) == 4
    y = frame * tmap.px_per_line
    blank = int(tmap.indent[frame]) // TEXTMAP_CHARS_PER_PX
    assert tuple(buf[y, 0, 0:3]) == bg, "the indent is not drawn"
    assert tuple(buf[y, blank - 1, 0:3]) == bg
    assert tuple(buf[y, blank, 0:3]) != bg, "the bar starts at the text"

    bar = int(tmap.length[frame] - tmap.indent[frame]) // TEXTMAP_CHARS_PER_PX
    assert tuple(buf[y, blank + bar - 1, 0:3]) != bg
    assert tuple(buf[y, blank + bar, 0:3]) == bg, "the bar outran the line"
    s.close()


def test_a_trace_is_a_bright_head_over_a_dimmer_block(traced):
    """
    `CONT_MIX`: the trace belongs to the line above it, so it is one mark in
    two tones rather than fifteen separate errors.
    """
    s = session_over(traced)
    row = trace_row(s)
    tmap = s.overview.textmap(400, top_row=row, page_rows=4, px_per_line=4)
    buf = render_textmap_rgba(tmap, WIDTH)

    mine = np.flatnonzero(tmap.rows == row)
    head = tuple(buf[int(mine[0]) * 4, 0, 0:3])
    body = tuple(buf[int(mine[1]) * 4, 0, 0:3])
    error = _rgb(palette.SEVERITY_COLOURS[Severity.ERROR])
    assert head == error, "the head is the entry's own colour"
    assert body != head
    # Dimmer, not a different hue: between the background and the head.
    for b, h, g in zip(body, head, StripTheme().background, strict=True):
        assert min(g, h) <= b <= max(g, h)
    s.close()


def test_an_ordinary_line_is_legible_and_not_the_minimaps_dim_grey(traced):
    """
    On a text map the quiet classes *are* the text, so they are drawn in
    `StripTheme.text` rather than in `ORDINARY` -- see that field.
    """
    s = session_over(traced)
    tmap = s.overview.textmap(400, top_row=0, page_rows=4, px_per_line=4)
    buf = render_textmap_rgba(tmap, WIDTH)
    assert tuple(buf[0, 0, 0:3]) == StripTheme().text
    assert tuple(buf[0, 0, 0:3]) != ORDINARY
    s.close()


def test_a_click_maps_to_the_entry_the_line_belongs_to(traced):
    """
    Clicking the body of a stack trace means the trace, not a line number
    nobody can seek to.
    """
    s = session_over(traced)
    row = trace_row(s)
    tmap = s.overview.textmap(400, top_row=row, page_rows=4, px_per_line=4)
    mine = np.flatnonzero(tmap.rows == row)

    for line in (int(mine[0]), int(mine[-1])):
        for dy in range(tmap.px_per_line):
            assert tmap.row_at_pixel(line * tmap.px_per_line + dy) == row
    # And the box covers every line of it.
    assert tmap.pixel_of_row(row) == int(mine[0]) * tmap.px_per_line
    assert tmap.pixel_of_row(row, after=True) == \
        (int(mine[-1]) + 1) * tmap.px_per_line
    s.close()


def test_a_click_outside_the_map_is_clamped_rather_than_wrapped(traced):
    s = session_over(traced)
    tmap = s.overview.textmap(400, top_row=100, page_rows=4, px_per_line=4)
    assert tmap.row_at_pixel(-50) == tmap.top_row
    assert tmap.row_at_pixel(10_000) == tmap.bottom_row
    assert tmap.pixel_of_row(0) == 0
    assert tmap.pixel_of_row(10 ** 9) == tmap.height
    s.close()


def test_the_times_run_one_per_pixel_row_and_never_backwards(traced):
    """
    What the mark gutter and the find line are drawn against -- see
    `TextMap.times`. A run of equal values down the lines of one entry is
    correct: they were all written at the same instant.
    """
    s = session_over(traced)
    row = trace_row(s)
    tmap = s.overview.textmap(400, top_row=row, page_rows=4, px_per_line=4)
    assert tmap.times.size == tmap.height + 1
    assert (np.diff(tmap.times) >= 0).all()

    mine = np.flatnonzero(tmap.rows == row)
    span = tmap.times[int(mine[0]) * 4:(int(mine[-1]) + 1) * 4]
    assert len(set(span.tolist())) == 1, "one entry, one timestamp"
    s.close()


def test_a_short_log_leaves_the_rest_of_the_strip_blank(tmp_path):
    """
    A window that cannot fill the strip must not repeat its last line down it,
    and must not claim a height it has not drawn.
    """
    s = session_over(write_log(tmp_path / "tiny.log",
                               [(i, "INFO", f"line {i}") for i in range(3)]))
    tmap = s.overview.textmap(400, top_row=0, page_rows=1, px_per_line=4)
    assert tmap.lines == 3
    assert tmap.height == 12
    assert render_textmap_rgba(tmap, WIDTH).shape[0] == 12
    s.close()


def test_an_empty_session_is_an_empty_map_not_an_error():
    s = Session()
    tmap = s.overview.textmap(400, top_row=0, page_rows=1, px_per_line=4)
    assert tmap.lines == 0
    assert tmap.row_at_pixel(10) == 0
    buf = render_textmap_rgba(tmap, WIDTH)
    assert (buf[..., 0:3] == np.array(StripTheme().background)).all()


def test_the_fitted_strip_is_still_there_and_still_row_proportional(traced):
    """
    `strips.FIT` keeps the pre-M8a minimap, so nothing was lost by the change --
    see `Overview.minimap`.
    """
    s = session_over(traced)
    strip = s.overview.minimap(HEIGHT)
    assert strip.rows is not None
    assert int(strip.counts.sum()) == s.total_rows
    s.close()

"""
What `Session.rows` is allowed to touch -- the paint path's one hard rule.

`rows()` is called from `paintEvent` and is on NFR-5's 16 ms budget. For eight
milestones it read three `FileIndex` properties per row -- `severity`,
`is_multiline` and `ts_inferred` -- each of which masks the **whole** `flags`
array and then takes one element. A 48-row repaint therefore made 144 full
passes over every entry in the source, and the cost of drawing one screen was
proportional to how much log was open: 497 ms for a full viewport at 20.2 M
rows against a 16 ms frame, and 1.5x over budget for a single wheel step.

**This is asserted by shape rather than by duration, deliberately.** A timing
assertion would have to use a large corpus to be sensitive at all -- at
`bench_ui.py`'s 20,000-entry default the defect cost 51 us a row, inside the
run-to-run spread -- and a timing assertion that *is* sensitive is flaky on a
laptop under thermal load. The thing that was wrong was never a duration; it
was *which object got indexed*. So that is what is tested: the column
properties are made to raise, and `rows()` must still work.

The three properties are not themselves wrong. They are the right shape for
every other caller -- the histogram, the severity filter and both strips all
want the column -- which is exactly why this needs a test rather than a
comment: the natural way to write `rows()` is the slow one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from logweave.index.fileindex import FileIndex
from logweave.index.layouts import (
    FLAG_MULTILINE,
    FLAG_SEVERITY_MASK,
    FLAG_TS_INFERRED,
)
from logweave.session import Session

COLUMN_PROPERTIES = ("severity", "is_multiline", "ts_inferred", "used_fallback")


@pytest.fixture
def session(corpus: Path):
    s = Session()
    s.add_files(sorted((corpus / "basic").glob("*.log")))
    yield s
    s.close()


@pytest.fixture
def no_column_masks(monkeypatch):
    """
    Every whole-array `FileIndex` property raises instead of masking.

    Patched on the class, so it catches the access wherever in the row-building
    path it happens rather than only in `Session.rows` itself.
    """
    def boom(name):
        def fail(self):
            raise AssertionError(
                f"the paint path read FileIndex.{name}, which masks all "
                f"{self.flags.size} entries to produce one value. Read "
                f"`flags[entry]` once and mask the scalar instead.")
        return property(fail)

    for name in COLUMN_PROPERTIES:
        monkeypatch.setattr(FileIndex, name, boom(name))


def test_rows_never_masks_a_whole_flags_column(session, no_column_masks):
    """The defect, stated as the thing it broke: drawing a screenful."""
    rows = session.rows(0, 60)
    assert rows, "the corpus should hold more than a screenful"
    assert len(rows) == 60


def test_a_single_row_never_masks_a_whole_flags_column(session, no_column_masks):
    """
    The status bar asks for one row on every cursor move, and that was the
    worst case per row paid: 8.24 ms for one row at 20 M rows.
    """
    assert len(session.rows(0, 1)) == 1


def test_scalar_masking_agrees_with_the_column_properties(session):
    """
    `int((flags & 7)[i])` and `int(flags[i]) & 7` are the same number, and the
    fix is only safe because of it. Asserted against the properties the paint
    path no longer uses, over every row in the corpus, so a wrong mask or a
    swapped bit fails here rather than as a mis-coloured line someone notices.
    """
    for row in session.rows(0, session.total_rows):
        index = session.sources[row.source].index
        entry = row.entry
        assert row.severity == int(index.severity[entry])
        assert row.multiline == bool(index.is_multiline[entry])
        assert row.inferred == bool(index.ts_inferred[entry])


def test_the_masks_are_disjoint_and_the_severity_mask_covers_the_classes():
    """
    A guard on the constants rather than on the code that uses them: the fix
    reads one byte and splits it three ways, so an overlapping bit would make
    an inferred timestamp read as a severity.
    """
    assert FLAG_SEVERITY_MASK & FLAG_MULTILINE == 0
    assert FLAG_SEVERITY_MASK & FLAG_TS_INFERRED == 0
    assert FLAG_MULTILINE & FLAG_TS_INFERRED == 0
    # Eight severity classes (SPEC 10.2) have to fit in the mask.
    assert FLAG_SEVERITY_MASK >= 7

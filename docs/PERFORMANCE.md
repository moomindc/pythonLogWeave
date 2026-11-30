# LogWeave — Performance at scale

| | |
|---|---|
| **Status** | Measurement record |
| **Companions** | [`SPEC.md`](SPEC.md) §14 (the budgets and their analysis), [`JOURNAL.md`](JOURNAL.md) (per-milestone findings), [`BACKLOG.md`](BACKLOG.md) (what is still owed) |

What LogWeave actually does on hundreds of megabytes and on gigabytes,
measured rather than estimated. Every number here was taken on one machine --
a Windows 11 laptop -- and says so where that matters; a number from somebody
else's disk is not a number about this code.

This was the back half of `README.md` until 2026-11-29. It is here
because it is a record that grows, consulted when deciding what to optimise
next, and that is a different job from telling somebody how to run the thing.

---

## Performance on hundreds of megabytes, and on gigabytes

Everything below is **measured end to end on one set**, through the same
`Session` the window paints from — not projected from the kernel throughputs in
[`docs/SPEC.md` §14.1](SPEC.md). The kernels and the whole are different
questions, and this section exists because at this size the answers diverge.

**The set.** Eight files of 168 MB: **1.342 GB, 20,166,768 entries**, ~67 bytes
an entry, format `ymd_hms_dot_f`, every file covering the *same* 24 hours so
that every row interleaves with every other — the shape of one service tier
whose eight nodes all logged the same day. Windows 11, 12 cores, 34 GB, one
SSD, Python 3.14.5, NumPy 2.5.0.

**Reproduce it with one command** (fixed 2026-11-26 — see below):

```bash
python tools/gen_corpus.py --out D:/big --only perf \
    --perf 1280mb --perf-multi --perf-files 8 --perf-no-single
```

That writes `perf-1280mb/multi/part00..07.log`: eight files of 160 MiB,
1,342,177,280 bytes, ~20.17 M entries. The entry count sits 0.008% off the
20,166,768 recorded above and moves with `--seed`, because line lengths vary;
the byte total does not, because generation runs to a target. Expect a few
minutes and 1.4 GB of disk.

These figures used to come from `gen_corpus.gen_perf_file` driven by a
**throwaway script that was never committed**, so they were "repeatable in shape
but not by a single command" — the one measurement in the project that could not
be re-run, and, as it turned out, the one that found the worst defect. It was
nearly reproducible all along: `scenario_perf` already wrote `ymd_hms_dot_f` and
already anchored every file to the same 24 hours, which is the hard part and the
reason the set interleaves row for row instead of concatenating. What was
hardcoded was the file count (ten, where this measures eight) and a same-sized
`single.log` written beside the set, so asking for 1.342 GB in eight files meant
generating 2.7 GB and throwing half away. `--perf-files` and `--perf-no-single`
exist for that, and `tests/unit/test_harness.py` now asserts that the documented
flags and the quoted byte total agree — so the command and the figure cannot
drift apart silently.

Run-to-run variation of 15–20% is normal on a laptop under thermal load.

### Opening the set

| | Measured | Rate |
|---|---|---|
| Cold, single process | 21.3 s | 63.1 MB/s |
| **Cold, 8-worker pool** | **11.1 s** | **121.2 MB/s** |
| — the indexing alone, pooled | 8.3 s | **160.8 MB/s** (2.55× in-process) |
| — the session open on top | 2.7 s | maps the sidecars, builds the merge |
| **Warm reopen**, sidecars on disk | **2.6 s** | — |
| — of which the merge checkpoint build | **2.46 s** | **94% of it** |
| Sidecar cache written | 438.5 MB | **21.7 B/entry** |

Three things in that table are worth more than the headline.

**The pool is worth 1.92×, not 8×.** Eight files across eight workers index at
160.8 MB/s against 63.1 MB/s in one process — 2.55× on the indexing, diluted to
1.92× on the whole open by the session open that follows it. M0 projected
"~820 MB/s aggregate across 12 cores" from a single-core kernel measurement;
the real figure on eight real files is **160.8 MB/s**, a fifth of that. NFR-3's
≥100 MB/s aggregate is still met, but with 1.6× margin rather than M0's claimed
8×. The shortfall is memory bandwidth and one shared disk, which is the same
wall M2b hit at 2.21× on four files and does not move by scheduling differently.

**A single large file does not get the pool at all.** Chunks within one file are
indexed serially, because a chunk cannot be indexed without the carry state from
the one before it (SPEC §5.2). One 1.3 GB file therefore takes the ~21 s, not
the ~11 s. The pool helps *sets*, which is what this section is about, and a
single multi-gigabyte file is the case it cannot help.

**The sidecar costs 33% of the log here, and ~4% on a production log.** It is
`off` + `ts` + `flags` + `line_no` = 21 bytes an entry and nothing else, so its
size relative to the log is set entirely by mean entry length. At this corpus's
67 bytes that is a third; at a realistic 500 bytes it is about 4%. Budget disk
by *entry count*, never by gigabytes.

### Why the warm reopen is 2.6 s and not 7 ms — a correction to M2b

M2b measured a warm reopen at **6.6 ms per file, independent of size**, and
concluded that "the number of files matters while their size does not". That is
true, and it is only true of the half it measured: `open_index`, which is a
stat, a 64 KB hash and an `np.memmap`.

A **session** open does one more thing, on every open, warm or cold:
`Session._rebuild` constructs a `MergeIndex`, whose `__init__` calls
`build_checkpoints` — one pass over every timestamp in every source. That pass
is serial, and it is 94% of the warm reopen above. Measured against synthetic
timestamps over 8 sources, it is almost perfectly linear:

| Merged rows | Checkpoint build | Rate | Checkpoints held |
|---|---|---|---|
| 2 M | 0.24 s | 8.34 Mrow/s | 0.10 MB |
| 8 M | 0.97 s | 8.25 Mrow/s | 0.22 MB |
| 20 M | 2.43 s | 8.25 Mrow/s | 0.46 MB |
| 50 M | 6.06 s | 8.25 Mrow/s | 1.04 MB |
| 100 M | **12.3 s** | 8.13 Mrow/s | 2.02 MB |

So **NFR-4 — "re-open an already-indexed 10 GB set in under 2.0 s to fully
navigable" — is met or missed by entry count, not by bytes**, and M2b's "10 GB
in 10 files, 0.07 s" was the mapping without the merge:

- a 10 GB set of 500-byte entries is 20 M rows → **~2.5 s**, marginal;
- a 10 GB set of 67-byte entries is 150 M rows → **~18 s**, nine times over.

The design already anticipates the fix and does not yet apply it: SPEC §6.3
says the build is *embarrassingly parallel* — `time_to_row` gives an exact row
number for any time, so any time window can be built independently with exact
global row numbering — and estimates ~2 s for 100 M rows across 8 workers
against the 12.3 s measured serially. That parallel build is unbuilt. It is the
single highest-value piece of work for large sets, and it is the reason the
checkpoint memory claim (**2.02 MB for 100 M rows**, against 800 MB to
materialise the order — 396×, confirming SPEC §6.2's 409× at a different size)
is not the thing to celebrate here.

### Scrolling froze at this size, and it was three lines of `session.py`

This is the finding that matters most, and it was a **defect in shipped code,
not a design limit**. **Fixed on 2026-11-24**, with the measurements below kept
as written because the reasoning is the point — see *What the fix measures* at
the end of this section for the after figures, and `tests/unit/test_rowcost.py`
for the guard.

`Session.rows` assembles each row for the painter, and read three fields per
row:

```python
severity=int(ss.index.severity[ei]),
multiline=bool(ss.index.is_multiline[ei]),
inferred=bool(ss.index.ts_inferred[ei]),
```

Each of those three is a **property on `FileIndex` that masks the whole `flags`
array and then takes one element** — `self.flags & FLAG_SEVERITY_MASK`,
`(self.flags & FLAG_MULTILINE) != 0`, and so on. They are the right shape for
every other caller, which wants the column: the histogram, the severity filter,
the strips. On the paint path they mean a 48-row repaint makes **144 full passes
over every entry in the source**, so the cost of drawing one screen is
proportional to how much log is open.

Measured on the set above — 2,520,846 entries a file — through the same
`Session.rows` that `paintEvent` calls, at the damage-band sizes the view
actually asks for:

| Rows repainted | When | Shipped | Reading `flags[ei]` once | Budget |
|---|---|---|---|---|
| 1 | status bar, every cursor move | **8.24 ms** | 0.021 ms | — |
| 3 | one wheel step (M3 blits the rest) | **24.8 ms** | 0.033 ms | 16 ms |
| 48 | a seek, a resize, a filter change | **396 ms** | 0.196 ms | 16 ms |
| 60 | a full viewport | **497 ms** | 0.227 ms | 16 ms |

A wheel step is **1.5× over** the 60 fps budget and a full repaint is **25×**
over it. The corrected column is the same method reading `int(ss.index.flags[ei])`
once per row and masking the scalar — behaviour-identical, since
`int((flags & 7)[i])` and `int(flags[i]) & 7` are the same number — and it is
**2,188× faster** on a 60-row paint.

**Why neither benchmark harness saw it, and it is not the reason you would
guess.** `tools/bench.py` measures `MergeIndex.rows`, which returns the merged
`(source, entry, ts)` arrays and never touches `flags` at all; it reports
**49 µs** for 60 rows and is right about what it measures. `tools/bench_ui.py`
*does* paint through a real view over a real `Session`, so it calls the offending
code on every frame — but its corpus is `--entries 20_000` by default, where the
three passes cost **51 µs a row**, or 2.5 ms of a 48-row repaint. That is ~18% of
M3's measured 13.6 ms full repaint: not noise, but not a flag either, and it
lands in a harness whose whole purpose is to attribute frame time to *glyphs*.
Being linear in the file, it then grows out of all proportion:

| Entries in the source | Per row | Per 48-row repaint |
|---|---|---|
| 20,000 (`bench_ui.py` default) | 51 µs | 2.5 ms |
| 250,000 | 0.50 ms | 23.9 ms |
| 2,520,846 (this set) | 8.11 ms | 389 ms |
| 25,000,000 | 79.6 ms | 3.8 s |

So the defect is near-invisible at every size the suite and both harnesses use,
and needs a *large* file and the *real* `Session` together to show itself —
which is the gap this section was written to close.
`python tools/bench_ui.py --entries 2000000` would have found it.

**Closed 2026-11-26.** `bench_ui.py` now defaults to `--entries 500_000`, where
this table's rate puts a reintroduction at 1.0–1.6 ms a row against the ~180 µs
baseline the harness measures — six to nine times it, so it fails a run instead
of hiding in one. The run costs 62 s rather than 26 s, which is the whole price.
More importantly every run now prints its own sensitivity, because the failure
was never the number 20,000: it was that nothing *said* the benchmark could not
see this class of defect, so a green bench read as a clean bill of health. Below
200,000 entries it now says so outright. The guard that is actually cheap and
sensitive remains `tests/unit/test_rowcost.py`, which asserts the shape of the
access rather than its duration.

Getting that sensitivity line right needed two goes, and the error is worth
recording next to the table that caught it. The first version anchored its
arithmetic on **20.2 M** — the merged row count at the top of this section — and
printed *8 µs a row* at 20,000 entries, against the **51 µs** measured in the
table above. The cost scales with the entries in **one source**, 2.5 M here, not
with merged rows, and `--entries` sets exactly that; anchoring on the wrong one
understates it eightfold and makes the rise look sub-linear when across these
four rows it is a steady 2.0–3.2 µs a row per thousand entries. A derived number
printed beside a measured one is how that got caught within minutes.

The other signature is in the table above: a cold random jump and a smooth
scroll cost **the same**. The merge engine makes a scroll 56× cheaper than a
jump (block cache, SPEC §6.2, 98.5% hit rate); when both land at ~0.5 s, the
merge is not what you are waiting for.

#### What the fix measures

Measured after the change on a freshly generated single file, through the same
`Session.rows` that `paintEvent` calls, median of 20 reads at scattered start
rows. The **before** column is the same script against the same file with the
three property reads put back, so the two columns differ by nothing but those
three lines:

| Rows repainted | Before | After | Budget |
|---|---|---|---|
| 1 | 1.678 ms | **0.016 ms** | — |
| 3 | 5.112 ms | **0.019 ms** | 16 ms |
| 48 | 61.242 ms | **0.244 ms** | 16 ms |
| 60 | 60.883 ms | **0.215 ms** | 16 ms |

*500,000 entries, 41.8 MB.* **251× on a 48-row repaint**, and a full viewport
goes from 3.8× over the frame budget to 1.4% of it. The figure is smaller than
the 2,188× above because the file is 5× smaller — which is the whole point of
the defect, and the next table is the proof that it is gone:

| Entries in the source | 60-row paint, after |
|---|---|
| 500,000 (41.8 MB) | 0.215 ms |
| 2,000,000 (168.7 MB) | **0.263 ms** |

Four times the file for 22% more time, where the defective path would have cost
four times as much — so the term that was linear in the file is gone, and what
is left is the cache and row locality. `tests/unit/test_rowcost.py` guards it
by shape rather than by duration: a `FileIndex` whose column properties raise on
use must still serve `rows()`. A timing assertion sensitive enough to catch this
at a size the suite can afford would be flaky, and the thing that was wrong was
never a duration — it was which object got indexed.

### What is genuinely fast at this size

All of these are as-shipped and go nowhere near the defect above. The row
figures use the corrected paint path, so that they describe the engine rather
than the bug.

| Operation | 1.342 GB / 20.2 M rows | Budget |
|---|---|---|
| Seek to an arbitrary timestamp | **37.5 µs** | NFR-6: 50 ms |
| 60 rows while scrolling | **0.227 ms** | NFR-5: 16 ms |
| 60 rows after a random jump | **0.231 ms** | NFR-5: 16 ms |
| Timeline strip, 1200 px, cold | **1.8 ms** | — |
| Minimap, 800 px, cold | 37.1 ms | — |
| Minimap, 800 px, memoised | **0.042 ms** | NFR-5: 16 ms |
| Resident memory, idle | **232 MB** working set, 410 MB commit | NFR-7: 500 MB |

Memory is worth a note, because the obvious number is the misleading one. A
*working set* on Windows counts memory-mapped file pages, so it reads 1.8 GB
right after a cold index and 2.2 GB at peak — those are reclaimable sidecar and
log pages, not the application's own memory. **Private commit** is the figure
NFR-7 is about: **410 MB idle**, rising to 484 MB after a scan that touches
every byte of all eight files. Under the 500 MB budget, with little room spare.

### Search

| Query over 1.342 GB | Time | Rate | Hits |
|---|---|---|---|
| Literal, case-sensitive, no match | **0.64 s** | **2100 MB/s** | 0 |
| Literal, any case, no match | 2.94 s | 456 MB/s | 0 |
| Literal, case-sensitive | 3.54 s | 379 MB/s | 200,349 |
| Literal, any case | 4.19 s | 321 MB/s | 200,349 |
| Regex `slow query took \d+ms` | 2.42 s | 555 MB/s | 200,542 |

NFR-10 allows 5 s for a literal over 10 GB and is met **only** on the scan:
2100 MB/s out of the mapping is 4.8 s for 10 GB, which is the `mmap.find`
margin M7 measured and the reason `FileSource.find` answers out of its mapping
rather than over copied chunks.

What this set adds is that **the scan stops being the cost as soon as there are
hits**. 200,349 hits in 1.342 GB — one row in a hundred — takes the same search
from 0.64 s to 3.54 s: 2.9 s of collecting, deduplicating against entry
boundaries and assembling `(source, entry)` pairs, against 0.64 s of finding.
A search for something *rare* is bounded by NFR-10's scan rate; a search for
`ERROR` in a log full of errors is bounded by how many answers it has to build.
Partial results land every 120 ms either way, so the count is moving from the
first fifth of a second and the bar is usable throughout — which is what makes
the 4 s acceptable rather than the 4 s being fast.

Case-insensitivity costs 4.6× on an unmatched scan (2100 → 456 MB/s), being one
extra `bytes.lower()` pass over every chunk. That is still **5.2×** better than
`re.IGNORECASE` on the same corpus, which M7 measured at 88 MB/s, and is why the
fold exists at all.

### Filters

| Filter over 20.17 M rows | Tier | Apply | Kept | First paint | Clear |
|---|---|---|---|---|---|
| Two of eight sources | 1 | **74 ms** | 5,033,708 (25%) | 1.22 ms | 0.01 ms |
| Time window | 1 | **291 ms** | 5,049,528 (25%) | 6.69 ms | 0.21 ms |
| ERROR + CRITICAL only | 1 | **336 ms** | 1,408,791 (7%) | 6.51 ms | 0.24 ms |
| Hide TRACE and DEBUG | 1 | **523 ms** | 15,877,201 (79%) | 7.37 ms | 0.26 ms |
| Text contains `pool` | 2 | **8.83 s** | 3,261,162 (16%) | 6.05 ms | 0.25 ms |

Three things this confirms and one it adds.

**NFR-9 is crossed earlier than M7 thought — at ~20 M rows, not ~45 M.** M7
measured `derive_checkpoints` alone and projected the 500 ms budget holding to
about 45 M rows. Measured through `filters.apply`, which is what a click calls,
the commonest real filter — hide DEBUG, which keeps nearly everything — is
**523 ms at 20.17 M rows**, already marginally over. The difference is
everything `apply` does around the derivation: a keep-mask pass per source, the
per-source histograms the strips re-aggregate from, and assembling the result.
The budget is missed by 5%, so this sharpens M7's number rather than
contradicting it — but §14.2 item 7 should be costed against `apply`, not
against `derive_checkpoints`.

Selectivity still barely matters (74 ms to 523 ms tracks source count, not kept
fraction), which is `derive_checkpoints` doing exactly its job: the filtered
order is a subsequence of the unfiltered one, so the parent's checkpoints
transfer by arithmetic instead of being re-merged.

**Clearing a filter is free** — 0.01 to 0.26 ms, because the unfiltered merge
was kept rather than rebuilt (FR-45). That is the difference between a filter
you experiment with and one you think twice about.

A **tier-2 text filter reads every byte**, and 8.83 s is that read, not the
filtering. It publishes every 120 ms and is usable while it runs, with the
direction of its incompleteness stated: an unfinished *include* shows too few
rows and gains them, an unfinished *exclude* shows too many and loses them.

A filtered merge's rows cost **6–7 ms** per 60 against 0.23 ms unfiltered — the
derived checkpoints and the keep masks, paid per block replay. Still a third of
a frame, but a 29× difference worth knowing before blaming the file size.

### Marking a highlight rule on the strips is the one opt-in that scales badly

One case-insensitive literal rule (`severity:fatal`), marked on the strips
across the whole set: **32.4 s at 41 MB/s.**

That is not a regression; it is SPEC §10.1's measured cost arriving at scale. A
strip mark answers "where in the *whole* merged stream are the hits", so it has
to read every byte of every source, and `re` has no DFA — 439 MB/s for one
case-sensitive literal, 41 MB/s once it is case-insensitive, 0.39 MB/s for the
full 30-branch default ruleset. Which is why `on_strips` is **off by default on
every shipped rule** and is a per-rule flag rather than a global switch: on this
set, marking the default ruleset would be close to an hour. Mark one or two
rules you are hunting, not a palette.

### Summary, and what to fix first

At hundreds of megabytes a file and gigabytes a set, the engine is doing what it
was designed to do — seeks in microseconds, rows in fractions of a millisecond,
410 MB of private memory over 20 M rows, checkpoints 396× smaller than the order
they stand in for — and three things stand between that and a window that feels
right:

1. ~~**The paint-path defect** above. Three lines, 2,188× on a full viewport,
   and the only one of the three that is a bug rather than a budget.~~
   **FIXED 2026-11-24** (`tests/unit/test_rowcost.py`). Until it was fixed,
   scrolling a set this size was not usable, and no other number in this
   section was what a reader experienced.
2. ~~**The serial checkpoint build**, 12.3 s per 100 M rows on every open.~~
   **BUILT 2026-11-24** (SPEC §6.3). A time partition across threads:
   **3.3×**, and a warm reopen of 8 files / 12.0 M rows went **1554.9 ms →
   473.8 ms**, which moves NFR-4's crossing point from about 15M rows to about
   50M. Not §6.3's estimated ~7.5× — the ceiling is memory bandwidth, the same
   one SPEC §5.3 met for indexing.
3. **Within-file index parallelism** (SPEC §5.2), without which one
   multi-gigabyte file indexes at one-core speed however many cores are idle.

Item 3 is recorded in SPEC §5.2 as "the honest limit of M2b" but is not in
§14.2 as work, and is now the only one of the three left. Item 1 was in neither
document, because it was found while writing this section — which is why the remaining
work now has one: [`docs/BACKLOG.md`](BACKLOG.md), the ordered plan to
v1.0 across all three documents.

---

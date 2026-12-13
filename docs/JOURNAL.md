# LogWeave — Build journal

| | |
|---|---|
| **Status** | Append-only record: one entry per milestone, plus what using the application has found since |
| **Companions** | [`PRD.md`](PRD.md) (what and why), [`SPEC.md`](SPEC.md) (how), [`BACKLOG.md`](BACKLOG.md) (what is still owed), [`PERFORMANCE.md`](PERFORMANCE.md) (numbers at scale) |

What each milestone delivered, and **what building it found** -- the
measurements that contradicted the design, the defects that looked like
working code, and the spec claims that did not survive contact with a
profiler. Entries are written when the milestone lands and then left alone;
where a later milestone proved one wrong, the correction is recorded in the
later entry rather than by editing the earlier one.

**Why this file exists.** All of it lived in `README.md` until
2026-11-29, by which point the build diary was 1,545 of that file's 2,769
lines -- so somebody arriving at the repository met fourteen milestone
post-mortems before they met the install instructions, and phase 2 was
nowhere in it at all. The content is unchanged; M0 to M9 below is the same
text, moved.

The habit it records is worth stating once: **a milestone is not done when it
works, it is done when what it taught has been written down.** Several of
these entries are mostly corrections to SPEC, and that is the point of them.

---

## M0 — what it delivers and what it found

M0 deliberately builds the measuring instruments before the thing being measured.
PRD risk **R1** was that Python cannot reach NFR-3's ≥100 MB/s indexing
throughput, and **D8** forbids writing native code until a benchmark proves it
necessary. M0 answers that question.

### Verdict: no native code needed

Measured on a 2019 Coffee Lake laptop (Python 3.14.5, NumPy 2.5.0), 64MB chunk,
~1M lines:

| Stage | Throughput | Note |
|---|---|---|
| Line splitting | ~640 MB/s | `frombuffer` + `flatnonzero` |
| Timestamp extraction (vectorised) | ~149 MB/s | SPEC §4.4 column arithmetic |
| Severity, fixed offset | ~320 MB/s | vectorised |
| **Full index pipeline** | **~98 MB/s single-core** | **~820 MB/s projected across 12 cores** |
| NFR-3 (≥100 MB/s aggregate) | **PASS**, ~8× margin | |

For comparison, on the same data:

| Approach | Throughput |
|---|---|
| Vectorised columns (ours) | **149 MB/s** |
| Per-line compiled regex | 14 MB/s |
| `datetime.strptime` per line (what logmerger does) | 3.2 MB/s |

A 1GB log indexes in ~10s on one core, ~1.5s across the pool.

### Three findings that changed the spec

**1. A regex severity scan over every byte would have sunk the project.** The
initial pipeline measured **7.4 MB/s** — 14× under budget — with 7.8 of 8.6
seconds inside one `re.finditer` over the chunk. Classifying severity at a
*detected fixed byte offset*, the same trick the timestamp fast path uses, took it
to 320 MB/s (44×) and the whole pipeline to 98 MB/s. The regex fallback remains
for formats whose level position varies, but it measures 62 MB/s even aggregate,
i.e. **below NFR-3** — so the fast path is load-bearing, not an optimisation.

**2. The overview strips were re-deriving data on every repaint.** Re-running
`cumsum` over a 1M-bucket histogram cost **8.3ms per repaint** — half a 60fps
frame (NFR-5). Prefix-summing once per append and leaving the repaint as a diff
took it to **74µs**, a 110× reduction.

**3. Extraction was memory-bound, not compute-bound.** Building the `(n, 26)`
gather index as `int64` is 208MB at 1M lines. Per-column gathers with a reused
scratch index, one unsigned comparison per digit instead of two, pairwise digit
combination in 1-byte lanes, and a constant-date fast path that calls
`days_from_civil` once per chunk rather than once per line took extraction from
97 to 149 MB/s.

All three are now in [`docs/SPEC.md`](SPEC.md) with the measurements attached.

### The checkpointed merge holds up

SPEC §6.2 claims the merge order never needs materialising. Measured: checkpoints
cost **0.0196 MB per million rows** against **8 MB/million** to materialise —
**409× smaller**. Seeking to an arbitrary timestamp is **~27µs** against NFR-6's
50ms budget. Building checkpoints runs at 7.7M rows/s single-threaded, and the
work is embarrassingly parallel.

---

## M1 — what it delivers and what it found

A headless engine that reads a log file and tells you, for every entry, exactly
when it happened. All 15 catalogue formats, verified entry by entry against the
corpus manifest — not just timestamps but **line numbers and byte offsets too**,
because a test that checks only timestamps passes with completely broken copy
attribution.

### Risk R4 is retired: the engine checks itself

R4 was "auto-detection silently picks a wrong format and mis-orders a file". The
word that matters is *silently* — it parses, the timestamps look plausible, and
the file is simply in the wrong order. A test suite catches that only for the
formats somebody thought to test.

So the check is in the engine, not just the tests. Detection measures a format's
real byte positions from a sample, synthesises a vectorised layout, and then
**proves that layout against an independently written per-line regex parser on
the same sample**, discarding it on any disagreement. Two parsers written
differently agreeing is evidence; one clever parser nobody checks is a
liability. A file that fails the check still opens — it just takes the slow,
correct path.

### Layouts are measured, not declared

A format's regex says what *may* appear; a file says what *does*. `\d{1,9}`
fractional digits means the field width is not knowable from the pattern, so it
is measured. One generic kernel is then driven by the result, which is why
adding a format costs a regex and no new code — and why an Apache access log,
whose timestamp sits after a variable-length IP address, still runs vectorised.

### The logmerger New Year bug, fixed

syslog writes no year; strace writes no date. logmerger infers *forwards* from
the file's creation time, which dates every December line of a file spanning New
Year with January's year — eleven months in the future, scattered to the far end
of the merged view. LogWeave anchors at the **tail**, from `mtime`, and walks
backwards. A rollover is only believed on a jump of six months (or twelve
hours), so two entries logged a little out of order can't shift a whole year.

### Three bugs found by building it

- **In the contract I wrote myself.** Rotation detection compared file-head
  hashes taken over different prefix lengths, so *every append to any log under
  64 KB* read as a truncate-and-rewrite — a full re-index of every young log,
  forever.
- **A units bug at the mtime boundary.** `st_mtime` is a UTC epoch; everything
  inside the engine is naive local (D1). syslog passed by luck and would have
  mis-yeared at New Year. The parameter is now called `mtime_wall_us`.
- **The corpus was never reproducible.** `hash(str)` is salted per process, so
  `--seed` reproduced nothing. Now byte-identical across hash seeds.

Measured throughput is in [`docs/SPEC.md` §14.1](SPEC.md). The gate now
benchmarks the shipped modules, keeping the M0 prototypes as reference rows so
the cost of the shipped kernel's generality stays visible instead of becoming
the new normal.

---

## M3 — what it delivers and what it found

A window you drag log files onto. Merged, time-ordered, severity-coloured, with a
source lane per file, a source dock, keyboard navigation, and copy with
`file:line` attribution. The engine layers stay Qt-free and a CI job installs no
Qt to prove it.

### Scrolling is 16× under budget; a seek is not

Full numbers in [`docs/SPEC.md` §14.1b](SPEC.md).

| Operation | Measured | Budget |
|---|---|---|
| Scroll step, 3 rows | **0.97 ms** | 16 ms |
| Scroll step, 3 rows of long lines | **1.27 ms** | 16 ms |
| Full repaint, 48 rows | 13.6 ms | 16 ms |
| Full repaint, 48 rows of long lines | **18.5 ms** | 16 ms — **over** |

Scrolling is cheap because of two choices. The view **blits the viewport** and
repaints only the band Qt reports as damaged, so a three-row wheel step paints
three rows rather than a screenful. And the message is **sliced to the visible
character window** before being drawn, which makes paint cost depend on window
width instead of line length: a 4000-character stack trace measured **61 ms** a
frame drawn whole against **5.6 ms** sliced. Stack traces and SQL are ordinary log
content, so that was a 4× budget miss on real data, not a theoretical one.

A full repaint — a seek, a resize, a filter change, never a scroll — is still over
budget on long lines, and that is recorded rather than smoothed over. The cost is
Qt's raster text path at ~1.8 µs a glyph and no tuning touches it: hinting,
antialiasing, image format and font all measured as noise or worse, and drawing a
row in **one** `drawText` call instead of two changed nothing, which proves the
cost is per glyph rather than per call. The fix is a fixed-pitch glyph atlas,
scoped in §14.2 item 4 — possibly without native code.

### Two measurement traps, both flattering

Both produced *better* numbers than the truth, which is the dangerous direction.

- **Qt's offscreen platform has no font database.** Every family resolves empty,
  `fixedPitch()` is False, every glyph measures 13×13. Text timings taken there
  were out by roughly 2×. The paint bench now opens a real window, parked
  off-screen.
- **`resize()` on a never-shown widget does not reach the viewport.** The row
  count came back as 28 at every window height while the frame time still grew —
  the benchmark was dividing real work by a fictional row count.

### Three bugs found by building it

- **The last rows of a huge file were unreachable.** The scrollbar maximum was
  floored by the row-space scale, so you could scroll to within seven rows of the
  end of an eight-billion-row merge and no further. Found by a test that asked for
  the plain user-facing property — is the last row reachable — across the scale
  boundary.
- **Hiding a source un-hid itself.** Visibility was derived from `follow`, which
  is about tailing, so every merge rebuild silently showed everything again.
  They are now separate attributes.
- **Copy mangled multi-line entries.** Each row was emitted as one line, so a
  stack trace interleaved annotations with Java frames. The spec already said
  what to do; the implementation hadn't.

### One thing deliberately pulled forward

Copy with attribution belongs to M7, and M3 implements the `annotated` preset
anyway: a log viewer you cannot copy a line out of is not a usable build, and
attribution was an explicit requirement from the start. It lives at layer 4, so
M7 extends it rather than replacing it.

---

## M2b — what it delivers and what it found

Reopening a log you have already indexed costs a memory map and nothing else, a
drop no longer freezes the window, and the saved indexes have a size, a cap and
a button to delete them.

### Reopening is 122× faster, and the size of the file stops mattering

On a 104.9MB, 1,580,073-entry log:

| | Measured | Budget |
|---|---|---|
| First index (cold, one process) | 3.91 s, 26.8 MB/s | — |
| Warm reopen, steady state | **6.6 ms** | — |
| 10 GB set, warm, in 10 files | **0.07 s** | NFR-4: 2.0 s |
| 10 GB set, warm, in 100 files | **0.66 s** | NFR-4: 2.0 s |
| Sidecar on disk | 33.2 MB, **21.0 bytes/entry** | — |

A warm reopen is a stat, a 64 KB hash and an `np.memmap`. Every one of those is
per *file*; none is per byte. That is why the NFR-4 budget is met with two
orders of magnitude to spare, and why the number of files matters while their
size does not.

21.0 bytes/entry is exactly `off` (8) + `ts` (8) + `flags` (1) + `line_no` (4),
so what the cache costs relative to the log depends entirely on mean entry
length: 32% of this corpus, whose entries average 66 bytes, and around 4% of a
production log averaging 500.

### Parallel indexing: 2.21×, not 4×

Four 104.9MB files, four workers on twelve cores: **27.9 MB/s in process,
61.7 MB/s pooled.** The shortfall against a notional 4× is memory bandwidth and
one shared disk, not scheduling, and it is recorded rather than tuned around.

Chunks *within* a file are still indexed serially, because a chunk cannot be
indexed without the carry state from the one before it — the open multi-line
entry, the inferred year, the rollover count. A single multi-gigabyte file
therefore still indexes at one-core speed. That is the honest limit of M2b, and
it is not what NFR-5 is about: the window stays responsive because the work is
in another process, not because it is spread across cores.

### The window stays usable because the session stays single-threaded

The obvious implementation — run `Session.add_files` on a worker thread — is a
data race on every array the view paints from. So the work is split instead of
moved: the worker only guarantees **a sidecar exists** for each path, sharing no
object with the window and returning a few hundred bytes of summary, and the GUI
thread then opens the same files as cache hits at ~7 ms each. Progress and a
cancel live in the status bar rather than a modal, so the window answers
throughout. A second drop while indexing is queued, not raced: two pools on one
machine fight for the same disk and finish later than either alone.

### Four bugs found by building it

- **Every *second* append quietly became a full re-index.** The splice that
  joins a cached prefix to a freshly indexed tail dropped `layout_json`, so the
  sidecar written from a spliced index carried no layout, so the next append
  could not rebuild the detection it needed. One append always worked; two in a
  row did not. Found by a test that appends three times and demands each result
  be byte-identical to a full re-index.
- **The append path could never fire for a file under 64 KB.** The head digest
  covered a fixed 64 KB window, which for a small file is the whole of it, so
  appending a line looked exactly like log rotation. The hash is now compared
  over the length that was recorded — which is the case of a young log being
  tailed, the one that matters most.
- **A superseded sidecar would not delete on Windows.** Size and mtime are in
  the filename, so a growing log earns a new sidecar on each reopen and the old
  one is pruned — except that the prune fails silently while the old sidecar is
  still mapped. A log revisited a few times left a near-full-size cache entry
  per visit. The mappings are now released once the prefix has been spliced.
- **The test suite was getting cache hits from previous runs.** Tests wrote
  real sidecars into the user's own cache directory, so a later test could be
  served by an earlier one's leftovers and the miss path silently stopped being
  tested. Every test now gets its own empty cache root.

### What a worker may not do

`prepare` is an optimisation that runs in other processes on someone else's
machine, where pools break, sandboxes forbid spawning and files vanish between
the stat and the read. Every one of those comes back as a missed speedup, never
a log the user cannot see: the session opens the same path straight afterwards
and reports any real error against the file it belongs to. `BrokenProcessPool`
is a `RuntimeError` rather than an `OSError`, which the obvious `except OSError`
would miss — and it is what happens when antivirus or an OOM killer takes a
worker.

---

## M4 — what it delivers and what it found

Highlighting (FR-30, FR-31), the alias and line-number columns (FR-29, FR-29a),
a configurable lane width (FR-28), a user-settable and remembered text size
(FR-38), and copy in two modes (D9, FR-46a).

The rule engine is in `logweave/highlight/`, which is **Qt-free and enforced as
such** — it is the fifth layer `tests/test_architecture.py` checks, although
SPEC §1 numbers it with the UI. The rules decide that a run of text is "error
red"; only the view knows what a `QColor` is. That split is what lets the whole
engine be tested headlessly, and what will let the same rules drive the HTML
export (FR-47) without the exporter importing a widget toolkit.

### Highlighting is free on ordinary lines and costs ~3 ms on stack traces

`python tools/bench_ui.py`, Cascadia Mono 10pt, 48 visible rows, four runs.
**These figures are the ones taken after bug 6 below** — everything measured
before it was drawn in a proportional 9pt UI face and is not comparable.

| Case | Rules off | Rules on | Delta | Spans a row |
|---|---|---|---|---|
| Ordinary lines | 10.85 ms | 10.94 ms | **+0.09 ms** | 0 |
| Long lines | 17.63 ms | 18.12 ms | **+0.46 ms** | 0 |
| Exception spans | 20.09 ms | 23.14 ms | **+3.09 ms** | 6 |

The ordinary-lines delta is **smaller than the run-to-run spread**, which was
−0.12 ms to +0.11 ms across the four runs — so the honest statement is that
highlighting an ordinary log is not measurable here, not that it costs 0.09 ms.

The scroll step — the number that actually decides whether the window feels
right — is **1.48 ms at worst, 11× under the 16 ms budget**, because a wheel
step still repaints three rows rather than a screenful.

**The exception-spans full repaint is over budget at 23.1 ms, and the honest
reading is that highlighting is not why.** It was already 20.1 ms with every
rule off. That is M3's measured breach — Qt's raster text at ~1.8 µs a glyph on
a full repaint of long lines (SPEC §14.1b) — and it dominates. A full repaint is
a seek or a resize, never a scroll. The fix is still SPEC §14.2 item 4, the glyph
atlas, which this makes slightly more urgent without changing what it is.

### The span cost was 4× larger before two changes

The first working version drew the whole line, then drew each styled span over
the top. It was correct, and it cost **four times** what the shipped version
does on the span-heavy case. Two changes closed it:

| Change | Span-heavy frame |
|---|---|
| Draw the line, then overdraw each span | +10.60 ms |
| Draw each character exactly once, as segments | +4.02 ms |
| …skip the background pass when no span has a background, and set the pen and font only when they change | **+2.56 ms** |

Those three absolute figures were taken **before** the painter-font fix, so they
are in the wrong face and only the ratios between them carry over; the shipped
version re-measures at +3.09 ms. Rerunning the two superseded implementations to
restate them in the right font would mean reimplementing both, which is not
worth it for a number whose conclusion does not change.

Overdrawing was the big one, and it is the same lesson as M3: the cost is per
*glyph*. Painting a 200-character line with six spans over it drew roughly 240
glyphs where 200 were needed. Cutting the row into runs that cover the visible
window exactly once draws 200.

### One regex, one pass — and what that forbids

All the enabled rules compile into one alternation with generated group names, so
a row is scanned once however many rules there are, and the styled result is
memoised by text (1024 rows). Per-rule case sensitivity rides along as a scoped
inline flag, `(?i:...)`, rather than a second pattern.

The consequence is a real limitation and it is worth stating plainly:
**`finditer` over one alternation returns non-overlapping matches, so a span
nested inside another span cannot both match.** Whichever alternative matches at
the earliest position consumes the text, and there is no second pass to recover
the inner one. Two passes would be the fix, and two passes is the cost this
design exists to avoid, so `tests/unit/test_highlight.py` asserts the behaviour
rather than wishing it away.

That makes *which* alternative wins at a given position the whole of overlap
resolution, so the alternatives are emitted in `(-priority, list order)` order at
compile time. SPEC §10.1 said "overlaps resolve by priority, then by rule
order", and before this they resolved by rule order alone — `priority` was being
read for the line-scope winner and ignored for spans.

### Five bugs found by building it

1. **The line-scope winner sentinel compared backwards.** The "nothing has won
   yet" value was `(-(1<<30), 1<<30)` where the comparison wanted
   `(1<<30, 1<<30)`, so no rule ever beat it and no row was ever styled by a line
   rule. The tests that would have caught it were the ones asserting a
   *particular* rule won, not that any did.
2. **The built-in severity rules contributed nothing to the index.** They were
   regexes, for the word boundary; the vectorised index-time classifier (SPEC
   §10.3) compares fixed byte columns and skips regexes by necessity. So the
   paint was right and the minimap would have been uncoloured. Fixed by giving a
   rule a `word_boundary` flag, so the shipped severity rules stay literals and
   still do not match `DEBUGGER` or `INFORMATIONAL`.
3. **A rename edited the row's entry count.** `QListWidgetItem` keeps
   `DisplayRole` and `EditRole` in the same place, so double-clicking "app 504"
   handed all of that to the editor and whatever was left behind became the name.
   A `QStyledItemDelegate` is the supported way to separate them.
4. **The lane-width menu could not select the shipped width.** It offered 4, 6,
   8, 10 and 12 px against a default of 7, so nothing was ticked when the window
   opened and the default was unreachable from the menu. Found by a test
   asserting that exactly one item is ticked; the menu now offers every width in
   the range.
5. **The alias algorithm grew every name to full depth** chasing two paths it
   could never separate. The same file opened twice never distinguishes however
   deep you look, so `app` and `app` became `var/log/app` and `var/log/app~2`,
   widening the column for every other source to no purpose. It now takes the
   shallowest depth that tells as many of them apart as any depth can, and falls
   back to a numeric suffix for the genuinely indistinguishable. A name the user
   has typed is never recomputed, but it does take part in deciding how much of
   the path the automatic ones need to show.

### Two more found in use, which the tests could not see

Both reported after the suite was green, and worth recording because of *why* it
was green.

6. **The merged view was drawing in the wrong font entirely.** A `QPainter`
   constructed on a widget does not inherit that widget's font — it starts at
   the application default, a 9pt proportional UI face on Windows. So every
   message was drawn proportionally while every width in `paintEvent` was
   computed from the monospace metrics, and a zoom grew the row height and the
   character cell without changing a single glyph. That last part is how it
   surfaced: *"ctrl + just makes the gaps around the text bigger but the font
   size does not increase."*

   There was a second half. A scroll area's viewport inherits the font when it
   is created and then stops — with a style sheet on the window, Qt treats the
   viewport's font as its own and later propagation is ignored — so
   `self.setFont()` reached nothing that paints. Both are now explicit.

   **The GUI suite could not have caught this**, and that is the lesson rather
   than an excuse. The offscreen platform has no font database: every family
   resolves empty and every glyph is 13×13 whatever the point size, which is
   exactly why §14.1b moved all text measurement to `tools/bench_ui.py` and a
   real window. The fix is tested by spying on the painter — asserting it is
   handed a font at the current point size before anything is drawn — which
   works on any backend, and the ink was verified against the real font stack
   separately: painted width now tracks `len(text) × char_w` to within 2% at
   10, 16 and 24pt, having been invariant before.

7. **The line-number column was built on the right**, beside the alias, because
   both were specified together as things that say where a row came from. They
   are not the same kind of thing: the alias answers *which file*, the line
   number is a coordinate within the row, and it belongs at the start of it
   where an editor gutter puts it. Moved to the left, before the timestamp.

   Every test still passed after the move, which is the tell: they asserted the
   column took width *from the message*, true on either side. They now assert
   the side.

### Preferences, and keeping the real registry out of it

Text size, lane width, the two columns, the timestamp column and which rule sets
are on persist through `QSettings`. Everything read back is clamped or
intersected with what exists: a hand-edited store cannot produce a 900-point
font, and a rule set removed in a later version cannot come back as a name
nothing answers to.

`QSettings` never fails — it quietly returns whatever somebody else put there —
so the GUI suite points it at a temporary ini file per test. Without that, a test
could be handed a font size left behind by the last run, and *running the tests
would change the application's appearance for the person who ran them*. It is the
same failure the sidecar cache had at M2b, in a place that is easier to miss.

---

## M5 — what it delivers and what it found

Both overview strips (D4, FR-32, FR-33), either collapsible and remembered
(FR-34), fed by one density histogram built during indexing and cached in the
sidecar (SPEC §8.1).

The two strips answer different questions and neither can answer the other's,
which is the whole argument for shipping both:

- The **minimap** is row-proportional — a scrollbar you can read. Every pixel
  covers the same share of the merged rows, so dragging it moves linearly
  through the stream, and it draws a box where the viewport currently is.
- The **timeline** is time-proportional. An idle hour is an inch of blank
  strip and a burst is a dense band. That is the one thing a row axis cannot
  show: there are no rows in a gap to draw the gap with.

Both are drawn from the same `uint32[buckets, 8]` of entries per time bucket
per severity class. The second strip costs one extra array of H times, no
second data structure and no second indexing pass — which is how risk R3, "two
minimap render paths become the frame-budget bottleneck", was meant to be
contained. It is contained, but not where the spec was looking.

### The strips are 4× under budget, and the cost was never the aggregation

`python tools/bench.py` and `python tools/bench_ui.py`, same machine and method
as M3 and M4. Strips measured at 844 px, which is what a 1080p screen allows.

| What | Cost | Against |
|---|---|---|
| Build the histogram | 38.2 M entries/s | ~3% of the indexing budget |
| Build the prefix sum | 3.24 ms | once per index or append |
| Range-sum one strip, 800 px | **83 µs** | SPEC §8's claim, confirmed |
| **Repaint both strips (a scroll)** | **0.63 ms** | **26× under** a 16 ms frame |
| **Re-aggregate both (a resize)** | **3.85 ms** | **4× under** |
| Histogram in memory, 64 MB chunk | 4.67 MB | "a few MB a source" |

SPEC §8 spent its care on the aggregation — the prefix sum exists so that a
repaint never re-runs a `cumsum`. That part was right, and the aggregation is
0.15 ms. But the first working version of the strips cost **5.65 ms each**, and
all of it was *after* the aggregation, in the code that turns counts into
pixels. Two strips at 11.3 ms left 4.7 ms of a frame for the view beside them.
R3 came in through a door the spec was not watching.

Two changes took it to 0.84 ms:

- **A pixel row is nine contiguous runs** — eight severity classes and the
  background — so `np.repeat` builds the whole row-major class map in one
  call. What it replaced ran eight broadcast comparisons over the entire
  buffer to work out which class owned each pixel: 1.2 ms for an answer
  already implicit in the widths it had just computed.
- **`np.take(..., out=buf)` writes colours straight into the destination.**
  Indexing a three-channel *view* of the RGBA buffer instead allocates the
  result and copies it across a stride of four: 1.5 ms for a slicing
  convenience.

Same lesson as M3's glyph cost and M4's span cost, from a third direction: in
this application the data structure is never what costs, the per-pixel work at
the end of it is.

### Two numbers in SPEC §8 were wrong, in opposite directions

**§8.1 asked for a million buckets and claimed "a few MB per source" in the
same paragraph.** Those are not compatible. A million buckets is 32 MB of
counts plus 64 MB of prefix sum — 96 MB a source, 770 MB across eight, against
NFR-7's 500 MB for the whole application. The cap is now 65,536, which costs
4.67 MB on a 64 MB chunk and loses nothing: the buckets exist to be aggregated
onto pixels, and 65,536 is 32× the height of a 2000-pixel strip. The resolution
being paid for could not be seen on any display.

**§8.3 asked for too few lookups, not too many.** It said a minimap pixel's row
boundaries are converted to times by "`row_to_time` on each boundary (a
checkpoint lookup)". Checkpoints sit 4096 rows apart, so a strip pixel only
contains one once the merge is over ~3.3M rows. Below that, the times between
them are interpolated at a constant rate — and a log with a genuine idle gap
*inside* one checkpoint block has that gap smeared across the rows around it.
Built that way, a 7000-row merge drew ten blank minimap pixels in the middle
and piled a thousand rows into the last one: an idle period that did not exist,
beside a burst that did not either.

The fix is a **fixed-size row-to-time anchor table**: 4096 anchors spread
evenly over the merged rows, read out of the merge window while
`build_checkpoints` already has it in hand. Fixed is the point — 32 KB whatever
the merge's size, where one anchor per *n* rows would be 64 MB at the row
ceiling. Against an 800-pixel strip every pixel holds about five anchors, and
for any merge under 4096 rows the stride is one and the table is exact.

### Four bugs found by building it

1. **`Signal(int)` is a 32-bit C++ int.** A `wall_us` is around 1.8×10¹⁵, six
   orders of magnitude past it. Every click on the timeline truncated the
   timestamp and seeked to row 0. The only symptom was a `RuntimeWarning` on
   stderr that a release build does not print — the seek simply did nothing,
   repeatably, in a way that reads like a geometry mistake.

   SPEC §9.1 already makes this exact argument about row numbers and
   `QModelIndex.row()`, which is why the view paints from an int64 row index.
   The argument had not been carried across to the signals, and
   `currentRowChanged` had the same latent defect waiting at the row ceiling.
   Both are now `Signal("qlonglong")`.

2. **A menu built before the window is shown reads `isVisible()` False** for a
   child that is perfectly visible — `setVisible(True)` does not make a widget
   visible until its ancestors are mapped. So both strips were drawn on screen
   and ticked *off* in the View menu from the moment the window opened. This is
   the M4 lane-width trap in a new place: a menu built from one source of truth
   and a widget set from another. `isVisibleTo(self)` asks the question that is
   actually being asked.

3. **The strip reported 6,996 of 7,000 rows.** A pixel's range is a half-open
   run of buckets `[lo, hi)`, and the last edge is placed at the last entry's
   own timestamp — which lands *inside* the bucket holding it, excluding that
   bucket. Four rows missing in seven thousand is invisible on a strip. It was
   caught by a test that summed the counts, which is now the first test in the
   file.

4. **The pixel buffer must outlive the `QImage` over it.** A `QImage` built on
   a buffer does not copy it and does not own it. Letting the NumPy array fall
   out of scope leaves the image pointing at freed memory — wrong pixels most
   of the time, an access violation the rest, and neither reproducible.

### Screenshot comparisons, without the screenshots

SPEC §15 asked for "a small set of screenshot comparisons" for the strips. They
are tested on their **exact pixels** instead, and that part of the suite runs in
the engine CI job with no Qt installed at all — because `session/overview.py`
renders a strip into an RGBA buffer with NumPy and `ui/strips.py` only blits it.

So a test asserts that a single ERROR among ten thousand INFO lines is visible,
at a known pixel, in the palette's error colour. By proportion that error is a
hundredth of a pixel wide; finding it is the one thing a user scans an overview
for, so any class with entries at all is guaranteed two pixels, funded by the
widest class *below* it so that severity order survives the pressure. A
similarity score against a reference image would have called that noise.

---

## M6 — what it delivers and what it found

Follow mode. Files that are still being written to keep arriving in the merged
view, in the right place, while they are rotated, truncated and deleted
underneath it (FR-21 to FR-26, NFR-8, NFR-20). Risk R5 — rotation handling
being harder than it looks — is retired.

**Turn it on with Ctrl+Shift+F**, or View ▸ Follow New Lines. Scroll up and it pauses
and counts what you missed; `End` or the counter puts you back on the tail.

To watch it work, leave the generator running in a second terminal:

```bash
python tools/make_test_logs.py                     # make the files
python -m logweave C:/temp/logweave-logs           # open them, Ctrl+Shift+F
python tools/make_test_logs.py --tail              # in another terminal
```

`--tail` appends in bursts, rotates a file every minute, and will truncate one
in place if asked (`--truncate-every 30`). All three are things rotation
handling is written against and none can be arranged by hand at the right
moment.

### A tick is 19 ms against a 200 ms budget

NFR-8 allows 200 ms from a line being written to it being on screen. The budget
has two halves and both are now measured.

**Noticing** costs one `os.stat` per source, at **12 µs**. Eight sources are
**134 µs a pass**, which at a 150 ms poll interval is **0.09% of one core**.

**Doing** is the other ~19 ms, and almost all of the work was making each piece
incremental. Every row below is the incremental cost against the full rebuild it
replaces, on a 2,003,000-row merge over 8 sources:

| | Rebuild | Incremental | |
|---|---|---|---|
| density histogram | 54 ms | **49.7 µs** | **1090× cheaper** |
| merge checkpoints | 274 ms | **0.72 ms** | **381× cheaper** |
| checkpoints, writer 30 s behind | 274 ms | **2.3 ms** | 121× cheaper |
| index splice | — | 13 ms | still O(entries) |
| strips re-aggregate | — | 3.85 ms | unchanged from M5 |

Both rebuild figures miss FR-21's 200 ms on their own at 10 M rows, which is the
size at which people actually tail things. The one term that still scales with
how much log is open is the index splice, and that is now the top of the list in
SPEC §14.2 rather than a surprise waiting in it.

### The spec wanted four watching mechanisms; one was enough

SPEC §7.4 specified `ReadDirectoryChangesW` for local files, polling for UNC,
`inotify`/`FSEvents` elsewhere, and a fallback poller — four mechanisms, three
platform-specific, before a single appended line had ever reached the view. The
premise was that polling fast enough to meet NFR-8 would cost too much.

At 0.09% of a core it does not. One portable poller at 150 ms meets NFR-8 on
local files, works on the shares where notifications cannot be trusted anyway,
and has no Windows-only failure modes. `ReadDirectoryChangesW` is no longer
planned, and §7.4 now says so with the number attached.

Two details the spec did not have, both of which matter:

- **The probe is `os.stat`, not an open.** `path_identity()` opens the file, and
  a log held exclusively by its writer refuses that open — so polling it that way
  would report a live source gone every 150 ms. A stat reads directory metadata
  and opens nothing, which also makes the watcher structurally incapable of
  breaking NFR-20.
- **The watcher does no work.** Its callback records a source id and returns.
  Everything else happens on the thread that owns the session, because a
  background thread re-indexing a source the UI is painting from is the one
  mistake here that corrupts rather than merely delays.

### Rewriting §6.4: one rule produces both paths

The spec described a fast path (append after the last checkpoint) and a slow
path (rebuild the affected windows) as separate algorithms, plus a two-second
pending tail buffer to keep ordinary writer lag out of the slow one.

There is only one rule. Let `t` be the earliest appended timestamp; every row
before the last checkpoint with `cp_ts < t` has a timestamp below `t`, so no
appended entry can sort before it, and the merge resumes from there. For a
normal tail that is the last checkpoint — the fast path, arrived at rather than
special-cased. For a writer whose clock is behind it is further back, and the
cost rises in proportion to how far out of order it is. Two implementations
would have meant two copies of the commit rule, and a copy that drifted would
produce a merge whose order depended on whether you had followed the file or
reopened it.

The pending buffer is not built and is not wanted: the "slow path" it existed to
avoid costs 2.3 ms, so holding every line back by two seconds would trade a
measured millisecond for a visible delay on every line.

### Four bugs found by building it, each of which looked fine

**The rotation that was read as an append.** SPEC §7.2's table lists "size grew"
and "the path resolves to a different file" as separate rows, and
`detect_change` tested them in the order written. A writer that appends its last
lines and *then* rotates satisfies both in the same poll — so the rotation was
never noticed, and for a `copytruncate`-style writer, whose old handle keeps
growing, never noticed at all. The path is now checked before the size, which
loses nothing because a rotation's prescribed action is to read the open handle
to EOF first anyway.

**The half-written line that came back as two rows.** §7.3's partial-line rule
was half-honoured: the line splitter never opens an entry on an unterminated
line, but `build_index` records its extent as the size it was given. So a file
ending mid-line indexes 103 bytes of which 32 are half a line, the last entry's
range swallows the fragment, and when the writer finishes the line its
*remainder* becomes an entry of its own. The row appears twice — once stuck to
its predecessor, once as its own tail. `index/appending.py` now finds the last
terminator and stops there; the leftover bytes stay in the file and are read on
the next tick.

**The follow that worked except that no row ever appeared.** An append produces
a *new* `FileIndex` — the arrays are concatenated — and assigning it to the
session's source left the merge still reading the old object. Everything
reported success: the tick ran, the index grew, the engine said it had added
five rows, and the view showed exactly what it had before. `Session.replace_index`
moves both references together.

**The earliest appended entry, read from the wrong array.** The appended entries
are entry indices `[seen, n)`, which is a slice of the index's raw timestamps
but *not* of the merge's sorted view. In a file that was not time-ordered, a
backdated append shifts every sorted position after it, so reading the tail of
the sorted array reports a timestamp far too high — and the merge resumes long
after the point the new entry belonged. Only visible on an out-of-order file,
and silently wrong on exactly the files that need it most.

### NFR-20, measured in both directions

"Never prevent rotation of a log file" is the kind of requirement that is easy
to believe you have met. The measurements:

| Operation by the writer | With our mapping held | Unmapped |
|---|---|---|
| append | works | works |
| rename away | works | works |
| delete | works | works |
| `ReplaceFileW` over the path | works | works |
| truncating reopen (`open(path, "w")`) | **fails** | works |
| `MoveFileEx` replace over the path | fails | fails |

The truncating reopen is what `logging.FileHandler(mode="w")` does when an
application restarts, and Windows refuses it against a mapped file with
ERROR_USER_MAPPED_FILE. A source held mapped while being followed therefore
makes its own writer's rotation fail. So a followed source **gives up its
mapping**: reads become positional, a 60-row paint goes from 43 µs to 660 µs —
15× worse, and still 4% of a 16 ms frame. The mapping is kept for the initial
index, which is the pass that actually reads the whole file.

The last row is not ours. `MoveFileEx` with `MOVEFILE_REPLACE_EXISTING` fails
against a destination held open by *any* reader — a plain `open(path, "rb")`
blocks it identically, and the test asserts that side by side with ours.
`ReplaceFileW` is the API Windows provides for that swap and it succeeds.

### What FR-23 can and cannot have

"Rotation and truncation handled without losing already-read history":

- **Rotation** — complete. The renamed file still exists and our handle still
  serves it, so the old source is frozen, stays fully readable, and the path's
  new occupant opens beside it as a separate source. Both are renamed outright
  (`svc (rotated)` and `svc`) because they share an origin path and the
  shortest-unique alias rule would otherwise produce `svc` and `svc~2`, leaving
  you to guess which was yesterday's.
- **Deletion** — complete. Same handle, same bytes, only the name is gone. The
  source is marked stale, keeps everything it had, and stops being polled.
- **Truncation in place** — **not achievable, and not faked.** The bytes are
  gone from the disk. There is one accidental way to keep them — a live `mmap`
  keeps truncated pages readable — and taking it means holding the mapping that
  breaks the writer, per the table above. Breaking a writer to keep a scrollback
  is the wrong trade. The source is re-read from zero into a new generation and
  the status bar says what happened.

### The follow tests never sleep

A suite that waits on a 150 ms interval is slow when it passes and intermittent
when it fails, which is the worst available combination for the one feature
whose job is to happen on its own. So `tests/unit/test_follow.py` owns a
`Poller` with an hour-long interval and steps it with `poll_once`, and
`MainWindow` takes a poller as a constructor argument so the GUI tests do the
same. Every assertion is about what the engine did, not about whether enough
time had passed.

The standard of correctness throughout is **a cold session over the same
bytes**: a file that was tailed and a file opened afterwards must give identical
rows, identical line numbers and identical histograms. Anything less means the
log you read depends on when you opened it.

## M6a — what it delivers and what it found

A settings screen, the highlight-rule editor that FR-31 has been owed since M4,
and the one thing the rules could not previously say: **where** a colour should
appear. Brought forward from M8 because it started with a question about the
minimap that turned out to have a real defect behind it.

**Edit ▸ Settings (Ctrl+,)** — *Appearance* gathers the View menu's preferences,
*Highlighting* owns the rule sets and your own rules. **View ▸ Highlighting ▸
Edit Rules** goes straight to the second tab.

### The minimap really was right-justified

The severity bands were drawn in ascending class order, 0 to 7. Class 0 is "no
level word on this line", which in most real logs is most of the lines, and it
is deliberately dimmed to just above the background so it reads as ordinary
traffic. Drawn first, it took the left edge; WARNING, ERROR and CRITICAL were
pushed out against the right, at an *x* that moved from pixel row to pixel row
as the unclassified share moved.

So the strip was a wide dark band with the only colours worth looking for as a
fringe along the far edge, and finding them meant following a ragged boundary
across sixty-four pixels. Every pixel was correct and the picture was close to
useless.

The bands now descend from the left, and three things fall out of that:

- a mark is always in the same column, so scanning for errors is reading one
  column rather than tracking an edge;
- `top_severity` — which is what the tooltip reports — is now by construction
  the class at `x=0`, so the picture and the words cannot disagree;
- the band that gets overdrawn by the viewport box and the separator rule is the
  widest and least informative one, instead of the most important one.

Nothing about the proportions changed. Only the order they are laid down in.

### Which made the overlay plan wrong

`overlay_marks` had been written at M5 with a sentence of justification: marks go
at the left edge, over whatever is beneath, *because a hit hidden by a dense band
is a hit the user cannot find*. That was right while the left edge was the dim
unclassified band. It is wrong now that the left edge is where CRITICAL and ERROR
live — a user's rule drawn there would hide one thing a reader is scanning for in
order to show another.

So a marked rule gets a **reserved column on the right**, three pixels wide, and
the bands are rendered that much narrower rather than painted over: a marked rule
costs the map three pixels of width instead of three pixels of information. The
gutter is capped at a third of the strip, past which the columns narrow instead —
degrading the thing that was added rather than the thing it was added to.

### `re` has no DFA, and SPEC §10.1 quietly assumed otherwise

§10.1's design is one named group per rule in a **single alternation**, so that
"a line is scanned once however many rules there are". For painting that is
right, and M4 measured highlighting as not detectable on ordinary lines.

What it implies — that rule count is free — is not true. Python's `re` is a
backtracking engine with no DFA, so an alternation is tried branch by branch at
every position. Measured on the shipped corpus:

| Pattern | Throughput | 64 MB set |
|---|---|---|
| one case-sensitive literal | **439 MB/s** | 0.1 s |
| one case-insensitive literal | **40.7 MB/s** | 1.6 s |
| three rules, one alternation | 6.9 MB/s | 9.3 s |
| five rules, one alternation | 3.8 MB/s | 16.6 s |
| **five rules, five separate passes** | **8.6 MB/s** | 7.4 s |
| the full shipped ruleset (30 branches) | **0.39 MB/s** | **166 s** |

The absolute numbers move 20–30% between runs on a laptop under thermal load —
the harness says so in its own header — so it is the ratios that matter, and
those are stable. At forty-eight visible rows of a hundred and twenty
characters, none of this is detectable. Over every byte of every open file, the
last row is most of three minutes. Two decisions come straight off the table:

- **The scan runs one rule at a time**, which is 2.2× faster than compiling them
  together and scales predictably instead of falling off a cliff. That is the
  exact opposite of the right answer for painting, and both arrangements now
  exist in the codebase for the measured reason rather than by habit.
- **Marking is opt-in per rule.** The flag reads like a display preference and is
  really a cost control. Nobody waits three minutes for an overview, and nobody
  needs to: marking the two or three patterns you are hunting for is a second and
  a half.

A third thing worth knowing and not worth acting on: one literal loses 11× to
case-insensitivity, because `re`'s fast substring path goes with it. A rule that
has to match `Timeout` and `timeout` is the normal case, and 40.7 MB/s is well
inside what a background job absorbs.

### The scan sees more than the view, on purpose

A `MarkLayer` is a sorted array of merged timestamps — not rows, because a row
number moves when a source is toggled or a followed file appends in the middle,
and a wall time does not. Both strips already work in merged time, so drawing a
layer is two `searchsorted`s per strip and costs the same whether ten thousand
rows are open or ten million.

It scans raw bytes, because the index addresses bytes: a match offset goes
straight into `searchsorted(off, …)` to find its entry, and there is no loop over
entries and no decode anywhere in it. Three deliberate differences from what the
view does:

| | The view | The scan |
|---|---|---|
| how much of an entry | the first physical line | all of it |
| what `^` anchors to | the start of what is drawn | a line of the file |
| matches past 2048 bytes in | not scanned | not marked either |

The first two are the useful way round. A collapsed row draws one line, so the
view cannot colour an `OutOfMemoryError` on the fourth line of a stack trace —
and telling you that entry is there is the whole job of a strip. And in the view
`^` anchors to the start of what is being drawn, which *moves* when the timestamp
column trims a duplicate; a mark whose position depended on a column being shown
would be a mark nobody could trust. The third goes the other way deliberately: a
strip pointing at rows the view then draws plain would be worse than no strip.

A UTF-16 source is **reported rather than scanned**. Its bytes are not a
byte-oriented encoding of the pattern, and scanning them anyway would find
nothing while looking as though it had looked. This is the only place in the
engine that has ever had to care — everything else treats a file as bytes and
decodes on demand.

### Four defects, each of which looked fine

**A rule you switched off came back on.** The rule store omits any field at its
default, which keeps the JSON small and lets a later version change a default
without every old rule pinning the previous one. The first version omitted
anything *falsy* instead — and `enabled` is the one field here whose default is
`True`, so `enabled: false` was written as nothing at all and read back as `true`.
Switch a rule off, restart, and it is on again, with the tick in the list
agreeing with the file and both disagreeing with what you did.

**The lane-width menu could never be put back in step.** The settings dialog has
to re-tick the View menu after Apply, since the two are doors to one state. The
lane-width actions carried no width — the handler closed over it instead — so the
sync compared `None` to a number for all nine of them and silently did nothing.
The same bug class SPEC §9.1 already records twice from M5.

**A hit on the very last row was dropped.** A strip's pixel edges are
`linspace(first, last, H + 1)`, so the final edge sits exactly *on* the last
entry's timestamp and a half-open range excludes it. §8.2 has a paragraph about
this exact off-by-one, written when `_aggregate` reported 6,996 of 7,000 rows and
looked right; the mark layer reproduced it independently a milestone later. One
missing mark in thousands is indistinguishable from a correct strip, which is why
there is now a test that puts the needle in the last row on purpose.

**The rule form's advice only appeared after an unrelated keystroke.** Two of its
warnings are about fields that cannot make a rule invalid — that a regex cannot
set a severity class (SPEC §10.3: the index-time classifier compares fixed byte
columns and has no way to run one), and that marking scans every open file. Those
two controls were not wired to the revalidation, so picking a severity showed
nothing until you also touched the name or the pattern.

### The tests open no modal dialogs

`RuleDialog` and `QColorDialog` both block until dismissed, so a test that
clicked **Add** would hang rather than fail — the same category of problem as a
follow test that sleeps, and the same answer. `HighlightPage` exposes `add_rule`
and `replace_rule` beside the `add`/`edit_selected` that the buttons call, and
`ColourButton.set_colour` is the API rather than its click handler. Every
assertion is about what the dialog settled, never about a dialog being dismissed.

## M7 — what it delivers and what it found

Finding things. A find bar that searches every open file as you type, a filter
bar that takes rows away and says how many, the navigation keys that get you to
the next error or the next line of *this* file, a time range you can drag on the
timeline, six copy formats, and an export that streams a 41-million-row view to
disk without ever holding more than two thousand rows.

| Key | What it does |
|---|---|
| **Ctrl+F** | Find — incremental, literal or regex, case-sensitive on request |
| **F3** / **Shift+F3** | Next / previous match (wraps) |
| **Ctrl+Shift+L** | Filter: severity, source, time window, contains, does not contain |
| **Ctrl+Shift+K** | Clear the filter |
| **Ctrl+G** | Go to timestamp — a whole time, a time of day, or `+5m` |
| **F8** / **Shift+F8** | Next / previous ERROR or worse (**Ctrl+F8** for WARNING or worse) |
| **Alt+Down** / **Alt+Up** | Next / previous row from the file the cursor is on |
| **Ctrl+E** | Export the view, or just the selection |
| **Edit ▸ Copy As** | Annotated, as displayed, plain, Markdown table, CSV |
| drag on the timeline | Set the time filter to what you dragged over (a click still seeks) |

**Following moved to Ctrl+Shift+F.** Ctrl+F is the find key in every other
application a log reader has open, and someone who presses it expecting a search
box and instead gets the view dragged to the tail has lost their place in
exchange for something they did not ask for.

### Three of the spec's claims did not survive a profiler

**Case-insensitive search is a different algorithm, not a flag.** §11.1 said "a
compiled regex, or a cased-variant Aho-Corasick for long patterns". A compiled
regex with `IGNORECASE` scans at **88 MB/s** against **1318 MB/s** for the same
literal read the same way: the flag gives up `re`'s fast substring path and
compares character by character. On NFR-10's 10 GB set that is 1.9 minutes
rather than 7.8 seconds. Folding the chunk with `bytes.lower()` and searching
for a pre-folded needle costs one extra pass over the bytes and gets 6.8x of it
back. The Aho-Corasick automaton was never needed: there is one needle, not a
set. The price is that the fold is ASCII-only, which is written down where
someone will meet it rather than in a release note.

**A literal has to be searched in place.** Reading 4 MB chunks and calling
`bytes.find` is 1318 MB/s — 7.8 seconds on 10 GB, against NFR-10's five. Asking
the memory mapping directly (`mmap.find`, no copy at all) is 2257 MB/s and 4.5
seconds. So `LogSource.find` exists as an interface method with a
read-and-search default, `FileSource` overrides it to answer out of its mapping,
and the 1.7x *is* the margin. Four threads were measured at 1937 MB/s against
one thread's 2257 — `mmap.find` holds the GIL — so the scan stays
single-threaded per source and the second core would need processes to help.

**A hit cannot be a row number.** §11.1 said hits are "recorded as merged row
indices in a growable array". A row index is not a property of a hit: it moves
when a source is switched off (FR-9), when a filter is applied (FR-45), and when
a followed file appends in the middle (SPEC §6.4). So a hit is stored as the
`(source, entry)` pair it really is, and its row is **derived** on demand — k
vectorised `searchsorted`s — and re-derived whenever the merge changes. That is
also what makes a hit in a hidden source cheap to bring back: showing the file
again re-derives a row for it without reading a byte.

### NFR-9 was half-costed, and still is not met at 100M rows

§11.2 said a filtered `MergeIndex` is "simply one built over masked cursor
arrays… a handful of vectorised passes — this is what meets NFR-9 (< 500 ms)".
The masks are indeed a handful of passes. What the sentence left out is that the
filtered merge then has to **build its checkpoint table**, and that is a full
k-way merge of every row it kept.

The filtered merged order is a *subsequence* of the unfiltered one — the same
entries under the same sort key, with some removed — so every checkpoint of the
parent is also a cut through the filtered order. All that changes is the
arithmetic: each cursor becomes the kept entries before that cut, and the row
becomes the sum of the cursors. `MergeIndex.derive_checkpoints` does that, and a
property test holds the derived table against a from-scratch build over twelve
seeds of random masks, ties and skews — because a merge whose order depended on
how it was built would be the worst defect this design can have.

Measured over eight sources, charged against the *parent's* rows so both
arrangements answer for the same job:

| Rows | Derive, 10% kept | Derive, 90% kept | Rebuild, 10% | Rebuild, 90% |
|---|---|---|---|---|
| 2M | 28 ms | 29 ms | 32 ms | 248 ms |
| 8M | 89 ms | 89 ms | 135 ms | 992 ms |
| 32M | 324 ms | 330 ms | 547 ms | 3973 ms |
| 100M (projected) | **1.0 s** | **1.0 s** | 1.7 s | 12.4 s |

Deriving does not care how much the filter keeps; rebuilding cares enormously,
and the commonest real filter — "hide DEBUG" — keeps nearly everything. That is
where the rebuild is 12x worse, which is the case the original text implicitly
priced at nothing.

And **NFR-9's 500 ms holds to about 45M rows, not to 100M**, where a toggle is
about a second. The remaining cost is two passes over one-byte-per-entry keep
masks. Removing them means ranking the predicate instead of a materialised mask,
which is a bigger change than it sounds and buys nothing at the sizes anyone is
reading today. It is in SPEC §14.2 as item 7, with the measurement, rather than
rounded down to a pass.

### Four defects that looked like working code

**`ranks_sorted` was wrong by whatever the tail contained.** `Selection` answers
"how many kept entries are before this position" for a whole array of positions
at once, with `np.add.reduceat` over the keep mask. `reduceat` treats its last
index as "from here to the end of the array", so the final segment ran to the end
of the mask instead of stopping at the last position asked about — every rank
past the first was inflated by the kept entries in the tail. It only shows up
when the positions do not happen to end at the array's end, which is to say in
production and not in the first test.

**A match on row 0 was unreachable.** `nav.next_row` clamped its starting row
into `[0, total]` and then searched strictly forward. With a floor of 0, "find
the next error from the top of the file" skipped an error *on* row 0 — which is
exactly where the first error lives in a log from a service that failed at
startup. The floor is -1, and the reason is a comment in the code and a test with
the needle on row 0.

**"3 of 18" counted rows the view could not reach.** `Hits.locate` derives a row
for every hit. For a hit in a source that is switched off, or on a row a filter
removed, there is no row to derive — and the first version gave it one anyway, so
stepping through the hits visited rows that merely happened to take their place.
Now an unreachable hit gets no row, stays in the `(source, entry)` arrays so it
comes back for free, and is counted as `hidden`: the bar says `12 (6 hidden)`
because "of 18" has to mean eighteen places this view can actually take you.

**An invalid regex was reported only when a scan finished.** The find bar's label
was refreshed from the scan result. An invalid regex never produces one, so the
complaint never arrived: the box sat there looking like a search that had found
nothing. It now refreshes on every keystroke, which is also what stops a stale
count describing a term you have already changed.

### Colouring everything is colouring nothing

Reported after M7 was called done, and the fix is worth recording because the
first attempt at it was half a fix. The shipped rules coloured all eight
severity classes, so in a healthy log — almost nothing but INFO — every row was
coloured, and a view in which everything is coloured is one in which nothing
stands out.

The default now stops at WARNING. The quiet classes keep their rules and their
`severity`, so the severity filter, the jump-to-next-error keys and the band
proportions on the strips are untouched; what stops is the paint. The syslog set
ships `<0>`–`<4>` and drops `<5>`–`<7>` outright rather than shipping them
uncoloured, because a syslog rule is a regex and so cannot carry a severity — an
uncoloured one would do nothing at all while still costing a branch in the one
regex every row is scanned with.

**The half fix is the interesting part.** Dimming the message text left the
minimap still drawing INFO in saturated blue, because the strips derive their
bands from the palette directly. The floor was a constant in
`highlight/builtins.py`, and `session/overview.py` cannot read it — `highlight`
imports `session.palette`, so a constant on that side can only reach the strips
by inverting the dependency. It now lives in the palette as `COLOUR_FROM`, where
all three surfaces that colour by severity read it: the message text, the
severity mark in the gutter, and the bands. A floor that disagreed between them
would have been worse than no floor at all.

The gutter mark went quiet with the minimap deliberately: it is the per-row form
of a minimap band, so the two have to agree. It is still *drawn* for those rows,
in the strips' own ordinary-traffic grey, so "this line states its level" is
still visible — it just stops shouting. The message text falls back to the
ordinary foreground rather than that grey, because a message is read, not
scanned, and dimming most of a file would make it look disabled.

### Export is on the UI thread on purpose

Reading rows means `session.rows()`, which mutates the decoded-text LRU and the
merge's block cache. A find or a mark scan is safe on a worker thread precisely
because it touches neither — it reads the index arrays and the raw bytes and
writes nothing back. An export cannot be, so it is a generator that yields after
every 2000 rows, driven by a zero-delay `QTimer`: the event loop runs between
batches, the window stays scrollable and cancellable, and there is not a single
lock anywhere in it. A cancelled export leaves the part-written file on disk,
because deleting what you asked for is not the exporter's decision.

### Two of the fixes were in the test harness

**A destroyed window was emptying the clipboard — in the middle of a later
test.** Two copy tests passed alone and failed in the suite, with the *second*
clipboard write in the process reading back as empty. `deleteLater` only posts
the destruction, and these tests rarely run an event loop, so a window dropped by
one test was being destroyed somewhere inside the next one — and on Windows,
destroying the window that owns the clipboard empties it. An autouse fixture now
drains deferred deletions at the end of each test. It had been failing at HEAD
before M7 began; nothing in the application was wrong.

**A second clipboard write in one test needs an event-loop turn.** Taking
clipboard ownership again sends the previous owner — this same process — a
`WM_DESTROYCLIPBOARD`, which arrives as a posted message and drops the data Qt is
holding. The application always has an event loop, so only a test can see it;
`copied_text` is the helper that pumps one, with the explanation attached.

**Both of these were superseded at M9**, and the second one was wrong — pumping
is not enough, because the mechanism above destroys the data rather than delaying
it. The tests no longer touch the system clipboard at all. The full account,
including the two further fixes that also failed, is under
[M9](#m9--what-it-delivers-and-what-it-found).

## M8 — what it delivers and what it found

Coming back to the same investigation tomorrow. A profile that remembers which
files, under what names, in what colours, with which filter and which
bookmarks, and resolves its globs again against whatever rotated overnight; the
timestamp column made configurable, including the two relative modes that make a
stall visible; and the recent lists and file association that make a profile
something you double-click.

| Key | What it does |
|---|---|
| **Ctrl+Shift+O** | Open a profile |
| **Ctrl+S** / **Ctrl+Shift+S** | Save this session as a profile / as a new one |
| **Ctrl+F2** | Bookmark this row, or clear it |
| **F2** / **Shift+F2** | Next / previous bookmark (no wrap) |
| **Ctrl+Shift+F2** | Clear every bookmark |
| **Ctrl+Shift+Z** | Make this row the zero point for elapsed time |
| **View ▸ Timestamps** | Clock time, elapsed, or delta from the previous row |
| **File ▸ Recent Logs / Recent Profiles** | The last ten of each |
| **Search ▸ Saved Filters** | The filters the open profile carries |

**FR-35 came in with it, unscheduled, because it had to.** The profile schema
and FR-49's list of what a profile saves both name a timestamp format, and
there was no such thing to name: the column had been a fixed
`%Y-%m-%d %H:%M:%S.%f` since M3. Building the profile first would have meant
writing a key for a feature that did not exist.

### Delta is the mode that pays for the other two

Clock time with a chosen pattern is the obvious half of FR-35 and the least
interesting. The reason to do the work is the other two: **elapsed** from a row
you pick, and **delta** from the row above.

A forty-second stall between two log lines is invisible in clock time. The
timestamps differ in the seconds field and nothing about the row says that one
of these gaps is forty times the others. As a number in its own column it is
the first thing you see.

Two decisions in that column are worth recording. **Its leading groups are
blanked rather than zero-filled** — `4.512` and `1:02:33.004` line up on the
right, and a long gap announces itself by starting further left, where
`00:00:04.512` would hide it in a wall of zeros. And **it widens rather than
truncating**: the first version sized the column from the log's span and then
silently printed 83 seconds as `23.456789`, which is a wrong number that looks
like a right one. The width is now a floor, not a cap.

The absolute time of the current row stays in the status bar in both relative
modes, because "+12.318" is not something you can paste into a ticket.

### The date half of a timestamp is rendered once a day

A configurable format is rendered per visible row per frame, so the first
version — build a dict of fields, run the pattern over it — cost **15.6 µs a
row**, which is worse than `datetime.strftime`, the thing it exists to beat.

Consecutive log rows are nearly always on the same day, and a pattern's date
fields cannot change within one. So the date half is pre-rendered into a
`str.format` template once per day and a row is one `format` over the clock
fields: **7.0 µs**, against 6.0 µs for the fixed column it replaced. A
configurable format costs 0.06 ms of a 16 ms frame.

The relative modes had their own version of the same mistake. Checking whether
an offset still fits the column by recomputing the column's shape, per row, cost
22.2 µs — three times the absolute path, for a branch no row should ever take.
The shape now carries the largest offset it covers, so the check is one integer
comparison.

### `tomlkit` was a 400 KB dependency for comments in a file we write whole

SPEC §12.1 specified `tomlkit` so that a user's comments and key order survive a
save. The engine's only hard dependency is numpy, deliberately, and that is what
makes the "no Qt below layer 5" rule testable — so adding a parser to preserve
comments wanted more justification than it had.

Profiles are read with stdlib `tomllib` and written by a 120-line emitter with a
fixed section order, which writes *its own* explanatory comments into every
profile it produces. A saved profile is a better document than a round-tripped
one, and a hand-edited profile still reads fine because `tomllib` does not care.

What it costs is honest and visible: your own comments do not survive a Save.
`comments_at_risk` counts them before the write and the status bar says how many
went. That is the one thing that must not be a surprise, and the decision is
cheap to revisit — with a user who has lost a comment, rather than a guess now.

The same section now writes Windows paths as TOML **literal** strings
(`'C:\Acme\logs\a.log'`) rather than basic ones. Both are valid; a basic string
doubles every separator, and FR-53 asks for a file a person can read and diff. A
doubled path is the first thing a reader would try to "fix".

### `settings.toml` was promised for M8, and should not be built

SPEC §12.3 said a global `settings.toml` would arrive with the profiles, holding
the global rules, the theme, the cache cap and the recent lists. Every user of
that file turned out to belong on the other side of its own argument:

- the global highlight rules are already in `QSettings`, and a profile now
  carries its own — which is how a team shares a ruleset today, in the file that
  names the logs it is for;
- the recent lists are the clearest case of "where this person left a window" in
  the whole application: per machine, per user, and nobody would review them in
  a pull request;
- the cache cap, the poll intervals and the default copy format have no UI. A
  format to maintain with no reader.

So what the file is actually for is **sharing a rule set without sharing a
profile**, and that is an import and an export of a rule set — not a second
store with precedence rules against the first. It moved to M9 as that feature,
taking the TOML import/export owed since M4 with it, and
[that is what shipped](#sharing-a-rule-set). `settings.toml` is therefore never
built: the name described a preference file, and what was wanted was a
shareable document.

### Four defects, each of which looked like working code

**A bookmark cannot be `(file, timestamp)`.** SPEC §12.2 said it could, for a
good reason — a row number is derived from what is open and what is filtered, so
a bookmark stored as one moves the moment another file is opened. But a
timestamp is not unique either. A log that writes four lines in the same
millisecond is ordinary, and restoring by file and timestamp landed on the first
of that run every time. A test caught it before a user could; a bookmark is now
saved with the line number inside its own file, which is a coordinate in a file
rather than in a merge and is therefore as stable as the timestamp.

**Deduplicating a resolve cost half a second.** A profile's files are
deduplicated — a file named by a glob and by a path, or by two overlapping
globs, must open once, or every one of its rows appears twice in the merge and
the log looks like it is repeating itself. `Path.resolve()` is the obvious call
and asks the filesystem: roughly 0.25 ms a path on Windows, so **0.55 s for one
glob over 2000 files**. It is now `normcase(normpath(abspath(path)))`, string
work, and the whole resolve is 46 ms — cheaper than reading the profile that
asked for it. What that gives up is seeing through a junction, which would open
those files twice; that is a rare way to write a profile and a visible one when
it happens, against half a second of lag on every open, which is neither.

**`logweave.profile.resolve` is not the module.** The package re-exports
`resolve` as a function, so `from logweave.profile import resolve as r` binds
the function and `r.resolve` does not exist. It caught a test first and then the
benchmark harness, both of which failed in a way that pointed at the wrong
thing. Both now import from the real module, with the reason written next to the
import.

**Installing a saved filter ran five scans nobody wanted.** The filter bar could
be told a severity, or a source set, or a time window — one at a time, each
emitting `filterChanged`, each starting a background scan of every open file. A
profile's saved filter sets six things, so applying one meant six scans with
five of them thrown away before the sixth was the answer. `set_filter` installs
the lot with the widgets blocked and emits once.

### What the window does while a profile is opening

Indexing happens on a worker thread, so opening a profile cannot be one call. The
view preferences go on **before** the files — a session that appeared in your
columns and then rearranged itself into the profile's would look like a fault —
and everything that names a source by alias (the filter, the bookmarks, the
per-source follow state) goes on at the end of the open, when there is something
to name. Tests run the synchronous path, which takes the same two steps, so it is
not a special case that nobody exercises.

An open that could not do all of it reports in one non-modal strip with a Retry,
and **Retry re-resolves rather than reopening**. A glob that matched nothing at
09:00 usually matches at 09:05 because the writer rotated; what you want then is
the missing file added to the session you are already reading, not that session
torn down and rebuilt around it.

### The file association is a tick, not a first run

`.lwprofile` opening in LogWeave is one checkbox in `Edit ▸ Settings ▸ Session`,
which writes a single key under `HKEY_CURRENT_USER` — no administrator rights,
nothing decided for other accounts on the machine, and unticking removes it
again. Nothing is claimed on first run. An application that quietly takes an
extension is the behaviour everyone has learnt to resent, and a log viewer has
no business doing it. An extension already claimed by something else is
reported, never overwritten silently.

## M9 — what it delivers and what it found

The release milestone: a bundle that can be given to someone, a checkpoint build
that keeps a warm reopen inside its budget at scale, and the last feature the
spec still owed. What it also found was a crash that **predates this milestone
and had survived a green suite** — measured at the previous commit, in the
background-indexing machinery M2b introduced.

**What it delivers.** The frozen bundle carries its third-party licences and Qt's
LGPL text, an About dialog makes them reachable, `--sign` drives Authenticode
with a mandatory timestamp, 20 MB of Qt nothing loads is pruned, and cold start
is measured against NFR-12 for the first time — all above, under
[Build a standalone executable](#6-build-a-standalone-executable). The
checkpoint build is a time partition across threads (§6.3): **3.3×**, and a warm
reopen of 12.0 M rows went from 1554.9 ms to 473.8 ms. And rule sets import and
export as reviewable TOML, which completes FR-31.

**Nothing is left in the v1.0 gate.** NFR-12 was settled by measurement —
decomposed, then **split** into a warm budget that is met and a cold figure
that is recorded, with SPEC §16's named Nuitka fallback declined rather than
left hanging. The other open item, a code-signing certificate, is **deferred
to 1.1**: it is a purchase rather than an engineering task, and the deferral
does not decay, because signing is a post-processing step over a finished
build — 1.1 can sign the same artefact v1.0 shipped. So v1.0 ships unsigned
and says so, which is the one place it knowingly falls short of an **M**
requirement.

The **harness debt** that let those two defects hide is paid as well. The
gigabyte set is reproducible by one documented command, and the paint benchmark
now runs at a size where a reintroduction of the paint-path defect would fail
the run rather than vanish into its own spread — and prints its own sensitivity
either way, which is the part that was actually missing. Both are recorded in
[`docs/BACKLOG.md`](BACKLOG.md) under *Harness debt*.

### Sharing a rule set

**Edit ▸ Settings ▸ Highlighting** has **Import…** and **Export…** beneath your
own rules. Export writes a flat TOML file; import adds what is in one to your
rules. That is the whole feature, and the reason it is a file rather than a
sync service is that a file can be reviewed:

```toml
format_version = 1
name = "Gateway triage"

[[rule]]
name = "pool exhausted"
pattern = "pool (exhausted|at capacity)"
fg = "#ff8800"
priority = 5
on_strips = true

[[rule]]
name = "stack frame"
pattern = 'at [\w.]+\('
is_regex = true
scope = "match"

[[rule]]
name = "retry storm"
pattern = "retrying in"
enabled = false
severity = "WARNING"
```

A few choices in there are deliberate.

**A regex is written as a TOML literal string**, so `at [\w.]+\(` stays exactly
that rather than becoming `at [\\w.]+\\(`, which is what a quoted TOML string
would require. Both are the same pattern to a parser and only one of them is
reviewable — and a doubled backslash is the first thing a reviewer would try
to "fix", which would change the pattern.

**A rule at its defaults says almost nothing.** Only what differs from the
shipped default is written, so a diff of two sets shows what differs rather than
fourteen lines of identical scaffolding. The exception is `enabled = false`: it
is the one field here whose default is *true*, so omitting it would quietly turn
a rule you had switched off back on.

**Import adds; it never replaces.** Someone else's file is nearly always *more*
rules rather than a different set of them, and replacing would make importing
the wrong file cost work you cannot get back. A name you already use is skipped
and reported rather than renamed or overwritten — the name is the handle every
edit uses, and silently renaming someone's rule would break the file they are
reviewing against.

**Both halves work on the dialog's working copy**, which means Cancel undoes an
import completely, and Export writes rules you have only just typed — you do not
have to OK the dialog before you can share what you composed in it.

**Nothing in the file is trusted.** It came from someone else. A rule that
cannot be read is dropped *with a reason shown next to the list*, and the others
are kept, so one unbalanced bracket in a colleague's set does not cost you the
other forty-nine. A file that is not TOML, is not UTF-8, is missing, or was
written by a later version of LogWeave is reported the same way, because the
answer is the same in each case: say so, change nothing. And the reports name
the rules — "3 rules were skipped" would send you back to the file with nothing
to look for.

The file cannot claim a rule is built in, either. `builtin` is simply not part
of the schema, so a shared set cannot grant itself the protection the shipped
rules have.

**One schema, three stores.** Your rules live in the registry as JSON, a profile
carries its own as `[[highlight.rule]]` tables, and a shared set is this file.
All three convert through the same two functions in
[`highlight/store.py`](../logweave/highlight/store.py), because three stores that
each decided for themselves what a rule contains would drift — and the symptom
would be a rule that survives a restart but not an export.

### The access violation was three bugs wearing each other's clothes

`tests/ui/test_indexing.py` killed the process — no Python traceback, no Qt
message. Measured by running that one file repeatedly:

| | crash rate |
|---|---|
| The previous commit, untouched | 1 in 5 |
| With the parallel checkpoint build | **4 in 5** |
| After the first two fixes | 2 in 20 |
| After the third | **0 in 30**, and clean full runs since |

The parallel build did not cause it. It widened the window the race needed —
and in doing so made a 1-in-5 crash reproducible enough to find, which is the
only reason this milestone caught something the previous eight did not.

All three causes are the same mistake: **the window let go of something a live
thread was still using.**

1. **Joining a thread from inside its own worker's `finished` slot.**
   `_indexing_finished` called `QThread::wait`, which ran while the worker
   thread was still unwinding the emission that had invoked it, racing that
   thread's teardown of its own posted events.
2. **An orphaned thread.** Removing that join exposed why it was there:
   `_indexing_finished` starts the next queued batch, and it can do so *before*
   the previous thread has emitted `finished`, so a single `self._thread`
   reference was overwritten and a running `QThread` was left as a child of the
   window with nothing holding it. Destroying a running `QThread` aborts.
3. **The real one.** `IndexWorker` is created with no parent, so **PySide owns
   its C++ object** and deletes it the moment the last Python reference goes.
   `_indexing_finished` did exactly that — `self._worker = None` — on the main
   thread, while the worker thread was still inside the `finished` emission.
   The thread then read freed memory. `start` already wires `worker.finished →
   worker.deleteLater`, which deletes it correctly on its own thread; the
   refcount drop was racing that and sometimes won.

The window now keeps every live thread in a list and every finished worker in
another, releasing each only once no thread it started is still running.

### Reading the wrong thread's stack for a whole session

Worth more than the fix. `faulthandler` prints **every** thread, and the
faulting one was not first:

```
Windows fatal exception: access violation

Current thread 0x00000b30 [QThread] (most recent call first):
  <no Python frame>
```

Printed below that was the *main* thread, sitting in `Session.add_files` →
`FileSource.open`. That stack was read as the crash site, and everything that
followed from it was wasted: a theory that the indexer was rewriting a sidecar
under the main thread's mmap — disproved, because `index/sidecar.py` already
writes via `mkstemp` and `os.replace`, so a sidecar is never modified in place —
and a theory that a Python exception was escaping a Qt slot, disproved by a probe
that wrapped `add_files` and caught nothing across a crashing run.

Two measurement mistakes cost more than the bug did, and both have the same
shape — **an experiment that proves nothing being read as proving something.**

- A `PYTHONPATH` built by concatenating a Git Bash path with a `C:`-prefixed one
  splits on the drive colon. `pytest -p` could not import the probe and exited
  immediately. Three "experiments" ran nothing at all, and their silence was
  read as evidence.
- The crash detector grepped for `Fatal Python error`, which this crash never
  prints. The shell reported two segfaults while the counter said `0 / 20`.

So: **check that an experiment ran before believing what it did not find**, and
when a dump lists several threads, find the faulting one before reading any
stack.

### A system clipboard cannot be made deterministic from inside the test

Four clipboard assertions failed in full runs against `''`, in tests that passed
alone. Three mechanisms were at work, which is why each fix looked right and
then was not:

1. A write takes ownership; a second write re-takes it, **posting** this same
   process a `WM_DESTROYCLIPBOARD` that Qt answers by releasing what it holds.
2. **Destroying a window that owns the clipboard empties it the same way** — and
   `deleteLater` only posts the destruction, so a window one test dropped is
   destroyed in the middle of a later one.
3. Qt publishes the Windows clipboard by **delayed rendering**: it advertises
   the formats and renders the bytes on demand, so a read can arrive while
   ownership is still settling.

| Attempt | Result |
|---|---|
| Pump **before** the write, never between write and read | Correct and necessary; not sufficient |
| Pump harder — more passes, retry the read | Fixed one test, could not fix the next. Once the destroy message has fired the data is *gone*; pumping cannot bring back what was released |
| Retry the **copy**, behind a real 30 ms event loop | **Actively worse.** Turning a real loop delivers mechanism 2's posted window destructions, emptying the clipboard it was trying to fill. Passed alone; failed four tests in the full suite. Also took the suite from 93 s to 208 s |
| **Replace it** — a `FakeClipboard`, autouse, one per test | What landed |

Nothing is lost by the fake. Everything this application copies goes through one
line — `QGuiApplication.clipboard().setText(text)` in `mergedview.copy_as` — so
the selection, the `RowFormatter`, the preset and the columns are all still under
test. What it stops testing is Qt's own clipboard plumbing, which is Qt's to test
and was the only flaky part. Patched onto `QGuiApplication`, which `QApplication`
inherits from, so production writes and test reads see one object.

The lesson is the shape rather than the tuning: **a system-wide,
ownership-based, asynchronously-rendered resource is not testable in place.**
Three attempts across two milestones went into pumping it; replacing it took
twenty minutes and halved the UI suite.

One more thing worth keeping: what nearly hid all of it is that one of the
assertions was a *negative* one — `"+41.000000" not in text` — which an empty
clipboard satisfies silently. **A negative assertion about a clipboard needs a
non-empty check first.**

### A deferral can outlive its reason

Rule-set TOML was owed from M4 and deferred twice, recorded each time as needing
a TOML *writer* and therefore a dependency decision, because `tomllib` is
read-only. That was true when it was written and stopped being true at M5, when
the profile writer emitted TOML by hand rather than take a 400 KB dependency for
comment preservation it did not need (above, under M8). Nothing re-checked it,
because the note explaining the block was still perfectly accurate about
`tomllib`.

The work that was actually left was one decision — whether to write the escaping
twice — and the answer was to extract it to `logweave/tomlwrite.py`, shared by
both writers. Two copies of those rules would eventually disagree, and the
symptom would be a path one half of the application reads differently from the
other.

---

## Phase 2 — Windows Event Log (FR-10)

Designed in SPEC §18 and built as M10a–M10e. The design is there; what follows
is what building it found.

The shape of the whole phase, in one sentence: **a record-oriented source
serialises its records to a local text file, and the existing indexer serves
that file unchanged.** No new index path, no new paint path, no change to the
merge. The precedent was `GzipSource`, which decompresses into the cache
directory — except that it turned out `GzipSource` had never been wired to
anything (item 15, below).

---

## M10a — the scaffold, the bindings, and the measurement that moved the design

**Delivered.** `tools/evt_spill.py`, a PowerShell-backed scaffold that writes a
channel to a text file in the spill format, so the format could be proved
through the real indexer before any production code existed.
`logweave/source/wevtapi.py`, the `ctypes` bindings — `EvtQuery`, `EvtNext`,
`EvtRender`, `EvtCreateRenderContext`, `EvtFormatMessage`,
`EvtOpenPublisherMetadata`. `tools/bench_evt.py`, the §18.5 measurement.
`numpy` remains the engine's only hard dependency; `pywin32` was never needed.

### An event description costs 250–300 µs, and that is the whole performance story

Measured per event, six modes, alternating rounds, median:

| Mode | System | Application |
|---|---|---|
| Values, no render context | 56.6 µs | 58.0 µs |
| Values via a system render context | 45.2 µs | 57.5 µs |
| XML render + field extraction | 45.2 µs | 57.3 µs |
| **+ the description** | **246.5 µs** | **308.1 µs** |

The description is **5–7× everything else put together**, because it is not
stored in the log: the sentence Event Viewer shows is assembled by
`EvtFormatMessage` from a template in the publisher's message resource. That
single fact decides the rest of the design. A 500k-event channel is 150–180 s
of rendering, which is why §18.7's XPath prefilter was promoted from a
mitigation to **the mechanism**, and why §18.3's durable spill became
load-bearing rather than merely nice — the cost is paid once per channel, not
once per open.

### Threading does not rescue it, and the reason generalises

M9's parallel checkpoint build got 2.21× from threads because `np.lexsort`
releases the GIL. The same reasoning applied here predicts a similar win and is
wrong: peak **1.33× at two threads** on System, **0.91×** on Application, falling
off beyond. `EvtFormatMessage` releases the GIL too — it is contended on the far
side of the call, inside the log service.

> **Releasing the GIL is necessary for a thread to help, not sufficient.**

The first attempt at this measurement reported 0.52× and was wrong: it submitted
one pool task per event, so at ~250 µs of work per task the dispatch cost was
the same order as the thing being measured. The single-worker control caught it
— 0.72× on one thread is slower than no pool at all, which is not a believable
result about threading. Per-batch dispatch measures 1.03× at one thread.

### Two SPEC claims corrected by their own measurement

**§18.4 said a system render context would be the fast path.** It is not: XML
plus extraction is 45.2 µs against 56.6 µs for values on System, and a tie on
Application. It is also *irrelevant* — 4% of a budget dominated 5:1 by
descriptions. The render context stays primary on robustness grounds (typed
fields rather than string parsing), which is a different argument from the one
originally written.

**`EvtFormatMessage` sizes buffers in characters; `EvtRender` sizes in bytes.**
Undocumented asymmetry, found the hard way, recorded in both call sites.

### Found: a shipped v1.0 defect, in detection

Writing the scaffold produced a real Application channel: 400 events, 6,908
physical lines, and the indexer made **0 entries** of it.

`index.detect` scored candidate formats over sampled *physical lines* against
`MIN_MATCH_RATE = 0.25`, with no concept of a continuation line. Measured
cliff: at three continuation lines per entry, 200/200 entries indexed; **at
four, zero did** — and `force_format` (FR-13) could not override it, because it
narrows the catalogue and leaves the floor in place. The exposed corpus is
entirely mainstream: Java and .NET stack traces, Python tracebacks, MSI logs,
pretty-printed payloads.

It survived eight green milestones because the corpus generator's multi-line
scenario stays under four lines.

A second, independent defect in the same place: `strace_hms` — unanchored and
**dateless** — beat `iso_t_dot_z` 0.7833 to 0.78 by also matching clock times
inside message text, and `infer_date` would then stamp a months-long channel
with the file's mtime. Fixed by filtering continuation lines out of the sample
and rounding the rank to 1%, so a dateless format cannot win on noise.
Backlog item 16; both fixes validated against reverted code.

---

## M10b — `EventLogSource`, and the factory two features were waiting for

**Delivered.** `logweave/source/eventlog.py` — one class for both locators
(§18.1), rendering to a spill through a `.part`→rename commit and then
delegating every accessor to an inner `FileSource`, exactly as `GzipSource`
does. `logweave/source/factory.py`. `LogSource.declared_format` and
`LogSource.index_path()`.

Measured: a 21 MB `.evtx` renders to 48,235 entries, a channel to 218, both on
the vectorised path, merged against a gzipped text log in one session. The
11.4 s for 48k events is 236 µs/event against §18.5's predicted 246.5 µs — the
measurement validating itself on a corpus 24× larger than the one it came from.

### Found: `GzipSource` had never been connected to anything

Built, documented and unit-tested at D12 — and referenced by nothing but its own
tests. Because `ui.mainwindow.LOG_SUFFIXES` admits `.gz`, dropping a gzipped log
*accepted* it and opened the DEFLATE bytes as text. A window of compressed noise,
presented as a log.

`Session.add_files` constructed a `FileSource` for every path it was given, which
is the same reason Event Log could not be added. One factory fixed both, and
SPEC §18.3's claim that D12's precedent was "exact" was half true: the technique
was a precedent, the wiring was never done. Backlog item 15.

### Found: the double-`Z`, a line that was correct in every way but one

`format_entry` was lifted from the stage-A scaffold, where timestamps came from
PowerShell without a designator, so it appended one. The production path feeds it
`filetime_to_utc_iso`, which already includes it. Every line came out
`...123456ZZ`.

What makes it worth recording is *how* it failed. The line still **detected** as
`iso_t_dot_z`, because detection anchors at line start and the span is fixed
width — so it indexed, sorted and merged correctly while every message on screen
began with a stray character. Correct ordering, wrong text, no error anywhere.
`format_entry` now owns the whole timestamp rather than documenting the seam.

### And one thing that was already right

§18.10 listed a GUI entry point as owed work. It was not: a file the reader drops
or picks is accepted whatever its extension, so a saved `.evtx` opened through the
factory with no UI change at all — `LOG_SUFFIXES` only filters a *directory* drop.
`.evtx` is deliberately **kept out** of that set, because a directory scan is a
bulk guess and at 250–300 µs an event a drop of `winevt\Logs` would be hundreds of
channels and minutes of unasked-for work.

---

## M10b′ — getting the render off the GUI thread

M10b opened a saved `.evtx` from the GUI and a channel from a script, and both
**froze the window** while they did it. `_finish_open` calls
`session.add_files` on the GUI thread, and for an Event Log `open()` *is* the
render. For a text file that call is an `mmap` and free, which is why the
arrangement survived v1.0 unexamined. A 21 MB export froze it for 11 s.

**Delivered.** The render on the worker thread, sub-file progress and cancel,
`File → Open Event Log…` (`ui/eventlogdialog.py`), the `evt:` query string, and
profile support.

Measured: 6,000 System events rendered, indexed and opened in 5.5 s with **533
GUI heartbeats during it and a worst stall of 30 ms**, against the 11,000 ms
freeze. That is now a standing test, written as the complaint was — a timer
counting how often the GUI thread gets a turn.

### The fix was not a new thread

SPEC §5.3 already splits this correctly: `session.prepare` runs on a worker and
guarantees only that a *sidecar* exists, after which the GUI thread opens the
same path as a cache hit. The render belonged on that worker all along. The
reason it was not there is that `prepare.warm_one` constructed a `FileSource` by
hand — **the second site the factory should have fixed**, wrong in the same two
ways `add_files` was.

Three things did not fall out for free:

* **The render must happen once.** A file spill is keyed on path, size and
  mtime, so the GUI-thread open finds the worker's spill. A channel spill is
  deliberately not reused, so it would have rendered a second time, on the one
  thread the warm existed to keep free. `EventLogSource.reuse` makes that the
  caller's decision. A staleness window was the alternative and is a guess; this
  is a fact the caller already has.
* **Progress had to reach inside one locator.** The bar counts files, so a single
  channel sat at `0 / 1` for a minute, which is what a hang looks like.
* **Cancelling a render is safe, unlike cancelling an index.** A half-built
  sidecar is the corruption the atomic rename prevents; the `.part` rename means
  an incomplete spill never *becomes* a spill. So a cancelled render is now
  dropped from the open rather than opened anyway — which would have redone, on
  the GUI thread, the minute of work the reader just cancelled.

### Corrected: profiles did not work, and the reason was not where it looked

M10b′ was reported mid-flight as "channels work from a profile today". They did
not. `profile/resolve.py` asked `Path(spec.path).is_file()` — but the actual
rejection was upstream, in `SourceSpec.validate`, which required
`PurePath(target).is_absolute()`. A channel was reported as invalid with a
message about absolute paths: true, and useless, because `evt:System` is a name
with no absolute form. D10's rule that a profile is machine-specific still holds
— a channel is *more* machine-specific than a path, not less.

### Found: a real channel is not strictly time-ordered

`EvtQuery` returns records in the order they were **written**, and a provider
that buffers can write one whose `TimeCreated` precedes a record already stored.
Measured on this machine's System channel: **5 backward steps in 4,000 events,
the worst 1.4 s**.

This needed no code — `FileIndex.order` already carries a permutation for
out-of-order text logs and covers it unchanged. But a test asserting the spill
was ascending had already been written, and would have been asserting something
false about Windows. It was written before it was run.

---

## M10c — following a live channel, and the cap that was never enforced

**Delivered.** The `EvtSubscribe` pull subscription with a signal handle and
never a callback (§18.6), the durable spill with a resume bookmark,
`ChangeKind.GAPPED`, `logweave/source/spillcache.py`, and backlog item 13(a).

§18.6's central claim held: `FollowEngine.apply`, `Histogram.extend` and
`MergeIndex.extend_checkpoints` are used **exactly as built** — 118 rows arrived
through the real engine with no change to any of them, because a spill that grew
is just a file that grew.

A channel reopens onto its own spill and continues from its bookmark rather than
re-rendering, which is §18.3's history-retention property: the spill holds
records the channel itself has overwritten. A channel that wrapped past the
resume point reports a gap, keeps the history it has, and deletes the bookmark
so nothing can resume from an impossible point.

### Three things wrong, all found by testing rather than by reading

**The `Strict` error code.** `ERROR_NOT_FOUND` (1168) is the obvious reading and
is what the module originally claimed, in a docstring that said it had been
verified. It had not. Against a forged bookmark the real answer is **15011,
`ERROR_EVT_QUERY_RESULT_STALE`** — and it is the same code for a record id below
the oldest kept *and* one far in the future: `Strict` reports any position it
cannot take, not specifically an overwritten one.

**A subscription's backlog never sets the signal handle.** The watcher loop
drained only when signalled. Measured: a subscription created with
`StartAfterBookmark` has its backlog available to `EvtNext` *immediately* and
does **not** signal for it — the handle is only set for events arriving after the
subscription exists. So the catch-up this milestone is about would have been read
**never**, silently, on a path with no error. The loop now drains once before
waiting, and resets *before* draining rather than after, because resetting after
would clear the notification for records that arrived mid-drain.

**Reuse and catch-up collided.** When `prepare` had just rendered a channel,
`open()` still ran a catch-up and appended the channel's remainder on top of an
already-current spill — 3,036 entries where 1,500 were asked for. Fixing it
forced `max_events` to acquire a precise meaning: it bounds the **first import**
only, never a catch-up or a follow, because capping those would leave a backlog
that never clears.

### Item 13 was scoped too narrowly, in two ways

Item 13(a) — call `sweep()` after a successful warm — shipped, so SPEC §5.4's
10 GiB cap is now true rather than promised. But:

1. `sidecar.sweep` globs `*.lwi` in the **index** directory. Spills live in the
   **cache** directory beside the decompressed archives, and nothing had ever
   deleted from it — measured at 29 files and 21.2 MB on this machine, every byte
   permanent, including two 10 MB renders of the same `.evtx`. Item 13's
   measurement was of sidecars and simply did not see it.
2. **A plain LRU is the wrong policy there.** Evicting a channel spill destroys
   records the channel itself overwrote; evicting a decompressed archive costs
   only the time to rebuild it. LRU treats them identically, by the same clock.

So eviction is tiered — abandoned `.part` renders, then anything rebuildable,
then channel spills as a last resort and LRU among themselves — with a bookmark
deleted as one unit with its spill, because a bookmark whose spill has been
evicted is worse than neither: the next open would resume from it and present a
file that looks continuous with a week missing from the middle. The spill cache
carries its own 8 GiB cap rather than a share of the sidecars' 10 GiB, so a day
of benchmarking text logs cannot evict a week of Security-channel records.

### Corrected: the bookmark is a file, not a header

SPEC §18.3 said the spill would carry its resume point "in a header". It cannot:
the spill's whole value is being an ordinary log file that the existing
`FileSource` and indexer serve **unchanged**, so a header is either a line
detection must be taught to skip or an entry the reader sees. It lives at
`<spill>.bookmark`.

### Also fixed: a session's cache root was not honoured

`Session(cache_root=…)` redirected sidecars, but spills still went to the user's
real `%LOCALAPPDATA%`. A test that redirected the cache root was still polluting
it, and so would any embedding application. Now threaded through `Session` →
`prepare` → `warm_one` → the factory.

### One honest gap in the testing

Writing to the Application channel needs elevation, so the follow tests drive the
real loop by **rewinding the bookmark** to create a genuine backlog rather than
waiting on Windows to log something. That exercises the whole
signal → drain → append → notify path, and it does prove the code reacts
correctly — but it does not prove the handle fires for a genuinely new event.
Closing that needs one elevated `eventcreate` against a followed channel.

---

## Found in use after 1.1 — the sources dock would not narrow

Not a milestone: one line of UI, reported by using the application. **Dragging
the sources dock narrower stopped at 220px**, and no amount of pulling got past
it, because `_build_sources_dock` ended with
`self.sources_dock.setMinimumWidth(220)` — written with the dock at M3
(8fc3a2e) and never looked at again.

**The number was never wrong; the method was.** 220px is a sensible *default*
for a row of swatch, alias and entry count, and that is exactly what the row
has always been. It was set as the **minimum**, which is a different claim
altogether: not "start here" but "never less than this". The reader who wants
the panel down to a sliver of lane colours and the width given back to the log
is told no, silently, by a drag that simply stops. Nothing errors, so nobody
revisits it — and a refusal that looks deliberate reads as the application
meaning it. `setMinimumWidth` is the wrong tool for a starting size; `sizeHint`
is the right one, and it was already giving the dock its 256px.

**The fix is one deletion and one odd-looking addition.** The deletion is the
220. The addition is `setMinimumWidth(1)` on the `QListWidget`, which is there
to *remove* a floor rather than set one: `qSmartMinSize` only takes an explicit
minimum when it is greater than zero, so leaving it unset means
`QAbstractScrollArea.minimumSizeHint` — ~58px of frame and scrollbar extents —
becomes the new stop as soon as the 220 is gone. Measured on the real window:
200, 120 and 60 honoured exactly, 1 landing on **60px**, which is Qt's
(`QDockWidgetLayout` takes the larger of the content minimum and the title
bar's). Going below that means supplying our own `setTitleBarWidget` — 42px
measured, at the cost of the title text and the close button — which is not
worth it while **View ▸ Sources** hides the dock outright.

**The test found a trap worth recording.** `resizeDocks` posts a layout
request; the dock area applies it on the next activation. So reading
`dock.width()` straight after the call returns the width from *before* it, and
the first draft of the regression test read the previous request's answer every
time — passing and failing for reasons unconnected to what it was asserting,
while looking entirely reasonable. With `window.layout().activate()` between
the request and the read, the offscreen platform's floor is 27px against the
themed 60, which is why the test measures the floor and asserts only that it is
not one of **ours** (`floor < 220`) rather than asserting a pixel count. Both
halves were checked against the unfixed code: restoring the 220 fails
`floor < 220`, and dropping the list's minimum fails the assertion that guards
it.

Recorded in SPEC §6.5 and BACKLOG item 17.

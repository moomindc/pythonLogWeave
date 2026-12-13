# LogWeave — Technical Specification

| | |
|---|---|
| **Status** | Draft 1 — for review |
| **Date** | 2026-11-07 |
| **Companion** | `docs/PRD.md` (requirement IDs FR-*, NFR-* refer to it) |
| **Target** | Python 3.12+ (dev on 3.14.5), PySide6 6.12+, NumPy 2.x |

---

## 1. Architecture

Five layers, each depending only on those below it. Only the top layer imports Qt;
everything below is headless and unit-testable without a display.

```
┌───────────────────────────────────────────────────────────────────────┐
│ 5. UI (PySide6)                                                       │
│    MainWindow · MergedLogView · MinimapStrip · TimelineStrip           │
│    SourcePanel · FindBar · FilterBar · HighlightEditor · ProfileDialog │
├───────────────────────────────────────────────────────────────────────┤
│ 4. Session                                                            │
│    Session (the open set of sources) · Profile load/save              │
│    FilterSet · SearchJob · Bookmarks · Clipboard/Export               │
├───────────────────────────────────────────────────────────────────────┤
│ 3. Merge                                                              │
│    MergeIndex (checkpointed k-way merge) · BlockCache                 │
│    Overview (severity/density histogram aggregation)                  │
├───────────────────────────────────────────────────────────────────────┤
│ 2. Index                                                              │
│    Indexer (chunked, parallel) · FileIndex (memmapped arrays)         │
│    SidecarCache · FormatDetector · TimestampExtractor · SeverityScan  │
├───────────────────────────────────────────────────────────────────────┤
│ 1. Source                                                             │
│    LogSource (ABC) · FileSource · GzipSource · CsvSource · JsonlSource │
│    SshFileSource · Watcher (local / polling) · encoding detection     │
│    — phase 2: EvtxSource, EventChannelSource; phase 3: SyslogSource   │
└───────────────────────────────────────────────────────────────────────┘
```

**Hard rule.** Layers 1–4 must have no Qt import. The UI observes them through
plain callbacks and a small signal adapter. This keeps the whole engine testable
headlessly on Linux CI (NFR-18) and keeps Qt out of worker processes.

### 1.1 Repository layout

The plan, with **what exists after M7 marked**. Unmarked entries are still
designed and unbuilt; nothing has been built that is not in this list.

```
src/logweave/            (moved under src/ on 2026-12-13; module paths elsewhere
                         in this spec are relative to src/)
  __main__.py            CLI launcher: logweave [files...] [--profile P]        M3
  tomlwrite.py           TOML scalars, escaped by hand; `tomllib` only reads   M9
  licensing.py           the third-party licence manifest (§16.1)              M9
  source/                layer 1
    base.py              LogSource ABC, SourceId, SourceMeta, SourceIdentity   M1
    file.py                                                                    M1
    gzipped.py           .gz decompressed once into the cache (D12)            M1
    csv.py  jsonl.py  ssh.py
    poller.py            one stat-polling thread for every followed path     M6
    winfile.py           CreateFileW wrapper with FILE_SHARE_DELETE (§7.1)      M1
    encoding.py                                                                M1
  index/                 layer 2
    layouts.py           the 15-format catalogue and the layout model          M1
    detect.py            FormatDetector, TimestampFormat registry              M1
    extract.py           vectorised + scalar timestamp extractors              M1
    civil.py             calendar arithmetic, local-zone conversion (§2.2)      M1
    severity.py          vectorised severity scan                              M1
    lines.py             line splitting and entry grouping                     M1
    indexer.py           chunked parallel index build                          M1
    fileindex.py         FileIndex: the memmapped arrays                       M1
    sidecar.py           on-disk cache format, validation, LRU                 M2b
    cached.py            hit / append / miss (§5.4)                            M2b
    layoutio.py          the proven layout, serialised so an append reuses it  M2b
    histogram.py         the density histogram both strips read (§8.1)        M5
    appending.py         indexing an appended region; the partial-line rule   M6
  merge/                 layer 3
    mergeindex.py        checkpoints, row_at, time_to_row, row_to_time         M2a
    blockcache.py        -- built inside mergeindex.py, not split out          M2a
    selection.py         a filter's passing set: mask + sampled rank (§11.2)   M7
  session/               layer 4
    session.py                                                                 M3
    prepare.py           cache warming in worker processes (§5.3)              M2b
    rowformat.py         copy and export formatting, attribution (§11.3)       M3
    rowshape.py          what an entry's display lines are (§9.1, §8.3)        M8a
    palette.py           severity ramp and source-lane colours                 M3
    aliasing.py          shortest distinguishing source names (FR-29)          M4
    overview.py          both strips: aggregation, text map, rendering (§8)    M5
    follow.py            the follow engine (§7); Qt-free, owns no timer        M6
    marks.py             where a marked rule's hits are, per source (§10.4)   M6a
    scan.py              the byte-scan primitives all three searches share     M7
    find.py              FR-44's search; hits as (source, entry) pairs         M7
    filters.py           FR-45's two tiers, and the filtered histograms        M7
    nav.py               next/previous by severity or file; time parsing       M7
    export.py            FR-47, as a generator the UI thread drives            M7
    profile.py  bookmarks.py
  highlight/             layer 5 by number, Qt-free by rule (§1)
    rules.py             HighlightRule, Ruleset, one-pass compilation          M4
    builtins.py          the three shipped rulesets, plus the user set (§10.1) M4
    store.py             a user's own rules as text, read defensively          M6a
    toml_io.py           a rule set as a shareable TOML file (§10.1)            M9
  ui/                    layer 5
    app.py               QApplication entry point                              M3
    mainwindow.py        drag-and-drop, source dock, menus, status             M3
    mergedview.py        the merged view -- `logview.py` in the original plan   M3
    indexing.py          the worker thread that keeps the window answering     M2b
    settings.py          view preferences, remembered between runs (FR-38)     M4
    settingsdialog.py    the settings window and the rule list (FR-31)         M6a
    ruledialog.py        one rule's form, validated while you type             M6a
    markscan.py          the mark scan on a worker thread (§10.4)              M6a
    theme.py             fonts, chrome colours, stylesheet                     M3
    strips.py            the minimap and timeline widgets (FR-32, FR-33)       M5
    followui.py          the thread hop and the "N new lines" button (FR-26)   M6
    findbar.py           the find strip: a box, two toggles, the count (FR-44) M7
    filterbar.py         the filter strip, and what it is keeping out (FR-45)  M7
    findscan.py          find and tier-2 filter scans, off the UI thread       M7
    gotodialog.py        "go to timestamp" over `nav.parse_time` (FR-41)       M7
    exportdialog.py      the export form, and the timer that drives it (§11.3) M7
    sourcepanel.py  dialogs.py  styles.py
tests/
  conftest.py            corpus fixture and an in-memory LogSource stub        M0
  test_architecture.py   §1: the engine layers stay Qt-free                    M0
  test_corpus.py  test_prototypes.py                                           M0
  unit/                  the shipped engine modules, against ground truth
  ui/                    the Qt shell; skipped entirely when Qt is absent      M3
  integration/  perf/
tools/
  gen_corpus.py          corpus and ground-truth generator                     M0
  bench.py               engine benchmarks and the regression gate             M0
  bench_ui.py            the paint budget; the one tool that needs Qt          M3
  make_test_logs.py      realistic logs to try the GUI on                      M3
  _prototypes.py         M0 kernels, kept as reference rows in the gate        M0
  rotate_sim.py
packaging/
  build.ps1  build_exe.py  entry.py  README.txt   the exe build (§16)
docs/
  PRD.md  SPEC.md  ADR/  DEVELOPING.md  releases/
```

Two deviations from the plan above, both deliberate:

- **`logview.py` is `mergedview.py`.** The name says what it shows rather than
  what it is, and there is no other log view to distinguish it from.
- **`blockcache.py` was not split out.** The cache is forty lines and exists
  only to serve `MergeIndex`; a module boundary there would be ceremony.

---

## 2. Core data model

### 2.1 Entry

The unit of the merged view is an **entry**: one timestamped line plus any
immediately following lines that carry no timestamp (FR-15). A stack trace is one
entry, so it never gets torn apart by the interleave.

An entry is never materialised as an object in bulk. It is addressed by
`(source_id, entry_index)` and its text is read on demand from the source's bytes.

### 2.2 Time representation

Per D1 (naive local time), time is a single **`int64` count of microseconds since
1970-01-01T00:00:00, interpreted as a wall clock** — no zone, no DST. Called
`wall_us` throughout.

- A zone-aware timestamp in a log is converted to machine-local and the zone is
  then discarded, matching logmerger's behaviour.
- A naive timestamp is used exactly as written.
- `wall_us` is computed by integer arithmetic, never by constructing a `datetime`:
  `days_from_civil(y, m, d)` (Hinnant's algorithm, branch-free, vectorisable) then
  `wall_us = (days*86400 + hh*3600 + mm*60 + ss) * 1_000_000 + us`.
- Microsecond resolution. Formats with nanosecond digits truncate (documented).
- Sentinel `TS_NONE = INT64_MIN` for "no timestamp established".

> **Consequence to keep documented in the UI.** Two sources in different
> timezones interleave wrongly, and ordering inside a DST fall-back hour is
> undefined. The per-file skew offset (D2, §6.3) is the remedy.

### 2.3 FileIndex — the per-source arrays

One `FileIndex` per source. All arrays are NumPy, all memory-mapped from the
sidecar cache (§5.4), so resident memory stays bounded (NFR-7) and the OS page
cache does the work.

| Array | dtype | Bytes/entry | Meaning |
|---|---|---|---|
| `off` | `uint64[n+1]` | 8 | Byte offset of each entry's start; `off[n]` = end of indexed region. Entry length = `off[i+1] - off[i]`. |
| `ts` | `int64[n]` | 8 | `wall_us`, before the skew offset is applied. |
| `flags` | `uint8[n]` | 1 | bits 0–2: severity class (§10.2). bit 3: entry is multi-line. bit 4: timestamp was inferred, not read. bit 5: fast-path parse failed, scalar fallback used. |
| `line_no` | `uint32[n]` | 4 | **1-based line position of the entry within its own source file.** Required by the copy/export attribution in D9 (`app.log:1`, `SOA.log:7`). Not derivable from `entry_index`, because a multi-line entry consumes several lines. |
| `order` | `uint64[n]` | 8 *(only if needed)* | Stable argsort of `ts`. **Omitted** when `ts` is already non-decreasing, which is the overwhelmingly common case. Monotonicity is checked once at build time with `np.all(np.diff(ts) >= 0)`. |

**21 bytes per entry** in the normal monotonic case. A 1GB log with 10M entries
costs a 210MB sidecar — consistent with PRD Q8, which was accepted at this cost.

`line_no` is `uint32`, so line numbers are exact up to 4.29×10⁹ lines per file.
Beyond that — reachable only by a 64GB file of very short lines (NFR-13) — the
array saturates and the UI reports line numbers as unknown for the overflow
region rather than showing wrong ones. `uint64` was rejected as a 4-byte-per-entry
cost for a case that does not occur in practice.

Plus, per source, a fixed-size **density histogram** (§8.1) and scalar metadata
(path, size, file id, detected format, encoding, confidence, alias, colour, skew).

#### The `flags` accessors are columns, and the paint path must not use them

`FileIndex` exposes `severity`, `is_multiline`, `ts_inferred` and
`used_fallback` as properties that mask the whole `flags` array. That is the
right shape for every caller that wants the **column** — the histogram (§8.1),
the index-time classifier (§10.3), the severity filter (§11.2) and both strips
(§8) — and the wrong shape for any caller that wants **one entry**, because each
access allocates and fills an array of `n`.

`Session.rows` did the latter for eight milestones, three times per row, and so
a 48-row repaint made 144 full passes over every entry in the source: the cost
of drawing one screen was proportional to how much log was open, reaching 497 ms
for a viewport at 20.2 M rows against NFR-5's 16 ms frame. **A per-entry reader
reads `flags[i]` once and masks the scalar**, which is the same number —
`int((flags & 7)[i])` and `int(flags[i]) & 7` — and 251× faster on a 48-row
repaint at 500 K entries, flat in file size thereafter.

This is stated here rather than only at the call site because the properties are
the obvious thing to reach for and the defect is invisible at small sizes: at
`tools/bench_ui.py`'s 20,000-entry default it cost 51 µs a row, inside the
run-to-run spread. `tests/unit/test_rowcost.py` enforces it by making the four
properties raise and requiring `rows()` to work anyway.

### 2.4 Why nothing larger is materialised

A merged set of 100M rows would need 800MB just to store the merge order as
`(file_id, entry_index)` pairs. §6 avoids that entirely with a checkpointed merge
whose index is ~2MB.

---

## 3. Source layer

### 3.1 The `LogSource` interface

This is the abstraction D3 and D6 depend on: Event Log and syslog become new
implementations, not new plumbing.

```python
class LogSource(ABC):
    id: SourceId
    meta: SourceMeta            # display name, alias, colour, origin string

    @abstractmethod
    def open(self) -> None: ...
    @abstractmethod
    def size(self) -> int:
        """Current extent in addressable units (bytes for files)."""
    @abstractmethod
    def read_range(self, start: int, end: int) -> bytes:
        """Random-access read. Must be cheap and repeatable."""
    @abstractmethod
    def watch(self, on_change: Callable[[ChangeEvent], None]) -> Watcher | None:
        """None if the source cannot grow."""
    @abstractmethod
    def identity(self) -> SourceIdentity:
        """Stable identity for rotation/truncation detection (§7.2)."""
    def close(self) -> None: ...
```

Everything above layer 1 sees only this. The indexer requires exactly two things:
random-access byte reads, and a growing extent. A record-oriented source (Event
Log, syslog) satisfies this by serialising its records into a local spill file and
exposing *that* — so one indexing path serves every source type. This is the key
design choice that makes phases 2 and 3 cheap.

### 3.2 v1 implementations

| Source | Notes |
|---|---|
| `FileSource` | Local and UNC paths. Opened via `winfile.py` on Windows (§7.1). `mmap` for local files; buffered `pread`-style reads for UNC, where mmap over SMB is unreliable. |
| `GzipSource` | **D12**: decompressed once into the cache directory, then indexed as a plain file, giving full random access. Checks free disk against the gzip ISIZE estimate before starting and refuses with a clear message if short. The decompressed copy is cache-managed under the same LRU as the sidecars (§5.4). |
| `CsvSource` | Timestamp taken from a chosen column (default: first). Implemented as a *projection*: the index records the byte range of each row, and the extractor is told where within the row the timestamp sits. Quoted newlines are handled by the detector, which falls back to a scalar `csv`-module pass if any quoting is found. Per **D17** the row is displayed verbatim; a header row, if detected, is excluded from the entries and offered as a tooltip over the message column so the field order is still discoverable. |
| `JsonlSource` | Timestamp from a chosen key path (default: first key matching `time`/`timestamp`/`ts`/`@timestamp`). One JSON object per line; each line is one entry. Per **D17** the message column shows the raw JSON verbatim — no field extraction, no JSON parse on the display path at all, which also keeps painting fast. Timestamp extraction does not need a full JSON parse either: the detector locates the value's byte offset within the line, and if that offset is stable across the sample the normal fixed-position vectorised path (§4.4) applies unchanged. |
| `SshFileSource` | **S priority (FR-7).** SFTP random reads via Paramiko; follow by polling `stat`. Reads are high-latency, so it keeps a large read-ahead buffer and, for files above a size threshold, offers to cache the file locally and index that instead. **Auth (D14, FR-7a):** key file, SSH agent (Pageant / OpenSSH agent), and interactive password, tried in that order. Host keys are verified against `known_hosts` with an explicit trust-on-first-use prompt. |

### 3.3 Encoding (FR-5, FR-6)

Detection order: BOM → a UTF-8 validity scan of the first 256KB → fall back to the
system ANSI codepage. UTF-16 is detected by BOM or by a high density of NUL bytes
at alternating positions.

**The index stores byte offsets, always.** Decoding happens only for the handful of
entries being painted, with `errors="replace"`. This means an encoding error can
never corrupt the index or the ordering, and changing the encoding override is
instant — no re-index. UTF-16 sources set a flag so the line splitter looks for
2-byte line terminators.

Line terminators: the splitter scans for `\n` and treats a preceding `\r` as part
of the terminator; a lone `\r` is handled by a secondary scan only when the file
contains `\r` not followed by `\n` (detected in the first chunk).

---

## 4. Timestamp format detection

This is where logmerger is strongest, and where we need to extend it.

### 4.1 What is reused from logmerger

logmerger's `timestamp_wrapper.py` declares ~20 format classes, each with a regex
and a `strptime` format. **The format catalogue is excellent and is adopted
wholesale** (with attribution, PRD Q9), covering:

`YYYY-MM-DD HH:MM:SS` with `,`/`.` fractions and optional zone · the same with a
`T` separator · syslog `Mon DD HH:MM:SS` · `DD/Mon/YYYY HH:MM:SS` · Apache access
`DD/Mon/YYYY:HH:MM:SS ±ZZZZ` · Apache error `[Day Mon DD HH:MM:SS.ffffff YYYY]` ·
strace `HH:MM:SS.ffffff` · strace with leading PID · epoch seconds / milliseconds /
float seconds · Python `http.server`.

### 4.2 What must change, and why

| logmerger behaviour | Problem | LogWeave behaviour |
|---|---|---|
| Detects from **the first line only** | A banner, a blank line, or a partial first line picks the wrong format or none at all. This is risk R4. | Sample **up to 200 lines** from the head, plus 50 from the middle and 50 from the tail. Score every candidate format by match rate. |
| First matching subclass in declaration order wins | `SecondsSinceEpoch` (`\d{10}`) can shadow `MilliSecondsSinceEpoch` (`\d{13}`); ordering is implicit and fragile. | Formats carry an explicit integer **specificity**. Candidates are ranked by `(match_rate, specificity, anchoring)`. Ties are a detection warning surfaced in the UI. |
| Yearless formats take the year from `st_ctime`, **forward** | On Linux `st_ctime` is the inode change time, not creation. More importantly, a file written over New Year gets every pre-January entry stamped with the wrong year. | **Anchor at the tail.** Assume the last entry is at or just before `mtime`, then walk *backwards*, decrementing the year at each backwards discontinuity (§4.5). |
| No confidence reporting | A silently wrong format silently mis-orders a file. | Report match rate and confidence per source in the UI; warn below 90%; always offer a one-click override (FR-13). |
| Custom formats via a `(...)` regex template | Powerful but obscure. | Keep the template mechanism verbatim for power users, and add a UI: paste a sample line, pick the timestamp span by selection, and the format is generated. |
| `strptime` per line | ~3–8µs per line; at 10M lines that alone blows NFR-3. | A vectorised extractor (§4.4). `strptime` is never on the hot path. |

### 4.3 Detection algorithm

1. Read the first 256KB, plus 64KB at 50% and 64KB at the tail.
2. Split into lines, discard the first and last (possibly partial).
2b. **Keep only the lines that could *open* an entry: drop any line beginning
   with a space or a tab, and any empty one.** Steps 3 and 8 measure a *share
   of sampled lines*, so without this a log whose entries carry their own
   lines starves every candidate. **Corrected on 2026-11-29, having shipped
   broken in v1.0** -- backlog item 16. The cliff was at four continuation
   lines an entry: at three, 200 of 200 entries indexed; at four, *none* did,
   and FR-13's override could not rescue it because forcing a format narrows
   the catalogue and leaves step 8's floor in place. The exposed corpus is
   mainstream -- a Java or .NET stack trace, a Python traceback, an MSI log,
   a pretty-printed payload -- and a Windows Event Log channel (§18.2) is
   simply the first source verbose enough to make it unmissable.

   Three properties make it safe, and they are the design rather than
   details of it. The test is **structural and positive** -- indentation,
   decided once from the text before any format is considered -- and
   emphatically *not* "a line no candidate matched", which is the tempting
   version and is circular: it would lift every candidate to 100% and leave
   step 8 unable to reject anything, including a file with no timestamps in
   it. An **unindented** unexplained line therefore still counts against the
   rate, so FR-19 can still answer "I do not know". And when too few
   unindented lines survive to vote with (`MIN_ELIGIBLE_LINES`, 24) the
   filter **stands aside**, because the likelier reading is a format that
   indents every line -- fixed-width columns with leading padding -- where
   indentation carries no information. Measured cost: **24 us** on a 3000-line
   head chunk, once per file.

   The generalisation is worth more than the fix: **a correctness rule
   expressed as a ratio over physical lines is fragile in exact proportion to
   how much text an entry carries.** Nothing warned of it because the corpus
   generator's multi-line scenario stays under four lines, so eight green
   milestones passed over it.
3. For each candidate format, run its regex against each sampled line; record
   match count and, for matches, the byte offset and length of the timestamp.
4. Reject any candidate whose matches produce timestamps outside
   `[1990-01-01, now + 1 year]` — this kills most spurious numeric matches.
5. Rank by match rate, then specificity, then "anchored at offset 0" (preferred).
   **Match rate is rounded to 1% for this comparison, not 0.1%** -- also
   backlog item 16, and independent of 2b. A rate measured over ~300 sampled
   lines has a standard error of a couple of per cent, so ranking on a finer
   margin reads the sample rather than the file. Found on a real Event Log
   channel, where `strace_hms` beat `iso_t_dot_z` **0.7833 to 0.78** purely
   because it is unanchored and also matched clock times inside message text
   -- and `strace_hms` is *dateless*, so step 4's `infer_date` then stamped a
   channel spanning months with the file's mtime. One day, silently, which is
   risk R4 in its purest form: it parses, it is plausible, and it mis-orders
   the whole file. At 1% the two tie and `specificity` decides, which is what
   that field exists for.
6. **Synthesise a layout** by measuring, across the sampled matches, the offset
   and width of every named group. A format's regex says what *may* appear; the
   file says what *does*. `\d{1,9}` fractional digits means the field width is
   not knowable from the pattern, so it is measured rather than assumed, and a
   layout is produced only when the measurements agree. One generic kernel
   (§4.4) is then driven by that layout, so adding a format costs a regex and
   no new kernel. Specifics:
   - The timestamp offset is taken as the **mode**, not by unanimity, requiring
     ≥90% agreement. A stray byte-order mark shifts the first line of a file and
     nothing else; demoting a 2 GB log to the scalar path over one line would be
     absurd. Step 6b makes this safe.
   - A format declaring an `anchor_byte` may instead be located from the first
     occurrence of that byte in each line, which keeps variable-prefix formats
     (Apache and IIS access logs, whose timestamps follow a client address) on
     the vectorised path. Finding every such byte in a chunk at once and
     reducing to one per line is two sorted-array operations, not *n* searches.
   - Every byte inside the timestamp that no group claims is recorded as a
     separator **only if it is constant across the sample**. This makes the
     optional parts of the patterns (`\s?`, `:?`) self-resolving.
   - Any inconsistency means no layout, and the file takes the scalar path:
     ~20× slower, never wrong.
6b. **Validate the layout against the scalar regex path on the sample, and
   discard it on any disagreement.** This is the direct mitigation for risk R4 —
   a format that is silently wrong, parses cleanly, produces plausible
   timestamps, and mis-orders a whole file. A test suite catches that only for
   formats someone thought to test. Three things are checked: the fast path must
   not claim a row the regex rejects; where both produce a timestamp the two
   must be **equal**; and the fast path must not lose meaningfully more rows
   (tolerance 2%). The cost is a few hundred regex searches per file, once. A
   clever kernel nobody checks is a liability, so the check lives in the engine
   and not only in the tests.
7. Record whether the **severity word** also sits at a constant offset, by
   searching each sampled line for a level word and taking the modal offset. If
   ≥90% of the lines that have a level agree on one offset, that offset unlocks
   the vectorised severity path (§10.3); otherwise the source falls back to the
   regex scan, which is 40× slower and does not meet NFR-3. This step was added
   after M0 measured the cost of getting it wrong.
8. If the best match rate is below a floor (default 25%), the file has no
   recognised format → FR-19 (show as timestamp-less, assign manually, or skip).

### 4.4 Extraction — the performance core

This is the mechanism that makes NFR-3 (≥100 MB/s) reachable in pure Python. Risk
R1 is retired here, or not at all.

**Vectorised path** (fixed-position formats — the common case):

```python
chunk        = source.read_range(a, b)                 # ~64MB
buf          = np.frombuffer(chunk, np.uint8)
nl           = np.flatnonzero(buf == 0x0A)             # C-speed line split
starts, lens = ...                                     # from nl; CR stripped

long_enough  = lens >= W                               # see note 1
base         = np.where(long_enough, starts, 0)
idx          = np.empty(n, np.int64)                   # ONE reused scratch index

def col(j):                                            # see note 2
    np.add(base, j, out=idx)
    return buf[idx]

valid = long_enough.copy()
for pos, ch in SEPARATORS:
    valid &= col(pos) == ch
for pos in DIGIT_POSITIONS:                            # see note 3
    v = col(pos) - np.uint8(48)                        # wraps below '0'
    valid &= v <= np.uint8(9)
    d[pos] = v

pair  = lambda a, b: d[a] * np.uint8(10) + d[b]        # see note 4
year  = pair(0, 1).astype(np.int32) * 100 + pair(2, 3)
month, day, hh, mm, ss = pair(5,6), pair(8,9), pair(11,12), pair(14,15), pair(17,18)
us    = (pair(20,21).astype(np.int32) * 100 + pair(22,23)) * 100 + pair(24,25)
sod   = hh * 3600 + mm * 60 + ss                       # second of day

days  = scalar_day_number if one_date_in_chunk else days_from_civil(...)  # note 5
ts    = (days * 86400 + sod) * 1_000_000 + us
```

**Five details that are the difference between 97 and 149 MB/s**, all established
by the M0 benchmark rather than reasoned about:

1. **The length guard removes the need to clip.** Every line in `starts` is
   terminated, so a line whose length clears `W` is guaranteed in range. Short
   lines are redirected to offset 0, read garbage, and are excluded anyway. A
   `np.clip` per column cost ~25% of the kernel.
2. **Gather one column at a time into a reused index.** The obvious `(n, W)` 2D
   form needs a 208MB `int64` index at 1M lines, which makes the kernel
   memory-bound.
3. **One unsigned comparison per digit, not two.** For a byte below `'0'` the
   subtraction wraps to ≥246, so the upper bound alone rejects it — and the
   subtracted value is then reused as the digit, saving 20 further passes.
4. **Combine digit pairs in 1-byte lanes** before widening; two digits fit a
   `uint8` (≤99).
5. **Constant-date fast path.** A 64MB chunk of one log almost always covers a
   single calendar day, so `days_from_civil` runs once as a scalar instead of per
   line — it was 75ms of a 511ms kernel. Date constancy is tested over *valid*
   lines only, because continuation lines hold arbitrary bytes. A chunk crossing
   midnight falls back to the vector form, which is still exact.

No Python-level loop over lines, no regex, no `datetime`. Every operation is a
NumPy kernel over the whole chunk. Entries then fall out directly:

```
entry_lines  = np.flatnonzero(valid)   # <- line ordinal within the chunk
entry_starts = starts[entry_lines]     # lines with a timestamp start an entry
entry_ts     = ts[entry_lines]         # continuation lines are the gaps between them
entry_lineno = entry_lines + chunk_base_line + 1      # 1-based, file-wide
```

— which gives FR-15 (multi-line attachment) for free, vectorised, with no special
case. `off` is `entry_starts` plus the chunk base; the last entry of a chunk is
closed by the first entry of the next.

**`line_no` costs nothing to compute.** `np.flatnonzero(valid)` *is* the line
ordinal of each entry within the chunk — the same array already needed to select
entry starts. Adding the chunk's base line number and 1 makes it the file-wide
1-based line number required by D9. The only extra work is the cross-chunk fixup
in §5.2.

**Scalar fallback** per line, used only for `~valid` lines and for
non-fixed-position formats: the compiled regex, then integer arithmetic (still not
`strptime`). Lines that fail both are continuations.

Transient memory is bounded by the chunk: the reused scratch index plus the
per-column byte arrays for a 64MB chunk of ~1M lines is ~30MB.

**Measured (M0):** 149 MB/s on a 2019 Coffee Lake core, against 14 MB/s for a
per-line compiled regex and 3.2 MB/s for `datetime.strptime` — the approach
logmerger uses today. The fast path is ~47× `strptime`.

### 4.5 Inference and rollover (FR-14)

Two catalogue formats do not write a complete timestamp, and **the direction of
inference decides whether the answer is right**. logmerger anchors from
`st_ctime` and infers *forwards*, which mis-years every pre-January line of a
file spanning New Year: December entries get January's year, landing eleven
months in the future and scattering to the far end of the merged view. LogWeave
anchors at the **tail**, from `mtime`, and walks **backwards** — the last entry
is the one whose date can actually be pinned down, because the file was last
written at `mtime`.

Because the year is unknown, the extraction kernel cannot produce a `wall_us`
for these formats at all. It returns the civil *components* instead, and the
indexer completes them once the whole file has been seen — inference is global
to a file, so it cannot be done per chunk.

- **Yearless** (syslog `Mon DD HH:MM:SS`): a rollover is a point where the month
  jumps backwards by **at least 6 months** between consecutive entries. The
  per-entry year is `anchor_year - total_rollovers + cumsum(rollovers)`. The
  anchor year is `mtime`'s, less one if the final entry's month/day is later in
  the calendar than `mtime`'s — the last write is an upper bound.
- **Dateless** (strace `HH:MM:SS.ffffff`): the same shape one level down. A
  rollover is a backwards jump of **at least 12 hours**, and the anchor is
  `mtime`'s date, less a day if the final entry's time of day is after
  `mtime`'s.
- **The minimum-jump guards are load-bearing.** Without them two entries logged
  a millisecond out of order across a boundary read as a rollover and shift a
  whole year, or day, of entries — and the result looks entirely plausible.
  That failure is silent, which makes it part of risk R4.
- `mtime` must be supplied as **naive local `wall_us`**, not a UTC epoch (D1).
  `st_mtime` is an epoch, so the caller converts with
  `civil.epoch_us_to_wall_us`. Mixing the two shifts a file by the local UTC
  offset, which looks fine almost everywhere and mis-years a syslog across New
  Year; the parameter is named `mtime_wall_us` to make the mistake hard to
  repeat.
- Both set `flags` bit 4 so the UI can show that these timestamps are inferred,
  and a manual anchor date is offered per source.
- `tests/unit/test_rollover.py` holds this honest, including the logmerger bug
  written as a test that must fail if the forward approach is ever adopted, and
  the corpus carries `newyear_syslog.log` and `midnight_strace.log` whose mtimes
  the generator sets to their last entry so the anchor is faithful.

### 4.6 Out-of-order files (FR-16)

Monotonicity is checked once per source at build time. If `ts` is not
non-decreasing, a stable `order` permutation is built and stored, and all merge
reads for that source go through it. No other code needs to know. Tests use
logmerger's existing out-of-order corpus (`tests/log1_ooo_*.txt`).

---

## 5. Indexing pipeline

### 5.1 Stages

```
detect format (§4.3, ~400KB sampled)       ──►  ~5ms   ──► UI can show a format badge
index head chunk (64MB)                    ──►  <200ms ──► FIRST SCREEN PAINTS (NFR-1)
index remaining chunks, parallel            ──►  background, progress reported
build density histogram (§8.1)              ──►  folded into the chunk passes
check monotonicity, build `order` if needed ──►  one vectorised pass
write sidecar, build MergeIndex checkpoints ──►  §6.2
```

The first screen never waits for a full index. The view is usable from the head
chunk onward, and the scrollbar range and strips grow as indexing proceeds.

### 5.2 Chunking

Chunks are 64MB, aligned **down** to a line boundary — a worker reads an extra
1KB past its nominal end to find the next `\n`, so chunk boundaries never split a
line, and chunks are therefore fully independent.

**Line-number fixup.** A worker does not know how many lines precede its chunk, so
it writes `line_no` relative to its own chunk and returns its line count. Once all
chunks are done, the parent takes a prefix sum of those counts and adds each
chunk's base to its `line_no` slice — one vectorised add per chunk over the
memmapped array, a few milliseconds for a 1GB file. This is the only ordering
dependency in an otherwise fully parallel build, and it is why `line_no` is stored
rather than derived on demand.

### 5.3 Parallelism and the GIL

Indexing is CPU-bound and the hot kernels are mixed: NumPy releases the GIL, but
`re` does not. Threads would therefore serialise the regex work.

**A `ProcessPoolExecutor` is used, with workers writing directly into the
memory-mapped sidecar arrays.** Bulk data never crosses a process boundary; a
worker returns only a small summary (entry count, min/max ts, histogram deltas).
The pool is created warm at application start, because Windows `spawn` costs
100–300ms per worker.

Files are indexed concurrently, and chunks within a file are indexed concurrently.

> If free-threaded Python 3.14 plus free-threaded NumPy and PySide6 wheels prove
> solid, this becomes a thread pool with no other change. The process pool is the
> portable choice today.

**As built (M2b).** `logweave/session/prepare.py`, one file per worker. A worker
does not write into arrays the parent holds; it calls `open_index`, which writes
a sidecar, and returns a `Prepared` summary of a few hundred bytes. The parent
then opens the same path and maps that sidecar. The effect SPEC asked for --
bulk data never crossing a process boundary -- holds literally, and the parent
never has to coordinate concurrent writers into one array.

Measured on 4 x 104.9MB (12 cores, 4 workers): **27.9MB/s in process, 61.7MB/s
pooled, a 2.21x speedup.** Not 4x, because once a few cores are reading the
build is memory-bandwidth-bound, and the four workers share one disk.

The pool is **not** created warm at application start. It is started per batch,
and only when there are at least 32MB to index across more than one file
(`PARALLEL_THRESHOLD`): below that, spawning an interpreter and importing NumPy
costs more than the indexing. Starting it warm would pay the spawn cost on every
launch including the overwhelmingly common one -- reopening a cached set, which
indexes nothing at all.

**Chunks within a file are still indexed serially.** A chunk cannot be indexed
without the carry state from the chunk before it: the open multi-line entry, the
inferred year, the rollover count (§5.2). Splitting one file means either
speculating about the carry or stitching it afterwards, and neither is needed to
meet NFR-5 -- the window stays responsive because the work is in another
process, not because it is spread across cores. A single multi-gigabyte file
therefore still indexes at one-core speed, which is the honest limit of M2b.

### 5.4 Sidecar cache (PRD Q8)

Location: `%LOCALAPPDATA%\LogWeave\index\` (`$XDG_CACHE_HOME/logweave/index` on
Linux, `~/Library/Caches/LogWeave/index` on macOS).

Filename: `<blake2b-16 of canonical path>-<size>-<mtime_ns>.lwi`.

Layout: a JSON header (length-prefixed) followed by the arrays, each page-aligned
so they can be `np.memmap`-ed directly with zero copy.

```json
{ "format_version": 1, "parser_version": 7,
  "source": {"path": "...", "size": 2147483648, "mtime_ns": ..., "file_id": "..."},
  "head_sha": "<blake2b-16 of the first 64KB, or of the whole file if smaller>",
  "head_len": 65536,
  "ts_format": "YMDHMSdotF", "confidence": 0.997, "encoding": "utf-8",
  "entries": 10342118, "lines": 11904233, "indexed_to": 2147483648,
  "monotonic": true, "has_order": false, "lineno_saturated": false,
  "open_method": "share_all",
  "hist": {"bucket_us": 1000000, "t0": ..., "buckets": 86400},
  "arrays": [{"name":"off","dtype":"uint64","len":10342119,"offset":4096},
             {"name":"ts","dtype":"int64","len":10342118,"offset":...},
             {"name":"flags","dtype":"uint8","len":10342118,"offset":...},
             {"name":"line_no","dtype":"uint32","len":10342118,"offset":...}]
}
```

**As built (M5).** The header above is the full design. What
`logweave/index/sidecar.py` writes today is that minus the fields no
implemented feature reads: `file_id`, `lineno_saturated` and `open_method` are
absent, and `layout`, `message_offset` and `severity_offset` are present -- the
layout because an append has to index the tail with the *same* layout the
prefix was indexed with (§5.4 below), the offsets because they are what the
view slices a row by. `hist` arrived at M5 and carries `{t0, bucket_us,
buckets}` plus a `hist` entry in `arrays`, which is the one two-dimensional
array in the file and so the one that records its `shape` -- a header
disagreeing with its data is refused rather than reshaped on faith, because a
silently transposed overview looks like data and is noise. A `format_version`
bump retires every older sidecar, so the header may grow freely; M5 bumped it
to 3, because rebuilding a missing histogram on open means reading every
timestamp back out of the mapping, which is the work the cache exists to
avoid.

**Validation and partial reuse.** A sidecar is reusable if `parser_version`,
`format_version` and `head_sha` match. Then:

- size and mtime unchanged → fully valid, reopen is a memmap (NFR-4, < 2s for 10GB).
- size **grew**, `head_sha` unchanged, and the byte at `indexed_to - 1` is still a
  line terminator → the index is valid **for its prefix**; only the appended region
  is indexed. This is what makes reopening a growing production log fast, and it is
  the same code path as follow (§7.3).
- size **shrank**, or `head_sha` changed → discarded, full re-index.

An LRU sweep enforces a configurable cap (default 10GB), with "clear cache" in the
UI (NFR-22). Eviction is by access time, not creation time: the set of logs
someone keeps coming back to predicts what they will open next far better than
the order they first opened them in.

**As built (M9), and the gap 1.1 closes.** `sidecar.sweep()` is implemented and
unit-tested -- LRU by `st_atime`, `DEFAULT_CAP_BYTES = 10 GiB` -- and **nothing
in the application calls it**. So the cap above is neither enforced nor
configurable: it is a module constant with no setting behind it. What deletes a
sidecar today, in full, is `_prune_older` on a successful write -- which retires
the previous sidecar *for that same path* -- and `MainWindow.clear_cache` behind
File -> Clear Index Cache, which deletes every one of them. There is no third
thing, and nothing ages out.

**The cap is also not the leak.** A sidecar is keyed by path, size and mtime, and
`_prune_older` fires only when that same path is indexed again, so a log that is
deleted, renamed or moved leaves a sidecar nothing can supersede and nothing will
revisit. Measured after one day of benchmarking against another editor: 671 MB in
`%LOCALAPPDATA%\LogWeave\index`, **667 MB of it indexing a throwaway 2.1 GB
corpus under `C:\temp`** -- a sidecar runs about 30% of log size at the corpus's
90-byte lines. An LRU sweep would have evicted none of it until the cache crossed
10 GB, because every entry had been read minutes earlier. Orphan eviction is
therefore a **separate pass** from the cap rather than a mode of it, and both are
`BACKLOG.md` item 13.

**`head_len`, and why the head hash is not a fixed window.** The digest is
compared over the number of bytes the sidecar recorded, not over a fixed 64KB.
A log under 64KB would otherwise hash its entire contents, so appending a line
would change the digest, growth would be indistinguishable from rotation, and
the append path could never fire for a young file -- precisely the file someone
is tailing. The size comparison is made *before* the head comparison, so a
truncated file is reported as "file shrank" rather than as a changed head.

**Retiring a superseded sidecar.** Size and mtime are in the filename, so a
growing log earns a new sidecar on each reopen; the old one is pruned after a
successful write. On Windows that prune fails silently while the old sidecar is
still memory-mapped, so `FileIndex.release()` drops the mappings as soon as the
prefix has been spliced into the new index. Without it a log revisited a few
times leaves a near-full-size cache entry per visit and the LRU sweep spends its
whole budget on dead copies of one file.

**Measured (M2b).** On a 104.9MB, 1,580,073-entry log:

| | measured |
|---|---|
| First index (cold, single process) | 3.91s, 26.8MB/s |
| Warm reopen, steady state | **6.6ms** per file, independent of size |
| Sidecar size | 33.2MB, **21.0 bytes/entry** |
| 10GB set, warm, 10 files | 0.07s (NFR-4 budget 2.0s) |
| 10GB set, warm, 100 files | 0.66s (NFR-4 budget 2.0s) |

A warm reopen costs a stat, a 64KB hash and a memory map -- all per *file*, none
per byte -- which is why the budget is met with two orders of magnitude to spare
and why the number of files matters and their size does not.

21.0 bytes/entry is exactly `off` (8) + `ts` (8) + `flags` (1) + `line_no` (4).
The sidecar's size relative to the log therefore depends entirely on mean entry
length: 32% of this corpus, whose entries average 66 bytes, and about 4% of a
production log averaging 500.

---

## 6. Merge engine

### 6.1 The problem

Random access to merged row `i` must be O(1)-ish (NFR-5, NFR-6) across up to
2×10⁹ rows (NFR-15), while resident memory stays under 500MB (NFR-7). Materialising
the merge order costs 8 bytes a row — 16GB at the top of the range. Not viable.

### 6.2 Checkpointed k-way merge

The merge order is fully determined by the per-source `ts` arrays, the sort key
being `(ts + skew, source_order, entry_index)` (FR-17: ties break by file-open
order, then line number). So the order need not be stored — only enough state to
**resume** the merge at intervals.

Every `C = 4096` merged rows, store a checkpoint:

```python
class Checkpoint:
    row:     int          # = c * C
    ts:      int64        # timestamp at this row
    cursors: uint32[k]    # next unconsumed entry index, per source
```

Cost: `N/C` checkpoints × (8 + 8 + 4k) bytes. For 100M rows and 8 sources:
**~1.7MB**. For the 2×10⁹-row limit with 8 sources: ~34MB. Trivially resident.

**`row_at(i)`** → binary-search the checkpoints for `c = i // C`, then replay the
merge forward at most `C` steps from `cursors[c]`. The replay is vectorised: take
the next ≤C entries of each source's `ts` slice, `np.lexsort` the small combined
array, and get all 4096 rows of the block at once (~1ms). The block is then held
in a **BlockCache** (LRU, 64 blocks × 4096 × 8B = 2MB), so painting ~60
consecutive rows costs one replay, amortised to nothing while scrolling.

**`time_to_row(t)`** → `sum(np.searchsorted(src.ts, t - src.skew) for src in srcs)`,
which is O(k log n) with no replay at all: a handful of microseconds. This is
NFR-6, and it is why the timeline strip can seek instantly.

**`row_to_time(i)`** → `row_at(i).ts`.

### 6.3 Building the checkpoints

The build is **embarrassingly parallel**, because `time_to_row` gives an exact row
number for any time, so any time window can be processed independently with exact
global row numbering.

1. Split the global time span into windows each estimated (by `searchsorted`) to
   hold ~1M rows.
2. Each worker, for its window: slice each source's `ts`, build a combined
   `(ts, source_order, entry_index)` array, `np.lexsort` it, and emit the
   checkpoints whose row numbers fall inside the window.
3. Concatenate. Checkpoint row numbers are exact by construction.

For 100M rows: ~100 windows × ~150ms ≈ 15s single-threaded, ~2s across 8 workers,
with peak transient memory per worker of ~24MB. Re-running it is also how a
changed skew offset (D2, FR-18) is applied — and because the per-window work is
independent, only the affected windows need rebuilding when one source grows.

**A skew change applies every offset in one rebuild, not one per source.**
`set_skews` takes the whole mapping because the rebuild is the entire cost of a
skew and nothing reads the checkpoint table between one source and the next, so
the intermediate builds are not states anybody observes: they are discarded
passes over every timestamp in the set. M8a's offset dialog made that
load-bearing by handing over every row it holds at once, changed or not.
Measured at 8 files and 2.0 M merged rows, the loop it replaced cost 2047.6 ms
against 253.2 ms, a factor of exactly N. `Session.set_skews` matters for the
same reason twice over, because it forwards to every merge and a filtered
session has two.

#### As built (M9) -- threads, and what the cut actually costs

Built, measured, and two of the three claims above needed correcting.

**The cut is exact because of where it lands, not because of a check after.**
A boundary is a time found with `searchsorted(..., side="left")`, so it always
falls at the start of a run of equal timestamps and no entry outside a window
can interleave with one inside it. Window `j` holds the entries in
`[t_j, t_j+1)`, its first row is `time_to_row(t_j)`, and nothing is reconciled
afterwards. That is also why the parallel build needs none of the `bound`
bookkeeping the sequential `_scan` carries.

**Threads, not a `ProcessPoolExecutor`** -- a deliberate departure from 13.
5.3 reaches for processes because indexing runs `re`, which holds the GIL. This
build is pure NumPy and `np.lexsort` releases it, measured at **5.35x across 8
threads**. Threads also leave the sources' mapped arrays and `Selection` objects
shared instead of pickled, which is what makes a *filtered* merge (11.2)
parallelise with no extra machinery.

**Measured, 8 files and 12.0 M merged rows, 12 cores:**

| | measured |
|---|---|
| Sequential build (what it replaced) | 1465.6 ms |
| New build, `workers=1` | 1490.4 ms |
| New build, `workers=8` | **442.4 ms** |
| **Warm reopen of the set, before** | **1554.9 ms** |
| **Warm reopen of the set, after** | **473.8 ms** |

**3.3x, not the ~7.5x this section implied**, and the estimate of ~2 s per 100M
rows was optimistic: at 39.5 ms a million rows a reopen crosses NFR-4's 2.0 s at
roughly **50M rows**, where before it crossed at about 15M. The ceiling is memory
bandwidth, the same one 5.3 measured for indexing, where four workers bought
2.21x of a possible 4 -- `lexsort` scales 5.35x on data already in cache and
rather less when it is streaming 96 MB of timestamps out of mapped sidecars.

Two things found by measuring that would not have been guessed:

* **Cut candidates must be sampled per source, not proportionally to source
  size.** A cut is a *time*, and a time sampled from any one source is a cut for
  the whole merge, so the granularity is set by how finely each source is
  sampled on its own. Proportional shares read correctly and are not: eight
  nodes of one service cover the same span, so their samples land at the same
  instants and collapse, and 2.0 M rows asking for ten windows got five -- the
  build stopped scaling past four threads with four of them idle.
* **Windows want to be large.** Cutting finer costs time rather than saving it:
  at 2.0 M rows and 8 threads, 5 windows of 400k came in at 74 ms against 235 ms
  for 160 of 12.5k, because each window pays its own per-source searches, slices
  and concatenate, and many small NumPy calls buy GIL hand-offs rather than
  parallelism. `BUILD_WINDOW_ROWS` is therefore 1M -- this section's own figure,
  and the one that holds a worker's transient arrays near 24MB.

The sequential `_scan` stays, because the follow path resumes from a checkpoint
with it (6.4). That makes it an oracle that cannot rot: it is exercised on every
append, it reaches the answer a different way, and
`tests/unit/test_merge.py` asserts the two agree **row for row** on every table
-- including long tie runs, a file occupying none of another's span, a filtered
merge, skewed sources and a disabled source.

**A cost found after it landed.** The parallel build makes a pre-existing race
pre-existing access violation fire far more often: 1 in 5 runs of
`tests/ui/test_indexing.py` at the previous commit, 4 in 5 with eight workers,
measured. It did not cause it — serial and HEAD crashed at the same rate — but
it widened the window the race needed, and in doing so made it reproducible
enough to find. Three causes, all the same shape: the window released an object
while the thread living on it was still in use. The load-bearing one was
`self._worker = None` in `_indexing_finished`, which dropped the last Python
reference to a parentless `QObject` from the main thread while the worker thread
was still unwinding the `finished` emission that had invoked the slot — PySide
owns such an object and deletes it on refcount zero, so the thread read freed
memory. Fixed, 0 in 30 runs against 2 in 20 before; see item 0 of
`docs/BACKLOG.md`, which also records how a misread `faulthandler` dump sent the
investigation after the main thread's stack instead of the faulting thread's.

**The floor the schedule cannot reach.** A window holds all of its own entries
while it sorts them, so a merge whose timestamps are all equal cannot be cut:
it collapses to one window and costs what the sequential build costs. `_scan`
has the same floor, doubling `take` until it can commit. It is a property of the
data, not of the parallelism.

### 6.4 Incremental update under follow (FR-21)

Appended entries almost always have timestamps at or after the current tail, so:

- **Fast path** — new entries sort after the last checkpoint: extend the final
  partial block and append checkpoints. O(appended), no rebuild.
- **Slow path** — an appended entry sorts earlier than the current tail (a lagging
  writer, or a corrected skew): invalidate checkpoints from the affected time
  onward and rebuild only those windows. Row numbers after the insertion point
  shift, so the view holds its position by **timestamp**, not row number — which is
  the correct behaviour anyway when scrolled back in history.

A small **pending tail buffer** holds entries from the last ~2 seconds of wall
clock before committing them, which absorbs ordinary writer lag without ever
taking the slow path.

#### As built (M6) — `MergeIndex.extend_checkpoints`

**There is no fast path and no slow path, because there is only one rule and it
produces both.** Let `t` be the earliest timestamp among the appended entries.
Every merged row before the last checkpoint with `cp_ts < t` has a timestamp
below `t`, so no appended entry can sort before it; the merge resumes from that
checkpoint's cursors and re-derives everything after it.

For an ordinary tail that checkpoint is the last one, and the work is the
appended rows plus at most 4096 rows of re-merge — the fast path, arrived at
rather than special-cased. For a writer whose clock is behind, the resume point
is further back and the cost rises in proportion to how far out of order it is,
which is the slow path. Two code paths would have meant two copies of the commit
rule, and a copy that drifted would produce a merge whose order depended on
whether the file had been followed or reopened.

Measured on 2,003,000 rows across 8 sources (the committed baseline's shape):

| | |
|---|---|
| full rebuild | 274 ms (7.3 Mrow/s) |
| extend, ordinary tail | **0.72 ms** — 381× cheaper |
| extend, one entry backdated 30 s | **2.3 ms** — 121× cheaper |

A rebuild per tick would miss FR-21's 200 ms by itself on a 10 M-row set, which
is the size at which people actually tail things.

**The pending tail buffer is not implemented, and is not needed.** Its purpose
was to keep the slow path from being taken by ordinary writer lag; since the
"slow path" costs a millisecond on a 400 k-row merge, holding every line back by
two seconds to avoid it would trade a measured millisecond for a visible delay
on every line. SPEC 7.3's partial-line rule is a different mechanism with a
different purpose and *is* implemented.

What **is** needed, and was not in this section: the appended entries are entry
indices `[seen, n)`, which is a slice of the index's raw `ts` but not of the
merge's `ts_sorted`. In a file that was not time-ordered (§4.6) a backdated
append shifts every sorted position after it, so reading the tail of
`ts_sorted` reports a timestamp far too high and resumes far too late.

#### The row-to-time anchors under append

The anchor stride is derived from the row count (§8.3), so it coarsens as the
merge grows — and anchors kept from before the resume point were recorded at the
older, finer stride. Left alone they accumulate for as long as the file is
followed. They are decimated back under `2 × ROW_TIME_ANCHORS` whenever they
exceed it, which is safe because `row_times` interpolates between whatever
anchors exist and does not assume even spacing. The ones kept stay exact.

### 6.5 Enabling and disabling sources (FR-9)

A disabled source is dropped from the cursor set and the checkpoints are rebuilt —
a few seconds at the top of the size range, run in the background with the old
index still serving paints. Its `FileIndex` and sidecar are untouched, so
re-enabling is immediate.

**The dock carries no width floor of its own.** The source panel is a
`QDockWidget` holding a `QListWidget`, and the window sets no minimum on
either beyond `setMinimumWidth(1)` on the list — which is there to *remove*
one, since `QAbstractScrollArea.minimumSizeHint` would otherwise stop a drag
at ~58px. Someone who wants the panel down to a sliver of lane colours and
tick boxes, with the width given back to the log, gets it. What is left is
Qt's own: `QDockWidgetLayout` takes the larger of the content minimum and the
title bar's, so the drag stops at **60px** measured against this theme — the
frame plus the close and float button slots. Below that means replacing the
title bar with a `setTitleBarWidget` of ours (42px measured, at the cost of
the title text and the close button), which is not worth it while
**View ▸ Sources** already hides the dock outright.

---

## 7. Follow engine

### 7.1 Opening files without breaking the writer (NFR-20)

**A real trap worth stating plainly.** Python's `open()` on Windows requests
`FILE_SHARE_READ | FILE_SHARE_WRITE` but **not** `FILE_SHARE_DELETE`. A file held
open that way cannot be renamed or deleted by its writer — so merely watching a log
would make the application's own rotation fail. That is unacceptable (NFR-20).

`source/winfile.py` therefore opens via `ctypes` `CreateFileW` with
`GENERIC_READ`, `FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE`, and wraps
the handle with `msvcrt.open_osfhandle` to get a normal Python file descriptor. On
POSIX, ordinary `open()` already has these semantics.

### 7.1.1 Exclusively-locked files (FR-4a, Q10)

Some Windows applications open their log with no sharing at all, so even the
share-everything open above fails with `ERROR_SHARING_VIOLATION`. The instruction
is to try as hard as possible, so `winfile.py` escalates through a ladder and
stops at the first rung that works:

| # | Technique | Needs | Notes |
|---|---|---|---|
| 1 | `CreateFileW` with all three share flags | — | The normal path. Works for the large majority of writers, including anything using the CRT or .NET defaults. |
| 2 | Retry briefly with backoff (3 attempts over ~300ms) | — | Clears transient violations from antivirus scanners and indexers, which are a common false positive. |
| 3 | `FILE_FLAG_BACKUP_SEMANTICS` with `SeBackupPrivilege` enabled for the thread | Backup Operators or Administrators | Bypasses the sharing check the way a backup agent does. Privilege is enabled only for the open and dropped immediately after. |
| 4 | Read from a **VSS shadow copy** of the volume, created on demand | Administrator | Gives a consistent point-in-time snapshot. Expensive and non-live: the snapshot does not grow, so **follow is disabled** for a source read this way, and the UI says so rather than silently showing a frozen tail. |
| 5 | Give up | — | Report the failure, naming the rung that failed and what elevation would buy, and leave the rest of the session working (NFR-21). |

Rung 4 is offered, never automatic — it creates a system-wide snapshot, so it
requires explicit confirmation. Each rung's outcome is recorded on the source and
shown in the source panel, because a user needs to know whether they are looking
at a live file or a frozen snapshot. Risk R9 records that rungs 3 and 4 may simply
be unavailable to a non-admin user.

### 7.2 Identity, rotation, truncation (FR-23)

Path is never used as identity. `SourceIdentity` is:

- Windows: volume serial number + 64-bit (or 128-bit) file index, from
  `GetFileInformationByHandle` / `FILE_ID_INFO`.
- POSIX: `(st_dev, st_ino)`.
- Plus `size` and the `head_sha` of the first 64KB, as a cross-check.

| Observation | Interpretation | Action |
|---|---|---|
| Same identity, size grew | Normal append | Index the appended region (§7.3) |
| Same identity, size shrank | Truncated in place | Keep history in the view, mark the discontinuity, re-index from 0 into a new index generation |
| Path now resolves to a **different** identity | Rotated | Keep the old index as a frozen source; open the new file as a successor and continue following it. Per PRD Q7 they remain distinct sources in v1 |
| Path gone, identity still open | Rotated away or deleted | Keep reading the open handle to EOF, then mark stale (FR-25) |
| Identity unreachable (share dropped) | Disconnect | Mark stale, retry with backoff, keep history viewable (FR-25) |

#### As built (M6) — the order of the table matters

The table's rows are not mutually exclusive, and the implementation originally
tested them in the order written, which was wrong. A writer that appends its
last lines and *then* rotates satisfies "size grew" and "the path resolves to a
different file" in the same poll; returning on the size meant the rotation was
never noticed — and for `copytruncate`, where the old handle keeps growing, never
noticed at all.

`FileSource.detect_change` therefore checks the **path before the size**.
Nothing is lost by preferring the rotation, because its prescribed action is to
read the open handle to EOF first, which `FollowEngine._rotate` does before
freezing the source.

#### FR-23's "without losing already-read history" — what is and is not achievable

* **Rotation**: achieved completely. The renamed file still exists and the open
  handle still serves it, so the frozen source stays fully readable.
* **Deletion**: achieved. Same handle, same bytes; only the name is gone.
* **Truncation in place**: **not achievable, and deliberately not attempted.**
  The bytes are gone from the disk. There is one accidental way to keep them — a
  live `mmap` keeps truncated pages readable — and taking it would mean holding
  the mapping that NFR-20 forbids, because Windows then refuses the writer's own
  truncating reopen (see §7.5). Breaking the writer to keep a scrollback is the
  wrong trade. The source is re-indexed from zero into a new generation and the
  discontinuity is reported.

### 7.2.1 Rotation and aliases (FR-29)

After a rotation both sources have the same origin path, so §FR-29's
shortest-unique rule cannot distinguish them: it produces `svc` and `svc~2` and
leaves the reader to work out which is yesterday's. Both names are therefore
assigned outright — `svc (rotated)` for the frozen one, and the name the user
opened for the live one.

### 7.3 Incremental read

The **partial-line rule**: a read that does not end at a line terminator must not
produce an entry. Bytes after the last terminator are held in a pending buffer and
prepended to the next read. Without this, a half-written line is indexed as a
truncated entry and then duplicated when the writer finishes it.

Appended regions are indexed by exactly the §4.4 kernels, just on a smaller chunk.

#### As built (M6) — the rule needed code in two places, not one

`build_index` already honoured half of it: the line splitter only emits
terminated lines, so an unterminated final line never opens an entry.

The half it did not honour is the **extent**. `off[-1]` is set to the size the
indexer was given, so a file ending mid-line produces

    off = [0, 35, 103]    n = 2, indexed_to = 103

where those 103 bytes include 32 bytes of half-written line. Two silent
consequences: the last entry's range runs to 103, so the view shows the previous
entry with the start of the next one stuck to it; and a follow append resumes at
103, so when the writer finishes the line its *remainder* becomes an entry of its
own. The row appears twice — once as a fragment of its predecessor, once as its
own tail.

`index/appending.py` supplies the missing half:

* `safe_end(source, start, end)` — the largest offset that follows a terminator,
  found by scanning backwards in 64 KB blocks, or `start` if there is none.
* `trim_to_line(source, index)` — pulls an existing index's extent back to that
  cut. Called once when a source starts being followed, because the index a
  session starts with was built against a live file and its last line is usually
  half written.

Nothing is buffered in memory. The bytes are still in the file; the resume offset
is the only state needed to come back for them.

#### What an append costs

The tail is `build_index` over the appended bytes plus a splice, and the splice
concatenates the whole of both sides — O(entries), ~21 bytes an entry. Measured
at **13 ms on a 2 M-entry index**, which is inside NFR-8 but is the one term in a
tick that scales with how much log is already open. A chunked index that appends
in place would remove it; that is §14.2 work, and the number above is why it has
not been done yet rather than a reason it should not be.

### 7.4 Watching

| Source kind | Mechanism | Latency |
|---|---|---|
| Local file | `ReadDirectoryChangesW` on the parent directory, filtered to the file, debounced 50ms | < 100ms |
| UNC / SMB | **Polling** `stat` at 250ms (configurable). Change notifications over SMB are unreliable and cannot be trusted (D5) | < 350ms |
| SSH / SFTP | Polling `stat` at 1s, adaptive: faster while the file is actively growing | < 1.2s |
| Linux / macOS | `inotify` / `FSEvents` via `watchdog`, with the poller as fallback | < 100ms |

NFR-8 (200ms) is met for local files. UNC and SSH are documented as poll-bounded;
the poll interval is exposed per source.

All watchers run off the UI thread and deliver `ChangeEvent`s onto the Qt event
loop through a queued connection.

#### Corrected at M6 — one mechanism, polling at 150 ms

**The table above has four mechanisms, three of them platform-specific, and the
premise that justified them is wrong.** It reserved `ReadDirectoryChangesW` for
local files because polling fast enough to meet NFR-8 was assumed to be too
expensive. A probe is one `os.stat`, measured at **12 µs**; eight sources cost
**138 µs a pass**, which at a 150 ms interval is **0.09% of one core**.

So `source/poller.py` polls every source at 150 ms, on one shared thread, and
NFR-8 is met on local files by the portable mechanism. `ReadDirectoryChangesW`
would buy latency that is already inside budget, at the cost of a Windows-only
path with its own failure modes; it is not implemented and is not planned.

Two details the table did not have, both of which matter:

* **The probe is `os.stat`, not `path_identity()`.** `path_identity` opens the
  file, and a log held exclusively by its writer (§7.1.1) refuses that open — so
  polling it that way would report a live source gone every 150 ms. `os.stat`
  reads directory metadata and opens nothing, which also means the watcher is
  structurally incapable of violating NFR-20.
* **The kinds on a `ChangeEvent` are provisional.** The probe sees four numbers
  and names the likely change from them; "same size, mtime moved" could be a
  rewrite or an append the stat raced, and only a re-hash of the live head can
  tell. The follow engine treats an event as "look at this source now" and calls
  `detect_change` on the owner thread, which can look at the file properly. A
  spurious event costs one `detect_change`; a mis-named one costs nothing.

One source of truth for the threading rule, restated because it is the only
thing here that can corrupt state rather than merely be slow: **the watcher
callback records a source id and returns.** All indexing, merging and repainting
happens in `FollowEngine.apply`, called from the thread that owns the session.

### 7.5 Mapping and rotation — measured (M6, NFR-20)

A local source is read through one `mmap` (§3.1), and share flags do not govern
mapped sections. Measured, on Windows 11:

| Operation by the writer | With our mapping held | Unmapped |
|---|---|---|
| append | works | works |
| rename away (`MoveFileEx`) | works | works |
| delete | works | works |
| `ReplaceFileW` over the path | works | works |
| truncating reopen (`CREATE_ALWAYS`) | **fails, ERROR_USER_MAPPED_FILE** | works |
| `MoveFileEx` *replace* over the path | fails, ERROR_ACCESS_DENIED | fails |

The truncating reopen is what `open(path, "w")` and
`logging.FileHandler(mode="w")` do when an application restarts, so a source held
mapped while being followed makes its writer's own rotation fail. NFR-20 forbids
that, so **`FileSource.unmap()` is called when following starts** and reads become
positional from then on.

The cost is small and was measured before the decision: a 60-row paint over a
200 k-line file is **43 µs mapped against 660 µs positional** — 15× worse per
read, and still 4% of a 16 ms frame (NFR-5). Everything bulk reads in chunks
rather than rows, so one syscall covers a megabyte there. The mapping is kept for
the initial index, which is the pass that actually reads the whole file.

The last row is not ours to fix. `MoveFileEx` with `MOVEFILE_REPLACE_EXISTING`
fails against a destination held open by *any* reader — a plain
`open(path, "rb")` blocks it identically. `ReplaceFileW` is the API Windows
provides for that swap and it succeeds, so every rotation style a writer can
actually use is permitted.

---

## 8. Overview strips

The timeline (D4, FR-33) is fed by **one** precomputed structure, which is what
keeps risk R3 contained: a repaint is a re-aggregation of a small array, never a
scan of the log.

**Amended at M8a.** That sentence said "both strips", and it is no longer true of
the minimap. §8.3's text map reads the *text* of a few hundred entries around the
viewport, because what it draws is the shape of the lines and no histogram can
answer that. R3 stays contained for a different reason there: the window is
bounded by the strip's height divided by the zoom, not by the size of the log, and
the entries in it are the ones the session has already decoded for the view beside
it. The histogram still feeds the timeline, and still feeds the minimap at the
`Fit` zoom.

### 8.1 Density histogram

Built during indexing, per source, stored in the sidecar:

```
bucket_us = max(1_000_000, ceil((span_us + 1) / 65_536))   # ≥1s, whole seconds
hist      = uint32[buckets, 8]                              # counts per severity class
```

Computed vectorised: `b = (ts - t0) // bucket_us`, then `np.bincount` on
`b * 8 + sev` (measured 50.8M entries/s in the prototype and 38.2M/s shipped,
and faster either way than `np.add.at`).

**Corrected at M5, twice.**

**(1) The bucket cap is 65,536, not a million.** This section originally said
`span_us // 1_000_000`, capped at 1M buckets, and in the same breath that the
cost was "a few MB per source". Those are not compatible: a million buckets is
32 MB of counts plus 64 MB of prefix sum, which is 96 MB a source and 770 MB
across eight — against NFR-7's 500 MB for the whole application. Nothing is
lost by the cap, because the buckets exist to be aggregated onto pixels and
65,536 is still 32× the height of a 2000-pixel strip. Measured on a 64 MB
chunk: 48,637 buckets of 2s, **4.67 MB** including the prefix sum.

**(2) It is built after the chunk loop, not inside it.** This section said the
pass was "folded into the indexing pass". It cannot be: `bucket_us` comes from
the file's whole time span and `t0` from its first entry, neither known until
the last chunk is read — and for a yearless or dateless format (§4.5) the
timestamps do not exist in final form until the inference has run. So it is one
extra vectorised pass over `ts` and `severity` in `_finish`, both already in
cache, at ~3% of the indexing budget.

**Alongside it, a prefix sum `cum = cumsum(hist)` is kept, rebuilt only when the
histogram changes — that is, on append.** M0 measured a repaint that re-ran the
`cumsum` over a 1M-bucket histogram at **7.7ms**, half a 60fps frame (NFR-5),
spent re-deriving data that had not changed. With the prefix sum prepared, a
repaint is **83µs**: two fancy-index reads and a subtraction. It is built
lazily, because a source indexed and written straight to a sidecar never needs
it and it is twice the size of the counts it comes from.

### 8.2 Timeline strip (time-proportional)

Vertical axis is wall-clock time over the visible span. For a strip `H` pixels
tall, pixel `p` covers a time range; its counts are a range-sum read straight out
of the prepared prefix sum (§8.1) — `cum[e[1:]] - cum[e[:-1]]`, O(H·k), measured at
74µs for 800 pixels. The `cumsum` is **never** inside the repaint. Idle gaps appear
as blank pixels, bursts as dense bands, exactly as the chosen option showed. Click
maps a pixel to a time and calls `time_to_row` (§6.2).

**Amended at M8a: severity colour is on this strip after all.** The bar is still
left-justified and its **length** is still the slice's entry count against the
busiest slice's — that is untouched, and so are `BAR_MIN_PX` (idle reads as blank,
a quiet minute reads as a sliver) and the linear scale. What changed is that the
length is now divided along itself by composition, through `widths_for`, so
WARNING and above appear in the palette's own colours and everything below
`palette.COLOUR_FROM` in the timeline's neutral grey. Length for *how much*,
colour for *how bad* — FR-33 as written.

The M5 decision below is reversed rather than contradicted, because its argument
has expired. It rested on the two strips being two copies of one severity ramp,
which they were: the minimap's axis was rows, so its bar length could not vary
and *all* of its information was the colour mix — which is also all a coloured
timeline would have added. §8.3's minimap is now a text map at a fixed zoom, not
a ramp of anything, so there is nothing left for colour here to duplicate. What
remained was 64 pixels of width carrying one variable while the per-class counts
for the second were already being aggregated and thrown away every repaint.

`MIN_MARK_PX` comes along with `widths_for`, and matters more here than on the
strip it was written for: a burst *and* an error in the same minute is exactly
the pixel a reader is hunting for, and the error now gets two pixels of the bar
funded from the grey beside it. Cost is nil — the same `np.repeat`/`np.take`
run-length blit, shared with the minimap as `overview._runs`.

**Decided at M5, superseded by the above: no severity colour on this strip at
all.** FR-33 asks for bands
"coloured by severity density per time bucket", and built that way the two strips
read as two copies of one thing -- which they nearly were, because the minimap's
bar length cannot vary, so both ended up as stacked severity ramps differing only
in their vertical axis. The timeline is therefore a **left-justified monochrome
bar chart**: one neutral grey (`StripTheme.density`), bar length proportional to
the entries in that slice of time against the busiest slice. One saturated colour
map beside one monochrome bar chart tells a reader at a glance that they are being
shown two different quantities -- the minimap answers "how bad", the timeline "how
much". The per-class counts are still read for the tooltip, so nothing is lost but
the paint.

### 8.3 Minimap strip

#### As built at M8a — a map of the text at a fixed zoom

The minimap is a **text map**: a window of display lines around the viewport,
four pixel rows each by default, scrolling with the view. Per line it draws one
bar — blank for the indentation, coloured for as long as the line is — so what
the strip shows is the *shape* of the log: a stack trace is a block of long
indented lines, a JSON record is a wall, an access log is a comb. Colour is the
owning entry's severity, dimmed on continuation lines, so a trace reads as one
bright head over a dimmer block of the same hue rather than as forty errors.

**Why the row-proportional strip below was replaced.** It compressed the whole
merge into the strip's height, and on anything but a small log that means a pixel
row covers more rows than a screenful shows. What survives that compression is
one number — the severity mix — so the strip was a heat map: useful for "is there
an error in this file", useless for "what am I looking at", and with nothing to
scroll because all of it was already on screen. D4 asked for a *Sublime-style*
minimap and FR-32 says so by name; this is that, and the old strip was the part
of it that a histogram could provide.

**What it costs.** The window is `H / px_per_line` display lines — 200 at the
default on an 800-pixel strip — walked outward from the viewport through
`session.rows`, one call per 64 entries, measured by `rowshape.display_lines` and
rendered by the same `np.repeat` / `np.take` run-length blit as every other strip
(`overview._runs`). The texts come from the session's own 4096-entry cache, which
is sized for exactly this ("a few screens either side"). It is memoised on the
viewport, so a repaint that moved nothing is a blit — but a repaint that *moved*
re-aggregates, which is the one place M8a gives up SPEC 8's "a scroll is a blit":
on a text map the viewport decides what is shown, not just where the box is.

**The box is exact.** It runs from the first pixel row of `top_row` to the last
pixel row of the bottom entry, both read out of the window's own line table, so
it covers whole entries and never rounds a tall one away.

**One definition of a line.** `session.rowshape` decides what an entry's display
lines are, and both the view (§9.1) and this strip read it. A map that disagreed
with the thing it maps by one line would be worse than no map, and the two had no
other way to stay in step.

**The row-proportional strip is kept** as the `Fit` zoom (`strips.FIT`), with its
code and its tests unchanged, for a merge small enough to fit in the strip and
for a reader who wants the whole stream at a glance. The zoom — 1 to 8 pixels a
line, or Fit — is a submenu under `View ▸ Minimap` and persists
(`settings.MINIMAP_ZOOM`).

#### Original design — row-proportional (shipped M5 to M8, now `Fit`)

Vertical axis is merged row index. Pixel `p` covers rows
`[p·N/H, (p+1)·N/H)`; those row boundaries are converted to times, and the same
`hist` range-sum gives the colours. So the second strip costs one extra array of
H time values — no second data structure, no second indexing pass.

**Corrected at M5: the conversion is not a checkpoint lookup.** This section
said `row_to_time` on each boundary, "a checkpoint lookup", and the checkpoints
are too coarse for it. They sit 4096 rows apart (§6.2), so a strip pixel only
contains one when the merge is over ~3.3M rows; below that, times between
checkpoints are interpolated at a constant rate, and a log with a genuine idle
gap *inside* one checkpoint block has that gap smeared over the rows around it.
Built that way, a 7000-row merge showed ten blank minimap pixels in the middle
and a thousand rows piled into the last one — an idle period the minimap had
invented, next to a burst that was not there.

`build_checkpoints` therefore also records a **fixed-size row-to-time anchor
table**: 4096 anchors spread evenly over the merged rows, read straight out of
the merge window while it is already in hand. Fixed is the point — 32 KB
whatever the merge's size, where one anchor per *n* rows would be 64 MB at
NFR-15's ceiling. Against an 800-pixel strip every pixel holds about five
anchors, so a row is placed to a fifth of a pixel, and for any merge under 4096
rows the stride is one and the table is exact. It is counted separately from
`checkpoint_bytes`, so §6.2's 409× memory claim stays a statement about the
checkpoints.

The minimap drives the vertical scrollbar and draws the viewport box; the timeline
is purely a seek control.

### 8.4 Overlays

Search hits (FR-44) and bookmarks (FR-37) are sparse row lists, converted to pixel
rows and drawn over both strips as separate marks. Search hits arrive incrementally
from the search job and are drawn as they accumulate.

#### As built (M6a) — a reserved gutter, not an overlay

Two corrections, and the first is the one a reader notices.

**The severity bands were drawn in ascending class order**, 0 to 7, which put
`NONE` -- most of any real log, and deliberately dimmed to just above the
background (§8.2) -- along the left edge, and pushed WARNING, ERROR and CRITICAL
out against the right. The strip read as right-justified: a wide dark band with
the only colours worth scanning for as a fringe at the far edge, at an *x* that
moved from pixel row to pixel row as the unclassified share moved. The bands are
now emitted **highest class first**, so every saturated band starts at `x=0`,
`Strip.top_severity` and the leftmost pixel always agree, and the widest and
least informative band is the one that runs under the viewport box. Nothing
about the proportions changed; only the order they are laid down in.

**Corrected again at M7: the bands stop colouring below WARNING.** Dimming
`NONE` was half the fix. The other half is that of the rows which *are*
classified, a healthy service writes almost nothing but INFO, so a saturated
blue band floods the strip for exactly the reason the mid-grey `NONE` band did.
`palette.COLOUR_FROM` is now the single floor for all three surfaces that
colour by severity -- the message text (§10.1), the severity mark in the gutter
and these bands -- and everything below it is drawn as `overview.ORDINARY`, one
dim grey just above the background. One grey for all five classes, not five
shades: at two pixels a row four greys are not distinguishable, and the
question a strip answers is "where is the trouble", not "how much of this was
DEBUG". Nothing about the *proportions* changes -- every class is still counted
and still gets its own band width -- so `Strip.top_severity`, the tooltips and
the severity filter are unaffected; only the colour the band is filled with.

**That makes "draw marks over the bands" wrong.** The original rule -- marks at
the left edge, over whatever is beneath, because a hit hidden by a dense band is
a hit nobody finds -- was written when the left edge was `NONE` and free to be
covered. It is now where CRITICAL and ERROR live, so a user rule drawn there
would hide one thing a reader is scanning for in order to show another.

So a marked rule gets a **reserved column on the right**, three pixels wide, and
the bands are rendered that much narrower rather than overdrawn: a marked rule
costs the map three pixels of width instead of three pixels of information. The
gutter is capped at a third of the strip, past which the columns narrow instead
-- degrading the thing that was added rather than the thing it was added to.
Columns are allocated in rule order, so a mark keeps its position for as long as
the rule list does.

Marks go on **both** strips. A mark answers two questions -- where in the stream,
and when on the clock -- and those are exactly the two questions D4 says you want
both strips for.

### 8.5 Scrollbar range

Qt scrollbars are 32-bit, so a 2×10⁹-row set cannot be addressed directly with any
headroom. The vertical scrollbar is therefore given a fixed virtual range of
0–1,000,000 units, mapped to rows. Keyboard and wheel navigation address rows
directly, so single-row stepping stays exact regardless of scale.

---

## 9. Rendering

### 9.1 `MergedLogView`

A `QAbstractScrollArea` subclass with custom painting, rather than
`QTableView`/`QTreeView`. The reasons: per-run styling inside a line (FR-30),
multi-line entries, the source-lane gutter, row counts beyond what an item model
handles comfortably, and full control of the frame budget (NFR-5).

The row-count reason is concrete rather than aesthetic: `QModelIndex.row()` is a
C++ `int`, and NFR-15's ceiling of 2×10⁹ rows is inside int32 by about 7%. That is
no margin for a view that also does arithmetic on row numbers.

**Three decisions taken during M3, with the reasoning, because each looks like a
shortcut and is not:**

- **Rows are a uniform height.** *Reversed at M8a — see below; the rest of this
  bullet is the M3 reasoning it answers.* This section originally anticipated
  variable heights for multi-line entries. Implementing that needs a prefix sum of
  row heights to answer "which row is at pixel *y*" — 8 bytes a row, which is
  precisely the structure the checkpointed merge exists to avoid (§6.1: 16 GB at
  the row ceiling). So a multi-line entry paints its first line with a marker and
  expanding one is a per-entry affordance, never a global layout mode. Row-to-pixel
  mapping stays O(1) at any file size.
- **The vertical scrollbar is scaled past 10⁹ rows.** Qt scrollbars are `int`, so
  a 1:1 row mapping would run out at the row ceiling. Below the cap one unit is
  one row; above it the mapping is done in Python ints. A scaled bar can only put
  the top row on a multiple of the scale, so the guarantee a seek offers is *the
  target row is on screen*, not *the target row is at the top*. The maximum is
  rounded **up**: flooring it leaves the last `(total − page) % scale` rows
  unreachable, which during M3 meant you could scroll to within seven rows of the
  end of an eight-billion-row merge and no further.
- **The message is sliced to the visible character window before being drawn**,
  which bounds paint cost by window width instead of line length. Only valid
  because the font is fixed-pitch. §14.1b has the measurement that forced it.

`paintEvent` paints only the visible rows — about 60 at a typical window size:

1. From the scroll position, get the first visible row and offset.
2. `MergeIndex.row_at` for the visible span (one block replay at most, usually a
   BlockCache hit).
3. For each row, read its bytes from the source (`mmap` slice — no I/O syscall for
   local files), decode just that entry, and apply the compiled highlight rules
   (§10) to produce styled runs.
4. Draw, left to right: the marks gutter, the line-number gutter (FR-29a),
   the timestamp (pre-formatted via a per-format fast formatter), the message
   runs, then the alias column (FR-29) and the source lanes (FR-28).

**Column order, settled at M4.** The line number goes on the **left**, before
the timestamp. It was first built on the right beside the alias, because FR-29
and FR-29a both describe "where a row came from", but they are not the same kind
of thing: the alias answers *which file*, while the line number is a coordinate
*within* the row and belongs at the start of it — an editor gutter, `grep -n`, a
compiler error. Everything left of the message and everything right of it is
frozen against horizontal scroll either way (FR-36a).

**`paintEvent` must set the painter's font itself.** A `QPainter` constructed on
a widget does **not** inherit that widget's font; it starts at the application
default, which on Windows is a 9pt proportional UI face. Without that one call,
every message is drawn proportionally while every width in `paintEvent` is
computed from the monospace metrics, and a text-size change moves `_row_h` and
`_char_w` without changing a glyph. The viewport's font has to be set explicitly
too: a scroll area's viewport inherits it at construction and then stops, because
with a style sheet on the window Qt treats the viewport's font as its own and
ignores later propagation. **This is invisible to the offscreen test backend**,
which has no font database and renders every glyph 13×13 at any point size, so
it is asserted by spying on the painter and measured for real in
`tools/bench_ui.py` (§14.1b).

Per-frame work is bounded by the window size, not the data size. Decoded and
styled rows are held in a small LRU so re-paints during selection and resize are
free.

**The style cache is keyed by the row's text, not by `(source_id, entry_index)`
as planned.** A log repeats itself — the same heartbeat line thousands of times —
so keying by text makes all its copies share one scan, where keying by identity
would scan each separately. It also means a style entry can never go stale
against a re-indexed source, because nothing about the source is part of the
key.

**Scrolling does not repaint the screen.** `scrollContentsBy` blits the viewport
and lets Qt damage only the newly exposed band, so `paintEvent` honours
`event.rect()` and a three-row wheel step paints three rows. Measured at 0.98 ms
against 13.6 ms for the full frame (§14.1b) — a 14× difference, and the reason
scrolling has headroom while a seek does not. The blit is skipped when a scrollbar
unit is not one row, or the jump is bigger than a screen, since there is then
nothing worth preserving.

#### Amended at M8a — multi-line entries are drawn in full

A multi-line entry now paints **every** line of itself, each at its own baseline,
and occupies their height. A stack trace is the most informative thing in an
application log and it was the one thing the view would not show: `⏎ Exception in
thread "main"` and nothing else.

**The prefix sum is still not built, and that is the point.** It is only needed if
the viewport can begin at an arbitrary *line*. It cannot: the scroll unit stays
the **entry**, so the top of the viewport is always an entry boundary and
`top_row` is still a row index read off the scrollbar. Heights accumulate
*downward* over the ~60 entries on screen — `MergedLogView._layout`, one walk a
frame over rows `paintEvent` was fetching anyway — so nothing per-row is
materialised and the mapping is O(window) at ten rows or ten billion. The M3
memory argument above is untouched; only its conclusion about row height is.

What the choice costs, and what pays for it:

- **A display line is always `_row_h` tall**, uniformly; an entry is *n* of them.
  So every pixel/line conversion stays a multiplication and `scrollContentsBy`
  still blits — it just computes the distance travelled from the last painted
  origin rather than from Qt's `dy`, which was in scrollbar units and stopped
  being display lines the moment an entry could be forty of them.
- **Reading inside a tall entry** needs a sub-scrollbar offset, `_top_line`, or a
  wheel step would leap a whole trace. Every seek resets it; the scrollbar itself
  still addresses entries, which is all it ever could at the row ceiling.
- **"Put this row at the bottom" is a walk back** (`_origin_showing`), not
  `row − visible_rows() + 1`. The two agree while every row is one line tall;
  afterwards the subtraction is short by the height of whatever is at the bottom
  of the screen, and both of its callers were wrong without the walk: the
  scrollbar's maximum is the tail *origin*, so a log ending in a forty-line trace
  would scroll to within thirty-nine lines of its own last line and stop, and the
  scroll into view on `set_current_row` left the cursor below the bottom edge
  after a page down across a trace. The origin is a `(row, line)` pair because an
  entry taller than the whole viewport — a crash dump, which is exactly what ends
  a log — has to be entered part-way down, and a row on its own cannot say so.
- **`visible_rows()` is now "entries on screen"**, which is fewer than
  `visible_lines()` exactly when something in view is multi-line. Every caller
  meant entries: a page step, "is this row off screen", the strips' box.
- **One pathological entry cannot own the scroll.** `rowshape.LINES_PER_ENTRY_MAX`
  caps an entry at 2000 lines and draws `… +N more lines`; some logs embed whole
  XML documents under one timestamp.
- **Styling runs per display line**, which is bounded by the lines on screen
  exactly as it was by the rows, and is also more useful: a rule or a search term
  matching `at com.example.Thing` now colours the line it matched.
- **The entry still reads as one record.** The row background, the severity mark
  in the left gutter and the source lane fill the entry's whole block, and the
  timestamp is drawn on its first line only — its continuation lines have no time
  of their own. The line-number gutter numbers every line, counting up from the
  entry's own, which is honest because an entry's lines are contiguous in its
  file by construction.

What an entry's display lines *are* is decided once, in `session.rowshape`, and
read by both this view and the minimap that maps it (§8.3).

### 9.2 Source lanes (FR-28)

A fixed-width gutter on the right, `k` lanes of 1–12px, 4px by default. A row
fills its own source's lane with that source's colour. Colours come from a
qualitative palette with stable assignment by source order, chosen for
distinguishability at 6px and checked against both themes and common
colour-vision deficiencies. Beyond ~20 sources, lanes compress to **at most**
2px and the alias column (FR-29) becomes the primary cue — a ceiling on the
pitch rather than the pitch itself, so a 1px lane the reader asked for is left
as it is.

### 9.3 Frame budget

Target < 16ms (NFR-5). Measures taken: no per-frame allocation of large objects;
glyph widths precomputed from the monospace metrics; styled-run construction
memoised; `QPainter` state changes batched by style.

M3 measured this and the results are in §14.1b. Two of the measures above turned
out to be irrelevant and one guess here was wrong, so, for the record:

- **Batching `QPainter` state changes by style buys nothing.** Drawing a row in
  one `drawText` call measured 14.94 ms against 15.03 ms for two. The cost is per
  *glyph*, not per call, so there is no batching win.
- The two things that did work are not in the list above: honouring
  `event.rect()` with a viewport blit (§9.1), and slicing the message to the
  visible character window.
- The `QImage`-strip fallback suggested here is still the right shape of idea —
  cache rasterised output rather than re-rasterising — but at the wrong
  granularity. Caching 4096-row strips means re-rendering a strip whenever
  anything in it changes, and it does complicate selection as predicted. A
  **per-glyph atlas** gets the same saving at a granularity that nothing
  invalidates, because the glyphs for a fixed-pitch font never change. §14.2
  item 4.

M4 added styled spans to pass 3, and the same lesson applied again for the same
reason (§14.1c):

- **A styled row is segmented, not overdrawn.** Drawing the line and then
  drawing each span over the top is the obvious implementation, and it cost
  **4×** what the shipped version costs at six spans a row, because it draws
  those characters twice and the cost is per glyph. The row is instead cut into
  runs that cover the visible window exactly once, the per-run pen and font are
  set only when they change, and the background pass is skipped entirely when no
  span carries one. Measured at +10.60 → +4.02 → +2.56 ms, in the proportional
  face the painter was wrongly using at the time (see §9.1); the shipped version
  re-measures at **+3.09 ms** (§14.1c).
- Styling is computed **once a row a frame**, before the passes, because pass 1
  needs the background and pass 3 the foreground. Besides saving the second
  scan, it makes it impossible for a row to end up with one rule's background
  under another rule's text.
- **Bold and italic faces are used only if the character advance is unchanged.**
  Span positions are arithmetic from one glyph width, so a wider bold face would
  displace every span after the first by a growing fraction of a character. A
  family whose bold is wider gets colour and no weight, which is a far better
  failure than creeping misalignment.

### 9.4 Opening files (FR-1, FR-19)

Dropping one or more files on the window opens and merges them; so does the open
dialog, and so do paths on the command line. All three go through one call,
`Session.add_files`, which indexes the batch and rebuilds the merge **once** —
dropping twelve files costs one checkpoint build, not twelve.

Two behaviours that are easy to get wrong:

- **A dropped directory is filtered to things that look like logs; a dropped file
  never is.** Dragging a single file is a decision about that file, and
  second-guessing it would make an unusual extension impossible to open. Dragging
  a folder is a bulk action, where pulling in every `README` and `.json` beside
  the logs is noise. Directory expansion is one level deep, because recursing a
  log tree can mean thousands of files with no way to take it back. The suffix set
  includes the empty suffix, since `syslog`, `messages` and `dmesg` have no
  extension and are exactly what someone drops a `/var/log` at.
- **Failures are reported in the status bar, never a modal dialog.** Dropping a
  folder of fifty logs where three are locked by another process is ordinary, and
  a modal that must be dismissed before the other forty-seven can be read is worse
  than useless. The detail goes in a tooltip. (A modal here also deadlocked the
  test suite, which is a fair indication of how it behaves for a user.)

A file whose format is not recognised still opens, and says so. "We could not
parse this" is information to show next to the data, not a reason to refuse the
file.

### 9.5 The timestamp column, and the duplicate it creates

The view shows the parsed `wall_us` in its own column. For most of the catalogue
the timestamp also *leads the line*, so without care the same value is printed
twice on every row — once parsed, once as the first thing in the message. On a
merged view of several files that is a column of noise down the middle of the
screen.

**Three rules, which together mean a row always shows its time exactly once:**

1. **The column is grey**, and a greyer grey when the timestamp was inferred
   rather than read (§4.5). It is the same value on every row, differing only in
   its last digits, so at full contrast it competes with the text being scanned.
   A guess and a fact should also not look identical.
2. **A leading timestamp is trimmed from the message.** `FileIndex.message_offset`
   records how much of the line the timestamp accounts for, computed from the
   proven layout at index time, and `Row.msg_from` carries it to the view.
   `Row.text` stays verbatim and the trim is applied by whoever displays it, so
   nothing is lost. A timestamp that is *not* at the front — an access log, where
   the leading field is the client address — is never trimmed, because the text
   in front of it is content rather than a repetition. The threshold is four
   characters of slack, enough for a level prefix and no more.
3. **The column can be hidden** (`Ctrl+T`), which is worth doing when every line
   carries a consistent timestamp of its own and the width is better spent on
   the message.

Rules 2 and 3 are interlocked: **hiding the column turns the trimming off.**
Trimming only ever removes a *duplicate*, so it must stop the moment the column
holding the other copy goes away. Without the interlock, hiding a redundant
column would delete the timestamp from the row altogether — the one outcome the
feature exists to prevent. `test_the_time_is_always_visible_one_way_or_the_other`
states that property directly.

The same reasoning applies to copy and export: the `annotated` preset prints a
timestamp column of its own, so it trims by the same rule (§11.3). `plain` prints
no timestamp, so it trims nothing and emits the line verbatim.

### 9.6 Timestamp display formats (FR-35, M8)

The column of §9.5 renders through `session.timefmt`, not through
`civil.format_wall_us`. That function stays exactly as it was and keeps its
job: it is the **canonical** rendering, the one an annotated copy cites, an
export writes and a sidecar header records, and it must not move because a
reader changed a column.

Three modes, because readers ask three different questions of a timestamp:

| Mode | Answers | Reads |
|---|---|---|
| `absolute` | when did this happen? | `2026-10-04 14:22:08.113456`, or any pattern |
| `elapsed` | how long after the thing I care about? | `+1:04.882` from a chosen row |
| `delta` | where did the time go? | `+41.000000` from the row above |

**Delta is the one that pays for the other two.** A forty-second stall between
two lines is invisible in clock time — the two rows look like every other pair
on the screen — and unmissable as a number in its own column. Elapsed is the
same subtraction against a fixed origin rather than a moving one, so the two
share a renderer; setting the zero point on the row where a deploy started
turns the rest of the log into a timeline of what followed.

**The pattern is a documented subset of `strftime`**, compiled rather than
passed through: `%Y %y %m %d %H %I %M %S %f %b %a %p %j %%`, plus `%L` for
milliseconds. `%L` is the one extension, because log timestamps are
overwhelmingly millisecond resolution and C `strftime` has no directive for
them — `%f` is itself a Python extension, so this is the same kind of thing.
An unknown directive is **reported** by `validate_pattern` where a human can
be told, and rendered verbatim where it cannot: `render` is on the paint path,
so a bad pattern degrades to a visibly odd column rather than raising sixty
times a second.

#### Fixed width, and why the column is sized from the data

Every mode renders to exactly the width of `TimeFormatter.sample`. The view
measures the column once per font change and freezes it against horizontal
scroll (§9.1, FR-36a), so a format whose width varied by row would make the
message column move while scrolling.

For the relative modes that width is a fact about the log rather than about
the pattern: a log spanning four minutes needs `+1:23.456789`, one spanning a
week needs a day group as well, and reserving the day group for an afternoon
costs four characters of message on every row. So a formatter is built against
the session's span (`timefmt.for_span`), and `MainWindow` rebuilds it whenever
the span can have moved — a file opened or closed, a followed file appended.
Leading groups inside that width are **blanked rather than zero-filled**
(`      +1:23.456789`), so the magnitude of a gap is legible at a glance down
the column, which is the whole reason the mode exists.

An offset larger than the shape was sized for widens the column rather than
dropping its top group. It should not arise — no interval within a log exceeds
the log's own span — but a quietly truncated interval would be a wrong number
in evidence, and a momentarily ragged column is merely odd.

#### What the choice does and does not reach

* **The view**, which is the point.
* **`aligned` copy and export** (FR-46b), because that preset means "what is on
  screen", and in delta mode what is on screen is an offset.
* **Nothing else.** `annotated`, `markdown`, `csv` and the template keep clock
  time whatever the view is set to: `+41.000000` in a ticket cites nothing a
  colleague can find, and a CSV column of deltas cannot be sorted back into
  time order. Attribution exists to be followed (D9).
* **The status bar** shows the cursor row's clock time whenever a relative mode
  is in force, so a reader working in offsets is never more than a glance from
  the real time of a row.

#### Where the choice lives

The mode and the pattern are application preferences (`QSettings`, §12.3). The
**zero point is not stored at all**: it is a position in the log that is open —
"measure from the deploy" — and carrying last week's origin into this
morning's incident would be meaningless and, worse, invisible, because every
row would simply read a few days out. It resets to the first row
(`timefmt.ZERO_FIRST_ROW`) on each start, and a profile (§12.1) is where a
named reading of a named set of files belongs.

---

## 10. Highlighting

### 10.1 Rules (FR-30, FR-31)

```python
@dataclass
class HighlightRule:
    name: str
    pattern: str
    is_regex: bool = False
    case_sensitive: bool = False
    scope: Literal["line", "match"] = "line"
    fg: str | None = None
    bg: str | None = None
    bold: bool = False
    italic: bool = False
    priority: int = 0            # higher wins on overlap
    enabled: bool = True
    severity: Severity | None = None   # if set, also sets the index severity class
```

All enabled rules compile into **one** alternation regex with named groups, so a
line is scanned once regardless of rule count. `scope="line"` rules style the whole
row; `scope="match"` rules style only the matched span. Overlaps resolve by
priority, then by rule order.

**As built at M4, with one limitation this design accepts.** `finditer` over a
single alternation returns **non-overlapping** matches, so a span nested inside
another span cannot both match: whichever alternative matches at the earliest
position consumes the text, and there is no second pass to recover the inner one.
Recovering it means scanning twice, which is the cost the one-regex design exists
to avoid, so the behaviour is asserted in the tests rather than worked around.

That makes *which* alternative wins at a given position the whole of overlap
resolution. The alternatives are therefore emitted in `(-priority, list order)`
order at compile time, which is what makes the sentence above true for spans as
well as for the line-scope winner.

Four further as-built details:

- Per-rule case sensitivity is a **scoped inline flag**, `(?i:...)`, so one
  pattern carries a mixture of case-sensitive and case-insensitive rules.
- A rule may ask for a **word boundary** without being a regex. This matters more
  than it looks: the shipped severity rules need the boundary to stop `DEBUGGER`
  reading as `DEBUG`, but they must stay *literals* to feed the vectorised
  index-time classifier (§10.3), which compares fixed byte columns and cannot run
  a regex. As regexes they painted correctly and left the strips uncoloured.
- Line-scope rules scan a **bounded prefix** (2048 bytes), and the styled result
  is memoised by row text — so a 40 000-character JSON record costs no more than
  an ordinary line, and a repeated line costs one scan between all its copies.
- Generated group names are prefixed, so a user pattern carrying its own named
  group cannot collide with the compiler's.

**Built-in rulesets, user-extensible (D11, Q2).** Three ship as defaults. **As
built at M4 the three are: severity words, exception and stack-trace *shapes*,
and syslog priorities (`<0>`–`<4>`)** — which is a different cut from the one
planned above, for two reasons. The shapes were split out of the severity set
because they are the only `scope="match"` rules among the built-ins: they colour
the exception class name or a `at com.acme.Gateway(...)` frame *inside* the line,
where the severity words colour the whole row, and someone who wants one does not
necessarily want the other. The planned numeric-level set was dropped: a bare
integer has no reliable meaning across formats, and the syslog set already covers
the one convention that does.

Severity is on, shapes are on, **syslog is off by default** — `<3>` at the start
of a line is rare outside a raw capture, and a rule that never fires still costs
a branch in the one regex every row is scanned with.

**Corrected at M7: the shipped rules colour WARNING and above, and nothing
below.** As built at M4 they coloured all eight classes, which was wrong on the
only evidence that matters — a real log. A healthy service writes almost
nothing but INFO, so an eight-class ramp colours *every* row, and a view in
which everything is coloured is one in which nothing stands out. §10.2 had
already reached that conclusion for row *tints* (`SEVERITY_BACKGROUNDS` starts
at WARNING, "tinting INFO too would mean every row is tinted, which is the same
as none being tinted"); M7 applies it to the foreground, with
`builtins.COLOUR_FROM` as the single floor.

Two things deliberately did **not** change with it:

- The sub-WARNING rules still exist and still carry their `severity`, so the
  index-time classifier (§10.3), the cached-index fingerprint, the severity mark
  in the gutter, the minimap bands and every severity filter behave exactly as
  before. Only `fg`/`bg` went. The severity *mark* keeps the full eight-colour
  ramp for that reason: it is a one-character column a reader scans deliberately,
  and it has to agree with the minimap it is a map of.
- `palette.SEVERITY_COLOURS` still holds all eight colours. The floor is
  applied where the paint is chosen, not by removing colours from the palette,
  because a user who points a rule at INFO (FR-31) still needs a colour for it
  and the settings dialog still has to show the ramp.

The floor itself lives in `session.palette` rather than in `highlight.builtins`,
and that placement is load-bearing: `highlight` imports `session.palette`, so a
constant in `highlight` cannot be read by `session.overview` without inverting
the dependency. Three surfaces read it -- the message text, the severity mark
and the minimap bands -- and a floor that disagreed between them would be worse
than no floor at all. That is not hypothetical: the first cut of this change
dimmed the text and left the minimap drawing INFO in saturated blue, which is
how it was found.

The syslog set drops `<5>`–`<7>` outright rather than shipping them
uncoloured, because those rules are regexes and so cannot carry a `severity`
(§10.3): an uncoloured one would do nothing at all while still costing a branch
in the scan. A reader who wants INFO back in blue adds a rule for it (FR-31);
the floor is a default, not a limit.

Users may add, edit, reorder, disable and delete rules freely, and may point any
rule at any severity class; a rule the engine cannot compile is reported in
`Ruleset.rejected` rather than discarded or raised, so one bad pattern in an
imported set does not take the rest down with it. Built-ins are never silently
overwritten: a user edit to a built-in rule shadows it (clearing its `builtin`
flag), while merely *disabling* one does not.

**Both were still unbuilt after M4**, and both were needed before FR-31 was
complete — the dialog landed at M6a and the TOML at M9: the rule
editing dialog — the engine supports per-rule editing, the UI exposes only the
three set switches — and TOML import and export of rulesets, which is what makes
a team able to share one. Those are M8 with the rest of the settings work.

The eight severity **classes** (§10.2) are fixed, because they are three bits in
`flags` and their order is what lets `np.maximum` fold severities and the strips
aggregate them. Their *labels and colours* are editable, and arbitrarily many
patterns may map onto each. Needing a ninth class would be an index-layout change,
so the eight were chosen with headroom (`NOTICE` is included precisely so that
syslog's levels map without loss).

#### As built (M6a) — the rule editor, and the one thing §10.1 got backwards

The editing dialog and TOML import/export were deferred from M4 to M8. The
dialog is now built; `Edit ▸ Settings…`, Ctrl+`,`. **The TOML landed at M9, so
FR-31 is complete** — and the writer it was said to need turned out to be no
dependency decision at all, only the profile writer's precedent. See the M9 note
below.

A **fourth ruleset, `user`**, holds a reader's own rules: one switch for "my
colours", no chance of a reset of the shipped sets taking a user's work with it,
and exactly one ordered list to persist. It ships empty and **active**, because
a set that had to be switched on before a rule someone had just typed did
anything would read as the rule not working. Persisted as JSON under
`highlight/user_rules` -- an *application* preference and not a profile one
(FR-49), because a reader's rule for finding timeouts is about the reader, and
opening a colleague's profile must not take their colours with it.

**The single alternation is the wrong shape for a whole-file scan.** §10.1's
central claim is that "a line is scanned once however many rules there are", and
for painting that is right: the per-row cost of entering the regex engine
dominates, and M4 measured highlighting as not detectable on ordinary lines.
What the claim quietly implies -- that rule count is free -- is not true, because
`re` has no DFA and an alternation is tried branch by branch at every position.
Measured on the shipped corpus (§14.1f):

| Pattern | Throughput |
|---|---|
| one case-sensitive literal | 439 MB/s |
| one case-insensitive literal | 40.7 MB/s |
| three rules, one alternation | 6.9 MB/s |
| five rules, one alternation | 3.8 MB/s |
| five rules, five separate passes | 8.6 MB/s |
| the full default ruleset, 30 branches | 0.39 MB/s |

At 48 visible rows of 120 characters that difference is invisible. Over a 64 MB
set the last row is **166 seconds**. So `session.marks` scans **per rule, not
per alternation** -- 2.2x better on the same subject -- and marking is **opt-in
per rule** (`HighlightRule.on_strips`, FR-31a) rather than a global switch. The
flag is a cost control that happens to read as a display preference.


#### As built (M9) — TOML import and export

Owed since M4 and deferred twice. Built as SPEC 12.3 settled it: **an import and
an export of a rule set**, on the highlight page of `Edit ▸ Settings…`, and not
a second preference store with its own precedence rules against `QSettings`.

**The dependency question that held it up was already answered.** This was
recorded as needing a TOML *writer* and therefore a dependency decision, because
`tomllib` is read-only. But the profile writer (§12.1) had already settled it the
other way at M5 by emitting TOML by hand, so the decision here was only whether
to do it twice. It is now in one place, `logweave/tomlwrite.py`, shared by both:
two copies of the escaping rules would eventually disagree, and the symptom
would be a path one half of the application reads differently from the other.

| | |
|---|---|
| Format | `logweave/highlight/toml_io.py`. A flat file of `[[rule]]` tables with a `format_version` and an optional `name`. A plain `.toml`, deliberately not a private suffix: the whole purpose is review, and `.toml` is what a forge highlights in a diff |
| One rule schema | `store.rules_to_dicts` / `rules_from_dicts` do the conversion, exactly as they do for the JSON in `QSettings` and a profile's `[[highlight.rule]]` tables. Three stores that each decided what a rule contains would drift, and the symptom would be a rule that survives a restart but not an export. `store.FIELD_ORDER` is public for the same reason — a field added to the schema cannot go missing from the shared file |
| Readable patterns | A regex is written as a TOML **literal** string, so `at [\w.]+\(` stays that and does not become `at [\w.]+\(`. A doubled backslash is the first thing a reviewer would try to "fix", and fixing it would change the pattern |
| Import **adds** | A colleague's file is nearly always *more* rules rather than a different set, so replacing would make importing the wrong file cost work that cannot be recovered. A name already taken is skipped and reported rather than renamed or overwritten — names are the handle `remove`, `replace_rule` and `set_enabled` all take, and silently renaming someone's rule would break the table they are reviewing against |
| Safe before OK | Import edits the page's working copy, so Cancel still undoes the whole thing. Export writes that same working copy, including edits not yet applied: the dialog is where rules are made, and having to OK before sharing would mean a set could not be written in the visit it was composed in |
| Nothing trusts the file | It arrives from someone else, which is a stronger reason to be careful than the hand-editability that already makes `store` defensive. A rule that cannot be read is dropped **with a reason** and the rest are kept — `Ruleset.rejected`'s posture applied to a file. A file that is not TOML, a missing file, one that is not UTF-8, and one written by a later `format_version` are all notes rather than exceptions, because the caller's job is the same in every case: say so and change nothing |
| Every note, not a count | The report beside the list names each dropped rule and why. "3 rules were skipped" sends the reader back to the file with nothing to look for |

Two things a reader might expect that are deliberately absent. There is no
merge-by-overwrite — a rule set is ordered, and FR-31 breaks overlaps by
priority and *then by list order*, so a file that silently replaced rules in
place would reorder a reader's own set. And `builtin` is not in the schema, so a
shared file cannot claim the protection §10.1 gives shipped rules.

### 10.2 Severity classes

Three bits in `flags` (§2.3), fixed and ordered so `np.maximum` folds correctly:

```
0 NONE   1 TRACE   2 DEBUG   3 INFO   4 NOTICE   5 WARN   6 ERROR   7 FATAL
```

All eight are **computed for every row**, whatever is painted. Only the top
three are coloured by default (`palette.COLOUR_FROM`, §10.1), and that is a
decision about paint alone: the filter, the next/previous-severity keys (§11.4),
the band proportions on both strips and the tooltips all work from the full
eight, and `palette.SEVERITY_COLOURS` keeps a colour for each so a user rule
(FR-31) and the settings dialog have one to show.

### 10.3 Severity at index time

The strips need severity for **every** row, not just visible ones, so severity
cannot be computed at paint time (SPEC 8). It is computed during indexing.

> **This section was rewritten after M0 measured it.** The original design ran one
> combined regex over every byte of every chunk. That measured **6–8 MB/s** and put
> the whole index pipeline at **7.4 MB/s** — 14× under NFR-3, with 7.8 of 8.6
> seconds inside a single `re.finditer`. A regex over every byte was never going to
> work. What follows is the design that does.

#### Primary path — fixed-offset vectorised classification

Once a fixed-width timestamp precedes it, the level word sits at a **constant byte
offset** from the start of the line. That is true of the overwhelming majority of
real formats, and it is the same observation the timestamp fast path (4.4) rests
on. Detection finds the offset (4.3 step 7); classification is then a handful of
vectorised comparisons:

```python
col = lazy_case_folded_column_gather(offset)   # gathers on first use only
first = col(0)
for level, words in ruleset.by_level:          # highest level first
    for w in words:
        head = first == w[0]
        if not head.any():
            continue                           # word absent from this file
        m = head & (lens >= offset + len(w))
        for j, ch in enumerate(w[1:], start=1):
            m &= col(j) == ch
        m &= (lens == offset + len(w)) | not_word_char(col(len(w)))   # \b
        np.copyto(sev, level, where=m & (sev == 0))                   # highest wins
```

Case folding is one pass. The trailing boundary check is what stops `DEBUGGER`
reading as `DEBUG` and `INFORMATIONAL` as `INFO`. Iterating
highest-severity-first and writing only where `sev` is still 0 gives
highest-wins without a separate fold.

Two refinements added at M1, when the shipped ruleset was widened from 10 words
to 24 so that it covers what syslog actually writes (`err`, `crit`, `emerg`) and
what application logs actually write (`FAIL`, `EXCEPTION`). Naively that cost
41% of throughput; these recovered essentially all of it:

- **First-letter prefilter.** Most words in a ruleset do not occur in a given
  file at all — a default ruleset carries two dozen, a log typically writes
  three or four. One pass over the first column rejects an absent word outright,
  instead of a pass per letter.
- **Lazy column gathers.** The longest word in the ruleset sets how many columns
  *could* be needed; a real file needs far fewer. A log writing only `INFO` and
  `ERROR` never looks past column 5, so eagerly gathering all twelve columns
  demanded by `INFORMATION` is mostly work thrown away.

**Measured: 320 MB/s at M0 with 10 words; 422 MB/s at M1 with 24 words**, against
8 MB/s for the regex. A ~50× improvement over the regex, and what takes the full
pipeline to 128 MB/s single-core.

#### Fallback — regex scan

For a format whose level position is not predictable (a variable-length logger
name before the level, for instance), one combined-alternation regex over the
chunk, then `searchsorted` to map match offsets to line indices, then a fold that
keeps the highest severity per line. The fold is a `lexsort` and a
last-of-each-group write, not `np.maximum.at` — M0 measured no advantage either
way, and `lexsort` is the clearer of the two.

**This fallback does not meet NFR-3.** Measured at 7.4 MB/s single-core, ~62 MB/s
projected aggregate, which is below the 100 MB/s budget. Consequences the UI must
honour:

- Format detection reports when a source is on the fallback, and the source panel
  shows it, because indexing that file will be visibly slower.
- A custom format definition should let the user *declare* the level offset, which
  moves that source onto the fast path.
- Closing this gap properly — a vectorised multi-pattern matcher built from NumPy
  primitives — is the first item of the post-M1 performance work, ahead of any
  consideration of native code (D8).

#### Rule changes

Only *severity-defining* rules participate here; cosmetic rules stay at paint time.
Editing a severity-defining rule invalidates `flags` and the histogram and requires
a re-scan. That is a bytes-only pass — no timestamp parsing, no line splitting — so
it is several times faster than a full index, and it runs in the background with
the old colours shown until it completes.

---

### 10.4 Mark scan (FR-31a, M6a)

A rule marked for the strips needs the rows it matches across the *whole* merged
stream, which is one pass over every byte of every enabled source. `session.marks`
is that pass, Qt-free, and it produces a `MarkLayer` per rule: a sorted array of
merged `wall_us`.

**Timestamps, not rows.** A row number moves when a source is toggled (FR-9) or
when a followed file appends in the middle (§6.4); a wall time does not. Both
strips already work in merged time -- `Strip.times` is their common axis -- so a
layer needs no knowledge of which strip it is drawn on, and a repaint is two
`searchsorted`s over a sorted array: O(pixels × log hits), independent of how
much log is open.

The scan works on **raw bytes**, because the index addresses bytes: a match's
offset goes straight into `searchsorted(off, …)` to find its entry, then
`unique` over the entries, then `ts[entries] + skew`. No loop over entries and
no decode. Two consequences:

* **A UTF-16 or UTF-32 source is reported, not scanned.** Its bytes are not a
  byte-oriented encoding of the pattern. `EncodingInfo.terminator_width` is
  exactly the test, and this is the only place in the engine that has ever
  needed to care -- everything else treats a file as bytes and decodes on demand
  (§3.3).
* **Chunks are entry-aligned**, cut at boundaries from `off`, so no match can
  straddle one and there is no overlap window to get an off-by-one wrong in. An
  entry larger than a chunk becomes a chunk of its own.

#### Where the scan deliberately disagrees with the paint path

| | The view | The scan |
|---|---|---|
| how much of an entry | the first physical line (§9.1) | all of it |
| what `^` anchors to | the start of what is drawn, which moves when the timestamp column trims a duplicate (§9.5) | a line of the file |
| `SCAN_LIMIT` | 2048 characters | 2048 bytes, honoured |

The first two differences are the useful way round. The view cannot colour an
`OutOfMemoryError` on the fourth line of a stack trace, and telling a reader
that entry is there is the whole job of a strip. And a mark whose position
depended on a column being shown would be a mark nobody could trust. The third
is the other way: a strip pointing at rows the view then draws plain would be
worse than no strip, so a match too deep into an entry for the view to have
coloured it does not mark either.

#### Bounds and threading

`MAX_HITS` is 200,000 per rule per source. A rule matching a million rows marks
every pixel, which says nothing, and collecting a million match objects to say
it is the slowest way to say nothing; past the cap the layer reports itself
truncated and the status bar says to narrow the pattern.

The scan runs on a `QThread` (`ui.markscan`). It is safe where a background
re-index would not be, because it only ever **reads** the session's arrays and
returns a new object made of its own. Two rules keep that true: the worker calls
one Qt-free function and emits what came back; and a result carries the
`scan_key` it was computed for, which the window re-derives against the session
*as it then is* and drops on a mismatch. Without the second, closing a file
mid-scan would paint marks from a file that is no longer open.

---

## 11. Search, filter, copy and export

Written at M0 from first principles and **rewritten at M7 on the measurements**.
Three of its claims did not survive contact with a profiler, and they are
marked *corrected* where they appear: the search kernel for case-insensitive
text, the unit a hit is recorded in, and what it is that actually meets NFR-9.

### 11.1 Search (FR-44)

A cancellable background job over every open source, scanning raw bytes and
publishing partial results as it goes, so the count and the strip marks appear
while a large set is still being read (NFR-10). The job runs on a worker thread
(`ui.findscan`); it reads the sources' bytes and the index arrays and writes
nothing back, which is what makes that safe. It must never call
`session.rows()` — that mutates the decoded-text LRU and the merge's block
cache, and is a data race with the paint path on every row.

**Three kernels, measured on a 64 MB subject with a needle that is not there
(§14.1g):**

| How | Throughput | Projected 10 GB |
|---|---|---|
| `mmap.find`, in place | **2257 MB/s** | 4.5s |
| `bytes.find` over 4 MB chunks | 1318 MB/s | 7.8s |
| `bytes.lower()` then `bytes.find` | 600 MB/s | 17s |
| `re.finditer`, `IGNORECASE` literal | **88 MB/s** | 1.9 **minutes** |
| `re.finditer`, a real regex | 1406 MB/s | 7.3s |

Two rows decide the design.

- **Case-insensitivity is a different algorithm, not a flag.** *(Corrected: M0
  specified "a compiled regex, or a cased-variant Aho-Corasick for long
  patterns".)* `re.IGNORECASE` costs **15x** a case-sensitive literal read the
  same way, because it abandons the fast substring path and compares character
  by character. Folding the chunk with `bytes.lower()` and searching for a
  pre-folded needle costs one extra pass over the bytes and is **6.8x faster**
  than the flag. The
  price is that it folds ASCII only, which is stated at `scan.fold_ascii`; a
  reader hunting a non-ASCII term case-insensitively can use regex mode. An
  Aho-Corasick automaton was not needed: there is one needle, not a set, and
  the fold already recovers the memchr-class path.
- **A literal never needs the bytes copied out.** `LogSource.find` answers out
  of the mapping (`mmap.find`), which is worth 1.7x — the difference between
  meeting NFR-10's five seconds on a 10 GB set and missing it at 7.8s. The
  chunked path remains for sources that are not mapped (a gzip member, a
  locked file read through a copy).

Threads were measured and rejected: `mmap.find` holds the GIL, so four threads
scan a 64 MB subject at 1937 MB/s against one thread's 2257. Only processes
could help, and NFR-10 is already met without them.

**Chunks are entry-aligned**, cut at the entry boundary at or before each byte
target (`scan.entry_chunks`). So no match can straddle a chunk, there is no
overlap window to get an off-by-one in, and a chunk whose entries are all
excluded by a tier-1 predicate can be skipped without being read at all. An
entry larger than a chunk becomes a chunk of its own.

**A hit is a `(source, entry)` pair, not a merged row.** *(Corrected: M0 said
"recorded as merged row indices in a growable array".)* A row number is not a
property of a hit — it changes when a source is enabled or disabled (FR-9),
when a filter is applied (FR-45), and when a followed file appends in the
middle (§6.4). The pair does not change, so the rows are **derived** from it on
demand (`MergeIndex.rows_of`, k vectorised `searchsorted`s) and re-derived
whenever the merge changes (`Hits.locate`). A hit the current view cannot reach
— in a hidden source, or on a row a filter removed — gets no row at all and is
counted as `hidden`: "3 of 18" has to mean eighteen rows this view can step
through.

Hits are capped at `find.MAX_HITS` (200,000) per search, reported as a
truncation rather than silently dropped. Past that figure the answer to "where
is this string" is "everywhere", and the right next action is a filter.

### 11.2 Filter (FR-45) — two tiers

A filter changes row numbering, so the passing set has to be describable
exactly for the row count, the scrollbar and every seek to stay correct.

**Tier 1 — metadata filters** (severity set, source set, time window).
Evaluated directly on each source's `ts` and `severity` arrays as boolean
masks, with no text access at all, on the UI thread, in the same turn as the
click that asked for it.

**Tier 2 — text filters** (include/exclude, literal or regex). Reads bytes, so
it runs as a background job like search and publishes partial results every
120 ms. The view is usable throughout, and the two directions are incomplete in
opposite ways — an unfinished *include* shows too few rows and gains them; an
unfinished *exclude* shows too many and loses them — so the UI says which.
Governed by NFR-10, not NFR-9.

Filters compose, and tier 1 narrows the candidate set first, so a tier-2 pass
over "ERROR lines in the last hour" reads only those entries' bytes. Clearing a
filter is instant: the unfiltered `MergeIndex` is retained, never rebuilt.

#### What meets NFR-9 — corrected

M0 said: *"A filtered `MergeIndex` is simply one built over masked cursor
arrays… a handful of vectorised passes — this is what meets NFR-9."* The first
half is right and the second half left out the expensive part. The masks are
indeed a handful of passes (**650–855 Mrow/s**, so ~150 ms for 100M rows), but
a `MergeIndex` built over them has to **build its checkpoint table**, and that
is a full k-way merge of the kept rows at 6–10 Mrow/s.

The fix is `MergeIndex.derive_checkpoints`. The filtered merged order is a
*subsequence* of the unfiltered one — the same entries under the same sort key,
with some removed — so every unfiltered checkpoint is also a cut through the
filtered order, and all that changes is the arithmetic describing it: each
cursor becomes the kept entries before that cut (`Selection.rank`, one
`searchsorted` plus one masked pass per source) and the row becomes the sum of
the cursors. `tests/unit/test_filter.py` holds the derived table against a
from-scratch build over random masks, ties and skews, because a merge whose
order depended on how it was built would be the worst defect this design can
have.

Measured, 8 sources, rates over the **parent's** rows (§14.1g):

| Rows | Derive, 10% kept | Derive, 90% kept | Rebuild, 10% kept | Rebuild, 90% kept |
|---|---|---|---|---|
| 2M | 28 ms | 28 ms | 34 ms | 248 ms |
| 8M | 89 ms | 89 ms | 135 ms | 992 ms |
| 32M | 324 ms | 330 ms | 547 ms | 3973 ms |
| 100M (projected) | **1.0s** | **1.0s** | 1.7s | 12.4s |

Two things to read off it. **Deriving is independent of selectivity** and
rebuilding is not: the common real filter — "hide DEBUG" — keeps nearly
everything, which is exactly where a rebuild is worst, and there a derived
table is **12x** faster. And **NFR-9's 500 ms holds to roughly 45M rows, not to
100M**: at 100M rows a filter toggle is about a second on the reference
machine, spent almost entirely in two passes over the per-source keep masks.
That is stated here rather than rounded down. Closing the gap needs the masks
themselves to go — a sampled rank over the *predicate* instead of over a
materialised mask — which is M8 work at the earliest and is not worth doing
before anyone has a 100M-row set open.

#### Memory, and the strips

The passing set is a **1-byte-per-entry mask plus a block-sampled prefix sum**
(`merge.Selection`, BLOCK = 4096), not an array of passing row numbers. At
NFR-15's ceiling an array of row numbers would be 8 bytes a row; the mask is
one, and the sampled sum that makes `rank`, `position` and `take` O(1) adds
200 KB per 100M rows. This is the same trade as §6.1, in a smaller place.

The overview strips must show the filtered stream or they advertise rows the
view will not show (§8.1), and for three of the four predicates that costs
nothing: a **severity** filter zeroes the histogram's excluded columns (copied,
never written through the sidecar's mapping), a **source** filter drops that
source's histogram, and a **time window** clips the span. Only a text filter
has to rebuild a histogram, which it does from the kept entries' timestamps.

### 11.3 Copy and export (D9, FR-46a, FR-46b, FR-47)

The point of attribution is that a row pasted into a ticket stays traceable.
Every emitted row therefore carries its **source file** and its **original line
number within that file** — `line_no` from §2.3, not the merged row index.

**Formatters.** One interface, `RowFormatter`, serves clipboard and file export,
so there is exactly one implementation of attribution:

| Preset | Output |
|---|---|
| `annotated` *(default)* | `app.log:1      2026-10-04 14:22:08.113  Connection pool exhausted` |
| `aligned` | Exactly as displayed on screen, columns padded to the view's widths |
| `plain` | The verbatim line, as it appears in its own file *(corrected)* |
| `markdown` | A table with Source, Line, Time, Severity, Message columns |
| `csv` | RFC4180-quoted, one row per entry, same columns |
| `template` | A user string over `{source} {alias} {path} {line} {timestamp} {severity} {message} {row}` |

**`plain` is the verbatim line, not message-only.** *(Corrected: M0 said
"message text only, no timestamp, no attribution".)* M4 shipped it as the
verbatim line and that is the right behaviour: the preset exists to feed a
parser, a diff or a grep, and all three want the line that is in the file.
Trimming the leading timestamp would produce text that matches nothing in the
original, and `aligned` already covers "what I can see on screen".

M4 bound two of the presets to their own commands rather than to a preference —
**Ctrl+C** annotated, **Ctrl+Shift+C** plain — because they are wanted for
different things within one session: the first is evidence for a ticket, the
second is input for a tool. M7 added the other four under **Edit → Copy As**,
and the export dialog, which is where a `template` can be typed.

The row cap is on the *selection*, not on the preset, so dropping the
attribution is not a way around it; it is a refusal rather than a silent
truncation, because FR-47's export is the right tool for a whole view and it
streams.

**Export streams on the UI thread, and that is deliberate.** `session.export`
is a generator that yields a `Progress` after every batch of 2000 rows, driven
by a zero-delay `QTimer`; the event loop runs between batches, so the window
stays live without a second thread and without a lock. A worker thread is
*unsafe* here for the reason §13 gives: reading rows means `session.rows()`,
which mutates the decoded-text LRU and the merge's block cache. A find or a
mark scan is safe off-thread precisely because it touches neither. Column
widths for the aligned presets are measured on the first 2000 rows, because
measuring 41M before writing the first would defeat the streaming.

**Rules that fall out of the data model:**

- **Source naming** renders as basename (default, matching `app.log` /
  `SOA.log`), alias, or full path. Basename is the default because it is what
  someone reading a ticket needs in order to find the file.
- **Column widths** in `annotated` are computed from the widest value in the
  *selection*, not the whole log, so a 40-row copy is not padded to the width
  of a 41M-row file.
- **Multi-line entries** emit the annotation once, on the entry's first line;
  continuation lines are indented beneath it and inherit that line number. A
  setting annotates every physical line instead, with incrementing line
  numbers, for people pasting into tools that parse line references.
- **Line numbers are 1-based**, matching every editor a reader will open the
  file in.
- **Stale generations**: if a source was truncated or replaced since the rows
  were indexed (§7.2), those rows are marked in the output — a `?` after the
  line number, and a note on the export — rather than being given line numbers
  that no longer resolve (risk R10).
- Export (FR-47) differs from copy only in destination and in offering the
  whole view rather than the selection; filters apply to both.

### 11.4 Navigating (FR-41, FR-42, FR-43, FR-48)

**Go to timestamp** is free: `time_to_row` is one `searchsorted` per source
with no block replay, measured at 27 µs (NFR-6), so there is nothing to show
progress for at any file size. The dialog accepts four shapes, because a reader
with a log open has four different things in mind — a whole timestamp pasted
from a ticket, a date alone, **a time of day alone** (which takes its date from
the row the view is on; the log being read is usually one day's), and **a
signed step** like `+5m` from where they are.

**Next/previous by severity or by file** (FR-42) is deliberately not a scan
over merged rows: that would be a block replay every 4096 rows and a Python
loop over all of them, so finding the next CRITICAL in a quiet 10M-row log
would read the whole merge. Instead each source answers the question in its own
`severity` array — "the first entry at or after this position in this set" is
one vectorised test over a slice — and the nearest answer wins
(`session.nav`). The cost is one pass over the entries actually skipped, with
nothing decoded and nothing read from disk. Windows grow geometrically (16384
entries, then 4x a pass) because the common case is a hit a few hundred rows
away and the worst case is no hit at all.

It does **not** wrap. Silently going back to the top when you ask for the next
error is how you read the same error twice and conclude there are two; the end
of the log is reported instead. A *find* does wrap, because a search is a set of
places in the file and going round is how you check you have seen them all.

**Dragging a time range on the timeline strip** (FR-48) sets the time window of
the filter. The strip has one button, so the gesture is split by movement: a
click seeks (as it did at M5), and a drag past four pixels selects a range and
stops seeking. Scrubbing is what is given up on that strip, and §8.2 already
says it is a seek control and not a scrollbar — the minimap is the strip to
scrub on. The dragged window shades the *excluded* time rather than boxing the
included time, because the excluded rows are gone from the view and the
timeline is the only place left that can show how much was put aside.

---

## 12. Profiles

### 12.1 Format

**TOML**, extension `.lwprofile`, registered for double-click open (FR-53).
Chosen over JSON for comments and diff-friendliness; read with stdlib `tomllib`,
written with `tomlkit` so user comments and ordering survive a round-trip.

**Amended at M8: written by this project's own emitter, not by `tomlkit`.** The
engine's one hard dependency is numpy (§1), and `tomlkit` is a 400 KB parser
pulled in to preserve comments in a file this application writes whole. The
emitter is 120 lines, has a fixed section order, and writes its own explanatory
comments into every profile it produces — so a saved profile is a *better*
document than a round-tripped one, and a hand-edited profile stays readable
because `tomllib` reads it either way.

What that costs is honest and visible: a reader's own comments do not survive a
Save. `profile.comments_at_risk(path)` counts them before the write and the
status bar says how many went, which is the one thing that must not be a
surprise. The three ways out, if this turns out to matter, are to keep the
reader's comments attached to the keys they precede (which is `tomlkit` again),
to write beside rather than over (`.lwprofile` plus a `.lwprofile.local`), or to
leave it as it is — and the decision wants a user who has lost a comment, not a
guess now.

Windows paths are written as TOML **literal** strings (`'C:\Acme\logs\a.log'`)
rather than basic ones. Both are valid and `tomllib` reads either, but a basic
string doubles every separator (`"C:\\Acme\\logs\\a.log"`), and FR-53 asks for a
file a person can read and diff: a doubled path is the first thing a reader
would try to "fix".

```toml
format_version = 1
name = "Acme Gateway"
# Paths are absolute. No variable expansion, no relative root (D10) — a profile
# is machine-specific by design.

[view]
timestamp_format = "%H:%M:%S.%f"
relative_time = false
wrap = false
font = { family = "Cascadia Mono", size = 10 }
theme = "dark"
minimap = { visible = true, width = 80 }
timeline = { visible = true, width = 24 }
source_lanes = { visible = true, lane_width = 6 }
alias_column = true
line_number_column = false            # FR-29a, off by default

[copy]                                # FR-46a / FR-46b
format = "annotated"                  # annotated | aligned | plain | markdown | csv | template
attribute = true
source_as = "basename"                # basename | alias | path
annotate_continuations = false
# template = "{source}:{line}  {timestamp}  {message}"

[[source]]
glob = "C:/Acme/logs/gateway-*.log"
select = "newest"                     # all | newest | modified_within
count = 3                             # with select="newest"
alias = "gw"
colour = "#4C9AFF"
follow = true
# ts_format = "YMDHMSdotF"            # optional override (FR-13)
# encoding = "utf-8"
# skew_us = -252000000                # per-file offset, D2/FR-18

[[source]]
glob = "C:/Acme/iis/u_ex*.log"
select = "modified_within"
within = "7d"
alias = "iis"
colour = "#F5A623"
follow = true

[[source]]
ssh = "deploy@db01:/var/log/postgresql/postgresql.log"
auth = "agent"                        # agent | key | password  (D14, FR-7a)
# key_file = "C:/Users/dan/.ssh/id_ed25519"
# For auth="password": the password is NEVER stored here. It is prompted per
# session, or kept in the OS credential vault keyed by host+user (NFR-26).
credential_vault = true
alias = "pg"
colour = "#57D9A3"
follow = true

[filters.saved."errors only"]
severity = ["WARN", "ERROR", "FATAL"]

[highlight]
inherit_global = true
[[highlight.rule]]
name = "correlation id"
pattern = "cid=[0-9a-f]{16}"
is_regex = true
scope = "match"
fg = "#8777D9"
priority = 10

[[bookmark]]
source = "gw"
timestamp = "2026-10-04T14:22:08.120"
note = "pool exhausted"
```

#### As built at M8

The example above is the whole intended schema. What M8 reads and writes is a
subset of it, and the differences are deliberate rather than pending:

| In the example | As built | Why |
|---|---|---|
| `[view] timestamp_format`, `relative_time` | `[view.timestamp] mode`, `format` | FR-35 turned out to have *three* modes, not a format plus a boolean: absolute, elapsed from a zero point, and delta from the previous row. A boolean cannot say which (§9.6). |
| `font = { family, size }` | `font_point` | Family selection is not built (FR-38); the view uses the configured monospace family, so writing a family into a profile would be writing a preference nothing honours. |
| `minimap = { visible, width }` | `minimap = true` | The strips are a fixed 64 px (§8); there is no width to save. |
| `source_lanes = { visible, lane_width }` | `lane_width` | The lanes cannot be hidden — they are the one column that says where a row came from. |
| `theme = "dark"` | *(absent)* | One theme is built. FR-39 is a should, and a key that can only hold its default is a key that will be wrong later. |
| `[copy] attribute`, `annotate_continuations` | *(absent)* | Attribution is not a setting: FR-46a makes annotated and verbatim two commands, so there is nothing to save. |
| `[[source]] ssh = ...` | read, reported, not opened | FR-7 is M9. A profile naming an SSH source is **not** rejected and the host is not dropped: it is reported in the open-outcome panel, so a profile written for the whole set still opens the files this build can reach. |
| `[[bookmark]] timestamp = "2026-10-04T14:22:08.120"` | `wall_us`, plus `line` | See §12.2. |

Written in addition: `enabled` per source (FR-9), `skew_us` (FR-18), and
`[highlight] inherit_global` with `[[highlight.rule]]` entries in the same shape
the global store uses, so a rule can be moved between the two by copy and paste.

**A profile's rules are never written back to `QSettings`.** Opening a
colleague's profile must not edit your own list, and closing it must leave yours
as it was. With `inherit_global = true` the two are merged by name for the life
of the window, and the profile's version of a shared name wins — it is the one
the profile is for.

**Aliases are saved as custom.** A name in a profile is a name somebody typed,
so it arrives as `alias_custom` and the session's own shortest-unique rule
(§6, FR-29) leaves it alone. Without that, the first file to join the set would
silently rewrite it.

**Encoding and `ts_format` are written only when overridden**, never from
detection. Writing a detected value back would freeze a guess into the file, so
that a later build which detects better — or a file whose encoding changed at
rotation — would be forced to keep reading it the old way.

### 12.2 Resolution at open (FR-50, FR-51, FR-52)

1. Take each `path` or `glob` as an absolute path, verbatim (D10). A relative path
   in a profile is a validation error, reported rather than guessed at.
2. Resolve each `glob` and apply `select` — `all`, `newest` + `count`, or
   `modified_within` + `within`.
3. Open each resolved file; collect failures rather than aborting.
4. Report the outcome in one non-modal panel: resolved, unmatched globs, missing
   paths, unreachable hosts — each with a retry. The session opens with whatever
   succeeded.

**Amended at M8: a bookmark is `(source alias, timestamp, line number)`.** The
alias and the timestamp are right and for the reason given -- a row number is
derived from what is open and what is filtered, so a bookmark stored as one
moves to a different line the moment another file is added. But a timestamp is
not unique: a log that writes four lines in the same millisecond is ordinary,
and restoring by alias and timestamp alone lands on the first of that run every
time. A test caught it; the line number inside the source file disambiguates,
and is itself stable because it is a coordinate in a file rather than in a
merge. Restoring matches alias, then the run of equal timestamps, then the line
number within that run, and reports any bookmark whose source is not open
rather than dropping it.

Resolution collects and never aborts, and keeps three outcomes apart because
they mean different things and have different fixes:

* **missing** -- a named path that is not there. Probably a mistake.
* **unmatched** -- a glob that matched nothing. Probably Tuesday.
* **invalid** -- a spec that cannot be resolved at all, such as a relative path
  (D10). Always in the file rather than on the disk.

A file named twice -- by a glob and by a path, or by two overlapping globs -- is
opened once. Opening it twice would duplicate every one of its rows in the
merge, which reads as the log repeating itself rather than as a profile
mistake.

Resolved files keep the order their specs appear in, and within one glob they
are sorted: by name for `all`, by modification time for the policies that are
about time. A profile that opened its files in a different order on different
days would give every source a different lane colour each morning.

**Retry re-resolves; it does not reopen.** A glob that matched nothing at 09:00
usually matches at 09:05 because the writer has rotated, and what the reader
wants then is the missing file added to the session they are already reading --
not that session torn down and rebuilt around it, losing the scroll position
and the filter they had got to. The panel's Retry therefore resolves again and
opens only what is not already open, compared by resolved, case-folded path.

**A profile is applied in two halves.** Indexing is asynchronous (§5.3), so the
call that asks for the files cannot then install the aliases, the filter and the
bookmarks -- there is nothing yet to install them on. The view preferences go on
*before* the open, so the first frame is already the profile's; everything that
names a source by alias goes on at the end of the open. The synchronous path
(`background=False`, which the tests use) takes the same two steps, so it is not
a special case nobody runs.

### 12.3 Global settings

`%APPDATA%\LogWeave\settings.toml` holds the global highlight rules, default
theme and font, cache cap, poll intervals, default copy format, and recent lists
(FR-54). A profile may inherit or override.

**As built at M4, the view preferences live in `QSettings`, not in that file.**
Text size (FR-38), lane width (FR-28), the alias and line-number columns (FR-29,
FR-29a), the timestamp column and which highlight sets are active persist through
the platform store — the registry on Windows, a plist on macOS, an ini on Linux.
**Amended at M8: `settings.toml` is not built, and the recent lists went to
`QSettings` instead.** The reasoning above still stands and is why the file is
still wanted -- a TOML file under version control is the wrong place for "this
user's font is 13pt", and the registry is the wrong place for a ruleset a team
wants to review in a pull request. But every *user* of that file turned out to
belong on the other side of the line:

* The global highlight rules are already in `QSettings`, and a profile now
  carries its own (§12.1), which is how a team shares a ruleset today: in the
  profile, where the files it describes are.
* The recent-files and recent-profiles lists (FR-54) are the clearest case of
  "where this person left a window" in the application. They are per machine,
  per user, and nobody would review them -- so they are two `QSettings` keys,
  checked against the disk on the way out so a menu never offers a file that
  has gone.
* Cache cap, poll intervals and the default copy format have no UI yet. Writing
  a settings file to hold three values nothing can set is a format to maintain
  with no reader.

So what `settings.toml` is for is **sharing a ruleset without sharing a
profile**, and that is the shape it was built in at M9: an import and an export
of a rule set, not a second store with its own precedence rules against the
first. `settings.toml` itself is therefore never built — the name described a
preference file, and what was actually wanted was a shareable document. See
§10.1's M9 note for the format and `logweave/highlight/toml_io.py` for it.

Two rules that the store itself cannot enforce, so the reader does:

- **Everything read back is clamped or intersected with what exists.** The store
  is a registry key or a text file someone may edit, so a font size outside
  6–32 point is clamped rather than honoured, and a highlight set named in the
  store but absent from this version is dropped rather than looked up. A
  preference file must not be able to produce a window that cannot be used to
  fix itself.
- **`QSettings` never fails.** It returns whatever is there, or a default, and
  reports nothing — so a test that touches it is reading and writing the real
  user's preferences by default. The GUI suite points it at a temporary file per
  test (§15.2). This is the same class of defect the sidecar cache had at M2b,
  and harder to notice, because there is no error to miss.

**No secrets, anywhere.** Neither a profile nor the settings file ever contains a
password or passphrase (NFR-26). Credentials live in the Windows Credential
Manager (DPAPI-protected), keyed by `logweave:ssh:<user>@<host>`, with the
Keychain and Secret Service as the portable equivalents. The profile stores only
whether to consult the vault. This matters because profiles are plaintext TOML
that users are expected to put under version control.

---

## 13. Threading and concurrency

| Work | Where |
|---|---|
| UI, painting, all Qt objects | Main thread only |
| Format detection | Worker thread (I/O-bound, small) |
| Index build, severity scan | `ProcessPoolExecutor`, warm at start, writing into memmapped sidecars (§5.3) |
| Checkpoint build | **`ThreadPoolExecutor`**, up to `BUILD_WORKERS_MAX` threads over time-partitioned windows (§6.3). Corrected at M9: this row grouped the build with the indexer, and the reason for processes does not apply to it -- the build is pure NumPy and `np.lexsort` releases the GIL (5.35x on 8 threads), where indexing runs `re` and does not. Threads also keep the mapped arrays and `Selection` objects shared rather than pickled, which is what lets a filtered merge use the same code |
| Search, tier-2 filter, mark scan | Worker thread per job, cancellable, chunked, progress reported |
| Tier-1 filter (severity, source, time) | Main thread: vectorised masks and derived checkpoints, applied in the same turn as the click (§11.2) |
| Export | Main thread, as a generator driven by a zero-delay timer (§11.3) |
| Watchers | One thread per watcher kind; events queued to the UI thread |
| SSH I/O | Dedicated thread per connection |

Rules:
- No Qt object is touched off the main thread. Cross-thread delivery is by
  `Signal` with a queued connection, or `QMetaObject.invokeMethod`.
- **A `QObject` with no parent is owned by PySide, and dropping the last Python
  reference deletes it immediately.** So a reference to an object that lives on
  a worker thread must be held until that thread has *finished*, not until its
  work has. Added at M9, after this was the load-bearing cause of an
  intermittent access violation that predated the milestone: a slot connected
  to the indexing worker's own `finished` signal set `self._worker = None` --
  on the main thread, while the worker thread was still unwinding that very
  emission -- and the thread then read freed memory. `ui/indexing.start`
  already wires `worker.finished -> worker.deleteLater`, which deletes it
  correctly on its own thread; the refcount drop was racing that and sometimes
  won.

  Two corollaries, each of which was separately a crash:

  - **Never join a thread from a slot its own worker's `finished` raised.**
    `QThread::wait` from there races the thread's teardown of its posted
    events, including that `deleteLater`. Nothing needs joining there in any
    case: `start` has the thread quit and delete itself.
  - **One reference per live thread, not one slot.** `_indexing_finished`
    starts the next queued batch, and it can do so before the previous thread
    has emitted `finished`; a single attribute was overwritten at that moment
    and left a running `QThread` as a child of the window with nothing holding
    it. Destroying a running `QThread` aborts the process rather than raising,
    so `MainWindow` keeps a list and `closeEvent` joins all of it.

  The whole class is *invisible from Python*: the faulting thread carries no
  Python frame, so `faulthandler` names it `[QThread]` with `<no Python frame>`
  and prints the main thread's unrelated stack below it. See `docs/BACKLOG.md`
  item 0 for how long that cost.
- Every long operation is cancellable and reports progress (NFR-11).
- The paint path never blocks on a lock. Index arrays are append-only and
  published by an atomic generation-counter swap, so a paint always reads a
  consistent snapshot without locking.
- Paints read memmapped arrays directly; readers never wait on writers.
- **A worker must not call `session.rows()`.** It mutates the decoded-text LRU
  and the merge's block cache, so touching it off the main thread is a data
  race with the paint path on every row. This is the line that decides which
  job gets a thread: a find, a tier-2 filter and a mark scan read the index
  arrays and the sources' bytes and write nothing back, so they are safe; an
  export reads *rows*, so it stays on the main thread and yields between
  batches instead (§11.3). Added at M7, after it was the first question asked
  of every new job.

## 14. Performance plan

Risk R1 is the project's main technical risk, so measurement comes first, not last.

**`tools/bench.py` exists before the UI does.** It benchmarks, against a generated
corpus, each of: line splitting, timestamp extraction (vectorised and scalar),
severity scan, full index throughput, checkpoint build, `row_at`, `time_to_row`,
and paint-path row assembly. It runs in CI on every commit and fails the build on
a regression beyond a tolerance.

### 14.1 Measured — M0 result

Python 3.14.5, NumPy 2.5.0, 2019 Coffee Lake laptop (12 logical cores), 64MB
chunk of ~1M lines in `YYYY-MM-DD HH:MM:SS.ffffff`. Single-threaded kernels.

| Stage | Measured | Mechanism |
|---|---|---|
| Line split | **640 MB/s** | `frombuffer` + `flatnonzero` |
| Line split, lone-CR variant | 467 MB/s | FR-6 secondary scan (§3.3) |
| Timestamp extract, vectorised | **149 MB/s** | §4.4 column arithmetic |
| Timestamp extract, per-line regex | 14 MB/s | 11× slower |
| Timestamp extract, `strptime` | 3.2 MB/s | **47× slower** — logmerger's approach |
| Severity, fixed offset | **320 MB/s** | §10.3 primary path |
| Severity, regex fallback | 7.4 MB/s | §10.3 fallback; **below NFR-3** |
| Histogram | 46M entries/s | `bincount` |
| Strip repaint, 800px | 74µs | from the prepared prefix sum (§8.1) |
| **Full index pipeline** | **98 MB/s one core** | split + extract + severity + entries |
| **Projected aggregate** | **~820 MB/s** | 12 cores at a pessimistic 70% |
| Merge checkpoint build | 7.7M rows/s | §6.3, 8 sources, serial. **27.1M rows/s across 8 threads at M9** |
| `time_to_row` (seek) | **27µs** | NFR-6 budget is 50ms |
| Checkpoint memory | **0.0196 MB / 1M rows** | vs 8 MB/1M materialised — **409×** |

**Verdict on risk R1 and decision D8: no native code is required.** NFR-3's
≥100 MB/s aggregate is met with roughly 8× margin. A 1GB log indexes in ~10s on
one core and ~1.5s across the pool. Note the hardware is a 2019 part; the budgets
in PRD §8.1 assume a 2024-era machine, so there is further headroom there.

Run-to-run variation of 15–20% is normal on a laptop under thermal load. Compare
components within one run, not across runs.

#### M1 result — the real modules

M0's figures came from prototype kernels. M1 replaced them with the shipped
modules, which differ in two ways that could each have cost throughput: the
extractor became **generic** (layout-driven, serving all 15 catalogue formats
rather than one hardcoded ISO layout) and it gained **field-range validation**
that the prototype skipped. Same machine, same 64MB chunk, measured in one run:

| Stage | M0 prototype | M1 shipped | Note |
|---|---|---|---|
| Line split | 963 MB/s | **962 MB/s** | unchanged; promoted verbatim |
| Timestamp extract | 275 MB/s | **229 MB/s** | −17%, buys generality + validation |
| Severity, fixed offset | 433 MB/s | **422 MB/s** | −3% while carrying 2.4× the words |
| **Full index pipeline** | 98–101 MB/s | **128 MB/s one core** | 76-byte lines |

The stage comparisons above are within one run on identical bytes, which is the
only way they mean anything. The **committed gate** (`tools/bench.py`, baseline
in `tools/bench_baseline.json`) uses its own synthetic corpus at ~67 bytes/line
and reports **90 MB/s single-core, ~758 MB/s projected aggregate**. The two
headline figures differ because MB/s is sensitive to line length — shorter lines
mean more lines per megabyte and so more per-line work — not because anything
changed. Treat the gate's number as the one to compare future runs against, and
never compare across workloads: `bench.py` enforces this with a
`same_workload` guard that refuses a baseline recorded at a different chunk size
or source count.

The 17% given up on extraction is a deliberate trade: a generic kernel means a
new format costs a regex and no new code, and the validation is what lets
detection cross-check itself against the regex oracle (§4.3 step 6b). NFR-3 is
met with ~7× margin either way.

**Both deltas were found by measurement, not assumed.** A first cut of the wider
severity ruleset cost 41% of that stage; §10.3's prefilter and lazy gathers
recovered it. Without the M0 benchmark harness to localise the cost, a 41%
regression inside a stage that is itself only a third of the pipeline would
simply have been absorbed and never noticed.

#### Merge engine result

Same machine, 2M rows across 8 sources, measured against the shipped
`MergeIndex`:

| Operation | Measured | Budget | Note |
|---|---|---|---|
| `time_to_row` (seek by time) | **26.6 µs** | NFR-6: 50 ms | no replay at all — ~1900× margin |
| 60 rows while scrolling | **49.4 µs** | NFR-5: 16 ms frame | the number that decides whether scrolling is smooth |
| 60 rows after a random jump | 2.77 ms | NFR-5: 16 ms frame | honest worst case: one full block replay |
| `row_at`, working set cached | **8.2 µs** | — | |
| `row_at`, cache cleared | 2.99 ms | — | **365× worse than warm** |
| Block cache hit rate, scrolling | **98.5%** | — | |
| Checkpoint build | 7.7 M rows/s | — | serial. **Parallelised at M9: 27.1M rows/s on 8 threads, 3.3×** (§6.3) |
| Checkpoint memory | **0.0196 MB / 1M rows** | vs 8 MB/1M materialised | **409× smaller** |

Two things worth drawing out. The **365× gap between a warm and a cold
`row_at`** is the entire justification for the block cache in SPEC 6.2 — without
it, every paint during a scroll would pay the 3 ms replay, and 60 fps would be
impossible. And a **cold jump costs 2.77 ms**, which fits a frame but is 56×
a scroll step, so the view should prefetch adjacent blocks after a seek rather
than assume a jump is as cheap as a scroll.

Both numbers took a corrected benchmark to see. The first attempt rebuilt the
whole index per probe, so "cold seek" actually measured 250 ms of checkpoint
construction; the second reused random probes for the warm case, which miss a
64-block cache almost every time and so measured the cold path twice under two
names.

### 14.1b Measured — M3 result (the paint budget)

Run `python tools/bench_ui.py`. Windows 11, Cascadia Mono 10pt, 8×17px cell,
1400px-wide window, one source, 20 000 entries.

Two measurement traps had to be removed before any of these numbers meant
anything, and both had produced optimistic figures:

- **The offscreen Qt platform has no font database.** Every family resolves to
  the empty string, `fixedPitch()` is False, and every glyph measures 13×13. Text
  timings taken there are a fallback renderer's and were out by roughly 2×. The
  bench opens a real window, parked off-screen.
- **`resize()` on a widget that was never shown does not reach the viewport.**
  The row count came back as 28 at every window height while the frame time still
  grew, which is how it was caught. The bench now shows the window and asserts
  the viewport actually grew.

A top-level window is also clamped to the physical screen, so heights above the
display cannot be measured this way and the bench says when it was clamped.

| Operation | Measured | Budget | Verdict |
|---|---|---|---|
| **Scroll step** (3 rows, ordinary lines) | **0.97 ms** | 16 ms | **16× under** |
| **Scroll step** (3 rows, long lines) | **1.27 ms** | 16 ms | **13× under** |
| Full repaint, 48 rows, ordinary lines | 13.6 ms (284 µs/row) | 16 ms | inside |
| Full repaint, 48 rows, long lines | **18.5 ms** (385 µs/row) | 16 ms | **over** |
| `session.rows(56)` | 0.63 ms | — | 4% of a frame |
| `format_wall_us` | 2.58 µs | — | 0.15 ms for 60 rows |

**The scroll step is the number that matters**, and it is comfortable. It is also
not free: it costs 1 ms instead of 14 ms because of two deliberate choices.

1. **`scrollContentsBy` blits the viewport** and lets Qt damage only the newly
   exposed band, so `paintEvent` honours `event.rect()` and paints three rows for
   a three-row wheel step instead of a screenful.
2. **The message is sliced to the visible character window** before being drawn.
   This is legitimate only because the font is fixed-pitch, and it is what makes
   paint cost independent of line length: a 4000-character stack trace measured
   **61 ms** a frame drawn whole against **5.6 ms** sliced. Stack traces and SQL
   are entirely ordinary log content, so without this the budget is missed by 4×
   on real data rather than in theory.

Painting in passes -- one per clip region rather than one per row -- and
freezing the timestamp column (FR-36a, which narrows the scrolling area and so
the glyph count) took long lines from 20.6 ms to 18.5 ms. Still over.

**The residual breach is a full repaint of long lines.** A full repaint happens on
a seek, a resize or a filter change — never on a scroll. Its cost is linear in
visible rows, so it crosses 16 ms somewhere around 40–55 rows depending on line
length, and a larger display makes it worse.

The cause is Qt's raster text path at roughly **1.8 µs a glyph**, and it is not
addressable by tuning. Measured and rejected:

| Attempt | Result |
|---|---|
| One `drawText` a row instead of two | 14.94 ms vs 15.03 ms — **no change** |
| `PreferNoHinting` | 16.7 ms — worse |
| `NoSubpixelAntialias` | 15.9 ms — worse |
| `NoAntialias` | 19.6 ms — much worse |
| Consolas instead of Cascadia Mono | 15.2 ms — noise |
| `ARGB32` vs premultiplied vs `RGB32` | identical |
| `QStaticText`, cached across frames | 1.86× faster **on a cache hit only** |

Merging two draw calls into one changing nothing is the decisive result: the cost
is per *glyph*, not per call, so there is no batching win to be had. `QStaticText`
is the only real speedup and it only helps re-display — a seek misses the cache by
definition, which is exactly the case that is over budget.

So the fix, when it is needed, is to stop asking Qt to shape and rasterise text
every frame: a **fixed-pitch glyph atlas**, each ASCII glyph rastered once and
blitted per character, which is what terminal emulators do. That is ADR-4's
native-accelerator question, which now has a concrete trigger (>40 visible rows
of long lines) and a concrete target (1.8 µs a glyph). It may not need native
code at all — blitting from an atlas into the backing store is expressible in
NumPy.

### 14.1c Measured — M4 result (highlighting in the frame)

`python tools/bench_ui.py`, same machine, font and method as §14.1b, 48 visible
rows, four runs. The "exception spans" case is a synthetic trace corpus
averaging six highlighted spans a row.

**Taken after the painter-font defect in §9.1 was fixed.** Everything measured
during M4 before that point — including the span-cost progression in §9.3 — was
drawn in a 9pt proportional UI face, not the monospace one, and is not
comparable with §14.1b or with these.

| Case | Rules off | Rules on | Delta | Verdict |
|---|---|---|---|---|
| Full repaint, ordinary lines | 10.85 ms | 10.94 ms | **+0.09 ms** | inside |
| Full repaint, long lines | 17.63 ms | 18.12 ms | **+0.46 ms** | over, as at M3 |
| Full repaint, exception spans | 20.09 ms | 23.14 ms | **+3.09 ms** | over |
| **Scroll step** (worst case) | — | **1.48 ms** | — | **11× under** |

The ordinary-lines delta is inside the run-to-run spread, which was −0.12 ms to
+0.11 ms over the four runs. The claim that holds is "not measurable at this
resolution", not "+0.09 ms".

**The exception-spans breach is not caused by highlighting.** It was already
20.1 ms with every rule off, which is §14.1b's residual breach — Qt's raster
text at ~1.8 µs a glyph on a full repaint of long content — and it dominates the
3.09 ms the rules add. The conclusion of §14.1b is unchanged and item 4 below is
still the fix; M4 makes it slightly more urgent without changing its shape.

Getting the span cost there took two changes, described in §9.3, from a starting
point 4× higher. The headline is the same as M3's: the cost is per glyph, so the
win came from not drawing any character twice, not from batching calls.

### 14.1d Measured — M5 result (the overview strips, risk R3)

`python tools/bench.py` and `python tools/bench_ui.py`, same machine, font and
method as §14.1b/c. The strips were measured at 844 px tall, which is what a
1080p screen allows a top-level widget; a strip's cost is linear in its height,
and the bench says when a request was clamped.

| What | Cost | Against |
|---|---|---|
| Build the histogram | 38.2 M entries/s | ~3% of the indexing budget |
| Build the prefix sum | 3.24 ms | once per index or append, never a repaint |
| Range-sum one strip, 800px | **83 µs** | SPEC 8's claim, confirmed |
| **Repaint both strips (a scroll)** | **0.63 ms** | **26× under** the 16 ms frame |
| **Re-aggregate both strips (a resize)** | **3.85 ms** | **4× under** |
| Histogram in memory, 64 MB chunk | 4.67 MB | "a few MB a source" |

**Risk R3 is contained, and not for the reason the spec expected.** §8 worried
about the aggregation, and the aggregation is 0.15 ms — a rounding error. The
cost was entirely in turning it into pixels, and the first version of
`render_rgba` took **5.65 ms a strip**: two strips at 11.3 ms left 4.7 ms of a
frame for the view beside them, which is R3 arriving by a door the spec was not
watching.

Two changes, both in `session/overview.py`, took it to 0.84 ms:

- A pixel row is eight contiguous severity runs plus a background run, so
  `np.repeat` builds the whole row-major class map in one call. The version it
  replaced ran eight broadcast comparisons over the entire buffer to work out
  which class owned each pixel: 1.2 ms of the old figure, for an answer that
  was already implicit in the widths.
- `np.take(..., out=buf)` writes colours straight into the destination.
  Indexing a three-channel *view* of the RGBA buffer instead allocated the
  result and copied it across a stride of four — 1.5 ms of its own, for a
  slicing convenience.

The lesson is the same one M3 and M4 both produced from the other direction:
the cost in this application is never where the data structure is, it is in the
per-pixel or per-glyph work at the end of it.

### 14.1e Measured — M6 result (following, risk R5)

`python tools/bench.py`, same machine and method as §14.1a–d, at the committed
baseline's shape: 64 MB of log, a 2,003,000-row merge over 8 sources.

NFR-8 allows **200 ms** from a line being written to it being on screen. That
budget has two halves, and both are now numbers:

| Half | Cost | Note |
|---|---|---|
| noticing | ≤ **150 ms** | bounded by the poll interval, not by work |
| doing | **~19 ms** | the whole of `FollowEngine.apply`, worst case below |

#### Noticing

| What | Cost | Against |
|---|---|---|
| one `os.stat` probe | 12 µs | — |
| one pass, 8 sources | **134 µs** | **0.09% of one core** at 150 ms |

This is the measurement that retired `ReadDirectoryChangesW` from the plan
(§7.4). The spec reserved it for local files on the premise that polling fast
enough for NFR-8 would be too expensive; at 0.09% of a core it is not, and a
Windows-only notification path with its own failure modes buys latency that is
already inside budget.

#### Doing

Each incremental structure is measured against the full rebuild it replaces,
because that is the only interesting question about it.

| What | Rebuild | Incremental | Ratio |
|---|---|---|---|
| density histogram (§8.1) | 54 ms (36.8 Mrow/s) | **49.7 µs** | **1090×** |
| merge checkpoints (§6.4) | 274 ms (7.3 Mrow/s) | **0.72 ms** | **381×** |
| checkpoints, writer 30 s behind | 274 ms | **2.3 ms** | 121× |
| index splice (§7.3) | — | **13 ms** | O(entries) — see below |
| strips re-aggregate (§14.1d) | — | 3.85 ms | unchanged from M5 |

Both rebuild figures are what a tick would have cost without the work done at
M6, and both miss FR-21's 200 ms on their own at 10 M rows — which is the size
at which people actually tail things.

**The one term that still scales with how much log is open is the index
splice**, which concatenates the prefix and the tail at ~21 bytes an entry.
13 ms on a 2 M-entry index is inside budget and is the next thing to attack
(§14.2 item 6). It is recorded here rather than fixed because the number had to
exist before the complexity of a chunked index could be justified.

#### The mapping decision, measured before it was taken (§7.5, NFR-20)

Windows refuses a truncating reopen against a mapped file, so a followed source
gives up its mapping. The cost of that:

| 60-row paint, 200 k-line file | Cost | Against a 16 ms frame |
|---|---|---|
| mapped | 43 µs | 0.3% |
| positional (followed) | **660 µs** | **4%** |

15× worse per read and still 4% of a frame, against a writer whose own log
rotation would otherwise fail. Bulk reads are chunked rather than per row, so
one syscall covers a megabyte there and indexing is unaffected.

### 14.1f Measured — M6a result (the mark scan, FR-31a)

`python tools/bench.py`, same machine and method as §14.1a–e.

The question is what it costs to answer "where in the whole file are this rule's
hits", and the answer turns out to be governed by something §10.1 did not say:
**`re` has no DFA, so an alternation costs roughly linearly in its branch
count.**

| Pattern | Throughput | 64 MB set |
|---|---|---|
| one case-sensitive literal | **439 MB/s** | 0.1 s |
| one case-insensitive literal | **40.7 MB/s** | 1.6 s |
| three rules, one alternation | 6.9 MB/s | 9.3 s |
| five rules, one alternation | 3.8 MB/s | 16.6 s |
| **five rules, five separate passes** | **8.6 MB/s** | 7.4 s |
| the full default ruleset (30 branches) | **0.39 MB/s** | **166 s** |

These rows are measured over a fixed 2 MB subject rather than the whole chunk
(`MARK_SUBJECT_BYTES`), because the last one alone would otherwise be four
minutes of a harness that has to stay runnable, and because the figures are a
property of `re` rather than of the corpus size. The absolute values move
20-30% run to run under thermal load -- the harness says as much in its own
header -- so what the decisions below rest on is the **ratios**, which are
stable across runs.

Three decisions come straight off that table:

1. **Scan per rule, not per alternation.** Five passes beat one five-branch pass
   by 2.2x on the same subject, and scale predictably instead of cliff-edging.
   This is the exact opposite of the right answer for painting, where the
   subject is one short line and entering the engine dominates -- which is why
   §10.1's single alternation stays as it is for the view.
2. **Marking is opt-in per rule.** The last row is what a global "mark
   everything" switch would cost. Nobody waits most of three minutes for an
   overview.
3. **The case flag is not free.** One literal loses 11x to case-insensitivity,
   because `re`'s fast substring path goes with it. Worth knowing, not worth
   acting on: a rule that has to match `Timeout` and `timeout` is the normal
   case, and 40.7 MB/s is already inside what a background job can absorb.

Drawing the marks is not measurable against the aggregation it sits beside: a
layer is a sorted array and a pixel column is two `searchsorted`s, so a repaint
is O(pixels × log hits) and the strips' 3.85 ms re-aggregation (§14.1d) is
unchanged.

### 14.1g Measured — M7 result (search and filtering)

`python tools/bench.py`, same machine and method as §14.1a–f; the rows are in
`tools/bench_baseline.json` under `find_*` and `filter_*`.

**Searching** — 64 MB subject, needle absent, which is the shape of a search
someone is hunting with:

| How | Throughput | Projected 10 GB |
|---|---|---|
| `mmap.find`, in place (`LogSource.find`) | **2257 MB/s** | **4.5 s** |
| `bytes.find` over 4 MB chunks | 1318 MB/s | 7.8 s |
| fold with `bytes.lower()`, then `bytes.find` | 600 MB/s | 17 s |
| `re.finditer` with `IGNORECASE` | **88 MB/s** | **1.9 minutes** |
| `re.finditer`, a literal-prefixed regex | 1406 MB/s | 7.3 s |

**NFR-10 (a literal across a 10 GB merged set in under 5 s) is met, but only
in place.** Chunked reads give 7.8 s, so `LogSource.find` exists to answer out
of the mapping and `FileSource` overrides it; the 1.7x is the whole margin. The
case-insensitive row is the other finding: `re.IGNORECASE` is 15x the same
literal read the same way, because the fast substring path goes with the flag,
and ASCII folding recovers 6.8x of it for one extra pass over the bytes. Four
threads were measured at 1937 MB/s against one thread's 2257 — `mmap.find`
holds the GIL — so the scan stays single-threaded per source.

**Filtering** — 8 sources, a scattered mask, rates over the *parent's* rows so
that both arrangements are charged for the same job:

| Rows | Masks | Derive, 10% kept | Derive, 90% kept | Rebuild, 10% | Rebuild, 90% |
|---|---|---|---|---|---|
| 2M | 1 ms | 28 ms | 29 ms | 32 ms | 248 ms |
| 8M | 12 ms | 89 ms | 89 ms | 135 ms | 992 ms |
| 32M | 49 ms | 324 ms | 330 ms | 547 ms | 3973 ms |
| 100M (projected) | ~150 ms | **1.0 s** | **1.0 s** | 1.7 s | 12.4 s |

The masks were never the problem, and §11.2 claimed they were the whole of it.
The cost is the filtered merge's **checkpoint table**, which the original text
did not mention: rebuilding it is a full k-way merge of the kept rows, so it is
linear in selectivity and worst for the commonest real filter — "hide DEBUG"
keeps nearly everything, and there a rebuild is 12.4 s against a derived
table's 1.0 s. Deriving (§11.2) is selectivity-independent because it is a few
passes over the keep masks and one `searchsorted` per source per checkpoint.

**NFR-9 (toggle a filter on a 100M-row set in under 500 ms) holds to roughly
45M rows and not to 100M**, where it is about a second. The remaining cost is
two passes over 1-byte-per-entry masks, which is a floor for as long as the
passing set is a materialised mask at all; removing it means ranking the
*predicate* instead, and that is not worth building before anyone has a
100M-row set open. Recorded here rather than rounded down, and listed in §14.2.

**What is not measurable here.** Marking a find's hits on the strips is free on
top of §14.1f: a `MarkLayer` is a sorted time array and a pixel column is two
`searchsorted`s. Painting the hits in the view re-matches the term over the ~48
rows on screen, which does not register against the 1.48 ms scroll step of
§14.1c. Export is bounded by `session.rows()` and the formatter, not by the
file: 2000-row batches on a zero-delay timer, each a few milliseconds, which is
what keeps the window live without a thread (§11.3).

### 14.1h Measured — M8 result (the timestamp column, FR-35)

A configurable format is rendered per visible row per frame, so the question
is what it costs against the fixed one it replaces. Measured over a 60-row
frame, best of five runs, same machine as §14.1a–g:

| Rendering | Per frame | Per row |
|---|---|---|
| `civil.format_wall_us` (the fixed column, M3) | 362 µs | 6.0 µs |
| `timefmt` absolute, full pattern | **419 µs** | **7.0 µs** |
| `timefmt` absolute, time only | 413 µs | 6.9 µs |
| `timefmt` delta | 445 µs | 7.4 µs |
| `timefmt` elapsed | 452 µs | 7.5 µs |
| `timefmt` absolute, no per-day cache | 937 µs | 15.6 µs |
| `datetime.strftime` for comparison | 714 µs | 11.9 µs |

**A configurable format costs 0.06 ms of a 16 ms frame over the fixed one**,
against a worst measured scroll step of 1.48 ms (§14.1c). Two findings sit
behind that, and both were places where the obvious implementation was twice
the cost:

1. **The date half of a pattern is rendered once per day, not once per row.**
   A pattern's date fields cannot change within a day and consecutive log rows
   are nearly always on the same one, so `_day_template` pre-renders them into
   a `str.format` template and a row is one `format` over the clock fields.
   Without it the same column is 15.6 µs a row — worse than `strftime`, which
   it exists to beat.
2. **The relative modes' overflow guard has to be one integer comparison.**
   The first version called `_shape_for` on every row to find out whether the
   offset fitted the column, which measured 22.2 µs a row — three times the
   absolute path — for a branch that should never be taken. The shape now
   carries the largest offset it covers (`_Shape.covers`), and the reshaping
   happens only on the path no row should reach.

Nothing here is near a budget, which is the point of recording it: the column
was the one part of the frame that had been allowed to assume a fixed format,
and it now reads a compiled one for 6% more than it used to spend.

### 14.1i Measured — M8 result (the profile path, FR-49 to FR-52)

`python tools/bench.py`, which from M8 carries both the timestamp column and
the profile benches so they are gated like everything else. Same machine and
method as §14.1a–h.

Opening a profile is not in a frame budget: it happens once, on a menu command,
and the open it starts is dominated by indexing. It is measured because the two
parts that can surprise someone are proportional to something the *user*
controls rather than to the log — a glob over a log directory nobody prunes,
and a profile carrying a bookmark per incident for a year.

| Operation | Cost |
|---|---|
| write a profile (12 sources, 100 bookmarks) | 0.93 ms |
| read one back, validated | 4.5 ms |
| resolve one glob over 2000 files, `select = "all"` | **46 ms** |
| the same glob, `select = "newest"`, count 3 | 68 ms |
| resolve the same glob with `Path.resolve()` dedupe | **549 ms** |

**One finding, and it changed the code.** Deduplicating the resolved files with
`Path.resolve()` — the obvious call, and what was written first — cost 0.55 s
for one glob over 2000 files, because `resolve()` asks the filesystem and that
is roughly 0.25 ms a path on Windows. It is now
`normcase(normpath(abspath(path)))`, which is string work: **12× faster, and
the whole resolve is now cheaper than reading the profile that asked for it.**
What that gives up is seeing through a junction or a symlink, so a profile that
names one directory twice under two mount points opens those files twice. That
is a rare way to write a profile and a visible one when it happens — the source
list shows the file twice, under two names — against half a second of lag on
every open, which is neither.

`select = "newest"` is slower than `all` despite opening three files instead of
2000: it has to `stat` every match to find out which three. That is inherent
and it is the right trade — the alternative is trusting the name, and a profile
written for `gateway-*.log` cannot know whether that is a sequence number or a
date.

**A correction to §14.1h.** Its "absolute, no per-day cache" row at 15.6 µs is
not reproducible from this tree, and the row has been left in place because the
decision it records is real: the *original* implementation did per-row calendar
work and a per-row dict, and replacing that with a pre-rendered day template
took the column from 15.6 µs a row to 7.0. But rebuilding that template is
itself cheap, so defeating the cache — one row per day, a miss on every row —
now measures the same as hitting it (2.92 µs against 2.97 µs on this run). The
cache is worth keeping and is no longer worth 2× on its own.

The absolute numbers in this run are also about 2.4× lower than §14.1h's across
every row of that table, fixed column included, which is the run-to-run
variation the harness warns about in its own header — a laptop under thermal
load. The ratios, which are what the decisions rest on, are unchanged: a
configurable format still costs about 1.2× the fixed one it replaced, and the
relative modes are if anything cheaper than the absolute one because they
render fewer groups.

### 14.2 Remaining performance work

In priority order. Native code stays off the table until these are exhausted (D8).

1. **A vectorised multi-pattern matcher** to replace the regex severity fallback,
   built from NumPy primitives (case-folded buffer, candidate filtering on a rare
   byte signature, verification on candidates only). The fallback is the one path
   that misses NFR-3, so this is the only outstanding budget breach.
2. **Extraction is now the dominant cost** at 54% of the pipeline. Of its ~430ms
   per 64MB: ~165ms gathers, ~90ms arithmetic, ~21ms validation. The gathers are
   the target.
3. **`merge_row_at` is 1.2ms cold** because it replays up to 4096 rows. Harmless
   with the BlockCache (§6.2) that the prototype lacks, but worth confirming once
   the cache exists — a 60-row paint must stay well inside the 16ms frame.
4. **A fixed-pitch glyph atlas** for the merged view, replacing `drawText` in
   `paintEvent`. The only remaining budget breach after M3 (§14.1b): a full
   repaint of long lines costs 18.5 ms against a 16 ms frame, at ~1.8 µs a glyph,
   and no Qt-level tuning moves it. Scrolling is unaffected, so this is a seek-
   and-resize problem rather than a smoothness one, which is why it sits here and
   not above item 1. M4 confirmed the diagnosis from the other direction: a
   span-heavy full repaint is 23.1 ms, of which 20.1 ms is already there with
   every highlight rule switched off (§14.1c).
5. Only then: an isolated native accelerator (Rust via PyO3, or Cython) behind a
   feature flag, with the pure-Python path retained as the reference implementation
   and the two cross-checked against the corpus in tests. Items 1 and 4 are the
   two candidates; item 4 may well be achievable in NumPy alone.
6. **A chunked `FileIndex` that appends in place**, removing the splice from the
   follow path. Added at M6: every other structure a tick touches is now
   O(appended), and the splice is the only one left that is O(entries) — 13 ms
   on a 2 M-entry index (§14.1e). It is inside NFR-8 today and rises linearly
   with how much log is open, so it is the term that decides how large a set can
   be tailed. Below items 1–4 because it breaches nothing yet.

7. **NFR-9 beyond 45M rows (M7).** A filter toggle on a 100M-row set is ~1.0 s
   against a 500 ms budget (§14.1g). The cost is the per-source keep masks: one
   byte an entry, written once and then read twice — once to build
   `Selection`'s sampled prefix sum, and once to rank the parent's checkpoint
   times. Both passes disappear only if the passing set stops being a
   materialised mask, which means evaluating the predicate at rank time
   instead. That is a larger change than it sounds — every `Selection` caller
   would have to accept a predicate — it buys nothing at the sizes anyone is
   reading today, and the arrangement it replaced (rebuilding the filtered
   merge) is 12x worse. Deferred, measured, and written down.

## 15. Testing

### 15.1 Corpus (`tools/gen_corpus.py`)

Generates logs with **known ground-truth ordering**, so merge correctness is
checkable exactly:

- every format in the §4.1 catalogue
- multi-line entries and stack traces
- out-of-order timestamps, duplicate timestamps
- midnight and New Year rollover for yearless and dateless formats
- mixed line endings; UTF-8, UTF-8-BOM, UTF-16LE, CP1252; invalid byte sequences
- a 1MB single line; a file with no timestamps; an empty file; a file of one
  partial line
- CSV with quoted newlines; JSONL with varying key order
- size tiers: 1KB, 1MB, 100MB, 1GB, 10GB (large tiers generated on demand, not
  committed)
- **known line numbers**: every generated entry records the physical line it starts
  on, so copy/export attribution (D9) is checked against ground truth, including
  across chunk boundaries and for multi-line entries
- a file with more than 4.29×10⁹ lines is *not* generated; `line_no` saturation is
  covered by a unit test that injects the boundary directly

logmerger's own test fixtures (`tests/log1_ooo_*.txt`, `log0_no_timestamps.txt`,
`log1_*_with_multiline.txt`) are imported as a regression baseline.

### 15.2 Layers

| Level | Scope |
|---|---|
| Unit | Format detection and ranking; extraction against ground truth; rollover; `days_from_civil`; severity folding; checkpoint arithmetic; sidecar validation; profile round-trip; `line_no` chunk-base fixup and saturation; every copy/export formatter preset |
| Attribution | For a merged selection spanning several sources, assert each emitted row's `source:line` resolves to byte-identical text when that file is independently read at that line number (D9). Run after append, after rotation, and after truncation |
| Locked files | The §7.1.1 ladder: a writer holding an exclusive lock, each rung forced to fail in turn, non-admin rung-3/4 refusal, and the "follow disabled on a VSS snapshot" behaviour |
| Property | Generate random entry sets, index them, assert the merged order is exactly `sorted(by (ts, source_order, entry_index))`; assert `row_at(time_to_row(t)).ts >= t` and adjacency invariants |
| Integration | Open → index → merge → read, headless, no Qt. Append, rotate, truncate. Disconnecting a share. Vanishing files |
| Mark scan | `tests/unit/test_marks.py` | The hits are exactly the matching entries; a chunk seam, the last row and a multiline entry's fourth line are each a way to be wrong by one. Plus the cap, cancellation, skew and a UTF-16 source reported rather than scanned |
| Rule store | `tests/unit/test_rulestore.py` | A rule round-trips in every field, and a hand-corrupted store is reported rather than fatal. Found that `enabled=False` did not survive a restart |
| Shared rule set | `tests/unit/test_rulestoml.py` | A rule set round-trips in every field; a rule at its defaults writes almost nothing while `enabled=False` is always written; a backslash pattern is **not** double-escaped, because the whole point of the format is that a person reads it in a diff; and the file is not trusted — bad TOML, a missing file, non-UTF-8, a later `format_version`, a duplicate name, an integer where a bool belongs, and a file claiming `builtin` are each a note rather than an exception. One test asserts the registry JSON and the shared file produce *identical* rules, which is what stops three stores drifting (§10.1) |
| Settings dialog | `tests/ui/test_settingsdialog.py` | The list, the form's live validation, and what Apply reaches -- view, strips, menu ticks and the store. No modal dialog is ever opened |
| Follow (M6) | **Nothing sleeps.** `tests/unit/test_follow.py` owns a `Poller` with an hour-long interval and steps it with `poll_once`, then calls `apply` by hand, so every assertion is about what the engine did rather than about whether an interval had elapsed. `MainWindow` takes the poller as a constructor argument so the GUI tests do the same. The standard of correctness throughout is **a cold session over the same bytes**: a file that was tailed and a file opened afterwards must give identical rows, line numbers and histograms, because anything less means the log you read depends on when you opened it. `tools/rotate_sim.py` was not needed — `tools/make_test_logs.py --tail` is the hands-on writer, and the automated matrix drives the file operations directly |
| Rotation matrix | Rename-create, delete-recreate, copy-truncate, each asserted to leave a session reachable by opening the files that now exist; plus the two NFR-20 directions — that a rotating writer *can* rename, delete and truncate-reopen a file we are following, and that `MoveFileEx`-replace over an open path is refused by Windows for a plain `open(path, "rb")` exactly as it is for us. Still to come: a writer holding an exclusive lock, antivirus-induced sharing violations |
| Performance | §14, in CI, with regression gates. **A harness states its own sensitivity, added at M9.** `tools/bench.py --gate` runs per push; `tools/bench_ui.py` needs a real window (the offscreen platform has no font database, so its text timings are a fallback renderer's and optimistic by ~2x) and is therefore run by hand, which makes its blind spots load-bearing. Both of §14.1i's defects were invisible to a green suite *and* a green benchmark, and the second one -- `Session.rows` masking whole arrays, so the cost of a frame scaled with the entries in a source -- was 2.5 ms of a 48-row repaint at the bench's then-default 20,000 entries and 389 ms at 2.5 M. The default is now 500,000, where the same defect is 1.0-1.6 ms a row against a ~180 us baseline, and **every run ends by naming what it could not have seen**: a number with no statement of its sensitivity reads as a clean bill of health, which is how eight milestones passed over it. The corresponding rule for a *test* is §14.1i's: assert the shape of the access, not its duration (`tests/unit/test_rowcost.py`) -- a timing test sensitive enough to catch this would have to be slow, and a fast one flaky |
| Harness reproducibility | Every figure in §14 must be regenerable by a committed command. Added at M9, because one was not: the large-set measurements (§14.1i) came from an uncommitted throwaway script, which made the measurement that found the worst defect the one measurement nobody could re-run. `tools/gen_corpus.py --perf-files` and `--perf-no-single` close it, and the exact invocation is in that tool's docstring and beside the figures in `docs/PERFORMANCE.md` |
| GUI | Plain `pytest` with a module-scoped `QApplication` fixture, on the offscreen platform, covering the view's row arithmetic, damage regions, selection, keyboard navigation, copy, and drag-and-drop. `pytest-qt` is not used — nothing here needs to wait on a signal or pump an event loop, so it would be a dependency for the sake of it. The strips (M5) are checked on their **exact pixels** instead of by screenshot comparison, which is possible because `session.overview` renders them into an RGBA buffer with NumPy and the widget only blits it: a wrong colour or a missing error mark fails with a pixel coordinate rather than a similarity score, and it runs in the engine job with no Qt at all. Five cautions, all learned the hard way. (1) The offscreen platform has **no fonts**, so it cannot measure text (§14.1b) — and it therefore cannot see a *wrong* font either, which is how the §9.1 painter defect survived a green suite; defects of that kind are asserted by spying on the painter, which works on any backend. (2) A `QDropEvent` holds a **non-owning** pointer to its `QMimeData` — letting that fall out of scope in a test is an access violation that takes the interpreter down rather than an exception. (3) `QSettings` must be redirected to a temporary file per test, or the suite reads and writes the real user's preferences (§12.3). (4) A `QThread` parented to a window and destroyed while still running **aborts** the process at interpreter shutdown rather than raising, so the window joins its indexing thread in `closeEvent` and the test fixture joins it too — and at M9 this turned out to be one of three faces of the same rule, now stated in §13: an object a live thread uses must be held until that thread has finished. (5) A modal dialog runs its own event loop and returns only when a human clicks, so a test that reaches one leaves the suite *hanging* rather than failing -- which is why `tests/ui/conftest.py` answers `QFileDialog` and `QColorDialog` for every GUI test, cancelling unless the test says what was picked. M8 found the invariant broken by a save path that falls through to Save As. (6) **The Windows clipboard cannot be made deterministic from inside a test, and at M9 the tests stopped trying.** `tests/ui/conftest.py` installs a `FakeClipboard` on `QGuiApplication` — which `QApplication` inherits from, so production writes and test reads see one object — autouse and one per test. Three mechanisms defeated every attempt to use the real one: a write takes ownership and a second write re-takes it, *posting* this process a `WM_DESTROYCLIPBOARD` that Qt answers by releasing what it holds; **destroying a window that owns the clipboard empties it the same way**, and `deleteLater` only posts that destruction, so a window one test dropped is destroyed inside a later one; and Qt publishes the clipboard by *delayed rendering*, so a read can arrive while ownership is still settling. Four fixes were tried. Pumping before the write is correct and insufficient. Pumping harder cannot work at all, because once the destroy message has fired the data is **gone**. Retrying the copy behind a real 30 ms event loop was *worse*: turning a real loop delivers the posted window destructions of the second mechanism, so it emptied the clipboard it was filling — it passed alone and failed four tests in the full suite, and took the suite from 93 s to 208 s. Nothing is lost by the fake: every copy in the application goes through one line, `QGuiApplication.clipboard().setText` in `mergedview.copy_as`, so the selection, the formatter, the preset and the columns are all still under test, and only Qt's own plumbing — the flaky part — is not. The generalisation is worth more than the fix: **a system-wide, ownership-based, asynchronously-rendered resource is not testable in place; replace it.** A related trap: one of these assertions was a *negative* one, which an empty clipboard satisfies silently — a negative assertion about a clipboard needs a non-empty check first. (7) **A method cannot be stubbed on a Shiboken type.** On instance lookup Shiboken resolves the C++ method before the type's own Python dict, so `setattr(QMenu, "exec", spy)` is *accepted* -- `QMenu.exec is spy` is then True -- and `menu.exec(...)` still calls the real modal one. Stubbing a *Python* subclass works, which is why `TimeOffsetDialog.exec` can be answered and `QMenu.exec` cannot, and the two look identical at the call site. Found by the M8a skew tests, where three of them asserted on a menu that was therefore never recorded and reported "right-clicking a source showed no menu" -- a message that is true of the test and false of the application. The fix is to assert where the menu is *built*: `MainWindow.source_menu_for` returns it without showing it, and `_source_menu` stays a two-line slot. A guard of the shape "nothing was shown" is worthless here, because a menu that is never built is also never shown -- the one such test in that file passed throughout |

CI runs every non-GUI test on both Windows and Linux from the first commit (NFR-18).

## 16. Packaging

| Artefact | Tooling |
|---|---|
| Standalone Windows exe (NFR-19) | `packaging/build_exe.py` drives PyInstaller. Qt pruned to QtCore/QtGui/QtWidgets (~40 PySide6 modules excluded by name; QtNetwork, QtSvg, QtOpenGL, QtDBus and QtXml deliberately kept, because Qt plugins link against them), UPX off (antivirus false positives), frozen through `packaging/entry.py` so `multiprocessing.freeze_support()` runs before a worker can re-execute the exe as a second window. PyInstaller is given a staging directory under `--work` and never `--dist`: it wipes its own output directory with an unretried `shutil.rmtree`, which a synced tree denies often enough to lose whole builds, so the script moves the result into `dist` itself with retries and a read-only-bit fix, and on failure lands it as `LogWeave.new` beside the old build rather than discarding it. **One-folder, not one-file, is the default** — a one-file build unpacks ~100 MB of Qt into temp on every launch, costing seconds before the first frame against NFR-12's 2 s, so `--onefile` is reserved for handing someone a single file; ~158 MB either way at 0.0.1, measured. Authenticode signing is **built but unused, and the certificate is deferred to 1.1**: v1.0 ships unsigned and says so. Nuitka was named here as the fallback if a measured cold start missed NFR-12; it did miss, and the fallback was **declined on the measurement** rather than taken — see §16.2 |
| Python package | `pip install logweave`, standard `pyproject.toml`, console entry point. `logweave/ui/*.ico` is package data, not a build asset: `ui.app` loads the icon at runtime for the title bar and alt-tab, and sets an Application User Model ID so the taskbar button is grouped under LogWeave rather than under the host `python.exe`. The frozen build gets the same file through `--add-data`, since the exe's own icon resource is a separate thing that Qt does not read |
| Linux / macOS | Unsupported but installable from PyPI; CI proves the engine builds and passes headlessly |

Dependencies, kept deliberately few: `PySide6` and `numpy`. `paramiko` and
`keyring` (credential vault, NFR-26) come with FR-7 if it ships in v1. No
dependency may be added without an ADR.

**Trimmed at M9**, when the licence manifest asked what the build actually
ships. `tomlkit`, `watchdog` and `keyring` were declared in the `gui` extra and
imported by nothing: §12.1 had already been amended at M8 to use `tomllib` plus
this project's own emitter, §7 puts `watchdog` on the Linux/macOS watch path
where Windows uses the poller, and `keyring` belongs with the SSH feature it
serves. Each was a declaration of intent sitting in the place that means
"download this" — costing bytes in a 139 MB bundle, a download per install, and
three more sets of licence terms to carry and keep accurate for nothing. They
return with the code that uses them. `tests/unit/test_licensing.py` now asserts
that every dependency declared for a shipped build is imported by something.

### 16.1 Licensing (D15, NFR-25)

- `LICENSE` — MIT, covering our code.
- `NOTICE` — credits **logmerger** (Paul McGuire, MIT) for the timestamp-format
  catalogue adopted in §4.1, reproducing its MIT text. Attribution is a condition
  of that licence, and §4.1 adopts the catalogue wholesale, so this is required,
  not courtesy.
- **PySide6 / Qt is LGPLv3.** To keep the distributed bundle compliant: Qt is used
  unmodified, linked dynamically, its licence text is included in the installer and
  in About, and the Qt shared libraries in the bundle remain **replaceable** by the
  user. The default one-folder build satisfies the last point directly — the Qt DLLs
  sit in `_internal/` where the user can swap them — and a one-file build satisfies it
  because it unpacks those same DLLs at runtime. If a future packaging change were to
  statically fuse Qt, that would break LGPL compliance and needs an ADR.
- A third-party licence manifest is generated at build time from the resolved
  dependency set and shipped alongside the binary.

### 16.2 As built (M9)

| | |
|---|---|
| Third-party licence manifest | **Built.** `logweave/licensing.py` resolves the dependency graph from our own roots and generates `THIRD-PARTY-LICENSES.txt`; `python -m logweave.licensing` regenerates it, and `build_exe.py` runs it before PyInstaller so `--add-data` has it to collect. 2,386 lines over 7 packages |
| Qt's LGPL text in the bundle | **Built**, and it had to be **vendored**: PySide6's wheels do not carry it. Their `dist-info/licenses/` holds only `LicenseRef-Qt-Commercial.txt` — the commercial *alternative* — while the metadata declares `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`. So `logweave/licenses/` carries the canonical FSF texts, **both of them**: LGPLv3 is written as additional permissions on top of GPLv3 and incorporates it by reference, so the LGPL alone is half a licence |
| An About dialog | **Built.** `logweave/ui/aboutdialog.py`, under a new Help menu, with four tabs: version, credits, the generated manifest, and the Qt statement followed by both licence texts in full. A checkout has no generated manifest, so it builds one live and **labels it as not a release's** — a manifest from a developer's venv is not a statement about what anybody was shipped. *Amended after 1.0, to **one Help entry and three tabs**, because both of the removed things were duplicates. `QApplication.aboutQt` was a second Help entry answering the first one's question: 16.1 asks for Qt's terms in About, not for Qt's own box, and two entries both answering "what is this built on" sent a reader to the one that did not also answer "what did I agree to". What that box stated — the Qt version loaded, that Qt is a third party's work under its own copyright, that it is available commercially as well as openly, and where The Qt Company's account of that is — now leads the licence tab, and `tests/ui/test_about.py` pins all four so the merge cannot quietly lose one. The Qt tab then went the same way: the manifest **already ends with the LGPL and the GPL in full**, so appending them again printed ~1,700 lines of licence twice with nothing to say which copy governed. One **Licences** tab now carries Qt, the manifest, and the texts once. The dialog checks for each required text **by its own content** before appending it — not by its headline, since a dependency ships its own copy of the GPL through the GCC runtime exception — and says a file is missing rather than dropping it the way `manifest` does.* |
| Licences beside the binary | Both places, and every file in both. Plain files at the top of the build — the three licence texts plus `LICENSE` and `NOTICE` — are what someone who unzips it reads, and LGPL compliance is about that person. The same five are collected into `_internal/logweave/licenses/`, which is what About reads: a frozen build cannot reach the `NOTICE` at the top of its own directory, since that copy is on no import path, so without collecting it the Credits tab showed a paraphrase of the attribution instead of the attribution |
| Authenticode signing | **Still not done, and now pending rather than absent.** `--sign` drives `signtool` with `--sign-sha1` (a certificate in the store, where the key is never written to a file) or `--sign-pfx`. Timestamping is not a flag: an Authenticode signature without a trusted RFC 3161 timestamp stops validating the day the certificate expires and takes every distributed copy with it. A signature that does not verify fails the build, because a broken signature reads as deliberate. **LogWeave has no code-signing certificate, so released builds are unsigned and SmartScreen will warn**; the build says so on every unsigned run |
| NFR-12 start | **Measured, decomposed, and the budget split rather than defended.** Warm it passes by 2.4× and is stable to a few milliseconds — **820 ms best of nine, 824 ms median**. Cold it misses: 2606, 2924 and 3553 ms on three builds against 2000 ms, and each is a floor. The decomposition is what settled it: Qt and numpy alone are 458 ms warm and neither can leave the path, so they extrapolate to roughly the whole budget before a line of LogWeave runs, and only ~20 ms of LogWeave's own 308 ms is deferrable. **Nuitka declined on the evidence** — it compiles the one term that is not the problem. See below |

#### NFR-12, measured

`tools/bench_start.py` times it from outside the program — wall clock from
`CreateProcess` to a visible top-level window of that process **that answers
`WM_NULL`**. The responsiveness half matters: a Qt window becomes visible
slightly before it is usable, and a build that showed a frame and then blocked
for a second would pass a visibility-only test while failing what NFR-12
protects. Instrumenting `main` instead would start the clock after the
interpreter, the Qt import and any one-file unpacking — for a frozen build,
most of the cost.

Both figures below are "first launch after a fresh build", so the before and
after are the same protocol.

| one-folder, 0.0.1 | before pruning | **as shipped** |
|---|---|---|
| Bundle on disk | 159 MB | **139 MB** |
| First launch after a fresh build | 2995 ms | **2606 ms** |
| Warm, best of 5 | 836 ms | **824 ms** |
| Warm, median | 843 ms | **824 ms** |
| NFR-12 budget | 2000 ms | 2000 ms |

Re-measured later over nine warm launches rather than five: **820 ms best,
824 ms median**, and 3553 ms on that build's first launch. Warm is reproducible
to a few milliseconds; cold is not, and that asymmetry is the finding.

So **NFR-12 holds warm by 2.4x and misses cold by 1.3-1.8x**. Cold is dominated
by reading the bundle off disk, which is what looking for the weight was for:
20 MB of Qt that nothing in LogWeave loads -- QML, Quick, Pdf and OpenGL
libraries, whose *bindings* `--exclude-module` drops while PyInstaller's PySide6
hook collects the libraries anyway. Pruning them (`PRUNE_DLLS`, each name
verified by removing it from a finished build and launching) bought **389 ms**.

That is a 13% cut against what was a 50% overshoot, and it leaves 30%. A truly
cold start -- after a reboot, with an empty file cache -- is colder than a
script can arrange without elevation, so every cold figure here is a floor
rather than a worst case, and the three builds measured so far have ranged
2606, 2924 and 3553 ms. Warm, by contrast, is stable to within a few
milliseconds: 820 ms best of nine and 824 ms median.

#### Why the budget is unreachable, and what replaced it

§16 named Nuitka as the fallback if a measured cold start missed. It was then
measured properly, and **the fallback was declined on the evidence**: it attacks
a term that is not the problem. Nuitka compiles Python to C, so what it can win
is time spent *executing module bodies*; it changes nothing about loading
`Qt6Core.dll`, `QtWidgets.pyd`, `shiboken6` or numpy's extension modules, which
are native either way and are the bulk.

Decomposed warm, each measured in its own fresh process:

| On the path to a shown window | Warm | Compilable or deferrable? |
|---|---|---|
| `import PySide6.QtWidgets` | 246 ms | **No** -- native DLLs plus shiboken |
| `import numpy` | 213 ms | **No** -- see below |
| *Qt + numpy together* | *458 ms* | *additive; they do not overlap* |
| LogWeave's own modules, on top of those | 308 ms | ~20 ms of it |
| `QApplication()` + `MainWindow()` + `show()` | 95 ms | No |
| **Total** | **868 ms** | |

Two of those rows decide it.

**numpy cannot be moved off the startup path**, because `MainWindow.__init__`
does `self.session = session or Session()` and a `Session` is numpy arrays. The
import chain that pulls it is real and worth fixing for its own sake --
`ui/settings.py` asks for one formatting helper, `from ..session import
timefmt`, and `session/__init__.py` eagerly imports `bookmarks`, which imports
numpy -- but fixing it **buys no startup time at all**: `timefmt` imports
`index.civil`, and `civil` imports numpy too, so a lazy `session/__init__`
(PEP 562) changes which line pulls numpy and not whether it is pulled. Nor can
the window be shown first and the engine loaded after, because the window *is*
the merged view.

**Almost none of LogWeave's own 308 ms is deferrable.** Blocking the modules
that are only needed once a reader acts -- `settingsdialog`, `aboutdialog`,
`skewdialog`, `session.find`, `session.filters`, `profile` -- accounts for
**19.6 ms of the 308**. The rest is `mergedview`, `mainwindow` and the engine
they need in order to paint. And construction is not the cost either:
`MainWindow()` is **63 ms**, so this is import time almost end to end.

So the floor for showing this application's window is 458 ms warm of Qt and
numpy before a line of LogWeave runs. On the one cold-versus-warm measurement
of the same import tree (3685 ms against 781 ms, 4.7x), those 458 ms
extrapolate to roughly 2100 ms cold -- **over the whole budget on their own**.
The extrapolation is not a measurement, but no distribution of it rescues the
figure: Nuitka's best case is a fraction of 308 ms against a gap of 600-1500 ms.

**NFR-12 was therefore split rather than defended or quietly missed** (PRD
§8.1): a warm budget, which is what a reader experiences all day and which the
build can gate on, plus cold start recorded as a measured observation with this
decomposition as its explanation. The honest statement is that 2.0 s to an
empty window was set before anything was built and is not reachable for a
PySide6 and numpy application on a cold file cache -- and that nothing in the
application's control moves it, which is precisely why it is the wrong thing to
gate a build on. What remains available is bytes, not compilation: the prune
list is close to exhausted, and the one big file left is kept deliberately.

**`opengl32sw.dll` is deliberately kept**, though at 20.6 MB it is the largest
file in the bundle and dropping it would save more than the entire prune list.
It is Mesa's software OpenGL, Qt's fallback where there is no usable GL driver:
a VM, an RDP session, a server with basic display drivers. Those are where a
log viewer gets used, and without it they get a blank window.

## 17. Milestones

| M | Deliverable | Proves |
|---|---|---|
| **M0** ✅ | Corpus generator, bench harness, CI on Windows + Linux | The ground truth and the performance gate exist before the code they judge. **Done.** Retired risk R1 ahead of schedule and rewrote §4.4, §8.1–8.2, §10.3 and §4.3 on the evidence (§14.1) |
| **M1** ✅ | Format detection + vectorised extraction + `FileIndex`, headless; plus the whole source layer (§3, §7.1.1) | **Retires risk R4.** All 15 catalogue formats detect and index with `wall_us`, `line_no` and `byte_off` matching corpus ground truth exactly, at 21.0 bytes/entry. 128 MB/s single-core (§14.1). **Done.** |
| **M2a** ✅ | `MergeIndex` with checkpoints and a block cache, headless | **NFR-6 measured at 26.6 µs**, merged order matches corpus ground truth row for row, 409× memory saving confirmed (§14.1). **Done.** |
| **M2b** ✅ | Sidecar cache, parallel indexer, indexing off the UI thread | **NFR-4 met with two orders of magnitude to spare**: a warm reopen is 6.6 ms per file and does not scale with size, so a 10 GB set in 10 files reopens in 0.07 s against a 2.0 s budget (§5.4). Parallel indexing measured at 2.21x on four files, bounded by memory bandwidth rather than scheduling (§5.3). Found three cache bugs that each produced a *correct* index while silently halving or removing the speedup, and one where the test suite was being served by its own previous runs. Within-file chunk parallelism remains unbuilt and is not needed for NFR-5. **Done.** |
| **M3** ✅ | Qt shell: `MergedLogView`, scrolling, timestamp and message columns, drag-and-drop, source lanes, source dock, copy with attribution | **NFR-5 measured (§14.1b): a scroll step is 0.98 ms, 16× under the frame budget.** First genuinely usable build. Found and fixed an unreachable-last-rows scrollbar bug and an unbounded paint cost on long lines; left one measured breach, a full repaint of long lines at 18.5 ms, with the fix scoped in §14.2 item 4. **Done.** |
| **M4** ✅ | Highlighting, severity classes, source lanes, aliases, text size, copy in two modes | **FR-28 to FR-31, FR-38 (size and zoom) and FR-46a met.** Highlighting is not measurable on ordinary lines (within the run-to-run spread) and costs **+3.09 ms** on a synthetic corpus averaging six spans a row, against a worst scroll step of 1.48 ms — 11× under budget (§14.1c). The span-heavy full repaint is over budget at 23.1 ms, but 20.1 ms of that is M3's glyph-cost breach with every rule off, so §14.2 item 4 remains the fix and nothing new is owed. Established that one-pass alternation scanning cannot style nested spans, and documented it as a limitation rather than hiding it (§10.1); found that overlap resolution was ignoring `priority` entirely, that the shipped severity rules were contributing nothing to the index-time classifier, and that overdrawing spans cost 4× what segmenting them does. The `highlight` package is Qt-free and enforced as an engine layer. Two further defects surfaced in use rather than in the suite and are recorded in §9.1: the painter was never handed the view's font, so the merged view drew in the application's proportional UI face and a zoom changed no glyph; and the line-number column had been built on the right instead of the left. **Done.** |
| **M5** ✅ | Both strips (D4), the density histogram and its sidecar entry | **FR-32 to FR-34 met, and risk R3 is contained with margin**: a scroll repaints both strips in 0.63 ms and a resize re-aggregates them in 3.85 ms, against a 16 ms frame (§14.1d). Rewrote §8.1 twice — the millionth bucket cost 96 MB a source against a "few MB" claim in the same paragraph, and the pass cannot be folded into the chunk loop because the bucket width is not known until the file has been read — and §8.3, whose checkpoint lookup was too coarse and made the minimap invent an idle gap. Found that the frame cost was never in the aggregation but in the per-pixel work after it (5.65 ms a strip, now 0.84), and two Qt defects of the kind SPEC 9.1 already argues about: `Signal(int)` is a 32-bit int, so every timeline seek truncated a `wall_us` and landed on row 0; and a menu built before the window is shown reads `isVisible()` False for a strip that is on. **Done.** |
| **M6** ✅ | Follow engine, rotation matrix green | **FR-21 to FR-26 met, NFR-8 met with an order of magnitude to spare, NFR-20 measured rather than assumed, and risk R5 is retired.** A tick is ~19 ms against a 200 ms budget, and every structure it touches became incremental: the histogram 1090× cheaper than a rebuild, the checkpoints 381× (§14.1e). Rewrote §7.4, whose four watching mechanisms were premised on polling being too expensive to meet NFR-8 — a probe is 12 µs, so one portable poller at 150 ms costs 0.09% of a core and `ReadDirectoryChangesW` is no longer planned. Rewrote §6.4, which described a fast and a slow path as separate algorithms; one rule produces both, and the pending tail buffer it specified would have traded a measured millisecond for a visible two-second delay on every line. Found four defects that each produced a plausible-looking result: §7.2's table was being tested in its written order, so a writer that appended and *then* rotated was read as an ordinary append and the rotation never noticed; §7.3's partial-line rule was honoured by the line splitter but not by the recorded extent, so a half-written line came back as two rows once finished; an append produced a new `FileIndex` while the merge kept the old object, which looks exactly like following that works except no row ever appears; and the earliest appended entry was being read from the merge's sorted view rather than raw entry order, which resumes far too late on an out-of-order file. Measured that a live mapping makes the writer's own truncating reopen fail (§7.5) and gave up the mapping for followed sources at 4% of a frame. FR-23's "without losing already-read history" is met for rotation and deletion and is stated plainly as unachievable for truncation in place. **Done.** |
| **M6a** ✅ | Settings dialog, the highlight-rule editor, and rule marks on both strips | **FR-31 complete bar TOML import/export, FR-31a new, FR-52 in part.** Brought forward from M8 because the strips could not say *where* a user's colour should appear. Corrected §8.4, whose severity bands were drawn in ascending class order -- which put the dimmed `NONE` band along the left edge and pushed ERROR and CRITICAL out to the right, so the strip read as right-justified with its most important colours at a position that moved per pixel row. Bands now descend from the left, and a marked rule gets a reserved right-hand gutter rather than overdrawing them. Corrected §10.1's implication that rule count is free: `re` has no DFA, so an alternation costs linearly in its branches -- 439 MB/s for one literal against 0.39 MB/s for the shipped thirty (§14.1f), which is 166 seconds on a 64 MB set. So `session.marks` scans per rule rather than per alternation (2.2x) and marking is opt-in per rule. Found four defects that each looked fine: the rule store dropped `enabled=False`, so a rule switched off came back on at the next start; the lane-width menu actions carried no width, so nothing could ever put their ticks back in step; `MarkLayer.counts` used a half-open final edge and dropped a hit landing on the last entry's timestamp, the same off-by-one §8.2 already records; and the rule form revalidated on only two of the fields its advice depends on, so the warnings about severity and about scan cost appeared only after an unrelated keystroke. **Done.** |
| **M7** ✅ | Search, filters, selection, copy, export, and the navigation keys | **FR-41 to FR-48 and FR-46b met; NFR-10 met in place; NFR-9 met to ~45M rows and measured rather than claimed at 100M.** Rewrote §11 on the evidence: three of its claims did not survive a profiler. `re.IGNORECASE` is 15x a case-sensitive literal, so case-insensitive search folds the chunk instead and the Aho-Corasick variant §11.1 specified was never needed; a literal has to be searched *in place* out of the mapping, which is the whole of NFR-10's margin (4.5 s against 7.8 s chunked); and a hit cannot be recorded as a merged row, because a row moves when a source is hidden, a filter changes or a followed file appends in the middle — so hits are `(source, entry)` pairs with rows derived on demand. Corrected §11.2's NFR-9 claim, which accounted for the masks and not for the filtered merge's checkpoints: deriving them from the parent's (`derive_checkpoints`) is selectivity-independent where a rebuild is 12x worse on the commonest real filter (§14.1g). Corrected §11.3's `plain` preset, which M4 had already shipped as the verbatim line for good reason. Found four defects of the kind that look like working code: `ranks_sorted`'s `reduceat` boundary ran its last segment to the end of the mask, so every rank past the first was wrong by whatever the tail contained; `nav.next_row` clamped the starting row to 0 and thereby made a match *on* row 0 unreachable, which is where the first error in a log that failed at startup is; `Hits.locate` was handing rows to hits in hidden and filtered-out sources, so "3 of 18" counted rows the view could not step through; and the find bar reported an invalid regex only once a scan returned, which for an invalid regex is never. Gave Ctrl+F to the find bar and moved following to Ctrl+Shift+F. Fixed two test-harness defects that were hiding behaviour rather than breaking it: a window asked to `deleteLater` was being destroyed in the middle of a *later* test, emptying the Windows clipboard it had taken ownership of, and a second clipboard write in one test needs an event-loop turn before it can be read back. **Corrected after M8a, because that last clause had the turn on the wrong side of the write.** A write re-takes clipboard ownership and posts the previous owner -- this same process -- a `WM_DESTROYCLIPBOARD` that Qt answers by releasing whatever it currently holds, so an event-loop turn *between a write and its read* destroys the very data being asked about: the turn has to come **before** the write, draining the backlog while what it drops is already stale. The M7 helper pumped afterwards and so only appeared to work, which is why `test_copy_plain_...` failed whenever its file ran alone and the Edit-menu copy test failed whenever the whole suite did -- the test that pays is never reliably the test that was wrong. The queue was then drained at **setup** for every GUI test, which made *that* fault impossible to inherit. **Superseded at M9, and the premise was wrong**: draining cannot be sufficient, because the destroy message *releases* the data rather than delaying it, and a third mechanism — destroying a window that owns the clipboard — fires on a loop turn that any drain also provides. Two further fixes failed, the second of them by making the suite worse, before the tests stopped using the system clipboard at all (§15.2, caution 6) **Corrected after the milestone, on a user report: the shipped rules coloured all eight severity classes**, so a healthy log -- almost nothing but INFO -- came out entirely coloured, which is the same as none of it being. §10.1 and §8.4 now stop at WARNING, and the first attempt at that fix is the part worth keeping: dimming the message text left the minimap drawing INFO in saturated blue, because the strips read the palette directly and the floor had been put in `highlight.builtins`, which `session.overview` cannot import without inverting the dependency. The floor lives in `session.palette` for that reason, read by all three surfaces that colour by severity. **Done.** |
| **M8** ✅ | Profiles, bookmarks, the configurable timestamp column, the file association and the recent lists | **FR-49 to FR-54 met, FR-37 new, and FR-35 brought in from unscheduled** — it had to be, because the profile schema (§12.1) and FR-49's payload both name a timestamp format, and there was none to name. Rewrote §12.1: a profile is written by this project's own 120-line emitter rather than by `tomlkit`, because the engine's one hard dependency is numpy and a 400 KB parser was being pulled in to preserve comments in a file the application writes whole — what that costs is a reader's own comments, so `comments_at_risk` counts them before the write and the status bar says how many went. Windows paths are written as TOML *literal* strings, since a basic string doubles every separator and FR-53 asks for a file a person can read and diff. Rewrote §12.3, which promised a `settings.toml` at M8: every user of that file turned out to belong on the other side of its own line — a profile carries its rules, and the recent lists are the clearest "where this person left a window" in the application — so what the file is actually for is sharing a ruleset *without* sharing a profile, and it stays owed as that feature rather than as plumbing. Corrected §12.2: a bookmark cannot be `(alias, timestamp)`, because a log writing four lines in one millisecond is ordinary and restoring by timestamp lands on the first of that run every time; it is `(alias, timestamp, line number)`, which a failing test found before a user could. Found three more defects of the kind that look like working code: deduplicating a resolve with `Path.resolve()` cost 0.55 s on one glob over 2000 files, because it asks the filesystem — 12× that in string work (§14.1i); the `profile` package re-exports `resolve` as a *function*, so `profile.resolve.resolve` does not exist and two callers bound the wrong object before either noticed; and the filter bar had no way to be shown a whole filter, so installing a saved one meant six separate signals and six background scans of every open file, five of them thrown away. The timestamp column measured at 1.2× the fixed one it replaces (§14.1h), and §14.1i corrects that section's cache row, which is no longer reproducible from the tree. **Done.** |
| **M8a** ✅ | The minimap as a map of the text, multi-line entries drawn in full, severity colour on the timeline | **FR-32 redesigned, FR-33 finally met as written, FR-15 extended.** The minimap compressed the whole merge into the strip's height, which on any real log means a pixel row covering more entries than a screenful shows: what survived was the severity mix, so the strip was a heat map with no shape in it to read and nothing to scroll, and D4's “Sublime-style” was the part of FR-32 a histogram could not provide. It is now a text map at a fixed zoom (§8.3), and the row-proportional strip is kept as its `Fit` setting. That forced the other two: a map of the text is worth nothing while the view hides the body of every stack trace, so §9.1's uniform row height is reversed -- without building the per-row prefix sum it was rejected for, because the scroll unit stays the entry and heights accumulate over the sixty on screen. And with the minimap no longer a severity ramp, §8.2's M5 decision to keep severity off the timeline lost its premise, so the timeline's bars are divided by composition and FR-33 ships as it was written. One definition of what an entry's display lines are (`session.rowshape`), read by the view that paints them and the map that measures them, because a map that disagreed with its territory by a line would be worse than no map. **Done.** |
| **M9** ✅ | Packaging, signing, cold-start tuning, docs; the TOML rule set import/export owed since M4 (§10.1, §12.3) | **FR-31 complete, NFR-12 measured and then split, NFR-19 met in every part but the signature.** The bundle now carries what it has to before it can be handed to anyone (§16.2): a generated third-party manifest, Qt's LGPL *and* GPL texts — vendored, because PySide6's wheels ship only the commercial alternative — an About dialog that makes them reachable, and `--sign` driving `signtool` with a **mandatory** RFC 3161 timestamp, since an untimestamped Authenticode signature stops validating the day the certificate expires and takes every distributed copy with it. 20 MB of Qt nothing loads is pruned, each name verified by deleting it and launching. Built §6.3's parallel checkpoint build: a time partition across *threads* — not processes, because the build is pure NumPy and `np.lexsort` releases the GIL where `re` does not — **3.3×**, taking a warm reopen of 12.0 M rows from 1554.9 ms to 473.8 ms and moving NFR-4's crossing point from ~15 M rows to ~50 M. Not §6.3's estimated 7.5×: the ceiling is memory bandwidth, the same one §5.3 met for indexing. Two measurement mistakes inside that work are worth as much as the speedup — candidate cuts were sampled *proportionally* per source, so time-aligned sources' samples collapsed under `np.unique` and capped parallelism at four threads with four idle; and finer windows measured **slower** (5×400k = 74 ms against 160×12.5k = 235 ms), which is why `BUILD_WINDOW_ROWS` is its own constant rather than sharing `WINDOW_ROWS`. Rewrote §12.3 a second time: `settings.toml` is now never built at all, because the name described a preference file and what was wanted was a shareable document — shipped as §10.1's import and export of a rule set, whose five-milestone deferral turned out to rest on a constraint that had stopped being true at M8 (`tomllib` is read-only, but the profile writer had already settled that by emitting TOML by hand). **The milestone's real finding was a crash that predated it**: an access violation in the background-indexing machinery, 1 in 5 runs at the previous commit and amplified to 4 in 5 by the parallel build — which is the only reason eight green milestones' worth of it became findable. Three causes, all the same mistake in §13's terms: the window released an object a live thread was still using. The load-bearing one was `self._worker = None` dropping the last Python reference to a *parentless* `QObject` from the main thread while the worker thread was still inside the `finished` emission that had invoked the slot. 0 in 30 after the fix. Most of the hunt was spent reading the **wrong thread's stack** — `faulthandler` prints every thread and the faulting one is not first — and two of the experiments that cleared the wrong suspects had themselves run nothing, so `docs/BACKLOG.md` item 0 records the method rather than just the fix. Also retired, after four attempts, the clipboard flakiness that had been half-explained since M7 (§15.2). **NFR-12 was the milestone's other lesson, and it is about budgets rather than start-up.** Measured for the first time, it missed cold (2606–3553 ms over three builds, each a floor) and passed warm with reproducible ease (824 ms median of nine). Decomposing it settled what to do: `QtWidgets` is 246 ms warm and `numpy` 213 ms, neither can leave a path whose window constructs a `Session`, and only 19.6 ms of LogWeave's own 308 ms is deferrable — so Qt and numpy alone account for about the entire 2.0 s, and **§16's named Nuitka fallback was declined on the evidence** instead of taken, since it compiles the one term that is not the problem. The budget was **split**: warm is what a build can gate on, cold is reported with its decomposition. What made 2.0 s unreachable was not the implementation but the decision to build on Qt and numpy, which is the right decision — and a budget no choice in the application can move is the wrong thing to gate on. **M9 closes with one obligation deferred rather than met**: Authenticode signing. The mechanism is built and verified; a certificate is a purchase and an identity-validation process, so it moves to 1.1 and v1.0 ships unsigned with the consequence stated rather than discovered — the single place phase 1 knowingly falls short of an **M** requirement (NFR-19). It is the cheapest kind of deferral: signing is a post-processing step over a finished one-folder build, so 1.1 signs the same artefact without a rebuild. **v1.0.** |

Phase 2 (Event Log) begins with a new `LogSource` implementation and a spill file;
by construction it needs no change to layers 2–4. **Designed in §18**, whose
M10a exists to test that claim rather than inherit it.

---

## 18. Phase 2 — Windows Event Log (FR-10, D3)

Written 2026-11-27, before any code, because §18.5 names one unknown that
decides the shape of everything else and the project's habit is to measure
first and write the design on the evidence (M0, M6, M9).

**The premise, restated from §3.1:** the indexer requires exactly two things of
a source -- random-access byte reads and an extent that may grow. A
record-oriented source satisfies that by serialising its records into a local
spill file and exposing *that*. Everything in this section is therefore source
layer and UI; **layers 2-4 are untouched**, and that claim is testable rather
than hopeful, because the spill is an ordinary append-only text file and
`FollowEngine.apply` cannot tell what wrote it.

### 18.1 One source class, not two

§3.2's table implies two implementations, `EvtxSource` and `EventChannelSource`,
and `SourceKind` already carries `EVTX` and `EVENT_CHANNEL` for them.
**Superseded: one `EventLogSource` with a locator that is either a channel path
or a file path.**

The Windows Event Log API reads a saved `.evtx` file and a live channel through
the *same* query call, distinguished by one flag -- `EvtQueryFilePath` against
`EvtQueryChannelPath`. Two classes would share the rendering, the spill writer,
the severity mapping, the provider-metadata cache and the failure taxonomy, and
differ in three things: that flag, whether `watch()` returns a watcher, and how
the spill is cache-keyed (§18.3). Three differences do not earn two classes.

`SourceKind` keeps both members, because they are not redundant: they are what
the UI labels a source with, what the profile writes (§12.1) and what the cache
key folds in. The kind describes the *locator*, and one class serves both.

### 18.2 The spill file

**Rendering happens at ingest, and that is forced rather than chosen.** The
index stores byte offsets into what the source serves (§3.1 `data_start`), so
the text an offset points at has to exist before anything can be indexed. There
is no design in which an event is rendered lazily on the paint path, because the
paint path is handed a byte range and nothing else. This is the constraint that
makes §18.5's measurement load-bearing: ingest throughput *is* the feature's
performance story.

**Location.** `source.gzipped.cache_dir()` -- `%LOCALAPPDATA%\LogWeave\cache`,
alongside the decompressed-gzip copies, under the same LRU as §5.4. D12's
precedent is exact: materialise once, then hand the result to a plain
`FileSource` and let one indexing path serve both.

**The line shape**, which is a load-bearing schema decision and not a
presentation one:

```
2026-11-27T14:03:22.123456Z  ERROR  Service Control Manager[7036]  The Print Spooler service entered the stopped state.
2026-11-27T14:03:22.981204Z  INFO  Microsoft-Windows-Kernel-General[16]  Registry hive written.
  detail: configuration \??\C:\Users\Dan\ntuser.dat
```

Five properties, each one earning its place. **Rules 2 and 5 were corrected
on 2026-11-29 by stage A, which is what stage A is for** -- see §18.11.

1. **The leading timestamp is the ISO family with a `T` separator, microsecond
   fraction and `Z`.** `index.layouts._iso_family()` already synthesises exactly
   that variant, so detection lands on the fixed-position vectorised path
   (§4.4) with no new format and no new code. Event Log timestamps are
   100-nanosecond FILETIME; §2.2 truncates to microseconds, so the conversion
   is lossy in the same way and to the same degree as every other source.
2. **Continuation lines are indented.** M8a draws multi-line entries in full and
   `session.rowshape` already defines what an entry's display lines are, so a
   multi-line event description needs nothing new -- *provided* no continuation
   line can be mistaken for a new entry. Indentation settles that absolutely,
   because detection anchors at line start. An event description that itself
   contains a line beginning with a date is therefore harmless, which it would
   not be under any scheme that relied on the description not doing so.
   **Corrected: this settles parsing and does nothing for detection.** §4.3
   scores candidate formats over sampled *physical lines* and has no concept of
   a continuation, so a channel whose descriptions run to several lines pushes
   the match rate below `detect.MIN_MATCH_RATE` and detects **no format at
   all** -- measured at 5% on a real Application channel, 400 events over 6908
   lines. Indentation is still right, and still necessary; it is simply not
   sufficient, which is what rule 5 now carries.
3. **The severity word is written into the line.** The level is known exactly
   from the record, so writing a word for the text classifier to re-derive looks
   like throwing certainty away. It is the right trade anyway: it keeps one
   indexing path, it costs nothing, and `index.severity`'s classifier is already
   the thing that colours every other source. The escape hatch, if §18.5's
   measurement shows misclassification that matters, is for the source to supply
   a severity array the indexer adopts instead of deriving -- noted here so the
   decision is reversible, and **not built on speculation**.
4. **LF, UTF-8, no BOM.** We own this file, so the encoding is *declared* rather
   than sniffed: `EncodingInfo` is constructed, §3.3's detection is skipped, and
   `data_start()` is 0. One fewer thing that can be wrong about a file nobody
   else writes.
5. **The timestamp format is declared too, for the same reason.** The spill
   writer knows it emitted `iso_t_dot_z`, so it says so -- `force_format` on
   `open_index` (FR-13), carried on `OpenOptions.ts_format`. Detection on this
   file is not merely unnecessary, it is **actively wrong**: measured on a real
   System channel, `strace_hms` outranks `iso_t_dot_z` by 0.3% of sampled lines
   (0.7833 against 0.78) because it is unanchored and also matches times inside
   description text -- and it is *dateless*, so `infer_date` stamps every entry
   with the file's mtime and the whole channel collapses onto one day. A source
   that knows its own format and lets it be detected is choosing a coin toss
   over a fact.

**Levels map as follows.** Windows has six, `index.severity.Severity` has eight:

| Windows level | Word written | `Severity` |
|---|---|---|
| 1 Critical | `CRITICAL` | 7 |
| 2 Error | `ERROR` | 6 |
| 3 Warning | `WARNING` | 5 |
| 4 Information | `INFO` | 3 |
| 5 Verbose | `DEBUG` | 2 |
| 0 LogAlways | `NOTICE` | 4 |

Five of the six are obvious. `LogAlways` is the judgement call: it means "record
this whatever the configured level", which is a statement about filtering rather
than about severity, and the events that use it are normal-but-mandatory.
`NOTICE` is §10.1's "normal but significant" and sits below the WARNING floor
that M7's correction established, so a channel full of them does not come out
entirely coloured -- which is the defect that correction existed to fix.

### 18.3 Cache keying, and why the live case is durable

Two cases, and they differ more than they look.

**A saved `.evtx` file** is keyed exactly like a decompressed gzip: canonical
path, size, `mtime_ns`, plus a **render-format version**. Reusable across
sessions, invalidated by the file changing, and retired wholesale when the line
shape in §18.2 changes -- the same role `parser_version` plays for a sidecar
(§5.4), and it must be in the key from the first commit, because the alternative
is a stale spill in a shape the current indexer misreads.

**A live channel** has no mtime, and the obvious reading -- that its spill is
therefore session-scoped scratch -- **is wrong, and discarding it would throw
away the best property this feature has.** An Event Log channel is a circular
buffer: at its size cap Windows overwrites the oldest records. That is the same
shape as §7.2's truncation-in-place, which M6 recorded as *honestly
unachievable* for files, because when bytes are overwritten the history is gone.

Here it is achievable. The spill is append-only and **we own it**, so it retains
records the channel itself has discarded. Making the spill durable -- keyed on
channel path plus prefilter (§18.7) plus render-format version, carrying the
resume bookmark (§18.6) -- means a week of following the Security channel
leaves a week of history on disk, where Windows kept perhaps a day. A
session-scoped spill would discard that at every exit.

**Corrected at M10c: the bookmark is a neighbouring file, not a header.** This
section said the spill would carry its resume point "in a header", and that
cannot work. The spill's entire value is being an ordinary log file that the
existing `FileSource` and indexer serve **unchanged** -- so a header is either a
line detection has to be taught to skip or an entry the reader sees. It lives at
`<spill>.bookmark`, which costs one `stat` and changes nothing about the format.
`source/spillcache.py` deletes the two as one unit, because a bookmark whose
spill has been evicted is worse than neither: the next open would resume from it
and present a file that looks continuous with a week missing from the middle.

**M10a's measurement made this load-bearing rather than merely nice.** A
description costs 250-300 us (§18.5), so a large channel's first import runs to
minutes. Because the spill is durable that is paid **once per channel**, and
every later open reads the cache -- the difference between a one-time import
behind a progress bar and a two-minute wait on every open.

**This makes backlog item 13 load-bearing rather than tidy.** A durable,
monotonically growing spill with no user-visible path is precisely the thing a
10 GiB LRU cap exists to bound, and `sidecar.sweep()` is currently called by
nothing but its own tests. **Item 13 is a prerequisite of this section, not a
neighbour of it**, and is re-ordered accordingly in `docs/BACKLOG.md`.

**And item 13 turned out not to be enough, in two ways (M10c).** First,
`sidecar.sweep` globs `*.lwi` in the *sidecar* directory; spills live in the
**cache** directory beside the decompressed archives, and nothing had ever
deleted from it -- measured at 29 files and 21.2 MB on the development machine
before `spillcache.py` existed, every byte permanent. Item 13's measurement was
of sidecars and simply did not see this.

Second, and more interesting: **a plain LRU cap is the wrong policy here.** This
section's own argument is that a channel spill holds records the channel has
overwritten -- so evicting one destroys log history, while evicting a sidecar or
a decompressed archive costs only the time to rebuild it. LRU alone would treat
them identically, by the same clock. Eviction is therefore tiered: abandoned
`.part` renders first, then anything rebuildable, then channel spills as a last
resort and LRU among themselves. The cap that bounds the spill cache is its own
(8 GiB) rather than a share of the sidecars' 10 GiB, so a day of benchmarking
text logs cannot evict a week of Security-channel records.

### 18.4 Reading: `wevtapi.dll` through `ctypes`

The call sequence, all in `wevtapi.dll`, Vista and later:

| Call | Role |
|---|---|
| `EvtQuery` | Opens the locator -- channel or file, one flag apart (§18.1) |
| `EvtNext` | Pulls a batch of event handles; batch size is a tuning knob |
| `EvtCreateRenderContext` + `EvtRender` | System properties (`TimeCreated`, `Level`, `Provider`, `EventID`, `Computer`) without parsing XML |
| `EvtOpenPublisherMetadata` + `EvtFormatMessage` | The human-readable description -- see below |
| `EvtSubscribe`, `EvtCreateBookmark`, `EvtUpdateBookmark` | Follow and resume (§18.5) |
| `EvtOpenChannelEnum`, `EvtNextChannelPath` | The channel picker (§18.7) |
| `EvtClose` | Every handle above, including each event handle in every batch |

**`ctypes`, not `pywin32`.** `pywin32` wraps these same functions and would save
a day of prototype declarations. It is declined on the rule the engine is built
on: numpy is its only hard dependency, and that rule is what makes
`tests/test_architecture.py`'s enforcement possible and the `core` CI job
meaningful. M9 removed three dependencies that had been *declared and never
imported* and had to generate a third-party licence manifest for everything the
bundle ships (§16.1). A ~10 MB addition and another manifest entry, to buy
boilerplate, is the same trade M9 unwound. `ctypes` is in the standard library
and the prototype surface above is small and stable.

**Two alternatives rejected, and one kept as scaffolding.**

* **Parsing `.evtx` ourselves** (the pure-Python `python-evtx` shape) is the
  *only* way to read a saved file on Linux or macOS, which NFR-18 makes worth
  recording. It cannot read a live channel, it is slow, and -- decisively -- it
  **cannot produce descriptions at all**, because the message templates live in
  Windows publisher binaries it has no access to. Noted as a possible non-Windows
  path for saved files; not phase 2.
* **`wevtutil` / `Get-WinEvent` in a subprocess** is a process per batch, no
  subscription, and PowerShell start-up per invocation. Not shippable. **Kept as
  the M10a scaffold**, because it can produce a real spill file today and prove
  the §18.2 line shape against the existing indexer before any `ctypes` exists.

**Corrected after M10a: the render context is not the faster route, and it does
not matter.** This section implied that a system render context beats rendering
XML and reading the fields back out. Measured like for like -- both including
field extraction -- XML was *cheaper* on one channel (45.2 us against 56.6) and
a tie on the other (48.6 against 49.8). The claim was wrong. It is also
**irrelevant**, which is the more useful half: §18.5 measures a description at
246-308 us, so the whole spread between these two routes is 4% of the budget,
and choosing between them would be optimising the wrong term. The render
context stays primary on robustness grounds rather than speed -- the positional
`EVT_SYSTEM_PROPERTY_ID` indices are a documented contract where XML attribute
order and namespace spelling are not -- and `XmlRender` stays, because §18.5's
degradation path needs the structured fields anyway.

**Import must be lazy and platform-guarded.** NFR-18 forbids structurally
blocking Linux and macOS, and §14's NFR-12 decomposition showed only 19.6 ms of
LogWeave's own start-up is deferrable -- so `wevtapi` is loaded on first use by
an event source, not at module import. **As built**, `wevtapi.py` follows
`winfile.py`'s convention -- a module-level `IS_WINDOWS` guard around the
`WinDLL` load and the prototypes -- which satisfies this, because nothing
imports that module unless an event source is opened, and it avoids inventing a
second convention for the same problem. A session with no event sources must not
pay for this, and the engine must still *import* on Linux.

### 18.5 What a description costs -- measured, M10a

**Measured 2026-11-29 by `tools/bench_evt.py`. This section previously said
nobody had a number and refused to specify a strategy until someone did; the
number is now here and it changed the design.**

What is stored in an event record is an event id and the variable insertion
strings. The sentence a user recognises -- *"The Service Control Manager
started the Print Spooler service"* -- is a template in a message resource
belonging to the publisher, which `EvtFormatMessage` loads and fills. Event
Viewer does this at display time; §18.2 forces us to do it at **ingest**,
because the index stores byte offsets into the spill and the text has to exist
before it can be indexed.

Two channels, medians of alternating rounds, 3000 events each:

| | System | Application |
|---|---|---|
| A `EvtRender` system context + field extraction | 56.6 us | 49.8 us |
| B A + `EvtFormatMessage` | 303.1 us | 358.0 us |
| **the description alone** | **246.5 us** | **308.1 us** |
| field extraction alone (Python, not the API) | 7.1 us | 14.6 us |
| distinct providers | 24 | 34 |
| **missing templates** | **0%** | **3.0%** |

**A description costs 5 to 7 times everything else put together.** Everything
else in this feature is noise beside it: 500 000 events is ~25 s without
descriptions and **~150-180 s with them**.

#### Threading does not rescue it, and that is the milestone's real finding

`EvtFormatMessage` is a DLL call, so `ctypes` releases the GIL for its
duration. M9 made exactly this bet on `np.lexsort` and got **3.3x**, so the
same bet here looked close to free. It does not pay:

| threads | System | Application |
|---|---|---|
| 1 | 1.03x | -- |
| 2 | **1.33x** | **0.91x** |
| 4 | 1.19x | -- |
| 8 | 1.07x | -- |

Peak 1.33x on one channel, *below* 1.0x on the other, and falling away past
two threads on both. `EvtFormatMessage` is contended inside the Event Log
service or the resource loader, and releasing the GIL buys nothing when the
lock is on the other side of the call. **The GIL was never the constraint, so
M9's precedent did not transfer** -- and the generalisation is worth keeping:
*releasing the GIL is necessary for a thread to help, not sufficient.*

**The first version of that measurement was wrong and said 0.52x.** It
submitted one pool task per event, and at ~250 us of work per task the
dispatch cost was the same order as the thing being measured -- which showed
up as *0.72x on a single worker thread*, slower than no pool at all. A
single-thread control is what caught it; without one, "threading makes it
worse" would have gone into this document as a fact. Per-batch dispatch
measures 1.03x at one thread, and the numbers above are from that harness.

#### What follows for the design

1. **§18.7's prefilter is promoted from mitigation to mechanism.** Rendering
   500 000 descriptions interactively is not possible, so the open path must
   be *bounded by default* -- a time window and a minimum level, evaluated by
   Windows before the records reach us. At 250-300 us an event, 10 000 events
   is ~3 s and 50 000 is ~15 s: a progress bar, not a hang. This is no longer
   an option in a dialog; it is how the feature is affordable at all.
2. **§18.3's durable spill carries more weight than it did.** The cost is paid
   **once per channel**, not once per open: the spill persists, carries its
   bookmark, and is re-read from cache on every later open. A one-time
   two-minute import with progress is defensible where a two-minute wait on
   every open would not be, so the durable spill has gone from a nice property
   to the thing that makes a large channel usable twice.
3. **Descriptions stay on, with a per-source switch off.** They are what makes
   an event readable, and strategy A exists for the reader who wants 500 000
   rows in 25 s and can live with structured fields. Ingest is already off the
   UI thread (§18.6), so the cost is latency to first rows, never a stalled
   frame.
4. **A missing template is 3% of a real channel, so the degradation path is
   ordinary rather than exceptional** and gets built at M10b, not deferred.
   `MISSING_MESSAGE_ERRORS` and `PARTIAL_MESSAGE_ERRORS` are kept apart
   deliberately: an unresolved *insert* means the template rendered and one
   substitution failed, which still says what happened and is kept, where a
   missing *template* means the structured fields are all there is. Event
   Viewer shows its own error text in both cases, which is the wrong call for
   a log reader.

### 18.6 Follow: a pull subscription, and what it gives that files cannot

`EvtSubscribe` offers a callback or a signalled event object, and **the choice
is forced: a signal handle, never a callback.** A callback is invoked on an OS
thread-pool thread, which is exactly what §7.4 and `session/follow.py` forbid --
a thread we do not own, re-entering source state the paint path reads. With a
signal handle we own the thread: wait, `EvtNext` to drain, render, append, reset,
loop.

**The watcher writes, and that is a deliberate relaxation of §7.4's rule.**
`source.poller` does the least it possibly can -- record which source moved, set
a flag -- because classification needs the owning thread's handle. An event
subscription cannot work that way: the records are obtainable *only* through the
subscription handle, and if the thread that holds it does not drain and
serialise them, nothing can. So the subscription thread does the whole ingest,
including the expensive rendering of §18.5.

The safety argument is §7.3's, and it is why this is sound without a lock:

* the subscription thread is the **only** writer, and it only ever **appends**;
* it publishes the new extent **last**, after the bytes are durable;
* the owner thread only ever reads **below** the published extent;
* so a reader can never see a byte range that is not fully written, and the
  partial-line rule (`index.appending.safe_end`) is unchanged.

The ingest cost therefore lands **off** the UI thread, which gives NFR-8 a
better guarantee than files have: a rendering backlog appears as latency before
new rows show up, not as a stalled frame. And because the spill is a file that
got longer, `FollowEngine.apply`, `Histogram.extend` and
`MergeIndex.extend_checkpoints` are used **exactly as built**.

**Bookmarks are strictly better than file identity.** `EvtCreateBookmark` and
`EvtUpdateBookmark` yield a token that serialises to XML, so the durable spill
(§18.3) carries its own resume point: reopening tomorrow continues precisely
where it stopped, with no duplicate and no gap. `EvtSubscribeStartAfterBookmark`
without `EvtSubscribeStrict` degrades to the nearest event after the bookmark;
**with** `Strict` it *fails* when the bookmarked record has been overwritten.
Use `Strict`, and treat its failure as information: it means the channel wrapped
past our resume point, which is a gap the user must be told about rather than
have silently closed. §7.2's `ChangeKind` has no member for it -- a new one,
`GAPPED`, is owed, and it is the only addition this section makes below the
source layer.

### 18.7 Volume, prefilter, and the channel picker

Most channels are capped at tens of megabytes, so a full drain is bounded and
small. The stress case is a domain controller's Security channel at a 1 GB cap,
or a Forwarded Events channel.

**This is the mechanism, not a mitigation -- see §18.5.** At 250-300 us a
description, a full drain of a large channel runs to minutes, so the open path
is bounded by default and that bound is what makes the feature affordable.

**The prefilter is an XPath expression passed to `EvtQuery`, so Windows filters
before the data reaches us** -- a time window and a minimum level, e.g.
`*[System[TimeCreated[timediff(@SystemTime) <= 86400000]]]` for the last 24
hours. It belongs in the open dialog as "last N hours" and "warning and above",
**defaulted rather than demanded** -- and defaulted to something bounded,
because the unbounded default is the one that looks broken. **The prefilter is
part of the cache key**
(§18.3): two spills over one channel with different windows are different data.

`EvtOpenChannelEnum` lists the channels, of which a Windows install has
hundreds, most empty. The picker should show them with their record counts and
**mark the ones this user cannot read before one is chosen**, rather than
failing after. The cheap readability test is an `EvtQuery` with a one-event
limit, closed immediately; whether several hundred of those is fast enough to do
eagerly is an M10d measurement, with a lazy per-row probe as the fallback.

### 18.8 Permissions and the failure taxonomy

The Security channel requires administrator rights (`SeSecurityPrivilege`);
others require membership of **Event Log Readers**. Every row below must land on
`SourceError` or `OpenReport` with a message naming the cause and the remedy,
because the shape of this feature's failures is almost entirely
permission-shaped and a generic failure is worthless to the person hitting it.

| Condition | Treatment |
|---|---|
| `ERROR_ACCESS_DENIED` (5) | Named, with the group or elevation required. Not a crash, not a retry |
| Channel does not exist | Named with the locator, distinguished from access denied |
| Publisher template missing | **Not an error** (§18.5) -- structured fields instead |
| Channel cleared or wrapped past the bookmark | `ChangeKind.GAPPED`, surfaced in the UI (§18.6) |
| Corrupt or truncated `.evtx` | Index what was readable, report the cut, keep the rows |
| Non-Windows platform | The source kind is **absent**, not broken (§18.4) |

### 18.9 Threading, and §13's rule

The subscription thread holds a subscription handle, a bookmark handle, a
provider-metadata cache and an open spill file. §13 states the project's
hardest-won rule, and M9 spent most of a milestone proving it: **an object a
live thread uses must be held until that thread has finished.** The M9 access
violation was a window setting `self._worker = None` from the main thread while
the worker was still inside the emission that had invoked the slot.

So: the source owns the thread, `close()` cancels the subscription, signals the
thread, **joins it**, and only then closes handles -- and the window joins the
source before releasing it, exactly as `closeEvent` already joins the indexing
thread. Every `EvtClose` happens on the thread that opened the handle.

### 18.10 The open path -- built at M10b

**Added 2026-11-29. §18.1 to §18.9 specify a source and say nothing about what
constructs one, and nothing does.**

`Session._add_source(src: LogSource, path: Path, ...)` is already the generic
seam and needs no change -- it takes the interface, not a file. The problem is
one level up: `Session.add_files` **hardcodes `FileSource`** for every path it
is given, and it is the only way into the session (`MainWindow` at one call
site, `follow.py` at another).

**`GzipSource` is the evidence this was never built.** It is implemented,
documented and unit-tested, and **nothing in the application references it** --
only its own module and its tests. §18.3's claim that "D12's precedent is exact"
was therefore half true: the *technique* is a precedent, the *wiring* does not
exist, and Event Log would be its second customer rather than its first.

**It has a live defect attached.** `ui/mainwindow.py`'s `LOG_SUFFIXES` admits
`.gz`, so drag-and-drop accepts a gzipped log and `add_files` then opens it
through `FileSource` as raw bytes -- a window of DEFLATE noise. (`.csv` and
`.jsonl` are in that set too without dedicated sources, which is defensible:
D17 displays both verbatim anyway.) Recorded as `docs/BACKLOG.md` item 15.

**What phase 2 needs**, and it is small:

| | Work |
|---|---|
| a | A factory -- locator in, `LogSource` out -- dispatching to `FileSource`, `GzipSource` or `EventLogSource`. One function, replacing one hardcoded constructor |
| b | Separate the **indexable path** from the **display origin** in `_add_source`. Today one argument is both, and it is used for four things: `stat()` for mtime, the sidecar key, the default alias and the default origin. An event source needs the first two to be the *spill* and the last two to be the *channel* |
| c | A locator that is not a `Path`. `add_files(list[Path])` cannot express `System` or `Security`; a `str` locator with an `evt:` scheme is the cheapest thing that works, and the profile writer (§12.1) already round-trips an SSH origin string that is not a path |
| d | `File -> Open Event Log...`, a text field at stage B, the §18.7 picker later |

**As built (M10b, 2026-11-29).** `source/factory.py` is (a): one function,
dispatching on the locator and never on content -- a `.gz` that is not gzipped
is `GzipSource`'s business to reject, and sniffing here would read every
dropped file twice and disagree with the source about what it is. (b) is two
lines in `Session._add_source`: `ipath = src.index_path() or path`, used for
the mtime and the sidecar key while the alias and origin keep coming from
`meta`. (c) is the `evt:` scheme. (d) turned out to be **already done**: a
file the reader drops or picks is accepted whatever its extension, so a saved
`.evtx` opens through the factory with no UI change at all -- `LOG_SUFFIXES`
only filters a *directory* drop. What was added is `DIALOG_SUFFIXES`, so the
open dialog offers `.evtx`, and `.evtx` is **kept out** of the directory set on
purpose: a directory scan is a guess, and at 250-300 us an event (§18.5) a drop
of `winevt\Logs` would be hundreds of channels and minutes of work nobody
asked for. A channel still has no UI entry point; that is §18.7's picker at
M10d.

**Corrected at M10b' (2026-11-29).** The sentence above originally said that
`evt:System` worked from a profile today. It did not: `SourceSpec.validate`
required `PurePath(target).is_absolute()`, so a channel was rejected as
invalid with a message about absolute paths -- true, and useless, because a
channel is a *name* and has no absolute form. D10's rule that a profile is
machine-specific still holds; a channel is more machine-specific than a path,
not less. `SourceSpec.is_event` now exempts it, and `resolve` returns the
locator without asking the disk about it.

The original note, which still holds: (a) and (b) are the whole of it, and (a)
fixes gzip in the same change -- which
is the argument for doing it before M10b rather than during.

### 18.10a Getting the render off the GUI thread -- M10b'

M10b opened a saved `.evtx` from the GUI and a channel from a script, and
both froze the window while they did it: `_finish_open` calls
`session.add_files` **on the GUI thread**, and for an Event Log `open()` *is*
the render. For a text file that call is an `mmap` and free, which is why the
arrangement survived v1.0 unexamined. A 21 MB export froze it for 11 s.

**The fix was not a new thread.** SPEC 5.3 already splits this the right way:
`session.prepare` runs on a worker and guarantees only that a *sidecar*
exists, after which the GUI thread opens the same path as a cache hit. The
render belongs on exactly that worker -- and the reason it was not already
there is that `prepare.warm_one` constructed a `FileSource` by hand. It was
**the second site the factory should have fixed**, wrong in the same two ways
`add_files` was: a `.gz` warmed as text built a sidecar describing DEFLATE
bytes, and an Event Log could not be warmed at all. One import changed both.

Three things did not fall out for free.

**The render must happen once.** A file spill is keyed on path, size and
mtime, so the GUI-thread open finds the worker's spill and reuses it. A
*channel* spill is deliberately not reused (§18.3: without M10c's bookmark,
reuse means never seeing a new event) -- so it would have rendered a second
time, on the one thread the warm existed to keep free. `EventLogSource.reuse`
makes that a caller's decision, and the window passes the set of locators the
warm actually finished. A staleness window was the alternative and is a
guess; this is a fact the caller already has.

**Progress has to reach inside one locator.** The existing bar counts files,
so a single channel sat at `0 / 1` for a minute, which is what a hang looks
like. `prepare` gained a `tick(path, count)` callback, wired only on the
inline path -- that runs in the caller's worker thread where a callback is
just a call, whereas the process pool would need a queue for granularity it
does not need. The bar still counts files; the status line carries the events.

**Cancelling a render is safe, unlike cancelling an index.** `IndexWorker`
cancels between files on purpose: abandoning a half-written sidecar is the
corruption the atomic rename exists to prevent. A spill is the opposite --
the `.part` rename means an incomplete render never becomes a spill -- so it
is the one thing here that can be stopped partway. Two consequences: `tick`
returning False must set `PrepareResult.cancelled`, and a cancelled render
must be **dropped from the open** rather than opened anyway, because opening
it would redo on the GUI thread the minute of work the reader just cancelled.

**The locator carries its own options.** `evt:System?hours=168&level=3`. The
dialog's choices have to survive three journeys -- to the warm on a worker
thread, to the open on the GUI thread, and into a saved profile -- and every
one of those already passes the locator string around. The alternative was
four new fields on `OpenOptions`, which is TOML-serialised, so it would have
meant a profile schema change to express what a query string expresses
already. It also keeps §18.3's cache key honest for nothing: two windows onto
one channel are two different spills, and now have two different locators to
say so. `hours=0` means the whole channel and an absent `hours` means the
default window; collapsing those would make the dialog's "Everything"
silently mean "last 24 hours".

**And one finding worth recording, because it is surprising.** A real channel
is **not strictly time-ordered**. `EvtQuery` returns records in the order they
were written, and a provider that buffers can write one whose `TimeCreated`
precedes a record already stored: measured on this machine's System channel,
5 backward steps in 4000 events, the worst 1.4 s. This needs nothing new --
`FileIndex.order` already carries a permutation for out-of-order text logs and
covers it unchanged -- but a test asserting the spill was ascending would have
been asserting something false about Windows, and it was written before being
run.

### 18.11 What M10a found, and why §18 was wrong four times

Four corrections, all from running something rather than reasoning about it.
Two came from stage A and are below; §18.4's render-context claim and §18.5's
whole strategy are recorded in those sections.

**Stage A is `tools/evt_spill.py`: a committed harness that writes a real
channel in §18.2's line shape using `Get-WinEvent`, so the format could be put
through the real indexer before any of §18.4 existed.** It cost an afternoon and
it corrected two of §18.2's five rules. The method is the point: the file the
engine indexed was produced by a different mechanism than the one phase 2 will
ship, so it could only test the *format*, which is exactly what needed testing.

**What worked, first time and exactly as specified.** A System channel of 400
events indexes to 400 entries on the **fast path** (`fast_path=True`,
`iso_t_dot_z`), strictly ascending, with the severity histogram matching the
writer's own count row for row -- `{INFO: 383, ERROR: 15, WARNING: 2}`. §4.4's
vectorised extraction, §2.2's microsecond truncation, the `Z`-to-wall-time
conversion in `index.extract`, and the severity classifier all accepted the
format untouched. **The §18.2 line shape is sound and the "layers 2-4 need no
change" claim holds.**

**Correction 1: detection cannot be left to itself** (§18.2 rules 2 and 5).
Scored on physical lines, a channel with multi-line descriptions starves every
candidate. A real Application channel -- 400 events, 6908 physical lines -- put
the best candidate at **5%**, below the 25% floor, and indexed to **zero
entries**. And on the channel that did detect, the winner was `strace_hms`:
unanchored, so it also matches times inside description text, 0.7833 against
`iso_t_dot_z`'s 0.78, and **dateless**, so `infer_date` would have stamped the
entire channel with the file's mtime. Both are answered by declaring the format,
which the spill writer is uniquely well placed to do.

**Correction 2, and it is not ours.** ✅ **Fixed 2026-11-29** -- see §4.3
steps 2b and 5, and backlog item 16. `force_format` (FR-13) **did not bypass
the match-rate floor** -- it narrows the catalogue and the floor then rejected the
single remaining candidate. So declaring the format is necessary and, today,
still not sufficient. The measured cliff is **four continuation lines per
entry**: at three, 200 entries index correctly; at four, the same file indexes
to zero, detected or forced.

That is a **shipped v1.0 defect with nothing to do with Event Log**, and the
corpus that exposes it is mainstream -- a Java or .NET stack trace, a Python
traceback, an MSI log, a pretty-printed payload. It also undermines the premise
M8a was built on, which was that hiding the body of a stack trace made the
minimap worth less than it should be; those files do not open at all. It is
`docs/BACKLOG.md` item 16. It was fixed before M10b rather than worked around:
detection now votes only on lines that could open an entry, and a real
Application channel went from **0 to 400 entries** while a System channel
began *detecting* `iso_t_dot_z` on the fast path instead of a dateless
`strace_hms`. The original note, kept because the reasoning still holds: it
had to come first -- not
because phase 2 could not proceed without it, but because phase 2's own corpus
was indistinguishable from the defect while it stood.

**The generalisable lesson, which is worth more than either fix.** A format
whose correctness depends on a *ratio over physical lines* is fragile in exactly
proportion to how much text an entry carries -- and a record-oriented source
carries more than a line-oriented one by nature. Event Log did not create this;
it is simply the first source verbose enough to make it unmissable.

### 18.12 Milestones

| M | Deliverable | Proves |
|---|---|---|
| **M10a** ✅ | No UI. Stage A (`tools/evt_spill.py`), the `ctypes` bindings (`logweave/source/wevtapi.py`) and the §18.5 measurement (`tools/bench_evt.py`) | **Done 2026-11-29.** Stage A proved layers 2-4 untouched and corrected two of §18.2's five rules -- and found a shipped v1.0 defect (backlog item 16, §18.11). The bindings read a real channel; 13 tests, the FILETIME arithmetic tested on every platform because it is the part that can be silently wrong. **The measurement changed the design three times** (§18.5): a description costs 5-7x everything else, threading does not rescue it, and §18.4's render-context claim was wrong and also irrelevant. §18.7's prefilter is now the mechanism rather than a mitigation |
| **M10b** ✅ | `EventLogSource` (`source/eventlog.py`), the factory (`source/factory.py`), `LogSource.declared_format` and `index_path` | **Done 2026-11-29.** One class, both locators. A 21 MB `.evtx` renders to 48 235 entries and a channel to 218, both on the fast path, merged against a gzipped text log in one session -- and the gzip is backlog item 15, fixed by the same factory. 40 tests. The 11.4 s for 48 k events matches §18.5's 250 us/event almost exactly, which is the measurement validating itself. Found the double-`Z` defect: a line that detected, indexed and sorted correctly while every message began with a stray character |
| **M10b'** ✅ | The render on the worker thread (`prepare.warm_one` through the factory), `EventLogSource.reuse`, sub-file progress and cancel, `Open Event Log...` (`ui/eventlogdialog.py`), the `evt:` query string, profiles | **Done 2026-11-29.** 26 further tests. Opening a channel from the GUI no longer blocks it, renders once rather than twice (1500 events: 0.11 s after a warm against ~0.4 s to redo), reports events as it goes and can be cancelled mid-render. Corrected §18.10's claim that profiles already worked. Found that a real channel is not strictly time-ordered |
| **M10c** ✅ | Live channels: `EvtSubscribe` pull model, durable spill, bookmark, `ChangeKind.GAPPED`, `source/spillcache.py`, backlog item 13(a) | **Done 2026-11-29.** 44 further tests. A channel reopens onto its own spill and continues from its bookmark rather than re-rendering; a channel that wrapped past the resume point reports a gap and keeps the history it has. Following appends on the subscription thread and the merge extends as built -- §18.6's claim held. §18.3 corrected twice: the bookmark is a neighbouring file, not a header, and the LRU cap it relied on needed a tier for the one eviction that loses data |
| **M10d** | The channel picker, record counts, readability marking, the XPath prefilter | FR-10 complete; the Security-channel volume case bounded |
| **M10e** | Structured payload as a detail treatment | **Closes ADR 5.** Event Log is what makes that ADR due -- it is the same feature the appendix defers for CSV and JSONL, and a structured source is what gives it a reason to exist |

**All three backlog dependencies are discharged.** Item 16 (the multi-line
detection cliff) had to precede M10b because phase 2's own corpus triggered it;
item 15 (the source factory `GzipSource` had been waiting on since
D12) shipped **as part of** M10b per §18.10; and item 13(a) (the LRU sweep
nothing called) shipped **with** M10c, because that is where the spill becomes
durable and unbounded per §18.3. Two of the three were defects in **shipped**
v1.0 code that phase 2 found rather than created, which is the strongest
argument available for building stage A before anything else: it was the first
thing to feed the engine a corpus the generator does not produce.

**What remains is M10d and M10e only.** Neither is a dependency on anything
else, and neither blocks the other.

**Remote channels are deep backlog, not phase 2.** `EvtOpenSession` with
`EvtRpcLogin` would read another machine's channel directly, and it is cheap to
add at M10d -- but it brings credential handling, an RPC firewall dependency and
a failure class that is tedious to diagnose and worse to explain, against a use
case that has not been identified. The substitute costs nothing: `wevtutil epl`
exports a channel to an `.evtx` file, and M10b opens one. See `docs/BACKLOG.md`
item 14.

---

## Appendix A — Decisions deferred to ADRs

Each gets a short `docs/ADR/NNN-*.md` when it is taken:

1. Whether to materialise the full merge-order array below a row-count threshold as
   an optimisation over §6.2.
2. The qualitative source-lane palette, validated for 6px width, both themes, and
   colour-vision deficiency.
3. Whether tier-2 filter results are cached to disk per predicate.
4. Native accelerator: whether, and Rust/PyO3 vs Cython (gated on M1). M3 added a
   second candidate alongside the severity matcher — a fixed-pitch glyph atlas for
   the view (§14.1b) — and the atlas may be achievable in NumPy, which would
   settle this ADR without any native code.
5. A readable-message-plus-detail-pane treatment for CSV and JSONL, post-v1 — the
   enhancement D17 defers. **Phase 2 makes this due rather than optional**: an
   Event Log record is structured by nature, so §18.12's M10e is this ADR under
   another name, and taking it there settles CSV and JSONL with it.
6. Whether a VSS snapshot read (§7.1.1 rung 4) may be re-taken periodically to
   approximate follow on a locked file, or stays strictly one-shot.

*Closed by the Q&A in PRD §11.1: gzip block indexing (Q1, now D12) and rotated-file
source groups (Q7, now D16).*

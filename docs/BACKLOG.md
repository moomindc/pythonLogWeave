# LogWeave — Backlog

| | |
|---|---|
| **Status** | Live — the ordered plan of record |
| **Date** | 2026-12-01 |
| **Owner** | Dan |
| **Companions** | [`PRD.md`](PRD.md) (what and why), [`SPEC.md`](SPEC.md) (how), [`JOURNAL.md`](JOURNAL.md) (what each milestone found), [`PERFORMANCE.md`](PERFORMANCE.md) (numbers at scale) |

**v1.0 shipped on 2026-11-26** and is committed. M0 to M9 are done, the ship
gate closed empty, and the harness debt that let items 0 and 1 hide is paid.

**Phase 2 — the Windows Event Log (FR-10) — is in progress**, and is the only
active line of work: M10a, M10b, M10b' and M10c have landed, leaving M10d (the
channel picker) and M10e (structured payloads). SPEC §18 carries the design,
[`JOURNAL.md`](JOURNAL.md) what building it has found so far.

Everything else here is deferred rather than owed:

* **item 12** — the Authenticode certificate. A purchase, not a task.
* **item 13 (b)-(d)** — the rest of cache housekeeping. (a), which is the part
  that made SPEC §5.4's cap true rather than promised, shipped with M10c.
* **items 7-11** — five measured budget breaches, bounded, none of them hit by
  anything anyone is doing today.
* **item 14** and the **cut-from-v1** table — out of scope by decision.

This document exists because the remaining work is not organised by milestone.
It is several different kinds of thing -- a defect in shipped code, a ship
gate, a measured budget breach, a purchase -- and the order they should be done
in is not the order they were written down in. SPEC §14.2 keeps the performance
items in priority order among themselves; this is the whole remaining tree,
across documents.

Every claim below is either cited to a measurement in `PERFORMANCE.md`
/ SPEC §14, or marked as unmeasured.

---

## Tier 0 — before anything else

### 0. The access violation when files are dropped while indexing ✅ **FIXED 2026-11-25**

**Found running the suite after the packaging work. Present at HEAD. Three
causes, all the same shape: the window let go of an object while the thread
that lived on it was still using it.**

`tests/ui/test_indexing.py` killed the process. Measured by running that one
file repeatedly:

| | crash rate |
|---|---|
| HEAD, untouched | 1 in 5 |
| With the parallel build (item 4) | **4 in 5** |
| After causes 1 and 2 | 2 in 20 |
| After cause 3 | **0 in 30**, and 0 in 3 full-suite runs |

**Cause 3 was the real one, and the other two hid it.** `IndexWorker` is built
with no parent, so PySide — not Qt — owns its C++ object and deletes it the
moment the last Python reference goes. `_indexing_finished` did exactly that,
`self._worker = None`, on the **main** thread, while the **worker** thread was
still unwinding the very `finished` emission that had invoked the slot. The
thread then read freed memory. `start` already wires `worker.finished ->
worker.deleteLater`, which deletes it correctly on its own thread; the refcount
drop was racing that and sometimes won. The window now moves finished workers to
`_retired_workers` and releases them only once no thread it started is still
running.

**Cause 1: joining a thread from inside its own worker's `finished` slot.**
`_indexing_finished` called `QThread::wait`, which ran while the worker thread
was still unwinding that emission, racing its teardown of posted events —
including the `worker.deleteLater` queued onto it by `start`.

**Cause 2: an orphaned thread.** Removing that join exposed why it was there.
`_indexing_finished` starts the next queued batch, and it can do so before the
previous thread has emitted `finished`, so the single `self._thread` slot was
overwritten and a running `QThread` was left as a child of the window with
nothing holding it. Destroying a running `QThread` aborts. It is now a list,
each entry dropped on `QThread::finished`, all joined at `closeEvent`.

### How it stayed hidden, which is the part worth keeping

**`faulthandler` prints every thread, and the interesting one was not first.**
The real signature is

```
Windows fatal exception: access violation
Current thread 0x00000b30 [QThread] (most recent call first):
  <no Python frame>
```

The faulting thread is the worker, executing Qt C++ with **no Python frame at
all**. Printed below it was the *main* thread, sitting in `Session.add_files` →
`FileSource.open`, and that stack was read as the crash site for most of a
session. Everything that followed from it was wasted: a theory that the indexer
was rewriting a sidecar under the main thread's mmap (disproved — `sidecar.py`
already writes via `mkstemp` + `os.replace`, so a sidecar is never modified in
place), and a theory that a Python exception was escaping a Qt slot (disproved —
a probe wrapping `add_files` caught nothing across a crashing run).

**Two measurement mistakes cost more than the bug did.** A `PYTHONPATH` that
concatenated a Git Bash path with a `C:`-prefixed one split on the drive colon,
so `-p` could not import the probe and pytest exited immediately — three
"experiments" that ran nothing and were read as evidence. And the crash detector
grepped for `Fatal Python error`, which this crash never prints: two real
segfaults were reported by the shell while the counter said `0 / 20`.

So: **check that an experiment ran before believing what it did not find**, and
when `faulthandler` prints several threads, find the faulting one before reading
any stack.

### 0a. Clipboard tests that passed on an empty clipboard ✅ **FIXED 2026-11-26**

Tests across `test_timecolumn.py` and `test_appearance.py` failed in full runs
asserting against `''`. **Four attempts; the first three were wrong, and each
one looked like the last.**

Three separate Windows mechanisms were at work, which is why each fix seemed to
work and then did not:

1. A clipboard write takes ownership, and a second write re-takes it — posting
   the previous owner, this same process, a `WM_DESTROYCLIPBOARD` that Qt
   answers by releasing what it holds. Posted, not delivered inline.
2. **Destroying a window that owns the clipboard empties it the same way**, and
   `deleteLater` only *posts* the destruction — so a window one test dropped is
   destroyed in the middle of a later one.
3. Qt publishes the Windows clipboard by **delayed rendering**: it advertises
   the formats and renders the bytes on demand, so a read can arrive while
   ownership is still settling.

| Attempt | Result |
|---|---|
| Pump **before** the write, never between write and read | Correct, and necessary, but not sufficient |
| Pump harder — several passes, retry the read | Fixed one test, could not fix the next. **Once the destroy message has fired the data is gone**; pumping cannot bring back what was released |
| Retry the **copy**, behind a real 30 ms event loop | **Actively worse.** Turning a real loop delivers mechanism 2's posted window destructions, emptying the clipboard it was trying to fill. Passed alone, failed *four* tests in the full suite — which is mechanism 2 exactly: alone there are no pending windows to destroy. It also took the suite from 93 s to 208 s |
| **Replace the clipboard** — `FakeClipboard` in `tests/ui/conftest.py`, autouse, per test | What landed |

The fake is patched onto `QGuiApplication`, which `QApplication` inherits from,
so production writing `QGuiApplication.clipboard()` and a test reading
`QApplication.clipboard()` see the same object. Nothing is lost by it:
everything this application copies goes through one line —
`QGuiApplication.clipboard().setText(text)` in `mergedview.copy_as` — so the
fake still tests the selection, the `RowFormatter`, the preset, the columns and
what lands. What it stops testing is Qt's own clipboard plumbing, which is Qt's
to test and was the only flaky part.

**The lesson is the shape, not the tuning: a system-wide, ownership-based,
asynchronously-rendered resource cannot be made deterministic from inside the
test.** Three attempts across two milestones went into pumping it — the first
landed at M7. Replacing it took twenty minutes and halved the UI suite.

Worth keeping too: what nearly hid all of this is that one of the assertions
was a *negative* one (`"+41.000000" not in text`), which an empty clipboard
satisfies silently. **A negative assertion about a clipboard needs a non-empty
check first**, and that test now has one.

### 1. The paint-path defect ✅ **FIXED 2026-11-24**

`Session.rows` read three `FileIndex` properties per row, each of which masks the
**whole** `flags` array and then takes one element. A 48-row repaint therefore
made 144 full passes over every entry in the source, and the cost of drawing one
screen was proportional to how much log was open: **497 ms for a full viewport at
20.2 M rows, 25× over NFR-5's 16 ms frame**, with a single wheel step 1.5× over.

Fixed by reading `flags[ei]` once per row and masking the scalar — identical
behaviour, since `int((flags & 7)[i])` and `int(flags[i]) & 7` are the same
number. Measured at **2,188× on a 60-row paint** before the change.

Guarded by `tests/unit/test_rowcost.py`, which asserts the shape of the access
rather than its duration: a `FileIndex` whose three column properties raise on
use still serves `rows()`. A timing test would have to be slow to be sensitive,
and a sensitive one would be flaky; the thing that was wrong was *which object
was indexed*, so that is what is asserted. See `JOURNAL.md` for the full finding.

### 2. Land the uncommitted tree ✅ **DONE 2026-11-26**

Committed as `1.0`, `1.0a` and `1.0b`. The two test failures below are the part worth keeping: neither was what its
failure message said it was.

~2,900 lines across M8a (the minimap as a text map, multi-line entries drawn in
full, severity on the timeline), the per-file time-offset dialog (FR-18's UI) and
the start of M9's packaging. `M8a` does not appear in the committed SPEC at all,
so the documents and the tree disagree until this lands.

**Four tests failed in the tree as it stood**, and they were two problems —
both now fixed, and neither was what the failure message said it was:

* `tests/ui/test_skewdialog.py` — three failures. ✅ **FIXED 2026-11-24.** Not
  the geometry explanation it looked like, and not a product defect: a method
  **cannot be stubbed on a Shiboken type**. `monkeypatch.setattr(QMenu, "exec",
  spy)` is accepted — `QMenu.exec is spy` is then True — and `menu.exec(...)`
  still calls the real modal one, so nothing was ever recorded and the three
  tests reported "right-clicking a source showed no menu", which was true of the
  test and false of the application. Fixed by asserting where the menu is
  *built*: `MainWindow.source_menu_for` returns it without showing it, and
  `_source_menu` is a two-line slot. Recorded as SPEC §15.2 caution (6).
* `tests/ui/test_appearance.py` — the clipboard tests. ✅ **FIXED 2026-11-24.**
  Not window lifetime, which is what SPEC §15.2 blamed, and not a product
  defect: M7's helper pumped the event loop on the **wrong side of the write**.
  A write re-takes clipboard ownership and posts this same process a
  `WM_DESTROYCLIPBOARD` that Qt answers by releasing what it holds, so a turn
  of the loop *between a write and its read* destroys the data being asked
  about. The turn has to come **before** the write. The queue is now drained at
  setup for every GUI test (`conftest.py::drained_clipboard_queue`), which is
  what makes it impossible to inherit; `test_appearance.py` also routes every
  copy through a helper that drains first. Three of the four files that read the
  clipboard were doing it directly and were green only by the accident of what
  ran before them. SPEC §17's M7 row carries the correction.

The lesson worth keeping from the first of those: **a guard phrased as "nothing
was shown" is worthless**, because a menu that is never built is also never
shown. `test_right_clicking_past_the_last_row` passed throughout while the three
tests above it failed, so the one case it covered was the one case that was
broken. It now asserts `source_menu_for(...) is None`, and a second test asserts
the dock still *asks* for a menu, which is the risk the split introduced.

### 3. `_apply_offsets` rebuilt the checkpoints once per source ✅ **FIXED 2026-11-24**

`MainWindow._apply_offsets` looped `session.set_skew` per source, and
`MergeIndex.set_skew` calls a full `build_checkpoints()` each time — so a visit
to the dialog that moved eight files was **eight serial full rebuilds of one
table**, on the UI thread, and the seven discarded ones were pure waste because
nothing reads the table in between. Worse than it first looks: `Session` tells
*every* merge, and there can be two (the unfiltered one and the filtered view
over it), so the loop cost sources × merges rebuilds.

Fixed with `MergeIndex.set_skews` / `Session.set_skews`, which apply every
offset and rebuild once; `set_skew` is now the one-source case of it. Unchanged
entries are ignored, so the dialog can pass its whole set — which it does, since
FR-18's dialog hands over every row it holds whether it moved or not.

**Measured, 8 files / 2.0 M merged rows: 2047.6 ms → 253.2 ms, 8.09×** — i.e.
exactly N, confirming the rebuild is the entire cost. Guarded by
`tests/unit/test_merge.py` (counted rebuilds, and the batch agreeing with the
loop it replaces) and `tests/ui/test_skewdialog.py`.

**The remaining 253 ms is still over NFR-11's 50 ms, and that is item 4's**, not
something batching can reach: one rebuild is one full pass over every timestamp
in the set. At 20 M rows this change takes a ~20 s freeze to ~2.5 s, and §6.3's
parallel build is what takes 2.5 s to something a reader would not notice.

---

### 16. Multi-line entries past four lines index to **nothing** ✅ **FIXED 2026-11-29**

**Found 2026-11-29 by `tools/evt_spill.py` (SPEC §18.11), which was written to
test an Event Log format and found a defect in the shipped product instead.**

**A log whose entries average five or more physical lines opens as zero entries,
and the user cannot override it.** Measured, 200 entries per file:

| continuation lines per entry | physical lines | entries indexed |
|---|---|---|
| 0 | 200 | 200 |
| 3 | 800 | 200 |
| **4** | **1000** | **0** |
| 8 | 1800 | 0 |

The cliff is exact and the arithmetic is obvious once seen. `index.detect`
scores each candidate format over sampled **physical lines**
(`_scan_candidate`), and `MIN_MATCH_RATE = 0.25` is the floor below which it
declares no format (SPEC §4.3 step 8, FR-19). One timestamped line in five is
20%. **There is no notion of a continuation line in the denominator**, so a
format that explains every entry perfectly is rejected for not explaining the
stack traces.

**`force_format` does not rescue it**, which is the part that makes this a
defect rather than a limitation. FR-13 lets the reader name the format;
`indexer` implements that by *narrowing the catalogue* to one entry, and the
floor then rejects the sole survivor. So a reader who has explicitly said "read
this as ISO-8601" is overruled by a heuristic, silently, and gets an empty
window. An explicit instruction must not be subject to the confidence floor --
the floor exists to stop *guessing*, and there is nothing to guess.

**The exposed corpus is mainstream, not exotic**: Java and .NET stack traces,
Python tracebacks, MSI verbose logs, SQL execution plans, pretty-printed JSON or
XML payloads, and Windows Event Log descriptions. A 30-frame stack trace per
error is ordinary in the exact logs this application exists to read.

**It also undercuts M8a's premise.** That milestone's argument was that a
minimap is worth little "while the view hides the body of every stack trace", so
`session.rowshape` and variable row heights were built to draw them in full
(SPEC §8.3, §9.1). Those files do not open at all, so the feature could not be
exercised on its own motivating corpus -- and the whole suite stayed green,
because the corpus generator's multi-line scenario stays under four lines.

**The fix, and the thing to be careful about.** The denominator is wrong, not the
floor: a line that *no* candidate explains and that is **indented relative to
its predecessor** is a continuation, and should be excluded from the rate rather
than counted against it. That is close to free -- the sample's line starts and
lengths are already to hand. Two cautions:

* It must not become "exclude anything that does not match", which would make
  every rate 100% and destroy the floor's purpose entirely. The test has to be
  a positive structural one (indentation), not the absence of a match.
* `strace_hms` is a second, independent defect in the same area and should be
  fixed with it. It is **unanchored and dateless**, so on the System channel it
  outscored `iso_t_dot_z` by 0.3% of lines -- 0.7833 to 0.78 -- purely by also
  matching times *inside* description text, and `rank` puts rate before
  specificity. Had it won on a file that then indexed, `infer_date` would have
  stamped every entry with the file's mtime: one day, silently, for a channel
  spanning months. A dateless format outranking a dated one on a margin that
  thin is not a tie-break, it is a coin toss.

**FIXED 2026-11-29.** Both halves, in `logweave/index/detect.py`, and both as
small as the diagnosis suggested:

* `entry_candidate_lines` filters the sample to lines that could **open** an
  entry. It is a change to *sampling*, not scoring -- the scan, the rank, the
  floor, layout synthesis and its oracle cross-check are all handed line
  indices and were untouched. 24 us on a 3000-line head chunk, once per file.
* `Candidate.rank` rounds the match rate to **1%** instead of 0.1%, so
  `specificity` decides a sub-noise margin.

Measured after: the cliff is gone to 30 continuation lines an entry (200 of
200 entries, fast path); a real Application channel went from **0 to 400
entries**; and a System channel now *detects* `iso_t_dot_z` on the fast path
where it previously chose `strace_hms`, returned 402 entries for 400 events
and was not even ascending. Full suite green, 1598 tests, GUI included.

**Seven tests in `tests/unit/test_detect.py`, and they were checked against
the unfixed code**, because a regression test that has never failed is a
guess. Reverting both halves fails exactly `[4]`, `[8]` and `[30]` of the
parameterised cliff test -- `[0]`, `[1]` and `[3]` still pass, which is the
cliff itself asserted -- plus the eligibility and rank tests. The three guard
tests pass either way by design: they exist to prove the filter does **not**
over-fire (a format that indents every line, and unindented junk that must
still fail the floor), not to re-prove the bug.

Written up in SPEC §4.3 steps 2b and 5, which is where the next person looks.

Both were the shape SPEC §15.2 keeps naming: code that returns a plausible answer
rather than failing. An empty window reads as "this log has nothing in it".


## Tier 1 — the v1.0 ship gate (M9)

### 4. The parallel checkpoint build (SPEC §6.3) ✅ **DONE 2026-11-24**

Was the structural one, and the last substantial engineering before v1.0. §6.3
specified it, §13 listed the build as running in a `ProcessPoolExecutor`, and it
was unbuilt: the serial build was **2.46 s of a 2.6 s warm reopen at 20 M rows,
94% of it**.

Built as a time partition. `time_to_row` gives an exact global row number for
any time, so cutting the span at timestamps makes each window independently
sortable with its rows numbered from `time_to_row` of its own start — and
because a cut is found with `side="left"` it lands at the start of a run of
equal timestamps, so nothing outside a window can interleave with anything
inside it. Exactness comes from where the cut is, not from a check afterwards.

**Threads, not processes** — a departure from §13, measured rather than assumed.
`np.lexsort` releases the GIL (5.35× on 8 threads); indexing uses processes
because `re` does not. Threads also keep the mapped arrays and `Selection`
objects shared, which is what makes a filtered merge parallelise for free.

**Measured, 8 files / 12.0 M merged rows:**

| | |
|---|---|
| Checkpoint build, serial | 1465.6 ms |
| Checkpoint build, 8 threads | **442.4 ms** |
| **Warm reopen of the set, before** | **1554.9 ms** |
| **Warm reopen of the set, after** | **473.8 ms** |

**3.3×, not the ~7.5× §6.3 implied**, and its ~2 s per 100M rows was optimistic:
at 39.5 ms a million rows a reopen crosses NFR-4's 2.0 s at roughly **50M rows**,
where it crossed at about 15M before. The ceiling is memory bandwidth — the same
one §5.3 hit for indexing at 2.21× of a possible 4.

Guarded by a **differential test against the sequential `_scan`**, which stays in
the engine because the follow path resumes from a checkpoint with it. That makes
it an oracle that cannot rot: exercised on every append, arriving at the answer a
different way, and asserted to agree row for row on every table — long tie runs,
a file occupying none of another's span, a filtered merge, skewed sources, a
disabled source, and the corpus.

Two things measurement caught that reasoning had not:

* cut candidates must be sampled **per source**, not proportionally to source
  size — eight nodes of one service share a span, so proportional samples land
  on the same instants and collapse, and 2.0 M rows asking for ten windows got
  five, with four threads idle;
* windows want to be **large**: 5 of 400k beat 160 of 12.5k by 3×, because many
  small NumPy calls buy GIL hand-offs rather than parallelism.

**A cost, found after the fact:** this made a pre-existing intermittent abort fire **four times more often** — 1 in 5 runs of `tests/ui/test_indexing.py` at HEAD, 4 in 5 with 8 workers. Two causes were found and fixed, taking it to 1 in 16; a residue remains. See item 0. The speedup is real and so is that.

**Item 3's residue is now 253 ms → ~77 ms** for an eight-file skew change, since
that cost was one of these builds.

### 5. Finish packaging ✅ **DONE 2026-11-24** *(signing deferred to 1.1, 2026-11-26)*

Against SPEC §16 and §16.1:

| | |
|---|---|
| Third-party licence manifest | ✅ `logweave/licensing.py` generates it from the resolved dependency graph; the build runs it before PyInstaller. 2,386 lines, 7 packages |
| Qt's LGPL text in the bundle | ✅ **vendored, because PySide6's wheels do not carry it** — only `LicenseRef-Qt-Commercial.txt`, the commercial alternative. Both LGPLv3 and GPLv3, since the LGPL incorporates the GPL by reference |
| An **About** dialog | ✅ `logweave/ui/aboutdialog.py` under a new Help menu: version, credits, manifest, and the Qt statement with both texts in full |
| NFR-12 start | ✅ **measured, decomposed, and the budget split.** **Warm is met and is the budget now**: 824 ms median of nine launches, reproducible to a few milliseconds. **Cold is recorded, not budgeted**: 2606, 2924 and 3553 ms across three builds, each a floor rather than a worst case. Qt and numpy are 458 ms warm between them and neither can leave the startup path, so they account for roughly the whole original 2.0 s on their own; only 19.6 ms of LogWeave's 308 ms is deferrable. **Nuitka declined on the evidence** — see below |
| Authenticode signing | ✅ **mechanism built**; the certificate is **deferred to 1.1** (item 12). `--sign` drives `signtool` with a store certificate or a PFX, always timestamped, and fails the build on a signature that does not verify — so the day a certificate exists, signing is a flag and not a project. Until then released builds are unsigned and SmartScreen warns |

**What the measurement changed.** NFR-12 was the one unknown here, and it
turned out to be a miss: cold start is dominated by reading the bundle off
disk. Looking for the weight found 20 MB of Qt that nothing in LogWeave loads
— QML, Quick, Pdf and OpenGL libraries whose *bindings* `--exclude-module`
drops while PyInstaller's PySide6 hook collects the libraries anyway — so the
build now prunes them (`PRUNE_DLLS`, each name verified by removing it from a
finished build and launching):

| first launch after a fresh build | before | after |
|---|---|---|
| Bundle | 159 MB | **139 MB** |
| Cold | 2995 ms | **2606 ms** |
| Warm | 836 ms | **824 ms** |

A 13% cut against what was a 50% overshoot, leaving 30%. The rest is Qt,
numpy's BLAS and Mesa, all of which earn their place.

**Then the start was decomposed, and that closed the item rather than
escalating it.** §16 named Nuitka as the fallback for a cold miss;
**it was declined on the evidence**, because it compiles module bodies and
those are not where the time is. Measured warm, each in a fresh process:
`PySide6.QtWidgets` 246 ms, `numpy` 213 ms, LogWeave's own modules 308 ms on
top, `MainWindow()` 63 ms, `show()` 15 ms. Neither Qt nor numpy can leave the
path — `MainWindow.__init__` constructs a `Session`, which is numpy arrays —
and on the one cold-versus-warm figure for the same import tree (3685 ms
against 781 ms, 4.7×) those 458 ms alone extrapolate to about the entire
2.0 s. Of LogWeave's 308 ms, everything only needed once a reader acts
(`settingsdialog`, `aboutdialog`, `skewdialog`, `session.find`,
`session.filters`, `profile`) comes to **19.6 ms**.

One tempting fix was chased and is recorded because it looks like a win and
is not: `ui/settings.py` asks for one formatting helper with
`from ..session import timefmt`, and `session/__init__.py` eagerly imports
`bookmarks`, which imports numpy. Making that lazy (PEP 562) is correct
hygiene and buys **nothing**, because `timefmt` imports `index.civil` and
`civil` imports numpy as well — it moves which line pulls numpy, not whether.

So **NFR-12 was split**: a warm budget, met at 824 ms median of nine and
reproducible to a few milliseconds, and a cold figure recorded with its
decomposition (2606, 2924, 3553 ms across three builds, each a floor). The
lesson is about budgets rather than start-up: a 2.0 s figure was written
before anything existed, and what made it wrong was not the implementation
but the decision to link Qt and numpy — which is the right decision. A
budget no choice in the application can move is the wrong thing to gate a
build on.

`opengl32sw.dll` stays, at 20.6 MB the largest file in the bundle: it is Mesa's
software OpenGL, Qt's fallback where there is no usable GL driver — a VM, an RDP
session, a server with basic display drivers, which is where a log viewer gets
used.

**Also found, and fixed:** `pyproject.toml` declared three dependencies that
nothing imports — `tomlkit`, `watchdog` and `keyring`. Each had been overtaken
by a decision recorded elsewhere (SPEC §12.1 was amended at M8 to use `tomllib`
plus our own emitter; §7 puts `watchdog` on the Linux/macOS watch path, where
Windows uses the poller; `keyring` is NFR-26, so it moved to the `ssh` extra
with the feature it serves). They were costing a download per install and three
sets of licence terms in the manifest for nothing. A test now asserts that
every dependency declared for a shipped build is imported by something.

### 6. TOML ruleset import and export ✅ **DONE 2026-11-26**

Owed since M4 and deferred twice (M4 → M8 → M9). Built as SPEC §12.3 settled the
shape after `settings.toml` was abandoned: **an import and an export of a rule
set**, on the highlight page of `Edit ▸ Settings…`, not a second preference store
with its own precedence rules against `QSettings`. SPEC §10.1's M9 note carries
the detail.

**The thing that had blocked it for five milestones was not a problem.** It was
recorded as needing a TOML *writer* and therefore a dependency decision, because
`tomllib` is read-only — but the profile writer had already settled that the
other way at M5 by emitting TOML by hand. The only real question left was
whether to write the escaping twice, and the answer was to extract it:
`logweave/tomlwrite.py`, shared by both writers. Two copies would eventually
disagree, and the symptom would be a path one half of the application reads
differently from the other.

Worth keeping: **a deferral can outlive its reason.** This was carried from M4
to M9 against a constraint that stopped being true at M5, and nothing re-checked
it because the note explaining the block was still accurate about `tomllib`.

What the feature is, beyond the file format:

- **Import adds, never replaces.** A colleague's file is nearly always *more*
  rules rather than a different set. A name already taken is skipped and
  reported rather than renamed or overwritten — names are the handle `remove`,
  `replace_rule` and `set_enabled` all take.
- **Both halves are safe before OK**, because they work on the page's working
  copy: Cancel undoes an import, and export writes edits that have not been
  applied yet, so a set can be composed and shared in one visit.
- **Every complaint is shown, not counted.** A dropped rule names itself and
  says why. "3 rules were skipped" sends the reader back to the file with
  nothing to look for.

34 unit tests on the format, 15 on the page.

---

## After v1.0 — deferred, not forgotten

### 12. Authenticode signing certificate ⏸ **DEFERRED TO 1.1 2026-11-26**

**The only NFR-19 obligation v1.0 does not meet, and the only **M** requirement
deferred out of phase 1.** Everything engineering owes is built: `--sign` drives
`signtool` with either a store certificate or a PFX, always with an RFC 3161
timestamp, and fails the build on a signature that does not verify. What is
missing is a certificate, which is a purchase and an identity-validation process
rather than a task, and an OV certificate is an annual cost with a hardware-token
requirement attached since 2023.

**What shipping unsigned actually costs**, stated plainly because a release note
has to say it: SmartScreen shows "Windows protected your PC" on first run and
the reader has to click through *More info → Run anyway*; some managed
environments block an unsigned executable outright; and the `pip install
logweave` path is unaffected, because a wheel is not Authenticode-signed either
way. The build already says so on every unsigned run rather than leaving it to
be discovered.

**The deferral is cheap to reverse and does not decay.** Signing a finished
one-folder build is a post-processing step over the files that are already
there -- no rebuild, no re-prune, no change to the licence staging -- so 1.1
signs the same artefact v1.0 shipped unsigned. Nothing about this gets harder by
waiting, which is what makes it the right thing to defer rather than the right
thing to rush.

### 13. Cache housekeeping -- the cap two documents promised and nothing enforced -- (a) ✅ **FIXED 2026-11-29**, (b)-(d) **1.1**

**Found on 2026-11-27 while benchmarking a first open against Sublime Text. Not
a defect in what the cache does -- invalidation is thorough -- but in what ever
deletes from it.**

`sidecar.sweep()` is built: LRU by `st_atime`, `DEFAULT_CAP_BYTES = 10 GiB`,
four unit tests in `tests/unit/test_sidecar.py`. **Nothing in the application
calls it.** Only the tests do. Two documents say otherwise:

- **PRD §11.1 Q8** -- "LRU-capped at 10GB by default, clearable from the UI".
  The second half is true.
- **SPEC §5.4** -- "An LRU sweep enforces a configurable cap (default 10GB)".
  Nothing enforces it, and nothing configures it either: the cap is a module
  constant with no setting behind it. **Corrected in §5.4 as part of writing this
  item**; PRD Q8 records the original decision and is corrected when this ships.

What deletes a sidecar today, in full: `_prune_older` on a successful write --
the previous sidecar *for that same path* -- and File -> Clear Index Cache
(`MainWindow.clear_cache`, all of them at once). There is no third thing, and
nothing ages out.

**Orphans are the leak, and the cap would not have caught them.** A sidecar is
keyed by path, size and mtime, and `_prune_older` fires only when that same path
is indexed again -- so a log deleted, renamed or moved leaves a sidecar nothing
can supersede and nothing will revisit. Measured: **671 MB after one day's
benchmarking, 667 MB of it indexing a throwaway 2.1 GB corpus under `C:\temp`**
(a sidecar is ~30% of log size at that corpus's 90-byte lines). Every one of
those entries had been read minutes earlier, so an LRU sweep would have kept all
of it until the cache crossed 10 GB.

**(a) shipped with M10c on 2026-11-29.** `session.prepare` calls
`_housekeep` after a successful warm, which sweeps **both** caches. SPEC 5.4's
cap is now true rather than promised. (b) to (d) remain open.

**Doing it found that this item was scoped too narrowly.** The measurement
above was of the *sidecar* directory. Spills -- decompressed archives since
D12, rendered Event Logs since M10b -- live in `%LOCALAPPDATA%\LogWeave\cache`,
a different directory that `sidecar.sweep`'s `*.lwi` glob has never touched:
29 files and 21.2 MB of it on this machine, all permanent. And a plain LRU is
the wrong rule there, because evicting a **channel** spill destroys records the
channel itself has overwritten (SPEC 18.3) while evicting a decompressed
archive costs only the time to rebuild it. `source/spillcache.py` is the
tiered sweep that follows, with its own 8 GiB cap.

**The original plan, cheapest first.** Each step stands alone; (a) and (b)
together are the honesty fix, and both are small.

| | Work | Why this way |
|---|---|---|
| a ✅ | Call `sweep()` after a successful `prepare` | The cache has just grown, and that code is already off the GUI thread (§5.3). One `stat` per entry. Makes SPEC §5.4 true, which is the cheapest correction available |
| b | Usage in the menu label, computed on `aboutToShow`: `Clear Index Cache (362 MB in 20 files)` | `usage()` is called today *only after clearing*, so the cost cannot be seen without destroying the thing being measured. No new dialog and no new concept |
| c | A cache block in the settings dialog: usage, the cap as a spin box, "Clear now" | §5.4 already promises "configurable". A cap belongs where it can be changed rather than in `DEFAULT_CAP_BYTES`. The dialog is open for item 6's work anyway |
| d | An orphan pass, **separate** from the LRU | The header already carries `source.path`, so this is one page read per sidecar and needs no `format_version` bump. An orphan is worth dropping while far under the cap, which is exactly why it cannot be a mode of `sweep()` |

**The trap in (d), which is why it is specified here and not just listed.** A log
on an unmounted share or an ejected USB drive is indistinguishable from a deleted
one by `exists()` alone. The pass must **skip** an entry whose *volume* is absent
rather than count it as an orphan -- otherwise reconnecting a drive silently
costs a full re-index of everything on it, which is the cache's purpose
inverted, and it lands on the reader least able to explain why.

Unmeasured: what (a) costs on a cache of thousands of entries. One `stat` each,
so the shape is known even where the constant is not.

**Re-scoped on 2026-11-27: this now blocks phase 2 rather than merely preceding
it.** SPEC §18.3 makes a live Event Log channel's spill file *durable* -- keyed
on channel and prefilter, carrying its resume bookmark, appended to on every
reopen -- because that is what retains the records Windows itself overwrites at
the channel's size cap. A monotonically growing file in the cache directory,
with no path the user ever sees, is exactly what a 10 GiB LRU cap exists to
bound, and nothing in the application calls `sweep()`. **(a) lands before
M10c.** The rest of this item keeps its 1.1 scheduling.

### 14. Remote Event Log channels ⏸ **DEEP BACKLOG**

**Scoped out of phase 2 on 2026-11-27 while writing SPEC §18, and the reason is
an absent use case rather than a cost.**

`EvtOpenSession` with `EvtRpcLogin` reads another machine's channel over RPC, and
it would slot into M10d for perhaps a day: everything above it is identical,
because a remote channel is just another locator (SPEC §18.1) and the query,
render and spill path does not care where the records came from.

What it brings with it is all of the cost. Credentials to collect, store and
fail on; an RPC dependency a default Windows firewall blocks; and a failure
class -- *"it timed out, and the reason is one of five things on a machine you
are not sitting at"* -- that is tedious to diagnose and worse to explain in a
message box. FR-7a's credential vault is already deferred to 1.1 as a whole
piece of work, so this would be a second consumer of a vault that does not
exist, and the first one is not built.

**The substitute costs nothing and works today.** `wevtutil epl <channel>
<file>.evtx` exports a channel to a file, and M10b opens one. The remote case is
therefore served by one command the user already has; what is deferred is the
convenience of not typing it, which is the cheapest thing in this document to
defer.

**Revisit when** it is asked for twice, or when FR-7's SSH work builds the
credential vault -- at which point this stops being a feature and becomes a
locator plus a login struct.


### 15. The source factory `GzipSource` has been waiting for since D12 ✅ **FIXED 2026-11-29**

**Found 2026-11-29 while scoping SPEC §18.10.**

`Session.add_files` hardcodes `FileSource` for every path. `_add_source` below it
is already generic -- it takes a `LogSource` -- so the gap is one function wide.

**`GzipSource` is built, documented, unit-tested, and referenced by nothing but
its own tests.** Same shape as item 13: the implementation exists and the call
site does not. SPEC §18.3's claim that D12's precedent is "exact" was therefore
half right -- the technique is a precedent, the wiring was never done.

**The live defect:** `ui/mainwindow.py`'s `LOG_SUFFIXES` admits `.gz`, so
drag-and-drop accepts a gzipped log and opens it through `FileSource` as raw
DEFLATE bytes. Either wire the factory or stop accepting the suffix; opening it
as noise is the one option that should not survive. (`.csv` and `.jsonl` are
also in that set with no dedicated source, which is fine -- D17 displays both
verbatim.)

**FIXED 2026-11-29 as part of M10b.** `logweave/source/factory.py` dispatches
on the locator; `Session.add_files` calls it instead of constructing a
`FileSource`. A `.gz` now opens as plain text -- asserted by
`test_a_gzipped_log_opens_as_a_gzip_source`, which reads the first four bytes
back and expects `2026` rather than DEFLATE noise. `GzipSource` has a caller
for the first time since D12.

Two things came out of the wiring that the item did not anticipate. The
indexable path had to be separated from the display origin (`index_path()` on
`LogSource`), because a channel locator is a *name* and `Path("System").stat()`
raises -- so this was a prerequisite of M10b rather than a neighbour. And
`.evtx` was deliberately **not** added to the directory-drop set: a single
dropped file is already accepted whatever its suffix, so the only thing that
set governs is the bulk guess, and at 250-300 us an event a drop of
`winevt\Logs` is minutes of unasked-for work. The open dialog offers it via a
separate `DIALOG_SUFFIXES`.

The original scope, for the record: phase 2 needs (a) the factory and (b) the
split of the indexable path from the
display origin in `_add_source`, both specified in SPEC §18.10. **Doing it for
gzip first is nearly free and makes M10b a smaller change** -- and it retires a
defect that is in v1.0 today.

## Tier 2 — measured breaches, bounded, after v1.0

In this order. SPEC §14.2 carries the detail; the numbering there is its own.

| # | Item | Where | Standing |
|---|---|---|---|
| 7 | **Severity regex fallback**, 7.4 MB/s against NFR-3's 100 MB/s | §14.2 item 1, risk R11 | The only *kernel* budget breach. Affects only formats whose level word is not at a predictable offset, and detection reports which those are. Fix is a NumPy multi-pattern matcher |
| 8 | **Filter apply against NFR-9** — 523 ms at 20.2 M rows | §14.2 item 7 | 5% over. `PERFORMANCE.md` already corrects §14.2 to cost this against `filters.apply` rather than `derive_checkpoints`. Overlaps heavily with item 4 |
| 9 | **Fixed-pitch glyph atlas**, 18.5 ms long-line repaint | §14.2 item 4 | **Re-measure before building.** The 18.5 ms was measured at small corpus size with item 1 present; the attribution may have moved |
| 10 | **Within-file chunk parallelism** | SPEC §5.2 | Unbuilt, and recorded only as "the honest limit of M2b" — it is *not* in §14.2 as work. One multi-gigabyte file indexes at one-core speed however many cores are idle |
| 11 | **Chunked `FileIndex` appending in place** | §14.2 item 6 | 13 ms splice on a 2 M-entry index. Breaches nothing yet, but it is the term that decides how large a set can be *tailed* |

---

## Deliberately not in v1

All of these are **S** priority — "v1 if it fits" — and none is built. Cutting
them is what PRD §10's phase-1 text explicitly allows.

| ID | Item | Decision |
|---|---|---|
| FR-7 / FR-7a | SSH / SFTP sources, credential vault | **Cut to 1.1.** The seams exist — the `ssh` extra and `paramiko` are declared, and `profile/toml_io.py` reports an SSH source rather than dropping it — but it is a whole source implementation plus vault work, and SPEC §12.1 already calls FR-7 "M9" rather than shipped |
| FR-39 | Light and dark theme | **The one should worth keeping** if any is. One theme is built; §12.1 omits the profile key rather than write a field that can only hold its default |
| FR-38 | Font **family** selection | Half a day. Size, zoom and persistence shipped at M4. Keep only if the settings dialog is already open for item 6 |
| FR-36 | Line wrapping | **Cut.** Interacts badly with M8a's variable row heights, which have only just landed |
| FR-20 | Clip to a time window, "clip to the span of file X" | **Cut.** FR-45's time filter and FR-48's timeline drag already cover the need |

`FR-10` (Event Log) is **designed in SPEC §18** and scheduled there as M10a-e,
with remote channels cut to item 14 above. `FR-11` (syslog) is phase 3 by
construction.
`FR-40` (split view) and `FR-55` (derived sources) are **C** and unscheduled.

---

## Harness debt ✅ **PAID 2026-11-26**

Small, and it is why item 1 survived eight milestones and a green suite.

1. **No committed harness reproduced the gigabyte set.** ✅ **FIXED.** The
   `PERFORMANCE.md`'s 1.342 GB figures came from "a throwaway script, not a committed
   harness… repeatable in shape but not by a single command" -- the one place
   in the project where a measurement could not be re-run, and the place the
   worst defect was found.

   It turned out `tools/gen_corpus.py` was *close*: `scenario_perf` already
   wrote `ymd_hms_dot_f` and already anchored every file at the same instant
   over the same 24 hours, which is the hard part. Two things were hardcoded:
   the multi-file set was always **ten** files where `PERFORMANCE.md` measures
   **eight**, and a same-sized `single.log` was always written beside it, so
   asking for a 1.342 GB eight-file set meant generating 2.7 GB and ignoring
   half -- the friction that stops a measurement being re-run at all. Now
   `--perf-files N` and `--perf-no-single`, with the exact command in the
   tool's own docstring:

   ```
   python tools/gen_corpus.py --out D:/big --only perf \
       --perf 1280mb --perf-multi --perf-files 8 --perf-no-single
   ```

   Eight files of 160 MiB, 1,342,177,280 bytes, ~20.17 M entries at
   ~66.6 bytes each -- against the recorded 20,166,768, which is
   0.008% out and moves with `--seed` because line lengths vary. The byte
   total does not move, because generation runs to a target.

2. **`tools/bench_ui.py` defaulted to `--entries 20_000`**, where item 1 cost
   51 µs a row instead of 8.11 ms -- a fraction of the run-to-run spread of a
   harness built to attribute frame time to *glyphs*. ✅ **FIXED**, default
   now **500,000**, which costs 62 s against 26 s.

   Measuring the fix first is what shaped it. At 20k the per-row cost is
   179-183 µs and at 200k it is 180-207 µs -- **flat**, which is not evidence
   that size does not matter but confirmation that item 1 is fixed: the defect
   *was* the size dependence. So the default is not chosen to make the numbers
   move, it is chosen to make a **reintroduction** visible, and 500,000 is the
   smallest round size where that cost lands in the hundreds of microseconds
   a row against a ~180 µs baseline.

   **The more useful half is that the harness now states its own blind spot.**
   The failure was never the number 20,000; it was that nothing said the
   benchmark could not see a size-proportional defect, so a green bench read
   as a clean bill of health. Every run now ends with a `sensitivity:` block
   that names the recorded anchors and derives what such a defect would cost
   *at the size actually used* — 1,000–1,600 µs a row at the new default,
   40–64 µs at the old one — and below 200,000 it says `THIS RUN IS TOO SMALL
   TO SEE IT` rather than implying a pass.

   **One mistake inside this is the most instructive part.** The first draft
   anchored that derivation on **20.2 M**, and printed **8 µs a row** at
   20,000 entries where this project's own table says **51 µs** was measured.
   20.2 M is the *merged row count* across the eight files; the cost scales
   with the entries in **one source**, which is 2.5 M and is what `--entries`
   sets. Anchoring on the wrong one understates it by ~8x. It also made the
   rise look sub-linear, which produced a second wrong conclusion — that no
   formula could be printed at all — when `PERFORMANCE.md`'s four measurements run a
   steady 2.0–3.2 µs a row per thousand entries from 20,000 to 25 M. The error
   was caught by the tool's own output disagreeing with the table two screens
   above it, which is an argument for printing derived numbers next to measured
   ones. `test_harness.py` now asserts the near-linearity, that the tool quotes
   `2.5 M` and not `20.2 M`, and that the derived cost at the default is at
   least 5x the measured baseline.

Both belonged with item 1 rather than after it: a fix whose test would not have
caught the original is half a fix.

**Not done, deliberately: `bench_ui.py` is still not in CI.** It needs a real
window, because the offscreen platform has no font database and its text
timings are a fallback renderer's -- optimistic by ~2x in the direction that
matters, which is the same reason §15.2 gives for not trusting it. A CI gate
there would either be unreliable or measure the wrong thing, so the sensitivity
block is the guard instead, and `tools/bench.py --gate` remains the job that
runs per push. Guarded by `tests/unit/test_harness.py` (11 tests).

---

## Found in use

### 17. The sources dock would not narrow past 220px ✅ **FIXED 2026-11-30**

**Reported 2026-11-30, by using the thing.** Dragging the sources dock narrower
stopped dead well short of where the reader wanted it. Nothing in the PRD or
SPEC asked for a floor there; `mainwindow._build_sources_dock` simply ended with
`self.sources_dock.setMinimumWidth(220)`, written with the dock itself at M3
(8fc3a2e, 2026-11-07) and never revisited. 220px is a reasonable *default*
width for a row of swatch, alias and entry count — which is what the row was
then and still is — and setting it as the **minimum** was the mistake: a
comfortable width was quietly made the narrowest permitted one.

**Fixed** by deleting that line and adding `setMinimumWidth(1)` to the
`QListWidget` — the second is there to remove a floor rather than set one, since
`QAbstractScrollArea.minimumSizeHint` is ~58px and would have become the new
stop. Measured on the real window with `resizeDocks`: 200, 120 and 60 are all
honoured, and 1 lands at **60px**, which is Qt's own minimum for the dock title
bar and not ours (SPEC §6.5). The initial width is unchanged at 256px — it came
from the list's size hint, never from the minimum — and nothing persists dock
geometry, so no saved layout is affected. `tests/ui` green.

**The general point.** A default written as a minimum is a constraint nobody
revisits, because it never errors — it just quietly refuses a drag, and the
reader assumes the application means it. Worth a look wherever else this project
sets a minimum to get a starting size: `setMinimumWidth` is the wrong tool for
that, `sizeHint` is the right one.

---

## Order

Done, in the order it happened:

```
0  ✅  the access violation when files are dropped while indexing -- three
       causes, all of them the window letting go of an object a live thread
       still used
1  ✅  the paint-path defect -- the paint path is now flat in file size
3  ✅  _apply_offsets rebuilt the checkpoints once per source
2  ✅  land the tree -- v1.0 committed 2026-11-26
4  ✅  parallel checkpoints -- NFR-4 now holds to ~50M rows
5  ✅  licences, About, start measured and decomposed
       -> NFR-12 split: warm met at 824 ms, cold recorded at 2.6-3.6 s
       -> Nuitka declined on the evidence; signing deferred (item 12)
6  ✅  ruleset I/O -- the last feature owed, and FR-31 with it
       -> the v1.0 ship gate closed empty
   ✅  harness debt -- the gigabyte set is one documented command, and the
       paint bench is sensitive again and says so when it is not
16 ✅  the multi-line detection cliff -- a v1.0 defect found by the phase-2
       scaffold. Any log averaging four or more physical lines an entry
       indexed to nothing, and force_format could not override it
15 ✅  the source factory -- GzipSource had been built, tested and wired to
       nothing since D12, so a dropped .gz opened DEFLATE bytes as text
13a ✅ cache housekeeping: something finally calls sweep()
17 ✅  the sources dock would not narrow past 220px -- a comfortable default
       written as a minimum at M3 and never revisited; the drag now stops
       at Qt's 60px title-bar floor instead of ours
```

Phase 2, the only work in progress:

```
M10a  ✅  bindings, scaffold, and the §18.5 measurement that moved the design:
          a description costs 250-300 us an event and threads do not help, so
          the XPath prefilter is the mechanism rather than an optimisation
M10b  ✅  EventLogSource for saved .evtx and for channels, plus the factory
          (items 15 and 16 both fell out of this and are fixed)
M10b' ✅  the render moved onto the warm worker, with progress and cancel;
          a channel opens from File -> Open Event Log... and from a profile
M10c  ✅  live channels: pull subscription, durable spill, resume bookmark,
          ChangeKind.GAPPED, and the spill cache (item 13a with it)
M10d  ⬜  the channel picker -- enumerate, mark readable, show counts
M10e  ⬜  structured payloads in the detail pane (closes ADR 5)
```

Then, in this order:

```
12        signing, once there is a certificate
13 b-d    the rest of cache housekeeping (b and c are small)
7 -> 10 -> 11 -> 8 -> 9    performance, re-measuring 9 first
FR-7      SSH/SFTP sources, if they are wanted at all
FR-39     light and dark theme -- the one 'should' worth keeping
```

Not scheduled: item 14 (remote channels), and the cut-from-v1 table above.
FR-11 (syslog) is phase 3 by construction.

### What that order bought

Items 1, 3 and 4 together are what the application now feels like at scale:
the paint path is flat in file size, a skew change costs one rebuild instead of
eight, and a warm reopen of 12 M rows is 474 ms instead of 1555 ms.

The **harness debt** is why item 1 survived eight milestones and a green suite,
and paying it is what makes the rest of this list trustworthy: the large set is
reproducible by one documented command, and the paint benchmark now runs at a
size where the class of defect that hid in it is visible *and* states its own
blind spot when it is not.

**Items 16 and 15 are the ones worth remembering**, because neither was on this
list until phase 2 went looking somewhere else. A v1.0 defect that indexed
ordinary multi-line logs to nothing, and a source class wired to nothing at all
while the UI advertised the file type it handled. Both were found by building
the Event Log scaffold, which is an argument for building the scaffold first.

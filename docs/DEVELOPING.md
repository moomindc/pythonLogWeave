# Developing LogWeave

Everything for working on LogWeave rather than using it. The
[README](../README.md) is for users.

---

## Setting up

Requires Python 3.12 or newer.

### 1. Create a virtual environment

**Windows (PowerShell)**

```powershell
cd path\to\LogWeave
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

If PowerShell refuses to run the activate script, allow it for your user once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. Or use
`.\.venv\Scripts\activate.bat` from `cmd`, which needs no policy change.

**Linux / macOS**

```bash
cd path/to/LogWeave
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

### 2. Install dependencies

```bash
python -m pip install -e ".[gui,dev]"            # app + tests + lint, editable
python -m pip install -e ".[gui,dev,build]"      # ...plus PyInstaller, to build the exe
```

| Extra | Adds | For |
|---|---|---|
| *(none)* | numpy | the engine, headless, no Qt |
| `gui` | PySide6 | running the window |
| `dev` | pytest, ruff | working on it |
| `build` | PyInstaller | freezing the exe |
| `ssh` | paramiko, keyring | remote sources, when they are built |

The first row is not a curiosity. Layers 1–4 never import Qt (SPEC §1), a CI job
installs no Qt to prove it, and the whole engine is usable from a script or a
notebook with NumPy as its only dependency.

`pyproject.toml` is the only list of dependencies. The editable install also puts
a `logweave` command on your PATH. Tests run from a checkout without installing
it too: `pytest` puts `src/` on the path itself.

### 3. Run it

```bash
python -m logweave                 # empty window; drag files onto it
```

### 4. Make yourself some logs to try it on

```bash
python tools/make_test_logs.py     # writes C:\temp\logweave-logs
python -m logweave C:/temp/logweave-logs
```

Seven files telling one incident from six different angles — a slow dependency
backs up a connection pool, the breaker opens, requests fail, an operator
restarts a worker, it recovers. The causal order is only visible once they are
interleaved, which is the whole point of the program. Deliberately included:
six timestamp formats, differing sub-second precision, multi-line stack traces,
3000-character SQL lines, a UTF-16 file with a BOM, and a rotated pair that has
to sort back into one stream. The rate swings over two orders of magnitude and
twice drops to nothing, so the timeline strip has something to show.

`--tail` turns the same script into a live writer that keeps appending, rotating
and truncating, which is how to exercise follow mode (M6) by hand. `--help` for
the options.

This is **not** the test corpus: `tools/gen_corpus.py` writes machine-checkable
ground truth that the suite asserts against, while these files exist to be
looked at.

### 5. Tests and benchmarks

```bash
python tools/gen_corpus.py --out tests/corpus     # corpus + ground truth
python -m pytest                                  # the whole suite
python -m pytest --ignore=tests/ui                # the engine only, no Qt needed
python -m ruff check .                            # lint
python tools/bench.py                             # engine kernels
python tools/bench_ui.py                          # the paint budget, needs a real window
```

The corpus is generated, never committed, so a stale or hand-edited one cannot
make a test pass. The GUI tests skip themselves entirely when Qt is absent,
which is what lets the engine CI job install numpy and pytest and nothing else;
`tests/test_architecture.py` is what stops Qt creeping below the UI layer.

### 6. Build a standalone executable

```powershell
.\packaging\build.ps1             # build, smoke-test, zip -> dist\
.\packaging\build.ps1 -SkipTests  # build and zip only
.\packaging\build.ps1 -Clean      # discard PyInstaller's cache first
```

That is the whole recipe, and the same command as every other project here. It
writes `dist\LogWeave\LogWeave.exe`, `dist\LogWeave-<version>-win64.zip` and its
`.sha256`, after running the frozen exe with `--selfcheck`: the real window,
offscreen, opening a log through the worker path, and checking the icon and
licence texts made it into the bundle. It must run in the **virtualenv that has
PySide6 installed** — PyInstaller bundles whatever Qt it can see.

`build.ps1` is a front door. The work is done by `packaging/build_exe.py`, and any
flag `build.ps1` does not know is passed to it unchanged, so
`.\packaging\build.ps1 --sign --sign-sha1 <thumbprint>` signs a release build.
Its own flags:

| Flag | Effect |
|---|---|
| *(none)* | One folder, `dist/LogWeave/` — `LogWeave.exe` plus `_internal/`. ~139 MB |
| `--onefile` | One self-extracting `dist/LogWeave.exe`. Hand it to someone to double-click |
| `--console` | Keep a console window, so a crash leaves a readable traceback |
| `--clean` | Discard PyInstaller's cache and the previous output first |
| `--zip` | Also write `dist/LogWeave-<version>-win64.zip` beside the build |
| `--dist DIR` | Put the finished build somewhere else |
| `--work DIR` | Scratch directory; defaults to a temp dir, not the repo |
| `--sign` | Authenticode-sign the exe; needs a certificate (below) |
| `--sign-sha1 T` | Certificate in the Windows store, by thumbprint |
| `--sign-pfx F` | PKCS#12 certificate file; password via `LOGWEAVE_SIGN_PASSWORD` |

A release build is `.\packaging\build.ps1 -Clean`.

**One folder is the default, deliberately.** A one-file build unpacks ~100 MB of
Qt into a temp directory on *every* launch, which is seconds before the first
frame — the opposite of what NFR-1 asks of this program. One folder starts
immediately, and it is also the form that keeps the Qt DLLs replaceable, which is
a condition of LGPL compliance (SPEC §16.1).

Three things the script does that a bare `pyinstaller` invocation would not:

- **Prunes Qt.** The app imports `QtCore`, `QtGui` and `QtWidgets` and nothing
  else, so ~40 other PySide6 modules are excluded by name; WebEngine and Qml
  alone are most of an unpruned build. `QtNetwork`, `QtSvg`, `QtOpenGL`,
  `QtDBus` and `QtXml` are *kept* on purpose — they are small, and Qt plugins
  link against them, so dropping one trades a few megabytes for a "failed to
  load plugin" warning at startup.
- **Freezes through `packaging/entry.py`**, not `src/logweave/__main__.py`. The shim
  calls `multiprocessing.freeze_support()` as its first statement, without which
  every indexing worker re-executes the exe and opens a second LogWeave window
  instead of indexing a file; and it imports `logweave.ui.app` absolutely,
  because PyInstaller compiles the entry script as a parentless `__main__` where
  `__main__.py`'s relative import has nothing to resolve against.
- **Fills in the Properties tab.** Version, description and copyright are
  generated from `__version__` into a Windows version resource, and
  `src/logweave/ui/logweave.ico` becomes the exe's icon.

It also **generates the third-party licence manifest** and bundles the licence
texts, which SPEC §16.1 requires: `THIRD-PARTY-LICENSES.txt`, `LGPL-3.0.txt`,
`GPL-3.0.txt`, `LICENSE` and `NOTICE` land beside the exe, and the same files go
inside the bundle where the About dialog reads them. Qt's LGPL text had to be
**vendored** — PySide6's wheels ship only `LicenseRef-Qt-Commercial.txt`, the
commercial *alternative* — and both the LGPL and the GPL it incorporates by
reference are included.

And it **prunes 20 MB of Qt that nothing here loads**: excluding `PySide6.QtQml`
drops the binding, but PyInstaller's PySide6 hook collects `Qt6Qml.dll`,
`Qt6Quick.dll`, `Qt6Pdf.dll` and friends anyway. Each name on that list was
verified by deleting it from a finished build and launching. `opengl32sw.dll`
stays, at 20.6 MB the single largest file: it is Mesa's software OpenGL, Qt's
fallback where there is no usable GL driver — a VM, an RDP session, a server
with basic display drivers, which is where a log viewer gets used.

UPX is off (`--noupx`): compressed sections are a reliable source of antivirus
false positives.

**Signing: the mechanism is built, the signature is not.** `--sign` drives the
Windows SDK's `signtool`, always with an RFC 3161 timestamp — not a flag,
because an untimestamped Authenticode signature stops validating the day the
certificate expires and takes every distributed copy with it — and the build
fails if the result does not verify, since a broken signature reads as
deliberate. **LogWeave has no code-signing certificate**, so released builds are
unsigned, SmartScreen warns about them, and every unsigned build says so. That
is a purchase, not an engineering task.

**NFR-12: warm is the budget, cold is recorded.** `python tools/bench_start.py` times launch to a window that answers `WM_NULL`, measured from outside the process so the interpreter, the Qt import and any one-file unpacking are all inside the clock.

| first launch after a fresh build | before pruning | as shipped |
|---|---|---|
| Bundle | 159 MB | **139 MB** |
| Cold | 2995 ms | **2606 ms** |
| Warm, best of 5 | 836 ms | **824 ms** |
| NFR-12 warm budget | 2000 ms | 2000 ms |

Warm is reproducible to a few milliseconds — 820 ms best of nine, 824 ms median. Cold is not: three builds of the same tree measured 2606, 2924 and 3553 ms, and each is a **floor**, because a script cannot empty the file cache without elevation. That asymmetry is the whole finding.

Pruning 20 MB of Qt bought 389 ms of it. Then the start was decomposed, and that is what closed the question rather than escalating it — measured warm, each in a fresh process:

| on the path to a shown window | warm | movable? |
|---|---|---|
| `import PySide6.QtWidgets` | 246 ms | no — native DLLs plus shiboken |
| `import numpy` | 213 ms | no — `MainWindow` constructs a `Session` |
| LogWeave's own modules, on top | 308 ms | 19.6 ms of it |
| `QApplication()` + `MainWindow()` + `show()` | 95 ms | no — `MainWindow()` is 63 ms |

So the floor is 458 ms warm of Qt and numpy before a line of LogWeave runs, and on the one cold-versus-warm figure for the same import tree (4.7×) that extrapolates to about the entire 2 s. **SPEC §16 named Nuitka as the fallback for a cold miss, and it was declined on this evidence**: it compiles module bodies, which is the 308 ms, against a 600–1500 ms gap — for an MSVC toolchain, build times in tens of minutes, and a rewrite of the licence, prune and signing pipeline.

One tempting fix is worth recording because it looks like a win and is not. `ui/settings.py` wants a single formatting helper, `from ..session import timefmt`, and `session/__init__.py` eagerly imports `bookmarks`, which imports numpy. Making that lazy is correct hygiene and buys **nothing**: `timefmt` imports `index.civil`, and `civil` imports numpy too. It changes which line pulls numpy, not whether it is pulled.

The lesson is about budgets rather than start-up. A 2 s figure was written before any code existed, and what made it unreachable was not the implementation but the decision to build on Qt and numpy — which is the right decision. A budget that no choice inside the application can move is the wrong thing to gate a build on, so NFR-12 now gates on warm start and reports cold.

If `--clean` reports it *could not delete the previous build*, the build carries
on anyway and overwrites what it can. This tree lives under OneDrive, and a sync
client, a virus scanner, an open Explorer window or a still-running LogWeave
keeps a handle on the old `dist/LogWeave`; Windows then refuses to remove the
directory even once its files are gone. The script retries with a backoff, and
`--dist` to somewhere unsynced is the fix if it repeats.

---

## Layout

```
docs/          PRD, SPEC, BACKLOG, JOURNAL, PERFORMANCE, DEVELOPING; releases/, perf/
packaging/
  build.ps1      the build command: build, smoke-test, zip
  build_exe.py   PyInstaller, Qt pruning, licences, signing
  entry.py       the frozen entry point (freeze_support first)
  README.txt     the read-me that ships in the zip
src/logweave/
  tomlwrite.py   TOML scalars, escaped by hand: `tomllib` only reads
  source/      layer 1: bytes in, however they are stored
    base.py          the LogSource contract everything else codes against
    winfile.py       CreateFileW with FILE_SHARE_DELETE; the SPEC 7.1.1 ladder
    encoding.py      BOM / UTF-16 / UTF-8 / ANSI detection, decode on demand
    file.py          local and UNC files, mmap or buffered
    poller.py        one stat-polling thread for every file being followed
    gzipped.py       .gz decompressed once into the cache (D12)
  index/       layer 2: bytes to timestamps, headless and Qt-free
    layouts.py       the 15-format catalogue and the layout model
    detect.py        sampled detection, layout synthesis, oracle cross-check
    extract.py       the one vectorised kernel, plus the scalar oracle
    civil.py         calendar arithmetic and local-zone conversion
    severity.py      severity classification, fast path and fallback
    lines.py         line splitting and entry grouping
    indexer.py       chunked build and rollover inference
    fileindex.py     the four parallel arrays, 21 bytes an entry
    histogram.py     the density histogram both overview strips are drawn from
    sidecar.py       the on-disk index cache: format, validation, LRU sweep
    cached.py        hit / append / miss -- indexing only what is not cached
    layoutio.py      the proven layout, serialised so an append can reuse it
    appending.py     indexing an appended region, without splitting its last line
  merge/       layer 3: k-way merge over the indexes, Qt-free
    mergeindex.py    checkpointed cursors, block cache, random access by row
    selection.py     a filter's passing set: one byte a row, O(1) rank
  session/     layer 4: what the UI asks for, still Qt-free
    session.py       open files, rebuild the merge, hand out decoded rows
    prepare.py       warm the cache in worker processes, before opening
    rowformat.py     copy and export formatting, with attribution (D9)
    palette.py       severity ramp and source-lane colours
    overview.py      the two strips as data, rendered to pixels without Qt
    aliasing.py      shortest distinguishing source names, for the column and copy
    follow.py        the follow engine: append, rotate, truncate, go stale
    marks.py         where a marked rule's hits are, as merged timestamps
    scan.py          the byte-scan kernels a mark, a find and a filter share
    find.py          FR-44's search; hits as (source, entry), rows derived
    filters.py       FR-45's two tiers, and the strips' filtered histograms
    nav.py           next error, next line of this file, and "+5m"
    export.py        FR-47, as a generator so the UI thread can drive it
  highlight/   layer 5 by number, Qt-free by rule: the rules, not the colours
    rules.py         HighlightRule, Ruleset, the one-pass compiled scanner
    builtins.py      the shipped rulesets: severity, shapes, syslog, and yours
    toml_io.py       import and export a rule set as reviewable TOML
    store.py         your rules as text, read back without trusting a byte
  ui/          layer 5: the only layer allowed to import Qt
    mergedview.py    QAbstractScrollArea, custom paint, int64 row space
    strips.py        the minimap and timeline widgets: one blit and the mouse
    mainwindow.py    drag-and-drop, source dock, menus, status reporting
    indexing.py      the worker thread that keeps the window answering
    followui.py      the thread hop, and the "N new lines below" counter
    settings.py      the view preferences that outlive the window
    settingsdialog.py  the settings window: appearance, and the rule list
    ruledialog.py    one rule's form, validated while you type
    markscan.py      the mark scan on a worker thread, superseded not queued
    findbar.py       the find strip: a box, two toggles, and the count
    filterbar.py     the filter strip, and what it is keeping out of the view
    findscan.py      the find and tier-2 filter scans, off the UI thread
    gotodialog.py    "go to timestamp", over nav.parse_time
    exportdialog.py  the export form, and the timer that writes the file
    theme.py         fonts, chrome colours, stylesheet
    app.py           QApplication entry point
    selfcheck.py     --selfcheck, the packaging smoke test
tools/
  gen_corpus.py      corpus + ground truth generator, with ground truth
  make_test_logs.py  realistic logs to try the GUI on; --tail keeps writing them
  bench.py           benchmark harness and regression gate (no Qt, by test)
  bench_ui.py        the paint budget; the one tool that needs Qt
  _prototypes.py     M0 kernels kept only as reference rows in the gate
  bench_baseline.json
tests/
  conftest.py        corpus fixture and an in-memory LogSource stub
  test_corpus.py     the ground truth is internally consistent
  test_prototypes.py the M0 kernels match the ground truth
  test_architecture.py  SPEC §1: engine layers stay Qt-free
  unit/              the shipped engine modules, against ground truth
  ui/                the Qt shell; skipped entirely when Qt is absent
    conftest.py      points QSettings at a temp file, never the real store
.github/workflows/ci.yml
```

### The corpus

`tools/gen_corpus.py` writes log files *together with their exact ground truth* —
every entry's `wall_us`, its 1-based line number in its own file, its byte offset,
its severity class, and for a scenario the exact expected merged order. Nothing
downstream is ever checked against itself.

Three scenarios, ~1.4MB, generated in under a second:

- **basic** — three files over one overlapping window, with a merged-order manifest
- **formats** — one file per supported timestamp format (15 of them)
- **edge** — empty file, no timestamps, leading banner, unterminated final line, a
  1MB single line, out-of-order and duplicate timestamps, New Year and midnight
  rollover, mixed CRLF/LF/lone-CR, UTF-8/BOM/UTF-16LE/CP1252/invalid bytes, CSV
  with a quoted newline, JSONL with varying key order, and a file whose severity
  word sits at a varying offset

Plus performance tiers from 1KB to 10GB, generated on demand with sampled truth.

---

# pythonLogWeave

**Merge many log files into one time-ordered, live-following, syntax-highlighted view.**

Drop five log files on the window and immediately see what happened, in order, as
it happens. A Windows-first desktop app that works out each file's timestamp
format automatically, interleaves every entry in true chronological order, follows
the files as they grow, and stays responsive from kilobytes to multiple gigabytes.

Inspired by [logmerger](https://github.com/ptmcg/logmerger) (whose timestamp-format
catalogue it builds on), [BareTail](https://www.baremetalsoft.com/baretail/), and
Notepad++ DocMonitor — combining what each does well: correct timestamp
interleaving, a real follow-tail engine, and a GUI that does not fall over on large
files.

> **Status: M8a complete, M9 all but done.** Merging, following, highlighting,
> both overview strips, search, filters, copy, export, profiles and bookmarks
> all work; rule sets import and export as reviewable TOML, which completes the
> last feature owed before v1.0; and [`tools/build_exe.py`](tools/build_exe.py)
> freezes a standalone Windows exe with its third-party licence manifest and an
> About dialog.
> **Code signing is deferred to 1.1**: the mechanism is there, the certificate
> is not — that is a purchase, not a task — so v1.0 builds are unsigned and
> SmartScreen warns about them. **NFR-12 was measured,
> decomposed, and then split**: warm start is met at 824 ms and is the budget
> now; cold start is recorded rather than budgeted, at 2.6–3.6 s, because Qt
> and numpy alone account for roughly the whole original 2 s and nothing in
> the application's control moves it. Recorded in
> [`docs/BACKLOG.md`](docs/BACKLOG.md).
>
> M9 also found an **access violation that predates it** — measured at the
> previous commit, and intermittent enough to have survived a green suite: the
> window released objects — a thread, then a worker — that a live thread was
> still using. Three causes, all fixed, and the investigation is written up because
> most of it was spent reading the wrong thread's stack. See
> [Roadmap](#roadmap) and [M9](#m9--what-it-delivers-and-what-it-found).

- [`docs/PRD.md`](docs/PRD.md) — product requirements: goals, 55 functional
  requirements, performance budgets, decisions, risks
- [`docs/SPEC.md`](docs/SPEC.md) — technical specification: architecture, data
  structures, algorithms, milestones

---

## First-time repository setup

Not yet a git repository. These are the commands to run; **run them yourself** —
nothing in this project commits or pushes on your behalf.

```bash
git init
git add .
git commit -m "M0: PRD, spec, corpus generator, benchmark harness, CI"
git branch -M main
git remote add origin https://github.com/moomindc/pythonLogWeave.git
git push -u origin main
```

<details>
<summary>The original GitHub snippet, for reference</summary>

```bash
echo "# pythonLogWeave" >> README.md
git init
git add README.md
git commit -m "first commit"
git branch -M main
git remote add origin https://github.com/moomindc/pythonLogWeave.git
git push -u origin main
```

The first two lines differ above: this README already exists with real content, so
there is nothing to `echo`, and `git add .` stages the whole M0 deliverable rather
than the README alone.
</details>

---

## Quickstart

Requires Python 3.12 or newer.

### 1. Create a virtual environment

**Windows (PowerShell)**

```powershell
cd path\to\pythonLogWeave
py -3.13 -m venv .venv
py -m venv .venv
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\Activate
python -m pip install --upgrade pip
```

If PowerShell refuses to run the activate script, allow it for your user once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`. Or use
`.\.venv\Scripts\activate.bat` from `cmd`, which needs no policy change.

**Linux / macOS**

```bash
cd path/to/pythonLogWeave
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

### 2. Install dependencies

```bash
python -m pip install -r requirements-dev.txt    # app + tests + lint
```

| File | Installs | For |
|---|---|---|
| `requirements.txt` | numpy, PySide6 | running the GUI |
| `requirements-dev.txt` | the above, plus pytest and ruff | working on it |
| `python -m pip install "numpy>=2.0"` | numpy alone | the engine, headless, no Qt |

That last row is not a curiosity. Layers 1–4 never import Qt (SPEC §1), a CI job
installs no Qt to prove it, and the whole engine is usable from a script or a
notebook with NumPy as its only dependency.

`pyproject.toml` remains the source of truth; the requirements files exist so a
checkout you are editing works without installing the package. To install it as
a package instead: `python -m pip install -e ".[gui,dev]"`, which also puts a
`logweave` command on your PATH.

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
python -m pytest                                  # the suite: 1567 tests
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

```bash
python -m pip install -e ".[build]"      # once: adds PyInstaller
python tools/build_exe.py                # -> dist/LogWeave/LogWeave.exe
```

That is the whole recipe. It must run in the **virtualenv that has PySide6
installed** — PyInstaller bundles whatever Qt it can see, so a build from a bare
system Python fails at analysis time rather than producing a broken exe.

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

A release build is `python tools/build_exe.py --clean --zip`.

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
- **Freezes through `tools/exe_entry.py`**, not `logweave/__main__.py`. The shim
  calls `multiprocessing.freeze_support()` as its first statement, without which
  every indexing worker re-executes the exe and opens a second LogWeave window
  instead of indexing a file; and it imports `logweave.ui.app` absolutely,
  because PyInstaller compiles the entry script as a parentless `__main__` where
  `__main__.py`'s relative import has nothing to resolve against.
- **Fills in the Properties tab.** Version, description and copyright are
  generated from `__version__` into a Windows version resource, and
  `logweave/ui/logweave.ico` becomes the exe's icon.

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

### Using the GUI

Drag one or more files onto the window, or a folder to open the logs inside it.
A named file is always opened as named; a folder is filtered to things that look
like logs, one level deep.

| | |
|---|---|
| Left dock | Each source with its lane colour, entry count and detected format. Untick one to hide its rows without closing the file; hover for the encoding and detection confidence |
| Right gutter | One lane per source, so you can see at a glance which file a run of rows came from |
| Left edge | A severity bar, so errors are findable without reading the level word |
| Ctrl+C | Copy the selected rows with `app.log:1` attribution |
| Ctrl+Shift+C | Copy the same rows verbatim — no attribution, no timestamp column |
| Edit ▸ Copy As | The same rows as a Markdown table, CSV, or exactly as displayed |
| Ctrl+A | Select all (a copy past 200 000 rows is refused rather than truncated) |
| Ctrl+E | Export the view, or just the selection, to a file — see below |
| Ctrl+F | Find as you type: literal or regex, hits marked in the view and on both strips — see below |
| F3 / Shift+F3 | Next / previous match |
| Ctrl+Shift+L | Filter: severity, source, time window, contains, does not contain — see below |
| Ctrl+Shift+K | Clear the filter |
| Ctrl+G | Go to a timestamp — a whole time, a time of day, or `+5m` from here |
| F8 / Shift+F8 | Next / previous ERROR or worse (Ctrl+F8 for WARNING or worse) |
| Alt+Down / Alt+Up | Next / previous row from the file the cursor is on |
| Ctrl+T | Hide the timestamp column — see below |
| View ▸ Timestamps | Clock time, elapsed from a zero point, or the gap since the previous row — see below |
| Ctrl+Shift+Z | Make this row the zero point for elapsed time |
| Ctrl+F2 | Bookmark this row, or clear its bookmark — see below |
| F2 / Shift+F2 | Next / previous bookmark |
| Ctrl+M / Ctrl+L | Collapse the minimap / the timeline — see below |
| Ctrl+Shift+F | Follow new lines: watch every open file and keep the view at the end — see below |
| Ctrl++ / Ctrl+- / Ctrl+0 | Text size, also Ctrl+wheel; remembered between runs |
| Arrows, PgUp/PgDn, Home/End | Move; hold Shift to extend the selection |
| Scrollbar at the bottom | Scrolls the message only; the line number, timestamp, alias and lanes stay put |
| View ▸ Source Alias Column | The short name of each row's file, as words rather than a colour |
| View ▸ Line Number Column | Each entry's line number *within its own file*, in a gutter on the left |
| View ▸ Lane Width | 1–12px per lane, 4 by default. One pixel keeps the cue and gives the room back to the message |
| Right edge | Two overview strips: the minimap, then the timeline. Click or drag either to go there — see below |
| Ctrl+, | Settings: text size, columns, strips, and your own highlight rules — see below |
| View ▸ Highlighting | Which rule sets are in force, plus **Edit Rules** — see below |
| Right-click a dock row | Follow that one file, or stop — independently of the others |
| Double-click a dock row | Rename that source; clear the name to go back to the default |
| Ctrl+Shift+O | Open a profile: a saved session, with its files, names, colours, filter and bookmarks — see below |
| Ctrl+S / Ctrl+Shift+S | Save this session as a profile / save it as a new one |
| File ▸ Recent Logs / Recent Profiles | The last ten of each, checked against the disk before they are offered |
| File ▸ Clear Index Cache | Delete the saved indexes — see below |

**The index cache.** The first open of a large log has to read all of it; after
that the index is saved beside the cache and reopening the same file costs about
7 ms however big it is. A file that has merely *grown* since — a production log
you keep coming back to — only has its new tail read. Nothing is reused unless
the file's head still hashes the same, so a rotated log is re-indexed rather
than mis-read.

The saved indexes cost about 21 bytes an entry, plus a few megabytes for the
overview histogram the two strips are drawn from, and live in
`%LOCALAPPDATA%\LogWeave\index` (`$XDG_CACHE_HOME/logweave/index` on Linux,
`~/Library/Caches/LogWeave/index` on macOS) — never beside the log, which is
often read-only or on a share. They are capped and swept oldest-used-first, and
**File ▸ Clear Index Cache** deletes them and reports what it freed. Files
already open keep working.

Indexing happens in worker processes while the window stays usable, with
progress and a Cancel in the status bar. Cancelling keeps whatever had already
finished — those files are in the cache, so they cost nothing to open.

**Copying.** Two modes, because they are wanted for different things. **Ctrl+C**
carries the file and line each row came from — `app.log:1`, `SOA.log:7` — which
is the whole reason to merge files in the first place, and is evidence when it is
pasted into a ticket. **Ctrl+Shift+C** gives the lines exactly as they appear in
their own files, which is what you want when pasting into a parser, a diff, or a
search box that would choke on the prefix. The attribution names the *file*, not
the alias, so a renamed source is still cited by something a colleague can find.

**Finding (Ctrl+F).** A bar under the view, not a dialog, because a find over a
log is something you steer: type three characters, look at the count, add two
more, step through what is left. Matches are marked in amber in the view and in
their own column on both overview strips, so a term's distribution across the
whole stream is visible before you have stepped through any of it; the hit you
are standing on is brighter. **Aa** matches case, **.\*** switches to regex, and
an unfinished scan says so — the count grows as it reads, and a 10 GB set is
usable from the first partial result. A hit in a file you have unticked, or on a
row the filter removed, is counted separately: `12 (6 hidden)`, because "of 18"
has to mean eighteen places the view can take you.

**Filtering (Ctrl+Shift+L).** Pick severities, pick sources, drag a time range on
the timeline, type what a line must or must not contain. Everything composes, and
nothing is re-indexed: clearing a filter is instant because the unfiltered merge
was kept, not rebuilt. Severity, source and time-window filters apply in the same
turn as the click; a text filter reads bytes in the background and fills in as it
goes. Both overview strips redraw for the filter too, so they never advertise
rows the view will not show.

The count is on screen the whole time it is in force — in the bar and again in
the status bar — because a filtered view is the one state this application could
mislead you badly in: every row on screen is true, and the absence of the row you
are looking for is not. Closing the bar drops the filter with it, for the same
reason.

**Exporting (Ctrl+E).** The whole view or just the selection, as annotated text,
exactly-as-displayed text, verbatim lines, a Markdown table, CSV, or your own
template. The format follows the extension you type until you override it.
Filters apply, the file is written in batches so a 41-million-row view is fine,
and the window stays usable with a progress bar and a Stop while it goes. A
stopped export leaves what it had already written where it is.

**Text size.** Ctrl+wheel, Ctrl+plus and Ctrl+minus between 6 and 32 point, and
the size is remembered — set it once when you move the window to a different
monitor, not once a session. Ctrl+0 returns to the shipped 10pt. Zooming keeps
the row you were reading at the top of the window rather than the scroll
position, because fewer rows fit at a larger size.

A highlight rule may ask for bold or italic, and LogWeave uses the face **only
if it does not change the character advance**. Spans are positioned
arithmetically from one glyph width — the single reason painting is independent
of line length — so a bold face a fraction wider would displace every span after
the first by a growing fraction of a character. Most monospace families keep the
advance; the ones that do not get the colour and no weight.

**Highlighting.** Three rule sets ship. *Severity* colours the level words —
**from WARNING up**, and no further down: a healthy service writes almost
nothing but INFO, so colouring that class too would colour every row, which is
the same as colouring none. The same floor applies to the severity mark in the
gutter and to the minimap's bands, so all three agree. The quiet classes are
still *classified*, so the severity filter, the jump-to-next-error keys and the
band proportions on the strips are unchanged; what stops is the paint. *Shapes* picks out the
things a stack trace is made of — the exception class name, Java and Python
frames, `Caused by:` — as spans inside the line rather than colouring the
whole row. *Syslog* reads `<0>`–`<4>` priorities, emergency through warning,
for the same reason the severity set stops there, and is off by default because
that prefix is rare outside a raw capture and a rule that never fires still
costs a branch in the one regex every row is scanned with. Which sets are on is
remembered.

All the enabled rules compile into **one** alternation regex, so a row is
scanned once however many rules there are, and the result is memoised by the
row's text. Colouring an ordinary file is lost in the run-to-run noise; a file
that is all stack traces, six highlighted spans to a row, costs about 3 ms a
frame (see M4 below).

**The two overview strips.** On the right, outside the scrollbar, and both on
by default. They look similar and answer opposite questions.

The **minimap** is the inner one, and its axis is *rows*: every pixel covers
the same share of the merged stream, so it is a scrollbar you can read. Drag it
and you move linearly through the log; the lighter box on it is where the
viewport currently is.

The **timeline** is the outer one, and its axis is *wall-clock time* across the
whole merged span. An idle hour is an inch of blank strip; a burst is a dense
band. That is the thing the minimap physically cannot show — a row axis has no
rows in a gap with which to draw the gap. The bright line on it is where you
are. It seeks but deliberately does not drive the scrollbar, because a drag
down the timeline advances through rows at wildly uneven rates and a scrollbar
that behaved that way would be broken rather than informative.

They are drawn from the same counts, so the second one costs nothing to keep,
but they are deliberately drawn *differently* — when both showed stacked
severity bands they were hard to tell apart at a glance, which defeats the point
of having two.

The minimap is a **full-width colour map of severity**: every pixel is a bar
across the whole strip, divided by what is in it, **drawn worst first from the
left**. CRITICAL starts at the left edge, then ERROR, then WARNING, down to the
ordinary traffic that fills out the right.

Only those three are coloured. Everything below WARNING — unclassified rows,
TRACE, DEBUG, INFO, NOTICE — is drawn in one dim grey just above the
background, because between them they are nearly every row of nearly every log:
a saturated blue INFO band floods the strip and leaves the colours that matter
as a fringe, which is the same mistake as colouring every row of the text. The
proportions are untouched — every class is still counted separately, so the
bands are the widths they always were and a severity filter still sees all
eight — and one grey rather than five dim shades because four greys are not
distinguishable at two pixels a row.

That order matters, and getting it wrong is what the first version did. Drawn
the other way — ascending by class — the dim "no level word" band took the left
edge, which in most real logs is most of the strip, and the colours worth
scanning for were squeezed against the right at an *x* that shifted from pixel
row to pixel row as the unclassified share moved. It read as right-justified,
and you had to follow a ragged edge across sixty-four pixels to see whether
anything was wrong. Worst-first means a mark is always in the same column, the
leftmost pixel always agrees with what the tooltip says is the worst thing
there, and the band that gets clipped by the viewport box is the one that was
telling you least.

**A class with any entries at all is given at least two pixels**, taken from the
widest quieter class beside it: one ERROR among ten thousand INFO lines is a
hundredth of a pixel by proportion, and finding that one line is the entire
reason to look at an overview.

The timeline is a **left-justified monochrome bar chart of volume**: bar length
is entries in that slice of time, scaled against the busiest slice, with no
colour at all. It answers "when was this thing busy", which is a question about
quantity, and severity on it was competing with the minimap for the same glance.

Hover either strip for the time, the row and what is in that pixel. Ctrl+M and
Ctrl+L collapse them independently, and the choice is remembered.

**Your own rules can be marked on both strips.** A highlight rule set to
*view + strips* gets a three-pixel column down the right-hand edge of each strip,
in its own colour, with a mark at every pixel row holding a hit — so you can see
where in a whole day's logs your timeouts actually are, and click straight to
them. The bands are drawn narrower to make room rather than being painted over,
because the left edge is where the severity colours now live.

It is per rule and off by default, and that is a cost decision rather than a
tidiness one — see the settings section below.

**Settings (Ctrl+,).** `Edit ▸ Settings` has two tabs. *Appearance* gathers what
the View menu already had — text size, lane width, which columns show, which
strips show — in one place; the menu items stay, because a menu is the right
control for something you flip while reading and a dialog is the right control
for something you sit down and set up.

*Highlighting* is the second tab and is where the rules live. The three shipped
sets (severity words, exception and stack-trace shapes, syslog priorities) have a
switch each. Below them is your own list: **Add** opens a form with the pattern
(literal or regular expression), match case, whole words only, whether to colour
the whole line or just the matched text, foreground and background colours, bold,
italic, and a priority for when two rules want the same text. The form validates
while you type and will not let you save a rule that cannot compile — a rule you
could see in the list but that never fired would be the worst of both.

The last field on that form is **where the colour appears**:

- **The log view only** — the default, and free. Painting a rule costs one branch
  of one regex over the forty-eight rows on screen.
- **The log view, and mark hits on the minimap and timeline** — answers "where in
  the whole file", which means reading every byte of every open file. It runs in
  the background with a progress readout and you keep scrolling while it does.

It is a switch per rule rather than one for the lot because of a measurement.
Python's `re` has no DFA, so an alternation is tried branch by branch at every
position and the cost of a scan rises with the number of rules in it: one
case-insensitive literal runs at **40.7 MB/s**, five rules in one alternation at
**3.8 MB/s**, and the whole shipped ruleset — thirty branches — at **0.39 MB/s**,
which is **166 seconds** on a 64 MB set. Marking everything is not a feature
anybody would wait for. Marking the two or three patterns you are actually
hunting for is a second and a half. (It is also why the scan runs one rule at a
time instead of compiling them together, which is 2.2× faster for the same work
and the exact opposite of the right answer for painting.)

Your rules are remembered between runs, globally rather than per profile: a rule
for finding timeouts is about you, so opening a colleague's profile should not
take their colours with it — or lose yours.

**Follow mode (Ctrl+Shift+F).** Every open file is watched, appended lines appear in
the merged view in their correct place, and the view stays at the end. Scroll
up and auto-scroll pauses — ingestion does not — and the status bar counts what
has arrived since: press that counter, or `End`, to go back to the tail.
Scrolling back down to the bottom resumes on its own, except while you are in
the middle of a selection.

Right-click a source in the dock to follow or unfollow that one file. A file
being followed has a green dot; one that has gone stale has a ⊘ and turns
brown — it stays in the list and stays readable, it has just stopped changing.

Rotation and truncation are handled while you watch. A rotated file is frozen
where it is, renamed `name (rotated)`, and the new file opens beside it keeping
the original name — both stay in the view, and the whole stream still reads in
order. A file truncated in place is re-read from the start and the status bar
says so; its old contents are genuinely gone from the disk, and the one way to
have kept them would break the writer's own rotation, so it is not done.

**The line-number gutter.** Each entry's line number *within its own file*,
not its position in the merged view — which is a number about the viewer rather
than about the log. It sits on the left, before the timestamp, where an editor
gutter and `grep -n` put it. Right-aligned, so six figures line up with three
and the column reads as numbers. The value is always in the index and always
goes out with an annotated copy, so turning the column on reveals it rather than
enabling it.

**Which file a row came from.** Three answers, in increasing width. The lanes on
the right are a colour. **View ▸ Source Alias Column** adds the short name as
words, which is the one that survives a screenshot printed in grey. The alias
itself is the shortest *distinguishing* part of the path: one file is `app`, but
open `prod/service.log` beside `staging/service.log` and both grow a directory,
because `service` would tell you nothing. Double-click a dock row to rename a
source; a name you type is never recomputed when another file arrives.

**The timestamp column.** LogWeave shows the timestamp it parsed in its own
column, in grey, and greyer still when it had to infer the value rather than
read it. Because that column is already showing the time, a timestamp that
*led* the line is trimmed off the front of the message instead of being printed
twice. A timestamp *inside* the line — an access log, where the first field is
the client address — is left exactly where it is.

Ctrl+T hides the column, which is worth doing when every line carries its own
timestamp anyway. Hiding it also stops the trimming, so the time never
disappears from the row entirely: you are choosing which copy to keep, not
whether to have one.

**What the column shows is configurable, in three modes.** `View ▸ Timestamps`
switches between them while you read; the pattern each uses is in
`Edit ▸ Settings ▸ Appearance`, because a format is something you set up once
and a mode is something you flip mid-investigation.

- **Clock time** — the parsed timestamp, in a `strftime` pattern you choose.
  Eight presets, from the full date down to `%H:%M:%S`, and a box to type your
  own. `%L` is milliseconds, which C's `strftime` has no directive for although
  nearly every logging framework emits them.
- **Elapsed** — `+00:04:12.318` from a zero point. **Ctrl+Shift+Z** makes the
  row you are on the zero, which is how you answer "how long after the deploy
  did this start".
- **Delta** — the gap since the row above. This is the mode that pays for the
  other two: a forty-second stall between two lines is invisible in clock time
  and unmissable as a number in its own column.

The relative columns are sized from the span of what is open and blank their
unused leading groups rather than zero-filling, so `4.512` and `1:02:33.004`
line up and a long gap stands out by how far left it starts. The absolute time
of the current row stays in the status bar in both relative modes, because
"twelve seconds after the zero" is not a thing you can paste into a ticket. The
zero point itself is deliberately not remembered between runs: it is a row in
the log that was open, not a preference.

**Bookmarks.** **Ctrl+F2** marks the row you are on, **F2** and **Shift+F2**
step to the next and previous, and **Ctrl+Shift+F2** clears them all. A count
sits in the status bar and every mark gets a violet tick in its own column on
both overview strips — the same mechanism a highlight rule's marks and the
find's hits use, so three kinds of mark are three columns rather than three
behaviours.

Stepping does not wrap. A reader walking down a set of marks needs to be told
they have reached the last one, not quietly returned to the first.

A bookmark is held against the file and entry it was put on, never the row
number, because a row number is derived from what is open and what is filtered —
open another file and every row below the first entry of it moves. Saved into a
profile it becomes the source's name, the timestamp *and* the line number: a log
that writes four lines in the same millisecond is ordinary, and a timestamp
alone would come back on the first of them.

**Profiles (Ctrl+Shift+O, Ctrl+S).** A profile is one TOML file that says how
to open a set of logs: which files, what to call them, which colours, which
format and encoding overrides, each file's ± clock offset and follow state, the
filter in force, your bookmarks, the timestamp mode, which columns and strips
show, and the highlight rules this investigation needs. Opening one closes
what is open first, because a profile is a session rather than an import.

It is a file you can read, diff and commit, and that is the point — a profile
is how a team shares "these are the eight logs you need to look at, and here is
what we have learnt to look for in them". Windows paths are written in TOML's
literal strings, so they are not doubled.

**A source can be a glob**, and that is the feature profiles exist for:
`C:/Acme/logs/gateway-*.log` is not a list of files, it is a question asked
again every time the profile opens, and the answer is different on Tuesday.
A glob can take all its matches, the newest *N*, or only those written within a
window (`within = "7d"`).

**An open that could not do all of it says so, and opens the rest.** A missing
file, a glob that matched nothing, a relative path — each is reported in one
strip across the top of the view with a **Retry**, and never in a modal: a
profile written for a rotating set of logs legitimately has an unmatched glob
most mornings, and the session that opened around it is perfectly usable. Retry
re-resolves and adds whatever has appeared since to the session you are already
reading, rather than rebuilding it and losing where you had got to.

Saving over a profile you have hand-edited loses the comments you put in it, and
the status bar says how many lines went. The profile's own filters stay on
`Search ▸ Saved Filters`, so a profile can carry the four views a team always
looks at.

**Your own highlight rules are not touched by opening someone else's profile.**
The profile's rules are merged by name with yours for as long as that window is
open, the profile's version winning where both have a rule of the same name, and
nothing is written back to your own list.

**Recent lists, and double-click (FR-53, FR-54).** `File ▸ Recent Logs` and
`File ▸ Recent Profiles` are two lists of ten rather than one, because reopening
a profile and glancing at a single log are different errands and mixing them
puts the one you want behind nine of the other. Both are checked against the
disk as the menu opens, so nothing is offered that has gone.

A tick in `Edit ▸ Settings ▸ Session` makes `.lwprofile` files open in LogWeave
when double-clicked. It writes one key under `HKEY_CURRENT_USER`, so it needs no
administrator rights and changes nothing for other accounts, and unticking
removes it again. Nothing is claimed on first run. The same page has *Reopen the
most recent profile* on start, off by default — opening yesterday's logs because
LogWeave was once pointed at them is a slow start nobody asked for — and
anything named on the command line wins over it.

Larger corpora, generated on demand and never committed:

```bash
python tools/gen_corpus.py --out tests/corpus --perf 1mb,100mb
python tools/gen_corpus.py --out D:/big --perf 1gb --only perf --perf-multi
python tools/bench.py --file tests/corpus/perf-100mb/single.log
```

Performance gate, and updating the committed baseline:

```bash
python tools/bench.py --gate                      # fails on regression
python tools/bench.py --update-baseline           # after an intentional change
```

---

## Performance on hundreds of megabytes, and on gigabytes

Everything below is **measured end to end on one set**, through the same
`Session` the window paints from — not projected from the kernel throughputs in
[`docs/SPEC.md` §14.1](docs/SPEC.md). The kernels and the whole are different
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
work now has one: [`docs/BACKLOG.md`](docs/BACKLOG.md), the ordered plan to
v1.0 across all three documents.

---

## Roadmap

Milestones are defined in [`docs/SPEC.md` §17](docs/SPEC.md). This table is the
living record — updated as each lands.

| M | Deliverable | Status |
|---|---|---|
| **M0** | Corpus generator, benchmark harness, CI on Windows + Linux | ✅ **done** |
| **M1** | Format detection, vectorised extraction, `FileIndex`, headless — plus the whole source layer | ✅ **done** |
| **M2a** | Checkpointed `MergeIndex` with a block cache | ✅ **done** |
| **M3** | Qt shell: merged view, scrolling, drag-and-drop | ✅ **done** |
| **M2b** | Sidecar cache, parallel indexer, indexing off the UI thread | ✅ **done** |
| **M4** | Highlighting, severity classes, source lanes, aliases, text size, copy with and without attribution | ✅ **done** |
| **M5** | Minimap and timeline strips | ✅ **done** |
| **M6** | Follow engine; rotation matrix green | ✅ **done** |
| **M6a** | Settings screen, the highlight-rule editor, rule marks on both strips | ✅ **done** |
| **M7** | Search, filters, selection, copy, export, navigation keys | ✅ **done** |
| **M8** | Profiles, bookmarks, configurable timestamps, file association, recent lists | ✅ **done** |
| **M8a** | Multi-line entries painted in full, the per-source offset dialog, the minimap as a map of the text | ✅ **done** |
| **M9** | Packaging, signing, cold-start tuning, the TOML rule-set import/export — **v1.0** | ✅ parallel checkpoints, the licence manifest, About, rule-set I/O, and NFR-12 measured, decomposed and split into a met warm budget plus a recorded cold figure (Nuitka declined on the evidence). **Authenticode signing is deferred to 1.1** — the mechanism is built, the certificate is a purchase — so v1.0 ships unsigned and says so |

Then: phase 2 Windows Event Log, phase 3 syslog listener.

The remaining work is no longer shaped like a milestone — it is a defect in
shipped code, a ship gate, and a set of measured breaches that breach nothing
anyone is hitting today. [`docs/BACKLOG.md`](docs/BACKLOG.md) is the ordered
plan of record across all three documents.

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

All three are now in [`docs/SPEC.md`](docs/SPEC.md) with the measurements attached.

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

Measured throughput is in [`docs/SPEC.md` §14.1](docs/SPEC.md). The gate now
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

Full numbers in [`docs/SPEC.md` §14.1b](docs/SPEC.md).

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
[`docs/BACKLOG.md`](docs/BACKLOG.md) under *Harness debt*.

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
[`highlight/store.py`](logweave/highlight/store.py), because three stores that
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

## Layout

```
docs/          PRD.md, SPEC.md
requirements.txt      numpy + PySide6, to run it
requirements-dev.txt  the above + pytest + ruff, to work on it
logweave/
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

## Design decisions worth knowing

Full rationale in [`docs/PRD.md` §5](docs/PRD.md); the ones that most shape the code:

- **PySide6, not PyQt6** — LGPL, so it can ship in a closed binary.
- **No Qt below the UI layer.** Enforced by `tests/test_architecture.py` and by a
  CI job that installs no Qt at all. Keeps the engine headlessly testable and keeps
  Qt out of the indexing worker processes.
- **Naive local time only.** Simple and fast; the accepted cost is that logs from
  different timezones interleave wrongly, mitigated by a per-file ± skew offset.
- **The merge order is never materialised** — checkpointed cursors instead.
- **Copy and export attribute every row** to its source file and original line
  number (`app.log:1`, `SOA.log:7`).
- **Windows files are opened with `FILE_SHARE_DELETE`**, which Python's `open()`
  does not request — without it, merely following a log would break the writing
  application's own log rotation.

---

## Licence

MIT — see [`LICENSE`](LICENSE). [`NOTICE`](NOTICE) credits logmerger (MIT) for the
timestamp-format catalogue and records Qt's LGPL terms.

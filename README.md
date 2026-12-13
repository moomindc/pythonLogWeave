# LogWeave

**Merge many log files into one time-ordered, live-following, syntax-highlighted view.**

Drop five log files on the window and immediately see what happened, in order,
as it happens. A Windows-first desktop app that works out each file's timestamp
format automatically, interleaves every entry in true chronological order,
follows the files as they grow, and stays responsive from kilobytes to multiple
gigabytes.

It also reads the **Windows Event Log** — a saved `.evtx` or a live
channel — and weaves those entries in beside your text logs.

Inspired by [logmerger](https://github.com/ptmcg/logmerger) (whose timestamp-format
catalogue it builds on), [BareTail](https://www.baremetalsoft.com/baretail/), and
Notepad++ DocMonitor — combining what each does well: correct timestamp
interleaving, a real follow-tail engine, and a GUI that does not fall over on
large files.

---

## Status

**v1.0 is complete** (M0–M9, 2026-11-26) and **phase 2 is four milestones in**.
1,716 tests, green on Windows and Linux.

### What works

| Area | State |
|---|---|
| Merging many files in true timestamp order, format detected per file | ✅ |
| Live follow, with rotation and truncation handled | ✅ |
| Syntax highlighting, severity colouring, source lanes and aliases | ✅ |
| Minimap and timeline strips | ✅ |
| Search, filters, selection, copy with and without attribution, export | ✅ |
| Profiles, bookmarks, configurable timestamps, file association, recent lists | ✅ |
| Multi-line entries painted in full; per-source time offsets | ✅ |
| Gzipped logs (`.gz`) opened transparently | ✅ |
| **Windows Event Log**: saved `.evtx` files | ✅ |
| **Windows Event Log**: live channels, opened from `File → Open Event Log…` | ✅ |
| **Windows Event Log**: following a live channel, with gap reporting | ✅ |
| Standalone Windows `.exe` with a third-party licence manifest | ✅ |

### What is not done

| | Item | Where |
|---|---|---|
| **M10d** | The Event Log **channel picker** — enumerate channels, mark which are readable, show record counts. Until it lands, a channel is typed by name | SPEC §18.7 |
| **M10e** | Structured event payloads in the detail pane — closes ADR 5 | SPEC §18.12 |
| **item 12** | **Code signing.** The mechanism is built; the certificate is a purchase, not a task. v1.0 builds are unsigned and SmartScreen warns about them | BACKLOG |
| **item 13 (b–d)** | Cache usage in the menu, a configurable cap, an orphan pass. (a) — enforcing the cap — shipped with M10c | BACKLOG |
| **items 7–11** | Five measured performance breaches, all bounded, none hit by anything anyone is doing today | SPEC §14.2 |
| **FR-7** | SSH / SFTP sources. The seams exist; the implementation does not | PRD |
| **FR-11** | Syslog listener — phase 3 by construction | PRD |
| **cut from v1** | Themes (FR-39), font family (FR-38), line wrapping (FR-36), time clipping (FR-20), split view (FR-40), derived sources (FR-55), remote Event Log channels (item 14) | BACKLOG |

Two v1.0 numbers are worth stating plainly, because both were measured rather
than assumed:

* **Warm start is the budget and it is met** — 824 ms. **Cold start is recorded,
  not budgeted**, at 2.6–3.6 s: Qt and numpy alone account for roughly the whole
  of NFR-12's original 2 s, and nothing in this application's control moves it.
* **An Event Log description costs 250–300 µs an event**, because the sentence
  Event Viewer shows is not stored in the log — it is assembled from the
  publisher's message template. That one fact shapes the whole of phase 2, and
  it is why a channel is read through a time/severity prefilter by default.

---

## Documentation

| | |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | **What and why** — goals, 55 functional requirements, performance budgets, decisions, risks |
| [`docs/SPEC.md`](docs/SPEC.md) | **How** — architecture, data structures, algorithms, milestones |
| [`docs/BACKLOG.md`](docs/BACKLOG.md) | **What is still owed** — the ordered plan of record |
| [`docs/JOURNAL.md`](docs/JOURNAL.md) | **What building it found** — one entry per milestone: the measurements that contradicted the design, and the defects that looked like working code |
| [`docs/DEVELOPING.md`](docs/DEVELOPING.md) | **Working on it** — setup, tests, benchmarks, building the exe, the source layout, the corpus |
| [`docs/releases/`](docs/releases/) | **What changed** — release notes, one file per version |
| [`docs/PERFORMANCE.md`](docs/PERFORMANCE.md) | **Numbers at scale** — what it does on hundreds of megabytes and on gigabytes |

---

## Install

Download `LogWeave-<version>-win64.zip`, extract it somewhere you will keep (for
example `%LOCALAPPDATA%\Programs`), and run `LogWeave\LogWeave.exe`. There is no
installer; the folder is the program. Builds are unsigned, so SmartScreen asks
once: **More info → Run anyway**.

To run it from source, or build the zip yourself, see
[`docs/DEVELOPING.md`](docs/DEVELOPING.md).

---

## Using the GUI

Drag one or more files onto the window, or a folder to open the logs inside it.
A named file is always opened as named; a folder is filtered to things that look
like logs, one level deep.

To read the Windows Event Log, either drop a saved `.evtx` file on the window
like any other log, or use **File → Open Event Log…** for a live channel. The
dialog asks for a channel name, a time range and a severity floor, and says
what the choice will cost before you make it — reading a whole channel with
descriptions is minutes of work, and the default is the last 24 hours.

| | |
|---|---|
| Left dock | Each source with its lane colour, entry count and detected format. Untick one to hide its rows without closing the file; hover for the encoding and detection confidence. Drag its inner edge to whatever width you want — there is no floor of ours, only the ~60px the dock's own title bar needs |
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
| View ▸ Sources | Hide the dock altogether, and bring it back. Dragging it narrow keeps the lane colours and the tick boxes; this gives the whole width to the log |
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

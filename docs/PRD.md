# LogWeave — Product Requirements Document

> **Working name.** `LogWeave` is a placeholder; rename freely. The package name
> used throughout the spec is `logweave`.

| | |
|---|---|
| **Status** | Live — amended as built; notes to M7 (search, filters, copy, export) |
| **Date** | 2026-11-07 |
| **Owner** | Dan |
| **Lineage** | Inspired by [ptmcg/logmerger](https://github.com/ptmcg/logmerger) (MIT), BareTail / BareTailPro, Notepad++ DocMonitor |

---

## 1. Problem

Diagnosing a fault in a multi-component application means reading several log
files at once — an app log, a service log, a web server access log, maybe a
database log — written by different components, in different formats, possibly on
different machines. The information needed to understand a failure is the
*ordering* of events across those files, and that ordering is exactly what no
existing tool shows well:

- **Tailing N windows side by side** forces the human to do the interleaving by
  eye, across independently scrolling panes. This fails as soon as events are
  milliseconds apart.
- **logmerger** solves the interleaving properly, and its timestamp-format
  auto-detection is genuinely good — but it is a terminal UI, it loads whole
  files into memory, and it has no live-follow mode.
- **BareTail** has an excellent follow-tail engine, highlighting, and handles
  files over 2GB — but shows files in *tabs*, with no merging.
- **Notepad++ / DocMonitor** monitors a file for changes but is an editor first:
  no merging, no timeline, no multi-file view.

Nothing combines *correct timestamp interleaving*, *live follow*, and a *GUI that
stays responsive on multi-GB files*.

## 2. Product vision

A Windows-first desktop application that takes any number of log files, works out
each one's timestamp format automatically, and presents them as a **single
scrollable stream in true chronological order** — syntax-highlighted by severity,
annotated so you can always see which file each line came from, with a
Sublime-style minimap and a wall-clock timeline for navigation, updating live as
the files grow.

**The one-sentence test:** drop five log files on the window and immediately see
what happened, in order, as it happens.

## 3. Goals

| # | Goal |
|---|---|
| G1 | Merge an arbitrary number of log files into one correctly time-ordered view |
| G2 | Detect timestamp formats automatically, with no configuration for common formats |
| G3 | Stay responsive — smooth scrolling, instant seek — on files from KB to multiple GB |
| G4 | Follow files live (`tail -f` semantics) including rotation and truncation |
| G5 | Make severity visible at a glance: highlighted lines, and severity visible in the minimap without scrolling |
| G6 | Always show which file a line came from, in minimal horizontal space |
| G7 | Let a user navigate backwards in time quickly and precisely |
| G8 | Save a reusable **profile** per application, which re-opens that application's logs as they stand on a later day |
| G9 | Drag-and-drop to open: drop files on the window, they merge |
| G10 | Keep the door open to non-file sources (Windows Event Log, syslog) without rework |

## 4. Non-goals

| # | Non-goal | Rationale |
|---|---|---|
| N1 | **Text editing.** The view is read-only. | Users copy data out; they do not edit logs. Removes a large surface: undo, save, encoding round-trips, dirty-state tracking. |
| N2 | A TUI or CLI as the primary interface | Explicitly a GUI product. A small CLI *launcher* (`logweave a.log b.log`) is in scope; a CLI *viewer* is not. |
| N3 | Log aggregation server or storage backend | Not competing with Splunk / ELK / Loki. Single-user desktop tool, no daemon. |
| N4 | Parsing log *fields* into a structured schema | Timestamp and severity are extracted. Beyond that, a line is text — including for CSV and JSONL, whose records are shown verbatim (D17). |
| N5 | Alerting, dashboards, metrics extraction | Out of scope. |
| N6 | Cross-file transaction / request correlation | Interesting, deferred. Search covers the common case. |

## 5. Decisions taken

These were open questions; they are now settled and the spec is built on them.

| # | Decision | Consequence |
|---|---|---|
| D1 | **Naive local time only.** Zone-aware timestamps convert to machine-local and then drop the zone; naive timestamps are used as written. No timezone machinery in the merge core. | Simple and fast. **Accepted risk:** logs from machines in different timezones interleave wrongly, and ordering within a DST fall-back hour is undefined. Mitigated by D2. |
| D2 | **Per-file ± skew offset** is a first-class, phase-1 feature. | A constant added to one file's timestamps at merge time; the view re-orders live as it is adjusted. Covers clock drift *and* is the escape hatch for the D1 risk — apply a whole-hour offset to a file from another zone. |
| D3 | **Windows Event Log is phase 2**, but v1 ships the `LogSource` abstraction it will plug into. | No rework later. v1 implements only file-backed sources. |
| D4 | **Both minimap modes, toggleable.** A row-proportional minimap (Sublime-style, drives the scrollbar) *and* a separate wall-clock timeline strip. Either can be collapsed; the choice persists per profile. | Two render paths to keep fast. Gives both gap-visibility and linear scrolling. |
| D5 | **v1 sources:** local files, UNC / network shares, and remote files over SSH/SFTP — all with follow. | SSH adds a credential surface and a poll-based follow path. SMB needs poll-based watching, because change notifications are unreliable over the wire. |
| D6 | **syslog network listener is out of v1 scope.** | Designed for via `LogSource`; needs a spill-to-disk ring buffer. Phase 3. |
| D7 | **Python + Qt via PySide6** (LGPLv3), not PyQt6 (GPL / commercial). | PySide6 can be shipped inside a closed-source binary without a commercial licence. Verified: PySide6 6.12.0 installs on the target Python 3.14.5. |
| D8 | **No C / native code until a benchmark demands it.** | A fast-path byte-slicing parser and NumPy vectorisation are tried first; an optional accelerator module is a later, isolated change. See SPEC §14. |
| D9 | **Copied and exported rows are attributed to source file + original line number** (`app.log:1`, `SOA.log:7`). | The index must carry each entry's line position within its own file. Costs 4 bytes per entry and no extra compute (SPEC §2.3, §4.4). |
| D10 | **Profiles store absolute paths only.** No `${VAR}` expansion, no portable root. | Simpler and unambiguous. A profile is therefore machine-specific; sharing one between machines is not supported in v1. |
| D11 | **Built-in severity rulesets ship as defaults and are fully user-extensible.** | Users add, edit, reorder and disable rules, and retarget them at severity classes. The eight severity *classes* stay fixed (three bits in the index, §10.2); the patterns and labels mapping onto them are open. |
| D12 | **`.gz` is decompressed once into the cache directory**, then indexed as a plain file. | Simple and gives full random access. Costs disk equal to the uncompressed size; checked up front and refused with a clear message if short. |
| D13 | **Time is the only ordering.** No alternative sort modes. | Removes a whole axis of UI and index work. |
| D14 | **SSH auth by key file, agent, and interactive password.** | Password is prompted per session, or stored in the OS credential vault at the user's choice — never in the profile (NFR-26). |
| D15 | **MIT licence, with attribution.** | `NOTICE` credits logmerger (MIT) for the timestamp-format catalogue. PySide6 stays dynamically linked and unmodified to satisfy LGPLv3 (NFR-25). |
| D16 | **A rotated predecessor is just another file.** `app.log` and `app.log.1` are two independent sources with their own lanes. | No "source group" concept at any phase. Keeps identity, indexing and lane assignment simple. |
| D17 | **CSV and JSONL show their record as raw text** in the message column, verbatim. No field extraction, no per-field columns. | Zero new UI and the fastest path to shipping; search and highlighting work unchanged because they match against the raw text. **Accepted cost:** a JSON record is mostly punctuation and key names, so the readable part is buried and the row is wider than the window. This makes horizontal scrolling (FR-36a) a must, not a nice-to-have. A readable-message-plus-detail-pane treatment is the obvious post-v1 enhancement. |

## 6. Users and scenarios

**Primary user:** an engineer debugging a multi-component application on Windows —
developer, support engineer, or SRE. Comfortable with logs, not interested in
configuring a parser.

### S1 — Post-mortem on a log bundle *(primary)*

A customer sends a zip of eight logs totalling 3GB. The user extracts it, selects
all eight, drags them onto LogWeave. Within a second the first screen is readable;
indexing continues in the background with progress shown. They see a red band in
the timeline at 14:22, click it, and read the interleaved sequence across all
eight components around the failure.

### S2 — Watching a live reproduction *(primary)*

The user opens their saved "Acme Gateway" profile. It reopens the six logs that
application writes, in follow mode, pinned to the tail. They trigger the bug in
the app and watch the error appear, in order, alongside what the other five
components were doing in the same millisecond.

### S3 — Scrolling back in time

While following, the user scrolls up. Follow auto-pauses. They jump back two hours
via the timeline, read, then press `End` to snap back to live tailing.

### S4 — Narrowing down

Too much noise. The user filters to ERROR and WARN only, finds a correlation ID,
searches for it, then switches the filter off to read full context around the hits
— which stay marked in the minimap.

### S5 — Building a profile

After assembling the right set of files, highlight rules, aliases and column
layout for an application, the user saves it as a profile. Six weeks later they
open it and it resolves `C:\Acme\logs\gateway-*.log` to whatever files exist
*that day*.

### S6 — Copying evidence out

The user selects 40 rows spanning four files and copies them into a ticket. Each
pasted row is **attributed back to the file and the line it came from**, so a
reader of the ticket can go and find it:

```
app.log:1      2026-10-04 14:22:08.113  Connection pool exhausted
SOA.log:7      2026-10-04 14:22:08.117  WARN  retry 1/3 scheduled
app.log:2      2026-10-04 14:22:08.120  ERROR upstream timeout after 30s
                   at Gateway.forward(Gw.java:88)
iis.log:88412  2026-10-04 14:22:08.204  GET /api/v2/order 502 30011
```

The line number is the line's **original position in its own source file**, not
its position in the merged view — that is the number that lets someone open
`SOA.log` in any editor and land on the right line.

## 7. Functional requirements

Priority: **M** = must (v1), **S** = should (v1 if it fits), **C** = could (post-v1).

### 7.1 Opening and sources

| ID | Pri | Requirement |
|---|---|---|
| FR-1 | M | Open any number of files via drag-and-drop onto the window, a file dialog, or command-line arguments. |
| FR-2 | M | Dropping a **folder** offers its log-like files for selection rather than failing. |
| FR-3 | M | Support plain text of any extension, gzip (`.gz`), CSV (timestamp in a selectable column), and JSONL (timestamp in a selectable key). |
| FR-4 | M | Support local paths and UNC paths such as `\\server\share\app.log`. |
| FR-4a | M | **Best-effort reading of exclusively-locked files.** Where a writer has opened a log without sharing, escalate through a documented ladder of techniques (SPEC §7.1.1) and read as much as possible. Report plainly which technique succeeded, or why none did, and keep the rest of the session working. |
| FR-5 | M | Handle UTF-8, UTF-8-with-BOM, UTF-16LE/BE, and legacy single-byte codepages; detect per file, allow manual override, never crash or hang on malformed bytes. |
| FR-6 | M | Handle CRLF, LF and lone-CR line endings, including mixed within one file. |
| FR-7 | S | Open and follow files on a remote host over SSH/SFTP. |
| FR-7a | S | SSH authentication by **key file, SSH agent, and interactive password**. A password is never written into a profile or any plaintext file; it is either prompted per session or, at the user's choice, stored in the OS credential vault (Windows Credential Manager / DPAPI). |
| FR-8 | M | Adding a file to an already-open view merges it in without re-reading the others. |
| FR-9 | M | Remove, or temporarily hide, a file from the view without closing the session. |
| FR-10 | C | Open `.evtx` files and live Windows Event Log channels *(phase 2)*. |
| FR-11 | C | Receive syslog over UDP/TCP *(phase 3)*. |

### 7.2 Timestamp detection and merging

| ID | Pri | Requirement |
|---|---|---|
| FR-12 | M | Auto-detect each file's timestamp format from a sample of its lines — **not from the first line alone** — covering at minimum every format logmerger supports (SPEC §4). |
| FR-13 | M | Report the detected format per file in the UI, and allow the user to override it with a chosen or custom format. |
| FR-14 | M | Formats lacking a year, or a date entirely (syslog `Mon DD HH:MM:SS`, strace `HH:MM:SS.ffffff`), infer the missing part and handle **rollover** across midnight and New Year within a file. |
| FR-15 | M | Lines with no timestamp attach to the preceding timestamped entry as a continuation (stack traces, multi-line messages). Toggleable. *Amended at M8a: such an entry is now **drawn in full** in the merged view, every line at its own baseline, where M3 to M8 showed its first line and a `⏎` marker because rows were a uniform height. A stack trace is the most informative thing in an application log and it was the one thing the view would not show. The entry is still one row — one selection, one copy, one citation, one bookmark — and it is still the scroll unit, which is what keeps the row-to-pixel mapping free of the per-row structure SPEC §9.1 rejected it for. An entry is capped at 2000 display lines, past which it says how many more it has (SPEC §9.1).* |
| FR-16 | M | Correctly handle a file whose timestamps are **not monotonic**, rather than assuming sorted input. |
| FR-17 | M | Entries with identical timestamps have a stable, documented order: by file-open order, then by line number. |
| FR-18 | M | Apply a user-set per-file ± offset (D2), with the view re-ordering live. |
| FR-19 | M | Gracefully handle a file in which no timestamp format is found: offer to show it as timestamp-less, assign a format manually, or skip it. |
| FR-20 | S | Clip the view to a time window, including "clip to the span of file X". |

### 7.3 Live follow

| ID | Pri | Requirement |
|---|---|---|
| FR-21 | M | Follow mode: appended lines appear in the merged view automatically, in correct position, within 200ms. |
| FR-22 | M | Auto-scroll to tail while following; **scrolling up pauses auto-scroll** without stopping ingestion; `End` resumes. |
| FR-23 | M | Detect and handle log **rotation** (file renamed or replaced) and **truncation** (file shrank), re-opening or re-indexing as needed, without losing already-read history. |
| FR-24 | M | Follow is per file, independently toggleable, and toggleable globally. |
| FR-25 | M | A file that is deleted or becomes unreachable (share disconnect) is marked stale in the UI; already-read content stays viewable. |
| FR-26 | S | A visible indicator of newly arrived lines while auto-scroll is paused ("N new lines below"). |

### 7.4 The view

| ID | Pri | Requirement |
|---|---|---|
| FR-27 | M | Read-only, virtualised, monospace merged view. Column order, left to right: marks gutter, original line number (FR-29a), timestamp, message, source alias (FR-29), **source lanes (slim, right)**, row-minimap, timeline. *Amended at M4: the line number moved to the left of the row. It was first built on the right beside the alias, because FR-29 and FR-29a both describe where a row came from, but the alias answers which file while a line number is a coordinate within the row and belongs at the start of it.* |
| FR-28 | M | **Source lanes:** one narrow (configurable 1–12px, 4px by default) vertical lane per file on the right, each with a stable distinct colour; a row's lane is filled to show its origin. Scales to ~20 files in ~120px. *Amended after 1.0: the floor was 4px and the default 7px. Four had been chosen as the narrowest **legible** lane and then reused as the narrowest **allowed** one, which is a different question — a reader with a dozen files open is asking for the message column back, not to read the colours, and the alias column (FR-29) already answers "which file" in words. The compression past ~20 sources became a ceiling on the pitch for the same reason: it must not widen a gutter the reader has already narrowed.* |
| FR-29 | M | An optional short **source alias** text column. The alias defaults to the shortest unique distinguishing part of the filename and is user-editable. |
| FR-29a | S | An optional **original line number** gutter on the **left**, before the timestamp, showing each entry's line position within its own source file (not its merged-view position). Right-aligned so the digits line up. Off by default; the underlying value is always available for copy and export (FR-46a). |
| FR-30 | M | Keyword and regex **syntax highlighting** of lines and spans. Built-in default rules for ERROR/FATAL/CRITICAL/SEVERE, WARN/WARNING, INFO, DEBUG/TRACE, plus exception and stack-trace shapes. *Amended after M7: the rules for all eight classes ship and every one of them still **classifies** its rows, but only WARNING, ERROR and CRITICAL are **coloured** by default. A healthy service writes almost nothing but INFO, so colouring that class colours every row — which is the same as colouring none, and it spends the reader's attention on the lines they are not looking for. The floor is one constant (`palette.COLOUR_FROM`) shared by the three surfaces that colour by severity: the message text, the severity mark in the gutter and the minimap's bands (FR-32). Nothing about classification, filtering or the band proportions changes, and a user rule may still colour INFO (FR-31). The shipped syslog set ships `<0>`–`<4>` for the same reason.* |
| FR-31 | M | Highlight rules are user-editable: pattern (literal or regex), case sensitivity, whole-line vs matched-span styling, foreground / background / bold, priority, enable / disable. Saved per profile and globally. *Editor delivered at M6a (Edit ▸ Settings ▸ Highlighting); rules are saved globally, and per-profile saving landed at M8: a profile carries its own rules and, with `inherit_global`, they are merged by name with yours for the life of the window -- the profile's version winning, since it is the one the profile is for -- and are never written back to your own list. **Completed at M9** with TOML import and export of a rule set (Edit ▸ Settings ▸ Highlighting), which is the piece that makes a ruleset something a team can review in a pull request rather than something each reader retypes: import adds to your rules rather than replacing them, and a rule the file gets wrong is dropped with a reason while the rest are kept.* |
| FR-31a | M | Each highlight rule chooses **where its colour appears**: the log view only, or the view *and* marks on both overview strips. Added at M6a, because a rule's colour was reaching the view with no way to ask where in the whole file its hits were. Opt-in per rule and not a global switch: marking needs one pass over every open file, and `re` scans an alternation linearly in its branch count, so marking the whole shipped ruleset would be 166 s on a 64 MB set against 1.6 s for one rule (SPEC §14.1f). |
| FR-32 | M | **Row-proportional minimap** (Sublime-style): compressed overview of the whole merged stream showing severity colours, search-hit marks, bookmarks, and the current viewport box. Click and drag to navigate. Drives the scrollbar. *Amended after M7: "severity colours" means WARNING, ERROR and CRITICAL. Everything below that — unclassified rows, TRACE, DEBUG, INFO, NOTICE — is one dim grey just above the background, because between them they are nearly every row of nearly every log and a saturated band of them floods the strip and leaves the colours that matter as a fringe. The bands are still divided by all eight classes, so the proportions, the tooltips and `top_severity` are unchanged (SPEC §8.4).* *Redesigned at M8a, and this is where "Sublime-style" finally means something: the minimap is a **map of the text** at a fixed zoom — four pixels a display line by default — that **scrolls with the view**, drawing one bar per line, blank for its indentation and as long as the line is, coloured by the entry's severity and dimmed on continuation lines. Compressing a million rows into eight hundred pixels, which is what this row-proportional strip did, leaves a pixel covering more rows than a screenful and nothing but the severity mix surviving: a heat strip with no shape in it to read and nothing to scroll. A stack trace, a JSON dump and a quiet stretch of an access log now tell themselves apart at a glance, and the search-hit marks, bookmarks and viewport box all still work on it. The old strip is kept as the `Fit` zoom for a merge small enough to fit in the strip (SPEC §8.3).* |
| FR-33 | M | **Wall-clock timeline strip:** vertical axis is time across the merged span, showing idle gaps as blank space and activity bursts as dense bands, coloured by severity density per time bucket. Click to seek to that time. *Amended at M5 and restored at M8a: the timeline was drawn in one neutral grey with no severity colour at all, because built as specified the two strips sat side by side as stacked severity bands and read as two copies of one thing — which they nearly were, since the minimap's bar length could not vary and all of its information was therefore the colour mix. **M8a ships FR-33 as written**: bar length is still the entry count for that slice of time, and the length is now divided along itself by severity, WARNING and above in their own colours and everything below `palette.COLOUR_FROM` in the timeline's grey. The duplication argument expired when the minimap became a text map (FR-32) rather than a severity ramp. Length answers "how much", colour "how bad", on the one mark (SPEC §8.2).* |
| FR-34 | M | Either strip can be collapsed; the choice persists in the profile (D4). *Delivered at M5 for the toggle and completed at M8 for the persistence: the choice is in `QSettings` for this reader and in the profile for this log set, and a profile that says nothing about a strip leaves the reader's own choice alone -- which is the whole of "opening a colleague's profile does not rearrange your window".* |
| FR-35 | M | Timestamp column display format is configurable, including a relative mode: ± from a chosen zero point, or delta from the previous row. *Delivered at M8 (View ▸ Timestamps, and the pattern in Edit ▸ Settings ▸ Appearance). The mode a reader flips while reading is on the menu; the pattern, which they sit down and set up, is in the dialog. **Delta is the mode that pays for the other two**: a forty-second stall between two lines is invisible in clock time and unmissable as a number in its own column. The pattern is a compiled subset of `strftime` plus `%L` for milliseconds, which C `strftime` has no directive for although nearly every logging framework emits them. Relative columns are sized from the open log's span and blank their unused leading groups rather than zero-filling, so a gap's magnitude reads at a glance while the column width stays fixed. The zero point is deliberately **not** remembered between runs: it is a row in the log that is open, not a preference (SPEC §9.6).* |
| FR-36 | S | Line wrapping, toggleable, with correct virtualised scrolling when enabled. |
| FR-36a | M | **Horizontal scrolling** of the message column, by scrollbar, keyboard, and shift+wheel, with the timestamp, marks gutter, source lanes and both strips staying frozen in place. Promoted to a must by D17: a raw JSONL record is routinely wider than the window. |
| FR-37 | S | Bookmarks on rows, navigable, shown in both strips, saved in the profile. *Delivered at M8 alongside the profiles that store them: Ctrl+F2 marks the row, F2 and Shift+F2 step without wrapping, and the marks are a `MarkLayer` like a rule's and the find's, so both strips draw them through the code that already draws those (FR-31a, FR-44) rather than learning a third way. A bookmark is kept as `(source, entry)` and saved as `(alias, timestamp, line number)` -- not a row number, which is derived from what is open and what is filtered, and not a timestamp alone, which is not unique in a log that writes four lines in a millisecond (SPEC 12.2).* |
| FR-38 | **M** | Font family and size selection; zoom by keyboard and Ctrl+wheel. *Promoted from should to must and partly delivered at M4: size between 6 and 32 point, by Ctrl+wheel and Ctrl+plus / Ctrl+minus / Ctrl+0, remembered between runs. Family selection is not built; the view uses the configured monospace family. A requested weight or slant is honoured only when the face keeps the character advance, because span positions are arithmetic from one glyph width (SPEC §9.3).* |
| FR-39 | S | A light and a dark theme. |
| FR-40 | C | Split the view into two independently scrolled panes over the same merged stream. |

### 7.5 Navigation, search, selection

| ID | Pri | Requirement |
|---|---|---|
| FR-41 | M | Keyboard navigation: arrows, PgUp/PgDn, Home/End, and **Go to timestamp**. *Delivered at M7: Ctrl+G, which takes a whole timestamp, a bare time of day (nearest on the loaded span) or a relative `+5m` / `-30s` from where the cursor is — the three things a reader actually types.* |
| FR-42 | M | Jump to next / previous entry of a given severity, and to the next / previous entry from a given file. *Delivered at M7: F8 / Shift+F8 for ERROR or worse, Ctrl+F8 for WARNING or worse, Alt+Down / Alt+Up for the file the cursor is on. Found a defect that looked like working code: the search clamped its starting row to 0 and so could never return a match **on** row 0 — which is exactly where the first error sits in a log that failed at startup.* |
| FR-43 | M | **Seek to an arbitrary time is near-instant** regardless of file size — no linear scan. |
| FR-44 | M | Incremental find (literal and regex, case toggle) across the merged stream, with hit count, next / previous, and all hits marked in both strips. *Delivered at M7, and three of the SPEC's claims about how did not survive a profiler: a literal must be searched **in place** out of the file mapping (2257 MB/s against 1318 chunked, which is the whole of NFR-10's margin); a case-insensitive search folds the bytes rather than using `re.IGNORECASE`, which is 15× slower, so the Aho-Corasick machinery the SPEC specified was never needed; and a hit cannot be stored as a merged row, because a row moves when a source is hidden, a filter changes or a followed file appends in the middle — hits are `(source, entry)` pairs with rows derived on demand. A hit the view cannot reach is counted separately (`12 (6 hidden)`), because "of 18" has to mean eighteen places it can take you.* |
| FR-45 | M | **Filter** mode: show only rows matching a predicate — severity set, source-file set, text / regex include and exclude, time window — composable, and reversible without re-indexing. *Delivered at M7 in two tiers: severity, source and time window are vectorised masks applied in the same turn as the click, while a text filter reads bytes in the background and fills in as it goes. Reversible means literally kept, not rebuilt — the unfiltered merge stays, so clearing is instant. The filtered merged order is a **subsequence** of the unfiltered one, so its checkpoints are derived from the parent's rather than re-merged, which is what makes the cost independent of how selective the filter is (SPEC §11.2). See NFR-9.* |
| FR-46 | M | Row selection: click, shift-click range, Ctrl+A. |
| FR-46a | M | **Copied rows are attributed to their origin: source file and original line number within that file** (S6), e.g. `app.log:1`, `SOA.log:7`. Attribution is on by default, and copying **without** it is a separate command rather than a setting to go and change — Ctrl+C annotated, Ctrl+Shift+C verbatim — because the two are wanted for different things in the same session: one is evidence for a ticket, the other is input for a parser or a search box. The attribution names the *file*, not the alias (FR-46b), so a renamed source is still cited by something a colleague can find. |
| FR-46b | M | Copy output format is selectable — annotated (default), as-displayed/aligned, message-only, Markdown table, CSV — plus a user-defined template over `{source}`, `{alias}`, `{path}`, `{line}`, `{timestamp}`, `{severity}`, `{message}`. The source name may render as basename (default), alias, or full path. *Delivered at M7 under Edit ▸ Copy As. One correction: "message-only" is the **verbatim original line**, which is what M4 had already shipped and the right answer — the thing a reader pastes into a parser or a search box is the line as the file has it, not a reconstruction of its message.* |
| FR-47 | S | Export the current view (filtered or whole) to text, CSV, or Markdown, using the same attribution and format options as FR-46a/FR-46b. *Delivered at M7 (Ctrl+E), whole view or selection, with the preset following the extension typed until it is overridden. It runs **on the UI thread**, as a generator yielding every 2000 rows driven by a zero-delay timer, because reading rows mutates the decoded-text cache and the merge's block cache and a worker doing that races the painter. The window stays scrollable and cancellable with no lock anywhere; a cancelled export leaves the part-written file, because deleting what was asked for is not the exporter's decision (SPEC §11.3, §13).* |
| FR-48 | S | Select a time range directly on the timeline strip to set the time filter. *Delivered at M7: a drag past four pixels selects, anything shorter is still a seek, and the excluded time is shaded rather than blanked so the strip still shows what is being left out.* |

### 7.6 Profiles

| ID | Pri | Requirement |
|---|---|---|
| FR-49 | M | Save the session as a named profile: sources, per-source format override, encoding, alias, colour, ± offset, follow state; plus highlight rules, column layout, strip visibility, font, theme, saved filters, bookmarks. *Delivered at M8 (File ▸ Save Profile, Ctrl+S). Two fields are deliberately absent and one is deliberately present: **theme** has only one value in this build, and a key that can only hold its default will be wrong later; **encoding and format are written only when overridden**, never from detection, because writing a detected value back freezes a guess into the file and forces a later build that detects better to keep reading it the old way; and the **elapsed zero point is not saved**, because it is a row in the log that was open, not a preference. An alias arrives as a *custom* alias, so the session's shortest-unique rule leaves it alone -- otherwise the first file to join the set would silently rewrite a name somebody typed. A profile's highlight rules are never written back to the global store: opening a colleague's profile must not edit your own list (SPEC 12.1).* |
| FR-50 | M | Profile sources may be **glob patterns** (`C:\Acme\logs\gateway-*.log`), re-resolved at open time against what exists that day (G8, S5). Paths and globs are stored as **absolute** paths, with no variable or relative-root expansion (D10). *Delivered at M8. Resolved files keep the order their specs appear in, and within one glob they are sorted -- by name for `all`, by modification time for the policies that are about time -- because a profile that opened its files in a different order on different days would give every source a different lane colour each morning. A file named twice, by a glob and by a path or by two overlapping globs, is opened once: twice would duplicate every one of its rows in the merge, which reads as the log repeating itself. **Saving writes paths, never the glob it came from**: what is open is what the reader checked, and writing the question back would save one whose answer they never saw.* |
| FR-51 | M | Glob sources support a selection policy: all matches, the newest N, or only those modified within a time window. *Delivered at M8 as `select = "all" | "newest" | "modified_within"`. A glob that matched files and a policy that then excluded all of them is reported differently from a glob that matched nothing, because the fix is a different one -- the message says how many it matched and what window excluded them. `newest` costs a `stat` per match, which is why it measures slower than `all` on the same glob (SPEC 14.1i) and is still right: the alternative is trusting the filename, and a profile written for `gateway-*.log` cannot know whether that is a sequence number or a date.* |
| FR-52 | M | Opening a profile reports missing or unmatched sources clearly without aborting the rest of the open. *Delivered at M8 as one non-modal strip across the top of the view with a Retry, and the three outcomes are kept apart because the fix differs: a **missing** path is probably a mistake, an **unmatched** glob is probably Tuesday, and an **invalid** spec is always in the file rather than on the disk. Non-modal is the whole feature: a profile written for a rotating set of logs legitimately has an unmatched glob most mornings, and a box to dismiss before the incident can be read would make the feature unusable on exactly the files it exists for. **Retry re-resolves rather than reopening** -- the file that has appeared is added to the session already being read, instead of that session being torn down and rebuilt around it.* |
| FR-53 | M | A profile is a single human-readable, diffable, version-controllable file, openable by double-click via a file association. *Delivered at M8. The command-line half is a `.lwprofile` argument opening as a profile rather than as a log, which is what a double-click passes. The registry half is **explicit and per user**: one tick in Edit ▸ Settings ▸ Session writes `HKEY_CURRENT_USER\Software\Classes`, needing no administrator rights and deciding nothing for other accounts, and unticking removes it. Nothing is claimed on first run -- an application that quietly takes an extension is the behaviour everyone has learnt to resent, and a log viewer has no business doing it. An extension already claimed by something else is reported, never overwritten silently.* |
| FR-54 | S | Recent-files and recent-profiles lists; optionally reopen the last session on start. *Delivered at M8 as **two** lists of ten, not one: a reader reopens a profile to get back to an investigation and a log to glance at one file, and mixing them puts the wanted thing behind nine of the other kind. A profile's own files are not listed individually -- a profile is remembered as a profile, and its eight logs would push everything else out of the menu. Both are checked against the disk when the menu is built, so it never offers a file that has gone, and both can be cleared from the menu itself. Reopening the last profile is off by default, because opening yesterday's logs because LogWeave was once pointed at them is a slow start nobody asked for; the command line always wins over it.* |
| FR-55 | C | Profile-level "derived sources" — e.g. an SSH source whose host is a profile parameter prompted at open time. |

## 8. Non-functional requirements

### 8.1 Performance budgets

Acceptance criteria, measured on a mid-range 2024-era laptop (NVMe SSD, 8 cores,
16GB RAM) against a generated corpus (SPEC §15).

| ID | Metric | Budget |
|---|---|---|
| NFR-1 | Time to first readable screen, 1GB file | **< 1.0s** |
| NFR-2 | Time to first readable screen, 10 × 100MB files | **< 1.5s** |
| NFR-3 | Full first-time index throughput | **≥ 100 MB/s** aggregate, parallel across files, UI responsive throughout. *Aggregate*, not per core — chunks and files index concurrently (SPEC §5.3). **Measured at M0: 98 MB/s single-core, ~820 MB/s aggregate.** |
| NFR-4 | Re-open an already-indexed 10GB set (warm sidecar cache) | **< 2.0s** to fully navigable. *Met at M2b with two orders of magnitude to spare, because a warm reopen is per *file* and not per byte. Row count is the term that does scale, and at M9 the serial checkpoint build was 94% of a 2.6 s reopen at 20.2 M rows — so the budget was already breached on row count alone. Building the checkpoints across threads (SPEC §6.3) took 12.0 M rows from 1554.9 ms to **473.8 ms**, moving the crossing point from ~15 M rows to ~50 M.* |
| NFR-5 | Scroll frame time while dragging the scrollbar | **< 16ms** (60fps), no tearing, no blank rows |
| NFR-6 | Seek to an arbitrary timestamp in a 10GB merged set | **< 50ms** |
| NFR-7 | Resident memory, 10GB merged set | **< 500MB** steady state |
| NFR-8 | New appended line visible in follow mode | **< 200ms** |
| NFR-9 | Toggle a filter on a 100M-row merged set | **< 500ms** to repaint. *Corrected at M7: measured, 500 ms holds to **~45M rows**, not 100M. The original budget costed the masks and not the filtered merge's checkpoint table, which is the real work; deriving it from the parent's is ~1.0 s per 100M rows and independent of selectivity, where rebuilding it is 1.7 s at 10 % kept and 12.4 s at 90 % — worse on the commonest real filter. The gap is stated rather than hidden and tracked as SPEC §14.2 item 7; it needs the derivation parallelised or chunked, not a different design.* |
| NFR-10 | Literal search across a 10GB merged set | **< 5s**, cancellable, incremental results. *Met at M7, and only in place: `mmap.find` over the mapping is 2257 MB/s → **4.5 s**, against 1318 MB/s → 7.8 s for the same search over copied chunks. Partial results land every 120 ms, so a 10 GB set is usable from the first one.* |
| NFR-11 | UI must never block | No operation blocks the event loop for more than **50ms**; anything longer is cancellable and shows progress |
| NFR-12 | Application start to empty window | **Warm: < 2.0s** — met, **824 ms** median of nine launches, reproducible to a few milliseconds. **Cold: recorded, not budgeted** — 2606, 2924 and 3553 ms on three builds, each a floor rather than a worst case, because a script cannot empty the file cache without elevation. *Split at M9, after being measured for the first time and decomposed. The original single budget was unreachable and not for any reason the application controls: `PySide6.QtWidgets` is 246 ms warm and `numpy` 213 ms, neither can leave the startup path — `MainWindow.__init__` constructs a `Session`, which is numpy arrays — and on the one cold-versus-warm measurement of the same import tree (4.7×) those 458 ms extrapolate to around the whole 2.0 s before a line of LogWeave runs. Of LogWeave's own 308 ms, the modules not needed until a reader acts come to 19.6 ms; `MainWindow()` itself is 63 ms, so this is import time almost end to end. So the budget was split rather than defended or quietly missed: warm is what a reader experiences all day and what a build can gate on, and cold is reported with its decomposition (SPEC §16.2). **Nuitka was declined on this evidence**, not deferred — it compiles module bodies, which is the 308 ms, against a 600–1500 ms gap. What remains is bytes rather than compilation, and pruning is close to exhausted at 20 MB cut for 389 ms. Measured black-box, from `CreateProcess` to a window that answers `WM_NULL` (`tools/bench_start.py`), so the interpreter, the Qt import and any unpacking are all inside the clock.* |

### 8.2 Scale limits

| ID | Requirement |
|---|---|
| NFR-13 | Single file up to **64GB**. |
| NFR-14 | At least **50** concurrent sources (source lanes degrade gracefully beyond ~20). |
| NFR-15 | At least **2 × 10⁹** merged rows addressable. |
| NFR-16 | Individual lines up to **1MB**; longer lines are truncated for display with an indicator, never crash. |

### 8.3 Platform, quality, packaging

| ID | Requirement |
|---|---|
| NFR-17 | **Windows 10/11 x64 is the primary and only *tested* target for v1.** |
| NFR-18 | **No design decision may structurally block Linux or macOS.** All OS-specific behaviour (file watching, path handling, Event Log, SSH) sits behind a platform abstraction with a documented portable fallback. CI runs the non-GUI test suite on Linux from day one. |
| NFR-19 | Ship as a **single self-contained signed executable** requiring no Python installation, *and* as `pip install logweave`. *As built at M9: self-contained and requiring no Python, but a **one-folder** bundle rather than one file — deliberately, because NFR-25's LGPL terms require Qt's libraries to be **replaceable** in the distributed bundle, and a one-file build unpacks to a temporary directory where they are not. `--onefile` remains available and is the wrong default for that reason. **Not signed, and signing is deferred to 1.1** — the one part of an **M** requirement that phase 1 does not meet. The mechanism is built (`--sign`, `signtool`, mandatory RFC 3161 timestamp, verify-or-fail); what is missing is a certificate, which is a purchase and an identity-validation process rather than an engineering task, carrying an annual cost and a hardware-token requirement. So v1.0 ships unsigned and says so: SmartScreen shows "Windows protected your PC" on first run, some managed environments refuse an unsigned executable, and the `pip install logweave` path is unaffected because a wheel is not Authenticode-signed either way. The deferral does not decay — signing is a post-processing step over a finished one-folder build, so 1.1 can sign the same artefact without a rebuild (backlog item 12).* |
| NFR-20 | Never modify, lock, or prevent rotation of a log file. Open read-only, with Windows share modes permitting concurrent write and delete. |
| NFR-21 | Degrade, never crash. An unparseable file, a vanished share, a corrupt index, or a bad encoding produces a clear in-UI message and a usable session. *Breached and fixed at M9, by the one route this wording does not cover: not bad **input** but an object lifetime. Dropping files while an earlier batch was still indexing killed the process with an access violation — 1 in 5 runs, present before the milestone, and invisible from Python because the faulting thread carries no Python frame. Three causes, all the window releasing something a live thread still used; the rule is now stated in SPEC §13. Worth noting against this requirement specifically: every one of its named inputs was handled correctly throughout, and the suite was green — "never crash" was being tested against malformed data and not against concurrency.* |
| NFR-22 | Index caches are reconstructible. Deleting the cache directory loses nothing but time. |
| NFR-23 | Keyboard-operable for all primary navigation; honour OS font scaling and high-DPI. |
| NFR-24 | No telemetry. No network access except to sources the user explicitly opened. |
| NFR-25 | Licensed **MIT**. Ship a `NOTICE` crediting logmerger (MIT) for the timestamp-format catalogue, and satisfy PySide6's LGPLv3 terms: Qt dynamically linked, unmodified, its licence text included, and its libraries replaceable in the distributed bundle (D15). *Met at M9. The licence text had to be **vendored**: PySide6's wheels carry only `LicenseRef-Qt-Commercial.txt` — the commercial *alternative* — while declaring LGPL-3.0-only, so the canonical FSF texts ship instead, **both** of them, since LGPLv3 is written as additional permissions on top of GPLv3 and incorporates it by reference. A generated `THIRD-PARTY-LICENSES.txt` covers the rest. All five files ship beside the exe, for whoever unzips it, *and* inside the bundle, which is what the About dialog reads — a frozen build cannot reach the `NOTICE` at the top of its own directory.* |
| NFR-26 | Credentials are never written to a profile or any plaintext file. Secrets live only in the OS credential vault or in memory for the session (FR-7a). |

## 9. Proposed layout

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ File  View  Sources  Filter  Profile  Help                                   │
├──────────────────────────────────────────────────────────────────────────────┤
│ [Follow ●] [Filter: ERROR,WARN ×] [Find: timeout      ] 14/312  ‹ ›   [≡][◫] │
├─┬───────┬────────────────┬──────────────────────────────────┬────┬──┬────────┤
│ │      1│ 14:22:08.113   │ Connection pool exhausted        │█   │  │ ▏      │
│●│      7│ 14:22:08.117   │ WARN  retry 1/3 scheduled        │ █  │▐█│ ▏      │
│ │      2│ 14:22:08.120   │ ERROR upstream timeout after 30s │█   │▐█│ ▏      │
│ │       │                │   at Gateway.forward(Gw.java:88) │█   │▐█│ ▏      │
│ │  88412│ 14:22:08.204   │ GET /api/v2/order 502 30011      │   █│▐█│▐█  ←now│
│ │      3│ 14:22:09.001   │ INFO  pool resized 32 → 64       │  █ │▐█│ ▏      │
│ │       │                │                                  │    │▐█│ ▏      │
│ │       │                │                                  │    │  │ ▏      │
├─┴───────┴────────────────┴──────────────────────────────────┴────┴──┴────────┤
│ gateway.log ▸ YMDHMSdotF · 2.1GB · following   │  6 sources · 41.8M rows     │
└──────────────────────────────────────────────────────────────────────────────┘
 ▲    ▲           ▲                         ▲                   ▲   ▲     ▲
marks  line    timestamp                message         source  mini  time
gutter number  (configurable)           (highlighted)    lanes   map   line
```

The **line-number gutter (FR-29a)** and the **source alias column (FR-29)** are
both off by default and shown here with the line numbers on: the alias sits
between the message and the lanes, in the room the lanes are drawn in above. The
line number is on the left, before the timestamp, because it is a coordinate
within the row rather than an answer to "which file" — the alias and the lanes
answer that, which is why those two sit together on the right. Everything left of
the message and everything right of it stays frozen when the message scrolls
horizontally (FR-36a).

## 10. Release phases

**Phase 1 — v1.0, "it merges and it follows"**
All **M** requirements. Local and UNC files; text, `.gz`, CSV, JSONL. Full
indexing, merging, follow, both navigation strips, highlighting, search, filter,
profiles, drag-and-drop, single signed exe. SSH sources (FR-7) if they fit,
otherwise first in 1.1.

*Standing after M9: every **M** requirement is met, and FR-31 was the last
feature owed. SSH did not fit and is **cut to 1.1** — the seams exist (the `ssh`
extra is declared, and the profile reader reports an SSH source rather than
dropping it) but it is a whole source implementation plus credential-vault work.
**v1.0 shipped on 2026-11-26.** NFR-12 was settled by
measurement — decomposed, then split into a warm budget that is met and a cold
figure that is recorded, with Nuitka declined on the evidence. The other open
item, a code-signing certificate, is **deferred to 1.1**: it is a purchase
rather than a task, so v1.0 ships unsigned and states the consequence, and
NFR-19 is met in every part except that signature. This is the one place
phase 1 knowingly falls short of an **M** requirement, and it is recorded as
backlog item 12 rather than quietly carried. Of the optional **S** items, FR-39 (light/dark theme) is the
one worth keeping if any is; FR-36 (line wrapping) is cut, because it interacts
badly with M8a's variable row heights, and FR-20 (clip to a time window) is cut
because FR-45's time filter and FR-48's timeline drag already cover it.*

**Phase 2 — Windows Event Log**
Live channels via the Event Log query API, saved `.evtx` files, a channel picker,
rendering of structured event payloads, follow via channel subscription. Plus the
remaining **S** requirements.

*Standing 2026-11-29: in progress and four of five milestones in. Saved
`.evtx` files and live channels both open, from the GUI and from a profile, and
a channel **follows** with a durable local spill and a resume bookmark. What
remains is the **channel picker** (M10d) and **structured payloads** (M10e), so a
channel is currently typed by name rather than chosen from a list. The one
thing that reshaped the design is a cost: an event's description is not stored
in the log but assembled from the publisher's message template, at 250-300 us
an event, so a channel is read through a time and severity prefilter by default
and rendered once into a file the ordinary indexer serves. Remote channels are
cut (backlog item 14).*

**Phase 3 — live network sources**
syslog UDP/TCP listener with a spill-to-disk ring buffer. Possibly Windows Event
Forwarding. **C** requirements as justified.

## 11. Questions and answers

### 11.1 Resolved

| # | Question | Answer | Lands in |
|---|---|---|---|
| Q1 | For `.gz`, decompress to a cache file, or build a seekable gzip block index? | **Decompress to cache.** Simple, full random access, costs disk equal to the uncompressed size. | D12, SPEC §3.2 |
| Q2 | Is the default severity vocabulary enough, or are in-house conventions needed? | **Defaults are good, but severity rules must be user-extensible.** Ship the built-ins; let users add their own. | D11, FR-31, SPEC §10 |
| Q3 | Absolute paths in profiles, or a portable root variable? | **Absolute paths.** No variable expansion. | D10, FR-50 |
| Q4 | Any sort order other than time? | **Just time.** | D13 |
| Q5 | For CSV and JSONL, should non-timestamp fields become real view columns, or stay as text in the message column? | **Raw text in the message column.** No field extraction in v1; horizontal scrolling carries the readability cost. | D17, FR-36a |
| Q6 | SSH auth — keys and agent only, or also password? | **Password and key file**, plus agent. Secrets never stored in the profile. | D14, FR-7a, NFR-26 |
| Q7 | Is `app.log.1` a rotated predecessor of `app.log`, or an independent source? | **Separate files**, independent sources, no grouping concept. | D16, SPEC §7.2 |
| Q8 | Is a sidecar index cache in `%LOCALAPPDATA%` acceptable, with its disk cost? | **Yes.** ~21 bytes per entry, LRU-capped at 10GB by default, clearable from the UI. **Corrected 2026-11-29:** the cap was promised here and in SPEC §5.4 from the start, but nothing called the sweep until backlog item 13(a) shipped with M10c -- so for nine milestones only an explicit *Clear Index Cache* ever deleted anything. Doing it also found that this answer is about one of **two** caches: spills (decompressed archives, rendered Event Logs) live in a separate directory with its own 8 GiB cap, and are swept by tier rather than purely by LRU, because evicting a live channel's spill destroys records Windows has already overwritten. | NFR-22, SPEC §5.4, SPEC §18.3 |
| Q9 | What licence? | **MIT, with attribution** to logmerger in a `NOTICE`; PySide6 kept LGPL-compliant. | D15, NFR-25 |
| Q10 | Must v1 read an exclusively-locked file? | **Try as hard as possible.** Escalation ladder, honest reporting when it fails. | FR-4a, R9, SPEC §7.1.1 |

### 11.2 Still open

**None.** All ten questions are answered and folded into D9–D17 and the
requirements above. New questions arising during the build are recorded as ADRs
(SPEC Appendix A).

## 12. Risks

| # | Risk | Severity | Mitigation |
|---|---|---|---|
| R1 | ~~Python cannot hit the 100 MB/s index throughput budget (NFR-3)~~ | **RETIRED at M0** | **Measured: 98 MB/s single-core, ~820 MB/s projected aggregate — NFR-3 met with ~8× margin, no native code needed** (SPEC §14.1). Getting there took three fixes M0 found by measurement: a fixed-offset vectorised severity classifier in place of a regex over every byte (8 → 320 MB/s, and the single change that took the pipeline from 7.4 to 98 MB/s), per-column gathers instead of a 208MB 2D index, and a constant-date fast path. One residual breach remains, tracked as R11. |
| R11 | The severity **regex fallback** — for formats whose level word is not at a predictable offset — measures 7.4 MB/s single-core, ~62 MB/s aggregate, which is **below NFR-3** | Medium | Affects only sources on the fallback, and detection reports which those are. Fix is a vectorised multi-pattern matcher built from NumPy primitives (SPEC §14.2 item 1), plus letting a custom format declare the level offset to move that source onto the fast path. Still no native code required. |
| R2 | The naive-local time model (D1) produces visibly wrong order on a real mixed-zone case | Medium | D2 per-file offset; surface detected-zone information in the UI; revisit if it bites. |
| R3 | Two minimap render paths (D4) become the frame-budget bottleneck | Medium | Both are pre-aggregated into fixed-size bucket arrays at index time and cached; a repaint is a blit, not a recompute. |
| R4 | ~~Timestamp auto-detection silently picks a wrong format and mis-orders a file~~ | **RETIRED at M1** | Mitigated four ways, all implemented and tested. (1) **The engine cross-checks itself**: detection synthesises a vectorised layout and then proves it against an independently written per-line regex oracle on the same sample, discarding it on any disagreement (SPEC §4.3 step 6b) — so a silently-wrong fast path cannot ship even for a format nobody wrote a test for. (2) **Ground truth**: all 15 catalogue formats index with `wall_us`, `line_no` and `byte_off` equal to the generator's independently computed manifest. (3) **Rollover inference anchors at the tail** and guards against small backward jumps, fixing logmerger's New Year bug and refusing to read out-of-order logging as a rollover (SPEC §4.5). (4) Detection samples ~300 spread lines, ranks by explicit specificity, enforces a 25% match-rate floor, and reports confidence for FR-19 override. One irreducible ambiguity is documented rather than hidden: an opaque 10-digit id inside the epoch window is indistinguishable from an epoch timestamp; any format carrying a real date outranks it, and the user can override. |
| R5 | Follow-mode correctness on Windows rotation is fiddly — handles, rename-while-open, antivirus interference | Medium | A dedicated rotation test matrix with a rotation-simulator harness; file identity by file-id + size + head checksum, never path alone. |
| R6 | A single-exe bundle of PySide6 is large (~150MB+) and slow to start, breaking NFR-12 and NFR-19 | **MATERIALISED at M9, in part** | The size estimate was right (139 MB after pruning, 159 MB before) and **the start-time half came true**: 2606–2924 ms cold against NFR-12's 2000 ms, though warm is 823 ms and well inside it. The planned mitigations were done and were not enough. Pruning worked but is close to exhausted — 20 MB and 389 ms, each DLL verified by deleting it and launching, and what remains is Qt itself, numpy's BLAS and the software GL fallback, none of which can go. That question — the one this risk named, **Nuitka or a documented miss** — was then settled by decomposing the start: Qt and numpy are 458 ms warm and immovable, LogWeave's own share is 308 ms of which 19.6 ms is deferrable, and Nuitka compiles only that 308 ms against a 600–1500 ms gap. So **Nuitka was declined and NFR-12 was split into a warm budget and a recorded cold figure.** The risk's own premise is the part that proved wrong: it assumed slow start was a packaging problem, and it is a consequence of linking Qt and numpy at all. NFR-19's other half resolved differently from the risk's premise — the bundle is deliberately **one folder, not one file**, because NFR-25's LGPL terms need Qt's libraries replaceable and a one-file build unpacks them to a temporary directory. Start time is still not measured in CI; it is measured by `tools/bench_start.py` on demand, which is the gap worth closing next against this risk. |
| R7 | Scope creep from Event Log / syslog pulls Phase 1 out of shape | **LARGELY RETIRED at M10c** | D3 and D6 held. Phase 1 shipped with no Event Log work beyond the `LogSource` interface, and phase 2 then needed **no new index path, no new paint path and no change to the merge**: a channel renders to a local text file that the existing `FileSource` and indexer serve unchanged, and `FollowEngine` follows it because a spill that grew is just a file that grew. The interface did have to widen three times, each small and each in the base class rather than at a call site: `declared_format`, `index_path()` and a `ChangeKind.GAPPED` member. What the risk did not anticipate is the reverse direction -- phase 2 found **two defects in shipped v1.0 code** (backlog items 15 and 16), because it was the first thing to feed the engine a corpus the generator does not produce. |
| R8 | Out-of-order and rollover edge cases in timestamp inference cause subtle wrong ordering | Medium | Port and extend logmerger's out-of-order test corpus; property-based tests on generated logs with known ground-truth order. |
| R9 | The locked-file ladder (FR-4a) cannot always win — backup semantics needs `SeBackupPrivilege` and a VSS snapshot needs administrator rights, so a non-admin user may still be blocked | Medium | Attempt every rung and report exactly which failed and why, with a one-line explanation of what elevation would buy. Never present a partial read as complete. Set expectations in the docs: this is best-effort by nature. |
| R10 | Line-number attribution (FR-46a) is wrong if an index is stale or a file was rewritten rather than appended | Medium | Line numbers come from the same index generation as the entry; a truncation or identity change starts a new generation (SPEC §7.2) and copy output marks rows from a superseded generation. |

---

*Companions: `SPEC.md` (technical specification), `BACKLOG.md` (the ordered plan of record), `JOURNAL.md` (what each milestone found), `PERFORMANCE.md` (numbers at scale).*

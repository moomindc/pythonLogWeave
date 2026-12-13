"""
``EventLogSource`` -- Windows Event Log as a text spill. SPEC 18, M10b.

A live channel or a saved ``.evtx``, serialised into a local text file and then
indexed as an ordinary log. SPEC 3.1 makes that the whole trick: the indexer
requires random-access byte reads and a growing extent, and a record-oriented
source satisfies it by writing its records out and exposing *that*. Everything
above this module is untouched -- stage A proved it by indexing a spill through
the normal path before this file existed (SPEC 18.11).

**One class, two locators** (SPEC 18.1). ``EvtQuery`` reads a channel and a file
through the same call, one flag apart, so splitting this in two would duplicate
the spill writer, the severity mapping, the provider cache and the whole failure
taxonomy to express one boolean. ``SourceKind`` keeps both members because the
*kind* is what the UI labels and the cache keys on.

**Why the text exists before the index, and why that is not negotiable.** The
index stores byte offsets into what the source serves, so a description cannot
be rendered lazily on the paint path -- the paint path is handed a byte range
and nothing else. That is what makes ingest cost the whole performance story,
and M10a measured it: a description is 250-300 us an event, 5-7x everything
else put together (SPEC 18.5).

No Qt (SPEC 1).
"""

from __future__ import annotations

import hashlib
import os
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from .base import (
    ChangeEvent,
    ChangeKind,
    LogSource,
    OpenReport,
    SourceError,
    SourceId,
    SourceIdentity,
    SourceKind,
    SourceMeta,
    Watcher,
)
from .encoding import EncodingInfo
from .file import FileSource, make_source_id
from .gzipped import cache_dir

RENDER_FORMAT_VERSION = 1
"""
The spill's line format, folded into every cache key.

Without it a spill written by an older build is silently reused by a newer one
that reads it differently -- the same role `parser_version` plays for a sidecar
(SPEC 5.4), and it has to be in the key from the first commit rather than added
when the format first changes, because by then the stale files already exist.
"""

DECLARED_FORMAT = "iso_t_dot_z"
"""
The catalogue format this module emits, declared rather than detected.

**SPEC 18.2 rule 5, and it is there because detection got it wrong.** On a real
System channel the dateless, unanchored `strace_hms` outscored this by 0.3% of
sampled lines -- it also matches clock times inside description text -- and
being dateless it would have stamped a channel spanning months with the file's
mtime. Backlog item 16 fixed the ranking, but a source that knows what it wrote
should not be asking a heuristic to guess: it says so, and FR-13's
`force_format` is how that is expressed.
"""

SEVERITY_WORD = {
    0: "NOTICE",    # LogAlways
    1: "CRITICAL",
    2: "ERROR",
    3: "WARNING",
    4: "INFO",
    5: "DEBUG",     # Verbose
}
"""
Windows' six levels onto `index.severity.Severity`'s eight -- SPEC 18.2.

Five are obvious. `LogAlways` is the judgement call: it means "record this
whatever the configured level", which is a statement about *filtering* rather
than severity, and the events using it are normal-but-mandatory. `NOTICE` is
SPEC 10.1's "normal but significant" and sits below the WARNING floor M7's
correction established, so a channel full of them does not come out entirely
coloured -- which is the defect that correction existed to fix.
"""

DEFAULT_CHANNEL_HOURS = 24
"""
How much of a channel is read when the caller does not say.

**SPEC 18.7's prefilter is the mechanism, not an optimisation.** At 250-300 us a
description, draining a large channel unbounded runs to minutes, and an
unbounded default is the one that looks broken. A caller that wants everything
passes `hours=0` and gets it, with the cost it implies.
"""

NO_DESCRIPTION = "(no description: the publisher's message template is not installed)"
"""
Last resort, when there is no template *and* no structured data either.

SPEC 18.5's degradation path proper is the `EventData` fields, which are
strictly more useful than Event Viewer's own "The description for Event ID ...
cannot be found". This string is for the event that has neither, and it is
measured rather than hypothetical: 3.0% of a real Application channel had no
template at all.
"""


def format_entry(ts: str, level: int, provider: str, event_id: int,
                 message: str | None) -> str:
    """
    One event as SPEC 18.2 lines.

    `ts` is the **complete** timestamp, `Z` included -- what
    `wevtapi.filetime_to_utc_iso` returns. It was briefly this function's job to
    append the `Z`, lifted from the stage-A scaffold where the timestamps came
    from PowerShell without one, and the result was `...218559ZZ`: a line that
    still *detected* as `iso_t_dot_z`, because the format matches at line start
    and the span is fixed width, and then carried a stray `Z` at the head of
    every message. It indexed, it sorted, it was wrong on screen. Owning the
    whole timestamp here removes the seam rather than documenting it.

        2026-11-29T14:03:22.123456Z  ERROR  Service Control Manager[7036]  The ...
          second physical line of the description

    **The indentation of continuation lines is the whole of SPEC 18.2 rule 2**,
    and it is what makes the format safe against a description that itself
    contains a date: detection and line splitting both anchor at line start, so
    an indented line can never open an entry. Nothing in the message body needs
    escaping or sanitising as a result, which is why this is string work rather
    than a serialiser.

    Blank lines are dropped rather than indented. Event Log descriptions are
    full of them and each one costs a display row (`session.rowshape` counts
    physical lines), so keeping them would make every row of a merged view
    taller for no information.
    """
    word = SEVERITY_WORD.get(level, "INFO")
    body = (message or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.rstrip() for ln in body.split("\n")]
    lines = [ln for ln in lines if ln.strip()]
    if not lines:
        lines = [NO_DESCRIPTION]
    head = f"{ts}  {word}  {provider}[{event_id}]  {lines[0]}"
    return "\n".join([head] + [f"  {ln}" for ln in lines[1:]])


def event_data_fields(xml: str, limit: int = 24) -> str:
    """
    `EventData` as ``name=value`` pairs -- SPEC 18.5's degradation path.

    `str.find` rather than an XML parser, because this runs per event on the
    ingest path and a parser would cost more than the render that produced the
    document. Unnamed `<Data>` elements are numbered, which is what Event
    Viewer's own `%1`/`%2` insertions refer to.
    """
    out: list[str] = []
    at = xml.find("<EventData")
    if at < 0:
        return ""
    end = xml.find("</EventData>", at)
    if end < 0:
        end = len(xml)
    pos, anon = at, 0
    while len(out) < limit:
        i = xml.find("<Data", pos, end)
        if i < 0:
            break
        gt = xml.find(">", i)
        if gt < 0:
            break
        tag = xml[i:gt]
        close = xml.find("</Data>", gt)
        value = xml[gt + 1: close] if close > 0 else ""
        name = ""
        name_at = tag.find("Name=")
        if name_at >= 0:
            # Match the opening quote and look for the same character, rather
            # than assuming double. `EvtRender` emits double quotes and always
            # has, so this costs nothing -- but XML permits either, and the
            # failure of assuming was silent: the field came out numbered
            # instead of named, which reads as a quirk of the event.
            q = tag[name_at + 5: name_at + 6]
            if q in (chr(34), "'"):
                name_end = tag.find(q, name_at + 6)
                if name_end > 0:
                    name = tag[name_at + 6: name_end]
        if not name:
            anon += 1
            name = str(anon)
        value = " ".join(value.split())
        if value:
            out.append(f"{name}={value}")
        pos = (close + 7) if close > 0 else gt + 1
    return "  ".join(out)


def looks_like_file(locator: str) -> bool:
    """
    Whether a locator names a saved log rather than a channel.

    Suffix *and* existence, not either alone: `Application` is a real channel
    and `Application.evtx` in the working directory is a real file, and getting
    this wrong means querying a channel that does not exist and reporting it as
    missing when the user pointed at a file that does.
    """
    text = str(locator)
    if not text.lower().endswith(".evtx"):
        return False
    try:
        return Path(text).is_file()
    except OSError:
        return False


def _filter_key(xpath: str | None, describe: bool, max_events: int) -> str:
    """
    A short digest of everything that changes *what the spill contains*.

    SPEC 18.7: two spills over one channel with different windows are different
    data, so the prefilter belongs in the cache key. `describe` belongs for the
    same reason -- a spill of structured fields is not a spill of descriptions.
    """
    payload = f"{xpath or ''}|{int(describe)}|{int(max_events)}"
    return hashlib.blake2b(payload.encode("utf-8"), digest_size=6).hexdigest()


class EventLogSource(LogSource):
    """
    A channel or a saved ``.evtx``, exposed as the text spill it renders to.

    ``size``, ``read_range`` and ``identity`` all delegate to an inner
    ``FileSource`` over the spill, exactly as ``GzipSource`` does and for the
    same reason: those are the bytes the index describes and the view paints, so
    answering for the channel instead would make ``identity().size`` disagree
    with ``size()`` and quietly break SPEC 5.4's sidecar validation.
    """

    declared_format = DECLARED_FORMAT

    def __init__(
        self,
        locator: str,
        *,
        is_file: bool | None = None,
        xpath: str | None = None,
        hours: float | None = None,
        min_level: int = 0,
        max_events: int = 0,
        describe: bool = True,
        reuse: bool | None = None,
        source_id: SourceId | None = None,
        meta: SourceMeta | None = None,
        cache_directory: Path | str | None = None,
        progress: Callable[[int], bool] | None = None,
    ) -> None:
        self.locator = str(locator)
        self.is_file = looks_like_file(locator) if is_file is None else bool(is_file)
        self.describe = bool(describe)
        self.max_events = int(max_events)
        """
        A bound on the **first import**, not on the spill.

        The dialog calls it "stop after", and that is what it means: a reader
        opening a large channel should not be made to wait for all of it at
        250-300 us an event (SPEC 18.5). Once the spill exists, a catch-up or
        a follow appends past this number, because a reader following a log
        has asked for what happens next -- see `drain_into_spill`.
        """
        self._progress = progress
        self.reuse = self.is_file if reuse is None else bool(reuse)
        """
        Whether an existing spill at `spill_path()` may be served as-is.

        Defaults to the rule `spill_path` explains: a **file** cannot change
        under its key, so reuse is free; a **channel** can, and until M10c's
        bookmark gives a correct resume point reusing one would mean never
        seeing a new event.

        **Why it is a parameter rather than that rule alone.** The expensive
        work has to happen off the GUI thread, and the way this application
        does that is `session.prepare` -- which renders and indexes, and is
        then followed by the session opening the same locator on the GUI
        thread expecting a cache hit (SPEC 5.3). A channel that refused to
        reuse would render **twice**, the second time on the thread we were
        trying to keep free. So the caller that knows the render just
        happened says so. A staleness window would have been the other
        option and is a guess; this is a fact the caller already has.
        """

        self.xpath = xpath if xpath is not None else build_xpath(
            hours=DEFAULT_CHANNEL_HOURS if (hours is None and not self.is_file) else hours,
            min_level=min_level,
        )

        kind = SourceKind.EVTX if self.is_file else SourceKind.EVENT_CHANNEL
        name = Path(self.locator).stem if self.is_file else self.locator
        self.id = source_id or make_source_id(f"evt:{self.locator}")
        self.meta = meta or SourceMeta(
            display_name=name,
            kind=kind,
            origin=self.locator,
            alias=name.rsplit("/", 1)[-1] or name,
        )
        self.meta.kind = kind
        self.meta.origin = self.meta.origin or self.locator
        self.report = OpenReport()

        self.cache_directory = Path(cache_directory) if cache_directory else cache_dir()
        self._inner: FileSource | None = None
        self._spill: Path | None = None
        self.events = 0
        self.missing_descriptions = 0
        self.gaps = 0
        """
        How many times this channel reported records it will never see.

        Counted on the source rather than only on the watcher, because a gap
        can be discovered at `open` -- the channel wrapped while LogWeave was
        closed -- which is before any watcher exists (SPEC 18.6).
        """
        self._watcher: EventLogWatcher | None = None

    # -- the spill ---------------------------------------------------------

    def spill_path(self) -> Path:
        """
        Where the rendered text lives, keyed by everything that changes it.

        A **file** locator keys on path, size and mtime like a decompressed gzip
        (SPEC 5.4): the source cannot change under the key, so the spill is
        reusable across sessions and the second open is free.

        A **channel** has no mtime to key on, and keys on its name, prefilter
        and format version. SPEC 18.3 wants that spill *durable* -- it then
        retains records the channel itself has overwritten at its size cap --
        but durability without a resume bookmark would mean never seeing a new
        event, so **M10b rebuilds a channel spill on every open** and M10c makes
        it durable when `EvtCreateBookmark` gives it a correct resume point.
        """
        fkey = _filter_key(self.xpath, self.describe, self.max_events)
        if self.is_file:
            path = Path(self.locator)
            try:
                stat = path.stat()
            except OSError as exc:
                raise SourceError(
                    f"Cannot open {path}: {exc.strerror or exc}", origin=self.meta.origin
                ) from exc
            canonical = (str(path.resolve()).casefold() if sys.platform == "win32"
                         else str(path.resolve()))
            key = hashlib.blake2b(canonical.encode("utf-8", "surrogateescape"),
                                  digest_size=16).hexdigest()
            stem = f"evtx-{key}-{stat.st_size}-{stat.st_mtime_ns}"
        else:
            key = hashlib.blake2b(self.locator.casefold().encode("utf-8"),
                                  digest_size=16).hexdigest()
            stem = f"evt-{key}"
        return self.cache_directory / f"{stem}-v{RENDER_FORMAT_VERSION}-{fkey}.log"

    def _render_into(self, fh, events: list, sysvals, msgs, xml,
                     bookmark=None) -> int:
        """
        Write one batch of events as spill lines. Returns how many.

        The **one** place an event becomes text, shared by the first render
        and by every later append. Two code paths producing the same format
        would be the obvious way to write this and the obvious way for a
        followed channel to drift out of shape from its own history -- the
        spill is a single file that both paths extend, so a disagreement
        about the line shape is a file the indexer reads two ways.

        The bookmark is advanced **per event**, inside the loop, so a crash
        leaves it describing the last line actually written rather than the
        last batch requested.
        """
        from . import wevtapi as W

        written = 0
        for ev in events:
            try:
                prov, eid, lvl, ft, _rid = sysvals.render(ev)
                text = msgs.describe(ev, prov) if msgs else None
                if text is None:
                    # SPEC 18.5: no template, or descriptions off. The
                    # structured fields say more than an error would.
                    text = event_data_fields(xml.render(ev))
                fh.write(format_entry(
                    W.filetime_to_utc_iso(ft), lvl, prov or "?", eid, text))
                fh.write("\n")
                if bookmark is not None:
                    W.update_bookmark(bookmark, ev)
                written += 1
            finally:
                W.close(ev)
        return written

    def drain_into_spill(self, handle, bookmark) -> int:
        """
        Drain everything available from `handle` onto the end of the spill.

        Called on the subscription thread (`EventLogWatcher`) and by
        `_catch_up`. Returns the number of events appended, which is what
        tells the watcher whether there is anything to announce.

        **`max_events` does not apply here, and must not.** It caps the first
        *import* so a reader is not left waiting on a huge channel (SPEC
        18.7); capping a catch-up would leave a backlog that never clears, and
        capping the follow would quietly stop a tail at a round number. The
        spill grows past the cap as the channel does, which is what a reader
        asking to follow a log has asked for.

        **The flush is the publication.** SPEC 7.3's ordering is what makes
        this lock-free, and it is one line: the bytes are flushed to the OS
        before the caller is allowed to tell anyone the file grew, so a reader
        that acts on that news can only ever see complete bytes. `fsync` is
        deliberately *not* called -- the invariant is visibility to another
        reader of the same file, which `flush` gives, and durability across
        power loss is not something a cache of a Windows channel owes anyone.
        """
        target = self._spill
        if target is None:
            return 0
        from . import wevtapi as W

        sysvals = W.SystemValues()
        msgs = W.Messages() if self.describe else None
        xml = W.XmlRender()
        written = 0
        try:
            with open(target, "a", encoding="utf-8", newline="\n") as fh:
                while True:
                    batch = W.next_batch(handle)
                    if not batch:
                        break
                    written += self._render_into(fh, batch, sysvals, msgs,
                                                 xml, bookmark)
                fh.flush()
        finally:
            if msgs:
                msgs.close()
            sysvals.close()
        if written:
            self.events += written
            # After the flush, never before: a bookmark naming a record whose
            # line is not on disk would resume past it and lose the line.
            self.write_bookmark(W.render_bookmark(bookmark))
        return written

    # -- the resume point (SPEC 18.6) --------------------------------------

    def bookmark_path(self) -> Path:
        """
        Where the resume point lives: `<spill>.bookmark`.

        **A neighbouring file, not a header inside the spill.** SPEC 18.3 said
        the spill would carry its bookmark 'in a header', which cannot work:
        the spill's whole value is that it is an ordinary log file the existing
        `FileSource` and indexer serve unchanged, and a header is either a line
        that detection has to be taught to skip or an entry the reader sees.
        Outside the file it costs one `stat` and changes nothing about the
        format. `spillcache` deletes the two together.
        """
        spill = self._spill or self.spill_path()
        return spill.with_name(spill.name + ".bookmark")

    def read_bookmark(self) -> str:
        """The saved resume point, or `""` if there is not one."""
        try:
            text = self.bookmark_path().read_text(encoding="utf-8")
        except OSError:
            return ""
        return text if "<BookmarkList" in text else ""

    def write_bookmark(self, xml: str) -> None:
        """
        Replace the resume point, atomically.

        Written to a temporary file and renamed, for the reason every other
        commit in this codebase is: a bookmark half-overwritten by a crash is
        unparseable, and an unparseable bookmark is a silent re-render of a
        channel whose history we were holding.
        """
        if not xml:
            return
        path = self.bookmark_path()
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_text(xml, encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)

    def _write_spill(self, target: Path) -> tuple[int, int]:
        """
        Drain the locator into ``target``. Returns ``(events, missing)``.

        Written to a ``.part`` file and renamed on completion, which is the
        commit: a crash, a cancel or a full disk leaves only the partial file,
        so the presence of ``target`` means a *complete* render and a later
        session may reuse it. A partial read presented as complete is NFR-21's
        worst case and PRD R9.
        """
        from . import wevtapi as W

        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        query = W.open_query(self.locator, is_file=self.is_file, xpath=self.xpath)
        sysvals = W.SystemValues()
        msgs = W.Messages() if self.describe else None
        xml = W.XmlRender()
        events = 0
        cancelled = False
        # A bookmark from the first render too, not only from later appends:
        # it is what makes the spill resumable at all (SPEC 18.3), and a
        # channel rendered once without one would be re-rendered on every
        # open, paying 250-300 us an event again each time (SPEC 18.5).
        bookmark = W.create_bookmark() if not self.is_file else None
        try:
            with open(partial, "w", encoding="utf-8", newline="\n") as fh:
                while not (self.max_events and events >= self.max_events):
                    batch = W.next_batch(query)
                    if not batch:
                        break
                    if self.max_events:
                        room = self.max_events - events
                        if len(batch) > room:
                            for extra in batch[room:]:
                                W.close(extra)
                            batch = batch[:room]
                    events += self._render_into(fh, batch, sysvals, msgs, xml,
                                                bookmark)
                    if self._progress is not None and not self._progress(events):
                        cancelled = True
                        break
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        finally:
            missing = msgs.missing if msgs else events
            if msgs:
                msgs.close()
            sysvals.close()
            W.close(query)

        if cancelled:
            partial.unlink(missing_ok=True)
            if bookmark is not None:
                W.close(bookmark)
            raise SourceError(f"Reading {self.locator} was cancelled",
                              origin=self.meta.origin)
        os.replace(partial, target)
        if bookmark is not None:
            # After the rename, which is the commit: a bookmark for a spill
            # that never became one would resume into a file that is not there.
            if events:
                self.write_bookmark(W.render_bookmark(bookmark))
            W.close(bookmark)
        return events, missing

    # -- LogSource ---------------------------------------------------------

    def open(self) -> OpenReport:
        if self._inner is not None:
            return self.report

        target = self.spill_path()
        self._spill = target
        # **SPEC 18.3's durable spill, which M10c is what makes real.** A
        # channel spill holds records the channel itself has overwritten, so
        # throwing it away at every open would discard the best property this
        # feature has. The condition is a *bookmark*, not a clock: with one we
        # know exactly where this file stopped and can continue; without one
        # reusing it would mean guessing, which is how you get a file that
        # looks continuous and is not.
        resume = ""
        if self.reuse and target.exists():
            # The caller has just rendered this and is telling us so, which
            # also means there is nothing to catch up on -- the bookmark it
            # left describes the end of the file we are about to serve. Asking
            # the channel again here appended the whole remainder of it on top
            # of a spill that was already current.
            note = f"Reusing the rendered copy at {target}."
        elif not self.is_file and (resume := self.read_bookmark()) and \
                target.exists():
            note = (f"Continuing the saved copy of {self.locator} "
                    f"({target.stat().st_size / 1e6:.1f} MB) from its bookmark.")
        else:
            self.write_bookmark_clear()
            target.unlink(missing_ok=True)
            self.events, self.missing_descriptions = self._write_spill(target)
            note = (f"Rendered {self.events} events from {self.locator} "
                    f"to {target}.")
            if self.missing_descriptions and self.describe:
                note += (f" {self.missing_descriptions} had no message template "
                         f"and show their structured fields instead.")

        inner = FileSource(
            target,
            source_id=self.id,
            meta=self.meta,
            # We wrote these bytes, so the encoding is declared rather than
            # sniffed -- SPEC 18.2 rule 4. One fewer thing that can be wrong
            # about a file nobody else writes.
            encoding_override="utf-8",
        )
        self.report = inner.open()
        self._inner = inner

        if resume:
            # Catch up before anyone reads it. The events between the
            # bookmark and now are history as far as the reader is concerned,
            # and arriving as a *follow* tick would show them as new activity
            # -- and would not arrive at all for a reader who never turns
            # following on.
            caught, gap = self._catch_up()
            if gap:
                note += f" {gap}"
            elif caught:
                note += f" Added {caught} events since it was last read."

        self.report.note = (self.report.note + " " + note).strip()
        # A saved file cannot grow; a channel can, and now does (SPEC 18.6).
        self.report.can_follow = not self.is_file
        return self.report

    def write_bookmark_clear(self) -> None:
        """
        Drop a stale resume point, because the spill it described is going.

        Called on the path that re-renders from scratch. Leaving the old
        bookmark would make the *next* open resume from a point the new spill
        has never reached and append on top of it -- a file with a hole in the
        middle and no sign of one.
        """
        self.bookmark_path().unlink(missing_ok=True)

    def _catch_up(self) -> tuple[int, str]:
        """
        Append what has happened since the bookmark. Returns `(events, gap)`.

        **A subscription, not a query.** `EvtQuery` has no bookmark parameter;
        `EvtSubscribe` with `StartAfterBookmark` delivers the backlog *first*
        and then future events, so one mechanism serves both the catch-up and
        the follow. This drains the backlog and closes the subscription;
        `watch` opens a fresh one from the bookmark this just advanced, which
        then has nothing waiting on it.

        `gap` is non-empty when `EvtSubscribeStrict` refused -- the channel
        overwrote the record we stopped at. The caller shows it; nothing can
        fix it.
        """
        from . import wevtapi as W

        saved = self.read_bookmark()
        if not saved:
            return 0, ""
        signal = W.SignalEvent()
        bookmark = W.create_bookmark(saved)
        subscription = None
        try:
            try:
                subscription = W.subscribe(self.locator, signal,
                                           xpath=self.xpath,
                                           bookmark=bookmark, strict=True)
            except SourceError as exc:
                if exc.recoverable:
                    raise
                # The gap case. The saved spill keeps the history it has, and
                # the bookmark goes: resuming from it is exactly what is no
                # longer possible, and a later open must re-render rather than
                # silently stitch across the hole.
                self.gaps += 1
                self.write_bookmark_clear()
                return 0, str(exc)
            added = self.drain_into_spill(subscription, bookmark)
            return added, ""
        finally:
            if subscription is not None:
                W.close(subscription)
            W.close(bookmark)
            signal.close()

    def index_path(self) -> Path | None:
        """
        The spill is what gets indexed and cached, not the locator.

        A channel has no path at all, so this is not a tidying-up: `Path("System")
        .stat()` raises, and the sidecar has nothing to key on without it
        (SPEC 18.10 item b).
        """
        return self._spill

    def _require_inner(self) -> FileSource:
        if self._inner is None:
            raise SourceError(f"{self.locator} is not open", origin=self.meta.origin)
        return self._inner

    def size(self) -> int:
        return self._require_inner().size()

    def read_range(self, start: int, end: int) -> bytes:
        return self._require_inner().read_range(start, end)

    def decode_range(self, start: int, end: int) -> str:
        return self._require_inner().decode_range(start, end)

    def find(self, needle: bytes, start: int, end: int) -> int:
        """Delegated so NFR-10's in-place search applies to the spill too."""
        return self._require_inner().find(needle, start, end)

    def identity(self) -> SourceIdentity:
        return self._require_inner().identity()

    def data_start(self) -> int:
        return self._inner.data_start() if self._inner else 0

    @property
    def encoding_info(self) -> EncodingInfo:
        return self._inner.encoding_info if self._inner else EncodingInfo()

    def watch(self, on_change: Callable[[ChangeEvent], None]) -> Watcher | None:
        """
        Follow a live channel. None for a saved file, which cannot grow.

        The watcher owns a thread, a subscription and the append end of the
        spill -- see `EventLogWatcher` for why that is a relaxation of SPEC
        7.4 rather than a violation of it.
        """
        if self.is_file or self._inner is None:
            return None
        watcher = EventLogWatcher(self, on_change)
        watcher.start()
        self._watcher = watcher
        return watcher

    def close(self) -> None:
        # Before the inner source: the watcher appends to the file the inner
        # source has mapped, so stopping it second would leave a thread
        # writing to a spill nothing is reading.
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None
        if self._inner is not None:
            self._inner.close()
            self._inner = None

    def __repr__(self) -> str:
        kind = "file" if self.is_file else "channel"
        return f"EventLogSource({self.locator!r}, {kind}, spill={self._spill})"


def build_xpath(hours: float | None = None, min_level: int = 0) -> str | None:
    """
    SPEC 18.7's prefilter, as the XPath ``EvtQuery`` evaluates.

    **Windows filters before the records reach this process**, which is the only
    mitigation that works on a channel of any size: the cost this avoids is
    250-300 us of rendering an event we were going to throw away.

    `min_level` is a *floor on severity*, and Windows' level numbers **descend**
    -- 1 is Critical and 5 is Verbose -- so "warning and above" is `Level <= 3`
    and not `>=`. A `>=` here would silently keep the wrong half, which is the
    kind of filter that looks like it works.
    """
    clauses = []
    if hours:
        clauses.append(f"TimeCreated[timediff(@SystemTime) <= {int(hours * 3_600_000)}]")
    if min_level:
        # Level 0 is LogAlways and is never filtered out by a severity floor.
        clauses.append(f"(Level <= {int(min_level)} and Level > 0 or Level = 0)")
    if not clauses:
        return None
    return "*[System[" + " and ".join(clauses) + "]]"


# ---------------------------------------------------------------------------
# following a live channel -- SPEC 18.6, M10c
# ---------------------------------------------------------------------------

WAIT_MS = 500
"""
How long the subscription thread blocks before checking whether to stop.

`INFINITE` would be the natural wait and would make `stop()` take as long as
the next event, which on a quiet channel is unbounded. 500 ms costs two wakes a
second on an idle channel -- a `WaitForSingleObject` timeout, nothing more --
and bounds shutdown to half a second.
"""


class EventLogWatcher(Watcher):
    """
    One thread, owning one subscription, appending to one spill.

    **This thread writes, and that is a deliberate relaxation of SPEC 7.4.**
    `source.poller` does the least it possibly can -- note which source moved,
    set a flag -- because for a file the owning thread can look at the file
    itself afterwards. A subscription cannot work that way: the records are
    reachable *only* through the subscription handle, so if the thread holding
    it does not drain and serialise them, nothing can.

    The safety argument is SPEC 7.3's, and it is what makes this sound with no
    lock:

    * this thread is the **only** writer, and it only ever **appends**;
    * it flushes before it says anything, so the bytes exist before the extent
      that covers them is visible;
    * the owner thread only ever reads **below** the extent it last saw;
    * so a reader can never be handed a range that is not fully written, and
      `index.appending.safe_end`'s partial-line rule is untouched.

    The ingest cost therefore lands off the UI thread, which gives NFR-8 a
    *better* guarantee here than files get: a rendering backlog shows up as
    latency before new rows appear, never as a stalled frame.
    """

    def __init__(self, source: EventLogSource,
                 on_change: Callable[[ChangeEvent], None]) -> None:
        self.source = source
        self.on_change = on_change
        self.appended = 0
        self.gaps = 0
        self.error = ""
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name=f"evt-{source.locator}"[:48], daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """
        Ask the thread to finish and wait for it.

        Joined rather than abandoned, because it holds a file open for append:
        a thread still writing to the spill after the session believes the
        source closed would append to a file nothing is reading and leave the
        bookmark describing records the spill does not contain.
        """
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=WAIT_MS * 4 / 1000.0)

    def _pump(self, subscription, bookmark, gapped: bool) -> bool:
        """
        Drain, append, and announce. Returns the still-pending gapped flag.

        The flag is consumed by the announcement rather than cleared when the
        gap is discovered: a gap is only worth reporting alongside the records
        that follow it, and until something arrives there is no row for the
        reader to be pointed at.
        """
        added = self.source.drain_into_spill(subscription, bookmark)
        if not added:
            return gapped
        self.appended += added
        self.on_change(ChangeEvent(
            source_id=self.source.id,
            kind=ChangeKind.GAPPED if gapped else ChangeKind.APPENDED,
            size=self.source.size(),
            note=self.error if gapped else ""))
        return False

    # -- the thread --------------------------------------------------------

    def _run(self) -> None:
        from . import wevtapi as W

        signal = None
        subscription = None
        bookmark = None
        try:
            signal = W.SignalEvent()
            saved = self.source.read_bookmark()
            bookmark = W.create_bookmark(saved) if saved else None
            gapped = False

            if bookmark is not None:
                try:
                    subscription = W.subscribe(
                        self.source.locator, signal, xpath=self.source.xpath,
                        bookmark=bookmark, strict=True)
                except SourceError as exc:
                    # SPEC 18.6: `Strict` refusing *is* the gap report. Falling
                    # back to a non-strict resume here would be the one thing
                    # worth avoiding -- it closes the hole by pretending the
                    # nearest surviving record is the next one.
                    if not exc.recoverable:
                        gapped = True
                        W.close(bookmark)
                        bookmark = None
                        self.gaps += 1
                        self.error = str(exc)
                    else:
                        raise
            if subscription is None:
                subscription = W.subscribe(
                    self.source.locator, signal, xpath=self.source.xpath,
                    bookmark=None, strict=False)
            if bookmark is None:
                bookmark = W.create_bookmark()

            # **Drain once before waiting on anything.** Measured: a
            # subscription created with `StartAfterBookmark` has its backlog
            # available to `EvtNext` immediately and does **not** set the
            # signal handle for it -- the handle is only set for events that
            # arrive after the subscription exists. A loop that drained only
            # on a signal therefore read the backlog never, which is the
            # whole of the catch-up this milestone is about.
            gapped = self._pump(subscription, bookmark, gapped)

            while not self._stop.is_set():
                if not signal.wait(WAIT_MS):
                    continue
                # Reset **before** draining, not after. An event arriving
                # during the drain re-signals the handle, so the next wait
                # returns at once and we drain again -- possibly finding
                # nothing, which costs one call. Resetting afterwards would
                # clear exactly that notification and hold the new records
                # until something else happened on the channel.
                signal.reset()
                gapped = self._pump(subscription, bookmark, gapped)
        except BaseException as exc:                    # noqa: BLE001
            # A thread that dies silently looks exactly like a channel that
            # went quiet, which is the worst way for this to fail. The message
            # is kept for the source to report; `UNREACHABLE` is the honest
            # kind, because the channel may well come back.
            self.error = str(exc)
            try:
                self.on_change(ChangeEvent(
                    source_id=self.source.id, kind=ChangeKind.UNREACHABLE,
                    note=f"following {self.source.locator} stopped: {exc}"))
            except Exception:                           # noqa: BLE001, S110
                pass
        finally:
            for handle in (subscription, bookmark):
                if handle is not None:
                    W.close(handle)
            if signal is not None:
                signal.close()

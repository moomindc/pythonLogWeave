"""
`EventLogSource` and the source factory -- SPEC 18.1, 18.2, 18.10; M10b.

Most of this runs on every platform, because most of it is the spill *format*
and the factory's dispatch -- neither needs Windows, and the format is the part
whose mistakes are expensive and quiet (SPEC 18.11 found two of them).
"""

from __future__ import annotations

import gzip
import sys
from pathlib import Path

import numpy as np
import pytest

from logweave.source import factory
from logweave.source.eventlog import (
    DECLARED_FORMAT,
    NO_DESCRIPTION,
    RENDER_FORMAT_VERSION,
    SEVERITY_WORD,
    EventLogSource,
    build_xpath,
    event_data_fields,
    format_entry,
    looks_like_file,
)

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32", reason="needs the Windows Event Log service"
)

TS = "2026-11-29T14:03:22.123456Z"


@pytest.fixture(scope="module")
def evtx_file(tmp_path_factory):
    """
    A real saved `.evtx`, exported once for the module.

    Filtered to the last hour at export time rather than afterwards: an
    unfiltered `wevtutil epl` of the System channel is tens of megabytes on a
    machine that has been up a while, and the only thing these tests need from
    it is that it is genuinely an `.evtx` and genuinely readable.
    """
    import subprocess

    if sys.platform != "win32":
        pytest.skip("needs wevtutil")
    target = tmp_path_factory.mktemp("evtx") / "Saved.evtx"
    query = ("*[System[TimeCreated[timediff(@SystemTime) <= 3600000]]]")
    done = subprocess.run(
        ["wevtutil", "epl", "System", str(target),
         f'/q:{query}', "/ow:true"],
        capture_output=True, text=True, check=False)
    if not target.exists() or target.stat().st_size == 0:
        pytest.skip(f"wevtutil could not export: {done.stderr.strip()[:120]}")
    return target


# ---------------------------------------------------------------------------
# the spill line format -- SPEC 18.2
# ---------------------------------------------------------------------------

def test_format_entry_takes_a_complete_timestamp():
    """
    **Regression.** `format_entry` was lifted from the stage-A scaffold, where
    the timestamps came from PowerShell without a `Z`, and it appended one. The
    production path feeds it `wevtapi.filetime_to_utc_iso`, which already
    includes the `Z` -- so every line came out `...123456ZZ`.

    What makes it worth a test rather than a fix is how it failed: the line
    still **detected** as `iso_t_dot_z`, because detection anchors at line start
    and the span is fixed width, so it indexed, sorted and ordered correctly
    while every message on screen began with a stray `Z`.
    """
    line = format_entry(TS, 2, "Service Control Manager", 7036, "It stopped.")
    assert line.startswith(TS + "  ")
    assert "ZZ" not in line
    assert line == f"{TS}  ERROR  Service Control Manager[7036]  It stopped."


def test_continuation_lines_are_indented_so_they_cannot_open_an_entry():
    """
    SPEC 18.2 rule 2. Indentation is what makes the format safe against a
    description that itself contains a date -- and real ones do.
    """
    line = format_entry(TS, 4, "P", 1, "first\n2026-01-01 looks like a timestamp\nthird")
    rows = line.split("\n")
    assert rows[0].startswith(TS)
    assert rows[1] == "  2026-01-01 looks like a timestamp"
    assert rows[2] == "  third"
    assert not any(r[:1].isdigit() for r in rows[1:]), "no continuation may open an entry"


def test_blank_lines_in_a_description_are_dropped():
    """
    Each physical line costs a display row (`session.rowshape`), and Event Log
    descriptions are full of blank ones.
    """
    line = format_entry(TS, 4, "P", 1, "one\n\n\n   \ntwo")
    assert line.split("\n") == [f"{TS}  INFO  P[1]  one", "  two"]


def test_crlf_in_a_description_does_not_produce_empty_rows():
    assert format_entry(TS, 4, "P", 1, "a\r\nb") == f"{TS}  INFO  P[1]  a\n  b"


def test_an_event_with_nothing_to_say_still_produces_one_entry():
    line = format_entry(TS, 4, "P", 1, None)
    assert line == f"{TS}  INFO  P[1]  {NO_DESCRIPTION}"
    assert "\n" not in line


@pytest.mark.parametrize("level,word", [
    (0, "NOTICE"), (1, "CRITICAL"), (2, "ERROR"),
    (3, "WARNING"), (4, "INFO"), (5, "DEBUG"),
])
def test_every_windows_level_maps_to_a_severity_word(level, word):
    assert SEVERITY_WORD[level] == word
    assert format_entry(TS, level, "P", 1, "x").split("  ")[1] == word


def test_log_always_sits_below_the_warning_floor():
    """
    SPEC 18.2's one judgement call. `LogAlways` means "record this whatever the
    configured level" -- a statement about filtering, not severity -- and the
    events using it are normal-but-mandatory. Mapping it at or above WARNING
    would colour a whole channel, which is the defect M7's correction fixed.
    """
    from logweave.index.severity import Severity

    assert Severity.NOTICE < Severity.WARNING
    assert SEVERITY_WORD[0] == "NOTICE"


def test_the_spill_reaches_the_vectorised_path(tmp_path):
    """
    The format is only worth anything if it detects, and detects *fast*. Checked
    end to end through the real detector rather than by eye, over a corpus with
    multi-line descriptions -- which is what backlog item 16 choked on.
    """
    from logweave.index.detect import detect
    from logweave.index.lines import split_lines

    body = "\n".join(
        format_entry(f"2026-11-29T10:{i // 60:02d}:{i % 60:02d}.000000Z",
                     2 if i % 5 else 4, "Provider-Name", 7036,
                     "something happened\n" + "\n".join(f"detail {d}" for d in range(12)))
        for i in range(200)
    ).encode() + b"\n"
    buf = np.frombuffer(body, dtype=np.uint8)
    starts, lens = split_lines(buf)
    det = detect(body, buf, starts, lens)
    assert det.ok and det.fmt.name == DECLARED_FORMAT
    assert det.fast_path


# ---------------------------------------------------------------------------
# the degradation path -- SPEC 18.5
# ---------------------------------------------------------------------------

def test_event_data_fields_renders_named_values():
    xml = ('<Event><System/><EventData>'
           '<Data Name="param1">Print Spooler</Data>'
           '<Data Name="param2">running</Data></EventData></Event>')
    assert event_data_fields(xml) == "param1=Print Spooler  param2=running"


def test_unnamed_data_elements_are_numbered_as_the_template_refers_to_them():
    xml = "<Event><EventData><Data>alpha</Data><Data>beta</Data></EventData></Event>"
    assert event_data_fields(xml) == "1=alpha  2=beta"


def test_named_data_is_read_whichever_quote_style_the_xml_uses():
    """
    `EvtRender` emits double quotes and always has, so this is belt and braces
    -- but the cost of assuming was a *silent* downgrade to a numbered field,
    which reads as a quirk of the event rather than a bug in the reader.
    """
    for q in (chr(34), "'"):
        xml = (f"<Event><EventData><Data Name={q}param1{q}>value</Data>"
               "</EventData></Event>")
        assert event_data_fields(xml) == "param1=value"


def test_event_data_collapses_whitespace_so_a_value_cannot_add_rows():
    """
    A value containing newlines would otherwise inject *unindented* lines into
    the spill, and an unindented line opens an entry -- one event becoming
    several rows with no timestamp of their own.
    """
    xml = "<Event><EventData><Data Name='a'>one\ntwo   three</Data></EventData></Event>"
    out = event_data_fields(xml)
    assert out == "a=one two three"
    assert "\n" not in out


def test_no_event_data_is_empty_rather_than_an_error():
    assert event_data_fields("<Event><System/></Event>") == ""


def test_event_data_is_capped():
    xml = ("<Event><EventData>"
           + "".join(f"<Data Name='k{i}'>v</Data>" for i in range(100))
           + "</EventData></Event>")
    assert event_data_fields(xml, limit=5).count("=") == 5


# ---------------------------------------------------------------------------
# the prefilter -- SPEC 18.7
# ---------------------------------------------------------------------------

def test_a_severity_floor_uses_a_descending_comparison():
    """
    Windows' level numbers **descend** -- 1 is Critical, 5 is Verbose -- so
    "warning and above" is `Level <= 3`. A `>=` here keeps exactly the wrong
    half and is the kind of filter that looks like it works.
    """
    x = build_xpath(min_level=3)
    assert "Level <= 3" in x
    assert ">=" not in x


def test_log_always_survives_a_severity_floor():
    """Level 0 means "always record"; a severity floor must not discard it."""
    assert "Level = 0" in build_xpath(min_level=3)


def test_a_time_window_is_expressed_in_milliseconds():
    assert "timediff(@SystemTime) <= 86400000" in build_xpath(hours=24)


def test_no_window_and_no_floor_is_no_filter_at_all():
    assert build_xpath() is None
    assert build_xpath(hours=0, min_level=0) is None


# ---------------------------------------------------------------------------
# locators and cache keys -- SPEC 18.1, 18.3
# ---------------------------------------------------------------------------

def test_a_channel_name_is_not_mistaken_for_a_file(tmp_path):
    assert not looks_like_file("Application")
    assert not looks_like_file("Microsoft-Windows-Kernel-General/Operational")
    # The suffix alone is not enough: a channel could be named anything, and a
    # path that does not exist must not be queried as a channel either.
    assert not looks_like_file(str(tmp_path / "absent.evtx"))
    real = tmp_path / "saved.evtx"
    real.write_bytes(b"not really an evtx, but it is a file")
    assert looks_like_file(str(real))


def test_one_class_serves_both_locators():
    """SPEC 18.1: the premise for not having two source classes."""
    from logweave.source.base import SourceKind

    chan = EventLogSource("System", is_file=False)
    assert chan.meta.kind == SourceKind.EVENT_CHANNEL
    assert type(chan).__name__ == "EventLogSource"
    assert chan.declared_format == DECLARED_FORMAT


def test_a_channel_is_bounded_by_default_and_unbounded_on_request():
    """
    SPEC 18.7 is the *mechanism*, not an optimisation: at 250-300 us a
    description an unbounded drain runs to minutes, and the unbounded default is
    the one that looks broken.
    """
    assert "timediff" in EventLogSource("System", is_file=False).xpath
    assert EventLogSource("System", is_file=False, hours=0).xpath is None


def test_a_different_prefilter_is_a_different_spill(tmp_path):
    """
    SPEC 18.3: two spills over one channel with different windows hold different
    data, so the filter belongs in the key. Sharing one would serve a 24-hour
    render to a reader who asked for a week.
    """
    a = EventLogSource("System", is_file=False, hours=1, cache_directory=tmp_path)
    b = EventLogSource("System", is_file=False, hours=24, cache_directory=tmp_path)
    c = EventLogSource("System", is_file=False, hours=24, describe=False,
                       cache_directory=tmp_path)
    assert a.spill_path() != b.spill_path()
    assert b.spill_path() != c.spill_path(), "descriptions off is different data"


def test_the_render_format_version_is_in_the_key(tmp_path):
    """
    Without it, a spill written by an older build is silently reused by a newer
    one that reads it differently -- the role `parser_version` plays in SPEC 5.4.
    """
    src = EventLogSource("System", is_file=False, cache_directory=tmp_path)
    assert f"-v{RENDER_FORMAT_VERSION}-" in src.spill_path().name


def test_a_channel_spill_is_not_keyed_on_a_path(tmp_path):
    src = EventLogSource("System", is_file=False, cache_directory=tmp_path)
    assert src.spill_path().name.startswith("evt-")
    assert src.spill_path().parent == tmp_path


def test_a_file_spill_is_keyed_on_size_and_mtime(tmp_path):
    """Reusable across sessions, exactly like a decompressed gzip (SPEC 5.4)."""
    f = tmp_path / "saved.evtx"
    f.write_bytes(b"x" * 100)
    first = EventLogSource(str(f), cache_directory=tmp_path).spill_path()
    f.write_bytes(b"x" * 200)
    second = EventLogSource(str(f), cache_directory=tmp_path).spill_path()
    assert first != second
    assert first.name.startswith("evtx-")


def test_an_unopened_source_reports_no_index_path(tmp_path):
    src = EventLogSource("System", is_file=False, cache_directory=tmp_path)
    assert src.index_path() is None


# ---------------------------------------------------------------------------
# the factory -- SPEC 18.10, backlog item 15
# ---------------------------------------------------------------------------

def test_a_gzipped_log_opens_as_a_gzip_source(tmp_path):
    """
    **Backlog item 15, a shipped defect.** `LOG_SUFFIXES` admitted `.gz` and
    `add_files` handed every path to `FileSource`, so dropping a gzipped log
    opened the compressed bytes as text -- a window of DEFLATE noise presented
    as a log. `GzipSource` had been built, tested and wired to nothing since D12.
    """
    gz = tmp_path / "app.log.gz"
    with gzip.open(gz, "wt", encoding="utf-8", newline="\n") as fh:
        for i in range(40):
            fh.write(f"2026-11-29T10:00:{i % 60:02d}.000000Z INFO line {i}\n")
    src = factory.make_source(str(gz))
    assert type(src).__name__ == "GzipSource"
    src.open()
    try:
        assert src.read_range(0, 4).decode() == "2026", "must serve plain text"
    finally:
        src.close()


def test_an_ordinary_log_still_opens_as_a_file_source(tmp_path):
    p = tmp_path / "plain.log"
    p.write_text("hello\n", encoding="utf-8")
    assert type(factory.make_source(str(p))).__name__ == "FileSource"


def test_the_event_scheme_carries_a_channel_name_through_a_path_list():
    """
    `add_files` takes paths and a channel is a name, so the scheme is what lets
    one list hold both -- the same device `profile/toml_io.py` already uses for
    an SSH origin (SPEC 12.1).
    """
    assert factory.channel_of("evt:Security") == "Security"
    assert factory.channel_of("evt:Microsoft-Windows-DNS-Client/Operational") == \
        "Microsoft-Windows-DNS-Client/Operational"
    assert factory.channel_of("C:/logs/app.log") == ""
    assert factory.is_event_locator("evt:System")
    assert not factory.is_event_locator("C:/logs/app.log")


def test_the_scheme_is_case_insensitive_but_the_channel_is_not():
    assert factory.channel_of("EVT:System") == "System"


def test_a_saved_evtx_is_dispatched_to_the_event_source(tmp_path):
    f = tmp_path / "Archive.evtx"
    f.write_bytes(b"x" * 10)
    src = factory.make_source(str(f))
    assert type(src).__name__ == "EventLogSource"
    assert src.is_file


# ---------------------------------------------------------------------------
# against a real channel
# ---------------------------------------------------------------------------

@WINDOWS_ONLY
def test_a_channel_renders_indexes_and_reaches_the_fast_path(tmp_path):
    from logweave.index.cached import open_index

    src = EventLogSource("System", is_file=False, hours=0, max_events=400,
                         cache_directory=tmp_path)
    report = src.open()
    try:
        assert src.events == 400
        assert src.index_path() is not None and src.index_path().exists()
        assert report.can_follow, "M10c: a channel grows (SPEC 18.6)"
        text = src.read_range(0, min(src.size(), 4096)).decode("utf-8", "replace")
        assert "ZZ " not in text, "the double-Z regression"

        ix = open_index(src, mtime_wall_us=0, path=src.index_path(),
                        use_cache=False, force_format=src.declared_format).index
        assert ix.n == 400, "one entry per event, whatever the descriptions did"
        assert ix.fast_path
        # `ts_sorted`, not `ts`. A real channel is **not** strictly ordered:
        # `EvtQuery` returns records in the order they were written, and two
        # providers writing concurrently can put a record with an earlier
        # `TimeCreated` after a later one. Measured on this machine's System
        # channel: 5 backward steps in 4000 events, the worst 1.4 s.
        #
        # That needs nothing new -- `FileIndex` already carries an `order`
        # permutation for a log that is not monotonic, which out-of-order text
        # logs made necessary long before this. Asserting `ts` were sorted
        # would have been asserting something false about Windows.
        assert bool(np.all(np.diff(np.asarray(ix.ts_sorted)) >= 0))
    finally:
        src.close()


@WINDOWS_ONLY
def test_a_cancelled_render_leaves_no_reusable_spill(tmp_path):
    """
    The `.part` rename is the commit (as in `GzipSource._decompress`): a partial
    render presented as complete is NFR-21's worst case and PRD R9.
    """
    from logweave.source.base import SourceError

    src = EventLogSource("System", is_file=False, hours=0,
                         cache_directory=tmp_path, progress=lambda n: False)
    with pytest.raises(SourceError):
        src.open()
    assert not src.spill_path().exists()
    assert not list(tmp_path.glob("*.part"))


@WINDOWS_ONLY
def test_descriptions_off_still_produces_readable_entries(tmp_path):
    """
    Strategy A from SPEC 18.5: 5-7x faster, and the structured fields carry the
    content instead of a template. It must still be one entry per event.
    """
    src = EventLogSource("System", is_file=False, hours=0, max_events=200,
                         describe=False, cache_directory=tmp_path)
    src.open()
    try:
        lines = src.read_range(0, src.size()).decode("utf-8", "replace").splitlines()
        openers = [ln for ln in lines if ln[:1].isdigit()]
        assert len(openers) == 200
    finally:
        src.close()


# ---------------------------------------------------------------------------
# the locator carries its own options -- M10b', SPEC 18.10
# ---------------------------------------------------------------------------

def test_a_locator_round_trips_its_options():
    """
    The options live in the locator because they must survive three journeys:
    to the warm on a worker thread, to the open on the GUI thread, and into a
    saved profile. Every one of those already passes the locator string.
    """
    loc = factory.build_event_locator("System", hours=168, min_level=3,
                                      max_events=5000, describe=False)
    channel, opts = factory.parse_event_locator(loc)
    assert channel == "System"
    assert opts == {"hours": 168.0, "min_level": 3, "max_events": 5000,
                    "describe": False}


def test_the_plainest_request_stays_the_plainest_string():
    """Defaults are omitted, so a hand-typed `evt:System` is what you get back."""
    assert factory.build_event_locator("System") == "evt:System"
    assert factory.build_event_locator("System", min_level=0, max_events=0) == \
        "evt:System"


def test_everything_is_not_the_same_as_unspecified():
    """
    `hours=0` means *the whole channel* and the absence of `hours` means *use
    the default window*. Collapsing them would make the dialog's "Everything"
    silently mean "last 24 hours" -- a filter that looks like it works.
    """
    assert factory.parse_event_locator("evt:System")[1] == {}
    assert factory.parse_event_locator("evt:System?hours=0")[1] == {"hours": 0.0}

    default = factory.make_source("evt:System")
    everything = factory.make_source("evt:System?hours=0")
    assert "timediff" in default.xpath
    assert everything.xpath is None


def test_a_channel_name_with_a_slash_survives_the_query():
    """
    Windows channels are `Provider-Name/Channel`. `urlsplit` keeps that in the
    path because there is no `//` after the scheme -- worth asserting, because
    the obvious reading of a URI would have put it in `netloc` and lost it.
    """
    loc = "evt:Microsoft-Windows-DNS-Client/Operational?hours=1"
    channel, opts = factory.parse_event_locator(loc)
    assert channel == "Microsoft-Windows-DNS-Client/Operational"
    assert opts == {"hours": 1.0}


def test_a_locators_options_reach_the_source():
    src = factory.make_source("evt:System?hours=1&level=3&max=99&describe=0")
    assert src.max_events == 99
    assert src.describe is False
    assert "Level <= 3" in src.xpath
    assert "3600000" in src.xpath


def test_an_explicit_argument_beats_the_locator():
    """
    `reuse` and `progress` are facts about *this open*, not about the data, so
    they are never in a locator and must not be overridden by one.
    """
    src = factory.make_source("evt:System?hours=1", reuse=True)
    assert src.reuse is True


def test_a_garbled_query_is_ignored_rather_than_fatal():
    """
    A profile is hand-editable (D10), so `hours=soon` is a thing a human will
    write. Dropping the clause gives them the channel with a default window,
    which is recoverable; refusing to open gives them nothing.
    """
    channel, opts = factory.parse_event_locator("evt:System?hours=soon&level=x")
    assert channel == "System"
    assert opts == {}


# ---------------------------------------------------------------------------
# reuse -- the render happens once
# ---------------------------------------------------------------------------

def test_reuse_defaults_to_the_rule_spill_path_explains(tmp_path):
    assert factory.make_source("evt:System", cache_directory=tmp_path).reuse is False
    f = tmp_path / "a.evtx"
    f.write_bytes(b"x")
    assert factory.make_source(str(f), cache_directory=tmp_path).reuse is True


def test_a_channel_may_be_told_to_reuse_a_spill_it_did_not_write(tmp_path):
    """
    **This is what stops the render happening twice.** `prepare` renders on a
    worker thread; the session then opens the same locator on the GUI thread.
    Without this the channel would refuse the spill and render again, on the
    one thread the warm existed to keep free.
    """
    src = EventLogSource("System", is_file=False, cache_directory=tmp_path,
                         reuse=True)
    target = src.spill_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        format_entry(TS, 4, "P", 1, "pretend this was just rendered") + "\n",
        encoding="utf-8")
    report = src.open()
    try:
        assert "Reusing" in report.note
        assert src.events == 0, "nothing was rendered"
        assert b"pretend" in src.read_range(0, src.size())
    finally:
        src.close()


# ---------------------------------------------------------------------------
# warming: the render belongs off the GUI thread -- M10b'
# ---------------------------------------------------------------------------

def test_warming_a_gzip_builds_a_sidecar_for_the_plain_text(tmp_path):
    """
    `warm_one` was the **second** place that constructed a `FileSource` by
    hand, and it was wrong in the same way `add_files` was: warming a `.gz`
    indexed the DEFLATE bytes, so the sidecar described compressed noise and
    the session threw it away and indexed again.
    """
    from logweave.session.prepare import warm_one

    gz = tmp_path / "w.log.gz"
    with gzip.open(gz, "wt", encoding="utf-8", newline="\n") as fh:
        for i in range(60):
            fh.write(f"2026-11-29T10:00:{i % 60:02d}.000000Z INFO line {i}\n")
    got = warm_one(str(gz), 0, str(tmp_path))
    assert got.status in ("miss", "hit", "append"), got.reason
    assert got.entries == 60


def test_warming_is_what_the_progress_callback_is_for(tmp_path):
    """
    A text file does not need sub-file progress -- it indexes at tens of MB a
    second. The hook exists for a render, so a text file must not pay for it.
    """
    from logweave.session.prepare import warm_one

    p = tmp_path / "plain.log"
    p.write_text("".join(f"2026-11-29T10:00:{i % 60:02d}.000000Z INFO {i}\n"
                         for i in range(50)), encoding="utf-8")
    seen = []
    got = warm_one(str(p), 0, str(tmp_path), tick=lambda *a: seen.append(a) or True)
    assert got.entries == 50
    assert seen == [], "a text file should not tick"


@WINDOWS_ONLY
def test_warming_a_channel_renders_it_and_reports_progress(tmp_path):
    from logweave.session.prepare import prepare

    seen: list[tuple[str, int]] = []
    result = prepare([Path("evt:System?hours=0&max=800")], root=tmp_path,
                     spill_root=tmp_path / "spill",
                     tick=lambda p, n: bool(seen.append((p, n))) or True)
    assert len(result.files) == 1
    got = result.files[0]
    assert got.status in ("miss", "hit", "append"), got.reason
    assert got.entries == 800
    # BATCH is 256, so 800 events is four reports -- enough that the window is
    # not held at `0 / 1` for the whole read, which is the point.
    assert len(seen) >= 3
    assert [n for _, n in seen] == sorted(n for _, n in seen)


@WINDOWS_ONLY
def test_a_render_can_be_cancelled_from_inside_the_locator(tmp_path):
    """
    Cancelling *between* files is all the sidecar writer can offer -- a
    half-built index is the corruption the atomic rename prevents. A render is
    different: the `.part` rename means an incomplete spill never becomes a
    spill, so it is the one thing here that can safely be stopped partway.
    """
    from logweave.session.prepare import prepare

    calls = []
    result = prepare([Path("evt:System?hours=0")], root=tmp_path,
                     spill_root=tmp_path / "spill",
                     tick=lambda p, n: bool(calls.append(n)) or False)
    assert result.cancelled
    assert calls, "it must have started before being stopped"
    assert result.files[0].status == "failed"
    assert not list((tmp_path / "spill").rglob("*.part"))


@WINDOWS_ONLY
def test_warming_then_opening_renders_once(tmp_path):
    """
    The whole point of M10b'. A second render would be ~250 us an event on the
    GUI thread -- the thread the warm existed to keep free.
    """
    import time

    from logweave.session.prepare import prepare
    from logweave.session.session import Session

    locator = "evt:System?hours=0&max=1500"
    session = Session(cache_root=tmp_path)
    result = prepare([Path(locator)], root=tmp_path,
                     spill_root=session.spill_root)
    assert result.files[0].entries == 1500
    warmed = {f.path for f in result.files if f.status in ("hit", "append", "miss")}
    assert locator in warmed

    start = time.perf_counter()
    opened = session.add_files([locator], warmed=warmed)
    elapsed = time.perf_counter() - start
    assert not opened.failed
    assert session.sources[0].index.n == 1500
    # 1500 events would be ~0.4 s to render again; the margin is wide on
    # purpose, because this asserts "did not re-render" and not a timing.
    assert elapsed < 2.0, f"looks like it rendered a second time ({elapsed:.2f}s)"


# ---------------------------------------------------------------------------
# a profile can hold a channel -- M10b'
# ---------------------------------------------------------------------------

def test_a_channel_is_not_required_to_be_an_absolute_path():
    """
    **The bug this fixes.** `SourceSpec.validate` demanded an absolute path, so
    a channel was rejected with a message about absolute paths -- true, and
    useless, because `evt:System` is a name and has no absolute form. D10's
    rule that a profile is machine-specific still holds: a channel is *more*
    machine-specific than a path, not less.
    """
    from logweave.profile.model import SourceSpec

    assert SourceSpec(path="evt:System").validate() == ""
    assert SourceSpec(path="evt:System?hours=1&level=3").validate() == ""
    assert SourceSpec(path="relative/still/wrong.log").validate() != ""


def test_a_profile_round_trips_a_channel_with_its_options(tmp_path):
    from logweave.profile import toml_io
    from logweave.profile.model import Profile, SourceSpec
    from logweave.profile.resolve import resolve

    profile = Profile(name="evt")
    profile.sources = [SourceSpec(path="evt:System?hours=1&level=3",
                                  alias="sys-warn", colour="#ff0000")]
    saved = toml_io.save(profile, tmp_path / "p.lwprofile")
    assert 'path = "evt:System?hours=1&level=3"' in saved.read_text()

    got = resolve(toml_io.load(saved))
    assert got.invalid == []
    assert got.missing == [], "a channel has no file to be missing"
    assert len(got.opened) == 1
    path, spec = got.opened[0]
    assert str(path) == "evt:System?hours=1&level=3"
    assert spec.alias == "sys-warn"


def test_a_saved_evtx_in_a_profile_is_still_checked_for_existence(tmp_path):
    """
    The exemption is for channels only. A `.evtx` really is a file, and a
    profile naming one that has been deleted should say so rather than fail
    later at the query.
    """
    from logweave.profile.model import Profile, SourceSpec
    from logweave.profile.resolve import resolve

    absent = tmp_path / "gone.evtx"
    profile = Profile(name="p")
    profile.sources = [SourceSpec(path=str(absent))]
    got = resolve(profile)
    assert got.missing == [str(absent)]
    assert got.opened == []


@WINDOWS_ONLY
def test_a_channel_that_is_not_monotonic_is_reordered_rather_than_refused(tmp_path):
    """
    **A real channel is not strictly time-ordered.** `EvtQuery` returns records
    in write order, and a provider that buffers can write a record whose
    `TimeCreated` is earlier than one already stored. Measured on this
    machine's System channel: 5 backward steps in 4000 events, worst 1.4 s.

    This is asserted because it is surprising, not because it needs new code:
    `FileIndex.order` exists for out-of-order text logs and covers this
    unchanged. What would be wrong is a source that *claimed* to be ascending.
    """
    from logweave.index.cached import open_index

    src = EventLogSource("System", is_file=False, hours=0, max_events=4000,
                         cache_directory=tmp_path)
    src.open()
    try:
        ix = open_index(src, mtime_wall_us=0, path=src.index_path(),
                        use_cache=False, force_format=src.declared_format).index
        assert bool(np.all(np.diff(np.asarray(ix.ts_sorted)) >= 0)), \
            "whatever the file order, the merge's view of it must be sorted"
        if ix.order is not None:
            # Not asserted unconditionally: a quiet machine can produce 4000
            # events that happen to be monotonic, and a test that depends on
            # the host being busy is a test that fails on Monday morning.
            assert np.asarray(ix.order).size == ix.n
    finally:
        src.close()


# ---------------------------------------------------------------------------
# the durable spill and its bookmark -- SPEC 18.3, 18.6; M10c
# ---------------------------------------------------------------------------

def test_the_bookmark_lives_beside_the_spill_and_not_inside_it(tmp_path):
    """
    SPEC 18.3 said the spill would carry its resume point "in a header", and
    that cannot work: the spill's entire value is being an ordinary log file
    that the existing `FileSource` and indexer serve unchanged, so a header is
    either a line detection must be taught to skip or an entry the reader sees.
    Outside the file it costs one `stat` and changes nothing about the format.
    """
    src = EventLogSource("System", is_file=False, cache_directory=tmp_path)
    assert src.bookmark_path().name == src.spill_path().name + ".bookmark"
    assert src.bookmark_path().parent == src.spill_path().parent


def test_an_unparseable_bookmark_is_treated_as_absent(tmp_path):
    """
    A missing bookmark means re-render, which is slow and correct. A *trusted*
    corrupt one would mean resuming from nowhere, which is fast and wrong.
    """
    src = EventLogSource("System", is_file=False, cache_directory=tmp_path)
    src.bookmark_path().parent.mkdir(parents=True, exist_ok=True)
    src.bookmark_path().write_text("half a file", encoding="utf-8")
    assert src.read_bookmark() == ""


def test_writing_a_bookmark_leaves_no_partial_file(tmp_path):
    src = EventLogSource("System", is_file=False, cache_directory=tmp_path)
    src.bookmark_path().parent.mkdir(parents=True, exist_ok=True)
    src.write_bookmark("<BookmarkList><Bookmark Channel='System'/></BookmarkList>")
    assert "<BookmarkList" in src.read_bookmark()
    assert not list(tmp_path.glob("*.tmp"))


def test_clearing_the_bookmark_is_what_makes_a_rerender_honest(tmp_path):
    """
    Re-rendering while leaving the old bookmark would make the *next* open
    resume from a point the new spill never reached and append on top of it --
    a file with a hole in the middle and no sign of one.
    """
    src = EventLogSource("System", is_file=False, cache_directory=tmp_path)
    src.bookmark_path().parent.mkdir(parents=True, exist_ok=True)
    src.write_bookmark("<BookmarkList/>")
    src.write_bookmark_clear()
    assert not src.bookmark_path().exists()
    assert src.read_bookmark() == ""


@WINDOWS_ONLY
def test_a_first_render_leaves_a_resume_point(tmp_path):
    """
    Without this the durable spill never engages: a channel rendered once with
    no bookmark is re-rendered on every open, paying 250-300 us an event again
    each time (SPEC 18.5).
    """
    src = EventLogSource("System", is_file=False, hours=0, max_events=200,
                         cache_directory=tmp_path)
    src.open()
    try:
        assert src.events == 200
        assert "<BookmarkList" in src.read_bookmark()
        assert "RecordId" in src.read_bookmark()
    finally:
        src.close()


@WINDOWS_ONLY
def test_reopening_a_channel_continues_its_spill_rather_than_rebuilding(tmp_path):
    """
    **SPEC 18.3's durable spill, which is what M10c makes real.** The channel is
    a circular buffer, so this file holds records Windows has already
    overwritten; discarding it at every open would throw away the best property
    the feature has, and re-rendering would cost minutes on a large channel.
    """
    opts = {"is_file": False, "hours": 1, "cache_directory": tmp_path}
    first = EventLogSource("System", **opts)
    first.open()
    try:
        spill, size = first.index_path(), first.size()
        assert first.events > 0
    finally:
        first.close()

    second = EventLogSource("System", **opts)
    report = second.open()
    try:
        assert second.index_path() == spill, "the same file, not a new one"
        assert second.events == 0, "nothing was re-rendered"
        assert second.size() >= size, "it may only have grown"
        assert "Continuing" in report.note
    finally:
        second.close()


@WINDOWS_ONLY
def test_a_channel_that_wrapped_past_the_bookmark_reports_a_gap(tmp_path):
    """
    `EvtSubscribeStrict` refuses rather than resuming at the nearest surviving
    record, and that refusal **is** the gap report (SPEC 18.6). Without
    `Strict` this case is indistinguishable from a clean resume.

    The history already in the spill is kept -- it is still true -- and the
    bookmark goes, because resuming from it is precisely what is no longer
    possible.
    """
    opts = {"is_file": False, "hours": 1, "cache_directory": tmp_path}
    first = EventLogSource("System", **opts)
    first.open()
    try:
        size = first.size()
    finally:
        first.close()

    second = EventLogSource("System", **opts)
    second.write_bookmark(
        "<BookmarkList>\n  <Bookmark Channel='System' RecordId='1' "
        "IsCurrent='true'/>\n</BookmarkList>")
    report = second.open()
    try:
        assert second.gaps == 1
        assert "gap" in report.note.lower()
        assert second.size() == size, "the history we hold is still true"
        assert not second.bookmark_path().exists(), \
            "nothing may resume from a point the channel no longer has"
    finally:
        second.close()


# ---------------------------------------------------------------------------
# following a live channel -- SPEC 18.6; M10c
# ---------------------------------------------------------------------------

@WINDOWS_ONLY
def test_a_subscription_backlog_does_not_set_the_signal_handle(tmp_path):
    """
    **Regression for a bug this milestone shipped and then found.** The watcher
    loop originally drained only when the signal handle fired. Measured: a
    subscription created with `StartAfterBookmark` has its backlog available to
    `EvtNext` *immediately* and the handle is **not** set for it -- the handle
    is only set for events arriving after the subscription exists.

    So the catch-up this milestone is about was read never, silently, on a path
    with no error and no log line. The loop now drains once before waiting.
    """
    from logweave.source import wevtapi as W

    query = W.open_query("System")
    values = W.SystemValues()
    batch = W.next_batch(query, 64)
    ids = [values.render(e)[4] for e in batch]
    for e in batch:
        W.close(e)
    values.close()
    W.close(query)
    if len(ids) < 8:
        pytest.skip("this machine's System channel is too quiet to rewind into")

    signal = W.SignalEvent()
    bookmark = W.create_bookmark(
        f"<BookmarkList>\n  <Bookmark Channel='System' "
        f"RecordId='{ids[len(ids) // 2]}' IsCurrent='true'/>\n</BookmarkList>")
    subscription = W.subscribe("System", signal, bookmark=bookmark, strict=True)
    try:
        assert not signal.wait(0), "no signal for the backlog"
        waiting = W.next_batch(subscription, 8)
        assert waiting, "and yet there are records waiting"
        for e in waiting:
            W.close(e)
    finally:
        W.close(subscription)
        W.close(bookmark)
        signal.close()


@WINDOWS_ONLY
def test_following_appends_to_the_spill_and_announces_the_new_extent(tmp_path):
    """
    The whole follow path, driven by rewinding the bookmark so the subscription
    has a real backlog -- a test that waited for Windows to log something of its
    own would be slow when it passed and absent when it failed.

    SPEC 7.3's ordering is what is really under test: the bytes are flushed
    before the extent that covers them is announced, so `size` in the event can
    never describe bytes that are not there.
    """
    import time

    from logweave.source import wevtapi as W

    query = W.open_query("System")
    values = W.SystemValues()
    batch = W.next_batch(query, 64)
    ids = [values.render(e)[4] for e in batch]
    for e in batch:
        W.close(e)
    values.close()
    W.close(query)
    if len(ids) < 8:
        pytest.skip("this machine's System channel is too quiet to rewind into")

    src = EventLogSource("System", is_file=False, hours=1,
                         cache_directory=tmp_path)
    src.open()
    try:
        before = src.size()
        src.write_bookmark(
            f"<BookmarkList>\n  <Bookmark Channel='System' "
            f"RecordId='{ids[len(ids) // 2]}' IsCurrent='true'/>\n"
            f"</BookmarkList>")
        seen: list[tuple[str, int]] = []
        watcher = src.watch(lambda ev: seen.append((ev.kind.value, ev.size)))
        assert watcher is not None
        try:
            for _ in range(60):
                if seen:
                    break
                time.sleep(0.1)
        finally:
            watcher.stop()

        assert not watcher.error, watcher.error
        assert seen, "the backlog was never drained"
        kind, announced = seen[0]
        assert kind == "appended"
        assert src.size() > before
        assert announced <= src.size(), \
            "an announced extent must never exceed the bytes on disk"
        assert "RecordId" in src.read_bookmark()
    finally:
        src.close()


@WINDOWS_ONLY
def test_a_saved_file_is_not_followed_because_it_cannot_grow(tmp_path, evtx_file):
    src = EventLogSource(str(evtx_file), max_events=50, cache_directory=tmp_path)
    report = src.open()
    try:
        assert not report.can_follow
        assert src.watch(lambda ev: None) is None
    finally:
        src.close()


@WINDOWS_ONLY
def test_a_live_channel_says_it_can_be_followed(tmp_path):
    src = EventLogSource("System", is_file=False, hours=1, max_events=50,
                         cache_directory=tmp_path)
    report = src.open()
    try:
        assert report.can_follow, "SPEC 18.6: a channel grows"
    finally:
        src.close()


@WINDOWS_ONLY
def test_closing_the_source_stops_the_thread_that_writes_to_its_spill(tmp_path):
    """
    Joined rather than abandoned. A thread still appending after the session
    believes the source closed would write to a file nothing is reading and
    leave the bookmark describing records the spill does not contain.
    """
    src = EventLogSource("System", is_file=False, hours=1, max_events=50,
                         cache_directory=tmp_path)
    src.open()
    watcher = src.watch(lambda ev: None)
    assert watcher is not None
    src.close()
    assert not watcher._thread.is_alive()

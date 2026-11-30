"""
Locator in, ``LogSource`` out -- SPEC 18.10, backlog item 15.

**This did not exist until M10b, and its absence was a shipped defect.**
`Session.add_files` constructed a `FileSource` for every path it was given, so:

* `GzipSource` was implemented, documented, unit-tested and **referenced by
  nothing but its own tests** -- D12 built the technique and never wired it up;
* and because `ui.mainwindow.LOG_SUFFIXES` admits `.gz`, dropping a gzipped log
  *accepted* it and opened the compressed bytes as text. A window of DEFLATE
  noise, presented as a log.

So SPEC 18.3's claim that D12's precedent was "exact" was half true: the
technique was a precedent, the wiring was never done, and Event Log would have
been its second customer rather than its first. One function serves all three.

**Dispatch is on the locator, never on content.** A `.gz` that is not gzipped is
`GzipSource`'s business to reject -- it verifies the magic bytes and says so --
and sniffing here would mean reading every dropped file twice and disagreeing
with the source about what it is.

No Qt (SPEC 1).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from .base import LogSource, SourceMeta
from .eventlog import EventLogSource, looks_like_file

EVENT_SCHEME = "evt:"
"""
Spelling for a locator that is **not a path** -- `evt:System`, `evt:Security`.

`add_files` takes paths, and a channel is a name. A scheme prefix is the
cheapest thing that lets one list carry both, and it is not a new idea here:
`profile/toml_io.py` already round-trips an SSH origin string that is not a path
either (SPEC 12.1).
"""

GZIP_SUFFIXES = (".gz",)
EVTX_SUFFIXES = (".evtx",)


def is_event_locator(locator: str | Path) -> bool:
    """Whether `make_source` will produce an `EventLogSource`."""
    text = str(locator)
    return text.lower().startswith(EVENT_SCHEME) or looks_like_file(text)


def channel_of(locator: str | Path) -> str:
    """
    The channel name behind an `evt:` locator, or `""`. Query stripped.
    """
    return parse_event_locator(locator)[0]


def parse_event_locator(locator: str | Path) -> tuple[str, dict]:
    r"""
    Split `evt:System?hours=168&level=3&describe=0` into channel and options.

    **Why the options live in the locator rather than in `OpenOptions`.** They
    have to survive three separate journeys: to the warm on a worker thread,
    to the open on the GUI thread, and into a saved profile. A locator that
    carries its own query makes all three free, because every one of them
    already passes the locator string around -- and it keeps the cache key
    honest for nothing, since two windows onto one channel are two different
    spills (SPEC 18.3) and now have two different locators to say so.

    The alternative was four new fields on `OpenOptions`, which is TOML-
    serialised, so it would have meant a profile schema change to express
    what a query string expresses already. A URI is also simply what this is:
    a scheme, a name, and some parameters.

    A channel name containing `?` would be misread. Windows channel names are
    `Provider-Name/Channel` and have never contained one; if that changes, the
    fix is to quote it here rather than to abandon the scheme.
    """
    text = str(locator)
    if not text.lower().startswith(EVENT_SCHEME):
        return "", {}
    parts = urlsplit(text)
    # `path` rather than `netloc`: there is no `//`, so everything after the
    # colon is the path -- which is what keeps `Provider/Channel` intact.
    channel = parts.path
    opts: dict = {}
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        key = key.lower()
        if key == "hours":
            try:
                opts["hours"] = float(value)
            except ValueError:
                continue
        elif key == "level":
            try:
                opts["min_level"] = int(value)
            except ValueError:
                continue
        elif key == "max":
            try:
                opts["max_events"] = int(value)
            except ValueError:
                continue
        elif key == "describe":
            opts["describe"] = value not in ("0", "false", "no", "")
    return channel, opts


def build_event_locator(channel: str, **opts) -> str:
    """
    The inverse: a locator string for a channel and some options.

    Defaults are left out rather than written, so the plainest request stays
    the plainest string -- `evt:System`, which is what a reader typing by hand
    or reading a profile should see.
    """
    query = {}
    hours = opts.get("hours")
    if hours is not None:
        query["hours"] = f"{float(hours):g}"
    if opts.get("min_level"):
        query["level"] = int(opts["min_level"])
    if opts.get("max_events"):
        query["max"] = int(opts["max_events"])
    if opts.get("describe") is False:
        query["describe"] = "0"
    tail = f"?{urlencode(query)}" if query else ""
    return f"{EVENT_SCHEME}{channel}{tail}"


def make_source(
    locator: str | Path,
    *,
    encoding_override: str = "",
    siblings: list[Path | str] | None = None,
    meta: SourceMeta | None = None,
    **kwargs,
) -> LogSource:
    r"""
    Build the right source for `locator`.

    | locator | source |
    |---|---|
    | `evt:System`, `evt:Security` | `EventLogSource`, channel |
    | `...\Archive.evtx` (and it exists) | `EventLogSource`, file |
    | `...\app.log.gz` | `GzipSource` |
    | anything else | `FileSource` |

    `kwargs` reaches `EventLogSource` only -- the prefilter, `describe`,
    `max_events`, `cache_directory`, the progress callback -- and is ignored
    for the file sources, which have nothing to configure that a path does not
    already say.
    """
    channel, from_locator = parse_event_locator(locator)
    if channel:
        # The locator's own query loses to an explicit argument: a caller that
        # passed `reuse` or `progress` means it, and those are never in a
        # locator because they are facts about this open, not about the data.
        return EventLogSource(channel, is_file=False, meta=meta,
                              **{**from_locator, **kwargs})

    text = str(locator)
    if looks_like_file(text):
        return EventLogSource(text, is_file=True, meta=meta, **kwargs)

    path = Path(text)
    if path.suffix.lower() in GZIP_SUFFIXES:
        # Imported here rather than at module scope: `gzipped` is the only one
        # of the three that nothing else in a plain-file session touches.
        from .gzipped import GzipSource

        return GzipSource(path, meta=meta, encoding_override=encoding_override,
                          siblings=siblings)

    from .file import FileSource

    return FileSource(path, meta=meta, encoding_override=encoding_override,
                      siblings=siblings)

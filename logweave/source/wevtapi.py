"""
The Windows Event Log API, bound directly -- SPEC 18.4, M10a.

`wevtapi.dll`, Vista and later. This module is the whole of phase 2's contact
with Windows and deliberately nothing more: it reads events and renders them to
text. It knows nothing about spill files, sources, sessions or indexes, and
`EventLogSource` (M10b) is built on top of it.

**No Qt (SPEC 1), and numpy is not needed here either.**

## Why `ctypes` and not `pywin32`

SPEC 18.4 settles this and the reasoning is worth repeating at the call site:
the engine's one hard dependency is numpy, which is what makes
`tests/test_architecture.py`'s enforcement meaningful and the `core` CI job
honest. M9 removed three dependencies that had been *declared and never
imported* and had to generate a third-party licence manifest for everything the
bundle ships (SPEC 16.1). A ~10 MB addition plus another manifest entry, bought
with a day of prototype declarations, is the same trade M9 unwound. The surface
below is small and has not changed since Vista.

## Platform

Module-level `IS_WINDOWS`, following `winfile.py` rather than inventing a second
convention. SPEC 18.4 asks for the DLL to be loaded lazily and this satisfies
it: **nothing imports this module unless an event source is actually opened**,
so a session with no event sources never pays the load, and the engine still
*imports* on Linux (`tests/test_architecture.py` parses rather than imports, and
NFR-18 is about not structurally blocking other platforms, not about this file
working there).

## One locator, two kinds

`EvtQuery` reads a live channel and a saved `.evtx` through the same call, one
flag apart. That is the fact SPEC 18.1 rests on, and it is why there is one
`EventLogSource` rather than two.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta

from .base import SourceError

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

# --- EvtQuery flags (EVT_QUERY_FLAGS) --------------------------------------
EvtQueryChannelPath = 0x1
EvtQueryFilePath = 0x2
EvtQueryForwardDirection = 0x100
EvtQueryReverseDirection = 0x200
EvtQueryTolerateQueryErrors = 0x1000

# --- EvtRender (EVT_RENDER_FLAGS / EVT_RENDER_CONTEXT_FLAGS) ---------------
EvtRenderEventValues = 0
EvtRenderEventXml = 1
EvtRenderBookmark = 2
"""
`EvtRender`'s third mode: serialise a *bookmark* rather than an event.

The result is XML, which is what makes a resume point storable at all -- it
goes next to the spill as a plain file and survives a restart (SPEC 18.6).
"""
EvtRenderBookmark = 2
EvtRenderContextValues = 0
EvtRenderContextSystem = 1
EvtRenderContextUser = 2

# --- EvtFormatMessage (EVT_FORMAT_MESSAGE_FLAGS) ---------------------------
EvtFormatMessageEvent = 1

# --- EVT_SYSTEM_PROPERTY_ID, the order values arrive in under a system
# --- render context. Positional, so the indices are the contract.
EvtSystemProviderName = 0
EvtSystemEventID = 2
EvtSystemLevel = 4
EvtSystemTimeCreated = 8
EvtSystemEventRecordId = 9
EvtSystemChannel = 14
EvtSystemComputer = 15

# --- EVT_VARIANT_TYPE ------------------------------------------------------
EvtVarTypeNull = 0
EvtVarTypeString = 1
EvtVarTypeByte = 4
EvtVarTypeUInt16 = 6
EvtVarTypeUInt32 = 8
EvtVarTypeUInt64 = 10
EvtVarTypeFileTime = 17

# --- Win32 error codes we act on differently from "it failed" --------------
ERROR_ACCESS_DENIED = 5
ERROR_NOT_FOUND = 1168
"""
Kept in `STALE_BOOKMARK_ERRORS` as belt and braces, **not** because it was
observed: see that set for what `Strict` actually returns.
"""
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_NO_MORE_ITEMS = 259
ERROR_INVALID_PARAMETER = 87
ERROR_EVT_INVALID_QUERY = 15001
ERROR_EVT_QUERY_RESULT_STALE = 15011
ERROR_EVT_QUERY_RESULT_INVALID_POSITION = 15012

STALE_BOOKMARK_ERRORS = frozenset({
    ERROR_EVT_QUERY_RESULT_STALE,
    ERROR_EVT_QUERY_RESULT_INVALID_POSITION,
    ERROR_NOT_FOUND,
})
"""
`EvtSubscribe` could not honour a bookmark under `EvtSubscribeStrict` -- the
channel no longer contains the record we stopped at (SPEC 18.6).

**This is information, not a failure.** Without `Strict` the subscription
starts at the nearest event *after* the bookmark, which closes the gap by
pretending it is not there; with `Strict` it refuses, so the reader can be
told that a stretch of the channel was overwritten before we saw it.

**Measured, because I guessed wrong first.** The documentation describes the
flag without naming a code, and the obvious reading -- `ERROR_NOT_FOUND`,
1168 -- is what this module originally claimed. Against a forged bookmark on
this machine's System channel the real answer is **15011,
`ERROR_EVT_QUERY_RESULT_STALE`**, and it is the same code for a record id
below the oldest kept *and* one far in the future: `Strict` reports any
position it cannot take, not specifically an overwritten one. 1168 and 15012
stay in the set because tolerating an error we do not expect costs nothing,
and treating a gap as a hard failure would cost the reader their channel.
"""
ERROR_EVT_CHANNEL_NOT_FOUND = 15007
ERROR_EVT_MESSAGE_NOT_FOUND = 15027
ERROR_EVT_MESSAGE_ID_NOT_FOUND = 15028

PARTIAL_MESSAGE_ERRORS = frozenset({15029, 15030, 15031})
"""
`EvtFormatMessage` returned FALSE but **filled the buffer anyway**.

ERROR_EVT_UNRESOLVED_VALUE_INSERT, ERROR_EVT_UNRESOLVED_PARAMETER_INSERT and
ERROR_EVT_MAX_INSERTS_REACHED all mean "the template was found and rendered,
but one or more insertion strings could not be resolved". Treating them as
failures would throw away a description that is almost entirely present, which
is what Event Viewer does and is the wrong call for a log reader: a message with
one `%4` left in it still says what happened.
"""

MISSING_MESSAGE_ERRORS = frozenset({
    ERROR_EVT_MESSAGE_NOT_FOUND,
    ERROR_EVT_MESSAGE_ID_NOT_FOUND,
    15002,  # ERROR_EVT_PUBLISHER_METADATA_NOT_FOUND
})
"""
No template exists to render. SPEC 18.5's degradation case, **not an error**:
the publisher is uninstalled, or the records came off another machine. The
caller renders the structured fields instead.
"""

FILETIME_EPOCH_DELTA = 116_444_736_000_000_000
"""100-nanosecond intervals between 1601-01-01 and 1970-01-01 (FILETIME zero)."""

EvtSubscribeToFutureEvents = 1
EvtSubscribeStartAtOldestRecord = 2
EvtSubscribeStartAfterBookmark = 3
EvtSubscribeTolerateQueryErrors = 0x1000
EvtSubscribeStrict = 0x10000
"""
Fail rather than approximate when a bookmark cannot be honoured exactly.

SPEC 18.6's one forced choice after the callback question. The default is to
resume at the nearest event after a bookmark that no longer exists, which is
indistinguishable from resuming correctly -- so a channel that wrapped while
LogWeave was closed would show a seamless file with a hole in it.
"""

WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 0x102

BATCH = 256
"""
Event handles pulled per `EvtNext`.

Each handle is a kernel object that must be closed, so a larger batch is not
free -- it is a larger set of live handles. 256 amortises the call overhead to
nothing without holding thousands open; M10a measures whether it matters.
"""

_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


if IS_WINDOWS:
    _wevtapi = ctypes.WinDLL("wevtapi.dll", use_last_error=True)

    EVT_HANDLE = wintypes.LPVOID

    class _EvtVariantUnion(ctypes.Union):
        _fields_ = [
            ("BooleanVal", wintypes.BOOL),
            ("SByteVal", ctypes.c_int8),
            ("ByteVal", ctypes.c_uint8),
            ("Int16Val", ctypes.c_int16),
            ("UInt16Val", ctypes.c_uint16),
            ("Int32Val", ctypes.c_int32),
            ("UInt32Val", ctypes.c_uint32),
            ("Int64Val", ctypes.c_int64),
            ("UInt64Val", ctypes.c_uint64),
            ("SingleVal", ctypes.c_float),
            ("DoubleVal", ctypes.c_double),
            ("FileTimeVal", ctypes.c_uint64),
            ("StringVal", wintypes.LPCWSTR),
            ("AnsiStringVal", ctypes.c_char_p),
            ("BinaryVal", ctypes.POINTER(ctypes.c_ubyte)),
            ("GuidVal", ctypes.c_void_p),
            ("SizeTVal", ctypes.c_size_t),
            ("EvtHandleVal", EVT_HANDLE),
        ]

    class EVT_VARIANT(ctypes.Structure):
        """
        The tagged union every rendered value arrives in.

        16 bytes on x64: an 8-byte union, then `Count` and `Type`. `_anonymous_`
        lifts the union's members onto the struct so `v.FileTimeVal` works, which
        is how the Windows headers read and keeps the call sites recognisable.
        """

        _anonymous_ = ("u",)
        _fields_ = [
            ("u", _EvtVariantUnion),
            ("Count", wintypes.DWORD),
            ("Type", wintypes.DWORD),
        ]

    _wevtapi.EvtQuery.argtypes = [
        EVT_HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ]
    _wevtapi.EvtQuery.restype = EVT_HANDLE

    _wevtapi.EvtNext.argtypes = [
        EVT_HANDLE, wintypes.DWORD, ctypes.POINTER(EVT_HANDLE),
        wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    _wevtapi.EvtNext.restype = wintypes.BOOL

    _wevtapi.EvtCreateRenderContext.argtypes = [
        wintypes.DWORD, ctypes.POINTER(wintypes.LPCWSTR), wintypes.DWORD,
    ]
    _wevtapi.EvtCreateRenderContext.restype = EVT_HANDLE

    _wevtapi.EvtRender.argtypes = [
        EVT_HANDLE, EVT_HANDLE, wintypes.DWORD, wintypes.DWORD,
        wintypes.LPVOID, ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _wevtapi.EvtRender.restype = wintypes.BOOL

    _wevtapi.EvtOpenPublisherMetadata.argtypes = [
        EVT_HANDLE, wintypes.LPCWSTR, wintypes.LPCWSTR,
        wintypes.LCID, wintypes.DWORD,
    ]
    _wevtapi.EvtOpenPublisherMetadata.restype = EVT_HANDLE

    _wevtapi.EvtFormatMessage.argtypes = [
        EVT_HANDLE, EVT_HANDLE, wintypes.DWORD, wintypes.DWORD,
        wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
        wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    _wevtapi.EvtFormatMessage.restype = wintypes.BOOL

    _wevtapi.EvtClose.argtypes = [EVT_HANDLE]
    _wevtapi.EvtClose.restype = wintypes.BOOL

    # -- the subscription and its resume point (SPEC 18.6) ----------------

    _wevtapi.EvtSubscribe.argtypes = [
        EVT_HANDLE,         # session: None for the local machine
        wintypes.HANDLE,    # signalEvent: ours, so we own the thread
        wintypes.LPCWSTR,   # channelPath
        wintypes.LPCWSTR,   # query (the XPath prefilter, SPEC 18.7)
        EVT_HANDLE,         # bookmark
        wintypes.LPVOID,    # context: callback-only, always None here
        wintypes.LPVOID,    # callback: ALWAYS None -- see `subscribe`
        wintypes.DWORD,     # flags
    ]
    _wevtapi.EvtSubscribe.restype = EVT_HANDLE

    _wevtapi.EvtCreateBookmark.argtypes = [wintypes.LPCWSTR]
    _wevtapi.EvtCreateBookmark.restype = EVT_HANDLE

    _wevtapi.EvtUpdateBookmark.argtypes = [EVT_HANDLE, EVT_HANDLE]
    _wevtapi.EvtUpdateBookmark.restype = wintypes.BOOL

    _kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)

    _kernel32.CreateEventW.argtypes = [
        wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR,
    ]
    _kernel32.CreateEventW.restype = wintypes.HANDLE

    _kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _kernel32.WaitForSingleObject.restype = wintypes.DWORD

    _kernel32.ResetEvent.argtypes = [wintypes.HANDLE]
    _kernel32.ResetEvent.restype = wintypes.BOOL

    _kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    _kernel32.SetEvent.restype = wintypes.BOOL

    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL


def _require_windows() -> None:
    if not IS_WINDOWS:
        raise SourceError(
            "Windows Event Log sources need Windows (SPEC 18.4)",
            recoverable=False,
        )


def _last_error() -> int:
    return ctypes.get_last_error()


def _fail(what: str, origin: str, code: int) -> SourceError:
    """
    Translate a Win32 code into something a reader can act on -- SPEC 18.8.

    The shape of this feature's failures is almost entirely permission-shaped,
    and a generic "it failed" is worthless to the person hitting it.
    """
    if code == ERROR_ACCESS_DENIED:
        hint = ("access denied -- the Security channel needs an elevated "
                "process, and other channels need membership of the "
                "Event Log Readers group")
    elif code == ERROR_EVT_CHANNEL_NOT_FOUND:
        hint = "no such channel on this machine"
    else:
        hint = f"Windows error {code}"
    return SourceError(f"{what} failed for {origin!r}: {hint}", origin=origin)


def filetime_to_utc_iso(ft: int) -> str:
    """
    A FILETIME as the SPEC 18.2 timestamp: UTC, microseconds, literal `Z`.

    Truncating 100-nanosecond ticks to microseconds is SPEC 2.2's own rule, so
    this is lossy in exactly the way every other source is.

    `timedelta` arithmetic rather than `fromtimestamp(us / 1e6)`: a float
    seconds value cannot represent a microsecond exactly at 2026 magnitudes, and
    a timestamp that is wrong in its last digit is a timestamp that sorts wrong.
    """
    us = (int(ft) - FILETIME_EPOCH_DELTA) // 10
    dt = _UNIX_EPOCH + timedelta(microseconds=us)
    return f"{dt:%Y-%m-%dT%H:%M:%S}.{dt.microsecond:06d}Z"


def close(handle) -> None:
    if IS_WINDOWS and handle:
        _wevtapi.EvtClose(handle)


def open_query(locator: str, *, is_file: bool = False, xpath: str | None = None,
               oldest_first: bool = True, tolerate_errors: bool = True):
    """
    Open a channel or a saved `.evtx`. **One call, one flag apart** (SPEC 18.1).

    `xpath` is SPEC 18.7's prefilter and is evaluated *by Windows*, before the
    records reach this process -- which is the only mitigation that works on a
    1 GB Security channel.

    `tolerate_errors` sets `EvtQueryTolerateQueryErrors` so a channel with some
    unreadable records yields the readable ones instead of nothing. For a log
    reader that is the right default: partial data beats no data, and SPEC 18.8
    asks for the cut to be reported rather than fatal.
    """
    _require_windows()
    flags = EvtQueryFilePath if is_file else EvtQueryChannelPath
    flags |= EvtQueryForwardDirection if oldest_first else EvtQueryReverseDirection
    if tolerate_errors:
        flags |= EvtQueryTolerateQueryErrors

    ctypes.set_last_error(0)
    handle = _wevtapi.EvtQuery(None, locator, xpath, flags)
    if not handle:
        raise _fail("EvtQuery", locator, _last_error())
    return handle


def create_system_context():
    """A render context for the System section: provider, level, time, id."""
    _require_windows()
    ctypes.set_last_error(0)
    ctx = _wevtapi.EvtCreateRenderContext(0, None, EvtRenderContextSystem)
    if not ctx:
        raise _fail("EvtCreateRenderContext", "system", _last_error())
    return ctx


def next_batch(query, size: int = BATCH) -> list:
    """
    Up to `size` event handles, or `[]` at the end of the result set.

    **Every handle returned must be closed by the caller.** They are kernel
    objects, and a drain of 500 000 events that forgets is a handle leak that
    looks like a memory leak.
    """
    _require_windows()
    arr = (EVT_HANDLE * size)()
    got = wintypes.DWORD(0)
    ctypes.set_last_error(0)
    ok = _wevtapi.EvtNext(query, size, arr, 0, 0, ctypes.byref(got))
    if not ok:
        code = _last_error()
        if code == ERROR_NO_MORE_ITEMS:
            return []
        raise _fail("EvtNext", "query", code)
    return [arr[i] for i in range(got.value)]


class SystemValues:
    """
    Renders the System section of an event into Python values.

    Holds its own output buffer and grows it on demand, because the alternative
    -- the documented two-call "ask for the size, then ask for the data" dance
    -- doubles the number of API calls on the hottest path in the whole feature
    (SPEC 18.5). The first event sizes the buffer and the rest reuse it.
    """

    def __init__(self, initial: int = 4096):
        _require_windows()
        self.ctx = create_system_context()
        self._size = initial
        self._buf = ctypes.create_string_buffer(initial)

    def close(self) -> None:
        close(self.ctx)
        self.ctx = None

    def render(self, event) -> tuple[str, int, int, int, int]:
        """
        `(provider, event_id, level, filetime, record_id)`.

        Positional out of `EVT_SYSTEM_PROPERTY_ID`: the indices *are* the
        contract, which is why they are named constants above and not literals.
        """
        used = wintypes.DWORD(0)
        count = wintypes.DWORD(0)
        for _ in range(2):
            ctypes.set_last_error(0)
            ok = _wevtapi.EvtRender(
                self.ctx, event, EvtRenderEventValues, self._size,
                self._buf, ctypes.byref(used), ctypes.byref(count),
            )
            if ok:
                break
            code = _last_error()
            if code != ERROR_INSUFFICIENT_BUFFER:
                raise _fail("EvtRender", "event", code)
            self._size = used.value
            self._buf = ctypes.create_string_buffer(self._size)
        else:
            raise _fail("EvtRender", "event", ERROR_INSUFFICIENT_BUFFER)

        vals = ctypes.cast(self._buf, ctypes.POINTER(EVT_VARIANT))
        n = count.value

        def text(i: int) -> str:
            if i >= n or vals[i].Type != EvtVarTypeString:
                return ""
            return vals[i].StringVal or ""

        def number(i: int) -> int:
            if i >= n:
                return 0
            v = vals[i]
            if v.Type == EvtVarTypeByte:
                return int(v.ByteVal)
            if v.Type == EvtVarTypeUInt16:
                return int(v.UInt16Val)
            if v.Type == EvtVarTypeUInt32:
                return int(v.UInt32Val)
            if v.Type in (EvtVarTypeUInt64, EvtVarTypeFileTime):
                return int(v.UInt64Val)
            return 0

        return (
            text(EvtSystemProviderName),
            number(EvtSystemEventID),
            number(EvtSystemLevel),
            number(EvtSystemTimeCreated),
            number(EvtSystemEventRecordId),
        )


class Messages:
    """
    Renders event descriptions, with the publisher-metadata handles cached.

    **This is SPEC 18.5, the one term nobody had a number for.** The template
    for a description lives in a message resource belonging to the publisher;
    `EvtOpenPublisherMetadata` finds it and `EvtFormatMessage` fills in the
    insertion strings. The metadata handle is per *provider*, and a channel has
    tens of providers rather than thousands, so caching it is the difference
    between opening a resource DLL once and once per event.

    A provider that cannot be opened is cached as `None` -- a **negative** cache
    entry, so an uninstalled publisher costs one failed open for the whole drain
    instead of one per event. That case is not rare: it is every event from
    software since removed, and every event in an `.evtx` from another machine.
    """

    def __init__(self, initial: int = 4096):
        _require_windows()
        self._meta: dict[str, object | None] = {}
        self._chars = initial
        self._buf = ctypes.create_unicode_buffer(initial)
        self.missing = 0
        self.partial = 0

    def close(self) -> None:
        for h in self._meta.values():
            close(h)
        self._meta.clear()

    def metadata(self, provider: str):
        if provider in self._meta:
            return self._meta[provider]
        ctypes.set_last_error(0)
        h = _wevtapi.EvtOpenPublisherMetadata(None, provider, None, 0, 0)
        self._meta[provider] = h if h else None
        return self._meta[provider]

    def describe(self, event, provider: str) -> str | None:
        """
        The rendered description, or `None` when no template exists.

        `None` is SPEC 18.5's degradation path and is **not** an error: the
        caller renders the structured fields instead, which is strictly more
        useful than Event Viewer's "The description for Event ID ... cannot be
        found".
        """
        meta = self.metadata(provider)
        if meta is None:
            self.missing += 1
            return None

        used = wintypes.DWORD(0)
        for _ in range(2):
            ctypes.set_last_error(0)
            ok = _wevtapi.EvtFormatMessage(
                meta, event, 0, 0, None, EvtFormatMessageEvent,
                self._chars, self._buf, ctypes.byref(used),
            )
            code = 0 if ok else _last_error()
            if ok or code in PARTIAL_MESSAGE_ERRORS:
                if not ok:
                    self.partial += 1
                # `used` counts CHARACTERS, not bytes -- the one place this API
                # changes units, and sizing a wchar buffer in bytes silently
                # truncates every long description to half of itself.
                return self._buf[: max(0, used.value - 1)]
            if code in MISSING_MESSAGE_ERRORS:
                self.missing += 1
                return None
            if code != ERROR_INSUFFICIENT_BUFFER:
                self.missing += 1
                return None
            self._chars = used.value
            self._buf = ctypes.create_unicode_buffer(self._chars)
        self.missing += 1
        return None


class XmlRender:
    """
    Renders a whole event to XML.

    Two uses, and the second is why it is production code rather than bench-only.
    It is the comparison SPEC 18.4 implies but does not measure -- that a system
    render context beats rendering XML and parsing it -- and it is the honest
    route to the structured `EventData` fields for SPEC 18.5's degradation path,
    where no description template exists and the fields are all there is to show.

    A *user* render context would reach those fields without the XML, and is the
    better answer if the degradation rate turns out to matter; M10a measures the
    rate so that decision is made on a number.
    """

    def __init__(self, initial: int = 8192):
        _require_windows()
        self._size = initial
        self._buf = ctypes.create_unicode_buffer(initial)

    def close(self) -> None:
        return None

    def render(self, event) -> str:
        used = wintypes.DWORD(0)
        count = wintypes.DWORD(0)
        for _ in range(2):
            ctypes.set_last_error(0)
            # `EvtRender` sizes in BYTES even for the XML flag, where the buffer
            # holds wide characters -- so the size passed is the character count
            # doubled, and `used` comes back in bytes.
            ok = _wevtapi.EvtRender(
                None, event, EvtRenderEventXml, self._size * 2,
                self._buf, ctypes.byref(used), ctypes.byref(count),
            )
            if ok:
                return self._buf.value
            code = _last_error()
            if code != ERROR_INSUFFICIENT_BUFFER:
                raise _fail("EvtRender(xml)", "event", code)
            self._size = (used.value // 2) + 1
            self._buf = ctypes.create_unicode_buffer(self._size)
        raise _fail("EvtRender(xml)", "event", ERROR_INSUFFICIENT_BUFFER)


# ---------------------------------------------------------------------------
# bookmarks: a resume point that survives a restart -- SPEC 18.6
# ---------------------------------------------------------------------------

def create_bookmark(xml: str | None = None):
    """
    A new bookmark, empty or restored from `render_bookmark`'s XML.

    A bookmark is **strictly better than file identity** for resuming. A file
    source has to infer "is this the same stream?" from size, inode and a head
    sample (SPEC 7.2); a bookmark is a token the log service itself issued,
    naming one record, and `EvtSubscribeStrict` will say so if that record is
    gone rather than guess.
    """
    _require_windows()
    handle = _wevtapi.EvtCreateBookmark(xml)
    if not handle:
        raise _fail("EvtCreateBookmark", "bookmark", _last_error())
    return handle


def update_bookmark(bookmark, event) -> None:
    """Point `bookmark` at `event`. Cheap: no render, no allocation."""
    if not _wevtapi.EvtUpdateBookmark(bookmark, event):
        raise _fail("EvtUpdateBookmark", "bookmark", _last_error())


def render_bookmark(bookmark) -> str:
    """
    A bookmark as the XML that `create_bookmark` reads back.

    `EvtRender` sizes bookmark buffers in **bytes** like an event render and
    unlike `EvtFormatMessage`, which sizes in characters -- the asymmetry that
    cost M10a an afternoon, recorded here as well because this is the second
    place it bites.
    """
    _require_windows()
    used = wintypes.DWORD(0)
    props = wintypes.DWORD(0)
    size = 4096
    while True:
        buf = ctypes.create_string_buffer(size)
        ok = _wevtapi.EvtRender(None, bookmark, EvtRenderBookmark, size, buf,
                                ctypes.byref(used), ctypes.byref(props))
        if ok:
            return buf.raw[:used.value].decode("utf-16-le").rstrip("\x00")
        code = _last_error()
        if code != ERROR_INSUFFICIENT_BUFFER:
            raise _fail("EvtRender(bookmark)", "bookmark", code)
        if used.value <= size:
            raise _fail("EvtRender(bookmark)", "bookmark", code)
        size = used.value


class SignalEvent:
    """
    A manual-reset Windows event object, which is how we keep the thread ours.

    **This class is the whole reason `EvtSubscribe` is safe here.** The API
    offers a callback or a signal handle, and a callback is delivered on an OS
    thread-pool thread -- a thread we did not create, re-entering source state
    that the paint path reads, which SPEC 7.4 forbids outright. With a handle
    the roles invert: Windows sets a flag, and *our* thread decides when to
    wake up and drain.

    Manual reset rather than auto: the contract is that the service signals
    once when records become available, and the consumer drains with `EvtNext`
    until `ERROR_NO_MORE_ITEMS` and only then resets. An auto-reset event would
    be cleared by the wait itself, so records arriving during a drain would
    leave the handle unsignalled with work outstanding.
    """

    def __init__(self) -> None:
        _require_windows()
        self.handle = _kernel32.CreateEventW(None, True, False, None)
        if not self.handle:
            raise _fail("CreateEventW", "subscription", _last_error())

    def wait(self, timeout_ms: int) -> bool:
        """
        True if signalled, False on timeout.

        A timeout is always passed, never `INFINITE`: it is what makes `stop()`
        responsive without a second handle to signal, so a quiet channel costs
        one wake per timeout and a shutdown waits at most that long.
        """
        got = _kernel32.WaitForSingleObject(self.handle, timeout_ms)
        return got == WAIT_OBJECT_0

    def reset(self) -> None:
        _kernel32.ResetEvent(self.handle)

    def set(self) -> None:
        """Only used to break a wait early, on stop."""
        _kernel32.SetEvent(self.handle)

    def close(self) -> None:
        if self.handle:
            _kernel32.CloseHandle(self.handle)
            self.handle = None


def subscribe(channel: str, signal: SignalEvent, *, xpath: str | None = None,
              bookmark=None, strict: bool = True):
    """
    Subscribe to `channel`, resuming after `bookmark` if one is given.

    Raises `SourceError` with `recoverable=False` and the word *gap* in its
    message when `strict` is set and the bookmarked record has been
    overwritten -- see `ERROR_NOT_FOUND`. The caller's job is then to tell the
    reader and re-render, not to retry without `strict`.

    `callback` is passed `None` unconditionally and there is no parameter to
    change that, because a callback would arrive on a thread-pool thread
    (SPEC 7.4). Making it unreachable rather than defaulted is deliberate.
    """
    _require_windows()
    if bookmark is not None:
        flags = EvtSubscribeStartAfterBookmark
        if strict:
            flags |= EvtSubscribeStrict
    else:
        flags = EvtSubscribeToFutureEvents
    flags |= EvtSubscribeTolerateQueryErrors

    handle = _wevtapi.EvtSubscribe(None, signal.handle, channel, xpath,
                                   bookmark, None, None, flags)
    if not handle:
        code = _last_error()
        if code in STALE_BOOKMARK_ERRORS:
            raise SourceError(
                f"The {channel} channel has overwritten the point LogWeave "
                f"stopped reading at, so there is a gap in its history.",
                origin=channel, recoverable=False)
        raise _fail("EvtSubscribe", channel, code)
    return handle

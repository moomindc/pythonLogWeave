"""
The Windows Event Log bindings -- SPEC 18.4, M10a.

Split deliberately. The FILETIME conversion is pure arithmetic and is tested
everywhere, because it is the part that can be *silently* wrong: a timestamp
off by a factor or an epoch still sorts, still renders, and mis-orders a whole
merge (risk R4). The rest needs a real channel and is skipped off Windows.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta

import pytest

from logweave.source import wevtapi as W

WINDOWS_ONLY = pytest.mark.skipif(
    sys.platform != "win32", reason="needs the Windows Event Log service"
)


# ---------------------------------------------------------------------------
# FILETIME -- pure, and tested on every platform
# ---------------------------------------------------------------------------

def test_filetime_zero_is_the_year_1601():
    """
    The epoch itself. `FILETIME_EPOCH_DELTA` is the only constant here that
    cannot be checked by inspection, so it is checked by consequence.
    """
    assert W.filetime_to_utc_iso(W.FILETIME_EPOCH_DELTA) == "1970-01-01T00:00:00.000000Z"


def test_filetime_round_trips_against_datetime():
    """
    The arithmetic and the rendered shape, checked against `datetime`.

    **This test shares `FILETIME_EPOCH_DELTA` with the code, so it cannot
    catch a wrong epoch** -- `test_filetime_zero_is_the_year_1601` is what
    pins that, by asserting the constant's consequence as a literal. What
    this one covers is the division, the truncation and the zero-padding, any
    of which would produce a timestamp that still sorts and is still wrong.
    """
    for iso in ("2026-11-29T14:03:22.123456",
                "1999-12-31T23:59:59.999999",
                "2038-01-19T03:14:08.000001"):
        dt = datetime.fromisoformat(iso).replace(tzinfo=UTC)
        # Integer division by a timedelta, not `total_seconds() * 1e6`: a
        # float seconds value cannot represent a microsecond exactly at these
        # magnitudes, which is the mistake the module itself avoids.
        us = (dt - datetime(1970, 1, 1, tzinfo=UTC)) // timedelta(microseconds=1)
        assert W.filetime_to_utc_iso(us * 10 + W.FILETIME_EPOCH_DELTA) == iso + "Z"

def test_filetime_truncates_rather_than_rounds():
    """
    SPEC 2.2 truncates to microseconds, so a FILETIME's 100-nanosecond
    remainder is dropped and never carried into the next microsecond. Rounding
    here would make one source disagree with every other by a microsecond.
    """
    base = W.FILETIME_EPOCH_DELTA + 1_000_000 * 10
    assert W.filetime_to_utc_iso(base) == "1970-01-01T00:00:01.000000Z"
    assert W.filetime_to_utc_iso(base + 9) == "1970-01-01T00:00:01.000000Z"
    assert W.filetime_to_utc_iso(base + 10) == "1970-01-01T00:00:01.000001Z"


def test_the_rendered_shape_is_the_spec_18_2_timestamp():
    """
    The format is load-bearing: `iso_t_dot_z` is what puts the spill on SPEC
    4.4's vectorised path, and it is matched by position, so the width of every
    field matters. Asserted against the catalogue rather than by eye.
    """
    import numpy as np

    from logweave.index.detect import detect
    from logweave.index.lines import split_lines

    ts = W.filetime_to_utc_iso(W.FILETIME_EPOCH_DELTA + 1_764_000_000_000_000 * 10)
    lines = b"".join(
        f"{ts}  INFO  Provider[{i}]  message {i}\n".encode() for i in range(60)
    )
    buf = np.frombuffer(lines, dtype=np.uint8)
    starts, lens = split_lines(buf)
    det = detect(lines, buf, starts, lens)
    assert det.ok and det.fmt.name == "iso_t_dot_z"
    assert det.fast_path, "the spill must reach the vectorised path"


# ---------------------------------------------------------------------------
# error translation -- SPEC 18.8
# ---------------------------------------------------------------------------

def test_access_denied_names_the_remedy_not_the_number():
    """
    SPEC 18.8: this feature's failures are almost entirely permission-shaped,
    and a bare 'error 5' is worthless to the person hitting it.
    """
    exc = W._fail("EvtQuery", "Security", W.ERROR_ACCESS_DENIED)
    assert "Security" in str(exc)
    assert "Event Log Readers" in str(exc) or "elevated" in str(exc)


def test_a_missing_channel_is_distinguished_from_access_denied():
    denied = str(W._fail("EvtQuery", "Security", W.ERROR_ACCESS_DENIED))
    missing = str(W._fail("EvtQuery", "Nope", W.ERROR_EVT_CHANNEL_NOT_FOUND))
    assert denied != missing
    assert "no such channel" in missing


def test_partial_and_missing_message_codes_are_different_outcomes():
    """
    The distinction is the whole of SPEC 18.5's degradation design: an
    unresolved *insert* means the template rendered and one substitution
    failed, which still says what happened, where a missing *template* means
    there is nothing to show but the structured fields.
    """
    assert not (W.PARTIAL_MESSAGE_ERRORS & W.MISSING_MESSAGE_ERRORS)
    assert W.ERROR_EVT_MESSAGE_NOT_FOUND in W.MISSING_MESSAGE_ERRORS


# ---------------------------------------------------------------------------
# against a real channel
# ---------------------------------------------------------------------------

@WINDOWS_ONLY
def test_a_channel_and_a_file_differ_by_one_flag():
    """SPEC 18.1's premise, which is why there is one source class and not two."""
    assert W.EvtQueryChannelPath != W.EvtQueryFilePath
    chan = W.open_query("System")
    try:
        assert chan
    finally:
        W.close(chan)


@WINDOWS_ONLY
def test_reading_the_system_channel_yields_plausible_events():
    q = W.open_query("System")
    sysvals = W.SystemValues()
    try:
        batch = W.next_batch(q, 16)
        assert batch, "the System channel should never be empty"
        seen = []
        for ev in batch:
            try:
                prov, eid, lvl, ft, rid = sysvals.render(ev)
                seen.append((prov, eid, lvl, ft, rid))
            finally:
                W.close(ev)
        for prov, _eid, lvl, ft, rid in seen:
            assert prov, "every event has a provider"
            assert 0 <= lvl <= 5, f"Windows levels are 0-5, got {lvl}"
            assert ft > W.FILETIME_EPOCH_DELTA, "timestamp must be after 1970"
            assert W.filetime_to_utc_iso(ft).endswith("Z")
            assert rid >= 0
    finally:
        sysvals.close()
        W.close(q)


@WINDOWS_ONLY
def test_the_result_set_ends_with_an_empty_batch_not_an_error():
    """
    `EvtNext` signals the end with FALSE plus ERROR_NO_MORE_ITEMS, which must
    read as "done" and not as a failure -- otherwise every complete drain of
    every channel ends in an exception.
    """
    q = W.open_query("System", xpath="*[System[EventRecordID=1]]")
    try:
        drained = 0
        while drained < 10_000:
            batch = W.next_batch(q, 8)
            if not batch:
                break
            drained += len(batch)
            for ev in batch:
                W.close(ev)
        else:
            pytest.fail("the filtered query never ended")
    finally:
        W.close(q)


@WINDOWS_ONLY
def test_a_description_is_rendered_and_the_provider_cache_is_reused():
    q = W.open_query("System")
    sysvals, msgs = W.SystemValues(), W.Messages()
    try:
        described = 0
        events = 0
        while events < 200:
            batch = W.next_batch(q, 64)
            if not batch:
                break
            for ev in batch:
                try:
                    prov, _eid, _lvl, _ft, _rid = sysvals.render(ev)
                    if msgs.describe(ev, prov):
                        described += 1
                finally:
                    W.close(ev)
                events += 1
        assert events > 0
        assert described > 0, "some System events must have a description"
        # Tens of providers, not one per event -- the premise the per-provider
        # metadata cache rests on (SPEC 18.5).
        assert len(msgs._meta) < events
    finally:
        msgs.close()
        sysvals.close()
        W.close(q)


@WINDOWS_ONLY
def test_xml_render_contains_the_system_section():
    q = W.open_query("System")
    xml = W.XmlRender()
    try:
        batch = W.next_batch(q, 1)
        assert batch
        try:
            doc = xml.render(batch[0])
        finally:
            W.close(batch[0])
        assert "<System>" in doc and "TimeCreated" in doc
    finally:
        W.close(q)


@pytest.mark.skipif(sys.platform == "win32", reason="the non-Windows path")
def test_off_windows_the_bindings_refuse_rather_than_crash():
    """
    NFR-18: no decision may structurally block Linux or macOS. The module must
    *import* and fail with something a caller can report.
    """
    from logweave.source.base import SourceError

    assert not W.IS_WINDOWS
    with pytest.raises(SourceError):
        W.open_query("System")

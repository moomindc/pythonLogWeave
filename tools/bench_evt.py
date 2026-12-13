#!/usr/bin/env python3
"""
The SPEC 18.5 measurement  --  what an Event Log description costs. M10a.

**This is the one number the rest of phase 2's design was waiting on.** SPEC
18.2 forces rendering to happen at *ingest* -- the index stores byte offsets
into the spill, so the text must exist before anything can be indexed -- which
makes ingest throughput the whole of this feature's performance story. SPEC 18.5
therefore declined to specify a rendering strategy until this had run.

Six strategies over the same events, because the first run showed the cost was
not where the design assumed and a decomposition was needed to find it:

  A0  values, no extract    `EvtRender` with a system context, nothing read out.
                            Isolates the API call from the Python that follows.
  A   values               A0 plus pulling the five system fields into Python.
  B   values + description A plus `EvtOpenPublisherMetadata` (cached per
                            provider) and `EvtFormatMessage` per event. What a
                            reader actually wants to see.
  Bt  B across threads     The same, over a thread pool. `EvtFormatMessage` is
                            a DLL call, so the GIL is released for its duration
                            -- M9 made exactly this bet on `np.lexsort` and got
                            3.3x. Worth a measurement rather than an assumption.
  C   XML                  `EvtRender` to XML, buffer length only.
  C'  XML + extract        C plus pulling the same five fields back out of the
                            XML with `str.find`. **This** is the like-for-like
                            comparison against A; C alone flatters XML by not
                            doing the work A does.

Method
------
A warm-up drain first, so no strategy pays for another's cold channel, then
`--repeat` rounds **alternating** every strategy, and the median of each. The
alternation is the point: a single A-then-B run cannot distinguish a slow
strategy from a cold cache, because the channel is read for the first time in
round one whichever strategy happens to go first.

Usage
-----
    python tools/bench_evt.py
    python tools/bench_evt.py --channel Application --events 5000 --threads 8
    python tools/bench_evt.py --channel Security --events 2000     # needs admin

Windows only.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import statistics
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from logweave.source.base import SourceError  # noqa: E402
from logweave.source.wevtapi import (  # noqa: E402
    Messages,
    SystemValues,
    XmlRender,
    close,
    filetime_to_utc_iso,
    next_batch,
    open_query,
)

#: A busy server's Security channel, as the figure to extrapolate to. The
#: channels on a workstation are far smaller, so quoting one of those as "the
#: cost" would understate the only case that can actually hurt.
STRESS_EVENTS = 500_000

MODES = ("values_raw", "values", "describe", "describe_mt", "xml", "xml_parse")

LABELS = {
    "values_raw": "A0 values, no extract",
    "values": "A  values",
    "describe": "B  + description",
    "describe_mt": "Bt + description, {t} threads",
    "xml": "C  XML, length only",
    "xml_parse": "C' XML + extract",
}


def xml_fields(doc: str) -> tuple[str, int, int, str]:
    """
    The five system fields back out of the XML, as cheaply as is honest.

    `str.find` rather than an XML parser: the point of the comparison is to give
    the XML route its best case, and a real parse would only be slower.
    """
    def between(open_tag: str, close_tag: str, frm: int = 0) -> str:
        i = doc.find(open_tag, frm)
        if i < 0:
            return ""
        i += len(open_tag)
        j = doc.find(close_tag, i)
        return doc[i:j] if j > 0 else ""

    prov = between('Provider Name="', '"')
    eid = between("<EventID>", "</EventID>") or between('<EventID Qualifiers="', "<")
    lvl = between("<Level>", "</Level>")
    ts = between('SystemTime="', '"')
    return prov, int(eid) if eid.isdigit() else 0, int(lvl) if lvl.isdigit() else 0, ts


_local = threading.local()


def _describe_batch(batch) -> int:
    """
    A whole batch, rendered on whatever thread the pool put it on.

    **Per batch, not per event, and the first version of this harness got it
    wrong.** Submitting one `Future` per event measured 0.72x on a *single*
    worker thread -- slower than no pool at all -- because the dispatch cost
    per task exceeded the ~250 us of work inside it. A measurement whose
    overhead is the same order as the thing measured says nothing about the
    API, only about the harness. At 256 events a task the dispatch is noise.

    `SystemValues` and `Messages` each own a mutable output buffer and a
    cache, so they are **per thread** rather than shared: sharing the buffer
    would be a race that yields a plausible wrong description rather than a
    crash. The per-thread metadata caches do mean each thread opens the
    publishers once, which is a real cost and is why this is reported at
    several thread counts rather than one.
    """
    sysvals = getattr(_local, "sysvals", None)
    if sysvals is None:
        sysvals = _local.sysvals = SystemValues()
        _local.msgs = Messages()
    msgs = _local.msgs
    total = 0
    for ev in batch:
        try:
            prov, eid, lvl, ft, _rid = sysvals.render(ev)
            text = msgs.describe(ev, prov)
            body = text or f"EventID={eid}"
            total += len(
                f"{filetime_to_utc_iso(ft)}  {lvl}  {prov}[{eid}]  {body}"
            )
        finally:
            close(ev)
    return total

def drain(channel: str, limit: int, mode: str, threads: int = 4):
    """
    Read `limit` events in one mode and time it.

    Every event handle is closed as it is consumed rather than at the end of the
    batch: they are kernel objects, and a half-million-event drain that defers
    closing is a handle leak that presents as a memory leak.
    """
    query = open_query(channel)
    sysvals = SystemValues() if mode.startswith("values") or mode == "describe" else None
    msgs = Messages() if mode == "describe" else None
    xml = XmlRender() if mode.startswith("xml") else None
    pool = cf.ThreadPoolExecutor(threads) if mode == "describe_mt" else None

    n = 0
    chars = 0
    t0 = time.perf_counter()
    try:
        pending: list = []
        while n < limit:
            batch = next_batch(query)
            if not batch:
                break
            if len(batch) > limit - n:
                for extra in batch[limit - n:]:
                    close(extra)
                batch = batch[: limit - n]
            n += len(batch)

            if mode == "describe_mt":
                pending.append(pool.submit(_describe_batch, batch))
                continue

            for ev in batch:
                try:
                    if mode == "xml":
                        chars += len(xml.render(ev))
                    elif mode == "xml_parse":
                        prov, eid, lvl, ts = xml_fields(xml.render(ev))
                        chars += len(prov) + len(ts) + eid + lvl
                    else:
                        prov, eid, lvl, ft, _rid = sysvals.render(ev)
                        if mode == "values_raw":
                            chars += 1
                        elif mode == "values":
                            chars += len(prov) + len(filetime_to_utc_iso(ft)) + eid + lvl
                        else:
                            text = msgs.describe(ev, prov)
                            body = text or f"EventID={eid}"
                            chars += len(
                                f"{filetime_to_utc_iso(ft)}  {lvl}  {prov}[{eid}]  {body}"
                            )
                finally:
                    close(ev)
        if mode == "describe_mt":
            chars = sum(f.result() for f in pending)
    finally:
        elapsed = time.perf_counter() - t0
        stats = {"chars": chars}
        if msgs is not None:
            stats["providers"] = len(msgs._meta)
            stats["missing"] = msgs.missing
            stats["partial"] = msgs.partial
            msgs.close()
        if sysvals is not None:
            sysvals.close()
        if pool is not None:
            pool.shutdown(wait=True)
        close(query)
    return n, elapsed, stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Measure Event Log rendering throughput (SPEC 18.5).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--channel", default="System")
    ap.add_argument("--events", type=int, default=3000)
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--threads", type=int, default=4)
    args = ap.parse_args(argv)

    if sys.platform != "win32":
        print("bench_evt: Windows only.", file=sys.stderr)
        return 2

    try:
        got, _, _ = drain(args.channel, min(args.events, 200), "describe")
    except SourceError as exc:
        print(f"bench_evt: {exc}", file=sys.stderr)
        return 1
    if got == 0:
        print(f"bench_evt: {args.channel} returned no events", file=sys.stderr)
        return 1
    print(f"warm-up: {got} events from {args.channel}", file=sys.stderr)

    runs: dict[str, list[float]] = {m: [] for m in MODES}
    counts: dict[str, int] = {}
    last: dict[str, dict] = {}
    for r in range(args.repeat):
        for mode in MODES:
            n, secs, stats = drain(args.channel, args.events, mode, args.threads)
            runs[mode].append(secs)
            counts[mode] = n
            last[mode] = stats
            print(f"  round {r + 1} {mode:<12} {n:>7} events {secs * 1000:8.1f} ms",
                  file=sys.stderr)

    print(f"\n{args.channel}: {counts['values']} events, "
          f"median of {args.repeat} alternating rounds\n")
    print(f"{'strategy':<32} {'ms':>9} {'events/s':>12} {'us/event':>10}")
    med = {}
    for mode in MODES:
        secs = statistics.median(runs[mode])
        med[mode] = secs
        n = counts[mode]
        label = LABELS[mode].format(t=args.threads)
        print(f"{label:<32} {secs * 1000:>9.1f} {n / secs:>12,.0f} "
              f"{secs / n * 1e6:>10.1f}")

    n = counts["describe"]
    per = lambda m: med[m] / counts[m] * 1e6  # noqa: E731
    print(f"\ndescription alone:      {per('describe') - per('values'):8.1f} us/event"
          f"   ({med['describe'] / med['values']:.1f}x strategy A)")
    print(f"field extraction alone: {per('values') - per('values_raw'):8.1f} us/event"
          f"   (A minus A0 -- Python, not the API)")
    print(f"threading speedup:      {med['describe'] / med['describe_mt']:8.2f}x"
          f"   on {args.threads} threads")
    faster = "XML is CHEAPER" if med["xml_parse"] < med["values"] else "values context wins"
    print(f"A vs C': {per('values'):.1f} vs {per('xml_parse'):.1f} us/event -- {faster}")

    st = last["describe"]
    print(f"\nproviders opened: {st.get('providers', 0)}"
          f"   missing templates: {st.get('missing', 0)}"
          f" ({100.0 * st.get('missing', 0) / n:.1f}%)"
          f"   partial: {st.get('partial', 0)}")
    print(f"spill text: {st['chars'] / n:.0f} chars/event")

    print(f"\nextrapolated to {STRESS_EVENTS:,} events (a busy Security channel):")
    for mode in ("values", "describe", "describe_mt"):
        print(f"  {LABELS[mode].format(t=args.threads):<32}"
              f" {STRESS_EVENTS * med[mode] / counts[mode]:8.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

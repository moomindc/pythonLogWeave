#!/usr/bin/env python3
"""
LogWeave benchmark harness  --  milestone M0.

Exists before the code it judges, on purpose. PRD risk R1 is that Python cannot
reach NFR-3's >=100 MB/s indexing throughput, and PRD D8 forbids native code
until a benchmark proves it necessary. This is that benchmark.

    python tools/bench.py                          # synthetic 64MB chunk
    python tools/bench.py --chunk-mb 8 --reps 1    # quick, for CI
    python tools/bench.py --file tests/corpus/perf-1gb/single.log
    python tools/bench.py --json out.json
    python tools/bench.py --gate                   # fail on regression vs baseline
    python tools/bench.py --update-baseline

The committed baseline lives in tools/bench_baseline.json. Shared CI runners are
far too noisy for a tight gate, so CI runs with a deliberately generous
tolerance and the real gate is the local one.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

# Pessimistic scaling factor for projecting the single-core kernel figures onto
# the process pool of SPEC 5.3. Chunks and files are independent, so the real
# figure is closer to linear, but memory bandwidth is shared.
PARALLEL_EFFICIENCY = 0.70

sys.path.insert(0, str(Path(__file__).resolve().parent))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# The shipped modules. From M1 the gate measures the code that actually runs;
# before that it measured prototypes, which is no longer honest now that real
# ones exist.
# Still only in the prototype, and deliberately so:
#   * extract_fixed_iso    -- M0's hardcoded-ISO kernel, kept as a reference row
#                             so the cost of the shipped kernel's generality and
#                             field validation stays visible instead of becoming
#                             the new normal.
#   * extract_scalar_strptime -- what logmerger does today. There is no shipped
#                             equivalent and there should not be.
#   * histogram/cumulative/strip -- M0's prototypes, kept as reference rows
#                             beside the shipped `index.histogram` ones. They
#                             run at the million buckets SPEC 8.1 originally
#                             specified, which is exactly the measurement that
#                             justified capping the shipped version at 65536:
#                             the prototype's `build_cumulative` row is the
#                             7.4ms repaint the cap and the prefix sum exist to
#                             remove.
from _prototypes import (  # noqa: E402
    build_cumulative,
    extract_fixed_iso,
    extract_scalar_strptime,
    histogram,
    strip_aggregate,
)

from logweave.index import extract as _ex  # noqa: E402
from logweave.index.civil import (  # noqa: E402
    format_wall_us,
    wall_us_to_datetime,
)
from logweave.index.detect import detect  # noqa: E402
from logweave.index.fileindex import FileIndex  # noqa: E402
from logweave.index.histogram import MAX_BUCKETS, Histogram  # noqa: E402
from logweave.index.lines import group_entries, split_lines  # noqa: E402
from logweave.index.severity import (  # noqa: E402
    severity_at_offset,
    severity_scan,
)
from logweave.merge import MergeIndex, merge_of  # noqa: E402

# By their real modules, not through `logweave.profile`: the package
# re-exports `resolve` as a *function*, so `profile.resolve` is not the module
# and `profile.resolve.resolve` does not exist. The same trap caught a test.
from logweave.profile.model import Bookmark, Profile, SourceSpec  # noqa: E402
from logweave.profile.resolve import resolve as resolve_profile  # noqa: E402
from logweave.profile.toml_io import dump as dump_profile  # noqa: E402
from logweave.profile.toml_io import loads as load_profile  # noqa: E402
from logweave.session.timefmt import (  # noqa: E402
    TimeDisplay,
    TimeFormatter,
    TimeMode,
)


def fake_index(ts: np.ndarray) -> FileIndex:
    """
    A `FileIndex` carrying only what the merge reads.

    The merge benches run on synthetic timestamp arrays rather than real indexed
    files, so that row counts can be set independently of how much log text
    would be needed to produce them -- two million rows is the interesting scale
    and generating two million real lines per run is not.
    """
    n = int(ts.size)
    return FileIndex(
        ts=np.ascontiguousarray(ts, dtype=np.int64),
        off=np.arange(n + 1, dtype=np.uint64) * 100,
        flags=np.zeros(n, dtype=np.uint8),
        line_no=np.arange(n, dtype=np.uint32) + 1,
    )

SEV_WORDS = ["INFO", "INFO", "INFO", "DEBUG", "INFO", "WARN", "INFO",
             "DEBUG", "ERROR", "INFO", "TRACE", "INFO", "WARN", "INFO",
             "INFO", "NOTICE"]
MSGS = ["request accepted", "pool resized 32 -> 64", "upstream timeout after 30s",
        "retry 1/3 scheduled", "flushed 240 records", "slow query took 2841ms",
        "worker 7 started", "connection pool exhausted", "checkpoint written",
        "resolved upstream to 10.2.0.14:8443", "heartbeat ack in 4ms"]


# ---------------------------------------------------------------------------
# input
# ---------------------------------------------------------------------------

def synth_chunk(target_bytes: int) -> bytes:
    """A chunk in the fixed-position ISO format the fast path targets."""
    out = bytearray()
    us = 1_791_500_000_000_000
    i = 0
    while len(out) < target_bytes:
        us += 97_000
        secs, frac = divmod(us, 1_000_000)
        days, rem = divmod(secs, 86400)
        # cheap civil date for a fixed reference day; exact values are irrelevant
        # to throughput, only the byte layout is
        y, mo = 2026, 10
        d = 4 + (days % 20)
        h, r = divmod(rem, 3600)
        mi, s = divmod(r, 60)
        out += (f"{y:04d}-{mo:02d}-{d:02d} {h:02d}:{mi:02d}:{s:02d}.{frac:06d} "
                f"{SEV_WORDS[i & 15]} [{i:09d}] {MSGS[i % len(MSGS)]}\n").encode("ascii")
        i += 1
    return bytes(out)


def load_chunk(path: Path | None, mb: int) -> tuple[bytes, str]:
    target = mb << 20
    if path is None:
        return synth_chunk(target), f"synthetic {mb}MB"
    with path.open("rb") as fh:
        data = fh.read(target)
    cut = data.rfind(b"\n")
    if cut > 0:
        data = data[:cut + 1]
    return data, f"{path.name} first {len(data) / (1 << 20):.1f}MB"


# ---------------------------------------------------------------------------
# harness
# ---------------------------------------------------------------------------

@dataclass
class Result:
    name: str
    unit: str
    value: float
    seconds: float
    higher_is_better: bool = True
    note: str = ""


@dataclass
class Bench:
    results: list[Result] = field(default_factory=list)
    reps: int = 3

    def time(self, fn, reps: int | None = None) -> float:
        n = reps or self.reps
        best = float("inf")
        for _ in range(n):
            t0 = time.perf_counter()
            fn()
            best = min(best, time.perf_counter() - t0)
        return best

    def throughput(self, name: str, fn, nbytes: int, *, reps=None, note=""):
        s = self.time(fn, reps)
        self.results.append(Result(name, "MB/s", nbytes / (1 << 20) / s, s, True, note))

    def rowrate(self, name: str, fn, nrows: int, *, reps=None, note=""):
        s = self.time(fn, reps)
        self.results.append(Result(name, "Mrow/s", nrows / 1e6 / s, s, True, note))

    def latency(self, name: str, fn, calls: int, *, reps=None, note=""):
        s = self.time(fn, reps)
        self.results.append(Result(name, "us/call", s / calls * 1e6, s, False, note))


# ---------------------------------------------------------------------------
# benchmarks
# ---------------------------------------------------------------------------

SCALAR_CAP = 150_000     # scalar paths are slow; cap and extrapolate


def run_index_benches(b: Bench, chunk: bytes) -> dict:
    nbytes = len(chunk)
    buf = np.frombuffer(chunk, np.uint8)

    # lone_cr=False measures the single-pass fast path; the lone-CR variant is
    # measured separately so the cost of FR-6's secondary scan is visible.
    b.throughput("split_lines", lambda: split_lines(buf, lone_cr=False), nbytes)
    b.throughput("split_lines_lone_cr", lambda: split_lines(buf, lone_cr=True), nbytes,
                 note="FR-6 secondary scan")
    starts, lens = split_lines(buf, lone_cr=False)
    n = starts.size

    # Detection runs once per file, so it is not on the throughput path -- but it
    # decides which path everything else takes, so its own cost is reported and
    # the layout it produces is what the kernels below are measured against.
    b.latency("detect_format", lambda: detect(chunk, buf, starts, lens), 1,
              note="once per file, over the whole bench chunk; the indexer "
                   "samples only DETECT_BYTES, so this is an upper bound")
    det = detect(chunk, buf, starts, lens)
    if det.layout is None:
        raise SystemExit(
            f"benchmark chunk did not reach the vectorised path: {det.describe()}\n"
            f"notes: {det.notes}"
        )

    b.throughput("extract_vectorised", lambda: _ex.extract(buf, starts, lens, det.layout),
                 nbytes, note=f"SPEC 4.4 fast path, {det.layout.describe()}")
    res = _ex.extract(buf, starts, lens, det.layout)
    valid = res.valid
    b.rowrate("extract_vectorised_rows",
              lambda: _ex.extract(buf, starts, lens, det.layout), n)

    # M0's hardcoded-ISO kernel, for reference only. The shipped kernel is
    # layout-driven and range-validates its fields, which costs ~17%; keeping
    # this row means that trade stays visible rather than becoming invisible.
    b.throughput("extract_vectorised_m0_hardcoded",
                 lambda: extract_fixed_iso(buf, starts, lens), nbytes,
                 note="M0 prototype, one format, no field validation")

    # Scalar comparisons, on a capped slice, reported at the same scale.
    cap = min(SCALAR_CAP, n)
    cap_starts = starts[:cap]
    cap_lens = lens[:cap]
    cap_bytes = int(starts[cap] if cap < n else nbytes)
    b.throughput("extract_scalar_regex",
                 lambda: _ex.extract_scalar(chunk, cap_starts, cap_lens,
                                            det.fmt, det.pattern),
                 cap_bytes, reps=1,
                 note=f"shipped fallback + oracle, {cap} lines extrapolated")
    b.throughput("extract_scalar_strptime",
                 lambda: extract_scalar_strptime(chunk, cap_starts), cap_bytes, reps=1,
                 note="what logmerger does today")

    # Severity: the fixed-offset fast path versus the general regex fallback.
    sev_off = det.severity_offset
    if sev_off is not None:
        b.throughput("severity_fixed_offset",
                     lambda: severity_at_offset(buf, starts, lens, sev_off), nbytes,
                     note=f"vectorised, level word at offset {sev_off}")
    b.throughput("severity_regex_insensitive",
                 lambda: severity_scan(chunk, starts, n), nbytes,
                 reps=1, note="fallback: regex over every byte (risk R11)")

    sev = (severity_at_offset(buf, starts, lens, sev_off) if sev_off is not None
           else severity_scan(chunk, starts, n))
    opens, _spans = group_entries(valid)
    ets = res.ts[opens]
    esev = sev[opens]
    nent = ets.size

    if nent > 1:
        t0 = int(ets[0])
        span = max(1, int(ets[-1]) - t0)
        nbk = max(1, min(1_000_000, span // 1_000_000 + 1))
        bk = max(1, span // nbk + 1)
        b.rowrate("histogram", lambda: histogram(ets, esev, t0, bk, nbk), nent)
        hist = histogram(ets, esev, t0, bk, nbk)
        b.latency("build_cumulative", lambda: build_cumulative(hist), 1,
                  note="once per append, not per repaint")
        cum = build_cumulative(hist)
        edges = np.linspace(0, nbk, 801).astype(np.int64)
        b.latency("strip_repaint_800px", lambda: strip_aggregate(cum, edges), 1,
                  note="SPEC 8.2/8.3; must fit inside a 16ms frame (NFR-5)")
        run_overview_benches(b, ets, esev)

    # The headline number: everything NFR-3 covers, in one pass.
    def full_pipeline():
        bb = np.frombuffer(chunk, np.uint8)
        st, ln = split_lines(bb, lone_cr=False)
        r = _ex.extract(bb, st, ln, det.layout)
        sv = (severity_at_offset(bb, st, ln, sev_off) if sev_off is not None
              else severity_scan(chunk, st, st.size))
        o, _ = group_entries(r.valid)
        return o.size, sv.size

    b.throughput("INDEX_TOTAL", full_pipeline, nbytes,
                 note="NFR-3 gate: split + extract + severity + entries")

    def full_pipeline_fallback():
        bb = np.frombuffer(chunk, np.uint8)
        st, ln = split_lines(bb, lone_cr=False)
        r = _ex.extract(bb, st, ln, det.layout)
        sv = severity_scan(chunk, st, st.size)
        o, _ = group_entries(r.valid)
        return o.size, sv.size

    b.throughput("INDEX_TOTAL_regex_fallback", full_pipeline_fallback, nbytes, reps=1,
                 note="worst case: unpredictable severity position")

    return {"lines": int(n), "entries": int(nent), "severity_offset": sev_off}


def run_overview_benches(b: Bench, ts: np.ndarray, sev: np.ndarray) -> None:
    """
    The shipped overview histogram -- SPEC 8.1, risk R3.

    The rows above measure M0's prototype at the million buckets SPEC 8.1
    originally asked for. These measure what ships, at the 65536-bucket cap,
    and the pair is the argument for the cap: the prototype's prefix sum is
    half a frame and the shipped one is a small fraction of one, for resolution
    that no display can show.

    `strip_repaint_shipped` is the number risk R3 turns on. It must stay far
    inside the 16 ms frame budget (NFR-5) *per strip*, because D4 ships two of
    them and they repaint together.
    """
    nent = ts.size
    b.rowrate("overview_histogram", lambda: Histogram.build(ts, sev), nent,
              note=f"shipped, <= {MAX_BUCKETS} buckets")

    hist = Histogram.build(ts, sev)
    b.latency("overview_prefix_sum", lambda: _fresh_cum(hist), 1,
              note="once per index or append, never in a repaint")

    _ = hist.cum
    edges = np.linspace(hist.t0, hist.t0 + hist.nbuckets * hist.bucket_us,
                        801).astype(np.int64)
    b.latency("strip_repaint_shipped", lambda: hist.range_counts(edges), 1,
              note="one strip, 800px; D4 paints two (risk R3)")

    print(f"  overview: {hist.nbuckets} buckets of {hist.bucket_us / 1e6:.0f}s, "
          f"{hist.nbytes() / 1e6:.2f} MB with the prefix sum "
          f"(SPEC 8.1 budget: a few MB a source)")


def _fresh_cum(hist: Histogram):
    """Force the prefix sum to be rebuilt, which is what an append costs."""
    hist.invalidate()
    return hist.cum


def run_merge_benches(b: Bench, rows: int, k: int, seed: int = 7) -> None:
    rng = np.random.default_rng(seed)
    per = max(2, rows // k)
    arrays = []
    for _ in range(k):
        steps = rng.integers(1, 200_000, size=per, dtype=np.int64)
        arrays.append(np.cumsum(steps) + 1_791_500_000_000_000)
    total = sum(a.size for a in arrays)

    def fresh() -> MergeIndex:
        return merge_of([fake_index(a) for a in arrays])

    # Construction builds the checkpoints, so this measures SPEC 6.3 end to end.
    b.rowrate("merge_build_checkpoints", fresh, total, reps=1,
              note=f"SPEC 6.3, {k} sources x {per} rows")

    m = fresh()
    lo, hi = int(min(a[0] for a in arrays)), int(max(a[-1] for a in arrays))
    probes = rng.integers(lo, hi, size=2000, dtype=np.int64).tolist()

    b.latency("merge_time_to_row",
              lambda: [m.time_to_row(t) for t in probes], len(probes),
              note="NFR-6 seek; O(k log n), no replay")

    # Cold: clear the block cache before each probe, so every seek pays a full
    # replay from its preceding checkpoint. Rebuilding the index instead would
    # measure checkpoint construction, which is ~250ms and has nothing to do
    # with the cost of a seek.
    rowprobes = rng.integers(0, total, size=200, dtype=np.int64).tolist()

    def cold_seeks():
        for i in rowprobes:
            m.clear_cache()
            m.row_at(int(i))

    b.latency("merge_row_at_cold", cold_seeks, len(rowprobes),
              note="cold: full replay from the preceding checkpoint")

    # Warm: a working set small enough to stay cached, which is what a user
    # reading one region of the file actually does. Reusing the random probes
    # here would measure misses again -- 200 probes over 488 blocks miss a
    # 64-block cache almost every time, which is the cold case under a new name.
    nearby = (rng.integers(0, max(1, total - 60), size=8, dtype=np.int64).tolist() * 25)
    for i in nearby[:8]:
        m.row_at(int(i))

    b.latency("merge_row_at_warm",
              lambda: [m.row_at(int(i)) for i in nearby], len(nearby),
              note="warm: working set resident in the block cache")

    blocks = rng.integers(0, max(1, total - 4096), size=200, dtype=np.int64).tolist()
    b.latency("merge_block_4096",
              lambda: [m.rows(int(i), 4096) for i in blocks], len(blocks),
              note="one block replay; the cache absorbs repeats")

    # The number that actually decides whether scrolling is smooth: 60 rows at a
    # time, walking forward, which is what a real scroll does.
    seq = list(range(0, min(total - 60, 120_000), 60))
    scroll = fresh()

    def scroll_pass():
        for s in seq:
            scroll.rows(s, 60)

    b.latency("merge_paint_60rows_scrolling", scroll_pass, len(seq), reps=1,
              note="NFR-5: one frame of rows, sequential; must fit 16ms")

    starts = rng.integers(0, max(1, total - 64), size=2000, dtype=np.int64).tolist()
    b.latency("merge_paint_60rows_random",
              lambda: [m.rows(int(i), 60) for i in starts], len(starts),
              note="NFR-5: worst case, jumping around")

    cp = m.checkpoint_bytes
    b.results.append(Result("checkpoint_bytes_per_1M_rows", "MB/1M",
                            m.stats.mb_per_1m_rows, 0.0, False,
                            f"vs 8 MB/1M if materialised ({cp / 1e6:.2f}MB total)"))
    b.results.append(Result("merge_cache_hit_rate_scrolling", "ratio",
                            scroll.stats.hit_rate, 0.0, True,
                            "SPEC 6.2 block cache, during a sequential scroll"))


# ---------------------------------------------------------------------------
# reporting
# ---------------------------------------------------------------------------

def run_cache_benches(b: Bench, chunk: bytes) -> None:
    """
    The sidecar cache -- NFR-4 (SPEC 5.4).

    Measured on a real file, because the whole claim is about what the OS does
    with a page-aligned mapping and the thing being measured is *not reading*.
    A warm reopen's cost is per file -- a stat, a 64 KB hash, a memmap -- so it
    is reported as a latency and not a throughput: the figure that matters is
    milliseconds per file, and it should not move when the file gets bigger.
    """
    from logweave.index.cached import open_index
    from logweave.index.civil import epoch_us_to_wall_us
    from logweave.source.file import FileSource

    with tempfile.TemporaryDirectory(prefix="logweave-bench-") as tmp:
        work = Path(tmp)
        log = work / "bench.log"
        log.write_bytes(chunk)
        root = work / "cache"
        mtime = epoch_us_to_wall_us(int(log.stat().st_mtime * 1_000_000))

        def once():
            src = FileSource(log)
            src.open()
            try:
                out = open_index(src, mtime_wall_us=mtime, path=log, root=root)
                out.index.release()
                return out
            finally:
                src.close()

        t0 = time.perf_counter()
        cold = once()
        cold_s = time.perf_counter() - t0
        if cold.status != "miss":
            raise SystemExit(f"cache bench did not start cold: {cold.status}")

        # Once only, and not best-of-three: the second run would be a hit.
        b.results.append(Result(
            "cache_first_index", "MB/s",
            len(chunk) / (1 << 20) / cold_s, cold_s, True,
            note=f"one run, cold; {cold.index.n:,} entries, includes writing "
                 f"the sidecar"))

        warm = once()
        if warm.status != "hit":
            raise SystemExit(f"cache bench did not warm: {warm.status}")

        # One call per rep, and the best of them: a warm open is a few
        # milliseconds, so an average would mostly report the scheduler.
        b.latency("cache_warm_reopen", once, 1,
                  note="NFR-4: per file, not per byte; budget 2.0s for a "
                       "whole 10GB set")

        size = sum(p.stat().st_size for p in root.glob("*.lwi"))
        # The histogram is in the sidecar from M5 (SPEC 8.1) and is a fixed
        # cost rather than a per-entry one, so it is subtracted out before the
        # per-entry figure is reported and stated separately. Left in, this row
        # would rise or fall with the span of the log rather than with its
        # entries, and the number would stop meaning what its name says.
        overview = warm.index.hist.counts.nbytes if warm.index.hist else 0
        b.results.append(Result(
            "cache_bytes_per_entry", "B/entry",
            (size - overview) / max(1, warm.index.n), 0.0, False,
            note=f"off+ts+flags+line_no; {size / (1 << 20):.1f}MB sidecar "
                 f"including {overview / (1 << 20):.1f}MB of overview histogram"))


MARK_SUBJECT_BYTES = 2 << 20
"""
How much log text the mark-scan rows are measured over.

Two megabytes, because the slowest row is 0.77 MB/s and the harness has to stay
something a person runs before a commit. Independent of `--chunk-mb` on
purpose: these rows are a property of `re`, not of the corpus size, so pinning
the subject keeps them comparable across runs of different shapes -- and keeps
them out of the baseline's workload check for the same reason.
"""


def run_mark_benches(b: Bench, chunk: bytes) -> None:
    """
    What a strip mark costs -- FR-31a, SPEC 10.1, 14.1f.

    The measurement that decided the design of `session.marks`, and the one
    that decided marking has to be opt-in at all. `re` has no DFA: an
    alternation is tried branch by branch at every position, so a scan's
    throughput falls roughly linearly in the number of branches -- which means
    the paint path's single-alternation trick (SPEC 10.1) is exactly the wrong
    shape for a whole-file scan.

    Every row is the same subject, so only the pattern differs.

    **The subject is capped at `MARK_SUBJECT_BYTES`, not the whole chunk**, and
    that is a consequence of the thing being measured rather than a shortcut.
    The last row runs at 0.77 MB/s, so over a 64 MB chunk it alone would be 83
    seconds a rep -- four minutes of a harness that has to stay runnable. A
    throughput figure does not need a big subject; it needs the same subject
    for every row, which is what this gives.
    """
    import re as _re

    from logweave.highlight import default_ruleset

    chunk = chunk[:MARK_SUBJECT_BYTES]

    # Patterns that do not match, so the figure is scanning cost and not match
    # bookkeeping -- a rule a reader is hunting with is rare by construction.
    absent = ["timeout", "deadlock", "OutOfMemory", "refused", "retrying"]

    def alternation(words, flags=_re.IGNORECASE):
        body = b"|".join(b"(?P<g%d>%s)" % (i, w.encode())
                         for i, w in enumerate(words))
        return _re.compile(body, flags)

    def scan_with(pattern):
        return lambda: sum(1 for _ in pattern.finditer(chunk))

    b.throughput("mark_scan_literal_cs",
                 scan_with(_re.compile(absent[0].encode())), len(chunk),
                 note="one case-sensitive literal: `re` takes a fast "
                      "substring path and nothing else here comes close")
    b.throughput("mark_scan_literal_ci",
                 scan_with(_re.compile(absent[0].encode(), _re.IGNORECASE)),
                 len(chunk),
                 note="the same literal, case-insensitively -- the realistic "
                      "shape of a user rule, and 20x worse because the fast "
                      "substring path is gone")
    b.throughput("mark_scan_3_rules_one_pass",
                 scan_with(alternation(absent[:3])), len(chunk),
                 note="three rules as ONE alternation, the way the paint path "
                      "compiles them")
    b.throughput("mark_scan_5_rules_one_pass",
                 scan_with(alternation(absent[:5])), len(chunk),
                 note="five the same way; the fall from three is the branch "
                      "count, not the flags")

    def separate():
        for word in absent[:5]:
            pattern = _re.compile(word.encode(), _re.IGNORECASE)
            for _ in pattern.finditer(chunk):
                pass

    # Over `len(chunk)`, not `len(chunk) * 5`: the job is "scan this subject
    # for these five rules", so the only comparable denominator is the subject.
    # Charging it five times would make the slower arrangement look faster.
    b.throughput("mark_scan_5_rules_separately", separate, len(chunk),
                 note="the same five as five passes, which is what "
                      "`session.marks` does -- 2.3x better than one "
                      "alternation, and the reason it scans per rule")

    rules = [r for r in default_ruleset().rules if r.enabled]
    whole = alternation([r.pattern for r in rules[:30]])
    b.throughput("mark_scan_whole_default_ruleset",
                 scan_with(whole), len(chunk),
                 note=f"{min(30, len(rules))} branches -- what marking the "
                      f"shipped ruleset would cost. This row is why marking is "
                      f"opt-in per rule (FR-31a) rather than a global switch")


def run_scan_benches(b: Bench, chunk: bytes) -> None:
    """
    The three find/filter kernels -- SPEC 11.1, FR-44, FR-45, NFR-10.

    NFR-10 is "a literal search across a 10 GB merged set in under five
    seconds", and these rows are what says whether that holds: at 64 MB a
    subject, 10 GB is 160 chunks, so a row's MB/s divides straight into a
    projected whole-set time.

    Every row searches for a needle that is **not there**, which is the shape
    of a search someone is actually hunting with -- a term they expect to be
    rare. A needle that matched everywhere would measure match bookkeeping
    instead of scanning.
    """
    import mmap
    import re as _re

    from logweave.session.scan import fold_ascii

    nbytes = len(chunk)
    needle = b"NoSuchTokenHere"

    # In place, out of a real mapping: this is `LogSource.find`, which is the
    # path NFR-10 depends on. Nothing is copied, which is the whole point --
    # the chunked row below pays a memcpy per chunk and that is the 1.6x.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "subject.log"
        path.write_bytes(chunk)
        with path.open("rb") as handle:
            mapped = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                b.throughput("find_literal_in_place",
                             lambda: mapped.find(needle, 0, nbytes), nbytes,
                             note="`mmap.find` over the mapping -- "
                                  "`LogSource.find`, and what NFR-10 rests on")
            finally:
                mapped.close()

    step = 4 * 1024 * 1024

    def chunked():
        for at in range(0, nbytes, step):
            bytes(chunk[at:at + step]).find(needle)

    b.throughput("find_literal_chunked", chunked, nbytes,
                 note="the same literal with the bytes copied out 4 MB at a "
                      "time: what a gzipped or non-mapped source has to do")

    folded_needle = fold_ascii(needle)

    def folded():
        for at in range(0, nbytes, step):
            fold_ascii(chunk[at:at + step]).find(folded_needle)

    b.throughput("find_literal_folded_ci", folded, nbytes,
                 note="case-insensitive the way `session.scan` does it: fold "
                      "the chunk, search for a pre-folded needle")

    ci = _re.compile(_re.escape(needle), _re.IGNORECASE)
    b.throughput("find_literal_regex_ci",
                 lambda: sum(1 for _ in ci.finditer(chunk)), nbytes,
                 note="the same question via `re.IGNORECASE`, which is why it "
                      "is not used: the fast substring path is gone")

    pattern = _re.compile(rb"NoSuch[A-Z][a-z]+Here\d{3}")
    b.throughput("find_regex",
                 lambda: sum(1 for _ in pattern.finditer(chunk)), nbytes,
                 note="a real regex (FR-44's regex mode), unchunked")


def run_filter_benches(b: Bench, rows: int, k: int, seed: int = 11) -> None:
    """
    What applying a filter costs -- FR-45, NFR-9, SPEC 11.2.

    NFR-9 is "toggle a filter on a 100M-row merged set in under 500 ms". The
    masks were never the problem; **the filtered merge's checkpoints were**, and
    SPEC 11.2 did not account for them at all. Two ways to get them are
    measured against the same masks:

    * `filter_derive_*` derives the table from the parent's checkpoint times
      (`MergeIndex.derive_checkpoints`), which is a few passes over the keep
      masks and is therefore **independent of how much the filter keeps**;
    * `filter_build_*` merges the kept rows from nothing, which is linear in
      them.

    Both selectivities are measured because that is where the two diverge. A
    filter that keeps a tenth is the one people picture; the common one in
    practice -- "hide DEBUG" -- keeps nearly everything, and that is exactly
    where a rebuild is worst.

    Every rate is over the **parent's** row count, not the kept count: the job
    is "apply this filter to this merged set", and charging the rebuild only
    for the rows it happened to keep would make the slower arrangement look
    faster.
    """
    rng = np.random.default_rng(seed)
    per = max(2, rows // k)
    arrays = []
    for _ in range(k):
        steps = rng.integers(1, 200_000, size=per, dtype=np.int64)
        arrays.append(np.cumsum(steps) + 1_791_500_000_000_000)
    total = sum(a.size for a in arrays)

    indexes = [fake_index(a) for a in arrays]
    parent = merge_of(indexes)
    assert parent.total == total      # forces the checkpoints to be built

    severity = [np.asarray(ix.severity) for ix in indexes]
    wanted = np.array([3], dtype=np.uint8)

    def masks():
        return [np.isin(sev, wanted) for sev in severity]

    b.rowrate("filter_tier1_masks", masks, total,
              note="FR-45's metadata predicate: one vectorised test per "
                   "source, nothing read from disk. NFR-9's cheap half")

    for frac in (0.1, 0.9):
        keeps = [rng.random(a.size) < frac for a in arrays]
        kept = sum(int(m.sum()) for m in keeps)
        tag = f"keep{int(frac * 100)}"

        b.rowrate(f"filter_derive_checkpoints_{tag}",
                  lambda keeps=keeps: parent.filtered(
                      [m.copy() for m in keeps]).total,
                  total, reps=1,
                  note=f"derived from the parent's checkpoints "
                       f"({kept / total:.0%} kept). This is the row NFR-9 "
                       f"rests on, and it does not move with selectivity")

        def build(keeps=keeps):
            reduced = [fake_index(np.ascontiguousarray(a[m]))
                       for a, m in zip(arrays, keeps, strict=True)]
            return merge_of(reduced).total

        b.rowrate(f"filter_build_checkpoints_{tag}", build, total, reps=1,
                  note=f"the same filtered view merged from nothing, which is "
                       f"what SPEC 11.2 implied ({kept / total:.0%} kept)")


def run_follow_benches(b: Bench, rows: int, sources: int) -> None:
    """
    What a follow tick costs -- SPEC 7, NFR-8, M6.

    NFR-8 gives 200ms from a line being written to it being on screen, of which
    the 150ms poll interval spends most. What is measured here is the other
    half, and each row is written against the full rebuild it replaces, because
    the only interesting question about an incremental update is how much it
    saves over not being incremental.
    """
    from logweave.index.fileindex import FileIndex
    from logweave.index.histogram import Histogram
    from logweave.merge import MergeIndex, MergeSource
    from logweave.source.poller import probe_path

    rng = np.random.default_rng(11)
    per = max(1, rows // sources)
    span = 24 * 3600 * 1_000_000          # a day, in us

    def index_of(n: int, seed_ts=None) -> FileIndex:
        ts = (np.sort(rng.integers(0, span, n)).astype(np.int64)
              if seed_ts is None else seed_ts)
        return FileIndex(
            source_id="bench", ts=ts,
            off=np.arange(ts.size + 1, dtype=np.uint64) * 100,
            flags=rng.integers(0, 8, ts.size).astype(np.uint8),
            line_no=(np.arange(ts.size, dtype=np.uint32) + 1),
        )

    # ---- the histogram (SPEC 8.1): extend against rebuild
    hist_ts = np.sort(rng.integers(0, span, rows)).astype(np.int64)
    hist_sev = rng.integers(0, 8, rows).astype(np.uint8)
    b.rowrate("follow_histogram_rebuild",
              lambda: Histogram.build(hist_ts, hist_sev), rows,
              note="what a tick would cost without `extend`: O(entries)")

    hist = Histogram.build(hist_ts, hist_sev)
    tail_ts = hist_ts[-1] + np.arange(1, 501, dtype=np.int64) * 1000
    tail_sev = rng.integers(0, 8, 500).astype(np.uint8)
    hist.extend(tail_ts[:1], tail_sev[:1])          # warm
    b.latency("follow_histogram_extend",
              lambda: hist.extend(tail_ts, tail_sev), 1,
              note=f"500 entries appended to a {hist.nbuckets:,}-bucket grid; "
                   f"counts only the buckets touched")

    # ---- the checkpoints (SPEC 6.4): extend against rebuild
    indexes = [index_of(per) for _ in range(sources)]
    merge = MergeIndex([MergeSource(index=ix, name=f"s{i}")
                        for i, ix in enumerate(indexes)])
    b.rowrate("follow_merge_rebuild", merge.build_checkpoints, merge.total,
              note="what a tick would cost without `extend_checkpoints`")

    def append_tail(n: int = 125) -> None:
        for ix in indexes:
            more = int(ix.ts[-1]) + np.arange(1, n + 1, dtype=np.int64) * 1000
            ix.ts = np.concatenate([ix.ts, more])
            ix.off = np.arange(ix.ts.size + 1, dtype=np.uint64) * 100
            ix.flags = np.zeros(ix.ts.size, dtype=np.uint8)
            ix.line_no = np.arange(ix.ts.size, dtype=np.uint32) + 1

    def timed_extend(prepare) -> float:
        """
        Best of `b.reps`, timing `extend_checkpoints` **alone**.

        The harness's `latency` would have to time the preparation too, and
        growing eight 400 k-element arrays costs more than the thing being
        measured -- the benchmark would then be reporting `np.concatenate`
        under a name that claims to be the merge.
        """
        best = float("inf")
        for _ in range(max(2, b.reps)):
            prepare()
            t0 = time.perf_counter()
            merge.extend_checkpoints()
            best = min(best, time.perf_counter() - t0)
        return best

    seconds = timed_extend(append_tail)
    b.results.append(Result(
        "follow_merge_extend", "us/call", seconds * 1e6, seconds, False,
        note=f"{sources} sources x 125 appended rows onto {merge.total:,}; "
             f"resumes from the last checkpoint below the earliest new entry"))

    # ---- a writer whose clock is behind: how far back the resume has to go
    def backdate() -> None:
        ix = indexes[0]
        late = int(ix.ts[-1]) - 30_000_000           # 30 s in the past
        ix.ts = np.concatenate([ix.ts, np.array([late], dtype=np.int64)])
        ix.off = np.arange(ix.ts.size + 1, dtype=np.uint64) * 100
        ix.flags = np.zeros(ix.ts.size, dtype=np.uint8)
        ix.line_no = np.arange(ix.ts.size, dtype=np.uint32) + 1
        ix.order = np.argsort(ix.ts, kind="stable").astype(np.uint64)

    seconds = timed_extend(backdate)
    b.results.append(Result(
        "follow_merge_extend_backdated", "us/call", seconds * 1e6, seconds, False,
        note="one entry timestamped 30s ago; an out-of-order writer costs in "
             "proportion to how far out of order it is"))

    # ---- the watcher itself
    with tempfile.TemporaryDirectory(prefix="logweave-follow-") as tmp:
        paths = []
        for i in range(sources):
            p = Path(tmp) / f"s{i}.log"
            p.write_bytes(b"x" * 4096)
            paths.append(p)

        def one_pass() -> None:
            for p in paths:
                probe_path(p)

        b.latency("follow_poll_pass", one_pass, 1,
                  note=f"one stat per source, {sources} sources; the whole cost "
                       f"of watching, every 150ms, on its own thread")


def run_time_benches(b: Bench, rows: int = 60) -> None:
    """
    The timestamp column, per painted frame -- FR-35, SPEC 9.6, 14.1h.

    A frame's worth of calls rather than one, because that is the quantity with
    a budget: NFR-5 allows 16 ms for everything a scroll step does, and this
    column is rendered once per visible row per frame. The fixed M3 formatter is
    the row to beat -- the question M8 had to answer is what a *configurable*
    format costs over the one it replaces.

    The timestamps are one second apart from a fixed instant, so every row is
    on the same day. That is the common case and it is also the one the per-day
    template cache exists for; the uncached row below is the same work with the
    cache defeated, which is what makes the cache's value visible instead of
    assumed.
    """
    base = 1_793_124_128_113_456
    stamps = [base + i * 1_000_000 for i in range(rows)]

    fixed = TimeFormatter(TimeDisplay(mode=TimeMode.ABSOLUTE))
    time_only = TimeFormatter(TimeDisplay(mode=TimeMode.ABSOLUTE,
                                          pattern="%H:%M:%S.%f"))
    delta = TimeFormatter(TimeDisplay(mode=TimeMode.DELTA))
    elapsed = TimeFormatter(TimeDisplay(mode=TimeMode.ELAPSED,
                                        zero_us=base))

    def frame(formatter, relative: bool = False):
        def run():
            previous = None
            for wall in stamps:
                formatter.render(wall, previous)
                if relative:
                    previous = wall
        return run

    # One row per day, so the pre-rendered date template misses on every row.
    # The formatter is the same one: what is defeated is the cache, not the
    # pattern compile, which no frame ever pays for.
    #
    # This row measures the same as the cached one, and that is the finding --
    # see SPEC 14.1i. The template cache earns its keep against the *original*
    # per-row calendar implementation, which is gone; rebuilding a template is
    # itself cheap, so the miss path costs nothing worth having a cache for.
    # Kept as a row because the day boundary is the one input that changes
    # which path runs, and a regression there should be visible.
    daily = [base + i * 86_400_000_000 for i in range(rows)]

    def uncached():
        for wall in daily:
            fixed.render(wall, None)

    def strftimed():
        for wall in stamps:
            wall_us_to_datetime(wall).strftime("%Y-%m-%d %H:%M:%S.%f")

    b.latency("timestamp column, fixed (M3)",
              lambda: [format_wall_us(x) for x in stamps], rows)
    b.latency("timestamp column, absolute", frame(fixed), rows)
    b.latency("timestamp column, time only", frame(time_only), rows)
    b.latency("timestamp column, delta", frame(delta, relative=True), rows)
    b.latency("timestamp column, elapsed", frame(elapsed), rows)
    b.latency("timestamp column, a new day every row", uncached, rows,
              note="the per-day template cache missing on every row")


def run_profile_benches(b: Bench, files: int = 2000) -> None:
    """
    Opening and saving a profile -- FR-49 to FR-52, SPEC 12.

    Not in the frame budget: this runs once, on a menu command, and the open it
    starts is dominated by indexing. It is measured because the two parts that
    could surprise someone are both proportional to something a *user* controls
    and not to the log -- a glob over a log directory that nobody prunes, and a
    profile carrying a bookmark per incident for a year.

    The directory is written once and resolved repeatedly, so what is measured
    is the resolve and not the writes.
    """
    profile = Profile(
        name="bench",
        sources=[SourceSpec(path=f"C:/logs/service-{i}.log", alias=f"s{i}")
                 for i in range(12)],
        bookmarks=[Bookmark(source="s0", wall_us=1_793_124_128_113_456 + i,
                            line_no=i + 1, note="looked at this one")
                   for i in range(100)],
    )
    text = dump_profile(profile)
    b.latency("profile dump (12 sources, 100 bookmarks)",
              lambda: dump_profile(profile), 1)
    b.latency("profile load (12 sources, 100 bookmarks)",
              lambda: load_profile(text), 1)

    with tempfile.TemporaryDirectory(prefix="logweave-profile-bench-") as tmp:
        folder = Path(tmp)
        for i in range(files):
            (folder / f"gateway-{i:05d}.log").write_bytes(b"x")
        one = Profile(sources=[SourceSpec(glob=f"{folder.as_posix()}/gateway-*.log")])
        newest = Profile(sources=[SourceSpec(glob=f"{folder.as_posix()}/gateway-*.log",
                                             select="newest", count=3)])
        b.latency(f"profile resolve, glob over {files} files",
                  lambda: resolve_profile(one), 1)
        b.latency(f"profile resolve, newest 3 of {files}",
                  lambda: resolve_profile(newest), 1)

def report(results: list[Result], baseline: dict | None, tolerance: float) -> list[str]:
    name_w = max(len(r.name) for r in results) + 1
    print(f"\n{'benchmark':<{name_w}} {'value':>12} {'unit':<9} {'time':>9}  "
          f"{'vs base':>9}  note")
    print("-" * (name_w + 56))
    failures = []
    for r in results:
        base = (baseline or {}).get(r.name, {}).get("value")
        if base:
            ratio = r.value / base if r.higher_is_better else base / r.value
            delta = f"{(ratio - 1) * 100:+7.1f}%"
            if ratio < 1 - tolerance:
                delta += " !"
                failures.append(f"{r.name}: {r.value:.3g} vs baseline {base:.3g} {r.unit}")
        else:
            delta = "       --"
        print(f"{r.name:<{name_w}} {r.value:>12.4g} {r.unit:<9} {r.seconds:>8.3f}s  "
              f"{delta:>9}  {r.note}")
    return failures


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="LogWeave benchmark harness")
    ap.add_argument("--file", type=Path, default=None, help="read the chunk from a real log")
    ap.add_argument("--chunk-mb", type=int, default=64)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--merge-rows", type=int, default=2_000_000)
    ap.add_argument("--merge-sources", type=int, default=8)
    ap.add_argument("--skip-merge", action="store_true")
    ap.add_argument("--skip-cache", action="store_true",
                    help="skip the sidecar cache benches, which write to a "
                         "temporary directory")
    ap.add_argument("--json", type=Path, default=None)
    ap.add_argument("--baseline", type=Path,
                    default=Path(__file__).resolve().parent / "bench_baseline.json")
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--skip-follow", action="store_true",
                    help="skip the follow-tick benchmarks (SPEC 7, NFR-8)")
    ap.add_argument("--skip-scan", action="store_true",
                    help="skip the find/filter scan benchmarks (SPEC 11, "
                         "FR-44, FR-45); the in-place row writes the subject "
                         "to a temporary file")
    ap.add_argument("--skip-profile", action="store_true",
                    help="skip the profile benchmarks (SPEC 12, FR-49 to "
                         "FR-52); the glob resolve writes a directory of "
                         "empty files to a temporary directory")
    ap.add_argument("--profile-files", type=int, default=2000,
                    help="how many files the resolved glob matches")
    ap.add_argument("--gate", action="store_true", help="exit non-zero on regression")
    ap.add_argument("--tolerance", type=float, default=0.25)
    ap.add_argument("--cores", type=int, default=0,
                    help="cores to project the aggregate over (default: detected)")
    args = ap.parse_args(argv)

    chunk, source = load_chunk(args.file, args.chunk_mb)
    print(f"LogWeave bench  --  {source}")
    print(f"python {platform.python_version()}  numpy {np.__version__}  "
          f"{platform.system()} {platform.machine()}  {os.cpu_count()} cores")
    print(f"{platform.processor() or 'unknown cpu'}")
    print("note: run-to-run variation of 15-20% is normal on a laptop under "
          "thermal load;\n      compare components within one run, not across runs.")

    b = Bench(reps=args.reps)
    info = run_index_benches(b, chunk)
    print(f"\n{info['lines']} lines, {info['entries']} entries in "
          f"{len(chunk) / (1 << 20):.1f}MB "
          f"({len(chunk) / max(1, info['lines']):.0f} bytes/line)")
    if not args.skip_merge:
        run_merge_benches(b, args.merge_rows, args.merge_sources)
    if not args.skip_cache:
        run_cache_benches(b, chunk)
    if not args.skip_follow:
        run_follow_benches(b, args.merge_rows, args.merge_sources)
    if not args.skip_follow:
        run_mark_benches(b, chunk)
    if not args.skip_scan:
        run_scan_benches(b, chunk)
        if not args.skip_merge:
            run_filter_benches(b, args.merge_rows, args.merge_sources)
    run_time_benches(b)
    if not args.skip_profile:
        run_profile_benches(b, args.profile_files)

    # A baseline is only comparable to a run of the same shape. Several
    # benchmarks (histogram, build_cumulative) scale with bucket count rather
    # than bytes, so comparing a 1MB run against a 64MB baseline reports
    # regressions that are not regressions.
    baseline = None
    if args.baseline.exists() and not args.update_baseline:
        doc = json.loads(args.baseline.read_text(encoding="utf-8"))
        same_workload = (
            doc.get("chunk_bytes") == len(chunk)
            and doc.get("merge_rows") == args.merge_rows
            and doc.get("merge_sources") == args.merge_sources
        )
        if same_workload:
            baseline = doc.get("results")
        else:
            print(f"\nbaseline NOT compared: recorded for a different workload "
                  f"({doc.get('chunk_bytes', 0) / (1 << 20):.0f}MB chunk, "
                  f"{doc.get('merge_rows')} merge rows, "
                  f"{doc.get('merge_sources')} sources).\n"
                  f"  to compare, rerun with --chunk-mb "
                  f"{doc.get('chunk_bytes', 0) >> 20} --merge-rows "
                  f"{doc.get('merge_rows')} --merge-sources "
                  f"{doc.get('merge_sources')}")

    failures = report(b.results, baseline, args.tolerance)

    payload = {
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source": source,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "platform": f"{platform.system()} {platform.machine()}",
        "cores": os.cpu_count(),
        "chunk_bytes": len(chunk),
        "merge_rows": args.merge_rows,
        "merge_sources": args.merge_sources,
        "lines": info["lines"],
        "entries": info["entries"],
        "severity_offset": info["severity_offset"],
        "results": {r.name: {"value": r.value, "unit": r.unit,
                             "higher_is_better": r.higher_is_better}
                    for r in b.results},
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        print(f"\nwrote {args.json}")
    if args.update_baseline:
        args.baseline.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        print(f"\nbaseline updated -> {args.baseline}")

    total = next((r for r in b.results if r.name == "INDEX_TOTAL"), None)
    if total:
        # NFR-3 is an AGGREGATE figure: ">=100 MB/s aggregate, parallel across
        # files". These kernels are single-threaded, and SPEC 5.3 indexes chunks
        # and files concurrently in a process pool, so the single-core number is
        # projected across cores at a deliberately pessimistic efficiency.
        cores = args.cores or (os.cpu_count() or 1)
        projected = total.value * cores * PARALLEL_EFFICIENCY
        verdict = "PASS" if projected >= 100 else "FAIL"
        print(f"\nsingle-core index throughput : {total.value:.1f} MB/s")
        print(f"projected aggregate          : {projected:.0f} MB/s "
              f"({cores} cores x {PARALLEL_EFFICIENCY:.0%} efficiency)")
        print(f"NFR-3 (>=100 MB/s aggregate) : [{verdict}]")
        print(f"1GB single-core              : {1024 / total.value:.1f}s")
        fallback = next((r for r in b.results
                         if r.name == "INDEX_TOTAL_regex_fallback"), None)
        if fallback:
            fb = fallback.value * cores * PARALLEL_EFFICIENCY
            print(f"worst case (regex severity)  : {fallback.value:.1f} MB/s single-core, "
                  f"{fb:.0f} MB/s aggregate  "
                  f"[{'PASS' if fb >= 100 else 'FAIL'}]")
        if args.gate and projected < 100:
            return 1

    if failures:
        print(f"\n{len(failures)} regression(s) beyond {args.tolerance:.0%}:")
        for f in failures:
            print(f"  - {f}")
        if args.gate:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

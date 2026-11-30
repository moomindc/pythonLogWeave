"""
Warming the index cache before a session opens -- SPEC 5.3, NFR-3, NFR-5.

A first index runs at tens of MB per second, so a multi-gigabyte set takes
minutes. Done on the UI thread that is a frozen window; done on a background
thread in the same process the GIL makes it slower than doing nothing else.
Both are solved by the same observation: once a sidecar exists, opening a file
costs a memory map and nothing else (SPEC 5.4).

So this module does not open anything. Its one job is to **make sure a sidecar
exists** for each path, in worker processes, and then get out of the way. The
session that follows opens the same files on the calling thread and gets a
cache hit for every one -- about 7 ms a file regardless of size.

That split is what keeps the session single-threaded. A background thread
mutating the live `Session` while the view paints from it is a data race on
every array; here no object is shared with anyone. The workers touch the
filesystem and the cache directory, return a few hundred bytes of summary, and
exit. SPEC 5.3's rule holds literally: bulk data never crosses a process
boundary.

What this is not: within-file parallelism. A chunk cannot be indexed without
the carry state from the chunk before it -- the open multi-line entry, the
inferred year, the rollover count -- so splitting one file means either
speculating about the carry or stitching it afterwards. That is SPEC 5.3's
second phase, and it is not needed to stop the window freezing.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

PARALLEL_THRESHOLD = 32 * 1024 * 1024
"""
Total unindexed bytes below which the pool is not worth starting.

A spawned interpreter has to import numpy before it can do anything, which on
Windows is a few hundred milliseconds. Below this much work the pool loses to
indexing in-process, and a dropped handful of small files is the common case.
"""

MAX_WORKERS = 8
"""
More workers than this stops helping: indexing is memory-bandwidth-bound once
a few cores are reading, and each worker holds a chunk buffer.
"""


@dataclass
class Prepared:
    """What warming did to one file."""

    path: str
    status: str = "skipped"
    """`hit`, `append`, `miss`, `disabled`, `skipped` or `failed`."""
    reason: str = ""
    indexed_bytes: int = 0
    entries: int = 0


@dataclass
class PrepareResult:
    files: list[Prepared] = field(default_factory=list)
    parallel: bool = False
    workers: int = 0
    cancelled: bool = False
    swept_bytes: int = 0
    """
    Bytes the LRU housekeeping freed after this warm (backlog item 13a).

    Reported rather than silent so the status line can mention it: a reader
    whose cache has just been trimmed should be able to find that out, and the
    alternative is a cache that shrinks for reasons nobody can see.
    """

    @property
    def indexed_bytes(self) -> int:
        return sum(f.indexed_bytes for f in self.files)

    def summary(self) -> str:
        if not self.files:
            return "nothing to index"
        fresh = [f for f in self.files if f.status in ("miss", "append")]
        how = f"{self.workers} workers" if self.parallel else "in process"
        if not fresh:
            return f"{len(self.files)} files already indexed"
        return (f"indexed {self.indexed_bytes / 1e6:.1f} MB "
                f"across {len(fresh)} files, {how}")


Progress = Callable[[int, int, Prepared], None]
"""Called after each file with (done, total, result). Must be cheap."""

Tick = Callable[[str, int], bool]
"""
Called during one locator with (path, records so far). False cancels it.

Progress *within* a file, which the per-file `Progress` cannot express. It
exists because an Event Log render is 250-300 us an event (SPEC 18.5): a
channel can take a minute, and one file reported as `0 / 1` for that long is
indistinguishable from a hang. Text files do not need it -- they index at tens
of MB a second -- so only a rendering source calls it.
"""


def pending_bytes(paths: Iterable[Path]) -> int:
    """
    Roughly how much there is to index. Used only to decide about the pool.

    A file with an exact sidecar still counts here. Checking properly would
    mean a lookup per file, which is most of the cost of just opening it, and
    being wrong only means starting a pool that finishes immediately.
    """
    total = 0
    for p in paths:
        try:
            total += p.stat().st_size
        except OSError:
            continue
    return total


def worker_count(paths: list[Path], workers: int | None = None) -> int:
    if workers is not None:
        return max(1, workers)
    cpus = os.cpu_count() or 1
    return max(1, min(MAX_WORKERS, cpus - 1, len(paths)))


def warm_one(path: str, mtime_wall_us: int, root: str | None,
             force_format: str = "",
             tick: Callable[[str, int], bool] | None = None,
             spill_root: str | None = None) -> Prepared:
    """
    Make sure a sidecar exists for one file. Runs in a worker process.

    Module-level and taking only primitives, because Windows spawns rather
    than forks: everything an argument touches has to pickle, and a `LogSource`
    holds a file handle.

    **The source comes from the factory, not from `FileSource`.** This was the
    second place that built one by hand, and it was wrong in the same two ways
    `Session.add_files` was: a `.gz` warmed as text built a sidecar describing
    DEFLATE bytes, and an Event Log could not be warmed at all. Warming is
    also the only place an Event Log render belongs -- at 250-300 us an event
    (SPEC 18.5) it is a frozen window on the GUI thread and a progress bar
    here.

    `tick(path, count)` reports progress *within* one locator and returns
    False to cancel. Only the inline path wires it, because that runs in the
    caller's worker thread where a callback is just a call; across a process
    boundary it would need a queue, and the pool exists for batches where
    per-file granularity is already enough.

    The index built here is deliberately thrown away. It lives in the wrong
    process, and the parent can map the sidecar for almost nothing.

    `force_format` is carried through because a sidecar is only reusable by a
    reader asking for the same format (FR-13, SPEC 5.4). Warming without it
    would build an index of the detected reading, which the session then
    refuses and rebuilds -- the file indexed twice, and the slower time is the
    one the reader waits for.
    """
    from ..index.cached import open_index
    from ..index.civil import epoch_us_to_wall_us
    from ..source.factory import make_source

    p = Path(path)
    try:
        extra = {"cache_directory": spill_root} if spill_root else {}
        src = make_source(path, progress=(
            (lambda n: tick(path, n)) if tick is not None else None), **extra)
        src.open()
        try:
            # After `open`: a source that renders its own text indexes the
            # spill, not the locator -- and a channel locator has no mtime to
            # take, because it is a name (SPEC 18.10 item b).
            ipath = src.index_path() or p
            if mtime_wall_us == 0:
                mtime_wall_us = epoch_us_to_wall_us(
                    int(ipath.stat().st_mtime * 1_000_000))
            out = open_index(src, mtime_wall_us=mtime_wall_us, path=ipath,
                             root=Path(root) if root else None,
                             force_format=force_format or src.declared_format)
            got = Prepared(path=path, status=out.status, reason=out.reason,
                           indexed_bytes=out.indexed_bytes, entries=out.index.n)
            # Drop the mappings before the process exits: on Windows an open
            # mapping is what stops a superseded sidecar being pruned, and the
            # parent is about to map the same file.
            out.index.release()
            return got
        finally:
            src.close()
    except Exception as exc:                        # noqa: BLE001 - see below
        # Any failure here is a lost speedup, never a lost file: the session
        # opens the same path afterwards and will report a real error then,
        # with the context to say what the user should do about it. Letting an
        # exception out of a worker would instead take down the whole batch.
        return Prepared(path=path, status="failed", reason=str(exc))


def prepare(
    paths: Iterable[Path | str],
    *,
    root: Path | None = None,
    use_cache: bool = True,
    workers: int | None = None,
    progress: Progress | None = None,
    cancelled: Callable[[], bool] | None = None,
    formats: dict[str, str] | None = None,
    tick: Tick | None = None,
    spill_root: Path | None = None,
) -> PrepareResult:
    """
    Ensure every path has a sidecar, in parallel where that pays.

    `cancelled` is consulted between files. Stopping mid-file would mean
    abandoning a partial index, and a file indexes in seconds even when the set
    takes minutes, so the granularity is honest rather than ideal.

    `formats` maps a path to a forced timestamp format (FR-13), for the files
    a profile has an opinion about. Keyed by the string of the path because it
    crosses a process boundary.

    With the cache off there is nothing to warm and this returns immediately --
    the session will index on the calling thread, which is the documented cost
    of running without a cache.
    """
    todo = [Path(p) for p in paths]
    result = PrepareResult()
    if not todo or not use_cache:
        result.files = [Prepared(path=str(p), status="disabled") for p in todo]
        return result

    n = worker_count(todo, workers)
    result.parallel = n > 1 and pending_bytes(todo) >= PARALLEL_THRESHOLD
    result.workers = n if result.parallel else 1

    spill = str(spill_root) if spill_root else None
    if result.parallel:
        _run_pooled(todo, result, root=root, progress=progress,
                    cancelled=cancelled, formats=formats or {}, spill=spill)
    else:
        _run_inline(todo, result, root=root, progress=progress,
                    cancelled=cancelled, formats=formats or {}, tick=tick,
                    spill=spill)

    if not result.cancelled:
        result.swept_bytes = _housekeep(root, spill_root)
    return result


def _housekeep(root: Path | None, spill_root: Path | None = None) -> int:
    """
    Enforce the two cache caps -- **backlog item 13(a)**, and M10c's
    prerequisite.

    `sidecar.sweep()` was built with four tests and called by nothing but
    those tests, while PRD Q8 and SPEC 5.4 both stated the cap as fact. This
    is where it becomes true, and here rather than in the window because the
    cache has just grown and this code is already off the GUI thread (5.3).

    Two sweeps, not one. The spill cache is a different directory with a
    different cap and a tiered policy, because evicting a **channel** spill
    destroys records the channel itself no longer has -- see
    `source/spillcache.py`. Item 13's measurement was of sidecars and did not
    cover that directory at all; M10c's durable spill is what makes it
    urgent.

    Failure is swallowed deliberately. Housekeeping runs *after* the work it
    tidies up behind, so a sweep that cannot read the cache directory must
    not turn a successful warm into a failed one.
    """
    from ..index import sidecar
    from ..source import spillcache

    freed = 0
    try:
        freed += sidecar.sweep(root=root)
    except OSError:
        pass
    try:
        freed += spillcache.sweep(root=spill_root)
    except OSError:
        pass
    return freed


def _run_inline(todo: list[Path], result: PrepareResult, *, root: Path | None,
                progress: Progress | None,
                cancelled: Callable[[], bool] | None,
                formats: dict[str, str], tick: Tick | None = None,
                spill: str | None = None) -> None:
    stopped = False
    """
    Set when a render was stopped from inside, rather than between files.

    `tick` returning False *is* a cancellation, and the result has to say so:
    the caller decides from `PrepareResult.cancelled` whether to go on and
    open these locators, and a render it does not know was cancelled would be
    repeated on the GUI thread -- the precise outcome the cancel existed to
    avoid. Tracked here rather than inferred from `status == "failed"`,
    because a genuinely broken channel reports that too.
    """

    def _tick(path: str, n: int) -> bool:
        """
        Cancellation reaches *inside* a locator here, unlike between files.

        That is not a refinement of the same thing: abandoning a half-built
        sidecar is the corruption the atomic rename prevents, but abandoning a
        half-written **spill** is safe, because the `.part` rename means an
        incomplete render simply never becomes a spill. So a render is the one
        thing here that genuinely can be stopped partway.
        """
        nonlocal stopped
        if cancelled is not None and cancelled():
            stopped = True
            return False
        if tick is not None and not tick(path, n):
            stopped = True
            return False
        return True

    for done, path in enumerate(todo, 1):
        if cancelled is not None and cancelled():
            result.cancelled = True
            return
        got = warm_one(str(path), 0, str(root) if root else None,
                       formats.get(str(path), ""), tick=_tick,
                       spill_root=spill)
        result.files.append(got)
        if progress is not None:
            progress(done, len(todo), got)
        if stopped or (cancelled is not None and cancelled()):
            # A render cancelled mid-locator reports `failed`, which is true
            # of the warm but must not read as a broken file: the batch stops
            # here and the window says it was cancelled.
            result.cancelled = True
            return


def _run_pooled(todo: list[Path], result: PrepareResult, *, root: Path | None,
                progress: Progress | None,
                cancelled: Callable[[], bool] | None,
                formats: dict[str, str], spill: str | None = None) -> None:
    """
    One file per worker, reported as each finishes.

    Submitted in descending size order so the longest job starts first: with a
    10 GB file beside a dozen small ones, any other order leaves one worker
    still running long after the rest are idle.
    """
    ordered = sorted(todo, key=lambda p: -_size(p))
    root_s = str(root) if root else None
    try:
        with ProcessPoolExecutor(max_workers=result.workers) as pool:
            futures = {pool.submit(warm_one, str(p), 0, root_s,
                                   formats.get(str(p), ""), None, spill): p
                       for p in ordered}
            done = 0
            for future in as_completed(futures):
                if cancelled is not None and cancelled():
                    result.cancelled = True
                    for f in futures:
                        f.cancel()
                    break
                done += 1
                got = future.result()
                result.files.append(got)
                if progress is not None:
                    progress(done, len(ordered), got)
    except (OSError, RuntimeError) as exc:
        # No usable pool. `RuntimeError` covers both a worker dying mid-flight
        # (`BrokenProcessPool`) and a caller whose entry point lacks the
        # `if __name__ == "__main__"` guard that spawning requires; `OSError`
        # covers a sandbox, an exhausted handle table, or a frozen build
        # without multiprocessing. Indexing in process is slower, not broken,
        # and anything already warmed is now a cache hit.
        result.parallel = False
        result.workers = 1
        result.files.clear()
        _run_inline(todo, result, root=root, progress=progress,
                    cancelled=cancelled, formats=formats, spill=spill)
        result.files.append(Prepared(path="", status="skipped",
                                     reason=f"no worker pool: {exc}"))


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0

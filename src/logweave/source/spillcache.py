"""
Bounding the spill cache -- SPEC 5.4, 18.3; backlog item 13; M10c.

`%LOCALAPPDATA%\\LogWeave\\cache` holds every byte a source had to *materialise*
before it could be indexed: a decompressed gzip (D12) and a rendered Event Log
(§18.2). **Nothing has ever deleted from it.** `index/sidecar.py` has the LRU
sweep that two documents promise, and it globs `*.lwi` in the *other* directory
-- so backlog item 13's measurement, and its fix, were about sidecars and left
this untouched. Measured on the development machine before this module existed:
29 files, 21.2 MB, every one of them permanent, including two 10 MB renders of
the same `.evtx`.

That was a leak while a spill was a convenience. M10c makes a channel spill
**durable** (§18.3), which turns it into a file that grows for as long as the
reader follows the channel, and then it is a problem.

## Why this is not just `sidecar.sweep` with a different glob

**Evicting a channel spill destroys log history that cannot be recovered.**
That is the property §18.3 is built on: an Event Log channel is a circular
buffer, so a spill followed for a week holds records Windows overwrote days ago.
A sidecar is an index and rebuilds from the log; a decompressed gzip rebuilds
from the archive; a channel spill rebuilds from **nothing**, because the source
it came from has thrown the records away.

§18.3 said a 10 GiB LRU cap is what bounds the durable spill, and treated that as
settled. It is not quite: LRU alone would evict the irreplaceable file and the
rebuildable one on the same rule, by the same clock. So eviction is **tiered**,
cheapest loss first:

1. **`.part` files past `ABANDONED_PART_S`** -- a cancelled or crashed
   render. Nothing refers to it and nothing ever will.
2. **Decompressed archives and saved-`.evtx` renders** -- rebuildable from a
   file that still exists. Costs time, loses nothing.
3. **Channel spills**, LRU among themselves -- the last resort, and the only
   tier where an eviction is a loss.

Within a tier it is least-recently-*accessed* first, for `sidecar.sweep`'s
reason: what someone returns to predicts what they open next far better than
what they opened first.

## The bookmark travels with its spill

A channel spill carries its resume point in a neighbouring `.bookmark` file
(§18.6). Evicting the spill and leaving the bookmark would be the worst
available outcome: the next open would resume from the bookmark, append only
what has happened since, and present a file that looks continuous while a week
of history is missing from the middle. They are deleted as one unit, so a spill
that goes is a channel that re-renders honestly from its prefilter.

No Qt (SPEC 1).
"""

from __future__ import annotations

import time
from pathlib import Path

from .gzipped import cache_dir

DEFAULT_CAP_BYTES = 8 * 1024 * 1024 * 1024
"""
8 GiB, beside the sidecar cache's 10 GiB rather than inside it.

Two directories with two caps rather than one shared budget, because the
failure they protect against is different: a sidecar cache full of indexes
costs a re-index, and a spill cache full of rendered channels costs history.
Sharing a budget would let a day of benchmarking text logs evict a week of
Security-channel records, which is the one eviction this module exists to make
unlikely.
"""

ABANDONED_PART_S = 6 * 3600
"""
How old a `.part` file must be before it is assumed dead.

Long enough that it cannot be a render in progress: at 250-300 us an event
(SPEC 18.5) even a million-event channel is minutes, and six hours is two
orders of magnitude of headroom. Short enough that a crash mid-render does not
leave a half-channel on disk until the cap is reached.
"""

CHANNEL_PREFIX = "evt-"
"""
What marks the irreplaceable tier.

`evt-` is a live channel, `evtx-` is a saved file, and a bare hash is a
decompressed archive -- so the prefix is enough and no file has to be opened to
classify it. `startswith("evt-")` does **not** match `evtx-`, which is the one
thing about this that is worth a test rather than a glance.
"""

BOOKMARK_SUFFIX = ".bookmark"


def spill_root(root: Path | None = None) -> Path:
    return Path(root) if root is not None else cache_dir()


def is_channel_spill(path: Path) -> bool:
    """Whether this spill holds records their channel may no longer have."""
    return path.name.startswith(CHANNEL_PREFIX)


def usage(root: Path | None = None) -> tuple[int, int]:
    """
    `(files, bytes)` in the spill cache, bookmarks and part files included.

    Reported as one number because that is what the reader is charged for,
    even though eviction treats the tiers differently.
    """
    base = spill_root(root)
    files = 0
    total = 0
    for p in base.glob("*"):
        try:
            if not p.is_file():
                continue
            total += p.stat().st_size
        except OSError:
            continue
        files += 1
    return files, total


def _tier(path: Path, now: float) -> int | None:
    """
    Which eviction tier `path` is in, or None if it is not evictable.

    A bookmark is never a tier of its own: it goes when its spill goes, and
    stays otherwise.
    """
    name = path.name
    if name.endswith(BOOKMARK_SUFFIX):
        return None
    if name.endswith(".part"):
        try:
            age = now - path.stat().st_mtime
        except OSError:
            return None
        return 1 if age >= ABANDONED_PART_S else None
    if not name.endswith(".log"):
        return None
    return 3 if is_channel_spill(path) else 2


def sweep(cap_bytes: int = DEFAULT_CAP_BYTES, root: Path | None = None,
          now: float | None = None) -> int:
    """
    Evict until the spill cache fits under `cap_bytes`. Returns bytes freed.

    Tiered, as the module docstring explains: abandoned renders, then anything
    rebuildable, then channel history. Within a tier, least recently accessed.

    **An eviction that fails is skipped, not retried.** On Windows a file that
    is mapped cannot be unlinked, which is exactly what protects a spill the
    session has open right now -- the open source keeps its own bytes, and the
    sweep moves on to the next candidate. That is the same mechanism
    `sidecar.py` relies on for a mapped sidecar, and it is load-bearing here
    rather than incidental: this runs on a worker thread after a warm, with no
    knowledge of what the session is holding.
    """
    base = spill_root(root)
    if not base.exists():
        return 0
    now = time.time() if now is None else now

    entries: list[tuple[int, float, int, Path]] = []
    total = 0
    for p in base.glob("*"):
        try:
            if not p.is_file():
                continue
            st = p.stat()
        except OSError:
            continue
        total += st.st_size
        tier = _tier(p, now)
        if tier is not None:
            entries.append((tier, st.st_atime, st.st_size, p))

    freed = 0
    for _tier_no, _atime, size, path in sorted(entries, key=lambda e: (e[0], e[1])):
        if total <= cap_bytes:
            break
        companion = path.with_name(path.name + BOOKMARK_SUFFIX)
        try:
            path.unlink()
        except OSError:
            # Mapped, or gone already. Either way not ours to free.
            continue
        total -= size
        freed += size
        # Only after the spill is actually gone: a bookmark without its spill
        # would make the next open resume mid-history and look continuous.
        try:
            carried = companion.stat().st_size
            companion.unlink()
        except OSError:
            continue
        freed += carried
        total -= carried
    return freed


def clear(root: Path | None = None) -> int:
    """
    Delete every spill. Returns bytes freed -- the UI's button (NFR-22).

    Unlike `sweep` this is not tiered, because the reader asked. What it does
    mean is that a followed channel's history goes with it, so the caller is
    the one that has to say so first.
    """
    base = spill_root(root)
    if not base.exists():
        return 0
    freed = 0
    for p in base.glob("*"):
        try:
            if not p.is_file():
                continue
            size = p.stat().st_size
            p.unlink()
        except OSError:
            continue
        freed += size
    return freed

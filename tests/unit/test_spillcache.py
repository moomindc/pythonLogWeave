"""
Bounding the spill cache -- SPEC 5.4, 18.3; backlog item 13; M10c.

The policy under test is the **tiering**, not the LRU: `sidecar.sweep` already
proves least-recently-accessed eviction works, and copying those assertions here
would say nothing new. What is new, and what these pin, is that eviction order
follows how much is lost -- because a channel spill holds records the channel
itself has overwritten, and deleting one is the only eviction in LogWeave that
destroys log history rather than a rebuildable derivative.

Every test sets `now` and the files' mtimes explicitly. A sweep whose behaviour
depends on how long the suite took to reach it is not a test.
"""

from __future__ import annotations

import os

from logweave.source import spillcache

NOW = 1_800_000_000.0


def make(d, name, size=100, *, age_s=0.0, atime_s=None):
    """A cache file of `size` bytes, aged `age_s` and accessed `atime_s` ago."""
    p = d / name
    p.write_bytes(b"x" * size)
    at = NOW - (age_s if atime_s is None else atime_s)
    os.utime(p, (at, NOW - age_s))
    return p


# ---------------------------------------------------------------------------
# classification
# ---------------------------------------------------------------------------

def test_a_channel_spill_is_distinguished_from_a_saved_file_render(tmp_path):
    """
    `evt-` is a live channel and `evtx-` a saved `.evtx`, and the prefix is the
    whole of the test because `startswith("evt-")` does **not** match `evtx-`.
    Getting that wrong would put the irreplaceable tier and the rebuildable one
    on the same footing, silently and in the direction that loses data.
    """
    assert spillcache.is_channel_spill(tmp_path / "evt-abc-v1-ff.log")
    assert not spillcache.is_channel_spill(tmp_path / "evtx-abc-1-2-v1-ff.log")
    assert not spillcache.is_channel_spill(tmp_path / "abc-1-2.log")


def test_usage_counts_everything_the_reader_is_charged_for(tmp_path):
    make(tmp_path, "evt-a-v1-ff.log", 400)
    make(tmp_path, "evt-a-v1-ff.log.bookmark", 60)
    make(tmp_path, "b-1-2.log", 200)
    files, total = spillcache.usage(tmp_path)
    assert (files, total) == (3, 660)


def test_usage_of_a_directory_that_does_not_exist_is_zero(tmp_path):
    assert spillcache.usage(tmp_path / "absent") == (0, 0)


# ---------------------------------------------------------------------------
# the tiering
# ---------------------------------------------------------------------------

def test_an_abandoned_part_file_goes_before_anything_real(tmp_path):
    """
    A render that was cancelled or crashed. Nothing refers to it and nothing
    ever will, so it is the one eviction that costs literally nothing.
    """
    make(tmp_path, "evt-a-v1-ff.log", 400)
    part = make(tmp_path, "evt-b-v1-ff.log.part", 400,
                age_s=spillcache.ABANDONED_PART_S + 60)
    freed = spillcache.sweep(cap_bytes=500, root=tmp_path, now=NOW)
    assert freed == 400
    assert not part.exists()
    assert (tmp_path / "evt-a-v1-ff.log").exists()


def test_a_part_file_that_could_still_be_a_render_in_progress_is_left(tmp_path):
    """
    At 250-300 us an event (SPEC 18.5) even a million-event channel is minutes,
    so six hours is two orders of magnitude of headroom -- but a `.part` written
    a minute ago may well be a drain that is still going, and deleting it would
    make a long render fail for no reason.
    """
    fresh = make(tmp_path, "evt-b-v1-ff.log.part", 900, age_s=60)
    spillcache.sweep(cap_bytes=1, root=tmp_path, now=NOW)
    assert fresh.exists()


def test_rebuildable_spills_go_before_channel_history(tmp_path):
    """
    **The point of the module.** A decompressed archive and a saved-`.evtx`
    render rebuild from a file that still exists; a channel spill rebuilds from
    nothing, because the channel has thrown the records away. LRU alone would
    evict them on the same rule by the same clock.

    The channel spill here is the *least* recently used, so a plain LRU would
    take it first.
    """
    chan = make(tmp_path, "evt-a-v1-ff.log", 400, atime_s=9999)
    evtx = make(tmp_path, "evtx-b-1-2-v1-ff.log", 400, atime_s=10)
    gz = make(tmp_path, "c-1-2.log", 400, atime_s=5)

    spillcache.sweep(cap_bytes=450, root=tmp_path, now=NOW)
    assert chan.exists(), "channel history must outlive rebuildable copies"
    assert not evtx.exists()
    assert not gz.exists()


def test_within_a_tier_it_is_least_recently_accessed_first(tmp_path):
    old = make(tmp_path, "a-1-2.log", 400, atime_s=9999)
    new = make(tmp_path, "b-1-2.log", 400, atime_s=5)
    spillcache.sweep(cap_bytes=500, root=tmp_path, now=NOW)
    assert not old.exists()
    assert new.exists()


def test_channel_spills_are_evicted_only_as_a_last_resort(tmp_path):
    older = make(tmp_path, "evt-a-v1-ff.log", 400, atime_s=9999)
    newer = make(tmp_path, "evt-b-v1-ff.log", 400, atime_s=10)
    freed = spillcache.sweep(cap_bytes=450, root=tmp_path, now=NOW)
    assert freed >= 400
    assert not older.exists(), "LRU still decides among equals"
    assert newer.exists()


def test_a_bookmark_is_deleted_with_its_spill_and_never_alone(tmp_path):
    """
    **The worst available outcome is an orphaned bookmark.** The next open would
    resume from it, append only what has happened since, and present a file that
    looks continuous while a week of history is missing from the middle.
    """
    spill = make(tmp_path, "evt-a-v1-ff.log", 900, atime_s=9999)
    mark = make(tmp_path, "evt-a-v1-ff.log.bookmark", 60, atime_s=9999)
    keep = make(tmp_path, "evt-b-v1-ff.log", 100, atime_s=1)
    keep_mark = make(tmp_path, "evt-b-v1-ff.log.bookmark", 60, atime_s=1)

    spillcache.sweep(cap_bytes=300, root=tmp_path, now=NOW)
    assert not spill.exists()
    assert not mark.exists(), "a bookmark without its spill stitches over a hole"
    assert keep.exists() and keep_mark.exists()


def test_a_bookmark_is_never_evicted_to_make_room(tmp_path):
    """
    It is 200-odd bytes and it is the only thing that makes a spill resumable,
    so freeing it would trade nothing for a full re-render.
    """
    mark = make(tmp_path, "evt-a-v1-ff.log.bookmark", 60)
    make(tmp_path, "evt-a-v1-ff.log", 100, atime_s=1)
    spillcache.sweep(cap_bytes=0, root=tmp_path, now=NOW)
    assert mark.exists() or not (tmp_path / "evt-a-v1-ff.log").exists()


def test_nothing_is_evicted_while_the_cache_is_under_the_cap(tmp_path):
    files = [make(tmp_path, f"{c}-1-2.log", 100) for c in "abc"]
    assert spillcache.sweep(cap_bytes=10_000, root=tmp_path, now=NOW) == 0
    assert all(p.exists() for p in files)


def test_sweeping_an_absent_directory_is_not_an_error(tmp_path):
    assert spillcache.sweep(root=tmp_path / "absent", now=NOW) == 0


def test_a_file_that_cannot_be_unlinked_is_skipped_not_retried(tmp_path, monkeypatch):
    """
    On Windows a mapped file cannot be unlinked, and that is exactly what
    protects a spill the session has open right now -- the sweep runs on a
    worker thread with no knowledge of what the session is holding. Load-bearing
    rather than incidental, so it is asserted rather than assumed.
    """
    locked = make(tmp_path, "a-1-2.log", 400, atime_s=9999)
    other = make(tmp_path, "b-1-2.log", 400, atime_s=5000)
    real = type(locked).unlink

    def refuse(self, *args, **kwargs):
        if self.name == "a-1-2.log":
            raise PermissionError("mapped")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(type(locked), "unlink", refuse)
    spillcache.sweep(cap_bytes=450, root=tmp_path, now=NOW)
    assert locked.exists()
    assert not other.exists(), "it must move on to the next candidate"


def test_clear_takes_everything_because_the_reader_asked(tmp_path):
    make(tmp_path, "evt-a-v1-ff.log", 400)
    make(tmp_path, "evt-a-v1-ff.log.bookmark", 60)
    freed = spillcache.clear(tmp_path)
    assert freed == 460
    assert spillcache.usage(tmp_path) == (0, 0)


# ---------------------------------------------------------------------------
# backlog item 13(a): something actually calls it
# ---------------------------------------------------------------------------

def write_log(path, lines=60):
    path.write_text(
        "".join(f"2026-11-29T10:00:{i % 60:02d}.000000Z INFO line {i}\n"
                for i in range(lines)), encoding="utf-8")


def test_a_successful_warm_sweeps_both_caches(tmp_path, monkeypatch):
    """
    **Backlog item 13(a), and the whole of the defect.** `sidecar.sweep` was
    built with four tests and called by nothing but those tests, while PRD Q8
    and SPEC 5.4 both stated the 10 GiB cap as fact. What was missing was never
    the algorithm; it was a caller.

    Both caches, because they are different directories with different caps --
    `sidecar.sweep` globs `*.lwi` under the index root and had never seen the
    spill directory at all.
    """
    from logweave.index import sidecar
    from logweave.session import prepare as prep

    called = []
    monkeypatch.setattr(sidecar, "sweep",
                        lambda **kw: called.append(("sidecar", kw)) or 11)
    monkeypatch.setattr(spillcache, "sweep",
                        lambda **kw: called.append(("spill", kw)) or 22)

    log = tmp_path / "a.log"
    write_log(log)
    result = prep.prepare([log], root=tmp_path / "idx",
                          spill_root=tmp_path / "spill")

    assert [name for name, _ in called] == ["sidecar", "spill"]
    assert result.swept_bytes == 33, "reported, so the status line can say so"


def test_a_cancelled_warm_does_not_sweep(tmp_path, monkeypatch):
    """
    Housekeeping runs after the work it tidies up behind. A cancelled batch has
    not finished growing the cache, and sweeping mid-way would evict against a
    total that is about to change.
    """
    from logweave.index import sidecar
    from logweave.session import prepare as prep

    called = []
    monkeypatch.setattr(sidecar, "sweep", lambda **kw: called.append("x") or 0)
    monkeypatch.setattr(spillcache, "sweep", lambda **kw: called.append("y") or 0)

    log = tmp_path / "a.log"
    write_log(log)
    result = prep.prepare([log], root=tmp_path / "idx", cancelled=lambda: True)

    assert result.cancelled
    assert called == []


def test_a_sweep_that_fails_does_not_fail_the_warm(tmp_path, monkeypatch):
    """
    The warm is the valuable half and has already succeeded. A cache directory
    that cannot be read is a lost optimisation, not a lost index.
    """
    from logweave.index import sidecar
    from logweave.session import prepare as prep

    def boom(**kw):
        raise OSError("the cache directory is gone")

    monkeypatch.setattr(sidecar, "sweep", boom)
    monkeypatch.setattr(spillcache, "sweep", boom)

    log = tmp_path / "a.log"
    write_log(log)
    result = prep.prepare([log], root=tmp_path / "idx")

    assert result.files[0].status in ("miss", "hit", "append")
    assert result.swept_bytes == 0


def test_a_session_keeps_its_spills_under_its_own_cache_root(tmp_path):
    """
    A spill is durable and shared between sessions by design (SPEC 18.3), so
    this is not a session-scoped cache -- it is about honouring `cache_root`.
    Before M10c an Event Log wrote into the user's real `%LOCALAPPDATA%`
    whatever the session was told, so a test that redirected the cache root was
    still polluting it, and so would any embedding application.
    """
    from logweave.session.session import Session

    assert Session(cache_root=tmp_path).spill_root == tmp_path / "spill"
    assert Session().spill_root is None, "the default stays the shared cache"


def test_the_spill_root_is_not_the_sidecar_root(tmp_path):
    """
    They sweep their own directories wholesale, so sharing one would have each
    counting the other's bytes against its cap.
    """
    from logweave.session.session import Session

    session = Session(cache_root=tmp_path)
    assert session.spill_root != session.cache_root

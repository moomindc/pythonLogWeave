"""Ad-hoc probe: the whole index pipeline against the corpus's ground truth.

Run from the repo root: python tools/_lwpipe.py tests/corpus
"""

import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))
from logweave.index.civil import epoch_us_to_wall_us
from logweave.index.indexer import build_index
from logweave.source.base import LogSource, OpenReport, SourceId, SourceIdentity, SourceMeta


class BytesSource(LogSource):
    """Minimal in-memory LogSource, so the index layer is testable before the
    source layer lands."""
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self._data = self.path.read_bytes()
        self.id = SourceId(self.path.name)
        self.meta = SourceMeta(display_name=self.path.name, encoding="utf-8")
    def open(self): return OpenReport()
    def size(self): return len(self._data)
    def read_range(self, a, b): return self._data[max(0,a):max(0,b)]
    def identity(self): return SourceIdentity(size=len(self._data))
    @property
    def mtime_wall_us(self):
        return epoch_us_to_wall_us(int(self.path.stat().st_mtime * 1_000_000))

root = pathlib.Path(sys.argv[1])
scen = sys.argv[2]
man = json.loads((root / scen / "manifest.json").read_text())
truth = {f["name"]: f for f in man["files"]}

print(f"{'file':24} {'format':20} {'entries':>8} {'B/e':>5} {'mono':>5}  verdict")
print("-" * 104)
allok = True
for name in sorted(truth):
    src = BytesSource(root / scen / name)
    idx = build_index(src, mtime_wall_us=src.mtime_wall_us)
    want = truth[name]["entries"]

    probs = []
    if idx.n != len(want):
        probs.append(f"entry count {idx.n} != {len(want)}")
    else:
        got_ts = idx.ts
        got_ln = idx.line_no
        got_off = idx.off[:idx.n]
        for field, got, key in (("wall_us", got_ts, "wall_us"),
                                ("line_no", got_ln, "line_no"),
                                ("byte_off", got_off, "byte_off")):
            exp = np.array([e[key] for e in want], dtype=np.int64)
            if not np.array_equal(got.astype(np.int64), exp):
                bad = int((got.astype(np.int64) != exp).sum())
                i = int(np.flatnonzero(got.astype(np.int64) != exp)[0])
                probs.append(f"{field}: {bad} wrong (first idx {i}: {got[i]} != {exp[i]})")
    verdict = "OK" if not probs else "FAIL " + "; ".join(probs)
    if probs:
        allok = False
    print(f"{name:24} {idx.format_name:20} {idx.n:8} {idx.bytes_per_entry():5.1f} "
          f"{str(idx.stats.monotonic):>5}  {verdict[:60]}")
print()
print("ALL MATCH GROUND TRUTH" if allok else "FAILURES PRESENT")

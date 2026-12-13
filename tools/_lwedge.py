"""Ad-hoc probe: detection and severity offsets on the corpus's edge/ cases.

Run from the repo root: python tools/_lwedge.py tests/corpus
"""

import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))
from logweave.index import detect as D
from logweave.index.lines import split_lines

root = pathlib.Path(sys.argv[1]) / "edge"
print(f"{'file':24} {'detected':22} {'rate':>5} {'conf':>5} {'path':7} {'sev':>5}  note")
print("-" * 118)
for p in sorted(root.glob("*")):
    if p.name == "manifest.json":
        continue
    chunk = p.read_bytes()
    buf = np.frombuffer(chunk, dtype=np.uint8)
    starts, lens = split_lines(buf)
    det = D.detect(chunk, buf, starts, lens)
    path = "fast" if det.layout else ("scalar" if det.ok else "-")
    sev = det.severity_offset
    note = det.notes[-1] if det.notes else ""
    if det.ok and len(det.notes) >= 2:
        note = det.notes[0] if "scalar path" in det.notes[0] else det.notes[1]
    print(f"{p.name:24} {(det.fmt.name if det.ok else '-'):22} {det.match_rate:4.0%} "
          f"{det.confidence:4.0%} {path:7} {str(sev):>5}  {note[:52]}")

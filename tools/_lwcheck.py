"""Ad-hoc probe: format detection against the corpus's formats/ ground truth.

Run from the repo root: python tools/_lwcheck.py tests/corpus
"""

import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))
from logweave.index import detect as D
from logweave.index.lines import split_lines

root = pathlib.Path(sys.argv[1]) / "formats"
man = json.loads((root / "manifest.json").read_text())
truth = {f["name"]: f for f in man["files"]}

print(f"{'file':24} {'detected':26} {'rate':>6} {'conf':>6}  path     ts-match")
print("-" * 92)
fails = []
for name in sorted(truth):
    p = root / name
    chunk = p.read_bytes()
    buf = np.frombuffer(chunk, dtype=np.uint8)
    starts, lens = split_lines(buf)
    det = D.detect(chunk, buf, starts, lens)

    # Compare every entry's wall_us against ground truth.
    want = {e["line_no"]: e["wall_us"] for e in truth[name]["entries"]}
    verdict = "n/a"
    if det.ok:
        from logweave.index import extract as ex
        res = (ex.extract(buf, starts, lens, det.layout) if det.layout
               else ex.extract_scalar(chunk, starts, lens, det.fmt, det.pattern))
        if det.layout is not None and (det.layout.infer_year or det.layout.infer_date):
            verdict = "deferred"
        else:
            sel = np.flatnonzero(res.valid)
            got = {int(i) + 1: int(res.ts[i]) for i in sel}
            bad = [(ln, got[ln], want[ln]) for ln in sorted(got)
                   if ln in want and got[ln] != want[ln]]
            missing = [ln for ln in want if ln not in got]
            if bad or missing:
                verdict = f"FAIL {len(bad)}bad {len(missing)}miss"
                fails.append((name, bad[:2], missing[:3]))
            else:
                verdict = f"OK {len(got)}"
    else:
        fails.append((name, "not detected", det.notes))
    path = "fast" if det.layout else ("scalar" if det.ok else "-")
    print(f"{name:24} {(det.fmt.name if det.ok else '-'):26} "
          f"{det.match_rate:5.0%} {det.confidence:5.0%}  {path:8} {verdict}")

print()
for f in fails:
    print("FAIL", f[0])
    print("   ", f[1])
    print("   ", f[2])

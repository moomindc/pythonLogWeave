#!/usr/bin/env python3
"""
Windows Event Log spill scaffold  --  SPEC 18.2, phase 2 stage A (M10a).

Writes a Windows Event Log channel out as a text file in **exactly** the spill
line shape SPEC 18.2 specifies, so that the format can be opened in the GUI and
tested against the real indexer **before any of SPEC 18.4 exists**.

Why this is a committed harness and not a throwaway
---------------------------------------------------
Two reasons, and the second is the one that matters.

1. `docs/BACKLOG.md`'s harness-debt section records what a throwaway costs: the
   the gigabyte figures came from a script nobody could re-run, and that
   was the one measurement in the project which could not be reproduced -- and
   the one that had hidden the worst defect in it.

2. **Half of this file survives into production.** `format_entry` and
   `SEVERITY_WORD` *are* the spill writer: M10b lifts them unchanged into
   `logweave/source/eventlog.py`. Only `fetch` is scaffolding, and it is
   replaced by `EvtQuery`/`EvtNext`/`EvtRender` (SPEC 18.4) behind the same
   signature. So the format is settled here, against the real indexer, while
   the expensive and unmeasured part of phase 2 has not been started.

What it deliberately does NOT do
--------------------------------
It does not solve SPEC 18.5. `Get-WinEvent` renders event descriptions
internally -- it pays the `EvtFormatMessage` cost that SPEC 18.5 says nobody has
yet measured -- so this script gets realistic text **for free** and tells you
nothing about what that text costs to produce. M10a's measurement is a separate
exercise; see SPEC 18.5. What this script *does* report is the **rate at which
descriptions are missing entirely**, which is a real input to that design
(SPEC 18.5's degradation path) and is free to collect here.

It is also not fast, and is not meant to be: one PowerShell process per channel.

Usage
-----
    python tools/evt_spill.py --out D:/evt
    python tools/evt_spill.py --out D:/evt --channel System --channel Application
    python tools/evt_spill.py --out D:/evt --channel Security --max 20000
    python tools/evt_spill.py --out D:/evt --since-hours 24 --min-level warning
    python tools/evt_spill.py --out D:/evt --channel Application --check

Then drag the resulting `.log` files into LogWeave. They open through the
ordinary `FileSource` path with **no application change at all**, which is the
whole point of stage A: SPEC 18.2's claim that layers 2-4 need no change is
testable the moment the bytes are in the right shape.

What stage A found, which is why this file earned its keep
---------------------------------------------------------
Running it corrected two of SPEC 18.2's five rules and uncovered a **shipped
v1.0 defect** with nothing to do with Event Log (backlog item 16, now fixed):
detection scored formats over *physical* lines against a 25% floor, so any log
averaging five or more lines an entry detected nothing and indexed to zero
entries -- a Java stack trace, a Python traceback, an MSI log. A real
Application channel, 400 events over 6908 lines, came out **empty**.

It also showed that this file's format must be **declared, not detected**
(SPEC 18.2 rule 5): on a System channel the dateless, unanchored `strace_hms`
beat `iso_t_dot_z` by 0.3% of lines, which would have stamped a channel
spanning months with one day's date.

Both are fixed in `index.detect`, so a channel now detects correctly on its
own. `--check` proves it rather than asserting it.
Run with `--check` to index the output through the engine and have it tell you
which of these you are looking at, rather than guessing from an empty window.

What to look at once they are open
----------------------------------
* The timestamp column, which should mean detection landed on `iso_t_dot_f_z`
  and therefore on SPEC 4.4's fixed-position vectorised path.
* Severity colour on a **healthy** channel. System is almost all INFO, which is
  the exact corpus that found M7's over-colouring correction (SPEC 10.1).
* A multi-line event -- a service crash or an MSI install. Its continuation
  lines must be part of one entry, not entries of their own (SPEC 18.2, rule 2).
* Two channels merged, and then a channel merged with an application's own text
  log. That last one is the product thesis and nothing else tests it.

Windows only. Stdlib only, except `--check`, which imports the engine.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from logweave.source.eventlog import (  # noqa: E402
    SEVERITY_WORD,
    format_entry,
)

#: `--min-level` in the levels it admits. Windows level numbers *descend* in
#: severity, so "warning and above" is {0,1,2,3} and not a `>=` on the number.
#: Getting this backwards yields a filter that silently keeps the wrong half,
#: which is why it is a table rather than a comparison.
LEVEL_SETS = {
    "critical": [0, 1],
    "error": [0, 1, 2],
    "warning": [0, 1, 2, 3],
    "info": [0, 1, 2, 3, 4],
    "verbose": [0, 1, 2, 3, 4, 5],
}

DEFAULT_CHANNELS = ("System", "Application")

def ps_literal(s: str) -> str:
    """A PowerShell single-quoted literal. Doubling is the only escape it needs."""
    return "'" + str(s).replace("'", "''") + "'"


def build_ps(channel: str, max_events: int, since_hours: float,
             levels: list[int] | None, out_json: Path) -> str:
    """
    The acquisition script. **This is the half that gets thrown away** (SPEC 18.4).

    Three things in here are not incidental:

    * `ToUniversalTime()` plus a literal `Z`. SPEC 18.2 writes UTC, and the
      engine converts it to wall time in `index.extract` (the `layout.tz` branch
      subtracts the offset and calls `utc_to_local_wall_us`). Writing *local*
      time instead would also index -- and would be **wrong across a DST
      fall-back**, where an hour of local timestamps is ambiguous and the
      ordering inside it cannot be recovered. Event Log stores UTC natively, so
      `Z` is both the faithful and the safe choice.
    * `InvariantCulture`. Without it the date separators follow the operator's
      locale, so this script would emit a format the catalogue does not hold on
      exactly the machines hardest to debug on.
    * `UTF8Encoding $false` writing to a file, rather than JSON on stdout.
      Windows PowerShell 5.1's console encoding is not reliably UTF-8 and its
      `Out-File -Encoding utf8` emits a BOM; going via a file with an explicit
      .NET encoder sidesteps both.
    """
    filt = [f"LogName={ps_literal(channel)}"]
    if since_hours > 0:
        filt.append(f"StartTime=(Get-Date).AddHours(-{since_hours})")
    if levels is not None:
        filt.append("Level=@(" + ",".join(str(n) for n in levels) + ")")
    table = "@{" + "; ".join(filt) + "}"

    return f"""
$ErrorActionPreference = 'Stop'
$inv = [System.Globalization.CultureInfo]::InvariantCulture
$fmt = 'yyyy-MM-ddTHH:mm:ss.ffffff'
$rows = Get-WinEvent -FilterHashtable {table} -MaxEvents {int(max_events)} |
  Select-Object `
    @{{N='t';   E={{ $_.TimeCreated.ToUniversalTime().ToString($fmt, $inv) }}}}, `
    @{{N='lvl'; E={{ [int]$_.Level }}}}, `
    @{{N='prov';E={{ [string]$_.ProviderName }}}}, `
    @{{N='id';  E={{ [int]$_.Id }}}}, `
    @{{N='msg'; E={{ [string]$_.Message }}}}
$json = $rows | ConvertTo-Json -Depth 2 -Compress
if ($null -eq $json) {{ $json = '[]' }}
[System.IO.File]::WriteAllText({ps_literal(str(out_json))}, $json,
                               (New-Object System.Text.UTF8Encoding $false))
"""


def fetch(channel: str, max_events: int, since_hours: float,
          levels: list[int] | None) -> list[dict]:
    """
    Pull events as dicts. **Replaced wholesale at M10b**, same signature.

    `.ffffff` truncates .NET's 100-nanosecond ticks to microseconds, which is
    the same truncation SPEC 2.2 applies to every other source -- so the
    scaffold is lossy in exactly the way production will be, and not in some
    other way that would make the comparison worthless.
    """
    fd, tmp = tempfile.mkstemp(suffix=".json", prefix="evt_spill_")
    os.close(fd)
    fd, tmp_ps = tempfile.mkstemp(suffix=".ps1", prefix="evt_spill_")
    os.close(fd)
    tmp_path, ps_path = Path(tmp), Path(tmp_ps)
    try:
        ps_path.write_text(
            build_ps(channel, max_events, since_hours, levels, tmp_path),
            encoding="utf-8")
        # `-File`, not `-Command -`. Piping the script to `-Command -` on stdin
        # *appears* to work -- exit code 0, empty stderr -- and silently produces
        # **nothing**, because that mode consumes stdin a line at a time and so
        # tears apart the multi-line pipeline below. A zero exit with no output
        # read as "this channel has no events", which is the most expensive kind
        # of wrong answer: plausible, quiet, and attributable to the data.
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-File", str(ps_path)],
            capture_output=True, text=True, timeout=600,
        )
        if proc.returncode != 0:
            err = (proc.stderr or "").strip().splitlines()
            detail = err[0] if err else f"exit {proc.returncode}"
            # Access denied on Security is the single commonest failure here and
            # is SPEC 18.8's first row, so it is named rather than left as a
            # PowerShell traceback the reader has to interpret.
            if "No events were found" in (proc.stderr or ""):
                return []
            raise RuntimeError(
                f"{channel}: {detail}"
                + ("\n  (the Security channel needs an elevated prompt;"
                   " others need membership of Event Log Readers -- SPEC 18.8)"
                   if "Access is denied" in (proc.stderr or "")
                   or channel.lower() == "security" else "")
            )
        text = tmp_path.read_text(encoding="utf-8").lstrip("\ufeff").strip()
        if not text:
            return []
        rows = json.loads(text)
        # ConvertTo-Json emits a bare object, not a one-element array, for a
        # single result -- a classic source of "works on a busy channel, breaks
        # on a quiet one".
        return rows if isinstance(rows, list) else [rows]
    finally:
        tmp_path.unlink(missing_ok=True)
        ps_path.unlink(missing_ok=True)


def safe_name(channel: str) -> str:
    """A channel path is not a filename: `Microsoft-Windows-Kernel-General/Operational`."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", channel).strip("_") or "channel"


def write_channel(channel: str, out_dir: Path, args) -> tuple[Path, int, Counter, int] | None:
    levels = LEVEL_SETS[args.min_level] if args.min_level else None
    rows = fetch(channel, args.max, args.since_hours, levels)
    if not rows:
        print(f"  {channel}: no events matched", file=sys.stderr)
        return None

    # Newest-first from Get-WinEvent; a log file reads oldest-first. The
    # timestamps are fixed-width UTC, so a lexical sort is a chronological one.
    rows.sort(key=lambda r: r.get("t") or "")

    sev: Counter = Counter()
    missing = 0
    out = out_dir / f"{safe_name(channel)}.log"
    # LF and UTF-8 with no BOM, per SPEC 18.2 rule 4: we own this file, so the
    # encoding is declared rather than detected and `data_start()` is 0.
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            ts = r.get("t")
            if not ts:
                continue
            lvl = int(r.get("lvl") or 4)
            msg = r.get("msg")
            if not (msg or "").strip():
                missing += 1
            sev[SEVERITY_WORD.get(lvl, "INFO")] += 1
            # `+ "Z"`: PowerShell renders UTC without a designator, and
            # `format_entry` takes the COMPLETE timestamp (SPEC 18.2 rule 1).
            fh.write(format_entry(ts + "Z", lvl, str(r.get("prov") or "?"),
                                  int(r.get("id") or 0), msg))
            fh.write("\n")
    return out, len(rows), sev, missing


def check(path: Path) -> list[str]:
    """
    Index the file through the real engine and say what came back.

    The point is to make backlog item 16 **legible**. An empty merged view is
    indistinguishable from a channel that genuinely had nothing in it, so a
    reader with no reason to suspect the detector will believe the window.

    Declaring the format is SPEC 18.2 rule 5: the real writer does the same
    thing for the same reason, and `force_format` is how FR-13 expresses it.
    Both readings are reported because the *difference* between them is the
    finding -- and item 16 is the case where even the declared one returns zero.
    """
    # Same as tools/bench.py: a checkout being edited is not pip-installed, and
    # sys.path[0] is this directory rather than the package root.
    root = str(Path(__file__).resolve().parent.parent / "src")
    if root not in sys.path:
        sys.path.insert(0, root)
    try:
        import numpy as np

        from logweave.index.cached import open_index
        from logweave.source.file import FileSource
    except ImportError as exc:
        return [f"  (--check needs the engine importable: {exc})"]

    src = FileSource(path)
    src.open()
    try:
        out = []
        for forced in ("", "iso_t_dot_z"):
            ix = open_index(src, mtime_wall_us=0, path=path, use_cache=False,
                            force_format=forced).index
            how = "declared" if forced else "detected"
            if ix.n == 0:
                out.append(f"  {how:<9} -> 0 entries  <-- BACKLOG ITEM 16"
                           f"  (format={ix.format_name or None!r})")
                continue
            asc = bool(np.all(np.diff(np.asarray(ix.ts)) >= 0))
            out.append(f"  {how:<9} -> {ix.n} entries, format={ix.format_name!r}, "
                       f"fast_path={ix.fast_path}, ascending={asc}")
        return out
    finally:
        src.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Write Windows Event Log channels as SPEC 18.2 spill files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Then drag the .log files into LogWeave -- no application change needed.",
    )
    ap.add_argument("--out", required=True, type=Path,
                    help="directory to write <channel>.log into")
    ap.add_argument("--channel", action="append", default=[], metavar="NAME",
                    help=f"repeatable; default {' and '.join(DEFAULT_CHANNELS)}")
    ap.add_argument("--max", type=int, default=5000,
                    help="most recent N events per channel (default 5000)")
    ap.add_argument("--since-hours", type=float, default=0,
                    help="only events newer than this many hours (default: no limit)")
    ap.add_argument("--min-level", choices=sorted(LEVEL_SETS), default=None,
                    help="keep this level and above (see SPEC 18.7's prefilter)")
    ap.add_argument("--check", action="store_true",
                    help="index each file through the engine and report what it saw")
    args = ap.parse_args(argv)

    if sys.platform != "win32":
        print("evt_spill: Windows only -- the records come from Get-WinEvent.",
              file=sys.stderr)
        return 2

    channels = args.channel or list(DEFAULT_CHANNELS)
    out_dir: Path = args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    written, failed = [], []
    for ch in channels:
        print(f"reading {ch} ...", file=sys.stderr)
        try:
            got = write_channel(ch, out_dir, args)
        except RuntimeError as exc:
            print(f"  failed: {exc}", file=sys.stderr)
            failed.append(ch)
            continue
        if got:
            written.append(got)

    if not written:
        print("\nnothing written.", file=sys.stderr)
        return 1

    print(f"\n{'file':<34} {'events':>8} {'bytes':>11}  severities")
    total_missing = total_events = 0
    for path, n, sev, missing in written:
        mix = " ".join(f"{w}={c}" for w, c in sev.most_common())
        print(f"{path.name:<34} {n:>8} {path.stat().st_size:>11}  {mix}")
        total_missing += missing
        total_events += n

    # SPEC 18.5's degradation rate, which is free to collect here and is a real
    # input to the decision this scaffold is otherwise silent about.
    if total_events:
        pct = 100.0 * total_missing / total_events
        print(f"\nmissing descriptions: {total_missing} of {total_events} "
              f"({pct:.1f}%) -- SPEC 18.5's degradation path")
    if args.check:
        print()
        for path, *_ in written:
            print(f"{path.name}:")
            for line in check(path):
                print(line)

    if failed:
        print(f"unreadable channels: {', '.join(failed)}", file=sys.stderr)
    print(f"\nwritten to {out_dir}. Drag them into LogWeave.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

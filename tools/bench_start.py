"""
NFR-12: how long from launching LogWeave to a window you can use.

    python tools/bench_start.py dist/LogWeave/LogWeave.exe
    python tools/bench_start.py --reps 7 dist/LogWeave.exe

## Measured from outside the program, on purpose

The obvious way to time a cold start is to instrument it -- a timestamp at the
top of `main`, another in the first `paintEvent`, print the difference. That
measures the wrong thing twice over. It starts the clock after the interpreter,
the import of Qt and the unpacking of a one-file bundle have already happened,
which for a frozen build is most of the cost; and it would put benchmark code
in the startup path NFR-12 is a budget for.

So this measures what a person experiences: wall time from `CreateProcess` to a
visible top-level window belonging to that process **whose event loop answers a
message**. The second half matters. A Qt window becomes visible a little before
it is useful, and a build that showed a frame and then blocked for a second
would pass a visibility-only test while failing the thing NFR-12 is protecting.
`SendMessageTimeout(WM_NULL)` returns only once the window has pumped it, so it
answers "is this program ready" rather than "is something on screen".

## Cold, warm, and which number is the honest one

The first launch after a build pays for reading ~160MB of fresh DLLs off disk;
every launch after that finds them in the file cache. Both are real -- the first
is what someone sees after downloading a release, the rest is what they see all
day -- so both are reported and neither is called "the" cold start. Truly cold
(after a reboot, with an empty cache) is colder than anything a script can
arrange without elevation, so the first figure is a floor, not a ceiling.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUDGET_S = 2.0
"""NFR-12."""

WM_NULL = 0x0000
SMTO_ABORTIFHUNG = 0x0002


def _win32():
    """The handful of user32 calls this needs, typed."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                                ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        wintypes.UINT, wintypes.UINT, ctypes.POINTER(wintypes.DWORD)]
    user32.SendMessageTimeoutW.restype = wintypes.LPARAM
    return user32


ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def ready_window(user32, pid: int) -> int | None:
    """
    A visible, titled, responsive top-level window of `pid`, or None.

    Titled because Qt creates helper windows -- tooltip and popup surfaces --
    that are top-level and owned by the same process. Taking the first visible
    one would sometimes stop the clock on a 1x1 utility window that appears
    before the real one.
    """
    found: list[int] = []

    def visit(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid:
            return True
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.GetWindowTextLengthW(hwnd) == 0:
            return True
        found.append(hwnd)
        return False

    user32.EnumWindows(ENUMPROC(visit), 0)
    if not found:
        return None

    hwnd = found[0]
    answer = wintypes.DWORD()
    # 50ms: long enough that a loop merely busy does not look dead, short
    # enough that polling stays fine-grained.
    got = user32.SendMessageTimeoutW(hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG,
                                     50, ctypes.byref(answer))
    return hwnd if got else None


def launch_once(exe: Path, timeout: float, env: dict[str, str]) -> float:
    """Seconds from launch to a responsive window. Raises on timeout."""
    user32 = _win32()
    start = time.perf_counter()
    proc = subprocess.Popen([str(exe)], cwd=str(exe.parent), env=env)
    try:
        while True:
            if proc.poll() is not None:
                raise RuntimeError(
                    f"{exe.name} exited with {proc.returncode} before showing "
                    "a window. Build with --console to see why.")
            if ready_window(user32, proc.pid) is not None:
                return time.perf_counter() - start
            if time.perf_counter() - start > timeout:
                raise RuntimeError(
                    f"no usable window after {timeout:.0f}s")
            time.sleep(0.002)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:               # pragma: no cover
            proc.kill()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("exe", type=Path, nargs="?",
                    default=ROOT / "dist" / "LogWeave" / "LogWeave.exe",
                    help="the built executable (default: ./dist/LogWeave/LogWeave.exe)")
    ap.add_argument("--reps", type=int, default=5,
                    help="warm launches to time after the first (default: 5)")
    ap.add_argument("--timeout", type=float, default=60.0,
                    help="give up on one launch after this many seconds")
    args = ap.parse_args(argv)

    if sys.platform != "win32":
        print("NFR-12 is a Windows budget; this measures Windows windows.",
              file=sys.stderr)
        return 2
    exe = args.exe.resolve()
    if not exe.is_file():
        print(f"not found: {exe}\n  build it first: python packaging/build_exe.py",
              file=sys.stderr)
        return 1

    # A fresh settings scope, so the measurement is of a start-up and not of
    # whatever session the developer last had open: LogWeave restores window
    # geometry and reopens recent files, and a profile with eight 2GB logs in
    # it would be timing the engine, not the launch.
    env = dict(os.environ)
    env["LOGWEAVE_BENCH_START"] = "1"

    on_disk = sum(f.stat().st_size
                  for f in exe.parent.rglob("*") if f.is_file())
    print(f"{exe}")
    print(f"  {on_disk / 1e6:.0f} MB on disk")

    try:
        first = launch_once(exe, args.timeout, env)
    except RuntimeError as exc:
        print(f"  failed: {exc}", file=sys.stderr)
        return 1
    print(f"\n  first launch after the build   {first * 1e3:7.0f} ms"
          "   (DLLs not yet in the file cache)")

    warm = []
    for _ in range(max(0, args.reps)):
        try:
            warm.append(launch_once(exe, args.timeout, env))
        except RuntimeError as exc:                     # pragma: no cover
            print(f"  failed: {exc}", file=sys.stderr)
            return 1
    if warm:
        warm.sort()
        median = warm[len(warm) // 2]
        print(f"  warm, best of {len(warm)}              {warm[0] * 1e3:7.0f} ms")
        print(f"  warm, median                   {median * 1e3:7.0f} ms")
        worst = max(warm)
    else:                                               # pragma: no cover
        median = worst = first

    print(f"\n  NFR-12 budget                  {BUDGET_S * 1e3:7.0f} ms")
    verdict = max(first, worst)
    if verdict <= BUDGET_S:
        print(f"  PASS -- the slowest launch measured was "
              f"{verdict * 1e3:.0f} ms")
        return 0
    print(f"  FAIL -- {verdict * 1e3:.0f} ms at worst. SPEC 16 names Nuitka "
          "as the fallback.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

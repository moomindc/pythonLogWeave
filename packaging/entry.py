"""
Entry point for the frozen build -- `packaging/build_exe.py` hands PyInstaller this
file and not `logweave/__main__.py`.

Two things have to happen here that cannot happen there:

* `multiprocessing.freeze_support()` must run before anything else. A frozen
  child process re-executes the same exe to bootstrap itself, so without the
  call every worker that `session.prepare` spawns would start a second
  LogWeave window instead of indexing a file. It must be the first statement
  that runs, which rules out doing it inside `main`.
* The import has to be absolute. PyInstaller compiles the entry script as a
  top-level `__main__` with no parent package, so the `from .ui.app import main`
  in `logweave/__main__.py` has nothing to resolve against and raises at
  startup.
"""

from __future__ import annotations

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()

    from logweave.ui.app import main

    sys.exit(main())

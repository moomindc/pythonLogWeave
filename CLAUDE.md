# CLAUDE.md — LogWeave

Merge many log files into one time-ordered, live-following, syntax-highlighted
view. What and why: `docs/PRD.md`. How: `docs/SPEC.md`. What is owed:
`docs/BACKLOG.md`. What building it found: `docs/JOURNAL.md`. Setup and the
source layout in detail: `docs/DEVELOPING.md`.

## Commands (PowerShell, from the repo root)

```powershell
py -m venv .venv; .\.venv\Scripts\pip install -e ".[gui,dev,build]"   # one-time setup
.\.venv\Scripts\python tools\gen_corpus.py --out tests\corpus          # test corpus (generated, never committed)
.\.venv\Scripts\python -m logweave                                     # run
.\.venv\Scripts\python -m pytest                                       # tests (src/ is on the path via pyproject)
.\.venv\Scripts\python -m pytest --ignore=tests\ui                     # engine only, no Qt
.\.venv\Scripts\ruff check .                                           # lint
.\packaging\build.ps1                                                  # build, --selfcheck smoke test, zip -> dist\
```

## Layout

```
src/logweave/   source/ index/ merge/ session/ (layers 1-4, Qt-free), highlight/, ui/ (layer 5)
                __init__.__version__ is the only version number
tests/          unit/ ui/ + test_architecture.py; corpus/ is generated
tools/          corpus generator, benchmarks, probes (dev only)
packaging/      build.ps1 (the only build command), build_exe.py, entry.py, README.txt
docs/           PRD, SPEC, BACKLOG, JOURNAL, PERFORMANCE, DEVELOPING; releases/, perf/
```

## Rules

- **Layers 1-4 never import Qt** (SPEC §1). `tests/test_architecture.py` enforces it
  and CI's engine job runs with no Qt installed. Only `ui/` may import PySide6.
- numpy is the engine's only hard dependency. Dependencies are declared in
  `pyproject.toml` only; an unused one is a bug (`test_licensing` checks).
- Every user-visible change gets a line in `docs/releases/<next-version>.md`, in the
  commit that makes it. Bump the version in `src/logweave/__init__.py` only.
- Requirements have IDs (`FR-…`, `NFR-…`); reference them in commits and tests.
  Record what building something found in `docs/JOURNAL.md`.
- Never commit `build/`, `dist/` or the generated corpus. Releases go to GitHub Releases.
- Work on `main`; small commits.

"""
What LogWeave ships that it did not write, and under what terms.

SPEC 16.1 asks for three things this module provides, and one it cannot:

* **Qt's LGPLv3 text in the bundle and in About.** PySide6's wheels do not
  carry it -- their `dist-info/licenses/` holds only
  `LicenseRef-Qt-Commercial.txt`, the *commercial* alternative, while the
  metadata declares `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`. So the
  canonical FSF texts are vendored here, in `licenses/`, and both are needed:
  LGPLv3 is written as a set of additional permissions on top of GPLv3 and
  incorporates it by reference, so shipping the LGPL alone ships half a
  licence.
* **A third-party licence manifest generated at build time from the resolved
  dependency set.** `manifest()` below. Generated rather than written by hand
  because a hand-written one is wrong the first time a version moves, and a
  stale licence manifest is worse than none: it is a statement about terms
  that no longer apply.
* **Replaceable Qt.** Not this module's doing -- it falls out of the
  one-folder build, where the Qt DLLs sit in `_internal/` and the user can
  swap them.

What it cannot do is decide whether the terms are *met*. It reports what is
installed and what each distribution declares; a human reads that.

The resolution walks the requirement graph from our own roots rather than
listing site-packages, because the two are very different sets: this venv also
holds pytest, ruff and PyInstaller, none of which are in the exe. It reports
what is **missing** as loudly as what is present, which turns out to be the
more useful half -- a declared dependency that is not installed is one the
frozen build will also be missing, and PyInstaller will not say so.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from importlib.metadata import Distribution, PackageNotFoundError
from importlib.metadata import distribution as _distribution
from pathlib import Path

LICENSE_DIR = Path(__file__).with_name("licenses")
"""
The vendored licence texts, beside this module.

`Path(__file__).with_name` for the same reason `ui.app` locates its icon that
way: it is the one form that works unchanged in a source checkout, in an
installed wheel where `pyproject.toml` ships `licenses/*.txt` as package data,
and in the frozen build where `packaging/build_exe.py` puts them back with
`--add-data`.
"""

MANIFEST_NAME = "THIRD-PARTY-LICENSES.txt"
"""The generated manifest's filename, beside the binary and in `licenses/`."""

BUNDLED_EXTRAS = ("gui",)
"""
The extras a shipped build installs.

`ssh` is absent because FR-7 is not in v1, and `dev`/`build` because pytest and
PyInstaller are not shipped. If FR-7 lands, adding it here is what pulls
paramiko and its cryptography stack into the manifest.
"""

QT_LICENCE_NOTE = """\
LogWeave's user interface uses Qt, through PySide6 (Qt for Python), under the
GNU Lesser General Public License v3.

Qt is used UNMODIFIED and linked DYNAMICALLY. The Qt shared libraries in this
distribution remain REPLACEABLE: in the default one-folder build they are files
in `_internal/`, which you may substitute with your own build of the same Qt
version. This is what the LGPL requires and what LogWeave undertakes to keep
true -- fusing Qt statically into the executable would break it.

The full texts are included: see LGPL-3.0.txt, and GPL-3.0.txt, which the LGPL
incorporates by reference.

Qt is a trademark of The Qt Company Ltd."""


@dataclass
class Package:
    """One resolved dependency, as the manifest reports it."""

    name: str
    version: str = ""
    summary: str = ""
    licence: str = ""
    url: str = ""
    text: str = ""
    """The distribution's own licence text, where its wheel carries one."""
    missing: bool = False
    """Declared and resolved to a name, but not installed here."""
    wanted_by: set[str] = field(default_factory=set)


def _normalise(name: str) -> str:
    """PEP 503 name normalisation -- `PySide6` and `pyside6` are one package."""
    out = []
    for ch in name.strip().lower():
        out.append("-" if ch in "-_." else ch)
    collapsed = []
    for ch in out:
        if ch == "-" and collapsed and collapsed[-1] == "-":
            continue
        collapsed.append(ch)
    return "".join(collapsed)


def _requirement(spec: str, extra: str | None):
    """
    Parse one `Requires-Dist` line into `(name, extras)`, or None if its
    marker excludes it here.

    `packaging` does this properly and is used when importable -- it is
    installed alongside PyInstaller and setuptools, so a release machine has
    it. The fallback is deliberately crude and deliberately *inclusive*: when
    a marker cannot be evaluated the requirement is kept, because a manifest
    that over-reports is a nuisance and one that under-reports is a compliance
    hole.
    """
    try:
        from packaging.requirements import Requirement
    except ImportError:
        head = spec.split(";", 1)[0]
        name = head.split("[", 1)[0]
        for sep in ("<", ">", "=", "!", "~", " ", "("):
            name = name.split(sep, 1)[0]
        if ";" in spec and "extra" in spec.split(";", 1)[1]:
            guard = spec.split(";", 1)[1]
            if extra is None or f'"{extra}"' not in guard \
                    and f"'{extra}'" not in guard:
                return None
        return (_normalise(name), ()) if name else None

    try:
        req = Requirement(spec)
    except Exception:
        return None
    if req.marker is not None:
        env = {"extra": extra or ""}
        try:
            if not req.marker.evaluate(env):
                return None
        except Exception:
            pass
    return _normalise(req.name), tuple(sorted(req.extras))


def _own_roots(extras: tuple[str, ...]) -> list[str]:
    """
    Our own direct dependencies, for the given extras.

    From installed metadata when LogWeave is installed, and from
    `pyproject.toml` when it is not -- which is the usual case on the machine
    that builds the exe, since the build runs out of the checkout.
    """
    try:
        dist = _distribution("logweave")
    except PackageNotFoundError:
        dist = None

    if dist is not None:
        roots = []
        for spec in dist.requires or []:
            for extra in (None, *extras):
                got = _requirement(spec, extra)
                if got is not None:
                    roots.append(got[0])
                    break
        if roots:
            return roots

    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    if not pyproject.exists():
        return []
    try:
        import tomllib
    except ImportError:                                  # pragma: no cover
        return []
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    project = data.get("project", {})
    specs = list(project.get("dependencies", []))
    optional = project.get("optional-dependencies", {})
    for extra in extras:
        specs += list(optional.get(extra, []))
    roots = []
    for spec in specs:
        got = _requirement(spec, None)
        if got is not None:
            roots.append(got[0])
    return roots


def _licence_text(dist: Distribution) -> str:
    """
    The distribution's own licence text, if its wheel ships one.

    Modern wheels put them in `dist-info/licenses/` (PEP 639); older ones leave
    a `LICENSE` beside `METADATA`. Both are tried, and several files are
    concatenated, because a project dual-licensed or vendoring code ships more
    than one and picking the first would misreport it.
    """
    parts = []
    base = getattr(dist, "_path", None)
    if base is None or not Path(base).is_dir():
        return ""
    base = Path(base)
    seen = set()
    for directory in (base / "licenses", base / "license_files", base):
        if not directory.is_dir():
            continue
        for item in sorted(directory.rglob("*") if directory != base
                           else directory.glob("*")):
            if not item.is_file() or item.name in seen:
                continue
            upper = item.name.upper()
            if not (upper.startswith(("LICEN", "COPYING", "NOTICE", "AUTHORS"))
                    or "LICEN" in upper):
                continue
            seen.add(item.name)
            try:
                body = item.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            parts.append(f"--- {item.name} ---\n{body.strip()}")
    return "\n\n".join(parts)


def _describe(name: str) -> Package:
    """One package, read from its installed metadata."""
    try:
        dist = _distribution(name)
    except PackageNotFoundError:
        return Package(name=name, missing=True)

    meta = dist.metadata
    licence = (meta.get("License-Expression") or meta.get("License") or "")
    # A few projects put their whole licence text in the `License` field. The
    # classifier is the better answer when that happens.
    if "\n" in licence or len(licence) > 120:
        licence = ""
    if not licence:
        tags = [c.split("::")[-1].strip()
                for c in meta.get_all("Classifier") or []
                if c.startswith("License ::")]
        licence = ", ".join(tags)

    url = meta.get("Home-page") or ""
    if not url:
        for entry in meta.get_all("Project-URL") or []:
            label, _, target = entry.partition(",")
            if label.strip().lower() in ("homepage", "source", "repository"):
                url = target.strip()
                break
    return Package(
        name=meta.get("Name") or name,
        version=dist.version,
        summary=meta.get("Summary") or "",
        licence=licence or "(not declared)",
        url=url,
        text=_licence_text(dist),
    )


def resolve(extras: tuple[str, ...] = BUNDLED_EXTRAS) -> list[Package]:
    """
    The transitive dependency set a build of these extras ships.

    Breadth-first over `Requires-Dist`, which is the only record of the graph
    available without a resolver. A package's own extras are followed when a
    requirement asked for them, so `logweave[gui]` pulling `keyring` does not
    silently drop whatever `keyring[completion]` would have added.
    """
    pending = [(root, None, "logweave") for root in _own_roots(extras)]
    found: dict[str, Package] = {}
    while pending:
        name, extra, asked_by = pending.pop(0)
        key = _normalise(name)
        if key in found:
            found[key].wanted_by.add(asked_by)
            continue
        pkg = _describe(name)
        pkg.wanted_by.add(asked_by)
        found[key] = pkg
        if pkg.missing:
            continue
        try:
            dist = _distribution(name)
        except PackageNotFoundError:                     # pragma: no cover
            continue
        for spec in dist.requires or []:
            got = _requirement(spec, extra)
            if got is None:
                continue
            child, child_extras = got
            pending.append((child, None, pkg.name))
            for child_extra in child_extras:
                pending.append((child, child_extra, pkg.name))
    return sorted(found.values(), key=lambda p: _normalise(p.name))


def bundled(name: str) -> str:
    """A vendored licence text by filename, or "" if it is not in the build."""
    path = LICENSE_DIR / name
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def manifest(extras: tuple[str, ...] = BUNDLED_EXTRAS,
             version: str = "") -> str:
    """
    The third-party licence manifest (SPEC 16.1), as shipped text.

    Qt comes first and by hand, because it is the only dependency whose terms
    constrain how LogWeave may be *packaged* -- the rest are permissive and
    need only attribution.
    """
    from . import __version__

    packages = resolve(extras)
    missing = [p for p in packages if p.missing]
    rule = "=" * 78

    out = [
        rule,
        f"LogWeave {version or __version__} -- third-party licences",
        rule,
        "",
        "LogWeave itself is MIT licensed; see LICENSE. It credits the",
        "`logmerger` project for its timestamp-format catalogue; see NOTICE.",
        "",
        "This file is GENERATED AT BUILD TIME from the installed dependency",
        "set (SPEC 16.1). Do not edit it -- regenerate it with:",
        "",
        "    python -m logweave.licensing",
        "",
        rule,
        "Qt / PySide6 -- LGPL v3",
        rule,
        "",
        QT_LICENCE_NOTE,
        "",
    ]

    if missing:
        out += [
            rule,
            "INCOMPLETE -- declared dependencies that are NOT installed here",
            rule,
            "",
            "These are in LogWeave's dependency set but absent from the",
            "environment this manifest was generated in, so their terms are",
            "not reported below -- and a build made here would be missing them",
            "too. Install them and regenerate.",
            "",
        ]
        for pkg in missing:
            asked = ", ".join(sorted(pkg.wanted_by))
            out.append(f"  {pkg.name}  (required by {asked})")
        out.append("")

    out += [rule, "Resolved dependency set", rule, ""]
    for pkg in packages:
        if pkg.missing:
            out.append(f"  {pkg.name:<28} (NOT INSTALLED)")
            continue
        out.append(f"  {pkg.name:<28} {pkg.version:<12} {pkg.licence}")
    out.append("")

    for pkg in packages:
        if pkg.missing:
            continue
        out += [rule, f"{pkg.name} {pkg.version}", rule, ""]
        if pkg.summary:
            out.append(pkg.summary)
        out.append(f"License: {pkg.licence}")
        if pkg.url:
            out.append(f"Homepage: {pkg.url}")
        out.append("")
        if pkg.text:
            out += [pkg.text, ""]
        else:
            out += [
                "This distribution's wheel ships no licence text; the terms",
                f"above are what its metadata declares. See {pkg.url or 'its homepage'}.",
                "",
            ]

    for name in ("LGPL-3.0.txt", "GPL-3.0.txt"):
        text = bundled(name)
        if text:
            out += [rule, name, rule, "", text.strip(), ""]

    return "\n".join(out) + "\n"


def write_manifest(directory: Path, extras: tuple[str, ...] = BUNDLED_EXTRAS,
                   version: str = "") -> Path:
    """Write the manifest into `directory`, returning the path."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / MANIFEST_NAME
    path.write_text(manifest(extras, version), encoding="utf-8", newline="\n")
    return path


def shipped_manifest() -> str:
    """
    The manifest as built, if this is a build that has one.

    About falls back to generating one live when it is absent, which is what a
    source checkout and an editable install do.
    """
    return bundled(MANIFEST_NAME)


def main(argv: list[str] | None = None) -> int:
    """`python -m logweave.licensing [directory]` -- regenerate the manifest."""
    args = list(sys.argv[1:] if argv is None else argv)
    target = Path(args[0]) if args else LICENSE_DIR
    path = write_manifest(target)
    packages = resolve()
    missing = [p.name for p in packages if p.missing]
    print(f"wrote {path}  ({len(packages) - len(missing)} packages)")
    if missing:
        print("MISSING, so unreported: " + ", ".join(missing), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

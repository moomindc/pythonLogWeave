"""
SPEC 16.1 -- the licence obligations, as tests.

These guard a **legal** requirement rather than a behavioural one, which makes
them a slightly unusual shape: several assert that a file exists and contains a
particular sentence. That is the point. The failure they exist to catch is not
a crash but a release that quietly stops satisfying the LGPL -- a `licenses/`
directory dropped from `package-data`, a refactor that moves where About looks,
a build that forgets `--add-data`. None of those break anything a user would
notice, and all of them break compliance.
"""

from __future__ import annotations

import sys

import pytest

from logweave import licensing

# ---------------------------------------------------------------------------
# the vendored texts (SPEC 16.1: "its licence text is included")
# ---------------------------------------------------------------------------

def test_the_lgpl_text_is_in_the_package():
    """
    PySide6's own wheel does not carry this, which is why it is vendored.

    Its `dist-info/licenses/` holds only `LicenseRef-Qt-Commercial.txt` -- the
    commercial alternative to the LGPL, not the LGPL -- so relying on the
    dependency to supply its own licence text would ship a bundle with Qt in it
    and no LGPL anywhere.
    """
    text = licensing.bundled("LGPL-3.0.txt")
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in text
    assert "Version 3, 29 June 2007" in text


def test_the_gpl_text_is_there_too_because_the_lgpl_needs_it():
    """
    The LGPLv3 is written as additional permissions on top of the GPLv3 and
    incorporates it by reference -- the words are in the text itself. Shipping
    the LGPL alone ships a licence that points at a document the recipient does
    not have.
    """
    lgpl = licensing.bundled("LGPL-3.0.txt")
    assert "General Public License" in lgpl
    gpl = licensing.bundled("GPL-3.0.txt")
    assert "GNU GENERAL PUBLIC LICENSE" in gpl
    assert "Version 3, 29 June 2007" in gpl


def test_a_missing_licence_file_reads_as_empty_rather_than_raising():
    """About must still open on a build that is missing one, to say so."""
    assert licensing.bundled("NO-SUCH-LICENCE.txt") == ""


def test_the_qt_note_states_the_three_things_the_lgpl_turns_on():
    """
    Unmodified, dynamically linked, replaceable. SPEC 16.1 commits to all
    three, and the last is the one a packaging change could silently break --
    a one-file build that fused Qt statically would still run.
    """
    note = licensing.QT_LICENCE_NOTE
    assert "UNMODIFIED" in note
    assert "DYNAMICALLY" in note
    assert "REPLACEABLE" in note
    assert "LGPL" in note


# ---------------------------------------------------------------------------
# resolution
# ---------------------------------------------------------------------------

def test_the_resolved_set_is_what_we_depend_on_not_what_is_installed():
    """
    The distinction the manifest turns on. This venv also holds pytest, ruff
    and PyInstaller; none of them is in the exe, and a manifest that listed
    them would be claiming LogWeave redistributes them.
    """
    names = {licensing._normalise(p.name) for p in licensing.resolve()}
    assert "numpy" in names
    assert "pyside6" in names
    for absent in ("pytest", "ruff", "pyinstaller", "setuptools", "pip"):
        assert absent not in names, f"{absent} is not shipped but is listed"


def test_resolution_is_transitive():
    """shiboken6 is nobody's direct dependency; PySide6 brings it."""
    packages = {licensing._normalise(p.name): p for p in licensing.resolve()}
    assert "shiboken6" in packages
    assert "logweave" not in packages
    assert packages["shiboken6"].wanted_by != {"logweave"}


def test_every_resolved_package_reports_a_version_and_a_licence():
    for pkg in licensing.resolve():
        if pkg.missing:
            continue
        assert pkg.version, f"{pkg.name} has no version"
        assert pkg.licence, f"{pkg.name} has no licence"


def test_names_normalise_the_way_pep_503_says():
    assert licensing._normalise("PySide6") == "pyside6"
    assert licensing._normalise("pyside6_essentials") == "pyside6-essentials"
    assert licensing._normalise("Foo.Bar") == "foo-bar"
    assert licensing._normalise("a__b") == "a-b"


def test_a_declared_dependency_that_is_not_installed_is_reported_missing():
    """
    The half of this that earns its keep. A declared dependency absent from the
    build machine is one the frozen build will also be missing, and PyInstaller
    does not say so -- it bundles what it can import and succeeds.
    """
    pkg = licensing._describe("no-such-distribution-exists-here")
    assert pkg.missing
    assert pkg.version == ""


# ---------------------------------------------------------------------------
# the manifest
# ---------------------------------------------------------------------------

def test_the_manifest_names_qt_first_and_carries_both_texts():
    text = licensing.manifest()
    assert "Qt / PySide6 -- LGPL v3" in text
    assert text.index("Qt / PySide6") < text.index("Resolved dependency set")
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in text
    assert "GNU GENERAL PUBLIC LICENSE" in text


def test_the_manifest_lists_every_resolved_package_with_its_version():
    text = licensing.manifest()
    for pkg in licensing.resolve():
        if pkg.missing:
            continue
        assert pkg.name in text, f"{pkg.name} is absent from the manifest"
        assert f"{pkg.name} {pkg.version}" in text


def test_the_manifest_says_it_is_generated_and_how_to_regenerate_it():
    """
    A licence manifest nobody can reproduce is a licence manifest nobody will
    update, and a stale one asserts terms that no longer apply.
    """
    text = licensing.manifest()
    assert "GENERATED AT BUILD TIME" in text
    assert "python -m logweave.licensing" in text


def test_the_manifest_carries_the_declared_version_not_the_running_one():
    text = licensing.manifest(version="9.9.9-test")
    assert "LogWeave 9.9.9-test" in text


def test_writing_the_manifest_lands_a_file_that_reads_back(tmp_path):
    path = licensing.write_manifest(tmp_path, version="1.2.3")
    assert path.name == licensing.MANIFEST_NAME
    assert path.parent == tmp_path
    assert "LogWeave 1.2.3" in path.read_text(encoding="utf-8")


def test_the_manifest_is_written_with_unix_newlines(tmp_path):
    """
    It is read in a plain text box in About and in Notepad from a zip. CRLF in
    one and LF in the other is how a licence file ends up looking mangled to
    whichever reader did not expect it; one convention, chosen, is the fix.
    """
    path = licensing.write_manifest(tmp_path)
    assert b"\r\n" not in path.read_bytes()


def test_an_incomplete_manifest_says_so_loudly(monkeypatch):
    """
    The wording matters more than usual: this banner is what stops an
    incomplete manifest being shipped by someone skimming the build log.
    """
    real = licensing.resolve

    def with_a_gap(*args, **kwargs):
        packages = real(*args, **kwargs)
        packages.append(licensing.Package(name="ghostlib", missing=True,
                                          wanted_by={"logweave"}))
        return packages

    monkeypatch.setattr(licensing, "resolve", with_a_gap)
    text = licensing.manifest()
    assert "INCOMPLETE" in text
    assert "ghostlib" in text
    assert "NOT INSTALLED" in text


def test_the_shipped_manifest_is_the_one_in_the_package():
    """
    It is generated into `logweave/licenses/` rather than only beside the
    binary, so that About and the zip show the same file instead of two copies
    that can disagree.
    """
    assert (licensing.LICENSE_DIR / licensing.MANIFEST_NAME).is_file(), (
        "regenerate it: python -m logweave.licensing")
    assert "LogWeave" in licensing.shipped_manifest()


def test_the_entry_point_fails_when_the_manifest_would_be_incomplete(
        monkeypatch, tmp_path, capsys):
    """
    Exit code, not just a message. The build script calls this, and a release
    pipeline that cannot tell the difference will ship whatever it produced.
    """
    monkeypatch.setattr(
        licensing, "resolve",
        lambda *a, **k: [licensing.Package(name="ghostlib", missing=True)])
    assert licensing.main([str(tmp_path)]) == 1
    assert "ghostlib" in capsys.readouterr().err


def test_the_entry_point_succeeds_on_a_complete_set(tmp_path):
    assert licensing.main([str(tmp_path)]) == 0
    assert (tmp_path / licensing.MANIFEST_NAME).is_file()


# ---------------------------------------------------------------------------
# what pyproject promises
# ---------------------------------------------------------------------------

@pytest.mark.skipif(sys.version_info < (3, 11), reason="needs tomllib")
def test_pyproject_ships_the_licence_texts_as_package_data():
    """
    The one-line change that would break every test above at once, invisibly:
    `pip install logweave` would then have no LGPL text to show in About, while
    the source checkout these tests run in still would.
    """
    import tomllib
    from pathlib import Path

    root = Path(licensing.__file__).resolve().parents[2]
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = data["tool"]["setuptools"]["package-data"]["logweave"]
    assert any("licenses/" in p for p in patterns), patterns


@pytest.mark.skipif(sys.version_info < (3, 11), reason="needs tomllib")
def test_we_declare_no_dependency_that_no_module_imports():
    """
    What found the three trimmed at M9 (`tomlkit`, `watchdog`, `keyring`).

    A declared dependency nothing imports is bytes in a 158MB bundle, a
    download for every installer, and one more set of licence terms to carry in
    the manifest -- and it reads as a statement that the code needs it. This
    asserts the direct declarations only: a transitive dependency is its
    parent's business, not ours.
    """
    import tomllib
    from pathlib import Path

    root = Path(licensing.__file__).resolve().parents[2]
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    declared = list(project.get("dependencies", []))
    for extra in licensing.BUNDLED_EXTRAS:
        declared += project.get("optional-dependencies", {}).get(extra, [])

    sources = "\n".join(
        path.read_text(encoding="utf-8", errors="replace")
        for path in (root / "src" / "logweave").rglob("*.py"))

    for spec in declared:
        got = licensing._requirement(spec, None)
        if got is None:
            continue
        name = got[0]
        # The import name is not always the distribution name; these are the
        # two in LogWeave's set where they differ.
        candidates = {name, name.replace("-", "_")}
        if name == "pyside6":
            candidates.add("PySide6")
        assert any(f"import {c}" in sources or f"from {c}" in sources
                   for c in candidates), (
            f"{spec} is declared for a shipped build but nothing in "
            f"logweave/ imports it")

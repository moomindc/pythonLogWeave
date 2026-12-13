"""
`packaging/build_exe.py`'s publish step.

The build script is not part of the package, so it is loaded from its path. It
imports nothing but the standard library, which is what lets this run in the
Qt-free engine job alongside everything else.

Only `publish` is covered, and deliberately: the rest of the script is a
PyInstaller command line, and a test that asserts the flags it builds would
only restate them. `publish` is different -- it exists because PyInstaller's
own output-directory handling loses whole builds on a synced tree, and every
branch of it is a thing that was observed happening.
"""

from __future__ import annotations

import importlib.util
import shutil
import struct
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load():
    spec = importlib.util.spec_from_file_location(
        "build_exe", ROOT / "packaging" / "build_exe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_exe = _load()


@pytest.fixture
def staged_and_dist(tmp_path):
    """A finished build in staging, and an empty `dist` to publish it into."""
    def stage(payload: str) -> Path:
        built = tmp_path / "work" / "staged" / "LogWeave"
        built.mkdir(parents=True)
        (built / "LogWeave.exe").write_text(payload, encoding="utf-8")
        return built
    dist = tmp_path / "dist"
    dist.mkdir()
    return stage, dist


def test_publishes_into_an_empty_dist(staged_and_dist):
    stage, dist = staged_and_dist
    assert build_exe.publish(stage("first"), dist / "LogWeave") is None
    assert (dist / "LogWeave" / "LogWeave.exe").read_text() == "first"


def test_replaces_a_previous_build(staged_and_dist):
    stage, dist = staged_and_dist
    build_exe.publish(stage("first"), dist / "LogWeave")
    assert build_exe.publish(stage("second"), dist / "LogWeave") is None
    assert (dist / "LogWeave" / "LogWeave.exe").read_text() == "second"
    assert sorted(p.name for p in dist.iterdir()) == ["LogWeave"]


def test_clears_the_read_only_bit_a_sync_client_leaves(staged_and_dist):
    """
    A read-only file is the common case `_force_remove` exists for, and the one
    PyInstaller's own delete trips over.
    """
    stage, dist = staged_and_dist
    build_exe.publish(stage("first"), dist / "LogWeave")
    (dist / "LogWeave" / "LogWeave.exe").chmod(0o444)
    assert build_exe.publish(stage("second"), dist / "LogWeave") is None
    assert (dist / "LogWeave" / "LogWeave.exe").read_text() == "second"


@pytest.mark.windows
@pytest.mark.skipif(sys.platform != "win32",
                    reason="only Windows refuses to delete an open file")
def test_lands_beside_a_build_that_cannot_be_deleted(staged_and_dist):
    """
    The failure that matters: something holds a handle inside the old build.

    The new build must survive -- it costs minutes -- and it must land in
    `dist`, not in a temp directory that a cleanup sweep may take. A
    one-folder build is self-contained, so `LogWeave.new` is runnable as it
    stands.
    """
    stage, dist = staged_and_dist
    build_exe.publish(stage("first"), dist / "LogWeave")
    built = stage("second")

    with open(dist / "LogWeave" / "LogWeave.exe", "r+b"):
        message = build_exe.publish(built, dist / "LogWeave")

    assert message is not None
    assert "LogWeave.new" in message
    assert (dist / "LogWeave" / "LogWeave.exe").read_text() == "first"
    assert (dist / "LogWeave.new" / "LogWeave.exe").read_text() == "second"
    assert not built.exists(), "the build was left in staging as well"


@pytest.mark.windows
@pytest.mark.skipif(sys.platform != "win32",
                    reason="only Windows refuses to delete an open file")
def test_a_stale_new_build_does_not_block_the_fallback(staged_and_dist):
    """A second failed publish must not overwrite nothing and report success."""
    stage, dist = staged_and_dist
    build_exe.publish(stage("first"), dist / "LogWeave")
    (dist / "LogWeave.new").mkdir()
    (dist / "LogWeave.new" / "LogWeave.exe").write_text("stale", encoding="utf-8")

    with open(dist / "LogWeave" / "LogWeave.exe", "r+b"):
        message = build_exe.publish(stage("second"), dist / "LogWeave")

    assert message is not None
    assert (dist / "LogWeave.new" / "LogWeave.exe").read_text() == "second"


def test_version_is_parsed_from_the_package_source(monkeypatch, tmp_path):
    """
    `version()` parses `logweave/__init__.py` rather than importing it, so the
    build script needs no Qt on the path to decide what to call the file. The
    parse is what can break, so it is given a source file of its own.
    """
    package = tmp_path / "src" / "logweave"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        "# a docstring and imports sit above it in the real file\n"
        '__version__ = "1.2.3"\n', encoding="utf-8")
    monkeypatch.setattr(build_exe, "ROOT", tmp_path)
    assert build_exe.version() == "1.2.3"


def test_version_resource_pads_to_four_parts(monkeypatch, tmp_path):
    """
    Windows wants a four-part version; `__version__` has three. A short quad
    makes PyInstaller fail while `eval`ing the generated file, late in a build.
    """
    package = tmp_path / "src" / "logweave"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        '__version__ = "1.2.3"\n', encoding="utf-8")
    monkeypatch.setattr(build_exe, "ROOT", tmp_path)

    written = build_exe.version_resource(tmp_path / "version_info.txt")
    text = written.read_text(encoding="utf-8")
    assert "filevers=(1, 2, 3, 0)" in text
    assert "prodvers=(1, 2, 3, 0)" in text
    assert "StringStruct('FileVersion', '1.2.3.0')" in text


def test_the_icon_has_the_sizes_windows_asks_for():
    """
    A single-size `.ico` is accepted everywhere and looks wrong in half of
    them: Windows picks the nearest size and rescales, so a 256-only icon is
    a blurred smudge in the 16px title bar and in Explorer's details view.
    """
    icon = ROOT / "src" / "logweave" / "ui" / "logweave.ico"
    assert icon.exists(), "packaging/build_exe.py builds without an icon if absent"

    data = icon.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    assert (reserved, kind) == (0, 1), "not an icon directory"
    sizes = set()
    for i in range(count):
        width, height = struct.unpack_from("<BB", data, 6 + 16 * i)
        sizes.add((width or 256, height or 256))
    assert (16, 16) in sizes and (32, 32) in sizes and (256, 256) in sizes


def test_the_icon_ships_in_an_installed_wheel():
    """
    `ui.app` loads the icon from beside itself at runtime, so a wheel that
    omits it leaves an installed LogWeave with no icon -- and nothing fails,
    which is why this is asserted rather than noticed. The frozen build gets
    the same file through `--add-data` instead.
    """
    config = tomllib.loads(
        (ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = config["tool"]["setuptools"]["package-data"]["logweave"]
    assert any(Path("ui/logweave.ico").match(p) for p in patterns), patterns


# ---------------------------------------------------------------------------
# SPEC 16 / 16.1: signing and the licence step
# ---------------------------------------------------------------------------

class FakeArgs:
    """The handful of `main`'s namespace that `sign` reads."""

    def __init__(self, **kw):
        self.sign_sha1 = None
        self.sign_store = "My"
        self.sign_pfx = None
        self.sign_password = None
        self.timestamp_url = "http://timestamp.example"
        self.__dict__.update(kw)


@pytest.fixture
def built(tmp_path):
    """A one-folder build, as `sign` receives it."""
    target = tmp_path / "LogWeave"
    target.mkdir()
    (target / "LogWeave.exe").write_bytes(b"MZ")
    return target


def test_signing_without_a_certificate_says_what_is_missing(built, monkeypatch):
    """
    The point of the whole flag. SPEC 16 records signing as not done, and the
    difference between "absent" and "pending" is whether the build can tell
    you what it needs -- a silent no-op would ship an unsigned exe from a
    command line that asked for a signed one.
    """
    monkeypatch.setattr(build_exe, "find_signtool", lambda: Path("signtool"))
    problem = build_exe.sign(built, FakeArgs())
    assert problem is not None
    assert "--sign-sha1" in problem
    assert "--sign-pfx" in problem
    assert "unsigned" in problem


def test_signing_without_the_sdk_says_how_to_get_it(built, monkeypatch):
    monkeypatch.setattr(build_exe, "find_signtool", lambda: None)
    problem = build_exe.sign(built, FakeArgs(sign_sha1="ABC"))
    assert "signtool.exe was not found" in problem
    assert "WindowsSDK" in problem


def test_signing_a_build_with_no_exe_in_it_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(build_exe, "find_signtool", lambda: Path("signtool"))
    empty = tmp_path / "LogWeave"
    empty.mkdir()
    assert "missing" in build_exe.sign(empty, FakeArgs(sign_sha1="ABC"))


def test_a_pfx_that_does_not_exist_is_reported_before_signtool_runs(
        built, monkeypatch, tmp_path):
    monkeypatch.setattr(build_exe, "find_signtool", lambda: Path("signtool"))
    monkeypatch.setattr(build_exe.subprocess, "run",
                        lambda *a, **k: pytest.fail("signtool should not run"))
    args = FakeArgs(sign_pfx=str(tmp_path / "nope.pfx"))
    assert "certificate file not found" in build_exe.sign(built, args)


def record_signtool(monkeypatch, returncode=0, verify_code=0):
    """Capture the signtool command lines instead of running them."""
    calls = []

    class Result:
        def __init__(self, code):
            self.returncode = code
            self.stdout = self.stderr = ""

    def fake_run(cmd, *a, **k):
        calls.append(list(cmd))
        return Result(verify_code if cmd[1] == "verify" else returncode)

    monkeypatch.setattr(build_exe, "find_signtool", lambda: Path("signtool"))
    monkeypatch.setattr(build_exe.subprocess, "run", fake_run)
    return calls


def test_a_signature_is_always_timestamped(built, monkeypatch):
    """
    Not a flag, deliberately. An Authenticode signature without a trusted
    timestamp stops validating the day the certificate expires, and takes every
    copy already distributed with it -- so it is not an option to forget.
    """
    calls = record_signtool(monkeypatch)
    assert build_exe.sign(built, FakeArgs(sign_sha1="ABC")) is None
    signing = calls[0]
    assert signing[1] == "sign"
    assert "/tr" in signing
    assert signing[signing.index("/tr") + 1] == "http://timestamp.example"
    assert signing[signing.index("/td") + 1] == "sha256"
    assert signing[signing.index("/fd") + 1] == "sha256"


def test_a_store_certificate_is_named_by_thumbprint_and_store(built, monkeypatch):
    calls = record_signtool(monkeypatch)
    build_exe.sign(built, FakeArgs(sign_sha1="DEADBEEF", sign_store="Trusted"))
    signing = calls[0]
    assert signing[signing.index("/sha1") + 1] == "DEADBEEF"
    assert signing[signing.index("/s") + 1] == "Trusted"
    assert "/f" not in signing, "a store certificate needs no file"


def test_a_pfx_password_comes_from_the_environment_when_it_can(
        built, monkeypatch, tmp_path):
    """
    `--sign-password` exists, and the environment variable is documented as the
    better route, because an argument is readable in this machine's process
    list for as long as signtool runs.
    """
    pfx = tmp_path / "cert.pfx"
    pfx.write_bytes(b"")
    calls = record_signtool(monkeypatch)
    monkeypatch.setenv("LOGWEAVE_SIGN_PASSWORD", "from-the-environment")
    build_exe.sign(built, FakeArgs(sign_pfx=str(pfx)))
    signing = calls[0]
    assert signing[signing.index("/p") + 1] == "from-the-environment"


def test_the_password_is_not_printed(built, monkeypatch, tmp_path, capsys):
    pfx = tmp_path / "cert.pfx"
    pfx.write_bytes(b"")
    record_signtool(monkeypatch)
    build_exe.sign(built, FakeArgs(sign_pfx=str(pfx),
                                   sign_password="hunter2"))
    out = capsys.readouterr().out
    assert "hunter2" not in out
    assert "/p ***" in out


def test_a_signature_that_does_not_verify_is_a_failure(built, monkeypatch):
    """
    Worse than unsigned, and said so: an exe carrying a broken signature looks
    deliberate to anyone inspecting it, and SmartScreen treats it worse than a
    plain unsigned binary.
    """
    record_signtool(monkeypatch, verify_code=1)
    problem = build_exe.sign(built, FakeArgs(sign_sha1="ABC"))
    assert problem is not None
    assert "does not verify" in problem


def test_signtool_failing_is_reported_with_its_own_output(built, monkeypatch):
    calls = record_signtool(monkeypatch, returncode=3)
    problem = build_exe.sign(built, FakeArgs(sign_sha1="ABC"))
    assert "signtool failed (3)" in problem
    assert len(calls) == 1, "a failed sign must not be followed by a verify"


def test_the_licence_step_generates_a_manifest_and_names_the_texts(tmp_path):
    """
    SPEC 16.1's build-time requirement. The returned files are what
    `--add-data` collects, so an empty list here is a bundle with no LGPL in
    it -- which is the compliance failure, not a cosmetic one.

    Written into `tmp_path`, which is not fussiness: this test once ran against
    the package directory with a version of "1.2.3", a build happened to be
    collecting that file at the time, and the result was a bundle whose licence
    manifest announced a version LogWeave has never had.
    """
    shutil.copy2(ROOT / "src" / "logweave" / "licenses" / "LGPL-3.0.txt", tmp_path)
    shutil.copy2(ROOT / "src" / "logweave" / "licenses" / "GPL-3.0.txt", tmp_path)
    files, warning = build_exe.stage_licences(ROOT, "1.2.3", out_dir=tmp_path)
    assert all(Path(f).parent == tmp_path for f in files), (
        "the licence step wrote outside the directory it was given")
    names = {Path(f).name for f in files}
    assert "LGPL-3.0.txt" in names
    assert "GPL-3.0.txt" in names
    assert "THIRD-PARTY-LICENSES.txt" in names
    assert warning is None, warning
    manifest = next(f for f in files if f.endswith("THIRD-PARTY-LICENSES.txt"))
    assert "LogWeave 1.2.3" in Path(manifest).read_text(encoding="utf-8")


def test_the_licence_step_collects_notice_into_the_bundle(tmp_path):
    """
    `NOTICE` has to be *inside* the bundle, not only beside it.

    A frozen build cannot reach the copy at the top of its own directory --
    that one is for whoever unzips the zip, and it is on no import path -- so
    without this About's Credits tab falls back to a paraphrase of the file
    instead of showing the file, and the logmerger attribution SPEC 4.1 owes
    becomes a summary of itself.
    """
    for name in ("LGPL-3.0.txt", "GPL-3.0.txt"):
        shutil.copy2(ROOT / "src" / "logweave" / "licenses" / name, tmp_path)
    files, warning = build_exe.stage_licences(ROOT, "0.0.1", out_dir=tmp_path)
    names = {Path(f).name for f in files}
    assert "NOTICE" in names
    assert "LICENSE" in names
    assert warning is None, warning
    assert "McGuire" in (tmp_path / "NOTICE").read_text(encoding="utf-8")


def test_a_missing_notice_does_not_fail_the_build(tmp_path, monkeypatch):
    """
    `NOTICE` is copied, not generated, so its absence is a different kind of
    problem from a missing LGPL text -- and only the latter is a compliance
    failure worth refusing to build over.
    """
    for name in ("LGPL-3.0.txt", "GPL-3.0.txt"):
        shutil.copy2(ROOT / "src" / "logweave" / "licenses" / name, tmp_path)
    empty = tmp_path / "norepo"
    empty.mkdir()
    shutil.copy2(ROOT / "pyproject.toml", empty)
    files, warning = build_exe.stage_licences(empty, "0.0.1", out_dir=tmp_path)
    assert warning is None, warning
    assert "NOTICE" not in {Path(f).name for f in files}


def test_signtool_is_looked_for_in_the_sdk_and_not_only_on_path(monkeypatch,
                                                                tmp_path):
    """
    It is not on PATH on any normal machine -- the SDK installs one per version
    under a directory named for the version. The newest wins, which is what
    sort order gives.
    """
    monkeypatch.setattr(build_exe.shutil, "which", lambda _: None)
    sdk = tmp_path / "Windows Kits" / "10" / "bin"
    for release in ("10.0.19041.0", "10.0.26100.0"):
        (sdk / release / "x64").mkdir(parents=True)
        (sdk / release / "x64" / "signtool.exe").write_bytes(b"")
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path))
    monkeypatch.delenv("ProgramFiles", raising=False)
    found = build_exe.find_signtool()
    assert found is not None
    assert "10.0.26100.0" in str(found)


# ---------------------------------------------------------------------------
# NFR-12: what the bundle does not need to carry
# ---------------------------------------------------------------------------

def test_pruning_removes_the_qt_libraries_nothing_loads(tmp_path):
    staged = tmp_path / "LogWeave"
    (staged / "_internal" / "PySide6").mkdir(parents=True)
    for relative in build_exe.PRUNE_DLLS:
        target = staged / "_internal" / relative
        target.write_bytes(b"x" * 1000)
    keep = staged / "_internal" / "PySide6" / "Qt6Core.dll"
    keep.write_bytes(b"x" * 1000)

    saved = build_exe.prune_binaries(staged)
    assert saved == 1000 * len(build_exe.PRUNE_DLLS)
    assert keep.is_file(), "Qt6Core is not optional"
    for relative in build_exe.PRUNE_DLLS:
        assert not (staged / "_internal" / relative).exists()


def test_pruning_a_build_that_does_not_have_them_is_not_an_error(tmp_path):
    """
    A future PySide6 may stop shipping one, or rename it. A build that fails
    because it could not delete something it did not want is a worse outcome
    than a build 20MB larger.
    """
    staged = tmp_path / "LogWeave"
    (staged / "_internal").mkdir(parents=True)
    assert build_exe.prune_binaries(staged) == 0


def test_the_software_opengl_fallback_is_never_pruned():
    """
    The single largest file in the bundle at 20.6MB, and dropping it would save
    more than everything on the list put together -- which is exactly why this
    is asserted rather than left to judgement. It is Mesa's software OpenGL,
    Qt's fallback when a machine has no usable GL driver: a VM, an RDP session,
    a server with basic display drivers. Those are where a log viewer gets
    used, and without it they get a blank window.
    """
    joined = " ".join(build_exe.PRUNE_DLLS).lower()
    assert "opengl32sw" not in joined


def test_nothing_on_the_prune_list_is_a_module_qt_actually_needs():
    """
    The three Qt libraries SPEC 16 names as deliberately kept, because Qt
    plugins link against them and dropping one turns a clean start into a
    "failed to load plugin" dialog.
    """
    joined = " ".join(build_exe.PRUNE_DLLS)
    for needed in ("Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll",
                   "Qt6Network.dll", "Qt6Svg.dll", "Qt6DBus.dll"):
        assert needed not in joined, f"{needed} must stay"

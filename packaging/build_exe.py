"""
Build a standalone LogWeave executable with PyInstaller.

    python packaging/build_exe.py                # dist/LogWeave/LogWeave.exe
    python packaging/build_exe.py --onefile      # dist/LogWeave.exe
    python packaging/build_exe.py --console      # keep a console for tracebacks
    python packaging/build_exe.py --clean --zip  # fresh build, zipped for release

A one-folder build is the default because a one-file build unpacks ~100 MB of
Qt into a temp directory on every launch, which is several seconds before the
first frame -- the opposite of what NFR-1 asks of this program. `--onefile` is
there for handing someone a single file to double-click.

The build runs PyInstaller as a subprocess rather than through its Python API:
the API leaves global state behind in the calling interpreter, and a separate
process means its exit code is the build's exit code.

PyInstaller is pointed at a staging directory under `--work` and never at
`--dist`, because the first thing it does with its output directory is delete
it -- with a bare `shutil.rmtree`, no retry, build over. On a synced tree that
is a coin toss, so `publish` moves the finished build into `dist` afterwards
instead, patiently (see `remove_output`).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "LogWeave"
ENTRY = ROOT / "packaging" / "entry.py"
HOMEPAGE = "https://github.com/moomindc/pythonLogWeave"
TIMESTAMP_URL = "http://timestamp.digicert.com"
"""
RFC 3161 timestamp authority for Authenticode (see `sign`).

DigiCert's is free, needs no account and is what most Windows
build pipelines use; `--timestamp-url` overrides it. The plain
`http` is not an oversight -- the protocol signs its own
responses, and several TSAs serve it on http only.
"""

# Qt subsystems this program does not touch -- it imports QtCore, QtGui and
# QtWidgets and nothing else. Left in, WebEngine and Qml alone are most of the
# build.
#
# Deliberately *not* excluded: QtNetwork, QtSvg, QtOpenGL, QtDBus, QtXml. They
# are small, and several Qt plugins link against them -- dropping one turns a
# clean start into a "failed to load plugin" warning for a few megabytes.
EXCLUDE_QT = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel",
    "PySide6.QtWebSockets", "PySide6.QtWebView",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D", "PySide6.QtQuickControls2",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtSpatialAudio",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
    "PySide6.QtGraphsWidgets",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtDesigner", "PySide6.QtUiTools", "PySide6.QtHelp",
    "PySide6.QtTest",
    "PySide6.QtSql", "PySide6.QtBluetooth", "PySide6.QtNfc",
    "PySide6.QtPositioning", "PySide6.QtLocation",
    "PySide6.QtSerialPort", "PySide6.QtSerialBus",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtSensors",
    "PySide6.QtStateMachine", "PySide6.QtTextToSpeech",
    "PySide6.QtNetworkAuth", "PySide6.QtHttpServer",
    "PySide6.QtVirtualKeyboard", "PySide6.QtAxContainer",
]

# Things a test or a notebook pulls in that have no business in a shipped exe.
EXCLUDE_OTHER = [
    "tkinter", "pytest", "_pytest",
    "matplotlib", "pandas", "scipy", "PIL", "IPython",
]


def version() -> str:
    """
    `__version__` out of `logweave/__init__.py`, read rather than imported.

    Importing the package to ask would be fine today, but the moment
    `__init__` grows an import of its own this script would need Qt on the
    path just to decide what to call the file.
    """
    text = (ROOT / "src" / "logweave" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.M)
    return match.group(1) if match else "0.0.0"


def version_resource(path: Path) -> Path:
    """
    Write the Windows version resource, so the exe's Properties tab is filled
    in rather than blank.

    PyInstaller `eval`s this file, hence the Python-literal format.
    """
    parts = [int(x) for x in re.findall(r"\d+", version())][:4]
    parts += [0] * (4 - len(parts))
    quad = ", ".join(str(x) for x in parts)
    dotted = ".".join(str(x) for x in parts)
    path.write_text(
        "VSVersionInfo(\n"
        "  ffi=FixedFileInfo(\n"
        f"    filevers=({quad}), prodvers=({quad}),\n"
        "    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0,\n"
        "    date=(0, 0)),\n"
        "  kids=[\n"
        "    StringFileInfo([StringTable('040904B0', [\n"
        "      StringStruct('CompanyName', 'LogWeave'),\n"
        "      StringStruct('FileDescription',\n"
        "                   'Merge many log files into one time-ordered view'),\n"
        f"      StringStruct('FileVersion', '{dotted}'),\n"
        f"      StringStruct('InternalName', '{NAME}'),\n"
        "      StringStruct('LegalCopyright', 'MIT licensed. See NOTICE.'),\n"
        f"      StringStruct('OriginalFilename', '{NAME}.exe'),\n"
        "      StringStruct('ProductName', 'LogWeave'),\n"
        f"      StringStruct('ProductVersion', '{dotted}')])]),\n"
        "    VarFileInfo([VarStruct('Translation', [1033, 1200])])\n"
        "  ]\n"
        ")\n",
        encoding="utf-8",
    )
    return path


def _force_remove(func, path, exc):
    """
    `shutil.rmtree` error handler: clear the read-only bit and try once more.

    A sync client leaves files read-only often enough that this alone fixes
    most of what `--clean` trips over. Anything else is re-raised for
    `remove_output` to retry.
    """
    if isinstance(exc, FileNotFoundError):
        return
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_output(target: Path) -> str | None:
    """
    Delete a previous build, patiently. Returns a message if it could not.

    Deleting a tree inside OneDrive or Dropbox fails in a way that a plain
    `rmtree` cannot express: the sync client (or a virus scanner, or an
    Explorer window) still holds a handle, and because Windows keeps a deleted
    file on disk until its last handle closes, the *directory* then refuses to
    go with `WinError 5` even though every file in it is gone. Waiting is the
    fix, so this retries with a short backoff.

    Failure is not fatal: `publish` moves the old build aside instead. Hence a
    message rather than an exception.
    """
    for attempt in range(5):
        try:
            if target.is_dir():
                shutil.rmtree(target, onexc=_force_remove)
            else:
                target.unlink(missing_ok=True)
            return None
        except OSError as exc:
            last = exc
            time.sleep(0.4 * (attempt + 1))
    return (f"could not delete {target}: {last}\n"
            "  Something is holding it open -- a sync client (this tree is "
            "under OneDrive), a virus scanner, an open Explorer window, or a "
            "running LogWeave.")


def publish(staged: Path, target: Path) -> str | None:
    """
    Move a finished build from the staging directory into `dist`.

    If the previous build cannot be removed even with `remove_output`'s
    retries, the new one is landed *beside* it as `LogWeave.new` and that is
    reported as a failure. A one-folder build is self-contained, so the result
    is immediately runnable from there, and leaving it in `dist` beats leaving
    it in a temp directory that the next cleanup sweep may delete.

    Renaming the old build out of the way would be the tidier fallback and was
    tried first: Windows refuses it with the same `WinError 5`, because a
    directory with an open handle anywhere beneath it can no more be renamed
    than deleted. Measured, not assumed.

    Returns a message if the build is not at `target`, naming where it is.
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    problem = remove_output(target) if target.exists() else None
    if problem is None:
        try:
            shutil.move(str(staged), str(target))
            return None
        except OSError as exc:
            problem = f"could not move the build into place: {exc}"

    beside = target.with_name(f"{target.name}.new")
    if beside.exists() and remove_output(beside) is not None:
        beside = target.with_name(f"{target.name}.new-{int(time.time())}")
    try:
        shutil.move(str(staged), str(beside))
    except OSError as exc:
        return (f"{problem}\n"
                f"  The build itself is finished and intact at {staged}, but "
                f"it could not be moved anywhere in dist either: {exc}")
    return (f"{problem}\n"
            "  The new build is finished and runnable, but it is beside the "
            "old one rather than in its place:\n"
            f"    {beside}\n"
            "  Close whatever is holding the old build, delete it, and rename "
            "this one over it -- or use --dist to build somewhere unsynced.")


# Qt DLLs that `--exclude-module` does not drop.
#
# Excluding `PySide6.QtQml` removes the Python binding; the *library* it binds
# is pulled in anyway, because PyInstaller's PySide6 hook collects the Qt
# runtime as a set and several of these are listed as dependencies of modules
# that are kept. The result was 20MB of QML, PDF and OpenGL engine in a program
# that imports QtCore, QtGui and QtWidgets and draws with QPainter.
#
# Each name here was verified the only way worth trusting: removed from a
# finished build, which was then launched and watched for the window. A DLL
# that something links against does not fail at build time -- it fails when Qt
# loads a plugin, at start-up, in a dialog nobody sees on a developer machine
# where the DLL is still installed system-wide.
#
# `opengl32sw.dll` is deliberately NOT here, though it is the single largest
# file at 20.6MB. It is Mesa's software OpenGL, which Qt falls back to when a
# machine has no usable GL driver -- a VM, an RDP session, a server with basic
# display drivers. Dropping it saves more than everything below put together
# and costs a blank window on exactly the machines where a log viewer gets
# used. The same goes for the OpenSSL pair: two copies is wasteful, but they
# arrive under different names from Python's `ssl` and from Qt, and which one
# a given import resolves is not something to guess at.
PRUNE_DLLS = [
    "PySide6/Qt6Quick.dll",
    "PySide6/Qt6Qml.dll",
    "PySide6/Qt6QmlModels.dll",
    "PySide6/Qt6QmlMeta.dll",
    "PySide6/Qt6QmlWorkerScript.dll",
    "PySide6/Qt6Pdf.dll",
    "PySide6/Qt6OpenGL.dll",
]


def prune_binaries(staged: Path) -> int:
    """
    Delete the Qt libraries nothing in LogWeave loads. Returns bytes saved.

    Done to the finished build rather than through the analysis because the
    CLI has no equivalent of a spec file's `a.binaries` filter, and a spec file
    would mean maintaining a second description of the build beside this one.

    Missing files are not an error. A future PySide6 may stop shipping one, or
    ship it under another name, and a build that fails because it could not
    delete something it did not want is a worse outcome than a build that is
    20MB larger.
    """
    saved = 0
    for relative in PRUNE_DLLS:
        path = staged / "_internal" / relative
        if not path.is_file():
            path = staged / relative
        if not path.is_file():
            continue
        saved += path.stat().st_size
        try:
            path.unlink()
        except OSError:                                  # pragma: no cover
            saved -= path.stat().st_size
    return saved


def stage_licences(root: Path, version_string: str,
                   out_dir: Path | None = None) -> tuple[list[str], str | None]:
    """
    Generate the third-party manifest and say what to bundle (SPEC 16.1).

    Returns the files to put beside the binary, and a warning if the manifest
    is incomplete. It is generated into `logweave/licenses/` -- the package, not
    the staging directory -- because that is where `logweave.licensing` and the
    About dialog look for it in every layout, so the file the user reads in
    About is the file shipped beside the binary rather than a second copy of it.

    An incomplete manifest warns and does not stop the build. A declared
    dependency missing from the build machine is a real problem, but it is a
    problem about that machine, and failing the build would mean no release
    could be cut until an unrelated extra was installed. It is printed at the
    end as well as here, because nobody reads the middle of a PyInstaller log.
    """
    sys.path.insert(0, str(root / "src"))
    try:
        from logweave import licensing
    except ImportError as exc:                           # pragma: no cover
        return [], f"could not import logweave.licensing: {exc}"

    # `out_dir` exists so a test can generate a manifest without writing into
    # the package it is testing. It defaulted to `LICENSE_DIR` unconditionally
    # once, and a test that passed a version of "1.2.3" to see it come back
    # overwrote the real manifest -- which a build running at that moment
    # collected and shipped, declaring a version LogWeave has never had.
    directory = Path(out_dir) if out_dir is not None else licensing.LICENSE_DIR
    licensing.write_manifest(directory, version=version_string)
    packages = licensing.resolve()
    missing = [p.name for p in packages if p.missing]
    have = len(packages) - len(missing)
    print(f"licences: {have} packages in the manifest")

    # `NOTICE` and `LICENSE` are copied in beside the generated texts so they
    # are inside the bundle as well as beside it. A frozen build cannot reach
    # the `NOTICE` at the top of its own directory -- that copy is for whoever
    # unzips it, and is on no import path -- so without this About's Credits
    # tab falls back to a paraphrase of the file instead of the file.
    for extra in ("NOTICE", "LICENSE"):
        source = root / extra
        if source.is_file():
            shutil.copy2(source, directory / extra)

    required = ["LGPL-3.0.txt", "GPL-3.0.txt", licensing.MANIFEST_NAME]
    wanted = required + ["NOTICE", "LICENSE"]
    files = [str(directory / name) for name in wanted
             if (directory / name).is_file()]
    # Checked against `directory`, which is what was written, not against
    # `LICENSE_DIR` -- they differ whenever a caller passes `out_dir`.
    absent = [n for n in required if not (directory / n).is_file()]
    if absent:
        return files, (f"licence texts missing from {directory}: "
                       + ", ".join(absent)
                       + "\n  SPEC 16.1 requires the LGPL text in the bundle; "
                       "this build does not satisfy it.")
    if missing:
        return files, ("these declared dependencies are not installed, so the "
                       "manifest cannot report their terms and the build does "
                       "not contain them: " + ", ".join(missing))
    return files, None


def find_signtool() -> Path | None:
    """
    Locate `signtool.exe`, which is in the Windows SDK and not on PATH.

    The SDK installs one per version under a directory named for the version,
    so the newest is the last in sort order. `x64` first because that is what a
    release machine has; the others are there so a build on an arm64 or 32-bit
    host still finds one rather than reporting the SDK missing.
    """
    found = shutil.which("signtool")
    if found:
        return Path(found)
    bases = [Path(p) / "Windows Kits" / "10" / "bin"
             for p in (os.environ.get("ProgramFiles(x86)"),
                       os.environ.get("ProgramFiles"))
             if p]
    best: Path | None = None
    for base in bases:
        if not base.is_dir():
            continue
        for arch in ("x64", "arm64", "x86"):
            for candidate in sorted(base.glob(f"*/{arch}/signtool.exe")):
                best = candidate
    return best


def sign(target: Path, args) -> str | None:
    """
    Authenticode-sign the executable. Returns a message if it could not.

    **This is the step SPEC 16 records as not done, and it is still not done
    for a release** -- what is built here is the mechanism, not a signature.
    Signing needs a code-signing certificate, and a certificate that LogWeave
    does not have cannot be conjured by a build script. So this signs when it
    is given something to sign with and says precisely what is missing when it
    is not, which is the difference between a release step that is absent and
    one that is pending.

    Timestamping is not optional and is therefore not a flag. An Authenticode
    signature without a trusted timestamp stops validating the day the
    certificate expires, taking every copy already distributed with it; with
    one, it keeps validating because the timestamp proves the signature
    predated the expiry.

    Both files are signed in a one-folder build -- the exe and nothing else is
    the usual mistake. Qt's DLLs are already signed by their publisher and must
    not be re-signed; ours is the only binary we produce.
    """
    exe = target if target.is_file() else target / f"{NAME}.exe"
    if not exe.is_file():
        return f"nothing to sign: {exe} is missing"

    tool = find_signtool()
    if tool is None:
        return ("signtool.exe was not found. It ships with the Windows SDK:\n"
                "  winget install Microsoft.WindowsSDK\n"
                "  (or install the 'Windows SDK Signing Tools' component)")

    cmd = [str(tool), "sign", "/fd", "sha256",
           "/tr", args.timestamp_url, "/td", "sha256",
           "/d", "LogWeave", "/du", HOMEPAGE]
    if args.sign_pfx:
        pfx = Path(args.sign_pfx).resolve()
        if not pfx.is_file():
            return f"certificate file not found: {pfx}"
        cmd += ["/f", str(pfx)]
        password = args.sign_password or os.environ.get("LOGWEAVE_SIGN_PASSWORD")
        if password:
            # Passed as an argument because signtool has no other way to take
            # one. It is therefore visible to anything that can read this
            # machine's process list for as long as the call lasts, which is
            # why `--sign-password` is documented as the lesser option and
            # `LOGWEAVE_SIGN_PASSWORD` or `--sign-sha1` as the better ones.
            cmd += ["/p", password]
    elif args.sign_sha1:
        # A certificate already in the user's store, named by thumbprint. The
        # better route: the private key never becomes a file, and on a token or
        # an HSM it cannot be exported at all.
        cmd += ["/sha1", args.sign_sha1, "/s", args.sign_store]
    else:
        return ("no certificate given. Either:\n"
                "  --sign-sha1 <thumbprint>   a certificate in your store "
                "(preferred: the key stays in the store)\n"
                "  --sign-pfx <file.pfx>      a certificate file, with "
                "LOGWEAVE_SIGN_PASSWORD set in the environment\n"
                "LogWeave has no code-signing certificate of its own yet, so "
                "released builds are unsigned and SmartScreen will warn about "
                "them (SPEC 16).")

    cmd.append(str(exe))
    shown = " ".join("/p ***" if cmd[i - 1] == "/p" else c
                     for i, c in enumerate(cmd))
    print(f"signing {exe.name}\n  {shown}")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        return f"signtool failed ({result.returncode}):\n  {detail}"

    verify = subprocess.run(
        [str(tool), "verify", "/pa", "/all", str(exe)],
        capture_output=True, text=True)
    if verify.returncode != 0:
        detail = (verify.stderr or verify.stdout or "").strip()
        return (f"signed, but the signature does not verify:\n  {detail}\n"
                "  A signature that does not verify is worse than none -- it "
                "looks deliberate.")
    print("  signature verified")
    return None


def have_pyinstaller() -> bool:
    probe = subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--version"],
        capture_output=True, text=True)
    return probe.returncode == 0


def zip_result(target: Path, dist: Path, onefile: bool) -> Path:
    """Zip the build for release -- one folder, or one file, as built."""
    archive = dist / f"{NAME}-{version()}-win64.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        if onefile:
            zf.write(target, target.name)
        else:
            for item in sorted(target.rglob("*")):
                if item.is_file():
                    zf.write(item, item.relative_to(target.parent))
    return archive


def size_of(target: Path) -> int:
    if target.is_file():
        return target.stat().st_size
    return sum(f.stat().st_size for f in target.rglob("*") if f.is_file())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--onefile", action="store_true",
                    help="one self-extracting exe; slower to start")
    ap.add_argument("--console", action="store_true",
                    help="attach a console window, so a crash leaves a traceback")
    ap.add_argument("--clean", action="store_true",
                    help="discard PyInstaller's cache and any previous output")
    ap.add_argument("--zip", action="store_true",
                    help="also produce a versioned zip beside the build")
    ap.add_argument("--dist", type=Path, default=ROOT / "dist",
                    help="where the finished build goes (default: ./dist)")
    ap.add_argument("--work", type=Path, default=None,
                    help="scratch directory (default: a temp dir, to keep "
                         "~1GB of intermediate files out of a synced folder)")
    # SPEC 16 / 16.1. Signing is a separate decision from building: a developer
    # build wants neither a certificate nor the SDK, and a release wants to
    # fail loudly if the signature does not take. Hence opt-in, and hence
    # `--sign` on its own is an error that names what is missing rather than a
    # silent no-op.
    sign_group = ap.add_argument_group("Authenticode signing (SPEC 16)")
    sign_group.add_argument("--sign", action="store_true",
                            help="sign the executable; needs --sign-sha1 or "
                                 "--sign-pfx, and the Windows SDK")
    sign_group.add_argument("--sign-sha1", metavar="THUMBPRINT",
                            help="certificate in the Windows store, by SHA1 "
                                 "thumbprint (preferred: the private key is "
                                 "never written to a file)")
    sign_group.add_argument("--sign-store", default="My", metavar="NAME",
                            help="store to look in for --sign-sha1 "
                                 "(default: My)")
    sign_group.add_argument("--sign-pfx", metavar="FILE",
                            help="PKCS#12 certificate file")
    sign_group.add_argument("--sign-password", metavar="PASSWORD",
                            help="password for --sign-pfx. Prefer the "
                                 "LOGWEAVE_SIGN_PASSWORD environment "
                                 "variable: an argument is visible in this "
                                 "machine's process list while it runs")
    sign_group.add_argument("--timestamp-url", default=TIMESTAMP_URL,
                            metavar="URL",
                            help=f"RFC 3161 timestamp authority (default: "
                                 f"{TIMESTAMP_URL})")
    args = ap.parse_args(argv)

    if not ENTRY.exists():
        print(f"missing entry point: {ENTRY}", file=sys.stderr)
        return 1
    if not have_pyinstaller():
        print("PyInstaller is not installed in this interpreter.\n"
              f"  {sys.executable} -m pip install pyinstaller", file=sys.stderr)
        return 1

    dist = args.dist.resolve()
    work = (args.work.resolve() if args.work
            else Path(tempfile.gettempdir()) / f"{NAME}-build")
    work.mkdir(parents=True, exist_ok=True)

    target = dist / f"{NAME}.exe" if args.onefile else dist / NAME
    # PyInstaller builds here, never into `dist` -- see the module docstring.
    stage = work / "staged"
    staged = stage / f"{NAME}.exe" if args.onefile else stage / NAME
    problem = remove_output(stage)
    if problem:
        print(problem, file=sys.stderr)
        return 1

    # SPEC 16.1, before PyInstaller runs: the manifest has to exist as package
    # data at analysis time, or `--add-data` has nothing to collect.
    licence_files, licence_warning = stage_licences(ROOT, version())
    if licence_warning and "SPEC 16.1 requires" in licence_warning:
        print(licence_warning, file=sys.stderr)
        return 1

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name", NAME,
        "--noconfirm",
        "--onefile" if args.onefile else "--onedir",
        "--console" if args.console else "--windowed",
        "--noupx",
        "--distpath", str(stage),
        "--workpath", str(work),
        "--specpath", str(work),
        # The package is imported by name from the entry shim, so the repo root
        # has to be importable at analysis time whether or not it is installed.
        "--paths", str(ROOT / "src"),
        "--version-file", str(version_resource(work / "version_info.txt")),
    ]
    if args.clean:
        cmd.append("--clean")
    icon = ROOT / "src" / "logweave" / "ui" / f"{NAME.lower()}.ico"
    if icon.exists():
        # Both, because they are different icons to Windows. `--icon` writes
        # the resource Explorer draws on the exe; `--add-data` puts the file
        # back where `ui.app` expects to find it, for the title bar and
        # alt-tab icon that Qt paints itself and does not take from the
        # executable. Omit the second and the frozen window is the only one
        # without an icon.
        cmd += ["--icon", str(icon),
                "--add-data", f"{icon}{os.pathsep}logweave/ui"]
    for item in licence_files:
        # Beside the binary, not buried in `logweave/licenses/` -- the LGPL
        # text has to be something the recipient of a zip can find, and
        # `logweave.licensing` looks in both places.
        cmd += ["--add-data", f"{item}{os.pathsep}logweave/licenses"]
    for module in EXCLUDE_QT + EXCLUDE_OTHER:
        cmd += ["--exclude-module", module]
    cmd.append(str(ENTRY))

    print(f"building {NAME} {version()} "
          f"({'onefile' if args.onefile else 'onedir'}) -> {target}")
    # Qt's own import machinery reads these; a stale value in the developer's
    # environment would be baked into the analysis.
    env = {k: v for k, v in os.environ.items()
           if k not in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH")}
    result = subprocess.run(cmd, cwd=ROOT, env=env)
    if result.returncode != 0:
        return result.returncode
    if not staged.exists():
        print(f"PyInstaller reported success but {staged} is missing",
              file=sys.stderr)
        return 1
    if not args.onefile:
        saved = prune_binaries(staged)
        if saved:
            print(f"pruned {saved / 1e6:.0f} MB of Qt libraries "
                  "nothing here loads")

    problem = publish(staged, target)
    if problem:
        print(problem, file=sys.stderr)
        return 1

    # The licence texts again, this time as plain files at the top of the
    # build. The copies inside the bundle are what About reads; these are what
    # someone who unzips it reads, and LGPL compliance is about the second
    # person.
    if not args.onefile:
        for item in licence_files:
            shutil.copy2(item, target / Path(item).name)
        for extra in ("LICENSE", "NOTICE"):
            if (ROOT / extra).is_file():
                shutil.copy2(ROOT / extra, target / extra)

    if args.sign:
        problem = sign(target, args)
        if problem:
            print(f"\nsigning failed:\n  {problem}", file=sys.stderr)
            return 1

    print(f"\nbuilt {target}  ({size_of(target) / 1e6:.0f} MB)")
    if not args.onefile:
        print(f"      {target / (NAME + '.exe')}")
    if args.zip:
        archive = zip_result(target, dist, args.onefile)
        print(f"zipped {archive}  ({archive.stat().st_size / 1e6:.0f} MB)")
    if not args.sign:
        print("NOT SIGNED. SmartScreen will warn about this build; pass "
              "--sign with a certificate to sign it (SPEC 16).")
    if licence_warning:
        print("licence manifest: " + licence_warning, file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

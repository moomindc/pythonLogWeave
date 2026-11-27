"""
About -- version, credit, and the licence texts SPEC 16.1 requires in it.

## Why this is a dialog with tabs and not a label

An About box is usually decoration. This one is a compliance artefact: 16.1
requires Qt's LGPL text to be *in About*, not merely in the zip, and the LGPL
plus the GPL it incorporates run to 840 lines. So the licences get a monospaced
read-only view with a scrollbar, and the part a person actually opened About
for -- what version is this, and what is it -- stays a short page in front.

Three tabs, in the order someone needs them: **About** (version, what it is,
the build it came from), **Credits** (logmerger, whose timestamp catalogue
SPEC 4.1 adopts, and whose MIT licence makes that attribution a condition
rather than a courtesy), and **Licences** (which Qt is loaded and under what
terms, the generated third-party manifest, and the full licence texts).

## Why one licence tab and one About entry

Both were duplicates by the time they were looked at. `QApplication.aboutQt`
was a second Help entry answering the first one's question, and a separate
Qt tab appended the LGPL and the GPL that the manifest already ends with --
about 1,700 lines of licence printed twice, with nothing to say which copy
was the one that counted. So: one About, one licence page, and the facts Qt's
own box carried restated at the top of it (`qt_about_text`). Nothing in 16.1
asks for Qt's box or for a tab of its own; it asks for Qt's terms *in About*,
and they are here, once.

## Where the text comes from

Nothing here is written into the dialog. `logweave.licensing` owns the
licence data and this is a view on it, which is what keeps About and the
shipped `THIRD-PARTY-LICENSES.txt` from drifting apart -- they are one string
rendered twice. A frozen build has the manifest generated into it at build
time; a source checkout has not, so the dialog generates one live. That
difference is visible to the reader rather than hidden, because a manifest
generated from a developer's venv is not a statement about anybody's release.
"""

from __future__ import annotations

import platform
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__, licensing

ICON = Path(__file__).with_name("logweave.ico")


def frozen() -> bool:
    """Whether this is running from the packaged exe rather than a checkout."""
    return getattr(sys, "frozen", False)


def build_description() -> str:
    """
    One line naming what this build is, for the version page.

    Worth showing because almost every bug report that starts "it does not
    start" is answered by it: a one-folder build, a one-file build and a source
    checkout fail differently and are told apart here rather than by asking.
    """
    if not frozen():
        return "source checkout"
    # PyInstaller sets `_MEIPASS` to the bundle root in both modes; in
    # one-folder it is `_internal/` beside the exe, in one-file a temp
    # directory it unpacked into, which is the distinction that matters for a
    # slow start.
    bundle = Path(getattr(sys, "_MEIPASS", ""))
    exe = Path(sys.executable).resolve().parent
    try:
        onefile = bundle.resolve().parent != exe
    except OSError:                                      # pragma: no cover
        onefile = False
    return "packaged, one file" if onefile else "packaged, one folder"


def _reader(text: str) -> QPlainTextEdit:
    """A read-only monospaced view of a long text."""
    view = QPlainTextEdit()
    view.setPlainText(text)
    view.setReadOnly(True)
    view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    font = QFont("Consolas")
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(9)
    view.setFont(font)
    return view


def third_party_text() -> str:
    """
    The shipped manifest, or one generated now, labelled as which.

    A release carries the manifest that was generated from the dependency set
    it was built against. A checkout has none, and generating one on the spot
    describes only this machine -- so it says so, rather than presenting a
    developer's venv as the release's terms.
    """
    shipped = licensing.shipped_manifest()
    if shipped:
        return shipped
    note = (
        "NOTE: this is not a shipped manifest.\n"
        "\n"
        "This copy of LogWeave is a source checkout or an editable install,\n"
        "which carries no generated manifest, so the list below was resolved\n"
        "from THIS environment just now. A release bundle carries the manifest\n"
        "generated at its own build time (SPEC 16.1); that is the one that\n"
        "describes what was distributed.\n"
        + "=" * 78 + "\n\n"
    )
    try:
        return note + licensing.manifest()
    except Exception as exc:                             # pragma: no cover
        return note + f"The manifest could not be generated: {exc!r}\n"


def qt_versions() -> tuple[str, str]:
    """
    The PySide6 and Qt this process is actually running on, or `("", "")`.

    Read from the running modules rather than from metadata, because the number
    that matters to someone exercising their LGPL right to relink is the one
    loaded here, not the one a wheel declared. Guarded: a dialog that cannot
    say which Qt it is on is still worth opening.
    """
    try:
        from PySide6 import __version__ as pyside_version
        from PySide6.QtCore import qVersion
        return pyside_version, qVersion()
    except Exception:                                    # pragma: no cover
        return "", ""


def qt_version_line() -> str:
    """Both versions on one line, for the version block."""
    pyside, qt = qt_versions()
    if not pyside:                                       # pragma: no cover
        return "PySide6 (version unavailable)"
    return f"PySide6 {pyside} / Qt {qt}"


def qt_about_text() -> str:
    """
    What Qt's own About Qt box said, in the tab that replaced it.

    `QApplication.aboutQt` was a second Help entry answering the same question
    as the first. Removing it is only safe if nothing it stated is lost, so its
    substance is restated here: which Qt is loaded, that Qt is a third-party
    toolkit under its own terms rather than part of LogWeave, which licence of
    Qt's this build takes, and where Qt's own account of that is.

    Written here rather than quoted from Qt, because a quotation of a
    translated string this code cannot read is a copy that goes stale silently.
    The facts are checkable against the two licence texts printed underneath.
    """
    pyside, qt = qt_versions()
    running = (f"This program uses Qt version {qt}, through PySide6 "
               f"(Qt for Python) {pyside}.\n"
               if pyside else
               "This program uses Qt, through PySide6 (Qt for Python). The "
               "versions in use could not be read.\n")
    return (
        running +
        "\n"
        "Qt is a cross-platform application framework developed by The Qt\n"
        "Company Ltd and the Qt Project contributors. It is not part of\n"
        "LogWeave: it is a third-party library, used here under its own\n"
        "licence and carrying its own copyright.\n"
        "\n"
        "Qt is offered under a commercial licence from The Qt Company and\n"
        "under open-source licences. LogWeave takes the GNU Lesser General\n"
        "Public License v3, whose full text -- and the GPL v3 it incorporates\n"
        "-- are printed below, and what that commits this build to is set out\n"
        "next. Qt's own account of its licensing is at https://qt.io/licensing\n"
        "and the project's at https://qt.io.\n"
    )


RULE = "=" * 78

REQUIRED_TEXTS = ("LGPL-3.0.txt", "GPL-3.0.txt")
"""
The two texts SPEC 16.1 requires About to carry. The LGPL is written as
additional permissions on top of the GPL and incorporates it by reference, so
the LGPL alone is half a licence.
"""


def licences_text() -> str:
    """
    One page for everything LogWeave ships that is not LogWeave.

    **This used to be two tabs and the second was mostly a copy of the first.**
    `licensing.manifest` already ends with the LGPL and the GPL in full -- it
    is the file that ships beside the binary, and those texts are the point of
    it -- so a separate Qt tab appending them again put about 1,700 duplicated
    lines in the dialog and left a reader to work out which copy was
    authoritative. They are one document: Qt, then everything else, then the
    texts.

    Qt leads because it is the only dependency whose terms constrain how
    LogWeave may be *packaged*; the rest are permissive and need attribution,
    which the manifest gives them. The runtime statement -- which Qt is
    actually loaded -- comes from this layer, because `licensing` is Qt-free
    and must stay that way (SPEC 1).

    **The tail guard is the compliance bit.** `licensing.manifest` omits a
    licence text it cannot find, silently, which is exactly how a build that
    lost `--add-data` would present a tab that looks complete. So each
    required text is checked for by *its own content* and appended if the page
    does not already carry it -- or, if the vendored file is gone, replaced by
    a statement that the build is wrong.

    By content and not by headline, because a dependency may ship a copy of
    the GPL inside its own terms -- one here does, through the GCC runtime
    exception -- and a page that found that copy would report a licence it had
    not actually included.
    """
    parts = [
        RULE,
        "Third-party licences -- Qt, and everything else LogWeave ships",
        RULE,
        "",
        "Qt first, because it is the only one whose terms constrain how this",
        "application may be packaged. Then the generated manifest: every other",
        "dependency, what it is licensed under, and its own text. The full",
        "licence texts are at the end.",
        "",
        qt_about_text(),
        third_party_text(),
    ]
    for name in REQUIRED_TEXTS:
        body = licensing.bundled(name).strip()
        if body and body in "\n".join(parts):
            continue                      # the manifest already printed it
        parts += [RULE, name, RULE, ""]
        parts.append(body or f"{name} is not present in this build. It should "
                             "be -- see SPEC 16.1.")
        parts.append("")
    return "\n".join(parts)


def credits_text() -> str:
    """
    The attributions LogWeave owes, with the reason attached.

    `NOTICE` is the file of record and is read when it is there; the fallback
    is not a copy of it but a pointer to it, because two copies of an
    attribution drift and the drifting one is the one that gets read.
    """
    # The collected copy first: in a frozen build it is the only one reachable.
    collected = licensing.bundled("NOTICE")
    if collected.strip():
        return collected
    repo = Path(licensing.__file__).resolve().parent.parent / "NOTICE"
    if repo.is_file():
        try:
            return repo.read_text(encoding="utf-8", errors="replace")
        except OSError:                                  # pragma: no cover
            pass
    return (
        "LogWeave's timestamp-format catalogue (SPEC 4.1) is adopted from\n"
        "`logmerger` by Paul McGuire, used under its MIT licence:\n"
        "\n"
        "    https://github.com/ptmcg/logmerger\n"
        "\n"
        "The full text is in the NOTICE file distributed with LogWeave, and\n"
        "in the third-party manifest on the next tab."
    )


class AboutDialog(QDialog):
    """
    About LogWeave.

    Takes nothing and touches no session: it is a view on package metadata and
    files, so it can be opened from anywhere and tested without a window.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("About LogWeave")
        self.setModal(True)
        self.resize(760, 560)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._about_page(), "&About")
        self.tabs.addTab(_reader(credits_text()), "&Credits")
        # "&&" is a literal ampersand in a Qt label; the mnemonic is the L.
        self.tabs.addTab(_reader(licences_text()), "&Licences: third-party && Qt")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(buttons)

    def _about_page(self) -> QWidget:
        page = QWidget()
        rows = QVBoxLayout(page)
        rows.setContentsMargins(18, 18, 18, 18)
        rows.setSpacing(10)

        head = QHBoxLayout()
        if ICON.exists():
            badge = QLabel()
            badge.setPixmap(QIcon(str(ICON)).pixmap(64, 64))
            head.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            head.addSpacing(14)

        title = QLabel(
            f"<h2 style='margin:0'>LogWeave {__version__}</h2>"
            "<p style='margin:4px 0 0 0'>Merge many log files into one "
            "time-ordered, live-following, syntax-highlighted view.</p>")
        title.setWordWrap(True)
        head.addWidget(title, 1)
        rows.addLayout(head)

        rows.addWidget(self._facts())
        rows.addStretch(1)

        small = QLabel(
            "LogWeave is MIT licensed. It uses Qt under the LGPL v3 \u2014 the "
            "<b>Licences</b> tab has the terms, how Qt is used here, and "
            "everything else LogWeave ships.")
        small.setWordWrap(True)
        small.setTextFormat(Qt.TextFormat.RichText)
        rows.addWidget(small)
        return page

    def _facts(self) -> QLabel:
        """
        The version block. Copyable, because it exists to be pasted into a bug
        report -- a version string you have to retype by hand gets retyped
        wrong.
        """
        facts = [
            ("Version", __version__),
            ("Build", build_description()),
            ("Qt", qt_version_line()),
            ("Python", f"{platform.python_version()} "
                       f"({platform.python_implementation()})"),
            ("System", f"{platform.system()} {platform.release()}"),
        ]
        body = "<br>".join(
            f"<b>{label}</b>&nbsp;&nbsp;{value}" for label, value in facts)
        out = QLabel(body)
        out.setTextFormat(Qt.TextFormat.RichText)
        out.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        return out

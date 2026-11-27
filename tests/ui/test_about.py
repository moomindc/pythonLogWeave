"""
About -- the dialog SPEC 16.1 requires, and what has to be reachable in it.

The compliance assertions are the reason this file exists. 16.1 does not ask
for an About box as a courtesy; it requires Qt's LGPL text to be reachable
*in About*, which makes "the Qt tab contains the licence" a release condition
rather than a nicety. A refactor that moved the text out, or a build that
dropped the files, would leave a dialog that still opens and still looks right.
"""

from __future__ import annotations

import platform

import pytest

pytest.importorskip("PySide6", reason="GUI layer; the engine job installs no Qt")

from PySide6.QtWidgets import QApplication, QPlainTextEdit  # noqa: E402

from logweave import __version__, licensing  # noqa: E402
from logweave.ui import aboutdialog  # noqa: E402


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    yield existing or QApplication([])


@pytest.fixture
def about(app):
    dialog = aboutdialog.AboutDialog()
    yield dialog
    dialog.deleteLater()


def tab_text(dialog, label: str) -> str:
    """The text of the tab whose label contains `label`, ampersands aside."""
    for i in range(dialog.tabs.count()):
        if label.lower() in dialog.tabs.tabText(i).replace("&", "").lower():
            page = dialog.tabs.widget(i)
            assert isinstance(page, QPlainTextEdit), f"{label} is not a reader"
            return page.toPlainText()
    raise AssertionError(f"no tab matching {label!r}: "
                         f"{[dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]}")


# ---------------------------------------------------------------------------
# SPEC 16.1
# ---------------------------------------------------------------------------

def test_the_qt_tab_carries_the_full_lgpl_text(about):
    """
    The requirement, stated as a test. Not a link to it, not a summary of it --
    16.1 says the licence text is included in About, and a user who cannot read
    the terms there cannot exercise the rights the LGPL gives them.
    """
    text = tab_text(about, "Qt")
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in text
    assert "Version 3, 29 June 2007" in text
    # The LGPL incorporates the GPL by reference, so half of it is in the
    # other document.
    assert "GNU GENERAL PUBLIC LICENSE" in text


def test_the_qt_tab_says_how_qt_is_used(about):
    """
    Unmodified, dynamic, replaceable -- the three undertakings that make the
    bundle compliant. They are a claim about packaging, so they belong where a
    user can check them against what they received.
    """
    text = tab_text(about, "Qt")
    for word in ("UNMODIFIED", "DYNAMICALLY", "REPLACEABLE"):
        assert word in text


def test_the_qt_tab_carries_what_qt_s_own_about_box_said(about):
    """
    `QApplication.aboutQt` is not offered any more, so this tab has to answer
    what it answered.

    Four things, and a reader who cannot get all four is worse off than before
    the two Help entries were merged: which Qt is loaded -- the version someone
    relinking has to match -- that Qt is a third party's work and not part of
    LogWeave, that it is available commercially as well as openly, and where
    The Qt Company's own account of that is.
    """
    text = tab_text(about, "Qt")
    _, qt = aboutdialog.qt_versions()
    assert qt and qt in text
    assert "third-party library" in text
    assert "commercial licence" in text
    assert "qt.io/licensing" in text


def test_the_third_party_tab_lists_every_shipped_dependency(about):
    text = tab_text(about, "third-party")
    for pkg in licensing.resolve():
        if pkg.missing:
            continue
        assert pkg.name in text, f"{pkg.name} is missing from About"


def test_the_credits_tab_attributes_logmerger(about):
    """
    SPEC 4.1 adopts logmerger's timestamp catalogue wholesale, and its MIT
    licence makes the attribution a condition rather than a courtesy.
    """
    text = tab_text(about, "credits")
    assert "logmerger" in text
    assert "McGuire" in text


def test_a_build_without_the_licence_files_says_so_instead_of_looking_fine(
        monkeypatch, app):
    """
    The failure this guards is silent: a build that forgot `--add-data` shows
    an About box with no licence in it, which reads as "there is nothing to
    say" rather than "this build is not compliant".

    It guards the *manifest* path too, now that the manifest is what the tab
    is built from. `licensing.manifest` drops a licence text it cannot find
    without a word -- the file it writes is the one that ships, and a line
    saying a text is missing would be noise in a correct build -- so the
    dialog is where the absence has to be noticed.
    """
    monkeypatch.setattr(licensing, "bundled", lambda name: "")
    text = aboutdialog.licences_text()
    assert "not present in this build" in text
    assert "16.1" in text
    for name in ("LGPL-3.0.txt", "GPL-3.0.txt"):
        assert name in text, f"{name} goes missing without saying so"


# ---------------------------------------------------------------------------
# the version page
# ---------------------------------------------------------------------------

def test_the_first_tab_is_the_version_and_not_a_wall_of_licence(about):
    """
    What someone opened About for. The licences are a requirement; the version
    is the question.
    """
    assert about.tabs.currentIndex() == 0
    assert "about" in about.tabs.tabText(0).replace("&", "").lower()


def test_the_version_shown_is_the_package_version(about):
    """
    Read off the page rather than from the dialog's own idea of it, so that a
    heading hard-coded to last release's number fails here.
    """
    from PySide6.QtWidgets import QLabel

    page = about.tabs.widget(0)
    shown = " ".join(label.text() for label in page.findChildren(QLabel))
    assert __version__ in shown
    assert "LogWeave" in shown


def test_the_version_page_names_the_qt_and_python_it_is_running_on(about):
    """
    The other half of what a bug report needs: "it crashes on startup" against
    PySide6 6.12 and against 6.10 are different reports.
    """
    from PySide6.QtWidgets import QLabel

    page = about.tabs.widget(0)
    shown = " ".join(label.text() for label in page.findChildren(QLabel))
    assert "Qt" in shown
    assert "Python" in shown
    assert platform.python_version() in shown


def test_the_version_block_can_be_selected_so_it_can_be_pasted(about):
    """
    It exists to go into a bug report. A version you have to retype gets
    retyped wrong, and then the report is about the wrong build.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel

    page = about.tabs.widget(0)
    selectable = [
        label for label in page.findChildren(QLabel)
        if label.textInteractionFlags()
        & Qt.TextInteractionFlag.TextSelectableByMouse]
    assert selectable, "nothing on the version page can be selected"
    assert any(__version__ in label.text() for label in selectable)


def test_the_build_is_named_as_a_checkout_when_it_is_one():
    """
    Told apart because the three layouts fail differently, and almost every
    "it will not start" report is answered by which one it was.
    """
    assert aboutdialog.build_description() == "source checkout"
    assert not aboutdialog.frozen()


def test_a_frozen_one_folder_build_is_named_as_such(monkeypatch, tmp_path):
    exe = tmp_path / "LogWeave.exe"
    exe.write_bytes(b"")
    internal = tmp_path / "_internal"
    internal.mkdir()
    monkeypatch.setattr(aboutdialog.sys, "frozen", True, raising=False)
    monkeypatch.setattr(aboutdialog.sys, "executable", str(exe))
    monkeypatch.setattr(aboutdialog.sys, "_MEIPASS", str(internal),
                        raising=False)
    assert aboutdialog.build_description() == "packaged, one folder"


def test_a_frozen_one_file_build_is_named_as_such(monkeypatch, tmp_path):
    """
    The distinction that matters for a slow start: one-file unpacks ~100MB of
    Qt into temp on every launch, which is the thing NFR-12 is about.
    """
    exe = tmp_path / "dist" / "LogWeave.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    unpacked = tmp_path / "temp" / "_MEI12345"
    unpacked.mkdir(parents=True)
    monkeypatch.setattr(aboutdialog.sys, "frozen", True, raising=False)
    monkeypatch.setattr(aboutdialog.sys, "executable", str(exe))
    monkeypatch.setattr(aboutdialog.sys, "_MEIPASS", str(unpacked),
                        raising=False)
    assert aboutdialog.build_description() == "packaged, one file"


def test_a_checkout_labels_its_live_manifest_as_not_a_release(monkeypatch):
    """
    A manifest generated from a developer's venv is not a statement about
    anybody's release, and presenting it as one is how a wrong licence list
    gets quoted back at you.
    """
    monkeypatch.setattr(licensing, "shipped_manifest", lambda: "")
    text = aboutdialog.third_party_text()
    assert "not a shipped manifest" in text


def test_a_shipped_manifest_is_shown_as_it_was_built(monkeypatch):
    monkeypatch.setattr(licensing, "shipped_manifest",
                        lambda: "MANIFEST AS BUILT\n")
    text = aboutdialog.third_party_text()
    assert text == "MANIFEST AS BUILT\n"
    assert "not a shipped manifest" not in text


def test_the_licences_are_one_tab_and_the_texts_appear_once(about):
    """
    The Qt tab used to append the LGPL and the GPL that the manifest already
    ends with: about 1,700 duplicated lines, and two copies of a licence with
    nothing to say which one governed.

    Counted rather than eyeballed, because the duplication was invisible --
    both tabs looked right on their own, and the dialog only looked long.
    """
    labels = [about.tabs.tabText(i).replace("&", "")
              for i in range(about.tabs.count())]
    assert len(labels) == 3, labels
    licence_tabs = [x for x in labels if "licence" in x.lower()]
    assert len(licence_tabs) == 1, labels

    text = tab_text(about, "licences")
    manifest = aboutdialog.third_party_text()
    for headline in ("GNU LESSER GENERAL PUBLIC LICENSE",
                     "GNU GENERAL PUBLIC LICENSE"):
        # Equal, not one: a dependency may carry its own copy of the GPL --
        # one does, through the GCC runtime exception -- and that copy is the
        # manifest's business. What is pinned is that the dialog adds none.
        assert text.count(headline) == manifest.count(headline), headline
        assert text.count(headline) >= 1, f"{headline} is not in About at all"


def test_the_licence_tab_leads_with_qt_and_then_lists_the_rest(about):
    """
    Order is the argument for merging them: Qt is the only dependency whose
    terms constrain how LogWeave may be *packaged*, so it is what a reader
    checking compliance came for, and the manifest is the long tail behind it.
    """
    text = tab_text(about, "licences")
    qt_at = text.index("This program uses Qt version")
    deps_at = text.index("Resolved dependency set")
    lgpl_at = text.index("GNU LESSER GENERAL PUBLIC LICENSE")
    assert qt_at < deps_at < lgpl_at

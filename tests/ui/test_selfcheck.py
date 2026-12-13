"""`LogWeave --selfcheck`, the smoke test packaging/build.ps1 runs on every build."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6", reason="GUI layer; the engine job installs no Qt")

from PySide6.QtWidgets import QApplication  # noqa: E402

from logweave.index import sidecar  # noqa: E402
from logweave.source import poller  # noqa: E402
from logweave.ui import app as app_module  # noqa: E402
from logweave.ui import selfcheck, settings  # noqa: E402


@pytest.fixture(scope="module")
def app():
    existing = QApplication.instance()
    yield existing or QApplication([])


@pytest.fixture(autouse=True)
def keep_the_shared_poller(monkeypatch):
    # The real call would stop the poller the rest of the suite shares.
    monkeypatch.setattr(poller, "shutdown_default", lambda: None)


def test_selfcheck_passes_from_a_checkout(app, capsys):
    assert selfcheck.run() == 0
    assert "self-check OK" in capsys.readouterr().out


def test_selfcheck_puts_settings_and_cache_back(app):
    # isolated_settings (conftest) has already swapped `store`; whatever is
    # there before must be there after, or the check would leak into the run.
    before = settings.store, sidecar.cache_root
    selfcheck.run()
    assert (settings.store, sidecar.cache_root) == before


def test_main_hands_the_flag_to_the_selfcheck(monkeypatch):
    monkeypatch.setattr(selfcheck, "run", lambda: 42)
    assert app_module.main(["LogWeave.exe", "--selfcheck"]) == 42

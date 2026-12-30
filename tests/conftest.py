"""pytest configuration: load the plugins of the dev-conventions bundle from tools/.

pytest_progress prints a progress bar instead of pytest's dots and lists the
slowest tests and modules (PYTEST_PROGRESS=0 switches it off). bundle_tests
skips the tests of the files copied unchanged from the bundle while
tools/bundle.sha256 still matches (CHECK_BUNDLE_TESTS=1 runs them anyway).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
pytest_plugins = ["pytest_progress", "bundle_tests"]

import pytest  # noqa: E402  pylint: disable=wrong-import-position  # after the path of the plugins


@pytest.fixture(autouse=True)
def no_real_compositor(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reaches the compositor of a running desktop session.

    A test that needs a compositor starts a simulated one and sets the name of its socket
    itself; that happens after this fixture and wins.

    Args:
        monkeypatch: pytest fixture to change the environment.
    """
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-not-for-tests")


@pytest.fixture(autouse=True)
def no_real_default_programs(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test asks the desktop of the developer which program opens a file type.

    A test of that question takes the real function from the module before this fixture
    replaces it, and gives it an invented ``xdg-mime``.

    Args:
        monkeypatch: pytest fixture to replace the function.
    """
    import importlib  # pylint: disable=import-outside-toplevel  # the program is imported by the tests
    cli = importlib.import_module("session_snap.cli")
    monkeypatch.setattr(cli, "default_desktop_id", lambda mime: "")

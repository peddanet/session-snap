"""Tests of the Alt-Tab order when several windows belong to one program and when windows
outside the snapshot are open (src/session_snap/cli.py).

The compositor is the simulated one of test_session_snap; no real window is listed or
activated.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from test_session_snap import FakeCosmic

from session_snap import cli

TERM = "xterm"


def _terminal(title: str | None = None, order: int | None = None) -> dict:
    entry: dict = {"category": "rest", "program": "xterm", "files": [],
                   "cmd": ["/usr/bin/xterm"]}
    if title is not None:
        entry["order_title"] = title
    if order is not None:
        entry["order"] = order
    return entry


def _video(name: str, order: int | None = None) -> dict:
    entry: dict = {"category": cli.CAT_VLC, "program": "vlc", "files": ["/v/" + name],
                   "cmd": ["/usr/bin/vlc", "/v/" + name]}
    if order is not None:
        entry["order"] = order
    return entry


def test_windows_of_one_program_are_told_apart_by_the_recorded_title() -> None:
    """Two terminals: each entry gets the window whose title was recorded, whatever the
    order of the windows; a file is still matched by its name."""
    entries = [_terminal("build"), _terminal("notes"), _video("a.mp4")]
    windows = [(TERM, "notes"), ("vlc", "a.mp4 - VLC media player"), (TERM, "build")]
    assert cli._match_windows(entries, windows) == {2: 1, 0: 2, 1: 0}  # pylint: disable=protected-access


def test_snapshot_without_titles_is_matched_as_before() -> None:
    """Entries of an older snapshot carry no title: the first free window of the program."""
    entries = [_terminal(), _terminal()]
    windows = [(TERM, "notes"), (TERM, "build")]
    assert cli._match_windows(entries, windows) == {0: 0, 1: 1}  # pylint: disable=protected-access


def test_a_title_that_is_gone_takes_the_window_that_is_left() -> None:
    """The window with the recorded title is reserved first; an entry whose title no window
    carries any more gets the remaining window of its program."""
    entries = [_terminal("old folder"), _terminal("notes")]
    windows = [(TERM, "notes"), (TERM, "new folder")]
    assert cli._match_windows(entries, windows) == {1: 0, 0: 1}  # pylint: disable=protected-access


def test_save_records_the_title_of_windows_without_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """save stores the title next to the position for programs without files only.

    Args:
        monkeypatch: pytest fixture to switch the watcher off.
    """
    monkeypatch.setattr(cli, "watcher_alive", lambda: False)
    entries = [_terminal(), _video("a.mp4"), _terminal()]
    windows = [(TERM, "build", False), ("vlc", "a.mp4 - VLC media player", False),
               (TERM, "notes", True)]
    assert cli.assign_order(entries, windows) == "creation"
    assert [e.get("order_title") for e in entries] == ["build", None, "notes"]
    assert [e["order"] for e in entries] == [0, 1, 2]


def test_windows_outside_the_snapshot() -> None:
    """Only entries with a recorded position take a window; the rest is outside."""
    before = [("firefox", "Home page"), (TERM, "notes"), (TERM, "build"), ("eog", "x.png")]
    rest = [_terminal("build", 7), _terminal("gone")]
    assert cli.other_windows(rest, before) == [("firefox", "Home page"), (TERM, "notes"),
                                               ("eog", "x.png")]
    assert cli.other_windows([], before) == before


def test_windows_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a window list nothing; otherwise the order of current_order().

    Args:
        monkeypatch: pytest fixture to replace the window list.
    """
    monkeypatch.setattr(cli, "list_windows_states", lambda: None)
    assert cli.windows_in_order() == ([], "")
    monkeypatch.setattr(cli, "list_windows_states", lambda: [("a", "A", False), ("b", "B", True)])
    monkeypatch.setattr(cli, "watcher_alive", lambda: False)
    assert cli.windows_in_order() == ([("a", "A"), ("b", "B")], "creation")


def test_activate_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The windows are activated in the order given, each window once; a window that no
    longer exists is skipped; without the capability a clear error.

    Args:
        tmp_path: Temporary folder with the socket of the simulated compositor.
        monkeypatch: pytest fixture to point the program at that socket.
    """
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-fake")
    assert not cli.activate_windows([])
    srv = FakeCosmic(str(tmp_path / "wayland-fake"))
    try:
        for app, title in ((TERM, "notes"), ("firefox", "Home page"), (TERM, "notes")):
            srv.add_window(app, title)
        want = [("firefox", "Home page"), (TERM, "notes"), ("eog", "closed.png"), (TERM, "notes"),
                (TERM, "notes")]
        done = cli.activate_windows(want, pause=0)
    finally:
        srv.close()
    assert done == [("firefox", "Home page"), (TERM, "notes"), (TERM, "notes")]
    assert srv.activated == done
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-nocap")
    srv = FakeCosmic(str(tmp_path / "wayland-nocap"), caps=(1, 3))
    try:
        with pytest.raises(cli.WaylandError):
            cli.activate_windows([("firefox", "Home page")], pause=0)
    finally:
        srv.close()


def test_keep_others_in_front(monkeypatch: pytest.MonkeyPatch,
                              capsys: pytest.CaptureFixture) -> None:
    """Windows outside the snapshot are activated in their order when that order is the
    recorded one; with the order of creation or a refusing compositor a note, no change.

    Args:
        monkeypatch: pytest fixture to replace the activation.
        capsys: pytest fixture that captures the notes.
    """
    calls: list = []
    monkeypatch.setattr(cli, "activate_windows", lambda w: calls.append(list(w)) or list(w))
    before = [("firefox", "Home page"), (TERM, "build"), ("eog", "x.png")]
    rest = [_terminal("build", 2)]
    assert cli.keep_others_in_front(before, "watch", rest) == 2
    assert calls == [[("firefox", "Home page"), ("eog", "x.png")]]
    assert cli.keep_others_in_front([], "watch", rest) == 0
    assert cli.keep_others_in_front([(TERM, "build")], "watch", rest) == 0
    assert cli.keep_others_in_front(before, "creation", rest) == 0
    assert "stay behind" in capsys.readouterr().out and len(calls) == 1

    def refuse(_windows):
        raise cli.WaylandError("no compositor")

    monkeypatch.setattr(cli, "activate_windows", refuse)
    assert cli.keep_others_in_front(before, "watch", rest) == 0
    assert "no compositor" in capsys.readouterr().out


def test_restore_keeps_windows_outside_the_snapshot_in_front(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """restore notes the windows before it starts anything and brings those outside the
    snapshot back after arranging - for the recorded order only, also with nothing to start.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to replace the steps around the restore.
    """
    steps: list = []
    image = {"category": cli.CAT_IMG, "program": "eog", "cmd": ["eog", "/b/a.png"],
             "files": ["/b/a.png"], "pid": 1, "start": 1, "order": 0}
    open_terminal = dict(_terminal("build", 1), pid=2, start=2)
    cfg = dict(cli.load_config(), overlay="", browser_session=False)
    before = [("firefox", "Home page"), (TERM, "build")]
    running: set = {cli.signature(open_terminal)}
    monkeypatch.setattr(cli, "STATE_DIR", tmp_path)
    monkeypatch.setattr(cli, "pick_snapshot", lambda spec: tmp_path / "s.json")
    monkeypatch.setattr(cli, "_load_or_report", lambda path: {"entries": [image, open_terminal]})
    monkeypatch.setattr(cli, "running_signatures", lambda cfg: running)
    monkeypatch.setattr(cli, "load_programs", lambda: {})
    monkeypatch.setattr(cli, "apply_programs", lambda chosen, progs: (chosen, []))
    monkeypatch.setattr(cli, "ensure_watcher", lambda: False)
    monkeypatch.setattr(cli, "start_pause_new", lambda cfg, entries: 0)
    monkeypatch.setattr(cli, "start_preview", lambda cfg, e, order=None, status=None: False)
    monkeypatch.setattr(cli, "run_launches", lambda *a, **k: steps.append("launch") or 0)
    monkeypatch.setattr(cli, "windows_in_order", lambda: steps.append("windows") or (before, "watch"))
    monkeypatch.setattr(cli, "_apply_order", lambda e, t, d: steps.append("arrange"))
    monkeypatch.setattr(cli, "activate_windows", lambda w: steps.append(("front", list(w))) or w)
    assert cli.cmd_restore(cfg, "latest", True, False, order="saved") == 0
    assert steps == ["windows", "launch", "arrange", ("front", [("firefox", "Home page")])]
    steps.clear()
    assert cli.cmd_restore(cfg, "latest", True, False, order="keep") == 0
    assert steps == ["launch"]
    steps.clear()
    running.add(cli.signature(image))               # everything runs: nothing to start
    assert cli.cmd_restore(cfg, "latest", True, False, order="saved") == 0
    assert steps == ["windows", "arrange", ("front", [("firefox", "Home page")])]

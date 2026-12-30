"""Tests of the rule "a video recorded in VLC starts with the VLC the desktop has set"
(src/session_snap/cli.py).

No real ``xdg-mime`` and no installed application is used: the answers of the desktop and
the list of applications are invented.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from session_snap import cli

real_default_desktop_id = cli.default_desktop_id        # conftest replaces it for every test
APPS = [{"id": "vlc.desktop", "name": "VLC media player", "exec": "/usr/bin/vlc --started-from-file %U",
         "mimes": {"video/mp4"}, "wmclass": ""},
        {"id": "vlc_vlc.desktop", "name": "VLC media player", "exec": "/snap/bin/vlc --started-from-file %U",
         "mimes": {"video/mp4"}, "wmclass": ""},
        {"id": "mpv.desktop", "name": "mpv", "exec": "mpv --player-operation-mode=pseudo-gui -- %U",
         "mimes": {"video/mp4"}, "wmclass": ""}]


def _video(program: str, path: str = "/v/a.mp4", **more) -> dict:
    return dict({"category": cli.CAT_VLC, "program": program, "cmd": ["/usr/bin/" + program, path],
                 "files": [path]}, **more)


@pytest.fixture(name="desktop")
def fixture_desktop(monkeypatch: pytest.MonkeyPatch) -> list:
    """Invented applications and a default that the test can change.

    Args:
        monkeypatch: pytest fixture to replace the desktop.

    Returns:
        A list whose first item is the desktop-file ID that is the default.
    """
    current = ["vlc_vlc.desktop"]
    monkeypatch.setattr(cli, "desktop_apps", lambda include_hidden=False: APPS)
    monkeypatch.setattr(cli, "default_desktop_id", lambda mime: current[0])
    return current


def test_only_vlc_is_exchanged_for_the_vlc_of_the_desktop(desktop: list) -> None:
    """A video recorded in VLC starts with the VLC that is the default; videos in other
    players, images, other programs and an explicit program choice stay as they are; the
    start options of the player still apply.

    Args:
        desktop: The invented desktop.
    """
    others = [_video("mpv"), _video("celluloid"), _video("smplayer"), _video("cosmic-player"),
              _video("vlc", via="mpv.desktop"),
              {"category": cli.CAT_IMG, "program": "eog", "cmd": ["/usr/bin/eog", "/b/a.png"],
               "files": ["/b/a.png"]},
              {"category": cli.CAT_REST, "program": "vlc", "cmd": ["/usr/bin/vlc"], "files": []}]
    entries = [_video("vlc"), _video("vlc", "/v/b.mp4")] + others
    out, used = cli.follow_default_vlc(entries)
    assert out[0]["cmd"] == ["/snap/bin/vlc", "--started-from-file", "/v/a.mp4"]
    assert out[0]["via"] == "vlc_vlc.desktop" and used == {"vlc_vlc.desktop": 2}
    assert out[2:] == others
    paused = cli.apply_player_options(out, {"vlc": ["--start-paused"]})
    assert paused[1]["cmd"] == ["/snap/bin/vlc", "--start-paused", "--started-from-file", "/v/b.mp4"]
    desktop[0] = "vlc.desktop"                      # the recorded program itself: unchanged
    assert cli.follow_default_vlc(entries) == (entries, {})
    snap = _video("vlc")
    snap["cmd"][0] = "/snap/vlc/x1/usr/bin/vlc"     # recorded in the snap, default the package
    out, used = cli.follow_default_vlc([snap])
    assert out[0]["cmd"][0] == "/usr/bin/vlc" and used == {"vlc.desktop": 1}


def test_a_default_that_is_no_vlc_changes_nothing(desktop: list) -> None:
    """Another player as default, no default, or a default that is not installed: the
    recorded VLC starts.

    Args:
        desktop: The invented desktop.
    """
    entries = [_video("vlc")]
    for default in ("mpv.desktop", "", "gone.desktop"):
        desktop[0] = default
        assert cli.follow_default_vlc(entries) == (entries, {})
    assert cli.follow_default_vlc([]) == ([], {})


def test_restore_uses_the_rule_and_an_explicit_choice_wins(
        desktop: list, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture) -> None:
    """restore starts the VLC of the desktop and says so; with --video the chosen program
    starts.

    Args:
        desktop: The invented desktop.
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to replace the steps around the restore.
        capsys: pytest fixture that captures the output.
    """
    assert desktop[0] == "vlc_vlc.desktop"
    started: list = []
    vlc = dict(_video("vlc"), pid=1, start=1)
    cfg = dict(cli.load_config(), overlay="", browser_session=False, preview=0)
    monkeypatch.setattr(cli, "STATE_DIR", tmp_path)
    monkeypatch.setattr(cli, "pick_snapshot", lambda spec: tmp_path / "s.json")
    monkeypatch.setattr(cli, "_load_or_report", lambda path: {"entries": [vlc]})
    monkeypatch.setattr(cli, "running_signatures", lambda cfg: set())
    monkeypatch.setattr(cli, "load_programs", lambda: {})
    monkeypatch.setattr(cli, "ensure_watcher", lambda: False)
    monkeypatch.setattr(cli, "start_pause_new", lambda cfg, entries: 0)
    monkeypatch.setattr(cli, "start_preview", lambda cfg, e, order=None, status=None: False)
    monkeypatch.setattr(cli, "run_launches", lambda chosen, *a, **k: started.extend(chosen) or 0)
    assert cli.cmd_restore(cfg, "latest", True, False, order="keep") == 0
    assert started[-1]["cmd"][0] == "/snap/bin/vlc" and "--start-paused" in started[-1]["cmd"]
    assert "1 video(s) open with the VLC set on the desktop (vlc_vlc.desktop)" in capsys.readouterr().out
    assert cli.cmd_restore(cfg, "latest", True, False, {"video": "mpv.desktop"}, order="keep") == 0
    assert started[-1]["cmd"][0] == "mpv" and "VLC set on the desktop" not in capsys.readouterr().out


def test_questions_to_the_desktop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """default_desktop_id() and file_mime() ask xdg-mime; without the tool, with an error or
    an empty type they answer with nothing.

    Args:
        tmp_path: Temporary folder with an invented xdg-mime.
        monkeypatch: pytest fixture to change PATH.
    """
    ask = real_default_desktop_id
    tool = tmp_path / "xdg-mime"
    tool.write_text('#!/bin/sh\n[ "$2" = default ] && echo "player.desktop"\n'
                    '[ "$2" = filetype ] && echo "video/x-invented"\nexit 0\n', encoding="utf-8")
    tool.chmod(0o755)  # nosec B103 - test stub must be executable
    monkeypatch.setenv("PATH", str(tmp_path))
    assert ask("video/mp4") == "player.desktop" and ask("") == ""
    assert cli.file_mime("/v/a.mp4") == "video/mp4"                 # known from the name
    assert cli.file_mime("/v/a.unknownext") == "video/x-invented"
    with monkeypatch.context() as patch:
        def broken(*_args, **_kwargs):
            raise subprocess.TimeoutExpired("xdg-mime", 10)
        patch.setattr(cli.subprocess, "run", broken)
        assert ask("video/mp4") == "" and cli.file_mime("/v/a.unknownext") == ""
    tool.write_text("#!/bin/sh\nexit 4\n", encoding="utf-8")
    assert ask("video/mp4") == "" and cli.file_mime("/v/a.unknownext") == ""
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert ask("video/mp4") == "" and cli.file_mime("/v/a.unknownext") == ""

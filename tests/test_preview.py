"""Tests of the preview frames for restored paused videos (src/session_snap/preview.py).

The session D-Bus is never used: a fake ``gdbus`` (a Python script first on PATH) keeps the
state of invented VLC players in JSON files and records every call.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import pytest

from session_snap import preview

FAKE_GDBUS = r'''#!PYTHON
import json, os, sys, time
from pathlib import Path

base = Path(os.environ["FAKE_DBUS"])
players = base / "players"
with open(base / "calls.log", "a", encoding="utf-8") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\n")
a = sys.argv[1:]


def opt(flag):
    return a[a.index(flag) + 1]


def load(name):
    f = players / (name + ".json")
    return json.loads(f.read_text()) if f.is_file() else None


def save(name, st):
    tmp = players / (name + ".tmp" + str(os.getpid()))
    tmp.write_text(json.dumps(st))
    os.replace(tmp, players / (name + ".json"))   # readers never see a half-written file


if a[0] == "monitor":
    name = opt("--dest")
    if os.environ.get("FAKE_MONITOR_EXIT"):
        sys.exit(0)
    while (players / (name + ".json")).is_file():
        trigger = players / (name + ".play")
        if trigger.is_file():
            trigger.unlink()
            print("/org/mpris/MediaPlayer2: org.freedesktop.DBus.Properties.PropertiesChanged "
                  "('org.mpris.MediaPlayer2.Player', {'Volume': <1.0>}, @as [])")
            print("/org/mpris/MediaPlayer2: org.freedesktop.DBus.Properties.PropertiesChanged "
                  "('org.mpris.MediaPlayer2.Player', {'PlaybackStatus': <'Playing'>}, @as [])",
                  flush=True)
        time.sleep(0.05)
    sys.exit(0)

dest, method = opt("--dest"), opt("--method")
args = a[a.index(method) + 1:]
if method.endswith(os.environ.get("FAKE_FAIL", "-none-")):
    sys.exit("fake failure")
if method == "org.freedesktop.DBus.ListNames":
    names = ["org.freedesktop.DBus"] + sorted(p.stem for p in players.glob("*.json"))
    print("([" + ", ".join(repr(n) for n in names) + "],)")
    sys.exit(0)
def position(st):
    # like VLC: the position stays while the cache fills ("start_delay"), then it moves
    if st["status"] != "Playing":
        return st["position"]
    ran = time.time() - st["play_at"] - st.get("start_delay", 0.0)
    return st["position"] + 250_000 + int(ran * 1e6) if ran >= 0 else st["position"]


st = load(dest)
if st is None:
    sys.exit(f"Error: The name {dest} was not provided by any .service files")
if method == "org.freedesktop.DBus.Properties.Get":
    prop = args[1]
    if prop == "Metadata":
        q = '"' if "'" in st["url"] else "'"
        length = f", 'mpris:length': <int64 {st['length']}>" if st["length"] else ""
        print(f"(<{{'mpris:trackid': <objectpath '/org/videolan/vlc/playlist/3'>, "
              f"'xesam:url': <{q}{st['url']}{q}>{length}}}>,)")
    elif prop == "PlaybackStatus":
        print(f"(<'{st['status']}'>,)")
    elif prop == "Position":
        print(f"(<int64 {position(st)}>,)")
    elif prop == "Volume":
        print(f"(<{st['volume']}>,)")
elif method == "org.freedesktop.DBus.Properties.Set":
    st["volume"] = float(args[2].strip("<>"))
    st["volumes"].append(st["volume"])
elif method.endswith(".Seek"):
    st["position"] = max(0, st["position"] + int(args[0].split()[1]))
elif method.endswith(".Play"):
    st["status"] = "Playing"
    st["play_at"] = time.time()
    st["muted_play"] = st["volume"] == 0.0
elif method.endswith(".Pause"):
    st["position"] = position(st)
    st["status"] = "Paused"
save(dest, st)
print("()")
'''


@pytest.fixture(name="bus")
def fixture_bus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Fake session bus: a gdbus script first on PATH and a folder for the players.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.

    Returns:
        The folder of the fake bus.
    """
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gdbus = bindir / "gdbus"
    gdbus.write_text(FAKE_GDBUS.replace("PYTHON", os.path.realpath(os.sys.executable)),
                     encoding="utf-8")
    gdbus.chmod(0o755)  # nosec B103 - test stub must be executable
    (tmp_path / "bus" / "players").mkdir(parents=True)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DBUS", str(tmp_path / "bus"))
    return tmp_path / "bus"


def add_player(bus: Path, name: str, path: Path, **state) -> None:
    """Register an invented VLC on the fake bus.

    Args:
        bus: Folder of the fake bus.
        name: Bus name.
        path: File the player shows.
        **state: Overrides of the player state (status, position, length, volume).
    """
    st = {"url": path.as_uri(), "length": 20_000_000, "status": "Paused", "position": 0,
          "volume": 0.8, "volumes": []} | state
    tmp = bus / "players" / f"{name}.tmp"
    tmp.write_text(json.dumps(st))
    tmp.replace(bus / "players" / f"{name}.json")


def player_state(bus: Path, name: str) -> dict:
    """Current state of an invented VLC.

    Args:
        bus: Folder of the fake bus.
        name: Bus name.

    Returns:
        The state.
    """
    return json.loads((bus / "players" / f"{name}.json").read_text())


def wait_for(cond, timeout: float = 10.0) -> bool:
    """Wait until cond() is true.

    Args:
        cond (Callable[[], bool]): Function without arguments.
        timeout: Seconds.

    Returns:
        True if cond() became true in time.
    """
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_frame_then_start_on_first_play(bus: Path, tmp_path: Path) -> None:
    """Paused VLCs of the restored files get a muted frame from the middle; the first play
    jumps to the start; VLCs of other files or already playing ones are left alone.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
    """
    a, b = tmp_path / "a film's.mp4", tmp_path / "b.mkv"
    vlc = preview.VLC_PREFIX
    add_player(bus, vlc, a)
    add_player(bus, f"{vlc}.instance42", b)
    add_player(bus, f"{vlc}.instance7", tmp_path / "other.mp4")
    add_player(bus, f"{vlc}.instance8", b, status="Playing", position=5_000_000)
    run = threading.Thread(target=preview.run_preview,
                           args=([str(a), str(b)], 50, 0.01, 4, 5.0, 5.0, 0.2))
    run.start()
    assert wait_for(lambda: player_state(bus, f"{vlc}.instance42")["volumes"] == [0.0, 0.8])
    assert wait_for(lambda: player_state(bus, vlc)["volumes"] == [0.0, 0.8])
    for name in (vlc, f"{vlc}.instance42"):
        st = player_state(bus, name)
        assert 10_000_000 + preview.MOVED <= st["position"] < 11_000_000
        assert st["status"] == "Paused" and st["muted_play"]
    assert player_state(bus, f"{vlc}.instance7")["volumes"] == []
    assert player_state(bus, f"{vlc}.instance8")["position"] == 5_000_000
    (bus / "players" / f"{vlc}.play").touch()
    assert wait_for(lambda: player_state(bus, vlc)["position"] == 0)
    (bus / "players" / f"{vlc}.instance42.json").unlink()   # this VLC was closed
    run.join(timeout=15)
    assert not run.is_alive()


def test_nothing_to_do(bus: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Off, no files, no gdbus or no VLC on the bus: returns at once without a call.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.
    """
    assert preview.run_preview([], 50, 0.01, 2, 0.1) == 0
    assert preview.run_preview([str(tmp_path / "a.mp4")], 0, 0.01, 2, 0.1) == 0
    assert not (bus / "calls.log").exists()
    assert preview.run_preview([str(tmp_path / "a.mp4")], 50, 0.01, 2, 0.1) == 0
    assert "ListNames" in (bus / "calls.log").read_text()
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert preview.run_preview([str(tmp_path / "a.mp4")], 50, 0.01, 2, 0.1) == 0


def test_failed_steps_and_unknown_length(bus: Path, tmp_path: Path,
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """A VLC without length is skipped; a refused call counts as failed; a monitor that
    ends is dropped.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.
    """
    a = tmp_path / "a.mp4"
    add_player(bus, preview.VLC_PREFIX, a, length=0)
    assert preview.show_frame(preview.VLC_PREFIX, 0, 50, 0.01, 1.0) == preview.FAILED
    add_player(bus, preview.VLC_PREFIX, a)
    monkeypatch.setenv("FAKE_FAIL", ".Play")
    assert preview.show_frame(preview.VLC_PREFIX, 20_000_000, 50, 0.01, 1.0) == preview.FAILED
    monkeypatch.setenv("FAKE_FAIL", ".Pause")
    assert preview.show_frame(preview.VLC_PREFIX, 20_000_000, 50, 0.01, 1.0) == preview.FAILED
    monkeypatch.delenv("FAKE_FAIL")
    monkeypatch.setenv("FAKE_MONITOR_EXIT", "1")
    add_player(bus, preview.VLC_PREFIX, a)
    assert preview.run_preview([str(a)], 50, 0.01, 1, 2.0, 1.0, 0.2) == 0


def test_pause_only_after_vlc_plays(bus: Path, tmp_path: Path,
                                    caplog: pytest.LogCaptureFixture) -> None:
    """VLC fills its cache before it plays: the pause comes only after the position moved,
    and the time until then is logged.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
        caplog: pytest fixture that captures the log.
    """
    caplog.set_level("INFO", logger="session-snap")
    add_player(bus, preview.VLC_PREFIX, tmp_path / "a.mp4", start_delay=0.4)
    began = time.monotonic()
    assert preview.show_frame(preview.VLC_PREFIX, 20_000_000, 50, 0.01, 5.0) == preview.SHOWN
    assert time.monotonic() - began >= 0.4
    st = player_state(bus, preview.VLC_PREFIX)
    assert st["status"] == "Paused" and st["position"] >= 10_000_000 + preview.MOVED
    assert st["volumes"] == [0.0, 0.8]
    assert "plays after" in caplog.text


def test_vlc_that_does_not_play_in_time(bus: Path, tmp_path: Path,
                                        caplog: pytest.LogCaptureFixture) -> None:
    """A VLC that does not start to play within the timeout is paused, gets its volume back,
    is logged, and is still watched: its first play starts at the beginning.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
        caplog: pytest fixture that captures the log.
    """
    caplog.set_level("INFO", logger="session-snap")
    a = tmp_path / "a.mp4"
    vlc = preview.VLC_PREFIX
    add_player(bus, vlc, a, start_delay=99.0)
    assert preview.show_frame(vlc, 20_000_000, 50, 0.01, 0.3) == preview.NO_PLAYBACK
    st = player_state(bus, vlc)
    assert st["status"] == "Paused" and st["position"] == 10_000_000
    assert st["volumes"] == [0.0, 0.8]
    assert "did not start to play within" in caplog.text
    add_player(bus, vlc, a, start_delay=99.0)
    run = threading.Thread(target=preview.run_preview, args=([str(a)], 50, 0.01, 1, 5.0, 0.3, 0.2))
    run.start()
    assert wait_for(lambda: player_state(bus, vlc)["volumes"] == [0.0, 0.8])
    assert wait_for(lambda: "1 did not start to play" in caplog.text)
    (bus / "players" / f"{vlc}.play").touch()
    assert wait_for(lambda: player_state(bus, vlc)["position"] == 0)
    (bus / "players" / f"{vlc}.json").unlink()
    run.join(timeout=15)
    assert not run.is_alive()


def test_no_position_and_no_volume(bus: Path, tmp_path: Path,
                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """A VLC that answers no property is sought from the start, never seen playing, and
    counts as not started.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.
    """
    add_player(bus, preview.VLC_PREFIX, tmp_path / "a.mp4")
    monkeypatch.setenv("FAKE_FAIL", "Properties.Get")
    assert preview.show_frame(preview.VLC_PREFIX, 20_000_000, 50, 0.01, 0.3) == \
        preview.NO_PLAYBACK


def test_parsers() -> None:
    """gdbus replies: URL in single or double quotes, missing length, numbers."""
    url, length = preview.parse_metadata(
        "(<{'xesam:url': <\"file:///m/it's.mp4\">, 'mpris:length': <int64 17520000>}>,)")
    assert (url, length) == ("file:///m/it's.mp4", 17_520_000)
    assert preview.parse_metadata("(<{'xesam:title': <'x'>}>,)") == ("", 0)
    assert preview.url_path("file:///m/a%20b.mp4") == "/m/a b.mp4"
    assert preview.url_path("https://example.org/a.mp4") == ""
    assert preview.parse_float("(<1.0>,)") == 1.0
    assert preview.parse_float("(<int64 9000000>,)") == 9_000_000
    assert preview.parse_float("()") is None


def test_gdbus_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """A gdbus that cannot start or hangs gives None.

    Args:
        monkeypatch: pytest fixture to change the environment.
    """
    def boom(*_a, **_k):
        raise OSError("no gdbus")
    monkeypatch.setattr(preview.subprocess, "run", boom)
    assert preview.gdbus_call("x", "/", "m") is None
    assert not preview.vlc_names()


def test_mpv_script_and_options() -> None:
    """The mpv script is part of the package and reads the percent option."""
    opts = preview.mpv_options(120)
    assert opts == [f"--script={preview.LUA_SCRIPT}",
                    f"--script-opts={preview.MPV_PERCENT_OPT}=99"]
    lua = preview.LUA_SCRIPT.read_text(encoding="utf-8")
    assert preview.MPV_PERCENT_OPT in lua and "absolute-percent" in lua


# --------------------------------------------------------------------------- restore side
def _cli():
    from session_snap import cli  # pylint: disable=import-outside-toplevel
    return cli


def test_restore_adds_the_mpv_script() -> None:
    """mpv videos get the script; VLC, images and an mpv with its own script do not."""
    cli = _cli()
    mpv = {"category": cli.CAT_VLC, "cmd": ["mpv", "--pause", "/v/a.mp4"], "files": ["/v/a.mp4"]}
    own = dict(mpv, cmd=["mpv", "--script=/x.lua", "/v/a.mp4"])
    vlc = dict(mpv, cmd=["vlc", "/v/a.mp4"])
    img = {"category": cli.CAT_IMG, "cmd": ["mpv", "/v/a.png"], "files": ["/v/a.png"]}
    out = cli.apply_preview_options([mpv, own, vlc, img], 40)
    assert out[0]["cmd"] == ["mpv", *preview.mpv_options(40), "--pause", "/v/a.mp4"]
    assert out[1:] == [own, vlc, img]


def test_restore_starts_the_background_process(bus: Path, monkeypatch: pytest.MonkeyPatch,
                                               capsys: pytest.CaptureFixture) -> None:
    """After a restore with VLC videos the preview process starts detached; without VLC
    videos, without gdbus or when the start fails nothing happens.

    Args:
        bus: Folder of the fake bus.
        monkeypatch: pytest fixture to change the environment.
        capsys: pytest fixture that captures the output.
    """
    del bus  # gdbus of the fake bus on PATH
    cli = _cli()
    started: list = []
    monkeypatch.setattr(cli, "spawn_detached", lambda cmd, cwd, env=None: started.append(cmd))
    cfg = {"preview": 50, "preview_play": 0.5, "preview_parallel": 4, "preview_timeout": 7.0,
           "maximize_timeout": 20.0}
    vlc = {"category": cli.CAT_VLC, "cmd": ["vlc", "/v/a.mp4"], "files": ["/v/a.mp4"]}
    mpv = dict(vlc, cmd=["mpv", "/v/b.mp4"], files=["/v/b.mp4"])
    cli.start_preview(cfg, [vlc, mpv])
    assert started[0][-3:] == ["20.0", "--", "/v/a.mp4"] and "7.0" in started[0]
    assert "/v/b.mp4" not in started[0] and "preview" in started[0]
    assert "1 VLC video(s)" in capsys.readouterr().out
    cli.start_preview(cfg, [mpv])
    cli.start_preview(dict(cfg, preview=0), [vlc])
    assert len(started) == 1

    def fail(*_a, **_k):
        raise OSError("fork failed")
    monkeypatch.setattr(cli, "spawn_detached", fail)
    cli.start_preview(cfg, [vlc])
    monkeypatch.setenv("PATH", "/nonexistent")
    cli.start_preview(cfg, [vlc])
    assert "gdbus is missing" in capsys.readouterr().out


def test_config_preview_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """preview, preview_play, preview_parallel and preview_timeout are read, limited, checked.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.
    """
    cli = _cli()
    cfgf = tmp_path / "config.ini"
    monkeypatch.setattr(cli, "CONFIG_FILE", cfgf)
    cfgf.write_text("[session-snap]\npreview = 150\npreview_play = 0.5\npreview_parallel = 0\n"
                    "preview_timeout = 4\n")
    c = cli.load_config()
    assert (c["preview"], c["preview_play"], c["preview_parallel"]) == (99, 0.5, 1)
    assert c["preview_timeout"] == 4.0
    cfgf.write_text("[session-snap]\npreview = half\n")
    assert cli.load_config()["preview"] == 50
    assert cli.DEFAULT_PLAYER_OPTIONS["mpv"] == ["--pause", "--loop-file=inf"]


def test_main_runs_the_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    """'session-snap preview' hands its arguments to run_preview.

    Args:
        monkeypatch: pytest fixture to change the environment.
    """
    cli = _cli()
    seen: list = []
    monkeypatch.setattr(cli, "init_paths", lambda base=None: None)
    monkeypatch.setattr(cli, "setup_logging", lambda: None)
    monkeypatch.setenv("SESSION_SNAP_DIR", "/nonexistent")
    monkeypatch.setattr(cli.preview, "run_preview", lambda *a: seen.append(a) or 0)
    assert cli.main(["preview", "--percent", "30", "--play", "0.5", "--parallel", "2",
                     "--timeout", "6", "--wait", "3", "--", "/v/a.mp4"]) == 0
    assert seen == [(["/v/a.mp4"], 30, 0.5, 2, 3.0, 6.0)]


def test_windows_are_arranged_after_the_frames(bus: Path, tmp_path: Path) -> None:
    """The step after the frames runs when every VLC has played its frame and is paused
    again, and before the VLCs are watched; without anything to show it runs as well, and
    its failure does not end the process.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
    """
    a = tmp_path / "a.mp4"
    vlc = preview.VLC_PREFIX
    add_player(bus, vlc, a)
    seen: list = []

    def after() -> None:
        seen.append(player_state(bus, vlc))

    run = threading.Thread(target=preview.run_preview, args=([str(a)], 50, 0.01, 4, 5.0, 5.0, 0.2),
                           kwargs={"after_frames": after})
    run.start()
    assert wait_for(lambda: len(seen) == 1)
    assert seen[0]["status"] == "Paused" and seen[0]["position"] >= 10_000_000 + preview.MOVED
    assert run.is_alive()                                  # the VLC is watched after the step
    (bus / "players" / f"{vlc}.json").unlink()
    run.join(timeout=15)
    assert not run.is_alive()
    calls: list = []
    assert preview.run_preview([], 50, 0.01, 4, 1.0, after_frames=lambda: calls.append(1)) == 0
    assert preview.run_preview([str(a)], 0, 0.01, 4, 1.0,
                               after_frames=lambda: calls.append(2)) == 0
    assert calls == [1, 2]

    def broken() -> None:
        raise RuntimeError("no compositor")

    assert preview.run_preview([], 50, 0.01, 4, 1.0, after_frames=broken) == 0


def test_restore_hands_the_order_to_the_preview(bus: Path, tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch,
                                                capsys: pytest.CaptureFixture) -> None:
    """With an order the preview process gets the entries in a file and arranges the
    windows from it; the file is removed, an unusable file arranges nothing.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.
        capsys: pytest fixture that captures the output.
    """
    del bus  # gdbus of the fake bus on PATH
    cli = _cli()
    started: list = []
    arranged: list = []
    monkeypatch.setattr(cli, "STATE_DIR", tmp_path)
    monkeypatch.setattr(cli, "spawn_detached", lambda cmd, cwd, env=None: started.append(cmd))
    monkeypatch.setattr(cli, "_apply_order", lambda e, t, d: arranged.append((e, t, d)))
    cfg = {"preview": 50, "preview_play": 0.5, "preview_parallel": 4, "preview_timeout": 7.0,
           "maximize_timeout": 20.0}
    vlc = {"category": cli.CAT_VLC, "cmd": ["vlc", "/v/a - b.mp4"], "files": ["/v/a - b.mp4"],
           "order": 3}
    mpv = dict(vlc, cmd=["mpv", "/v/c.mp4"], files=["/v/c.mp4"])
    assert cli.preview_files(cfg, [vlc, mpv]) == ["/v/a - b.mp4"]
    assert cli.preview_files(dict(cfg, preview=0), [vlc]) == []
    assert cli.start_preview(cfg, [vlc], [vlc, mpv]) is True
    target = tmp_path / cli.ORDER_FILE_NAME
    assert started[0][3:6] == ["preview", "--order-from", str(target)]
    assert started[0][-3:] == ["20.0", "--", "/v/a - b.mp4"]
    assert "arranged after that" in capsys.readouterr().out
    cli.order_from_file(str(target), 20.0)
    assert arranged == [([vlc, mpv], 20.0, False)] and not target.exists()
    cli.order_from_file(str(target), 20.0)                 # gone: nothing is arranged
    target.write_text("{}", encoding="utf-8")
    cli.order_from_file(str(target), 20.0)                 # no entries: nothing is arranged
    assert len(arranged) == 1
    assert cli.start_preview(cfg, [mpv], [mpv]) is False
    monkeypatch.setenv("PATH", "/nonexistent")
    assert cli.preview_files(cfg, [vlc]) == []


def test_main_passes_the_order_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """'session-snap preview --order-from FILE' gives run_preview the step that arranges
    the windows from that file.

    Args:
        monkeypatch: pytest fixture to change the environment.
    """
    cli = _cli()
    seen: list = []
    arranged: list = []
    monkeypatch.setattr(cli, "init_paths", lambda base=None: None)
    monkeypatch.setattr(cli, "setup_logging", lambda: None)
    monkeypatch.setenv("SESSION_SNAP_DIR", "/nonexistent")
    monkeypatch.setattr(cli, "order_from_file", lambda path, t: arranged.append((path, t)))

    def fake(*args, after_frames=None):
        """Stand-in for run_preview: note the arguments and run the step.

        Args:
            *args: Positional arguments of run_preview.
            after_frames (Callable[[], None]): The step after the frames.

        Returns:
            int: Exit code 0.
        """
        seen.append(args)
        after_frames()
        return 0

    monkeypatch.setattr(cli.preview, "run_preview", fake)
    assert cli.main(["preview", "--order-from", "/s/o.json", "--percent", "30", "--play", "0.5",
                     "--parallel", "2", "--timeout", "6", "--wait", "3", "--", "/v/a.mp4"]) == 0
    assert seen == [(["/v/a.mp4"], 30, 0.5, 2, 3.0, 6.0)]
    assert arranged == [("/s/o.json", 3.0)]


def test_late_seek_does_not_count_as_playing(monkeypatch: pytest.MonkeyPatch) -> None:
    """A seek that arrives late - the position read right after it is still the old one -
    is not taken for playing: the pause comes only after the position moved past the seek
    target.

    Args:
        monkeypatch: pytest fixture to replace the D-Bus calls.
    """
    state = {"position": 0, "seek_at": 0.0, "play_at": 0.0, "paused_at": -1}

    def position() -> int:
        """Position of the invented player.

        Returns:
            The position in microseconds.
        """
        now = time.monotonic()
        if not state["seek_at"] or now < state["seek_at"]:
            return state["position"]            # the seek has not arrived yet
        ran = now - state["play_at"] - 0.5      # frames appear half a second after Play
        return 10_000_000 + (250_000 + int(ran * 1e6) if state["play_at"] and ran >= 0 else 0)

    def call(_name: str, _path: str, method: str, *_args: str, **_kw: float) -> str:
        """Stand-in for gdbus_call(): notes seek, play and pause.

        Args:
            method: Method that is called.
            *_args: Arguments of the method.
            **_kw: Keyword arguments of gdbus_call().

        Returns:
            The reply of a successful call.
        """
        if method.endswith(".Seek"):
            state["seek_at"] = time.monotonic() + 0.2
        elif method.endswith(".Play"):
            state["play_at"] = time.monotonic()
        elif method.endswith(".Pause"):
            state["paused_at"] = position()
        return "()"

    monkeypatch.setattr(preview, "gdbus_call", call)
    monkeypatch.setattr(preview, "_get",
                        lambda _name, prop: f"(<int64 {position()}>,)" if prop == "Position" else "")
    assert preview.show_frame(preview.VLC_PREFIX, 20_000_000, 50, 0.01, 5.0) == preview.SHOWN
    assert state["paused_at"] >= 10_000_000 + preview.MOVED


def test_players_without_pause_option_are_paused(bus: Path, tmp_path: Path) -> None:
    """A player that appears on the bus after the start is paused; one that was there
    before is left alone, and so is a player of another kind.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
    """
    other = "org.mpris.MediaPlayer2.cosmic-player"
    add_player(bus, f"{other}.pid1", tmp_path / "old.mp3", status="Playing", play_at=time.time())
    timer = threading.Timer(0.3, add_player, (bus, f"{other}.pid2", tmp_path / "new.mp3"),
                            {"status": "Playing", "play_at": time.time()})
    timer.start()
    try:
        assert preview.pause_new(other, 1, 10.0, 0.05) == 1
    finally:
        timer.cancel()
    assert player_state(bus, f"{other}.pid2")["status"] == "Paused"
    assert player_state(bus, f"{other}.pid1")["status"] == "Playing"
    assert preview.pause_new(other, 1, 0.3, 0.05) == 0     # nothing new: gives up


def test_restore_starts_the_pause_process(bus: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A restored file of a player without a pause option starts the pause process once
    per kind of player; VLC and mpv do not.

    Args:
        bus: Folder of the fake bus.
        monkeypatch: pytest fixture to change the environment.
    """
    del bus  # gdbus of the fake bus on PATH
    cli = _cli()
    started: list = []
    monkeypatch.setattr(cli, "spawn_detached", lambda cmd, cwd, env=None: started.append(cmd))
    cfg = {"delay": 0.4, "maximize_timeout": 20.0}
    vlc = {"category": cli.CAT_VLC, "cmd": ["vlc", "/v/a.mp4"], "files": ["/v/a.mp4"]}
    cos = dict(vlc, cmd=["/usr/bin/cosmic-player", "/v/b.mp3"], files=["/v/b.mp3"])
    assert cli.start_pause_new(cfg, [vlc]) == 0 and not started
    assert cli.start_pause_new(cfg, [cos, vlc, cos]) == 1
    assert started[0][2:] == ["session_snap", "pause-new", "--prefix",
                              "org.mpris.MediaPlayer2.cosmic-player", "--count", "2",
                              "--seconds", "51"]
    monkeypatch.setenv("PATH", "/nonexistent")
    assert cli.start_pause_new(cfg, [cos]) == 0


def test_log_keeps_only_the_host_of_an_address() -> None:
    """The log line of a start names scheme and host of every address, never its path or
    query; other arguments stay as they are."""
    cli = _cli()
    line = cli.log_cmd(["chrome", "--new-window", "https://mail.example.org/box?sid=SECRET",
                        "--app-launch-url-for-shortcuts-menu-item=https://a.example/chat/123",
                        "http://192.0.2.1/", "/home/USER/a b.mp4"])
    assert "SECRET" not in line and "chat/123" not in line
    assert "https://mail.example.org/..." in line and "https://a.example/..." in line
    assert "http://192.0.2.1/" in line and "'/home/USER/a b.mp4'" in line


def test_watcher_is_started_when_its_autostart_entry_exists(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a running watcher it is started when the autostart entry exists, and only
    then; a watcher that cannot be started is reported as not started.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to replace the functions around the watcher.
    """
    cli = _cli()
    entry = tmp_path / "session-snap-watch.desktop"
    calls: list = []
    monkeypatch.setattr(cli, "autostart_file", lambda: entry)
    monkeypatch.setattr(cli, "watcher_alive", lambda lock=None: False)
    monkeypatch.setattr(cli, "restart_watcher", lambda: calls.append(1) or True)
    assert cli.ensure_watcher() is False and not calls          # no autostart entry
    entry.write_text("[Desktop Entry]\n", encoding="utf-8")
    assert cli.ensure_watcher() is True and calls == [1]
    monkeypatch.setattr(cli, "restart_watcher", lambda: False)
    assert cli.ensure_watcher() is False
    monkeypatch.setattr(cli, "watcher_alive", lambda lock=None: True)
    monkeypatch.setattr(cli, "restart_watcher", lambda: calls.append(2) or True)
    assert cli.ensure_watcher() is False and calls == [1]       # runs already


def test_windows_to_arrange_after_the_frames() -> None:
    """With the saved order the snapshot's positions are used; with the order of the start
    the started entries get their start index, so the VLCs are activated after their
    frames without changing the order."""
    cli = _cli()
    a, b = {"cmd": ["vlc", "/v/a.mp4"], "order": 7}, {"cmd": ["eog", "/v/b.png"]}
    ordered = [a, b, {"cmd": ["x"], "order": 1}]
    assert cli.entries_to_arrange("saved", [a, b], ordered) is ordered
    assert cli.entries_to_arrange("keep", [a, b], ordered) == [dict(a, order=0), dict(b, order=1)]
    assert a["order"] == 7                                   # the entries are not changed


def test_watcher_is_not_started_for_another_layout(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With a state folder outside the XDG layout (SESSION_SNAP_DIR, as in the tests) the
    autostart entry of the home folder does not start the installed watcher: that watcher
    would run with the foreign state folder and never end.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to replace the functions around the watcher.
    """
    cli = _cli()
    home = tmp_path / "home"
    entry = home / ".config" / "autostart" / "session-snap-watch.desktop"
    entry.parent.mkdir(parents=True)
    entry.write_text("[Desktop Entry]\n", encoding="utf-8")
    calls: list = []
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(cli, "autostart_file", lambda: entry)
    monkeypatch.setattr(cli, "watcher_alive", lambda lock=None: False)
    monkeypatch.setattr(cli, "restart_watcher", lambda: calls.append(1) or True)
    monkeypatch.setattr(cli, "STATE_DIR", tmp_path / "other")
    assert cli.ensure_watcher() is False and not calls
    monkeypatch.setattr(cli, "STATE_DIR", home / ".local" / "state" / "session-snap")
    assert cli.ensure_watcher() is True and calls == [1]


def test_doubled_mpris_name_is_found(bus: Path, tmp_path: Path) -> None:
    """A player whose bus name repeats the MPRIS prefix (COSMIC Media Player) is found by
    the plain prefix and paused; names of other players are not.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
    """
    prefix = "org.mpris.MediaPlayer2.cosmic-player"
    doubled = f"org.mpris.MediaPlayer2.{prefix}.pid7"
    add_player(bus, "org.mpris.MediaPlayer2.vlc.instance1", tmp_path / "a.mp4")
    assert preview.bus_names(prefix) == []
    timer = threading.Timer(0.3, add_player, (bus, doubled, tmp_path / "new.mp3"),
                            {"status": "Playing", "play_at": time.time()})
    timer.start()
    try:
        assert preview.pause_new(prefix, 1, 10.0, 0.05) == 1
    finally:
        timer.cancel()
    assert preview.bus_names(prefix) == [doubled]
    assert player_state(bus, doubled)["status"] == "Paused"


def test_restore_waits_for_the_frames(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The status file tells the waiting restore how far the frames are: it returns True
    once the preview process reports them done and False after the time limit.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to replace the progress display.
    """
    cli = _cli()
    shown: list = []
    monkeypatch.setattr(cli, "busy", lambda text, done=0, total=0: shown.append((done, total)))
    status = tmp_path / cli.STATUS_FILE_NAME
    cfg = {"maximize_timeout": 0.3, "preview_timeout": 0.0, "preview_play": 0.0,
           "preview_parallel": 8}
    assert cli.read_preview_status(status) == {}
    assert cli.frames_timeout(dict(cfg, preview_timeout=10.0, preview_play=1.0,
                                   maximize_timeout=20.0), 34) == 20.0 + 5 * 13.0
    assert cli.wait_for_frames(status, cfg, 3, 0.02) is False          # nothing written
    cli.write_preview_status(status, 2, 3, False)
    timer = threading.Timer(0.3, cli.write_preview_status, (status, 3, 3, True))
    timer.start()
    try:
        assert cli.wait_for_frames(status, dict(cfg, maximize_timeout=10.0), 3, 0.02) is True
    finally:
        timer.cancel()
    assert (2, 3) in shown
    status.write_text("[1]", encoding="utf-8")
    assert cli.read_preview_status(status) == {}


def test_preview_process_gets_the_status_file(
        bus: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """start_preview() hands the status file to the preview process and resets it first,
    so a result of an earlier run is not taken for this one.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.
    """
    del bus  # gdbus of the fake bus on PATH
    cli = _cli()
    started: list = []
    monkeypatch.setattr(cli, "STATE_DIR", tmp_path)
    monkeypatch.setattr(cli, "spawn_detached", lambda cmd, cwd, env=None: started.append(cmd))
    cfg = {"preview": 50, "preview_play": 1.0, "preview_parallel": 8, "preview_timeout": 10,
           "maximize_timeout": 20.0}
    vlc = {"category": cli.CAT_VLC, "cmd": ["vlc", "/v/a.mp4"], "files": ["/v/a.mp4"]}
    status = tmp_path / cli.STATUS_FILE_NAME
    cli.write_preview_status(status, 5, 5, True)
    assert cli.start_preview(cfg, [vlc], None, status) is True
    at = started[0].index("--status-file")
    assert started[0][at + 1] == str(status) and "--order-from" not in started[0]
    assert cli.read_preview_status(status) == {"done": 0, "total": 0, "frames": False}


def test_main_reports_the_frames(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """'session-snap preview --status-file FILE' writes the progress and, after the
    frames, that they are done.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.
    """
    cli = _cli()
    status = tmp_path / "status.json"
    seen: list = []
    monkeypatch.setattr(cli, "init_paths", lambda base=None: None)
    monkeypatch.setattr(cli, "setup_logging", lambda: None)
    monkeypatch.setenv("SESSION_SNAP_DIR", "/nonexistent")

    def fake(*args, after_frames=None, progress=None):
        """Stand-in for run_preview: report one of two VLCs, then run the step.

        Args:
            *args: Positional arguments of run_preview.
            after_frames (Callable[[], None]): The step after the frames.
            progress (Callable[[int, int], None]): The progress report.

        Returns:
            int: Exit code.
        """
        del args
        progress(1, 2)
        seen.append(cli.read_preview_status(status))
        after_frames()
        return 0

    monkeypatch.setattr(cli.preview, "run_preview", fake)
    assert cli.main(["preview", "--status-file", str(status), "--", "/v/a.mp4", "/v/b.mp4"]) == 0
    assert seen == [{"done": 1, "total": 2, "frames": False}]
    assert cli.read_preview_status(status)["frames"] is True


def test_run_preview_reports_every_vlc(bus: Path, tmp_path: Path) -> None:
    """run_preview() reports the found VLCs first and then every finished one.

    Args:
        bus: Folder of the fake bus.
        tmp_path: Temporary folder of the test.
    """
    files = [tmp_path / "a.mp4", tmp_path / "b.mp4"]
    for i, f in enumerate(files):
        add_player(bus, f"org.mpris.MediaPlayer2.vlc.instance{i + 1}", f)
    names = [f"org.mpris.MediaPlayer2.vlc.instance{i + 1}" for i in range(2)]
    reports: list = []
    order: list = []
    run = threading.Thread(
        target=preview.run_preview, args=([str(f) for f in files], 50, 0.05, 2, 5.0, 5.0, 0.2),
        kwargs={"after_frames": lambda: order.append(list(reports)),
                "progress": lambda d, t: reports.append((d, t))})
    run.start()
    assert wait_for(lambda: len(order) == 1)
    assert reports[0] == (0, 2) and sorted(reports[1:]) == [(1, 2), (2, 2)]
    assert order == [reports]                    # all reports came before the step
    for name in names:
        (bus / "players" / f"{name}.json").unlink()
    run.join(10)
    assert not run.is_alive()


def test_thumbnail_helper_is_no_open_video() -> None:
    """A video player a file manager runs only to make a thumbnail is not recorded."""
    cli = _cli()
    cfg = cli.load_config()
    helper = cli.Proc(11, 1, ["/usr/bin/cosmic-player", "--thumbnail", "/v/a.mp4", "--size",
                              "256"], "/usr/bin/cosmic-player", "/", 5)
    player = cli.Proc(12, 1, ["/usr/bin/cosmic-player", "/v/b.mp3"], "/usr/bin/cosmic-player",
                      "/", 6)
    entries = cli._host_entries({11: helper, 12: player}, cfg, set())  # pylint: disable=protected-access
    assert [e["pid"] for e in entries] == [12]


def test_windows_are_arranged_while_the_input_is_locked(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Restore waits for the frames and arranges the windows before it returns, in both
    orders; without started preview process and with the order of the start nothing is
    arranged.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to replace the steps around the restore.
    """
    cli = _cli()
    steps: list = []
    vlc = {"category": cli.CAT_VLC, "program": "vlc", "cmd": ["vlc", "/v/a.mp4"],
           "files": ["/v/a.mp4"], "pid": 1, "start": 1, "order": 3}
    cfg = dict(cli.load_config(), overlay="", browser_session=False)
    monkeypatch.setattr(cli, "STATE_DIR", tmp_path)
    monkeypatch.setattr(cli, "pick_snapshot", lambda spec: tmp_path / "s.json")
    monkeypatch.setattr(cli, "_load_or_report", lambda path: {"entries": [vlc]})
    monkeypatch.setattr(cli, "running_signatures", lambda cfg: set())
    monkeypatch.setattr(cli, "load_programs", lambda: {})
    monkeypatch.setattr(cli, "apply_programs", lambda chosen, progs: (chosen, []))
    monkeypatch.setattr(cli, "ensure_watcher", lambda: False)
    monkeypatch.setattr(cli, "start_pause_new", lambda cfg, entries: 0)
    monkeypatch.setattr(cli, "run_launches", lambda *a, **k: steps.append("launch") or 0)
    monkeypatch.setattr(cli, "wait_for_frames",
                        lambda path, cfg, n: steps.append(("frames", path.name, n)) or True)
    monkeypatch.setattr(cli, "_apply_order",
                        lambda e, t, d: steps.append(("arrange", [x.get("order") for x in e])))
    started = [True]
    monkeypatch.setattr(cli, "start_preview",
                        lambda cfg, e, order=None, status=None:
                        steps.append(("preview", order, status.name)) or started[0])
    assert cli.cmd_restore(cfg, "latest", True, False, order="saved") == 0
    assert steps == ["launch", ("preview", None, cli.STATUS_FILE_NAME),
                     ("frames", cli.STATUS_FILE_NAME, 1), ("arrange", [3])]
    steps.clear()
    assert cli.cmd_restore(cfg, "latest", True, False, order="keep") == 0
    assert steps[-2:] == [("frames", cli.STATUS_FILE_NAME, 1), ("arrange", [0])]
    steps.clear()
    started[0] = False
    assert cli.cmd_restore(cfg, "latest", True, False, order="keep") == 0
    assert steps == ["launch", ("preview", None, cli.STATUS_FILE_NAME)]
    steps.clear()
    assert cli.cmd_restore(cfg, "latest", True, False, order="saved") == 0
    assert steps[-1] == ("arrange", [3]) and ("frames", cli.STATUS_FILE_NAME, 1) not in steps

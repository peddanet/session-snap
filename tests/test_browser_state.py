"""Tests of browser_state (Chrome session files) and of its use by save and restore.

The session files are written by this test in the format the module documents; no browser
is started and no real profile is read (HOME points into the temporary folder wherever a
browser's default data directory could be looked up).
"""
from __future__ import annotations

import os
import struct
from pathlib import Path

import pytest

from session_snap import browser_state as bs

CLAUDE = "fmpnliohjhemenmnlpbfagaolkdacoja"


def _pad(data: bytes) -> bytes:
    return data + b"\0" * (-len(data) % 4)


def pickle(*fields) -> bytes:
    """A Chromium pickle of integers, UTF-8 strings and (as 1-tuples) UTF-16 strings.

    Args:
        *fields: int, str or (str,) values in order.

    Returns:
        The payload with its size header.
    """
    body = b""
    for f in fields:
        if isinstance(f, int):
            body += struct.pack("<i", f)
        elif isinstance(f, str):
            raw = f.encode("utf-8")
            body += struct.pack("<i", len(raw)) + _pad(raw)
        else:
            body += struct.pack("<i", len(f[0])) + _pad(f[0].encode("utf-16-le"))
    return struct.pack("<I", len(body)) + body


def ints(*values: int) -> bytes:
    """A raw struct of 32-bit integers.

    Args:
        *values: The numbers.

    Returns:
        The payload.
    """
    return struct.pack("<" + "i" * len(values), *values)


def snss(commands: list) -> bytes:
    """A session file with the given commands.

    Args:
        commands: [(command id, payload)].

    Returns:
        The file content.
    """
    out = bs.SIGNATURE + struct.pack("<i", 3)
    for cid, payload in commands:
        out += struct.pack("<H", len(payload) + 1) + bytes([cid]) + payload
    return out


def nav(tab: int, index: int, url: str) -> tuple:
    """An UpdateTabNavigation command.

    Args:
        tab: Tab id.
        index: Navigation index.
        url: Address.

    Returns:
        (command id, payload).
    """
    return (6, pickle(tab, index, url, ("Lorem ipsum",)))


def write(folder: Path, name: str, commands: list, mtime: float | None = None) -> Path:
    """Write one session file.

    Args:
        folder: Sessions folder of a profile.
        name: File name.
        commands: Its commands.
        mtime: Modification time to set; None keeps "now".

    Returns:
        The file.
    """
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / name
    f.write_bytes(snss(commands))
    if mtime is not None:
        os.utime(f, (mtime, mtime))
    return f


def test_windows_of_the_open_profiles(tmp_path: Path) -> None:
    """Browser windows with their tabs in tab order and web-app windows with their address
    are read per profile; closed windows and tabs, pages that cannot be opened from the
    command line, and the profile of an earlier run are left out.

    Args:
        tmp_path: Temporary folder of the test.
    """
    now = 2_000_000_000.0
    default = tmp_path / "Default" / "Sessions"
    write(default, "Session_1", [(9, ints(1, 0)), (0, ints(1, 10)), nav(10, 0, "https://old.example/")],
          now - 50)
    write(default, "Session_2", [
        (9, ints(1, 0)),
        (0, ints(1, 11)), (2, ints(11, 1)), nav(11, 0, "https://b.example/1"),
        nav(11, 1, "https://b.example/2?q=1"), (7, ints(11, 1)),
        (0, ints(1, 10)), (2, ints(10, 0)), nav(10, 0, "https://a.example/"),
        (0, ints(1, 12)), (2, ints(12, 2)), nav(12, 0, "chrome://newtab/"),
        (0, ints(1, 13)), nav(13, 0, "https://gone.example/"), (16, ints(13, 0, 0, 0)),
        (9, ints(2, 0)), (0, ints(2, 20)), nav(20, 0, "https://closed.example/"), (17, ints(2)),
        (9, ints(3, 1)), (0, ints(3, 30)), nav(30, 0, "https://popup.example/"),
        (0, ints(4, 40)), nav(40, 0, "chrome://settings/"),
        (99, b"unknown"), (255, b"\x01")], now + 10)
    write(default, "Apps_2", [
        (9, ints(5, 2)), (15, pickle(5, bs.APP_NAME_PREFIX + CLAUDE)), (0, ints(5, 50)),
        nav(50, 0, "https://claude.ai/new"), nav(50, 1, "https://claude.ai/chat/1234-abcd"),
        (0, ints(6, 60)), (15, pickle(6, bs.APP_NAME_PREFIX + CLAUDE)),
        nav(60, 0, "https://claude.ai/chat/5678-efgh"),
        (9, ints(7, 2)), (15, pickle(7, "other app")), (0, ints(7, 70)),
        nav(70, 0, "https://x.example/"),
        (9, ints(8, 2)), (15, pickle(8, bs.APP_NAME_PREFIX + "abc")), (0, ints(8, 80)),
        nav(80, 0, "chrome://apps/")], now + 10)
    write(tmp_path / "Profile 1" / "Sessions", "Session_9",
          [(9, ints(1, 0)), (0, ints(1, 10)), nav(10, 0, "https://earlier.example/")], now - 500)
    (tmp_path / "Profile 2" / "Sessions").mkdir(parents=True)
    assert bs.chrome_windows(tmp_path, now) == [
        {"profile": "Default", "kind": "normal",
         "urls": ["https://a.example/", "https://b.example/2?q=1"]},
        {"profile": "Default", "kind": "normal", "urls": []},
        {"profile": "Default", "kind": "app", "app_id": CLAUDE,
         "urls": ["https://claude.ai/chat/1234-abcd"]},
        {"profile": "Default", "kind": "app", "app_id": CLAUDE,
         "urls": ["https://claude.ai/chat/5678-efgh"]}]
    assert not bs.chrome_windows(tmp_path, now + 100)
    assert not bs.chrome_windows(tmp_path / "missing", 0.0)


def test_unreadable_files_yield_no_window(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A file without the signature, a cut-off file and commands that cannot be decoded do
    not stop the reading; they are named in the log.

    Args:
        tmp_path: Temporary folder of the test.
        caplog: pytest fixture that captures the log.
    """
    caplog.set_level("INFO", logger="session-snap")
    sessions = tmp_path / "Default" / "Sessions"
    sessions.mkdir(parents=True)
    (sessions / "Session_1").write_bytes(b"not a session file")
    assert not bs.chrome_windows(tmp_path, 0.0)
    assert "not readable" in caplog.text
    good = [(0, ints(1, 10)), nav(10, 0, "https://a.example/")]
    cut = snss(good + [(6, pickle(11, 0, "https://b.example/"))])[:-9]
    (sessions / "Session_1").write_bytes(cut)
    assert bs.chrome_windows(tmp_path, 0.0) == [
        {"profile": "Default", "kind": "normal", "urls": ["https://a.example/"]}]
    (sessions / "Session_1").write_bytes(
        snss(good + [(6, struct.pack("<I", 8) + ints(11, 0, 99)), (9, b"\x01"), (15, b"")]))
    assert len(bs.chrome_windows(tmp_path, 0.0)) == 1
    assert "3 command(s) of Session_1 not decoded" in caplog.text
    with pytest.raises(ValueError):
        bs.Pickle(b"\x00" * 4).integer()
    assert bs.openable("file:///home/USER/a.html") and not bs.openable("about:blank")


def _cli():
    from session_snap import cli  # pylint: disable=import-outside-toplevel
    return cli


def test_save_records_the_windows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                  capsys: pytest.CaptureFixture) -> None:
    """Saving stores the open windows in the entry of a running Chrome; without a data
    directory, a start time or the browser's lock on the directory nothing is stored.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.
        capsys: pytest fixture that captures the output.
    """
    cli = _cli()
    monkeypatch.setenv("HOME", str(tmp_path / "home"))     # never the developer's own profile
    write(tmp_path / "Default" / "Sessions", "Session_1",
          [(9, ints(1, 0)), (0, ints(1, 10)), nav(10, 0, "https://a.example/")])
    write(tmp_path / "Default" / "Sessions", "Apps_1",
          [(9, ints(5, 2)), (15, pickle(5, bs.APP_NAME_PREFIX + CLAUDE)), (0, ints(5, 50)),
           nav(50, 0, "https://claude.ai/chat/1234-abcd")])
    (tmp_path / "SingletonLock").symlink_to("host-4711")   # Chrome's lock: <host>-<pid>
    monkeypatch.setattr(cli, "chrome_profiles", lambda d: [])
    monkeypatch.setattr(cli, "process_epoch", lambda start: 1000.0)
    chrome = {"category": cli.CAT_BROWSER, "program": "chrome", "pid": 4711, "start": 77,
              "cmd": ["/opt/google/chrome/chrome", f"--user-data-dir={tmp_path}"]}
    app = dict(chrome, app=True, cmd=chrome["cmd"] + [f"--app-id={CLAUDE}"])
    entries = [dict(chrome), dict(app)]
    cli.annotate_browser_sessions(entries)
    assert [w["kind"] for w in entries[0]["browser_windows"]] == ["normal", "app"]
    assert "browser_windows" not in entries[1]
    assert "1 browser window(s) and 1 app window(s) of 1 profile(s)" in capsys.readouterr().out
    assert not cli.recorded_browser_windows(dict(chrome, start=0))
    assert not cli.recorded_browser_windows(dict(chrome, pid=11))   # another process owns it
    assert not cli.recorded_browser_windows(
        dict(chrome, program="unknown-browser", cmd=["/usr/bin/unknown-browser"]))
    assert not cli.recorded_browser_windows(dict(chrome, cmd=["/opt/google/chrome/chrome"]))
    monkeypatch.setattr(cli, "process_epoch", lambda start: None)
    assert not cli.recorded_browser_windows(chrome)
    monkeypatch.undo()
    assert cli.process_epoch(0) is not None and cli.process_epoch(100) > cli.process_epoch(0)


def test_restore_opens_the_recorded_windows(capsys: pytest.CaptureFixture) -> None:
    """A Chrome entry with recorded windows is replaced by one start per window; the entry
    of a web app whose windows are recorded is not started once more, other apps are.

    Args:
        capsys: pytest fixture that captures the output.
    """
    cli = _cli()
    exe = "/opt/google/chrome/chrome"
    wins = [{"profile": "Default", "kind": "normal", "urls": ["https://a.example/", "https://b.example/"]},
            {"profile": "Profile 2", "kind": "normal", "urls": []},
            {"profile": "Default", "kind": "app", "app_id": CLAUDE,
             "urls": ["https://claude.ai/chat/1234-abcd"]}]
    chrome = {"category": cli.CAT_BROWSER, "program": "chrome", "cmd": [exe], "files": [],
              "order": 4, "browser_windows": wins}
    claude = {"category": cli.CAT_BROWSER, "program": "Claude", "app": True, "files": [],
              "cmd": [exe, "--profile-directory=Default", f"--app-id={CLAUDE}"]}
    other = dict(claude, program="Other", cmd=[exe, "--app-id=zzzz"])
    video = {"category": cli.CAT_VLC, "program": "vlc", "cmd": ["vlc", "/v/a.mp4"],
             "files": ["/v/a.mp4"]}
    out = cli.prepare_browser_sessions([video, claude, chrome, other])
    assert [e["cmd"] for e in out] == [
        ["vlc", "/v/a.mp4"],
        [exe, "--profile-directory=Default", "--new-window", "https://a.example/", "https://b.example/"],
        [exe, "--profile-directory=Profile 2", "--new-window"],
        [exe, "--profile-directory=Default", f"--app-id={CLAUDE}",
         "--app-launch-url-for-shortcuts-menu-item=https://claude.ai/chat/1234-abcd"],
        [exe, "--app-id=zzzz"]]
    assert all("browser_windows" not in e for e in out)
    assert out[3]["app"] is True and out[1]["order"] == 4
    assert "3 recorded window(s) of 2 profile(s)" in capsys.readouterr().out


def test_relaunch_setting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """'relaunch' is yes by default and can be switched off in the configuration.

    Args:
        tmp_path: Temporary folder of the test.
        monkeypatch: pytest fixture to change the environment.
    """
    cli = _cli()
    cfgf = tmp_path / "config.ini"
    monkeypatch.setattr(cli, "CONFIG_FILE", cfgf)
    cfgf.write_text("[session-snap]\n")
    assert cli.load_config()["relaunch"] is True
    cfgf.write_text("[session-snap]\nrelaunch = no\n")
    assert cli.load_config()["relaunch"] is False
    assert "relaunch = yes" in cli.CONFIG_TEMPLATE

"""Preview frames for restored videos that start paused.

A video restored paused shows its first frame - often black or a title. To give the window
(and the Alt-Tab preview) a meaningful picture, session-snap shows a frame from the middle
while the video waits, and the first play starts at the beginning:

* mpv: the Lua script ``data/preview.lua`` runs inside every restored mpv
  (``--script=``); it seeks while paused and jumps back to the start on the first play.
* VLC 3 has no such script hook for this, and a paused VLC does not draw a frame after a
  seek. After a restore, a background process (``session-snap preview``) controls every
  restored VLC through its MPRIS interface on the session D-Bus: mute, seek to the middle,
  play until VLC really plays, a little longer, pause, restore the volume. A watcher per VLC
  then waits for the first "Playing" and seeks back to the start. Seeking back at once does
  not work: VLC redraws the frame of the new position even while paused (measured with
  VLC 3.0.20).
* VLC fills its input cache before it plays (``--file-caching``, default 1000 ms); its
  ``Position`` stays at the seek target meanwhile and only moves once frames are shown
  (measured on 24 Dec 2026: one VLC, 1.6 s from ``Play`` to the first move). A fixed play
  time paused most VLCs of a large restore before they had drawn anything, so the process
  waits for the position to move, at most ``timeout`` seconds.
* A seek in a demanding video (measured on 26 Dec 2026: 2160x3840, 60 frames/s,
  20 Mbit/s) arrives late: ``Position`` read right after ``Seek`` was still the old one,
  the jump to the target then looked like playing ("plays after 0.2 s") and the video was
  paused before its first frame. The position therefore has to move past the seek target.

MPRIS (https://specifications.freedesktop.org/mpris-spec/latest/Player_Interface.html):
``Seek`` takes an offset in microseconds; VLC 3.0.20 clamps a negative result at 0
(modules/control/dbus/dbus_player.c). Every VLC registers ``org.mpris.MediaPlayer2.vlc``
or, if that name is taken, ``org.mpris.MediaPlayer2.vlc.instance<PID>``
(modules/control/dbus/dbus.c); ``Metadata`` holds ``xesam:url`` and ``mpris:length``.
The D-Bus calls use ``gdbus`` (package libglib2.0-bin), like the progress notification.
"""
from __future__ import annotations

import logging
import os
import re
import selectors
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlparse

log = logging.getLogger("session-snap")

MPRIS = "org.mpris.MediaPlayer2"
PLAYER = MPRIS + ".Player"
OBJECT = "/org/mpris/MediaPlayer2"
PROPS = "org.freedesktop.DBus.Properties"
VLC_PREFIX = MPRIS + ".vlc"
LUA_SCRIPT = Path(__file__).resolve().with_name("data") / "preview.lua"
# option of the mpv script (mp.get_opt): percent position of the preview frame
MPV_PERCENT_OPT = "session_snap_preview-percent"
# seconds between two checks whether a watched VLC still exists
CHECK_EVERY = 5.0
# the position must move this far (microseconds) past the seek target to count as playing;
# VLC reports a position a few milliseconds before the target right after the seek
MOVED = 100_000
# results of show_frame()
SHOWN, NO_PLAYBACK, FAILED = "shown", "no playback", "failed"


def gdbus_call(dest: str, path: str, method: str, *args: str, timeout: float = 5.0) -> str | None:
    """Call a D-Bus method on the session bus with gdbus.

    Args:
        dest: Bus name of the receiver.
        path: Object path.
        method: Interface and method, e.g. ``org.mpris.MediaPlayer2.Player.Play``.
        *args: Arguments in GVariant text form.
        timeout: Seconds before the call is given up.

    Returns:
        The reply as text, or None if the call failed.
    """
    try:
        r = subprocess.run(["gdbus", "call", "--session", "--dest", dest, "--object-path", path,
                            "--method", method, *args],
                           capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.info("preview: gdbus %s failed: %s", method, exc)
        return None
    if r.returncode != 0:
        log.info("preview: gdbus %s %s: %s", dest, method, r.stderr.strip())
        return None
    return r.stdout.strip()


def vlc_names() -> list:
    """Bus names of all running VLC instances.

    Returns:
        The names starting with ``org.mpris.MediaPlayer2.vlc``.
    """
    out = gdbus_call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                     "org.freedesktop.DBus.ListNames")
    names = re.findall(r"'([^']+)'", out or "")
    return [n for n in names if n == VLC_PREFIX or n.startswith(VLC_PREFIX + ".")]


MPRIS_PREFIX = "org.mpris.MediaPlayer2."


def bus_names(prefix: str) -> list:
    """Bus names on the session bus that are the prefix or start with it and a dot.

    A name that repeats the MPRIS prefix in front of it counts, too: the COSMIC Media
    Player registers as ``org.mpris.MediaPlayer2.org.mpris.MediaPlayer2.cosmic-player.pid<N>``
    (seen with the player of Pop!_OS 24.04 in December 2026).

    Args:
        prefix: Start of the names, e.g. ``org.mpris.MediaPlayer2.cosmic-player``.

    Returns:
        The matching names.
    """
    out = gdbus_call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                     "org.freedesktop.DBus.ListNames")
    names = re.findall(r"'([^']+)'", out or "")
    starts = (prefix + ".", MPRIS_PREFIX + prefix + ".")
    return [n for n in names if n == prefix or n.startswith(starts)]


def pause_new(prefix: str, count: int, seconds: float, poll: float = 0.2) -> int:
    """Pause players that appear on the session bus from now on.

    For players without an option to start paused. Players that are on the bus when the
    function starts belong to the user and are left alone. A new player gets ``Pause``
    whenever it reports ``Playing``; it counts as done once it reports ``Paused`` after
    that (a player that still loads its file may report ``Paused`` before it plays).

    Args:
        prefix: Prefix of the MPRIS bus names of the player.
        count: Number of players to pause.
        seconds: Longest time to wait for them.
        poll: Seconds between two looks at the bus.

    Returns:
        Number of players paused.
    """
    known = set(bus_names(prefix))
    done: set = set()
    sent: set = set()
    start = time.monotonic()
    while len(done) < count and time.monotonic() - start < seconds:
        for name in bus_names(prefix):
            if name in known or name in done:
                continue
            status = _get(name, "PlaybackStatus")
            if "Playing" in status:
                gdbus_call(name, OBJECT, PLAYER + ".Pause")
                sent.add(name)
            elif "Paused" in status and name in sent:
                done.add(name)
                log.info("pause: %s paused after %.1f s", name, time.monotonic() - start)
        time.sleep(poll)
    if len(done) < count:
        log.info("pause: %d of %d player(s) %s paused within %.0f s", len(done), count, prefix,
                 seconds)
    return len(done)


def _get(name: str, prop: str) -> str:
    return gdbus_call(name, OBJECT, PROPS + ".Get", PLAYER, prop) or ""


def parse_metadata(text: str) -> tuple[str, int]:
    """URL and length from the reply to ``Get Metadata``.

    Args:
        text: Reply of gdbus, e.g. ``(<{'xesam:url': <'file:///a.mp4'>, 'mpris:length':
            <int64 17520000>}>,)``.

    Returns:
        (URL or "", length in microseconds or 0).
    """
    url = re.search(r"""'xesam:url': <(['"])(.*?)\1>""", text)
    length = re.search(r"'mpris:length': <(?:int64 |uint64 )?(\d+)>", text)
    return (url.group(2) if url else "", int(length.group(1)) if length else 0)


def url_path(url: str) -> str:
    """Local path of a file:// URL ("" for other URLs).

    Args:
        url: URL as reported by the player.

    Returns:
        The decoded path.
    """
    u = urlparse(url)
    return unquote(u.path) if u.scheme == "file" else ""


def parse_float(text: str) -> float | None:
    """The number of a gdbus reply like ``(<1.0>,)``.

    Args:
        text: Reply of gdbus.

    Returns:
        The number, or None if there is none.
    """
    m = re.search(r"<(?:double |int64 )?(-?[0-9.]+(?:e-?[0-9]+)?)>", text)
    return float(m.group(1)) if m else None


def find_players(files: list, wait: float, poll: float = 0.5) -> list:
    """Wait for the VLC instances that show the restored files and still wait paused.

    Args:
        files: Paths of the restored videos.
        wait: Seconds to wait for them to appear on the bus.
        poll: Seconds between two looks.

    Returns:
        [(bus name, path, length in microseconds)] of paused VLCs at the start of one of the
        files; VLCs the user already plays or moved are left alone.
    """
    want = {os.path.realpath(f) for f in files}
    found: dict = {}
    end = time.monotonic() + wait
    while True:
        for name in vlc_names():
            if name in found:
                continue
            url, length = parse_metadata(_get(name, "Metadata"))
            path = url_path(url)
            if not path or os.path.realpath(path) not in want:
                continue
            if "Paused" not in _get(name, "PlaybackStatus"):
                continue
            pos = parse_float(_get(name, "Position"))
            if pos is not None and pos > 1_000_000:
                continue
            found[name] = (name, path, length)
        if len({p for _n, p, _l in found.values()}) >= len(want) or time.monotonic() >= end:
            return list(found.values())
        time.sleep(poll)


def wait_playing(name: str, start: float, timeout: float, poll: float = 0.1) -> float | None:
    """Wait until a VLC really plays: its position moved past where the seek put it.

    Args:
        name: Bus name of the VLC.
        start: Position after the seek in microseconds.
        timeout: Longest wait in seconds.
        poll: Seconds between two looks.

    Returns:
        Seconds until the position moved, or None if it did not move in time.
    """
    begin = time.monotonic()
    while True:
        pos = parse_float(_get(name, "Position"))
        waited = time.monotonic() - begin
        if pos is not None and pos >= start + MOVED:
            return waited
        if waited >= timeout:
            return None
        time.sleep(poll)


def show_frame(name: str, length: int, percent: int, play: float, timeout: float) -> str:
    """Show a frame from `percent` of the video in one paused VLC, without sound.

    Args:
        name: Bus name of the VLC.
        length: Length of the video in microseconds (0 = unknown).
        percent: Position of the frame, 1-99.
        play: Seconds VLC keeps playing muted after it has started to play.
        timeout: Longest wait in seconds for VLC to start playing.

    Returns:
        SHOWN if VLC played and took every step, NO_PLAYBACK if it was sought but did not
        start to play in time, FAILED if a step was refused or the length is unknown.
    """
    if length <= 0:
        log.info("preview: %s reports no length - no preview", name)
        return FAILED
    volume = parse_float(_get(name, "Volume"))
    steps = [(PROPS + ".Set", PLAYER, "Volume", "<0.0>"),
             (PLAYER + ".Seek", f"int64 {length * percent // 100}")]
    ok = all(gdbus_call(name, OBJECT, *s) is not None for s in steps)
    target = length * percent // 100
    start = parse_float(_get(name, "Position"))
    # a seek that has not arrived yet still reports the old position; its arrival must not
    # count as playing, so the position has to move past the seek target
    start = target if start is None else max(start, target)
    ok = ok and gdbus_call(name, OBJECT, PLAYER + ".Play") is not None
    result = FAILED
    if ok:
        waited = wait_playing(name, start, timeout)
        if waited is None:
            log.info("preview: %s did not start to play within %.0f s - frame may be missing",
                     name, timeout)
            result = NO_PLAYBACK
        else:
            log.info("preview: %s plays after %.1f s", name, waited)
            time.sleep(play)
            result = SHOWN
    if gdbus_call(name, OBJECT, PLAYER + ".Pause") is None:
        result = FAILED
    if volume is not None and gdbus_call(name, OBJECT, PROPS + ".Set", PLAYER, "Volume",
                                         f"<{volume}>") is None:
        result = FAILED
    return result


class Watchers:
    """One ``gdbus monitor`` per VLC: on the first "Playing" seek back to the start."""

    def __init__(self) -> None:
        self.sel = selectors.DefaultSelector()
        self.items: dict = {}

    def add(self, name: str, length: int) -> None:
        """Watch one VLC.

        Args:
            name: Bus name.
            length: Length in microseconds (the seek back goes further than that).
        """
        p = subprocess.Popen(  # pylint: disable=consider-using-with  # closed in drop()
            ["gdbus", "monitor", "--session", "--dest", name],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        assert p.stdout is not None  # nosec B101 - stdout=PIPE above
        fd = p.stdout.fileno()
        self.items[fd] = {"proc": p, "name": name, "length": length, "buf": b""}
        self.sel.register(fd, selectors.EVENT_READ)

    def drop(self, fd: int) -> None:
        """Stop watching one VLC.

        Args:
            fd: File descriptor of its monitor.
        """
        item = self.items.pop(fd)
        self.sel.unregister(fd)
        p = item["proc"]
        if p.poll() is None:
            p.terminate()
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        p.stdout.close()

    def _line(self, fd: int, line: bytes) -> bool:
        if b"PlaybackStatus" not in line or b"Playing" not in line:
            return False
        item = self.items[fd]
        back = item["length"] + 10_000_000
        gdbus_call(item["name"], OBJECT, PLAYER + ".Seek", f"int64 -{back}")
        log.info("preview: %s plays - back to the start", item["name"])
        return True

    def run(self, check_every: float = CHECK_EVERY) -> None:
        """Watch until every VLC was played once or has gone.

        Args:
            check_every: Seconds between two checks whether the VLCs still exist.
        """
        last = time.monotonic()
        while self.items:
            for key, _ev in self.sel.select(timeout=check_every):
                fd = key.fd
                data = os.read(fd, 65536)
                if not data:
                    self.drop(fd)
                    continue
                item = self.items[fd]
                lines = (item["buf"] + data).split(b"\n")
                item["buf"] = lines.pop()
                if any(self._line(fd, ln) for ln in lines):
                    self.drop(fd)
            if time.monotonic() - last >= check_every:
                alive = set(vlc_names())
                for fd in [f for f, it in self.items.items() if it["name"] not in alive]:
                    self.drop(fd)
                last = time.monotonic()
        self.sel.close()


def _after(after_frames: Callable[[], None] | None) -> None:
    """Run the step that follows the frames; its failure must not end the preview process."""
    if after_frames is None:
        return
    try:
        after_frames()
    except Exception as exc:  # pylint: disable=broad-exception-caught  # foreign step
        log.info("preview: step after the frames failed: %s", exc)


def run_preview(files: list, percent: int, play: float, parallel: int, wait: float,
                timeout: float = 10.0, check_every: float = CHECK_EVERY,
                after_frames: Callable[[], None] | None = None,
                progress: Callable[[int, int], None] | None = None) -> int:
    """Show preview frames in the restored VLCs, then watch them until their first play.

    Args:
        files: Paths of the videos restored with VLC.
        percent: Position of the frame in percent (0 = off).
        play: Seconds each VLC keeps playing muted after it has started to play.
        parallel: Number of VLCs handled at the same time.
        wait: Seconds to wait for the VLCs to appear on the session bus.
        timeout: Longest wait in seconds for one VLC to start playing.
        check_every: Seconds between two checks whether watched VLCs still exist.
        after_frames: Called once when every VLC has played its frame and is paused again
            (also when there is nothing to show), before the VLCs are watched. A paused
            VLC draws the frame only when its window is activated after that, so restore
            arranges the windows here.
        progress: Called with (finished, found) VLCs once they are found and after every
            VLC; restore shows it while it keeps the input locked.

    Returns:
        Exit code (0 also when there is nothing to do).
    """
    if percent <= 0 or not files:
        _after(after_frames)
        return 0
    if not shutil.which("gdbus"):
        log.info("preview: gdbus not found - no preview for VLC")
        _after(after_frames)
        return 0
    percent = min(percent, 99)
    players = find_players(files, wait)
    log.info("preview: %d of %d VLC video(s) found", len(players), len(files))
    lock = threading.Lock()
    results: dict = {SHOWN: [], NO_PLAYBACK: [], FAILED: []}

    def tell() -> None:
        if progress is not None:
            progress(sum(len(v) for v in results.values()), len(players))

    def one(p: tuple) -> None:
        result = show_frame(p[0], p[2], percent, play, timeout)
        with lock:
            results[result].append(p)
            tell()

    tell()
    began = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        list(pool.map(one, players))
    log.info("preview: frame shown in %d VLC(s), %d did not start to play, %d failed - %.1f s",
             len(results[SHOWN]), len(results[NO_PLAYBACK]), len(results[FAILED]),
             time.monotonic() - began)
    _after(after_frames)
    watchers = Watchers()
    for name, _path, length in results[SHOWN] + results[NO_PLAYBACK]:   # both were sought
        watchers.add(name, length)
    watchers.run(check_every)
    return 0


def mpv_options(percent: int) -> list:
    """Start options that load the preview script into mpv.

    Args:
        percent: Position of the frame in percent (1-99).

    Returns:
        The options for mpv.
    """
    return [f"--script={LUA_SCRIPT}", f"--script-opts={MPV_PERCENT_OPT}={min(percent, 99)}"]

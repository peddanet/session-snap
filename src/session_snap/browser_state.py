"""Open windows and tabs of a Chrome-based browser, read from its session files.

Chrome writes the open windows of every profile into
``<data dir>/<profile>/Sessions/Session_<time>`` (browser windows) and ``Apps_<time>``
(windows of installed web apps such as Claude). The files are a log of commands in the
format "SNSS" (components/sessions/core/command_storage_backend.cc); a command is
``uint16 size, uint8 id, payload``. The command ids used here come from
components/sessions/core/session_service_commands.cc:

    0   SetTabWindow                 struct: window id, tab id
    2   SetTabIndexInWindow          struct: tab id, index
    6   UpdateTabNavigation          pickle: tab id, navigation index, url, title (UTF-16)
    7   SetSelectedNavigationIndex   struct: tab id, navigation index
    9   SetWindowType                struct: window id, type (0 normal, 2 app)
    15  SetWindowAppName             pickle: window id, app name ("_crx_<app id>")
    16  TabClosed                    struct: tab id, ...
    17  WindowClosed                 struct: window id, ...

Everything here only reads; nothing is ever written into a browser profile. The format is
not documented by Google and may change with a Chrome release: unknown commands are
skipped, undecodable ones are counted, and a file that cannot be read yields no window.

This module knows nothing about session-snap's entries, the command line or the desktop.
"""
from __future__ import annotations

import logging
import struct
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger("session-snap")

SIGNATURE = b"SNSS"
TYPE_NORMAL, TYPE_APP = 0, 2
APP_NAME_PREFIX = "_crx_"
OPENABLE_SCHEMES = ("http", "https", "file")


class Pickle:
    """Reader for Chromium's Pickle: uint32 payload size, then 4-byte aligned fields."""

    def __init__(self, data: bytes) -> None:
        self.data, self.pos = data, 4

    def _take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise ValueError("pickle too short")
        out = self.data[self.pos:self.pos + n]
        self.pos += (n + 3) & ~3
        return out

    def integer(self) -> int:
        """Read a 32-bit integer.

        Returns:
            The number.
        """
        return int(struct.unpack("<i", self._take(4))[0])

    def string(self) -> str:
        """Read a UTF-8 string.

        Returns:
            The text.
        """
        return self._take(self.integer()).decode("utf-8", "replace")

    def string16(self) -> str:
        """Read a UTF-16 string.

        Returns:
            The text.
        """
        return self._take(self.integer() * 2).decode("utf-16-le", "replace")


def read_commands(path: Path) -> list:
    """The commands of one SNSS file.

    Args:
        path: Session file.

    Returns:
        [(command id, payload)].

    Raises:
        ValueError: If the file is not an SNSS file.
        OSError: If the file cannot be read.
    """
    data = path.read_bytes()
    if data[:4] != SIGNATURE:
        raise ValueError("no SNSS signature")
    out, pos = [], 8
    while pos + 2 <= len(data):
        size = struct.unpack("<H", data[pos:pos + 2])[0]
        chunk = data[pos + 2:pos + 2 + size]
        if size == 0 or len(chunk) < size:
            break
        out.append((chunk[0], chunk[1:]))
        pos += 2 + size
    return out


class State:
    """Windows and tabs described by a list of commands."""

    def __init__(self) -> None:
        self.windows: dict = {}
        self.tabs: dict = {}
        self.undecoded = 0
        self._handlers = {0: self._tab_window, 2: self._tab_index, 6: self._navigation,
                          7: self._selected, 9: self._window_type, 15: self._app_name,
                          16: self._tab_closed, 17: self._window_closed}

    def window(self, wid: int) -> dict:
        """The record of a window (created on first use).

        Args:
            wid: Window id.

        Returns:
            The record.
        """
        return self.windows.setdefault(wid, {"type": None, "app": "", "closed": False})

    def tab(self, tid: int) -> dict:
        """The record of a tab (created on first use).

        Args:
            tid: Tab id.

        Returns:
            The record.
        """
        return self.tabs.setdefault(
            tid, {"window": None, "index": 0, "navs": {}, "selected": None, "closed": False})

    def _tab_window(self, payload: bytes) -> None:
        wid, tid = struct.unpack("<ii", payload[:8])
        self.tab(tid)["window"] = wid
        self.window(wid)

    def _tab_index(self, payload: bytes) -> None:
        tid, index = struct.unpack("<ii", payload[:8])
        self.tab(tid)["index"] = index

    def _navigation(self, payload: bytes) -> None:
        p = Pickle(payload)
        tid, index, url = p.integer(), p.integer(), p.string()
        self.tab(tid)["navs"][index] = url

    def _selected(self, payload: bytes) -> None:
        tid, index = struct.unpack("<ii", payload[:8])
        self.tab(tid)["selected"] = index

    def _window_type(self, payload: bytes) -> None:
        wid, kind = struct.unpack("<ii", payload[:8])
        self.window(wid)["type"] = kind

    def _app_name(self, payload: bytes) -> None:
        p = Pickle(payload)
        wid, name = p.integer(), p.string()
        self.window(wid)["app"] = name

    def _tab_closed(self, payload: bytes) -> None:
        self.tab(struct.unpack("<i", payload[:4])[0])["closed"] = True

    def _window_closed(self, payload: bytes) -> None:
        self.window(struct.unpack("<i", payload[:4])[0])["closed"] = True

    def apply(self, commands: list) -> None:
        """Apply commands in order; unknown ones are skipped.

        Args:
            commands: [(command id, payload)].
        """
        for cid, payload in commands:
            handler = self._handlers.get(cid)
            if handler is None:
                continue
            try:
                handler(payload)
            except (ValueError, struct.error):
                self.undecoded += 1

    def open_windows(self) -> list:
        """The windows that are open, with the addresses their tabs show.

        Returns:
            [(window type or None, app name, [address per tab, in tab order])].
        """
        out = []
        for wid in sorted(self.windows):
            win = self.windows[wid]
            tabs = sorted((t for t in self.tabs.values()
                           if t["window"] == wid and not t["closed"] and t["navs"]),
                          key=lambda t: t["index"])
            if win["closed"] or not tabs:
                continue
            out.append((win["type"], win["app"], [current_url(t) for t in tabs]))
        return out


def current_url(tab: dict) -> str:
    """The address a tab shows.

    Args:
        tab: Tab record of State.

    Returns:
        The address of the selected navigation entry (the last one if none is selected).
    """
    navs = tab["navs"]
    index = tab["selected"] if tab["selected"] in navs else max(navs)
    return str(navs[index])


def openable(url: str) -> bool:
    """True if the address can be given to the browser on its command line.

    Args:
        url: Address of a tab.

    Returns:
        True for http, https and file addresses.
    """
    return urlsplit(url).scheme in OPENABLE_SCHEMES


def _newest(folder: Path, prefix: str, since: float) -> Path | None:
    """The newest session file of one kind, if it was written since `since`."""
    try:
        files = sorted(((p.stat().st_mtime, p) for p in folder.glob(prefix + "*")),
                       key=lambda x: x[0])
    except OSError:
        return None
    if not files or files[-1][0] < since:
        return None
    return files[-1][1]


def _records(profile: str, state: State, default_type: int) -> list:
    """Records of the open normal and web-app windows of one session file."""
    out = []
    for kind, app, urls in state.open_windows():
        kind = default_type if kind is None else kind
        if kind == TYPE_APP and app.startswith(APP_NAME_PREFIX):
            first = next((u for u in urls if openable(u)), "")
            if first:
                out.append({"profile": profile, "kind": "app",
                            "app_id": app[len(APP_NAME_PREFIX):], "urls": [first]})
        elif kind == TYPE_NORMAL:
            out.append({"profile": profile, "kind": "normal",
                        "urls": [u for u in urls if openable(u)]})
    return out


def chrome_windows(data_dir: Path, since: float) -> list:
    """The open windows of every profile a running Chrome-based browser has in use.

    Args:
        data_dir: User data directory of the browser (e.g. ~/.config/google-chrome).
        since: Start of the browser process as Unix time. A profile whose newest session
            file is older was not opened by this process; its windows are those of an
            earlier run and are left out.

    Returns:
        [{"profile": directory name, "kind": "normal" or "app", "urls": [address, ...],
        "app_id": id of the web app (kind "app" only)}], browser windows before app windows.
    """
    out: list = []
    for prefix, default_type in (("Session_", TYPE_NORMAL), ("Apps_", TYPE_APP)):
        for sessions in sorted(data_dir.glob("*/Sessions")):
            newest = _newest(sessions, prefix, since)
            if newest is None:
                continue
            state = State()
            try:
                state.apply(read_commands(newest))
            except (OSError, ValueError) as exc:
                log.info("browser windows: %s not readable: %s", newest.name, exc)
                continue
            if state.undecoded:
                log.info("browser windows: %d command(s) of %s not decoded",
                         state.undecoded, newest.name)
            out += _records(sessions.parent.name, state, default_type)
    return out

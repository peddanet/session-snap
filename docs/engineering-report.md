# session-snap — Engineering Report

> Architecture, difficulties and their solutions, portability and limits.
> Document version 2 of 27 December 2026, software state 2.4.1.

This report explains *why* session-snap is built the way it is. It complements the other
documents and does not replace them:

| Document | Answers |
|---|---|
| [User guide](user.md) | How do I install and use the tool, which settings exist? |
| [Developer guide](developer.md) | Which functions and data structures exist, how is it verified? |
| [Glossary](glossary.md) | What does a term mean, where can I read more? |
| [Decisions](decisions/) | Which load-bearing decision was taken, with which alternatives? |
| This report | Which problems had to be solved, how were the causes found, where are the limits? |

<a id="rep-abstract"></a>

# Abstract

session-snap records the open videos, images, browser windows and other desktop programs of
a Linux session, starts them again after a cold boot and ends them on request. It is a
Python program without third-party run-time dependencies, developed for Pop!_OS 24.04 with
the COSMIC desktop on Wayland.

This report describes how the tool is built and which problems had to be solved on the way:
finding out what is open without help from the programs, controlling windows under Wayland
without a toolkit, giving every paused VLC window a preview frame, bringing back every
Chrome window including web-app windows with the page that was open, and keeping tests away
from the real desktop. Each problem is given with its symptom, the measured cause and the
solution, with the decisive lines of code.

The last chapters assess portability: what already works on Ubuntu and Debian, what is tied
to COSMIC, what a general Linux version would need, and where the limits of the approach
lie. Statements about the author's assessment are marked as such.

# 1 Purpose and scope

| Command | What it does |
|---|---|
| `session-snap save` | Writes a snapshot of everything that is open |
| `session-snap restore` | Starts what the snapshot holds and does not run already |
| `session-snap kill` | Ends the recorded programs after showing what will close |
| `session-snap watch` | Background process that records the Alt-Tab order |
| `session-snap preview` | Background process that gives paused VLCs a preview frame |
| `session-snap update` | Installs a newer release, applies delivered patch archives |

The tool replaces hibernation for one purpose: switch the machine off in the evening and
find the same working set in the morning. It records only what is needed to open the
programs again, not their memory.

# 2 Architecture

```mermaid
%% caption: Modules and what they talk to
%% width: 100%
flowchart LR
  subgraph tool["session-snap (Python, standard library only)"]
    cli["cli.py<br/>commands, capture, restore,<br/>terminate, Wayland client, menus"]
    bs["browser_state.py<br/>reads Chrome session files"]
    pv["preview.py<br/>preview frames (MPRIS)"]
    ov["overlay_gtk.py<br/>progress display"]
    sr["selfrestart.py<br/>live update"]
  end
  proc[("/proc<br/>processes, open files")]
  comp["Wayland compositor<br/>cosmic-comp"]
  dbus["Session D-Bus"]
  vlc["VLC instances"]
  chrome[("Chrome profile<br/>Sessions/*")]
  snap[("Snapshot JSON")]
  cli --> proc
  cli <--> snap
  cli -- "toplevel protocols" --> comp
  cli --> bs --> chrome
  cli -- "starts process" --> pv
  pv -- "gdbus" --> dbus --> vlc
  cli -- "JSON lines" --> ov
  ov -- "layer shell" --> comp
  cli --> sr
```

| Module | Lines | Responsibility |
|---|---|---|
| `cli.py` | 5775 | Commands, capture, restore, terminate, Wayland client, menus |
| `browser_state.py` | 288 | Reads the session files of Chrome-based browsers (read-only) |
| `preview.py` | 401 | Preview frames through MPRIS on the session D-Bus |
| `overlay_gtk.py` | 346 | Progress display above all windows (GTK 3, layer shell) |
| `selfrestart.py` | 106 | Live update of the running background process |

`cli.py` is large for historical reasons: the tool started as one file (1.0.0, October 2026)
and became a package with release 2.0.0. New functions since then go into modules of their
own (`preview.py`, `browser_state.py`); this follows the rule that a tested module is only
changed after discussion.

```mermaid
%% caption: Classes of the package
%% width: 80%
classDiagram
  direction LR
  class Proc {
    +pid
    +ppid
    +argv
    +exe
    +cwd
    +start
    +flatpak_id
    +names
  }
  class _Wl {
    +globals
    +handles
    +caps
    +send(obj, opcode, args)
    +bind(interface, version)
    +roundtrip()
    +wait(seconds)
  }
  class WindowMaximizer {
    +run()
  }
  class Overlay {
    +update(text, done, total)
    +close()
  }
  class OverlayWindow {
    +tick()
    +update(msg)
    +cancel()
  }
  class SelfRestart {
    +command()
    +installed_version()
    +execute()
  }
  class WatchRestart
  class Watchers {
    +add(name, length)
    +drop(fd)
    +run()
  }
  class Pickle {
    +integer()
    +string()
    +string16()
  }
  class State {
    +windows
    +tabs
    +apply(commands)
    +open_windows()
  }
  SelfRestart <|-- WatchRestart
  WindowMaximizer --> _Wl : uses
  Overlay ..> OverlayWindow : starts as process
  State --> Pickle : decodes payloads
```

## 2.1 The snapshot

A snapshot is one JSON file below `~/.local/state/session-snap/snapshots/`. Each entry
describes one thing to start (all fields: [data model](developer.md#sec-datamodel)):

~~~json
{
  "category": "vlc",
  "program": "vlc",
  "cmd": ["/usr/bin/vlc", "--started-from-file", "/home/USER/Videos/clip.mp4"],
  "cwd": "/home/USER",
  "files": ["/home/USER/Videos/clip.mp4"],
  "pid": 4711,
  "start": 1234567,
  "order": 12
}
~~~

`category` is one of `vlc` (videos), `image`, `browser`, `rest`. `pid` and `start` identify
the process at the time of the save. `order` is the position in the Alt-Tab order. A
Chrome-based browser entry also carries `browser_windows` (chapter 5.4).

# 3 Capture: finding out what is open

```mermaid
%% caption: Flow of save
%% width: 62%
flowchart TD
  A["session-snap save"] --> B["scan /proc<br/>own processes only"]
  B --> C{"classify by<br/>program name"}
  C -->|video player| D["files from argv and<br/>open file descriptors"]
  C -->|image viewer| E["files from argv, fds<br/>and window titles"]
  C -->|browser| F["profile selection kept,<br/>addresses dropped"]
  C -->|desktop program| G["original command line"]
  F --> H["Chrome-based: read session files<br/>windows, tabs, web-app windows"]
  D --> I["query compositor:<br/>window list and Alt-Tab order"]
  E --> I
  G --> I
  H --> I
  I --> J["assign order per entry"]
  J --> K[("snapshot JSON")]
```

No program is asked what it shows. Everything comes from `/proc` and from the compositor:

| Source | Information |
|---|---|
| `/proc/<pid>/cmdline` | Command line, file arguments |
| `/proc/<pid>/fd/*` | Media files a player keeps open |
| `/proc/<pid>/stat` | Parent process and start time |
| `/proc/<pid>/root/.flatpak-info` | Flatpak application and instance |
| Window list of the compositor | Titles and application ids of all windows |

## 3.1 A PID is not an identity

**Problem.** `kill` must never end a process that only inherited the PID of a recorded one.

**Solution.** A process is identified by its PID together with its start time from
`/proc/<pid>/stat`. A recycled PID has another start time.

~~~python
def is_alive(pid: int, start: int) -> bool:
    st = read_stat(pid)
    return st is not None and st[0] != "Z" and st[2] == start
~~~

## 3.2 What counts as "the same thing is open"

**Problem.** A video shown by mpv today and by VLC tomorrow is the same open file. One
Chrome process serves all profiles, so the profile on its command line says nothing.

**Solution.** The identity of an entry is independent of PID and, for media, of the program:

~~~python
def signature(e: dict) -> tuple:
    if e["category"] in (CAT_VLC, CAT_IMG) and e["files"]:
        return (e["category"], tuple(e["files"]))
    if e["category"] == CAT_BROWSER and not e.get("app"):
        fam = browser_family(" ".join([e["program"]] + e["cmd"][:1]))
        if fam in BROWSER_FAMILIES:
            return (e["category"], fam, _opt_value(e["cmd"], "--user-data-dir"))
    rest = tuple(e["files"]) if e["files"] else tuple(e["cmd"][1:])
    return (e["category"], e["program"], rest)
~~~

## 3.3 Image viewers with one process for many windows

**Problem.** eog shows twenty images in twenty windows of one process. The command line
names only the first image.

**Solution.** The window titles are matched against recently used files and the folders the
process watches. A title such as `Photo 2.png (2/5) - Image Viewer` is cut into candidate
file names.

**A defect found on 25 December 2026.** File names that contain a separator themselves
(`2026-01-31 - Clip.mp4`) were split at every separator, so the whole name was never among
the candidates. Eight of 27 videos got no Alt-Tab position, were started first, never
activated and kept the VLC cone. One added line fixed it (release 2.3.2):

~~~python
    t = _TITLE_COUNTER.sub("", title.strip()).lstrip("*").strip()
    out = [t] + [x.strip() for x in _TITLE_SEP.split(t)]
    out += [t[:m.start()].strip() for m in _TITLE_SEP.finditer(t)]   # new in 2.3.2
    return [x for x in _uniq(out) if x and "/" not in x]
~~~

# 4 Windows under Wayland without a toolkit

**Problem.** Under Wayland a normal client cannot list, activate or maximize the windows of
other programs. The compositor offers this only through special protocols, and the usual
client libraries are not part of the Python standard library.

**Solution.** `cli.py` contains a minimal Wayland client (class `_Wl`, about 160 lines):
it opens the compositor's Unix socket, speaks the wire format directly and binds two COSMIC
interfaces, `zcosmic_toplevel_info_v1` (list of windows with title, application id, state)
and `zcosmic_toplevel_manager_v1` (activate, maximize, fullscreen, close). Details:
[built-in Wayland client](developer.md#sec-wire).

~~~python
    def send(self, obj: int, opcode: int, *args) -> None:
        payload = b""
        for kind, v in args:
            payload += self._str(v) if kind == "s" else struct.pack("=I", v)
        self.sock.sendall(
            struct.pack("=II", obj, (8 + len(payload)) << 16 | opcode) + payload)
~~~

Every request is a header of two 32-bit words (object id; size and opcode) followed by the
arguments. Activating a window is one such request:

~~~python
wl.send(manager, 2, ("u", h), ("u", seat))      # activate(toplevel, seat)
~~~

## 4.1 The Alt-Tab order

**Problem.** After a restore the windows should be in the order the user left them. The
compositor does not report this order.

**Solution.** The background process `session-snap watch` listens to the window states and
keeps a list of the most recently activated windows. `save` writes the position into each
entry. `restore` activates the windows one after another, oldest first, so the most recent
window is activated last.

```mermaid
%% caption: States of the background process watch
%% width: 100%
stateDiagram-v2
  direction LR
  [*] --> Connecting
  Connecting --> Listening: toplevel info bound
  Connecting --> Retry: no COSMIC compositor
  Retry --> Connecting: pause
  Listening --> Listening: activation recorded
  Listening --> Restarting: newer release
  Restarting --> Connecting: os.execv, same PID
  Listening --> [*]: stop
```

# 5 Restore

```mermaid
%% caption: Sequence of a restore with VLC preview frames
%% width: 100%
sequenceDiagram
  autonumber
  participant U as User
  participant R as session-snap restore
  participant O as Overlay
  participant P as Programs (VLC, Chrome, ...)
  participant C as Compositor
  participant V as session-snap preview
  U->>R: restore -s latest
  R->>R: load snapshot, drop what runs already
  R->>R: Chrome entry -> one start per recorded window
  R->>O: show progress, block input
  loop every entry, in saved order
    R->>P: start detached (double fork)
    R->>C: wait for window, maximize / fullscreen
  end
  R->>O: close
  R->>V: start background process (files, order file)
  R-->>U: done
  par up to 8 VLCs at a time
    V->>P: mute, Seek(middle), Play
    V->>P: poll Position until it moved past the target
    V->>P: Pause, restore volume
  end
  V->>C: activate windows in saved Alt-Tab order
  Note over P,C: a paused VLC draws its frame only when activated after the frame was played
  V->>V: watch every VLC, first Play -> Seek back to the start
```

## 5.1 Starting programs so that they survive

Programs are started with a double fork in a new session, with the appearance variables of
the desktop session (light or dark theme) taken from the snapshot. They do not die with the
terminal that ran `restore`.

## 5.2 Progress display that blocks input

**Problem.** While thirty windows open, a click or key press lands in whatever window is in
front at that moment.

**Solution.** A layer-shell surface above all windows shows spinner, progress bar and time
left and takes keyboard and pointer. It is a separate process (`overlay_gtk.py`) run with
the system Python, because the installed tool lives in a virtual environment without GTK
bindings. `cli.py` feeds it JSON lines on standard input. Without GTK or layer shell the
tool falls back to a desktop notification.

## 5.3 Preview frames for paused VLC windows

This was the most persistent problem. A restored video starts paused and shows a black
frame or the VLC cone, also in the window overview. The goal: a frame from the middle; the
first play still starts at the beginning. mpv does this with a small Lua script inside the
player. VLC 3 has no such hook, so a background process controls every VLC through MPRIS.

Five separate causes had to be found one after another:

| # | Symptom | Measured cause | Solution | Release |
|---|---|---|---|---|
| 1 | Seeking a paused VLC shows nothing | A paused VLC draws no frame after a seek | Mute, seek, play briefly, pause, restore the volume | 2.3.0 |
| 2 | Most windows black in a large restore | VLC fills its file cache before it plays; 1.0 s of play ended before the first frame | Wait until the position moves, then play on | 2.3.1 |
| 3 | Frames present in the player, cone in the overview | A paused VLC draws the frame only when its window is activated after the frame was played | The preview process arranges the windows after the frames | 2.3.3 |
| 4 | One demanding video constantly black | Its seek arrived late; the jump of the position was taken for playing | Only movement past the seek target counts | 2.4.1 |
| 5 | A third of the windows black after a restore with the order "as started" | Cause 3 again: in that mode no window was activated after the frames | The started windows are activated in the order of their start | after 2.4.2 |

**Cause 3** was found by reconstructing all runs of one day from the log: every run with an
arranging pass after the preview showed the frames, every run without one did not. A manual
arranging pass then produced all 27 frames. The order of the two steps in `cmd_restore`
changed accordingly ([decision 0002](decisions/0002-arrange-windows-after-preview-frames.md)):

~~~python
        later = bool(mode == "saved" and player_opts and not dry_run
                     and preview_files(cfg, chosen))
        if mode == "saved" and not later:
            _apply_order(ordered, cfg["maximize_timeout"], dry_run)
    if player_opts and not dry_run:
        started = start_preview(cfg, chosen, ordered if later else None)
        if later and not started:
            _apply_order(ordered, cfg["maximize_timeout"], dry_run)
~~~

No pass was added; the existing arranging pass moved behind the frames. The restore did not
get slower.

![One run from the log: 27 VLCs, eight at a time, about 7 s in total](images/preview-timing-run.png)

**Cause 4.** The figure above shows the remaining black video in red. It was the most
demanding file of the set (2160x3840, 60 frames/s, 20 Mbit/s) and yet reported "plays after
0.2 s", the smallest value of the run. A key-frame measurement with ffprobe ruled out the
first hypothesis (a key frame far back): all three files of that kind have a key frame every
3 s. The code explains the value: the position read right after `Seek` was still the old
one, so the arrival of the seek looked like playback.

![Why the late seek was taken for playing (schematic, assumed delays)](images/preview-timing-seek.png)

~~~python
    target = length * percent // 100
    start = parse_float(_get(name, "Position"))
    # a seek that has not arrived yet still reports the old position; its arrival must
    # not count as playing, so the position has to move past the seek target
    start = target if start is None else max(start, target)
~~~

Released as 2.4.1 on 26 December 2026. The user confirmed on 27 December 2026 that the
video shows its frame since then. The mechanism (old position read after the seek) is
derived from the code and the log value; it was not observed directly.

## 5.4 Chrome: every window, every web app, the page that was open

**Symptom.** Of five windows of one installed web app one came back, and not with the page
that had been open. Sometimes the profile picker appeared instead.

**Causes, found in the code and in tests on the machine.**

1. Chrome restores its last session only while it starts. `kill` ended Chrome and started
   one window per web app again at once (a design decision of 1.2.0). At restore time Chrome
   was therefore already running and ignored `--restore-last-session`.
2. The snapshot held one entry per web-app id, so N windows of one app became one.
3. Asking the running Chrome is not possible: since Chrome 136 the remote debugging
   switches are ignored for the default data directory.

**Solution (2.4.0): an own record instead of Chrome's session restore**
([decision 0001](decisions/0001-own-record-of-chrome-windows.md)). Chrome writes its windows
and tabs continuously into session files below `<profile>/Sessions/` (`Session_*` for
browser windows, `Apps_*` for web-app windows). The format (SNSS) is a list of commands.
`browser_state.py` replays them read-only:

~~~python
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
~~~

| Command id | Meaning | Used for |
|---|---|---|
| 0 | tab belongs to window | grouping |
| 2 | index of the tab in its window | tab order |
| 6 | navigation entry of a tab (pickled) | address |
| 7 | selected navigation entry | current address |
| 9 | window type (0 normal, 2 app) | browser or web-app window |
| 15 | application name (`_crx_<app id>`) | which web app |
| 16, 17 | tab closed, window closed | what is still open |

At restore every recorded window becomes one start of its own:

~~~python
        prof = f"--profile-directory={w['profile']}"
        if w["kind"] == "app":
            cmd = [exe, prof, f"--app-id={w['app_id']}",
                   f"--app-launch-url-for-shortcuts-menu-item={w['urls'][0]}"]
        else:
            cmd = [exe, prof, "--new-window", *w["urls"]]
~~~

```mermaid
%% caption: How a browser entry is restored
%% width: 78%
flowchart TD
  A["Browser entry in snapshot"] --> B{"recorded windows<br/>present?"}
  B -->|yes| C["one start per window"]
  C --> D["browser window:<br/>--profile-directory=P --new-window URLs"]
  C --> E["web-app window:<br/>--app-id=ID<br/>--app-launch-url-for-shortcuts-menu-item=URL"]
  B -->|no, Firefox| F["set resume_session_once<br/>in the profile, start Firefox"]
  B -->|no, Chrome-based,<br/>old snapshot| G["end background browser,<br/>start with --restore-last-session"]
```

Two guards keep the reader honest: a data directory is only read while its lock
(`SingletonLock`, a link named `<host>-<pid>`) names the recorded process, and a profile
whose newest session file is older than the browser process is left out (it belongs to an
earlier run). The setting `relaunch = no` stops `kill` from starting web-app windows again.

Result on the user's machine (26 December 2026): five windows of one web app with their
pages, a second web app, the browser windows of the profiles in use and their tabs came
back.

# 6 Terminating safely

`kill` compares the selection with what is open now, lists windows that would close as a
side effect, never ends the terminal it runs in and asks before it touches a browser
outside the chosen categories. Single image windows are closed through the compositor so a
viewer with other images keeps running.

**A defect worth remembering (2.2.4).** After a choice in the checklist, the answer "Save a
new snapshot first" ended every open program of the ticked categories: 61 processes instead
of a few. The checklist choice is never widened since; the question only asks whether to
save first.

# 7 Tests that stay away from the real desktop

The suite has about 200 tests with at least 90 % branch coverage. Three incidents shaped it:

| Incident | Consequence |
|---|---|
| Tests saw the real compositor, the real panel and a running Chrome | Own `WAYLAND_DISPLAY`, own runtime folder, a simulated compositor |
| An image viewer open on the desktop mixed into two tests | The scan is restricted to the test's own dummy programs |
| A new test read the developer's real Chrome profile (first 2.4.0 archive, stopped by the gate) | `HOME` is redirected to a temporary folder; production code reads a data directory only when its lock names the recorded process |

VLC is replaced by a fake `gdbus` script that keeps invented players in JSON files; Chrome
session files are built synthetically.

# 8 Release engineering

Every change passes seven gates (`tools/check.sh`): privacy scan, shellcheck, pycodestyle,
pylint at 10.00 with checked docstrings, mypy, bandit, pytest with coverage. A change is
delivered as a patch archive with a `patch.info` that names the base tree and the resulting
tree; `session-snap update` checks both, applies the patch, runs the gates, lets GitHub
check the commit once (Python 3.12 and 3.14) and publishes `main`, `develop` and the tag as
the same commit. The running background process switches to the new release without a
restart by replacing its process image:

~~~python
        sys.stdout.flush()
        sys.stderr.flush()
        cmd = self.command()
        os.execv(cmd[0], cmd)
~~~

The privacy scan checks all files, paths, commit messages and identities of the whole
history against a local deny list and fails when that list is missing. The repository is
public; the private terms never leave the machine.

**A gap found on 27 December 2026.** Releases 2.3.2 to 2.4.1 changed behaviour, a module
and a setting without touching `docs/`. No gate checks that the documentation follows a
change. The documents were brought up to date afterwards in one step, together with this
report and the first two decision records.

# 9 Portability: Ubuntu, Debian and other distributions

## 9.1 What depends on what

| Function | Needs | Pop!_OS 24.04 COSMIC | Ubuntu 24.04 GNOME | Debian 13 GNOME | KDE Plasma (Wayland) | Sway, Hyprland, labwc |
|---|---|---|---|---|---|---|
| Capture, snapshots, start, terminate | Linux `/proc`, Python 3.12 | yes | yes | yes | yes | yes |
| Window list, maximize, fullscreen | COSMIC toplevel protocols | yes | no | no | no | no |
| Alt-Tab order | COSMIC toplevel protocols | yes | no | no | no | no |
| All images of single-process viewers | window list | yes | first image only | first image only | first image only | first image only |
| Progress display | layer shell, GTK 3 | yes | notification only | notification only | yes | yes |
| VLC preview frames | `gdbus`, VLC 3 | yes | frames in the player | frames in the player | frames in the player | frames in the player |
| Chrome windows and web apps | Chrome data directory | yes | yes (deb package) | yes (deb package) | yes | yes |

"no" means the function is skipped with a note; the tool does not fail. The entries for
desktops other than COSMIC follow from the code and the protocol documentation. They were
not tested on such a system.

For the VLC row on other desktops: the frames are produced, but cause 3 of chapter 5.3
means the window overview shows them only after each window was activated once, which
there the user has to do.

## 9.2 Python and packages

| Distribution | Default Python 3 | Meets `requires-python >= 3.12` |
|---|---|---|
| Ubuntu 24.04 LTS, Pop!_OS 24.04 | 3.12 | yes |
| Debian 13 (trixie) | 3.13 | yes |
| Debian 12 (bookworm) | 3.11 | no |

Debian 12 is excluded only by the declared minimum version. Whether the code would run on
3.11 was not examined. Packages on Debian and Ubuntu: `python3-venv`, `git`,
`libglib2.0-bin` (gdbus) and, for the progress display, `python3-gi`, `gir1.2-gtk-3.0`,
`gir1.2-gtklayershell-0.1`, `python3-gi-cairo`. The menu entry already uses the Debian
alternative `x-terminal-emulator` when cosmic-term is missing.

## 9.3 What a general Linux version would need

The Wayland side is the only real obstacle. There is no single protocol all desktops
implement:

| Desktop | Protocol for foreign windows | List | Activate, maximize, close |
|---|---|---|---|
| COSMIC | zcosmic toplevel info v1, zcosmic toplevel manager v1 | yes | yes |
| Sway, labwc, Wayfire (wlroots) and Hyprland | zwlr foreign toplevel manager v1 | yes | yes |
| KDE Plasma | own protocol (kde-plasma-window-management); the wlroots protocol was declined | per its documentation | per its documentation |
| GNOME (Mutter) | none for normal clients | no | no |
| X11 sessions | EWMH properties of the window manager | yes | yes |
| any that offers it | ext foreign toplevel list v1 | yes | no (list only) |

The rows for GNOME and X11 state the author's knowledge; no source was checked for them.

A portable design, in the author's assessment:

1. Put the window functions behind one small interface (list, activate, maximize,
   fullscreen, close) and make the COSMIC code its first implementation. This is a change
   to a tested module and needs the agreed discussion first.
2. Add a wlroots implementation. The existing wire client can be reused; only interface
   names, opcodes and events differ. This would cover Sway, Hyprland, labwc and Wayfire.
3. Add an X11 implementation through EWMH for Xorg sessions.
4. KDE needs its own implementation; whether its protocol is open to ordinary clients has
   to be checked first.
5. GNOME on Wayland cannot be served from outside. The only route is a GNOME Shell
   extension that exposes the window list and activation over D-Bus. Without it the tool
   keeps its reduced mode there.

Ubuntu and Debian install GNOME by default, so the most common target is the one with the
weakest support. This is a property of GNOME's Wayland design, not of the tool.

Further points for other distributions:

- Browsers installed as snap (Chromium and Firefox on Ubuntu) keep their data below
  `~/snap/...`; the table of Chrome data directories in `cli.py` does not know these paths.
  Firefox profiles are found through the open lock file of the process and are not
  affected. Starting a snap program by its recorded executable path was not tested.
- The detection of how a process was started reads systemd scope names. On a system
  without systemd this information is simply missing.

# 10 Limits

The following is the author's assessment.

**Limits of the approach**

1. *No inner state.* The tool reopens programs with their files. Scroll positions, unsaved
   documents, undo history, the scrollback and running commands of terminals are not
   recorded and cannot be from outside.
2. *Programs are recognised by name.* A program that runs as a script of an interpreter
   (`python3 some-tool gui`) is not recognised as that tool and is therefore not restored
   as a program. A setting that matches script names is proposed but not built.
3. *Chrome's session files are an internal format.* It is documented only in source code
   and may change in any release. The reader skips unknown commands and falls back to
   Chrome's own session restore, but a format change can silently reduce what is recorded.
   Per tab only the current address is restored: no history, no form content, no tab
   groups, no window position.
4. *Wayland gives no global window control.* Everything about windows depends on a
   compositor-specific protocol (chapter 9.3). Window positions and workspaces are not
   restored at all.
5. *The COSMIC protocol is version 1.* Its documentation states that the `toplevel` event
   the tool relies on is not sent to clients that bind version 2. The tool binds version 1;
   if cosmic-comp ever drops that version, the window functions need porting to the
   `ext_foreign_toplevel_list_v1` based form.
6. *Timing under load.* Preview frames and window matching rest on polling and timeouts
   (10 s per VLC, 20 s for windows). They were measured with 27 videos on one machine. A
   slower machine or more windows can exceed them; the log names every case.
7. *VLC behaviour was measured, not specified.* The preview relies on how VLC 3.0.20
   behaves when paused. Another major version may behave differently.

**Open at the time of writing**

| Item | State |
|---|---|
| Programs that run as a script of an interpreter | not built; behaviour of the tool in question on start still to be clarified |
| One Firefox window stays open after `kill` | not analysed |
| Terminal windows and their tabs | not complete |
| No gate checks that `docs/` follows a change | rule exists in the conventions, check in preparation there |

# 11 Version history in brief

| Release | Date | Main content |
|---|---|---|
| 1.0.0 - 1.2.0 | Oct 2026 | Capture, snapshots, restore, `kill`, browser category |
| 1.4.0 | 20 Oct 2026 | Built-in Wayland client, maximizing through COSMIC |
| 1.5.0 | 26 Oct 2026 | All images of single-process viewers from window titles |
| 1.7.0 | 28 Oct 2026 | Alt-Tab order with the background process `watch` |
| 1.8.0 | 13 Nov 2026 | Public repository, quality gates, documentation |
| 2.0.0 | 22 Nov 2026 | Package, XDG layout, `install.sh`, `update`, live update |
| 2.1.0 | 24 Nov 2026 | Progress display above all windows |
| 2.2.0 | 27 Nov 2026 | Single image windows closed through COSMIC |
| 2.2.3 | 28 Nov 2026 | Everything in English |
| 2.2.4 | 12 Dec 2026 | `kill` no longer widens a checklist choice |
| 2.3.0 | 15 Dec 2026 | Preview frames for paused videos |
| 2.3.1 - 2.3.3 | 25 Dec 2026 | Preview: wait for playback, titles with separators, arrange after the frames |
| 2.4.0 | 26 Dec 2026 | Chrome windows, tabs and web-app windows recorded per window |
| 2.4.1 | 26 Dec 2026 | Preview: only movement past the seek target counts as playing |

# Terms

The terms of this report are explained in the [glossary](glossary.md). Terms that appear
only here:

| Term | Explanation | Further reading |
|---|---|---|
| Foreign toplevel protocol | A protocol that lets one client see or control the windows of other clients, meant for task bars and docks | <https://wayland.app/protocols/wlr-foreign-toplevel-management-unstable-v1> |
| Layer shell | Protocol for surfaces above or below normal windows (panels, overlays); used by the progress display | <https://wayland.app/protocols/wlr-layer-shell-unstable-v1> |
| Remote debugging port | Chrome switch that opens a control interface; ignored for the default data directory since Chrome 136 | <https://developer.chrome.com/blog/remote-debugging-port> |
| Key frame | A video frame stored completely; decoding after a seek starts at the key frame before the target | - |
| EWMH | Convention of X11 window managers for the list of windows and their activation | - |
| Branch coverage | Share of the decision branches in the code that the tests execute | - |

Terms without a link had no source that was checked for this report.

# Sources

The links were reached on 26 December 2026 through a web search or a direct fetch, except
where a stored copy is noted. Measurements come from the log and command output of the
user's machine on 25 and 26 December 2026.

1. COSMIC toplevel info protocol: <https://wayland.app/protocols/cosmic-toplevel-info-unstable-v1>
2. COSMIC toplevel management protocol: <https://wayland.app/protocols/cosmic-toplevel-management-unstable-v1>
3. cosmic-protocols repository: <https://github.com/pop-os/cosmic-protocols> (stored copy of 7 Oct 2026)
4. wlr foreign toplevel management: <https://wayland.app/protocols/wlr-foreign-toplevel-management-unstable-v1>
5. ext foreign toplevel list: <https://wayland.app/protocols/ext-foreign-toplevel-list-v1>
6. KDE bug 502647, wlr foreign toplevel management declined: <https://bugs.kde.org/show_bug.cgi?id=502647>
7. gtk-layer-shell, supported desktops: <https://github.com/wmww/gtk-layer-shell> (stored copy of 4 Nov 2026)
8. MPRIS player interface: <https://specifications.freedesktop.org/mpris-spec/latest/Player_Interface.html>
9. Chrome remote debugging change: <https://developer.chrome.com/blog/remote-debugging-port>
10. Chromium session commands: <https://chromium.googlesource.com/chromium/src/+/dc1b807d/components/sessions/core/session_service_commands.cc>
11. Debian wiki, supported Python versions: <https://wiki.debian.org/Python>
12. Ubuntu, Python availability: <https://ubuntu.com/developers/docs/reference/availability/python.md>
13. `/proc/pid/stat`: <https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html>
14. XDG Base Directory Specification: <https://specifications.freedesktop.org/basedir/latest/>

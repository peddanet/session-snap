# Changelog

All notable changes of session-snap. Dates are those of the delivery; versions before 1.8.0
were delivered as single files and imported into the repository afterwards (see
[CONTRIBUTING.md](CONTRIBUTING.md#history)). The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.7.0] - 2026-12-30

### Changed
- Videos: a video that was recorded in VLC starts with the VLC the desktop has set as
  the default program for its file type at the time of the restore
  (`xdg-mime query default`). With two VLC versions installed side by side, a switch of
  that default is followed by the next restore. Only VLC is exchanged for VLC: videos in
  other players keep their program, a program chosen in `programs.ini` or with `--video`
  wins, and without a VLC as default the recorded command starts unchanged.
<!-- decision: 0005 -->

## [2.6.0] - 2026-12-29

### Changed
- Alt-Tab order: windows that are not in the snapshot stay in front of the arranged
  windows, in the order they had before the restore. Before, the arranging put every
  window of the snapshot in front of them. This needs the order recorded by the watcher;
  without it the restore says so and leaves these windows behind.
<!-- decision: 0004 -->
- Alt-Tab order: several windows of one program without files (terminals, windows of a
  web app) keep their own places. `save` stores the window title with the position
  (`order_title`), and the restore gives the place to the window with that title; without
  such a window the first free window of the program takes it, as before. In two logged
  runs of 29 December 2026 all 69 windows were found and activated, and still the two
  windows last used did not come back in front.
<!-- decision: 0004 -->

## [2.5.0] - 2026-12-29

### Changed
- Restore: the input stays locked until the VLC preview frames are made and the windows
  are arranged. The restore waits for the preview process (progress in
  `preview-status.json`, shown as "Preview frames: n of m") and arranges the windows
  itself. Before, both ran after the lock had ended, and for 23 to 36 seconds (three
  logged runs with 59 to 67 entries) windows came to the front while the user worked.

### Fixed
- The COSMIC Media Player was not paused after a restore (2.4.3): it registers on the
  session bus with the MPRIS prefix twice, and that name was not recognised.
- A video player started by a file manager only to make a thumbnail (`--thumbnail`) was
  recorded as an open video and started again by the restore.

## [2.4.4] - 2026-12-29

### Fixed
- The tests started the installed watcher on a machine that has the autostart entry
  (since 2.4.3): `save`, `restore` and `reload` saw the entry of the home folder, but
  the state folder of the test, and each started watcher kept running with that
  folder. The watcher is now started only for the XDG layout the entry belongs to.
- User guide: why the autostart entry did not start the watcher on the target system
  (home folder unlocked at login, entry unreadable for the generator of systemd) and
  the entry for `/etc/xdg/autostart` that works there.

## [2.4.3] - 2026-12-29

### Fixed
- Alt-Tab order: `save`, `restore` and `reload` (run by the installation) start the watcher
  when its autostart entry exists but no watcher runs, and say so. Seen on the target
  system: the autostart entry had not started the watcher at three logins in a row, so
  snapshots silently got the order of creation instead of the arranged order.
- Preview frames: with the order "as started" (`--order keep`) the VLCs stayed black,
  because no window was activated after the frames. The preview process now activates
  the started windows in the order of their start. The order chosen for a restore and the
  beginning and the end of the arranging step are written to the log.
- A file in the COSMIC Media Player played at once after a restore, because that player has
  no option to start paused. It is now paused through MPRIS as soon as it appears on the
  session bus (background process `session-snap pause-new`).
- The log held the full web addresses of started browser windows, which can carry session
  identifiers. It now keeps only scheme and host. Addresses already in the log file
  stay there until the file is removed.

## [2.4.2] - 2026-12-29

### Changed
- Documentation brought up to the state of 2.4.1; the releases 2.3.2 to 2.4.1 had changed
  behaviour, a module and a setting without it. User guide: recorded windows of
  Chrome-based browsers, the setting `relaunch`, the order of the steps of the VLC
  preview, table of changes 2.3.0 to 2.4.1. Developer guide: module `browser_state.py`,
  fields `browser_profiles` and `browser_windows`, commands of a session file. Glossary:
  session file (SNSS). README and CONTRIBUTING no longer call the user interface German
  (English since 2.2.3).

### Added
- `docs/engineering-report.md`: which problems had to be solved and how, with diagrams,
  portability to Ubuntu, Debian and other distributions, limits.
- `docs/decisions/` with the first two records: own record of Chrome windows (2.4.0),
  arranging the windows after the VLC preview frames (2.3.3).

## [2.4.1] - 2026-12-26

### Fixed
- Preview frames: a demanding video (seen with 2160x3840 at 60 frames/s) stayed black
  after a restore. Its seek to the middle arrived late, the jump of the position was
  taken for playing and the video was paused before its first frame. The preview now
  waits until the position has moved past the seek target.

## [2.4.0] - 2026-12-26

### Added

- Chrome-based browsers: `save` records every open window in the snapshot - browser windows
  with their profile and the addresses of their tabs, windows of installed web apps (e.g.
  Claude) with their app id and address. `restore` opens them one by one instead of asking
  the browser for its last session, which only works while the browser starts and brought
  back one app window at most. The windows are read from the browser's session files
  (new module `browser_state`, read-only; a profile the running browser has not opened is
  left out, and a data directory is only read while its lock names the recorded process).
  Snapshots without recorded windows are restored as before.
- Setting `relaunch = yes|no` (default yes): with `no`, terminating a browser does not start
  its web-app windows again; the browser stays closed until the restore opens the recorded
  windows.

## [2.3.3] - 2026-12-25

### Fixed

- VLC preview frames were missing in most windows after a restore: a paused VLC draws the
  frame only when its window is activated after the frame was played, but restore arranged
  the windows (which activates each one) before the preview process played the frames. With
  a VLC preview the windows are now arranged by the preview process as soon as the frames
  are done (measured on 25 Dec 2026: every run with a later arranging pass showed the
  frames, every run without one did not). The overlay of restore closes earlier by the time
  the arranging took; the windows are arranged a few seconds after it.

## [2.3.2] - 2026-12-25

### Fixed

- A video or image whose file name contains a separator (` - `, ` – `, ` — `, ` | `) got no
  Alt-Tab position in the snapshot: the window title was split at every separator and the
  whole file name was not among the candidates. After a restore such windows were started
  first, never activated, stayed behind all others, and their VLC kept the cone instead of the
  preview frame. The title cut before each separator is a candidate now.

## [2.3.1] - 2026-12-25

### Fixed

- VLC preview frames stayed black in most windows of a large restore: VLC fills its file cache
  before it plays (measured 1.6 s for one VLC, more under load), and the fixed 1.0 s of play
  paused it before it had drawn anything. The preview process now waits until VLC really plays
  (its position moves past the seek target), at most `preview_timeout` seconds (new, default
  10), and plays `preview_play` seconds more after that. The log names the time per VLC.

## [2.3.0] - 2026-12-15

### Added

- Preview frame for restored paused videos: the window and its Alt-Tab preview show a frame
  from the middle (`preview = 50`, percent; `0` = off); the first play starts at the beginning.
  mpv: script `preview.lua` inside mpv. VLC: background process `session-snap preview` that
  plays every restored VLC muted for `preview_play` seconds (default 1.0), `preview_parallel`
  (default 8) at the same time, through MPRIS on the session D-Bus, and seeks back to the start
  on the first play. The restore does not wait for it.

### Changed

- mpv loops endlessly like VLC: default player options `--pause --loop-file=inf`.

### Fixed

- The message after Ctrl+C was German ("Abgebrochen."); it is now "Cancelled.".
- Tests: `test_install.py` no longer depends on the developer's git settings; with
  `tag.gpgsign = true` in `~/.gitconfig` its lightweight tag needed an editor and the test
  failed before it started.

## [2.2.4] - 2026-12-12

### Fixed

- `kill`: after a choice in the checklist, the answer "Save a new snapshot first" terminated
  every open program of the ticked categories, not only the ticked ones (61 processes instead
  of a few). The checklist choice is now never widened; the question only asks whether to
  save a new snapshot first. After whole categories ("Terminate all", "Only videos") the
  answer names how many open programs it terminates. The log records how many were chosen.
- Privacy gate: the snapshot label that `kill` writes itself ("before terminating") no longer
  counts as a private term; it is part of the program text and stopped the release of this fix.

## [2.2.3] - 2026-11-28

### Changed

- Everything is English now: menus, questions, messages, `--help`, the progress overlay, the
  menu entry, the update command and the documentation with its terminal captures and
  screenshots. Yes/no questions end in `[y/N]` (`j` is still accepted); `nein` in
  `config.ini` keeps its meaning. The archive folder `snapshots/archiv` moves to
  `snapshots/archive` on first use (a file of the same name is never overwritten).

### Fixed

- `session-snap update` prints in colour on a terminal: it passes `FORCE_COLOR` to the release
  tools and strips the colour codes from its log, which stays plain text (as
  `reference/mediatools-apply-release.sh` of dev-conventions bundle v21).

## [2.2.2] - 2026-11-28

### Changed

- Development tools of dev-conventions bundle v23 (contains everything of v22):
  - every question of `tools/release.sh` and `tools/check.sh` except the version part and the
    release message can be answered before the run (`tools/answers.sh`,
    `~/.config/dev-conventions/release.conf`, `~/.config/session-snap/release.conf`, options
    such as `--publish=no`); the tests take the free threads without a question
    (`TEST_WORKERS=free`); the output of pytest-xdist stays quiet;
  - the time measurement of `tools/release.sh` lists the waiting for answers apart from the
    time of the tool;
  - `tools/check.sh` notes every passed gate per tree and skips it for the same content, so a
    stopped run starts again at the first gate that has not passed;
  - after a stop `tools/release.sh` keeps the local build and continues with `--resume` at the
    failed step (same commit, no new CI run) or gives up with `--abandon`;
  - `tests/test_apply_release.py` copies the bundle scripts listed in `tools/bundle.sha256`
    into its test repository; the developer guide copies the privacy lists with
    `cp --update=none`.

## [2.2.1] - 2026-11-28

### Changed

- Development tools of dev-conventions bundle v21: `tools/release.sh` lets GitHub check the
  release commit once and pushes exactly that commit to `main`, `develop` and the tag (one
  CI run per release instead of three; with a rule that wants pull requests it merges them
  as before, and it publishes nothing when somebody else pushed meanwhile); questions ring
  the terminal bell and raise a desktop notice; the progress bar names the running module.
- `tools/check.sh` runs the tests on the free threads with pytest-xdist (asks in a terminal,
  all threads in CI, `CHECK_WORKERS`); `pytest-xdist` is a new dev dependency.
- The tests of the files copied unchanged from the bundle (`tests/test_release_tools.py`,
  `tests/test_review.py`) are skipped while `tools/bundle.sha256` still matches
  (`tools/bundle_tests.py`; `CHECK_BUNDLE_TESTS=1` runs them).

### Fixed

- T56 waited a fixed second for the legend of the kill checklist and failed under load or in
  parallel; it now waits for the text with a time limit and ignores `LINES`/`COLUMNS` of the
  environment, which curses prefers to the size of the test terminal.
- T110 failed when an earlier test in the same process had left a capture warning: the
  warning is now reset for the test.

## [2.2.0] - 2026-11-27

### Added

- `kill`: single image windows are closed through COSMIC (request `close` of
  `zcosmic_toplevel_manager_v1`). An image viewer that also shows images which were not chosen
  or are not in the snapshot keeps running, and only the chosen image windows close; a viewer
  whose open images are all chosen ends as a whole. Without COSMIC window control the viewer
  ends as before and the side effects name the other images.

### Fixed

- Tests T44 and T56 failed on a desktop with an image viewer open: the capture saw the
  real viewer, which took over the windows of the test's dummy viewer (T44) and added an
  image the kill dialog asked about (T56). The suite now scans only its own dummies, also
  in every child (`SESSION_SNAP_ONLY_PATH`). The failures were taken for an effect of high
  system load before.
- `kill` counted image viewer processes instead of images: a snapshot with 19 images in two
  viewer processes showed "Images (2/2)". Images are now offered and counted one by one.

- `tools/release.sh` (dev-conventions bundle v20) counts only the required checks of a pull
  request. When `develop` held nothing new, `merge/vX.Y.Z` was the tagged commit and the
  finished tag run on it ended the wait before the checks of the pull request had started
  (2.1.4: the merge back into `develop` was refused five times).

## [2.1.4] - 2026-11-26

### Changed

- Development tools follow dev-conventions bundle v19. `tools/check.sh` prints the gates in
  the common console look (numbered stages, one PASS/FAIL/SKIP line each, result block) and
  runs a single gate with `--only <gate>`; `tools/release.sh` (GitHub variant), `tools/same-code.sh`
  and the new `tools/output.sh` come from the bundle, with English dialogs (`[y/N]`), a
  watcher of the GitHub checks and a time measurement of every step. While it waits for
  GitHub, `tools/release.sh` shows every answer of `gh` and a progress line per CI job
  (bar of the finished steps, running step, seconds since the job started); it works with
  gh 2.45 of Ubuntu 24.04, which has no `gh pr checks --json`.
- Line length 120 for pycodestyle and pylint (was 100).
- CI runs one step per gate (`gate: <name>`), so GitHub shows which gate failed; the
  triggers are unchanged (pull requests into `main`/`develop`, release check on tags).
- pytest shows a progress bar and the five slowest tests (`tools/pytest_progress.py`,
  loaded from `tests/conftest.py`; `PYTEST_PROGRESS=0` switches it off).

### Added

- `tools/review.sh <base> <branch>`: four-eyes review of two refs in Beyond Compare, both
  sides as named real copies.

## [2.1.3] - 2026-11-24

### Fixed

- Privacy gate: also checks the identities of the whole history (author and committer of
  every commit, tagger of every tag) against the deny list, and refuses any e-mail address
  that is not a no-reply address (`*@users.noreply.github.com`, `noreply@github.com`,
  `noreply@anthropic.com`) or on the allow list. A real address from the global git
  configuration no longer reaches the public history unnoticed.

## [2.1.2] - 2026-11-24

### Changed

- `tools/check.sh` runs format, lint, types, security and tests only once per tree: a tree
  that passed all gates (same Python, same packages) gets only privacy and shell again;
  `CHECK_FULL=1` forces a full run, CI always runs in full. A release now needs two full
  runs instead of five.
- The icon is a file of the package (`src/session_snap/data/session-snap.svg`) instead of a
  string in the code; `desktop-entry` copies it.
- Samples of every file outside the clone in `examples/` (`config.ini.sample`,
  `programs.ini.sample`, `privacy/denylist.sample.txt`, `privacy/allowlist.sample.txt`) and
  the social preview of GitHub with its SVG source in `docs/images/`; CONTRIBUTING explains
  where each local file goes.

## [2.1.1] - 2026-11-24

### Changed

- README: what session-snap is for, three screenshots (main menu, picking files to restore,
  progress display) made from the Lorem-ipsum demo data, requirements of the progress display.
- Overlay style `fullscreen`: the mouse pointer is hidden over the dimmed area and shown
  only over the card with the button *Cancel*.

### Fixed

- Overlay style `fullscreen`: the dim layer over the screens was not drawn (the window was
  marked as painted by the program itself, so GTK skipped its translucent background); only
  the card was visible.
- Privacy gate: without any local term (deny list missing or empty) the scan now fails
  instead of passing; only in CI (`CI=true`) it is skipped, as there is no local list there.
- Tests T18 and T56 (interactive menu in a pseudo-terminal) waited without limit for the
  child; now at most 30 s, then the child is killed and the test fails with the last terminal
  output and the kernel function the child waited in.

## [2.1.0] - 2026-11-24

### Added

- Progress display above all windows while session-snap works: spinner, progress bar
  "n / m" and time left; blocks the keyboard (style `fullscreen` also the mouse) except Esc,
  Ctrl+C and the button *Cancel*, which interrupt like Ctrl+C. A Wayland layer-shell
  surface drawn by `overlay_gtk.py` with the system Python (GTK 3, gtk-layer-shell); falls
  back to the desktop notification if that is not possible.
- `session-snap desktop-entry [--remove]`: entry with icon in the application menu that
  opens the menu in a terminal (cosmic-term, else x-terminal-emulator); `install.sh` runs it.
- Log line `reorder timing` with the time spent waiting for windows and activating them.

### Changed

- Config key `overlay` takes `fullscreen` (new default), `corner`, `notify` (the
  notification of 2.0) or `off`; `yes` means `fullscreen`, `no` means `off`. The
  notification shows "(n / m)" during steps with a count.

### Fixed

- install.sh stopped when it moved the test file of 1.8.0: the comment behind its
  VERSION line became part of the backup name. Only the version number is taken now.

## [2.0.0] - 2026-11-22

### Added

- `install.sh`: installs a release tag into `~/.local/share/session-snap/venv` and links
  `~/.local/bin/session-snap`; moves the single-file program of 1.8.0 out of `~/scripts`
  and rewrites the autostart entry of the watcher.
- `session-snap update` (newer release first, then delivered patch archives) and
  `session-snap reload` (live update of the running `watch` by self-restart, same PID).
- `tools/release.sh` (GitHub variant) and `tools/same-code.sh` from the dev-conventions v6,
  `tools/after-install.sh`, pre-push hook `.githooks/pre-push`, quality gate `shell`
  (shellcheck), privacy scan over the whole history (`tools/privacy_scan.py`), CI with
  Python 3.12 and 3.14.
- Kill compares the selection with what is open now: if more is open than the snapshot
  holds, it offers to save a new snapshot first; windows that close as a side effect are
  listed and confirmed; a browser outside the chosen categories needs an explicit yes.

### Changed

- Package `session_snap` in `src/` (version in `src/session_snap/__init__.py`), tests with
  pytest and at least 90 % branch coverage, Google-style docstrings checked by pylint.
- XDG layout: configuration in `~/.config/session-snap/`, snapshots and logs in
  `~/.local/state/session-snap/`; the files of `~/scripts/session-snap.d` move once on the
  first start, never overwriting.
- `--install` and the update from the download folder are gone: `--install` explains
  `install.sh`, `--update` is an alias of `update`.

### Fixed

- Under heavy load the window list of the compositor timed out after 2 s and image viewers
  with one process for all windows looked as if they showed only their first image; the list
  is retried with 6 s, an incomplete capture is announced, and saving asks before writing it.
- The tests no longer depend on the running desktop session: without isolation they saw the
  real Wayland compositor, the real cosmic-panel and a running Chrome and failed on a
  desktop (restore checklist, app window relaunch, appearance variables).

## [1.8.0] - 2026-11-13

### Added

- Public repository with the history of the available versions as tagged commits,
  branches `main` and `develop`.
- Quality gates in `tools/check.sh`: privacy, format (100 characters), pylint 10.00/10, mypy,
  bandit, tests with branch coverage (floor 60 %, measured 64 %); pre-push hook
  `tools/hooks/pre-push`; GitHub Actions workflow with Python 3.12.
- `docs/user.md`, `docs/developer.md`, `docs/glossary.md`, `CONTRIBUTING.md`, this changelog.
- `examples/demo-snapshot.json` and `examples/make_demo_media.py` (Lorem-ipsum images, test
  videos, localised snapshot).

### Changed

- English docstrings for every function and class; type annotations where mypy needed them.
- Internal renames without change in behaviour: `interactive()` → `interactive_menu()`,
  `_Wl._send()` → `_Wl.send()`.
- Test data contain no personal names (browser profiles *Lorem*, *Ipsum*).

### Unchanged

- Behaviour, command line, file formats; 67 tests.

## [1.7.11] - 2026-11-02

- Documentation of the same version installed with the program (or reported missing)
- 67 tests

## [1.7.10] - 2026-11-01

- Complete paths in the tree selection
- Documentation and primer updated

## [1.7.9] - 2026-11-01

- Browser session restore (Chrome, Firefox)
- 66 tests

## [1.7.8] - 2026-11-01

- Chrome identity without `--profile-directory`
- 64 tests

## [1.7.7] - 2026-11-01

- Snapshot management (`manage`)
- 63 tests

## [1.7.6] - 2026-11-01

- Tree selection for restore
- Nomacs `--fullscreen`
- Background browser not "running"
- 62 tests

## [1.7.5] - 2026-11-01

- App windows via window list
- Better window matching
- SIGKILL without question for players/viewers
- Busy overlay
- 61 tests

## [1.7.4] - 2026-11-01

- Eog `--fullscreen`
- 58 tests

## [1.7.3] - 2026-11-01

- Restore menu "n of m – x running already"
- 57 tests

## [1.7.2] - 2026-11-01

- Unique version number (same content as the last 1.7.1 delivery)

## [1.7.1] - 2026-11-01

- VLC endless loop
- Images fullscreen
- Defects #20, #21
- Tree selection for terminate
- 56 tests

## [1.7.0] - 2026-10-28

- Alt-Tab order: background process `session-snap watch` with autostart, positions in snapshots, rebuild on restore with choice and fallback
- 52 tests

## [1.6.1] - 2026-10-28

- Appearance taken from the desktop session (follows light/dark)
- 50 tests

## [1.6.0] - 2026-10-28

- Everything in `~/scripts` (`session-snap`, `test_session_snap`, `session-snap.d/`)
- `--install` with migration
- Update at start and `--update`
- 49 tests

## [1.5.1] - 2026-10-28

- Appearance variables recorded and replayed
- 46 tests

## [1.5.0] - 2026-10-26

- All images of single-instance viewers from window titles
- VLC one window per video
- Windows and appearance variables in `diagnose`
- 45 tests

## [1.4.0] - 2026-10-20

- Uniform maximizing through COSMIC, built-in Wayland client, simulated compositor, 41 tests

## [1.3.0] - 2026-10-20

- Restart with original options, paused start, origin of a process, `diagnose`, 38 tests (intermediate delivery)

## [1.2.0] - 2026-10-15

- Browser category with app-window relaunch, program choice for videos/images, program-independent signature, 33 tests

## [1.1.0] - 2026-10-14

- `kill`, storage rule, installer with idempotent `PATH` block, double-fork launch, 27 tests, documentation

## [1.0.0] - 2026-10-14

- Capture (VLC, images, rest), snapshots, restore with checklist


[1.8.0]: https://github.com/peddanet/session-snap/releases/tag/v1.8.0
[1.7.11]: https://github.com/peddanet/session-snap/releases/tag/v1.7.11
[1.7.10]: https://github.com/peddanet/session-snap/releases/tag/v1.7.10
[1.7.9]: https://github.com/peddanet/session-snap/releases/tag/v1.7.9
[1.7.8]: https://github.com/peddanet/session-snap/releases/tag/v1.7.8
[1.7.7]: https://github.com/peddanet/session-snap/releases/tag/v1.7.7
[1.7.6]: https://github.com/peddanet/session-snap/releases/tag/v1.7.6
[1.7.5]: https://github.com/peddanet/session-snap/releases/tag/v1.7.5
[1.7.4]: https://github.com/peddanet/session-snap/releases/tag/v1.7.4
[1.7.3]: https://github.com/peddanet/session-snap/releases/tag/v1.7.3
[1.7.2]: https://github.com/peddanet/session-snap/releases/tag/v1.7.2
[1.7.1]: https://github.com/peddanet/session-snap/releases/tag/v1.7.1
[1.7.0]: https://github.com/peddanet/session-snap/releases/tag/v1.7.0
[1.6.1]: https://github.com/peddanet/session-snap/releases/tag/v1.6.1
[1.6.0]: https://github.com/peddanet/session-snap/releases/tag/v1.6.0
[1.5.1]: https://github.com/peddanet/session-snap/releases/tag/v1.5.1
[1.5.0]: https://github.com/peddanet/session-snap/releases/tag/v1.5.0
[1.4.0]: https://github.com/peddanet/session-snap/releases/tag/v1.4.0
[1.3.0]: https://github.com/peddanet/session-snap/releases/tag/v1.3.0
[1.2.0]: https://github.com/peddanet/session-snap/releases/tag/v1.2.0
[1.1.0]: https://github.com/peddanet/session-snap/releases/tag/v1.1.0
[1.0.0]: https://github.com/peddanet/session-snap/releases/tag/v1.0.0

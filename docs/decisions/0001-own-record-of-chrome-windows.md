# 0001 — Own record of Chrome windows instead of Chrome's session restore

Date: 26 December 2026. Release: 2.4.0. Status: in force.

## Context

Since 1.7.9 a restore started Chrome-based browsers with `--restore-last-session` and left
the windows and tabs to the browser. On the target system this failed repeatedly:

- Chrome restores its last session only while it starts. `kill` ended Chrome and started
  one window per web app again at once (relaunch, a decision of 1.2.0). At restore time
  Chrome was already running and ignored the switch.
- The snapshot held one entry per web-app id. Five windows of one web app became one, and
  it opened its start page instead of the page that had been open.
- Depending on what ran, the profile picker or a window of another profile appeared.

Measured on 25 and 26 December 2026: a run with `--no-relaunch` and Chrome's own restore
still produced the profile picker and one window of the wrong profile.

## Decision

session-snap records the windows itself. At `save` it reads the session files of the
running browser (`<profile>/Sessions/Session_*` for browser windows, `Apps_*` for web-app
windows; format SNSS) and stores per window the profile, the kind, the address of every tab
and, for a web-app window, the app id (`browser_windows`). At `restore` every recorded
window is one start of its own:

- browser window: `--profile-directory=<P> --new-window <addresses>`
- web-app window: `--profile-directory=<P> --app-id=<ID>
  --app-launch-url-for-shortcuts-menu-item=<address>`

The reading code lives in a module of its own, `browser_state.py`, and never writes. A data
directory is read only while its `SingletonLock` names the recorded process; a profile
whose newest session file is older than the browser process is left out. A snapshot without
recorded windows is restored as before. The new setting `relaunch = no` stops `kill` from
starting web-app windows again.

## Consequences

- Every window comes back, including several windows of one web app, each with its page.
- The restore no longer depends on whether a Chrome process is already running.
- The session files are an internal format of Chromium, documented only in its source. A
  new browser release can change it. Unknown commands are skipped and counted; when nothing
  can be read the old way is used. A change can therefore reduce what is recorded without
  an error.
- Per tab only the current address is restored: no history, no form content, no tab groups.
- The restore log contains the addresses of the tabs.
- Browsers whose data directory is not in the table `CHROME_DATA_DIRS` (for example a snap
  package) fall back to the old way.

## Alternatives not chosen

| Alternative | Why not |
|---|---|
| Keep Chrome's session restore and only switch the relaunch off | Tested on 25 December 2026: profile picker and a wrong window; several windows of one web app still not separable |
| Ask the running Chrome through its remote debugging interface | Since Chrome 136 the debugging switches are ignored for the default data directory |
| A browser extension that reports windows and tabs | Has to be installed in every profile and does not see web-app windows |
| Read addresses from the window titles | A title does not contain the address |

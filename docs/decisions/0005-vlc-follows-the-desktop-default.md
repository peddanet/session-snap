# 0005 — A video recorded in VLC starts with the VLC the desktop has set

Date: 30 December 2026. Release: the one after 2.6.0. Status: in force.

## Context

On the target system two VLC versions are installed side by side: VLC 3 as a package
(`/usr/bin/vlc`, desktop entry `vlc.desktop`) and a test version of VLC 4 as a snap
(`/snap/bin/vlc`, `vlc_vlc.desktop`). A small switch of the owner writes one of the two
desktop entries as the default program of every video type into `mimeapps.list`; the
reason is the load that many open videos cause with one of the versions.

A restore started the command recorded in the snapshot, so every video came back in the
version that had shown it, whatever the switch said. Checked on 30 December 2026: both
desktop entries start `vlc --started-from-file %U`, and VLC 4 knows the three start
options session-snap adds (`--start-paused`, `--input-repeat`,
`--no-one-instance-when-started-from-file`).

## Decision

For a video entry whose recorded player is VLC, the restore asks the desktop for the
default program of the file type (`xdg-mime query default`). If that desktop entry is
installed, starts a VLC and is another program file than the recorded one, the entry is
started with its `Exec` line. In every other case the recorded command starts.

The rule exchanges VLC for VLC only. A video recorded in another player starts in that
player, and a program chosen in `programs.ini` or with `--video` wins over the rule.

## Consequences

- The switch is followed without a setting in session-snap, and session-snap does not
  know the switch: the interface is the default program of the desktop.
- With one VLC installed nothing changes: the default is the recorded program itself.
- The recorded options of a VLC that is exchanged are not carried over; the command is
  the `Exec` line of the desktop entry plus the configured start options.
- Not verified with VLC 4 when this was written: the bus name used for the preview
  frames, the app id and title of its windows, and which folders the snap may read. A
  file the snap cannot read is not started in the other version.
- There is no option to switch the rule off. Setting a program for videos
  (`session-snap programs --video vlc.desktop`) fixes one version.

## Alternatives not chosen

| Alternative | Why not |
|---|---|
| A value `default` of the program choice that opens every video with the desktop's default program | Built first and withdrawn: it would also move videos that were deliberately opened in mpv, Celluloid or another player. The owner wants the exchange for VLC only. |
| A fixed mapping of the two desktop IDs to their commands in the code | Ties session-snap to one machine; the `Exec` line of the desktop entry says the same. |
| Reading the switch's own state | It has none; its interface is `mimeapps.list`. |
| Storing the program file at save and restoring "as recorded" | Does not follow the switch, and the program file of a snap lies below a revision folder that cannot be started directly. |

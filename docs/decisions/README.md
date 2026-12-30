# Decisions

One record per load-bearing decision: context, decision, consequences, alternatives not
chosen. A record is never rewritten; a later record names the one it replaces.

| No. | Decision | Since |
|---|---|---|
| [0001](0001-own-record-of-chrome-windows.md) | Chrome windows are recorded by session-snap itself instead of relying on Chrome's session restore | 2.4.0 |
| [0002](0002-arrange-windows-after-preview-frames.md) | The Alt-Tab order is arranged after the VLC preview frames, by the preview process | 2.3.3 |
| [0003](0003-input-locked-until-the-windows-are-arranged.md) | The restore waits for the frames and arranges the windows itself, with the input locked; replaces the "who" of 0002 | after 2.4.4 |
| [0004](0004-windows-outside-the-snapshot-stay-in-front.md) | The windows of a snapshot are ordered among themselves; windows outside it stay in front; several windows of one program are told apart by the recorded title | after 2.5.0 |
| [0005](0005-vlc-follows-the-desktop-default.md) | A video recorded in VLC starts with the VLC the desktop has set; no other player is exchanged | after 2.6.0 |

Decisions taken before 2.3.3 are described in the [developer guide](../developer.md) and in
the [engineering report](../engineering-report.md); they have no record of their own.

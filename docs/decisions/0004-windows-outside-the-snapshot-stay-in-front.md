# 0004 — Windows outside the snapshot stay in front; one program, several windows

Date: 29 December 2026. Release: the one after 2.5.0. Status: in force. Adds to
[0002](0002-arrange-windows-after-preview-frames.md) and
[0003](0003-input-locked-until-the-windows-are-arranged.md); neither is replaced.

## Context

The owner works with one snapshot for a long time: he terminates the images and videos,
and works on in terminals and in the windows of a web app, and starts the
images and videos again later. He expects the windows he worked in to stay where the
snapshot has them, in front of the videos.

On 29 December 2026 they did not. The log of the two runs says the order "saved" was used
and all 69 windows with a position were found and activated. Two causes follow from the
code:

| Cause | Effect |
|---|---|
| An entry without files is matched to a window by the program alone. With five windows of one web app and three terminals the place of "the window last used" went to whichever window of the program came first in the order of creation - at save and at restore. | The right program came to the front, the wrong window of it. |
| Arranging activates every window of the snapshot, oldest first. A window the snapshot does not know is never activated. | Every window opened since the save ended behind all windows of the snapshot. |

The compositor (COSMIC, `zcosmic_toplevel_info_v1` version 1) tells a client the app_id
and the title of a window, nothing else: no process, and no identifier that outlives the
window.

## Decision

One rule for every restore with the order "saved":

> The windows of the snapshot - started now or still open - get the order of the snapshot
> among themselves. Windows that are not in the snapshot keep their order among themselves
> and lie in front.

1. `save` stores the title of the window next to the position for every entry without
   files (`order_title`). `_match_windows()` gives an entry the window of its program that
   carries this title; entries without such a window are matched by the program as before.
2. `cmd_restore()` notes the open windows in Alt-Tab order before it starts anything.
   After the arranging it activates the noted windows that no entry of the snapshot claims,
   in their former order (`keep_others_in_front()`).

## Consequences

- A partial restore no longer hides what was opened since the save, and the windows that
  stayed open keep the places the snapshot has for them.
- With a snapshot that shares only one or two windows with the session, those windows move
  into the block of the snapshot, behind the windows outside it. The owner accepted this.
- The snapshot holds window titles of programs without files (a terminal's folder, the
  name of a page). The file lies in the state folder of the user, where the paths of the
  open files already are; titles are not written to the log.
- Step 2 needs the order recorded by the watcher. If the watcher was not running before the
  restore, a note says so and the windows outside the snapshot stay behind, as before.
- Each window outside the snapshot costs one activation (0.15 s), inside the locked input.
- Snapshots without `order_title` are read and behave as before.
- Not solved: two windows of one program with the same title, and a window whose title
  changed between save and restore (a terminal in another folder). Both fall to the
  matching by program.

## Alternatives not chosen

| Alternative | Why not |
|---|---|
| Leave open windows where they are and only insert the started ones next to their neighbours of the snapshot | Discussed and withdrawn: the owner wants the whole snapshot in its recorded order, also for windows that stayed open. |
| A unique identifier per window from the compositor | Not offered by the protocol version in use; whether a newer one offers it on the target system is not checked. It would cover only windows that stay open, not restarted programs. |
| Identify a window by its process | The protocol does not name the process of a window, and one process owns several windows (web app, terminal). |
| Match files by the full path | A window title carries the file name only. |
| Change `reorder_windows()` to activate the other windows itself | It would change a tested function and its contract ("windows outside the snapshot are not touched"); the new step is a function of its own after it. |

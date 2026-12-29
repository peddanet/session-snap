# 0003 — The input stays locked until the windows are arranged

Date: 29 December 2026. Release: the one after 2.4.4. Status: in force. Replaces the part of
[0002](0002-arrange-windows-after-preview-frames.md) that says *who* arranges the windows;
the order of the steps (frames first, arranging after) stays.

## Context

Since 2.3.3 the preview process arranged the windows after the frames, detached from the
restore. The progress display that locks the input closed when the programs were started.
Three runs of 28 and 29 December 2026, taken from the log:

| Run | Entries | Locked | Frames | Arranging | After the lock |
|---|---|---|---|---|---|
| 28 Dec, 13:39 | 59 | 24 s | 7 s | 16 s | 23 s |
| 29 Dec, 15:48 | 67 | 34 s | 14 s | 22 s | 36 s |
| 29 Dec, 15:57 | 64 | 27 s | 11 s | 14 s | 24 s |

During the time after the lock every window was activated once. The owner worked again by
then, and windows came to the front under his hands.

## Decision

`restore` starts the preview process as before, but without the order file. The process
writes its progress to `preview-status.json` in the state folder (`preview --status-file`).
`restore` waits for the frames with the progress display still open (`wait_for_frames()`)
and then arranges the windows itself (`_apply_order()`), in the saved order or, with the
order of the start, in the order of the start. Only then the display closes. After a time
limit (`frames_timeout()`) the windows are arranged without the report.

## Consequences

- When the display closes, no window is activated any more. The preview process only
  watches the VLCs for their first play after that.
- The lock lasts longer by the time of the frames and the arranging; the whole restore
  takes the same time.
- The arranging runs in the restore again, with its progress in the display, as before
  2.3.3; the display releases the keyboard during the activations, as it always did.
- `preview --order-from` and `order_from_file()` stay for a preview process started by
  hand; `restore` does not use them.

## Alternatives not chosen

| Alternative | Why not |
|---|---|
| Keep the display open and let the preview process arrange the windows | The display has to release the keyboard during the activations; only the process that owns it can do that |
| Make the frames while the programs are still being started | Larger change of the tested start loop; to be decided after the effect of this step is measured |
| Shorter pause between two activations | The pause is what lets a paused VLC draw its frame; not to be changed without a measurement |

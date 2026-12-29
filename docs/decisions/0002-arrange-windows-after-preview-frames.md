# 0002 — Arrange the windows after the VLC preview frames

Date: 25 December 2026. Release: 2.3.3. Status: in force.

## Context

Since 2.3.0 a background process (`session-snap preview`) gives every restored paused VLC a
frame from the middle. In large restores most windows still showed the VLC cone, in the
player and in the window overview, although the log reported a frame for every VLC.

All runs of 25 December 2026 were reconstructed from the log. Runs with an arranging pass
(activation of every window in the saved Alt-Tab order) *after* the preview showed the
frames; runs in which the windows were arranged *before* the preview did not. A manual
arranging pass after a finished restore produced all 27 frames.

Measured cause: a paused VLC 3.0.20 draws the frame it played only when its window is
activated after that frame was played.

## Decision

When a restore uses the saved Alt-Tab order and has VLC previews to make, `restore` does
not arrange the windows itself. It writes the entries to
`~/.local/state/session-snap/order-after-preview.json` and passes the file to the preview
process (`preview --order-from FILE`). That process arranges the windows once, after the
frames. If the preview process cannot be started, `restore` arranges the windows as before.

## Consequences

- No additional pass: the one arranging pass moved behind the frames. The restore itself
  ends earlier, the order is complete a few seconds later.
- During those seconds the Alt-Tab order is the order of creation.
- The preview process needs the window functions of the compositor for this step; without
  them the frames are made but appear in the overview only after a window was activated.
- A failure of the arranging step is logged and does not stop the watching of the players.

## Alternatives not chosen

| Alternative | Why not |
|---|---|
| A second arranging pass after the preview, in addition to the first | Makes the restore longer; the owner had asked for no heavier restore |
| Activate each window right after its own frame | Destroys the saved Alt-Tab order |
| Another video output of VLC | Proposed earlier but never tested: the option appears in no logged start |

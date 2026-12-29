#!/usr/bin/env python3
"""Draws the two timing figures of docs/engineering-report.md.

Needs matplotlib and numpy (not dependencies of session-snap). Run in docs/images:

    python3 preview_timing.py

RUN holds the preview lines of one restore from the log (26 Dec 2026, 01:12): seconds
since the preview process started, the logged wait "plays after N s", and whether the
video stayed black. The second figure is schematic: SEEK_DELAY and FIRST_FRAME are
assumed values that only illustrate the mechanism.
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402  pylint: disable=wrong-import-position
import numpy as np               # noqa: E402  pylint: disable=wrong-import-position

RUN = [(0.801, 0.4, False), (0.808, 0.4, False), (0.82, 0.4, False), (0.937, 0.5, False),
       (1.038, 0.6, False), (1.151, 0.7, False), (1.151, 0.7, False), (1.469, 1.0, False),
       (2.215, 0.4, False), (2.601, 0.5, False), (2.633, 0.8, False), (2.642, 0.8, False),
       (2.66, 0.7, False), (2.734, 0.5, False), (2.927, 0.7, False), (3.215, 0.7, False),
       (3.606, 0.3, False), (4.218, 0.4, False), (4.355, 0.7, False), (4.416, 0.8, False),
       (4.47, 0.8, False), (4.604, 0.9, False), (4.758, 0.8, False), (5.191, 0.9, False),
       (5.337, 0.7, False), (5.488, 0.2, True), (6.192, 0.8, False)]
FOUND, REPORTED = 0.407, 7.208      # players found, all frames reported
TARGET, SEEK_DELAY, FIRST_FRAME, END = 8.25, 0.25, 1.6, 3.2
BLUE, RED, GREEN = "#2c5d8a", "#c0392b", "#27ae60"


def figure_run() -> None:
    """One bar per VLC: from Play until its position moved."""
    fig, axis = plt.subplots(figsize=(9, 3.4))
    for end, wait, black in RUN:
        colour = RED if black else BLUE
        axis.plot([end - wait, end], [wait, wait], color=colour, lw=2.2, solid_capstyle="butt")
        axis.plot(end, wait, "o", color=colour, ms=4)
    axis.axvline(FOUND, color="gray", ls=":", lw=1)
    axis.text(FOUND + 0.05, 1.07, "27 players found", fontsize=8, color="gray")
    axis.axvline(REPORTED, color="gray", ls=":", lw=1)
    axis.text(REPORTED - 0.1, 1.07, "all frames reported", fontsize=8, color="gray", ha="right")
    axis.annotate("demanding 4K/60 video:\n'plays after 0.2 s', no frame", xy=(5.488, 0.2),
                  xytext=(3.6, 0.05), fontsize=8, color=RED,
                  arrowprops={"arrowstyle": "->", "color": RED})
    axis.set_xlabel("seconds since the preview process started (run of 26 Dec 2026, 01:12)")
    axis.set_ylabel("wait from Play until\nthe position moved [s]")
    axis.set_ylim(0, 1.15)
    axis.set_xlim(0, 7.6)
    axis.grid(alpha=.25)
    axis.set_title("Preview process: one bar per VLC, eight at a time (from the log)", fontsize=10)
    fig.tight_layout()
    fig.savefig("preview-timing-run.png", dpi=130)


def position(time: np.ndarray) -> np.ndarray:
    """Reported position of a player whose seek arrives late.

    Args:
        time: Seconds since the seek.

    Returns:
        The position in seconds.
    """
    return np.where(time < SEEK_DELAY, 0,
                    np.where(time < FIRST_FRAME, TARGET, TARGET + (time - FIRST_FRAME)))


def figure_seek() -> None:
    """Why the late seek was taken for playing, before and after the correction."""
    fig, axes = plt.subplots(2, 1, figsize=(9, 4.4), sharex=True)
    time = np.linspace(0, END, 600)
    cases = [("2.4.0: the jump of the late seek is taken for playing", SEEK_DELAY),
             ("2.4.1: only movement past the seek target counts", FIRST_FRAME + 0.1)]
    for axis, (title, counted) in zip(axes, cases):
        pause = counted + 1.0
        shown = np.where(time > pause, position(np.array([pause]))[0], position(time))
        axis.plot(time, shown, color=BLUE, lw=2)
        axis.axhline(TARGET, color="gray", ls=":", lw=1)
        axis.text(END - 0.02, TARGET - 1.0, "seek target", fontsize=8, color="gray", ha="right")
        axis.axvline(counted, color=GREEN, lw=1.2)
        axis.text(counted + 0.02, 2.2, "counted as\n'plays'", fontsize=8, color=GREEN)
        axis.axvline(pause, color=RED, lw=1.2)
        axis.text(pause + 0.02, 2.2, "Pause", fontsize=8, color=RED)
        axis.axvspan(FIRST_FRAME, END, color="#f1c40f", alpha=.12)
        axis.text(FIRST_FRAME + 0.03, 5.2, "frames are drawn\nfrom here on", fontsize=8, color="#7d6608")
        axis.set_ylabel("reported\nposition [s]")
        axis.set_title(title, fontsize=9.5, loc="left")
        axis.set_ylim(-0.5, 10.5)
    axes[1].set_xlabel("seconds since Seek (schematic; seek delay and time to the first frame are assumed)")
    fig.tight_layout()
    fig.savefig("preview-timing-seek.png", dpi=130)


if __name__ == "__main__":
    figure_run()
    figure_seek()

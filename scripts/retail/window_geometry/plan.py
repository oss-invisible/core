"""What each launch of the window-geometry capture measures (pure: no browser, no Windows).

The capture measures the maximized window and what a page reads in it. The restored-window steps (Juggler's resize, the grid of
restored windows) left with the feature they measured. Per job (one display scale):

  launch a (first reached resolution)  `maximized` and the sixteen ROUND5_STEPS (element fullscreen and F11-style fullscreen from
                                       the maximized window, the iframes, the iframes under two transforms, two popups, the
                                       second popup beside the first, the page zoom by real keys, a real drag with the OS mouse, `rollup`, what a
                                       press or a wheel does while a popup is open, `popup_sizes`, the popups window.open opens with each of nine
                                       features, `stencil`, the WebGL stencil masks a page reads after it sets them, and,
                                       last, `edge_probe`)
  launch b (same resolution)           the same seventeen steps
  launch f (first reached resolution)  `popup_fresh`, then `maximized`: a launch with a fresh profile whose first step runs before anything
                                       moves, resizes or maximizes the main window; compared with nothing
  launch a at every other accepted     `maximized` only
  resolution
  launch p (and q when no display      `maximized`, with layout.css.devPixelsPerPx = the scale, at 100% display scale; the
            launch could be made)      ROUND5_STEPS too when no display launch could be made (p and q are then the pair)
  launch m (every resolution Windows   `maximized` only: the maximized UI height as a function of the work area
            offers, at the job's scale)
  launch m with devPixelsPerPx 0.75    `maximized` only, in the job of scale 1 (CSS screens 2560x1440 and 3840x2160)
  and 0.5
"""
from __future__ import annotations

from typing import List, Sequence

#: The step every a, b, p and q launch takes (the determinism check compares exactly these).
CORE_STEPS = ("maximized",)
#: The steps round 5 adds to the two launches the judge compares (a and b; p and q where no display launch could be made), in
#: the order they run: element fullscreen (a real click on a button) and F11-style window fullscreen from the maximized window
#: (`fullscreen_max_*`, `f11_max_*`), a same-origin and a cross-site iframe (`iframes_max`), the same two origins under two CSS
#: transforms (`iframes_transformed`), two popups (`popup`, and `popup_pos` with left and top), `popup_second`, the second of two popups
#: open at once (printed, not judged), `zoom`, the page zoom of the maximized window by real keys (printed, not judged; round 9), and
#: `drag`, a real drag with the OS mouse from the top document into a frame of another site and into the top document (printed,
#: not judged), and `rollup`, after it, twelve real-input cases of what a press or a wheel event does while a select's dropdown, a
#: datalist's popup or the context menu is open, and five more with the select in a frame of another site (printed, not judged; round
#: 10), `popup_sizes`, popups opened by a real click with each of nine window.open features (a tab for "") read at their first script,
#: 1.0 s after load and settled (printed, not judged), and `stencil`, the WebGL stencil masks a page reads after it sets them
#: (printed, not judged), and `edge_probe`, the very last (printed, not judged; round 12). `popup_sizes` loads the main page again (the steps before it leave the page of the launch), `stencil` leaves it
#: for its own page.
#: A step is a full record, or `{"not_possible": <reason>}` (this browser did not allow it); the judge prints the reason.
ROUND5_STEPS = ("fullscreen_max_in", "fullscreen_max_out", "f11_max_in", "f11_max_out", "iframes_max", "iframes_transformed", "popup",
                "popup_second", "popup_pos", "popup_move_resize", "zoom", "drag", "rollup", "popup_sizes", "stencil", "edge_probe")
#: Steps of launches a and b that are recorded and printed, and compared a with b, but not judged on their values: a difference is
#: printed, a missing record is red. `popup_second`: the second popup, opened while the first stays open (where Windows puts it).
#: `popup_move_resize`: a popup resized and moved by calls on its window, its sizes and positions read after each (round 9).
#: `zoom`: the page zoom reached by Ctrl+= , Ctrl+- and Ctrl+0, read as devicePixelRatio (round 9).
#: `drag`: the events of two real drags, as the pages that hear them record them.
#: `rollup`: for each case, the events the page heard, the popups' states after each press, release or wheel, and the scroll; for the
#: cases with the select in a frame of another site, the events of the frame and of the top document.
#: `popup_sizes`: for each of nine window.open features, whether a window or a tab opened, what the popup read at its first script, 1.0 s
#: after load and settled, and its window's rects.
#: `stencil`: for each WebGL context, the renderer and what each step reads of the stencil masks.
#: `edge_probe`: the press on the anchor's last device pixel and a plain click on a button, each with the evidence of a stuck input.
PRINTED_STEPS = ("popup_second", "popup_move_resize", "zoom", "drag", "rollup", "popup_sizes", "stencil", "edge_probe")
#: Launch f, at the first reached resolution of each job, and its step: a fresh profile (an empty folder: no xulstore.json), a popup opened
#: from the main window as it came up (with width and height, and with the feature `popup` alone) and again after two resizes of it. `popup_fresh` runs before `maximized` and is printed, not judged;
#: launch f is compared with no other launch, and a missing record is red.
FRESH_LAUNCH, FRESH_STEPS = "f", ("popup_fresh",)
#: The steps the a/b (p/q) determinism check compares and judges.
COMPARED_STEPS = CORE_STEPS + tuple(s for s in ROUND5_STEPS if s not in PRINTED_STEPS)
MAXIMIZED_ONLY = ("maximized",)

#: devPixelsPerPx of the maximized-only launches of the job of scale 1: CSS screens 2560x1440 and 3840x2160 at 1920x1080.
DEVPX_VALUES = (0.75, 0.5)
#: devPixelsPerPx of the maximized-only launches of the job of scale 1 that take `browser.uidensity` = 0 as a USER value (the full bar at any height: auto-compact only runs when the user has set no value): the
#: layout scales 2.25 and 1.75 on a 1920x1080 display at 100%, whose apd (app units per device pixel, lround(60 / scale)) are 27 and 34, the two that no capture of the chrome above the page has had (round 15).
#: The derived chrome there is 189 and 149 device pixels (``(5040 + border_au) / apd``: 5094 / 27 and 5074 / 34).
DEVPX_FULL_BAR_VALUES = (2.25, 1.75)
#: Launch letters the request may not name: derived (p, q), the every-resolution launch (m) and the fresh-profile launch (f).
RESERVED_LAUNCHES = ("p", "q", "m", "f")


def round5_of(mode: str) -> tuple:
    """The round 5 steps a launch of this mode takes when it is compared: a display launch takes all of them, a derived one (p, q)
    the judged ones."""
    return ROUND5_STEPS if mode == "display" else tuple(s for s in ROUND5_STEPS if s not in PRINTED_STEPS)


def derived_steps(display_launches_made: bool) -> List[str]:
    """The steps of a derived launch (p, q): the core step; the round 5 steps too when p and q are the pair the judge compares."""
    return list(CORE_STEPS if display_launches_made else COMPARED_STEPS)


def steps_for(launch: str, launches: Sequence[str], first_reached: bool) -> List[str]:
    """The steps of a display launch: the core step, and the round 5 steps on the two launches the judge compares (the first two
    of the request, at the first reached resolution)."""
    if launch == FRESH_LAUNCH:
        return list(FRESH_STEPS + CORE_STEPS) if first_reached else list(CORE_STEPS)
    steps = list(CORE_STEPS)
    if first_reached and launch in launches[:2]:
        steps += ROUND5_STEPS
    return steps


def devpx_label(value: float) -> str:
    return "%g" % value

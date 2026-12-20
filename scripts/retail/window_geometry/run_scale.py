"""The job entry point: one display scale, every launch, written under OUT/dpr<x>/.

    python scripts/retail/window_geometry/run_scale.py --install DIR --build build.json --request FILE --dpr 1.25 --out DIR

For each resolution of the request that the display accepts at this scale (resolution set, then the scale, read
back; a scale Windows does not reach gets no display launch at all): the first accepted resolution gets every launch
of the request (a, b, ...; the judge compares them; plan.py says which steps each takes), every other accepted resolution
gets launch "a" only. The first accepted resolution also gets launch "f": a fresh profile whose first step, `popup_fresh`, runs
before anything moves, resizes or maximizes the main window (plan.py). Then the display goes back to 100% and the derived launches run with layout.css.devPixelsPerPx = the
scale: "p", and "q" too when no display launch could be made (so the derived path is compared with itself); in the job of scale 1
also two launches "m" with devPixelsPerPx 0.75 and 0.5, and two with 2.25 and 1.75 and browser.uidensity 0. Last, for every resolution Windows offers: set it, then the scale, and
when the scale is in force launch "m" and record the maximized step alone (skipped for lack of time past TIME_BUDGET_SECONDS).
Layout:

    OUT/dpr<x>/<width>x<height>/<launch>/raw.json      and      OUT/dpr<x>/meta.json

(the devPixelsPerPx launches "m" live in folders m_dppx<value>, and those with the user value browser.uidensity 0 in m_dppx<value>_uidensity0). A scale Windows would not take is recorded
(`dpi_reached: false`, with the reason) and is not an error here.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import display  # noqa: E402
import measure  # noqa: E402
import plan  # noqa: E402
import request as request_file  # noqa: E402
import capture_request  # noqa: E402

#: The job has 30 minutes (the workflow). The jobs of round 7, with the restored-window steps and the grid still in them, took 4 to
#: 11 minutes; the launches that matter run first, the every-resolution launches stop here, leaving the minutes the setup, the
#: last launch and the upload need.
TIME_BUDGET_SECONDS = 20 * 60

MARIONETTE_EXCEPTION = (
    "This capture launches retail Firefox with -marionette, unlike retail-capture.yml (plain launch), because "
    "maximizing the window, reading the chrome (the window state, the browser's rectangle) and window fullscreen need "
    "chrome-privileged script (and so MOZ_REMOTE_ALLOW_SYSTEM_ACCESS=1, which Marionette requires for it; no other MOZ_* "
    "variable). Proof that Marionette does not change the frame: at every scale reached live, the maximized geometry "
    "measured here must equal invisible_core WINDOW_FRAME_BY_DPR and declared_maximized_ui (measured from plain launches) "
    "exactly, or the scale is not valid (judge.py).")
COMMAND_IN_WORDS = (
    "Per scale: set each requested resolution, then the Windows display scale (DisplayConfig -3/-4), read the "
    "effective DPI back; launch retail Firefox -no-remote -profile <fresh dir> -marionette <page>; maximize the "
    "window, move the mouse, record (with what the page read at parse, DOMContentLoaded, the first and second animation frame "
    "and load); from the maximized window, element fullscreen by a real click and F11-style fullscreen, "
    "a same-origin and a cross-site iframe, the same two origins under two CSS transforms, and two popups opened by a real "
    "click, a real drag with the OS mouse from the top document into a frame of another site and "
    "into the top document, what a real press or wheel does while a select's dropdown, a datalist's popup or the context menu is open (and "
    "the select in a frame of another site), the popups window.open opens with nine sets of features, and the WebGL stencil masks a page "
    "reads after it sets them; and, in a launch of its own with a fresh profile, a popup opened from the main window as it came up and "
    "again after two resizes of it. Every resolution Windows offers: launch m, maximized only. Last, 100% scale and layout.css.devPixelsPerPx = the "
    "scale (launches p and q), and in the job of scale 1 devPixelsPerPx 0.75 and 0.5 (launch m).")
PROOF_RULE = ("judge.py: launch a equals launch b (p equals q) on every step, the fullscreen, popup and iframe steps among them; "
              "a step of round 5 is a record or not possible with its reason; at every scale reached live the "
              "maximized step equals WINDOW_FRAME_BY_DPR and declared_maximized_ui; what the pages read in their first moments "
              "is printed and not judged.")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def folder(resolution: Sequence[int]) -> str:
    return f"{resolution[0]}x{resolution[1]}"


def launches_for(request: Dict[str, Any], first: bool) -> List[str]:
    """Every launch at the first accepted resolution, the first launch alone at the others."""
    return request["launches"] if first else request["launches"][:1]


def reached(shown: Dict[str, Any]) -> bool:
    """The resolution was set (or none asked) and the scale is the one in force."""
    resolution = shown.get("resolution")
    return bool(shown.get("dpi_reached")) and (resolution is None or bool(resolution.get("ok")))


def why_not(shown: Dict[str, Any]) -> str:
    """Why a resolution got no display launch: the resolution was not set, or the scale was not reached."""
    resolution = shown.get("resolution") or {}
    if not resolution.get("ok"):
        return f"resolution not set (code {resolution.get('code')}, now {resolution.get('current')})"
    return str(shown.get("reason"))


def derived_launches(display_launches_made: bool) -> List[str]:
    """p alone when a display launch was compared with another; p and q when the derived path has only itself."""
    return ["p"] if display_launches_made else ["p", "q"]


def run(install_dir: Path, build: Dict[str, Any], request: Dict[str, Any], dpr: float, out: Path) -> int:
    started = time.monotonic()
    display.enable_dpi_awareness()
    base = out / f"dpr{capture_request.label(dpr)}"
    problems, raws = 0, []

    def take(resolution: Sequence[int], launch: str, shown: Dict[str, Any], mode: str = "display", prefs: Optional[dict] = None,
             steps: Sequence[str] = plan.CORE_STEPS, subfolder: Optional[str] = None) -> None:
        nonlocal problems
        raw = measure.measure(install_dir, dpr, launch, resolution, shown, build, mode, prefs, steps_wanted=steps)
        written = measure.write_raw(raw, base / folder(resolution) / (subfolder or launch))
        raws.append(written)
        problems += raw["error"] is not None or raw["processes_left"] != 0
        print(f"dpr {dpr} {folder(resolution)} {subfolder or launch}: error={raw['error']} left={raw['processes_left']} "
              f"dpi_reached={shown.get('dpi_reached')} steps={sorted(raw['steps'])} t={time.monotonic() - started:.0f}s", flush=True)

    shown_by_resolution: Dict[str, Dict[str, Any]] = {}
    skipped: Dict[str, str] = {}
    accepted: List[List[int]] = []  # the resolution was set and the scale reached
    settable: List[List[int]] = []  # the resolution was set, whatever the scale
    offered: Any = None
    for resolution in request["resolutions"]:
        shown = display.apply(dpr, tuple(resolution))
        shown_by_resolution[folder(resolution)] = shown
        offered = offered if isinstance(offered, list) else shown.get("offered_resolutions")
        if shown["resolution"].get("ok"):
            settable.append(resolution)
        if reached(shown):
            accepted.append(resolution)
            first = len(accepted) == 1
            for launch in launches_for(request, first):
                take(resolution, launch, shown, steps=plan.steps_for(launch, request["launches"], first))
            if first:  # launch f: a fresh profile, a popup from the window as it came up and after two resizes of it
                take(resolution, plan.FRESH_LAUNCH, shown, steps=plan.steps_for(plan.FRESH_LAUNCH, request["launches"], first))
        else:
            skipped[folder(resolution)] = why_not(shown)
    # The derived path: 100% display scale, the scale as a preference.
    first_resolution = (settable or [display.current_resolution()])[0]
    derived = display.apply(1.0, tuple(first_resolution))
    derived["dpr"] = dpr
    shown_by_resolution["derived"] = derived
    for launch in derived_launches(bool(accepted)):
        take(first_resolution, launch, derived, "devPixelsPerPx", {"layout.css.devPixelsPerPx": "%g" % dpr},
             steps=plan.derived_steps(bool(accepted)))
    if float(dpr) == 1.0:
        for value in plan.DEVPX_VALUES:
            label = plan.devpx_label(value)
            take(first_resolution, "m", dict(derived, devPixelsPerPx=value), "devPixelsPerPx", {"layout.css.devPixelsPerPx": label},
                 steps=plan.MAXIMIZED_ONLY, subfolder=f"m_dppx{label}")
        for value in plan.DEVPX_FULL_BAR_VALUES:  # the full bar by the user's own density: folders m_dppx<value>_uidensity0
            label = plan.devpx_label(value)
            take(first_resolution, "m", dict(derived, devPixelsPerPx=value), "devPixelsPerPx", {"layout.css.devPixelsPerPx": label, "browser.uidensity": 0},
                 steps=plan.MAXIMIZED_ONLY, subfolder=f"m_dppx{label}_uidensity0")
    # Every resolution Windows offers, at this scale: the maximized step alone.
    for resolution in (offered if isinstance(offered, list) else []):
        name = folder(resolution)
        if time.monotonic() - started > TIME_BUDGET_SECONDS:
            skipped[name] = "time budget"
            continue
        shown = display.apply(dpr, tuple(resolution))
        shown_by_resolution["m_" + name] = shown
        if reached(shown):
            take(resolution, "m", shown, steps=plan.MAXIMIZED_ONLY)
        else:
            skipped[name] = why_not(shown)
    meta = {"format": "retail-window-geometry-meta/2", "dpr": dpr, "date_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "firefox_version": build.get("firefox_version"), "build_id": build.get("build_id"),
            "installer_sha256": build.get("installer_sha256"), "command_in_words": COMMAND_IN_WORDS,
            "marionette_exception": MARIONETTE_EXCEPTION, "proof_rule": PROOF_RULE, "display": shown_by_resolution,
            "skipped_resolutions": skipped, "seconds": round(time.monotonic() - started),
            "raw_sha256": {p.relative_to(base).as_posix(): sha256(p) for p in sorted(raws)}}
    (base / "meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 1 if problems else 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--install", type=Path, required=True)
    ap.add_argument("--build", type=Path, required=True)
    ap.add_argument("--request", type=Path, default=request_file.REQUEST)
    ap.add_argument("--dpr", type=float, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    request = request_file.load(args.request)
    if args.dpr not in [float(d) for d in request["dpr"]]:
        print(f"run_scale: dpr {args.dpr} is not in the request", file=sys.stderr)
        return 2
    return run(args.install.resolve(), json.loads(args.build.read_text(encoding="utf-8")), request, args.dpr, args.out)


if __name__ == "__main__":
    raise SystemExit(main())

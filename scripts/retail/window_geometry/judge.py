"""The one verdict of the window-geometry capture: reads every downloaded artifact, prints a table, exits 1 when red.

    python scripts/retail/window_geometry/judge.py --in DIR [--request FILE]

Red when:
  * a scale of the request has no run, a run has an error or leaves a process of the install folder alive, a run lacks
    a step of its launch (a, b, p, q: maximized; m: maximized; and, in the two launches that are compared, the steps of
    plan.ROUND5_STEPS: fullscreen, F11-style fullscreen, iframes, popups; popup_second, popup_move_resize, zoom, drag, rollup, popup_sizes and stencil are printed, not judged). A step of round 5 that is
    `{"not_possible": <reason>}` is complete when it has a non-empty reason, which is printed;
  * launch a differs from launch b (launch p from q) at a resolution that has both, on any number of those steps (the diff is
    printed; the steps of plan.PRINTED_STEPS, `popup_second`, `popup_move_resize` and `zoom`, are compared and printed but not judged on their values). What a page or a frame read in its first moments (`early`: the frames of round 7, the maximized window's page and
    the popups' pages of round 8) is not part of it: it is printed per moment next to the settled reading and the window's client
    origin, and the differences between launch a and launch b (the timing `now` left out) are printed, never red;
  * at every scale reached live (display mode), at every resolution, the MAXIMIZED step is not exactly what the core declares
    (invisible_core, read from the source of this checkout by frame_table.py): the invisible border (GetWindowRect width
    minus work-area width, halved), screenX = round-half-up(-border / dpr) and round(mozInnerScreenY * the scale a page lives, 60 / apd(dpr)) =
    declared_maximized_ui(frame, the measured screen.availHeight in CSS px), i.e. the density rule, which depends on the
    window size. This is also the proof that Marionette does not change the frame.
A scale Windows would not take is "not reachable live: derived path" and is not red by itself.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import frame_table  # noqa: E402
import plan  # noqa: E402
import request as request_file  # noqa: E402
import rollup_record  # noqa: E402
import stencil_record  # noqa: E402
import surfaces  # noqa: E402

STEPS = plan.CORE_STEPS
EXTRA = plan.ROUND5_STEPS


def half_up(value: float) -> int:
    """Rounding as Gecko does it for these values: halves go up."""
    return math.floor(value + 0.5)


def leaves(value: Any, path: str = "") -> Dict[str, Any]:
    if isinstance(value, dict):
        return {k: v for key, item in value.items() for k, v in leaves(item, f"{path}.{key}" if path else key).items()}
    if isinstance(value, list):
        return {k: v for i, item in enumerate(value) for k, v in leaves(item, f"{path}[{i}]").items()}
    return {path: value}


def differences(a: Dict[str, Any], b: Dict[str, Any]) -> List[Tuple[str, Any, Any]]:
    la, lb = leaves(a), leaves(b)
    return [(k, la.get(k), lb.get(k)) for k in sorted(set(la) | set(lb)) if la.get(k) != lb.get(k)]


def derived(step: Dict[str, Any], dpr: float) -> Dict[str, Any]:
    """The numbers of a step the verdict and the table are made of (device pixels unless it says CSS)."""
    native, chrome, content = step["native"], step["chrome"], step["content"]
    left, top, right, bottom = native["window_rect"]
    scale = frame_table.effective_scale(dpr)  # a page converts a device size by it (the work area); a window position by dpr
    work = native["work_rect"]
    client = native["client_rect"]
    origin_x, origin_y = native["client_origin"]
    client_right, client_bottom = origin_x + client[2] - client[0], origin_y + client[3] - client[1]
    ui = (origin_y - top) + half_up(chrome["stack"]["y"] * chrome["devicePixelRatio"])
    screen = content.get("screen") or {}
    return {"border": ((right - left) - (work[2] - work[0])) / 2,
            "border_left": origin_x - left, "border_right": right - client_right, "border_bottom": bottom - client_bottom,
            "ui": ui, "position_dev": [left, top], "position_css": [left / dpr, top / dpr],
            "outer_minus_inner_css": [content["outerWidth"] - content["innerWidth"], content["outerHeight"] - content["innerHeight"]],
            "screen_xy": [content["screenX"], content["screenY"]],
            "moz_inner_screen": [content["mozInnerScreenX"], content["mozInnerScreenY"]],
            "events": [content["events"]["count"], content["events"]["dx"], content["events"]["dy"]],
            "page_inner": [content["innerWidth"], content["innerHeight"]], "page_outer": [content["outerWidth"], content["outerHeight"]],
            "screen_wh": [screen.get("width"), screen.get("height")], "event_dxdy": [content["events"]["dx"], content["events"]["dy"]],
            "client_rect": list(client), "window_rect": [left, top, right, bottom],
            "work_css": [(work[2] - work[0]) / scale, (work[3] - work[1]) / scale]}


def check_maximized(run: Dict[str, Any], table: Dict[float, Any]) -> List[Tuple[str, str, Any, Any, bool]]:
    """(name, what, got, expected, ok) for the three comparisons with what the core declares."""
    dpr = float(run["dpr_asked"])
    frame = table[dpr]
    content = run["steps"]["maximized"]["content"]
    d = derived(run["steps"]["maximized"], dpr)
    screen_x = content["screenX"]
    ui = half_up(content["mozInnerScreenY"] * frame_table.effective_scale(dpr))
    avail = content["screen"]["availHeight"]
    want_x, want_ui = half_up(-frame.border / dpr), frame_table.declared_maximized_ui(frame, avail)
    return [("border", "(GetWindowRect width - rcWork width) / 2", d["border"], frame.border, d["border"] == frame.border),
            ("screenX", "round-half-up(-border / dpr)", screen_x, want_x, screen_x == want_x),
            ("maximized_ui", f"round(mozInnerScreenY * effective scale) at availHeight {avail}", ui, want_ui, ui == want_ui)]


def name_of(run: Dict[str, Any]) -> str:
    label = f" {run['dev_px_per_px']}" if run["mode"] == "devPixelsPerPx" and run.get("dev_px_per_px") else ""
    return f"dpr {run['dpr_asked']:g} {run['resolution'][0]}x{run['resolution'][1]} launch {run['launch']} ({run['mode']}{label})"


def required_steps(run: Dict[str, Any], compared: bool = False) -> Tuple[str, ...]:
    """The steps a launch must have: launch m takes the maximized step alone; a launch that is compared with another (a with
    b, p with q) takes the round 5 steps too."""
    if run["launch"] == "m":
        return plan.MAXIMIZED_ONLY
    if run["launch"] == plan.FRESH_LAUNCH:  # compared with no other launch
        return plan.FRESH_STEPS + STEPS
    return STEPS + plan.round5_of(run["mode"]) if compared else STEPS


def compared_runs(runs: Iterable[Dict[str, Any]]) -> set:
    """The ids of the runs that are compared: the first two launches of a resolution (display launches other than m) and
    the first two derived launches (p, q) of a scale; a launch alone is compared with nothing."""
    groups: Dict[Tuple[float, tuple, str], List[Dict[str, Any]]] = {}
    for run in runs:
        if run.get("mode") == "display" and run.get("launch") not in ("m", plan.FRESH_LAUNCH):
            kind = "display"
        elif run.get("mode") == "devPixelsPerPx" and run.get("launch") in ("p", "q"):
            kind = "derived"
        else:
            continue
        groups.setdefault((float(run["dpr_asked"]), tuple(run["resolution"]), kind), []).append(run)
    return {id(r) for group in groups.values() if len(group) >= 2 for r in sorted(group, key=lambda r: r["launch"])[:2]}


#: The number of moments of a step made of moments (a step whose records are a list of moments, not one window record).
MOMENT_COUNT = {"zoom": 3, "popup_move_resize": 4}
#: The drops of the `drag` step, each a record of one real drag.
DRAG_DROPS = ("frame", "top")


def step_is_complete(step: Any, name: Any = None) -> bool:
    """A step with its window record, or one the capture says was not possible with a reason. A step of moments (`zoom`) is complete
    when each of its moments is."""
    if not isinstance(step, dict):
        return False
    if "probe" in step:  # edge_probe: the evidence before anything, the a_edge_in case, and the plain click
        probe, case = step["probe"], step.get("case")
        return (isinstance(step.get("before"), dict) and isinstance(case, dict) and isinstance(probe, dict)
                and (isinstance(case.get("summary"), dict) and isinstance(case.get("events"), list)
                     or (isinstance(case.get("not_possible"), str) and bool(case["not_possible"].strip())))
                and ((all(isinstance(probe.get(k), dict) for k in ("before", "after", "after_1s")) and isinstance(probe.get("events"), list))
                     or (isinstance(probe.get("not_possible"), str) and bool(probe["not_possible"].strip()))))
    if "phases" in step:  # popup_fresh: each phase is the main window and its popup, or not possible with a reason
        phases = step["phases"]
        return (isinstance(phases, dict) and sorted(phases) == sorted(surfaces.FRESH_PHASES)
                and all(isinstance(p, dict) and ((isinstance(p.get("main"), dict) and isinstance(p.get("popup"), dict)
                                                  and all(isinstance(p["popup"].get(k), dict) for k in ("early", "at_1s", "settled_reading")))
                                                 or (isinstance(p.get("not_possible"), str) and bool(p["not_possible"].strip())))
                        for p in phases.values()))
    if "variants" in step:  # popup_sizes: each variant is a record of its popup, or not possible with a reason
        variants = step["variants"]
        names = [name for name, _ in surfaces.POPUP_SIZES_VARIANTS]
        return (isinstance(variants, dict) and sorted(variants) == sorted(names)
                and all(isinstance(v, dict) and (all(isinstance(v.get(k), dict) for k in ("early", "at_1s", "settled_reading")) and "kind" in v
                                                 or (isinstance(v.get("not_possible"), str) and bool(v["not_possible"].strip())))
                        for v in variants.values()))
    if "contexts" in step:  # stencil: each of the four contexts, whole or `no webgl` / `no webgl2`
        return stencil_record.is_complete(step["contexts"])
    if "cases" in step:  # rollup: each case is a record with its summary, or not possible with a reason
        cases = step["cases"]
        return (isinstance(cases, dict) and sorted(cases) == sorted(rollup_record.CASES)
                and all(isinstance(c, dict) and (isinstance(c.get("summary"), dict) and isinstance(c.get("events"), list)
                                                 or (isinstance(c.get("not_possible"), str) and bool(c["not_possible"].strip())))
                        for c in cases.values()))
    if "drops" in step:  # drag: both drops, each with the events both documents heard
        drops = step["drops"]
        return (isinstance(drops, dict) and sorted(drops) == sorted(DRAG_DROPS)
                and all(isinstance(d, dict) and isinstance(d.get("summary"), dict) and isinstance(d.get("raw"), dict) for d in drops.values()))
    if "moments" in step:
        moments = step["moments"]
        count = MOMENT_COUNT.get(name)
        return (isinstance(moments, dict) and bool(moments) and (count is None or len(moments) == count)
                and all(step_is_complete(m) for m in moments.values()))
    if "not_possible" in step:
        return isinstance(step["not_possible"], str) and bool(step["not_possible"].strip())
    return "window_rect" in (step.get("native") or {})


def chrome_line(step_name: str, step: Dict[str, Any]) -> str:
    """What the chrome says about the window after the step: its inner size, the content top (the stack's y, CSS), the size
    mode and the window state, and Windows' own rects."""
    chrome, native = step["chrome"], step["native"]
    stack = chrome.get("stack") or {}
    return (f"    {step_name} chrome: inner {chrome.get('innerWidth')}x{chrome.get('innerHeight')} stack y {stack.get('y')} "
            f"sizemode {chrome.get('sizemode')} windowState {chrome.get('windowState')} maximized {chrome.get('maximized')} "
            f"native window rect {native.get('window_rect')} client rect {native.get('client_rect')}")


def probe_line(step_name: str, step: Dict[str, Any]) -> Optional[str]:
    """What the page reads that can differ under responsive-design mode (page.html __probe), on one line; None without it."""
    probe = (step.get("content") or {}).get("probe")
    if not probe:
        return None
    screen, found, touch = probe.get("screen") or {}, probe.get("found") or {}, probe.get("touch") or {}
    orientation = screen.get("orientation") or {}
    true_queries = sorted(q for q, v in (probe.get("matches") or {}).items() if v)
    viewport = probe.get("visualViewport")
    return (f"    {step_name} probe: screen {screen.get('width')}x{screen.get('height')} avail {screen.get('availWidth')}x{screen.get('availHeight')} "
            f"at {screen.get('availLeft')},{screen.get('availTop')} colorDepth {screen.get('colorDepth')} "
            f"pixelDepth {screen.get('pixelDepth')} "
            f"orientation {orientation.get('type')}/{orientation.get('angle')} dpr {probe.get('devicePixelRatio')} ; "
            f"matchMedia width {found.get('width')} height {found.get('height')} device-width {found.get('device-width')} "
            f"device-height {found.get('device-height')} aspect-ratio x10000 {found.get('aspect-ratio_x10000')} "
            f"device-aspect-ratio x10000 {found.get('device-aspect-ratio_x10000')} resolution x100 {found.get('resolution_x100')} "
            f"true {true_queries} ; touch maxTouchPoints {touch.get('maxTouchPoints')} ontouchstart {touch.get('ontouchstart')} "
            f"TouchEvent {touch.get('touchEvent')} ; visualViewport "
            + ("none" if viewport is None else " ".join(f"{k} {viewport[k]}" for k in sorted(viewport)))
            + f" ; root client {(probe.get('client') or {}).get('width')}x{(probe.get('client') or {}).get('height')}")


def core_steps_of(run: Dict[str, Any], with_early: bool = False) -> Dict[str, Any]:
    """The steps the a/b comparison is made of. What a page or a frame read in its first moments (`early`: at parse, DOMContentLoaded,
    the two animation frames and load, in a step's `content` and in a frame's `state`) is measured, not judged: it is left out unless
    `with_early`. The chrome's `sizemode` attribute and `sizemode_settled` are information, not judged (a page cannot read them; the window
    state, `windowState` and `maximized`, is what the window is): they are left out and printed by `sizemode_differences`."""
    steps = {name: run["steps"][name] for name in plan.COMPARED_STEPS if name in run["steps"]}
    if with_early:
        return steps
    steps = copy.deepcopy(steps)
    for step in steps.values():
        if isinstance(step, dict):
            step.pop("sizemode_settled", None)
            if isinstance(step.get("chrome"), dict):
                step["chrome"].pop("sizemode", None)
        if isinstance(step, dict) and isinstance(step.get("content"), dict):
            step["content"].pop("early", None)
        for frame in ((step.get("frames") or {}).values() if isinstance(step, dict) else ()):
            if isinstance(frame.get("state"), dict):
                frame["state"].pop("early", None)
    return steps


def sizemode_differences(first: Dict[str, Any], other: Dict[str, Any]) -> List[Tuple[str, Any, Any]]:
    """The differences between two launches in the chrome's `sizemode` attribute and in `sizemode_settled`, in the compared steps: information
    that is printed, never judged."""
    def only_sizemode(run: Dict[str, Any]) -> Dict[str, Any]:
        found: Dict[str, Any] = {}
        for name, step in core_steps_of(run, with_early=True).items():
            if not isinstance(step, dict):
                continue
            if isinstance(step.get("chrome"), dict) and "sizemode" in step["chrome"]:
                found[f"{name}.chrome.sizemode"] = step["chrome"]["sizemode"]
            if "sizemode_settled" in step:
                found[f"{name}.sizemode_settled"] = step["sizemode_settled"]
        return found
    return differences(only_sizemode(first), only_sizemode(other))


def early_differences(first: Dict[str, Any], other: Dict[str, Any]) -> List[Tuple[str, Any, Any]]:
    """The differences between two launches in what the pages and the frames read in their first moments, only: `now` (the time) is
    left out."""
    def without_now(early: Dict[str, Any]) -> Dict[str, Any]:
        return {m: {k: v for k, v in (r.items() if isinstance(r, dict) else []) if k != "now"} for m, r in early.items()}

    def only_early(run: Dict[str, Any]) -> Dict[str, Any]:
        found = {}
        for name, step in core_steps_of(run, with_early=True).items():
            if not isinstance(step, dict):
                continue
            page_early = (step.get("content") or {}).get("early")
            if isinstance(page_early, dict):
                found[f"{name}.content.early"] = without_now(page_early)
            for frame_name, frame in (step.get("frames") or {}).items():
                early = (frame.get("state") or {}).get("early")
                if early is not None:
                    found[f"{name}.frames.{frame_name}.state.early"] = without_now(early)
        return found
    return differences(only_early(first), only_early(other))


def standard_lines(step_name: str, step: Dict[str, Any], dpr: float) -> List[str]:
    """The lines of a step that has the full record of the main window."""
    d = derived(step, dpr)
    return [f"    {step_name}: border L/R/B {d['border_left']}/{d['border_right']}/{d['border_bottom']}  ui {d['ui']}  "
            f"position dev {d['position_dev']} css {d['position_css']}  outer-inner css {d['outer_minus_inner_css']}  "
            f"screenX/Y {d['screen_xy']}  mozInnerScreenX/Y {d['moz_inner_screen']}  events(count,dx,dy) {d['events']}",
            f"    {step_name} page: inner {d['page_inner']} outer {d['page_outer']} screen {d['screen_wh']} "
            f"event dx/dy {d['event_dxdy']} work area css {d['work_css']} native client rect {d['client_rect']} "
            f"window rect {d['window_rect']}",
            chrome_line(step_name, step)]


def popup_lines(step_name: str, step: Dict[str, Any], dpr: float, frame: Any = None) -> List[str]:
    """What a popup says about itself and what Windows says about its window. The core's popup values (window_frame.py) are
    printed beside the measure and are not judged."""
    native, content = step["native"], step["content"]
    left, top, right, bottom = native["window_rect"]
    origin = native["client_origin"]
    client = native["client_rect"]
    client_right, client_bottom = origin[0] + client[2] - client[0], origin[1] + client[3] - client[1]
    model = "" if frame is None else (f" ; core popup_ui {frame.popup_ui} popup_client_top {frame.popup_client_top} "
                                      "(printed, not judged)")
    events = content["events"]
    return [f"    {step_name} (window.open features {step.get('features')!r}): native window rect {[left, top, right, bottom]} "
            f"size dev {right - left}x{bottom - top} client rect {client} client origin {origin} "
            f"window top to client top {origin[1] - top} content top dev {half_up(content['mozInnerScreenY'] * frame_table.effective_scale(dpr))} "
            f"position dev {[left, top]} css {[left / dpr, top / dpr]} "
            f"border L/R/B {origin[0] - left}/{right - client_right}/{bottom - client_bottom}{model}",
            f"    {step_name} page: inner {[content['innerWidth'], content['innerHeight']]} outer "
            f"{[content['outerWidth'], content['outerHeight']]} screenX/Y {[content['screenX'], content['screenY']]} "
            f"screenLeft/Top {[content.get('screenLeft'), content.get('screenTop')]} mozInnerScreenX/Y "
            f"{[content['mozInnerScreenX'], content['mozInnerScreenY']]} dpr {content['devicePixelRatio']} "
            f"events(count,dx,dy) {[events['count'], events['dx'], events['dy']]} screen {content.get('screen') or {}} ; "
            f"windows opened {step.get('windows_opened')} closed {step.get('closed')} settled {step.get('settled')}"]


def second_popup_lines(step_name: str, step: Dict[str, Any], dpr: float) -> List[str]:
    """popup_second: the first popup (p1, kept open) beside the second (p2): screenX/Y and window rect of each, and where Windows put
    p2 against p1 in device px (the stagger Firefox applies is round(22 * scale) when they are within round(4 * scale)). Printed only."""
    first = step.get("first")
    if not isinstance(first, dict):
        return [f"    {step_name} first popup: none recorded"]
    p1_rect, p2_rect = (first.get("native") or {}).get("window_rect"), (step.get("native") or {}).get("window_rect")
    offset = [p2_rect[0] - p1_rect[0], p2_rect[1] - p1_rect[1]] if p1_rect and p2_rect else None
    return [f"    {step_name} first popup {first.get('name')} (window.open features {first.get('features')!r}): screenX/Y "
            f"{[first.get('screenX'), first.get('screenY')]} native window rect {p1_rect} ; second window rect {p2_rect} "
            f"offset of the second from the first, device px {offset} (scale {dpr:g}: stagger {round(22 * dpr)} within {round(4 * dpr)})"]


def printed_differences(first: Dict[str, Any], other: Dict[str, Any]) -> List[Tuple[str, Any, Any]]:
    """The differences between two launches in the steps of plan.PRINTED_STEPS (popup_second), what the page read in its first moments
    left out: printed, never red."""
    def only_printed(run: Dict[str, Any]) -> Dict[str, Any]:
        steps = copy.deepcopy({n: run["steps"][n] for n in plan.PRINTED_STEPS if n in run["steps"]})
        for step in steps.values():
            if isinstance(step, dict) and isinstance(step.get("content"), dict):
                step["content"].pop("early", None)
            for drop in ((step.get("drops") or {}).values() if isinstance(step, dict) else ()):
                drop.pop("raw", None)  # every event whole is in the artifact; the summary is what is compared
            for case in ((step.get("cases") or {}).values() if isinstance(step, dict) else ()):
                # rollup: the events whole, the mouse and the page's readings are in the artifact; the summary is compared, and the
                # times in it (when an event came, when a state was read) are what a run does differently from the next
                for key in ("events", "mouse", "page_before", "page_after", "open", "rects", "frame_events", "frame_before", "frame_after",
                            "processes", "evidence"):  # the pids of the processes differ from one launch to the next; out_of_process is compared
                    case.pop(key, None)
                for state in (case.get("states") or {}).values():
                    state.pop("t_ms", None)
                summary = case.get("summary") or {}
                for counted in [*(summary.get("events") or {}).values(), *((summary.get("frame") or {}).get("events") or {}).values(),
                                *((summary.get("top") or {}).get("events") or {}).values()]:
                    counted.pop("first_ms", None)
            if isinstance(step, dict) and "probe" in step:
                # edge_probe: the case as a case of rollup, and the evidence as what is compared (evidence_digest)
                step.pop("native", None)
                case = step.get("case") or {}
                for key in ("events", "mouse", "page_before", "page_after", "open", "rects", "frame_events", "frame_before", "frame_after", "processes",
                            "evidence"):
                    case.pop(key, None)
                for state in (case.get("states") or {}).values():
                    state.pop("t_ms", None)
                for counted in ((case.get("summary") or {}).get("events") or {}).values():
                    counted.pop("first_ms", None)
                step["before"] = evidence_digest(step.get("before"))
                probe = step.get("probe") or {}
                probe.pop("evidence", None)
                for key in ("click", "rect", "point"):
                    probe.pop(key, None)
                probe["events"] = [e.get("type") for e in probe.get("events") or []]
                for key in ("before", "after", "after_1s"):
                    if key in probe:
                        probe[key] = evidence_digest(probe[key])
            for variant in ((step.get("variants") or {}).values() if isinstance(step, dict) else ()):
                # popup_sizes: where the click went and when the popup was read, by its own clock, are what a run does differently
                variant.pop("click", None)
                variant.pop("evidence", None)  # window handles and the cursor differ from one launch to the next
                (variant.get("at_1s") or {}).pop("since_load_ms", None)
                for moment in (variant.get("early") or {}).values():
                    if isinstance(moment, dict):
                        moment.pop("now", None)
        return steps
    return differences(only_printed(first), only_printed(other))


def zoom_lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """`zoom` (round 9): each moment's page record (inner, outer, screenX/Y, mozInnerScreen, devicePixelRatio), the keys sent and the
    window's rect and client origin; a moment the zoom did not reach is printed with its reason. Printed only."""
    lines = [f"    {step_name}: devicePixelRatio at 100% (scale) {step.get('scale')}"]
    for label, moment in (step.get("moments") or {}).items():
        if "not_possible" in moment:
            lines.append(f"    {step_name} {label}: NOT POSSIBLE ({moment['not_possible']})")
            continue
        native = moment.get("native") or {}
        lines.append(f"    {step_name} {label} (zoom {moment.get('zoom')}, keys {moment.get('keys')}, settled {moment.get('settled')}): "
                     f"outer {moment.get('outerWidth')}x{moment.get('outerHeight')} inner {moment.get('innerWidth')}x{moment.get('innerHeight')} "
                     f"screenX/Y {[moment.get('screenX'), moment.get('screenY')]} mozInnerScreenX/Y "
                     f"{[moment.get('mozInnerScreenX'), moment.get('mozInnerScreenY')]} devicePixelRatio {moment.get('devicePixelRatio')} "
                     f"native window rect {native.get('window_rect')} client origin {native.get('client_origin')}")
    return lines


def move_lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """`popup_move_resize` (round 9): the popup's record after each of its calls (sizes, screenX/Y, screen.availLeft and availWidth,
    the window's native rect). Printed only."""
    lines = [f"    {step_name}: popup {step.get('name')} (window.open features {step.get('features')!r}, opened {step.get('windows_opened')}, "
             f"closed {step.get('closed')})"]
    for label, moment in (step.get("moments") or {}).items():
        native = moment.get("native") or {}
        lines.append(f"    {step_name} {label} (settled {moment.get('settled')}): inner {moment.get('innerWidth')}x{moment.get('innerHeight')} "
                     f"outer {moment.get('outerWidth')}x{moment.get('outerHeight')} screenX/Y "
                     f"{[moment.get('screenX'), moment.get('screenY')]} screen.availLeft {moment.get('availLeft')} "
                     f"screen.availWidth {moment.get('availWidth')} native window rect {native.get('window_rect')}")
    return lines


def event_line(label: str, event: Dict[str, Any]) -> str:
    return (f"    {label} {event.get('type')}: at {event.get('at')} under {event.get('under')} client {[event.get('cx'), event.get('cy')]} "
            f"screen {[event.get('sx'), event.get('sy')]} rel {event.get('rel')} buttons {event.get('buttons')} mozInputSource "
            f"{event.get('input')} types {event.get('types')} effectAllowed {event.get('allowed')} dropEffect {event.get('effect')} "
            f"mozUserCancelled {event.get('cancelled')} mozSourceNode null {event.get('source_null')} isTrusted {event.get('trusted')}")


def drag_lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """`drag`: for each drop, fission and the process of the top document and of the frame (from the chrome), the real mouse's
    points and what SendInput took, the event types each document heard, the count of `drag` and of `dragover`, the dragend point, and
    every event that is not repeated (the first and the last of `drag` and `dragover`). Printed only."""
    native = step.get("native") or {}
    lines = [f"    {step_name}: scale {step.get('scale')} native window rect {native.get('window_rect')}"]
    for kind, drop in (step.get("drops") or {}).items():
        label = f"{step_name} {kind} drop"
        processes = drop.get("processes") or {}
        top, frame = processes.get("top") or {}, processes.get("frame") or {}
        mouse = drop.get("mouse") or {}
        summary = drop.get("summary") or {}
        counts = {doc: {t: (summary.get(doc) or {}).get("repeated", {}).get(t, {}).get("count") for t in ("drag", "dragover")}
                  for doc in ("top", "frame")}
        lines += [
            f"    {label}: fission autostart {processes.get('fissionAutostart')} (decision {processes.get('fissionDecisionStatus')}, "
            f"user pref {processes.get('fissionUserPref')}) ; top {top.get('remoteType')} pid {top.get('pid')} ; frame "
            f"{frame.get('remoteType')} pid {frame.get('pid')} {frame.get('uri')} ; frame out of process {drop.get('out_of_process')} ; "
            f"after the drag top {((drop.get('processes_after') or {}).get('top') or {}).get('remoteType')} frame "
            f"{((drop.get('processes_after') or {}).get('frame') or {}).get('remoteType')}",
            f"    {label} real mouse: points {drop.get('points')} down sent {mouse.get('down_sent')} up sent {mouse.get('up_sent')} "
            f"{len(mouse.get('moves') or [])} moves, cursor at up {mouse.get('cursor_at_up')} escape sent {drop.get('escape_sent')}",
            f"    {label} heard: top {(drop.get('heard') or {}).get('top')} frame {(drop.get('heard') or {}).get('frame')} ; "
            f"drag count {counts['top']['drag']} ; dragover count top {counts['top']['dragover']} frame {counts['frame']['dragover']} ; "
            f"dragend {drop.get('dragend')} ; dragend less the last drag {summary.get('end_minus_last')} ; "
            f"screen origin {summary.get('screen_origin')}"]
        for doc in ("top", "frame"):
            for event in (summary.get(doc) or {}).get("once") or []:
                lines.append(event_line(f"{label} {doc}", event))
            for kind_repeated, repeated in ((summary.get(doc) or {}).get("repeated") or {}).items():
                for which in ("first", "last"):
                    if which in repeated:
                        lines.append(event_line(f"{label} {doc} {which}", repeated[which]))
    return lines


def evidence_line(label: str, record: Dict[str, Any]) -> List[str]:
    """The evidence kept with a `not_possible` that is a popup that did not open, on one line: the window that had the foreground, the window
    under the click point, the menupopups and panels that were not closed, the page's focus and the events it heard, the cursor. A part that
    could not be read is printed as its error. Nothing is printed for a record without evidence."""
    evidence = record.get("evidence")
    if not isinstance(evidence, dict):
        return []

    def window(facts: Any) -> Any:
        if not isinstance(facts, dict):
            return facts
        return (f"{facts.get('class')} {facts.get('hwnd')} (root {facts.get('root_class')} {facts.get('root')}, root owner "
                f"{facts.get('root_owner_class')} {facts.get('root_owner')}; is the browser window {facts.get('is_browser')}, root is "
                f"{facts.get('root_is_browser')}, root owner is {facts.get('root_owner_is_browser')})")

    chrome, page = evidence.get("chrome_popups"), evidence.get("page_events")
    if isinstance(chrome, dict):
        popups = [f"{p.get('id') or p.get('localName')}:{p.get('state')}" for p in chrome.get("popups") or []]
        chrome = (f"popups not closed {popups} ; active window {chrome.get('activeWindow')} focused window {chrome.get('focusedWindow')} "
                  f"focused element {chrome.get('focusedElement')}")
    if isinstance(page, dict):
        frame = page.get("frame")
        page = (f"hasFocus {page.get('hasFocus')} active {page.get('active')} visibility {page.get('visibility')} popup {page.get('popup')} heard "
                f"{len(page.get('events') or [])} event(s) {[e.get('type') for e in page.get('events') or []]}"
                + (f" ; frame heard {len((frame or {}).get('events') or []) if isinstance(frame, dict) else frame}" if "frame" in page else ""))
    gui, buttons, drag, parent = (evidence.get("gui_thread"), evidence.get("buttons"), evidence.get("drag"), evidence.get("parent_input"))
    if isinstance(gui, dict):
        def held(name: str) -> Any:
            facts = gui.get(name)
            return facts if not isinstance(facts, dict) else f"{facts.get('class')} {facts.get('hwnd')}"
        gui = (f"flags {gui.get('flags')} {gui.get('flags_decoded')} active {held('hwndActive')} focus {held('hwndFocus')} capture {held('hwndCapture')} "
               f"menu owner {held('hwndMenuOwner')} move/size {held('hwndMoveSize')}")
    if isinstance(buttons, dict):
        buttons = (f"left {buttons.get('left')} right {buttons.get('right')} middle {buttons.get('middle')} swapped {buttons.get('swapped')}")
    if isinstance(parent, dict):
        parent = f"installed {parent.get('installed')} counts {parent.get('counts')} last {[(e.get('type'), e.get('target')) for e in parent.get('last') or []]}"
    return [f"    {label} evidence: foreground {window(evidence.get('foreground'))} ; under the point {window(evidence.get('at_point'))} ; "
            f"chrome {chrome} ; page {page} ; gui thread {gui} ; buttons {buttons} ; drag session {drag} ; parent input {parent} ; "
            f"cursor {evidence.get('cursor')}"]


def evidence_digest(evidence: Any) -> Any:
    """What of an evidence is compared a with b: the GUI thread's decoded flags, which buttons are down, the drag session, the counts of the
    chrome-level input counter, the popups that were not closed and how many events the page heard. The window handles, the cursor and the
    times differ from one launch to the next and are left out. A part that could not be read is its error."""
    if not isinstance(evidence, dict):
        return evidence
    gui, buttons, parent = evidence.get("gui_thread"), evidence.get("buttons"), evidence.get("parent_input")
    chrome, page, drag = evidence.get("chrome_popups"), evidence.get("page_events"), evidence.get("drag")
    return {"gui_flags": gui.get("flags_decoded") if isinstance(gui, dict) else gui,
            "buttons_down": {k: v.get("down") for k, v in buttons.items() if isinstance(v, dict)} if isinstance(buttons, dict) else buttons,
            "buttons_swapped": buttons.get("swapped") if isinstance(buttons, dict) else None,
            "drag": drag.get("session") if isinstance(drag, dict) else drag,
            "parent_counts": parent.get("counts") if isinstance(parent, dict) else parent,
            "popups": [p.get("id") or p.get("localName") for p in chrome.get("popups") or []] if isinstance(chrome, dict) else chrome,
            "page_heard": [e.get("type") for e in page.get("events") or []] if isinstance(page, dict) else page}


def cross_case_lines(label: str, case: Dict[str, Any]) -> List[str]:
    """A `rollup` case with the select in a frame of another site: whether the frame is out of process, how the dropdown was opened,
    which popups were open after each press, release or wheel and when the dropdown was no longer open, the option the select in the frame
    ends on, which element each document had focused, and the events the frame heard and the top document heard (count and first time of
    each type, the target of the first, each against its own document's clock). Printed only."""
    summary, popups = case.get("summary") or {}, (case.get("summary") or {}).get("popups") or {}
    mouse = case.get("mouse") or {}

    def heard(side: str) -> str:
        part = summary.get(side) or {}
        counted = [f"{t} x{(part.get('events') or {}).get(t, {}).get('count')} at {(part.get('events') or {}).get(t, {}).get('first_at')} "
                   f"{(part.get('events') or {}).get(t, {}).get('first_ms')} ms" for t in part.get("order") or []]
        return " ; ".join(counted) if counted else "nothing"

    return [f"    {label}: target {(case.get('points') or {}).get('target')} opened by {(case.get('open') or {}).get('by')} ; sent {mouse.get('sent')} ; "
            f"frame out of process {case.get('out_of_process')} ; watching {popups.get('watch')} open at {popups.get('open')} ; no longer open at "
            f"{popups.get('closed_at')} ; reopened {popups.get('reopened')} ; selection in the frame {summary.get('selection')} ; focused "
            f"{summary.get('active')} ; all trusted frame {(summary.get('frame') or {}).get('all_trusted')} top "
            f"{(summary.get('top') or {}).get('all_trusted')}",
            f"    {label} frame heard: {heard('frame')}",
            f"    {label} top heard: {heard('top')}"]


def rollup_lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """`rollup`: the scale, whether the client-area animation and reduced motion are on, and for each case where the real mouse went, how
    the popup was opened, which popups were open after each press, release or wheel, when the popup that was open was no longer open and
    whether it came back, the scroll, the option the select ended on, and the events the page heard (count and first time of each type, the
    target of the first). Printed only."""
    native, animation = step.get("native") or {}, step.get("animation") or {}
    lines = [f"    {step_name}: scale {step.get('scale')} native window rect {native.get('window_rect')} ; SPI_GETCLIENTAREAANIMATION "
             f"{animation.get('enabled')} (ok {animation.get('ok')}) double-click time {animation.get('double_click_ms')} ms ; "
             f"prefers-reduced-motion: reduce {animation.get('prefers_reduced_motion')}"]
    for name, case in (step.get("cases") or {}).items():
        lines += rollup_case_lines(f"{step_name} {name}", case)
    return lines


def rollup_case_lines(label: str, case: Dict[str, Any]) -> List[str]:
    """One case of `rollup` (or the `a_edge_in` case of `edge_probe`), printed."""
    if "not_possible" in case:
        return [f"    {label}: NOT POSSIBLE ({case['not_possible']})"] + evidence_line(label, case)
    if "frame_events" in case:  # the select in a frame of another site
        return cross_case_lines(label, case)
    summary, popups = case.get("summary") or {}, (case.get("summary") or {}).get("popups") or {}
    mouse = case.get("mouse") or {}
    heard = [f"{t} x{(summary.get('events') or {}).get(t, {}).get('count')} at {(summary.get('events') or {}).get(t, {}).get('first_at')} "
             f"{(summary.get('events') or {}).get(t, {}).get('first_ms')} ms" for t in summary.get("order") or []]
    return [
        f"    {label}: target {(case.get('points') or {}).get('target')} opened by {(case.get('open') or {}).get('by')} ; sent {mouse.get('sent')} "
        f"{mouse.get('wheel_sent', '')} ; watching {popups.get('watch')} open at {popups.get('open')} ; no longer open at "
        f"{popups.get('closed_at')} ; reopened {popups.get('reopened')} ; scroll delta {summary.get('scroll_delta')} ; selection "
        f"{summary.get('selection')} ; all trusted {summary.get('all_trusted')}",
        f"    {label} heard: " + (" ; ".join(heard) if heard else "nothing")]


def edge_probe_lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """`edge_probe`: the evidence on a fresh load of rollup.html before anything, the `a_edge_in` case (printed as a case of `rollup`), and
    the plain click on a button: the point, the events the button's page heard, and the evidence before the click, right after it and 1 s
    after it. Printed only."""
    native = step.get("native") or {}
    lines = [f"    {step_name}: scale {step.get('scale')} native window rect {native.get('window_rect')}"]
    lines += evidence_line(f"{step_name} before", {"evidence": step.get("before")})
    lines += rollup_case_lines(f"{step_name} {rollup_record.EDGE_CASE}", step.get("case") or {})
    probe = step.get("probe") or {}
    if "not_possible" in probe:
        return lines + [f"    {step_name} probe: NOT POSSIBLE ({probe['not_possible']})"] + evidence_line(f"{step_name} probe", probe)
    lines.append(f"    {step_name} probe: plain left click at {probe.get('point')} on a button {probe.get('rect')} ; sent {(probe.get('click') or {}).get('buttons_sent')} ; "
                 f"the button's page heard {probe.get('heard')}")
    for moment in ("before", "after", "after_1s"):
        lines += evidence_line(f"{step_name} probe {moment}", {"evidence": probe.get(moment)})
    return lines


def popup_fresh_lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """`popup_fresh`: for each phase (`fresh`, `fresh_popup_feature`, `control_h2`, `control_h0`) the main window as it was (the chrome's state, size mode and sizes,
    what the profile's xulstore kept for it, the main page's sizes, screen.availWidth/availHeight, devicePixelRatio and visual viewport, and
    Windows' rects), for a control phase what was asked and what the profile stored after each ask, and the popup (kind, first-script reads
    per moment, the 1.0 s read and the settled read with the visual viewport, and its rects). Printed only."""
    lines = [f"    {step_name}: phases {list(step.get('phases') or {})}"]
    for name, phase in (step.get("phases") or {}).items():
        label = f"{step_name} {name}"
        if "not_possible" in phase:
            lines.append(f"    {label}: NOT POSSIBLE ({phase['not_possible']})")
            lines.extend(evidence_line(label, phase))
            continue
        resize = phase.get("resize")
        for ask in (resize or {}).get("asks") or []:
            lines.append(f"    {label} asked resizeTo{tuple(ask.get('asked') or [])}: profile stored {ask.get('stored')} (height mod 4 "
                         f"{ask.get('stored_height_mod4')}, wanted {resize.get('wanted_mod4')}) ; outer {ask.get('outer')} windowState {ask.get('windowState')}")
        if resize:
            lines.append(f"    {label} stored height mod 4 {resize.get('wanted_mod4')} reached {resize.get('reached')}")
        main = phase.get("main") or {}
        chrome, page, native = main.get("chrome") or {}, main.get("page") or {}, main.get("native") or {}
        lines.append(f"    {label} main window: windowState {chrome.get('windowState')} sizemode {chrome.get('sizemode')} chrome outer "
                     f"{[chrome.get('outerWidth'), chrome.get('outerHeight')]} inner {[chrome.get('innerWidth'), chrome.get('innerHeight')]} at "
                     f"{[chrome.get('screenX'), chrome.get('screenY')]} ; xulstore {chrome.get('xulStore')} ; page outer "
                     f"{[page.get('outerWidth'), page.get('outerHeight')]} inner {[page.get('innerWidth'), page.get('innerHeight')]} avail "
                     f"{[page.get('availWidth'), page.get('availHeight')]} dpr {page.get('devicePixelRatio')} visualViewport "
                     f"{[page.get('visualViewportWidth'), page.get('visualViewportHeight')]} ; native window rect {native.get('window_rect')} "
                     f"client rect {native.get('client_rect')} client origin {native.get('client_origin')}")
        popup = phase.get("popup") or {}
        shape = lambda read: " ".join(f"{k} {read.get(k)}" for k in surfaces.POPUP_FRESH_NAMES)  # noqa: E731
        lines.append(f"    {label} popup (window.open features {popup.get('features')!r}): opened a {popup.get('kind')} (windows "
                     f"{popup.get('windows_opened')} tabs {popup.get('tabs')}) ; closed {popup.get('closed')}")
        lines.extend(moment_lines(f"{label} popup", popup.get("early"),
                                  f"1.0 s after load: {shape(popup.get('at_1s') or {})} ; settled {popup.get('settled')}: "
                                  f"{shape(popup.get('settled_reading') or {})}"))
        popup_native = popup.get("native") or {}
        if popup_native:
            lines.append(f"    {label} popup native window rect {popup_native.get('window_rect')} client rect {popup_native.get('client_rect')} "
                         f"client origin {popup_native.get('client_origin')}")
    return lines


def popup_sizes_lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """`popup_sizes`: for each variant of window.open's features, whether a window or a tab opened (and how many windows and tabs there
    were), what the popup read in its first moments (`early`, per moment), what it read 1.0 s after its page reported load and when it had
    settled, and, for a window, Windows' rects of it. Printed only (the clocks aside)."""
    native = step.get("native") or {}
    lines = [f"    {step_name}: scale {step.get('scale')} main window rect {native.get('window_rect')}"]
    for name, variant in (step.get("variants") or {}).items():
        label = f"{step_name} {name}"
        if "not_possible" in variant:
            lines.append(f"    {label} (window.open features {variant.get('features')!r}): NOT POSSIBLE ({variant['not_possible']})")
            lines.extend(evidence_line(label, variant))
            continue
        at_1s, settled = variant.get("at_1s") or {}, variant.get("settled_reading") or {}
        shape = lambda read: " ".join(f"{k} {read.get(k)}" for k in surfaces.POPUP_SIZE_NAMES)  # noqa: E731
        popup_native = variant.get("native") or {}
        lines.append(f"    {label} (window.open features {variant.get('features')!r}): opened a {variant.get('kind')} (windows {variant.get('windows_opened')} "
                     f"tabs {variant.get('tabs')}) ; closed {variant.get('closed')}")
        lines.extend(moment_lines(label, variant.get("early"), f"1.0 s after load: {shape(at_1s)} ; settled {variant.get('settled')}: {shape(settled)}"))
        if popup_native:
            lines.append(f"    {label} native window rect {popup_native.get('window_rect')} client rect {popup_native.get('client_rect')} "
                         f"client origin {popup_native.get('client_origin')}")
        lines += popup_window_lines(label, variant)
    return lines


def popup_window_lines(label: str, popup: Dict[str, Any]) -> List[str]:
    """What the popup's window is at the 1.0 s read: the chrome's windowState, sizemode, sizes and place of the popup's own browser window,
    and Windows' placement (showCmd, rcNormalPosition) and rects of its handle at that moment and once settled. Nothing for a tab."""
    chrome, at_1s = popup.get("chrome_at_1s"), popup.get("native_at_1s")
    if chrome is None and at_1s is None:
        return []

    def placement(native: Any) -> str:
        if not isinstance(native, dict):
            return str(native)
        found = native.get("placement") or {}
        return (f"showCmd {found.get('showCmd')} rcNormalPosition {found.get('rcNormalPosition')} window rect {native.get('window_rect')} "
                f"client rect {native.get('client_rect')}")

    if isinstance(chrome, dict):
        chrome = (f"found {chrome.get('found')} matched {chrome.get('matched')} windows {chrome.get('windows')} windowState {chrome.get('windowState')} "
                  f"maximized {chrome.get('maximized')} sizemode {chrome.get('sizemode')} outer {[chrome.get('outerWidth'), chrome.get('outerHeight')]} "
                  f"inner {[chrome.get('innerWidth'), chrome.get('innerHeight')]} at {[chrome.get('screenX'), chrome.get('screenY')]}")
    return [f"    {label} popup window at 1.0 s: chrome {chrome} ; native {placement(at_1s)}",
            f"    {label} popup window settled: native {placement(popup.get('native'))}"]


def frames_lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """The records of the iframes of an `iframes_*` step: each frame's own view, and the probe it read."""
    lines = []
    for name, frame in sorted((step.get("frames") or {}).items()):
        state = frame["state"]
        events = state["events"]
        lines.append(f"    {step_name} frame {name} ({frame.get('kind')}): rect css {frame.get('rect')} inner "
                     f"{[state['innerWidth'], state['innerHeight']]} outer {[state['outerWidth'], state['outerHeight']]} "
                     f"screenX/Y {[state['screenX'], state['screenY']]} mozInnerScreenX/Y "
                     f"{[state['mozInnerScreenX'], state['mozInnerScreenY']]} dpr {state['devicePixelRatio']} "
                     f"events(count,dx,dy) {[events['count'], events['dx'], events['dy']]} "
                     f"mouse asked/cursor {[(m.get('asked'), m.get('cursor')) for m in frame.get('input') or []]}")
        line = probe_line(f"{step_name} frame {name}", {"content": {"probe": state.get("probe")}})
        if line:
            lines.append(line)
    return lines


EARLY_MOMENTS = ("parse", "dcl", "raf1", "raf2", "load")
EARLY_STEPS = ("iframes_max",)
#: The steps whose own page records `content.early`: the maximized window's page, and the page of each popup.
PAGE_EARLY_STEPS = ("maximized", "popup", "popup_second", "popup_pos")


def moment_lines(label: str, early: Any, settled: str) -> List[str]:
    """One line per moment (parse, DOMContentLoaded, the first and the second animation frame, load) of a document's first life:
    mozInnerScreenX/Y, screenX/Y, the sizes and the pixel ratio it read then, next to its settled reading (`settled`)."""
    if not isinstance(early, dict):
        return [f"    {label} early: none recorded ; {settled}"]
    lines = []
    for moment in EARLY_MOMENTS:
        read = early.get(moment)
        if not isinstance(read, dict):
            lines.append(f"    {label} early {moment}: not reached ; {settled}")
            continue
        lines.append(f"    {label} early {moment}: mozInnerScreenX/Y {[read.get('mozInnerScreenX'), read.get('mozInnerScreenY')]} "
                     f"screenX/Y {[read.get('screenX'), read.get('screenY')]} outer {[read.get('outerWidth'), read.get('outerHeight')]} "
                     f"inner {[read.get('innerWidth'), read.get('innerHeight')]} dpr {read.get('devicePixelRatio')} visualViewport "
                     f"{[read.get('visualViewportWidth'), read.get('visualViewportHeight')]} now {read.get('now')} ; {settled}"
                     + (f" ; error {read['error']}" if "error" in read else ""))
    return lines


def client_origin_css(step: Dict[str, Any], dpr: float) -> Any:
    """The window's client origin (Windows' ClientToScreen of its top left) in CSS px, or None without it."""
    origin = (step.get("native") or {}).get("client_origin")
    return [origin[0] / dpr, origin[1] / dpr] if origin else None


def early_lines(step_name: str, step: Dict[str, Any], dpr: float) -> List[str]:
    """Per frame of iframes_max (same-origin and cross-site), per moment of its first life: mozInnerScreenX/Y and screenX/Y the frame
    read then, next to its settled reading, the parent's mozInnerScreen and the window's client origin in CSS px. Measured, not
    judged."""
    if step_name not in EARLY_STEPS:
        return []
    parent = [step["content"]["mozInnerScreenX"], step["content"]["mozInnerScreenY"]]
    client = client_origin_css(step, dpr)
    lines = []
    for name, frame in sorted((step.get("frames") or {}).items()):
        state = frame["state"]
        settled = (f"settled mozInnerScreenX/Y {[state['mozInnerScreenX'], state['mozInnerScreenY']]} "
                   f"screenX/Y {[state['screenX'], state['screenY']]} ; parent mozInnerScreenX/Y {parent} ; window client origin css {client}")
        lines.extend(moment_lines(f"{step_name} frame {name}", state.get("early"), settled))
    return lines


def page_early_lines(step_name: str, step: Dict[str, Any], dpr: float) -> List[str]:
    """For the maximized window's own page and for each popup's page, per moment of its first life: what the page read then next to
    its settled reading (the step's `content`) and the client origin of its window in CSS px. Measured, not judged."""
    if step_name not in PAGE_EARLY_STEPS:
        return []
    content = step["content"]
    settled = (f"settled mozInnerScreenX/Y {[content.get('mozInnerScreenX'), content.get('mozInnerScreenY')]} "
               f"screenX/Y {[content.get('screenX'), content.get('screenY')]} ; window client origin css {client_origin_css(step, dpr)}")
    return moment_lines(step_name, content.get("early"), settled)


def transformed_lines(step_name: str, step: Dict[str, Any]) -> List[str]:
    """The frames of an `iframes_transformed` step: each frame's transform, and per point of the real mouse the screen point asked
    (device px), the point the frame received as client and as screen CSS px, and their difference. Measured, not judged."""
    lines = []
    for name, frame in sorted((step.get("frames") or {}).items()):
        moves = (frame.get("state") or {}).get("moves")
        if moves is None:
            continue
        state = frame["state"]
        points = [f"asked {p.get('device')} css {[round(c, 3) for c in p.get('css') or []]} -> client {[m['clientX'], m['clientY']]} "
                  f"screen {[m['screenX'], m['screenY']]} delta {[m['dx'], m['dy']]}"
                  for p, m in zip(frame.get("points") or [], moves)]
        lines.append(f"    {step_name} frame {name} {frame.get('transform')}: mozInnerScreenX/Y "
                     f"{[state['mozInnerScreenX'], state['mozInnerScreenY']]} container rect {(frame.get('geometry') or {}).get('rect')} "
                     f"matrix {(frame.get('geometry') or {}).get('matrix')} moves seen {len(moves)} for {len(frame.get('points') or [])} points")
        lines.extend(f"    {step_name} frame {name} point {i}: {text}" for i, text in enumerate(points))
    return lines


def fullscreen_line(step_name: str, step: Dict[str, Any]) -> List[str]:
    facts = step.get("fullscreen")
    if facts is None:
        return []
    return [f"    {step_name} fullscreen: {facts} settled {step.get('settled')} forced_exit {step.get('forced_exit')} "
            f"click {step.get('click')}"]


def evaluate(runs: List[Dict[str, Any]], expected_dprs: Iterable[float], table: Dict[float, Any]) -> Dict[str, Any]:
    """{"red": bool, "problems": [...], "lines": [...]}"""
    problems: List[str] = []
    lines: List[str] = []
    expected = [float(d) for d in expected_dprs]
    for dpr in expected:
        if not any(float(r["dpr_asked"]) == dpr for r in runs):
            problems.append(f"dpr {dpr:g}: no result (the job is missing or wrote nothing)")
    usable = []
    pairs = compared_runs(runs)
    for run in sorted(runs, key=lambda r: (float(r["dpr_asked"]), r["mode"], r["resolution"], r["launch"], str(r.get("dev_px_per_px")))):
        steps = run.get("steps", {})
        incomplete = [s for s in required_steps(run, id(run) in pairs) if not (s in steps and step_is_complete(steps[s], s))]
        if run.get("error") or run.get("processes_left") != 0 or incomplete:
            problems.append(f"{name_of(run)}: error={run.get('error')!r} processes_left={run.get('processes_left')!r} "
                            f"missing or incomplete steps={incomplete} steps={sorted(run.get('steps', {}))}")
            continue
        usable.append(run)
    for run in usable:
        dpr, shown = float(run["dpr_asked"]), run["display"]
        lines.append(f"{name_of(run)}: dpi_reached={shown.get('dpi_reached')} effective_dpi={shown.get('effective_dpi')} "
                     f"resolution_now={shown.get('resolution_now')}")
        if run["mode"] == "display" and not shown.get("dpi_reached"):
            lines.append(f"    not reachable live: derived path ({shown.get('reason')})")
        elif run["mode"] == "display" and run["launch"] == plan.FRESH_LAUNCH:
            lines.append("    launch f: the maximized step is taken after popup_fresh resized the window: printed, not checked against the core")
        elif run["mode"] == "display":
            for name, what, got, want, ok in check_maximized(run, table):
                lines.append(f"    maximized {name}: {what} = {got} ; core declares {want} : {'ok' if ok else 'DIFFERENT'}")
                if not ok:
                    problems.append(f"{name_of(run)}: maximized {name} is {got}, the core declares {want}")
        wanted = required_steps(run, id(run) in pairs)
        for step_name in wanted:
            step = run["steps"][step_name]
            if "not_possible" in step:
                lines.append(f"    {step_name}: NOT POSSIBLE ({step['not_possible']})")
                continue
            if "drops" in step:  # drag: both drops, printed
                lines.extend(drag_lines(step_name, step))
                continue
            if "probe" in step:  # edge_probe, printed
                lines.extend(edge_probe_lines(step_name, step))
                continue
            if "phases" in step:  # popup_fresh: its phases, printed
                lines.extend(popup_fresh_lines(step_name, step))
                continue
            if "variants" in step:  # popup_sizes: its variants, printed
                lines.extend(popup_sizes_lines(step_name, step))
                continue
            if "contexts" in step:  # stencil: its contexts, printed
                lines.extend(stencil_record.lines(step_name, step))
                continue
            if "cases" in step:  # rollup: its cases, printed
                lines.extend(rollup_lines(step_name, step))
                continue
            if "moments" in step:  # zoom: its records, printed
                lines.extend((move_lines if step_name == "popup_move_resize" else zoom_lines)(step_name, step))
                continue
            if "chrome" not in step:  # a popup: its own page and its own window, no chrome record of the main window
                lines.extend(popup_lines(step_name, step, dpr, table.get(dpr)))
                if step_name == "popup_second":
                    lines.extend(second_popup_lines(step_name, step, dpr))
                lines.extend(page_early_lines(step_name, step, dpr))
                continue
            lines.extend(standard_lines(step_name, step, dpr))
            lines.extend(page_early_lines(step_name, step, dpr))
            lines.extend(fullscreen_line(step_name, step))
            lines.extend(frames_lines(step_name, step))
            lines.extend(early_lines(step_name, step, dpr))
            lines.extend(transformed_lines(step_name, step))
        for step_name in wanted:
            step = run["steps"][step_name]
            line = probe_line(step_name, step) if "not_possible" not in step else None
            if line:
                lines.append(line)
    display_groups: Dict[Tuple[float, tuple], List[Dict[str, Any]]] = {}
    derived_groups: Dict[Tuple[float, tuple], List[Dict[str, Any]]] = {}
    for run in usable:
        key = (float(run["dpr_asked"]), tuple(run["resolution"]))
        if run["mode"] == "display" and run["launch"] not in ("m", plan.FRESH_LAUNCH):
            display_groups.setdefault(key, []).append(run)
        elif run["mode"] == "devPixelsPerPx" and run["launch"] in ("p", "q"):
            derived_groups.setdefault(key, []).append(run)
    for dpr in expected:
        groups = [g for groups_ in (display_groups, derived_groups) for (d, _), g in groups_.items() if d == dpr and len(g) >= 2]
        if not groups and any(float(r["dpr_asked"]) == dpr for r in usable):
            problems.append(f"dpr {dpr:g}: no resolution has two launches to compare")
        for group in groups:
            first = group[0]
            for other in group[1:]:
                diff = differences(core_steps_of(first), core_steps_of(other))
                lines.append(f"dpr {dpr:g} launch {first['launch']} vs {other['launch']}: {len(diff)} difference(s)")
                for path, va, vb in diff:
                    lines.append(f"    {path}: {va!r} vs {vb!r}")
                if diff:
                    problems.append(f"dpr {dpr:g}: launch {first['launch']} and {other['launch']} differ on {len(diff)} number(s)")
                printed = printed_differences(first, other)
                lines.append(f"dpr {dpr:g} launch {first['launch']} vs {other['launch']}: {len(printed)} difference(s) in the steps "
                             f"{list(plan.PRINTED_STEPS)} (printed, not judged)")
                lines.extend(f"    {path}: {va!r} vs {vb!r}" for path, va, vb in printed)
                info = sizemode_differences(first, other)
                lines.append(f"dpr {dpr:g} launch {first['launch']} vs {other['launch']}: {len(info)} difference(s) in the chrome's sizemode attribute "
                             "and sizemode_settled (information, not judged: a page cannot read them; the window state is what is judged)")
                lines.extend(f"    {path}: {va!r} vs {vb!r}" for path, va, vb in info)
                early = early_differences(first, other)
                lines.append(f"dpr {dpr:g} launch {first['launch']} vs {other['launch']}: {len(early)} difference(s) in what the pages and "
                             "the frames read in their first moments (printed, not judged)")
                lines.extend(f"    {path}: {va!r} vs {vb!r}" for path, va, vb in early)
    return {"red": bool(problems), "problems": problems, "lines": lines}


def load_runs(root: Path) -> List[Dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(root).rglob("raw.json"))]


def report(result: Dict[str, Any]) -> str:
    verdict = "RED" if result["red"] else "GREEN"
    return "\n".join(result["lines"] + [""] + [f"PROBLEM: {p}" for p in result["problems"]] + [f"VERDICT: {verdict}"])


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", dest="root", type=Path, required=True)
    ap.add_argument("--request", type=Path, default=request_file.REQUEST)
    args = ap.parse_args(argv)
    request = request_file.load(args.request)
    result = evaluate(load_runs(args.root), request["dpr"], frame_table.load())
    text = report(result)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("```\n" + text + "\n```\n")
    return 1 if result["red"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

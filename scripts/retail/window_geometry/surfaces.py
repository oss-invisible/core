"""The pieces of round 5 of the window-geometry capture that need no browser: the scripts, the points the real mouse goes to.

Round 5 adds, to the main window of launches a and b, surfaces besides the page of the window itself:

  * element fullscreen and window (F11-style) fullscreen, from the maximized window;
  * a popup (`window.open` with width and height, and with left and top too) opened by a real click;
  * a same-origin and a cross-site iframe of the main page;
  * the page zoom of the main window (`zoom`, round 9): Ctrl+= , Ctrl+- and Ctrl+0 sent as real keys, read back as devicePixelRatio.
  * a real drag with the OS mouse (`drag`, the drag round): from a box of the top document into a frame of another site and into the top
    document, recorded by the pages (drag.html, drag_frame.html; the scripts, the points and the timings are at the end of this module).

The scripts here run in the page (content context, through `window.wrappedJSObject`: page.js is the page's own script) or in the
chrome. Nothing here starts a browser or calls Windows; measure.py drives them and plan.py names the steps.
"""
from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Sequence, Tuple
from urllib.parse import quote

#: Where the real click lands inside a button, as fractions of its rectangle.
CLICK_FRACTION = ((0.5, 0.5),)
#: Where the real mouse goes over an iframe, as fractions of its rectangle (the main page's own three points).
FRAME_FRACTIONS = ((0.25, 0.3), (0.5, 0.5), (0.75, 0.7))
#: Where the real mouse goes over a popup's content: fractions of its CLIENT area, low enough to be under the popup's own bar.
POPUP_FRACTIONS = ((0.25, 0.55), (0.5, 0.7), (0.75, 0.85))

#: `window.open` features of the two popups, and the step each is recorded in (popup_second sits between them: see measure.py).
POPUP_FEATURES = (("popup", "width=500,height=400"), ("popup_pos", "left=100,top=80,width=500,height=400"))
#: The names of popup_second's two windows (window.open's target name) and the features of both: neither has left or top.
SECOND_POPUP_NAMES = ("p1", "p2")
SECOND_POPUP_FEATURES = "width=500,height=400"

#: Names of the two iframes, in the order they are recorded, and why each is one.
FRAME_NAMES = ("same", "cross")
FRAME_KINDS = {"same": "same-origin (127.0.0.1, the page's own port)",
               "cross": "cross-site (localhost against the page's 127.0.0.1, another port)"}
#: The iframes of step `iframes_transformed`: each origin under each transform, named <origin>_<transform>, run one at a time at
#: the same place (a container fixed at left 10, top 200, 300 x 120 CSS, transform-origin 0 0, holding a 300 x 120 iframe).
TRANSFORMS = (("scale", "scale(1.5)"), ("rotate", "rotate(10deg)"))
TRANSFORMED_NAMES = tuple(f"{origin}_{kind}" for origin in ("cross", "same") for kind, _ in TRANSFORMS)
#: How long to wait, in seconds, for a fullscreen change, a popup or its page, an iframe, a popup to close.
FULLSCREEN_TIMEOUT, POPUP_TIMEOUT, FRAME_TIMEOUT = 15.0, 20.0, 20.0


class StepNotPossible(Exception):
    """A step of round 5 that this browser did not allow; the step is recorded as `not_possible` with this reason, and with `evidence` (what
    Windows, the chrome and the page said when it failed) when the failure carries it."""

    def __init__(self, reason: str, evidence: Any = None) -> None:
        super().__init__(reason)
        self.evidence = evidence


# ---------------------------------------------------------------------------- the scripts

#: The rectangle of an element of the main page, CSS pixels from the content's top left (argument: its id).
ELEMENT_RECT = ("const r = document.getElementById(arguments[0]).getBoundingClientRect(); "
                "return {x: r.x, y: r.y, width: r.width, height: r.height};")
#: What the chrome says about fullscreen: window.fullScreen, the window state and the sizes.
FULLSCREEN_CHROME = ("return [window.fullScreen, window.windowState, window.innerWidth, window.innerHeight, "
                     "window.outerWidth, window.outerHeight];")
#: What the page says: is there a fullscreen element, and the viewport.
FULLSCREEN_CONTENT = "return [!!document.fullscreenElement, window.innerWidth, window.innerHeight];"
#: Why the click did not enter fullscreen, when the page's own requestFullscreen was rejected.
FULLSCREEN_ERROR = "return (window.wrappedJSObject || window).__fsError || null;"
#: Leave element fullscreen (the promise is not awaited: the capture waits for the state itself).
EXIT_FULLSCREEN = "const p = document.exitFullscreen(); if (p && p.catch) p.catch(() => {}); return true;"
#: F11-style fullscreen of the window, set from the chrome.
WINDOW_FULLSCREEN_ON = "window.fullScreen = true; return true;"
WINDOW_FULLSCREEN_OFF = "window.fullScreen = false; return true;"

_PAGE = "const w = window.wrappedJSObject || window; "
_POPUP = _PAGE + "const p = w.__popup; "
#: What a page read in its first moments (parse, DOMContentLoaded, the first and second animation frame, load): the main page's own
#: and the popup's (page.html and surface.html start with the same inline script, which stores window.__early); a JSON string.
EARLY = _PAGE + "return JSON.stringify(w.__early || null);"
#: Store what the click on #open opens (arguments: url, features).
SET_POPUP = (_PAGE + "w.__popupUrl = arguments[0]; w.__popupFeatures = arguments[1]; w.__popupName = arguments[2] || '_blank'; "
             "w.__popup = null; return true;")
#: Keep the popup that is open (the first of popup_second) apart from the next click's popup, and read or close it.
KEEP_POPUP = _PAGE + "w.__kept = w.__popup; return true;"
KEPT_POSITION = _PAGE + "const k = w.__kept; return k && !k.closed ? [k.screenX, k.screenY] : null;"
KEPT_CLOSE = _PAGE + "const k = w.__kept; try { if (k && !k.closed) k.close(); } catch (e) {} return true;"
#: Page zoom (round 9, `zoom`): what the page reads, by its own window (content context, not through the wrapper).
ZOOM_STATE = ("return {outerWidth: window.outerWidth, outerHeight: window.outerHeight, innerWidth: window.innerWidth, "
              "innerHeight: window.innerHeight, screenX: window.screenX, screenY: window.screenY, "
              "mozInnerScreenX: window.mozInnerScreenX, mozInnerScreenY: window.mozInnerScreenY, "
              "devicePixelRatio: window.devicePixelRatio};")
#: Windows virtual-key codes of the keys the zoom sends (SendInput, KEYBDINPUT.wVk).
VK_CONTROL, VK_0, VK_OEM_PLUS, VK_OEM_MINUS = 0x11, 0x30, 0xBB, 0xBD
#: The zoom moments, in the order they run: (name, zoom Firefox must reach from 100%, the chords pressed in order; each chord is its
#: label and its keys). Firefox's zoom steps from 100% are 110% (Ctrl+=) and 90% (Ctrl+-); Ctrl+0 is 100%.
ZOOM_MOMENTS = (
    ("in", 1.1, (("ctrl+=", (VK_CONTROL, VK_OEM_PLUS)),)),
    ("out", 0.9, (("ctrl+0", (VK_CONTROL, VK_0)), ("ctrl+-", (VK_CONTROL, VK_OEM_MINUS)))),
    ("reset", 1.0, (("ctrl+0", (VK_CONTROL, VK_0)),)),
)
#: devicePixelRatio is scale x zoom when the zoom was reached; anything farther is the moment `not_possible`.
ZOOM_TOLERANCE = 1e-3
ZOOM_TIMEOUT = 8.0
#: The popup is open, its page is loaded and has page.js's recorder.
POPUP_READY = (_POPUP + "try { return !!(p && !p.closed && p.document && p.document.readyState === 'complete' && p.__m); } "
               "catch (e) { return false; }")
POPUP_SIZE = (_POPUP + "return [p.innerWidth, p.innerHeight, p.outerWidth, p.outerHeight, p.screenX, p.screenY];")
POPUP_RESET = _POPUP + "p.__reset(); return true;"
POPUP_STATE = _POPUP + "return p.__state();"
POPUP_EARLY = _POPUP + "return JSON.stringify(p.__early || null);"
POPUP_CLOSE = _POPUP + "p.close(); return true;"
#: popup_move_resize (round 9): the popup is resized and moved by calls on its window (resizeBy(0, 0), moveBy(10, 10), moveTo(99999, 0)),
#: and what it reports after each: its sizes, its screen position and the screen's available rect.
POPUP_MOVE_STATE = (_POPUP + "const s = p.screen; return {innerWidth: p.innerWidth, innerHeight: p.innerHeight, outerWidth: p.outerWidth, "
                    "outerHeight: p.outerHeight, screenX: p.screenX, screenY: p.screenY, availLeft: s.availLeft, availWidth: s.availWidth};")
POPUP_RESIZE_BY = _POPUP + "p.resizeBy(0, 0); return true;"
POPUP_MOVE_BY = _POPUP + "p.moveBy(10, 10); return true;"
POPUP_MOVE_TO = _POPUP + "p.moveTo(99999, 0); return true;"
#: The popup of popup_move_resize: its target name and features (no left or top), and its moments in order: (name, the call before
#: the read; None for the first, which is the record as it opens).
MOVE_POPUP_NAME, MOVE_POPUP_FEATURES = "pm", "width=500,height=400"
MOVE_MOMENTS = (("initial", None), ("resized", POPUP_RESIZE_BY), ("moved", POPUP_MOVE_BY), ("moved_to", POPUP_MOVE_TO))
POPUP_CLOSED = _POPUP + "return !p || p.closed;"

#: Add the two iframes (arguments: same-origin url, cross-site url) and read what loaded.
ADD_FRAMES = _PAGE + "w.__addFrames(arguments[0], arguments[1]); return true;"
FRAMES_HELLO = _PAGE + "return Object.keys(w.__frameHello).sort();"
FRAME_RECTS = ("const r = (id) => { const b = document.getElementById(id).getBoundingClientRect(); "
               "return {x: b.x, y: b.y, width: b.width, height: b.height}; }; "
               "return {same: r('frame-same'), cross: r('frame-cross')};")
ASK_FRAMES = _PAGE + "w.__askFrames(arguments[0]); return true;"
FRAME_RECORDS = _PAGE + "return JSON.stringify(w.__frameRecords);"
REMOVE_FRAMES = _PAGE + "w.__removeFrames(); return true;"
#: The iframes under a transform: add one (arguments: name, url, transform), the container's geometry, ask it for its record
#: with every mouse move it saw (argument: name), remove it.
ADD_TRANSFORMED = _PAGE + "w.__addTransformed(arguments[0], arguments[1], arguments[2]); return true;"
TRANSFORMED_GEOMETRY = _PAGE + "return w.__transformedGeometry();"
ASK_TRANSFORMED = _PAGE + "w.__askTransformed(arguments[0], arguments[1]); return true;"
REMOVE_TRANSFORMED = _PAGE + "w.__removeTransformed(); return true;"
FRAME_HELLO_OF = _PAGE + "return !!w.__frameHello[arguments[0]];"
FRAME_RECORD_OF = _PAGE + "return JSON.stringify(w.__frameRecords[arguments[0]] || null);"


# ---------------------------------------------------------------------------- the points of the real mouse


def region_points(chrome: Dict[str, Any], native: Dict[str, Any], region: Dict[str, float],
                  fractions: Sequence[Tuple[float, float]]) -> List[Tuple[int, int]]:
    """Screen points (device pixels) inside `region`, a rectangle of the page in CSS pixels from the content's top left: the
    browser's rect in the chrome plus the region, scaled by the window's pixel ratio, from the client origin."""
    ox, oy = native["client_origin"]
    browser, scale = chrome["browser"], chrome["devicePixelRatio"]
    return [(round(ox + (browser["x"] + region["x"] + fx * region["width"]) * scale),
             round(oy + (browser["y"] + region["y"] + fy * region["height"]) * scale)) for fx, fy in fractions]


def transformed_points(chrome: Dict[str, Any], native: Dict[str, Any], geometry: Dict[str, Any],
                       fractions: Sequence[Tuple[float, float]] = FRAME_FRACTIONS) -> List[Dict[str, Any]]:
    """Per fraction of the frame (300 x 120 before the transform): the point in CSS pixels of the page (the container's place
    plus the container's matrix applied to the point, transform-origin 0 0) and the screen point in device pixels (the browser's
    rect in the chrome plus that point, scaled by the window's pixel ratio, from the client origin). The point is inside the
    transformed frame by construction (an affine image of a point of the frame), and `inside_rect` says it is inside the
    container's bounding rectangle from getBoundingClientRect too."""
    a, b, c, d, e, f = geometry["matrix"]
    ox, oy = native["client_origin"]
    browser, scale = chrome["browser"], chrome["devicePixelRatio"]
    rect = geometry["rect"]
    out = []
    for fx, fy in fractions:
        u, v = fx * geometry["width"], fy * geometry["height"]
        x, y = geometry["left"] + a * u + c * v + e, geometry["top"] + b * u + d * v + f
        out.append({"fraction": [fx, fy], "css": [x, y],
                    "inside_rect": rect["x"] <= x <= rect["x"] + rect["width"] and rect["y"] <= y <= rect["y"] + rect["height"],
                    "device": [round(ox + (browser["x"] + x) * scale), round(oy + (browser["y"] + y) * scale)]})
    return out


def client_points(native: Dict[str, Any], fractions: Sequence[Tuple[float, float]] = POPUP_FRACTIONS) -> List[Tuple[int, int]]:
    """Screen points (device pixels) at fractions of a window's client area (Windows' client rect from its client origin)."""
    ox, oy = native["client_origin"]
    left, top, right, bottom = native["client_rect"]
    return [(round(ox + fx * (right - left)), round(oy + fy * (bottom - top))) for fx, fy in fractions]


def frame_urls(same_port: int, cross_port: int) -> Dict[str, str]:
    """The pages of the two iframes: the page's own origin, and `localhost` on the other server (another site: a host
    name against an IP, and another port). The url carries the name the frame answers to."""
    return {"same": f"http://127.0.0.1:{same_port}/surface.html?name=same",
            "cross": f"http://localhost:{cross_port}/surface.html?name=cross"}


def transformed_urls(same_port: int, cross_port: int) -> Dict[str, str]:
    """The pages of the iframes under a transform, by name (<origin>_<transform>): the same two origins as `frame_urls`."""
    base = frame_urls(same_port, cross_port)
    return {name: base[name.split("_")[0]].replace(f"name={name.split('_')[0]}", f"name={name}") for name in TRANSFORMED_NAMES}


def popup_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/surface.html?name=popup"


# ---------------------------------------------------------------------------- the `drag` step: a real drag with the OS mouse

#: The geometry of drag.html, which mirrors the wrapper's twin page (CSS px of the top document): the box that is dragged is 80x50 at
#: (20, 20), the drop box of the top document 120x120 at (20, 200), the frame of another site 400x300 at (200, 100); in the frame the drop
#: `target` is 120x120 at (40, 60). The mouse goes down at the middle of the dragged box and up at the middle of the box of each drop.
DRAG_FRAME_AT = (200, 100)
DRAG_TARGET_IN_FRAME = {"x": 40, "y": 60, "width": 120, "height": 120}
#: The two drops, in this order: into the frame of another site (the drop target is out of process in retail), and into the top document.
DRAG_DROPS = ("frame", "top")
#: The real mouse: the pause after the button is down and before the first move, the moves between the box and the target, the pause
#: after each (a real pause: the OS drag loop and its timer see the cursor stay), the hold on the target before the button goes up.
DRAG_STEPS, DRAG_DOWN_PAUSE, DRAG_STEP_PAUSE, DRAG_HOLD = 12, 0.3, 0.1, 0.5
#: How long to wait, in seconds, for the frame to load, for dragend after the button is up, and for a drop to be heard.
DRAG_LOAD_TIMEOUT, DRAG_END_TIMEOUT, DRAG_DROP_TIMEOUT = 20.0, 10.0, 5.0
#: Esc, sent when the drag loop did not end after the button went up (the record says so).
VK_ESCAPE = 0x1B

#: The rectangles, in the top document, of the box that is dragged, of the drop box and of the frame.
DRAG_RECTS = ("const r = (id) => { const b = document.getElementById(id).getBoundingClientRect(); "
              "return {x: b.x, y: b.y, width: b.width, height: b.height}; }; "
              "return {src: r('src'), top_target: r('top_target'), frame: r('f')};")
#: The frame has loaded (drag.html's hello from drag_frame.html) and so has the top document.
DRAG_READY = _PAGE + "return !!(w.__frameHello && document.readyState === 'complete');"
#: The events the top document heard (a JSON string); the event types it heard, in order (a JSON string).
DRAG_TOP_EVENTS = _PAGE + "return JSON.stringify(w.__events);"
#: Ask the frame for the events its document heard, and read the answer (a JSON string, "null" until it has come).
DRAG_ASK_FRAME = _PAGE + "w.__askFrameEvents(); return true;"
DRAG_FRAME_EVENTS = _PAGE + "return JSON.stringify(w.__frameEvents);"
#: What the chrome says about the processes: fission, the process of the top document and the process of the frame of another site.
DRAG_PROCESSES = """
const read = (fn) => { try { return fn(); } catch (e) { return "error: " + e; } };
const info = (bc) => { const g = bc && bc.currentWindowGlobal; return {
  remoteType: read(() => g.domProcess.remoteType), pid: read(() => g.osPid), uri: read(() => g.documentURI.spec),
  isProcessRoot: read(() => g.isProcessRoot), isInitialDocument: read(() => g.isInitialDocument)}; };
const browser = gBrowser.selectedBrowser, bc = browser.browsingContext;
return {fissionAutostart: read(() => Services.appinfo.fissionAutostart),
  fissionDecisionStatus: read(() => Services.appinfo.fissionDecisionStatusString),
  fissionUserPref: read(() => Services.prefs.prefHasUserValue("fission.autostart")),
  browserRemoteType: browser.remoteType, children: bc.children.length,
  top: info(bc), frame: bc.children.length ? info(bc.children[0]) : null};"""


def drag_url(top_port: int, cross_port: int) -> str:
    """The page of the drag, on the page's own origin; its frame is the other server's `localhost` (another site: a host name against an
    IP, and another port), the address carried in the `frame` parameter."""
    frame = quote(f"http://localhost:{cross_port}/drag_frame.html", safe="")
    return f"http://127.0.0.1:{top_port}/drag.html?frame={frame}"


def drag_points(chrome: Dict[str, Any], native: Dict[str, Any], rects: Dict[str, Any]) -> Dict[str, Tuple[int, int]]:
    """The screen points (device pixels) of the drag: `source` the middle of the dragged box, `frame` the middle of the drop target in the
    frame of another site, `top` the middle of the drop box of the top document."""
    at = rects["frame"]
    target = dict(DRAG_TARGET_IN_FRAME, x=at["x"] + DRAG_TARGET_IN_FRAME["x"], y=at["y"] + DRAG_TARGET_IN_FRAME["y"])
    middle = ((0.5, 0.5),)
    return {"source": region_points(chrome, native, rects["src"], middle)[0],
            "frame": region_points(chrome, native, target, middle)[0],
            "top": region_points(chrome, native, rects["top_target"], middle)[0]}


def drag_path(start: Tuple[int, int], end: Tuple[int, int], steps: int = DRAG_STEPS) -> List[Tuple[int, int]]:
    """The points of the moves from `start` to `end`: `steps` of them, evenly spaced, the last one at `end`."""
    return [(round(start[0] + (end[0] - start[0]) * i / steps), round(start[1] + (end[1] - start[1]) * i / steps)) for i in range(1, steps + 1)]


# ---------------------------------------------------------------------------- the `rollup` step: what retail does with a press or a wheel while a popup is open

#: The page of every case (rollup.html: a select of six options, an input with a datalist of five, a plain box; each case loads it fresh).
#: The anchor is the select, #s. The geometry (CSS px of the top document): #s 200x30 at (20, 20), #i 200x30 at (20, 80), #box 200x100 at
#: (300, 20), clear of the select's dropdown under its anchor; a point of the page that no popup of a case covers is (800, 300).
ROLLUP_PAGE_POINT = {"x": 800, "y": 300, "width": 0, "height": 0}
#: The real mouse: the wheel delta (MOUSEEVENTF_WHEEL, one notch down), the wait before a state is read after an event (`press`, `release`,
#: `wheel`), the wait after the last event before the state that tells a reopen, the settle after a popup has opened, and the longest wait for
#: a popup to open or the page to load.
ROLLUP_WHEEL_DELTA, ROLLUP_READ_DELAY, ROLLUP_REOPEN_DELAY, ROLLUP_SETTLE = -120, 0.05, 1.0, 0.3
ROLLUP_OPEN_TIMEOUT, ROLLUP_LOAD_TIMEOUT = 5.0, 20.0
#: The letter typed into the datalist's input (the A key).
VK_A = 0x41

ROLLUP_READY = _PAGE + "return !!(w.__events && w.__rollupState && document.readyState === 'complete');"
ROLLUP_RESET = _PAGE + "w.__rollupReset(); return true;"
ROLLUP_EVENTS = _PAGE + "return JSON.stringify(w.__events);"
#: scrollY, the select's selectedIndex and value, the input's value, the focused element and performance.now() (a JSON string).
ROLLUP_STATE = _PAGE + "return JSON.stringify(w.__rollupState());"
#: What the page's media query says about motion (content context); SPI_GETCLIENTAREAANIMATION is read by measure.client_area_animation.
REDUCED_MOTION = "return window.matchMedia('(prefers-reduced-motion: reduce)').matches;"
SPI_GETCLIENTAREAANIMATION = 0x1042
#: The state of the three popups, read in the chrome: the select's dropdown (the menupopup of #ContentSelectDropdown), the datalist's
#: autocomplete popup (#PopupAutoComplete) and the page context menu (#contentAreaContextMenu); null where an element is absent.
POPUP_STATES = """
const state = (id, pick) => { try { const e = document.getElementById(id); const p = e && (pick ? pick(e) : e); return p ? p.state : null; }
  catch (x) { return "error: " + x; } };
return {select: state("ContentSelectDropdown", (e) => e.menupopup || e.querySelector("menupopup")),
  autocomplete: state("PopupAutoComplete"), context: state("contentAreaContextMenu")};"""
#: The open dropdown of the select: its state, its screen rectangle (getOuterScreenRect), its own client rectangle and, for each menuitem,
#: its label and client rectangle (the same space as the popup's own), to find the point of an item.
SELECT_POPUP = """
const m = document.getElementById("ContentSelectDropdown");
const p = m && (m.menupopup || m.querySelector("menupopup"));
if (!p) return null;
const rect = (r) => ({x: r.x, y: r.y, width: r.width, height: r.height});
return {state: p.state, outer: rect(p.getOuterScreenRect()), client: rect(p.getBoundingClientRect()),
  items: Array.from(p.querySelectorAll("menuitem")).map((i) => ({label: i.getAttribute("label"), rect: rect(i.getBoundingClientRect())}))};"""


def device_rect(chrome: Dict[str, Any], native: Dict[str, Any], region: Dict[str, float]) -> Dict[str, float]:
    """The rectangle `region` (CSS px from the content's top left) in screen device pixels, as left, top, right, bottom."""
    ox, oy = native["client_origin"]
    browser, scale = chrome["browser"], chrome["devicePixelRatio"]
    left, top = ox + (browser["x"] + region["x"]) * scale, oy + (browser["y"] + region["y"]) * scale
    return {"left": left, "top": top, "right": left + region["width"] * scale, "bottom": top + region["height"] * scale}


def edge_points(rect: Dict[str, float]) -> Dict[str, Tuple[int, int]]:
    """Three screen points on the middle row of `rect` (device pixels): its centre, the last device pixel inside its right edge and the
    first one outside it. A mouse event at the integer point p is inside when left <= p < right, so the last inside is ceil(right) - 1."""
    y = round((rect["top"] + rect["bottom"]) / 2)
    last_in = math.ceil(round(rect["right"], 3)) - 1
    return {"center": (round((rect["left"] + rect["right"]) / 2), y), "edge_in": (last_in, y), "edge_out": (last_in + 1, y)}


def rollup_points(chrome: Dict[str, Any], native: Dict[str, Any], rects: Dict[str, Dict[str, float]]) -> Dict[str, Any]:
    """The screen points of the step: the anchor's (`anchor`: centre, edge_in, edge_out, and its device rectangle), the input's centre,
    the plain box's centre and a point of the page (`page`). `rects` are the CSS rectangles of #s, #i and #box."""
    anchor = device_rect(chrome, native, rects["s"])
    return {"anchor": dict(edge_points(anchor), rect=anchor),
            "input": edge_points(device_rect(chrome, native, rects["i"]))["center"],
            "box": edge_points(device_rect(chrome, native, rects["box"]))["center"],
            "page": edge_points(device_rect(chrome, native, ROLLUP_PAGE_POINT))["center"]}


def popup_item_point(info: Dict[str, Any], scale: float, anchor: Dict[str, float], index: int = 1) -> Tuple[Tuple[int, int], str]:
    """The screen point (device pixels) of the middle of item `index` of the open dropdown, and the unit of its screen rectangle. `info` is
    SELECT_POPUP's reading. The item's place in the popup is its client rectangle less the popup's, in CSS px; the popup's screen rectangle
    is taken as device pixels or as CSS pixels, whichever puts its left edge and top nearest the anchor's left edge and bottom (a dropdown
    opens under its anchor)."""
    items = info.get("items") or []
    if len(items) <= index:
        raise StepNotPossible(f"the dropdown has {len(items)} items, not {index + 1}")
    item, client, outer = items[index]["rect"], info["client"], info["outer"]
    if not outer["width"] or not outer["height"]:
        raise StepNotPossible(f"the dropdown has no screen rectangle: {outer}")
    candidates = {"device": (outer["x"], outer["y"]), "css": (outer["x"] * scale, outer["y"] * scale)}
    unit = min(candidates, key=lambda k: abs(candidates[k][0] - anchor["left"]) + abs(candidates[k][1] - anchor["bottom"]))
    x, y = candidates[unit]
    return (round(x + (item["x"] - client["x"] + item["width"] / 2) * scale), round(y + (item["y"] - client["y"] + item["height"] / 2) * scale)), unit


def rollup_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/rollup.html"


# ---------------------------------------------------------------------------- the `rollup` step, the select in a frame of another site

#: rollup_cross.html (the top page, on the page's own origin) holds rollup_frame.html (the other server's `localhost`) in a frame 400 x 300 at
#: (200, 20) of the top document; the select in the frame is 200 x 30 at (20, 20) of the frame; the plain box of the top document, clear of
#: the frame and of the dropdown under the select, is 200 x 100 at (700, 20).
ROLLUP_CROSS_FRAME_AT = (200, 20)
ROLLUP_CROSS_SELECT = {"x": 20, "y": 20, "width": 200, "height": 30}
#: The frame's answer to `reset` and `record` comes by postMessage; the longest wait for it, in seconds, and the poll.
ROLLUP_FRAME_TIMEOUT, ROLLUP_FRAME_POLL = 5.0, 0.05

#: The top page and its frame have loaded (the frame's hello) and the top page has its recorder.
ROLLUP_CROSS_READY = _PAGE + "return !!(w.__events && w.__rollupState && w.__frameHello && document.readyState === 'complete');"
#: The rectangles, in the top document, of the frame and of the plain box.
ROLLUP_CROSS_RECTS = ("const r = (id) => { const b = document.getElementById(id).getBoundingClientRect(); "
                      "return {x: b.x, y: b.y, width: b.width, height: b.height}; }; return {frame: r('f'), top_box: r('top_box')};")
#: Ask the frame (argument: `reset` or `record`) and read its answer (a JSON string, "null" until it has come).
ROLLUP_ASK_FRAME = _PAGE + "w.__askFrame(arguments[0]); return true;"
ROLLUP_FRAME_REPLY = _PAGE + "return JSON.stringify(w.__frameReply);"


def rollup_cross_points(chrome: Dict[str, Any], native: Dict[str, Any], rects: Dict[str, Dict[str, float]]) -> Dict[str, Any]:
    """The screen points of a case with the select in a frame: the anchor's (`anchor`: centre, edge_in, edge_out, and its device
    rectangle; the select's place in the frame less the frame's place in the top document) and `outside`, the plain box of the top document,
    which is outside the frame."""
    frame = rects["frame"]
    select = dict(ROLLUP_CROSS_SELECT, x=frame["x"] + ROLLUP_CROSS_SELECT["x"], y=frame["y"] + ROLLUP_CROSS_SELECT["y"])
    anchor = device_rect(chrome, native, select)
    return {"anchor": dict(edge_points(anchor), rect=anchor), "outside": edge_points(device_rect(chrome, native, rects["top_box"]))["center"]}


def rollup_cross_url(top_port: int, cross_port: int) -> str:
    """The top page of the cross-site rollup, on the page's own origin; its frame is the other server's `localhost` (another site: a host
    name against an IP, and another port), the address carried in the `frame` parameter."""
    frame = quote(f"http://localhost:{cross_port}/rollup_frame.html", safe="")
    return f"http://127.0.0.1:{top_port}/rollup_cross.html?frame={frame}"


# ---------------------------------------------------------------------------- the `popup_sizes` step: window.open with each of nine features

#: The popups of the step, in the order they are opened, by the name the step gives each: the features window.open gets. With features ""
#: Firefox opens a tab, not a window: that is the expected record. The last two have a position and no size (the second is a position the
#: screen does not have, which Firefox's clamp would move).
POPUP_SIZES_VARIANTS = (("width_500_height_400", "width=500,height=400"), ("empty", ""), ("popup", "popup"), ("width_500", "width=500"),
                        ("height_400", "height=400"), ("width_300_height_200", "width=300,height=200"),
                        ("width_800_height_600", "width=800,height=600"), ("left_100_top_100", "left=100,top=100"),
                        ("left_5000_top_5000", "left=5000,top=5000"))
#: The read after the page reported load: seconds after the first poll that found the popup's page loaded; the poll that finds it; how long
#: to look for a new window once the page has loaded and the read is taken (a tab has none: this is the wait that says so).
POPUP_SIZES_DELAY, POPUP_SIZES_POLL, POPUP_SIZES_WINDOW_WAIT = 1.0, 0.02, 1.5
#: The popup's sizes and position, with its own clock (the reading is dated against `early.load.now`, the same clock).
POPUP_SIZES_NOW = (_POPUP + "return {innerWidth: p.innerWidth, innerHeight: p.innerHeight, outerWidth: p.outerWidth, "
                   "outerHeight: p.outerHeight, screenX: p.screenX, screenY: p.screenY, now: p.performance.now()};")
POPUP_SIZE_NAMES = ("innerWidth", "innerHeight", "outerWidth", "outerHeight", "screenX", "screenY")
#: The number of tabs of the main window (the chrome).
TAB_COUNT = "return gBrowser.tabs.length;"


# ---------------------------------------------------------------------------- the `stencil` step

#: The page (stencil.html) has run (on load) and its record, a JSON string.
STENCIL_READY = _PAGE + "return !!w.__stencilReady;"
STENCIL_RESULT = _PAGE + "return w.__stencil;"
STENCIL_TIMEOUT = 30.0


def stencil_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/stencil.html"


# ---------------------------------------------------------------------------- the `popup_fresh` step: the window as it came up, and after two resizes

#: The popup of each phase: the features window.open gets (a popup window, 500 x 400).
POPUP_FRESH_FEATURES = "width=500,height=400"
#: The features of phase `fresh_popup_feature`: the feature `popup` alone, no width and no height.
POPUP_FRESH_FEATURE_ONLY = "popup"
#: What the popup reads 1.0 s after load and settled in this step: the sizes of the other popup steps and the visual viewport's.
POPUP_FRESH_NAMES = POPUP_SIZE_NAMES + ("visualViewportWidth", "visualViewportHeight")
POPUP_FRESH_NOW = (_POPUP + "const v = p.visualViewport; return {innerWidth: p.innerWidth, innerHeight: p.innerHeight, outerWidth: p.outerWidth, "
                   "outerHeight: p.outerHeight, screenX: p.screenX, screenY: p.screenY, visualViewportWidth: v ? v.width : null, "
                   "visualViewportHeight: v ? v.height : null, now: p.performance.now()};")
POPUP_FRESH_SIZE = (_POPUP + "const v = p.visualViewport; return [p.innerWidth, p.innerHeight, p.outerWidth, p.outerHeight, p.screenX, p.screenY, "
                    "v ? v.width : null, v ? v.height : null];")
#: The main window, read in the chrome: its state and size mode, its sizes and place (CSS px), and the values the profile's xulstore keeps for
#: it (null where absent: getValue answers "" for a value that is not stored).
FRESH_CHROME = """
const url = document.documentURI, id = document.documentElement.id;
const get = (name) => { try { const v = Services.xulStore.getValue(url, id, name); return v === "" ? null : v; } catch (e) { return "error: " + e; } };
return {windowState: window.windowState, maximized: window.windowState === window.STATE_MAXIMIZED,
  sizemode: document.documentElement.getAttribute("sizemode"), outerWidth: window.outerWidth, outerHeight: window.outerHeight,
  innerWidth: window.innerWidth, innerHeight: window.innerHeight, screenX: window.screenX, screenY: window.screenY,
  devicePixelRatio: window.devicePixelRatio, document: url, id: id,
  xulStore: {width: get("width"), height: get("height"), screenX: get("screenX"), screenY: get("screenY"), sizemode: get("sizemode")}};"""
#: The main page: its sizes, what it reads of the screen, its pixel ratio and visual viewport.
FRESH_PAGE = ("const v = window.visualViewport; return {outerWidth: window.outerWidth, outerHeight: window.outerHeight, "
              "innerWidth: window.innerWidth, innerHeight: window.innerHeight, availWidth: screen.availWidth, availHeight: screen.availHeight, "
              "devicePixelRatio: window.devicePixelRatio, visualViewportWidth: v ? v.width : null, visualViewportHeight: v ? v.height : null};")
#: Restore the main window when it is maximized; it is restored when its state is the normal one.
FRESH_RESTORE = "if (window.windowState === window.STATE_MAXIMIZED) window.restore(); return true;"
FRESH_RESTORED = "return window.windowState === window.STATE_NORMAL;"
#: The two resizes after the fresh read: window.resizeTo(1000, H) from the chrome, H chosen so that the height the profile stores, in CSS px,
#: is 2 and then 0 modulo 4. The first H asked is START_HEIGHT; when the stored height is not what is wanted, H goes up by one (up to
#: FRESH_ATTEMPTS asks) and every ask is recorded.
FRESH_WIDTH, FRESH_CONTROLS, FRESH_ATTEMPTS = 1000, (("control_h2", 2, 702), ("control_h0", 0, 700)), 4
#: How long the step waits after a resize for the persistence (it is debounced by 500 ms) to have fired, and how long for the window to be restored.
FRESH_PERSIST_WAIT, FRESH_RESTORE_TIMEOUT = 1.5, 10.0
FRESH_PHASES = ("fresh", "fresh_popup_feature") + tuple(name for name, _, _ in FRESH_CONTROLS)
#: The features of each phase's popup.
FRESH_FEATURES = {"fresh": POPUP_FRESH_FEATURES, "fresh_popup_feature": POPUP_FRESH_FEATURE_ONLY,
                  **{name: POPUP_FRESH_FEATURES for name, _, _ in FRESH_CONTROLS}}


def fresh_resize_script(width: int, height: int) -> str:
    return f"window.resizeTo({int(width)}, {int(height)}); return true;"


# ---------------------------------------------------------------------------- the evidence kept with a `not_possible` that is a popup that did not open

#: Windows' GetAncestor flags: the root window, and the root owner.
GA_ROOT, GA_ROOTOWNER = 2, 3
#: The chrome's reading when a real click opened nothing: every menupopup and panel of the browser window whose state is not `closed` (its
#: id, element, state, place on the screen and rectangle), and which window and element the focus manager says have the focus.
EVIDENCE_CHROME = """
const read = (fn) => { try { return fn(); } catch (e) { return "error: " + e; } };
const rect = (r) => ({x: r.x, y: r.y, width: r.width, height: r.height});
const popups = Array.from(document.querySelectorAll("menupopup, panel")).filter((e) => e.state && e.state !== "closed").map((e) => ({
  id: e.id, localName: e.localName, state: e.state, screenX: read(() => e.screenX), screenY: read(() => e.screenY),
  rect: read(() => rect(e.getBoundingClientRect()))}));
const name = (win) => read(() => win ? win.document.documentURI : null);
const element = (e) => read(() => e ? (e.id || e.localName) : null);
return {popups: popups, activeWindow: read(() => name(Services.focus.activeWindow)),
  focusedWindow: read(() => name(Services.focus.focusedWindow)), focusedElement: read(() => element(Services.focus.focusedElement)),
  windowState: read(() => window.windowState)};"""
#: The page's reading (content context): whether the document has the focus, its active element and visibility, the popup the page opened
#: (window.open's return value, when there is one) and the events its recorder heard (null when the page has none).
EVIDENCE_PAGE = (_PAGE + "const name = (n) => n && n.nodeType === 1 ? (n.id || n.nodeName.toLowerCase()) : null; "
                 "const popup = w.__popup === undefined ? 'none' : (w.__popup === null ? null : {closed: !!w.__popup.closed}); "
                 "return JSON.stringify({hasFocus: document.hasFocus(), active: name(document.activeElement), "
                 "visibility: document.visibilityState, popup: popup, events: w.__events || null});")


# ---------------------------------------------------------------------------- the evidence: is the input stuck inside Firefox or in the system's button state

#: GetGUIThreadInfo's flags, by name.
GUI_FLAGS = ((0x1, "GUI_CARETBLINKING"), (0x2, "GUI_INMOVESIZE"), (0x4, "GUI_INMENUMODE"), (0x8, "GUI_SYSTEMMENUMODE"), (0x10, "GUI_POPUPMENUMODE"))
#: The mouse buttons GetAsyncKeyState reads, and the metric that says the buttons are swapped.
VK_LBUTTON, VK_RBUTTON, VK_MBUTTON, SM_SWAPBUTTON = 0x01, 0x02, 0x04, 23
#: The drag service's current session, read in the chrome: null or not, and what is readable of it.
EVIDENCE_DRAG = """
const read = (fn) => { try { return fn(); } catch (e) { return "error: " + e; } };
const service = Cc["@mozilla.org/widget/dragservice;1"].getService(Ci.nsIDragService);
// recent builds take the window that owns the session (a widget provider); older ones take no argument: both are tried, the first answer kept
let session = read(() => service.getCurrentSession(window));
if (typeof session === "string") { const bare = read(() => service.getCurrentSession()); if (typeof bare !== "string") session = bare; }
if (typeof session === "string") return {session: session};
if (!session) return {session: null};
return {session: "present", dragAction: read(() => session.dragAction), sourceNode: read(() => !!session.sourceNode),
  canDrop: read(() => session.canDrop), isSynthesizedForTests: read(() => session.isSynthesizedForTests)};"""
#: A chrome-level counter of the input the browser window gets (capture phase on the chrome window, so it sees an event before the content
#: does): the count of each type and the last 20 events (type, target, screen point, buttons, timeStamp). Installed once (the script does
#: nothing when it is there), reset at the start of each case, read in the evidence.
PARENT_INPUT_TYPES = ("pointerdown", "mousedown", "pointerup", "mouseup", "click", "keydown", "keyup", "wheel")
PARENT_INPUT_INSTALL = """
if (window.__parentInput) return true;
const state = {counts: {}, last: []};
window.__parentInput = state;
const name = (n) => n && n.nodeType === 1 ? (n.id || n.localName) : null;
for (const type of %s) {
  window.addEventListener(type, (e) => {
    state.counts[type] = (state.counts[type] || 0) + 1;
    state.last.push({type: type, target: name(e.target), screenX: e.screenX, screenY: e.screenY, buttons: e.buttons, timeStamp: e.timeStamp});
    if (state.last.length > 20) state.last.shift();
  }, true);
}
return true;""" % list(PARENT_INPUT_TYPES)
PARENT_INPUT_RESET = "const s = window.__parentInput; if (!s) return false; s.counts = {}; s.last = []; return true;"
PARENT_INPUT_READ = "const s = window.__parentInput; return s ? {installed: true, counts: s.counts, last: s.last} : {installed: false};"


# ---------------------------------------------------------------------------- the `edge_probe` step

#: The page of the plain button click (probe.html: a button of 200 x 40 at (20, 20), recorded by rollup_events.js), and the wait after the
#: click for the second reading.
PROBE_AFTER_DELAY = 1.0


def probe_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/probe.html"


#: How long `maximized` waits, after the window state is maximized, for the chrome's sizemode attribute to say so too (seconds): it is recorded
#: either way (`sizemode_settled`) and it is not what `settled` or the judge's comparison depend on.
SIZEMODE_TIMEOUT = 5.0


# ---------------------------------------------------------------------------- the popup's own window, read from the chrome

#: The browser window of a popup (a navigator:browser window that is not the main one: the one that shows `url`, else the newest), read in the
#: chrome: its state, whether it is maximized, its size mode attribute, its sizes and its place. `__URL__` is the popup's address (popup_chrome_script).
POPUP_CHROME = """
const url = __URL__;
const read = (fn) => { try { return fn(); } catch (e) { return "error: " + e; } };
const wins = [];
const all = Services.wm.getEnumerator("navigator:browser");
while (all.hasMoreElements()) { const w = all.getNext(); if (w !== window) wins.push(w); }
const uriOf = (w) => read(() => w.gBrowser.selectedBrowser.currentURI.spec);
const matching = wins.filter((w) => uriOf(w) === url);
const w = matching.length ? matching[matching.length - 1] : wins[wins.length - 1];
if (!w) return {windows: wins.length, found: false};
return {windows: wins.length, found: true, matched: matching.length > 0, uri: uriOf(w), windowState: read(() => w.windowState),
  maximized: read(() => w.windowState === w.STATE_MAXIMIZED), sizemode: read(() => w.document.documentElement.getAttribute("sizemode")),
  outerWidth: read(() => w.outerWidth), outerHeight: read(() => w.outerHeight), innerWidth: read(() => w.innerWidth),
  innerHeight: read(() => w.innerHeight), screenX: read(() => w.screenX), screenY: read(() => w.screenY)};"""


def popup_chrome_script(url: str) -> str:
    """POPUP_CHROME for the popup whose page is `url`."""
    return POPUP_CHROME.replace("__URL__", json.dumps(url))

"""Records of the `popup_sizes` and `stencil` steps of the window-geometry capture, as the capture writes them, for the tests that need a whole
run (the judge's and the plan's) without a browser: whole and equal in launches a and b unless a test changes one value."""
from __future__ import annotations

from _retail_scripts import load_window_geometry

surfaces = load_window_geometry("surfaces")
stencil_record = load_window_geometry("stencil_record")

#: The popup's first-script reads, as surface.html's inline script keeps them (a clock, `now`, that differs from one launch to the next).
EARLY_NAMES = ("mozInnerScreenX", "mozInnerScreenY", "screenX", "screenY", "outerWidth", "outerHeight", "innerWidth", "innerHeight",
               "devicePixelRatio")


def early(dpr, now=100.0):
    moment = dict({n: 0 for n in EARLY_NAMES}, devicePixelRatio=dpr, innerWidth=500, innerHeight=400, outerWidth=516, outerHeight=540)
    return {name: dict(moment, now=now + i) for i, name in enumerate(("parse", "dcl", "raf1", "raf2", "load"))}


def popup_sizes_variant(features, dpr, kind="window"):
    reading = {"innerWidth": 500, "innerHeight": 400, "outerWidth": 516, "outerHeight": 540, "screenX": 100, "screenY": 80}
    return {"features": features, "click": {"asked": [10, 20], "cursor": [10, 20]}, "early": early(dpr), "kind": kind,
            "at_1s": dict(reading, since_load_ms=1003), "windows_opened": 1 if kind == "window" else 0,
            "tabs": {"before": 1, "during": 1 if kind == "window" else 2}, "settled_reading": dict(reading), "settled": True,
            "native": ({"window_rect": [100, 80, 100 + round(516 * dpr), 80 + round(540 * dpr)], "client_rect": [0, 0, round(500 * dpr), round(400 * dpr)],
                        "client_origin": [108, 152], "placement": {"showCmd": 1, "rcNormalPosition": [100, 80, 616, 620]}} if kind == "window" else None),
            "chrome_at_1s": ({"windows": 1, "found": True, "matched": True, "uri": "http://127.0.0.1:5001/surface.html?name=popup", "windowState": 3,
                              "maximized": False, "sizemode": "normal", "outerWidth": 516, "outerHeight": 540, "innerWidth": 500, "innerHeight": 400,
                              "screenX": 100, "screenY": 80} if kind == "window" else None),
            "native_at_1s": ({"window_rect": [100, 80, 616, 620], "client_rect": [0, 0, 500, 400], "client_origin": [108, 152],
                              "placement": {"showCmd": 1, "rcNormalPosition": [100, 80, 616, 620]}} if kind == "window" else None), "closed": True}


def popup_sizes_step(dpr):
    """What `popup_sizes` holds: the scale, the main window's rect and one record per variant (a tab for the features "")."""
    return {"scale": dpr, "native": {"window_rect": [-8, -8, 1928, 1040]},
            "variants": {name: popup_sizes_variant(features, dpr, "tab" if features == "" else "window")
                         for name, features in surfaces.POPUP_SIZES_VARIANTS}}


def stencil_read(error=0, masks=(255, 255, 255, 255, 8), after=0):
    return dict({"error": error, "error_after_read": after}, **dict(zip(stencil_record.PARAMETERS, masks)))


def stencil_step(dpr):
    """What `stencil` holds: the scale and the four contexts, each whole (a context can also be the value `no webgl`)."""
    contexts = {}
    for name in stencil_record.CONTEXTS:
        contexts[name] = dict({"context_stencil": name.endswith("true"), "renderer": "ANGLE (Intel, Direct3D11)", "vendor": "Mozilla",
                               "unmasked_renderer": None, "unmasked_vendor": None},
                              **{mode: {step: stencil_read() for step in stencil_record.STEPS} for mode in stencil_record.MODES})
    return {"scale": dpr, "contexts": contexts}


def popup_fresh_popup(dpr):
    """The popup of a phase of `popup_fresh`: a window of 500 x 400, with the visual viewport in the early reads and in both later reads."""
    popup = popup_sizes_variant("width=500,height=400", dpr)
    for moment in popup["early"].values():
        moment.update(visualViewportWidth=500, visualViewportHeight=400)
    for key in ("at_1s", "settled_reading"):
        popup[key].update(visualViewportWidth=500, visualViewportHeight=400)
    return popup


def popup_fresh_main(dpr, stored=None):
    chrome = {"windowState": 3, "maximized": False, "sizemode": "normal", "outerWidth": 1000, "outerHeight": 702, "innerWidth": 984, "innerHeight": 600,
              "screenX": 10, "screenY": 10, "devicePixelRatio": dpr,
              "xulStore": stored or {"width": None, "height": None, "screenX": None, "screenY": None, "sizemode": None}}
    page = {"outerWidth": 1000, "outerHeight": 702, "innerWidth": 984, "innerHeight": 600, "availWidth": 1920, "availHeight": 1040,
            "devicePixelRatio": dpr, "visualViewportWidth": 984, "visualViewportHeight": 600}
    return {"chrome": chrome, "page": page, "native": {"window_rect": [10, 10, 1010, 712], "client_rect": [0, 0, 984, 600], "client_origin": [18, 82]}}


def popup_fresh_step(dpr):
    """What `popup_fresh` holds: a phase `fresh` (nothing stored yet) and the two control phases, each with the asks of its resize."""
    phases = {"fresh": {"main": popup_fresh_main(dpr), "popup": popup_fresh_popup(dpr)}}
    phases["fresh_popup_feature"] = {"main": popup_fresh_main(dpr), "popup": dict(popup_fresh_popup(dpr), features="popup")}
    for name, wanted, asked in (("control_h2", 2, 702), ("control_h0", 0, 700)):
        stored = {"width": "1000", "height": str(asked), "screenX": "10", "screenY": "10", "sizemode": "normal"}
        phases[name] = {"resize": {"wanted_mod4": wanted, "reached": True,
                                   "asks": [{"asked": [1000, asked], "stored": stored, "stored_height_mod4": asked % 4, "outer": [1000, asked],
                                             "windowState": 3}]},
                        "main": popup_fresh_main(dpr, stored), "popup": popup_fresh_popup(dpr)}
    return {"phases": phases}


rollup_record = load_window_geometry("rollup_record")


def window_facts(hwnd=1, name="MozillaWindowClass", browser=True):
    return {"hwnd": hwnd, "class": name, "root": 1, "root_class": "MozillaWindowClass", "root_owner": 1, "root_owner_class": "MozillaWindowClass",
            "is_browser": browser, "root_is_browser": True, "root_owner_is_browser": True}


def evidence(heard=(), counts=None, buttons_down=False, popups=()):
    """The nine parts of the evidence of a click that opened nothing, as the capture writes them."""
    state = {"raw": 0x8000 if buttons_down else 0, "down": buttons_down}
    return {"foreground": window_facts(), "at_point": dict(window_facts(7, "MozillaCompositorWindowClass", False), point=[120, 120]),
            "chrome_popups": {"popups": [{"id": p, "localName": "panel", "state": "open"} for p in popups], "activeWindow": "chrome://browser/content/browser.xhtml",
                              "focusedWindow": "http://127.0.0.1:5001/rollup.html", "focusedElement": "s", "windowState": 1},
            "page_events": {"hasFocus": True, "active": "s", "visibility": "visible", "popup": "none", "events": [{"type": t} for t in heard]},
            "cursor": [120, 120],
            "gui_thread": {"ok": True, "thread": 9, "flags": 0, "flags_decoded": [], "hwndActive": {"hwnd": 1, "class": "MozillaWindowClass", "is_browser": True,
                                                                                                    "in_browser_process": True},
                           "hwndFocus": {"hwnd": 2, "class": "MozillaContentWindowClass", "is_browser": False, "in_browser_process": True},
                           "hwndCapture": None, "hwndMenuOwner": None, "hwndMoveSize": None},
            "buttons": {"left": state, "right": {"raw": 0, "down": False}, "middle": {"raw": 0, "down": False}, "swapped": False},
            "drag": {"session": None},
            "parent_input": {"installed": True, "counts": counts or {}, "last": [{"type": t, "target": "browser", "screenX": 1, "screenY": 2, "buttons": 0,
                                                                                  "timeStamp": 5.0} for t in (counts or {})]}}


def edge_probe_step(dpr):
    """What `edge_probe` holds: the evidence on a fresh load, the a_edge_in case as a case of `rollup` records it, and the plain click."""
    events = [{"type": t, "t": 1010.0 + i, "trusted": True, "at": "s", "button": 0, "buttons": 1, "detail": 1, "cx": 219, "cy": 15, "sx": 227, "sy": 87}
              for i, t in enumerate(("pointerdown", "mousedown", "pointerup", "mouseup", "click"))]
    states = {"press": {"select": "closed", "autocomplete": "closed", "context": "closed", "t_ms": 71},
              "reopen": {"select": "closed", "autocomplete": "closed", "context": "closed", "t_ms": 1190}}
    case = {"points": {"target": [219, 120]}, "open": {"by": "click"}, "mouse": {"sent": [1, 1]}, "states": states, "events": events,
            "summary": rollup_record.summary(events, states, "select", 1000.0)}
    button = [{"type": t, "t": 2000.0 + i, "trusted": True, "at": "b", "button": 0, "buttons": 1, "detail": 1, "cx": 120, "cy": 40, "sx": 128, "sy": 112}
              for i, t in enumerate(("pointerdown", "mousedown", "pointerup", "mouseup", "click"))]
    probe = {"point": [120, 120], "rect": {"x": 20, "y": 20, "width": 200, "height": 40}, "click": {"asked": [120, 120], "buttons_sent": [1, 1]},
             "before": evidence(), "after": evidence([e["type"] for e in button], {"pointerdown": 1, "click": 1}), "after_1s": evidence([e["type"] for e in button]),
             "events": button, "heard": rollup_record.order(button)}
    return {"scale": dpr, "native": {"window_rect": [-8, -8, 1928, 1040]}, "before": evidence(), "case": case, "probe": probe}

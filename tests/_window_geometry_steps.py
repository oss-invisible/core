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
                        "client_origin": [108, 152]} if kind == "window" else None), "closed": True}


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
    for name, wanted, asked in (("control_h2", 2, 702), ("control_h0", 0, 700)):
        stored = {"width": "1000", "height": str(asked), "screenX": "10", "screenY": "10", "sizemode": "normal"}
        phases[name] = {"resize": {"wanted_mod4": wanted, "reached": True,
                                   "asks": [{"asked": [1000, asked], "stored": stored, "stored_height_mod4": asked % 4, "outer": [1000, asked],
                                             "windowState": 3}]},
                        "main": popup_fresh_main(dpr, stored), "popup": popup_fresh_popup(dpr)}
    return {"phases": phases}

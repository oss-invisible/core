"""The `popup_sizes` step of the window-geometry capture: popups opened from the main page by a real click with seven sets of window.open
features (no browser, no Windows).

scripts/retail/window_geometry/ (surfaces.py, the Session methods of measure.py, plan.py, the judge) against a small model of the browser.
Held here:
  * the main page is loaded again (the steps before it leave the page of the launch) and, for each of the seven features in order
    "width=500,height=400", "", "popup", "width=500", "height=400", "width=300,height=200", "width=800,height=600", a REAL click on #open
    (the existing click helper, SendInput) runs window.open(url, '_blank', features); nothing is synthesized;
  * with features "" Firefox opens a tab, not a window: that is the record (`kind` is `tab`, no window, no native rect), and its page is read
    through window.open's return value with the same scripts as a window's;
  * the popup's first-script reads (`early`), its sizes and screen position exactly 1.0 s after the poll that found its page loaded
    (`at_1s`, dated by its own clock against its `load` moment) and again once they have settled (`settled_reading`), and, for a window,
    Windows' window and client rects; each popup is closed, and the step waits for it to be, before the next;
  * the pieces are those of `popup`: SET_POPUP, POPUP_READY, POPUP_SIZE, native(), new_windows(); `popup`, `popup_pos` and `popup_second` record
    what they recorded;
  * a variant this browser did not allow is `not_possible` with its reason for that variant alone; the step is planned for launches a and b,
    printed and compared a with b (the clocks aside), never red on the values; a missing record is red.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from _retail_scripts import ROOT, load_window_geometry
from _window_geometry_steps import popup_sizes_step
from test_the_window_geometry_judge_compares_with_the_core_table import evaluate, two_launches

pytestmark = pytest.mark.unit

measure = load_window_geometry("measure")
surfaces = load_window_geometry("surfaces")
judge = load_window_geometry("judge")
plan = load_window_geometry("plan")
marionette = load_window_geometry("marionette")
HERE = Path(measure.__file__).parent
FEATURES = ["width=500,height=400", "", "popup", "width=500", "height=400", "width=300,height=200", "width=800,height=600", "left=100,top=100",
            "left=5000,top=5000"]
NAMES = ["width_500_height_400", "empty", "popup", "width_500", "height_400", "width_300_height_200", "width_800_height_600", "left_100_top_100",
         "left_5000_top_5000"]
CHROME = {"devicePixelRatio": 1.0, "browser": {"x": 0, "y": 85, "width": 1900, "height": 900}, "windowState": 1}
NATIVE = {"client_origin": [0, 0], "client_rect": [0, 0, 1900, 985], "window_rect": [-8, -8, 1928, 1040]}
OPEN_BUTTON = {"x": 140, "y": 8, "width": 120, "height": 40}


SCRIPT_NAMES = {surfaces.POPUP_READY: "ready", surfaces.POPUP_EARLY: "early", surfaces.POPUP_SIZES_NOW: "at_1s", surfaces.POPUP_SIZE: "settled",
                surfaces.POPUP_CLOSE: "close", surfaces.POPUP_CLOSED: "closed", surfaces.SET_POPUP: "set",
                surfaces.popup_chrome_script(surfaces.popup_url(5001)): "popup_chrome"}


class Clock:
    """The time the step sees: it moves when the step sleeps and by a hundredth of a second at each call to the browser."""

    def __init__(self):
        self.t = 100.0

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(measure, "time", SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep))
    monkeypatch.setattr(measure, "wait_stable", lambda read, ready=lambda v: True, **kw: (lambda value: (value, bool(ready(value))))(read()))
    return clock


class PopupClient:
    def __init__(self, browser):
        self.browser, self.context = browser, "content"

    def set_context(self, context):
        self.context = context

    def navigate(self, url):
        if self.context != "content":
            raise marionette.MarionetteError("WebDriver:Navigate: unsupported operation, Only supported in content context")
        self.browser.log.append(("navigate", url))

    def execute_script(self, script, args=None, context=None):
        if context:
            self.set_context(context)
        return (self.browser.chrome if context == "chrome" else self.browser.content)(script, args)

    def execute_async_script(self, script, args=None, context=None):
        return True


class PopupBrowser(measure.Session):
    """A Session with no browser and no Windows. The model: a left press and release on #open runs window.open with what SET_POPUP stored:
    features "" open a tab of the main window, any other a window; the popup's page is loaded `load_after` hundredths of a second after the
    click's last call and reads what its features say; `blocked` features open nothing (window.open returns null)."""

    def __init__(self, clock, blocked=(), tab_for=("",)):
        super().__init__(None, Path("."), None, {"popup": surfaces.popup_url(5001), "main": "http://127.0.0.1:5001/"})
        self.client = PopupClient(self)
        self.clock, self.blocked, self.tab_for = clock, blocked, tab_for
        self.log, self.windows_open, self.tabs, self.shown, self.stored, self.cursor, self.next_handle = [], [1], 1, None, None, (0, 0), 100
        self.call_clock = {}

    # what the Session reaches for besides the browser
    def hwnd(self):
        return 1

    def windows(self):
        return list(self.windows_open)

    def native(self, hwnd):
        if hwnd == 1:
            return dict(NATIVE)
        return {"window_rect": [100, 80, 616, 620], "client_rect": [0, 0, 500, 400], "client_origin": [108, 152],
                "placement": {"showCmd": 1, "rcNormalPosition": [100, 80, 616, 620]}}

    def foreground(self, hwnd):
        self.log.append(("foreground", hwnd))

    def move(self, points):
        self.cursor = tuple(points[0])
        return [{"asked": list(points[0]), "sent": 1, "cursor": list(points[0])}]

    def click(self, point):
        self.log.append(("click", tuple(point)))
        assert self.shown is None or self.shown["closed"], "the previous popup is closed before the next click"
        self.move([point])
        self.button(measure.MOUSEEVENTF_LEFTDOWN)
        self.button(measure.MOUSEEVENTF_LEFTUP)
        return {"asked": list(point), "buttons_sent": [1, 1]}

    def button(self, flag):
        self.log.append(("button", flag))
        if flag == measure.MOUSEEVENTF_LEFTUP and self.stored is not None and 140 <= self.cursor[0] < 260 and 8 <= self.cursor[1] - 85 < 48:
            self.open_popup(self.stored)
        return 1

    def open_popup(self, features):
        self.log.append(("window.open", features))
        if features in self.blocked:
            self.shown = None
            return
        kind = "tab" if features in self.tab_for else "window"
        handle = None
        if kind == "window":
            handle = self.next_handle
            self.next_handle += 1
            self.windows_open.append(handle)
        else:
            self.tabs += 1
        self.shown = {"features": features, "kind": kind, "handle": handle, "closed": False, "loaded_at": self.clock.t + 0.2}

    # Marionette
    def chrome(self, script, args=None):
        self.client.context = "chrome"
        if script == measure.CHROME_STATE:
            return dict(CHROME)
        if script == surfaces.TAB_COUNT:
            return self.tabs
        if script == surfaces.popup_chrome_script(surfaces.popup_url(5001)):
            self.log.append(("popup_chrome", round(self.clock.t, 6)))
            return {"windows": 1, "found": True, "matched": True, "uri": surfaces.popup_url(5001), "windowState": 3, "maximized": False,
                    "sizemode": "normal", "outerWidth": 516, "outerHeight": 540, "innerWidth": 500, "innerHeight": 400, "screenX": 100, "screenY": 80}
        raise AssertionError(f"unexpected chrome script {script[:50]!r}")

    def reading(self):
        width = 500 if "width=500" in self.shown["features"] else 300 if "width=300" in self.shown["features"] else 800 if "width=800" in self.shown["features"] else 500
        return [width, 400, width + 16, 540, 100, 80]

    def content(self, script, args=None):
        self.client.context = "content"
        self.log.append(("content", SCRIPT_NAMES.get(script, "other"), round(self.clock.t, 6)))
        try:
            return self.answer(script, args)
        finally:
            self.clock.t += 0.01

    def answer(self, script, args):
        if script == measure.PAGE_READY:
            return True
        if script == surfaces.SET_POPUP:
            self.stored = args[1]
            self.log.append(("set_popup", args))
            return True
        if script == surfaces.ELEMENT_RECT:
            return dict(OPEN_BUTTON)
        p = self.shown
        if script == surfaces.POPUP_READY:
            if p is None or p["closed"]:
                return False
            if self.clock.t < p["loaded_at"]:
                self.clock.t = p["loaded_at"]  # the step polls until the page has loaded
            p.setdefault("ready_at", self.clock.t)
            return True
        if script == surfaces.POPUP_EARLY:
            return json.dumps({"load": {"now": p["ready_at"] * 1000, "innerWidth": self.reading()[0]}, "parse": {"now": p["ready_at"] * 1000 - 50}})
        if script == surfaces.POPUP_SIZES_NOW:
            p["read_at"] = self.clock.t
            return dict(zip(surfaces.POPUP_SIZE_NAMES, self.reading()), now=self.clock.t * 1000)
        if script == surfaces.POPUP_SIZE:
            return self.reading()
        if script == surfaces.POPUP_RESET:
            return True
        if script == surfaces.POPUP_STATE:
            return json.dumps({"innerWidth": self.reading()[0], "innerHeight": 400, "events": {"count": 3}})
        if script == surfaces.POPUP_CLOSE:
            return self.close()
        if script == surfaces.POPUP_CLOSED:
            return p is None or p["closed"]
        raise AssertionError(f"unexpected content script {script[:50]!r}")

    def close(self):
        p = self.shown
        if p and not p["closed"]:
            p["closed"] = True
            if p["kind"] == "window":
                self.windows_open.remove(p["handle"])
            else:
                self.tabs -= 1
        return True


# ---------------------------------------------------------------------------- the variants and the surfaces


def test_the_variants_are_the_nine_features_in_this_order_and_the_delay_is_one_second():
    assert [f for _, f in surfaces.POPUP_SIZES_VARIANTS] == FEATURES and [n for n, _ in surfaces.POPUP_SIZES_VARIANTS] == NAMES
    assert surfaces.POPUP_SIZES_DELAY == 1.0 and surfaces.POPUP_SIZE_NAMES == ("innerWidth", "innerHeight", "outerWidth", "outerHeight", "screenX", "screenY")
    for field in surfaces.POPUP_SIZE_NAMES:
        assert f"{field}: p.{field}" in surfaces.POPUP_SIZES_NOW, field
    assert "now: p.performance.now()" in surfaces.POPUP_SIZES_NOW and "gBrowser.tabs.length" in surfaces.TAB_COUNT


def test_the_popups_are_opened_by_the_click_helper_of_the_other_popup_steps_and_nothing_is_synthesized():
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    code = source[source.index("    def popup_sizes_variant("):source.index("    # ----- the `stencil` step")]
    for forbidden in ("synthesize", "perform_actions", "WebDriver:PerformActions", "juggler", "Juggler", "dispatchEvent", "MouseEvent("):
        assert forbidden not in code, forbidden
    assert "self.open_by_click(" in code
    helper = source[source.index("    def open_by_click("):source.index("    def popup(self")]
    assert "surfaces.SET_POPUP" in helper and "self.click(" in helper
    for piece in ("surfaces.POPUP_READY", "surfaces.POPUP_SIZE,", "self.native(", "self.new_windows("):
        assert piece in code, piece


# ---------------------------------------------------------------------------- the step on a model of the browser


def test_the_step_loads_the_main_page_again_and_opens_each_variant_by_a_real_click_in_order(clock):
    browser = PopupBrowser(clock)
    step = browser.popup_sizes()
    assert [e for e in browser.log if e[0] == "navigate"] == [("navigate", "http://127.0.0.1:5001/")]
    assert list(step["variants"]) == NAMES and [v["features"] for v in step["variants"].values()] == FEATURES
    assert [e[1] for e in browser.log if e[0] == "window.open"] == FEATURES, "window.open ran once per variant, in order"
    assert [e for e in browser.log if e[0] == "set_popup"] == [("set_popup", [surfaces.popup_url(5001), f]) for f in FEATURES]
    assert [e[1] for e in browser.log if e[0] == "click"] == [(200, 113)] * 9, "the middle of #open, nine real clicks"
    assert step["scale"] == 1.0 and step["native"]["window_rect"] == NATIVE["window_rect"]
    assert judge.step_is_complete(step, "popup_sizes")


def test_features_empty_open_a_tab_not_a_window_and_its_page_is_read_like_a_windows(clock):
    variants = PopupBrowser(clock).popup_sizes()["variants"]
    tab = variants["empty"]
    assert tab["kind"] == "tab" and tab["windows_opened"] == 0 and tab["native"] is None and tab["tabs"] == {"before": 1, "during": 2}
    assert tab["closed"] is True and set(tab["early"]) == {"load", "parse"} and tab["at_1s"]["innerWidth"] == 500 and tab["settled_reading"]["screenX"] == 100
    window = variants["popup"]
    assert window["kind"] == "window" and window["windows_opened"] == 1 and window["tabs"] == {"before": 1, "during": 1}
    assert window["native"] == {"window_rect": [100, 80, 616, 620], "client_rect": [0, 0, 500, 400], "client_origin": [108, 152],
                                "placement": {"showCmd": 1, "rcNormalPosition": [100, 80, 616, 620]}}
    assert [v["kind"] for v in variants.values()] == ["window", "tab"] + ["window"] * 7


def test_the_sizes_are_read_one_second_after_the_poll_that_found_the_page_loaded_and_again_at_settled(clock):
    browser = PopupBrowser(clock)
    variants = browser.popup_sizes()["variants"]
    for name, variant in variants.items():
        assert set(variant["at_1s"]) == set(surfaces.POPUP_SIZE_NAMES) | {"since_load_ms"} and set(variant["settled_reading"]) == set(surfaces.POPUP_SIZE_NAMES)
        assert abs(variant["at_1s"]["since_load_ms"] - 1000) <= 25, (name, variant["at_1s"])
    popup = browser.shown
    assert abs(popup["read_at"] - popup["ready_at"] - 1.0) <= 0.011, "1.0 s after the poll that found the page loaded, to a call of the model's clock"
    scripts = [e[1] for e in browser.log if e[0] == "content" and e[1] in ("ready", "early", "at_1s", "settled", "close")][-5:]
    assert scripts == ["ready", "early", "at_1s", "settled", "close"], "load, first-script reads, the 1.0 s read, the settled read, the close"
    assert variants["width_300_height_200"]["at_1s"]["innerWidth"] == 300 and variants["width_800_height_600"]["settled_reading"]["outerWidth"] == 816


def test_each_popup_is_closed_and_gone_before_the_next_is_opened(clock):
    browser = PopupBrowser(clock)
    step = browser.popup_sizes()
    assert all(v["closed"] is True for v in step["variants"].values())
    assert browser.windows_open == [1] and browser.tabs == 1, "nothing left open"


def test_a_variant_that_opened_nothing_is_not_possible_for_that_variant_alone(clock):
    browser = PopupBrowser(clock, blocked=("popup",))
    step = browser.popup_sizes()
    assert "nothing opened" in step["variants"]["popup"]["not_possible"] and step["variants"]["popup"]["features"] == "popup"
    assert all("not_possible" not in v for n, v in step["variants"].items() if n != "popup") and judge.step_is_complete(step, "popup_sizes")


def test_no_popup_page_served_is_not_possible():
    browser = PopupBrowser(Clock())
    browser.urls = {}
    assert "no popup page" in browser.surface(("popup_sizes",), lambda: (browser.popup_sizes(),))["popup_sizes"]["not_possible"]


def test_the_existing_popup_step_still_records_what_it_recorded_with_the_same_calls(clock):
    browser = PopupBrowser(clock)
    step = browser.popup("width=500,height=400")
    assert set(step) == {"features", "windows_opened", "native", "input", "settled", "click", "content", "closed"}
    assert step["features"] == "width=500,height=400" and step["windows_opened"] == 1 and step["closed"] is True
    assert [e for e in browser.log if e[0] == "set_popup"] == [("set_popup", [surfaces.popup_url(5001), "width=500,height=400"])]


# ---------------------------------------------------------------------------- the plan, the launch, the judge


def test_the_step_is_planned_for_launches_a_and_b_after_the_rollup_and_before_the_stencil_printed_and_not_judged():
    assert plan.ROUND5_STEPS[-4:] == ("rollup", "popup_sizes", "stencil", "edge_probe")
    assert plan.steps_for("a", ["a", "b"], True)[-3] == plan.steps_for("b", ["a", "b"], True)[-3] == "popup_sizes"
    assert "popup_sizes" not in plan.steps_for("c", ["a", "b", "c"], True) and "popup_sizes" not in plan.steps_for("a", ["a", "b"], False)
    assert "popup_sizes" in plan.PRINTED_STEPS and "popup_sizes" not in plan.COMPARED_STEPS
    assert "popup_sizes" not in plan.round5_of("devPixelsPerPx") and "popup_sizes" in plan.round5_of("display")
    assert "popup_sizes" not in plan.derived_steps(False) and "popup_sizes" not in plan.derived_steps(True)


def test_the_launch_runs_it_after_the_rollup_and_before_the_stencil_and_serves_the_main_page_to_it():
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    assert (source.index('if "rollup" in steps_wanted:') < source.index('if "popup_sizes" in steps_wanted:') < source.index('if "stencil" in steps_wanted:')
            < source.index("client.delete_session()"))
    assert 'main=f"http://127.0.0.1:{server.port}/"' in source and "popup=surfaces.popup_url(server.port)" in source


def test_the_judge_prints_each_variant_and_a_difference_between_a_and_b_in_a_size_is_not_red_but_the_clocks_are_not_compared():
    step = popup_sizes_step(1.0)
    lines = judge.popup_sizes_lines("popup_sizes", step)
    for name, features in zip(NAMES, FEATURES):
        assert any(line.startswith(f"    popup_sizes {name} (window.open features {features!r}): opened a ") for line in lines), name
    assert any("popup_sizes empty (window.open features ''): opened a tab (windows 0 tabs {'before': 1, 'during': 2})" in line for line in lines)
    assert any("popup_sizes popup native window rect [100, 80, 616, 620]" in line for line in lines)
    assert any("1.0 s after load: innerWidth 500 innerHeight 400" in line and "settled True: innerWidth 500" in line for line in lines)
    mutated = copy.deepcopy(step)
    for variant in mutated["variants"].values():
        variant["at_1s"]["since_load_ms"] = 1100
        variant["click"] = {"asked": [1, 1]}
        for moment in variant["early"].values():
            moment["now"] += 77
    mutated["variants"]["width_500"]["at_1s"]["innerHeight"] = 399
    diff = judge.printed_differences({"steps": {"popup_sizes": step}}, {"steps": {"popup_sizes": mutated}})
    assert diff == [("popup_sizes.variants.width_500.at_1s.innerHeight", 400, 399)]


def test_a_missing_variant_or_one_without_a_page_record_or_a_reason_is_not_complete():
    step = popup_sizes_step(1.0)
    gone = copy.deepcopy(step)
    del gone["variants"]["height_400"]
    assert not judge.step_is_complete(gone, "popup_sizes")
    bare = copy.deepcopy(step)
    del bare["variants"]["popup"]["at_1s"]
    assert not judge.step_is_complete(bare, "popup_sizes")
    silent = copy.deepcopy(step)
    silent["variants"]["empty"] = {"features": "", "not_possible": " "}
    assert not judge.step_is_complete(silent, "popup_sizes")
    said = copy.deepcopy(step)
    said["variants"]["empty"] = {"features": "", "not_possible": "nothing opened"}
    assert judge.step_is_complete(said, "popup_sizes")


def test_the_header_of_the_workflow_says_what_popup_sizes_records():
    text = (ROOT / ".github" / "workflows" / "retail-window-geometry.yml").read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ").strip() for line in text.split("\non:")[0].splitlines())
    for needle in ("`popup_sizes`", "window.open(url, '', features)", "width=500,height=400", "Firefox opens a tab, not a window", "its first script",
                   "exactly 1.0 s after its page reported load", "again once they had settled", "client rects", "each popup is closed before the next",
                   "plan.PRINTED_STEPS", "REAL one through SendInput", "never red on the values", "a missing record is red"):
        assert needle in header, needle


# ---------------------------------------------------------------------------- the popup's own window at the 1.0 s read (round 13)


def test_the_two_variants_with_a_position_and_no_size_are_the_last_two_and_pass_their_features_to_window_open(clock):
    browser = PopupBrowser(clock)
    step = browser.popup_sizes()
    assert list(step["variants"])[-2:] == ["left_100_top_100", "left_5000_top_5000"]
    assert [e for e in browser.log if e[0] == "set_popup"][-2:] == [("set_popup", [surfaces.popup_url(5001), "left=100,top=100"]),
                                                                    ("set_popup", [surfaces.popup_url(5001), "left=5000,top=5000"])]
    assert "width" not in FEATURES[-1] and "width" not in FEATURES[-2] and "height" not in FEATURES[-2] + FEATURES[-1]


def test_every_window_variant_records_the_popups_own_window_and_its_placement_at_the_1s_read_and_a_tab_records_none(clock):
    browser = PopupBrowser(clock)
    variants = browser.popup_sizes()["variants"]
    for name, variant in variants.items():
        if variant["kind"] == "tab":
            assert variant["chrome_at_1s"] is None and variant["native_at_1s"] is None, name
            continue
        chrome = variant["chrome_at_1s"]
        assert chrome["found"] is True and chrome["matched"] is True and chrome["windowState"] == 3 and chrome["sizemode"] == "normal", name
        assert chrome["maximized"] is False and "screenX" in chrome and "outerWidth" in chrome, name
        assert variant["native_at_1s"]["placement"] == {"showCmd": 1, "rcNormalPosition": [100, 80, 616, 620]} and variant["native_at_1s"]["window_rect"], name
        assert variant["native"]["placement"]["showCmd"] == 1, "the settled reading has the placement of the popup's handle too"
        assert {"screenX", "screenY"} <= set(variant["at_1s"]), "the popup's position at the 1.0 s read"
    assert variants["left_5000_top_5000"]["chrome_at_1s"]["windowState"] == 3


def test_the_popups_window_is_read_right_after_the_1s_read_and_before_the_settled_read(clock):
    browser = PopupBrowser(clock)
    browser.popup_sizes()
    names = [e[1] if e[0] == "content" else e[0] for e in browser.log if e[0] == "popup_chrome" or (e[0] == "content" and e[1] in ("at_1s", "settled"))]
    assert names[:3] == ["at_1s", "popup_chrome", "settled"], names


def test_the_chrome_script_finds_the_popups_own_browser_window_and_reads_its_state_size_mode_and_place():
    script = surfaces.popup_chrome_script("http://127.0.0.1:5001/surface.html?name=popup")
    for needle in ('Services.wm.getEnumerator("navigator:browser")', "w !== window", "w.gBrowser.selectedBrowser.currentURI.spec", "w.windowState",
                   "w.STATE_MAXIMIZED", 'w.document.documentElement.getAttribute("sizemode")', "w.screenX", "w.screenY", "w.outerWidth"):
        assert needle in script, needle
    assert 'const url = "http://127.0.0.1:5001/surface.html?name=popup";' in script and "__URL__" not in script


def test_the_judge_prints_the_popups_window_at_the_1s_read_and_a_difference_in_it_between_a_and_b_is_not_red():
    step = popup_sizes_step(1.0)
    lines = judge.popup_sizes_lines("popup_sizes", step)
    assert any(l.startswith("    popup_sizes left_100_top_100 popup window at 1.0 s: chrome found True matched True windows 1 windowState 3 maximized False "
                            "sizemode normal") and "native showCmd 1 rcNormalPosition [100, 80, 616, 620]" in l for l in lines)
    assert any(l.startswith("    popup_sizes left_5000_top_5000 popup window settled: native showCmd 1") for l in lines)
    assert not any(l.startswith("    popup_sizes empty popup window") for l in lines), "a tab has no window"
    mutated = copy.deepcopy(step)
    mutated["variants"]["left_5000_top_5000"]["chrome_at_1s"]["windowState"] = 1
    mutated["variants"]["left_5000_top_5000"]["native_at_1s"]["placement"]["showCmd"] = 3
    diff = judge.printed_differences({"steps": {"popup_sizes": step}}, {"steps": {"popup_sizes": mutated}})
    assert [d[0] for d in diff] == ["popup_sizes.variants.left_5000_top_5000.chrome_at_1s.windowState",
                                    "popup_sizes.variants.left_5000_top_5000.native_at_1s.placement.showCmd"]
    a, b = two_launches(1.0)
    b["steps"]["popup_sizes"] = mutated
    assert not evaluate([a, b])["red"]


def test_the_header_of_the_workflow_says_what_round_13_adds():
    text = (ROOT / ".github" / "workflows" / "retail-window-geometry.yml").read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ").strip() for line in text.split("\non:")[0].splitlines())
    for needle in ("Round 13 (the four scales)", "`left_100_top_100`", "window.open(url, '', 'left=100,top=100')", "`left_5000_top_5000`", "a position Firefox's clamp would move",
                   "`chrome_at_1s`", "windowState, the sizemode attribute", "`native_at_1s`", "showCmd, rcNormalPosition", "stay maximized or become normal",
                   "prints the chrome's sizemode attribute and `sizemode_settled` as information, not judged"):
        assert needle in header, needle

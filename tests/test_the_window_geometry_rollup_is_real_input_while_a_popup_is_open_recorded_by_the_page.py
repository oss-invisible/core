"""The `rollup` step of the window-geometry capture: what retail does with a press or a wheel event while a popup is open (no browser, no Windows).

scripts/retail/window_geometry/ (rollup.html, rollup_record.py, surfaces.py, the Session methods and input helpers of measure.py, the judge)
against a small model of the browser. Held here:
  * eleven cases (a_edge_in is the last step's, `edge_probe`), each on a fresh load of the page, in the order of rollup_record.CASES: the select opened by a real click and then a press
    and release on the anchor's centre, on the last device pixel inside it, on the first one outside it, a right press, a double click and a
    press on the plain box; the datalist opened by a real click (and one real letter when the click did not open it or the case types) and a
    press on its input; a wheel over the page, over the anchor and, with the context menu open by a real right click, over the page; a press
    on the second item of the open dropdown;
  * the input is the real one (SendInput): the right button and the wheel (MOUSEEVENTF_WHEEL, mouseData -120) are flags of the same helpers
    as the left button, and a button that went down goes up even when a read raised;
  * the page records the fourteen event types with the fields of rollup_record.FIELDS; the chrome reads the three popups 50 ms after the
    press, 50 ms after the release and a second after it, and a reopen is a popup open again after it was no longer open;
  * the edge points are the last device pixel inside the anchor and the first one outside it, at any scale;
  * a case this browser did not allow is `not_possible` with its reason and the others still run; the step runs after `drag`;
  * the record is {scale, native, cases: {name: {points, mouse, states, events, summary}}}, printed and compared a with b, never red on the
    values; a missing case is red.
"""
from __future__ import annotations

import copy
import json
import re
import urllib.request
from pathlib import Path

import pytest

from _retail_scripts import ROOT, load_window_geometry
from _module_time import own_time

pytestmark = pytest.mark.unit

measure = load_window_geometry("measure")
surfaces = load_window_geometry("surfaces")
rollup_record = load_window_geometry("rollup_record")
judge = load_window_geometry("judge")
plan = load_window_geometry("plan")
marionette = load_window_geometry("marionette")
HERE = Path(measure.__file__).parent
ROLLUP_HTML = (HERE / "rollup.html").read_text(encoding="utf-8")
CHROME = {"devicePixelRatio": 1.0, "browser": {"x": 0, "y": 85, "width": 1900, "height": 900}, "windowState": 1}
NATIVE = {"client_origin": [0, 0], "client_rect": [0, 0, 1900, 985], "window_rect": [-8, -8, 1928, 1040]}
RECTS = {"s": {"x": 20, "y": 20, "width": 200, "height": 30}, "i": {"x": 20, "y": 80, "width": 200, "height": 30},
         "box": {"x": 300, "y": 20, "width": 200, "height": 100}}
ANCHOR, EDGE_IN, EDGE_OUT, INPUT, BOX, PAGE = (120, 120), (219, 120), (220, 120), (120, 180), (400, 155), (800, 385)


@pytest.fixture(autouse=True)
def faithful_and_instant(monkeypatch):
    def stub(read, ready=lambda v: True, **kwargs):
        value = read()
        return value, bool(ready(value))

    monkeypatch.setattr(measure, "wait_stable", stub)
    own_time(monkeypatch, measure, sleep=lambda seconds: None)
    # this file is about the eleven cases on rollup.html; the five with the select in a frame of another site are in
    # test_the_window_geometry_rollup_select_in_a_frame_of_another_site_is_recorded_by_both_documents.py
    monkeypatch.setattr(rollup_record, "CASES", rollup_record.PAGE_CASES)


# ---------------------------------------------------------------------------- the page


def test_the_page_has_a_select_of_six_options_an_input_with_a_datalist_of_five_and_a_plain_box_on_a_page_tall_enough_to_scroll():
    assert re.search(r"<select id=s>(<option>\w+</option>){6}</select>", ROLLUP_HTML)
    assert '<input id=i list=d>' in ROLLUP_HTML and len(re.findall(r"<option value=\w+>", ROLLUP_HTML.split("<datalist id=d>")[1].split("</datalist>")[0])) == 5
    assert "<div id=box>" in ROLLUP_HTML and "height:3000px" in ROLLUP_HTML
    for needle in ("#s{position:absolute;left:20px;top:20px;width:200px;height:30px}", "#i{position:absolute;left:20px;top:80px;width:200px;height:30px",
                   "#box{position:absolute;left:300px;top:20px;width:200px;height:100px"):
        assert needle in ROLLUP_HTML, needle
    assert "<script src" not in ROLLUP_HTML, "the page runs its own inline script only"


def test_the_page_records_the_fourteen_event_types_with_the_fields_of_the_record_in_the_capture_phase():
    script = ROLLUP_HTML.split("<script>")[1]
    assert json.dumps(list(rollup_record.TYPES)).replace('", "', '", "') in script.replace("\n                 ", " ")
    assert len(rollup_record.TYPES) == 14
    pushed = script.split("window.__events.push({")[1].split("});")[0]
    assert re.findall(r"\b(\w+): ", pushed) == list(rollup_record.FIELDS)
    for field in ("t: performance.now()", "trusted: e.isTrusted", "at: name(e.target)", "num(e, 'clientX')", "num(e, 'screenY')"):
        assert field in pushed, field
    assert "}, true);" in script, "capture phase: focus, blur and scroll do not bubble"


@pytest.mark.timeout(60)  # bounds a hang of the local server only; the fetches wait for its answer
def test_the_server_serves_the_rollup_page_and_its_url_is_the_pages_own_origin():
    server = measure.PageServer()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/rollup.html") as response:
            assert response.status == 200 and b"<datalist id=d>" in response.read()
    finally:
        server.close()
    assert surfaces.rollup_url(5001) == "http://127.0.0.1:5001/rollup.html"


# ---------------------------------------------------------------------------- the real input


class User32:
    def __init__(self):
        self.sent = []

    def SendInput(self, count, pointer, size):  # noqa: N802
        self.sent.append((pointer._obj.mi.dwFlags, pointer._obj.mi.mouseData))
        return count


class Api:
    def __init__(self, user32):
        self.user32 = user32


def test_the_right_button_and_the_wheel_are_flags_of_the_same_sendinput_helper_and_the_wheel_delta_is_minus_120(monkeypatch):
    user32 = User32()
    monkeypatch.setattr(measure, "api", lambda: Api(user32))
    monkeypatch.setattr(measure, "move_mouse", lambda points, pause=0.2: [{"asked": list(points[0]), "sent": 1, "cursor": list(points[0])}])
    assert (measure.MOUSEEVENTF_RIGHTDOWN, measure.MOUSEEVENTF_RIGHTUP, measure.MOUSEEVENTF_WHEEL) == (0x8, 0x10, 0x800)
    assert measure.BUTTON_FLAGS == {"left": (0x2, 0x4), "right": (0x8, 0x10)}
    measure.mouse_button(measure.MOUSEEVENTF_LEFTDOWN)
    measure.mouse_button(measure.MOUSEEVENTF_RIGHTUP)
    moved = measure.wheel(PAGE)
    assert user32.sent == [(0x2, 0), (0x10, 0), (0x800, (-120) & 0xFFFFFFFF)]
    assert moved["delta"] == -120 == surfaces.ROLLUP_WHEEL_DELTA and moved["wheel_sent"] == 1 and moved["cursor"] == list(PAGE)


def test_the_step_sends_no_synthesized_event_no_marionette_action_and_no_juggler_call():
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    start = source.index("    def popup_states(")
    code = source[start:source.index("    def iframes(", start)]
    for forbidden in ("synthesize", "perform_actions", "WebDriver:PerformActions", "juggler", "Juggler", "dispatchEvent", "MouseEvent("):
        assert forbidden not in code, forbidden
    assert "self.button(" in code and "self.wheel(" in code and "self.click(" in code and "self.type_letter()" in code
    assert "SendInput" in source[source.index("def mouse_button("):source.index("def wheel(")]


# ---------------------------------------------------------------------------- the points


def test_the_edge_points_are_the_last_device_pixel_inside_the_anchor_and_the_first_one_outside_it():
    rect = surfaces.device_rect(CHROME, NATIVE, RECTS["s"])
    assert rect == {"left": 20, "top": 105, "right": 220, "bottom": 135}
    assert surfaces.edge_points(rect) == {"center": ANCHOR, "edge_in": EDGE_IN, "edge_out": EDGE_OUT}


@pytest.mark.parametrize("scale", [1.25, 1.5, 2.0])
def test_a_point_is_inside_the_anchor_when_left_is_at_most_the_point_and_the_point_is_less_than_right_at_every_scale(scale):
    chrome = dict(CHROME, devicePixelRatio=scale, browser={"x": 0, "y": 56.667, "width": 1, "height": 1})
    rect = surfaces.device_rect(chrome, {"client_origin": [8, 72]}, {"x": 20, "y": 20, "width": 200, "height": 30})
    points = surfaces.edge_points(rect)
    assert rect["left"] <= points["edge_in"][0] < rect["right"] <= points["edge_out"][0] + 1e-9 and not (rect["left"] <= points["edge_out"][0] < rect["right"])
    assert points["edge_out"][0] - points["edge_in"][0] == 1 and points["edge_in"][1] == points["center"][1]


def test_the_points_of_the_step_are_the_anchors_the_inputs_the_boxes_and_a_free_point_of_the_page():
    points = surfaces.rollup_points(CHROME, NATIVE, RECTS)
    assert (points["anchor"]["center"], points["anchor"]["edge_in"], points["anchor"]["edge_out"]) == (ANCHOR, EDGE_IN, EDGE_OUT)
    assert (points["input"], points["box"], points["page"]) == (INPUT, BOX, PAGE)


def test_the_point_of_the_second_item_is_taken_from_the_popups_screen_rectangle_in_the_unit_that_puts_it_under_the_anchor():
    info = {"state": "open", "outer": {"x": 20, "y": 135, "width": 200, "height": 180}, "client": {"x": 0, "y": 0, "width": 200, "height": 180},
            "items": [{"label": "one", "rect": {"x": 0, "y": 3, "width": 200, "height": 30}}, {"label": "two", "rect": {"x": 0, "y": 33, "width": 200, "height": 30}}]}
    anchor = surfaces.device_rect(CHROME, NATIVE, RECTS["s"])
    assert surfaces.popup_item_point(info, 1.0, anchor) == ((120, 183), "device")
    scaled = surfaces.device_rect(dict(CHROME, devicePixelRatio=1.5), NATIVE, RECTS["s"])
    css = dict(info, outer=dict(info["outer"], x=30 / 1.5 * 1.0, y=scaled["bottom"] / 1.5))
    assert surfaces.popup_item_point(css, 1.5, scaled) == ((round(scaled["left"] + 100 * 1.5), round(scaled["bottom"] + 48 * 1.5)), "css")
    device = dict(info, outer=dict(info["outer"], x=scaled["left"], y=scaled["bottom"]))
    assert surfaces.popup_item_point(device, 1.5, scaled)[1] == "device"
    with pytest.raises(surfaces.StepNotPossible, match="has 1 items"):
        surfaces.popup_item_point(dict(info, items=info["items"][:1]), 1.0, anchor)
    with pytest.raises(surfaces.StepNotPossible, match="no screen rectangle"):
        surfaces.popup_item_point(dict(info, outer={"x": 0, "y": 0, "width": 0, "height": 0}), 1.0, anchor)


# ---------------------------------------------------------------------------- the summary


def event(kind, t, at="s", **kw):
    return dict({"type": kind, "t": t, "trusted": True, "at": at, "button": 0, "buttons": 1, "detail": 1, "cx": 100, "cy": 40, "sx": 108, "sy": 112}, **kw)


def moments(**by_moment):
    return {name: dict({"select": "closed", "autocomplete": "closed", "context": "closed", "t_ms": t}, **popups) for name, (t, popups) in by_moment.items()}


def test_the_summary_counts_each_type_with_its_first_time_and_target_and_keeps_the_order_they_were_first_heard():
    events = [event("pointerdown", 1010.0), event("mousedown", 1010.4), event("focus", 1010.5, at="document", button=None, buttons=None),
              event("pointerup", 1090.0), event("mouseup", 1090.5), event("click", 1091.0), event("pointerdown", 1200.0, at="box")]
    s = rollup_record.summary(events, moments(press=(71, {}), reopen=(1190, {})), "select", origin=1000.0)
    assert s["events"]["pointerdown"] == {"count": 2, "first_ms": 10.0, "first_at": "s"}
    assert s["events"]["click"] == {"count": 1, "first_ms": 91.0, "first_at": "s"}
    assert s["events"]["wheel"] == {"count": 0, "first_ms": None, "first_at": None} and sorted(s["events"]) == sorted(rollup_record.TYPES)
    assert s["order"] == ["pointerdown", "mousedown", "focus", "pointerup", "mouseup", "click"] and s["all_trusted"] is True
    assert rollup_record.summary([event("click", 1.0, trusted=False)], {}, None)["all_trusted"] is False


def test_a_page_event_without_a_field_of_the_record_is_refused():
    bad = event("click", 1.0)
    del bad["detail"]
    with pytest.raises(ValueError, match="has no detail"):
        rollup_record.summary([bad], {}, "select")


def test_the_popups_say_which_were_open_at_each_moment_when_the_watched_one_closed_and_whether_it_came_back():
    states = moments(press=(71, {"select": "open"}), release=(140, {"select": "closed"}), reopen=(1190, {"select": "open"}))
    p = rollup_record.popups(states, "select")
    assert p == {"watch": "select", "open": {"press": ["select"], "release": [], "reopen": ["select"]}, "closed_at": "release", "reopened": True}
    stays = rollup_record.popups(moments(press=(71, {"select": "open"}), reopen=(1190, {"select": "open"})), "select")
    assert stays["closed_at"] is None and stays["reopened"] is False
    gone = rollup_record.popups(moments(press=(71, {"select": "showing", "context": "open"}), release=(140, {}), reopen=(1190, {})), "select")
    assert gone["open"]["press"] == ["select", "context"] and gone["closed_at"] == "release" and gone["reopened"] is False
    assert rollup_record.popups(states, None)["closed_at"] is None, "no popup to watch"


def test_the_moments_are_ordered_by_their_time_not_by_their_name():
    states = moments(reopen=(1190, {"select": "open"}), release=(140, {}), press=(71, {"select": "open"}))
    assert list(rollup_record.popups(dict(sorted(states.items())), "select")["open"]) == ["press", "release", "reopen"]


def test_the_scroll_is_the_distance_from_before_at_each_reading_and_the_selection_says_whether_it_changed():
    assert rollup_record.scroll_delta({"before": 0, "after_50ms": 40, "after_1s": 100}) == {"after_1s": 100, "after_50ms": 40}
    assert rollup_record.scroll_delta(None) is None
    assert rollup_record.selection({"selectedIndex": 0}, {"selectedIndex": 1, "value": "two"}) == {"before": 0, "after": 1, "value_after": "two", "changed": True}
    assert rollup_record.selection({"selectedIndex": 0}, {"selectedIndex": 0, "value": "one"})["changed"] is False
    assert rollup_record.selection(None, None) is None


# ---------------------------------------------------------------------------- the step on a model of the browser


class RollupClient:
    def __init__(self, browser):
        self.browser, self.context = browser, "content"

    def set_context(self, context):
        self.context = context

    def navigate(self, url):
        if self.context != "content":
            raise marionette.MarionetteError("WebDriver:Navigate: unsupported operation, Only supported in content context")
        self.browser.log.append(("navigate", url))
        self.browser.load()

    def execute_script(self, script, args=None, context=None):
        if context:
            self.set_context(context)
        return (self.browser.chrome if context == "chrome" else self.browser.content)(script, args)

    def execute_async_script(self, script, args=None, context=None):
        return True


class RollupBrowser(measure.Session):
    """A Session with no browser and no Windows. The model: a left press and release on the anchor opens the select when nothing is open;
    a click on the input only focuses it and a typed letter opens its list; a right release on the box opens the context menu; any press
    while a popup is open closes it (the rollup) and a press on an item selects it; a wheel closes a popup and scrolls only when none was
    open. Every event the page would hear is recorded with the time the model's clock says."""

    def __init__(self, fail=None, button_fail=False, anchor_opens=True):
        super().__init__(None, Path("."), None, {"rollup": surfaces.rollup_url(5001)})
        self.client = RollupClient(self)
        self.fail, self.button_fail, self.anchor_opens = fail, button_fail, anchor_opens
        self.log, self.cursor, self.clock, self.loads = [], (0, 0), 1000.0, 0
        self.load()

    def load(self):
        self.loads += 1
        self.open, self.events, self.scroll_y, self.selected, self.input_value, self.down, self.fail_read = set(), [], 0, 0, "", None, False
        self.pressed_with = set()

    # what the Session reaches for besides the browser
    def hwnd(self):
        return 1

    def native(self, hwnd):
        return dict(NATIVE)

    def foreground(self, hwnd):
        self.log.append(("foreground", hwnd))

    def move(self, points):
        self.cursor = tuple(points[0])
        return [{"asked": list(points[0]), "sent": 1, "cursor": list(points[0])}]

    def click(self, point):
        self.move([point])
        self.button(measure.MOUSEEVENTF_LEFTDOWN)
        self.button(measure.MOUSEEVENTF_LEFTUP)
        return {"asked": list(point), "buttons_sent": [1, 1]}

    def type_letter(self):
        self.log.append(("type", "a"))
        self.input_value += "a"
        self.open.add("autocomplete")
        return [1, 1]

    def in_dropdown(self):
        x, y = self.cursor
        return "select" in self.open and 20 <= x < 220 and 135 <= y < 315

    def on(self, target):
        x, y = self.cursor
        return {"anchor": 20 <= x < 220 and 105 <= y < 135, "input": 20 <= x < 220 and 165 <= y < 195, "box": 300 <= x < 500 and 105 <= y < 205}[target]

    def hear(self, kind, at, **kw):
        self.clock += 20
        self.events.append(dict({"type": kind, "t": self.clock, "trusted": True, "at": at, "button": 0, "buttons": 1, "detail": 1,
                                 "cx": self.cursor[0], "cy": self.cursor[1] - 85, "sx": self.cursor[0] + 8, "sy": self.cursor[1] + 72}, **kw))

    def button(self, flag):
        self.log.append(("button", flag))
        left, right = flag in (measure.MOUSEEVENTF_LEFTDOWN, measure.MOUSEEVENTF_LEFTUP), flag in (measure.MOUSEEVENTF_RIGHTDOWN, measure.MOUSEEVENTF_RIGHTUP)
        down = flag in (measure.MOUSEEVENTF_LEFTDOWN, measure.MOUSEEVENTF_RIGHTDOWN)
        at = "s" if self.on("anchor") else "i" if self.on("input") else "box" if self.on("box") else "html"
        if down:
            self.down = flag
            was_open, was_dropdown = set(self.open), self.in_dropdown()
            self.pressed_with = was_open
            if was_open and not was_dropdown:
                self.open.clear()
            if not was_dropdown:
                self.hear("pointerdown", at, button=2 if right else 0)
                self.hear("mousedown", at, button=2 if right else 0)
        else:
            if self.pressed_with and self.in_dropdown():
                self.selected, _ = 1, self.open.clear()
                self.hear("change", "s", button=None, buttons=None)
            elif right and at == "box" and not self.pressed_with:
                self.open.add("context")
                self.hear("contextmenu", at, button=2)
            elif left and not self.pressed_with and at == "s" and self.anchor_opens:
                self.open.add("select")
            if not (self.pressed_with and self.in_dropdown()):
                self.hear("pointerup", at, button=2 if right else 0)
                self.hear("mouseup", at, button=2 if right else 0)
                self.hear("click" if left else "auxclick", at, button=2 if right else 0)
            self.down = None
        if self.button_fail and down:
            self.fail_read = True
        return 1

    def wheel(self, point):
        self.move([point])
        self.log.append(("wheel", tuple(point)))
        if self.open:
            self.open.clear()
        else:
            self.scroll_y += 100
            self.hear("wheel", "html", button=0, buttons=0)
        return {"asked": list(point), "cursor": list(point), "delta": -120, "wheel_sent": 1}

    # Marionette
    def states(self):
        if self.fail_read:
            self.fail_read = False
            raise marionette.MarionetteError("a read failed")
        names = {"select": "select", "autocomplete": "autocomplete", "context": "context"}
        return {name: "open" if popup in self.open else "closed" for name, popup in names.items()}

    def chrome(self, script, args=None):
        self.client.context = "chrome"
        if script == measure.CHROME_STATE:
            return dict(CHROME)
        if script == surfaces.POPUP_STATES:
            return self.states()
        if script == surfaces.SELECT_POPUP:
            if self.fail == "item":
                return {"state": "open", "outer": {"x": 20, "y": 135, "width": 200, "height": 30}, "client": {"x": 0, "y": 0, "width": 200, "height": 30},
                        "items": [{"label": "one", "rect": {"x": 0, "y": 0, "width": 200, "height": 30}}]}
            return {"state": "open", "outer": {"x": 20, "y": 135, "width": 200, "height": 180}, "client": {"x": 0, "y": 0, "width": 200, "height": 180},
                    "items": [{"label": str(i), "rect": {"x": 0, "y": 3 + 30 * i, "width": 200, "height": 30}} for i in range(6)]}
        raise AssertionError(f"unexpected chrome script {script[:50]!r}")

    def content(self, script, args=None):
        self.client.context = "content"
        if script == surfaces.ROLLUP_READY:
            return True
        if script == surfaces.ELEMENT_RECT:
            return RECTS[args[0]]
        if script == surfaces.ROLLUP_RESET:
            self.events = []
            return True
        if script == surfaces.ROLLUP_EVENTS:
            return json.dumps(self.events)
        if script == surfaces.ROLLUP_STATE:
            return json.dumps({"scrollY": self.scroll_y, "selectedIndex": self.selected, "value": ["one", "two"][self.selected], "inputValue": self.input_value,
                               "active": None, "now": self.clock})
        if script == surfaces.REDUCED_MOTION:
            return False
        raise AssertionError(f"unexpected content script {script[:50]!r}")


@pytest.fixture
def api_animation(monkeypatch):
    monkeypatch.setattr(measure, "client_area_animation", lambda: {"ok": True, "enabled": True, "double_click_ms": 500})


def test_the_step_is_the_eleven_cases_in_order_each_on_a_fresh_load_of_the_page(api_animation):
    browser = RollupBrowser()
    step = browser.rollup()
    assert list(step["cases"]) == list(rollup_record.PAGE_CASES) and len(step["cases"]) == 11
    assert "a_edge_in" not in step["cases"] and rollup_record.EDGE_CASE == "a_edge_in", "the last step, `edge_probe`, runs it"
    assert rollup_record.PAGE_CASES == ("a_center", "a_edge_out", "a_right", "a_dbl", "a_outside", "b_input", "b_toggle", "c_page", "c_anchor",
                                   "c_ctx", "d_item")
    assert [e for e in browser.log if e[0] == "navigate"] == [("navigate", surfaces.rollup_url(5001))] * 11 and browser.loads == 12
    assert step["scale"] == 1.0 and step["native"]["window_rect"] == NATIVE["window_rect"]
    assert step["animation"] == {"ok": True, "enabled": True, "double_click_ms": 500, "prefers_reduced_motion": False}
    assert all(set(case) >= {"points", "mouse", "states", "events", "summary"} for case in step["cases"].values()), step["cases"]
    assert judge.step_is_complete(step, "rollup")


def test_the_a_cases_open_the_select_by_a_real_click_then_press_where_the_case_says(api_animation):
    cases = RollupBrowser().rollup()["cases"]
    targets = {name: tuple(cases[name]["points"]["target"]) for name in rollup_record.CASES}
    assert (targets["a_center"], targets["a_edge_out"], targets["a_right"], targets["a_dbl"], targets["a_outside"]) == \
        (ANCHOR, EDGE_OUT, ANCHOR, ANCHOR, BOX)
    assert (targets["b_input"], targets["b_toggle"], targets["c_page"], targets["c_anchor"], targets["c_ctx"]) == (INPUT, INPUT, PAGE, ANCHOR, PAGE)
    assert targets["d_item"] == (120, 183), "the middle of the second item"
    for name in ("a_center", "a_edge_out", "a_right", "a_dbl", "a_outside", "c_page", "c_anchor", "d_item"):
        assert cases[name]["open"]["by"] == "click" and cases[name]["open"]["states"]["select"] == "open", name
    center = cases["a_center"]
    assert set(center["states"]) == {"press", "release", "reopen"}
    assert center["states"]["press"]["select"] == "closed" and center["summary"]["popups"]["closed_at"] == "press", "the press rolls the select up"
    assert center["mouse"]["button"] == "left" and center["mouse"]["sent"] == [1, 1]
    assert cases["a_right"]["mouse"]["button"] == "right" and cases["a_right"]["events"][0]["button"] == 2


def test_the_double_click_is_two_presses_and_two_releases_with_a_state_read_after_each_inside_the_double_click_time(api_animation):
    case = RollupBrowser().rollup()["cases"]["a_dbl"]
    assert set(case["states"]) == {"press", "release", "press_2", "release_2", "reopen"} and case["mouse"]["sent"] == [1, 1, 1, 1]
    stamps = [case["states"][k]["t_ms"] for k in ("press", "release", "press_2", "release_2", "reopen")]
    assert stamps == sorted(stamps)
    assert case["mouse"]["seconds"] < 0.5, "the model's clock; on Windows the record keeps the seconds and the judge prints the double-click time"


def test_the_datalist_cases_say_what_opened_the_list_a_click_or_a_typed_letter(api_animation):
    cases = RollupBrowser().rollup()["cases"]
    assert cases["b_input"]["open"]["by"] == "typed" and cases["b_input"]["open"]["typed"] == [1, 1], "the click did not open it in the model"
    assert cases["b_toggle"]["open"]["by"] == "typed" and cases["b_toggle"]["summary"]["popups"]["watch"] == "autocomplete"
    assert cases["b_input"]["summary"]["popups"]["open"]["press"] == []
    clicking = RollupBrowser()
    clicking.click = lambda point: (clicking.open.add("autocomplete"), {"asked": list(point)})[1]
    opened = clicking.rollup_open_datalist({"input": INPUT}, typed=False)
    assert opened["by"] == "click" and opened["typed"] is None
    assert clicking.rollup_open_datalist({"input": INPUT}, typed=True)["by"] == "typed"


def test_the_wheel_cases_record_the_scroll_before_and_after_and_the_popup_states(api_animation):
    cases = RollupBrowser().rollup()["cases"]
    for name in ("c_page", "c_anchor", "c_ctx"):
        assert set(cases[name]["states"]) == {"wheel", "reopen"} and cases[name]["mouse"]["delta"] == -120 and cases[name]["mouse"]["wheel_sent"] == 1
    assert cases["c_page"]["summary"]["scroll_delta"] == {"after_1s": 0, "after_50ms": 0}, "the model's wheel only rolls the popup up"
    assert cases["c_ctx"]["open"]["by"] == "right click" and cases["c_ctx"]["summary"]["popups"]["watch"] == "context"
    assert cases["c_ctx"]["summary"]["popups"]["closed_at"] == "wheel"
    free = RollupBrowser()
    free.open.clear()
    mouse, states, scroll = free.rollup_wheel(PAGE)
    assert scroll == {"before": 0, "after_50ms": 100, "after_1s": 100} and rollup_record.scroll_delta(scroll) == {"after_1s": 100, "after_50ms": 100}


def test_the_item_case_records_which_option_the_select_ends_on_and_the_change_event(api_animation):
    case = RollupBrowser().rollup()["cases"]["d_item"]
    assert case["open"]["item"]["unit"] == "device" and case["summary"]["selection"] == {"before": 0, "after": 1, "value_after": "two", "changed": True}
    assert case["summary"]["events"]["change"]["count"] == 1 and case["summary"]["popups"]["closed_at"] == "release"


def test_a_button_that_went_down_goes_up_even_when_a_read_raised(api_animation):
    browser = RollupBrowser(button_fail=True)
    browser.open.add("select")
    with pytest.raises(marionette.MarionetteError):
        browser.rollup_press(ANCHOR, "left", 1)
    assert [e for e in browser.log if e[0] == "button"][-2:] == [("button", measure.MOUSEEVENTF_LEFTDOWN), ("button", measure.MOUSEEVENTF_LEFTUP)]


def test_a_case_this_browser_did_not_allow_is_not_possible_with_its_reason_and_the_others_still_run(api_animation):
    steps = RollupBrowser(anchor_opens=False).rollup()
    assert all("did not open" in steps["cases"][name]["not_possible"] for name in ("a_center", "c_page", "d_item"))
    assert "context menu" not in steps["cases"]["b_input"].get("not_possible", "") and "summary" in steps["cases"]["b_input"] and "summary" in steps["cases"]["c_ctx"]
    assert judge.step_is_complete(steps, "rollup")
    short = RollupBrowser(fail="item").rollup()["cases"]["d_item"]
    assert "has 1 items, not 2" in short["not_possible"]


def test_no_rollup_page_served_is_not_possible():
    browser = RollupBrowser()
    browser.urls = {}
    assert "no rollup page" in browser.surface(("rollup",), lambda: (browser.rollup(),))["rollup"]["not_possible"]


def test_the_step_runs_after_the_drag_in_the_launch_and_its_page_is_one_the_launch_serves():
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    assert source.index('if "drag" in steps_wanted:') < source.index('if "rollup" in steps_wanted:') < source.index("client.delete_session()")
    assert "rollup=surfaces.rollup_url(server.port)" in source
    assert (HERE / "rollup.html").is_file() and "/rollup.html" in measure.SERVED


# ---------------------------------------------------------------------------- the judge


def make_step(browser_factory=RollupBrowser):
    return browser_factory().rollup()


def test_the_judge_prints_every_case_and_a_difference_between_a_and_b_in_a_count_is_not_red(api_animation):
    step = make_step()
    assert judge.step_is_complete(step, "rollup")
    lines = judge.rollup_lines("rollup", step)
    assert lines[0].startswith("    rollup: scale 1.0 native window rect [-8, -8, 1928, 1040] ; SPI_GETCLIENTAREAANIMATION True (ok True) double-click time 500 ms")
    assert "prefers-reduced-motion: reduce False" in lines[0]
    for name in rollup_record.CASES:
        assert any(line.startswith(f"    rollup {name}: target ") for line in lines), name
    assert any(line.startswith("    rollup a_center heard: pointerdown x1 at s ") for line in lines)
    mutated = copy.deepcopy(step)
    mutated["cases"]["a_center"]["summary"]["events"]["click"]["count"] = 2
    mutated["cases"]["a_center"]["summary"]["events"]["click"]["first_ms"] = 999.0
    mutated["cases"]["a_center"]["states"]["press"]["t_ms"] = 5
    run_a = {"steps": {"rollup": step}}
    run_b = {"steps": {"rollup": mutated}}
    diff = judge.printed_differences(run_a, run_b)
    assert diff == [("rollup.cases.a_center.summary.events.click.count", 1, 2)], "the times are not compared, the counts are"


def test_a_missing_case_or_a_case_with_no_summary_or_no_reason_is_not_complete(api_animation):
    step = make_step()
    gone = copy.deepcopy(step)
    del gone["cases"]["c_ctx"]
    assert not judge.step_is_complete(gone, "rollup")
    bare = copy.deepcopy(step)
    del bare["cases"]["a_center"]["summary"]
    assert not judge.step_is_complete(bare, "rollup")
    silent = copy.deepcopy(step)
    silent["cases"]["a_center"] = {"not_possible": "  "}
    assert not judge.step_is_complete(silent, "rollup")


def test_the_header_of_the_workflow_says_what_the_rollup_round_adds_and_that_none_of_it_is_judged():
    text = (ROOT / ".github" / "workflows" / "retail-window-geometry.yml").read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ").strip() for line in text.split("\non:")[0].splitlines())
    for needle in ("The `rollup` round (10) adds `rollup`", "plan.PRINTED_STEPS", "after `drag`", "REAL one through SendInput", "Twelve cases",
                   "fresh load of rollup.html", "`a_center`", "`a_edge_in`", "`a_edge_out`", "`a_right`", "`a_dbl`", "`a_outside`", "GetDoubleClickTime",
                   "`b_input`", "`b_toggle`", "MOUSEEVENTF_WHEEL, mouseData -120", "`c_page`", "`c_anchor`", "`c_ctx`", "`d_item`", "scrollY",
                   "isTrusted", "PopupAutoComplete", "contentAreaContextMenu", "50 ms after the press, 50 ms after the release", "SPI_GETCLIENTAREAANIMATION",
                   "prefers-reduced-motion", "four scales of the request", "never red on the values", "a missing record is red"):
        assert needle in header, needle
    assert header.index("The `rollup` round") > header.index("The `drag` round")

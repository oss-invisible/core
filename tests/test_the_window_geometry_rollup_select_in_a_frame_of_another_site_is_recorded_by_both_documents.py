"""The `rollup` cases with the select in a frame of another site (no browser, no Windows).

scripts/retail/window_geometry/ (rollup_cross.html, rollup_frame.html, rollup_events.js, rollup_record.py, surfaces.py, the Session methods of
measure.py, the judge) against a small model of the browser. Held here:
  * five more cases after the twelve of rollup.html, in rollup_record.CASES: `f_center`, `f_outside`, `f_right`, `f_dbl`, `f_item`, each on
    a fresh load of rollup_cross.html, whose frame is rollup_frame.html on localhost (another site from the page's 127.0.0.1: out of process);
  * the dropdown is opened by a real click on its anchor in the frame; then a press and release on the anchor's centre, on a point of the top
    document outside the frame, a right press and release on the anchor, a double click on the anchor, or a press and release on the
    second item of the open dropdown; every input is a real one (SendInput helpers), never a synthesized event;
  * the frame's page and the top page record the same event kinds with the same fields as rollup.html; the frame's events reach the step by
    postMessage through the top page (the drag frame's pattern); each document's times are its own clock's, less its clock at the start;
  * the record keeps the events of both documents, the states of the dropdown 50 ms after the press, 50 ms after the release and a second
    after, the select's index and value in the frame, the focused element of each document, and whether the frame is out of process;
  * a frame that does not answer, or a missing page, is `not_possible` for that case alone; the record is printed and compared a with b
    (the times and the process ids aside), never red on the values; a missing case is red.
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
drag_record = load_window_geometry("drag_record")
judge = load_window_geometry("judge")
plan = load_window_geometry("plan")
marionette = load_window_geometry("marionette")
HERE = Path(measure.__file__).parent
TOP_HTML = (HERE / "rollup_cross.html").read_text(encoding="utf-8")
FRAME_HTML = (HERE / "rollup_frame.html").read_text(encoding="utf-8")
EVENTS_JS = (HERE / "rollup_events.js").read_text(encoding="utf-8")
ROLLUP_HTML = (HERE / "rollup.html").read_text(encoding="utf-8")
CHROME = {"devicePixelRatio": 1.0, "browser": {"x": 0, "y": 85, "width": 1900, "height": 900}, "windowState": 1}
NATIVE = {"client_origin": [0, 0], "client_rect": [0, 0, 1900, 985], "window_rect": [-8, -8, 1928, 1040]}
# the frame is at (200, 20) of the top document, the select at (20, 20) of the frame: (220, 40) CSS, 200 x 30, and the chrome is 85 px tall
ANCHOR, ITEM, OUTSIDE = (320, 140), (320, 203), (800, 155)
TOP_CLOCK, FRAME_CLOCK = 1000.0, 5000.0
FRAME_CASES = ("f_center", "f_outside", "f_right", "f_dbl", "f_item")


@pytest.fixture(autouse=True)
def faithful_and_instant(monkeypatch):
    def stub(read, ready=lambda v: True, **kwargs):
        value = read()
        return value, bool(ready(value))

    monkeypatch.setattr(measure, "wait_stable", stub)
    own_time(monkeypatch, measure, sleep=lambda seconds: None)


# ---------------------------------------------------------------------------- the pages


def script_types(text):
    return re.search(r"const types = (\[[^\]]*\]);", text.replace("\n", " ")).group(1)


def test_the_cases_are_the_eleven_of_the_page_and_then_the_five_with_the_select_in_a_frame_of_another_site():
    assert rollup_record.FRAME_CASES == FRAME_CASES and rollup_record.CASES == rollup_record.PAGE_CASES + FRAME_CASES
    assert len(rollup_record.PAGE_CASES) == 11 and len(rollup_record.CASES) == 16 and all(c.startswith("f_") for c in FRAME_CASES)


def test_the_recorder_of_the_two_new_pages_is_one_script_with_the_event_kinds_and_the_fields_of_the_page_of_the_rollup():
    assert json.loads(script_types(EVENTS_JS)) == list(rollup_record.TYPES) == json.loads(script_types(ROLLUP_HTML.split("<script>")[1]))
    pushed = EVENTS_JS.split("window.__events.push({")[1].split("});")[0]
    assert re.findall(r"\b(\w+): ", pushed) == list(rollup_record.FIELDS)
    for field in ("t: performance.now()", "trusted: e.isTrusted", "at: name(e.target)", "num(e, 'clientX')", "num(e, 'screenY')"):
        assert field in pushed, field
    assert "}, true);" in EVENTS_JS, "capture phase: focus, blur and scroll do not bubble"
    for page in (TOP_HTML, FRAME_HTML):
        assert '<script src="/rollup_events.js"></script>' in page


def test_the_top_page_holds_a_frame_whose_address_is_its_frame_parameter_and_has_a_plain_box_clear_of_it():
    assert re.search(r"<iframe id=f></iframe>", TOP_HTML) and "new URLSearchParams(location.search).get('frame')" in TOP_HTML
    assert "#f{position:absolute;left:200px;top:20px;width:400px;height:300px;border:0}" in TOP_HTML
    assert "#top_box{position:absolute;left:700px;top:20px;width:200px;height:100px" in TOP_HTML and "<div id=top_box>" in TOP_HTML
    assert (surfaces.ROLLUP_CROSS_FRAME_AT, surfaces.ROLLUP_CROSS_SELECT) == ((200, 20), {"x": 20, "y": 20, "width": 200, "height": 30})


def test_the_frame_has_a_select_of_six_options_at_the_place_the_points_assume_and_answers_the_top_page_by_postmessage():
    assert re.search(r"<select id=s>(<option>\w+</option>){6}</select>", FRAME_HTML)
    assert "#s{position:absolute;left:20px;top:20px;width:200px;height:30px}" in FRAME_HTML
    assert "source: 'rollup-frame'" in FRAME_HTML and "data.source !== 'rollup-parent'" in FRAME_HTML
    assert "data.cmd === 'reset'" in FRAME_HTML and "data.cmd === 'record'" in FRAME_HTML and "events: window.__events, state: window.__rollupState()" in FRAME_HTML
    assert "addEventListener('load', () => say({kind: 'hello'}))" in FRAME_HTML
    assert "source: 'rollup-parent'" in TOP_HTML and "data.source !== 'rollup-frame'" in TOP_HTML
    assert "window.__frameHello = true" in TOP_HTML and "window.__frameReply = data" in TOP_HTML and "window.__frameReply = null" in TOP_HTML


@pytest.mark.timeout(60)  # bounds a hang of the local server only; the fetches wait for its answer
def test_the_server_serves_the_new_pages_and_the_frame_is_another_site_than_the_top_page():
    server = measure.PageServer()
    try:
        for path, needle in (("/rollup_cross.html", b"rollup-parent"), ("/rollup_frame.html", b"<select id=s>"), ("/rollup_events.js", b"__rollupState")):
            with urllib.request.urlopen(f"http://127.0.0.1:{server.port}{path}") as response:
                assert response.status == 200 and needle in response.read(), path
    finally:
        server.close()
    url = surfaces.rollup_cross_url(5001, 5002)
    assert url == "http://127.0.0.1:5001/rollup_cross.html?frame=http%3A%2F%2Flocalhost%3A5002%2Frollup_frame.html"
    assert "rollup_cross=surfaces.rollup_cross_url(server.port, cross.port)" in (HERE / "measure.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------- the points


def test_the_anchor_is_the_select_in_the_frame_and_the_outside_point_is_the_box_of_the_top_document():
    rects = {"frame": {"x": 200, "y": 20, "width": 400, "height": 300}, "top_box": {"x": 700, "y": 20, "width": 200, "height": 100}}
    points = surfaces.rollup_cross_points(CHROME, NATIVE, rects)
    assert points["anchor"]["rect"] == {"left": 220, "top": 125, "right": 420, "bottom": 155}
    assert (points["anchor"]["center"], points["anchor"]["edge_in"], points["anchor"]["edge_out"]) == (ANCHOR, (419, 140), (420, 140))
    assert points["outside"] == OUTSIDE and not (200 <= OUTSIDE[0] < 600), "outside the frame (400 wide at 200)"


# ---------------------------------------------------------------------------- the step on a model of the browser


class CrossClient:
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


class CrossBrowser(measure.Session):
    """A Session with no browser and no Windows. The model: the select is in the frame; a left press and release on its anchor opens its
    dropdown when none is open; any press while it is open closes it (the rollup) and the press goes where it lands: the frame hears it on
    the anchor, the top document hears it elsewhere; a release on an item of the open dropdown selects it. The frame and the top document
    have clocks of their own (TOP_CLOCK and FRAME_CLOCK)."""

    def __init__(self, silent_frame=False, drop_pids=False):
        super().__init__(None, Path("."), None, {"rollup_cross": surfaces.rollup_cross_url(5001, 5002), "rollup": surfaces.rollup_url(5001)})
        self.client = CrossClient(self)
        self.silent_frame, self.drop_pids = silent_frame, drop_pids
        self.log, self.cursor, self.loads, self.reply = [], (0, 0), 0, None
        self.load()

    def load(self):
        self.loads += 1
        self.open, self.top, self.frame, self.selected, self.down, self.dropdown_at_press = False, [], [], 0, None, False
        self.top_now, self.frame_now = TOP_CLOCK, FRAME_CLOCK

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

    def on_anchor(self):
        x, y = self.cursor
        return 220 <= x < 420 and 125 <= y < 155

    def in_dropdown(self):
        x, y = self.cursor
        return self.open and 220 <= x < 420 and 155 <= y < 335

    def hear(self, side, kind, at, **kw):
        clock = "top_now" if side == "top" else "frame_now"
        setattr(self, clock, getattr(self, clock) + 20)
        (self.top if side == "top" else self.frame).append(dict({"type": kind, "t": getattr(self, clock), "trusted": True, "at": at, "button": 0,
                                                                "buttons": 1, "detail": 1, "cx": 100, "cy": 40, "sx": 108, "sy": 112}, **kw))

    def button(self, flag):
        self.log.append(("button", flag))
        right = flag in (measure.MOUSEEVENTF_RIGHTDOWN, measure.MOUSEEVENTF_RIGHTUP)
        down = flag in (measure.MOUSEEVENTF_LEFTDOWN, measure.MOUSEEVENTF_RIGHTDOWN)
        side, at = ("frame", "s") if self.on_anchor() else ("top", "top_box") if 700 <= self.cursor[0] < 900 else ("top", "html")
        if down:
            self.dropdown_at_press, was_in = self.open, self.in_dropdown()
            if self.open:
                self.open = False if not was_in else self.open
            if not was_in:
                self.hear(side, "pointerdown", at, button=2 if right else 0)
                self.hear(side, "mousedown", at, button=2 if right else 0)
        else:
            if self.dropdown_at_press and self.in_dropdown():
                self.selected, self.open = 1, False
                self.hear("frame", "change", "s", button=None, buttons=None)
            else:
                if not self.dropdown_at_press and self.on_anchor() and not right:
                    self.open = True
                self.hear(side, "pointerup", at, button=2 if right else 0)
                self.hear(side, "mouseup", at, button=2 if right else 0)
                self.hear(side, "click" if not right else "auxclick", at, button=2 if right else 0)
        return 1

    # Marionette
    def chrome(self, script, args=None):
        self.client.context = "chrome"
        if script == measure.CHROME_STATE:
            return dict(CHROME)
        if script == surfaces.DRAG_PROCESSES:
            if self.drop_pids:
                return {"top": {"pid": None}, "frame": None}
            return {"fissionAutostart": True, "children": 1, "top": {"pid": 4141, "remoteType": "webIsolated=http://127.0.0.1"},
                    "frame": {"pid": 4242, "remoteType": "webIsolated=http://localhost"}}
        if script == surfaces.POPUP_STATES:
            return {"select": "open" if self.open else "closed", "autocomplete": "closed", "context": "closed"}
        if script == surfaces.SELECT_POPUP:
            return {"state": "open", "outer": {"x": 220, "y": 155, "width": 200, "height": 180}, "client": {"x": 0, "y": 0, "width": 200, "height": 180},
                    "items": [{"label": str(i), "rect": {"x": 0, "y": 3 + 30 * i, "width": 200, "height": 30}} for i in range(6)]}
        raise AssertionError(f"unexpected chrome script {script[:50]!r}")

    def top_state(self):
        return {"scrollY": 0, "selectedIndex": None, "value": None, "active": "html", "now": self.top_now}

    def frame_state(self):
        return {"scrollY": 0, "selectedIndex": self.selected, "value": ["one", "two"][self.selected], "active": "s" if self.selected else "body",
                "now": self.frame_now}

    def content(self, script, args=None):
        self.client.context = "content"
        if script == surfaces.ROLLUP_CROSS_READY:
            return True
        if script == surfaces.ROLLUP_CROSS_RECTS:
            return {"frame": {"x": 200, "y": 20, "width": 400, "height": 300}, "top_box": {"x": 700, "y": 20, "width": 200, "height": 100}}
        if script == surfaces.ROLLUP_RESET:
            self.top = []
            return True
        if script == surfaces.ROLLUP_STATE:
            return json.dumps(self.top_state())
        if script == surfaces.ROLLUP_EVENTS:
            return json.dumps(self.top)
        if script == surfaces.ROLLUP_ASK_FRAME:
            self.log.append(("ask", args[0]))
            if args[0] == "reset":
                self.frame = []
            self.reply = None if self.silent_frame else ({"kind": "reset"} if args[0] == "reset" else
                                                         {"kind": "record", "events": list(self.frame), "state": self.frame_state()})
            return True
        if script == surfaces.ROLLUP_FRAME_REPLY:
            return json.dumps(self.reply)
        if script == surfaces.REDUCED_MOTION:
            return False
        raise AssertionError(f"unexpected content script {script[:50]!r}")


class OnlyFrameCases(CrossBrowser):
    """The page cases are out of this model: each is not possible, and the five of the frame run."""

    def rollup_page(self, hwnd):
        raise surfaces.StepNotPossible("the page cases are not part of this model")


@pytest.fixture
def api_animation(monkeypatch):
    monkeypatch.setattr(measure, "client_area_animation", lambda: {"ok": True, "enabled": True, "double_click_ms": 500})


def case_of(name, browser=None):
    browser = browser or CrossBrowser()
    return browser, browser.rollup_case(name, 1)


def test_rollup_runs_the_five_cases_of_the_frame_after_the_twelve_and_each_is_on_a_fresh_load_of_the_cross_page(api_animation):
    browser = OnlyFrameCases()
    step = browser.rollup()
    assert list(step["cases"]) == list(rollup_record.CASES) and all("not_possible" in step["cases"][n] for n in rollup_record.PAGE_CASES)
    assert [n for n in step["cases"] if "summary" in step["cases"][n]] == list(FRAME_CASES)
    assert [e for e in browser.log if e[0] == "navigate"] == [("navigate", surfaces.rollup_cross_url(5001, 5002))] * 5 and browser.loads == 6
    assert judge.step_is_complete(step, "rollup"), "eleven not possible with their reasons and five records"


def test_the_dropdown_is_opened_by_a_real_click_on_the_anchor_in_the_frame_then_the_case_presses_where_it_says():
    targets, buttons, sent = {}, {}, {}
    for name in FRAME_CASES:
        browser, case = case_of(name)
        assert case["open"]["by"] == "click" and case["open"]["states"]["select"] == "open", name
        targets[name], buttons[name], sent[name] = tuple(case["points"]["target"]), case["mouse"]["button"], case["mouse"]["sent"]
    assert targets == {"f_center": ANCHOR, "f_outside": OUTSIDE, "f_right": ANCHOR, "f_dbl": ANCHOR, "f_item": ITEM}
    assert buttons == {"f_center": "left", "f_outside": "left", "f_right": "right", "f_dbl": "left", "f_item": "left"}
    assert sent["f_dbl"] == [1, 1, 1, 1] and sent["f_center"] == [1, 1]


def test_the_double_click_is_two_presses_and_two_releases_read_after_each_inside_the_double_click_time():
    _, case = case_of("f_dbl")
    assert set(case["states"]) == {"press", "release", "press_2", "release_2", "reopen"}
    counted = case["summary"]["frame"]["events"]
    assert (counted["pointerdown"]["count"], counted["pointerup"]["count"], counted["click"]["count"]) == (2, 2, 2), "the frame heard both clicks"
    assert case["mouse"]["seconds"] < 0.5


def test_the_second_item_is_taken_from_the_dropdowns_screen_rectangle_and_the_select_ends_on_it():
    _, case = case_of("f_item")
    assert case["open"]["item"]["unit"] == "device" and case["summary"]["selection"] == {"before": 0, "after": 1, "value_after": "two", "changed": True}
    assert case["summary"]["frame"]["events"]["change"]["count"] == 1 and case["summary"]["popups"]["closed_at"] == "release"


def test_the_frame_hears_a_press_on_its_anchor_and_the_top_document_hears_a_press_outside_the_frame_each_by_its_own_clock():
    _, center = case_of("f_center")
    _, outside = case_of("f_outside")
    assert center["summary"]["frame"]["order"][:2] == ["pointerdown", "mousedown"] and center["summary"]["top"]["order"] == []
    assert outside["summary"]["top"]["order"][:2] == ["pointerdown", "mousedown"] and outside["summary"]["frame"]["order"] == []
    assert outside["summary"]["top"]["events"]["pointerdown"]["first_at"] == "top_box"
    assert center["summary"]["frame"]["events"]["pointerdown"] == {"count": 1, "first_ms": 20.0, "first_at": "s"}, "frame clock less the frame's start"
    assert outside["summary"]["top"]["events"]["pointerdown"]["first_ms"] == 20.0, "top clock less the top's start, not the frame's"
    assert [e["t"] for e in center["frame_events"]][0] > FRAME_CLOCK and all(e["t"] < FRAME_CLOCK for e in outside["events"])
    assert center["summary"]["frame"]["all_trusted"] is True and center["frame_before"]["now"] > FRAME_CLOCK > center["page_before"]["now"] >= TOP_CLOCK


def test_the_record_keeps_the_events_of_both_documents_the_states_of_both_and_the_dropdown_at_three_moments():
    _, case = case_of("f_center")
    assert set(case) >= {"points", "rects", "open", "mouse", "states", "page_before", "page_after", "events", "frame_before", "frame_after",
                         "frame_events", "processes", "out_of_process", "summary"}
    assert set(case["states"]) == {"press", "release", "reopen"} and case["states"]["press"]["select"] == "closed"
    assert case["summary"]["popups"]["closed_at"] == "press" and case["summary"]["popups"]["watch"] == "select"
    assert case["summary"]["active"] == {"frame_before": "body", "frame_after": "body", "top_before": "html", "top_after": "html"}
    assert [e["type"] for e in case["frame_events"]] == ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]


def test_the_record_says_whether_the_frame_is_out_of_process_as_the_drag_does():
    _, case = case_of("f_center")
    assert case["out_of_process"] is True and case["processes"]["frame"]["pid"] != case["processes"]["top"]["pid"]
    assert case["out_of_process"] == drag_record.out_of_process(case["processes"])
    assert case_of("f_center", CrossBrowser(drop_pids=True))[1]["out_of_process"] is None


def test_the_frames_events_come_by_postmessage_through_the_top_page_never_by_a_command_into_the_frame():
    browser, _ = case_of("f_center")
    assert [e for e in browser.log if e[0] == "ask"] == [("ask", "reset"), ("ask", "record"), ("ask", "record")]
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    code = source[source.index("    def rollup_frame_ask("):source.index("    def popup_sizes_variant(")]
    for forbidden in ("synthesize", "perform_actions", "WebDriver:PerformActions", "juggler", "Juggler", "dispatchEvent", "MouseEvent(", "switch_to_frame"):
        assert forbidden not in code, forbidden
    assert "self.rollup_open_select(" in code and "self.rollup_press(" in code, "the real input of the other cases"


def test_a_frame_that_does_not_answer_makes_that_case_not_possible_and_the_others_still_run(api_animation):
    steps = OnlyFrameCases(silent_frame=True).rollup()
    assert all("did not answer 'reset'" in steps["cases"][name]["not_possible"] for name in FRAME_CASES)
    assert judge.step_is_complete(steps, "rollup")


def test_a_launch_that_serves_no_cross_page_makes_the_five_cases_not_possible_and_not_the_twelve(api_animation):
    browser = OnlyFrameCases()
    del browser.urls["rollup_cross"]
    steps = browser.rollup()
    assert all("no cross-site rollup page" in steps["cases"][name]["not_possible"] for name in FRAME_CASES)


def test_a_frame_that_never_loads_is_not_possible_for_the_case():
    browser = CrossBrowser()
    browser.content = lambda script, args=None: False if script == surfaces.ROLLUP_CROSS_READY else CrossBrowser.content(browser, script, args)
    with pytest.raises(surfaces.StepNotPossible, match="did not load"):
        browser.rollup_case("f_center", 1)


# ---------------------------------------------------------------------------- the judge, the plan


def full_step(api=None):
    browser = OnlyFrameCases()
    return browser.rollup()


def test_the_judge_prints_each_frame_case_with_what_the_frame_and_the_top_document_heard(api_animation):
    lines = judge.rollup_lines("rollup", full_step())
    for name in FRAME_CASES:
        assert any(line.startswith(f"    rollup {name}: target ") and "frame out of process True" in line for line in lines), name
        assert any(line.startswith(f"    rollup {name} frame heard: ") for line in lines) and any(line.startswith(f"    rollup {name} top heard: ") for line in lines)
    assert any("rollup f_center frame heard: pointerdown x1 at s 20.0 ms" in line for line in lines)
    assert any("rollup f_outside top heard: pointerdown x1 at top_box" in line for line in lines)
    assert any("rollup a_center: NOT POSSIBLE" in line for line in lines)


def test_a_difference_between_a_and_b_in_a_count_of_the_frame_is_printed_and_the_times_and_the_process_ids_are_not_compared(api_animation):
    step = full_step()
    mutated = copy.deepcopy(step)
    case = mutated["cases"]["f_center"]
    case["summary"]["frame"]["events"]["click"]["count"] = 2
    case["summary"]["frame"]["events"]["click"]["first_ms"] = 999.0
    case["summary"]["top"]["events"]["pointerdown"]["first_ms"] = 999.0
    case["processes"]["frame"]["pid"] = 1
    case["states"]["press"]["t_ms"] = 5
    case["frame_events"].append({"type": "click"})
    diff = judge.printed_differences({"steps": {"rollup": step}}, {"steps": {"rollup": mutated}})
    assert diff == [("rollup.cases.f_center.summary.frame.events.click.count", 1, 2)]
    flipped = copy.deepcopy(step)
    flipped["cases"]["f_center"]["out_of_process"] = False
    assert judge.printed_differences({"steps": {"rollup": step}}, {"steps": {"rollup": flipped}}) == [("rollup.cases.f_center.out_of_process", True, False)]


def test_a_missing_frame_case_or_one_with_no_summary_or_no_reason_is_not_complete(api_animation):
    step = full_step()
    gone = copy.deepcopy(step)
    del gone["cases"]["f_item"]
    assert not judge.step_is_complete(gone, "rollup")
    bare = copy.deepcopy(step)
    del bare["cases"]["f_dbl"]["summary"]
    assert not judge.step_is_complete(bare, "rollup")
    silent = copy.deepcopy(step)
    silent["cases"]["f_right"] = {"not_possible": " "}
    assert not judge.step_is_complete(silent, "rollup")


def test_the_cases_of_the_frame_are_in_the_step_that_is_planned_for_a_and_b_printed_and_not_judged():
    assert "rollup" in plan.steps_for("a", ["a", "b"], True) and "rollup" in plan.steps_for("b", ["a", "b"], True)
    assert "rollup" not in plan.steps_for("c", ["a", "b", "c"], True) and "rollup" in plan.PRINTED_STEPS and "rollup" not in plan.COMPARED_STEPS


def test_the_header_of_the_workflow_says_what_the_cases_with_the_select_in_a_frame_do():
    text = (ROOT / ".github" / "workflows" / "retail-window-geometry.yml").read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ").strip() for line in text.split("\non:")[0].splitlines())
    for needle in ("five more cases of `rollup` with the select in a frame of another site", "rollup_cross.html", "rollup_frame.html", "out of process",
                   "by postMessage", "`f_center`", "`f_outside`", "`f_right`", "`f_dbl`", "`f_item`", "GetDoubleClickTime",
                   "50 ms after the press, 50 ms after the release and a second after it", "a missing record is red"):
        assert needle in header, needle

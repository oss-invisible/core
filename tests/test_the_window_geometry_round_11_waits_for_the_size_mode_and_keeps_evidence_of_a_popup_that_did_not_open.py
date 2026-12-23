"""Round 11 of the window-geometry capture: the `maximized` step waits for the size mode, a popup that did not open leaves evidence, one scale (no browser, no Windows).

scripts/retail/window_geometry/ (measure.py, native.py, surfaces.py, the judge) against small models of the browser. Held here:
  * after window.maximize() the `maximized` step waits until the chrome's windowState is maximized AND the size mode attribute of the window
    is `maximized`, and records `sizemode_settled`; a size mode that never turns is recorded as read, with `sizemode_settled` false, not as a failure;
  * every `not_possible` of `rollup`, `popup_sizes` and `popup_fresh` that is a popup that did not open carries `evidence` next to its reason:
    `foreground`, `at_point`, `chrome_popups`, `page_events` and `cursor`; a part that cannot be read is a string and the others stay; the judge
    prints the evidence on one line, keeps the record complete and is not red;
  * the committed request names the scale 2 only, and the judge asks for the scales the request names: one scale is not red.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from _retail_scripts import ROOT, load_window_geometry
from test_the_window_geometry_judge_compares_with_the_core_table import TABLE, evaluate, two_launches
from test_the_window_geometry_popup_sizes_opens_seven_popups_by_a_real_click_and_reads_each_at_three_moments import Clock, PopupBrowser
from test_the_window_geometry_rollup_is_real_input_while_a_popup_is_open_recorded_by_the_page import RollupBrowser
from _module_time import own_time

pytestmark = pytest.mark.unit

measure = load_window_geometry("measure")
surfaces = load_window_geometry("surfaces")
judge = load_window_geometry("judge")
rollup_record = load_window_geometry("rollup_record")
marionette = load_window_geometry("marionette")
request_file = load_window_geometry("request")
HERE = Path(measure.__file__).parent
PARTS = {"foreground", "at_point", "chrome_popups", "page_events", "cursor", "gui_thread", "buttons", "drag", "parent_input"}


def looping(read, ready=lambda v: True, **kwargs):
    """wait_stable without a clock: reads until `ready` (at most twenty reads) and says whether it was."""
    value = None
    for _ in range(20):
        value = read()
        if ready(value):
            return value, True
    return value, False


@pytest.fixture(autouse=True)
def waits_without_a_clock(monkeypatch):
    monkeypatch.setattr(measure, "wait_stable", looping)
    own_time(monkeypatch, measure, sleep=lambda seconds: None)


# ---------------------------------------------------------------------------- 1. the size mode of the maximized window


class Maximizing(measure.Session):
    """A window whose size mode attribute follows its state by `lag` reads: maximize() sets the state at once, the attribute turns after `lag`
    reads of CHROME_SIZE; CHROME_STATE (what record() reads) says what the attribute is at that moment."""

    def __init__(self, lag):
        super().__init__(None, Path("."), None, {})
        self.lag, self.reads, self.maximizing = lag, 0, False

    def sizemode(self):
        return "maximized" if self.maximizing and self.reads > self.lag else "normal"

    def chrome(self, script, args=None):
        if script == "window.maximize(); return true;":
            self.maximizing = True
            return True
        if script == measure.CHROME_SIZE:
            self.reads += 1
            return [self.maximizing, 1900, 900, 1936, 1049, self.sizemode()]
        if script == measure.CHROME_STATE:
            return {"windowState": 1 if self.maximizing else 3, "sizemode": self.sizemode()}
        raise AssertionError(script[:60])

    def content(self, script, args=None):
        if script == measure.CONTENT_SIZE:
            return [1936, 1049, 1900, 900]
        if script == surfaces.EARLY:
            return json.dumps(None)
        raise AssertionError(script[:60])

    def record(self):
        return {"chrome": self.chrome(measure.CHROME_STATE), "native": {}, "input": [], "content": {}}


def test_the_recorded_size_mode_is_maximized_when_the_attribute_turns_only_at_the_third_read():
    step = Maximizing(lag=2).maximized()
    assert step["chrome"]["sizemode"] == "maximized" and step["chrome"]["windowState"] == 1
    assert step["settled"] is True and step["sizemode_settled"] is True


def test_the_size_mode_is_read_in_the_same_reading_as_the_window_state_and_waited_for_on_its_own_after_the_state():
    assert measure.CHROME_SIZE.count("sizemode") == 1 and "document.documentElement.getAttribute('sizemode')" in measure.CHROME_SIZE
    assert measure.CHROME_SIZE.index("STATE_MAXIMIZED") < measure.CHROME_SIZE.index("sizemode")
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    body = source[source.index("    def maximized(self)"):source.index("    # ----- round 5")]
    assert "wait_stable(read, ready=lambda v: v[0][0] is True)" in body, "`settled` describes the window: its state"
    assert 'ready=lambda v: v == "maximized"' in body and "surfaces.SIZEMODE_TIMEOUT" in body, "the size mode is waited for on its own, with a timeout"


def test_a_size_mode_that_never_turns_is_recorded_as_read_with_sizemode_settled_false_and_settled_still_says_the_window_is_maximized():
    step = Maximizing(lag=10 ** 6).maximized()
    assert step["chrome"]["sizemode"] == "normal" and step["sizemode_settled"] is False and step["settled"] is True
    assert judge.step_is_complete(dict(step, native={"window_rect": [0, 0, 1, 1]}), "maximized")


# ---------------------------------------------------------------------------- 2. the evidence of a popup that did not open


class Evidence:
    """What Windows, the chrome and the page say, for a model: the foreground window is the browser's, the point is over the browser's window, one
    popup of the chrome is open, and the page has not heard what a click would have made it hear."""

    fail = ()

    def foreground_facts(self, browser):
        if "foreground" in self.fail:
            raise OSError("GetForegroundWindow failed")
        return {"hwnd": 1, "class": "MozillaWindowClass", "root": 1, "root_class": "MozillaWindowClass", "root_owner": 1,
                "root_owner_class": "MozillaWindowClass", "is_browser": browser == 1, "root_is_browser": True, "root_owner_is_browser": True}

    def point_facts(self, point, browser):
        if "at_point" in self.fail:
            raise OSError("WindowFromPoint failed")
        return {"hwnd": 7, "class": "MozillaCompositorWindowClass", "root": 1, "root_class": "MozillaWindowClass", "root_owner": 1,
                "root_owner_class": "MozillaWindowClass", "is_browser": False, "root_is_browser": True, "root_owner_is_browser": True,
                "point": list(point)}

    def cursor_facts(self):
        if "cursor" in self.fail:
            raise OSError("GetCursorPos failed")
        return [120, 120]

    def gui_thread_facts(self, browser):
        if "gui_thread" in self.fail:
            raise OSError("GetGUIThreadInfo failed")
        return {"ok": True, "thread": 9, "flags": 0, "flags_decoded": [], "hwndActive": None, "hwndFocus": None, "hwndCapture": None,
                "hwndMenuOwner": None, "hwndMoveSize": None}

    def buttons_facts(self):
        if "buttons" in self.fail:
            raise OSError("GetAsyncKeyState failed")
        return {"left": {"raw": 0, "down": False}, "right": {"raw": 0, "down": False}, "middle": {"raw": 0, "down": False}, "swapped": False}

    def evidence_drag(self):
        if "drag" in self.fail:
            raise marionette.MarionetteError("drag read failed")
        return {"session": None}

    def evidence_parent_input(self):
        if "parent_input" in self.fail:
            raise marionette.MarionetteError("counter read failed")
        return {"installed": True, "counts": {"pointerdown": 1}, "last": []}

    def evidence_chrome(self):
        if "chrome_popups" in self.fail:
            raise marionette.MarionetteError("chrome read failed")
        return {"popups": [{"id": "PopupAutoComplete", "localName": "panel", "state": "open", "screenX": 20, "screenY": 135, "rect": None}],
                "activeWindow": "chrome://browser/content/browser.xhtml", "focusedWindow": "http://127.0.0.1:5001/rollup.html",
                "focusedElement": "s", "windowState": 1}

    def evidence_page(self):
        if "page_events" in self.fail:
            raise marionette.MarionetteError("page read failed")
        return json.dumps({"hasFocus": True, "active": "s", "visibility": "visible", "popup": "none", "events": [{"type": "pointerdown"}]})

    def chrome(self, script, args=None):
        if script == surfaces.EVIDENCE_DRAG:
            return self.evidence_drag()
        if script == surfaces.PARENT_INPUT_READ:
            return self.evidence_parent_input()
        if script in (surfaces.PARENT_INPUT_INSTALL, surfaces.PARENT_INPUT_RESET):
            self.log.append(("parent_input", "install" if script == surfaces.PARENT_INPUT_INSTALL else "reset"))
            return True
        return self.evidence_chrome() if script == surfaces.EVIDENCE_CHROME else super().chrome(script, args)

    def content(self, script, args=None):
        return self.evidence_page() if script == surfaces.EVIDENCE_PAGE else super().content(script, args)


class StuckRollup(Evidence, RollupBrowser):
    def __init__(self, fail=()):
        super().__init__(anchor_opens=False)
        self.fail = fail

    def rollup_frame_ask(self, cmd):
        return {"kind": "record", "events": [{"type": "pointerdown"}], "state": {}}


def case_of(name, fail=()):
    browser = StuckRollup(fail)
    return browser.rollup()["cases"][name]


def test_a_rollup_case_whose_dropdown_did_not_open_carries_the_nine_parts_of_the_evidence_next_to_its_reason():
    case = case_of("a_center")
    assert "did not open" in case["not_possible"] and set(case["evidence"]) == PARTS
    assert case["evidence"]["foreground"]["class"] == "MozillaWindowClass" and case["evidence"]["foreground"]["is_browser"] is True
    assert case["evidence"]["at_point"]["point"] == [120, 120] and case["evidence"]["at_point"]["class"] == "MozillaCompositorWindowClass"
    assert case["evidence"]["at_point"]["root_is_browser"] is True and case["evidence"]["at_point"]["is_browser"] is False
    assert [p["id"] for p in case["evidence"]["chrome_popups"]["popups"]] == ["PopupAutoComplete"]
    assert case["evidence"]["page_events"]["events"] == [{"type": "pointerdown"}] and case["evidence"]["page_events"]["hasFocus"] is True
    assert case["evidence"]["cursor"] == [120, 120]


def test_the_datalist_and_the_context_menu_cases_carry_it_too_at_their_own_click_points():
    browser = StuckRollup()
    browser.rollup_open = lambda popup: False  # nothing opens, whatever is clicked
    cases = browser.rollup()["cases"]
    assert "datalist did not open" in cases["b_input"]["not_possible"] and set(cases["b_input"]["evidence"]) == PARTS
    assert cases["b_input"]["evidence"]["at_point"]["point"] == [120, 180], "the input's centre"
    assert "context menu did not open" in cases["c_ctx"]["not_possible"] and set(cases["c_ctx"]["evidence"]) == PARTS
    assert cases["c_ctx"]["evidence"]["at_point"]["point"] == [400, 155], "the plain box's centre"


@pytest.mark.parametrize("part", sorted(PARTS))
def test_one_part_that_cannot_be_read_is_a_string_and_the_others_and_the_reason_stay(part):
    case = case_of("a_center", fail=(part,))
    assert isinstance(case["evidence"][part], str) and case["evidence"][part].startswith("error: ")
    assert set(case["evidence"]) == PARTS and all(not isinstance(case["evidence"][p], str) for p in PARTS - {part}), case["evidence"]
    assert "did not open" in case["not_possible"]


class StuckPopups(Evidence, PopupBrowser):
    def __init__(self, clock, fail=(), blocked=("popup",)):
        super().__init__(clock, blocked=blocked)
        self.fail = fail


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(measure, "time", SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep))
    return clock


def test_a_popup_sizes_variant_that_opened_nothing_carries_the_evidence_with_the_click_point(clock):
    step = StuckPopups(clock).popup_sizes()
    variant = step["variants"]["popup"]
    assert "nothing opened" in variant["not_possible"] and variant["features"] == "popup" and set(variant["evidence"]) == PARTS
    assert variant["evidence"]["at_point"]["point"] == [200, 113], "the middle of #open, where the real click went"
    assert all("evidence" not in v for n, v in step["variants"].items() if n != "popup") and judge.step_is_complete(step, "popup_sizes")
    failing = StuckPopups(clock, fail=("at_point",)).popup_sizes()["variants"]["popup"]["evidence"]
    assert failing["at_point"].startswith("error: OSError") and set(failing) == PARTS and isinstance(failing["foreground"], dict)


def test_a_popup_fresh_phase_whose_popup_did_not_open_carries_it_through_the_shared_helper(clock):
    from test_the_window_geometry_launch_f_takes_popup_fresh_on_a_fresh_profile_before_the_window_is_moved import FreshBrowser

    class Stuck(Evidence, FreshBrowser):
        pass

    browser = Stuck(clock, block_at=3)
    step = browser.popup_fresh()
    assert set(step["phases"]["control_h2"]["evidence"]) == PARTS and "nothing opened" in step["phases"]["control_h2"]["not_possible"]
    assert "evidence" not in step["phases"]["fresh"] and judge.step_is_complete(step, "popup_fresh")


def test_a_not_possible_without_a_cause_that_has_evidence_stays_a_sentence():
    assert measure.Session.not_possible(surfaces.StepNotPossible("no popup page was served")) == {"not_possible": "no popup page was served"}
    assert measure.Session.not_possible(marionette.MarionetteError("x")) == {"not_possible": "marionette: x"}
    assert measure.Session.not_possible(surfaces.StepNotPossible("a", {"cursor": [1, 2]})) == {"not_possible": "a", "evidence": {"cursor": [1, 2]}}


# ---------------------------------------------------------------------------- the Windows reads of the evidence


class User32:
    """GetForegroundWindow, WindowFromPoint, GetAncestor, GetClassNameW and GetCursorPos of a model: window 5 (the browser) owns window 9."""

    CLASSES, ROOT, OWNER = {5: "MozillaWindowClass", 9: "MozillaCompositorWindowClass", 3: "Shell_TrayWnd"}, {9: 5, 5: 5, 3: 3}, {9: 5, 5: 5, 3: 3}

    def __init__(self, foreground, under):
        self.foreground, self.under, self.asked = foreground, under, []

    def GetForegroundWindow(self):  # noqa: N802
        return self.foreground

    def WindowFromPoint(self, point):  # noqa: N802
        self.asked.append((point.x, point.y))
        return self.under

    def GetAncestor(self, hwnd, flag):  # noqa: N802
        return (self.ROOT if flag == surfaces.GA_ROOT else self.OWNER)[hwnd]

    def GetClassNameW(self, hwnd, buffer, size):  # noqa: N802
        buffer.value = self.CLASSES[hwnd]
        return len(buffer.value)

    def GetCursorPos(self, pointer):  # noqa: N802
        pointer._obj.x, pointer._obj.y = 321, 654
        return 1


def test_the_windows_reads_say_which_window_has_the_foreground_which_is_under_the_point_and_whether_each_is_the_browser(monkeypatch):
    user32 = User32(foreground=3, under=9)
    monkeypatch.setattr(measure, "api", lambda: SimpleNamespace(user32=user32))
    taskbar = measure.foreground_facts(5)
    assert taskbar == {"hwnd": 3, "class": "Shell_TrayWnd", "root": 3, "root_class": "Shell_TrayWnd", "root_owner": 3, "root_owner_class": "Shell_TrayWnd",
                       "is_browser": False, "root_is_browser": False, "root_owner_is_browser": False}
    under = measure.point_facts((319, 140), 5)
    assert user32.asked == [(319, 140)] and under["point"] == [319, 140] and under["class"] == "MozillaCompositorWindowClass"
    assert (under["is_browser"], under["root_is_browser"], under["root_owner_is_browser"], under["root"], under["root_owner"]) == (False, True, True, 5, 5)
    assert measure.cursor_facts() == [321, 654]
    user32.foreground = 5
    assert measure.foreground_facts(5)["is_browser"] is True
    user32.foreground = None
    assert measure.foreground_facts(5)["class"] is None and measure.foreground_facts(5)["is_browser"] is False


def test_the_user32_calls_of_the_evidence_have_prototypes_in_native_py():
    source = (HERE / "native.py").read_text(encoding="utf-8")
    for call in ("GetForegroundWindow", "WindowFromPoint", "GetAncestor", "GetClassNameW", "GetCursorPos"):
        assert f"user32.{call}," in source, call
    assert "proto(user32.WindowFromPoint, w.HWND, POINT)" in source, "the point goes by value"


def test_the_chrome_script_lists_the_menupopups_and_panels_that_are_not_closed_and_the_focus_the_manager_reports():
    script = surfaces.EVIDENCE_CHROME
    for needle in ('querySelectorAll("menupopup, panel")', 'e.state !== "closed"', "e.id", "e.localName", "e.state", "e.screenX", "e.screenY",
                   "getBoundingClientRect()", "Services.focus.activeWindow", "Services.focus.focusedWindow"):
        assert needle in script, needle
    page = surfaces.EVIDENCE_PAGE
    for needle in ("document.hasFocus()", "document.activeElement", "document.visibilityState", "w.__events"):
        assert needle in page, needle


# ---------------------------------------------------------------------------- the judge


def stuck_step():
    return StuckRollup().rollup()


def test_the_judge_prints_the_evidence_of_each_not_possible_case_on_one_line_and_the_step_stays_complete_and_not_red():
    step = stuck_step()
    lines = judge.rollup_lines("rollup", step)
    line = next(line for line in lines if line.startswith("    rollup a_center evidence: "))
    assert "foreground MozillaWindowClass 1" in line and "is the browser window True" in line and "under the point MozillaCompositorWindowClass 7" in line
    assert "popups not closed ['PopupAutoComplete:open']" in line and "hasFocus True active s" in line and "heard 1 event(s) ['pointerdown']" in line
    assert line.endswith("cursor [120, 120]") and sum("evidence:" in l for l in lines) == sum("evidence" in c for c in step["cases"].values())
    assert judge.step_is_complete(step, "rollup")
    a, b = two_launches(2.0)
    for run in (a, b):
        run["steps"]["rollup"] = copy.deepcopy(step)
    b["steps"]["rollup"]["cases"]["a_center"]["evidence"]["foreground"]["hwnd"] = 99
    result = evaluate([a, b])
    assert not result["red"], result["problems"]
    assert judge.printed_differences(a, b) == [], "handles and the cursor differ from one launch to the next: the evidence is printed, not compared"


def test_a_part_of_the_evidence_that_is_an_error_is_printed_as_the_error():
    case = case_of("a_center", fail=("at_point",))
    line = judge.evidence_line("rollup a_center", case)[0]
    assert "under the point error: OSError: WindowFromPoint failed" in line and "foreground MozillaWindowClass" in line
    assert judge.evidence_line("rollup a_center", {"not_possible": "a sentence"}) == []


def test_the_judge_prints_the_evidence_of_a_popup_sizes_variant_and_of_a_popup_fresh_phase(clock):
    variants = StuckPopups(clock).popup_sizes()
    assert any(l.startswith("    popup_sizes popup evidence: foreground ") for l in judge.popup_sizes_lines("popup_sizes", variants))
    from _window_geometry_steps import popup_fresh_step
    fresh = popup_fresh_step(2.0)
    fresh["phases"]["control_h2"] = {"not_possible": "nothing opened", "evidence": {"foreground": "error: x", "at_point": "no point", "chrome_popups": "error: y",
                                                                                  "page_events": "error: z", "cursor": [1, 2]}}
    lines = judge.popup_fresh_lines("popup_fresh", fresh)
    assert any(l.startswith("    popup_fresh control_h2 evidence: foreground error: x ; under the point no point ; chrome error: y ; page error: z ; gui thread None ; buttons None ; drag session None ; parent input None ; cursor [1, 2]") for l in lines)
    assert judge.step_is_complete(fresh, "popup_fresh")


# ---------------------------------------------------------------------------- 3. one scale


def test_the_request_names_scales_of_the_core_and_the_workflow_runs_one_capture_job_per_scale_it_names():
    request = json.loads((ROOT / "captures" / "WINDOW_GEOMETRY_REQUEST.json").read_text(encoding="utf-8"))
    assert request["dpr"] == [1, 1.25, 1.5, 2] and request["round"] >= 11 and request_file.labels(request) == ["1", "1.25", "1.5", "2"]
    assert request_file.load(ROOT / "captures" / "WINDOW_GEOMETRY_REQUEST.json")["dpr"] == [1, 1.25, 1.5, 2]


def test_the_judge_asks_for_the_scales_of_the_request_so_a_run_of_one_scale_is_not_red_and_a_missing_one_is():
    a, b = two_launches(2.0)
    assert not evaluate([a, b], [2.0])["red"], "the request names the scale 2 only"
    result = judge.evaluate([a, b], [2.0, 1.0], TABLE)
    assert result["red"] and any("dpr 1: no result" in p for p in result["problems"]), "a scale the request names and no job ran is red"
    assert not judge.evaluate([a, b, *two_launches(1.5)], [2.0], TABLE)["red"], "a run of a scale the request does not name is not asked for"


def test_the_header_of_the_workflow_says_what_round_11_changes():
    text = (ROOT / ".github" / "workflows" / "retail-window-geometry.yml").read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ").strip() for line in text.split("\non:")[0].splitlines())
    for needle in ("Round 11 runs the scale 2 only", "dpr [2]", "one scale is no red", "AND the size mode attribute", "`sizemode_settled`", "`evidence`",
                   "the window that had the foreground", "the window under the click point", "the menupopups and panels that were not closed", "and the cursor"):
        assert needle in header, needle

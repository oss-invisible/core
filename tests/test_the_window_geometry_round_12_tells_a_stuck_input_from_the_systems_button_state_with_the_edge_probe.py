"""Round 12 of the window-geometry capture: four more reads in the evidence, and the last step `edge_probe` (no browser, no Windows).

scripts/retail/window_geometry/ (measure.py, native.py, surfaces.py, plan.py, rollup_record.py, probe.html, the judge) against small models.
Held here:
  * the evidence of a not_possible has four more reads, each in its own try: `gui_thread` (GetGUIThreadInfo of the browser window's thread),
    `buttons` (GetAsyncKeyState of the three buttons, SM_SWAPBUTTON), `drag` (the drag service's session, from the chrome) and `parent_input`
    (a counter of the input the chrome window gets, installed once at the start of the rollup step and reset at the start of each case);
  * `a_edge_in` is no longer a case of `rollup` (sixteen cases remain); the new last step `edge_probe` of launches a and b runs after
    `popup_sizes` and `stencil`: `before` (the evidence on a fresh load of rollup.html), `case` (the a_edge_in case as `rollup` records a case),
    `probe` (a plain real click on a button with the evidence before it, right after it and 1 s after it);
  * the step is printed and compared a with b (handles, cursor and times aside), never red on the values; a missing record is red;
  * the request names the four scales, round 12.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from _retail_scripts import ROOT, load_window_geometry
from _window_geometry_steps import edge_probe_step, evidence as evidence_of
from test_the_window_geometry_judge_compares_with_the_core_table import evaluate, two_launches
from test_the_window_geometry_rollup_is_real_input_while_a_popup_is_open_recorded_by_the_page import (ANCHOR, BOX, EDGE_IN, RECTS, RollupBrowser)
from test_the_window_geometry_round_11_waits_for_the_size_mode_and_keeps_evidence_of_a_popup_that_did_not_open import PARTS, Evidence
from _module_time import own_time

pytestmark = pytest.mark.unit

measure = load_window_geometry("measure")
surfaces = load_window_geometry("surfaces")
judge = load_window_geometry("judge")
plan = load_window_geometry("plan")
rollup_record = load_window_geometry("rollup_record")
native = load_window_geometry("native")
HERE = Path(measure.__file__).parent
NEW_PARTS = {"gui_thread", "buttons", "drag", "parent_input"}


@pytest.fixture(autouse=True)
def faithful_and_instant(monkeypatch):
    def stub(read, ready=lambda v: True, **kwargs):
        value = read()
        return value, bool(ready(value))

    monkeypatch.setattr(measure, "wait_stable", stub)
    slept = []
    own_time(monkeypatch, measure, sleep=slept.append)
    monkeypatch.setattr(measure, "client_area_animation", lambda: {"ok": True, "enabled": True, "double_click_ms": 500})
    return slept


# ---------------------------------------------------------------------------- 1. the four reads


class User32:
    """GetWindowThreadProcessId, GetGUIThreadInfo, GetAsyncKeyState, GetSystemMetrics and GetClassNameW of a model: the browser window 5 is on
    thread 77 of process 1234 with window 6 (also of the browser) in focus; window 8 is another process's and has the capture."""

    CLASSES = {5: "MozillaWindowClass", 6: "MozillaContentWindowClass", 8: "Shell_TrayWnd"}
    THREADS = {5: (77, 1234), 6: (77, 1234), 8: (88, 4321)}

    def __init__(self, flags=0, capture=0, down=(), swapped=0):
        self.flags, self.capture, self.down, self.swapped = flags, capture, set(down), swapped

    def GetWindowThreadProcessId(self, hwnd, pid):  # noqa: N802
        thread, process = self.THREADS[hwnd]
        pid._obj.value = process
        return thread

    def GetGUIThreadInfo(self, thread, pointer):  # noqa: N802
        assert thread == 77 and pointer._obj.cbSize == native.ctypes.sizeof(native.GUITHREADINFO)
        info = pointer._obj
        info.flags, info.hwndActive, info.hwndFocus, info.hwndCapture = self.flags, 5, 6, self.capture
        return 1

    def GetAsyncKeyState(self, key):  # noqa: N802
        return -32768 if key in self.down else 0  # a c_short: the high bit is "down"

    def GetSystemMetrics(self, index):  # noqa: N802
        assert index == surfaces.SM_SWAPBUTTON == 23
        return self.swapped

    def GetClassNameW(self, hwnd, buffer, size):  # noqa: N802
        buffer.value = self.CLASSES[hwnd]
        return len(buffer.value)


def test_the_gui_thread_read_says_which_windows_are_active_in_focus_and_capturing_and_whether_each_is_the_browsers(monkeypatch):
    monkeypatch.setattr(measure, "api", lambda: SimpleNamespace(user32=User32(flags=0x2 | 0x10, capture=8)))
    facts = measure.gui_thread_facts(5)
    assert facts["ok"] is True and facts["thread"] == 77 and facts["flags"] == 0x12
    assert facts["flags_decoded"] == ["GUI_INMOVESIZE", "GUI_POPUPMENUMODE"]
    assert facts["hwndActive"] == {"hwnd": 5, "class": "MozillaWindowClass", "is_browser": True, "in_browser_process": True}
    assert facts["hwndFocus"] == {"hwnd": 6, "class": "MozillaContentWindowClass", "is_browser": False, "in_browser_process": True}
    assert facts["hwndCapture"] == {"hwnd": 8, "class": "Shell_TrayWnd", "is_browser": False, "in_browser_process": False}
    assert facts["hwndMenuOwner"] is None and facts["hwndMoveSize"] is None


def test_every_flag_of_the_gui_thread_is_decoded_by_name_and_none_set_is_an_empty_list(monkeypatch):
    assert surfaces.GUI_FLAGS == ((1, "GUI_CARETBLINKING"), (2, "GUI_INMOVESIZE"), (4, "GUI_INMENUMODE"), (8, "GUI_SYSTEMMENUMODE"), (0x10, "GUI_POPUPMENUMODE"))
    monkeypatch.setattr(measure, "api", lambda: SimpleNamespace(user32=User32(flags=0x1F)))
    assert measure.gui_thread_facts(5)["flags_decoded"] == [name for _, name in surfaces.GUI_FLAGS]
    monkeypatch.setattr(measure, "api", lambda: SimpleNamespace(user32=User32(flags=0)))
    assert measure.gui_thread_facts(5)["flags_decoded"] == []


def test_the_buttons_read_gives_the_raw_value_and_whether_each_button_is_down_and_whether_the_buttons_are_swapped(monkeypatch):
    monkeypatch.setattr(measure, "api", lambda: SimpleNamespace(user32=User32(down=(surfaces.VK_LBUTTON,), swapped=1)))
    assert measure.buttons_facts() == {"left": {"raw": 0x8000, "down": True}, "right": {"raw": 0, "down": False}, "middle": {"raw": 0, "down": False},
                                       "swapped": True}
    assert (surfaces.VK_LBUTTON, surfaces.VK_RBUTTON, surfaces.VK_MBUTTON) == (1, 2, 4)


def test_native_py_has_the_prototypes_and_the_structure_of_the_reads():
    source = (HERE / "native.py").read_text(encoding="utf-8")
    for needle in ("proto(user32.GetGUIThreadInfo, w.BOOL, w.DWORD, ptr(GUITHREADINFO))", "proto(user32.GetAsyncKeyState, ctypes.c_short, ctypes.c_int)",
                   "proto(user32.GetWindowThreadProcessId,", "proto(user32.GetSystemMetrics,"):
        assert needle in source, needle
    assert [f for f, _ in native.GUITHREADINFO._fields_] == ["cbSize", "flags", "hwndActive", "hwndFocus", "hwndCapture", "hwndMenuOwner", "hwndMoveSize",
                                                               "hwndCaret", "rcCaret"]


def test_the_drag_script_reads_the_drag_services_current_session_and_what_is_readable_of_it():
    script = surfaces.EVIDENCE_DRAG
    for needle in ('Cc["@mozilla.org/widget/dragservice;1"]', "Ci.nsIDragService", "getCurrentSession()", "dragAction", "sourceNode", "canDrop",
                   "isSynthesizedForTests", "session: null"):
        assert needle in script, needle


def test_the_input_counter_is_installed_once_in_the_capture_phase_of_the_chrome_window_for_the_eight_types_and_keeps_the_last_twenty():
    script = surfaces.PARENT_INPUT_INSTALL
    assert surfaces.PARENT_INPUT_TYPES == ("pointerdown", "mousedown", "pointerup", "mouseup", "click", "keydown", "keyup", "wheel")
    for kind in surfaces.PARENT_INPUT_TYPES:
        assert f"'{kind}'" in script, kind
    for needle in ("if (window.__parentInput) return true;", "window.addEventListener(type,", "}, true);", "state.last.length > 20", "state.last.shift()",
                   "e.screenX", "e.screenY", "e.buttons", "e.timeStamp", "state.counts[type]"):
        assert needle in script, needle
    assert "s.counts = {}; s.last = [];" in surfaces.PARENT_INPUT_RESET and "installed: true, counts: s.counts, last: s.last" in surfaces.PARENT_INPUT_READ
    assert "installed: false" in surfaces.PARENT_INPUT_READ


def test_the_evidence_has_nine_parts_the_four_new_ones_among_them_and_each_failing_part_is_a_string_while_the_others_stay():
    assert PARTS >= NEW_PARTS and len(PARTS) == 9
    for failing in sorted(NEW_PARTS):
        browser = StuckRollup(fail=(failing,))
        evidence = browser.evidence((120, 120))
        assert set(evidence) == PARTS and isinstance(evidence[failing], str) and evidence[failing].startswith("error: "), failing
        assert all(not isinstance(evidence[p], str) for p in PARTS - {failing}), (failing, evidence)


class StuckRollup(Evidence, RollupBrowser):
    def __init__(self, fail=(), anchor_opens=True):
        super().__init__(anchor_opens=anchor_opens)
        self.fail = fail


def test_the_rollup_installs_the_counter_once_at_its_start_and_resets_it_at_the_start_of_each_case():
    browser = StuckRollup()
    step = browser.rollup()
    log = [e[1] for e in browser.log if e[0] == "parent_input"]
    assert log[0] == "install" and log.count("install") == 1 and log.count("reset") == len(rollup_record.PAGE_CASES) + len(rollup_record.FRAME_CASES) == 16
    assert len(step["cases"]) == 16 and "a_edge_in" not in step["cases"]


# ---------------------------------------------------------------------------- 2. the step `edge_probe`


class EdgeBrowser(Evidence, RollupBrowser):
    """The rollup's model with a page of one button (probe.html) that a plain left click at the button's middle makes hear a press, a release
    and a click; the evidence's page reading says what the page has heard."""

    def __init__(self, anchor_opens=True, probe_url=True):
        super().__init__(anchor_opens=anchor_opens)
        if probe_url:
            self.urls["probe"] = surfaces.probe_url(5001)

    def load(self):
        super().load()
        self.on_probe = bool(getattr(self, "log", None)) and self.log[-1][0] == "navigate" and self.log[-1][1].endswith("/probe.html")

    def button(self, flag):
        if not self.on_probe:
            return super().button(flag)
        self.log.append(("button", flag))
        if 20 <= self.cursor[0] < 220 and 105 <= self.cursor[1] < 145:
            for kind in (("pointerdown", "mousedown") if flag == measure.MOUSEEVENTF_LEFTDOWN else ("pointerup", "mouseup", "click")):
                self.hear(kind, "b")
        return 1

    def evidence_page(self):
        return json.dumps({"hasFocus": True, "active": None, "visibility": "visible", "popup": "none", "events": list(self.events)})

    def content(self, script, args=None):
        if script == surfaces.ELEMENT_RECT and args == ["b"]:
            return {"x": 20, "y": 20, "width": 200, "height": 40}
        return super().content(script, args)


def test_the_step_is_the_evidence_on_a_fresh_page_the_edge_case_as_a_case_of_the_rollup_and_the_plain_click_with_three_readings(faithful_and_instant):
    browser = EdgeBrowser()
    step = browser.edge_probe()
    assert set(step) == {"scale", "native", "before", "case", "probe"} and set(step["before"]) == PARTS
    assert [e[1] for e in browser.log if e[0] == "navigate"] == [surfaces.rollup_url(5001), surfaces.rollup_url(5001), surfaces.probe_url(5001)]
    case = step["case"]
    assert set(case) == {"points", "rects", "open", "mouse", "states", "page_before", "page_after", "events", "summary"}, "the fields of a case of the rollup"
    assert tuple(case["points"]["target"]) == EDGE_IN and case["open"]["by"] == "click" and case["summary"]["all_trusted"] is True
    probe = step["probe"]
    assert probe["point"] == [120, 125] and probe["rect"] == {"x": 20, "y": 20, "width": 200, "height": 40} and probe["click"]["buttons_sent"] == [1, 1]
    assert all(set(probe[k]) == PARTS for k in ("before", "after", "after_1s"))
    assert probe["before"]["page_events"]["events"] == [] and [e["type"] for e in probe["after"]["page_events"]["events"]] == probe["heard"]
    assert probe["heard"] == ["pointerdown", "mousedown", "pointerup", "mouseup", "click"] and [e["type"] for e in probe["events"]] == probe["heard"]
    assert surfaces.PROBE_AFTER_DELAY == 1.0 and 1.0 in faithful_and_instant, "the third reading is taken a second after the click"
    assert judge.step_is_complete(step, "edge_probe")


def test_the_counter_is_installed_and_reset_before_each_part_so_the_evidence_counts_what_came_since():
    browser = EdgeBrowser()
    browser.edge_probe()
    log = [e[1] for e in browser.log if e[0] == "parent_input"]
    assert log == ["install", "reset", "reset", "reset"], "installed, reset before the first page, before the case, before the click"


def test_the_edge_case_is_recorded_exactly_as_the_rollup_recorded_it_in_round_9_at_the_same_point():
    case = EdgeBrowser().rollup_case(rollup_record.EDGE_CASE, 1)
    assert tuple(case["points"]["target"]) == EDGE_IN and tuple(case["points"]["anchor"]["edge_in"]) == EDGE_IN and tuple(case["points"]["anchor"]["edge_out"]) == (220, 120)
    assert case["mouse"]["button"] == "left" and set(case["states"]) == {"press", "release", "reopen"}
    assert rollup_record.EDGE_CASE == "a_edge_in" and rollup_record.EDGE_CASE not in rollup_record.CASES
    assert len(rollup_record.CASES) == 16 and rollup_record.PAGE_CASES[:2] == ("a_center", "a_edge_out")


def test_an_edge_case_the_browser_did_not_allow_is_not_possible_with_its_evidence_and_the_probe_still_runs():
    step = EdgeBrowser(anchor_opens=False).edge_probe()
    assert "did not open" in step["case"]["not_possible"] and set(step["case"]["evidence"]) == PARTS
    assert set(step["probe"]) >= {"before", "after", "after_1s", "events"} and judge.step_is_complete(step, "edge_probe")


def test_no_probe_page_served_is_not_possible():
    browser = EdgeBrowser(probe_url=False)
    assert "no rollup page or probe page" in browser.surface(("edge_probe",), lambda: (browser.edge_probe(),))["edge_probe"]["not_possible"]


def test_the_probe_page_is_one_button_recorded_by_the_shared_recorder_and_the_server_serves_it():
    html = (HERE / "probe.html").read_text(encoding="utf-8")
    assert "<button id=b type=button>" in html and '<script src="/rollup_events.js"></script>' in html and "#b{position:absolute;left:20px;top:20px;width:200px;height:40px" in html
    assert "/probe.html" in measure.SERVED and surfaces.probe_url(5001) == "http://127.0.0.1:5001/probe.html"
    assert "probe=surfaces.probe_url(server.port)" in (HERE / "measure.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------- the plan


def test_edge_probe_is_the_last_step_of_launches_a_and_b_after_popup_sizes_and_stencil_printed_and_not_judged():
    assert plan.ROUND5_STEPS[-4:] == ("rollup", "popup_sizes", "stencil", "edge_probe") and plan.PRINTED_STEPS[-1] == "edge_probe"
    assert plan.steps_for("a", ["a", "b"], True)[-1] == plan.steps_for("b", ["a", "b"], True)[-1] == "edge_probe"
    assert "edge_probe" not in plan.steps_for("c", ["a", "b", "c"], True) and "edge_probe" not in plan.steps_for("a", ["a", "b"], False)
    assert "edge_probe" not in plan.COMPARED_STEPS and "edge_probe" not in plan.round5_of("devPixelsPerPx") and "edge_probe" in plan.round5_of("display")
    assert "edge_probe" not in plan.derived_steps(False) and "edge_probe" not in plan.steps_for("f", ["a", "b"], True)


def test_the_launch_runs_it_after_the_stencil_and_before_the_session_ends_so_nothing_runs_after_a_press_that_leaves_the_input_stuck():
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    assert source.index('if "stencil" in steps_wanted:') < source.index('if "edge_probe" in steps_wanted:') < source.index("client.delete_session()")
    assert "session.edge_probe()" in source


# ---------------------------------------------------------------------------- the judge


def test_the_judge_prints_the_evidence_before_anything_the_edge_case_and_the_probe_with_its_three_readings():
    lines = judge.edge_probe_lines("edge_probe", edge_probe_step(2.0))
    assert lines[0] == "    edge_probe: scale 2.0 native window rect [-8, -8, 1928, 1040]"
    assert any(l.startswith("    edge_probe before evidence: foreground MozillaWindowClass 1") and "gui thread flags 0 []" in l and "buttons left" in l
               and "drag session {'session': None}" in l and "parent input installed True" in l for l in lines)
    assert any(l.startswith("    edge_probe a_edge_in: target [219, 120] opened by click") for l in lines)
    assert any(l.startswith("    edge_probe probe: plain left click at [120, 120] on a button") and "heard ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']" in l
               for l in lines)
    for moment in ("before", "after", "after_1s"):
        assert any(l.startswith(f"    edge_probe probe {moment} evidence: ") for l in lines), moment
    assert any("edge_probe probe after evidence" in l and "parent input installed True counts {'pointerdown': 1, 'click': 1}" in l for l in lines)


def test_a_difference_between_a_and_b_in_the_state_of_the_buttons_or_the_counter_is_printed_and_the_handles_and_times_are_not_compared():
    step = edge_probe_step(2.0)
    mutated = copy.deepcopy(step)
    for evidence in (mutated["before"], mutated["probe"]["before"], mutated["probe"]["after"]):
        evidence["foreground"]["hwnd"] = 99
        evidence["cursor"] = [1, 1]
        evidence["parent_input"]["last"][:] = [{"type": "x", "timeStamp": 1.0}] if evidence["parent_input"]["last"] else []
    mutated["probe"]["click"] = {"asked": [5, 5], "buttons_sent": [1, 1]}
    mutated["probe"]["point"] = [5, 5]
    mutated["case"]["events"][0]["t"] = 5000.0
    mutated["case"]["summary"]["events"]["click"]["first_ms"] = 123.0
    assert judge.printed_differences({"steps": {"edge_probe": step}}, {"steps": {"edge_probe": mutated}}) == []
    mutated["probe"]["after"]["buttons"]["left"]["down"] = True
    mutated["probe"]["after_1s"]["parent_input"]["counts"] = {"click": 3}
    diff = judge.printed_differences({"steps": {"edge_probe": step}}, {"steps": {"edge_probe": mutated}})
    assert diff == [("edge_probe.probe.after.buttons_down.left", False, True), ("edge_probe.probe.after_1s.parent_counts.click", None, 3)]


def test_the_digest_of_an_evidence_keeps_the_flags_the_buttons_the_drag_the_counts_the_popups_and_what_the_page_heard():
    digest = judge.evidence_digest(evidence_of(["click"], {"click": 1}, buttons_down=True, popups=("PopupAutoComplete",)))
    assert digest == {"gui_flags": [], "buttons_down": {"left": True, "right": False, "middle": False}, "buttons_swapped": False, "drag": None,
                      "parent_counts": {"click": 1}, "popups": ["PopupAutoComplete"], "page_heard": ["click"]}
    assert judge.evidence_digest("error: x") == "error: x"


def test_a_missing_record_is_red_and_so_is_a_case_or_a_probe_that_is_neither_whole_nor_not_possible_with_a_reason():
    good = edge_probe_step(2.0)
    assert judge.step_is_complete(good, "edge_probe")
    for damage in (lambda s: s.pop("before"), lambda s: s["case"].pop("summary"), lambda s: s["probe"].pop("after_1s"),
                   lambda s: s["probe"].update(events="no"), lambda s: s.update(case={"not_possible": " "}), lambda s: s.update(probe={"not_possible": ""})):
        step = copy.deepcopy(good)
        damage(step)
        assert not judge.step_is_complete(step, "edge_probe")
    ok = copy.deepcopy(good)
    ok["case"], ok["probe"] = {"not_possible": "the select did not open", "evidence": evidence_of()}, {"not_possible": "the probe page did not load"}
    assert judge.step_is_complete(ok, "edge_probe")
    a, b = two_launches(2.0)
    del b["steps"]["edge_probe"]
    result = evaluate([a, b])
    assert result["red"] and any("edge_probe" in p and "launch b" in p for p in result["problems"]), result["problems"]


def test_a_difference_in_edge_probe_values_between_a_and_b_is_not_red():
    a, b = two_launches(2.0)
    b["steps"]["edge_probe"]["probe"]["after"]["buttons"]["left"]["down"] = True
    assert not evaluate([a, b])["red"]


# ---------------------------------------------------------------------------- the request and the header


def test_the_request_names_the_four_scales_in_round_12_and_after():
    request = json.loads((ROOT / "captures" / "WINDOW_GEOMETRY_REQUEST.json").read_text(encoding="utf-8"))
    assert request["dpr"] == [1, 1.25, 1.5, 2] and request["round"] >= 12 and request["launches"] == ["a", "b"]


def test_the_header_of_the_workflow_says_what_round_12_adds():
    text = (ROOT / ".github" / "workflows" / "retail-window-geometry.yml").read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ").strip() for line in text.split("\non:")[0].splitlines())
    for needle in ("Round 12 (the four scales 1, 1.25, 1.5 and 2)", "46501618883", "`a_edge_in`", "`gui_thread`", "GetGUIThreadInfo", "`buttons`", "GetAsyncKeyState", "SM_SWAPBUTTON",
                   "`drag`", "`parent_input`", "capture phase", "pointerdown, mousedown, pointerup, mouseup, click, keydown, keyup and wheel", "last 20",
                   "`edge_probe`", "after `popup_sizes` and `stencil`", "probe.html", "right after it and 1 s after it", "never red on the values", "a missing record is red"):
        assert needle in header, needle

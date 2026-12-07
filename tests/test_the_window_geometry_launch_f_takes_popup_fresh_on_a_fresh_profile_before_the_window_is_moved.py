"""Launch `f` and its step `popup_fresh` of the window-geometry capture (no browser, no Windows).

scripts/retail/window_geometry/ (plan.py, run_scale.py, measure.py, surfaces.py, the early script of page.html and surface.html, the judge)
against a small model of the browser. Held here:
  * launch f is planned at the first reached resolution of a job only, with the steps `popup_fresh` then `maximized`; it is a reserved letter,
    compared with no other launch, and `popup_fresh` is in no list of the steps launches a and b take;
  * `popup_fresh` runs in measure() BEFORE `maximized`, and in the step the popup of phase `fresh` is opened before anything resizes the window;
  * phase `fresh` records the main window as it came up (windowState, sizemode, the page's sizes, screen.availWidth and availHeight,
    devicePixelRatio, visualViewport, Windows' window and client rects, and the profile's xulstore values, null when absent) and a popup opened
    by a real click, with visualViewport.width and height in its early reads, its 1.0 s read and its settled read;
  * phases `control_h2` and `control_h0` resize the main window from the chrome (taken out of the maximized state first), asking H from 702 and
    from 700 CSS px and raising it by one until the stored height is 2 and then 0 modulo 4, wait for the persistence and read what is stored;
  * the record is printed and never red on its values; a launch f without the record, or with a phase that is neither whole nor `not_possible`
    with a reason, is red; launch f's maximized step is not checked against the core.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from _retail_scripts import ROOT, load_window_geometry
from _window_geometry_steps import popup_fresh_step
from test_the_window_geometry_judge_compares_with_the_core_table import evaluate, make_run, two_launches
from test_the_window_geometry_popup_sizes_opens_seven_popups_by_a_real_click_and_reads_each_at_three_moments import CHROME, Clock, PopupBrowser

pytestmark = pytest.mark.unit

measure = load_window_geometry("measure")
surfaces = load_window_geometry("surfaces")
judge = load_window_geometry("judge")
plan = load_window_geometry("plan")
request = load_window_geometry("request")
marionette = load_window_geometry("marionette")
HERE = Path(measure.__file__).parent
FEATURES = "width=500,height=400"


@pytest.fixture
def clock(monkeypatch):
    from types import SimpleNamespace
    clock = Clock()
    monkeypatch.setattr(measure, "time", SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep))
    monkeypatch.setattr(measure, "wait_stable", lambda read, ready=lambda v: True, **kw: (lambda value: (value, bool(ready(value))))(read()))
    return clock


class FreshBrowser(PopupBrowser):
    """The model of popup_sizes' tests with a main window that has a state, a size and a profile store. At the start the window is as it came
    up (`maximized` or not, nothing stored); resizeTo(w, h) from the chrome sets its outer size and, `persist_after` seconds later, the profile
    stores width, height (h + `skew`, the rounding of the model) and sizemode. `block_at` is the number of the popup that opens nothing."""

    def __init__(self, clock, maximized=False, skew=0, persist_after=0.5, block_at=None):
        super().__init__(clock)
        self.maximized, self.skew, self.persist_after, self.block_at = maximized, skew, persist_after, block_at
        self.size, self.store, self.resized_at, self.opened_count, self.restores = [1936, 1049] if maximized else [1200, 800], {}, None, 0, 0

    def native(self, hwnd):
        if hwnd == 1:
            return {"window_rect": [0, 0, self.size[0], self.size[1]], "client_rect": [0, 0, self.size[0], self.size[1]], "client_origin": [0, 0]}
        return super().native(hwnd)

    def open_popup(self, features):
        self.opened_count += 1
        if self.block_at == self.opened_count:
            self.log.append(("window.open", features))
            self.shown = None
            return
        super().open_popup(features)

    def persisted(self):
        if self.resized_at is not None and self.clock.t - self.resized_at >= self.persist_after:
            return self.store
        return {}

    def chrome(self, script, args=None):
        self.client.context = "chrome"
        if script == surfaces.FRESH_CHROME:
            stored = self.persisted()
            return {"windowState": 1 if self.maximized else 3, "maximized": self.maximized, "sizemode": "maximized" if self.maximized else "normal",
                    "outerWidth": self.size[0], "outerHeight": self.size[1], "innerWidth": self.size[0] - 16, "innerHeight": self.size[1] - 80,
                    "screenX": 0, "screenY": 0, "devicePixelRatio": 1.0,
                    "xulStore": {k: stored.get(k) for k in ("width", "height", "screenX", "screenY", "sizemode")}}
        if script == surfaces.FRESH_RESTORE:
            self.restores += 1
            self.maximized = False
            return True
        if script == surfaces.FRESH_RESTORED:
            return not self.maximized
        match = re.fullmatch(r"window\.resizeTo\((\d+), (\d+)\); return true;", script)
        if match:
            assert not self.maximized, "the window is taken out of the maximized state before it is resized"
            width, height = int(match.group(1)), int(match.group(2))
            self.log.append(("resize", width, height))
            self.size, self.resized_at = [width, height], self.clock.t
            self.store = {"width": str(width), "height": str(height + self.skew), "sizemode": "normal"}
            return True
        return super().chrome(script, args)

    def answer(self, script, args):
        if script == surfaces.FRESH_PAGE:
            return {"outerWidth": self.size[0], "outerHeight": self.size[1], "innerWidth": self.size[0] - 16, "innerHeight": self.size[1] - 80,
                    "availWidth": 1920, "availHeight": 1040, "devicePixelRatio": 1.0, "visualViewportWidth": self.size[0] - 16,
                    "visualViewportHeight": self.size[1] - 80}
        if script == surfaces.POPUP_FRESH_NOW:
            return dict(super().answer(surfaces.POPUP_SIZES_NOW, args), visualViewportWidth=500, visualViewportHeight=400)
        if script == surfaces.POPUP_FRESH_SIZE:
            return super().answer(surfaces.POPUP_SIZE, args) + [500, 400]
        return super().answer(script, args)


# ---------------------------------------------------------------------------- the plan and the launch


def test_launch_f_is_a_reserved_letter_planned_at_the_first_reached_resolution_with_popup_fresh_before_maximized():
    assert plan.FRESH_LAUNCH == "f" and plan.FRESH_STEPS == ("popup_fresh",) and "f" in plan.RESERVED_LAUNCHES
    assert plan.steps_for("f", ["a", "b"], True) == ["popup_fresh", "maximized"]
    assert plan.steps_for("f", ["a", "b"], False) == ["maximized"], "never asked at another resolution: run_scale takes f at the first only"
    for launch in ("a", "b"):
        assert "popup_fresh" not in plan.steps_for(launch, ["a", "b"], True)
    for group in (plan.ROUND5_STEPS, plan.PRINTED_STEPS, plan.COMPARED_STEPS, plan.round5_of("display"), plan.derived_steps(False)):
        assert "popup_fresh" not in group
    with pytest.raises(request.RequestError):
        request.validate({"firefox_version": "159.0", "dpr": [1], "launches": ["a", "f"], "resolutions": [[1920, 1080]], "round": 10})


def test_run_scale_takes_launch_f_once_at_the_first_accepted_resolution_after_a_and_b(monkeypatch, tmp_path):
    from test_the_window_geometry_plan_names_each_launch_s_steps import REQUEST, Fakes
    fakes = Fakes(monkeypatch, tmp_path, live=(1.25,))
    two = dict(REQUEST, resolutions=[[1920, 1080], [1024, 768]])
    run_scale = load_window_geometry("run_scale")
    assert run_scale.run(tmp_path, {}, two, 1.25, tmp_path) == 0
    display = [(c["launch"], tuple(c["resolution"])) for c in fakes.calls if c["mode"] == "display" and c["launch"] != "m"]
    assert display == [("a", (1920, 1080)), ("b", (1920, 1080)), ("f", (1920, 1080)), ("a", (1024, 768))], "f at the first accepted resolution only"
    assert [c["steps"] for c in fakes.calls if c["launch"] == "f"] == [["popup_fresh", "maximized"]]
    assert (tmp_path / "dpr1.25" / "1920x1080" / "f" / "raw.json").is_file()
    skipped = Fakes(monkeypatch, tmp_path / "x", live=())
    (tmp_path / "x").mkdir()
    run_scale.run(tmp_path / "x", {}, two, 2.0, tmp_path / "x")
    assert "f" not in {c["launch"] for c in skipped.calls}, "a scale Windows did not reach has no display launch, and so no launch f"


def test_measure_takes_popup_fresh_before_the_maximized_step_and_before_any_other_step():
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    assert source.index('if "popup_fresh" in steps_wanted:') < source.index('steps["maximized"] = session.maximized()') < source.index('if "fullscreen_max_in" in steps_wanted:')
    assert "session.popup_fresh()" in source


def test_the_early_snapshot_of_both_pages_has_the_visual_viewport_width_and_height_and_nothing_else_changed():
    for name in ("page.html", "surface.html"):
        html = (HERE / name).read_text(encoding="utf-8")
        assert "out.visualViewportWidth = window.visualViewport.width" in html and "out.visualViewportHeight = window.visualViewport.height" in html, name
    assert ((HERE / "page.html").read_text(encoding="utf-8").split("<head>")[1].split("</script>")[0]
            == (HERE / "surface.html").read_text(encoding="utf-8").split("<head>")[1].split("</script>")[0])
    for name, read in (("visualViewportWidth", "v.width"), ("visualViewportHeight", "v.height")):
        assert name in surfaces.POPUP_FRESH_NAMES and name in surfaces.POPUP_FRESH_NOW and name in surfaces.FRESH_PAGE, name
        assert read in surfaces.POPUP_FRESH_SIZE, "the settled read is a list: its last two values, in the order of POPUP_FRESH_NAMES"
    assert surfaces.POPUP_FRESH_NAMES[-2:] == ("visualViewportWidth", "visualViewportHeight") and surfaces.POPUP_FRESH_SIZE.index("v.width") < surfaces.POPUP_FRESH_SIZE.index("v.height")


# ---------------------------------------------------------------------------- the step on a model of the browser


def test_the_step_has_the_four_phases_in_order_each_the_main_window_and_a_popup(clock):
    step = FreshBrowser(clock).popup_fresh()
    assert list(step["phases"]) == ["fresh", "fresh_popup_feature", "control_h2", "control_h0"] == list(surfaces.FRESH_PHASES)
    assert all(set(p) >= {"main", "popup"} for p in step["phases"].values())
    assert "resize" not in step["phases"]["fresh"] and "resize" not in step["phases"]["fresh_popup_feature"]
    assert judge.step_is_complete(step, "popup_fresh")


def test_the_feature_phase_opens_a_popup_with_the_feature_popup_alone_after_fresh_and_before_any_resize_of_the_window(clock):
    browser = FreshBrowser(clock, maximized=True)
    step = browser.popup_fresh()
    opened = [e[1] for e in browser.log if e[0] == "window.open"]
    assert opened == [FEATURES, "popup", FEATURES, FEATURES] and surfaces.POPUP_FRESH_FEATURE_ONLY == "popup"
    assert "width" not in opened[1] and "height" not in opened[1], "no width and no height"
    assert [e for e in browser.log if e[0] == "set_popup"][1] == ("set_popup", [surfaces.popup_url(5001), "popup"]), "the url and the features window.open gets"
    second_click = [i for i, e in enumerate(browser.log) if e[0] == "click"][1]
    assert all(i > second_click for i, e in enumerate(browser.log) if e[0] == "resize" or e[0] == "restore"), "the main window is untouched until the controls"
    assert browser.restores == 1 and [e[1:] for e in browser.log if e[0] == "resize"] == [(1000, 702), (1000, 700)]
    phase = step["phases"]["fresh_popup_feature"]
    assert phase["popup"]["features"] == "popup" and phase["popup"]["kind"] == "window" and phase["popup"]["closed"] is True
    assert phase["main"]["chrome"]["windowState"] == 1 and phase["main"]["chrome"]["xulStore"]["height"] is None, "the window as it came up, nothing stored"
    assert set(phase["popup"]["early"]) and set(phase["popup"]["at_1s"]) == set(surfaces.POPUP_FRESH_NAMES) | {"since_load_ms"}
    assert set(phase["popup"]["settled_reading"]) == set(surfaces.POPUP_FRESH_NAMES) and phase["popup"]["native"]["client_rect"]
    assert step["phases"]["fresh"]["popup"]["features"] == FEATURES


def test_a_feature_phase_that_is_missing_or_neither_whole_nor_not_possible_with_a_reason_makes_the_record_red():
    good = popup_fresh_step(1.25)
    assert list(good["phases"]) == ["fresh", "fresh_popup_feature", "control_h2", "control_h0"] and judge.step_is_complete(good, "popup_fresh")
    for damage in (lambda s: s["phases"].pop("fresh_popup_feature"), lambda s: s["phases"]["fresh_popup_feature"].pop("popup"),
                   lambda s: s["phases"]["fresh_popup_feature"]["popup"].pop("at_1s"), lambda s: s["phases"].update(fresh_popup_feature={"not_possible": " "})):
        step = copy.deepcopy(good)
        damage(step)
        assert not judge.step_is_complete(step, "popup_fresh")
    ok = copy.deepcopy(good)
    ok["phases"]["fresh_popup_feature"] = {"not_possible": "nothing opened"}
    assert judge.step_is_complete(ok, "popup_fresh")
    a, b = two_launches(1.25)
    f = make_run(1.25, "f")
    broken = copy.deepcopy(good)
    broken["phases"].pop("fresh_popup_feature")
    f["steps"] = {"maximized": f["steps"]["maximized"], "popup_fresh": broken}
    assert evaluate([a, b, f])["red"]


def test_the_fresh_phase_opens_its_popup_before_anything_resizes_the_window_and_records_what_came_up(clock):
    browser = FreshBrowser(clock, maximized=True)
    step = browser.popup_fresh()
    first_click = [i for i, e in enumerate(browser.log) if e[0] == "click"][0]
    assert all(i > first_click for i, e in enumerate(browser.log) if e[0] == "resize"), "no resize before the first popup is opened"
    fresh = step["phases"]["fresh"]["main"]
    assert fresh["chrome"]["windowState"] == 1 and fresh["chrome"]["sizemode"] == "maximized" and fresh["chrome"]["maximized"] is True
    assert fresh["chrome"]["xulStore"] == {"width": None, "height": None, "screenX": None, "screenY": None, "sizemode": None}, "a fresh profile: nothing stored"
    assert set(fresh["page"]) == {"outerWidth", "outerHeight", "innerWidth", "innerHeight", "availWidth", "availHeight", "devicePixelRatio",
                                  "visualViewportWidth", "visualViewportHeight"}
    assert fresh["native"]["window_rect"] == [0, 0, 1936, 1049] and "client_rect" in fresh["native"] and "client_origin" in fresh["native"]


def test_the_popup_is_opened_by_a_real_click_with_the_features_and_reads_the_visual_viewport_at_every_moment(clock):
    browser = FreshBrowser(clock)
    step = browser.popup_fresh()
    assert [e[1] for e in browser.log if e[0] == "window.open"] == [FEATURES, "popup", FEATURES, FEATURES] and [e for e in browser.log if e[0] == "set_popup"][0] == \
        ("set_popup", [surfaces.popup_url(5001), FEATURES])
    for name, phase in step["phases"].items():
        popup = phase["popup"]
        assert popup["features"] == ("popup" if name == "fresh_popup_feature" else FEATURES) and popup["kind"] == "window" and popup["closed"] is True \
            and popup["native"]["window_rect"], name
        assert set(popup["at_1s"]) == set(surfaces.POPUP_FRESH_NAMES) | {"since_load_ms"} and set(popup["settled_reading"]) == set(surfaces.POPUP_FRESH_NAMES), name
        assert popup["at_1s"]["visualViewportWidth"] == 500 and popup["settled_reading"]["visualViewportHeight"] == 400, name
        assert abs(popup["at_1s"]["since_load_ms"] - 1000) <= 25, name
    assert browser.windows_open == [1] and browser.tabs == 1


def test_the_control_phases_resize_from_the_chrome_asking_702_and_700_and_wait_for_the_persistence_before_they_read_what_is_stored(clock):
    browser = FreshBrowser(clock, maximized=True)
    step = browser.popup_fresh()
    assert [e[1:] for e in browser.log if e[0] == "resize"] == [(1000, 702), (1000, 700)] and browser.restores == 1, "restored once, from the maximized window"
    h2, h0 = step["phases"]["control_h2"], step["phases"]["control_h0"]
    assert (h2["resize"]["wanted_mod4"], h0["resize"]["wanted_mod4"]) == (2, 0) and h2["resize"]["reached"] and h0["resize"]["reached"]
    assert h2["resize"]["asks"] == [{"asked": [1000, 702], "stored": {"width": "1000", "height": "702", "screenX": None, "screenY": None, "sizemode": "normal"},
                                     "stored_height_mod4": 2, "outer": [1000, 702], "windowState": 3}]
    assert h0["resize"]["asks"][0]["asked"] == [1000, 700] and h0["resize"]["asks"][0]["stored_height_mod4"] == 0
    assert h2["main"]["chrome"]["xulStore"]["height"] == "702" and h0["main"]["chrome"]["xulStore"]["height"] == "700"
    assert h0["main"]["native"]["window_rect"] == [0, 0, 1000, 700] and h0["main"]["page"]["outerHeight"] == 700


def test_the_stored_height_is_what_is_read_so_h_is_raised_by_one_until_it_is_2_and_then_0_modulo_4_and_every_ask_is_kept(clock):
    browser = FreshBrowser(clock, skew=1)
    step = browser.popup_fresh()
    for name, wanted, first in (("control_h2", 2, 702), ("control_h0", 0, 700)):
        resize = step["phases"][name]["resize"]
        assert [a["asked"][1] for a in resize["asks"]] == [first, first + 1, first + 2, first + 3] and resize["reached"] is True, name
        assert [a["stored_height_mod4"] for a in resize["asks"]][-1] == wanted and all(a["stored_height_mod4"] != wanted for a in resize["asks"][:-1])
    assert [e[1:] for e in browser.log if e[0] == "resize"] == [(1000, h) for h in (702, 703, 704, 705, 700, 701, 702, 703)]


def test_a_persistence_that_has_not_fired_is_recorded_as_nothing_stored_and_not_reached_after_four_asks_and_is_not_an_error(clock):
    browser = FreshBrowser(clock, persist_after=5.0)
    step = browser.popup_fresh()
    resize = step["phases"]["control_h2"]["resize"]
    assert resize["reached"] is False and len(resize["asks"]) == surfaces.FRESH_ATTEMPTS
    assert all(a["stored"] == {"width": None, "height": None, "screenX": None, "screenY": None, "sizemode": None} and a["stored_height_mod4"] is None
               for a in resize["asks"])
    assert judge.step_is_complete(step, "popup_fresh")
    assert surfaces.FRESH_PERSIST_WAIT == 1.5 and surfaces.FRESH_PERSIST_WAIT > 0.5


def test_a_window_that_is_not_maximized_is_not_restored(clock):
    browser = FreshBrowser(clock, maximized=False)
    browser.popup_fresh()
    assert browser.restores == 0


def test_a_phase_whose_popup_did_not_open_is_not_possible_for_that_phase_alone(clock):
    browser = FreshBrowser(clock, block_at=3)
    step = browser.popup_fresh()
    assert "nothing opened" in step["phases"]["control_h2"]["not_possible"]
    assert "main" in step["phases"]["fresh"] and "main" in step["phases"]["control_h0"] and judge.step_is_complete(step, "popup_fresh")


def test_no_popup_page_served_is_not_possible():
    browser = PopupBrowser(Clock())
    browser.urls = {}
    assert "no popup page" in browser.surface(("popup_fresh",), lambda: (browser.popup_fresh(),))["popup_fresh"]["not_possible"]


# ---------------------------------------------------------------------------- the judge


def test_the_judge_asks_launch_f_for_popup_fresh_and_maximized_and_compares_it_with_no_launch():
    assert judge.required_steps({"launch": "f", "mode": "display"}, False) == ("popup_fresh", "maximized")
    a, b = two_launches(1.25)
    f = make_run(1.25, "f")
    f["steps"] = {"maximized": f["steps"]["maximized"], "popup_fresh": popup_fresh_step(1.25)}
    assert not evaluate([a, b, f])["red"] and id(f) not in judge.compared_runs([a, b, f]) and {id(a), id(b)} == judge.compared_runs([a, b, f])


def test_a_launch_f_without_popup_fresh_or_with_a_phase_that_is_not_whole_is_red_and_names_the_step():
    a, b = two_launches(1.25)
    f = make_run(1.25, "f")
    f["steps"] = {"maximized": f["steps"]["maximized"]}
    result = evaluate([a, b, f])
    assert result["red"] and any("launch f" in p and "popup_fresh" in p for p in result["problems"]), result["problems"]
    for damage in (lambda s: s["phases"].pop("control_h0"), lambda s: s["phases"]["fresh"].pop("popup"), lambda s: s["phases"]["fresh"]["popup"].pop("at_1s"),
                   lambda s: s["phases"].update(control_h2={"not_possible": "  "})):
        step = popup_fresh_step(1.25)
        damage(step)
        broken = make_run(1.25, "f")
        broken["steps"] = {"maximized": broken["steps"]["maximized"], "popup_fresh": step}
        assert evaluate([a, b, broken])["red"], damage
    ok = popup_fresh_step(1.25)
    ok["phases"]["control_h2"] = {"not_possible": "nothing opened"}
    assert judge.step_is_complete(ok, "popup_fresh")


def test_launch_fs_maximized_step_is_not_checked_against_the_core_and_its_values_are_not_red():
    a, b = two_launches(1.25)
    f = make_run(1.25, "f")
    f["steps"] = {"maximized": f["steps"]["maximized"], "popup_fresh": popup_fresh_step(1.25)}
    f["steps"]["maximized"]["content"]["screenX"] = 999
    result = evaluate([a, b, f])
    assert not result["red"], result["problems"]
    assert any("launch f: the maximized step is taken after popup_fresh" in line for line in result["lines"])
    f["steps"]["popup_fresh"]["phases"]["control_h0"]["popup"]["at_1s"]["innerWidth"] = 1
    assert not evaluate([a, b, f])["red"], "the values of popup_fresh are printed, not judged"


def test_the_judge_prints_every_phase_with_the_asks_the_stored_values_the_main_window_and_the_popup():
    lines = judge.popup_fresh_lines("popup_fresh", popup_fresh_step(1.25))
    assert lines[0] == "    popup_fresh: phases ['fresh', 'fresh_popup_feature', 'control_h2', 'control_h0']"
    for name in surfaces.FRESH_PHASES:
        assert any(line.startswith(f"    popup_fresh {name} main window: windowState 3 sizemode normal") for line in lines), name
        features = "popup" if name == "fresh_popup_feature" else FEATURES
        assert any(line.startswith(f"    popup_fresh {name} popup (window.open features '{features}'): opened a window") for line in lines), name
        assert any(f"popup_fresh {name} popup early load:" in line and "visualViewport [500, 400]" in line for line in lines), name
        assert any(f"popup_fresh {name} popup early parse:" in line and "1.0 s after load: innerWidth 500" in line and "visualViewportHeight 400" in line
                   for line in lines), name
    assert any("popup_fresh control_h2 asked resizeTo(1000, 702): profile stored" in line and "height mod 4 2, wanted 2" in line for line in lines)
    assert any("popup_fresh control_h0 stored height mod 4 0 reached True" in line for line in lines)
    assert any("popup_fresh fresh main window" in line and "xulstore {'width': None, 'height': None" in line for line in lines)
    assert any("avail [1920, 1040] dpr 1.25 visualViewport [984, 600] ; native window rect [10, 10, 1010, 712]" in line for line in lines)


def test_the_header_of_the_workflow_says_what_launch_f_and_popup_fresh_do():
    text = (ROOT / ".github" / "workflows" / "retail-window-geometry.yml").read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ").strip() for line in text.split("\non:")[0].splitlines())
    for needle in ("launch `f` and its step `popup_fresh`", "FRESH profile", "no xulstore.json", "BEFORE `maximized`", "compared with no other launch", "Phase `fresh`", "phase `fresh_popup_feature`", "window.open(url, '', 'popup')", "the feature `popup` alone, no width and no height",
                   "windowState and sizemode", "screen.availWidth and availHeight", "visualViewport", "Services.xulStore", "null when absent",
                   "window.open(url, '', 'width=500,height=400')", "`early`", "1.0 s after its page reported load", "Phases `control_h2` and `control_h0`",
                   "window.resizeTo(1000, H)", "702 and from 700", "2 and then 0 modulo 4", "waits 1.5 s", "500 ms persistence", "a missing record is red",
                   "25 seconds of launch and 20 seconds"):
        assert needle in header, needle

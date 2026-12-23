"""The `stencil` step of the window-geometry capture: what a page reads of the WebGL stencil masks after it sets them (no browser, no GPU).

scripts/retail/window_geometry/ (stencil.html, stencil_record.py, surfaces.py, the Session method of measure.py, plan.py, the judge). Held here:
  * the page computes window.__stencil on load for 'webgl' and 'webgl2', each with the context attribute stencil false and true: the stencil
    attribute, the renderer and the vendor (and the unmasked ones when WEBGL_debug_renderer_info is there), and for each step the getError()
    right after the call, STENCIL_VALUE_MASK, STENCIL_WRITEMASK, STENCIL_BACK_VALUE_MASK, STENCIL_BACK_WRITEMASK and STENCIL_BITS as numbers,
    and the getError() after the reads; the steps run in order on one context (`cumulative`) and each on a fresh one (`isolated`), and every
    context is lost with WEBGL_lose_context once read; a context that cannot be made is the value 'no webgl' / 'no webgl2';
  * the step navigates to the page, waits for it and records it; it is planned for launches a and b last of all, printed and compared a with b,
    never red on the values; a record with a context missing, or a page that failed as a whole, is red.
"""
from __future__ import annotations

import copy
import json
import re
import urllib.request
from pathlib import Path

import pytest

from _retail_scripts import ROOT, load_window_geometry
from _window_geometry_steps import stencil_read, stencil_step
from _module_time import own_time

pytestmark = pytest.mark.unit

measure = load_window_geometry("measure")
surfaces = load_window_geometry("surfaces")
stencil_record = load_window_geometry("stencil_record")
judge = load_window_geometry("judge")
plan = load_window_geometry("plan")
marionette = load_window_geometry("marionette")
HERE = Path(measure.__file__).parent
PAGE = (HERE / "stencil.html").read_text(encoding="utf-8")
SCRIPT = PAGE.split("<script>")[1]
CHROME = {"devicePixelRatio": 1.25, "browser": {"x": 0, "y": 85, "width": 1900, "height": 900}, "windowState": 1}


@pytest.fixture(autouse=True)
def faithful_and_instant(monkeypatch):
    monkeypatch.setattr(measure, "wait_stable", lambda read, ready=lambda v: True, **kw: (lambda value: (value, bool(ready(value))))(read()))
    own_time(monkeypatch, measure, sleep=lambda seconds: None)


# ---------------------------------------------------------------------------- the page


def test_the_page_makes_webgl_and_webgl2_each_with_stencil_false_and_true_and_names_each_context_by_both():
    assert "for (const version of ['webgl', 'webgl2']) for (const stencil of [false, true])" in SCRIPT
    assert "getContext(version, {stencil})" in SCRIPT and "R[`${version}_stencil_${stencil}`]" in SCRIPT
    assert [f"{v}_stencil_{str(b).lower()}" for v in ("webgl", "webgl2") for b in (False, True)] == list(stencil_record.CONTEXTS)
    assert "getContextAttributes()" in SCRIPT and "context_stencil: attributes ? attributes.stencil : null" in SCRIPT


def test_the_page_records_the_renderer_and_the_vendor_and_the_unmasked_ones_when_the_extension_is_there():
    for needle in ("ask(gl, gl.RENDERER)", "ask(gl, gl.VENDOR)", "getExtension('WEBGL_debug_renderer_info')", "dbg.UNMASKED_RENDERER_WEBGL",
                   "dbg.UNMASKED_VENDOR_WEBGL", "dbg ?"):
        assert needle in SCRIPT, needle
    assert re.search(r"identity\(probe\)", SCRIPT) and tuple(stencil_record.IDENTITY[1:]) == ("renderer", "vendor", "unmasked_renderer", "unmasked_vendor")


def test_the_page_runs_the_seven_steps_with_the_calls_and_the_order_of_the_probe_of_the_host_gate_and_reads_five_parameters_as_numbers():
    names = re.findall(r"\['(\w+)', gl =>", SCRIPT)
    assert names == list(stencil_record.STEPS)
    calls = re.findall(r"\['\w+', gl => (\{\}|gl\.\w+\([^\n]*\))\]", SCRIPT)
    assert calls == ["{}", "gl.stencilMask(0x1ff)", "gl.stencilFunc(gl.ALWAYS, 0, 0x1ff)", "gl.stencilMaskSeparate(gl.BACK, 0x2ff)",
                     "gl.stencilFuncSeparate(gl.BACK, gl.ALWAYS, 0, 0x3ff)", "gl.stencilMask(-1)", "gl.stencilMask(0x1ffffffff)"]
    assert re.search(r"const NAMES = \[([^\]]*)\]", SCRIPT).group(1).replace("'", "").replace(" ", "").split(",") == list(stencil_record.PARAMETERS)
    assert "typeof v === 'number' ? v :" in SCRIPT, "a number stays a number"


def test_each_step_reads_getError_right_after_the_call_then_the_parameters_then_getError_again():
    body = SCRIPT.split("const read = (gl, call) => {")[1].split("const make")[0]
    assert body.index("gl.getError();") < body.index("call(gl)") < body.index("const o = {error: gl.getError()}") < body.index("for (const n of NAMES)") \
        < body.index("o.error_after_read = gl.getError()")
    assert "o.threw = thrown" in body, "a call that throws is recorded, not lost"


def test_the_steps_run_in_order_on_one_context_and_each_on_a_fresh_one_and_every_context_is_lost_after_use():
    assert "out.cumulative[name] = read(probe, call)" in SCRIPT and "const gl = make(version, stencil)" in SCRIPT and "out.isolated[name] = gl ? read(gl, call)" in SCRIPT
    assert SCRIPT.count("drop(") == 2, "the probe and each isolated context"
    assert "getExtension('WEBGL_lose_context')" in SCRIPT and "lose.loseContext()" in SCRIPT
    assert "'no ' + version" in SCRIPT and SCRIPT.count("'no ' + version") == 2, "creation of the probe and of an isolated context"
    assert "window.__stencil = JSON.stringify(run())" in SCRIPT and "window.__stencilReady = true" in SCRIPT and "addEventListener('load'" in SCRIPT


@pytest.mark.timeout(60)  # bounds a hang of the local server only; the fetches wait for its answer
def test_the_server_serves_the_page_and_its_url_is_the_pages_own_origin():
    server = measure.PageServer()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/stencil.html") as response:
            assert response.status == 200 and b"window.__stencilReady" in response.read()
    finally:
        server.close()
    assert surfaces.stencil_url(5001) == "http://127.0.0.1:5001/stencil.html" and "/stencil.html" in measure.SERVED


# ---------------------------------------------------------------------------- the step on a model of the browser


class StencilClient:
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


class StencilBrowser(measure.Session):
    def __init__(self, record=None, ready=True):
        super().__init__(None, Path("."), None, {"stencil": surfaces.stencil_url(5001)})
        self.client, self.log, self.record, self.ready = StencilClient(self), [], record or stencil_step(1.25)["contexts"], ready

    def chrome(self, script, args=None):
        self.client.context = "chrome"
        assert script == measure.CHROME_STATE
        return dict(CHROME)

    def content(self, script, args=None):
        self.client.context = "content"
        if script == surfaces.STENCIL_READY:
            return self.ready
        if script == surfaces.STENCIL_RESULT:
            return json.dumps(self.record)
        raise AssertionError(f"unexpected content script {script[:50]!r}")


def test_the_step_navigates_to_the_page_waits_for_it_and_records_what_it_computed():
    browser = StencilBrowser()
    step = browser.stencil()
    assert browser.log == [("navigate", surfaces.stencil_url(5001))]
    assert step == {"scale": 1.25, "contexts": browser.record} and judge.step_is_complete(step, "stencil")


def test_a_page_that_never_finishes_or_a_launch_that_serves_none_is_not_possible():
    with pytest.raises(surfaces.StepNotPossible, match="did not finish"):
        StencilBrowser(ready=False).stencil()
    browser = StencilBrowser()
    browser.urls = {}
    assert "no stencil page" in browser.surface(("stencil",), lambda: (browser.stencil(),))["stencil"]["not_possible"]


def test_a_context_the_browser_cannot_make_is_a_value_and_the_step_is_complete():
    record = stencil_step(1.0)["contexts"]
    record["webgl2_stencil_false"] = "no webgl2"
    record["webgl_stencil_true"]["isolated"]["stencilMask_minus1"] = "no webgl"
    step = StencilBrowser(record).stencil()
    assert judge.step_is_complete(step, "stencil")
    assert any("stencil webgl2_stencil_false: no webgl2" in line for line in stencil_record.lines("stencil", step))


def test_a_missing_context_a_wrong_no_context_a_missing_step_or_a_page_that_failed_is_not_complete():
    good = stencil_step(1.0)
    gone = copy.deepcopy(good)
    del gone["contexts"]["webgl2_stencil_true"]
    wrong = copy.deepcopy(good)
    wrong["contexts"]["webgl_stencil_false"] = "no webgl2"
    short = copy.deepcopy(good)
    del short["contexts"]["webgl_stencil_true"]["cumulative"]["stencilMask_minus1"]
    unread = copy.deepcopy(good)
    del unread["contexts"]["webgl2_stencil_false"]["isolated"]["creation"]["STENCIL_BITS"]
    failed = {"scale": 1.0, "contexts": {"error": "TypeError: x"}}
    assert judge.step_is_complete(good, "stencil")
    assert not any(judge.step_is_complete(step, "stencil") for step in (gone, wrong, short, unread, failed))


# ---------------------------------------------------------------------------- the plan, the launch, the judge


def test_the_step_is_planned_for_launches_a_and_b_before_the_last_one_printed_and_not_judged():
    assert plan.ROUND5_STEPS[-2] == "stencil" and plan.PRINTED_STEPS[-2] == "stencil", "`edge_probe` follows"
    assert plan.steps_for("a", ["a", "b"], True)[-2] == plan.steps_for("b", ["a", "b"], True)[-2] == "stencil"
    assert "stencil" not in plan.steps_for("c", ["a", "b", "c"], True) and "stencil" not in plan.steps_for("a", ["a", "b"], False)
    assert "stencil" not in plan.COMPARED_STEPS and "stencil" not in plan.round5_of("devPixelsPerPx") and "stencil" in plan.round5_of("display")
    assert "stencil" not in plan.derived_steps(False) and "stencil" not in plan.derived_steps(True)


def test_the_launch_runs_it_after_popup_sizes_and_serves_its_page():
    source = (HERE / "measure.py").read_text(encoding="utf-8")
    assert source.index('if "popup_sizes" in steps_wanted:') < source.index('if "stencil" in steps_wanted:') < source.index('if "edge_probe" in steps_wanted:')
    assert "stencil=surfaces.stencil_url(server.port)" in source


def test_the_judge_prints_every_context_and_every_step_and_a_difference_in_a_mask_between_a_and_b_is_printed_not_red():
    step = stencil_step(1.0)
    lines = stencil_record.lines("stencil", step)
    assert lines[0] == "    stencil: scale 1.0"
    for name in stencil_record.CONTEXTS:
        assert any(line.startswith(f"    stencil {name}: context stencil attribute ") and "renderer 'ANGLE (Intel, Direct3D11)'" in line for line in lines), name
        for mode in stencil_record.MODES:
            for step_name in stencil_record.STEPS:
                assert any(line.startswith(f"    stencil {name} {mode} {step_name}: error 0 VALUE_MASK 255 WRITEMASK 255") for line in lines), (name, mode, step_name)
    mutated = copy.deepcopy(step)
    mutated["contexts"]["webgl_stencil_true"]["cumulative"]["stencilMask_0x1ff"] = stencil_read(error=1280, masks=(255, 511, 255, 255, 8))
    diff = judge.printed_differences({"steps": {"stencil": step}}, {"steps": {"stencil": mutated}})
    assert diff == [("stencil.contexts.webgl_stencil_true.cumulative.stencilMask_0x1ff.STENCIL_WRITEMASK", 255, 511),
                    ("stencil.contexts.webgl_stencil_true.cumulative.stencilMask_0x1ff.error", 0, 1280)]


def test_the_header_of_the_workflow_says_what_stencil_records():
    text = (ROOT / ".github" / "workflows" / "retail-window-geometry.yml").read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ").strip() for line in text.split("\non:")[0].splitlines())
    for needle in ("`stencil`, last", "stencil.html", "'webgl' and 'webgl2'", "stencil false and true", "WEBGL_debug_renderer_info", "stencilMask(0x1ff)",
                   "stencilFunc(ALWAYS, 0, 0x1ff)", "stencilMaskSeparate(BACK, 0x2ff)", "stencilFuncSeparate(BACK, ALWAYS, 0, 0x3ff)", "stencilMask(-1)",
                   "stencilMask(0x1ffffffff)", "getError() right after the call", "STENCIL_BITS", "`cumulative`", "`isolated`", "'no webgl'",
                   "never red on the values", "a missing record is red"):
        assert needle in header, needle

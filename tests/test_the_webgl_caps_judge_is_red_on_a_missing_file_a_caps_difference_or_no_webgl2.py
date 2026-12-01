"""The WebGL caps judge is red when the reference cannot be trusted, and green when it can.

scripts/retail/judge_webgl_caps.py reads the artifacts of the windows and linux jobs of retail-webgl-caps. Fixtures
(JSON files laid out as `actions/download-artifact` lays them out) stand in for a run:

  * green: a, a2 and gfxinfo on Windows with the same WebGL1 and a WebGL2 only in a2 (the state of the GitHub runner: the
    plain launch has no WebGL2), glx and egl on Linux on llvmpipe;
  * red, each on its own: a file the jobs write is missing; a launch left a process or ended without a result; WebGL1 of a
    differs from WebGL1 of a2 (webgl.force-enabled must change no capability); a2 has no WebGL2; a has no WebGL1; gfxinfo has
    no status for FEATURE_WEBGL2; a folder is missing; a Linux launch is not llvmpipe or has no context;
  * the report names the WebGL2 answer of a with its statusMessage, the gfxinfo statuses with their failure ids and the
    renderers.
"""
from __future__ import annotations

import copy
import json

import pytest

from _retail_scripts import load

pytestmark = pytest.mark.unit

judge = load("judge_webgl_caps")
VERSION = "159.0"


def context(renderer="ANGLE (Microsoft, Microsoft Basic Render Driver Direct3D11 vs_5_0 ps_5_0)", **over):
    base = {"version": "x", "context": True, "creation_errors": [], "thrown": None,
            "parameters": {"MAX_TEXTURE_SIZE": 16384, "VERSION": "WebGL 1.0", "ALIASED_LINE_WIDTH_RANGE": [1, 1]},
            "parameter_errors": {}, "extensions": ["OES_texture_float", "OVR_multiview2"],
            "extension_parameters": {"OVR_multiview2": {"MAX_VIEWS_OVR": 4}}, "extension_errors": {},
            "precisions": {"VERTEX_SHADER.HIGH_FLOAT": [127, 127, 23]}, "attributes": {"alpha": True, "antialias": True},
            "unmasked": ["Google Inc. (Microsoft)", renderer], "drawing_buffer": [300, 150], "context_lost": False}
    base.update(over)
    return base


def refused(message="FEATURE_FAILURE_WEBGL_EXHAUSTED_DRIVERS"):
    return {"version": "webgl2", "context": False, "creation_errors": [message], "thrown": None}


def caps_file(webgl, webgl2):
    return {"format": "webgl-caps/1", "meta": {}, "contexts": {"webgl": webgl, "webgl2": webgl2}}


GFXINFO = {"format": "webgl-caps-gfxinfo/1",
           "features": {"WEBGL": {"status": "STATUS_OK", "status_number": 1, "failure_id": "", "suggested_driver_version": ""},
                        "WEBGL2": {"status": "BLOCKED_DRIVER_VERSION", "status_number": 3, "failure_id": "FEATURE_FAILURE_WEBGL2_BLOCKED",
                                   "suggested_driver_version": "999.0"}},
           "adapter": {"adapterVendorID": "0x1414", "adapterDeviceID": "0x008c", "adapterDriverVersion": "10.0.1",
                       "adapterDescription": "Microsoft Basic Render Driver"}}
LAUNCH_OK = {"ended": "result", "processes_left": 0, "error": None}
LLVMPIPE = "llvmpipe (LLVM 17.0.6, 256 bits)"


def write(folder, name, data):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(data), encoding="utf-8")


def tree(root):
    """A green run, as a dict path -> data that a test changes before it is written."""
    win, lin = f"retail-webgl-caps-windows-{VERSION}", f"retail-webgl-caps-linux-{VERSION}"
    files = {}
    for folder in (win, lin):
        files[f"{folder}/build.json"] = {"installer_sha256": "0" * 64, "build_id": "20260101000000"}
        files[f"{folder}/meta.json"] = {"format": "retail-webgl-caps-meta/1"}
    files[f"{win}/a.json"] = caps_file(context(), refused())
    files[f"{win}/a2.json"] = caps_file(context(), context(version="webgl2"))
    files[f"{win}/gfxinfo.json"] = copy.deepcopy(GFXINFO)
    for name in ("a", "gfxinfo", "a2"):
        files[f"{win}/launch-{name}.json"] = dict(LAUNCH_OK)
    for name in ("glx", "egl"):
        files[f"{lin}/{name}.json"] = caps_file(context(renderer=LLVMPIPE), context(renderer=LLVMPIPE, version="webgl2"))
        files[f"{lin}/launch-{name}.json"] = dict(LAUNCH_OK)
    return files


def run(tmp_path, files, drop=()):
    root = tmp_path / "in"
    for path, data in files.items():
        if path not in drop:
            folder, name = path.rsplit("/", 1)
            write(root / folder, name, data)
    root.mkdir(exist_ok=True)
    return judge.judge(root)


WIN = f"retail-webgl-caps-windows-{VERSION}"
LIN = f"retail-webgl-caps-linux-{VERSION}"


def test_a_complete_run_with_equal_webgl1_and_webgl2_only_in_a2_is_green(tmp_path):
    problems, lines = run(tmp_path, tree(tmp_path))
    assert problems == []
    assert any("a2" in ln and "webgl2: context made" in ln for ln in lines)


def test_the_report_names_the_webgl2_answer_of_a_the_gfxinfo_statuses_the_adapter_and_the_renderers(tmp_path):
    _, lines = run(tmp_path, tree(tmp_path))
    text = "\n".join(lines)
    assert "getContext returned null, statusMessage ['FEATURE_FAILURE_WEBGL_EXHAUSTED_DRIVERS']" in text
    assert "FEATURE_WEBGL2: BLOCKED_DRIVER_VERSION" in text and "FEATURE_FAILURE_WEBGL2_BLOCKED" in text
    assert "adapter: vendor 0x1414 device 0x008c driver 10.0.1" in text and "Microsoft Basic Render Driver" in text
    assert "llvmpipe (LLVM 17.0.6, 256 bits)" in text and "Microsoft Basic Render Driver Direct3D11" in text


@pytest.mark.parametrize("missing", [f"{WIN}/a.json", f"{WIN}/a2.json", f"{WIN}/gfxinfo.json", f"{WIN}/build.json", f"{WIN}/meta.json",
                                     f"{WIN}/launch-a2.json", f"{LIN}/glx.json", f"{LIN}/egl.json", f"{LIN}/build.json", f"{LIN}/meta.json"])
def test_a_missing_file_is_red(tmp_path, missing):
    problems, _ = run(tmp_path, tree(tmp_path), drop=(missing,))
    name = missing.rsplit("/", 1)[1]
    assert any(name in p and "is missing" in p for p in problems), problems


def test_a_missing_artifact_folder_is_red(tmp_path):
    files = {k: v for k, v in tree(tmp_path).items() if not k.startswith(LIN)}
    problems, _ = run(tmp_path, files)
    assert any("retail-webgl-caps-linux-" in p for p in problems), problems


def test_an_empty_input_is_red(tmp_path):
    problems, _ = run(tmp_path, {})
    assert len(problems) == 2


def test_webgl1_of_a_differing_from_webgl1_of_a2_is_red_and_says_which_parameter(tmp_path):
    files = tree(tmp_path)
    files[f"{WIN}/a2.json"]["contexts"]["webgl"]["parameters"]["MAX_TEXTURE_SIZE"] = 8192
    problems, _ = run(tmp_path, files)
    assert len(problems) == 1 and "webgl.force-enabled must change no capability" in problems[0] and "parameters: MAX_TEXTURE_SIZE" in problems[0]


@pytest.mark.parametrize("field, value", [("extensions", ["OES_texture_float"]), ("precisions", {"VERTEX_SHADER.HIGH_FLOAT": [127, 127, 24]}),
                                          ("attributes", {"alpha": False, "antialias": True}), ("unmasked", ["a", "b"])])
def test_a_difference_in_any_field_of_webgl1_is_red(tmp_path, field, value):
    files = tree(tmp_path)
    files[f"{WIN}/a2.json"]["contexts"]["webgl"][field] = value
    problems, _ = run(tmp_path, files)
    assert any(field in p for p in problems), problems


def test_a_parameter_that_is_absent_on_one_side_is_a_difference(tmp_path):
    files = tree(tmp_path)
    del files[f"{WIN}/a2.json"]["contexts"]["webgl"]["parameters"]["VERSION"]
    problems, _ = run(tmp_path, files)
    assert any("parameters: VERSION" in p for p in problems), problems


def test_the_creation_error_of_webgl1_is_not_a_capability_difference(tmp_path):
    files = tree(tmp_path)
    files[f"{WIN}/a2.json"]["contexts"]["webgl"]["creation_errors"] = ["a message only a2 has"]
    problems, _ = run(tmp_path, files)
    assert problems == []


def test_a2_without_webgl2_is_red_with_its_status_message(tmp_path):
    files = tree(tmp_path)
    files[f"{WIN}/a2.json"]["contexts"]["webgl2"] = refused("STILL_BLOCKED")
    problems, _ = run(tmp_path, files)
    assert len(problems) == 1 and "a2" in problems[0] and "no WebGL2" in problems[0] and "STILL_BLOCKED" in problems[0]


def test_a_without_webgl1_is_red(tmp_path):
    files = tree(tmp_path)
    files[f"{WIN}/a.json"]["contexts"]["webgl"] = refused("NO_GL")
    problems, _ = run(tmp_path, files)
    assert any("(a) has no WebGL1" in p for p in problems), problems


def test_a_with_webgl2_is_green_the_judge_does_not_insist_on_the_blocked_state(tmp_path):
    files = tree(tmp_path)
    files[f"{WIN}/a.json"]["contexts"]["webgl2"] = context(version="webgl2")
    assert run(tmp_path, files)[0] == []


def test_a_gfxinfo_without_the_webgl2_status_is_red(tmp_path):
    files = tree(tmp_path)
    del files[f"{WIN}/gfxinfo.json"]["features"]["WEBGL2"]
    problems, _ = run(tmp_path, files)
    assert any("FEATURE_WEBGL2" in p for p in problems), problems


def test_a_launch_that_left_a_process_or_ended_without_a_result_is_red(tmp_path):
    files = tree(tmp_path)
    files[f"{WIN}/launch-a.json"] = {"ended": "result", "processes_left": 2, "error": None}
    files[f"{LIN}/launch-egl.json"] = {"ended": "timeout", "processes_left": 0, "error": None}
    problems, _ = run(tmp_path, files)
    assert any("launch a left 2 processes" in p for p in problems) and any("launch egl ended with 'timeout'" in p for p in problems)


def test_a_result_that_is_not_a_caps_result_is_red(tmp_path):
    files = tree(tmp_path)
    files[f"{LIN}/glx.json"] = {"format": "host-gate/1", "items": {}}
    problems, _ = run(tmp_path, files)
    assert any("glx.json is not a webgl-caps/1 result" in p for p in problems), problems


def test_a_linux_launch_that_is_not_llvmpipe_or_has_no_context_is_red(tmp_path):
    files = tree(tmp_path)
    files[f"{LIN}/glx.json"]["contexts"]["webgl"] = context(renderer="NVIDIA GeForce")
    files[f"{LIN}/egl.json"]["contexts"]["webgl2"] = refused("EGL_FAILED")
    problems, _ = run(tmp_path, files)
    assert any("glx" in p and "not llvmpipe" in p for p in problems) and any("egl has no webgl2 context" in p for p in problems)


def test_the_command_line_exits_0_when_green_1_when_red_and_2_for_a_missing_folder(tmp_path, capsys):
    for path, data in tree(tmp_path).items():
        folder, name = path.rsplit("/", 1)
        write(tmp_path / "in" / folder, name, data)
    assert judge.main(["--in", str(tmp_path / "in")]) == 0 and "GREEN" in capsys.readouterr().out
    (tmp_path / "in" / WIN / "a2.json").unlink()
    assert judge.main(["--in", str(tmp_path / "in")]) == 1 and "RED" in capsys.readouterr().out
    assert judge.main(["--in", str(tmp_path / "nowhere")]) == 2

"""The retail-compare workflow reads two releases with one page, each on a fresh runner, only while a port is open.

A port asks "what does a page read differently on the new release". Every reference capture is taken by a browser
started first on a fresh runner: a browser started second on the same runner drew some canvas text with other pixels,
so two releases captured one after the other differ where the releases do not. What is held here, on the file itself:

  * it runs on a change of captures/REQUEST.json and on nothing else, like the capture;
  * one Windows job per release, TEMP and TMP on D:, one build fetched by the script that verifies it, one browser
    started by the capture script only, nothing that sets a preference, a policy or an automation argument;
  * the release left is the bundled seal's, the release gone to is the request's, and nothing is captured when they
    are one;
  * a difference is the result and not a failure, a comparison that could not be made is one;
  * the artifact keeps both raw results and names the runner image of each.
"""
from __future__ import annotations

import re

import pytest
import yaml

from _retail_scripts import ROOT

pytestmark = pytest.mark.unit

PATH = ROOT / ".github" / "workflows" / "retail-compare.yml"
TEXT = PATH.read_text(encoding="utf-8")
SPEC = yaml.safe_load(TEXT)
ON = SPEC.get("on", SPEC.get(True))  # PyYAML reads the key `on` as a boolean
JOBS = SPEC["jobs"]
D_TEMP = "D:" + chr(92) + "a" + chr(92) + "_temp"
DIFFER = "needs.releases.outputs.released != needs.releases.outputs.firefox_version"


def _runs(*jobs: str) -> str:
    return "\n".join(s.get("run", "") for name in (jobs or JOBS) for s in JOBS[name]["steps"])


def test_it_runs_on_a_change_of_the_request_and_on_nothing_else():
    assert set(ON) == {"push", "pull_request"}, f"triggers: {sorted(ON)}"
    assert ON["push"] == {"branches": ["main"], "paths": ["captures/REQUEST.json"]}
    assert ON["pull_request"] == {"paths": ["captures/REQUEST.json"]}
    assert SPEC["permissions"] == {"contents": "read"}


def test_each_release_is_captured_on_its_own_fresh_windows_runner():
    assert list(JOBS) == ["releases", "capture", "compare"]
    job = JOBS["capture"]
    assert job["runs-on"] == "windows-latest"
    assert job["strategy"] == {"fail-fast": False, "matrix": {"side": ["old", "new"]}}
    assert job["env"]["TEMP"] == D_TEMP and job["env"]["TMP"] == D_TEMP
    assert job["env"]["VERSION"] == ("${{ matrix.side == 'old' && needs.releases.outputs.released "
                                     "|| needs.releases.outputs.firefox_version }}")
    run = _runs("capture")
    assert run.count("firefox_build.py fetch") == 1 and run.count("run_retail_capture.py") == 1
    assert all(j["timeout-minutes"] <= 30 for j in JOBS.values())


def test_the_scripts_it_runs_exist_and_are_the_ones_of_a_capture():
    scripts = re.findall(r"scripts/retail/(\w+\.py)", _runs())
    assert scripts == ["capture_request.py", "port_release.py", "firefox_build.py", "run_retail_capture.py",
                       "capture_diff.py"]
    for name in scripts:
        assert (ROOT / "scripts" / "retail" / name).is_file(), name


def test_it_leaves_the_release_of_the_seal_and_does_nothing_when_the_request_names_it():
    assert "port_release.py --released" in _runs("releases")
    assert JOBS["capture"]["if"] == DIFFER and JOBS["capture"]["needs"] == "releases"
    assert JOBS["compare"]["needs"] == ["releases", "capture"] and "if" not in JOBS["compare"]


def test_the_browser_is_started_by_the_script_only_and_nothing_prepares_it():
    assert not re.search(r"firefox(\.exe)?\s+-", _runs()) and "Start-Process" not in _runs()
    lowered = TEXT.lower()
    for token in ("user.js", "prefs.js", "policies.json", "user_pref", "marionette", "remote-debugging", "headless",
                  "-juggler", "webdriver", "moz_", "geckodriver", "distribution"):
        assert token not in lowered, token


def test_a_difference_is_the_result_and_a_comparison_that_did_not_happen_is_red():
    run = next(s["run"] for s in JOBS["compare"]["steps"] if "capture_diff.py" in s.get("run", ""))
    assert "|| rc=$?" in run and '[ "$rc" -le 1 ] || exit "$rc"' in run


def test_the_artifact_keeps_both_raw_results_and_the_image_of_each():
    gather, upload = JOBS["capture"]["steps"][-2], JOBS["capture"]["steps"][-1]
    assert gather["if"] == "always()" and upload["if"] == "always()"
    assert "${ImageVersion:-unknown}" in gather["run"] and "runner.txt" in gather["run"]
    assert upload["with"]["name"] == "retail-compare-side-${{ matrix.side }}"
    steps = JOBS["compare"]["steps"]
    download = next(s for s in steps if s.get("uses", "").startswith("actions/download-artifact@"))
    assert download["with"]["pattern"] == "retail-compare-side-*" and "merge-multiple" not in download["with"]
    assert steps[-1]["with"]["name"] == "retail-compare-${{ needs.releases.outputs.firefox_version }}"
    run = next(s["run"] for s in steps if "capture_diff.py" in s.get("run", ""))
    assert "runner.txt" in run and 'cp -r "$old" out/old' in run and 'cp -r "$new" out/new' in run

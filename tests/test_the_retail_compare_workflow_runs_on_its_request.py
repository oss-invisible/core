"""The retail-compare workflow reads two releases with one page on one runner, only while a port is open.

A port asks "what does a page read differently on the new release". Two captures made on different days can differ
because the runner image changed, so both are made in one job. What is held here, on the file itself:

  * it runs on a change of captures/REQUEST.json and on nothing else, like the capture;
  * one job on windows-latest, TEMP and TMP on D:, the builds fetched by the script that verifies them, the browser
    started by the capture script only, nothing that sets a preference, a policy or an automation argument;
  * the release left is the bundled seal's, the release gone to is the request's, and the job does nothing when they
    are one;
  * a difference is the result and not a failure, a comparison that could not be made is one;
  * the artifact keeps both raw results.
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
STEPS = SPEC["jobs"]["compare"]["steps"]
D_TEMP = "D:" + chr(92) + "a" + chr(92) + "_temp"
BOTH = "steps.releases.outputs.released != steps.releases.outputs.firefox_version"


def _runs() -> str:
    return "\n".join(s.get("run", "") for s in STEPS)


def test_it_runs_on_a_change_of_the_request_and_on_nothing_else():
    assert set(ON) == {"push", "pull_request"}, f"triggers: {sorted(ON)}"
    assert ON["push"] == {"branches": ["main"], "paths": ["captures/REQUEST.json"]}
    assert ON["pull_request"] == {"paths": ["captures/REQUEST.json"]}
    assert SPEC["permissions"] == {"contents": "read"}


def test_it_is_one_job_on_one_windows_runner():
    assert list(SPEC["jobs"]) == ["compare"]
    job = SPEC["jobs"]["compare"]
    assert job["runs-on"] == "windows-latest" and "strategy" not in job
    assert job["env"]["TEMP"] == D_TEMP and job["env"]["TMP"] == D_TEMP
    assert job["timeout-minutes"] <= 30


def test_the_scripts_it_runs_exist_and_are_the_ones_of_a_capture():
    scripts = re.findall(r"scripts/retail/(\w+\.py)", _runs())
    assert scripts == ["capture_request.py", "port_release.py", "firefox_build.py", "firefox_build.py",
                       "run_retail_capture.py", "capture_diff.py"]
    for name in scripts:
        assert (ROOT / "scripts" / "retail" / name).is_file(), name


def test_it_leaves_the_release_of_the_seal_and_does_nothing_when_the_request_names_it():
    assert "port_release.py --released" in _runs()
    working = [s for s in STEPS if re.search(r"firefox_build|run_retail_capture|capture_diff", s.get("run", ""))]
    assert len(working) == 3 and all(s["if"] == BOTH for s in working), [s.get("if") for s in working]


def test_the_browser_is_started_by_the_script_only_and_nothing_prepares_it():
    assert not re.search(r"firefox(\.exe)?\s+-", _runs()) and "Start-Process" not in _runs()
    lowered = TEXT.lower()
    for token in ("user.js", "prefs.js", "policies.json", "user_pref", "marionette", "remote-debugging", "headless",
                  "-juggler", "webdriver", "moz_", "geckodriver", "distribution"):
        assert token not in lowered, token


def test_a_difference_is_the_result_and_a_comparison_that_did_not_happen_is_red():
    run = next(s["run"] for s in STEPS if "capture_diff.py" in s.get("run", ""))
    assert "|| rc=$?" in run and '[ "$rc" -le 1 ] || exit "$rc"' in run


def test_the_artifact_keeps_both_raw_results_even_after_a_red_step():
    gather, upload = STEPS[-2], STEPS[-1]
    assert gather["if"] == "always()" and upload["if"] == "always()"
    assert "for side in old new" in gather["run"]
    assert upload["uses"].startswith("actions/upload-artifact@")
    assert upload["with"]["name"] == "retail-compare-${{ steps.releases.outputs.firefox_version }}"

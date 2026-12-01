"""The retail-webgl-caps workflow runs when captures/WEBGL_CAPS_REQUEST.json changes, in four jobs, and is judged by one.

.github/workflows/retail-webgl-caps.yml captures what the official retail Firefox answers to WebGL on a GitHub Windows
runner and on an Ubuntu runner. Held here, on the file itself:

  * the trigger is an event of the code (a pull request or a push to main that changes the request file); no schedule, no
    dispatched run; a new push to a pull request replaces its run;
  * at most four jobs: `request` (validates), `windows` (windows-2025, TEMP and TMP on D:), `linux` (ubuntu-24.04,
    LIBGL_ALWAYS_SOFTWARE=1, xvfb) and `judge` (needs both, runs `if: always()`);
  * Windows launches three times in sequence: a (plain, no preference, no automation), gfxinfo (the one -marionette launch)
    and a2 (webgl.force-enabled the only preference); Linux launches twice: glx (plain) and egl (MOZ_WEBGL_FORCE_EGL=1),
    each under xvfb-run, the Linux build fetched and verified by firefox_build.py;
  * the browser is started only by scripts/retail/run_webgl_caps.py, never by the workflow, and the workflow writes no
    preference itself;
  * one artifact per job, uploaded even when a step is red, kept 90 days, with build.json and meta.json beside the raw JSON;
  * every browser tree is ended and counted at the end of each job; every script the workflow runs exists.
"""
from __future__ import annotations

import re

import pytest
import yaml

from _retail_scripts import ROOT

pytestmark = pytest.mark.unit

PATH = ROOT / ".github" / "workflows" / "retail-webgl-caps.yml"
TEXT = PATH.read_text(encoding="utf-8")
SPEC = yaml.safe_load(TEXT)
ON = SPEC.get("on", SPEC.get(True))
JOBS = SPEC["jobs"]
D_TEMP = "D:" + chr(92) + "a" + chr(92) + "_temp"


def _runs(job: str) -> str:
    return "\n".join(s.get("run", "") for s in JOBS[job]["steps"])


def _launches(job: str) -> list:
    return [s["run"] for s in JOBS[job]["steps"] if "run_webgl_caps.py launch" in s.get("run", "")]


def test_it_runs_on_a_change_of_the_request_and_on_nothing_else():
    assert set(ON) == {"push", "pull_request"}
    assert ON["push"] == {"branches": ["main"], "paths": ["captures/WEBGL_CAPS_REQUEST.json"]}
    assert ON["pull_request"] == {"paths": ["captures/WEBGL_CAPS_REQUEST.json"]}


def test_a_new_push_to_a_pull_request_replaces_its_run_and_nothing_else_is_cancelled():
    conc = SPEC["concurrency"]
    assert conc["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"
    assert "github.event.pull_request.number" in conc["group"] and "github.run_id" in conc["group"]
    assert SPEC["permissions"] == {"contents": "read"}


def test_there_are_at_most_four_jobs_and_they_are_the_request_two_captures_and_the_judge():
    assert len(JOBS) <= 4
    assert list(JOBS) == ["request", "windows", "linux", "judge"]
    assert "webgl_caps_request.py" in _runs("request")
    assert JOBS["request"]["outputs"].keys() == {"firefox_version"}
    assert JOBS["judge"]["needs"] == ["request", "windows", "linux"] and JOBS["judge"]["if"] == "always()"
    assert "judge_webgl_caps.py --in judge-in" in _runs("judge")


def test_the_windows_job_is_on_windows_2025_with_temp_on_d_and_the_linux_job_on_ubuntu_24_04_with_software_gl():
    win, lin = JOBS["windows"], JOBS["linux"]
    assert win["runs-on"] == "windows-2025" and win["needs"] == "request"
    assert win["env"]["TEMP"] == D_TEMP and win["env"]["TMP"] == D_TEMP
    assert lin["runs-on"] == "ubuntu-24.04" and lin["needs"] == "request"
    assert lin["env"] == {"LIBGL_ALWAYS_SOFTWARE": "1"}
    assert win["timeout-minutes"] <= 30 and lin["timeout-minutes"] <= 30
    assert "strategy" not in win and "strategy" not in lin


def test_windows_launches_a_then_gfxinfo_then_a2_in_sequence_with_the_one_preference_on_a2_only():
    runs = _launches("windows")
    assert len(runs) == 3
    assert "--mode plain --name a " in runs[0] and "--pref" not in runs[0]
    assert "--mode info --name gfxinfo " in runs[1] and "--pref" not in runs[1]
    assert "--mode force --pref webgl.force-enabled=true --name a2 " in runs[2]
    assert sum(r.count("--pref") for r in runs) == 1
    for run in runs:
        assert '--install "$RUNNER_TEMP/ff/extracted/core"' in run and '--out "$RUNNER_TEMP/out"' in run


def test_linux_launches_glx_then_egl_under_xvfb_from_the_linux_build():
    runs = _launches("linux")
    assert len(runs) == 2
    assert "--mode plain --name glx " in runs[0] and "--mode egl --name egl " in runs[1]
    for run in runs:
        assert run.startswith("xvfb-run ") and '--install "$RUNNER_TEMP/ff/extracted/firefox"' in run
    fetch = _runs("linux")
    assert "firefox_build.py fetch --platform linux-x86_64 --version" in fetch


def test_the_build_is_fetched_by_the_script_that_verifies_it_and_the_browser_is_started_by_the_script_only():
    for job in ("windows", "linux"):
        runs = _runs(job)
        assert "firefox_build.py fetch" in runs
        assert not re.search(r"firefox(\.exe)?\s+-", runs) and "Start-Process" not in runs
        for token in ("msiexec", "setup.exe", "winget", "choco", "Invoke-WebRequest", "curl", "wget"):
            assert token not in runs, f"{job}: {token}"


def test_the_workflow_writes_no_preference_and_no_policy_and_sets_no_browser_variable():
    lowered = TEXT.lower()
    for token in ("user.js", "prefs.js", "policies.json", "user_pref", "remote-debugging", "headless", "geckodriver", "distribution",
                  "moz_"):
        # the header names user.js, MOZ_WEBGL_FORCE_EGL and MOZ_REMOTE_ALLOW_SYSTEM_ACCESS in its comments only
        code = "\n".join(line for line in lowered.splitlines() if not line.lstrip().startswith("#"))
        assert token not in code, token
    assert "-marionette" not in "\n".join(line for line in TEXT.splitlines() if not line.lstrip().startswith("#"))


def test_every_launch_step_runs_even_when_the_one_before_is_red_but_not_without_the_build():
    for job in ("windows", "linux"):
        for step in JOBS[job]["steps"]:
            if "run_webgl_caps.py launch" in step.get("run", "") or "run_webgl_caps.py end" in step.get("run", ""):
                assert step["if"] == "always() && steps.fetch.outcome == 'success'"
        assert any(s.get("id") == "fetch" for s in JOBS[job]["steps"])


def test_every_browser_tree_is_ended_and_counted_at_the_end_of_each_job():
    for job in ("windows", "linux"):
        steps = JOBS[job]["steps"]
        ends = [i for i, s in enumerate(steps) if "run_webgl_caps.py end" in s.get("run", "")]
        last_launch = max(i for i, s in enumerate(steps) if "run_webgl_caps.py launch" in s.get("run", ""))
        assert len(ends) == 1 and ends[0] > last_launch


def test_each_job_uploads_one_artifact_with_the_build_record_and_the_meta_even_when_a_step_is_red():
    for job, name in (("windows", "retail-webgl-caps-windows-"), ("linux", "retail-webgl-caps-linux-")):
        steps = JOBS[job]["steps"]
        uploads = [s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
        assert len(uploads) == 1
        assert uploads[0]["if"] == "always()" and uploads[0]["with"]["name"] == name + "${{ needs.request.outputs.firefox_version }}"
        assert uploads[0]["with"]["retention-days"] == 90
        gather = next(s for s in steps if s.get("name") == "gather the artifact")
        assert gather["if"] == "always()" and "build.json" in gather["run"] and "run_webgl_caps.py meta" in gather["run"]


def test_the_judge_downloads_both_artifacts():
    download = next(s for s in JOBS["judge"]["steps"] if str(s.get("uses", "")).startswith("actions/download-artifact@"))
    assert download["with"]["pattern"] == "retail-webgl-caps-*"


def test_every_script_the_workflow_runs_exists():
    scripts = set(re.findall(r"scripts/retail/(\w+\.py)", TEXT))
    assert scripts == {"webgl_caps_request.py", "firefox_build.py", "run_webgl_caps.py", "judge_webgl_caps.py"}
    for name in scripts:
        assert (ROOT / "scripts" / "retail" / name).is_file(), name
    assert (ROOT / "captures" / "WEBGL_CAPS_REQUEST.json").is_file() and (ROOT / "captures" / "pages" / "webgl-caps-1.html").is_file()

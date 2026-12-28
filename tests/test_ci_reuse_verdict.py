"""A push to main reuses the merge group's verdict of the same commit, and only that (scripts/ci_reuse_verdict.py, ci.yml).

The merge queue tests the commit that becomes main; running every job again on the push costs a quarter of an hour and proves nothing
new. The rule: reuse only when GitHub says a `merge_group` run of ci.yml of this repository, on this very sha, concluded success and
recorded today's key of the round (images, packages, downloads: scripts/ci_round_key.py), and the wrapper's jobs only when that run ran
them all green with the wrapper of today's key. Everything else runs. The second half holds ci.yml to the decision: which
jobs are skipped on a reuse, that the gate asks for `skipped` then and for `success` otherwise, and that the skips are declared.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
REPO = "oss-invisible/core"
SHA = "a" * 40


def _load():
    spec = importlib.util.spec_from_file_location("ci_reuse_verdict_under_test", ROOT / "scripts" / "ci_reuse_verdict.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rv = _load()


def _run(run_id=7, **over):
    run = {"id": run_id, "event": "merge_group", "head_sha": SHA, "conclusion": "success", "head_repository": {"full_name": REPO}, "html_url": f"https://x/runs/{run_id}"}
    run.update(over)
    return run


def _jobs(wrapper: str = "success", *extra: tuple[str, str]):
    names = [("short / short", "success"), ("gate", "success")]
    if wrapper:
        names += [("wrapper-on-this-core / wrapper-on-this-core (ubuntu-latest)", wrapper), ("wrapper-unit-on-this-core / wrapper-unit-on-this-core (windows-latest, 1)", wrapper)]
    else:  # a skipped reusable call shows as one job with the caller's name alone
        names += [("wrapper-on-this-core", "skipped"), ("wrapper-unit-on-this-core", "skipped")]
    return [{"name": n, "conclusion": c} for n, c in names + list(extra)]


KEYS = {"core": "c" * 64, "wrapper": "d" * 64}
RECORDED = [("core-round-" + KEYS["core"], False), ("wrapper-round-" + KEYS["wrapper"], False)]


def _get(runs, jobs=(), artifacts=RECORDED):
    def get(url):
        if "/runs/" in url and "/jobs" in url:
            return {"total_count": len(jobs), "jobs": list(jobs)}
        if "/artifacts?" in url:
            wanted = re.search(r"name=([\w-]+)", url).group(1)
            run_id = int(re.search(r"/runs/(\d+)/", url).group(1))
            here = artifacts.get(run_id, []) if isinstance(artifacts, dict) else artifacts
            return {"artifacts": [{"name": n, "expired": gone} for n, gone in here if n == wanted]}
        assert f"head_sha={SHA}" in url and "event=merge_group" in url and f"/repos/{REPO}/actions/workflows/ci.yml/runs" in url, url
        return {"workflow_runs": list(runs)}
    return get


def _decide(get, event="push", ref="refs/heads/main", keys=KEYS):
    return rv.decide(event, ref, SHA, REPO, get, keys)[:2]


def test_a_green_merge_group_of_the_sha_is_reused_with_the_wrapper_it_ran():
    assert _decide(_get([_run()], _jobs())) == (True, True)


def test_the_wrapper_is_not_reused_when_the_merge_group_skipped_it():
    assert _decide(_get([_run()], _jobs(wrapper=""))) == (True, False)


@pytest.mark.parametrize("jobs", [
    _jobs(wrapper="failure"),
    _jobs("success", ("wrapper-unit-on-this-core / linux-deps", "cancelled")),
    [j for j in _jobs() if not j["name"].startswith("wrapper-unit-on-this-core")],
])
def test_the_wrapper_is_not_reused_unless_every_job_of_both_callers_succeeded(jobs):
    assert _decide(_get([_run()], jobs)) == (True, False)


@pytest.mark.parametrize("runs", [
    [],
    [_run(conclusion="failure")],
    [_run(conclusion=None)],
    [_run(event="pull_request")],
    [_run(head_sha="b" * 40)],
    [_run(head_repository={"full_name": "someone/core"})],
])
def test_nothing_is_reused_without_a_green_merge_group_run_of_this_sha_and_repository(runs):
    assert _decide(_get(runs, _jobs())) == (False, False)


@pytest.mark.parametrize("event, ref", [("pull_request", "refs/pull/1/merge"), ("merge_group", "refs/heads/gh-readonly-queue/main/pr-1"),
                                        ("push", "refs/heads/engine/firefox-80"), ("push", "refs/heads/release/80.x")])
def test_nothing_is_reused_outside_a_push_to_main_and_the_api_is_not_asked(event, ref):
    def get(url):
        raise AssertionError("asked " + url)
    assert _decide(get, event, ref) == (False, False)


def test_an_answer_that_cannot_be_read_reuses_nothing_and_says_why():
    def get(url):
        raise OSError("timed out")
    core, wrapper, why = rv.decide("push", "refs/heads/main", SHA, REPO, get, KEYS)
    assert (core, wrapper) == (False, False) and "could not be read" in why and "OSError" in why


@pytest.mark.parametrize("artifacts", [
    [],                                                          # a run that recorded nothing (an old one, or one that could not make its key)
    [("core-round-" + "e" * 64, False), RECORDED[1]],            # an image, a package or a download changed between the queue and the push
    [("core-round-" + KEYS["core"], True), RECORDED[1]],         # expired
])
def test_nothing_is_reused_unless_the_run_recorded_the_key_of_today(artifacts):
    core, wrapper, why = rv.decide("push", "refs/heads/main", SHA, REPO, _get([_run()], _jobs(), artifacts), KEYS)
    assert (core, wrapper) == (False, False) and "another key" in why


@pytest.mark.parametrize("keys", [{}, {"core": "", "wrapper": KEYS["wrapper"]}])
def test_no_key_today_reuses_nothing_and_the_api_is_not_asked(keys):
    def get(url):
        raise AssertionError("asked " + url)
    assert _decide(get, keys=keys) == (False, False)


@pytest.mark.parametrize("keys, artifacts", [
    ({"core": KEYS["core"], "wrapper": ""}, RECORDED),
    ({"core": KEYS["core"], "wrapper": "e" * 64}, RECORDED),
    (KEYS, RECORDED[:1]),
])
def test_the_wrapper_is_not_reused_with_another_key_of_the_wrapper(keys, artifacts):
    assert _decide(_get([_run()], _jobs(), artifacts), keys=keys) == (True, False)


def test_of_two_runs_of_the_sha_the_one_with_todays_key_is_taken():
    recorded = {7: RECORDED, 9: [("core-round-" + "e" * 64, False)]}
    core, wrapper, why = rv.decide("push", "refs/heads/main", SHA, REPO, _get([_run(7), _run(9)], _jobs(), recorded), KEYS)
    assert (core, wrapper) == (True, True) and "runs/7" in why


def test_the_key_is_read_from_the_file_the_step_before_wrote(tmp_path):
    (tmp_path / "round-key.json").write_text('{"core": "abc", "wrapper": ""}', encoding="utf-8")
    assert rv.round_key({"RUNNER_TEMP": str(tmp_path)}) == {"core": "abc", "wrapper": ""}
    assert rv.round_key({"RUNNER_TEMP": str(tmp_path / "nowhere")}) == {}
    (tmp_path / "round-key.json").write_text("not json", encoding="utf-8")
    assert rv.round_key({"RUNNER_TEMP": str(tmp_path)}) == {}


def test_the_jobs_of_a_run_are_read_page_by_page():
    pages = [{"total_count": 3, "jobs": _jobs()[:2]}, {"total_count": 3, "jobs": _jobs()[2:3]}]
    asked = []

    def get(url):
        asked.append(url)
        return pages[len(asked) - 1]

    assert len(rv._jobs(REPO, 7, get)) == 3 and asked[1].endswith("page=2")


# ------------------------------------------------------------------------------------------------ ci.yml holds the decision

#: The jobs that take long, skipped on a reuse. Every other job (the short check, the decisions, the jobs of under two minutes) still runs.
REUSED = ["tests", "default-selection-stays-inside", "default-selection-stays-inside-windows", "branding-is-retail",
          "zone-names-are-the-ones-of-windows", "user-install"]
_NOT_REUSED = "needs.wrapper-job-needed.outputs.reuse-core!='true'"


def _flat(value) -> str:
    return re.sub(r"\s+", "", str(value or "")).replace("${{", "").replace("}}", "")


def _ci():
    return yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]


def test_the_decision_is_made_once_with_the_token_it_needs_and_feeds_the_jobs():
    job = _ci()["wrapper-job-needed"]
    assert job["permissions"] == {"actions": "read", "contents": "read"}
    step = next(s for s in job["steps"] if s.get("id") == "reuse")
    assert step["run"].strip() == "python3 scripts/ci_reuse_verdict.py" and "if" not in step
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}", "EVENT": "${{ github.event_name }}", "REF": "${{ github.ref }}", "SHA": "${{ github.sha }}"}
    assert job["outputs"]["reuse-core"] == "${{ steps.reuse.outputs.core }}"
    # the wrapper is reused by not asking for it: every reader of `run` keeps its one meaning, "the wrapper jobs run in this round"
    assert _flat(job["outputs"]["run"]) == "steps.reuse.outputs.wrapper!='true'&&steps.decide.outputs.run||'false'"


def test_the_key_is_made_before_the_decision_and_recorded_only_where_a_file_of_it_is():
    jobs = _ci()
    steps = jobs["wrapper-job-needed"]["steps"]
    at = {s.get("id"): n for n, s in enumerate(steps)}
    assert at["key"] < at["reuse"] < at["decide"] < at["wrapper"], "the decision reads the key, and the two last steps stay the last"
    key = steps[at["key"]]
    assert ('scripts/ci_round_key.py --images runner-images --event "$EVENT" --ref "$REF" --ref-type "$REF_TYPE" --head-ref "$HEAD_REF" '
            '--line-file ci/wrapper-line --dir "$RUNNER_TEMP"') in key["run"] and "if" not in key
    assert key["env"] == {"GH_TOKEN": "${{ github.token }}", "EVENT": "${{ github.event_name }}", "REF": "${{ github.ref }}",
                          "REF_TYPE": "${{ github.ref_type }}", "HEAD_REF": "${{ github.head_ref || github.ref_name }}"}
    where = next(s for s in steps if str(s.get("uses", "")).startswith("actions/download-artifact@"))
    assert where["with"] == {"pattern": "runner-image-*", "path": "runner-images"}
    uploads = [s for s in steps[at["key"]:] if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
    assert [(s["with"]["name"], s["with"]["path"], s["with"]["if-no-files-found"]) for s in uploads] == [
        (f"{which}-round-${{{{ steps.key.outputs.{which} }}}}", f"${{{{ runner.temp }}}}/{which}-round.json", "ignore")
        for which in ("core", "wrapper")]
    images = jobs["images"]
    assert "if" not in images and "needs" not in images, "a job skipped in a chain of needs skips what comes after it"
    assert images["runs-on"] == "${{ matrix.label }}" and "images" in jobs["wrapper-job-needed"]["needs"]


def test_the_long_jobs_are_skipped_on_a_reuse_and_only_those():
    jobs = _ci()
    skipped = [n for n, j in jobs.items() if _NOT_REUSED in _flat(j.get("if"))]
    assert sorted(skipped) == sorted(REUSED)
    # the wide judge is reused through its script (tests/test_wide_judge_needed.py): both jobs run and say so
    assert "if" not in jobs["wide-judge-piece"] and "if" not in jobs["wide-judge"]
    for name in skipped:
        assert "wrapper-job-needed" in jobs[name]["needs"] and "short" in jobs[name]["needs"], name


def test_the_skips_of_a_reuse_are_declared_to_the_verdict():
    gate = _ci()["gate"]
    verdict = next(s for s in gate["steps"] if s.get("uses") == "./.github/actions/verdict")
    declared = verdict["with"]["declared-skips"]
    assert "needs.wrapper-job-needed.outputs.reuse-core == 'true'" in declared
    listed = re.search(r"reuse-core == 'true' && '([^']*)'", declared).group(1)
    assert [n.strip() for n in listed.split(",")] == REUSED


def _gate(results: dict[str, str], reuse: bool, wrapper_required: bool):
    gate = _ci()["gate"]
    script = "\n".join(str(s.get("run", "")) for s in gate["steps"] if s.get("id") != "sign")
    script = re.sub(r"\$\{\{\s*needs\.([\w-]+)\.result\s*\}\}", lambda m: results[m.group(1)], script)
    env = {**os.environ, "WRAPPER_JOB_REQUIRED": "true" if wrapper_required else "false", "REUSE_CORE": "true" if reuse else "false"}
    bash = shutil.which("bash")
    git = shutil.which("git")
    if os.name == "nt" and git:  # System32's bash.exe is WSL: the one of Git for Windows is next to the git
        candidate = Path(git).resolve().parents[1] / "bin" / "bash.exe"
        bash = str(candidate) if candidate.exists() else bash
    assert bash, "bash is needed to run the gate job of ci.yml"
    return subprocess.run([bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", script], check=False, env=env, capture_output=True, text=True)


def _reused_results() -> dict[str, str]:
    needs = _ci()["gate"]["needs"]
    return {j: ("skipped" if j in REUSED or j.startswith("wrapper-on") or j.startswith("wrapper-unit") else "success") for j in needs}


def test_the_gate_takes_the_skips_of_a_reuse_and_reads_the_env_that_says_so():
    gate = _ci()["gate"]
    env = next(s for s in gate["steps"] if s.get("name") == "refuse unless every matrix job succeeded")["env"]
    assert _flat(env["REUSE_CORE"]) == "needs.wrapper-job-needed.outputs.reuse-core=='true'"
    done = _gate(_reused_results(), True, False)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_gate_is_red_for_a_skip_that_no_reuse_explains_and_for_a_run_a_reuse_did_not_ask_for():
    # without a reuse, the same skipped jobs are a red
    assert _gate(_reused_results(), False, False).returncode != 0
    for job in REUSED:
        results = _reused_results()
        results[job] = "success"
        assert _gate(results, True, False).returncode != 0, f"the gate passed although {job} ran on a reuse"
        results[job] = "failure"
        assert _gate(results, True, False).returncode != 0, job
    # the jobs that still run are still asked for
    for job in ("msix-host", "regressions-prove", "short", "images", "wrapper-job-needed"):
        results = _reused_results()
        results[job] = "skipped"
        assert _gate(results, True, False).returncode != 0, f"the gate passed with {job} = skipped"

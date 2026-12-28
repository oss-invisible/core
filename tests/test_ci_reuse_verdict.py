"""The merge queue and a push to main reuse a verdict already given on the same whole tree, and only that (scripts/ci_reuse_verdict.py, ci.yml).

A pull request up to date with main is tested on the very tree the merge queue builds, and the queue on the very commit that becomes main:
running every job again proves nothing new. The rule: reuse only a run GitHub says is a run of ci.yml of this repository (never of a fork),
of a pull request or of the merge queue, on a commit whose whole tree is today's (so the workflows that judged it are the ones judging now),
that recorded today's key of the round (images, packages, downloads: scripts/ci_round_key.py) and ran every job green (a run that reused
skipped the long ones, so it proves nothing to anyone). A push to main also needs a green merge group run of its sha. The wrapper's jobs
only from a run that ran them all with the wrapper commit of today's key. Everything else runs. The second half holds ci.yml to the
decision: which jobs are skipped on a reuse, that the gate asks for `skipped` then and for `success` otherwise, that the skips are declared
and that the signed verdict names the runs it stands on.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
REPO = "oss-invisible/core"
SHA = "a" * 40
TREE = "f" * 40
QUEUE = "refs/heads/gh-readonly-queue/main/pr-1-abc"
HEAD = "e" * 40       # the head of the pull request
BASE = "b" * 40       # the commit of main it was merged with
MERGE = "9" * 40      # the merge of the two: what a pull request's run executes


def _load():
    spec = importlib.util.spec_from_file_location("ci_reuse_verdict_under_test", ROOT / "scripts" / "ci_reuse_verdict.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rv = _load()


def _run(run_id=7, **over):
    run = {"id": run_id, "event": "merge_group", "head_sha": SHA, "conclusion": "success", "head_repository": {"full_name": REPO}, "html_url": f"https://x/runs/{run_id}",
           "path": ".github/workflows/ci.yml", "head_commit": {"tree_id": TREE}, "head_branch": "gh-readonly-queue/main/pr-1-abc"}
    run.update(over)
    return run


def _declared() -> dict:
    """{job: how many runs of it a complete round shows}, read from ci.yml: one per leg of a matrix, at least one of a called workflow."""
    found = {}
    for key, job in yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"].items():
        matrix = (job.get("strategy") or {}).get("matrix") or {}
        found[job.get("name") or key] = math.prod(len(values) for values in matrix.values())
    return found


def _jobs(wrapper: str = "success", *extra: tuple[str, str]):
    """The jobs of a run as GitHub lists them: every job of ci.yml with its legs, the two wrapper callers as `wrapper` says, and `extra`."""
    ci = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    names = [("short / short", "success")]
    for job, legs in _declared().items():
        if job == "short" or job in rv.WRAPPER_CALLERS:
            continue
        if ci[job].get("uses"):
            names.append((f"{job} / {job}", "success"))
        elif (ci[job].get("strategy") or {}).get("matrix"):
            names += [(f"{job} ({leg})", "success") for leg in range(legs)]
        else:
            names.append((job, "success"))
    if wrapper:
        names += [("wrapper-on-this-core / wrapper-on-this-core (ubuntu-latest)", wrapper), ("wrapper-unit-on-this-core / wrapper-unit-on-this-core (windows-latest, 1)", wrapper)]
    else:  # a skipped reusable call shows as one job with the caller's name alone
        names += [("wrapper-on-this-core", "skipped"), ("wrapper-unit-on-this-core", "skipped")]
    return [{"name": n, "conclusion": c} for n, c in names + list(extra)]


KEYS = {"core": "c" * 64, "wrapper": "d" * 64, "parts": {"core": {"tree": TREE}}}
RECORDED = [("core-round-" + KEYS["core"], False), ("wrapper-round-" + KEYS["wrapper"], False)]


def _called(sha=MERGE, ref="refs/pull/1/merge", name="short.yml"):
    """One of the workflows of this repository a run called, as GitHub lists it in `referenced_workflows`."""
    return {"path": f"{REPO}/.github/workflows/{name}@{sha}", "ref": ref, "sha": sha}


#: A workflow of another repository, pinned: GitHub gives it no `ref`, and it says nothing about the merge that ran.
FOREIGN = {"path": "oss-invisible/playwright/.github/workflows/linux-deps.yml@" + "8" * 40, "sha": "8" * 40}


def _github(tree=TREE, parents=(BASE, HEAD), base=("main", REPO), compare="ahead"):
    """What GitHub says of the merge a pull request's run executed: the commit, the pull request's base, and where main is from it."""
    return {"commit": {"tree": {"sha": tree}, "parents": [{"sha": p} for p in parents]},
            "pull": {"base": {"ref": base[0], "repo": {"full_name": base[1]}}}, "compare": {"status": compare}}


def _get(runs, jobs=(), artifacts=RECORDED, github=None):
    """GitHub as the script asks it. `runs` are the runs there are; `jobs` and `artifacts` are one list for all of them, or one per run id."""
    def of(table, run_id):
        return table.get(run_id, []) if isinstance(table, dict) else table

    said = github or _github()

    def get(url):
        if url == f"{rv.API}/repos/{REPO}/git/commits/{MERGE}":
            return said["commit"]
        if url == f"{rv.API}/repos/{REPO}/pulls/1":
            return said["pull"]
        if url.startswith(f"{rv.API}/repos/{REPO}/compare/{BASE}...main"):
            return said["compare"]
        if "/runs/" in url and "/jobs" in url:
            mine = of(jobs, int(re.search(r"/runs/(\d+)/", url).group(1)))
            return {"total_count": len(mine), "jobs": list(mine)}
        if f"/repos/{REPO}/actions/artifacts?" in url:
            wanted = re.search(r"name=([\w-]+)", url).group(1)
            return {"artifacts": [{"name": n, "expired": gone, "workflow_run": {"id": r["id"]}}
                                  for r in runs for n, gone in of(artifacts, r["id"]) if n == wanted]}
        if re.search(rf"/repos/{REPO}/actions/runs/\d+$", url):
            return next(r for r in runs if r["id"] == int(url.rsplit("/", 1)[1]))
        assert f"head_sha={SHA}" in url and "event=merge_group" in url and f"/repos/{REPO}/actions/workflows/ci.yml/runs" in url, url
        return {"workflow_runs": [r for r in runs if r["head_sha"] == SHA and r["event"] == "merge_group"]}
    return get


def _decide(get, event="push", ref="refs/heads/main", keys=KEYS):
    return rv.decide(event, ref, SHA, REPO, get, keys)[:2]


def test_a_green_merge_group_of_the_sha_is_reused_with_the_wrapper_it_ran():
    assert _decide(_get([_run()], _jobs())) == (True, True)


def test_the_wrapper_is_not_reused_when_the_merge_group_skipped_it():
    assert _decide(_get([_run()], _jobs(wrapper=""))) == (True, False)


def test_the_wrapper_is_not_reused_unless_both_callers_ran():
    jobs = [j for j in _jobs() if not j["name"].startswith("wrapper-unit-on-this-core")]
    jobs.append({"name": "wrapper-unit-on-this-core", "conclusion": "skipped"})
    assert _decide(_get([_run()], jobs)) == (True, False)


@pytest.mark.parametrize("jobs", [
    _jobs(wrapper="failure"),
    _jobs("success", ("wrapper-unit-on-this-core / linux-deps", "cancelled")),
    _jobs("success", ("msix-host", "failure")),
    _jobs("success", ("tests", "skipped")),                            # the run reused: it is not a proof of its own
    _jobs("success", ("user-install", "skipped")),
    _jobs("success", ("wrapper-on-this-core / compare", "skipped")),   # only a whole caller that was not asked for may be skipped
    [],
])
def test_nothing_is_reused_from_a_run_that_did_not_run_every_job_green(jobs):
    assert _decide(_get([_run()], jobs)) == (False, False)


def test_the_table_of_the_jobs_is_the_one_ci_yml_declares():
    assert rv.JOBS == _declared()


@pytest.mark.parametrize("job", ["tests", "default-selection-stays-inside", "wide-judge-piece", "msix-host", "user-install", "gate",
                                 "wrapper-on-this-core"])
def test_nothing_is_reused_from_a_run_that_lacks_a_job_or_a_leg_of_one(job):
    jobs = _jobs()
    mine = [j for j in jobs if j["name"] == job or j["name"].startswith((job + " (", job + " / "))]
    if job in ("user-install", "wrapper-on-this-core"):   # a called workflow: how many jobs it has is its own affair, none is a lack
        jobs = [j for j in jobs if j not in mine]
    else:
        jobs.remove(mine[-1])
    assert _decide(_get([_run()], jobs)) == (False, False)


@pytest.mark.parametrize("job", ["tests", "default-selection-stays-inside", "wide-judge-piece", "images"])
def test_a_leg_listed_twice_does_not_stand_in_for_one_that_is_missing(job):
    jobs = _jobs()
    mine = [j for j in jobs if j["name"].startswith((job + " (", job + " / "))]
    jobs.remove(mine[-1])
    jobs.append(dict(mine[0]))
    assert _decide(_get([_run()], jobs)) == (False, False)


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


@pytest.mark.parametrize("event, ref", [("pull_request", "refs/pull/1/merge"), ("merge_group", "refs/heads/gh-readonly-queue/release/80.x/pr-1-abc"),
                                        ("push", "refs/heads/engine/firefox-80"), ("push", "refs/heads/release/80.x")])
def test_nothing_is_reused_outside_the_queue_of_main_and_a_push_to_main_and_the_api_is_not_asked(event, ref):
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
    ({**KEYS, "wrapper": ""}, RECORDED),
    ({**KEYS, "wrapper": "e" * 64}, RECORDED),
    (KEYS, RECORDED[:1]),
])
def test_the_wrapper_is_not_reused_with_another_key_of_the_wrapper(keys, artifacts):
    assert _decide(_get([_run()], _jobs(), artifacts), keys=keys) == (True, False)


def test_of_two_runs_of_the_sha_the_one_with_todays_key_is_taken():
    recorded = {7: RECORDED, 9: [("core-round-" + "e" * 64, False)]}
    core, wrapper, why = rv.decide("push", "refs/heads/main", SHA, REPO, _get([_run(7), _run(9)], _jobs(), recorded), KEYS)
    assert (core, wrapper) == (True, True) and "runs/7" in why


# ------------------------------------------------------------------------------------------------ a pull request's run


def _pr(run_id=5, **over):
    return _run(run_id, **{"event": "pull_request", "head_sha": HEAD, "referenced_workflows": [_called(), _called(name="user-install.yml"), FOREIGN], **over})


def _from_the_queue(get, keys=KEYS):
    used: list = []
    core, wrapper, why = rv.decide("merge_group", QUEUE, SHA, REPO, get, keys, used)
    return (core, wrapper), used, why


def test_the_queue_reuses_the_run_of_the_pull_request_of_the_same_tree_and_names_it():
    answer, used, why = _from_the_queue(_get([_pr()], _jobs()))
    assert answer == (True, True) and used == [{"run": 5, "tree": TREE}] and "runs/5" in why


def test_a_push_to_main_reuses_the_pull_requests_run_when_the_queue_reused_it():
    runs = [_run(7), _pr(5)]
    jobs = {7: _jobs("", ("tests", "skipped")), 5: _jobs()}
    used: list = []
    core, wrapper, why = rv.decide("push", "refs/heads/main", SHA, REPO, _get(runs, jobs, {5: RECORDED}), KEYS, used)
    assert (core, wrapper) == (True, True) and used == [{"run": 5, "tree": TREE}], why


def test_a_push_to_main_without_a_green_merge_group_of_its_sha_reuses_no_pull_request():
    assert _decide(_get([_pr()], _jobs())) == (False, False)


@pytest.mark.parametrize("run", [
    _pr(head_commit={"tree_id": "0" * 40}),                  # the same key, another whole tree: its workflows may be others
    _pr(head_commit=None),
    _pr(head_repository={"full_name": "someone/core"}),     # a fork
    _pr(conclusion="failure"),
    _pr(conclusion=None),                                    # still running
    _pr(event="push"),
    _pr(event="workflow_dispatch"),
    _pr(path=".github/workflows/other.yml"),
])
def test_the_queue_reuses_nothing_of_a_run_it_cannot_trust(run):
    answer, used, _ = _from_the_queue(_get([run], _jobs()))
    assert answer == (False, False) and used == []


def test_the_queue_reuses_nothing_when_the_pull_request_recorded_another_key():
    """`main` of the core, an image or a package went on: another tree, another key."""
    answer, used, why = _from_the_queue(_get([_pr()], _jobs(), [("core-round-" + "e" * 64, False), RECORDED[1]]))
    assert answer == (False, False) and used == [] and "another key" in why


@pytest.mark.parametrize("artifacts", [
    RECORDED[:1],                                            # the pull request tried a twin branch or the line: no key of the wrapper
    [RECORDED[0], ("wrapper-round-" + "e" * 64, False)],     # the wrapper's main went on
])
def test_the_queue_runs_the_wrapper_again_unless_the_pull_request_tried_the_same_commit_of_it(artifacts):
    answer, used, _ = _from_the_queue(_get([_pr()], _jobs(), artifacts))
    assert answer == (True, False) and used == [{"run": 5, "tree": TREE}]


def test_the_wrapper_may_come_from_another_run_than_the_core_and_both_are_named():
    answer, used, _ = _from_the_queue(_get([_pr(5), _pr(6)], _jobs(), {5: RECORDED[:1], 6: RECORDED}))
    assert answer == (True, True) and used == [{"run": 6, "tree": TREE}]
    answer, used, _ = _from_the_queue(_get([_pr(5), _pr(6)], {5: _jobs(), 6: _jobs(wrapper="")}, {5: RECORDED, 6: RECORDED[:1]}))
    assert answer == (True, True) and used == [{"run": 6, "tree": TREE}, {"run": 5, "tree": TREE}]


@pytest.mark.parametrize("github", [
    _github(base=("release/x", REPO)),                # the twin pull request: the same head, toward another branch
    _github(tree="0" * 40),                           # its base rewrote the workflows: the head is main's tree, the merge that ran is not
    _github(parents=(BASE, "1" * 40)),                # the merge is not the one of the head of the run
    _github(parents=(BASE,)),
    _github(base=("main", "someone/core")),
    _github(compare="diverged"),                      # retargeted to main after the run: its base was never on main
    _github(compare="behind"),
    {**_github(), "pull": {}},                        # GitHub does not say the base
    {**_github(), "commit": {}},
    {**_github(), "compare": {}},
])
def test_the_queue_reuses_nothing_of_a_pull_request_whose_merge_is_not_of_this_tree_toward_main(github):
    answer, used, _ = _from_the_queue(_get([_pr()], _jobs(), github=github))
    assert answer == (False, False) and used == []


@pytest.mark.parametrize("called", [
    None,                                                            # GitHub does not list what the run called
    [],
    [FOREIGN],
    [_called(ref=None)],                                             # pinned by sha: not the merge of a pull request
    [_called(ref="refs/heads/main")],
    [_called(), _called(ref=None, name="user-install.yml")],         # a part of this repository that is not of that merge
    [_called(), _called(sha="7" * 40, name="user-install.yml")],
    [_called(), _called(ref="refs/pull/2/merge", name="user-install.yml")],
])
def test_the_queue_reuses_nothing_of_a_pull_request_whose_merge_github_does_not_name(called):
    answer, used, _ = _from_the_queue(_get([_pr(referenced_workflows=called)], _jobs()))
    assert answer == (False, False) and used == []


@pytest.mark.parametrize("branch", ["gh-readonly-queue/release/80.x/pr-1-abc", "gh-readonly-queue/mainline/pr-1-abc", "main", None])
def test_the_queue_reuses_nothing_of_a_run_of_the_queue_of_another_branch(branch):
    answer, used, _ = _from_the_queue(_get([_run(head_branch=branch)], _jobs()))
    assert answer == (False, False) and used == []


def test_no_tree_today_reuses_nothing():
    answer, used, _ = _from_the_queue(_get([_pr()], _jobs()), {"core": KEYS["core"], "wrapper": KEYS["wrapper"]})
    assert answer == (False, False)


@pytest.mark.parametrize("runs, expected", [([], "[]"), ([_pr()], '[{"run":5,"tree":"' + TREE + '"}]')])
def test_the_step_writes_what_it_reuses_and_from_which_runs(tmp_path, monkeypatch, runs, expected):
    (tmp_path / "round-key.json").write_text(json.dumps(KEYS), encoding="utf-8")
    output = tmp_path / "output"
    for name, value in {"RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(output), "GITHUB_REPOSITORY": REPO, "EVENT": "merge_group",
                        "REF": QUEUE, "SHA": SHA, "GH_TOKEN": "t"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("ROUND_KEY", raising=False)
    get = _get(runs, _jobs())
    monkeypatch.setattr(rv, "fetch", lambda url, token: get(url))
    assert rv.main() == 0
    said = "true" if runs else "false"
    assert output.read_text(encoding="utf-8").splitlines() == [f"core={said}", f"wrapper={said}", f"reused={expected}"]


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
                          "REF_TYPE": "${{ github.ref_type }}", "HEAD_REF": "${{ github.head_ref || github.ref_name }}",
                          "PR_BODY": "${{ github.event.pull_request.body }}"}
    assert '[ "$EVENT" = "pull_request" ]' in key["run"], "a pull request records the key the queue compares"
    where = next(s for s in steps if str(s.get("uses", "")).startswith("actions/download-artifact@"))
    assert where["with"] == {"pattern": "runner-image-*", "path": "runner-images"}
    uploads = [s for s in steps[at["key"]:] if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
    # the key of the wrapper is recorded by the gate (below); a run that reused records too, and is refused for the jobs it skipped
    assert [(s["with"]["name"], s["with"]["path"], s["with"]["if-no-files-found"], s.get("if")) for s in uploads] == [
        ("core-round-${{ steps.key.outputs.core }}", "${{ runner.temp }}/core-round.json", "ignore", None)]
    assert steps.index(uploads[0]) > at["reuse"]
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


def test_the_gate_records_the_key_of_the_wrapper_only_for_the_commit_its_legs_tried():
    """A twin branch pushed between the key and the legs would otherwise leave a key that says `main` was tried."""
    jobs = _ci()
    outputs = jobs["wrapper-job-needed"]["outputs"]
    assert outputs["wrapper-key"] == "${{ steps.key.outputs.wrapper }}" and outputs["keyed-sha"] == "${{ steps.key.outputs.keyed-sha }}"
    uploads = [s for s in jobs["gate"]["steps"] if str(s.get("uses", "")).startswith("actions/upload-artifact@")]
    assert [s["with"]["name"] for s in uploads] == ["wrapper-round-${{ needs.wrapper-job-needed.outputs.wrapper-key }}"]
    assert _flat(uploads[0]["if"]) == ("needs.wrapper-job-needed.outputs.keyed-sha!=''&&"
                                       "needs.wrapper-job-needed.outputs.wrapper-sha==needs.wrapper-job-needed.outputs.keyed-sha")
    assert jobs["gate"]["steps"].index(uploads[0]) == len(jobs["gate"]["steps"]) - 1, "after every step that can turn the gate red"


def test_a_round_that_reuses_the_wrapper_is_signed_and_its_verdict_names_the_runs():
    jobs = _ci()
    outputs = jobs["wrapper-job-needed"]["outputs"]
    assert outputs["reuse-wrapper"] == "${{ steps.reuse.outputs.wrapper }}" and outputs["reused"] == "${{ steps.reuse.outputs.reused }}"
    attest = next(s for s in jobs["gate"]["steps"] if s.get("uses") == "./.github/actions/attest-verdict")
    assert _flat(attest["with"]["inputs"]) == """'{"reused":needs.wrapper-job-needed.outputs.reused||'[]'}'""".strip("'")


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
    with tempfile.TemporaryDirectory() as runner_temp:  # the runner's own folder, where a step of `gate` writes
        env["RUNNER_TEMP"] = runner_temp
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

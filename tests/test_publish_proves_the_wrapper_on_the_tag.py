"""Nothing is uploaded to the index unless the wrapper passed on this core, in the round that built the files.

The wrapper pins this package and is published after it. ci.yml runs the wrapper's e2e (`wrapper-on-this-core`) and its whole unit suite
(`wrapper-unit-on-this-core`) on this core. Its `gate` signs a round of an engine line (or of the merge queue) only when both ran and passed, and
publish.yml promotes the files of such a round: its `gate` checks the signature for the tree of the commit (the action `verify-verdict`), the
series run ci/wrapper-proof.json names, and `upload` needs it. Nothing is built or tried a second time.

The two jobs are written once: each lives in a reusable workflow (`wrapper-on-this-core.yml`, `wrapper-unit-on-this-core.yml`). These are
structural assertions over files, as tests/test_release_wiring.py is: a run on GitHub cannot be made here.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
E2E = "wrapper-on-this-core"
UNIT = "wrapper-unit-on-this-core"
PARTS = "wrapper-unit-part"
FILE_OF = {E2E: "wrapper-on-this-core.yml", UNIT: "wrapper-unit-on-this-core.yml"}


def _load(name: str) -> dict:
    path = WORKFLOWS / name
    assert path.exists(), f"{name} does not exist"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    if True in spec and "on" not in spec:  # PyYAML reads the key `on` as True
        spec["on"] = spec.pop(True)
    return spec


def _flat(expr) -> str:
    return re.sub(r"\s+", "", str(expr))


def _needs(job: dict) -> list:
    needs = job.get("needs")
    return [needs] if isinstance(needs, str) else list(needs or [])


def _called(job: dict) -> str:
    uses = str(job.get("uses", ""))
    assert uses.startswith("./.github/workflows/"), f"not a call of a workflow of this repository: {uses!r}"
    return uses.rsplit("/", 1)[1]


# ------------------------------------------------------------ publish.yml: what upload waits for

ASKED = "steps.asked.outputs.asked=='yes'"


def _proof_steps(gate: dict) -> dict:
    """The steps of publish.yml's `gate` that stand between a version and the index, by what they do."""
    found = {}
    for step in gate["steps"]:
        text = str(step.get("run", "")) + " " + str(step.get("uses", ""))
        for key, mark in (("wrapper-pins", "check-wrapper-proof"), ("series-run", "scripts/verify_series_run.sh"),
                          ("signed-round", "./.github/actions/verify-verdict")):
            if mark in text:
                assert key not in found, f"two steps of publish.yml's gate run {mark}"
                found[key] = step
    return found


def test_upload_waits_for_a_gate_that_verifies_the_signed_round():
    jobs = _load("publish.yml")["jobs"]
    assert "gate" in _needs(jobs["upload"]), "upload does not wait for `gate`"
    steps = _proof_steps(jobs["gate"])
    assert sorted(steps) == ["series-run", "signed-round", "wrapper-pins"], f"publish.yml's gate runs only {sorted(steps)}"
    given = steps["signed-round"]["with"]
    assert given["workflow"] == ".github/workflows/ci.yml", "the signature trusted is not the one of ci.yml"
    assert given["files"].split() == ["dist/*"], "the files verified are not the files uploaded"
    assert given["tree"] == "${{ steps.line.outputs.tree }}", "the signature is not asked for the tree of the released commit"
    assert given["events"] == "push,merge_group", f"a round of another event is trusted: {given['events']}"
    assert given["refs"] == "refs/heads/engine/firefox-*,refs/heads/gh-readonly-queue/*", f"a round of another branch is trusted: {given['refs']}"


def test_no_verification_of_the_gate_can_be_skipped_when_a_version_is_asked():
    gate = _load("publish.yml")["jobs"]["gate"]
    assert "if" not in gate and _needs(gate) == ["already-published"], "`gate` can be skipped, or waits for something that can"
    assert not gate.get("continue-on-error")
    for name, step in _proof_steps(gate).items():
        assert _flat(step.get("if", "")) == ASKED, f"the step {name} has its own condition: {step.get('if')!r}"
    assert not any(s.get("continue-on-error") for s in gate["steps"]), "a step of the gate can be red without the gate being red"


def test_a_red_or_skipped_gate_cannot_let_upload_run():
    """`upload` needs `gate` and has no `always()`: a red or skipped need is an upload that never starts."""
    upload = _load("publish.yml")["jobs"]["upload"]
    assert "gate" in _needs(upload)
    cond = _flat(upload.get("if", ""))
    for word in ("always", "failure", "cancelled", "||"):
        assert word not in cond, f"upload's condition names {word}: a skipped or red need could still let it run"
    assert "needs.gate.outputs.asked=='yes'" in cond


def test_the_round_publish_trusts_ran_both_wrapper_jobs():
    ci = _load("ci.yml")["jobs"]
    gate = ci["gate"]
    assert {E2E, UNIT, "wrapper-job-needed"} <= set(_needs(gate)), "ci.yml's `gate` does not wait for the wrapper jobs"
    verdict = next(s for s in gate["steps"] if s.get("uses") == "./.github/actions/verdict")
    # They may be skipped in the verdict only where they were not asked for. The second line: branding-is-retail reads the engine's private
    # repository, so it is skipped only where the job that decides it said the engine cannot be read (a pull request from a fork into main), and
    # the merge queue runs it with the key (test_the_engine_key_is_read_only_by_trusted_code.py). The third: the long jobs of a push to main whose
    # commit the merge queue tested (tests/test_ci_reuse_verdict.py holds that list): no wrapper job is in it.
    declared = verdict["with"]["declared-skips"].strip().splitlines()
    assert len(declared) == 3, declared
    assert _flat(declared[0]) == _flat(
        "${{ needs.wrapper-job-needed.outputs.run != 'true' && 'wrapper-on-this-core, wrapper-unit-on-this-core' || '' }}")
    assert _flat(declared[1]) == _flat(
        "${{ needs.wrapper-job-needed.outputs.engine == 'no' && needs.branding-is-retail.result == 'skipped' && 'branding-is-retail' || '' }}")
    assert "reuse-core == 'true'" in declared[2] and "wrapper-on" not in declared[2] and "wrapper-unit" not in declared[2]
    sign = next(s for s in gate["steps"] if s.get("id") == "sign")
    # And a round is signed only where they were: so every signed round ran them, itself or in the run of the same tree its verdict names
    # (`reused`, which verify-verdict checks).
    assert _flat(sign["if"]).startswith(
        "(needs.wrapper-job-needed.outputs.run=='true'||needs.wrapper-job-needed.outputs.reuse-wrapper=='true')&&("), sign["if"]
    attest = [s for s in gate["steps"] if s.get("uses") == "./.github/actions/attest-verdict"]
    assert len(attest) == 1 and _flat(attest[0]["if"]) == "steps.sign.outcome=='success'", "a round can be signed without the sign step"


# ------------------------------------------------------------ the jobs run on the tagged commit

@pytest.mark.parametrize("job_name", [E2E, UNIT])
def test_a_wrapper_job_runs_this_cores_tagged_commit_and_the_wrappers_main(job_name):
    spec = _load(FILE_OF[job_name])
    assert list(spec["on"]) == ["workflow_call"], f"{FILE_OF[job_name]} can be started on its own"
    job = spec["jobs"][job_name]
    # The unit suite is run by the parts job of the same file and judged by `job`: both take the same commits.
    ran = [spec["jobs"][PARTS]] if job_name == UNIT else []
    # The one thing a called job may wait for: the job of the same file that reads the Linux packages. It has no condition and no `needs` of its own, so it runs
    # whenever the caller does, and a red there is a red of the called workflow: nothing here can be skipped into a green.
    needs = job.get("needs", [])
    assert "if" not in job and needs in ([], ["linux-deps"], [PARTS]), "the called job carries a decision: the caller decides, a tag always runs it"
    for name in needs:
        before = spec["jobs"][name]
        assert "if" not in before and "needs" not in before and not before.get("continue-on-error"), f"`{name}` could be skipped or red without stopping the upload"
        assert name == PARTS or str(before.get("uses", "")).startswith("oss-invisible/playwright/.github/workflows/linux-deps.yml@"), (
            f"`{name}` is not the job that reads the packages")
    for one in [job, *ran]:
        steps = one["steps"]
        # The core: the first checkout, with no repository and no ref of its own, is the commit of the caller's event (`github.sha`: for a
        # tag, the commit the tag names).
        first = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
        assert not (first.get("with") or {}).get("repository") and not (first.get("with") or {}).get("ref"), (
            "the core is not checked out at the commit of the event (`github.sha`)")
        assert (first.get("with") or {}).get("fetch-depth") == 0, "origin/main is not fetched: the list of main cannot be read"
        # The wrapper: taken by the script from what the caller handed the leg (on a tag nothing is handed: the commit ci/wrapper-proof.json declares).
        chooser = next(s for s in steps if "wrapper_on_this_core.py leg-sha --input wrapper-sha" in str(s.get("run", "")))
        assert "--event" in chooser["run"] and "github.event_name" in str((chooser.get("env") or {}).get("EVENT", ""))
        wrapper = [s for s in steps if (s.get("with") or {}).get("repository") == "oss-invisible/playwright"]
        assert len(wrapper) == 1 and _flat(wrapper[0]["with"]["ref"]) == f"${{{{steps.{chooser['id']}.outputs.sha}}}}"
        # THIS checkout's core goes over the wrapper's pin.
        text = "\n".join(str(s.get("run", "")) for s in steps)
        if one is not job or not ran:  # the judge of the parts installs nothing: the parts run the suite
            assert "python -m pip install --force-reinstall --no-deps ." in text, "this core is not installed over the wrapper's pin"
        # No test is allowed to be silently dropped on the way.
        assert not any(s.get("continue-on-error") for s in steps), "a step of the job can be red without the job being red"
    # A called workflow does not see the caller's `env`: what ci.yml sets there is set here.
    env = spec.get("env") or {}
    assert "STEALTHFOX_SECURITY_STATE" in env and "GITHUB_TOKEN" in env, (
        "the called workflow does not set the security state and the token the caller's `env` gave the jobs")


def test_the_list_of_tests_is_compared_on_a_tag_with_the_previous_release_and_not_with_main():
    """On a tag the `before` of a push is zeros, and a release is cut from a branch main does not have: the base is the previous published
    release (the rule and its cases: tests/test_a_release_is_proved_with_the_wrapper_that_ships_with_it.py)."""
    steps = _load(FILE_OF[E2E])["jobs"][E2E]["steps"]
    run = next(s for s in steps if s.get("name") == "the list of tests is not shorter than main's")["run"]
    assert "previous-release --published PUBLISHED.json" in run, "the base of a release is not the previous published release"
    assert not re.search(r'"tag"\s*\]\s*;\s*then\s+BASE="origin/main"', run), "a push of a tag compares with origin/main"
    assert re.search(r"\*\)[^\n]*exit 1", run), "an unknown event must stay red"


# ------------------------------------------------------------ ci.yml calls the same text

@pytest.mark.parametrize("job_name", [E2E, UNIT])
def test_ci_calls_the_same_jobs_where_the_decision_says_so(job_name):
    ci = _load("ci.yml")["jobs"]
    job = ci[job_name]
    assert _called(job) == FILE_OF[job_name], f"ci.yml's `{job_name}` is not a call of {FILE_OF[job_name]}: two texts of one job"
    assert "steps" not in job and "strategy" not in job, f"ci.yml still carries a copy of `{job_name}`"
    assert _needs(job) == ["wrapper-job-needed"]
    assert _flat(job["if"]) == "needs.wrapper-job-needed.outputs.run=='true'"
    assert job_name in _needs(ci["gate"]), f"`gate` does not wait for `{job_name}`"

"""Does a run have to take the digests of 200,000 seeds? The rules of scripts/wide_judge_needed.py (#419).

tests/test_every_value_of_a_seed_is_held.py holds 2,000 seeds on every leg of the suite; the `wide-judge` job of
ci.yml takes the digests of 200,000 where a value of a seed can move, and `gate` requires it.
What is held here:

  1. A push, a change of the package (`src/`), of its build (`pyproject.toml`), of the judge or of the job needs it; a
     change of the docs, of another test or of another script does not, and says why.
  2. A merge group is decided as a pull request is, from the files between its base and its head.
  3. An event the rule does not know is red, and so is a diff that cannot be read: never "not needed".
  4. ci.yml runs the two `wide` commands where the script says so and nowhere else, and `gate` requires the job's
     success, so a skip is never a pass. The check of the workflow is run on known-bad copies first.
"""
from __future__ import annotations

import copy
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "wide_judge_needed.py"
CI = ROOT / ".github" / "workflows" / "ci.yml"
DECIDED = "steps.decide.outputs.run == 'true'"


def _mod():
    spec = importlib.util.spec_from_file_location("wide_judge_needed_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _repo(tmp_path: Path, changed: list[str]) -> tuple[Path, str, str]:
    """A throwaway repository whose head commit changes ``changed``: (repo, base, head)."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t" "@example.invalid"]

    def run(*cmd):
        return subprocess.run(list(cmd), cwd=repo, capture_output=True, text=True, check=True).stdout.strip()

    run(*git, "init", "-q")
    (repo / "keep.txt").write_text("a", encoding="utf-8")
    run(*git, "add", "-A")
    run(*git, "commit", "-q", "-m", "base")
    base = run("git", "rev-parse", "HEAD")
    for rel in changed:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("b", encoding="utf-8")
    (repo / "keep.txt").write_text("b", encoding="utf-8")
    run(*git, "add", "-A")
    run(*git, "commit", "-q", "-m", "head")
    return repo, base, run("git", "rev-parse", "HEAD")


def _env(tmp_path, base, head, event="pull_request"):
    return dict(os.environ, EVENT=event, BASE_SHA=base, HEAD_SHA=head, GITHUB_OUTPUT=str(tmp_path / "out.txt"),
                GITHUB_STEP_SUMMARY=str(tmp_path / "summary.md"))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _decide(tmp_path, changed, event="pull_request"):
    """The script, run for real on a diff: (exit code, output, summary)."""
    repo, base, head = _repo(tmp_path, changed)
    done = subprocess.run([sys.executable, str(SCRIPT)], cwd=repo, env=_env(tmp_path, base, head, event),
                          capture_output=True, text=True)
    return done.returncode, _read(tmp_path / "out.txt").strip(), _read(tmp_path / "summary.md")


@pytest.mark.parametrize("changed", [["src/invisible_core/prefs.py"], ["src/invisible_core/data/machine/threads.json"],
                                     ["pyproject.toml"], ["tests/_every_value_of_a_seed.py"],
                                     ["tests/test_every_value_of_a_seed_is_held.py"], [".github/workflows/ci.yml"],
                                     ["scripts/wide_judge_needed.py"]])
def test_the_package_its_build_the_judge_and_the_job_need_it(tmp_path, changed):
    code, out, summary = _decide(tmp_path, changed + ["docs/a.md"])
    assert (code, out) == (0, "run=true"), summary
    assert "REQUIRED" in summary and changed[0] in summary


@pytest.mark.parametrize("changed", [["docs/a.md"], ["README.md", "docs/b.md"], ["tests/test_other.py"],
                                     ["scripts/other.py"], ["ci/regressions.json"], ["srcs/x.py"], ["docs/src/x.py"],
                                     ["scripts/tables/sources/x.json"]])
def test_a_change_that_cannot_move_a_value_is_not_needed_with_its_reason(tmp_path, changed):
    """A source of a table moves nothing until the table its script writes from it, under src/, is written again."""
    code, out, summary = _decide(tmp_path, changed)
    assert (code, out) == (0, "run=false")
    assert "not needed" in summary and "nothing in the change" in summary


def test_a_push_needs_it_and_a_merge_group_is_decided_as_a_pull_request(tmp_path):
    assert _decide(tmp_path / "push", ["docs/a.md"], "push")[:2] == (0, "run=true")
    assert _decide(tmp_path / "queue-src", ["src/invisible_core/x.py"], "merge_group")[:2] == (0, "run=true")
    assert _decide(tmp_path / "queue-docs", ["docs/a.md"], "merge_group")[:2] == (0, "run=false")


def test_an_event_the_rule_does_not_know_is_red(tmp_path):
    mod = _mod()
    with pytest.raises(mod.UnknownEvent):
        mod.decide("schedule", [])
    code, out, _ = _decide(tmp_path, ["src/invisible_core/x.py"], "schedule")
    assert (code, out) == (1, "")


def test_a_diff_that_cannot_be_read_is_red_not_not_needed(tmp_path):
    repo, _, _ = _repo(tmp_path, [])
    for base, head in (("0" * 40, "1" * 40), ("", "")):
        done = subprocess.run([sys.executable, str(SCRIPT)], cwd=repo, env=_env(tmp_path, base, head),
                              capture_output=True, text=True)
        assert done.returncode == 1 and not (tmp_path / "out.txt").exists(), done.stderr


def test_the_jobs_own_files_exist():
    for rel in _mod().JOB_FILES:
        assert (ROOT / rel).exists(), rel


def _problems(spec: dict) -> list[str]:
    """What keeps the workflow from running `wide` where the script says so, and `gate` from requiring it."""
    jobs = spec.get("jobs") or {}
    job = jobs.get("wide-judge")
    if not job:
        return ["ci.yml has no job wide-judge"]
    out = []
    steps = job.get("steps") or []
    decide = [s for s in steps if s.get("id") == "decide"]
    if not decide or "scripts/wide_judge_needed.py" not in str(decide[0].get("run", "")):
        out.append("the job does not decide with scripts/wide_judge_needed.py")
    else:
        env = {k: "".join(str(v).split()) for k, v in (decide[0].get("env") or {}).items()}
        for key, side in (("BASE_SHA", "base"), ("HEAD_SHA", "head")):
            if f"github.event.pull_request.{side}.sha" not in env.get(key, "") or \
                    f"github.event.merge_group.{side}_sha" not in env.get(key, ""):
                out.append(f"{key} is not the pull request's or the merge group's")
        if "github.event_name" not in env.get("EVENT", ""):
            out.append("EVENT is not the event's name")
    for command in ("tests/_every_value_of_a_seed.py wide", "tests/_every_value_of_a_seed.py wide-as-before"):
        if not [s for s in steps if _runs(s, command)]:
            out.append(f"no step runs {command}")
    out += [f"the step {s.get('name') or s.get('run') or s.get('uses')!r} runs whatever the decision"
            for s in steps if s.get("id") != "decide" and "actions/checkout" not in str(s.get("uses", ""))
            and str(s.get("if", "")).strip() != DECIDED]
    gate = jobs.get("gate") or {}
    if "wide-judge" not in (gate.get("needs") or []):
        out.append("gate does not need wide-judge")
    if 'test "${{ needs.wide-judge.result }}" = "success"' not in str(gate.get("steps")):
        out.append("gate does not require the success of wide-judge")
    return out


def _runs(step: dict, command: str) -> bool:
    """A line of the step is exactly the command: `wide` is not found inside `wide-as-before`."""
    return f"python {command}" in [line.strip() for line in str(step.get("run", "")).splitlines()]


def _ci() -> dict:
    return yaml.safe_load(CI.read_text(encoding="utf-8"))


def test_the_check_of_the_workflow_can_fail():
    spec = _ci()
    no_gate = copy.deepcopy(spec)
    no_gate["jobs"]["gate"]["needs"].remove("wide-judge")
    always = copy.deepcopy(spec)
    for step in always["jobs"]["wide-judge"]["steps"]:
        step.pop("if", None)
    pr_only = copy.deepcopy(spec)
    decide = next(s for s in pr_only["jobs"]["wide-judge"]["steps"] if s.get("id") == "decide")
    decide["env"]["BASE_SHA"] = "${{ github.event.pull_request.base.sha }}"
    no_digests = copy.deepcopy(spec)
    no_digests["jobs"]["wide-judge"]["steps"] = [s for s in no_digests["jobs"]["wide-judge"]["steps"]
                                                 if not _runs(s, "tests/_every_value_of_a_seed.py wide")]
    gone = copy.deepcopy(spec)
    del gone["jobs"]["wide-judge"]
    assert "gate does not need wide-judge" in _problems(no_gate)
    assert any("runs whatever the decision" in p for p in _problems(always))
    assert "BASE_SHA is not the pull request's or the merge group's" in _problems(pr_only)
    assert _problems(no_digests) == ["no step runs tests/_every_value_of_a_seed.py wide"]
    assert _problems(gone) == ["ci.yml has no job wide-judge"]


def test_ci_runs_wide_where_the_script_says_and_gate_requires_it():
    assert _problems(_ci()) == []

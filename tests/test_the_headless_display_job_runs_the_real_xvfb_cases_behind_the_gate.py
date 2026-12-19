"""The real-Xvfb cases of tests/test_headless.py run in a job of ci.yml, and the gate waits for that job.

The e2e cases of tests/test_headless.py start the real X server of the Linux headless launch (sessions racing for a display, a stop right
after a start, a display that is not on the network, one that does not outlive a killed owner, one that refuses a client without the
session's cookie, a dual-stack listener on the X port). For weeks no job ran them: the `tests` job leaves e2e out with the addopts of
pyproject.toml, and the gate of the series takes only the test files that name the variable through which it hands them the engine binary, which this one does not. A case that no
job runs cannot be told from one that passes. The job `headless-display` of ci.yml runs them now, and nothing but this file would notice if
it went away or stopped deciding.

It is held as: a job that exists, on Linux (the cases are Linux only and skip elsewhere); one pytest step on that file with `-m e2e`, with
no rerun (a rerun turns a failing case into a pass) and with `pipefail` when it pipes into `tee` (or tee's exit code is the step's); a
floor of passes equal to the number of e2e cases the file holds (a skip is red); no `continue-on-error` on the job or on a step; and the
job in the `needs` of `gate`, whose step requires its result to be `success`.
"""
from __future__ import annotations

import ast
import copy
import pathlib
import re
import shlex

import pytest
import yaml

pytestmark = pytest.mark.unit

_REPO = pathlib.Path(__file__).resolve().parents[1]
_WORKFLOW = _REPO / ".github" / "workflows" / "ci.yml"
_JOB = "headless-display"
_FILE = "tests/test_headless.py"
_GATE_TEST = 'test "${{ needs.headless-display.result }}" = "success"'
_PYTEST = re.compile(r"python -m pytest\s+" + re.escape(_FILE) + r"(?=\s|$)[^\n|]*(\|[^\n]*)?")
_FLOOR = re.compile(r"if passed < (\d+):")


def e2e_cases(test_text: str) -> list[str]:
    """The test functions of a test file that carry the `e2e` mark."""
    names = []
    for node in ast.parse(test_text).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            if any(ast.unparse(d) == "pytest.mark.e2e" for d in node.decorator_list):
                names.append(node.name)
    return names


def headless_display_problems(workflow: dict, cases: int) -> list[str]:
    """What is wrong with the job that runs the real-Xvfb cases in this parsed ci.yml (empty: nothing)."""
    jobs = workflow.get("jobs") or {}
    job = jobs.get(_JOB)
    if not isinstance(job, dict):
        return [f"ci.yml has no job `{_JOB}`: no job runs the {cases} e2e cases of {_FILE}"]
    out = []
    if not str(job.get("runs-on", "")).startswith("ubuntu"):
        out.append(f"the job runs on {job.get('runs-on')!r}, not on Linux: the cases are Linux only and would skip")
    steps = [s for s in job.get("steps") or [] if isinstance(s, dict)]
    for where, holder in [("job", job)] + [(f"step {s.get('name') or s.get('run') or s.get('uses')!r}", s) for s in steps]:
        if holder.get("continue-on-error") not in (None, False):
            out.append(f"the {where} has continue-on-error: the cases could fail without failing the job")
    runs = [(s["run"], m) for s in steps if isinstance(s.get("run"), str) for m in _PYTEST.finditer(s["run"])]
    if len(runs) != 1:
        out.append(f"the job has {len(runs)} pytest commands on {_FILE}, not one")
    else:
        text, match = runs[0]
        args = shlex.split(match.group(0).split("|", 1)[0])
        marks = [args[i + 1] for i, a in enumerate(args[:-1]) if a == "-m" and args[i + 1] != "pytest"]
        if marks != ["e2e"]:
            out.append(f"the pytest command selects {marks} with -m, not exactly ['e2e']: it does not run the e2e cases")
        if "no:rerunfailures" not in [args[i + 1] for i, a in enumerate(args[:-1]) if a == "-p"]:
            out.append("the pytest command does not pass `-p no:rerunfailures`: a rerun would turn a failing case into a pass")
        if match.group(1) and "set -o pipefail" not in text:
            out.append("the pytest command pipes into another program without `set -o pipefail`: the step takes that program's exit code")
    floors = [int(f) for s in steps if isinstance(s.get("run"), str) for f in _FLOOR.findall(s["run"])]
    if floors != [cases]:
        out.append(f"the floor of passes is {floors}, not [{cases}] (the e2e cases of {_FILE}): a skipped case would not be red")
    gate = jobs.get("gate") or {}
    if _JOB not in (gate.get("needs") or []):
        out.append(f"the job `{_JOB}` is not in the `needs` of `gate`: its verdict is not the one required")
    gate_runs = "\n".join(s["run"] for s in gate.get("steps") or [] if isinstance(s, dict) and isinstance(s.get("run"), str))
    if _GATE_TEST not in gate_runs:
        out.append(f"no step of `gate` runs `{_GATE_TEST}`: the gate would pass with the job red")
    return out


def _workflow() -> dict:
    if not _WORKFLOW.is_file():
        pytest.skip("an installed copy has no workflow")
    return yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))


def _cases() -> int:
    return len(e2e_cases((_REPO / _FILE).read_text(encoding="utf-8")))


def test_a_job_of_ci_runs_the_real_xvfb_cases_of_test_headless_behind_the_gate():
    cases = _cases()
    assert cases, f"{_FILE} has no e2e case: this check would compare with nothing"
    problems = headless_display_problems(_workflow(), cases)
    assert not problems, f"ci.yml does not run the real-Xvfb cases of {_FILE} in a round:\n  " + "\n  ".join(problems)


def _steps(w: dict) -> list[dict]:
    return w["jobs"][_JOB]["steps"]


def _pytest_step(w: dict) -> dict:
    return next(s for s in _steps(w) if _PYTEST.search(str(s.get("run", ""))))


def _floor_step(w: dict) -> dict:
    return next(s for s in _steps(w) if _FLOOR.search(str(s.get("run", ""))))


def _gate_step(w: dict) -> dict:
    return next(s for s in w["jobs"]["gate"]["steps"] if _GATE_TEST in str(s.get("run", "")))


def _sub(step: dict, old: str, new: str) -> None:
    assert old in step["run"], f"the step no longer holds {old!r}: this case must follow it"
    step["run"] = step["run"].replace(old, new)


_BREAKS = {
    "the job is removed": lambda w: w["jobs"].pop(_JOB),
    "the job runs on Windows": lambda w: w["jobs"][_JOB].__setitem__("runs-on", "windows-latest"),
    "the job may fail without failing the round": lambda w: w["jobs"][_JOB].__setitem__("continue-on-error", True),
    "the pytest step may fail without failing the job": lambda w: _pytest_step(w).__setitem__("continue-on-error", True),
    "pytest runs another file": lambda w: _sub(_pytest_step(w), _FILE, "tests/test_world.py"),
    "pytest selects what is not e2e": lambda w: _sub(_pytest_step(w), "-m e2e", "-m 'not e2e'"),
    "pytest reruns a failing case": lambda w: _sub(_pytest_step(w), " -p no:rerunfailures", ""),
    "tee takes the exit code of pytest": lambda w: _sub(_pytest_step(w), "set -o pipefail", "true"),
    "the floor lets one case skip": lambda w: _sub(_floor_step(w), f"if passed < {_cases()}:", f"if passed < {_cases() - 1}:"),
    "the gate does not wait for the job": lambda w: w["jobs"]["gate"]["needs"].remove(_JOB),
    "the gate does not read the result of the job": lambda w: _sub(_gate_step(w), _GATE_TEST, "true"),
}


@pytest.mark.parametrize("what", sorted(_BREAKS))
def test_the_check_is_red_on_each_way_to_lose_the_job(what):
    broken = copy.deepcopy(_workflow())
    _BREAKS[what](broken)
    assert headless_display_problems(broken, _cases()), f"the check stays green when {what}"

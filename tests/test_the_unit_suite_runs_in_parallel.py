r"""The unit suite of a leg runs on the 4 processors of its runner, and nothing leaves the run for it.

The suite is 7,000 tests that ran in series (16 to 20 minutes a leg). The legs now run `-n 4 --dist loadfile`: one test file per worker at a time, the
same tests on the same legs, judged by the same junit and the same floor. A speed-up must not take anything out of the verdict, so this file holds what
may not move with it:

  * the `tests` job still has its 8 legs (ubuntu and windows, the 4 Pythons the package promises) and its two steps after the run (the junit of the leg
    kept always, the floor of 600 "passed");
  * the step that runs the suite still writes the junit by name (`--junitxml`, xunit2), still prints why a test skipped (`-rs`), and takes no option
    that selects less (`-k`, `-m`, `--deselect`, `--ignore`, `--maxfail`, `-x`, `--lf`, `--ff`, `-p no:xdist`);
  * it runs parallel: `-n 4` and `--dist loadfile` (a file's tests stay together on one worker: the files hold module state and tmp folders of their own),
    with `--max-worker-restart 0`: under `loadfile` a replacement for a dead worker (pytest-timeout ends one at its deadline) is handed a file already
    run and nothing after it, and the run waits for it forever (24 minutes measured: tests/test_e2e_run_ends_with_a_verdict.py); with 0 the run ends red;
  * the two jobs that run the default selection with nothing outside the process (`default-selection-stays-inside`, and `-windows`) run it the same way
    and keep their guards: the stack watchdog, the per-test limit (`--timeout`, `--timeout-method=thread`) and `-v` stay, which
    tests/test_a_hang_of_the_default_selection_names_its_test.py holds in full.

A test that shares a port or a path with another file is made independent of it, never taken out of the run and never given a longer wait.

The publication (.github/workflows/publish.yml, job `gate`) runs the same suite before the upload, on the tag, with the same selection and distribution: an order no
round runs could turn red only there, and a red there burns a version number.

Run by: .github/workflows/ci.yml, job `tests` (every leg): `python -m pytest -q -rs` collects tests/.
"""
from __future__ import annotations

import copy
import shlex
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / ".github" / "workflows" / "ci.yml"
PUBLISH = ROOT / ".github" / "workflows" / "publish.yml"

#: the options of the run that only say how it is reported: the publication keeps no junit and reads no skip reasons
REPORTING = ("-q", "-rs", "-o", "--junitxml")

#: What a speed-up of the run may not add: each of these selects fewer tests (or stops the run early, or turns the parallel run off).
SELECTS_LESS = ("-k", "-m", "--deselect", "--ignore", "--ignore-glob", "--maxfail", "-x", "--exitfirst", "--lf", "--ff", "--last-failed",
                "--failed-first", "--sw", "--stepwise", "--co", "--collect-only")


def _options(run: str) -> list[str] | None:
    """The tokens after `python -m pytest` on its line, cut at the first pipe or redirection; None when no line of `run` holds the command."""
    for line in str(run).splitlines():
        if "python -m pytest" not in line:
            continue
        tokens = shlex.split(line.split("python -m pytest", 1)[1])
        cut = next((i for i, t in enumerate(tokens) if t.startswith(("|", ">", "2>", "&"))), len(tokens))
        return tokens[:cut]
    return None


def _value(options: list[str], flag: str) -> str | None:
    """The value of `flag` given as `flag V`, `flag=V` or (short flags) `-nV`; None when it is absent."""
    for i, token in enumerate(options):
        if token == flag:
            return options[i + 1] if i + 1 < len(options) else None
        if token.startswith(flag + "="):
            return token.split("=", 1)[1]
        if len(flag) == 2 and not flag.startswith("--") and token.startswith(flag) and len(token) > 2:
            return token[2:]
    return None


def problems(workflow: dict) -> list[str]:
    """What is wrong with the `tests` job of the workflow, one line each."""
    found: list[str] = []
    job = (workflow.get("jobs") or {}).get("tests") or {}
    matrix = ((job.get("strategy") or {}).get("matrix")) or {}
    if sorted(matrix.get("os") or []) != ["ubuntu-latest", "windows-latest"]:
        found.append("the legs of `tests` are not ubuntu-latest and windows-latest: %r" % (matrix.get("os"),))
    if [str(p) for p in matrix.get("python") or []] != ["3.11", "3.12", "3.13", "3.14"]:
        found.append("the Pythons of `tests` are not 3.11, 3.12, 3.13, 3.14: %r" % (matrix.get("python"),))
    steps = job.get("steps") or []
    runs = [s for s in steps if "python -m pytest" in str(s.get("run") or "")]
    if len(runs) != 1:
        return found + ["%d steps of `tests` run `python -m pytest`, one is expected" % len(runs)]
    step = runs[0]
    options = _options(step["run"]) or []
    if _value(options, "-n") != "4":
        found.append("the suite does not run on 4 workers (`-n 4`): %r" % options)
    if _value(options, "--dist") != "loadfile":
        found.append("the suite is not distributed by file (`--dist loadfile`): %r" % options)
    if _value(options, "--max-worker-restart") != "0":
        found.append("the suite may replace a dead worker (`--max-worker-restart 0` is missing), and a replacement under loadfile waits forever: %r" % options)
    for flag in SELECTS_LESS:
        if flag in options or any(t.startswith(flag + "=") for t in options):
            found.append("the suite runs with `%s`, which takes tests out of the run or stops it early" % flag)
    if "no:xdist" in options:
        found.append("the suite turns xdist off (`-p no:xdist`)")
    if _value(options, "--junitxml") is None or _value(options, "-o") != "junit_family=xunit2":
        found.append("the suite writes no junit by name (`-o junit_family=xunit2 --junitxml=...`): %r" % options)
    if "-rs" not in options:
        found.append("the suite does not print why a test skipped (`-rs`)")
    after = [str(s.get("name") or "") for s in steps[steps.index(step) + 1:]]
    if not any(name.startswith("Upload the junit") for name in after):
        found.append("no step after the suite keeps the junit of the leg")
    if not any(name.startswith("Refuse a run in which nothing actually ran") for name in after):
        found.append("no step after the suite refuses a run in which nothing ran (the floor of 600 passed)")
    return found


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(CI.read_text(encoding="utf-8-sig"))


def test_the_tests_job_runs_its_8_legs_in_parallel_and_takes_no_test_out(workflow):
    assert problems(workflow) == []


def _with_run(workflow: dict, edit) -> dict:
    changed = copy.deepcopy(workflow)
    step = next(s for s in changed["jobs"]["tests"]["steps"] if "python -m pytest" in str(s.get("run") or ""))
    step["run"] = edit(step["run"])
    return changed


@pytest.mark.parametrize("edit, needle", [
    (lambda run: run.replace("-n 4 ", ""), "4 workers"),
    (lambda run: run.replace("--dist loadfile", "--dist load"), "by file"),
    (lambda run: run.replace(" --max-worker-restart 0", ""), "dead worker"),
    (lambda run: run.replace("-rs", "-rs -k not_this"), "`-k`"),
    (lambda run: run.replace("-rs", "-rs -x"), "`-x`"),
    (lambda run: run.replace("-rs", "-rs --deselect tests/test_x.py"), "`--deselect`"),
    (lambda run: run.replace("-rs", "-rs -p no:xdist"), "turns xdist off"),
    (lambda run: run.replace("--junitxml", "--junit-prefix"), "no junit"),
    (lambda run: run.replace("-rs", "-q"), "why a test skipped"),
], ids=["no-n", "dist-load", "restart", "k", "x", "deselect", "no-xdist", "no-junit", "no-rs"])
def test_a_speed_up_that_takes_something_out_of_the_run_is_found(workflow, edit, needle):
    assert any(needle in line for line in problems(_with_run(workflow, edit))), needle


def test_a_leg_taken_out_of_the_matrix_is_found(workflow):
    changed = copy.deepcopy(workflow)
    changed["jobs"]["tests"]["strategy"]["matrix"]["python"] = ["3.12"]
    assert any("Pythons" in line for line in problems(changed))


TWINS = ("default-selection-stays-inside", "default-selection-stays-inside-windows")


def twin_problems(workflow: dict) -> list[str]:
    """What is wrong with the pytest step of the two default-selection jobs, one line each (their guards are held by the file named above)."""
    found: list[str] = []
    for name in TWINS:
        steps = ((workflow.get("jobs") or {}).get(name) or {}).get("steps") or []
        runs = [s for s in steps if "python -m pytest" in str(s.get("run") or "")]
        if len(runs) != 1:
            found.append("%s: %d steps run `python -m pytest`, one is expected" % (name, len(runs)))
            continue
        options = _options(runs[0]["run"]) or []
        if _value(options, "-n") != "4":
            found.append("%s: the default selection does not run on 4 workers (`-n 4`)" % name)
        if _value(options, "--dist") != "loadfile":
            found.append("%s: the default selection is not distributed by file (`--dist loadfile`)" % name)
        if _value(options, "--max-worker-restart") != "0":
            found.append("%s: the default selection may replace a dead worker (`--max-worker-restart 0` is missing): a hung test would not end the run" % name)
        for flag in SELECTS_LESS:
            if flag in options or any(t.startswith(flag + "=") for t in options):
                found.append("%s: the default selection runs with `%s`, which takes tests out of the run or stops it early" % (name, flag))
        if "no:xdist" in options:
            found.append("%s: the default selection turns xdist off" % name)
        if "invisible_core.testing.stack_watchdog" not in options or _value(options, "--timeout") is None:
            found.append("%s: the stack watchdog or the per-test limit is gone" % name)
    return found


def test_the_two_default_selection_jobs_run_in_parallel_and_keep_their_guards(workflow):
    assert twin_problems(workflow) == []


@pytest.mark.parametrize("name", TWINS)
@pytest.mark.parametrize("edit, needle", [
    (lambda run: run.replace("-n 4 ", ""), "4 workers"),
    (lambda run: run.replace("--dist loadfile", "--dist load"), "by file"),
    (lambda run: run.replace(" --max-worker-restart 0", ""), "dead worker"),
    (lambda run: run.replace("-rs", "-rs -k not_this"), "`-k`"),
    (lambda run: run.replace("-rs", "-rs -p no:xdist"), "turns xdist off"),
    (lambda run: run.replace("--timeout=900", ""), "per-test limit"),
], ids=["no-n", "dist-load", "restart", "k", "no-xdist", "no-timeout"])
def test_a_default_selection_that_loses_a_test_or_a_guard_is_found(workflow, name, edit, needle):
    changed = copy.deepcopy(workflow)
    step = next(s for s in changed["jobs"][name]["steps"] if "python -m pytest" in str(s.get("run") or ""))
    step["run"] = edit(step["run"])
    assert any(needle in line for line in twin_problems(changed)), needle


def _runs_tests_like(run: str) -> list[str]:
    """The options of `python -m pytest` on `run` that decide which tests run and how they are spread, the reporting ones left out."""
    kept, skip = [], False
    for token in _options(run) or []:
        if skip:
            skip = False
        elif token in REPORTING or token.startswith(tuple(f + "=" for f in REPORTING)):
            skip = token in ("-o", "--junitxml")
        else:
            kept.append(token)
    return kept


def test_the_publication_runs_the_suite_as_the_rounds_do():
    def step_of(workflow: Path, job: str) -> str:
        steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"][job]["steps"]
        runs = [s["run"] for s in steps if "python -m pytest" in str(s.get("run") or "")]
        assert len(runs) == 1, "%s, job %s: %d steps run `python -m pytest`, one is expected" % (workflow.name, job, len(runs))
        return runs[0]

    rounds, publication = _runs_tests_like(step_of(CI, "tests")), _runs_tests_like(step_of(PUBLISH, "gate"))
    assert publication == rounds, "publish.yml runs the suite with %r, the rounds with %r" % (publication, rounds)

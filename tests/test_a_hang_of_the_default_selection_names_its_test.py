"""A test that hangs in the default selection leaves its name and its stack, and turns the run red: the two jobs that run it with nothing outside the process.

The case (core #423, run 50347459907): the Windows job of the default selection ran 34 minutes inside its one pytest step and reached the 30-minute limit of
the job. GitHub cancelled the job, and the log of the step was lost: under `-q` a line reaches the log only when it is full, the step had no limit of its own
(so the job limit was the first to fire), and nothing wrote where the running test was. Nothing named the test.

The rule it enforces: "a hung test leaves its name and its stack, and the run turns red" (.claude/rules/test.md). For each of the two twin jobs
(`default-selection-stays-inside` on Linux and `default-selection-stays-inside-windows`) this file reads ci.yml with a YAML parser and the pytest command with
`shlex`, and asks for every piece of that guard, each one a line of the report:

  - `-v`, so the log has one line per test (under xdist, `-n 4`, a line comes when a test ends, from any of 4 workers, so the last line no longer names the
    running test: the name of a hung test comes from the stack watchdog's dump, which goes to the real stderr of its worker, and from xdist's "worker crashed"
    line, and `--max-worker-restart 0` (tests/test_the_unit_suite_runs_in_parallel.py) ends the run red when the per-test guard kills the worker);
  - the stack watchdog of this repository (`-p invisible_core.testing.stack_watchdog -o stack_watchdog_after=N`, N above 0), which writes the stack of every
    thread of a test still running after N seconds;
  - a per-test limit (`--timeout=N --timeout-method=thread`, pytest-timeout), above the watchdog's N, so the stacks are written before the guard ends the run;
  - a limit on the step in minutes, above the per-test limit, so the guard fires before the step is cut;
  - a limit on the job in minutes, above the step's, so that even when the step runs out the job ends normally and keeps its log;
  - the report written to `deprived-report.txt` and kept by a later upload step that always runs.

The two jobs are twins: the same options, the same limits.

Known-bad inputs, each a small change of a whole instrument in a synthetic workflow text: the quiet flag, no watchdog, a watchdog after 0 seconds, no per-test
limit, the signal method, a watchdog not below the guard, no step limit, a step limit not above the guard, a job limit equal to the step's, an upload step that
does not always run, a Windows twin with another option. The green case is the whole instrument, and the state of ci.yml.

Run by: .github/workflows/ci.yml, job `tests` (every leg, Linux and Windows): `python -m pytest -q -rs` collects tests/.
"""
from __future__ import annotations

import math
import shlex
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
TWINS = ("default-selection-stays-inside", "default-selection-stays-inside-windows")
WATCHDOG = "invisible_core.testing.stack_watchdog"
REPORT = "deprived-report.txt"
RULE = '"a hung test leaves its name and its stack, and the run turns red" (.claude/rules/test.md)'


def _number(value) -> float | None:
    """A finite number from a YAML scalar or a command-line value; None for anything else (a missing key, text, an expression, a boolean)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(str(value))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _options(run: str) -> list[str] | None:
    """The tokens after `python -m pytest` on its line, cut at the first pipe, redirection or `&`; None when no line of `run` holds the command."""
    for line in str(run).splitlines():
        if "python -m pytest" not in line:
            continue
        tail = line.split("python -m pytest", 1)[1]
        try:
            tokens = shlex.split(tail)
        except ValueError:
            tokens = tail.split()
        cut = next((i for i, t in enumerate(tokens) if t.startswith(("|", ">", "2>", "&"))), len(tokens))
        return tokens[:cut]
    return None


def _read(options: list[str]) -> dict:
    """What the options say: the verbosity, the plugins, the ini values, the per-test limit and its method (both as the raw text, or None)."""
    verbosity, plugins, ini, per_test, method = 0, [], {}, None, None
    i = 0
    while i < len(options):
        token = options[i]
        following = options[i + 1] if i + 1 < len(options) else None
        if token.startswith("-") and not token.startswith("--") and len(token) > 1 and set(token[1:]) == {"v"}:
            verbosity += len(token) - 1
        elif token.startswith("-") and not token.startswith("--") and len(token) > 1 and set(token[1:]) == {"q"}:
            verbosity -= len(token) - 1
        elif token == "--verbose":
            verbosity += 1
        elif token == "--quiet":
            verbosity -= 1
        elif token == "-p" and following is not None:
            plugins.append(following)
            i += 1
        elif token.startswith("-p") and not token.startswith("--") and len(token) > 2:
            plugins.append(token[2:])
        elif token in ("-o", "--override-ini") and following is not None:
            key, _, value = following.partition("=")
            ini[key] = value
            i += 1
        elif token.startswith("--override-ini="):
            key, _, value = token.split("=", 1)[1].partition("=")
            ini[key] = value
        elif token == "--timeout" and following is not None:
            per_test = following
            i += 1
        elif token.startswith("--timeout="):
            per_test = token.split("=", 1)[1]
        elif token == "--timeout-method" and following is not None:
            method = following
            i += 1
        elif token.startswith("--timeout-method="):
            method = token.split("=", 1)[1]
        i += 1
    return {"verbosity": verbosity, "plugins": plugins, "ini": ini, "per_test": per_test, "method": method}


def _line(where: str, what: str, how: str) -> str:
    return "%s: %s. Fix: %s. Rule: %s" % (where, what, how, RULE)


def _job_problems(name: str, job) -> tuple[list[str], dict | None]:
    """The problems of one twin job, and what it says (options, step minutes, job minutes) for the comparison of the twins; None when the job has no one pytest step."""
    where = "ci.yml job `%s`" % name
    if not isinstance(job, dict):
        return [_line(where, "the job is missing", "keep the job in ci.yml")], None
    steps = [s for s in (job.get("steps") or []) if isinstance(s, dict)]
    runs = [i for i, s in enumerate(steps) if "python -m pytest" in str(s.get("run") or "")]
    if len(runs) != 1:
        return [_line(where, "%d steps run `python -m pytest`, one is expected" % len(runs), "run the default selection in one step")], None
    at = runs[0]
    step = steps[at]
    run = str(step.get("run") or "")
    options = _options(run) or []
    seen = _read(options)
    found = []

    if seen["verbosity"] <= 0:
        found.append(_line(where, "pytest prints no line per test, so the last line of a hung log names no test", "pass `-v`, not `-q`"))

    after = _number(seen["ini"].get("stack_watchdog_after"))
    if WATCHDOG not in seen["plugins"]:
        found.append(_line(where, "the run does not load the stack watchdog", "pass `-p %s`" % WATCHDOG))
    if after is None or after <= 0:
        found.append(_line(where, "stack_watchdog_after is missing, not a number or not above 0, so no stack is written", "pass `-o stack_watchdog_after=300`"))

    per_test = _number(seen["per_test"])
    if per_test is None or per_test <= 0:
        found.append(_line(where, "the per-test limit (--timeout) is missing, not a number or not above 0, so a hung test is never ended", "pass `--timeout=900`"))
    if seen["method"] != "thread":
        found.append(_line(where, "--timeout-method is not thread, and a hung test may never reach the bytecode boundary a signal handler needs", "pass `--timeout-method=thread`"))
    if after is not None and per_test is not None and after > 0 and per_test > 0 and after >= per_test:
        found.append(_line(where, "stack_watchdog_after is not below the per-test limit, so the guard can end the run before the stacks are written",
                           "set stack_watchdog_after below --timeout"))

    step_minutes = _number(step.get("timeout-minutes"))
    if step_minutes is None:
        found.append(_line(where, "the step has no timeout-minutes, so the limit of the job is the first to fire and the log is lost", "add `timeout-minutes: 40` to the step"))
    elif per_test is not None and step_minutes * 60 <= per_test:
        found.append(_line(where, "the step limit (timeout-minutes * 60 s) is not above the per-test limit, so the step is cut before the guard fires",
                           "raise the step's timeout-minutes above the per-test limit plus the whole selection"))

    job_minutes = _number(job.get("timeout-minutes"))
    if job_minutes is None:
        found.append(_line(where, "the job has no timeout-minutes", "add `timeout-minutes: 50` to the job"))
    elif step_minutes is not None and job_minutes <= step_minutes:
        found.append(_line(where, "the job limit is not above the step limit, so the job is cancelled with no log when the step runs out",
                           "raise the job's timeout-minutes above the step's"))

    if REPORT not in run:
        found.append(_line(where, "the pytest step does not write the report to %s" % REPORT, "pipe the output of pytest, stderr included, to `%s`" % REPORT))
    kept = any(
        str(later.get("uses") or "").startswith("actions/upload-artifact@")
        and "always()" in str(later.get("if") or "")
        and isinstance(later.get("with"), dict)
        and later["with"].get("path") == REPORT
        for later in steps[at + 1:]
    )
    if not kept:
        found.append(_line(where, "no upload step that always runs keeps %s" % REPORT, "add an `actions/upload-artifact` step with `if: always()` and `path: %s` after the pytest step" % REPORT))

    return found, {"options": options, "step": step_minutes, "job": job_minutes}


def problems(workflow_text: str) -> list[str]:
    """Every piece the two twin jobs of the default selection lack to name a hung test and keep their log; empty when the guard is whole. Never raises on a workflow that lacks a piece."""
    loaded = yaml.safe_load(workflow_text)
    jobs = (loaded.get("jobs") if isinstance(loaded, dict) else None) or {}
    if not isinstance(jobs, dict):
        jobs = {}
    found, said = [], {}
    for name in TWINS:
        more, said[name] = _job_problems(name, jobs.get(name))
        found += more
    first, second = (said[name] for name in TWINS)
    if first is not None and second is not None:
        for key, label in (("options", "pytest options"), ("step", "step timeout-minutes"), ("job", "job timeout-minutes")):
            if first[key] != second[key]:
                found.append(_line("ci.yml jobs `%s` and `%s`" % TWINS, "the two jobs differ in their %s (%s against %s)" % (label, first[key], second[key]),
                                   "keep the twins the same"))
    return found


def test_both_default_selection_jobs_name_a_hung_test_and_keep_their_log():
    found = problems(CI.read_text(encoding="utf-8"))
    assert found == [], "\n" + "\n".join(found)


# ----------------------------------------------------------------------------------------------------------------------- known-bad inputs

_COMMAND = "python -m pytest -v -rs -p invisible_core.testing.stack_watchdog -o stack_watchdog_after=300 --timeout=900 --timeout-method=thread"

_WORKFLOW = """\
jobs:
  default-selection-stays-inside:
    runs-on: ubuntu-24.04
    timeout-minutes: 50
    steps:
      - uses: actions/checkout@v4
      - name: the default selection, with nothing outside this process
        timeout-minutes: 40
        run: |
          set -o pipefail
          sudo unshare --net -- bash -c '
            exec env -u DISPLAY
              LINUX_COMMAND
          ' _ "$USER" 2>&1 | tee deprived-report.txt
      - name: keep the report of the default selection
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: default-selection-report-linux
          path: deprived-report.txt
  default-selection-stays-inside-windows:
    runs-on: windows-2025
    timeout-minutes: 50
    steps:
      - uses: actions/checkout@v4
      - name: the default selection, with nothing outside this process
        timeout-minutes: 40
        run: |
          WINDOWS_COMMAND 2>&1 | Tee-Object -FilePath deprived-report.txt
      - name: keep the report of the default selection
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: default-selection-report-windows
          path: deprived-report.txt
"""


def _whole() -> str:
    return _WORKFLOW.replace("LINUX_COMMAND", _COMMAND).replace("WINDOWS_COMMAND", _COMMAND)


def test_a_whole_instrument_is_green():
    assert problems(_whole()) == []


@pytest.mark.parametrize(
    "mutate, needle",
    [
        (lambda t: t.replace(" -v -rs", " -q -rs"), "no line per test"),
        (lambda t: t.replace(" -p invisible_core.testing.stack_watchdog", ""), "does not load the stack watchdog"),
        (lambda t: t.replace("stack_watchdog_after=300", "stack_watchdog_after=0"), "stack_watchdog_after is missing"),
        (lambda t: t.replace(" --timeout=900", ""), "per-test limit (--timeout) is missing"),
        (lambda t: t.replace("--timeout-method=thread", "--timeout-method=signal"), "--timeout-method is not thread"),
        (lambda t: t.replace("stack_watchdog_after=300", "stack_watchdog_after=900"), "not below the per-test limit"),
        (lambda t: t.replace("        timeout-minutes: 40\n", ""), "the step has no timeout-minutes"),
        (lambda t: t.replace("        timeout-minutes: 40\n", "        timeout-minutes: 10\n"), "step limit"),
        (lambda t: t.replace("    timeout-minutes: 50\n", "    timeout-minutes: 40\n"), "job limit is not above the step limit"),
        (lambda t: t.replace("    timeout-minutes: 50\n", ""), "the job has no timeout-minutes"),
        (lambda t: t.replace("        if: always()\n", ""), "no upload step that always runs"),
        (lambda t: t.replace(" 2>&1 | Tee-Object -FilePath deprived-report.txt", " 2>&1"), "does not write the report"),
        (lambda t: t.replace("--timeout=900 --timeout-method=thread 2>&1", "--timeout=901 --timeout-method=thread 2>&1"), "the two jobs differ"),
    ],
)
def test_each_missing_piece_is_red(mutate, needle):
    text = _whole()
    changed = mutate(text)
    assert changed != text, "the change did not touch the synthetic workflow"
    found = problems(changed)
    assert any(needle in line for line in found), "no problem names %r: %r" % (needle, found)


def test_a_workflow_that_lacks_the_jobs_is_red_and_never_raises():
    for text in ("", "jobs:", "jobs: []", "not: a workflow", "jobs:\n  default-selection-stays-inside: 3\n  default-selection-stays-inside-windows:\n"):
        found = problems(text)
        assert found and all(RULE in line for line in found), (text, found)

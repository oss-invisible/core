"""CI lints with exactly the rules this repository chose, and the pre-push lints nothing.

A test file with F811 (an argument named like an imported fixture) once passed
pytest and turned the CI job red under ruff, which looks at what pytest
does not. The rule now (the pre-push runs no test and no lint; the suite and
ruff run on GitHub): ruff runs in the short check, `.github/workflows/short.yml`,
job `short`, the first job of every round; the rules CI refuses on live in that
workflow alone, and `[tool.invisible.hooks]` declares no `lint`. This file holds
both halves: CI's step is the one `ruff check` of the workflow with
`--select F821,F811,F601`, and the hook declares no lint, so no second copy of
the rule list can drift from the workflow.

The language gate lives in the same place, so the same file holds it: the pre-push
does not run `python -m invisible_core.english`, the step "the repository is
English" of the job `short` does, and nothing but this file would notice if that
step were removed. It is held as a step that exists, cannot be skipped by a
condition that never holds, cannot fail without failing the job, and is behind
`gate`: ci.yml calls the short check as the job `short` and its `gate` needs it.
"""
from __future__ import annotations

import pathlib
import re
import shlex
import tomllib

import pytest
import yaml

pytestmark = pytest.mark.unit

_REPO = pathlib.Path(__file__).resolve().parents[1]
_WORKFLOW = _REPO / ".github" / "workflows" / "short.yml"
#: The workflow whose `gate` requires the short check.
_CALLER = _REPO / ".github" / "workflows" / "ci.yml"

#: What the CI step spells after `--select <rules>`: no cache, concise output, the
#: whole tree.
_THE_REST = ["--no-cache", "--output-format", "concise", "."]


def _ci_commands() -> list[list[str]]:
    text = _WORKFLOW.read_text(encoding="utf-8")
    return [shlex.split(m.group(0)) for m in
            re.finditer(r"python -m ruff check [^\r\n]*", text)]


#: What CI refuses on. The source of this string is the workflow step itself, never
#: the hook's block (the hook declares no lint any more).
_CI_RULES = "F821,F811,F601"


def test_the_ci_job_lints_exactly_the_rules_this_repository_chose():
    if not _WORKFLOW.is_file():
        pytest.skip("an installed copy has no workflow")
    commands = _ci_commands()
    assert len(commands) == 1, (
        f"expected exactly one `ruff check` step in short.yml, found "
        f"{len(commands)}: the lint rules of CI would be read from the wrong one")
    cmd = commands[0]
    select = cmd[cmd.index("--select") + 1]
    # The rule: the pre-push runs no lint, the ruff step of the short check is where it runs,
    # so the rule list is asserted against the workflow, no longer against the hook's block.
    assert select == _CI_RULES, (
        f"short.yml selects {select!r}, not {_CI_RULES!r}: the lint CI refuses on changed")
    rest = cmd[cmd.index("--select") + 2:]
    assert rest == _THE_REST, (
        f"short.yml runs ruff with {rest} after --select, not {_THE_REST}")


def test_the_pre_push_hook_of_this_repository_declares_no_lint():
    data = tomllib.loads((_REPO / "pyproject.toml").read_text(encoding="utf-8"))
    declared = data["tool"]["invisible"]["hooks"].get("lint", False)
    # The rule: the pre-push runs no test and no lint (ruff runs in the CI short check).
    assert declared in (False, "", []), (
        f"[tool.invisible.hooks] declares lint = {declared!r}: the pre-push would run "
        f"ruff on the machine that pushes, while the CI short check already runs it")
    from invisible_core import hooks
    assert "lint" not in hooks.hook_config(_REPO), (
        "the hook configuration of this repository resolves to a lint gate")


# --------------------------------------------------------------- the language gate

#: The command of the step "the repository is English" in the `tests` job.
_ENGLISH_RUN = ["python", "-m", "invisible_core.english", "--root", "."]
#: One clause of the `if` of that step: `matrix.<axis> == '<value>'`, clauses joined by `&&`.
_CLAUSE = r"matrix\.(\w+)\s*==\s*'([^']*)'"


def english_gate_problems(short_text: str, caller_text: str) -> list[str]:
    """What is wrong with the language gate in these texts of short.yml and ci.yml (empty: nothing)."""
    jobs = yaml.safe_load(short_text).get("jobs") or {}
    job = jobs.get("short") or {}
    steps = [s for s in job.get("steps") or []
             if isinstance(s.get("run"), str) and s["run"].split() == _ENGLISH_RUN]
    if len(steps) != 1:
        return [f"the `short` job has {len(steps)} steps that run `{' '.join(_ENGLISH_RUN)}`, "
                f"not one: the pre-push does not run the language gate, so nothing runs it"]
    step, out = steps[0], []
    matrix = (job.get("strategy") or {}).get("matrix") or {}
    condition = step.get("if")
    if condition is not None:
        text = str(condition).strip()
        clauses = [c.strip() for c in text.split("&&")]
        if not all(re.fullmatch(_CLAUSE, c) for c in clauses):
            out.append(f"the `if` of the step is {text!r}: only `matrix.<axis> == '<value>'` "
                       f"clauses joined by `&&` can be checked against the matrix")
        else:
            leg = {m[0]: m[1] for m in (re.fullmatch(_CLAUSE, c).groups() for c in clauses)}
            for axis, value in leg.items():
                if value not in [str(v) for v in matrix.get(axis) or []]:
                    out.append(f"the `if` of the step names {axis} {value!r}, which the matrix of "
                               f"the job does not have: the step would never run")
            for excluded in matrix.get("exclude") or []:
                if all(str(excluded.get(a)) == v for a, v in leg.items()):
                    out.append(f"the matrix excludes the leg {leg}: the step would never run")
    for where, holder in (("step", step), ("job", job)):
        if holder.get("continue-on-error") not in (None, False):
            out.append(f"the {where} has continue-on-error: the language gate could fail "
                       f"without failing the job")
    callers = yaml.safe_load(caller_text).get("jobs") or {}
    if (callers.get("short") or {}).get("uses") != "./.github/workflows/short.yml":
        out.append("the job `short` of ci.yml does not call short.yml: the round runs no language gate")
    if "short" not in (callers.get("gate") or {}).get("needs", []):
        out.append("the job `short` is not in the `needs` of `gate`: its verdict (the language "
                   "gate with it) is not the one required")
    return out


def test_the_ci_job_runs_the_language_gate_on_a_leg_that_exists_behind_the_gate():
    if not _WORKFLOW.is_file():
        pytest.skip("an installed copy has no workflow")
    problems = english_gate_problems(_WORKFLOW.read_text(encoding="utf-8"), _CALLER.read_text(encoding="utf-8"))
    # The rule: the pre-push runs no language gate; this step of the short check is where it runs.
    assert not problems, "the short check no longer holds the language gate:\n  " + "\n  ".join(problems)


_STEP_RUN = "        run: python -m invisible_core.english --root .\n"


@pytest.mark.parametrize("where, old, new, what", [
    ("short", None, None, "the step is removed"),
    ("short", "python -m invisible_core.english --root .", "python -m invisible_core.release --root .",
     "the module is another"),
    ("short", "python -m invisible_core.english --root .", "python -m invisible_core.english --root docs",
     "the root is not the repository"),
    ("short", _STEP_RUN, "        if: matrix.python == '3.9'\n" + _STEP_RUN,
     "the `if` names a matrix the job does not have"),
    ("short", _STEP_RUN, "        if: github.ref == 'refs/heads/main'\n" + _STEP_RUN,
     "the step runs on main only"),
    ("short", _STEP_RUN, "        continue-on-error: true\n" + _STEP_RUN,
     "the step may fail without failing the job"),
    ("caller", ", short]", "]", "the short check is not behind `gate`"),
    ("caller", "uses: ./.github/workflows/short.yml", "uses: ./.github/workflows/noreply-identity.yml",
     "the round calls another workflow as `short`"),
])
def test_the_language_gate_check_is_red_on_each_way_to_lose_the_gate(where, old, new, what):
    if not _WORKFLOW.is_file():
        pytest.skip("no workflow")
    texts = {"short": _WORKFLOW.read_text(encoding="utf-8"), "caller": _CALLER.read_text(encoding="utf-8")}
    text = texts[where]
    if old is None:
        # remove the whole step: its name and its `run` (two lines)
        step = re.search(r"      - name: the repository is English\n        .*\n", text)
        assert step, "the step moved: this case must follow it"
        broken = text.replace(step.group(0), "", 1)
    else:
        assert text.count(old) == 1, f"the workflow no longer holds the text this case breaks ({what})"
        broken = text.replace(old, new, 1)
    assert broken != text
    texts[where] = broken
    assert english_gate_problems(texts["short"], texts["caller"]), f"the check stays green when {what}"

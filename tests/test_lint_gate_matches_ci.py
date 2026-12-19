"""CI lints with exactly the rules this repository chose, and the pre-push lints nothing.

A test file with F811 (an argument named like an imported fixture) once passed
pytest and turned the CI `tests` job red under ruff, which looks at what pytest
does not. The rule now (the pre-push runs no test and no lint; the suite and
ruff run on GitHub, `.github/workflows/ci.yml`, job `tests`): the rules CI
refuses on live in the workflow alone, and `[tool.invisible.hooks]` declares no
`lint`. This file holds both halves: CI's step is the one `ruff check` of the
job with `--select F821,F811,F601`, and the hook declares no lint, so no second
copy of the rule list can drift from the workflow.
"""
from __future__ import annotations

import pathlib
import re
import shlex
import tomllib

import pytest

pytestmark = pytest.mark.unit

_REPO = pathlib.Path(__file__).resolve().parents[1]
_WORKFLOW = _REPO / ".github" / "workflows" / "ci.yml"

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
        f"expected exactly one `ruff check` step in ci.yml, found "
        f"{len(commands)}: the lint rules of CI would be read from the wrong one")
    cmd = commands[0]
    select = cmd[cmd.index("--select") + 1]
    # The rule: the pre-push runs no lint, the ruff step of the CI `tests` job is where it runs,
    # so the rule list is asserted against the workflow, no longer against the hook's block.
    assert select == _CI_RULES, (
        f"ci.yml selects {select!r}, not {_CI_RULES!r}: the lint CI refuses on changed")
    rest = cmd[cmd.index("--select") + 2:]
    assert rest == _THE_REST, (
        f"ci.yml runs ruff with {rest} after --select, not {_THE_REST}")


def test_the_pre_push_hook_of_this_repository_declares_no_lint():
    data = tomllib.loads((_REPO / "pyproject.toml").read_text(encoding="utf-8"))
    declared = data["tool"]["invisible"]["hooks"].get("lint", False)
    # The rule: the pre-push runs no test and no lint (ruff runs in the CI `tests` job).
    assert declared in (False, "", []), (
        f"[tool.invisible.hooks] declares lint = {declared!r}: the pre-push would run "
        f"ruff on the machine that pushes, while the CI `tests` job already runs it")
    from invisible_core import hooks
    assert "lint" not in hooks.hook_config(_REPO), (
        "the hook configuration of this repository resolves to a lint gate")

"""The pre-push hook of THIS repository runs no test and no lint on an ordinary push.

The rule: the pre-push runs no test and no lint; the suite and ruff run on GitHub
(`.github/workflows/ci.yml`, job `tests`: pytest, and the ruff step with
`--select F821,F811,F601`). The hook keeps only the name scan, the disclosure scan and
the identity check (`src/invisible_core/hooks.py`). The language gate runs in
`.github/workflows/ci.yml`, job `tests`, step "the repository is English" (held there by
`tests/test_lint_gate_matches_ci.py`). The release-tag gate runs in
`.github/workflows/publish.yml`, job `gate`, step "version gate"
(`python -m invisible_core.release check --verify-index`), on the tag. The keys `english`
and `release_tags` of `[tool.invisible.hooks]` in pyproject.toml are retired and stay off.

The policy is driven in-process on this repository's own root, with a recording
runner in place of a subprocess, the way `assert_pre_push_policy_is_wired` drives it
(same stand-ins for the name, disclosure and pin scripts). What it records is what a
push would have started on the machine that pushes.

Known-bad: `pytest = true` or `lint = "F821,F811,F601"` in `[tool.invisible.hooks]` of
pyproject.toml. The recorded commands then hold `-m pytest` and `-m ruff`.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from invisible_core import hooks

pytestmark = pytest.mark.unit

_REPO = Path(__file__).resolve().parents[1]


def test_an_ordinary_branch_push_runs_neither_pytest_nor_ruff():
    calls: list[list[str]] = []

    def record(cmd, cwd):
        calls.append([str(c) for c in cmd])
        return 0

    stand_in = Path(tempfile.mkdtemp(prefix="pin-stand-in-")) / "sync_core_pin.py"
    stand_in.write_text("", encoding="utf-8")
    stand_in.with_name("test_sync_core_pin.py").write_text("", encoding="utf-8")
    env = {"INVISIBLE_PIN_CHECK": str(stand_in), "INVISIBLE_NAME_CHECK": "skip",
           "INVISIBLE_DISCLOSURE_CHECK": "skip"}

    code = hooks.main(root=_REPO, run=record, env=env, python="PY",
                      push_refs="refs/heads/main NEW refs/heads/main OLD\n")

    assert code == 0, "the hook refused an ordinary branch push of this repository"
    started = [c for c in calls if any(part in ("pytest", "ruff") for part in c)]
    assert not started, (
        f"the pre-push of this repository started {started!r} on the machine that "
        f"pushes. The suite and ruff run on GitHub (ci.yml, job `tests`); "
        f"[tool.invisible.hooks] in pyproject.toml declares `pytest = false` and "
        f"`lint = false`.")

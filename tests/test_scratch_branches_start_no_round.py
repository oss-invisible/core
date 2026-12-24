"""A branch that is never merged (probe/**, proof/**, study/**, caccia/**, tmp/**, retail/**, e78/**) starts no round on
its pushes, and no pull request from one goes without a round."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
SCRATCH = ("probe", "proof", "study", "caccia", "tmp", "retail", "e78")


def _text(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def ignored_branches(text: str) -> list[str]:
    found = re.search(r"^  push:\n(?:    #.*\n)*    branches-ignore: \[(.*)\]$", text, re.MULTILINE)
    return [x.strip().strip("'\"") for x in found.group(1).split(",")] if found else []


def test_branch_round_ignores_the_scratch_branches_and_no_real_branch():
    assert ignored_branches(_text("branch.yml")) == [
        "main", "gh-readonly-queue/**", "release/**", *[f"{p}/**" for p in SCRATCH]]


def test_a_pull_request_from_a_scratch_branch_has_its_own_round_whatever_its_base():
    # nothing under ci.yml's `pull_request`: no branch filter
    assert re.search(r"^  pull_request:\n(?=  \S)", _text("ci.yml"), re.MULTILINE)

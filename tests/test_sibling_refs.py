"""The job `sibling-repos` of ci.yml: which branch of each sibling repository it checks out.

The tests that read the wrapper, the two clients and the MCP server beside this
repository run in that job. The branch is decided in one place,
`scripts/sibling_refs.py`, from one file, `ci/sibling-lines`.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import sibling_refs  # noqa: E402

SIBLINGS = ("invisible_playwright", "invisible_selenium", "invisible_puppeteer", "playwright_mcp")
LINE = "".join(f"{name} line/{name}\n" for name in SIBLINGS)


def _file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "sibling-lines"
    path.write_text("# comment\n\n" + text, encoding="utf-8")
    return path


@pytest.mark.parametrize("event,ref", [
    ("pull_request", "refs/pull/1/merge"),
    ("merge_group", "refs/heads/gh-readonly-queue/main/pr-1"),
    ("push", "refs/heads/engine/firefox-80"),
])
def test_a_round_of_a_line_reads_the_branches_of_the_file(tmp_path, event, ref):
    got = sibling_refs.choose(event, ref, _file(tmp_path, LINE))
    assert got == {name: f"line/{name}" for name in SIBLINGS}


def test_a_push_to_main_reads_the_mains_whatever_the_file_says(tmp_path):
    got = sibling_refs.choose("push", "refs/heads/main", _file(tmp_path, LINE))
    assert got == dict.fromkeys(SIBLINGS, "main")


def test_without_the_file_every_sibling_is_on_its_main(tmp_path):
    got = sibling_refs.choose("pull_request", "refs/pull/1/merge", tmp_path / "sibling-lines")
    assert got == dict.fromkeys(SIBLINGS, "main")


@pytest.mark.parametrize("text", [
    "",
    LINE.replace("playwright_mcp line/playwright_mcp\n", ""),
    LINE + "invisible_other main\n",
    LINE + "invisible_playwright main\n",
    LINE.replace("line/invisible_selenium", "-x"),
    LINE.replace("line/invisible_selenium", "a b"),
    LINE.replace(" line/invisible_selenium", ""),
])
def test_a_file_that_does_not_name_each_sibling_once_is_refused(tmp_path, text):
    with pytest.raises(sibling_refs.SiblingLinesError):
        sibling_refs.choose("pull_request", "refs/pull/1/merge", _file(tmp_path, text))


def test_the_file_of_the_tree_is_readable():
    path = ROOT / "ci" / "sibling-lines"
    if path.is_file():
        sibling_refs.read(path)


def _workflow() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]


def test_the_job_checks_out_every_sibling_at_the_branch_the_script_chose():
    steps = _workflow()["sibling-repos"]["steps"]
    checked_out = {}
    for step in steps:
        given = step.get("with") or {}
        if "repository" in given:
            checked_out[given["path"]] = given["ref"]
    # The wrapper is checked out where the other jobs put it, installed there, and moved beside the core.
    where = {name: "wrapper" if name == "invisible_playwright" else "line/repos/" + name for name in SIBLINGS}
    assert checked_out == {where[name]: "${{ steps.refs.outputs.%s }}" % name for name in SIBLINGS}
    assert any("mv wrapper line/repos/invisible_playwright" in str(step.get("run", "")) for step in steps)
    assert any("sibling_refs.py" in str(step.get("run", "")) for step in steps if step.get("id") == "refs")


def test_the_job_runs_on_both_systems_and_the_gate_requires_it():
    jobs = _workflow()
    assert {os.split("-")[0] for os in jobs["sibling-repos"]["strategy"]["matrix"]["os"]} == {"ubuntu", "windows"}
    assert "sibling-repos" in jobs["gate"]["needs"]
    rows = "\n".join(str(step.get("run", "")) for step in jobs["gate"]["steps"])
    assert re.search(r'test "\$\{\{ needs\.sibling-repos\.result \}\}" = "success"', rows)

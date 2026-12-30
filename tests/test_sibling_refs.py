"""The job `sibling-repos` of ci.yml: which branch of each sibling repository it checks out.

The tests that read the wrapper, the two clients and the MCP server beside this
repository run in that job. The branch is decided in one place,
`scripts/sibling_refs.py`, from one file, `ci/sibling-lines`.
"""
from __future__ import annotations

import os
import re
import subprocess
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


def test_the_file_decides_the_branch_of_every_sibling(tmp_path):
    assert sibling_refs.choose(_file(tmp_path, LINE)) == {name: f"line/{name}" for name in SIBLINGS}


def test_without_the_file_every_sibling_is_on_its_main(tmp_path):
    assert sibling_refs.choose(tmp_path / "sibling-lines") == dict.fromkeys(SIBLINGS, "main")


def _git(*args, cwd: Path) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t", "-c", "commit.gpgsign=false",
                    "-c", "core.hooksPath=", *args], cwd=cwd, env=env, check=True, capture_output=True, timeout=60)


def _remotes(tmp_path: Path, monkeypatch, without: str = "") -> None:
    """A repository for each sibling with its `main` and the branch `line/<folder>`, but for ``without``."""
    for folder, name in sibling_refs.REPOS.items():
        repo = tmp_path / "remotes" / name
        repo.mkdir(parents=True)
        _git("init", "-q", "-b", "main", cwd=repo)
        _git("commit", "-q", "--allow-empty", "-m", "c", cwd=repo)
        if folder != without:
            _git("branch", f"line/{folder}", cwd=repo)
    monkeypatch.setattr(sibling_refs, "REMOTE", (tmp_path / "remotes").as_posix() + "/{repo}")


def test_a_file_that_names_branches_that_are_there_is_green(tmp_path, monkeypatch, capsys):
    _remotes(tmp_path, monkeypatch)
    assert sibling_refs.main(["--file", str(_file(tmp_path, LINE))]) == 0
    assert capsys.readouterr().out.splitlines() == [f"{name}=line/{name}" for name in SIBLINGS]


def test_a_branch_that_is_gone_is_red_and_says_to_delete_the_file(tmp_path, monkeypatch, capsys):
    _remotes(tmp_path, monkeypatch, without="invisible_selenium")
    assert sibling_refs.main(["--file", str(_file(tmp_path, LINE))]) == 1
    said = capsys.readouterr()
    assert said.out == ""
    assert "line/invisible_selenium" in said.err and "delete ci/sibling-lines" in said.err
    assert "line/invisible_puppeteer" not in said.err


def test_a_repository_that_cannot_be_asked_is_red_and_does_not_say_to_delete(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sibling_refs, "REMOTE", (tmp_path / "nowhere").as_posix() + "/{repo}")
    assert sibling_refs.main(["--file", str(_file(tmp_path, LINE))]) == 1
    said = capsys.readouterr().err
    assert "cannot ask" in said and "delete ci/sibling-lines" not in said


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
        sibling_refs.choose(_file(tmp_path, text))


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
    # The same command on every event: a push to main reads the file as a pull request does, or the pin of the wrapper is compared
    # with its main, which names an older core until the line is merged there.
    [chooser] = [str(step["run"]) for step in steps if step.get("id") == "refs"]
    assert chooser.startswith("python scripts/sibling_refs.py |")


def test_the_job_runs_on_both_systems_and_the_gate_requires_it():
    jobs = _workflow()
    assert {os.split("-")[0] for os in jobs["sibling-repos"]["strategy"]["matrix"]["os"]} == {"ubuntu", "windows"}
    assert "sibling-repos" in jobs["gate"]["needs"]
    rows = "\n".join(str(step.get("run", "")) for step in jobs["gate"]["steps"])
    assert re.search(r'test "\$\{\{ needs\.sibling-repos\.result \}\}" = "success"', rows)

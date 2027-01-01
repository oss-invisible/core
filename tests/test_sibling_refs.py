"""The job `sibling-repos` of ci.yml: which branch of each sibling repository it checks out, and which of its tests may skip.

The tests that read the wrapper, the two clients and the MCP server beside this
repository run in that job. The branch is decided in one place,
`scripts/sibling_refs.py`, from one file, `ci/sibling-lines`. A test of the
job that skips is red (`scripts/ci_skips.py`), but for the ones
`ci/sibling-skips.json` names.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ci_skips  # noqa: E402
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


# ── a test of the job that skips is red ──────────────────────────────────────

SKIPS = ROOT / "ci" / "sibling-skips.json"
MAY_SKIP = [
    "tests/test_marker_vocabulary.py::test_a_doc_that_names_a_test_function_names_the_file_holding_it",
    "tests/test_marker_vocabulary.py::test_every_open_bug_says_how_to_re_check_it",
    "tests/test_marker_vocabulary.py::test_the_workbench_docs_name_no_test_that_does_not_exist",
    "tests/test_requirement_parser_forks.py::test_the_sync_script_normalises_names_exactly_as_the_package_does",
    "tests/test_seal_real_engines.py::test_stock_firefox_of_the_sealed_base_version_is_refused_on_provenance",
]


def _steps_of_the_run() -> tuple[dict, dict]:
    """(the step that runs the tests of the job, the step that judges its skips)."""
    steps = _workflow()["sibling-repos"]["steps"]
    [run] = [i for i, step in enumerate(steps) if "--junitxml" in str(step.get("run", ""))]
    [judge] = [i for i, step in enumerate(steps) if "ci_skips.py\" judge" in str(step.get("run", ""))]
    assert run < judge
    return steps[run], steps[judge]


def _floor() -> int:
    return int(re.search(r"--min-tests (\d+)", _steps_of_the_run()[1]["run"]).group(1))


def _judged(tmp_path: Path, passed: int, skipped: list[str], os_: str) -> list[str]:
    """What the judge of the job says of a junit with ``passed`` passed tests and the tests ``skipped``."""
    def case(node: str, inside: str = "") -> str:
        file, name = node.split("::")
        return f'<testcase classname="{file[:-3].replace("/", ".")}" name="{name}">{inside}</testcase>'
    cases = [case(f"tests/test_pin.py::test_case_{i}") for i in range(passed)]
    cases += [case(node, '<skipped type="pytest.skip" message="not here"/>') for node in skipped]
    junit = tmp_path / "junit.xml"
    junit.write_text("<testsuites><testsuite>" + "".join(cases) + "</testsuite></testsuites>", encoding="utf-8")
    return ci_skips.judge([str(junit)], str(SKIPS), os_, "3.12", _floor(), root=ROOT)


def test_the_list_of_the_job_names_the_five_tests_that_may_skip():
    assert [row["node"] for row in json.loads(SKIPS.read_text(encoding="utf-8"))] == MAY_SKIP


@pytest.mark.parametrize("os_", ["linux", "windows"])
def test_the_five_skips_are_green_and_one_more_is_red(tmp_path, os_):
    assert _judged(tmp_path, _floor(), MAY_SKIP, os_) == []
    another = "tests/test_hook_policy.py::test_a_test_that_found_a_reason_to_skip"
    [said] = _judged(tmp_path, _floor(), MAY_SKIP + [another], os_)
    assert another in said and "skipped" in said


def test_a_test_that_is_not_collected_is_red(tmp_path):
    [said] = _judged(tmp_path, _floor() - 1, MAY_SKIP, "linux")
    assert "the floor is" in said


def test_the_job_judges_the_junit_of_its_run_with_the_judge_and_the_list_of_main():
    run, judge = _steps_of_the_run()
    assert judge["if"] == "always()" and "continue-on-error" not in judge and "continue-on-error" not in run
    assert judge["working-directory"] == run["working-directory"]
    script = judge["run"]
    assert "git show origin/main:scripts/ci_skips.py" in script and "git show origin/main:ci/sibling-skips.json" in script
    assert '--junit "$RUNNER_TEMP/unit-junit.xml"' in script and '--junitxml="$RUNNER_TEMP/unit-junit.xml"' in run["run"]

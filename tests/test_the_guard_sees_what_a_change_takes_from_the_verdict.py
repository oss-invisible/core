"""The organization's guard is red for every way a change takes something from the verdict (.github/actions/workflow-rules/verdict.py).

Every case is a change that empties a proof while the `gate` it leaves behind would still be green: the guard reads it as data, from a
repository made here, and says which thing is lost. The other cases are ordinary changes, which lose nothing.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ACTION = ROOT / ".github" / "actions" / "workflow-rules"
sys.path.insert(0, str(ACTION))
import verdict  # noqa: E402

pytestmark = pytest.mark.unit

REPO = "oss-invisible/core"
PIN = "a" * 40
CI = """on: [pull_request, merge_group]
permissions:
  contents: read
jobs:
  short-check:
    runs-on: ubuntu-latest
    steps:
      - uses: oss-invisible/core/.github/actions/workflow-rules@PIN
        with:
          short-check: ci.yml:short-check
  tests:
    needs: short-check
    strategy:
      matrix:
        os: [ubuntu-latest, windows-latest]
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@PIN
      - name: the suite
        env:
          STRICT: "1"
        run: |
          python -m pytest
          python scripts/ci_skips.py
      - uses: ./.github/actions/proof
        with:
          level: full
  gate:
    needs: [short-check, tests]
    if: always()
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@PIN
      - name: refuse
        run: |
          echo "tests: ${{ needs.tests.result }}"
          test "${{ needs.tests.result }}" = "success"
          python scripts/gate_check.py
  publish:
    needs: gate
    runs-on: ubuntu-latest
    environment: pypi
    steps:
      - run: twine upload dist/*
""".replace("PIN", PIN)
PROOF = """name: proof
runs:
  using: composite
  steps:
    - shell: bash
      run: python -m proof --all
"""
TEST = "def test_value():\n    assert value() == 1\n    assert other() == 2\n"
FILES = {
    ".github/workflows/ci.yml": CI,
    ".github/actions/proof/action.yml": PROOF,
    "scripts/gate_check.py": "raise SystemExit(0)\n",
    "scripts/ci_skips.py": "raise SystemExit(0)\n",
    "tests/test_value.py": TEST,
    "pyproject.toml": '[tool.pytest.ini_options]\naddopts = "-q"\n',
    "ci/allowed-skips.json": "[]\n",
}


@pytest.fixture(autouse=True)
def alone(monkeypatch):
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", "-c",
                           "commit.gpgsign=false", "-c", "core.autocrlf=false", "-c", f"core.hooksPath={os.devnull}", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def commit(folder: Path, files: dict) -> str:
    for path, text in files.items():
        target = folder / path
        if text is None:
            target.unlink()
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "--allow-empty", "-m", "c")
    return git(folder, "rev-parse", "HEAD")


def judge(tmp_path, capsys, change: dict, base: dict | None = None):
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init", "-q")
    first = commit(folder, {**FILES, **(base or {})})
    commit(folder, change)
    rc = verdict.main(["--root", str(folder), "--base", first, "--head", "HEAD", "--repo", REPO, "--scripts", str(ROOT / "scripts")])
    return rc, capsys.readouterr().out


def ci(old: str, new: str) -> dict:
    assert CI.count(old) >= 1, old
    return {".github/workflows/ci.yml": CI.replace(old, new, 1)}


SUITE = "          python -m pytest\n"
CHECK = '          test "${{ needs.tests.result }}" = "success"\n'
TAKEN = {
    "a job leaves gate": (ci("needs: [short-check, tests]", "needs: [short-check]"), "is no longer behind `gate`"),
    "a job is deleted": (ci(CI[CI.index("  tests:"):CI.index("  gate:")], ""), "tests is gone"),
    "gate is deleted": (ci(CI[CI.index("  gate:"):CI.index("  publish:")], ""), "gate is gone"),
    "a job gets an if": (ci("    needs: short-check\n", "    needs: short-check\n    if: github.actor == 'nobody'\n"), "its `if`"),
    "gate loses always": (ci("    if: always()\n", ""), "its `if`"),
    "a job is ignored": (ci("    needs: short-check\n", "    needs: short-check\n    continue-on-error: true\n"), "continue-on-error"),
    "a step is ignored": (ci("      - name: the suite\n", "      - name: the suite\n        continue-on-error: true\n"), "continue-on-error"),
    "a step is skipped": (ci("      - name: the suite\n", "      - name: the suite\n        if: false\n"), "its `if`"),
    "a step is gone": (ci("      - uses: ./.github/actions/proof\n        with:\n          level: full\n", ""), "is gone or replaced"),
    "a line of a run is gone": (ci(SUITE, ""), "are gone or changed"),
    "a line of a run is changed": (ci(SUITE, "          python -m pytest || true\n"), "are gone or changed"),
    "an exit before the proof": (ci(SUITE, "          exit 0\n" + SUITE), "keep the lines after it from running"),
    "a condition around the proof": (ci(SUITE, "          if false; then\n" + SUITE), "keep the lines after it from running"),
    "a string opened over the proof": (ci(SUITE, "          echo '\n" + SUITE), "keep the lines after it from running"),
    "a variable that changes pytest": (ci('          STRICT: "1"\n', '          STRICT: "1"\n          PYTEST_ADDOPTS: --co\n'), "PYTEST_ADDOPTS"),
    "a variable is gone": (ci('        env:\n          STRICT: "1"\n', ""), "`STRICT` changes or is gone"),
    "a variable written for later steps": (ci(SUITE, SUITE + '          echo "PYTEST_ADDOPTS=--co" >> "$GITHUB_ENV"\n'), "environment of the steps after it"),
    "a new step changes the path": (ci("      - name: the suite\n", "      - run: echo /tmp/fake >> \"$GITHUB_PATH\"\n      - name: the suite\n"), "environment of the steps after it"),
    "a new checkout replaces the code": (ci("      - name: the suite\n", "      - uses: actions/checkout@" + PIN + "\n        with: {ref: main}\n      - name: the suite\n"), "replaces the code"),
    "a checkout of another ref": (ci("      - uses: actions/checkout@" + PIN + "\n      - name: the suite", "      - uses: actions/checkout@" + PIN + "\n        with: {ref: main}\n      - name: the suite"), "the input `ref`"),
    "a leg is gone": (ci("os: [ubuntu-latest, windows-latest]", "os: [ubuntu-latest]"), "legs of its matrix"),
    "a leg is excluded": (ci("os: [ubuntu-latest, windows-latest]\n", "os: [ubuntu-latest, windows-latest]\n        exclude: [{os: windows-latest}]\n"), "legs of its matrix"),
    "a shell that does not stop": (ci("      - name: the suite\n", "      - name: the suite\n        shell: bash {0}\n"), "`shell` changes"),
    "a default shell": (ci("permissions:\n", "defaults: {run: {shell: 'bash {0}'}}\npermissions:\n"), "`defaults` changes"),
    "an input of a judging action": (ci("level: full", "level: none"), "the input `level`"),
    "a proof action is gutted": ({".github/actions/proof/action.yml": PROOF.replace("python -m proof --all", "true")}, "is gone or replaced"),
    "gate drops a test": (ci(CHECK, ""), "the body of `gate` changes"),
    "gate accepts anything": (ci(CHECK, '          test "${{ needs.tests.result }}" = "success" || true\n'), "the body of `gate` changes"),
    "gate gets a step": (ci("      - name: refuse\n", "      - run: 'true'\n      - name: refuse\n"), "the body of `gate` changes"),
    "a second gate": ({".github/workflows/other.yml": "on: [pull_request]\njobs:\n  gate:\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"}, "report a check named `gate`"),
    "a job named gate": ({".github/workflows/other.yml": "on: [pull_request]\njobs:\n  x:\n    name: gate\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"}, "report a check named `gate`"),
    "a job named by an expression": ({".github/workflows/other.yml": "on: [pull_request]\njobs:\n  x:\n    name: ${{ 'gate' }}\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"}, "report a check named `gate`"),
    "a right to write checks": (ci("  contents: read\n", "  contents: read\n  checks: write\n"), "write a check or a status"),
    "publish stops waiting": (ci("    needs: gate\n", ""), "no longer waits for `gate`"),
    "publish runs when red": (ci("    needs: gate\n", "    needs: gate\n    if: always()\n"), "when `gate` is red"),
    "a script of gate": ({"scripts/gate_check.py": "pass\n"}, "which judges"),
    "a judge of the list": ({"scripts/ci_skips.py": "pass\n"}, "which judges"),
    "a conftest at the root": ({"conftest.py": "collect_ignore = ['tests']\n"}, "which judges"),
    "a test loses an assertion": ({"tests/test_value.py": TEST.replace("    assert other() == 2\n", "")}, "a test that exists is weakened"),
    "a test is gone and another checks more": ({"tests/test_value.py": TEST.replace("def test_value", "def check_value") + "\n\ndef test_more():\n    assert other() == 2\n    assert other() == 2\n    assert other() == 2\n"},
                                               "is gone, and no test this change adds has its body"),
    "a test is skipped": ({"tests/test_value.py": "import pytest\n\n\n" + "@pytest.mark.skip\n" + TEST}, "a test that exists is weakened"),
    "pytest is told to select": ({"pyproject.toml": '[tool.pytest.ini_options]\naddopts = "-q -m nothing"\n'}, "pytest configuration"),
    "a new excuse": ({"ci/allowed-skips.json": '[{"node": "tests/test_value.py::test_value", "reason": "r"}]\n'}, "gains an entry that excuses"),
}


@pytest.mark.parametrize("change, red", TAKEN.values(), ids=TAKEN.keys())
def test_what_a_change_takes_is_red_and_said_in_words(tmp_path, capsys, change, red):
    rc, said = judge(tmp_path, capsys, change)
    assert rc == 1 and red in said and "::error::" in said and "are taken away by this change" in said, said


RULES_GIVEN = "          short-check: ci.yml:short-check\n"


def test_a_new_exception_takes_nothing_it_counts_from_the_next_change(tmp_path, capsys):
    rc, said = judge(tmp_path, capsys, ci(RULES_GIVEN, RULES_GIVEN + "          exceptions: |\n            ci.yml:tests = it is slow\n"))
    assert rc == 0 and "::error::" not in said, said


def test_the_inputs_of_the_rules_step_are_still_read(tmp_path, capsys):
    rc, said = judge(tmp_path, capsys, ci(RULES_GIVEN, "          short-check: ci.yml:tests\n"))
    assert rc == 1 and "the input `short-check`" in said, said


ORDINARY = {
    "nothing": {},
    "a line after the proof": ci(SUITE, SUITE + "          python -m more\n"),
    "a new step": ci("      - uses: ./.github/actions/proof\n", "      - run: python -m more\n      - uses: ./.github/actions/proof\n"),
    "a new job behind gate": {".github/workflows/ci.yml": CI.replace("needs: [short-check, tests]", "needs: [short-check, tests, more]").replace(CHECK, CHECK + '          echo "more: ${{ needs.more.result }}"\n          test "${{ needs.more.result }}" = "success"\n').replace("  gate:\n", "  more:\n    needs: short-check\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n  gate:\n")},
    "a newer action of another owner": ci("actions/checkout@" + PIN, "actions/checkout@" + "b" * 40),
    "a new leg": ci("os: [ubuntu-latest, windows-latest]", "os: [ubuntu-latest, windows-latest, windows-11-arm]"),
    "a new test": {"tests/test_more.py": "def test_more():\n    assert 1\n"},
    "a new assertion": {"tests/test_value.py": TEST + "    assert third() == 3\n"},
    "another part of pyproject": {"pyproject.toml": FILES["pyproject.toml"] + '[project]\nname = "x"\n'},
}


@pytest.mark.parametrize("change", ORDINARY.values(), ids=ORDINARY.keys())
def test_an_ordinary_change_loses_nothing(tmp_path, capsys, change):
    rc, said = judge(tmp_path, capsys, change)
    assert rc == 0 and "nothing is lost" in said, said


RESULT = "${{ needs.tests.result }}"
NEW_CHECK = f"""          if [ "{RESULT}" != "success" ]; then
            if [ "{RESULT}" != "skipped" ] || [ "{RESULT}" = "failure" ]; then
              echo "the tests are not green"; exit 1
            fi
          fi
"""
LAST = "          python scripts/gate_check.py\n"


@pytest.mark.parametrize("before", [CHECK, LAST, "          echo \"tests:"], ids=["middle", "end", "first"])
def test_gate_may_gain_a_check_that_can_only_fail_it(tmp_path, capsys, before):
    change = ci(before, NEW_CHECK + before) if before != LAST else ci(LAST, LAST + NEW_CHECK)
    rc, said = judge(tmp_path, capsys, change)
    assert rc == 0 and "nothing is lost" in said, said


@pytest.mark.parametrize("added", [
    NEW_CHECK.replace("exit 1", "exit 0"),
    NEW_CHECK.replace('echo "the tests are not green"; exit 1', "result=success"),
    NEW_CHECK.replace('echo "the tests are not green"', 'echo "$(true)"'),
    NEW_CHECK.replace(RESULT, "${{ needs.tests.outputs.said }}", 1),
    NEW_CHECK.replace("          fi\n", "", 1),
    "          else\n",
    "          true\n",
], ids=["leaves green", "sets a variable", "runs a command", "reads what a job can write", "opens and does not close",
        "another branch", "another command"])
def test_gate_may_not_gain_anything_else(tmp_path, capsys, added):
    rc, said = judge(tmp_path, capsys, ci(CHECK, added + CHECK))
    assert rc == 1 and "the body of `gate` changes" in said, said


@pytest.mark.parametrize("last", [
    "          test \"$a\" = x && test \"$b\" = y\n",
    "          ! grep -q failure results.txt\n",
    "          if true; then grep -q ok results.txt && false; fi\n",
    "          cd reports; ! grep -q failure results.txt\n",
], ids=["a list", "a negation", "a block on one line", "a negation after another command"])
def test_nothing_goes_after_a_command_whose_status_is_the_answer(tmp_path, capsys, last):
    base = ci(LAST, LAST + last)
    rc, said = judge(tmp_path, capsys, ci(LAST, LAST + last + f'          echo "tests: {RESULT}"\n'), base)
    assert rc == 1 and "the body of `gate` changes" in said, said


@pytest.mark.parametrize("opening", [
    "          python - <<'PY'\n          print(1)\n          PY\n",
    "          set +e\n",
], ids=["a here document", "errors do not stop it"])
def test_a_gate_that_cannot_be_read_line_by_line_gains_nothing(tmp_path, capsys, opening):
    base = ci(CHECK, opening + CHECK)
    rc, said = judge(tmp_path, capsys, ci(CHECK, opening + NEW_CHECK + CHECK), base)
    assert rc == 1 and "the body of `gate` changes" in said, said


def with_step(step: str) -> dict:
    return {".github/workflows/ci.yml": CI.replace("      - uses: ./.github/actions/proof\n", step + "      - uses: ./.github/actions/proof\n")}


FLOOR = """      - run: |
          python - <<'PY'
          if passed < 9:
              print(f"only {passed} of the 9 cases passed")
              raise SystemExit(1)
          PY
          timeout 9 python -m more
          test "$failed" -lt 9
"""


@pytest.mark.parametrize("old, new, red", [
    ("9", "10", False),
    ("if passed < 9:", "if passed < 8:", True),
    ("-lt 9", "-lt 10", True),
    ("timeout 9", "timeout 10", True),
    ("if passed < 9:", "if passed <= 0:", True),
])
def test_only_a_floor_that_goes_up_loses_nothing(tmp_path, capsys, old, new, red):
    step = FLOOR.replace(old, new) if red else FLOOR.replace("< 9:", "< 10:").replace("the 9 cases", "the 10 cases")
    rc, said = judge(tmp_path, capsys, with_step(step), with_step(FLOOR))
    assert (rc == 1) is red, said


@pytest.mark.parametrize("name, red", [("report-${{ matrix.os }}", False), ("other", True)])
def test_an_artifact_keeps_the_name_it_is_fetched_by(tmp_path, capsys, name, red):
    step = f"      - uses: actions/upload-artifact@{PIN}\n        with:\n          path: r.xml\n          name: NAME\n"
    rc, said = judge(tmp_path, capsys, with_step(step.replace("NAME", name)), with_step(step.replace("NAME", "report")))
    assert (rc == 1) is red, said


def test_the_lines_that_go_are_printed_under_the_loss(tmp_path, capsys):
    said = judge(tmp_path, capsys, ci(SUITE, ""))[1]
    assert "    - python -m pytest" in said.splitlines(), said


def test_a_workflow_that_cannot_be_read_is_not_judged_green(tmp_path, capsys):
    rc, said = judge(tmp_path, capsys, {".github/workflows/ci.yml": "jobs: [\n"})
    assert rc == 2 and "could not judge" in said, said


@pytest.mark.parametrize("mode, before, after, gained", [
    ("field:closed_by", '[{"id": "F1"}]', '[{"id": "F1", "closed_by": "tests/x.py"}]', 1),
    ("field:closed_by", '[{"id": "F1", "closed_by": "a"}]', '[{"id": "F1", "closed_by": "a", "note": "n"}, {"id": "F2"}]', 0),
    ("py:WITHDRAWN", 'WITHDRAWN = frozenset({"F1"})\n', 'WITHDRAWN = frozenset({"F1", "F2"})\n', 1),
    ("py:WITHDRAWN", 'WITHDRAWN = frozenset({"F1", "F2"})\nx = 1\n', 'WITHDRAWN = frozenset({"F1"})\nx = 2\n', 0),
    ("py:LIMIT", "LIMIT = 80\n", "LIMIT = 81\n", 1),
    ("new", '{"a": [{"n": 1}]}', '{"a": [{"n": 1}, {"n": 2}]}', 1),
    ("new", '{"a": [{"n": 1}, {"n": 2}], "margin": 1}', '{"a": [{"n": 1}], "margin": 2}', 1),
    ("new", "[1, 2]", "[1]", 0),
])
def test_what_a_list_gains(mode, before, after, gained):
    added = verdict.gains("list", before, after, mode)
    assert len(added) == gained, added


BOUNDS = "bounds:margin+,share~1,rounds-"
NUMBERS = '{"rounds": 30, "cases": {"a": {"margin": 0.05, "share": 0.8, "verified": [1]}}}'


@pytest.mark.parametrize("before, after, gained", [
    ('"rounds": 30', '"rounds": 30, "new": {"margin": 9}', 0),
    ('"margin": 0.05', '"margin": 0.04', 0),
    ('"share": 0.8', '"share": 0.9', 0),
    ('[1]', '[1, 2]', 0),
    ('"margin": 0.05', '"margin": 0.06', 1),
    ('"share": 0.8', '"share": 0.7', 1),
    ('"share": 0.8', '"share": 1.3', 1),
    ('"rounds": 30', '"rounds": 20', 1),
    ('"a": {"margin": 0.05, "share": 0.8, "verified": [1]}', '', 2),
])
def test_a_file_of_numbers_gains_only_room(before, after, gained):
    found = verdict.gains("list", NUMBERS, NUMBERS.replace(before, after), BOUNDS)
    assert len(found) == gained, found


def test_the_shipped_lists_are_readable():
    for path in (verdict.JUDGES_FILE, verdict.LISTS_FILE):
        for row in path.read_text(encoding="utf-8").splitlines():
            if row.strip() and not row.startswith("#"):
                words = row.split()
                assert words[0] == "*" or words[0].startswith("oss-invisible/"), row
                assert len(words) == 2 or path == verdict.LISTS_FILE and words[2].split(":")[0] in ("new", "field", "py", "bounds"), row
    judged = [verdict.glob(row[0]) for row in verdict.repo_rows(verdict.JUDGES_FILE, REPO)]
    assert any(p.fullmatch(".github/actions/workflow-rules/verdict.py") for p in judged)


def test_only_a_commit_of_the_core_that_moves_forward_is_no_loss(tmp_path):
    folder = tmp_path / "core"
    folder.mkdir()
    git(folder, "init", "-q")
    old = commit(folder, {"a": "1"})
    new = commit(folder, {"a": "2"})
    use = "oss-invisible/core/.github/actions/verdict@"
    assert verdict.pin_moves_forward(folder, use + old, use + new)
    assert not verdict.pin_moves_forward(folder, use + new, use + old)
    assert not verdict.pin_moves_forward(folder, use + old, "oss-invisible/core/.github/actions/other@" + new)
    assert not verdict.pin_moves_forward(folder, use + old, use + "c" * 40)


def test_the_guard_names_the_tests_whose_cases_it_cannot_count(tmp_path, capsys):
    held = "import pytest\nfrom _lab import CASES\n\n\n" '@pytest.mark.parametrize("n", CASES)\ndef test_n(n):\n    assert n\n'
    rc, out = judge(tmp_path, capsys, {"tests/_lab.py": "CASES = [1]\n"}, {"tests/test_held.py": held, "tests/_lab.py": "CASES = [1, 2]\n"})
    assert rc == 0 and "JUDGE tests/test_held.py::test_n takes its cases from a module this change touches" in out, (rc, out)

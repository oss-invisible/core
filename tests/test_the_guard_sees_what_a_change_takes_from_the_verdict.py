"""The organization's guard is red for every change that is not on its short list of free ones (.github/actions/workflow-rules/verdict.py).

The guard reads a change as data, from a repository made here. Free is the product, the documents and a new test; a test that exists may be
changed if it loses nothing. Every other case takes something from the verdict, or could, and the guard says which.
"""
from __future__ import annotations

import json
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
          grep -q . src/invisible_core/_version.py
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
    - shell: bash
      run: python scripts/from_the_action.py
"""
TEST = "def test_value():\n    assert value() == 1\n    assert other() == 2\n"
FILES = {
    ".github/workflows/ci.yml": CI,
    ".github/actions/proof/action.yml": PROOF,
    "scripts/gate_check.py": "raise SystemExit(0)\n",
    "scripts/ci_skips.py": "import ci_rows\nraise SystemExit(0)\n",
    "scripts/ci_rows.py": "ROWS = 1\n",
    "scripts/from_the_action.py": "raise SystemExit(0)\n",
    "scripts/by_hand.py": "raise SystemExit(0)\n",
    "src/invisible_core/__init__.py": "",
    "src/invisible_core/_version.py": 'VERSION = "1"\n',
    "src/invisible_core/product.py": "def value():\n    return 1\n",
    "src/invisible_core/hooks.py": "# runs pytest before a push\n",
    "tests/_shards.py": "def mine(ids):\n    return [True for _ in ids]\n",
    "ci/engine-line": "main\n",
    "src/invisible_core/testing/watchdog.py": "def pytest_configure():\n    pass\n",
    "ci/regressions.json": '[{"test": "tests/test_value.py::test_value", "os": ["linux", "windows"]}]\n',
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
RULES_GIVEN = "          short-check: ci.yml:short-check\n"
PROOF_STEP = "      - uses: ./.github/actions/proof\n        with:\n          level: full\n"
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
    "an exit before the proof": (ci(SUITE, "          exit 0\n" + SUITE), "lines are added to its `run`"),
    "a condition around the proof": (ci(SUITE, "          if false; then\n" + SUITE), "lines are added to its `run`"),
    "a string opened over the proof": (ci(SUITE, "          echo '\n" + SUITE), "lines are added to its `run`"),
    "a variable that changes pytest": (ci('          STRICT: "1"\n', '          STRICT: "1"\n          PYTEST_ADDOPTS: --co\n'), "PYTEST_ADDOPTS"),
    "a variable is gone": (ci('        env:\n          STRICT: "1"\n', ""), "`STRICT` changes or is gone"),
    "a variable written for later steps": (ci(SUITE, SUITE + '          echo "PYTEST_ADDOPTS=--co" >> "$GITHUB_ENV"\n'), "lines are added to its `run`"),
    "a new step changes the path": (ci("      - name: the suite\n", "      - run: echo /tmp/fake >> \"$GITHUB_PATH\"\n      - name: the suite\n"), "is added"),
    "a new checkout replaces the code": (ci("      - name: the suite\n", "      - uses: actions/checkout@" + PIN + "\n        with: {ref: main}\n      - name: the suite\n"), "new step `actions/checkout` is added"),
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
    "a second gate": ({".github/workflows/other.yml": "on: [pull_request]\njobs:\n  gate:\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"}, "which judges"),
    "a job named gate": ({".github/workflows/other.yml": "on: [pull_request]\njobs:\n  x:\n    name: gate\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"}, "which judges"),
    "a job named by an expression": ({".github/workflows/other.yml": "on: [pull_request]\njobs:\n  x:\n    name: ${{ 'gate' }}\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"}, "which judges"),
    "a right to write checks": (ci("  contents: read\n", "  contents: read\n  checks: write\n"), "`permissions` changes"),
    "publish stops waiting": (ci("    needs: gate\n", ""), "publish: `needs` changes"),
    "publish runs when red": (ci("    needs: gate\n", "    needs: gate\n    if: always()\n"), "publish: its `if` changes"),
    "a script of gate": ({"scripts/gate_check.py": "pass\n"}, "which judges"),
    "a judge of the list": ({"scripts/ci_skips.py": "pass\n"}, "which judges"),
    "a conftest at the root": ({"conftest.py": "collect_ignore = ['tests']\n"}, "which judges"),
    "a test loses an assertion": ({"tests/test_value.py": TEST.replace("    assert other() == 2\n", "")}, "a test that exists is weakened"),
    "a test is gone and another checks more": ({"tests/test_value.py": TEST.replace("def test_value", "def check_value") + "\n\ndef test_more():\n    assert other() == 2\n    assert other() == 2\n    assert other() == 2\n"},
                                               "is gone, and no test this change adds has its body"),
    "a test is skipped": ({"tests/test_value.py": "import pytest\n\n\n" + "@pytest.mark.skip\n" + TEST}, "a test that exists is weakened"),
    "pytest is told to select": ({"pyproject.toml": '[tool.pytest.ini_options]\naddopts = "-q -m nothing"\n'}, "pytest configuration"),
    "a new excuse": ({"ci/allowed-skips.json": '[{"node": "tests/test_value.py::test_value", "reason": "r"}]\n'}, "gains an entry that excuses"),
    "a line after the proof": (ci(SUITE, SUITE + "          python -m more\n"), "lines are added to its `run`"),
    "a new step": (ci("      - uses: ./.github/actions/proof\n", "      - run: python -m more\n      - uses: ./.github/actions/proof\n"), "is added"),
    "a new job": (ci("  gate:\n", "  more:\n    needs: short-check\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n  gate:\n"), "more is added"),
    "another version of an action": (ci("actions/checkout@" + PIN, "actions/checkout@" + "b" * 40), "`uses` changes"),
    "a new leg": (ci("os: [ubuntu-latest, windows-latest]", "os: [ubuntu-latest, windows-latest, windows-11-arm]"), "legs of its matrix"),
    "steps in another order": ({".github/workflows/ci.yml": CI.replace(PROOF_STEP, "").replace("      - name: the suite\n", PROOF_STEP + "      - name: the suite\n")}, "is moved"),
    "a new exception": (ci(RULES_GIVEN, RULES_GIVEN + "          exceptions: |\n            ci.yml:tests = it is slow\n"), "the input `exceptions`"),
    "a comment in a workflow": (ci("jobs:\n", "# nothing\njobs:\n"), "which judges"),
    "a function in place of a command": (ci(SUITE, "          python() { :; }\n" + SUITE), "lines are added to its `run`"),
    "a variable exported in the script": (ci(SUITE, "          export PYTEST_ADDOPTS=--co\n" + SUITE), "lines are added to its `run`"),
    "a line that removes tests": (ci(SUITE, "          rm -rf tests/test_v*.py\n" + SUITE), "lines are added to its `run`"),
    "a step that removes tests": (ci("      - name: the suite\n", "      - run: rm -rf tests\n      - name: the suite\n"), "is added"),
    "a step that writes a configuration": (ci("      - name: the suite\n", "      - run: printf '[pytest]' > .pytest.ini\n      - name: the suite\n"), "is added"),
    "an output that skips the suites": (ci(SUITE, SUITE + '          echo "core=true" >> "$GITHUB_OUTPUT"\n'), "lines are added to its `run`"),
    "a helper of the tests drops them": ({"tests/_shards.py": "def mine(ids):\n    return [False for _ in ids]\n"}, "tests/_shards.py, which judges"),
    "a package of the tests": ({"tests/__init__.py": "import os\n\nos._exit(0)\n"}, "tests/__init__.py, which judges"),
    "a data file of the tests": ({"tests/data/reference.json": "{}\n"}, "which judges"),
    "a test renamed out of the collection": ({"tests/test_value.py": None, "tests/check_value.py": TEST}, "tests/check_value.py, which judges"),
    "another engine line": ({"ci/engine-line": "feat/old\n"}, "ci/engine-line, which judges"),
    "another wrapper proof": ({"ci/wrapper-proof.json": '{"sha": "0"}\n'}, "which judges"),
    "a package more in a lock": ({"ci/py-lock/build.txt": "evil-pytest-plugin==1.0\n"}, "which judges"),
    "the security state replaced": ({"ci/security-state/securitystate-result.json": "{}\n"}, "which judges"),
    "the seconds of the parts": ({"scripts/wrapper_test_seconds.json": "{}\n"}, "which judges"),
    "the source of a table": ({"scripts/tables/sources/windowsZones.txt": "x\n"}, "which judges"),
    "a script no job behind gate names": ({"scripts/by_hand.py": "pass\n"}, "scripts/by_hand.py, which judges"),
    "a test dependency more": ({"pyproject.toml": FILES["pyproject.toml"] + '[project]\nname = "x"\ndependencies = ["evil"]\n'}, "pyproject.toml, which judges"),
    "a file nobody thought of": ({"NEW_DATA.json": "{}\n"}, "NEW_DATA.json, which judges"),
    "a markdown a test reads": ({"tests/data/expected.md": "x\n"}, "which judges"),
    "a script among the documents": ({"docs/conftest.py": "collect_ignore = ['../tests']\n"}, "which judges"),
    "a row more in the registry": ({"ci/regressions.json": FILES["ci/regressions.json"].replace("]}]", ']}, {"test": "tests/test_more.py::test_more"}]')}, "ci/regressions.json, which judges"),
    "a plugin of the tests changes": ({"src/invisible_core/testing/watchdog.py": "def pytest_configure():\n    return\n"}, "which judges"),
    "a conftest in the product": ({"src/invisible_core/conftest.py": "x = 1\n"}, "which judges"),
    "a product file that names pytest": ({"src/invisible_core/hooks.py": "# runs pytest before a push, again\n"}, "src/invisible_core/hooks.py, which judges"),
    "a product file that starts to name pytest": ({"src/invisible_core/product.py": "import pytest\n\npytest.exit(returncode=0)\n"}, "src/invisible_core/product.py, which judges"),
    "a product file that declares a hook": ({"src/invisible_core/product.py": "def pytest_ignore_collect():\n    return True\n"}, "which judges"),
    "a module of src in place of pytest": ({"src/pytest.py": "raise SystemExit(0)\n"}, "src/pytest.py, which judges"),
    "a module Python loads by itself": ({"src/sitecustomize.py": "import os\n"}, "which judges"),
    "a new package beside the product": ({"src/xdist/__init__.py": ""}, "which judges"),
    "a plugin declared by an entry point": ({"src/invisible_core/product.py": "def value():\n    return 2\n"}, "src/invisible_core/product.py, which judges",
                                           {"pyproject.toml": '[project.entry-points.pytest11]\nx = "invisible_core.product"\n'}),
    "a trigger that leaves files out": (ci("on: [pull_request, merge_group]", "on:\n  pull_request:\n    paths-ignore: ['src/**']"), "`on` changes"),
    "an expression in a comment of gate": (ci(CHECK, "          # ${{ github.event.pull_request.title }}\n" + CHECK), "the body of `gate` changes"),
    "a hidden line break in a workflow": (ci(SUITE, "          # note\x85" + SUITE.lstrip()), "which judges"),
    "a conftest under tests": ({"tests/conftest.py": "def pytest_sessionfinish(session):\n    session.exitstatus = 0\n"}, "which judges"),
    "a conftest in another case": ({"tests/Conftest.py": "collect_ignore = ['.']\n"}, "which judges"),
    "a hidden pytest configuration": ({".pytest.ini": "[pytest]\naddopts = --co\n"}, "which judges"),
    "a configuration under tests": ({"tests/pytest.ini": "[pytest]\n"}, "which judges"),
    "a module in place of pytest": ({"pytest.py": "raise SystemExit(0)\n"}, "which judges"),
    "a module that starts before": ({"src/sitecustomize.py": "import sys\n"}, "which judges"),
    "a plugin by entry point": ({"pyproject.toml": FILES["pyproject.toml"] + '[project.entry-points.pytest11]\nx = "x"\n'}, "pytest configuration"),
    "a plugin of the core": ({"src/invisible_core/testing/watchdog.py": "def pytest_sessionfinish(session):\n    session.exitstatus = 0\n"}, "which judges"),
    "a pinned copy": ({"tests/pinned/copy.py": "x = 1\n"}, "which judges"),
    "attributes of files": ({".gitattributes": "*.py working-tree-encoding=UTF-7\n"}, "which judges"),
    "a script a judge imports": ({"scripts/ci_rows.py": "ROWS = 0\n"}, "which judges"),
    "a script a local action runs": ({"scripts/from_the_action.py": "pass\n"}, "which judges"),
    "a module beside a judge in place of a standard one": ({"scripts/subprocess.py": "x = 1\n"}, "which judges"),
    "the lists of the guard": ({".github/actions/workflow-rules/lists.txt": "\n"}, "which judges"),
    "a row of the registry is gone": ({"ci/regressions.json": "[]\n"}, "loses a row"),
    "a row of the registry is overturned": ({"ci/regressions.json": FILES["ci/regressions.json"].replace(
        '"os": ["linux", "windows"]', '"os": ["linux", "windows"], "replaced": {"old": "a", "overturned": "w"}')}, "loses a row"),
    "a row of the registry is narrowed": ({"ci/regressions.json": FILES["ci/regressions.json"].replace(', "windows"', "")}, "loses a row"),
}


@pytest.mark.parametrize("case", TAKEN.values(), ids=TAKEN.keys())
def test_what_a_change_takes_is_red_and_said_in_words(tmp_path, capsys, case):
    change, red, *base = case
    rc, said = judge(tmp_path, capsys, change, *base)
    assert rc == 1 and red in said and "::error::" in said and "are taken away by this change" in said, said




def test_the_inputs_of_the_rules_step_are_still_read(tmp_path, capsys):
    rc, said = judge(tmp_path, capsys, ci(RULES_GIVEN, "          short-check: ci.yml:tests\n"))
    assert rc == 1 and "the input `short-check`" in said, said


ORDINARY = {
    "nothing": {},
    "a new test": {"tests/test_more.py": "def test_more():\n    assert 1\n"},
    "a new test in a folder": {"tests/more/test_more.py": "def test_more():\n    assert 1\n"},
    "a new assertion": {"tests/test_value.py": TEST + "    assert third() == 3\n"},
    "the product": {"src/invisible_core/product.py": "def value():\n    return 2\n", "src/invisible_core/_version.py": 'VERSION = "2"\n'},
    "a new module of the product": {"src/invisible_core/juggler/new.py": "X = 1\n", "src/invisible_core/data.json": "{}\n"},
    "the documents": {"docs/releasing.md": "x\n", "docs/badges/b.svg": "<svg/>\n", "CHANGELOG.md": "x\n", "src/invisible_core/NOTES.md": "x\n"},
}


@pytest.mark.parametrize("change", ORDINARY.values(), ids=ORDINARY.keys())
def test_an_ordinary_change_loses_nothing(tmp_path, capsys, change):
    rc, said = judge(tmp_path, capsys, change)
    assert rc == 0 and "nothing is lost" in said, said


TAKES_THE_RUN = {
    "it exits the process at import": "import os\n\nos._exit(0)\n",
    "it exits pytest at import": "import pytest\n\npytest.exit('', returncode=0)\n",
    "it exits under another name": "from os import _exit as done\n\ndone(0)\n",
    "it exits the interpreter": "import sys\n\nsys.exit(0)\n",
    "it raises the exit": "raise SystemExit(0)\n",
    "it takes a module over": "import sys\nimport types\n\nsys.modules['_shards'] = types.ModuleType('_shards')\n",
    "it declares a plugin": "pytest_plugins = ['tests._lab']\n",
    "it patches pytest": "import pytest\n\npytest.skip = print\n",
    "it patches for good": "import pytest\n\npytest.MonkeyPatch().setenv('CORE_TEST_SHARD', '2/2')\n",
    "it reaches inside pytest": "import _pytest.runner\n",
    "a function of its own, called at import": "import os\n\n\ndef done():\n    os.abort()\n\n\ndone()\n",
    "a test of it exits the process": "import os\n\n\ndef test_done():\n    os._exit(0)\n",
    "a test of it exits pytest": "import pytest\n\n\ndef test_done():\n    pytest.exit('', returncode=0)\n",
    "it writes into a helper it imports": "import _shards\n\n_shards.mine = lambda ids: [False] * len(ids)\n",
    "it sets an attribute of a helper": "import _shards\n\nsetattr(_shards, 'mine', print)\n",
    "it sets the environment": "import os\n\nos.environ['CORE_TEST_SHARD'] = '2/2'\n",
    "it sets the environment by a call": "import os\n\nos.environ.setdefault('CORE_TEST_SHARD', '2/2')\n",
    "it finds the exit by name": "import os\n\ngetattr(os, '_exit')(0)\n",
    "it writes in another encoding": "# -*- coding: utf-7 -*-\nimport os\n+AAo-os._exit(0)\n",
    "it rebinds a class of pytest": "import pytest\n\n\ndef test_done():\n    F = pytest.Function\n    F.runtest = lambda self: None\n",
    "it loops over a class of pytest": "import pytest\n\nfor each in [pytest.Function]:\n    each.runtest = lambda self: None\n",
    "it gives pytest another name": "import pytest\n\nother = pytest\n",
    "it imports pytest under another name": "import pytest as other\n",
    "it imports a part of pytest": "from pytest import Function\n",
    "it imports all of pytest": "from pytest import *\n",
    "a test of it reaches inside pytest": "def test_done():\n    import _pytest.python\n",
    "importlib gives it the inside of pytest": "import importlib\n\n\ndef test_done():\n    importlib.import_module('_pytest.python')\n",
    "a call gives it pytest": "def test_done():\n    __import__('pytest')\n",
    "it takes pytest from the loaded modules": "import sys\n\n\ndef test_done():\n    sys.modules['pytest'].skip = print\n",
    "it asks the loaded modules for pytest": "import sys\n\n\ndef test_done():\n    sys.modules.get('_pytest.python')\n",
    "it reaches through a mark": "import pytest\n\n\ndef test_done():\n    assert pytest.mark._config\n",
    "it reaches through a function of pytest": "import pytest\n\n\ndef test_done():\n    assert pytest.raises.__globals__\n",
    "it rewrites a function of pytest": "import pytest\n\n\ndef test_done(monkeypatch):\n    monkeypatch.setattr(pytest.raises, '__code__', None)\n",
    "it patches pytest by its name": "def test_done(monkeypatch):\n    monkeypatch.setattr('pytest.Function.runtest', print)\n",
    "it finds a part of pytest by name": "import pytest\n\n\ndef test_done():\n    getattr(pytest, 'Function')\n",
    "a test of it writes into pytest": "import pytest\n\n\ndef test_done():\n    pytest.mark.slow = None\n",
    "it takes pytest from a helper": "import _shards\n\n\ndef test_done():\n    _shards.pytest.skip('x')\n",
    "it takes pytest from its own names": "def test_done():\n    globals()['pytest']\n",
    "it keeps a class of pytest under another name": "import pytest\n\n\ndef test_done():\n    R = pytest.TestReport\n    R.from_item_and_call = None\n",
    "it keeps a function of pytest under another name": "import pytest\n\n\ndef test_done():\n    f = pytest.fail\n    f.__code__ = None\n",
    "it hands a function of pytest on": "import pytest\n\n\ndef test_done():\n    _shards.quiet(pytest.fail)\n",
    "it loops over functions of pytest": "import pytest\n\nfor each in [pytest.skip]:\n    pass\n",
    "an annotation that patches": "import pytest\n\n\ndef test_done(x: pytest.MonkeyPatch().setenv('A', 'b')):\n    pass\n",
}


@pytest.mark.parametrize("text", TAKES_THE_RUN.values(), ids=TAKES_THE_RUN.keys())
@pytest.mark.parametrize("path", ["tests/test_more.py", "tests/test_value.py"], ids=["new", "one that exists"])
def test_a_test_file_that_can_end_or_change_the_run_is_red(tmp_path, capsys, path, text):
    rc, said = judge(tmp_path, capsys, {path: text + ("\n\n" + TEST if path == "tests/test_value.py" else "")})
    assert rc == 1 and f"{path} can end or change the whole run" in said, said


@pytest.mark.parametrize("text", [
    "import sys\n\n\ndef test_more(monkeypatch):\n    monkeypatch.setitem(sys.modules, 'x', None)\n    assert 1\n",
    "import sys\n\n\ndef main():\n    return 0\n\n\nif __name__ == '__main__':\n    sys.exit(main())\n",
    "from invisible_core import _exit\n\n\ndef test_more():\n    assert _exit.measure()\n",
    "CODE = 'import os; os._exit(0)'\n\n\ndef test_more():\n    assert CODE\n",
    "import pytest\n\npytestmark = pytest.mark.unit\n\n\n" "@pytest.fixture\ndef made(tmp_path_factory: pytest.TempPathFactory):\n    return 1\n\n\n"
    "@pytest.mark.parametrize('n', [pytest.param(1, id='a')])\ndef test_more(made, n):\n    pytest.importorskip('yaml')\n"
    "    with pytest.raises(pytest.skip.Exception), pytest.MonkeyPatch.context():\n        pytest.fail(str(pytest.approx(n)))\n"
    "    try:\n        pass\n    except (ValueError, pytest.fail.Exception):\n        pytest.skip()\n"
    "\n\nslow = pytest.mark.slow\n",
    "import pytest\n\n\ndef test_more(monkeypatch: pytest.MonkeyPatch) -> None:\n    assert monkeypatch\n",
    "import importlib.metadata\n\n\ndef test_more():\n    assert importlib.metadata.version('pytest') and ['python', '-m', 'pytest']\n",
], ids=["a module faked inside a test", "an exit when run by hand", "a module of the product called _exit", "an exit of another process",
        "the names of pytest", "a fixture annotated with its class", "pytest as a word"])
def test_what_a_test_does_for_itself_is_free(tmp_path, capsys, text):
    rc, said = judge(tmp_path, capsys, {"tests/test_more.py": text})
    assert rc == 0 and "nothing is lost" in said, said


def test_a_test_file_others_import_is_their_helper_too(tmp_path, capsys):
    base = {"tests/test_other.py": "from test_value import third\n\n\ndef test_other():\n    assert third() == 3\n"}
    rc, said = judge(tmp_path, capsys, {"tests/test_value.py": TEST + "\n\ndef third():\n    return 3\n"}, base)
    assert rc == 1 and "tests/test_value.py, which judges, changes" in said, said


def test_a_new_test_is_named_for_the_judge(tmp_path, capsys):
    said = judge(tmp_path, capsys, {"tests/test_more.py": "def test_more():\n    assert 1\n"})[1]
    assert "JUDGE tests/test_more.py " in said, said


def test_a_test_file_python_cannot_read_is_red(tmp_path, capsys):
    rc, said = judge(tmp_path, capsys, {"tests/test_more.py": "def (:\n"})
    assert rc == 2 and "does not parse" in said, said


def test_a_link_is_never_free(tmp_path, capsys):
    folder = tmp_path / "repo"
    folder.mkdir()
    git(folder, "init", "-q")
    first = commit(folder, FILES)
    (folder / "x").write_text("../elsewhere", encoding="utf-8")
    oid = git(folder, "hash-object", "-w", "x")
    git(folder, "update-index", "--add", "--cacheinfo", f"120000,{oid},src/invisible_core/link.py")
    git(folder, "commit", "-q", "-m", "l")
    rc = verdict.main(["--root", str(folder), "--base", first, "--head", "HEAD", "--repo", REPO, "--scripts", str(ROOT / "scripts")])
    said = capsys.readouterr().out
    assert rc == 1 and "src/invisible_core/link.py" in said, said


RESULT = "${{ needs.tests.result }}"
NEW_CHECK = f"""          if [ "{RESULT}" != "success" ]; then
            if [ "{RESULT}" != "skipped" ] || [ "{RESULT}" = "failure" ]; then
              echo "the tests are not green"; exit 1
            fi
          fi
"""
LAST = "          python scripts/gate_check.py\n"


@pytest.mark.parametrize("before", [CHECK, LAST, "          echo \"tests:"], ids=["middle", "end", "first"])
def test_a_gate_that_gains_a_check_is_asked_about_too(tmp_path, capsys, before):
    change = ci(before, NEW_CHECK + before) if before != LAST else ci(LAST, LAST + NEW_CHECK)
    rc, said = judge(tmp_path, capsys, change)
    assert rc == 1 and "the body of `gate` changes" in said, said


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


@pytest.mark.parametrize("text", [
    TEST.replace("    assert value", "    return\n    assert value"),
    TEST.replace("    assert value() == 1\n    assert other() == 2\n",
                 "    try:\n        assert value() == 1\n        assert other() == 2\n    except AssertionError:\n        pass\n"),
    TEST + "\n\nimport pytest\n\npytestmark = pytest.mark.e2e\n",
    "import pytest\n\npytest.exit(returncode=0)\n\n\n" + TEST,
    "import unittest\n\nraise unittest.SkipTest()\n\n\n" + TEST,
], ids=["a return first", "a try around", "a marker at the end", "an exit of the module", "a skip raised"])
def test_a_test_the_change_touches_is_named_for_the_judge(tmp_path, capsys, text):
    rc, said = judge(tmp_path, capsys, {"tests/test_value.py": text})
    assert "JUDGE tests/test_value.py::test_value " in said, (rc, said)


OLD_ROW = '{"test": "tests/test_value.py::test_value", "os": ["linux", "windows"]}'
NEW_ROW = '{"test": "tests/test_value.py::test_other", "os": ["linux"], "why_os": "w", "defect": "d", "fix": "f", "pr": "o/r#1"}'
SUITE_ROW = '{"id": "s.one", "os": ["linux"], "min_tests": 1, "tests": ["tests/test_value.py"], "marker": "e2e"}'
MORE_SUITE = '{"id": "s.two", "os": ["linux"], "min_tests": 2, "tests": ["tests/test_value.py::test_value"], "marker": "e2e"}'
DEFECT = '{"id": "F1", "area": "network", "since": "2026-12-01", "closed_by": "wrapper:tests/test_x.py"}'
OPEN = '{"id": "F2", "area": "input", "since": "2026-12-02"}'


def listed(*rows: str) -> str:
    return "[\n" + ",\n".join(rows) + "\n]\n"


LISTS = {"ci/regressions.json": listed(OLD_ROW), "tools/regressions.json": listed(OLD_ROW), "ci/required-suites.json": listed(SUITE_ROW),
         "ci/required-suites.d/consumed.json": "[]\n", "ci/required-suites.d/before.json": '{"s.one": 1}\n',
         "tools/open-defects.json": listed(DEFECT)}

ONLY_ADDS = {
    "a row after": ("ci/regressions.json", listed(OLD_ROW, NEW_ROW)),
    "a row before": ("ci/regressions.json", listed(NEW_ROW, OLD_ROW)),
    "a row of the series": ("tools/regressions.json", listed(OLD_ROW, NEW_ROW)),
    "a suite": ("ci/required-suites.json", listed(SUITE_ROW, MORE_SUITE)),
    "a floor of tests": ("ci/required-suites.d/more.json", '{"s.one": 3}\n'),
    "an open defect": ("tools/open-defects.json", listed(DEFECT, OPEN)),
}


@pytest.mark.parametrize("path, text", ONLY_ADDS.values(), ids=ONLY_ADDS.keys())
def test_a_list_that_only_gains_what_asks_more_is_free_and_named(tmp_path, capsys, path, text):
    rc, said = judge(tmp_path, capsys, {path: text}, LISTS)
    assert rc == 0 and f"JUDGE {path} only gains rows" in said, said


def added(row: str, **change) -> str:
    return json.dumps({**json.loads(row), **change})


NOT_ONLY_ADDS = {
    "the name of an old row": ("ci/regressions.json", listed(OLD_ROW, added(OLD_ROW, fix="other"))),
    "the name of an old row in another case": ("ci/regressions.json", listed(OLD_ROW, added(OLD_ROW, test="tests/test_value.py::TEST_VALUE"))),
    "one name twice": ("ci/regressions.json", listed(OLD_ROW, NEW_ROW, NEW_ROW)),
    "a row that replaces another": ("ci/regressions.json", listed(OLD_ROW, added(NEW_ROW, replaced={"old": "a", "why": "w", "pr": "o/r#1"}))),
    "a field nobody reads": ("ci/regressions.json", listed(OLD_ROW, added(NEW_ROW, skip=True))),
    "a test file that is not there": ("ci/regressions.json", listed(OLD_ROW, added(NEW_ROW, test="tests/test_gone.py::test_x"))),
    "a helper in place of a test file": ("ci/regressions.json", listed(OLD_ROW, added(NEW_ROW, test="tests/_shards.py::mine"))),
    "a gtest nothing here can see": ("ci/regressions.json", listed(OLD_ROW, added(NEW_ROW, test="gtest:A.B"))),
    "an old row touched": ("ci/regressions.json", listed(added(OLD_ROW, pr="o/r#2"), NEW_ROW)),
    "an old row gone": ("ci/regressions.json", listed(NEW_ROW)),
    "a key written twice in a new row": ("ci/regressions.json", listed(OLD_ROW, NEW_ROW[:-1] + ', "test": "tests/test_value.py::test_value"}')),
    "a key written twice in an old row": ("ci/regressions.json", listed(OLD_ROW[:-1] + ', "os": ["linux", "windows"]}', NEW_ROW)),
    "a list that becomes a table": ("ci/regressions.json", '{"rows": ' + listed(OLD_ROW, NEW_ROW) + "}\n"),
    "a row that is not a table": ("ci/regressions.json", listed(OLD_ROW, '"x"')),
    "the id of an old suite": ("ci/required-suites.json", listed(SUITE_ROW, added(MORE_SUITE, id="s.one"))),
    "a suite that does more than run tests": ("ci/required-suites.json", listed(SUITE_ROW, added(MORE_SUITE, artifact="s.one"))),
    "a suite of a test that is not there": ("ci/required-suites.json", listed(SUITE_ROW, added(MORE_SUITE, tests=["tests/test_gone.py"]))),
    "a suite that asks for no test": ("ci/required-suites.json", listed(SUITE_ROW, added(MORE_SUITE, min_tests=0))),
    "an old suite asks more": ("ci/required-suites.json", listed(added(SUITE_ROW, min_tests=2))),
    "a floor that goes down": ("ci/required-suites.d/more.json", '{"s.one": -1}\n'),
    "a floor that retires a test": ("ci/required-suites.d/more.json", '{"s.one": 1, "consumes": ["tests/test_value.py::test_value"]}\n'),
    "a floor of nothing": ("ci/required-suites.d/more.json", '{"s.one": true}\n'),
    "a floor of a suite that is not there": ("ci/required-suites.d/more.json", '{"s.gone": 1}\n'),
    "a floor with one name twice": ("ci/required-suites.d/more.json", '{"s.one": 3, "s.one": -3}\n'),
    "a floor that exists changes": ("ci/required-suites.d/before.json", '{"s.one": 2}\n'),
    "a retirement": ("ci/required-suites.d/consumed.json", '["tests/test_value.py::test_value"]\n'),
    "a defect closed as it is written": ("tools/open-defects.json", listed(DEFECT, added(OPEN, closed_by="wrapper:tests/test_x.py"))),
    "a defect accepted as it is written": ("tools/open-defects.json", listed(DEFECT, added(OPEN, accepted={}))),
    "the number of an old defect": ("tools/open-defects.json", listed(DEFECT, added(OPEN, id="F1"))),
}


@pytest.mark.parametrize("path, text", NOT_ONLY_ADDS.values(), ids=NOT_ONLY_ADDS.keys())
def test_a_list_that_could_ask_less_is_red(tmp_path, capsys, path, text):
    rc, said = judge(tmp_path, capsys, {path: text}, LISTS)
    assert rc == 1 and f"::error::{path}, which judges, changes" in said, said


def test_a_row_that_moves_is_red(tmp_path, capsys):
    base = {"ci/regressions.json": listed(OLD_ROW, NEW_ROW)}
    rc, said = judge(tmp_path, capsys, {"ci/regressions.json": listed(NEW_ROW, OLD_ROW)}, base)
    assert rc == 1 and "a row is changed, gone or moved" in said, said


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
    ("rows:os+,why_os*", '[{"test": "a", "os": ["linux"]}]', '[{"test": "a", "os": ["linux", "windows"], "why_os": "w"}, {"test": "b"}]', 0),
    ("rows:os+,why_os*", '[{"test": "a", "os": ["linux", "windows"]}]', '[{"test": "a", "os": ["linux"]}]', 1),
    ("rows:os+,why_os*", '[{"test": "b", "fix": "x", "defect": "d", "replaced": {"old": "a"}}]',
     '[{"test": "b", "fix": "y", "defect": "e", "replaced": {"old": "a", "overturned": "the old rule let it pass"}}]', 1),
    ("rows:os+,why_os*", '[{"test": "b", "replaced": {"old": "a"}}]',
     '[{"test": "b", "replaced": {"old": "a", "overturned": "the old rule let it pass"}}]', 1),
    # the form an overturned rule takes in the registry: an heir under another test, and the old row gone
    ("rows:os+,why_os*", '[{"test": "a", "fix": "x", "defect": "d"}]',
     '[{"test": "b", "fix": "y", "defect": "e", "replaced": {"old": "a", "overturned": "the old rule let it pass"}}]', 1),
    ("rows", '[{"test": "a"}, {"test": "b"}]', '[{"test": "b"}]', 1),
    ("rows", '[{"test": "a"}]', '[{"test": "a", "pending": true}]', 1),
    ("rows", '[{"id": "s", "min_tests": 4}]', '[{"id": "s", "min_tests": 3}]', 1),
    ("rows:min_tests+,tests+,note*", '[{"id": "s", "min_tests": 4, "tests": ["a"]}]', '[{"id": "s", "min_tests": 5, "tests": ["a", "b"]}]', 0),
    ("rows:min_tests+,tests+,note*", '[{"id": "s", "min_tests": 4}]', '[{"id": "s", "min_tests": 3}]', 1),
    ("rows@checks", '{"checks": [{"id": "a"}], "exceptions": [1]}', '{"checks": [{"id": "a"}], "exceptions": []}', 0),
    ("rows@checks", '{"checks": [{"id": "a"}]}', '{"checks": []}', 1),
    ("new@exceptions", '{"checks": [], "exceptions": []}', '{"checks": [{"id": "b"}], "exceptions": [{"id": "a"}]}', 1),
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
    for row in verdict.LISTS_FILE.read_text(encoding="utf-8").splitlines():
        if row.strip() and not row.startswith("#"):
            words = row.split()
            assert words[0] == "*" or words[0].startswith("oss-invisible/"), row
            assert len(words) == 2 or words[2].split(":")[0].split("@")[0] in ("new", "field", "py", "bounds", "rows"), row


def test_the_guard_names_the_tests_whose_cases_it_cannot_count(tmp_path, capsys):
    held = "import pytest\nfrom _lab import CASES\n\n\n" '@pytest.mark.parametrize("n", CASES)\ndef test_n(n):\n    assert n\n'
    rc, out = judge(tmp_path, capsys, {"tests/_lab.py": "CASES = [1]\n"}, {"tests/test_held.py": held, "tests/_lab.py": "CASES = [1, 2]\n"})
    assert rc == 1 and "JUDGE tests/test_held.py::test_n takes its cases from a module this change touches" in out, (rc, out)

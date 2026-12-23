"""A pull request does not weaken the tests that exist, imposed by a check of the server.

`scripts/ci_tests_not_weakened.py` (a step of the `regressions-prove` job of ci.yml) reads from git the test files a pull request changes and
is red when a test loses assertions, the assertions in total are fewer, a skip or an xfail appears, or only a number of an assertion changes.
The repository here is a toy one built in tmp_path. The script is loaded inside the tests that run it, so that on a tree without it the test
of the workflow fails by its assertion.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_tests_not_weakened.py"

OLD = """\
def test_one():
    assert 1 + 1 == 2
    assert len("abc") == 3


def test_two():
    assert "a" in "abc"
"""


def _load():
    spec = importlib.util.spec_from_file_location("ci_tests_not_weakened_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(cwd, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@users.noreply.github.com"}
    return subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout.strip()


def repository(tmp_path, changes: dict):
    """(repo, base sha, head sha): main holds tests/test_old.py, the change writes `changes` (a path with None is deleted)."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "tests" / "test_old.py").write_text(OLD, encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "main")
    base = git(repo, "rev-parse", "HEAD")
    for rel, text in changes.items():
        if text is None:
            (repo / rel).unlink()
        else:
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", "change")
    return str(repo), base, git(repo, "rev-parse", "HEAD")


def run(tmp_path, capsys, changes, labels="[]"):
    repo, base, head = repository(tmp_path, changes)
    code = _load().main(["--root", repo, "--base", base, "--head", head, "--labels", labels])
    return code, capsys.readouterr().out


@pytest.mark.parametrize("new, said", [
    (OLD.replace('    assert len("abc") == 3\n', ""), "the test tests/test_old.py::test_one stays with 1 assertions, it had 2"),
    (OLD.replace('def test_two():\n    assert "a" in "abc"\n', ""), "the changed test files hold 2 assertions, they held 3"),
    ("import pytest\n\n\n" + OLD.replace("def test_two", '@pytest.mark.skip(reason="x")\ndef test_two'), "a skip or an xfail appears in the test tests/test_old.py::test_two"),
    ("import pytest\n\n\n" + OLD.replace("def test_two", "@pytest.mark.xfail\ndef test_two"), "appears in the test tests/test_old.py::test_two"),
    ("import pytest\n\npytestmark = pytest.mark.skip\n\n\n" + OLD, "a skip or an xfail appears outside the tests of tests/test_old.py"),
    (OLD.replace('len("abc") == 3', 'len("abc") == 4'), "only a number changed: `assert len('abc') == 3` is now `assert len('abc') == 4`"),
], ids=["an-assertion-of-a-test", "a-test-gone", "a-skip", "an-xfail", "a-module-skip", "a-number"])
def test_each_way_of_weakening_is_red(tmp_path, capsys, new, said):
    code, out = run(tmp_path, capsys, {"tests/test_old.py": new})
    assert code == 1 and said in out, (code, out)


def test_a_test_of_the_same_name_in_another_file_does_not_make_up_for_a_lost_assertion(tmp_path, capsys):
    weaker = OLD.replace('    assert len("abc") == 3\n', "")
    code, out = run(tmp_path, capsys, {"tests/test_old.py": weaker, "tests/test_other.py": OLD})
    assert code == 1 and "the test tests/test_old.py::test_one stays with 1 assertions, it had 2" in out, (code, out)


SKIPPED = 'import pytest\n\n\n' '@pytest.mark.skip(reason="x")\ndef test_two_off():\n    assert "a" in "abc"\n'
WITHOUT_TWO = OLD.replace('def test_two():\n    assert "a" in "abc"\n', "")


@pytest.mark.parametrize("changes, said", [
    ({"tests/test_old.py": WITHOUT_TWO + SKIPPED}, "in a new test of tests/test_old.py, and a test that was there is gone"),
    ({"tests/test_old.py": WITHOUT_TWO, "tests/test_off.py": SKIPPED}, "in a new test of tests/test_off.py, and a test that was there is gone"),
    ({"tests/sub/conftest.py": 'import pytest\n\n\n' '@pytest.fixture(autouse=True)\ndef _off():\n    pytest.skip("x")\n'},
     "a skip or an xfail appears outside the tests of tests/sub/conftest.py"),
    ({"tests/test_old.py": "from unittest import skip\n\n\n" + OLD.replace("def test_two", '@skip("x")\ndef test_two')},
     "a skip or an xfail appears outside the tests of tests/test_old.py"),
    ({"tests/test_old.py": "from pytest import skip\n\n\n" + OLD + '    skip("x")\n'}, "appears outside the tests of tests/test_old.py"),
    ({"tests/test_old.py": 'import pytest\n\n\n' '@pytest.mark.skip(reason="x")\nclass TestOff:\n    def test_it(self):\n        assert True\n\n\n'
                           'class TestA(TestOff):\n    pass\n\n\n' + OLD}, "a skip or an xfail appears outside the tests of tests/test_old.py"),
    ({"tests/test_old.py": 'import pytest\n\n\nclass Env:\n    def need(self):\n        pytest.skip("x")\n\n\n' + OLD + '    Env().need()\n'},
     "a skip or an xfail appears outside the tests of tests/test_old.py"),
], ids=["renamed-and-skipped", "moved-and-skipped", "a-new-conftest", "a-unittest-alias", "a-pytest-alias", "a-skipped-new-base-class",
        "a-new-helper-class-that-skips"])
def test_a_test_skipped_by_another_road_is_red(tmp_path, capsys, changes, said):
    code, out = run(tmp_path, capsys, changes)
    assert code == 1 and said in out, (code, out)


def test_a_deleted_test_file_is_red(tmp_path, capsys):
    code, out = run(tmp_path, capsys, {"tests/test_old.py": None})
    assert code == 1 and "hold 0 assertions, they held 3" in out, (code, out)


@pytest.mark.parametrize("changes", [
    {"tests/test_old.py": OLD + '    assert "b" in "abc"\n'},
    {"tests/test_new.py": "def test_new():\n    assert True\n"},
    {"tests/test_old.py": OLD.replace('"a" in "abc"', '"b" in "abc"')},
    {"tests/test_old.py": None, "tests/test_moved.py": OLD},
    {"tests/test_old.py": OLD + '\n\ndef test_names():\n    skip = ["a"]\n    assert skip\n'},
    {"tests/test_old.py": "import pytest\n\n\n" + OLD + '\n\n' '@pytest.mark.skipif(False, reason="platform")\ndef test_platform():\n    assert True\n'},
    {"tests/test_new.py": 'import pytest\n\npytestmark = pytest.mark.skip\n'},
    {"tests/test_old.py": "import pytest\n\n\n" + OLD + '\n\n' '@pytest.mark.skipif(False, reason="platform")\nclass TestPlatform:\n    def test_it(self):\n        assert True\n'},
], ids=["an-assertion-more", "a-new-file", "another-assertion", "a-file-renamed", "a-variable-called-skip", "a-new-test-with-a-platform-skip",
        "a-new-file-with-a-skip", "a-new-class-with-a-platform-skip"])
def test_a_change_that_weakens_nothing_is_green(tmp_path, capsys, changes):
    code, out = run(tmp_path, capsys, changes)
    assert code == 0 and "no test that exists is weakened" in out, (code, out)


def test_only_the_label_of_the_pm_accepts_a_corrected_test_and_says_what_it_accepted(tmp_path, capsys):
    changed = {"tests/test_old.py": OLD.replace('len("abc") == 3', 'len("abc") == 4')}
    code, out = run(tmp_path, capsys, changed, labels='["test-corrected-from-source"]')
    assert code == 0 and "accepted by the label test-corrected-from-source: only a number changed" in out, (code, out)


@pytest.mark.parametrize("labels", ["not json", "{}"])
def test_a_label_list_that_cannot_be_read_is_never_a_pass(tmp_path, capsys, labels):
    code, out = run(tmp_path, capsys, {}, labels=labels)
    assert code == 2 and "could not be made" in out, (code, out)


def test_ci_runs_the_check_on_a_pull_request_with_the_judge_of_main():
    steps = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]["regressions-prove"]["steps"]
    step = [s for s in steps if "ci_tests_not_weakened.py" in s.get("run", "")]
    assert len(step) == 1, "regressions-prove has no step that runs scripts/ci_tests_not_weakened.py"
    script = step[0]["run"]
    assert "git show origin/main:scripts/ci_tests_not_weakened.py" in script
    assert '--base "$BASE_SHA" --head "$HEAD_SHA"' in script
    assert step[0]["env"]["LABELS"] == "${{ toJSON(github.event.pull_request.labels.*.name) }}"


def test_a_replaced_assertion_that_is_not_red_is_listed_with_both_lines(tmp_path, capsys):
    code, out = run(tmp_path, capsys, {"tests/test_old.py": OLD.replace('len("abc") == 3', 'len("abc") >= 3')})
    assert code == 0, out
    assert ("assertions changed, for the judge\n"
            "  before tests/test_old.py:3  assert len('abc') == 3\n"
            "  after  tests/test_old.py:3  assert len('abc') >= 3\n") in out, out


def test_tests_that_only_change_place_list_nothing(tmp_path, capsys):
    one, two = OLD.split("\n\n\n")
    code, out = run(tmp_path, capsys, {"tests/test_old.py": two + "\n\n" + one + "\n"})
    assert code == 0 and "assertions changed, for the judge\n  none\n" in out, (code, out)


def test_the_step_warns_that_the_check_is_off_while_main_has_no_judge(tmp_path):
    steps = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]["regressions-prove"]["steps"]
    script = next(s["run"] for s in steps if s.get("name") == "a pull request does not weaken a test that exists")
    repo, base, head = repository(tmp_path, {})
    git(repo, "update-ref", "refs/remotes/origin/main", base)
    bash = next((c for c in (shutil.which("bash"), r"C:\Program Files\Git\bin\bash.exe") if c and Path(c).exists()), None)
    assert bash, "the job runs its step with bash: this test needs it"
    env = {**os.environ, "EVENT": "pull_request", "BASE_SHA": base, "HEAD_SHA": head, "LABELS": "[]", "RUNNER_TEMP": tmp_path.as_posix()}
    done = subprocess.run([bash, "-eo", "pipefail", "-c", script], cwd=repo, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("::warning::the check is off: main's judge has no script"), done.stdout

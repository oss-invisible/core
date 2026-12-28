"""A pull request does not weaken the tests that exist, imposed by a check of the server.

`scripts/ci_tests_not_weakened.py` (a step of the `regressions-prove` job of ci.yml) reads from git the test files a pull request changes and
is red when a test loses assertions, the assertions in total are fewer, a skip or an xfail appears, or only a number of an assertion changes.
The repository here is a toy one built in tmp_path. The script is loaded inside the tests that run it, so that on a tree without it the test
of the workflow fails by its assertion.
"""
from __future__ import annotations

import ast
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


TWO = 'def test_two():\n    assert "a" in "abc"\n'
ONE_MORE = WITHOUT_TWO.replace('len("abc") == 3\n', 'len("abc") == 3\n    assert "b" in "abc"\n')  # as many assertions as OLD has
CASES = 'import pytest\n\nCASES = ["a", "b"]\n\n\n' '@pytest.mark.parametrize("letter", CASES)\ndef test_case(letter):\n    assert letter in "abc"\n'
LISTED = CASES.replace('CASES = ["a", "b"]\n\n\n', "").replace("CASES)", '["a", "b"])')
FIXED = ('import pytest\n\n\n' '@pytest.fixture(params=["a", "b"])\ndef letter(request):\n    return request.param\n\n\n'
         'def test_case(letter):\n    assert letter in "abc"\n')
IN_CLASS = ('import pytest\n\n\nclass TestLetters:\n    @pytest.fixture(params=["a", "b"])\n    def letter(self, request):\n'
            '        return request.param\n\n    def test_case(self, letter):\n        assert letter in "abc"\n')
USED = ('import pytest\n\n\n' '@pytest.fixture(params=["a", "b"])\ndef mode(request):\n    return request.param\n\n\n'
        '@pytest.mark.usefixtures("mode")\ndef test_case():\n    assert True\n')
TWICE = 'def test_x():\n    assert 1\n\n\ndef test_y():\n    assert 1\n'


def renamed(text):
    return text.replace("def test_case", "def test_case_again")


@pytest.mark.parametrize("before, changes, lost", [
    (OLD, {"tests/test_old.py": ONE_MORE}, "test_old.py::test_two"),
    (OLD, {"tests/test_old.py": OLD.replace(TWO, "def test_three():\n    assert True\n")}, "test_old.py::test_two"),
    (OLD, {"tests/test_old.py": OLD.replace("def test_two", "def check_two")}, "test_old.py::test_two"),
    (OLD, {"tests/test_old.py": OLD.replace(TWO, "class Helper:\n    def test_two(self):\n        assert \"a\" in \"abc\"\n")}, "test_old.py::test_two"),
    (OLD, {"tests/test_old.py": WITHOUT_TWO, "tests/helpers.py": TWO}, "test_old.py::test_two"),
    (OLD, {"tests/test_old.py": None, "tests/old_checks.py": OLD}, "test_old.py::test_one"),
    (OLD, {"tests/test_old.py": WITHOUT_TWO, "tests/test_off.py": "import pytest\n\npytestmark = pytest.mark.skip\n\n\n" + TWO}, "test_old.py::test_two"),
    (OLD, {"tests/test_old.py": WITHOUT_TWO, "tests/test_off.py": 'import pytest\n\nnp = pytest.importorskip("absent")\n\n\n' + TWO}, "test_old.py::test_two"),
    (OLD, {"tests/test_old.py": WITHOUT_TWO + '\n\nimport pytest\n\n\n' '@pytest.mark.skip\nclass TestOff:\n    def test_two(self):\n        assert "a" in "abc"\n'}, "test_old.py::test_two"),
    (LISTED, {"tests/test_old.py": renamed(LISTED).replace('["a", "b"]', '["a"]')}, "test_old.py::test_case"),
    (CASES, {"tests/test_old.py": renamed(CASES).replace('["a", "b"]', '["a"]')}, "test_old.py::test_case"),
    (CASES, {"tests/test_old.py": None, "tests/test_moved.py": "import pytest\n\nfrom cases import CASES\n" + renamed(CASES).split('"b"]\n')[1]}, "test_old.py::test_case"),
    (FIXED, {"tests/test_old.py": renamed(FIXED).replace('["a", "b"]', '["a"]')}, "test_old.py::test_case"),
    (IN_CLASS, {"tests/test_old.py": renamed(IN_CLASS).replace('["a", "b"]', '["a"]')}, "test_old.py::TestLetters.test_case"),
    (USED, {"tests/test_old.py": renamed(USED).replace('["a", "b"]', '["a"]')}, "test_old.py::test_case"),
    (TWICE, {"tests/test_old.py": "def test_z():\n    assert 1\n\n\ndef test_w():\n    assert 2 > 1\n"}, "test_old.py::test_y"),
], ids=["gone-and-an-assertion-elsewhere", "emptied-and-renamed", "renamed-out-of-the-tests", "moved-into-a-class-nothing-collects",
        "moved-into-a-file-nothing-collects", "file-renamed-so-nothing-collects-it", "moved-under-a-module-skip", "moved-under-an-importorskip",
        "moved-into-a-skipped-class", "fewer-parameters-in-the-list", "fewer-parameters-in-the-constant", "parameters-no-longer-in-sight",
        "fewer-parameters-in-the-fixture", "fewer-parameters-in-a-fixture-of-the-class", "fewer-parameters-in-a-used-fixture",
        "one-of-two-with-the-same-body"])
def test_a_test_that_is_gone_is_red_whatever_the_totals(tmp_path, capsys, monkeypatch, before, changes, lost):
    monkeypatch.setitem(globals(), "OLD", before)
    code, out = run(tmp_path, capsys, changes)
    assert code == 1 and "the test tests/%s is gone, and no test this change adds has its body" % lost in out, (code, out)


HELPED = 'def check(x):\n    assert x\n\n\ndef test_help():\n    """old words"""\n    check(1)\n'


@pytest.mark.parametrize("before, changes", [
    (OLD, {"tests/test_old.py": OLD.replace("def test_two", "def test_second")}),
    (OLD, {"tests/test_old.py": WITHOUT_TWO, "tests/test_moved.py": TWO}),
    (OLD, {"tests/test_old.py": WITHOUT_TWO, "tests/test_moved.py": "class TestMoved:\n    def test_two(self):\n        assert \"a\" in \"abc\"\n"}),
    (HELPED, {"tests/test_old.py": HELPED.replace("def test_help", "def test_helped").replace("old words", "new words")}),
    (HELPED, {"tests/test_old.py": None, "tests/helpers.py": HELPED.split("\n\n\n")[0] + "\n",
              "tests/test_moved.py": "from helpers import check\n\n\n" + HELPED.split("\n\n\n")[1]}),
    (CASES, {"tests/test_old.py": None, "tests/test_moved.py": renamed(CASES)}),
    (FIXED, {"tests/test_old.py": renamed(FIXED)}),
    (OLD, {"tests/test_old.py": WITHOUT_TWO, "tests/test_moved.py": TWO,
           "tests/test_platform.py": 'import pytest\n\n\n' '@pytest.mark.skipif(False, reason="platform")\ndef test_platform():\n    assert True\n'}),
    (OLD, {"tests/test_old.py": OLD.replace("def test_two", "def test_second") + '\n\nimport pytest\n\n\n' '@pytest.mark.skipif(False, reason="platform")\ndef test_platform():\n    assert True\n'}),
], ids=["renamed", "moved", "moved-into-a-test-class", "renamed-with-its-docstring", "moved-and-the-helper-imported", "moved-with-its-constant",
        "renamed-with-its-fixture", "moved-while-a-new-file-skips", "renamed-while-a-new-test-skips"])
def test_a_test_moved_or_renamed_as_it_is_is_green(tmp_path, capsys, monkeypatch, before, changes):
    monkeypatch.setitem(globals(), "OLD", before)
    code, out = run(tmp_path, capsys, changes)
    assert code == 0 and "no test that exists is weakened" in out, (code, out)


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


def case(values, extra=""):
    """A module with one test of the parameters `values`."""
    return 'import pytest\n\n' + extra + '\n\n' '@pytest.mark.parametrize("n", ' + values + ')\ndef test_n(n):\n    assert n\n'


def fixture(params):
    """A module whose test takes its cases from a fixture."""
    return 'import pytest\n\n\n' '@pytest.fixture(' + params + ')\ndef n(request):\n    return request.param\n\n\ndef test_n(n):\n    assert n\n'


@pytest.mark.parametrize("before,after", [
    (case("[1, 2, 3]"), case("[1, 2]")),
    (case("[1, 2, 3]"), 'def test_n():\n    n = 1\n    assert n\n'),
    (case("[1, 2, 3]"), case("[]")),
    (case("VALUES", "VALUES = [1, 2, 3]"), case("VALUES", "VALUES = [1]")),
    (case("VALUES", "VALUES = [1, 2, 3]"), case("VALUES[:1]", "VALUES = [1, 2, 3]")),
    (case("VALUES", "VALUES = [1, 2, 3]"), case("VALUES", "VALUES = [1, 2, 3]\nVALUES.remove(3)")),
    (case("VALUES", "VALUES = [1, 2, 3]"), case("VALUES", "VALUES = [v for v in [1, 2, 3] if v < 2]")),
    (case("sorted(range(3))"), case("sorted(range(2))")),
    (fixture("params=[1, 2, 3]"), fixture("params=[1]")),
    (fixture("params=[1, 2, 3]"), fixture("")),
], ids=["a-value-removed", "no-longer-parametrized", "an-empty-list", "the-constant", "a-slice", "removed-after", "filtered", "a-range",
        "the-fixture", "the-fixture-without-parameters"])
def test_a_test_that_stays_with_fewer_cases_is_red(tmp_path, capsys, monkeypatch, before, after):
    monkeypatch.setitem(globals(), "OLD", before)
    code, out = run(tmp_path, capsys, {"tests/test_old.py": after})
    assert code == 1 and "test_old.py::test_n" in out and "case" in out, out


@pytest.mark.parametrize("before,after", [
    (case("[1, 2]"), case("[1, 2, 3]")),
    (case("VALUES", "VALUES = [1, 2]"), case("VALUES", "VALUES = [1, 2, 3]")),
    (case("[1, 2]"), case("[1, 2]").replace("assert n", "assert n\n    assert n > 0")),
    (case("VALUES", "VALUES = sorted(open(__file__))"), case("VALUES", "VALUES = sorted(open(__file__))").replace("assert n", "assert n, n")),
    (fixture("params=[1]"), fixture("params=[1, 2]")),
], ids=["a-value-added", "the-constant-grows", "the-body-gains", "a-list-made-by-code-that-is-as-it-was", "the-fixture-grows"])
def test_a_test_that_stays_with_its_cases_is_green(tmp_path, capsys, monkeypatch, before, after):
    monkeypatch.setitem(globals(), "OLD", before)
    code, out = run(tmp_path, capsys, {"tests/test_old.py": after})
    assert code == 0, out


def test_a_conftest_that_gives_fewer_cases_is_red(tmp_path, capsys):
    before = fixture("params=[1, 2, 3]").split("\n\ndef test_n")[0]
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    for text in (before, before.replace("[1, 2, 3]", "[1]")):
        (repo / "tests" / "conftest.py").write_text(text, encoding="utf-8", newline="\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "c")
    found = _load().judge(str(repo), "HEAD^", "HEAD", [])
    assert found == ["the fixture n of tests/conftest.py stays with 1 cases, it had 3"], found


@pytest.mark.parametrize("path,text", [
    ("tests/conftest.py", 'collect_ignore = ["test_old.py"]\n'),
    ("tests/conftest.py", 'collect_ignore_glob = ["test_*.py"]\n'),
    ("tests/conftest.py", 'def pytest_ignore_collect(collection_path, config):\n    return True\n'),
    ("tests/test_old.py", OLD + "\n\n__test__ = False\n"),
    ("tests/test_old.py", OLD + "\n\ntest_two.__test__ = False\n"),
], ids=["collect-ignore", "collect-ignore-glob", "the-hook", "the-module-is-not-a-test", "the-function-is-not-a-test"])
def test_a_test_taken_out_of_collection_is_red(tmp_path, capsys, path, text):
    code, out = run(tmp_path, capsys, {path: text})
    assert code == 1, out


def history(tmp_path, *states: dict):
    """A repository with one commit per state ({path: text}); returns its folder."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    for files in states:
        for rel, text in files.items():
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(text, encoding="utf-8", newline="\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "c")
    return str(repo)


def judged(tmp_path, capsys, *states: dict):
    """(what is red, the `JUDGE` lines) of the last commit."""
    found = _load().judge(history(tmp_path, *states), "HEAD^", "HEAD", [])
    return found, [line for line in capsys.readouterr().out.splitlines() if line.startswith("JUDGE ")]


HELD = "from _lab import CASES\n" + case("CASES")


@pytest.mark.parametrize("before,after,said", [
    ({"tests/test_old.py": HELD}, {"tests/test_old.py": HELD.replace("assert n", "assert n, n")},
     "JUDGE tests/test_old.py::test_n takes its cases from code or another module, they are not counted"),
    ({"tests/test_old.py": case("sorted(open(__file__))")}, {"tests/test_old.py": case("sorted(open(__file__))") + "\n\nX = 1\n"},
     "JUDGE tests/test_old.py::test_n takes its cases from code or another module, they are not counted"),
    ({"tests/test_old.py": case('[("a", 1), ("b", 2)]')}, {"tests/test_old.py": case('[("a", 1), ("b", 900)]')},
     "JUDGE tests/test_old.py::test_n has no fewer cases than before, and a value of them is gone or replaced"),
    ({"tests/test_old.py": HELD, "tests/_lab.py": "CASES = [1, 2]\n"}, {"tests/_lab.py": "CASES = [1]\n"},
     "JUDGE tests/test_old.py::test_n takes its cases from a module this change touches"),
    ({"tests/test_old.py": "import _lab\n" + case("_lab.CASES"), "tests/_lab.py": "CASES = [1, 2]\n"}, {"tests/_lab.py": "CASES = [1]\n"},
     "JUDGE tests/test_old.py::test_n takes its cases from a module this change touches"),
    ({"tests/test_old.py": "from pkg.platforms import ALL\n" + case("sorted(ALL)"), "src/pkg/platforms.py": "ALL = [1, 2]\n"},
     {"src/pkg/platforms.py": "ALL = [1]\n"}, "JUDGE tests/test_old.py::test_n takes its cases from a module this change touches"),
    ({"tests/test_old.py": "from pkg import ALL\n" + case("ALL"), "src/pkg/platforms.py": "ALL = [1, 2]\n"},
     {"src/pkg/platforms.py": "ALL = [1]\n"}, "JUDGE tests/test_old.py::test_n takes its cases from a module this change touches"),
    ({"tests/conftest.py": fixture("params=[1, 2]").split("\n\ndef test_n")[0]},
     {"tests/conftest.py": fixture("params=[1, 3]").split("\n\ndef test_n")[0]},
     "JUDGE the fixture n of tests/conftest.py has no fewer cases than before, and a value of them is gone or replaced"),
    ({"tests/conftest.py": "from _lab import CASES\n" + fixture("params=CASES").split("\n\ndef test_n")[0], "tests/_lab.py": "CASES = [1, 2]\n"},
     {"tests/_lab.py": "CASES = [1]\n"}, "JUDGE the fixture n of tests/conftest.py takes its cases from a module this change touches"),
    ({"tests/conftest.py": "def pytest_generate_tests(metafunc):\n    metafunc.parametrize('n', [1, 2])\n"},
     {"tests/conftest.py": "def pytest_generate_tests(metafunc):\n    metafunc.parametrize('n', [1])\n"},
     "JUDGE the pytest_generate_tests of tests/conftest.py takes its cases from code or another module, they are not counted"),
    ({"tests/test_old.py": case("[1, 2]")}, {"tests/test_old.py": case("[1, 2, 3]")}, "JUDGE tests/test_old.py::test_n changes its code"),
    ({"tests/test_old.py": OLD}, {"tests/test_old.py": OLD.replace("def test_", "def helper():\n    pass\n\n\ndef test_", 1)
                                  + "\n\npytestmark = []\n"}, None),
    ({"tests/test_old.py": "from _lab import value\n\n\ndef test_n():\n    assert value()\n\n\ndef test_other():\n    assert 1\n",
      "tests/_lab.py": "def value():\n    return 1\n"}, {"tests/_lab.py": "def value():\n    return 2\n"},
     "JUDGE tests/test_old.py::test_n uses a helper of tests/ that this change modifies"),
    ({"tests/test_old.py": "from _lab import value\n\n\ndef test_n():\n    assert value()\n", "tests/_lab.py": "from _deep import value\n",
      "tests/_deep.py": "def value():\n    return 1\n"}, {"tests/_deep.py": "def value():\n    return 2\n"},
     "JUDGE tests/test_old.py::test_n uses a helper of tests/ that this change modifies"),
    ({"tests/test_old.py": "LIMIT = 1\n\n\ndef test_n():\n    assert LIMIT\n\n\ndef test_other():\n    assert 1\n"},
     {"tests/test_old.py": "LIMIT = 2\n\n\ndef test_n():\n    assert LIMIT\n\n\ndef test_other():\n    assert 1\n"},
     "JUDGE tests/test_old.py::test_n is in a file that changes around it, in what it uses or what reaches every test"),
    ({"tests/test_old.py": OLD, "tests/data.json": "[1]\n"}, {"tests/data.json": "[2]\n"},
     "JUDGE tests/data.json is not code and changes, a test may read it"),
], ids=["another-module-and-the-test-changes", "code-and-its-file-changes", "a-value-replaced", "the-module-of-the-cases",
        "the-module-read-by-attribute", "a-product-module", "a-name-the-package-gives", "a-conftest-value", "a-conftest-module", "a-conftest-hook",
        "a-value-added", "a-mark-that-reaches-every-test", "a-helper", "a-helper-of-a-helper", "a-value-the-test-uses", "a-data-file"])
def test_what_the_count_cannot_say_is_named_for_the_judge(tmp_path, capsys, before, after, said):
    found, lines = judged(tmp_path, capsys, before, after)
    if said is None:  # a mark of the module reaches every test that was there, by name
        said = [line for line in lines if " is in a file that changes around it" in line]
        assert found == [] and said == lines and len(lines) == len(_load().tests_of(ast.parse(before["tests/test_old.py"]))), (found, lines)
    else:
        assert found == [] and lines == [said], (found, lines)


@pytest.mark.parametrize("before,after", [
    ({"tests/test_old.py": OLD}, {"tests/test_old.py": OLD + "\n\ndef test_new():\n    assert 1\n"}),
    ({"tests/test_old.py": OLD}, {"tests/test_old.py": "import os\n" + OLD + "\n\nX = 1\n"}),
    ({"tests/test_old.py": HELD, "tests/_lab.py": "CASES = [1, 2]\n"}, {"src/pkg/other.py": "A = 1\n"}),
    ({"tests/test_old.py": "from pkg.launch import go\nfrom _lab import CASES\n" + case("CASES"), "src/pkg/launch.py": "go = 1\n"},
     {"src/pkg/launch.py": "go = 2\n"}),
    ({"tests/test_old.py": "from pkg import data\n" + case("data.ALL"), "src/pkg/data.py": "ALL = [1, 2]\n", "src/pkg/launch.py": "go = 1\n"},
     {"src/pkg/launch.py": "go = 2\n"}),
], ids=["a-new-test", "names-no-test-uses", "a-module-no-cases-come-from", "a-module-the-file-imports-but-not-for-its-cases",
        "another-module-of-the-same-package"])
def test_the_judge_is_not_sent_to_a_test_the_change_does_not_reach(tmp_path, capsys, before, after):
    found, lines = judged(tmp_path, capsys, before, after)
    assert found == [] and lines == [], (found, lines)

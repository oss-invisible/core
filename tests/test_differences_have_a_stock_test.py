r"""No difference from retail is declared without the test that compares it (CLAUDE.md, Invariants; `.claude/rules/test.md`, "Gate e verdetto").

`scripts/ci_differences_have_a_stock_test.py` reads every tracked text file for the markers of a difference
that is declared from retail (the words are listed in the script) and asks, in the paragraph of each, for `stock-test: <path>::<name>`: a file that exists, holding that
test, in a round. The occurrences of today without a reference are the `debt` of `ci/differences-have-a-stock-test.json`, which may only shorten
against `origin/main`. The script is the same text in the core, the wrapper and the series; what differs is the configuration of each.

This file runs the script on this repository (green), and on small repositories made here, one fault each: the declaration with no reference, with
a reference to a file or a test that is not there, or to a test no round runs; a debt entry that main does not have; a stale entry; the same checks
for a code comment, for a JSON object and for the two other kinds. The test itself must be in a round on Linux and on Windows.

The markers are written here in pieces (`WORDS`), because this file is scanned like every other.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_differences_have_a_stock_test.py"
CONFIG = "ci/differences-have-a-stock-test.json"
SELECTION = "tests/test_every_pytest_selection_runs_on_linux_and_windows.py"
WORDS = {
    "residual": "residual" + " " + "difference",
    "known": "known" + " " + "difference",
    "unlike": "unlike" + " " + "retail",
    "italian": "differenza" + " " + "nota",
    "plural_capitals": "KNOWN" + " " + "DIFFERENCES",
    "retail_does_not": "retail" + " " + "does" + " " + "not",
}
NO_CONFIG = object()

WORKFLOW = """name: ci
on:
  push:
jobs:
  tests:
    runs-on: ${{ matrix.os }}
    strategy:
      matrix:
        os: [ubuntu-latest, windows-latest]
    steps:
      - run: python -m pytest -q -rs
"""
WORKFLOW_E2E = WORKFLOW + """  e2e:
    runs-on: ubuntu-latest
    steps:
      - run: python -m pytest -q -m e2e
"""
PYPROJECT = """[tool.pytest.ini_options]
addopts = "-m 'not slow and not e2e'"
"""
THE_TEST = "def test_the_difference_is_measured():\n    assert True\n"
CORE_CONFIG = {"kind": "core", "selection_from": SELECTION, "debt": []}


def entry(file: str, marker: str = WORDS["residual"], nth: int = 1) -> dict:
    return {"file": file, "marker": marker, "nth": nth, "closes": "74: a line", "why": "the test is not written yet"}


def git(repo: Path, *args: str) -> None:
    done = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def make_repo(tmp_path: Path, files: dict, config: dict, main=NO_CONFIG, with_core_files: bool = False) -> Path:
    """A repository: `files` and `config` in the working tree (added), `main` as origin/main's copy of the configuration (NO_CONFIG: main has none)."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    base = {"README.txt": "nothing here\n"}
    if with_core_files:
        for name in ("tests/test_every_pytest_selection_runs_on_linux_and_windows.py", "tests/test_ci_windows_temp_is_on_d.py"):
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, repo / name)
    if main is not NO_CONFIG:
        (repo / CONFIG).parent.mkdir(parents=True, exist_ok=True)
        (repo / CONFIG).write_text(json.dumps(dict(config, debt=main)), encoding="utf-8")
    for name, text in base.items():
        (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--no-verify", "-m", "main")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    (repo / CONFIG).parent.mkdir(parents=True, exist_ok=True)
    (repo / CONFIG).write_text(json.dumps(config), encoding="utf-8")
    git(repo, "add", "-A")
    return repo


def core_repo(tmp_path: Path, files: dict, debt=(), main=NO_CONFIG, workflow: str = WORKFLOW) -> Path:
    files = {".github/workflows/ci.yml": workflow, "pyproject.toml": PYPROJECT, **files}
    return make_repo(tmp_path, files, dict(CORE_CONFIG, debt=list(debt)), main=main, with_core_files=True)


def run(repo: Path) -> tuple[int, str]:
    done = subprocess.run([sys.executable, str(SCRIPT), "--root", str(repo)], capture_output=True, text=True, encoding="utf-8")
    return done.returncode, done.stdout + done.stderr


def declared(text: str = "", reference: str = "") -> str:
    return "A %s from retail: %s\n%s\n" % (WORDS["known"], text, reference)


# ------------------------------------------------------------------------------------------------------------------ this repository
def test_the_repository_is_green():
    code, out = run(ROOT)
    assert code == 0, out
    assert "green" in out


def test_the_configuration_names_the_kind_and_a_debt_of_well_formed_entries():
    cfg = json.loads((ROOT / CONFIG).read_text(encoding="utf-8"))
    assert cfg["kind"] == "core"
    for item in cfg["debt"]:
        assert set(item) == {"file", "marker", "nth", "closes", "why"}, item
        assert (ROOT / item["file"]).is_file(), item


def test_this_test_is_in_a_round_on_linux_and_on_windows():
    spec = importlib.util.spec_from_file_location("_differences_script", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    cfg = json.loads((ROOT / CONFIG).read_text(encoding="utf-8"))
    rounds = script.rounds_of(ROOT, cfg, "tests/test_differences_have_a_stock_test.py", "test_the_repository_is_green")
    assert rounds, "no selection of ci.yml runs this test"
    assert set().union(*(systems for _, systems in rounds)) >= {"linux", "windows"}, rounds


# ------------------------------------------------------------------------------------------------------------------ the reference
def test_a_declared_difference_with_no_reference_is_red(tmp_path):
    repo = core_repo(tmp_path, {"docs/a.md": declared("it is only IPv4.")})
    code, out = run(repo)
    assert code == 1, out
    assert "docs/a.md:1:" in out and WORDS["known"] in out
    assert "Fix: write the test that measures the difference against retail or stock" in out and "stock-test: <path>::<name>" in out
    assert "Rule: CLAUDE.md, Invariants" in out


def test_a_reference_to_a_test_that_exists_in_a_round_is_green(tmp_path):
    repo = core_repo(tmp_path, {"docs/a.md": declared("it is only IPv4.", "stock-test: tests/test_stock.py::test_the_difference_is_measured"),
                                "tests/test_stock.py": THE_TEST})
    code, out = run(repo)
    assert code == 0, out
    assert "1 occurrences (1 with a reference" in out


def test_a_reference_to_a_file_that_is_not_there_is_red(tmp_path):
    repo = core_repo(tmp_path, {"docs/a.md": declared("x.", "stock-test: tests/test_nowhere.py::test_the_difference_is_measured")})
    code, out = run(repo)
    assert code == 1 and "tests/test_nowhere.py does not exist" in out, out


def test_a_reference_to_a_test_that_is_not_in_the_file_is_red(tmp_path):
    repo = core_repo(tmp_path, {"docs/a.md": declared("x.", "stock-test: tests/test_stock.py::test_another_one"), "tests/test_stock.py": THE_TEST})
    code, out = run(repo)
    assert code == 1 and "does not hold the test test_another_one" in out, out


def test_a_reference_to_a_class_is_a_test_that_is_there(tmp_path):
    repo = core_repo(tmp_path, {"docs/a.md": declared("x.", "stock-test: tests/test_stock.py::TestStock"),
                                "tests/test_stock.py": "class TestStock:\n    def test_it(self):\n        pass\n"})
    code, out = run(repo)
    assert code == 0, out


def test_a_reference_in_another_paragraph_does_not_count(tmp_path):
    repo = core_repo(tmp_path, {"docs/a.md": declared("x.") + "\nstock-test: tests/test_stock.py::test_the_difference_is_measured\n",
                                "tests/test_stock.py": THE_TEST})
    code, out = run(repo)
    assert code == 1 and "docs/a.md:1:" in out, out


def test_a_test_that_no_round_runs_is_red_until_a_round_runs_it(tmp_path):
    e2e = "import pytest\n\npytestmark = pytest.mark.e2e\n\n\ndef test_the_difference_is_measured():\n    pass\n"
    files = {"docs/a.md": declared("x.", "stock-test: tests/test_stock_e2e.py::test_the_difference_is_measured"), "tests/test_stock_e2e.py": e2e}
    code, out = run(core_repo(tmp_path / "default", files))
    assert code == 1 and "is in no round of this repository" in out, out
    code, out = run(core_repo(tmp_path / "with_e2e", files, workflow=WORKFLOW_E2E))
    assert code == 0, out


def test_a_decorated_test_is_left_out_of_a_round_by_its_mark(tmp_path):
    slow = "import pytest\n\n\n@pytest.mark.slow\ndef test_the_difference_is_measured():\n    pass\n"
    repo = core_repo(tmp_path, {"docs/a.md": declared("x.", "stock-test: tests/test_stock.py::test_the_difference_is_measured"), "tests/test_stock.py": slow})
    code, out = run(repo)
    assert code == 1 and "is in no round" in out, out


# ------------------------------------------------------------------------------------------------------------------ what is a marker
def test_undeclared_differences_and_a_workflow_name_after_unlike_retail_are_not_markers(tmp_path):
    text = "The undeclared differences are refused.\nUnlike retail-capture.yml, this one runs.\nThe plural of a marker, as a word, is not a marker either: declared.\n"
    code, out = run(core_repo(tmp_path, {"docs/a.md": text}))
    assert code == 0 and "0 occurrences" in out, out


def test_a_marker_in_the_plural_or_in_italian_or_in_capitals_is_one(tmp_path):
    text = "%s from the retail.\n\nUna %s del retail.\n\n%s of the screen.\n" % (WORDS["plural_capitals"], WORDS["italian"], WORDS["unlike"].capitalize())
    code, out = run(core_repo(tmp_path, {"docs/a.md": text}))
    assert code == 1 and out.count("is declared with no") == 3, out


def test_a_marker_that_wraps_onto_the_next_line_is_one(tmp_path):
    code, out = run(core_repo(tmp_path, {"src/a.py": "# the known\n# difference is IPv4 only.\nX = 1\n"}))
    assert code == 1 and "src/a.py:1:" in out, out


def test_retail_does_not_at_the_end_of_a_clause_is_no_claim(tmp_path):
    text = "A record that %s.\n\nHere %s read the adapters.\n" % (WORDS["retail_does_not"], WORDS["retail_does_not"])
    code, out = run(core_repo(tmp_path, {"docs/a.md": text}))
    assert code == 1 and out.count("is declared with no") == 1 and "docs/a.md:3:" in out, out


# ------------------------------------------------------------------------------------------------------------------ the paragraph of code and of JSON
def test_the_paragraph_of_a_code_comment_is_its_comment_block(tmp_path):
    ref = "# stock-test: tests/test_stock.py::test_the_difference_is_measured\n"
    block = "# A %s: the screen.\n%sX = 1\n" % (WORDS["known"], ref)
    apart = "# A %s: the screen.\n\n%sX = 1\n" % (WORDS["known"], ref)
    files = {"tests/test_stock.py": THE_TEST}
    code, out = run(core_repo(tmp_path / "block", dict(files, **{"src/a.py": block})))
    assert code == 0, out
    code, out = run(core_repo(tmp_path / "apart", dict(files, **{"src/a.py": apart})))
    assert code == 1 and "src/a.py:1:" in out, out


def test_the_paragraph_of_a_docstring_is_its_text_up_to_the_blank_line(tmp_path):
    ref = "stock-test: tests/test_stock.py::test_the_difference_is_measured"
    inside = 'def f():\n    """A %s here.\n    %s\n\n    Other text.\n    """\n' % (WORDS["known"], ref)
    after = 'def f():\n    """A %s here.\n\n    %s\n    """\n' % (WORDS["known"], ref)
    files = {"tests/test_stock.py": THE_TEST}
    code, out = run(core_repo(tmp_path / "inside", dict(files, **{"src/a.py": inside})))
    assert code == 0, out
    code, out = run(core_repo(tmp_path / "after", dict(files, **{"src/a.py": after})))
    assert code == 1 and "src/a.py:2:" in out, out


def test_the_paragraph_of_a_json_string_is_its_object(tmp_path):
    ref = "stock-test: tests/test_stock.py::test_the_difference_is_measured"
    same = json.dumps([{"id": 1, "note": "a %s. %s" % (WORDS["known"], ref)}, {"id": 2}], indent=1)
    field = json.dumps([{"id": 1, "note": "a %s." % WORDS["known"], "stock_test": ref.split(": ")[1]}], indent=1)
    other = json.dumps([{"id": 1, "note": "a %s." % WORDS["known"]}, {"id": 2, "note": ref}], indent=1)
    files = {"tests/test_stock.py": THE_TEST}
    for label, body, green in (("same", same, True), ("field", field, True), ("other", other, False)):
        code, out = run(core_repo(tmp_path / label, dict(files, **{"ci/x.json": body})))
        assert (code == 0) is green, (label, out)


# ------------------------------------------------------------------------------------------------------------------ the debt
def test_an_occurrence_in_the_debt_is_green_and_one_out_of_it_is_red(tmp_path):
    files = {"docs/a.md": declared("x."), "docs/b.md": declared("y.")}
    code, out = run(core_repo(tmp_path / "all", files, debt=[entry("docs/a.md", WORDS["known"]), entry("docs/b.md", WORDS["known"])]))
    assert code == 0 and "2 in the debt" in out, out
    code, out = run(core_repo(tmp_path / "one", files, debt=[entry("docs/a.md", WORDS["known"])]))
    assert code == 1 and "docs/b.md:1:" in out and "not in the debt" in out, out


def test_the_debt_is_the_base_while_main_has_no_configuration(tmp_path):
    repo = core_repo(tmp_path, {"docs/a.md": declared("x.")}, debt=[entry("docs/a.md", WORDS["known"])], main=NO_CONFIG)
    code, out = run(repo)
    assert code == 0 and "main has no debt yet" in out, out


def test_a_debt_entry_that_main_does_not_have_is_red(tmp_path):
    files = {"docs/a.md": declared("x."), "docs/b.md": declared("y.")}
    both = [entry("docs/a.md", WORDS["known"]), entry("docs/b.md", WORDS["known"])]
    code, out = run(core_repo(tmp_path / "grows", files, debt=both, main=both[:1]))
    assert code == 1 and "the debt grows" in out and "docs/b.md" in out and "ci/differences-have-a-stock-test.json:" in out, out
    code, out = run(core_repo(tmp_path / "same", files, debt=both, main=both))
    assert code == 0, out
    code, out = run(core_repo(tmp_path / "shorter", {"docs/a.md": declared("x.")}, debt=both[:1], main=both))
    assert code == 0, out


def test_a_stale_debt_entry_is_red(tmp_path):
    ghost = entry("docs/gone.md", WORDS["known"])
    code, out = run(core_repo(tmp_path / "gone", {"docs/a.md": declared("x.")}, debt=[entry("docs/a.md", WORDS["known"]), ghost], main=[entry("docs/a.md", WORDS["known"]), ghost]))
    assert code == 1 and "stale debt entry" in out and "docs/gone.md" in out, out
    ref = "stock-test: tests/test_stock.py::test_the_difference_is_measured"
    done = {"docs/a.md": declared("x.", ref), "tests/test_stock.py": THE_TEST}
    code, out = run(core_repo(tmp_path / "done", done, debt=[entry("docs/a.md", WORDS["known"])], main=[entry("docs/a.md", WORDS["known"])]))
    assert code == 1 and "stale debt entry" in out, out


def test_a_debt_entry_is_found_by_its_nth_occurrence_and_not_by_its_line(tmp_path):
    two = {"docs/a.md": declared("one.") + "\n" + declared("two.")}
    code, out = run(core_repo(tmp_path / "second", two, debt=[entry("docs/a.md", WORDS["known"], 2)]))
    assert code == 1 and "docs/a.md:1:" in out and "docs/a.md:4:" not in out, out
    shifted = {"docs/a.md": "A new first line.\n\n" + declared("one.") + "\n" + declared("two.")}
    both = [entry("docs/a.md", WORDS["known"], 1), entry("docs/a.md", WORDS["known"], 2)]
    code, out = run(core_repo(tmp_path / "shifted", shifted, debt=both))
    assert code == 0, out


def test_a_malformed_debt_entry_is_red(tmp_path):
    bad = dict(entry("docs/a.md", WORDS["known"]), closes="somewhere")
    code, out = run(core_repo(tmp_path, {"docs/a.md": declared("x.")}, debt=[bad]))
    assert code == 1 and "`closes` of a debt entry" in out, out


# ------------------------------------------------------------------------------------------------------------------ the check that cannot run
def test_a_repository_with_no_configuration_cannot_be_checked(tmp_path):
    repo = tmp_path / "bare"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    code, out = run(repo)
    assert code == 2 and "no configuration" in out, out


def test_a_missing_main_cannot_be_compared_with(tmp_path):
    repo = core_repo(tmp_path, {})
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    code, out = run(repo)
    assert code == 2 and "origin/main cannot be read" in out, out


def test_a_core_whose_rounds_cannot_be_read_cannot_be_checked(tmp_path):
    repo = core_repo(tmp_path, {"docs/a.md": declared("x.", "stock-test: tests/test_stock.py::test_the_difference_is_measured"), "tests/test_stock.py": THE_TEST,
                                ".github/workflows/ci.yml": "jobs: [not, a, mapping\n"})
    code, out = run(repo)
    assert code == 2 and "the rounds of the workflows cannot be read" in out, out


# ------------------------------------------------------------------------------------------------------------------ the two other kinds
def test_the_wrapper_kind_reads_the_rows_of_the_lists_of_suites(tmp_path):
    ref = "stock-test: tests/test_stock.py::test_the_difference_is_measured"
    rows = [{"id": "w.unit", "os": ["linux", "windows"], "tests": ["tests/test_stock.py"]}]
    config = {"kind": "wrapper", "lists": ["ci/required-suites.json"], "debt": []}
    files = {"docs/a.md": declared("x.", ref), "tests/test_stock.py": THE_TEST, "ci/required-suites.json": json.dumps(rows)}
    code, out = run(make_repo(tmp_path / "in", files, config))
    assert code == 0, out
    files["ci/required-suites.json"] = json.dumps([{"id": "w.unit", "os": ["linux"], "tests": ["tests/test_other.py"]}])
    code, out = run(make_repo(tmp_path / "out", files, config))
    assert code == 1 and "is in no round of this repository" in out, out
    files["ci/required-suites.json"] = json.dumps([{"id": "w.unit", "os": ["linux"], "tests": ["tests/test_stock.py::test_the_difference_is_measured"]}])
    code, out = run(make_repo(tmp_path / "node", files, config))
    assert code == 0, out


def test_the_series_kind_reads_the_prefixes_of_pytest_and_the_suites_of_gtest(tmp_path):
    config = {"kind": "series", "gtest_suites": "tools/gtest-suites.json",
              "python": [{"prefix": "tools/tests/", "workflow": ".github/workflows/checks.yml", "runs": "python -m pytest -q tools/tests", "systems": ["linux"]}],
              "debt": []}
    workflow = "jobs:\n  rules:\n    steps:\n      - run: python -m pytest -q tools/tests\n"
    cpp = "TEST(StealthNetwork, DeclaresOnlyIpv4) {\n}\n"
    files = {".github/workflows/checks.yml": workflow, "tools/tests/test_stock.py": THE_TEST, "src/t.cpp": cpp,
             "tools/gtest-suites.json": json.dumps([{"suite": "StealthNetwork", "windows_only": False, "linux_only": False}]),
             "docs/a.md": declared("x.", "stock-test: tools/tests/test_stock.py::test_the_difference_is_measured"),
             "docs/b.md": declared("y.", "stock-test: src/t.cpp::StealthNetwork.DeclaresOnlyIpv4")}
    code, out = run(make_repo(tmp_path / "in", files, config))
    assert code == 0, out
    files["docs/b.md"] = declared("y.", "stock-test: src/t.cpp::StealthNetwork.NoSuchCase")
    code, out = run(make_repo(tmp_path / "case", files, config))
    assert code == 1 and "no TEST, TEST_F or TEST_P(StealthNetwork, NoSuchCase)" in out, out
    files["docs/b.md"] = declared("y.", "stock-test: src/t.cpp::StealthNetwork.DeclaresOnlyIpv4")
    files["tools/gtest-suites.json"] = json.dumps([{"suite": "Other", "windows_only": False, "linux_only": False}])
    code, out = run(make_repo(tmp_path / "suite", files, config))
    assert code == 1 and "is in no round" in out, out
    files["tools/gtest-suites.json"] = json.dumps([{"suite": "StealthNetwork", "windows_only": False, "linux_only": False}])
    files[".github/workflows/checks.yml"] = "jobs:\n  rules:\n    steps:\n      # python -m pytest -q tools/tests\n      - run: echo nothing\n"
    code, out = run(make_repo(tmp_path / "workflow", files, config))
    assert code == 1 and "tools/tests/test_stock.py::test_the_difference_is_measured" in out and "is in no round" in out, out

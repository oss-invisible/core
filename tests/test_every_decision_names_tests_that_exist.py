"""Every decision of the core says what enforces it, and what it names exists.

`docs/decisions/` holds one file per rule. Each one ends its rule with an
"Enforced by" paragraph naming the tests that go red when the code breaks the
rule. A paragraph that is missing, empty, or names a test that was renamed or
never written is a rule nothing enforces, and it reads exactly like one that is
enforced. Same shape as the series' `check`: the files are read, every name is
looked up, and the verdict is a list of problems rather than a count.

What a paragraph may name, in backticks:

  * `tests/<file>.py::<test>`   a test of this repository; the file and the
                                function must exist
  * `::<test>`                  another test of the file named just before it
  * `<repository>: <path>`      a check that lives in another repository (the
                                engine's series); it cannot be looked up here
                                and is not judged

A decision with nothing to name is listed in `_NOTHING_YET` with its reason. The
list only shrinks: a rule added there is a rule declared unenforced out loud,
which is better than a paragraph that quietly says nothing.

`docs/decisions/` is read from this checkout. Where the folder is absent the
rule files have not reached this branch yet and there is nothing to read; the
negative controls below run on synthetic copies, so the check itself is proved
either way.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[1]
DECISIONS = REPO / "docs" / "decisions"

#: Decisions that declare, out loud, that nothing enforces them yet:
#: `file name -> why`. Empty today; it only shrinks.
_NOTHING_YET: dict[str, str] = {}

_SECTION = re.compile(r"^\*\*Enforced by\.\*\*(.*?)(?:\n\s*\n|\Z)", re.S | re.M)
_SPAN = re.compile(r"`([^`\n]+)`")
_TEST_REF = re.compile(r"^(tests/[\w./-]+\.py)(?:::(\w+)(?:\[.*\])?)?$")
_CONTINUATION = re.compile(r"^::(\w+)(?:\[.*\])?$")
_OTHER_REPO = re.compile(r"^[\w.-]+: \S")


def _defines(path: Path, name: str) -> bool:
    text = path.read_text(encoding="utf-8", errors="replace")
    return re.search(rf"^\s*(?:async\s+)?def {re.escape(name)}\b", text, re.M) is not None


def check_decisions(decisions: Path, repo: Path) -> list[str]:
    """Every problem found in `decisions`, each saying where, what and how to fix."""
    problems: list[str] = []
    files = sorted(decisions.glob("*.md"))
    for md in files:
        where = f"docs/decisions/{md.name}"
        found = _SECTION.search(md.read_text(encoding="utf-8"))
        if not found:
            problems.append(
                f"{where}: no 'Enforced by' paragraph. Add a line starting "
                f"'**Enforced by.**' that names the tests (`tests/<file>.py::<test>`) "
                f"that fail when the rule breaks.")
            continue
        named = 0
        last_file: Path | None = None
        for span in _SPAN.findall(found.group(1)):
            span = span.strip()
            ref = _TEST_REF.match(span)
            cont = _CONTINUATION.match(span)
            if ref:
                named += 1
                last_file = repo / ref.group(1)
                if not last_file.is_file():
                    problems.append(
                        f"{where}: names {ref.group(1)}, which does not exist. "
                        f"Fix the path, or write the test.")
                    last_file = None
                elif ref.group(2) and not _defines(last_file, ref.group(2)):
                    problems.append(
                        f"{where}: names {ref.group(1)}::{ref.group(2)}, but that file "
                        f"defines no such test. It was renamed or never written.")
            elif cont:
                named += 1
                if last_file is None:
                    problems.append(
                        f"{where}: '::{cont.group(1)}' follows no test file. Name the "
                        f"file in full: `tests/<file>.py::{cont.group(1)}`.")
                elif not _defines(last_file, cont.group(1)):
                    problems.append(
                        f"{where}: names {last_file.relative_to(repo).as_posix()}"
                        f"::{cont.group(1)}, but that file defines no such test.")
            elif _OTHER_REPO.match(span):
                named += 1      # lives in another repository; not judged here
        if named == 0 and md.name not in _NOTHING_YET:
            problems.append(
                f"{where}: the 'Enforced by' paragraph names no test. Name one, or "
                f"list this file in _NOTHING_YET of {Path(__file__).name} with the "
                f"reason, which declares the rule unenforced out loud.")
    stale = sorted(set(_NOTHING_YET) - {m.name for m in files})
    if stale and files:
        problems.append(f"_NOTHING_YET lists files that do not exist: {stale}")
    return problems


# ---------------------------------------------------------------- the real tree

def test_every_decision_names_tests_that_exist():
    if not DECISIONS.is_dir():
        # No rule files on this branch: nothing to read. The controls below
        # still prove the check.
        return
    problems = check_decisions(DECISIONS, REPO)
    assert not problems, "\n" + "\n".join(problems)


# ----------------------------------------------------- negative controls (copies)

def _repo_with(tmp_path: Path, decision_text: str | None, tests: dict[str, str]) -> Path:
    (tmp_path / "tests").mkdir()
    for name, body in tests.items():
        (tmp_path / "tests" / name).write_text(body, encoding="utf-8")
    folder = tmp_path / "docs" / "decisions"
    folder.mkdir(parents=True)
    if decision_text is not None:
        (folder / "x-01-a-rule.md").write_text(decision_text, encoding="utf-8")
    return tmp_path


_TESTS = {"test_a.py": "def test_one():\n    pass\n\n\ndef test_two():\n    pass\n"}


def _problems(tmp_path, decision_text, tests=None):
    repo = _repo_with(tmp_path, decision_text, _TESTS if tests is None else tests)
    return check_decisions(repo / "docs" / "decisions", repo)


def test_a_decision_that_names_tests_that_exist_is_green(tmp_path):
    text = ("# x-01\n\n**Rule.** r.\n\n**Enforced by.** `tests/test_a.py::test_one` fails "
            "when a. `::test_two` fails when b. `other_repo: dir/x.cpp` fails when c.\n\n"
            "**Why.** w.\n")
    assert _problems(tmp_path, text) == []


def test_a_decision_without_the_section_is_red(tmp_path):
    problems = _problems(tmp_path, "# x-01\n\n**Rule.** r.\n\n**Why.** w.\n")
    assert len(problems) == 1 and "no 'Enforced by' paragraph" in problems[0]


def test_a_section_that_names_no_test_is_red(tmp_path):
    problems = _problems(tmp_path, "# x\n\n**Enforced by.** nothing yet.\n\n**Why.** w.\n")
    assert len(problems) == 1 and "names no test" in problems[0]


def test_a_test_function_that_does_not_exist_is_red(tmp_path):
    text = "# x\n\n**Enforced by.** `tests/test_a.py::test_renamed` fails when a.\n"
    problems = _problems(tmp_path, text)
    assert len(problems) == 1 and "defines no such test" in problems[0]


def test_a_test_file_that_does_not_exist_is_red(tmp_path):
    text = "# x\n\n**Enforced by.** `tests/test_gone.py::test_one` fails when a.\n"
    problems = _problems(tmp_path, text)
    assert len(problems) == 1 and "does not exist" in problems[0]


def test_a_continuation_names_a_test_of_the_file_before_it(tmp_path):
    text = "# x\n\n**Enforced by.** `tests/test_a.py::test_one` and `::test_missing`.\n"
    problems = _problems(tmp_path, text)
    assert len(problems) == 1 and "test_a.py::test_missing" in problems[0]


def test_a_continuation_with_no_file_before_it_is_red(tmp_path):
    problems = _problems(tmp_path, "# x\n\n**Enforced by.** `::test_one` fails.\n")
    assert any("follows no test file" in p for p in problems)


def test_a_decision_declared_nothing_yet_is_not_red_and_is_named(tmp_path, monkeypatch):
    monkeypatch.setitem(_NOTHING_YET, "x-01-a-rule.md", "no test can see it yet")
    text = "# x\n\n**Enforced by.** nothing yet.\n"
    assert _problems(tmp_path, text) == []


def test_the_real_decisions_survive_the_controls(tmp_path):
    """The negative controls on the real files: copy them, break one, see red."""
    if not DECISIONS.is_dir():
        return
    copy = tmp_path / "decisions"
    copy.mkdir()
    for md in DECISIONS.glob("*.md"):
        (copy / md.name).write_text(md.read_text(encoding="utf-8"), encoding="utf-8")
    assert check_decisions(copy, REPO) == []
    victim = sorted(copy.glob("*.md"))[0]
    victim.write_text(_SECTION.sub("", victim.read_text(encoding="utf-8")), encoding="utf-8")
    assert any(victim.name in p and "no 'Enforced by'" in p
               for p in check_decisions(copy, REPO))

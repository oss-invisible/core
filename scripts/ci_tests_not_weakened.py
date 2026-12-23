#!/usr/bin/env python3
"""CI tests not weakened - a pull request does not weaken the tests that exist (stdlib only, Python >= 3.11).

Rule: "a test is not weakened to make it pass: a red that is right is closed by fixing the product". This check of the server imposes it
(the `tests-not-weakened` step of the `regressions-prove` job of .github/workflows/ci.yml; tested by tests/test_ci_tests_not_weakened.py).

    ci_tests_not_weakened.py --root <repo> --base <sha> --head <sha> [--labels <json list>]

It reads, from git alone, the .py files under tests/ that the change modifies, deletes, renames or adds (merge base of --base and --head
against --head), and is red when:
  - a test that stays (the same `test_*` function, by class and name, of the same file, followed through a rename) has fewer assertions;
  - the assertions of the changed files are fewer in total than they were;
  - a skip or an xfail appears in a test that stays, or outside the tests of a file that was there, or in a conftest.py, new ones included;
    a new test, test class or file may carry its own, unless a test that was there is gone from its file (it could be that test, renamed or moved);
  - an assertion is gone and the same one is there with only a number changed (a threshold widened, an expected value replaced).
An assertion is an `assert` (each operand of its `and` counts), a call of `raises` or `warns`, or a method whose name starts with `assert`.

WHAT IT CANNOT CALL RED it lists, green or red, under the title `assertions changed, for the judge`: every assertion that is gone or
replaced, by test, with the file and the line before and after (another expected value, `==` turned into `>=`, `assert True` in its place).

A TEST THAT WAS WRONG (against its source: retail, stock Firefox, the formula) is corrected with the label `test-corrected-from-source`,
read from the event payload, with the source written in the card of the pull request. Only the pm sets the label, and the pm is the one who
merges. No file in the branch can exempt a change, because nothing here reads one. A label put on after the run is read on the next push.

Exit codes: 0 green or accepted by the label; 1 red; 2 the check could not be made (a sha git does not know, a test file that does not
parse, a label list that is not JSON): red too.
"""
from __future__ import annotations

import argparse
import ast
import collections
import difflib
import json
import subprocess
import sys
import warnings

LABEL = "test-corrected-from-source"
MARKS = {"skip", "skipif", "xfail", "flaky"}  # pytest.mark.<name>
CALLS = {"pytest.skip", "pytest.xfail", "pytest.importorskip", "self.skipTest"}
UNITTEST = {"unittest.skip", "unittest.skipIf", "unittest.skipUnless", "unittest.expectedFailure"}
TITLE = "assertions changed, for the judge"
RULE = "a test is not weakened to make it pass (.claude/rules/test.md)"


class CannotJudge(Exception):
    """The check could not be made: exit 2."""


def _git(root: str, *args: str) -> str:
    done = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        raise CannotJudge("git %s exited %d: %s" % (" ".join(args), done.returncode, done.stderr.strip()[-300:]))
    return done.stdout


def _dotted(node: ast.AST) -> str:
    """`a.b.c` for a chain of names, else ""."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def written(node: ast.AST) -> list[tuple[int, int, str, str]]:
    """The assertions under `node` in the order of the source: (line, column, the assertion, the line as it is shown to a reader)."""
    found = []
    for n in ast.walk(node):
        if isinstance(n, ast.Assert):
            parts = n.test.values if isinstance(n.test, ast.BoolOp) and isinstance(n.test.op, ast.And) else [n.test]
            found += [(x.lineno, x.col_offset, ast.unparse(x), "assert " + ast.unparse(x)) for x in parts]
        elif isinstance(n, ast.Call):
            name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            if name in ("raises", "warns") or (name.startswith("assert") and isinstance(n.func, ast.Attribute)):
                found.append((n.lineno, n.col_offset, ast.unparse(n), ast.unparse(n)))
    return sorted(found)


def changed(old_path: str, new_path: str, old: ast.AST | None, new: ast.AST | None) -> list[str]:
    """The assertions of `old` that are gone or replaced in `new`, test by test (a test that only moved in its file shows nothing)."""
    def by_test(tree):
        if tree is None:
            return {}
        groups = {name: written(node) for name, node in tests_of(tree).items()}
        inside = {a for group in groups.values() for a in group}
        groups[""] = [a for a in written(tree) if a not in inside]
        return groups
    had, has = by_test(old), by_test(new)
    lines = []
    for name in sorted(had):
        before, after = had[name], has.get(name, [])
        matcher = difflib.SequenceMatcher(None, [a[2] for a in before], [a[2] for a in after], autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag not in ("replace", "delete"):
                continue
            lines += ["  before %s:%d  %s" % (old_path, a[0], a[3]) for a in before[i1:i2]]
            lines += ["  after  %s:%d  %s" % (new_path, a[0], a[3]) for a in after[j1:j2]] or ["  after  %s  (removed)" % new_path]
    return lines


def facts(node: ast.AST) -> tuple[collections.Counter, int]:
    """(the assertions under `node`, as source text; how many skip or xfail markers and calls it holds). A variable called `skip` is none."""
    asserts, skips = collections.Counter(a[2] for a in written(node)), 0
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            skips += _dotted(n.func) in CALLS
        if isinstance(n, ast.ImportFrom) and n.module in ("pytest", "unittest"):
            skips += sum(a.name.startswith("skip") or a.name in ("xfail", "importorskip", "expectedFailure") for a in n.names)
        if isinstance(n, ast.Attribute):
            chain = _dotted(n)
            skips += chain in UNITTEST or (chain.startswith("pytest.mark.") and chain.count(".") == 2 and n.attr in MARKS)
    return asserts, skips


def tests_of(tree: ast.AST, inside: str = "") -> dict[str, ast.AST]:
    """The `test_*` functions of a module by qualified name (`TestClass.test_name`)."""
    found = {}
    for n in getattr(tree, "body", []):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_"):
            found[inside + n.name] = n
        elif isinstance(n, ast.ClassDef):
            found.update(tests_of(n, inside + n.name + "."))
    return found


def classes_of(tree: ast.AST, inside: str = "") -> dict[str, ast.ClassDef]:
    """The classes of a module by qualified name."""
    found = {}
    for n in getattr(tree, "body", []):
        if isinstance(n, ast.ClassDef):
            found[inside + n.name] = n
            found.update(classes_of(n, inside + n.name + "."))
    return found


def only_tests(tree: ast.Module, node: ast.ClassDef) -> bool:
    """A class of tests (`Test*` or a `TestCase`, with a `test_*`) that the rest of the module does not name: its skips reach no other test."""
    a_test_class = node.name.startswith("Test") or any(_dotted(base).endswith("TestCase") for base in node.bases)
    inner = {id(n) for n in ast.walk(node)}
    named = any(isinstance(n, ast.Name) and n.id == node.name and id(n) not in inner for n in ast.walk(tree))
    return a_test_class and bool(tests_of(node)) and not named


def shape(assertion: str) -> str:
    """The assertion with every number replaced by 0: two assertions of one shape differ only in numbers."""
    class Zero(ast.NodeTransformer):
        def visit_Constant(self, node):
            number = isinstance(node.value, (int, float)) and not isinstance(node.value, bool)
            return ast.Constant(0) if number else node
    return ast.unparse(Zero().visit(ast.parse(assertion, mode="eval")))


def _read(root: str, sha: str, path: str) -> ast.Module:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(_git(root, "show", "%s:%s" % (sha, path)))
    except SyntaxError as exc:
        raise CannotJudge("%s at %s does not parse: %s" % (path, sha[:12], exc)) from None


def judge(root: str, base: str, head: str, rewritten: list[str]) -> list[str]:
    """What the change weakens, one line each; empty when nothing. `rewritten` receives the assertions gone or replaced, for the judge."""
    base = _git(root, "merge-base", base, head).strip()
    listed = _git(root, "diff", "--name-status", "-M", base, head, "--", "tests").splitlines()
    old_all, new_all = collections.Counter(), collections.Counter()
    fewer, skipped = [], []
    gone, fresh = False, []  # a test that was there is gone; the files whose new tests or classes skip
    for row in filter(None, listed):
        columns = row.split("\t")
        status, old, new = columns[0][0], columns[1], columns[-1]
        trees = {}
        for side, path, sha, everything in (("old", old, base, old_all), ("new", new, head, new_all)):
            if (side == "old" and status == "A") or (side == "new" and status == "D") or not path.endswith(".py"):
                continue
            trees[side] = _read(root, sha, path)
            everything.update(facts(trees[side])[0])
        if status == "A" and new.rsplit("/", 1)[-1] == "conftest.py" and "new" in trees:
            trees["old"] = ast.Module(body=[], type_ignores=[])  # a new conftest.py reaches the tests that are there
        rewritten += changed(old, new, trees.get("old"), trees.get("new"))
        if len(trees) < 2:
            # A new file weakens nothing by itself; a deleted one is in the totals.
            gone = gone or bool(tests_of(trees.get("old")))
            if "new" in trees and facts(trees["new"])[1]:
                fresh.append(new)
            continue
        had, has = tests_of(trees["old"]), tests_of(trees["new"])
        gone = gone or bool(had.keys() - has.keys())
        outside = {}
        for side, tests in (("old", had), ("new", has)):
            outside[side] = facts(trees[side])[1] - sum(facts(n)[1] for n in tests.values())
        added_classes = classes_of(trees["new"]).keys() - classes_of(trees["old"]).keys()
        of_classes = 0  # the markers of the test classes that were not there, their tests aside; a conftest.py has none
        for name, node in classes_of(trees["new"]).items():
            conftest = new.rsplit("/", 1)[-1] == "conftest.py"
            if name in added_classes and name.rpartition(".")[0] not in added_classes and not conftest and only_tests(trees["new"], node):
                of_classes += facts(node)[1] - sum(facts(n)[1] for n in tests_of(node).values())
        outside["new"] -= of_classes
        if of_classes or any(facts(has[name])[1] for name in has.keys() - had.keys()):
            fresh.append(new)
        for name in sorted(had.keys() & has.keys()):
            (old_asserts, old_skips), (new_asserts, new_skips) = facts(had[name]), facts(has[name])
            if sum(new_asserts.values()) < sum(old_asserts.values()):
                fewer.append("the test %s::%s stays with %d assertions, it had %d" % (new, name, sum(new_asserts.values()), sum(old_asserts.values())))
            if new_skips > old_skips:
                skipped.append("a skip or an xfail appears in the test %s::%s" % (new, name))
        if outside["new"] > outside["old"]:
            skipped.append("a skip or an xfail appears outside the tests of %s" % new)
    found = fewer
    if sum(new_all.values()) < sum(old_all.values()):
        found.append("the changed test files hold %d assertions, they held %d" % (sum(new_all.values()), sum(old_all.values())))
    found += skipped
    if gone:
        found += ["a skip or an xfail appears in a new test of %s, and a test that was there is gone" % path for path in fresh]
    lost, got = old_all - new_all, new_all - old_all
    by_shape = collections.defaultdict(list)
    for assertion in sorted(got):
        by_shape[shape(assertion)].append(assertion)
    found += ["only a number changed: `assert %s` is now `assert %s`" % (assertion, by_shape[shape(assertion)][0])
              for assertion in sorted(lost) if shape(assertion) in by_shape]
    return found


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", required=True)
    ap.add_argument("--labels", default=None, help="a JSON list of the names of the labels of the pull request (else the environment's LABELS)")
    args = ap.parse_args(argv)
    import os
    text = args.labels if args.labels is not None else os.environ.get("LABELS") or "[]"
    try:
        labels = json.loads(text)
        if not (labels is None or isinstance(labels, list)):
            raise CannotJudge("the label list is not a list: %r" % text)
        rewritten: list[str] = []
        found = judge(args.root, args.base, args.head, rewritten)
    except (CannotJudge, ValueError) as exc:
        print("FAIL the check could not be made: %s" % exc)
        return 2
    print(TITLE)
    print("\n".join(rewritten) or "  none")
    if not found:
        print("ok: no test that exists is weakened by this change")
        return 0
    accepted = LABEL in (labels or [])
    for line in found:
        print("%s %s" % ("accepted by the label %s:" % LABEL if accepted else "FAIL", line))
    if accepted:
        return 0
    print("Fix: give the test its assertions back and fix the product. A test that was wrong against its source is corrected with the label "
          "%s, which only the pm sets, and the source in the card of the pull request. Rule: %s" % (LABEL, RULE))
    return 1


if __name__ == "__main__":
    sys.exit(main())

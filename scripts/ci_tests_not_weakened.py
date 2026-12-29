#!/usr/bin/env python3
"""CI tests not weakened - a pull request does not weaken the tests that exist (stdlib only, Python >= 3.11).

Rule: "a test is not weakened to make it pass: a red that is right is closed by fixing the product". This check of the server imposes it
(the `tests-not-weakened` step of the `regressions-prove` job of .github/workflows/ci.yml; tested by tests/test_ci_tests_not_weakened.py).

    ci_tests_not_weakened.py --root <repo> --base <sha> --head <sha> [--labels <json list>]

It reads, from git alone, the .py files under tests/ that the change modifies, deletes, renames or adds (merge base of --base and --head
against --head), and is red when:
  - a test that stays (the same `test_*` function, by class and name, of the same file, followed through a rename) has fewer assertions;
  - the assertions of the changed files are fewer in total than they were;
  - a test is gone, whatever the totals say, and no test the change adds is the same test under another name or in another file: the same
    body, decorators and arguments (a docstring aside), the same definitions of its file where its parameters come from, the same definitions
    its body uses where both files hold them, no skip around it that was not around the one that is gone, and in a file and class pytest
    collects;
  - a test that stays, or a fixture of a conftest.py, has fewer cases: the values of its `parametrize` and of the `params` of the fixtures it
    uses, counted where the file itself lists them; a list the file no longer says in full is red too;
  - a test is taken out of collection (`collect_ignore`, `pytest_ignore_collect`, `__test__ = False`), counted with the skips below;
  - a skip or an xfail appears in a test that stays, or outside the tests of a file that was there, or in a conftest.py, new ones included;
    a new test, test class or file may carry its own, unless a test that was there is gone (as above: it could be that test, changed);
  - an assertion is gone and the same one is there with only a number changed (a threshold widened, an expected value replaced).
An assertion is an `assert` (each operand of its `and` counts), a call of `raises` or `warns`, or a method whose name starts with `assert`.

WHAT IT CANNOT CALL RED it lists, green or red, under the title `assertions changed, for the judge`: every assertion that is gone or
replaced, by test, with the file and the line before and after (another expected value, `==` turned into `>=`, `assert True` in its place).

LEFT TO THE JUDGE (judgement, not a check). Every test that was there and that the change touches gets a line `JUDGE <file>::<test> ...`,
which turns nothing red: its code changes, it moved, what its file holds around the tests changes and it uses it, it uses a helper of
tests/ that changes, or its cases come from code or another module that changes. A conftest.py and a file of tests/ that is not code are
named in one line each. A test that was weakened in a way the counts above do not see is read there.

WHAT IT CANNOT DO. The code a change puts under judgment runs in the same process as the tests, so this check does not stop code written
to deceive them. A reader of the diff does.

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
import copy
import difflib
import json
import math
import subprocess
import sys
import warnings

LABEL = "test-corrected-from-source"
MARKS = {"skip", "skipif", "xfail", "flaky"}  # pytest.mark.<name>
CALLS = {"pytest.skip", "pytest.xfail", "pytest.importorskip", "self.skipTest"}
UNITTEST = {"unittest.skip", "unittest.skipIf", "unittest.skipUnless", "unittest.expectedFailure"}
IGNORE = {"collect_ignore", "collect_ignore_glob"}
TITLE = "assertions changed, for the judge"
RULE = "a test is not weakened to make it pass (.claude/rules/test.md)"


class CannotJudge(Exception):
    """The check could not be made: exit 2."""


def _git(root: str, *args: str, good: tuple[int, ...] = (0,)) -> str:
    done = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if done.returncode not in good:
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
    return collections.Counter(a[2] for a in written(node)), skips_in(node)


def skips_in(node: ast.AST) -> int:
    """How many skip or xfail markers and calls `node` holds, and how many lines that take a test out of collection."""
    skips = 0
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            skips += n.id in IGNORE
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            skips += n.name == "pytest_ignore_collect"
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and n.value.value is False:
            skips += any(_dotted(target).rsplit(".", 1)[-1] == "__test__" for target in n.targets)
        if isinstance(n, ast.Call):
            skips += _dotted(n.func) in CALLS
        if isinstance(n, ast.ImportFrom) and n.module in ("pytest", "unittest"):
            skips += sum(a.name.startswith("skip") or a.name in ("xfail", "importorskip", "expectedFailure") for a in n.names)
        if isinstance(n, ast.Attribute):
            chain = _dotted(n)
            skips += chain in UNITTEST or (chain.startswith("pytest.mark.") and chain.count(".") == 2 and n.attr in MARKS)
    return skips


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


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def collected_file(path: str) -> bool:
    """pytest collects the tests of this file (its default `python_files`)."""
    name = path.rsplit("/", 1)[-1]
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def as_written(node: ast.AST) -> str:
    """The code of a definition, its docstring aside: what two copies of it must share."""
    node = copy.copy(node)
    body = getattr(node, "body", None)
    if isinstance(node, (*FUNCTIONS, ast.ClassDef)) and body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
        node.body = body[1:]
    return ast.dump(node)


def definitions(body: list[ast.stmt]) -> dict[str, list[ast.stmt]]:
    """What a module or a class defines for its tests to use: helpers, fixtures, classes that are not tests and values, by name."""
    found = collections.defaultdict(list)
    for n in body:
        if isinstance(n, (*FUNCTIONS, ast.ClassDef)):
            if not n.name.startswith(("test_", "Test")):
                found[n.name].append(n)
        elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            for target in n.targets if isinstance(n, ast.Assign) else [n.target]:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        found[name.id].append(n)
    return found


def reached(names: set[str], defined: dict) -> set[str]:
    """The names of `defined` that these names lead to, through the definitions themselves."""
    found, todo = set(), list(names)
    while todo:
        name = todo.pop()
        if name in defined and name not in found:
            found.add(name)
            for node in defined[name]:
                todo += [n.id for n in ast.walk(node) if isinstance(n, ast.Name)]
                todo += [a.arg for n in ast.walk(node) if isinstance(n, ast.arguments) for a in n.args]
    return found


def parametrized(node: ast.AST) -> list[ast.expr | None]:
    """The values of every `parametrize` written in `node` (a decorator or a `pytestmark`)."""
    return [n.args[1] if len(n.args) > 1 else next((k.value for k in n.keywords if k.arg == "argvalues"), None)
            for n in ast.walk(node) if isinstance(n, ast.Call) and _dotted(n.func).endswith("mark.parametrize")]


def fixture_of(node: ast.AST) -> tuple[ast.expr | None, bool] | None:
    """(its `params` or None, whether it is autouse) for a fixture, else None."""
    for d in getattr(node, "decorator_list", []):
        if _dotted(d.func if isinstance(d, ast.Call) else d).rsplit(".", 1)[-1] == "fixture":
            said = {k.arg: k.value for k in getattr(d, "keywords", [])}
            return said.get("params"), isinstance(said.get("autouse"), ast.Constant) and bool(said["autouse"].value)
    return None


def written_over(tree: ast.Module, name: str) -> bool:
    """The value of `name` is changed where it stands, after it is written."""
    for n in ast.walk(tree):
        if isinstance(n, (ast.Attribute, ast.Subscript)) and isinstance(n.value, ast.Name) and n.value.id == name:
            if isinstance(n, ast.Attribute) and n.attr not in ("items", "keys", "values", "get", "index", "count"):
                return True
            if isinstance(n, ast.Subscript) and not isinstance(n.ctx, ast.Load):
                return True
    return False


def value_of(node: ast.expr, defined: dict) -> str:
    """A value as the file writes it, with what the file defines for the names in it."""
    names = reached({n.id for n in ast.walk(node) if isinstance(n, ast.Name)}, defined)
    return ast.dump(node) + "".join(as_written(d) for name in sorted(names) for d in defined[name])


def values_of(values: ast.expr | None, tree: ast.Module, defined: dict, seen: tuple = ()) -> collections.Counter | None:
    """The values `values` gives, each with how many times, where the file itself says them; None where it does not."""
    if isinstance(values, (ast.List, ast.Tuple, ast.Set)):
        found = collections.Counter()
        for e in values.elts:
            if not isinstance(e, ast.Starred):
                found[value_of(e, defined)] += 1
                continue
            part = values_of(e.value, tree, defined, seen)
            if part is None:
                return None
            found.update(part)
        return found
    if isinstance(values, ast.Dict):
        if None in values.keys:
            return None
        return collections.Counter(value_of(k, defined) + value_of(v, defined) for k, v in zip(values.keys, values.values))
    if isinstance(values, ast.BinOp) and isinstance(values.op, ast.Add):
        parts = [values_of(side, tree, defined, seen) for side in (values.left, values.right)]
        return None if None in parts else parts[0] + parts[1]
    if isinstance(values, ast.Name):
        made = defined.get(values.id, [])
        if values.id in seen or len(made) != 1 or not isinstance(made[0], (ast.Assign, ast.AnnAssign)) or written_over(tree, values.id):
            return None
        return values_of(made[0].value, tree, defined, (*seen, values.id))
    if isinstance(values, ast.Call):
        if _dotted(values.func) in ("list", "tuple", "sorted", "reversed", "enumerate") and values.args:
            return values_of(values.args[0], tree, defined, seen)
        if isinstance(values.func, ast.Attribute) and values.func.attr in ("items", "keys", "values"):
            return values_of(values.func.value, tree, defined, seen)
        if _dotted(values.func) == "range" and values.args and all(isinstance(a, ast.Constant) and isinstance(a.value, int) for a in values.args):
            return collections.Counter({ast.dump(values): len(range(*[a.value for a in values.args]))})
    return None


def number(values: collections.Counter | None) -> int | None:
    return None if values is None else sum(values.values())


def fewer_cases(what: str, had: int | None, has: int | None) -> list[str]:
    """The line that says `what` lost cases, if it did; a count of None is one the file does not say."""
    if had is None or (has is None and had <= 1):
        return []
    if has is None:
        return ["%s had %d cases, and the file no longer says how many it has" % (what, had)]
    return ["%s stays with %d cases, it had %d" % (what, has, had)] if has < had else []


def fixtures_of(tree: ast.Module) -> dict[str, tuple[int | None, collections.Counter]]:
    """The cases every fixture of a module gives, by name: how many and which (one without `params` gives one)."""
    found, defined = {}, definitions(tree.body)
    for name, nodes in defined.items():
        for node in nodes:
            fixture = fixture_of(node)
            if fixture:
                values = collections.Counter() if fixture[0] is None else values_of(fixture[0], tree, defined)
                found[name] = (1 if fixture[0] is None else number(values), values or collections.Counter())
    return found


def unsaid(before: tuple, after: tuple) -> str | None:
    """Why the judge is to look at cases that are not red, given how many and which they were and are; None if the count says it all."""
    if before[0] is None or after[0] is None:
        return "takes its cases from code or another module, they are not counted"
    if before[1] - after[1]:
        return "has no fewer cases than before, and a value of them is gone or replaced"
    return None


def sources(tree: ast.Module, name: str, node: ast.AST) -> tuple:
    """What gives a test its cases: (the classes around it, its decorators and theirs, what its file and they define, the hooks of the
    module, the names of those definitions its parameters come from, the expressions of its values)."""
    classes = [classes_of(tree)[".".join(name.split(".")[:depth])] for depth in range(1, len(name.split(".")))]
    decorators = [d for owner in (*classes, node) for d in owner.decorator_list]
    defined = definitions(tree.body)
    for c in classes:
        defined.update(definitions(c.body))
    arguments = {a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)}
    hooks = [n for n in tree.body if (isinstance(n, FUNCTIONS) and n.name == "pytest_generate_tests")
             or (n in defined.get("pytestmark", []) and ("parametrize" in ast.dump(n) or "usefixtures" in ast.dump(n)))]
    named = {n.id for d in [*decorators, *hooks] for n in ast.walk(d) if isinstance(n, ast.Name)} | arguments
    named |= {n.value for d in [*decorators, *hooks] for call in ast.walk(d) if isinstance(call, ast.Call) and _dotted(call.func).endswith("usefixtures")
              for n in call.args if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    parameters = reached(named, defined)
    marks = [n for body in (tree.body, *(c.body for c in classes)) for n in definitions(body).get("pytestmark", [])]
    values = [v for d in (*decorators, *marks) for v in parametrized(d)]
    for fixture_name, nodes in defined.items():
        for fixture in filter(None, map(fixture_of, nodes)):
            if fixture[0] is not None and (fixture_name in parameters or fixture[1]):
                values.append(fixture[0])
    return classes, decorators, defined, hooks, parameters, values


def modules(path: str) -> set[str]:
    """The names a .py file is imported by: its dotted path, the one under src/, tests/ or scripts/, and the packages that hold it."""
    parts = path[:-3].split("/")
    parts = parts[:-1] if parts[-1] == "__init__" else parts
    found = {".".join(parts)}
    if len(parts) > 1 and parts[0] in ("src", "tests", "scripts"):
        found.add(".".join(parts[1:]))
        if parts[0] != "src":
            found.add(parts[-1])
    found |= {name.rpartition(".")[0] for name in found}
    return found - {"", "src", "tests", "scripts"}


def imported(tree: ast.Module, existing: set[str]) -> dict[str, set[str]]:
    """The modules every imported name of a file may come from. `existing` are the modules of the repository: `from pkg import x` is the
    module `pkg.x` where there is one, else a name `pkg` gives, from wherever it takes it."""
    found = collections.defaultdict(set)
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                found[a.asname or a.name.split(".")[0]].add(a.name.removeprefix("tests."))
        elif isinstance(n, ast.ImportFrom):
            module = "" if n.module == "tests" else (n.module or "").removeprefix("tests.")
            for a in n.names:
                inner = (module + "." + a.name).lstrip(".")
                found[a.asname or a.name] |= {inner} if inner in existing else {module, inner}
    return found


def takes_from(expressions: list, defined: dict, names: set[str]) -> bool:
    """These expressions lead to one of `names`, through the definitions of the file."""
    direct = {n.id for e in expressions if e is not None for n in ast.walk(e) if isinstance(n, ast.Name)}
    through = {n.id for name in reached(direct, defined) for d in defined[name] for n in ast.walk(d) if isinstance(n, ast.Name)}
    return bool((direct | through) & names)


def from_a_touched_module(root: str, base: str, head: str) -> list[str]:
    """The tests, fixtures and hooks under tests/ whose cases are imported from a module the change touches."""
    paths = _git(root, "diff", "--name-only", "--no-renames", base, head).splitlines()
    touched = set().union(*(modules(path) for path in paths if path.endswith(".py")))
    if not touched:
        return []
    listed = _git(root, "grep", "-l", "-F", "-e", "parametrize", "-e", "params", "-e", "pytest_generate_tests", head, "--", "tests", good=(0, 1))
    tracked = _git(root, "ls-tree", "-r", "--name-only", head).splitlines()
    existing = set().union(*(modules(path) for path in tracked if path.endswith(".py")))
    found, words = [], {name.rpartition(".")[2] for name in touched}
    candidates = [path for path in (row.partition(":")[2] for row in listed.splitlines())
                  if path.endswith(".py") and (path.rsplit("/", 1)[-1] == "conftest.py" or collected_file(path))]
    for path, text in zip(candidates, _texts(root, head, candidates)):
        if not any(word in text for word in words):  # it names no touched module: not worth reading
            continue
        conftest = path.rsplit("/", 1)[-1] == "conftest.py"
        tree = _parse(text, head, path)
        names = {name for name, origins in imported(tree, existing).items() if origins & touched}
        if not names:
            continue
        for name, node in tests_of(tree).items():
            _, _, defined, hooks, _, values = sources(tree, name, node)
            if takes_from([*values, *hooks], defined, names):
                found.append("%s::%s" % (path, name))
        if conftest:
            defined = definitions(tree.body)
            for name, nodes in defined.items():
                if takes_from([fixture[0] for fixture in filter(None, map(fixture_of, nodes))], defined, names):
                    found.append("the fixture %s of %s" % (name, path))
            if takes_from(defined.get("pytest_generate_tests", []), defined, names):
                found.append("the pytest_generate_tests of %s" % path)
    return found


#: What a module binds that reaches every test of it without being named.
REACHING = IGNORE | {"pytestmark", "__test__", "pytest_plugins"}


def around_tests(tree: ast.Module) -> tuple[collections.Counter, dict]:
    """What a module holds around its tests, one entry by statement and by imported name, keyed by (class of tests or "", code); and for
    each the names it binds, None where it reaches every test of its scope without being named."""
    found: collections.Counter = collections.Counter()
    bound: dict = {}

    def put(scope: str, code: str, names: set[str] | None) -> None:
        found[scope, code] += 1
        bound[scope, code] = names

    def walk(body: list[ast.stmt], scope: str) -> None:
        for at, n in enumerate(body):
            if not at and isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
                continue
            if isinstance(n, FUNCTIONS) and n.name.startswith("test_"):
                continue
            if isinstance(n, ast.ClassDef) and n.name.startswith("Test"):
                inner = scope + n.name + "."
                put(inner, "class %s %s %s" % (ast.dump(ast.Tuple(n.decorator_list)), ast.dump(ast.Tuple(n.bases)), len(n.keywords)), None)
                walk(n.body, inner)
                continue
            names: set[str] | None = None
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                for a in n.names:
                    where = "." * getattr(n, "level", 0) + (getattr(n, "module", "") or "")
                    put(scope, "import %s %s %s" % (where, a.name, a.asname), None if a.name == "*" else {a.asname or a.name.split(".")[0]})
                continue
            if isinstance(n, (*FUNCTIONS, ast.ClassDef)):
                fixture = fixture_of(n)
                said = {k.value.value for d in n.decorator_list for k in getattr(d, "keywords", [])
                        if k.arg == "name" and isinstance(k.value, ast.Constant)}
                if not (n.name.startswith("pytest_") or (fixture and fixture[1]) or scope):
                    names = {n.name} | said
            elif isinstance(n, (ast.Assign, ast.AnnAssign)):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                plain = all(isinstance(x, (ast.Name, ast.Tuple, ast.List, ast.Store)) for t in targets for x in ast.walk(t))
                written_names = {x.id for t in targets for x in ast.walk(t) if isinstance(x, ast.Name)}
                if plain and not written_names & REACHING and not scope:
                    names = written_names
            put(scope, as_written(n), names)

    walk(tree.body, "")
    return found, bound


def used_by(node: ast.AST, defined: dict) -> set[str]:
    """The names a test uses: its own, its arguments, and what the definitions of its file lead them to."""
    direct = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} | {a.arg for n in ast.walk(node) if isinstance(n, ast.arguments)
                                                                        for a in (*n.posonlyargs, *n.args, *n.kwonlyargs)}
    direct |= {x.value for x in ast.walk(node) if isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value in defined}
    through = {n.id for name in reached(direct, defined) for d in defined[name] for n in ast.walk(d) if isinstance(n, ast.Name)}
    return direct | through


def touched_in_file(path: str, old: ast.Module, new: ast.Module) -> dict[str, str]:
    """The tests that stay in a file the change modifies and that it touches, each with why."""
    had, has = tests_of(old), tests_of(new)
    stays = had.keys() & has.keys()
    found = {name: "changes its code" for name in stays if as_written(had[name]) != as_written(has[name])}
    (before, names_before), (after, names_after) = around_tests(old), around_tests(new)
    defined = definitions(new.body)
    uses = {name: used_by(has[name], defined) for name in stays}
    for key in (before - after) + (after - before):
        names = names_after[key] if key in names_after else names_before[key]
        for name in stays:
            if name.startswith(key[0]) and (names is None or names & uses[name]):
                found.setdefault(name, "is in a file that changes around it, in what it uses or what reaches every test")
    return {"%s::%s" % (path, name): why for name, why in found.items()}


def from_a_touched_helper(root: str, base: str, head: str, helpers: list[str]) -> dict[str, str]:
    """The tests that use a module of tests/ the change modifies, through other helpers too."""
    if not helpers:
        return {}
    there = set(_git(root, "ls-tree", "-r", "--name-only", base, "--", "tests").splitlines())
    tracked = _git(root, "ls-tree", "-r", "--name-only", head).splitlines()
    existing = set().union(*(modules(path) for path in tracked if path.endswith(".py")))
    candidates = [path for path in tracked if path.startswith("tests/") and path.endswith(".py")]
    texts = dict(zip(candidates, _texts(root, head, candidates)))
    touched = set().union(*(modules(path) for path in helpers))
    found: dict[str, str] = {}
    seen: set[str] = set(helpers)
    while True:
        words = {name.rpartition(".")[2] for name in touched}
        reached_now = [path for path in candidates if path not in seen and any(word in texts[path] for word in words)]
        grew = False
        for path in reached_now:
            tree = _parse(texts[path], head, path)
            names = {name for name, origins in imported(tree, existing).items() if origins & touched}
            if not names:
                continue
            seen.add(path)
            if not collected_file(path):
                if path.rsplit("/", 1)[-1] != "conftest.py":
                    touched |= modules(path)
                    grew = True
                continue
            if path not in there:
                continue
            defined = definitions(tree.body)
            everywhere = any(isinstance(n, (ast.Expr, ast.If, ast.With, ast.Try))
                             and names & {x.id for x in ast.walk(n) if isinstance(x, ast.Name)} for n in tree.body)
            for name, node in tests_of(tree).items():
                if everywhere or names & used_by(node, defined):
                    found["%s::%s" % (path, name)] = "uses a helper of tests/ that this change modifies"
        if not grew:
            return found


class Test:
    """One test as a test that must be the same as another: its code, what gives it its parameters, what it uses and what skips it."""

    def __init__(self, tree: ast.Module, path: str, name: str, node: ast.AST):
        self.path, self.name = path, name
        classes, decorators, defined, hooks, parameters, values = sources(tree, name, node)
        self.collected = collected_file(path) and all(
            c.name.startswith("Test") or any(_dotted(base).endswith("TestCase") for base in c.bases) for c in classes)
        code = copy.copy(node)
        code.name = "_"
        if classes and code.args.args and code.args.args[0].arg == "self":  # a function moved into a class of tests gains only this
            code.args = copy.copy(code.args)
            code.args.args = code.args.args[1:]
        self.code = (as_written(code), tuple(ast.dump(d) for c in classes for d in c.decorator_list))
        counts = [values_of(v, tree, defined) for v in values]
        generated = any(isinstance(n, FUNCTIONS) for n in hooks)
        self.cases = None if generated or None in counts else math.prod(map(number, counts))
        self.values = sum((c for c in counts if c is not None), collections.Counter())
        used = parameters | reached({n.id for n in ast.walk(node) if isinstance(n, ast.Name)}, defined)
        dumps = {name: [as_written(n) for n in defined[name]] for name in used}
        self.parameters = ({name: dumps[name] for name in parameters}, tuple(as_written(n) for n in hooks))
        self.uses = dumps
        around = []
        for n in tree.body:  # what runs for every test of the module: not another test, and a helper only if this one uses it
            if isinstance(n, ast.ClassDef) and n.name.startswith("Test"):
                continue
            if isinstance(n, FUNCTIONS) and (n.name.startswith("test_") or not (n.name in used or "autouse" in str([ast.dump(d) for d in n.decorator_list]))):
                continue
            around.append(n)
        around += [n for c in classes for n in c.body if not (isinstance(n, FUNCTIONS) and n.name.startswith("test_"))]
        self.skips = collections.Counter(as_written(n) for n in around if skips_in(n))

    def is_now(self, other: "Test") -> bool:
        """`other` is this test, moved or renamed."""
        return (other.code == self.code and other.parameters == self.parameters and (other.collected or not self.collected)
                and all(other.uses[name] == dump for name, dump in self.uses.items() if name in other.uses) and not other.skips - self.skips)


def unmatched(gone: list[Test], added: list[Test], moved: list[Test]) -> list[Test]:
    """The tests that are gone and have no test of their own among the added ones: one added test stands for one that is gone. `moved`
    receives the added tests that stand for one."""
    free, lost = list(added), []
    for test in gone:
        for other in sorted(free, key=lambda t: t.name.rsplit(".", 1)[-1] != test.name.rsplit(".", 1)[-1]):
            if test.is_now(other):
                free.remove(other)
                moved.append(other)
                break
        else:
            lost.append(test)
    return lost


def _parse(text: str, sha: str, path: str) -> ast.Module:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(text)
    except SyntaxError as exc:
        raise CannotJudge("%s at %s does not parse: %s" % (path, sha[:12], exc)) from None


def _read(root: str, sha: str, path: str) -> ast.Module:
    return _parse(_git(root, "show", "%s:%s" % (sha, path)), sha, path)


def _texts(root: str, sha: str, paths: list[str]) -> list[str]:
    """The text of every one of `paths` at `sha`, read by one git process: there can be hundreds."""
    asked = "".join("%s:%s\n" % (sha, path) for path in paths).encode("utf-8")
    done = subprocess.run(["git", "-C", root, "cat-file", "--batch"], input=asked, capture_output=True)
    if done.returncode != 0:
        raise CannotJudge("git cat-file --batch exited %d" % done.returncode)
    texts, data, at = [], done.stdout, 0
    for path in paths:
        end = data.index(b"\n", at)
        header = data[at:end].split()  # <object> blob <size>
        if len(header) != 3:
            raise CannotJudge("git has no %s at %s" % (path, sha[:12]))
        size = int(header[2])
        texts.append(data[end + 1:end + 1 + size].decode("utf-8", errors="replace"))
        at = end + 2 + size
    return texts


def judge(root: str, base: str, head: str, rewritten: list[str]) -> list[str]:
    """What the change weakens, one line each; empty when nothing. `rewritten` receives the assertions gone or replaced, for the judge."""
    base = _git(root, "merge-base", base, head).strip()
    listed = _git(root, "diff", "--name-status", "-M", base, head, "--", "tests").splitlines()
    old_all, new_all = collections.Counter(), collections.Counter()
    fewer, skipped = [], []
    judged: dict[str, str] = {}  # what the judge is to look at -> why
    touched: dict[str, str] = {}  # every test that was there and that the change touches -> why
    gone, added, fresh = [], [], []  # the tests that left their place, the ones that are new in theirs; the files whose new tests or classes skip
    helpers: list[str] = []  # the modules of tests/ that are neither tests nor conftest.py
    conftests: list[str] = []
    for row in filter(None, listed):
        columns = row.split("\t")
        status, old, new = columns[0][0], columns[1], columns[-1]
        base_name = new.rsplit("/", 1)[-1]
        if base_name == "conftest.py":
            conftests.append(new)
        elif status != "A" and not old.endswith(".py"):
            judged[old] = "is not code and changes, a test may read it"
        elif status != "A" and not collected_file(old):
            helpers.append(old)
        trees = {}
        for side, path, sha, everything in (("old", old, base, old_all), ("new", new, head, new_all)):
            if (side == "old" and status == "A") or (side == "new" and status == "D") or not path.endswith(".py"):
                continue
            trees[side] = _read(root, sha, path)
            everything.update(facts(trees[side])[0])
        if status == "A" and new.rsplit("/", 1)[-1] == "conftest.py" and "new" in trees:
            trees["old"] = ast.Module(body=[], type_ignores=[])  # a new conftest.py reaches the tests that are there
        rewritten += changed(old, new, trees.get("old"), trees.get("new"))
        had, has = tests_of(trees.get("old")), tests_of(trees.get("new"))
        stays = set() if collected_file(old) and not collected_file(new) else had.keys() & has.keys()
        gone += [Test(trees["old"], old, name, had[name]) for name in had if name not in stays]
        added += [Test(trees["new"], new, name, has[name]) for name in has if name not in stays]
        if len(trees) < 2:
            # A new file weakens nothing by itself; a deleted one is in the totals and in the tests that are gone.
            if "new" in trees and facts(trees["new"])[1]:
                fresh.append(new)
            continue
        if status != "A":
            for subject, why in touched_in_file(new, trees["old"], trees["new"]).items():
                touched.setdefault(subject, why)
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
            before, after = Test(trees["old"], old, name, had[name]), Test(trees["new"], new, name, has[name])
            lost_cases = fewer_cases("the test %s::%s" % (new, name), before.cases, after.cases)
            fewer += lost_cases
            why = unsaid((before.cases, before.values), (after.cases, after.values))
            if why and not lost_cases:
                judged["%s::%s" % (new, name)] = why
        if new.rsplit("/", 1)[-1] == "conftest.py":
            now = fixtures_of(trees["new"])
            for name, cases in sorted(fixtures_of(trees["old"]).items()):
                if name not in now:
                    continue
                subject = "the fixture %s of %s" % (name, new)
                lost_cases = fewer_cases(subject, cases[0], now[name][0])
                fewer += lost_cases
                why = unsaid(cases, now[name])
                if why and not lost_cases:
                    judged[subject] = why
            if any(isinstance(n, FUNCTIONS) and n.name == "pytest_generate_tests" for n in trees["new"].body):
                judged["the pytest_generate_tests of %s" % new] = "takes its cases from code or another module, they are not counted"
        if outside["new"] > outside["old"]:
            skipped.append("a skip or an xfail appears outside the tests of %s" % new)
    found = fewer
    if sum(new_all.values()) < sum(old_all.values()):
        found.append("the changed test files hold %d assertions, they held %d" % (sum(new_all.values()), sum(old_all.values())))
    moved: list[Test] = []
    lost_tests = unmatched(gone, added, moved)
    for test in moved:
        if test.cases is None:
            judged.setdefault("%s::%s" % (test.path, test.name), "takes its cases from code or another module, they are not counted")
        touched.setdefault("%s::%s" % (test.path, test.name), "moved or was renamed")
    found += ["the test %s::%s is gone, and no test this change adds has its body, its parameters and its skips" % (test.path, test.name)
              for test in lost_tests]
    found += skipped
    if lost_tests:
        found += ["a skip or an xfail appears in a new test of %s, and a test that was there is gone" % path for path in fresh]
    lost, got = old_all - new_all, new_all - old_all
    by_shape = collections.defaultdict(list)
    for assertion in sorted(got):
        by_shape[shape(assertion)].append(assertion)
    found += ["only a number changed: `assert %s` is now `assert %s`" % (assertion, by_shape[shape(assertion)][0])
              for assertion in sorted(lost) if shape(assertion) in by_shape]
    for subject in from_a_touched_module(root, base, head):
        judged.setdefault(subject, "takes its cases from a module this change touches")
    for subject, why in [*touched.items(), *from_a_touched_helper(root, base, head, helpers).items()]:
        judged.setdefault(subject, why)
    for path in conftests:  # one line for all its tests, unless a line already names what of it changes
        if not any(subject.endswith(" of " + path) for subject in judged):
            judged["the tests under %s/" % path.rpartition("/")[0]] = "have a conftest.py that changes"
    for subject in sorted(judged):
        print("JUDGE %s %s" % (subject, judged[subject]))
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

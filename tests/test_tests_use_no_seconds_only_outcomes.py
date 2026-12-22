"""Rule T27, as a check: in tests no seconds, only outcomes.

    "in tests no seconds, only outcomes" - a time threshold depends on the load of the runner, not on the product. A behaviour that has a
    time (a start, a pace) is proved without a clock, on the event the product promises.    (.claude/rules/test.md, T27)

This file reads every test file of the core with `ast` (never a comment, never a regex over the text): tests/**/test_*.py, every conftest.py
and every helper module `_*.py` under tests/ (a second moved there is a second of the tests that import it), and any test_*.py under scripts/. Four forms count as a SECOND in a test, and each is one `kind`:

  sleep            a call of time.sleep / asyncio.sleep / anyio.sleep / trio.sleep (also through `from time import sleep as s` or `import time as t`)
                   whose argument is not the literal 0. A zero is a yield to the loop, not a duration. A variable argument counts too: nothing
                   proves it is zero, and a sleep of N seconds is a duration however N got there.
  elapsed-compare  a comparison of an elapsed time against a nonzero number: `assert elapsed < 2.0`, `time.monotonic() - t0 > 5`,
                   `assert dt <= LIMIT` with `LIMIT = 3`. A value is an elapsed time when it contains a call of a clock (time.monotonic, perf_counter,
                   time.time, their _ns forms, process_time, thread_time, datetime.now/utcnow, `loop.time()`), or is a name that the same function
                   assigned from such an expression (`t0 = time.monotonic()`, then `elapsed = time.monotonic() - t0`, then `elapsed < 2`; the taint
                   follows the assignments to a fixpoint), or is named `elapsed` / `elapsed_<unit>`. The number is a literal, an expression of
                   literals, or a name that the module or the function assigned such an expression to. Two elapsed values compared with each other
                   carry no number and are not this kind (a deadline made from a number is the next kind). `elapsed >= 0` is not a threshold.
  deadline-arith   a clock call plus or minus a nonzero number: `deadline = time.monotonic() + 10`. That is a fixed time limit made by hand.
  timeout          a nonzero number passed as a time limit: a keyword named timeout / deadline or ending or continuing with one of them
                   (`timeout=`, `deadline_s=`, `connect_timeout=`, `timeout_ms=`), or the positional limit of a wait: `.join(5)`, `.wait(5)`,
                   `.result(5)`, `.settimeout(5)`, `asyncio.wait_for(x, 5)`, `asyncio.timeout(5)`. The number is resolved as above, so
                   `timeout=TIMEOUT` with `TIMEOUT = 30` counts and `timeout=timeout` (a parameter that the caller decides) does not.
  timeout-default  the same number as the default of a parameter named like a time limit: `def run(cmd, timeout=60)`.

WHAT IS NOT COUNTED, and how it is told apart. A timeout that only bounds a hang, where the test then fails with a message, is not a second of
the test: nothing in the test depends on it passing or on how long the wait took. That can be told apart RELIABLY from the syntax in exactly two
shapes, and in no other:

  1. `pytest.mark.timeout(N)` (the plugin kills the hang and fails the test with the name of the test and the stack): it exists only to bound a hang.
  2. a call of a stdlib wait whose expiry RAISES (subprocess.run / call / check_call / check_output with timeout=, `.communicate(timeout=)`,
     `.result(timeout=)` of a future, asyncio.wait_for, asyncio.timeout) that no `try ... except` and no `with pytest.raises(...)` surrounds: the
     expiry is an error that reaches the runner with the library's message ("timed out after N seconds"), the test can not carry on, and it can
     not turn the expiry into a pass. The moment a handler or a pytest.raises is around it, the test decides what an expiry means: it is a
     clock-dependent test and it counts.

Any other limit is counted, because the receiver is unknown from the syntax: Thread.join(5) returns without a word when the thread is still
alive, Event.wait(5) returns False, a product wait can be swallowed. Where the test fails on that, the limit decides an outcome, and it is a second.

A CASE is a file + the enclosing test function + the kind, never a line (the list does not churn when something above it is edited). The enclosing
function is the outermost def of the nesting: `test_x`, `TestClass.test_x`, the fixture of a conftest, a helper of the file; `<module>` for code
outside every function. Several occurrences of a kind in one function are one case.

THE LIST. ci/no-seconds-exceptions.json holds the cases that exist today, each row with its "why". It may only SHRINK: this check reads the copy
of main (`git show origin/main:ci/no-seconds-exceptions.json`) and is red on a row that main does not have, and a row whose case no longer exists
is red too ("remove the row"), so the list burns down. When main has no copy yet (the pull request that created it) the check says so and accepts.

Run by: .github/workflows/ci.yml, job `tests` (every leg, Linux and Windows, Python 3.11 to 3.14): `python -m pytest -q -rs` collects tests/.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
LIST_PATH = "ci/no-seconds-exceptions.json"
LIST_FILE = ROOT / LIST_PATH
ROW_KEYS = {"file", "function", "kind", "why"}
KINDS = ("sleep", "elapsed-compare", "deadline-arith", "timeout", "timeout-default")

RULE = ('T27 "in tests no seconds, only outcomes" (.claude/rules/test.md): a time threshold depends on the load of the runner, not on the '
        'product; prove the behaviour on the event the product promises')
FIXES = {
    "sleep": "wait on the event the product promises (an Event the product sets, a callback, the page's own signal, a poll of the outcome with no "
             "duration in the test), not on a number of seconds",
    "elapsed-compare": "assert the outcome (the event happened, the state is reached), not how long it took; if the behaviour is a pace, prove it "
                       "on the ordered events the product emits, with no clock",
    "deadline-arith": "do not build a deadline from a number: wait on the event, and bound a hang with `pytest.mark.timeout(N)` or a raising "
                      "wait that no handler surrounds",
    "timeout": "wait on the event; where a limit only bounds a hang, use `pytest.mark.timeout(N)` or a stdlib wait that raises on expiry "
               "(subprocess.run, .communicate, Future.result, asyncio.wait_for) with no try/except or pytest.raises around it, so the expiry "
               "fails the test with its message",
    "timeout-default": "do not default a time limit in a test helper: take it from the caller, or wait on the event",
}

CLOCKS = {"time.monotonic", "time.monotonic_ns", "time.perf_counter", "time.perf_counter_ns", "time.time", "time.time_ns", "time.process_time",
          "time.thread_time", "datetime.datetime.now", "datetime.datetime.utcnow"}
SLEEPS = {"time.sleep", "asyncio.sleep", "anyio.sleep", "trio.sleep"}
# stdlib waits whose expiry raises into the caller (the hang bound of shape 2), by dotted name and by method name
RAISING_FUNCS = {"subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output", "asyncio.wait_for", "asyncio.timeout"}
RAISING_METHODS = {"communicate", "result"}
# the positional time limit of a wait: method name -> index of the argument (a numeric literal there is a time; str.join takes an iterable)
POSITIONAL_METHODS = {"join": 0, "wait": 0, "result": 0, "settimeout": 0}
POSITIONAL_FUNCS = {"asyncio.wait_for": 1, "asyncio.timeout": 0}
_TIMEOUT_KW = re.compile(r"^(timeout|deadline)(_\w+)?$|^\w+_(timeout|deadline)(_\w+)?$")
_ELAPSED = re.compile(r"^elapsed(_\w+)?$")


# ----------------------------------------------------------------------------------------------------------------------- the scanner

class Case:
    """One case: file + enclosing function + kind. `line` and `what` are only for the message and are not part of the identity."""

    def __init__(self, file: str, function: str, kind: str, line: int, what: str):
        self.file, self.function, self.kind, self.line, self.what = file, function, kind, line, what

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.file, self.function, self.kind)


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _imports(tree: ast.Module) -> dict[str, str]:
    """name used in the file -> the dotted name it stands for (`import time as t` -> t: time; `from time import sleep as s` -> s: time.sleep)."""
    names: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                names[alias.asname or alias.name] = node.module + "." + alias.name
    return names


class _File:
    def __init__(self, source: str, filename: str):
        self.tree = ast.parse(source, filename=filename)
        self.imports = _imports(self.tree)
        self.parent: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(self.tree):
            for child in ast.iter_child_nodes(node):
                self.parent[child] = node
        self.module_consts: dict[str, float] = {}
        for stmt in self.tree.body:
            self._note_const(stmt, self.module_consts)
        self._tainted: dict[ast.AST, set[str]] = {}
        self._local_consts: dict[ast.AST, dict[str, float]] = {}

    # --- names and constants
    def full(self, func: ast.AST) -> str | None:
        """The dotted name of a callee with the file's imports resolved (`t.sleep` -> time.sleep)."""
        text = _dotted(func)
        if text is None:
            return None
        head, _, rest = text.partition(".")
        head = self.imports.get(head, head)
        return head + ("." + rest if rest else "")

    def _note_const(self, stmt: ast.AST, into: dict[str, float]) -> None:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            value = self.number(stmt.value, into)
            if value is not None:
                into[stmt.targets[0].id] = value
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
            value = self.number(stmt.value, into)
            if value is not None:
                into[stmt.target.id] = value

    def number(self, node: ast.AST, consts: dict[str, float]) -> float | None:
        """The value of an expression made only of numeric literals and names assigned such an expression, else None."""
        if isinstance(node, ast.Constant):
            return float(node.value) if isinstance(node.value, (int, float)) and not isinstance(node.value, bool) else None
        if isinstance(node, ast.Name):
            return consts.get(node.id)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner = self.number(node.operand, consts)
            return None if inner is None else (-inner if isinstance(node.op, ast.USub) else inner)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Pow)):
            a, b = self.number(node.left, consts), self.number(node.right, consts)
            if a is None or b is None:
                return None
            try:
                return {ast.Add: a + b, ast.Sub: a - b, ast.Mult: a * b, ast.Div: a / b if b else None,
                        ast.FloorDiv: a // b if b else None, ast.Pow: a ** b if abs(b) < 64 else None}[type(node.op)]
            except (OverflowError, ValueError, ZeroDivisionError):
                return None
        return None

    def nonzero(self, node: ast.AST, scope: ast.AST | None) -> bool:
        value = self.number(node, self.consts_of(scope))
        return value is not None and value != 0

    def contains_number(self, node: ast.AST, scope: ast.AST | None) -> bool:
        """A nonzero number somewhere in the expression (a literal, or a name assigned one)."""
        consts = self.consts_of(scope)
        for sub in ast.walk(node):
            if isinstance(sub, (ast.Constant, ast.Name)):
                value = self.number(sub, consts)
                if value is not None and value != 0:
                    return True
        return False

    def consts_of(self, scope: ast.AST | None) -> dict[str, float]:
        if scope is None:
            return self.module_consts
        if scope not in self._local_consts:
            local = dict(self.module_consts)
            for sub in ast.walk(scope):
                self._note_const(sub, local)
            self._local_consts[scope] = local
        return self._local_consts[scope]

    # --- clocks
    def is_clock_call(self, node: ast.AST) -> bool:
        if not isinstance(node, ast.Call):
            return False
        full = self.full(node.func)
        if full in CLOCKS:
            return True
        # loop.time() / asyncio.get_running_loop().time()
        return (isinstance(node.func, ast.Attribute) and node.func.attr == "time" and not node.args and not node.keywords
                and "loop" in ast.unparse(node.func.value).lower())

    def tainted_names(self, scope: ast.AST | None) -> set[str]:
        """The names (`x`, `self.t0`) that the scope assigned from an expression holding a clock call, to a fixpoint."""
        if scope is None:
            return set()
        if scope in self._tainted:
            return self._tainted[scope]
        tainted: set[str] = set()
        assigns = [sub for sub in ast.walk(scope) if isinstance(sub, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and
                   getattr(sub, "value", None) is not None]
        changed = True
        while changed:
            changed = False
            for sub in assigns:
                if not self.holds_clock(sub.value, tainted):
                    continue
                targets = sub.targets if isinstance(sub, ast.Assign) else [sub.target]
                for target in targets:
                    for leaf in ast.walk(target):
                        text = _dotted(leaf) if isinstance(leaf, (ast.Name, ast.Attribute)) else None
                        if text and text not in tainted:
                            tainted.add(text)
                            changed = True
        self._tainted[scope] = tainted
        return tainted

    def holds_clock(self, node: ast.AST, tainted: set[str]) -> bool:
        for sub in ast.walk(node):
            if self.is_clock_call(sub):
                return True
            if isinstance(sub, (ast.Name, ast.Attribute)):
                text = _dotted(sub)
                if text and (text in tainted or _ELAPSED.match(text.rsplit(".", 1)[-1])):
                    return True
        return False

    # --- where
    def enclosing(self, node: ast.AST) -> tuple[str, ast.AST | None]:
        """(the name of the outermost def around the node, that def); `<module>` and None outside every function."""
        chain: list[ast.AST] = []
        cur = self.parent.get(node)
        while cur is not None:
            chain.append(cur)
            cur = self.parent.get(cur)
        chain.reverse()  # outermost first
        names: list[str] = []
        for outer in chain:
            if isinstance(outer, ast.ClassDef):
                names.append(outer.name)
            elif isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.append(outer.name)
                return ".".join(names), outer
        return "<module>", None

    def expiry_is_handled(self, call: ast.AST) -> bool:
        """A `try ... except` whose body holds the call, or a `with pytest.raises(...)` whose body does: the test decides what an expiry means."""
        child, cur = call, self.parent.get(call)
        while cur is not None and not isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            if isinstance(cur, (ast.Try, ast.TryStar)) and cur.handlers and child in cur.body:
                return True
            if isinstance(cur, (ast.With, ast.AsyncWith)) and child in cur.body:
                for item in cur.items:
                    ctx = item.context_expr
                    if isinstance(ctx, ast.Call) and (self.full(ctx.func) or "").rsplit(".", 1)[-1] in ("raises", "warns"):
                        return True
            child, cur = cur, self.parent.get(cur)
        return False


def scan_source(source: str, filename: str) -> list[Case]:
    """Every case (one per occurrence, not yet grouped) that one test file holds."""
    f = _File(source, filename)
    out: list[Case] = []

    def add(node: ast.AST, kind: str, what: str) -> None:
        function, scope = f.enclosing(node)
        out.append(Case(filename, function, kind, getattr(node, "lineno", 0), what))

    for node in ast.walk(f.tree):
        function, scope = f.enclosing(node)
        if isinstance(node, ast.Call):
            full = f.full(node.func) or ""
            tail = node.func.attr if isinstance(node.func, ast.Attribute) else full
            if full == "pytest.mark.timeout" or full.endswith(".mark.timeout"):
                continue  # shape 1 of a hang bound: the plugin fails the test with its message
            if full in SLEEPS:
                arg = node.args[0] if node.args else (node.keywords[0].value if node.keywords else None)
                if not (isinstance(arg, ast.Constant) and not isinstance(arg.value, bool) and arg.value == 0):
                    add(node, "sleep", "%s(%s)" % (full, ast.unparse(arg) if arg is not None else ""))
            limits: list[tuple[ast.AST, str]] = []
            for kw in node.keywords:
                if kw.arg and _TIMEOUT_KW.match(kw.arg) and f.nonzero(kw.value, scope):
                    limits.append((kw.value, "%s=%s" % (kw.arg, ast.unparse(kw.value))))
            index = POSITIONAL_FUNCS.get(full)
            if index is None and isinstance(node.func, ast.Attribute):
                index = POSITIONAL_METHODS.get(node.func.attr)
            if index is not None and len(node.args) > index and f.nonzero(node.args[index], scope):
                limits.append((node.args[index], "%s(... %s)" % (full or tail, ast.unparse(node.args[index]))))
            if limits:
                raising = full in RAISING_FUNCS or (isinstance(node.func, ast.Attribute) and node.func.attr in RAISING_METHODS)
                if raising and not f.expiry_is_handled(node):
                    continue  # shape 2 of a hang bound: the expiry raises into the test, nothing handles it
                for _, what in limits:
                    add(node, "timeout", what)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            positional = args.posonlyargs + args.args
            pairs = list(zip(positional[len(positional) - len(args.defaults):], args.defaults)) + \
                [(a, d) for a, d in zip(args.kwonlyargs, args.kw_defaults) if d is not None]
            for arg, default in pairs:
                if _TIMEOUT_KW.match(arg.arg) and f.nonzero(default, node):
                    out.append(Case(filename, f.enclosing(node.body[0])[0], "timeout-default", node.lineno,
                                    "%s=%s" % (arg.arg, ast.unparse(default))))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub)):
            for clock, other in ((node.left, node.right), (node.right, node.left)):
                if f.is_clock_call(clock) and f.nonzero(other, scope):
                    add(node, "deadline-arith", ast.unparse(node))
                    break
        elif isinstance(node, ast.Compare):
            tainted = f.tainted_names(scope)
            operands = [node.left] + node.comparators
            for a, b in zip(operands, operands[1:]):
                for timed, other in ((a, b), (b, a)):
                    if f.holds_clock(timed, tainted) and not f.holds_clock(other, tainted) and f.contains_number(other, scope):
                        add(node, "elapsed-compare", ast.unparse(node))
                        break
    return out


def files_of_tests(root: Path) -> list[Path]:
    files: set[Path] = set()
    for folder, patterns in (("tests", ("test_*.py", "conftest.py", "_*.py")), ("scripts", ("test_*.py",))):
        if (root / folder).is_dir():
            for pattern in patterns:
                files.update(p for p in (root / folder).rglob(pattern) if "__pycache__" not in p.parts)
    return sorted(files)


def scan_tree(root: Path) -> dict[tuple[str, str, str], Case]:
    """Every case of the tree grouped by identity; the case keeps the FIRST occurrence for the message."""
    found: dict[tuple[str, str, str], Case] = {}
    for path in files_of_tests(root):
        rel = path.relative_to(root).as_posix()
        for case in scan_source(path.read_text(encoding="utf-8"), rel):
            found.setdefault(case.key, case)
    return found


# ----------------------------------------------------------------------------------------------------------------------- the list

def _message(where: str, what: str, fix: str) -> str:
    return "%s: %s. Fix: %s. Rule: %s" % (where, what, fix, RULE)


def read_rows(text: str, where: str = LIST_PATH) -> tuple[list[dict], list[str]]:
    """The rows of a list and the problems of the list itself."""
    try:
        rows = json.loads(text)
    except ValueError as exc:
        return [], [_message(where, "the list is not json (%s)" % exc, "write it as an array of {file, function, kind, why}")]
    if not isinstance(rows, list):
        return [], [_message(where, "the list is not a json array", "write it as an array of {file, function, kind, why}")]
    problems: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    good: list[dict] = []
    for i, row in enumerate(rows):
        label = "%s row %d" % (where, i)
        if not isinstance(row, dict) or set(row) != ROW_KEYS:
            problems.append(_message(label, "a row must have exactly the keys file, function, kind, why", "write it as "
                                     "{\"file\": ..., \"function\": ..., \"kind\": ..., \"why\": ...}"))
            continue
        if row["kind"] not in KINDS:
            problems.append(_message(label, "kind is %r, not one of %s" % (row["kind"], ", ".join(KINDS)), "use one of the kinds"))
            continue
        if not all(isinstance(row[k], str) and row[k].strip() for k in ROW_KEYS):
            problems.append(_message(label, "a field is empty or not a string (the \"why\" is mandatory)",
                                     "say in one line why this case still holds seconds"))
            continue
        key = (row["file"], row["function"], row["kind"])
        if key in seen:
            problems.append(_message(label, "the case %s::%s (%s) is listed twice" % key, "keep one row per case"))
            continue
        seen.add(key)
        good.append(row)
    return good, problems


def judge(found: dict[tuple[str, str, str], Case], rows: list[dict], main_rows: list[dict] | None) -> list[str]:
    """The problems of a tree against its list and the list of main (None: main has no copy yet)."""
    problems: list[str] = []
    listed = {(r["file"], r["function"], r["kind"]) for r in rows}
    for key, case in sorted(found.items()):
        if key not in listed:
            problems.append(_message("%s:%d (%s)" % (case.file, case.line, case.function),
                                     "found a second in a test, kind `%s`: %s" % (case.kind, case.what), FIXES[case.kind]))
    for key in sorted(listed - set(found)):
        problems.append(_message("%s (%s)" % (LIST_PATH, "%s::%s, %s" % key),
                                 "the list has a row for a case that no longer exists", "remove the row: the list only burns down"))
    if main_rows is not None:
        on_main = {(r["file"], r["function"], r["kind"]) for r in main_rows}
        for key in sorted(listed - on_main):
            problems.append(_message("%s (%s)" % (LIST_PATH, "%s::%s, %s" % key),
                                     "the row is not in the list of origin/main: the list may only shrink",
                                     "remove the row and fix the test (wait on the event), do not add an exception"))
    return problems


def _main_list() -> tuple[list[dict] | None, str]:
    """(the rows of origin/main's copy or None when main has none, a note). Fails in CI when there is no origin/main to read."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    probe = subprocess.run(["git", "rev-parse", "--verify", "-q", "origin/main"], cwd=ROOT, env=env, capture_output=True, text=True)
    if probe.returncode != 0:
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("origin/main is not in this checkout: the list is read from main and from nowhere else (the job needs fetch-depth: 0)")
        pytest.skip("no origin/main in this checkout: the list of main is read in CI")
    shown = subprocess.run(["git", "show", "origin/main:" + LIST_PATH], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
    if shown.returncode != 0:
        return None, "%s is not on origin/main yet: this change creates it, so there is no list of main to compare with" % LIST_PATH
    rows, problems = read_rows(shown.stdout, "origin/main:" + LIST_PATH)
    assert not problems, "\n".join(problems)
    return rows, "read from origin/main"


# ----------------------------------------------------------------------------------------------------------------------- the check on the real tree

def test_every_second_in_the_tests_is_in_the_list_and_the_list_only_shrinks():
    rows, problems = read_rows(LIST_FILE.read_text(encoding="utf-8"))
    assert not problems, "\n".join(problems)
    main_rows, note = _main_list()
    print(note)
    problems = judge(scan_tree(ROOT), rows, main_rows)
    assert not problems, "\n%d problem(s):\n%s" % (len(problems), "\n".join(problems[:40]) + ("\n..." if len(problems) > 40 else ""))


# ----------------------------------------------------------------------------------------------------------------------- the scanner: red cases and the legitimate case beside each

def _kinds(source: str) -> set[tuple[str, str]]:
    return {(c.function, c.kind) for c in scan_source(source, "tests/test_x.py")}


@pytest.mark.parametrize("source, expected", [
    ("import time\ndef test_a():\n    time.sleep(0.5)\n", {("test_a", "sleep")}),
    ("import asyncio\nasync def test_a():\n    await asyncio.sleep(2)\n", {("test_a", "sleep")}),
    ("from time import sleep as nap\ndef test_a():\n    nap(1)\n", {("test_a", "sleep")}),
    ("import time as t\nDELAY = 3\ndef test_a():\n    t.sleep(DELAY)\n", {("test_a", "sleep")}),
    ("import time\ndef test_a(d):\n    time.sleep(d)\n", {("test_a", "sleep")}),
    ("import time\nclass TestK:\n    def test_a(self):\n        def inner():\n            time.sleep(1)\n        inner()\n", {("TestK.test_a", "sleep")}),
    ("import time\ndef test_a():\n    t0 = time.monotonic()\n    work()\n    assert time.monotonic() - t0 < 2.0\n", {("test_a", "elapsed-compare")}),
    ("import time\ndef test_a():\n    t0 = time.perf_counter()\n    work()\n    elapsed = time.perf_counter() - t0\n    assert elapsed <= 0.5\n",
     {("test_a", "elapsed-compare")}),
    ("import time\nLIMIT = 3\ndef test_a():\n    t0 = time.time()\n    work()\n    dt = time.time() - t0\n    assert LIMIT > dt\n",
     {("test_a", "elapsed-compare")}),
    ("def test_a(r):\n    elapsed = r.took\n    assert elapsed < 5\n", {("test_a", "elapsed-compare")}),
    ("import time\ndef test_a():\n    deadline = time.monotonic() + 10\n    while time.monotonic() < deadline:\n        pass\n",
     {("test_a", "deadline-arith")}),
    ("def test_a(page):\n    page.wait_for_selector('x', timeout=30000)\n", {("test_a", "timeout")}),
    ("TIMEOUT = 30\ndef test_a(page):\n    page.go(timeout=TIMEOUT * 2)\n", {("test_a", "timeout")}),
    ("def test_a(t):\n    t.join(5)\n", {("test_a", "timeout")}),
    ("def test_a(ev):\n    assert ev.wait(2.5)\n", {("test_a", "timeout")}),
    ("def test_a(proc):\n    try:\n        proc.communicate(timeout=10)\n    except Exception:\n        proc.kill()\n", {("test_a", "timeout")}),
    ("import subprocess, pytest\ndef test_a():\n    with pytest.raises(subprocess.TimeoutExpired):\n        subprocess.run(['x'], timeout=1)\n",
     {("test_a", "timeout")}),
    ("def helper(cmd, timeout=60):\n    return cmd\n", {("helper", "timeout-default")}),
    ("import time\nstart = time.monotonic()\nassert time.monotonic() - start < 1\n", {("<module>", "elapsed-compare")}),
])
def test_a_second_is_red(source, expected):
    assert _kinds(source) >= expected


@pytest.mark.parametrize("source", [
    "import time\ndef test_a():\n    time.sleep(0)\n",                                                    # a zero is a yield
    "import asyncio\nasync def test_a():\n    await asyncio.sleep(0)\n",
    "\n".join(["import pytest", "@pytest.mark.timeout(60)", "def test_a():", "    pass", ""]),            # shape 1 of a hang bound
    "import pytest\ndef test_a():\n    pass\ntest_a = pytest.mark.timeout(timeout=30)(test_a)\n",
    "import subprocess\ndef test_a():\n    subprocess.run(['x'], timeout=120, check=True)\n",            # shape 2: the expiry raises, nothing handles it
    "def test_a(proc):\n    out, err = proc.communicate(timeout=60)\n    assert out\n",
    "import asyncio\nasync def test_a(f):\n    await asyncio.wait_for(f, 30)\n",
    "def test_a(fut):\n    assert fut.result(timeout=30) == 1\n",
    "import time\ndef test_a():\n    t0 = time.monotonic()\n    work()\n    assert time.monotonic() - t0 >= 0\n",  # zero is not a threshold
    "import time\ndef test_a():\n    a = time.monotonic()\n    b = time.monotonic()\n    assert a <= b\n",       # no number
    "def test_a(page):\n    page.go(timeout=timeout)\n",                                                    # a parameter: the caller decides
    "def test_a(rows):\n    assert len(rows) < 5\n    assert ','.join(rows)\n",                            # str.join, a count
    "def test_a(page):\n    assert page.title() == 'x'\n",
    "def helper(cmd, timeout=None):\n    return cmd\n",
])
def test_an_outcome_or_a_hang_bound_is_green(source):
    assert _kinds(source) == set()


def test_a_case_is_a_file_a_function_and_a_kind_never_a_line():
    one = "import time\ndef test_a():\n    time.sleep(1)\n    time.sleep(2)\n"
    shifted = "# a comment\n\n\n" + one
    assert [c.key for c in scan_source(one, "tests/test_x.py")] == [("tests/test_x.py", "test_a", "sleep")] * 2
    assert {c.key for c in scan_source(one, "tests/test_x.py")} == {c.key for c in scan_source(shifted, "tests/test_x.py")}


def test_a_comment_or_a_string_with_a_sleep_is_not_a_sleep():
    assert _kinds("def test_a():\n    # time.sleep(5) here\n    s = 'time.sleep(5)'\n    assert s\n") == set()


# ----------------------------------------------------------------------------------------------------------------------- a planted violation in a tree

def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_a_planted_second_in_a_test_file_a_conftest_and_a_script_test_is_red_with_where_what_fix_and_rule(tmp_path):
    root = _tree(tmp_path, {
        "tests/test_planted.py": "import time\n\ndef test_x():\n    time.sleep(2)\n",
        "tests/sub/conftest.py": "\n".join(["import time", "import pytest", "", "@pytest.fixture", "def f():", "    t0 = time.monotonic()",
                                             "    yield", "    assert time.monotonic() - t0 < 1", ""]),
        "scripts/test_tool.py": "def test_y(p):\n    p.go(timeout=5)\n",
        "tests/_helper.py": "import time\ntime.sleep(9)\n",     # a helper of the tests: scanned as they are
        "scripts/_tool.py": "import time\ntime.sleep(9)\n",      # not a test file: not scanned
    })
    problems = judge(scan_tree(root), [], None)
    assert len(problems) == 4, problems
    joined = "\n".join(problems)
    for needle in ("tests/test_planted.py:4 (test_x)", "kind `sleep`", "tests/sub/conftest.py:8 (f)", "kind `elapsed-compare`",
                   "scripts/test_tool.py:2 (test_y)", "kind `timeout`",
                   "tests/_helper.py:2 (<module>)", "Fix:", 'Rule: T27 "in tests no seconds, only outcomes"'):
        assert needle in joined, needle
    assert "scripts/_tool.py" not in joined


def test_a_tree_with_every_case_listed_is_green(tmp_path):
    root = _tree(tmp_path, {"tests/test_planted.py": "import time\n\ndef test_x():\n    time.sleep(2)\n"})
    rows = [{"file": "tests/test_planted.py", "function": "test_x", "kind": "sleep", "why": "w"}]
    assert judge(scan_tree(root), rows, rows) == []


def test_a_row_of_a_case_that_no_longer_exists_is_red(tmp_path):
    root = _tree(tmp_path, {"tests/test_planted.py": "def test_x():\n    assert True\n"})
    rows = [{"file": "tests/test_planted.py", "function": "test_x", "kind": "sleep", "why": "w"}]
    problems = judge(scan_tree(root), rows, rows)
    assert len(problems) == 1 and "no longer exists" in problems[0] and "remove the row" in problems[0]


def test_a_row_that_main_does_not_have_is_red_and_a_row_that_main_has_is_green(tmp_path):
    root = _tree(tmp_path, {"tests/test_planted.py": "import time\n\ndef test_x():\n    time.sleep(2)\n\ndef test_z():\n    time.sleep(3)\n"})
    row_x = {"file": "tests/test_planted.py", "function": "test_x", "kind": "sleep", "why": "w"}
    row_z = {"file": "tests/test_planted.py", "function": "test_z", "kind": "sleep", "why": "w"}
    problems = judge(scan_tree(root), [row_x, row_z], [row_x])
    assert len(problems) == 1 and "test_z" in problems[0] and "may only shrink" in problems[0]
    assert judge(scan_tree(root), [row_x, row_z], [row_x, row_z]) == []
    assert judge(scan_tree(root), [row_x, row_z], None) == []  # main has no copy yet: accepted


def test_a_row_without_a_why_or_with_a_bad_kind_or_twice_is_red():
    ok = {"file": "tests/test_a.py", "function": "test_a", "kind": "sleep", "why": "w"}
    assert read_rows(json.dumps([ok]))[1] == []
    for bad in (dict(ok, why=""), dict(ok, why="   "), dict(ok, kind="nap"), {k: v for k, v in ok.items() if k != "why"}):
        assert read_rows(json.dumps([bad]))[1], bad
    assert read_rows(json.dumps([ok, ok]))[1], "the same case twice"
    assert read_rows("{}")[1] and read_rows("not json")[1]


def test_the_real_list_is_well_formed():
    rows, problems = read_rows(LIST_FILE.read_text(encoding="utf-8"))
    assert not problems, "\n".join(problems)
    assert rows == sorted(rows, key=lambda r: (r["file"], r["function"], r["kind"])), "keep the list sorted (file, function, kind)"


# ----------------------------------------------------------------------------------------------------------------------- every job of the default selection can read main

# The options that the jobs of the default selection pass (ci.yml `tests`, `default-selection-stays-inside` and its Windows twin; publish.yml `gate`).
# None of them changes what is collected. Any other token (a path, -m, -k, --ignore, --deselect) is a narrower selection and is not this one.
_NON_SELECTING = (
    r"(?: -q| -v| -rs| -p invisible_core\.testing\.stack_watchdog| -o stack_watchdog_after=\d+| --timeout=\d+| --timeout-method=thread"
    # How many tests run at once and where the junit goes: neither changes what is collected (the parallel run: `-n 4 --dist loadfile --max-worker-restart 0`).
    r"| -n \d+| --dist loadfile| --max-worker-restart \d+| -o junit_family=xunit2| --junitxml=\"?\$RUNNER_TEMP/unit-junit\.xml\"?)"
)
_DEFAULT_SELECTION = re.compile(r"python -m pytest" + _NON_SELECTING + r"*(?=\s*(?:\||2>|$))", re.MULTILINE)


def _jobs_that_run_the_default_selection(workflow_text: str) -> dict[str, dict]:
    import yaml

    jobs = (yaml.safe_load(workflow_text) or {}).get("jobs") or {}
    return {name: job for name, job in jobs.items() if any(_DEFAULT_SELECTION.search(str(s.get("run", ""))) for s in job.get("steps") or [])}


def _reads_the_history(job: dict) -> bool:
    return any(str(s.get("uses", "")).startswith("actions/checkout@") and (s.get("with") or {}).get("fetch-depth") == 0 for s in job.get("steps") or [])


def test_every_job_that_runs_the_default_selection_checks_out_the_whole_history():
    # The check above reads origin/main and, in CI, is red when it cannot. A shallow checkout has no origin/main, and the
    # job with a firewall has no network to fetch it with.
    seen = set()
    for name in ("ci.yml", "publish.yml"):
        for job_name, job in _jobs_that_run_the_default_selection((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")).items():
            seen.add((name, job_name))
            assert _reads_the_history(job), "%s job `%s` runs the default selection with a shallow checkout: add `fetch-depth: 0` to its checkout" % (name, job_name)
    expected = {("ci.yml", "tests"), ("ci.yml", "default-selection-stays-inside"), ("ci.yml", "default-selection-stays-inside-windows"), ("publish.yml", "gate")}
    missing = sorted(expected - seen)
    assert not missing, "not found: %s. The recogniser `_DEFAULT_SELECTION` must read the command each of them runs" % ", ".join("%s job `%s`" % m for m in missing)


def test_a_job_that_runs_the_default_selection_with_a_shallow_checkout_is_seen_and_one_with_the_history_is_not_red():
    shallow = "\n".join(["jobs:", "  j:", "    steps:", "      - uses: actions/checkout@v4", "      - run: python -m pytest -q -rs"])
    deep = "\n".join(["jobs:", "  j:", "    steps:", "      - uses: actions/checkout@v4", "        with:", "          fetch-depth: 0",
                      "      - run: python -m pytest -q"])
    other = "\n".join(["jobs:", "  j:", "    steps:", "      - uses: actions/checkout@v4", "      - run: python -m pytest tests/test_x.py -m e2e"])
    instrumented = "\n".join(["jobs:", "  j:", "    steps:", "      - uses: actions/checkout@v4", "      - run: |",
                              "          python -m pytest -v -rs -p invisible_core.testing.stack_watchdog -o stack_watchdog_after=300 --timeout=900 --timeout-method=thread 2>&1 | Tee-Object -FilePath r.txt"])
    narrowed = "\n".join(["jobs:", "  j:", "    steps:", "      - uses: actions/checkout@v4", "      - run: python -m pytest -v -rs --timeout=900 -m e2e tests/test_x.py"])
    assert [_reads_the_history(j) for j in _jobs_that_run_the_default_selection(shallow).values()] == [False]
    assert [_reads_the_history(j) for j in _jobs_that_run_the_default_selection(deep).values()] == [True]
    assert _jobs_that_run_the_default_selection(other) == {}
    assert [_reads_the_history(j) for j in _jobs_that_run_the_default_selection(instrumented).values()] == [False]
    assert _jobs_that_run_the_default_selection(narrowed) == {}

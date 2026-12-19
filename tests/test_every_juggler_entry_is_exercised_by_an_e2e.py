"""Every command and every event of the Juggler protocol mirror is exercised by an e2e test of this core, or is a row of a list that only shrinks.

Rule T90 (.claude/rules/test.md): every new surface of the binary has an e2e that calls it. The surface of the binary that the core speaks is
the protocol mirror, `src/invisible_core/juggler/protocol.py` (generated from the engine's `Protocol.js`: `COMMANDS` and `EVENTS`, keyed by
"Domain.name"). The engine enforces it as a closed world, so an entry exists because the engine declares it, and nothing else asks whether
anything ever drives it. This test asks.

WHAT IS READ, with `ast` only (no browser, no engine, no import of the package):

* the mirror: the two dict literals `COMMANDS` and `EVENTS` of `protocol.py`, each key with its line. A comment or the docstring is never read.
* the e2e tests of the core: the code of every test the core marks e2e, that is a function or class decorated with `pytest.mark.e2e`, or the
  whole module when its `pytestmark` carries it. A docstring and a comment of that code are not code and are never read, and the text of a test
  written inside a string (the tests that build a toy e2e file) is a string, not a call.

HOW "EXERCISED" IS DETECTED, statically:

* a COMMAND is exercised when that code calls a sender of the core's client with its name as the first argument: `send`, `send_async`,
  `send_placed`, `startup_send`, `post`, `context_send`, `_send_in` (the methods of `Connection`, `Instance` and the page classes that take a
  method name), e.g. `c.send("Browser.enable", {...})`.
* an EVENT is exercised when that code names it as a string constant: a comparison (`method == "Page.ready"`), a membership test, a wait or a
  subscription that takes the name.

A name built at run time (a loop over a table, a concatenation) is not found; it is a row until the test writes the name.

THE LIST, `ci/juggler-unexercised.json`: one row `{"kind", "name", "why"}` per entry that no e2e of this core exercises. It only SHRINKS: a row
that `origin/main`'s copy lacks is red, so a new entry of the mirror cannot be excused, it needs its e2e. A row whose entry is exercised now, or
that has left the mirror, is red too ("remove the row"). When main has no copy yet (the pull request that created it), every row is accepted.
Known-bad inputs and a positive beside each are at the bottom.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
MIRROR = ROOT / "src" / "invisible_core" / "juggler" / "protocol.py"
TESTS = ROOT / "tests"
LIST = ROOT / "ci" / "juggler-unexercised.json"
LIST_RELATIVE = "ci/juggler-unexercised.json"
SCRIPT = ROOT / "scripts" / "ci_regressions.py"

#: The methods of the core's Juggler client that take the protocol name of a command as their first argument.
SENDERS = ("send", "send_async", "send_placed", "startup_send", "post", "context_send", "_send_in")

RULE = 'Rule T90 (.claude/rules/test.md): "every new surface of the binary has an e2e that calls it"'
Entry = Tuple[str, str]   # (kind, name): kind is "command" or "event"


# ---------------------------------------------------------------------------------------------------------------------------------------------
#  The mirror
# ---------------------------------------------------------------------------------------------------------------------------------------------
def read_mirror(path: Path = MIRROR) -> Dict[Entry, int]:
    """{(kind, name): line of its key} read from the two dict literals of the generated module, without importing it."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: Dict[Entry, int] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in ("COMMANDS", "EVENTS") and isinstance(node.value, ast.Dict):
            kind = "command" if node.targets[0].id == "COMMANDS" else "event"
            for key in node.value.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    found[(kind, key.value)] = key.lineno
    return found


# ---------------------------------------------------------------------------------------------------------------------------------------------
#  The e2e tests
# ---------------------------------------------------------------------------------------------------------------------------------------------
def _load_script():
    """scripts/ci_regressions.py: the one reading of the e2e marker (`_e2e_aliases`, `_marks_e2e`, `_body_marks_e2e`) is that of the script; this file does
    not read the marker a second way."""
    spec = importlib.util.spec_from_file_location("ci_regressions_under_the_juggler_entry_check", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


regressions = _load_script()


def _is_pytestmark(n: ast.AST) -> bool:
    return (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in n.targets)) \
        or (isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id == "pytestmark")


def _e2e_nodes(tree: ast.Module) -> List[ast.AST]:
    """The statements that are e2e: the whole body of a module marked e2e, else each function or class that carries the mark (nested ones are inside).
    The mark is read as the script reads it: the marker, also called, alone or in a list or tuple, or a name that the module assigns to it."""
    aliases = regressions._e2e_aliases(tree)
    if regressions._body_marks_e2e(tree.body, aliases):
        return [n for n in tree.body if not _is_pytestmark(n)]
    nodes: List[ast.AST] = []

    def visit(parent: ast.AST) -> None:
        for n in ast.iter_child_nodes(parent):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and (
                    any(regressions._marks_e2e(d, aliases) for d in n.decorator_list)
                    or (isinstance(n, ast.ClassDef) and regressions._body_marks_e2e(n.body, aliases))):
                nodes.append(n)
            else:
                visit(n)
    visit(tree)
    return nodes


def _docstrings(tree: ast.AST) -> Set[int]:
    """The ids of the string constants that are a docstring: prose about a name, not a use of it."""
    out: Set[int] = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
            out.add(id(n.body[0].value))
    return out


def _sender_name(call: ast.Call) -> Optional[str]:
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else None


def read_e2e(folder: Path, entries: Set[Entry]) -> Dict[Entry, List[str]]:
    """{(kind, name): ["tests/x.py:LINE", ...]} for every entry that the e2e code of the test files in `folder` exercises (see the module doc)."""
    commands = {n for k, n in entries if k == "command"}
    events = {n for k, n in entries if k == "event"}
    used: Dict[Entry, List[str]] = {}
    for path in sorted(folder.glob("test_*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        skip = _docstrings(tree)
        for scope in _e2e_nodes(tree):
            for n in ast.walk(scope):
                where = "%s/%s:%d" % (folder.name, path.name, getattr(n, "lineno", 0))
                if isinstance(n, ast.Call) and _sender_name(n) in SENDERS and n.args and isinstance(n.args[0], ast.Constant) \
                        and isinstance(n.args[0].value, str) and n.args[0].value in commands:
                    used.setdefault(("command", n.args[0].value), []).append(where)
                elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value in events and id(n) not in skip:
                    used.setdefault(("event", n.value), []).append(where)
    return used


# ---------------------------------------------------------------------------------------------------------------------------------------------
#  The list, and main's copy of it
# ---------------------------------------------------------------------------------------------------------------------------------------------
def read_rows(path: Path = LIST) -> List[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def rows_of_main(root: Path = ROOT) -> Optional[List[dict]]:
    """The rows of the list as `origin/main` has them; None when main has no copy yet (the pull request that creates the list)."""
    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8")
    if git("rev-parse", "--verify", "--quiet", "origin/main").returncode != 0:
        raise AssertionError("WHERE origin/main of %s. WHAT: no ref origin/main in this checkout, so main's list cannot be read. "
                             "FIX: `git fetch origin main` (the workflow checks out with fetch-depth 0). %s" % (root, RULE))
    shown = git("show", "origin/main:" + LIST_RELATIVE)
    return json.loads(shown.stdout) if shown.returncode == 0 else None


def problems(mirror: Dict[Entry, int], used: Dict[Entry, List[str]], rows: List[dict], main_rows: Optional[List[dict]]) -> List[str]:
    """Every way the mirror, the e2e tests and the list disagree, each as WHERE / WHAT / FIX / RULE."""
    out: List[str] = []
    listed: Dict[Entry, dict] = {}
    for i, row in enumerate(rows):
        where = "%s: row %d" % (LIST_RELATIVE, i + 1)
        if not isinstance(row, dict) or set(row) != {"kind", "name", "why"} or row["kind"] not in ("command", "event") \
                or not isinstance(row["name"], str) or not isinstance(row["why"], str):
            out.append("%s. WHAT: not a row {kind: command|event, name, why}. FIX: write the row as those three fields. %s" % (where, RULE))
            continue
        key = (row["kind"], row["name"])
        if not row["why"].strip():
            out.append("%s (%s %s). WHAT: the row has no why. FIX: say why no e2e of the core can exercise it, or remove the row. %s"
                       % (where, *key, RULE))
        if key in listed:
            out.append("%s (%s %s). WHAT: listed twice. FIX: keep one row. %s" % (where, *key, RULE))
        listed[key] = row
        if key not in mirror:
            out.append("%s (%s %s). WHAT: the entry is not in the protocol mirror any more. FIX: remove the row, the list burns down. %s"
                       % (where, *key, RULE))
        elif key in used:
            out.append("%s (%s %s). WHAT: an e2e exercises it now (%s). FIX: remove the row, the list burns down. %s"
                       % (where, *key, used[key][0], RULE))
        if main_rows is not None and key not in {(r.get("kind"), r.get("name")) for r in main_rows if isinstance(r, dict)}:
            out.append("%s (%s %s). WHAT: main's list has no such row, and the list may only shrink. FIX: write an e2e that exercises it "
                       "(%s) instead of a row. %s"
                       % (where, *key, "a call of the client's send with the name" if key[0] == "command" else "a wait on the event", RULE))
    for key, line in sorted(mirror.items(), key=lambda kv: kv[1]):
        if key not in used and key not in listed:
            how = ("a test marked e2e that calls `send(\"%s\", ...)` on the core's client" % key[1] if key[0] == "command"
                   else "a test marked e2e that waits on the event \"%s\"" % key[1])
            out.append("src/invisible_core/juggler/protocol.py:%d (%s %s). WHAT: it is in the protocol mirror and no e2e test of the core exercises "
                       "it, and no row of %s lists it. FIX: add %s. %s" % (line, key[0], key[1], LIST_RELATIVE, how, RULE))
    return out


# ---------------------------------------------------------------------------------------------------------------------------------------------
#  The check on this checkout
# ---------------------------------------------------------------------------------------------------------------------------------------------
def test_every_juggler_entry_is_exercised_by_an_e2e_or_listed():
    mirror = read_mirror()
    found = problems(mirror, read_e2e(TESTS, set(mirror)), read_rows(), rows_of_main())
    assert not found, "\n".join(["the Juggler protocol and its e2e tests disagree:"] + found)


def test_the_reader_finds_the_mirror_and_some_e2e():
    """An empty derivation is a green that checks nothing: the floors."""
    mirror = read_mirror()
    assert sum(1 for k, _ in mirror if k == "command") >= 70 and sum(1 for k, _ in mirror if k == "event") >= 30
    used = read_e2e(TESTS, set(mirror))
    assert ("command", "Browser.enable") in used, "the e2e of the crash reporter sends Browser.enable: the reader does not see it"


def test_every_listed_entry_has_a_why():
    assert all(isinstance(r, dict) and str(r.get("why", "")).strip() for r in read_rows()), "a row of %s has no why" % LIST_RELATIVE


# ---------------------------------------------------------------------------------------------------------------------------------------------
#  Known-bad inputs, each with a positive beside it
# ---------------------------------------------------------------------------------------------------------------------------------------------
MIRROR_SOURCE = ("COMMANDS = {'Page.navigate': {'params': None},\n"
                 " 'Page.reload': {'params': None}}\n"
                 "EVENTS = {'Page.ready': {},\n"
                 " 'Page.crashed': {}}\n")


def source(*lines: str) -> str:
    """A test file written line by line."""
    return "\n".join(lines) + "\n"


SENDS_NAVIGATE = source("import pytest", "", "@pytest.mark.e2e", "def test_a(c):", "    c.send('Page.navigate', {})")
WAITS_READY = source("import pytest", "", "@pytest.mark.e2e", "class TestA:", "    def test_a(self, c):", "        c.wait_for('Page.ready')")


def _tree(tmp_path: Path, test_source: str) -> Tuple[Dict[Entry, int], Dict[Entry, List[str]]]:
    (tmp_path / "protocol.py").write_text(MIRROR_SOURCE, encoding="utf-8")
    folder = tmp_path / "tests"
    folder.mkdir(exist_ok=True)
    (folder / "test_x.py").write_text(test_source, encoding="utf-8")
    mirror = read_mirror(tmp_path / "protocol.py")
    return mirror, read_e2e(folder, set(mirror))


def row(kind: str, name: str, why: str = "no e2e of the core drives a page") -> dict:
    return {"kind": kind, "name": name, "why": why}


def test_the_mirror_is_read_with_the_line_of_each_entry(tmp_path):
    mirror, _ = _tree(tmp_path, "")
    assert mirror == {("command", "Page.navigate"): 1, ("command", "Page.reload"): 2, ("event", "Page.ready"): 3, ("event", "Page.crashed"): 4}


def test_a_function_marked_e2e_that_sends_a_command_exercises_it(tmp_path):
    _, used = _tree(tmp_path, SENDS_NAVIGATE)
    assert set(used) == {("command", "Page.navigate")}


def test_a_module_marked_e2e_exercises_what_any_of_its_functions_calls(tmp_path):
    _, used = _tree(tmp_path, "import pytest\npytestmark = [pytest.mark.e2e, pytest.mark.skipif(False, reason='x')]\n\n"
                              "def helper(c):\n    c.startup_send('Page.reload')\n")
    assert set(used) == {("command", "Page.reload")}


def test_a_waited_event_in_an_e2e_class_is_exercised(tmp_path):
    _, used = _tree(tmp_path, WAITS_READY)
    assert set(used) == {("event", "Page.ready")}


def test_a_command_that_is_only_mentioned_is_not_exercised(tmp_path):
    """The known-bad input: the name in a docstring, in a comment, as an argument of something that is not a sender, in a test that is not e2e."""
    mirror, used = _tree(tmp_path, "import pytest\n\n"
                                   "@pytest.mark.e2e\n"
                                   "def test_a(c):\n    '''Page.navigate and Page.ready'''\n    # c.send('Page.reload')\n    print('Page.navigate')\n"
                                   "    c.other('Page.reload')\n\n"
                                   "def test_b(c):\n    c.send('Page.navigate', {})\n    assert 'Page.ready'\n")
    assert used == {}
    assert len(problems(mirror, used, [], None)) == 4


def test_an_entry_with_no_e2e_and_no_row_is_red_and_says_where_what_fix_rule(tmp_path):
    mirror, used = _tree(tmp_path, SENDS_NAVIGATE)
    found = problems(mirror, used, [row("command", "Page.reload"), row("event", "Page.ready")], [row("command", "Page.reload"), row("event", "Page.ready")])
    assert len(found) == 1 and found[0].startswith("src/invisible_core/juggler/protocol.py:4 (event Page.crashed). WHAT:")
    assert "FIX:" in found[0] and "Rule T90" in found[0]


def test_every_entry_exercised_or_listed_is_green(tmp_path):
    mirror, used = _tree(tmp_path, SENDS_NAVIGATE)
    rows = [row("command", "Page.reload"), row("event", "Page.ready"), row("event", "Page.crashed")]
    assert problems(mirror, used, rows, None) == []            # main has no copy yet: every row is accepted
    assert problems(mirror, used, rows, list(rows)) == []      # main has the same rows


def test_a_row_that_main_lacks_is_red(tmp_path):
    mirror, used = _tree(tmp_path, SENDS_NAVIGATE)
    rows = [row("command", "Page.reload"), row("event", "Page.ready"), row("event", "Page.crashed")]
    found = problems(mirror, used, rows, rows[:2])
    assert len(found) == 1 and "main's list has no such row" in found[0] and "Page.crashed" in found[0]


def test_a_row_of_an_entry_that_is_exercised_or_gone_is_red(tmp_path):
    mirror, used = _tree(tmp_path, SENDS_NAVIGATE)
    rows = [row("command", "Page.reload"), row("event", "Page.ready"), row("event", "Page.crashed"),
            row("command", "Page.navigate"), row("command", "Page.gone")]
    found = problems(mirror, used, rows, rows)
    assert len(found) == 2
    assert any("Page.navigate" in f and "an e2e exercises it now" in f for f in found)
    assert any("Page.gone" in f and "not in the protocol mirror any more" in f for f in found)


def test_a_row_without_a_why_or_twice_or_malformed_is_red(tmp_path):
    mirror, used = _tree(tmp_path, SENDS_NAVIGATE)
    rows = [row("command", "Page.reload", "  "), row("event", "Page.ready"), row("event", "Page.ready"), row("event", "Page.crashed"),
            {"kind": "event", "name": "Page.ready"}]
    found = problems(mirror, used, rows, rows)
    assert any("has no why" in f for f in found) and any("listed twice" in f for f in found) and any("not a row" in f for f in found)


def test_the_rows_of_main_are_read_from_origin_main(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", *args], check=True, capture_output=True)
    git("init", "-q")
    with pytest.raises(AssertionError, match="no ref origin/main"):
        rows_of_main(tmp_path)
    (tmp_path / "x").write_text("x", encoding="utf-8")
    git("add", "x")
    git("commit", "-q", "-m", "x")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    assert rows_of_main(tmp_path) is None                      # main without the list: the pull request that creates it
    (tmp_path / "ci").mkdir()
    (tmp_path / LIST_RELATIVE).write_text(json.dumps([row("event", "Page.ready")]), encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "list")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    assert rows_of_main(tmp_path) == [row("event", "Page.ready")]

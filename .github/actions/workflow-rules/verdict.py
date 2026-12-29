"""The organization's guard: what a change may do without a confirmation (.github/workflows/guard.yml).

    python verdict.py --root change --base <commit> --head HEAD --repo <owner/name> --scripts core/scripts

The base and the change are read from git objects, and nothing of the change is run. Green, or red with each thing lost in one line.
The list is of what is FREE, and it is short. Every other change takes something, so a path nobody has thought of is red.

Free:
1. `docs/**` except `.py`, and a `.md` outside `tests/`, `ci/`, `scripts/` and `.github/`;
2. the product: `src/<package>/**` of a package the base already has, except what is under `testing`, a `conftest.py`, a file that
   names pytest and a module `pyproject.toml` declares as a plugin of pytest.
Free, and said in a `JUDGE` line for who reads the diff:
3. a new test file of `tests/` (`test_*.py`, `*_test.py`);
4. a change of a test file that no other file of `tests/` imports, with no test gone, skipped or left with fewer assertions or cases
   (scripts/ci_tests_not_weakened.py of `main` of this repository);
5. a list of proofs or of open defects that only gains rows: read as JSON, every row of the base is there, the same and in the same
   order, and each new row has a name no other row has (`only_gains`).
A test file of 3 or 4 is not free if it gains a way to end or change the whole run. Anywhere in it: `os._exit`, `os.abort`,
`pytest.exit`, or a use of pytest other than `pytest.<name>` with a name of `PYTEST_NAMES` that is read further, called, a
decorator, a type or, for a mark and an `.Exception`, a value. In what runs when it is imported also
another exit, `sys.modules`, `pytest_plugins`, MonkeyPatch, the working folder or the environment, and a write into a module it
imports. No link is free.

A registry that loses a row and a list that excuses something and gains an entry are also said as such (lists.txt).

What this does not do: it reads text and runs nothing. The code a change puts under judgment runs in the same process as the tests,
so what a product module or a test file does to the rest of the run as it runs, the other test files included, is not decided here,
and a text can hide what it does from a reading of it. That is for the results of the run and for who reads the diff.
"""
from __future__ import annotations

import argparse
import ast
import collections
import io
import json
import posixpath
import re
import subprocess
import sys
import tokenize
import tomllib
from dataclasses import dataclass
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
LISTS_FILE = HERE / "lists.txt"

TEST_FILE = re.compile(r"tests/(?:.*/)?(?:test_[^/]*|[^/]*_test)\.py")
#: Characters that end a line for one YAML reader and not for another.
ODD = re.compile("[\x85\u2028\u2029\ufeff\r]")
#: In all the text of a test file: each one leaves the process, or pytest, whoever calls it.
ENDS_WHEREVER = frozenset(("os._exit", "os.abort", "pytest.exit"))
#: In what runs when a test file is imported, which is before the tests of the other files.
ENDS_AT_IMPORT = frozenset(("os.kill", "sys.exit", "exit", "quit", "SystemExit", "sys.modules", "pytest.MonkeyPatch"))
CHANGES_AT_IMPORT = frozenset(("os.chdir", "os.putenv", "os.unsetenv", "os.environ.setdefault", "os.environ.update",
                               "os.environ.pop", "os.environ.clear"))
#: The names a test file may take from pytest, each written `pytest.<name>`.
PYTEST_NAMES = frozenset(("mark", "fixture", "raises", "param", "approx", "skip", "fail", "importorskip", "warns", "MonkeyPatch",
                          "TempPathFactory", "FixtureRequest", "CaptureFixture", "TestReport", "UsageError"))
PYTEST_MODULES = ("pytest", "_pytest")
#: Calls that take a module, or a thing of one, by its name in a string.
BY_NAME = frozenset(("__import__", "import_module", "importorskip", "find_spec", "resolve_name", "patch", "setattr", "delattr",
                     "getattr"))

#: The lists where one row more can only ask more, with the key that names a row in each.
GAIN_ROWS = {"ci/regressions.json": "test", "tools/regressions.json": "test", "ci/required-suites.json": "id",
             "tools/open-defects.json": "id"}
FLOOR = re.compile(r"ci/required-suites\.d/(?!consumed\.json$)[a-z0-9][a-z0-9._-]*\.json")
#: What a new row may hold. Any other key can excuse, replace or move something.
PROOF_KEYS = frozenset(("test", "os", "why_os", "defect", "fix", "red_on_old", "red_kind", "error", "why", "pr", "added", "forced"))
SUITE_KEYS = frozenset(("id", "giro", "os", "min_tests", "exact", "tests", "marker", "needs_root", "note", "timeout_minutes",
                        "needs_retail"))


@dataclass(frozen=True)
class Loss:
    what: str
    before: str = ""
    after: str = ""

    def shown(self) -> list[str]:
        """The lines that say what went and what came, for the losses that are made of lines."""
        return [f"- {line}" for line in self.before.splitlines()] + [f"+ {line}" for line in self.after.splitlines()]


class CannotJudge(Exception):
    pass


def git(root, *args: str, binary: bool = False):
    done = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *args], capture_output=True, check=False)
    if done.returncode:
        raise CannotJudge(f"git {' '.join(args[:3])}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout if binary else done.stdout.decode("utf-8", "replace")


class Tree:
    """The files of one commit."""

    def __init__(self, root, rev: str):
        self.root, self.rev = root, rev
        self.blobs: dict[str, str] = {}
        self.modes: dict[str, str] = {}
        for row in git(root, "ls-tree", "-r", "-z", "--full-tree", rev).split("\0"):
            if row:
                meta, path = row.split("\t", 1)
                self.modes[path], _, self.blobs[path] = meta.split()
        self._yaml: dict[str, object] = {}
        self._raw: dict[str, bytes] = {}

    def entry(self, path: str) -> tuple[str | None, str | None]:
        return self.modes.get(path), self.blobs.get(path)

    def raw(self, path: str) -> bytes | None:
        oid = self.blobs.get(path)
        if oid is None or self.modes[path] == "160000":
            return None
        if oid not in self._raw:
            self._raw[oid] = git(self.root, "cat-file", "-p", oid, binary=True)
        return self._raw[oid]

    def text(self, path: str) -> str | None:
        raw = self.raw(path)
        return None if raw is None else raw.decode("utf-8", "replace").replace("\r\n", "\n")

    def yaml(self, path: str) -> dict:
        if path not in self._yaml:
            try:
                data = yaml.safe_load(self.text(path) or "") or {}
            except yaml.YAMLError as error:
                raise CannotJudge(f"{path} of {self.rev} is not YAML: {error}") from None
            self._yaml[path] = data if isinstance(data, dict) else {}
        return self._yaml[path]

    def workflows(self) -> dict[str, dict]:
        return {path: self.yaml(path) for path in sorted(self.blobs) if is_workflow(path)}


def is_workflow(path: str) -> bool:
    return re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path) is not None


def jobs_of(data: dict) -> dict:
    jobs = data.get("jobs") if isinstance(data, dict) else None
    return {str(name): job for name, job in (jobs or {}).items() if isinstance(job, dict)} if isinstance(jobs, dict) else {}


def needs_of(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else [str(name) for name in needs]


def steps_of(job: dict) -> list[dict]:
    return [step for step in job.get("steps") or [] if isinstance(step, dict)]


def is_gate(name: str, job: dict) -> bool:
    return name == "gate" or str(job.get("name", "")).strip() == "gate"


def local_workflow(job: dict) -> str | None:
    uses = str(job.get("uses") or "")
    return uses[2:] if uses.startswith("./.github/workflows/") else None


def behind_gate(workflows: dict[str, dict]) -> set[tuple[str, str]]:
    """(file, job) of every job a `gate` reports: itself, what it needs, and the jobs of the local workflows these call."""
    found: set[tuple[str, str]] = set()
    todo = [(file, name) for file, data in workflows.items() for name, job in jobs_of(data).items() if is_gate(name, job)]
    while todo:
        file, name = todo.pop()
        jobs = jobs_of(workflows.get(file, {}))
        if (file, name) in found or name not in jobs:
            continue
        found.add((file, name))
        todo += [(file, other) for other in needs_of(jobs[name])]
        callee = local_workflow(jobs[name])
        if callee in workflows:
            todo += [(callee, other) for other in jobs_of(workflows[callee])]
    return found


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def code_lines(text) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip() and not line.strip().startswith("#")]


# -- what is free -----------------------------------------------------------------------------------------------------------------

def pyproject(tree: Tree, path: str) -> dict:
    text = tree.text(path)
    try:
        return tomllib.loads(text or "")
    except tomllib.TOMLDecodeError as error:
        raise CannotJudge(f"{path} cannot be read: {error}") from None


def pytest_section(tree: Tree, path: str) -> str:
    """What of a pyproject.toml pytest reads."""
    data = pyproject(tree, path)
    found = [data.get("tool", {}).get("pytest"), data.get("project", {}).get("entry-points", {}).get("pytest11")]
    return "" if found == [None, None] else canonical(found)


def is_document(path: str) -> bool:
    low = path.casefold()
    if low.startswith("docs/"):
        return not low.endswith(".py")
    return low.endswith(".md") and not low.startswith(("tests/", "ci/", "scripts/", ".github/"))


def plugin_files(tree: Tree) -> set[str]:
    """The files of `src` pyproject.toml declares as plugins of pytest, by entry point or by `-p`."""
    data = pyproject(tree, "pyproject.toml")
    named = [str(value).split(":")[0] for value in data.get("project", {}).get("entry-points", {}).get("pytest11", {}).values()]
    addopts = data.get("tool", {}).get("pytest", {}).get("ini_options", {}).get("addopts", "")
    named += re.findall(r"-p\s*([\w.]+)", addopts if isinstance(addopts, str) else " ".join(addopts))
    return {f"src/{name.replace('.', '/')}{end}" for name in named for end in (".py", "/__init__.py")}


def is_product(base: Tree, head: Tree, plugins: set[str], path: str) -> bool:
    top, *rest = path.split("/")
    if top != "src" or len(rest) < 2 or f"src/{rest[0]}/__init__.py" not in base.blobs:
        return False
    return not ("testing" in rest or rest[-1] in ("testing.py", "conftest.py") or path in plugins
                or any("pytest" in (tree.text(path) or "").lower() for tree in (base, head)))


def is_imported(base: Tree, path: str) -> bool:
    """A test file other files of tests/ import: their helper as much as a test."""
    stem = posixpath.basename(path)[:-3]
    done = subprocess.run(["git", "-C", str(base.root), "grep", "-lzwF", stem, base.rev, "--", "tests/"], capture_output=True, check=False)
    if done.returncode > 1:
        raise CannotJudge(f"git grep: {done.stderr.decode('utf-8', 'replace').strip()}")
    names = [row.split(":", 1)[1] for row in done.stdout.decode("utf-8", "replace").split("\0") if row]
    line = re.compile(rf"^\s*(?:from|import)\s[^#\n]*\b{re.escape(stem)}\b", re.MULTILINE)
    return any(other != path and line.search(base.text(other) or "") for other in names)


# -- a test file that can end or change the whole run -----------------------------------------------------------------------------

def bound_by_imports(module: ast.Module) -> dict[str, str]:
    """What each name an import binds stands for."""
    found = {}
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                found[alias.asname or alias.name] = f"{'.' * node.level}{node.module or ''}.{alias.name}"
    return found


def origin(node, names: dict[str, str]) -> str:
    """`os._exit` however a file writes it with names, dots and `getattr`; empty for anything else."""
    if isinstance(node, ast.Name):
        return names.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        inner, attr = node.value, node.attr
    elif (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "getattr" and len(node.args) > 1
          and isinstance(node.args[1], ast.Constant)):
        inner, attr = node.args[0], node.args[1].value
    else:
        return ""
    before = origin(inner, names)
    return f"{before}.{attr}" if before else ""


def written_into(node, names: dict[str, str]) -> str:
    """The imported name a write goes into, or nothing."""
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return names.get(node.id, "") if isinstance(node, ast.Name) else ""


def at_import(module: ast.Module):
    """(top statement, node) of what runs when a file is imported: not the body of a function, unless the importing code names it,
    and not what only running the file by hand runs."""
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    local = {node.name: node for node in module.body if isinstance(node, (*functions, ast.ClassDef))}
    todo = [(top, top) for top in module.body]
    followed = set()
    while todo:
        top, node = todo.pop()
        if isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'":
            todo += [(top, inner) for inner in node.orelse]
            continue
        yield top, node
        if isinstance(node, functions):
            children = [*node.decorator_list, node.args, *([node.returns] if node.returns else [])]
        else:
            children = ast.iter_child_nodes(node)
        todo += [(top, child) for child in children]
        if isinstance(node, ast.Name) and node.id in local and node.id not in followed:
            followed.add(node.id)
            named = local[node.id]
            runs = [named] if isinstance(named, functions) else [each for each in named.body if isinstance(each, functions)]
            todo += [(named, inner) for function in runs for inner in function.body]


def by_the_name_of_pytest(node) -> bool:
    return (isinstance(node, ast.Constant) and isinstance(node.value, str)
            and re.match(r"_?pytest($|[.:])", node.value) is not None)


def a_table_of_names(node, names: dict[str, str]) -> bool:
    """`sys.modules`, `globals()` and their like: what takes a module out of them takes it by its name."""
    return (origin(node, names) == "sys.modules" or getattr(node, "attr", "") == "__dict__"
            or getattr(node, "id", "") == "__builtins__"
            or isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("globals", "locals", "vars"))


def root_of(node) -> str:
    """The name a chain of attributes, items and calls starts from."""
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else ""


def kept_name_of_pytest(node) -> bool:
    """`pytest.<name>` and what is read from it, as a value to keep: with another name it can be written into out of sight.
    A mark is data, and the exception a function of pytest raises is what a test catches."""
    if not isinstance(node, ast.Attribute) or node.attr == "Exception":
        return False
    first = node
    while isinstance(first.value, ast.Attribute):
        first = first.value
    return getattr(first.value, "id", "") == "pytest" and first.attr != "mark"


def other_uses_of_pytest(top, names: dict[str, str], types: set[int]):
    """The nodes of a statement that reach pytest in another way than `pytest.<name>` with a name of PYTEST_NAMES, read further,
    called, decorating or naming a type."""
    nodes = list(ast.walk(top))
    listed = {id(node.value) for node in nodes if isinstance(node, ast.Attribute) and node.attr in PYTEST_NAMES}
    used = {id(node.value) for node in nodes if isinstance(node, ast.Attribute)} | types
    used |= {id(node.func) for node in nodes if isinstance(node, ast.Call)}
    used |= {id(each) for node in nodes for each in getattr(node, "decorator_list", ())}
    for node in nodes:
        if isinstance(node, ast.Import):
            other = any(alias.name.split(".")[0] == "_pytest" or alias.asname in PYTEST_MODULES
                        or alias.name.split(".")[0] == "pytest" and (alias.asname or alias.name != "pytest") for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            other = ((node.module or "").split(".")[0] in PYTEST_MODULES
                     or any(name in PYTEST_MODULES for alias in node.names for name in (alias.name, alias.asname)))
        elif isinstance(node, ast.Name):
            other = node.id in PYTEST_MODULES and id(node) not in listed
        elif isinstance(node, (ast.Attribute, ast.Subscript)):
            attr = getattr(node, "attr", "")
            other = (attr in PYTEST_MODULES
                     or id(node) not in used and kept_name_of_pytest(node)
                     or root_of(node) == "pytest" and (attr.startswith("_") or not isinstance(node.ctx, ast.Load))
                     or isinstance(node, ast.Subscript) and a_table_of_names(node.value, names) and by_the_name_of_pytest(node.slice))
        elif isinstance(node, ast.Call):
            called = getattr(node.func, "attr", getattr(node.func, "id", ""))
            given = [*node.args, *(keyword.value for keyword in node.keywords)]
            other = (called in ("setattr", "delattr") and bool(node.args) and root_of(node.args[0]) == "pytest"
                     or (called in BY_NAME or a_table_of_names(getattr(node.func, "value", None), names))
                     and any(map(by_the_name_of_pytest, given)))
        else:
            other = False
        if other:
            yield node


def types_only(module: ast.Module) -> set[int]:
    """The nodes of the annotations that call nothing: a name there says a type."""
    found = set()
    for node in ast.walk(module):
        for note in (getattr(node, "annotation", None), getattr(node, "returns", None)):
            if note is not None and not any(isinstance(each, ast.Call) for each in ast.walk(note)):
                found.update(map(id, ast.walk(note)))
    return found


def run_changes(raw: bytes) -> collections.Counter:
    """What in a test file can end or change the whole run, each with the top statement it is in."""
    module = ast.parse(raw)
    names = bound_by_imports(module)
    found: collections.Counter = collections.Counter()

    def add(what: str, top) -> None:
        found[what, ast.dump(top)] += 1

    def read(node) -> str:
        loads = isinstance(getattr(node, "ctx", ast.Load()), ast.Load)
        return origin(node, names) if isinstance(node, (ast.Name, ast.Attribute, ast.Call)) and loads else ""

    types = types_only(module)
    for top in module.body:
        for node in ast.walk(top):
            if read(node) in ENDS_WHEREVER:
                add(read(node), top)
        for node in other_uses_of_pytest(top, names, types):
            add(f"pytest used another way ({ast.unparse(node)[:60]})", top)
    for top, node in at_import(module):
        if read(node) in ENDS_AT_IMPORT and id(node) not in types:
            add(read(node), top)
        if isinstance(node, ast.Name) and node.id == "pytest_plugins" and isinstance(node.ctx, ast.Store):
            add("pytest_plugins", top)
        elif (isinstance(node, (ast.Attribute, ast.Subscript)) and not isinstance(node.ctx, ast.Load)
              and written_into(node, names)):
            add(f"a write into {written_into(node, names)}", top)
        elif isinstance(node, ast.Call):
            if origin(node.func, names) in CHANGES_AT_IMPORT:
                add(origin(node.func, names), top)
            elif getattr(node.func, "id", "") in ("setattr", "delattr") and node.args and written_into(node.args[0], names):
                add(f"a write into {written_into(node.args[0], names)}", top)
    return found


def run_trouble(base: Tree, head: Tree, path: str) -> list[str]:
    """What a change adds to a test file that can end or change the whole run."""
    try:
        encoding = tokenize.detect_encoding(io.BytesIO(head.raw(path)).readline)[0]
        if encoding not in ("utf-8", "utf-8-sig"):
            return [f"its text is declared as {encoding}"]
        had = run_changes(base.raw(path)) if path in base.blobs else collections.Counter()
        return sorted({what for what, _ in run_changes(head.raw(path)) - had})
    except (SyntaxError, ValueError):
        return ["Python cannot read it"]


# -- what a change of a workflow or of an action takes, in words -------------------------------------------------------------------

def align(old: list[str], new: list[str]) -> tuple[list[str], list[str]]:
    """(the old lines that are gone, the lines that are added)."""
    size = [[0] * (len(new) + 1) for _ in range(len(old) + 1)]
    for i in range(len(old) - 1, -1, -1):
        for j in range(len(new) - 1, -1, -1):
            size[i][j] = size[i + 1][j + 1] + 1 if old[i] == new[j] else max(size[i + 1][j], size[i][j + 1])
    i = j = 0
    lost, added = [], []
    while i < len(old) and j < len(new):
        if old[i] == new[j]:
            i, j = i + 1, j + 1
        elif size[i + 1][j] >= size[i][j + 1]:
            lost.append(old[i])
            i += 1
        else:
            added.append(new[j])
            j += 1
    return lost + old[i:], added + new[j:]


def action_name(step: dict) -> str:
    return str(step.get("uses") or "").split("@", 1)[0]


def step_label(step: dict) -> str:
    if step.get("name"):
        return str(step["name"])
    if step.get("uses"):
        return action_name(step)
    lines = code_lines(step.get("run"))
    return lines[0] if lines else "?"


def pair_steps(old: list[dict], new: list[dict]) -> dict[int, int]:
    """Which step of the change each step of the base became: by name, then by action or by the lines of `run`."""
    pairs: dict[int, int] = {}
    free = set(range(len(new)))

    def take(i: int, choose) -> None:
        if i not in pairs:
            best = max(sorted(free), key=lambda j: choose(old[i], new[j]), default=None)
            if best is not None and choose(old[i], new[best]) > 0:
                pairs[i] = best
                free.discard(best)

    def same_name(a, b):
        return 1 if a.get("name") and a.get("name") == b.get("name") else 0

    def same_body(a, b):
        return 1 if (a.get("run"), a.get("uses"), canonical(a.get("with"))) == (b.get("run"), b.get("uses"), canonical(b.get("with"))) else 0

    def alike(a, b):
        if a.get("uses") or b.get("uses"):
            return 1 if a.get("uses") and b.get("uses") and action_name(a) == action_name(b) else 0
        return len(set(code_lines(a.get("run"))) & set(code_lines(b.get("run"))))

    for choose in (same_name, same_body, alike):
        for i in range(len(old)):
            take(i, choose)
    return pairs


def key_changes(place: str, old: dict, new: dict, skip: tuple = ()) -> list[Loss]:
    """The keys of a workflow, a job or a step that are not what they were."""
    found = []
    for key in sorted({*old, *new}, key=str):
        was, now = old.get(key), new.get(key)
        if key in skip or canonical(was) == canonical(now):
            continue
        said = "on" if key is True else str(key)  # YAML 1.1 reads the key `on` as true
        if said in ("env", "with") and isinstance(was or {}, dict) and isinstance(now or {}, dict):
            was, now = was or {}, now or {}
            for name in sorted({*was, *now}, key=str):
                if canonical(was.get(name)) == canonical(now.get(name)):
                    continue
                if said == "with":
                    found.append(Loss(f"{place}: the input `{name}` of `{action_name(old) or action_name(new)}` changes"))
                else:
                    how = "changes or is gone" if name in was else "is added"
                    found.append(Loss(f"{place}: the variable `{name}` {how}"))
        elif said == "strategy" and canonical((was or {}).get("matrix")) != canonical((now or {}).get("matrix")):
            found.append(Loss(f"{place}: the legs of its matrix change"))
        elif said == "if":
            found.append(Loss(f"{place}: its `if` changes what runs"))
        else:
            found.append(Loss(f"{place}: `{said}` changes"))
    return found


def step_changes(place: str, old: list[dict], new: list[dict], gate: bool) -> list[Loss]:
    found = []
    pairs = pair_steps(old, new)
    for i, was in enumerate(old):
        where = f"{place} step `{step_label(was)}`"
        now = new[pairs[i]] if i in pairs else None
        if now is None or bool(was.get("run")) != bool(now.get("run")) or action_name(was) != action_name(now):
            found.append(Loss(f"{where} is gone or replaced"))
            continue
        if was.get("run") != now.get("run"):
            lost, added = align(code_lines(was.get("run")), code_lines(now.get("run")))
            what = ("the body of `gate` changes" if gate else "lines of its `run` are gone or changed" if lost
                    else "lines are added to its `run`" if added else "its `run` changes")
            found.append(Loss(f"{where}: {what}", "\n".join(lost), "\n".join(added)))
        found += key_changes(where, was, now, ("run",))
    for j, step in enumerate(new):
        if j not in pairs.values():
            where = f"{place} new step `{step_label(step)}`"
            found.append(Loss(f"{where}: the body of `gate` changes" if gate else f"{where} is added"))
    order = [pairs[i] for i in sorted(pairs)]
    moved = [i for i in sorted(pairs) if order != sorted(order) and sorted(order)[sorted(pairs).index(i)] != pairs[i]]
    if moved:
        found.append(Loss(f"{place}: step `{step_label(old[moved[0]])}` is moved"))
    return found


def explain(base: Tree, head: Tree, path: str) -> list[Loss]:
    """What a change of a workflow or of an action takes, in words. Empty where it has none: the file is then said by its name."""
    if path not in base.blobs or path not in head.blobs or any(ODD.search(tree.text(path)) for tree in (base, head)):
        return []
    if re.fullmatch(r".*/action\.ya?ml", path):
        old, new = base.yaml(path), head.yaml(path)
        was, now = old.get("runs") or {}, new.get("runs") or {}
        return (key_changes(path, old, new, ("runs",)) + key_changes(path, was, now, ("steps",))
                + step_changes(path, steps_of(was), steps_of(now), False))
    if not is_workflow(path):
        return []
    old, new = base.yaml(path), head.yaml(path)
    found = key_changes(path, old, new, ("jobs",))
    had, has = behind_gate(base.workflows()), behind_gate(head.workflows())
    before, after = jobs_of(old), jobs_of(new)
    for name in [*before, *(name for name in after if name not in before)]:
        place = f"{path}:{name}"
        if name not in after:
            found.append(Loss(f"{place} is gone"))
        elif name not in before:
            found.append(Loss(f"{place} is added"))
        else:
            if (path, name) in had - has:
                found.append(Loss(f"{place} is no longer behind `gate`"))
            found += key_changes(place, before[name], after[name], ("steps",))
            found += step_changes(place, steps_of(before[name]), steps_of(after[name]), is_gate(name, before[name]))
    return found


def strict(raw: bytes):
    """A JSON text that every reader reads the same: a key written twice is an error."""
    def table(pairs):
        if len({key for key, _ in pairs}) != len(pairs):
            raise ValueError("a key is written twice")
        return dict(pairs)

    return json.loads(raw.decode("utf-8"), object_pairs_hook=table)


def a_proof_of(head: Tree, test) -> bool:
    """A test, or a test file, this repository can see."""
    if not isinstance(test, str):
        return False
    path = test.split("::")[0]
    return TEST_FILE.fullmatch(path) is not None and path in head.blobs


def only_gains(base: Tree, head: Tree, path: str) -> str | None:
    """None for what is not a list of rows that ask more, empty when it only gains them, else why the change is not that."""
    floor = FLOOR.fullmatch(path) is not None and path not in base.blobs
    if path not in head.blobs or not floor and (path not in GAIN_ROWS or path not in base.blobs):
        return None
    try:
        if floor:
            more = strict(head.raw(path))
            suites = {row["id"] for row in strict(head.raw("ci/required-suites.json"))}
            fits = isinstance(more, dict) and more and all(
                name in suites and type(count) is int and count > 0 for name, count in more.items())
            return "" if fits else "a floor may only ask more tests of a suite that is there"
        was, now = strict(base.raw(path)), strict(head.raw(path))
    except (KeyError, TypeError, ValueError) as error:
        return f"it cannot be read ({error})"
    if not isinstance(was, list) or not isinstance(now, list):
        return "it is not a list"
    had, new = [json.dumps(row) for row in was], []
    kept = 0
    for row in now:
        if kept < len(had) and json.dumps(row) == had[kept]:
            kept += 1
        else:
            new.append(row)
    if kept < len(had):
        return "a row is changed, gone or moved"
    key = GAIN_ROWS[path]
    names = collections.Counter(str(row.get(key)).casefold() for row in now if isinstance(row, dict))
    for row in new:
        if not isinstance(row, dict) or not isinstance(row.get(key), str) or names[row[key].casefold()] != 1:
            return f"a new row needs a `{key}` no other row has"
        if path == "tools/open-defects.json":
            fits = set(row) == {"id", "area", "since"}
        elif path == "ci/required-suites.json":
            tests = row.get("tests")
            fits = (set(row) <= SUITE_KEYS and type(row.get("min_tests")) is int and row["min_tests"] > 0
                    and isinstance(tests, list) and bool(tests) and all(a_proof_of(head, test) for test in tests))
        else:
            fits = set(row) <= PROOF_KEYS and a_proof_of(head, row[key])
        if not fits:
            return f"the new row {row[key]} is not only one more thing to prove"
    return ""


def judge_losses(base: Tree, head: Tree) -> list[Loss]:
    """What the changes of the files that are not free take. The `JUDGE` lines of the test files are printed."""
    changed = sorted(path for path in {*base.blobs, *head.blobs} if base.entry(path) != head.entry(path))
    plugins = plugin_files(base) | plugin_files(head)
    found = []
    for path in changed:
        if not {base.modes.get(path), head.modes.get(path)} & {"120000", "160000"}:
            if is_document(path) or is_product(base, head, plugins, path):
                continue
            if TEST_FILE.fullmatch(path) and not (path in base.blobs and is_imported(base, path)):
                trouble = run_trouble(base, head, path) if path in head.blobs else []
                if trouble:
                    found.append(Loss(f"{path} can end or change the whole run: {', '.join(trouble)}"))
                else:
                    print(f"JUDGE {path} {'changes, a test file' if path in base.blobs else 'is a new test file'}")
                continue
            why = only_gains(base, head, path)
            if why is not None:
                if why:
                    found.append(Loss(f"{path}, which judges, changes: {why}"))
                else:
                    print(f"JUDGE {path} only gains rows")
                continue
        if posixpath.basename(path) == "pyproject.toml" and pytest_section(base, path) != pytest_section(head, path):
            found.append(Loss(f"{path}: the pytest configuration changes", pytest_section(base, path), pytest_section(head, path)))
        else:
            found += explain(base, head, path) or [Loss(f"{path}, which judges, changes")]
    return found


# -- the lists --------------------------------------------------------------------------------------------------------------------

def repo_rows(path: Path, repo: str) -> list[list[str]]:
    """The rows of lists.txt for this repository (`*` is every one)."""
    rows = [line.split() for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    return [row[1:] for row in rows if row[0] in ("*", repo)]


def atoms(value, path: str = ""):
    """(where, value) of every entry of a list and of every value of a table."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from atoms(inner, f"{path}/{key}")
    elif isinstance(value, (list, set, frozenset, tuple)):
        for inner in value:
            yield path, canonical(inner)
    else:
        yield path, canonical(value)


def constants(text: str, names: list[str]) -> dict:
    """The named module constants of a Python file, read without running it."""
    found = {}
    for node in ast.parse(text).body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        for target in targets:
            if isinstance(target, ast.Name) and target.id in names and node.value is not None:
                value = node.value
                if isinstance(value, ast.Call) and getattr(value.func, "id", "") in ("frozenset", "set", "dict", "tuple") \
                        and len(value.args) == 1 and not value.keywords:
                    value = value.args[0]
                try:
                    found[target.id] = ast.literal_eval(value)
                except ValueError:
                    found[target.id] = ast.dump(value)
    return found


def entries(path: str, text: str, mode: str) -> collections.Counter:
    """What a list excuses, as a multiset of entries."""
    if not text.strip():
        return collections.Counter()
    try:
        if mode.startswith("py:"):
            return collections.Counter(atoms(constants(text, mode[3:].split(","))))
        value = json.loads(text)
        if mode.startswith("new@"):
            value = {mode[4:]: value.get(mode[4:], [])}
        if mode.startswith("field:"):
            field = mode[6:]
            rows = value if isinstance(value, list) else next((v for v in value.values() if isinstance(v, list)), [])
            return collections.Counter((str(row.get("id")), canonical(row[field])) for row in rows
                                       if isinstance(row, dict) and row.get(field))
        return collections.Counter(atoms(value))
    except (ValueError, SyntaxError, AttributeError) as error:
        raise CannotJudge(f"{path} cannot be read: {error}") from None


def holds(old, new, grows: dict[str, str]) -> bool:
    """Whether a row of a registry still asks what it asked. `grows` says which of its fields may change, and how."""
    if not (isinstance(old, dict) and isinstance(new, dict)):
        return canonical(old) == canonical(new)
    for key in {*old, *new}:
        was, now = old.get(key), new.get(key)
        if (key in old) == (key in new) and canonical(was) == canonical(now):
            continue
        how = grows.get(key)
        if how == "*":
            continue
        if how == "+" and isinstance(was, list) and isinstance(now, list):
            if not collections.Counter(map(canonical, was)) - collections.Counter(map(canonical, now)):
                continue
        if how == "+" and type(was) is int and type(now) is int and now > was:
            continue
        return False
    return True


def lost_rows(path: str, before: str, after: str, mode: str) -> list[tuple[str, str]]:
    """The rows of a registry that are gone or ask for less: `rows[@<key>][:<field>+|*,...]`."""
    head, _, words = mode.partition(":")
    key = head.partition("@")[2]
    grows = {word[:-1]: word[-1] for word in words.split(",") if word}
    try:
        old, new = (json.loads(text) if text.strip() else [] for text in (before, after))
        if key:
            old, new = ((value or {}).get(key, []) if value else [] for value in (old, new))
        old, new = (value if isinstance(value, list) else [{name: inner} for name, inner in value.items()]
                    for value in (old, new))
    except (ValueError, AttributeError) as error:
        raise CannotJudge(f"{path} cannot be read: {error}") from None
    free = collections.Counter(map(canonical, new))
    left = []
    for row in old:
        if free[canonical(row)]:
            free[canonical(row)] -= 1
        else:
            left.append(row)
    others = [json.loads(text) for text in free.elements()]
    found = []
    for row in left:
        kept = next((i for i, other in enumerate(others) if holds(row, other, grows)), None)
        if kept is None:
            found.append((key, canonical(row)))
        else:
            others.pop(kept)
    return found


def room(path: str, before: str, after: str, mode: str) -> list[tuple[str, str]]:
    """The numbers of a judge that give it more room: `<key>+` goes up, `<key>-` goes down, `<key>~<n>` moves away from n,
    or one of these that goes. A number that is new takes nothing from what was proved."""
    bounds = {re.sub(r"[+-]$|~.*$", "", word): word for word in mode[7:].split(",")}
    try:
        old, new = dict(atoms(json.loads(before or "{}"))), dict(atoms(json.loads(after or "{}")))
        found = []
        for where, value in sorted(old.items()):
            word = bounds.get(where.rsplit("/", 1)[-1])
            if word is None or new.get(where) == value:
                continue
            if where in new:
                was, now = float(value), float(new[where])
                if "~" in word:
                    centre = float(word.split("~")[1])
                    wider = abs(now - centre) > abs(was - centre)
                else:
                    wider = now > was if word.endswith("+") else now < was
                if not wider:
                    continue
            found.append((where, f"{value} -> {new.get(where, 'gone')}"))
        return found
    except (ValueError, TypeError) as error:
        raise CannotJudge(f"{path} cannot be read: {error}") from None


def gains(path: str, before: str, after: str, mode: str) -> list[tuple[str, str]]:
    """(where, what) of everything a list takes from the verdict now and did not before."""
    if mode.startswith("bounds:"):
        return room(path, before, after, mode)
    if mode.startswith("rows"):
        return lost_rows(path, before, after, mode)
    return sorted((entries(path, after, mode) - entries(path, before, mode)).elements())


def list_losses(base: Tree, head: Tree, repo: str) -> list[Loss]:
    found = []
    for path, *rest in repo_rows(LISTS_FILE, repo):
        mode = rest[0] if rest else "new"
        if base.blobs.get(path) == head.blobs.get(path):
            continue
        said = "loses a row, or a row of it asks for less" if mode.startswith("rows") else "gains an entry that excuses"
        for _, value in sorted(set(gains(path, base.text(path) or "", head.text(path) or "", mode))):
            short = value if len(value) <= 160 else value[:157] + "..."
            found.append(Loss(f"{path} {said}: {short}"))
    return found


# -- the tests ----------------------------------------------------------------------------------------------------------------------

def test_losses(root, base_rev: str, head_rev: str, scripts: Path | None) -> list[Loss]:
    """What the core's checker of weakened tests says."""
    if scripts is None:
        return []
    base, head = Tree(root, base_rev), Tree(root, head_rev)
    sys.path.insert(0, str(scripts))
    try:
        import ci_tests_not_weakened as checker
        lines = checker.judge(str(root), base_rev, head_rev, [])
    except Exception as error:  # whatever it cannot read, the change is not judged
        raise CannotJudge(f"the checker of weakened tests could not judge: {error}") from None
    finally:
        sys.path.pop(0)
    found = []
    for line in lines:
        named = [path for path in {*base.blobs, *head.blobs} if path.startswith("tests/") and re.search(rf"{re.escape(path)}(?![\w/])", line)]
        diff = git(root, "diff", "-U0", base_rev, head_rev, "--", *(named or ["tests"]))
        rows = [row for row in diff.splitlines() if row[:1] in "+-" and row[:3] not in ("+++", "---")]
        found.append(Loss(f"a test that exists is weakened: {line}", "\n".join(row[1:] for row in rows if row[0] == "-"),
                          "\n".join(row[1:] for row in rows if row[0] == "+")))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True, help="a checkout of the change with its history")
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--scripts", help="the scripts of `main` of oss-invisible/core")
    args = parser.parse_args(argv)
    try:
        base, head = Tree(args.root, args.base), Tree(args.root, args.head)
        found = judge_losses(base, head)
        found += test_losses(args.root, args.base, args.head, Path(args.scripts) if args.scripts else None)
        found += list_losses(base, head, args.repo)
    except CannotJudge as error:
        print(f"::error::the guard could not judge this change: {error}")
        return 2
    if not found:
        print("verdict: nothing is lost")
        return 0
    print(f"verdict: {len(found)} thing(s) that prove this repository are taken away by this change")
    for loss in found:
        print(f"::error::{loss.what}")
        for line in [line for line in loss.shown() if line[2:].strip()][:8]:
            print(f"    {line}")
    return 1


if __name__ == "__main__":
    sys.exit(main())

"""The organization's guard: what a change may not take away from the verdict (.github/workflows/guard.yml).

    python verdict.py --root change --base <commit> --head HEAD --repo <owner/name> --scripts core/scripts

The base and the change are read from git objects, and nothing of the change is run. Green, or red with each thing lost in one line.
The rule goes by the place of a change, not by what the change does there: nothing is read to guess what a line means.

1. A file that judges does not change, appear or go. They are named from the base:
   - everything under `.github`, so every step of every job, `gate` and what it needs included;
   - the scripts a job behind `gate` or its local actions name, what those import, and the local actions themselves. A file of `src`
     that a job only names is the product, not a judge;
   - every `conftest.py`, the configuration files of pytest and its part of `pyproject.toml`, the modules Python or pytest load on
     their own (`sitecustomize.py`, `pytest.py`, a new module beside a judge with the name of one it may import), the Python files of
     the root, `.gitattributes`, `.gitmodules`, links, `src/invisible_core/testing`, `tests/pinned`, and the files of judges.txt.
   One change of a workflow takes nothing: the body of a `gate` gains statements that can only print or fail, and nothing else differs.
2. A registry keeps every row it has (lists.txt, mode `rows`): a row may be added.
3. A list that excuses something gains no entry (lists.txt).
4. No test that exists is gone, skipped or left with fewer assertions or cases (scripts/ci_tests_not_weakened.py of `main` of this
   repository), which also names, in a `JUDGE` line each, the existing tests the change touches for who reads the diff.

What this does not do: the code a change puts under judgment runs in the same process as the tests, so these rules do not stop code
written to deceive them. A reader of the diff does.
"""
from __future__ import annotations

import argparse
import ast
import collections
import json
import posixpath
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
JUDGES_FILE = HERE / "judges.txt"
LISTS_FILE = HERE / "lists.txt"

#: Folders whose every file judges.
JUDGING_TREES = (".github/", "src/invisible_core/testing/", "tests/pinned/")
#: File names that judge wherever they are: what pytest reads for itself, and what Python or git do on their own.
JUDGING_NAMES = frozenset(("conftest.py", "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "tox.ini", "setup.cfg",
                           "sitecustomize.py", "usercustomize.py", "pytest.py", "_pytest.py", "pluggy.py", ".gitattributes",
                           ".gitmodules"))
TEST_RUNNER = frozenset(("pytest", "_pytest", "pluggy"))
#: A file or a module a job names.
FILE_NAME = re.compile(r"[\w./-]+\.(?:py|sh|mjs|js|ps1|cmd|bat)\b")
MODULE_NAME = re.compile(r"(?:\s-m\s+|\b(?=(?:scripts|tools)\.))([A-Za-z_]\w*(?:\.\w+)*)")
TEST_FILE = re.compile(r"(?:^|.*/)tests/(?:.*/)?(?:test_[^/]*|[^/]*_test)\.py")
#: Characters that end a line for one YAML reader and not for another.
ODD = re.compile("[\x85\u2028\u2029\ufeff\r]")
#: The statements the body of `gate` may gain: each one can only print or fail. `V` stands for a value the change cannot write.
EXPRESSION = re.compile(r"\$\{\{.*?\}\}", re.S)
RESULT_OF = re.compile(r"\$\{\{\s*needs\.[\w-]+\.result\s*\}\}")
TEXT = r'"[^"`$\\]*"'
COMPARE = rf"(?:\[ {TEXT} !?= {TEXT} \]|test {TEXT} !?= {TEXT})"
SIMPLE = re.compile(rf"echo {TEXT}(?:; exit [1-9])?|exit [1-9]|{COMPARE}")
OPENING = re.compile(rf"if {COMPARE}(?: (?:&&|\|\|) {COMPARE})*; then")
#: A list or a negation: errors do not stop the script there, so its status is the answer of a step it ends.
NOT_THE_LAST_WORD = re.compile(r"&&|\|\||(?:^|;|\bthen|\belse|\bdo)\s*! ")
#: The test of an `if`, whose lists do not answer for the step.
CONDITION = re.compile(r"^(?:el)?if\b(?:.*?;\s*then\b|.*)")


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
    done = subprocess.run(["git", "-C", str(root), "-c", "core.quotepath=off", *args], capture_output=True)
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
        self._text: dict[str, str] = {}

    def entry(self, path: str) -> tuple[str | None, str | None]:
        return self.modes.get(path), self.blobs.get(path)

    def text(self, path: str) -> str | None:
        oid = self.blobs.get(path)
        if oid is None or self.modes[path] == "160000":
            return None
        if oid not in self._text:
            self._text[oid] = git(self.root, "cat-file", "-p", oid, binary=True).decode("utf-8", "replace").replace("\r\n", "\n")
        return self._text[oid]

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


def action_file(tree: Tree, uses: str) -> str | None:
    folder = posixpath.normpath(uses[2:])
    return next((path for path in (f"{folder}/action.yml", f"{folder}/action.yaml") if path in tree.blobs), None)


def local_actions(tree: Tree, steps: list[dict]) -> set[str]:
    """The folders of the local actions these steps run, and of the ones those run."""
    found: set[str] = set()
    todo = list(steps)
    while todo:
        uses = str(todo.pop().get("uses") or "")
        if uses.startswith("./") and posixpath.normpath(uses[2:]) not in found:
            path = action_file(tree, uses)
            if path:
                found.add(posixpath.normpath(uses[2:]))
                todo += [step for step in (tree.yaml(path).get("runs") or {}).get("steps") or [] if isinstance(step, dict)]
    return found


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def strings(value):
    """Every string of a piece of YAML, keys and values."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield from strings(key)
            yield from strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from strings(inner)
    elif isinstance(value, str):
        yield value


def code_lines(text) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip() and not line.strip().startswith("#")]


# -- which files judge ------------------------------------------------------------------------------------------------------------

def named_in(text: str) -> set[str]:
    """The files a piece of text names, as paths."""
    found = set(FILE_NAME.findall(text))
    found |= {name.replace(".", "/") + ".py" for name in MODULE_NAME.findall(text)}
    clean = set()
    for name in found:
        name = posixpath.normpath(name)
        while name.startswith(("../", "/")):
            name = name.split("/", 1)[1]
        clean.add(name)
    return clean


def of_the_product(path: str) -> bool:
    """A file a job may name without it being a judge: the product, and a test (the checker of the tests judges those)."""
    return path.startswith("src/") or TEST_FILE.fullmatch(path) is not None


def imports_of(tree: Tree, path: str) -> tuple[set[str], set[str]]:
    """(the files of the repository a script imports or names, the first names of what it imports)."""
    text = tree.text(path) or ""
    folder = posixpath.dirname(path)
    files: set[str] = set()
    names: set[str] = set()
    if not path.endswith(".py"):
        return {other for name in named_in(text) for other in (name, posixpath.join(folder, name)) if other in tree.blobs}, names
    try:
        module = ast.parse(text)
    except (SyntaxError, ValueError):
        return files, names
    wanted: list[tuple[str, int]] = []
    for node in ast.walk(module):
        if isinstance(node, ast.Import):
            wanted += [(alias.name, 0) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            prefix = f"{node.module}." if node.module else ""
            wanted += [(node.module or "", node.level), *((prefix + alias.name, node.level) for alias in node.names)]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.endswith(".py"):
            files |= {other for other in (posixpath.join(folder, node.value), node.value) if other in tree.blobs}
    for name, level in wanted:
        if not name:
            continue
        if not level:
            names.add(name.split(".")[0])
        up = folder
        for _ in range(max(level - 1, 0)):
            up = posixpath.dirname(up)
        for start in (up,) if level else (folder, "scripts", ""):
            stem = posixpath.join(start, *name.split("."))
            files |= {other for other in (f"{stem}.py", f"{stem}/__init__.py") if other in tree.blobs}
    return files, names


def judging_scripts(base: Tree) -> tuple[set[str], set[str], set[str]]:
    """(the scripts the jobs behind `gate` name and what those import, the folders of their local actions, the names they import)."""
    workflows = base.workflows()
    texts: list[str] = []
    steps: list[dict] = []
    for file, name in behind_gate(workflows):
        job = jobs_of(workflows[file])[name]
        texts += [*strings(job), *strings(workflows[file].get("env"))]
        steps += steps_of(job)
    folders = local_actions(base, steps)
    for folder in folders:
        texts += strings(base.yaml(action_file(base, f"./{folder}")).get("runs"))
    names_named = {name for text in texts for name in named_in(text)}
    todo = [path for path in base.blobs for name in names_named
            if path == name or path.endswith(f"/{name}") or name.endswith(f"/{path}")]
    scripts: set[str] = set()
    imported: set[str] = set()
    while todo:
        path = todo.pop()
        if path in scripts or of_the_product(path):
            continue
        scripts.add(path)
        files, names = imports_of(base, path)
        imported |= names
        todo += files
    return scripts, folders, imported


def new_shadows(base: Tree, head: Tree, scripts: set[str], imported: set[str], path: str) -> bool:
    """A module a change puts beside a judge, or in `src`, that Python would load in place of one of its own."""
    own = {part for other in base.blobs for part in other[:-3].split("/") if other.endswith(".py")}
    for folder in {"", "src", *(posixpath.dirname(script) for script in scripts)}:
        prefix = f"{folder}/" if folder else ""
        if not path.startswith(prefix):
            continue
        top, _, rest = path[len(prefix):].partition("/")
        if rest and f"{prefix}{top}/__init__.py" not in head.blobs:
            continue
        name = top if rest else top.rsplit(".", 1)[0] if top.endswith((".py", ".pyc", ".pyd", ".so")) else ""
        if name in sys.stdlib_module_names or name in TEST_RUNNER:
            return True
        if folder != "src" and name in imported - own:
            return True
    return False


def glob(pattern: str) -> re.Pattern:
    """`*` stays inside one folder, `**` does not."""
    parts = re.split(r"(\*\*|\*)", pattern)
    return re.compile("".join(".*" if part == "**" else "[^/]*" if part == "*" else re.escape(part) for part in parts))


def repo_rows(path: Path, repo: str) -> list[list[str]]:
    """The rows of judges.txt or lists.txt for this repository (`*` is every one)."""
    rows = [line.split() for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    return [row[1:] for row in rows if row[0] in ("*", repo)]


def in_a_judging_place(path: str) -> bool:
    low = path.casefold()
    *folders, name = low.split("/")
    return (low.startswith(JUDGING_TREES) or name in JUDGING_NAMES or bool(TEST_RUNNER & set(folders))
            or (not folders and name.endswith(".py")))


def pytest_section(tree: Tree, path: str) -> str:
    """What of a pyproject.toml pytest reads."""
    text = tree.text(path)
    if text is None:
        return ""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise CannotJudge(f"{path} cannot be read: {error}") from None
    found = [data.get("tool", {}).get("pytest"), data.get("project", {}).get("entry-points", {}).get("pytest11")]
    return "" if found == [None, None] else canonical(found)


# -- what of the body of `gate` may grow ------------------------------------------------------------------------------------------

def statements(lines) -> list[tuple[str, ...]] | None:
    """The lines of a script as its top statements, a block being one; None where its blocks do not close."""
    found: list[tuple[str, ...]] = []
    block: list[str] = []
    depth = 0
    for line in lines:
        block.append(line)
        if re.match(r"(?:if|for|while|until|case)\b", line) and not re.search(r";\s*(?:fi|done|esac)$", line):
            depth += 1
        elif re.match(r"(?:fi|done|esac)\b", line):
            depth -= 1
        if depth < 0:
            return None
        if not depth:
            found.append(tuple(block))
            block = []
    return None if block else found


def only_fails(statement: tuple[str, ...], known: set[str]) -> bool:
    """Whether a statement can print or fail and nothing else. `known` are the expressions the body already reads."""
    def value(match) -> str:
        return "V" if RESULT_OF.fullmatch(match[0]) or match[0] in known else "$"
    first = EXPRESSION.sub(value, statement[0])
    if len(statement) == 1:
        return SIMPLE.fullmatch(first) is not None
    inner = statements(statement[1:-1])
    return (OPENING.fullmatch(first) is not None and statement[-1] == "fi" and inner is not None
            and all(only_fails(each, known) for each in inner))


def only_adds_what_fails(old, new) -> bool:
    """Whether the body of `gate` is its own statements, all of them and in order, with others that can only print or fail."""
    lines = code_lines(old)
    theirs, mine = statements(lines), statements(code_lines(new))
    # a body read line by line: no string, here document or command that goes on to the next line, and errors stop it
    if theirs is None or mine is None or any(
            line.count('"') % 2 or line.count("'") % 2 or "<<" in line or line.startswith("set +")
            or line.endswith(("\\", "|", "&&", "{", "(")) for line in lines):
        return False
    known = set(EXPRESSION.findall(str(old)))
    # GitHub puts the value of an expression in the script before the shell reads it, in a comment too
    if any(not (RESULT_OF.fullmatch(found) or found in known) for found in EXPRESSION.findall(str(new))):
        return False
    # a last statement whose status is the answer of the step: what comes after it would answer instead
    answers = bool(theirs) and any(NOT_THE_LAST_WORD.search(CONDITION.sub("", line)) for line in theirs[-1])
    kept = 0
    for statement in mine:
        if kept < len(theirs) and statement == theirs[kept]:
            kept += 1
        elif not only_fails(statement, known) or (answers and kept == len(theirs)):
            return False
    return kept == len(theirs)


def only_gains_in_gate(base: Tree, head: Tree, path: str) -> bool:
    """Whether a workflow keeps every line it has, and what it gains is all inside the body of a `gate`, printing or failing."""
    if path not in base.blobs or path not in head.blobs or base.modes[path] != head.modes[path]:
        return False
    before, after = base.text(path), head.text(path)
    if ODD.search(before) or ODD.search(after):
        return False
    rest = iter(after.split("\n"))
    if not all(line in rest for line in before.split("\n")):
        return False
    try:
        old, new = (yaml.load(text, Loader=yaml.BaseLoader) for text in (before, after))
    except yaml.YAMLError:
        return False
    gained = 0
    for name, job in jobs_of(old).items():
        if is_gate(name, job):
            for was, now in zip(steps_of(job), steps_of(jobs_of(new).get(name, {}))):
                if "run" in was and "run" in now and only_adds_what_fails(was["run"], now["run"]):
                    gained += now["run"].count("\n") - was["run"].count("\n")
                    now["run"] = was["run"]
    # every line the file gains is a line of such a body: nothing else was written in it, a comment neither
    return old == new and after.count("\n") - before.count("\n") == gained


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


def judge_losses(base: Tree, head: Tree, repo: str) -> list[Loss]:
    changed = sorted(path for path in {*base.blobs, *head.blobs} if base.entry(path) != head.entry(path))
    patterns = [glob(row[0]) for row in repo_rows(JUDGES_FILE, repo)]
    scripts, folders, imported = judging_scripts(base)
    found = []
    for path in changed:
        link = {base.modes.get(path), head.modes.get(path)} & {"120000", "160000"}
        if (link or in_a_judging_place(path) or path in scripts or any(path.startswith(f"{folder}/") for folder in folders)
                or any(pattern.fullmatch(path) for pattern in patterns)
                or new_shadows(base, head, scripts, imported, path)):
            if is_workflow(path) and only_gains_in_gate(base, head, path):
                continue
            found += explain(base, head, path) or [Loss(f"{path}, which judges, changes")]
        elif posixpath.basename(path) == "pyproject.toml" and pytest_section(base, path) != pytest_section(head, path):
            found.append(Loss(f"{path}: the pytest configuration changes", pytest_section(base, path), pytest_section(head, path)))
    return found


# -- the lists --------------------------------------------------------------------------------------------------------------------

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
        found = judge_losses(base, head, args.repo)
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

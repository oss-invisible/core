r"""Every test file is in a suite of a round (rule T34).

RULE T34 (`.claude/rules/test.md`): "every test file is in a suite of a round" - a test that no round runs is deleted.

A test file that no workflow runs is a test that checks nothing: it is green on the machine of whoever wrote it and silent on every push. This repo
has no list of suites; its rounds ARE its workflows, so the set of test files the rounds collect is DERIVED here from the workflow files
themselves (parsed YAML, `jobs.*.steps[*].run`): every `pytest` command of a step that runs in the repository's root gives

  * its paths (none: the whole repository, as pytest collects it), minus its `--ignore`, `--ignore-glob` and a `--deselect` that names a
    whole file;
  * its marker expression: the last `-m` of `addopts` (pyproject.toml) and of the command, where `-o addopts=...` replaces the pyproject's.

A file is in a round when some command covers its path and its marker expression selects at least one of its tests, read from the code of the
file (decorators, `pytestmark`, in a class too; never from a comment). The default `-m 'not slow and not e2e'` is why an `e2e` file that no
command names is out: the default selection deselects every test of it. `-k` and a `pytest.param(..., marks=...)` only narrow a selection and
are not read, so a file that a `-k` reduces to nothing is not found here. A command of a step that works in another directory (the wrapper's
checkout) runs that tree's tests, not this one's.

A file no round runs is deleted. The exceptions are in `ci/unrun-tests.json` (rows `{"file", "why"}`) and the list may only SHRINK: the check
reads main's copy (`git show origin/main:ci/unrun-tests.json`), is red on a row that main lacks, and on a row whose file is gone or is run
now ("remove the row"). Where main's copy cannot be read (a shallow clone, or the first change that creates the list) there is nothing to
compare with and the list is accepted as it is.
"""
from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
LIST = "ci/unrun-tests.json"
RULE = 'Rule T34: "every test file is in a suite of a round" (.claude/rules/test.md)'
#: pytest's own defaults: what it collects (`python_files`) and where it does not look (`norecursedirs`).
TEST_FILE = ("test_*.py", "*_test.py")
SKIP_DIRS = (".*", "build", "dist", "venv", "node_modules", "__pycache__", "*.egg", "*.egg-info", "_darcs", "CVS", "{arch}")
#: Options of pytest that take a value in the next token (the value is not a path).
VALUE_OPTIONS = {"-m", "-k", "-o", "-p", "-c", "-n", "-W", "--ignore", "--ignore-glob", "--deselect", "--junitxml", "--junit-xml",
                 "--rootdir", "--maxfail", "--timeout", "--durations", "--tb", "--confcutdir", "--basetemp", "--override-ini",
                 "--cache-dir", "--import-mode", "--log-level", "--color", "--capture", "--junit-prefix", "--reruns"}
HERE_ROOT = {None, "", ".", "./"}


@dataclass
class Command:
    """One `pytest` command of a workflow step, as far as it says what it collects."""
    workflow: str
    job: str
    line: int
    paths: list = field(default_factory=list)       # positional paths, as written (one that does not exist covers nothing)
    unresolved: bool = False                        # a path the shell computes (`$ARGS`): not readable here
    ignores: list = field(default_factory=list)
    ignore_globs: list = field(default_factory=list)
    mark: str | None = None
    where: str = ""

    def covers(self, rel: str) -> bool:
        """Does the command's selection of PATHS (not markers) reach this file."""
        if self.unresolved and not self.paths:
            return False
        if any(_under(rel, i) for i in self.ignores) or any(fnmatch.fnmatch(rel, g) for g in self.ignore_globs):
            return False
        return (not self.paths and not self.unresolved) or any(_under(rel, p) for p in self.paths)


def _under(rel: str, base: str) -> bool:
    base = base.strip("/")
    return base in ("", ".") or rel == base or rel.startswith(base + "/")


def _tokens(line: str) -> list[str]:
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = "#"
    try:
        return list(lex)
    except ValueError:
        return line.split()


def _is_punct(token: str) -> bool:
    return bool(token) and all(c in "();<>|&" for c in token)


def parse_command(tokens: list[str], addopts: list[str]) -> dict | None:
    """The arguments after `pytest` in one tokenised line, folded with the pyproject's addopts; None when the line is no pytest command."""
    at = next((i for i, t in enumerate(tokens) if t == "pytest" and (i == 0 or tokens[i - 1] == "-m" or tokens[i - 1] == "(")), None)
    if at is None:
        return None
    args = []
    for t in tokens[at + 1:]:
        if _is_punct(t):
            break
        args.append(t)
    # `-o addopts=...` replaces the pyproject's addopts before anything is read.
    for i, a in enumerate(args):
        if a == "-o" and i + 1 < len(args) and args[i + 1].startswith("addopts="):
            addopts = shlex.split(args[i + 1].split("=", 1)[1])
        elif a.startswith("-oaddopts="):
            addopts = shlex.split(a.split("=", 1)[1])
    out = {"paths": [], "unresolved": False, "ignores": [], "ignore_globs": [], "mark": None}
    seq = addopts + args
    i = 0
    while i < len(seq):
        a = seq[i]
        name, eq, inline = a.partition("=") if a.startswith("--") else (a, "", "")
        value = inline if eq else None
        if a in VALUE_OPTIONS or (eq and name in VALUE_OPTIONS):
            if value is None:
                i += 1
                value = seq[i] if i < len(seq) else ""
            if name == "-m":
                out["mark"] = value
            elif name == "--ignore":
                out["ignores"].append(value)
            elif name == "--ignore-glob":
                out["ignore_globs"].append(value)
            elif name == "--deselect" and "::" not in value:
                out["ignores"].append(value)
        elif a.startswith("-m") and len(a) > 2 and not a.startswith("--"):
            out["mark"] = a[2:]
        elif a.startswith("-"):
            pass
        elif "$" in a or "{{" in a:
            out["unresolved"] = True
        else:
            if not a.isdigit():                          # the `2` of a `2>&1` is a file descriptor, not a path
                out["paths"].append(a.split("::", 1)[0].removeprefix("./"))
        i += 1
    return out


def addopts_of(root: Path) -> list[str]:
    import tomllib
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        return []
    ini = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {}).get("pytest", {}).get("ini_options", {})
    return shlex.split(ini.get("addopts", "") or "")


def _run_nodes(text: str) -> dict:
    """{(job, step index): (line of the first line of the `run` text, 1-based, how its text is written)} from the YAML's own marks."""
    out = {}
    jobs = next((v for k, v in (yaml.compose(text) or yaml.MappingNode("", "", [])).value if k.value == "jobs"), None)
    for key, job in (jobs.value if jobs is not None else []):
        steps = next((v for k, v in job.value if k.value == "steps"), None)
        for n, step in enumerate(steps.value if steps is not None else []):
            run = next((v for k, v in step.value if k.value == "run"), None)
            if run is not None:
                block = run.style in ("|", ">")
                out[(key.value, n)] = (run.start_mark.line + (2 if block else 1), block)
    return out


def commands(root: Path) -> list[Command]:
    """Every pytest command that a step of a workflow runs in the root of the repository."""
    found = []
    addopts = addopts_of(root)
    for wf in sorted((root / ".github" / "workflows").glob("*.yml")):
        text = wf.read_text(encoding="utf-8")
        spec = yaml.safe_load(text) or {}
        marks = _run_nodes(text)
        for job_id, job in (spec.get("jobs") or {}).items():
            job_dir = ((job.get("defaults") or {}).get("run") or {}).get("working-directory")
            for n, step in enumerate(job.get("steps") or []):
                run = step.get("run")
                if not run or step.get("working-directory", job_dir) not in HERE_ROOT:
                    continue
                first_line = marks[(job_id, n)][0]
                physical = run.splitlines()
                at = 0
                while at < len(physical):
                    end = at
                    while physical[end].rstrip().endswith("\\") and end + 1 < len(physical):
                        end += 1
                    logical = " ".join(p.rstrip().removesuffix("\\") for p in physical[at:end + 1])
                    parsed = parse_command(_tokens(logical), addopts)
                    if parsed is not None:
                        line = first_line + at + next(k for k, p in enumerate(physical[at:end + 1]) if "pytest" in p)
                        found.append(Command(wf.name, job_id, line, where=f".github/workflows/{wf.name}:{line}", **parsed))
                    at = end + 1
    return found


def files_of_tests(root: Path) -> list[str]:
    """Every file pytest would take for a test, by its default `python_files`, as a posix path from the root."""
    out = []
    for here, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not any(fnmatch.fnmatch(d, p) for p in SKIP_DIRS))
        for name in sorted(files):
            if any(fnmatch.fnmatch(name, p) for p in TEST_FILE):
                out.append(Path(here, name).relative_to(root).as_posix())
    return sorted(out)


def _mark_names(node: ast.AST) -> set[str]:
    """The names of the `pytest.mark.<name>` in a decorator list, or in the value of a `pytestmark`."""
    names = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Attribute) and sub.value.attr == "mark":
            names.add(sub.attr)
    return names


def cases_of(path: Path) -> list[tuple[int, set[str]]]:
    """(line, markers) of every test of a file: the markers of its module, of its class and of the function itself."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    def own(body) -> set[str]:
        names = set()
        for stmt in body:
            if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in stmt.targets):
                names |= _mark_names(stmt.value)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == "pytestmark" and stmt.value:
                names |= _mark_names(stmt.value)
        return names

    out = []
    module = own(tree.body)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            out.append((node.lineno, module | {n for d in node.decorator_list for n in _mark_names(d)}))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            klass = module | own(node.body) | {n for d in node.decorator_list for n in _mark_names(d)}
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test"):
                    out.append((sub.lineno, klass | {n for d in sub.decorator_list for n in _mark_names(d)}))
    return out


def selects(expression: str | None, markers: set[str]) -> bool:
    """Does a `-m` expression (names, and, or, not, parentheses) select a test that carries these markers."""
    if not expression or not expression.strip():
        return True
    if re.search(r"[^\w\s().]", expression):
        raise AssertionError(f"a -m expression this check does not read: {expression!r}")

    def word(m: re.Match) -> str:
        return m.group(0) if m.group(0) in ("and", "or", "not") else repr(m.group(0) in markers)

    return bool(eval(re.sub(r"[A-Za-z_][\w.]*", word, expression), {"__builtins__": {}}))   # only names, and/or/not and parentheses remain


def unrun(root: Path) -> dict[str, str]:
    """{file: why no round runs it} for every test file of the tree that no pytest command of the workflows selects."""
    cmds = commands(root)
    out = {}
    for rel in files_of_tests(root):
        tests = cases_of(root / rel)
        reaching = [c for c in cmds if c.covers(rel)]
        if any(not tests or any(selects(c.mark, m) for _, m in tests) for c in reaching):
            continue
        line = tests[0][0] if tests else 1
        if not reaching:
            why = "no pytest command of a workflow covers its path"
        else:
            marks = sorted({m for _, ms in tests for m in ms})
            why = (f"{len(reaching)} pytest command(s) reach its path ({reaching[0].where} first) but none selects one of its {len(tests)} "
                   f"test(s) (markers {marks}; the expressions are {sorted({c.mark or '(none)' for c in reaching})})")
        out[f"{rel}:{line}"] = why
    return out


def main_rows(root: Path) -> list | None:
    """The rows of the list as origin/main has them; None when main's copy cannot be read (shallow clone, no remote, no list there yet)."""
    try:
        shown = subprocess.run(["git", "-C", str(root), "show", f"origin/main:{LIST}"], capture_output=True, text=True, timeout=30)
        return json.loads(shown.stdout) if shown.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def problems(root: Path, rows, main) -> list[str]:
    """One line (WHERE, WHAT, FIX, RULE) per problem of the tree against its list of exceptions `rows` and main's `main` (None: no copy)."""
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return [f"{LIST}:1: the list is not a JSON array of rows. Fix: write it as [{{\"file\": ..., \"why\": ...}}]. {RULE}"]
    out = []
    unrun_now = unrun(root)
    by_file = {k.rsplit(":", 1)[0]: (k, v) for k, v in unrun_now.items()}
    listed = {}
    for n, row in enumerate(rows, 1):
        file, why = row.get("file"), row.get("why")
        if not isinstance(file, str) or not file:
            out.append(f"{LIST}: row {n} has no \"file\". Fix: name the test file the row excuses. {RULE}")
            continue
        if not isinstance(why, str) or not why.strip():
            out.append(f"{LIST}: row {n} ({file}) has no \"why\". Fix: say why no round runs it, or delete the file. {RULE}")
        if file in listed:
            out.append(f"{LIST}: row {n} repeats {file}. Fix: one row per file. {RULE}")
        listed[file] = row
        if main is not None and file not in {r.get("file") for r in main if isinstance(r, dict)}:
            out.append(f"{LIST}: the row of {file} is not in origin/main's copy. Fix: the list only shrinks; delete the file or run it in a round "
                       f"(name it in a pytest command of a workflow). {RULE}")
        if not (root / file).is_file():
            out.append(f"{LIST}: the row of {file} names a file that no longer exists. Fix: remove the row. {RULE}")
        elif file not in by_file:
            out.append(f"{LIST}: the row of {file} excuses a file that a round runs now. Fix: remove the row. {RULE}")
    for file, (where, what) in by_file.items():
        if file not in listed:
            out.append(f"{where}: {what}. Fix: name the file in a pytest command of a round (a step of .github/workflows/*.yml, with `-m e2e` "
                       f"and its path for an e2e file), or delete the test; only a case that must stay, with its why, goes in {LIST}. {RULE}")
    return out


# --------------------------------------------------------------------------------------------------------------------------------------
# The check on this repository.


def test_every_test_file_is_in_a_suite_of_a_round():
    """Runs in ci.yml `tests` (`python -m pytest -q -rs`, ubuntu and windows) like every other test of this folder."""
    rows = json.loads((ROOT / LIST).read_text(encoding="utf-8"))
    assert problems(ROOT, rows, main_rows(ROOT)) == []


def test_the_default_selection_of_the_workflows_is_found_in_this_repository():
    """The derivation reads real commands: the suite step of `tests` is whole-repo, an e2e job names its file, and a wrapper-directory step is not one."""
    by_job = {(c.workflow, c.job): c for c in commands(ROOT)}
    suite = by_job[("ci.yml", "tests")]
    assert suite.paths == [] and suite.mark == "not slow and not e2e" and not suite.unresolved
    wheel = by_job[("ci.yml", "wheel-carries-the-tables")]
    assert wheel.paths == ["tests/test_the_wheel_carries_the_retail_tables_e2e.py"] and wheel.mark == "e2e"
    assert not any(c.workflow == "wrapper-unit-on-this-core.yml" for c in commands(ROOT))


# --------------------------------------------------------------------------------------------------------------------------------------
# The check on small trees: what it refuses, and what it lets through.

WORKFLOW = """\
name: ci
on: [push]
jobs:
  tests:
    runs-on: ubuntu-latest
    steps:
      - run: python -m pytest -q -rs
  e2e:
    runs-on: ubuntu-latest
    steps:
      - run: |
          python -m pytest tests/test_named_e2e.py -m e2e \\
            -o addopts="" -v
"""
PYPROJECT = "[tool.pytest.ini_options]\naddopts = \"-m 'not slow and not e2e'\"\n"
PLAIN = "def test_a():\n    pass\n"
E2E = "import pytest\n\npytestmark = pytest.mark.e2e\n\n\ndef test_a():\n    pass\n"


def _tree(tmp_path: Path, files: dict, workflow: str = WORKFLOW) -> Path:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(workflow, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    for rel, body in ({"tests/test_named_e2e.py": E2E, **files} if workflow == WORKFLOW else files).items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(body, encoding="utf-8")
    return tmp_path


def test_a_default_test_and_a_named_e2e_file_are_in_a_round(tmp_path):
    root = _tree(tmp_path, {"tests/test_plain.py": PLAIN, "tests/test_named_e2e.py": E2E, "scripts/tools/test_in_scripts.py": PLAIN,
                            "src/pkg/test_in_src.py": PLAIN})
    assert unrun(root) == {}
    assert problems(root, [], None) == []


def test_an_e2e_file_no_command_names_is_red_with_where_what_fix_and_rule(tmp_path):
    root = _tree(tmp_path, {"tests/test_plain.py": PLAIN, "tests/test_loose_e2e.py": E2E})
    [line] = problems(root, [], None)
    assert line.startswith("tests/test_loose_e2e.py:6: ") and "selects one of its 1 test(s)" in line
    assert "Fix: name the file in a pytest command of a round" in line and "Rule T34" in line and "every test file is in a suite of a round" in line


def test_a_test_the_markers_deselect_in_a_class_or_by_decorator_is_read_from_the_code(tmp_path):
    body = ("import pytest\n\n\n@pytest.mark.slow\nclass TestBuild:\n    def test_a(self):\n        pass\n\n\n"
            "@pytest.mark.e2e\ndef test_b():\n    pass\n")
    root = _tree(tmp_path, {"tests/test_all_deselected.py": body, "tests/test_one_left.py": body + "\n\ndef test_c():\n    pass\n"})
    assert list(unrun(root)) == ["tests/test_all_deselected.py:6"]


def test_a_comment_that_says_e2e_is_not_a_marker(tmp_path):
    root = _tree(tmp_path, {"tests/test_says_e2e.py": "# pytestmark = pytest.mark.e2e\n" + PLAIN})
    assert unrun(root) == {}


def test_a_file_in_a_directory_the_default_selection_ignores_is_red(tmp_path):
    wf = WORKFLOW.replace("-m pytest -q -rs", "-m pytest -q -rs --ignore=tests/slowdir")
    root = _tree(tmp_path, {"tests/slowdir/test_x.py": PLAIN, "tests/test_ok.py": PLAIN}, wf)
    assert list(unrun(root)) == ["tests/slowdir/test_x.py:1"]


def test_a_command_in_another_directory_runs_that_trees_tests_not_this_ones(tmp_path):
    wf = ("name: w\non: [push]\njobs:\n  unit:\n    runs-on: ubuntu-latest\n    steps:\n      - working-directory: wrapper\n"
          "        run: python -m pytest -q\n")
    root = _tree(tmp_path, {"tests/test_x.py": PLAIN}, wf)
    assert list(unrun(root)) == ["tests/test_x.py:1"]


def test_a_path_the_shell_computes_covers_nothing(tmp_path):
    wf = "name: w\non: [push]\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python -m pytest \"${ARGS[@]}\"\n"
    root = _tree(tmp_path, {"tests/test_x.py": PLAIN}, wf)
    assert list(unrun(root)) == ["tests/test_x.py:1"]


def test_a_command_on_windows_in_powershell_and_one_in_a_bash_array_are_read(tmp_path):
    wf = ("name: w\non: [push]\njobs:\n  j:\n    runs-on: windows-latest\n    steps:\n"
          "      - run: python -m pytest tests/test_a.py -m e2e -o addopts='' 2>&1 | Tee-Object -FilePath r.txt\n"
          "      - run: |\n          RUN=(python -m pytest tests/test_b.py -m e2e -o addopts=\"\" -v)\n          \"${RUN[@]}\" -k x\n")
    root = _tree(tmp_path, {"tests/test_a.py": E2E, "tests/test_b.py": E2E, "tests/test_c.py": E2E}, wf)
    assert list(unrun(root)) == ["tests/test_c.py:6"]


def test_a_marker_expression_is_read_with_and_or_not():
    assert selects("not slow and not e2e", set()) and not selects("not slow and not e2e", {"e2e"})
    assert selects("e2e", {"e2e", "wall_clock"}) and not selects("e2e", {"unit"})
    assert selects("(e2e or slow) and not linux_only", {"slow"}) and not selects("e2e or slow", {"unit"})


@pytest.mark.parametrize("rows, want", [
    ([{"file": "tests/test_loose_e2e.py", "why": "needs a Windows host that no job has"}], []),
    ([{"file": "tests/test_loose_e2e.py", "why": ""}], ["has no \"why\""]),
    ([{"file": "tests/test_loose_e2e.py"}], ["has no \"why\""]),
    ([{"file": "tests/test_loose_e2e.py", "why": "x"}, {"file": "tests/test_loose_e2e.py", "why": "y"}], ["repeats"]),
    ([{"file": "tests/test_gone.py", "why": "x"}, {"file": "tests/test_loose_e2e.py", "why": "x"}], ["no longer exists"]),
    ([{"file": "tests/test_plain.py", "why": "x"}, {"file": "tests/test_loose_e2e.py", "why": "x"}], ["a round runs now. Fix: remove the row"]),
    ({"file": "x"}, ["not a JSON array"]),
])
def test_the_list_of_exceptions_excuses_only_what_it_says_why_for(tmp_path, rows, want):
    root = _tree(tmp_path, {"tests/test_plain.py": PLAIN, "tests/test_loose_e2e.py": E2E})
    got = problems(root, rows, None)
    assert len(got) == len(want) and all(w in g for w, g in zip(want, got))


def test_a_row_that_main_does_not_have_is_red_and_one_it_has_is_not(tmp_path):
    root = _tree(tmp_path, {"tests/test_plain.py": PLAIN, "tests/test_loose_e2e.py": E2E})
    row = {"file": "tests/test_loose_e2e.py", "why": "needs a Windows host that no job has"}
    assert problems(root, [row], []) != [] and "not in origin/main's copy" in problems(root, [row], [])[0]
    assert problems(root, [row], [row]) == []
    assert problems(root, [row], None) == []          # no copy of main's to compare with: accepted


def test_main_copy_is_none_where_git_has_no_such_ref(tmp_path):
    assert main_rows(tmp_path) is None

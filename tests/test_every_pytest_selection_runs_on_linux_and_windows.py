r"""Every selection of product tests that a workflow runs, runs on Linux and on Windows, or says why not (rule T28).

RULE T28 (`.claude/rules/test.md`): "every product test runs on Linux and Windows, or carries why_os". The reference is Windows retail: a test
seen only on Linux says nothing about Windows, and a matrix that quietly loses one system keeps every job green.

The rounds of this repository are its workflows, so the selections are DERIVED from them (parsed YAML, `jobs.*.steps[*].run`): every `pytest`
command gives a SELECTION (the directory the step works in, its paths, its `--ignore`, its marker expression: the last `-m` of the pyproject's
`addopts` and of the command, where `-o addopts=...` replaces the pyproject's) and the SYSTEMS it runs on (the legs of its job: `runs-on` with the
matrix expanded, minus the legs a step's `if: matrix.<key> == <value>` leaves out). Commands with the same selection are one: the default
selection runs on Linux in one job and on Windows in its twin, and that is both. A selection whose commands together run on one system is red
unless every job of it has a row in `ci/pytest-os.json`: `{"workflow", "job", "os", "why_os"}`, `os` being the one system it runs on and `why_os`
why the other cannot (a test of a Linux-only mechanism, with the Windows twin that measures the same thing named). `-k` and a `pytest.param(...)`
only narrow a selection and are not read.

The list may only SHRINK: the check reads main's copy (`git show origin/main:ci/pytest-os.json`), is red on a row that main lacks when the
narrow selection of that row is one that main's workflows already run (the run would be narrowed; a selection that main does not run is a new
test, born with its why_os), and on a row that excuses nothing now ("remove the row"). Where main's copy cannot be read (a shallow clone,
or the change that creates the list) there is nothing to compare with and the list is accepted as it is. The tests inside a file that cannot run on a system (a `skipif`) are the business of the
skip judge (`scripts/ci_skips.py`), not of this check.
"""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

from test_ci_windows_temp_is_on_d import _legs, _runs_on

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
LIST = "ci/pytest-os.json"
RULE = 'Rule T28: "every product test runs on Linux and Windows, or carries why_os" (.claude/rules/test.md)'
SYSTEMS = ("linux", "windows")
VALUE_OPTIONS = {"-m", "-k", "-o", "-p", "-c", "-n", "-W", "--ignore", "--ignore-glob", "--deselect", "--junitxml", "--junit-xml",
                 "--rootdir", "--maxfail", "--timeout", "--durations", "--tb", "--confcutdir", "--basetemp", "--override-ini",
                 "--cache-dir", "--import-mode", "--log-level", "--color", "--capture", "--junit-prefix", "--reruns",
                 # pytest-xdist: the value is a number or a name, never a path (the parallel run of ci.yml: `-n 4 --dist loadfile --max-worker-restart 0`)
                 "--dist", "--max-worker-restart", "--numprocesses"}


def _tokens(line: str) -> list[str]:
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = "#"
    try:
        return list(lex)
    except ValueError:
        return line.split()


def selection_of(line: str, addopts: list[str], where: str) -> tuple | None:
    """What one tokenised line selects when it is a pytest command (None when it is not one): (directory, paths, ignores, marker expression)."""
    tokens = _tokens(line)
    at = next((i for i, t in enumerate(tokens) if t == "pytest" and (i == 0 or tokens[i - 1] in ("-m", "("))), None)
    if at is None:
        return None
    args = []
    for t in tokens[at + 1:]:
        if all(c in "();<>|&" for c in t):
            break
        args.append(t)
    for i, a in enumerate(args):
        if a == "-o" and i + 1 < len(args) and args[i + 1].startswith("addopts="):
            addopts = shlex.split(args[i + 1].split("=", 1)[1])
    paths, ignores, mark, seq, i = [], [], None, addopts + args, 0
    while i < len(seq):
        a = seq[i]
        name, eq, inline = a.partition("=") if a.startswith("--") else (a, "", "")
        if a in VALUE_OPTIONS or (eq and name in VALUE_OPTIONS):
            value = inline
            if not eq:
                i += 1
                value = seq[i] if i < len(seq) else ""
            mark = value if name == "-m" else mark
            if name in ("--ignore", "--ignore-glob"):
                ignores.append(value)
        elif a.startswith("-"):
            pass
        elif "$" in a or "{{" in a:
            paths.append("<computed>")
        elif not a.isdigit():                              # the `2` of a `2>&1` is a file descriptor
            paths.append(a.removeprefix("./"))
        i += 1
    return (where, tuple(sorted(paths)), tuple(sorted(ignores)), (mark or "").strip())


def _step_runs(leg: dict, condition) -> bool:
    """A step's `if` as far as it names the matrix: `matrix.<key> == <value>` atoms joined by `&&`; any other atom is taken as true."""
    for atom in str(condition or "true").split("&&"):
        m = re.fullmatch(r"\s*(matrix\.\w+)\s*==\s*(?:'([^']*)'|(\d+))\s*", atom)
        if m and str(leg.get(m.group(1))) != (m.group(2) if m.group(2) is not None else m.group(3)):
            return False
    return True


def _system(runner: str) -> str | None:
    runner = runner.lower()
    return "windows" if "windows" in runner else "linux" if ("ubuntu" in runner or "linux" in runner) else None


def invocations(root: Path) -> list[dict]:
    """One row per pytest command of a workflow: {job: "workflow:job", at: "path:line", selection, systems}."""
    import tomllib
    pyproject = root / "pyproject.toml"
    ini = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {}).get("pytest", {}).get("ini_options", {}) if pyproject.is_file() else {}
    addopts = shlex.split(ini.get("addopts", "") or "")
    out = []
    for wf in sorted((root / ".github" / "workflows").glob("*.yml")):
        text = wf.read_text(encoding="utf-8")
        spec = yaml.safe_load(text) or {}
        tree = yaml.compose(text)
        jobs_node = next((v for k, v in tree.value if k.value == "jobs"), None) if tree is not None else None
        nodes = {k.value: v for k, v in (jobs_node.value if jobs_node is not None else [])}
        for job_id, job in (spec.get("jobs") or {}).items():
            if "runs-on" not in job:
                continue
            steps_node = next((v for k, v in nodes[job_id].value if k.value == "steps"), None)
            job_dir = ((job.get("defaults") or {}).get("run") or {}).get("working-directory") or "."
            for n, step in enumerate(job.get("steps") or []):
                run = step.get("run")
                if not run:
                    continue
                run_node = next(v for k, v in steps_node.value[n].value if k.value == "run")
                first = run_node.start_mark.line + (2 if run_node.style in ("|", ">") else 1)
                physical = run.splitlines()
                at = 0
                while at < len(physical):
                    end = at
                    while physical[end].rstrip().endswith("\\") and end + 1 < len(physical):
                        end += 1
                    logical = " ".join(p.rstrip().removesuffix("\\") for p in physical[at:end + 1])
                    where = step.get("working-directory", job_dir)
                    selection = selection_of(logical, addopts, where)
                    if selection is not None:
                        line = first + at + next(k for k, p in enumerate(physical[at:end + 1]) if "pytest" in p)
                        systems = {_system(_runs_on(leg, job["runs-on"])) for leg in _legs(spec, job) if _step_runs(leg, step.get("if"))}
                        out.append({"job": f"{wf.name}:{job_id}", "at": f".github/workflows/{wf.name}:{line}", "selection": selection,
                                    "systems": systems & set(SYSTEMS)})
                    at = end + 1
    return out


def narrow_selections(root: Path) -> list[tuple[str, list[dict]]]:
    """(the one system it runs on, its invocations) for every selection whose commands together do not run on both systems."""
    groups: dict[tuple, list[dict]] = {}
    for inv in invocations(root):
        groups.setdefault(inv["selection"], []).append(inv)
    out = []
    for selection, members in groups.items():
        systems = set().union(*(m["systems"] for m in members))
        if systems != set(SYSTEMS):
            out.append((",".join(sorted(systems)) or "none", members))
    return out


def main_rows(root: Path) -> list | None:
    """The rows of the list as origin/main has them; None when main's copy cannot be read (shallow clone, no remote, no list there yet)."""
    try:
        shown = subprocess.run(["git", "-C", str(root), "show", f"origin/main:{LIST}"], capture_output=True, text=True)
        return json.loads(shown.stdout) if shown.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def main_selections(root: Path) -> set | None:
    """The selections that the workflows of origin/main run (the same `invocations`, on a copy of main's workflows and pyproject in a temporary
    folder); None when main's copy cannot be read (shallow clone, no remote)."""
    def git(*args: str) -> str:
        shown = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8")
        if shown.returncode != 0:
            raise OSError(shown.stderr)
        return shown.stdout
    try:
        names = [n for n in git("ls-tree", "--name-only", "origin/main", ".github/workflows/").splitlines() if n.endswith(".yml")]
        if not names:
            return None
        with tempfile.TemporaryDirectory() as tmp:
            for name in names + ["pyproject.toml"]:
                target = Path(tmp) / name
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    target.write_text(git("show", f"origin/main:{name}"), encoding="utf-8", newline="")
                except OSError:
                    if name != "pyproject.toml":
                        raise
            return {inv["selection"] for inv in invocations(Path(tmp))}
    except (OSError, ValueError, subprocess.SubprocessError, yaml.YAMLError):
        return None


def problems(root: Path, rows, main, main_selections=None) -> list[str]:
    """One line (WHERE, WHAT, FIX, RULE) per problem of the workflows of `root` against the list `rows`, main's `main` (None: no copy) and the
    selections `main_selections` that main's workflows run (None: not known, then every row main lacks is a growth)."""
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return [f"{LIST}:1: the list is not a JSON array of rows. Fix: write it as [{{\"workflow\": ..., \"job\": ..., \"os\": ..., \"why_os\": ...}}]. {RULE}"]
    out, narrow_jobs, listed, job_selections = [], {}, {}, {}
    for system, members in narrow_selections(root):
        for m in members:
            narrow_jobs[m["job"]] = (system, m, members)
            job_selections.setdefault(m["job"], set()).add(m["selection"])
    for n, row in enumerate(rows, 1):
        job = f"{row.get('workflow')}:{row.get('job')}"
        if job in listed:
            out.append(f"{LIST}: row {n} repeats {job}. Fix: one row per job. {RULE}")
        listed[job] = row
        if not isinstance(row.get("why_os"), str) or not row["why_os"].strip():
            out.append(f"{LIST}: row {n} ({job}) has no \"why_os\". Fix: say why the other system cannot run it. {RULE}")
        if row.get("os") not in SYSTEMS:
            out.append(f"{LIST}: row {n} ({job}) has \"os\" {row.get('os')!r}. Fix: the one system it runs on, \"linux\" or \"windows\". {RULE}")
        # A row is growth only where main already runs its narrow selection (the run is narrowed); a selection that main does not run is a new
        # test, born with its why_os.
        runs_on_main = main_selections is None or bool(job_selections.get(job, set()) & main_selections)
        if main is not None and runs_on_main and job not in {f"{r.get('workflow')}:{r.get('job')}" for r in main if isinstance(r, dict)}:
            out.append(f"{LIST}: the row of {job} is not in origin/main's copy. Fix: the list only shrinks; run the selection on both systems "
                       f"(a matrix of ubuntu and windows, or a twin job with the same pytest command). {RULE}")
        if job not in narrow_jobs:
            out.append(f"{LIST}: the row of {job} excuses a job that runs on both systems with its selection, or runs no pytest. Fix: remove the row. {RULE}")
        elif narrow_jobs[job][0] != row.get("os"):
            out.append(f"{LIST}: the row of {job} says \"os\" {row.get('os')!r} but its selection runs on {narrow_jobs[job][0]}. Fix: correct the row. {RULE}")
    for job, (system, inv, members) in narrow_jobs.items():
        if job not in listed:
            twins = ", ".join(sorted({m["job"] for m in members} - {job})) or "no other job"
            out.append(f"{inv['at']}: pytest {' '.join(inv['selection'][1]) or '(the whole repository)'} -m {inv['selection'][3] or '(none)'} runs only on "
                       f"{system} (with {twins}). Fix: run it on ubuntu and windows (an os matrix, or a twin job with the same pytest command); only a "
                       f"selection that cannot run on the other system goes in {LIST} with its why_os. {RULE}")
    return out


# --------------------------------------------------------------------------------------------------------------------------------------
# The check on this repository.


def test_every_pytest_selection_runs_on_linux_and_windows():
    """Runs in ci.yml `tests` (`python -m pytest -q -rs`, ubuntu and windows) like every other test of this folder."""
    rows = json.loads((ROOT / LIST).read_text(encoding="utf-8"))
    assert problems(ROOT, rows, main_rows(ROOT), main_selections(ROOT)) == []


def test_the_selections_of_this_repository_are_read_from_its_workflows():
    """The derivation reads real commands and real legs: the suite is on both systems, the Windows twin of the default selection is one selection with it."""
    # A job can run several pytest commands (wrapper-on-this-core: the born-in-the-job test on both systems, the sign-in test on Windows):
    # each command is keyed by its job and the files it selects, never by its job alone.
    by_sel = {(i["job"], i["selection"][1]): i for i in invocations(ROOT)}
    assert by_sel["ci.yml:tests", ()]["systems"] == set(SYSTEMS) and by_sel["ci.yml:tests", ()]["selection"][3] == "not slow and not e2e"
    assert by_sel["ci.yml:default-selection-stays-inside", ()]["systems"] == {"linux"}
    assert by_sel["ci.yml:default-selection-stays-inside-windows", ()]["systems"] == {"windows"}
    assert by_sel["ci.yml:default-selection-stays-inside", ()]["selection"] == by_sel["ci.yml:default-selection-stays-inside-windows", ()]["selection"]
    born = ("tests/test_the_engine_is_born_in_the_job.py",)
    assert by_sel["ci.yml:engine-born-in-the-job", born]["systems"] == {"windows"}
    assert by_sel["wrapper-on-this-core.yml:wrapper-on-this-core", born]["systems"] == set(SYSTEMS)
    sign_in = ("tests/test_a_launch_registers_nothing_to_start_at_sign_in.py",)
    assert by_sel["wrapper-on-this-core.yml:wrapper-on-this-core", sign_in]["systems"] == {"windows"}


# --------------------------------------------------------------------------------------------------------------------------------------
# The check on small trees: what it refuses, and what it lets through.

BOTH = "[ubuntu-latest, windows-latest]"


def _tree(tmp_path: Path, jobs: str) -> Path:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("name: ci\non:\n  push:\njobs:\n" + jobs, encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\naddopts = \"-m 'not slow and not e2e'\"\n", encoding="utf-8")
    return tmp_path


MATRIX_JOB = "  tests:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: " + BOTH + "\n    steps:\n      - run: python -m pytest -q\n"
LINUX_JOB = "  fast:\n    runs-on: ubuntu-latest\n    steps:\n      - run: python -m pytest tests/test_x.py -m e2e -o addopts=''\n"
WINDOWS_TWIN = "  fast-win:\n    runs-on: windows-2022\n    steps:\n      - run: python -m pytest tests/test_x.py -m e2e -o addopts=''\n"
ROW = {"workflow": "ci.yml", "job": "fast", "os": "linux", "why_os": "a mechanism of Linux alone, measured on Windows by test_y"}


def test_a_matrix_of_both_systems_is_green(tmp_path):
    assert problems(_tree(tmp_path, MATRIX_JOB), [], None) == []


def test_a_selection_that_runs_on_one_system_is_red_with_where_what_fix_and_rule(tmp_path):
    [line] = problems(_tree(tmp_path, MATRIX_JOB + LINUX_JOB), [], None)
    assert line.startswith(".github/workflows/ci.yml:15: ") and "tests/test_x.py -m e2e runs only on linux" in line
    assert "Fix: run it on ubuntu and windows" in line and "Rule T28" in line and "every product test runs on Linux and Windows" in line


def test_a_twin_job_on_the_other_system_with_the_same_selection_is_green(tmp_path):
    assert problems(_tree(tmp_path, MATRIX_JOB + LINUX_JOB + WINDOWS_TWIN), [], None) == []


def test_a_twin_with_another_selection_is_not_a_twin(tmp_path):
    other = WINDOWS_TWIN.replace("tests/test_x.py", "tests/test_other.py")
    lines = problems(_tree(tmp_path, MATRIX_JOB + LINUX_JOB + other), [], None)
    assert len(lines) == 2 and "runs only on linux" in lines[0] and "runs only on windows" in lines[1]


def test_a_matrix_that_loses_a_system_is_red(tmp_path):
    [line] = problems(_tree(tmp_path, MATRIX_JOB.replace(BOTH, "[ubuntu-latest]")), [], None)
    assert "runs only on linux" in line


def test_an_if_on_the_matrix_takes_a_leg_out_of_the_systems(tmp_path):
    job = ("  tests:\n    runs-on: ${{ matrix.runner }}\n    strategy:\n      matrix:\n        include:\n"
           "          - {os: linux, runner: ubuntu-24.04, part: 1}\n          - {os: windows, runner: windows-2022, part: 2}\n"
           "    steps:\n      - if: matrix.part == 1\n        run: python -m pytest -q\n")
    [line] = problems(_tree(tmp_path, job), [], None)
    assert "runs only on linux" in line
    assert problems(_tree(tmp_path / "ok", job.replace("matrix.part == 1", "matrix.part > 0")), [], None) == []


def test_a_row_with_its_why_os_excuses_a_linux_only_selection(tmp_path):
    assert problems(_tree(tmp_path, MATRIX_JOB + LINUX_JOB), [ROW], None) == []


@pytest.mark.parametrize("row, want", [
    (dict(ROW, why_os=""), "has no \"why_os\""),
    (dict(ROW, os="both"), "has \"os\" 'both'"),
    (dict(ROW, os="windows"), "but its selection runs on linux"),
    (dict(ROW, job="tests"), "excuses a job that runs on both systems"),
    (dict(ROW, job="nowhere"), "or runs no pytest"),
])
def test_a_row_that_is_incomplete_or_excuses_nothing_is_red(tmp_path, row, want):
    got = problems(_tree(tmp_path, MATRIX_JOB + LINUX_JOB), [row, ROW] if row["job"] != "fast" else [row], None)
    assert any(want in g for g in got), got


def test_a_row_that_main_does_not_have_is_red_and_one_it_has_is_not(tmp_path):
    root = _tree(tmp_path, MATRIX_JOB + LINUX_JOB)
    [line] = problems(root, [ROW], [])
    assert "is not in origin/main's copy" in line
    assert problems(root, [ROW], [ROW]) == []
    assert problems(root, [ROW], None) == []          # no copy of main's to compare with: accepted


def test_a_new_row_whose_selection_main_does_not_run_is_a_new_test_and_is_green(tmp_path):
    root = _tree(tmp_path, MATRIX_JOB + LINUX_JOB)
    assert problems(root, [ROW], [], set()) == []
    assert problems(root, [ROW], [], {("<other>", (), (), "")}) == []


def test_a_new_row_whose_selection_main_already_runs_is_red_it_only_shrinks(tmp_path):
    root = _tree(tmp_path, MATRIX_JOB + LINUX_JOB)
    narrow = next(inv["selection"] for inv in invocations(root) if inv["job"] == "ci.yml:fast")
    [line] = problems(root, [ROW], [], {narrow})
    assert "is not in origin/main's copy" in line and "the list only shrinks" in line and "Rule T28" in line
    assert problems(root, [ROW], [ROW], {narrow}) == []


def test_a_list_that_is_not_an_array_of_rows_is_red(tmp_path):
    assert "not a JSON array" in problems(_tree(tmp_path, MATRIX_JOB), {"job": "x"}, None)[0]


def test_main_copy_is_none_where_git_has_no_such_ref(tmp_path):
    assert main_rows(tmp_path) is None
    assert main_selections(tmp_path) is None

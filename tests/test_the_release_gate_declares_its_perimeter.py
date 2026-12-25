"""The core's release and publish gate declares its perimeter, and every negative check has a positive beside it.

The rule (.claude/rules/test.md): "every gate declares its perimeter and has a positive next to each negative". A gate that covers
little looks complete, and a check that only looks for absences does not prove that nothing regresses.

The gate is three pieces of code, and each is read as code here, never from a comment:

  release.py        what `python -m invisible_core.release check` and `publish` can refuse or pass. Read with `ast`: every `return EXIT_*`
                    and every `raise GateBroken|LedgerUnavailable` in the entry points and in every function they call, plus the success
                    `return` that ends a function that has refusals. A check is named by its function, its guard (the `if` or `except` it
                    sits in) and what it does, so rewording a message moves nothing and changing a condition moves the name.
  publish.yml:gate  the steps of the `gate` job that are not a checkout or an install.
  ci.yml:gate       the `test "${{ needs.<job>.result }}" = "<x>"` lines of the `gate` job: `success` is a positive (the job was green),
                    `skipped` a negative (the job did not run); `needs` and the asserted jobs must be the same set, and a job of the file
                    outside the gate is either in `needs` or in the exceptions with its why.

`ci/release-gate-perimeter.json` lists every one of those checks: id, kind (negative or positive), what it covers, for a negative the id
of its positive twin, for a positive the tests that drive it to a pass. This file is red when the code runs a check the file does not
list, when the file lists one the code does not run, when a negative has no twin (or the twin is missing, or is itself a negative), when a
positive names no test or a test that does not exist, and when the exceptions list grows against main.

Exceptions (`exceptions` in the JSON): a negative with no positive twin, or a job of ci.yml outside the gate, each with a non-empty
`why`. The list may only SHRINK: main's copy (`git show origin/main:ci/release-gate-perimeter.json`) is the base, and a row it lacks is
red. When main has no copy yet (the pull request that creates the file) there is no base and every row is accepted. A row whose case is
gone is red too ("remove the row"), so the list burns down.
"""
from __future__ import annotations

import ast
import copy
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
PERIMETER = "ci/release-gate-perimeter.json"

RELEASE_PY = "release.py"
PUBLISH_GATE = "publish.yml:gate"
CI_GATE = "ci.yml:gate"
#: Where the gate is, as code. Fixed here and not in the JSON on purpose: an empty perimeter file must still find the checks it omits.
SOURCES = {
    RELEASE_PY: {"file": "src/invisible_core/release.py", "entry": ("cmd_check", "cmd_publish")},
    PUBLISH_GATE: {"file": ".github/workflows/publish.yml", "job": "gate"},
    CI_GATE: {"file": ".github/workflows/ci.yml", "job": "gate"},
}
RULE = ('every gate declares its perimeter and has a positive next to each negative '
        '(.claude/rules/test.md, in Italian: "ogni gate dichiara il suo perimetro e ha un positivo accanto a ogni negativo")')
FIX_ROW = f"add or correct the row in {PERIMETER} (id, source, check, kind, covers, and the twin or the tests)"


# ------------------------------------------------------------------ reading the gate from its code

def _parent_map(root: ast.AST) -> dict:
    return {child: node for node in ast.walk(root) for child in ast.iter_child_nodes(node)}


def _guard(node: ast.AST, parents: dict) -> str:
    """The innermost `if` (body or else) or `except` the statement sits in, as text."""
    child, cur = node, parents.get(node)
    while cur is not None and not isinstance(cur, ast.FunctionDef):
        if isinstance(cur, ast.If):
            test = ast.unparse(cur.test)
            return f"if {test}" if child in cur.body else f"else of if {test}"
        if isinstance(cur, ast.ExceptHandler):
            return "except " + (ast.unparse(cur.type) if cur.type else "")
        child, cur = cur, parents.get(cur)
    return "(function level)"


def _is_exit(value: ast.AST | None) -> bool:
    return isinstance(value, ast.Name) and value.id.startswith("EXIT_")


def _terminals(fn: ast.FunctionDef) -> list[tuple[int, str, str, str]]:
    """(line, kind, guard, action) of every way `fn` ends a check: a refusal is negative, a pass is positive."""
    parents, out = _parent_map(fn), []
    for n in ast.walk(fn):
        if isinstance(n, ast.Return) and _is_exit(n.value):
            kind = "positive" if n.value.id == "EXIT_OK" else "negative"
            out.append((n.lineno, kind, _guard(n, parents), "return " + n.value.id))
        elif (isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call) and isinstance(n.exc.func, ast.Name)
              and n.exc.func.id in ("GateBroken", "LedgerUnavailable")):
            out.append((n.lineno, "negative", _guard(n, parents), "raise " + n.exc.func.id))
    last = fn.body[-1]
    if any(k == "negative" for _, k, _, _ in out) and isinstance(last, ast.Return) and not _is_exit(last.value):
        out.append((last.lineno, "positive", "(function level)", "return " + ast.unparse(last.value)))
    return sorted(out)


def release_py_checks(path: Path, entry: tuple[str, ...]) -> dict[str, dict]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    reached, todo = [], list(entry)
    while todo:
        name = todo.pop(0)
        if name in reached or name not in funcs:
            continue
        reached.append(name)
        todo += sorted({c.func.id for c in ast.walk(funcs[name])
                        if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in funcs})
    found: dict[str, dict] = {}
    for name in reached:
        seen: dict[str, int] = {}
        for line, kind, guard, action in _terminals(funcs[name]):
            key = f"{name}: {guard} -> {action}"
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > 1:
                key += f" #{seen[key]}"
            found[key] = {"kind": kind, "where": f"{path.name}:{line}"}
    return found


def _line_of(path: Path, needle: str) -> str:
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if needle in line:
            return f"{path.name}:{i}"
    return path.name


def publish_gate_checks(path: Path, job: str) -> dict[str, dict]:
    """Every step of the job that is not a `uses:` step or an install: it runs something that can fail the gate. Its kind is declared."""
    steps = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"][job]["steps"]
    found = {}
    for step in steps:
        run = str(step.get("run", "")).strip()
        if "uses" in step or not run or run.startswith("python -m pip install"):
            continue
        name = step.get("name") or run.splitlines()[0]
        found[name] = {"kind": None, "where": _line_of(path, name)}
    return found


_NEEDS_TEST = re.compile(r'^\s*test\s+"\$\{\{\s*needs\.([\w-]+)\.result\s*\}\}"\s*=\s*"(\w+)"', re.MULTILINE)


def ci_gate(path: Path, job: str) -> tuple[dict[str, dict], list[str], list[str]]:
    """The checks of the gate job, its `needs`, and every job of the file. `success` is a positive, anything else a negative."""
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    gate = spec["jobs"][job]
    run = "\n".join(str(s.get("run", "")) for s in gate["steps"])
    run = "\n".join(line for line in run.splitlines() if not line.lstrip().startswith("#"))
    found = {}
    for name, expect in _NEEDS_TEST.findall(run):
        found[f"{name}={expect}"] = {"kind": "positive" if expect == "success" else "negative",
                                     "where": _line_of(path, f'needs.{name}.result }}}}" = "{expect}"')}
    return found, list(gate["needs"]), [j for j in spec["jobs"] if j != job]


def code_checks(root: Path) -> dict[tuple[str, str], dict]:
    found: dict[tuple[str, str], dict] = {}
    src = SOURCES[RELEASE_PY]
    for key, row in release_py_checks(root / src["file"], src["entry"]).items():
        found[(RELEASE_PY, key)] = row
    pub = SOURCES[PUBLISH_GATE]
    for key, row in publish_gate_checks(root / pub["file"], pub["job"]).items():
        found[(PUBLISH_GATE, key)] = row
    ci = SOURCES[CI_GATE]
    for key, row in ci_gate(root / ci["file"], ci["job"])[0].items():
        found[(CI_GATE, key)] = row
    return found


def names_of_tests_in(tests_dir: Path) -> set[str]:
    names: set[str] = set()
    for f in tests_dir.glob("test_*.py"):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        names |= {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}
    return names


# ------------------------------------------------------------------ the judge

def say(where: str, what: str, fix: str) -> str:
    return f"WHERE {where}\n  WHAT {what}\n  FIX  {fix}\n  RULE {RULE}"


def judge(root: Path, perimeter: dict, main_perimeter: dict | None, tests_dir: Path = TESTS) -> list[str]:
    """Every problem of the gate against its declared perimeter, as WHERE / WHAT / FIX / RULE messages."""
    problems: list[str] = []
    rows = perimeter.get("checks", [])
    exceptions = perimeter.get("exceptions", [])
    here = PERIMETER

    by_id: dict[str, dict] = {}
    for row in rows:
        rid = row.get("id")
        missing = [f for f in ("id", "source", "check", "kind", "covers") if not str(row.get(f, "")).strip()]
        if missing or row.get("kind") not in ("negative", "positive") or row.get("source") not in SOURCES:
            problems.append(say(here, f"row {rid!r} is malformed (missing {missing}, kind {row.get('kind')!r}, source {row.get('source')!r})",
                                "give it a non-empty id, source (one of " + ", ".join(SOURCES) + "), check, covers and kind negative|positive"))
            continue
        if rid in by_id:
            problems.append(say(here, f"id {rid!r} is used twice", "give every check its own id"))
        by_id[rid] = row

    code = code_checks(root)
    listed = {(r["source"], r["check"]): r for r in by_id.values()}
    for (source, key), c in sorted(code.items()):
        row = listed.get((source, key))
        if row is None:
            problems.append(say(c["where"], f"the gate runs a {c['kind']} check [{source}] {key!r} that the perimeter does not list",
                                FIX_ROW + "; a negative needs a positive twin"))
        elif c["kind"] is not None and row["kind"] != c["kind"]:
            problems.append(say(c["where"], f"[{source}] {key!r} is a {c['kind']} in the code and the perimeter calls it {row['kind']}",
                                f"correct the kind of row {row['id']!r} in {here}"))
    for (source, key), row in sorted(listed.items()):
        if (source, key) not in code:
            problems.append(say(here, f"row {row['id']!r} lists [{source}] {key!r}, which the code does not run",
                                f"remove row {row['id']!r}, or correct its check text, in {here}"))

    excused = {e.get("id") for e in exceptions if e.get("kind") == "negative-without-twin"}
    tests = names_of_tests_in(tests_dir)
    for row in by_id.values():
        if row["kind"] == "negative":
            twin = row.get("twin")
            if not twin:
                if row["id"] not in excused:
                    problems.append(say(here, f"negative {row['id']!r} has no positive twin",
                                        "name the positive check that a legitimate case passes in `twin`, add that positive to the gate, "
                                        "or list the negative in `exceptions` (kind negative-without-twin) with its why"))
            elif twin not in by_id:
                problems.append(say(here, f"the twin {twin!r} of negative {row['id']!r} does not exist", f"name a row of {here} that exists"))
            elif by_id[twin]["kind"] != "positive":
                problems.append(say(here, f"the twin {twin!r} of negative {row['id']!r} is itself a negative", "a twin is a positive check"))
        else:
            proofs = row.get("proved_by") or []
            if not proofs:
                problems.append(say(here, f"positive {row['id']!r} names no test that drives it to a pass", "list in `proved_by` the test function(s) that pass it"))
            for t in proofs:
                if t not in tests:
                    problems.append(say(here, f"positive {row['id']!r} names the test {t!r}, which no file of tests/ defines",
                                        "name a test function that exists"))

    # exceptions: shape, staleness, and only-shrink against main
    ci_file = SOURCES[CI_GATE]
    _, needs, others = ci_gate(root / ci_file["file"], ci_file["job"])
    main_rows = None if main_perimeter is None else {(e.get("kind"), e.get("id")) for e in main_perimeter.get("exceptions", [])}
    for e in exceptions:
        kind, eid = e.get("kind"), e.get("id")
        if not str(e.get("why", "")).strip():
            problems.append(say(here, f"exception {kind}/{eid} has no why", "give it a non-empty why, or remove it"))
        if kind == "negative-without-twin":
            row = by_id.get(eid)
            if row is None or row["kind"] != "negative":
                problems.append(say(here, f"exception {eid!r} names no negative check of the gate", "remove the row"))
            elif row.get("twin"):
                problems.append(say(here, f"exception {eid!r} is stale: the negative now has the twin {row['twin']!r}", "remove the row"))
        elif kind == "job-outside-the-gate":
            if eid not in others:
                problems.append(say(here, f"exception {eid!r} names no job of ci.yml outside the gate (it is gone, or now in `needs`)", "remove the row"))
        else:
            problems.append(say(here, f"exception {kind}/{eid} has an unknown kind", "use negative-without-twin or job-outside-the-gate"))
        if main_rows is not None and (kind, eid) not in main_rows:
            problems.append(say(here, f"exception {kind}/{eid} is not in main's copy: the exceptions list may only shrink",
                                "fix the case instead of adding a row; if the case is real, the pm decides"))

    # ci.yml: the perimeter of the gate job itself
    asserted = {key.split("=")[0] for (source, key) in code if source == CI_GATE}
    for job in sorted(set(needs) - asserted):
        problems.append(say(_line_of(root / ci_file["file"], "  gate:"), f"the gate waits for job {job!r} and never asserts its result",
                            f'add test "${{{{ needs.{job}.result }}}}" = "success" to the gate'))
    for job in sorted(asserted - set(needs)):
        problems.append(say(_line_of(root / ci_file["file"], "  gate:"), f"the gate asserts job {job!r}, which is not in its `needs`",
                            "add it to `needs`, or drop the assertion"))
    outside = {e.get("id") for e in exceptions if e.get("kind") == "job-outside-the-gate"}
    for job in others:
        if job not in needs and job not in outside:
            problems.append(say(_line_of(root / ci_file["file"], f"  {job}:"),
                                f"job {job!r} of ci.yml is outside the gate: a red there does not stop a merge and the perimeter does not say so",
                                "add it to the gate's `needs` and assert it, or list it in `exceptions` (kind job-outside-the-gate) with its why"))
    return problems


def load_perimeter(root: Path) -> dict:
    path = root / PERIMETER
    assert path.is_file(), say(PERIMETER, "the perimeter file does not exist", f"create {PERIMETER} listing every check of the gate")
    return json.loads(path.read_text(encoding="utf-8"))


def main_copy(root: Path) -> dict | None:
    """main's copy of the perimeter, or None when there is none yet (this change creates it) or no main to ask."""
    try:
        r = subprocess.run(["git", "-C", str(root), "show", f"origin/main:{PERIMETER}"], capture_output=True, text=True, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else None


def _toy(tmp_path: Path) -> Path:
    """A copy of the three pieces of the gate, to plant a change in."""
    for rel in [s["file"] for s in SOURCES.values()] + [PERIMETER]:
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)
    return tmp_path


def _replace_once(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"{path.name}: the anchor of the planted change is not unique: {old!r}"
    path.write_text(text.replace(old, new), encoding="utf-8")


# ------------------------------------------------------------------ the gate, as it is

def test_the_release_gate_runs_exactly_the_checks_its_perimeter_declares():
    problems = judge(ROOT, load_perimeter(ROOT), main_copy(ROOT))
    assert not problems, f"{len(problems)} problem(s) in the gate's perimeter:\n\n" + "\n\n".join(problems)


def test_the_perimeter_file_is_read_from_the_code_and_lists_both_kinds():
    code = code_checks(ROOT)
    kinds = {c["kind"] for c in code.values() if c["kind"]}
    assert kinds == {"negative", "positive"}, f"the reader found only {kinds}: it can no longer see one kind of check"
    assert {s for s, _ in code} == set(SOURCES), "a source of the gate yields no check: the reader is blind to it"
    assert ("release.py", "cmd_check: if urls -> return EXIT_REFUSED") in code, "the reader no longer finds the direct-URL refusal"
    assert (CI_GATE, "wrapper-on-this-core=skipped") in code, "the reader no longer finds the `skipped` assertion of the gate"


# ------------------------------------------------------------------ red on old, and planted

def test_an_empty_perimeter_is_red_and_names_the_real_checks():
    """The perimeter file as it would be before this change: nothing listed. The test must run to its assertion and name the real checks."""
    problems = judge(ROOT, {}, None)
    text = "\n".join(problems)
    for real in ("cmd_check: if urls -> return EXIT_REFUSED", "cmd_check: if prior is None -> return EXIT_OK",
                 "load_ledger: if not path.exists() -> raise LedgerUnavailable", "wrapper-on-this-core=skipped", "no known defect is open"):
        assert real in text, f"an empty perimeter did not name the real check {real!r}"
    assert len(problems) >= len(code_checks(ROOT)), "an empty perimeter must be red once per check"


def test_a_new_refusal_in_a_toy_copy_of_the_gate_is_red(tmp_path):
    toy = _toy(tmp_path)
    assert judge(toy, load_perimeter(toy), None) == [], "the untouched toy copy must be green, or the planted cases prove nothing"
    _replace_once(toy / SOURCES[RELEASE_PY]["file"], "    prior = _entry_for(ledger, version)\n    if prior is None:\n",
                  "    if version.endswith('.dev0'):\n        return EXIT_REFUSED\n\n    prior = _entry_for(ledger, version)\n    if prior is None:\n")
    problems = judge(toy, load_perimeter(toy), None)
    assert len(problems) == 1 and "if version.endswith('.dev0') -> return EXIT_REFUSED" in problems[0], problems
    assert "does not list" in problems[0] and "FIX" in problems[0] and "RULE" in problems[0]


def test_a_new_step_or_assertion_in_a_toy_copy_of_a_workflow_gate_is_red(tmp_path):
    toy = _toy(tmp_path)
    _replace_once(toy / SOURCES[PUBLISH_GATE]["file"], "      - name: version gate\n",
                  "      - name: a new check\n        run: python -m ruff check .\n\n      - name: version gate\n")
    problems = judge(toy, load_perimeter(toy), None)
    assert len(problems) == 1 and "'a new check'" in problems[0], problems

    new_job = "".join(line + chr(10) for line in ("", "  a-new-job:", "    runs-on: ubuntu-latest", "    steps:", "      - run: 'true'"))
    toy2 = _toy(tmp_path / "ci")
    _replace_once(toy2 / SOURCES[CI_GATE]["file"], "needs: [noreply-identity, tests,", "needs: [noreply-identity, a-new-job, tests,")
    with (toy2 / SOURCES[CI_GATE]["file"]).open("a", encoding="utf-8", newline="") as f:
        f.write(new_job)
    problems = judge(toy2, load_perimeter(toy2), None)
    assert any("never asserts its result" in p and "a-new-job" in p for p in problems), problems

    toy3 = _toy(tmp_path / "outside")                       # a job the gate does not wait for: a red there stops nothing
    with (toy3 / SOURCES[CI_GATE]["file"]).open("a", encoding="utf-8", newline="") as f:
        f.write(new_job)
    problems = judge(toy3, load_perimeter(toy3), None)
    assert len(problems) == 1 and "job 'a-new-job' of ci.yml is outside the gate" in problems[0], problems


def test_a_row_for_a_check_the_code_does_not_run_is_red(tmp_path):
    perimeter = load_perimeter(ROOT)
    perimeter["checks"].append({"id": "ghost", "source": RELEASE_PY, "check": "cmd_check: if never -> return EXIT_REFUSED",
                                "kind": "negative", "covers": "nothing", "twin": "check-allows-moved-version"})
    problems = judge(ROOT, perimeter, None)
    assert len(problems) == 1 and "which the code does not run" in problems[0], problems


def _first_negative(perimeter: dict) -> dict:
    return next(r for r in perimeter["checks"] if r["kind"] == "negative" and r["source"] == RELEASE_PY)


def test_a_negative_with_no_twin_is_red_and_a_negative_with_a_twin_is_green():
    perimeter = load_perimeter(ROOT)
    assert judge(ROOT, perimeter, None) == [], "the perimeter as committed must be green first"
    broken = copy.deepcopy(perimeter)
    victim = _first_negative(broken)
    twin = victim.pop("twin")
    problems = judge(ROOT, broken, None)
    assert len(problems) == 1 and f"negative {victim['id']!r} has no positive twin" in problems[0], problems
    victim["twin"] = twin                                   # the positive beside it: green again
    assert judge(ROOT, broken, None) == []


def test_a_twin_that_does_not_exist_or_is_not_a_positive_is_red():
    broken = load_perimeter(ROOT)
    victim = _first_negative(broken)
    victim["twin"] = "no-such-check"
    problems = judge(ROOT, broken, None)
    assert len(problems) == 1 and "does not exist" in problems[0], problems
    victim["twin"] = next(r["id"] for r in broken["checks"] if r["kind"] == "negative" and r["id"] != victim["id"])
    problems = judge(ROOT, broken, None)
    assert len(problems) == 1 and "is itself a negative" in problems[0], problems


def test_a_positive_that_no_test_drives_is_red():
    broken = load_perimeter(ROOT)
    positive = next(r for r in broken["checks"] if r["kind"] == "positive")
    positive["proved_by"] = ["test_that_nobody_wrote"]
    problems = judge(ROOT, broken, None)
    assert len(problems) == 1 and "which no file of tests/ defines" in problems[0], problems
    positive["proved_by"] = []
    assert "names no test" in "\n".join(judge(ROOT, broken, None))


def test_the_exceptions_list_only_shrinks_against_main():
    perimeter = load_perimeter(ROOT)
    victim = _first_negative(perimeter)
    twin = victim.pop("twin")
    real = perimeter["exceptions"]
    planted = {"kind": "negative-without-twin", "id": victim["id"], "why": "planted"}
    perimeter["exceptions"] = real + [planted]
    assert judge(ROOT, perimeter, None) == [], "with no copy on main a row with a why is accepted"
    problems = judge(ROOT, perimeter, {"exceptions": real})
    assert len(problems) == 1 and "may only shrink" in problems[0], "a planted extra row (not on main) must be red: " + str(problems)
    planted["why"] = " "
    assert any("has no why" in p for p in judge(ROOT, perimeter, None))
    planted["why"] = "planted"
    victim["twin"] = twin                                   # the case is fixed, the row stays: stale
    assert any("is stale" in p for p in judge(ROOT, perimeter, None))
    perimeter["exceptions"] = real + [{"kind": "job-outside-the-gate", "id": "no-such-job", "why": "planted"}]
    assert any("names no job" in p for p in judge(ROOT, perimeter, None))

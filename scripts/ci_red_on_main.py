#!/usr/bin/env python3
"""CI red on main - a pull request that touches the core's product has a test that is red on main's code (stdlib only, Python >= 3.11).

Rule T33 (.claude/rules/test.md): "every PR that touches the product has a test red on main's code". A server check imposes it, not the
author. This is that check (the `red-on-main` steps of the `regressions-prove` job of .github/workflows/ci.yml; tested by
tests/test_ci_red_on_main.py).

    ci_red_on_main.py --root <repo> --base <sha> --head <sha> [--labels <json list>] [--python <exe>] [--junit <out.xml>]

What it does, from git alone (the working tree of --root is never read: the shas are the pull request's):

  1. WHEN. It runs only when the change between the merge base of --base and --head touches what the installed core is made of
     (`wrapper_job_needed.core_change`: anything under src/, pyproject.toml, a lock file of the root). Any other change prints
     "not run" and is green.
  2. THE LABELS. `no-behaviour-change` or `new-surface` in --labels (a JSON list of the names of the labels of the pull request; the workflow
     gives it `github.event.pull_request.labels.*.name`, the event payload) skips the check and says why. No file in the branch can exempt
     a change, because nothing here reads one. THE RULE OF THE LABELS (decision of the pm; this docstring is where it is written, as the
     core has decision files for the product and none for its CI rules): only the pm sets `no-behaviour-change` or `new-surface`, and the pm
     is the one who merges. The core has one account, so GitHub cannot make the label review-protected and the check does not claim it:
     the label is an act of the pm, visible and dated in the timeline of the pull request. A label put on after the run is read on the
     next push or reopen.
       - `no-behaviour-change`: the change alters no behaviour a test can see. A release pull request (the seal, the version) carries it.
       - `new-surface`: the change adds a surface (a module, a function) and no boundary of it exists on main for a test to fail at. A
         feature pull request first looks for the nearest boundary that exists on main (an entry point, a CLI, a public call) and tests
         that by assertion; only when there is none does the pm set the label.
  3. THE TESTS. The test files under tests/ that the change adds or modifies, and in them the test functions that are new or whose body
     (`ast.dump`, decorators included) differs from the merge base's: those are the node ids.
  4. THE RUN. Main's code (a worktree at the merge base) gets the pull request's version of those test files, of every file the change
     adds or modifies under tests/, and of the conftest.py and the helpers the test files import from tests/
     (`ci_regressions._files_to_copy`, the same overlay as `prove`). The node ids run there with pytest, one run per test module, each with
     its own junit, all on the same worktree: a module that cannot be collected on main's code (the pull request's version imports a name
     main does not have) makes pytest exit 2 or 4 and run nothing, and that must not hide the proof of another module. The runs share one
     deadline of `ci_regressions.PROVE_TIMEOUT` seconds and stop at the first module with a test red by assertion: the verdict asks for
     one, and a module after it that does not finish does not turn a proof already read into a refusal, so the deadline is the error only
     when no module gave the proof. The modules that a new row of the regression registry names run first (the proof is expected there,
     and how long a module takes is not known without running it), then the others in the order of their ids. With --junit, the file
     written holds the testcases of every module that ran and wrote a junit.
  5. THE VERDICT, read from the junits and nothing else. At least one node id must have a <failure> in the call phase. An <error>
     (collection, import, setup), a failure whose message is an ImportError or a ModuleNotFoundError, a skip or a pass is no proof, and
     neither is a module whose pytest exits 2 or 4: its ids are `not collected` and its junit is never read, "an import error is no proof"
     (core PR #371). Only that module is lost: the others are judged on their own runs.

Exit codes: 0 green, not run or skipped by the label; 1 red; 2 the check could not be made (a sha that git does not know, a junit that
was not written): the job is red too, never "nothing to prove".

Red is one line: `FAIL <where>: <what>. Fix: <how>. Rule: <the rule and where it is written>`.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_regressions as reg  # noqa: E402 - main's copy, from this file's own folder: its prove overlay and its git helper
import ci_skips  # noqa: E402 - the junit's node id
import wrapper_job_needed  # noqa: E402 - what the installed core is made of

LABEL = "no-behaviour-change"
NEW_SURFACE = "new-surface"
LABELS = (LABEL, NEW_SURFACE)
WHO = "only the pm sets it, and the pm is the one who merges"
RULE = "T33 \"every PR that touches the product has a test red on main's code\" (.claude/rules/test.md)"
#: Longer than this and the node ids go to pytest as their files (the answer is filtered to the ids afterwards).
MAX_ARGV = 20000
#: How many node ids the red line names; the rest are counted by outcome.
SHOWN = 5
IMPORT_ERRORS = ("ImportError", "ModuleNotFoundError")


def _line(where: str, what: str, fix: str) -> str:
    return "FAIL %s: %s. Fix: %s. Rule: %s" % (where, what, fix, RULE)


class CannotJudge(Exception):
    """The check could not be made: exit 2, which is red in the job."""


def _git(root: Path, *args: str) -> str:
    got = reg._git_out(root, *args)
    if got.returncode != 0:
        raise CannotJudge("git %s failed: %s" % (" ".join(args[:3]), got.stderr.strip()[-300:]))
    return got.stdout


def _show(root: Path, sha: str, path: str) -> str | None:
    got = reg._git_out(root, "show", "%s:%s" % (sha, path))
    return got.stdout if got.returncode == 0 else None


def changed(root: Path, base: str, head: str) -> tuple[str, list[tuple[str, str]]]:
    """(the merge base, [(status, path)] of the change from it to the head). A rename is a deletion and an addition."""
    merge_base = _git(root, "merge-base", base, head).strip()
    out = _git(root, "diff", "--name-status", "--no-renames", "-z", merge_base, head).split(chr(0))
    rows = [(out[i], out[i + 1]) for i in range(0, len(out) - 1, 2) if out[i]]
    return merge_base, rows


def _is_test_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return path.startswith("tests/") and path.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def test_functions(source: str) -> dict[str, tuple[str, int]]:
    """{node id inside the file: (the dump of the function, its line)} for the test functions of a module: `test_x` at the top and
    `Class::test_x` in a class named Test*, as pytest collects them. The dump has no line numbers, so a moved function is unchanged."""
    out: dict[str, tuple[str, int]] = {}

    def walk(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                out[prefix + node.name] = (ast.dump(node), node.lineno)
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                walk(node.body, prefix + node.name + "::")

    try:
        walk(ast.parse(source).body, "")
    except SyntaxError:
        pass
    return out


def added_or_changed_tests(root: Path, merge_base: str, head: str, rows: list[tuple[str, str]]) -> list[tuple[str, int, str]]:
    """[(node id, its line in the head's file, "new" or "changed")] for the test functions this change adds or alters."""
    found: list[tuple[str, int, str]] = []
    for status, path in rows:
        if status not in ("A", "M") or not _is_test_file(path):
            continue
        new = test_functions(_show(root, head, path) or "")
        old = test_functions(_show(root, merge_base, path) or "")
        for name, (dump, line) in sorted(new.items(), key=lambda kv: kv[1][1]):
            if name not in old:
                found.append(("%s::%s" % (path, name), line, "new"))
            elif old[name][0] != dump:
                found.append(("%s::%s" % (path, name), line, "changed"))
    return found


def _outcome(case: ET.Element) -> str:
    """failed | import-error | error | skipped | passed, of one testcase of a junit: only a <failure> is a call-phase failure."""
    failure = case.find("failure")
    if failure is not None:
        text = (failure.get("message") or "").strip()
        return "import-error" if text.startswith(IMPORT_ERRORS) else "failed"
    if case.find("error") is not None:
        return "error"
    return "skipped" if case.find("skipped") is not None else "passed"


_RANK = {"failed": 4, "import-error": 3, "error": 2, "skipped": 1, "passed": 0}


def read_outcomes(junit: Path, tree: Path, ids: list[str]) -> dict[str, str]:
    """{node id: its outcome} for the ids that the junit has a testcase for (the cases of a parametrized test are one id: the worst)."""
    wanted = set(ids)
    out: dict[str, str] = {}
    for case in ET.parse(junit).getroot().iter("testcase"):
        file, rest = ci_skips._file_of(case.get("classname", ""), case.get("file"), tree)
        name = (case.get("name") or "").split("[", 1)[0]
        node = "::".join(x for x in (file, rest, name) if x)
        if node in wanted:
            now = _outcome(case)
            if node not in out or _RANK[now] > _RANK[out[node]]:
                out[node] = now
    return out


def _merge_junits(paths: list[Path], out: str) -> None:
    """One junit file, a <testsuites> root with the suite of each run inside: what reads or uploads it sees every case."""
    merged = ET.Element("testsuites")
    for path in paths:
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError):
            continue
        merged.extend([root] if root.tag == "testsuite" else list(root.iter("testsuite")))
    ET.ElementTree(merged).write(out, encoding="utf-8", xml_declaration=True)


def module_order(files: list[str], head_tree: Path, main_tree: Path) -> list[str]:
    """The test modules in the order they run: first those that a new row of ci/regressions.json names, then the others, each group in
    the order given. A registry that is missing or cannot be read orders nothing: the order only says where the proof is looked for first."""
    rows, _ = reg.load_registry(str(head_tree / "ci" / "regressions.json"))
    fresh, _ = reg.new_rows(rows or [], str(main_tree / "ci" / "regressions.json"))
    named = {reg._file_of(row) for row in fresh}
    return sorted(files, key=lambda file: file not in named)


def run_on_main(root: Path, merge_base: str, head: str, rows: list[tuple[str, str]], ids: list[str], python: str,
                junit_out: str | None) -> tuple[dict[str, str], str]:
    """(the outcome of each id on main's code, a note). Main's worktree holds the head's tests over it; pytest runs once per test module,
    so a module that cannot be collected there (exit 2 or 4: its ids are `not collected`) hides no other module's proof. The runs stop at
    the first module with an id red by assertion."""
    base = Path(tempfile.mkdtemp(prefix="red-on-main-"))
    trees = [base / "main", base / "head"]
    made: list[Path] = []
    try:
        for tree, sha in zip(trees, (merge_base, head)):
            got = reg._git_out(root, "worktree", "add", "--detach", "--quiet", str(tree), sha)
            if got.returncode != 0:
                raise CannotJudge("git could not make the worktree at %s: %s" % (sha[:12], got.stderr.strip()[-300:]))
            made.append(tree)
        main_tree, head_tree = trees
        copy: set[str] = {path for status, path in rows if status in ("A", "M") and path.startswith("tests/")}
        for rel in sorted({p for p in copy if _is_test_file(p)}):
            copy.update(reg._files_to_copy(head_tree, rel))
        for rel in sorted(copy):
            if (head_tree / rel).is_file():
                dest = main_tree / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(head_tree / rel, dest)
        env = reg._inner_env()
        if (main_tree / "src").is_dir():
            env["PYTHONPATH"] = str(main_tree / "src")  # main's code is what the tests import
        else:
            env.pop("PYTHONPATH", None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        modules: dict[str, list[str]] = {}
        for node in ids:
            modules.setdefault(node.split("::", 1)[0], []).append(node)
        deadline = time.monotonic() + reg.PROVE_TIMEOUT  # one limit for the whole check: each run gets what is left
        outcomes: dict[str, str] = {}
        notes: list[str] = []
        junits: list[Path] = []
        failed = errored = 0
        for number, file in enumerate(module_order(list(modules), head_tree, main_tree)):
            wanted = modules[file]
            left = deadline - time.monotonic()
            if left <= 0:
                raise CannotJudge("the tests did not finish in %d seconds on main's code" % reg.PROVE_TIMEOUT)
            junit = base / ("red-on-main-%d.xml" % number)
            targets = wanted if sum(len(i) + 1 for i in wanted) <= MAX_ARGV else [file]
            cmd = [python, "-m", "pytest", *targets, "-q", "-p", "no:cacheprovider", "-o", "addopts=", "--rootdir", str(main_tree),
                   "--junit-xml", str(junit), "-o", "junit_family=xunit2"]
            try:
                run = subprocess.run(cmd, cwd=str(main_tree), env=env, capture_output=True, text=True, encoding="utf-8",
                                     errors="replace", timeout=left)
            except subprocess.TimeoutExpired:
                raise CannotJudge("the tests did not finish in %d seconds on main's code" % reg.PROVE_TIMEOUT)
            except OSError as exc:
                raise CannotJudge("could not run %s (%s)" % (python, exc))
            tail = " | ".join([ln.strip() for ln in (run.stdout + chr(10) + run.stderr).splitlines() if ln.strip()][-2:])
            note = "%s: pytest exit %d: %s" % (file, run.returncode, tail)
            if run.returncode in (2, 4):  # interrupted, no collectors: no proof, the rule of `prove` (core PR #371); the other modules still count
                outcomes.update({node: "not collected" for node in wanted})
            elif not junit.is_file():
                raise CannotJudge("pytest wrote no junit (%s)" % note)
            else:
                outcomes.update(read_outcomes(junit, main_tree, wanted))
            if junit.is_file():
                junits.append(junit)
                more_failed, more_errored = reg._junit_phases(junit)  # the same count `prove` reads
                failed += more_failed
                errored += more_errored
            notes.append(note)
            if any(outcomes.get(node) == "failed" for node in wanted):
                break  # the proof the verdict asks for: no later module can take it away
        note = "; ".join(notes)
        if junits:
            note += " (junit: %d failure(s), %d error(s))" % (failed, errored)
            if junit_out:
                _merge_junits(junits, junit_out)
        return outcomes, note
    finally:
        for tree in made:
            reg._git_out(root, "worktree", "remove", "--force", str(tree))
        reg._git_out(root, "worktree", "prune")
        shutil.rmtree(base, ignore_errors=True)


def parse_labels(text: str | None) -> list[str]:
    if not text or not text.strip():
        return []
    try:
        value = json.loads(text)
    except ValueError as exc:
        raise CannotJudge("the labels are not a JSON list (%s)" % exc)
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise CannotJudge("the labels are not a JSON list of names")
    return value


def check(root: Path, base: str, head: str, labels: list[str], python: str, junit_out: str | None = None) -> tuple[int, list[str]]:
    merge_base, rows = changed(root, base, head)
    product = [path for _, path in rows if wrapper_job_needed.core_change(path)]
    if not product:
        return 0, ["OK ci_red_on_main: not run: nothing in the change is part of what the installed core is made of"]
    exempt = [name for name in LABELS if name in labels]
    if exempt:
        return 0, ["OK ci_red_on_main: skipped: the label `%s` is on this pull request (%s; no setting of the repository protects it); "
                   "the change touches %s" % (exempt[0], WHO, ", ".join(product[:5]))]
    shown = ", ".join(product[:3]) + (" and %d more" % (len(product) - 3) if len(product) > 3 else "")
    labelled = ("; a change that alters no behaviour (a release pull request too) carries the label `%s` and one that adds a surface with no "
                "boundary on main carries `%s`: %s" % (LABEL, NEW_SURFACE, WHO))
    fix = ("add a test that fails on main's code by an assertion and passes on this pull request (a collection error, a missing name or "
           "a pass is no proof)" + labelled)
    import_fix = ("add a test of the nearest boundary that exists on main (entry point, CLI, public call) that fails by assertion there; "
                  "if none exists, the pm sets the label %s (%s)" % (NEW_SURFACE, WHO))
    ids = added_or_changed_tests(root, merge_base, head, rows)
    if not ids:
        return 1, [_line(product[0], "this pull request changes the product (%s) and adds or changes no test function under tests/" % shown, fix)]
    names = [i for i, _, _ in ids]
    outcomes, note = run_on_main(root, merge_base, head, rows, names, python, junit_out)
    got = [(i, outcomes.get(i, "not run")) for i in names]
    tally = ", ".join("%d %s" % (sum(1 for _, o in got if o == k), k) for k in dict.fromkeys(o for _, o in got))
    seen = "; ".join("%s: %s" % x for x in got[:SHOWN]) + ("; and %d more (%s)" % (len(got) - SHOWN, tally) if len(got) > SHOWN else "")
    proofs = [i for i in names if outcomes.get(i) == "failed"]
    import_only = all(o in ("import-error", "not run", "not collected") for _, o in got)
    if proofs:
        return 0, ["OK %s: it fails on main's code %s (as required)" % (i, merge_base[:12]) for i in proofs]
    where = "%s:%d" % (names[0].split("::", 1)[0], ids[0][1])
    return 1, [_line(where, "this pull request changes the product (%s) and none of its %d added or changed test(s) fails by assertion on "
                     "main's code %s; the node ids run and their outcomes on main: %s (%s)" % (shown, len(names), merge_base[:12], seen, note),
                     import_fix if import_only else fix)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--base", required=True, help="the commit the pull request is made against")
    ap.add_argument("--head", required=True, help="the commit of the pull request")
    ap.add_argument("--labels", default=os.environ.get("LABELS"), help="a JSON list of the label names (default: $LABELS)")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--junit", default=None, help="where to write the junit of the runs on main (one file, every module)")
    args = ap.parse_args(argv)
    try:
        code, lines = check(Path(args.root).resolve(), args.base, args.head, parse_labels(args.labels), args.python, args.junit)
    except CannotJudge as exc:
        print("ci_red_on_main: cannot judge: %s" % exc, file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())

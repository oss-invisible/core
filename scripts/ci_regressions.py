#!/usr/bin/env python3
"""CI regressions - the registry of regression tests and its checker (stdlib only, Python >= 3.11).

Rule ci-14: every defect that was seen once is closed by a test that failed on the old code, and that test is on a list nobody can
shorten. Each repository has its own registry (the wrapper and the core: ci/regressions.json; the series: tools/regressions.json), a JSON
array with one row per regression test, in the repository where the test lives (its fix may be in another one). The checker is shared:
every repository reads it from the core's main, with its own registry of main, so the judge is never the branch being judged.

A row:

    {"test": "<id>", "os": ["linux", "windows"], "why_os": "<why a narrower list>", "defect": "<one line>",
     "fix": "<owner>/<repo>@<40 hex>", "pr": "<owner>/<repo>#<digits>", "added": "YYYY-MM-DD",
     "support": ["<path of a file of the head>", ...],
     "replaced": {"old": "<old id>", "why": "<one line>", "pr": "<owner>/<repo>#<digits>"}}

A row carries its proof in one of these ways, and the proof is made by the `regressions-prove` job of the pull request that adds the row
(see `prove` below), never by a person:
  - a pytest row that the parent of its fix can run carries none: the job checks out the parent of the row's fix, runs the test there and
    requires it to FAIL BY ASSERTION in the call phase (see `prove`). A `tree:` or `node:` row carries none either (a `node:` row is proved
    by assertion too). `check` refuses `red_on_old` and `red_kind` in a NEW row (a row that main's registry does not have) of the `tree:` and
    `node:` kinds, and in a pytest row that carries only one of them or a `red_kind` other than "test-on-base". The older rows (the ones
    already on main when that job began) hold them as history, both or neither, and keep them;
  - a pytest row that the parent cannot run is STRUCTURAL, in three cases only: (a) the test is an e2e (it carries the marker
    `pytest.mark.e2e`, on its function, its class or its module); (b) its `fix` is in another repository than the one the row sits in;
    (c) the test imports a module that the fix itself adds and that `support` does not cover. Such a row carries `red_on_old` (the URL of a
    run in which the test failed on the old code, `<owner>/<repo>/actions/runs/<digits>[/job/<digits>]`) and `red_kind` "test-on-base",
    and `prove` checks that the run exists (see `prove`); a pytest row that the parent can run and that carries them is red;
  - a `gtest:` or `xpcshell:` row (the engine's tests run on a build, not on a parent worktree) carries `red_on_old` (the URL of a red run,
    `<owner>/<repo>/actions/runs/<digits>[/job/<digits>]`) and `red_kind` "test-on-base": a run of the series from before the fix in
    which the test failed. `check` requires both in a NEW row; the job checks them against the GitHub API (see `prove`);
  - a `compile:` row carries `red_on_old` (the run URL WITH `/job/<digits>`), `red_kind` "compile-on-base" and `error` (the exact compiler
    error line, one line): the compiler flag is the guard, the job log of the old code is the proof. `check` requires all three, in any row.
`red_kind` is `test-on-base`, `defect-run` (history only) or `compile-on-base`.

`os` and `why_os` and `replaced` are optional; `os` defaults to both, and a list narrower than both needs a non-empty `why_os`.
`support` is optional and only for a pytest row: a non-empty list of paths (POSIX form, relative to the repository, no duplicates, no `..`,
no `\\`, no component called `src`, never the test file itself) of files that the test needs beside itself on the parent (a helper of its
folder, a conftest.py) and that the fix changes or adds. Only the test file and these paths are copied from the head onto the parent's
tree; every other file of the parent stays as the parent has it.
A test id is one of: a pytest node id (`tests/test_x.py::test_y`, a parametrized `[..]` allowed; the file may be in any folder, such as
`tools/tests/` or `scripts/ci/`), `tree:<path>::<name>` (pytest in another tree), `gtest:<Suite>.<Name>`, `xpcshell:<path>`,
`compile:<flag>:<what>` (a guard that is a compiler flag, such as `compile:thread-safety-analysis:StealthBundleFileCache`),
`node:<tree path>[#<title>]` (a Juggler test run with `node --test`: a path `[\\w./-]+\\.m?js` and, after `#`, the free text of the title of
one test in it; without a title every test of the file counts).

    ci_regressions.py check --registry R [--main-registry M] [--root DIR] [--suites FILE] [--python PY] [--tree-root DIR]
                            [--declared FILE ...]
        schema (every field, no duplicate id); the registry only grows against M (a row of M is in R with every field equal; the one
        exception is a row whose `test` changed, when R's row has `replaced.old` equal to M's test, every other field equal, and the old
        id is no longer collected - only pytest ids and tree: ids can be checked for that, the other kinds are accepted); when M does
        not exist (the file is not on main yet) the check says so in its OK line and skips this; a `node:` row must have `os` exactly
        ["linux"] and a `why_os` (the node junit of a candidate exists for Linux only), and its file must resolve under --root: the tree path
        itself (the form "tree"), or else the one file `<folder>/src/<tree path>` (the form "series": a patch series keeps a tree path under
        `<folder>/src/`, so `juggler/tests/x.test.mjs` is `automation/juggler/src/juggler/tests/x.test.mjs`; the `src` folders are the first
        one called `src` on every path, with .git and node_modules skipped). No file or several is red. In the form "series" the tree path must
        start with `juggler/`: a series runs its node tests only under juggler/, so a row outside it would never have a result and is red.
        Every path of a row's `support` must be a file under --root. A NEW pytest row carries `red_on_old` and `red_kind` together, with
        `red_kind` "test-on-base", or neither (`prove` decides whether it needs them); a NEW `tree:` or `node:` row carries neither.
        The title is not checked (it cannot be collected without running the test); every pytest id is collected by ONE
        `PY -m pytest --collect-only` run from --root (a parametrized row without brackets matches its cases; when pytest aborts on ids
        it does not know, those ids are red and the run is repeated for the rest, so one problem never hides another); tree: ids are
        collected the same way in --tree-root when it is given; gtest: and xpcshell: ids (the text after the prefix) must appear as a
        substring of at least one --declared file when any is given (a compile: id is declared nowhere: its flag is its guard); when --suites is given (rows with a "tests" list of files or node
        ids, like ci/required-suites.json) every pytest row must be covered by an entry of some suite: the file itself, a node id that
        is a prefix of the row (the row itself, or followed by `::` or `[`), or a directory entry ending with `/`.

    ci_regressions.py candidate --registry PATH[=PREFIX] [--registry ...] --junit-dir DIR --os linux|windows [--due-in OWNER/REPO=GITDIR ...]
                                [--renames MAIN=BRANCH ...]
        every row whose `os` holds --os must have a result in the junit files under DIR (every *.xml, recursively, and every *.json that is a gtest report: a `testsuites` list, as `GTEST_OUTPUT=json:` writes it; a failed, skipped or not run testcase is not a pass), and every case of
        it must have passed. A `compile:` row has no junit case: the guard is the compiler flag of the build, so a due compile row is
        printed by name ("<test>: guarded by the build (compiled with -<flag>; not counted)"), is not counted as passed, and a build that
        failed makes the run red without this command. A pytest id matches the node id of a case (a row without brackets also matches the cases
        `<id>[...]`); a tree: id matches after the prefix is cut; `gtest:Suite.Name` and `xpcshell:path` match a testcase whose
        `<classname>.<name>` or whose `name` equals the text after the prefix; `node:<path>[#<title>]` matches the testcases of the junit file
        whose path under --junit-dir ends with `junit-node/<path>.xml` (the `checks` job writes one per test file, Linux only), all of them
        or, with a title, those whose `name` equals it (PREFIX does not apply). --registry PATH=PREFIX: every pytest or tree: id of
        that registry is looked up as PREFIX + id, wherever its fix is (the junit of a series that runs several trees names the files
        under a folder). A missing result, a failure, a skip or a rerun is red.

        --due-in names, for each repository, the checkout (GITDIR, a git repository) of the commit this run uses: the core at its ref, the
        wrapper at the commit of the plan, the series at its sha. A row is DUE when its `fix` (owner/repo@sha) is equal to, or an ancestor of,
        HEAD of the GITDIR given for that owner/repo (`git merge-base --is-ancestor`); a due row is judged exactly as above. A row that is not
        due is printed by name ("<test>: not due in this run: <repo> at <sha12> does not contain the fix <sha12>"), is never counted as
        passed and does not make the run red: the run does not contain the code that the test proves. What cannot be decided is red, never
        "not due": --due-in is used and the row's repository has none; the GITDIR is not a git repository or has no HEAD; the fix commit does
        not exist in its repository (a typo, a lost commit); the clone is shallow (`git rev-parse --is-shallow-repository`) and does not
        hold the fix, or holds it without it being an ancestor of HEAD (a shallow history proves an ancestry, never its absence).
        Without --due-in every row is due, as before.

        --renames MAIN=BRANCH (repeatable) gives, for a --registry of main, the registry of the branch for the same repository; MAIN is
        exactly the PATH (no prefix) of one of the --registry, and a MAIN that is none of them is a usage error (exit 2), as is a repeated
        MAIN. A row X of main that the branch renamed is judged by the result of its heir Y: the row of BRANCH whose `replaced.old` is X,
        with every other field equal to X (`check`'s own rule, `heir_of`, applied here again: the candidate does not trust the checks job)
        and a well formed `replaced`. The result of Y is looked up with the prefix of the registry of X, and Y must have one and pass,
        exactly as X would ("no result in this candidate for <Y>, the heir of <X>" when it has none). A row that replaces X and changed
        another field is no heir: X is judged by itself, so it has no result and is red, and the line says why the heir was refused. A
        row of BRANCH that renames no row of main changes nothing in the judgment. A BRANCH that is missing or not a valid registry is
        red, never "no rename".

    ci_regressions.py ids --registry R --os linux|windows [--kind pytest]
        prints, one per line and in the order of the registry, the `test` id of every row of R whose `os` holds --os (both when the row
        has none) and whose id is a plain pytest node id (not `tree:`, `gtest:`, `xpcshell:`, `compile:` or `node:`; the kind is the one `check`
        reads): a CI job runs exactly those rows with pytest, so the ids come from the registry through the checker and never from a list
        in a workflow. The registry goes through the same row reader and schema check as `check`: one that fails it is an error (the
        problems on stderr, exit 2), never an empty list. No row for the system prints nothing on stdout and says "0 pytest rows for <os>"
        on stderr (exit 0).

    ci_regressions.py prove --registry R --main-registry M --repo OWNER/REPO [--root DIR] [--python PY] [--junit OUT] [--os linux|windows]
                            [--event-pr OWNER/REPO#N] [--start-list FILE]
        the proof that a new row is red on old, made by GitHub and not by a person. --main-registry is the registry of the BASE OF THE EVENT
        (the caller passes the right one). The rows of R whose test id is not in M (a row of a rename that carries `replaced.old` of M is the
        old row, not a new one) are the new rows. Each new row is judged in this order, and the first rule that holds decides:
          1. its id is in the start list (--start-list FILE, see `start-list`): it is green and is not run again (`<test>: in the start
             list (proof: <pr>[, <red_on_old>])`). The file must be a JSON array of objects whose `test` is a string, with no id twice; any
             other file is red;
          2. --event-pr is given and the row's `pr` is another one: the row is not born in this event, and it is green only when that pull
             request (`<owner>/<repo>#<N>`, it may be in another repository) is merged (`gh api repos/<o>/<r>/pulls/<N>`: `merged_at` is not
             null) and its head commit (`head.sha`) has check-runs (`gh api --paginate repos/<o>/<r>/commits/<sha>/check-runs`) whose name
             holds `regressions-prove`, at least one, and every one with `conclusion` "success"; and that pull request must have ADDED the row:
             among its files (`gh api --paginate repos/<o>/<r>/pulls/<N>/files`) the one whose `filename` is the registry (its path from the
             root, `ci/regressions.json` when the registry is not under --root) has `status` added or modified and a `patch` with a line that
             starts with `+` and whose text, without the leading spaces, starts with `"test": ` and the id as JSON (a `"old":` line of a
             `replaced` is not one) and NO line that starts with `-` and has the same text (a row that the patch removes and adds again, in a
             rename, a reorder or a rewrite, was already there: it is not a birth, and the message says so); a pull request that does not touch
             the registry, a patch that is missing (too big) or an answer that is not the JSON of the API is red. Anything else, or a `gh` that fails, is red;
          3. otherwise the row is born here (no --event-pr, or the same `pr`) and is proved as follows. First of all, whatever its kind, a
             row whose `fix` is in another repository than --repo needs that fix to exist: `gh api repos/<fix repo>/commits/<sha>` must answer
             with that `sha` (in lower case), and a row that carries `red_on_old` must cite a run of the fix's repository or of --repo, the one that carries
             the registry (the letters of the name do not matter: "the run cited by red_on_old is of <X>, neither the repository of the fix (<Y>) nor the
             one of the registry (<Z>)"); else it is red, before anything below.
        PYTEST ROW (`PROVE_RULE`). First the structural cases decide (see the rows above): (a) the test carries `pytest.mark.e2e` (an `ast`
        reading of the test file of the head: the names after the file (`Class::function`, whole), without `[..]`, on the function, its class or the module's
        `pytestmark`, also through a name that the module assigns to the marker at its top level: `e2e = pytest.mark.e2e`, then `@e2e` or
        `pytestmark = e2e` or `pytestmark = [e2e, ...]`; the name of the file does not count), (b) the owner/repo of the fix is not --repo (case does not matter), (c) the test
        file imports (`import` and `from .. import`, nested or relative) a module that the fix adds (status A of `git diff --name-status
        --no-renames <fix>^ <fix>`; a dotted name is `a/b.py` or `a/b/__init__.py` from the root, from `src/` and from the folder of the
        test) and `support` does not name it. A structural row without `red_on_old` is red and says which case it is; one with `red_on_old`
        is green when `gh api repos/<owner>/<repo>/actions/runs/<N>` answers with that `id` (and, for a URL with `/job/<M>`, the job exists
        and belongs to the run): `OK <test>: red_on_old <url> exists (<case>)`; nothing else is checked. A pytest row that is NOT structural
        and carries `red_on_old` is red ("remove red_on_old and red_kind"). A row that is not structural is run on the parent of its fix:
        `git worktree add` a temporary tree at `<fix>^` (a sha the clone lacks is fetched; a sha that cannot be found is red). The tree is
        the parent's own, and only the test file and the paths of `support` are copied into it from the head (each path of `support` must
        exist in the head and be a file that the fix changes or adds, else the row is red); every other file, helpers and conftest.py
        included, is the parent's version, so a file that the fix changes, or that the head changed after the fix, is not the head's.
        The one test id runs with PY from the root of the temporary tree as the working directory, with PYTHONPATH=<tree>/src when the tree
        has a src/ folder (the parent's code is what the test imports) followed by a folder outside the tree that holds the plugin below,
        and `-o addopts=`. The run is judged by a pytest plugin that the script writes (a constant of this file, loaded with `-p`), not by
        the exit code: its `pytest_runtest_makereport` and `pytest_collectreport` hooks write a JSON report of every failure (phase, type,
        first message). The row is PROVED if and only if at least one failure is an `AssertionError` that the TEST raises or a `pytest.fail`, in the
        CALL phase, and there is no other failure or error anywhere (a parametrized case that raises something else counts). An `AssertionError` is
        the test's only when the entry of its traceback that raises it (the last) is not under the `src/` of the tree being run and not in an installed
        `invisible_core`: an `assert` of the code under test is no proof, it is "other" and the line says that the assert is the product's, not the
        test's (`pytest.fail` is always the test's). Any other thing is
        red: another exception in the call phase ("not a proof: on the parent <sha12> the test raised <Type> in the call phase, not an
        assertion"), an error of setup, teardown or collection or import ("not a proof: an error in <setup|teardown|collection>"), a skip
        or an xfail, a test that passes ("this test does not prove the defect"), a test that did not run, a timeout, a run that left no
        report ("no proof: the run left no report", with the tail of the output). A test that needs a fixture which the parent's conftest
        does not define has its own line ("the test needs fixture X, which the parent's conftest does not define"). When the red is an
        error of collection or import and the fix ADDS files under the folder of the tests (the folder of the test file, or the `tests/`
        folder that holds it), the line lists them and says that one that is only scaffolding of the test is named in `support` (an ImportError
        in the call phase too). When the
        failure comes from an installed `invisible_core` (a frame of the traceback in a path with `invisible_core` outside the `src/` of the
        tree, or an ImportError that names it) the line adds "the parent wants another core: this row is only proved in the round in
        which it is born". A tree whose own `src/` holds `invisible_core` is the core's repository, and its code is not another core: its
        frames, and its ImportErrors that name `invisible_core`, add nothing. A `support` path is checked before the row is sorted as
        structural or not (on every road: parent run, e2e with red_on_old): one with a component called `src` is red first of all (the code under
        test is never copied from the head), and it must be a file of the head and, when the fix is in this repository, a file that the fix changes or adds.
        OTHER ROWS. A row whose fix is in another repository (and exists there, see 3.) is listed as proved by that repository's pull request and is not red. A
        `tree:` id cannot be proved here and is red. A `node:` row in the form "tree" is proved on the same parent worktree: the file of
        the row (resolved in the head as `check` does) is copied into it from the head, with the ES modules it imports by a relative
        specifier (`from './x.mjs'`, `import './x.mjs'`, `import('./x.mjs')`) inside its own folder (widened to its `tests/` folder),
        transitively, and never a file that the fix commit changes other than the test file (a helper the fix adds is red). A `node:` row in
        the form "series" is proved in the tree that the series runs its node tests in, where `juggler/` is the union of every
        `<folder>/src/juggler/` (a test may read from disk a file that sits in the `src` of another folder). That tree is built apart from
        the worktree: `juggler/` of the parent, one file per path. A path held by two or more folders is red, whatever the folders, with
        the path and every folder in the line (the tree has one file per path); the head is checked the same way. The test file and its ES
        modules come from the head, resolved by tree path in the union of the head, and are written over the parent's version; a file that
        the fix commit changes is not copied (its series path is mapped to the tree path), and a helper the fix adds is red against the union
        of the parent. `node --test --test-reporter=junit` runs it from the root of the tree (the root of the union for the form "series",
        with the tree path as the argument; `node` on the PATH; none is red), with `--test-name-pattern` set to the exact title when the row
        has one. It is proved only when at least one testcase FAILED BY ASSERTION (its failure holds `ERR_ASSERTION` or `AssertionError`).
        Every test passing is red ("this test does not prove the defect"); any other failure (a module not found, a ReferenceError, a
        missing file, a timeout, no testcase) is red with "no proof" and the first lines of the failure. A `gtest:` or `xpcshell:` row is
        proved through the GitHub API with `gh` (on every runner; GH_TOKEN with `actions: read`), from
        its `red_on_old` run `<owner>/<repo>/actions/runs/N[/job/M]`, and BOTH must hold: (a) a junit artifact of run N (a name that starts
        `junitpart-` or `junit-`; listed by `gh api repos/<owner>/<repo>/actions/runs/N/artifacts`, downloaded by `gh run download N -R
        <owner>/<repo> -n <name>`) holds a testcase of the row's id, matched as `candidate` matches it, and that testcase failed, and the
        artifact is one OF THE SYSTEM BEING PROVED: with --os X only an artifact whose name names X proves the row (a name with the word
        `win` or `windows` names windows, `linux` names linux, the words split at - and _: junitpart-gtest-red-on-old-win-x86_64,
        junitpart-gtest-red-on-old-linux-x86_64); an artifact whose name names no system proves nothing; with no --os each system in the
        row's own `os` (both when it has none) needs its own failed case in an artifact of that system, so a Linux artifact never proves
        the Windows leg. A system without one is red with a line that says where (row, run), what (no failed case in an artifact of <os>,
        and the artifacts read) and the fix (point red_on_old at a run whose <os> junit holds the failed case); (b) the
        run's series commit (`series_commit` in release-plan.json of its `release-plan` artifact) does not contain the fix:
        `git merge-base --is-ancestor <fix> <series_commit>` is false in --root (a commit the clone lacks is fetched, a shallow clone is
        deepened). A `compile:` row is proved the same way for (b), and its job (`/job/M`, required) has a log
        (`gh api repos/<owner>/<repo>/actions/jobs/M/logs`) that contains the row's `error` verbatim, and is a job OF THE SYSTEM BEING
        PROVED: the system comes from the job's own `labels` (the runs-on labels in `gh api repos/<owner>/<repo>/actions/jobs/M`), never
        from its name; the words of a label (split at non-alphanumerics) `win` or `windows` name windows, `linux` or `ubuntu` name linux
        (`latitude-46600227913-1-win-x86_64`, `ubuntu-24.04`, `windows-latest`); with --os X the job must be of X, with no --os of one of
        the row's `os`; labels that are empty, name no system or name both are red, with the labels read in the line. Whenever red_on_old names /job/M, `gh api
        repos/<owner>/<repo>/actions/jobs/M` must give run_id N: a job of another run is red. What cannot be decided is red: no
        such artifact, no matching case, a case that passed, a fix that the series commit contains, a gh or git that fails, a row without
        its fields. --os keeps only the rows whose `os` holds it (a row of the other system is not listed). One junit case per
        proved row goes to --junit (classname `regressions-prove`, a failure when red). The temporary trees are always removed. Exit 1
        when any row is red; with no new row it prints `OK ... no new row` and exits 0.

    ci_regressions.py start-list --registry R --main-registry M --out FILE
        writes, once, the start list of a round: a JSON array, in the order of R, of `{"test", "fix", "pr"[, "red_on_old"]}` for each row
        of R that M does not have (the same new rows as `prove`), with an indent of one space and a newline at the end, so that the bytes
        are the same on every run. `prove --start-list FILE` then does not run these rows again.

Every problem prints one line and the exit is 1; one `OK` line and exit 0 otherwise; a bad usage exits 2:

    FAIL <where>: <what>. Fix: <how>. Rule: ci-14 regression registry
"""
from __future__ import annotations

import argparse
import ast
import datetime
import json
import os
import posixpath
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_skips  # noqa: E402 - the judge's reader, from this file's own folder

RULE = "ci-14 regression registry"
OSES = ("linux", "windows")
KEYS = {"test", "os", "why_os", "defect", "fix", "red_on_old", "red_kind", "error", "pr", "added", "support", "replaced"}
REQUIRED = ("test", "defect", "fix", "pr", "added")
HISTORY = ("red_on_old", "red_kind")  # a NEW tree: or node: row carries neither (the parent-worktree proof is its proof); a NEW gtest:/xpcshell: row carries both; a NEW pytest row both (a structural one) or neither
# the rule by which `prove` judges a pytest row; the job of the wrapper looks for this name to know that main's judge has the rule
PROVE_RULE = "assertion-in-call-phase; parent-tree-plus-support; red_on_old-structural; event-base"
RED_KINDS = ("test-on-base", "defect-run", "compile-on-base")
_PYTEST = re.compile(r"^[\w./-]+\.py::\S+$")
_TREE = re.compile(r"^tree:[\w./-]+\.py::\S+$")
_GTEST = re.compile(r"^gtest:\w+\.[\w/]+$")
_XPC = re.compile(r"^xpcshell:[\w./-]+$")
_COMPILE = re.compile(r"^compile:[\w=+.-]+:[\w./-]+$")
_NODE = re.compile(r"^node:[\w./-]+\.m?js(?:#[^\n]+)?\Z")
_FIX = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")
_RUN = re.compile(r"^[\w.-]+/[\w.-]+/actions/runs/\d+(/job/\d+)?$")
_PR = re.compile(r"^[\w.-]+/[\w.-]+#\d+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _line(where: str, what: str, fix: str) -> str:
    return "FAIL %s: %s. Fix: %s. Rule: %s" % (where, what, fix, RULE)


def kind_of(test: object) -> str | None:
    if not isinstance(test, str):
        return None
    if _PYTEST.match(test):
        return "pytest"
    for name, rx in (("tree", _TREE), ("gtest", _GTEST), ("xpcshell", _XPC), ("compile", _COMPILE), ("node", _NODE)):
        if rx.match(test):
            return name
    return None


def node_path(test: str) -> str:
    """The tree path of a `node:<path>[#<title>]` id."""
    return test[len("node:"):].partition("#")[0]


def node_title(test: str) -> str | None:
    """The title of a `node:<path>#<title>` id, or None when it has none."""
    return test.partition("#")[2] or None


def _series_src_dirs(root: Path) -> list[str]:
    """The `src` folders of a patch series under `root`, as sorted paths relative to `root`: on every path the first folder called `src`. The
    search does not go below a `src` it found (a Rust crate has other `src/` folders further down) and skips .git and node_modules."""
    found: list[str] = []
    for here, dirs, _files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
        if "src" in dirs:
            dirs.remove("src")
            found.append((Path(here) / "src").relative_to(root).as_posix())
    return sorted(found)


def resolve_node_file(root: Path, path: str) -> tuple[str | None, str]:
    """(the file of a node: row as a path relative to `root`, "") or (None, what was found). The tree path itself when it is a file under
    `root` (the form "tree"); otherwise the one file `<folder>/src/<path>` (the form "series": a patch series keeps a tree path under
    `<folder>/src/`, the `src` folders being those of `_series_src_dirs`). A series runs its node tests only under juggler/, so in the form
    "series" a path whose first segment is not `juggler` is no result either."""
    if (root / path).is_file():
        return path, ""
    found = [src + "/" + path for src in _series_src_dirs(root) if (root / src / path).is_file()]
    if len(found) == 1:
        if path.split("/", 1)[0] != "juggler":
            return None, ("%s is a file of a series (%s), and a series runs its node tests only under juggler/ (checks.yml of the series, "
                          "job `tree`: `for f in juggler/tests/*.test.mjs`), so a node: row outside juggler/ would never have a result"
                          % (path, found[0]))
        return found[0], ""
    if not found:
        return None, "%s is not a file of the checkout, and no file <folder>/src/%s is" % (path, path)
    return None, "%s is ambiguous: %d files match <folder>/src/%s (%s)" % (path, len(found), path, ", ".join(sorted(found)))


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and "\n" not in value


# ---------------------------------------------------------------- the registry


def validate_row(row: object, where: str) -> list[str]:
    if not isinstance(row, dict):
        return [_line(where, "the row is not an object", "write the row as a JSON object with the fields of the format")]
    out: list[str] = []
    for key in sorted(set(row) - KEYS):
        out.append(_line(where, "unknown field %r" % key, "remove it; the format has only %s" % ", ".join(sorted(KEYS))))
    for key in REQUIRED:
        if key not in row:
            out.append(_line(where, "field %r is missing" % key, "add it"))
    test = row.get("test")
    if "test" in row and kind_of(test) is None:
        out.append(_line(where, "field 'test' is not a test id (%r)" % (test,),
                         "use tests/test_x.py::test_y, tree:<path>::<name>, gtest:<Suite>.<Name>, xpcshell:<path>, compile:<flag>:<what> or node:<path>[#<title>]"))
    if "defect" in row and not _text(row["defect"]):
        out.append(_line(where, "field 'defect' is empty or not one line", "write the defect in one line"))
    for key, rx, form in (("fix", _FIX, "<owner>/<repo>@<40 hex>"), ("red_on_old", _RUN, "<owner>/<repo>/actions/runs/<digits>[/job/<digits>]"),
                          ("pr", _PR, "<owner>/<repo>#<digits>")):
        if key in row and not (isinstance(row[key], str) and rx.match(row[key])):
            out.append(_line(where, "field %r is not of the form %s (%r)" % (key, form, row[key]), "write it as %s" % form))
    if "red_kind" in row and row["red_kind"] not in RED_KINDS:
        out.append(_line(where, "field 'red_kind' is %r" % (row["red_kind"],), "use one of %s" % ", ".join(RED_KINDS)))
    if ("red_on_old" in row) != ("red_kind" in row):
        out.append(_line(where, "a row holds red_on_old and red_kind together, and here only %s is present" % ("red_on_old" if "red_on_old" in row else "red_kind"),
                         "restore the other one as it is on main, or remove both if the row is new"))
    if kind_of(test) == "compile":
        missing = [k for k in ("red_on_old", "red_kind", "error") if k not in row]
        if missing:
            out.append(_line(where, "a compile row needs %s" % ", ".join(missing),
                             "add them: the run URL of the red job (with /job/<digits>), red_kind \"compile-on-base\" and the exact compiler error line"))
        if isinstance(row.get("red_on_old"), str) and _RUN.match(row["red_on_old"]) and "/job/" not in row["red_on_old"]:
            out.append(_line(where, "field 'red_on_old' of a compile row names no job (%r)" % (row["red_on_old"],),
                             "write <owner>/<repo>/actions/runs/<digits>/job/<digits>, the job whose log holds the error"))
        if "red_kind" in row and row["red_kind"] in RED_KINDS and row["red_kind"] != "compile-on-base":
            out.append(_line(where, "field 'red_kind' of a compile row is %r" % (row["red_kind"],), "use compile-on-base"))
        if "error" in row and not _text(row["error"]):
            out.append(_line(where, "field 'error' is empty or not one line", "write the exact compiler error line, as the job log prints it"))
    else:
        if "error" in row:
            out.append(_line(where, "field 'error' is only for a compile: row", "remove it"))
        if row.get("red_kind") == "compile-on-base":
            out.append(_line(where, "red_kind compile-on-base is only for a compile: row", "use test-on-base or defect-run"))
    if "added" in row:
        added = row["added"]
        ok = isinstance(added, str) and bool(_DATE.match(added))
        if ok:
            try:
                datetime.date.fromisoformat(added)
            except ValueError:
                ok = False
        if not ok:
            out.append(_line(where, "field 'added' is not a date YYYY-MM-DD (%r)" % (added,), "write the day the row was added"))
    both = True
    if "os" in row:
        value = row["os"]
        if not (isinstance(value, list) and value and all(v in OSES for v in value) and len(set(value)) == len(value)):
            out.append(_line(where, "field 'os' is not a non-empty list of linux and windows (%r)" % (value,),
                             "write [\"linux\", \"windows\"] or one of them"))
            both = True
        else:
            both = set(value) == set(OSES)
    if not both and not _text(row.get("why_os")):
        out.append(_line(where, "'os' is narrower than linux and windows and 'why_os' is missing or empty",
                         "write in 'why_os' why the test cannot run on the other system"))
    if "why_os" in row and not isinstance(row["why_os"], str):
        out.append(_line(where, "field 'why_os' is not a string", "write a one-line reason"))
    if "replaced" in row:
        rep = row["replaced"]
        if not (isinstance(rep, dict) and set(rep) == {"old", "why", "pr"}):
            out.append(_line(where, "field 'replaced' is not an object with old, why and pr", "write {\"old\": ..., \"why\": ..., \"pr\": ...}"))
        else:
            if kind_of(rep["old"]) is None:
                out.append(_line(where, "replaced.old is not a test id (%r)" % (rep["old"],), "write the id the row had before"))
            if not _text(rep["why"]):
                out.append(_line(where, "replaced.why is empty or not one line", "say in one line why the test was replaced"))
            if not (isinstance(rep["pr"], str) and _PR.match(rep["pr"])):
                out.append(_line(where, "replaced.pr is not of the form <owner>/<repo>#<digits>", "write the pull request that replaced it"))
    if "support" in row:
        out.extend(_support_problems(row, where))
    return out


def _support_in_src(path: str) -> tuple[str, str]:
    """(what, what to do) for a `support` path with a component called `src`: the code under test is never copied from the head onto the parent. One
    text for the row reader (`_support_problems`) and for the proof (`_support_red`)."""
    return ("support path %r is under src/: the code under test is never copied from the head" % path,
            "remove it; the parent's own src/ is the old code the test must fail on")


def _support_problems(row: dict, where: str) -> list[str]:
    """The problems of the optional `support` field of a row: a non-empty list of distinct paths in POSIX form, relative, without `..` and
    `\\`, with no component called `src`, never the test file itself, and only for a pytest row."""
    value = row["support"]
    out: list[str] = []
    if kind_of(row.get("test")) != "pytest":
        out.append(_line(where, "field 'support' is only for a pytest row", "remove it"))
    if not (isinstance(value, list) and value and all(isinstance(p, str) and p for p in value)):
        out.append(_line(where, "field 'support' is not a non-empty list of paths (%r)" % (value,),
                         "write the files of the head that the test needs beside itself, such as [\"tests/_helper.py\"]"))
        return out
    test_file = row["test"].split("::", 1)[0] if isinstance(row.get("test"), str) else None
    for dup in sorted({p for p in value if value.count(p) > 1}):
        out.append(_line(where, "support names %s more than once" % dup, "name each path once"))
    for path in dict.fromkeys(value):
        parts = path.split("/")
        if "\\" in path:
            out.append(_line(where, "support path %r holds a backslash" % path, "write the path in POSIX form, with /"))
        elif path.startswith("/") or re.match(r"^[A-Za-z]:", path):
            out.append(_line(where, "support path %r is not relative to the repository" % path, "write the path from the root of the repository"))
        elif ".." in parts:
            out.append(_line(where, "support path %r holds .." % path, "write the path from the root of the repository, without .."))
        elif posixpath.normpath(path) != path:
            out.append(_line(where, "support path %r is not in its plain form (%s)" % (path, posixpath.normpath(path)), "write it as %s" % posixpath.normpath(path)))
        elif "src" in parts:
            out.append(_line(where, *_support_in_src(path)))
        elif path == test_file:
            out.append(_line(where, "support names the test file itself (%s)" % path, "remove it: the test file is always copied"))
    return out


def load_registry(path: str, label: str | None = None) -> tuple[list[dict] | None, list[str]]:
    """(rows, problems); rows is None when the file cannot be used at all."""
    label = label or str(path)
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, [_line(label, "the registry is missing or not valid JSON (%s)" % exc, "it must be a JSON array of rows")]
    if not isinstance(data, list):
        return None, [_line(label, "the registry is not a JSON array", "write one row per regression test inside [ ]")]
    problems: list[str] = []
    seen: set[str] = set()
    for i, row in enumerate(data, 1):
        name = row.get("test") if isinstance(row, dict) else None
        where = "%s row %d%s" % (label, i, " (%s)" % name if isinstance(name, str) else "")
        problems.extend(validate_row(row, where))
        if isinstance(name, str):
            if name in seen:
                problems.append(_line(where, "the test id appears twice", "keep one row per test"))
            seen.add(name)
    return [r for r in data if isinstance(r, dict)], problems


def _oses(row: dict) -> list[str]:
    value = row.get("os")
    return list(value) if isinstance(value, list) and value else list(OSES)


# ---------------------------------------------------------------- collection


def _split(test: str) -> str:
    """The id a pytest run takes: the id itself, or what follows `tree:`."""
    return test[len("tree:"):] if test.startswith("tree:") else test


def _matches_collected(test: str, collected: set[str]) -> bool:
    return test in collected or ("[" not in test and any(c.startswith(test + "[") for c in collected))


def _run_collect(args: list[str], python: str, cwd: Path) -> subprocess.CompletedProcess | None:
    cmd = [python, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "-o", "addopts=", "--rootdir", str(cwd), *args]
    try:
        return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    except OSError:
        return None


def collect(ids: list[str], python: str, cwd: Path) -> tuple[set[str], set[str], list[str]]:
    """(the node ids collected, the ids pytest reported as not found, errors).

    ONE run `python -m pytest --collect-only -q` for all the ids. pytest aborts the whole run when it does not know one of them
    (`ERROR: not found: ...`, exit 4): those ids are noted and the run is repeated without them, so the others are still judged.
    pytest prints a parametrized id without its [..]: the bracketed ids of that test are then run one by one."""
    args = sorted(set(ids))
    missing: set[str] = set()
    found: set[str] = set()
    errors: list[str] = []
    for _ in range(len(ids) + 2):
        if not args:
            return found, missing, errors
        run = _run_collect(args, python, cwd)
        if run is None:
            return found, missing, errors + ["could not run %s" % python]
        text = run.stdout + chr(10) + run.stderr
        if run.returncode in (0, 5):
            found |= {ln.strip() for ln in run.stdout.splitlines() if re.match(r"^[^\s:]+\.py::\S", ln.strip())}
            return found, missing, errors
        gone: set[str] = set()
        suspects: set[str] = set()
        for ln in text.splitlines():
            m = re.match(r"^ERROR: (?:file or directory )?not found: (.+)$", ln.strip())
            if not m:
                continue
            tail = m.group(1).replace("\\", "/")
            for a in args:
                if tail == a or tail.endswith("/" + a):
                    gone.add(a)
                elif "[" in a and (tail == a.split("[", 1)[0] or tail.endswith("/" + a.split("[", 1)[0])):
                    suspects.add(a)
        if not gone and not suspects:
            last = [ln for ln in text.splitlines() if ln.strip()][-3:]
            return found, missing, errors + ["pytest could not collect (exit %d): %s" % (run.returncode, " | ".join(last))]
        for a in sorted(suspects - gone):
            alone = _run_collect([a], python, cwd)
            if alone is not None and alone.returncode in (0, 5):
                found |= {ln.strip() for ln in alone.stdout.splitlines() if re.match(r"^[^\s:]+\.py::\S", ln.strip())}
            else:
                gone.add(a)
        missing |= gone
        args = [a for a in args if a not in gone and a not in suspects]
    return found, missing, errors



def _file_gone(test: str, root: Path) -> bool:
    return not (root / _split(test).split("::", 1)[0]).is_file()


def collect_state(tests: list[str], python: str, root: Path) -> tuple[set[str], set[str], list[str]]:
    """collect() for ids whose file exists under root; an id whose file is gone is not found without asking pytest."""
    present = [t for t in tests if not _file_gone(t, root)]
    gone = {t for t in tests if _file_gone(t, root)}
    collected, missing, errors = collect(present, python, root)
    return collected, missing | gone, errors


# ---------------------------------------------------------------- check


def _suite_covers(entry: str, test: str) -> bool:
    file = test.split("::", 1)[0]
    if entry == file or entry == test:
        return True
    if entry.endswith("/"):
        return file.startswith(entry)
    return test.startswith(entry + "::") or test.startswith(entry + "[")


def heir_of(old: dict, rows: list[dict]) -> tuple[dict | None, str | None]:
    """The heir of the row `old` (a row of main) among `rows` (the registry of a branch): the first row whose `replaced.old` is the test of
    `old`. (None, None): no row replaces it. (heir, None): the heir is valid, every field but `test` and `replaced` equal to `old`.
    (heir, reason): a row replaces it and is refused, because it also changed other fields (reason says which). One rule for `check` and
    `candidate`."""
    test = old.get("test")
    heir = next((r for r in rows if isinstance(r.get("replaced"), dict) and r["replaced"].get("old") == test), None)
    if heir is None:
        return None, None
    a = {k: v for k, v in old.items() if k not in ("test", "replaced")}
    b = {k: v for k, v in heir.items() if k not in ("test", "replaced")}
    if a != b:
        changed = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        return heir, "the row that replaces %s also changed %s" % (test, ", ".join(changed))
    return heir, None


def check(registry: str, main_registry: str | None, root: Path, suites: str | None, python: str, tree_root: Path | None,
          declared: list[str]) -> tuple[list[str], str]:
    rows, problems = load_registry(registry)
    notes: list[str] = []
    if rows is None:
        return problems, ""
    by_test = {r["test"]: r for r in rows if isinstance(r.get("test"), str)}

    # 1. only grows against main
    renames: list[tuple[str, str]] = []  # (old id, new id) accepted subject to the old id being gone
    if main_registry is not None:
        if not Path(main_registry).exists():
            notes.append("no registry on main yet")
        else:
            old_rows, old_problems = load_registry(main_registry, "main registry")
            if old_rows is None:
                problems.extend(old_problems)
            else:
                notes.append("%d row(s) of main kept" % len(old_rows))
                for old in old_rows:
                    test = old.get("test")
                    if not isinstance(test, str):
                        continue
                    new = by_test.get(test)
                    if new is not None:
                        if new != old:
                            changed = sorted(k for k in set(new) | set(old) if new.get(k) != old.get(k))
                            problems.append(_line("%s row (%s)" % (registry, test), "a row of main changed (%s)" % ", ".join(changed),
                                                  "the registry only grows: restore the fields; a replaced test is a new row with 'replaced'"))
                        continue
                    heir, refused = heir_of(old, rows)
                    if heir is None:
                        problems.append(_line("%s" % registry, "the row of %s is lost against main" % test,
                                              "put the row back; a test that was renamed or replaced keeps its row with 'replaced'"))
                        continue
                    if refused is not None:
                        problems.append(_line("%s row (%s)" % (registry, heir["test"]), refused,
                                              "a replacement changes only 'test' and 'replaced'"))
                        continue
                    renames.append((test, heir["test"]))
                # a NEW row (not in main, and not the heir of a row of main) carries no proof of its own: the prove job is the proof
                known = {r.get("test") for r in old_rows} | {old for old, _ in renames}
                for r in rows:
                    if r.get("test") in known or (isinstance(r.get("replaced"), dict) and r["replaced"].get("old") in known):
                        continue
                    where = "%s row (%s)" % (registry, r.get("test"))
                    kind = kind_of(r.get("test"))
                    carried = [k for k in HISTORY if k in r]
                    if kind in ("gtest", "xpcshell"):
                        lacking = [k for k in HISTORY if k not in r]
                        if lacking:
                            problems.append(_line(where, "a new %s row lacks %s" % (kind, " and ".join(lacking)),
                                                  "add red_on_old (the URL of a run of the series before the fix whose junit holds the failed case) and "
                                                  "red_kind \"test-on-base\": the prove job checks them against the GitHub API"))
                        elif r["red_kind"] != "test-on-base":
                            problems.append(_line(where, "a new %s row has red_kind %r" % (kind, r["red_kind"]),
                                                  "use test-on-base: a new row is proved by a red run of the test on the series before its fix"))
                    elif kind == "pytest" and carried:
                        # a structural row (an e2e, a fix in another repository, a module the fix adds) carries both; `prove` refuses the
                        # row that the parent can run, since only it knows whether the parent can
                        if len(carried) == 1:
                            problems.append(_line(where, "a new row carries %s without %s" % (carried[0], next(k for k in HISTORY if k not in r)),
                                                  "a pytest row carries red_on_old and red_kind together (a run URL and \"test-on-base\") or neither"))
                        elif r["red_kind"] != "test-on-base":
                            problems.append(_line(where, "a new pytest row has red_kind %r" % r["red_kind"],
                                                  "use test-on-base: a new row is proved by a red run of the test on the code before its fix"))
                    elif kind in ("tree", "node") and carried:
                        problems.append(_line(where, "a new row carries %s" % " and ".join(carried),
                                              "remove %s: the regressions-prove job of this pull request is the proof that the test is red on the parent of its fix, "
                                              "and a hand-written URL is not" % " and ".join(carried)))

    # 2. collected
    pytest_ids = [t for t in by_test if kind_of(t) == "pytest"]
    tree_ids = [t for t in by_test if kind_of(t) == "tree"]
    old_pytest = [o for o, _ in renames if kind_of(o) == "pytest"]
    if pytest_ids or old_pytest:
        collected, missing, errors = collect_state(pytest_ids + old_pytest, python, root)
        for err in errors:
            problems.append(_line("collect", err, "fix the error pytest printed"))
        for t in pytest_ids:
            if not errors and (t in missing or not _matches_collected(t, collected)):
                problems.append(_line("%s row (%s)" % (registry, t), "the test is not collected by pytest",
                                      "the id must name a test that exists; fix the id or restore the test"))
        for old, new in renames:
            if kind_of(old) == "pytest" and not errors and old not in missing and _matches_collected(old, collected):
                problems.append(_line("%s row (%s)" % (registry, new), "it replaces %s, and that id is still collected" % old,
                                      "delete the old test, or keep the old row and add the new one as a new row"))
    if tree_ids and tree_root is not None:
        ids = [_split(t) for t in tree_ids]
        collected, missing, errors = collect_state(ids, python, tree_root)
        for err in errors:
            problems.append(_line("collect (tree)", err, "fix the error pytest printed"))
        for t in tree_ids:
            if not errors and (_split(t) in missing or not _matches_collected(_split(t), collected)):
                problems.append(_line("%s row (%s)" % (registry, t), "the test is not collected in the other tree",
                                      "the path after tree: must name a test of --tree-root"))
    for old, new in renames:
        if kind_of(old) == "tree" and tree_root is not None:
            collected, missing, errors = collect_state([_split(old)], python, tree_root)
            if not errors and _split(old) not in missing and _matches_collected(_split(old), collected):
                problems.append(_line("%s row (%s)" % (registry, new), "it replaces %s, and that id is still collected" % old,
                                      "delete the old test, or keep the old row and add the new one as a new row"))

    # gtest / xpcshell ids against the declared files
    if declared:
        texts: list[str] = []
        for d in declared:
            try:
                texts.append(Path(d).read_text(encoding="utf-8", errors="replace"))
            except OSError as exc:
                problems.append(_line(str(d), "the declared file is not readable (%s)" % exc, "pass a file that exists"))
        for t in by_test:
            if kind_of(t) in ("gtest", "xpcshell"):
                needle = t.split(":", 1)[1]
                if not any(needle in text for text in texts):
                    problems.append(_line("%s row (%s)" % (registry, t), "the id is in none of the declared files",
                                          "the test must be declared where the engine's tests are listed"))

    # node: rows: Linux only (the node junit of a candidate exists for Linux only), and the file is in the checkout
    for t in by_test:
        if kind_of(t) != "node":
            continue
        where = "%s row (%s)" % (registry, t)
        if by_test[t].get("os") != ["linux"]:
            problems.append(_line(where, "a node: row must have os [\"linux\"] and a why_os, not %s" % (by_test[t].get("os", "no os (both systems)"),),
                                  "write \"os\": [\"linux\"] and in 'why_os' that the node junit of a candidate exists for Linux only"))
        found, why = resolve_node_file(root, node_path(t))
        if found is None:
            problems.append(_line(where, "its file %s" % why, "the path after node: must name a test file of the checkout, as the junit-node of the checks job names it"))

    # support: every path is a file of the checkout
    for t, r in by_test.items():
        support = r.get("support")
        for rel in support if isinstance(support, list) else []:
            if isinstance(rel, str) and not (root / rel).is_file():
                problems.append(_line("%s row (%s)" % (registry, t), "its support path %s is no file under %s" % (rel, root),
                                      "name only files of the checkout that the test needs beside itself"))

    # 3. in a suite
    if suites is not None:
        try:
            data = json.loads(Path(suites).read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise ValueError("not a JSON array")
            entries = [e for s in data if isinstance(s, dict) for e in (s.get("tests") or []) if isinstance(e, str)]
        except (OSError, ValueError) as exc:
            problems.append(_line(str(suites), "the suites file is missing or unusable (%s)" % exc, "it must be a JSON array of suites with a 'tests' list"))
            entries = None
        if entries is not None:
            for t in pytest_ids:
                if not any(_suite_covers(e, t) for e in entries):
                    problems.append(_line("%s row (%s)" % (registry, t), "the test is in no suite: no round runs it",
                                          "add its file to a suite of %s" % suites))

    summary = "%d row(s)" % len(rows)
    if notes:
        summary += "; " + "; ".join(notes)
    return problems, summary


# ---------------------------------------------------------------- candidate


def split_registry(item: str) -> tuple[str, str]:
    """`PATH` or `PATH=PREFIX` (the last `=` splits) -> (path, prefix)."""
    path, eq, prefix = item.rpartition("=")
    return (path, prefix) if eq else (item, "")


def _git(gitdir: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", gitdir, *args], capture_output=True, text=True, timeout=120)


def parse_renames(items: list[str], main_paths: list[str]) -> dict[str, str]:
    """`MAIN=BRANCH` items -> {MAIN: BRANCH}; MAIN is exactly the path (no prefix) of one of the --registry of main, once."""
    out: dict[str, str] = {}
    for item in items:
        cuts = [i for i, ch in enumerate(item) if ch == "="]
        found = next(((item[:i], item[i + 1:]) for i in cuts if item[:i] in main_paths and item[i + 1:]), None)
        if found is None:
            raise ValueError("--renames %r must look like MAIN=BRANCH, MAIN being the path of one of the --registry and BRANCH a path" % item)
        if found[0] in out:
            raise ValueError("--renames names %r twice" % found[0])
        out[found[0]] = found[1]
    return out


def due_state(fix: str, due_in: dict[str, str]) -> tuple[bool | None, str]:
    """(True, "") when the row is due; (False, note) when it is not; (None, reason) when it cannot be decided (red)."""
    repo, _, sha = fix.partition("@")
    gitdir = due_in.get(repo)
    if gitdir is None:
        return None, "no --due-in for %s, the repository of its fix %s" % (repo, sha[:12])
    head = _git(gitdir, "rev-parse", "--verify", "-q", "HEAD^{commit}")
    if head.returncode != 0:
        return None, "--due-in %s=%s is not a git repository with a HEAD" % (repo, gitdir)
    head_sha = head.stdout.strip()
    shallow = _git(gitdir, "rev-parse", "--is-shallow-repository").stdout.strip() == "true"
    if _git(gitdir, "cat-file", "-e", sha + "^{commit}").returncode != 0:
        if shallow:
            return None, "%s at %s is a shallow clone that does not hold the fix %s: it cannot be decided whether the run contains it" % (repo, head_sha[:12], sha[:12])
        return None, "the fix %s does not exist in %s: a typo or a lost commit" % (sha[:12], repo)
    ancestry = _git(gitdir, "merge-base", "--is-ancestor", sha, head_sha).returncode
    if ancestry == 0:
        return True, ""
    if ancestry == 1 and not shallow:
        return False, "%s at %s does not contain the fix %s" % (repo, head_sha[:12], sha[:12])
    if ancestry == 1:
        return None, "%s at %s is a shallow clone: its history cannot say that it lacks the fix %s" % (repo, head_sha[:12], sha[:12])
    return None, "the ancestry of the fix %s in %s cannot be read (git exit %d)" % (sha[:12], repo, ancestry)


def parse_due_in(items: list[str]) -> dict[str, str]:
    """`OWNER/REPO=GITDIR` (repeatable) -> {repo: gitdir}; raises ValueError on a malformed or repeated item."""
    due: dict[str, str] = {}
    for item in items:
        repo, eq, gitdir = item.partition("=")
        if not eq or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not gitdir:
            raise ValueError("--due-in must look like OWNER/REPO=GITDIR, not %r" % item)
        if repo in due:
            raise ValueError("--due-in names %s twice" % repo)
        due[repo] = gitdir
    return due


def _named_cases(test: str, cases: list[ci_skips.Case]) -> list[ci_skips.Case]:
    """The cases that a `gtest:Suite.Name` or `xpcshell:path` id names: `<classname>.<name>` or `name` equals the text after the prefix."""
    name = test.split(":", 1)[1]
    return [c for c in cases if "%s.%s" % (c.classname, c.name) == name or c.name == name]


def _node_cases(test: str, cases: list[ci_skips.Case], junit_dir: Path) -> list[ci_skips.Case]:
    """The cases that a `node:<path>[#<title>]` id names: those of the junit file whose path under the junit folder ends with
    `junit-node/<path>.xml` (the `checks` job writes one per test file), all of them or, with a title, those whose `name` equals it."""
    tail = "junit-node/%s.xml" % node_path(test)
    title = node_title(test)
    found: list[ci_skips.Case] = []
    for c in cases:
        try:
            rel = Path(c.source).relative_to(junit_dir).as_posix()
        except ValueError:
            rel = Path(c.source).as_posix()
        if (rel == tail or rel.endswith("/" + tail)) and (title is None or c.name == title):
            found.append(c)
    return found


GTEST_PASSED = "passed"


def gtest_outcome(case: dict) -> str:
    """The outcome of one testcase of a gtest JSON report (`GTEST_OUTPUT=json:...`): `failed` when `failures` is not empty; `skipped` for result
    SKIPPED; `not run (disabled or filtered out)` when status is not RUN or result is SUPPRESSED or NOTRUN; `passed` for result COMPLETED (or
    none); any other result is its own lower-case text, which is not a pass. The series judge (tools/hook_tests_judge.py) applies the same rules."""
    if case.get("failures"):
        return "failed"
    result = str(case.get("result", "")).upper()
    status = str(case.get("status", "")).upper()
    if result == "SKIPPED":
        return "skipped"
    if status != "RUN" or result in ("SUPPRESSED", "NOTRUN"):
        return "not run (disabled or filtered out)"
    return GTEST_PASSED if result in ("COMPLETED", "") else result.lower()


def read_gtest_report(path: Path) -> list[tuple[str, str, str]] | None:
    """The testcases of one gtest JSON report as (suite, name, outcome) with the outcome of `gtest_outcome`; the suite is the case's `classname`,
    else the name of its `testsuites[]` entry. None for a JSON document that is not a gtest report (no `testsuites` key, like an XML that holds
    no testcase). Raises OSError or ValueError when the file cannot be read or is not JSON (a cut upload): the caller says it is red."""
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(report, dict) or "testsuites" not in report:
        return None
    suites = report["testsuites"]
    found: list[tuple[str, str, str]] = []
    for suite in suites if isinstance(suites, list) else []:
        for case in suite.get("testsuite", []) if isinstance(suite, dict) else []:
            if isinstance(case, dict):
                found.append((str(case.get("classname") or suite.get("name", "")), str(case.get("name", "")), gtest_outcome(case)))
    return found


def _gtest_case(suite: str, name: str, outcome: str, source: str) -> ci_skips.Case:
    """A junit-like Case for a gtest JSON testcase, so that the judge reads one kind of case: failed -> <failure>, any outcome that is not a
    pass -> <skipped> unless it failed (a skipped or not run test is red as the junit path makes a skip red), the series' words kept as `outcome`."""
    element = ET.Element("testcase", {"classname": suite, "name": name})
    if outcome == "failed":
        ET.SubElement(element, "failure", {"message": "gtest reported a failure"})
    elif outcome != GTEST_PASSED:
        ET.SubElement(element, "skipped", {"type": "gtest", "message": outcome})
    case = ci_skips.Case(element, Path.cwd(), source)
    case.classname = suite
    case.outcome = outcome
    return case


def _read_cases(junit_dir: Path) -> tuple[list[ci_skips.Case], list[Path], list[str]]:
    """(the testcases of every *.xml (junit) and of every *.json that is a gtest report under the folder, those files, the problems of the
    files that cannot be read)."""
    cases: list[ci_skips.Case] = []
    problems: list[str] = []
    xmls = sorted(junit_dir.rglob("*.xml")) if junit_dir.is_dir() else []
    for path in xmls:
        try:
            tree_root = ET.parse(path).getroot()
        except (OSError, ET.ParseError) as exc:
            problems.append(_line(str(path), "the junit is missing or not readable (%s)" % exc, "the leg must write it whole"))
            continue
        for element in tree_root.iter("testcase"):
            case = ci_skips.Case(element, Path.cwd(), str(path))
            case.classname = element.get("classname", "")
            cases.append(case)
    files = list(xmls)
    for path in sorted(junit_dir.rglob("*.json")) if junit_dir.is_dir() else []:
        try:
            found = read_gtest_report(path)
        except (OSError, ValueError) as exc:
            problems.append(_line(str(path), "the gtest report is missing or not readable (%s)" % exc, "the gtest leg must write its <Suite>.json whole"))
            files.append(path)
            continue
        if found is None:
            continue
        files.append(path)
        cases.extend(_gtest_case(suite, name, outcome, str(path)) for suite, name, outcome in found)
    return cases, files, problems


def _valid_heir(old: dict, branch_rows: list[dict]) -> tuple[dict | None, str | None]:
    """(heir, None) when the branch's registry holds a valid heir of the row `old` of main, (None, reason) when a row replaces it and is
    refused, (None, None) when none does. `check`'s rule (heir_of), then the schema of the heir (its `replaced` well formed)."""
    if any(r.get("test") == old.get("test") for r in branch_rows):
        return None, None  # the row is still in the branch: it is judged by itself
    heir, refused = heir_of(old, branch_rows)
    if heir is None or heir["test"] == old.get("test"):
        return None, None
    if refused is None:
        schema = validate_row(heir, str(heir.get("test")))
        if schema:
            refused = "the row that replaces %s is malformed (%s)" % (old.get("test"), schema[0].split(". Fix: ")[0].split(": ", 1)[-1])
    return (None, refused) if refused else (heir, None)


def candidate(registries: list[str], junit_dir: str, os_name: str, due_in: dict[str, str] | None = None,
              notes: list[str] | None = None, renames: dict[str, str] | None = None) -> tuple[list[str], str]:
    problems: list[str] = []
    not_due = 0
    guarded = 0
    rows: list[tuple[dict, str, str]] = []  # (row, the prefix of the registry it sits in, its path)
    for item in registries:
        path, prefix = split_registry(item)
        loaded, probs = load_registry(path)
        problems.extend(probs)
        rows.extend((r, prefix, path) for r in loaded or [])
    branch: dict[str, list[dict]] = {}  # path of a registry of main -> the rows of the registry of the branch
    for main_path, branch_path in (renames or {}).items():
        loaded, probs = load_registry(branch_path, "branch registry")
        problems.extend(probs)
        if loaded is None:
            continue  # the branch's registry cannot be read: the line above is red, and no row is taken as renamed
        branch[main_path] = loaded
    cases, xmls, read_problems = _read_cases(Path(junit_dir))
    problems.extend(read_problems)
    if not xmls:
        problems.append(_line(str(junit_dir), "no junit file under the folder", "the candidate must write its junit files there and not skip the step"))
    groups = ci_skips.group_by_nodeid(cases)

    judged = 0
    for row, prefix, reg_path in rows:
        test = row.get("test")
        kind = kind_of(test)
        if kind is None or os_name not in _oses(row):
            continue
        if due_in is not None:
            due, why = due_state(str(row.get("fix", "")), due_in)
            if due is None:
                problems.append(_line("%s (os %s)" % (test, os_name), "it cannot be decided whether the run contains its fix: " + why,
                                      "give --due-in the checkout of the commit this run uses, a full clone, and fix the sha of the row"))
                continue
            if not due:
                not_due += 1
                if notes is not None:
                    notes.append("%s: not due in this run: %s" % (test, why))
                continue
        if kind == "compile":
            # a compiler flag is not a test: no junit case judges it; the build of each leg does, and a build that failed makes the run red anyway
            guarded += 1
            if notes is not None:
                notes.append("%s: guarded by the build (compiled with -%s; not counted)" % (test, test.split(":")[1]))
            continue
        judged += 1
        where = "%s (os %s)" % (test, os_name)
        heir, refused = _valid_heir(row, branch[reg_path]) if reg_path in branch else (None, None)
        by = ""  # what the result is "of", when it is the heir's
        if heir is not None:
            by = "%s, the heir of %s" % (heir["test"], test)
            if notes is not None:
                notes.append("%s: judged by its heir %s" % (test, heir["test"]))
            test, kind = heir["test"], kind_of(heir["test"])
            if kind == "compile":
                problems.append(_line(where, "its heir %s is a compiler flag, which no junit case judges" % test,
                                      "a replacement keeps the kind of the test"))
                continue
        found: list[ci_skips.Case]
        if kind in ("pytest", "tree"):
            wanted = prefix + _split(test)
            found = list(groups.get(wanted, []))
            if "[" not in wanted:
                found += [c for nodeid, g in groups.items() if nodeid.startswith(wanted + "[") for c in g]
        elif kind == "node":
            found = _node_cases(test, cases, Path(junit_dir))
        else:
            found = _named_cases(test, cases)
        if not found:
            what = "no result in this candidate" + (" for %s" % by if by else "")
            if refused is not None:
                what += "; the row of the branch that replaces it is refused: " + refused
            problems.append(_line(where, what, "the round that runs this test must run in the candidate and write its junit under the folder"))
            continue
        bad = [c for c in found if not c.passed or c.rerun]
        if bad:
            first = bad[0]
            problems.append(_line(where, "it did not pass in this candidate (%s, %s%s)" % (first.outcome, first.source, "; the result of %s" % by if by else ""),
                                  "a regression test must pass: fix the code, not the test or the registry"))
    summary = "%d regression test(s) passed for %s in %d junit file(s)" % (judged, os_name, len(xmls))
    if guarded:
        summary += "; %d compile row(s) guarded by the build (listed above, not counted)" % guarded
    if due_in is not None:
        summary += "; %d not due in this run (listed above, not counted)" % not_due
    return problems, summary


# ---------------------------------------------------------------- prove


PROVE_TIMEOUT = 600  # seconds for the one test on the parent


def _git_out(gitdir: Path | str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(gitdir), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=300)


def _resolve_parent(root: Path, sha: str) -> tuple[str | None, str]:
    """(the parent commit of `sha` in the clone at `root`, "") or (None, the reason). A sha the clone lacks is fetched, and a shallow
    clone is deepened just enough to hold the commit and its parent."""
    commit = sha + "^{commit}"
    shallow = _git_out(root, "rev-parse", "--is-shallow-repository").stdout.strip() == "true"
    if _git_out(root, "cat-file", "-e", commit).returncode != 0:
        got = _git_out(root, "fetch", "--no-tags", "--quiet", *(["--depth=2"] if shallow else []), "origin", sha)
        if got.returncode != 0 or _git_out(root, "cat-file", "-e", commit).returncode != 0:
            return None, "the fix commit %s cannot be found in this repository, not even by fetching it from origin" % sha[:12]
    parent = _git_out(root, "rev-parse", "--verify", "-q", sha + "^1^{commit}")
    if parent.returncode != 0 and shallow:
        _git_out(root, "fetch", "--no-tags", "--quiet", "--depth=2", "origin", sha)
        parent = _git_out(root, "rev-parse", "--verify", "-q", sha + "^1^{commit}")
    if parent.returncode != 0:
        return None, "the fix commit %s has no parent in this clone, so there is no old code to run the test on" % sha[:12]
    return parent.stdout.strip(), ""


def _import_scope(test_file: str) -> str | None:
    """The folder whose modules a test may bring along: the folder of the test file, widened to its `tests/` folder when it sits under
    one (`tests/`, `tools/tests/`, also a subfolder of those). None for a test file at the repository root: its folder is the code itself."""
    parts = Path(test_file).parent.parts
    if not parts:
        return None
    if "tests" in parts:
        return "/".join(parts[:parts.index("tests") + 1])
    return "/".join(parts)


def _module_files(head: Path, test_file: str, source: str, scope: str) -> set[str]:
    """The files of the scope folder (`scope`, see `_import_scope`) that `source` imports, as paths relative to `head`. A module resolves from
    the repository root (`tests.helpers`) or from the folder of the importing file (`helpers`); `__init__.py` files on the way come with it."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    here = Path(test_file).parent
    names: list[tuple[Path, str]] = []  # (the folder a dotted name starts from, the dotted name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [(Path("."), a.name) for a in node.names] + [(here, a.name) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = here
                for _ in range(node.level - 1):
                    base = base.parent
                mods = [node.module] if node.module else []
                mods += ["%s.%s" % (node.module, a.name) if node.module else a.name for a in node.names]
                names += [(base, m) for m in mods]
            elif node.module:
                mods = [node.module] + ["%s.%s" % (node.module, a.name) for a in node.names]
                names += [(Path("."), m) for m in mods] + [(here, m) for m in mods]
    out: set[str] = set()
    for start, dotted in names:
        parts = dotted.split(".")
        for i in range(1, len(parts) + 1):
            pkg = start.joinpath(*parts[:i])
            for cand in (pkg.with_suffix(".py"), pkg / "__init__.py"):
                rel = cand.as_posix()
                if (rel == scope or rel.startswith(scope + "/")) and (head / rel).is_file():
                    out.add(rel)
    return out


def _files_to_copy(head: Path, test_file: str, fixed: set[str] | frozenset[str] = frozenset(),
                   kept: set[str] | None = None) -> list[str]:
    """The minimal set copied from the head onto the parent: the test file and what it imports from its own folder (its `tests/` folder when
    it sits in one), transitively. A conftest.py or __init__.py is never copied: the parent has its own, and a fixture or an import that only
    the head's one holds is no part of the old code. A file in `fixed` (the files the fix commit changes) is never copied either, except the
    test file itself: it stays at the parent's version, and its imports are not followed from the head's copy. When `kept` is given, the
    files of `fixed` that the test needs are added to it: the conftest.py and __init__.py on the way to the test, and what the test (or a
    copied helper) imports."""
    top = test_file.split("/", 1)[0]
    scope = _import_scope(test_file)
    wanted: set[str] = {test_file}
    folder = Path(test_file).parent
    for d in [folder, *folder.parents]:
        for name in ("conftest.py", "__init__.py"):
            rel = (d / name).as_posix()
            inside = d.as_posix().split("/", 1)[0] == top
            if (head / rel).is_file() and (inside or (d == Path(".") and name == "conftest.py")) and rel in fixed and kept is not None:
                kept.add(rel)
    todo = [test_file]
    while todo:
        rel = todo.pop()
        try:
            text = (head / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for found in (_module_files(head, rel, text, scope) if scope else set()) - wanted:
            if found in fixed:
                if kept is not None:
                    kept.add(found)
                continue
            wanted.add(found)
            todo.append(found)
    return sorted(wanted)


def _fix_files(root: Path, parent: str, sha: str) -> tuple[set[str] | None, str]:
    """(the files the fix commit changes, "") or (None, the reason). A rename counts as the old path removed and the new one added."""
    got = _git_out(root, "diff", "--name-only", "--no-renames", "-z", parent, sha)
    if got.returncode != 0:
        return None, "git could not list the files that the fix %s changes: %s" % (sha[:12], got.stderr.strip()[-300:])
    return {name for name in got.stdout.split(chr(0)) if name}, ""


def _junit_phases(junit: Path) -> tuple[int, int]:
    """(testcases with a <failure>, testcases with an <error>) in a pytest junit file. pytest writes <failure> for an assertion or an
    exception raised in the call phase of a test, and <error> for a collection or import error, a setup error and a teardown error."""
    try:
        cases = list(ET.parse(junit).getroot().iter("testcase"))
    except (OSError, ET.ParseError):
        return 0, 0
    return (sum(1 for c in cases if c.find("failure") is not None), sum(1 for c in cases if c.find("error") is not None))


def _missing_fixture(junit: Path) -> str | None:
    """The name X of the first "fixture 'X' not found" that pytest wrote as an error in the junit file, or None."""
    try:
        cases = list(ET.parse(junit).getroot().iter("testcase"))
    except (OSError, ET.ParseError):
        return None
    for case in cases:
        for err in case.findall("error"):
            found = re.search(r"fixture '([^']+)' not found", (err.get("message") or "") + chr(10) + (err.text or ""))
            if found:
                return found.group(1)
    return None


def _support_of(row: dict) -> list[str]:
    """The paths of the `support` field of a row (the strings of the list; nothing when it is not a list)."""
    value = row.get("support")
    return [p for p in value if isinstance(p, str)] if isinstance(value, list) else []


def _support_red(row: dict, root: Path, fixed: set[str] | None) -> tuple[str, str] | None:
    """(what, what to do) when a `support` path of the row has a component called `src` (checked first, whatever else is true of the row: no way of
    the proof copies the code under test from the head), is no file of the head or, with `fixed` (the files the fix changes), is a file that the fix
    does not change or add; None when every path is good."""
    for rel in _support_of(row):
        if "src" in rel.replace("\\", "/").split("/"):
            return _support_in_src(rel)
    for rel in _support_of(row):
        if not (root / rel).is_file():
            return "support names %s, which is no file of the head" % rel, "name only files of the head that the test needs beside itself"
        if fixed is not None and rel not in fixed:
            return ("support names %s, which the fix does not change or add: the parent already has it, and a later version of the head may need what the parent lacks" % rel,
                    "remove it from support: the parent's own version is used")
    return None


def _fix_added(root: Path, parent: str, sha: str) -> tuple[set[str] | None, str]:
    """(the files the fix commit ADDS, "") or (None, the reason): the paths of status A in `git diff --name-status --no-renames`."""
    got = _git_out(root, "diff", "--name-status", "--no-renames", "-z", parent, sha)
    if got.returncode != 0:
        return None, "git could not list the files that the fix %s adds: %s" % (sha[:12], got.stderr.strip()[-300:])
    tokens = [t for t in got.stdout.split(chr(0)) if t]
    return {tokens[i + 1] for i in range(0, len(tokens) - 1, 2) if tokens[i] == "A"}, ""


# The pytest plugin that judges a run on the parent. It is written by `_prove_pytest` into a folder outside the parent's tree and loaded with
# `-p`. It records, for every failure of the run, the phase, whether it is an assertion (a `pytest.fail`, or an `AssertionError` that the TEST
# raises: the entry of the traceback that raises it, the last, is not under the `src/` of the tree being run and not in an installed invisible_core;
# an `assert` of the product's own code is `product`, kind "other"), its type and its first message, and whether it comes from an installed
# invisible_core (a frame in a path with `invisible_core` that is not the `src/` of the tree being run, or an ImportError that names it). Its hook
# is not a wrapper and runs first, so no other hook hides a failure from it.
PROVE_PLUGIN = "ci_regressions_prove_plugin"
PROVE_REPORT_ENV = "CI_REGRESSIONS_PROVE_REPORT"
PROVE_PLUGIN_SOURCE = r'''
import json
import os
import re
from pathlib import Path

import pytest

_events = []
_outcomes = []
_own_src = []
_TRACE_LINE = re.compile(r"^(\S.*?):\d+: ", re.M)
_IMPORT_OF_CORE = re.compile(r"(?:ImportError|ModuleNotFoundError)[^\n]*invisible_core")


def _installed(path):
    text = str(path)
    if "invisible_core" not in text:
        return False
    own = _own_src[0]
    here = os.path.normcase(os.path.realpath(text))
    return not (here == own or here.startswith(own + os.sep))


def pytest_configure(config):
    src = os.path.join(str(config.invocation_params.dir), "src")
    _own_src[:] = [os.path.normcase(os.path.realpath(src)), os.path.isdir(os.path.join(src, "invisible_core"))]


def _first(text):
    for line in str(text).splitlines():
        if line.strip():
            return line.strip()[:200]
    return ""


def _from_the_core(info):
    exc = info.value
    if isinstance(exc, ImportError) and not _own_src[1] and "invisible_core" in ((getattr(exc, "name", None) or "") + " " + str(exc)):
        return True
    try:
        return any(_installed(entry.path) for entry in info.traceback)
    except Exception:
        return False


def _raised_by_the_product(info):
    """True when the entry of the traceback that raises the exception (the last one) is a file of the code under test: under the `src/` of the tree
    that is run, or in an installed invisible_core. An `assert` there is the product's own check, not an assertion of the test."""
    try:
        path = str(info.traceback[-1].path)
    except Exception:
        return False
    here = os.path.normcase(os.path.realpath(path))
    own = _own_src[0]
    return here == own or here.startswith(own + os.sep) or _installed(path)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_makereport(item, call):
    info = call.excinfo
    if info is None or isinstance(info.value, (pytest.skip.Exception, pytest.xfail.Exception)):
        return None
    if call.when == "call" and item.get_closest_marker("xfail") is not None:
        return None
    exc = info.value
    product = False
    if isinstance(exc, pytest.fail.Exception):
        kind = "assertion"  # pytest.fail is the test's own word
    elif isinstance(exc, AssertionError):
        product = _raised_by_the_product(info)
        kind = "other" if product else "assertion"
    else:
        kind = "other"
    _events.append({"when": call.when, "kind": kind, "type": type(exc).__name__, "message": _first(exc), "core": _from_the_core(info), "product": product})
    return None


def pytest_collectreport(report):
    if not report.failed:
        return
    text = str(report.longrepr)
    found = re.search(r"^E\s+([\w.]+)(?::\s*(.*))?$", text, re.M)
    _events.append({"when": "collection", "kind": "collect", "type": found.group(1).split(".")[-1] if found else "Error",
                    "message": ((found.group(2) or "").strip()[:200] if found else _first(text)),
                    "core": (not _own_src[1] and bool(_IMPORT_OF_CORE.search(text))) or any(_installed(p) for p in _TRACE_LINE.findall(text))})


def pytest_runtest_logreport(report):
    _outcomes.append([report.when, report.outcome])


def pytest_sessionfinish(session):
    target = os.environ.get("CI_REGRESSIONS_PROVE_REPORT")
    if target:
        Path(target).write_text(json.dumps({"events": _events, "outcomes": _outcomes}), encoding="utf-8")
'''

CORE_SENTENCE = "the parent wants another core: this row is only proved in the round in which it is born"
PRODUCT_ASSERT_SENTENCE = "an AssertionError raised by the code under test (src/ of the tree or an installed invisible_core) is that code's own `assert`, not an assertion of the test"
PRODUCT_ASSERT_HINT = "assert in the test on what that code returns or does, so that the old code answers wrong and the test itself says so"
SCAFFOLDING_HINT = "if one is only scaffolding of the test, name it in `support`"


def _tail(text: str, n: int = 2) -> str:
    return " | ".join([ln.strip() for ln in text.splitlines() if ln.strip()][-n:])


def _verdict(report: dict, parent: str, sha: str, tail: str, junit: Path, scaffolding: list[str], scope: str | None,
             returncode: int) -> tuple[bool, str, str | None]:
    """(proved, what happened, what to do or None for the generic line) from the plugin's report of the run on the parent."""
    events = [e for e in report.get("events", []) if isinstance(e, dict)]
    asserted = [e for e in events if e.get("when") == "call" and e.get("kind") == "assertion"]
    other = [e for e in events if not (e.get("when") == "call" and e.get("kind") == "assertion")]
    if other:
        fixture = _missing_fixture(junit)
        if fixture:
            what = ("the test needs fixture %s, which the parent's conftest does not define: the test cannot prove the defect on the old "
                    "code; write it with the fixtures of the parent, or put the conftest change in a commit before the fix (the parent %s: %s)"
                    % (fixture, parent[:12], tail))
            if scaffolding:
                return (False, "%s; the fix adds under %s/: %s" % (what, scope, ", ".join(scaffolding)),
                        "write the test with the fixtures of the parent; " + SCAFFOLDING_HINT)
            return False, what, None
        first = other[0]
        said = "%s: %s" % (first.get("type"), first.get("message")) if first.get("message") else str(first.get("type"))
        more = "; %d more failure(s)" % (len(other) - 1) if len(other) > 1 else ""
        if first.get("when") == "call":
            what = ("not a proof: on the parent %s the test raised %s in the call phase, not an assertion (%s%s)"
                    % (parent[:12], first.get("type"), first.get("message") or "no message", more))
            how = ("a proof fails by assertion on the old code: assert on what the fix changes, so that the old code answers wrong instead of raising"
                   + ("; another case of this id did fail by assertion, but a proof has no other failure" if asserted else ""))
            if scaffolding and first.get("type") in ("ImportError", "ModuleNotFoundError"):
                what += "; the fix adds under %s/: %s" % (scope, ", ".join(scaffolding))
                how += "; " + SCAFFOLDING_HINT
        else:
            where = first.get("when")
            what = "not a proof: an error in %s on the parent %s (%s%s)" % (where, parent[:12], said, more)
            if where == "collection":
                how = "the old code fails to import what the test needs, it does not show the defect; test a boundary that exists on the old code"
            else:
                how = "the %s of the test fails on the old code, it does not show the defect; write it with what the parent has" % where
            if scaffolding and (where == "collection" or first.get("type") in ("ImportError", "ModuleNotFoundError")):
                what += "; the fix adds under %s/: %s" % (scope, ", ".join(scaffolding))
                how += "; " + SCAFFOLDING_HINT
        if any(e.get("core") for e in other):
            what += "; " + CORE_SENTENCE
        if any(e.get("product") for e in other):
            what += "; " + PRODUCT_ASSERT_SENTENCE
            how += "; " + PRODUCT_ASSERT_HINT
        return False, what, how
    if asserted:
        return True, "it fails on the parent %s (as required): %s" % (parent[:12], tail), None
    outcomes = [tuple(o) for o in report.get("outcomes", []) if isinstance(o, list) and len(o) == 2]
    if any(w == "call" and o == "passed" for w, o in outcomes):
        return False, "this test does not prove the defect: it passes on the parent of its fix %s (%s)" % (sha[:12], tail), None
    if any(o == "skipped" for _, o in outcomes):
        return (False, "not a proof: the test was skipped or xfailed on the parent %s, it did not run to its end (%s)" % (parent[:12], tail),
                "remove the skip or the xfail: a test that does not run proves nothing")
    if any(o == "failed" for _, o in outcomes):
        return (False, "not a proof: the test failed on the parent %s without raising in its code, so not by assertion (%s)" % (parent[:12], tail),
                "a proof fails by assertion on the old code")
    return False, "the test did not run on the parent %s (pytest exit %d): %s" % (parent[:12], returncode, tail), None


def _prove_pytest(row: dict, root: Path, python: str) -> tuple[bool, str, str | None]:
    """(proved, what happened, what to do or None) for one pytest row whose fix is in this repository: its test runs on the parent of the fix,
    in the parent's own tree with only the test file and the paths of `support` copied from the head, and the plugin of `PROVE_PLUGIN_SOURCE`
    judges the run: proved only by an assertion in the call phase and no other failure."""
    test = row["test"]
    sha = row["fix"].partition("@")[2]
    parent, why = _resolve_parent(root, sha)
    if parent is None:
        return False, why, None
    test_file = test.split("::", 1)[0]
    fixed, why = _fix_files(root, parent, sha)
    if fixed is None:
        return False, why, None
    added, why = _fix_added(root, parent, sha)
    if added is None:
        return False, why, None
    support = _support_of(row)
    red = _support_red(row, root, fixed)
    if red is not None:
        return False, red[0], red[1]
    scope = _import_scope(test_file)
    scaffolding = sorted(a for a in added if scope and a.startswith(scope + "/") and a != test_file and a not in support)
    base = Path(tempfile.mkdtemp(prefix="prove-"))
    tree = base / "tree"
    added_tree = False
    try:
        made = _git_out(root, "worktree", "add", "--detach", "--quiet", str(tree), parent)
        if made.returncode != 0:
            return False, "git could not make the worktree at the parent %s of the fix: %s" % (parent[:12], made.stderr.strip()[-300:]), None
        added_tree = True
        for rel in sorted({test_file, *support}):
            dest = tree / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / rel, dest)
        plugin_dir = base / "plugin"
        plugin_dir.mkdir()
        (plugin_dir / (PROVE_PLUGIN + ".py")).write_text(PROVE_PLUGIN_SOURCE, encoding="utf-8")
        report_path = base / "report.json"
        env = dict(os.environ)
        # the parent's code is what the test imports (a repository without src/ has no such path); the plugin's folder comes last
        env["PYTHONPATH"] = os.pathsep.join(([str(tree / "src")] if (tree / "src").is_dir() else []) + [str(plugin_dir)])
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env[PROVE_REPORT_ENV] = str(report_path)
        junit = base / "parent.xml"
        cmd = [python, "-m", "pytest", test, "-q", "-p", "no:cacheprovider", "-p", PROVE_PLUGIN, "-o", "addopts=", "--rootdir", str(tree),
               "--junit-xml", str(junit)]
        try:
            run = subprocess.run(cmd, cwd=str(tree), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 timeout=PROVE_TIMEOUT)
        except subprocess.TimeoutExpired:
            return False, "the test did not finish in %d seconds on the parent %s" % (PROVE_TIMEOUT, parent[:12]), None
        except OSError as exc:
            return False, "could not run %s (%s)" % (python, exc), None
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report = None
        output = run.stdout + chr(10) + run.stderr
        if not isinstance(report, dict):
            return (False, "no proof: the run left no report on the parent %s (pytest exit %d): %s" % (parent[:12], run.returncode, _tail(output, 4)),
                    "run the test on its own on the code before the fix and read why pytest stopped")
        return _verdict(report, parent, sha, _tail(output), junit, scaffolding, scope, run.returncode)
    finally:
        if added_tree:
            _git_out(root, "worktree", "remove", "--force", str(tree))
        _git_out(root, "worktree", "prune")
        shutil.rmtree(base, ignore_errors=True)


# ---- the structural cases: a pytest row that the parent cannot prove

CASE_E2E = "the test is an e2e (it carries pytest.mark.e2e), and the parent's tree cannot run it"
STRUCTURAL_NEEDS = ("add red_on_old, the URL of a run (<owner>/<repo>/actions/runs/<digits>[/job/<digits>]) in which this test failed on the old code, "
                    "and red_kind \"test-on-base\"")


def _is_e2e_marker(node: ast.AST, aliases: frozenset[str] | set[str] = frozenset()) -> bool:
    """True for `pytest.mark.e2e` and `mark.e2e`, also called (`pytest.mark.e2e()`), and for a name of `aliases` (the names that the module assigns to the
    marker, see `_e2e_aliases`), also called."""
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Name):
        return node.id in aliases
    if not (isinstance(node, ast.Attribute) and node.attr == "e2e"):
        return False
    inner = node.value
    return (isinstance(inner, ast.Attribute) and inner.attr == "mark") or (isinstance(inner, ast.Name) and inner.id == "mark")


def _marks_e2e(value: ast.AST, aliases: frozenset[str] | set[str] = frozenset()) -> bool:
    """True when a decorator or a `pytestmark` value is the e2e marker (or an alias of it), or a list or tuple that holds it."""
    if isinstance(value, (ast.List, ast.Tuple)):
        return any(_marks_e2e(v, aliases) for v in value.elts)
    return _is_e2e_marker(value, aliases)


def _e2e_aliases(tree: ast.Module) -> set[str]:
    """The names that the module assigns, at its top level, to the e2e marker (`e2e = pytest.mark.e2e`, also called, in a list or a tuple, or another alias:
    `slow = e2e`); `pytestmark` is not one. Repeated until no new name, so the order of the assignments does not matter."""
    found: set[str] = set()
    while True:
        grew = False
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign):
                targets, value = stmt.targets, stmt.value
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                targets, value = [stmt.target], stmt.value
            else:
                continue
            if _marks_e2e(value, found):
                for target in targets:
                    if isinstance(target, ast.Name) and target.id != "pytestmark" and target.id not in found:
                        found.add(target.id)
                        grew = True
        if not grew:
            return found


def _body_marks_e2e(body: list[ast.stmt], aliases: frozenset[str] | set[str] = frozenset()) -> bool:
    for stmt in body:
        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in stmt.targets) and _marks_e2e(stmt.value, aliases):
            return True
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == "pytestmark" and stmt.value is not None \
                and _marks_e2e(stmt.value, aliases):
            return True
    return False


def _is_e2e(tree: ast.Module, test: str) -> bool:
    """True when the test of the id `test` (the names after the file, `Class::function`, without `[..]`) is an e2e: its function, the class that holds it, or the
    module (`pytestmark`) carries `pytest.mark.e2e`, or a name that the module assigns to it (`e2e = pytest.mark.e2e`, then `@e2e` or `pytestmark = e2e`
    or `pytestmark = [e2e, ...]`). The name of the file does not count."""
    path = test.split("[", 1)[0].split("::")[1:]  # the class and the function, as the id names them: TestA::test_x is not TestB::test_x
    aliases = _e2e_aliases(tree)
    if _body_marks_e2e(tree.body, aliases):
        return True

    def walk(body: list[ast.stmt], inherited: bool, above: list[str]) -> bool:
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                mine = inherited or any(_marks_e2e(d, aliases) for d in stmt.decorator_list)
                if isinstance(stmt, ast.ClassDef):
                    mine = mine or _body_marks_e2e(stmt.body, aliases)
                here = [*above, stmt.name]
                if here == path and mine:
                    return True
                if isinstance(stmt, ast.ClassDef) and walk(stmt.body, mine, here):
                    return True
        return False

    return walk(tree.body, False, [])


def _imported_files(test_file: str, tree: ast.Module) -> set[str]:
    """The files that the imports of `tree` (a module at `test_file`) may name: a dotted name is `a/b.py` or `a/b/__init__.py`, taken from the
    root, from `src/` and from the folder of the test file (a relative import from the folder it climbs to), with every prefix of the name."""
    here = Path(test_file).parent
    names: list[tuple[Path, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                names += [(base, a.name) for base in (Path("."), Path("src"), here)]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = here
                for _ in range(node.level - 1):
                    base = base.parent
                mods = [node.module] if node.module else []
                mods += ["%s.%s" % (node.module, a.name) if node.module else a.name for a in node.names]
                names += [(base, m) for m in mods]
            elif node.module:
                mods = [node.module] + ["%s.%s" % (node.module, a.name) for a in node.names]
                names += [(base, m) for m in mods for base in (Path("."), Path("src"), here)]
    out: set[str] = set()
    for start, dotted in names:
        parts = dotted.split(".")
        for i in range(1, len(parts) + 1):
            pkg = start.joinpath(*parts[:i])
            out.update({pkg.with_suffix(".py").as_posix(), (pkg / "__init__.py").as_posix()})
    return out


def _structural_case(row: dict, root: Path, repo: str) -> str | None:
    """The structural case of a new pytest row (the parent cannot prove it), as a sentence, or None when the parent can run it: (a) the test is an
    e2e, (b) its fix is in another repository than `repo`, (c) the test imports a module that the fix adds and `support` does not name."""
    test = row["test"]
    test_file = test.split("::", 1)[0]
    try:
        tree: ast.Module | None = ast.parse((root / test_file).read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        tree = None
    if tree is not None and _is_e2e(tree, test):
        return CASE_E2E
    fix_repo, _, sha = row["fix"].partition("@")
    if fix_repo.lower() != repo.lower():
        return "its fix is in another repository (%s), whose parent this tree does not hold" % fix_repo
    if tree is None:
        return None
    parent, _why = _resolve_parent(root, sha)
    if parent is None:
        return None
    added, _why = _fix_added(root, parent, sha)
    if not added:
        return None
    covered = set(_support_of(row))
    imported = sorted((_imported_files(test_file, tree) & added) - covered - {test_file})
    if imported:
        return "the test imports %s, which the fix itself adds, so the parent has nothing to import" % ", ".join(imported)
    return None


def _run_exists(row: dict, run) -> tuple[bool, str]:
    """(True, "") when the run of `red_on_old` exists (`gh api repos/<o>/<r>/actions/runs/<N>` answers with that id, and the job of a
    `/job/<M>` URL belongs to it), else (False, why)."""
    m, why = _red_run(row, "test-on-base", False)
    if m is None:
        return False, why
    repo, run_id, job = m.group(1), m.group(2), m.group(3)
    got = _call(run, ["gh", "api", "repos/%s/actions/runs/%s" % (repo, run_id)])
    if got.returncode != 0:
        return False, "gh could not read run %s of %s (exit %d): %s" % (run_id, repo, got.returncode, got.stderr.strip()[-200:])
    try:
        found = str(json.loads(got.stdout)["id"])
    except (ValueError, KeyError, TypeError):
        return False, "the answer for run %s is not the JSON that the API returns" % run_id
    if found != run_id:
        return False, "the API answered with run %s for red_on_old, which names run %s" % (found, run_id)
    if job:
        why, _labels = _job_belongs(run, repo, run_id, job)
        if why:
            return False, why
    return True, ""


def _judge_pytest(row: dict, root: Path, repo: str, python: str, run) -> tuple[bool, str, str | None]:
    """(green, what happened, what to do or None) for a new pytest row born in this event."""
    fixed: set[str] | None = None
    if row["fix"].partition("@")[0].lower() == repo.lower():
        parent, _why = _resolve_parent(root, row["fix"].partition("@")[2])
        if parent is not None:
            fixed = _fix_files(root, parent, row["fix"].partition("@")[2])[0]
    red = _support_red(row, root, fixed)
    if red is not None:
        return False, red[0], red[1]
    case = _structural_case(row, root, repo)
    carries = "red_on_old" in row or "red_kind" in row
    if case is None:
        if carries:
            return (False, "a pytest row the parent can prove does not carry red_on_old: the parent of its fix %s can run the test" % row["fix"].partition("@")[2][:12],
                    "remove red_on_old and red_kind: the run on the parent is the proof")
        return _prove_pytest(row, root, python)
    needs = STRUCTURAL_NEEDS + ("; or, if the module is only scaffolding of the test, name it in `support`" if "imports" in case else "")
    if not carries:
        return False, "this row cannot be proved on the parent of its fix: %s" % case, needs
    exists, why = _run_exists(row, run)
    if not exists:
        return False, why, "point red_on_old at a run that exists, in which this test failed on the old code"
    return True, "red_on_old %s exists (%s)" % (row["red_on_old"], case), None


_NODE_IMPORT = re.compile(r"""\b(?:from|import)\s*\(?\s*['"](\.\.?/[^'"\n]+)['"]""")


def _node_imports(head: Path, rel: str, scope: str, files: dict[str, str] | None = None) -> set[str]:
    """The files of the scope folder that the ES module `rel` imports by a relative specifier (`from './x.mjs'`, `import './x.mjs'`,
    `import('./x.mjs')`), as paths relative to `head`. With `files` (tree path -> file of `head`, see `_juggler_files`) `rel` and the result are
    tree paths, and a module is the file `files` holds for its path."""
    try:
        text = (head / (files[rel] if files is not None else rel)).read_text(encoding="utf-8", errors="replace")
    except (OSError, KeyError):
        return set()
    out: set[str] = set()
    for spec in _NODE_IMPORT.findall(text):
        found = posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec))
        if (found == scope or found.startswith(scope + "/")) and (found in files if files is not None else (head / found).is_file()):
            out.add(found)
    return out


def _node_files_to_copy(head: Path, test_file: str, fixed: set[str] | frozenset[str] = frozenset(),
                        kept: set[str] | None = None, files: dict[str, str] | None = None) -> list[str]:
    """What is copied from the head onto the parent for a node: row: the test file and the ES modules it imports from its own folder (its
    `tests/` folder when it sits in one), transitively, as `_files_to_copy` does for a pytest row. A file in `fixed` (the files the fix commit
    changes) is never copied, and its imports are not followed; the ones that the test needs are added to `kept`. With `files` the paths
    (`test_file`, `fixed`, `kept` and the result) are tree paths, see `_node_imports`."""
    scope = _import_scope(test_file)
    wanted: set[str] = {test_file}
    todo = [test_file]
    while todo and scope:
        rel = todo.pop()
        for found in _node_imports(head, rel, scope, files) - wanted:
            if found in fixed:
                if kept is not None:
                    kept.add(found)
                continue
            wanted.add(found)
            todo.append(found)
    return sorted(wanted)


def _juggler_files(top: Path) -> dict[str, list[str]]:
    """{tree path: the `src` folders of `top` that hold it} for every file under `<folder>/src/juggler/` of `top`: the tree path of
    `automation/juggler/src/juggler/tests/x.mjs` is `juggler/tests/x.mjs`, and the file of a tree path in `src` folder S is `S/<tree path>`.
    The materialized tree is the union of these folders, with one file per path."""
    out: dict[str, list[str]] = {}
    for src in _series_src_dirs(top):
        for here, dirs, names in os.walk(top / src / "juggler"):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules")]
            for name in names:
                out.setdefault((Path(here) / name).relative_to(top / src).as_posix(), []).append(src)
    return out


def _double_paths(files: dict[str, list[str]], where: str) -> str | None:
    """The reason when a tree path is held by more than one `src` folder in `where` ("the parent", "the head"), else None."""
    double = {path: srcs for path, srcs in sorted(files.items()) if len(srcs) > 1}
    if not double:
        return None
    return ("%s holds %d path(s) of juggler/ in more than one folder (%s): the materialized tree has one file per path, so each path "
            "must be in one folder" % (where, len(double), "; ".join("%s: %s" % (p, ", ".join(s + "/" + p for s in srcs)) for p, srcs in double.items())))


def _node_union(root: Path, tree: Path, union: Path, test_path: str, fixed: set[str]) -> str | None:
    """Make in `union` the tree the series runs its node tests in, from the parent worktree `tree` and the head `root`; None, or why it
    cannot be made. `juggler/` is the union of every `<folder>/src/juggler/` of the parent; the test file and the ES modules it imports
    (tree path `test_path`, scope see `_import_scope`) come from the head, resolved by tree path in the union of the head, and never a file
    of `fixed` (the series paths of the files the fix commit changes) other than the test file."""
    parent_files = _juggler_files(tree)
    head_files = _juggler_files(root)
    for files, where in ((parent_files, "the parent of the fix"), (head_files, "the head")):
        why = _double_paths(files, where)
        if why:
            return why
    for path, (src,) in parent_files.items():
        (union / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tree / src / path, union / path)
    srcs = {s for files in (parent_files, head_files) for held in files.values() for s in held}
    fixed_paths = {f[len(s) + 1:] for f in fixed for s in srcs if f.startswith(s + "/juggler/")}
    head_of = {path: held[0] + "/" + path for path, held in head_files.items()}
    kept: set[str] = set()
    copy = _node_files_to_copy(root, test_path, fixed_paths - {test_path}, kept, head_of)
    missing = sorted(path for path in kept if not (union / path).is_file())
    if missing:
        return "the fix adds test infrastructure the test needs: put the helper in its own commit before the fix (%s)" % ", ".join(missing)
    for path in copy:
        if path not in head_of:
            return "the file of the test cannot be run: %s is no file of the head under <folder>/src/juggler/" % path
        (union / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / head_of[path], union / path)
    return None


def _run_tree(cmd: list[str], cwd: Path, env: dict, timeout: int) -> subprocess.CompletedProcess:
    """subprocess.run that, on a timeout, kills the whole tree of the process (node --test starts a child per file) before it raises."""
    kwargs: dict = {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)} if os.name == "nt" else {"start_new_session": True}
    proc = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            errors="replace", **kwargs)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                proc.kill()
        proc.communicate()
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _first_lines(text: str, n: int = 2) -> str:
    return " | ".join([ln.strip() for ln in text.splitlines() if ln.strip()][:n])


def _prove_node(row: dict, root: Path) -> tuple[bool, str]:
    """(proved, what happened) for one node: row whose fix is in this repository: its test file runs with `node --test` on the parent of the fix
    and at least one testcase must FAIL BY ASSERTION. A row in the form "tree" runs in the parent worktree; a row in the form "series" (see
    `resolve_node_file`) runs from the root of `_node_union`, the tree the series runs its node tests in."""
    test = row["test"]
    sha = row["fix"].partition("@")[2]
    node = shutil.which("node")
    if node is None:
        return False, "node is not on the PATH: a node: row is proved by running `node --test` on the parent of its fix, install node on this runner"
    test_file, why = resolve_node_file(root, node_path(test))
    if test_file is None:
        return False, "the file of the test cannot be run: %s" % why
    parent, why = _resolve_parent(root, sha)
    if parent is None:
        return False, why
    fixed, why = _fix_files(root, parent, sha)
    if fixed is None:
        return False, why
    base = Path(tempfile.mkdtemp(prefix="prove-"))
    tree = base / "tree"
    added = False
    try:
        made = _git_out(root, "worktree", "add", "--detach", "--quiet", str(tree), parent)
        if made.returncode != 0:
            return False, "git could not make the worktree at the parent %s of the fix: %s" % (parent[:12], made.stderr.strip()[-300:])
        added = True
        if test_file != node_path(test):
            union = base / "union"
            union.mkdir()
            why = _node_union(root, tree, union, node_path(test), fixed)
            if why is not None:
                return False, why
            return _run_node(node, test, union, node_path(test), parent, sha, base)
        kept: set[str] = set()
        copy = _node_files_to_copy(root, test_file, fixed - {test_file}, kept)
        missing = sorted(rel for rel in kept if not (tree / rel).is_file())
        if missing:
            return False, ("the fix adds test infrastructure the test needs: put the helper in its own commit before the fix (%s)"
                           % ", ".join(missing))
        for rel in copy:
            dest = tree / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / rel, dest)
        return _run_node(node, test, tree, test_file, parent, sha, base)
    finally:
        if added:
            _git_out(root, "worktree", "remove", "--force", str(tree))
        _git_out(root, "worktree", "prune")
        shutil.rmtree(base, ignore_errors=True)


def _run_node(node: str, test: str, cwd: Path, test_file: str, parent: str, sha: str, base: Path) -> tuple[bool, str]:
    """(proved, what happened): `node --test` on `test_file` (a path under `cwd`, which is the working directory) and the judgment of its junit."""
    junit = base / "parent.xml"
    # the tap reporter to stdout is only for the words of a file that fails to load: the junit holds "test failed" for it
    cmd = [node, "--test", "--test-reporter=junit", "--test-reporter-destination=%s" % junit, "--test-reporter=tap", "--test-reporter-destination=stdout"]
    title = node_title(test)
    if title is not None:
        cmd.append("--test-name-pattern=^%s$" % re.escape(title))
    cmd.append(test_file)
    try:
        run = _run_tree(cmd, cwd, dict(os.environ), PROVE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, "no proof: the test did not finish in %d seconds on the parent %s" % (PROVE_TIMEOUT, parent[:12])
    except OSError as exc:
        return False, "no proof: could not run %s (%s)" % (node, exc)
    tail = _first_lines(run.stderr + chr(10) + run.stdout)
    try:
        cases = list(ET.parse(junit).getroot().iter("testcase"))
    except (OSError, ET.ParseError):
        return False, "no proof: node wrote no junit file on the parent %s (exit %s): %s" % (parent[:12], run.returncode, tail)
    failures: list[str] = []  # the text of every failure or error of every testcase
    for case in cases:
        for el in [*case.findall("failure"), *case.findall("error")]:
            failures.append((el.get("message") or "") + chr(10) + (el.text or ""))
    for text in failures:
        if "ERR_ASSERTION" in text or "AssertionError" in text:
            return True, "it fails by assertion on the parent %s (as required): %s" % (parent[:12], _first_lines(text, 1))
    if failures:
        loading = [ln[2:].strip() for ln in run.stdout.splitlines() if ln.startswith("# ") and re.search(r"Error|Cannot", ln)]
        return False, ("no proof: the test fails on the parent %s, but not by assertion: %s%s"
                       % (parent[:12], _first_lines(failures[0], 1), " (%s)" % loading[0][:300] if loading else ""))
    # when no test matches, node writes one passed case named by the file itself (its path as given, with the separators of the system):
    # it is no test that ran
    ran = [c for c in cases if c.find("skipped") is None and (c.get("name") or "").replace("\\", "/") not in (test_file, posixpath.basename(test_file))]
    if run.returncode == 0 and ran:
        return False, "this test does not prove the defect: it passes on the parent of its fix %s (%d testcase(s) passed)" % (sha[:12], len(ran))
    return False, "no proof: no testcase ran on the parent %s (exit %s, %d testcase(s) in the junit): %s" % (parent[:12], run.returncode, len(cases), tail)


# ---- the proof of a gtest:, xpcshell: or compile: row: a red run of the series before the fix, read through the GitHub API


def _run_cmd(argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)


def _call(run, argv: list[str]) -> subprocess.CompletedProcess:
    """`run(argv)` (the real one is `_run_cmd`; a test injects a fake) that never raises: a command that cannot run is exit 127."""
    try:
        return run(argv)
    except (OSError, subprocess.SubprocessError) as exc:
        return subprocess.CompletedProcess(argv, 127, "", str(exc))


_RUN_URL = re.compile(r"^([\w.-]+/[\w.-]+)/actions/runs/(\d+)(?:/job/(\d+))?$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
JUNIT_PREFIXES = ("junitpart-", "junit-")
PLAN_ARTIFACT = "release-plan"


def _json_values(text: str) -> list:
    """The JSON values of `gh api --paginate` output (one document per page, concatenated)."""
    decoder = json.JSONDecoder()
    out: list = []
    pos = 0
    while True:
        while pos < len(text) and text[pos].isspace():
            pos += 1
        if pos >= len(text):
            return out
        value, pos = decoder.raw_decode(text, pos)
        out.append(value)


def _artifact_names(run, repo: str, run_id: str) -> tuple[list[str] | None, str]:
    got = _call(run, ["gh", "api", "--paginate", "repos/%s/actions/runs/%s/artifacts" % (repo, run_id)])
    if got.returncode != 0:
        return None, "gh could not list the artifacts of run %s (exit %d): %s" % (run_id, got.returncode, got.stderr.strip()[-200:])
    try:
        names = [a["name"] for page in _json_values(got.stdout) for a in page["artifacts"] if not a.get("expired")]
    except (ValueError, KeyError, TypeError):
        return None, "the artifact list of run %s is not the JSON that the API returns" % run_id
    return names, ""


def _download(run, repo: str, run_id: str, name: str, dest: Path) -> str:
    """"" when the artifact is in `dest`, else the reason."""
    got = _call(run, ["gh", "run", "download", run_id, "-R", repo, "-n", name, "-D", str(dest)])
    if got.returncode != 0:
        return "gh could not download the artifact %s of run %s (exit %d): %s" % (name, run_id, got.returncode, got.stderr.strip()[-200:])
    return ""


def _series_commit(run, repo: str, run_id: str, names: list[str], work: Path) -> tuple[str | None, str]:
    """(the `series_commit` of the run's release-plan artifact, "") or (None, the reason)."""
    if PLAN_ARTIFACT not in names:
        return None, "run %s has no %s artifact, so the commit it built cannot be known" % (run_id, PLAN_ARTIFACT)
    dest = work / PLAN_ARTIFACT
    why = _download(run, repo, run_id, PLAN_ARTIFACT, dest)
    if why:
        return None, why
    for path in sorted(dest.rglob("release-plan.json")):
        try:
            sha = json.loads(path.read_text(encoding="utf-8")).get("series_commit")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(sha, str) and _SHA.match(sha):
            return sha, ""
    return None, "the %s artifact of run %s holds no release-plan.json with a series_commit" % (PLAN_ARTIFACT, run_id)


def _fix_is_absent(run, root: Path, fix: str, series: str) -> tuple[bool, str]:
    """(True, "") when `git merge-base --is-ancestor <fix> <series>` is false in the clone at `root`; (False, why) when the run contains the
    fix, or when that cannot be decided (a commit the clone lacks is fetched; a shallow clone is deepened, since its history proves an
    ancestry and never its absence)."""
    def git(*args: str) -> subprocess.CompletedProcess:
        return _call(run, ["git", "-C", str(root), *args])

    def shallow() -> bool:
        return git("rev-parse", "--is-shallow-repository").stdout.strip() == "true"

    def ancestry() -> int:
        return git("merge-base", "--is-ancestor", fix, series).returncode

    code = ancestry()
    if code not in (0, 1):
        for sha in (fix, series):
            if git("cat-file", "-e", sha + "^{commit}").returncode != 0:
                git("fetch", "--no-tags", "--quiet", "origin", sha)
        code = ancestry()
    if code == 1 and shallow():
        git("fetch", "--no-tags", "--quiet", "--unshallow", "origin")
        code = 128 if shallow() else ancestry()
    if code == 0:
        return False, "the series commit %s of that run contains the fix %s, so the run is not on the old code" % (series[:12], fix[:12])
    if code == 1:
        return True, ""
    return False, "it cannot be decided whether the series commit %s contains the fix %s (git exit %d)" % (series[:12], fix[:12], code)


def _red_run(row: dict, kind: str, need_job: bool) -> tuple[re.Match | None, str]:
    red = row.get("red_on_old")
    m = _RUN_URL.match(red) if isinstance(red, str) else None
    if m is None or row.get("red_kind") != kind or (need_job and m.group(3) is None):
        form = "<owner>/<repo>/actions/runs/<digits>/job/<digits>" if need_job else "<owner>/<repo>/actions/runs/<digits>[/job/<digits>]"
        return None, "this row is proved by a red run on the series before its fix: it needs red_on_old (%s) and red_kind %r" % (form, kind)
    return m, ""


def _job_belongs(run, repo: str, run_id: str, job: str) -> tuple[str, list[str]]:
    """("", the runs-on `labels` of the job) when `gh api repos/<repo>/actions/jobs/<job>` says the job is a job of run `run_id`, else
    (the reason, [])."""
    got = _call(run, ["gh", "api", "repos/%s/actions/jobs/%s" % (repo, job)])
    if got.returncode != 0:
        return "gh could not read job %s (exit %d): %s" % (job, got.returncode, got.stderr.strip()[-200:]), []
    try:
        data = json.loads(got.stdout)
        owner = data["run_id"]
    except (ValueError, KeyError, TypeError):
        return "the answer for job %s is not the JSON that the API returns" % job, []
    if str(owner) != run_id:
        return "job %s belongs to run %s, not to run %s that red_on_old names" % (job, owner, run_id), []
    labels = data.get("labels")
    return "", [str(x) for x in labels] if isinstance(labels, list) else []


def _label_systems(labels: list[str]) -> set[str]:
    """The systems that the runs-on labels of a job name: the words of a label (split at non-alphanumerics) `win` or `windows` name windows,
    `linux` or `ubuntu` name linux (`latitude-46600227913-1-win-x86_64`, `ubuntu-24.04`, `windows-latest`)."""
    words = {w for label in labels for w in re.split(r"[^a-z0-9]+", label.lower())}
    return ({"windows"} if words & {"win", "windows"} else set()) | ({"linux"} if words & {"linux", "ubuntu"} else set())


def _job_is_of(labels: list[str], job: str, run_id: str, allowed: list[str]) -> str:
    """"" when the labels of the job name exactly one system and it is one of `allowed`, else the reason."""
    systems = _label_systems(labels)
    read = "labels read: [%s]" % ", ".join(labels)
    if len(systems) != 1:
        return ("job %s of run %s has no single system in its runs-on labels (%s names %s)"
                % (job, run_id, read, "both systems" if systems else "no system"))
    system = next(iter(systems))
    if system not in allowed:
        return "job %s of run %s is a %s job (%s), not a job of %s" % (job, run_id, system, read, " or ".join(allowed))
    return ""


def _artifact_os(name: str) -> str | None:
    """The system an artifact name names (`win` or `windows` -> windows, `linux` -> linux, as words of the name split at - and _), else None:
    an artifact that names no system proves nothing."""
    words = set(re.split(r"[^a-z0-9]+", name.lower()))
    if "linux" in words:
        return "linux"
    if words & {"win", "windows"}:
        return "windows"
    return None


def _prove_test_on_base(row: dict, root: Path, run, os_name: str | None = None) -> tuple[bool, str]:
    """A gtest: or xpcshell: row: for each system proved (--os, else each of the row's `os`) a junit artifact of that system holds a case of the
    row's id that failed, and the run's series commit lacks the fix."""
    m, why = _red_run(row, "test-on-base", False)
    if m is None:
        return False, why
    repo, run_id = m.group(1), m.group(2)
    fix = row["fix"].partition("@")[2]
    if m.group(3):
        why, _ = _job_belongs(run, repo, run_id, m.group(3))
        if why:
            return False, why
    work = Path(tempfile.mkdtemp(prefix="prove-run-"))
    try:
        names, why = _artifact_names(run, repo, run_id)
        if names is None:
            return False, why
        series, why = _series_commit(run, repo, run_id, names, work)
        if series is None:
            return False, why
        absent, why = _fix_is_absent(run, root, fix, series)
        if not absent:
            return False, why
        parts = [n for n in names if n.startswith(JUNIT_PREFIXES)]
        if not parts:
            return False, "run %s has no junit artifact (a name that starts with junitpart- or junit-)" % run_id
        downloaded: dict[str, list[ci_skips.Case]] = {}
        proofs: list[str] = []
        for system in ([os_name] if os_name is not None else _oses(row)):
            mine = [n for n in parts if _artifact_os(n) == system]
            seen: list[ci_skips.Case] = []
            for name in mine:
                if name not in downloaded:
                    why = _download(run, repo, run_id, name, work / name)
                    if why:
                        return False, why
                    downloaded[name] = _read_cases(work / name)[0]
                hits = _named_cases(row["test"], downloaded[name])
                if any(c.failed for c in hits):
                    proofs.append("artifact " + name)
                    break
                seen += hits
            else:
                read = ", ".join(mine) if mine else "no junit artifact names %s; the junit artifacts of run %s are %s" % (system, run_id, ", ".join(parts))
                if seen:
                    return False, ("no failed case in an artifact of %s in run %s: this test does not prove the defect, its case did not fail (%s) (artifacts read: %s)"
                                   % (system, run_id, seen[0].outcome, read))
                return False, "no failed case in an artifact of %s in run %s: no case of this id (artifacts read: %s)" % (system, run_id, read)
        return True, "it failed in run %s (%s) on the series %s, which lacks the fix %s" % (run_id, ", ".join(proofs), series[:12], fix[:12])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _prove_compile(row: dict, root: Path, run, os_name: str | None = None) -> tuple[bool, str]:
    """A compile: row: the job is a job of the system proved (--os, else one of the row's `os`), its log holds the row's `error` verbatim,
    and the series commit of its run lacks the fix."""
    m, why = _red_run(row, "compile-on-base", True)
    if m is None:
        return False, why
    error = row.get("error")
    if not _text(error):
        return False, "a compile row needs `error`, the exact compiler error line"
    repo, run_id, job = m.group(1), m.group(2), m.group(3)
    fix = row["fix"].partition("@")[2]
    why, labels = _job_belongs(run, repo, run_id, job)
    if why:
        return False, why
    why = _job_is_of(labels, job, run_id, [os_name] if os_name is not None else _oses(row))
    if why:
        return False, why
    work = Path(tempfile.mkdtemp(prefix="prove-run-"))
    try:
        names, why = _artifact_names(run, repo, run_id)
        if names is None:
            return False, why
        series, why = _series_commit(run, repo, run_id, names, work)
        if series is None:
            return False, why
        absent, why = _fix_is_absent(run, root, fix, series)
        if not absent:
            return False, why
        log = _call(run, ["gh", "api", "repos/%s/actions/jobs/%s/logs" % (repo, job)])
        if log.returncode != 0:
            return False, "gh could not read the log of job %s (exit %d): %s" % (job, log.returncode, log.stderr.strip()[-200:])
        if error not in log.stdout:
            return False, "the log of job %s does not contain the error line %r" % (job, error)
        return True, "the build of job %s failed with that error line on the series %s, which lacks the fix %s" % (job, series[:12], fix[:12])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _junit_hint(what: str) -> str:
    """The end of the fix line of a gtest:/xpcshell: row: the system whose junit lacks the failed case, when `what` names it."""
    m = re.search(r"no failed case in an artifact of (linux|windows)", what)
    return "%s junit holds a failed case of this id" % m.group(1) if m else "junit artifact holds a failed case of this id"


def _prove_one(row: dict, root: Path, python: str, run=_run_cmd, os_name: str | None = None) -> tuple[bool, str]:
    """(proved, what happened) for one row whose fix is in this repository."""
    kind = kind_of(row["test"])
    if kind == "pytest":
        return _prove_pytest(row, root, python)[:2]
    if kind == "node":
        return _prove_node(row, root)
    if kind in ("gtest", "xpcshell"):
        return _prove_test_on_base(row, root, run, os_name)
    if kind == "compile":
        return _prove_compile(row, root, run, os_name)
    return False, "a %s id cannot be proved here: only a pytest, node:, gtest:, xpcshell: or compile: id can" % kind


def new_rows(rows: list[dict], main_registry: str | None) -> tuple[list[dict], list[str]]:
    """(the rows of `rows` that main's registry does not have, problems). A registry that is not on main yet makes every row new; a row
    that replaces a row of main (`replaced.old`) is that row under a new id, and is not new."""
    if main_registry is None or not Path(main_registry).exists():
        return list(rows), []
    old_rows, problems = load_registry(main_registry, "main registry")
    if old_rows is None:
        return [], problems
    known = {r.get("test") for r in old_rows}
    fresh = [r for r in rows if r.get("test") not in known
             and not (isinstance(r.get("replaced"), dict) and r["replaced"].get("old") in known)]
    return fresh, []


def load_start_list(path: str) -> tuple[dict[str, dict] | None, list[str]]:
    """({test id: entry}, problems) of a start list file: a JSON array of objects whose `test` is a string, with no id twice. None when the file is unusable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, [_line(str(path), "the start list is missing or not valid JSON (%s)" % exc, "write it with `ci_regressions.py start-list`")]
    if not isinstance(data, list):
        return None, [_line(str(path), "the start list is not a JSON array", "write it with `ci_regressions.py start-list`")]
    found: dict[str, dict] = {}
    problems: list[str] = []
    for i, entry in enumerate(data, 1):
        if not (isinstance(entry, dict) and isinstance(entry.get("test"), str)):
            problems.append(_line(str(path), "entry %d is not an object with a `test` string" % i, "write it with `ci_regressions.py start-list`"))
        elif entry["test"] in found:
            problems.append(_line(str(path), "the id %s is listed twice" % entry["test"], "list each id once"))
        else:
            found[entry["test"]] = entry
    return (found if not problems else None), problems


DEFAULT_REGISTRY = "ci/regressions.json"


def _registry_path(registry: str, root: Path) -> str:
    """The path of the registry relative to the root of the repository, in POSIX form; `ci/regressions.json` when the registry is not under the root."""
    try:
        return Path(registry).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return DEFAULT_REGISTRY


def _adds_the_row(run, repo: str, number: str, pr: str, test: str, registry_path: str) -> tuple[bool, str]:
    """(True, "") when the pull request `pr` ADDED the row `test` to the registry: among its files (`gh api --paginate repos/<repo>/pulls/<N>/files`) the one
    whose `filename` is `registry_path`, with `status` added or modified, has a line in its `patch` that starts with `+` and whose text, without the
    leading spaces, starts with `"test": ` and the id as JSON (a line `"old": ...` of a `replaced` is not one), and NO line that starts with `-` and
    has the same text: only a NET addition is a birth, a row that the patch also removes (a rename, a reorder or a rewrite of the row) was already there.
    (False, why) otherwise; what cannot be decided (no patch, an answer that is not the JSON of the API, a `gh` that fails) is red."""
    prefix = "a row born in another event is proved by the pull request that carried it: "
    got = _call(run, ["gh", "api", "--paginate", "repos/%s/pulls/%s/files" % (repo, number)])
    if got.returncode != 0:
        return False, prefix + "gh could not list the files of %s (exit %d): %s, so it cannot be decided whether it added the row" % (pr, got.returncode, got.stderr.strip()[-200:])
    try:
        files = [f for page in _json_values(got.stdout) for f in page if f.get("filename") == registry_path]
    except (ValueError, TypeError, AttributeError):
        return False, prefix + "the files of %s are not the JSON that the API returns, so it cannot be decided whether it added the row" % pr
    changed = [f for f in files if f.get("status") in ("added", "modified")]
    if not changed:
        return False, prefix + "%s does not touch the registry %s, so it did not add this row" % (pr, registry_path)
    patch = changed[0].get("patch")
    if not isinstance(patch, str):
        return False, prefix + "the files of %s give no patch for %s (the diff is too big for the API), so it cannot be decided whether it added the row" % (pr, registry_path)
    wanted = '"test": ' + json.dumps(test)
    lines = patch.splitlines()
    if not any(ln.startswith("+") and not ln.startswith("+++") and ln[1:].lstrip().startswith(wanted) for ln in lines):
        return False, prefix + "%s did not add this row: no line that it adds to %s starts with %s" % (pr, registry_path, wanted)
    if any(ln.startswith("-") and not ln.startswith("---") and ln[1:].lstrip().startswith(wanted) for ln in lines):
        return False, (prefix + "%s both removes and adds the line that starts with %s in %s, so the row was already there and it is not new in that pull request "
                       "(a rename, a reorder or a rewrite of the row is not a birth): prove the row in the pull request that first added it, or add it again "
                       "in the pull request that proves it" % (pr, wanted, registry_path))
    return True, ""


def _born_elsewhere(run, pr: str, test: str, registry_path: str = DEFAULT_REGISTRY) -> tuple[bool, str]:
    """(True, what) when the pull request `pr` (`<owner>/<repo>#<N>`) is merged, its head commit has green regressions-prove check-runs (at least one, every
    one `success`) and it ADDED the row `test` to the registry at `registry_path` (see `_adds_the_row`); (False, why) otherwise or when `gh` fails."""
    repo, _, number = pr.partition("#")
    got = _call(run, ["gh", "api", "repos/%s/pulls/%s" % (repo, number)])
    if got.returncode != 0:
        return False, "a row born in another event is proved by the pull request that carried it: gh could not read %s (exit %d): %s" % (pr, got.returncode, got.stderr.strip()[-200:])
    try:
        data = json.loads(got.stdout)
        merged = data.get("merged_at")
        head = data["head"]["sha"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False, "a row born in another event is proved by the pull request that carried it: the answer for %s is not the JSON that the API returns" % pr
    if not merged:
        return False, "a row born in another event is proved by the pull request that carried it: %s is not merged" % pr
    got = _call(run, ["gh", "api", "--paginate", "repos/%s/commits/%s/check-runs" % (repo, head)])
    if got.returncode != 0:
        return False, ("a row born in another event is proved by the pull request that carried it: gh could not read the check-runs of the head commit %s of %s (exit %d): %s"
                       % (head[:12], pr, got.returncode, got.stderr.strip()[-200:]))
    try:
        checks = [c for page in _json_values(got.stdout) for c in page["check_runs"] if "regressions-prove" in str(c.get("name"))]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False, "a row born in another event is proved by the pull request that carried it: the check-runs of %s are not the JSON that the API returns" % head[:12]
    if not checks or any(c.get("conclusion") != "success" for c in checks):
        seen = ", ".join("%s=%s" % (c.get("name"), c.get("conclusion")) for c in checks)
        return False, ("a row born in another event is proved by the pull request that carried it: %s has no green regressions-prove check on its head commit %s%s"
                       % (pr, head[:12], " (%s)" % seen if seen else ""))
    added, why = _adds_the_row(run, repo, number, pr, test, registry_path)
    if not added:
        return False, why
    return True, "born in %s (merged), whose head commit %s has green regressions-prove checks and which adds the row to %s" % (pr, head[:12], registry_path)


def _foreign_fix(run, row: dict, repo: str) -> tuple[bool, str]:
    """(True, "") when the fix of the row is in `repo` (nothing to check here: the parent is in this clone) or, when it is in another repository, when
    (1) the commit exists there (`gh api repos/<fix repo>/commits/<sha>` answers and its `sha` is the row's, in lower case) and (2) a row that carries
    `red_on_old` cites a run of the repository of the fix OR of `repo`, the one that carries the registry (the letters of the name do not matter in
    either). (False, why) otherwise."""
    fix_repo, _, sha = row["fix"].partition("@")
    if fix_repo.lower() == repo.lower():
        return True, ""
    got = _call(run, ["gh", "api", "repos/%s/commits/%s" % (fix_repo, sha)])
    if got.returncode != 0:
        return False, ("the fix %s is not a commit that gh can read in %s (exit %d): %s"
                       % (sha[:12], fix_repo, got.returncode, got.stderr.strip()[-200:]))
    try:
        found = str(json.loads(got.stdout)["sha"]).lower()
    except (ValueError, KeyError, TypeError):
        return False, "the answer for the commit %s of %s is not the JSON that the API returns" % (sha[:12], fix_repo)
    if found != sha.lower():
        return False, "the API answered with commit %s for the fix %s of %s" % (found[:12], sha[:12], fix_repo)
    red = row.get("red_on_old")
    if red is not None:
        m = _RUN_URL.match(red) if isinstance(red, str) else None
        if m is None:
            return False, "red_on_old (%r) is not the URL of a run, so it cannot be told whether it is a run of %s (the repository of the fix) or of %s (the one of the registry)" % (red, fix_repo, repo)
        if m.group(1).lower() not in (fix_repo.lower(), repo.lower()):
            return False, ("the run cited by red_on_old is of %s, neither the repository of the fix (%s) nor the one of the registry (%s)"
                           % (m.group(1), fix_repo, repo))
    return True, ""


def prove(registry: str, main_registry: str | None, repo: str, root: Path, python: str, junit: str | None,
          os_name: str | None = None, run=_run_cmd, event_pr: str | None = None, start_list: str | None = None) -> tuple[list[str], list[str]]:
    """(the lines to print, the problems). One line per new row; the problems are the red ones. `run(argv)` runs the `gh` and `git`
    commands of the rows that are proved through the GitHub API. `main_registry` is the registry of the base of the event. A new row whose id
    is in the start list is green and is not run again; with `event_pr` (`<owner>/<repo>#<N>`), a new row whose `pr` is another one was born in
    another event and is green when that pull request is merged, has green regressions-prove checks on its head commit and ADDED the row to the registry;
    any other new row is proved here (`_judge_pytest` for a pytest row). Before either, a new row whose fix is in another repository is checked by `_foreign_fix`
    (the commit exists there, and the run of `red_on_old` is of the repository of the fix or of the one of the registry)."""
    rows, load_problems = load_registry(registry)
    if rows is None:
        return [], load_problems
    fresh, old_problems = new_rows(rows, main_registry)
    if old_problems:
        return [], old_problems
    listed: dict[str, dict] = {}
    if start_list is not None:
        found, list_problems = load_start_list(start_list)
        if found is None:
            return [], list_problems
        listed = found
    lines: list[str] = []
    problems: list[str] = []
    cases: list[tuple[str, str | None]] = []  # (test id, the failure text or None)
    for row in fresh:
        test = row.get("test")
        fix = row.get("fix")
        if not (isinstance(test, str) and isinstance(fix, str) and _FIX.match(fix)):
            continue  # check reports a malformed row; there is nothing to run
        if os_name is not None and os_name not in _oses(row):
            continue
        where = "%s row (%s)" % (registry, test)
        if test in listed:
            entry = listed[test]
            lines.append("%s: in the start list (proof: %s%s)" % (test, entry.get("pr"), ", %s" % entry["red_on_old"] if entry.get("red_on_old") else ""))
            continue
        fix_repo, _, sha = fix.partition("@")
        # a fix in another repository is checked before any other verdict, whatever the kind of the row (pytest, e2e or not) and in which event the row was born
        exists, why = _foreign_fix(run, row, repo)
        if not exists:
            problems.append(_line(where, why, "point `fix` at a commit of %s that exists and, when the row carries red_on_old, at a run of %s (the repository of the fix) or of %s (the one of the registry)"
                                  % (fix_repo, fix_repo, repo)))
            cases.append((test, why))
            continue
        pr = row.get("pr")
        if event_pr is not None and isinstance(pr, str) and pr.lower() != event_pr.lower():
            registry_path = _registry_path(registry, root)
            ok, what = _born_elsewhere(run, pr, test, registry_path)
            if ok:
                lines.append("%s: %s" % (test, what))
            else:
                problems.append(_line(where, what, "merge the pull request %s with its regressions-prove checks green and the row added to %s, or add the row again in the pull request that proves it"
                                      % (pr, registry_path)))
                cases.append((test, what))
            continue
        how: str | None = None
        if kind_of(test) == "pytest":
            ok, what, how = _judge_pytest(row, root, repo, python, run)
        elif fix_repo.lower() != repo.lower():
            lines.append("%s: proved by %s's pull request (its fix %s is not in %s)" % (test, fix_repo, sha[:12], repo))
            continue
        else:
            ok, what = _prove_one(row, root, python, run, os_name)
        if ok:
            lines.append("OK %s: %s" % (test, what))
            cases.append((test, None))
        else:
            if how is None:
                if kind_of(test) in ("pytest", "node"):
                    how = ("make the test fail by assertion on the code before the fix (it must hold the assertion that the fix makes true, and "
                           "run on its own with the parent's files and the paths of `support`), or correct the row's `fix` sha")
                else:
                    how = ("point red_on_old at a run of the series from before the fix (the series_commit of its release-plan must not contain it) "
                           "whose %s, or correct the row's `fix` sha"
                           % ("job log holds `error`, with the job in the URL and a runs-on label that names the system proved" if kind_of(test) == "compile" else _junit_hint(what)))
            problems.append(_line(where, what, how))
            cases.append((test, what))
    if not fresh:
        lines.append("OK ci_regressions prove: no new row")
    elif not cases and not problems:
        lines.append("OK ci_regressions prove: no new row to prove here")
    if junit is not None:
        suite = ET.Element("testsuite", name="regressions-prove", tests=str(len(cases)), failures=str(sum(1 for _, f in cases if f)))
        for test, failure in cases:
            case = ET.SubElement(suite, "testcase", classname="regressions-prove", name=test)
            if failure:
                ET.SubElement(case, "failure", message=failure)
        Path(junit).parent.mkdir(parents=True, exist_ok=True)
        ET.ElementTree(suite).write(junit, encoding="utf-8", xml_declaration=True)
    return lines, problems


def start_list_text(registry: str, main_registry: str | None) -> tuple[str | None, list[str]]:
    """(the text of the start list, problems): `[{"test", "fix", "pr"[, "red_on_old"]}]` for the rows of the registry that main's registry lacks, in the
    order of the registry, with an indent of one space and a newline at the end. None when the registry fails its schema."""
    rows, problems = load_registry(registry)
    if rows is None or problems:
        return None, problems
    fresh, old_problems = new_rows(rows, main_registry)
    if old_problems:
        return None, old_problems
    out = []
    for r in fresh:
        entry = {"test": r["test"], "fix": r["fix"], "pr": r["pr"]}
        if "red_on_old" in r:
            entry["red_on_old"] = r["red_on_old"]
        out.append(entry)
    return json.dumps(out, indent=1) + "\n", []


# ---------------------------------------------------------------- command line


def ids(registry: str, os_name: str, kind: str = "pytest") -> tuple[list[str] | None, list[str]]:
    """(the ids, problems): the `test` of every row of the registry for os_name whose kind is `kind`, in order; None when the registry fails its schema."""
    rows, problems = load_registry(registry)
    if rows is None or problems:
        return None, problems
    return [r["test"] for r in rows if kind_of(r.get("test")) == kind and os_name in _oses(r)], []



def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ci_regressions.py", description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    c = sub.add_parser("check")
    c.add_argument("--registry", required=True)
    c.add_argument("--main-registry", default=None)
    c.add_argument("--root", type=Path, default=None)
    c.add_argument("--suites", default=None)
    c.add_argument("--python", default=sys.executable)
    c.add_argument("--tree-root", type=Path, default=None)
    c.add_argument("--declared", action="append", default=[])
    k = sub.add_parser("candidate")
    k.add_argument("--registry", action="append", required=True, help="PATH or PATH=PREFIX")
    k.add_argument("--junit-dir", required=True)
    k.add_argument("--os", dest="os_name", required=True, choices=OSES)
    k.add_argument("--renames", action="append", default=[], metavar="MAIN=BRANCH",
                   help="the registry of the branch for a --registry PATH of main (repeatable): a row of main renamed there is judged by its heir")
    k.add_argument("--due-in", action="append", default=None, metavar="OWNER/REPO=GITDIR",
                   help="the checkout of the commit this run uses for that repository (repeatable); a row whose fix it does not contain is not due")
    p = sub.add_parser("prove")
    p.add_argument("--registry", required=True)
    p.add_argument("--main-registry", default=None)
    p.add_argument("--repo", required=True, metavar="OWNER/REPO")
    p.add_argument("--root", type=Path, default=None)
    p.add_argument("--python", default=sys.executable)
    p.add_argument("--junit", default=None)
    p.add_argument("--os", dest="os_name", default=None, choices=OSES)
    p.add_argument("--event-pr", default=None, metavar="OWNER/REPO#N",
                   help="the pull request of this event: a new row whose `pr` is another one was born in another event (judged by that pull request)")
    p.add_argument("--start-list", default=None, metavar="FILE", help="the start list (see `start-list`): its rows are green and are not run again")
    s = sub.add_parser("start-list")
    s.add_argument("--registry", required=True)
    s.add_argument("--main-registry", default=None)
    s.add_argument("--out", required=True)
    i = sub.add_parser("ids")
    i.add_argument("--registry", required=True)
    i.add_argument("--os", dest="os_name", required=True, choices=OSES)
    i.add_argument("--kind", default="pytest", choices=["pytest"])
    args = ap.parse_args(argv)
    if args.mode == "ids":
        found, problems = ids(args.registry, args.os_name, args.kind)
        if found is None:
            for line in problems:
                print(line, file=sys.stderr)
            return 2
        for test in found:
            print(test)
        if not found:
            print("0 %s rows for %s" % (args.kind, args.os_name), file=sys.stderr)
        return 0
    if args.mode == "prove":
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo):
            ap.error("--repo must look like OWNER/REPO")
        if args.event_pr is not None and not _PR.match(args.event_pr):
            ap.error("--event-pr must look like OWNER/REPO#N")
        lines, problems = prove(args.registry, args.main_registry, args.repo, (args.root or Path.cwd()).resolve(), args.python,
                                args.junit, args.os_name, event_pr=args.event_pr, start_list=args.start_list)
        for line in lines + problems:
            print(line)
        return 1 if problems else 0
    if args.mode == "start-list":
        text, problems = start_list_text(args.registry, args.main_registry)
        if text is None:
            for line in problems:
                print(line)
            return 1
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(text.encode("utf-8"))  # bytes, so that a runner's line endings never change them
        print("OK ci_regressions start-list: %d row(s) written to %s" % (len(json.loads(text)), args.out))
        return 0
    if args.mode == "check":
        root = args.root if args.root is not None else Path.cwd()
        problems, summary = check(args.registry, args.main_registry, root, args.suites, args.python, args.tree_root, args.declared)
        ok = "OK ci_regressions check: %s" % summary
    else:
        if any(not split_registry(item)[0] for item in args.registry):
            ap.error("--registry must look like PATH or PATH=PREFIX")
        try:
            due_in = parse_due_in(args.due_in) if args.due_in is not None else None
        except ValueError as exc:
            ap.error(str(exc))
        try:
            renames = parse_renames(args.renames, [split_registry(item)[0] for item in args.registry])
        except ValueError as exc:
            ap.error(str(exc))
        notes: list[str] = []
        problems, summary = candidate(args.registry, args.junit_dir, args.os_name, due_in, notes, renames)
        for line in notes:
            print(line)
        ok = "OK ci_regressions candidate: %s" % summary
    for line in problems:
        print(line)
    if problems:
        return 1
    print(ok)
    return 0


if __name__ == "__main__":
    sys.exit(main())

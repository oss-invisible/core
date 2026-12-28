#!/usr/bin/env python3
"""CI regressions - the registry of regression tests and its checker (stdlib only, Python >= 3.11).

Rule ci-14: every defect that was seen once is closed by a test that failed on the old code, and that test is on a list nobody can
shorten. Each repository has its own registry (the wrapper and the core: ci/regressions.json; the series: tools/regressions.json), a JSON
array with one row per regression test, in the repository where the test lives (its fix may be in another one). The checker is shared:
every repository reads it from the core's main, with its own registry of main, so the judge is never the branch being judged.

A row:

    {"test": "<id>", "os": ["linux", "windows"], "why_os": "<why a narrower list>", "defect": "<one line>",
     "fix": "<owner>/<repo>@<40 hex>", "pr": "<owner>/<repo>#<digits>", "added": "YYYY-MM-DD",
     "replaced": {"old": "<old id>", "why": "<one line>", "pr": "<owner>/<repo>#<digits>", "overturned": "<one line, optional>"}}

A row carries its proof in one of three ways, and the proof is made by the `regressions-prove` job of the pull request that adds the row
(see `prove` below), never by a person:
  - a pytest, `tree:` or `node:` row carries none: the job checks out the parent of the row's fix, runs the test there and requires it to
    fail (a `node:` row: by assertion, see `prove`). `check` refuses `red_on_old` and `red_kind` in a NEW row (a row that main's registry
    does not have) of these three kinds. The older rows
    (the ones already on main when that job began) hold them as history, both or neither, and keep them;
  - a `gtest:` or `xpcshell:` row (the engine's tests run on a build, not on a parent worktree) carries `red_on_old` (the URL of a red run,
    `<owner>/<repo>/actions/runs/<digits>[/job/<digits>]`) and `red_kind` "test-on-base": a run of the series from before the fix in
    which the test failed. `check` requires both in a NEW row; the job checks them against the GitHub API (see `prove`). While that run is
    due, `red_on_old` is the word "pending" (with `red_kind` "test-on-base"): `check` counts and names the pending rows, `publishable` is red
    while one is left, and a pending row can only become a run (the only field that then changes). A test that needs no build of the old code
    is never pending. A `gtest:` whose test file does not compile on the old code (a new or a pending row) has `red_kind` "compile-on-base"
    instead, with `red_on_old` (the run URL WITH `/job/<digits>`), `error` (the compiler's line, naming the test file and its line number)
    and `why` (one line: why the test cannot be written on behaviour that also compiles on the old code): it shows less than a red test, so
    `check` prints these rows by name on a line of their own, each new one with its `why`;
  - a `compile:` row carries `red_on_old` (the run URL WITH `/job/<digits>`), `red_kind` "compile-on-base" and `error` (the exact compiler
    error line, one line): the compiler flag is the guard, the job log of the old code is the proof. `check` requires all three, in any row.
`red_kind` is `test-on-base`, `defect-run` (history only) or `compile-on-base`.

`forced` (a pytest row only) names a pytest plugin of the repository, `tests/forced/<name>.py`, that forces the order in which the defect
shows (a race): `prove` runs the test with `-p tests.forced.<name>` on the parent of the fix, where it must fail, and on the head, where it
must pass. The plugin is copied onto the parent with what it imports from `tests/`, so it may patch only what both commits have.
`os` and `why_os` and `replaced` are optional; `os` defaults to both, and a list narrower than both needs a non-empty `why_os`.
A replaced row is the old row under a new test: it keeps every other field. `replaced.overturned` is for the one other case, a rule that was
wrong: one line that says why. The heir that holds it may also change `defect` and `fix`, and nothing else; it is then a NEW row for its
proof. `check` and `candidate` require it to name another fix, one of the repository of the registry (the GitHub `origin` of the checkout
that holds it; not known, the heir is refused), neither row pending, one heir only, and no run of the old row. `prove` requires that fix
to be a commit of this change (not on origin/main) that changes more than the row's own test (where the id names its file), the registry
and .md files. A pytest or node: heir is then red on the parent of that fix. A gtest:, xpcshell: or compile: heir is not run there: it is
red in a run of the old code, which lacks the fix, and what that run ran is judgement; its JUDGE line says so.
A test id is one of: a pytest node id (`tests/test_x.py::test_y`, a parametrized `[..]` allowed; the file may be in any folder, such as
`tools/tests/` or `scripts/ci/`), `tree:<path>::<name>` (pytest in another tree), `gtest:<Suite>.<Name>`, `xpcshell:<path>`,
`compile:<flag>:<what>` (a guard that is a compiler flag, such as `compile:thread-safety-analysis:StealthBundleFileCache`),
`node:<tree path>[#<title>]` (a Juggler test run with `node --test`: a path `[\\w./-]+\\.m?js` and, after `#`, the free text of the title of
one test in it; without a title every test of the file counts).

    ci_regressions.py check --registry R [--main-registry M] [--root DIR] [--suites FILE] [--python PY] [--tree-root DIR]
                            [--declared FILE ...] [--repo OWNER/REPO]
        schema (every field, no duplicate id); a row whose `fix` is in OWNER/REPO has a `fix` that is an ancestor of HEAD of --root (a
        shallow checkout is completed first): `candidate` never judges a row whose fix the tested commit does not contain. OWNER/REPO is the
        GitHub repository of the `origin` remote of --root, never the job's; --repo is read only for a --root with no such remote. The OK
        line says how many rows were judged and how many name a fix of another repository (those are not judged), or why none was judged.
        A new row (not in M) appended after the last row of M is red unless the end is its place (after the rows of its test file, else after
        those of the file that precedes it in alphabetical order): scripts/registry_row.py writes it there. Only where --root has that
        script: a repository opts in by having it, and the OK line says for which repository the places are checked and for which not.
        Against M a pending row may change its `red_on_old` from "pending" to a run URL, and nothing else (a compile-on-base gtest row also
        its `red_kind`, `error` and `why`).
        Against M a row may change its `fix`, and nothing else, when M's is not an ancestor of origin/main and the new one is, and, when
        M's commit can be read (or fetched from origin), both carry the same change (`git patch-id --stable`); the registry only grows
        against M (a row of M is in R with every field equal; the one
        exception is a row whose `test` changed, when R's row has `replaced.old` equal to M's test, every other field equal (an heir with
        `replaced.overturned`: `defect`, `fix` and the proof fields aside, as above), and the old id is no longer collected - only pytest
        ids and tree: ids can be checked for that, the other kinds are accepted; `overturned` in a new row that replaces no row of M is
        red); when M does
        not exist (the file is not on main yet) the check says so in its OK line and skips this; a `node:` row must have `os` exactly
        ["linux"] and a `why_os` (the node junit of a candidate exists for Linux only), and its file must resolve under --root: the tree path
        itself (the form "tree"), or else the one file `<folder>/src/<tree path>` (the form "series": a patch series keeps a tree path under
        `<folder>/src/`, so `juggler/tests/x.test.mjs` is `automation/juggler/src/juggler/tests/x.test.mjs`; the `src` folders are the first
        one called `src` on every path, with .git and node_modules skipped). No file or several is red. In the form "series" the tree path must
        start with `juggler/`: a series runs its node tests only under juggler/, so a row outside it would never have a result and is red.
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
        with every other field equal to X, or overturning it (`check`'s own rule, `heir_of`, applied here again: the candidate does not
        trust the checks job)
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
        the proof that a new row is red on old, made by GitHub and not by a person. The rows of R whose test id is not in M (a row of a
        rename that carries `replaced.old` of M is the old row, not a new one, unless it holds `replaced.overturned`) are the new rows. A
        pending row is not proved: one "PENDING" line names it. An overturned rule is proved here as a new row, on both legs of its `os`,
        never by the older rule below and never as a renamed or filled row, and every leg prints one "JUDGE OVERTURNED <old test>: was
        <defect>, fix; now <test>: <defect>, fix; why" line, whatever the result: that the old rule was wrong is judgement, and the judge of
        the diff reads that line.
        WHAT IS IMPOSED AND WHAT IS JUDGEMENT. Imposed, red in this run: a new pytest or node: row fails by assertion on the parent of its
        fix; the `fix` of such a row, and of an overturned row of any kind, is a commit of this change (not on origin/main) that changes
        more than the row's own test (where the id names its file), the registry and .md files; a handler of every exception that fails the
        test is red. Judgement, because any list of forbidden forms can be walked around: that the assertion is about the defect, that the
        fix named is the correction, and, for an overturned gtest:, xpcshell: or compile: row, what the run of the old code ran (it is not
        the parent of the fix). So every row this run judges, and does
        not turn red, prints one "JUDGE <test>: ..." line with its fix, the first line of what failed on the parent and what the script
        noticed (a handler of every exception or of a missing thing; a fix that changes only test files and documents): the judge of the
        diff reads all of them. A renamed row (`replaced.old`) whose test says something else than main's (the syntax tree of a pytest
        function, the file of a node: test, another kind of id) is run on the parent of its fix as a new row is, except that its fix is
        the one main's row names; with the same test it is not run again, and its JUDGE line says so. A row that is pending in M and holds a run in R (a filled row) is proved as a new row is, wherever its `fix` is, and,
        because the runs that were due are made together on the Linux leg, on that leg alone (a row that does not run on Linux: on Windows).
        For each row whose `fix` is in OWNER/REPO
        (--root is a git clone of it): `git worktree add` a temporary tree at `<fix>^` (a sha the clone lacks is fetched; a sha that cannot be
        found is red); copy into it, from the head, only the row's test file and what the test imports from its own folder (helpers, data
        modules, transitively; "its own folder" is the folder of the test file, widened to its `tests/` folder when it sits under one:
        `tests/`, `tools/tests/`, or `scripts/ci/` for a test that sits there), EXCEPT every file that the fix commit changes
        (`git diff --name-only <fix>^ <fix>`) other than the row's own test file: those stay at the parent's version whatever their name or
        folder (the code under test beside the test, a helper). A conftest.py or __init__.py is never copied from the head: the parent's own
        is used, whether the fix changes it (then the parent's version, as for any file the fix changes) or not (then the head's later
        version, which may import what the parent lacks, is no part of the old code; core #235). A helper the fix ADDS and the test imports,
        or a conftest.py or __init__.py on the way to the test that the fix adds, that the parent lacks makes the row red ("the fix adds test
        infrastructure the test needs: put the helper in its own commit before the fix"), never green by construction. A test that needs a
        fixture which the parent's conftest does not define (pytest's "fixture 'X' not found" error) is red with its own line ("the test
        needs fixture X, which the parent's conftest does not define: ..."): it cannot prove the defect on the old code. Run
        that one id with PY from the root of the temporary tree as the working directory, with PYTHONPATH=<tree>/src when the tree has a
        src/ folder, so the parent's code is what the test imports (a test computes its repository root from its own file, so the copy in
        the parent tree reads the parent's code), and `-o addopts=`. The test must FAIL by assertion: an import, collection or setup error is no proof (core #371).
        For a new row that is a failed assert, a raised AssertionError or an expected exception that was not raised: any other exception in the
        body (an ImportError, an AttributeError, a NameError on code the parent does not have) is red. The `fix` of a new row must not be on
        origin/main already, and must change more than the row's test, the registry and documents. The rows that the engine lines named in
        `_BEFORE_THE_RULES` already hold, the same test and fix, are proved by the older rule (any failure of the test, any fix) in a run
        that is not on its way into main (a pull request into main, its merge queue and a push of main are). A new pytest row whose test
        catches every exception (a bare except, Exception, BaseException) and fails there is red; one that catches them all and does not
        fail there, or catches what an old code that lacks something raises (AttributeError, ImportError, NameError), says so in its JUDGE
        line.
        A test that passes on the parent is red ("this test
        does not prove the defect"), and so is one that cannot run at all (an id the file does not hold, a timeout). A row whose fix is in
        another repository is listed as proved by that repository's pull request and is not red. A `tree:` id cannot be proved here and is
        red. A `node:` row in the form "tree" is proved on the same parent worktree: the file of the row (resolved in the head as `check` does) is copied
        into it from the head, with the ES modules it imports by a relative specifier (`from './x.mjs'`, `import './x.mjs'`,
        `import('./x.mjs')`) inside its own folder (widened to its `tests/` folder), transitively, and never a file that the fix commit
        changes other than the test file (a helper the fix adds is red, as for pytest). A `node:` row in the form "series" is proved in the
        tree that the series runs its node tests in, where `juggler/` is the union of every `<folder>/src/juggler/` and every other
        `<folder>/src/<path>` of the parent is at `<path>`, unless two folders hold it (a test may read from
        disk a file that sits in the `src` of another folder). That tree is built apart from the worktree: `juggler/` of the parent, one
        file per path. A path held by two or more folders is red, whatever the folders, with the path and every folder in the line (the
        tree has one file per path); the head is checked the same way. The test file and its ES modules come from the head, resolved by tree
        path in the union of the head, and are written over the parent's version; a file that the fix commit changes is not copied
        (its series path is mapped to the tree path), and a helper the fix adds is red against the union of the parent. `node --test
        --test-reporter=junit` runs it from the root of the tree (the root of the union for the form "series", with the tree path as the
        argument; `node` on the PATH; none is red), with `--test-name-pattern` set to the exact title when the row has one. It is proved only when at
        least one testcase FAILED BY ASSERTION (its failure holds `ERR_ASSERTION` or `AssertionError`). Every test passing is red ("this test
        does not prove the defect"); any other failure (a module not found, a ReferenceError, a missing file, a timeout, no testcase) is red with "no proof"
        and the first lines of the failure. A `gtest:` or `xpcshell:` row is proved through the GitHub API with `gh` (on every runner; GH_TOKEN with `actions: read`), from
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
        the row's `os`; labels that are empty, name no system or name both are red, with the labels read in the line. A `gtest:` row with
        red_kind compile-on-base is proved as a `compile:` row, on the Linux leg (a row that does not run on Linux: on Windows), and only
        when `error` is a compiler error of the file of HEAD that defines its `TEST(Suite, Name)`, with the line number. Whenever red_on_old names /job/M, `gh api
        repos/<owner>/<repo>/actions/jobs/M` must give run_id N: a job of another run is red. What cannot be decided is red: no
        such artifact, no matching case, a case that passed, a fix that the series commit contains, a gh or git that fails, a row without
        its fields. --os keeps only the rows whose `os` holds it (a row of the other system is not listed). One junit case per
        proved row goes to --junit (classname `regressions-prove`, a failure when red). The temporary trees are always removed. Exit 1
        when any row is red; with no new row it prints `OK ... no new row` and exits 0.

    ci_regressions.py publishable --registry R [--registry ...]
        what a publication requires of the registries: red (exit 1) while any row holds `red_on_old` "pending", one line per such row, and red
        when a registry is missing or fails its schema.

    ci_regressions.py red-run --run RUN --test ID (--fix SHA | --caller-judges-series) [--root DIR] [--os linux|windows ...] [--repo OWNER/REPO]
        the proof `prove` makes of a gtest: or xpcshell: row, for a test that no registry row holds (a hook of the series, which names the run
        where its test is red without it). RUN is <owner>/<repo>/actions/runs/<id>[/job/<id>], its https://github.com/ address, or a bare id
        with --repo; ID is gtest:Suite.Name, xpcshell:<path>[#<task>], node:..., wrapper:<pytest id> or a pytest id (a cargo: or any other id
        has no junit case). Red unless the run exists, a junit artifact (junitpart-* or junit-*, not expired) holds a failed case of ID (one
        per --os, else one of any system) and, with --fix, the `series_commit` of its release-plan artifact lacks SHA (--root is a clone of
        that repository). --caller-judges-series checks no commit: the caller reads `series_commit=<sha|unknown>`, the last line of the
        output, and judges it. Exit 0 proved, 1 not proved, 2 bad usage.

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
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ci_skips  # noqa: E402 - the judge's reader, from this file's own folder

RULE = "ci-14 regression registry"
OSES = ("linux", "windows")
KEYS = {"test", "os", "why_os", "defect", "fix", "red_on_old", "red_kind", "error", "why", "pr", "added", "replaced", "forced"}
REQUIRED = ("test", "defect", "fix", "pr", "added")
HISTORY = ("red_on_old", "red_kind")  # a NEW pytest or tree: row carries neither (the parent-worktree proof is its proof); a NEW gtest:/xpcshell: row carries both
RED_KINDS = ("test-on-base", "defect-run", "compile-on-base")
PENDING = "pending"  # the red_on_old of a gtest:/xpcshell: row whose red run on the old code is still due: counted by check, refused by publishable
PENDABLE = ("gtest", "xpcshell")
_PYTEST = re.compile(r"^[\w./-]+\.py::\S+$")
_TREE = re.compile(r"^tree:[\w./-]+\.py::\S+$")
_GTEST = re.compile(r"^gtest:\w+\.[\w/]+$")
_XPC = re.compile(r"^xpcshell:[\w./-]+$")
_COMPILE = re.compile(r"^compile:[\w=+.-]+:[\w./-]+$")
_NODE = re.compile(r"^node:[\w./-]+\.m?js(?:#[^\n]+)?\Z")
_FIX = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")
_RUN = re.compile(r"^[\w.-]+/[\w.-]+/actions/runs/\d+(/job/\d+)?$")
_FORCED = re.compile(r"^tests/forced/[a-z0-9_]+\.py$")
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


def is_pending(row: dict) -> bool:
    return row.get("red_on_old") == PENDING


def overturns(row: dict) -> bool:
    """True when the row says that the rule of the row it replaces was wrong (`replaced.overturned`)."""
    rep = row.get("replaced")
    return isinstance(rep, dict) and "overturned" in rep


def is_compile_gtest(row: dict) -> bool:
    """A gtest: row whose proof is a compile error of its test file on the old code, not a red test."""
    return kind_of(row.get("test")) == "gtest" and row.get("red_kind") == "compile-on-base"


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
        if key == "red_on_old" and is_pending(row):
            continue  # judged right below: a word and not a run
        if key in row and not (isinstance(row[key], str) and rx.match(row[key])):
            out.append(_line(where, "field %r is not of the form %s (%r)" % (key, form, row[key]), "write it as %s" % form))
    if is_pending(row):
        if kind_of(test) not in PENDABLE:
            out.append(_line(where, "red_on_old %r is only for a gtest: or xpcshell: row" % PENDING,
                             "give the proof this kind of row needs: only a test that needs a build of the old code can wait for its red run"))
        elif row.get("red_kind") != "test-on-base":
            out.append(_line(where, "a %s row has red_kind %r" % (PENDING, row.get("red_kind")), "use test-on-base: the run that is due is a red test"))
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
    elif is_compile_gtest(row):
        missing = [k for k in ("red_on_old", "error", "why") if k not in row]
        if missing:
            out.append(_line(where, "a gtest row with red_kind compile-on-base needs %s" % ", ".join(missing),
                             "add them: the run URL of the red job (with /job/<digits>), the exact compiler error line that names the test file, and "
                             "`why` the test cannot be written on behaviour that also compiles on the old code"))
        if isinstance(row.get("red_on_old"), str) and _RUN.match(row["red_on_old"]) and "/job/" not in row["red_on_old"]:
            out.append(_line(where, "field 'red_on_old' of a compile-on-base row names no job (%r)" % (row["red_on_old"],),
                             "write <owner>/<repo>/actions/runs/<digits>/job/<digits>, the job whose log holds the error"))
        if "error" in row and not _text(row["error"]):
            out.append(_line(where, "field 'error' is empty or not one line", "write the exact compiler error line, as the job log prints it"))
        if "why" in row and not _text(row["why"]):
            out.append(_line(where, "field 'why' is empty or not one line",
                             "say in one line why the test cannot be written on behaviour that also compiles on the old code"))
    else:
        if "error" in row:
            out.append(_line(where, "field 'error' is only for a compile: row or a gtest: row with red_kind compile-on-base", "remove it"))
        if row.get("red_kind") == "compile-on-base":
            out.append(_line(where, "red_kind compile-on-base is only for a compile: or gtest: row", "use test-on-base or defect-run"))
    if "why" in row and not is_compile_gtest(row):
        out.append(_line(where, "field 'why' is only for a gtest: row with red_kind compile-on-base", "remove it"))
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
    if "forced" in row:
        if not (isinstance(row["forced"], str) and _FORCED.match(row["forced"])):
            out.append(_line(where, "field 'forced' is not a plugin file tests/forced/<name>.py (%r)" % (row["forced"],),
                             "write the path of the pytest plugin that forces the order, under tests/forced/"))
        if kind_of(test) != "pytest":
            out.append(_line(where, "field 'forced' on a row that is not a pytest id", "only a pytest row forces an order with a plugin"))
    if "replaced" in row:
        rep = row["replaced"]
        if not (isinstance(rep, dict) and set(rep) - {"overturned"} == {"old", "why", "pr"}):
            out.append(_line(where, "field 'replaced' is not an object with old, why and pr", "write {\"old\": ..., \"why\": ..., \"pr\": ...}"))
        else:
            if kind_of(rep["old"]) is None:
                out.append(_line(where, "replaced.old is not a test id (%r)" % (rep["old"],), "write the id the row had before"))
            if not _text(rep["why"]):
                out.append(_line(where, "replaced.why is empty or not one line", "say in one line why the test was replaced"))
            if not (isinstance(rep["pr"], str) and _PR.match(rep["pr"])):
                out.append(_line(where, "replaced.pr is not of the form <owner>/<repo>#<digits>", "write the pull request that replaced it"))
            if overturns(row) and not (_text(rep["overturned"]) and len(rep["overturned"].splitlines()) == 1):
                out.append(_line(where, "replaced.overturned is empty or not one line",
                                 "say in one line why the rule of the old row was wrong, or remove the field"))
    return out


def load_registry(path: str, label: str | None = None) -> tuple[list[dict] | None, list[str]]:
    """(rows, problems); rows is None when the file cannot be used at all. PUBLIC (tests/test_regressions_registry.py, PUBLIC)."""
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


# ---------------------------------------------------------------- the place of a new row


def _file_of(row: dict) -> str:
    return str(row.get("test", "")).split("::")[0]


def place(rows: list[dict], new: dict) -> int:
    """The index where a new row goes: after the last row of the same test file; with none, after the last row of the file that precedes it in
    alphabetical order; with none, first. Two PRs that add rows for different files then change different places of the registry, so the second
    one to merge has no conflict (scripts/registry_row.py writes a row there)."""
    name = _file_of(new)
    same = [i for i, r in enumerate(rows) if _file_of(r) == name]
    if same:
        return same[-1] + 1
    before = {_file_of(r) for r in rows if _file_of(r) < name}
    if not before:
        return 0
    return [i for i, r in enumerate(rows) if _file_of(r) == max(before)][-1] + 1


def misplaced_at_end(rows: list[dict], old_tests: set) -> list[str]:
    """The ids of the new rows (not in main) appended after the last row of main whose place is elsewhere."""
    start = len(rows)
    while start and rows[start - 1].get("test") not in old_tests:
        start -= 1
    return [str(r.get("test")) for r in rows[start:] if place(rows[:start], r) != start]


# ---------------------------------------------------------------- collection


def _split(test: str) -> str:
    """The id a pytest run takes: the id itself, or what follows `tree:`."""
    return test[len("tree:"):] if test.startswith("tree:") else test


def _matches_collected(test: str, collected: set[str]) -> bool:
    return test in collected or ("[" not in test and any(c.startswith(test + "[") for c in collected))


def _inner_env() -> dict[str, str]:
    """The environment of every pytest this judge starts: the caller's PYTEST_ADDOPTS is left out, it would change what the run selects and prints."""
    env = dict(os.environ)
    env.pop("PYTEST_ADDOPTS", None)
    return env


def _run_collect(args: list[str], python: str, cwd: Path) -> subprocess.CompletedProcess | None:
    cmd = [python, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "-o", "addopts=", "--rootdir", str(cwd), *args]
    try:
        return subprocess.run(cmd, cwd=str(cwd), env=_inner_env(), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    except OSError:
        return None


# CreateProcess takes a command line of at most 32767 characters; the pieces stay under this, with a margin.
_COMMAND_LINE_BUDGET = 30000


def _pieces(ids: list[str], python: str, cwd: Path) -> list[list[str]]:
    """The sorted unique ids in pieces whose `python -m pytest --collect-only ...` command line stays under _COMMAND_LINE_BUDGET."""
    fixed = len(subprocess.list2cmdline([python, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
                                         "--rootdir", str(cwd)]))
    pieces: list[list[str]] = []
    size = fixed
    for a in sorted(set(ids)):
        cost = len(subprocess.list2cmdline([a])) + 1
        if not pieces or size + cost > _COMMAND_LINE_BUDGET:
            pieces.append([])
            size = fixed
        pieces[-1].append(a)
        size += cost
    return pieces


def collect(ids: list[str], python: str, cwd: Path) -> tuple[set[str], set[str], list[str]]:
    """(the node ids collected, the ids pytest reported as not found, errors).

    One run `python -m pytest --collect-only -q` per piece of the ids: a Windows command line is at most 32767 characters
    (CreateProcess), and the ids of a long registry do not fit in one. The pieces are joined: found, missing and errors of all of them."""
    found: set[str] = set()
    missing: set[str] = set()
    errors: list[str] = []
    for piece in _pieces(ids, python, cwd):
        f, m, e = _collect_piece(piece, python, cwd)
        found |= f
        missing |= m
        errors += e
    return found, missing, errors


def _collect_piece(args: list[str], python: str, cwd: Path) -> tuple[set[str], set[str], list[str]]:
    """collect() for the ids of one piece. pytest aborts the whole run when it does not know one of them
    (`ERROR: not found: ...`, exit 4): those ids are noted and the run is repeated without them, so the others are still judged.
    pytest prints a parametrized id without its [..]: the bracketed ids of that test are then run one by one."""
    missing: set[str] = set()
    found: set[str] = set()
    errors: list[str] = []
    for _ in range(len(args) + 2):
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


_PROOF = ("red_on_old", "red_kind", "error", "why")  # what a row holds about the run that showed it red


def _run_of(row: dict) -> str:
    """The run that `red_on_old` names, without its job; "" when the row names none (also while it is pending)."""
    red = row.get("red_on_old")
    return red.partition("/job/")[0] if isinstance(red, str) and not is_pending(row) else ""


#: `repo` not passed to _valid_heir, by a caller of another repository: the one check that needs it is left to `check` and `candidate`.
_NO_REPO = object()


def heir_of(old: dict, rows: list[dict], repo: str | None | object) -> tuple[dict | None, str | None]:
    """The heir of the row `old` (a row of main) among `rows` (the registry of a branch): the first row whose `replaced.old` is the test of
    `old`. (None, None): no row replaces it. (heir, None): the heir is valid, every field but `test` and `replaced` equal to `old`.
    (heir, reason): a row replaces it and is refused (reason says why). An heir that overturns the rule (`replaced.overturned`) may also
    change `defect` and `fix`, and holds its own proof instead of the old one's: it then names another fix, one of `repo` (the repository of
    the registry; None, not known, refuses it; _NO_REPO, not passed, leaves this one check out), neither row is pending, a gtest:, xpcshell:
    or compile: heir does not name the old row's run, and no other row replaces `old`. One rule for `check` and `candidate`."""
    test = old.get("test")
    heirs = [r for r in rows if isinstance(r.get("replaced"), dict) and r["replaced"].get("old") == test]
    if not heirs:
        return None, None
    heir = heirs[0]
    if len(heirs) > 1 and any(map(overturns, heirs)):
        return heir, "two rows replace %s and one overturns it: one rule has one heir" % test
    free = {"test", "replaced"}
    if overturns(heir):
        if is_pending(old) or is_pending(heir):
            return heir, "the row that replaces %s overturns it, and a pending row is not overturned: its proof is still due" % test
        if str(old.get("fix")).partition("@")[2] == str(heir.get("fix")).partition("@")[2]:
            return heir, "%s overturns %s with the same fix: a rule that was wrong is corrected by another commit" % (heir.get("test"), test)
        if repo is not _NO_REPO:
            if repo is None:
                return heir, ("%s overturns %s, and the repository of the registry is not known (its checkout has no GitHub `origin` remote), "
                              "so its fix cannot be told to be a commit of it" % (heir.get("test"), test))
            fix_repo = str(heir.get("fix")).partition("@")[0]
            if fix_repo.lower() != repo.lower():
                return heir, ("%s overturns %s, and its fix is a commit of %s, not of %s, the repository of the registry: name the commit there "
                              "that corrects the rule" % (heir.get("test"), test, fix_repo, repo))
        if kind_of(heir.get("test")) in ("gtest", "xpcshell", "compile") and _run_of(heir) and _run_of(heir) == _run_of(old):
            return heir, "%s holds the run of the old rule, which was red for the old rule: name a run of the new test" % heir.get("test")
        free.update(("defect", "fix"), _PROOF)
    a = {k: v for k, v in old.items() if k not in free}
    b = {k: v for k, v in heir.items() if k not in free}
    if a != b:
        changed = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        return heir, "the row that replaces %s also changed %s" % (test, ", ".join(changed))
    return heir, None


_GITHUB_REMOTE = re.compile(r"^(?:https?://(?:[^@/]*@)?github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?$", re.I)


def _repo_of(root: Path, given: str | None) -> str | None:
    """The repository whose rows are judged: the GitHub repository of the `origin` remote of --root, never the job's (a job of one
    repository runs the registry of another one that it checked out); `given` (--repo) only for a --root with no such remote."""
    named = _GITHUB_REMOTE.match(_git_out(root, "config", "--get", "remote.origin.url").stdout.strip())
    return named.group(1) if named else given


def _history(root: Path) -> str:
    """"" when the history of --root can answer an ancestry question, else why not. A checkout one commit deep (actions/checkout's default,
    which the series and the wrapper use) is completed here, with main and HEAD only: an ancestry asked of a shallow clone proves nothing
    when it says no."""
    if _git_out(root, "rev-parse", "--is-shallow-repository").stdout.strip() != "true":
        return ""
    head = _git_out(root, "rev-parse", "HEAD").stdout.strip()
    main = "+refs/heads/main:refs/remotes/origin/main"
    got = _git_out(root, "fetch", "--quiet", "--no-tags", "--unshallow", "origin", main, head)
    if got.returncode != 0:
        # a HEAD that origin does not serve (a commit made in the job) is not asked for
        got = _git_out(root, "fetch", "--quiet", "--no-tags", "--unshallow", "origin", main)
    # the repository alone decides: another run on the same checkout can complete it first, and git refuses our --unshallow
    if _git_out(root, "rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        return "the checkout is shallow and its history cannot be fetched (%s)" % (got.stderr.strip().splitlines() or ["git said nothing"])[-1]
    return ""


def _fix_of(row: dict, repo: str | None) -> str | None:
    """The sha of the row's fix when it is a well formed fix of `repo`, else None."""
    fix = row.get("fix")
    if repo is None or not isinstance(fix, str) or not _FIX.match(fix) or fix.partition("@")[0].lower() != repo.lower():
        return None
    return fix.partition("@")[2]


def _readable(root: Path, sha: str) -> bool:
    """True when the commit is in --root, after asking origin for it when it is not (a fix on a branch that was never merged)."""
    if _git_out(root, "cat-file", "-e", sha + "^{commit}").returncode == 0:
        return True
    _git_out(root, "fetch", "--quiet", "--no-tags", "origin", sha)
    return _git_out(root, "cat-file", "-e", sha + "^{commit}").returncode == 0


def _patch_id(root: Path, sha: str) -> str | None:
    """The stable patch-id of the change of a commit, None when it has none (a merge, an empty commit). Bytes, not text: a diff is not UTF-8."""
    git = ["git", "-C", str(root)]
    shown = subprocess.run([*git, "show", "--no-ext-diff", "--no-textconv", "--format=commit %H", sha], capture_output=True, timeout=300)
    got = subprocess.run([*git, "patch-id", "--stable"], input=shown.stdout, capture_output=True, timeout=300).stdout.split()
    return got[0].decode() if got else None


def _is_ancestor(root: Path, sha: str, of: str) -> bool:
    return _git_out(root, "merge-base", "--is-ancestor", sha, of).returncode == 0


def _rows_as_on(main_registry: str | None) -> dict:
    """{test: row} of main's registry, {} when there is none that can be read (every row then counts as new)."""
    if main_registry is None or not Path(main_registry).exists():
        return {}
    old_rows, _ = load_registry(main_registry, "main registry")
    return {r["test"]: r for r in old_rows or [] if isinstance(r.get("test"), str)}


def check(registry: str, main_registry: str | None, root: Path, suites: str | None, python: str, tree_root: Path | None,
          declared: list[str], repo: str | None = None, aside: list[str] | None = None) -> tuple[list[str], str]:
    """(problems, the OK summary). `aside` takes the lines that are read on their own, whatever the verdict."""
    rows, problems = load_registry(registry)
    notes: list[str] = []
    if rows is None:
        return problems, ""
    by_test = {r["test"]: r for r in rows if isinstance(r.get("test"), str)}

    # 0. a fix of the repository judged is in the history of the commit judged: `candidate` judges a row only when the commit it tests
    #    contains the fix, so a fix named by a commit of a side branch is a row that no run ever judges, in silence
    repo = _repo_of(root, repo)
    has_head = repo is not None and _git_out(root, "rev-parse", "--verify", "-q", "HEAD^{commit}").returncode == 0
    own = [r for r in rows if _fix_of(r, repo)]
    if not has_head:
        notes.append("fix ancestry not checked: %s" % ("--root has no GitHub `origin` remote and no --repo was given" if repo is None
                                                        else "--root has no HEAD"))
    else:
        why = _history(root) if own else ""
        if why:
            problems.append(_line(str(root), why, "check out the repository with fetch-depth: 0"))
            has_head = False
        else:
            head = _git_out(root, "rev-parse", "HEAD").stdout.strip()
            others = sum(1 for r in rows if isinstance(r.get("fix"), str) and _FIX.match(r["fix"]) and not _fix_of(r, repo))
            notes.append("fix ancestry: %d row(s) of %s judged, %d of another repository not judged" % (len(own), repo, others))
            for r in own:
                sha = _fix_of(r, repo)
                if _is_ancestor(root, sha, head):
                    continue
                problems.append(_line(
                    "%s row (%s)" % (registry, r.get("test")),
                    "its fix %s is not in the history of the commit judged (%s): the candidate would never judge the row" % (sha[:12], head[:12]),
                    "write the commit of main that carries the same change, found with `git log -p --no-merges origin/main | git patch-id "
                    "--stable | grep $(git show %s | git patch-id --stable | cut -c1-40)` (second column)" % sha))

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
                placed = (root / "scripts" / "registry_row.py").is_file()
                notes.append("places of new rows %s for %s" % ("checked" if placed else "NOT checked (--root has no scripts/registry_row.py)",
                                                               repo or root.name))
                for test in misplaced_at_end(rows, {r.get("test") for r in old_rows}) if placed else []:
                    problems.append(_line("%s row (%s)" % (registry, test), "a new row appended at the end of the registry: two PRs that do it conflict",
                                          "write it in the place of its test file: python -I scripts/registry_row.py %s - --move '%s' --write" % (registry, test)))
                for old in old_rows:
                    test = old.get("test")
                    if not isinstance(test, str):
                        continue
                    new = by_test.get(test)
                    if new is not None:
                        if new != old:
                            changed = sorted(k for k in set(new) | set(old) if new.get(k) != old.get(k))
                            # a pending row may become the row of its red run: the word changes to the run and nothing else does (prove judges the run)
                            # (when the test does not compile on the old code, the row gains the compiler's line and the reason with it)
                            filling = {"red_on_old", "red_kind", "error", "why"} if is_compile_gtest(new) else {"red_on_old"}
                            if (is_pending(old) and set(changed) <= filling and "red_on_old" in changed and isinstance(new.get("red_on_old"), str)
                                    and _RUN.match(new["red_on_old"])):
                                notes.append("the pending proof of %s filled" % test)
                                continue
                            was, now = _fix_of(old, repo), _fix_of(new, repo)
                            # the one field of a row of main that may change: a fix that main does not contain, for one that it does
                            if (changed == ["fix"] and has_head and was and now and _is_ancestor(root, now, "origin/main")
                                    and not _is_ancestor(root, was, "origin/main")):
                                if not _readable(root, was):
                                    notes.append("the fix of %s corrected (the old fix %s cannot be read: its change not compared)"
                                                 % (test, was[:12]))
                                elif _patch_id(root, was) is not None and _patch_id(root, was) == _patch_id(root, now):
                                    notes.append("the fix of %s corrected" % test)
                                else:
                                    problems.append(_line(
                                        "%s row (%s)" % (registry, test),
                                        "its new fix %s does not carry the change of the old one %s (git patch-id --stable)" % (now[:12], was[:12]),
                                        "write the commit of main that carries the change of the old fix"))
                                continue
                            problems.append(_line("%s row (%s)" % (registry, test), "a row of main changed (%s)" % ", ".join(changed),
                                                  "the registry only grows: restore the fields; a replaced test is a new row with 'replaced'"))
                        continue
                    heir, refused = heir_of(old, rows, repo)
                    if heir is None:
                        problems.append(_line("%s" % registry, "the row of %s is lost against main" % test,
                                              "put the row back; a test that was renamed or replaced keeps its row with 'replaced'"))
                        continue
                    if refused is not None:
                        problems.append(_line("%s row (%s)" % (registry, heir["test"]), refused,
                                              "a replacement changes only 'test' and 'replaced'; when the rule of the old row was wrong, "
                                              "'replaced.overturned' says why and the heir then changes 'defect' and 'fix' too"))
                        continue
                    renames.append((test, heir["test"]))
                # a NEW row (not in main, and not the heir of a row of main) carries no proof of its own: the prove job is the proof.
                # An heir that overturns a rule is a new row for its proof
                known = {r.get("test") for r in old_rows}
                for r in rows:
                    replaced = r["replaced"].get("old") if isinstance(r.get("replaced"), dict) else None
                    if r.get("test") in known or (not overturns(r) and replaced in list(known)):
                        continue
                    where = "%s row (%s)" % (registry, r.get("test"))
                    if overturns(r) and (replaced not in list(known) or replaced in by_test):
                        problems.append(_line(where, "it says it overturns %s, and it replaces no row of main" % replaced,
                                              "`overturned` is written only in the heir of a row of main whose test is gone"))
                    kind = kind_of(r.get("test"))
                    carried = [k for k in HISTORY if k in r]
                    if kind in ("gtest", "xpcshell"):
                        lacking = [k for k in HISTORY if k not in r]
                        if lacking:
                            problems.append(_line(where, "a new %s row lacks %s" % (kind, " and ".join(lacking)),
                                                  "add red_on_old (the URL of a run of the series before the fix whose junit holds the failed case, or "
                                                  "\"pending\" while that run is due) and red_kind \"test-on-base\": the prove job checks the run against the "
                                                  "GitHub API"))
                        elif r["red_kind"] != "test-on-base" and not is_compile_gtest(r):
                            problems.append(_line(where, "a new %s row has red_kind %r" % (kind, r["red_kind"]),
                                                  "use test-on-base: a new row is proved by a red run of the test on the series before its fix"))
                    elif kind != "compile" and carried:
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

    uncompiled = [r for r in rows if is_compile_gtest(r)]
    if uncompiled and aside is not None:
        # these rows stand on less than a red test, so the one who merges reads each new one with its reason
        before = _rows_as_on(main_registry)
        named = [str(r["test"]) if before.get(r["test"]) == r else "%s (new in this change, why: %s)" % (r["test"], r.get("why"))
                 for r in uncompiled]
        aside.append("READ ci_regressions: %d gtest row(s) stand on a compile error of the old code, not on a red test: %s"
                     % (len(named), "; ".join(named)))

    summary = "%d row(s)" % len(rows)
    waiting = [str(r.get("test")) for r in rows if is_pending(r)]
    if waiting:
        notes.append("%d pending (their red run on the old code is due before the publication): %s" % (len(waiting), ", ".join(waiting)))
    if notes:
        summary += "; " + "; ".join(notes)
    return problems, summary


# ---------------------------------------------------------------- candidate


def split_registry(item: str) -> tuple[str, str]:
    """`PATH` or `PATH=PREFIX` (the last `=` splits) -> (path, prefix)."""
    path, eq, prefix = item.rpartition("=")
    return (path, prefix) if eq else (item, "")


def _git(gitdir: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", gitdir, *args], capture_output=True, text=True, encoding="utf-8", timeout=120)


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


def _valid_heir(old: dict, branch_rows: list[dict], repo: str | None | object = _NO_REPO) -> tuple[dict | None, str | None]:
    """(heir, None) when the branch's registry holds a valid heir of the row `old` of main, (None, reason) when a row replaces it and is
    refused, (None, None) when none does. `check`'s rule (heir_of), then the schema of the heir (its `replaced` well formed). PUBLIC: other
    repositories call it with two arguments (tests/test_regressions_registry.py, PUBLIC). Without `repo`, an heir that overturns the rule
    is still given, and the second value then says, as stderr does, that its fix was not held to the repository of the registry; `check`
    and `candidate` pass `repo` and are red."""
    if any(r.get("test") == old.get("test") for r in branch_rows):
        return None, None  # the row is still in the branch: it is judged by itself
    heir, refused = heir_of(old, branch_rows, repo)
    if heir is None or heir["test"] == old.get("test"):
        return None, None
    if refused is None:
        schema = validate_row(heir, str(heir.get("test")))
        if schema:
            refused = "the row that replaces %s is malformed (%s)" % (old.get("test"), schema[0].split(". Fix: ")[0].split(": ", 1)[-1])
    if refused:
        return None, refused
    if repo is _NO_REPO and overturns(heir):
        note = ("%s overturns %s, and the repository of the registry was not given: that the fix is a commit of it is NOT checked here, "
                "`check` and `candidate` check it" % (heir.get("test"), old.get("test")))
        print("NOTE " + note, file=sys.stderr)
        return heir, note
    return heir, None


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
    # the repository of a registry of main is the `origin` of the checkout that holds it
    homes = {main_path: _repo_of(Path(main_path).resolve().parent, None) for main_path in branch}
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
        heir, refused = _valid_heir(row, branch[reg_path], homes[reg_path]) if reg_path in branch else (None, None)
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


PROVE_TIMEOUT = 600  # seconds for the one test on the parent; PUBLIC (tests/test_regressions_registry.py, PUBLIC)


#: Waits before each new try of a fetch that the network did not answer, 110 s in all (the waits of scripts/ci_git_network.py, which this file cannot
#: import: a workflow reads the checker of main as a file of its own).
FETCH_WAITS_S = (5, 15, 30, 60)
#: What git says when it did not reach origin. A commit origin does not serve is none of these: it is asked once.
_NETWORK_AWAY = re.compile(r"could not resolve host|unable to access|connection (?:timed out|reset|refused)|early eof|rpc failed|"
                           r"remote end hung up|operation too slow|returned error: 5\d\d", re.I)


def _asking_again(once) -> subprocess.CompletedProcess:
    """`once()`, a fetch, asked again while the network does not answer."""
    got = once()
    for wait in FETCH_WAITS_S:
        if got.returncode == 0 or not _NETWORK_AWAY.search(got.stderr or ""):
            break
        print("git fetch did not reach origin: again in %d s" % wait, file=sys.stderr, flush=True)
        time.sleep(wait)
        got = once()
    return got


def _git_out(gitdir: Path | str, *args: str) -> subprocess.CompletedProcess:
    def once():
        return subprocess.run(["git", "-C", str(gitdir), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=300)

    return _asking_again(once) if args[0] == "fetch" else once()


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


# What pytest says of a call that failed by assertion: a rewritten `assert`, an AssertionError (`assert` with a message, unittest,
# `pytest.raises(match=)`), and a `pytest.raises` or `pytest.warns` that nothing met.
_BY_ASSERTION = re.compile(r"assert |AssertionError(:|$)|Failed: DID NOT ")
# What pytest writes where it cuts a long `message` short: "..." at the end of a first line that did not fit, and a line that says so.
_CUT = re.compile(r"(\.\.\.)?\n\[[^\n]*full report in element text\]$")


def _said(failure) -> str:
    """The first line of what a failed case raised. It is the `message` of the case, which pytest takes from the crash itself. A plugin that
    turns a report into text (to hide a key) leaves no crash: the message is then the start of the report, which pytest may cut short, and
    what was raised is the first of the last run of `E` lines of the whole text (the earlier runs are the causes it was chained from)."""
    message = (failure.get("message") or "").strip()
    text = (failure.text or "").strip()
    kept = _CUT.sub("", message)
    if not kept or not text.startswith(kept):
        return (message.splitlines() or [""])[0]
    first, inside = "", False
    for line in text.splitlines():
        marked = line == "E" or line.startswith("E ")
        if marked and not inside:
            first = line[1:].strip()
        inside = marked
    return first or (message.splitlines() or [""])[0]


def _not_by_assertion(junit: Path) -> str | None:
    """None when a failed case of the junit file failed by assertion; else the first line of what the first failed case raised. An
    error of the call phase (ImportError, AttributeError, NameError, TypeError) says that the old code lacks something, not that it
    has the defect."""
    try:
        cases = list(ET.parse(junit).getroot().iter("testcase"))
    except (OSError, ET.ParseError):
        return "no junit file"
    said = [_said(f) for case in cases for f in case.findall("failure")]
    if any(_BY_ASSERTION.match(line) for line in said):
        return None
    return (said[0] or "no message")[:160] if said else "no failed case"


def _first_failure(junit: Path) -> str:
    """The first line of the first assertion that a failed case of the junit file raised, else of whatever the first one raised."""
    try:
        cases = list(ET.parse(junit).getroot().iter("testcase"))
    except (OSError, ET.ParseError):
        return ""
    lines = [_said(f) for case in cases for f in case.findall("failure")]
    return next((line for line in lines if _BY_ASSERTION.match(line)), lines[0] if lines else "")


_BROAD = ("Exception", "BaseException")
_MISSING = ("AttributeError", "ImportError", "ModuleNotFoundError", "NameError")  # what an old code that lacks something raises


def _catches(handler_type: ast.expr | None, names: tuple) -> bool:
    """A bare `except:`, or a handler that names one of `names`, alone or in a tuple."""
    if handler_type is None:
        return True
    named = handler_type.elts if isinstance(handler_type, ast.Tuple) else [handler_type]
    return any(isinstance(n, ast.Name) and n.id in names for n in named)


def _fails(body: list) -> bool:
    """True when the statements of a handler end the test with a failed assertion: an `assert`, a raised AssertionError, `self.assert*`
    or a `fail`."""
    for node in (n for statement in body for n in ast.walk(statement)):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Raise) and node.exc is not None:
            raised = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            if isinstance(raised, ast.Name) and raised.id == "AssertionError":
                return True
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name == "fail" or name.startswith("assert"):
                return True
    return False


def _broad_handlers(root: Path, test: str) -> tuple[list[int], list[int]]:
    """(lines of the broad handlers that fail the test, lines a judge reads: broad handlers that do not fail and handlers of what an old
    code that lacks something raises), in the function of a pytest id and in the functions of its file that it names (helpers,
    fixtures, methods). ([], []) for a file that cannot be read: running it says why."""
    parts = test.split("[", 1)[0].split("::")
    try:
        tree = ast.parse((root / parts[0]).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return [], []
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    known: dict[str, list] = {}
    for node in ast.walk(tree):
        if isinstance(node, functions):
            known.setdefault(node.name, []).append(node)
    todo, seen, failing, quiet = [parts[-1]], set(), [], []
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for node in (n for function in known.get(name, []) for n in ast.walk(function)):
            if isinstance(node, ast.Name):
                todo.append(node.id)
            elif isinstance(node, ast.Attribute):
                todo.append(node.attr)
            elif isinstance(node, ast.arg):
                todo.append(node.arg)
            elif isinstance(node, ast.ExceptHandler) and _catches(node.type, _BROAD) and _fails(node.body):
                failing.append(node.lineno)
            elif isinstance(node, ast.ExceptHandler) and _catches(node.type, _BROAD + _MISSING):
                quiet.append(node.lineno)
            elif isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "suppress":
                if any(_catches(a, _BROAD + _MISSING) for a in node.args):
                    quiet.append(node.lineno)
    return sorted(set(failing)), sorted(set(quiet))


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


def _holds_on_head(test: str, root: Path, python: str, plugin: list[str]) -> tuple[bool, str]:
    """(the test passes on the head with the forced order, the last lines of pytest). Passing is a test case that ran to the end: a plugin
    that skips it or marks it xfail on the head exits 0 too, and proves nothing."""
    env = _inner_env()
    if (root / "src").is_dir():
        env["PYTHONPATH"] = str((root / "src").resolve())
    else:
        env.pop("PYTHONPATH", None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    cmd = [python, "-m", "pytest", test, "-q", "-p", "no:cacheprovider", "-o", "addopts=", *plugin]
    with tempfile.TemporaryDirectory(prefix="prove-head-") as tmp:
        junit = Path(tmp) / "head.xml"
        try:
            run = subprocess.run([*cmd, "--junit-xml", str(junit)], cwd=str(root), env=env, capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=PROVE_TIMEOUT)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return False, "the run on the head did not finish (%s)" % exc
        try:
            cases = list(ET.parse(junit).getroot().iter("testcase"))
        except (OSError, ET.ParseError):
            cases = []
        ran = bool(cases) and not any(c.find(tag) is not None for c in cases for tag in ("failure", "error", "skipped"))
    tail = " | ".join([ln.strip() for ln in (run.stdout + chr(10) + run.stderr).splitlines() if ln.strip()][-2:])
    return run.returncode == 0 and ran, tail


def _prove_pytest(row: dict, root: Path, python: str, any_failure: bool = False, said: list | None = None) -> tuple[bool, str]:
    """(proved, what happened) for one pytest row whose fix is in this repository: its test runs on the parent of the fix. `said` receives
    the first line of what failed there."""
    test = row["test"]
    sha = row["fix"].partition("@")[2]
    parent, why = _resolve_parent(root, sha)
    if parent is None:
        return False, why
    test_file = test.split("::", 1)[0]
    fixed, why = _fix_files(root, parent, sha)
    if fixed is None:
        return False, why
    forced = row.get("forced")
    plugin = [] if forced is None else ["-p", forced[:-len(".py")].replace("/", ".")]
    if forced is not None and not (root / forced).is_file():
        return False, "the plugin %s of the field 'forced' is not a file of the checkout" % forced
    base = Path(tempfile.mkdtemp(prefix="prove-"))
    tree = base / "tree"
    added = False
    try:
        made = _git_out(root, "worktree", "add", "--detach", "--quiet", str(tree), parent)
        if made.returncode != 0:
            return False, "git could not make the worktree at the parent %s of the fix: %s" % (parent[:12], made.stderr.strip()[-300:])
        added = True
        kept: set[str] = set()
        copy = _files_to_copy(root, test_file, fixed - {test_file}, kept)
        if forced is not None:
            copy = sorted(set(copy) | set(_files_to_copy(root, forced, fixed - {test_file, forced}, kept)))
        missing = sorted(rel for rel in kept if not (tree / rel).is_file())
        if missing:
            return False, ("the fix adds test infrastructure the test needs: put the helper in its own commit before the fix (%s)"
                           % ", ".join(missing))
        for rel in copy:
            dest = tree / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / rel, dest)
        env = _inner_env()
        if (tree / "src").is_dir():
            env["PYTHONPATH"] = str(tree / "src")  # the parent's code is what the test imports; a repository without src/ has no such path
        else:
            env.pop("PYTHONPATH", None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        junit = base / "parent.xml"
        cmd = [python, "-m", "pytest", test, "-q", "-p", "no:cacheprovider", "-o", "addopts=", "--rootdir", str(tree), "--junit-xml", str(junit), *plugin]
        try:
            run = subprocess.run(cmd, cwd=str(tree), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                 timeout=PROVE_TIMEOUT)
        except subprocess.TimeoutExpired:
            return False, "the test did not finish in %d seconds on the parent %s" % (PROVE_TIMEOUT, parent[:12])
        except OSError as exc:
            return False, "could not run %s (%s)" % (python, exc)
        tail = " | ".join([ln.strip() for ln in (run.stdout + chr(10) + run.stderr).splitlines() if ln.strip()][-2:])
        no_import_proof = "not a proof: the old code fails to import, it does not show the defect; test a boundary that exists on the old code"
        if run.returncode in (1, 2):
            failed, errored = _junit_phases(junit)
            if failed:
                if said is not None:
                    said.append(_first_failure(junit))
                other = None if any_failure else _not_by_assertion(junit)
                if other is not None:
                    return False, ("not a proof: on the parent %s the test fails, but not by assertion (%s); an error says that something is "
                                   "missing, not what the defect does. Rewrite the call that raises as `try: got = call()` / `except TheError as "
                                   "error: got = error` (that one error, never `except Exception`) and `assert` on `got`; when the old code "
                                   "accepts what it must refuse, use `pytest.raises`" % (parent[:12], other))
                if forced is None:
                    return True, "it fails on the parent %s (as required): %s" % (parent[:12], tail)
                held, why = _holds_on_head(test, root, python, plugin)
                if not held:
                    return False, "with %s the test fails on the parent %s and on the head too: %s" % (forced, parent[:12], why)
                return True, "with %s it fails on the parent %s and passes on the head (as required): %s" % (forced, parent[:12], tail)
            fixture = _missing_fixture(junit) if errored else None
            if fixture:
                return False, ("the test needs fixture %s, which the parent's conftest does not define: the test cannot prove the defect on the old "
                               "code; write it with the fixtures of the parent, or put the conftest change in a commit before the fix (the parent %s: %s)"
                               % (fixture, parent[:12], tail))
            if errored or run.returncode == 2:
                return False, "%s (the parent %s: %s)" % (no_import_proof, parent[:12], tail)
            return False, "the junit file of the run on the parent %s names no failed test (pytest exit %d): %s" % (parent[:12], run.returncode, tail)
        if run.returncode == 4:
            # pytest says "found no collectors" (exit 4) for an id whose FILE does not import: ask the file alone, to tell it from an id the file lacks
            alone = subprocess.run([python, "-m", "pytest", test_file, "--collect-only", "-q", "-p", "no:cacheprovider", "-o", "addopts=", "--rootdir", str(tree)],
                                   cwd=str(tree), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=PROVE_TIMEOUT)
            if alone.returncode == 2:
                return False, "%s (the parent %s: %s)" % (no_import_proof, parent[:12], tail)
        if run.returncode == 0:
            return False, "this test does not prove the defect: it passes on the parent of its fix %s (%s)" % (sha[:12], tail)
        return False, "the test did not run on the parent %s (pytest exit %d): %s" % (parent[:12], run.returncode, tail)
    finally:
        if added:
            _git_out(root, "worktree", "remove", "--force", str(tree))
        _git_out(root, "worktree", "prune")
        shutil.rmtree(base, ignore_errors=True)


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


def _other_files(top: Path) -> dict[str, list[str]]:
    """{tree path: [its `src` folder]} for every file under `<folder>/src/` of `top` outside `juggler/` that one folder alone holds."""
    out: dict[str, list[str]] = {}
    for src in _series_src_dirs(top):
        for here, dirs, names in os.walk(top / src):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules") and (Path(here) != top / src or d != "juggler")]
            for name in names:
                out.setdefault((Path(here) / name).relative_to(top / src).as_posix(), []).append(src)
    return {path: held for path, held in out.items() if len(held) == 1}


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
    of `fixed` (the series paths of the files the fix commit changes) other than the test file.

    The series' other files are part of the tree too (`security/...` beside `juggler/`), and a test may import or read them: every
    `<folder>/src/<path>` of the parent outside `juggler/` is laid at `<path>`, always in its version of the parent. A path that two
    folders hold is left out: nothing says which of the two the tree has."""
    parent_files = _juggler_files(tree)
    head_files = _juggler_files(root)
    for files, where in ((parent_files, "the parent of the fix"), (head_files, "the head")):
        why = _double_paths(files, where)
        if why:
            return why
    others = _other_files(tree)
    for path, (src,) in [*parent_files.items(), *others.items()]:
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


def _prove_node(row: dict, root: Path, said: list | None = None) -> tuple[bool, str]:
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
            return _run_node(node, test, union, node_path(test), parent, sha, base, said)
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
        return _run_node(node, test, tree, test_file, parent, sha, base, said)
    finally:
        if added:
            _git_out(root, "worktree", "remove", "--force", str(tree))
        _git_out(root, "worktree", "prune")
        shutil.rmtree(base, ignore_errors=True)


def _run_node(node: str, test: str, cwd: Path, test_file: str, parent: str, sha: str, base: Path,
              said: list | None = None) -> tuple[bool, str]:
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
            if said is not None:
                said.append(_first_lines(text, 1))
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


def _job_log(run, repo: str, job: str) -> subprocess.CompletedProcess:
    """The log of job `job`, as `gh api repos/<repo>/actions/jobs/<job>/logs` gives it. A build log is full of colour escape sequences and
    the gh of the runners refuses to print them without `--allow-escape-sequences`; a gh that does not know the flag is asked again without."""
    argv = ["gh", "api", "repos/%s/actions/jobs/%s/logs" % (repo, job)]
    got = _call(run, argv + ["--allow-escape-sequences"])
    if got.returncode != 0 and "unknown flag" in got.stderr:
        got = _call(run, argv)
    return got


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
        def once():
            return _call(run, ["git", "-C", str(root), *args])

        return _asking_again(once) if args[0] == "fetch" else once()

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


def _failed_cases(run, repo: str, run_id: str, names: list[str], systems: list, work: Path, pick) -> tuple[list[str] | None, str]:
    """(one "artifact <name>" per system, "") when, for each system of `systems` (None stands for any system), a junit artifact of that
    system holds a case that `pick(cases, folder)` names and that failed; else (None, why)."""
    parts = [n for n in names if n.startswith(JUNIT_PREFIXES)]
    if not parts:
        return None, "run %s has no junit artifact (a name that starts with junitpart- or junit-)" % run_id
    downloaded: dict[str, list[ci_skips.Case]] = {}
    proofs: list[str] = []
    for system in systems:
        mine = [n for n in parts if system is None or _artifact_os(n) == system]
        of_system = "" if system is None else " of %s" % system
        seen: list[ci_skips.Case] = []
        for name in mine:
            if name not in downloaded:
                why = _download(run, repo, run_id, name, work / name)
                if why:
                    return None, why
                downloaded[name] = _read_cases(work / name)[0]
            hits = pick(downloaded[name], work / name)
            if any(c.failed for c in hits):
                proofs.append("artifact " + name)
                break
            seen += hits
        else:
            read = ", ".join(mine) if mine else "no junit artifact names %s; the junit artifacts of run %s are %s" % (system, run_id, ", ".join(parts))
            if seen:
                return None, ("no failed case in an artifact%s in run %s: this test does not prove the defect, its case did not fail (%s) (artifacts read: %s)"
                              % (of_system, run_id, seen[0].outcome, read))
            return None, "no failed case in an artifact%s in run %s: no case of this id (artifacts read: %s)" % (of_system, run_id, read)
    return proofs, ""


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
        systems = [os_name] if os_name is not None else _oses(row)
        proofs, why = _failed_cases(run, repo, run_id, names, systems, work, lambda cases, _: _named_cases(row["test"], cases))
        if proofs is None:
            return False, why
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
        log = _job_log(run, repo, job)
        if log.returncode != 0:
            return False, "gh could not read the log of job %s (exit %d): %s" % (job, log.returncode, log.stderr.strip()[-200:])
        if error not in log.stdout:
            return False, "the log of job %s does not contain the error line %r" % (job, error)
        return True, "the build of job %s failed with that error line on the series %s, which lacks the fix %s" % (job, series[:12], fix[:12])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _error_names_the_test(row: dict, root: Path, run) -> str:
    """"" when the row's `error` is a compiler error of the file that holds its test, else the reason. The file is read from HEAD and not from
    the row: any other error of the same run would otherwise pass as the proof."""
    suite, _, name = row["test"][len("gtest:"):].partition(".")
    case = re.compile(r"\b(?:TEST|TEST_F|TEST_P|TYPED_TEST|TYPED_TEST_P)\s*\(\s*%s\s*,\s*%s\s*\)" % (re.escape(suite), re.escape(name.partition("/")[0])))
    found = _call(run, ["git", "-C", str(root), "grep", "-l", "-F", "-e", suite, "HEAD"])
    if found.returncode not in (0, 1):
        return "git could not search HEAD for the test file (exit %d): %s" % (found.returncode, found.stderr.strip()[-200:])
    files: list[str] = []
    for hit in found.stdout.splitlines():
        text = _call(run, ["git", "-C", str(root), "show", hit])
        if text.returncode == 0 and case.search(text.stdout):
            files.append(hit.partition(":")[2])
    if not files:
        return "no file of HEAD defines the case %s, so no error line can be tied to it" % row["test"]
    error = str(row.get("error"))
    # a diagnostic names its file and line (`x.cpp:12:5: error:` or `x.cpp(12,5): error C2065:`); a command line that only lists the file is not one
    located = any(re.search(r"(?<![\w.-])%s[:(]\d+" % re.escape(path.rsplit("/", 1)[-1]), error) for path in files)
    if not located or not re.search(r"\berror\b", error, re.IGNORECASE):
        return "`error` is not a compiler error of the test file (%s) with its line number: %r" % (", ".join(files), error)
    return ""


def _junit_hint(what: str) -> str:
    """The end of the fix line of a gtest:/xpcshell: row: the system whose junit lacks the failed case, when `what` names it."""
    m = re.search(r"no failed case in an artifact of (linux|windows)", what)
    return "%s junit holds a failed case of this id" % m.group(1) if m else "junit artifact holds a failed case of this id"


def _prove_one(row: dict, root: Path, python: str, run=_run_cmd, os_name: str | None = None,
               any_failure: bool = False, said: list | None = None) -> tuple[bool, str]:
    """(proved, what happened) for one row whose fix is in this repository. `any_failure`: a row written before a proof had to fail by
    assertion. `said` receives the first line of what failed on the old code, for the kinds whose test runs here."""
    kind = kind_of(row["test"])
    if kind == "pytest":
        return _prove_pytest(row, root, python, any_failure, said)
    if kind == "node":
        return _prove_node(row, root, said)
    if is_compile_gtest(row):
        why = _error_names_the_test(row, root, run)
        return (False, why) if why else _prove_compile(row, root, run, os_name)
    if kind in ("gtest", "xpcshell"):
        return _prove_test_on_base(row, root, run, os_name)
    if kind == "compile":
        return _prove_compile(row, root, run, os_name)
    return False, "a %s id cannot be proved here: only a pytest, node:, gtest:, xpcshell: or compile: id can" % kind


# ---------------------------------------------------------------- what a new row must show (2026-12-28)

# The heads of the engine lines when the rules below arrived: a row one of these registries holds was written before them, and a
# round of its line proves it as it was proved then, as long as the round is not on its way into main (`_into_main`): there the row is a
# new row like any other. A commit cannot be rewritten, so nothing can be added to this set later.
_BEFORE_THE_RULES = ("12ec5b24cfee0eb0d7c8c09e31d25eef731db812", "3f751358aca6106e97500541397dfbf6f342d38a",
                     "2a7e6dc69c59c337a31b1c991ad05729a4070125")

_MAIN = "refs/remotes/origin/main"

_REGISTRIES = ("ci/regressions.json", "tools/regressions.json")  # where the repositories hold their registry


def _rows_before_the_rules(root: Path) -> set[tuple[str, str]]:
    """(test, fix) of every row of the registries of `_BEFORE_THE_RULES`. A commit the clone lacks exempts nothing."""
    held: set[tuple[str, str]] = set()
    for sha in _BEFORE_THE_RULES:
        got = _git_out(root, "show", sha + ":ci/regressions.json")
        if got.returncode == 0:
            held.update((r.get("test"), r.get("fix")) for r in json.loads(got.stdout))
    return held


def _into_main() -> bool:
    """True in a run whose code is on its way into main: a pull request into main, its merge queue, a push of main. GitHub sets these two
    variables and no workflow can overwrite them."""
    ref = os.environ.get("GITHUB_REF", "")
    return (os.environ.get("GITHUB_BASE_REF") == "main" or ref == "refs/heads/main"
            or ref.startswith("refs/heads/gh-readonly-queue/main/"))


def _not_of_the_change(root: Path, test: str, sha: str) -> str:
    """"" when `sha` can be the fix of a new pytest or node: row, or of an overturned row of any kind; else why not. A pytest or node:
    test runs on the parent of the fix, so a fix chosen at will proves the defect of some other day: it must be a commit of the change under
    judgement (not on main yet) and it must change the product or a check, not only the test of the row, the registry and documents."""
    parent, why = _resolve_parent(root, sha)
    if parent is None:
        return why
    main = _git_out(root, "rev-parse", "--verify", "-q", _MAIN + "^{commit}")
    if main.returncode != 0:
        return "origin/main is not in this checkout, so it cannot be decided whether the fix %s is a commit of this change" % sha[:12]
    main_sha = main.stdout.strip()
    absent, why = _fix_is_absent(_run_cmd, root, sha, main_sha)
    if not absent:
        if _git_out(root, "merge-base", "--is-ancestor", sha, main_sha).returncode == 0:
            return ("the fix %s is already on main: the fix of a new row is a commit of the change that corrects the defect, so that the "
                    "test runs on the code that change replaced" % sha[:12])
        return "it cannot be decided whether main already holds the fix %s" % sha[:12]
    changed, why = _fix_files(root, parent, sha)
    if changed is None:
        return why
    # the file of the test, where the id names it (a gtest: or compile: id does not)
    if kind_of(test) == "node":
        own = node_path(test)
    elif kind_of(test) == "xpcshell":
        own = test[len("xpcshell:"):].partition("#")[0]
    else:
        own = test.split("::")[0]
    if not [name for name in changed if not (name == own or name.endswith("/" + own) or name in _REGISTRIES or name.endswith(".md"))]:
        return ("the fix %s changes only the test, the registry or documents: name the commit that changes the product or the check "
                "that the test proves" % sha[:12])
    return ""


# ---------------------------------------------------------------- red-run: the same proof for a test that no registry row holds


def _case_picker(test: str):
    """The function `pick(cases, folder)` that returns the cases of `test` in one junit artifact, or None when no junit case is of its kind.
    `xpcshell:<path>#<task>` is one task and `xpcshell:<path>` every task of the file; `wrapper:<pytest id>` is that pytest id."""
    if test.startswith("xpcshell:"):
        path, _, task = test[len("xpcshell:"):].partition("#")
        if not path:
            return None
        wanted = "%s.%s" % (path, task) if task else path
        return lambda cases, _: [c for c in cases if wanted in ("%s.%s" % (c.classname, c.name), c.name, c.classname)]
    nodeid = test[len("wrapper:"):] if test.startswith("wrapper:") else _split(test)
    kind = kind_of(test) or kind_of(nodeid)
    if kind == "gtest":
        return lambda cases, _: _named_cases(test, cases)
    if kind == "node":
        return lambda cases, folder: _node_cases(test, cases, folder)
    if kind == "pytest" or (test.startswith("wrapper:") and nodeid.endswith(".py")):
        def pick(cases, _):
            groups = ci_skips.group_by_nodeid(cases)
            found = list(groups.get(nodeid, []))
            opening = ["::"] if "::" not in nodeid else [] if "[" in nodeid else ["["]
            return found + [c for name, g in groups.items() if any(name.startswith(nodeid + o) for o in opening) for c in g]
        return pick
    return None


def red_run_proof(url: str, test: str, root: Path | None, fix: str | None, os_names: list[str], run=_run_cmd,
                  repo: str | None = None) -> tuple[bool, str, str | None]:
    """(proved, what happened, the series commit of the run or None) for `test` in the run `url` (owner/repo/actions/runs/<id>[/job/<id>],
    also as the https://github.com/ address, or a bare run id with `repo`). Proved: the run exists, a junit artifact of each system of
    `os_names` (empty: of any system) holds a failed case of `test`, and, with `fix`, the commit the run built lacks it. Without `fix`
    nothing is said about the commit: the caller judges it from the returned sha."""
    text = re.sub(r"^https://github\.com/", "", url.strip())
    if text.isdigit() and repo:
        text = "%s/actions/runs/%s" % (repo, text)
    m = _RUN_URL.match(text)
    if m is None:
        return False, "%r is not a run: <owner>/<repo>/actions/runs/<digits>[/job/<digits>]" % url, None
    pick = _case_picker(test)
    if pick is None:
        return False, "no junit case is of the id %r: it takes a gtest:, xpcshell:, node:, wrapper: or pytest id" % test, None
    sha = None
    if fix is not None:
        sha = fix.rpartition("@")[2]
        if not _SHA.match(sha) or root is None:
            return False, "the correction is a 40 digit commit sha (or <owner>/<repo>@<sha>) and is judged in the clone given as root", None
    repo_name, run_id = m.group(1), m.group(2)
    if m.group(3):
        why, _ = _job_belongs(run, repo_name, run_id, m.group(3))
        if why:
            return False, why, None
    work = Path(tempfile.mkdtemp(prefix="prove-run-"))
    try:
        names, why = _artifact_names(run, repo_name, run_id)
        if names is None:
            return False, why, None
        series, why = _series_commit(run, repo_name, run_id, names, work)
        if sha is not None:
            if series is None:
                return False, why, None
            absent, why = _fix_is_absent(run, root, sha, series)
            if not absent:
                return False, why, series
        proofs, why = _failed_cases(run, repo_name, run_id, names, list(os_names) or [None], work, pick)
        if proofs is None:
            return False, why, series
        lacks = ", which lacks %s" % sha[:12] if sha is not None else " (whether that commit is the old code is for the caller to judge)"
        return True, "it failed in run %s (%s) on the series %s%s" % (run_id, ", ".join(proofs), series[:12] if series else "unknown", lacks), series
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _only_filled(old: dict, heir: dict) -> bool:
    """True when the heir of a pending row differs from it, besides its name, only in what the red run writes into it."""
    if not is_pending(old) or kind_of(old.get("test")) != kind_of(heir.get("test")):
        return False
    filling = {"red_on_old", "red_kind", "error", "why"} if is_compile_gtest(heir) else {"red_on_old"}
    return {k for k in set(old) | set(heir) if k not in ("test", "replaced") and old.get(k) != heir.get(k)} <= filling


def new_rows(rows: list[dict], main_registry: str | None) -> tuple[list[dict], list[str]]:
    """(the rows of `rows` that main's registry does not have, problems). A registry that is not on main yet makes every row new. A row
    that replaces a row of main is that row under a new id, and is not new, only as `check` accepts it: the old id is gone, it is the
    first row that says so, and it keeps every other field (`heir_of`). `replaced.old` alone makes no row old. PUBLIC
    (tests/test_regressions_registry.py, PUBLIC)."""
    if main_registry is None or not Path(main_registry).exists():
        return list(rows), []
    old_rows, problems = load_registry(main_registry, "main registry")
    if old_rows is None:
        return [], problems
    known = {r.get("test") for r in old_rows}
    renamed = {heir.get("test") for _, heir in _renames(rows, old_rows)}
    return [r for r in rows if r.get("test") not in known and r.get("test") not in renamed], []


def _renames(rows: list[dict], old_rows: list[dict]) -> list[tuple[dict, dict]]:
    """(row of main, its heir) for every row of main that left and that one row replaces, as `check` accepts it. An heir that overturns the
    rule is not one: it is a new row."""
    here = {r.get("test") for r in rows}
    out = []
    for old in old_rows:
        if old.get("test") not in here:
            heir, refused = heir_of(old, rows, None)  # the repository matters to an overturning heir alone, which is never one of these
            if heir is not None and not overturns(heir) and (refused is None or _only_filled(old, heir)):
                out.append((old, heir))
    return out


def renamed_rows(rows: list[dict], main_registry: str | None) -> list[tuple[dict, dict]]:
    """`_renames` against main's registry; none when it is not on main yet or cannot be read (`new_rows` reports that)."""
    if main_registry is None or not Path(main_registry).exists():
        return []
    old_rows, _ = load_registry(main_registry, "main registry")
    return _renames(rows, old_rows or [])


def _function_of(source: str, names: list[str]) -> str | None:
    """The syntax tree, as text, of the function that `names` (classes, then the function) leads to in `source`, without its own name, so
    that comments, layout and a new name change nothing; the whole module for no name. None: it does not parse or holds no such function."""
    try:
        node = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    for name in names:
        node = next((n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name == name), None)
        if node is None:
            return None
    if names:
        node.name = ""
    return ast.dump(node)


def _same_test(root: Path, old: str, new: str) -> bool | None:
    """Whether the test of a renamed row says what main's says. None: this kind of id cannot be compared here (it runs in another tree or
    build). An old test that cannot be read on origin/main, another case or title of the file, or another kind of id is not the same test."""
    kind = kind_of(new)
    if kind_of(old) != kind:
        return False
    if kind not in ("pytest", "node"):
        return None
    if kind == "pytest":
        old_path, new_path = old.split("::")[0], new.split("::")[0]
        old_names, new_names = (test.split("[", 1)[0].split("::")[1:] for test in (old, new))
    else:
        old_path, new_path = node_path(old), resolve_node_file(root, node_path(new))[0]
        listed = _git_out(root, "ls-tree", "-r", "--name-only", _MAIN).stdout.splitlines()
        held = [name for name in listed if name == old_path or name.endswith("/src/" + old_path)]
        if new_path is None or len(held) != 1:
            return False
        old_path = held[0]
    was = _git_out(root, "show", "%s:%s" % (_MAIN, old_path))
    try:
        now = (root / new_path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    if was.returncode != 0:
        return False
    if kind == "node":
        return was.stdout.replace("\r\n", "\n").rstrip("\n") == now.replace("\r\n", "\n").rstrip("\n")
    if old.partition("[")[2] != new.partition("[")[2]:
        return False
    before, after = _function_of(was.stdout, old_names), _function_of(now, new_names)
    return before is not None and before == after


def _test_or_document(name: str) -> bool:
    """A file of a test suite (under tests/, or named as a test) or a document, whatever it holds: a change to it alone corrects nothing
    by itself."""
    *folders, last = name.split("/")
    return (name in _REGISTRIES or last.endswith((".md", ".rst", ".txt")) or name.startswith("docs/")
            or "tests" in folders or "test" in folders or last == "conftest.py" or last.startswith("test_")
            or last.endswith(("_test.py", ".test.mjs", ".test.js")))


def _only_tests_and_documents(root: Path, sha: str) -> list[str]:
    """The files of the commit `sha` when every one of them is a test file or a document; else [] (also when they cannot be read)."""
    parent, _ = _resolve_parent(root, sha)
    changed = None if parent is None else _fix_files(root, parent, sha)[0]
    return sorted(changed) if changed and all(map(_test_or_document, changed)) else []


def filled_rows(rows: list[dict], main_registry: str | None) -> tuple[list[dict], list[str]]:
    """(the rows of `rows` whose proof was pending on main's registry and is a run now, problems): `prove` judges them as it judges a new
    row. A row that replaces a pending row of main (`replaced.old`) is that row under a new id."""
    if main_registry is None or not Path(main_registry).exists():
        return [], []
    old_rows, problems = load_registry(main_registry, "main registry")
    if old_rows is None:
        return [], problems
    waiting = {r.get("test") for r in old_rows if is_pending(r)}
    return [r for r in rows if not is_pending(r) and not overturns(r) and (r.get("test") in waiting
            or (isinstance(r.get("replaced"), dict) and r["replaced"].get("old") in waiting))], []


def _short(fix: str) -> str:
    """`<owner>/<repo>@<sha>` with the sha cut to 12."""
    repo, _, sha = fix.partition("@")
    return "%s@%s" % (repo, sha[:12])


def _overturned_line(old: dict, new: dict) -> str:
    """What the judge of the diff reads of an overturned rule: both rules, both fixes and the reason."""
    rep = new["replaced"]
    return ('JUDGE OVERTURNED %s: was "%s", fix %s; now %s: "%s", fix %s; why: %s'
            % (rep.get("old"), old.get("defect"), _short(str(old.get("fix"))), new.get("test"), new.get("defect"),
               _short(str(new.get("fix"))), rep.get("overturned")))


def prove(registry: str, main_registry: str | None, repo: str, root: Path, python: str, junit: str | None,
          os_name: str | None = None, run=_run_cmd) -> tuple[list[str], list[str]]:
    """(the lines to print, the problems). One line per new row and per row whose pending proof was filled; the problems are the red ones.
    `run(argv)` runs the `gh` and `git` commands of the rows that are proved through the GitHub API."""
    rows, load_problems = load_registry(registry)
    if rows is None:
        return [], load_problems
    fresh, old_problems = new_rows(rows, main_registry)
    if not old_problems:
        filled, old_problems = filled_rows(rows, main_registry)
    if old_problems:
        return [], old_problems
    lines: list[str] = []
    problems: list[str] = []
    cases: list[tuple[str, str | None]] = []  # (test id, the failure text or None)
    rewritten: list[dict] = []
    before_change = _rows_as_on(main_registry)
    for new in filter(overturns, fresh):
        name = new["replaced"].get("old")
        lines.append(_overturned_line(before_change.get(name, {}) if isinstance(name, str) else {}, new))
    for old_row, heir in renamed_rows(rows, main_registry):
        test, fix = heir.get("test"), heir.get("fix")
        if heir in filled or not (isinstance(test, str) and isinstance(fix, str) and _FIX.match(fix)):
            continue
        if os_name is not None and os_name not in _oses(heir):
            continue
        same = _same_test(root, old_row.get("test"), test)
        if same is False:
            rewritten.append(heir)
            continue
        if is_pending(heir):
            continue  # main's row is pending too: there is no proof yet to keep or lose, and the run that fills it is judged
        why = ("and its body is the same, so it is not run again" if same
               else "and a row of this kind cannot be compared or run again here")
        lines.append("JUDGE %s: replaces %s %s; fix %s" % (test, old_row.get("test"), why, _short(fix)))
    before = _rows_before_the_rules(root) if (fresh or filled or rewritten) and not _into_main() else set()
    judged = [(r, False, False) for r in fresh] + [(r, True, False) for r in filled] + [(r, False, True) for r in rewritten]
    for row, late, renamed in judged:
        test = row.get("test")
        fix = row.get("fix")
        if not (isinstance(test, str) and isinstance(fix, str) and _FIX.match(fix)):
            continue  # check reports a malformed row; there is nothing to run
        if os_name is not None and os_name not in _oses(row):
            continue
        if is_pending(row):
            lines.append("PENDING %s: not proved yet, its red run on the old code is due before the publication" % test)
            lines.append("JUDGE %s: fix %s; not run yet, so there is no assertion to show" % (test, _short(fix)))
            continue
        fix_repo, _, sha = fix.partition("@")
        # a filled proof is judged here wherever its fix is: no other pull request ever saw the run
        if not late and not overturns(row) and fix_repo.lower() != repo.lower():
            lines.append("%s: proved by %s's pull request (its fix %s is not in %s)" % (test, fix_repo, sha[:12], repo))
            lines.append("JUDGE %s: fix %s; no assertion here: that pull request proves it" % (test, _short(fix)))
            continue
        system = os_name
        if late or is_compile_gtest(row):
            # the runs that were due are made together, once, on the Linux leg, and a compile error is the log of one job: a row that runs on
            # Linux is proved by that leg alone
            system = "linux" if "linux" in _oses(row) else "windows"
            if os_name not in (None, system):
                lines.append("%s: its %s proof is judged on the %s leg" % (test, "filled" if late else "compile", system))
                continue
        old = (test, fix) in before and not overturns(row)
        # the fix of a renamed row is not chosen: it is the one main's row names
        why = ""
        if overturns(row) and fix_repo.lower() != repo.lower():
            why = ("an overturned rule is proved here, and its fix %s is a commit of %s: name the commit of %s that corrects the rule"
                   % (sha[:12], fix_repo, repo))
        elif not (late or old or renamed) and (overturns(row) or kind_of(test) in ("pytest", "node")):
            why = _not_of_the_change(root, test, sha)
        failing, quiet = _broad_handlers(root, test) if not why and not old and kind_of(test) == "pytest" else ([], [])
        notes, said = [], []
        if failing:
            why = ("the test catches every exception and fails there (line %s): any error of the old code becomes a failed assertion, so "
                   "the failure shows nothing about the defect; catch the one error that the defect raises" % ", ".join(map(str, failing)))
        elif quiet:
            notes.append("the test catches every exception or one that says something is missing (line %s): a judge reads it, "
                         "to see that the assertion is about the defect" % ", ".join(map(str, quiet)))
        ok, what = (False, why) if why else _prove_one(row, root, python, run, system, any_failure=old, said=said)
        if ok:
            lines.append("OK %s: %s" % (test, what))
            only = _only_tests_and_documents(root, sha) if overturns(row) or kind_of(test) in ("pytest", "node") else []
            if only:
                notes.append("the fix changes only test files and documents (%s): it proves nothing by itself" % ", ".join(only[:5]))
            shown = ("on the parent of the fix: %s" % said[0][:200]) if said else "no assertion is read for this row, see its OK line"
            if overturns(row) and kind_of(test) not in ("pytest", "node"):
                shown = ("no assertion is read for this row and it was not run on the parent of the fix: its OK line names the run of the "
                         "old code, and what that run ran is judged")
            lines.append("JUDGE %s: %sfix %s; %s" % (test, "".join(note + "; " for note in notes), _short(fix), shown))
            cases.append((test, None))
        else:
            if kind_of(test) in ("pytest", "node"):
                how = ("make the test fail on the code before the fix (it must hold the assertion that the fix makes true, and "
                       "run on its own with the files it imports from its own folder), or correct the row's `fix` sha")
            else:
                how = ("point red_on_old at a run of the series from before the fix (the series_commit of its release-plan must not contain it) "
                       "whose %s, or correct the row's `fix` sha"
                       % ("job log holds `error`, with the job in the URL and a runs-on label that names the system proved"
                          if kind_of(test) == "compile" or is_compile_gtest(row) else _junit_hint(what)))
            problems.append(_line("%s row (%s)" % (registry, test), what, how))
            cases.append((test, what))
    if not fresh and not filled and not rewritten:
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


# ---------------------------------------------------------------- what a publication requires


def publishable(registries: list[str]) -> tuple[list[str], str]:
    """(problems, the OK summary): a publication waits for every red run on the old code that is due, so one pending row in any of the
    registries stops it; a registry that cannot be read or fails its schema stops it too, never "no pending row"."""
    problems: list[str] = []
    counted = 0
    for path in registries:
        rows, broken = load_registry(path)
        problems.extend(broken)
        for row in rows or []:
            counted += 1
            if is_pending(row):
                problems.append(_line("%s row (%s)" % (path, row.get("test")), "its red run on the old code is still pending, so nothing is published",
                                      "run the test on the code before its fix and write the run URL in red_on_old, in place of \"pending\""))
    return problems, "%d row(s), none pending" % counted


# ---------------------------------------------------------------- command line


def ids(registry: str, os_name: str, kind: str = "pytest") -> tuple[list[str] | None, list[str]]:
    """(the ids, problems): the `test` of every row of the registry for os_name whose kind is `kind`, in order; None when the registry fails its schema."""
    rows, problems = load_registry(registry)
    if rows is None or problems:
        return None, problems
    return [r["test"] for r in rows if kind_of(r.get("test")) == kind and os_name in _oses(r)], []



def main(argv: list[str] | None = None) -> int:
    # A line printed here carries what a test or a registry says, and a console that has no byte for one of its characters
    # (cp1252 on a Windows runner) writes it escaped: a proof must not end in a traceback over how a line is written.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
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
    c.add_argument("--repo", default=None, metavar="OWNER/REPO",
                   help="the repository of --root when it has no GitHub `origin` remote: every fix of its own rows must be an ancestor of HEAD")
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
    i = sub.add_parser("ids")
    i.add_argument("--registry", required=True)
    i.add_argument("--os", dest="os_name", required=True, choices=OSES)
    i.add_argument("--kind", default="pytest", choices=["pytest"])
    u = sub.add_parser("publishable")
    u.add_argument("--registry", action="append", required=True)
    r = sub.add_parser("red-run", help="is this run a red run of this test on the old code? For a proof that no registry row holds")
    r.add_argument("--run", required=True, help="owner/repo/actions/runs/ID[/job/ID], its https address, or a bare ID with --repo")
    r.add_argument("--repo", default=None, metavar="OWNER/REPO", help="the repository of a bare run ID")
    r.add_argument("--test", required=True, help="gtest:Suite.Name, xpcshell:path[#task], node:..., wrapper:<pytest id> or a pytest id")
    r.add_argument("--os", dest="os_names", action="append", default=[], choices=OSES,
                   help="a system whose junit artifact must hold the failed case (repeatable); without it one system is enough")
    r.add_argument("--root", type=Path, default=None, help="a clone of the repository the run built, for --fix (default: the current folder)")
    old = r.add_mutually_exclusive_group(required=True)
    old.add_argument("--fix", default=None, metavar="SHA", help="the commit of the correction: the commit the run built must lack it")
    old.add_argument("--caller-judges-series", action="store_true",
                     help="check no commit: read series_commit= in the output and judge that the run is on the old code")
    args = ap.parse_args(argv)
    if args.mode == "red-run":
        ok, what, series = red_run_proof(args.run, args.test, (args.root or Path.cwd()).resolve(), args.fix, args.os_names,
                                        run=_run_cmd, repo=args.repo)
        print("OK ci_regressions red-run %s: %s" % (args.test, what) if ok else
              _line("%s (%s)" % (args.run, args.test), what, "give a run of the code from before the correction whose junit artifact holds "
                    "the failed case; an artifact expires, so judge a run when the change that names it is made"))
        print("series_commit=%s" % (series or "unknown"))
        return 0 if ok else 1
    if args.mode == "publishable":
        problems, summary = publishable(args.registry)
        for line in problems:
            print(line)
        if problems:
            return 1
        print("OK ci_regressions publishable: %s" % summary)
        return 0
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
        lines, problems = prove(args.registry, args.main_registry, args.repo, (args.root or Path.cwd()).resolve(), args.python,
                                args.junit, args.os_name)
        for line in lines + problems:
            print(line)
        return 1 if problems else 0
    if args.mode == "check":
        root = args.root if args.root is not None else Path.cwd()
        aside: list[str] = []
        problems, summary = check(args.registry, args.main_registry, root, args.suites, args.python, args.tree_root, args.declared, args.repo,
                                  aside=aside)
        for line in aside:
            print(line)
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

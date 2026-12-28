# invisible_core

This repository is the configuration and launch layer of the engine: the seal, the profile a seed describes, the prefs
written to `user.js`, the engine download and its checks, geo, timezone and language, the proxy, and the client that
drives the engine over Juggler (`src/invisible_core/juggler/`). The engine itself is the patch series in
[firefox_antidetect_patch](https://github.com/oss-invisible/firefox_antidetect_patch); the wrappers, such as
[invisible_playwright](https://github.com/oss-invisible/playwright), import this package.

Start from `docs/README.md`. Every rule lives in `docs/decisions/`, one file per rule, each naming the test that fails
when the code breaks it.

## Commands

```
python -m pytest <test file>              # the test file you changed; the job `tests` of `.github/workflows/ci.yml` runs the default suite (no browser, no network, excludes `slow` and `e2e`)
python -m invisible_core doctor [--deep]  # every cached engine and the core pin against the seal
python -m invisible_core seal --binary <dir> [--tag <tag>] [-o <file>]   # a local seal from an unpacked build
python -m invisible_core.release check --verify-index   # the version gate: wheel and sdist against PUBLISHED.json (`publish.yml` runs it before an upload; the path to a release is `docs/releasing.md`)
python -m invisible_core.release show     # the digests, no verdict
git config core.hooksPath .githooks       # the pre-push hook: name scan, disclosure scan and identity check, no test and no lint (the job `tests` of `ci.yml` runs the suite, the job `short` of `.github/workflows/short.yml` the lint; policy in src/invisible_core/hooks.py)
```

`python -m pytest -m unit` alone is not the default suite and passes on less than it covers: the verdict is the default selection, which the job `tests` of `ci.yml` runs.

## Every change

1. A branch, the change and its test. A defect is closed by a test that fails on the old code and passes on the fix,
   with a row in `ci/regressions.json`.
   The row is proved by GitHub on the parent of its fix: the test must fail there by assertion (a failed `assert`, an
   AssertionError, or an expected exception that was not raised; an ImportError or an AttributeError is not a proof), and
   the fix is a commit of this change, not yet on `main`, that changes more than the test, the registry and documents.
   When the old code raises, catch that one error and assert on it (`except TheError as error: got = error`). An
   `except Exception` that fails the test is red. One that does not, or one of AttributeError, ImportError or
   NameError, is printed as `JUDGE`, and the judge of the diff reads every such row.
   A rule that was wrong is overturned, not edited: the new test takes the old row's place with `replaced`
   `{old, why, pr, overturned}`, where `overturned` is one line that says why the old rule was wrong. Only then may the
   row change `defect` and `fix` (`os`, `pr` and `added` stay the old ones). Its fix is another commit, of this
   repository and of this change. A pytest or `node:` test is red by assertion on the parent of that fix; a `gtest:`,
  `xpcshell:` or `compile:` one is red in a run of the old code, which lacks the fix, and the judge reads what it ran.
   The proof prints it as `JUDGE OVERTURNED` with both defects, both fixes and the reason.
2. Push the branch and open a pull request: the `gate` job of `.github/workflows/ci.yml` decides. Pull requests to
   `main` go through the merge queue. While writing, `python -m pytest <test file>` runs the file you changed.
   Every round starts with the short check (`.github/workflows/short.yml`, under five minutes: lint, the registry of
   regressions and the proof of the new rows, the language of the repository, the rules of the workflows, the documents against the workflows,
   and the censuses, the tests that scan every test file, workflow or script, listed in
   `tests/test_the_short_check_runs_the_censuses.py` with the
   tests that otherwise turn red after the whole suite) and
   nothing else starts until it is green. A push of a branch without a pull request runs the short check only, and the
   merge queue and a push to `main` do not run the long jobs again on a tree a green run has judged with the same key
   (`docs/releasing.md`). One of those is the install of the
   change's own wheel as a user does it (`.github/workflows/user-install.yml` with `source: git`). Nothing runs on a date.
   A pull request that raises the number needs a green round of the package on that very tree (`docs/releasing.md`).
3. A value a page can read is declared here and read by the engine; it never comes from the machine the session runs
   on. The decisions under `docs/decisions/page-*` say which value, and the engine side is in the series.

# invisible_core

This repository is the configuration and launch layer of the engine: the seal, the profile a seed describes, the prefs
written to `user.js`, the engine download and its checks, geo, timezone and language, the proxy, and the client that
drives the engine over Juggler (`src/invisible_core/juggler/`). The engine itself is Firefox with a patch series,
released at [firefox_antidetect_patch](https://github.com/oss-invisible/firefox_antidetect_patch). The wrappers, such
as [invisible_playwright](https://github.com/oss-invisible/playwright), import this package.

Start from `docs/README.md`. Every rule lives in `docs/decisions/`, one file per rule, each naming the test that fails
when the code breaks it.

## Commands

```
python -m pytest <test file>              # the test file you changed
python -m invisible_core doctor [--deep]  # every cached engine and the core pin against the seal
python -m invisible_core seal --binary <dir> [--tag <tag>] [-o <file>]   # a local seal from an unpacked build
python -m invisible_core.release check --verify-index   # the version gate; the road to a release is `docs/releasing.md`
python -m invisible_core.release show     # the digests, no verdict
git config core.hooksPath .githooks       # the pre-push hook: name scan, disclosure scan, identity check; no tests, no lint
```

The default suite, run by the job `tests` of `.github/workflows/ci.yml`, has no browser and no network and excludes
`slow` and `e2e`. `python -m pytest -m unit` alone is less than that.

## Every change

1. A branch, the change and its test. A defect is closed by a test that fails on the old code and passes on the fix,
   with a row in `ci/regressions.json`
   (`python -I scripts/registry_row.py ci/regressions.json <row.json> --write` puts it in its place).
   GitHub runs the test of a new row on the parent of its fix, where it must fail by assertion (an ImportError or an
   AttributeError proves nothing), so the fix is a commit of your change. When the old code raises, catch that one
   error and assert on it. The format of a row is at the top of `scripts/ci_regressions.py`; what proves a row, and how
   a rule that was wrong is overturned, is in the docstring of its `prove` function.
2. Push the branch and open a pull request: the `gate` job of `.github/workflows/ci.yml` decides, and `main` goes
   through the merge queue. The short check (`.github/workflows/short.yml`) runs first and nothing else starts until it
   is green; a push of a branch with no pull request runs it alone. A pull request that raises the version needs a
   green round of the package on that very tree. The rounds are described in `docs/releasing.md`.
3. A value a page can read is declared here and read by the engine; it never comes from the machine the session runs
   on. `docs/decisions/page-*` say which value; the engine side is in its patch series.

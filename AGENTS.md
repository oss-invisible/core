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
python -m pytest -q                       # the default suite: no browser, no network (excludes `slow` and `e2e`)
python -m invisible_core doctor [--deep]  # every cached engine and the core pin against the seal
python -m invisible_core seal --binary <dir> [--tag <tag>] [-o <file>]   # a local seal from an unpacked build
python -m invisible_core.release check --verify-index   # the version gate: wheel and sdist against PUBLISHED.json
python -m invisible_core.release show     # the digests, no verdict
git config core.hooksPath .githooks       # the pre-push hook: name scan, disclosure scan, identity; tests and lint run on GitHub (policy in src/invisible_core/hooks.py)
```

`python -m pytest -m unit` alone is not the default suite and passes on less than it covers. Run the default.

## Every change

1. A branch, the change and its test. A defect is closed by a test that fails on the old code and passes on the fix,
   with a row in `ci/regressions.json`.
2. `python -m pytest -q`, then a pull request: the `gate` job of `.github/workflows/ci.yml` decides. Pull requests to
   `main` go through the merge queue.
3. A value a page can read is declared here and read by the engine; it never comes from the machine the session runs
   on. The decisions under `docs/decisions/page-*` say which value, and the engine side is in the series.

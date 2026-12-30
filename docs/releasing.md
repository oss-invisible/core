# How a change gets to the index

A rule about these workflows lives here; other files link to it.

## The rounds

- Every round starts with the short check, `short.yml` (the job `short` of `ci.yml`): what only reads files. Every job that
  proves something waits for it: a red there starts nothing else. A job with `always()`, `!cancelled()` or `failure()` in
  its `if` asks for the success of a job that waits, or is a named exception of the `workflow-rules` step (the two that
  read the results of the others).
- A pull request runs `ci.yml`; `gate` is the check the branch protection asks for.
- The long suites run in parts, each on its own machine: `tests` and both `default-selection-stays-inside` jobs, the wrapper's
  unit suite (`scripts/ci_unit_part.py`: one job judges the junit of all its parts) and the zone names. Which test is in which
  part does not change what runs.
- A pull request that raises the number of the core is green only with a round of the package on a core of that very tree
  (the job `package-round`, `scripts/ci_package_round.py`; it prints the command that starts one).
- A push of a branch that is not `main`, a `release/*` or an engine line runs `branch.yml`, which calls `short.yml` and
  nothing else: the whole round starts when a pull request is opened. The branch round stands aside where an open pull
  request of the branch covers the pushed commit (`scripts/ci_branch_route.py`: GitHub says it is mergeable); a pull
  request in conflict gets no `pull_request` run, so there the push runs the short check.
- A push to `main` or to an engine line (`engine/firefox-<N>`) runs `ci.yml`. On an engine line, and in the merge queue, the
  `gate` signs its verdict over the wheel and the sdist that the job `package-dist` built (`.github/actions/verdict`,
  `.github/actions/attest-verdict`). The signature names the tree, the run, the engine and the files.
- On an engine line, `package-dist` also compares `PUBLISHED.json` with the index (`scripts/release_line.py covered`): a
  version the index serves and the ledger lacks is red there, before `publish.yml` would refuse it.
- While the engine of a line has no release yet, `ci/engine-candidate.json` names the run that built it
  (`.github/actions/engine-candidate`).
- The merge queue and a push to `main` reuse a verdict already given on the same whole tree (`scripts/ci_reuse_verdict.py`). A
  run is reused only if it is a green `ci.yml` run of this repository (never of a fork), of a pull request or of the queue, on
  that tree, that ran every job green (a run that reused skipped some, so it is reused by nobody). A pull request's run
  executes the merge of its head with its base, so it counts only if GitHub says that merge is of that very tree too, of a
  pull request toward `main`; a run of the queue counts only if it is one of the queue of `main`. Where GitHub does not say,
  nothing is reused. The run also recorded today's key
  (`scripts/ci_round_key.py`: the tree, the image of every machine the round runs on, which the job `images` reads, the versions
  each install command of the round would get, resolved one command at a time since the core has no lock file, what a job
  downloads by a moving name, and for the wrapper's jobs the wrapper's commit). A push to `main` also needs the green
  `merge_group` run of its sha. So a pull request that is up to date with `main` is tested once. Then the long jobs (`tests`,
  both `default-selection-stays-inside`, `branding-is-retail`, `zone-names-are-the-ones-of-windows`, `user-install`) are skipped
  and declared to `gate`, the wide judge says it has nothing to do, and the wrapper's jobs are not asked for when a run of that
  tree ran them with that wrapper commit. The signed verdict names the runs it stands on, and `verify-verdict` asks GitHub for
  each of them. Another key, a part of it that cannot be read, or a record that is gone (it is kept 7 days) runs everything,
  like every other run.

## The release

A release is the merge of the engine line into `release/<N>.x`. `publish.yml` promotes: it builds nothing and runs no suite.

1. `gate`: the version is asked for (`scripts/release_line.py decide`), `ci/wrapper-proof.json` names a wrapper commit that
   pins it and a green run of the series that ran it, a green round of the line tested the same tree, the signature of its
   files holds (`.github/actions/verify-verdict`), the number is the engine's, no known defect is open for the engine's
   number (`--release` of the series' `tools/open_defects.py`), the engine is published with the bytes of the seal, a green
   round of the package proved a core of this very tree on that engine, judged with the list of the package's main
   (`scripts/ci_package_round.py`: without one the upload does not start and the command that starts a round is printed),
   the three packages that pin the core followed the release before this one (`scripts/release_line.py followed`: red until
   the list of the three is what the `project.dependencies` of the organization's public repositories write, and until
   the newest version an install takes of each of them, on the line of the engine, pins with one plain `==` a core the index
   serves that is not older; the command that starts its core-follow is printed, and a yanked core version does not have to
   be followed), and the ledger admits the version.
2. `upload`: the signed files go to PyPI through the `pypi` environment (branches `release/*`). The ledger entry is pushed to
   `ledger/<version>`, never to the line or to `main`, and the run's summary gives the command that opens its pull request: a
   person runs it (a pull request opened by a job of Actions starts no required check).

3. `on-index`: PyPI serves those very files. `user-install.yml` installs them as a user does. No job starts the packages
   that pin the core: each of those repositories has its own `core-follow`, started by hand (`gh workflow run core-follow
   -R oss-invisible/<repository> -f expect=<version>`), and the next release of the core is red in `gate` until they followed.
4. `release`, last: the tag `v<version>` and the release page, with the files, published once (releases are immutable).
5. `main-says-the-index`: the default branch carries the number and the ledger entry of what has just been published. The
   entry may still wait on `ledger/<version>` when its pull request goes into `main`, and there it is compared with the signed
   files and the released commit: a branch that is missing or records anything else is red. After a release from a line,
   `main` records it by a pull request of its own and the job is red until then. Red here holds nothing that has gone out: it
   says that a pull request is missing. A record left unmerged stops the next release (`release check --verify-index`).

A record on top of a released commit is known by what it changes (`PUBLISHED.json`, and nothing but it, `_version.py` and
`CHANGELOG.md`), not by its subject, so that a merged or squashed pull request of `ledger/<version>` is read as one. The push
that brings it is judged as itself.

Every round of `ci.yml` also installs the wheel of the change as a user does (`user-install.yml` with `source: git`), so a
change that breaks the install is red before it is merged.

By hand (`publish.yml` on the release line) it does what is missing and uploads nothing twice.

The publication installs only `ci/py-lock/release.txt`, with `--require-hashes` (`scripts/release_lock.py`), and this tree
with nothing fetched for it; the build of the files that get signed (`package-dist` of `ci.yml`, a job that signs) installs
only `ci/py-lock/build.txt`, the build tools at the same versions. `wheel-carries-the-tables` runs the gate's tools step on a
copy of the tree one version ahead, because the tree of a release has a version that no index serves yet. `gate` records the sha256 the signed verdict lists before it installs anything, and every job that takes the files
compares them with those (`scripts/signed_dist.py`). After a change of the dependencies in `pyproject.toml`, run
`python scripts/release_lock.py write` (it needs `uv`); until then
`tests/test_the_publication_installs_only_a_hashed_lock.py` is red.

### The dry run

`publish-dry-run.yml` walks the same road before the day of a publication: it calls `publish.yml` with `dry_run: true`, so
the jobs and the checks are the same, without the upload, the ledger entry, the tag, the release page and the start of the
clients. In the place of the upload, the job `rehearse` runs its steps up to the upload, `publish --dry-run`, and what only
the act itself would say (`scripts/publish_rehearsal.py`): that the index will read the two files, and that the rules of
GitHub admit the tag and the environment. It starts on a pull request to `main` or `release/**` that changes anything a
publication is made of, the number included, and by hand.

- A pull request to a release line that asks for a release is judged as that release.
- Every other run is a **replay**: the tree of the newest `v*` tag, with `scripts/`, `.github/` and `ci/py-lock/` of the
  change laid over it (the step prints which files are whose). It is how a change of the road is run before it is needed.
  An open known defect is reported in a replay and does not stop it, and so is the answer about the round of the package (the
  record of a version already out may be gone); every other road stops on both.

A replay needs the artifacts of the last release (GitHub keeps the series' `release-plan` and this repository's
`package-dist` for a limited time): after they expire it is red until a new version is out.

**A green replay proves nothing of `ci/wrapper-proof.json`, `ci/regressions.json`, `src/` or `pyproject.toml` of the
change**: they come from the released commit, even when the change to one of them is what started the run. The step that
prints the provenance warns when the change touches `ci/wrapper-proof.json`, `ci/regressions.json` or `src/`. A change that
removes a runtime dependency together with its lock is red in `pip check` of a replay.

A check added to the publication goes in a job or a step that both roads run:
`tests/test_the_dry_run_walks_the_whole_road.py` is red otherwise.

## The branches of the sibling repositories

The job `sibling-repos` of `ci.yml` runs the tests that read the wrapper, Selenium, Puppeteer and the MCP server beside the
core. While the release line of the engine is not in the mains of those four, `ci/sibling-lines` names their branches
(`scripts/sibling_refs.py`), and every round reads it, a push to `main` too: the pin of the wrapper (`tests/test_pin.py`) and
the names the others take from the core are compared with the branch the file names. So a pull request that raises the number
of the core needs that branch of the wrapper to pin the new number already.

The release deletes the file: when the four branches are merged into their mains, a pull request of the core to `main` removes
`ci/sibling-lines`, and the four branches are deleted after it. Until then the file stays, or `sibling-repos` is red on `main`:
without it the job reads the siblings' mains, which pin an older core. A branch the file names that is gone is red in the first
step of the job, with the words to delete the file.

## The other workflows

`chain-guard.yml`, `noreply-identity.yml`, `sheets.yml`, `retail-capture.yml`, `retail-window-geometry.yml`;
`wrapper-on-this-core.yml` and `wrapper-unit-on-this-core.yml` are called by `ci.yml`.

`guard.yml` holds the rules of the workflows on a change from outside it: it reads the change's files as data, takes the rules
from `main` and their configuration from the base of the change, and is red when the change takes something from the verdict,
naming each thing it takes. It lists what is free, and every other change takes something: the documents, the product
(`src/<package>/`, except what is under `testing`, a `conftest.py` and what names pytest), a new test file, a change of a test
file that no other test imports and that loses no test and no assertion, and a list of proofs or of open defects that only gains
rows. A test file that can end or change the whole run, or that uses pytest other than through a short list of its names, is not
free. The guard reads text and runs nothing: what the code of a change does as it runs is left to the results of the run and to the
review of the diff. An organization ruleset is what requires it, and in this repository it runs on every change.

## The map, written by `scripts/workflow_map.py`

<!-- workflow-map:begin -->
| workflow | starts on | jobs | the verdict waits for | blocks |
|---|---|---|---|---|
| `branch.yml` | push (branches-ignore: main, engine/**, gh-readonly-queue/**, release/**, probe/**, proof/**, study/**, caccia/**, hunt/**) | route, ci (calls short.yml), verdict | verdict: route, ci | - |
| `chain-guard.yml` | push (branches: main; paths: scripts/chain_guard/**, .github/workflows/chain-guard.yml), pull_request (paths: scripts/chain_guard/**, .github/workflows/chain-guard.yml) | tests, bite, verdict | verdict: tests, bite | - |
| `ci.yml` | push (branches: main, engine/firefox-*), pull_request, merge_group (types: checks_requested) | short (calls short.yml), tests, sibling-repos, msix-host, repair-through-the-installer, wheel-carries-the-tables, engine-born-in-the-job, linux-deps-headless (calls linux-deps.yml), headless-display, arm64-host, package-dist, branding-is-retail, default-selection-stays-inside, default-selection-stays-inside-windows, images, wrapper-job-needed, wrapper-on-this-core (calls wrapper-on-this-core.yml), wrapper-unit-on-this-core (calls wrapper-unit-on-this-core.yml), package-round, wide-judge-piece, wide-judge, regressions-prove, noreply-identity (calls noreply-identity.yml), zone-names-are-the-ones-of-windows, user-install (calls user-install.yml), published-names, gate | gate: noreply-identity, tests, images, user-install, regressions-prove, zone-names-are-the-ones-of-windows, msix-host, arm64-host, branding-is-retail, repair-through-the-installer, wheel-carries-the-tables, default-selection-stays-inside, default-selection-stays-inside-windows, engine-born-in-the-job, linux-deps-headless, headless-display, sibling-repos, wrapper-job-needed, wrapper-on-this-core, wrapper-unit-on-this-core, wide-judge-piece, wide-judge, package-dist, package-round, published-names, short | the merge (required check `gate`) |
| `guard.yml` | pull_request, merge_group | guard | - | - |
| `names-of-pr.yml` | workflow_dispatch | names | - | - |
| `noreply-identity.yml` | workflow_call, push (branches-ignore: main, gh-readonly-queue/**; tags: **) | noreply-identity | - | - |
| `publish-dry-run.yml` | pull_request (branches: main, release/**; paths: .github/workflows/publish.yml, .github/workflows/publish-dry-run.yml, .github/workflows/user-install.yml, .github/actions/**, scripts/**, ci/py-lock/**, ci/wrapper-proof.json, src/invisible_core/_version.py, src/invisible_core/release.py, src/invisible_core/seal.json, pyproject.toml), workflow_dispatch | plan, dry-run (calls publish.yml), whole-road | - | - |
| `publish.yml` | workflow_call, push (branches: release/**), workflow_dispatch | already-published, gate, rehearse, upload, on-index, user-install (calls user-install.yml), release, main-says-the-index | gate: already-published | publishing: `release` after already-published, gate, on-index |
| `retail-capture.yml` | push (branches: main; paths: captures/REQUEST.json), pull_request (paths: captures/REQUEST.json) | capture | - | - |
| `retail-compare.yml` | push (branches: main; paths: captures/REQUEST.json), pull_request (paths: captures/REQUEST.json) | releases, capture, compare | - | - |
| `retail-gfx-features.yml` | push (branches: main; paths: captures/GFX_REQUEST.json), pull_request (paths: captures/GFX_REQUEST.json) | request, measure | - | - |
| `retail-window-geometry.yml` | push (branches: main; paths: captures/WINDOW_GEOMETRY_REQUEST.json), pull_request (paths: captures/WINDOW_GEOMETRY_REQUEST.json) | request, capture, judge | - | - |
| `sheets.yml` | push (branches: main; paths: scripts/sheets/**, .github/workflows/sheets.yml), pull_request (paths: scripts/sheets/**, .github/workflows/sheets.yml) | tests, bite, verdict | verdict: tests, bite | - |
| `short.yml` | workflow_call | short | - | - |
| `user-install.yml` | workflow_call, workflow_dispatch, pull_request (paths: PUBLISHED.json) | install | - | - |
| `wrapper-on-this-core.yml` | workflow_call | linux-deps (calls linux-deps.yml), wrapper-on-this-core | - | - |
| `wrapper-unit-on-this-core.yml` | workflow_call | wrapper-unit-part, wrapper-unit-on-this-core | - | - |
<!-- workflow-map:end -->

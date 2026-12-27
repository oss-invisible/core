#!/usr/bin/env bash
# The series run that ci/wrapper-proof.json names (`series_run`) ran the wrapper commit the file names, on this core's seal.
#
# ONE TEXT for the two paths: the `wrapper-job-needed` job of ci.yml (a pull request, a push, a merge group) and the `series-run` job of
# the `gate` of publish.yml, so what a release is judged by cannot drift from what main was judged by.
#
# The series is the engine's private repository: GH_TOKEN is the token of .github/actions/engine-token. A pull request from a fork has none
# (FORK_PR=true): into main it is not checked here, because the merge queue runs this script with the key before anything is merged; into any
# other branch, which has no queue, it is red.
#
# Downloads, with GH_TOKEN, the record of the run, the listing of its artifacts and the zip of its `release-plan`, and
# hands them to `wrapper_on_this_core.py check-release-plan`, which decides (a 'candidate' plan of release.yml, or a 'published' plan of
# published-gate.yml on main). A download that fails is red, never a pass; a run with no plan is red.
#
# Run from the root of the core's checkout. PYTHON names the interpreter (default python3); RUNNER_TEMP is where the files are written.
set -euo pipefail
PY="${PYTHON:-python3}"
# The version of the proof is judged where a release is (a tag, a merge group, a push to main, a pull request from release/*): the scope is
# decided by `proof-scope` from the variables every step has, so the text of this step is the same on every path and no `if:` can skip it.
# Skipped only when `proof-scope` prints exactly `not-judged`: a script that dies or prints nothing leaves the check to run.
if [ "$("$PY" scripts/wrapper_on_this_core.py proof-scope)" = "not-judged" ]; then exit 0; fi
if [ "${FORK_PR:-false}" = "true" ]; then
  if [ "${BASE_REF:-}" = "main" ]; then
    echo "NOT CHECKED: this pull request comes from a fork and cannot read the engine; the merge queue runs this check before anything is merged"
    exit 0
  fi
  echo "FAIL scripts/verify_series_run.sh: this pull request comes from a fork and cannot read the engine: a maintainer pushes the commit to a branch of this repository, and the check runs there"
  exit 1
fi
SERIES=oss-invisible/engine
D="$RUNNER_TEMP/release-plan"
mkdir -p "$D"
RUN="$("$PY" scripts/wrapper_on_this_core.py read-series-run --file ci/wrapper-proof.json)"
gh api "repos/$SERIES/actions/runs/$RUN" > "$D/run.json"
gh api "repos/$SERIES/actions/runs/$RUN/artifacts?name=release-plan&per_page=100" > "$D/artifacts.json"
ID="$("$PY" scripts/wrapper_on_this_core.py artifact-id --artifacts "$D/artifacts.json")"
ZIP=()
if [ -n "$ID" ]; then
  gh api "repos/$SERIES/actions/artifacts/$ID/zip" > "$D/release-plan.zip"
  ZIP=(--zip "$D/release-plan.zip")
fi
"$PY" scripts/wrapper_on_this_core.py check-release-plan --file ci/wrapper-proof.json --seal src/invisible_core/seal.json \
  --run "$D/run.json" ${ZIP[@]+"${ZIP[@]}"}

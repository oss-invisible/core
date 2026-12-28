"""One CI run per commit, and a new push replaces the run it supersedes.

`ci.yml` used to trigger on `push: branches: ["**"]` AND on `pull_request`, so
every commit pushed to a branch with an open pull request started fifteen jobs
twice. About fifty of the queued jobs of the account were such duplicates while
the account's job limit was full. A pull request is covered by `pull_request`;
`push` stays only for main and for the line of an engine (`engine/firefox-*`), whose round signs the verdict publish.yml asks for.

What the workflows promise, checked here on the files themselves:

  1. A workflow with a `pull_request` trigger has no `push` trigger that also
     matches feature branches (an unfiltered push, `**`, or a wildcard); the
     line of an engine is not one.
  2. The push triggers a gate reads are still there: `publish.yml` on a release
     line (`release/**`), and `ci.yml` on main and on the engine line (the
     context the branch protection requires is the `gate` job; it keeps its
     name).
  3. A workflow that runs on pull requests has a concurrency group that cancels
     on pull requests and on nothing else: a push to main, a tag, a schedule or
     a manual run each get a group of their own and are never cancelled.
     Publish and scheduled workflows never cancel at all.
  3b. The branch round (branch.yml) calls ci.yml on the push of every branch but
     main, so a push of the same branch may cancel the round it supersedes: its
     group is keyed on the ref and cancels, and its `push` trigger ignores main
     (so it cannot cancel a run of main) and has no `branches` or `tags` list.
     It also ignores `release/**` (a push there starts publish.yml, which runs no
     round) and `engine/**` (ci.yml starts there itself).
     ci.yml keys its own group on the literal `ci-`: in a called workflow
     `github.workflow` is the caller's name.
  3c. A push to the line of an engine (`engine/firefox-*`) runs ci.yml whole,
     with no path filter and a group of its own, so no commit of the line loses
     its round.
  4. A hunt workflow has its own group and caps every matrix at 8 parallel
     jobs.

The checkers are tested on known-bad inputs first, because a check that has
only ever said "fine" is not known to be able to say anything else.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"

#: The one expression a cancelling group may use, whitespace aside.
CANCEL_ONLY_PULL_REQUESTS = "${{github.event_name=='pull_request'}}"
#: The one clause a group may add for the merge queue: a queue run is keyed on its own ref (one
#: branch per queue entry), which is unique to the entry and never main's.
MERGE_GROUP_CLAUSE = "github.event_name=='merge_group'&&github.ref||"
#: Publishing and scheduled workflows: an upload or a snapshot that has started
#: is allowed to finish.
NEVER_CANCEL = {"publish.yml", "publish-wiki.yml", "counters.yml"}
#: The only branches a `push` may name in a workflow that also runs on pull requests.
PUSH_BRANCHES = ("main", "engine/firefox-*")
#: The round of every push of a branch but main: a newer push of the branch replaces it.
BRANCH_ROUNDS = {"branch.yml"}
MAX_HUNT_PARALLEL = 8


def load(text: str) -> dict:
    spec = yaml.safe_load(text)
    # PyYAML reads the key `on` as the boolean True.
    if True in spec and "on" not in spec:
        spec["on"] = spec.pop(True)
    return spec


def triggers(spec: dict) -> dict:
    on = spec.get("on")
    if isinstance(on, str):
        return {on: {}}
    if isinstance(on, list):
        return {e: {} for e in on}
    return {e: (c or {}) for e, c in (on or {}).items()}


def _flat(expr) -> str:
    return re.sub(r"\s+", "", str(expr))


def problems_double_run(name: str, spec: dict) -> list[str]:
    ev = triggers(spec)
    if "pull_request" not in ev or "push" not in ev:
        return []
    push = ev["push"]
    branches = push.get("branches")
    if not branches:
        if push.get("tags") and not push.get("branches-ignore"):
            return []  # tags only
        return [f"{name}: `push` without a branch list also runs on feature branches"]
    bad = [b for b in branches if b not in PUSH_BRANCHES]
    if bad:
        return [f"{name}: `push` matches {bad}, which a pull request already covers"]
    return []


def problems_concurrency(name: str, spec: dict) -> list[str]:
    ev = triggers(spec)
    conc = spec.get("concurrency")
    cancel = conc.get("cancel-in-progress") if isinstance(conc, dict) else None
    out = []
    if name in NEVER_CANCEL:
        if conc is not None and cancel is not False:
            out.append(f"{name}: publishing/scheduled workflow may cancel ({cancel!r})")
        return out
    if "hunt" in name:
        return out  # judged by problems_hunt
    if name in BRANCH_ROUNDS:
        return problems_branch_round(name, spec)
    if "pull_request" not in ev:
        # no pull request to replace: it must not cancel anything, anywhere.
        if cancel not in (None, False) and _flat(cancel) != CANCEL_ONLY_PULL_REQUESTS:
            out.append(f"{name}: cancels without a pull request ({cancel!r})")
        return out
    if not isinstance(conc, dict):
        return [f"{name}: runs on pull requests and has no concurrency group"]
    group = str(conc.get("group", ""))
    if _flat(cancel) != CANCEL_ONLY_PULL_REQUESTS:
        out.append(f"{name}: cancel-in-progress is {cancel!r}, not "
                   f"`github.event_name == 'pull_request'`")
    if "github.event.pull_request.number" not in group:
        out.append(f"{name}: the group is not keyed on the pull request number")
    if "github.run_id" not in group:
        out.append(f"{name}: outside a pull request the group is not unique to the run, "
                   f"so a newer pending run of main replaces an older one")
    if "merge_group" in ev and MERGE_GROUP_CLAUSE not in _flat(group):
        out.append(f"{name}: runs on the merge queue and its group is not keyed on the ref of the merge group")
    if "github.ref" in _flat(group).replace(MERGE_GROUP_CLAUSE, "") or "head_ref" in group:
        out.append(f"{name}: the group is keyed on the ref, which is main for every push to main")
    return out


def problems_branch_round(name: str, spec: dict) -> list[str]:
    out = []
    push = triggers(spec).get("push")
    if push is None or "main" not in (push.get("branches-ignore") or []) or push.get("branches") or push.get("tags"):
        out.append(f"{name}: `push` must ignore main and name no branches or tags, or the round could cancel a run of main")
    elif "release/**" not in push["branches-ignore"]:
        out.append(f"{name}: `push` must ignore release/**: the round would run the wrapper's main, which pins the previous core, against the release's core")
    elif "engine/**" not in push["branches-ignore"]:
        out.append(f"{name}: `push` must ignore engine/**: ci.yml starts there itself, a second round of the same commit")
    conc = spec.get("concurrency")
    if not isinstance(conc, dict) or conc.get("cancel-in-progress") is not True:
        out.append(f"{name}: a newer push of the branch must cancel the round it supersedes")
    elif "github.ref" not in str(conc.get("group", "")):
        out.append(f"{name}: the group is not keyed on the ref of the branch")
    return out


def problems_hunt(name: str, spec: dict) -> list[str]:
    if "hunt" not in name:
        return []
    out = []
    conc = spec.get("concurrency")
    if not isinstance(conc, dict) or "hunt" not in (
            str(conc.get("group", "")) + str(spec.get("name", ""))).lower():
        out.append(f"{name}: a hunt needs a concurrency group of its own")
    for job, body in (spec.get("jobs") or {}).items():
        strategy = (body or {}).get("strategy")
        if not isinstance(strategy, dict) or "matrix" not in strategy:
            continue
        cap = strategy.get("max-parallel")
        if not isinstance(cap, int) or cap > MAX_HUNT_PARALLEL:
            out.append(f"{name}: matrix job `{job}` has max-parallel {cap!r} "
                       f"(needs an integer <= {MAX_HUNT_PARALLEL})")
    return out


def all_workflows():
    return sorted(WORKFLOWS.glob("*.yml"))


# ----------------------------------------------------- the checkers can fail

OLD_CI = """
name: ci
on:
  push:
    branches: ["**"]
  pull_request:
"""
BAD_CONCURRENCY = """
name: x
on:
  pull_request:
concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true
"""
GOOD_CONCURRENCY = """
name: x
on:
  push:
    branches: [main]
  pull_request:
concurrency:
  group: ${{ github.workflow }}-${{ github.event_name == 'pull_request' && format('pr-{0}', github.event.pull_request.number) || github.run_id }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}
"""
BRANCH_ROUND = """
name: branch
on:
  push:
    branches-ignore: [main, "gh-readonly-queue/**", "release/**", "engine/**"]
concurrency:
  group: branch-${{ github.ref }}
  cancel-in-progress: true
"""
HUNT_WITHOUT_CAP = """
name: e2e hunt
on:
  workflow_dispatch:
concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true
jobs:
  suite:
    strategy:
      matrix:
        include: ${{ fromJSON(needs.plan.outputs.m) }}
"""


def test_the_old_trigger_is_caught():
    assert problems_double_run("ci.yml", load(OLD_CI))
    assert problems_double_run("ci.yml", load(GOOD_CONCURRENCY)) == []


def test_a_group_keyed_on_the_ref_that_cancels_everywhere_is_caught():
    assert len(problems_concurrency("ci.yml", load(BAD_CONCURRENCY))) >= 3
    assert problems_concurrency("ci.yml", load(GOOD_CONCURRENCY)) == []


def test_a_branch_round_may_cancel_only_on_the_push_of_a_branch_but_main():
    assert problems_concurrency("branch.yml", load(BRANCH_ROUND)) == []
    on_main = BRANCH_ROUND.replace('branches-ignore: [main, "gh-readonly-queue/**", "release/**", "engine/**"]', "branches: [main]")
    assert problems_concurrency("branch.yml", load(on_main))
    no_cancel = BRANCH_ROUND.replace("cancel-in-progress: true", "cancel-in-progress: false")
    assert problems_concurrency("branch.yml", load(no_cancel))
    by_run = BRANCH_ROUND.replace("${{ github.ref }}", "${{ github.run_id }}")
    assert problems_concurrency("branch.yml", load(by_run))
    # any other workflow that cancels without a pull request is still refused
    assert problems_concurrency("other.yml", load(BRANCH_ROUND))


def test_a_branch_round_that_starts_on_a_release_branch_is_caught():
    assert problems_branch_round("branch.yml", load(BRANCH_ROUND)) == []
    for missing in ("release/**", "engine/**"):
        started = BRANCH_ROUND.replace(', "%s"' % missing, "")
        assert started != BRANCH_ROUND
        problems = problems_branch_round("branch.yml", load(started))
        assert len(problems) == 1 and missing in problems[0], problems


def test_a_hunt_matrix_without_a_cap_is_caught():
    assert problems_hunt("e2e-hunt.yml", load(HUNT_WITHOUT_CAP))
    capped = HUNT_WITHOUT_CAP.replace("    strategy:\n", "    strategy:\n      max-parallel: 8\n")
    assert problems_hunt("e2e-hunt.yml", load(capped)) == []
    too_many = capped.replace("max-parallel: 8", "max-parallel: 9")
    assert problems_hunt("e2e-hunt.yml", load(too_many))


# ------------------------------------------------------ the workflows here

def test_no_workflow_runs_twice_for_a_commit_of_a_pull_request():
    problems = []
    for path in all_workflows():
        problems += problems_double_run(path.name, load(path.read_text(encoding="utf-8")))
    assert not problems, "\n".join(problems)


def test_the_push_triggers_a_gate_reads_are_still_there():
    ci = triggers(load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8")))
    assert ci["push"]["branches"] == list(PUSH_BRANCHES), "ci must run on every commit of main and of the engine line"
    assert "pull_request" in ci, "ci must run on pull requests: the `gate` context comes from there"
    publish = triggers(load((WORKFLOWS / "publish.yml").read_text(encoding="utf-8")))
    assert publish["push"]["branches"] == ["release/**"], "publish must start on a commit of a release line"


def problems_engine_line(spec: dict) -> list[str]:
    """Why a commit of the engine line could be left without its round."""
    out = []
    push = triggers(spec).get("push") or {}
    if "engine/firefox-*" not in (push.get("branches") or []):
        out.append("ci.yml: must start on a push to engine/firefox-*")
    if set(push) - {"branches"}:
        out.append("ci.yml: `push` takes no filter but the branches, or a commit of the line loses its round")
    group = str((spec.get("concurrency") or {}).get("group", ""))
    if "github.run_id" not in group:
        out.append("ci.yml: every commit of the line keeps its round, so a push takes a group of its own")
    return out


def test_a_push_to_the_engine_line_runs_the_whole_round():
    spec = load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    assert problems_engine_line(spec) == []


@pytest.mark.parametrize("broken, said", [
    ({"on": {"push": {"branches": ["main"]}}}, "engine/firefox-*"),
    ({"on": {"push": {"branches": ["main", "engine/firefox-*"], "paths": ["src/**"]}}}, "no filter"),
    ({"concurrency": {"group": "g", "cancel-in-progress": True}}, "group of its own"),
])
def test_an_engine_line_round_that_skips_a_commit_is_caught(broken, said):
    spec = load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    problems = problems_engine_line({**spec, **broken})
    assert problems and all(said in p for p in problems), problems


def test_the_context_the_branch_protection_requires_keeps_its_name():
    spec = load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    assert "gate" in spec["jobs"] and "name" not in spec["jobs"]["gate"]
    assert spec["name"] == "ci"


def test_the_branch_round_calls_the_round_when_no_pull_request_covers_the_commit():
    branch = load((WORKFLOWS / "branch.yml").read_text(encoding="utf-8"))
    assert branch["name"] == "branch" and "pull_request" not in triggers(branch)
    jobs = branch["jobs"]
    assert jobs["ci"]["uses"] == "./.github/workflows/short.yml" and jobs["ci"]["needs"] == "route"
    assert jobs["ci"]["if"] == "needs.route.outputs.run == 'true'"
    verdict = jobs["verdict"]
    assert verdict["needs"] == ["route", "ci"] and verdict["if"] == "always()"
    short = load((WORKFLOWS / "short.yml").read_text(encoding="utf-8"))
    assert list(triggers(short)) == ["workflow_call"]
    # a branch round is the short check and nothing else: it is the same text the round of a pull request starts with
    ci = load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    assert ci["jobs"]["short"]["uses"] == "./.github/workflows/short.yml"
    assert str(ci["concurrency"]["group"]).startswith("ci-")


def test_every_workflow_cancels_on_pull_requests_and_nowhere_else():
    problems = []
    for path in all_workflows():
        problems += problems_concurrency(path.name, load(path.read_text(encoding="utf-8")))
    assert not problems, "\n".join(problems)


def test_a_hunt_has_its_own_group_and_caps_its_matrices():
    problems = []
    for path in all_workflows():
        problems += problems_hunt(path.name, load(path.read_text(encoding="utf-8")))
    assert not problems, "\n".join(problems)

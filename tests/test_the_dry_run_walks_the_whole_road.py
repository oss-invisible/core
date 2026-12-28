"""The dry run of publish.yml walks the whole road of a publication, or a release can still fail on the day for a check nothing had run.

publish.yml is also called by publish-dry-run.yml with ``dry_run: true``: the same jobs and the same checks, without the upload, the ledger
entry, the tag, the release and the start of the clients. This file holds the two roads together by running the `if` of every job and step
in each situation a run can be in: every step a publication runs is run by the dry run too, or it is in a closed list under one of the things
of ``publish_rehearsal.NOT_REHEARSED``. A check added to the publication alone is red here.

A version already out is walked again as a REPLAY: the tree of the last release, with scripts/, .github/ and ci/py-lock/ of the change under
test laid over it, so a change of the road, or of the lock it installs from, is what runs.

The road reads the engine, a private repository, and the dry run reads it too: ONE secret is handed to it, by name, under the condition of
trusted code of ci.yml. A pull request from a fork skips those steps, a step says so, and a job of the dry run shows as skipped."""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest
import yaml

_REPO = pathlib.Path(__file__).resolve().parents[1]
_WORKFLOWS = _REPO / ".github" / "workflows"
_CALL = "./.github/workflows/publish.yml"

sys.path.insert(0, str(_REPO / "scripts"))

OVERLAY = "in a replay, the scripts of this change over the released tree"
OVERLAID = ("scripts", ".github", "ci/py-lock")
TREE = "the tree of the commit the road named"
DEFECTS = "no known defect is open"
REPORT = "a replay reports the known defects and goes past an open one"
SERIES_STEP = "the series run it names ran that wrapper commit"
KEY = "ENGINE_READ_APP_KEY"
KEY_STEP = "the key of the engine"
FORK_STEP = "a pull request from a fork does not walk the engine"
ENGINE = "oss-invisible/engine"
PUBLIC = "oss-invisible/firefox_antidetect_patch"

# Steps only a publication runs, each under what it does.
ONLY_IN_THE_REAL_ROAD = {
    ("upload", "gate, upload, record"): ("upload", "record"),
    ("upload", "commit the ledger entry"): ("record",),
    ("upload", "push the ledger entry"): ("record",),
    ("release", "create the release page for this version"): ("tag", "release"),
}

# What only the dry run does: what a publication learns from the act itself.
ONLY_IN_THE_DRY_RUN = {
    ("rehearse", "the dry run walks the road of a release, so the commit must ask for one"),
    ("rehearse", "what the upload would send, without sending it"),
    ("rehearse", "the two files, as the index will read them"),
    ("rehearse", "the rules of GitHub that will judge the tag and the environment"),
    ("rehearse", "what a dry run cannot try"),
    ("gate", REPORT),
    ("gate", "a replay walks the question of the round and reports its answer"),
}

# Steps a replay does not reach (the version is already out): only the dry run of a pull request that asks for a release runs them.
ONLY_ON_A_RELEASE_PULL_REQUEST = {
    ("gate", "a round of the package proved this core", ""),   # a replay walks it with --report
    ("gate", "the tools of the publication, from the lock", ""),
    ("gate", "version gate", ""),
    ("gate", DEFECTS, ""),   # a replay runs REPORT in its place
}

# Jobs whose own steps a release pull request cannot reach (nothing is on the index yet): the replay runs them.
ONLY_IN_A_REPLAY = {"on-index", "user-install", "main-says-the-index"}

# Where a step of both roads reads which road it is on. Nothing else may.
DIFFERENT_IN_THE_DRY_RUN = {
    ("already-published", "the commit that is released (a replay walks the last release again)"): "a replay goes back to the last release",
    ("gate", OVERLAY): "a replay runs the scripts and the lock of the change",
    ("rehearse", OVERLAY): "a replay runs the scripts and the lock of the change",
    ("on-index", OVERLAY): "a replay runs the scripts and the lock of the change",
    ("main-says-the-index", OVERLAY): "a replay runs the scripts and the lock of the change",
    ("rehearse", "what the upload would send, without sending it"): "a replay asks the index about a version already out",
    ("rehearse", "the two files, as the index will read them"): "a replay asks the index about a version already out",
    ("rehearse", "the rules of GitHub that will judge the tag and the environment"): "a replay asks about a tag already made",
    ("gate", "does this commit ask for a release"): "a pull request is judged for the branch it goes to",
    ("gate", "version gate"): "a run by hand can say that nothing was ever published",
    ("gate", SERIES_STEP): "a replay asks for the run of a release where that release was proved",
}


# ----------------------------------------------------------------------------------------------- the expressions GitHub evaluates

_TOKEN = re.compile(r"\s*(&&|\|\||==|!=|!|\(|\)|'[^']*'|[A-Za-z_][\w.\-]*(?:\(\))?)")
_STATUS = re.compile(r"\b(success|failure|cancelled|always)\(\)")


def _expression(text: str) -> str:
    text = str(text).strip()
    return text[3:-2].strip() if text.startswith("${{") and text.endswith("}}") else text


def evaluate(expression: str, context: dict):
    """The value of a GitHub expression. A name that `context` does not give is an error, so that nothing is guessed."""
    text = _expression(expression)
    tokens = [t for t in _TOKEN.findall(text) if t]
    assert "".join(tokens).replace(" ", "") == text.replace(" ", ""), f"the reader does not know all of {expression!r}"
    pos = 0

    def next_is(token: str) -> bool:
        nonlocal pos
        if pos < len(tokens) and tokens[pos] == token:
            pos += 1
            return True
        return False

    def primary():
        nonlocal pos
        token = tokens[pos]
        pos += 1
        if token == "!":
            return not primary()
        if token == "(":
            value = either()
            assert next_is(")")
            return value
        if token.startswith("'"):
            return token[1:-1]
        if token == "cancelled()":
            return False
        if token == "always()":
            return True
        return context[token]

    def compared():
        value = primary()
        while pos < len(tokens) and tokens[pos] in ("==", "!="):
            equal = next_is("==") or not next_is("!=")
            other = primary()
            value = (str(value).lower() == str(other).lower()) == equal
        return value

    def both():
        value = compared()
        while next_is("&&"):
            other = compared()
            value = other if value else value
        return value

    def either():
        value = both()
        while next_is("||"):
            other = both()
            value = value if value else other
        return value

    result = either()
    assert pos == len(tokens), f"the reader stopped inside {expression!r}"
    return result


# ----------------------------------------------------------------------------------------------- the situations of a run


def _world(event: str, dry_run="", replay="", present="no", repository="", head="oss-invisible/core") -> dict:
    # On a push and on a run by hand `inputs.dry_run` and `inputs.replay` do not exist: GitHub gives the empty string.
    return {"inputs.dry_run": dry_run, "inputs.replay": replay, "inputs.repository": repository, "inputs.first_release": "",
            "github.event_name": event, "present": present, "github.repository": "oss-invisible/core",
            "github.event.pull_request.head.repo.full_name": head if event == "pull_request" else ""}


PUBLICATIONS = {
    "the push of a release": _world("push"),
    "a run by hand": _world("workflow_dispatch", repository="pypi"),
    "a run by hand on a version already out": _world("workflow_dispatch", present="yes", repository="pypi"),
}
RELEASE_PULL_REQUEST = "a pull request that asks for a release"
DRY_RUNS = {
    RELEASE_PULL_REQUEST: _world("pull_request", dry_run=True, replay=False),
    "a replay on a pull request": _world("pull_request", dry_run=True, replay=True, present="yes"),
    "a replay by hand": _world("workflow_dispatch", dry_run=True, replay=True, present="yes"),
}


def label(step: dict) -> str:
    """How a step is named in the lists above: its name, else its action without the version, else the first line of its script."""
    return step.get("name") or str(step.get("uses", "")).split("@")[0] or step.get("run", "").split("\n")[0]


def _needs(job: dict) -> list[str]:
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


def walk(jobs: dict, world: dict) -> dict[str, list[dict]]:
    """job -> the steps it runs, for the jobs that run when everything that is run is green."""
    results: dict[str, str] = {}
    ran: dict[str, list[dict]] = {}

    def ancestors(name: str) -> set[str]:
        found = set(_needs(jobs[name]))
        for other in list(found):
            found |= ancestors(other)
        return found

    def visit(name: str) -> None:
        if name in results:
            return
        job = jobs[name]
        for other in _needs(job):
            visit(other)
        context = dict(world)
        context.update({"steps.asked.outputs.asked": "yes", "steps.ledger.outputs.branch": "main"})
        for other in _needs(job):
            done = results[other] == "success"
            context[f"needs.{other}.result"] = results[other]
            context[f"needs.{other}.outputs.present"] = world["present"] if done else ""
            context[f"needs.{other}.outputs.asked"] = "yes" if done else ""
            context[f"needs.{other}.outputs.version"] = "79.93.0" if done else ""
        condition = job.get("if", "")
        runs = bool(evaluate(condition, context)) if condition else True
        if not _STATUS.search(str(condition)):
            # without a status function GitHub adds success(), and a skipped ancestor is not a success
            runs = runs and all(results[a] == "success" for a in ancestors(name))
        results[name] = "success" if runs else "skipped"
        if runs:
            steps = job.get("steps") or [{"uses": job["uses"], "with": job.get("with")}]
            ran[name] = [s for s in steps if "if" not in s or evaluate(s["if"], context)]

    for name in jobs:
        visit(name)
    return ran


def _signature(step: dict) -> str:
    return repr((step.get("uses"), step.get("with"), step.get("run"), step.get("env"), step.get("shell")))


def _key3(job: str, step: dict) -> tuple[str, str, str]:
    return job, label(step), str((step.get("with") or {}).get("path", "") if str(step.get("uses", "")).startswith("actions/checkout@") else "")


# ----------------------------------------------------------------------------------------------- the two roads

# The text of a step that reads the road: the inputs of the call, the event, or the branch.
_READS_THE_ROAD = re.compile(r"\binputs\.|github\.event_name|GITHUB_EVENT_NAME|github\.(base_|head_)?ref|GITHUB_(BASE_|HEAD_)?REF")


def _trusted() -> str:
    """The condition of trusted code, as ci.yml writes it. GitHub cannot name the expression of another workflow: the copies are held equal."""
    jobs = yaml.safe_load((_WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    (step,) = [s for s in jobs["wrapper-job-needed"]["steps"] if s.get("id") == "engine"]
    return _expression(step["env"]["TRUSTED"])


def _passed_to_the_dry_run() -> dict:
    """The only `secrets:` a caller of the dry run may write."""
    return {KEY: "${{ (%s) && secrets.%s || '' }}" % (_trusted(), KEY)}


def _without_the_key_read(job: dict) -> dict:
    """The job without the one read of a secret a dry run may make: the key of the engine, handed to the engine-token action by the step of
    that name, under the condition of trusted code. Any other read stays, and is red."""
    steps, found = [], False
    for step in job["steps"]:
        given = step.get("with") or {}
        if (not found and label(step) == KEY_STEP and step.get("uses") == "./.github/actions/engine-token"
                and given.get("private-key") == "${{ secrets.%s }}" % KEY
                and _expression(step.get("if", "")) == f"steps.asked.outputs.asked == 'yes' && ({_trusted()})"):
            step, found = {**step, "with": {k: v for k, v in given.items() if k != "private-key"}}, True
        steps.append(step)
    return {**job, "steps": steps}


def _cannot_write(where: str, permissions, job: dict) -> list[str]:
    out = []
    if not isinstance(permissions, dict) or "write" in permissions.values():
        out.append(f"{where} can write, and it runs in the dry run")
    if "environment" in job or "secrets" in job:
        out.append(f"{where} names an environment or passes secrets, and it runs in the dry run")
    if re.search(r"\bsecrets\.(?!GITHUB_TOKEN\b)", str(job)):
        out.append(f"{where} reads a secret, and it runs in the dry run")
    return out


def road_problems(publish: str, user_install: str) -> list[str]:
    """Why the dry run of this publish.yml does not walk the road of the publication; empty when it does."""
    workflow = yaml.safe_load(publish)
    jobs = workflow["jobs"]
    call = (workflow[True].get("workflow_call") or {}).get("inputs") or {}
    if (call.get("dry_run") or {}).get("default") is not True:
        return ["publish.yml is not callable as a dry run: `on.workflow_call.inputs.dry_run` with `default: true` is missing"]
    out = []
    declared = set((workflow[True]["workflow_call"].get("secrets") or {}))
    if declared - {KEY}:
        out.append(f"publish.yml lets a caller hand it {sorted(declared - {KEY})}: only {KEY}")
    real = {name: walk(jobs, world) for name, world in PUBLICATIONS.items()}
    dry = {name: walk(jobs, world) for name, world in DRY_RUNS.items()}
    dry_signatures = {_signature(s) for ran in dry.values() for steps in ran.values() for s in steps}
    real_signatures = {_signature(s) for ran in real.values() for steps in ran.values() for s in steps}

    seen = set()
    for ran in real.values():
        for job, steps in ran.items():
            for step in steps:
                key = (job, label(step))
                if key in ONLY_IN_THE_REAL_ROAD:
                    seen.add(key)
                    if _signature(step) in dry_signatures:
                        out.append(f"ONLY_IN_THE_REAL_ROAD names {key!r}, which the dry run runs")
                elif _signature(step) not in dry_signatures:
                    out.append(f"step {key[1]!r} of job {job!r} runs only on the day of the publication: run it in the dry run too")
    out += [f"ONLY_IN_THE_REAL_ROAD names {key!r}, which no publication runs" for key in ONLY_IN_THE_REAL_ROAD if key not in seen]

    alone = {(job, label(s)) for ran in dry.values() for job, steps in ran.items() for s in steps if _signature(s) not in real_signatures}
    out += [f"step {k[1]!r} of job {k[0]!r} is run by the dry run alone and is not listed" for k in sorted(alone - ONLY_IN_THE_DRY_RUN)]
    out += [f"ONLY_IN_THE_DRY_RUN names {k!r}, which is not run by the dry run alone" for k in sorted(ONLY_IN_THE_DRY_RUN - alone)]

    replays = [ran for name, ran in dry.items() if name != RELEASE_PULL_REQUEST]
    first = dry[RELEASE_PULL_REQUEST]
    for ran in replays:
        replayed = {_key3(job, s) for job, steps in ran.items() for s in steps}
        asked = {_key3(job, s) for job, steps in first.items() for s in steps}
        only = {k for k in asked - replayed if k[0] != "rehearse"}
        if only != ONLY_ON_A_RELEASE_PULL_REQUEST:
            out.append(f"what a replay does not reach changed: {sorted(only ^ ONLY_ON_A_RELEASE_PULL_REQUEST)}")
        if set(ran) - set(first) != ONLY_IN_A_REPLAY:
            out.append(f"the jobs only a replay runs are {sorted(set(ran) - set(first))}, not {sorted(ONLY_IN_A_REPLAY)}")

    reading = set()
    for ran in dry.values():
        for job, steps in ran.items():
            spec = jobs[job]
            if "continue-on-error" in spec:
                out.append(f"job {job!r} has continue-on-error")
            if _READS_THE_ROAD.search(str({k: v for k, v in spec.items() if k not in ("if", "steps", "needs", "uses", "with")})):
                out.append(f"job {job!r} reads which road it is on outside its `if` and its steps")
            out += _cannot_write(f"job {job!r}", spec.get("permissions", workflow.get("permissions")),
                                 _without_the_key_read(spec) if job == "gate" else spec)
            for step in steps:
                if "continue-on-error" in step:
                    out.append(f"step {label(step)!r} of job {job!r} can fail unnoticed")
                if "uses" not in spec and _READS_THE_ROAD.search(str({k: v for k, v in step.items() if k != "if"})):
                    reading.add((job, label(step)))
    out += [f"step {k[1]!r} of job {k[0]!r} reads which road it is on: a check that differs in the dry run proves nothing"
            for k in sorted(reading - set(DIFFERENT_IN_THE_DRY_RUN))]
    out += [f"DIFFERENT_IN_THE_DRY_RUN names {k!r}, which does not read the road" for k in sorted(set(DIFFERENT_IN_THE_DRY_RUN) - reading)]

    # The lists name steps, and two steps may carry one name: the second would pass as the first one.
    named = [(job, name, "") for job, name in [*ONLY_IN_THE_REAL_ROAD, *ONLY_IN_THE_DRY_RUN, *DIFFERENT_IN_THE_DRY_RUN]]
    for job, name, path in sorted({*named, *ONLY_ON_A_RELEASE_PULL_REQUEST}):
        steps = (jobs.get(job) or {}).get("steps", [])
        count = sum(label(s) == name and (not path or _key3(job, s)[2] == path) for s in steps)
        if count > 1:
            out.append(f"{count} steps of job {job!r} are named {name!r}: a list names one step, and the other would pass under it")

    called = yaml.safe_load(user_install)
    for name, job in called["jobs"].items():
        out += _cannot_write(f"job {name!r} of user-install.yml", job.get("permissions", called.get("permissions")), job)
    return sorted(set(out))


def caller_problems(publish: str, caller: str) -> list[str]:
    """Why this workflow is not a dry run of publish.yml that starts on a pull request."""
    wanted: dict[str, str] = {}
    for job in yaml.safe_load(publish)["jobs"].values():
        for scope, level in (job.get("permissions") or {}).items():
            wanted[scope] = "write" if "write" in (level, wanted.get(scope)) else level
    workflow = yaml.safe_load(caller)
    out = []
    if "pull_request" not in workflow[True]:
        out.append("the dry run does not start on a pull request")
    calls = [(name, job) for name, job in workflow["jobs"].items() if job.get("uses") == _CALL]
    if not calls:
        out.append("no job calls publish.yml")
    for name, job in calls:
        if (job.get("with") or {}).get("dry_run") is not True:
            out.append(f"job {name!r} calls publish.yml without `dry_run: true`")
        if job.get("secrets") != _passed_to_the_dry_run():
            out.append(f"job {name!r} must pass {KEY} to publish.yml, that one alone, by name, under the condition of trusted code, "
                       f"and passes {job.get('secrets')!r}")
        # GitHub checks the permissions of EVERY job of the called file before it starts, the skipped ones too: one short and the run never starts.
        granted = job.get("permissions") or {}
        short = sorted(s for s, level in wanted.items() if granted.get(s) != "write" and granted.get(s) != level)
        if short:
            out.append(f"job {name!r} does not grant {short}, so the run would not start (startup_failure)")
    return out


def _text(name: str) -> str:
    return (_WORKFLOWS / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def _jobs(name: str = "publish.yml") -> dict:
    return yaml.safe_load(_text(name))["jobs"]


def _step(job: str, name: str, workflow: str = "publish.yml") -> dict:
    (step,) = [s for s in _jobs(workflow)[job]["steps"] if label(s) == name]
    return step


# ----------------------------------------------------------------------------------------------- the repository


def test_every_step_of_the_publication_is_in_the_dry_run_or_in_the_closed_lists():
    assert road_problems(_text("publish.yml"), _text("user-install.yml")) == []


def test_the_dry_run_is_started_by_a_pull_request_and_granted_what_the_called_file_declares():
    assert caller_problems(_text("publish.yml"), _text("publish-dry-run.yml")) == []


def test_what_is_not_rehearsed_is_four_things_each_with_its_reason():
    from publish_rehearsal import NOT_REHEARSED

    assert set(NOT_REHEARSED) == {"upload", "record", "tag", "release"}
    assert all(reason.strip() and usual.strip() for reason, usual in NOT_REHEARSED.values())
    assert {k for keys in ONLY_IN_THE_REAL_ROAD.values() for k in keys} == set(NOT_REHEARSED)


def test_a_dry_run_never_shares_the_queue_of_a_publication():
    group = yaml.safe_load(_text("publish.yml"))["concurrency"]["group"]
    assert group == "${{ inputs.dry_run && format('publish-dry-run-road-{0}', github.run_id) || 'publish' }}"


def test_the_replay_lays_over_the_tree_everything_the_road_runs_and_installs_from():
    import release_lock

    for path in (release_lock.TXT_PATH, release_lock.BUILD_TXT_PATH):
        assert path.relative_to(release_lock.ROOT).as_posix().startswith(tuple(p + "/" for p in OVERLAID))
    run = _step("gate", OVERLAY)["run"]
    assert all(line.endswith(" ".join(OVERLAID)) for line in run.split("\n") if line.startswith(("git rm", "git diff"))), run
    jobs = _jobs()
    overlaid = [name for name, job in jobs.items() if any(label(s) == OVERLAY for s in job.get("steps", []))]
    for name, job in jobs.items():
        runs_the_tree = any(re.search(r"scripts/|-m invisible_core\.|uses': '\./", str(s)) for s in job.get("steps", []))
        walked = any(name in walk(jobs, world) for world in DRY_RUNS.values())
        if runs_the_tree and walked:
            assert name in overlaid, f"job {name!r} runs files of the tree and a replay would run the released ones"
    for name in overlaid:
        steps = jobs[name]["steps"]
        first = str(steps[0]["uses"]).startswith("actions/checkout@") and [label(s) for s in steps[1:3]] == [TREE, OVERLAY]
        assert first, f"{name}: nothing of the tree runs before"
        assert steps[2] == _step("gate", OVERLAY), f"{name}: one text of the overlay"


def test_the_dry_run_starts_on_every_file_a_publication_is_made_of():
    paths = yaml.safe_load(_text("publish-dry-run.yml"))[True]["pull_request"]["paths"]
    for wanted in (".github/workflows/publish.yml", ".github/workflows/publish-dry-run.yml", ".github/workflows/user-install.yml",
                   ".github/actions/**", "scripts/**", "ci/py-lock/**", "ci/wrapper-proof.json", "src/invisible_core/_version.py",
                   "src/invisible_core/release.py", "src/invisible_core/seal.json", "pyproject.toml"):
        assert wanted in paths, wanted
    assert yaml.safe_load(_text("publish-dry-run.yml"))[True]["pull_request"]["branches"] == ["main", "release/**"]


# ----------------------------------------------------------------------------------------------- the install check the replay calls


@pytest.mark.parametrize("event, source, version, runs", [
    ("pull_request", "", "", True),                # the pull request of the ledger: the two steps run, as before
    ("pull_request", "index", "", True),
    ("pull_request", "", "79.93.0", False),        # the replay names the version: there is no ledger diff to read
    ("pull_request", "git", "", False),            # the wheel of a change
    ("push", "", "79.93.0", False),                # the publication
    ("workflow_dispatch", "", "", False),
])
def test_the_two_steps_of_the_ledger_pull_request_run_there_and_nowhere_else(event, source, version, runs):
    context = {"github.event_name": event, "inputs.source": source, "inputs.version": version}
    for name in ("the version this ledger pull request records", "wait for the index to serve this version"):
        condition = _step("install", name, "user-install.yml")["if"]
        assert bool(evaluate(condition, context)) is runs, (name, condition)


# ----------------------------------------------------------------------------------------------- the red cases


def _changed(old: str, new: str) -> str:
    text = _text("publish.yml")
    assert text.count(old) == 1, f"the anchor of this red case is not in publish.yml exactly once: {old!r}"
    return text.replace(old, new)


def _found(publish: str) -> list[str]:
    return road_problems(publish, _text("user-install.yml"))


def test_a_check_added_to_the_upload_alone_is_red():
    anchor = "      - name: gate, upload, record\n"
    found = _found(_changed(anchor, "      - name: a new check\n        run: python scripts/new_check.py\n" + anchor))
    assert found == ["step 'a new check' of job 'upload' runs only on the day of the publication: run it in the dry run too"]


@pytest.mark.parametrize("job, listed, before", [
    ("upload", "gate, upload, record", "      - name: gate, upload, record\n"),                                    # listed: real road
    ("rehearse", "what a dry run cannot try", "      - name: what a dry run cannot try\n"),                        # listed: dry run alone
    ("gate", "version gate", "      - name: version gate\n"),                                                     # listed: release pull request
])
def test_a_step_that_borrows_a_listed_name_is_red(job, listed, before):
    found = _found(_changed(before, f"      - name: {listed}\n        run: python scripts/new_check.py\n" + before))
    assert f"2 steps of job {job!r} are named {listed!r}: a list names one step, and the other would pass under it" in found, found


def test_a_new_job_that_only_the_publication_runs_is_red():
    found = _found(_changed("\n  upload:\n", "\n  last-look:\n    needs: [already-published, gate]\n    if: ${{ !inputs.dry_run }}\n"
                            "    runs-on: ubuntu-latest\n    steps:\n      - name: one more look\n        run: python scripts/new_check.py\n"
                            "\n  upload:\n"))
    assert "step 'one more look' of job 'last-look' runs only on the day of the publication: run it in the dry run too" in found, found


def test_a_job_that_a_replay_forgets_is_red():
    found = _found(_changed("\n  upload:\n", "\n  last-look:\n    needs: [already-published, gate]\n"
                            "    if: needs.already-published.outputs.present != 'yes'\n    runs-on: ubuntu-latest\n    steps:\n"
                            "      - name: one more look\n        run: python scripts/new_check.py\n\n  upload:\n"))
    assert any(f.startswith("what a replay does not reach changed") and "one more look" in f for f in found), found


_PENDING = "      - if: steps.asked.outputs.asked == 'yes'\n        name: no regression row is pending\n"


@pytest.mark.parametrize("changed, problem", [
    (_PENDING.replace("steps.asked.outputs.asked == 'yes'", "${{ !inputs.dry_run }}"), "runs only on the day of the publication"),
    (_PENDING + "        continue-on-error: true\n", "can fail unnoticed"),
    (_PENDING + "        env:\n          DRY: ${{ inputs.dry_run }}\n", "reads which road it is on"),
])
def test_a_check_that_is_weaker_in_the_dry_run_is_red(changed, problem):
    found = _found(_changed(_PENDING, changed))
    assert any(problem in f and "no regression row is pending" in f for f in found), found


def test_a_job_that_can_write_may_not_run_in_the_dry_run():
    found = _found(_changed("      attestations: read   # the signed verdict\n", "      attestations: read   # the signed verdict\n      id-token: write\n"))
    assert "job 'gate' can write, and it runs in the dry run" in found, found


def test_the_environment_of_the_upload_may_not_be_named_by_a_job_of_the_dry_run():
    anchor = "  on-index:\n    needs: [already-published, gate, upload]\n"
    found = _found(_changed(anchor, anchor + "    environment: pypi\n"))
    assert "job 'on-index' names an environment or passes secrets, and it runs in the dry run" in found, found


def test_a_caller_that_grants_less_than_the_called_file_declares_is_red():
    caller = _text("publish-dry-run.yml").replace("      id-token: write", "      id-token: none")
    assert any("startup_failure" in p for p in caller_problems(_text("publish.yml"), caller))


def test_a_caller_without_dry_run_is_red():
    caller = _text("publish-dry-run.yml").replace("dry_run: true", "dry_run: false")
    assert any("without `dry_run: true`" in p for p in caller_problems(_text("publish.yml"), caller))


# ----------------------------------------------------------------------------------------------- the engine in the dry run

_KEY_READ = "          private-key: ${{ secrets.ENGINE_READ_APP_KEY }}\n"
_SERIES_RUN = "        run: bash scripts/verify_series_run.sh\n"


@pytest.mark.parametrize("old, new", [
    (_KEY_READ, _KEY_READ + "          another: ${{ secrets.ANOTHER_KEY }}\n"),
    (_SERIES_RUN, _SERIES_RUN + "      - name: another step\n        run: echo ${{ secrets.ENGINE_READ_APP_KEY }}\n"),
    ("        name: the key of the engine\n        if: steps.asked.outputs.asked == 'yes' && (%s)\n" % _trusted(),
     "        name: the key of the engine\n        if: steps.asked.outputs.asked == 'yes'\n"),
], ids=["a second secret", "the key in a second step", "no condition of trusted code"])
def test_the_dry_run_reads_one_secret_in_one_step_under_the_condition(old, new):
    assert "job 'gate' reads a secret, and it runs in the dry run" in _found(_changed(old, new))


def test_a_second_secret_a_caller_may_hand_over_is_red():
    anchor = "      ENGINE_READ_APP_KEY:\n        required: false\n"
    found = _found(_changed(anchor, anchor + "      ANOTHER_KEY:\n        required: false\n"))
    assert "publish.yml lets a caller hand it ['ANOTHER_KEY']: only ENGINE_READ_APP_KEY" in found, found


@pytest.mark.parametrize("secrets", [
    "inherit",
    {"ENGINE_READ_APP_KEY": "${{ secrets.ENGINE_READ_APP_KEY }}"},
    {**_passed_to_the_dry_run(), "ANOTHER_KEY": "${{ secrets.ANOTHER_KEY }}"},
    None,
], ids=["inherit", "no condition of trusted code", "a second secret", "the engine is not walked"])
def test_a_caller_that_passes_anything_but_the_one_key_under_the_condition_is_red(secrets):
    caller = yaml.safe_load(_text("publish-dry-run.yml"))
    caller["on"] = caller.pop(True)
    if secrets is None:
        del caller["jobs"]["dry-run"]["secrets"]
    else:
        caller["jobs"]["dry-run"]["secrets"] = secrets
    found = caller_problems(_text("publish.yml"), yaml.safe_dump(caller).replace("'on':", "on:"))
    assert any("that one alone" in p for p in found), found


@pytest.mark.parametrize("replay", [False, True])
def test_a_pull_request_from_a_fork_skips_the_engine_and_a_step_says_so(tmp_path, replay):
    jobs = _jobs()

    def steps_of(head: str) -> set:
        world = _world("pull_request", dry_run=True, replay=replay, present="yes" if replay else "no", head=head)
        return {_key3(job, s) for job, steps in walk(jobs, world).items() for s in steps}

    own, forked = steps_of("oss-invisible/core"), steps_of("somebody/core")
    judge = REPORT if replay else DEFECTS
    assert own - forked == {("gate", KEY_STEP, ""), ("gate", "actions/checkout", "series"), ("gate", judge, "")}
    assert forked - own == {("gate", FORK_STEP, "")}
    [said] = [s for s in jobs["gate"]["steps"] if s.get("name") == FORK_STEP]
    summary = tmp_path / "summary.md"
    ran = _run(tmp_path, said["run"], tmp_path, GITHUB_STEP_SUMMARY=summary.as_posix())
    assert ran.returncode == 0 and "::warning::NOT A WHOLE DRY RUN" in ran.stdout, ran.stdout + ran.stderr
    assert "NOT A WHOLE DRY RUN" in summary.read_text(encoding="utf-8")
    whole = yaml.safe_load(_text("publish-dry-run.yml"))["jobs"]["whole-road"]
    passed = _passed_to_the_dry_run()[KEY]
    for head, trusted in (("oss-invisible/core", True), ("somebody/core", False)):
        context = {**_world("pull_request", head=head), f"secrets.{KEY}": "the key"}
        assert bool(evaluate(whole["if"], context)) is trusted and whole["needs"] == "dry-run"
        assert evaluate(passed, context) == ("the key" if trusted else "")


@pytest.mark.parametrize("released, in_the_change, moved, dry_run, replay, repository", [
    ("firefox-79", "firefox-79", False, "true", "true", PUBLIC),     # the replay of a release proved before the series moved
    ("firefox-79", "firefox-80", False, "true", "true", PUBLIC),     # the seal of the tag decides, not the seal of the change
    ("firefox-80", "firefox-79", False, "true", "true", ENGINE),     # a seal altered by the change asks the public repository nothing
    ("firefox-80", "firefox-80", False, "true", "true", ENGINE),     # a replay of a release proved in the engine's repository
    ("firefox-79", "firefox-79", False, "", "", ENGINE),             # a publication, whatever its seal says
    ("firefox-79", "firefox-79", False, "", "true", ENGINE),
    ("firefox-79", "firefox-79", False, "true", "false", ENGINE),
    ("firefox-79", "firefox-79", True, "true", "true", ENGINE),      # the run does not stand on the published tag
])
def test_the_repository_of_the_series_run_is_read_off_the_published_tag(tmp_path, released, in_the_change, moved, dry_run, replay, repository):
    repo, git = _repo(tmp_path)
    seal = repo / "src" / "invisible_core" / "seal.json"
    seal.parent.mkdir(parents=True)
    (repo / "scripts").mkdir()
    shutil.copy(_REPO / "scripts" / "verify_series_run.sh", repo / "scripts" / "verify_series_run.sh")
    seal.write_text('{"schema":2,"tag":"%s"}' % released, encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "released")
    git("tag", "v99.1.0")
    if moved:
        git("commit", "-q", "--allow-empty", "-m", "a change")
    seal.write_text('{"schema":2,"tag":"%s"}' % in_the_change, encoding="utf-8")
    stubs = ('interpreter() { if [ "$2" = read-series-run ]; then echo 7; else echo judged; fi; }\n'
             'gh() { echo "asked $2 with $GH_TOKEN" >&2; return 1; }\n')
    ran = _run(tmp_path, "bash scripts/verify_series_run.sh", repo, stubs=stubs, PYTHON="interpreter", RUNNER_TEMP=tmp_path.as_posix(),
               SERIES_RUN_ALWAYS_JUDGED="true", DRY_RUN=dry_run, REPLAY=replay, GH_TOKEN="engine-token", GITHUB_TOKEN="public-token")
    token = "public-token" if repository == PUBLIC else "engine-token"
    assert ran.returncode != 0 and f"asked repos/{repository}/actions/runs/7 with {token}" in ran.stderr, ran.stdout + ran.stderr


@pytest.mark.parametrize("road", [*PUBLICATIONS, *DRY_RUNS])
def test_only_a_replay_in_a_dry_run_tells_the_series_run_it_is_one(road):
    env = _step("gate", SERIES_STEP)["env"]
    context = {**PUBLICATIONS, **DRY_RUNS}[road]
    both = all(str(evaluate(env[name], context)).lower() == "true" for name in ("DRY_RUN", "REPLAY"))
    assert both is road.startswith("a replay"), env


@pytest.mark.parametrize("expression, context, value", [
    ("${{ !inputs.a && needs.x.outputs.y != 'yes' }}", {"inputs.a": "", "needs.x.outputs.y": "no"}, True),
    ("inputs.a && inputs.b", {"inputs.a": "", "inputs.b": True}, ""),
    ("inputs.a && inputs.b", {"inputs.a": True, "inputs.b": False}, False),
    ("(github.event_name == 'push' || inputs.r == 'pypi')", {"github.event_name": "pull_request", "inputs.r": "pypi"}, True),
    ("!cancelled() && (inputs.a || inputs.b)", {"inputs.a": False, "inputs.b": ""}, ""),
])
def test_the_reader_of_an_expression(expression, context, value):
    assert evaluate(expression, context) == value


# ----------------------------------------------------------------------------------------------- the scripts of the steps, run


def _bash():
    if os.name == "nt":  # never the bash.exe of the Windows subsystem for Linux that sits in System32: the one of Git for Windows is on every runner
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432"), "C:/Program Files"):
            candidate = pathlib.Path(base or "C:/Program Files") / "Git" / "bin" / "bash.exe"
            if candidate.is_file():
                return str(candidate)
    found = shutil.which("bash")
    assert found, "no bash on this machine, and every runner of the rounds has one"
    return found


def _run(tmp_path: pathlib.Path, script: str, cwd: pathlib.Path, stubs: str = "", **env: str) -> subprocess.CompletedProcess:
    (tmp_path / "step.sh").write_text(script, encoding="utf-8", newline="\n")
    (tmp_path / "stub.sh").write_text(stubs, encoding="utf-8", newline="\n")
    given = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
    given.update(env, BASH_ENV=(tmp_path / "stub.sh").as_posix())
    return subprocess.run([_bash(), "--noprofile", "--norc", "-eo", "pipefail", (tmp_path / "step.sh").as_posix()], cwd=cwd, env=given,
                          capture_output=True, text=True, timeout=60)


def _repo(tmp_path: pathlib.Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(*args: str) -> str:
        base = ["git", "-c", "user.name=test", "-c", "user.email=test@users.noreply.github.com", "-c", "commit.gpgsign=false",
                "-c", "tag.gpgsign=false", "-c", "core.hooksPath=no-hooks"]
        return subprocess.run(base + list(args), cwd=repo, env=env, capture_output=True, text=True, check=True, timeout=60).stdout.strip()

    git("init", "-q", "-b", "main")
    git("config", "core.autocrlf", "false")
    return repo, git


@pytest.mark.parametrize("replay, walked", [("", "main"), ("false", "main"), ("true", "v79.10.0")])
def test_a_replay_walks_the_last_release(tmp_path, replay, walked):
    repo, git = _repo(tmp_path)
    commits = {}
    # 79.10.0 is newer than 79.9.0: the order is the number's, not the alphabet's
    for name in ("v79.9.0", "v79.10.0", "main"):
        git("commit", "-q", "--allow-empty", "-m", name)
        commits[name] = git("rev-parse", "HEAD")
        if name != "main":
            git("tag", name)
    out = tmp_path / "out.txt"
    step = _step("already-published", "the commit that is released (a replay walks the last release again)")
    ran = _run(tmp_path, step["run"], repo, REPLAY=replay, GITHUB_OUTPUT=out.as_posix())
    assert ran.returncode == 0, ran.stderr
    assert out.read_text(encoding="utf-8").split() == [f"sha={commits[walked]}"]
    assert git("rev-parse", "HEAD") == commits[walked]


def test_a_replay_with_no_release_to_walk_is_red(tmp_path):
    repo, git = _repo(tmp_path)
    git("commit", "-q", "--allow-empty", "-m", "nothing was released")
    step = _step("already-published", "the commit that is released (a replay walks the last release again)")
    ran = _run(tmp_path, step["run"], repo, REPLAY="true", GITHUB_OUTPUT=(tmp_path / "out.txt").as_posix())
    assert ran.returncode != 0 and "there is no v* tag" in ran.stdout, ran.stdout + ran.stderr


@pytest.mark.parametrize("replay", ["", "false", "true"])
def test_in_a_replay_the_lock_and_the_scripts_are_those_of_the_change(tmp_path, replay):
    repo, git = _repo(tmp_path)

    def commit(files: dict[str, str], message: str) -> str:
        for name, content in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(content, encoding="utf-8", newline="\n")
        git("add", "-A")
        git("commit", "-q", "-m", message)
        return git("rev-parse", "HEAD")

    released = commit({"ci/py-lock/release.txt": "twine==1\n", "scripts/a.py": "released\n", "scripts/gone.py": "released\n",
                       ".github/actions/x/action.yml": "released\n", "src/x.py": "released\n"}, "released")
    (repo / "scripts" / "gone.py").unlink()
    changed = commit({"ci/py-lock/release.txt": "twine==2\n", "scripts/a.py": "changed\n", "scripts/new.py": "changed\n",
                      ".github/actions/x/action.yml": "changed\n", "src/x.py": "changed\n"}, "the change under test")
    git("checkout", "-q", "--detach", released)
    ran = _run(tmp_path, _step("gate", OVERLAY)["run"], repo, stubs='python() { echo "asked: $*"; }\n', REPLAY=replay, GITHUB_SHA=changed)
    assert ran.returncode == 0, ran.stderr
    assert git("rev-parse", "HEAD") == released, "the commit stays the released one: its tree is what the rounds are looked for"
    lock = (repo / "ci" / "py-lock" / "release.txt").read_text(encoding="utf-8")
    assert (repo / "src" / "x.py").read_text(encoding="utf-8") == "released\n"
    if replay != "true":
        assert ran.stdout == "" and lock == "twine==1\n" and (repo / "scripts" / "gone.py").exists()
        return
    assert lock == "twine==2\n", "a lock changed by the pull request is not what the replay installs"
    assert (repo / "scripts" / "a.py").read_text(encoding="utf-8") == "changed\n"
    assert (repo / ".github" / "actions" / "x" / "action.yml").read_text(encoding="utf-8") == "changed\n"
    assert not (repo / "scripts" / "gone.py").exists(), "a file the change removes is still run"
    assert f"asked: scripts/ci_git_network.py git fetch --quiet --no-tags origin {changed}" in ran.stdout
    assert f"From this change ({changed})" in ran.stdout and f"From the released commit ({released})" in ran.stdout
    taken, _, left = ran.stdout.partition("a replay does not read")
    for line in ("M\tci/py-lock/release.txt", "A\tscripts/new.py", "D\tscripts/gone.py"):
        assert line in taken, ran.stdout
    assert "src/x.py" not in taken and "src/x.py" in left, ran.stdout


@pytest.mark.parametrize("base, touched, named", [
    ("release/79.x", ("src/x.py", "ci/regressions.json", "ci/wrapper-proof.json"), ("ci/regressions.json", "ci/wrapper-proof.json", "src/x.py")),
    ("release/79.x", ("scripts/a.py",), ()),       # what the line got since the release is not this pull request's
    ("", ("scripts/a.py",), ("src/y.py",)),        # by hand there is no pull request: everything that differs from the released tree
])
def test_a_replay_says_which_touched_files_it_does_not_prove(tmp_path, base, touched, named):
    repo, git = _repo(tmp_path)

    def commit(files, message: str) -> str:
        for name in files:
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            with open(repo / name, "a", encoding="utf-8", newline="\n") as f:
                f.write(message + "\n")
        git("add", "-A")
        git("commit", "-q", "-m", message)
        return git("rev-parse", "HEAD")

    released = commit(("scripts/a.py", "ci/py-lock/release.txt", ".github/a.yml", "ci/regressions.json", "ci/wrapper-proof.json", "src/x.py"), "released")
    commit(("src/y.py",), "the line moved")
    changed = commit(touched, "the change")
    git("checkout", "-q", "--detach", released)
    ran = _run(tmp_path, _step("gate", OVERLAY)["run"], repo, stubs='python() { :; }\n', REPLAY="true", GITHUB_SHA=changed, GITHUB_BASE_REF=base)
    assert ran.returncode == 0, ran.stderr
    _, warned, left = ran.stdout.partition("a replay does not read")
    assert bool(warned) is bool(named), ran.stdout
    assert tuple(line for line in left.split("\n")[1:] if line) == named, ran.stdout


@pytest.mark.parametrize("head, sha, walked", [
    ("released", "released", True),
    ("record", "released", True),     # a ledger entry on top of the released commit is stripped, as the first job strips it
    ("change", "released", True),     # a replay: the last release
    ("change", "change", True),       # a pull request that asks for a release
    ("released", "change", False),
    ("change", "older", False),       # neither the commit of the run nor the last release
])
def test_every_job_ends_on_the_commit_the_first_job_named(tmp_path, head, sha, walked):
    repo, git = _repo(tmp_path)
    commits = {}
    for name, message in (("older", "older"), ("released", "released"), ("record", "record 79.93.0 as published"), ("change", "a change")):
        if name == "record":      # a record commit writes the ledger: it is known by that, not by its subject
            (repo / "PUBLISHED.json").write_text("{}", encoding="utf-8")
            git("add", "PUBLISHED.json")
        git("commit", "-q", "--allow-empty", "-m", message)
        commits[name] = git("rev-parse", "HEAD")
        if name in ("older", "released"):
            git("tag", {"older": "v79.9.0", "released": "v79.10.0"}[name])
    git("checkout", "-q", "--detach", commits[head])
    ran = _run(tmp_path, _step("gate", TREE)["run"], repo, SHA=commits[sha])
    assert (ran.returncode == 0) is walked, ran.stdout + ran.stderr
    if walked:
        assert git("rev-parse", "HEAD") == commits[sha]


COMMIT = "the commit that is released (a replay walks the last release again)"


def _on_top_of_the_release(repo: pathlib.Path, git, how: str) -> None:
    """What is on top of the released commit, when a later release is the newest tag: only stripping can get back."""
    def commit(files: dict, message: str) -> str:
        for name, body in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(body, encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", message)
        return git("rev-parse", "HEAD")

    record = {"PUBLISHED.json": "new", "src/invisible_core/_version.py": "new", "CHANGELOG.md": "new"}
    released = commit({"PUBLISHED.json": "old", "src/invisible_core/_version.py": "old", "CHANGELOG.md": "old"}, "released")
    git("checkout", "-q", "-b", "newer")
    commit({"a": "newer"}, "a newer release")
    git("tag", "v80.1.0")
    git("checkout", "-q", "--detach", released)
    if how == "merge":            # the pull request of ledger/<version> merged: same tree as the record, another commit
        recorded = commit(record, "record 79.93.0 as published")
        git("checkout", "-q", "--detach", released)
        git("merge", "-q", "--no-ff", recorded, "-m", "Merge pull request #1 from owner/ledger/79.93.0")
    elif how == "squash":
        commit(record, "record 79.93.0 as published (#1)")
    elif how == "direct":
        commit({"PUBLISHED.json": "new"}, "record 79.93.0 as published")
    elif how == "subject only":
        commit({"a": "a change"}, "record 79.93.0 as published")
    elif how == "a change with it":
        commit({**record, "a": "a change"}, "record 79.93.0 as published")
    elif how == "no ledger":
        commit({"CHANGELOG.md": "new"}, "record 79.93.0 as published")
    return released


@pytest.mark.parametrize("how, stripped", [
    ("direct", True), ("squash", True), ("merge", True), ("subject only", False), ("a change with it", False), ("no ledger", False),
])
def test_a_record_on_top_of_the_released_commit_is_known_by_what_it_changes(tmp_path, how, stripped):
    repo, git = _repo(tmp_path)
    released = _on_top_of_the_release(repo, git, how)
    head = git("rev-parse", "HEAD")
    output = tmp_path / "output"
    ran = _run(tmp_path, _step("already-published", COMMIT)["run"], repo, REPLAY="", GITHUB_EVENT_NAME="workflow_dispatch",
               GITHUB_OUTPUT=output.as_posix())
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert output.read_text().split() == [f"sha={released if stripped else head}"]
    git("checkout", "-q", "--detach", head)
    ran = _run(tmp_path, _step("gate", TREE)["run"], repo, SHA=released)
    assert (ran.returncode == 0) is stripped, ran.stdout + ran.stderr


def test_the_push_that_brings_a_record_is_judged_as_itself(tmp_path):
    """The merge of ledger/<version> into a line is a push: it must not publish the release again."""
    repo, git = _repo(tmp_path)
    _on_top_of_the_release(repo, git, "merge")
    head = git("rev-parse", "HEAD")
    output = tmp_path / "output"
    ran = _run(tmp_path, _step("already-published", COMMIT)["run"], repo, REPLAY="", GITHUB_EVENT_NAME="push",
               GITHUB_OUTPUT=output.as_posix())
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert output.read_text().split() == [f"sha={head}"]
    ran = _run(tmp_path, _step("gate", TREE)["run"], repo, SHA=head)
    assert ran.returncode == 0 and git("rev-parse", "HEAD") == head, ran.stdout + ran.stderr


def _refs_a_checkout_may_not_take(jobs: dict) -> list[str]:
    """Every checkout whose `ref` is computed while the run goes: from another job, a variable or the output of a step.
    A literal and the default branch are what is left. The one exception is the wrapper commit of ci/wrapper-proof.json,
    which lands in its own folder and is only read, never run."""
    bad = []
    for name, job in jobs.items():
        for step in job.get("steps", []):
            given = step.get("with") or {}
            if not str(step.get("uses", "")).startswith("actions/checkout@"):
                continue
            ref = str(given.get("ref", ""))
            if "${{" not in ref or re.sub(r"\s+", "", ref) == "${{github.event.repository.default_branch}}":
                continue
            if (given.get("repository"), given.get("path"), ref) == ("oss-invisible/playwright", "wrapper-proof", "${{ steps.proof.outputs.sha }}"):
                continue
            bad.append(f"{name}: {ref}")
    return bad


@pytest.mark.parametrize("given, refused", [
    ({}, False),
    ({"ref": "main"}, False),
    ({"ref": "${{ github.event.repository.default_branch }}"}, False),
    ({"ref": "${{ needs.already-published.outputs.sha }}"}, True),
    ({"ref": "${{ env.SHA }}"}, True),
    ({"ref": "${{ steps.commit.outputs.sha }}"}, True),
    ({"ref": "${{ inputs.ref }}"}, True),
    ({"repository": "oss-invisible/playwright", "path": "wrapper-proof", "ref": "${{ steps.proof.outputs.sha }}"}, False),
    ({"repository": "oss-invisible/playwright", "path": "series", "ref": "${{ steps.proof.outputs.sha }}"}, True),
    ({"path": "wrapper-proof", "ref": "${{ steps.proof.outputs.sha }}"}, True),
])
def test_a_ref_computed_while_the_run_goes_is_refused(given, refused):
    jobs = {"gate": {"steps": [{"uses": "actions/checkout@0", "with": given}]}}
    assert bool(_refs_a_checkout_may_not_take(jobs)) is refused


def test_no_checkout_takes_its_ref_from_another_job():
    assert _refs_a_checkout_may_not_take(_jobs()) == []
    moved = set()
    for name, job in _jobs().items():
        steps = job.get("steps", [])
        for index, step in enumerate(steps):
            given = step.get("with") or {}
            if not str(step.get("uses", "")).startswith("actions/checkout@") or "repository" in given:
                continue
            if index == 0 and name != "already-published":
                assert given.get("fetch-depth") == 0, f"job {name!r}: a replay moves to a tag, and a ledger entry is stripped"
                assert steps[1] == _step("gate", TREE), f"job {name!r}: it does not go to the commit the first job named"
                moved.add(name)
    assert moved == {"gate", "rehearse", "upload", "on-index", "release", "main-says-the-index"}


def test_the_runs_of_user_install_on_one_pull_request_are_in_their_own_queues():
    called = yaml.safe_load(_text("user-install.yml"))

    def queue(**inputs: str) -> str:
        """The group of the called workflow with its inputs filled in; what does not depend on them is left as written."""
        context = {"inputs.source": "", "inputs.version": "", **{f"inputs.{k}": v for k, v in inputs.items()}}
        return re.sub(r"\$\{\{ (inputs\.[^}]*) \}\}", lambda m: str(evaluate(m.group(1), context)), called["concurrency"]["group"])

    default = called[True]["workflow_call"]["inputs"]["source"]["default"]
    by_the_round = _jobs("ci.yml")["wrapper-job-needed"]["outputs"]["user-install-source"]
    # A pull request of PUBLISHED.json that also touches the road of a release: the run it starts by itself (no inputs at all),
    # the call of the dry run (the index, a version) and the call of ci.yml.
    queues = [queue(), queue(source=default, version="79.93.0"), queue(source=by_the_round)]
    assert len(set(queues)) == 3, queues
    # and the version alone tells two runs apart, whatever their source
    assert queue(source="index", version="79.93.0") != queue(source="index")


@pytest.mark.parametrize("base, ref, asked", [("", "release/79.x", "release/79.x"), ("release/79.x", "12/merge", "release/79.x")])
def test_the_question_of_the_release_is_asked_for_the_branch_it_goes_to(tmp_path, base, ref, asked):
    step = _step("gate", "does this commit ask for a release")
    out = tmp_path / "out.txt"
    script = step["run"].replace("${{ needs.already-published.outputs.sha }}", "abc")
    ran = _run(tmp_path, script, tmp_path, stubs='python() { echo "$*" >&2; echo "tag=v79.94.0"; }\n', PRESENT="no",
               GITHUB_BASE_REF=base, GITHUB_REF_NAME=ref, GITHUB_OUTPUT=out.as_posix())
    assert ran.returncode == 0, ran.stderr
    assert f"--branch {asked} --sha abc" in ran.stderr, ran.stderr
    assert out.read_text(encoding="utf-8").split() == ["asked=yes"]


def _series_run_check(tmp_path, scope: str, **env: str) -> subprocess.CompletedProcess:
    """scripts/verify_series_run.sh with an interpreter that answers the scope and stops at the first thing the check itself asks."""
    stubs = f'interpreter() {{ echo "asked $2" >&2; if [ "$2" = proof-scope ]; then echo {scope}; else exit 7; fi; }}\n'
    return _run(tmp_path, "bash scripts/verify_series_run.sh", _REPO, stubs=stubs, PYTHON="interpreter", RUNNER_TEMP=tmp_path.as_posix(), **env)


@pytest.mark.parametrize("scope, value, checked", [
    ("not-judged", None, False), ("judged", None, True),                       # as before the variable existed
    ("not-judged", "true", True), ("not-judged", "false", True), ("not-judged", "0", True), ("not-judged", "", True),
    ("not-judged", "not-judged", True), ("judged", "false", True),
])
def test_the_variable_can_only_tighten_the_check_of_the_series_run(tmp_path, monkeypatch, scope, value, checked):
    monkeypatch.delenv("SERIES_RUN_ALWAYS_JUDGED", raising=False)
    ran = _series_run_check(tmp_path, scope, **({} if value is None else {"SERIES_RUN_ALWAYS_JUDGED": value}))
    assert ("asked read-series-run" in ran.stderr) is checked, ran.stderr
    assert ran.returncode == (7 if checked else 0), ran.stdout + ran.stderr


def test_the_gate_of_publish_judges_the_series_run_on_every_road(tmp_path, monkeypatch):
    monkeypatch.delenv("SERIES_RUN_ALWAYS_JUDGED", raising=False)
    ran = _series_run_check(tmp_path, "not-judged", **{k: str(v) for k, v in _jobs()["gate"].get("env", {}).items()})
    assert "asked read-series-run" in ran.stderr, ran.stderr


_OPEN = "RED: 3 known defects are open, and no release is made while one is"


@pytest.mark.parametrize("road, code, said, passes", [
    ("the push of a release", 0, "", True),
    ("the push of a release", 1, _OPEN, False),
    (RELEASE_PULL_REQUEST, 1, _OPEN, False),
    ("a replay on a pull request", 0, "", True),
    ("a replay on a pull request", 1, _OPEN, True),
    ("a replay by hand", 1, _OPEN, True),
    ("a replay on a pull request", 1, "RED: the known defects cannot be read", False),
    ("a replay on a pull request", 1, "RED: tools/open-defects.json is wrong:", False),
    ("a replay on a pull request", 2, _OPEN, False),
])
def test_an_open_defect_stops_every_road_but_a_replay(tmp_path, road, code, said, passes):
    context = {**{**PUBLICATIONS, **DRY_RUNS}[road], "steps.asked.outputs.asked": "yes"}
    runs = [s for s in (_step("gate", DEFECTS), _step("gate", REPORT)) if evaluate(s["if"], context)]
    # one of the two judges, on every road, and which one is decided by the inputs of the workflow: no step can write them
    assert [label(s) for s in runs] == [REPORT if road.startswith("a replay") else DEFECTS]
    ran = _run(tmp_path, runs[0]["run"], tmp_path, stubs=f'python() {{ echo "{said}"; return {code}; }}\n', TAG="firefox-79")
    assert (ran.returncode == 0) is passes, ran.stdout + ran.stderr
    assert ("would be refused today" in ran.stdout) is (passes and code != 0), ran.stdout + ran.stderr


@pytest.mark.parametrize("narrower", ["!inputs.dry_run", "(inputs.dry_run && inputs.replay)"])
def test_the_known_defects_judged_on_fewer_roads_are_red(narrower):
    old = "steps.asked.outputs.asked == 'yes' && !(inputs.dry_run && inputs.replay)"
    found = _found(_changed(old, f"steps.asked.outputs.asked == 'yes' && {narrower}"))
    assert any(DEFECTS in f for f in found), found


@pytest.mark.parametrize("base, ref, tagged, decided, replay, asked", [
    ("", "main", False, "tag=v79.94.0", "true", False),              # by hand on main: main releases nothing
    ("main", "5/merge", False, "tag=v79.94.0", "true", False),
    ("release/79.x", "5/merge", True, "tag=v79.93.0", "true", False),  # the version is already tagged
    ("release/79.x", "5/merge", False, "tag=", "true", True),          # a change of the line that asks for no release
    ("release/79.x", "5/merge", False, "tag=v79.94.0", "false", True),
])
def test_the_plan_replays_unless_the_commit_asks_for_a_release(tmp_path, base, ref, tagged, decided, replay, asked):
    repo, git = _repo(tmp_path)
    (repo / "src" / "invisible_core").mkdir(parents=True)
    (repo / "src" / "invisible_core" / "_version.py").write_text('__version__ = "79.94.0"\n', encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "tree")
    if tagged:
        git("tag", "v79.94.0")
    out = tmp_path / "out.txt"
    real = pathlib.Path(sys.executable).as_posix()
    stubs = f'python() {{ if [ "$1" = -c ]; then "{real}" "$@"; else echo "$*" >&2; echo "{decided}"; fi; }}\n'
    ran = _run(tmp_path, _step("plan", "a new version, or the last one again", "publish-dry-run.yml")["run"], repo, stubs=stubs,
               GITHUB_BASE_REF=base, GITHUB_REF_NAME=ref, GITHUB_OUTPUT=out.as_posix())
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert out.read_text(encoding="utf-8").split() == [f"replay={replay}"]
    assert ("release_line.py decide" in ran.stderr) is asked, ran.stderr


def test_a_plan_that_cannot_ask_is_red(tmp_path):
    repo, git = _repo(tmp_path)
    (repo / "src" / "invisible_core").mkdir(parents=True)
    (repo / "src" / "invisible_core" / "_version.py").write_text('__version__ = "79.94.0"\n', encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "tree")
    real = pathlib.Path(sys.executable).as_posix()
    stubs = f'python() {{ if [ "$1" = -c ]; then "{real}" "$@"; else echo refused; return 1; fi; }}\n'
    ran = _run(tmp_path, _step("plan", "a new version, or the last one again", "publish-dry-run.yml")["run"], repo, stubs=stubs,
               GITHUB_BASE_REF="release/79.x", GITHUB_REF_NAME="5/merge", GITHUB_OUTPUT=(tmp_path / "out.txt").as_posix())
    assert ran.returncode != 0 and not (tmp_path / "out.txt").exists(), ran.stdout + ran.stderr

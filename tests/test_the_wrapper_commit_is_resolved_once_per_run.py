"""The wrapper commit a run of ci.yml tries is resolved ONCE per run, by `wrapper-job-needed`, and every leg checks out that commit.

The defect. Each of the eight legs of the two reusable workflows (`wrapper-on-this-core.yml`, six legs; `wrapper-unit-on-this-core.yml`, two) resolved the
wrapper branch by itself: a step ran `git ls-remote` (one call, 120 s) against the wrapper's repository. A leg of run 50389954989 fell on that call alone, a
red that no code of ours caused; and if the branch moved in the middle of a run, two legs could try two different commits of the wrapper.

The rule. The commit is a sha of 40 characters, resolved once, in the step `wrapper` of `wrapper-job-needed` (`wrapper-sha` of
scripts/wrapper_on_this_core.py), with the head of the wrapper's main next to it (the judge of the unit suite is read from it). The callers in ci.yml
hand both to the legs as the inputs `wrapper-sha` and `wrapper-main-sha`; a leg takes what it is handed (`leg-sha`), as it is, and never asks the
network for a branch. A release (a tag, a manual run) is the exception that proves it: wrapper-proof.yml has no `needs:`, so it hands nothing, and each
leg reads the commit from ci/wrapper-proof.json of its own checkout.

Held here, on the workflow files and on the script: (1) the structure, with each check run on a workflow that breaks it; (2) the resolution (one call
without a declaration, two with one; a sha that is not 40 lower-case hex, a missing branch, two lines, another ref, an answer that does not come are red);
(3) what a leg takes (never a fallback to a branch); (4) the commands as the workflow runs them.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
SCRIPT = ROOT / "scripts" / "wrapper_on_this_core.py"
E2E = "wrapper-on-this-core"
UNIT = "wrapper-unit-on-this-core"
LEGS = (E2E, UNIT)
FILES = {E2E: "wrapper-on-this-core.yml", UNIT: "wrapper-unit-on-this-core.yml"}
#: The inputs each reusable workflow declares.
INPUTS = {E2E: ("wrapper-sha",), UNIT: ("wrapper-sha", "wrapper-main-sha")}
WRAPPER = "oss-invisible/playwright"
BY_NAME = "fetch --no-tags --depth=1 origin main:refs/remotes/origin/main"
BY_SHA = 'fetch --no-tags --depth=1 origin "$MAIN:refs/remotes/origin/main"'
#: What no leg may contain: a call to the network, the old command, the new resolver, the body of the pull request.
FORBIDDEN_IN_A_LEG = ("ls-remote", "wrapper_on_this_core.py wrapper-ref", "wrapper_on_this_core.py wrapper-sha", "github.event.pull_request.body")
MAIN_SHA = "1" * 40
BRANCH_SHA = "2" * 40
PROOF_SHA = "3" * 40


# ----------------------------------------------------------------------------- the files

def _load(name: str) -> dict:
    spec = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    if True in spec and "on" not in spec:  # PyYAML reads the key `on` as True
        spec["on"] = spec.pop(True)
    return spec


def _specs() -> dict:
    return {"ci": _load("ci.yml"), "wrapper-proof": _load("wrapper-proof.yml"), E2E: _load(FILES[E2E]), UNIT: _load(FILES[UNIT])}


def _load_script():
    spec = importlib.util.spec_from_file_location("wrapper_on_this_core_under_test_resolved_once", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _flat(expr) -> str:
    return re.sub(r"\s+", "", str(expr))


def _bare(expr) -> str:
    """An expression without its `${{ }}` and whitespace."""
    return re.sub(r"^\$\{\{|\}\}$", "", _flat(expr))


def _jobs(spec: dict) -> dict:
    return spec.get("jobs") or {}


def _steps(job: dict) -> list:
    return job.get("steps") or []


def _leg(specs: dict, name: str) -> dict:
    return _jobs(specs[name]).get(name) or {}


def _inputs(spec: dict) -> dict:
    return (((spec.get("on") or {}).get("workflow_call")) or {}).get("inputs") or {}


def _run(step: dict) -> str:
    return str(step.get("run", ""))


def _needs(job: dict) -> list:
    needs = job.get("needs")
    return [needs] if isinstance(needs, str) else list(needs or [])


# ----------------------------------------------------------------------------- the checks of the structure

def legs_problems(specs: dict) -> list[str]:
    """(i) No leg chooses the wrapper commit: no network call, no resolver, no body of the pull request."""
    out = []
    for name in LEGS:
        text = str(_jobs(specs[name]))
        for needle in FORBIDDEN_IN_A_LEG:
            if needle in text:
                out.append(f"{FILES[name]}: a leg contains `{needle}`: the wrapper commit is resolved once by `wrapper-job-needed`; a leg never resolves a branch")
    return out


def inputs_problems(specs: dict) -> list[str]:
    """(ii) The inputs a leg takes are declared: strings, optional (a release hands none), empty by default."""
    out = []
    for name in LEGS:
        declared = _inputs(specs[name])
        for inp in INPUTS[name]:
            spec = declared.get(inp)
            if not isinstance(spec, dict):
                out.append(f"{FILES[name]}: does not declare the input `{inp}`")
                continue
            if spec.get("type") != "string":
                out.append(f"{FILES[name]}: the input `{inp}` is not `type: string`")
            if spec.get("required") is not False:
                out.append(f"{FILES[name]}: the input `{inp}` is required (or does not say it is not): a release hands none, `required: false`")
            if spec.get("default") != "":
                out.append(f"{FILES[name]}: the input `{inp}` has no `default: \"\"`")
    return out


def checkout_problems(specs: dict) -> list[str]:
    """(iii) One checkout of the wrapper per leg, at `steps.<id>.outputs.sha` of an earlier step that runs `leg-sha --input wrapper-sha` on the input."""
    out = []
    for name in LEGS:
        steps = _steps(_leg(specs, name))
        at = [i for i, s in enumerate(steps) if (s.get("with") or {}).get("repository") == WRAPPER]
        if len(at) != 1:
            out.append(f"{FILES[name]}: {len(at)} checkouts of {WRAPPER}, exactly one is expected")
            continue
        m = re.fullmatch(r"steps\.([\w-]+)\.outputs\.sha", _bare(steps[at[0]]["with"].get("ref", "")))
        if not m:
            out.append(f"{FILES[name]}: the checkout of the wrapper does not take its `ref` from `steps.<id>.outputs.sha`")
            continue
        chooser = [i for i, s in enumerate(steps) if s.get("id") == m.group(1)]
        if len(chooser) != 1 or chooser[0] >= at[0]:
            out.append(f"{FILES[name]}: the step `{m.group(1)}` the checkout reads is not a step before the checkout")
            continue
        step = steps[chooser[0]]
        given = re.search(r'wrapper_on_this_core\.py leg-sha --input wrapper-sha --given "\$(\w+)"', _run(step))
        env = step.get("env") or {}
        if not given:
            out.append(f"{FILES[name]}: the step `{m.group(1)}` does not run `leg-sha --input wrapper-sha --given \"$X\"`")
        elif _bare(env.get(given.group(1), "")) != "inputs.wrapper-sha":
            out.append(f"{FILES[name]}: `--given \"${given.group(1)}\"` is not bound to `inputs.wrapper-sha`")
        if '--event "$EVENT"' not in _run(step) or '--ref-type "$REF_TYPE"' not in _run(step):
            out.append(f"{FILES[name]}: the `leg-sha` step is not told the --event and the --ref-type of the run")
        elif _bare(env.get("EVENT", "")) != "github.event_name" or _bare(env.get("REF_TYPE", "")) != "github.ref_type":
            out.append(f"{FILES[name]}: EVENT and REF_TYPE of the `leg-sha` step are not github.event_name and github.ref_type")
    return out


def judge_problems(specs: dict) -> list[str]:
    """(iv) The unit leg's judge: main fetched by name only on a release, at the commit the caller handed everywhere else."""
    steps = _steps(_leg(specs, UNIT))
    found = [s for s in steps if "JUDGE_REF=" in _run(s) and "previous-release" in _run(s)]
    if len(found) != 1:
        return [f"{FILES[UNIT]}: no single step writes JUDGE_REF"]
    step = found[0]
    parts = re.split(r"^[ \t]*else[ \t]*$", _run(step), maxsplit=1, flags=re.MULTILINE)
    if len(parts) != 2:
        return [f"{FILES[UNIT]}: the step that writes JUDGE_REF has no `else`: a release and every other event are not told apart"]
    opening, elsewhere = parts
    cut = opening.find("if [")
    if cut < 0:
        return [f"{FILES[UNIT]}: the step that writes JUDGE_REF does not test the event"]
    before, release = opening[:cut], opening[cut:]
    out = []
    if "origin main:" in before:
        out.append(f"{FILES[UNIT]}: main is fetched by name before the event is known, so for every event")
    if BY_NAME not in release:
        out.append(f"{FILES[UNIT]}: on a release main is not fetched by name (nothing before the legs can hand it)")
    if "wrapper-main-sha" in release:
        out.append(f"{FILES[UNIT]}: a release takes `wrapper-main-sha`, which nothing hands it")
    if "origin main:" in elsewhere:
        out.append(f"{FILES[UNIT]}: outside a release main is fetched by name")
    given = re.search(r'MAIN="\$\(python \.\./scripts/wrapper_on_this_core\.py leg-sha --input wrapper-main-sha --given "\$(\w+)"', elsewhere)
    if not given:
        out.append(f"{FILES[UNIT]}: outside a release MAIN is not `leg-sha --input wrapper-main-sha --given \"$X\"`")
    elif _bare((step.get("env") or {}).get(given.group(1), "")) != "inputs.wrapper-main-sha":
        out.append(f"{FILES[UNIT]}: `--given \"${given.group(1)}\"` is not bound to `inputs.wrapper-main-sha`")
    if '--event "$EVENT"' not in elsewhere or '--ref-type "$REF_TYPE"' not in elsewhere:
        out.append(f"{FILES[UNIT]}: outside a release the `leg-sha` of main is not told the --event and the --ref-type")
    if BY_SHA not in elsewhere:
        out.append(f"{FILES[UNIT]}: outside a release origin/main is not fetched at \"$MAIN\"")
    elif given and elsewhere.index("leg-sha") > elsewhere.index(BY_SHA):
        out.append(f"{FILES[UNIT]}: main is fetched before the commit is read from the input")
    return out


def resolver_problems(specs: dict) -> list[str]:
    """(v) `wrapper-job-needed` resolves the commit once, after `decide`, only where the job is needed, and outputs it."""
    job = _jobs(specs["ci"]).get("wrapper-job-needed") or {}
    steps = _steps(job)
    at = [i for i, s in enumerate(steps) if "wrapper_on_this_core.py wrapper-sha" in _run(s)]
    if len(at) != 1:
        return [f"ci.yml: `wrapper-job-needed` has {len(at)} steps that run `wrapper-sha`, exactly one is expected"]
    step = steps[at[0]]
    out = []
    if not step.get("id"):
        out.append("ci.yml: the step that runs `wrapper-sha` has no id")
    outputs = job.get("outputs") or {}
    for key, field in (("wrapper-sha", "sha"), ("wrapper-main-sha", "main_sha")):
        if _bare(outputs.get(key, "")) != f"steps.{step.get('id')}.outputs.{field}":
            out.append(f"ci.yml: the output `{key}` of `wrapper-job-needed` is not `steps.{step.get('id')}.outputs.{field}`")
    decide = [i for i, s in enumerate(steps) if s.get("id") == "decide"]
    if len(decide) != 1 or decide[0] > at[0]:
        out.append("ci.yml: the step that runs `wrapper-sha` does not come after `decide`")
    if _flat(step.get("if", "")) != "steps.decide.outputs.run=='true'":
        out.append("ci.yml: the step that runs `wrapper-sha` does not run exactly where `decide` says the job is needed (`if`)")
    run = _run(step)
    for flag in ("--event", "--ref-type", "--body-file"):
        if flag not in run:
            out.append(f"ci.yml: the step that runs `wrapper-sha` does not pass {flag}")
    if "${{" in run:
        out.append("ci.yml: the step that runs `wrapper-sha` interpolates an expression in its `run:` (the body of the pull request is untrusted)")
    body_vars = [k for k, v in (step.get("env") or {}).items() if "github.event.pull_request.body" in str(v)]
    if not body_vars or not any(f'"${k}"' in run for k in body_vars):
        out.append("ci.yml: the body of the pull request does not reach the `wrapper-sha` step through `env:`")
    if '"$EVENT" = "merge_group"' not in run:
        out.append("ci.yml: the `wrapper-sha` step does not give a merge group (which has no body) an empty file")
    return out


def callers_problems(specs: dict) -> list[str]:
    """(vi) Every call in ci.yml of a reusable workflow of this repository passes each input it declares, as an output of a job it needs."""
    by_file = {FILES[n]: specs[n] for n in LEGS}
    out, seen = [], set()
    for jname, job in _jobs(specs["ci"]).items():
        uses = str(job.get("uses", ""))
        if not uses.startswith("./.github/workflows/"):
            continue
        fname = uses.rsplit("/", 1)[1]
        seen.add(fname)
        declared = _inputs(by_file[fname] if fname in by_file else _load(fname))
        passed = job.get("with") or {}
        for inp in declared:
            value = passed.get(inp)
            m = re.fullmatch(r"needs\.([\w-]+)\.outputs\.[\w-]+", _bare(value)) if value is not None else None
            if not m:
                out.append(f"ci.yml: `{jname}` does not pass the input `{inp}` of {fname} as `needs.<job>.outputs.<x>`")
            elif m.group(1) not in _needs(job):
                out.append(f"ci.yml: `{jname}` reads `needs.{m.group(1)}` for `{inp}` but does not need `{m.group(1)}`")
        for inp in passed:
            if inp not in declared:
                out.append(f"ci.yml: `{jname}` passes `{inp}`, which {fname} does not declare")
    for name in LEGS:
        if FILES[name] not in seen:
            out.append(f"ci.yml: no job calls {FILES[name]}")
    return out


def proof_problems(specs: dict) -> list[str]:
    """(vii) A release hands the legs nothing: the jobs of wrapper-proof.yml that call them have no `with:` and no `needs:`."""
    out, seen = [], set()
    for jname, job in _jobs(specs["wrapper-proof"]).items():
        fname = str(job.get("uses", "")).rsplit("/", 1)[-1]
        if fname not in FILES.values():
            continue
        seen.add(fname)
        if "with" in job:
            out.append(f"wrapper-proof.yml: `{jname}` has a `with:`: a release hands nothing, each leg reads ci/wrapper-proof.json")
        if "needs" in job:
            out.append(f"wrapper-proof.yml: `{jname}` has a `needs:`: nothing may wait before the legs of a release")
    for fname in FILES.values():
        if fname not in seen:
            out.append(f"wrapper-proof.yml: no job calls {fname}")
    return out


CHECKS = (legs_problems, inputs_problems, checkout_problems, judge_problems, resolver_problems, callers_problems, proof_problems)


def all_problems(specs: dict) -> list[str]:
    return [p for check in CHECKS for p in check(specs)]


def test_no_leg_resolves_a_branch_and_every_checkout_takes_the_commit_handed_to_it():
    problems = all_problems(_specs())
    assert problems == [], "\n".join(problems)


# ----------------------------------------------------------------------------- each check, on a workflow that breaks it

def _step(job: dict, needle: str) -> dict:
    return next(s for s in _steps(job) if needle in _run(s))


def _caller(specs: dict, name: str) -> dict:
    return _jobs(specs["ci"])[name]


def _chooser(specs: dict, name: str) -> dict:
    return _step(_leg(specs, name), "leg-sha --input wrapper-sha")


def _judge_step(specs: dict) -> dict:
    return _step(_leg(specs, UNIT), "JUDGE_REF=")


def _resolver(specs: dict) -> dict:
    return _step(_jobs(specs["ci"])["wrapper-job-needed"], "wrapper_on_this_core.py wrapper-sha")


def _move_checkout_before_chooser(specs: dict) -> None:
    steps = _leg(specs, E2E)["steps"]
    chooser = next(i for i, s in enumerate(steps) if "leg-sha --input wrapper-sha" in _run(s))
    checkout = next(i for i, s in enumerate(steps) if (s.get("with") or {}).get("repository") == WRAPPER)
    steps[chooser], steps[checkout] = steps[checkout], steps[chooser]


def _second_checkout(specs: dict) -> None:
    steps = _leg(specs, UNIT)["steps"]
    steps.append(copy.deepcopy(next(s for s in steps if (s.get("with") or {}).get("repository") == WRAPPER)))


def _extra_input(specs: dict) -> None:
    specs[E2E]["on"]["workflow_call"]["inputs"]["wrapper-extra"] = {"type": "string", "required": False, "default": ""}


def _undeclared_input(specs: dict) -> None:
    _caller(specs, E2E)["with"]["wrapper-extra"] = "${{ needs.wrapper-job-needed.outputs.wrapper-sha }}"


def _swap_run(step: dict, old: str, new: str) -> None:
    assert old in step["run"], old
    step["run"] = step["run"].replace(old, new)


#: (the check, what breaks the workflow, the words the problem it reports must have)
BREAKS = (
    # (i) a leg that resolves a branch, by a network call, by the old or the new command, or reads the body
    (legs_problems, lambda s: _chooser(s, E2E).update(run="git ls-remote --heads https://x refs/heads/main\n" + _run(_chooser(s, E2E))), "ls-remote"),
    (legs_problems, lambda s: _chooser(s, UNIT)["env"].update(PR_BODY="${{ github.event.pull_request.body }}"), "pull_request.body"),
    (legs_problems, lambda s: _chooser(s, E2E).update(run="python scripts/wrapper_on_this_core.py wrapper-ref --event x"), "wrapper-ref"),
    (legs_problems, lambda s: _chooser(s, UNIT).update(run=_run(_chooser(s, UNIT)) + "\npython scripts/wrapper_on_this_core.py wrapper-sha --event x"), "wrapper-sha"),
    # (ii) the inputs
    (inputs_problems, lambda s: _inputs(s[E2E]).pop("wrapper-sha"), "does not declare the input `wrapper-sha`"),
    (inputs_problems, lambda s: _inputs(s[UNIT]).pop("wrapper-main-sha"), "does not declare the input `wrapper-main-sha`"),
    (inputs_problems, lambda s: _inputs(s[UNIT])["wrapper-sha"].update(required=True), "is required"),
    (inputs_problems, lambda s: _inputs(s[E2E])["wrapper-sha"].update(type="boolean"), "type: string"),
    # (iii) the checkout
    (checkout_problems, lambda s: next(x for x in _steps(_leg(s, E2E)) if (x.get("with") or {}).get("repository") == WRAPPER)["with"].update(ref="main"), "outputs.sha"),
    (checkout_problems, lambda s: _chooser(s, UNIT)["env"].update(GIVEN="${{ github.head_ref }}"), "inputs.wrapper-sha"),
    (checkout_problems, _move_checkout_before_chooser, "before the checkout"),
    (checkout_problems, _second_checkout, "2 checkouts"),
    (checkout_problems, lambda s: _swap_run(_chooser(s, E2E), '--given "$GIVEN"', '--given ""'), "leg-sha --input wrapper-sha"),
    (checkout_problems, lambda s: _swap_run(_chooser(s, E2E), '--ref-type "$REF_TYPE"', ""), "--ref-type"),
    # (iv) the judge of the unit leg
    (judge_problems, lambda s: _swap_run(_judge_step(s), BY_SHA, "fetch --no-tags --depth=1 origin main:refs/remotes/origin/main"), "main is fetched by name"),
    (judge_problems, lambda s: _swap_run(_judge_step(s), "git " + BY_NAME, "true"), "on a release main is not fetched by name"),
    (judge_problems, lambda s: _judge_step(s).update(run="git " + BY_NAME + "\n" + _run(_judge_step(s))), "before the event is known"),
    (judge_problems, lambda s: _judge_step(s)["env"].update(MAIN_GIVEN="${{ inputs.wrapper-sha }}"), "inputs.wrapper-main-sha"),
    (judge_problems, lambda s: _swap_run(_judge_step(s), "--input wrapper-main-sha", "--input wrapper-sha"), "MAIN is not"),
    # (v) the one step that resolves the commit
    (resolver_problems, lambda s: _jobs(s["ci"])["wrapper-job-needed"]["outputs"].pop("wrapper-main-sha"), "`wrapper-main-sha` of `wrapper-job-needed`"),
    (resolver_problems, lambda s: _jobs(s["ci"])["wrapper-job-needed"]["outputs"].update({"wrapper-sha": "${{ steps.decide.outputs.run }}"}), "`wrapper-sha` of `wrapper-job-needed`"),
    (resolver_problems, lambda s: _resolver(s).update({"if": "always()"}), "does not run exactly where"),
    (resolver_problems, lambda s: _resolver(s).pop("if"), "does not run exactly where"),
    (resolver_problems, lambda s: _swap_run(_resolver(s), ' --body-file "$RUNNER_TEMP/pr_body.txt"', ""), "--body-file"),
    (resolver_problems, lambda s: _resolver(s).update(run="echo '${{ github.event.pull_request.body }}' > body.txt\n" + _run(_resolver(s))), "interpolates"),
    (resolver_problems, lambda s: _resolver(s)["env"].pop("PR_BODY"), "through `env:`"),
    (resolver_problems, lambda s: _jobs(s["ci"])["wrapper-job-needed"].update(steps=[x for x in _steps(_jobs(s["ci"])["wrapper-job-needed"]) if x is not _resolver(s)]), "exactly one is expected"),
    # (vi) the callers
    (callers_problems, lambda s: _caller(s, UNIT).pop("with"), "does not pass the input `wrapper-sha`"),
    (callers_problems, lambda s: _caller(s, UNIT)["with"].pop("wrapper-main-sha"), "does not pass the input `wrapper-main-sha`"),
    (callers_problems, lambda s: _caller(s, E2E)["with"].update({"wrapper-sha": "main"}), "does not pass the input `wrapper-sha`"),
    (callers_problems, lambda s: _caller(s, E2E).update(needs=[]), "does not need `wrapper-job-needed`"),
    (callers_problems, _extra_input, "does not pass the input `wrapper-extra`"),
    (callers_problems, _undeclared_input, "does not declare"),
    # (vii) a release hands nothing
    (proof_problems, lambda s: _jobs(s["wrapper-proof"])[E2E].update({"with": {"wrapper-sha": PROOF_SHA}}), "has a `with:`"),
    (proof_problems, lambda s: _jobs(s["wrapper-proof"])[UNIT].update(needs=["series-run"]), "has a `needs:`"),
)


def test_each_check_is_red_on_a_workflow_that_breaks_it():
    assert {check for check, _, _ in BREAKS} == set(CHECKS), "a check that no broken workflow has ever turned red"
    for check, mutate, words in BREAKS:
        specs = _specs()
        assert check(specs) == [], f"{check.__name__} is red on the workflow as it is: {check(specs)}"
        mutate(specs)
        found = check(specs)
        assert found, f"{check.__name__} did not see the break that says {words!r}"
        assert any(words in p for p in found), f"{check.__name__}: {words!r} is in none of {found}"


# ----------------------------------------------------------------------------- the resolution

def _ls(heads, calls, everything=False):
    """A stand-in for `git ls-remote --heads <wrapper> refs/heads/<branch>`, counting the calls. ``everything``: answers every row, as a
    repository that gives rows of other refs would."""
    def ls_remote(branch):
        calls.append(branch)
        return "".join(f"{sha}\trefs/heads/{ref}\n" for ref, sha in heads if everything or ref == branch)
    return ls_remote


@pytest.mark.parametrize("event, ref_type", [("pull_request", "branch"), ("push", "branch"), ("merge_group", "branch"), ("schedule", None)])
def test_the_resolution_gives_forty_hex_characters_and_refuses_the_rest(event, ref_type):
    mod = _load_script()
    # no declaration: the head of main for both, one question to the network
    calls = []
    branch, sha, main_sha, why = mod.resolve_wrapper_shas(event, "Fixes it.\n", _ls([("main", MAIN_SHA)], calls), ref_type)
    assert (branch, sha, main_sha) == ("main", MAIN_SHA, MAIN_SHA) and why
    assert calls == ["main"]
    # the declaration is read on a pull request only; on any other event it is not, and the answer is still one call
    if event == "pull_request":
        calls = []
        heads = [("main", MAIN_SHA), ("feat/x", BRANCH_SHA)]
        branch, sha, main_sha, why = mod.resolve_wrapper_shas(event, "Text\n\nwrapper-ref: feat/x\n", _ls(heads, calls), ref_type)
        assert (branch, sha, main_sha) == ("feat/x", BRANCH_SHA, MAIN_SHA) and "feat/x" in why
        assert sorted(calls) == ["feat/x", "main"], calls
        calls = []
        branch, sha, main_sha, _ = mod.resolve_wrapper_shas(event, "wrapper-ref: main\n", _ls(heads, calls), ref_type)
        assert (branch, sha, main_sha) == ("main", MAIN_SHA, MAIN_SHA) and calls == ["main"], calls
    else:
        calls = []
        branch, sha, _, _ = mod.resolve_wrapper_shas(event, "wrapper-ref: feat/x\n", _ls([("main", MAIN_SHA), ("feat/x", BRANCH_SHA)], calls), ref_type)
        assert (branch, sha) == ("main", MAIN_SHA) and calls == ["main"], calls


@pytest.mark.parametrize("name, heads", [
    ("an empty answer", []),
    ("a short sha", [("main", "1" * 39)]),
    ("a sha one character too long", [("main", "1" * 41)]),
    ("an upper-case sha", [("main", "A" * 40)]),
    ("a sha that is not hexadecimal", [("main", "g" * 40)]),
    ("no sha", [("main", "")]),
    ("two lines for the branch", [("main", MAIN_SHA), ("main", BRANCH_SHA)]),
    ("a ref that only starts like it", [("main-old", MAIN_SHA)]),
    ("a ref that only ends like it", [("x/main", MAIN_SHA)]),
    ("a ref of a branch inside it", [("main/x", MAIN_SHA)]),
])
def test_a_wrong_answer_for_main_is_red(name, heads):
    mod = _load_script()
    with pytest.raises(mod.WrapperRefError):
        mod.resolve_wrapper_shas("push", None, _ls(heads, [], everything=True), "branch")


def test_a_wrong_answer_for_the_declared_branch_is_red():
    mod = _load_script()
    body = "wrapper-ref: feat/x\n"
    for heads in ([("main", MAIN_SHA), ("feat/x", "2" * 39)],              # the branch's sha is short
                  [("main", MAIN_SHA), ("feat/x", BRANCH_SHA), ("feat/x", MAIN_SHA)],   # two lines for it
                  [("main", MAIN_SHA)],                                   # it does not exist
                  [("main", MAIN_SHA), ("feat/x/y", BRANCH_SHA)],         # another ref only
                  [("main", "bad"), ("feat/x", BRANCH_SHA)]):             # main's answer is wrong, the branch's is right
        with pytest.raises(mod.WrapperRefError):
            mod.resolve_wrapper_shas("pull_request", body, _ls(heads, [], everything=True), "branch")


@pytest.mark.parametrize("event, ref_type", [("push", "tag"), ("workflow_dispatch", "branch"), ("workflow_dispatch", None)])
def test_a_release_resolves_nothing(event, ref_type):
    mod = _load_script()
    calls = []
    with pytest.raises(mod.WrapperRefError, match="ci/wrapper-proof.json"):
        mod.resolve_wrapper_shas(event, "wrapper-ref: feat/x\n", _ls([("main", MAIN_SHA)], calls), ref_type)
    assert calls == [], "a release asked the network"


def test_a_question_that_fails_is_not_answered_with_main():
    mod = _load_script()

    def down(branch):
        raise RuntimeError(f"cannot ask for {branch}")

    with pytest.raises(RuntimeError, match="cannot ask for main"):
        mod.resolve_wrapper_shas("push", None, down, "branch")
    with pytest.raises(RuntimeError, match="cannot ask for feat/x"):
        mod.resolve_wrapper_shas("pull_request", "wrapper-ref: feat/x\n", down, "branch")

    def refused(branch):
        raise mod.WrapperRefError("the answer was refused")

    with pytest.raises(mod.WrapperRefError, match="refused"):
        mod.resolve_wrapper_shas("merge_group", None, refused, "branch")


def _calls(mod, monkeypatch, answers):
    """`subprocess.run` of the script replaced by ``answers``, one per call: "timeout" (the call does not answer), an int (the exit code,
    no output) or a str (exit 0 with that output). Returns the list of the commands asked, and is red on a call beyond ``answers``."""
    asked = []

    def run(cmd, **kwargs):
        asked.append(cmd)
        assert len(asked) <= len(answers), f"call {len(asked)} was not expected: {cmd}"
        answer = answers[len(asked) - 1]
        assert kwargs.get("timeout") == mod.LS_REMOTE_TIMEOUT_SECONDS, "a call is not bounded by LS_REMOTE_TIMEOUT_SECONDS"
        if answer == "timeout":
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        if isinstance(answer, int):
            return subprocess.CompletedProcess(cmd, answer, stdout="", stderr="fatal: unable to access")
        return subprocess.CompletedProcess(cmd, 0, stdout=answer, stderr="")

    monkeypatch.setattr(mod.subprocess, "run", run)
    return asked


MAIN_ROW = f"{MAIN_SHA}\trefs/heads/main\n"


@pytest.mark.parametrize("first", ["timeout", 128])
def test_a_call_that_does_not_answer_is_asked_again_and_its_answer_is_the_commit(monkeypatch, first):
    mod = _load_script()
    asked = _calls(mod, monkeypatch, [first, MAIN_ROW])
    assert mod.resolve_wrapper_shas("push", None, ref_type="branch")[1:3] == (MAIN_SHA, MAIN_SHA)
    assert asked == [["git", "ls-remote", "--heads", mod.WRAPPER_REPO_URL, "refs/heads/main"]] * 2


def test_an_empty_answer_is_an_answer_and_is_not_asked_again(monkeypatch):
    mod = _load_script()
    asked = _calls(mod, monkeypatch, [""])
    with pytest.raises(mod.WrapperRefError, match="does not exist"):
        mod.resolve_wrapper_shas("push", None, ref_type="branch")
    assert len(asked) == 1


@pytest.mark.parametrize("answers", [["timeout"] * 3, [128] * 3, ["timeout", 128, "timeout"]])
def test_three_calls_that_do_not_answer_are_a_declared_red(monkeypatch, capsys, tmp_path, answers):
    mod = _load_script()
    asked = _calls(mod, monkeypatch, answers)
    with pytest.raises(mod.WrapperRefError, match="blocked") as seen:
        mod.resolve_wrapper_shas("push", None, ref_type="branch")
    text = str(seen.value)
    assert len(asked) == mod.LS_REMOTE_ATTEMPTS == 3
    assert f"{mod.LS_REMOTE_ATTEMPTS} attempts" in text and f"{mod.LS_REMOTE_TIMEOUT_SECONDS} s" in text, text
    assert ("did not answer" in text) == ("timeout" in answers) and ("exit 128" in text) == (128 in answers), text
    # through the command: exit 1 with the reason, not a traceback, and nothing written for a leg to read
    asked = _calls(mod, monkeypatch, answers)
    out = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    assert mod.main(["wrapper-sha", "--event", "push", "--ref-type", "branch"]) == 1
    err = capsys.readouterr().err
    assert "blocked" in err and "Traceback" not in err and len(asked) == 3
    assert not out.exists()
    assert "**RED**" in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_the_worst_case_of_the_resolution_ends_before_the_job_that_runs_it():
    """Three branches (the twin, the wrapper line and main; a declared branch replaces the twin and the line), every attempt without an answer:
    the declared red comes before `wrapper-job-needed` hits its own limit, which would end the job with no reason. A minute is left for the
    steps before the resolution."""
    mod = _load_script()
    limit = _jobs(_load("ci.yml"))["wrapper-job-needed"]["timeout-minutes"] * 60
    assert 3 * mod.LS_REMOTE_ATTEMPTS * mod.LS_REMOTE_TIMEOUT_SECONDS + 60 <= limit, (mod.LS_REMOTE_ATTEMPTS, mod.LS_REMOTE_TIMEOUT_SECONDS, limit)


# ----------------------------------------------------------------------------- what a leg takes

NOT_A_RELEASE = [("pull_request", "branch"), ("push", "branch"), ("merge_group", "branch"), ("schedule", None)]
RELEASES = [("push", "tag"), ("workflow_dispatch", "branch"), ("workflow_dispatch", None)]
INPUT_NAMES = ["wrapper-sha", "wrapper-main-sha"]


def _proof(tmp_path: Path, wrapper_commit=PROOF_SHA) -> Path:
    path = tmp_path / "wrapper-proof.json"
    path.write_text(json.dumps({"wrapper_commit": wrapper_commit, "series_run": 1}), encoding="utf-8")
    return path


@pytest.mark.parametrize("name", INPUT_NAMES)
@pytest.mark.parametrize("event, ref_type", NOT_A_RELEASE)
def test_a_leg_outside_a_release_without_its_input_is_red_and_never_falls_back(tmp_path, name, event, ref_type):
    mod = _load_script()
    proof = _proof(tmp_path)
    for given in (None, "", "main", "feat/x", MAIN_SHA[:39], MAIN_SHA + "1", "A" * 40, "g" * 40, " " + MAIN_SHA, MAIN_SHA + "\n"):
        with pytest.raises(mod.WrapperRefError) as seen:
            mod.leg_sha(name, event, ref_type, given, proof_file=proof)
        text = str(seen.value)
        assert name in text and "wrapper-job-needed" in text and "never resolves a branch" in text and "with:" in text, (
            f"the error does not say where, what, how to correct it and the rule: {text}")
    assert mod.leg_sha(name, event, ref_type, MAIN_SHA, proof_file=proof)[0] == MAIN_SHA
    assert mod.leg_sha(name, event, ref_type, BRANCH_SHA)[0] == BRANCH_SHA, "the proof file is read outside a release"


@pytest.mark.parametrize("event, ref_type", RELEASES)
def test_a_leg_of_a_release_reads_the_proof_file_and_takes_no_input(tmp_path, event, ref_type):
    mod = _load_script()
    assert mod.leg_sha("wrapper-sha", event, ref_type, "", proof_file=_proof(tmp_path))[0] == PROOF_SHA
    assert mod.leg_sha("wrapper-sha", event, ref_type, None, proof_file=_proof(tmp_path))[0] == PROOF_SHA
    for given in (MAIN_SHA, "main"):   # two sources: red, whatever the value
        with pytest.raises(mod.WrapperRefError, match="two sources"):
            mod.leg_sha("wrapper-sha", event, ref_type, given, proof_file=_proof(tmp_path))
    with pytest.raises(mod.WrapperRefError):
        mod.leg_sha("wrapper-sha", event, ref_type, "", proof_file=tmp_path / "missing.json")
    for bad in ("abc", "A" * 40, "main"):   # short, upper case (PROOF_SHA is all digits: its upper() is itself), a branch name
        with pytest.raises(mod.WrapperRefError):
            mod.leg_sha("wrapper-sha", event, ref_type, "", proof_file=_proof(tmp_path, bad))
    (tmp_path / "malformed.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(mod.WrapperRefError):
        mod.leg_sha("wrapper-sha", event, ref_type, "", proof_file=tmp_path / "malformed.json")
    # nothing hands a release the commit of main: the leg that needs it fetches it by name, and does not call this
    for given in ("", MAIN_SHA):
        with pytest.raises(mod.WrapperRefError, match="fetches main by name"):
            mod.leg_sha("wrapper-main-sha", event, ref_type, given, proof_file=_proof(tmp_path))


def test_a_leg_is_given_only_the_inputs_the_workflows_declare(tmp_path):
    mod = _load_script()
    with pytest.raises(mod.WrapperRefError, match="not an input"):
        mod.leg_sha("wrapper-ref", "push", "branch", MAIN_SHA)


# ----------------------------------------------------------------------------- the commands, as the workflows run them

def _heads(monkeypatch, mod, heads):
    calls = []
    monkeypatch.setattr(mod, "_ls_remote_heads", _ls(heads, calls))
    return calls


def test_the_wrapper_sha_command_writes_the_commit_the_branch_and_the_commit_of_main(tmp_path, monkeypatch, capsys):
    mod = _load_script()
    calls = _heads(monkeypatch, mod, [("main", MAIN_SHA), ("feat/x", BRANCH_SHA)])
    body = tmp_path / "body.txt"
    body.write_text("Text\r\nwrapper-ref: feat/x\r\n", encoding="utf-8")
    out, summary = tmp_path / "out.txt", tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert mod.main(["wrapper-sha", "--event", "pull_request", "--ref-type", "branch", "--body-file", str(body)]) == 0
    assert out.read_text(encoding="utf-8") == f"sha={BRANCH_SHA}\nmain_sha={MAIN_SHA}\nbranch=feat/x\n"
    shown = capsys.readouterr()
    assert shown.out.strip() == BRANCH_SHA and "feat/x" in shown.err
    text = summary.read_text(encoding="utf-8")
    assert BRANCH_SHA in text and MAIN_SHA in text and "feat/x" in text and "RED" not in text
    assert sorted(calls) == ["feat/x", "main"]


def test_the_wrapper_sha_command_without_a_declaration_asks_once(tmp_path, monkeypatch):
    mod = _load_script()
    calls = _heads(monkeypatch, mod, [("main", MAIN_SHA)])
    out = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")   # a merge group's body is an empty file
    assert mod.main(["wrapper-sha", "--event", "merge_group", "--ref-type", "branch", "--body-file", str(empty)]) == 0
    assert out.read_text(encoding="utf-8") == f"sha={MAIN_SHA}\nmain_sha={MAIN_SHA}\nbranch=main\n"
    assert calls == ["main"]


@pytest.mark.parametrize("event, ref_type, body, reason", [
    ("pull_request", "branch", "wrapper-ref: a b\n", "malformed"),
    ("pull_request", "branch", "wrapper-ref: gone/branch\n", "does not exist"),
    ("pull_request", "branch", "wrapper-ref: feat/x\nwrapper-ref: feat/y\n", "2 `wrapper-ref:` lines"),
    ("push", "tag", "", "ci/wrapper-proof.json"),
    ("workflow_dispatch", "branch", "", "ci/wrapper-proof.json"),
])
def test_the_wrapper_sha_command_in_error_is_exit_1_with_the_reason_and_no_line(tmp_path, monkeypatch, capsys, event, ref_type, body, reason):
    mod = _load_script()
    _heads(monkeypatch, mod, [("main", MAIN_SHA)])
    body_file = tmp_path / "body.txt"
    body_file.write_text(body, encoding="utf-8")
    out, summary = tmp_path / "out.txt", tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert mod.main(["wrapper-sha", "--event", event, "--ref-type", ref_type, "--body-file", str(body_file)]) == 1
    shown = capsys.readouterr()
    assert reason in shown.err and shown.out == ""
    assert not out.exists(), "a red resolution wrote an output a leg could read"
    assert "**RED**" in summary.read_text(encoding="utf-8")


def test_the_leg_sha_command_writes_the_commit_and_no_summary(tmp_path, monkeypatch, capsys):
    mod = _load_script()
    out, summary = tmp_path / "out.txt", tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    for name in INPUT_NAMES:
        assert mod.main(["leg-sha", "--input", name, "--given", MAIN_SHA, "--event", "pull_request", "--ref-type", "branch"]) == 0
        assert capsys.readouterr().out.strip() == MAIN_SHA
    assert out.read_text(encoding="utf-8") == f"sha={MAIN_SHA}\nsha={MAIN_SHA}\n"
    assert not summary.exists()
    # on a release, no input: the commit of the proof file
    out.unlink()
    assert mod.main(["leg-sha", "--input", "wrapper-sha", "--given", "", "--event", "push", "--ref-type", "tag", "--proof-file", str(_proof(tmp_path))]) == 0
    assert out.read_text(encoding="utf-8") == f"sha={PROOF_SHA}\n"


@pytest.mark.parametrize("argv", [
    ["--input", "wrapper-sha", "--given", "", "--event", "pull_request", "--ref-type", "branch"],
    ["--input", "wrapper-sha", "--given", "main", "--event", "push", "--ref-type", "branch"],
    ["--input", "wrapper-main-sha", "--given", "1" * 39, "--event", "merge_group", "--ref-type", "branch"],
    ["--input", "wrapper-main-sha", "--given", "", "--event", "push", "--ref-type", "tag"],
    ["--input", "wrapper-sha", "--given", "1" * 40, "--event", "workflow_dispatch", "--ref-type", "branch"],
])
def test_the_leg_sha_command_in_error_is_exit_1_with_the_reason_and_no_line(tmp_path, monkeypatch, capsys, argv):
    mod = _load_script()
    out = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert mod.main(["leg-sha", *argv, "--proof-file", str(_proof(tmp_path))]) == 1
    shown = capsys.readouterr()
    assert "never resolves a branch" in shown.err and shown.out == ""
    assert not out.exists(), "a red leg wrote an output the checkout could read"

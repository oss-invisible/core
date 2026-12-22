"""The e2e legs of the wrapper in a round of the core (`wrapper-on-this-core.yml`) run on the engine of the candidate that `ci/engine-candidate.json` names when the wrapper
of the round comes from a branch of a line, and on the published engine otherwise (wrapper main, a release).

Why: the legs ran on the engine the seal of the core names (published, firefox-76) with the wrapper line of the release: 52 refusals «Expected "<root>.road.exit.v6" to be
|boolean|» and 12 minutes of slow red per leg (round 50682437987). The decision of 20/12 is that the rounds of a branch run on the engine of the candidate, as the wrapper's own
rounds do (`ci/engine-candidate.json` of the wrapper, `scripts/ci_engine_candidate.py`). What is read here is the wiring (the files), the behaviour of the script is in
`tests/test_ci_engine_candidate.py`:

* the caller resolves the wrapper branch once (`wrapper-job-needed` output `wrapper-branch`) and hands it to the e2e legs (`wrapper-branch` input); the release path
  (`wrapper-proof.yml`) hands nothing and runs on the published engine;
* the leg asks `ci_engine_candidate.py resolve` which engine, and has the published step and the candidate step under that answer: no step takes the published engine without
  the answer (no silent return to the published engine);
* the candidate step downloads from the pointer, seals the browser with the tag of the candidate and sets FF and INVISIBLE_SEAL_FILE;
* the pointer of this tree is what `set` writes (the script reads it), and it goes with `ci/wrapper-line` as the script says: a line of the engine the seal names
  has no pointer, every other line has one that names it, and no line means no pointer.
"""
import importlib.util
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
RULE = "scripts/ci_engine_candidate.py and tests/test_ci_engine_candidate.py"


def _workflow(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _on(doc):
    return doc.get("on") if "on" in doc else doc.get(True)


def _leg_steps():
    return _workflow("wrapper-on-this-core.yml")["jobs"]["wrapper-on-this-core"]["steps"]


def _step(steps, **want):
    found = [s for s in steps if all(s.get(k) == v for k, v in want.items())]
    assert len(found) == 1, "one step with %r is expected in wrapper-on-this-core.yml, found %d (%s)" % (want, len(found), RULE)
    return found[0]


def test_the_caller_resolves_the_wrapper_branch_once_and_hands_it_to_the_e2e_legs():
    ci = _workflow("ci.yml")["jobs"]
    outputs = ci["wrapper-job-needed"]["outputs"]
    assert outputs.get("wrapper-branch") == "${{ steps.wrapper.outputs.branch }}", \
        "ci.yml: `wrapper-job-needed` must output `wrapper-branch` (the branch `wrapper-sha` is the head of); it says %r" % outputs.get("wrapper-branch")
    given = ci["wrapper-on-this-core"]["with"]
    assert given.get("wrapper-branch") == "${{ needs.wrapper-job-needed.outputs.wrapper-branch }}", \
        "ci.yml: the job `wrapper-on-this-core` must pass `wrapper-branch`; it passes %r" % given
    declared = _on(_workflow("wrapper-on-this-core.yml"))["workflow_call"]["inputs"]
    assert "wrapper-branch" in declared and declared["wrapper-branch"].get("required") is False and declared["wrapper-branch"].get("default") == ""


def test_a_release_hands_no_wrapper_branch_and_the_unit_leg_has_no_engine():
    proof = _workflow("wrapper-proof.yml")["jobs"]["wrapper-on-this-core"]
    assert "with" not in proof, "wrapper-proof.yml passes nothing to the legs of a release (the engine is the published one): it passes %r" % proof.get("with")
    unit = (WORKFLOWS / "wrapper-unit-on-this-core.yml").read_text(encoding="utf-8")
    assert "ci_engine_candidate" not in unit and "INVISIBLE_SEAL_FILE" not in unit, "the unit leg launches no browser: it takes no engine"


def test_the_leg_asks_which_engine_and_takes_the_published_one_only_under_the_answer():
    steps = _leg_steps()
    plan = _step(steps, id="engine_plan")
    run = plan["run"]
    for part in ("scripts/ci_engine_candidate.py resolve", '--wrapper-branch "$WRAPPER_BRANCH"', '--event "$EVENT"', '--ref-type "$REF_TYPE"', '--core-ref HEAD', ">> \"$GITHUB_OUTPUT\""):
        assert part in run, "the step that asks which engine lacks %r (%s)" % (part, RULE)
    assert plan["env"]["WRAPPER_BRANCH"] == "${{ inputs.wrapper-branch }}"
    published = [s for s in steps if "wrapper_on_this_core.py\" engine" in s.get("run", "") or "wrapper_on_this_core.py engine" in s.get("run", "")]
    assert len(published) == 1 and published[0].get("if") == "steps.engine_plan.outputs.mode == 'published'", \
        "the published engine is taken only when the answer is `published` (no silent fallback): %r" % [s.get("if") for s in published]


def test_the_candidate_step_downloads_from_the_pointer_seals_the_browser_and_sets_the_environment():
    steps = _leg_steps()
    candidate = _step(steps, name="the engine of the candidate the pointer names")
    assert candidate["if"] == "steps.engine_plan.outputs.mode == 'candidate'"
    run = candidate["run"]
    assert "scripts/ci_engine_candidate.py download --plan" in run and "engine-plan.json" in run
    assert 'python -m invisible_core seal --binary "$FF" --tag "$SEAL_TAG"' in run, "the browser is sealed with the tag of the candidate"
    assert 'echo "FF=$FF"' in run and 'echo "INVISIBLE_SEAL_FILE=$SEAL"' in run
    assert candidate["env"]["SEAL_TAG"] == "${{ steps.engine_plan.outputs.seal_tag }}"
    order = [s.get("id") or s.get("name") for s in steps]
    assert order.index("engine_plan") < order.index(candidate["name"]) < order.index("the GeoIP database (made by the wrapper, same bytes every run)"), \
        "the engine is made before the legs' tests run on it"


def test_a_leg_whose_engine_was_not_set_is_red():
    guard = _step(_leg_steps(), name="the engine of the round is one engine (FF is set)")
    assert '[ -n "$FF" ]' in guard["run"] and "exit 1" in guard["run"]


def test_the_pointer_of_this_tree_is_what_set_writes_and_comes_with_the_wrapper_line():
    spec = importlib.util.spec_from_file_location("ci_engine_candidate_of_this_tree", ROOT / "scripts" / "ci_engine_candidate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    pointer = ROOT / "ci" / "engine-candidate.json"
    wrapper_line = ROOT / "ci" / "wrapper-line"
    # which lines go without a pointer is the script's rule, asked here and not written again
    published = module._line_of_the_published_engine(wrapper_line, ROOT / "src" / "invisible_core" / "seal.json", "ci/wrapper-line")
    needs_pointer = wrapper_line.is_file() and published is None
    assert pointer.is_file() == needs_pointer, \
        "ci/engine-candidate.json is there for a line of another engine than the seal's, and only then: pointer %s, line %s, line of the published engine %r" % (
            pointer.is_file(), wrapper_line.is_file(), published)
    if pointer.is_file():
        data = module.read_pointer(pointer, "ci/engine-candidate.json")
        lines = [x.strip() for x in wrapper_line.read_text(encoding="utf-8").splitlines() if x.strip() and not x.strip().startswith("#")]
        assert lines == [data["line"]], "the pointer names the line %r, ci/wrapper-line names %r" % (data["line"], lines)


def test_the_proof_that_the_persona_file_reaches_the_pages_runs_after_a_red_of_the_step_before_it():
    """A red of another test of part 1 must not hide whether a change of the persona file reaches the pages: the step runs unless the run is cancelled (round 50716179433:
    the step was skipped behind a red of tests/test_context_locale_e2e.py and its four cases were never seen). It is a step of part 1 only, and the leg is red when either fails."""
    step = _step(_leg_steps(), name="a change of the persona file reaches the pages (the real engine)")
    condition = str(step.get("if", "")).replace("${{", "").replace("}}", "").strip()
    assert "!cancelled()" in condition and "matrix.part == 1" in condition, \
        "wrapper-on-this-core.yml: the persona step must say `if: ${{ !cancelled() && matrix.part == 1 }}` (it runs after a red of the step before it, on part 1 only); it says %r (%s)" % (step.get("if"), RULE)
    assert "continue-on-error" not in step, "wrapper-on-this-core.yml: the persona step is red when it fails (no continue-on-error)"


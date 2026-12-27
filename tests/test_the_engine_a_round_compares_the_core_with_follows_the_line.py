"""The engine the core is compared with where no seal pins one is the series line of `ci/engine-line`, and a round that does not run that comparison is red.

The defect. `tests/test_the_live_prefs_of_the_core_are_the_closed_list_of_the_engine.py` reads `juggler/PersonaLive.js` of an engine tree and SKIPS where it
has none, which is every job of `ci.yml` but one; the one that has a tree rebuilds the engine the SEAL pins, which predates the persona file. So the
comparison skipped everywhere and nobody saw it: a skip is not a pass. The step "the closed list of persona-file prefs the core sends is the engine's" of
`branding-is-retail` rebuilds the tree of the series at the ref `ci/engine-line` names and runs the test there, and is red when the test skips.

What is checked here, from files only: the line file holds exactly one ref and says when to change it, and the step reads it, rebuilds the tree with
`materialize`, gives the test that tree, and fails on a skip, on no test passed, on an empty or two-line file and on a ref that does not exist.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
LINE = ROOT / "ci" / "engine-line"
TEST = "tests/test_the_live_prefs_of_the_core_are_the_closed_list_of_the_engine.py"
JOB = "branding-is-retail"


def _refs(text: str):
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def _step():
    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    steps = [s for s in jobs[JOB]["steps"] if "ci/engine-line" in str(s.get("run", ""))]
    assert len(steps) == 1, "the job %s has %d steps that read ci/engine-line, not one" % (JOB, len(steps))
    return steps[0]["run"]


def test_the_line_file_holds_exactly_one_ref_and_says_when_to_change_it():
    text = LINE.read_text(encoding="utf-8")
    refs = _refs(text)
    assert len(refs) == 1, "ci/engine-line holds %r: exactly one line that is not a comment" % refs
    assert re.fullmatch(r"[A-Za-z0-9._/-]+", refs[0]) and not refs[0].startswith("-"), "%r is not a ref" % refs[0]
    assert text.startswith("#") and "Change this line when the engine line of the release changes" in text
    assert "\r" not in text


def test_the_step_rebuilds_the_tree_of_the_ref_and_gives_it_to_the_test():
    run = _step()
    assert "oss-invisible/engine" in run and "firefox_antidetect_patch" not in run and 'fetch -q --depth 1' in run
    assert re.search(r"tools/engine\.py materialize --into engine-line", run)
    assert 'STEALTH_FIREFOX_SRC="$PWD/engine-line"' in run and "STEALTH_FIREFOX_COMMIT=HEAD" in run
    assert TEST in run and (ROOT / TEST).is_file()
    assert "-p no:rerunfailures" in run, "a rerun would hide a skip or a flake of the comparison"


def test_the_step_is_red_on_a_skip_on_no_pass_on_a_bad_line_file_and_on_a_missing_ref():
    run = _step()
    assert "set -o pipefail" in run
    assert re.search(r"grep -Eq \"\[0-9\]\+ skipped\|\^SKIPPED\" live-prefs\.out", run) and "[0-9]+ passed" in run
    guard = run[run.index('grep -Eq "[0-9]+ skipped'):]
    assert "exit 1" in re.split(r"^fi$", guard, flags=re.M)[0]
    assert "exactly one line that is not a comment" in run and "-ne 1" in run and "-z \"$ref\"" in run
    assert "has no such ref" in run, "a ref that does not exist must fail with its reason, not with a bare fetch error"


def test_the_step_comes_after_the_install_of_the_package_it_runs_in():
    names = [s.get("name", "") for s in yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"][JOB]["steps"]]
    install = names.index("the declared Windows LookAndFeel integers are the engine's Windows code")
    here = next(i for i, n in enumerate(names) if n.startswith("the closed list of persona-file prefs"))
    assert here > install

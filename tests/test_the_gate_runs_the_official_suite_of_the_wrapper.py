"""A change of the core turned every branch of the wrapper red twice (#517, #518) while the round of the core was green: the
official suite ran on the wrapper only. The gate of the core waits for it, and every workflow that calls ci.yml gives it what it asks."""
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from test_the_release_gate_passes_a_legitimate_release import _bash, _gate_script, _results

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
OURS = "oss-invisible/playwright/.github/workflows/official-suite.yml@"


def _load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def test_the_gate_waits_for_the_official_suite_of_the_wrapper():
    jobs = _load("ci.yml")["jobs"]
    assert jobs["official"]["uses"].startswith(OURS)
    assert {"official-seen", "official"} <= set(jobs["gate"]["needs"])
    script = "\n".join(step.get("run", "") for step in jobs["gate"]["steps"])
    assert 'test "${{ needs.official.result }}" = "success"' in script
    assert 'test "${{ needs.official-seen.result }}" = "success"' in script


@pytest.mark.parametrize("seen, result, green", [("false", "success", True), ("true", "skipped", True), ("false", "skipped", False),
                                                 ("", "skipped", False), ("true", "failure", False), ("false", "failure", False)])
def test_the_gate_skips_the_official_suite_only_for_a_verdict_already_given(seen, result, green):
    results = dict(_results(True), official=result)
    script = re.sub(r"\$\{\{\s*needs\.([\w-]+)\.result\s*\}\}", lambda m: results[m.group(1)], _gate_script()[0])
    run = subprocess.run([_bash(), "--noprofile", "--norc", "-eo", "pipefail", "-c", script], check=False, capture_output=True, text=True,
                         env={**os.environ, "WRAPPER_JOB_REQUIRED": "true", "OFFICIAL_SEEN": seen})
    assert (run.returncode == 0) is green, run.stdout + run.stderr


def test_every_caller_of_ci_grants_what_its_jobs_ask():
    ci = _load("ci.yml")
    asked = set()
    for job in ci["jobs"].values():
        asked |= set((job.get("permissions") or ci["permissions"]).items())
    callers = 0
    for path in sorted(WORKFLOWS.glob("*.yml")):
        doc = _load(path.name)
        for name, job in doc["jobs"].items():
            if job.get("uses") != "./.github/workflows/ci.yml":
                continue
            callers += 1
            granted = set((job.get("permissions") or doc.get("permissions") or {}).items())
            assert asked <= granted, f"{path.name}: {name} gives ci.yml less than its jobs ask: {sorted(asked - granted)}"
    assert callers, "no caller of ci.yml found: the test reads nothing"

"""A change of the core turned every branch of the wrapper red twice (#517, #518) while the round of the core was green: the
official suite ran on the wrapper only. The gate of the core waits for it, and every workflow that calls ci.yml gives it what it asks."""
from pathlib import Path

import pytest
import yaml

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

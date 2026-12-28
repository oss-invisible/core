r"""No workflow of the core runs a Windows job on an image older than the lowest build the core declares.

The engine refuses to start on a host older than Windows build 10.0.26100: "stealth: STEALTHFOX_WINDOWS_VERSION declares 10.0.26300, but this
host runs Windows 10.0.20348, below 10.0.26100, the lowest build the core declares". The publish run 50337655066 of tag v75.89.0 died on it
(job 155281736603, wrapper-on-this-core, windows part 4, on `windows-2022`, which is build 10.0.20348), so the publish was red by construction.

A tag of the core does not move, so a job on an older image is a red publish waiting for the next tag. No workflow names an image below the
floor, even if the job does not launch the engine today: the next test added to it will.

The images are listed with the build each one is (read from the "Operating System" group of a job log). A label that is not listed is refused
until its build is read and added, so a new image cannot slip in under the floor unseen.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from test_ci_windows_temp_is_on_d import _legs, _runs_on

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"

#: The lowest Windows build the core declares, below which the engine refuses to start (run 50337655066, job 155281736603).
FLOOR = 26100

#: The kernel build of each Windows runner label, each read from the "Operating System" group of a job log. Nothing else is known.
KERNEL_BUILD = {
    # job 155281736603 of run 50337655066 (publish.yml, v75.89.0)
    "windows-2022": 20348,
    # job 155152906430 of run 50300462230 (ci.yml, oss-invisible/core), image windows-2025-vs2026
    "windows-2025": 26100,
    # job 155152906470 of run 50300462230 (ci.yml, oss-invisible/core), image windows-2025-vs2026
    "windows-latest": 26100,
    # job 155152905909 of run 50300462230 (ci.yml, oss-invisible/core), image windows-11-vs2026-arm64
    "windows-11-arm": 26200,
}


def windows_runners_below_the_floor(name: str, spec: dict) -> list[str]:
    """One line per leg of a job that runs on a Windows image under the floor, on one we cannot place, or whose image we cannot tell."""
    problems = []
    for job_id, job in (spec.get("jobs") or {}).items():
        if "runs-on" not in job:
            continue
        for leg in _legs(spec, job):
            runner = _runs_on(leg, job["runs-on"])
            if "?" in runner or "${{" in runner:
                problems.append("%s: job `%s` runs on %r: cannot tell which image this job runs on" % (name, job_id, runner))
            elif "windows" in runner.lower():
                if runner not in KERNEL_BUILD:
                    problems.append("%s: job `%s` runs on %r: unknown Windows image: add its build, read from the Operating System group of a job log"
                                    % (name, job_id, runner))
                elif KERNEL_BUILD[runner] < FLOOR:
                    problems.append("%s: job `%s` runs on %s, build %d, below %d, the lowest build the core declares"
                                    % (name, job_id, runner, KERNEL_BUILD[runner], FLOOR))
    return problems


def _workflows():
    return sorted(WORKFLOWS.glob("*.yml"))


def test_no_workflow_runs_a_windows_job_below_the_lowest_declared_build():
    problems = []
    for path in _workflows():
        problems += windows_runners_below_the_floor(path.name, yaml.safe_load(path.read_text(encoding="utf-8")))
    assert problems == [], "Windows jobs under build %d:\n  %s" % (FLOOR, "\n  ".join(problems))


def _windows_legs(path: Path) -> int:
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    count = 0
    for job in (spec.get("jobs") or {}).values():
        if "runs-on" in job:
            count += sum("windows" in _runs_on(leg, job["runs-on"]).lower() for leg in _legs(spec, job))
    return count


def test_the_scan_sees_the_windows_legs():
    """A scan that finds no Windows leg would say fine to everything."""
    assert _windows_legs(WORKFLOWS / "ci.yml") > 0
    assert _windows_legs(WORKFLOWS / "wrapper-on-this-core.yml") == 4
    assert _windows_legs(WORKFLOWS / "wrapper-unit-on-this-core.yml") == 5  # four parts of the suite and the job that judges them


def _job(runs_on, strategy=None):
    return {"jobs": {"a": {"runs-on": runs_on, "strategy": strategy, "steps": []}}}


def test_the_check_sees_what_it_is_meant_to_see():
    """A check that has only ever said fine is not known to say anything else."""
    check = windows_runners_below_the_floor
    assert len(check("x.yml", _job("windows-2022"))) == 1, "a literal windows-2022 passed"
    include = {"matrix": {"include": [{"os": "linux", "runner": "ubuntu-24.04"}, {"os": "windows", "runner": "windows-2022"}]}}
    assert len(check("x.yml", _job("${{ matrix.runner }}", include))) == 1, "a Windows leg of an `include` matrix under the floor passed"
    assert check("x.yml", _job("windows-2025")) == [], "windows-2025 was refused"
    assert len(check("x.yml", _job("windows-2030"))) == 1, "an unknown Windows image passed"
    assert len(check("x.yml", _job("${{ inputs.nothing }}"))) == 1, "a runner that cannot be resolved passed"
    assert check("x.yml", _job("ubuntu-24.04")) == [], "a Linux job was judged"
    both = {"matrix": {"os": ["ubuntu-24.04", "windows-latest"]}}
    assert check("x.yml", _job("${{ matrix.os }}", both)) == [], "a matrix of Linux and windows-latest was refused"

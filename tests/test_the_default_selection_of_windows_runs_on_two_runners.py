"""The unit suite runs in parts, and the parts together run every test once: `tests` and the default selection with nothing outside the
process, on Linux and on Windows. The name of this file is the one of the first of these cases.

On one runner the step ran out of its 40 minutes on a windows-2025 runner 1.7 times slower than the usual one (run 52051075426): the
job was red with no test at fault. Two things took the time back: the job runs on two runners, each with its part of the tests
(tests/_shards.py), and a hermetic test no longer reads the certificate authorities for a request that conftest.py refuses.
The Linux job runs in parts too: in one piece its step took 34.5 of its 40 minutes (run 52072791087) and was cut at 99% (run 52078492896).
There the step starts pytest through `sudo`, which gives its command an environment of its own: the part is a word of the command.
And so do the legs of the suite (`tests`, every OS and Python): in two parts 7 of 8 ran out of the 35 minutes of the job (run 52055391908),
with no test at fault.

WHAT THE CASES JUDGE: each job has a leg for every part and gives pytest the part of its leg, across `sudo` where the job changes user; the
parts of one collection share no test and miss none; a file split by test is a file that exists; a refused measurement reads no certificate
authority.
"""
from __future__ import annotations

import copy
import os
import shlex
import ssl
from pathlib import Path

import pytest
import yaml

import _shards
from invisible_core import get_default_stealth_prefs

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
JOB = "default-selection-stays-inside-windows"
LINUX_JOB = "default-selection-stays-inside"
SUITE = "tests"
OTHER_JOBS = (SUITE, LINUX_JOB)
VARIABLE = "CORE_TEST_SHARD"


def problems(workflow: dict, name: str = JOB) -> list[str]:
    """What keeps the legs of the job from running every part of the selection once, one line each."""
    job = (workflow.get("jobs") or {}).get(name) or {}
    parts = (((job.get("strategy") or {}).get("matrix")) or {}).get("part") or []
    found = []
    if len(parts) < 2 or parts != list(range(1, len(parts) + 1)):
        found.append("the parts of the matrix are %r, not 1..N with N of 2 or more" % (parts,))
    if (job.get("strategy") or {}).get("fail-fast") is not False:
        found.append("a red part cancels the others (`fail-fast: false` is missing)")
    steps = job.get("steps") or []
    runs = [s for s in steps if "python -m pytest" in str(s.get("run") or "")]
    given = [str((s.get("env") or {}).get(VARIABLE)) for s in runs]
    if given != ["${{ matrix.part }}/%d" % len(parts)]:
        found.append("the pytest step is given the part %r, not the part of its leg out of %d" % (given, len(parts)))
    for step in runs:
        script = str(step.get("run") or "").replace("\\\n", " ")
        if "sudo " not in script:
            continue
        # `sudo` starts its command without the environment of the step: the part reaches pytest only as a word handed to that command.
        started = [line for line in script.splitlines() if "python -m pytest" in line]
        handed = script.rsplit("' _ ", 1)
        words = shlex.split(handed[1].split(" 2>&1")[0]) if len(handed) == 2 else []
        if words[3:4] != ["$" + VARIABLE] or not all(VARIABLE + '="$4"' in line for line in started):
            found.append("sudo drops the environment of the step, and the part does not reach the pytest it starts under another user")
    names = [str((s.get("with") or {}).get("name") or "") for s in steps if str(s.get("uses") or "").startswith("actions/upload-artifact@")]
    if not all("${{ matrix.part }}" in artifact for artifact in names):
        found.append("two legs keep their report under one name: %r" % (names,))
    return found


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(CI.read_text(encoding="utf-8"))


def test_the_windows_job_of_the_default_selection_runs_every_part(workflow):
    assert problems(workflow) == []


def _step(workflow: dict, name: str = JOB) -> dict:
    return next(s for s in workflow["jobs"][name]["steps"] if "python -m pytest" in str(s.get("run") or ""))


@pytest.mark.parametrize("name", OTHER_JOBS)
def test_the_legs_of_the_other_jobs_run_every_part(workflow, name):
    assert problems(workflow, name) == []


@pytest.mark.parametrize("name", OTHER_JOBS)
@pytest.mark.parametrize("edit, needle", [
    (lambda w, name: w["jobs"][name]["strategy"]["matrix"].update(part=[1, 2, 3, 4]), "out of 4"),
    (lambda w, name: w["jobs"][name]["strategy"]["matrix"].pop("part"), "not 1..N"),
    (lambda w, name: _step(w, name).pop("env"), "not the part of its leg"),
], ids=["a-divisor-that-is-not-the-number-of-legs", "no-parts", "no-part-given"])
def test_a_job_of_the_other_two_that_would_leave_a_part_out_is_found(workflow, name, edit, needle):
    changed = copy.deepcopy(workflow)
    edit(changed, name)
    assert any(needle in line for line in problems(changed, name)), problems(changed, name)


def test_a_part_that_sudo_drops_is_found(workflow):
    changed = copy.deepcopy(workflow)
    step = _step(changed, "default-selection-stays-inside")
    step["run"] = step["run"].replace('CORE_TEST_SHARD="$4" ', "")
    assert any("another user" in line for line in problems(changed, "default-selection-stays-inside"))


@pytest.mark.parametrize("edit, needle", [
    (lambda w: w["jobs"][JOB]["strategy"]["matrix"].update(part=[1]), "not 1..N"),
    (lambda w: w["jobs"][JOB]["strategy"]["matrix"].update(part=[1, 3]), "not 1..N"),
    (lambda w: w["jobs"][JOB]["strategy"]["matrix"].update(part=[1, 2, 3]), "out of 3"),
    (lambda w: w["jobs"][JOB]["strategy"].pop("fail-fast"), "fail-fast"),
    (lambda w: _step(w).pop("env"), "not the part of its leg"),
], ids=["one-part", "a-part-missing", "a-divisor-that-is-not-the-number-of-legs", "fail-fast", "no-part-given"])
def test_a_job_that_would_leave_a_part_out_is_found(workflow, edit, needle):
    changed = copy.deepcopy(workflow)
    edit(changed)
    assert any(needle in line for line in problems(changed)), problems(changed)


def test_the_linux_job_of_the_default_selection_runs_every_part(workflow):
    assert problems(workflow, LINUX_JOB) == []


@pytest.mark.parametrize("dropped", ['CORE_TEST_SHARD="$4" ', ' "$CORE_TEST_SHARD"'], ids=["not-given-to-env", "not-handed-to-sudo"])
def test_a_linux_leg_whose_part_sudo_would_drop_is_found(workflow, dropped):
    changed = copy.deepcopy(workflow)
    step = _step(changed, LINUX_JOB)
    assert dropped in step["run"]
    step["run"] = step["run"].replace(dropped, "")
    assert any("sudo drops" in line for line in problems(changed, LINUX_JOB)), problems(changed, LINUX_JOB)


def test_the_legs_of_the_suite_run_every_part(workflow):
    assert problems(workflow, SUITE) == []


def test_a_suite_leg_that_is_not_given_its_part_is_found(workflow):
    changed = copy.deepcopy(workflow)
    _step(changed, SUITE).pop("env")
    assert any("not the part of its leg" in line for line in problems(changed, SUITE)), problems(changed, SUITE)


SPLIT = sorted(_shards.SPLIT_BY_TEST)[0]
NODEIDS = (["tests/test_b.py::test_%d" % n for n in range(3)] + [SPLIT + "::test_%d" % n for n in range(5)]
           + ["tests/test_a.py::test_0", "tests/test_c.py::test_x[1::2]", "tests/test_d.py::TestD::test_0"])


@pytest.mark.parametrize("of", [1, 2, 3, 5])
def test_the_parts_run_every_test_once(of):
    parts = [_shards.mine(NODEIDS, number, of) for number in range(1, of + 1)]
    assert [sum(of_the_parts) for of_the_parts in zip(*parts)] == [1] * len(NODEIDS)
    for number, kept in enumerate(parts, 1):
        files = {nodeid.split("::", 1)[0] for nodeid, mine in zip(NODEIDS, kept) if mine} - _shards.SPLIT_BY_TEST
        elsewhere = {nodeid.split("::", 1)[0] for nodeid, mine in zip(NODEIDS, kept) if not mine}
        assert not files & elsewhere, "a file that is not split by test is in part %d and in another" % number
        assert sum(1 for nodeid, mine in zip(NODEIDS, kept) if mine and nodeid.startswith(SPLIT)) in (5 // of, 5 // of + 1)


def test_the_files_split_by_test_are_files_of_the_suite():
    missing = [name for name in _shards.SPLIT_BY_TEST if not (ROOT / name).is_file()]
    assert missing == [], "a renamed file would go whole to one part again, with the time it takes: %r" % (missing,)


@pytest.mark.parametrize("text", ["", "1", "0/2", "3/2", "1/0", "a/2", "1/2/3", "-1/2"])
def test_a_part_that_is_not_one_is_an_error(text):
    with pytest.raises(ValueError):
        _shards.parse(text)


def test_the_part_is_not_left_in_the_environment_for_a_pytest_a_test_starts():
    assert VARIABLE not in os.environ


def test_a_measure_whose_requests_are_refused_reads_no_certificate_authority(monkeypatch):
    reads = []
    original = ssl.SSLContext.load_verify_locations

    def counting(self, *args, **kwargs):
        reads.append((args, sorted(kwargs)))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", counting)
    get_default_stealth_prefs(1, timezone="America/New_York", locale="en-US")
    assert reads == [], "a hermetic test read %d bundle(s) of authorities for requests that are never made" % len(reads)

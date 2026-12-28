"""The short check runs the censuses: the tests that scan every test file, every workflow or every script.

A change that adds or edits a test or a workflow is judged by them although none of them names it, so whoever looks for the tests of a change
does not find them: they were met after the legs of the whole suite, a round later. They only read files and toy repositories of their own, so
the short check runs them first. A new census is added to CENSUSES and to the step, and none leaves either.
"""
from __future__ import annotations

import copy
import shlex
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
STEP = "the checks of the tree that the suite would find late"
# One file to a worker, a worker that dies is not replaced: as the unit suite of ci.yml.
WORKERS = ["-n", "4", "--dist", "loadfile", "--max-worker-restart", "0"]
CENSUSES = (
    "test_a_real_site_is_attempted_in_a_file_of_its_own",
    "test_a_stand_in_engine_is_one_process",
    "test_every_juggler_entry_is_exercised_by_an_e2e",
    "test_every_module_the_tests_import_is_declared",
    "test_every_test_file_is_in_a_suite_of_a_round",
    "test_every_test_file_the_series_gate_gives_the_binary_reads_it",
    "test_marker_vocabulary",
    "test_no_file_arms_a_gil_free_thread_dump",
    "test_no_test_replaces_a_function_of_the_time_module",
    "test_regressions_registry",
    "test_the_release_gate_declares_its_perimeter",
    "test_tests_use_no_seconds_only_outcomes",
    "test_the_core_keeps_no_memory_cache",
    "test_a_toy_repository_ignores_the_hooks_repository",
    "test_no_machine_paths_in_the_repo",
    "test_a_tar_in_a_workflow_is_given_no_path",
    "test_ci_downloads_are_authenticated",
    "test_ci_linux_jobs_read_no_mirror",
    "test_ci_runs_once_per_commit",
    "test_ci_windows_temp_is_on_d",
    "test_every_action_is_pinned_by_commit_sha",
    "test_every_job_that_runs_pytest_has_a_ceiling",
    "test_every_pytest_selection_runs_on_linux_and_windows",
    "test_every_windows_runner_is_at_least_build_26100",
    "test_every_xvfb_run_keeps_its_server_when_the_last_client_leaves",
    "test_the_legacy_surface_is_gone",
    "test_way_in",
    "test_ci_scripts_read_a_command_in_utf8",
    "test_a_step_asks_the_network_more_than_once",
)


def _short() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "short.yml").read_text(encoding="utf-8"))["jobs"]["short"]


def problems(job: dict) -> list[str]:
    steps = [s for s in job["steps"] if s.get("name") == STEP]
    if len(steps) != 1:
        return [f"short.yml has {len(steps)} steps `{STEP}`, it must have one"]
    step = steps[0]
    words = shlex.split(str(step.get("run", "")))
    out = [f"the step does not run {name}" for name in CENSUSES if f"tests/{name}.py" not in words]
    if words[:3] != ["python", "-m", "pytest"] or any(w in ("-k", "-m", "--deselect", "--ignore", "||", "&&", ";") for w in words[3:]):
        out.append("the step is one plain run of pytest, with nothing left out")
    if not any(words[i:i + len(WORKERS)] == WORKERS for i in range(len(words))):
        out.append(f"the step runs on four workers: {' '.join(WORKERS)}")
    if "if" in step or "continue-on-error" in step:
        out.append("the step runs in every round and its red is the job's")
    return out


def test_the_short_check_runs_every_census():
    assert problems(_short()) == []
    assert [n for n in CENSUSES if not (ROOT / "tests" / f"{n}.py").is_file()] == []
    assert len(set(CENSUSES)) == len(CENSUSES)


def test_a_short_check_that_loses_a_census_is_caught():
    def broken(change) -> list[str]:
        job = copy.deepcopy(_short())
        step = next(s for s in job["steps"] if s.get("name") == STEP)
        change(job, step)
        return problems(job)

    assert broken(lambda j, s: j["steps"].remove(s))
    assert broken(lambda j, s: s.update(run=s["run"].replace(f"tests/{CENSUSES[0]}.py", ""))) == [f"the step does not run {CENSUSES[0]}"]
    assert broken(lambda j, s: s.update(run=s["run"] + " -k version"))
    assert broken(lambda j, s: s.update(run=s["run"] + " || true"))
    assert broken(lambda j, s: s.update(run=s["run"].replace("-n 4 ", "")))
    assert broken(lambda j, s: s.update({"continue-on-error": True}))
    assert broken(lambda j, s: s.update({"if": "github.event_name == 'push'"}))

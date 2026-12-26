"""The one verdict of a run (.github/actions/verdict): red for what a run again, a skip or a cancel would hide."""
from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ACTION = Path(__file__).resolve().parents[1] / ".github" / "actions" / "verdict"
_spec = importlib.util.spec_from_file_location("verdict_action", ACTION / "verdict.py")
v = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v)

OK = {"result": "success"}
SKIP = {"result": "skipped"}


def job(name, conclusion="success", attempt=1, status="completed"):
    return {"name": name, "conclusion": conclusion, "run_attempt": attempt, "status": status}


def red(needs, jobs, attempt=1, skips=(), rerunnable=()):
    return v.judge(needs, jobs + [job("gate", None, attempt, "in_progress")], attempt, list(skips), list(rerunnable), "gate")[0]


def test_every_job_green_is_green():
    assert red({"tests": OK}, [job("tests (ubuntu-latest, 3.11)"), job("tests (windows-latest, 3.11)")]) == []


@pytest.mark.parametrize("bad", ["failure", "cancelled", "timed_out", "startup_failure", "action_required", "neutral"])
def test_a_job_that_is_not_green_is_red_even_outside_needs(bad):
    assert red({"tests": OK}, [job("tests"), job("forgotten", bad)])


def test_a_red_that_is_green_when_run_again_stays_red():
    wrong = red({"tests": OK}, [job("tests (a)", "failure", 1), job("tests (a)", "success", 2)], attempt=2)
    assert len(wrong) == 1 and "attempt 1" in wrong[0]


@pytest.mark.parametrize("bad", ["failure", "cancelled", "timed_out"])
def test_a_preparation_job_run_again_and_green_is_green(bad):
    jobs = [job("build the wheel", bad, 1), job("tests", "skipped", 1), job("build the wheel", "success", 2), job("tests", "success", 2)]
    assert red({"build": OK, "tests": OK}, jobs, attempt=2, rerunnable=["build the wheel"]) == []
    assert red({"build": OK, "tests": OK}, jobs, attempt=2), "the same job not declared as preparation is red"


def test_a_preparation_job_that_is_red_now_is_red():
    assert red({"build": {"result": "failure"}}, [job("build", "failure", 2)], attempt=2, rerunnable=["build"])


def test_a_declared_skip_is_green_and_an_undeclared_one_is_red():
    jobs = [job("tests"), job("wrapper", "skipped")]
    needs = {"tests": OK, "wrapper": SKIP}
    assert red(needs, jobs, skips=["wrapper"]) == []
    wrong = red(needs, jobs)
    assert any("needs wrapper" in w for w in wrong) and any(w.startswith("wrapper: skipped") for w in wrong)


def test_a_pattern_names_the_legs_and_the_called_jobs_and_a_bracket_is_a_character():
    assert v.matches("wrapper / e2e (windows, 1)", ["wrapper"])
    assert v.matches("tests (ubuntu-latest, 3.11)", ["tests"])
    assert v.matches("ci / tests", ["ci / tests*"])
    assert v.matches("leg [a]", ["leg [a]"])
    assert not v.matches("tests-windows", ["tests"])
    assert v.names("a, b\n  c # why\n\n") == ["a", "b", "c"]


def test_the_verdict_does_not_judge_itself_also_when_it_is_called():
    jobs = [job("tests"), job("ci / gate", "failure", 1), job("ci / gate", None, 2, "in_progress"), job("tests", attempt=2)]
    assert v.judge({"tests": OK}, jobs, 2, [], [], "gate")[0] == []


def test_a_job_it_did_not_wait_for_is_red():
    assert red({"tests": OK}, [job("tests"), job("late", None, status="in_progress")])


def test_a_job_that_ended_is_judged_by_its_conclusion_whatever_its_status_says():
    """GitHub left `in_progress` on a job that had ended green, and the merge of a green change was refused."""
    assert red({"tests": OK}, [job("tests"), job("debs", "success", status="in_progress")]) == []
    assert red({"tests": OK}, [job("tests"), job("debs", "failure", status="in_progress")]) == ["debs: failure"]
    assert red({"tests": OK}, [job("tests"), job("debs", None, status="in_progress")]) == [
        "debs: in_progress, the verdict did not wait for it"]


def test_nothing_to_judge_is_red():
    assert v.judge({}, [], 1, [], [], "gate")[0]
    assert red({"tests": OK}, [])
    assert red({"tests": OK}, [job("tests", attempt=1)], attempt=2)


def test_all_pages_of_all_attempts_are_read():
    pages = {1: [job("a")] * 100, 2: [job("b")]}
    asked = []

    def opener(request, timeout):
        asked.append(request.full_url)
        return io.BytesIO(json.dumps({"total_count": 101, "jobs": pages[len(asked)]}).encode())

    jobs = v.read_jobs("https://api.example", "o/r", "7", "t", opener)
    assert len(jobs) == 101 and all("filter=all" in url for url in asked) and len(asked) == 2


def test_main_writes_the_list_of_the_proofs_and_answers_red(tmp_path, monkeypatch):
    monkeypatch.setattr(v, "read_jobs", lambda *a: [job("prepare"), job("tests (1)"), job("tests (2)", "failure"), job("gate", None, 1, "in_progress")])
    env = {"GITHUB_RUN_ATTEMPT": "1", "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "7", "GH_TOKEN": "t", "VERDICT_OWN": "gate",
           "VERDICT_NEEDS": json.dumps({"prepare": OK, "tests": {"result": "failure"}}), "VERDICT_RERUNNABLE": "prepare",
           "VERDICT_REPORT": str(tmp_path / "v.json"), "GITHUB_OUTPUT": str(tmp_path / "out")}
    assert v.main(env) == 1
    report = json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))
    assert report["green"] is False and report["proof_count"] == 1
    assert [p["name"] for p in report["proofs"]] == ["prepare", "tests (1)", "tests (2)"]
    assert "proof-count=1" in (tmp_path / "out").read_text(encoding="utf-8")


def test_the_action_passes_every_input_to_the_script():
    action = yaml.safe_load((ACTION / "action.yml").read_text(encoding="utf-8"))
    step = action["runs"]["steps"][0]
    said = " ".join(step["env"].values())
    for name in action["inputs"]:
        assert "inputs.%s }}" % name in said, name
    read = {"VERDICT_NEEDS", "VERDICT_SKIPS", "VERDICT_RERUNNABLE", "VERDICT_OWN", "VERDICT_REPORT"}
    assert read <= set(step["env"])


def test_no_description_holds_an_expression():
    """GitHub evaluates `${{ }}` in the metadata of an action, and there `needs` does not exist: the action fails to load."""
    action = yaml.safe_load((ACTION / "action.yml").read_text(encoding="utf-8"))
    texts = [action["description"]] + [x["description"] for part in ("inputs", "outputs") for x in action[part].values()]
    assert not [t for t in texts if "${{" in t]


def test_inside_a_called_workflow_a_declaration_names_the_jobs_without_the_caller():
    jobs = [job("route"), job("ci / tests"), job("ci / off-call", "skipped"), job("ci / gate", None, status="in_progress")]
    assert v.judge({"tests": OK, "off-call": SKIP}, jobs, 1, ["off-call"], [], "gate")[0] == []
    other = jobs + [job("sheets / off-call", "skipped")]
    assert v.judge({"tests": OK}, other, 1, ["off-call"], [], "gate")[0], "the same name under another caller is not declared"


def test_another_job_of_the_same_name_that_has_ended_is_judged():
    jobs = [job("sheets / gate", "failure"), job("gate", None, status="in_progress")]
    assert v.judge({"tests": OK}, jobs, 1, [], [], "gate")[0] == ["sheets / gate: failure"]

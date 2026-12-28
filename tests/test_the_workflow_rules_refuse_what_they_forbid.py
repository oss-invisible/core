"""The rules every workflow keeps (.github/actions/workflow-rules): each one is seen red on the case it forbids."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ACTION = Path(__file__).resolve().parents[1] / ".github" / "actions" / "workflow-rules"
_spec = importlib.util.spec_from_file_location("workflow_rules_action", ACTION / "rules.py")
rules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rules)

SHORT = "  short-check:\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"


def judge(tmp_path, exceptions="", **workflows):
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in workflows.items():
        (folder / f"{name}.yml").write_text(text, encoding="utf-8")
    return rules.check(tmp_path, "ci.yml:short-check", exceptions)


def ci(body="", on="on: [push, pull_request]\n"):
    return on + "jobs:\n" + SHORT + body


def job(runs_on, extra="", needs="short-check"):
    return f"  proof:\n    needs: [{needs}]\n    runs-on: {runs_on}\n{extra}    steps: [{{run: 'true'}}]\n"


def matrix(text):
    return "    strategy:\n      matrix:\n" + "".join(f"        {line}\n" for line in text.splitlines())


@pytest.mark.parametrize("runs_on, extra", [
    ("ubuntu-24.04", ""),
    ("[windows-latest]", ""),
    ("${{ matrix.os }}", matrix("os: [ubuntu-latest, windows-2025]")),
    ("${{ matrix.leg.runner }}", matrix("leg: [{runner: ubuntu-22.04}, {runner: windows-11-arm}]")),
    ("${{ matrix.runner }}", matrix("include:\n  - {suite: a, runner: windows-2022}\n  - {suite: b, runner: ubuntu-24.04-arm}")),
    ("${{ matrix.system == 'linux' && 'ubuntu-24.04' || 'windows-2025' }}", matrix("system: [linux, windows]")),
    ("${{ matrix.os }}", matrix("os: [ubuntu-24.04]\nshard: ${{ fromJSON(inputs.shards || '[0]') }}\n"
                                "include: ${{ fromJSON((inputs.a != '' || inputs.b != '') && '[]' || '[{\"os\":\"windows-latest\"}]') }}")),
])
def test_a_standard_runner_is_kept_however_it_is_written(tmp_path, runs_on, extra):
    assert judge(tmp_path, ci=ci(job(runs_on, extra))) == []


@pytest.mark.parametrize("runs_on, extra", [
    ("ubicloud-standard-8", ""),
    ("macos-latest-xlarge", ""),
    ("ubuntu-latest-16-cores", ""),
    ("self-hosted", ""),
    ("[self-hosted, linux]", ""),
    ("{group: big-ones}", ""),
    ("{labels: ubuntu-latest}", ""),
    ("ubuntu-${{ matrix.v }}", matrix("v: ['24.04']")),
    ("${{ matrix.os }}", matrix("os: [ubuntu-latest, ubuntu-latest-4-cores]")),
    ("${{ matrix.os }}", matrix("os: [ubuntu-latest]\ninclude:\n  - {os: ubicloud-premium-30}")),
    ("${{ matrix.os }}", matrix("os: [ubuntu-latest]\ninclude: ${{ fromJSON(inputs.x && '[]' || '[{\"os\":\"self-hosted\"}]') }}")),
    ("${{ matrix.os }}", matrix("os: ${{ fromJSON(needs.plan.outputs.systems) }}")),
    ("${{ fromJSON(needs.plan.outputs.runner) }}", ""),
    ("${{ vars.RUNNER }}", ""),
    ("${{ inputs.runner || 'ubuntu-latest' }}", ""),
    ("${{ matrix.os }}", ""),
])
def test_any_other_runner_is_red(tmp_path, runs_on, extra):
    wrong = judge(tmp_path, ci=ci(job(runs_on, extra)))
    assert len(wrong) == 1 and wrong[0].startswith("ci.yml, job proof:") and "Fix:" in wrong[0], wrong


@pytest.mark.parametrize("on, red", [
    ("on:\n  workflow_dispatch:\n    inputs:\n      os: {type: choice, options: [ubuntu-24.04, windows-latest]}\n", False),
    ("on:\n  workflow_dispatch:\n    inputs:\n      os: {type: choice, options: [ubuntu-24.04, ubicloud-standard-2]}\n", True),
    ("on:\n  workflow_dispatch:\n    inputs:\n      os: {type: string, default: ubuntu-24.04}\n", True),
    ("on:\n  workflow_call:\n    inputs:\n      os: {type: string, default: ubuntu-24.04}\n", True),
])
def test_a_runner_from_an_input_is_a_choice_or_red(tmp_path, on, red):
    wrong = judge(tmp_path, ci=ci(), manual=on + "jobs:\n" + job("${{ inputs.os }}"))
    assert bool(wrong) is red, wrong


@pytest.mark.parametrize("event", ["schedule", "pull_request_target", "workflow_run"])
def test_a_forbidden_event_is_red(tmp_path, event):
    wrong = judge(tmp_path, ci=ci(), other=f"on:\n  workflow_dispatch:\n  {event}:\njobs: {{}}\n")
    assert len(wrong) == 1 and wrong[0].startswith(f"other.yml: it starts on `{event}`"), wrong


def test_a_job_that_does_not_wait_for_the_short_check_is_red(tmp_path):
    wrong = judge(tmp_path, ci=ci(job("ubuntu-latest", needs="")))
    assert len(wrong) == 1 and "job proof: it does not wait for the short check" in wrong[0], wrong
    assert judge(tmp_path, ci=ci(job("ubuntu-latest", needs=""), on="on: workflow_dispatch\n")) == []


def test_waiting_through_another_job_is_waiting(tmp_path):
    body = ("  first:\n    needs: short-check\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"
            + job("ubuntu-latest", needs="first"))
    assert judge(tmp_path, ci=ci(body)) == []


def test_a_job_of_a_called_workflow_waits_where_it_is_called(tmp_path):
    called = "on: workflow_call\njobs:\n" + job("ubuntu-latest", needs="")
    call = "  call:\n    needs: [{}]\n    uses: ./.github/workflows/part.yml\n"
    assert judge(tmp_path, ci=ci(call.format("short-check")), part=called) == []
    wrong = judge(tmp_path, ci=ci(call.format("")), part=called)
    assert len(wrong) == 1 and "part.yml, job proof" in wrong[0] and "reached from ci.yml:call" in wrong[0], wrong
    assert judge(tmp_path, exceptions="ci.yml:call = measured apart", ci=ci(call.format("")), part=called) == []


def test_the_workflow_that_holds_the_short_check_can_be_called(tmp_path):
    branch = ("on: push\njobs:\n  ci:\n    uses: ./.github/workflows/ci.yml\n"
              "  verdict:\n    needs: ci\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n")
    assert judge(tmp_path, ci=ci(job("ubuntu-latest"), on="on: [pull_request, workflow_call]\n"), branch=branch) == []


def test_an_exception_carries_its_reason_and_excuses_something(tmp_path):
    repo = {"ci": ci(job("ubuntu-latest", needs=""))}
    assert judge(tmp_path, exceptions="# comment\nci.yml:proof = it decides what runs", **repo) == []
    assert judge(tmp_path, exceptions="ci.yml = a publication", **repo) == []
    assert any("has no reason" in line for line in judge(tmp_path, exceptions="ci.yml:proof", **repo))
    wrong = judge(tmp_path, exceptions="ci.yml:proof = yes\nci.yml:gone = old", **repo)
    assert len(wrong) == 1 and "`ci.yml:gone` excuses no job" in wrong[0], wrong


def test_a_short_check_nobody_has_is_red(tmp_path):
    wrong = judge(tmp_path, ci="on: push\njobs:\n" + job("ubuntu-latest", needs=""))
    assert any("no job has this name" in line for line in wrong), wrong


@pytest.mark.parametrize("uses, red", [
    ("oss-invisible/playwright/.github/workflows/linux-deps.yml@" + "a" * 40, False),
    ("oss-invisible/core/.github/workflows/noreply-identity.yml@main", True),
    ("someone/else/.github/workflows/run.yml@" + "a" * 40, True),
])
def test_a_workflow_of_elsewhere_is_of_the_organization_and_cited_by_commit(tmp_path, uses, red):
    wrong = judge(tmp_path, ci=ci(f"  call:\n    needs: short-check\n    uses: {uses}\n"))
    assert bool(wrong) is red, wrong


def test_the_command_is_red_with_exit_code_one(tmp_path, capsys):
    judge(tmp_path, ci=ci(job("self-hosted")))
    assert rules.main(["--root", str(tmp_path), "--short-check", "ci.yml:short-check"]) == 1
    assert "::error::ci.yml, job proof: the runner `self-hosted`" in capsys.readouterr().out

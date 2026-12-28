"""The rules every workflow keeps (.github/actions/workflow-rules): each one is seen red on the case it forbids."""
from __future__ import annotations

import importlib.util
import sys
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


@pytest.mark.parametrize("event", ["create", "issues", "issue_comment", "delete", "fork", "watch"])
def test_an_event_that_is_neither_a_change_nor_a_request_is_red(tmp_path, event):
    wrong = judge(tmp_path, ci=ci(), other=f"on:\n  workflow_dispatch:\n  {event}:\njobs: {{}}\n")
    assert len(wrong) == 1 and f"other.yml: it starts on `{event}`, which is neither" in wrong[0], wrong


def test_every_change_and_request_event_is_kept(tmp_path):
    events = "".join(f"  {event}:\n" for event in sorted(rules.CHANGE_EVENTS | rules.REQUEST_EVENTS))
    assert judge(tmp_path, ci=ci(), other=f"on:\n{events}jobs: {{}}\n") == []


def test_a_job_that_does_not_wait_for_the_short_check_is_red(tmp_path):
    wrong = judge(tmp_path, ci=ci(job("ubuntu-latest", needs="")))
    assert len(wrong) == 1 and "job proof: it does not wait for the short check" in wrong[0], wrong
    assert judge(tmp_path, ci=ci(job("ubuntu-latest", needs=""), on="on: workflow_dispatch\n")) == []


@pytest.mark.parametrize("condition", [
    "always()",
    "${{ always() }}",
    "${{ !cancelled() }}",
    "failure()",
    "always() && needs.first.result != 'success'",
    "always() && !(needs.first.result == 'success')",
    "always() && needs.other.result == 'success'",                                # a job it does not need
    "always() || needs.first.result == 'success'",
    "${{ !cancelled() && (needs.first.result == 'success' || inputs.force) }}",   # one side of an `||` asks nothing
    "${{ (always() && needs.first.result == 'success') == false }}",
])
def test_a_job_that_runs_when_the_short_check_fails_is_red(tmp_path, condition):
    body = ("  first:\n    needs: short-check\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"
            + job("ubuntu-latest", needs="first", extra=f'    if: "{condition}"\n'))
    wrong = judge(tmp_path, ci=ci(body))
    assert len(wrong) == 1 and "job proof: its `if` lets it run when the short check" in wrong[0], wrong
    assert judge(tmp_path, exceptions="ci.yml:proof = it reports the failure", ci=ci(body)) == []


@pytest.mark.parametrize("condition", [
    "github.event_name == 'push'",                        # no status function: GitHub skips it with its chain
    "success()",
    "always() && needs.first.result == 'success'",
    "${{ !cancelled() && needs.first.result == 'success' && (inputs.a || inputs.b) }}",
    "${{ !cancelled() && ((needs.first.result == 'success') || (needs.first.result == 'success' && inputs.a)) }}",
    "failure() && 'success' == needs.first.result",
])
def test_a_job_whose_if_asks_for_the_success_waits(tmp_path, condition):
    body = ("  first:\n    needs: short-check\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"
            + job("ubuntu-latest", needs="first", extra=f'    if: "{condition}"\n'))
    assert judge(tmp_path, ci=ci(body)) == []


def test_the_success_of_a_job_that_does_not_wait_proves_nothing(tmp_path):
    body = ("  first:\n    needs: short-check\n    if: always()\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"
            + job("ubuntu-latest", needs="first", extra="    if: always() && needs.first.result == 'success'\n"))
    wrong = judge(tmp_path, ci=ci(body))
    assert sorted(line.split(":")[0].split()[-1] for line in wrong) == ["first", "proof"], wrong


def test_a_call_that_runs_anyway_does_not_cover_the_jobs_it_calls(tmp_path):
    called = "on: workflow_call\njobs:\n" + job("ubuntu-latest", needs="")
    call = "  call:\n    needs: [short-check]\n    if: always()\n    uses: ./.github/workflows/part.yml\n"
    wrong = judge(tmp_path, ci=ci(call), part=called)
    assert len(wrong) == 1 and "part.yml, job proof" in wrong[0] and "reached from ci.yml:call" in wrong[0], wrong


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


# ------------------------------------------------------------------------- rule 5: the images of a round whose verdict is reused

OUTSIDE = "oss-invisible/playwright/.github/workflows/linux-deps.yml@" + "a" * 40


def images(*labels):
    listed = ", ".join(labels)
    return job("${{ matrix.label }}", matrix(f"label: [{listed}]")).replace("  proof:", "  images:")


def judge_round(tmp_path, body, recorded, external="", round_files="ci.yml", images_job="ci.yml:images", **others):
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "ci.yml").write_text(ci(body + images(*recorded)), encoding="utf-8")
    for name, text in others.items():
        (folder / f"{name}.yml").write_text(text, encoding="utf-8")
    return rules.check(tmp_path, "ci.yml:short-check", "", round_files, images_job, external)


CALLED = "on:\n  workflow_call:\njobs:\n  legs:\n    runs-on: ${{ matrix.os }}\n    strategy:\n      matrix:\n        os: [windows-2025]\n    steps: [{run: 'true'}]\n"
CALLS = "  local:\n    needs: [short-check]\n    uses: ./.github/workflows/legs.yml\n" + f"  outside:\n    needs: [short-check]\n    uses: {OUTSIDE}\n"


def test_the_images_job_that_records_every_label_of_the_round_is_kept(tmp_path):
    body = job("windows-11-arm") + CALLS
    recorded = ["ubuntu-latest", "windows-11-arm", "windows-2025", "ubuntu-24.04"]
    assert judge_round(tmp_path, body, recorded, f"{OUTSIDE} = ubuntu-24.04", legs=CALLED) == []


@pytest.mark.parametrize("lacking, where", [
    ("windows-11-arm", "ci.yml, job proof"),     # a job of the round itself
    ("windows-2025", "legs.yml, job legs"),      # a job of a local workflow the round calls
    ("ubuntu-24.04", "ci.yml, job outside"),     # a workflow of another repository
])
def test_a_label_of_the_round_that_is_not_recorded_is_red(tmp_path, lacking, where):
    recorded = [label for label in ("ubuntu-latest", "windows-11-arm", "windows-2025", "ubuntu-24.04") if label != lacking]
    wrong = judge_round(tmp_path, job("windows-11-arm") + CALLS, recorded, f"{OUTSIDE} = ubuntu-24.04", legs=CALLED)
    assert len(wrong) == 1 and wrong[0].startswith(f"{where}: runs on `{lacking}`") and "Fix:" in wrong[0], wrong


def test_a_label_recorded_that_no_job_of_the_round_runs_on_is_red(tmp_path):
    wrong = judge_round(tmp_path, job("ubuntu-latest"), ["ubuntu-latest", "windows-2022"], other="on: [workflow_dispatch]\njobs:\n" + SHORT + job("windows-2022"))
    assert len(wrong) == 1 and "records `windows-2022`" in wrong[0], wrong


@pytest.mark.parametrize("external, red", [
    ("", "images nothing here knows"),
    (OUTSIDE.replace("a" * 40, "b" * 40) + " = ubuntu-latest", "called by no job of the round"),
    (f"{OUTSIDE} =", "names no label"),
])
def test_a_workflow_of_another_repository_has_its_labels_declared(tmp_path, external, red):
    wrong = judge_round(tmp_path, job("ubuntu-latest") + f"  outside:\n    needs: [short-check]\n    uses: {OUTSIDE}\n", ["ubuntu-latest"], external)
    assert any(red in line for line in wrong), wrong


@pytest.mark.parametrize("round_files, images_job, external, red", [
    ("ci.yml", "", "", "go together"),
    ("", "ci.yml:images", "", "go together"),
    ("", "", f"{OUTSIDE} = ubuntu-latest", "go together"),
    ("ci.yml", "ci.yml:gone", "", "no such job"),
    ("gone.yml", "ci.yml:images", "", "is no workflow here"),
])
def test_the_inputs_of_the_images_rule_name_what_exists(tmp_path, round_files, images_job, external, red):
    wrong = judge_round(tmp_path, job("ubuntu-latest"), ["ubuntu-latest"], external, round_files, images_job)
    assert any(red in line for line in wrong), wrong


def test_the_action_passes_the_inputs_of_the_images_rule():
    action = (ACTION / "action.yml").read_text(encoding="utf-8")
    for given, variable, flag in (("round", "ROUND", "--round"), ("images-job", "IMAGES_JOB", "--images-job"),
                                  ("external-labels", "EXTERNAL_LABELS", "--external-labels")):
        assert f"{variable}: ${{{{ inputs.{given} }}}}" in action and f'{flag} "${variable}"' in action


# ------------------------------------------------------------------------- the guard: the check a change cannot switch off

STEP = "oss-invisible/core/.github/actions/workflow-rules@" + "c" * 40


def holds(short="ci.yml:short-check", exceptions="", uses=STEP, **more):
    """A workflow text whose short check runs the rules with these inputs."""
    given = {"short-check": short, **({"exceptions": exceptions} if exceptions else {}), **more}
    with_ = "".join(f"          {key}: '{value}'\n" for key, value in given.items())
    return ("on: [push, pull_request]\njobs:\n  short-check:\n    runs-on: ubuntu-latest\n    steps:\n"
            f"      - uses: {uses}\n        with:\n{with_}")


def guard(tmp_path, capsys, base: str, change: str, **others):
    for side, text in (("base", base), ("change", change)):
        folder = tmp_path / side / ".github" / "workflows"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "ci.yml").write_text(text, encoding="utf-8")
    for name, text in others.items():
        (tmp_path / "change" / ".github" / "workflows" / f"{name}.yml").write_text(text, encoding="utf-8")
    rc = rules.main(["--root", str(tmp_path / "change"), "--config-from", str(tmp_path / "base")])
    return rc, capsys.readouterr().out


def test_the_guard_keeps_a_change_that_keeps_the_rules(tmp_path, capsys):
    rc, said = guard(tmp_path, capsys, holds(), holds() + job("ubuntu-latest"))
    assert rc == 0 and "workflow rules: kept" in said and "::warning::" not in said, said


@pytest.mark.parametrize("change, red", [
    (holds() + job("self-hosted"), "the runner `self-hosted`"),
    (ci(job("ubuntu-latest")), "takes the step that runs these rules out"),
    (holds(short="ci.yml:proof") + "  proof:\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n", "does not wait for the short check"),
    (holds() + "  proof:\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n", "does not wait for the short check"),
])
def test_the_guard_is_red_whatever_the_change_writes_in_its_own_files(tmp_path, capsys, change, red):
    rc, said = guard(tmp_path, capsys, holds(), change)
    assert rc == 1 and red in said, said


ALONE = "on: [push]\njobs:\n  alone:\n    runs-on: ubuntu-latest\n    steps: [{run: 'true'}]\n"
NEW = "::warning::the change adds to `exceptions`: other.yml = a measurement"


def test_the_guard_does_not_count_an_exception_the_change_adds(tmp_path, capsys):
    rc, said = guard(tmp_path, capsys, holds(), holds(exceptions="other.yml = a measurement"), other=ALONE)
    assert rc == 1 and f"{NEW} (not counted yet)" in said and "other.yml, job alone: it does not wait" in said, said


def test_an_exception_of_the_base_counts_and_one_the_change_drops_does_not(tmp_path, capsys):
    both = holds(exceptions="other.yml = a measurement")
    rc, said = guard(tmp_path, capsys, both, both, other=ALONE)
    assert rc == 0 and "::warning::" not in said, said
    rc, said = guard(tmp_path, capsys, both, holds(), other=ALONE)
    assert rc == 1 and "other.yml, job alone: it does not wait" in said, said


def test_the_guard_has_nothing_to_hold_a_repository_without_the_step_to(tmp_path, capsys):
    rc, said = guard(tmp_path, capsys, ci(), holds())
    assert rc == 1 and "runs these rules in no step" in said, said


def test_the_guard_does_not_take_its_own_step_for_the_configuration(tmp_path, capsys):
    own = ("  guard:\n    needs: [short-check]\n    runs-on: ubuntu-latest\n    steps:\n"
           "      - uses: ./core/.github/actions/workflow-rules\n        with: {root: change, config-from: base}\n")
    assert [where for where, _ in rules.rules_steps(_folder(tmp_path, holds() + own))] == ["ci.yml:short-check"]


def _folder(tmp_path, text):
    folder = tmp_path / "one" / ".github" / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "ci.yml").write_text(text, encoding="utf-8")
    return tmp_path / "one"


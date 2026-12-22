"""Which wrapper a round of the core tries: declared, then the twin, then the wrapper line of the release, then main.

The defect. Outside a release `wrapper-job-needed` took the wrapper's `main` (or the one branch a pull request declared). The wrapper's main pins an older
core than the line being built (0.64.1 pins 74.88.0, the line is 76.90.0), so a round of the line tried the core against a wrapper that belongs to another
line, and nobody had said which wrapper a branch of the line should be tried with.

The rule (`choose_wrapper_ref` of scripts/wrapper_on_this_core.py), in this order: (1) the branch a pull request DECLARES with `wrapper-ref:`; (2) the TWIN,
the wrapper's branch with the name of the branch of the core being tried, when it exists; (3) the wrapper LINE of the release, the branch of ci/wrapper-line,
which must exist (red, with the reason, when it does not); (4) the wrapper's main. A merge group has no branch of its own: (3), then (4). A push to main
takes main. The run says which branch it took and why.

The second defect. The line that a release ended still named its branch, deleted when it was merged into the wrapper's main. The round of the pull request
that brought the file to main was green, because its body declared another branch; the queue has no body, took the line and was red (run 50992338883). A line
that does not exist is now red in the round of the pull request too, whatever branch that round tries, and a line that ended has no file.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "wrapper_on_this_core.py"
CI = ROOT / ".github" / "workflows" / "ci.yml"
MAIN, TWIN, LINE_SHA, DECLARED = "1" * 40, "2" * 40, "3" * 40, "4" * 40


def _load_script():
    spec = importlib.util.spec_from_file_location("wrapper_on_this_core_under_test_line", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _ls(heads, calls):
    def ls_remote(branch):
        calls.append(branch)
        return "".join(f"{sha}\trefs/heads/{ref}\n" for ref, sha in heads if ref == branch)
    return ls_remote


def _line(tmp_path, text="e77/candidate-2\n"):
    path = tmp_path / "wrapper-line"
    path.write_text(text, encoding="utf-8")
    return path


HEADS = [("main", MAIN), ("e77/persona-live", TWIN), ("e77/candidate-2", LINE_SHA), ("feat/declared", DECLARED)]


def _resolve(tmp_path, event, head_ref="", body="", heads=HEADS, line_text="e77/candidate-2\n", with_line=True):
    mod = _load_script()
    calls = []
    line = _line(tmp_path, line_text) if with_line else tmp_path / "missing-line"
    got = mod.resolve_wrapper_shas(event, body, _ls(heads, calls), "branch", head_ref=head_ref, line_file=line)
    return got, calls


def test_a_declared_branch_wins_over_the_twin_and_the_line(tmp_path):
    (branch, sha, main_sha, why), calls = _resolve(tmp_path, "pull_request", "e77/persona-live", "wrapper-ref: feat/declared\n")
    assert (branch, sha, main_sha) == ("feat/declared", DECLARED, MAIN) and "declared" in why
    assert sorted(calls) == ["e77/candidate-2", "feat/declared", "main"], "the line is asked too: the queue of this pull request takes it"


def test_the_twin_of_the_branch_of_the_core_is_the_wrapper_when_it_exists(tmp_path):
    (branch, sha, main_sha, why), calls = _resolve(tmp_path, "pull_request", "e77/persona-live")
    assert (branch, sha, main_sha) == ("e77/persona-live", TWIN, MAIN)
    assert "twin" in why and "e77/persona-live" in why
    assert sorted(calls) == ["e77/candidate-2", "e77/persona-live", "main"], "the line is asked too: the queue of this pull request takes it"


def test_a_branch_with_no_twin_is_tried_with_the_wrapper_line_of_the_release(tmp_path):
    (branch, sha, _, why), calls = _resolve(tmp_path, "pull_request", "e77/a-branch-the-wrapper-lacks")
    assert (branch, sha) == ("e77/candidate-2", LINE_SHA)
    assert "wrapper line" in why and "wrapper-line" in why
    assert sorted(calls) == ["e77/a-branch-the-wrapper-lacks", "e77/candidate-2", "main"]


def test_a_push_of_a_branch_with_no_pull_request_follows_the_same_order(tmp_path):
    assert _resolve(tmp_path, "push", "e77/persona-live")[0][:2] == ("e77/persona-live", TWIN)
    assert _resolve(tmp_path, "push", "e77/no-twin")[0][:2] == ("e77/candidate-2", LINE_SHA)


def test_a_merge_group_has_no_branch_of_its_own_and_takes_the_line(tmp_path):
    (branch, sha, _, _), calls = _resolve(tmp_path, "merge_group", "gh-readonly-queue/e76/road-on-the-wire/pr-9")
    assert (branch, sha) == ("e77/candidate-2", LINE_SHA)
    assert sorted(calls) == ["e77/candidate-2", "main"]


def test_a_push_to_main_takes_main_and_reads_neither_twin_nor_line(tmp_path):
    (branch, sha, _, _), calls = _resolve(tmp_path, "push", "main")
    assert (branch, sha) == ("main", MAIN) and calls == ["main"]


def test_without_a_line_file_it_is_main_as_before(tmp_path):
    (branch, sha, _, why), _ = _resolve(tmp_path, "pull_request", "e77/no-twin", with_line=False)
    assert (branch, sha) == ("main", MAIN) and "main" in why


def test_a_line_that_the_wrapper_does_not_have_is_a_declared_red(tmp_path):
    with pytest.raises(Exception, match=r"WrapperRefError|wrapper line `e77/gone` .* does not exist") as caught:
        _resolve(tmp_path, "pull_request", "e77/no-twin", line_text="e77/gone\n")
    assert type(caught.value).__name__ == "WrapperRefError" and "change the file when the wrapper line of the release changes" in str(caught.value)


@pytest.mark.parametrize("event, head_ref, body", [
    ("pull_request", "e77/no-twin", "wrapper-ref: feat/declared\n"),
    ("pull_request", "e77/persona-live", ""),
    ("push", "e77/persona-live", ""),
    ("merge_group", "gh-readonly-queue/main/pr-9", ""),
], ids=["a declared branch", "a twin", "a push of a branch with a twin", "the queue"])
def test_a_line_that_ended_is_red_in_every_round_that_can_reach_the_queue(tmp_path, event, head_ref, body):
    with pytest.raises(Exception, match=r"the wrapper line `e77/ended` .* does not exist") as caught:
        _resolve(tmp_path, event, head_ref, body, line_text="e77/ended\n")
    assert type(caught.value).__name__ == "WrapperRefError" and "delete it with ci/engine-candidate.json" in str(caught.value)


def test_a_branch_name_that_is_no_branch_name_is_no_twin_and_no_question(tmp_path):
    (branch, _, _, _), calls = _resolve(tmp_path, "pull_request", "dependabot/pip/x y;rm")
    assert branch == "e77/candidate-2" and "dependabot/pip/x y;rm" not in calls


@pytest.mark.parametrize("text, problem", [
    ("", "exactly one line"),
    ("# only a comment\n", "exactly one line"),
    ("e77/a\ne77/b\n", "exactly one line"),
    ("-bad\n", "not a branch name"),
    ("a b\n", "not a branch name"),
    ("a//b\n", "not a branch name"),
])
def test_the_line_file_holds_exactly_one_branch_name(tmp_path, text, problem):
    mod = _load_script()
    with pytest.raises(mod.WrapperRefError, match=problem):
        mod.read_wrapper_line(_line(tmp_path, text))


def test_the_line_file_reads_one_name_among_comments_and_none_when_it_is_absent(tmp_path):
    mod = _load_script()
    assert mod.read_wrapper_line(_line(tmp_path, "# why\n\ne77/candidate-2\r\n# more\n")) == "e77/candidate-2"
    assert mod.read_wrapper_line(tmp_path / "nowhere") is None


def test_the_line_file_of_this_repository_names_a_branch_and_says_when_to_change_it():
    mod = _load_script()
    path = ROOT / "ci" / "wrapper-line"
    name = mod.read_wrapper_line(path)
    if name is None:      # no release line is open: the rounds try the wrapper's main (the pointer of the line's engine is absent with it)
        assert not path.exists() and not (ROOT / "ci" / "engine-candidate.json").exists()
        return
    assert name != "main"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("#") and "Change this line when the wrapper line of the release changes" in text


def test_the_workflow_gives_the_command_the_branch_and_the_line_file():
    step = next(s for s in yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["wrapper-job-needed"]["steps"]
                if "wrapper_on_this_core.py wrapper-sha" in str(s.get("run", "")))
    assert re.sub(r"\s+", "", step["env"]["HEAD_REF"]) == "${{github.head_ref||github.ref_name}}"
    assert '--head-ref "$HEAD_REF"' in step["run"] and "--line-file ci/wrapper-line" in step["run"]


def test_the_line_file_is_a_file_of_the_job_so_a_change_of_it_runs_the_wrapper_on_the_core():
    spec = importlib.util.spec_from_file_location("wrapper_job_needed_under_test_line", ROOT / "scripts" / "wrapper_job_needed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.decide("pull_request", "e77/x", "", ["ci/wrapper-line"])[0] is True


def test_the_command_says_in_its_summary_which_branch_it_took_and_why(tmp_path, monkeypatch, capsys):
    mod = _load_script()
    calls = []
    monkeypatch.setattr(mod, "_ls_remote_heads", _ls(HEADS, calls))
    out, summary = tmp_path / "out.txt", tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    body = tmp_path / "body.txt"
    body.write_text("A fix.\n", encoding="utf-8")
    assert mod.main(["wrapper-sha", "--event", "pull_request", "--ref-type", "branch", "--body-file", str(body), "--head-ref", "e77/no-twin",
                     "--line-file", str(_line(tmp_path))]) == 0
    assert out.read_text(encoding="utf-8") == f"sha={LINE_SHA}\nmain_sha={MAIN}\nbranch=e77/candidate-2\n"
    text = summary.read_text(encoding="utf-8")
    assert "e77/candidate-2" in text and "wrapper line" in text
    assert capsys.readouterr().out.strip() == LINE_SHA

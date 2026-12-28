"""Does a run have to take the digests of 200,000 seeds? The rules of scripts/wide_judge_needed.py (#419).

tests/test_every_value_of_a_seed_is_held.py holds 2,000 seeds on every leg of the suite; the `wide-judge` job of
ci.yml takes the digests of 200,000 where a value of a seed can move, and `gate` requires it.
What is held here:

  1. A push, a change of the package (`src/`), of its build (`pyproject.toml`), of the judge or of the job needs it; a
     change of the docs, of another test or of another script does not, and says why.
  2. A merge group is decided as a pull request is, from the files between its base and its head.
  3. An event the rule does not know is red, and so is a diff that cannot be read: never "not needed".
  4. ci.yml runs the two `wide` commands where the script says so and nowhere else, and `gate` requires the job's
     success, so a skip is never a pass. The check of the workflow is run on known-bad copies first.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "wide_judge_needed.py"
CI = ROOT / ".github" / "workflows" / "ci.yml"
DECIDED = "steps.decide.outputs.run == 'true'"


def _mod():
    spec = importlib.util.spec_from_file_location("wide_judge_needed_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _repo(tmp_path: Path, changed: list[str]) -> tuple[Path, str, str]:
    """A throwaway repository whose head commit changes ``changed``: (repo, base, head)."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git = ["git", "-c", "user.name=t", "-c", "user.email=t" "@example.invalid"]

    def run(*cmd):
        return subprocess.run(list(cmd), cwd=repo, capture_output=True, text=True, check=True).stdout.strip()

    run(*git, "init", "-q")
    (repo / "keep.txt").write_text("a", encoding="utf-8")
    run(*git, "add", "-A")
    run(*git, "commit", "-q", "-m", "base")
    base = run("git", "rev-parse", "HEAD")
    for rel in changed:
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("b", encoding="utf-8")
    (repo / "keep.txt").write_text("b", encoding="utf-8")
    run(*git, "add", "-A")
    run(*git, "commit", "-q", "-m", "head")
    return repo, base, run("git", "rev-parse", "HEAD")


def _env(tmp_path, base, head, event="pull_request"):
    return dict(os.environ, EVENT=event, BASE_SHA=base, HEAD_SHA=head, GITHUB_OUTPUT=str(tmp_path / "out.txt"),
                GITHUB_STEP_SUMMARY=str(tmp_path / "summary.md"))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _decide(tmp_path, changed, event="pull_request"):
    """The script, run for real on a diff: (exit code, output, summary)."""
    repo, base, head = _repo(tmp_path, changed)
    done = subprocess.run([sys.executable, str(SCRIPT)], cwd=repo, env=_env(tmp_path, base, head, event),
                          capture_output=True, text=True)
    return done.returncode, _read(tmp_path / "out.txt").strip(), _read(tmp_path / "summary.md")


@pytest.mark.parametrize("changed", [["src/invisible_core/prefs.py"], ["src/invisible_core/data/machine/threads.json"],
                                     ["pyproject.toml"], ["tests/_every_value_of_a_seed.py"],
                                     ["tests/test_every_value_of_a_seed_is_held.py"], [".github/workflows/ci.yml"],
                                     ["scripts/wide_judge_needed.py"]])
def test_the_package_its_build_the_judge_and_the_job_need_it(tmp_path, changed):
    code, out, summary = _decide(tmp_path, changed + ["docs/a.md"])
    assert (code, out) == (0, "run=true"), summary
    assert "REQUIRED" in summary and changed[0] in summary


@pytest.mark.parametrize("changed", [["docs/a.md"], ["README.md", "docs/b.md"], ["tests/test_other.py"],
                                     ["scripts/other.py"], ["ci/regressions.json"], ["srcs/x.py"], ["docs/src/x.py"],
                                     ["scripts/tables/sources/x.json"]])
def test_a_change_that_cannot_move_a_value_is_not_needed_with_its_reason(tmp_path, changed):
    """A source of a table moves nothing until the table its script writes from it, under src/, is written again."""
    code, out, summary = _decide(tmp_path, changed)
    assert (code, out) == (0, "run=false")
    assert "not needed" in summary and "nothing in the change" in summary


def test_a_push_needs_it_and_a_merge_group_is_decided_as_a_pull_request(tmp_path):
    assert _decide(tmp_path / "push", ["docs/a.md"], "push")[:2] == (0, "run=true")
    assert _decide(tmp_path / "queue-src", ["src/invisible_core/x.py"], "merge_group")[:2] == (0, "run=true")
    assert _decide(tmp_path / "queue-docs", ["docs/a.md"], "merge_group")[:2] == (0, "run=false")


def test_a_commit_already_judged_is_not_judged_again_by_a_push_or_the_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("REUSED", "true")
    code, out, summary = _decide(tmp_path / "reused", ["src/invisible_core/x.py"], "push")
    assert (code, out) == (0, "run=false") and "reuses it" in summary, summary
    # the queue of a tree a pull request's run judged reuses it too; a pull request is decided from its files whatever the variable says
    code, out, summary = _decide(tmp_path / "queued", ["src/invisible_core/x.py"], "merge_group")
    assert (code, out) == (0, "run=false") and "reuses it" in summary, summary
    assert _decide(tmp_path / "pr", ["src/invisible_core/x.py"], "pull_request")[:2] == (0, "run=true")
    monkeypatch.setenv("REUSED", "false")
    assert _decide(tmp_path / "not-reused", ["docs/a.md"], "push")[:2] == (0, "run=true")


def test_an_event_the_rule_does_not_know_is_red(tmp_path):
    mod = _mod()
    with pytest.raises(mod.UnknownEvent):
        mod.decide("schedule", [])
    code, out, _ = _decide(tmp_path, ["src/invisible_core/x.py"], "schedule")
    assert (code, out) == (1, "")


def test_a_diff_that_cannot_be_read_is_red_not_not_needed(tmp_path):
    repo, _, _ = _repo(tmp_path, [])
    for base, head in (("0" * 40, "1" * 40), ("", "")):
        done = subprocess.run([sys.executable, str(SCRIPT)], cwd=repo, env=_env(tmp_path, base, head),
                              capture_output=True, text=True)
        assert done.returncode == 1 and not (tmp_path / "out.txt").exists(), done.stderr


def test_the_jobs_own_files_exist():
    for rel in _mod().JOB_FILES:
        assert (ROOT / rel).exists(), rel


#: What the pieces and the verdict of the wide judge run, by what is judged.
JUDGES = {"wide": ("tests/_every_value_of_a_seed.py wide-piece wide",
                   "tests/_every_value_of_a_seed.py wide-verdict wide pieces/wide"),
          "wide-as-before": ("tests/_every_value_of_a_seed.py wide-piece wide-as-before",
                             "tests/_every_value_of_a_seed.py wide-verdict wide-as-before pieces/wide-as-before")}


#: Where the decide step takes `REUSED` from: the reuse verdict itself, or the output of the pieces that carries it.
REUSE_SOURCES = ("${{needs.wrapper-job-needed.outputs.reuse-core}}", "${{needs.wide-judge-piece.outputs.reused}}")


def _decides(job: dict) -> list[str]:
    """What keeps a job from running its steps exactly where scripts/wide_judge_needed.py says so."""
    steps = job.get("steps") or []
    out = [] if "if" not in job else ["the job has a condition of its own"]
    decide = [s for s in steps if s.get("id") == "decide"]
    if not decide or "scripts/wide_judge_needed.py" not in str(decide[0].get("run", "")):
        out.append("the job does not decide with scripts/wide_judge_needed.py")
    else:
        env = {k: "".join(str(v).split()) for k, v in (decide[0].get("env") or {}).items()}
        for key, side in (("BASE_SHA", "base"), ("HEAD_SHA", "head")):
            if f"github.event.pull_request.{side}.sha" not in env.get(key, "") or \
                    f"github.event.merge_group.{side}_sha" not in env.get(key, ""):
                out.append(f"{key} is not the pull request's or the merge group's")
        if "github.event_name" not in env.get("EVENT", ""):
            out.append("EVENT is not the event's name")
        if env.get("REUSED", "") not in REUSE_SOURCES:
            out.append("REUSED is not the reuse verdict")
    out += [f"the step {s.get('name') or s.get('run') or s.get('uses')!r} runs whatever the decision"
            for s in steps if s.get("id") != "decide" and "actions/checkout" not in str(s.get("uses", ""))
            and str(s.get("if", "")).strip() != DECIDED]
    return out


def _problems(spec: dict) -> list[str]:
    """What keeps the workflow from judging the 200,000 seeds in pieces where the script says so, and `gate` from
    requiring the one verdict over them."""
    jobs = spec.get("jobs") or {}
    piece, verdict = jobs.get("wide-judge-piece"), jobs.get("wide-judge")
    if not piece or not verdict:
        return [f"ci.yml has no job {name}" for name in ("wide-judge-piece", "wide-judge") if not jobs.get(name)]
    out = [f"wide-judge-piece: {p}" for p in _decides(piece)] + [f"wide-judge: {p}" for p in _decides(verdict)]
    matrix = ((piece.get("strategy") or {}).get("matrix")) or {}
    commands = {j.get("name"): j.get("command") for j in matrix.get("judge") or []}
    if commands != {name: command for name, (command, _) in JUDGES.items()}:
        out.append("the matrix does not judge the two things")
    pieces = matrix.get("piece") or []
    runs = [str(s.get("run", "")) for s in piece.get("steps") or []]
    if set(matrix) != {"judge", "piece"} or pieces != list(range(len(pieces))) or not any(
            "python ${{ matrix.judge.command }} ${{ matrix.piece }} %d " % len(pieces) in run for run in runs):
        out.append("the pieces of the matrix are not the pieces the command cuts")
    if verdict.get("needs") != "wide-judge-piece":
        out.append("wide-judge does not wait for the pieces")
    for name, (_, command) in JUDGES.items():
        if not [s for s in verdict.get("steps") or [] if str(s.get("run", "")).strip() == "python " + command]:
            out.append(f"no step runs {command}")
    if "".join(str((piece.get("outputs") or {}).get("reused", "")).split()) != REUSE_SOURCES[0]:
        out.append("the pieces do not hand the reuse verdict to the verdict job")
    gate = jobs.get("gate") or {}
    for job in ("wide-judge-piece", "wide-judge"):
        if job not in (gate.get("needs") or []):
            out.append(f"gate does not need {job}")
        if 'test "${{ needs.%s.result }}" = "success"' % job not in str(gate.get("steps")):
            out.append(f"gate does not require the success of {job}")
    return out


def _runs(step: dict, command: str) -> bool:
    """A line of the step is exactly the command: `wide` is not found inside `wide-as-before`."""
    return f"python {command}" in [line.strip() for line in str(step.get("run", "")).splitlines()]


def _ci() -> dict:
    return yaml.safe_load(CI.read_text(encoding="utf-8"))


def test_the_check_of_the_workflow_can_fail():
    spec = _ci()

    def broken(change):
        other = copy.deepcopy(spec)
        change(other["jobs"])
        return _problems(other)

    def steps(jobs, job):
        return jobs[job]["steps"]

    assert "gate does not need wide-judge" in broken(lambda j: j["gate"]["needs"].remove("wide-judge"))
    assert "gate does not need wide-judge-piece" in broken(lambda j: j["gate"]["needs"].remove("wide-judge-piece"))
    for job in ("wide-judge-piece", "wide-judge"):
        assert any("runs whatever the decision" in p
                   for p in broken(lambda j: [s.pop("if", None) for s in steps(j, job)]))
        assert f"{job}: the job has a condition of its own" in broken(lambda j: j[job].update({"if": "false"}))
        assert f"{job}: BASE_SHA is not the pull request's or the merge group's" in broken(
            lambda j: next(s for s in steps(j, job) if s.get("id") == "decide")["env"].update(
                BASE_SHA="${{ github.event.pull_request.base.sha }}"))
        assert f"{job}: REUSED is not the reuse verdict" in broken(
            lambda j: next(s for s in steps(j, job) if s.get("id") == "decide")["env"].update(REUSED="true"))
        assert broken(lambda j: j.pop(job)) == [f"ci.yml has no job {job}"]
    assert "the pieces do not hand the reuse verdict to the verdict job" in broken(lambda j: j["wide-judge-piece"].pop("outputs"))
    for kept in (lambda j: j["wide-judge-piece"]["strategy"]["matrix"]["piece"].pop(),
                 lambda j: j["wide-judge-piece"]["strategy"]["matrix"].update(exclude=[{"piece": 0}])):
        assert broken(kept) == ["the pieces of the matrix are not the pieces the command cuts"]
    assert broken(lambda j: j["wide-judge-piece"]["strategy"]["matrix"]["judge"].pop(0)) == [
        "the matrix does not judge the two things"]
    assert broken(lambda j: j["wide-judge"].pop("needs")) == ["wide-judge does not wait for the pieces"]
    for _, command in JUDGES.values():
        assert broken(lambda j: j["wide-judge"].update(
            steps=[s for s in steps(j, "wide-judge") if command not in str(s.get("run", ""))])) == [
                f"no step runs {command}"]


def test_ci_runs_wide_where_the_script_says_and_gate_requires_it():
    assert _problems(_ci()) == []


@pytest.fixture
def small(monkeypatch):
    """The judges of the 200,000 seeds over 20 seeds in 4 intervals of 5."""
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    import _every_value_of_a_seed as judge
    for name, value in (("WIDE_SEEDS", 20), ("INTERVAL", 5), ("INTERVALS", 4)):
        monkeypatch.setattr(judge, name, value)
    return judge


def _pieces(judge, folder: Path, pieces: int = 3) -> Path:
    folder.mkdir()
    for piece in range(pieces):
        judge.write_record(folder / f"{piece}.json", "wide",
                           judge.wide_intervals("wide", judge.piece_of(piece, pieces), jobs=1))
    return folder


def test_the_pieces_give_the_digests_of_every_interval_in_order(small, tmp_path):
    seeds = small._seeds(20)[:20]
    by_interval = [small.digests(seeds[i:i + 5]) for i in range(0, 20, 5)]
    want = {surface: hashlib.sha256(b"".join(bytes.fromhex(d[surface]) for d in by_interval)).hexdigest()
            for surface in by_interval[0]}
    for pieces in (1, 3, 4):
        folder = _pieces(small, tmp_path / str(pieces), pieces)
        assert small.joined(small.covered(folder, "wide")) == want


@pytest.mark.parametrize("pieces", (1, 5, 20))
def test_the_pieces_take_every_interval_once(pieces):
    sys.path.insert(0, str(ROOT / "tests"))
    try:
        import _every_value_of_a_seed as judge
    finally:
        sys.path.remove(str(ROOT / "tests"))
    assert (judge.WIDE_SEEDS, judge.INTERVAL * judge.INTERVALS) == (200_000, 200_000)
    assert [i for piece in range(pieces) for i in judge.piece_of(piece, pieces)] == list(range(judge.INTERVALS))


def _rewrite(path: Path, change) -> None:
    record = json.loads(path.read_text(encoding="ascii"))
    change(record)
    path.write_text(json.dumps(record), encoding="ascii")


@pytest.mark.parametrize("change, message", [
    (lambda folder: (folder / "1.json").unlink(), "missing"),
    (lambda folder: (folder / "again.json").write_bytes((folder / "1.json").read_bytes()), "judged twice"),
    (lambda folder: _rewrite(folder / "1.json", lambda r: r["intervals"].update({"9": r["intervals"]["1"]})), "unknown"),
    (lambda folder: _rewrite(folder / "1.json", lambda r: r["intervals"]["1"].update(seeds=4)), "did not judge"),
    (lambda folder: _rewrite(folder / "1.json", lambda r: r.update(judged="invariants")), "judged invariants, not wide"),
], ids=["a gap", "twice", "beyond the seeds", "fewer seeds", "another judge"])
def test_the_verdict_is_red_unless_every_seed_is_judged_once(small, tmp_path, change, message):
    folder = _pieces(small, tmp_path / "pieces")
    change(folder)
    with pytest.raises(SystemExit, match=message):
        small.covered(folder, "wide")

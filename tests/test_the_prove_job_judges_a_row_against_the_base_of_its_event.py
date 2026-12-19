"""The job `regressions-prove` of ci.yml judges the rows of an event against the registry at the BASE OF THAT EVENT, and says which pull request an event is.

The proof of a row (the script `ci_regressions.py prove`, read from origin/main) is only as good as the registry it takes as "what main already has": a row is new
against that registry, and a row that is new but carries another pull request is not born in this event. So the job must give the script the base of the event:

  * a pull request: `origin/<base branch>` (fetched), and `--event-pr "$GITHUB_REPOSITORY#<number>"`;
  * the merge queue: the `base_sha` of the group, and `--event-pr` from the branch of the group (`gh-readonly-queue/<base>/pr-<N>-<sha>`; a name with no number is red);
  * a push (main, or a branch round that branch.yml calls: the event stays `push`): the commit before the push, no `--event-pr`; a push that creates a branch has no
    such commit and the step says that nothing was proved here and ends green; the commit before the push missing from the history is red. No workflow of the repository
    starts this job on a tag (ci.yml pushes only `main`, branch.yml ignores tags), so the step has no case for a tag;
  * any other event is red;
  * the judge stays origin/main's: a checker with no line that starts `def prove(` or `PROVE_RULE = ` (a comment that names them does not count) leaves "nothing to
    prove" for a change that adds no row, and is red for one that does.

The job reads what `gh` needs (`actions`, `checks`, `pull-requests`: read) and the step has `GH_TOKEN`; branch.yml, which calls ci.yml for a branch with no pull request, gives
the calling job at least those permissions (a called workflow cannot have more than its caller gives it). The workflow is read as data (yaml); the step is also run by bash on a
toy repository with a stand-in checker that prints what it was given. No network: the "origin" is a local bare repository.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
BRANCH = ROOT / ".github" / "workflows" / "branch.yml"
REPO = "oss-invisible/core"
STEP_NAME = "prove the rows this event adds, on the parent of their fix"
ZEROS = "0" * 40

# A checker that has the two marks the job looks for, and prints what the job gave it.
STUB_JUDGE = '''PROVE_RULE = "stand-in"
import sys


def prove():
    pass


argv = sys.argv[1:]
print("STUB ARGV: " + " ".join(argv))
print("STUB REGISTRY: " + open(argv[argv.index("--main-registry") + 1], encoding="utf-8").read().strip())
'''
STUB_WITHOUT_RULE = "import sys\nprint('STUB: a checker of main with no prove')\nsys.exit(0)\n"


def _spec():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _job(spec):
    return spec["jobs"]["regressions-prove"]


def _step(spec):
    return next(s for s in _job(spec)["steps"] if s.get("name") == STEP_NAME)


def job_problems(spec) -> list[str]:
    """What is wrong with the way a parsed ci.yml sets the base of the event; an empty list is a job that does it."""
    out = []
    job = _job(spec)
    perms = job.get("permissions") or {}
    for need in ("contents", "actions", "checks", "pull-requests"):
        if perms.get(need) != "read":
            out.append("the job has no `permissions: %s: read` (permissions)" % need)
    step = next((s for s in job["steps"] if s.get("name") == STEP_NAME), None)
    if step is None:
        return out + ["the job has no step `%s`" % STEP_NAME]
    env, run = step.get("env") or {}, step["run"]
    if env.get("GH_TOKEN") != "${{ github.token }}":
        out.append("the step has no GH_TOKEN: ${{ github.token }} (GH_TOKEN)")
    for name, expr in (("EVENT", "github.event_name"), ("BASE_REF", "github.base_ref"), ("PR_NUMBER", "github.event.pull_request.number"),
                       ("BEFORE", "github.event.before"), ("QUEUE_BASE_SHA", "github.event.merge_group.base_sha"),
                       ("QUEUE_HEAD_REF", "github.event.merge_group.head_ref")):
        if env.get(name) != "${{ %s }}" % expr:
            out.append("the step does not read %s from %s (the base of the event)" % (name, expr))
    if "--start-list" in run:
        out.append("the core has no start list: the step passes --start-list")
    for part, why in (('git show origin/main:scripts/ci_regressions.py', "the judge is read from origin/main"),
                      ("grep -Eq '^PROVE_RULE = '", "a checker with no line that starts PROVE_RULE = is not a judge of this rule (a comment is no rule)"),
                      ("grep -Eq '^def prove\\('", "a checker with no line that starts def prove( is not a judge (a comment is no mode)"),
                      ('base="origin/$BASE_REF"', "a pull request is judged against its base branch"),
                      ('--event-pr "$GITHUB_REPOSITORY#$PR_NUMBER"', "a pull request passes its own number"),
                      ('base="$QUEUE_BASE_SHA"', "a merge group is judged against the base of the group"),
                      ('base="$BEFORE"', "a push is judged against the commit before it"),
                      ('git show "$base:ci/regressions.json"', "the registry the rows are new against is the one at the base of the event"),
                      ('a new branch has no event base: nothing was proved here, its rows are judged in the pull request that opens it',
                       "a push that creates a branch says that it proved nothing and why")):
        if part not in run:
            out.append("the step lacks `%s`: %s" % (part, why))
    if "REF_TYPE" in run or "REF_TYPE" in env or "a tag" in run:
        out.append("the step has a case for a tag: no workflow starts this job on a tag, so the case is dead text (tag)")
    if "git show origin/main:ci/regressions.json" in run:
        out.append("the step reads the registry of origin/main as the base of every event")
    if run.count("--event-pr") != 2:
        out.append("--event-pr is passed by the pull request and by the merge group, and by no other event")
    return out


def test_the_job_gives_the_script_the_base_of_the_event_and_the_token_to_read_the_pull_requests():
    assert job_problems(_spec()) == []
    assert "if" not in _job(_spec()), "the job always runs, so the gate never reads a skip as a pass"
    on = _spec().get("on", _spec().get(True))
    assert "pull_request" in on and "merge_group" in on and "push" in on


def test_a_job_that_lacks_a_part_of_the_base_of_the_event_is_red():
    for what, mutate, expected in (
        ("the permission of the checks", lambda s: _job(s)["permissions"].pop("checks"), "checks: read"),
        ("the permission of the pull requests", lambda s: _job(s)["permissions"].pop("pull-requests"), "pull-requests: read"),
        ("the token", lambda s: _step(s)["env"].pop("GH_TOKEN"), "GH_TOKEN"),
        ("the event", lambda s: _step(s)["env"].pop("EVENT"), "EVENT"),
        ("the base branch", lambda s: _step(s).__setitem__("run", _step(s)["run"].replace('base="origin/$BASE_REF"', 'base="origin/main"')), "pull request is judged"),
        ("the registry of the base", lambda s: _step(s).__setitem__("run", _step(s)["run"].replace('git show "$base:ci/regressions.json"', "git show origin/main:ci/regressions.json")),
         "registry the rows are new against"),
        ("the rule of the judge", lambda s: _step(s).__setitem__("run", _step(s)["run"].replace("grep -Eq '^PROVE_RULE = '", "true")), "PROVE_RULE"),
        ("the anchor of the mode of the judge", lambda s: _step(s).__setitem__("run", _step(s)["run"].replace("grep -Eq '^def prove\\('", 'grep -q "def prove("')),
         "def prove("),
        ("a case for a tag", lambda s: _step(s)["env"].__setitem__("REF_TYPE", "${{ github.ref_type }}"), "case for a tag"),
    ):
        spec = _spec()
        mutate(spec)
        problems = job_problems(spec)
        assert any(expected in p for p in problems), "the job without %s is not red on %r: %r" % (what, expected, problems)


def branch_problems(branch_spec, spec) -> list[str]:
    """What the job that branch.yml uses to call ci.yml lacks of the permissions the job `regressions-prove` declares; an empty list is a union that holds."""
    given = branch_spec["jobs"]["ci"].get("permissions") or {}
    return ["branch.yml: the job `ci` has no `permissions: %s: %s` that `regressions-prove` declares" % (k, v)
            for k, v in (_job(spec).get("permissions") or {}).items() if given.get(k) != v]


def test_the_branch_round_gives_ci_the_permissions_of_the_prove_job():
    branch = yaml.safe_load(BRANCH.read_text(encoding="utf-8"))
    assert branch_problems(branch, _spec()) == []
    for need in ("actions", "checks", "pull-requests"):
        mutated = yaml.safe_load(BRANCH.read_text(encoding="utf-8"))
        mutated["jobs"]["ci"]["permissions"].pop(need)
        assert branch_problems(mutated, _spec()) == ["branch.yml: the job `ci` has no `permissions: %s: read` that `regressions-prove` declares" % need]


# The step itself, run by bash on a toy repository: what the stand-in checker is given, event by event.


@pytest.fixture
def judged(tmp_path):
    bash = shutil.which("bash")
    if bash is None:
        pytest.fail("the job runs its step with bash: this test needs it")
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(origin)], check=True)
    work = tmp_path / "work"
    work.mkdir()
    ident = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@users.noreply.github.com",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@users.noreply.github.com"}

    def git(*args):
        return subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=work, env=ident, capture_output=True, text=True, check=True).stdout.strip()

    def put(rel, text):
        path = work / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(message):
        git("add", "-A")
        git("commit", "-q", "-m", message)
        return git("rev-parse", "HEAD")

    def build(*, judge):
        """origin/main (registry MAIN, the judge), origin/dev (registry BASE), a commit before (registry BEFORE) and a topic branch (registry HEAD)."""
        git("init", "-q", "-b", "main")
        git("remote", "add", "origin", str(origin))
        put("scripts/ci_skips.py", "# stand-in\n")
        put("ci/regressions.json", '[{"test": "BEFORE"}]')
        put("scripts/ci_regressions.py", judge)
        before = commit("before")
        git("checkout", "-q", "-b", "dev")
        put("ci/regressions.json", '[{"test": "BASE"}]')
        commit("base")
        git("checkout", "-q", "main")
        put("ci/regressions.json", '[{"test": "MAIN"}]')
        commit("main")
        git("checkout", "-q", "-b", "topic")
        put("ci/regressions.json", '[{"test": "HEAD"}]')
        commit("head")
        git("push", "-q", "origin", "main", "dev")
        git("fetch", "-q", "origin")
        return before

    def run(event, **env):
        script = tmp_path / "step.sh"
        script.write_text(_step(_spec())["run"], encoding="utf-8", newline="\n")
        (tmp_path / "runner").mkdir(exist_ok=True)
        full = {**os.environ, "RUNNER_TEMP": str(tmp_path / "runner"), "GITHUB_REPOSITORY": REPO, "PROVE_OS": "linux", "EVENT": event,
                "BASE_REF": "", "PR_NUMBER": "", "BEFORE": "", "QUEUE_BASE_SHA": "", "QUEUE_HEAD_REF": "",
                "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"], **env}
        return subprocess.run([bash, str(script)], cwd=work, env=full, capture_output=True, text=True, timeout=300)

    def head():
        return git("rev-parse", "HEAD")

    return build, run, head


def test_a_pull_request_is_judged_against_its_base_branch_and_names_its_number(judged):
    build, run, head = judged
    build(judge=STUB_JUDGE)
    out = run("pull_request", BASE_REF="dev", PR_NUMBER="7")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "--event-pr %s#7" % REPO in out.stdout and "STUB REGISTRY: " + '[{"test": "BASE"}]' in out.stdout, out.stdout


def test_a_merge_group_is_judged_against_the_base_of_the_group_and_names_the_number_in_its_branch(judged):
    build, run, head = judged
    before = build(judge=STUB_JUDGE)
    head = "refs/heads/gh-readonly-queue/main/pr-12-" + "a" * 40
    out = run("merge_group", QUEUE_BASE_SHA=before, QUEUE_HEAD_REF=head)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "--event-pr %s#12" % REPO in out.stdout and "STUB REGISTRY: " + '[{"test": "BEFORE"}]' in out.stdout, out.stdout
    nameless = run("merge_group", QUEUE_BASE_SHA=before, QUEUE_HEAD_REF="refs/heads/gh-readonly-queue/main/something")
    assert nameless.returncode == 1 and "has no pull request number" in nameless.stdout and "STUB" not in nameless.stdout, nameless.stdout


def test_a_push_is_judged_against_the_commit_before_it_and_has_no_pull_request(judged):
    build, run, head = judged
    before = build(judge=STUB_JUDGE)
    out = run("push", BEFORE=before)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "--event-pr" not in out.stdout and "STUB REGISTRY: " + '[{"test": "BEFORE"}]' in out.stdout, out.stdout
    gone = run("push", BEFORE="1" * 40)
    assert gone.returncode == 1 and "is not in the history" in gone.stdout and "STUB" not in gone.stdout, gone.stdout


def test_a_push_that_creates_a_branch_has_no_event_base_and_says_so(judged):
    build, run, head = judged
    build(judge=STUB_JUDGE)
    out = run("push", BEFORE=ZEROS)
    assert out.returncode == 0, out.stdout + out.stderr
    assert ("a new branch has no event base: nothing was proved here, its rows are judged in the pull request that opens it" in out.stdout
            and "STUB" not in out.stdout), out.stdout


def test_no_workflow_starts_the_prove_job_on_a_tag_so_the_step_has_no_case_for_one():
    """The case of a tag was dead text: ci.yml pushes only `main` and is called by branch.yml, which ignores tags, and the only other workflow that starts on a
    tag (publish.yml) does not call ci.yml. The step has no REF_TYPE and no sentence about a tag."""
    ci, branch = _spec(), yaml.safe_load(BRANCH.read_text(encoding="utf-8"))
    ci_on, branch_on = ci.get("on", ci.get(True)), branch.get("on", branch.get(True))
    assert ci_on["push"] == {"branches": ["main"]}, "a push trigger of ci.yml that reaches a tag brings the case of a tag back"
    assert "tags" not in branch_on["push"] and "tags-ignore" not in branch_on["push"] and "branches-ignore" in branch_on["push"], (
        "branch.yml starts on branches only (a `branches-ignore` filter alone never matches a tag)")
    publish = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
    assert "workflows/ci.yml" not in publish, "publish.yml calls ci.yml: a tag then reaches the prove job"
    step = _step(ci)
    assert "REF_TYPE" not in (step.get("env") or {}) and "REF_TYPE" not in step["run"] and "a tag" not in step["run"]


def test_an_event_with_no_base_is_red(judged):
    build, run, head = judged
    build(judge=STUB_JUDGE)
    out = run("schedule")
    assert out.returncode == 1 and "has no base for the registry" in out.stdout and "STUB" not in out.stdout, out.stdout


def test_a_judge_without_the_rule_proves_nothing_and_a_row_is_refused(judged):
    """The judge is origin/main's: with no PROVE_RULE a change that adds no row has nothing to prove, and one that adds a row is red."""
    build, run, head = judged
    build(judge=STUB_WITHOUT_RULE)
    added = run("pull_request", BASE_REF="dev", PR_NUMBER="7")
    assert added.returncode == 1 and "a row cannot be proved before main's checker can prove it" in added.stdout and "STUB ARGV" not in added.stdout, added.stdout
    # The commit before the push is the head itself: its registry is the head's, so no row is added.
    same = run("push", BEFORE=head())
    assert same.returncode == 0 and "this change adds no row, nothing to prove" in same.stdout, same.stdout

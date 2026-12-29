"""Every workflow that checks a repository out ends a git transfer that stands still or crawls.

actions/checkout tries a failed fetch again, but a fetch the server never answers, or answers very slowly, does not fail: it holds its job until the
time limit of the job. The two variables in an `env` block make git give such a transfer up (under LIMIT bytes a second for TIME seconds), and the
retry starts. In 5000 fetches measured on the runners, 14 crawled, 70 to 140 kB/s on average, so what the two say depends on the job:

- a job of ten minutes or less would not survive a crawl, so it gives up under 500 kB/s for 20 s (a healthy fetch of an ordinary repository is never
  there for 5 s);
- a longer job lets a slow fetch finish, and gives up only one that would not: under 50 kB/s for 60 s;
- a job that takes something very large waits longer, because a healthy transfer of that size says nothing for up to a minute: under 50 kB/s for
  120 s. Those are the jobs that rebuild the engine's tree (`engine.py materialize` downloads a tag of Firefox) and the checkouts with a `filter:`
  (a history too large to take whole).

The `env` of the workflow says the second, and a job of another kind says its own in its `env`. One job cannot: `published-names` is fixed whole, the
same in every repository and with no `env`, by its own test, so while it is that job it keeps the limits of the workflow. A reusable workflow of
another repository runs with its own `env`, not the one of the workflow that calls it, so its file needs the limits too: each one we call is held
here as it is at the commit we call (tests/pinned/, with its git blob id) and read like our own. The time limit of every job
that checks out holds the worst case: three attempts that all stand still, and its own work. A git command of a `run` step that fetches blobs by
itself (a checkout in a partial clone) is not tried again by anything, so its step tries it three times, and the third try ends only a transfer that
stands still (under 1000 B/s): a runner can be slower than 50 kB/s for a whole fetch, and three tries cut alike would end none.

The limits watch the transfer only: a connection that never gets through the handshake is not ended by them. What git does at these values is tried
against a slow server by the test of the same name of invisible_playwright: no test here waits on seconds.
"""
from __future__ import annotations

import copy
import hashlib
import re
from pathlib import Path

import yaml

from _published_names_job import JOB as PINNED_WHOLE  # the job every repository has as it is, with no `env`
from _published_names_job import jobs as job_texts

GITHUB = Path(__file__).resolve().parents[1] / ".github"
WORKFLOWS = GITHUB / "workflows"

# (bytes a second, seconds)
SHORT_CEILING_MIN = 10
SHORT = (500000, 20)
LONG = (50000, 60)
VERY_LARGE = (50000, 120)
NAMES = ("GIT_HTTP_LOW_SPEED_LIMIT", "GIT_HTTP_LOW_SPEED_TIME")
# actions/checkout (src/retry-helper.ts at the commits we pin): 3 attempts, a wait of 10 to 20 s before each of the last two.
ATTEMPTS, WAITS = 3, 2 * 20
# What is left for the job itself: the five-minute jobs that check out take 5 to 15 s.
MARGIN = 60
# any way of saying the limits to git: the two variables, or the two settings they stand for
SAYS_A_LIMIT = re.compile(r"GIT_HTTP_LOW_SPEED|lowspeed(?:limit|time)", re.IGNORECASE)
UNSET = "unset " + " ".join(NAMES)
SUITE_OF_THE_PACKAGE = 'python -m pytest "@'

# The reusable workflows of another repository we call, each held here as it is at the commit our callers pin.
# target -> (that commit, the git blob id of the file at it, the copy under tests/pinned)
PINNED = Path(__file__).resolve().parent / "pinned"
REUSABLE = {
    "oss-invisible/playwright/.github/workflows/linux-deps.yml": ("634951419f99e72bb7cf1d49fe105a8b38c938b5",
                                                                  "723acc23e2589f29c68edea6de47d3742cffe90c", "playwright-linux-deps.yml"),
}
REMOTE_CALL = re.compile(r"(?m)^    uses: (?!\./)([^@\s]+/\.github/workflows/[^@\s]+)@([0-9a-f]{40})")


def every_workflow() -> dict:
    return {path.name: path.read_text(encoding="utf-8") for path in sorted(WORKFLOWS.glob("*.yml"))}


def every_action() -> dict:
    return {path.parent.name: path.read_text(encoding="utf-8") for path in sorted((GITHUB / "actions").glob("*/action.yml"))}


def _checks_out(job: dict) -> list:
    return [step for step in job.get("steps") or [] if str(step.get("uses", "")).startswith("actions/checkout@")]


def _runs(job: dict) -> str:
    return "\n".join(str(step.get("run", "")) for step in job.get("steps") or [])


def _ceiling(job: dict) -> int | None:
    """The shortest time limit in minutes a job can run under (360 where it says none), None where what it says has no number."""
    said = job.get("timeout-minutes", 360)
    minutes = [int(n) for n in re.findall(r"\d+", str(said))]
    return min(minutes) if minutes else None


def limits_of(doc: dict, job: dict) -> tuple:
    """The (bytes a second, seconds) git has in this job: what the job says, over what the workflow says."""
    said = {**(doc.get("env") or {}), **(job.get("env") or {})}
    return tuple(int(said[name]) if str(said.get(name, "")).isdigit() else None for name in NAMES)


def _very_large(job: dict) -> bool:
    filtered = any("filter" in (step.get("with") or {}) for step in _checks_out(job))
    return filtered or bool(re.search(r"(?m)^[^#\n]*\bengine\.py materialize\b", _runs(job)))


def wrong_limits(docs: dict) -> list:
    """`file / job` of every job that checks out without the limits of its kind, or whose time limit does not hold them."""
    out = []
    for name, text in docs.items():
        doc = yaml.safe_load(text)
        for job_name, job in (doc.get("jobs") or {}).items():
            if not _checks_out(job):
                continue
            ceiling = _ceiling(job)
            pinned = bool(PINNED_WHOLE.fullmatch(job_texts(text).get(job_name, "")))
            wanted = VERY_LARGE if _very_large(job) else SHORT if ceiling is not None and ceiling <= SHORT_CEILING_MIN and not pinned else LONG
            if ceiling is None or limits_of(doc, job) != wanted or ATTEMPTS * wanted[1] + WAITS + MARGIN > ceiling * 60:
                out.append("%s / %s" % (name, job_name))
    return sorted(out)


def called_elsewhere(docs: dict) -> list:
    """(`owner/repo/.github/workflows/x.yml`, commit) of the reusable workflows of another repository that the jobs call."""
    return sorted({found for text in docs.values() for found in REMOTE_CALL.findall(text)})


def unbounded_elsewhere(docs: dict, copies: dict) -> list:
    """`target@commit` of every reusable workflow of another repository we call whose file, at that commit, is not held here or has a job that checks
    out without the limits of its kind. `copies` is {target: (commit of the copy, its text)}."""
    out = []
    for target, commit in called_elsewhere(docs):
        held = copies.get(target)
        if held is None or held[0] != commit or wrong_limits({target: held[1]}):
            out.append("%s@%s" % (target, commit))
    return out


def _blob_id(data: bytes) -> str:
    data = data.replace(b"\r\n", b"\n")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _strings(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)
    else:
        yield str(node)


def _without_the_unset(doc: dict) -> dict:
    """The document without the one line that takes the limits away: the one in the step that runs the suite of the package, which reads them."""
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            run = str(step.get("run", ""))
            if SUITE_OF_THE_PACKAGE in run:
                step["run"] = "\n".join(line for line in run.splitlines() if line.strip() != UNSET)
    return doc


def _without_the_patient_try(doc: dict) -> dict:
    """The document without the line that makes the third try of a loop of retries patient."""
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if "run" in step:
                step["run"] = TRIED.sub(lambda loop: PATIENT.sub("", loop.group(0)), str(step["run"]))
    return doc


def set_elsewhere(docs: dict) -> list:
    """The files that say a limit outside the `env` of the workflow and of its jobs: a step or a command would undo what the test reads. The line
    that makes the third try of a loop of retries patient is not one."""
    out = []
    for name, text in docs.items():
        doc = _without_the_patient_try(_without_the_unset(copy.deepcopy(yaml.safe_load(text))))
        doc.pop("env", None)
        for job in (doc.get("jobs") or {}).values():
            job.pop("env", None)
        if any(SAYS_A_LIMIT.search(value) for value in _strings(doc)):
            out.append(name)
    return sorted(out)


def test_every_workflow_that_checks_out_ends_a_stalled_fetch():
    docs = every_workflow()
    loaded = {name: yaml.safe_load(text) for name, text in docs.items()}
    checking = [(name, job) for name, doc in loaded.items() for job in (doc.get("jobs") or {}).values() if _checks_out(job)]
    assert "publish.yml" in {name for name, _ in checking}, checking
    ceilings = [_ceiling(job) for _, job in checking]
    assert min(ceilings) <= SHORT_CEILING_MIN < max(ceilings) and any(_very_large(job) for _, job in checking), "every kind of job is there to be read"
    # guard.yml is rewritten by core#559, which adds the two variables there: that change removes its name from this list, and the list is empty from
    # then on. No other job may be named.
    assert wrong_limits(docs) == ["guard.yml / guard"]
    assert set_elsewhere(docs) == []
    assert set_elsewhere(every_action()) == []


def test_no_job_that_checks_out_lets_a_fetch_crawl_until_its_time_limit():
    """A fetch the server answers slowly never falls under 1000 B/s, so that limit never ended it: it held its job until the time limit, and nothing
    tried it again. The slowest crawls measured on the runners go from 24 to 156 kB/s."""
    crawling = []
    for name, text in every_workflow().items():
        doc = yaml.safe_load(text)
        for job_name, job in (doc.get("jobs") or {}).items():
            # guard.yml: rewritten by core#559, see the test above
            if _checks_out(job) and name != "guard.yml" and (limits_of(doc, job)[0] or 0) < LONG[0]:
                crawling.append("%s / %s" % (name, job_name))
    assert crawling == []


def test_every_workflow_of_another_repository_that_we_call_ends_a_stalled_fetch():
    docs = every_workflow()
    assert called_elsewhere(docs), "no reusable workflow of another repository is called: this test reads nothing"
    copies = {}
    for target, (commit, blob, name) in REUSABLE.items():
        data = (PINNED / name).read_bytes()
        assert _blob_id(data) == blob, "tests/pinned/%s is not the file at %s: copy it again byte for byte from that commit" % (name, commit)
        copies[target] = (commit, data.decode("utf-8").replace("\r\n", "\n"))
    assert "actions/checkout@" in copies["oss-invisible/playwright/.github/workflows/linux-deps.yml"][1]
    assert unbounded_elsewhere(docs, copies) == []


def _env(indent: str, limits: tuple) -> str:
    return "%senv:\n" % indent + "".join('%s  %s: "%d"\n' % (indent, name, value) for name, value in zip(NAMES, limits))


def _job(name: str, minutes, limits: tuple | None = None, more: str = "", taken: str = "") -> str:
    said = "  %s:\n" % name + ("    timeout-minutes: %s\n" % minutes if minutes else "")
    return said + (_env("    ", limits) if limits else "") + "    steps:\n      - uses: actions/checkout@0000\n" + taken + more


def test_a_workflow_without_the_limits_is_named():
    filtered = "        with:\n          filter: tree:0\n"
    rebuilt = "      - run: python series/tools/engine.py materialize --into engine\n"
    docs = {"w.yml": "on: push\n" + _env("", LONG) + "jobs:\n" + _job("short", 5, SHORT) + _job("short-as-long", 5) + _job("ten", 10, SHORT)
                     + _job("eleven", 11) + _job("long-as-short", 30, SHORT) + _job("none", None)
                     + _job("either", "${{ inputs.x && 95 || 5 }}", SHORT) + _job("unread", "${{ matrix.m }}")
                     + _job("filtered", 10, VERY_LARGE, taken=filtered) + _job("filtered-as-short", 10, SHORT, taken=filtered)
                     + _job("rebuilt", 35, VERY_LARGE, more=rebuilt) + _job("rebuilt-as-long", 35, more=rebuilt)
                     + _job("too-short-for-it", 6, VERY_LARGE, more=rebuilt),
            "bare.yml": "on: push\njobs:\n" + _job("long", 30) + _job("short", 5, SHORT),
            "half.yml": "on: push\nenv:\n  GIT_HTTP_LOW_SPEED_TIME: \"60\"\njobs:\n" + _job("long", 30),
            "no-checkout.yml": "on: push\njobs:\n  a:\n    steps:\n      - run: echo\n",
            "old.yml": "on: push\n" + _env("", (1000, 60)) + "jobs:\n" + _job("long", 30)}
    assert wrong_limits(docs) == ["bare.yml / long", "half.yml / long", "old.yml / long", "w.yml / filtered-as-short", "w.yml / long-as-short",
                                  "w.yml / rebuilt-as-long", "w.yml / short-as-long", "w.yml / too-short-for-it", "w.yml / unread"]


def test_a_called_workflow_without_the_limits_is_named():
    sha, other = "a" * 40, "b" * 40
    at = "o/r/.github/workflows/%s.yml"
    call = "on: push\njobs:\n  a:\n    uses: o/r/.github/workflows/%s.yml@%s\n"
    docs = {"w.yml": call % ("bare", sha), "x.yml": call % ("bound", sha), "y.yml": call % ("stale", other), "z.yml": call % ("unheld", sha)}
    bare = "on: workflow_call\njobs:\n" + _job("debs", 20)
    bound = "on: workflow_call\n" + _env("", LONG) + "jobs:\n" + _job("debs", 20)
    copies = {at % "bare": (sha, bare), at % "bound": (sha, bound), at % "stale": (sha, bound)}
    assert unbounded_elsewhere(docs, copies) == ["%s@%s" % (at % "bare", sha), "%s@%s" % (at % "stale", other), "%s@%s" % (at % "unheld", sha)]


def test_the_job_of_the_published_names_keeps_the_limits_of_the_workflow_while_it_is_that_job():
    pinned = ("  names:\n    runs-on: ubuntu-latest\n    timeout-minutes: 5\n    permissions:\n      contents: read\n      pull-requests: read\n"
              "    steps:\n      - uses: actions/checkout@%s\n        with:\n          fetch-depth: 0\n          persist-credentials: false\n"
              "      - uses: oss-invisible/core/.github/actions/published-names@%s\n        with:\n          key: ${{ secrets.INVISIBLE_NAMES_KEY }}\n"
              % ("0" * 40, "1" * 40))
    head = "on: push\n" + _env("", LONG) + "jobs:\n"
    assert wrong_limits({"p.yml": head + pinned}) == []
    # with one step more it is not the job that is fixed, and its time limit decides again
    assert wrong_limits({"p.yml": head + pinned + "      - run: echo\n"}) == ["p.yml / names"]


def test_a_limit_said_in_a_step_or_taken_away_by_a_command_is_named():
    plain = "on: push\n" + _env("", LONG) + "jobs:\n" + _job("long", 30)
    step = {"by-a-command": "      - run: export GIT_HTTP_LOW_SPEED_LIMIT=0\n",
            "by-a-setting": "      - run: git -c http.lowSpeedLimit=0 fetch origin\n",
            "by-the-env-file": '      - run: echo "GIT_HTTP_LOW_SPEED_TIME=0" >> "$GITHUB_ENV"\n',
            "by-its-env": "      - run: echo\n        env:\n          GIT_HTTP_LOW_SPEED_LIMIT: '1'\n",
            "unset-elsewhere": "      - run: %s\n" % UNSET,
            "unset-in-the-suite": "      - run: |\n          %s\n          python -m pytest \"@args\"\n" % UNSET,
            "more-in-the-suite": "      - run: |\n          export GIT_HTTP_LOW_SPEED_TIME=0\n          python -m pytest \"@args\"\n"}
    docs = {name: plain + added for name, added in step.items()}
    docs["plain"] = plain
    assert set_elsewhere(docs) == sorted(set(step) - {"unset-in-the-suite"})


# A checkout in a partial clone fetches the blobs it brings in, and nothing tries that fetch again.
PARTIAL = re.compile(r"(?m)^[^#\n]*\s--filter[= ]")
BRINGS_BLOBS = re.compile(r"(?m)^[^#\n]*\bgit\s+(?:-C\s+(?P<into>\S+)\s+|-c\s+\S+\s+|--\S+\s+)*(?:checkout|switch|reset|merge|sparse-checkout\s+(?:add|reapply))\b")
# a directory the job names to git and fetches whole: a checkout there brings in what that fetch already took
FETCHED = re.compile(r"(?m)^[^#\n]*\bgit\s+-C\s+(\S+)\s+(?:fetch|clone)\b(.*)$")
# the one line that lowers the limit for the third try of such a loop, and no other line says a limit in a step
PATIENT = re.compile(r"(?m)^[ \t]*if \[ \$attempt = 3 \]; then export GIT_HTTP_LOW_SPEED_LIMIT=1000; fi\n")
TRIED = re.compile(r"(?m)^[ \t]*for attempt in 1 2 3; do\n(?:" + PATIENT.pattern.removeprefix("(?m)^") + r")?[ \t]*git [^\n;|&]*&& break\n"
                   r"[ \t]*\[ \"\$attempt\" -lt 3 \] \|\| exit 1\n[ \t]*sleep \d+\n[ \t]*done$")


def tried_once(docs: dict) -> list:
    """`file / job` of every job with a command that fetches blobs after a partial fetch and is not tried three times, red after the third."""
    out = []
    for name, text in docs.items():
        for job_name, job in (yaml.safe_load(text).get("jobs") or {}).items():
            run = _runs(job)
            partial = PARTIAL.search(run)
            if not partial:
                continue
            fetched = FETCHED.findall(run)
            whole = {into for into, _ in fetched} - {into for into, rest in fetched if "--filter" in rest}
            if any(command["into"] not in whole for command in BRINGS_BLOBS.finditer(TRIED.sub("", run[partial.end():]))):
                out.append("%s / %s" % (name, job_name))
    return sorted(out)


def test_a_step_that_fetches_blobs_by_itself_is_tried_three_times():
    docs = every_workflow()
    partial = [job for text in docs.values() for job in (yaml.safe_load(text).get("jobs") or {}).values() if PARTIAL.search(_runs(job))]
    assert partial, "no step fetches a partial clone: this test reads nothing"
    assert tried_once(docs) == []


def test_a_step_that_fetches_blobs_once_is_named():
    loop = ('          for attempt in 1 2 3; do\n            git checkout -q FETCH_HEAD && break\n            [ "$attempt" -lt 3 ] || exit 1\n'
            "            sleep 15\n          done\n")

    def doc(after: str) -> str:
        return "on: push\njobs:\n  a:\n    steps:\n      - run: |\n          git fetch --filter=blob:none origin x\n" + after

    docs = {"once.yml": doc("          git checkout -q FETCH_HEAD\n"),
            "tried.yml": doc(loop),
            "green-after-three.yml": doc(loop.replace('            [ "$attempt" -lt 3 ] || exit 1\n', "")),
            "after-the-loop.yml": doc(loop + "          git -C x sparse-checkout add y\n"),
            "in-a-later-step.yml": doc(loop) + "      - run: git reset --hard FETCH_HEAD\n",
            "into-it-by-name.yml": doc(loop) + "      - run: git -C x checkout -q y\n",
            "into-another-fetched-whole.yml": doc(loop) + "      - run: |\n          git -C y fetch -q origin z\n          git -C y checkout -q z\n",
            "into-another-fetched-in-part.yml": doc(loop) + "      - run: |\n          git -C y fetch -q --filter=tree:0 origin z\n          git -C y checkout -q z\n",
            "whole-clone.yml": "on: push\njobs:\n  a:\n    steps:\n      - run: git checkout -q FETCH_HEAD\n"}
    assert tried_once(docs) == ["after-the-loop.yml / a", "green-after-three.yml / a", "in-a-later-step.yml / a",
                                "into-another-fetched-in-part.yml / a", "into-it-by-name.yml / a", "once.yml / a"]


def unpatient(docs: dict) -> list:
    """`file / job` of every job with a loop of retries whose third try cuts a slow transfer like the first two."""
    out = []
    for name, text in docs.items():
        for job_name, job in (yaml.safe_load(text).get("jobs") or {}).items():
            if any(not PATIENT.search(loop) for loop in TRIED.findall(_runs(job))):
                out.append("%s / %s" % (name, job_name))
    return sorted(out)


def test_the_third_try_waits_for_a_slow_transfer():
    docs = every_workflow()
    assert any(TRIED.search(_runs(job)) for text in docs.values() for job in (yaml.safe_load(text).get("jobs") or {}).values()), "no loop to read"
    assert unpatient(docs) == []


def test_a_third_try_that_cuts_a_slow_transfer_is_named():
    third = "            if [ $attempt = 3 ]; then export GIT_HTTP_LOW_SPEED_LIMIT=1000; fi\n"

    def doc(first: str, after: str = "") -> str:
        return ("on: push\njobs:\n  a:\n    steps:\n      - run: |\n          for attempt in 1 2 3; do\n%s"
                '            git checkout -q FETCH_HEAD && break\n            [ "$attempt" -lt 3 ] || exit 1\n'
                "            sleep 15\n          done\n%s" % (first, after))

    docs = {"patient.yml": doc(third), "cuts.yml": doc(""), "every-try.yml": doc("            export GIT_HTTP_LOW_SPEED_LIMIT=1000\n"),
            "outside.yml": doc(third, "          export GIT_HTTP_LOW_SPEED_LIMIT=1000\n")}
    assert unpatient(docs) == ["cuts.yml / a"]
    # a loop with another line in it is not the loop the test knows: what it says is named, and so is a limit said outside the loop
    assert set_elsewhere(docs) == ["every-try.yml", "outside.yml"]


def test_the_suite_of_the_package_does_not_run_under_the_limits_of_the_checkouts():
    """The package's unit suite reads GIT_HTTP_LOW_SPEED_* from the environment, and its script keeps what it finds there: the two variables of the
    workflow are unset in the step that runs the suite, before pytest starts."""
    doc = yaml.safe_load((WORKFLOWS / "wrapper-unit-on-this-core.yml").read_text(encoding="utf-8"))
    suites = [[line.strip() for line in str(step.get("run", "")).splitlines()]
              for job in doc["jobs"].values() for step in job.get("steps", []) if SUITE_OF_THE_PACKAGE in str(step.get("run", ""))]
    assert len(suites) == 1, suites
    runs = [number for number, line in enumerate(suites[0]) if line.startswith("python -m pytest ")]
    assert UNSET in suites[0] and suites[0].index(UNSET) < runs[0], suites[0]

"""A step of a workflow that asks the network for a commit, or an address for a file, asks more than once.

The defect: a job of a round got "Could not resolve host: github.com" for its `git fetch` (2026-12-22). The network of the runner was away for some
seconds, the command had one try, and the round was red.

* no step of a workflow or of an action of the repository sends git to the network by itself: it goes through scripts/ci_git_network.py;
* a `curl` that reads has `--retry`, with `--retry-all-errors`: without it curl does not try again a name that did not resolve;
* the script tries again whatever the error, waits longer each time, ends a command that hangs, and a command that never works is red with git's exit code;
* ending a command ends its whole tree, and only the lock files born during that try are removed: an ended git leaves them, and every try after it stops at
  the first of them (job 161659522241: `shallow.lock` after a fetch ended at 120 s).
"""
from __future__ import annotations

import importlib
import os
import re
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from _module_time import own_time


#: The limit of the mark only ends a test whose fake git neither says it is ready nor ends.
pytestmark = [pytest.mark.unit, pytest.mark.timeout(120)]

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

GIT_ON_THE_NETWORK = re.compile(r"\bgit\s+(?:-[cC]\s+\S+\s+|--\S+\s+)*(?:fetch|clone|ls-remote|pull)\b")
# the second form is the one of a step that runs from a folder next to scripts/
THROUGH = ("python scripts/ci_git_network.py ", "python ../scripts/ci_git_network.py ")


@pytest.fixture
def network():
    """The script, read by the tests that run it: the tests that read the workflows say what is wrong in them also where the script is not there."""
    return importlib.import_module("ci_git_network")


def _commands():
    """(file:line, command) for every line of the workflows and of the actions that is not a comment, a line that ends with a backslash joined with the next."""
    for path in sorted((ROOT / ".github").rglob("*.yml")):
        held, first = "", 0
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not held and line.lstrip().startswith("#"):
                continue
            first = first if held else number
            held += line.strip() + " "
            if line.rstrip().endswith("\\"):
                held = held.rstrip()[:-1]
                continue
            yield "%s:%d" % (path.relative_to(ROOT).as_posix(), first), held.strip()
            held = ""


def _alone(command):
    return any(not command[:found.start()].endswith(THROUGH) for found in GIT_ON_THE_NETWORK.finditer(command))


def test_no_step_sends_git_to_the_network_by_itself():
    asking = [(where, command) for where, command in _commands() if GIT_ON_THE_NETWORK.search(command)]
    assert {where.split(":")[0].rsplit("/", 1)[-1] for where, _ in asking} >= {"chain-guard.yml", "ci.yml", "sheets.yml", "user-install.yml", "wrapper-on-this-core.yml", "wrapper-unit-on-this-core.yml"}, asking
    alone = ["%s: %s" % (where, command[:120]) for where, command in asking if _alone(command)]
    assert alone == [], "one lost second of the runner's network is a red round here: put `%s` before `git`\n%s" % (THROUGH[0].strip(), "\n".join(alone))


@pytest.mark.parametrize("command, alone", [
    ("run: git fetch --no-tags --depth=1 origin main", True),
    ("git -c protocol.version=2 ls-remote --heads https://github.com/o/r", True),
    ("python scripts/ci_git_network.py git fetch origin main && git clone https://github.com/o/r", True),
    ("run: python scripts/ci_git_network.py git fetch origin main", False),
    ("python ../scripts/ci_git_network.py git -C series fetch -q origin main", False),
    ("git -C series fetch -q origin main", True),
    ("git show origin/main:ci/regressions.json", False),
])
def test_the_reader_of_the_steps_knows_a_command_that_goes_alone(command, alone):
    assert _alone(command) is alone


def test_a_curl_that_reads_asks_again_even_when_the_name_did_not_resolve():
    reads = [(where, command) for where, command in _commands() if re.search(r"(?:^|[\s(])curl\s", command) and "-X POST" not in command]
    assert {where.split(":")[0].rsplit("/", 1)[-1] for where, _ in reads} >= {"ci.yml", "publish.yml", "user-install.yml"}, reads
    once = ["%s: %s" % (where, command[:160]) for where, command in reads if not ("--retry " in command and "--retry-all-errors" in command)]
    assert once == [], "these ask once:\n%s" % "\n".join(once)


def test_no_step_reads_a_script_from_the_web_with_one_try():
    once = ["%s: %s" % (where, command[:160]) for where, command in _commands() if re.search(r"\b(?:irm|iwr|Invoke-RestMethod|Invoke-WebRequest)\s+https?://", command)]
    assert once == [], "PowerShell asks once: download with curl.exe and its retries, then run the file\n%s" % "\n".join(once)


class Answers:
    """A git that answers in turn: each one an exit code and what it says on stderr."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        code, said = self.answers.pop(0)
        return subprocess.CompletedProcess(cmd, code, "", said)


AWAY = (128, "fatal: unable to access 'https://github.com/o/r/': Could not resolve host: github.com")
NOT_SERVED = (128, "fatal: remote error: upload-pack: not our ref 0000")


@pytest.fixture
def checker(monkeypatch):
    module = importlib.import_module("ci_regressions")
    waits = []
    if hasattr(module, "time"):  # a checker that asks a fetch once imports no clock, and then the assertions below are what fails
        own_time(monkeypatch, module, sleep=waits.append)
    return module, waits


@pytest.mark.parametrize("answers, asked, code", [((AWAY, AWAY, (0, "")), 3, 0), ((AWAY,) * 5, 5, 128), ((NOT_SERVED,), 1, 128)])
def test_a_fetch_of_the_checker_is_asked_again_only_when_origin_was_not_reached(checker, monkeypatch, tmp_path, answers, asked, code):
    module, waits = checker
    git = Answers(*answers)
    monkeypatch.setattr(module.subprocess, "run", git)
    got = module._git_out(tmp_path, "fetch", "--quiet", "origin", "main")
    assert got.returncode == code and len(git.calls) == asked and waits == [5, 15, 30, 60][:asked - 1]


def test_a_command_of_the_checker_that_is_no_fetch_is_asked_once(checker, monkeypatch, tmp_path):
    module, waits = checker
    git = Answers(AWAY)
    monkeypatch.setattr(module.subprocess, "run", git)
    assert module._git_out(tmp_path, "cat-file", "-e", "HEAD").returncode == 128 and waits == []


def test_the_fetch_that_proves_a_run_is_on_the_old_code_is_asked_again(checker, tmp_path):
    module, waits = checker
    # merge-base cannot decide, the fix commit is missing, its fetch meets the network away once
    run = Answers((128, ""), (1, ""), AWAY, (0, ""), (0, ""), (1, ""), (0, "false"))
    module._fix_is_absent(run, tmp_path, "a" * 40, "b" * 40)
    assert waits == [5] and [c[3] for c in run.calls].count("fetch") == 2


class Git:
    """A `subprocess.run` that answers what the test says, one answer for each try: 0, an exit code, or None for a command that hangs."""

    def __init__(self, *answers):
        self.answers, self.calls, self.waits, self.said = list(answers), [], [], []

    def __call__(self, cmd, *, check, timeout, env):
        assert check is True and timeout == 120
        self.calls.append((cmd, env))
        answer = self.answers.pop(0)
        if answer is None:
            raise subprocess.TimeoutExpired(cmd, timeout)
        if answer:
            raise subprocess.CalledProcessError(answer, cmd)
        return "done"

    def seams(self):
        return {"once": self, "sleep": self.waits.append, "say": self.said.append}


FETCH = ["git", "fetch", "--no-tags", "--depth=1", "origin", "main:refs/remotes/origin/main"]


def test_a_try_that_fails_or_hangs_is_followed_by_another_and_the_first_that_works_is_the_last(network, monkeypatch):
    for name in network.STANDS_STILL:  # the workflows set their own, and what the script sets itself is what this test reads
        monkeypatch.delenv(name, raising=False)
    git = Git(128, None, 1, 0)
    assert network.run(FETCH, **git.seams()) == "done"
    assert [cmd for cmd, _ in git.calls] == [FETCH] * 4 and git.waits == [5, 15, 30]
    assert git.said == ["git fetch exited 128, try 1 of 5: again in 5 s", "git fetch gave no answer in 120 s, try 2 of 5: again in 15 s",
                        "git fetch exited 1, try 3 of 5: again in 30 s"]
    assert all(env["GIT_HTTP_LOW_SPEED_TIME"] == "30" and env["GIT_HTTP_LOW_SPEED_LIMIT"] == "1000" for _, env in git.calls), "git gives up a transfer that stands still"


@pytest.mark.parametrize("answer, code", [(128, 128), (None, 124)])
def test_a_command_that_never_works_is_red_after_the_last_try_and_its_arguments_are_not_printed(network, answer, code, capsys):
    git = Git(*[answer] * 5)
    assert network.main(["git", "clone", "https://example.com/SECRET.git"], **git.seams()) == code
    assert len(git.calls) == 5 and git.waits == list(network.WAITS_S) == [5, 15, 30, 60]
    printed = capsys.readouterr()
    assert git.said[-1].endswith("try 5 of 5") and "SECRET" not in "".join(git.said) + printed.out + printed.err


@pytest.mark.parametrize("given", [False, True], ids=["the-environment-of-the-step", "an-environment-of-the-caller"])
def test_the_limits_of_the_script_are_the_ones_git_gets_whatever_the_environment_says(network, monkeypatch, given):
    other = {"GIT_HTTP_LOW_SPEED_LIMIT": "1", "GIT_HTTP_LOW_SPEED_TIME": "60"}
    for name, value in other.items():
        monkeypatch.setenv(name, value)
    git = Git(1, 0)
    network.run(FETCH, **git.seams(), **({"env": {**other, "KEPT": "yes"}} if given else {}))
    assert [{name: env[name] for name in other} for _, env in git.calls] == [network.STANDS_STILL] * 2
    assert all(env.get("KEPT") == ("yes" if given else None) for _, env in git.calls), "the rest of the environment is left as it is"


def test_the_script_runs_git_and_nothing_else(network, capsys):
    assert network.main([]) == network.main(["git"]) == network.main(["curl", "https://example.com"]) == 2
    assert "usage" in capsys.readouterr().err


def test_the_command_of_the_workflows_brings_main_into_a_checkout_that_does_not_have_it(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

    def git(folder, *args):
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=folder, env=env, capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    far, near = tmp_path / "far", tmp_path / "near"
    far.mkdir()
    near.mkdir()
    git(far, "init", "-q", "-b", "main")
    git(far, "commit", "-q", "--allow-empty", "-m", "one")
    git(near, "init", "-q")
    git(near, "remote", "add", "origin", far.as_uri())
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "ci_git_network.py"), *FETCH], cwd=near, env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert git(near, "rev-parse", "refs/remotes/origin/main") == git(far, "rev-parse", "HEAD")


# A git that hangs, with no network: it takes the lock a fetch takes, starts a child as git does for its transfer, and never answers. Every later try
# stops at a lock that is there, with git's words, and works where none is.
HANGING_GIT = """
import subprocess, sys, time
from pathlib import Path

state, repo = Path(sys.argv[-1]), sys.argv[sys.argv.index("-C") + 1] if "-C" in sys.argv else "."
folder = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, check=True)
lock = Path(folder.stdout.strip()) / "shallow.lock"
if not (state / "child").exists():
    if not lock.exists():
        lock.write_text("of the try that hangs", encoding="utf-8")
    # the child holds none of the pipe the fake git writes to, so ending the fake git alone closes it
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    (state / "child").write_text(str(child.pid), encoding="utf-8")
    print("ready", flush=True)
    time.sleep(120)
if lock.exists():
    print("fatal: Unable to create '%s': File exists." % lock, file=sys.stderr)
    sys.exit(128)
"""
# how long a try may take where the script has no seam to end it sooner: the fake git is ready well inside it
HANG_LIMIT_S = 10


def _alive(pid):
    if os.name == "nt":
        import ctypes

        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = Path("/proc/%d/stat" % pid)
    try:
        return stat.read_text(encoding="utf-8", errors="replace").rsplit(")", 1)[1].split()[0] not in "ZX"
    except OSError:
        return not Path("/proc/self").exists()


class Hanging:
    """A repository, a linked worktree of it, and the fake git that hangs on its first try."""

    def __init__(self, network, monkeypatch, tmp_path):
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.repo, self.tree, self.state = tmp_path / "repo", tmp_path / "tree", tmp_path / "state"
        self.repo.mkdir()
        self.state.mkdir()
        for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t", "commit", "-q", "--allow-empty", "-m", "one"],
                     ["worktree", "add", "-q", "--detach", str(self.tree)]):
            subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True, timeout=60)
        self.fake = tmp_path / "git.py"
        self.fake.write_text(HANGING_GIT, encoding="utf-8")
        self.shallow = self.repo / ".git" / "shallow.lock"
        self.said, self.ended = [], 0
        monkeypatch.setattr(network, "TRY_LIMIT_S", HANG_LIMIT_S)
        # the limit of the hanging try is reached when the fake git says it is ready, so no outcome here depends on the load of the runner
        monkeypatch.setattr(network, "_wait", self._wait, raising=False)

    def _wait(self, proc, timeout):
        # the read returns when the fake git says it is ready, and hangs from then on, or when it ends without a word
        with proc.stdout:
            ready = proc.stdout.readline()
        if ready:
            self.ended += 1
            raise subprocess.TimeoutExpired(proc.args, timeout)
        return proc.wait()

    def child(self):
        return int((self.state / "child").read_text(encoding="utf-8"))

    def fetch(self, network, *where):
        """The exit code the script would end with."""
        try:
            network.run([sys.executable, str(self.fake), *where, "fetch", str(self.state)], cwd=self.repo if not where else self.state, env=self.env,
                        stdout=subprocess.PIPE, sleep=lambda seconds: None,
                        say=self.said.append)
        except subprocess.CalledProcessError as exc:
            return exc.returncode
        return 0

    def clean_up(self):
        if (self.state / "child").exists() and _alive(self.child()):
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/PID", str(self.child())], capture_output=True, check=False)
            else:
                os.kill(self.child(), signal.SIGKILL)


@pytest.fixture
def hanging(network, monkeypatch, tmp_path):
    made = Hanging(network, monkeypatch, tmp_path)
    yield made
    made.clean_up()


@pytest.mark.parametrize("folder", ["the working folder", "-C", "-C of a linked worktree"])
def test_the_try_after_an_ended_one_does_not_stop_at_the_lock_it_left(network, hanging, folder):
    where = {"the working folder": [], "-C": ["-C", str(hanging.repo)], "-C of a linked worktree": ["-C", str(hanging.tree)]}[folder]
    code = hanging.fetch(network, *where)
    assert code == 0, "the tries after the ended one stopped at its lock: %s" % hanging.said
    assert hanging.said == ["%s %s gave no answer in %d s, try 1 of 5: again in 5 s" % (sys.executable, hanging.fake, HANG_LIMIT_S)]
    assert not hanging.shallow.exists()


def test_a_lock_that_was_there_before_the_try_is_not_touched_and_the_command_is_red(network, hanging):
    hanging.shallow.write_text("of somebody else", encoding="utf-8")
    assert hanging.fetch(network) == 128
    assert len(hanging.said) == 5 and hanging.said[0].endswith("try 1 of 5: again in 5 s") and " exited 128, " in hanging.said[-1], hanging.said
    assert hanging.shallow.read_text(encoding="utf-8") == "of somebody else"


def test_the_processes_of_an_ended_command_are_gone_when_the_next_try_starts(network, hanging, monkeypatch):
    monkeypatch.setattr(network, "WAITS_S", ())
    with pytest.raises(subprocess.TimeoutExpired):
        network.run([sys.executable, str(hanging.fake), "fetch", str(hanging.state)], cwd=hanging.repo, env=hanging.env, stdout=subprocess.PIPE,
                    say=hanging.said.append)
    assert not _alive(hanging.child()), "the child of the ended command still runs: it can still write in the repository"


# A parent that starts a child, says its pid and waits: the tree of a command that hangs, without the repository of the cases above.
PARENT_AND_CHILD = ("import subprocess, sys, time; child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], stdin=subprocess.DEVNULL, "
                    "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(child.pid, flush=True); time.sleep(120)")
# A job of Windows counts a process out before the process has ended: on a PC 8 to 25 ends in a hundred left the child still there, so a hundred do not all pass by luck.
ENDS = 100


def _ended_now(pid):
    """A question to ask once the tree is ended: has the process `pid` ended, with no wait? On Windows its handle is opened now, while it runs."""
    if os.name != "nt":
        return lambda: not _alive(pid)
    import ctypes

    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    assert handle, "the child is not there to be watched"

    def ask():
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0  # WAIT_OBJECT_0
        finally:
            kernel.CloseHandle(handle)

    return ask


def test_when_the_end_of_a_tree_returns_its_processes_have_ended(network):
    late = 0
    for _ in range(ENDS):
        tree = network._Tree([sys.executable, "-c", PARENT_AND_CHILD], stdout=subprocess.PIPE, text=True)
        try:
            ended = _ended_now(int(tree.proc.stdout.readline()))
            assert tree.end(sleep=lambda seconds: None), "a process of the tree is still there after the limit"
            late += not ended()
        finally:
            tree.end()
            tree.proc.stdout.close()
            tree.close()
    assert late == 0, "%d times in %d the child had not ended when end() returned: it can still hold a lock file of git" % (late, ENDS)


@pytest.mark.parametrize("command", [["git", "ls-remote", "--heads", "origin"], ["git", "clone", "https://example.com/r.git"], ["git", "status"]])
def test_a_command_that_takes_no_lock_in_the_repository_removes_none(network, command):
    assert network._git_folders(command, cwd=ROOT) == []

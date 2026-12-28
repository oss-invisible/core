"""The names read in a pull request of an author who is not us (.github/workflows/names-of-pr.yml, started by hand from
main): such a pull request gets no secret in its own rounds. It is read as data, the log says `clean` or `found N` and
never the name, and everything that is not a reading of the whole change is red.

Names and key are made up. The server is a directory served over file://, git is the real one: a clone brings the
branches only, as from GitHub.
"""
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from test_published_names import KEY, Repo, silent, write_list

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "actions" / "published-names" / "of_pull_request.py"
WORKFLOW = ROOT / ".github" / "workflows" / "names-of-pr.yml"
TOKEN = "not-a-real-token"


def load():
    spec = importlib.util.spec_from_file_location("names_of_pull_request", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Server:
    """github.com as this run sees it: one repository whose pull request 7 comes from a fork, so its commits are held
    by refs/pull/7/head and by no branch; and the answer of the API for that pull request."""

    def __init__(self, root):
        self.root = root
        (root / "oss-invisible").mkdir(parents=True)
        self.repo = Repo(root / "oss-invisible" / "core.git")
        self.pull = {"number": 7, "title": "a change", "body": "what it does", "user": {"login": "someone"},
                     "base": {"sha": self.repo.base, "repo": {"full_name": "oss-invisible/core", "default_branch": "main"}},
                     "head": {"sha": "", "ref": "work", "repo": {"full_name": "someone/core"}}}
        self.down, self.asked = False, []

    def propose(self, message="add a file", files=(("a.txt", "nothing to see\n"),)):
        self.repo.commit(message, files)
        return self.publish()

    def publish(self):
        head = self.repo.head()
        self.repo.git("update-ref", "refs/pull/7/head", head)
        self.repo.git("checkout", "-q", "main")
        self.repo.git("branch", "-q", "-D", "work")
        self.pull["head"]["sha"] = head
        return head

    def answer(self, request, timeout=None):
        self.asked.append(request.full_url)
        assert request.full_url == "https://api.invalid/repos/oss-invisible/core/pulls/7", request.full_url
        if self.down:
            raise OSError("vexillum: no answer")
        return io.BytesIO(json.dumps(self.pull).encode())


@pytest.fixture
def server(tmp_path):
    return Server(tmp_path / "server")


@pytest.fixture
def check(tmp_path, server, capsys, monkeypatch):
    """One run as the job makes it: returns (exit code, everything it printed)."""
    listed = write_list(tmp_path / "names.hmac")

    def go(module=None, **over):
        module = module or load()
        monkeypatch.setattr(module, "urlopen", server.answer)
        env = {"TARGET_REPO": "core", "PR_NUMBER": "7", "PR_SHA": server.pull["head"]["sha"], "INVISIBLE_NAMES_KEY": KEY,
               "GITHUB_TOKEN": TOKEN, "GITHUB_SERVER_URL": server.root.as_uri(), "GITHUB_API_URL": "https://api.invalid"}
        env.update(over)
        capsys.readouterr()
        code = module.main({k: v for k, v in env.items() if v is not None}, listed=listed)
        printed = capsys.readouterr()
        out = printed.out + printed.err
        silent(out, KEY, TOKEN)
        return code, out

    return go


def test_a_pull_request_with_nothing_of_ours_is_clean(server, check):
    server.propose()
    assert check() == (0, "clean\n")


@pytest.mark.parametrize("files", [
    pytest.param({"a.txt": "made by zorblat quux\n"}, id="a line"),
    pytest.param({"a.bin": "\0\1 vexillum \0\2\n"}, id="a binary file"),
    pytest.param({"big.txt": "nothing to see\n" * 400_000 + "vexillum\n"}, id="a file of six megabytes"),
])
def test_a_name_in_a_file_of_the_fork_is_counted_and_not_said(server, check, files):
    server.propose(files=files)
    assert check() == (1, "found 1\n")


@pytest.mark.parametrize("where", ["title", "body"])
def test_a_name_in_the_texts_of_the_pull_request_is_found(server, check, where):
    server.propose()
    server.pull[where] = "as vexillum does it"
    assert check() == (1, "found 1\n")


def test_every_place_is_counted(server, check):
    server.propose("like vexillum", {"a.txt": "zorblat quux\n"})
    assert check() == (1, "found 2\n")


def test_a_head_that_is_not_the_commit_asked_for_is_red(server, check):
    old = server.propose()
    server.repo.git("checkout", "-q", "-b", "work", "refs/pull/7/head")
    server.repo.commit("one more", {"b.txt": "nothing\n"})
    server.publish()
    code, printed = check(PR_SHA=old)
    assert code == 2 and printed.startswith("not read: ") and "clean" not in printed


@pytest.mark.parametrize("over, why", [
    pytest.param({"INVISIBLE_NAMES_KEY": None}, "INVISIBLE_NAMES_KEY is not set", id="no key"),
    pytest.param({"INVISIBLE_NAMES_KEY": "  "}, "INVISIBLE_NAMES_KEY is not set", id="a blank key"),
    pytest.param({"TARGET_REPO": "engine"}, "not one of the list", id="a repository out of the list"),
    pytest.param({"TARGET_REPO": "../core"}, "not one of the list", id="a path for a repository"),
    pytest.param({"PR_NUMBER": "7/../8"}, "not a number", id="a number that is not one"),
    pytest.param({"PR_SHA": "main"}, "not 40 hex characters", id="a ref for a commit"),
])
def test_what_it_is_asked_to_read_is_refused_before_anything_is_asked(server, check, over, why):
    server.propose()
    code, printed = check(**over)
    assert code == 2 and printed.startswith("not read: ") and why in printed and server.asked == []


@pytest.mark.parametrize("over", [
    pytest.param({"INVISIBLE_NAMES_KEY": "f" * 64}, id="a key that does not open the list"),
    pytest.param({"GITHUB_SERVER_URL": "file:///nowhere"}, id="a repository that cannot be cloned"),
])
def test_what_is_not_a_reading_is_red(server, check, over):
    server.propose()
    code, printed = check(**over)
    assert code == 2 and printed.startswith("not read: ") and "clean" not in printed


def test_an_api_that_does_not_answer_is_red(server, check):
    server.propose()
    server.down = True
    code, printed = check()
    assert code == 2 and printed.startswith("not read: ")


@pytest.mark.parametrize("failure", [MemoryError, subprocess.TimeoutExpired("git", 1), OSError])
def test_a_change_too_big_to_read_is_red(server, check, monkeypatch, failure):
    server.propose(files={"a.txt": "vexillum\n"})
    module = load()

    def fail(*args, **kwargs):
        raise failure

    monkeypatch.setattr(module.published_names.Git, "added_lines", fail)
    code, printed = check(module)
    assert code == 2 and "not read: " in printed and "clean" not in printed


@pytest.mark.parametrize("said", ["", "The listed names were not checked here: read again in the merge queue / on the push\n"
                                  "published-names: clean (1 commit(s)).\n"])
def test_a_zero_that_does_not_say_clean_is_not_green(server, check, monkeypatch, said):
    server.propose()
    module = load()

    def answer(argv, env):
        print(said, end="")
        return 0

    monkeypatch.setattr(module.published_names, "main", answer)
    code, printed = check(module)
    assert code == 2 and "not read: " in printed


def test_a_one_that_counts_nothing_is_not_read(server, check, monkeypatch):
    server.propose()
    module = load()
    monkeypatch.setattr(module.published_names, "main", lambda argv, env: 1)
    code, printed = check(module)
    assert code == 2 and printed.startswith("not read: ")


def test_the_pull_request_is_never_checked_out_and_git_gets_no_secret(server, check, monkeypatch):
    server.propose()
    monkeypatch.setenv("INVISIBLE_NAMES_KEY", KEY)  # as the step's environment has them
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    module = load()
    real, ran = subprocess.run, []

    def spy(command, **kwargs):
        ran.append((command, kwargs.get("env")))
        return real(command, **kwargs)

    monkeypatch.setattr(module.subprocess, "run", spy)
    assert check(module)[0] == 0
    cloned = [command for command, _ in ran if "clone" in command]
    assert len(cloned) == 1 and "--bare" in cloned[0]
    assert not [command for command, _ in ran if {"checkout", "switch", "worktree", "merge", "pull"} & set(command)]
    for command, env in ran:
        assert env is not None and not {"INVISIBLE_NAMES_KEY", "GITHUB_TOKEN"} & {k.upper() for k in env}, command
        assert not [word for word in command if KEY in word or TOKEN in word]


def test_the_workflow_offers_the_repositories_the_script_reads():
    on = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))[True]
    assert on["workflow_dispatch"]["inputs"]["repo"]["options"] == list(load().REPOS)

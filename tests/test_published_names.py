"""The check of what enters a public repository (.github/actions/published-names): a listed name, a path of ours,
an address or a machine name turns the job red, and the public log never says which one, or where.

Every name, key, address and path here is made up, and the ones with a shape the check refuses are put together at
run time, so that this file itself passes it.
"""
from __future__ import annotations

import ast
import hashlib
import hmac
import importlib.util
import io
import json
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.error import HTTPError

import pytest
import yaml

pytestmark = pytest.mark.unit

ACTION = Path(__file__).resolve().parents[1] / ".github" / "actions" / "published-names"
_spec = importlib.util.spec_from_file_location("published_names_action", ACTION / "published_names.py")
pn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pn)

KEY = "0123456789abcdef" * 4
NAMES = ["zorblat quux", "vexillum"]
PARTS = ["grubnix"]
ROOT_DIR = "qqbench"
REPO = "example-org/example-repo"
BS = chr(92)
ZERO = "0" * 40


def mac(key, text):
    return hmac.new(key.encode(), text.encode(), hashlib.sha256).hexdigest()


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def write_list(path, names=NAMES, roots=(("c", ROOT_DIR),), allowed=(), key=KEY, edit=None, parts=PARTS, more=()):
    rows = ["name " + mac(key, sha(n)) for n in names]
    rows += ["part " + mac(key, sha(n)) for n in parts]
    rows += ["path " + mac(key, sha("path\0%s\0%s" % r)) for r in roots]
    rows += ["allow " + mac(key, "allow\0%s\0%s\0%s" % (repo, rel, sha(name))) for repo, rel, name in allowed]
    rows += list(more)
    control = "control " + mac(key, "control\0" + "\n".join(rows))
    if edit:
        rows = edit(rows)
    path.write_text("# a list for the tests\n" + "".join(r + "\n" for r in rows + [control]), encoding="utf-8")
    return path


class Repo:
    def __init__(self, root):
        self.root = root
        root.mkdir()
        self.git("init", "-q", "-b", "main")
        for k, v in (("user.name", "t"), ("user.email", "t" + "@" + "example.com"), ("core.autocrlf", "false"),
                     ("commit.gpgsign", "false"), ("core.hooksPath", "no-hooks")):
            self.git("config", k, v)
        self.base = self.commit("the base", {"README.md": "a public line\n"})
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.git("checkout", "-q", "-b", "work")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, stdin=subprocess.DEVNULL,
                              timeout=60).stdout.decode("utf-8", "replace").strip()

    def commit(self, message, files=()):
        for rel, text in dict(files).items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if text is None:
                p.unlink()
            else:
                p.write_text(text, encoding="utf-8", newline="\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def head(self):
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "repo")


def merged_pull(title="a change", body="what it does", branch="work"):
    return {"number": 7, "title": title, "body": body, "head": {"ref": branch}}


class GitHub:
    """What the public API answers, as the real one does: the commits of a pull request from a fork name no pull request
    until it is merged (`pulls`, by commit), its number gives it at any time (`numbered`); every request is kept."""

    def __init__(self):
        self.pulls, self.numbered, self.asked, self.down = {}, {7: merged_pull()}, [], False

    def __call__(self, request, timeout=None):
        self.asked.append(request)
        if self.down:
            raise OSError("vexillum: no answer")
        url = request.full_url
        if "/commits/" in url:
            return io.BytesIO(json.dumps(self.pulls.get(url.split("/commits/")[1].split("/")[0], [])).encode())
        number = int(url.split("/pulls/")[1])
        if number not in self.numbered:
            raise HTTPError(url, 404, "vexillum: Not Found", {}, None)
        return io.BytesIO(json.dumps(self.numbered[number]).encode())


@pytest.fixture
def github(monkeypatch):
    fake = GitHub()
    monkeypatch.setattr(pn, "urlopen", fake, raising=False)
    return fake


@pytest.fixture
def run(tmp_path, repo, capsys, github):
    """One run of the check as the job makes it: returns (exit code, everything it printed)."""
    default = write_list(tmp_path / "names.hmac")

    def go(event="pull_request", payload=None, key=KEY, listed=None, extra=(), env=(), root=None):
        environ = {"GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": event, "GITHUB_REPOSITORY": REPO,
                   "GITHUB_WORKSPACE": str(root or repo.root)}
        if payload is None:
            payload = pull_request(repo)
        file = tmp_path / "event.json"
        file.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
        environ["GITHUB_EVENT_PATH"] = str(file)
        if key is not None:
            environ["INVISIBLE_NAMES_KEY"] = key
        environ.update(dict(env))
        capsys.readouterr()
        code = pn.main(["--list", str(listed or default), *extra], environ)
        printed = capsys.readouterr()
        return code, printed.out + printed.err

    return go


def pull_request(repo, title="a change", body="what it does", branch="work", head_repo=REPO, user="someone", base=None):
    return {"repository": {"full_name": REPO, "default_branch": "main"},
            "pull_request": {"title": title, "body": body, "user": {"login": user},
                             "base": {"sha": base or repo.base},
                             "head": {"sha": repo.head(), "ref": branch,
                                      "repo": None if head_repo is None else {"full_name": head_repo}}}}


def push(repo, ref="refs/heads/work", before=ZERO, after=None):
    return {"repository": {"full_name": REPO, "default_branch": "main"}, "ref": ref, "before": before,
            "after": after or repo.head()}


def merge_group(repo, head_ref=None):
    return {"repository": {"full_name": REPO, "default_branch": "main"},
            "merge_group": {"base_sha": repo.base, "head_sha": repo.head(),
                            "head_ref": head_ref or "refs/heads/gh-readonly-queue/main/pr-7-" + repo.base}}


def silent(printed, *secrets):
    low = printed.lower()
    for s in ("zorblat", "quux", "vexillum", "grubnix", ROOT_DIR, *secrets):
        assert s.lower() not in low, "the public log repeats %r:\n%s" % (s, printed)


def test_a_change_with_nothing_of_ours_is_green(repo, run):
    repo.commit("add a file", {"a.txt": "nothing to see\n"})
    code, printed = run()
    assert code == 0, printed


@pytest.mark.parametrize("where, files, message", [
    ("added line", {"a.txt": "one\nwe read vexillum here\n"}, "a change"),
    ("file name", {"notes/vexillum.txt": "text\n"}, "a change"),
    ("commit message", {"a.txt": "text\n"}, "a change\n\nlearnt from Vexillum"),
])
def test_a_listed_name_is_red_wherever_it_enters_and_is_never_repeated(repo, run, where, files, message):
    repo.commit(message, files)
    code, printed = run()
    assert code == 1, printed
    assert "1 x listed name in" in printed and where in printed, printed
    silent(printed, "a.txt", "notes/")


@pytest.mark.parametrize("field, where", [("title", "pull request title"), ("body", "pull request body"),
                                          ("branch", "branch name")])
def test_a_listed_name_in_the_text_of_the_pull_request_is_red(repo, run, field, where):
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run(payload=pull_request(repo, **{field: "fix/vexillum-probe"}))
    assert code == 1, printed
    assert where in printed, printed
    silent(printed)


@pytest.mark.parametrize("written", ["Zorblat-QUUX", "zorblat_quux", "the zorblat.quux page", "ZORBLAT  QUUX"])
def test_a_name_split_by_punctuation_or_case_is_the_same_name(repo, run, written):
    repo.commit("a change", {"a.txt": written + "\n"})
    code, printed = run()
    assert code == 1, printed
    silent(printed)


def test_a_longer_word_that_contains_a_name_is_not_the_name(repo, run):
    repo.commit("a change", {"a.txt": "vexillumology\n"})
    assert run()[0] == 0


@pytest.mark.parametrize("written", ["xxgrubnixyy", "grubnix2", "GrubNix", "my_grubnix_box", "agrub-niXz", "Grub Nix"])
def test_a_part_of_ours_is_found_inside_a_word(repo, run, written):
    repo.commit("a change", {"a.txt": "at " + written + " now\n"})
    code, printed = run()
    assert code == 1 and "1 x listed name in an added line" in printed, printed
    silent(printed, written)


def test_three_words_apart_are_not_the_part(repo, run):
    repo.commit("a change", {"a.txt": "a grub or a nix\n"})
    code, printed = run()
    assert code == 0, printed


def test_an_exception_holds_for_a_part_too(tmp_path, repo, run):
    listed = write_list(tmp_path / "allowed.hmac", allowed=[(REPO, "docs/about.md", "grubnix")])
    repo.commit("a change", {"docs/about.md": "the grubnixes explained\n"})
    code, printed = run(listed=listed)
    assert code == 0, printed
    repo.commit("another", {"other.md": "the grubnixes explained\n"})
    assert run(listed=listed)[0] == 1


def test_what_the_base_already_has_is_green(tmp_path, repo, run):
    repo.git("checkout", "-q", "main")
    repo.base = repo.commit("old", {"old.txt": "vexillum\n", "vexillum.md": "x\n"})
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    repo.git("checkout", "-q", "-B", "work")
    # the same line added a second time, and a file of the base removed and put back: both are "added" to git
    repo.commit("a change", {"old.txt": "vexillum\nmore\nvexillum\n", "vexillum.md": None})
    repo.commit("put it back", {"vexillum.md": "x\n"})
    code, printed = run()
    assert code == 0, printed
    repo.commit("another", {"new.txt": "vexillum\n"})
    assert run()[0] == 1


def test_a_name_added_and_removed_again_stays_in_the_history_and_is_red(repo, run):
    repo.commit("add", {"a.txt": "vexillum\n"})
    repo.commit("take it out", {"a.txt": "clean\n"})
    code, printed = run()
    assert code == 1, printed
    silent(printed)


def test_an_exception_holds_for_its_repository_path_and_name_only(tmp_path, repo, run):
    listed = write_list(tmp_path / "allowed.hmac", allowed=[(REPO, "docs/about.md", "vexillum")])
    repo.commit("a change", {"docs/about.md": "vexillum explained\n"})
    code, printed = run(listed=listed)
    assert code == 0, printed
    repo.commit("another", {"other.md": "vexillum explained\n"})
    assert run(listed=listed)[0] == 1
    repo.git("reset", "-q", "--hard", "HEAD~1")
    repo.commit("a second name on the allowed path", {"docs/about.md": "vexillum explained\nzorblat quux\n"})
    assert run(listed=listed)[0] == 1
    repo.git("reset", "-q", "--hard", "HEAD~1")
    repo.commit("vexillum in a message is never allowed", {"docs/about.md": "vexillum explained\nmore\n"})
    assert run(listed=listed)[0] == 1
    elsewhere = write_list(tmp_path / "elsewhere.hmac", allowed=[("example-org/other", "docs/about.md", "vexillum")])
    repo.git("reset", "-q", "--hard", "HEAD~1")
    assert run(listed=elsewhere)[0] == 1


@pytest.mark.parametrize("line", ["C:" + BS + ROOT_DIR + BS + "x", "c:" + BS * 2 + ROOT_DIR, "C:/" + ROOT_DIR + "/y",
                                  "/c/" + ROOT_DIR + "/z"])
def test_a_directory_of_ours_is_red(repo, run, line):
    repo.commit("a change", {"a.txt": "see " + line + "\n"})
    code, printed = run()
    assert code == 1 and "local path" in printed, printed
    silent(printed)


def test_another_directory_on_the_same_drive_is_green(repo, run):
    repo.commit("a change", {"a.txt": "C:" + BS + ROOT_DIR + "er" + BS + " and C:" + BS + "Windows\n"})
    code, printed = run()
    assert code == 0, printed


@pytest.mark.parametrize("kind, text", [
    ("local path", "C:" + BS + "Users" + BS + "someone"),
    ("local path", "/home/" + "someone/x"),
    ("local path", "/mnt/" + "c/x"),
    ("e-mail address", "someone" + "@" + "mailbox.net"),
    ("public address", "93.184" + ".216.34"),
    ("machine name", "DESKTOP" + "-" + "AB12CD3"),
])
def test_a_shape_that_needs_no_list_is_red(repo, run, kind, text):
    repo.commit("a change", {"a.txt": "at " + text + " now\n"})
    code, printed = run()
    assert code == 1 and kind in printed, printed
    silent(printed, text)


def test_the_shapes_that_are_public_by_nature_are_green(repo, run):
    fine = ["1+x" + "@" + "users.noreply.github.com", "a" + "@" + "example.org", "10.0.0.1", "192.0.2.7", "8.8.8.8",
            "desktop-notes.md", "Mozilla/5.0"]
    repo.commit("a change", {"a.txt": "\n".join(fine) + "\n"})
    code, printed = run()
    assert code == 0, printed


AT = "@"  # an address is put together here: written whole, this file would be read as holding it


@pytest.mark.parametrize("domain", ["proxy.invalid", "a.b.test", "mail.example", "box.localhost", "Proxy.INVALID"])
def test_an_address_under_a_reserved_top_level_name_is_green(repo, run, domain):
    """RFC 2606 and 6761 reserve .test, .example, .invalid and .localhost: nobody has an address there."""
    repo.commit("a change", {"a.txt": "socks5://user:password" + AT + domain + ":1080\nwrite to nome" + AT + domain + ".\n"})
    code, printed = run()
    assert code == 0, printed


@pytest.mark.parametrize("text", [
    "nome" + AT + "proxy.invalid.com",
    "nome" + AT + "test.example.org.evil.com",
    "nome" + AT + "studio.test.it",
    "nome" + AT + "invalid.co",
    "nome" + AT + "proxy.mytest.net",
    "nome" + AT + "studio.test.xn--p1ai",  # cut at `.test` by the pattern of an address: what follows is still its domain
    "nome" + AT + "studio.invalid-mail",
    "nome" + AT + "proxy.invalid and someone" + AT + "mailbox.net",
    "someone" + AT + "mailbox.net,nome" + AT + "proxy.invalid",
])
def test_an_address_that_only_looks_reserved_is_red(repo, run, text):
    repo.commit("a change", {"a.txt": "at " + text + " now\n"})
    code, printed = run()
    assert code == 1 and "e-mail address" in printed, printed


@pytest.mark.parametrize("listed, why", [
    ("missing", "no list"),
    ("empty", "lists no name"),
    ("no-names", "lists no name"),
    ("garbled", "cannot be read"),
    ("cut", "does not open with this key"),
    ("other-key", "does not open with this key"),
])
def test_a_list_that_cannot_be_trusted_is_red(tmp_path, repo, run, listed, why):
    path = tmp_path / (listed + ".hmac")
    if listed == "empty":
        path.write_text("", encoding="utf-8")
    elif listed == "no-names":
        write_list(path, names=[])
    elif listed == "garbled":
        path.write_bytes(b"\xff\xfe\x00 not a list\n")
    elif listed == "cut":
        write_list(path, edit=lambda rows: rows[1:])
    elif listed == "other-key":
        write_list(path, key="f" * 64)
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run(listed=path)
    assert code == 2 and why in printed, printed


@pytest.mark.parametrize("row", ["name zorblat", "word " + "a" * 64, "name " + "a" * 63])
def test_a_row_that_is_not_a_kind_and_a_hash_is_red(tmp_path, repo, run, row):
    listed = write_list(tmp_path / "shape.hmac", more=[row])
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run(listed=listed)
    assert code == 2 and "a row is not" in printed, printed
    silent(printed)


def test_a_wrong_key_is_red(repo, run):
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run(key="f" * 64)
    assert code == 2 and "does not open with this key" in printed, printed
    assert "f" * 64 not in printed


@pytest.mark.parametrize("event, payload", [("pull_request", pull_request), ("push", push), ("merge_group", merge_group)])
@pytest.mark.parametrize("key", [None, "", "  "])
def test_a_change_of_ours_without_the_key_is_red(repo, run, event, payload, key):
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run(event=event, payload=payload(repo), key=key)
    assert code == 2 and "INVISIBLE_NAMES_KEY" in printed, printed


@pytest.mark.parametrize("who", [{"head_repo": "someone/fork"}, {"head_repo": None}, {"user": "dependabot[bot]"}])
def test_a_pull_request_that_gets_no_secret_says_it_was_not_checked(repo, run, who):
    repo.commit("a change", {"a.txt": "vexillum\n"})
    code, printed = run(payload=pull_request(repo, **who), key=None)
    assert code == 0, printed
    assert "not checked here: read again in the merge queue / on the push" in printed, printed
    silent(printed)


def test_the_shapes_are_checked_in_a_fork_too(repo, run):
    repo.commit("a change", {"a.txt": "someone" + "@" + "mailbox.net\n"})
    code, printed = run(payload=pull_request(repo, head_repo="someone/fork"), key=None)
    assert code == 1 and "e-mail address" in printed, printed


def test_the_merge_queue_reads_the_change_again(repo, run):
    repo.commit("a change", {"a.txt": "vexillum\n"})
    code, printed = run(event="merge_group", payload=merge_group(repo))
    assert code == 1, printed
    silent(printed)


def test_a_push_to_main_compares_with_what_was_there_before_it(repo, run):
    repo.commit("a change", {"a.txt": "vexillum\n"})
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--ff-only", "work")
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    code, printed = run(event="push", payload=push(repo, ref="refs/heads/main", before=repo.base))
    assert code == 1, printed


def test_a_second_push_of_a_branch_does_not_wash_the_first(repo, run):
    first = repo.commit("a change", {"a.txt": "vexillum\n"})
    repo.commit("more", {"b.txt": "clean\n"})
    code, printed = run(event="push", payload=push(repo, before=first))
    assert code == 1, printed


def test_a_push_to_a_long_lived_branch_reads_what_the_push_adds(repo, run):
    old = repo.commit("already public on this branch", {"a.txt": "vexillum\n"})
    repo.commit("new", {"b.txt": "clean\n"})
    code, printed = run(event="push", payload=push(repo, ref="refs/heads/release/1", before=old))
    assert code == 0, printed
    repo.commit("newer", {"c.txt": "vexillum\n"})
    assert run(event="push", payload=push(repo, ref="refs/heads/release/1", before=old))[0] == 1


def test_a_deleted_branch_and_a_run_by_hand_on_a_branch(repo, run):
    repo.commit("a change", {"a.txt": "vexillum\n"})
    assert run(event="push", payload=push(repo, after=ZERO))[0] == 0
    assert run(event="workflow_dispatch", payload={"repository": {"default_branch": "main"}})[0] == 1


def test_an_attribute_file_of_the_change_does_not_hide_a_line(repo, run):
    repo.commit("a change", {".gitattributes": "*.txt binary\n", "a.txt": "vexillum\n"})
    code, printed = run()
    assert code == 1, printed


def test_git_sees_neither_a_secret_nor_the_repository_of_a_hook(repo, monkeypatch):
    names = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_NAMESPACE", "INVISIBLE_NAMES_KEY", "GITHUB_TOKEN")
    for name in names:
        monkeypatch.setenv(name, "x")
    env = pn.Git(repo.root).env
    assert not sorted(set(names) & {k.upper() for k in env})


@pytest.mark.parametrize("setting", ["textconv", "command"])
def test_a_diff_program_of_the_checkout_does_not_hide_a_line(repo, run, setting):
    repo.commit("a change", {"a.txt": "vexillum\n"})
    attributes = repo.root / ".git" / "info" / "attributes"
    attributes.parent.mkdir(exist_ok=True)
    attributes.write_text("*.txt diff=hide\n", encoding="utf-8")
    repo.git("config", "diff.hide." + setting, "true")
    code, printed = run()
    assert code == 1, printed


def test_a_file_born_binary_and_turned_into_text_is_read(repo, run):
    """git holds both versions as binary ("Binary files differ"): the lines are read all the same."""
    repo.commit("a change", {"a.txt": "vexillum\n\0\n"})
    repo.commit("now it is text", {"a.txt": "vexillum\n"})
    code, printed = run()
    assert code == 1, printed


def merge_main_into_work(repo, main_files, resolution=()):
    """main moves on, work takes it in; `resolution` is what the merge commit changes on top of both."""
    repo.git("checkout", "-q", "main")
    tip = repo.commit("main moves on", main_files)
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    repo.git("checkout", "-q", "work")
    repo.git("merge", "-q", "--no-ff", "--no-commit", "main")
    repo.commit("Merge main", resolution)
    return tip


def test_a_clean_merge_of_main_is_green(repo, run):
    repo.commit("a change", {"a.txt": "text\n"})
    repo.base = merge_main_into_work(repo, {"b.txt": "public\n"})
    code, printed = run()
    assert code == 0, printed


def test_what_main_had_and_took_out_is_not_brought_by_the_merge_that_took_it_in(repo, run):
    """The branch took main in while main had the name, and again after main removed it: that history is already public."""
    repo.commit("a change", {"a.txt": "text\n"})
    merge_main_into_work(repo, {"vexillum.md": "vexillum\n"})
    repo.base = merge_main_into_work(repo, {"vexillum.md": None})
    code, printed = run()
    assert code == 0, printed


@pytest.mark.parametrize("rel, resolution", [("a.txt", {"a.txt": "text\nvexillum\n"}), ("vexillum.md", {"vexillum.md": "x\n"})])
def test_a_name_that_only_the_resolution_of_a_merge_brings_is_red_even_if_taken_out_again(repo, run, rel, resolution):
    repo.commit("a change", {"a.txt": "text\n"})
    repo.base = merge_main_into_work(repo, {"b.txt": "public\n"}, resolution)
    repo.commit("take it out", {rel: None if rel != "a.txt" else "text\n"})
    code, printed = run()
    assert code == 1, printed
    silent(printed)


def test_a_long_lived_branch_that_takes_main_in_does_not_answer_for_it(repo, run):
    before = repo.commit("a change", {"a.txt": "text\n"})
    merge_main_into_work(repo, {"vexillum.md": "vexillum\n"})
    code, printed = run(event="push", payload=push(repo, ref="refs/heads/release/1", before=before))
    assert code == 0, printed


@pytest.mark.parametrize("before", [ZERO, "1" * 40])
def test_a_push_to_main_without_the_commit_it_had_is_red(repo, run, before):
    repo.commit("a change", {"a.txt": "text\n"})
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--ff-only", "work")
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    code, printed = run(event="push", payload=push(repo, ref="refs/heads/main", before=before))
    assert code == 2 and "before this push" in printed, printed


@pytest.mark.parametrize("event", ["schedule", "pull_request_target", "issue_comment", ""])
def test_an_event_the_check_does_not_know_is_red(repo, run, event):
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run(event=event, payload={"repository": {"default_branch": "main"}})
    assert code == 2 and "event" in printed, printed


def by_hand():
    return {"repository": {"full_name": REPO, "default_branch": "main"}}


def last_on_main(repo, how, files):
    """Puts one change at the tip of main, as a merge commit of a branch or as a plain commit, and checks main out."""
    repo.git("checkout", "-q", "main")
    if how == "plain commit":
        sha = repo.commit("a change", files)
    else:
        repo.git("checkout", "-q", "-B", "topic")
        sha = repo.commit("a change", files)
        repo.git("checkout", "-q", "main")
        repo.git("merge", "-q", "--no-ff", "-m", "Merge topic", "topic")
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    return sha


@pytest.mark.parametrize("how", ["merge commit", "plain commit"])
def test_a_run_by_hand_on_main_reads_the_last_merge(repo, run, how):
    last_on_main(repo, how, {"a.txt": "vexillum\n"})
    code, printed = run(event="workflow_dispatch", payload=by_hand())
    assert code == 1 and "added line" in printed, printed
    silent(printed)


@pytest.mark.parametrize("how, commits", [("merge commit", 2), ("plain commit", 1)])
def test_a_run_by_hand_on_main_with_nothing_of_ours_is_green_and_has_read_something(repo, run, how, commits):
    last_on_main(repo, how, {"a.txt": "text\n"})
    code, printed = run(event="workflow_dispatch", payload=by_hand())
    assert code == 0 and "clean (%d commit(s)" % commits in printed, printed


def test_a_run_by_hand_on_main_does_not_read_the_history_before_the_last_merge(repo, run):
    last_on_main(repo, "plain commit", {"vexillum.md": "vexillum\n"})
    last_on_main(repo, "merge commit", {"b.txt": "text\n"})
    code, printed = run(event="workflow_dispatch", payload=by_hand())
    assert code == 0, printed


def test_a_run_by_hand_on_main_reads_the_text_of_the_last_pull_request(repo, run, github):
    sha = last_on_main(repo, "merge commit", {"a.txt": "text\n"})
    github.pulls[sha] = [merged_pull(title="fix/vexillum-probe")]
    code, printed = run(event="workflow_dispatch", payload=by_hand())
    assert code == 1 and "pull request title" in printed, printed
    silent(printed)


def test_a_run_by_hand_on_a_branch_reads_every_commit_of_its_own(repo, run):
    repo.commit("a change", {"a.txt": "vexillum\n"})
    repo.commit("more", {"b.txt": "text\n"})
    code, printed = run(event="workflow_dispatch", payload=by_hand())
    assert code == 1, printed


def test_a_run_by_hand_on_a_branch_with_no_commit_of_its_own_reads_its_last_commit(repo, run):
    last_on_main(repo, "plain commit", {"a.txt": "vexillum\n"})
    repo.git("checkout", "-q", "-B", "work")
    last_on_main(repo, "plain commit", {"b.txt": "text\n"})
    repo.git("checkout", "-q", "work")
    code, printed = run(event="workflow_dispatch", payload=by_hand())
    assert code == 1, printed


def push_to_main(repo):
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--ff-only", "work")
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    return push(repo, ref="refs/heads/main", before=repo.base)


@pytest.mark.parametrize("event, payload", [("merge_group", merge_group), ("push", push_to_main)])
@pytest.mark.parametrize("field, where", [("title", "pull request title"), ("body", "pull request body"),
                                          ("branch", "branch name")])
def test_the_text_of_a_pull_request_is_read_again_where_it_enters(repo, run, github, event, payload, field, where):
    """A fork gets no secret on its pull request: the queue and the push to main ask GitHub for the text."""
    head = repo.commit("a change", {"a.txt": "text\n"})
    pull = merged_pull(**{field: "fix/vexillum-probe"})
    if event == "push":
        github.pulls[head] = [pull]
    else:
        github.numbered[7] = pull  # of a fork: asked by its commits, GitHub answers an empty list here
    code, printed = run(event=event, payload=payload(repo))
    assert code == 1 and where in printed, printed
    silent(printed)


def test_github_is_asked_for_each_commit_with_the_token_of_the_job(repo, run, github):
    first = repo.commit("one", {"a.txt": "text\n"})
    second = repo.commit("two", {"b.txt": "text\n"})
    code, printed = run(event="push", payload=push_to_main(repo),
                        env={"GITHUB_TOKEN": "a-token", "GITHUB_API_URL": "https://api.example.org"})
    assert code == 0, printed
    assert [r.full_url for r in github.asked] == [
        "https://api.example.org/repos/%s/commits/%s/pulls?per_page=100" % (REPO, c) for c in (first, second)]
    assert {r.get_header("Authorization") for r in github.asked} == {"Bearer a-token"}
    assert "a-token" not in printed


@pytest.mark.parametrize("event, payload", [("pull_request", pull_request), ("push", push)])
def test_github_is_not_asked_outside_the_queue_and_the_long_lived_branches(repo, run, github, event, payload):
    repo.commit("a change", {"a.txt": "text\n"})
    assert run(event=event, payload=payload(repo))[0] == 0
    assert not github.asked


def test_text_that_cannot_be_asked_for_is_red(repo, run, github):
    repo.commit("a change", {"a.txt": "text\n"})
    github.down = True
    code, printed = run(event="merge_group", payload=merge_group(repo))
    assert code == 2 and "pull requests of the commits cannot be read" in printed, printed
    silent(printed, "no answer")


def test_the_merge_queue_asks_for_the_pull_request_its_ref_names(repo, run, github):
    repo.commit("a change", {"a.txt": "text\n"})
    ref = "refs/heads/gh-readonly-queue/release/1.x/pr-41-" + "a" * 40
    github.numbered[41] = merged_pull()
    code, printed = run(event="merge_group", payload=merge_group(repo, ref),
                        env={"GITHUB_TOKEN": "a-token", "GITHUB_API_URL": "https://api.example.org"})
    assert code == 0, printed
    assert [r.full_url for r in github.asked] == ["https://api.example.org/repos/%s/pulls/41" % REPO]
    assert github.asked[0].get_header("Authorization") == "Bearer a-token"


@pytest.mark.parametrize("ref", ["refs/heads/main", "refs/heads/gh-readonly-queue/main/pr-7",
                                 "refs/heads/gh-readonly-queue/main/pr-x-" + "a" * 40, ""])
def test_a_merge_group_that_does_not_name_its_pull_request_is_red(repo, run, github, ref):
    repo.commit("a change", {"a.txt": "text\n"})
    payload = merge_group(repo)
    payload["merge_group"]["head_ref"] = ref
    code, printed = run(event="merge_group", payload=payload)
    assert code == 2 and "does not name its pull request" in printed, printed
    del payload["merge_group"]["head_ref"]
    assert run(event="merge_group", payload=payload)[0] == 2


@pytest.mark.parametrize("answer", [None, {"message": "vexillum"}])
def test_a_pull_request_github_does_not_give_is_red(repo, run, github, answer):
    repo.commit("a change", {"a.txt": "text\n"})
    if answer is None:
        del github.numbered[7]
    else:
        github.numbered[7] = answer
    code, printed = run(event="merge_group", payload=merge_group(repo))
    assert code == 2 and "cannot be read from GitHub" in printed, printed
    silent(printed)


@pytest.mark.parametrize("kind, text", [("listed name", "vexillum"), ("listed name", "vexil\0lum"),
                                        ("listed name", "vexillum\0tail"),
                                        ("e-mail address", "someone" + "@" + "mailbox.net"),
                                        ("public address", "93.184" + ".216.34")])
def test_a_nul_byte_does_not_hide_the_lines_of_a_text_file(repo, run, kind, text):
    repo.commit("a change", {"a.txt": "one\nat " + text + " now\n\0\n"})
    code, printed = run()
    assert code == 1 and kind in printed, printed
    silent(printed, text)


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])
@pytest.mark.parametrize("kind, text", [("listed name", "Zorblat Quux"), ("listed name", "Zorblat\r\n# Quux"),
                                        ("e-mail address", "someone" + "@" + "mailbox.net")])
def test_a_utf_16_file_is_read(repo, run, encoding, kind, text):
    first = "# caf\u00e9" if encoding == "utf-16" else "# cafe"  # without its mark only an ASCII file is told from data
    (repo.root / "a.ps1").write_bytes((first + "\r\n# " + text + "\r\n").encode(encoding))
    repo.commit("a change")
    code, printed = run()
    assert code == 1 and kind in printed, printed
    silent(printed, text)


@pytest.mark.parametrize("text, red", [("vexillum", True), ("someone" + "@" + "mailbox.net", False),
                                       ("93.184" + ".216.34", False)])
def test_a_file_of_data_is_read_for_what_is_ours_not_for_the_contacts_of_its_authors(repo, run, text, red):
    """Fonts and archives carry the addresses of who made them."""
    (repo.root / "font.bin").write_bytes(b"\0\x01\xff\xfe\x80\n" + text.encode() + b"\n\0\x9c")
    repo.commit("a font")
    code, printed = run()
    assert code == (1 if red else 0), printed
    silent(printed, text)


def test_a_text_file_in_another_encoding_is_not_data(repo, run):
    """No NUL: git holds it as text, and every shape is looked for, a byte that is not UTF-8 or not."""
    (repo.root / "a.txt").write_bytes(b"caf\xe9 " + ("someone" + "@" + "mailbox.net").encode() + b"\n")
    repo.commit("a change")
    code, printed = run()
    assert code == 1 and "e-mail address" in printed, printed


@pytest.mark.parametrize("lines", ["mork vint\nzul", "mork\nvint zul"])
def test_a_name_of_three_words_broken_over_two_lines_is_red(tmp_path, repo, run, lines):
    listed = write_list(tmp_path / "three.hmac", names=["mork vint zul"])
    repo.commit("a change", {"a.txt": "one two " + lines + " three four\n"})
    code, printed = run(listed=listed)
    assert code == 1 and "1 x listed name in an added line" in printed, printed


@pytest.mark.parametrize("files, message, body, where", [
    ({"a.txt": "one\nabout Zorblat\nQUUX here\n"}, "a change", "", "an added line"),
    ({"a.txt": "text\n"}, "a change\n\nabout zorblat\nquux here", "", "a commit message"),
    ({"a.txt": "text\n"}, "a change", "about zorblat\nquux here", "the pull request body"),
    ({"a.txt": "the grub\nnix here\n"}, "a change", "", "an added line"),
])
def test_a_name_broken_over_two_lines_is_red(repo, run, files, message, body, where):
    repo.commit(message, files)
    code, printed = run(payload=pull_request(repo, body=body))
    assert code == 1 and "1 x listed name in %s" % where in printed, printed
    silent(printed)


@pytest.mark.parametrize("files", [{"a.txt": "zorblat\n\nquux\n"}, {"a.txt": "zorblat\n", "b.txt": "quux\n"},
                                   {"a.txt": "quux\nzorblat\n"}])
def test_words_that_do_not_follow_each_other_are_not_the_name(repo, run, files):
    repo.commit("a change", files)
    code, printed = run()
    assert code == 0, printed


def on_a_base(repo, files):
    repo.git("checkout", "-q", "main")
    repo.base = repo.commit("old", files)
    repo.git("update-ref", "refs/remotes/origin/main", "main")
    repo.git("checkout", "-q", "-B", "work")


@pytest.mark.parametrize("files", [{"a.txt": "one zorblat\ntwo\nquux three\n"},
                                   {"a.txt": "one\ntwo\nthree\nabout zorblat\n", "b.txt": "1\n2\n3\n4\nquux\n"}])
def test_words_added_on_lines_that_are_apart_are_not_the_name(repo, run, files):
    on_a_base(repo, {"a.txt": "one\ntwo\nthree\n", "b.txt": "1\n2\n3\n4\n"})
    repo.commit("a change", files)
    code, printed = run()
    assert code == 0, printed


def test_a_broken_name_is_new_when_one_of_its_lines_is(repo, run):
    on_a_base(repo, {"a.txt": "quux here\nrest\n"})
    repo.commit("a change", {"a.txt": "quux here\nrest\nabout zorblat\nquux here\n"})
    code, printed = run()
    assert code == 1 and "1 x listed name" in printed, printed


def test_a_broken_name_the_base_already_has_is_green(repo, run):
    on_a_base(repo, {"a.txt": "about zorblat\nquux here\nrest\n"})
    repo.commit("a change", {"a.txt": "about zorblat\nquux here\nrest\nabout zorblat\nquux here\n"})
    code, printed = run()
    assert code == 0, printed


def test_the_title_and_the_body_do_not_make_one_name(repo, run):
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run(payload=pull_request(repo, title="about zorblat", body="quux here"))
    assert code == 0, printed


def test_a_name_whole_on_one_line_is_counted_once(repo, run):
    repo.commit("a change", {"a.txt": "zorblat quux\nand more\nof it\n"})
    code, printed = run()
    assert code == 1 and "1 x listed name in an added line" in printed, printed


def test_an_exception_holds_for_a_name_over_two_lines(tmp_path, repo, run):
    listed = write_list(tmp_path / "allowed.hmac", allowed=[(REPO, "docs/about.md", "zorblat quux")])
    repo.commit("a change", {"docs/about.md": "about zorblat\nquux here\n"})
    code, printed = run(listed=listed)
    assert code == 0, printed
    repo.commit("another", {"other.md": "about zorblat\nquux here\n"})
    assert run(listed=listed)[0] == 1


@pytest.mark.parametrize("who", ["author", "committer"])
@pytest.mark.parametrize("part", ["name", "address"])
def test_a_listed_name_in_who_wrote_or_committed_is_red(repo, run, monkeypatch, who, part):
    name, address = ("Vexillum", "t" + "@" + "example.com") if part == "name" else ("t", "t" + "@" + "vexillum.io")
    monkeypatch.setenv("GIT_%s_NAME" % who.upper(), name)
    monkeypatch.setenv("GIT_%s_EMAIL" % who.upper(), address)
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run()
    assert code == 1 and "1 x listed name in a commit's author or committer" in printed, printed
    silent(printed, address)


# A commit GitHub writes itself (its merge button, its queue, its editor) signs the author with the name the account
# shows: no commit of ours chooses it, and red there could only be closed after the fact.
@pytest.mark.parametrize("committer, address, red", [
    ("noreply" + "@" + "github.com", "1+t" + "@" + "users.noreply.github.com", False),
    ("t" + "@" + "example.com", "1+t" + "@" + "users.noreply.github.com", True),
    ("noreply" + "@" + "github.com", "t" + "@" + "example.com", True),
])
def test_the_name_an_account_shows_is_not_read_only_in_what_github_wrote(repo, run, monkeypatch, committer, address, red):
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Vexillum")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", address)
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", committer)
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run()
    assert code == int(red), printed


# The change that brings or edits the action is read by it: its own files hold nothing the plain shapes refuse.
def test_the_action_passes_its_own_shapes():
    for path in sorted(ACTION.iterdir()):
        if path.suffix in (".py", ".md", ".yml"):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                assert not pn.kinds(line, None), (path.name, number)


def test_the_address_of_a_contributor_is_not_a_finding(repo, run, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "jane" + "@" + "hername.net")
    repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run()
    assert code == 0, printed


@pytest.mark.parametrize("own_commit", [True, False])
def test_a_listed_name_in_the_name_of_a_pushed_branch_is_red(repo, run, own_commit):
    if own_commit:
        repo.commit("a change", {"a.txt": "text\n"})
    code, printed = run(event="push", payload=push(repo, ref="refs/heads/fix/vexillum-probe"))
    assert code == 1 and "1 x listed name in the branch name" in printed, printed
    silent(printed)


def test_a_line_that_looks_like_a_diff_header_does_not_blind_the_reader(repo, run):
    repo.commit("a change", {"a.txt": "++ b/elsewhere\nvexillum\n"})
    code, printed = run()
    assert code == 1 and "1 x listed name in an added line" in printed, printed


@pytest.mark.parametrize("depth", ["1", "2"])
def test_a_shallow_checkout_is_red(tmp_path, repo, run, depth):
    """Depth 2 has both ends of the range: only the check itself stops a history that is cut."""
    repo.git("checkout", "-q", "main")
    repo.base = repo.commit("a second commit on main", {"b.txt": "public\n"})
    repo.git("checkout", "-q", "-B", "work")
    repo.commit("a change", {"a.txt": "text\n"})
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", depth, "--branch", "work", repo.root.as_uri(), str(shallow)], check=True,
                   capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
    code, printed = run(root=shallow)
    assert code == 2 and "This checkout is shallow" in printed, printed


def test_a_range_git_does_not_know_is_red(repo, run):
    repo.commit("a change", {"a.txt": "text\n"})
    payload = pull_request(repo)
    payload["pull_request"]["head"]["sha"] = "1" * 40
    code, printed = run(payload=payload)
    assert code == 2, printed


def test_a_failure_of_the_check_itself_is_red_and_quotes_nothing(repo, run):
    code, printed = run(payload='{"pull_request": "vexillum"')
    assert code == 2, printed
    silent(printed, "Traceback", "pull_request\":")


def test_the_places_are_shown_on_a_pc_and_never_in_a_run(tmp_path, repo, capsys):
    repo.commit("a change", {"a.txt": "one\nvexillum\n"})
    listed = write_list(tmp_path / "names.hmac")
    args = ["--list", str(listed), "--root", str(repo.root), "--range", repo.base + ".." + repo.head(), "--show"]
    capsys.readouterr()
    assert pn.main(args, {"INVISIBLE_NAMES_KEY": KEY}) == 1
    printed = capsys.readouterr().out
    assert "a.txt:2" in printed and "vexillum" not in printed, printed
    assert pn.main(args, {"INVISIBLE_NAMES_KEY": KEY, "GITHUB_ACTIONS": "true"}) == 2
    assert "a.txt" not in capsys.readouterr().out


def test_the_log_of_a_red_run_gives_the_command_that_shows_the_places(tmp_path, repo, run, capsys):
    repo.commit("a change", {"a.txt": "vexillum\n"})
    code, printed = run()
    command = [line.strip() for line in printed.splitlines() if "--show" in line]
    assert code == 1 and len(command) == 1, printed
    words = command[0].split()
    args = words[words.index("--range"):]
    listed = write_list(tmp_path / "again.hmac")
    assert pn.main(["--list", str(listed), "--root", str(repo.root), *args], {"INVISIBLE_NAMES_KEY": KEY}) == 1
    assert "a.txt:1" in capsys.readouterr().out


def test_the_action_hands_the_key_to_its_own_script_and_to_nothing_else():
    action = yaml.safe_load((ACTION / "action.yml").read_text(encoding="utf-8"))
    assert list(action["inputs"]) == ["key", "token"]
    assert action["inputs"]["token"]["default"] == "${{ github.token }}"
    assert action["runs"]["using"] == "composite"
    (step,) = action["runs"]["steps"]
    assert "uses" not in step, "a step of another action would see the job that holds the key"
    assert step["env"] == {"INVISIBLE_NAMES_KEY": "${{ inputs.key }}", "GITHUB_TOKEN": "${{ inputs.token }}"}
    assert step["run"].strip() == 'python3 -I "$GITHUB_ACTION_PATH/published_names.py"'


def test_the_script_needs_nothing_but_the_standard_library():
    tree = ast.parse((ACTION / "published_names.py").read_text(encoding="utf-8"))
    wanted = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    wanted |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    outside = sorted(w for w in wanted if w.split(".")[0] not in sys.stdlib_module_names)
    assert not outside, outside


def test_no_file_of_the_action_enters_the_sdist():
    """A bare name of the sdist include list matches at any depth: such a file here would ship to the index, and a replay of the
    last release would build other files than the signed ones."""
    project = tomllib.loads((ACTION.parents[2] / "pyproject.toml").read_text(encoding="utf-8"))
    named = {n for n in project["tool"]["hatch"]["build"]["targets"]["sdist"]["include"] if "/" not in n}
    inside = [p.relative_to(ACTION) for p in ACTION.rglob("*") if "__pycache__" not in p.parts]
    assert "README.md" in named and not [str(p) for p in inside if named.intersection(p.parts)]


def test_the_list_in_the_action_is_one_the_script_can_read():
    """Written by the holder of the key, so only its shape is judged here; the key opens it in the job."""
    listed = ACTION / "names.hmac"
    if not listed.is_file():
        pytest.fail("names.hmac is not there: the check would be red in every repository")
    rows, control = pn.read_list(listed)
    assert any(r.startswith("name ") for r in rows) and control
    assert any(r.startswith("part ") for r in rows), "the name of ours is not looked for inside a word"

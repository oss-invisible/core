"""`ci_regressions.py check` and the `fix` of a row of the repository judged (rule ci-14): `candidate` judges a row only when the commit
it tests contains the fix, so a fix named by a commit that the history does not hold is a row that no run ever judges. `check` is red on
it, and a row of main may then change its `fix`, and only that. The repositories are small real git histories in tmp_path. No network."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ci_regressions.py"
REPO = "oss-invisible/core"
TEST = "tests/test_x.py::test_y"


def _load():
    spec = importlib.util.spec_from_file_location("ci_regressions_fix_ancestry", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


reg = _load()


def git(root, *args):
    identity = ["-c", "user.name=t", "-c", "user.email=t@users.noreply.github.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", "-C", str(root), *identity, *args], capture_output=True, text=True, check=True).stdout.strip()


def commit(root, name):
    (root / name).write_text(name, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", name)
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def history(tmp_path):
    """main carries a fix; a side branch carries the same change under another sha, never merged. HEAD is main."""
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_x.py").write_text("def test_y():\n    pass\n", encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    base = commit(root, "base")
    git(root, "checkout", "-q", "-b", "side")
    side = commit(root, "fix-on-the-side")
    git(root, "checkout", "-q", "main")
    commit(root, "other-work")  # so that the change lands under another sha
    git(root, "cherry-pick", side)
    main_fix = git(root, "rev-parse", "HEAD")
    later = commit(root, "later")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    return {"root": root, "base": base, "side": side, "main": main_fix, "later": later}


def row(sha, **kw):
    return {"test": TEST, "defect": "a click was delivered twice", "fix": "%s@%s" % (REPO, sha), "pr": REPO + "#12",
            "added": "2026-11-25", **kw}


def check(tmp_path, root, rows, main, monkeypatch, capsys, given=REPO, job=REPO):
    """`given` is --repo, read only for a --root with no GitHub `origin`; `job` is the repository of the job, which decides nothing."""
    monkeypatch.setenv("GITHUB_REPOSITORY", job)
    argv = ["check", "--registry", str(tmp_path / "r.json"), "--root", str(root), "--python", sys.executable]
    if given is not None:
        argv += ["--repo", given]
    (tmp_path / "r.json").write_text(json.dumps(rows), encoding="utf-8")
    if main is not None:
        (tmp_path / "m.json").write_text(json.dumps(main), encoding="utf-8")
        argv += ["--main-registry", str(tmp_path / "m.json")]
    code = reg.main(argv)
    return code, capsys.readouterr().out


def test_a_row_whose_fix_the_commit_judged_does_not_contain_is_red(tmp_path, history, monkeypatch, capsys):
    code, out = check(tmp_path, history["root"], [row(history["side"])], None, monkeypatch, capsys)
    assert code == 1 and history["side"][:12] in out and "would never judge" in out and "patch-id" in out, out


def test_a_row_of_main_may_trade_a_fix_that_main_lacks_for_one_that_it_holds(tmp_path, history, monkeypatch, capsys):
    code, out = check(tmp_path, history["root"], [row(history["main"])], [row(history["side"])], monkeypatch, capsys)
    assert code == 0 and "corrected" in out, out


@pytest.mark.parametrize("was, now, extra", [
    ("base", "main", {}),                                    # main's fix is in main already: it stays
    ("side", "main", {"defect": "another defect"}),          # only the fix may change
    ("side", "side_of_side", {}),                            # the new one is not in main either
])
def test_every_other_change_of_a_row_of_main_stays_red(tmp_path, history, monkeypatch, capsys, was, now, extra):
    git(history["root"], "checkout", "-q", "side")
    history["side_of_side"] = commit(history["root"], "more-on-the-side")
    git(history["root"], "checkout", "-q", "main")
    code, out = check(tmp_path, history["root"], [row(history[now], **extra)], [row(history[was])], monkeypatch, capsys)
    assert code == 1 and "a row of main changed" in out, out


def test_a_checkout_one_commit_deep_is_completed_before_the_ancestry_is_asked(tmp_path, history, monkeypatch, capsys):
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--depth", "1", history["root"].as_uri(), str(clone)], capture_output=True, check=True)
    code, out = check(tmp_path, clone, [row(history["main"])], None, monkeypatch, capsys)
    assert code == 0, out


def checkout_of(root, repo=REPO):
    """The remote of a normal actions/checkout, the GitHub URL of the repository, written as data in .git/config: nothing is contacted."""
    with (root / ".git" / "config").open("a", encoding="utf-8") as config:
        config.write('[remote "origin"]\n\turl = https://github.com/%s.git\n' % repo)


def test_the_repository_judged_is_the_one_of_root_origin_never_the_jobs(tmp_path, history, monkeypatch, capsys):
    """A job of one repository runs the registry of another one that it checked out: a fix of the job's repository is not judged there."""
    checkout_of(history["root"], "oss-invisible/playwright")
    rows = [row(history["side"])]  # a fix of the core, on a commit that the checkout does not hold in its history
    code, out = check(tmp_path, history["root"], rows, None, monkeypatch, capsys, given=None, job=REPO)
    assert code == 0 and "0 row(s) of oss-invisible/playwright judged, 1 of another repository not judged" in out, out


def test_a_normal_checkout_says_how_many_rows_it_judged(tmp_path, history, monkeypatch, capsys):
    checkout_of(history["root"])
    code, out = check(tmp_path, history["root"], [row(history["main"])], None, monkeypatch, capsys, given=None, job="o/other")
    assert code == 0 and "1 row(s) of oss-invisible/core judged, 0 of another repository" in out, out
    assert "not checked" not in out, out


def test_a_root_with_no_github_origin_and_no_repo_says_that_nothing_was_judged(tmp_path, history, monkeypatch, capsys):
    code, out = check(tmp_path, history["root"], [row(history["side"])], None, monkeypatch, capsys, given=None)
    assert code == 0 and "fix ancestry not checked" in out, out


def test_a_new_fix_that_carries_another_change_than_the_old_one_is_red(tmp_path, history, monkeypatch, capsys):
    code, out = check(tmp_path, history["root"], [row(history["later"])], [row(history["side"])], monkeypatch, capsys)
    assert code == 1 and "does not carry the change" in out, out


def test_a_shallow_checkout_whose_history_cannot_be_fetched_is_red(tmp_path, history, monkeypatch, capsys):
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--depth", "1", history["root"].as_uri(), str(clone)], capture_output=True, check=True)
    git(clone, "remote", "set-url", "origin", (tmp_path / "gone").as_uri())
    code, out = check(tmp_path, clone, [row(history["main"])], None, monkeypatch, capsys)
    assert code == 1 and "cannot be fetched" in out, out


def test_a_shallow_checkout_that_another_process_completed_meanwhile_is_judged(tmp_path, history, monkeypatch, capsys):
    """Two runs of the checker share one checkout: the second one's `fetch --unshallow` finds a complete repository and git refuses it."""
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--depth", "1", history["root"].as_uri(), str(clone)], capture_output=True, check=True)
    ask, done = reg._git_out, []

    def with_another_run(gitdir, *args):
        if "--unshallow" in args and not done:
            done.append(git(clone, "fetch", "-q", "--unshallow", "origin"))
        return ask(gitdir, *args)

    monkeypatch.setattr(reg, "_git_out", with_another_run)
    code, out = check(tmp_path, clone, [row(history["main"])], None, monkeypatch, capsys)
    assert done and code == 0 and "cannot be fetched" not in out, out

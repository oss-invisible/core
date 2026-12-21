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
    main_fix = commit(root, "fix-on-main")
    commit(root, "later")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    return {"root": root, "base": base, "side": side, "main": main_fix}


def row(sha, **kw):
    return {"test": TEST, "defect": "a click was delivered twice", "fix": "%s@%s" % (REPO, sha), "pr": REPO + "#12",
            "added": "2026-11-25", **kw}


def check(tmp_path, root, rows, main, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    argv = ["check", "--registry", str(tmp_path / "r.json"), "--root", str(root), "--python", sys.executable]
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

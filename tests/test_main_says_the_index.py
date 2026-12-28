"""At the end of a publication main is compared with the index (scripts/ci_main_says_the_index.py, publish.yml).

Both failures it reads were seen: the index served a number newer than main's, and main's PUBLISHED.json did not record it.
"""
from __future__ import annotations

import io
import json
import os
import pathlib
import subprocess
import sys
import tarfile
import zipfile

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ci_main_says_the_index as script  # noqa: E402

from invisible_core import release  # noqa: E402

pytestmark = pytest.mark.unit


def test_main_that_declares_an_older_number_than_the_index_serves_is_red():
    found = script.problems(served=["79.91.0", "79.92.0"], declared="79.91.0", recorded={"79.91.0", "79.92.0"})
    assert len(found) == 1 and "main declares 79.91.0 and the index serves 79.92.0" in found[0]


def test_a_served_version_that_main_does_not_record_is_red():
    found = script.problems(served=["79.91.0", "79.92.0"], declared="79.92.0", recorded={"79.91.0"})
    assert found == ["on the index and not in PUBLISHED.json of main: 79.92.0"]


def test_main_ahead_of_the_index_and_recording_every_served_version_is_green():
    assert script.problems(served=["79.91.0", "79.92.0"], declared="79.93.0", recorded={"79.91.0", "79.92.0"}) == []


def test_numbers_are_compared_as_numbers():
    assert script.problems(served=["79.9.0", "79.10.0"], declared="79.10.0", recorded={"79.9.0", "79.10.0"}) == []
    assert script.problems(served=["79.9.0", "79.10.0"], declared="79.9.0", recorded={"79.9.0", "79.10.0"})


def test_a_withdrawn_version_is_not_asked_for():
    releases = {"1.0.0": [{"yanked": False}], "1.1.0": [{"yanked": True}], "1.2.0": []}
    assert script.served_versions(releases) == ["1.0.0"]


def test_an_index_with_nothing_usable_after_a_publication_is_red():
    assert script.problems(served=[], declared="1.0.0", recorded=set())


def _tree(tmp_path: pathlib.Path, *, declared: str, recorded: list) -> pathlib.Path:
    package = tmp_path / "src" / "invisible_core"
    package.mkdir(parents=True, exist_ok=True)
    (package / "_version.py").write_text("__version__ = %r\n" % declared, encoding="utf-8")
    (tmp_path / "PUBLISHED.json").write_text(json.dumps({"released": [{"version": v} for v in recorded]}), encoding="utf-8")
    return tmp_path


def _git(repo: pathlib.Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    base = ["git", "-c", "user.name=test", "-c", "user.email=test@users.noreply.github.com", "-c", "commit.gpgsign=false",
            "-c", "core.hooksPath=no-hooks", "-c", "core.autocrlf=false"]
    done = subprocess.run(base + list(args), cwd=repo, env=env, capture_output=True, text=True, check=True, timeout=60)
    return done.stdout.strip()


def _signed(folder: pathlib.Path, body: str) -> dict:
    """The two files of 2.0.0 in `folder`, and the entry `record` writes for them."""
    folder.mkdir()
    wheel = folder / "invisible_core-2.0.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("invisible_core/a.py", body)
        z.writestr("invisible_core-2.0.0.dist-info/RECORD", "")
    sdist = folder / "invisible_core-2.0.0.tar.gz"
    with tarfile.open(sdist, "w:gz") as tf:
        info = tarfile.TarInfo("invisible_core-2.0.0/a.py")
        info.size = len(body.encode())
        tf.addfile(info, io.BytesIO(body.encode()))
    return {"version": "2.0.0", "wheel_filename": wheel.name, "sdist_filename": sdist.name,
            "wheel": {"digest": release.manifest_digest(release.wheel_manifest(wheel))},
            "sdist": {"digest": release.manifest_digest(release.sdist_manifest(sdist))}}


class _Publication:
    """The released commit of 2.0.0, on main or on the line release/2.x, its signed files, and a main that does not record them yet."""

    index = staticmethod(lambda: {"1.0.0": [{}], "2.0.0": [{}]})

    def __init__(self, tmp_path: pathlib.Path, monkeypatch, *, from_line: bool = False):
        self.entry = _signed(tmp_path / "dist", "x = 1\n")
        self.main = _tree(tmp_path / "main", declared="2.0.0", recorded=["1.0.0"])
        self.repo = tmp_path / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        self.old = self.commit({"a": "1"}, "older")
        self.released = self.commit({"a": "2"}, "released")
        _git(self.repo, "update-ref", "refs/remotes/origin/main", self.old if from_line else self.released)
        if from_line:
            _git(self.repo, "update-ref", "refs/remotes/origin/release/2.x", self.released)
        self.dist = tmp_path / "dist"
        monkeypatch.chdir(self.repo)
        for name in [n for n in os.environ if n.startswith("GIT_")]:
            monkeypatch.delenv(name)
        monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")

    def commit(self, files: dict, message: str) -> str:
        for name, body in files.items():
            (self.repo / name).write_text(body, encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", message)
        return _git(self.repo, "rev-parse", "HEAD")

    def branch(self, entries: list, *, base: str | None = None) -> None:
        _git(self.repo, "checkout", "-q", "--detach", base or self.released)
        head = self.commit({"PUBLISHED.json": json.dumps({"released": [{"version": "1.0.0"}, *entries]})}, "record")
        _git(self.repo, "update-ref", "refs/remotes/origin/ledger/2.0.0", head)

    def run(self) -> int:
        return script.main(["--tree", str(self.main), "--published", "2.0.0", "--commit", self.released, "--dist", str(self.dist),
                            "--waiting", "origin/ledger/2.0.0", "--default", "main"], index=self.index)


def test_the_entry_that_waits_on_the_ledger_branch_is_read_there(tmp_path, monkeypatch, capsys):
    publication = _Publication(tmp_path, monkeypatch)
    publication.branch([publication.entry])
    assert publication.run() == 0, capsys.readouterr().out
    out = capsys.readouterr().out
    assert "::warning::" in out and "gh pr create -R owner/repo --base main --head ledger/2.0.0" in out, out


def test_the_entry_of_a_release_from_a_line_is_not_the_record_of_main(tmp_path, monkeypatch, capsys):
    """Its pull request goes into the line: main still has to record the version, by a pull request of its own."""
    publication = _Publication(tmp_path, monkeypatch, from_line=True)
    publication.branch([publication.entry])
    assert publication.run() == 1
    out = capsys.readouterr().out
    assert "gh pr create -R owner/repo --base release/2.x --head ledger/2.0.0" in out, out
    assert "not in PUBLISHED.json of main: 2.0.0" in out, out


@pytest.mark.parametrize("missing", ["--commit", "--dist"])
def test_the_branch_is_not_read_without_what_it_is_compared_with(tmp_path, monkeypatch, missing):
    publication = _Publication(tmp_path, monkeypatch)
    publication.branch([publication.entry])
    args = ["--tree", str(publication.main), "--published", "2.0.0", "--waiting", "origin/ledger/2.0.0", "--default", "main",
            "--commit", publication.released, "--dist", str(publication.dist)]
    del args[args.index(missing):args.index(missing) + 2]
    with pytest.raises(SystemExit) as stopped:
        script.main(args, index=publication.index)
    assert stopped.value.code == 2


def test_a_ledger_branch_that_is_not_there_is_red(tmp_path, monkeypatch, capsys):
    publication = _Publication(tmp_path, monkeypatch)
    assert publication.run() == 1
    out = capsys.readouterr().out
    assert "ledger/2.0.0 is not there" in out and "not in PUBLISHED.json of main: 2.0.0" in out, out


def _other_wheel(entry):
    return {**entry, "wheel": {"digest": "0" * 64}}


def _other_sdist(entry):
    return {**entry, "sdist": {"digest": "0" * 64}}


def _other_name(entry):
    return {**entry, "wheel_filename": "invisible_core-2.0.1-py3-none-any.whl"}


@pytest.mark.parametrize("change, said", [
    (lambda entry: [], "records no 2.0.0"),
    (lambda entry: [{**entry, "version": "2.0.1"}], "records no 2.0.0"),
    (lambda entry: [{"version": "2.0.0"}], "the wheel"),
    (lambda entry: [_other_wheel(entry)], "the wheel"),
    (lambda entry: [_other_sdist(entry)], "the sdist"),
    (lambda entry: [_other_name(entry)], "the wheel"),
])
def test_a_ledger_branch_with_another_entry_is_red(tmp_path, monkeypatch, capsys, change, said):
    publication = _Publication(tmp_path, monkeypatch)
    publication.branch(change(publication.entry))
    assert publication.run() == 1
    out = capsys.readouterr().out
    assert said in out and "not in PUBLISHED.json of main: 2.0.0" in out, out


def test_a_ledger_branch_that_does_not_sit_on_the_released_commit_is_red(tmp_path, monkeypatch, capsys):
    publication = _Publication(tmp_path, monkeypatch)
    publication.branch([publication.entry], base=publication.old)
    assert publication.run() == 1
    assert "does not sit on the released commit" in capsys.readouterr().out


def test_an_entry_main_already_records_needs_no_branch_and_is_still_compared(tmp_path, monkeypatch, capsys):
    publication = _Publication(tmp_path, monkeypatch)
    ledger = publication.main / "PUBLISHED.json"
    ledger.write_text(json.dumps({"released": [{"version": "1.0.0"}, publication.entry]}), encoding="utf-8")
    assert publication.run() == 0, capsys.readouterr().out
    ledger.write_text(json.dumps({"released": [{"version": "1.0.0"}, _other_wheel(publication.entry)]}), encoding="utf-8")
    assert publication.run() == 1
    assert "PUBLISHED.json of main" in capsys.readouterr().out


def test_the_branch_brings_one_entry_and_no_other_version(tmp_path, monkeypatch, capsys):
    """Another served version that main does not record stays red, whatever the branch records."""
    publication = _Publication(tmp_path, monkeypatch)
    publication.branch([{"version": "1.5.0"}, publication.entry])
    publication.index = lambda: {"1.0.0": [{}], "1.5.0": [{}], "2.0.0": [{}]}
    assert publication.run() == 1
    assert "not in PUBLISHED.json of main: 1.5.0" in capsys.readouterr().out


def test_the_command_reads_the_tree_it_is_given(tmp_path, capsys):
    tree = _tree(tmp_path, declared="2.0.0", recorded=["1.0.0"])
    index = lambda: {"1.0.0": [{}], "2.0.0": [{}]}  # noqa: E731
    assert script.main(["--tree", str(tree)], index=index) == 1
    assert "not in PUBLISHED.json of main: 2.0.0" in capsys.readouterr().out
    (tree / "PUBLISHED.json").write_text(json.dumps({"released": [{"version": "1.0.0"}, {"version": "2.0.0"}]}), encoding="utf-8")
    assert script.main(["--tree", str(tree)], index=index) == 0


def test_the_version_just_uploaded_counts_while_the_index_page_lags(tmp_path, capsys):
    tree = _tree(tmp_path, declared="1.0.0", recorded=["1.0.0"])
    lagging = lambda: {"1.0.0": [{}]}  # noqa: E731
    assert script.main(["--tree", str(tree)], index=lagging) == 0
    assert script.main(["--tree", str(tree), "--published", "2.0.0"], index=lagging) == 1
    out = capsys.readouterr().out
    assert "main declares 1.0.0 and the index serves 2.0.0" in out and "not in PUBLISHED.json of main: 2.0.0" in out


def test_the_publication_ends_by_comparing_main_with_the_index():
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8"))["jobs"]
    job = jobs["main-says-the-index"]
    assert "release" in job["needs"]
    checkouts = [s["with"] for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert any(w.get("path") == "main" and w.get("ref") == "${{ github.event.repository.default_branch }}" for w in checkouts), checkouts
    runs = "\n".join(str(s.get("run", "")) for s in job["steps"])
    assert "scripts/ci_main_says_the_index.py --tree main" in runs
    assert "ledger/$VERSION" in runs, "the record that still waits in its own pull request is read from that branch"
    assert '--published "$VERSION"' in runs
    # the entry is compared, not only found: the signed files, the released commit, the branch
    for flag in ('--commit "$SHA"', "--dist dist", '--waiting "origin/ledger/$VERSION"', '--default "$DEFAULT"'):
        assert flag in runs, flag
    loaded = [s["with"] for s in job["steps"] if str(s.get("uses", "")).startswith("actions/download-artifact@")]
    assert loaded == [{"name": "verified-dist", "path": "dist"}]
    assert 'signed_dist.py check dist "$DIGESTS"' in runs and "gate" in job["needs"]
    assert job["permissions"] == {"contents": "read"}

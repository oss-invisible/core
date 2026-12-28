"""At the end of a publication main is compared with the index (scripts/ci_main_says_the_index.py, publish.yml).

Both failures it reads were seen: the index served a number newer than main's, and main's PUBLISHED.json did not record it.
"""
from __future__ import annotations

import json
import pathlib
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ci_main_says_the_index as script  # noqa: E402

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
    package.mkdir(parents=True)
    (package / "_version.py").write_text("__version__ = %r\n" % declared, encoding="utf-8")
    (tmp_path / "PUBLISHED.json").write_text(json.dumps({"released": [{"version": v} for v in recorded]}), encoding="utf-8")
    return tmp_path


def test_the_command_reads_the_tree_and_the_ledger_it_is_given(tmp_path, capsys):
    tree = _tree(tmp_path, declared="2.0.0", recorded=["1.0.0"])
    index = lambda: {"1.0.0": [{}], "2.0.0": [{}]}  # noqa: E731
    assert script.main(["--tree", str(tree)], index=index) == 1
    assert "not in PUBLISHED.json of main: 2.0.0" in capsys.readouterr().out
    pending = tmp_path / "pending.json"
    pending.write_text(json.dumps({"released": [{"version": "1.0.0"}, {"version": "2.0.0"}]}), encoding="utf-8")
    assert script.main(["--tree", str(tree), "--ledger", str(pending)], index=index) == 0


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

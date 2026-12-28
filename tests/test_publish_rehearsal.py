"""scripts/publish_rehearsal.py: what the index and GitHub judge on the day of a publication, asked without publishing anything."""
from __future__ import annotations

import io
import pathlib
import sys
import tarfile
import urllib.error
import zipfile

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))

import publish_rehearsal as rehearsal  # noqa: E402

KNOWN = {"Programming Language :: Python :: 3"}
NOREPLY = "1+a@users.noreply.github.com"


def _files(dist: pathlib.Path, *, name="invisible-core", version="79.93.0", extra=()) -> pathlib.Path:
    dist.mkdir()
    text = "Metadata-Version: 2.4\nName: %s\nVersion: %s\n" % (name, version)
    text += "".join(line + "\n" for line in ("Classifier: Programming Language :: Python :: 3", *extra))
    with zipfile.ZipFile(dist / "invisible_core-79.93.0-py3-none-any.whl", "w") as wheel:
        wheel.writestr("invisible_core-79.93.0.dist-info/METADATA", text)
    with tarfile.open(dist / "invisible_core-79.93.0.tar.gz", "w:gz") as sdist:
        data = text.encode("utf-8")
        info = tarfile.TarInfo("invisible_core-79.93.0/PKG-INFO")
        info.size = len(data)
        sdist.addfile(info, io.BytesIO(data))
    return dist


def test_the_two_files_the_index_takes_are_accepted(tmp_path):
    assert rehearsal.package_problems(_files(tmp_path / "dist"), "79.93.0", KNOWN) == []


@pytest.mark.parametrize("made, said", [
    (dict(name="invisible-playwright"), "names the project"),
    (dict(version="79.92.0"), "declares version '79.92.0'"),
    (dict(extra=("Requires-Dist: x @ https://example.org/x.whl",)), "dependency given by URL"),
    (dict(extra=("Classifier: Private :: Nobody",)), "does not know the classifier"),
])
def test_what_the_index_would_refuse_is_said_for_both_files(tmp_path, made, said):
    found = rehearsal.package_problems(_files(tmp_path / "dist", **made), "79.93.0", KNOWN)
    assert len(found) == 2 and all(said in problem for problem in found), found


def test_a_file_more_than_the_two_is_refused(tmp_path):
    dist = _files(tmp_path / "dist")
    (dist / "notes.txt").write_text("x", encoding="utf-8")
    (found,) = rehearsal.package_problems(dist, "79.93.0", KNOWN)
    assert "notes.txt" in found


def test_a_file_over_the_limit_of_the_index_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(rehearsal, "SIZE_LIMIT", 10)
    found = rehearsal.package_problems(_files(tmp_path / "dist"), "79.93.0", KNOWN)
    assert len(found) == 2 and all("over the 10 the index takes" in problem for problem in found), found


@pytest.mark.parametrize("on_index, replay, said", [
    (False, False, ""), (True, False, "already on the index"), (True, True, ""), (False, True, "the index does not have it"),
])
def test_a_new_version_is_free_and_a_replayed_one_is_out(on_index, replay, said):
    found = rehearsal.free_problems(on_index, "79.93.0", replay)
    assert (found == []) if not said else (len(found) == 1 and said in found[0]), found


def _urlopen(*codes):
    asked = list(codes)

    def open_(url, timeout):
        assert url == "https://pypi.org/pypi/invisible-core/79.93.0/json"
        code = asked.pop(0)
        if code != 200:
            raise urllib.error.HTTPError(url, code, "no", {}, None)
        return io.BytesIO(b"{}")

    return open_


@pytest.mark.parametrize("codes, there", [((200,), True), ((404,), False), ((503, 200), True)])
def test_the_index_is_asked_again_until_it_says_yes_or_no(monkeypatch, codes, there):
    monkeypatch.setattr(rehearsal.urllib.request, "urlopen", _urlopen(*codes))
    assert rehearsal.version_on_index("79.93.0", pause=0) is there


def test_an_index_that_does_not_answer_is_neither(monkeypatch):
    monkeypatch.setattr(rehearsal.urllib.request, "urlopen", _urlopen(503, 503))
    with pytest.raises(RuntimeError, match="neither present nor absent"):
        rehearsal.version_on_index("79.93.0", tries=2, pause=0)


def _rulesets(**more):
    email = {"operator": "regex", "pattern": r"(@users\.noreply\.github\.com|^noreply@github\.com)$"}
    rows = [
        {"id": 1, "name": "number", "target": "tag", "enforcement": "active", "conditions": {"ref_name": {"include": ["refs/tags/v*"]}},
         "rules": [{"type": "tag_name_pattern", "parameters": {"operator": "regex", "pattern": r"^v79\.[0-9]+\.[0-9]+$"}}]},
        {"id": 2, "name": "emails", "target": "tag", "enforcement": "active", "conditions": {"ref_name": {"include": ["~ALL"]}},
         "rules": [{"type": "commit_author_email_pattern", "parameters": email}, {"type": "committer_email_pattern", "parameters": email}]},
        {"id": 3, "name": "immutable", "target": "tag", "enforcement": "active", "conditions": {"ref_name": {"include": ["refs/tags/v*"]}},
         "rules": [{"type": "deletion"}, {"type": "update"}, {"type": "non_fast_forward"}]},
    ]
    return rows + list(more.values())


def _commit(email=NOREPLY):
    return {"author": {"email": email}, "committer": {"email": "noreply@github.com"}, "message": "m"}


def test_the_tag_of_a_release_is_admitted_by_the_rules_of_the_repository():
    assert rehearsal.tag_rule_problems(_rulesets(), "v79.94.0", _commit()) == []


@pytest.mark.parametrize("tag, commit, said", [
    ("v80.0.0", _commit(), "tag_name_pattern"),
    ("v79.94.0", _commit("a@example.org"), "commit_author_email_pattern"),
])
def test_a_tag_the_rules_refuse_is_said_before_the_upload(tag, commit, said):
    (found,) = rehearsal.tag_rule_problems(_rulesets(), tag, commit)
    assert said in found, found


@pytest.mark.parametrize("rule, said", [("creation", "restricts who creates"), ("required_status_checks", "cannot judge")])
def test_a_rule_that_restricts_or_is_not_known_is_said(rule, said):
    more = {"id": 4, "name": "more", "target": "tag", "enforcement": "active", "conditions": {"ref_name": {"include": ["~ALL"]}},
            "rules": [{"type": rule}]}
    (found,) = rehearsal.tag_rule_problems(_rulesets(more=more), "v79.94.0", _commit())
    assert said in found, found


def test_a_token_that_reads_no_rule_does_not_pass():
    (found,) = rehearsal.tag_rule_problems([], "v79.94.0", _commit())
    assert "no active tag ruleset" in found


def _environment(*reviewers):
    return {"deployment_branch_policy": {"custom_branch_policies": True}, "protection_rules": [{"type": r} for r in reviewers]}


def test_the_environment_of_the_upload_admits_the_release_line_and_says_what_it_waits_for():
    policies = [{"name": "release/*", "type": "branch"}, {"name": "v*", "type": "tag"}]
    assert rehearsal.environment_findings(_environment(), policies, "release/79.x") == ([], [])
    refused, waits = rehearsal.environment_findings(_environment("required_reviewers"), policies[1:], "release/79.x")
    assert "does not admit the branch release/79.x" in refused[0] and "approve" in waits[0]
    assert rehearsal.environment_findings(None, [], "release/79.x")[0]


def _api(existing=(), policy="release/*"):
    def api(path):
        repo = "repos/o/core/"
        if path.startswith(repo + "rulesets?"):
            return [{"id": r["id"]} for r in _rulesets()]
        if path.startswith(repo + "rulesets/"):
            number = int(path.split("/")[-1].split("?")[0])
            return next(r for r in _rulesets() if r["id"] == number)
        if path == repo + "git/commits/abc":
            return _commit()
        if path.startswith(repo + "git/ref/tags/"):
            return {} if "tag" in existing else None
        if path.startswith(repo + "releases/tags/"):
            return {} if "release" in existing else None
        if path == repo + "environments/pypi":
            return _environment()
        assert path.startswith(repo + "environments/pypi/deployment-branch-policies"), path
        return {"branch_policies": [{"name": policy, "type": "branch"}]}

    return api


@pytest.mark.parametrize("existing, replay, said", [
    ((), False, ""), (("tag", "release"), True, ""), (("tag",), False, "already exists"), (("tag",), True, "has only ['tag']"),
    ((), True, "neither a tag nor a release"),
])
def test_a_new_tag_must_be_free_and_a_replayed_one_complete(existing, replay, said):
    found, waits = rehearsal.rules_findings("o/core", "79.94.0", "abc", replay, api=_api(existing))
    assert waits == []
    assert (found == []) if not said else (len(found) == 1 and said in found[0]), found


def test_a_line_the_environment_does_not_admit_is_said():
    found, _ = rehearsal.rules_findings("o/core", "79.94.0", "abc", False, api=_api(policy="v*"))
    assert "does not admit the branch release/79.x" in found[0]


def test_what_is_not_tried_is_printed_and_written_to_the_summary(tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert rehearsal.main(["outside"]) == 0
    printed = capsys.readouterr().out
    assert all(f"**{what}**" in printed for what in rehearsal.NOT_REHEARSED)
    assert summary.read_text(encoding="utf-8") == printed


@pytest.mark.parametrize("problems, code", [([], 0), (["the tag is taken"], 1)])
def test_a_problem_makes_the_step_red(monkeypatch, capsys, problems, code):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(rehearsal, "rules_findings", lambda *args: (problems, ["the upload waits"]))
    assert rehearsal.main(["rules", "--repo", "o/core", "--version", "79.94.0", "--sha", "abc"]) == code
    printed = capsys.readouterr().out
    assert "::notice::the upload waits" in printed
    assert ("::error::the tag is taken" in printed) is bool(problems)

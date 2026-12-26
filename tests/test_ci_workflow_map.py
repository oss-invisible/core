"""The check that keeps the Markdown and the workflows together (scripts/workflow_map.py).

Each of its three reds is made here on a small repository, and each is preceded by the green
it starts from, so a red is the change's and nothing else's.
"""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("workflow_map", ROOT / "scripts" / "workflow_map.py")
workflow_map = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(workflow_map)

CI = """\
name: ci
on:
  push:
    branches: [main]
  pull_request:
jobs:
  tests:
    runs-on: ubuntu-latest
    steps:
      - run: pytest
  gate:
    needs: [tests]
    runs-on: ubuntu-latest
    steps:
      - run: echo ok
"""

DOC = f"""\
# The rounds

`ci.yml` runs on every pull request; the job `tests` is what `gate` waits for.

{workflow_map.BEGIN}
{workflow_map.END}
"""


def repo(tmp_path: Path, doc: str = DOC) -> Path:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(CI, encoding="utf-8")
    (tmp_path / "docs" / "CI.md").write_text(doc, encoding="utf-8")
    assert workflow_map.main(["--root", str(tmp_path)]) == 0
    return tmp_path


def problems(root: Path) -> list[str]:
    found = workflow_map.Map(root)
    return found.block_problems() + found.name_problems()


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_the_generated_table_says_what_the_workflow_says(tmp_path):
    root = repo(tmp_path)
    assert problems(root) == []
    assert workflow_map.main(["--root", str(root), "--check"]) == 0
    text = (root / "docs" / "CI.md").read_text(encoding="utf-8")
    assert ("| `ci.yml` | push (branches: main), pull_request | tests, gate | gate: tests "
            "| the merge (required check `gate`) |") in text


@pytest.mark.parametrize("old, new", [
    ("  pull_request:\n", "  pull_request:\n  merge_group:\n"),
    ("needs: [tests]", "needs: []"),
])
def test_red_when_a_workflow_changes_and_the_table_does_not(tmp_path, old, new):
    root = repo(tmp_path)
    edit(root / ".github" / "workflows" / "ci.yml", old, new)
    assert any(p.startswith("block:") for p in problems(root))
    assert workflow_map.main(["--root", str(root), "--check"]) == 1
    assert workflow_map.main(["--root", str(root)]) == 0
    assert problems(root) == []


@pytest.mark.parametrize("sentence, name", [
    ("`nightly.yml` repeats it.", "nightly.yml"),
    ("The `nightly` workflow repeats it.", "nightly"),
    ("The job `lint` runs first.", "lint"),
    ("The `lint` job runs first.", "lint"),
    ("The jobs `tests` and `lint` run first.", "lint"),
    ("See `ci.yml`:lint.", "lint"),
    ("See ci.yml:lint.", "lint"),
    ("The `lint` and `tests` jobs run first.", "lint"),
    ("The jobs `tests`, `gate`, and `lint` run first.", "lint"),
    ("See `ci.yml`: `lint`.", "lint"),
])
def test_red_when_a_document_names_what_does_not_exist(tmp_path, sentence, name):
    root = repo(tmp_path)
    assert problems(root) == []
    (root / "docs" / "more.md").write_text(sentence + "\n", encoding="utf-8")
    found = problems(root)
    assert len(found) == 1 and f"`{name}`" in found[0] and "docs/more.md:1" in found[0], found


@pytest.mark.parametrize("sentence, name", [
    ("It is the job\n`lint` that runs first.", "lint"),
    ("The `lint`\njob runs first.", "lint"),
    ("> The `nightly`\n> workflow repeats it.", "nightly"),
])
def test_red_when_the_name_and_its_word_are_on_two_lines(tmp_path, sentence, name):
    root = repo(tmp_path)
    (root / "docs" / "more.md").write_text(sentence + "\n", encoding="utf-8")
    found = problems(root)
    assert len(found) == 1 and f"`{name}`" in found[0] and "docs/more.md:1" in found[0], found


@pytest.mark.parametrize("sentence", [
    "The job `one` of `ci.yml` is red.",
    "The `one` job in .github/workflows/ci.yml is red.",
])
def test_red_when_a_job_is_said_to_be_of_a_workflow_that_has_not_it(tmp_path, sentence):
    root = repo(tmp_path)
    (root / ".github" / "workflows" / "extra.yml").write_text(
        "on: workflow_dispatch\njobs:\n  one:\n    runs-on: ubuntu-latest\n    steps:\n      - run: 'true'\n",
        encoding="utf-8")
    assert workflow_map.main(["--root", str(root)]) == 0
    (root / "docs" / "more.md").write_text("The job `one` of `extra.yml` is red.\n", encoding="utf-8")
    assert problems(root) == []
    (root / "docs" / "other.md").write_text(sentence + "\n", encoding="utf-8")
    assert problems(root) == ["docs/other.md:1: names the job `one` of `ci.yml`, which it does not have"]


def test_red_when_no_document_names_a_workflow(tmp_path):
    root = repo(tmp_path)
    (root / ".github" / "workflows" / "extra.yml").write_text(
        "on: workflow_dispatch\njobs:\n  one:\n    runs-on: ubuntu-latest\n    steps:\n      - run: 'true'\n",
        encoding="utf-8")
    assert workflow_map.main(["--root", str(root)]) == 0
    # its row in the generated table does not count as naming it
    assert problems(root) == [".github/workflows/extra.yml: no .md names it"]


def test_a_name_of_another_repository_is_listed_and_a_stale_entry_is_red(tmp_path):
    root = repo(tmp_path)
    (root / "ci").mkdir()
    (root / "ci" / "workflow-map.json").write_text(
        json.dumps({"external": {"e2e.yml": "the wrapper's"}}), encoding="utf-8")
    assert problems(root) == ["ci/workflow-map.json: `e2e.yml` is listed as external and no .md uses it"]
    (root / "docs" / "more.md").write_text("The wrapper's `e2e.yml`.\n", encoding="utf-8")
    assert problems(root) == []


def test_history_and_other_yaml_files_are_not_names_of_workflows(tmp_path):
    root = repo(tmp_path)
    (root / "CHANGELOG.md").write_text("`old.yml` was removed.\n", encoding="utf-8")
    (root / "docs" / "more.md").write_text(
        "`StaticPrefList.yaml`, `.github/ISSUE_TEMPLATE/bug.yml`, `dependabot.yml`, the workflow `env`.\n"
        "The job `tests` of `ci.yml`: `pytest` stops at the first red.\n",
        encoding="utf-8")
    assert problems(root) == []


def test_red_when_no_document_holds_the_markers(tmp_path):
    root = repo(tmp_path)
    edit(root / "docs" / "CI.md", workflow_map.BEGIN, "")
    assert any("0 .md files hold" in p for p in problems(root))

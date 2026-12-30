"""The workflows that open the engine pass the laboratory secret, and no other job does; a run without it says why.

A browser of this version starts only with a key. The rule is ``invisible_core.testing.workflows``, which the packages built
on this one apply to their own workflows; the message is of ``python -m invisible_core.testing.tracking``. In a job that has the
secret, only the steps that make a key see it: what installs or downloads runs without it.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

from invisible_core.testing import tracking as lab
from invisible_core.testing import workflows

ROOT = pathlib.Path(__file__).resolve().parents[1]
OPENS = {"wrapper-on-this-core.yml": ["wrapper-on-this-core"]}
#: The jobs whose text reads like a start and open no command channel: the key is not theirs.
CLOSED = {
    "ci.yml": {
        "msix-host": "only firefox.exe --version: no command channel",
        "arm64-host": "firefox.exe --version and -screenshot: no command channel",
        "repair-through-the-installer": "repairs the pin of throwaway venvs: no engine",
        "wheel-carries-the-tables": "reads the built wheel and sdist: no engine",
        "engine-born-in-the-job": "stand-in engines only: no engine binary is handed to it, the real-engine cases run in wrapper-on-this-core",
        "headless-display": "a real Xvfb and no engine",
        "branding-is-retail": "reads the source of the engine: nothing runs it",
        "wrapper-job-needed": "decides whether the jobs below run",
        "sibling-repos": "the tests of the core that read the sibling repositories and the trees of an engine: no command channel",
    },
    "publish.yml": {"gate": "checks the proof of the wrapper"},
    "user-install.yml": {"install": "installs the published core and reads its version and seal: no engine"},
    "wrapper-unit-on-this-core.yml": {
        "wrapper-unit-part": "a part of the unit tests of the wrapper: no engine",
        "wrapper-unit-on-this-core": "judges the junit of the parts: no engine",
    },
}


def test_every_job_that_opens_the_engine_passes_the_key_and_no_other():
    assert workflows.problems(ROOT / ".github" / "workflows", opens=OPENS, closed=CLOSED) == []


#: A step makes a key when it runs the module that makes the key of the job's browsers, when it runs the tests of the wrapper
#: (whose session signs one of its own), or when a test file it runs signs one of its own (:data:`SIGNS`).
MAKES = re.compile(r"invisible_core\.testing\.tracking|wrapper_on_this_core\.py run\b")
SIGNS = re.compile(r"_the_key_of_the_tests|\bwrite_lab_key\b|\blab_key\(")


def _makes_a_key(step, tests):
    named = (tests / name for name in re.findall(r"\btests/(test_\w+\.py)", step))
    return bool(MAKES.search(step)) or any(SIGNS.search(path.read_text(encoding="utf-8")) for path in named if path.is_file())


def _in_env_of(step):
    """Whether the ``env:`` of the step names the secret."""
    inside = False
    for line in step.splitlines():
        if re.match(r"^        \S", line):
            inside = line.rstrip() == "        env:"
        elif inside and workflows.PASSED.match(line):
            return True
    return False


def misplaced(folder, opens, tests):
    """Where the workflows of ``folder`` show the laboratory secret to more, or to less, than the steps that make a key."""
    out = []
    for path in sorted(folder.glob("*.y*ml")):
        text = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
        accepted = 0
        for job, body in workflows.jobs(text).items():
            head, *steps = re.split(r"(?m)^(?=      - )", "\n".join(body) + "\n")
            if not steps:  # a call of another workflow: ``workflows.problems`` reads what it passes
                accepted += sum(1 for line in head.splitlines() if workflows.PASSED.match(line))
                continue
            for number, step in enumerate(steps, 1):
                makes = job in opens.get(path.name, []) and _makes_a_key(step, tests)
                if makes and not _in_env_of(step):
                    out.append("%s: the job %s, step %d makes a key and its env does not have the secret" % (path.name, job, number))
                elif _in_env_of(step) and not makes:
                    out.append("%s: the job %s, step %d sees the secret and makes no key" % (path.name, job, number))
                accepted += _in_env_of(step)
        if text.count("secrets.%s" % lab.SECRET) != accepted:
            out.append("%s: the secret is in the reach of more than the env of a step" % path.name)
        if re.search(r"toJSON\(\s*secrets\s*\)|secrets\[", text):
            out.append("%s: a secret is read by an expression nobody can follow" % path.name)
    return out


def test_only_the_steps_that_make_a_key_see_the_secret():
    assert misplaced(ROOT / ".github" / "workflows", OPENS, ROOT / "tests") == []


_KEY = "        env:\n          TRACKING_LAB_KEY: ${{ secrets.TRACKING_LAB_KEY }}\n"
_STEPS = {
    "install": "      - name: install\n        run: pip install -e .\n",
    "key": "      - name: key\n" + _KEY + '        run: python -m invisible_core.testing.tracking "$RUNNER_TEMP/k" >> "$GITHUB_ENV"\n',
    "wrapper": "      - name: wrapper\n" + _KEY + "        run: python scripts/wrapper_on_this_core.py run --wrapper wrapper\n",
    "signs": "      - name: signs\n" + _KEY + "        run: python -m pytest tests/test_signs.py -m e2e\n",
    "born": "      - name: born\n        run: python -m pytest tests/test_born.py -m e2e\n",
}


@pytest.mark.parametrize("old, new, said", [
    ("    steps:\n", "    env:\n      TRACKING_LAB_KEY: ${{ secrets.TRACKING_LAB_KEY }}\n    steps:\n", "in the reach of more"),
    ("jobs:\n", "env:\n  OTHER: ${{ secrets.TRACKING_LAB_KEY }}\njobs:\n", "in the reach of more"),
    ("run: pip install -e .", "run: pip install ${{ secrets.TRACKING_LAB_KEY }}", "in the reach of more"),
    (_STEPS["install"], _STEPS["install"].replace("        run:", _KEY + "        run:"), "sees the secret and makes no key"),
    (_STEPS["born"], _STEPS["born"].replace("        run:", _KEY + "        run:"), "sees the secret and makes no key"),
    (_STEPS["key"], _STEPS["key"].replace(_KEY, ""), "makes a key and its env does not have"),
    (_STEPS["wrapper"], _STEPS["wrapper"].replace(_KEY, ""), "makes a key and its env does not have"),
    (_STEPS["signs"], _STEPS["signs"].replace(_KEY, ""), "makes a key and its env does not have"),
    ("run: pip install -e .", "run: env\n        env:\n          ALL: ${{ toJSON(secrets) }}", "nobody can follow"),
])
def test_a_secret_somebody_else_can_read_is_found(tmp_path, old, new, said):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_signs.py").write_text('pytestmark = usefixtures("_the_key_of_the_tests")\n', encoding="utf-8")
    (tmp_path / "tests" / "test_born.py").write_text("def test_born():\n    pass\n", encoding="utf-8")
    good = "jobs:\n  browse:\n    steps:\n" + "".join(_STEPS.values())
    path = tmp_path / "engine.yml"
    path.write_text(good, encoding="utf-8")
    assert misplaced(tmp_path, {"engine.yml": ["browse"]}, tmp_path / "tests") == []
    assert good.count(old) == 1
    path.write_text(good.replace(old, new), encoding="utf-8")
    found = misplaced(tmp_path, {"engine.yml": ["browse"]}, tmp_path / "tests")
    assert any(said in problem for problem in found), found


_WHOLE = {
    "engine.yml": """\
name: engine
on:
  workflow_call:
    secrets:
      TRACKING_LAB_KEY:
        required: false
jobs:
  plan:
    runs-on: ubuntu-latest
    steps:
      - run: echo plan
  browse:
    runs-on: ubuntu-latest
    env:
      TRACKING_LAB_KEY: ${{ secrets.TRACKING_LAB_KEY }}
    steps:
      - name: A tracking key for the browsers of this job
        run: python -m invisible_core.testing.tracking "$RUNNER_TEMP/tracking-key" >> "$GITHUB_ENV"
      - run: xvfb-run -a pytest
""",
    "ci.yml": """\
on: [push]
jobs:
  engine:
    uses: ./.github/workflows/engine.yml
    secrets:
      TRACKING_LAB_KEY: ${{ secrets.TRACKING_LAB_KEY }}
  other:
    uses: ./.github/workflows/ci-inherits.yml
    secrets: inherit
""",
    "ci-inherits.yml": """\
on:
  workflow_call:
jobs:
  engine:
    uses: ./.github/workflows/engine.yml
    secrets: inherit
""",
}


def _problems(tmp_path, files, **lists):
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return workflows.problems(tmp_path, **(lists or {"opens": {"engine.yml": ["browse"]}}))


def test_a_whole_set_of_workflows_has_nothing_wrong(tmp_path):
    assert _problems(tmp_path, _WHOLE) == []


@pytest.mark.parametrize("file, old, new, said", [
    ("engine.yml", "    env:\n      TRACKING_LAB_KEY: ${{ secrets.TRACKING_LAB_KEY }}\n", "",
     "engine.yml: the job browse opens the engine and does not pass TRACKING_LAB_KEY"),
    ("engine.yml", "python -m invisible_core.testing.tracking", "echo",
     "engine.yml: the job browse opens the engine and has no step that makes its key"),
    ("engine.yml", '>> "$GITHUB_ENV"\n      - run: xvfb-run -a pytest\n', '>> "$GITHUB_ENV"\n          echo done\n      - run: xvfb-run -a pytest\n',
     "engine.yml: the job browse makes its key with a command that takes the line after it: echo done"),
    ("engine.yml", "      - run: echo plan\n",
     "      - run: echo plan\n        env:\n          TRACKING_LAB_KEY: ${{ secrets.TRACKING_LAB_KEY }}\n",
     "engine.yml: the job plan has TRACKING_LAB_KEY and opens no engine"),
    ("engine.yml", "      - run: echo plan\n", "      - run: xvfb-run -a python walk.py\n",
     "engine.yml: the job plan starts an engine by its text and is in no list"),
    ("engine.yml", "      TRACKING_LAB_KEY:\n        required: false\n", "      OTHER:\n        required: false\n",
     "which does not declare it under workflow_call"),
    ("ci.yml", "    secrets:\n      TRACKING_LAB_KEY: ${{ secrets.TRACKING_LAB_KEY }}\n", "",
     "ci.yml: the job engine calls engine.yml, which opens the engine, without passing TRACKING_LAB_KEY"),
    ("ci.yml", "    uses: ./.github/workflows/ci-inherits.yml\n    secrets: inherit\n",
     "    uses: ./.github/workflows/ci-inherits.yml\n",
     "ci.yml: the job other calls ci-inherits.yml, which opens the engine, without passing TRACKING_LAB_KEY"),
])
def test_one_missing_or_one_extra_is_said(tmp_path, file, old, new, said):
    assert _WHOLE[file].count(old) == 1
    found = _problems(tmp_path, {**_WHOLE, file: _WHOLE[file].replace(old, new)})
    assert any(said in problem for problem in found), found


def test_a_listed_job_that_is_gone_is_said(tmp_path):
    found = _problems(tmp_path, _WHOLE, opens={"engine.yml": ["browse", "walk"]})
    assert "engine.yml: the job walk is listed and does not exist" in found


def test_a_job_whose_test_makes_the_key_needs_the_secret_and_no_step(tmp_path):
    files = {**_WHOLE, "engine.yml": _WHOLE["engine.yml"].replace("python -m invisible_core.testing.tracking", "echo")}
    assert _problems(tmp_path, files, opens={}, own_key={"engine.yml": ["browse"]}) == []


def test_a_job_that_reads_like_a_start_and_opens_nothing_is_said_why(tmp_path):
    files = {**_WHOLE, "engine.yml": _WHOLE["engine.yml"].replace("echo plan", "cli fetch --help")}
    assert any("in no list" in p for p in _problems(tmp_path, files))
    assert _problems(tmp_path, files, opens={"engine.yml": ["browse"]},
                     closed={"engine.yml": {"plan": "prints the help"}}) == []


# -- a run without the secret -------------------------------------------------

def _actions(monkeypatch, tmp_path, head, repository="owner/project"):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"head": {"repo": head}}} if head is not False else {}), encoding="utf-8")
    monkeypatch.delenv(lab.SECRET, raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_REPOSITORY", repository)


@pytest.mark.parametrize("head, said", [
    ({"full_name": "someone/project"}, "::error::no key: a pull request of a fork"),
    (None, "::error::no key: a pull request of a fork"),    # the fork was removed
    ({"full_name": "owner/project"}, "::error::no key: this run has no TRACKING_LAB_KEY secret"),
    (False, "::error::no key: this run has no TRACKING_LAB_KEY secret"),    # not a pull request
])
def test_a_run_of_github_without_the_secret_says_why_and_fails(monkeypatch, tmp_path, capsys, head, said):
    _actions(monkeypatch, tmp_path, head)
    assert lab.main([str(tmp_path / "key")]) == 1
    printed = capsys.readouterr()
    assert printed.out == "", "nothing goes to the environment of the steps after"
    assert printed.err.strip() == said
    assert not (tmp_path / "key").exists()


def test_a_machine_without_the_secret_gets_a_key_that_is_not_signed(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv(lab.SECRET, raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert lab.main([str(tmp_path / "key")]) == 0
    printed = capsys.readouterr()
    assert printed.out.startswith("INVISIBLE_TRACKING_DIR=")
    assert "not signed" in printed.err

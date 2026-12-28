"""The key of a round (scripts/ci_round_key.py): everything the verdict a push to main may reuse depends on.

A verdict reused on another image, another package or another download proves nothing, and nothing says so afterwards. So: each part moves the
key, a part that cannot be read leaves it empty (nothing is reused), and ci.yml is held to the lists of the script: the labels of the job
`images`, the version of the resolver, every install command of the round having its own set and every download being in the key.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import re
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
WRAPPER_SHA = "b" * 40
PYPROJECT = '[build-system]\nrequires = ["hatchling"]\n[project]\ndependencies = ["requests[socks]>=2"]\n[project.optional-dependencies]\ndev = ["pytest>=8"]\n'
WRAPPER_PYPROJECT = ('[build-system]\nrequires = ["hatchling"]\n[project]\ndependencies = ["invisible_core==80.1.0", "greenlet"]\n'
                     '[project.optional-dependencies]\ndev = ["playwright==1.60.0", "h2"]\n')


def _load():
    spec = importlib.util.spec_from_file_location("ci_round_key_under_test", ROOT / "scripts" / "ci_round_key.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rk = _load()


def _images(folder: Path, **over):
    for label in rk.LABELS:
        text = over.get(label.replace("-", "_").replace(".", "_"), f"{label}-20261213.1")
        if text is None:
            continue
        (folder / f"runner-image-{label}").mkdir(parents=True, exist_ok=True)
        (folder / f"runner-image-{label}" / "image.txt").write_text(text + "\n", encoding="utf-8")
    return folder


class World:
    """What the key reads outside the checkout: git, uv and the API."""

    def __init__(self):
        self.tree, self.versions, self.tags, self.series, self.asked = "t1", "1.0", "v1", "s1", []

    def run(self, argv, **_):
        if argv[0] == "git":
            return subprocess.CompletedProcess(argv, 0, stdout=self.tree + "\n")
        assert argv[:3] == ["uv", "pip", "compile"] and "--universal" in argv, argv
        self.asked.append(Path(argv[3]).read_text(encoding="utf-8").splitlines())
        return subprocess.CompletedProcess(argv, 0, stdout="".join(f"p{n}=={self.versions}\n" for n in range(2)))

    def get(self, url):
        if url.endswith("/releases/latest"):
            return {"tag_name": self.tags}
        if "/commits/" in url:
            return {"sha": self.series}
        name = url.split("/contents/")[1].split("?")[0]
        assert url.endswith(f"ref={WRAPPER_SHA}"), url
        text = {"pyproject.toml": WRAPPER_PYPROJECT, "scripts/playwright_pin.txt": "1.61.0\n"}[name]
        return {"content": base64.b64encode(text.encode()).decode()}


def _checkout(tmp_path: Path) -> Path:
    root = tmp_path / "core"
    (root / "ci").mkdir(parents=True, exist_ok=True)
    (root / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (root / "ci" / "engine-line").write_text("main\n", encoding="utf-8")
    return root


def _keys(tmp_path, world=None, images=None, wrapper=WRAPPER_SHA):
    world = world or World()
    return rk.keys(_checkout(tmp_path), images or _images(tmp_path / "images"), wrapper, world.get, world.run)


def test_the_same_world_gives_the_same_two_keys(tmp_path):
    first, second = _keys(tmp_path), _keys(tmp_path)
    assert first == second and len(first["core"]) == 64 and len(first["wrapper"]) == 64 and first["core"] != first["wrapper"]


@pytest.mark.parametrize("label", ["ubuntu_latest", "ubuntu_24_04", "windows_latest", "windows_2025", "windows_11_arm"])
def test_the_image_of_any_label_moves_both_keys(tmp_path, label):
    before = _keys(tmp_path)
    after = _keys(tmp_path, images=_images(tmp_path / "other", **{label: "newer-20261220.2"}))
    assert after["core"] != before["core"] and after["wrapper"] != before["wrapper"]


@pytest.mark.parametrize("what", ["tree", "versions", "tags", "series"])
def test_a_tree_a_package_and_a_download_move_the_keys(tmp_path, what):
    world = World()
    before = _keys(tmp_path, world)
    setattr(world, what, "other")
    after = _keys(tmp_path, world)
    assert after["core"] != before["core"] and after["wrapper"] != before["wrapper"]


def test_the_wrapper_and_its_commit_move_the_key_of_the_wrapper_alone(tmp_path):
    before = _keys(tmp_path)
    other = rk.keys(_checkout(tmp_path), _images(tmp_path / "images"), "c" * 40, World().get, World().run)
    assert other["core"] == before["core"]
    assert other["wrapper"] != before["wrapper"]


def test_what_is_resolved_is_what_the_steps_install(tmp_path):
    world = World()
    _keys(tmp_path, world)
    core, wrapper = rk.requirement_sets(PYPROJECT), rk.wrapper_requirement_sets(WRAPPER_PYPROJECT, "1.61.0\n")
    assert world.asked == [*core.values(), *wrapper.values()]
    assert len(core) == len(rk.INSTALLS) and len(wrapper) == len(rk.WRAPPER_INSTALLS)
    assert core["."] == ["requests[socks]>=2"] and core[".[dev]"] == ["requests[socks]>=2", "pytest>=8"]
    assert core["build-system"] == ["hatchling", rk.EDITABLE] and core["pip pytest packaging"] == ["pip", "pytest", "packaging"]
    assert wrapper["wrapper/.[dev]"] == ["greenlet", "playwright==1.60.0", "h2"], "the core is the tree, not a package of the index"
    assert wrapper["playwright==pin"] == ["playwright==1.61.0"]


def test_a_constraint_of_one_install_does_not_hide_what_another_gets(tmp_path):
    """The dev extra can hold a package back that `pip install pip pytest packaging` gets at its newest: resolved as one set, only the held
    version would be in the key, and a new newest one would change nothing."""
    world, newest = World(), ["2.8.1"]
    git = world.run

    def run(argv, **kwargs):
        if argv[0] == "git":
            return git(argv, **kwargs)
        held = "pytest>=8" in Path(argv[3]).read_text(encoding="utf-8").splitlines()
        return subprocess.CompletedProcess(argv, 0, stdout=f"urllib3=={'1.26.0' if held else newest[0]}\n")

    world.run = run
    before = _keys(tmp_path, world)["core"]
    newest[0] = "2.8.2"
    assert _keys(tmp_path, world)["core"] != before


@pytest.mark.parametrize("image", [None, "", "-20261213.1", "ubuntu24-"])
def test_an_image_that_cannot_be_read_leaves_no_key(tmp_path, image):
    answer = _keys(tmp_path, images=_images(tmp_path / "images", windows_11_arm=image))
    assert (answer["core"], answer["wrapper"]) == ("", "") and "windows-11-arm" in answer["why"][0]


def test_an_api_that_does_not_answer_leaves_no_key_and_says_why(tmp_path):
    world = World()
    world.get = lambda url: (_ for _ in ()).throw(OSError("timed out"))
    answer = _keys(tmp_path, world)
    assert (answer["core"], answer["wrapper"]) == ("", "") and "OSError: timed out" in answer["why"][0]


def test_a_round_that_tries_no_wrapper_has_no_key_of_the_wrapper(tmp_path):
    answer = _keys(tmp_path, wrapper="")
    assert len(answer["core"]) == 64 and answer["wrapper"] == ""


def _api(world: World, heads: dict[str, str]):
    """The world's API, plus the heads of the wrapper's repository."""
    def get(url):
        if "/git/matching-refs/heads/" in url:
            asked = url.split("/git/matching-refs/heads/")[1]
            return [{"ref": f"refs/heads/{name}", "object": {"sha": sha}} for name, sha in heads.items() if name.startswith(asked)]
        return world.get(url)
    return get


def _main(tmp_path: Path, monkeypatch, event: str, ref: str, heads: dict[str, str], line: str = "", world=None):
    world = world or World()
    folder = tmp_path / "temp"
    folder.mkdir(exist_ok=True)
    line_file = tmp_path / "wrapper-line"
    if line:
        line_file.write_text(line + "\n", encoding="utf-8")
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    code = rk.main(["--images", str(_images(tmp_path / "images")), "--event", event, "--ref", ref, "--ref-type", "branch",
                    "--head-ref", "main", "--line-file", str(line_file), "--dir", str(folder)], get=_api(world, heads), run=world.run)
    assert code == 0
    written = sorted(path.name for path in folder.iterdir())
    keys = dict(row.split("=", 1) for row in output.read_text(encoding="utf-8").splitlines())
    return keys, written, json.loads((folder / "round-key.json").read_text(encoding="utf-8"))


def test_a_merge_group_records_both_keys_and_a_push_to_main_computes_the_same_ones(tmp_path, monkeypatch):
    (tmp_path / "q").mkdir()
    keys, written, answer = _main(tmp_path / "q", monkeypatch, "merge_group", "refs/heads/gh-readonly-queue/main/pr-1", {"main": WRAPPER_SHA})
    assert len(keys["core"]) == 64 and len(keys["wrapper"]) == 64
    assert written == ["core-round.json", "round-key.json", "wrapper-round.json"] and answer["why"] == []
    (tmp_path / "m").mkdir()
    on_main, written_on_main, _ = _main(tmp_path / "m", monkeypatch, "push", "refs/heads/main", {"main": WRAPPER_SHA})
    assert on_main == keys and written_on_main == ["round-key.json"], "a push to main records nothing"


def test_a_round_on_the_wrapper_line_records_no_key_of_the_wrapper(tmp_path, monkeypatch):
    keys, written, answer = _main(tmp_path, monkeypatch, "merge_group", "refs/heads/gh-readonly-queue/main/pr-1",
                                  {"main": WRAPPER_SHA, "e80/line": "c" * 40}, line="e80/line")
    assert len(keys["core"]) == 64 and keys["wrapper"] == ""
    assert written == ["core-round.json", "round-key.json"] and "tries its branch `e80/line`" in answer["why"][-1]


def test_a_wrapper_that_cannot_be_read_leaves_the_key_of_the_core(tmp_path, monkeypatch):
    keys, written, answer = _main(tmp_path, monkeypatch, "merge_group", "refs/heads/gh-readonly-queue/main/pr-1", {})
    assert len(keys["core"]) == 64 and keys["wrapper"] == "" and "could not be read" in answer["why"][-1]
    assert written == ["core-round.json", "round-key.json"]


@pytest.mark.parametrize("event, ref", [("pull_request", "refs/pull/1/merge"), ("push", "refs/heads/engine/firefox-80")])
def test_another_run_asks_nothing_and_has_no_key(tmp_path, monkeypatch, event, ref):
    world = World()
    world.get = world.run = lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked"))
    keys, written, _ = _main(tmp_path, monkeypatch, event, ref, {}, world=world)
    assert keys == {"core": "", "wrapper": ""} and written == ["round-key.json"]


def test_a_run_whose_parts_cannot_be_read_is_not_failed(tmp_path, monkeypatch, capsys):
    world = World()
    world.get = lambda url: (_ for _ in ()).throw(OSError("no network"))
    keys, written, _ = _main(tmp_path, monkeypatch, "merge_group", "refs/heads/gh-readonly-queue/main/pr-1", {"main": WRAPPER_SHA}, world=world)
    assert keys == {"core": "", "wrapper": ""} and written == ["round-key.json"]
    assert "no key of the core" in capsys.readouterr().out


# ------------------------------------------------------------------------------------------------ ci.yml is held to the script's lists


def _yaml(path: str) -> dict:
    return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))


def _round() -> tuple[list[tuple[str, str]], list[str]]:
    """([(file, run of a step)], [every `uses:` of another repository]) of ci.yml, of the local workflows it calls and of their local actions."""
    runs, calls, seen, todo = [], [], set(), [".github/workflows/ci.yml"]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        data = _yaml(path)
        jobs = data.get("jobs")
        groups = [job.get("steps") or [] for job in jobs.values()] if jobs else [data["runs"]["steps"]]
        used = [job["uses"] for job in (jobs or {}).values() if job.get("uses")]
        for step in (s for group in groups for s in group):
            if step.get("uses"):
                used.append(step["uses"])
            if step.get("run"):
                runs.append((path, step["run"]))
        for uses in used:
            if uses.startswith("./.github/workflows/"):
                todo.append(uses[2:])
            elif uses.startswith("./.github/actions/"):
                todo.append(uses[2:] + "/action.yml")
            elif not uses.startswith("actions/"):     # the actions of GitHub install nothing from an index
                calls.append(uses)
    return runs, calls


#: What each workflow or action of another repository that the round calls installs from the index, one tuple per command. Named with the
#: commit: a new one is read again.
INSTALLS_OF_CALLS = {
    # `pip install playwright==<pin>` on a cache miss, where the call names a wrapper ref; its .deb files are in a cache entry the image names.
    "oss-invisible/playwright/.github/workflows/linux-deps.yml@e888fee23474b73a3993b64be35e41dc2bc66d53": [("playwright==pin",)],
}
PIN_WORD = "playwright==$(cat wrapper/scripts/playwright_pin.txt)"
OTHER_INSTALLERS = re.compile(r"(?<![`\w-])(?:apt(?:-get)?(?: [^\s;&|]+)*? install|(?:brew|choco|winget|cargo|gem|dnf|zypper|conda) install"
                              r"|(?:npm|yarn|pnpm) (?:i|ci|add|install)|npx)(?![\w-])")
# The programs of Python that install from an index are read the other way round: every part of a line that names one is a
# `pip install` this reader reads in full, or a line of NOT_AN_INSTALL. Anything else is refused, so a form nobody thought of
# (`pip --quiet install`, `python -mpip`, `uv run --with`) is red instead of unseen.
PYTHON_INSTALLERS = re.compile(r"(?<![\w-])(?:-mpip|pip[\d.]*|pipx|uvx?)(?![\w-])")
PIP_INSTALL = re.compile(r"(?<![`\w-])pip3? install(?![\w-])")
#: Every part of the round that names one of them and installs nothing, whole.
NOT_AN_INSTALL = (
    # the installer of the latest uv: FETCHED, its tag is in the key
    "curl -LsSf --retry 5 --retry-all-errors https://astral.sh/uv/install.sh",
    'curl.exe -LsSf --retry 5 --retry-all-errors https://astral.sh/uv/install.ps1 -o "$env:RUNNER_TEMP\\uv-install.ps1"',
    'if ($LASTEXITCODE -ne 0) { throw "the installer of uv did not download" }',
    # words of a message of ci.yml
    'print(f"only {passed} of the 3 cases ran (uv, the seeded pip, "',
    'f"pip 23.2.1)", file=sys.stderr)',
    # user-install.yml asks the index whether it serves a version yet: `uv pip compile --no-deps` installs nothing
    'uv = json.loads(os.environ.get("INDEX_WAIT_UV", \'["uv"]\'))',
    'r = subprocess.run(uv + ["pip", "compile", "-", "--no-deps", "--no-cache", "--quiet"],',
    'ok, said = False, f"uv did not answer within {call_limit:.0f} s"',
    'print(f"::notice::uv resolves {dist} {version} from the index, {need} times in a row (attempt {n})")',
    'f"and {n} attempts, {streak} of {need} confirmations in a row (uv said: {said})")',
)


def pip_sets(rest: str, tree: str) -> list[tuple[str, ...]] | None:
    """The sets of `pip install <rest>`: one resolution of its words, and the build of the tree where one of them is a tree."""
    words, built, alone = [], False, False
    for word in shlex.split(rest):
        if word == "-e":
            built = True
        elif word == "--no-deps":
            alone = True
        elif word in ("--upgrade", "--quiet", "--force-reinstall"):
            continue
        elif word.startswith("-"):
            return None                               # an option that changes what is installed
        elif word == "$DIST/*.whl":
            continue                                  # the wheels of a candidate line: test_the_round_installs_no_wheel_of_a_line
        elif word == PIN_WORD:
            words.append("playwright==pin")
        elif word == "." or word.startswith(".["):
            words.append(tree + word)
            built = True
        else:
            words.append(word)
    if alone:                                         # --no-deps: nothing from the index but what builds the tree
        return [(tree + "build-system",)] if built and words == [tree + "."] else None
    return ([tuple(words)] if words else []) + ([(tree + "build-system",)] if built else [])


def parts_of(script: str):
    """(the command, the folder prefix of its sets) of every part of every line of a script that is not a comment."""
    for line in script.replace("\\\n", " ").split("\n"):
        if line.strip().startswith("#"):
            continue
        tree = "wrapper/" if re.match(r"\s*\(\s*cd wrapper\s*&&", line) else ""
        for part in re.split(r"\s#|;|&&|\|\||\s\|\s|\s\d?>>?", line):
            yield part.strip(), tree


def installs_of(script: str) -> list[tuple[str, list[tuple[str, ...]] | None]]:
    """[(command, the sets it needs, or None where the key cannot name them)] of one script of the round."""
    found = []
    for command, tree in parts_of(script):
        pip = PIP_INSTALL.search(command)
        before = command[:pip.start()] if pip else command  # what follows an install is its arguments
        if command not in NOT_AN_INSTALL and PYTHON_INSTALLERS.search(before):
            found.append((command, None))
        elif pip:
            found.append((command, pip_sets(command[pip.end():].rstrip(")"), tree)))
        elif re.search(r"(?<![\w-])python3? -m build(?![\w-])", command):
            found.append((command, [] if "--no-isolation" in command else [("build-system",)]))
        elif OTHER_INSTALLERS.search(command):
            # apt with --no-download installs the files the linux-deps job put in the run: nothing is asked of a mirror.
            found.append((command, [] if re.search(r"\bapt(-get)?\s", command) and "--no-download" in command else None))
    return found


def unresolved(runs, calls) -> tuple[list[str], set]:
    """(the faults, the sets the round needs)."""
    known = {frozenset(words) for words in rk.INSTALLS + rk.WRAPPER_INSTALLS}
    listed = [(path, command, sets) for path, script in runs for command, sets in installs_of(script)]
    listed += [("uses", used, INSTALLS_OF_CALLS.get(used)) for used in calls]
    faults, needed = [], set()
    for path, command, sets in listed:
        if sets is None:
            faults.append(f"{path}: {command}: not an install the key can name")
            continue
        for words in sets:
            needed.add(frozenset(words))
            if frozenset(words) not in known:
                faults.append(f"{path}: {command}: no set of the key resolves {' '.join(words)}")
    return faults, needed


def _downloaded(run: str) -> list[str]:
    return [url for line in run.splitlines() if not line.strip().startswith("#") and re.search(r"\b(curl|wget)\b", line)
            for url in re.findall(r"https?://[^\s\"'|]+", line)]


#: The one thing a step of the round fetches by hand: the installer of the latest uv (one per system), whose tag is in the key.
FETCHED = {"https://astral.sh/uv/install.sh", "https://astral.sh/uv/install.ps1"}


def test_the_round_is_read_whole():
    files = {path for path, _ in _round()[0]}
    assert {".github/workflows/ci.yml", ".github/workflows/wrapper-on-this-core.yml", ".github/workflows/wrapper-unit-on-this-core.yml",
            ".github/workflows/user-install.yml", ".github/actions/engine-candidate/action.yml"} <= files, files


def test_every_install_of_the_round_has_its_own_set_in_the_key():
    faults, needed = unresolved(*_round())
    assert faults == [], "add the set to INSTALLS or WRAPPER_INSTALLS of scripts/ci_round_key.py"
    assert needed == {frozenset(words) for words in rk.INSTALLS + rk.WRAPPER_INSTALLS}, "a set of the key that no command installs"


@pytest.mark.parametrize("script, fault", [
    ("pip install requests-mock==1.0", "resolves requests-mock==1.0"),
    ('python -m pip install "$EXTRA_PACKAGE"', "resolves $EXTRA_PACKAGE"),
    ("python -m pip install --upgrade build twine", "resolves build twine"),
    ('(cd wrapper && python -m pip install ".[dev]" requests)', "resolves wrapper/.[dev] requests"),
    ("pip install -r requirements.txt", "not an install the key can name"),
    ("uv pip install --system ruff", "not an install the key can name"),
    ("sudo apt-get install -y jq", "not an install the key can name"),
    ("npm install -g prettier", "not an install the key can name"),
    ("uvx ruff check", "not an install the key can name"),
    ("pipx install ruff", "not an install the key can name"),
    ("pip download ruff", "not an install the key can name"),
    ("pip --quiet install ruff", "not an install the key can name"),
    ("python -m pip -q install ruff", "not an install the key can name"),
    ("pip  install ruff", "not an install the key can name"),
    ("python -mpip install ruff", "not an install the key can name"),
    ("pip3.12 install ruff", "not an install the key can name"),
    ("uv pip sync requirements.txt", "not an install the key can name"),
    ("uv run --with ruff ruff check .", "not an install the key can name"),
    ("uv --quiet pip install ruff", "not an install the key can name"),
])
def test_an_install_without_its_set_is_caught(script, fault):
    runs, calls = _round()
    faults, _ = unresolved(runs + [(".github/workflows/ci.yml", "set -e\n" + script + "\n")], calls)
    assert len(faults) == 1 and fault in faults[0], faults


def test_every_line_that_installs_nothing_is_a_line_of_the_round():
    said = {command for _, script in _round()[0] for command, _ in parts_of(script)}
    assert set(NOT_AN_INSTALL) <= said, set(NOT_AN_INSTALL) - said


def test_a_call_at_a_commit_nobody_read_is_caught():
    runs, calls = _round()
    faults, _ = unresolved(runs, calls + ["oss-invisible/playwright/.github/workflows/linux-deps.yml@" + "0" * 40])
    assert len(faults) == 1 and "not an install the key can name" in faults[0], faults


def test_the_round_installs_no_wheel_of_a_line():
    """`pip install "$DIST"/*.whl` of the action engine-candidate has no set: it runs only for a call that asks for a wheel, and none does."""
    steps = [step for path in (".github/workflows/ci.yml", ".github/workflows/wrapper-on-this-core.yml",
                               ".github/workflows/wrapper-unit-on-this-core.yml", ".github/workflows/user-install.yml")
             for job in _yaml(path)["jobs"].values() for step in job.get("steps") or []
             if step.get("uses") == "./.github/actions/engine-candidate"]
    assert steps
    for step in steps:
        asked = step.get("with") or {}
        assert asked.get("core") == "false" and asked.get("wrapper", "false") == "false", step


def test_every_download_of_the_round_is_in_the_key():
    wrong = sorted({f"{path}: {url}" for path, run in _round()[0] for url in _downloaded(run) if url not in FETCHED})
    assert not wrong, f"a download by a moving name must move the key (scripts/ci_round_key.py, LATEST_OF): {wrong}"


def test_a_download_outside_the_key_is_seen():
    text = "curl -sSf https://example.com/tool.sh | sh\n# curl https://example.com/commented\n"
    assert [u for u in _downloaded(text) if u not in FETCHED] == ["https://example.com/tool.sh"]


def test_the_labels_of_the_key_are_the_matrix_of_the_images_job_and_the_resolver_is_the_one_installed():
    jobs = _yaml(".github/workflows/ci.yml")["jobs"]
    assert jobs["images"]["strategy"]["matrix"]["label"] == list(rk.LABELS)
    key = next(s for s in jobs["wrapper-job-needed"]["steps"] if s.get("id") == "key")
    assert f'pip install --quiet "{rk.UV}"' in key["run"]

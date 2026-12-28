"""The key of a round (scripts/ci_round_key.py): everything the verdict a push to main may reuse depends on.

A verdict reused on another image, another package or another download proves nothing, and nothing says so afterwards. So: each part moves the
key, a part that cannot be read leaves it empty (nothing is reused), and ci.yml is held to the lists of the script: the labels of the job
`images`, the version of the resolver, and every `pip install` and every download of the round naming something the key covers.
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
    core, wrapper = world.asked
    assert {"requests[socks]>=2", "pytest>=8", "hatchling", *rk.EXTRA} <= set(core)
    assert "greenlet" in wrapper and "h2" in wrapper and "playwright==1.61.0" in wrapper
    assert not [r for r in wrapper if r.startswith("invisible") or r == "playwright==1.60.0"], wrapper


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


def _round_steps() -> list[tuple[str, str]]:
    """(file, run) of every step of ci.yml, of the local workflows it calls and of the local actions they use."""
    found, seen, todo = [], set(), [".github/workflows/ci.yml"]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        data = _yaml(path)
        jobs = data.get("jobs")
        groups = [job.get("steps") or [] for job in jobs.values()] if jobs else [data["runs"]["steps"]]
        calls = [job["uses"] for job in (jobs or {}).values() if job.get("uses")]
        for step in (s for group in groups for s in group):
            if step.get("uses"):
                calls.append(step["uses"])
            if step.get("run"):
                found.append((path, step["run"]))
        for uses in calls:
            if uses.startswith("./.github/workflows/"):
                todo.append(uses[2:])
            elif uses.startswith("./.github/actions/"):
                todo.append(uses[2:] + "/action.yml")
    return found


def _installed(run: str) -> list[str]:
    """The package names a shell text installs with pip; paths and wheels are the tree's or an artifact the tree names."""
    names = []
    for line in run.splitlines():
        if line.strip().startswith("#"):
            continue
        for tail in line.split("pip install")[1:]:
            for token in shlex.split(re.split(r"&&|\|\||;|\s\|\s", tail)[0]):
                name = re.split(r"[\s\[<>=!~;@]", token.rstrip(")"), maxsplit=1)[0].lower().replace("_", "-")
                if name and not name.startswith(("-", ".")) and "/" not in name:
                    names.append(name)
    return names


def _downloaded(run: str) -> list[str]:
    return [url for line in run.splitlines() if not line.strip().startswith("#") and re.search(r"\b(curl|wget)\b", line)
            for url in re.findall(r"https?://[^\s\"'|]+", line)]


def _covered() -> set[str]:
    declared = rk.requirements((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return {rk._named(r) for r in declared} | {"playwright", rk.UV.split("==")[0]}


#: The one thing a step of the round fetches by hand: the installer of the latest uv (one per system), whose tag is in the key.
FETCHED = {"https://astral.sh/uv/install.sh", "https://astral.sh/uv/install.ps1"}


def test_the_round_is_read_whole():
    files = {path for path, _ in _round_steps()}
    assert {".github/workflows/ci.yml", ".github/workflows/wrapper-on-this-core.yml", ".github/workflows/wrapper-unit-on-this-core.yml",
            ".github/workflows/user-install.yml", ".github/actions/engine-candidate/action.yml"} <= files, files


def test_every_package_a_step_of_the_round_installs_is_in_the_key():
    covered = _covered()
    wrong = sorted({f"{path}: {name}" for path, run in _round_steps() for name in _installed(run) if name not in covered})
    assert not wrong, f"add them to EXTRA of scripts/ci_round_key.py or to pyproject.toml: {wrong}"


def test_every_download_of_the_round_is_in_the_key():
    wrong = sorted({f"{path}: {url}" for path, run in _round_steps() for url in _downloaded(run) if url not in FETCHED})
    assert not wrong, f"a download by a moving name must move the key (scripts/ci_round_key.py, LATEST_OF): {wrong}"


def test_a_package_or_a_download_outside_the_key_is_seen():
    text = ('python -m pip install --upgrade pip requests-mock==1.0 "$EXTRA_PACKAGE"\n(cd w && pip install -e ".[dev]" "$DIST"/*.whl)\n'
            "curl -sSf https://example.com/tool.sh | sh\n# pip install commented-out\n")
    assert [n for n in _installed(text) if n not in _covered()] == ["requests-mock", "$extra-package"]
    assert [u for u in _downloaded(text) if u not in FETCHED] == ["https://example.com/tool.sh"]


def test_the_labels_of_the_key_are_the_matrix_of_the_images_job_and_the_resolver_is_the_one_installed():
    jobs = _yaml(".github/workflows/ci.yml")["jobs"]
    assert jobs["images"]["strategy"]["matrix"]["label"] == list(rk.LABELS)
    key = next(s for s in jobs["wrapper-job-needed"]["steps"] if s.get("id") == "key")
    assert f'pip install --quiet "{rk.UV}"' in key["run"]

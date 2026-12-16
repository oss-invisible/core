"""The Nimbus rollouts the core selects are the ones Firefox 159 enrolls a user in, by Nimbus's own formula.

The source of the expected set is a retail run (Firefox 159.0 retail on Windows, a new profile, the first launch):
its 100% rollouts are the 39 slugs in tests/data/nimbus_m1/expected.json, and the environment of that run (what
Nimbus's targeting reads: the telemetry environment, the pinned defaults of the prefs, the manager's own facts) is
tests/data/nimbus_m1/environment.json. Both files say which files of the run they were read from (sha256) and the
command that writes them again (scripts/retail/build_nimbus_environment.py).

The input is the pinned record of the two Remote Settings collections the loader reads (captures/nimbus/, the
extract of nimbus-desktop-experiments and nimbus-secure-experiments), in the order the loader checks them, each
recipe seeing the enrollments of the earlier ones. The selection must be exactly the 39: one more or one less is
a recipe whose targeting, bucket or feature conflict the formula does not follow, and the message names each one
with the reason the selection gives for it.
"""
from __future__ import annotations

import gzip
import importlib.util
import inspect
import json
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts" / "retail"
DATA = ROOT / "tests" / "data" / "nimbus_m1"
EXTRACT = ROOT / "captures" / "nimbus" / "nimbus-experiments.extract.20261216.json.gz"
VERSION = json.loads((ROOT / "src" / "invisible_core" / "seal.json").read_text(encoding="utf-8"))["upstream_version"]
MANIFEST = yaml.safe_load(
    gzip.decompress((ROOT / "captures" / f"firefox-{VERSION}-source" / "toolkit/components/nimbus/FeatureManifest.yaml.gz").read_bytes()))


def _load(name: str):
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location(f"nimbus_m1_{name}", SCRIPTS / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


rules = _load("nimbus_rollouts")        # the selection
extract_script = _load("extract_nimbus_collections")  # reads the pinned extract


@pytest.fixture(scope="module")
def environment():
    return json.loads((DATA / "environment.json").read_bytes())


@pytest.fixture(scope="module")
def expected():
    return json.loads((DATA / "expected.json").read_bytes())


@pytest.fixture(scope="module")
def records():
    return extract_script.read_extract(EXTRACT)["candidates"]


def _select(records, environment):
    """(selected, excluded) for the environment. The environment is passed by name; a selection that does not take one
    (the one that answers 'who is enrolled whatever the environment') is asked without it and so gives its own answer."""
    if "environment" in inspect.signature(rules.select).parameters:
        return rules.select(records, VERSION, MANIFEST, environment=environment)
    return rules.select(records, VERSION, MANIFEST)


def test_the_environment_and_the_expected_set_come_from_the_retail_run(environment, expected):
    assert environment["format"] == "nimbus-environment/1" and expected["format"] == "nimbus-expected/1"
    assert environment["version"] == VERSION == "159.0" and environment["channel"] == "release" and environment["platform"] == "win"
    assert len(expected["rollouts_at_100"]) == 39 and len(set(expected["rollouts_at_100"])) == 39
    assert [r["collection"] for r in environment["origin"]["remote_settings"]] == ["nimbus-desktop-experiments", "nimbus-secure-experiments"]
    for entry in environment["origin"]["files"] + expected["origin"]["files"]:
        assert len(entry["sha256"]) == 64 and entry["used_for"]


def test_the_selection_is_exactly_the_rollouts_at_100_percent_of_the_retail_run(records, environment, expected):
    selected, excluded = _select(records, environment)
    got = {s["slug"] for s in selected}
    want = set(expected["rollouts_at_100"])
    why = {x["slug"]: x["reason"] for x in excluded}
    missing = [f"  {slug}: {why.get(slug, 'no reason given')}" for slug in sorted(want - got)]
    extra = [f"  {slug}: selected" for slug in sorted(got - want)]
    assert got == want, (
        f"selected {len(got)} rollouts, the retail run had {len(want)} at 100%\n"
        f"in the run and not selected ({len(missing)}), with the reason the selection gives:\n" + "\n".join(missing) + "\n"
        f"selected and not in the run ({len(extra)}):\n" + "\n".join(extra))


def test_what_the_run_left_out_of_this_step_is_not_selected(records, environment, expected):
    """The rollout at 90% and the experiment are enrolled in the run, and the selection does not return them."""
    selected, excluded = _select(records, environment)
    got = {s["slug"] for s in selected}
    left_out = set(expected["rollouts_left_out_of_this_step"]) | set(expected["experiments_enrolled"])
    assert left_out and not (got & left_out), f"selected what this step leaves out: {sorted(got & left_out)}"
    assert left_out <= {x["slug"] for x in excluded}, "a recipe left out has no reason"

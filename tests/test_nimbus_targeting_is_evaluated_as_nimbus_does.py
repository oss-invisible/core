"""The pieces of Nimbus's own formula that the selection of the rollouts is made of, each on a small input.

  * mozjexl: `&&` and `||` have ONE precedence and are left to right (toolkit/components/utils/mozjexl.sys.mjs, the
    `elements` and `binaryOp` modules), so `a || b && c` is `(a || b) && c`; both operands are always evaluated;
    a name no context defines is `null`;
  * the loader reads the desktop collection and then the secure one, in the order of the record ids, drops what the
    collection does not take, keeps the last recipe of a slug in the first place of the slug, and sorts by publishedDate
    (RemoteSettingsExperimentLoader.sys.mjs, `updateRecipes`, `_partitionRecipes`);
  * a value the environment does not give is not guessed: the recipe that needs it says so.
"""
from __future__ import annotations

import gzip
import importlib.util
import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts" / "retail"
DATA = ROOT / "tests" / "data" / "nimbus_m1"
VERSION = "159.0"


def _load(name: str):
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location(f"nimbus_pieces_{name}", SCRIPTS / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


nc = _load("nimbus_context")
jx = nc.jx      # the evaluator the context module uses: one copy, so `Unknown` is one class
nl = _load("nimbus_loader")


def _eval(text, lookup=lambda name: None, transforms=None):
    return jx.Evaluator(lookup, transforms or {}).evaluate(jx.parse(text))


@pytest.fixture(scope="module")
def environment_data():
    return json.loads((DATA / "environment.json").read_bytes())


def _environment(data, **attributes):
    data = json.loads(json.dumps(data))
    data["attributes"].update(attributes)
    return nc.Environment(data, lambda name: (_ for _ in ()).throw(LookupError(name)))


# --------------------------------------------------------------------------- mozjexl


def test_and_and_or_have_one_precedence_and_go_left_to_right():
    assert _eval("true || false && false") is False        # (true || false) && false; JavaScript would say true
    assert _eval("false && false || true") is True          # (false && false) || true
    assert _eval("true || true && false || true") is True   # ((true || true) && false) || true


def test_the_other_operators_keep_mozjexls_precedence():
    assert _eval("2 * 3 % 4") == 6                          # % is above *
    assert _eval("1 + 2 * 3") == 7
    assert _eval("1 < 2 == true") is True                   # the comparisons are one level
    assert _eval("!false && false") is False                # ! binds first


def test_both_operands_are_always_evaluated():
    with pytest.raises(jx.JexlError):
        _eval("true || 1|neverDefined")                     # the right side is evaluated even when the left decides


def test_a_name_no_context_defines_is_null(environment_data):
    env = _environment(environment_data)
    assert nc.evaluate("someNameNobodyDefines == null", env) is True
    assert nc.evaluate("someNameNobodyDefines", env) is None


def test_a_transform_of_firefox_that_is_not_evaluated_is_unknown_and_not_undefined(environment_data):
    env = _environment(environment_data)
    for text in ("'a'|stableSample(1)", "'p'|preferenceExists", "'p'|preferenceIsLocked", "'a'|regExpMatch('a')", "[1] intersect [1]"):
        assert isinstance(nc.evaluate(text, env), jx.Unknown), text
    with pytest.raises(jx.JexlError):
        nc.evaluate("1|notATransformOfFirefox", env)


# --------------------------------------------------------------------------- what the environment does not give


def test_an_attribute_the_environment_does_not_give_is_unknown_and_does_not_decide_what_it_cannot(environment_data):
    data = json.loads(json.dumps(environment_data))
    del data["attributes"]["memoryMB"]
    env = nc.Environment(data, lambda name: (_ for _ in ()).throw(LookupError(name)))
    value = nc.evaluate("memoryMB >= 8000", env)
    assert isinstance(value, jx.Unknown) and "memoryMB" in value.reason
    assert jx.truthy(nc.evaluate("true || memoryMB >= 8000", env)) is True
    assert jx.truthy(nc.evaluate("false && memoryMB >= 8000", env)) is False
    assert jx.truthy(value) is None


# --------------------------------------------------------------------------- the loader


@pytest.fixture(scope="module")
def loader():
    path = ROOT / "captures" / f"firefox-{VERSION}-source" / nl.LOADER
    return nl.read_loader(gzip.decompress(Path(str(path) + ".gz").read_bytes()).decode("utf-8"))


def _recipe(slug, id_, **changes):
    return {"slug": slug, "id": id_, "appId": "firefox-desktop", "publishedDate": "2026-01-01T00:00:00.000Z",
            "featureIds": ["feature"], **changes}


def test_the_loader_reads_the_desktop_collection_then_the_secure_one(loader):
    assert [c["name"] for c in loader["collections"]] == ["nimbus-desktop-experiments", "nimbus-secure-experiments"]
    assert loader["secure_feature_ids"] == ["prefFlips", "newtabTrainhopAddonDeployment"]


def test_the_recipes_of_a_collection_are_in_the_order_of_their_ids_and_then_of_their_publication(loader):
    desktop = [_recipe("c", "id-3", publishedDate="2026-03-01T00:00:00.000Z"),
               _recipe("a", "id-1", publishedDate="2026-03-01T00:00:00.000Z"),
               _recipe("b", "id-2", publishedDate="2026-02-01T00:00:00.000Z")]
    taken, dropped = nl.loader_order([("nimbus-desktop-experiments", desktop), ("nimbus-secure-experiments", [])], loader)
    assert [r["slug"] for _, r in taken] == ["b", "a", "c"]   # by id (a, b, c), then stable by publishedDate (b first)
    assert dropped == []


def test_a_collection_takes_only_the_features_it_is_for(loader):
    desktop = [_recipe("plain", "1"), _recipe("flip-in-desktop", "2", featureIds=["prefFlips"])]
    secure = [_recipe("flip", "3", featureIds=["prefFlips"]), _recipe("plain-in-secure", "4")]
    taken, dropped = nl.loader_order([("nimbus-desktop-experiments", desktop), ("nimbus-secure-experiments", secure)], loader)
    assert sorted(r["slug"] for _, r in taken) == ["flip", "plain"]
    assert sorted(slug for slug, _, _ in dropped) == ["flip-in-desktop", "plain-in-secure"]


def test_a_slug_in_two_places_keeps_the_first_place_and_the_last_recipe(loader):
    desktop = [_recipe("same", "1", marker="desktop"), _recipe("other", "2")]  # one publishedDate: the Map order stays
    secure = [_recipe("same", "3", marker="secure", featureIds=["prefFlips"])]
    taken, _ = nl.loader_order([("nimbus-desktop-experiments", desktop), ("nimbus-secure-experiments", secure)], loader)
    assert [(r["slug"], r.get("marker")) for _, r in taken] == [("same", "secure"), ("other", None)]

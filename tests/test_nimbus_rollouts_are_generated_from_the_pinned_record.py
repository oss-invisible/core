"""The Nimbus rollouts every Windows release user of the engine's Firefox is enrolled in are generated from a
pinned Remote Settings record, and a recipe that does not enroll every such user is listed with its reason.

  * the pinned extract of the record (captures/nimbus/, the whole changeset is not in the repository) is the bytes the
    registry names (sha256) and says where the whole changeset was read (url, read date, its sha256 and size) and the
    command that writes it again;
  * data/retail/nimbus_rollouts.json is what scripts/retail/gen_tables.py:nimbus_rollouts writes from it,
    for the Firefox version of the seal (no version is typed in the scripts);
  * on the real extract: the two rollouts of #651 are selected with their feature values, every record is
    selected or excluded (once), every selected recipe says from its own text why it enrolls everyone, and
    every excluded reason has a shape the rules write (each rule is shown on a synthetic recipe below);
  * one synthetic recipe per rule shows it excluded, and the forms the evaluator knows show it selected.

The expected values here come from the extract and from the rules (Remote Settings, Nimbus targeting), never
from what the generator prints.
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

from invisible_core import _retail

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1]
EXTRACT = ROOT / "captures" / "nimbus" / "nimbus-desktop-experiments.extract.20261211.json"
DATA = ROOT / "src" / "invisible_core" / "data" / "retail" / "nimbus_rollouts.json"
SEAL = ROOT / "src" / "invisible_core" / "seal.json"
#: The whole changeset the extract was made from (not in the repository).
RECORD_NAME = "nimbus-desktop-experiments.changeset.20261211.json"
RECORD_SHA256 = "fd98ec0aff69d053903f497856cd18e02274efc53a2ade46730335d1a97c7101"
RECORD_SIZE = 1148631


def _load_gen():
    scripts = str(ROOT / "scripts" / "retail")
    sys.path.insert(0, scripts)
    try:
        spec = importlib.util.spec_from_file_location("retail_gen_tables_nimbus", ROOT / "scripts" / "retail" / "gen_tables.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(scripts)
    return module


gen = _load_gen()
rules = gen.nimbus        # scripts/retail/nimbus_rollouts.py: the selection
targeting = rules.nt      # scripts/retail/nimbus_targeting.py: the evaluator

VERSION = json.loads(SEAL.read_text(encoding="utf-8"))["upstream_version"]
FEATURE_MANIFEST = yaml.safe_load(
    gzip.decompress((ROOT / "captures" / f"firefox-{VERSION}-source" / "toolkit/components/nimbus/FeatureManifest.yaml.gz").read_bytes()))


@pytest.fixture(scope="module")
def extract():
    return json.loads(EXTRACT.read_bytes())


@pytest.fixture(scope="module")
def kept(extract):
    """The records of the changeset that the selection keeps, whole (the others are in the extract by slug and reason)."""
    return extract["selected"]


@pytest.fixture(scope="module")
def table():
    return json.loads(DATA.read_bytes())


# --------------------------------------------------------------------------- the pinned record


def test_the_pinned_extract_is_the_bytes_the_registry_names_and_says_where_the_changeset_was_read(extract):
    registry = json.loads((ROOT / "captures" / "pinned.json").read_text(encoding="utf-8"))["entries"]
    entry = next(e for e in registry if e.get("generator") == "scripts/retail/gen_tables.py:nimbus_rollouts")
    assert entry["sources"][0] == {"record": f"nimbus/{EXTRACT.name}", "sha256": hashlib.sha256(EXTRACT.read_bytes()).hexdigest()}
    assert [s["record"] for s in entry["sources"]] == gen.GENERATORS["nimbus_rollouts"][2], "the pinned files of the Firefox source follow the record"
    source = extract["source"]
    assert extract["format"] == "nimbus-extract/1" and extract["firefox_version"] == VERSION
    assert source["sha256"] == RECORD_SHA256 and source["size"] == RECORD_SIZE and source["file"] == RECORD_NAME
    assert source["url"].startswith("https://firefox.settings.services.mozilla.com/")
    assert "nimbus-desktop-experiments" in source["url"] and source["read_date"] == "2026-12-11"
    assert isinstance(source["changeset_timestamp"], int) and isinstance(source["collection_last_modified"], int)
    assert source["command"].startswith("python scripts/retail/extract_nimbus_record.py --record " + RECORD_NAME)
    assert source["record_count"] == len(extract["selected"]) + len(extract["excluded"])


def test_the_whole_changeset_is_not_in_the_repository():
    # the extract of the generator, and the extract of the two collections the loader reads (the choice that follows
    # Nimbus's formula, tests/test_the_nimbus_rollouts_are_the_ones_firefox_enrolls.py): neither holds a whole changeset
    collections_extract = ROOT / "captures" / "nimbus" / "nimbus-experiments.extract.20261216.json.gz"
    assert sorted(p.name for p in (ROOT / "captures" / "nimbus").iterdir()) == sorted([EXTRACT.name, collections_extract.name])
    assert EXTRACT.stat().st_size < 1 << 17 and collections_extract.stat().st_size < 1 << 17


def test_the_pinned_extract_is_not_rewritten_by_a_checkout():
    # captures/** is -text: the bytes (and so the sha256) are the same on every system
    assert b"\r\n" not in EXTRACT.read_bytes()


def test_the_committed_table_is_what_the_generator_writes_from_the_extract():
    assert DATA.read_bytes() == gen.nimbus_rollouts(gen.GENERATORS["nimbus_rollouts"][2])
    assert gen.NIMBUS_EXTRACT == [f"nimbus/{EXTRACT.name}"]
    assert gen.GENERATORS["nimbus_rollouts"][2] == gen.NIMBUS_EXTRACT + gen.NIMBUS_FIREFOX_SOURCES


def test_the_extract_is_what_the_extract_script_writes_from_a_changeset():
    """The script makes the extract with the selection of the generator: a changeset of two records gives one selected
    (whole) and one excluded with its reason, with the sha256 and size of the changeset it was read from."""
    spec = importlib.util.spec_from_file_location("retail_extract_nimbus_record", ROOT / "scripts" / "retail" / "extract_nimbus_record.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    feature = sorted(FEATURE_MANIFEST)[0]  # a feature of the manifest of this Firefox: the selection checks it
    own = dict(featureIds=[feature], branches=[{"slug": "b", "ratio": 1, "features": [{"featureId": feature, "value": {}}]}])
    keep, drop = _recipe(slug="kept", **own), _recipe(slug="dropped", isEnrollmentPaused=True, **own)
    raw = json.dumps({"changes": [drop, keep]}).encode()
    meta = {"url": "https://example.test/changeset", "bucket": "main", "collection": "c", "changeset_timestamp": 1,
            "collection_last_modified": 2, "read_date": "2026-01-02", "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)}
    out = script.build(raw, meta, "x.changeset.json", "x.meta.json", VERSION)
    assert out["selected"] == [keep] and out["excluded"] == [{"slug": "dropped", "reason": "paused"}]
    assert out["source"]["sha256"] == meta["sha256"] and out["source"]["size"] == len(raw) and out["source"]["record_count"] == 2
    assert out["source"]["command"] == "python scripts/retail/extract_nimbus_record.py --record x.changeset.json --meta x.meta.json"
    assert script.dumps(out) == script.dumps(script.build(raw, meta, "x.changeset.json", "x.meta.json", VERSION))
    with pytest.raises(SystemExit):  # bytes that are not the ones the metadata names
        script.build(raw + b" ", meta, "x.changeset.json", "x.meta.json", VERSION)


def test_the_version_is_the_seals_and_no_script_types_one(table):
    assert table["firefox_version"] == VERSION
    import inspect

    texts = {name: (ROOT / "scripts" / "retail" / name).read_text(encoding="utf-8")
             for name in ("nimbus_rollouts.py", "nimbus_targeting.py", "nimbus_firefox.py", "nimbus_prefs.py")}
    texts["gen_tables.py:nimbus_rollouts"] = inspect.getsource(gen.nimbus_rollouts)  # the file names other releases' captures
    for name, text in texts.items():
        assert VERSION not in text, f"{name} types the engine's version"


def test_no_script_lists_a_slug_of_the_record(extract):
    slugs = {c["slug"] for c in extract["selected"]} | {e["slug"] for e in extract["excluded"]}
    for name in ("gen_tables.py", "nimbus_rollouts.py", "nimbus_targeting.py", "nimbus_firefox.py", "nimbus_prefs.py"):
        text = (ROOT / "scripts" / "retail" / name).read_text(encoding="utf-8")
        assert not [s for s in slugs if s in text], f"{name} names a slug of the record"


def test_the_table_loads_through_the_core_reader(table):
    assert _retail.table("nimbus_rollouts") == table
    assert table["channel"] == "release" and table["os"] == "windows"
    assert table["record"]["full_record_sha256"] == RECORD_SHA256 and table["record"]["read_date"] == "2026-12-11"
    assert table["record"]["sha256"] == hashlib.sha256(EXTRACT.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- the real extract


def test_the_two_rollouts_of_the_issue_are_selected_with_their_values(table, kept):
    by_slug = {r["slug"]: r for r in table["selected"]}
    happy = by_slug["happy-eyeballs-release-rollout"]
    assert happy["branch"]["features"] == [{"featureId": "networkingConnections", "value": {"happyEyeballsEnabled": True}}]
    assert happy["feature_ids"] == ["networkingConnections"] and happy["branch"]["slug"] == "rollout"
    dictionaries = by_slug["compression-dictionaries-rollout-153-release"]
    assert dictionaries["branch"]["features"] == [{"featureId": "compressionDictionaries", "value": {"enableDictionaries": True}}]
    # and the branch, the feature ids and the whole recipe are the extract's (the record's, whole), not a copy that was edited
    originals = {c["slug"]: c for c in kept}
    for r in (happy, dictionaries):
        recipe = originals[r["slug"]]
        assert r["recipe"] == recipe
        assert len(recipe["branches"]) == 1 and r["branch"]["slug"] == recipe["branches"][0]["slug"]
        assert r["branch"]["features"] == [{"featureId": f["featureId"], "value": f["value"]}
                                           for f in recipe["branches"][0]["features"]]
        assert r["feature_ids"] == recipe["featureIds"]


def test_every_record_is_selected_or_excluded_once_and_the_order_is_by_slug(table, extract):
    selected = [r["slug"] for r in table["selected"]]
    excluded = [e["slug"] for e in table["excluded"]]
    assert selected == sorted(selected) and excluded == sorted(excluded)
    assert len(selected + excluded) == len(set(selected + excluded)) == extract["source"]["record_count"] == 321
    assert selected == [c["slug"] for c in extract["selected"]] and table["excluded"] == extract["excluded"], (
        "the table is the extract's two lists")
    assert all(e["reason"] for e in table["excluded"])


_VERSION_FORM = r"\(version\|versionCompare\('(\d+)\.!'\) >= 0\)"
_CHANNELS = r"\(browserSettings\.update\.channel (?:in \[([^\]]*)\]|== \"release\")\)"


def _stated_reason(recipe):
    """Why this recipe enrolls every Windows release user of the engine's version, read from the record's own text
    by the shapes it takes there; None when the text is none of them (or says release is not in, or the version is
    above the engine's)."""
    t = recipe["targeting"]
    major = int(VERSION.split(".")[0])
    if recipe["channel"] not in ("", "release"):
        return None
    for pattern in (
        rf"^{_CHANNELS} && {_VERSION_FORM}$",
        rf"^{_CHANNELS} && \(\(experiment\.slug in activeRollouts\) \|\| \({_VERSION_FORM}\)\)$",
    ):
        m = re.match(pattern, t)
        if m:
            channels, floor = m.groups()
            if channels is not None and '"release"' not in channels:
                return None
            return f"channel release and the version is at least {floor}" if int(floor) <= major else None
    m = re.match(rf"^{_VERSION_FORM}$", t)  # no channel test: every channel, the release one too
    if m:
        return f"no channel test, the version is at least {m.group(1)}" if int(m.group(1)) <= major else None
    m = re.match(rf"^{_CHANNELS} && \(version\|versionCompare\('(\d+)\.(\d+)\.(\d+)'\) >= 0\)$", t)
    if m:
        return "channel release and the version is at least a point release of an older one" if int(m.group(2)) < major else None
    m = re.match(rf"^{_CHANNELS} && \(version\|versionCompare\('(\d+)\.(\d+)\.(\d+)'\) <= 0\) && "
                 rf"\(\(experiment\.slug in activeRollouts\) \|\| \({_VERSION_FORM}\)\)$", t)
    if m and (int(m.group(2)), int(m.group(3))) > (major, 0) and int(m.group(5)) <= major:
        return "channel release, the version is at most a 159.4.0 (above every 159 release), at least an older one"
    return None


def test_every_selected_recipe_states_why_it_enrolls_every_user(table, kept):
    originals = {c["slug"]: c for c in kept}
    assert table["selected"], "nothing is selected"
    for r in table["selected"]:
        recipe = originals[r["slug"]]
        assert recipe["isRollout"] is True and recipe["appName"] == "firefox_desktop"
        assert recipe["bucketConfig"]["count"] == recipe["bucketConfig"]["total"]
        assert recipe["isEnrollmentPaused"] is False and not recipe["locales"] and not recipe.get("isFirefoxLabsOptIn")
        assert not recipe["endDate"] and not recipe["enrollmentEndDate"] and len(recipe["branches"]) == 1
        assert _stated_reason(recipe), f"{r['slug']}: {recipe['targeting']!r} is not a form that enrolls every user"
        floors = re.findall(r"versionCompare\('(\d+)\.", recipe["targeting"])
        assert floors and all(int(f) <= int(VERSION.split(".")[0]) for f in floors)


def test_the_labs_opt_ins_and_the_locale_lists_are_not_selected(kept):
    for c in kept:
        assert not c.get("isFirefoxLabsOptIn"), "an opt-in is not an enrollment of every user"
        assert not c.get("locales"), "a locale list is not every user"


#: The shape of every reason the rules write (nimbus_rollouts._reason); each is shown on a synthetic recipe below.
_REASON_SHAPES = [
    r"deleted", r"not a rollout", r"app is '[^']*', not firefox_desktop", r"channel is '[^']*', not release",
    r"no bucket configuration", r"bucket is \d+ of \d+, not 100%", r"paused", r"Firefox Labs opt-in", r"has an end date",
    r"locales are restricted", r"has \d+ branches, not one", rf"feature not in Firefox {re.escape(VERSION)}: \w+",
    r"targeting form not known: .+",
    r"targeting is false for a release user on Windows: .+",
]


def test_every_excluded_reason_has_a_shape_the_rules_write(table):
    kinds = set()
    for e in table["excluded"]:
        why = e["reason"]
        assert any(re.fullmatch(shape, why, re.S) for shape in _REASON_SHAPES), f"{e['slug']}: {why!r}"
        if why.startswith("bucket is "):
            count, total = re.fullmatch(r"bucket is (\d+) of (\d+), not 100%", why).groups()
            assert count != total
        if why.startswith("channel is "):
            assert not why.startswith("channel is 'release'") and not why.startswith("channel is ''")
        if why.startswith("feature not in Firefox "):
            assert why.rsplit(": ", 1)[1] not in FEATURE_MANIFEST, f"{why}: the manifest has it"
        kinds.add(" ".join(why.split(" ")[:2]))
    assert len(kinds) >= 8, "the extract exercises the rules"


def test_the_beta_and_nightly_rollouts_are_not_selected(kept):
    for c in kept:
        assert c["channel"] not in ("beta", "nightly", "esr")
        assert not re.fullmatch(r'\(browserSettings\.update\.channel in \["(beta|nightly)"\]\).*', c["targeting"], re.S), (
            "a recipe for the beta channel only enrolls no release user")


def test_the_features_two_selected_rollouts_share_are_listed(table):
    seen = {}
    for r in table["selected"]:
        for f in r["feature_ids"]:
            seen.setdefault(f, []).append(r["slug"])
    assert table["feature_overlaps"] == {f: sorted(s) for f, s in sorted(seen.items()) if len(s) > 1}
    assert "glean" in table["feature_overlaps"], "three selected rollouts set the glean feature"


# --------------------------------------------------------------------------- synthetic recipes, one per rule

#: The feature manifest the synthetic recipes are judged against: the one feature they set, which does not allow co-enrollment.
SYNTHETIC_MANIFEST = {"someFeature": {"description": "a feature", "variables": {"on": {"type": "boolean"}}}}

BASE = {
    "slug": "synthetic",
    "isRollout": True,
    "appName": "firefox_desktop",
    "channel": "",
    "bucketConfig": {"count": 10000, "total": 10000, "start": 0, "namespace": "n", "randomizationUnit": "group_id"},
    "isEnrollmentPaused": False,
    "isFirefoxLabsOptIn": False,
    "endDate": None,
    "enrollmentEndDate": None,
    "locales": None,
    "branches": [{"slug": "control", "ratio": 1, "features": [{"featureId": "someFeature", "value": {"on": True}}]}],
    "featureIds": ["someFeature"],
    "targeting": "(browserSettings.update.channel in [\"release\"]) && (version|versionCompare('150.!') >= 0)",
}


def _recipe(**changes):
    recipe = copy.deepcopy(BASE)
    recipe.update(changes)
    return recipe


def _decide(**changes):
    selected, excluded = rules.select([_recipe(**changes)], VERSION, SYNTHETIC_MANIFEST)
    return selected, excluded


def _excluded(**changes):
    selected, excluded = _decide(**changes)
    assert not selected, f"selected: {changes}"
    assert len(excluded) == 1 and excluded[0]["slug"] == "synthetic"
    return excluded[0]["reason"]


def test_the_base_recipe_is_selected_with_its_branch_and_features():
    selected, excluded = _decide()
    assert excluded == [] and len(selected) == 1
    r = selected[0]
    assert r["slug"] == "synthetic" and r["branch"] == {"slug": "control", "features": [{"featureId": "someFeature", "value": {"on": True}}]}
    assert r["feature_ids"] == ["someFeature"] and r["recipe"] == BASE


def test_an_experiment_is_excluded():
    assert _excluded(isRollout=False) == "not a rollout"


def test_another_application_is_excluded():
    assert "firefox_desktop" in _excluded(appName="fenix")


def test_a_half_bucket_is_excluded():
    bucket = dict(BASE["bucketConfig"], count=5000)
    assert _excluded(bucketConfig=bucket) == "bucket is 5000 of 10000, not 100%"


def test_a_missing_bucket_is_excluded():
    assert _excluded(bucketConfig=None) == "no bucket configuration"


def test_a_beta_recipe_is_excluded_by_its_channel_field():
    assert _excluded(channel="beta") == "channel is 'beta', not release"


def test_a_recipe_whose_targeting_names_only_beta_is_excluded():
    reason = _excluded(targeting="(browserSettings.update.channel in [\"beta\"]) && (version|versionCompare('150.!') >= 0)")
    assert reason.startswith("targeting is false") and "beta" in reason


def test_a_paused_recipe_is_excluded():
    assert _excluded(isEnrollmentPaused=True) == "paused"


def test_a_firefox_labs_opt_in_is_excluded():
    assert _excluded(isFirefoxLabsOptIn=True) == "Firefox Labs opt-in"


def test_a_recipe_with_an_end_date_is_excluded():
    assert _excluded(enrollmentEndDate="2026-12-31") == "has an end date"
    assert _excluded(endDate="2027-01-31") == "has an end date"


def test_a_recipe_with_a_locale_list_is_excluded():
    assert _excluded(locales=["de"]) == "locales are restricted"


def test_a_rollout_has_one_branch():
    two = BASE["branches"] * 2
    assert _excluded(branches=two) == "has 2 branches, not one"


def test_a_version_the_engine_is_below_is_excluded():
    major = int(VERSION.split(".")[0])
    reason = _excluded(targeting=f"(version|versionCompare('{major + 1}.!') >= 0)")
    assert reason.startswith("targeting is false") and f"{major + 1}.!" in reason


def test_a_version_ceiling_the_engine_is_above_is_excluded():
    major = int(VERSION.split(".")[0])
    assert _excluded(targeting=f"(version|versionCompare('{major - 1}.*') <= 0)").startswith("targeting is false")


def test_a_point_release_bound_splits_the_users_and_is_not_decided():
    # a user of 159.0 and a user of 159.0.1 do not both satisfy >= 159.0.1
    reason = _excluded(targeting=f"(version|versionCompare('{VERSION}.1') >= 0)")
    assert reason.startswith("targeting form not known: ")


@pytest.mark.parametrize("form, part", [
    ("(region in ['US'])", "region in ['US']"),
    ("(locale in ['en-US'])", "locale in ['en-US']"),
    ("('browser.some.pref'|preferenceValue)", "'browser.some.pref'|preferenceValue"),
    ("(('x' in enrollments) == false)", "'x' in enrollments"),
    ("isFxASignedIn", "isFxASignedIn"),
    ("os.windowsVersion >= 10", "os.windowsVersion >= 10"),
    ("(version|aFilterNobodyKnows(3) >= 0)", "version|aFilterNobodyKnows(3) >= 0"),
    ("(userMonthlyActivity|length > 3)", "userMonthlyActivity|length > 3"),
])
def test_a_targeting_form_that_depends_on_the_user_or_is_unknown_is_excluded_with_its_part(form, part):
    reason = _excluded(targeting=f"(browserSettings.update.channel in [\"release\"]) && {form}")
    assert reason == f"targeting form not known: {part}"


def test_an_or_that_cannot_be_decided_is_excluded():
    reason = _excluded(targeting="(region in ['US']) || (locale in ['de'])")
    assert reason.startswith("targeting form not known: ")


def test_an_or_with_one_undecided_side_and_one_false_side_is_excluded():
    assert _excluded(targeting="(region in ['US']) || (browserSettings.update.channel in [\"beta\"])").startswith(
        "targeting form not known: region in ['US']")


def test_and_and_or_mixed_without_parentheses_are_not_read():
    assert _excluded(targeting="true && true || true").startswith("targeting form not known: ")


def test_a_false_conjunct_decides_even_beside_an_unknown_one():
    reason = _excluded(targeting="(region in ['US']) && (browserSettings.update.channel in [\"beta\"])")
    assert reason.startswith("targeting is false")


def test_no_targeting_and_text_that_is_not_a_form_are_excluded():
    assert _excluded(targeting=None).startswith("targeting form not known: ")
    assert _excluded(targeting="").startswith("targeting form not known: ")
    assert _excluded(targeting="version ??? 3").startswith("targeting form not known: ")
    assert _excluded(targeting="(version|versionCompare('150.!') >= 0").startswith("targeting form not known: ")


@pytest.mark.parametrize("form", [
    "true",
    "browserSettings.update.channel == \"release\"",
    "browserSettings.update.channel in [\"beta\", \"release\"]",
    "!(browserSettings.update.channel in [\"beta\", \"nightly\"])",
    "browserSettings.update.channel != \"beta\"",
    "os.isWindows",
    "!os.isMac",
    "!os.isLinux",
    "os.isWindows && !os.isMac && !os.isLinux",
    "(os.isWindows) && (browserSettings.update.channel in [\"release\"]) && (version|versionCompare('151.!') >= 0)",
    f"(version|versionCompare('{VERSION.split('.')[0]}.!') >= 0)",
    f"(version|versionCompare('{VERSION}') >= 0)",
    f"(version|versionCompare('{int(VERSION.split('.')[0]) + 5}.*') <= 0)",
    "(experiment.slug in activeRollouts) || (version|versionCompare('150.!') >= 0)",
    "(version|versionCompare('150.!') >= 0) || (region in ['US'])",
    "(region in ['US']) || true",
    "((region in ['US']) == false) || true",
    "version|versionCompare('1.0') > 0",
    "1 + 1 == 2",
])
def test_a_known_form_is_selected(form):
    selected, excluded = _decide(targeting=form)
    assert len(selected) == 1 and excluded == [], f"{form!r}: {excluded}"


@pytest.mark.parametrize("form", [
    "false",
    "os.isMac",
    "os.isLinux",
    "!os.isWindows",
    "browserSettings.update.channel == \"beta\"",
    "browserSettings.update.channel in [\"nightly\"]",
    "os.isWindows && os.isMac",
    "(region in ['US']) && os.isMac",
    "(version|versionCompare('150.!') < 0)",
])
def test_a_form_false_for_a_windows_release_user_is_excluded(form):
    assert _excluded(targeting=form).startswith("targeting is false for a release user on Windows: ")


# --------------------------------------------------------------------------- the version order the evaluator reads


@pytest.mark.parametrize("a, b, expected", [
    ("159.0", "159.0", 0),
    ("159.0", "159.0.0", 0),
    ("159.0", "151.!", 1),        # 151.! is before every 151.x release
    ("151.0", "151.!", 1),
    ("150.0", "151.!", -1),
    ("159.0", "160.!", -1),
    ("159.0", "159.*", -1),       # * is above every number
    ("159.0.1", "159.0", 1),
    ("159.0", "159.0.1", -1),
    ("140.0.4", "140.0", 1),
    ("1.0pre", "1.0", -1),        # a pre-release is before its release
    ("1.0", "1.0pre1", 1),
    ("1.0b2", "1.0b10", -1),
    ("2.0", "10.0", -1),
])
def test_the_version_order_is_mozillas(a, b, expected):
    assert targeting.version_compare(a, b) == expected
    assert targeting.version_compare(b, a) == -expected

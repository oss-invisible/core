"""What Firefox itself says about Nimbus enrollments, read from the pinned source of its release.

Everything here is read from the files pinned under captures/firefox-<version>-source/ (pin_firefox_source.py); no
pref name, feature id, SQL text or migration count is typed in this file. What it reads:

  * the feature manifest (toolkit/components/nimbus/FeatureManifest.yaml): which features exist, which allow
    co-enrollment, which variable sets which pref on which branch;
  * the prefs a rollout stores as `setPrefs` (ExperimentManager.sys.mjs `_getPrefsForBranch`): {name, branch,
    featureId, variable, originalValue}, in the order Firefox builds them;
  * the migrations a returning profile has run (Migrations.sys.mjs): for each phase the index of its last one;
  * the schema of the shared profiles datastore (ProfilesDatastoreService.sys.mjs `createTables`) and the pragmas
    `openDatastoreConnection` sets.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

import yaml

import nimbus_prefs as prefs
from pin_firefox_source import read_pinned

#: The pinned files this module reads (paths in the Firefox source).
MANIFEST = "toolkit/components/nimbus/FeatureManifest.yaml"
STATIC_PREFS = "modules/libpref/init/StaticPrefList.yaml"
ALL_JS = "modules/libpref/init/all.js"
FIREFOX_JS = "browser/app/profile/firefox.js"
DATASTORE = "toolkit/profile/ProfilesDatastoreService.sys.mjs"
MIGRATIONS = "toolkit/components/nimbus/lib/Migrations.sys.mjs"
ENROLLMENTS = "toolkit/components/nimbus/lib/Enrollments.sys.mjs"
EXPERIMENT_MANAGER = "toolkit/components/nimbus/lib/ExperimentManager.sys.mjs"
EXPERIMENT_STORE = "toolkit/components/nimbus/lib/ExperimentStore.sys.mjs"
SHARED_DATA_MAP = "toolkit/components/nimbus/lib/SharedDataMap.sys.mjs"
PREF_UTILS = "toolkit/modules/PrefUtils.sys.mjs"
SOURCE_PATHS = [MANIFEST, STATIC_PREFS, ALL_JS, FIREFOX_JS, DATASTORE, MIGRATIONS, ENROLLMENTS, EXPERIMENT_MANAGER,
                EXPERIMENT_STORE, SHARED_DATA_MAP, PREF_UTILS]


class Source:
    """The pinned files of one release, read once."""

    def __init__(self, version: str):
        self.version = version
        self.text = {p: read_pinned(version, p).decode("utf-8") for p in SOURCE_PATHS}
        self.manifest: Dict[str, Any] = yaml.safe_load(self.text[MANIFEST])


# --------------------------------------------------------------------------- the manifest


def feature_is_known(src: Source, feature_id: str) -> bool:
    return feature_id in src.manifest


def allows_coenrollment(src: Source, feature_id: str) -> bool:
    return src.manifest[feature_id].get("allowCoenrollment") is True


def check_the_source_says_what_this_module_reads(src: Source) -> None:
    """The few forms of the code that the rules below rely on are present in the pinned files, or the module refuses."""
    em, store, ds = src.text[EXPERIMENT_MANAGER], src.text[EXPERIMENT_STORE], src.text[DATASTORE]
    needs = {
        EXPERIMENT_MANAGER: ["const { pref: prefName, branch: prefBranch } = setPref;",
                             "originalValue = lazy.PrefUtils.getPrefStrict(",
                             "for (let [variable, value] of Object.entries(featureValue)) {",
                             "if (feature.allowCoenrollment) {",
                             "if (!feature) {",
                             "reason: CannotEnrollFeatureReason.DOES_NOT_EXIST,",
                             "    const prefs = [];\n    const prefsToSet = [];",
                             "enrollment.prefs = result.prefs;"],
        ENROLLMENTS: ["enrollment.active && enrollment.prefs\n              ? JSON.stringify(enrollment.prefs)\n              : null,"],
        PREF_UTILS: ['if (branch === "user" && !Services.prefs.prefHasUserValue(pref)) {\n      return null;'],
    }
    for path, forms in needs.items():
        for form in forms:
            if form not in src.text[path]:
                raise SystemExit(f"{path}: the form this module reads is not there: {form!r}")
    if "_prefFlips._annotateEnrollment" not in em or store.count("isEarlyStartup") < 2 or "ProfD" not in ds:
        raise SystemExit("the pinned source is not the shape this module reads")


# --------------------------------------------------------------------------- setPrefs


def _entries_order(variables: List[str]) -> List[str]:
    """Object.entries order of the keys of a JSON object: integer-like keys ascending first, then insertion order."""
    if any(re.fullmatch(r"0|[1-9][0-9]*", k) for k in variables):
        raise SystemExit(f"a feature variable named like an array index {variables}: the order Firefox reads is not decided here")
    return list(variables)


def set_prefs(src: Source, branch: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The `prefs` annotation of an enrollment in `branch` (ExperimentManager._getPrefsForBranch, rollout, no other
    enrollment, no prefFlips): {name, branch, featureId, variable, originalValue}, in Firefox's order."""
    out: List[Dict[str, Any]] = []
    for feature in branch["features"]:
        feature_id = feature["featureId"]
        if feature_id == "prefFlips":
            raise SystemExit("a rollout of the prefFlips feature: its annotation is not read here")
        manifest = src.manifest[feature_id]
        if manifest.get("isEarlyStartup"):
            raise SystemExit(f"{feature_id}: an early-startup feature is also stored in prefs (the sync store), which is not read here")
        for variable in _entries_order(list(feature["value"])):
            definition = (manifest.get("variables") or {}).get(variable)
            set_pref = definition.get("setPref") if definition else None
            if not set_pref:
                continue
            if not isinstance(set_pref, dict) or set_pref.get("branch") not in ("user", "default") or "pref" not in set_pref:
                raise SystemExit(f"{feature_id}.{variable}: setPref {set_pref!r} is not the {{pref, branch}} form Firefox reads")
            name, pref_branch = set_pref["pref"], set_pref["branch"]
            if pref_branch == "user":
                # PrefUtils.getPrefStrict: a user-branch pref with no user value is null (the profile is new)
                original: Any = None
            else:
                try:
                    original = prefs.default_value(name, src.text[STATIC_PREFS], src.text[ALL_JS], src.text[FIREFOX_JS])
                except prefs.Undecidable as exc:
                    raise SystemExit(f"{feature_id}.{variable}: the original value of {name} is not decided: {exc}")
            out.append({"name": name, "branch": pref_branch, "featureId": feature_id, "variable": variable,
                        "originalValue": original})
    return out


# --------------------------------------------------------------------------- migrations


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", text)


def _matching(text: str, open_at: int, open_ch: str, close_ch: str) -> int:
    depth, i = 0, open_at
    quote: Optional[str] = None
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'`":
            quote = c
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise SystemExit("unbalanced brackets in the pinned source")


def migration_prefs(src: Source) -> Dict[str, int]:
    """`nimbus.migrations.<phase>` -> the index of the last migration of the phase (what a profile that ran them all has)."""
    text = _strip_comments(src.text[MIGRATIONS])
    phases = dict(re.findall(r"^\s*([A-Z_]+):\s*\"([a-z-]+)\",?\s*$", text[text.index("const Phase"):text.index("});", text.index("const Phase"))], re.M))
    pref_form = re.search(r"`nimbus\.migrations\.\$\{v\}`", text)
    if not phases or not pref_form:
        raise SystemExit("Migrations.sys.mjs: the phases or the pref they are stored in are not in the form this module reads")
    block_at = text.index("MIGRATIONS: {")
    block = text[block_at:_matching(text, text.index("{", block_at), "{", "}") + 1]
    out: Dict[str, int] = {}
    for key, value in phases.items():
        m = re.search(r"\[Phase\.%s\]:\s*\[" % key, block)
        if not m:
            raise SystemExit(f"Migrations.sys.mjs: no migrations listed for the phase {value}")
        start = m.end() - 1
        array = block[start:_matching(block, start, "[", "]") + 1]
        # the calls of `migration(...)` at the top level of the array
        count, depth, i = 0, 0, 0
        while i < len(array):
            if array[i] in "([{":
                depth += 1
            elif array[i] in ")]}":
                depth -= 1
            elif depth == 1 and array.startswith("migration(", i) and not array[i - 1].isalnum():
                count += 1
            i += 1
        if count == 0:
            raise SystemExit(f"Migrations.sys.mjs: the phase {value} lists no migration")
        out[f"nimbus.migrations.{value}"] = count - 1
    return dict(sorted(out.items()))


# --------------------------------------------------------------------------- the schema


def datastore_schema(src: Source) -> Dict[str, Any]:
    """The pragmas `openDatastoreConnection` sets, and the steps of `createTables` (the SQL it executes, per schema
    version), with the user_version the last step leaves."""
    text = src.text[DATASTORE]
    m = re.search(r"async function openDatastoreConnection\(path\) \{(.*?)\n\}", text, re.S)
    pragmas = re.findall(r'connection\.execute\("(PRAGMA [^"]+)"\)', m.group(1)) if m else []
    if not pragmas or "openNotExclusive: true" not in m.group(1):
        raise SystemExit("ProfilesDatastoreService.sys.mjs: openDatastoreConnection is not in the form this module reads")
    at = text.index("async createTables() {")
    body = text[at:_matching(text, text.index("{", at), "{", "}") + 1]
    final = re.search(r"currentVersion == (\d+)\) \{\s*return;", body)
    constants = {name: sql for name, sql in re.findall(r"const (\w+) = `(.*?)`;", body, re.S)}
    steps: List[Dict[str, Any]] = []
    for blk in re.finditer(r"if \(currentVersion < (\d+)\) \{", body):
        version = int(blk.group(1))
        inner = body[blk.end() - 1:_matching(body, blk.end() - 1, "{", "}") + 1]
        statements: List[str] = []
        for call in re.finditer(r"await this\.#connection\.execute\(\s*(\"[^\"]*\"|\w+)\s*\)", inner):
            arg = call.group(1)
            statements.append(arg[1:-1] if arg.startswith('"') else constants[arg])
        if f"setSchemaVersion({version})" not in inner or not statements:
            raise SystemExit(f"ProfilesDatastoreService.sys.mjs: the step {version} is not in the form this module reads")
        steps.append({"user_version": version, "statements": statements})
    if not final or [s["user_version"] for s in steps] != list(range(1, int(final.group(1)) + 1)):
        raise SystemExit("ProfilesDatastoreService.sys.mjs: the steps of createTables are not 1..N with N the version it returns on")
    return {"pragmas": pragmas, "steps": steps, "user_version": int(final.group(1))}


# --------------------------------------------------------------------------- the stores


def _object_keys(text: str) -> List[str]:
    """The keys of an object literal written `{ a, b: x(), c }`, in order (one key per line at the top level)."""
    keys, depth = [], 0
    for line in text.split("\n"):
        m = re.match(r"^\s*(\w+)\s*(?::|,|$)", line)
        if m and depth == 0:
            keys.append(m.group(1))
        depth += sum(line.count(c) for c in "([{") - sum(line.count(c) for c in ")]}")
    return keys


def store_shapes(src: Source) -> Dict[str, Any]:
    """How a rollout is stored, read from the pinned code.

    insert_columns       the columns of the NimbusEnrollments insert, in the order Firefox writes them
    enrollment_keys      the keys of the enrollment object `createIncompleteEnrollment` builds, in order; the keys
                         `source`, `lastSeen`, `active` and `branch` are set by the code, the others are the recipe's
    enrollment_labs_keys the keys added when the recipe has `isFirefoxLabsOptIn` (any value, `false` too)
    recipe_defaults      the defaults of the destructuring of the recipe (a key the recipe lacks is left out of the
                         object, as JSON.stringify leaves out `undefined`, unless it has one here)
    source               the `source` of a recipe from Remote Settings
    """
    text = src.text[ENROLLMENTS]
    m = re.search(r"INSERT INTO NimbusEnrollments\((.*?)\)\s*VALUES", text, re.S)
    if not m:
        raise SystemExit("Enrollments.sys.mjs: the insert is not in the form this module reads")
    columns = [c.strip() for c in m.group(1).split(",")]
    em = src.text[EXPERIMENT_MANAGER]
    fn = em[em.index("static createIncompleteEnrollment("):]
    fn = fn[:fn.index("return enrollment;")]
    assign = re.search(r"Object\.assign\(\s*\{(.*?)\},\s*typeof isFirefoxLabsOptIn !== \"undefined\"\s*\?\s*\{(.*?)\}\s*:\s*\{\},\s*rest\s*\)", fn, re.S)
    destructuring = re.search(r"const \{([^{}]*)\} = recipe;", fn, re.S)
    if not assign or not destructuring or "lastSeen: new Date().toJSON()" not in assign.group(1):
        raise SystemExit("ExperimentManager.sys.mjs: createIncompleteEnrollment is not in the form this module reads")
    defaults: Dict[str, Any] = {}
    for item in destructuring.group(1).split(","):
        item = item.strip()
        if "=" in item:
            key, value = [x.strip() for x in item.split("=")]
            defaults[key] = {"null": None, "false": False, "true": True}[value]
    migrations = src.text[MIGRATIONS]
    source = re.search(r'if \(source === "([a-z-]+)"\) \{\s*recipe = recipesBySlug', migrations)
    if not source:
        raise SystemExit("Migrations.sys.mjs: the source of a recipe from Remote Settings is not in the form this module reads")
    # a rollout with no variable that sets a pref: `prefs` is the empty list (_getPrefsForBranch), which is truthy, so the
    # row's setPrefs is the JSON of the empty list and the store's `prefs` is the empty list (check_the_source_says...)
    return {"insert_columns": columns,
            "set_prefs_when_a_rollout_sets_none": [],
            "enrollment_keys": _object_keys(assign.group(1)),
            "enrollment_labs_keys": _object_keys(assign.group(2)),
            "recipe_defaults": defaults,
            "source": source.group(1)}

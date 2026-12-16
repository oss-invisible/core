"""What the Nimbus loader of Firefox 159 hands to `checkRecipe`, and the reasons a recipe never enrolls any user.

`RemoteSettingsExperimentLoader.#updateImpl` (RemoteSettingsExperimentLoader.sys.mjs:470-600) reads the recipes of two
collections, in this order, and checks them one after the other (`checkRecipe`, then `manager.onRecipe`, in a loop that
awaits each: :571-574):

  1. the collections: `nimbus-desktop-experiments` first, `nimbus-secure-experiments` second (:640-643,
     `getRecipesFromAllCollections`); each is read with `client.get()` (:652), which lists the records of the local
     database (services/settings/Database.sys.mjs:43-65 `list`, the `cid` index of the `records` store whose key path is
     `["_cid", "id"]`, IDBHelpers.sys.mjs:164-170), that is by `id`, in the order IndexedDB sorts keys: strings by
     UTF-16 code unit;
  2. the recipes of a collection are kept when they pass its feature rule (:84-96, :849-877): the desktop collection takes
     none whose `featureIds` has a secure feature (`SECURE_FEATURE_IDS`, :79-82), the secure collection takes only those
     that have one;
  3. `_partitionRecipes` (:1072-1136): a map by slug (a later recipe of one slug replaces the value, the first keeps
     the place), the recipes whose `appId` is `firefox-desktop`, sorted by `new Date(publishedDate ?? 0)` ascending
     (a stable sort: the order above breaks ties). A profile with no enrollment has no `existingEnrollments`.

`reason_for_nobody` is the reasons of `checkRecipe`, `onRecipe` and `canEnroll` that hold for every user whatever the
environment is: they leave a recipe out of the extract with the reason, and the formula never looks at it.
"""
from __future__ import annotations

import calendar
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple


LOADER = "toolkit/components/nimbus/lib/RemoteSettingsExperimentLoader.sys.mjs"
APP_ID = "firefox-desktop"


def read_loader(text: str) -> Dict[str, Any]:
    """The facts of the loader source this module relies on: the ids of its two collections in the order it reads them
    and the feature rule of each. Refuses a source that is not in the form it reads."""
    secure = re.search(r"const SECURE_FEATURE_IDS = new Set\(\[\s*((?:\"[A-Za-z0-9_-]+\",?\s*)+)\]\);", text)
    secure_id = re.search(r'const SECURE_EXPERIMENTS_COLLECTION_ID = "([a-z-]+)";', text)
    default_id = re.search(r'pref: "messaging-system\.rsexperimentloader\.collection_id",\s*default: "([a-z-]+)",', text)
    order = re.search(r"for \(const collectionKind of \[\s*EXPERIMENTS_COLLECTION,\s*SECURE_EXPERIMENTS_COLLECTION,\s*\]\)", text)
    options = re.search(r"\[EXPERIMENTS_COLLECTION\]: \{[^}]*disallowedFeatureIds: SECURE_FEATURE_IDS,[^}]*\},\s*"
                        r"\[SECURE_EXPERIMENTS_COLLECTION\]: \{[^}]*requiredFeatureIds: SECURE_FEATURE_IDS,", text, re.S)
    app = re.search(r'APP_ID: \{\s*pref: "nimbus\.appId",\s*default: "([a-z-]+)",', text)
    flat = re.sub(r"\s+", " ", text)
    partition = ('.filter(r => r.appId === "firefox-desktop")' in flat
                 and "new Date(a.publishedDate ?? 0) - new Date(b.publishedDate ?? 0)" in flat)
    if not (secure and secure_id and default_id and order and options and app and partition and APP_ID == app.group(1)):
        raise SystemExit(f"{LOADER}: the loader is not in the form this module reads")
    return {
        "secure_feature_ids": re.findall(r'"([A-Za-z0-9_-]+)"', secure.group(1)),
        "collections": [{"name": default_id.group(1), "rule": "no secure feature"},
                        {"name": secure_id.group(1), "rule": "a secure feature"}],
    }


def idb_key(value: str) -> List[int]:
    """The order IndexedDB sorts a string key in: by UTF-16 code unit."""
    raw = value.encode("utf-16-le")
    return [raw[i] | raw[i + 1] << 8 for i in range(0, len(raw), 2)]


def collection_reason(recipe: Dict[str, Any], rule: str, secure_feature_ids: Iterable[str]) -> str:
    """"" when the collection takes the recipe (getRecipesFromCollection :849-877), else why not."""
    secure = set(secure_feature_ids)
    present = [f for f in recipe.get("featureIds") or [] if f in secure]
    if rule == "a secure feature":
        return "" if present else "the secure collection takes only recipes with a secure feature"
    return "" if not present else f"the feature {present[0]} is accepted only from the secure collection"


def loader_order(collections: List[Tuple[str, List[Dict[str, Any]]]], loader: Dict[str, Any]
                 ) -> Tuple[List[Tuple[str, Dict[str, Any]]], List[Tuple[str, str, str]]]:
    """((collection, recipe) in the order `checkRecipe` is called, [(slug, collection, why not) for the ones it is not called
    for]). `collections` are (name, recipes) in the order the loader reads them; the recipes of each in any order."""
    if [n for n, _ in collections] != [c["name"] for c in loader["collections"]]:
        raise SystemExit(f"the collections are not {[c['name'] for c in loader['collections']]}, in that order")
    rules = {c["name"]: c["rule"] for c in loader["collections"]}
    taken: List[Tuple[str, Dict[str, Any]]] = []
    dropped: List[Tuple[str, str, str]] = []
    for name, recipes in collections:
        for recipe in sorted(recipes, key=lambda r: idb_key(r["id"])):
            why = collection_reason(recipe, rules[name], loader["secure_feature_ids"])
            if why:
                dropped.append((recipe["slug"], name, why))
            else:
                taken.append((name, recipe))
    by_slug: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    for name, recipe in taken:  # a Map: the first place, the last value
        if recipe["slug"] in by_slug:
            dropped.append((by_slug[recipe["slug"]][1]["slug"], by_slug[recipe["slug"]][0],
                            f"a recipe of the same slug in {name} replaces it"))
        by_slug[recipe["slug"]] = (name, recipe)
    remaining = []
    for name, recipe in by_slug.values():
        if recipe.get("appId") != APP_ID:
            dropped.append((recipe["slug"], name, f"appId is {recipe.get('appId')!r}, not {APP_ID}"))
        else:
            remaining.append((name, recipe))

    def published(item: Tuple[str, Dict[str, Any]]) -> float:
        value = item[1].get("publishedDate")
        if value is None:
            return 0.0
        m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{1,3})\d*)?Z", value) if isinstance(value, str) else None
        if not m:
            raise SystemExit(f"{item[1]['slug']}: publishedDate {value!r} is not an ISO text in UTC: the order is not decided")
        y, mo, d, h, mi, sec, frac = m.groups()
        return calendar.timegm((int(y), int(mo), int(d), int(h), int(mi), int(sec), 0, 0, 0)) * 1000 + int((frac or "0").ljust(3, "0"))

    remaining.sort(key=published)  # Array.prototype.sort is stable
    return remaining, dropped


def reason_for_nobody(recipe: Dict[str, Any], manifest: Dict[str, Any]) -> str:
    """"" when the recipe can enroll some user, else the reason it enrolls nobody, whatever the user and the environment
    are (the first that holds, in the order Firefox checks them). `manifest` is the feature manifest of the Firefox."""
    if recipe.get("isFirefoxLabsOptIn"):
        # onRecipe (ExperimentManager.sys.mjs:431-445): registered as an opt-in the user may accept, never enrolled; with
        # labs disabled the status is DISABLED and nothing is enrolled either (RemoteSettingsExperimentLoader.sys.mjs:1203-1211)
        return "Firefox Labs opt-in: registered as an opt-in, never enrolled by the loader"
    feature_ids = list(recipe.get("featureIds") or [])
    unsupported = [f for f in feature_ids if f in manifest and APP_ID not in (manifest[f].get("applications") or [APP_ID])]
    if unsupported:
        return f"feature not supported by {APP_ID}: {unsupported[0]} (checkRecipe :1213-1229)"
    if recipe.get("isEnrollmentPaused"):
        return "enrollment is paused (checkRecipe :1231-1234)"
    bucket = recipe.get("bucketConfig")
    if not isinstance(bucket, dict):
        return "no bucketConfig (isInBucketAllocation :596-600)"
    if bucket.get("randomizationUnit") not in ("normandy_id", "group_id"):
        return f"randomizationUnit {bucket.get('randomizationUnit')!r} gives no id (getUserId :460-478)"
    if not all(isinstance(bucket.get(k), (int, float)) and not isinstance(bucket.get(k), bool) for k in ("count", "total")) or bucket["total"] <= 0 or bucket["count"] <= 0:
        return f"the bucket holds no user: count {bucket.get('count')!r} of {bucket.get('total')!r} (Sampling.bucketSample)"
    missing = [f for f in feature_ids if f not in manifest]
    if missing:
        return f"feature not in Firefox: {missing[0]} (canEnroll DOES_NOT_EXIST, ExperimentManager.sys.mjs:636-643)"
    if not recipe.get("branches"):
        return "no branch to enroll in"
    return ""


# --------------------------------------------------------------------------- third-party add-on ids


_STRING_LITERAL = re.compile(r"""'(?:(?:\\')?[^'])*'|"(?:(?:\\")?[^"])*\"""")


def hide_addon_ids(text: str) -> Tuple[str, List[str]]:
    """The text with every string literal that contains `@` (the id of an add-on of somebody else) replaced by
    `<addon-id:` + the first 16 hexadecimal digits of the sha256 of the literal's characters + `>`, in the same quotes;
    and the literals' hashes, in order. The same literal gives the same token, so the text is evaluated the same."""
    import hashlib

    found: List[str] = []

    def one(m: "re.Match[str]") -> str:
        literal = m.group(0)
        body = literal[1:-1]
        if "@" not in body:
            return literal
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
        found.append(digest)
        return f"{literal[0]}<addon-id:{digest}>{literal[0]}"

    return _STRING_LITERAL.sub(one, text), found

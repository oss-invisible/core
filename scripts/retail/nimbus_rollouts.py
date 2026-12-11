"""Which Nimbus rollouts every Windows release user of one Firefox version is enrolled in.

Input: the records of a Remote Settings `nimbus-desktop-experiments` changeset (the pinned file under
captures/nimbus/). Output: the recipes that enroll EVERY such user, and, for every other record, the one
reason it is not among them: nothing is left out without a reason.

A recipe is selected only when all of these hold; the first that fails is its reason (the order is fixed):

  * it is a rollout (not an experiment) of the app `firefox_desktop`;
  * its `channel` field is empty (the channel is then stated in the targeting) or `release`;
  * its bucket gives 100% (count equals total);
  * it is not paused, is not an opt-in of Firefox Labs, has no end date, no locale list;
  * it has exactly one branch (a rollout has one);
  * its targeting is TRUE for every Windows user of the release channel of that version
    (nimbus_targeting.decide): a targeting that is false says which part, one that cannot be decided
    ("targeting form not known") says which part, and is left out. Being unsure is exclusion;
  * every feature it sets is in the feature manifest of that Firefox ("feature not in Firefox <version>: <id>"):
    Firefox refuses a recipe with a feature it does not have (ExperimentManager.canEnroll, DOES_NOT_EXIST).

Two selected rollouts that share a feature whose manifest entry does not allow co-enrollment are not both enrolled
by Firefox (the second is refused, ENROLLED_IN_FEATURE) and which one comes first depends on the order Remote Settings
delivers them: the selection refuses to go on instead of choosing (`CoenrollmentRefused`).
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import nimbus_targeting as nt

APP_NAME = "firefox_desktop"
CHANNEL = "release"


class CoenrollmentRefused(SystemExit):
    """Two selected rollouts set one feature that does not allow co-enrollment: no order is guessed."""


def _reason(recipe: Dict[str, Any], version: str, manifest: Dict[str, Any]) -> str:
    """"" when the recipe enrolls every Windows release user of `version`, otherwise why not.
    `manifest` is the feature manifest of that Firefox (feature id -> its entry)."""
    if recipe.get("deleted"):
        return "deleted"
    if recipe.get("isRollout") is not True:
        return "not a rollout"
    if recipe.get("appName") != APP_NAME:
        return f"app is {recipe.get('appName')!r}, not {APP_NAME}"
    channel = recipe.get("channel")
    if channel not in ("", None, CHANNEL):
        return f"channel is {channel!r}, not {CHANNEL}"
    bucket = recipe.get("bucketConfig")
    if not isinstance(bucket, dict) or "count" not in bucket or "total" not in bucket:
        return "no bucket configuration"
    if bucket["count"] != bucket["total"]:
        return f"bucket is {bucket['count']} of {bucket['total']}, not 100%"
    if recipe.get("isEnrollmentPaused") is not False:
        return "paused"
    if recipe.get("isFirefoxLabsOptIn"):
        return "Firefox Labs opt-in"
    if recipe.get("endDate") or recipe.get("enrollmentEndDate"):
        return "has an end date"
    if recipe.get("locales"):
        return "locales are restricted"
    if len(recipe.get("branches") or []) != 1:
        return f"has {len(recipe.get('branches') or [])} branches, not one"
    decided, part = nt.decide(recipe.get("targeting"), version)
    if decided is None:
        return f"targeting form not known: {part}"
    if decided is False:
        return f"targeting is false for a {CHANNEL} user on Windows: {part}"
    branch = recipe["branches"][0]
    for feature_id in list(recipe.get("featureIds") or []) + [f["featureId"] for f in branch["features"]]:
        if feature_id not in manifest:
            return f"feature not in Firefox {version}: {feature_id}"
    return ""


def select(records: List[Dict[str, Any]], version: str,
           manifest: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """(selected, excluded), both ordered by slug. `manifest` is the feature manifest of Firefox `version`."""
    selected: List[Dict[str, Any]] = []
    excluded: List[Dict[str, str]] = []
    for recipe in records:
        slug = recipe.get("slug") or recipe.get("id")
        why = _reason(recipe, version, manifest)
        if why:
            excluded.append({"slug": slug, "reason": why})
            continue
        branch = recipe["branches"][0]
        selected.append({
            "slug": slug,
            "branch": {"slug": branch["slug"],
                       "features": [{"featureId": f["featureId"], "value": f["value"]} for f in branch["features"]]},
            "feature_ids": [f["featureId"] for f in branch["features"]],
            "recipe": recipe,
        })
    selected.sort(key=lambda r: r["slug"])
    excluded.sort(key=lambda r: r["slug"])
    by_feature: Dict[str, List[str]] = {}
    for rollout in selected:
        for feature_id in dict.fromkeys(rollout["feature_ids"]):
            by_feature.setdefault(feature_id, []).append(rollout["slug"])
    for feature_id, slugs in sorted(by_feature.items()):
        if len(slugs) > 1 and manifest[feature_id].get("allowCoenrollment") is not True:
            raise CoenrollmentRefused(
                f"{feature_id} does not allow co-enrollment and {len(slugs)} selected rollouts set it ({', '.join(slugs)}): "
                f"Firefox enrolls the first it is given and refuses the others, and the order is not ours to guess")
    return selected, excluded

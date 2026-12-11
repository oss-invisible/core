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
    ("targeting form not known") says which part, and is left out. Being unsure is exclusion.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import nimbus_targeting as nt

APP_NAME = "firefox_desktop"
CHANNEL = "release"


def _reason(recipe: Dict[str, Any], version: str) -> str:
    """"" when the recipe enrolls every Windows release user of `version`, otherwise why not."""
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
    return ""


def select(records: List[Dict[str, Any]], version: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """(selected, excluded), both ordered by slug."""
    selected: List[Dict[str, Any]] = []
    excluded: List[Dict[str, str]] = []
    for recipe in records:
        slug = recipe.get("slug") or recipe.get("id")
        why = _reason(recipe, version)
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
    return selected, excluded

"""Which Nimbus rollouts a user of one Firefox version is enrolled in.

Two questions are answered here, by one entry point (`select`):

  * with an `environment` (the dict build_nimbus_environment.py writes from a measured run): which 100% rollouts does
    Firefox enroll THAT user in? The answer is Nimbus's own formula (`select_enrolled`, below): the recipes of the two
    collections in the order the loader checks them (nimbus_loader), each evaluated with the targeting language and the
    context of Firefox (nimbus_jexl, nimbus_context) against the environment AND the enrollments the recipes before it made,
    then the bucket, the branch and the feature conflicts as ExperimentManager has them. A thing the environment does not
    give is Unknown, the recipe stays out and says which;
  * without one: the question the generator of data/retail/nimbus_rollouts.json asks, "which rollouts enroll EVERY Windows
    release user of the version, whoever the user is" (`select_for_everyone`, the rules that follow, which are what the
    generator checks its extract against).

Which Nimbus rollouts every Windows release user of one Firefox version is enrolled in (the second question).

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

import json
from typing import Any, Callable, Dict, List, Optional, Tuple

import nimbus_context as nc
import nimbus_firefox as ff
import nimbus_jexl as jx
import nimbus_loader as nl
import nimbus_prefs as prefs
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


def select(records: List[Dict[str, Any]], version: str, manifest: Dict[str, Any],
           environment: Optional[Dict[str, Any]] = None, pref_defaults: Optional[Callable[[str], Any]] = None
           ) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """(selected, excluded). `manifest` is the feature manifest of Firefox `version`.

    With an `environment`, the rollouts Firefox enrolls that user in, from `records` in the order the loader checks them
    (select_enrolled); `pref_defaults(name)` is the default of a pref (it raises LookupError when it is not decided), by
    default read from the pinned source of `version`. Without one, the rollouts that enroll every Windows release user,
    both ordered by slug (select_for_everyone)."""
    if environment is None:
        return select_for_everyone(records, version, manifest)
    result = select_enrolled(records, version, manifest, environment, pref_defaults)
    return result.selected, result.excluded


def select_for_everyone(records: List[Dict[str, Any]], version: str,
                        manifest: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]]]:
    """(selected, excluded), both ordered by slug: the rollouts that enroll EVERY Windows release user of `version`."""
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


# --------------------------------------------------------------------------- the formula of Nimbus


#: What Firefox checks and this module does not: the recipe is checked against the NimbusExperiment schema
#: (checkRecipe :1166-1184) and the value of a feature that names a schema of its own (`schema.uri` in the manifest) against
#: that file (_validateBranches :1411-1431). Both are properties of the recipe, the same for every user; Experimenter validates
#: against them before it publishes, and the retail run is the check that this holds for the recipes selected.
NOT_EVALUATED = ("the recipe against the NimbusExperiment schema", "feature values against the schema a feature names itself")


def l10n_missing(values: Any, table: Dict[str, Any], out: List[str]) -> None:
    """ids of the `$l10n` entries of `values` that `table` lacks (ExperimentAPI._substituteLocalizations, :1118-1167)."""
    if not isinstance(values, (dict, list)):
        return
    if isinstance(values, list):
        for v in values:
            l10n_missing(v, table, out)
        return
    for key, value in values.items():
        if key == "$l10n" and isinstance(value, dict) and value.get("id"):
            if value["id"] not in table:
                out.append(value["id"])
                break
            return
        l10n_missing(value, table, out)


class Enrollment:
    """One enrollment of the loop: what the store would hold. `sure`: every user of the environment has it; otherwise only
    some users do (a bucket that is not whole, a branch chosen by the user's id, a targeting or a conflict not decided)."""

    def __init__(self, recipe: Dict[str, Any], sure: bool, branch: Optional[str]):
        self.recipe, self.sure, self.branch = recipe, sure, branch
        self.slug = recipe["slug"]
        self.is_rollout = bool(recipe.get("isRollout"))
        self.feature_ids = list(recipe.get("featureIds") or [])


class State:
    """The enrollment store while the loop runs: what `createTargetingContext` reads (ExperimentManager.sys.mjs:262-309),
    in the order the enrollments were made (`Object.values` of the store's data, ExperimentStore.sys.mjs:305-314)."""

    def __init__(self) -> None:
        self.enrollments: List[Enrollment] = []

    def read(self, name: str) -> Any:
        sure = [e for e in self.enrollments if e.sure]
        maybe = [e for e in self.enrollments if not e.sure]
        if name in ("previousExperiments", "previousRollouts"):
            return []  # a profile with no enrollment that ended
        pick = {"activeExperiments": lambda e: not e.is_rollout, "activeRollouts": lambda e: e.is_rollout,
                "enrollments": lambda e: True}
        if name in pick:
            return jx.UncertainList([e.slug for e in sure if pick[name](e)], [e.slug for e in maybe if pick[name](e)], name)
        if name == "enrollmentsMap":
            values = {e.slug: (e.branch if e.branch is not None else jx.Unknown(f"the branch of {e.slug} is chosen by the user's id"))
                      for e in sure}
            return jx.UncertainDict(values, {e.slug: None for e in maybe}, name)
        raise KeyError(name)

    def holder(self, feature_id: str, rollout: bool) -> Tuple[List[str], List[str]]:
        """(slugs sure, slugs maybe) of the enrollments of the same kind that hold the feature (getRolloutForFeature /
        getExperimentForFeature, ExperimentStore.sys.mjs:273-285, :364-369)."""
        hold = [e for e in self.enrollments if e.is_rollout == rollout and feature_id in e.feature_ids]
        return [e.slug for e in hold if e.sure], [e.slug for e in hold if not e.sure]


class Result:
    def __init__(self, selected, excluded, state, reads):
        self.selected, self.excluded, self.state, self.reads = selected, excluded, state, reads


def _pref_writes(recipe: Dict[str, Any], manifest: Dict[str, Any], branch: Optional[Dict[str, Any]]) -> List[Tuple[str, str, Any]]:
    """(pref, branch, value) the enrollment writes when it is made: the variables with a `setPref` of the manifest
    (ExperimentManager._getPrefsForBranch, :1533-1610) and the prefs of the `prefFlips` feature (PrefFlipsFeature.sys.mjs)."""
    out: List[Tuple[str, str, Any]] = []
    if branch is None:
        return [(p, b, jx.Unknown("the branch is chosen by the user")) for p, b, _ in _pref_names(recipe, manifest)]
    for feature in branch.get("features") or []:
        entry = manifest.get(feature["featureId"]) or {}
        if feature["featureId"] == "prefFlips":
            for name, flip in ((feature.get("value") or {}).get("prefs") or {}).items():
                out.append((name, flip.get("branch", "user"), flip.get("value")))
            continue
        for variable, value in (feature.get("value") or {}).items():
            set_pref = ((entry.get("variables") or {}).get(variable) or {}).get("setPref")
            if set_pref:
                kind = ((entry.get("variables") or {}).get(variable) or {}).get("type")
                out.append((set_pref["pref"], set_pref["branch"],
                            json.dumps(value, separators=(",", ":")) if kind == "json" else value))
    return out


def _pref_names(recipe: Dict[str, Any], manifest: Dict[str, Any]) -> List[Tuple[str, str, Any]]:
    out = []
    for branch in recipe.get("branches") or []:
        for feature in branch.get("features") or []:
            entry = manifest.get(feature["featureId"]) or {}
            if feature["featureId"] == "prefFlips":
                out += [(n, f.get("branch", "user"), None) for n, f in ((feature.get("value") or {}).get("prefs") or {}).items()]
            for variable in feature.get("value") or {}:
                set_pref = ((entry.get("variables") or {}).get(variable) or {}).get("setPref")
                if set_pref:
                    out.append((set_pref["pref"], set_pref["branch"], None))
    return out


def _variables_schema_reason(manifest_entry: Dict[str, Any], feature_id: str, value: Any) -> str:
    """"" when `value` validates against the schema Firefox builds from the manifest's variables
    (RemoteSettingsExperimentLoader._generateVariablesOnlySchema, :1493-1530), else why not. A feature with a schema of its own
    (`schema.uri`) is validated against that file by Firefox; the file is not read here (NOT_EVALUATED) and the value passes."""
    if (manifest_entry.get("schema") or {}).get("uri"):
        return ""  # Firefox validates against that file (a chrome:// or resource:// URL); it is not read here, see NOT_EVALUATED
    if not isinstance(value, dict):
        return f"the value of {feature_id} is not an object"
    for name, definition in (manifest_entry.get("variables") or {}).items():
        if name not in value:
            continue
        kind, v = definition.get("type"), value[name]
        if kind == "boolean" and not isinstance(v, bool):
            return f"{feature_id}.{name} is not a boolean"
        if kind == "string" and not isinstance(v, str):
            return f"{feature_id}.{name} is not a string"
        if kind == "int" and (isinstance(v, bool) or not isinstance(v, int)):
            return f"{feature_id}.{name} is not an integer"
        if kind == "string" and definition.get("enum") and v not in definition["enum"]:
            return f"{feature_id}.{name} is not one of {definition['enum']}"
    return ""


def _pref_default_reader(version: str) -> Callable[[str], Any]:
    """The default of a pref in a release Firefox on Windows, from the pinned source of `version` (nimbus_prefs)."""
    src = ff.Source(version)

    known: Dict[str, Any] = {}

    def read(name: str) -> Any:
        if name not in known:
            try:
                known[name] = prefs.default_value(name, src.text[ff.STATIC_PREFS], src.text[ff.ALL_JS], src.text[ff.FIREFOX_JS])
            except prefs.Undecidable as exc:
                known[name] = LookupError(str(exc))
        if isinstance(known[name], LookupError):
            raise known[name]
        return known[name]

    return read


def _explain_false(tree: Any, ev: "jx.Evaluator") -> str:
    """The part of a targeting tree that made it false: for `&&`/`||`, which is `(a && b) && c` (both of one precedence, left
    to right, mozjexl:99), the first operand that is falsy, looking inside it in turn."""
    if tree[0] == "bin" and tree[1] == "&&":
        left = ev.evaluate(tree[2])
        if jx.truthy(left) is False:
            return _explain_false(tree[2], ev)
        return _explain_false(tree[3], ev)
    if tree[0] == "bin" and tree[1] == "||":
        return jx.unparse(tree)
    return jx.unparse(tree)


def _check_targeting(recipe: Dict[str, Any], env: nc.Environment) -> Tuple[str, str]:
    """("yes" | "no" | "maybe", reason): checkTargeting (RemoteSettingsExperimentLoader.sys.mjs:1259-1280)."""
    text = recipe.get("targeting")
    if not text:
        return "yes", ""
    env.recipe = recipe
    env.reads.clear()
    try:
        tree = jx.parse(text)
        if tree is None:
            return "no", "the targeting text is empty after mozjexl reads it: null is false"
        ev = jx.Evaluator(env.lookup, nc.transforms(env))
        value = ev.evaluate(tree)
    except jx.ParseError as exc:
        return "no", f"mozjexl does not read the targeting: {exc}"
    except jx.JexlError as exc:
        return "no", f"the evaluation of the targeting throws, and a throw does not match: {exc}"
    t = jx.truthy(value)
    if t is True:
        return "yes", ""
    if t is False:
        try:
            part = _explain_false(tree, ev)
        except jx.JexlError:
            part = jx.unparse(tree)
        return "no", f"targeting is false: {part}"
    return "maybe", f"targeting is not decided: {value.reason}"


def select_enrolled(records: List[Dict[str, Any]], version: str, manifest: Dict[str, Any], environment: Dict[str, Any],
                    pref_defaults: Optional[Callable[[str], Any]] = None) -> Result:
    """The rollouts Firefox enrolls the user of `environment` in. `records` are the recipes in the order the loader checks
    them (nimbus_loader.loader_order); `manifest` is the feature manifest of Firefox `version`.

    For each recipe, as RemoteSettingsExperimentLoader.checkRecipe (:1161-1285) and ExperimentManager.onRecipe/enroll/canEnroll
    (:413, :622-680, :685-760) do: the delivery kind is enabled, the targeting matches (against the environment and the
    enrollments so far), localizations, the validation of the branches, the bucket, the branch, the features free. A recipe is
      * enrolled for sure: every check passes for every user of the environment;
      * enrolled for some users only: a check depends on the user (a bucket that is not whole, a targeting the environment
        does not decide, a feature held by a recipe that holds it for some users only): it is NOT selected, it is remembered
        as possibly enrolled, and the recipes after it that read the enrollments get Unknown for what depends on it;
      * not enrolled.
    Only the rollouts enrolled for sure are selected."""
    env = nc.Environment(environment, pref_defaults or _pref_default_reader(version))
    state = State()
    env.state = state
    selected: List[Dict[str, Any]] = []
    excluded: List[Dict[str, str]] = []
    seen_reads: Dict[str, set] = {}

    def refuse(recipe, reason):
        excluded.append({"slug": recipe["slug"], "reason": reason})

    for recipe in records:
        slug = recipe["slug"]
        why = nl.reason_for_nobody(recipe, manifest)
        if why:
            refuse(recipe, why)
            continue
        maybe: List[str] = []

        # 1. is this kind of recipe enabled (ExperimentAPI.sys.mjs:497-520: prefs of the environment, and the policy
        #    `NimbusRollouts` or `Shield`, which an environment with no enterprise policy allows)
        gates = ["nimbus.rollouts.enabled"] if recipe.get("isRollout") else ["app.shield.optoutstudies.enabled",
                                                                           "datareporting.healthreport.uploadEnabled"]
        disabled = ""
        for gate in gates:
            enabled = env.pref_value(gate)
            if isinstance(enabled, jx.Unknown):
                maybe.append(enabled.reason)
            elif enabled is not True:
                disabled = gate
        if disabled:
            refuse(recipe, f"{disabled} is not true: this kind of recipe is disabled (checkRecipe :1203-1211)")
            continue
        policies = env._attribute("hasActiveEnterprisePolicies")
        if isinstance(policies, jx.Unknown) or policies is not False:
            maybe.append("an enterprise policy may forbid this kind of recipe")

        # 2. targeting
        verdict, reason = _check_targeting(recipe, env)
        seen_reads[slug] = set(env.reads)
        if verdict == "no":
            refuse(recipe, reason)
            continue
        if verdict == "maybe":
            maybe.append(reason)

        # 3. localizations (checkRecipe :1252-1267)
        localizations = recipe.get("localizations")
        if isinstance(localizations, dict):
            locale = env._attribute("locale")
            if isinstance(locale, jx.Unknown):
                maybe.append(locale.reason)
            elif not isinstance(localizations.get(locale), dict):
                refuse(recipe, f"localized and missing the locale {locale} (checkRecipe :1252-1267)")
                continue
            else:
                missing: List[str] = []
                for branch in recipe.get("branches") or []:
                    for feature in branch.get("features") or [branch.get("feature")]:
                        l10n_missing(feature.get("value"), localizations[locale], missing)
                if missing:
                    refuse(recipe, f"l10n entries missing for {locale}: {missing[0]} (checkRecipe :1281-1292)")
                    continue

        # 4. validation of the branches (checkRecipe :1269-1273, _validateBranches :1379-1470)
        validation = env.pref_value("nimbus.validation.enabled")
        validate_schema = (validation is True) and not recipe.get("featureValidationOptOut")
        if isinstance(validation, jx.Unknown):
            maybe.append(validation.reason)
        bad = ""
        if validate_schema or isinstance(localizations, dict):
            for branch in recipe.get("branches") or []:
                for feature in branch.get("features") or [branch.get("feature")]:
                    entry = manifest.get(feature["featureId"])
                    if entry is None:
                        bad = f"unknown feature {feature['featureId']} in a branch (_validateBranches)"
                    elif validate_schema:
                        problem = _variables_schema_reason(entry, feature["featureId"], feature.get("value"))
                        if problem.startswith("?"):
                            maybe.append(problem[1:])
                        elif problem:
                            bad = problem
        if bad:
            refuse(recipe, f"the branches do not validate: {bad}")
            continue

        # 5. bucket (isInBucketAllocation :596-613): the user's own id decides, and the environment has it
        bucket = recipe["bucketConfig"]
        uid = env.randomization_id(bucket["randomizationUnit"])
        if isinstance(uid, jx.Unknown):
            maybe.append(uid.reason)
        elif not nc.bucket_sample([uid, bucket.get("namespace")], bucket["start"], bucket["count"], bucket["total"]):
            refuse(recipe, f"the user is not in the bucket: {bucket['count']} of {bucket['total']} from {bucket['start']} "
                           f"(Sampling.bucketSample)")
            continue

        # 6. branch (enroll :727-733, chooseBranch :1457-1470): by the user's id
        branches = recipe.get("branches") or []
        branch = None
        if not isinstance(uid, jx.Unknown):
            branch = nc.choose_branch(slug, branches, uid)
        branch_slug = branch["slug"] if branch else None

        # 7. the features are free (canEnroll :622-680)
        conflict = []
        for feature_id in recipe.get("featureIds") or []:
            if manifest[feature_id].get("allowCoenrollment") is True:
                continue
            held_sure, held_maybe = state.holder(feature_id, bool(recipe.get("isRollout")))
            if held_sure:
                conflict.append(f"{feature_id} is held by {held_sure[0]}")
            elif held_maybe:
                maybe.append(f"{feature_id} is held by {held_maybe[0]} for some users")
        if conflict:
            refuse(recipe, f"the feature is already held: {conflict[0]} (canEnroll ENROLLED_IN_FEATURE)")
            continue

        sure = not maybe
        enrollment = Enrollment(recipe, sure, branch_slug)
        state.enrollments.append(enrollment)
        for pref, pref_branch, value in _pref_writes(recipe, manifest, branch):
            if sure and not isinstance(value, jx.Unknown):
                env.pref_sure[pref] = (pref_branch, value)
            else:
                env.pref_maybe[pref] = pref_branch
        if sure and recipe.get("isRollout") and bucket["count"] < bucket["total"]:
            refuse(recipe, f"enrolled, but the bucket is {bucket['count']} of {bucket['total']}, not 100%: not part of this step")
        elif sure and recipe.get("isRollout"):
            selected.append({
                "slug": slug,
                "branch": {"slug": branch["slug"],
                           "features": [{"featureId": f["featureId"], "value": f["value"]} for f in branch["features"]]},
                "feature_ids": [f["featureId"] for f in branch["features"]],
                "recipe": recipe,
            })
        elif sure:
            refuse(recipe, "an experiment, not a rollout: enrolled for every user of the environment, not selected")
        else:
            refuse(recipe, "enrolled for some users only: " + "; ".join(dict.fromkeys(maybe)))
    excluded.sort(key=lambda r: r["slug"])
    return Result(selected, excluded, state, seen_reads)

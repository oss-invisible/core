"""What a recipe's targeting reads, and the transforms it can call, as Firefox 159 gives them.

`RemoteSettingsExperimentLoader.evaluateJexl` (RemoteSettingsExperimentLoader.sys.mjs:1287-1320) evaluates the text with

    TargetingContext(combineContexts({experiment: recipe, source: slug},
                                     manager.createTargetingContext(),
                                     ASRouterTargeting.Environment)).evalWithDefault(text)

and a `TargetingContext` answers `locale`, `localeLanguageCode`, `region`, `userId`, `version`, `channel`, `platform`
and `os` from its own `TargetingEnvironment` (toolkit/components/messaging-system/targeting/Targeting.sys.mjs:29-60,
:73-81) before it looks at the combined contexts. `combineContexts` (Targeting.sys.mjs:166-181) answers a name from the
first of its contexts that has it, and `null` for a name none has. The three contexts, then, in the order they answer:

  1. {experiment, source}
  2. the manager's (ExperimentManager.sys.mjs:245-310): `isFirstStartup`, `isNonStubFirstRun`, `currentDate`,
     `activeExperiments`, `activeRollouts`, `previousExperiments`, `previousRollouts`, `enrollments`, `enrollmentsMap`
     (the names are read from the pinned source by build_nimbus_environment.py); the lists and the map are read from the
     store when the recipe is evaluated, so a recipe sees the enrollments the recipes before it made;
  3. `ASRouterTargeting.Environment` (browser/components/asrouter/modules/ASRouterTargeting.sys.mjs:777, the getters).

The environment a user is in is an object (`Environment` below), given whole; a name that Firefox defines (in one of those
contexts) and the environment does not give is `Unknown`, and a name Firefox does not define at all is `null`, as in
Firefox. Nothing is a default of this module.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Set

import nimbus_jexl as jx
from nimbus_jexl import UNDEFINED, JSDate, JexlError, Unknown



# --------------------------------------------------------------------------- versions (Services.vc.compare)


def _parse_part(part: str):
    """One dotted part of a Mozilla version as (numA, strB, numC, extraD), as nsVersionComparator reads it."""
    if part == "*":
        return (2 ** 31 - 1, "", 0, "")
    m = re.match(r"([+-]?\d+)?(.*)$", part, re.S)
    num_a = int(m.group(1)) if m.group(1) else 0
    rest = m.group(2)
    if rest.startswith("+"):  # "1+" is "2pre"
        return (num_a + 1, "pre", 0, "")
    if not rest:
        return (num_a, "", 0, "")
    cut = next((i for i, c in enumerate(rest) if c.isdigit() or (c in "+-" and rest[i + 1:i + 2].isdigit())), None)
    if cut is None:
        return (num_a, rest, 0, "")
    m = re.match(r"[+-]?\d+", rest[cut:])
    return (num_a, rest[:cut], int(m.group()), rest[cut + m.end():])


def _cmp_text(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:  # a part with no text is later than one with text: 1.0 > 1.0pre
        return 1
    if not b:
        return -1
    return -1 if a < b else 1


def version_compare(a: str, b: str) -> int:
    pa, pb = a.split("."), b.split(".")
    for i in range(max(len(pa), len(pb))):
        x = _parse_part(pa[i]) if i < len(pa) else (0, "", 0, "")
        y = _parse_part(pb[i]) if i < len(pb) else (0, "", 0, "")
        for r in ((x[0] > y[0]) - (x[0] < y[0]), _cmp_text(x[1], y[1]), (x[2] > y[2]) - (x[2] < y[2]), _cmp_text(x[3], y[3])):
            if r:
                return r
    return 0


# --------------------------------------------------------------------------- dates


_ISO = re.compile(r"^(\d{4})(?:-(\d\d)(?:-(\d\d))?)?(?:T(\d\d):(\d\d)(?::(\d\d)(?:\.(\d{1,9}))?)?(Z|[+-]\d\d:\d\d)?)?$")


def parse_date(value: Any) -> Any:
    """`new Date(value)`: a Date, a number of milliseconds, or an ISO 8601 text with a zone (or a date alone, which is UTC).
    A text with a time and no zone is local time of the machine, which this module is not given: Unknown."""
    import calendar
    import math

    if isinstance(value, JSDate):
        return JSDate(value.ms)
    if jx.is_number(value):
        return JSDate(float(value) if not (isinstance(value, float) and math.isnan(value)) else jx.NAN)
    if isinstance(value, str):
        m = _ISO.match(value.strip())
        if not m:
            return Unknown(f"the date text {value!r} is not an ISO 8601 text")
        year, month, day, hh, mm, ss, frac, zone = m.groups()
        if hh is not None and zone is None:
            return Unknown(f"the date text {value!r} has a time and no zone: local time")
        ms = calendar.timegm((int(year), int(month or 1), int(day or 1), int(hh or 0), int(mm or 0), int(ss or 0), 0, 0, 0)) * 1000
        ms += int((frac or "0").ljust(3, "0")[:3])
        if zone and zone != "Z":
            sign = 1 if zone[0] == "+" else -1
            ms -= sign * (int(zone[1:3]) * 60 + int(zone[4:6])) * 60000
        return JSDate(ms)
    if value is None:
        return JSDate(0)
    return Unknown(f"a date made from {value!r} is not read")


# --------------------------------------------------------------------------- the environment of a user


class Environment:
    """The environment a user is in, from the dict a script wrote from a measurement of that user (see
    build_nimbus_environment.py for the keys), and the default of a pref when none is user-set.

    `defaults(name)` returns the default-branch value of a pref or raises `LookupError(reason)` when it is not decided.
    """

    def __init__(self, data: Dict[str, Any], defaults: Callable[[str], Any]):
        self.data = data
        self.defaults = defaults
        self.attributes: Dict[str, Any] = data["attributes"]
        names = data["defined_attributes"]  # the names of the three contexts, read from the pinned source (build_nimbus_environment)
        self.targeting_names: Set[str] = set(names["targeting_environment"])
        self.manager_names: Set[str] = set(names["manager"])
        self.defined: Set[str] = set(names["environment"]) | self.targeting_names | self.manager_names
        self.user_prefs: Dict[str, Any] = dict(data["user_prefs"])
        self.reads: Set[str] = set()
        self.now = parse_date(data["now"])
        # what the enrollments made so far changed in the prefs: name -> (branch, value); `maybe`: name -> branch
        self.pref_sure: Dict[str, Any] = {}
        self.pref_maybe: Dict[str, str] = {}
        self.state: Optional[Any] = None  # the enrollments (nimbus_rollouts.State), set by the loop

    # ---- prefs (FilterExpressions.sys.mjs:12-27, :40-46)

    def _pref(self, name: str):
        """(user_set, value) of a pref now, or Unknown."""
        if name in self.pref_maybe:
            return Unknown(f"the pref {name} is set by a recipe the user may or may not be enrolled in")
        if name in self.pref_sure:
            branch, value = self.pref_sure[name]
            if branch == "user":
                return True, value
            if name in self.user_prefs:
                return True, self.user_prefs[name]
            return False, value
        if name in self.user_prefs:
            return True, self.user_prefs[name]
        try:
            return False, self.defaults(name)
        except LookupError as exc:
            return Unknown(f"the default of the pref {name} is not decided: {exc}")

    def pref_value(self, name: Any, default: Any = UNDEFINED) -> Any:
        if not isinstance(name, str):
            return Unknown(f"preferenceValue of {name!r}")
        got = self._pref(name)
        return got if isinstance(got, Unknown) else got[1]

    def pref_is_user_set(self, name: Any) -> Any:
        if not isinstance(name, str):
            return Unknown(f"preferenceIsUserSet of {name!r}")
        if name in self.pref_maybe:
            return Unknown(f"the pref {name} is set by a recipe the user may or may not be enrolled in")
        if name in self.pref_sure:
            return self.pref_sure[name][0] == "user" or name in self.user_prefs
        return name in self.user_prefs

    def randomization_id(self, unit: str) -> Any:
        """getUserId (ExperimentManager.sys.mjs:460-478): the normandy id (`userId`, the pref app.normandy.user_id) or the
        id of the profile group (`profileGroupId`, ClientID.getProfileGroupID)."""
        name = {"normandy_id": "userId", "group_id": "profileGroupId"}[unit]
        value = self._attribute(name)
        return value if (isinstance(value, Unknown) or value) else Unknown(f"{name} is empty")

    # ---- names

    def os_object(self) -> Dict[str, Any]:
        facts = dict(self.data["os"])
        # ClientEnvironment.sys.mjs:222-296: the members that this platform gives as null
        facts.setdefault("macVersion", None)
        facts.setdefault("darwinVersion", None)
        return facts

    def lookup(self, name: str) -> Any:
        self.reads.add(name)
        if name in self.targeting_names:
            if name == "version":
                return self.data["version"]
            if name == "channel":
                return self.data["channel"]
            if name == "platform":
                return self.data["platform"]
            if name == "os":
                return self.os_object()
            return self._attribute(name)
        if name == "experiment":
            return self.recipe
        if name == "source":
            return self.recipe.get("slug")
        if name in self.manager_names:
            return self._manager(name)
        return self._attribute(name)

    def _attribute(self, name: str) -> Any:
        if name in self.attributes:
            return self.attributes[name]
        if name in self.defined:
            return Unknown(f"the attribute {name} is defined by Firefox and the environment does not give it")
        return None  # combineContexts: a name no context has is null

    def _manager(self, name: str) -> Any:
        if name == "isFirstStartup":
            return self.data["manager"]["isFirstStartup"]
        if name == "isNonStubFirstRun":
            return self.data["manager"]["isNonStubFirstRun"]
        if name == "currentDate":
            return self.now if not isinstance(self.now, Unknown) else self.now
        return self.state.read(name)


# --------------------------------------------------------------------------- the transforms


def _js_keys(obj: Any) -> Any:
    if isinstance(obj, dict):
        return list(obj)
    if isinstance(obj, list):
        return [str(i) for i in range(len(obj))]
    if isinstance(obj, str) or obj is None or obj is UNDEFINED or isinstance(obj, bool) or jx.is_number(obj):
        return UNDEFINED
    return list() if isinstance(obj, JSDate) else UNDEFINED


def _js_values(obj: Any) -> Any:
    if isinstance(obj, dict):
        return list(obj.values())
    if isinstance(obj, list):
        return list(obj)
    return UNDEFINED


def _js_length(arr: Any) -> Any:
    return len(arr) if isinstance(arr, list) else UNDEFINED


def _map_to_property(arr: Any, prop: Any) -> Any:
    if not isinstance(arr, list):
        return UNDEFINED
    out = []
    for element in arr:
        if element is None or element is UNDEFINED:
            raise JexlError(f"mapToProperty: {element!r} has no member")
        out.append(jx.member(element, prop))
    return out


def _version_compare(a: Any, b: Any) -> Any:
    return version_compare(jx.to_string(a), jx.to_string(b))


# --------------------------------------------------------------------------- sampling (Sampling.sys.mjs:1-140)


def _stringify(value: Any) -> str:
    """JSON.stringify of a decided value."""
    import json

    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def truncated_hash(data: Any) -> str:
    """Sampling.truncatedHash: the first 12 hexadecimal digits of the SHA-256 of the JSON text of `data`."""
    import hashlib

    return hashlib.sha256(_stringify(data).encode("utf-8")).hexdigest()[:12]


def fraction_to_key(frac: float) -> str:
    import math

    if frac < 0 or frac > 1:
        raise JexlError(f"frac must be between 0 and 1 inclusive (got {frac})")
    return format(math.floor(frac * (2 ** 48 - 1)), "x").rjust(12, "0")


def _in_bucket(input_hash: str, lo: float, hi: float, count: float) -> bool:
    return fraction_to_key(lo / count) <= input_hash < fraction_to_key(hi / count)


def bucket_sample(data: Any, start: float, count: float, total: float) -> bool:
    """Sampling.bucketSample."""
    input_hash = truncated_hash(data)
    wrapped = start % total
    end = wrapped + count
    if end > total:
        return _in_bucket(input_hash, 0, end % total, total) or _in_bucket(input_hash, wrapped, total, total)
    return _in_bucket(input_hash, wrapped, end, total)


def ratio_sample(data: Any, ratios: List[float]) -> int:
    """Sampling.ratioSample."""
    if len(ratios) < 1:
        raise JexlError("ratios must be at least 1 element long")
    input_hash = truncated_hash(data)
    total = sum(ratios)
    point = 0
    for k in range(len(ratios) - 1):
        point += ratios[k]
        if input_hash <= fraction_to_key(point / total):
            return k
    return len(ratios) - 1


def choose_branch(slug: str, branches: List[Dict[str, Any]], user_id: str) -> Dict[str, Any]:
    """ExperimentManager.chooseBranch (:1457-1470)."""
    ratios = [b.get("ratio", 1) for b in branches]
    return branches[ratio_sample(f"experimentmanager-{user_id}-{slug}-branch", ratios)]


def _bucket_sample(inp: Any, start: Any, count: Any, total: Any) -> Any:
    if not all(jx.is_number(v) for v in (start, count, total)) or total == 0:
        return Unknown("bucketSample of values that are not numbers")
    return bucket_sample(inp, start, count, total)


def transforms(env: Environment) -> Dict[str, Callable[..., Any]]:
    def not_evaluated(name):
        def unknown(*_args):
            return Unknown(f"the transform {name} is not evaluated (no pinned recipe uses it)")
        return unknown

    return {
        # defined in FilterExpressions.sys.mjs:33-48; their value is not computed, so a recipe that reads one is out
        **{name: not_evaluated(name) for name in ("stableSample", "preferenceExists", "preferenceIsLocked", "regExpMatch")},
        "date": parse_date,
        "preferenceValue": env.pref_value,
        "preferenceIsUserSet": env.pref_is_user_set,
        "keys": _js_keys,
        "values": _js_values,
        "length": _js_length,
        "mapToProperty": _map_to_property,
        "versionCompare": _version_compare,
        "bucketSample": _bucket_sample,
    }


def evaluate(text: str, env: Environment) -> Any:
    """The value of a targeting text for the user `env` is, or Unknown; raises JexlError when Firefox's evaluation throws
    (the recipe then does not match)."""
    tree = jx.parse(text)
    if tree is None:
        return None
    return jx.Evaluator(env.lookup, transforms(env)).evaluate(tree)

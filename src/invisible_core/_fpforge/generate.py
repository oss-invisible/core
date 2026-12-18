"""The profile is computed from the declarations of its fields, parents first (#419).

One loop over the registry: a field is pinned, constant, derived or drawn, and nothing here names a field.

A pin is an intervention. It sets its field before the fields that read it: its children read the pinned value, the
derived fields are computed again from it, and its parents are not drawn again to explain it. The fields drawn with a
pinned one keep the options that agree with every pin, and the same pick chooses among them. When no option agrees,
or a child has no row for a pinned value, the ValueError names the keys to pin together.

`generate_profile` is that loop over the declarations of `Profile` and the tables of `data/`. A table that misses a
combination of its parents' values, or names other parents than its field, stops this module from loading.
"""
from __future__ import annotations

from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .declare import Field, Registry, node, registry
from .draw import check_seed
from .pick import Option, included, pick_option
from .profile import Profile
from .tables import Table, load



def _checked(f: Field, value: Any) -> Any:
    return f.declared.check(value) if f.declared.check else value


def _typed(f: Field, value: Any, what: str) -> Any:
    """A value given for the field, by a pin or a table: its check first, which knows the field's own values and
    says what they are, then its type."""
    value = _checked(f, value)
    kind = f.type
    if kind is bool:
        ok = isinstance(value, bool)
    elif kind is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    elif kind is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        value = float(value) if ok else value
    elif kind is str:
        ok = isinstance(value, str)
    elif kind is tuple:
        ok = isinstance(value, (tuple, list))
        value = tuple(value) if ok else value
    else:
        ok = True
    if not ok:
        raise ValueError(f"{what} {f.key}: {value!r} is not a {getattr(kind, '__name__', kind)}")
    return value


def _rows(f: Field, table: Table, values: Mapping[str, Any]) -> Tuple[Option, ...]:
    parents = f.declared.parents
    try:
        return table.rows([values[p] for p in parents])
    except ValueError as missing:
        raise ValueError(f"pin {f.key} together with {', '.join(parents)}: {missing}") from None


def _joint(seed: int, group: Sequence[Field], table: Table, values: Mapping[str, Any],
           pin: Mapping[str, Any]) -> Dict[str, Any]:
    pinned = {m.name: _typed(m, pin[m.key], "pin") for m in group if m.key in pin}
    if len(pinned) == len(group):
        return {m.key: pinned[m.name] for m in group}
    rows = _rows(group[0], table, values)
    agree = [o for o in rows if all(o.value[name] == value for name, value in pinned.items())]
    if not agree:
        offered = "; ".join(f"{m.key} is one of {sorted({o.value[m.name] for o in rows}, key=repr)}"
                            for m in group if m.name in pinned)
        raise ValueError(f"pin {', '.join(m.key for m in group)} together: no option of {table.name} has "
                         + ", ".join(f"{m.key}={pinned[m.name]!r}" for m in group if m.name in pinned)
                         + f". In it, {offered}")
    row = pick_option(seed, group[0].declared.joint, agree)
    return {m.key: pinned[m.name] if m.name in pinned else row[m.name] for m in group}


def _one(seed: int, f: Field, tables: Mapping[str, Table], values: Mapping[str, Any],
         pin: Mapping[str, Any]) -> Any:
    declared = f.declared
    if declared.kind == "seed":
        return seed
    if f.key in pin:
        return _typed(f, pin[f.key], "pin")
    if declared.kind == "constant":
        return f.value
    if declared.kind == "derived":
        return _checked(f, declared.fn(*(values[p] for p in declared.parents)))
    table = tables[declared.table]
    rows = _rows(f, table, values)
    if table.kind == "each":
        return [o.value for o in rows if included(seed, f.key, o)]
    return pick_option(seed, f.key, rows)


def compute(reg: Registry, tables: Mapping[str, Table], seed: int,
            pin: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """{key: value} of every field for `seed`, with `pin` as interventions."""
    seed = check_seed(seed)
    pin = dict(pin or {})
    allowed = set(reg.pinnable())
    for key in pin:
        if key not in allowed:
            reason = "no pref reads this field" if reg.field(key) else "no field has this key"
            raise ValueError(f"pin {key!r}: {reason}. A pin names one of: {', '.join(sorted(allowed))}")
    values: Dict[str, Any] = {}
    fields, i = reg.fields, 0
    while i < len(fields):
        f = fields[i]
        if f.declared.joint:
            n = 1
            while i + n < len(fields) and fields[i + n].declared.joint == f.declared.joint:
                n += 1
            values.update(_joint(seed, fields[i:i + n], tables[f.declared.table], values, pin))
            i += n
        else:
            values[f.key] = _one(seed, f, tables, values, pin)
            i += 1
    return values


def build(reg: Registry, values: Mapping[str, Any]) -> Any:
    """The profile, and its groups, from {key: value}."""
    top: Dict[str, Any] = {}
    grouped: Dict[str, Dict[str, Any]] = {group: {} for group in reg.groups}
    for f in reg.fields:
        if f.group is None:
            top[f.name] = values[f.key]
        else:
            grouped[f.group][f.name] = values[f.key]
    for group, kind in reg.groups.items():
        top[group] = kind(**grouped[group])
    return reg.profile(**top)


# ── the tables against the declarations ────────────────────────────────────

def _options_of(f: Field, group: Sequence[Field], table: Table, world: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The values the field (or its joint draw) can take in `world`: one dict per option above weight 0."""
    live = [o.value for o in table.rows([world[p] for p in f.declared.parents]) if o.p]
    if f.declared.joint:
        return [{m.key: value[m.name] for m in group} for value in live]
    return [{f.key: value} for value in live]


def _worlds(reg: Registry, tables: Mapping[str, Table], keys: Sequence[str]) -> List[Dict[str, Any]]:
    """Every combination of values the fields `keys` and their ancestors can take together."""
    by_key = {f.key: f for f in reg.fields}
    needed = set()
    stack = list(keys)
    while stack:
        key = stack.pop()
        if key in needed:
            continue
        needed.add(key)
        f = by_key[key]
        stack.extend(f.declared.parents)
        if f.declared.joint:
            stack.extend(g.key for g in reg.fields if g.declared.joint == f.declared.joint)
    worlds: List[Dict[str, Any]] = [{}]
    done = set()
    for f in reg.fields:
        if f.key not in needed or f.key in done:
            continue
        declared = f.declared
        if declared.kind == "seed" or (declared.kind == "drawn" and tables[declared.table].kind == "each"):
            raise ValueError(f"{f.key} cannot be a parent: it is not one of a known set of values")
        group = [g for g in reg.fields if declared.joint and g.declared.joint == declared.joint] or [f]
        done.update(g.key for g in group)
        grown = []
        for world in worlds:
            if declared.kind == "constant":
                options = [{f.key: f.value}]
            elif declared.kind == "derived":
                options = [{f.key: declared.fn(*(world[p] for p in declared.parents))}]
            else:
                options = _options_of(f, group, tables[declared.table], world)
            grown.extend({**world, **option} for option in options)
        worlds = grown
    return worlds


def check_tables(reg: Registry, tables: Mapping[str, Table]) -> None:
    """Every drawn field names a table that exists, of its own kind, with the parents it declares and options of its
    type, and that table has a row for every combination of values its parents can take. A ValueError otherwise."""
    seen = set()
    for f in reg.fields:
        declared = f.declared
        if declared.kind != "drawn" or (declared.joint and declared.joint in seen):
            continue
        group = [g for g in reg.fields if declared.joint and g.declared.joint == declared.joint] or [f]
        if declared.joint:
            seen.add(declared.joint)
        if declared.table not in tables:
            raise ValueError(f"{f.key}: no table {declared.table}")
        table = tables[declared.table]
        if table.parents != declared.parents:
            raise ValueError(f"{f.key}: {table.name} is conditioned on {list(table.parents)}, the field on "
                             f"{list(declared.parents)}")
        if table.kind == "each" and declared.joint:
            raise ValueError(f"{f.key}: a joint draw takes one option")
        for options in table.options.values():
            for value in (o.value for o in options):
                if declared.joint:
                    if not isinstance(value, dict) or set(value) != {m.name for m in group}:
                        raise ValueError(f"{table.name}: an option of the {node(f)} holds "
                                         f"{sorted(m.name for m in group)}, not {value!r}")
                    for m in group:
                        _typed(m, value[m.name], table.name + ":")
                elif table.kind == "one":
                    _typed(f, value, table.name + ":")
        if declared.parents:
            for world in _worlds(reg, tables, declared.parents):
                table.rows([world[p] for p in declared.parents])


# ── the profile ────────────────────────────────────────────────────────────

#: The fields of `Profile`, parents first, and the tables they are drawn from.
REGISTRY = registry(Profile)
TABLES: Mapping[str, Table] = MappingProxyType(
    {name: load(name) for name in sorted({f.declared.table for f in REGISTRY.fields if f.declared.table})})
check_tables(REGISTRY, TABLES)


def pin_keys() -> Tuple[str, ...]:
    """The keys a pin may name: every field a pref reads."""
    return REGISTRY.pinnable()


def generate_profile(seed: int, pin: Optional[Mapping[str, Any]] = None) -> Profile:
    """The profile of `seed`, an int in 0 .. 2**31 - 1 (anything else is a ValueError).

    `pin` maps keys of `pin_keys()`, "group.field" or a field of the profile ("dark_theme"), to values. A pin is an
    intervention: the fields drawn for it read it, and the fields it is drawn for are not drawn again. Fields drawn
    together keep the options that agree with every pin, and when none agrees the ValueError names the keys to pin
    together:

        generate_profile(42, pin={
            "gpu.renderer": "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)",
            "gpu.vendor": "Google Inc. (Intel)",
            "screen.width": 2560, "screen.height": 1440, "screen.dpr": 1.0,
        })
    """
    profile: Profile = build(REGISTRY, compute(REGISTRY, TABLES, seed, pin))
    return profile

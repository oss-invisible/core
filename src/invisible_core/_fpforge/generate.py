"""The profile is computed from the declarations of its fields, parents first (#419).

One loop over the registry: a field is pinned, constant, derived or drawn, and nothing here names a field.

A pin is an intervention. It sets its field before the fields that read it: its children read the pinned value, the
derived fields are computed again from it, and its parents are not drawn again to explain it. A record whose parts
are pinned keeps the options that agree with every pin, and the same pick chooses among them. When no option agrees,
or a child has no row for a pinned value, the ValueError names the keys to pin together.

`generate_profile` is that loop over the declarations of `Profile` and the tables of `data/`. A table that misses a
combination of its parents' values, or names other parents than its field, stops this module from loading.
"""
from __future__ import annotations

import typing
from types import MappingProxyType
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .declare import Field, P, Registry, registry
from .draw import check_seed
from .pick import Option, included, pick_option
from .profile import Profile
from .tables import Table, load



def _checked(f: Field, value: object) -> object:
    return f.declared.check(value) if f.declared.check else value


#: Whether a value is of a field's type, for the types a table or a pin can give. A bool is not an int here: for
#: Python True is 1, and for the engine a pref of another type.
_OF_TYPE: Mapping[object, Callable[[object], bool]] = MappingProxyType({
    bool: lambda value: isinstance(value, bool),
    int: lambda value: isinstance(value, int) and not isinstance(value, bool),
    float: lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
    str: lambda value: isinstance(value, str),
    tuple: lambda value: isinstance(value, (tuple, list)),
})


def _typed(f: Field, value: object, what: str) -> object:
    """A value given for the field, by a pin or a table: its check first, which knows the field's own values and
    says what they are, then its type. An int given for a float is that float, and a list given for a tuple that
    tuple."""
    value = _checked(f, value)
    kind = typing.get_origin(f.type) or f.type
    if kind not in _OF_TYPE:
        return value
    if not _OF_TYPE[kind](value):
        raise ValueError(f"{what} {f.key}: {value!r} is not a {kind.__name__}")
    if kind is float and isinstance(value, int):
        return float(value)
    if kind is tuple and isinstance(value, list):
        return tuple(value)
    return value


def _mapping(f: Field, value: object, what: str) -> Mapping[str, object]:
    """The value of one option of a record: a JSON object."""
    if not isinstance(value, Mapping):
        raise ValueError(f"{what} a {f.type.__name__} of {f.key} is a JSON object, not {value!r}")
    return value


def _record(f: Field, parts: Sequence[Field], value: object, what: str,
            pinned: Optional[Mapping[str, object]] = None) -> object:
    """The record of `f` from the value of one option, {the name of a part: its value}, with the parts that are
    pinned, already typed, in the place of the option's."""
    given = _mapping(f, value, what)
    if set(given) != {p.name for p in parts}:
        raise ValueError(f"{what} a {f.type.__name__} of {f.key} holds {sorted(p.name for p in parts)}, not {value!r}")
    pinned = pinned or {}
    record: object = f.type(**{p.name: pinned[p.name] if p.name in pinned else _typed(p, given[p.name], what)
                               for p in parts})
    return record


def _table(f: Field, tables: Mapping[str, Table]) -> Table:
    name = f.declared.table
    if name is None or name not in tables:
        raise ValueError(f"{f.key}: no table {name}")
    return tables[name]


def _rows(f: Field, table: Table, values: Mapping[str, object]) -> Tuple[Option, ...]:
    parents = f.declared.parents
    try:
        return table.rows([values[p] for p in parents])
    except ValueError as missing:
        raise ValueError(f"pin {f.key} together with {', '.join(parents)}: {missing}") from None


def _drawn_record(seed: int, f: Field, parts: Sequence[Field], table: Table, values: Mapping[str, object],
                  pin: Mapping[str, object]) -> object:
    """The record of `f`: the option picked among those that agree with the parts that are pinned. With every part
    pinned it is the pins, whether the table lists them or not."""
    pinned = {p.name: _typed(p, pin[p.key], "pin") for p in parts if p.key in pin}
    if len(pinned) == len(parts):
        record: object = f.type(**pinned)
        return record
    rows = _rows(f, table, values)
    what = table.name + ":"
    agree = [o for o in rows if all(_mapping(f, o.value, what)[name] == value for name, value in pinned.items())]
    if not agree:
        offered = "; ".join(f"{p.key} is one of {sorted({_mapping(f, o.value, what)[p.name] for o in rows}, key=repr)}"
                            for p in parts if p.name in pinned)
        raise ValueError(f"pin {', '.join(p.key for p in parts)} together: no option of {table.name} has "
                         + ", ".join(f"{p.key}={pinned[p.name]!r}" for p in parts if p.name in pinned)
                         + f". In it, {offered}")
    return _record(f, parts, pick_option(seed, f.key, agree), what, pinned)


def _own(value: object) -> object:
    """A value of a table for a profile to hold: a mapping as a dict of the profile's own."""
    return dict(value) if isinstance(value, Mapping) else value


def _drawn(seed: int, reg: Registry[P], f: Field, tables: Mapping[str, Table], values: Mapping[str, object],
           pin: Mapping[str, object]) -> object:
    table = _table(f, tables)
    if f.key in reg.parts:
        return _drawn_record(seed, f, reg.parts[f.key], table, values, pin)
    rows = _rows(f, table, values)
    if table.kind == "each":
        return [_own(o.value) for o in rows if included(seed, f.key, o)]
    return _own(pick_option(seed, f.key, rows))


def _derived(f: Field, values: Mapping[str, object]) -> object:
    fn = f.declared.fn
    if fn is None:
        raise TypeError(f"{f.key}: a derived field has its function")
    value: object = fn(*(values[p] for p in f.declared.parents))
    return value


def _one(seed: int, reg: Registry[P], f: Field, tables: Mapping[str, Table], values: Mapping[str, object],
         pin: Mapping[str, object]) -> object:
    declared = f.declared
    if declared.kind == "seed":
        return seed
    if f.key in pin:
        return _typed(f, pin[f.key], "pin")
    if declared.kind == "constant":
        return f.value
    if declared.kind == "part":
        part: object = getattr(values[declared.parents[0]], f.name)
        return part
    if declared.kind == "derived":
        return _checked(f, _derived(f, values))
    return _drawn(seed, reg, f, tables, values, pin)


def compute(reg: Registry[P], tables: Mapping[str, Table], seed: int,
            pin: Optional[Mapping[str, object]] = None) -> Dict[str, object]:
    """{key: value} of every field for `seed`, with `pin` as interventions."""
    seed = check_seed(seed)
    pin = dict(pin or {})
    allowed = set(reg.pinnable())
    for key in pin:
        if key not in allowed:
            reason = "no pref reads this field" if reg.field(key) else "no field has this key"
            raise ValueError(f"pin {key!r}: {reason}. A pin names one of: {', '.join(sorted(allowed))}")
    values: Dict[str, object] = {}
    for f in reg.fields:
        values[f.key] = _one(seed, reg, f, tables, values, pin)
    return values


def build(reg: Registry[P], values: Mapping[str, object]) -> P:
    """The profile, and its groups, from {key: value}."""
    top: Dict[str, object] = {}
    grouped: Dict[str, Dict[str, object]] = {group: {} for group in reg.groups}
    for f in reg.fields:
        if f.group is None:
            top[f.name] = values[f.key]
        else:
            grouped[f.group][f.name] = values[f.key]
    for group, kind in reg.groups.items():
        top[group] = kind(**grouped[group])
    return reg.profile(**top)


# ── the tables against the declarations ────────────────────────────────────

def _can_be(reg: Registry[P], f: Field, tables: Mapping[str, Table], world: Mapping[str, object]) -> List[object]:
    """The values the field can take in `world`, where its parents have theirs."""
    declared = f.declared
    if declared.kind == "constant":
        return [f.value]
    if declared.kind == "part":
        return [getattr(world[declared.parents[0]], f.name)]
    if declared.kind == "derived":
        return [_derived(f, world)]
    table = _table(f, tables) if declared.kind == "drawn" else None
    if table is None or table.kind == "each":
        raise ValueError(f"{f.key} cannot be a parent: it is not one of a known set of values")
    live = [o.value for o in table.rows([world[p] for p in declared.parents]) if o.p]
    if f.key in reg.parts:
        return [_record(f, reg.parts[f.key], value, table.name + ":") for value in live]
    return live


def _worlds(reg: Registry[P], tables: Mapping[str, Table], keys: Sequence[str]) -> List[Dict[str, object]]:
    """Every combination of values the fields `keys` and their ancestors can take together."""
    by_key = {f.key: f for f in reg.fields}
    needed = set()
    stack = list(keys)
    while stack:
        key = stack.pop()
        if key not in needed:
            needed.add(key)
            stack.extend(by_key[key].declared.parents)
    worlds: List[Dict[str, object]] = [{}]
    for f in reg.fields:
        if f.key in needed:
            worlds = [{**world, f.key: value} for world in worlds for value in _can_be(reg, f, tables, world)]
    return worlds


def _check_table(reg: Registry[P], f: Field, table: Table) -> None:
    """The table is its field's: its parents, its kind and the type of every option."""
    if table.parents != f.declared.parents:
        raise ValueError(f"{f.key}: {table.name} is conditioned on {list(table.parents)}, the field on "
                         f"{list(f.declared.parents)}")
    parts = reg.parts[f.key] if f.key in reg.parts else ()
    if parts and table.kind == "each":
        raise ValueError(f"{f.key}: a record is one option")
    for options in table.options.values():
        for o in options:
            if parts:
                _record(f, parts, o.value, table.name + ":")
            elif table.kind == "one":
                _typed(f, o.value, table.name + ":")


def check_tables(reg: Registry[P], tables: Mapping[str, Table]) -> None:
    """Every drawn field names a table that exists, of its own kind, with the parents it declares and options of its
    type, and that table has a row for every combination of values its parents can take. A ValueError otherwise."""
    for f in reg.fields:
        if f.declared.kind != "drawn":
            continue
        table = _table(f, tables)
        _check_table(reg, f, table)
        if f.declared.parents:
            for world in _worlds(reg, tables, f.declared.parents):
                table.rows([world[p] for p in f.declared.parents])


# ── the profile ────────────────────────────────────────────────────────────

#: The fields of `Profile`, parents first, and the tables they are drawn from.
REGISTRY = registry(Profile)
TABLES: Mapping[str, Table] = MappingProxyType(
    {name: load(name) for name in sorted({f.declared.table for f in REGISTRY.fields if f.declared.table})})
check_tables(REGISTRY, TABLES)


def pin_keys() -> Tuple[str, ...]:
    """The keys a pin may name: every field a pref reads."""
    return REGISTRY.pinnable()


def generate_profile(seed: int, pin: Optional[Mapping[str, object]] = None) -> Profile:
    """The profile of `seed`, an int in 0 .. 2**31 - 1 (anything else is a ValueError).

    `pin` maps keys of `pin_keys()`, "group.field" or a field of the profile ("dark_theme"), to values. A pin is an
    intervention: the fields drawn for it read it, and the fields it is drawn for are not drawn again. The parts of
    one record, such as the width, the height and the scale of the screen, keep the options that agree with every
    pin, and when none agrees the ValueError names the keys to pin together:

        generate_profile(42, pin={
            "gpu.renderer": "ANGLE (Intel, Intel(R) HD Graphics 400 Direct3D11 vs_5_0 ps_5_0, D3D11)",
            "gpu.vendor": "Google Inc. (Intel)",
            "screen.width": 2560, "screen.height": 1440, "screen.dpr": 1.0,
        })
    """
    return build(REGISTRY, compute(REGISTRY, TABLES, seed, pin))
